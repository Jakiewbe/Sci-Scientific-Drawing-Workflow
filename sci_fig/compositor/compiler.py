"""Phase 1 Deterministic Figure IR v1 Compiler -> SVG + Native PPTX + figure.project/.

Key architectural upgrades over Phase 0:
- Scientific text SSOT (derives default labels/formulas/dashed arrows from entities & relations).
- Multi-member scene_group assembly + true T_object 3D transforms & camera projection.
- SVG z-order fixed: `layer_badges` placed ABOVE `layer_3d_or_2d_assets` (matches PPTX 1:1).
- Exact leader-line vs badge intersection guard prevents callout lines from crossing badges.
- Out-of-band `.locks.json` lock enforcement + host-path-free sanitized `render_cache`.
- Safe backend routing (prevents Jolteon from silently rendering transparent materials opaque).
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from xml.etree import ElementTree as ET

from lxml import etree as lxml_et
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Mm, Pt

from sci_fig.backends.capabilities import probe_capabilities, select_render_backend
from sci_fig.backends.geometry_python import build_scene_group_glb
from sci_fig.backends.molecule_adapter import resolve_anchor_local_3d
from sci_fig.backends.render_engines import render_with_blender_cpu, render_with_jolteon_cpu
from sci_fig.backends.render_vector2d import (
    project_anchor_vector2d,
    render_pptx_vector2d,
    render_svg_vector2d,
    strip_pptx_shadow,
)
from sci_fig.compositor.atomic import atomic_commit_files
from sci_fig.compositor.cache import (
    compute_group_hash,
    sanitize_render_meta,
    serialize_out_of_band_locks,
    validate_locks_and_apply_overrides,
    verify_png_file,
)
from sci_fig.compositor.chem_text import add_pptx_rich_text, append_svg_rich_text, hex_to_rgb
from sci_fig.compositor.layout_guard import (
    BBox,
    Segment,
    check_layout_hard_constraints,
    estimate_text_bbox_mm,
)
from sci_fig.ir.ssot import EVIDENCE_BADGE_STYLE, effective_node_evidence_tier, resolve_ssot_layout
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.projection import project_anchor_to_uv


def _port_coords(node: Dict[str, Any], port: str) -> Tuple[float, float]:
    x, y, w, h = node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]
    if port == "right":
        return (x + w, y + h * 0.5)
    if port == "left":
        return (x, y + h * 0.5)
    if port == "top":
        return (x + w * 0.5, y)
    if port == "bottom":
        return (x + w * 0.5, y + h)
    return (x + w * 0.5, y + h * 0.5)


def _port_idx_pptx(port: str) -> int:
    return {"top": 0, "left": 1, "bottom": 2, "right": 3}.get(port, 3)


def _resolve_group_preferred_backend(group: Dict[str, Any], obj_map: Dict[str, Dict[str, Any]], global_backend: str) -> str:
    """Honor explicit node preferred_render_backend when global_backend == 'auto'."""
    if global_backend != "auto":
        return global_backend
    prefs = {
        obj_map[oid].get("preferred_render_backend", "auto")
        for oid in group["member_object_ids"]
        if obj_map[oid].get("preferred_render_backend", "auto") != "auto"
    }
    if len(prefs) > 1:
        raise ValueError(f"BACKEND_CONFLICT scene_group '{group['group_id']}' has conflicting member preferred_render_backend: {sorted(prefs)}")
    return next(iter(prefs)) if prefs else "auto"


VECTOR_MODALITIES = ("vector_2d", "2.5d")
RASTER_3D_MODALITIES = ("hybrid_3d", "full_3d")


def _group_likely_transparent(group: Dict[str, Any], obj_map: Dict[str, Dict[str, Any]]) -> bool:
    for oid in group["member_object_ids"]:
        n = obj_map[oid]
        gen = n["generator"]
        p = n.get("params", {})
        if gen in ("beaker_liquid", "electrolyte_slab"):
            return True
        if gen == "core_shell_cutaway" and float(p.get("outer_coating", 0.12)) > 1e-4:
            return True
        if gen == "nanosheet_wrinkled" and float(p.get("alpha", 1.0)) < 0.999:
            return True
    return False


def make_default_render_fn(
    preferred_backend: str = "auto",
    samples: int = 20,
    base_dir: Optional[Path] = None,
    probe_anchors: Optional[Dict[str, Dict[str, List[float]]]] = None,
    caps: Optional[Dict[str, Any]] = None,
):
    """Default production group renderer combining multi-member Python Mesh + safe Blender/Jolteon routing."""
    caps = caps or probe_capabilities()

    def _render(
        group: Dict[str, Any],
        obj_map: Dict[str, Dict[str, Any]],
        entity_map: Dict[str, Dict[str, Any]],
        evidence_map: Dict[str, Dict[str, Any]],
        colors: Dict[str, str],
        out_png: Path,
        asset_stem: Optional[Path] = None,
    ) -> Dict[str, Any]:
        stem = asset_stem or out_png.with_suffix("")
        glb_path = stem.with_suffix(".glb")
        blend_path = stem.with_suffix(".blend")
        mesh_meta = build_scene_group_glb(group, obj_map, entity_map, evidence_map, colors, glb_path, base_dir=base_dir)
        group_pref = _resolve_group_preferred_backend(group, obj_map, preferred_backend)
        chosen = select_render_backend(group_pref, mesh_meta["has_transparent_materials"], caps=caps)
        probes = probe_anchors.get(group["group_id"]) if probe_anchors else None
        if chosen == "blender_cpu":
            r_meta = render_with_blender_cpu(
                glb_path,
                group["camera"],
                out_png,
                samples=samples,
                shadow_catcher_z=group.get("shadow_catcher_z"),
                save_blend=blend_path,
                probe_points_3d=probes,
            )
        elif chosen == "jolteon_cpu":
            r_meta = render_with_jolteon_cpu(
                glb_path,
                group["camera"],
                out_png,
                has_transparent_materials=mesh_meta["has_transparent_materials"],
                mode="pt",
                spp=16,
            )
        else:
            raise ValueError(f"Unsupported 3D render backend: {chosen}")
        return {"mesh": mesh_meta, "render": r_meta}

    return _render


def _strip_png_metadata(src_png: Path, dst_png: Path) -> None:
    """Re-encode PNG with an empty PngInfo() so Blender/OS tEXt/iTXt/zTXt host paths & timestamps never leak."""
    with Image.open(src_png) as im:
        im.load()
        clean = im.convert("RGBA") if im.mode != "RGBA" else im.copy()
    clean.save(dst_png, format="PNG", pnginfo=PngInfo())


def _effective_anchor_local_3d(anc: Dict[str, Any], obj: Dict[str, Any]) -> List[float]:
    return resolve_anchor_local_3d(anc, obj)


def _check_nodes_in_canvas(eff: Dict[str, Any]) -> List[str]:
    W = float(eff["meta"]["canvas_mm"]["width"])
    H = float(eff["meta"]["canvas_mm"]["height"])
    errs: List[str] = []
    for n in eff.get("layout", {}).get("nodes", []):
        x, y, w, h = float(n["x_mm"]), float(n["y_mm"]), float(n["w_mm"]), float(n["h_mm"])
        if x < -1e-6 or y < -1e-6 or x + w > W + 1e-6 or y + h > H + 1e-6:
            errs.append(
                f"node_out_of_canvas: {n['node_id']} box [{x}, {y}, {x + w}, {y + h}] mm exceeds canvas [0, 0, {W}, {H}] mm"
            )
    return errs


def check_effective_ir_layout_hard_constraints(
    eff: Dict[str, Any],
    *,
    base_dir: Optional[Path] = None,
) -> List[str]:
    """Run exact layout, canvas bounds, anchor projection, and hard constraint checks without writing any files."""
    modality = eff["visual_direction"]["modality"]
    colors = eff["visual_direction"]["color_semantics"]
    entity_map = {e["id"]: e for e in eff["scientific_entities"]}
    evidence_map = {e["id"]: e for e in eff["evidence"]}
    obj_map = {o["object_id"]: o for o in eff["geometry_nodes"]}
    group_map = {g["group_id"]: g for g in eff["scene_groups"]}
    node_map = {n["node_id"]: n for n in eff["layout"]["nodes"]}
    ann_offset_by_anchor: Dict[str, Tuple[float, float]] = {
        a["anchor_id"]: (float(a["offset_mm"][0]), float(a["offset_mm"][1]))
        for a in eff.get("layout", {}).get("annotations", [])
    }

    anchor_canvas_mm: Dict[str, Tuple[float, float]] = {}
    group_to_node = {
        n["ref_id"]: n for n in eff["layout"]["nodes"] if n.get("kind") == "scene_group" and n.get("ref_id")
    }
    for anc in eff.get("anchors", []):
        gid = anc["group_id"]
        obj = obj_map[anc["object_id"]]
        if modality in VECTOR_MODALITIES:
            u, v = project_anchor_vector2d(
                anc,
                group_map[gid],
                obj_map,
                modality=modality,
                evidence_map=evidence_map,
                entity_map=entity_map,
                base_dir=base_dir,
                annotation_offset_mm=ann_offset_by_anchor.get(anc["anchor_id"]),
            )
        else:
            local_3d = _effective_anchor_local_3d(anc, obj)
            u, v, _, _ = project_anchor_to_uv(local_3d, obj.get("transform"), group_map[gid]["camera"])
        node = group_to_node.get(gid)
        if node:
            img_side = min(node["w_mm"] - 2.0, node["h_mm"] - 12.0)
            img_x = node["x_mm"] + (node["w_mm"] - img_side) * 0.5
            img_y = node["y_mm"] + 1.0
            anchor_canvas_mm[anc["anchor_id"]] = (img_x + u * img_side, img_y + v * img_side)

    W = float(eff["meta"]["canvas_mm"]["width"])
    text_bboxes: List[Tuple[str, BBox]] = [("title", estimate_text_bbox_mm(W * 0.5, 8.2, eff["meta"]["title"], 9.5))]
    conn_label_bboxes: List[Tuple[str, BBox]] = []
    card_bboxes: List[Tuple[str, BBox]] = []
    badge_bboxes: List[Tuple[str, BBox]] = []
    leader_segments: List[Tuple[str, Segment]] = []
    font_sizes_seen: List[float] = [9.5]

    for node in eff["layout"]["nodes"]:
        nid = node["node_id"]
        x, y, w, h = node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]
        if node["kind"] == "scene_group":
            tier = effective_node_evidence_tier(node, group_map, obj_map, entity_map)
            card_bboxes.append((nid, (x, y, x + w, y + h)))
            sb_bb = (x + 1.1, y + 1.1, x + 5.7, y + 5.7)
            text_bboxes.append((f"badge_{nid}", sb_bb))
            badge_bboxes.append((f"badge_{nid}", sb_bb))
            font_sizes_seen.append(7.0)
            ev_w = 13.5 if tier != "data_derived" else 9.0
            ev_x, ev_y = x + w - ev_w - 1.2, y + 1.3
            ev_bb = (ev_x, ev_y, ev_x + ev_w, ev_y + 4.0)
            text_bboxes.append((f"ev_badge_{nid}", ev_bb))
            badge_bboxes.append((f"ev_badge_{nid}", ev_bb))
            font_sizes_seen.append(7.0)
            ly, sy = y + h - 6.8, y + h - 2.4
            text_bboxes.append((f"{nid}_label", estimate_text_bbox_mm(x + w * 0.5, ly, node.get("label", ""), 7.5)))
            font_sizes_seen.append(7.5)
            if node.get("sublabel"):
                text_bboxes.append((f"{nid}_sub", estimate_text_bbox_mm(x + w * 0.5, sy, node["sublabel"], 7.0)))
                font_sizes_seen.append(7.0)
        elif node["kind"] == "legend":
            items = list(colors.items())
            step_x = (w - 6.0) / max(1, len(items))
            for idx, (k, _) in enumerate(items):
                ix, iy = x + 3.5 + idx * step_x, y + h * 0.5
                pretty = k.replace("_", " ")
                text_bboxes.append((f"legend_{k}", estimate_text_bbox_mm(ix + 4.2, iy + 0.9, pretty, 7.0, anchor="start")))
                font_sizes_seen.append(7.0)

    for conn in eff["layout"]["connectors"]:
        x1, y1 = _port_coords(node_map[conn["from_node_id"]], conn.get("from_port", "right"))
        x2, y2 = _port_coords(node_map[conn["to_node_id"]], conn.get("to_port", "left"))
        mx, my = (x1 + x2) * 0.5, (y1 + y2) * 0.5
        if conn.get("label"):
            bb = estimate_text_bbox_mm(mx, my - 2.6, conn["label"], 7.0)
            text_bboxes.append((f"{conn['connector_id']}_lbl", bb))
            conn_label_bboxes.append((f"{conn['connector_id']}_lbl", bb))
            font_sizes_seen.append(7.0)
        if conn.get("sublabel"):
            bb = estimate_text_bbox_mm(mx, my + 4.0, conn["sublabel"], 7.0)
            text_bboxes.append((f"{conn['connector_id']}_sub", bb))
            conn_label_bboxes.append((f"{conn['connector_id']}_sub", bb))
            font_sizes_seen.append(7.0)

    for ann in eff["layout"]["annotations"]:
        aid = ann["anchor_id"]
        if aid not in anchor_canvas_mm:
            continue
        ax, ay = anchor_canvas_mm[aid]
        ox, oy = ann["offset_mm"]
        tx, ty = ax + ox, ay + oy
        leader_segments.append((f"leader_{ann['annotation_id']}", (tx, ty, ax, ay)))
        al = "start" if ox >= 0 else "end"
        text_bboxes.append((ann["annotation_id"], estimate_text_bbox_mm(tx, ty + 0.8, ann["text"], 7.0, anchor=al)))
        font_sizes_seen.append(7.0)

    min_font_req = float(eff["constraints"]["hard"].get("min_font_pt", 7.0))
    return _check_nodes_in_canvas(eff) + check_layout_hard_constraints(
        text_bboxes, conn_label_bboxes, card_bboxes, badge_bboxes, leader_segments, font_sizes_seen, min_font_req
    )


def compile_figure_v1(
    ir: Dict[str, Any],
    project_dir: Path,
    render_group_fn: Optional[Callable] = None,
    backend_tag: str = "auto",
    render_params: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path] = None,
    explicit_unlocks: Optional[Set[str]] = None,
    expected_ir_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministically compile Figure IR v1 into layered SVG, native PPTX, and persistent figure.project/."""
    t0 = time.perf_counter()
    resolve_base = base_dir or project_dir

    # 1. Validate raw IR BEFORE copy.deepcopy so deeply nested/malformed payloads fail cleanly without RecursionError
    raw_errs = validate_ir_v1(ir, base_dir=resolve_base)
    if raw_errs:
        raise ValueError("Figure IR v1 validation failed:\n" + "\n".join(raw_errs))

    work_ir = copy.deepcopy(ir)

    # 2. Validate out-of-band locks (deferred disk write until Step 8!), apply overrides, resolve SSOT, re-validate
    eff_locked, pending_lock_digests = validate_locks_and_apply_overrides(
        work_ir, project_dir, explicit_unlocks=explicit_unlocks
    )
    eff = resolve_ssot_layout(eff_locked)
    # Strip internal helper key before re-validating against strict additionalProperties=false schema
    eff_for_val = json.loads(json.dumps(eff))
    for c in eff_for_val["layout"]["connectors"]:
        c.pop("_effective_evidence_type", None)
    eff_errs = validate_ir_v1(eff_for_val, base_dir=resolve_base, is_effective=True)
    if eff_errs:
        raise ValueError("Effective Figure IR v1 validation failed:\n" + "\n".join(eff_errs))

    project_dir.mkdir(parents=True, exist_ok=True)
    assets_dir = project_dir / "assets"
    assets_dir.mkdir(exist_ok=True)

    modality = eff["visual_direction"]["modality"]
    colors = eff["visual_direction"]["color_semantics"]
    entity_map = {e["id"]: e for e in eff["scientific_entities"]}
    evidence_map = {e["id"]: e for e in eff["evidence"]}
    obj_map = {o["object_id"]: o for o in eff["geometry_nodes"]}
    group_map = {g["group_id"]: g for g in eff["scene_groups"]}
    node_map = {n["node_id"]: n for n in eff["layout"]["nodes"]}

    # Reject conflicting modality + backend combinations before doing any work
    if modality in RASTER_3D_MODALITIES and backend_tag == "vector2d":
        raise ValueError(
            f"BACKEND_MODALITY_CONFLICT backend='vector2d' is incompatible with modality='{modality}'; "
            f"use modality='vector_2d'/'2.5d' or choose a 3D backend (auto|blender|jolteon)"
        )
    if modality in VECTOR_MODALITIES and backend_tag in ("blender", "jolteon"):
        raise ValueError(
            f"BACKEND_MODALITY_CONFLICT backend='{backend_tag}' is incompatible with modality='{modality}'; "
            f"use modality='hybrid_3d'/'full_3d' or backend='vector2d'/'auto'"
        )

    # 3. Project ALL anchors (3D T_object projection for 3D modalities; 2D/2.5D anchors for vector modalities!)
    anchor_canvas_mm: Dict[str, Tuple[float, float]] = {}
    probe_anchors_by_group: Dict[str, Dict[str, List[float]]] = {}
    ann_offset_by_anchor: Dict[str, Tuple[float, float]] = {
        a["anchor_id"]: (float(a["offset_mm"][0]), float(a["offset_mm"][1]))
        for a in eff.get("layout", {}).get("annotations", [])
    }
    group_to_node = {
        n["ref_id"]: n for n in eff["layout"]["nodes"] if n.get("kind") == "scene_group" and n.get("ref_id")
    }
    for anc in eff.get("anchors", []):
        gid = anc["group_id"]
        obj = obj_map[anc["object_id"]]
        if modality in VECTOR_MODALITIES:
            u, v = project_anchor_vector2d(
                anc,
                group_map[gid],
                obj_map,
                modality=modality,
                evidence_map=evidence_map,
                entity_map=entity_map,
                base_dir=resolve_base,
                annotation_offset_mm=ann_offset_by_anchor.get(anc["anchor_id"]),
            )
        else:
            local_3d = _effective_anchor_local_3d(anc, obj)
            u, v, _, world_3d = project_anchor_to_uv(local_3d, obj.get("transform"), group_map[gid]["camera"])
            probe_anchors_by_group.setdefault(gid, {})[anc["anchor_id"]] = world_3d
        anc["projected_uv"] = [u, v]
        node = group_to_node.get(gid)
        if node:
            img_side = min(node["w_mm"] - 2.0, node["h_mm"] - 12.0)
            img_x = node["x_mm"] + (node["w_mm"] - img_side) * 0.5
            img_y = node["y_mm"] + 1.0
            anchor_canvas_mm[anc["anchor_id"]] = (img_x + u * img_side, img_y + v * img_side)

    work_ir["anchors"] = eff["anchors"]

    # 4. Strict content-addressed incremental rendering cache (atomic write, zero .tmp leftovers, PNG metadata stripped)
    cache = work_ir.setdefault("edit_state", {}).setdefault("render_cache", {})
    rendered_groups: List[str] = []
    cached_groups: List[str] = []
    group_pngs: Dict[str, Path] = {}

    if modality in RASTER_3D_MODALITIES:
        eff_samples = int((render_params or {}).get("samples", 20))
        norm_render_params = dict(render_params or {})
        norm_render_params.setdefault("samples", eff_samples)
        caps = probe_capabilities() if render_group_fn is None else None
        r_fn = render_group_fn or make_default_render_fn(
            preferred_backend=backend_tag,
            samples=eff_samples,
            base_dir=resolve_base,
            probe_anchors=probe_anchors_by_group,
            caps=caps,
        )
        for grp in eff["scene_groups"]:
            gid = grp["group_id"]
            if render_group_fn is None:
                group_pref = _resolve_group_preferred_backend(grp, obj_map, backend_tag)
                resolved_bk = select_render_backend(group_pref, _group_likely_transparent(grp, obj_map), caps=caps)
            else:
                resolved_bk = backend_tag
            h = compute_group_hash(
                grp, obj_map, entity_map, evidence_map, colors, resolved_bk, render_params=norm_render_params
            )
            rel_png = f"assets/{gid}_{h}.png"
            out_png = project_dir / rel_png
            meta_sidecar = assets_dir / f"{gid}_{h}.meta.json"
            cur_probes = probe_anchors_by_group.get(gid)
            if verify_png_file(out_png):
                cached_groups.append(gid)
                group_pngs[gid] = out_png
                prev_entry = cache.get(gid) if isinstance(cache.get(gid), dict) else {}
                preserved_meta = copy.deepcopy(prev_entry.get("render_meta", {})) if prev_entry.get("hash") == h else {}
                if not preserved_meta and meta_sidecar.exists():
                    preserved_meta = json.loads(meta_sidecar.read_text(encoding="utf-8"))
                # Drop stale probe_uvs if anchor world coordinates changed without triggering a re-render
                if preserved_meta.get("probe_world_coords") != cur_probes:
                    preserved_meta.pop("probe_uvs", None)
                    preserved_meta.pop("probe_world_coords", None)
                cache[gid] = {"hash": h, "png_rel_path": rel_png, "backend": resolved_bk, "render_meta": preserved_meta}
            else:
                fd_t, tmp_name = tempfile.mkstemp(prefix=f"{gid}_{h}.", suffix=".tmp.png", dir=str(assets_dir))
                os.close(fd_t)
                tmp_png = Path(tmp_name)
                fd_c, clean_name = tempfile.mkstemp(prefix=f"{gid}_{h}.clean.", suffix=".tmp.png", dir=str(assets_dir))
                os.close(fd_c)
                clean_tmp_png = Path(clean_name)
                tmp_meta: Optional[Path] = None
                try:
                    formal_stem = assets_dir / f"{gid}_{h}"
                    if render_group_fn is None:
                        meta = r_fn(grp, obj_map, entity_map, evidence_map, colors, tmp_png, asset_stem=formal_stem)
                    else:
                        meta = r_fn(grp, obj_map, entity_map, evidence_map, colors, tmp_png)
                    r_code = meta.get("render", {}).get("exit_code", 0) if isinstance(meta, dict) else 0
                    if r_code != 0:
                        raise RuntimeError(f"RENDER_FAIL group '{gid}' exit_code={r_code}")
                    if not verify_png_file(tmp_png):
                        raise RuntimeError(f"RENDER_CORRUPT group '{gid}' failed PNG verification")
                    # Strip all PNG tEXt/iTXt/zTXt host-path & timestamp chunks before persisting
                    _strip_png_metadata(tmp_png, clean_tmp_png)
                    os.replace(str(clean_tmp_png), str(out_png))
                    clean_meta = sanitize_render_meta(meta)
                    if cur_probes and "probe_uvs" in clean_meta:
                        clean_meta["probe_world_coords"] = cur_probes
                    fd_m, m_name = tempfile.mkstemp(prefix=f"{gid}_{h}.", suffix=".tmp.meta.json", dir=str(assets_dir))
                    tmp_meta = Path(m_name)
                    with os.fdopen(fd_m, "w", encoding="utf-8") as mfh:
                        mfh.write(json.dumps(clean_meta, indent=2, ensure_ascii=False))
                    os.replace(str(tmp_meta), str(meta_sidecar))
                finally:
                    for p_clean in (tmp_png, clean_tmp_png, tmp_meta):
                        if p_clean is not None and p_clean.exists():
                            try:
                                p_clean.unlink()
                            except OSError:
                                pass
                cache[gid] = {
                    "hash": h,
                    "png_rel_path": rel_png,
                    "backend": resolved_bk,
                    "render_meta": clean_meta,
                }
                rendered_groups.append(gid)
                group_pngs[gid] = out_png

    # 5. Build Layered SVG (NOTE: layer_badges is strictly ABOVE layer_3d_or_2d_assets!)
    W, H = float(eff["meta"]["canvas_mm"]["width"]), float(eff["meta"]["canvas_mm"]["height"])
    svg = ET.Element(
        "svg",
        {"xmlns": "http://www.w3.org/2000/svg", "width": f"{W}mm", "height": f"{H}mm", "viewBox": f"0 0 {W} {H}"},
    )
    defs = ET.SubElement(svg, "defs")
    marker = ET.SubElement(
        defs, "marker",
        {"id": "sci_arrow", "viewBox": "0 0 10 10", "refX": "8.5", "refY": "5", "markerWidth": "5", "markerHeight": "5", "orient": "auto-start-reverse"},
    )
    ET.SubElement(marker, "path", {"d": "M 0 1.5 L 10 5 L 0 8.5 z", "fill": "#334155"})

    g_bg = ET.SubElement(svg, "g", {"id": "layer_background"})
    g_panels = ET.SubElement(svg, "g", {"id": "layer_panels"})
    g_assets = ET.SubElement(svg, "g", {"id": "layer_3d_or_2d_assets"})
    g_badges = ET.SubElement(svg, "g", {"id": "layer_badges"})  # ABOVE assets -> matches PPTX z-order!
    g_conns = ET.SubElement(svg, "g", {"id": "layer_connectors"})
    g_ann = ET.SubElement(svg, "g", {"id": "layer_annotations"})
    g_labels = ET.SubElement(svg, "g", {"id": "layer_labels"})
    g_legend = ET.SubElement(svg, "g", {"id": "layer_legend"})

    ET.SubElement(g_bg, "rect", {"x": "0", "y": "0", "width": str(W), "height": str(H), "fill": "#FFFFFF"})

    text_bboxes: List[Tuple[str, BBox]] = []
    conn_label_bboxes: List[Tuple[str, BBox]] = []
    card_bboxes: List[Tuple[str, BBox]] = []
    badge_bboxes: List[Tuple[str, BBox]] = []
    leader_segments: List[Tuple[str, Segment]] = []
    font_sizes_seen: List[float] = []

    append_svg_rich_text(g_labels, W * 0.5, 8.2, eff["meta"]["title"], 9.5, font_sizes_seen, weight="bold")
    text_bboxes.append(("title", estimate_text_bbox_mm(W * 0.5, 8.2, eff["meta"]["title"], 9.5)))

    step_num = 0
    for node in eff["layout"]["nodes"]:
        nid = node["node_id"]
        x, y, w, h = node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]
        if node["kind"] == "scene_group":
            step_num += 1
            gid = node["ref_id"]
            grp = group_map[gid]
            tier = effective_node_evidence_tier(node, group_map, obj_map, entity_map)
            card_bboxes.append((nid, (x, y, x + w, y + h)))

            ET.SubElement(
                g_panels, "rect",
                {"id": f"panel_{nid}", "x": f"{x:.2f}", "y": f"{y:.2f}", "width": f"{w:.2f}", "height": f"{h:.2f}", "rx": "2.4", "fill": "#FFFFFF", "stroke": "#CBD5E1", "stroke-width": "0.35"},
            )
            img_side = min(w - 2.0, h - 12.0)
            img_x, img_y = x + (w - img_side) * 0.5, y + 1.0
            if modality in RASTER_3D_MODALITIES:
                b64 = base64.b64encode(group_pngs[gid].read_bytes()).decode("ascii")
                ET.SubElement(
                    g_assets, "image",
                    {"id": f"asset_{gid}", "x": f"{img_x:.2f}", "y": f"{img_y:.2f}", "width": f"{img_side:.2f}", "height": f"{img_side:.2f}", "href": f"data:image/png;base64,{b64}", "preserveAspectRatio": "xMidYMid meet"},
                )
            else:
                g_assets.append(
                    render_svg_vector2d(
                        grp,
                        obj_map,
                        colors,
                        img_x,
                        img_y,
                        img_side,
                        img_side,
                        modality=modality,
                        evidence_map=evidence_map,
                        entity_map=entity_map,
                        base_dir=resolve_base,
                    )
                )

            # Step number badge in g_badges (above assets)
            ET.SubElement(g_badges, "circle", {"cx": f"{x + 3.4:.2f}", "cy": f"{y + 3.4:.2f}", "r": "2.1", "fill": "#1E293B"})
            append_svg_rich_text(g_badges, x + 3.4, y + 4.2, str(step_num), 7.0, font_sizes_seen, fill="#FFFFFF", weight="bold")
            sb_bb = (x + 1.1, y + 1.1, x + 5.7, y + 5.7)
            text_bboxes.append((f"badge_{nid}", sb_bb))
            badge_bboxes.append((f"badge_{nid}", sb_bb))

            # Evidence tier badge in g_badges (above assets)
            ev_txt, ev_fg, ev_bg = EVIDENCE_BADGE_STYLE[tier]
            ev_w = 13.5 if tier != "data_derived" else 9.0
            ev_x, ev_y = x + w - ev_w - 1.2, y + 1.3
            ET.SubElement(
                g_badges, "rect",
                {"id": f"ev_badge_{nid}", "x": f"{ev_x:.2f}", "y": f"{ev_y:.2f}", "width": f"{ev_w:.2f}", "height": "4.0", "rx": "1.2", "fill": ev_bg, "stroke": ev_fg, "stroke-width": "0.22"},
            )
            append_svg_rich_text(g_badges, ev_x + ev_w * 0.5, ev_y + 2.85, ev_txt, 7.0, font_sizes_seen, fill=ev_fg, weight="bold")
            ev_bb = (ev_x, ev_y, ev_x + ev_w, ev_y + 4.0)
            text_bboxes.append((f"ev_badge_{nid}", ev_bb))
            badge_bboxes.append((f"ev_badge_{nid}", ev_bb))

            ly, sy = y + h - 6.8, y + h - 2.4
            append_svg_rich_text(g_labels, x + w * 0.5, ly, node.get("label", ""), 7.5, font_sizes_seen, weight="bold")
            text_bboxes.append((f"{nid}_label", estimate_text_bbox_mm(x + w * 0.5, ly, node.get("label", ""), 7.5)))
            if node.get("sublabel"):
                append_svg_rich_text(g_labels, x + w * 0.5, sy, node["sublabel"], 7.0, font_sizes_seen, fill="#475569")
                text_bboxes.append((f"{nid}_sub", estimate_text_bbox_mm(x + w * 0.5, sy, node["sublabel"], 7.0)))

        elif node["kind"] == "legend":
            ET.SubElement(
                g_legend, "rect",
                {"id": f"box_{nid}", "x": f"{x:.2f}", "y": f"{y:.2f}", "width": f"{w:.2f}", "height": f"{h:.2f}", "rx": "1.8", "fill": "#F8FAFC", "stroke": "#E2E8F0", "stroke-width": "0.3"},
            )
            items = list(colors.items())
            step_x = (w - 6.0) / max(1, len(items))
            for idx, (k, hex_c) in enumerate(items):
                ix, iy = x + 3.5 + idx * step_x, y + h * 0.5
                ET.SubElement(g_legend, "rect", {"id": f"swatch_{k}", "x": f"{ix:.2f}", "y": f"{iy - 1.7:.2f}", "width": "3.4", "height": "3.4", "rx": "0.6", "fill": hex_c, "stroke": "#334155", "stroke-width": "0.2"})
                pretty = k.replace("_", " ")
                append_svg_rich_text(g_legend, ix + 4.2, iy + 0.9, pretty, 7.0, font_sizes_seen, anchor="start")
                text_bboxes.append((f"legend_{k}", estimate_text_bbox_mm(ix + 4.2, iy + 0.9, pretty, 7.0, anchor="start")))

    for conn in eff["layout"]["connectors"]:
        x1, y1 = _port_coords(node_map[conn["from_node_id"]], conn.get("from_port", "right"))
        x2, y2 = _port_coords(node_map[conn["to_node_id"]], conn.get("to_port", "left"))
        attr = {"id": conn["connector_id"], "x1": f"{x1 + 0.8:.2f}", "y1": f"{y1:.2f}", "x2": f"{x2 - 1.2:.2f}", "y2": f"{y2:.2f}", "stroke": "#334155", "stroke-width": "0.55", "marker-end": "url(#sci_arrow)"}
        if conn.get("style") == "dashed_arrow":
            attr["stroke-dasharray"] = "1.6,1.0"
        ET.SubElement(g_conns, "line", attr)
        mx, my = (x1 + x2) * 0.5, (y1 + y2) * 0.5
        if conn.get("label"):
            append_svg_rich_text(g_conns, mx, my - 2.6, conn["label"], 7.0, font_sizes_seen, weight="bold")
            bb = estimate_text_bbox_mm(mx, my - 2.6, conn["label"], 7.0)
            text_bboxes.append((f"{conn['connector_id']}_lbl", bb))
            conn_label_bboxes.append((f"{conn['connector_id']}_lbl", bb))
        if conn.get("sublabel"):
            append_svg_rich_text(g_conns, mx, my + 4.0, conn["sublabel"], 7.0, font_sizes_seen, fill="#475569")
            bb = estimate_text_bbox_mm(mx, my + 4.0, conn["sublabel"], 7.0)
            text_bboxes.append((f"{conn['connector_id']}_sub", bb))
            conn_label_bboxes.append((f"{conn['connector_id']}_sub", bb))

    for ann in eff["layout"]["annotations"]:
        aid = ann["anchor_id"]
        if aid not in anchor_canvas_mm:
            continue
        ax, ay = anchor_canvas_mm[aid]
        ox, oy = ann["offset_mm"]
        tx, ty = ax + ox, ay + oy
        col = colors.get(ann.get("semantic_color_key", ""), "#1E293B")
        text_col = ann.get("text_color") or col
        ET.SubElement(g_ann, "line", {"id": f"leader_{ann['annotation_id']}", "x1": f"{tx:.2f}", "y1": f"{ty:.2f}", "x2": f"{ax:.2f}", "y2": f"{ay:.2f}", "stroke": col, "stroke-width": "0.4"})
        leader_segments.append((f"leader_{ann['annotation_id']}", (tx, ty, ax, ay)))
        ET.SubElement(g_ann, "circle", {"cx": f"{ax:.2f}", "cy": f"{ay:.2f}", "r": "0.8", "fill": col, "stroke": "#FFFFFF", "stroke-width": "0.25"})
        al = "start" if ox >= 0 else "end"
        append_svg_rich_text(g_ann, tx + (0.6 if ox >= 0 else -0.6), ty + 0.8, ann["text"], 7.0, font_sizes_seen, fill=text_col, anchor=al, weight="bold")
        text_bboxes.append((ann["annotation_id"], estimate_text_bbox_mm(tx, ty + 0.8, ann["text"], 7.0, anchor=al)))

    # 6. Build Native Editable PPTX (matching SVG z-order, dashed arrows, evidence badges, and native 2D shapes)
    prs = Presentation()
    prs.slide_width, prs.slide_height = Mm(W), Mm(H)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    tb = slide.shapes.add_textbox(Mm(4.0), Mm(2.0), Mm(W - 8.0), Mm(8.0))
    add_pptx_rich_text(tb.text_frame, eff["meta"]["title"], 10.0, font_sizes_seen, bold=True)

    pptx_node_shapes: Dict[str, Any] = {}
    pptx_step_num = 0
    for node in eff["layout"]["nodes"]:
        nid = node["node_id"]
        x, y, w, h = node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]
        if node["kind"] == "scene_group":
            pptx_step_num += 1
            gid = node["ref_id"]
            grp = group_map[gid]
            tier = effective_node_evidence_tier(node, group_map, obj_map, entity_map)
            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(x), Mm(y), Mm(w), Mm(h))
            card.name = nid
            card.adjustments[0] = 0.06
            strip_pptx_shadow(card)
            card.fill.solid()
            card.fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            card.line.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)
            card.line.width = Pt(0.65)
            pptx_node_shapes[nid] = card

            img_side = min(w - 2.0, h - 12.0)
            img_x, img_y = x + (w - img_side) * 0.5, y + 1.0
            if modality in RASTER_3D_MODALITIES:
                pic = slide.shapes.add_picture(str(group_pngs[gid]), Mm(img_x), Mm(img_y), width=Mm(img_side), height=Mm(img_side))
                pic.name = f"asset_{gid}"
            else:
                render_pptx_vector2d(
                    slide,
                    grp,
                    obj_map,
                    colors,
                    img_x,
                    img_y,
                    img_side,
                    img_side,
                    modality=modality,
                    evidence_map=evidence_map,
                    entity_map=entity_map,
                    base_dir=resolve_base,
                )

            pill = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(x + 1.4), Mm(y + 1.4), Mm(4.2), Mm(4.2))
            pill.name = f"badge_{nid}"
            strip_pptx_shadow(pill)
            pill.fill.solid()
            pill.fill.fore_color.rgb = RGBColor(0x1E, 0x29, 0x3B)
            pill.line.fill.background()
            pill.text_frame.margin_left = pill.text_frame.margin_right = pill.text_frame.margin_top = pill.text_frame.margin_bottom = 0
            add_pptx_rich_text(pill.text_frame, str(pptx_step_num), 7.0, font_sizes_seen, color_hex="#FFFFFF", bold=True)

            ev_txt, ev_fg, ev_bg = EVIDENCE_BADGE_STYLE[tier]
            ev_w = 13.5 if tier != "data_derived" else 9.0
            ev_sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(x + w - ev_w - 1.2), Mm(y + 1.3), Mm(ev_w), Mm(4.0))
            ev_sh.name = f"ev_badge_{nid}"
            ev_sh.adjustments[0] = 0.28
            strip_pptx_shadow(ev_sh)
            ev_sh.fill.solid()
            ev_sh.fill.fore_color.rgb = RGBColor(*hex_to_rgb(ev_bg))
            ev_sh.line.color.rgb = RGBColor(*hex_to_rgb(ev_fg))
            ev_sh.line.width = Pt(0.45)
            ev_sh.text_frame.margin_left = ev_sh.text_frame.margin_right = ev_sh.text_frame.margin_top = ev_sh.text_frame.margin_bottom = 0
            add_pptx_rich_text(ev_sh.text_frame, ev_txt, 7.0, font_sizes_seen, color_hex=ev_fg, bold=True)

            ltb = slide.shapes.add_textbox(Mm(x + 0.5), Mm(y + h - 10.5), Mm(w - 1.0), Mm(9.5))
            ltb.name = f"label_{nid}"
            ltb.text_frame.word_wrap = True
            ltb.text_frame.margin_top = ltb.text_frame.margin_bottom = Mm(0.2)
            add_pptx_rich_text(ltb.text_frame, node.get("label", ""), 7.5, font_sizes_seen, bold=True, first_para=True)
            if node.get("sublabel"):
                add_pptx_rich_text(ltb.text_frame, node["sublabel"], 7.0, font_sizes_seen, color_hex="#475569", first_para=False)

        elif node["kind"] == "legend":
            lbox = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(x), Mm(y), Mm(w), Mm(h))
            lbox.name = nid
            lbox.adjustments[0] = 0.14
            strip_pptx_shadow(lbox)
            lbox.fill.solid()
            lbox.fill.fore_color.rgb = RGBColor(0xF8, 0xFA, 0xFC)
            lbox.line.color.rgb = RGBColor(0xE2, 0xE8, 0xF0)
            lbox.line.width = Pt(0.6)
            items = list(colors.items())
            step_x = (w - 6.0) / max(1, len(items))
            for idx, (k, hex_c) in enumerate(items):
                ix, iy = x + 3.5 + idx * step_x, y + h * 0.5 - 1.8
                sw = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(ix), Mm(iy), Mm(3.6), Mm(3.6))
                sw.name = f"swatch_{k}"
                sw.adjustments[0] = 0.2
                strip_pptx_shadow(sw)
                sw.fill.solid()
                sw.fill.fore_color.rgb = RGBColor(*hex_to_rgb(hex_c))
                sw.line.color.rgb = RGBColor(0x33, 0x41, 0x55)
                sw.line.width = Pt(0.5)
                st = slide.shapes.add_textbox(Mm(ix + 3.8), Mm(iy - 1.2), Mm(step_x - 4.0), Mm(6.2))
                st.text_frame.margin_left, st.text_frame.margin_right = Mm(0.4), Mm(0.2)
                st.text_frame.word_wrap = False
                add_pptx_rich_text(st.text_frame, k.replace("_", " "), 7.0, font_sizes_seen, align=PP_ALIGN.LEFT)

    for conn in eff["layout"]["connectors"]:
        x1, y1 = _port_coords(node_map[conn["from_node_id"]], conn.get("from_port", "right"))
        x2, y2 = _port_coords(node_map[conn["to_node_id"]], conn.get("to_port", "left"))
        c_sh = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(x1), Mm(y1), Mm(x2), Mm(y2))
        c_sh.name = conn["connector_id"]
        c_sh.line.color.rgb = RGBColor(0x33, 0x41, 0x55)
        c_sh.line.width = Pt(1.25)
        ln = c_sh.line._get_or_add_ln()
        if conn.get("style") == "dashed_arrow":
            lxml_et.SubElement(ln, "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")
        te = lxml_et.SubElement(ln, "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd")
        te.set("type", "triangle")
        te.set("w", "med")
        te.set("len", "med")
        if conn["from_node_id"] in pptx_node_shapes and conn["to_node_id"] in pptx_node_shapes:
            c_sh.begin_connect(pptx_node_shapes[conn["from_node_id"]], _port_idx_pptx(conn.get("from_port", "right")))
            c_sh.end_connect(pptx_node_shapes[conn["to_node_id"]], _port_idx_pptx(conn.get("to_port", "left")))

        mx, my, gw = (x1 + x2) * 0.5, (y1 + y2) * 0.5, max(12.0, abs(x2 - x1) - 1.0)
        if conn.get("label"):
            ct = slide.shapes.add_textbox(Mm(mx - gw * 0.5), Mm(my - 6.8), Mm(gw), Mm(5.2))
            ct.name = f"lbl_{conn['connector_id']}"
            ct.text_frame.margin_left = ct.text_frame.margin_right = Mm(0.2)
            add_pptx_rich_text(ct.text_frame, conn["label"], 7.0, font_sizes_seen, bold=True)
        if conn.get("sublabel"):
            cb = slide.shapes.add_textbox(Mm(mx - gw * 0.5), Mm(my + 1.2), Mm(gw), Mm(5.2))
            cb.name = f"sub_{conn['connector_id']}"
            cb.text_frame.margin_left = cb.text_frame.margin_right = Mm(0.2)
            add_pptx_rich_text(cb.text_frame, conn["sublabel"], 7.0, font_sizes_seen, color_hex="#475569")

    for ann in eff["layout"]["annotations"]:
        aid = ann["anchor_id"]
        if aid not in anchor_canvas_mm:
            continue
        ax, ay = anchor_canvas_mm[aid]
        ox, oy = ann["offset_mm"]
        tx, ty = ax + ox, ay + oy
        col_hex = colors.get(ann.get("semantic_color_key", ""), "#1E293B")
        text_hex = ann.get("text_color") or col_hex
        rgb = RGBColor(*hex_to_rgb(col_hex))
        ldr = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(tx), Mm(ty), Mm(ax), Mm(ay))
        ldr.name = f"leader_{ann['annotation_id']}"
        ldr.line.color.rgb = rgb
        ldr.line.width = Pt(0.9)
        dot = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(ax - 0.8), Mm(ay - 0.8), Mm(1.6), Mm(1.6))
        dot.name = f"dot_{ann['annotation_id']}"
        strip_pptx_shadow(dot)
        dot.fill.solid()
        dot.fill.fore_color.rgb = rgb
        dot.line.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        atb = slide.shapes.add_textbox(Mm(tx - (0 if ox >= 0 else 20)), Mm(ty - 2.6), Mm(20.0), Mm(5.2))
        atb.name = f"ann_{ann['annotation_id']}"
        atb.text_frame.margin_left = atb.text_frame.margin_right = Mm(0.3)
        atb.text_frame.margin_top = atb.text_frame.margin_bottom = Mm(0.2)
        atb.text_frame.word_wrap = False
        add_pptx_rich_text(atb.text_frame, ann["text"], 7.0, font_sizes_seen, color_hex=text_hex, bold=True, align=PP_ALIGN.LEFT if ox >= 0 else PP_ALIGN.RIGHT)

    # 7. Hard layout, canvas bounds & leader-vs-badge intersection check (FAIL-FAST!)
    min_font_req = float(eff["constraints"]["hard"].get("min_font_pt", 7.0))
    violations = _check_nodes_in_canvas(eff) + check_layout_hard_constraints(
        text_bboxes, conn_label_bboxes, card_bboxes, badge_bboxes, leader_segments, font_sizes_seen, min_font_req
    )
    if violations:
        raise ValueError("HARD_CONSTRAINT_FAIL:\n" + "\n".join(violations))

    # 8. Project-level atomic multi-file commit with full rollback on mid-commit failure
    svg_buf = io.BytesIO()
    ET.ElementTree(svg).write(svg_buf, encoding="utf-8", xml_declaration=True)
    svg_bytes = svg_buf.getvalue()

    pptx_buf = io.BytesIO()
    prs.save(pptx_buf)
    pptx_bytes = pptx_buf.getvalue()

    ir_bytes = json.dumps(work_ir, indent=2, ensure_ascii=False).encode("utf-8")

    svg_path = project_dir / "figure_editable.svg"
    pptx_path = project_dir / "figure_editable.pptx"
    ir_path = project_dir / "figure_ir.json"

    staged: Dict[Path, bytes] = {
        svg_path: svg_bytes,
        pptx_path: pptx_bytes,
        ir_path: ir_bytes,
    }
    if pending_lock_digests is not None:
        staged[project_dir / ".locks.json"] = serialize_out_of_band_locks(pending_lock_digests)

    atomic_commit_files(staged, expected_ir_sha256=expected_ir_sha256, ir_path=ir_path)

    ir["anchors"] = work_ir["anchors"]
    ir.setdefault("edit_state", {})["render_cache"] = work_ir["edit_state"]["render_cache"]

    return {
        "svg_path": str(svg_path),
        "pptx_path": str(pptx_path),
        "ir_path": str(ir_path),
        "svg_sha256": hashlib.sha256(svg_bytes).hexdigest()[:16],
        "pptx_sha256": hashlib.sha256(pptx_bytes).hexdigest()[:16],
        "modality": modality,
        "rendered_groups": rendered_groups,
        "cached_groups": cached_groups,
        "anchor_canvas_mm": {k: [round(v[0], 2), round(v[1], 2)] for k, v in anchor_canvas_mm.items()},
        "hard_constraints": {"min_font_pt_seen": min(font_sizes_seen), "violations": []},
        "compile_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }
