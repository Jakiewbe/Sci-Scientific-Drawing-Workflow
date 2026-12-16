"""Deterministic pixel-level 3D asset render auditor:
- Strict project assets/ directory & file boundary enforcement (shared with L5 publication_audit)
- W3C PNG-3 full-stream chunk verification (CRC32 + mandatory IEND + pre/post-IDAT tEXt/iTXt/zTXt detection)
- Linearized relative luminance (IEC 61966-2-1 sRGB -> linear RGB)
- Framing/border-clipping, exposure, alpha background, and LIVE recomputed 3D->2D anchor + strict Oracle parity
"""
from __future__ import annotations

import math
import struct
import zlib
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from sci_fig.backends.molecule_adapter import resolve_anchor_local_3d
from sci_fig.projection import project_anchor_to_uv
from sci_fig.validation.color_audit import srgb_to_linear

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_TEXT_CHUNKS = {b"tEXt", b"iTXt", b"zTXt"}
_UV_TOL = Decimal("0.002")


def _is_finite_number(v: Any) -> bool:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    try:
        return math.isfinite(float(v))
    except (OverflowError, ValueError, TypeError):
        return False


def _uv_exceeds_tol(a: float, b: float) -> bool:
    """Exact decimal comparison against 0.002 tolerance (avoids IEEE-754 0.0019999999999999463 drift
    without falsely failing values like 0.0019996)."""
    try:
        return abs(Decimal(str(a)) - Decimal(str(b))) >= _UV_TOL
    except (InvalidOperation, ValueError):
        return True


def resolve_project_assets_dir(project_dir: Path) -> Optional[Path]:
    """Safely resolve `<project_dir>/assets` and verify it is NOT a symlink/junction escaping `<project_dir>`."""
    try:
        proj_root = project_dir.resolve()
        assets_raw = project_dir / "assets"
        if assets_raw.is_symlink():
            return None
        assets_root = assets_raw.resolve()
        assets_root.relative_to(proj_root)
        return assets_root
    except (OSError, ValueError):
        return None


def resolve_project_asset_png(project_dir: Path, rel_path: str) -> Optional[Path]:
    """Safely resolve a render_cache PNG path strictly inside `<project_dir>/assets/`."""
    if not isinstance(rel_path, str) or not rel_path.strip() or "\x00" in rel_path:
        return None
    try:
        p = Path(rel_path)
        if p.is_absolute() or ".." in p.parts:
            return None
        proj_root = project_dir.resolve()
        assets_root = resolve_project_assets_dir(project_dir)
        if assets_root is None:
            return None
        cand_raw = project_dir / p
        if cand_raw.is_symlink():
            return None
        cand = cand_raw.resolve()
        cand.relative_to(assets_root)
        cand.relative_to(proj_root)
        return cand
    except (OSError, ValueError):
        return None


def validate_png_bytes(raw: bytes) -> List[str]:
    """Validate full PNG byte stream per W3C PNG spec (signature, CRC32 on every chunk, mandatory zero-length IEND)
    and return any embedded tEXt/iTXt/zTXt metadata chunk keys (pre- or post-IDAT)."""
    if len(raw) < 8 or raw[:8] != _PNG_SIGNATURE:
        raise ValueError("Invalid PNG signature")
    found: List[str] = []
    pos = 8
    n = len(raw)
    seen_iend = False
    while pos + 12 <= n:
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        data_start = pos + 8
        data_end = data_start + length
        if data_end + 4 > n:
            raise ValueError(f"Truncated PNG chunk '{ctype.decode('latin-1', errors='replace')}'")
        chunk_data = raw[data_start:data_end]
        expected_crc = struct.unpack(">I", raw[data_end : data_end + 4])[0]
        actual_crc = zlib.crc32(ctype + chunk_data) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            raise ValueError(
                f"PNG CRC mismatch in chunk '{ctype.decode('latin-1', errors='replace')}' "
                f"(expected 0x{expected_crc:08x}, got 0x{actual_crc:08x})"
            )
        if ctype in _PNG_TEXT_CHUNKS:
            key = chunk_data.split(b"\x00", 1)[0].decode("latin-1", errors="replace")
            found.append(f"{ctype.decode('ascii')}:{key}")
        pos = data_end + 4
        if ctype == b"IEND":
            if length != 0:
                raise ValueError(f"Invalid non-empty IEND chunk (length={length})")
            seen_iend = True
            break
    if not seen_iend:
        raise ValueError("Missing mandatory IEND terminator chunk")
    return found


