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
import math
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple
from xml.etree import ElementTree as ET

from lxml import etree as lxml_et
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Mm, Pt

from sci_fig.backends.blender_native import (
    build_native_scene_payload, group_requires_blender_native, is_native_blender_node,
)
from sci_fig.backends.capabilities import probe_capabilities, select_render_backend
from sci_fig.backends.crystal_layout import estimate_analytic_sphere_count
from sci_fig.backends.geometry_python import build_scene_group_glb
from sci_fig.backends.lookdev import has_material_presets, resolve_lookdev
from sci_fig.backends.material_library import resolve_slot_material
from sci_fig.backends.molecule_adapter import resolve_anchor_local_3d
from sci_fig.backends.render_engines import (
    RENDER_QUALITY_PRESETS,
    render_with_blender_cpu,
    render_with_jolteon_cpu,
    resolve_quality_settings,
)
from sci_fig.backends.render_ospray import render_scene_ir_with_ospray
from sci_fig.backends.render_scene_ir import build_render_scene_ir
from sci_fig.backends.render_vector2d import (
    _embed_svg_blip_with_png_fallback,
    project_anchor_vector2d,
    render_pptx_vector2d,
    render_svg_vector2d,
    strip_pptx_shadow,
)
from sci_fig.compositor.atomic import atomic_commit_files
from sci_fig.compositor.cache import (
    compute_geometry_hash,
    compute_group_hash,
    get_or_build_cached_external_svg_layer,
    get_or_build_cached_image_layer,
    resolve_open_layer_cache_dir,
    sanitize_render_meta,
    serialize_out_of_band_locks,
    validate_locks_and_apply_overrides,
    verify_png_file,
)
from sci_fig.compositor.chem_text import (
    DEFAULT_FONT_FAMILY,
    add_pptx_rich_text,
    append_svg_rich_text,
    hex_to_rgb,
    normalize_font_family,
    parse_rich_runs,
)
from sci_fig.compositor.chrome import EVIDENCE_CHIP_TEXT, resolve_node_chrome, resolve_node_style
from sci_fig.compositor.layout_guard import (
    BBox,
    Segment,
    check_layout_hard_constraints,
    estimate_text_bbox_mm,
    measure_text_width_mm,
    outside_canvas,
)
from sci_fig.ir.ssot import EVIDENCE_BADGE_STYLE, effective_node_evidence_tier, resolve_ssot_layout
from sci_fig.ir.validator import is_image_group, is_vector_group as _is_vector_group, validate_ir_v1
from sci_fig.compositor.chem_text import with_figure_typography
from sci_fig.compositor.canvas_layout import canvas_marks
from sci_fig.compositor.open_canvas import Picture, mark_bounds, svg_mark, pptx_mark
from sci_fig.compositor.svg_arrows import (
    append_svg_arrow_catmull_rom,
    append_svg_arrow_line,
    append_svg_arrow_polyline,
    append_svg_arrow_quad,
)
from sci_fig.projection import apply_object_transform, project_anchor_to_uv, project_point_3d_to_uv


def _set_alpha(shape, alpha: float) -> None:
    """Set DrawingML fill alpha in the same 0..1 convention as SVG opacity."""
    sp_pr = shape._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}spPr")
    if sp_pr is None:
        return
    solid = sp_pr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}solidFill")
    if solid is None or len(solid) == 0:
        return
    color = solid[0]
    for old in list(color):
        if old.tag.endswith("alpha"):
            color.remove(old)
    lxml_et.SubElement(color, "{http://schemas.openxmlformats.org/drawingml/2006/main}alpha").set(
        "val", str(int(round(max(0.0, min(1.0, alpha)) * 100000)))
    )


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


_SCI_ACRONYMS = {
    "lnp": "LNP",
    "mrna": "mRNA",
    "dna": "DNA",
    "rna": "RNA",
    "peg": "PEG",
    "sei": "SEI",
    "mof": "MOF",
    "cof": "COF",
    "qd": "QD",
    "qds": "QDs",
    "ph": "pH",
    "cu": "Cu",
    "au": "Au",
    "ag": "Ag",
    "pt": "Pt",
    "li": "Li",
    "na": "Na",
    "fe": "Fe",
    "si": "Si",
    "ti": "Ti",
    "co2": "CO_2",
    "h2o": "H_2O",
    "hcooh": "HCOOH",
    "etoh": "EtOH",
}


def _format_legend_label(key: str, style_profile: str) -> str:
    if style_profile == "legacy_card":
        return key.replace("_", " ")
    words = [w for w in key.split("_") if w]
    if not words:
        return key
    out: List[str] = []
    for idx, w in enumerate(words):
        lw = w.lower()
        if lw in _SCI_ACRONYMS:
            out.append(_SCI_ACRONYMS[lw])
        elif idx == 0:
            out.append(w[0].upper() + w[1:].lower())
        else:
            out.append(lw)
    return " ".join(out)


def _resolve_font_family(eff: Dict[str, Any], node: Optional[Dict[str, Any]] = None) -> str:
    base_ff = normalize_font_family(eff.get("meta", {}).get("font_family", DEFAULT_FONT_FAMILY))
    if isinstance(node, dict):
        nst = node.get("style")
        if isinstance(nst, dict) and nst.get("font_family"):
            return normalize_font_family(nst["font_family"])
    return base_ff


def _nudge_port(x: float, y: float, port: str, pad: float) -> Tuple[float, float]:
    """Offset a connector endpoint cleanly along the port's outward normal."""
    if port == "right":
        return (x + pad, y)
    if port == "left":
        return (x - pad, y)
    if port == "bottom":
        return (x, y + pad)
    if port == "top":
        return (x, y - pad)
    return (x, y)


def _offset_connector_endpoints(conn, x1, y1, x2, y2, *, target_pad=1.2):
    start = _nudge_port(x1, y1, conn.get("from_port", "right"), 0.8)
    end = _nudge_port(x2, y2, conn.get("to_port", "left"), target_pad)
    return (*start, *end)


def _curve_bends_horizontally(x1, y1, x2, y2):
    return abs(y2 - y1) > abs(x2 - x1)


def _curve_control(x1, y1, x2, y2, bend):
    if _curve_bends_horizontally(x1, y1, x2, y2):
        return (x1 + x2) / 2 + bend, (y1 + y2) / 2
    return (x1 + x2) / 2, (y1 + y2) / 2 + bend


def _curve_points(x1, y1, x2, y2, bend):
    cx, cy = _curve_control(x1, y1, x2, y2, bend)
    return [((1 - t) ** 2 * x1 + 2 * (1 - t) * t * cx + t * t * x2,
             (1 - t) ** 2 * y1 + 2 * (1 - t) * t * cy + t * t * y2)
            for t in (i / 12 for i in range(13))]


