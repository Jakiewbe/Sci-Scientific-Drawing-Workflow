"""L4 Hybrid Layered Compositor: Figure IR -> Layered SVG + Native PPTX + figure.project/.

Hardened after Round 1 Critical Review (B1-B4):
- B1: Exact chemical formula tokenizer (unbraced subscripts match digits only; SVG baseline-shift).
- B2: Strict content-addressed cache keyed by hash (never serves stale prev path on A->B->A rollback),
      atomic PNG write, render exit_code & image verification, portable relative paths, complete hash inputs.
- B3: Validates both raw and override-merged IR, renders visible evidence badges derived from entity tier,
      and keeps debug/backend metadata out of publication figures.
- B4: Enforces min_font_pt across BOTH SVG and PPTX, checks ALL text/badge/connector/legend/card-border
      collisions and FAILS hard on violation, and enforces edit_state.locked_objects via locked_snapshots.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from lxml import etree as lxml_et
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Mm, Pt

from poc.compositor.projection import project_point_3d_to_uv
from poc.figure_ir.validator import EVIDENCE_RANK, validate_ir
from poc.routes.vector2d_gen import render_group_vector2d

COMPOSITOR_VERSION = "0.2.1"

# B1 fix: unbraced subscripts match digits ONLY (Fe_3O_4 -> Fe + sub(3) + O + sub(4));
# unbraced superscripts match ion charges (Li^+, Fe^3+, SO_4^2-) or digits; braces allow arbitrary text.
_TOKEN_RE = re.compile(r"(_\{[^}]+\}|_[0-9]+|\^\{[^}]+\}|\^[0-9]*[+\-]|\^[0-9]+)")


def parse_chem_runs(text: str) -> List[Tuple[str, str]]:
    """Split text into [(segment, mode)] where mode in {'normal', 'sub', 'super'}."""
    runs: List[Tuple[str, str]] = []
    pos = 0
    for m in _TOKEN_RE.finditer(text):
        if m.start() > pos:
            runs.append((text[pos : m.start()], "normal"))
        tok = m.group(0)
        mode = "sub" if tok.startswith("_") else "super"
        val = tok[1:]
        if val.startswith("{") and val.endswith("}"):
            val = val[1:-1]
        runs.append((val, mode))
        pos = m.end()
    if pos < len(text):
        runs.append((text[pos:], "normal"))
    return runs or [(text, "normal")]


def _hex_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def compute_group_hash(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    color_semantics: Dict[str, str],
    backend_tag: str,
    render_params: Optional[Dict[str, Any]] = None,
) -> str:
    members = [obj_map[oid] for oid in group["member_object_ids"]]
    used_colors: Dict[str, str] = {}
    for m in members:
        for pk, pv in m.get("params", {}).items():
            if pk.endswith("_color_key") and isinstance(pv, str) and pv in color_semantics:
                used_colors[pv] = color_semantics[pv]
    payload = {
        "compositor_version": COMPOSITOR_VERSION,
        "group": group,
        "members": members,
        "colors": used_colors,
        "backend": backend_tag,
        "render_params": render_params or {},
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _verify_png_file(path: Path) -> bool:
    if not path.exists() or path.stat().st_size == 0:
        return False
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im2:
            if im2.width <= 0 or im2.height <= 0:
                return False
        return True
    except Exception:
        return False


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


def _index_editable_objects(ir: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    idx: Dict[str, Dict[str, Any]] = {}
    for n in ir.get("layout", {}).get("nodes", []):
        idx[n["node_id"]] = n
    for c in ir.get("layout", {}).get("connectors", []):
        idx[c["connector_id"]] = c
    for a in ir.get("layout", {}).get("annotations", []):
        idx[a["annotation_id"]] = a
    for g in ir.get("geometry_nodes", []):
        idx[g["object_id"]] = g
    return idx


def _enforce_locks_and_apply_overrides(ir: Dict[str, Any]) -> Dict[str, Any]:
    """B4 fix: Enforce edit_state.locked_objects via locked_snapshots before applying user_overrides."""
    edit_state = ir.setdefault("edit_state", {})
    locked_ids = edit_state.get("locked_objects", [])
    snapshots = edit_state.setdefault("locked_snapshots", {})
    overrides = edit_state.get("user_overrides", {})

    raw_index = _index_editable_objects(ir)
    for lid in locked_ids:
        if lid not in raw_index:
            raise ValueError(f"LOCK_ERROR locked object '{lid}' does not exist in Figure IR")
        current_digest = hashlib.sha256(
            json.dumps(raw_index[lid], sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:16]
        if lid not in snapshots:
            snapshots[lid] = current_digest
        elif snapshots[lid] != current_digest:
            raise ValueError(
                f"LOCK_VIOLATION locked object '{lid}' was mutated directly outside user_overrides "
                f"(expected digest {snapshots[lid]}, got {current_digest})"
            )

    eff = copy.deepcopy(ir)
    eff_index = _index_editable_objects(eff)
    for oid, ov in overrides.items():
        if oid in eff_index and isinstance(ov, dict):
            eff_index[oid].update(ov)
    return eff


def _estimate_text_bbox_mm(
    x: float, y: float, text: str, font_pt: float, anchor: str = "middle"
) -> Tuple[float, float, float, float]:
    clean = re.sub(r"[_^{}]", "", text)
    h_mm = font_pt * 0.3528 * 1.15
    w_mm = len(clean) * font_pt * 0.3528 * 0.54
    if anchor == "middle":
        return (x - w_mm / 2, y - h_mm * 0.8, x + w_mm / 2, y + h_mm * 0.25)
    if anchor == "end":
        return (x - w_mm, y - h_mm * 0.8, x, y + h_mm * 0.25)
    return (x, y - h_mm * 0.8, x + w_mm, y + h_mm * 0.25)


def _boxes_overlap(
    a: Tuple[float, float, float, float], b: Tuple[float, float, float, float], pad: float = 0.15
) -> bool:
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def _append_svg_rich_text(
    parent: ET.Element,
    x: float,
    y: float,
    text: str,
    font_pt: float,
    fill: str = "#0F172A",
    anchor: str = "middle",
    weight: str = "normal",
    font_family: str = "Arial, Helvetica, sans-serif",
) -> ET.Element:
    t = ET.SubElement(
        parent,
        "text",
        {
            "x": f"{x:.2f}",
            "y": f"{y:.2f}",
            "font-family": font_family,
            "font-size": f"{font_pt * 0.3528:.2f}",
            "font-weight": weight,
            "fill": fill,
            "text-anchor": anchor,
        },
    )
    for seg, mode in parse_chem_runs(text):
        if mode == "normal":
            sp = ET.SubElement(t, "tspan")
            sp.text = seg
        elif mode == "sub":
            sp = ET.SubElement(
                t,
                "tspan",
                {
                    "font-size": f"{font_pt * 0.3528 * 0.72:.2f}",
                    "baseline-shift": "sub",
                },
            )
            sp.text = seg
        else:
            sp = ET.SubElement(
                t,
                "tspan",
                {
                    "font-size": f"{font_pt * 0.3528 * 0.72:.2f}",
                    "baseline-shift": "super",
                },
            )
            sp.text = seg
    return t


def _strip_pptx_shadow(shape) -> None:
    shape.shadow.inherit = False
    spPr = shape._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}spPr")
    if spPr is not None:
        for old in spPr.findall("{http://schemas.openxmlformats.org/drawingml/2006/main}effectLst"):
            spPr.remove(old)
        lxml_et.SubElement(spPr, "{http://schemas.openxmlformats.org/drawingml/2006/main}effectLst")


def _set_fill_alpha_pptx(shape, alpha_0_1: float) -> None:
    spPr = shape._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}spPr")
    if spPr is None:
        return
    sf = spPr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}solidFill")
    if sf is None or len(sf) == 0:
        return
    clr = sf[0]
    for old in clr.findall("{http://schemas.openxmlformats.org/drawingml/2006/main}alpha"):
        clr.remove(old)
    al = lxml_et.SubElement(clr, "{http://schemas.openxmlformats.org/drawingml/2006/main}alpha")
    al.set("val", str(int(round(alpha_0_1 * 100000))))


def _draw_pptx_vector2d(
    slide, gid: str, generator: str, params: Dict[str, Any], colors: Dict[str, str], x: float, y: float, w: float, h: float
) -> None:
    cx, cy = x + w * 0.5, y + h * 0.52
    s = min(w, h)

    def _rect(rx, ry, rw, rh, fill_hex, stroke_hex=None, alpha=1.0, rounded=False, stroke_pt=0.6):
        sh = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE,
            Mm(rx), Mm(ry), Mm(rw), Mm(rh),
        )
        _strip_pptx_shadow(sh)
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor(*_hex_rgb(fill_hex))
        if alpha < 0.999:
            _set_fill_alpha_pptx(sh, alpha)
        if stroke_hex:
            sh.line.color.rgb = RGBColor(*_hex_rgb(stroke_hex))
            sh.line.width = Pt(stroke_pt)
        else:
            sh.line.fill.background()
        return sh

    def _oval(ocx, ocy, rad, fill_hex, stroke_hex=None, alpha=1.0, stroke_pt=0.6):
        sh = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(ocx - rad), Mm(ocy - rad), Mm(2 * rad), Mm(2 * rad))
        _strip_pptx_shadow(sh)
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor(*_hex_rgb(fill_hex))
        if alpha < 0.999:
            _set_fill_alpha_pptx(sh, alpha)
        if stroke_hex:
            sh.line.color.rgb = RGBColor(*_hex_rgb(stroke_hex))
            sh.line.width = Pt(stroke_pt)
        else:
            sh.line.fill.background()
        return sh

    if generator == "beaker_liquid":
        c_liq = colors.get(params.get("liquid_color_key", "precursor_liquid"), "#4C9BE8")
        bw, bh = s * 0.52, s * 0.64
        bx, by = cx - bw * 0.5, cy - bh * 0.5
        lh = bh * float(params.get("liquid_fill", 0.62))
        _rect(bx, by, bw, bh, "#E8F4FD", "#334155", alpha=0.25, rounded=True, stroke_pt=0.8)
        _rect(bx + 0.8, by + bh - lh, bw - 1.6, lh - 0.8, c_liq, None, alpha=0.72, rounded=False)
        _rect(cx - bw * 0.24, by + bh - 2.6, bw * 0.48, 1.6, "#F8FAFC", "#64748B", rounded=True, stroke_pt=0.4)
        for k in range(3):
            gy = by + bh * (0.28 + 0.2 * k)
            _rect(bx + bw - 3.2, gy, 2.4, 0.35, "#475569", None)
    elif generator == "core_shell_cutaway":
        c_core = colors.get(params.get("core_color_key", "core_material"), "#C95B3C")
        c_shell = colors.get(params.get("shell_color_key", "carbon_shell"), "#3D5A80")
        rc = float(params.get("core_radius", 0.52))
        ts = float(params.get("shell_thickness", 0.24))
        to = float(params.get("outer_coating", 0.12))
        tot = rc + ts + to
        rmax = s * 0.36
        _oval(cx, cy, rmax, "#9EC5E8", "#3B82F6", alpha=0.45, stroke_pt=0.6)
        _oval(cx, cy, rmax * (rc + ts) / tot, c_shell, "#1E293B", stroke_pt=0.7)
        _oval(cx, cy, rmax * rc / tot, c_core, "#7F1D1D", stroke_pt=0.6)
    elif generator == "porous_sphere":
        c_mat = colors.get(params.get("matrix_color_key", "porous_matrix"), "#2A6F7F")
        rmax = s * 0.36
        _oval(cx, cy, rmax, c_mat, "#134E4A", stroke_pt=0.7)
        for ox, oy, pr in [
            (-0.45, -0.35, 0.15), (0.35, -0.40, 0.14), (0.04, 0.02, 0.17),
            (-0.46, 0.24, 0.14), (0.42, 0.28, 0.15), (-0.06, -0.56, 0.11),
            (0.03, 0.54, 0.12), (-0.20, 0.26, 0.10), (0.30, -0.05, 0.11),
        ]:
            _oval(cx + ox * rmax, cy + oy * rmax, pr * rmax, "#F8FAFC", "#0F3D3E", stroke_pt=0.4)
    elif generator == "solid_liquid_interface":
        c_sub = colors.get(params.get("substrate_color_key", "substrate"), "#5C677D")
        c_core = colors.get(params.get("particle_color_key", "core_material"), "#C95B3C")
        c_shell = colors.get(params.get("shell_color_key", "carbon_shell"), "#3D5A80")
        c_ion = colors.get(params.get("ion_color_key", "li_ion"), "#E6A817")
        c_elec = colors.get(params.get("electrolyte_color_key", "electrolyte"), "#A8D5E5")
        sub_h, elec_h = h * 0.18, h * 0.50
        y_sub = y + h * 0.72
        _rect(x + 2.0, y_sub - elec_h, w - 4.0, elec_h, c_elec, "#64748B", alpha=0.42, stroke_pt=0.4)
        _rect(x + 1.5, y_sub, w - 3.0, sub_h, c_sub, "#1E293B", rounded=True, stroke_pt=0.6)
        _rect(cx - s * 0.26, y_sub - 1.6, s * 0.52, 1.6, "#67B99A", "#065F46", rounded=True, stroke_pt=0.4)
        pr = s * 0.20
        py = y_sub - pr * 0.85
        _oval(cx, py, pr, c_shell, "#1E293B", stroke_pt=0.6)
        _oval(cx, py, pr * 0.65, c_core, None)
        for ix, iy in [(-0.28, -0.24), (0.24, -0.28), (-0.04, -0.34), (0.30, -0.08)]:
            _oval(cx + ix * w, y_sub + iy * h, 1.4, c_ion, "#92400E", stroke_pt=0.35)


def _add_pptx_rich_text(
    text_frame,
    text: str,
    font_pt: float,
    font_tracker: List[float],
    color_hex: str = "#0F172A",
    bold: bool = False,
    align=PP_ALIGN.CENTER,
    first_para: bool = True,
) -> None:
    font_tracker.append(float(font_pt))
    p = text_frame.paragraphs[0] if first_para else text_frame.add_paragraph()
    p.alignment = align
    r_c, g_c, b_c = _hex_rgb(color_hex)
    for seg, mode in parse_chem_runs(text):
        run = p.add_run()
        run.text = seg
        run.font.name = "Arial"
        run.font.size = Pt(font_pt)
        run.font.bold = bold
        run.font.color.rgb = RGBColor(r_c, g_c, b_c)
        if mode in ("sub", "super"):
            rPr = run._r.get_or_add_rPr()
            rPr.set("baseline", "-25000" if mode == "sub" else "30000")


_EVIDENCE_BADGE = {
    "data_derived": ("Data", "#0F766E", "#CCFBF1"),
    "schematic": ("Schematic", "#475569", "#F1F5F9"),
    "hypothetical": ("Proposed", "#9A3412", "#FFEDD5"),
}


def effective_group_evidence_tier(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
) -> str:
    """Single source of truth for rendered card evidence tier: weakest across all member nodes & entities."""
    tiers: List[str] = []
    for oid in group.get("member_object_ids", []):
        node = obj_map[oid]
        ent = entity_map[node["entity_id"]]
        tiers.append(node["evidence_type"])
        tiers.append(ent["evidence_type"])
    if not tiers:
        return "hypothetical"
    return min(tiers, key=lambda t: EVIDENCE_RANK[t])


def _sanitize_render_meta(meta: Any) -> Dict[str, Any]:
    """Strip host-specific absolute paths before persisting render_meta into portable figure_ir.json."""
    if not isinstance(meta, dict):
        return {}
    clean: Dict[str, Any] = {}
    if "render" in meta and isinstance(meta["render"], dict):
        r = meta["render"]
        clean["engine"] = r.get("engine")
        clean["res"] = r.get("res")
        clean["samples_or_spp"] = r.get("samples", r.get("spp"))
        cold = r.get("cold", {})
        if isinstance(cold, dict):
            clean["exit_code"] = cold.get("exit_code")
            clean["elapsed_ms"] = cold.get("elapsed_ms")
            clean["peak_rss_mb"] = cold.get("peak_rss_mb")
        if "probe_uvs" in r:
            clean["probe_uvs"] = r["probe_uvs"]
    if "mesh" in meta and isinstance(meta["mesh"], dict):
        m = meta["mesh"]
        clean["mesh_vertices"] = m.get("vertices")
        clean["mesh_faces"] = m.get("faces")
    return clean


def compile_figure_project(
    ir: Dict[str, Any],
    project_dir: Path,
    render_group_fn: Optional[Callable[[Dict[str, Any], Dict[str, Dict[str, Any]], Dict[str, str], Path], Dict[str, Any]]] = None,
    backend_tag: str = "blender_cpu",
    render_params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compile Figure IR into layered SVG, native PPTX, and persistent figure.project/."""
    t_start = time.perf_counter()

    # Validate raw IR first
    errors = validate_ir(ir, base_dir=project_dir)
    if errors:
        raise ValueError("Figure IR validation failed:\n" + "\n".join(errors))

    # Enforce locks and merge overrides, then validate effective IR so overrides cannot bypass guards
    eff = _enforce_locks_and_apply_overrides(ir)
    eff_errors = validate_ir(eff, base_dir=project_dir)
    if eff_errors:
        raise ValueError("Effective Figure IR (after user_overrides) validation failed:\n" + "\n".join(eff_errors))

    project_dir.mkdir(parents=True, exist_ok=True)
    assets_dir = project_dir / "assets"
    assets_dir.mkdir(exist_ok=True)

    modality = eff["visual_direction"]["modality"]
    colors = eff["visual_direction"]["color_semantics"]
    entity_map = {e["id"]: e for e in eff["scientific_entities"]}
    obj_map = {o["object_id"]: o for o in eff["geometry_nodes"]}
    group_map = {g["group_id"]: g for g in eff["scene_groups"]}
    node_map = {n["node_id"]: n for n in eff["layout"]["nodes"]}

    cache = ir.setdefault("edit_state", {}).setdefault("render_cache", {})
    rendered_groups: List[str] = []
    cached_groups: List[str] = []
    group_pngs: Dict[str, Path] = {}

    # Step 1: Strict content-addressed incremental cache with atomic writes (B2 fix)
    if modality in ("hybrid_3d", "full_3d"):
        if render_group_fn is None:
            raise ValueError("render_group_fn required for 3D modality")
        for grp in eff["scene_groups"]:
            gid = grp["group_id"]
            if len(grp["member_object_ids"]) != 1:
                raise NotImplementedError(
                    f"Phase 0 compositor currently supports 1 composite generator object per scene_group; "
                    f"'{gid}' has {len(grp['member_object_ids'])} members"
                )
            h = compute_group_hash(grp, obj_map, colors, backend_tag, render_params=render_params)
            rel_png = f"assets/{gid}_{h}.png"
            out_png = project_dir / rel_png

            # NEVER reuse prev["png_path"] when prev.hash != h; ONLY trust exact hash-addressed file
            if _verify_png_file(out_png):
                cached_groups.append(gid)
                group_pngs[gid] = out_png
                prev_entry = cache.get(gid) if isinstance(cache.get(gid), dict) else {}
                preserved_meta = prev_entry.get("render_meta", {}) if prev_entry.get("hash") == h else {}
                cache[gid] = {
                    "hash": h,
                    "png_rel_path": rel_png,
                    "backend": backend_tag,
                    "render_meta": preserved_meta,
                }
            else:
                tmp_png = assets_dir / f"{gid}_{h}.tmp.png"
                if tmp_png.exists():
                    tmp_png.unlink()
                render_meta = render_group_fn(grp, obj_map, colors, tmp_png)
                # Verify renderer succeeded and produced a valid PNG before atomic commit
                r_cold = render_meta.get("render", {}).get("cold", {}) if isinstance(render_meta, dict) else {}
                if r_cold and r_cold.get("exit_code", 0) != 0:
                    if tmp_png.exists():
                        tmp_png.unlink()
                    raise RuntimeError(
                        f"RENDER_FAIL group '{gid}' backend '{backend_tag}' exit={r_cold.get('exit_code')}: "
                        f"{r_cold.get('stderr_tail', '')[:200]}"
                    )
                if not _verify_png_file(tmp_png):
                    raise RuntimeError(f"RENDER_CORRUPT group '{gid}' failed PNG verification at {tmp_png}")
                os.replace(str(tmp_png), str(out_png))
                cache[gid] = {
                    "hash": h,
                    "png_rel_path": rel_png,
                    "backend": backend_tag,
                    "render_meta": _sanitize_render_meta(render_meta),
                }
                rendered_groups.append(gid)
                group_pngs[gid] = out_png

    # Step 2: Project 3D anchors -> normalized UV -> canvas mm (fail-fast on degenerate projection)
    anchor_canvas_mm: Dict[str, Tuple[float, float]] = {}
    group_to_node = {
        n["ref_id"]: n for n in eff["layout"]["nodes"] if n.get("kind") == "scene_group" and n.get("ref_id")
    }
    for anc in eff.get("anchors", []):
        gid = anc["group_id"]
        grp = group_map[gid]
        cam = grp["camera"]
        res = cam["resolution"]
        u, v, _ = project_point_3d_to_uv(
            anc["local_3d"],
            eye=cam["eye"],
            target=cam["target"],
            up=cam.get("up", [0.0, 0.0, 1.0]),
            fov_deg=float(cam["fov_deg"]),
            aspect=res[0] / float(res[1]),
        )
        anc["projected_uv"] = [u, v]
        node = group_to_node.get(gid)
        if node:
            img_side = min(node["w_mm"] - 2.0, node["h_mm"] - 12.0)
            img_x = node["x_mm"] + (node["w_mm"] - img_side) * 0.5
            img_y = node["y_mm"] + 1.0
            anchor_canvas_mm[anc["anchor_id"]] = (img_x + u * img_side, img_y + v * img_side)

    ir["anchors"] = eff["anchors"]

    # Step 3: Build Layered SVG + register ALL bounding boxes & font sizes
    W = float(eff["meta"]["canvas_mm"]["width"])
    H = float(eff["meta"]["canvas_mm"]["height"])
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
    marker = ET.SubElement(
        defs,
        "marker",
        {
            "id": "sci_arrow",
            "viewBox": "0 0 10 10",
            "refX": "8.5",
            "refY": "5",
            "markerWidth": "5",
            "markerHeight": "5",
            "orient": "auto-start-reverse",
        },
    )
    ET.SubElement(marker, "path", {"d": "M 0 1.5 L 10 5 L 0 8.5 z", "fill": "#334155"})

    g_bg = ET.SubElement(svg, "g", {"id": "layer_background"})
    g_panels = ET.SubElement(svg, "g", {"id": "layer_panels"})
    g_assets = ET.SubElement(svg, "g", {"id": "layer_3d_or_2d_assets"})
    g_conns = ET.SubElement(svg, "g", {"id": "layer_connectors"})
    g_ann = ET.SubElement(svg, "g", {"id": "layer_annotations"})
    g_labels = ET.SubElement(svg, "g", {"id": "layer_labels"})
    g_legend = ET.SubElement(svg, "g", {"id": "layer_legend"})

    ET.SubElement(g_bg, "rect", {"x": "0", "y": "0", "width": str(W), "height": str(H), "fill": "#FFFFFF"})

    text_bboxes: List[Tuple[str, Tuple[float, float, float, float]]] = []
    card_bboxes: List[Tuple[str, Tuple[float, float, float, float]]] = []
    font_sizes_seen: List[float] = []

    # Title
    title_pt = 9.5
    font_sizes_seen.append(title_pt)
    _append_svg_rich_text(g_labels, W * 0.5, 8.2, eff["meta"]["title"], font_pt=title_pt, weight="bold")
    text_bboxes.append(("title", _estimate_text_bbox_mm(W * 0.5, 8.2, eff["meta"]["title"], title_pt)))

    step_num = 0
    for node in eff["layout"]["nodes"]:
        nid = node["node_id"]
        x, y, w, h = node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]
        if node["kind"] == "scene_group":
            step_num += 1
            gid = node["ref_id"]
            grp = group_map[gid]
            primary_obj = obj_map[grp["member_object_ids"][0]]
            ent_tier = effective_group_evidence_tier(grp, obj_map, entity_map)
            card_bboxes.append((nid, (x, y, x + w, y + h)))

            ET.SubElement(
                g_panels,
                "rect",
                {
                    "id": f"panel_{nid}",
                    "x": f"{x:.2f}",
                    "y": f"{y:.2f}",
                    "width": f"{w:.2f}",
                    "height": f"{h:.2f}",
                    "rx": "2.4",
                    "fill": "#FFFFFF",
                    "stroke": "#CBD5E1",
                    "stroke-width": "0.35",
                },
            )
            img_side = min(w - 2.0, h - 12.0)
            img_x = x + (w - img_side) * 0.5
            img_y = y + 1.0

            if modality in ("hybrid_3d", "full_3d"):
                png_path = group_pngs[gid]
                b64 = base64.b64encode(png_path.read_bytes()).decode("ascii")
                ET.SubElement(
                    g_assets,
                    "image",
                    {
                        "id": f"asset_{gid}",
                        "x": f"{img_x:.2f}",
                        "y": f"{img_y:.2f}",
                        "width": f"{img_side:.2f}",
                        "height": f"{img_side:.2f}",
                        "href": f"data:image/png;base64,{b64}",
                        "preserveAspectRatio": "xMidYMid meet",
                    },
                )
            else:
                vec_g = render_group_vector2d(
                    gid, primary_obj["generator"], primary_obj["params"], colors, img_x, img_y, img_side, img_side
                )
                g_assets.append(vec_g)

            # Step badge pill (top-left)
            ET.SubElement(
                g_panels,
                "circle",
                {"cx": f"{x + 3.4:.2f}", "cy": f"{y + 3.4:.2f}", "r": "2.1", "fill": "#1E293B"},
            )
            font_sizes_seen.append(7.0)
            _append_svg_rich_text(g_labels, x + 3.4, y + 4.2, str(step_num), font_pt=7.0, fill="#FFFFFF", weight="bold")
            text_bboxes.append((f"badge_{nid}", (x + 1.1, y + 1.1, x + 5.7, y + 5.7)))

            # B3 fix: Visible evidence tier pill (top-right inside card) derived strictly from entity.evidence_type
            ev_txt, ev_fg, ev_bg = _EVIDENCE_BADGE[ent_tier]
            ev_w = 13.5 if ent_tier != "data_derived" else 9.0
            ev_x = x + w - ev_w - 1.2
            ev_y = y + 1.3
            ET.SubElement(
                g_panels,
                "rect",
                {
                    "id": f"ev_badge_{nid}",
                    "x": f"{ev_x:.2f}",
                    "y": f"{ev_y:.2f}",
                    "width": f"{ev_w:.2f}",
                    "height": "4.0",
                    "rx": "1.2",
                    "fill": ev_bg,
                    "stroke": ev_fg,
                    "stroke-width": "0.22",
                },
            )
            font_sizes_seen.append(7.0)
            _append_svg_rich_text(g_labels, ev_x + ev_w * 0.5, ev_y + 2.85, ev_txt, font_pt=7.0, fill=ev_fg, weight="bold")
            text_bboxes.append((f"ev_badge_{nid}", (ev_x, ev_y, ev_x + ev_w, ev_y + 4.0)))

            lbl_pt, sub_pt = 7.5, 7.0
            font_sizes_seen.extend([lbl_pt, sub_pt])
            ly = y + h - 6.8
            sy = y + h - 2.4
            _append_svg_rich_text(g_labels, x + w * 0.5, ly, node.get("label", ""), font_pt=lbl_pt, weight="bold")
            text_bboxes.append((f"{nid}_label", _estimate_text_bbox_mm(x + w * 0.5, ly, node.get("label", ""), lbl_pt)))
            if node.get("sublabel"):
                _append_svg_rich_text(g_labels, x + w * 0.5, sy, node["sublabel"], font_pt=sub_pt, fill="#475569")
                text_bboxes.append((f"{nid}_sub", _estimate_text_bbox_mm(x + w * 0.5, sy, node["sublabel"], sub_pt)))

        elif node["kind"] == "legend":
            ET.SubElement(
                g_legend,
                "rect",
                {
                    "id": f"box_{nid}",
                    "x": f"{x:.2f}",
                    "y": f"{y:.2f}",
                    "width": f"{w:.2f}",
                    "height": f"{h:.2f}",
                    "rx": "1.8",
                    "fill": "#F8FAFC",
                    "stroke": "#E2E8F0",
                    "stroke-width": "0.3",
                },
            )
            items = list(colors.items())
            step_x = (w - 6.0) / max(1, len(items))
            leg_pt = 7.0
            font_sizes_seen.append(leg_pt)
            for idx, (k, hex_c) in enumerate(items):
                ix = x + 3.5 + idx * step_x
                iy = y + h * 0.5
                ET.SubElement(
                    g_legend,
                    "rect",
                    {
                        "id": f"swatch_{k}",
                        "x": f"{ix:.2f}",
                        "y": f"{iy - 1.7:.2f}",
                        "width": "3.4",
                        "height": "3.4",
                        "rx": "0.6",
                        "fill": hex_c,
                        "stroke": "#334155",
                        "stroke-width": "0.2",
                    },
                )
                pretty = k.replace("_", " ")
                _append_svg_rich_text(g_legend, ix + 4.2, iy + 0.9, pretty, font_pt=leg_pt, anchor="start")
                text_bboxes.append((f"legend_{k}", _estimate_text_bbox_mm(ix + 4.2, iy + 0.9, pretty, leg_pt, anchor="start")))

    # Connectors (bound to node ports) + register connector text bboxes into collision checker!
    conn_label_bboxes: List[Tuple[str, Tuple[float, float, float, float]]] = []
    for conn in eff["layout"]["connectors"]:
        fn = node_map[conn["from_node_id"]]
        tn = node_map[conn["to_node_id"]]
        x1, y1 = _port_coords(fn, conn.get("from_port", "right"))
        x2, y2 = _port_coords(tn, conn.get("to_port", "left"))
        attr = {
            "id": conn["connector_id"],
            "x1": f"{x1 + 0.8:.2f}",
            "y1": f"{y1:.2f}",
            "x2": f"{x2 - 1.2:.2f}",
            "y2": f"{y2:.2f}",
            "stroke": "#334155",
            "stroke-width": "0.55",
            "marker-end": "url(#sci_arrow)",
        }
        if conn.get("style") == "dashed_arrow":
            attr["stroke-dasharray"] = "1.6,1.0"
        ET.SubElement(g_conns, "line", attr)
        mx, my = (x1 + x2) * 0.5, (y1 + y2) * 0.5
        c_pt = 7.0
        font_sizes_seen.append(c_pt)
        if conn.get("label"):
            _append_svg_rich_text(g_conns, mx, my - 2.6, conn["label"], font_pt=c_pt, weight="bold")
            bb = _estimate_text_bbox_mm(mx, my - 2.6, conn["label"], c_pt)
            text_bboxes.append((f"{conn['connector_id']}_lbl", bb))
            conn_label_bboxes.append((f"{conn['connector_id']}_lbl", bb))
        if conn.get("sublabel"):
            _append_svg_rich_text(g_conns, mx, my + 4.0, conn["sublabel"], font_pt=c_pt, fill="#475569")
            bb = _estimate_text_bbox_mm(mx, my + 4.0, conn["sublabel"], c_pt)
            text_bboxes.append((f"{conn['connector_id']}_sub", bb))
            conn_label_bboxes.append((f"{conn['connector_id']}_sub", bb))

    # 3D -> 2D Projected Annotations
    for ann in eff["layout"]["annotations"]:
        aid = ann["anchor_id"]
        if aid not in anchor_canvas_mm:
            continue
        ax, ay = anchor_canvas_mm[aid]
        ox, oy = ann["offset_mm"]
        tx, ty = ax + ox, ay + oy
        col = colors.get(ann.get("semantic_color_key", ""), "#1E293B")
        ET.SubElement(
            g_ann,
            "line",
            {
                "id": f"leader_{ann['annotation_id']}",
                "x1": f"{tx:.2f}",
                "y1": f"{ty:.2f}",
                "x2": f"{ax:.2f}",
                "y2": f"{ay:.2f}",
                "stroke": col,
                "stroke-width": "0.4",
            },
        )
        ET.SubElement(
            g_ann,
            "circle",
            {"cx": f"{ax:.2f}", "cy": f"{ay:.2f}", "r": "0.8", "fill": col, "stroke": "#FFFFFF", "stroke-width": "0.25"},
        )
        a_pt = 7.0
        font_sizes_seen.append(a_pt)
        anchor_align = "start" if ox >= 0 else "end"
        _append_svg_rich_text(
            g_ann, tx + (0.6 if ox >= 0 else -0.6), ty + 0.8, ann["text"], font_pt=a_pt, fill=col, anchor=anchor_align, weight="bold"
        )
        text_bboxes.append((ann["annotation_id"], _estimate_text_bbox_mm(tx, ty + 0.8, ann["text"], a_pt, anchor=anchor_align)))

    # Step 4: Build Native Editable PPTX (tracks EVERY PPTX font size too!)
    prs = Presentation()
    prs.slide_width = Mm(W)
    prs.slide_height = Mm(H)
    slide = prs.slides.add_slide(prs.slide_layouts[6])

    tb = slide.shapes.add_textbox(Mm(4.0), Mm(2.0), Mm(W - 8.0), Mm(8.0))
    _add_pptx_rich_text(tb.text_frame, eff["meta"]["title"], font_pt=10.0, font_tracker=font_sizes_seen, bold=True)

    pptx_node_shapes: Dict[str, Any] = {}
    pptx_step_num = 0
    for node in eff["layout"]["nodes"]:
        nid = node["node_id"]
        x, y, w, h = node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]
        if node["kind"] == "scene_group":
            pptx_step_num += 1
            gid = node["ref_id"]
            grp = group_map[gid]
            primary_obj = obj_map[grp["member_object_ids"][0]]
            ent_tier = effective_group_evidence_tier(grp, obj_map, entity_map)

            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(x), Mm(y), Mm(w), Mm(h))
            card.name = nid
            card.adjustments[0] = 0.06
            _strip_pptx_shadow(card)
            card.fill.solid()
            card.fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            card.line.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)
            card.line.width = Pt(0.65)
            pptx_node_shapes[nid] = card

            img_side = min(w - 2.0, h - 12.0)
            img_x = x + (w - img_side) * 0.5
            img_y = y + 1.0
            if modality in ("hybrid_3d", "full_3d"):
                pic = slide.shapes.add_picture(str(group_pngs[gid]), Mm(img_x), Mm(img_y), width=Mm(img_side), height=Mm(img_side))
                pic.name = f"asset_{gid}"
            else:
                _draw_pptx_vector2d(
                    slide, gid, primary_obj["generator"], primary_obj["params"], colors, img_x, img_y, img_side, img_side
                )

            # Step number pill (7.0 pt >= min_font_pt)
            pill = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(x + 1.4), Mm(y + 1.4), Mm(4.2), Mm(4.2))
            pill.name = f"badge_{nid}"
            _strip_pptx_shadow(pill)
            pill.fill.solid()
            pill.fill.fore_color.rgb = RGBColor(0x1E, 0x29, 0x3B)
            pill.line.fill.background()
            pill.text_frame.margin_left = pill.text_frame.margin_right = pill.text_frame.margin_top = pill.text_frame.margin_bottom = 0
            _add_pptx_rich_text(pill.text_frame, str(pptx_step_num), font_pt=7.0, font_tracker=font_sizes_seen, color_hex="#FFFFFF", bold=True)

            # Visible evidence badge pill (top-right inside card)
            ev_txt, ev_fg, ev_bg = _EVIDENCE_BADGE[ent_tier]
            ev_w = 13.5 if ent_tier != "data_derived" else 9.0
            ev_sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(x + w - ev_w - 1.2), Mm(y + 1.3), Mm(ev_w), Mm(4.0))
            ev_sh.name = f"ev_badge_{nid}"
            ev_sh.adjustments[0] = 0.28
            _strip_pptx_shadow(ev_sh)
            ev_sh.fill.solid()
            ev_sh.fill.fore_color.rgb = RGBColor(*_hex_rgb(ev_bg))
            ev_sh.line.color.rgb = RGBColor(*_hex_rgb(ev_fg))
            ev_sh.line.width = Pt(0.45)
            ev_sh.text_frame.margin_left = ev_sh.text_frame.margin_right = ev_sh.text_frame.margin_top = ev_sh.text_frame.margin_bottom = 0
            _add_pptx_rich_text(ev_sh.text_frame, ev_txt, font_pt=7.0, font_tracker=font_sizes_seen, color_hex=ev_fg, bold=True)

            ltb = slide.shapes.add_textbox(Mm(x + 0.5), Mm(y + h - 10.5), Mm(w - 1.0), Mm(9.5))
            ltb.name = f"label_{nid}"
            ltb.text_frame.word_wrap = True
            _add_pptx_rich_text(ltb.text_frame, node.get("label", ""), font_pt=7.5, font_tracker=font_sizes_seen, bold=True, first_para=True)
            if node.get("sublabel"):
                _add_pptx_rich_text(ltb.text_frame, node["sublabel"], font_pt=7.0, font_tracker=font_sizes_seen, color_hex="#475569", first_para=False)

        elif node["kind"] == "legend":
            lbox = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(x), Mm(y), Mm(w), Mm(h))
            lbox.name = nid
            lbox.adjustments[0] = 0.14
            _strip_pptx_shadow(lbox)
            lbox.fill.solid()
            lbox.fill.fore_color.rgb = RGBColor(0xF8, 0xFA, 0xFC)
            lbox.line.color.rgb = RGBColor(0xE2, 0xE8, 0xF0)
            lbox.line.width = Pt(0.6)
            items = list(colors.items())
            step_x = (w - 6.0) / max(1, len(items))
            for idx, (k, hex_c) in enumerate(items):
                ix = x + 3.5 + idx * step_x
                iy = y + h * 0.5 - 1.8
                sw = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(ix), Mm(iy), Mm(3.6), Mm(3.6))
                sw.name = f"swatch_{k}"
                sw.adjustments[0] = 0.2
                _strip_pptx_shadow(sw)
                sw.fill.solid()
                sw.fill.fore_color.rgb = RGBColor(*_hex_rgb(hex_c))
                sw.line.color.rgb = RGBColor(0x33, 0x41, 0x55)
                sw.line.width = Pt(0.5)
                st = slide.shapes.add_textbox(Mm(ix + 3.8), Mm(iy - 1.2), Mm(step_x - 4.0), Mm(6.2))
                st.text_frame.margin_left = Mm(0.4)
                st.text_frame.margin_right = Mm(0.2)
                st.text_frame.word_wrap = False
                _add_pptx_rich_text(st.text_frame, k.replace("_", " "), font_pt=7.0, font_tracker=font_sizes_seen, align=PP_ALIGN.LEFT)

    # Shape-bound native PPTX connectors
    for conn in eff["layout"]["connectors"]:
        fn = node_map[conn["from_node_id"]]
        tn = node_map[conn["to_node_id"]]
        x1, y1 = _port_coords(fn, conn.get("from_port", "right"))
        x2, y2 = _port_coords(tn, conn.get("to_port", "left"))
        c_shape = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(x1), Mm(y1), Mm(x2), Mm(y2))
        c_shape.name = conn["connector_id"]
        c_shape.line.color.rgb = RGBColor(0x33, 0x41, 0x55)
        c_shape.line.width = Pt(1.25)
        ln = c_shape.line._get_or_add_ln()
        if conn.get("style") == "dashed_arrow":
            prstDash = lxml_et.SubElement(ln, "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash")
            prstDash.set("val", "dash")
        tailEnd = lxml_et.SubElement(ln, "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd")
        tailEnd.set("type", "triangle")
        tailEnd.set("w", "med")
        tailEnd.set("len", "med")
        if conn["from_node_id"] in pptx_node_shapes and conn["to_node_id"] in pptx_node_shapes:
            c_shape.begin_connect(pptx_node_shapes[conn["from_node_id"]], _port_idx_pptx(conn.get("from_port", "right")))
            c_shape.end_connect(pptx_node_shapes[conn["to_node_id"]], _port_idx_pptx(conn.get("to_port", "left")))

        mx, my = (x1 + x2) * 0.5, (y1 + y2) * 0.5
        gap_w = max(12.0, abs(x2 - x1) - 1.0)
        if conn.get("label"):
            ctb_top = slide.shapes.add_textbox(Mm(mx - gap_w * 0.5), Mm(my - 6.8), Mm(gap_w), Mm(5.2))
            ctb_top.name = f"lbl_{conn['connector_id']}"
            ctb_top.text_frame.margin_left = ctb_top.text_frame.margin_right = Mm(0.2)
            _add_pptx_rich_text(ctb_top.text_frame, conn["label"], font_pt=7.0, font_tracker=font_sizes_seen, bold=True)
        if conn.get("sublabel"):
            ctb_bot = slide.shapes.add_textbox(Mm(mx - gap_w * 0.5), Mm(my + 1.2), Mm(gap_w), Mm(5.2))
            ctb_bot.name = f"sub_{conn['connector_id']}"
            ctb_bot.text_frame.margin_left = ctb_bot.text_frame.margin_right = Mm(0.2)
            _add_pptx_rich_text(ctb_bot.text_frame, conn["sublabel"], font_pt=7.0, font_tracker=font_sizes_seen, color_hex="#475569")

    # 3D -> 2D Projected Annotations in PPTX
    for ann in eff["layout"]["annotations"]:
        aid = ann["anchor_id"]
        if aid not in anchor_canvas_mm:
            continue
        ax, ay = anchor_canvas_mm[aid]
        ox, oy = ann["offset_mm"]
        tx, ty = ax + ox, ay + oy
        col_hex = colors.get(ann.get("semantic_color_key", ""), "#1E293B")
        r_c, g_c, b_c = _hex_rgb(col_hex)
        leader = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(tx), Mm(ty), Mm(ax), Mm(ay))
        leader.name = f"leader_{ann['annotation_id']}"
        leader.line.color.rgb = RGBColor(r_c, g_c, b_c)
        leader.line.width = Pt(0.9)
        dot = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(ax - 0.8), Mm(ay - 0.8), Mm(1.6), Mm(1.6))
        dot.name = f"dot_{ann['annotation_id']}"
        _strip_pptx_shadow(dot)
        dot.fill.solid()
        dot.fill.fore_color.rgb = RGBColor(r_c, g_c, b_c)
        dot.line.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        atb = slide.shapes.add_textbox(Mm(tx - (0 if ox >= 0 else 20)), Mm(ty - 2.6), Mm(20.0), Mm(5.2))
        atb.name = f"ann_{ann['annotation_id']}"
        atb.text_frame.margin_left = atb.text_frame.margin_right = Mm(0.3)
        atb.text_frame.margin_top = atb.text_frame.margin_bottom = Mm(0.2)
        atb.text_frame.word_wrap = False
        _add_pptx_rich_text(
            atb.text_frame,
            ann["text"],
            font_pt=7.0,
            font_tracker=font_sizes_seen,
            color_hex=col_hex,
            bold=True,
            align=PP_ALIGN.LEFT if ox >= 0 else PP_ALIGN.RIGHT,
        )

    # B4 fix: Evaluate ALL hard layout constraints (text-vs-text, connector-vs-card, min_font across SVG+PPTX)
    # and ENFORCE them by raising ValueError on violation!
    overlaps: List[Tuple[str, str]] = []
    for i in range(len(text_bboxes)):
        for j in range(i + 1, len(text_bboxes)):
            if _boxes_overlap(text_bboxes[i][1], text_bboxes[j][1]):
                overlaps.append((text_bboxes[i][0], text_bboxes[j][0]))
    for cname, cbb in conn_label_bboxes:
        for card_id, card_bb in card_bboxes:
            if _boxes_overlap(cbb, card_bb, pad=0.0):
                overlaps.append((cname, f"card_border:{card_id}"))

    min_font_req = float(eff["constraints"]["hard"].get("min_font_pt", 7.0))
    min_font_seen = min(font_sizes_seen) if font_sizes_seen else 0.0
    if min_font_seen < min_font_req:
        raise ValueError(f"HARD_CONSTRAINT_FAIL min_font_pt violated: seen {min_font_seen} pt < required {min_font_req} pt")
    if overlaps:
        raise ValueError(f"HARD_CONSTRAINT_FAIL text/card overlaps detected: {overlaps}")

    # Atomic writes for final SVG, PPTX, and Figure IR
    svg_path = project_dir / "figure_editable.svg"
    svg_tmp = project_dir / "figure_editable.tmp.svg"
    ET.ElementTree(svg).write(str(svg_tmp), encoding="utf-8", xml_declaration=True)
    os.replace(str(svg_tmp), str(svg_path))

    pptx_path = project_dir / "figure_editable.pptx"
    pptx_tmp = project_dir / "figure_editable.tmp.pptx"
    prs.save(str(pptx_tmp))
    os.replace(str(pptx_tmp), str(pptx_path))

    ir_path = project_dir / "figure_ir.json"
    ir_tmp = project_dir / "figure_ir.tmp.json"
    ir_tmp.write_text(json.dumps(ir, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(str(ir_tmp), str(ir_path))

    return {
        "svg_path": str(svg_path),
        "pptx_path": str(pptx_path),
        "ir_path": str(ir_path),
        "svg_sha256": hashlib.sha256(svg_path.read_bytes()).hexdigest()[:16],
        "pptx_sha256": hashlib.sha256(pptx_path.read_bytes()).hexdigest()[:16],
        "modality": modality,
        "rendered_groups": rendered_groups,
        "cached_groups": cached_groups,
        "anchor_canvas_mm": {k: [round(v[0], 2), round(v[1], 2)] for k, v in anchor_canvas_mm.items()},
        "hard_constraints": {
            "min_font_pt_seen": min_font_seen,
            "min_font_pass": True,
            "text_overlaps": [],
            "text_overlap_pass": True,
        },
        "compile_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
    }