def find_png_text_chunks(png_path: Path) -> List[str]:
    """Validate full PNG file chunk stream per W3C PNG spec and return any embedded metadata chunk keys."""
    return validate_png_bytes(png_path.read_bytes())


def audit_single_render_png(png_path: Path, group_id: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Inspect a single rendered transparent-background 3D PNG asset for quality & security defects."""
    issues: List[Dict[str, Any]] = []
    if not png_path.exists():
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_PNG_MISSING",
                "severity": "error",
                "target_id": group_id,
                "message": f"Rendered PNG missing for scene_group '{group_id}': {png_path.name}",
                "suggested_patch": {"action": "rebuild_group", "group_id": group_id},
            }
        )
        return issues, {"exists": False}

    try:
        text_chunks = find_png_text_chunks(png_path)
        with Image.open(png_path) as im:
            im.load()
            png_info = dict(im.info or {})
            rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
    except Exception as exc:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_PNG_CORRUPT",
                "severity": "error",
                "target_id": group_id,
                "message": f"PNG '{png_path.name}' failed integrity/decode verification: {exc}",
                "suggested_patch": {"action": "rebuild_group", "group_id": group_id},
            }
        )
        return issues, {"exists": True, "corrupt": True}

    if text_chunks or png_info:
        leaked = sorted(set(text_chunks) | {f"info:{k}" for k in png_info.keys()})
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "PNG_METADATA_LEAK",
                "severity": "error",
                "target_id": group_id,
                "message": f"PNG '{png_path.name}' retains embedded metadata chunks: {leaked}",
                "suggested_patch": {"action": "strip_png_metadata", "group_id": group_id},
            }
        )

    h, w, _ = rgba.shape
    alpha = rgba[:, :, 3]
    corners = [int(alpha[0, 0]), int(alpha[0, w - 1]), int(alpha[h - 1, 0]), int(alpha[h - 1, w - 1])]
    if max(corners) > 200:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "OPAQUE_BACKGROUND",
                "severity": "error",
                "target_id": group_id,
                "message": f"Rendered asset '{group_id}' corners are opaque (corner alpha={corners} > 200).",
                "suggested_patch": {"group_id": group_id, "hint": "Ensure film_transparent=True / transparent PNG output"},
            }
        )

    fg_mask = alpha > 16
    fg_count = int(np.count_nonzero(fg_mask))
    if fg_count == 0:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "EMPTY_RENDER",
                "severity": "error",
                "target_id": group_id,
                "message": f"Rendered asset '{group_id}' has zero visible foreground pixels.",
                "suggested_patch": {"group_id": group_id, "hint": "Check camera target/eye and geometry bounds"},
            }
        )
        return issues, {"exists": True, "resolution": [w, h], "fg_ratio": 0.0}

    fg_ratio = fg_count / float(h * w)
    core_mask = alpha > 200
    top_hit = float(np.mean(core_mask[0, :]))
    bot_hit = float(np.mean(core_mask[h - 1, :]))
    left_hit = float(np.mean(core_mask[:, 0]))
    right_hit = float(np.mean(core_mask[:, w - 1]))
    max_edge_hit = max(top_hit, bot_hit, left_hit, right_hit)

    if max_edge_hit > 0.02:
        clipped_sides = [
            name
            for name, val in (("top", top_hit), ("bottom", bot_hit), ("left", left_hit), ("right", right_hit))
            if val > 0.02
        ]
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_BORDER_CLIPPED",
                "severity": "error",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' clips frame border(s) {clipped_sides} (edge coverage={max_edge_hit:.2%}).",
                "suggested_patch": {"group_id": group_id, "hint": "Pull camera.eye back by 15-25% or widen fov_deg"},
            }
        )

    if fg_ratio < 0.06:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_TOO_SMALL",
                "severity": "warning",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' occupies only {fg_ratio:.1%} of the canvas (< 6%).",
                "suggested_patch": {"group_id": group_id, "hint": "Move camera.eye closer or narrow fov_deg"},
            }
        )
    elif fg_ratio > 0.90:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_TOO_CROWDED",
                "severity": "warning",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' occupies {fg_ratio:.1%} of the canvas (> 90%).",
                "suggested_patch": {"group_id": group_id, "hint": "Pull camera.eye back slightly for panel breathing room"},
            }
        )

    eval_mask = core_mask if int(np.count_nonzero(core_mask)) > 0 else fg_mask
    rgb_fg = rgba[eval_mask, :3].astype(np.float64) / 255.0
    lin_fg = srgb_to_linear(rgb_fg)
    rel_lum = 0.2126 * lin_fg[:, 0] + 0.7152 * lin_fg[:, 1] + 0.0722 * lin_fg[:, 2]
    mean_rel_lum = float(np.mean(rel_lum))
    srgb_lum = 0.2126 * rgb_fg[:, 0] + 0.7152 * rgb_fg[:, 1] + 0.0722 * rgb_fg[:, 2]
    srgb_p10 = float(np.percentile(srgb_lum, 10))
    srgb_p50 = float(np.percentile(srgb_lum, 50))
    srgb_p95 = float(np.percentile(srgb_lum, 95))
    srgb_p99 = float(np.percentile(srgb_lum, 99))
    crushed_dark = float(np.mean(srgb_lum < 0.15))
    clipped_white = float(np.mean((rgb_fg[:, 0] > 0.98) & (rgb_fg[:, 1] > 0.98) & (rgb_fg[:, 2] > 0.98)))

    if clipped_white > 0.35:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_OVEREXPOSED",
                "severity": "error",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' is heavily overexposed ({clipped_white:.1%} clipped-white pixels).",
                "suggested_patch": {"group_id": group_id, "hint": "Use lookdev.preset='calibrated_materials' (off-mirror-axis studio dome)"},
            }
        )
    elif clipped_white > 0.05:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_HIGHLIGHTS_CLIPPED",
                "severity": "warning",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' has clipped specular highlights ({clipped_white:.1%} > 5%).",
                "suggested_patch": {"group_id": group_id, "hint": "Move rim light off mirror-reflection cone or lower exposure"},
            }
        )

    if mean_rel_lum < 0.04 or (srgb_p50 < 0.34 and srgb_p95 < 0.56):
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_UNDEREXPOSED",
                "severity": "warning",
                "target_id": group_id,
                "message": (
                    f"Subject in '{group_id}' is underexposed/muddy "
                    f"(sRGB P50={srgb_p50:.3f}, P95={srgb_p95:.3f}, linear mean={mean_rel_lum:.3f})."
                ),
                "suggested_patch": {"group_id": group_id, "hint": "Use procedural studio dome (world_strength~0.90) so metals/glass reflect cleanly"},
            }
        )

    stats = {
        "exists": True,
        "resolution": [w, h],
        "fg_ratio": round(fg_ratio, 4),
        "max_edge_hit": round(max_edge_hit, 4),
        "mean_relative_luminance": round(mean_rel_lum, 5),
        "srgb_p10": round(srgb_p10, 4),
        "srgb_p50": round(srgb_p50, 4),
        "srgb_p95": round(srgb_p95, 4),
        "srgb_p99": round(srgb_p99, 4),
        "crushed_dark_ratio": round(crushed_dark, 4),
        "clipped_white_ratio": round(clipped_white, 4),
    }
    return issues, stats


def audit_rendered_assets(ir: Dict[str, Any], project_dir: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Audit all rendered 3D assets (strictly confined to project assets/) and LIVE-recomputed anchor/Oracle parity."""
    issues: List[Dict[str, Any]] = []
    group_stats: Dict[str, Any] = {}
    modality = ir.get("visual_direction", {}).get("modality", "hybrid_3d")

    if modality not in ("hybrid_3d", "full_3d"):
        return issues, {"modality": modality, "raster_groups_audited": 0}

    cache = ir.get("edit_state", {}).get("render_cache", {})
    if not isinstance(cache, dict):
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_CACHE_INVALID",
                "severity": "error",
                "target_id": "edit_state.render_cache",
                "message": f"edit_state.render_cache must be an object, got {type(cache).__name__}.",
                "suggested_patch": {"action": "rebuild_project"},
            }
        )
        cache = {}

    from sci_fig.ir.validator import is_vector_group

    obj_map = {o["object_id"]: o for o in ir.get("geometry_nodes", [])}
    group_map = {g["group_id"]: g for g in ir.get("scene_groups", [])}
    vector_group_ids = set()

    for grp in ir.get("scene_groups", []):
        gid = grp["group_id"]
        if is_vector_group(grp, obj_map):
            vector_group_ids.add(gid)
            continue
        entry = cache.get(gid)
        if not isinstance(entry, dict) or not entry.get("png_rel_path"):
            issues.append(
                {
                    "layer": "L3_RENDER",
                    "code": "RENDER_CACHE_ENTRY_MISSING",
                    "severity": "error",
                    "target_id": gid,
                    "message": f"Scene group '{gid}' has no recorded render_cache entry in figure_ir.json.",
                    "suggested_patch": {"action": "rebuild_project"},
                }
            )
            continue
        png_path = resolve_project_asset_png(project_dir, entry["png_rel_path"])
        if png_path is None:
            issues.append(
                {
                    "layer": "L3_RENDER",
                    "code": "ASSET_PATH_OUT_OF_BOUNDS",
                    "severity": "error",
                    "target_id": gid,
                    "message": f"render_cache['{gid}'].png_rel_path='{entry['png_rel_path']}' escapes project assets/ directory.",
                    "suggested_patch": {"group_id": gid, "hint": "Use a relative path confined to non-symlink project assets/"},
                }
            )
            continue
        g_issues, g_stat = audit_single_render_png(png_path, gid)
        issues.extend(g_issues)
        rm = entry.get("render_meta", {}) if isinstance(entry.get("render_meta"), dict) else {}
        r_qual = str(rm.get("render_quality", rm.get("quality", "publication"))).lower()
        g_stat["render_quality"] = r_qual
        if r_qual == "draft":
            issues.append(
                {
                    "layer": "L3_RENDER",
                    "code": "DRAFT_QUALITY_NOT_FOR_PUBLICATION",
                    "severity": "error",
                    "target_id": gid,
                    "message": (
                        f"Scene group '{gid}' was rendered in 'draft' preview mode; "
                        f"recompile with `--quality publication` before journal export."
                    ),
                    "suggested_patch": {"action": "recompile_publication", "group_id": gid, "quality": "publication"},
                }
            )
        group_stats[gid] = g_stat

    # Validate render_meta / probe_uvs container types cleanly before anchor loop
    bad_meta_groups = set()
    for gid, entry in cache.items():
        if not isinstance(entry, dict):
            continue
        if "render_meta" in entry and not isinstance(entry["render_meta"], dict):
            bad_meta_groups.add(gid)
            issues.append(
                {
                    "layer": "L4_LAYOUT",
                    "code": "RENDER_META_INVALID",
                    "severity": "error",
                    "target_id": gid,
                    "message": f"render_cache['{gid}'].render_meta must be an object, got {type(entry['render_meta']).__name__}.",
                    "suggested_patch": {"group_id": gid, "hint": "Re-render group to regenerate render_meta"},
                }
            )
            continue
        rm = entry.get("render_meta")
        if isinstance(rm, dict) and "probe_uvs" in rm and not isinstance(rm["probe_uvs"], dict):
            bad_meta_groups.add(gid)
            issues.append(
                {
                    "layer": "L4_LAYOUT",
                    "code": "ORACLE_PROJECTION_UNVERIFIABLE",
                    "severity": "error",
                    "target_id": gid,
                    "message": f"render_cache['{gid}'].render_meta.probe_uvs must be an object, got {type(rm['probe_uvs']).__name__}.",
                    "suggested_patch": {"group_id": gid, "hint": "Re-render group to regenerate probe_uvs"},
                }
            )

    # LIVE recompute 3D->2D anchor projections; guard NaN/Inf, exact Decimal 0.002 tol, and truthful max_oracle_error
    oracle_verified = 0
    oracle_compared = 0
    max_oracle_err = 0.0
    for anc in ir.get("anchors", []):
        gid, aid, oid = anc["group_id"], anc["anchor_id"], anc["object_id"]
        if gid in vector_group_ids or gid not in group_map or oid not in obj_map:
            continue
        try:
            local_3d_live = resolve_anchor_local_3d(anc, obj_map[oid])
            u_live, v_live, _, world_live = project_anchor_to_uv(
                local_3d_live, obj_map[oid].get("transform"), group_map[gid]["camera"]
            )
            if not (
                _is_finite_number(u_live)
                and _is_finite_number(v_live)
                and isinstance(world_live, list)
                and len(world_live) == 3
                and all(_is_finite_number(c) for c in world_live)
            ):
                raise ValueError(f"Non-finite projection result uv=({u_live}, {v_live}), world={world_live}")
        except Exception as exc:
            issues.append(
                {
                    "layer": "L4_LAYOUT",
                    "code": "ANCHOR_PROJECTION_ERROR",
                    "severity": "error",
                    "target_id": aid,
                    "message": f"Failed to project anchor '{aid}' with current transform/camera: {exc}",
                    "suggested_patch": {"anchor_id": aid, "hint": "Ensure anchor and camera coordinates produce finite in-front projection"},
                }
            )
            continue

        uv_saved = anc.get("projected_uv")
        if (
            not isinstance(uv_saved, list)
            or len(uv_saved) < 2
            or not _is_finite_number(uv_saved[0])
            or not _is_finite_number(uv_saved[1])
            or _uv_exceeds_tol(float(u_live), float(uv_saved[0]))
            or _uv_exceeds_tol(float(v_live), float(uv_saved[1]))
        ):
            issues.append(
                {
                    "layer": "L4_LAYOUT",
                    "code": "ANCHOR_PROJECTION_STALE",
                    "severity": "error",
                    "target_id": aid,
                    "message": (
                        f"Saved projected_uv {uv_saved} for anchor '{aid}' does not match live recomputed "
                        f"projection [{u_live}, {v_live}] from current local_3d/transform/camera."
                    ),
                    "suggested_patch": {"anchor_id": aid, "hint": "Recompile project to update projected_uv and leader coordinates"},
                }
            )
            continue

        if gid in bad_meta_groups:
            continue
        entry = cache.get(gid)
        render_meta = entry.get("render_meta", {}) if isinstance(entry, dict) and isinstance(entry.get("render_meta"), dict) else {}
        probe_uvs = render_meta.get("probe_uvs", {})
        probe_world = render_meta.get("probe_world_coords", {})
        if isinstance(probe_uvs, dict) and aid in probe_uvs:
            saved_w = probe_world.get(aid) if isinstance(probe_world, dict) else None
            if (
                not isinstance(saved_w, list)
                or len(saved_w) != 3
                or not all(_is_finite_number(c) for c in saved_w)
            ):
                issues.append(
                    {
                        "layer": "L4_LAYOUT",
                        "code": "ORACLE_PROJECTION_UNVERIFIABLE",
                        "severity": "error",
                        "target_id": aid,
                        "message": (
                            f"Stored Blender probe_uvs for '{aid}' lacks valid finite 3D probe_world_coords ({saved_w}); "
                            f"cannot verify probe freshness against live world_3d {world_live}."
                        ),
                        "suggested_patch": {"anchor_id": aid, "hint": "Re-render group to persist fresh probe_world_coords"},
                    }
                )
                continue

            if max(abs(float(saved_w[k]) - float(world_live[k])) for k in range(3)) > 1e-4:
                issues.append(
                    {
                        "layer": "L4_LAYOUT",
                        "code": "ORACLE_PROJECTION_STALE",
                        "severity": "error",
                        "target_id": aid,
                        "message": f"Stored Blender probe_uvs for '{aid}' came from stale world_3d {saved_w} != live {world_live}.",
                        "suggested_patch": {"anchor_id": aid, "hint": "Re-render group to refresh Blender Oracle probe"},
                    }
                )
                continue

            uv_oracle = probe_uvs[aid]
            if (
                not isinstance(uv_oracle, list)
                or len(uv_oracle) < 2
                or not _is_finite_number(uv_oracle[0])
                or not _is_finite_number(uv_oracle[1])
            ):
                issues.append(
                    {
                        "layer": "L4_LAYOUT",
                        "code": "ORACLE_PROJECTION_UNVERIFIABLE",
                        "severity": "error",
                        "target_id": aid,
                        "message": f"Stored Blender probe_uvs for '{aid}' is malformed: {uv_oracle}",
                        "suggested_patch": {"anchor_id": aid, "hint": "Re-render group to refresh Blender Oracle probe"},
                    }
                )
                continue

            err_u = abs(float(u_live) - float(uv_oracle[0]))
            err_v = abs(float(v_live) - float(uv_oracle[1]))
            err = max(err_u, err_v)
            oracle_compared += 1
            max_oracle_err = max(max_oracle_err, err)
            if _uv_exceeds_tol(float(u_live), float(uv_oracle[0])) or _uv_exceeds_tol(float(v_live), float(uv_oracle[1])):
                issues.append(
                    {
                        "layer": "L4_LAYOUT",
                        "code": "ORACLE_PROJECTION_DRIFT",
                        "severity": "error",
                        "target_id": aid,
                        "message": f"Anchor '{aid}' live projection [{u_live}, {v_live}] drifts from Blender Oracle {uv_oracle[:2]} (err={err:.5f}).",
                        "suggested_patch": {"anchor_id": aid, "hint": "Rebuild group to synchronize T_object & camera projection"},
                    }
                )
            else:
                oracle_verified += 1

    return issues, {
        "modality": modality,
        "raster_groups_audited": len(group_stats),
        "oracle_anchors_verified": oracle_verified,
        "max_oracle_error": round(max_oracle_err, 7) if oracle_compared else None,
        "groups": group_stats,
    }