def _reversible_legs(x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    offset = (-0.85 if dx < 0 else 0.85) / length
    nx, ny = dy * offset, -dx * offset
    return ((x1 + nx, y1 + ny, x2 + nx, y2 + ny),
            (x2 - nx, y2 - ny, x1 - nx, y1 - ny))


def _curve_outer_edge(start, end, bend, t_min, t_max, outer):
    delta = end - start
    ts = [t_min, t_max]
    if bend:
        extremum = 0.5 + delta / (4 * bend)
        if t_min < extremum < t_max:
            ts.append(extremum)
    positions = [start + delta * t + 2 * bend * t * (1 - t) for t in ts]
    return outer(positions)


def _connector_labels(conn, x1, y1, x2, y2, font_family):
    if not (conn.get("label") or conn.get("sublabel")):
        return
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    anchor = "middle"
    baselines = (my - 2.6, my + 4.0)
    if conn.get("style") == "curved_arrow":
        tx1, ty1, tx2, ty2 = _offset_connector_endpoints(conn, x1, y1, x2, y2)
        mx = (tx1 + tx2) / 2
        dx, dy = tx2 - tx1, ty2 - ty1
        bend = conn.get("bend_mm", -5.5)
        if _curve_bends_horizontally(tx1, ty1, tx2, ty2):
            baselines = (my + 0.8, my + 4.0)
            # Y varies linearly on a sideways curve. Bound X over the label rows.
            t_min, t_max = sorted((y - ty1) / dy for y in (baselines[0] - 2.4, baselines[1] + 0.8))
            t_min, t_max = max(0.0, min(1.0, t_min)), max(0.0, min(1.0, t_max))
            edge = _curve_outer_edge(tx1, tx2, bend, t_min, t_max, min if bend < 0 else max)
            mx = edge - 2.0 if bend < 0 else edge + 2.0
            anchor = "end" if bend < 0 else "start"
        else:
            widths = [measure_text_width_mm(conn.get(key, ""), 7.0, font_family, bold=key == "label")
                      for key in ("label", "sublabel")]
            dt = min(0.5, (max(widths) / 2 + 0.8) / max(abs(dx), 0.001))
            edge = _curve_outer_edge(ty1, ty2, bend, 0.5 - dt, 0.5 + dt, max if bend > 0 else min)
            if bend > 0:
                baselines = (edge + 3.6, edge + (7.2 if conn.get("label") else 3.6))
            else:
                baselines = (edge - (5.8 if conn.get("sublabel") else 1.6), edge - 1.6)
    elif abs(x2 - x1) < 2 and abs(y2 - y1) >= 2:
        mx += 2.2
        anchor = "start"
        baselines = (my + 0.8, my + 4.0)
    for key, suffix, baseline in zip(("label", "sublabel"), ("lbl", "sub"), baselines):
        if conn.get(key):
            yield key, suffix, conn[key], mx, baseline, anchor


def _add_pptx_connector(slide, name, endpoints, *, dashed=False, arrow=True, elbow=False):
    connector_type = MSO_CONNECTOR.ELBOW if elbow else MSO_CONNECTOR.STRAIGHT
    shape = slide.shapes.add_connector(connector_type, *(Mm(v) for v in endpoints))
    shape.name = name
    strip_pptx_shadow(shape)
    shape.line.color.rgb = RGBColor(0x33, 0x41, 0x55)
    shape.line.width = Pt(1.15)
    ln = shape.line._get_or_add_ln()
    ln.set("cap", "rnd")
    if dashed:
        lxml_et.SubElement(ln, "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash", {"val": "dash"})
    if arrow:
        lxml_et.SubElement(ln, "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd",
                          {"type": "triangle", "w": "med", "len": "med"})
    return shape


def _formula_box_baselines(node: Dict[str, Any], ftxt: str) -> Tuple[float, float]:
    """Compute formula and sublabel baselines with >= 2.2 mm bottom clearance when subscripts exist."""
    y = float(node["y_mm"])
    h = float(node["h_mm"])
    sub_txt = str(node.get("sublabel") or "")
    sub_has_sub = bool(sub_txt) and any(m == "sub" and s for s, m, _ in parse_rich_runs(sub_txt))
    ftxt_has_sub = bool(ftxt) and any(m == "sub" and s for s, m, _ in parse_rich_runs(str(ftxt)))
    if sub_txt:
        sub_clear = 2.4 if sub_has_sub else 2.2
        sy = y + h - sub_clear
        fy = min(y + h * 0.40, sy - 3.6) if h >= 7.5 else y + h * 0.40
        return fy, sy
    fy = y + h * 0.56
    if ftxt_has_sub and h >= 5.0:
        fy = min(fy, y + h - 2.4)
    return fy, y + h - 2.2


def _compute_legend_items_layout(
    x: float,
    y: float,
    w: float,
    h: float,
    colors: Dict[str, str],
    style_profile: str,
    font_family: str,
    cjk_font_family: Optional[str] = None,
) -> List[Dict[str, Any]]:
    items = list(colors.items())
    if not items:
        return []
    if style_profile == "legacy_card":
        step_x = (w - 6.0) / max(1, len(items))
        out = []
        for idx, (k, hex_c) in enumerate(items):
            ix, iy = x + 3.5 + idx * step_x, y + h * 0.5
            out.append({
                "key": k,
                "hex": hex_c,
                "label": _format_legend_label(k, style_profile),
                "swatch_x": ix,
                "swatch_y": iy - 1.7,
                "swatch_size": 3.4,
                "text_x": ix + 4.2,
                "text_y": iy + 0.9,
                "slot_w": step_x - 4.0,
            })
        return out

    # Publication legend: compact swatches + content-balanced horizontal spacing centered cleanly in `w`
    swatch_sz = 2.8
    swatch_text_gap = 1.3
    labels = [_format_legend_label(k, style_profile) for k, _ in items]
    text_ws = [
        estimate_text_bbox_mm(
            0.0, 0.0, lbl, 7.0, anchor="start", font_family=font_family, cjk_font_family=cjk_font_family
        )[2]
        for lbl in labels
    ]
    item_ws = [swatch_sz + swatch_text_gap + tw for tw in text_ws]
    n = len(items)
    gap = 6.2
    total_w = sum(item_ws) + gap * max(0, n - 1)
    max_usable = max(10.0, w - 4.0)
    if total_w > max_usable and n > 1:
        gap = max(2.2, (max_usable - sum(item_ws)) / float(n - 1))
        total_w = sum(item_ws) + gap * (n - 1)
    start_x = x + max(2.0, (w - total_w) * 0.5)
    iy = y + h * 0.52
    out = []
    cur_x = start_x
    for (k, hex_c), lbl, tw, iw in zip(items, labels, text_ws, item_ws):
        out.append({
            "key": k,
            "hex": hex_c,
            "label": lbl,
            "swatch_x": cur_x,
            "swatch_y": iy - swatch_sz * 0.5,
            "swatch_size": swatch_sz,
            "text_x": cur_x + swatch_sz + swatch_text_gap,
            "text_y": iy + 0.85,
            "slot_w": tw + 2.5,
        })
        cur_x += iw + gap
    return out


def _circle_tangent_point(px: float, py: float, cx: float, cy: float, r: float, upper: bool) -> Tuple[float, float]:
    """Exact geometric tangent point from exterior point (px, py) to circle (cx, cy, r)."""
    dx, dy = px - cx, py - cy
    d = math.hypot(dx, dy)
    if d <= r + 1e-4:
        return (cx - r, cy - r * 0.5 if upper else cy + r * 0.5)
    a = math.atan2(dy, dx)
    b = math.acos(max(-0.999, min(0.999, r / d)))
    t1 = (cx + r * math.cos(a + b), cy + r * math.sin(a + b))
    t2 = (cx + r * math.cos(a - b), cy + r * math.sin(a - b))
    return t1 if ((t1[1] <= t2[1]) == upper) else t2


def _should_show_auto_title(eff: Dict[str, Any], style_profile: str) -> bool:
    """Suppress legacy top PPT title banner when an explicit title node exists, in advanced_materials, or in top-flush editorial layouts."""
    nodes = eff["layout"]["nodes"]
    if any(n.get("kind") == "title" for n in nodes):
        return False
    if style_profile == "advanced_materials":
        return False
    if style_profile != "legacy_card" and any(float(n.get("y_mm", 99.0)) < 10.0 for n in nodes):
        return False
    return True


def _resolve_group_preferred_backend(group: Dict[str, Any], obj_map: Dict[str, Dict[str, Any]], global_backend: str) -> str:
    """Honor explicit node preferred_render_backend when global_backend == 'auto', and route non-square 3D to Blender."""
    if global_backend != "auto":
        return global_backend
    prefs = {
        obj_map[oid].get("preferred_render_backend", "auto")
        for oid in group["member_object_ids"]
        if obj_map[oid].get("preferred_render_backend", "auto") != "auto"
    }
    if len(prefs) > 1:
        raise ValueError(f"BACKEND_CONFLICT scene_group '{group['group_id']}' has conflicting member preferred_render_backend: {sorted(prefs)}")
    if prefs:
        return next(iter(prefs))
    res = group.get("camera", {}).get("resolution")
    if isinstance(res, list) and len(res) == 2 and res[0] != res[1]:
        return "blender"
    return "auto"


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


def _select_group_render_backend(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    evidence_map: Dict[str, Dict[str, Any]],
    preferred_backend: str,
    lookdev_cfg: Optional[Dict[str, Any]],
    has_transparent: bool,
    caps: Dict[str, Any],
    *,
    base_dir: Optional[Path] = None,
    sphere_count: Optional[int] = None,
) -> str:
    group_pref = _resolve_group_preferred_backend(group, obj_map, preferred_backend)
    if (group_requires_blender_native(group, obj_map) or has_material_presets(lookdev_cfg)
            or (lookdev_cfg or {}).get("ground_shadow") or (lookdev_cfg or {}).get("rig") == "journal_softbox"):
        if group_pref not in ("auto", "blender"):
            raise ValueError(f"BACKEND_UNSUPPORTED_FEATURE '{group_pref}' cannot render Blender features in {group['group_id']}")
        render = caps.get("render", {})
        if not any(render.get(key, {}).get("available") for key in ("blender_cpu", "bpy_module")):
            raise RuntimeError(f"BACKEND_UNAVAILABLE {group['group_id']} requires Blender Cycles (blender.exe or bpy)")
        return "blender_cpu"
    if sphere_count is None:
        sphere_count, _ = estimate_analytic_sphere_count(
            group, obj_map, entity_map, evidence_map, base_dir=base_dir
        )
    has_shadow_catcher = group.get("shadow_catcher_z") is not None
    ld = lookdev_cfg if isinstance(lookdev_cfg, dict) else {}
    has_sss_lookdev = float(ld.get("subsurface_weight", 0.0) or 0.0) > 1e-4 or ld.get("preset") in (
        "bio_translucent",
        "molecular_satin",
    )
    return select_render_backend(
        group_pref,
        has_transparent,
        caps=caps,
        analytic_sphere_count=int(sphere_count),
        has_shadow_catcher=has_shadow_catcher,
        has_sss_lookdev=has_sss_lookdev,
    )


def make_default_render_fn(
    preferred_backend: str = "auto",
    samples: Optional[int] = None,
    base_dir: Optional[Path] = None,
    probe_anchors: Optional[Dict[str, Dict[str, List[float]]]] = None,
    overlay_ray_probes: Optional[Dict[str, Dict[str, List[List[float]]]]] = None,
    caps: Optional[Dict[str, Any]] = None,
    visual_direction_lookdev: Optional[Dict[str, Any]] = None,
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
    *,
    quality: str = "publication",
    cycles_runtime: str = "auto",
    persistent: Optional[bool] = None,
):
    """Default production group renderer combining decoupled Geometry Cache + Cycles (bpy/Blender) & Jolteon routing."""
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
        geom_hash = compute_geometry_hash(
            group, obj_map, entity_map, evidence_map, colors, ext_map=ext_map
        )
        glb_path = stem.parent / f"{group['group_id']}_geom_{geom_hash}.glb"
        geom_meta_path = stem.parent / f"{group['group_id']}_geom_{geom_hash}.geom.json"
        blend_path = stem.with_suffix(".blend")

        probes = probe_anchors.get(group["group_id"]) if probe_anchors else None
        group_overlay_probes = overlay_ray_probes.get(group["group_id"]) if overlay_ray_probes else None
        lookdev_cfg = resolve_lookdev(visual_direction_lookdev, group.get("lighting"))
        sphere_cnt, all_analytic = estimate_analytic_sphere_count(
            group, obj_map, entity_map, evidence_map, base_dir=base_dir
        )
        chosen_pre = _select_group_render_backend(
            group,
            obj_map,
            entity_map,
            evidence_map,
            preferred_backend,
            lookdev_cfg,
            _group_likely_transparent(group, obj_map),
            caps,
            base_dir=base_dir,
            sphere_count=sphere_cnt,
        )

        # Analytic fast path: skip slow triangle tessellation + .glb export for >2000 analytic spheres routed to OSPRay
        if chosen_pre == "ospray_cpu" and all_analytic and sphere_cnt > 2000:
            scene_ir = build_render_scene_ir(
                group,
                obj_map,
                entity_map,
                evidence_map,
                colors,
                lookdev=lookdev_cfg,
                glb_path=None,
                base_dir=base_dir,
                quality=quality,
                samples=samples,
                probe_points_3d=probes,
                prefer_analytic=True,
                ext_map=ext_map,
                allow_extensions=allow_extensions,
                trust_mode=trust_mode,
                approval_registry_path=approval_registry_path,
            )
            r_meta = render_scene_ir_with_ospray(scene_ir, out_png)
            mesh_meta = {
                "has_transparent_materials": bool(scene_ir.has_transparent_materials),
                "parts_count": len(scene_ir.sphere_batches) + len(scene_ir.meshes),
                "analytic_spheres": int(sphere_cnt),
                "skipped_glb_for_analytic": True,
                "geometry_hash": geom_hash,
                "geometry_cache_hit": False,
            }
            return {"mesh": mesh_meta, "render": r_meta}

        native_scene = build_native_scene_payload(group, obj_map, entity_map, colors)
        glb_ids = [oid for oid in group["member_object_ids"] if not is_native_blender_node(obj_map[oid])]
        glb_group = {**group, "member_object_ids": glb_ids} if native_scene else group
        glb_settings = {}
        for oid in glb_ids:
            obj = obj_map[oid]
            if obj["generator"] == "external_mesh":
                glb_settings[oid] = {"external_mesh": True}
            if "material_preset" in obj or obj.get("modifiers"):
                settings = {"modifiers": obj.get("modifiers", []), "seed": obj.get("seed", 0)}
                if "material_preset" in obj:
                    settings["resolved_material"] = resolve_slot_material(
                        obj["material_preset"], obj.get("material_overrides"))
                glb_settings[oid] = settings
            if obj["generator"] == "crystal_cif" and "polyhedra" in obj["params"]:
                spec = obj["params"]["polyhedra"]
                settings = glb_settings.setdefault(oid, {})
                settings["part_materials"] = {
                    "coordination_faces": resolve_slot_material(spec["material_preset"])
                }
        if glb_settings:
            lookdev_cfg = {**(lookdev_cfg or {}), "glb_objects": glb_settings}
        geometry_cache_hit = False
        mesh_meta: Optional[Dict[str, Any]] = None
        if not glb_ids:
            glb_path = None
            mesh_meta = {"members_count": 0, "parts_count": 0, "has_transparent_materials": False}
        elif glb_path.is_file() and glb_path.stat().st_size > 0 and geom_meta_path.is_file():
            # Enforce Extension Mode trust boundary BEFORE accepting cached geometry for any ext: member
            ext_members = [
                obj_map[oid]
                for oid in group["member_object_ids"]
                if isinstance(obj_map[oid].get("generator"), str) and obj_map[oid]["generator"].startswith("ext:")
            ]
            if ext_members:
                if not allow_extensions:
                    raise PermissionError(
                        "EXT_DISABLED Extension Mode is disabled by default; pass `--allow-extensions` (CLI) "
                        "or start MCP with `--enable-extensions` + human-approved SHA-256."
                    )
                for em in ext_members:
                    eid = em["generator"][4:]
                    if not ext_map or eid not in ext_map:
                        raise ValueError(f"EXT_UNKNOWN extension '{eid}' is not declared in IR extensions")
                if trust_mode == "mcp":
                    from sci_fig.backends.extension_runner import is_extension_approved

                    for em in ext_members:
                        eid = em["generator"][4:]
                        spec = ext_map[eid]
                        sha = str(spec.get("sha256", "")).lower()
                        if not sha or not is_extension_approved(sha, registry_path=approval_registry_path):
                            raise PermissionError(
                                f"EXT_PENDING_APPROVAL extension '{eid}' (sha256={sha}) is not approved in MCP registry"
                            )
            try:
                loaded_gm = json.loads(geom_meta_path.read_text(encoding="utf-8"))
                if isinstance(loaded_gm, dict) and "has_transparent_materials" in loaded_gm:
                    mesh_meta = loaded_gm
                    geometry_cache_hit = True
            except Exception:
                mesh_meta = None

        if mesh_meta is None:
            fd_g, tmp_g_name = tempfile.mkstemp(prefix=f"{group['group_id']}_geom_{geom_hash}.", suffix=".tmp.glb", dir=str(stem.parent))
            os.close(fd_g)
            tmp_glb = Path(tmp_g_name)
            fd_gm, tmp_gm_name = tempfile.mkstemp(prefix=f"{group['group_id']}_geom_{geom_hash}.", suffix=".tmp.geom.json", dir=str(stem.parent))
            os.close(fd_gm)
            tmp_gm = Path(tmp_gm_name)
            try:
                mesh_meta = build_scene_group_glb(
                    glb_group,
                    obj_map,
                    entity_map,
                    evidence_map,
                    colors,
                    tmp_glb,
                    base_dir=base_dir,
                    ext_map=ext_map,
                    allow_extensions=allow_extensions,
                    trust_mode=trust_mode,
                    approval_registry_path=approval_registry_path,
                )
                tmp_gm.write_text(json.dumps(mesh_meta, indent=2, ensure_ascii=False), encoding="utf-8")
                os.replace(str(tmp_glb), str(glb_path))
                os.replace(str(tmp_gm), str(geom_meta_path))
            finally:
                for p_clean in (tmp_glb, tmp_gm):
                    if p_clean.exists():
                        try:
                            p_clean.unlink()
                        except OSError:
                            pass

        mesh_meta = dict(mesh_meta)
        if native_scene:
            mesh_meta["members_count"] = len(group["member_object_ids"])
            mesh_meta["parts_count"] = mesh_meta.get("parts_count", 0) + sum(
                len(o["params"].get("layers", o["params"].get("instances", []))) for o in native_scene["objects"])
            mesh_meta["has_transparent_materials"] |= native_scene["has_transparent_materials"]
        slots = (lookdev_cfg or {}).get("materials", {})
        if any(s.get("resolved_material", {}).get("is_transparent")
               for source in (glb_settings, slots) for s in source.values()):
            mesh_meta["has_transparent_materials"] = True
        mesh_meta["geometry_hash"] = geom_hash
        mesh_meta["geometry_cache_hit"] = geometry_cache_hit

        chosen = _select_group_render_backend(
            group,
            obj_map,
            entity_map,
            evidence_map,
            preferred_backend,
            lookdev_cfg,
            bool(mesh_meta["has_transparent_materials"]),
            caps,
            base_dir=base_dir,
            sphere_count=sphere_cnt,
        )
        if chosen == "blender_cpu":
            r_meta = render_with_blender_cpu(
                glb_path,
                group["camera"],
                out_png,
                samples=samples,
                shadow_catcher_z=group.get("shadow_catcher_z"),
                save_blend=blend_path,
                probe_points_3d=probes,
                lookdev=lookdev_cfg,
                quality=quality,
                runtime=cycles_runtime,
                persistent=persistent,
                native_scene=native_scene,
                overlay_ray_probes=group_overlay_probes,
            )
        elif chosen == "ospray_cpu":
            scene_ir = build_render_scene_ir(
                group,
                obj_map,
                entity_map,
                evidence_map,
                colors,
                lookdev=lookdev_cfg,
                glb_path=glb_path,
                base_dir=base_dir,
                quality=quality,
                samples=samples,
                probe_points_3d=probes,
                prefer_analytic=True,
                ext_map=ext_map,
                allow_extensions=allow_extensions,
                trust_mode=trust_mode,
                approval_registry_path=approval_registry_path,
            )
            r_meta = render_scene_ir_with_ospray(scene_ir, out_png)
        elif chosen == "jolteon_cpu":
            r_meta = render_with_jolteon_cpu(
                glb_path,
                group["camera"],
                out_png,
                has_transparent_materials=mesh_meta["has_transparent_materials"],
                mode="pt",
                spp=8 if quality == "draft" else 16,
            )
            r_meta["quality"] = quality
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


def _build_node_chrome_map(
    eff: Dict[str, Any],
    group_map: Dict[str, Dict[str, Any]],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    quality: str = "publication",
) -> Dict[str, Dict[str, Any]]:
    style_profile = eff["meta"].get("style_profile", "legacy_card")
    global_mod = eff.get("visual_direction", {}).get("modality", "hybrid_3d")
    out: Dict[str, Dict[str, Any]] = {}
    crops = {c["to_node_id"]: c["zoom_box_uv"] for c in eff["layout"]["connectors"] if c.get("crop_source")}
    step_num = 0
    for node in eff["layout"]["nodes"]:
        if node.get("kind") == "scene_group":
            step_num += 1
            tier = effective_node_evidence_tier(node, group_map, obj_map, entity_map)
            cam_ar: Optional[float] = None
            crop = None
            gid = node.get("ref_id")
            image_params = None
            is_vec_grp = global_mod in VECTOR_MODALITIES
            if gid and gid in group_map:
                is_vec_grp = _is_vector_group(group_map[gid], obj_map, global_mod)
                if is_image_group(group_map[gid], obj_map):
                    image_params = obj_map[group_map[gid]["member_object_ids"][0]]["params"]
                    is_vec_grp = True
                res = group_map[gid].get("camera", {}).get("resolution")
                if not is_vec_grp and isinstance(res, list) and len(res) == 2 and float(res[1]) > 0:
                    cam_ar = float(res[0]) / float(res[1])
                if node["node_id"] in crops:
                    if is_vec_grp or not res:
                        raise ValueError("CROP_INVALID requires a raster scene with explicit resolution")
                    w, h = resolve_quality_settings(group_map[gid]["camera"], quality=quality)["resolution"]
                    x0, y0, x1, y1 = [round(v*s) for v, s in zip(crops[node["node_id"]], (w, h, w, h))]
                    if x1 <= x0 or y1 <= y0:
                        raise ValueError("CROP_INVALID selection contains no whole pixels")
                    cam_ar = (x1-x0) / (y1-y0)
                    crop = ((x0, y0, x1, y1), (w, h))
            out[node["node_id"]] = resolve_node_chrome(
                node, style_profile, step_num, tier, camera_aspect=cam_ar, is_vector=is_vec_grp, image_params=image_params
            )
            # A bare layered SVG shares the canvas coordinate system with images
            # and native marks. Leave aspect fitting to place_external_svg.
            ch = out[node["node_id"]]
            if ("z_index" in node and ch["asset_fit"] == "fill"
                    and all(ch[k] == "none" for k in ("chrome", "label_position", "numbering", "evidence_display"))
                    and gid in group_map and len(group_map[gid]["member_object_ids"]) == 1
                    and obj_map[group_map[gid]["member_object_ids"][0]]["generator"] == "external_svg"):
                ch["img_rect"] = tuple(node[k] for k in ("x_mm", "y_mm", "w_mm", "h_mm"))
            if crop:
                out[node["node_id"]]["crop"] = crop
    return out


def _anchor_panels(nodes, chrome):
    # Crops reuse their parent's group but never take ownership of its labels.
    return {n["ref_id"]: n for n in nodes if n["kind"] == "scene_group" and "crop" not in chrome[n["node_id"]]}


def _canvas_position(ch, u, v, anchor_id):
    if "crop" in ch:
        (x0, y0, x1, y1), (w, h) = ch["crop"]
        u, v = (u*w-x0)/(x1-x0), (v*h-y0)/(y1-y0)
        if not (0 <= u <= 1 and 0 <= v <= 1):
            raise ValueError(f"CROP_INVALID anchor {anchor_id} outside selected pixels")
    x, y, width, height = ch["img_rect"]
    return x + u*width, y + v*height


def _crop_png(path, crop):
    box, size = crop
    buf = io.BytesIO()
    with Image.open(path) as image:
        if image.size != size:
            raise ValueError(f"CROP_INVALID expected source size {size}, got {image.size}")
        image.crop(box).save(buf, format="PNG")
    return buf.getvalue()


def _zoom_bounds(conn, chrome):
    x, y, width, height = chrome[conn["from_node_id"]]["img_rect"]
    if conn.get("crop_source"):
        (x0, y0, x1, y1), (w, h) = chrome[conn["to_node_id"]]["crop"]
        u0, v0, u1, v1 = x0/w, y0/h, x1/w, y1/h
    else:
        u0, v0, u1, v1 = conn.get("zoom_box_uv") or [0.55, 0.25, 0.88, 0.62]
    return x + u0*width, y + v0*height, x + u1*width, y + v1*height


def _annotation_label(tx, ty, ox, ann, font, canvas, boxes, violations):
    """Measure at the drawn baseline, including the gap from the leader tip."""
    x, y = tx + (0.6 if ox >= 0 else -0.6), ty + 0.8
    align = "start" if ox >= 0 else "end"
    box = estimate_text_bbox_mm(x, y, ann["text"], 7.0, anchor=align, font_family=font)
    boxes.append((ann["annotation_id"], box))
    if outside_canvas(box, canvas["width"], canvas["height"]):
        violations.append(f"annotation_out_of_canvas: {ann['annotation_id']} estimated bounds {box}")
    return x, y, align


def _project_world_point_uv(world_3d: Sequence[float], camera: Dict[str, Any]) -> Tuple[float, float]:
    res = camera["resolution"]
    aspect = float(res[0]) / float(res[1])
    if camera.get("projection") == "orthographic":
        import numpy as _np

        p = _np.asarray(world_3d, dtype=_np.float64)
        e = _np.asarray(camera["eye"], dtype=_np.float64)
        t = _np.asarray(camera["target"], dtype=_np.float64)
        u_vec = _np.asarray(camera.get("up", [0.0, 0.0, 1.0]), dtype=_np.float64)
        fwd = t - e
        dist_et = max(1e-4, float(_np.linalg.norm(fwd)))
        forward = fwd / dist_et
        right = _np.cross(forward, u_vec)
        right = right / float(_np.linalg.norm(right))
        true_up = _np.cross(right, forward)
        rel = p - t
        x_cam = float(_np.dot(rel, right))
        y_cam = float(_np.dot(rel, true_up))
        ortho_h = 2.0 * dist_et * math.tan(math.radians(float(camera.get("fov_deg", 32.0))) * 0.5)
        ortho_scale = ortho_h * max(1.0, aspect)
        if aspect >= 1.0:
            half_w = 0.5 * ortho_scale
            half_h = half_w / aspect
        else:
            half_h = 0.5 * ortho_scale
            half_w = half_h * aspect
        u = 0.5 * (x_cam / half_w + 1.0)
        v = 0.5 * (1.0 - y_cam / half_h)
        return (round(u, 5), round(v, 5))
    u, v, _ = project_point_3d_to_uv(
        world_3d,
        eye=camera["eye"],
        target=camera["target"],
        up=camera.get("up", [0.0, 0.0, 1.0]),
        fov_deg=float(camera["fov_deg"]),
        aspect=aspect,
    )
    return (u, v)


def _sample_3d_polyline(world_pts: List[List[float]], steps_per_seg: int = 12) -> List[List[float]]:
    if len(world_pts) < 2:
        return world_pts
    out: List[List[float]] = []
    for i in range(len(world_pts) - 1):
        p0, p1 = world_pts[i], world_pts[i + 1]
        for s in range(steps_per_seg):
            t = s / float(steps_per_seg)
            out.append([round(p0[k] + (p1[k] - p0[k]) * t, 5) for k in range(3)])
    out.append([round(float(v), 5) for v in world_pts[-1]])
    return out


def _collect_overlay_ray_probes(
    eff: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, List[List[float]]]]:
    probes: Dict[str, Dict[str, List[List[float]]]] = {}
    for ov in eff.get("layout", {}).get("projected_overlays", []):
        if ov.get("kind") != "occluded_path":
            continue
        gid = ov["group_id"]
        tf = obj_map[ov["object_id"]].get("transform") if ov.get("object_id") else None
        world_pts = [
            [round(float(v), 5) for v in apply_object_transform(p, tf)]
            for p in ov["points_3d"]
        ]
        probes.setdefault(gid, {})[ov["overlay_id"]] = _sample_3d_polyline(world_pts)
    return probes


