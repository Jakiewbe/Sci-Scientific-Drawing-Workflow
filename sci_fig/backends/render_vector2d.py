"""Unified native 2D & 2.5D scientific vector renderer for both SVG and PPTX.

Upgrades in Phase 3:
- True data-derived CIF 2D/2.5D crystal projection via ASE (fail-fast on invalid/empty CIF; NO fake fallback).
- Multi-member scene_group support: coupled solid-liquid interface cross-section OR ordered per-member rendering.
- Shared SSOT particle_array layout helper across SVG, PPTX, and 2D/2.5D anchor projection (no arbitrary 6-cap).
- Native SVG & PPTX rendering for all L1 procedural generators with `element_color_keys` & PPTX alpha parity.
- Dedicated `2.5d` isometric/depth-cued vector modality with grounded contact shadows & bevels.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

import numpy as np
from lxml import etree as lxml_et
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Mm, Pt

from sci_fig.backends.molecule_adapter import (
    ELEMENT_COLORS,
    resolve_molecule_anchor_atom,
    resolve_molecule_graph,
)
from sci_fig.ir.validator import resolve_scientific_data_file
from sci_fig.projection import project_anchor_to_uv


def _hex_rgb(h: str) -> Tuple[int, int, int]:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _darken_hex(h: str, factor: float = 0.72) -> str:
    r, g, b = _hex_rgb(h)
    return f"#{max(0, min(255, int(r * factor))):02X}{max(0, min(255, int(g * factor))):02X}{max(0, min(255, int(b * factor))):02X}"


def _lighten_hex(h: str, blend: float = 0.28) -> str:
    r, g, b = _hex_rgb(h)
    return (
        f"#{int(r + (255 - r) * blend):02X}"
        f"{int(g + (255 - g) * blend):02X}"
        f"{int(b + (255 - b) * blend):02X}"
    )


def _el(tag: str, attrib: Dict[str, Any]) -> ET.Element:
    return ET.Element(tag, {k: str(v) for k, v in attrib.items()})


def strip_pptx_shadow(shape) -> None:
    shape.shadow.inherit = False
    spPr = shape._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}spPr")
    if spPr is not None:
        for old in spPr.findall("{http://schemas.openxmlformats.org/drawingml/2006/main}effectLst"):
            spPr.remove(old)
        lxml_et.SubElement(spPr, "{http://schemas.openxmlformats.org/drawingml/2006/main}effectLst")


def _set_alpha(shape, alpha: float) -> None:
    spPr = shape._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}spPr")
    if spPr is None:
        return
    sf = spPr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}solidFill")
    if sf is None or len(sf) == 0:
        return
    clr = sf[0]
    for old in clr.findall("{http://schemas.openxmlformats.org/drawingml/2006/main}alpha"):
        clr.remove(old)
    lxml_et.SubElement(clr, "{http://schemas.openxmlformats.org/drawingml/2006/main}alpha").set(
        "val", str(int(round(alpha * 100000)))
    )


def _is_coupled_interface_group(group: Dict[str, Any], obj_map: Dict[str, Dict[str, Any]]) -> bool:
    gens = {obj_map[oid]["generator"] for oid in group["member_object_ids"]}
    return "substrate_slab" in gens or "electrolyte_slab" in gens


def _coupled_active_zone(x: float, y: float, w: float, h: float) -> Tuple[float, float, float]:
    """Shared active-member drawing rectangle for coupled interface groups."""
    s = min(w, h)
    cx = x + w * 0.5
    y_sub = y + h * 0.72
    zone_s = s * 0.62
    return cx - zone_s * 0.5, y_sub - zone_s * 0.92, zone_s


def _particle_array_2d_layout(
    params: Dict[str, Any],
    x: float,
    y: float,
    w: float,
    h: float,
    is_25d: bool,
) -> Dict[str, Any]:
    """Single Source of Truth for particle_array 2D/2.5D coordinates across SVG, PPTX, and anchor projection."""
    s = min(w, h)
    grid = params.get("grid", [3, 3])
    nx = max(1, int(grid[0]))
    ny = max(1, int(grid[1]))
    spacing_3d = float(params.get("spacing", 0.46))
    shape = str(params.get("shape", "sphere"))
    base_slab = bool(params.get("base_slab", True))
    pr = max(s * 0.015, min(s * 0.085, (s * 0.62) / (max(nx, ny) * 2.3)))
    rod_h = pr * 2.4 if shape in ("cylinder", "nanorod") else 0.0

    items: List[Dict[str, float]] = []
    for iy in range(ny):
        for ix in range(nx):
            fx = (ix + 0.5) / nx
            fy = (iy + 0.5) / ny
            if is_25d:
                px = x + s * 0.14 + fx * (w - s * 0.30) + (1.0 - fy) * s * 0.07
                py = y + h * 0.50 + fy * (h * 0.22)
            else:
                px = x + s * 0.14 + fx * (w - s * 0.28)
                py = y + h * 0.24 + fy * (h * 0.42)
            # Match 3D local coordinates from geometry_python.py for accurate anchor lookup
            l3_x = (ix - (nx - 1) * 0.5) * spacing_3d
            l3_y = (iy - (ny - 1) * 0.5) * spacing_3d
            tip_y = (py - rod_h) if shape in ("cylinder", "nanorod") else py
            items.append({"ix": ix, "iy": iy, "px": px, "py": py, "tip_y": tip_y, "l3_x": l3_x, "l3_y": l3_y})
    return {
        "nx": nx,
        "ny": ny,
        "shape": shape,
        "base_slab": base_slab,
        "pr": pr,
        "rod_h": rod_h,
        "items": items,
    }


def _extract_cif_2d_projection(
    node: Dict[str, Any],
    camera: Dict[str, Any],
    colors: Dict[str, str],
    evidence_map: Optional[Dict[str, Dict[str, Any]]],
    entity_map: Optional[Dict[str, Dict[str, Any]]],
    base_dir: Optional[Path],
) -> Dict[str, Any]:
    """Project real ASE CIF atoms, bonds, and unit cell via the group camera into normalized [0,1]^2.

    Fail-fast: raises ValueError if the CIF data file cannot be loaded or produces zero atoms.
    """
    oid = node.get("object_id", "<unknown>")
    if not evidence_map or not entity_map:
        raise ValueError(f"CRYSTAL_CIF_PROJECTION_FAILED node '{oid}' missing evidence_map/entity_map for true CIF 2D projection")
    ent = entity_map.get(node.get("entity_id", ""), {})
    ev = evidence_map.get(ent.get("evidence_ref", ""), {})
    cif_ref = ev.get("data_file")
    if not cif_ref:
        raise ValueError(f"CRYSTAL_CIF_PROJECTION_FAILED node '{oid}' missing validated evidence.data_file")
    cif_path = resolve_scientific_data_file(cif_ref, base_dir=base_dir)
    if cif_path is None:
        raise ValueError(f"CRYSTAL_CIF_PROJECTION_FAILED node '{oid}' CIF data_file not found or disallowed: {cif_ref}")

    from ase.data import atomic_numbers, covalent_radii
    from ase.io import read as ase_read

    p = node.get("params", {})
    rep_raw = p.get("supercell", [2, 2, 2])
    if (
        not isinstance(rep_raw, list)
        or len(rep_raw) != 3
        or any(isinstance(v, bool) or not isinstance(v, int) or v < 1 for v in rep_raw)
    ):
        raise ValueError(f"CRYSTAL_CIF_PROJECTION_FAILED node '{oid}' invalid supercell={rep_raw!r}")
    atoms = ase_read(str(cif_path))
    sc = atoms.repeat(tuple(rep_raw))
    positions = sc.get_positions()
    symbols = sc.get_chemical_symbols()
    if len(positions) == 0:
        raise ValueError(f"CRYSTAL_CIF_PROJECTION_FAILED node '{oid}' CIF '{cif_ref}' produced zero atoms")

    cell = sc.get_cell().array
    cell_norms = np.linalg.norm(cell, axis=1)
    has_valid_cell = float(np.max(cell_norms)) > 1e-6
    center = 0.5 * np.sum(cell, axis=0) if has_valid_cell else 0.5 * (np.min(positions, axis=0) + np.max(positions, axis=0))
    max_cell = float(np.max(cell_norms)) if has_valid_cell else float(np.max(np.ptp(positions, axis=0)) or 1.0)
    scale = 1.6 / max_cell
    pos_s = (positions - center) * scale

    unique_syms = sorted(set(symbols), key=lambda s: atomic_numbers.get(s, 999))
    fallback_cycle = ["#3B82F6", "#10B981", "#F59E0B", "#EC4899", "#8B5CF6", "#14B8A6"]
    explicit_el_colors = p.get("element_color_keys", {}) if isinstance(p.get("element_color_keys"), dict) else {}

    def _color_for_sym(sym: str, idx: int) -> str:
        if sym in explicit_el_colors:
            v = explicit_el_colors[sym]
            return colors.get(v, v) if isinstance(v, str) else "#64748B"
        if len(unique_syms) == 2:
            if idx == 0:
                return colors.get(p.get("cation_color_key", "li_ion"), ELEMENT_COLORS.get(sym, "#7B61FF"))
            return colors.get(p.get("anion_color_key", "sei_layer"), ELEMENT_COLORS.get(sym, "#3BB273"))
        return ELEMENT_COLORS.get(sym, fallback_cycle[idx % len(fallback_cycle)])

    sym_color = {s: _color_for_sym(s, i) for i, s in enumerate(unique_syms)}
    cov_r = {s: float(covalent_radii[atomic_numbers.get(s, 6)]) or 1.0 for s in unique_syms}

    tr = node.get("transform")
    proj_atoms: List[Dict[str, Any]] = []
    for idx, (sym, pos) in enumerate(zip(symbols, pos_s)):
        u, v, depth, _ = project_anchor_to_uv(pos.tolist(), tr, camera)
        r_vis = float(np.clip(0.055 + 0.045 * cov_r[sym], 0.072, 0.128))
        if len(unique_syms) == 2 and sym == "Li":
            r_vis = 0.085
        elif len(unique_syms) == 2 and sym == "F":
            r_vis = 0.118
        proj_atoms.append({"idx": idx, "symbol": sym, "u": u, "v": v, "depth": depth, "r_vis": r_vis, "color": sym_color[sym]})

    proj_bonds: List[Tuple[float, float, float, float, float]] = []
    allow_same = len(unique_syms) == 1
    for i in range(len(pos_s)):
        si = symbols[i]
        ri = cov_r[si]
        for j in range(i + 1, len(pos_s)):
            sj = symbols[j]
            if not allow_same and si == sj:
                continue
            cutoff_s = 1.25 * (ri + cov_r[sj]) * scale
            dist = float(np.linalg.norm(pos_s[j] - pos_s[i]))
            if 1e-4 < dist < cutoff_s:
                ai, aj = proj_atoms[i], proj_atoms[j]
                proj_bonds.append((0.5 * (ai["depth"] + aj["depth"]), ai["u"], ai["v"], aj["u"], aj["v"]))

    cell_edges: List[Tuple[float, float, float, float]] = []
    if has_valid_cell:
        corners_f = np.array([[i, j, k] for i in (0, 1) for j in (0, 1) for k in (0, 1)], dtype=np.float64)
        corners = (corners_f @ cell - center) * scale
        c_uv = [project_anchor_to_uv(c.tolist(), tr, camera)[:2] for c in corners]
        for a, b in [(0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3), (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7)]:
            cell_edges.append((c_uv[a][0], c_uv[a][1], c_uv[b][0], c_uv[b][1]))

    all_u = [a["u"] for a in proj_atoms] + [e[0] for e in cell_edges] + [e[2] for e in cell_edges]
    all_v = [a["v"] for a in proj_atoms] + [e[1] for e in cell_edges] + [e[3] for e in cell_edges]
    u0, u1 = min(all_u), max(all_u)
    v0, v1 = min(all_v), max(all_v)
    span = max(u1 - u0, v1 - v0, 1e-4)
    uc, vc = 0.5 * (u0 + u1), 0.5 * (v0 + v1)

    def _fit(uu: float, vv: float) -> Tuple[float, float]:
        return (0.5 + (uu - uc) * (0.68 / span), 0.52 + (vv - vc) * (0.68 / span))

    for a in proj_atoms:
        a["u"], a["v"] = _fit(a["u"], a["v"])
    fitted_bonds = []
    for d_avg, u_a, v_a, u_b, v_b in proj_bonds:
        fa = _fit(u_a, v_a)
        fb = _fit(u_b, v_b)
        fitted_bonds.append((d_avg, fa[0], fa[1], fb[0], fb[1]))
    fitted_edges = []
    for u_a, v_a, u_b, v_b in cell_edges:
        fa = _fit(u_a, v_a)
        fb = _fit(u_b, v_b)
        fitted_edges.append((fa[0], fa[1], fb[0], fb[1]))

    proj_atoms.sort(key=lambda a: a["depth"], reverse=True)
    fitted_bonds.sort(key=lambda b: b[0], reverse=True)
    return {"atoms": proj_atoms, "bonds": fitted_bonds, "cell_edges": fitted_edges, "fit_params": (uc, vc, span)}


def project_anchor_vector2d(
    anchor: Dict[str, Any],
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    *,
    modality: str = "vector_2d",
    evidence_map: Optional[Dict[str, Dict[str, Any]]] = None,
    entity_map: Optional[Dict[str, Dict[str, Any]]] = None,
    base_dir: Optional[Path] = None,
    annotation_offset_mm: Optional[Tuple[float, float]] = None,
) -> Tuple[float, float]:
    """Return normalized (u, v) in [0, 1]^2 matching exact drawn feature locations in vector_2d / 2.5d modalities."""
    obj = obj_map[anchor["object_id"]]
    gen = obj["generator"]
    p = obj.get("params", {})
    aid = anchor["anchor_id"].lower()
    is_25d = modality == "2.5d"

    if _is_coupled_interface_group(group, obj_map):
        if gen == "ion_cluster":
            return (0.46, 0.38)
        if gen == "sei_ring":
            return (0.5, 0.70)
        if gen == "core_shell_cutaway":
            return (0.5, 0.55)
        if gen in ("substrate_slab", "electrolyte_slab"):
            return (0.5, 0.50)
        local_group = {**group, "member_object_ids": [anchor["object_id"]]}
        u_local, v_local = project_anchor_vector2d(
            anchor,
            local_group,
            obj_map,
            modality=modality,
            evidence_map=evidence_map,
            entity_map=entity_map,
            base_dir=base_dir,
            annotation_offset_mm=annotation_offset_mm,
        )
        zone_x, zone_y, zone_scale = _coupled_active_zone(0.0, 0.0, 1.0, 1.0)
        return (
            round(zone_x + zone_scale * u_local, 5),
            round(zone_y + zone_scale * v_local, 5),
        )

    if gen == "core_shell_cutaway":
        rc = float(p.get("core_radius", 0.52))
        ts = float(p.get("shell_thickness", 0.24))
        to = float(p.get("outer_coating", 0.12))
        tot = max(1e-6, rc + ts + to)
        rmax = 0.36
        if "shell" in aid or "rim" in aid:
            r_shell_band = rmax * (rc + ts * 0.90) / tot
            return (round(0.5 + r_shell_band * 0.99, 5), round(0.52 + r_shell_band * 0.14, 5))
        return (0.5, 0.52)

    if gen == "nanosheet_wrinkled":
        raw_layers = p.get("layers", 2)
        if isinstance(raw_layers, bool) or not isinstance(raw_layers, int) or not (1 <= raw_layers <= 6):
            raise ValueError(f"GENERATOR_PARAM_INVALID nanosheet_wrinkled layers={raw_layers!r} must be int in [1, 6]")
        layers = raw_layers
        if "top" in aid or "active" in aid or "site" in aid:
            return (0.56, round(0.50 - 0.08 * (layers - 1), 5))
        return (0.50, 0.54)

    if gen == "hierarchical_porous":
        if "macro" in aid or "pore" in aid:
            return (0.64, 0.42)
        if "meso" in aid:
            return (0.37, 0.60)
        return (0.50, 0.52)

    if gen == "particle_array":
        if "base" in aid or "sub" in aid:
            return (0.50, 0.74)
        layout = _particle_array_2d_layout(p, 0.0, 0.0, 1.0, 1.0, is_25d)
        lx, ly, _ = anchor.get("local_3d", [0.0, 0.0, 0.0])
        best = min(
            layout["items"],
            key=lambda it: (it["l3_x"] - float(lx)) ** 2 + (it["l3_y"] - float(ly)) ** 2,
        )
        return (round(best["px"], 5), round(best["tip_y"], 5))

    if gen == "molecule_2d":
        best = resolve_molecule_anchor_atom(p, anchor)
        u0 = 0.5 + best["xy"][0] * 0.30
        v0 = 0.52 - best["xy"][1] * 0.30
        # Offset anchor dot onto outer perimeter of the atom circle so it NEVER occludes the element letter!
        dx_o, dy_o = annotation_offset_mm if annotation_offset_mm is not None else (0.35, 0.94)
        norm_o = math.hypot(dx_o, dy_o)
        if norm_o > 1e-6:
            r_edge = 0.095 if best["symbol"] != "H" else 0.072
            u0 = float(np.clip(u0 + (dx_o / norm_o) * r_edge, 0.05, 0.95))
            v0 = float(np.clip(v0 + (dy_o / norm_o) * r_edge, 0.05, 0.95))
        return (round(u0, 5), round(v0, 5))

    if gen == "crystal_cif":
        proj = _extract_cif_2d_projection(obj, group["camera"], {}, evidence_map, entity_map, base_dir)
        uc, vc, span = proj["fit_params"]
        u_raw, v_raw, _, _ = project_anchor_to_uv(anchor["local_3d"], obj.get("transform"), group["camera"])
        u_fit = float(np.clip(0.5 + (u_raw - uc) * (0.68 / span), 0.08, 0.92))
        v_fit = float(np.clip(0.52 + (v_raw - vc) * (0.68 / span), 0.08, 0.92))
        return (round(u_fit, 5), round(v_fit, 5))

    if gen == "membrane_bilayer":
        raw_n = p.get("n_lipids", 7)
        n_lipids = raw_n if isinstance(raw_n, int) and not isinstance(raw_n, bool) and 2 <= raw_n <= 40 else 7

        def _positive_finite(name: str, default: float) -> float:
            raw = p.get(name, default)
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                return default
            val = float(raw)
            return val if math.isfinite(val) and val > 0 else default

        width = _positive_finite("width", 2.4)
        head_r = _positive_finite("head_radius", 0.11)
        thickness = _positive_finite("thickness", 0.64)
        local = anchor.get("local_3d", [0.0, 0.0, 0.0])
        try:
            lx = float(local[0])
            lz = float(local[2])
        except (TypeError, ValueError, IndexError, KeyError):
            lx = 0.0
            lz = 0.0
        if not math.isfinite(lx):
            lx = 0.0
        if not math.isfinite(lz):
            lz = 0.0
        if n_lipids > 1:
            try:
                ratio = lx / width + 0.5
            except OverflowError:
                ratio = float("inf") if lx > 0 else (-float("inf") if lx < 0 else 0.5)
            if not math.isfinite(ratio):
                ratio = 1.0 if lx > 0 else (0.0 if lx < 0 else 0.5)
            ratio = max(0.0, min(1.0, ratio))
            idx = int(round(ratio * (n_lipids - 1)))
        else:
            idx = 0
        step2d = 0.82 / n_lipids
        u = 0.09 + (idx + 0.5) * step2d
        z_head = max(head_r * 0.65, thickness * 0.30)
        frac = min(1.0, abs(lz) / z_head) if z_head > 0 else 0.0
        if lz >= 0:
            v = 0.27 + (1.0 - frac) * (0.425 - 0.27)
        else:
            v = 0.58 - (1.0 - frac) * (0.58 - 0.425)
        return (round(u, 5), round(v, 5))

    return (0.5, 0.52)


def _mol_atom_color(sym: str, params: Dict[str, Any], colors: Dict[str, str]) -> str:
    explicit = params.get("element_color_keys", {}) if isinstance(params.get("element_color_keys"), dict) else {}
    if sym in explicit and isinstance(explicit[sym], str):
        return colors.get(explicit[sym], explicit[sym])
    return ELEMENT_COLORS.get(sym, colors.get(params.get("color_key", "molecule_accent"), "#334155"))


def _render_svg_single_member(
    g: ET.Element,
    node: Dict[str, Any],
    camera: Dict[str, Any],
    colors: Dict[str, str],
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    is_25d: bool,
    evidence_map: Optional[Dict[str, Dict[str, Any]]],
    entity_map: Optional[Dict[str, Dict[str, Any]]],
    base_dir: Optional[Path],
) -> None:
    gen = node["generator"]
    p0 = node.get("params", {})
    cx, cy, s = x + w * 0.5, y + h * 0.52, min(w, h)

    if gen == "beaker_liquid":
        c_liq = colors.get(p0.get("liquid_color_key", "precursor_liquid"), "#4C9BE8")
        bw, bh = s * 0.52, s * 0.64
        bx, by = cx - bw / 2, cy - bh / 2
        lh = bh * float(p0.get("liquid_fill", 0.62))
        ly = by + bh - lh
        d_liq = f"M {bx+1:.2f},{ly:.2f} Q {cx:.2f},{ly+2:.2f} {bx+bw-1:.2f},{ly:.2f} L {bx+bw-1:.2f},{by+bh-1:.2f} L {bx+1:.2f},{by+bh-1:.2f} Z"
        g.append(_el("path", {"d": d_liq, "fill": c_liq, "fill-opacity": "0.72"}))
        if is_25d:
            g.append(_el("ellipse", {"cx": f"{cx:.2f}", "cy": f"{ly:.2f}", "rx": f"{bw*0.48:.2f}", "ry": f"{s*0.045:.2f}", "fill": _lighten_hex(c_liq, 0.35), "fill-opacity": "0.85", "stroke": _darken_hex(c_liq, 0.78), "stroke-width": "0.28"}))
        g.append(_el("rect", {"x": f"{bx:.2f}", "y": f"{by:.2f}", "width": f"{bw:.2f}", "height": f"{bh:.2f}", "rx": "1.6", "fill": "#E8F4FD", "fill-opacity": "0.22", "stroke": "#334155", "stroke-width": "0.65"}))
        if is_25d:
            g.append(_el("ellipse", {"cx": f"{cx:.2f}", "cy": f"{by:.2f}", "rx": f"{bw*0.50:.2f}", "ry": f"{s*0.048:.2f}", "fill": "#F0F9FF", "fill-opacity": "0.35", "stroke": "#334155", "stroke-width": "0.45"}))
        g.append(_el("rect", {"x": f"{cx-bw*0.24:.2f}", "y": f"{by+bh-2.8:.2f}", "width": f"{bw*0.48:.2f}", "height": "1.8", "rx": "0.9", "fill": "#F8FAFC", "stroke": "#64748B", "stroke-width": "0.3"}))

    elif gen == "core_shell_cutaway":
        c_core = colors.get(p0.get("core_color_key", "core_material"), "#C95B3C")
        c_shell = colors.get(p0.get("shell_color_key", "carbon_shell"), "#3D5A80")
        rc = float(p0.get("core_radius", 0.52))
        ts = float(p0.get("shell_thickness", 0.24))
        to = float(p0.get("outer_coating", 0.12))
        tot = max(1e-6, rc + ts + to)
        rmax = s * 0.36
        if to > 1e-4:
            g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{cy:.2f}", "r": f"{rmax:.2f}", "fill": "#A7D3F5", "fill-opacity": "0.45", "stroke": "#3B82F6", "stroke-width": "0.45"}))
        g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{cy:.2f}", "r": f"{rmax * (rc + ts) / tot:.2f}", "fill": c_shell, "stroke": "#1E293B", "stroke-width": "0.5"}))
        g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{cy:.2f}", "r": f"{rmax * rc / tot:.2f}", "fill": c_core, "stroke": "#7F1D1D", "stroke-width": "0.45"}))
        if is_25d:
            g.append(_el("ellipse", {"cx": f"{cx - rmax*0.20:.2f}", "cy": f"{cy - rmax*0.24:.2f}", "rx": f"{rmax*0.22:.2f}", "ry": f"{rmax*0.12:.2f}", "fill": "#FFFFFF", "fill-opacity": "0.30"}))
            if bool(p0.get("cut_octant", True)):
                g.append(_el("path", {"data-cutaway": node["object_id"], "d": f"M {cx:.2f},{cy - rmax*(rc+ts)/tot:.2f} L {cx:.2f},{cy:.2f} L {cx + rmax*(rc+ts)/tot:.2f},{cy:.2f}", "fill": "none", "stroke": "#F8FAFC", "stroke-width": "0.45", "stroke-opacity": "0.85"}))

    elif gen in ("porous_sphere", "hierarchical_porous"):
        c_mat = colors.get(p0.get("matrix_color_key", "porous_matrix"), "#2A6F7F")
        rmax = s * 0.36
        g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{cy:.2f}", "r": f"{rmax:.2f}", "fill": c_mat, "stroke": "#134E4A", "stroke-width": "0.55"}))
        if is_25d:
            g.append(_el("circle", {"cx": f"{cx - rmax*0.12:.2f}", "cy": f"{cy - rmax*0.12:.2f}", "r": f"{rmax*0.76:.2f}", "fill": _lighten_hex(c_mat, 0.18), "fill-opacity": "0.42"}))
        macro_pts = [(-0.45, -0.35, 0.15), (0.35, -0.40, 0.14), (0.04, 0.02, 0.17), (-0.46, 0.24, 0.14), (0.42, 0.28, 0.15), (0.03, 0.54, 0.12)]
        for ox, oy, pr in macro_pts:
            g.append(_el("circle", {"cx": f"{cx+ox*rmax:.2f}", "cy": f"{cy+oy*rmax:.2f}", "r": f"{pr*rmax:.2f}", "fill": "#F8FAFC", "stroke": "#0F3D3E", "stroke-width": "0.3"}))
            if is_25d:
                g.append(_el("circle", {"cx": f"{cx+(ox+0.03)*rmax:.2f}", "cy": f"{cy+(oy+0.03)*rmax:.2f}", "r": f"{pr*rmax*0.62:.2f}", "fill": _darken_hex(c_mat, 0.65), "fill-opacity": "0.45"}))
        if gen == "hierarchical_porous":
            meso_pts = [(-0.22, -0.58, 0.065), (0.62, -0.06, 0.06), (-0.64, -0.04, 0.06), (-0.22, 0.52, 0.065), (0.28, 0.56, 0.06), (0.14, -0.26, 0.055), (-0.26, -0.10, 0.055)]
            for ox, oy, pr in meso_pts:
                g.append(_el("circle", {"cx": f"{cx+ox*rmax:.2f}", "cy": f"{cy+oy*rmax:.2f}", "r": f"{pr*rmax:.2f}", "fill": "#E2E8F0", "stroke": "#0F3D3E", "stroke-width": "0.22"}))

    elif gen == "nanosheet_wrinkled":
        col = colors.get(p0.get("color_key", "nanosheet"), "#3B6E8C")
        raw_layers = p0.get("layers", 2)
        if isinstance(raw_layers, bool) or not isinstance(raw_layers, int) or not (1 <= raw_layers <= 6):
            raise ValueError(f"GENERATOR_PARAM_INVALID nanosheet_wrinkled layers={raw_layers!r} must be int in [1, 6]")
        layers = raw_layers
        amp = float(p0.get("wrinkle_amplitude", 0.14))
        alpha_s = float(p0.get("alpha", 0.92))
        w_s = s * 0.74
        x0 = cx - w_s * 0.5
        layer_step = min(s * 0.16, (s * 0.42) / max(1, layers))
        y_base = cy + 0.5 * (layers - 1) * layer_step
        for li in range(layers):
            yl = y_base - li * layer_step
            pts_top: List[Tuple[float, float]] = []
            pts_bot: List[Tuple[float, float]] = []
            band_h = s * (0.095 if is_25d else 0.055)
            n_seg = 18
            for k in range(n_seg + 1):
                t = k / float(n_seg)
                px = x0 + t * w_s + (li * 1.2 if is_25d else 0.0)
                wave = math.sin(t * 2.4 * math.pi + li * 0.9) * (amp * s * 0.45)
                pts_top.append((px, yl + wave - band_h * 0.5))
                pts_bot.append((px, yl + wave + band_h * 0.5))
            poly_pts = pts_top + list(reversed(pts_bot))
            d_str = "M " + " L ".join(f"{px:.2f},{py:.2f}" for px, py in poly_pts) + " Z"
            fill_c = _lighten_hex(col, 0.12 * li) if is_25d else col
            g.append(_el("path", {"d": d_str, "fill": fill_c, "fill-opacity": f"{alpha_s:.2f}", "stroke": _darken_hex(col, 0.65), "stroke-width": "0.42"}))

    elif gen == "particle_array":
        col = colors.get(p0.get("color_key", "catalyst_particle"), "#D97706")
        base_col = colors.get(p0.get("base_color_key", "substrate"), "#475569")
        layout = _particle_array_2d_layout(p0, x, y, w, h, is_25d)
        if layout["base_slab"]:
            if is_25d:
                pts_top = f"{x+s*0.16:.2f},{y+h*0.58:.2f} {x+w-s*0.08:.2f},{y+h*0.58:.2f} {x+w-s*0.16:.2f},{y+h*0.76:.2f} {x+s*0.08:.2f},{y+h*0.76:.2f}"
                g.append(_el("polygon", {"points": pts_top, "fill": _lighten_hex(base_col, 0.18), "stroke": "#1E293B", "stroke-width": "0.42"}))
                pts_side = f"{x+s*0.08:.2f},{y+h*0.76:.2f} {x+w-s*0.16:.2f},{y+h*0.76:.2f} {x+w-s*0.16:.2f},{y+h*0.83:.2f} {x+s*0.08:.2f},{y+h*0.83:.2f}"
                g.append(_el("polygon", {"points": pts_side, "fill": _darken_hex(base_col, 0.72), "stroke": "#1E293B", "stroke-width": "0.42"}))
            else:
                g.append(_el("rect", {"x": f"{x+s*0.10:.2f}", "y": f"{y+h*0.68:.2f}", "width": f"{w-s*0.20:.2f}", "height": f"{h*0.14:.2f}", "rx": "1.2", "fill": base_col, "stroke": "#1E293B", "stroke-width": "0.45"}))
        pr = layout["pr"]
        rh = layout["rod_h"]
        shape = layout["shape"]
        for it in layout["items"]:
            px, py = it["px"], it["py"]
            if shape in ("cylinder", "nanorod"):
                g.append(_el("rect", {"data-particle": "1", "x": f"{px-pr*0.75:.2f}", "y": f"{py-rh:.2f}", "width": f"{pr*1.5:.2f}", "height": f"{rh:.2f}", "rx": "0.5", "fill": col, "stroke": _darken_hex(col, 0.65), "stroke-width": "0.32"}))
                if is_25d:
                    g.append(_el("ellipse", {"cx": f"{px:.2f}", "cy": f"{py-rh:.2f}", "rx": f"{pr*0.75:.2f}", "ry": f"{pr*0.32:.2f}", "fill": _lighten_hex(col, 0.30), "stroke": _darken_hex(col, 0.65), "stroke-width": "0.25"}))
            elif shape == "cube":
                g.append(_el("rect", {"data-particle": "1", "x": f"{px-pr:.2f}", "y": f"{py-pr:.2f}", "width": f"{pr*2:.2f}", "height": f"{pr*2:.2f}", "fill": col, "stroke": _darken_hex(col, 0.65), "stroke-width": "0.32"}))
            else:
                g.append(_el("circle", {"data-particle": "1", "cx": f"{px:.2f}", "cy": f"{py:.2f}", "r": f"{pr:.2f}", "fill": col, "stroke": _darken_hex(col, 0.65), "stroke-width": "0.32"}))
                if is_25d:
                    g.append(_el("circle", {"cx": f"{px-pr*0.28:.2f}", "cy": f"{py-pr*0.28:.2f}", "r": f"{pr*0.30:.2f}", "fill": "#FFFFFF", "fill-opacity": "0.45"}))

    elif gen == "membrane_bilayer":
        raw_n = p0.get("n_lipids", 7)
        if isinstance(raw_n, bool) or not isinstance(raw_n, int) or not (2 <= raw_n <= 40):
            raise ValueError(f"GENERATOR_PARAM_INVALID membrane_bilayer n_lipids={raw_n!r} must be int in [2, 40]")
        n_lipids = raw_n
        head_col = colors.get(p0.get("head_color_key", "membrane_head"), "#E6A8C8")
        tail_col = colors.get(p0.get("tail_color_key", "membrane_tail"), "#B7798B")
        span = w * 0.82
        step = span / n_lipids
        x0 = cx - span * 0.5 + step * 0.5
        hr = max(0.55, min(s * 0.052, step * 0.32))
        y_top = y + h * 0.27
        y_bot = y + h * 0.58
        mid = (y_top + y_bot) * 0.5
        if is_25d:
            g.append(_el("ellipse", {"cx": f"{cx:.2f}", "cy": f"{y + h * 0.80:.2f}", "rx": f"{w * 0.38:.2f}", "ry": f"{h * 0.045:.2f}", "fill": "#CBD5E1", "fill-opacity": "0.35"}))
        sw = max(0.30, step * 0.075)
        for i in range(n_lipids):
            hx = x0 + i * step
            for hy, y_from in ((y_top, y_top + hr * 0.70), (y_bot, y_bot - hr * 0.70)):
                for off in (-hr * 0.30, hr * 0.30):
                    g.append(
                        _el(
                            "line",
                            {
                                "data-membrane-tail": "1",
                                "x1": f"{hx + off:.2f}",
                                "y1": f"{y_from:.2f}",
                                "x2": f"{hx + off:.2f}",
                                "y2": f"{mid:.2f}",
                                "stroke": tail_col,
                                "stroke-width": f"{sw:.2f}",
                                "stroke-linecap": "round",
                            },
                        )
                    )
                g.append(
                    _el(
                        "circle",
                        {
                            "data-membrane-head": "1",
                            "cx": f"{hx:.2f}",
                            "cy": f"{hy:.2f}",
                            "r": f"{hr:.2f}",
                            "fill": head_col,
                            "stroke": _darken_hex(head_col, 0.45),
                            "stroke-width": "0.28",
                        },
                    )
                )
                if is_25d:
                    g.append(_el("circle", {"cx": f"{hx - hr * 0.28:.2f}", "cy": f"{hy - hr * 0.28:.2f}", "r": f"{hr * 0.30:.2f}", "fill": "#FFFFFF", "fill-opacity": "0.40"}))

    elif gen == "molecule_2d":
        graph = resolve_molecule_graph(p0)
        mol_r = s * 0.30
        pts = [(cx + a["xy"][0] * mol_r, cy - a["xy"][1] * mol_r) for a in graph["atoms"]]
        for b in graph["bonds"]:
            x1, y1 = pts[b["i"]]
            x2, y2 = pts[b["j"]]
            dx, dy = x2 - x1, y2 - y1
            dist = math.hypot(dx, dy) or 1.0
            nx_v, ny_v = -dy / dist, dx / dist
            order = b["order"]
            offs = [0.0] if order == 1 else ([-0.75, 0.75] if order == 2 else [-1.1, 0.0, 1.1])
            for off in offs:
                g.append(_el("line", {"x1": f"{x1+nx_v*off:.2f}", "y1": f"{y1+ny_v*off:.2f}", "x2": f"{x2+nx_v*off:.2f}", "y2": f"{y2+ny_v*off:.2f}", "stroke": "#334155", "stroke-width": "0.52", "stroke-linecap": "round"}))
        for a, (px, py) in zip(graph["atoms"], pts):
            sym = a["symbol"]
            ac = _mol_atom_color(sym, p0, colors)
            rad = 2.4 if sym != "H" else 1.8
            g.append(_el("circle", {"cx": f"{px:.2f}", "cy": f"{py:.2f}", "r": f"{rad:.2f}", "fill": "#FFFFFF", "stroke": ac, "stroke-width": "0.45"}))
            t_el = _el("text", {"x": f"{px:.2f}", "y": f"{py + 0.85:.2f}", "font-family": "Arial, Helvetica, sans-serif", "font-size": "2.47", "font-weight": "bold", "fill": ac, "text-anchor": "middle"})
            t_el.text = sym
            g.append(t_el)

    elif gen == "crystal_cif":
        proj = _extract_cif_2d_projection(node, camera, colors, evidence_map, entity_map, base_dir)
        for u1, v1, u2, v2 in proj["cell_edges"]:
            g.append(_el("line", {"x1": f"{x+u1*w:.2f}", "y1": f"{y+v1*h:.2f}", "x2": f"{x+u2*w:.2f}", "y2": f"{y+v2*h:.2f}", "stroke": "#475569", "stroke-width": "0.35", "stroke-dasharray": "1.1,0.7"}))
        for _, u1, v1, u2, v2 in proj["bonds"]:
            g.append(_el("line", {"x1": f"{x+u1*w:.2f}", "y1": f"{y+v1*h:.2f}", "x2": f"{x+u2*w:.2f}", "y2": f"{y+v2*h:.2f}", "stroke": "#94A3B8", "stroke-width": "0.42"}))
        for a in proj["atoms"]:
            ar = max(1.15, a["r_vis"] * s * 0.42)
            ax, ay = x + a["u"] * w, y + a["v"] * h
            g.append(_el("circle", {"data-atom-sym": a["symbol"], "cx": f"{ax:.2f}", "cy": f"{ay:.2f}", "r": f"{ar:.2f}", "fill": a["color"], "stroke": "#1E293B", "stroke-width": "0.24"}))
            if is_25d:
                g.append(_el("circle", {"cx": f"{ax - ar*0.28:.2f}", "cy": f"{ay - ar*0.28:.2f}", "r": f"{ar*0.30:.2f}", "fill": "#FFFFFF", "fill-opacity": "0.48"}))

    elif gen == "ion_cluster":
        col = colors.get(p0.get("color_key", "li_ion"), "#E6A817")
        for ix, iy in [(-0.24, -0.22), (0.22, -0.24), (-0.04, 0.14), (0.26, 0.12)]:
            g.append(_el("circle", {"cx": f"{cx+ix*w:.2f}", "cy": f"{cy+iy*h:.2f}", "r": "1.5", "fill": col, "stroke": "#92400E", "stroke-width": "0.25"}))

    elif gen == "sei_ring":
        col = colors.get(p0.get("color_key", "sei_layer"), "#67B99A")
        g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{cy:.2f}", "r": f"{s*0.28:.2f}", "fill": "none", "stroke": col, "stroke-width": "2.2"}))

    else:
        raise ValueError(f"Unsupported 2D/2.5D vector generator: {gen}")


def render_svg_vector2d(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    colors: Dict[str, str],
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    modality: str = "vector_2d",
    evidence_map: Optional[Dict[str, Dict[str, Any]]] = None,
    entity_map: Optional[Dict[str, Dict[str, Any]]] = None,
    base_dir: Optional[Path] = None,
) -> ET.Element:
    is_25d = modality == "2.5d"
    cx, s = x + w * 0.5, min(w, h)
    coupled = _is_coupled_interface_group(group, obj_map)
    kind_label = "solid_liquid_interface" if coupled else ",".join(obj_map[oid]["generator"] for oid in group["member_object_ids"])
    g = _el("g", {"id": f"vec2d_{group['group_id']}", "data-kind": kind_label, "data-modality": modality})

    if is_25d:
        g.append(
            _el(
                "ellipse",
                {
                    "cx": f"{cx:.2f}",
                    "cy": f"{y + h * 0.87:.2f}",
                    "rx": f"{s * 0.34:.2f}",
                    "ry": f"{s * 0.065:.2f}",
                    "fill": "#CBD5E1",
                    "fill-opacity": "0.45",
                },
            )
        )

    if coupled:
        y_sub = y + h * 0.72
        zone_x, zone_y, zone_s = _coupled_active_zone(x, y, w, h)
        # Render actual members in interface layer order so replaced members (e.g. molecule_2d) are NEVER dropped!
        members = [obj_map[oid] for oid in group["member_object_ids"]]
        # 1. Background electrolyte & substrate slabs
        for m in members:
            mg, mp = m["generator"], m.get("params", {})
            if mg == "electrolyte_slab":
                g.append(_el("rect", {"id": f"member_{m['object_id']}", "x": f"{x+2:.2f}", "y": f"{y_sub - h*0.48:.2f}", "width": f"{w-4:.2f}", "height": f"{h*0.48:.2f}", "fill": colors.get(mp.get("color_key", "electrolyte"), "#A8D5E5"), "fill-opacity": "0.42", "stroke": "#64748B", "stroke-width": "0.3"}))
        for m in members:
            mg, mp = m["generator"], m.get("params", {})
            if mg == "substrate_slab":
                g.append(_el("rect", {"id": f"member_{m['object_id']}", "x": f"{x+1.5:.2f}", "y": f"{y_sub:.2f}", "width": f"{w-3:.2f}", "height": f"{h*0.18:.2f}", "rx": "1.0", "fill": colors.get(mp.get("color_key", "substrate"), "#5C677D"), "stroke": "#1E293B", "stroke-width": "0.45"}))
        # 2. SEI interface ring
        for m in members:
            mg, mp = m["generator"], m.get("params", {})
            if mg == "sei_ring":
                g.append(_el("rect", {"id": f"member_{m['object_id']}", "x": f"{cx-s*0.26:.2f}", "y": f"{y_sub-1.6:.2f}", "width": f"{s*0.52:.2f}", "height": "1.6", "rx": "0.6", "fill": colors.get(mp.get("color_key", "sei_layer"), "#67B99A"), "stroke": "#065F46", "stroke-width": "0.3"}))
        # 3. Active interfacial species (core_shell_cutaway OR any replaced generator like molecule_2d / porous_sphere!)
        for m in members:
            mg, mp = m["generator"], m.get("params", {})
            if mg in ("electrolyte_slab", "substrate_slab", "sei_ring", "ion_cluster"):
                continue
            member_g = _el("g", {"id": f"member_{m['object_id']}"})
            if mg == "core_shell_cutaway":
                pr = s * 0.20
                member_g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{y_sub-pr*0.85:.2f}", "r": f"{pr:.2f}", "fill": colors.get(mp.get("shell_color_key", "carbon_shell"), "#3D5A80"), "stroke": "#1E293B", "stroke-width": "0.4"}))
                member_g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{y_sub-pr*0.85:.2f}", "r": f"{pr*0.65:.2f}", "fill": colors.get(mp.get("core_color_key", "core_material"), "#C95B3C")}))
            else:
                _render_svg_single_member(
                    member_g, m, group["camera"], colors,
                    zone_x, zone_y, zone_s, zone_s,
                    is_25d=is_25d, evidence_map=evidence_map, entity_map=entity_map, base_dir=base_dir,
                )
            g.append(member_g)
        # 4. Mobile ions on top
        for m in members:
            mg, mp = m["generator"], m.get("params", {})
            if mg == "ion_cluster":
                ion_g = _el("g", {"id": f"member_{m['object_id']}"})
                ic = colors.get(mp.get("color_key", "li_ion"), "#E6A817")
                for ix, iy in [(-0.28, -0.24), (0.24, -0.28), (-0.04, -0.34), (0.30, -0.08)]:
                    ion_g.append(_el("circle", {"cx": f"{cx+ix*w:.2f}", "cy": f"{y_sub+iy*h:.2f}", "r": "1.4", "fill": ic, "stroke": "#92400E", "stroke-width": "0.25"}))
                g.append(ion_g)
        return g

    for oid in group["member_object_ids"]:
        member_g = _el("g", {"id": f"member_{oid}"})
        _render_svg_single_member(
            member_g,
            obj_map[oid],
            group["camera"],
            colors,
            x,
            y,
            w,
            h,
            is_25d=is_25d,
            evidence_map=evidence_map,
            entity_map=entity_map,
            base_dir=base_dir,
        )
        g.append(member_g)
    return g


def render_pptx_vector2d(
    slide,
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    colors: Dict[str, str],
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    modality: str = "vector_2d",
    evidence_map: Optional[Dict[str, Dict[str, Any]]] = None,
    entity_map: Optional[Dict[str, Dict[str, Any]]] = None,
    base_dir: Optional[Path] = None,
) -> None:
    is_25d = modality == "2.5d"
    cx, cy, s = x + w * 0.5, y + h * 0.52, min(w, h)

    def _rect(rx, ry, rw, rh, fill, stroke=None, alpha=1.0, rounded=False, sw=0.6):
        sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE, Mm(rx), Mm(ry), Mm(rw), Mm(rh))
        strip_pptx_shadow(sh)
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor(*_hex_rgb(fill))
        if alpha < 0.999:
            _set_alpha(sh, alpha)
        if stroke:
            sh.line.color.rgb = RGBColor(*_hex_rgb(stroke))
            sh.line.width = Pt(sw)
        else:
            sh.line.fill.background()

    def _oval(ocx, ocy, rad, fill, stroke=None, alpha=1.0, sw=0.6):
        sh = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(ocx - rad), Mm(ocy - rad), Mm(2 * rad), Mm(2 * rad))
        strip_pptx_shadow(sh)
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor(*_hex_rgb(fill))
        if alpha < 0.999:
            _set_alpha(sh, alpha)
        if stroke:
            sh.line.color.rgb = RGBColor(*_hex_rgb(stroke))
            sh.line.width = Pt(sw)
        else:
            sh.line.fill.background()

    def _ellipse(ecx, ecy, erx, ery, fill, stroke=None, alpha=1.0, sw=0.5):
        sh = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(ecx - erx), Mm(ecy - ery), Mm(2 * erx), Mm(2 * ery))
        strip_pptx_shadow(sh)
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor(*_hex_rgb(fill))
        if alpha < 0.999:
            _set_alpha(sh, alpha)
        if stroke:
            sh.line.color.rgb = RGBColor(*_hex_rgb(stroke))
            sh.line.width = Pt(sw)
        else:
            sh.line.fill.background()

    def _line(x1, y1, x2, y2, stroke="#334155", sw=0.8, dashed=False, name=None):
        ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(x1), Mm(y1), Mm(x2), Mm(y2))
        if name:
            ln.name = name
        ln.line.color.rgb = RGBColor(*_hex_rgb(stroke))
        ln.line.width = Pt(sw)
        if dashed:
            ln_el = ln.line._get_or_add_ln()
            lxml_et.SubElement(ln_el, "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")
        return ln

    if is_25d:
        _ellipse(cx, y + h * 0.87, s * 0.34, s * 0.065, "#CBD5E1", None, alpha=0.45)

    def _render_pptx_member(node: Dict[str, Any], mx: float, my: float, mw: float, mh: float) -> None:
        mcx, mcy, ms = mx + mw * 0.5, my + mh * 0.52, min(mw, mh)
        gen = node["generator"]
        p0 = node.get("params", {})

        if gen == "beaker_liquid":
            c_liq = colors.get(p0.get("liquid_color_key", "precursor_liquid"), "#4C9BE8")
            bw, bh = ms * 0.52, ms * 0.64
            bx, by = mcx - bw / 2, mcy - bh / 2
            lh = bh * float(p0.get("liquid_fill", 0.62))
            _rect(bx, by, bw, bh, "#E8F4FD", "#334155", alpha=0.25, rounded=True, sw=0.8)
            _rect(bx + 0.8, by + bh - lh, bw - 1.6, lh - 0.8, c_liq, None, alpha=0.72)
            if is_25d:
                _ellipse(mcx, by + bh - lh, bw * 0.48, ms * 0.045, _lighten_hex(c_liq, 0.35), _darken_hex(c_liq, 0.78), alpha=0.85, sw=0.5)
                _ellipse(mcx, by, bw * 0.50, ms * 0.048, "#F0F9FF", "#334155", alpha=0.35, sw=0.6)
            _rect(mcx - bw * 0.24, by + bh - 2.6, bw * 0.48, 1.6, "#F8FAFC", "#64748B", rounded=True, sw=0.4)

        elif gen == "core_shell_cutaway":
            rc = float(p0.get("core_radius", 0.52))
            ts = float(p0.get("shell_thickness", 0.24))
            to = float(p0.get("outer_coating", 0.12))
            tot = max(1e-6, rc + ts + to)
            rmax = ms * 0.36
            if to > 1e-4:
                _oval(mcx, mcy, rmax, "#A7D3F5", "#3B82F6", alpha=0.45)
            _oval(mcx, mcy, rmax * (rc + ts) / tot, colors.get(p0.get("shell_color_key", "carbon_shell"), "#3D5A80"), "#1E293B", sw=0.7)
            _oval(mcx, mcy, rmax * rc / tot, colors.get(p0.get("core_color_key", "core_material"), "#C95B3C"), "#7F1D1D")
            if is_25d:
                _ellipse(mcx - rmax * 0.20, mcy - rmax * 0.24, rmax * 0.22, rmax * 0.12, "#FFFFFF", None, alpha=0.30)
                if bool(p0.get("cut_octant", True)):
                    shell_r = rmax * (rc + ts) / tot
                    _line(
                        mcx,
                        mcy - shell_r,
                        mcx,
                        mcy,
                        "#F8FAFC",
                        sw=0.7,
                        name=f"cutaway_{node['object_id']}_vertical",
                    )
                    _line(
                        mcx,
                        mcy,
                        mcx + shell_r,
                        mcy,
                        "#F8FAFC",
                        sw=0.7,
                        name=f"cutaway_{node['object_id']}_horizontal",
                    )

        elif gen in ("porous_sphere", "hierarchical_porous"):
            c_mat = colors.get(p0.get("matrix_color_key", "porous_matrix"), "#2A6F7F")
            rmax = ms * 0.36
            _oval(mcx, mcy, rmax, c_mat, "#134E4A", sw=0.7)
            for ox, oy, pr in [(-0.45, -0.35, 0.15), (0.35, -0.40, 0.14), (0.04, 0.02, 0.17), (-0.46, 0.24, 0.14), (0.42, 0.28, 0.15), (0.03, 0.54, 0.12)]:
                _oval(mcx + ox * rmax, mcy + oy * rmax, pr * rmax, "#F8FAFC", "#0F3D3E", sw=0.4)
            if gen == "hierarchical_porous":
                for ox, oy, pr in [(-0.22, -0.58, 0.065), (0.62, -0.06, 0.06), (-0.64, -0.04, 0.06), (-0.22, 0.52, 0.065), (0.28, 0.56, 0.06)]:
                    _oval(mcx + ox * rmax, mcy + oy * rmax, pr * rmax, "#E2E8F0", "#0F3D3E", sw=0.3)

        elif gen == "nanosheet_wrinkled":
            col = colors.get(p0.get("color_key", "nanosheet"), "#3B6E8C")
            raw_layers = p0.get("layers", 2)
            if isinstance(raw_layers, bool) or not isinstance(raw_layers, int) or not (1 <= raw_layers <= 6):
                raise ValueError(f"GENERATOR_PARAM_INVALID nanosheet_wrinkled layers={raw_layers!r} must be int in [1, 6]")
            layers = raw_layers
            alpha_s = float(p0.get("alpha", 0.92))
            w_s = ms * 0.74
            x0 = mcx - w_s * 0.5
            layer_step = min(ms * 0.16, (ms * 0.42) / max(1, layers))
            y_base = mcy + 0.5 * (layers - 1) * layer_step
            for li in range(layers):
                yl = y_base - li * layer_step
                sh = slide.shapes.add_shape(MSO_SHAPE.WAVE, Mm(x0 + (li * 1.0 if is_25d else 0.0)), Mm(yl - ms * 0.065), Mm(w_s), Mm(ms * 0.13))
                strip_pptx_shadow(sh)
                sh.fill.solid()
                sh.fill.fore_color.rgb = RGBColor(*_hex_rgb(_lighten_hex(col, 0.12 * li) if is_25d else col))
                if alpha_s < 0.999:
                    _set_alpha(sh, alpha_s)
                sh.line.color.rgb = RGBColor(*_hex_rgb(_darken_hex(col, 0.65)))
                sh.line.width = Pt(0.65)

        elif gen == "particle_array":
            col = colors.get(p0.get("color_key", "catalyst_particle"), "#D97706")
            base_col = colors.get(p0.get("base_color_key", "substrate"), "#475569")
            layout = _particle_array_2d_layout(p0, mx, my, mw, mh, is_25d)
            if layout["base_slab"]:
                if is_25d:
                    _rect(mx + ms * 0.14, my + mh * 0.62, mw - ms * 0.24, mh * 0.13, _lighten_hex(base_col, 0.18), "#1E293B", rounded=True, sw=0.55)
                    _rect(mx + ms * 0.10, my + mh * 0.72, mw - ms * 0.24, mh * 0.07, _darken_hex(base_col, 0.72), "#1E293B", sw=0.55)
                else:
                    _rect(mx + ms * 0.10, my + mh * 0.68, mw - ms * 0.20, mh * 0.14, base_col, "#1E293B", rounded=True, sw=0.6)
            pr = layout["pr"]
            rh = layout["rod_h"]
            shape = layout["shape"]
            for it in layout["items"]:
                px, py = it["px"], it["py"]
                if shape in ("cylinder", "nanorod"):
                    _rect(px - pr * 0.75, py - rh, pr * 1.5, rh, col, _darken_hex(col, 0.65), rounded=True, sw=0.45)
                    if is_25d:
                        _ellipse(px, py - rh, pr * 0.75, pr * 0.32, _lighten_hex(col, 0.30), _darken_hex(col, 0.65), sw=0.4)
                elif shape == "cube":
                    _rect(px - pr, py - pr, pr * 2, pr * 2, col, _darken_hex(col, 0.65), sw=0.45)
                else:
                    _oval(px, py, pr, col, _darken_hex(col, 0.65), sw=0.45)

        elif gen == "membrane_bilayer":
            raw_n = p0.get("n_lipids", 7)
            if isinstance(raw_n, bool) or not isinstance(raw_n, int) or not (2 <= raw_n <= 40):
                raise ValueError(f"GENERATOR_PARAM_INVALID membrane_bilayer n_lipids={raw_n!r} must be int in [2, 40]")
            n_lipids = raw_n
            head_col = colors.get(p0.get("head_color_key", "membrane_head"), "#E6A8C8")
            tail_col = colors.get(p0.get("tail_color_key", "membrane_tail"), "#B7798B")
            span = mw * 0.82
            step = span / n_lipids
            x0 = mcx - span * 0.5 + step * 0.5
            hr = max(0.55, min(ms * 0.052, step * 0.32))
            y_top = my + mh * 0.27
            y_bot = my + mh * 0.58
            mid = (y_top + y_bot) * 0.5
            if is_25d:
                _ellipse(mcx, my + mh * 0.80, mw * 0.38, mh * 0.045, "#CBD5E1", None, alpha=0.35)
            sw = max(0.30, step * 0.075)
            for i in range(n_lipids):
                hx = x0 + i * step
                for hy, y_from in ((y_top, y_top + hr * 0.70), (y_bot, y_bot - hr * 0.70)):
                    for off in (-hr * 0.30, hr * 0.30):
                        _line(hx + off, y_from, hx + off, mid, tail_col, sw=sw)
                    _oval(hx, hy, hr, head_col, _darken_hex(head_col, 0.45), sw=0.28)
                    if is_25d:
                        _oval(hx - hr * 0.28, hy - hr * 0.28, hr * 0.30, "#FFFFFF", None, alpha=0.40)

        elif gen == "molecule_2d":
            graph = resolve_molecule_graph(p0)
            mol_r = ms * 0.30
            pts = [(mcx + a["xy"][0] * mol_r, mcy - a["xy"][1] * mol_r) for a in graph["atoms"]]
            for b in graph["bonds"]:
                x1, y1 = pts[b["i"]]
                x2, y2 = pts[b["j"]]
                dx, dy = x2 - x1, y2 - y1
                dist = math.hypot(dx, dy) or 1.0
                nx_v, ny_v = -dy / dist, dx / dist
                order = b["order"]
                offs = [0.0] if order == 1 else ([-0.75, 0.75] if order == 2 else [-1.1, 0.0, 1.1])
                for off in offs:
                    _line(x1 + nx_v * off, y1 + ny_v * off, x2 + nx_v * off, y2 + ny_v * off, "#334155", sw=1.1)
            for a, (px, py) in zip(graph["atoms"], pts):
                sym = a["symbol"]
                ac = _mol_atom_color(sym, p0, colors)
                rad = 2.4 if sym != "H" else 1.8
                sh = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(px - rad), Mm(py - rad), Mm(2 * rad), Mm(2 * rad))
                sh.name = f"mol_atom_{node['object_id']}_{sym}"
                strip_pptx_shadow(sh)
                sh.fill.solid()
                sh.fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                sh.line.color.rgb = RGBColor(*_hex_rgb(ac))
                sh.line.width = Pt(0.75)
                tf = sh.text_frame
                tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                p_el = tf.paragraphs[0]
                p_el.alignment = PP_ALIGN.CENTER
                r_el = p_el.add_run()
                r_el.text = sym
                r_el.font.name = "Arial"
                r_el.font.size = Pt(7.0)
                r_el.font.bold = True
                r_el.font.color.rgb = RGBColor(*_hex_rgb(ac))

        elif gen == "crystal_cif":
            proj = _extract_cif_2d_projection(node, group["camera"], colors, evidence_map, entity_map, base_dir)
            for u1, v1, u2, v2 in proj["cell_edges"]:
                _line(mx + u1 * mw, my + v1 * mh, mx + u2 * mw, my + v2 * mh, "#475569", sw=0.65, dashed=True)
            for _, u1, v1, u2, v2 in proj["bonds"]:
                _line(mx + u1 * mw, my + v1 * mh, mx + u2 * mw, my + v2 * mh, "#94A3B8", sw=0.75)
            for a in proj["atoms"]:
                ar = max(1.15, a["r_vis"] * ms * 0.42)
                _oval(mx + a["u"] * mw, my + a["v"] * mh, ar, a["color"], "#1E293B", sw=0.35)

        elif gen == "ion_cluster":
            col = colors.get(p0.get("color_key", "li_ion"), "#E6A817")
            for ix, iy in [(-0.24, -0.22), (0.22, -0.24), (-0.04, 0.14), (0.26, 0.12)]:
                _oval(mcx + ix * mw, mcy + iy * mh, 1.5, col, "#92400E", sw=0.35)

        elif gen == "sei_ring":
            col = colors.get(p0.get("color_key", "sei_layer"), "#67B99A")
            _oval(mcx, mcy, ms * 0.28, "#FFFFFF", col, alpha=0.01, sw=2.2)

        else:
            raise ValueError(f"Unsupported 2D/2.5D vector generator: {gen}")

    if _is_coupled_interface_group(group, obj_map):
        y_sub = y + h * 0.72
        zone_x, zone_y, zone_s = _coupled_active_zone(x, y, w, h)
        members = [obj_map[oid] for oid in group["member_object_ids"]]
        for m in members:
            if m["generator"] == "electrolyte_slab":
                _rect(x + 2, y_sub - h * 0.48, w - 4, h * 0.48, colors.get(m.get("params", {}).get("color_key", "electrolyte"), "#A8D5E5"), "#64748B", alpha=0.42, sw=0.4)
        for m in members:
            if m["generator"] == "substrate_slab":
                _rect(x + 1.5, y_sub, w - 3, h * 0.18, colors.get(m.get("params", {}).get("color_key", "substrate"), "#5C677D"), "#1E293B", rounded=True)
        for m in members:
            if m["generator"] == "sei_ring":
                _rect(cx - s * 0.26, y_sub - 1.6, s * 0.52, 1.6, colors.get(m.get("params", {}).get("color_key", "sei_layer"), "#67B99A"), "#065F46", rounded=True, sw=0.4)
        for m in members:
            mg, mp = m["generator"], m.get("params", {})
            if mg in ("electrolyte_slab", "substrate_slab", "sei_ring", "ion_cluster"):
                continue
            if mg == "core_shell_cutaway":
                pr = s * 0.20
                _oval(cx, y_sub - pr * 0.85, pr, colors.get(mp.get("shell_color_key", "carbon_shell"), "#3D5A80"), "#1E293B")
                _oval(cx, y_sub - pr * 0.85, pr * 0.65, colors.get(mp.get("core_color_key", "core_material"), "#C95B3C"), None)
            else:
                _render_pptx_member(m, zone_x, zone_y, zone_s, zone_s)
        for m in members:
            if m["generator"] == "ion_cluster":
                ic = colors.get(m.get("params", {}).get("color_key", "li_ion"), "#E6A817")
                for ix, iy in [(-0.28, -0.24), (0.24, -0.28), (-0.04, -0.34), (0.30, -0.08)]:
                    _oval(cx + ix * w, y_sub + iy * h, 1.4, ic, "#92400E", sw=0.35)
        return

    for oid in group["member_object_ids"]:
        _render_pptx_member(obj_map[oid], x, y, w, h)
