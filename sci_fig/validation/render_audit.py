"""Deterministic pixel-level 3D asset render auditor (framing, border clipping, exposure, alpha, oracle parity)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image


def audit_single_render_png(png_path: Path, group_id: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Inspect a single rendered transparent-background 3D PNG asset for quality defects."""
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

    with Image.open(png_path) as im:
        png_info = dict(im.info or {})
        rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)

    if png_info:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "PNG_METADATA_LEAK",
                "severity": "error",
                "target_id": group_id,
                "message": f"PNG '{png_path.name}' retains embedded metadata keys: {sorted(png_info.keys())}",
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
        return issues, {"exists": True, "fg_ratio": 0.0}

    fg_ratio = fg_count / float(h * w)
    # Border clipping check on solid subject pixels (alpha > 200) so soft Cycles shadow-catcher falloff doesn't false-positive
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

    # Exposure & luminance check on core opaque subject pixels (exclude soft shadow catcher alpha <= 128)
    eval_mask = core_mask if int(np.count_nonzero(core_mask)) > 0 else fg_mask
    rgb_fg = rgba[eval_mask, :3].astype(np.float64) / 255.0
    lum = 0.2126 * rgb_fg[:, 0] + 0.7152 * rgb_fg[:, 1] + 0.0722 * rgb_fg[:, 2]
    mean_lum = float(np.mean(lum))
    clipped_white = float(np.mean((rgb_fg[:, 0] > 0.98) & (rgb_fg[:, 1] > 0.98) & (rgb_fg[:, 2] > 0.98)))

    if clipped_white > 0.35:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_OVEREXPOSED",
                "severity": "error",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' is heavily overexposed ({clipped_white:.1%} clipped-white pixels).",
                "suggested_patch": {"group_id": group_id, "hint": "Reduce key/world light strength or lower material specular"},
            }
        )
    elif clipped_white > 0.18:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_HIGHLIGHTS_CLIPPED",
                "severity": "warning",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' has elevated clipped highlights ({clipped_white:.1%}).",
                "suggested_patch": {"group_id": group_id, "hint": "Soften key light energy or increase roughness"},
            }
        )

    if mean_lum < 0.12:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_UNDEREXPOSED",
                "severity": "warning",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' is very dark (mean luminance={mean_lum:.2f} < 0.12).",
                "suggested_patch": {"group_id": group_id, "hint": "Increase fill/rim light or brighten base albedo"},
            }
        )

    stats = {
        "exists": True,
        "resolution": [w, h],
        "fg_ratio": round(fg_ratio, 4),
        "max_edge_hit": round(max_edge_hit, 4),
        "mean_luminance": round(mean_lum, 4),
        "clipped_white_ratio": round(clipped_white, 4),
    }
    return issues, stats


def audit_rendered_assets(ir: Dict[str, Any], project_dir: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Audit all rendered 3D assets and Blender Oracle anchor parity for a compiled project."""
    issues: List[Dict[str, Any]] = []
    group_stats: Dict[str, Any] = {}
    modality = ir.get("visual_direction", {}).get("modality", "hybrid_3d")

    if modality not in ("hybrid_3d", "full_3d"):
        return issues, {"modality": modality, "raster_groups_audited": 0}

    cache = ir.get("edit_state", {}).get("render_cache", {})
    for grp in ir.get("scene_groups", []):
        gid = grp["group_id"]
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
        png_path = project_dir / entry["png_rel_path"]
        g_issues, g_stat = audit_single_render_png(png_path, gid)
        issues.extend(g_issues)
        group_stats[gid] = g_stat

    # Verify Blender world_to_camera_view Oracle parity whenever probe_uvs exist
    oracle_checked = 0
    max_oracle_err = 0.0
    for anc in ir.get("anchors", []):
        gid, aid = anc["group_id"], anc["anchor_id"]
        uv_calc = anc.get("projected_uv")
        probe_uvs = cache.get(gid, {}).get("render_meta", {}).get("probe_uvs", {})
        if uv_calc and isinstance(probe_uvs, dict) and aid in probe_uvs:
            uv_oracle = probe_uvs[aid]
            err = max(abs(float(uv_calc[0]) - float(uv_oracle[0])), abs(float(uv_calc[1]) - float(uv_oracle[1])))
            max_oracle_err = max(max_oracle_err, err)
            oracle_checked += 1
            if err >= 0.002:
                issues.append(
                    {
                        "layer": "L4_LAYOUT",
                        "code": "ORACLE_PROJECTION_DRIFT",
                        "severity": "error",
                        "target_id": aid,
                        "message": f"Anchor '{aid}' projected_uv {uv_calc} drifts from Blender Oracle {uv_oracle[:2]} (err={err:.5f}).",
                        "suggested_patch": {"anchor_id": aid, "hint": "Rebuild group to synchronize T_object & camera projection"},
                    }
                )

    return issues, {
        "modality": modality,
        "raster_groups_audited": len(group_stats),
        "oracle_anchors_verified": oracle_checked,
        "max_oracle_error": round(max_oracle_err, 6) if oracle_checked else None,
        "groups": group_stats,
    }