def _split_visibility_runs(
    pts_2d: List[Tuple[float, float]],
    vis: List[bool],
) -> List[Tuple[bool, List[Tuple[float, float]]]]:
    if len(pts_2d) < 2:
        return []
    if len(vis) != len(pts_2d):
        return [(True, pts_2d)]
    runs: List[Tuple[bool, List[Tuple[float, float]]]] = []
    cur_vis = bool(vis[0])
    cur_pts: List[Tuple[float, float]] = [pts_2d[0]]
    for i in range(1, len(pts_2d)):
        v = bool(vis[i])
        if v == cur_vis:
            cur_pts.append(pts_2d[i])
        else:
            mid = ((pts_2d[i - 1][0] + pts_2d[i][0]) * 0.5, (pts_2d[i - 1][1] + pts_2d[i][1]) * 0.5)
            cur_pts.append(mid)
            if len(cur_pts) >= 2:
                runs.append((cur_vis, cur_pts))
            cur_vis = v
            cur_pts = [mid, pts_2d[i]]
    if len(cur_pts) >= 2:
        runs.append((cur_vis, cur_pts))
    return runs


def _svg_path_d(pts: List[Tuple[float, float]], smooth: bool = True) -> str:
    if len(pts) < 2:
        return ""
    if not smooth or len(pts) == 2:
        return f"M {pts[0][0]:.2f} {pts[0][1]:.2f} " + " ".join(f"L {x:.2f} {y:.2f}" for x, y in pts[1:])
    # Catmull-Rom to cubic Bezier conversion for clean editorial flow curves
    segs = [f"M {pts[0][0]:.2f} {pts[0][1]:.2f}"]
    n = len(pts)
    for i in range(n - 1):
        p0 = pts[max(0, i - 1)]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[min(n - 1, i + 2)]
        c1x = p1[0] + (p2[0] - p0[0]) / 6.0
        c1y = p1[1] + (p2[1] - p0[1]) / 6.0
        c2x = p2[0] - (p3[0] - p1[0]) / 6.0
        c2y = p2[1] - (p3[1] - p1[1]) / 6.0
        segs.append(f"C {c1x:.2f} {c1y:.2f} {c2x:.2f} {c2y:.2f} {p2[0]:.2f} {p2[1]:.2f}")
    return " ".join(segs)


def _add_pptx_overlay_polyline(
    slide,
    pts_mm: List[Tuple[float, float]],
    name: str,
    color_hex: str,
    stroke_width_mm: float = 0.45,
    *,
    dashed: bool = False,
    opacity: float = 1.0,
    arrow_end: bool = False,
    arrow_start: bool = False,
) -> None:
    if len(pts_mm) < 2:
        return
    rgb = RGBColor(*hex_to_rgb(color_hex))
    width_pt = max(0.5, stroke_width_mm / 0.3528)
    a_ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    if len(pts_mm) == 2:
        sh = slide.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, Mm(pts_mm[0][0]), Mm(pts_mm[0][1]), Mm(pts_mm[1][0]), Mm(pts_mm[1][1])
        )
    else:
        fb = slide.shapes.build_freeform(Mm(pts_mm[0][0]), Mm(pts_mm[0][1]))
        fb.add_line_segments([(Mm(x), Mm(y)) for x, y in pts_mm[1:]], close=False)
        sh = fb.convert_to_shape()
        sh.fill.background()
    sh.name = name
    strip_pptx_shadow(sh)
    sh.line.color.rgb = rgb
    sh.line.width = Pt(width_pt)
    ln = sh.line._get_or_add_ln()
    if opacity < 0.999:
        srgb = ln.find(f".//{a_ns}srgbClr")
        if srgb is not None:
            al = lxml_et.SubElement(srgb, f"{a_ns}alpha")
            al.set("val", str(int(round(max(0.05, min(1.0, opacity)) * 100000))))
    if dashed:
        lxml_et.SubElement(ln, f"{a_ns}prstDash").set("val", "dash")
    if arrow_start:
        he = lxml_et.SubElement(ln, f"{a_ns}headEnd")
        he.set("type", "triangle")
        he.set("w", "med")
        he.set("len", "med")
    if arrow_end:
        te = lxml_et.SubElement(ln, f"{a_ns}tailEnd")
        te.set("type", "triangle")
        te.set("w", "med")
        te.set("len", "med")


def _resolve_projected_overlays(
    eff: Dict[str, Any],
    group_map: Dict[str, Dict[str, Any]],
    obj_map: Dict[str, Dict[str, Any]],
    node_map: Dict[str, Dict[str, Any]],
    chrome_map: Dict[str, Dict[str, Any]],
    group_to_node: Dict[str, Dict[str, Any]],
    colors: Dict[str, str],
    overlay_visibility_by_group: Dict[str, Dict[str, List[bool]]],
) -> List[Dict[str, Any]]:
    resolved: List[Dict[str, Any]] = []
    for ov in eff.get("layout", {}).get("projected_overlays", []):
        oid = ov["overlay_id"]
        kind = ov["kind"]
        gid = ov["group_id"]
        grp = group_map[gid]
        cam = grp["camera"]
        node = node_map[ov["crop_node_id"]] if ov.get("crop_node_id") else group_to_node.get(gid)
        if not node:
            continue
        ch = chrome_map[node["node_id"]]
        tf = obj_map[ov["object_id"]].get("transform") if ov.get("object_id") else None
        col = ov.get("color") or colors.get(ov.get("semantic_color_key", ""), "#0F172A")
        halo = bool(ov.get("halo", kind in ("dimension_line", "scale_bar")))

        def _proj(pt3: Sequence[float], apply_tf: bool = True) -> Tuple[float, float]:
            w3 = apply_object_transform(pt3, tf) if apply_tf else pt3
            u, v = _project_world_point_uv(w3, cam)
            return _canvas_position(ch, u, v, oid)

        if kind in ("surface_path", "schematic_overlay", "occluded_path"):
            world_pts = [
                [round(float(v), 5) for v in apply_object_transform(p, tf)]
                for p in ov["points_3d"]
            ]
            smooth = bool(ov.get("smooth", True))
            arrow_end = bool(ov.get("arrow_end", True))
            sw = float(ov.get("stroke_width_mm", 0.45))
            if kind == "occluded_path":
                sampled_w = _sample_3d_polyline(world_pts)
                pts_2d = [_proj(p, apply_tf=False) for p in sampled_w]
                vis = overlay_visibility_by_group.get(gid, {}).get(oid)
                if vis is None:
                    vis = [True] * len(pts_2d)
                runs = _split_visibility_runs(pts_2d, vis)
                occ_style = ov.get("occluded_style", "dashed")
                occ_op = float(ov.get("occluded_opacity", 0.45))
            else:
                pts_2d = [_proj(p, apply_tf=False) for p in world_pts]
                runs = [(True, pts_2d)]
                occ_style = "dashed"
                occ_op = 1.0
            label_pos = None
            if ov.get("label"):
                mid_pt = pts_2d[len(pts_2d) // 2]
                lox, loy = ov.get("label_offset_mm") or [0.0, -2.2]
                label_pos = (mid_pt[0] + float(lox), mid_pt[1] + float(loy))
            resolved.append({
                "overlay_id": oid,
                "kind": kind,
                "color": col,
                "halo": halo,
                "smooth": smooth,
                "arrow_end": arrow_end,
                "stroke_width_mm": sw,
                "runs": runs,
                "occluded_style": occ_style,
                "occluded_opacity": occ_op,
                "label": ov.get("label"),
                "label_pos": label_pos,
            })
        elif kind == "dimension_line":
            p0 = _proj(ov["p0_3d"])
            p1 = _proj(ov["p1_3d"])
            dx, dy = p1[0] - p0[0], p1[1] - p0[1]
            seg_len = max(1e-6, math.hypot(dx, dy))
            nx, ny = -dy / seg_len, dx / seg_len
            off = float(ov.get("offset_mm", 2.5))
            q0 = (p0[0] + nx * off, p0[1] + ny * off)
            q1 = (p1[0] + nx * off, p1[1] + ny * off)
            t_sgn = 1.0 if off >= 0 else -1.0
            tick0 = ((p0[0] + nx * t_sgn * 0.6, p0[1] + ny * t_sgn * 0.6), (q0[0] + nx * t_sgn * 0.9, q0[1] + ny * t_sgn * 0.9))
            tick1 = ((p1[0] + nx * t_sgn * 0.6, p1[1] + ny * t_sgn * 0.6), (q1[0] + nx * t_sgn * 0.9, q1[1] + ny * t_sgn * 0.9))
            mx, my = (q0[0] + q1[0]) * 0.5, (q0[1] + q1[1]) * 0.5
            lbl_x = mx + nx * (t_sgn * 2.2)
            lbl_y = my + ny * (t_sgn * 2.2) + 0.7
            resolved.append({
                "overlay_id": oid,
                "kind": kind,
                "color": col,
                "halo": halo,
                "q0": q0,
                "q1": q1,
                "ticks": (tick0, tick1),
                "label": ov["label"],
                "label_pos": (lbl_x, lbl_y),
                "anchor": "start" if nx * t_sgn > 0.3 else ("end" if nx * t_sgn < -0.3 else "middle"),
            })
        elif kind == "scale_bar":
            length_w = float(ov["length_world"])
            plane = ov.get("calibrated_plane")
            if plane is not None:
                o3 = [float(v) for v in plane["origin"]]
                ax = [float(v) for v in plane["axis"]]
                ax_n = math.hypot(*ax)
                p_end = [o3[k] + (ax[k] / ax_n) * length_w for k in range(3)]
                c0 = _proj(o3, apply_tf=False)
                c1 = _proj(p_end, apply_tf=False)
                bar_mm = math.hypot(c1[0] - c0[0], c1[1] - c0[1])
            else:
                import numpy as _np

                e = _np.asarray(cam["eye"], dtype=_np.float64)
                t = _np.asarray(cam["target"], dtype=_np.float64)
                u_v = _np.asarray(cam.get("up", [0.0, 0.0, 1.0]), dtype=_np.float64)
                fwd = (t - e) / max(1e-6, float(_np.linalg.norm(t - e)))
                right = _np.cross(fwd, u_v)
                right = right / max(1e-6, float(_np.linalg.norm(right)))
                o3 = [float(v) for v in (ov.get("origin_3d") or cam["target"])]
                p_end = [o3[k] + float(right[k]) * length_w for k in range(3)]
                c0 = _proj(o3, apply_tf=False)
                c1 = _proj(p_end, apply_tf=False)
                bar_mm = math.hypot(c1[0] - c0[0], c1[1] - c0[1])
            if ov.get("origin_3d") is not None:
                b0 = _proj(ov["origin_3d"], apply_tf=False)
                b1 = (b0[0] + bar_mm, b0[1])
            else:
                ix, iy, iw, ih = ch["img_rect"]
                corner = ov.get("anchor_corner", "bottom_right")
                pad_x, pad_y = 3.0, 3.2
                if corner == "bottom_left":
                    b0 = (ix + pad_x, iy + ih - pad_y)
                elif corner == "top_left":
                    b0 = (ix + pad_x, iy + pad_y + 2.6)
                elif corner == "top_right":
                    b0 = (ix + iw - pad_x - bar_mm, iy + pad_y + 2.6)
                else:
                    b0 = (ix + iw - pad_x - bar_mm, iy + ih - pad_y)
                b1 = (b0[0] + bar_mm, b0[1])
            resolved.append({
                "overlay_id": oid,
                "kind": kind,
                "color": col,
                "halo": halo,
                "b0": b0,
                "b1": b1,
                "label": ov["label"],
                "label_pos": ((b0[0] + b1[0]) * 0.5, b0[1] - 1.4),
            })
    return resolved


def check_effective_ir_layout_hard_constraints(
    eff: Dict[str, Any],
    *,
    base_dir: Optional[Path] = None,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
) -> List[str]:
    """Run exact layout, canvas bounds, anchor projection, and hard constraint checks without writing any files."""
    modality = eff["visual_direction"]["modality"]
    colors = eff["visual_direction"]["color_semantics"]
    entity_map = {e["id"]: e for e in eff["scientific_entities"]}
    evidence_map = {e["id"]: e for e in eff["evidence"]}
    obj_map = {o["object_id"]: o for o in eff["geometry_nodes"]}
    group_map = {g["group_id"]: g for g in eff["scene_groups"]}
    node_map = {n["node_id"]: n for n in eff["layout"]["nodes"]}
    ext_map = {e["ext_id"]: e for e in eff.get("extensions", [])}
    chrome_map = _build_node_chrome_map(eff, group_map, obj_map, entity_map)
    ann_offset_by_anchor: Dict[str, Tuple[float, float]] = {
        a["anchor_id"]: (float(a["offset_mm"][0]), float(a["offset_mm"][1]))
        for a in eff.get("layout", {}).get("annotations", [])
    }

    anchor_canvas_mm: Dict[str, Tuple[float, float]] = {}
    group_to_node = _anchor_panels(eff["layout"]["nodes"], chrome_map)
    for anc in eff.get("anchors", []):
        gid = anc["group_id"]
        obj = obj_map[anc["object_id"]]
        node = node_map[anc["crop_node_id"]] if "crop_node_id" in anc else group_to_node.get(gid)
        panel_sz = None
        if node:
            _, _, _iw, _ih = chrome_map[node["node_id"]]["img_rect"]
            panel_sz = (_iw, _ih)
        if _is_vector_group(group_map[gid], obj_map, modality):
            u, v = project_anchor_vector2d(
                anc,
                group_map[gid],
                obj_map,
                modality="vector_2d" if modality in RASTER_3D_MODALITIES else modality,
                evidence_map=evidence_map,
                entity_map=entity_map,
                base_dir=base_dir,
                annotation_offset_mm=ann_offset_by_anchor.get(anc["anchor_id"]),
                ext_map=ext_map,
                allow_extensions=allow_extensions,
                trust_mode=trust_mode,
                approval_registry_path=approval_registry_path,
                panel_size_mm=panel_sz,
            )
        else:
            local_3d = _effective_anchor_local_3d(anc, obj)
            u, v, _, _ = project_anchor_to_uv(local_3d, obj.get("transform"), group_map[gid]["camera"])
        if node:
            anchor_canvas_mm[anc["anchor_id"]] = _canvas_position(chrome_map[node["node_id"]], u, v, anc["anchor_id"])

    W = float(eff["meta"]["canvas_mm"]["width"])
    style_profile = eff["meta"].get("style_profile", "legacy_card")
    fig_font = _resolve_font_family(eff)
    show_auto_title = _should_show_auto_title(eff, style_profile)
    text_bboxes: List[Tuple[str, BBox]] = []
    conn_label_bboxes: List[Tuple[str, BBox]] = []
    card_bboxes: List[Tuple[str, BBox]] = []
    badge_bboxes: List[Tuple[str, BBox]] = []
    leader_segments: List[Tuple[str, Segment]] = []
    font_sizes_seen: List[float] = []
    if show_auto_title:
        text_bboxes.append(("title", estimate_text_bbox_mm(W * 0.5, 8.2, eff["meta"]["title"], 9.5, font_family=fig_font)))
        font_sizes_seen.append(9.5)

    for node in eff["layout"]["nodes"]:
        nid = node["node_id"]
        nfont = _resolve_font_family(eff, node)
        x, y, w, h = node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]
        if node["kind"] == "scene_group":
            ch = chrome_map[nid]
            card_bboxes.append((nid, ch["card_bbox"]))
            if ch["num_badge_bbox"] is not None:
                text_bboxes.append((f"badge_{nid}", ch["num_badge_bbox"]))
                badge_bboxes.append((f"badge_{nid}", ch["num_badge_bbox"]))
                font_sizes_seen.append(9.0 if ch["numbering"] == "panel_letter" else 7.0)
            if ch["ev_badge_bbox"] is not None:
                text_bboxes.append((f"ev_badge_{nid}", ch["ev_badge_bbox"]))
                badge_bboxes.append((f"ev_badge_{nid}", ch["ev_badge_bbox"]))
                if ch["evidence_display"] != "glyph":
                    font_sizes_seen.append(7.0)
            if ch["label_position"] != "none":
                if node.get("label"):
                    text_bboxes.append((f"{nid}_label", estimate_text_bbox_mm(ch["label_x"], ch["label_y"], node["label"], 7.5, anchor=ch["label_anchor"], font_family=nfont)))
                    font_sizes_seen.append(7.5)
                if node.get("sublabel"):
                    text_bboxes.append((f"{nid}_sub", estimate_text_bbox_mm(x + w * 0.5, ch["sublabel_y"], node["sublabel"], 7.0, font_family=nfont)))
                    font_sizes_seen.append(7.0)
        elif node["kind"] == "title":
            fs = float((node.get("style") or {}).get("font_size_pt", 9.5))
            txt = node.get("label") or eff["meta"]["title"]
            text_bboxes.append((f"{nid}_title", estimate_text_bbox_mm(x + w * 0.5, y + h * 0.65, txt, fs, font_family=nfont)))
            font_sizes_seen.append(fs)
        elif node["kind"] == "formula_box":
            fs = float((node.get("style") or {}).get("font_size_pt", 7.5))
            ent = entity_map.get(node.get("entity_id", ""), {})
            ftxt = node.get("label") or ent.get("formula") or ent.get("name") or ""
            fy, fsy = _formula_box_baselines(node, ftxt)
            if ftxt:
                text_bboxes.append((f"{nid}_formula", estimate_text_bbox_mm(x + w * 0.5, fy, ftxt, fs, font_family=nfont, bold=True)))
                font_sizes_seen.append(fs)
            if node.get("sublabel"):
                text_bboxes.append((f"{nid}_fsub", estimate_text_bbox_mm(x + w * 0.5, fsy, node["sublabel"], 7.0, font_family=nfont)))
                font_sizes_seen.append(7.0)
        elif node["kind"] == "panel":
            if node.get("label"):
                text_bboxes.append((f"{nid}_panel_lbl", estimate_text_bbox_mm(x + 2.0, y + 4.0, node["label"], 7.5, anchor="start", font_family=nfont)))
                font_sizes_seen.append(7.5)
        elif node["kind"] == "legend":
            for it in _compute_legend_items_layout(x, y, w, h, colors, style_profile, nfont, eff["meta"].get("cjk_font_family")):
                text_bboxes.append((f"legend_{it['key']}", estimate_text_bbox_mm(it["text_x"], it["text_y"], it["label"], 7.0, anchor="start", font_family=nfont)))
                font_sizes_seen.append(7.0)

    for conn in eff["layout"]["connectors"]:
        x1, y1 = _port_coords(node_map[conn["from_node_id"]], conn.get("from_port", "right"))
        x2, y2 = _port_coords(node_map[conn["to_node_id"]], conn.get("to_port", "left"))
        for _, suffix, label, lx, ly, anchor in _connector_labels(conn, x1, y1, x2, y2, fig_font):
            name = f"{conn['connector_id']}_{suffix}"
            bb = estimate_text_bbox_mm(lx, ly, label, 7.0, anchor=anchor, font_family=fig_font)
            text_bboxes.append((name, bb))
            conn_label_bboxes.append((name, bb))
            font_sizes_seen.append(7.0)

    bounds_errors = _check_nodes_in_canvas(eff)
    for ann in eff["layout"]["annotations"]:
        aid = ann["anchor_id"]
        if aid not in anchor_canvas_mm:
            continue
        ax, ay = anchor_canvas_mm[aid]
        ox, oy = ann["offset_mm"]
        tx, ty = ax + ox, ay + oy
        leader_segments.append((f"leader_{ann['annotation_id']}", (tx, ty, ax, ay)))
        _annotation_label(tx, ty, ox, ann, fig_font, eff["meta"]["canvas_mm"], text_bboxes, bounds_errors)
        font_sizes_seen.append(7.0)

    fig_cjk = eff["meta"].get("cjk_font_family")
    for item in canvas_marks(eff, base_dir, chrome_map):
        if item.get("text") or item.get("label"):
            text_bboxes.append((item["id"], mark_bounds(item, fig_font, fig_cjk)))
            font_sizes_seen.append(item.get("font_size_pt", 9))
    min_font_req = float(eff["constraints"]["hard"].get("min_font_pt", 7.0))
    has_internal_vector_text = any(
        gn.get("generator") in ("schematic_scene", "band_alignment", "energy_profile", "catalytic_cycle", "molecule_2d", "external_svg")
        for gn in eff.get("geometry_nodes", [])
    )
    eff_fonts = font_sizes_seen if (font_sizes_seen or not has_internal_vector_text) else [min_font_req]
    if not eff_fonts and any(o["generator"] == "external_image" for o in obj_map.values()):
        min_font_req = 0.0  # An unlabelled image has no font size to check.
    return bounds_errors + check_layout_hard_constraints(
        text_bboxes, conn_label_bboxes, card_bboxes, badge_bboxes, leader_segments, eff_fonts, min_font_req
    )


@with_figure_typography
def compile_figure_v1(
    ir: Dict[str, Any],
    project_dir: Path,
    render_group_fn: Optional[Callable] = None,
    backend_tag: str = "auto",
    render_params: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path] = None,
    explicit_unlocks: Optional[Set[str]] = None,
    expected_ir_sha256: Optional[str] = None,
    *,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
    use_open_layer_cache: bool = True,
) -> Dict[str, Any]:
    """Deterministically compile Figure IR v1 into layered SVG, native PPTX, and persistent figure.project/."""
    t0 = time.perf_counter()
    resolve_base = base_dir or project_dir

    # 1. Validate raw IR BEFORE copy.deepcopy so deeply nested/malformed payloads fail cleanly without RecursionError
    raw_errs = validate_ir_v1(ir, base_dir=resolve_base)
    if raw_errs:
        raise ValueError("Figure IR v1 validation failed:\n" + "\n".join(raw_errs))

    work_ir = copy.deepcopy(ir)

    # Pin direct-IR external assets into the destination project as well as the
    # short YAML path. This makes a build independent of the caller's base_dir.
    project_dir.mkdir(parents=True, exist_ok=True)
    from sci_fig.validation.render_audit import resolve_project_assets_dir
    assets_dir = resolve_project_assets_dir(project_dir)
    if assets_dir is None:
        raise ValueError("Unsafe project assets directory")
    assets_dir.mkdir(exist_ok=True)
    from sci_fig.backends.open_assets import pin_project_inputs
    resolve_base = pin_project_inputs(work_ir, Path(resolve_base), project_dir, assets_dir)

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

    modality = eff["visual_direction"]["modality"]
    colors = eff["visual_direction"]["color_semantics"]
    entity_map = {e["id"]: e for e in eff["scientific_entities"]}
    evidence_map = {e["id"]: e for e in eff["evidence"]}
    obj_map = {o["object_id"]: o for o in eff["geometry_nodes"]}
    group_map = {g["group_id"]: g for g in eff["scene_groups"]}
    node_map = {n["node_id"]: n for n in eff["layout"]["nodes"]}
    ext_map = {e["ext_id"]: e for e in eff.get("extensions", [])}
    # Include every imported buffer/texture in both render and geometry cache keys,
    # even for direct IR with no declared mesh_sha256.
    for obj in obj_map.values():
        if obj["generator"] == "external_mesh":
            from sci_fig.backends.open_assets import read_asset
            obj["_mesh_input_digest"] = read_asset("mesh", obj["params"], resolve_base)[4]
    rp_in = dict(render_params or {})
    eff_quality = str(rp_in.get("quality") or "publication").strip().lower()
    if eff_quality not in RENDER_QUALITY_PRESETS:
        raise ValueError(
            f"INVALID_RENDER_QUALITY quality must be one of {sorted(RENDER_QUALITY_PRESETS)}, got {eff_quality!r}"
        )
    chrome_map = _build_node_chrome_map(eff, group_map, obj_map, entity_map, quality=eff_quality)
    if ext_map:
        work_ir.setdefault("provenance", {})["generated_scripts"] = [
            {"ext_id": e["ext_id"], "entry": e["entry"], "sha256": e["sha256"], "api_version": e["api_version"]}
            for e in eff.get("extensions", [])
        ]

    # Reject conflicting modality + backend combinations before doing any work
    lookdev_has_presets = has_material_presets(eff["visual_direction"].get("lookdev")) or any(
        has_material_presets(group.get("lighting")) for group in eff["scene_groups"]
    )
    if lookdev_has_presets and (modality in VECTOR_MODALITIES or backend_tag in ("vector2d", "jolteon", "ospray")):
        raise ValueError("BACKEND_UNSUPPORTED_FEATURE lookdev material presets require Cycles 3D rendering")
    for grp in eff["scene_groups"]:
        if group_requires_blender_native(grp, obj_map):
            if backend_tag in ("vector2d", "jolteon", "ospray") or _is_vector_group(grp, obj_map, modality):
                raise ValueError(f"BACKEND_UNSUPPORTED_FEATURE Blender features require a Cycles 3D group '{grp['group_id']}'")
    if modality in RASTER_3D_MODALITIES and backend_tag == "vector2d":
        raise ValueError(
            f"BACKEND_MODALITY_CONFLICT backend='vector2d' is incompatible with modality='{modality}'; "
            f"use modality='vector_2d'/'2.5d' or choose a 3D backend (auto|blender|ospray|jolteon)"
        )
    if modality in VECTOR_MODALITIES and backend_tag in ("blender", "ospray", "jolteon"):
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
    group_to_node = _anchor_panels(eff["layout"]["nodes"], chrome_map)
    for anc in eff.get("anchors", []):
        gid = anc["group_id"]
        obj = obj_map[anc["object_id"]]
        node = node_map[anc["crop_node_id"]] if "crop_node_id" in anc else group_to_node.get(gid)
        panel_sz = None
        if node:
            _, _, _iw, _ih = chrome_map[node["node_id"]]["img_rect"]
            panel_sz = (_iw, _ih)
        if _is_vector_group(group_map[gid], obj_map, modality):
            u, v = project_anchor_vector2d(
                anc,
                group_map[gid],
                obj_map,
                modality="vector_2d" if modality in RASTER_3D_MODALITIES else modality,
                evidence_map=evidence_map,
                entity_map=entity_map,
                base_dir=resolve_base,
                annotation_offset_mm=ann_offset_by_anchor.get(anc["anchor_id"]),
                ext_map=ext_map,
                allow_extensions=allow_extensions,
                trust_mode=trust_mode,
                approval_registry_path=approval_registry_path,
                panel_size_mm=panel_sz,
            )
        else:
            local_3d = _effective_anchor_local_3d(anc, obj)
            u, v, _, world_3d = project_anchor_to_uv(local_3d, obj.get("transform"), group_map[gid]["camera"])
            probe_anchors_by_group.setdefault(gid, {})[anc["anchor_id"]] = world_3d
        anc["projected_uv"] = [u, v]
        if node:
            anchor_canvas_mm[anc["anchor_id"]] = _canvas_position(chrome_map[node["node_id"]], u, v, anc["anchor_id"])

    work_ir["anchors"] = eff["anchors"]
    overlay_ray_probes_by_group = _collect_overlay_ray_probes(eff, obj_map)
    overlay_visibility_by_group: Dict[str, Dict[str, List[bool]]] = {}

    # 4. Strict content-addressed incremental rendering cache (atomic write, zero .tmp leftovers, PNG metadata stripped)
    cache = work_ir.setdefault("edit_state", {}).setdefault("render_cache", {})
    rendered_groups: List[str] = []
    cached_groups: List[str] = []
    geometry_cached_groups: List[str] = []
    group_pngs: Dict[str, Path] = {}

    if modality in RASTER_3D_MODALITIES and any(
        not is_image_group(g, obj_map) and not _is_vector_group(g, obj_map, modality) for g in eff["scene_groups"]
    ):
        raw_samples = rp_in.get("samples")
        eff_samples = int(raw_samples) if raw_samples is not None else int(RENDER_QUALITY_PRESETS[eff_quality]["default_samples"])
        # Preserve legacy publication cache hashes verbatim; include quality key explicitly for draft
        norm_render_params = {k: v for k, v in rp_in.items() if k not in ("quality", "cycles_runtime", "persistent")}
        norm_render_params["samples"] = eff_samples
        if eff_quality != "publication":
            norm_render_params["quality"] = eff_quality
        cycles_rt = str(rp_in.get("cycles_runtime") or "auto")
        use_pers = rp_in.get("persistent")
        vd_lookdev = eff.get("visual_direction", {}).get("lookdev")
        caps = probe_capabilities() if render_group_fn is None else None
        r_fn = render_group_fn or make_default_render_fn(
            preferred_backend=backend_tag,
            samples=eff_samples,
            base_dir=resolve_base,
            probe_anchors=probe_anchors_by_group,
            overlay_ray_probes=overlay_ray_probes_by_group,
            caps=caps,
            visual_direction_lookdev=vd_lookdev,
            ext_map=ext_map,
            allow_extensions=allow_extensions,
            trust_mode=trust_mode,
            approval_registry_path=approval_registry_path,
            quality=eff_quality,
            cycles_runtime=cycles_rt,
            persistent=use_pers,
        )
        for grp in eff["scene_groups"]:
            gid = grp["group_id"]
            if is_image_group(grp, obj_map) or _is_vector_group(grp, obj_map, modality):
                continue
            resolved_ld = resolve_lookdev(vd_lookdev, grp.get("lighting"))
            if render_group_fn is None:
                resolved_bk = _select_group_render_backend(
                    grp,
                    obj_map,
                    entity_map,
                    evidence_map,
                    backend_tag,
                    resolved_ld,
                    _group_likely_transparent(grp, obj_map),
                    caps,
                    base_dir=resolve_base,
                )
            else:
                resolved_bk = backend_tag
            h = compute_group_hash(
                grp,
                obj_map,
                entity_map,
                evidence_map,
                colors,
                resolved_bk,
                render_params=norm_render_params,
                resolved_lookdev=resolved_ld,
                ext_map=ext_map,
            )
            rel_png = f"assets/{gid}_{h}.png"
            out_png = project_dir / rel_png
            meta_sidecar = assets_dir / f"{gid}_{h}.meta.json"
            cur_probes = probe_anchors_by_group.get(gid)
            cur_ov_probes = overlay_ray_probes_by_group.get(gid)
            cache_meta_ok = True
            preserved_meta: Dict[str, Any] = {}
            if verify_png_file(out_png):
                prev_entry = cache.get(gid) if isinstance(cache.get(gid), dict) else {}
                preserved_meta = copy.deepcopy(prev_entry.get("render_meta", {})) if prev_entry.get("hash") == h else {}
                if not preserved_meta and meta_sidecar.exists():
                    preserved_meta = json.loads(meta_sidecar.read_text(encoding="utf-8"))
                if cur_ov_probes and (
                    preserved_meta.get("overlay_ray_probes") != cur_ov_probes
                    or not isinstance(preserved_meta.get("overlay_visibility"), dict)
                ):
                    cache_meta_ok = False
            if verify_png_file(out_png) and cache_meta_ok:
                cached_groups.append(gid)
                group_pngs[gid] = out_png
                # Drop stale probe_uvs if anchor world coordinates changed without triggering a re-render
                if preserved_meta.get("probe_world_coords") != cur_probes:
                    preserved_meta.pop("probe_uvs", None)
                    preserved_meta.pop("probe_world_coords", None)
                if isinstance(preserved_meta.get("overlay_visibility"), dict):
                    overlay_visibility_by_group[gid] = preserved_meta["overlay_visibility"]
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
                    if "render_quality" not in clean_meta and "quality" not in clean_meta:
                        clean_meta["render_quality"] = eff_quality
                    if clean_meta.get("mesh_geometry_cache_hit"):
                        geometry_cached_groups.append(gid)
                    if cur_probes and "probe_uvs" in clean_meta:
                        clean_meta["probe_world_coords"] = cur_probes
                    if cur_ov_probes and "overlay_visibility" in clean_meta:
                        clean_meta["overlay_ray_probes"] = cur_ov_probes
                        overlay_visibility_by_group[gid] = clean_meta["overlay_visibility"]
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
    crop_pngs = {nid: _crop_png(group_pngs[node_map[nid]["ref_id"]], ch["crop"])
                 for nid, ch in chrome_map.items() if "crop" in ch}
    W, H = float(eff["meta"]["canvas_mm"]["width"]), float(eff["meta"]["canvas_mm"]["height"])
    svg = ET.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "xmlns:xlink": "http://www.w3.org/1999/xlink",
            "width": f"{W}mm",
            "height": f"{H}mm",
            "viewBox": f"0 0 {W} {H}",
        },
    )
    defs = ET.SubElement(svg, "defs")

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

    style_profile = eff["meta"].get("style_profile", "legacy_card")
    fig_font = _resolve_font_family(eff)
    show_auto_title = _should_show_auto_title(eff, style_profile)
    if show_auto_title:
        append_svg_rich_text(g_labels, W * 0.5, 8.2, eff["meta"]["title"], 9.5, font_sizes_seen, weight="bold", font_family=fig_font)
        text_bboxes.append(("title", estimate_text_bbox_mm(W * 0.5, 8.2, eff["meta"]["title"], 9.5, font_family=fig_font)))

    # Render mechanism topology zones behind nodes and connectors.
    for zone in eff.get("layout", {}).get("zones", []):
        zattr = {"id": f"zone_{zone['id']}", "x": f"{zone['x_mm']:.2f}", "y": f"{zone['y_mm']:.2f}", "width": f"{zone['w_mm']:.2f}", "height": f"{zone['h_mm']:.2f}", "rx": "1.2", "fill": zone.get("fill", "#F8FAFC"), "fill-opacity": f"{float(zone.get('fill_opacity', 0.55)):.2f}", "stroke": zone.get("border", "#CBD5E1"), "stroke-width": "0.28"}
        if zone.get("dashed"): zattr["stroke-dasharray"] = "1.5,1.0"
        ET.SubElement(g_panels, "rect", zattr)
        if zone.get("title"):
            append_svg_rich_text(g_labels, zone["x_mm"] + 2.0, zone["y_mm"] + 4.0, zone["title"], 7.0, font_sizes_seen, anchor="start", weight="bold", font_family=fig_font)

    # Render `panel` grouping containers first so child nodes sit cleanly above them
    for node in eff["layout"]["nodes"]:
        if node.get("kind") != "panel":
            continue
        nid = node["node_id"]
        nfont = _resolve_font_family(eff, node)
        x, y, w, h = node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]
        nst = node.get("style") or {}
        bg_c = nst.get("bg_color", "#F8FAFC")
        bd_c = nst.get("border_color", "#E2E8F0")
        ET.SubElement(
            g_panels, "rect",
            {"id": f"panel_{nid}", "x": f"{x:.2f}", "y": f"{y:.2f}", "width": f"{w:.2f}", "height": f"{h:.2f}", "rx": "1.2", "fill": bg_c, "stroke": bd_c, "stroke-width": "0.25"},
        )
        if node.get("label"):
            append_svg_rich_text(g_labels, x + 2.0, y + 4.0, node["label"], 7.5, font_sizes_seen, fill="#334155", anchor="start", weight="bold", font_family=nfont)
            text_bboxes.append((f"{nid}_panel_lbl", estimate_text_bbox_mm(x + 2.0, y + 4.0, node["label"], 7.5, anchor="start", font_family=nfont)))

    nodes = eff["layout"]["nodes"]
    marks = list(canvas_marks(eff, resolve_base, chrome_map))
    layered = "overlays" in eff["layout"] or any(is_image_group(g, obj_map) for g in group_map.values())
    paint_order = nodes + marks
    if layered or any("z_index" in n for n in nodes):
        paint_order = [n for i, n in sorted(enumerate(paint_order), key=lambda pair: pair[1].get("z_index", pair[0]))]
    pictures = {}
    cached_ext_svgs: Dict[str, List[Any]] = {}
    base_layers_cached: List[str] = []
    open_layer_cache_dir = resolve_open_layer_cache_dir(project_dir) if use_open_layer_cache else None
    svg_arrow_markers = {}
    layers = g_panels, g_assets, g_badges, g_labels
    min_step_z = min((n.get("z_index", i) for i, n in enumerate(nodes)), default=0)

    def _overlay_target_layer(mark: Dict[str, Any]) -> ET.Element:
        src = mark.get("_source_type", mark.get("type", ""))
        if src in ("arrow", "divider", "zoom_connector"):
            return g_conns
        if src in ("legend", "colorbar"):
            return g_legend
        if src == "text":
            return g_labels
        if src == "box" and mark.get("z_index", 0) < min_step_z:
            return layers[0]
        return g_ann

    for node in paint_order:
        g_panels, g_assets, g_badges, g_labels = layers
        if "type" in node:
            svg_mark(
                node,
                _overlay_target_layer(node),
                defs,
                svg_arrow_markers,
                fig_font,
                font_sizes_seen,
                text_bboxes,
                eff["meta"].get("cjk_font_family"),
            )
            continue
        nid = node["node_id"]
        nfont = _resolve_font_family(eff, node)
        x, y, w, h = node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]
        if node["kind"] == "scene_group":
            gid = node["ref_id"]
            grp = group_map[gid]
            tier = effective_node_evidence_tier(node, group_map, obj_map, entity_map)
            ch = chrome_map[nid]
            if layered:
                stack = ET.SubElement(g_assets, "g", {"data-node": nid, "data-group": gid})
                g_panels, g_assets, g_badges, g_labels = [
                    ET.SubElement(stack, "g", {"data-layer": layer.get("id")}) for layer in layers]
            card_bboxes.append((nid, ch["card_bbox"]))
            nst = ch["style"]
            chrome_kind = ch["chrome"]
            bg_c = nst.get("bg_color", "#FFFFFF")
            bd_c = nst.get("border_color", "#CBD5E1" if chrome_kind in ("card", "frame") else "#94A3B8")

            panel_attrs = {"id": f"panel_{nid}", "data-evidence-tier": tier}
            if chrome_kind == "card":
                ET.SubElement(
                    g_panels, "rect",
                    {**panel_attrs, "x": f"{x:.2f}", "y": f"{y:.2f}", "width": f"{w:.2f}", "height": f"{h:.2f}", "rx": "2.4", "fill": bg_c, "stroke": bd_c, "stroke-width": "0.35"},
                )
            elif chrome_kind == "frame":
                f_attr = {**panel_attrs, "x": f"{x:.2f}", "y": f"{y:.2f}", "width": f"{w:.2f}", "height": f"{h:.2f}", "rx": "0.5", "fill": bg_c, "stroke": bd_c, "stroke-width": "0.24"}
                if tier == "hypothetical" and ch["evidence_display"] == "glyph":
                    f_attr["stroke-dasharray"] = "1.4,0.9"
                ET.SubElement(g_panels, "rect", f_attr)
            elif chrome_kind == "loupe" and ch.get("loupe_circle") is not None:
                lcx, lcy, lr = ch["loupe_circle"]
                ET.SubElement(
                    g_panels, "circle",
                    {**panel_attrs, "cx": f"{lcx:.2f}", "cy": f"{lcy:.2f}", "r": f"{lr:.2f}", "fill": bg_c, "stroke": nst.get("border_color", "#CBD5E1"), "stroke-width": "0.32"},
                )
                clip_id = f"loupe_clip_{nid}"
                cp = ET.SubElement(defs, "clipPath", {"id": clip_id})
                ET.SubElement(cp, "circle", {"cx": f"{lcx:.2f}", "cy": f"{lcy:.2f}", "r": f"{max(1.0, lr - 0.35):.2f}"})
            elif chrome_kind == "underline":
                g_u = ET.SubElement(g_panels, "g", panel_attrs)
                ET.SubElement(g_u, "line", {"x1": f"{x:.2f}", "y1": f"{y + h:.2f}", "x2": f"{x + w:.2f}", "y2": f"{y + h:.2f}", "stroke": bd_c, "stroke-width": "0.26"})
            elif not layered or "bg_color" in nst:
                ET.SubElement(
                    g_panels, "rect",
                    {**panel_attrs, "x": f"{x:.2f}", "y": f"{y:.2f}", "width": f"{w:.2f}", "height": f"{h:.2f}", "fill": bg_c, "stroke": "none"},
                )

            img_x, img_y, img_w, img_h = ch["img_rect"]
            asset_parent = g_assets
            if chrome_kind == "loupe" and ch.get("loupe_circle") is not None:
                asset_parent = ET.SubElement(g_assets, "g", {"clip-path": f"url(#loupe_clip_{nid})"})
            if is_image_group(grp, obj_map):
                params = obj_map[grp["member_object_ids"][0]]["params"]
                if chrome_kind == "loupe":
                    params = dict(params, clip="circle")
                if use_open_layer_cache:
                    layer, hit = get_or_build_cached_image_layer(
                        params,
                        resolve_base,
                        ch["img_rect"],
                        "image_" + nid,
                        tier,
                        cache_dir=open_layer_cache_dir,
                        use_cache=True,
                    )
                    if hit:
                        base_layers_cached.append(nid)
                    pictures[nid] = layer
                    layer.svg(asset_parent, defs)
                else:
                    pictures[nid] = Picture(params, resolve_base, ch["img_rect"], "image_" + nid, tier)
                    pictures[nid].svg(asset_parent, defs)
            elif not _is_vector_group(grp, obj_map, modality):
                payload = crop_pngs[nid] if nid in crop_pngs else group_pngs[gid].read_bytes()
                b64 = base64.b64encode(payload).decode("ascii")
                asset_id = f"crop_{nid}" if nid in crop_pngs else f"asset_{gid}"
                ET.SubElement(
                    asset_parent, "image",
                    {"id": asset_id, "x": f"{img_x:.2f}", "y": f"{img_y:.2f}", "width": f"{img_w:.2f}", "height": f"{img_h:.2f}", "xlink:href": f"data:image/png;base64,{b64}", "preserveAspectRatio": "xMidYMid meet"},
                )
            else:
                vec_modality = "vector_2d" if modality in RASTER_3D_MODALITIES else modality
                member_ids = grp["member_object_ids"]
                can_cache_ext_svg = (
                    use_open_layer_cache
                    and bool(member_ids)
                    and all(obj_map[oid]["generator"] == "external_svg" for oid in member_ids)
                    and (len(member_ids) == 1 or vec_modality != "2.5d")
                )
                if can_cache_ext_svg:
                    vector_id = nid or grp["group_id"]
                    kind_label = ",".join("external_svg" for _ in member_ids)
                    vec_g = ET.Element(
                        "g",
                        {"id": f"vec2d_{vector_id}", "data-kind": kind_label, "data-modality": vec_modality},
                    )
                    svg_layers_for_node = []
                    all_members_hit = True
                    for oid in member_ids:
                        svg_layer, hit = get_or_build_cached_external_svg_layer(
                            obj_map[oid]["params"],
                            resolve_base,
                            (img_x, img_y, img_w, img_h),
                            vector_id,
                            oid,
                            int(eff["meta"]["dpi"]),
                            cache_dir=open_layer_cache_dir,
                            use_cache=use_open_layer_cache,
                        )
                        if not hit:
                            all_members_hit = False
                        elif len(member_ids) > 1:
                            base_layers_cached.append(f"{nid}:{oid}")
                        vec_g.append(svg_layer.build_svg_panel())
                        svg_layers_for_node.append(svg_layer)
                    if len(member_ids) == 1 and all_members_hit:
                        base_layers_cached.append(nid)
                    cached_ext_svgs[nid] = svg_layers_for_node
                    asset_parent.append(vec_g)
                else:
                    asset_parent.append(
                        render_svg_vector2d(
                            grp,
                            obj_map,
                            colors,
                            img_x,
                            img_y,
                            img_w,
                            img_h,
                            modality=vec_modality,
                            evidence_map=evidence_map,
                            entity_map=entity_map,
                            base_dir=resolve_base,
                            ext_map=ext_map,
                            allow_extensions=allow_extensions,
                            trust_mode=trust_mode,
                            approval_registry_path=approval_registry_path,
                            font_family=nfont,
                            placement_id=nid,
                        )
                    )

            if ch["numbering"] == "step" and ch["num_badge_bbox"] is not None:
                ET.SubElement(g_badges, "circle", {"cx": f"{x + 3.4:.2f}", "cy": f"{y + 3.4:.2f}", "r": "2.1", "fill": "#1E293B"})
                append_svg_rich_text(g_badges, x + 3.4, y + 4.2, ch["panel_letter_text"], 7.0, font_sizes_seen, fill="#FFFFFF", weight="bold", font_family=nfont)
                text_bboxes.append((f"badge_{nid}", ch["num_badge_bbox"]))
                badge_bboxes.append((f"badge_{nid}", ch["num_badge_bbox"]))
            elif ch["numbering"] == "panel_letter" and ch["num_badge_bbox"] is not None:
                nb_x = ch["num_badge_bbox"][0]
                nb_y = y + (4.2 if ch["inline_top_header"] else 3.8)
                append_svg_rich_text(g_badges, nb_x, nb_y, ch["panel_letter_text"], 9.0, font_sizes_seen, fill="#0F172A", anchor="start", weight="bold", font_family=nfont)
                text_bboxes.append((f"badge_{nid}", ch["num_badge_bbox"]))
                badge_bboxes.append((f"badge_{nid}", ch["num_badge_bbox"]))

            ev_txt, ev_fg, ev_bg = EVIDENCE_BADGE_STYLE[tier]
            ev_bb = ch["ev_badge_bbox"]
            if ev_bb is not None:
                ev_x, ev_y, ev_x2, ev_y2 = ev_bb
                ev_w, ev_h = ev_x2 - ev_x, ev_y2 - ev_y
                if ch["evidence_display"] == "stamp":
                    ET.SubElement(
                        g_badges, "rect",
                        {"id": f"ev_badge_{nid}", "data-evidence-tier": tier, "x": f"{ev_x:.2f}", "y": f"{ev_y:.2f}", "width": f"{ev_w:.2f}", "height": f"{ev_h:.2f}", "rx": "1.2", "fill": ev_bg, "stroke": ev_fg, "stroke-width": "0.22"},
                    )
                    append_svg_rich_text(g_badges, ev_x + ev_w * 0.5, ev_y + 2.85, ev_txt, 7.0, font_sizes_seen, fill=ev_fg, weight="bold", font_family=nfont)
                elif ch["evidence_display"] == "chip":
                    chip_txt = EVIDENCE_CHIP_TEXT[tier]
                    ET.SubElement(
                        g_badges, "rect",
                        {"id": f"ev_badge_{nid}", "data-evidence-tier": tier, "x": f"{ev_x:.2f}", "y": f"{ev_y:.2f}", "width": f"{ev_w:.2f}", "height": f"{ev_h:.2f}", "rx": "0.8", "fill": ev_bg, "stroke": ev_fg, "stroke-width": "0.18"},
                    )
                    append_svg_rich_text(g_badges, ev_x + ev_w * 0.5, ev_y + 2.6, chip_txt, 7.0, font_sizes_seen, fill=ev_fg, weight="bold", font_family=nfont)
                else:
                    g_attr = {"id": f"ev_badge_{nid}", "data-evidence-tier": tier, "x": f"{ev_x:.2f}", "y": f"{ev_y:.2f}", "width": f"{ev_w:.2f}", "height": f"{ev_h:.2f}", "rx": "0.35", "stroke": ev_fg, "stroke-width": "0.28"}
                    if tier == "data_derived":
                        g_attr["fill"] = ev_fg
                    elif tier == "hypothetical":
                        g_attr["fill"] = ev_bg
                        g_attr["stroke-dasharray"] = "0.8,0.45"
                    else:
                        g_attr["fill"] = "#FFFFFF"
                    ET.SubElement(g_badges, "rect", g_attr)
                text_bboxes.append((f"ev_badge_{nid}", ev_bb))
                badge_bboxes.append((f"ev_badge_{nid}", ev_bb))

            if ch["label_position"] != "none":
                lx, ly, sy, l_anc = ch["label_x"], ch["label_y"], ch["sublabel_y"], ch["label_anchor"]
                if node.get("label"):
                    label = append_svg_rich_text(g_labels, lx, ly, node["label"], 7.5, font_sizes_seen, anchor=l_anc, weight="bold", font_family=nfont)
                    label.set("id", "label_"+nid)
                    text_bboxes.append((f"{nid}_label", estimate_text_bbox_mm(lx, ly, node["label"], 7.5, anchor=l_anc, font_family=nfont)))
                if node.get("sublabel"):
                    append_svg_rich_text(g_labels, x + w * 0.5, sy, node["sublabel"], 7.0, font_sizes_seen, fill="#475569", font_family=nfont)
                    text_bboxes.append((f"{nid}_sub", estimate_text_bbox_mm(x + w * 0.5, sy, node["sublabel"], 7.0, font_family=nfont)))

        elif node["kind"] == "title":
            nst = node.get("style") or {}
            fs = float(nst.get("font_size_pt", 9.5))
            txt = node.get("label") or eff["meta"]["title"]
            append_svg_rich_text(g_labels, x + w * 0.5, y + h * 0.65, txt, fs, font_sizes_seen, weight="bold", font_family=nfont)
            text_bboxes.append((f"{nid}_title", estimate_text_bbox_mm(x + w * 0.5, y + h * 0.65, txt, fs, font_family=nfont)))

        elif node["kind"] == "formula_box":
            nst = node.get("style") or {}
            fs = float(nst.get("font_size_pt", 7.5))
            bg_c = nst.get("bg_color", "#F8FAFC")
            bd_c = nst.get("border_color", "#CBD5E1")
            fchrome = nst.get("chrome", "frame")
            ent = entity_map.get(node.get("entity_id", ""), {})
            ftxt = node.get("label") or ent.get("formula") or ent.get("name") or ""
            if fchrome != "none":
                ET.SubElement(
                    g_panels, "rect",
                    {"id": f"formula_{nid}", "x": f"{x:.2f}", "y": f"{y:.2f}", "width": f"{w:.2f}", "height": f"{h:.2f}", "rx": "0.6", "fill": bg_c, "stroke": bd_c, "stroke-width": "0.24"},
                )
            else:
                ET.SubElement(
                    g_panels, "rect",
                    {"id": f"formula_{nid}", "x": f"{x:.2f}", "y": f"{y:.2f}", "width": f"{w:.2f}", "height": f"{h:.2f}", "fill": bg_c, "stroke": "none"},
                )
            fy, fsy = _formula_box_baselines(node, ftxt)
            if ftxt:
                append_svg_rich_text(g_labels, x + w * 0.5, fy, ftxt, fs, font_sizes_seen, weight="bold", font_family=nfont)
                text_bboxes.append((f"{nid}_formula", estimate_text_bbox_mm(x + w * 0.5, fy, ftxt, fs, font_family=nfont, bold=True)))
            if node.get("sublabel"):
                append_svg_rich_text(g_labels, x + w * 0.5, fsy, node["sublabel"], 7.0, font_sizes_seen, fill="#475569", font_family=nfont)
                text_bboxes.append((f"{nid}_fsub", estimate_text_bbox_mm(x + w * 0.5, fsy, node["sublabel"], 7.0, font_family=nfont)))

        elif node["kind"] == "legend":
            if style_profile == "legacy_card":
                ET.SubElement(
                    g_legend, "rect",
                    {"id": f"box_{nid}", "x": f"{x:.2f}", "y": f"{y:.2f}", "width": f"{w:.2f}", "height": f"{h:.2f}", "rx": "1.8", "fill": "#F8FAFC", "stroke": "#E2E8F0", "stroke-width": "0.3"},
                )
            elif style_profile == "science":
                ET.SubElement(
                    g_legend, "rect",
                    {"id": f"box_{nid}", "x": f"{x:.2f}", "y": f"{y:.2f}", "width": f"{w:.2f}", "height": f"{h:.2f}", "rx": "0.5", "fill": "#F8FAFC", "stroke": "#CBD5E1", "stroke-width": "0.24"},
                )
            else:
                ET.SubElement(
                    g_legend, "line",
                    {"id": f"box_{nid}", "x1": f"{x:.2f}", "y1": f"{y + 0.5:.2f}", "x2": f"{x + w:.2f}", "y2": f"{y + 0.5:.2f}", "stroke": "#CBD5E1", "stroke-width": "0.22"},
                )
            for it in _compute_legend_items_layout(x, y, w, h, colors, style_profile, nfont, eff["meta"].get("cjk_font_family")):
                sw_sz = it["swatch_size"]
                ET.SubElement(
                    g_legend,
                    "rect",
                    {
                        "id": f"swatch_{it['key']}",
                        "x": f"{it['swatch_x']:.2f}",
                        "y": f"{it['swatch_y']:.2f}",
                        "width": f"{sw_sz:.2f}",
                        "height": f"{sw_sz:.2f}",
                        "rx": "0.5",
                        "fill": it["hex"],
                        "stroke": "#334155",
                        "stroke-width": "0.18",
                    },
                )
                append_svg_rich_text(g_legend, it["text_x"], it["text_y"], it["label"], 7.0, font_sizes_seen, anchor="start", font_family=nfont)
                text_bboxes.append((f"legend_{it['key']}", estimate_text_bbox_mm(it["text_x"], it["text_y"], it["label"], 7.0, anchor="start", font_family=nfont)))

    g_panels, g_assets, g_badges, g_labels = layers
    for conn in eff["layout"]["connectors"]:
        fn = node_map[conn["from_node_id"]]
        tn = node_map[conn["to_node_id"]]
        cstyle = conn.get("style", "solid_arrow")
        is_dashed_c = cstyle == "dashed_arrow" or conn.get("_effective_evidence_type") == "hypothetical"
        from_p = conn.get("from_port", "right")
        to_p = conn.get("to_port", "left")
        x1, y1 = _port_coords(fn, from_p)
        x2, y2 = _port_coords(tn, to_p)
        tx1, ty1, tx2, ty2 = _offset_connector_endpoints(conn, x1, y1, x2, y2)
        if cstyle == "zoom_inset" and fn["node_id"] in chrome_map:
            bx0, by0, bx1, by1 = _zoom_bounds(conn, chrome_map)
            tn_ch = chrome_map.get(tn["node_id"])
            is_loupe_tgt = bool(tn_ch and tn_ch.get("chrome") == "loupe" and tn_ch.get("loupe_circle"))
            z_stroke = "#B8381E" if is_loupe_tgt else "#475569"
            if conn.get("crop_source"):
                ET.SubElement(g_conns, "rect", {
                    "x": f"{bx0:.2f}", "y": f"{by0:.2f}", "width": f"{bx1-bx0:.2f}", "height": f"{by1-by0:.2f}",
                    "fill": "none", "stroke": "#FFFFFF", "stroke-width": "0.58", "rx": "0.4",
                })
            ET.SubElement(
                g_conns, "rect",
                {"id": f"{conn['connector_id']}_box", "x": f"{bx0:.2f}", "y": f"{by0:.2f}", "width": f"{bx1 - bx0:.2f}", "height": f"{by1 - by0:.2f}", "rx": "0.3" if is_loupe_tgt else "0.6", "fill": "none", "stroke": z_stroke, "stroke-width": "0.36", **({} if is_loupe_tgt else {"stroke-dasharray": "1.2,0.8"})},
            )
            if is_loupe_tgt:
                lcx, lcy, lr = tn_ch["loupe_circle"]
                bx_edge = bx0 if lcx < (bx0 + bx1) * 0.5 else bx1
                t_top = _circle_tangent_point(bx_edge, by0, lcx, lcy, lr, upper=True)
                t_bot = _circle_tangent_point(bx_edge, by1, lcx, lcy, lr, upper=False)
                # Trace the outer circular arc between tangent points so the translucent
                # frustum stays strictly outside the loupe circle (no split tint across the lens).
                sweep = 0 if lcx >= (bx0 + bx1) * 0.5 else 1
                frustum_d = (
                    f"M {bx_edge:.2f} {by0:.2f} "
                    f"L {t_top[0]:.2f} {t_top[1]:.2f} "
                    f"A {lr:.2f} {lr:.2f} 0 0 {sweep} {t_bot[0]:.2f} {t_bot[1]:.2f} "
                    f"L {bx_edge:.2f} {by1:.2f} Z"
                )
                ET.SubElement(
                    g_conns, "path",
                    {"id": f"{conn['connector_id']}_frustum", "d": frustum_d, "fill": z_stroke, "fill-opacity": "0.08", "stroke": "none"},
                )
                ET.SubElement(g_conns, "line", {"id": f"{conn['connector_id']}_ray1", "x1": f"{bx_edge:.2f}", "y1": f"{by0:.2f}", "x2": f"{t_top[0]:.2f}", "y2": f"{t_top[1]:.2f}", "stroke": z_stroke, "stroke-width": "0.26", "stroke-dasharray": "1.3,1.0", "opacity": "0.68"})
                ET.SubElement(g_conns, "line", {"id": f"{conn['connector_id']}_ray2", "x1": f"{bx_edge:.2f}", "y1": f"{by1:.2f}", "x2": f"{t_bot[0]:.2f}", "y2": f"{t_bot[1]:.2f}", "stroke": z_stroke, "stroke-width": "0.26", "stroke-dasharray": "1.3,1.0", "opacity": "0.68"})
            else:
                if tn_ch and tn_ch["chrome"] == "none":
                    tx0, ty0, tw0, th0 = tn_ch["img_rect"]
                else:
                    tx0, ty0, tw0, th0 = tn["x_mm"], tn["y_mm"], tn["w_mm"], tn["h_mm"]
                ET.SubElement(g_conns, "line", {"id": f"{conn['connector_id']}_ray1", "x1": f"{bx1:.2f}", "y1": f"{by0:.2f}", "x2": f"{tx0:.2f}", "y2": f"{ty0 + 1.2:.2f}", "stroke": "#64748B", "stroke-width": "0.30", "stroke-dasharray": "1.2,0.8"})
                ET.SubElement(g_conns, "line", {"id": f"{conn['connector_id']}_ray2", "x1": f"{bx1:.2f}", "y1": f"{by1:.2f}", "x2": f"{tx0:.2f}", "y2": f"{ty0 + th0 - 1.2:.2f}", "stroke": "#64748B", "stroke-width": "0.30", "stroke-dasharray": "1.2,0.8"})
        elif cstyle == "elbow_arrow":
            xm = (tx1 + tx2) * 0.5
            append_svg_arrow_polyline(
                g_conns,
                [(tx1, ty1), (xm, ty1), (xm, ty2), (tx2, ty2)],
                color="#334155",
                stroke_width_mm=0.52,
                dashed=is_dashed_c,
                dasharray="1.6,1.0",
                group_id=conn["connector_id"],
                head_len_mm=2.60,
                head_hw_mm=0.91,
            )
        elif cstyle == "curved_arrow":
            mx_c, my_c = _curve_control(tx1, ty1, tx2, ty2, conn.get("bend_mm", -5.5))
            append_svg_arrow_quad(
                g_conns,
                tx1,
                ty1,
                mx_c,
                my_c,
                tx2,
                ty2,
                color="#334155",
                stroke_width_mm=0.52,
                dashed=is_dashed_c,
                dasharray="1.6,1.0",
                group_id=conn["connector_id"],
                head_len_mm=2.60,
                head_hw_mm=0.91,
            )
        else:
            parent = g_conns
            endpoints = ((tx1, ty1, tx2, ty2),)
            if cstyle == "reversible_arrow":
                parent = ET.SubElement(g_conns, "g", {"id": conn["connector_id"], "data-reversible": "true"})
                endpoints = _reversible_legs(tx1, ty1, tx2, ty2)
            for i, (ax, ay, bx, by) in enumerate(endpoints):
                line_id = f"{conn['connector_id']}_{i + 1}" if cstyle == "reversible_arrow" else conn["connector_id"]
                append_svg_arrow_line(
                    parent,
                    ax,
                    ay,
                    bx,
                    by,
                    color="#334155",
                    stroke_width_mm=0.52,
                    dashed=is_dashed_c,
                    dasharray="1.6,1.0",
                    group_id=line_id,
                    head_len_mm=2.60,
                    head_hw_mm=0.91,
                )

        is_diag = abs(x2 - x1) >= 2.0 and abs(y2 - y1) >= 2.0
        for key, suffix, label, lx, ly, anchor in _connector_labels(conn, x1, y1, x2, y2, fig_font):
            append_svg_rich_text(g_conns, lx, ly, label, 7.0, font_sizes_seen, anchor=anchor, font_family=fig_font,
                                 weight="bold" if key == "label" else "normal",
                                 fill="#334155" if key == "label" else "#475569",
                                 halo_color="#FFFFFF" if is_diag else None, halo_width=1.6 if is_diag else 0.0)
            name = f"{conn['connector_id']}_{suffix}"
            bb = estimate_text_bbox_mm(lx, ly, label, 7.0, anchor=anchor, font_family=fig_font)
            text_bboxes.append((name, bb))
            conn_label_bboxes.append((name, bb))

    bounds_errors = _check_nodes_in_canvas(eff)
    for ann in eff["layout"]["annotations"]:
        aid = ann["anchor_id"]
        if aid not in anchor_canvas_mm:
            continue
        ax, ay = anchor_canvas_mm[aid]
        ox, oy = ann["offset_mm"]
        tx, ty = ax + ox, ay + oy
        col = colors.get(ann.get("semantic_color_key", ""), "#1E293B")
        text_col = ann.get("text_color") or col
        ET.SubElement(g_ann, "line", {"id": f"leader_{ann['annotation_id']}", "x1": f"{tx:.2f}", "y1": f"{ty:.2f}", "x2": f"{ax:.2f}", "y2": f"{ay:.2f}", "stroke": col, "stroke-width": "0.38"})
        leader_segments.append((f"leader_{ann['annotation_id']}", (tx, ty, ax, ay)))
        ET.SubElement(g_ann, "circle", {"cx": f"{ax:.2f}", "cy": f"{ay:.2f}", "r": "0.75", "fill": col, "stroke": "#FFFFFF", "stroke-width": "0.24"})
        x_label, y_label, al = _annotation_label(
            tx, ty, ox, ann, fig_font, eff["meta"]["canvas_mm"], text_bboxes, bounds_errors
        )
        ann_halo = bool(ann.get("halo", False))
        ann_text = append_svg_rich_text(
            g_ann, x_label, y_label, ann["text"], 7.0, font_sizes_seen,
            fill=text_col, anchor=al, weight="bold", font_family=fig_font,
            halo_color="#FFFFFF" if ann_halo else None, halo_width=0.9 if ann_halo else 0.0,
        )

        ann_text.set("id", "ann_"+ann["annotation_id"])
    resolved_overlays = _resolve_projected_overlays(
        eff, group_map, obj_map, node_map, chrome_map, group_to_node, colors, overlay_visibility_by_group
    )
    for ov in resolved_overlays:
        oid = ov["overlay_id"]
        col = ov["color"]
        halo_c = "#FFFFFF" if ov["halo"] else None
        halo_w = 0.9 if ov["halo"] else 0.0
        if ov["kind"] in ("surface_path", "schematic_overlay", "occluded_path"):
            runs = ov["runs"]
            last_vis_idx = max((idx for idx, (vis, _) in enumerate(runs) if vis), default=-1)
            for idx, (is_vis, pts) in enumerate(runs):
                if not is_vis and ov["occluded_style"] == "hidden":
                    continue
                if len(pts) < 2:
                    continue
                seg_id = f"overlay_{oid}_{'vis' if is_vis else 'occ'}_{idx}"
                if is_vis and ov["arrow_end"] and idx == last_vis_idx:
                    if ov["smooth"] and len(pts) > 2:
                        append_svg_arrow_catmull_rom(
                            g_ann,
                            pts,
                            color=col,
                            stroke_width_mm=float(ov["stroke_width_mm"]),
                            arrow_end=True,
                            linecap="round",
                            linejoin="round",
                            group_id=seg_id,
                        )
                    else:
                        append_svg_arrow_polyline(
                            g_ann,
                            pts,
                            color=col,
                            stroke_width_mm=float(ov["stroke_width_mm"]),
                            arrow_end=True,
                            linecap="round",
                            linejoin="round",
                            group_id=seg_id,
                        )
                else:
                    d_str = _svg_path_d(pts, smooth=ov["smooth"])
                    if not d_str:
                        continue
                    attrs = {
                        "id": seg_id,
                        "d": d_str,
                        "fill": "none",
                        "stroke": col,
                        "stroke-width": f"{ov['stroke_width_mm']:.2f}",
                        "stroke-linecap": "round",
                        "stroke-linejoin": "round",
                    }
                    if not is_vis:
                        attrs["stroke-dasharray"] = "1.4,1.0"
                        attrs["opacity"] = f"{ov['occluded_opacity']:.2f}"
                    ET.SubElement(g_ann, "path", attrs)
            if ov.get("label") and ov.get("label_pos"):
                lx, ly = ov["label_pos"]
                overlay_text = append_svg_rich_text(
                    g_ann, lx, ly, ov["label"], 7.0, font_sizes_seen,
                    fill=col, anchor="middle", weight="bold", font_family=fig_font,
                    halo_color=halo_c, halo_width=halo_w,
                )
                overlay_text.set("id", f"overlay_{oid}_lbl")
                bb = estimate_text_bbox_mm(lx, ly, ov["label"], 7.0, anchor="middle", font_family=fig_font)
                text_bboxes.append((f"overlay_{oid}_lbl", bb))
                if outside_canvas(bb, eff["meta"]["canvas_mm"]["width"], eff["meta"]["canvas_mm"]["height"]):
                    bounds_errors.append(f"annotation_out_of_canvas: overlay_{oid}_lbl estimated bounds {bb}")
        elif ov["kind"] == "dimension_line":
            for t_i, (ta, tb) in enumerate(ov["ticks"]):
                ET.SubElement(
                    g_ann, "line",
                    {"id": f"overlay_{oid}_tick{t_i}", "x1": f"{ta[0]:.2f}", "y1": f"{ta[1]:.2f}", "x2": f"{tb[0]:.2f}", "y2": f"{tb[1]:.2f}", "stroke": col, "stroke-width": "0.28"},
                )
            q0, q1 = ov["q0"], ov["q1"]
            append_svg_arrow_line(
                g_ann,
                float(q0[0]),
                float(q0[1]),
                float(q1[0]),
                float(q1[1]),
                color=col,
                stroke_width_mm=0.34,
                arrow_start=True,
                arrow_end=True,
                group_id=f"overlay_{oid}_dim",
            )
            lx, ly = ov["label_pos"]
            anc = ov["anchor"]
            append_svg_rich_text(
                g_ann, lx, ly, ov["label"], 7.0, font_sizes_seen,
                fill=col, anchor=anc, weight="bold", font_family=fig_font,
                halo_color=halo_c, halo_width=halo_w,
            )
            bb = estimate_text_bbox_mm(lx, ly, ov["label"], 7.0, anchor=anc, font_family=fig_font)
            text_bboxes.append((f"overlay_{oid}_lbl", bb))
            if outside_canvas(bb, eff["meta"]["canvas_mm"]["width"], eff["meta"]["canvas_mm"]["height"]):
                bounds_errors.append(f"annotation_out_of_canvas: overlay_{oid}_lbl estimated bounds {bb}")
        elif ov["kind"] == "scale_bar":
            b0, b1 = ov["b0"], ov["b1"]
            if ov["halo"]:
                ET.SubElement(
                    g_ann, "line",
                    {"x1": f"{b0[0]:.2f}", "y1": f"{b0[1]:.2f}", "x2": f"{b1[0]:.2f}", "y2": f"{b1[1]:.2f}", "stroke": "#FFFFFF", "stroke-width": "1.35", "stroke-linecap": "butt"},
                )
            ET.SubElement(
                g_ann, "line",
                {"id": f"overlay_{oid}_bar", "x1": f"{b0[0]:.2f}", "y1": f"{b0[1]:.2f}", "x2": f"{b1[0]:.2f}", "y2": f"{b1[1]:.2f}", "stroke": col, "stroke-width": "0.75", "stroke-linecap": "butt"},
            )
            lx, ly = ov["label_pos"]
            append_svg_rich_text(
                g_ann, lx, ly, ov["label"], 7.0, font_sizes_seen,
                fill=col, anchor="middle", weight="bold", font_family=fig_font,
                halo_color=halo_c, halo_width=halo_w,
            )
            bb = estimate_text_bbox_mm(lx, ly, ov["label"], 7.0, anchor="middle", font_family=fig_font)
            text_bboxes.append((f"overlay_{oid}_lbl", bb))
            if outside_canvas(bb, eff["meta"]["canvas_mm"]["width"], eff["meta"]["canvas_mm"]["height"]):
                bounds_errors.append(f"annotation_out_of_canvas: overlay_{oid}_lbl estimated bounds {bb}")

    # 6. Build Native Editable PPTX (matching SVG z-order, chrome styles, panel/title/formula_box, zoom_inset, and native 2D shapes)
    prs = Presentation()
    prs.slide_width, prs.slide_height = Mm(W), Mm(H)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    if show_auto_title:
        tb = slide.shapes.add_textbox(Mm(4.0), Mm(2.0), Mm(W - 8.0), Mm(8.0))
        add_pptx_rich_text(tb.text_frame, eff["meta"]["title"], 10.0, font_sizes_seen, bold=True, font_family=fig_font)

    # Render topology zones behind all node containers.
    for zone in eff.get("layout", {}).get("zones", []):
        zsh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(zone["x_mm"]), Mm(zone["y_mm"]), Mm(zone["w_mm"]), Mm(zone["h_mm"]))
        zsh.adjustments[0] = 0.025
        zsh.name = f"zone_{zone['id']}"; strip_pptx_shadow(zsh); zsh.fill.solid(); zsh.fill.fore_color.rgb = RGBColor(*hex_to_rgb(zone.get("fill", "#F8FAFC"))); _set_alpha(zsh, float(zone.get("fill_opacity", 0.55))); zsh.line.color.rgb = RGBColor(*hex_to_rgb(zone.get("border", "#CBD5E1"))); zsh.line.width = Pt(0.55)
        if zone.get("dashed"): lxml_et.SubElement(zsh.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")
        if zone.get("title"):
            ztb = slide.shapes.add_textbox(Mm(zone["x_mm"] + 2), Mm(zone["y_mm"] + 0.8), Mm(zone["w_mm"] - 4), Mm(5)); ztb.name = f"zone_{zone['id']}_title"; ztb.text_frame.margin_left = ztb.text_frame.margin_right = Mm(0.2); add_pptx_rich_text(ztb.text_frame, zone["title"], 7.0, font_sizes_seen, bold=True, align=PP_ALIGN.LEFT, font_family=fig_font)

    # Render `panel` containers first
    for node in eff["layout"]["nodes"]:
        if node.get("kind") != "panel":
            continue
        nid = node["node_id"]
        nfont = _resolve_font_family(eff, node)
        x, y, w, h = node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]
        nst = node.get("style") or {}
        bg_c = nst.get("bg_color", "#F8FAFC")
        bd_c = nst.get("border_color", "#E2E8F0")
        psh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(x), Mm(y), Mm(w), Mm(h))
        psh.name = f"panel_{nid}"
        psh.adjustments[0] = 0.03
        strip_pptx_shadow(psh)
        psh.fill.solid()
        psh.fill.fore_color.rgb = RGBColor(*hex_to_rgb(bg_c))
        psh.line.color.rgb = RGBColor(*hex_to_rgb(bd_c))
        psh.line.width = Pt(0.55)
        if node.get("label"):
            ptb = slide.shapes.add_textbox(Mm(x + 1.5), Mm(y + 0.6), Mm(w - 3.0), Mm(5.2))
            ptb.name = f"panel_lbl_{nid}"
            add_pptx_rich_text(ptb.text_frame, node["label"], 7.5, font_sizes_seen, color_hex="#334155", bold=True, align=PP_ALIGN.LEFT, font_family=nfont)

    pptx_node_shapes: Dict[str, Any] = {}
    for node in paint_order:
        if "type" in node:
            pptx_mark(node, slide, fig_font, font_sizes_seen, eff["meta"].get("cjk_font_family"))
            continue
        nid = node["node_id"]
        nfont = _resolve_font_family(eff, node)
        x, y, w, h = node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]
        if node["kind"] == "scene_group":
            gid = node["ref_id"]
            grp = group_map[gid]
            tier = effective_node_evidence_tier(node, group_map, obj_map, entity_map)
            ch = chrome_map[nid]
            nst = ch["style"]
            chrome_kind = ch["chrome"]
            bg_c = nst.get("bg_color", "#FFFFFF")
            bd_c = nst.get("border_color", "#CBD5E1" if chrome_kind in ("card", "frame") else "#94A3B8")

            if chrome_kind == "card":
                card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(x), Mm(y), Mm(w), Mm(h))
                card.name = nid
                card.adjustments[0] = 0.06
                strip_pptx_shadow(card)
                card.fill.solid()
                card.fill.fore_color.rgb = RGBColor(*hex_to_rgb(bg_c))
                card.line.color.rgb = RGBColor(*hex_to_rgb(bd_c))
                card.line.width = Pt(0.65)
                pptx_node_shapes[nid] = card
            elif chrome_kind == "frame":
                card = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(x), Mm(y), Mm(w), Mm(h))
                card.name = nid
                strip_pptx_shadow(card)
                card.fill.solid()
                card.fill.fore_color.rgb = RGBColor(*hex_to_rgb(bg_c))
                card.line.color.rgb = RGBColor(*hex_to_rgb(bd_c))
                card.line.width = Pt(0.55)
                if tier == "hypothetical" and ch["evidence_display"] == "glyph":
                    lxml_et.SubElement(card.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")
                pptx_node_shapes[nid] = card
            elif chrome_kind == "loupe" and ch.get("loupe_circle") is not None:
                lcx, lcy, lr = ch["loupe_circle"]
                ring = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(lcx - lr), Mm(lcy - lr), Mm(2.0 * lr), Mm(2.0 * lr))
                ring.name = nid
                ring._element.nvSpPr.cNvPr.set("descr", f"evidence-tier:{tier}")
                strip_pptx_shadow(ring)
                ring.fill.solid()
                ring.fill.fore_color.rgb = RGBColor(*hex_to_rgb(bg_c))
                ring.line.color.rgb = RGBColor(*hex_to_rgb(nst.get("border_color", "#CBD5E1")))
                ring.line.width = Pt(0.75)
                pptx_node_shapes[nid] = ring
            elif chrome_kind == "underline":
                ul = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(x), Mm(y + h), Mm(x + w), Mm(y + h))
                ul.name = nid
                strip_pptx_shadow(ul)
                ul.line.color.rgb = RGBColor(*hex_to_rgb(bd_c))
                ul.line.width = Pt(0.6)

            img_x, img_y, img_w, img_h = ch["img_rect"]
            if nid in pictures:
                pictures[nid].pptx(slide)
            elif not _is_vector_group(grp, obj_map, modality):
                source = io.BytesIO(crop_pngs[nid]) if nid in crop_pngs else str(group_pngs[gid])
                pic = slide.shapes.add_picture(source, Mm(img_x), Mm(img_y), width=Mm(img_w), height=Mm(img_h))
                pic.name = f"crop_{nid}" if nid in crop_pngs else f"asset_{gid}"
                pic._element.nvPicPr.cNvPr.set("descr", f"evidence-tier:{tier}")
                if chrome_kind == "loupe" and ch.get("loupe_circle") is not None:
                    # Clip raster loupe picture natively to an ellipse in PowerPoint (matches SVG clipPath)
                    prst = pic._element.spPr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}prstGeom")
                    if prst is not None:
                        prst.set("prst", "ellipse")
                    else:
                        pg = lxml_et.SubElement(
                            pic._element.spPr,
                            "{http://schemas.openxmlformats.org/drawingml/2006/main}prstGeom",
                            {"prst": "ellipse"},
                        )
                        lxml_et.SubElement(pg, "{http://schemas.openxmlformats.org/drawingml/2006/main}avLst")
            elif nid in cached_ext_svgs:
                vec_start_idx = len(slide.shapes)
                for svg_layer in cached_ext_svgs[nid]:
                    px, py, pw, ph = svg_layer.pptx_rect
                    picture = slide.shapes.add_picture(
                        io.BytesIO(svg_layer.pptx_png_bytes), Mm(px), Mm(py), Mm(pw), Mm(ph)
                    )
                    picture.name = f"external_svg:{svg_layer.oid}:whole_panel_movable"
                    _embed_svg_blip_with_png_fallback(slide, picture, svg_layer.pptx_svg_bytes)
                    strip_pptx_shadow(picture)
                if len(slide.shapes) > vec_start_idx:
                    c_nv = slide.shapes[vec_start_idx]._element.find(
                        ".//{http://schemas.openxmlformats.org/presentationml/2006/main}cNvPr"
                    )
                    if c_nv is not None and not c_nv.get("descr"):
                        c_nv.set("descr", f"evidence-tier:{tier}")
            else:
                vec_start_idx = len(slide.shapes)
                render_pptx_vector2d(
                    slide,
                    grp,
                    obj_map,
                    colors,
                    img_x,
                    img_y,
                    img_w,
                    img_h,
                    modality="vector_2d" if modality in RASTER_3D_MODALITIES else modality,
                    evidence_map=evidence_map,
                    entity_map=entity_map,
                    base_dir=resolve_base,
                    ext_map=ext_map,
                    allow_extensions=allow_extensions,
                    trust_mode=trust_mode,
                    approval_registry_path=approval_registry_path,
                    font_family=nfont,
                    dpi=int(eff["meta"]["dpi"]),
                )
                if len(slide.shapes) > vec_start_idx:
                    c_nv = slide.shapes[vec_start_idx]._element.find(
                        ".//{http://schemas.openxmlformats.org/presentationml/2006/main}cNvPr"
                    )
                    if c_nv is not None and not c_nv.get("descr"):
                        c_nv.set("descr", f"evidence-tier:{tier}")

            if ch["numbering"] == "step" and ch["num_badge_bbox"] is not None:
                pill = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(x + 1.4), Mm(y + 1.4), Mm(4.2), Mm(4.2))
                pill.name = f"badge_{nid}"
                pill._element.nvSpPr.cNvPr.set("descr", f"evidence-tier:{tier}")
                strip_pptx_shadow(pill)
                pill.fill.solid()
                pill.fill.fore_color.rgb = RGBColor(0x1E, 0x29, 0x3B)
                pill.line.fill.background()
                pill.text_frame.margin_left = pill.text_frame.margin_right = pill.text_frame.margin_top = pill.text_frame.margin_bottom = 0
                add_pptx_rich_text(pill.text_frame, ch["panel_letter_text"], 7.0, font_sizes_seen, color_hex="#FFFFFF", bold=True, font_family=nfont)
            elif ch["numbering"] == "panel_letter" and ch["num_badge_bbox"] is not None:
                nb_x = ch["num_badge_bbox"][0]
                pltb = slide.shapes.add_textbox(Mm(max(0.0, nb_x - 0.2)), Mm(y + 0.3), Mm(5.0), Mm(5.0))
                pltb.name = f"badge_{nid}"
                pltb._element.nvSpPr.cNvPr.set("descr", f"evidence-tier:{tier}")
                pltb.text_frame.margin_left = pltb.text_frame.margin_top = Mm(0.1)
                add_pptx_rich_text(pltb.text_frame, ch["panel_letter_text"], 9.0, font_sizes_seen, color_hex="#0F172A", bold=True, align=PP_ALIGN.LEFT, font_family=nfont)

            ev_txt, ev_fg, ev_bg = EVIDENCE_BADGE_STYLE[tier]
            ev_bb = ch["ev_badge_bbox"]
            if ev_bb is not None:
                ev_x, ev_y, ev_x2, ev_y2 = ev_bb
                ev_w, ev_h = ev_x2 - ev_x, ev_y2 - ev_y
                if ch["evidence_display"] in ("stamp", "chip"):
                    disp_txt = ev_txt if ch["evidence_display"] == "stamp" else EVIDENCE_CHIP_TEXT[tier]
                    ev_sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(ev_x), Mm(ev_y), Mm(ev_w), Mm(ev_h))
                    ev_sh.name = f"ev_badge_{nid}"
                    ev_sh._element.nvSpPr.cNvPr.set("descr", f"evidence-tier:{tier}")
                    ev_sh.adjustments[0] = 0.25
                    strip_pptx_shadow(ev_sh)
                    ev_sh.fill.solid()
                    ev_sh.fill.fore_color.rgb = RGBColor(*hex_to_rgb(ev_bg))
                    ev_sh.line.color.rgb = RGBColor(*hex_to_rgb(ev_fg))
                    ev_sh.line.width = Pt(0.45)
                    ev_sh.text_frame.margin_left = ev_sh.text_frame.margin_right = ev_sh.text_frame.margin_top = ev_sh.text_frame.margin_bottom = 0
                    add_pptx_rich_text(ev_sh.text_frame, disp_txt, 7.0, font_sizes_seen, color_hex=ev_fg, bold=True, font_family=nfont)
                else:
                    ev_sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(ev_x), Mm(ev_y), Mm(ev_w), Mm(ev_h))
                    ev_sh.name = f"ev_badge_{nid}"
                    ev_sh._element.nvSpPr.cNvPr.set("descr", f"evidence-tier:{tier}")
                    strip_pptx_shadow(ev_sh)
                    ev_sh.fill.solid()
                    ev_sh.fill.fore_color.rgb = RGBColor(*hex_to_rgb(ev_fg if tier == "data_derived" else (ev_bg if tier == "hypothetical" else "#FFFFFF")))
                    ev_sh.line.color.rgb = RGBColor(*hex_to_rgb(ev_fg))
                    ev_sh.line.width = Pt(0.6)
                    if tier == "hypothetical":
                        lxml_et.SubElement(ev_sh.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")

            if ch["label_position"] != "none" and (node.get("label") or node.get("sublabel")):
                if ch["inline_top_header"]:
                    ltb = slide.shapes.add_textbox(Mm(x + 6.0), Mm(y + 0.5), Mm(max(8.0, w - 14.0)), Mm(5.2))
                    ltb.name = f"label_{nid}"
                    ltb.text_frame.word_wrap = False
                    ltb.text_frame.margin_left = ltb.text_frame.margin_top = ltb.text_frame.margin_bottom = Mm(0.2)
                    add_pptx_rich_text(ltb.text_frame, node["label"], 7.5, font_sizes_seen, bold=True, align=PP_ALIGN.LEFT, first_para=True, font_family=nfont)
                else:
                    if ch["label_position"] == "top":
                        ltb_y = y + 4.4
                        ltb_h = 8.8 if node.get("sublabel") else 5.0
                    elif ch["is_legacy_geom"]:
                        ltb_y = y + h - (9.2 if node.get("sublabel") else 5.2)
                        ltb_h = 8.8 if node.get("sublabel") else 5.0
                    else:
                        ltb_h = 9.2 if node.get("sublabel") else 5.2
                        ltb_y = y + h - (ltb_h + 0.6)
                    ltb = slide.shapes.add_textbox(Mm(x + 0.5), Mm(ltb_y), Mm(w - 1.0), Mm(ltb_h))
                    ltb.name = f"label_{nid}"
                    ltb.text_frame.word_wrap = True
                    ltb.text_frame.margin_top = ltb.text_frame.margin_bottom = Mm(0.15)
                    if node.get("label"):
                        add_pptx_rich_text(ltb.text_frame, node["label"], 7.5, font_sizes_seen, bold=True, first_para=True, font_family=nfont)
                    if node.get("sublabel"):
                        add_pptx_rich_text(ltb.text_frame, node["sublabel"], 7.0, font_sizes_seen, color_hex="#475569", first_para=not bool(node.get("label")), font_family=nfont)

        elif node["kind"] == "title":
            nst = node.get("style") or {}
            fs = float(nst.get("font_size_pt", 10.0))
            txt = node.get("label") or eff["meta"]["title"]
            ttb = slide.shapes.add_textbox(Mm(x), Mm(y), Mm(w), Mm(h))
            ttb.name = nid
            add_pptx_rich_text(ttb.text_frame, txt, fs, font_sizes_seen, bold=True, font_family=nfont)

        elif node["kind"] == "formula_box":
            nst = node.get("style") or {}
            fs = float(nst.get("font_size_pt", 7.5))
            bg_c = nst.get("bg_color", "#F8FAFC")
            bd_c = nst.get("border_color", "#CBD5E1")
            fchrome = nst.get("chrome", "frame")
            ent = entity_map.get(node.get("entity_id", ""), {})
            ftxt = node.get("label") or ent.get("formula") or ent.get("name") or ""
            fsh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(x), Mm(y), Mm(w), Mm(h))
            fsh.name = nid
            strip_pptx_shadow(fsh)
            fsh.fill.solid()
            fsh.fill.fore_color.rgb = RGBColor(*hex_to_rgb(bg_c))
            if fchrome != "none":
                fsh.line.color.rgb = RGBColor(*hex_to_rgb(bd_c))
                fsh.line.width = Pt(0.55)
            else:
                fsh.line.fill.background()
            fsh.text_frame.word_wrap = True
            if ftxt:
                add_pptx_rich_text(fsh.text_frame, ftxt, fs, font_sizes_seen, bold=True, first_para=True, font_family=nfont)
            if node.get("sublabel"):
                add_pptx_rich_text(fsh.text_frame, node["sublabel"], 7.0, font_sizes_seen, color_hex="#475569", first_para=not bool(ftxt), font_family=nfont)

        elif node["kind"] == "legend":
            if style_profile == "legacy_card":
                lbox = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(x), Mm(y), Mm(w), Mm(h))
                lbox.name = nid
                lbox.adjustments[0] = 0.14
                strip_pptx_shadow(lbox)
                lbox.fill.solid()
                lbox.fill.fore_color.rgb = RGBColor(0xF8, 0xFA, 0xFC)
                lbox.line.color.rgb = RGBColor(0xE2, 0xE8, 0xF0)
                lbox.line.width = Pt(0.6)
            elif style_profile == "science":
                lbox = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(x), Mm(y), Mm(w), Mm(h))
                lbox.name = nid
                strip_pptx_shadow(lbox)
                lbox.fill.solid()
                lbox.fill.fore_color.rgb = RGBColor(0xF8, 0xFA, 0xFC)
                lbox.line.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)
                lbox.line.width = Pt(0.55)
            else:
                lline = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(x), Mm(y + 0.5), Mm(x + w), Mm(y + 0.5))
                lline.name = nid
                strip_pptx_shadow(lline)
                lline.line.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)
                lline.line.width = Pt(0.5)
            for it in _compute_legend_items_layout(x, y, w, h, colors, style_profile, nfont, eff["meta"].get("cjk_font_family")):
                sw_sz = it["swatch_size"]
                sw = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(it["swatch_x"]), Mm(it["swatch_y"]), Mm(sw_sz), Mm(sw_sz))
                sw.name = f"swatch_{it['key']}"
                sw.adjustments[0] = 0.18
                strip_pptx_shadow(sw)
                sw.fill.solid()
                sw.fill.fore_color.rgb = RGBColor(*hex_to_rgb(it["hex"]))
                sw.line.color.rgb = RGBColor(0x33, 0x41, 0x55)
                sw.line.width = Pt(0.45)
                st_tb = slide.shapes.add_textbox(Mm(it["text_x"] - 0.3), Mm(it["swatch_y"] - 1.3), Mm(max(12.0, it["slot_w"] + 2.0)), Mm(6.0))
                st_tb.text_frame.margin_left, st_tb.text_frame.margin_right = Mm(0.3), Mm(0.2)
                st_tb.text_frame.word_wrap = False
                add_pptx_rich_text(st_tb.text_frame, it["label"], 7.0, font_sizes_seen, align=PP_ALIGN.LEFT, font_family=nfont)

    for conn in eff["layout"]["connectors"]:
        fn = node_map[conn["from_node_id"]]
        tn = node_map[conn["to_node_id"]]
        cstyle = conn.get("style", "solid_arrow")
        is_dashed_c = cstyle == "dashed_arrow" or conn.get("_effective_evidence_type") == "hypothetical"
        from_p = conn.get("from_port", "right")
        to_p = conn.get("to_port", "left")
        x1, y1 = _port_coords(fn, from_p)
        x2, y2 = _port_coords(tn, to_p)
        target_pad = 1.2 if cstyle in ("curved_arrow", "reversible_arrow") else 1.0
        tx1, ty1, tx2, ty2 = _offset_connector_endpoints(conn, x1, y1, x2, y2, target_pad=target_pad)
        if cstyle == "zoom_inset" and fn["node_id"] in chrome_map:
            bx0, by0, bx1, by1 = _zoom_bounds(conn, chrome_map)
            tn_ch = chrome_map.get(tn["node_id"])
            is_loupe_tgt = bool(tn_ch and tn_ch.get("chrome") == "loupe" and tn_ch.get("loupe_circle"))
            z_rgb = RGBColor(0xB8, 0x38, 0x1E) if is_loupe_tgt else RGBColor(0x47, 0x55, 0x69)
            if conn.get("crop_source"):
                outline = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(bx0), Mm(by0), Mm(bx1-bx0), Mm(by1-by0))
                outline.name = f"{conn['connector_id']}_outline"
                strip_pptx_shadow(outline)
                outline.fill.background()
                outline.line.color.rgb = RGBColor(255, 255, 255)
                outline.line.width = Pt(1.6)
            zbox = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(bx0), Mm(by0), Mm(bx1 - bx0), Mm(by1 - by0))
            zbox.name = f"{conn['connector_id']}_box"
            strip_pptx_shadow(zbox)
            zbox.fill.background()
            zbox.line.color.rgb = z_rgb
            zbox.line.width = Pt(0.85)
            if not is_loupe_tgt:
                lxml_et.SubElement(zbox.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")
            if is_loupe_tgt:
                lcx, lcy, lr = tn_ch["loupe_circle"]
                bx_edge = bx0 if lcx < (bx0 + bx1) * 0.5 else bx1
                t_top = _circle_tangent_point(bx_edge, by0, lcx, lcy, lr, upper=True)
                t_bot = _circle_tangent_point(bx_edge, by1, lcx, lcy, lr, upper=False)
                ray_pairs = ((bx_edge, by0, t_top[0], t_top[1]), (bx_edge, by1, t_bot[0], t_bot[1]))
            else:
                if tn_ch and tn_ch["chrome"] == "none":
                    tx0, ty0, tw0, th0 = tn_ch["img_rect"]
                else:
                    tx0, ty0, tw0, th0 = tn["x_mm"], tn["y_mm"], tn["w_mm"], tn["h_mm"]
                ray_pairs = ((bx1, by0, tx0, ty0 + 1.2), (bx1, by1, tx0, ty0 + th0 - 1.2))
            for r_i, (rx1, ry1, rx2, ry2) in enumerate(ray_pairs, start=1):
                ray = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(rx1), Mm(ry1), Mm(rx2), Mm(ry2))
                ray.name = f"{conn['connector_id']}_ray{r_i}"
                ray.line.color.rgb = z_rgb if is_loupe_tgt else RGBColor(0x64, 0x74, 0x8B)
                ray.line.width = Pt(0.7)
                lxml_et.SubElement(ray.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")
        elif cstyle == "curved_arrow":
            points = _curve_points(tx1, ty1, tx2, ty2, conn.get("bend_mm", -5.5))
            for i, (start, end) in enumerate(zip(points, points[1:]), start=1):
                _add_pptx_connector(slide, f"{conn['connector_id']}_segment_{i:02}", (*start, *end),
                                    dashed=is_dashed_c, arrow=i == len(points) - 1)
        elif cstyle == "reversible_arrow":
            for i, leg in enumerate(_reversible_legs(tx1, ty1, tx2, ty2), start=1):
                _add_pptx_connector(slide, f"{conn['connector_id']}_{i}", leg, dashed=is_dashed_c)
        else:
            c_sh = _add_pptx_connector(slide, conn["connector_id"], (tx1, ty1, tx2, ty2),
                                        dashed=is_dashed_c, elbow=cstyle == "elbow_arrow")
            if conn["from_node_id"] in pptx_node_shapes and conn["to_node_id"] in pptx_node_shapes:
                c_sh.begin_connect(pptx_node_shapes[conn["from_node_id"]], _port_idx_pptx(from_p))
                c_sh.end_connect(pptx_node_shapes[conn["to_node_id"]], _port_idx_pptx(to_p))

        is_diag = abs(x2 - x1) >= 2.0 and abs(y2 - y1) >= 2.0
        for key, suffix, label, lx, ly, anchor in _connector_labels(conn, x1, y1, x2, y2, fig_font):
            bold = key == "label"
            width = max(12.0, measure_text_width_mm(label, 7.0, fig_font, bold=bold) + 2.0)
            if anchor == "end":
                left, align = lx - width, PP_ALIGN.RIGHT
            elif anchor == "middle":
                left, align = lx - width / 2, PP_ALIGN.CENTER
            else:
                left, align = lx, PP_ALIGN.LEFT
            textbox = slide.shapes.add_textbox(Mm(left), Mm(ly - 2.4), Mm(width), Mm(3.2))
            textbox.name = f"{suffix}_{conn['connector_id']}"
            tf = textbox.text_frame
            tf.margin_left = tf.margin_right = Mm(0.2)
            tf.margin_top = tf.margin_bottom = 0
            tf.word_wrap = False
            if is_diag:
                textbox.fill.solid()
                textbox.fill.fore_color.rgb = RGBColor(255, 255, 255)
                _set_alpha(textbox, 0.85)
            add_pptx_rich_text(tf, label, 7.0, font_sizes_seen, bold=bold,
                               color_hex="#334155" if bold else "#475569", font_family=fig_font,
                               align=align)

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
        ldr.line.width = Pt(0.85)
        dot = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(ax - 0.75), Mm(ay - 0.75), Mm(1.5), Mm(1.5))
        dot.name = f"dot_{ann['annotation_id']}"
        strip_pptx_shadow(dot)
        dot.fill.solid()
        dot.fill.fore_color.rgb = rgb
        dot.line.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        atb = slide.shapes.add_textbox(Mm(tx - (0 if ox >= 0 else 22)), Mm(ty - 2.6), Mm(22.0), Mm(5.2))
        atb.name = f"ann_{ann['annotation_id']}"
        atb.text_frame.margin_left = atb.text_frame.margin_right = Mm(0.3)
        atb.text_frame.margin_top = atb.text_frame.margin_bottom = Mm(0.2)
        atb.text_frame.word_wrap = False
        add_pptx_rich_text(
            atb.text_frame, ann["text"], 7.0, font_sizes_seen,
            color_hex=text_hex, bold=True, align=PP_ALIGN.LEFT if ox >= 0 else PP_ALIGN.RIGHT,
            font_family=fig_font, halo=bool(ann.get("halo", False)),
        )

    for ov in resolved_overlays:
        oid = ov["overlay_id"]
        col = ov["color"]
        if ov["kind"] in ("surface_path", "schematic_overlay", "occluded_path"):
            runs = ov["runs"]
            last_vis_idx = max((idx for idx, (vis, _) in enumerate(runs) if vis), default=-1)
            for idx, (is_vis, pts) in enumerate(runs):
                if not is_vis and ov["occluded_style"] == "hidden":
                    continue
                _add_pptx_overlay_polyline(
                    slide,
                    pts,
                    name=f"overlay_{oid}_{'vis' if is_vis else 'occ'}_{idx}",
                    color_hex=col,
                    stroke_width_mm=ov["stroke_width_mm"],
                    dashed=not is_vis,
                    opacity=1.0 if is_vis else ov["occluded_opacity"],
                    arrow_end=bool(is_vis and ov["arrow_end"] and idx == last_vis_idx),
                )
            if ov.get("label") and ov.get("label_pos"):
                lx, ly = ov["label_pos"]
                tb = slide.shapes.add_textbox(Mm(lx - 12.0), Mm(ly - 2.6), Mm(24.0), Mm(5.0))
                tb.name = f"overlay_{oid}_lbl"
                tb.text_frame.word_wrap = False
                add_pptx_rich_text(tb.text_frame, ov["label"], 7.0, font_sizes_seen, color_hex=col, bold=True, align=PP_ALIGN.CENTER, font_family=fig_font, halo=ov["halo"])
        elif ov["kind"] == "dimension_line":
            for t_i, (ta, tb_pt) in enumerate(ov["ticks"]):
                _add_pptx_overlay_polyline(slide, [ta, tb_pt], name=f"overlay_{oid}_tick{t_i}", color_hex=col, stroke_width_mm=0.28)
            _add_pptx_overlay_polyline(
                slide, [ov["q0"], ov["q1"]], name=f"overlay_{oid}_dim", color_hex=col,
                stroke_width_mm=0.34, arrow_start=True, arrow_end=True,
            )
            lx, ly = ov["label_pos"]
            anc = ov["anchor"]
            al_p = PP_ALIGN.LEFT if anc == "start" else (PP_ALIGN.RIGHT if anc == "end" else PP_ALIGN.CENTER)
            x_box = lx if anc == "start" else (lx - 22.0 if anc == "end" else lx - 11.0)
            tb = slide.shapes.add_textbox(Mm(x_box), Mm(ly - 2.8), Mm(22.0), Mm(5.0))
            tb.name = f"overlay_{oid}_lbl"
            tb.text_frame.word_wrap = False
            add_pptx_rich_text(tb.text_frame, ov["label"], 7.0, font_sizes_seen, color_hex=col, bold=True, align=al_p, font_family=fig_font, halo=ov["halo"])
        elif ov["kind"] == "scale_bar":
            b0, b1 = ov["b0"], ov["b1"]
            if ov["halo"]:
                _add_pptx_overlay_polyline(slide, [b0, b1], name=f"overlay_{oid}_bar_halo", color_hex="#FFFFFF", stroke_width_mm=1.35)
            _add_pptx_overlay_polyline(slide, [b0, b1], name=f"overlay_{oid}_bar", color_hex=col, stroke_width_mm=0.75)
            lx, ly = ov["label_pos"]
            tb = slide.shapes.add_textbox(Mm(lx - 11.0), Mm(ly - 3.0), Mm(22.0), Mm(4.8))
            tb.name = f"overlay_{oid}_lbl"
            tb.text_frame.word_wrap = False
            add_pptx_rich_text(tb.text_frame, ov["label"], 7.0, font_sizes_seen, color_hex=col, bold=True, align=PP_ALIGN.CENTER, font_family=fig_font, halo=ov["halo"])

    # 7. Hard layout, canvas bounds & leader-vs-badge intersection check (FAIL-FAST!)
    min_font_req = float(eff["constraints"]["hard"].get("min_font_pt", 7.0))
    has_internal_vector_text = any(
        gn.get("generator") in ("schematic_scene", "band_alignment", "energy_profile", "catalytic_cycle", "molecule_2d", "external_svg")
        for gn in eff.get("geometry_nodes", [])
    )
    eff_fonts = font_sizes_seen if (font_sizes_seen or not has_internal_vector_text) else [min_font_req]
    if not eff_fonts and pictures:
        min_font_req = 0.0
    violations = bounds_errors + check_layout_hard_constraints(
        text_bboxes, conn_label_bboxes, card_bboxes, badge_bboxes, leader_segments, eff_fonts, min_font_req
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
        "quality": eff_quality,
        "rendered_groups": rendered_groups,
        "cached_groups": cached_groups,
        "geometry_cached_groups": geometry_cached_groups,
        "base_layers_cached": base_layers_cached,
        "anchor_canvas_mm": {k: [round(v[0], 2), round(v[1], 2)] for k, v in anchor_canvas_mm.items()},
        "hard_constraints": {"min_font_pt_seen": min(eff_fonts, default=None), "violations": []},
        "compile_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }
