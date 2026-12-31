"""Unified native 2D & 2.5D scientific vector renderer for both SVG and PPTX.

Upgrades in Phase 3:
- True data-derived CIF 2D/2.5D crystal projection via ASE (fail-fast on invalid/empty CIF; NO fake fallback).
- Multi-member scene_group support: coupled solid-liquid interface cross-section OR ordered per-member rendering.
- Shared SSOT particle_array layout helper across SVG, PPTX, and 2D/2.5D anchor projection (no arbitrary 6-cap).
- Native SVG & PPTX rendering for all L1 procedural generators with `element_color_keys` & PPTX alpha parity.
- Dedicated `2.5d` isometric/depth-cued vector modality with grounded contact shadows & bevels.
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

import numpy as np
from lxml import etree as lxml_et
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.oxml.ns import qn
from pptx.util import Mm, Pt

from sci_fig.asset_specs import COMPOSITE_ITEM_PARAMETERS, EDITORIAL_ITEM_PARAMETERS
from sci_fig.backends.material_vectors import diagram_shapes, uses_diagram_shapes
from sci_fig.backends.external_svg import (
    SVG_NS, load_external_svg, place_external_svg, rasterize_external_svg_to_png,
)

from sci_fig.backends.generator_constraints import (
    assert_generator_valid,
    beaker_effective_params,
    core_shell_effective_params,
    crystal_atom_count_errors,
    crystal_supercell,
    membrane_effective_params,
    membrane_head_z,
    particle_array_effective_params,
)
from sci_fig.backends.catalytic_plots import (
    render_pptx_catalytic_cycle,
    render_svg_catalytic_cycle,
)
from sci_fig.backends.physics_plots import (
    render_pptx_band_alignment,
    render_pptx_energy_profile,
    render_svg_band_alignment,
    render_svg_energy_profile,
)
from sci_fig.backends.molecule_adapter import (
    ELEMENT_COLORS,
    resolve_molecule_anchor_atom,
    resolve_molecule_graph,
)
from sci_fig.compositor.chem_text import (
    DEFAULT_FONT_FAMILY,
    add_pptx_rich_text,
    append_svg_rich_text,
    effective_line_spacing,
    normalize_font_family,
    parse_rich_runs,
)
from sci_fig.compositor.layout_guard import measure_text_width_mm
from sci_fig.compositor.svg_arrows import append_svg_arrow_line, append_svg_arrow_quad
from sci_fig.ir.validator import resolve_scientific_data_file
from sci_fig.projection import project_anchor_to_uv


def _hex_rgb(h: str) -> Tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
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


def _embed_svg_blip_with_png_fallback(slide, picture, svg_bytes: bytes) -> str:
    """Attach an editable SVG relationship while retaining the PNG fallback.

    PowerPoint uses the ``asvg:svgBlip`` extension when it supports native SVG.
    Older consumers continue reading the regular PNG ``r:embed`` relation on the
    same picture shape.  The SVG is stored as a normal package image part so the
    relationship is preserved through save/reopen and remains inspectable.
    """
    if not svg_bytes:
        raise ValueError("SVG_EMBED_EMPTY cannot attach an empty SVG payload")
    package = slide.part.package
    existing = [part.partname for part in package.iter_parts() if str(part.partname).startswith("/ppt/media/image")]
    idx = 1
    while PackURI(f"/ppt/media/image{idx}.svg") in existing:
        idx += 1
    svg_part = Part(PackURI(f"/ppt/media/image{idx}.svg"), "image/svg+xml", package, svg_bytes)
    svg_rid = slide.part.relate_to(svg_part, RT.IMAGE)
    blip = picture._element.blipFill.blip
    ext_lst = blip.find("{http://schemas.openxmlformats.org/drawingml/2006/main}extLst")
    if ext_lst is None:
        ext_lst = lxml_et.SubElement(blip, "{http://schemas.openxmlformats.org/drawingml/2006/main}extLst")
    ext_uri = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
    ext = lxml_et.SubElement(ext_lst, "{http://schemas.openxmlformats.org/drawingml/2006/main}ext", {"uri": ext_uri})
    svg_blip = lxml_et.SubElement(
        ext,
        "{http://schemas.microsoft.com/office/drawing/2016/SVG/main}svgBlip",
        nsmap={"asvg": "http://schemas.microsoft.com/office/drawing/2016/SVG/main"},
    )
    svg_blip.set("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed", svg_rid)
    return svg_rid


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


def _beaker_2d_layout(
    params: Dict[str, Any], x: float, y: float, w: float, h: float, is_25d: bool
) -> Dict[str, Any]:
    """SSOT beaker_liquid 2D/2.5D geometry shared by SVG and PPTX.

    Empty beaker (liquid_fill=0) draws no liquid; any positive fill gets a visible liquid body
    clamped inside the glass with positive rect/path dimensions at every panel size.
    """
    assert_generator_valid("beaker_liquid", params)
    eff = beaker_effective_params(params)
    fill = float(eff["liquid_fill"])
    cx, cy, s = x + w * 0.5, y + h * 0.52, min(w, h)
    bw, bh = s * 0.52, s * 0.64
    bx, by = cx - bw * 0.5, cy - bh * 0.5
    pad_x = min(1.0, max(0.05, bw * 0.06))
    pad_bottom = min(1.0, max(0.05, bh * 0.06))
    inner_bottom = by + bh - pad_bottom
    room = inner_bottom - by
    has_liquid = fill > 1e-6 and room > 0.25
    liq_top = inner_bottom
    liq_height = 0.0
    meniscus_ctrl = 0.0
    surface_ry = 0.0
    if has_liquid:
        raw_above_bottom = bh * fill - pad_bottom
        liq_height = min(max(raw_above_bottom, 0.6), max(0.1, room))
        liq_top = inner_bottom - liq_height
        meniscus_ctrl = min(2.0, max(0.03, 0.35 * liq_height))
        surface_ry = min(s * 0.045, max(0.08, 0.6 * liq_height))
    bar_h = min(1.8, max(0.15, bh * 0.09))
    return {
        "cx": cx, "cy": cy, "s": s,
        "bw": bw, "bh": bh, "bx": bx, "by": by,
        "pad_x": pad_x, "pad_bottom": pad_bottom,
        "inner_bottom": inner_bottom,
        "has_liquid": has_liquid,
        "liq_top": liq_top, "liq_height": liq_height, "meniscus_ctrl": meniscus_ctrl,
        "surface_ry": surface_ry,
        "stir": {"x": cx - bw * 0.24, "y": inner_bottom - bar_h, "w": bw * 0.48, "h": bar_h},
        "fill": fill,
    }


def _core_shell_2d_radii(params: Dict[str, Any], rmax: float) -> Dict[str, float]:
    """SSOT core_shell_cutaway 2D radii from effective params; disabled bands return radius 0."""
    eff = core_shell_effective_params(params)
    rc, ts, to = float(eff["core_radius"]), float(eff["shell_thickness"]), float(eff["outer_coating"])
    tot = max(1e-6, rc + ts + to)
    return {
        "rc": rc,
        "ts": ts,
        "to": to,
        "rmax": rmax,
        "coating_r": rmax if to > 1e-4 else 0.0,
        "shell_r": (rmax * (rc + ts) / tot) if ts > 1e-4 else 0.0,
        "shell_outer_r": rmax * (rc + ts) / tot,
        "core_r": rmax * rc / tot,
    }


def _particle_array_2d_layout(
    params: Dict[str, Any],
    x: float,
    y: float,
    w: float,
    h: float,
    is_25d: bool,
) -> Dict[str, Any]:
    """Single Source of Truth for particle_array 2D/2.5D geometry across SVG, PPTX and anchors.

    - Drawn radii/heights come from the 3D world parameters through one uniform scale; strokes are
      drawn strictly inside each physical envelope, so the final painted outer edge (fill + stroke/2)
      equals the validated 3D envelope (radius / rod width / rod height) and can never overlap.
    - In 2.5D the substrate is an oblique prism: depth rows advance along the same depth vector
      (+x, -y) as the slab top face, so particles sit on the tilted slab surface in both SVG and PPTX.
    """
    assert_generator_valid("particle_array", params)
    eff = particle_array_effective_params(params)
    nx, ny = int(eff["grid"][0]), int(eff["grid"][1])
    spacing_3d = float(eff["spacing"])
    rad = float(eff["radius"])
    height = float(eff["height"])
    base_slab = bool(eff["base_slab"])
    base_th = float(eff["base_thickness"])
    shape = str(eff["shape"])
    is_rod = shape in ("cylinder", "nanorod")
    is_cube = shape == "cube"

    particle_h = height if is_rod else (1.8 * rad if is_cube else 2.0 * rad)
    # 2.5D rods draw an elliptical top face whose painted vertical half-extent protrudes above
    # the rod tip; clamp it to half the rod height so short rods never spill below their base.
    cap_world = min(0.35 * rad, 0.5 * height) if (is_25d and is_rod) else 0.0
    # Depth rows always advance by the input 3D spacing (true-scale projection, matching 3D
    # geometry and lateral spacing); taller rods simply occlude rows behind them.
    row_pitch = spacing_3d
    slab_w = max(0.8, (nx - 1) * spacing_3d + 2.0 * rad + 0.36) if base_slab else 0.0
    rows_depth = (ny - 1) * row_pitch if ny > 1 else 0.0
    slab_d = max(0.8, rows_depth + 2.0 * rad + 0.36) if base_slab else 0.0
    oblique_k = 0.32 if is_25d else 0.0
    if base_slab:
        depth_world = slab_d
        row_inset = (slab_d - rows_depth) * 0.5
    else:
        depth_world = rows_depth
        row_inset = 0.0

    world_w = max((nx - 1) * spacing_3d + 2.0 * rad, slab_w) + oblique_k * depth_world
    world_h = particle_h + cap_world + depth_world + (base_th if base_slab else 0.0)
    scales = [(w * 0.74) / max(world_w, 1e-9), (h * 0.60) / max(world_h, 1e-9)]
    if base_slab:
        scales.append((h * 0.16) / max(base_th, 1e-9))
    scale = min(scales)
    cx = x + w * 0.5
    base_y = y + h * 0.82
    pr = rad * scale
    rod_h = height * scale if is_rod else (1.8 * rad * scale if is_cube else 0.0)
    depth_px = depth_world * scale
    cap_px = cap_world * scale
    obl_px = oblique_k * depth_px

    # Stroke widths (mm) live in the shared layout and are painted inside the physical envelope.
    base_stroke = min(0.28, max(0.05, 0.35 * pr), 0.8 * pr) if pr > 0 else 0.05
    rect_stroke = min(base_stroke, 0.4 * rod_h) if is_rod else min(base_stroke, 0.8 * pr)
    cap_stroke = min(base_stroke, 0.49 * pr, 0.8 * cap_px) if (is_rod and cap_px > 0) else 0.0
    items: List[Dict[str, float]] = []
    # Painter's order: deepest (back) row first so front rows draw on top.
    for iy in reversed(range(ny)):
        d_world = row_inset + iy * row_pitch
        row_base_y = base_y - d_world * scale
        for ix in range(nx):
            l3_x = (ix - (nx - 1) * 0.5) * spacing_3d
            l3_y = (iy - (ny - 1) * 0.5) * spacing_3d
            px = cx + (l3_x + oblique_k * d_world) * scale
            if is_rod:
                py = row_base_y
                # Anchors target the rod tip (top face) just like the 3D tip coordinate.
                tip_y = row_base_y - rod_h
            elif is_cube:
                py = row_base_y - 0.9 * pr
                tip_y = row_base_y - 1.8 * pr
            else:
                py = row_base_y - pr
                tip_y = py
            items.append(
                {
                    "ix": ix,
                    "iy": iy,
                    "px": px,
                    "py": py,
                    "tip_y": tip_y,
                    "row_base_y": row_base_y,
                    "l3_x": l3_x,
                    "l3_y": l3_y,
                }
            )

    slab = None
    if base_slab:
        th_px = base_th * scale
        fl = (cx - slab_w * scale * 0.5, base_y)
        fr = (cx + slab_w * scale * 0.5, base_y)
        br = (fr[0] + obl_px, base_y - depth_px)
        bl = (fl[0] + obl_px, base_y - depth_px)
        slab = {
            "top": [fl, fr, br, bl],
            "front": [fl, fr, (fr[0], fr[1] + th_px), (fl[0], fl[1] + th_px)],
            "right": [fr, br, (br[0], br[1] + th_px), (fr[0], fr[1] + th_px)],
            "bbox": (fl[0], base_y - depth_px, slab_w * scale + obl_px, depth_px + th_px),
            "front_y": base_y,
            "depth_px": depth_px,
            "th_px": th_px,
            "top_center": (cx + obl_px * 0.5, base_y - depth_px * 0.5),
            "front_left": fl,
            "front_right": fr,
            "back_left": bl,
            "back_right": br,
        }
    return {
        "nx": nx,
        "ny": ny,
        "shape": shape,
        "base_slab": base_slab,
        "pr": pr,
        "rod_h": rod_h,
        "scale": scale,
        "cx": cx,
        "base_y": base_y,
        "stroke": base_stroke,
        "rect_stroke": rect_stroke,
        "cap_stroke": cap_stroke,
        "slab_stroke": 0.42,
        "cap_px": cap_px,
        "oblique_k": oblique_k,
        "slab": slab,
        "items": items,
    }


def _membrane_2d_layout(params: Dict[str, Any], x: float, y: float, w: float, h: float) -> Dict[str, Any]:
    """SSOT side-view layout for membrane_bilayer shared by SVG, PPTX and anchor projection.

    Drawn as a true-scale cross-section of the 3D leaflet geometry: head centres at
    x = linspace(-width/2, width/2, n_lipids) and z = +/-max(0.65*head_radius, 0.30*thickness).
    Stroke widths (mm) are part of the layout: head strokes are painted inside the head radius and
    tail line strokes equal 2*tail_radius, so the final painted outer envelope (fill + stroke/2)
    always equals the validated 3D envelope and cannot overlap neighbouring groups.
    """
    assert_generator_valid("membrane_bilayer", params)
    eff = membrane_effective_params(params)
    n_lipids = int(eff["n_lipids"])
    width = float(eff["width"])
    thickness = float(eff["thickness"])
    head_r3 = float(eff["head_radius"])
    tail_r3 = float(eff["tail_radius"])
    z_head = membrane_head_z(head_r3, thickness)
    # Painted envelope must cover BOTH heads and tail capsules (tails extend 1.55*tail_r + tail_r
    # horizontally from each lipid centre, and their round cap can rise above the head top when
    # tail_radius > 1.55 * head_radius), so fit the larger of the two extents into the panel.
    tail_half_extent = 2.55 * tail_r3
    world_w = 2.0 * max(width * 0.5 + head_r3, width * 0.5 + tail_half_extent)
    world_h = 2.0 * max(z_head + head_r3, z_head - 0.55 * head_r3 + tail_r3)
    if w > h * 1.25:
        scale = min((w * 0.86) / world_w, (h * 0.66) / world_h)
        mid_y = y + h * 0.50
    else:
        scale = min((w * 0.82) / world_w, (h * 0.36) / world_h)
        mid_y = y + h * 0.425
    cx = x + w * 0.5
    if n_lipids > 1:
        local_xs = [-width * 0.5 + i * (width / (n_lipids - 1)) for i in range(n_lipids)]
    else:
        local_xs = [0.0]
    centers = [cx + xv * scale for xv in local_xs]
    tail_offset = (z_head - head_r3 * 0.55) * scale
    tr = tail_r3 * scale
    hr_phys = head_r3 * scale
    step_px = (width / (n_lipids - 1)) * scale if n_lipids > 1 else float("inf")
    head_outer = min(hr_phys, step_px * 0.5) if n_lipids > 1 else hr_phys
    head_stroke = min(0.28, max(0.08, 0.25 * head_outer), 0.8 * head_outer)
    head_fill_r = head_outer - head_stroke * 0.5
    return {
        "eff": eff,
        "n_lipids": n_lipids,
        "head_r": head_outer,
        "head_outer_r": head_outer,
        "head_fill_r": head_fill_r,
        "head_stroke": head_stroke,
        "tail_r": tr,
        "tail_stroke": 2.0 * tr,
        "scale": scale,
        "cx": cx,
        "mid_y": mid_y,
        "centers": centers,
        "local_xs": local_xs,
        "y_top": mid_y - z_head * scale,
        "y_bot": mid_y + z_head * scale,
        "y_tail_top": mid_y - tail_offset,
        "y_tail_bot": mid_y + tail_offset,
        # Each leaflet's round-capped tail line stops one cap radius before the midplane so the
        # two leaflets touch at z=0 without their painted caps overlapping across the midplane.
        "y_tail_top_end": mid_y - tr,
        "y_tail_bot_end": mid_y + tr,
        "tail_offsets": (-1.55 * tr, 1.55 * tr),
        "z_head": z_head,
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

    from sci_fig._optional_deps import require_optional

    ase_data = require_optional(
        "ase.data",
        extra="crystal",
        feature="CIF 2D crystal projection (crystal_cif)",
        exc_type=ValueError,
    )
    ase_io = require_optional(
        "ase.io",
        extra="crystal",
        feature="CIF 2D crystal projection (crystal_cif)",
        exc_type=ValueError,
    )
    scipy_spatial = require_optional(
        "scipy.spatial",
        extra="crystal",
        feature="CIF 2D crystal projection (crystal_cif)",
        exc_type=ValueError,
    )
    atomic_numbers = ase_data.atomic_numbers
    covalent_radii = ase_data.covalent_radii
    ase_read = ase_io.read
    cKDTree = scipy_spatial.cKDTree

    p = node.get("params", {})
    rep_eff = crystal_supercell(p)
    if rep_eff is None:
        raise ValueError(
            f"CRYSTAL_CIF_PROJECTION_FAILED node '{oid}' CRYSTAL_PARAM_INVALID crystal_cif "
            f"params.supercell={p.get('supercell', [2, 2, 2])!r} must be 3 positive integers in [1, 12]"
        )
    atoms = ase_read(str(cif_path))
    too_large = crystal_atom_count_errors(len(atoms), rep_eff)
    if too_large:
        raise ValueError(f"CRYSTAL_CIF_PROJECTION_FAILED node '{oid}' CRYSTAL_TOO_LARGE {too_large[0]}")
    sc = atoms.repeat(tuple(rep_eff))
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
    if len(pos_s) > 1:
        nn3_d, _ = cKDTree(pos_s).query(pos_s, k=2)
        dmin3_world = float(max(np.min(nn3_d[:, 1]), 0.0))
        r_cap_world: Optional[float] = 0.45 * dmin3_world
    else:
        r_cap_world = None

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
    # Object transform scale shrinks/expands atom positions in world space; radii must follow the
    # same uniform scale so scaled crystals do not blow up or clip out of the panel after fitting.
    t_scale = 1.0
    if isinstance(tr, dict):
        sc_vec = tr.get("scale")
        if isinstance(sc_vec, list) and len(sc_vec) == 3 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in sc_vec):
            t_scale = max(1e-6, float(sum(abs(float(v)) for v in sc_vec)) / 3.0)
    proj_atoms: List[Dict[str, Any]] = []
    for idx, (sym, pos) in enumerate(zip(symbols, pos_s)):
        u, v, depth, _ = project_anchor_to_uv(pos.tolist(), tr, camera)
        r_vis = float(np.clip(0.055 + 0.045 * cov_r[sym], 0.072, 0.128))
        if len(unique_syms) == 2 and sym == "Li":
            r_vis = 0.085
        elif len(unique_syms) == 2 and sym == "F":
            r_vis = 0.118
        if r_cap_world is not None:
            # Dense supercells shrink atom spheres in world space instead of intersecting in 3D.
            r_vis = max(1e-4, min(r_vis, r_cap_world))
        r_vis = max(1e-5, r_vis * t_scale)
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
        # Per-atom projected radius in panel-fraction units: exact pinhole scale at that atom's
        # camera depth (`r_vis * 0.5 / (z_cam * tan(fov/2) * aspect)`), then mapped through the
        # same `0.68 / span` fit as positions. Perspective-correct and physically proportional to
        # the projected lattice, so dense supercells shrink instead of overlapping while
        # depth-aligned atoms simply occlude back-to-front (painter's order below).
        tan_half = math.tan(math.radians(float(camera["fov_deg"])) * 0.5)
        res = camera.get("resolution", [1, 1])
        aspect = float(res[0]) / float(max(1e-9, float(res[1])))
        depth_cam = max(float(a["depth"]), 1e-6)
        a["r_uv"] = a["r_vis"] * 0.5 / (depth_cam * tan_half * aspect) * (0.68 / span)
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
    return {
        "atoms": proj_atoms,
        "bonds": fitted_bonds,
        "cell_edges": fitted_edges,
        "fit_params": (uc, vc, span),
    }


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
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
    panel_size_mm: Optional[Tuple[float, float]] = None,
) -> Tuple[float, float]:
    """Return normalized (u, v) in [0, 1]^2 matching exact drawn feature locations in vector_2d / 2.5d modalities.

    Pass `panel_size_mm=(img_w, img_h)` so every generator projects onto exact non-square panel geometry;
    defaults to `(1.0, 1.0)` when omitted for square legacy callers.
    """
    obj = obj_map[anchor["object_id"]]
    gen = obj["generator"]
    p = obj.get("params", {})
    if isinstance(gen, str) and gen.startswith("ext:"):
        from sci_fig.backends.extension_runner import run_extension_script

        ext_id = gen[4:]
        if not ext_map or ext_id not in ext_map:
            raise ValueError(f"EXT_UNKNOWN generator '{gen}' not found in extensions[]")
        res = run_extension_script(
            ext_map[ext_id],
            p,
            int(obj.get("seed", 42)),
            None,
            base_dir or Path("."),
            allow_extensions=allow_extensions,
            trust_mode=trust_mode,
            approval_registry_path=approval_registry_path,
        )
        anc_map = res.get("anchors") or {}
        uv = anc_map.get(anchor["anchor_id"])
        if isinstance(uv, (list, tuple)) and len(uv) == 2:
            return (round(float(uv[0]), 5), round(float(uv[1]), 5))
        return (0.5, 0.5)
    assert_generator_valid(gen, p)
    aid = anchor["anchor_id"].lower()
    is_25d = modality == "2.5d"
    pw, ph = panel_size_mm if panel_size_mm is not None else (1.0, 1.0)
    pw = max(1e-6, float(pw))
    ph = max(1e-6, float(ph))
    s = min(pw, ph)

    if _is_coupled_interface_group(group, obj_map):
        for _oid in group["member_object_ids"]:
            _m = obj_map[_oid]
            assert_generator_valid(_m["generator"], _m.get("params", {}))
        if gen == "ion_cluster":
            return (0.46, 0.38)
        if gen == "sei_ring":
            return (0.5, 0.70)
        if gen == "core_shell_cutaway":
            cy_cs = ph * 0.72 - (s * 0.20) * 0.85
            return (0.5, round(cy_cs / ph, 5))
        if gen in ("substrate_slab", "electrolyte_slab"):
            return (0.5, 0.50)
        local_group = {**group, "member_object_ids": [anchor["object_id"]]}
        zone_x, zone_y, zone_scale = _coupled_active_zone(0.0, 0.0, pw, ph)
        u_local, v_local = project_anchor_vector2d(
            anchor,
            local_group,
            obj_map,
            modality=modality,
            evidence_map=evidence_map,
            entity_map=entity_map,
            base_dir=base_dir,
            annotation_offset_mm=annotation_offset_mm,
            panel_size_mm=(zone_scale, zone_scale),
        )
        return (
            round((zone_x + zone_scale * u_local) / pw, 5),
            round((zone_y + zone_scale * v_local) / ph, 5),
        )

    if gen == "core_shell_cutaway":
        rc = float(p.get("core_radius", 0.52))
        ts = float(p.get("shell_thickness", 0.24))
        to = float(p.get("outer_coating", 0.12))
        tot = max(1e-6, rc + ts + to)
        rmax = s * 0.36
        if "shell" in aid or "rim" in aid:
            r_shell_band = rmax * (rc + ts * 0.90) / tot
            return (round((pw * 0.5 + r_shell_band * 0.99) / pw, 5), round((ph * 0.52 + r_shell_band * 0.14) / ph, 5))
        return (0.5, 0.52)

    if gen == "nanosheet_wrinkled":
        raw_layers = p.get("layers", 2)
        if isinstance(raw_layers, bool) or not isinstance(raw_layers, int) or not (1 <= raw_layers <= 6):
            raise ValueError(f"GENERATOR_PARAM_INVALID nanosheet_wrinkled layers={raw_layers!r} must be int in [1, 6]")
        layers = raw_layers
        if "top" in aid or "active" in aid or "site" in aid:
            px = pw * 0.5 + 0.06 * s
            py = ph * 0.52 - (0.02 + 0.08 * (layers - 1)) * s
            return (round(px / pw, 5), round(py / ph, 5))
        return (0.50, round((ph * 0.52 + 0.02 * s) / ph, 5))

    if gen in ("porous_sphere", "hierarchical_porous"):
        if "macro" in aid or "pore" in aid:
            return (round((pw * 0.5 + 0.14 * s) / pw, 5), round((ph * 0.52 - 0.10 * s) / ph, 5))
        if "meso" in aid:
            return (round((pw * 0.5 - 0.13 * s) / pw, 5), round((ph * 0.52 + 0.08 * s) / ph, 5))
        return (0.50, 0.52)

    if gen == "particle_array":
        layout = _particle_array_2d_layout(p, 0.0, 0.0, pw, ph, is_25d)
        if "base" in aid or "sub" in aid:
            slab = layout["slab"]
            if slab is not None:
                tc = slab["top_center"]
                return (round(tc[0] / pw, 5), round(tc[1] / ph, 5))
            return (round(layout["cx"] / pw, 5), round(layout["base_y"] / ph, 5))
        lx, ly, _ = anchor.get("local_3d", [0.0, 0.0, 0.0])
        best = min(
            layout["items"],
            key=lambda it: (it["l3_x"] - float(lx)) ** 2 + (it["l3_y"] - float(ly)) ** 2,
        )
        return (round(best["px"] / pw, 5), round(best["tip_y"] / ph, 5))

    if gen == "molecule_2d":
        pw_m, ph_m = panel_size_mm if panel_size_mm is not None else (1.0, 1.0)
        ms_m = min(pw_m, ph_m)
        wide_m = pw_m > ph_m * 1.25
        mol_r = ms_m * (0.38 if wide_m else 0.30)
        cy_m = ph_m * (0.50 if wide_m else 0.52)
        best = resolve_molecule_anchor_atom(p, anchor)
        u0 = (pw_m * 0.5 + best["xy"][0] * mol_r) / pw_m
        v0 = (cy_m - best["xy"][1] * mol_r) / ph_m
        # Offset anchor dot onto outer perimeter of the atom circle so it NEVER occludes the element letter!
        dx_o, dy_o = annotation_offset_mm if annotation_offset_mm is not None else (0.35, 0.94)
        norm_o = math.hypot(dx_o, dy_o)
        if norm_o > 1e-6:
            r_edge_mm = (0.095 if best["symbol"] != "H" else 0.072) * ms_m
            u0 = float(np.clip(u0 + (dx_o / norm_o) * (r_edge_mm / pw_m), 0.05, 0.95))
            v0 = float(np.clip(v0 + (dy_o / norm_o) * (r_edge_mm / ph_m), 0.05, 0.95))
        return (round(u0, 5), round(v0, 5))

    if gen == "crystal_cif":
        proj = _extract_cif_2d_projection(obj, group["camera"], {}, evidence_map, entity_map, base_dir)
        uc, vc, span = proj["fit_params"]
        u_raw, v_raw, _, _ = project_anchor_to_uv(anchor["local_3d"], obj.get("transform"), group["camera"])
        u_fit = float(np.clip(0.5 + (u_raw - uc) * (0.68 / span), 0.08, 0.92))
        v_fit = float(np.clip(0.52 + (v_raw - vc) * (0.68 / span), 0.08, 0.92))
        return (round(u_fit, 5), round(v_fit, 5))

    if gen == "membrane_bilayer":
        pw_b, ph_b = panel_size_mm if panel_size_mm is not None else (1.0, 1.0)
        layout = _membrane_2d_layout(p, 0.0, 0.0, pw_b, ph_b)
        n_lipids = layout["n_lipids"]
        width = float(layout["eff"]["width"])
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
        ratio = max(0.0, min(1.0, lx / width + 0.5))
        idx = int(round(ratio * (n_lipids - 1))) if n_lipids > 1 else 0
        # Continuous x projection: anchors taken from tail lines (x = column +/- 1.55*tail_r)
        # land on the drawn tail, not snapped to the head-centre column gap between tails.
        lx_clamped = max(
            -(0.5 * width + 2.55 * float(layout["eff"]["tail_radius"])),
            min(0.5 * width + 2.55 * float(layout["eff"]["tail_radius"]), lx),
        )
        u = (layout["cx"] + lx_clamped * layout["scale"]) / pw_b
        z_head = float(layout["z_head"])
        lz_clamped = max(-z_head, min(z_head, lz))
        v = (layout["mid_y"] - lz_clamped * layout["scale"]) / ph_b
        return (round(u, 5), round(v, 5))

    if gen in ("band_alignment", "energy_profile", "catalytic_cycle"):
        local = anchor.get("local_3d")
        if isinstance(local, (list, tuple)) and len(local) >= 2:
            try:
                u_val = float(local[0])
                v_val = float(local[1])
                if math.isfinite(u_val) and math.isfinite(v_val):
                    return (round(max(0.0, min(1.0, u_val)), 5), round(max(0.0, min(1.0, v_val)), 5))
            except (TypeError, ValueError):
                pass
        return (0.5, 0.5)

    return (0.5, 0.52)


_SUPERSCRIPT_DIGITS = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_UNICODE_SUB_CHARS = frozenset("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜ")
_UNICODE_SUP_CHARS = frozenset("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ")
_SCRIPT_CHAR_TO_BASE = str.maketrans(
    "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜ⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ",
    "0123456789+-=()aeoxhklmnpst0123456789+-=()ni",
)


def _text_script_flags(text: str) -> Tuple[bool, bool]:
    s = str(text)
    runs = parse_rich_runs(s)
    has_sub = any(m == "sub" for _, m, _ in runs) or any(ch in _UNICODE_SUB_CHARS for ch in s)
    has_sup = any(m == "super" for _, m, _ in runs) or any(ch in _UNICODE_SUP_CHARS for ch in s)
    return has_sub, has_sup


def _centered_baseline_y(cy: float, text: str, font_pt: float) -> float:
    """Return SVG baseline y so single-line text (including scripts) sits visually centered at cy."""
    fs = float(font_pt) * 0.3528
    has_sub, has_sup = _text_script_flags(text)
    if has_sup and not has_sub:
        factor = 0.38
    elif has_sub and not has_sup:
        factor = 0.27
    else:
        factor = 0.33
    return cy + fs * factor


def _estimate_mol_label_width_mm(label: str, font_pt: float, font_family: str = DEFAULT_FONT_FAMILY) -> float:
    """Measure atom+charge/subscript width accurately without Unicode superscript .notdef inflation."""
    base_chars: List[str] = []
    script_chars: List[str] = []
    for seg, mode, _italic in parse_rich_runs(str(label)):
        if mode in ("sub", "super"):
            script_chars.append(seg.translate(_SCRIPT_CHAR_TO_BASE))
        else:
            for ch in seg:
                if ch in _UNICODE_SUB_CHARS or ch in _UNICODE_SUP_CHARS:
                    script_chars.append(ch.translate(_SCRIPT_CHAR_TO_BASE))
                else:
                    base_chars.append(ch)
    w = measure_text_width_mm("".join(base_chars), font_pt, font_family, bold=True) if base_chars else 0.0
    if script_chars:
        w += measure_text_width_mm("".join(script_chars), font_pt * 0.72, font_family, bold=True)
    return w


def _callout_pill_layout(
    item: Dict[str, Any], ix: float, iy: float, iw: float, ih: float, font_family: str = DEFAULT_FONT_FAMILY
) -> Dict[str, Any]:
    """SSOT geometry & baseline for `callout_pill` shared between SVG and PPTX."""
    label = str(item.get("label", ""))
    has_sub, has_sup = _text_script_flags(label)
    font_pt = max(6.0, float(item.get("font_pt", 6.5)))

    def _metrics(fpt: float) -> Tuple[float, float, float, float]:
        fs_v = fpt * 0.3528
        tw_v = _estimate_mol_label_width_mm(label, fpt, font_family) if label else 0.0
        min_h_v = fs_v * (1.38 if (has_sub or has_sup) else 1.15) + 1.25
        dh_v = max(ih, min_h_v)
        r_end = dh_v * 0.5
        half_h_txt = fs_v * (0.64 if (has_sub or has_sup) else 0.45)
        end_inset = r_end - math.sqrt(max(0.0, r_end * r_end - min(r_end * 0.92, half_h_txt) ** 2))
        req_w_v = tw_v + 2.0 * (end_inset + 0.85)
        return fs_v, tw_v, dh_v, req_w_v

    fs, tw, draw_h, req_w = _metrics(font_pt)
    if label and req_w > iw and font_pt > 6.0:
        font_pt = 6.0
        fs, tw, draw_h, req_w = _metrics(font_pt)
    draw_w = max(iw, req_w) if label else iw
    cx = ix + iw * 0.5
    cy = iy + ih * 0.5
    return {
        "x": cx - draw_w * 0.5,
        "y": cy - draw_h * 0.5,
        "w": draw_w,
        "h": draw_h,
        "rx": draw_h * 0.5,
        "cx": cx,
        "cy": cy,
        "label": label,
        "font_pt": font_pt,
        "baseline_y": _centered_baseline_y(cy, label, font_pt),
    }


def _ion_badge_layout(
    item: Dict[str, Any], ix: float, iy: float, iw: float, ih: float, font_family: str = DEFAULT_FONT_FAMILY
) -> Dict[str, Any]:
    """SSOT geometry & baseline for `ion_badge` shared between SVG and PPTX."""
    label = str(item.get("label", "Li⁺"))
    has_sub, has_sup = _text_script_flags(label)
    cx = ix + iw * 0.5
    cy = iy + ih * 0.5
    r_default = min(iw, ih) * 0.42
    r_max = min(iw, ih) * 0.48
    font_pt = max(6.0, float(item.get("font_pt", 7.0)))

    def _fit(fpt: float) -> Tuple[float, float, float, float]:
        fs_v = fpt * 0.3528
        tw_v = _estimate_mol_label_width_mm(label, fpt, font_family)
        vh_v = fs_v * (0.68 if (has_sub or has_sup) else 0.48)
        r_need_v = math.hypot(tw_v * 0.54, vh_v + 0.15) + 0.90
        return fs_v, tw_v, vh_v, r_need_v

    fs, tw, vh, r_need = _fit(font_pt)
    if r_need > r_default and font_pt > 6.0:
        inner_avail = max(0.8, r_max - 0.90)
        diag = max(1e-6, math.hypot(tw * 0.54, vh + 0.15))
        scaled = max(6.0, min(font_pt, round(font_pt * inner_avail / diag, 2)))
        font_pt = scaled
        fs, tw, vh, r_need = _fit(font_pt)

    # Stay circular when the text fits cleanly inside a circle; widen into a stadium pill
    # only for wide multi-atom formulas (e.g. SO_{4}^{2-}, Fe^{3+}/H_{2}O) that would otherwise
    # graze the circular stroke at the >=6.0 pt font floor.
    if tw > max(1.45 * r_max, fs * 2.2) and r_need > r_max:
        pill_h = max(2.0 * r_default, fs * (1.38 if (has_sub or has_sup) else 1.18) + 1.35)
        r_end = pill_h * 0.5
        end_inset = r_end - math.sqrt(max(0.0, r_end * r_end - min(r_end * 0.92, vh) ** 2))
        pill_w = max(2.0 * r_default, tw + 2.0 * (end_inset + 0.85))
        return {
            "shape": "pill",
            "x": cx - pill_w * 0.5,
            "y": cy - pill_h * 0.5,
            "w": pill_w,
            "h": pill_h,
            "rx": pill_h * 0.5,
            "r": pill_h * 0.5,
            "cx": cx,
            "cy": cy,
            "label": label,
            "font_pt": font_pt,
            "baseline_y": _centered_baseline_y(cy, label, font_pt),
        }

    r_final = max(r_default, r_need)
    return {
        "shape": "circle",
        "x": cx - r_final,
        "y": cy - r_final,
        "w": 2.0 * r_final,
        "h": 2.0 * r_final,
        "rx": r_final,
        "r": r_final,
        "cx": cx,
        "cy": cy,
        "label": label,
        "font_pt": font_pt,
        "baseline_y": _centered_baseline_y(cy, label, font_pt),
    }


def _text_callout_layout(item: Dict[str, Any], ix: float, iy: float, iw: float, ih: float) -> Dict[str, Any]:
    """Compute vertically centered baseline & container bounds for single/multiline `text_callout`."""
    raw = str(item["text"])
    lines = raw.split("\n")
    n_lines = max(1, len(lines))
    font_pt = float(item.get("font_pt", 7.0))
    fs = font_pt * 0.3528
    flags = [_text_script_flags(ln) for ln in lines]
    line_spacing = effective_line_spacing(raw, item.get("line_spacing"), default=1.15)
    line_step = font_pt * 25.4 / 72.0 * line_spacing
    top_asc = fs * (0.86 if flags[0][1] else 0.72)
    bot_desc = fs * (0.34 if flags[-1][0] else 0.22)
    block_h = (n_lines - 1) * line_step + top_asc + bot_desc
    cy = iy + ih * 0.5
    y0 = cy - ((n_lines - 1) * line_step) * 0.5 + (top_asc - bot_desc) * 0.5
    bg = item.get("bg_color")
    bdr = item.get("border_color")
    has_box = bool((bg and bg != "none") or (bdr and bdr != "none"))
    draw_h = max(ih, block_h + 1.2) if has_box else ih
    draw_y = cy - draw_h * 0.5 if has_box else iy
    return {
        "y0": y0,
        "draw_y": draw_y,
        "draw_h": draw_h,
        "font_pt": font_pt,
        "line_spacing": line_spacing,
        "n_lines": n_lines,
    }


def _format_atom_charge(charge: Any) -> str:
    if not isinstance(charge, int) or isinstance(charge, bool) or charge == 0:
        return ""
    sign = "⁺" if charge > 0 else "⁻"
    mag = abs(charge)
    return sign if mag == 1 else f"{str(mag).translate(_SUPERSCRIPT_DIGITS)}{sign}"


def _mol_atom_color(sym: str, params: Dict[str, Any], colors: Dict[str, str]) -> str:
    explicit = params.get("element_color_keys", {}) if isinstance(params.get("element_color_keys"), dict) else {}
    if sym in explicit and isinstance(explicit[sym], str):
        return colors.get(explicit[sym], explicit[sym])
    return ELEMENT_COLORS.get(sym, colors.get(params.get("color_key", "molecule_accent"), "#334155"))


def _ring_for_bond(i, j, neighbors):
    """Shortest cycle containing i-j, excluding that bond from the BFS."""
    from collections import deque
    queue, seen = deque([(i,)]), {i}
    while queue:
        chain = queue.popleft()
        for other in sorted(neighbors[chain[-1]] - seen):
            if other == j:
                if len(chain) > 1:
                    return (*chain, j)
                continue
            seen.add(other)
            queue.append((*chain, other))


def _molecule_shapes(params, colors, x, y, w, h, font_family=DEFAULT_FONT_FAMILY):
    graph = resolve_molecule_graph(params)
    atoms, bonds = graph["atoms"], graph["bonds"]
    wide = w > h * 1.25
    radius = min(w, h) * (0.38 if wide else 0.30)
    cy = y + h * (0.50 if wide else 0.52)
    pts = [(x + w / 2 + a["xy"][0] * radius, cy - a["xy"][1] * radius) for a in atoms]
    if params.get("rotate_deg"):
        a = math.radians(params["rotate_deg"])
        cx = x+w/2
        pts = [(cx+(u-cx)*math.cos(a)-(v-cy)*math.sin(a),
                cy+(u-cx)*math.sin(a)+(v-cy)*math.cos(a)) for u,v in pts]
    skeletal = params.get("display", "skeletal") == "skeletal"
    marked_atoms = {i for i in params.get("highlight_atoms", []) if type(i) is int}
    marked_bonds = {i for i in params.get("highlight_bonds", []) if type(i) is int}
    neighbors = [set() for _ in atoms]
    for bond in bonds:
        i, j = bond["i"], bond["j"]
        neighbors[i].add(j)
        neighbors[j].add(i)
    hidden_h = {i for i, a in enumerate(atoms) if skeletal and a["symbol"] == "H"
                and i not in marked_atoms and any(atoms[j]["symbol"] == "C" for j in neighbors[i])}
    lines, labels = [], []
    for index, bond in enumerate(bonds):
        i, j = bond["i"], bond["j"]
        if i in hidden_h or j in hidden_h:
            continue
        x1, y1 = pts[i]
        x2, y2 = pts[j]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if not length:
            continue
        nx, ny = -dy / length, dx / length
        sep = min(0.72, length * 0.17)
        order = bond["order"]
        ink = "#D97706" if index in marked_bonds else "#334155"
        width = min(0.56 if index in marked_bonds else 0.39, length * 0.11)
        ring = _ring_for_bond(i, j, neighbors) if order == 2 else None
        if ring:
            cx, cy_ring = (sum(pts[v][axis] for v in ring)/len(ring) for axis in (0, 1))
            off = math.copysign(sep, nx*(cx-x1) + ny*(cy_ring-y1))
            lines.extend([(x1, y1, x2, y2, ink, width),
                          (x1+nx*off+.16*dx, y1+ny*off+.16*dy,
                           x2+nx*off-.16*dx, y2+ny*off-.16*dy, ink, width)])
            continue
        for k in range(order):
            off = (k - (order - 1) / 2) * sep
            lines.append((x1 + nx * off, y1 + ny * off, x2 + nx * off, y2 + ny * off, ink, width))
    for i, (atom, (px, py)) in enumerate(zip(atoms, pts)):
        symbol = atom["symbol"]
        if i in hidden_h or (skeletal and symbol == "C" and i not in marked_atoms and not atom.get("charge") and neighbors[i] - hidden_h):
            continue
        highlighted = i in marked_atoms
        label = symbol + _format_atom_charge(atom.get("charge"))
        if skeletal and symbol == "C" and len(neighbors[i]) == 4 and neighbors[i] <= hidden_h:
            label = "CH₄"
        if skeletal and graph["source"] != "explicit_graph" and symbol == "O" and not atom.get("charge") and len(neighbors[i]) == 1:
            bond = next(b for b in bonds if i in (b["i"], b["j"]))
            if bond["order"] == 1 and atoms[next(iter(neighbors[i]))]["symbol"] == "C":
                label = "OH"
        limit = min((math.dist(pts[i], pts[j]) * 0.37 for j in neighbors[i] if pts[i] != pts[j]), default=math.inf)
        if skeletal and not highlighted:
            pad = min(1.18, radius * 0.27, limit)
        else:
            pad = min(2.0 if symbol != "H" else 1.5, max(0.85, radius * 0.28), limit)
        font = min(7.0, max(1.4, pad * 6.4))
        ink = "#D97706" if highlighted else ("#475569" if symbol == "H" else _mol_atom_color(symbol, params, colors))
        stroke = ink if highlighted or not skeletal else None
        fill = "#FFF7ED" if highlighted else "#FFFFFF"
        rx_pad, ry_pad = pad, pad
        if len(label) > 1:
            orig_font = font
            est_w = _estimate_mol_label_width_mm(label, font, font_family)
            fs = font * 0.3528
            has_sub, has_sup = _text_script_flags(label)
            vh = fs * (0.48 if (has_sup and not has_sub) else 0.52 if has_sub else 0.40)
            if stroke is not None:
                # Expand stroked atom circle when space along bonds permits so formal charges
                # (e.g. C⁻≡O⁺, N⁺, O⁻) sit strictly inside the outline without border slicing.
                r_fit = math.hypot(est_w * 0.5, fs * 0.58) + 0.42
                max_r = min(2.65, limit * 1.05) if math.isfinite(limit) else 2.65
                if r_fit > max_r and orig_font >= 6.0:
                    denom = max(1e-6, math.hypot(est_w * 0.5, fs * 0.58))
                    font = max(6.0, min(orig_font, round(font * max(0.5, max_r - 0.42) / denom, 2)))
                    est_w = _estimate_mol_label_width_mm(label, font, font_family)
                    fs = font * 0.3528
                    vh = fs * (0.48 if (has_sup and not has_sub) else 0.52 if has_sub else 0.40)
                    r_fit = math.hypot(est_w * 0.5, fs * 0.58) + 0.42
                if r_fit <= max_r:
                    pad = max(pad, r_fit)
                    rx_pad, ry_pad = pad, pad
                else:
                    # Compact stroked atom: size a single crisp stroked body (never paint an
                    # unstroked mask over the outline). Stay circular when a tighter circle
                    # clears neighboring atoms; otherwise widen into a horizontal stadium pill.
                    r_compact = math.hypot(est_w * 0.5, vh) + 0.25
                    max_r_compact = min(2.65, limit * 1.18) if math.isfinite(limit) else 2.65
                    if r_compact <= max_r_compact and est_w * 0.5 <= vh * 1.35:
                        pad = max(pad, r_compact)
                        rx_pad, ry_pad = pad, pad
                    else:
                        ry_pad = max(pad, vh + 0.42)
                        end_inset = ry_pad - math.sqrt(max(0.0, ry_pad * ry_pad - min(ry_pad * 0.92, vh) ** 2))
                        rx_pad = max(ry_pad, est_w * 0.5 + end_inset + 0.30)
                        pad = ry_pad
            else:
                # Skeletal white mask expands into a pill matching atom + charge width so
                # diagonal/horizontal bonds never slice through formal charges or CH₄/OH.
                max_rx = min(2.40, limit * 1.12) if math.isfinite(limit) else 2.40
                if est_w * 0.5 + 0.44 > max_rx and orig_font >= 6.0:
                    font = max(6.0, min(orig_font, round(font * max(0.5, max_rx - 0.44) / max(1e-6, est_w * 0.5), 2)))
                    est_w = _estimate_mol_label_width_mm(label, font, font_family)
                    fs = font * 0.3528
                rx_pad = max(pad, est_w * 0.5 + 0.48)
                ry_pad = max(pad, fs * 0.68 + 0.32)
        labels.append((symbol, label, px, py, pad, font, ink, fill, stroke, rx_pad, ry_pad))
    return lines, labels


def _append_svg_mol_atom_body(
    g: ET.Element,
    symbol: str,
    px: float,
    py: float,
    pad: float,
    fill: str,
    stroke: Optional[str],
    rx_pad: float,
    ry_pad: float,
    stroke_width_mm: str,
) -> None:
    """Append SVG backing body for one molecule atom.

    Stroked atoms (ball_stick or highlighted skeletal) ALWAYS render as a single
    stroked circle or stadium pill so no unstroked mask ever covers the outline.
    Unhighlighted skeletal atoms keep a white strokeless circle plus an expanded
    white bond-clearance pill mask when needed for charges / multi-char labels.
    """
    expanded = rx_pad > pad + 0.05 or ry_pad > pad + 0.05
    if stroke is not None:
        if expanded:
            rx_s = max(pad, rx_pad)
            ry_s = max(pad, ry_pad)
            corner_r = min(rx_s, ry_s)
            g.append(_el("rect", {
                "data-element": symbol,
                "x": f"{px - rx_s:.2f}",
                "y": f"{py - ry_s:.2f}",
                "width": f"{2.0 * rx_s:.2f}",
                "height": f"{2.0 * ry_s:.2f}",
                "rx": f"{corner_r:.2f}",
                "ry": f"{corner_r:.2f}",
                "fill": fill,
                "stroke": stroke,
                "stroke-width": stroke_width_mm,
            }))
        else:
            g.append(_el("circle", {
                "cx": f"{px:.2f}",
                "cy": f"{py:.2f}",
                "r": f"{pad:.2f}",
                "data-element": symbol,
                "fill": fill,
                "stroke": stroke,
                "stroke-width": stroke_width_mm,
            }))
        return

    g.append(_el("circle", {
        "cx": f"{px:.2f}",
        "cy": f"{py:.2f}",
        "r": f"{pad:.2f}",
        "data-element": symbol,
        "fill": fill,
        "stroke": "none",
        "stroke-width": "0",
    }))
    if expanded:
        corner_r = min(rx_pad, ry_pad)
        g.append(_el("rect", {
            "data-charge-mask": "true",
            "x": f"{px - rx_pad:.2f}",
            "y": f"{py - ry_pad:.2f}",
            "width": f"{2.0 * rx_pad:.2f}",
            "height": f"{2.0 * ry_pad:.2f}",
            "rx": f"{corner_r:.2f}",
            "ry": f"{corner_r:.2f}",
            "fill": fill,
            "stroke": "none",
        }))


def _ext_color_resolve(key: Optional[str], colors: Dict[str, str], default: str = "none") -> str:
    if not key or key == "none":
        return "none"
    if key == "ink":
        return "#1E293B"
    if key == "muted":
        return "#64748B"
    if key == "white":
        return "#FFFFFF"
    return colors.get(key, default)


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
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
    font_family: str = DEFAULT_FONT_FAMILY,
    placement_id: Optional[str] = None,
) -> None:
    ff = normalize_font_family(font_family)
    gen = node["generator"]
    p0 = node.get("params", {})
    if isinstance(gen, str) and gen.startswith("ext:"):
        from sci_fig.backends.extension_runner import run_extension_script

        ext_id = gen[4:]
        if not ext_map or ext_id not in ext_map:
            raise ValueError(f"EXT_UNKNOWN generator '{gen}' not found in extensions[]")
        ext_res = run_extension_script(
            ext_map[ext_id],
            p0,
            int(node.get("seed", 42)),
            colors,
            base_dir or Path("."),
            allow_extensions=allow_extensions,
            trust_mode=trust_mode,
            approval_registry_path=approval_registry_path,
        )
        prims = ext_res.get("svg_primitives") or []
        if not prims:
            raise ValueError(
                f"EXT_NO_2D_REPRESENTATION extension '{ext_id}' returned no svg_primitives for 2D/2.5D rendering"
            )
        s_ext = min(w, h)
        use_uniform = bool(ext_res.get("preserve_aspect", False)) and abs(w - h) > 1e-3
        ox_e = x + (w - s_ext) * 0.5 if use_uniform else x
        oy_e = y + (h - s_ext) * 0.5 if use_uniform else y
        ew = s_ext if use_uniform else w
        eh = s_ext if use_uniform else h
        for prm in prims:
            kind = str(prm["type"]).lower()
            fill_c = _ext_color_resolve(prm.get("fill_key"), colors, "none")
            stroke_c = _ext_color_resolve(prm.get("stroke_key"), colors, "none")
            sw_mm = float(prm.get("stroke_width_mm", 0.35))
            op = float(prm.get("opacity", 1.0))
            common = {"fill": fill_c}
            if stroke_c != "none":
                common["stroke"] = stroke_c
                common["stroke-width"] = f"{sw_mm:.3f}"
                common["stroke-linecap"] = "round"
                common["stroke-linejoin"] = "round"
            if op < 0.999:
                common["fill-opacity"] = f"{op:.3f}"
            if kind == "circle":
                g.append(_el("circle", {**common, "cx": f"{ox_e + float(prm['cx']) * ew:.3f}", "cy": f"{oy_e + float(prm['cy']) * eh:.3f}", "r": f"{float(prm['r']) * s_ext:.3f}"}))
            elif kind == "ellipse":
                g.append(_el("ellipse", {**common, "cx": f"{ox_e + float(prm['cx']) * ew:.3f}", "cy": f"{oy_e + float(prm['cy']) * eh:.3f}", "rx": f"{float(prm['rx']) * ew:.3f}", "ry": f"{float(prm['ry']) * eh:.3f}"}))
            elif kind == "rect":
                attrs = {**common, "x": f"{ox_e + float(prm['x']) * ew:.3f}", "y": f"{oy_e + float(prm['y']) * eh:.3f}", "width": f"{float(prm['w']) * ew:.3f}", "height": f"{float(prm['h']) * eh:.3f}"}
                if prm.get("rx"):
                    attrs["rx"] = f"{float(prm['rx']) * s_ext:.3f}"
                g.append(_el("rect", attrs))
            elif kind == "line":
                g.append(_el("line", {**common, "x1": f"{ox_e + float(prm['x1']) * ew:.3f}", "y1": f"{oy_e + float(prm['y1']) * eh:.3f}", "x2": f"{ox_e + float(prm['x2']) * ew:.3f}", "y2": f"{oy_e + float(prm['y2']) * eh:.3f}"}))
            elif kind in ("polygon", "polyline"):
                pts_str = " ".join(f"{ox_e + float(pt[0]) * ew:.3f},{oy_e + float(pt[1]) * eh:.3f}" for pt in prm["points"])
                g.append(_el(kind, {**common, "points": pts_str}))
            elif kind == "path":
                pts = prm.get("points") or []
                if len(pts) >= 2:
                    d_cmds = [f"M {ox_e + float(pts[0][0]) * ew:.3f} {oy_e + float(pts[0][1]) * eh:.3f}"]
                    for pt in pts[1:]:
                        d_cmds.append(f"L {ox_e + float(pt[0]) * ew:.3f} {oy_e + float(pt[1]) * eh:.3f}")
                    if prm.get("closed"):
                        d_cmds.append("Z")
                    g.append(_el("path", {**common, "d": " ".join(d_cmds)}))
        return

    assert_generator_valid(gen, p0)
    cx, cy, s = x + w * 0.5, y + h * 0.52, min(w, h)

    if gen == "schematic_scene":
        uid = repr((placement_id, node["object_id"])).encode().hex()
        _render_svg_schematic_scene(g, p0, x, y, w, h, font_family=ff, uid=uid)
        return

    if uses_diagram_shapes(gen, p0):
        for kind,coords,fill in diagram_shapes(node,colors,cx,cy,s,is_25d):
            attrs = {"fill":fill}
            if kind=="circle":
                attrs.update(cx=str(coords[0]),cy=str(coords[1]),r=str(coords[2]))
            else:
                attrs["points"]=" ".join(f"{u:.3f},{v:.3f}" for u,v in coords)
            g.append(_el(kind,attrs))
        return

    if gen == "beaker_liquid":
        c_liq = colors.get(p0.get("liquid_color_key", "precursor_liquid"), "#4C9BE8")
        bl = _beaker_2d_layout(p0, x, y, w, h, is_25d)
        bw, bh, bx, by, cx, s = bl["bw"], bl["bh"], bl["bx"], bl["by"], bl["cx"], bl["s"]
        pad = bl["pad_x"]
        if bl["has_liquid"]:
            ly, lb, men = bl["liq_top"], bl["inner_bottom"], bl["meniscus_ctrl"]
            d_liq = (
                f"M {bx+pad:.2f},{ly:.2f} Q {cx:.2f},{ly+men:.2f} {bx+bw-pad:.2f},{ly:.2f} "
                f"L {bx+bw-pad:.2f},{lb:.2f} L {bx+pad:.2f},{lb:.2f} Z"
            )
            g.append(_el("path", {"data-beaker-liquid": "1", "d": d_liq, "fill": c_liq, "fill-opacity": "0.72"}))
            if is_25d:
                g.append(_el("ellipse", {"cx": f"{cx:.2f}", "cy": f"{ly:.2f}", "rx": f"{bw*0.48:.2f}", "ry": f"{bl['surface_ry']:.2f}", "fill": _lighten_hex(c_liq, 0.35), "fill-opacity": "0.85", "stroke": _darken_hex(c_liq, 0.78), "stroke-width": "0.28"}))
        g.append(_el("rect", {"x": f"{bx:.2f}", "y": f"{by:.2f}", "width": f"{bw:.2f}", "height": f"{bh:.2f}", "rx": "1.6", "fill": "#E8F4FD", "fill-opacity": "0.22", "stroke": "#334155", "stroke-width": "0.65"}))
        if is_25d:
            g.append(_el("ellipse", {"cx": f"{cx:.2f}", "cy": f"{by:.2f}", "rx": f"{bw*0.50:.2f}", "ry": f"{s*0.048:.2f}", "fill": "#F0F9FF", "fill-opacity": "0.35", "stroke": "#334155", "stroke-width": "0.45"}))
        stb = bl["stir"]
        bar_rx = min(0.9, stb["h"] * 0.5)
        g.append(_el("rect", {"x": f"{stb['x']:.2f}", "y": f"{stb['y']:.2f}", "width": f"{stb['w']:.2f}", "height": f"{stb['h']:.2f}", "rx": f"{bar_rx:.2f}", "fill": "#F8FAFC", "stroke": "#64748B", "stroke-width": "0.3"}))

    elif gen == "core_shell_cutaway":
        c_core = colors.get(p0.get("core_color_key", "core_material"), "#C95B3C")
        c_shell = colors.get(p0.get("shell_color_key", "carbon_shell"), "#3D5A80")
        cg = _core_shell_2d_radii(p0, s * 0.36)
        if cg["coating_r"] > 0.0:
            g.append(_el("circle", {"data-core-shell": "coating", "cx": f"{cx:.2f}", "cy": f"{cy:.2f}", "r": f"{cg['coating_r']:.2f}", "fill": "#A7D3F5", "fill-opacity": "0.45", "stroke": "#3B82F6", "stroke-width": "0.45"}))
        if cg["shell_r"] > 0.0:
            g.append(_el("circle", {"data-core-shell": "shell", "cx": f"{cx:.2f}", "cy": f"{cy:.2f}", "r": f"{cg['shell_r']:.2f}", "fill": c_shell, "stroke": "#1E293B", "stroke-width": "0.5"}))
        g.append(_el("circle", {"data-core-shell": "core", "cx": f"{cx:.2f}", "cy": f"{cy:.2f}", "r": f"{cg['core_r']:.2f}", "fill": c_core, "stroke": "#7F1D1D", "stroke-width": "0.45"}))
        if is_25d:
            rmax = cg["rmax"]
            g.append(_el("ellipse", {"cx": f"{cx - rmax*0.20:.2f}", "cy": f"{cy - rmax*0.24:.2f}", "rx": f"{rmax*0.22:.2f}", "ry": f"{rmax*0.12:.2f}", "fill": "#FFFFFF", "fill-opacity": "0.30"}))
            if bool(p0.get("cut_octant", True)):
                g.append(_el("path", {"data-cutaway": node["object_id"], "d": f"M {cx:.2f},{cy - cg['shell_outer_r']:.2f} L {cx:.2f},{cy:.2f} L {cx + cg['shell_outer_r']:.2f},{cy:.2f}", "fill": "none", "stroke": "#F8FAFC", "stroke-width": "0.45", "stroke-opacity": "0.85"}))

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
        # Cap the 2D wave amplitude inside the panel so extreme valid amplitudes never draw outside.
        wave_amp_px = min(amp * s * 0.45, 0.10 * s)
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
                wave = math.sin(t * 2.4 * math.pi + li * 0.9) * wave_amp_px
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
        slab = layout["slab"]
        slab_sw = layout["slab_stroke"]
        if slab is not None:
            if is_25d:
                for face_key, fill_hex in (
                    ("right", _darken_hex(base_col, 0.82)),
                    ("front", _darken_hex(base_col, 0.65)),
                    ("top", _lighten_hex(base_col, 0.18)),
                ):
                    pts = " ".join(f"{px:.2f},{py:.2f}" for px, py in slab[face_key])
                    g.append(_el("polygon", {"data-slab": face_key, "points": pts, "fill": fill_hex, "stroke": "#1E293B", "stroke-width": f"{slab_sw:.3f}"}))
            else:
                bx, by, bw, bh = slab["bbox"]
                g.append(_el("rect", {"data-slab": "top", "x": f"{bx:.2f}", "y": f"{by:.2f}", "width": f"{bw:.2f}", "height": f"{bh:.2f}", "rx": "0.8", "fill": base_col, "stroke": "#1E293B", "stroke-width": f"{slab_sw:.3f}"}))
        pr = layout["pr"]
        rh = layout["rod_h"]
        shape = layout["shape"]
        sw = layout["stroke"]
        rsw = layout["rect_stroke"]
        csw = layout["cap_stroke"]
        dark = _darken_hex(col, 0.65)
        # Use 4-decimal mm precision for every particle coordinate/size so even a spacing-boundary
        # layout (e.g. spacing=0.1, radius=0.05) serializes without rounding-induced overlap.
        fnum = lambda v: f"{v:.4f}"
        fsw = lambda v: f"{v:.4f}"
        cap_outer = layout["cap_px"]
        for it in layout["items"]:
            px = it["px"]
            rb = it["row_base_y"]
            if shape in ("cylinder", "nanorod"):
                # Stroke is painted inside the [2*pr x rod_h] physical envelope.
                g.append(_el("rect", {"data-particle": "1", "x": fnum(px - pr + rsw * 0.5), "y": fnum(rb - rh + rsw * 0.5), "width": fnum(pr * 2 - rsw), "height": fnum(rh - rsw), "rx": ("0.4" if pr >= 0.05 else fnum(min(0.4, pr * 0.4))), "fill": col, "stroke": dark, "stroke-width": fsw(rsw)}))
                if is_25d:
                    eryth = max(1e-6, cap_outer - csw * 0.5)
                    g.append(_el("ellipse", {"data-particle-cap": "1", "cx": fnum(px), "cy": fnum(rb - rh), "rx": fnum(pr - csw * 0.5), "ry": fnum(eryth), "fill": _lighten_hex(col, 0.30), "stroke": dark, "stroke-width": fsw(csw)}))
            elif shape == "cube":
                side = 1.8 * pr
                g.append(_el("rect", {"data-particle": "1", "x": fnum(px - 0.9 * pr + rsw * 0.5), "y": fnum(rb - side + rsw * 0.5), "width": fnum(side - rsw), "height": fnum(side - rsw), "fill": col, "stroke": dark, "stroke-width": fsw(rsw)}))
            else:
                # Outer painted radius = (pr - sw/2) + sw/2 = pr exactly.
                g.append(_el("circle", {"data-particle": "1", "cx": fnum(px), "cy": fnum(it["py"]), "r": fnum(pr - sw * 0.5), "fill": col, "stroke": dark, "stroke-width": fsw(sw)}))
                if is_25d:
                    g.append(_el("circle", {"cx": fnum(px - pr * 0.28), "cy": fnum(it["py"] - pr * 0.28), "r": fnum(pr * 0.30), "fill": "#FFFFFF", "fill-opacity": "0.45"}))

    elif gen == "membrane_bilayer":
        layout = _membrane_2d_layout(p0, x, y, w, h)
        n_lipids = layout["n_lipids"]
        head_col = colors.get(p0.get("head_color_key", "membrane_head"), "#E6A8C8")
        tail_col = colors.get(p0.get("tail_color_key", "membrane_tail"), "#B7798B")
        hr = layout["head_fill_r"]
        h_sw = layout["head_stroke"]
        sw = layout["tail_stroke"]
        mid = layout["mid_y"]
        organic = bool(p0.get("organic_style", False))
        undul_px = float(p0.get("undulation", 0.12 if organic else 0.0)) * layout["scale"] if organic else 0.0
        for i in range(n_lipids):
            hx = layout["centers"][i]
            dy_wave = undul_px * math.sin(math.pi * (i / float(max(1, n_lipids - 1)) * 2.0 - 1.0)) if organic else 0.0
            for leaflet_sgn, (hy, y_from, y_end) in (
                (1.0, (layout["y_top"] + dy_wave, layout["y_tail_top"] + dy_wave, layout["y_tail_top_end"] + dy_wave)),
                (-1.0, (layout["y_bot"] + dy_wave, layout["y_tail_bot"] + dy_wave, layout["y_tail_bot_end"] + dy_wave)),
            ):
                for t_idx, off in enumerate(layout["tail_offsets"]):
                    if not organic:
                        g.append(
                            _el(
                                "line",
                                {
                                    "data-membrane-tail": "1",
                                    "x1": f"{hx + off:.4f}",
                                    "y1": f"{y_from:.4f}",
                                    "x2": f"{hx + off:.4f}",
                                    "y2": f"{y_end:.4f}",
                                    "stroke": tail_col,
                                    "stroke-width": f"{sw:.4f}",
                                    "stroke-linecap": "round",
                                },
                            )
                        )
                    else:
                        tx = hx + off
                        wiggle = abs(off) * 0.45 * (1.0 if (t_idx == 0) else -1.0) * leaflet_sgn
                        ym1 = y_from + (y_end - y_from) * 0.35
                        ym2 = y_from + (y_end - y_from) * 0.72
                        d_tail = f"M {tx:.4f} {y_from:.4f} C {tx + wiggle:.4f} {ym1:.4f}, {tx - wiggle:.4f} {ym2:.4f}, {tx:.4f} {y_end:.4f}"
                        g.append(
                            _el(
                                "path",
                                {
                                    "data-membrane-tail": "1",
                                    "d": d_tail,
                                    "fill": "none",
                                    "stroke": tail_col,
                                    "stroke-width": f"{sw:.4f}",
                                    "stroke-linecap": "round",
                                },
                            )
                        )
                g.append(
                    _el(
                        "circle",
                        {
                            "data-membrane-head": "1",
                            "cx": f"{hx:.4f}",
                            "cy": f"{hy:.4f}",
                            "r": f"{hr:.4f}",
                            "fill": head_col,
                            "stroke": _darken_hex(head_col, 0.45),
                            "stroke-width": f"{h_sw:.4f}",
                        },
                    )
                )
                if is_25d:
                    hor = layout["head_outer_r"]
                    g.append(_el("circle", {"cx": f"{hx - hor * 0.28:.2f}", "cy": f"{hy - hor * 0.28:.2f}", "r": f"{hor * 0.30:.2f}", "fill": "#FFFFFF", "fill-opacity": "0.40"}))

    elif gen == "molecule_2d":
        # Legacy Figure IR omitted display and used labelled atom circles.
        segments, atoms = _molecule_shapes({"display": "ball_stick", **p0}, colors, x, y, w, h, font_family=ff)
        for x1, y1, x2, y2, ink, width in segments:
            g.append(_el("line", {"x1": f"{x1:.2f}", "y1": f"{y1:.2f}", "x2": f"{x2:.2f}",
                                  "y2": f"{y2:.2f}", "stroke": ink, "stroke-width": f"{width:.2f}",
                                  "stroke-linecap": "round"}))
        for symbol, label, px, py, pad, font, ink, fill, stroke, rx_pad, ry_pad in atoms:
            _append_svg_mol_atom_body(g, symbol, px, py, pad, fill, stroke, rx_pad, ry_pad, "0.32")
            ty = _centered_baseline_y(py, label, font)
            if "display" not in p0 and label == symbol:
                text = _el("text", {"x": f"{px:.2f}", "y": f"{py + font*.12:.2f}", "font-family": ff,
                                    "font-size": f"{font*.3528:.2f}", "font-weight": "bold",
                                    "fill": ink, "text-anchor": "middle"})
                text.text = symbol
                g.append(text)
            else:
                append_svg_rich_text(g, px, ty, label, font, [], fill=ink, weight="bold", font_family=ff)

    elif gen == "crystal_cif":
        proj = _extract_cif_2d_projection(node, camera, colors, evidence_map, entity_map, base_dir)
        for u1, v1, u2, v2 in proj["cell_edges"]:
            g.append(_el("line", {"x1": f"{x+u1*w:.2f}", "y1": f"{y+v1*h:.2f}", "x2": f"{x+u2*w:.2f}", "y2": f"{y+v2*h:.2f}", "stroke": "#475569", "stroke-width": "0.35", "stroke-dasharray": "1.1,0.7"}))
        for _, u1, v1, u2, v2 in proj["bonds"]:
            g.append(_el("line", {"x1": f"{x+u1*w:.2f}", "y1": f"{y+v1*h:.2f}", "x2": f"{x+u2*w:.2f}", "y2": f"{y+v2*h:.2f}", "stroke": "#94A3B8", "stroke-width": "0.42"}))
        for a in proj["atoms"]:
            ar = max(0.05, a["r_uv"] * s)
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

    elif gen == "band_alignment":
        render_svg_band_alignment(g, p0, colors, x, y, w, h, font_family=ff, uid=f"ba_{node['object_id']}")

    elif gen == "energy_profile":
        render_svg_energy_profile(g, p0, colors, x, y, w, h, font_family=ff, uid=f"ep_{node['object_id']}")

    elif gen == "catalytic_cycle":
        render_svg_catalytic_cycle(g, p0, colors, x, y, w, h, font_family=ff, uid=f"cc_{node['object_id']}")

    else:
        raise ValueError(f"Unsupported 2D/2.5D vector generator: {gen}")


def _schematic_item_box(item: Dict[str, Any], x: float, y: float, w: float, h: float):
    ix = float(item.get("x", 0.05)); iy = float(item.get("y", 0.05))
    iw = float(item.get("w", 0.9))
    ih = float(item.get("h", 0.9 if (item["kind"] in COMPOSITE_ITEM_PARAMETERS or item["kind"] in EDITORIAL_ITEM_PARAMETERS) else 0.18))
    return (x + ix * w, y + iy * h, iw * w, ih * h)


@dataclass(frozen=True)
class _LinearGradient:
    stops: tuple[tuple[float, str], ...]
    vertical: bool = False
    alphas: tuple[float, ...] | None = None


@dataclass(frozen=True)
class _RadialGradient:
    """Native radial gradient shared by SVG and DrawingML writers.

    Coordinates are normalized in the painted shape.  ``fx``/``fy`` describe
    the highlight position while ``cx``/``cy`` and ``r`` describe the radial
    extent.  Keeping this as a value object means the PPTX path remains fully
    editable and never falls back to a bitmap.
    """
    stops: tuple[tuple[float, str], ...]
    fx: float = 0.32
    fy: float = 0.28
    cx: float = 0.5
    cy: float = 0.5
    r: float = 0.55
    alphas: tuple[float, ...] | None = None


@dataclass(frozen=True)
class _VectorPart:
    name: str
    geometry: tuple[tuple[float, ...], ...]
    fill: str | _LinearGradient | _RadialGradient | None
    stroke: str | None
    width: float  # mm, also the SVG user unit
    alpha: float
    closed: bool = False
    ellipse: bool = False
    dashed: bool = False


class _CompositeArtwork:
    """Store physical geometry once for the two native vector writers."""

    def __init__(self, box, shading="gradient"):
        self.x, self.y, self.w, self.h = box
        self.shading = shading
        self.parts = []

    def paint(self, color, end=None, *, vertical=False):
        if self.shading == "flat":
            return color
        end = end or color
        return _LinearGradient((
            (0.0, _lighten_hex(color, .22)),
            (0.52, color),
            (1.0, _darken_hex(end, .88)),
        ), vertical)

    def radial(self, color, end=None, *, fx=.32, fy=.28, cx=.5, cy=.5, r=.55, alphas=None):
        end = end or color
        return _RadialGradient((
            (0.0, _lighten_hex(color, .45)),
            (0.52, color),
            (1.0, _darken_hex(end, .78)),
        ), fx=fx, fy=fy, cx=cx, cy=cy, r=r, alphas=alphas)

    def _map(self, command):
        return tuple((self.x + v * self.w) if i % 2 == 0 else (self.y + v * self.h)
                     for i, v in enumerate(command))

    def path(self, name, *commands, fill=None, stroke=None, width=.24, alpha=1., closed=False, dashed=False):
        self.parts.append(_VectorPart(name, tuple(map(self._map, commands)), fill, stroke, width, alpha, closed, False, dashed))

    def path_mm(self, name, *commands, fill=None, stroke=None, width=.24, alpha=1., closed=False, dashed=False):
        self.parts.append(_VectorPart(name, tuple(commands), fill, stroke, width, alpha, closed, False, dashed))

    def polygon(self, name, *points, **style):
        self.path(name, *points, closed=True, **style)

    def polygon_mm(self, name, *points, **style):
        self.path_mm(name, *points, closed=True, **style)

    def rect(self, name, left, top, right, bottom, **style):
        self.polygon(name, (left, top), (right, top), (right, bottom), (left, bottom), **style)

    def round_rect_mm(self, name, x0, y0, x1, y1, r_mm=1.2, **style):
        r = max(0.0, min(r_mm, (x1 - x0) * 0.45, (y1 - y0) * 0.45))
        if r < 0.05:
            self.polygon_mm(name, (x0, y0), (x1, y0), (x1, y1), (x0, y1), **style)
            return
        k = 0.55228475 * r
        self.path_mm(
            name,
            (x0 + r, y0),
            (x1 - r, y0),
            (x1 - r + k, y0, x1, y0 + r - k, x1, y0 + r),
            (x1, y1 - r),
            (x1, y1 - r + k, x1 - r + k, y1, x1 - r, y1),
            (x0 + r, y1),
            (x0 + r - k, y1, x0, y1 - r + k, x0, y1 - r),
            (x0, y0 + r),
            (x0, y0 + r - k, x0 + r - k, y0, x0 + r, y0),
            closed=True,
            **style,
        )

    def oval(self, name, cx, cy, rx, ry, fill, stroke=None, *, width=.22, alpha=1.):
        self.parts.append(_VectorPart(name, (self._map((cx, cy)), (rx * self.w, ry * self.h)),
                                      fill, stroke, width, alpha, False, True, False))

    def circle_mm(self, name, cx_mm, cy_mm, r_mm, fill, stroke=None, *, width=.22, alpha=1.):
        self.parts.append(_VectorPart(name, ((cx_mm, cy_mm), (r_mm, r_mm)),
                                      fill, stroke, width, alpha, False, True, False))

    def rotated_oval_mm(self, name, cx_mm, cy_mm, rx_mm, ry_mm, angle_rad, fill, stroke=None, *, width=.20, alpha=1.):
        ca, sa = math.cos(angle_rad), math.sin(angle_rad)
        k = 0.55228475
        def pt(lx, ly):
            return (cx_mm + lx * ca - ly * sa, cy_mm + lx * sa + ly * ca)
        p0, p1, p2, p3 = pt(rx_mm, 0), pt(0, ry_mm), pt(-rx_mm, 0), pt(0, -ry_mm)
        c01a, c01b = pt(rx_mm, ry_mm * k), pt(rx_mm * k, ry_mm)
        c12a, c12b = pt(-rx_mm * k, ry_mm), pt(-rx_mm, ry_mm * k)
        c23a, c23b = pt(-rx_mm, -ry_mm * k), pt(-rx_mm * k, -ry_mm)
        c30a, c30b = pt(rx_mm * k, -ry_mm), pt(rx_mm, -ry_mm * k)
        self.path_mm(
            name, p0, (*c01a, *c01b, *p1), (*c12a, *c12b, *p2), (*c23a, *c23b, *p3), (*c30a, *c30b, *p0),
            fill=fill, stroke=stroke, width=width, alpha=alpha, closed=True,
        )


def _furnace_parts(art, item, color, end, accent):
    edge = _darken_hex(color, .70)
    glass = _lighten_hex(end, .80)
    art.rect("foot_left", .24, .73, .36, .84, fill=edge)
    art.rect("foot_right", .64, .73, .76, .84, fill=edge)
    art.path("housing", (.26, .17), (.74, .17), (.82, .17, .85, .22, .85, .30),
             (.85, .67), (.85, .75, .81, .79, .74, .79), (.26, .79),
             (.19, .79, .15, .75, .15, .67), (.15, .30), (.15, .22, .19, .17, .26, .17),
             fill=art.paint(color, end), stroke=edge, width=.24, closed=True)
    art.rect("cutaway_seat", .27, .28, .73, .66, fill=_darken_hex(color, .78))
    art.rect("quartz_tube", .065, .38, .935, .60, fill=art.paint(glass, _lighten_hex(glass, .65), vertical=True),
             stroke=_darken_hex(glass, .78), width=.20)
    coils = item.get("coils", 7)
    for i in range(coils):
        px = .32 + .36 * (i + .5) / coils
        art.path(f"heating_coil_{i}", (px - .01, .32), (px + .022, .37, px + .022, .60, px - .01, .64),
                 stroke=accent, width=.32)
    art.polygon("sample_boat", (.40, .52), (.59, .52), (.55, .575), (.44, .575),
                fill=_lighten_hex(accent, .48), stroke=_darken_hex(accent, .64), width=.19)
    for i in range(6):
        art.oval(f"sample_grain_{i}", .435 + i * .024, .512 - (i % 2) * .02, .012, .018,
                 art.paint(accent), width=.16)
    for side, px in (("inlet", .065), ("outlet", .935)):
        art.oval(side + "_flange", px, .49, .032, .146, art.paint(color, vertical=True), edge)
        art.oval(side + "_bore", px, .49, .016, .092, glass, edge, width=.16)
    art.path("tube_highlight", (.11, .404), (.89, .404), stroke="#FFFFFF", width=.26, alpha=.72)
    art.path("housing_highlight", (.25, .22), (.75, .22), stroke="#FFFFFF", width=.24, alpha=.50)


def _cell_parts(art, item, color, end, accent):
    edge = _darken_hex(color, .65)
    liquid = item.get("liquid_color", "#85BDCF")
    glass = _lighten_hex(liquid, .78)
    art.path("glass_wall", (.14, .25), (.21, .83), (.22, .89, .29, .91, .36, .91),
             (.64, .91), (.71, .91, .78, .89, .79, .83), (.86, .25),
             fill=art.paint(glass, _lighten_hex(end, .83)), stroke=edge, alpha=.66, closed=True)
    fraction = item.get("liquid_fill", .62)
    if fraction > 0:
        surface = .876 - .576 * fraction
        left = .31 - .135 * fraction
        curve = min(.042, (.88 - surface) * .48)
        art.path("electrolyte", (left, surface), (.32, surface + curve, .68, surface + curve, 1 - left, surface),
                 (.70, .879), (.68, .885, .66, .888, .63, .888), (.37, .888),
                 (.34, .888, .32, .885, .30, .879),
                 fill=art.paint(liquid, _lighten_hex(liquid, .26), vertical=True), alpha=.84, closed=True)
        art.path("meniscus", (left, surface),
                 (.32, surface + curve, .68, surface + curve, 1 - left, surface),
                 stroke=_darken_hex(liquid, .77), width=.28)
    for side, px, tint, direction in (("left", .34, color, -1), ("right", .66, end, 1)):
        art.path(side + "_lead", (px + direction * .15, .09), (px + direction * .045, .09),
                 (px, .09, px, .13, px, .19), (px, .36), stroke=edge, width=.30)
        art.oval(side + "_terminal", px + direction * .15, .09, .019, .024, art.paint(accent), edge, width=.18)
        art.rect(side + "_electrode", px - .052, .34, px + .052, .76, fill=art.paint(tint), stroke=edge, width=.22)
        art.path(side + "_electrode_highlight", (px - .025, .38), (px - .025, .71),
                 stroke="#FFFFFF", width=.22, alpha=.62)
    if item.get("bubbles") and fraction >= .34:
        for i, (px, depth, r) in enumerate(((.43, .42, .015), (.46, .64, .013), (.59, .50, .017), (.56, .76, .011))):
            py = surface + (.84 - surface) * depth
            art.oval(f"gas_bubble_{i}", px, py, r, r * 1.13, art.paint("#EDF8FA", liquid),
                     _darken_hex(liquid, .78), width=.17)
    art.path("glass_rim", (.14, .25), (.24, .20, .76, .20, .86, .25),
             (.76, .29, .24, .29, .14, .25), stroke=edge, width=.29)
    art.path("glass_highlight", (.19, .31), (.24, .71), stroke="#FFFFFF", width=.40, alpha=.79)


def _device_parts(art, item, color, end, accent):
    edge = _darken_hex(color, .61)
    layers = item.get("layers", 4)
    thickness = .53 / layers
    for index in reversed(range(layers)):
        y = .29 + thickness * index
        tint = (color, end, _lighten_hex(color, .23), _lighten_hex(end, .36))[index % 4]
        art.polygon(f"layer_{index}_front", (.13, y), (.69, y + .09), (.69, y + .09 + thickness),
                    (.13, y + thickness), fill=art.paint(tint, vertical=True), stroke=edge, width=.17)
        art.polygon(f"layer_{index}_side", (.69, y + .09), (.9, y - .075),
                    (.9, y - .075 + thickness), (.69, y + .09 + thickness),
                    fill=art.paint(_darken_hex(tint, .79), vertical=True), stroke=edge, width=.17)
    art.polygon("device_top", (.13, .29), (.34, .125), (.90, .215), (.69, .38),
                fill=art.paint(_lighten_hex(color, .48), _lighten_hex(end, .48)), stroke=edge)
    for i in range(4):
        offset = i * .10
        art.path(f"contact_trace_{i}", (.32 + offset, .20 + i * .016), (.41 + offset, .215 + i * .016),
                 (.36 + offset, .26 + i * .016), stroke=_darken_hex(accent, .77), width=.28)
        art.oval(f"contact_pad_{i}", .36 + offset, .26 + i * .016, .023, .017,
                 art.paint(accent), _darken_hex(accent, .72), width=.16)
    art.path("device_top_edge", (.17, .284), (.68, .366), stroke="#FFFFFF", width=.22, alpha=.72)


def _membrane_parts(art, item, color, end, accent):
    edge = _darken_hex(color, .60)
    front = .59
    art.polygon("support_front", (.09, front), (.73, front), (.73, .82), (.09, .82),
                fill=art.paint(color, end, vertical=True), stroke=edge)
    art.polygon("support_side", (.73, front), (.92, .30), (.92, .53), (.73, .82),
                fill=art.paint(_darken_hex(color, .79), _darken_hex(end, .81)), stroke=edge)
    art.polygon("selective_face", (.09, front), (.28, .30), (.92, .30), (.73, front),
                fill=art.paint(_lighten_hex(color, .29), _lighten_hex(end, .27)), stroke=edge)
    nr, nc = item.get("pore_rows", 3), item.get("pore_cols", 7)
    rx = .18 / nc
    ry = min(.038, .082 / nr)
    for row in range(nr):
        depth = (row + .6) / (nr + .2)
        for col in range(nc):
            px = .09 + .19 * depth + .64 * (col + .5) / nc
            py = front - .29 * depth
            art.oval(f"pore_mouth_{row}_{col}", px, py, rx, ry,
                     art.paint(edge, _darken_hex(end, .58), vertical=True), edge, width=.14)
            art.path(f"pore_lip_{row}_{col}", (px - rx * .62, py + ry * .50),
                     (px, py + ry * .91, px + rx * .45, py + ry * .65, px + rx * .62, py + ry * .50),
                     stroke="#FFFFFF", width=.13, alpha=.67)
    for col in range(nc):
        px = .09 + .64 * (col + .5) / nc
        art.path(f"open_channel_{col}", (px, .62), (px + rx, .68, px - rx, .73, px + rx * .55, .80),
                 stroke=_lighten_hex(end if col % 2 else accent, .67), width=.35, alpha=.93)
    art.path("selective_edge", (.09, front), (.73, front), (.92, .30),
             stroke=_lighten_hex(color, .64), width=.32)


def _particle_parts(art, item, color, end, accent):
    # A three-quarter section leaves a genuine transparent quadrant.
    cx, cy = .49, .50
    r = .385
    inner = r * (1 - item.get("shell_fraction", .28))

    def section(name, radius, fill, stroke, dx=0., dy=0.):
        gx, gy = cx + dx, cy + dy
        k = .55228475 * radius
        art.path(name, (gx + radius, gy),
                 (gx + radius, gy - k, gx + k, gy - radius, gx, gy - radius),
                 (gx - k, gy - radius, gx - radius, gy - k, gx - radius, gy),
                 (gx - radius, gy + k, gx - k, gy + radius, gx, gy + radius),
                 (gx, gy), fill=fill, stroke=stroke, closed=True)

    edge = _darken_hex(color, .62)
    section("shell_depth", r, _darken_hex(end, .70), edge, .052, .046)
    section("shell_section", r, art.paint(color, end), edge)
    section("core_section", inner, art.paint(_lighten_hex(accent, .53), accent), _darken_hex(accent, .72))
    for i in range(10):
        angle = math.radians(-24 - i * 25)
        distance = inner + (r - inner) * (.52 + .13 * (i % 2))
        art.oval(f"shell_domain_{i}", cx + distance * math.cos(angle), cy + distance * math.sin(angle),
                 .013, .013, _lighten_hex(color, .75), alpha=.73)
    art.path("core_highlight", (cx - inner * .68, cy - inner * .27),
             (cx - inner * .52, cy - inner * .61, cx - inner * .22, cy - inner * .76, cx + inner * .17, cy - inner * .68),
             stroke="#FFFFFF", width=.32, alpha=.73)


def _chip_parts(art, item, color, end, accent):
    edge = _darken_hex(color, .61)
    art.polygon("chip_edge", (.075, .19), (.925, .19), (.925, .83), (.88, .90), (.12, .90), (.075, .83),
                fill=art.paint(color, end, vertical=True), stroke=edge)
    art.polygon("chip_face", (.12, .12), (.88, .12), (.925, .19), (.925, .75), (.88, .82), (.12, .82), (.075, .75), (.075, .19),
                fill=art.paint(_lighten_hex(color, .81), _lighten_hex(end, .84)), stroke=edge)
    left, right = .37, .79
    turns = item.get("mixing_turns", 3)
    commands = [(.29, .45), (left, .45)]
    step = (right - left) / (2 * turns)
    for j in range(turns):
        x0 = left + 2 * j * step
        commands.extend(((x0 + step * .42, .45, x0 + step * .42, .26, x0 + step, .26),
                         (x0 + step * 1.58, .26, x0 + step * 1.58, .64, x0 + step * 2, .45)))
    commands.append((.85, .45))
    channel = min(.97, art.w * step * .25, art.h * .065)
    art.path("mixing_channel_wall", *commands, stroke=edge, width=channel * 1.65)
    art.path("mixing_channel", *commands, stroke=_lighten_hex(end, .25), width=channel)
    for side, py, tint in (("upper", .29, color), ("lower", .62, accent)):
        art.path(side + "_feed", (.15, py), (.25, py, .232, .45, .29, .45),
                 stroke=tint, width=channel)
        art.oval(side + "_inlet", .15, py, .030, .050, art.paint(tint, vertical=True), edge)
    art.oval("outlet", .85, .45, .027, .047, art.paint(end, vertical=True), edge)
    for index, px in enumerate((.15, .85)):
        art.oval(f"alignment_fiducial_{index}", px, .73, .017, .026, None, edge, width=.19)
    art.path("chip_highlight", (.145, .152), (.85, .152), stroke="#FFFFFF", width=.27, alpha=.80)


_COMPOSITE_GEOMETRY = {
    "tube_furnace_2d": (2.35, _furnace_parts),
    "electrochemical_cell_2d": (1.17, _cell_parts),
    "layered_device_2d": (1.57, _device_parts),
    "porous_membrane_2d": (1.85, _membrane_parts),
    "core_shell_cutaway_2d": (1.0, _particle_parts),
    "microfluidic_chip_2d": (1.85, _chip_parts),
}


def _composite_parts(item, box):
    x, y, w, h = box
    ratio, build = _COMPOSITE_GEOMETRY[item["kind"]]
    art_h = h - min(4.2, h * .23) if item.get("label") else h
    fit_w = min(w, art_h * ratio)
    fit_h = fit_w / ratio
    art = _CompositeArtwork((x + (w - fit_w) / 2, y + (art_h - fit_h) / 2, fit_w, fit_h),
                            item.get("shading", "gradient"))
    color = item.get("color", "#376D86")
    build(art, item, color, item.get("end_color", color), item.get("accent_color", "#BA704A"))
    return art.parts


def _stage_track(stage, x, y, w, h):
    u, v, width, height = stage["track"]
    art = _CompositeArtwork((x + u * w, y + v * h, width * w, height * h))
    start, center, end = stage["colors"]
    cap = min(.13, art.h / art.w * .75)
    left = cap if stage["first"] else 0.
    right = 1. - cap if stage["last"] else 1.
    # Adjacent fills overlap by a small physical amount to avoid antialiasing seams.
    join = 0.08 / art.w if not stage["last"] else 0.
    stops = ((0., start), (.5, center), (right / (1 + join), end))
    if join or right < 1.:
        stops += ((1., end),)
    body = [(left, 0.), (right, 0.)]
    if not stage["last"]:
        body.extend(((1. + join, 0.), (1. + join, 1.)))
    elif stage["arrow"]:
        body.extend(((1., .5), (right, 1.)))
    else:
        body.append((1., 0., 1., 1., right, 1.))
    body.append((left, 1.))
    if stage["first"]:
        body.append((0., 1., 0., 0., left, 0.))
    art.polygon("conduit", *body, fill=_LinearGradient(stops))
    art.path("conduit_highlight", (left, .26), (right, .26),
             stroke="#FFFFFF", width=min(.32, art.h * .16), alpha=.46)
    return art.parts, v


def _svg_vector_parts(parent, parts, kind, uid):
    group = ET.SubElement(parent, "g", {"data-kind": kind})
    defs = ET.SubElement(group, "defs") if any(isinstance(part.fill, (_LinearGradient, _RadialGradient)) for part in parts) else None
    for index, part in enumerate(parts):
        fill = part.fill
        if isinstance(fill, (_LinearGradient, _RadialGradient)):
            gid = f"ink_{uid}_{index}"
            if isinstance(fill, _RadialGradient):
                attrs = {k: f"{getattr(fill, k):.4f}" for k in ("cx", "cy", "r", "fx", "fy")}
                gradient = ET.SubElement(defs, "radialGradient", dict(attrs, id=gid))
            else:
                gradient = ET.SubElement(defs, "linearGradient", {
                    "id": gid, "x1": "0%", "y1": "0%", "x2": "0%" if fill.vertical else "100%",
                    "y2": "100%" if fill.vertical else "0%",
                })
            for stop_index, (offset, tint) in enumerate(fill.stops):
                attrs = {"offset": f"{offset:.6f}", "stop-color": tint}
                if fill.alphas is not None and stop_index < len(fill.alphas):
                    attrs["stop-opacity"] = f"{fill.alphas[stop_index]:.4f}"
                ET.SubElement(gradient, "stop", attrs)
            fill = f"url(#{gid})"
        attrs = {
            "data-part": part.name, "fill": fill or "none", "stroke": part.stroke or "none",
            "fill-opacity": str(part.alpha), "stroke-opacity": str(part.alpha if not fill else 1.),
            "stroke-width": f"{part.width:.4f}", "stroke-linecap": "round", "stroke-linejoin": "round",
        }
        if part.ellipse:
            attrs.update({key: f"{value:.4f}" for key, value in zip(
                ("cx", "cy", "rx", "ry"), (*part.geometry[0], *part.geometry[1]), strict=True)})
            ET.SubElement(group, "ellipse", attrs)
        else:
            commands = ["M" if i == 0 else "L" if len(cmd) == 2 else "C"
                        for i, cmd in enumerate(part.geometry)]
            d = " ".join(op + " " + " ".join(f"{v:.4f}" for v in cmd)
                         for op, cmd in zip(commands, part.geometry, strict=True))
            if part.dashed:
                attrs["stroke-dasharray"] = "1.5,1.0"
            ET.SubElement(group, "path", dict(attrs, d=d + (" Z" if part.closed else "")))
    return group


def _pptx_vector_path(shapes, part):
    # Use a real DrawingML custom path, including cubic control points.
    points = [(Mm(cmd[i]), Mm(cmd[i + 1])) for cmd in part.geometry for i in range(0, len(cmd), 2)]
    left = min(x for x, _ in points)
    top = min(y for _, y in points)
    width = max(1, max(x for x, _ in points) - left)
    height = max(1, max(y for _, y in points) - top)
    shape = shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, height)
    sp_pr = shape._element.spPr
    geom = lxml_et.Element(qn("a:custGeom"))
    sp_pr.replace(sp_pr.find(qn("a:prstGeom")), geom)
    lxml_et.SubElement(geom, qn("a:avLst"))
    lxml_et.SubElement(geom, qn("a:rect"), l="0", t="0", r="r", b="b")
    path_list = lxml_et.SubElement(geom, qn("a:pathLst"))
    path = lxml_et.SubElement(path_list, qn("a:path"), w=str(width), h=str(height), extrusionOk="0")
    for index, command in enumerate(part.geometry):
        tag = "moveTo" if index == 0 else "lnTo" if len(command) == 2 else "cubicBezTo"
        element = lxml_et.SubElement(path, qn(f"a:{tag}"))
        for i in range(0, len(command), 2):
            lxml_et.SubElement(element, qn("a:pt"), x=str(Mm(command[i]) - left), y=str(Mm(command[i + 1]) - top))
    if part.closed:
        lxml_et.SubElement(path, qn("a:close"))
    return shape


def _pptx_vector_fill(shape, fill, alpha):
    if isinstance(fill, (_LinearGradient, _RadialGradient)):
        shape.fill.gradient()  # insert in schema order, before a:ln and a:effectLst
        grad = shape._element.spPr.find(qn("a:gradFill"))
        grad.clear()
        stop_list = lxml_et.SubElement(grad, qn("a:gsLst"))
        for i, (offset, tint) in enumerate(fill.stops):
            stop = lxml_et.SubElement(stop_list, qn("a:gs"), pos=str(round(offset * 100000)))
            rgb = lxml_et.SubElement(stop, qn("a:srgbClr"), val=tint[1:].upper())
            opacity = alpha * (fill.alphas[i] if fill.alphas is not None else 1.)
            if opacity < 1.:
                lxml_et.SubElement(rgb, qn("a:alpha"), val=str(round(opacity * 100000)))
        if isinstance(fill, _RadialGradient):
            # DrawingML has one focal rectangle, unlike SVG's independent focus and radius.
            path = lxml_et.SubElement(grad, qn("a:path"), path="circle")
            fx, fy = round(fill.fx*100000), round(fill.fy*100000)
            lxml_et.SubElement(path, qn("a:fillToRect"), l=str(fx), t=str(fy),
                               r=str(100000-fx), b=str(100000-fy))
        else:
            lxml_et.SubElement(grad, qn("a:lin"), ang="5400000" if fill.vertical else "0", scaled="0")
    elif fill:
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor(*_hex_rgb(fill))
        if alpha < 1.:
            _set_alpha(shape, alpha)
    else:
        shape.fill.background()


def _pptx_vector_parts(slide, parts, name):
    group = slide.shapes.add_group_shape()
    group.name = name
    for part in parts:
        if part.ellipse:
            (cx, cy), (rx, ry) = part.geometry
            shape = group.shapes.add_shape(MSO_SHAPE.OVAL, Mm(cx - rx), Mm(cy - ry), Mm(2 * rx), Mm(2 * ry))
        else:
            shape = _pptx_vector_path(group.shapes, part)
        shape.name = part.name
        strip_pptx_shadow(shape)
        _pptx_vector_fill(shape, part.fill, part.alpha)
        if part.stroke:
            shape.line.color.rgb = RGBColor(*_hex_rgb(part.stroke))
            shape.line.width = Pt(part.width * 72 / 25.4)
            line = shape.line._get_or_add_ln()
            line.set("cap", "rnd")
            if part.dashed:
                lxml_et.SubElement(line, "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")
            if not part.fill and part.alpha < 1.:
                rgb = line.find(f"{qn('a:solidFill')}/{qn('a:srgbClr')}")
                lxml_et.SubElement(rgb, qn("a:alpha"), val=str(round(part.alpha * 100000)))
        else:
            shape.line.fill.background()


def _photon_geometry(x, y, w, h, labeled):
    center = y + h * (0.70 if labeled else 0.50)
    amplitude = h * (0.22 if labeled else 0.36)
    points = [(x + w * 0.82 * i / 24, center + amplitude * math.sin(i * math.tau / 8))
              for i in range(25)]
    return points, (x + w, center)


def _vessel_geometry(x, y, w, h, fraction):
    inset = w * 0.1
    bottom = y + h
    outline = [(x, y), (x + w, y), (x + w - inset, bottom), (x + inset, bottom)]
    surface = bottom - h * fraction
    taper = inset * (1 - fraction)
    liquid = [(x + taper, surface), (x + w - taper, surface), *outline[2:]]
    return outline, liquid


def _nanoparticle_geometry(x, y, w, h, labeled):
    height = h * (0.70 if labeled else 1.0)
    r = min(w * 0.23, height * 0.43)
    cx, cy = x + w / 2, y + height * 0.50
    return ((cx - r * 1.05, cy + r * 0.22, r * 0.63),
            (cx + r * 1.01, cy + r * 0.30, r * 0.57),
            (cx, cy, r))


def _energy_level_geometry(x, y, w, h):
    band_h = h * 0.12
    bands = ((x, y + h * 0.08, w, band_h), (x, y + h * 0.80, w, band_h))
    return bands, (x + w / 2, y + h * 0.76, y + h * 0.24)


def _reaction_profile_geometry(ix, iy, iw, ih, item):
    levels = list(item.get("levels", []))
    nlev = len(levels)
    raw_h = item.get("heights") or item.get("level_heights") or [1.0 - 0.18 * i for i in range(nlev)]
    heights = [float(v) if isinstance(v, (int, float)) else 1.0 - 0.18 * i for i, v in enumerate(raw_h)]
    lo, hi = min(heights), max(heights)
    span = hi - lo
    xs = [ix + iw * (0.22 + 0.66 * i / max(1, nlev - 1)) for i in range(nlev)]
    ys = [iy + ih * (0.82 - 0.46 * ((v - lo) / span if span > 1e-6 else 0.5)) for v in heights]
    step_dx = (xs[1] - xs[0]) if nlev > 1 else iw * 0.4
    half_bar = min(iw * 0.075, step_dx * 0.26)
    barriers_raw = item.get("barrier_heights") or []
    arcs = []
    for i in range(nlev - 1):
        barrier = float(barriers_raw[i]) if i < len(barriers_raw) else 0.0
        peak_y = max(iy + ih * 0.14, min(ys[i], ys[i + 1]) - ih * 0.22 * max(0.0, barrier))
        arcs.append((xs[i] + half_bar, ys[i], (xs[i] + xs[i + 1]) / 2, peak_y, xs[i + 1] - half_bar, ys[i + 1]))
    y_label_pos = (ix + iw * 0.02, iy + ih * 0.20)
    return levels, xs, ys, half_bar, arcs, y_label_pos


def _transfer_arc_geometry(x, y, w, h, item):
    x1, y1 = x + float(item["x1"]) * w, y + float(item["y1"]) * h
    x2, y2 = x + float(item["x2"]) * w, y + float(item["y2"]) * h
    bend = float(item.get("bend", item.get("bend_mm", -5.0)))
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    dx, dy = x2 - x1, y2 - y1
    ln = max(1e-6, math.hypot(dx, dy))
    nx, ny = -dy / ln, dx / ln
    cxp, cyp = mx + nx * bend, my + ny * bend
    mid_x = 0.25 * x1 + 0.5 * cxp + 0.25 * x2
    mid_y = 0.25 * y1 + 0.5 * cyp + 0.25 * y2
    sign = 1.0 if bend > 0 else -1.0
    lbl_x = mid_x + nx * sign * 2.2
    lbl_y = mid_y + ny * sign * 2.2
    return x1, y1, cxp, cyp, x2, y2, lbl_x, lbl_y


def _editorial_geometry(item: Dict[str, Any], box: Tuple[float, float, float, float]):
    """Return shared physical-mm geometry for Phase 34 Nature Editorial 2D primitives."""
    from sci_fig.compositor.layout_guard import measure_text_width_mm

    x, y, w, h = box
    kind = item["kind"]
    art = _CompositeArtwork(box, "flat")
    texts: list[tuple[float, float, str, float, str, str, bool]] = []
    # (x1, y1, x2, y2, color, width_mm, dashed, arrow)
    lines: list[tuple[float, float, float, float, str, float, bool, bool]] = []
    def _opt_hex(val: Any, default: Optional[str]) -> Optional[str]:
        if val == "none":
            return None
        if isinstance(val, str) and val.startswith("#"):
            return val
        return default

    color = item.get("color", "#6BAED6")
    raw_bdr = item.get("border_color")
    ink = item.get("title_color") or (raw_bdr if isinstance(raw_bdr, str) and raw_bdr.startswith("#") else "#1E293B")

    def label_mm(px_mm, py_mm, text, size=6.0, col=ink, anchor="middle", bold=False):
        if text:
            safe_col = col if isinstance(col, str) and col.startswith("#") else "#1E293B"
            texts.append((px_mm, py_mm, str(text), max(6.0, float(size)), safe_col, anchor, bold))

    def label(px, py, text, size=6.0, col=ink, anchor="middle", bold=False):
        label_mm(x + px * w, y + py * h, text, size, col, anchor, bold)

    if kind == "fade_band":
        direction = item.get("direction", "top")
        vertical = direction in ("top", "bottom")
        alphas = (0.0, 0.92) if direction in ("top", "left") else (0.92, 0.0)
        art.rect("fade_band", 0, 0, 1, 1,
                 fill=_LinearGradient(((0.0, color), (1.0, color)), vertical=vertical, alphas=alphas))
        align_right = item.get("title_align", "right") == "right"
        label(.96 if align_right else .03, .14, item.get("title"), 8.0,
              item.get("title_color", "#334155"), "end" if align_right else "start", True)
    elif kind == "soft_cluster":
        sub = item.get("sublabel")
        avail_h = h - (5.0 if sub else 0.8)
        r_mm = min(w * 0.48, avail_h * 0.48)
        cx_mm, cy_mm = x + w * 0.5, y + avail_h * 0.5
        bcol = _opt_hex(item.get("border_color"), _darken_hex(color, .75))
        art.circle_mm("cluster", cx_mm, cy_mm, r_mm, art.radial(color), bcol, width=.12, alpha=.78)
        label_mm(cx_mm, cy_mm + r_mm * 0.58, item.get("label"), 6.0, ink, "middle", True)
        if sub:
            label_mm(cx_mm, y + h - 1.9, sub, 6.0, "#1E293B", "middle", False)
    elif kind == "atomic_slab":
        rows, cols = int(item.get("rows", 3)), int(item.get("cols", 14))
        dopants = set(item.get("dopant_sites", []))
        atom_color, dopant_color = item.get("atom_color", "#E6A94E"), item.get("dopant_color", "#5DB39A")
        # Hexagonal close-packed physical spheres so atoms stay true circles in wide slabs.
        max_r_w = (w * 0.96) / (2.0 * cols + 1.0)
        max_r_h = (h * 0.94) / (2.0 + (rows - 1) * 1.732)
        r_mm = min(max_r_w, max_r_h)
        pitch_x = 2.0 * r_mm
        pitch_y = 1.732 * r_mm
        total_w = cols * pitch_x + r_mm
        total_h = 2.0 * r_mm + (rows - 1) * pitch_y
        start_x = x + (w - total_w) * 0.5 + r_mm
        start_y = y + (h - total_h) * 0.5 + r_mm
        for row in range(rows):
            row_shift = r_mm if row % 2 else 0.0
            for col in range(cols):
                cx_mm = start_x + col * pitch_x + row_shift
                cy_mm = start_y + row * pitch_y
                fill = dopant_color if row == 0 and col in dopants else atom_color
                if row:
                    fill = _darken_hex(fill, .92)
                art.circle_mm(f"atom_{row}_{col}", cx_mm, cy_mm, r_mm, art.radial(fill), _darken_hex(fill, .88), width=.10)
    elif kind == "circular_loupe":
        title_pos = item.get("title_position", "bottom")
        has_title = bool(item.get("title"))
        top_pad = 4.5 if (has_title and title_pos == "top") else 1.0
        bot_pad = 4.5 if (has_title and title_pos == "bottom") else 1.0
        r_mm = min(w * 0.45, max(3.0, (h - top_pad - bot_pad) * 0.46))
        cx_mm = x + w * 0.5
        cy_mm = y + top_pad + (h - top_pad - bot_pad) * 0.5
        if item.get("merge_loupe_border"):
            cy_mm, r_mm = y+h/2, min(w,h)*.44
        bcol = _opt_hex(item.get("border_color"), "#334155")
        fcol = _opt_hex(item.get("fill_color"), "#FFFFFF")
        ray_col = bcol or "#334155"
        art.circle_mm("loupe_fill", cx_mm, cy_mm, r_mm, fcol, bcol, width=.28)
        if "target_x" in item and "target_y" in item:
            tx_mm = x + float(item["target_x"]) * w
            ty_mm = y + float(item["target_y"]) * h
            dx, dy = tx_mm - cx_mm, ty_mm - cy_mm
            dist = math.hypot(dx, dy)
            if dist > r_mm * 1.05:
                ang = math.atan2(dy, dx)
                delta = math.acos(max(-1.0, min(1.0, r_mm / dist)))
                for sgn in (-1.0, 1.0):
                    ta = ang + sgn * delta
                    lines.append((tx_mm, ty_mm, cx_mm + r_mm * math.cos(ta), cy_mm + r_mm * math.sin(ta), ray_col, .24, True, False))
                if item.get("target_box"):
                    art.round_rect_mm("target_box", tx_mm-2, ty_mm-1.1, tx_mm+2, ty_mm+1.1,
                                      r_mm=.4, stroke=ray_col, width=.2)
                    for j, ray in enumerate(lines):
                        art.circle_mm(f"tangent_{j}", *ray[2:4], .43, "#FFFFFF", ray_col, width=.16)
        if has_title:
            ty_lbl = (cy_mm - r_mm - 2.0) if title_pos == "top" else (cy_mm + r_mm + 3.2)
            from sci_fig.compositor.layout_guard import estimate_text_bbox_mm, segment_intersects_bbox
            opposite = cy_mm+r_mm+3.2 if title_pos == "top" else cy_mm-r_mm-2.
            for baseline in (ty_lbl, opposite):
                bb = estimate_text_bbox_mm(cx_mm, baseline, item["title"], 6.5)
                if not any(segment_intersects_bbox(line[:4], bb) for line in lines):
                    label_mm(cx_mm, baseline, item["title"], 6.5, ink, "middle", True)
                    break
            else:
                raise ValueError("No clear loupe title position")

        if item.get("scale_label"):
            sy = cy_mm + r_mm * 0.12
            sx0, sx1 = cx_mm - r_mm * 0.48, cx_mm + r_mm * 0.48
            # Keep both arrowheads inside the dashed segment. A rounded line cap
            # otherwise extends past the left triangle at very small loupe sizes.
            span = sx1 - sx0
            inset = 1.65 if span > 3.6 else max(0.55, (span - 0.3) * 0.5)
            line_start, line_end = sx0 + inset, sx1 - inset
            lines.append((line_start, sy, line_end, sy, "#1E293B", .24, True, False))
            art.polygon_mm("scale_head_left", (sx0, sy), (line_start, sy - 0.72), (line_start, sy + 0.72), fill="#1E293B", stroke=None)
            art.polygon_mm("scale_head_right", (sx1, sy), (line_end, sy - 0.72), (line_end, sy + 0.72), fill="#1E293B", stroke=None)
            label_mm(cx_mm, sy - 2.2, item.get("scale_label"), 6.2, "#1E293B", "middle", True)
    elif kind == "voronoi_mosaic":
        grains = item.get("grains") or [{"label": "LiF"}, {"label": "Li2CO3"}, {"label": "PEO"}]
        palette = ("#D9F0E1", "#FBE4D5", "#E8E2F6", "#DDECF8", "#F8E6B9", "#FCE1E8", "#E6F4EA")
        n = len(grains)
        r_mm = min(w, h) * 0.44
        cx_mm, cy_mm = x + w * 0.5, y + h * 0.5
        path_style = item.get("path_style", "none")
        from sci_fig.backends.grain_geometry import centroid, mosaic
        slow = path_style == "slow"
        route_color = "#D97706" if slow else "#0284C7"
        cells, routes = mosaic(n)
        def project(p):
            return cx_mm+r_mm*p[0], cy_mm+r_mm*p[1]
        for i, cell in enumerate(cells):
            art.polygon_mm(f"grain_{i}", *map(project,cell), fill=grains[i].get("color", palette[i%len(palette)]),
                           stroke="#64748B", width=.18)
            gx, gy = project(centroid(cell))
            label_mm(gx, gy+.62, grains[i]["label"], 6., "#1E293B", "middle", True)
        wpts = list(map(project, routes[path_style]))
        if item.get("clip_circle", True) and not item.get("merge_loupe_border"):
            art.circle_mm("mosaic_outline", cx_mm, cy_mm, r_mm, None, "#334155", width=.28)
        if wpts:
            for j, (p, q) in enumerate(zip(wpts, wpts[1:])):
                lines.append((*p, *q, route_color, .34 if slow else .46, slow, j == len(wpts) - 2))
            caption = "Slow Li⁺" if slow else "Fast Li⁺"
            half_width = measure_text_width_mm(caption, 6.0, bold=True) / 2
            # Allow for the glyph width and the 6 pt SVG baseline at the top edge.
            clearance = max(1.16 * r_mm, r_mm + 1.3)
            dx = min((.84 if slow else .72) * r_mm, max(0., w / 2 - half_width - .25))
            dy = max(1.02 * r_mm, math.sqrt(clearance ** 2 - dx ** 2))
            dy = min(dy, max(0., h / 2 - 2.0))
            anchor = "middle"
            if math.hypot(dx, dy) < clearance - 1e-6:
                # On compact tiles, align the caption to the upper right margin.
                dx, anchor = max(0., w / 2 - .25), "end"
            label_mm(cx_mm + dx, cy_mm - dy, caption, 6.0, route_color, anchor, True)
    elif kind == "solvation_cluster":
        ligands = item.get("ligands") or [{"label": "EC"}, {"label": "DMC"}, {"label": "FEC"}]
        r_halo = min(w, h) * 0.46
        cx_mm, cy_mm = x + w * 0.5, y + h * 0.5
        r_ion = r_halo * 0.24
        hcol = _opt_hex(item.get("halo_color"), "#DBEAFE")
        if hcol is not None:
            art.circle_mm("halo", cx_mm, cy_mm, r_halo,
                          _RadialGradient(((0.0, hcol), (0.58, hcol), (1.0, hcol)),
                                          fx=.5, fy=.5, cx=.5, cy=.5, r=.5,
                                          alphas=(.48, .18, 0.0)), None, alpha=1.0)
        palette = ("#FBCFE8", "#FDE68A", "#C7D2FE", "#BAE6FD", "#BBF7D0", "#FED7AA")
        orbit = r_halo * 0.65
        for i, ligand in enumerate(ligands):
            a = math.tau * i / len(ligands) - math.pi / 2
            px_mm, py_mm = cx_mm + orbit * math.cos(a), cy_mm + orbit * math.sin(a)
            fill = ligand.get("color", palette[i % len(palette)])
            if ligand.get("shape", "petal") == "circle":
                rl = r_halo * 0.24
                art.circle_mm(f"ligand_{i}", px_mm, py_mm, rl, art.radial(fill), _darken_hex(fill, .88), width=.14)
            else:
                art.rotated_oval_mm(f"ligand_{i}", px_mm, py_mm, r_halo * 0.31, r_halo * 0.15, a,
                                    art.radial(fill), _darken_hex(fill, .88), width=.14)
            # Terminate at the ligand surface so bonds never cross the lettering.
            end = orbit - r_halo * (.24 if ligand.get("shape") == "circle" else .31)
            art.path_mm(f"coordination_{i}", (cx_mm, cy_mm),
                        (cx_mm+end*math.cos(a), cy_mm+end*math.sin(a)),
                        stroke="#527890", width=.16, dashed=True)
            label_mm(px_mm, py_mm + 0.55, ligand.get("label"), 6.0, "#1E293B", "middle", True)
        ion = item.get("ion_color", "#CBD5E1")
        art.circle_mm("ion", cx_mm, cy_mm, r_ion, art.radial(ion), _darken_hex(ion,.85), width=.14)
        label_mm(cx_mm, cy_mm + 0.65, item.get("ion_label", "Li⁺"), 6.2, "#1E293B", "middle", True)
    elif kind == "titled_frame":
        art.round_rect_mm("frame", x, y + 1.8, x + w, y + h, r_mm=1.6,
                          fill=None, stroke=color, width=.26, dashed=bool(item.get("dashed", False)))
        title = item.get("title")
        if title:
            tw = min(w * 0.86, measure_text_width_mm(str(title), 7.0, bold=True) + 3.6)
            mask_top = y
            mask_bot = y + 4.1
            art.polygon_mm("title_mask",
                           (x + (w - tw) * 0.5, mask_top), (x + (w + tw) * 0.5, mask_top),
                           (x + (w + tw) * 0.5, mask_bot), (x + (w - tw) * 0.5, mask_bot),
                           fill="#FFFFFF", stroke=None)
            label_mm(x + w * 0.5, _centered_baseline_y(y + 1.8, str(title), 7.0), title, 7.0, color, "middle", True)
    elif kind == "tensor_grid":
        rows, cols = int(item.get("rows", 3)), int(item.get("cols", 6))
        has_dim = bool(item.get("dim_label"))
        avail_h = h - (4.2 if has_dim else 0.6)
        cell = min((w * 0.90) / cols, (avail_h * 0.90) / rows)
        gw, gh = cell * cols, cell * rows
        gx = x + (w - gw) * 0.5
        gy = y + (avail_h - gh) * 0.5
        for k in reversed(range(1,item.get("depth",1))):
            dx = k*min(cell*.45,1.)
            art.polygon_mm(f"slice_{k}",(gx+dx,gy-dx),(gx+gw+dx,gy-dx),(gx+gw+dx,gy+gh-dx),(gx+dx,gy+gh-dx),
                           fill=_lighten_hex(color,.58),stroke=color,width=.13)
        for row in range(rows):
            for col in range(cols):
                value = .5 + .28*math.cos((col-row)*1.25) + .22*math.sin(.9*row+.7*col)
                fill = _lighten_hex(_darken_hex(color, .78), .88*(1-value))
                x0, y0 = gx + col * cell, gy + row * cell
                art.polygon_mm(f"cell_{row}_{col}", (x0, y0), (x0 + cell, y0), (x0 + cell, y0 + cell), (x0, y0 + cell),
                               fill=fill, stroke="#FFFFFF", width=.09, alpha=.96)
        if has_dim:
            label_mm(x + w * 0.5, gy + gh + 3.0, item.get("dim_label"), 6.0, "#334155", "middle", False)
    elif kind == "pipeline_module":
        style = item.get("kind_style", "container")
        tpos = item.get("title_position", "bottom" if style == "container" else "center")
        title_txt = item.get("title")
        sub_txt = item.get("subtitle")
        has_sub = bool(sub_txt)
        t_sub, _ = _text_script_flags(title_txt or "")
        _, s_sup = _text_script_flags(sub_txt or "")
        script_gap = 3.8 if (t_sub or s_sup) else 3.5
        if style == "container":
            art.round_rect_mm("module", x, y, x + w, y + h, r_mm=1.0, fill=_LinearGradient(((0.,_lighten_hex(color,.56)),(.4,color),(1.,_darken_hex(color,.9))),True), stroke=None, alpha=.94)
            gap = max(script_gap, min(h * 0.24, 4.2))
            if tpos == "top":
                ty = y + 3.8
            elif tpos == "bottom":
                ty = y + h - (gap + 2.1 if has_sub else 2.2)
            else:
                ty = (y + h * 0.5 - gap * 0.5 + 0.55) if has_sub else _centered_baseline_y(y + h * 0.5, str(title_txt or ""), 6.8)
            label_mm(x + w * 0.5, ty, title_txt, 6.8, _darken_hex(color, .45), "middle", True)
            if has_sub:
                label_mm(x + w * 0.5, ty + gap, sub_txt, 6.0, "#475569")
        elif style == "badge":
            gap = max(script_gap, min(h * 0.36, 4.2))
            min_h = (gap + 4.0) if has_sub else h
            dh = max(h, min_h)
            cy_m = y + h * 0.5
            y0_m, y1_m = cy_m - dh * 0.5, cy_m + dh * 0.5
            art.round_rect_mm("module", x, y0_m, x + w, y1_m, r_mm=min(1.8, dh * 0.42),
                              fill=_lighten_hex(color, .55), stroke=_darken_hex(color, .65), width=.26, dashed=bool(item.get("dashed", False)))
            if has_sub:
                ty = cy_m - gap * 0.5 + 0.55
                label_mm(x + w * 0.5, ty, title_txt, 6.6, "#1E293B", "middle", True)
                label_mm(x + w * 0.5, ty + gap, sub_txt, 6.0, "#475569")
            else:
                label_mm(x + w * 0.5, _centered_baseline_y(cy_m, str(title_txt or ""), 6.8), title_txt, 6.8, "#1E293B", "middle", True)
        else:
            gap = max(script_gap, min(h * 0.34, 4.2))
            min_h = (gap + 4.0) if has_sub else h
            dh = max(h, min_h)
            cy_m = y + h * 0.5
            y0_m, y1_m = cy_m - dh * 0.5, cy_m + dh * 0.5
            art.round_rect_mm("module", x, y0_m, x + w, y1_m, r_mm=1.4,
                              fill="#FFFFFF", stroke="#334155", width=.26, dashed=bool(item.get("dashed", False)))
            if has_sub:
                ty = cy_m - gap * 0.5 + 0.55
                label_mm(x + w * 0.5, ty, title_txt, 6.8, "#1E293B", "middle", True)
                label_mm(x + w * 0.5, ty + gap, sub_txt, 6.0, "#475569")
            else:
                label_mm(x + w * 0.5, _centered_baseline_y(cy_m, str(title_txt or ""), 6.8), title_txt, 6.8, "#1E293B", "middle", True)
    elif kind == "bullet_summary":
        has_title = bool(item.get("title"))
        top_y = y + 3.2
        if has_title:
            label_mm(x + 1.0, top_y, item.get("title"), 7.8, item.get("title_color", "#334155"), "start", True)
        bullets = item.get("bullets", [])
        start_y = y + (8.2 if has_title else 3.2)
        avail = max(4.0, (y + h - 2.0) - start_y)
        step = max(3.6, avail / max(1, len(bullets)))
        bcol = item.get("bullet_color", color)
        for i, bullet in enumerate(bullets):
            py_mm = start_y + i * step
            art.circle_mm(f"bullet_{i}", x + 2.0, py_mm - 0.7, 0.95, bcol, _darken_hex(bcol, .75), width=.15)
            label_mm(x + 4.2, py_mm, bullet, 6.2, "#334155", "start", False)
    elif kind == "divider_line":
        lcol = item.get("color", "#64748B")
        lwid = float(item.get("stroke_width", .24))
        ldash = bool(item.get("dashed", False))
        larrow = bool(item.get("arrow", False))
        if "points" in item:
            pts_mm = [(x + float(px) * w, y + float(py) * h) for px, py in item["points"]]
            for j in range(len(pts_mm) - 1):
                lines.append((*pts_mm[j], *pts_mm[j + 1], lcol, lwid, ldash, larrow and j == len(pts_mm) - 2))
            if item.get("label"):
                mx = (pts_mm[0][0] + pts_mm[-1][0]) * 0.5
                my = min(pt[1] for pt in pts_mm) - 1.8
                label_mm(mx, my, item["label"], 6.0, lcol, "middle", False)
        else:
            x1, y1 = x + float(item["x1"]) * w, y + float(item["y1"]) * h
            x2, y2 = x + float(item["x2"]) * w, y + float(item["y2"]) * h
            lines.append((x1, y1, x2, y2, lcol, lwid, ldash, larrow))
            if item.get("label"):
                label_mm((x1 + x2) * 0.5, min(y1, y2) - 1.8, item["label"], 6.0, lcol, "middle", False)
    elif kind == "legend_bar":
        entries = item.get("entries", [])
        step_mm = (w * 0.90) / max(1, len(entries))
        cy_mm = y + h * 0.55
        for i, entry in enumerate(entries):
            px_mm = x + w * 0.05 + step_mm * i
            shape = entry.get("shape", "circle")
            ecol = entry.get("color", "#334155")
            if shape == "circle":
                art.circle_mm(f"legend_{i}", px_mm + 1.4, cy_mm - 0.6, 1.35, art.radial(ecol), _darken_hex(ecol, .88), width=.10)
                tx_off = 3.8
            elif shape == "pill":
                art.round_rect_mm(f"legend_{i}", px_mm, cy_mm - 1.5, px_mm + 4.2, cy_mm + 0.3, r_mm=0.8, fill=ecol, stroke=None)
                tx_off = 5.4
            else:
                lines.append((px_mm, cy_mm - 0.6, px_mm + 4.5, cy_mm - 0.6, ecol, .26, shape == "dashed_line", False))
                tx_off = 5.6
            label_mm(px_mm + tx_off, cy_mm, entry.get("label"), 6.2, "#1E293B", "start", False)
    elif kind == "lipid_bilayer_2d":
        cols = item.get("cols", 8)
        head, tail = item.get("head_color", "#56A6B8"), item.get("tail_color", "#88B7BF")
        pitch = .96*w/cols
        radius = min(.42*pitch, h*.068)
        depth = item.get("curve_depth", 0.)
        for i in range(cols):
            u = (i+.5)/cols
            px = x+.02*w+pitch*(i+.5)
            cy = y+h*(.42+depth*math.sin(math.pi*u)**6)
            for sign in (-1, 1):
                py = cy+sign*.145*h
                for k in (-1, 1):
                    tx = px+k*radius*.45
                    art.path_mm(f"tail_{sign}_{i}_{k}", (tx,py),
                                (tx+radius*.4,py-sign*h*.07,tx-radius*.4,cy+sign*h*.05,tx,cy+sign*.012*h),
                                stroke=tail, width=min(.54,radius*.42))
                art.circle_mm(f"head_{sign}_{i}", px,py,radius,art.radial(head),_darken_hex(head,.84),width=.1)
            if i in item.get("receptors", []):
                for sign in (-1,1):
                    art.path_mm(f"receptor_{i}_{sign}", (px,cy+.23*h), (px,cy-.24*h),
                                (px+sign*pitch*.7,cy-.34*h),stroke="#704889",width=min(1.2,pitch*.32))
    elif kind == "lnp_cutaway_2d":
        shell, core = item.get("shell_color", "#4799AB"), item.get("core_color", "#F7DDC0")
        ligand = item.get("ligand_color", "#9360A4")
        cx, cy, r = x+w/2, y+h/2, min(w,h)*.39
        stage = item.get("stage", "particle")
        if stage == "translation":
            art.oval("large_subunit",.42,.47,.18,.21,art.radial(shell))
            art.oval("small_subunit",.42,.76,.14,.092,art.radial(_lighten_hex(shell,.25)))
            art.path("intact_mrna", (.035,.61),(.12,.42,.16,.78,.28,.65),(.55,.65),
                     (.66,.65,.77,.48,.94,.72),stroke="#BA4359",width=.78)
            for j in range(13):
                art.circle_mm(f"residue_{j}", x+w*(.46+.024*j), y+h*(.4-.24*math.sin(j*.16)+.025*math.cos(j*2)),
                              min(w,h)*.023,art.radial(ligand))
            art.path("folded_protein",(.76,.17),(.72,.32,.93,.39,.91,.21),
                     (.90,.06,.78,.1,.79,.32),(.8,.49,.98,.28,.91,.16),
                     (.84,.03,.74,.46,.94,.4),stroke=ligand,width=1.42)
            label(.42,.95,"Ribosome",7.,ink)
            label(.84,.51,"Folded protein",7.,ink)
            label(.15,.8,"mRNA",7.,"#A03D57")
            return art.parts, texts, lines
        if stage in ("early","escape"):
            limit = 2*math.pi if stage == "early" else math.tau-.86
            for j in range(58):
                a = .48+limit*j/58
                rad = r*(1+.045*math.cos(5*a))
                art.circle_mm(f"endosome_{j}",cx+rad*math.cos(a),cy+rad*math.sin(a),r*.068,art.radial(shell))
            for k in range(3 if stage=="early" else 7):
                a = 1.4+k*.79
                label_mm(cx+.72*r*math.cos(a),cy+.72*r*math.sin(a)+.6,"H⁺",6.,"#A34A2D")
            if stage == "escape":
                art.path_mm("escaping_mrna",(cx,cy),(cx+.6*r,cy-.6*r,cx+.85*r,cy+.5*r,cx+1.22*r,cy),
                            (cx+1.4*r,cy-.32*r,cx+1.7*r,cy+.5*r,cx+1.91*r,cy+.02*r),stroke="#BA4359",width=.65)
            r *= .49
        art.circle_mm("lnp_shell", cx, cy, r, art.radial(shell), _darken_hex(shell,.84), width=.16)
        art.circle_mm("lnp_core", cx+.055*r, cy+.05*r, r*.77, art.radial(core), "#FFFFFF", width=.38)
        count = item.get("ligand_count", 5)
        for i in range(36):
            a = math.tau*i/36
            art.circle_mm(f"lipid_{i}", cx+.91*r*math.cos(a),cy+.91*r*math.sin(a),r*.067,
                          art.radial(_lighten_hex(shell,.45)))
        for i in range(count):
            a = math.tau*i/count+.2
            def at(d):
                return cx+d*r*math.cos(a), cy+d*r*math.sin(a)
            art.path_mm(f"ligand_{i}", at(.98), at(1.18), stroke=ligand, width=.32)
            art.circle_mm(f"tip_{i}", *at(1.18), .083*r, art.radial(ligand))
        strands = item.get("mrna_strands", 2)
        for j in range(strands):
            v = (j-(strands-1)/2)/max(1,strands)
            points = [(cx+r*(.05+.54*math.sin(i*.27)),cy+r*(v+.15*math.sin(i*.63+j))) for i in range(26)]
            art.path_mm(f"mrna_{j}", *points, stroke="#BA4359",width=min(.64,.055*r))
    elif kind == "dna_helix_2d":
        turns = item.get("turns", 2.)
        ca, cb = item.get("strand_a_color", "#176689"), item.get("strand_b_color", "#429E99")
        loop = item.get("r_loop_range")
        if "cas_color" in item:
            tint = item["cas_color"]
            art.oval("cas9", .49, .5, .33, .46, art.radial(tint), tint, width=.18, alpha=.34)
            art.oval("recognition_lobe", .69, .41, .15,.27, art.radial(tint), alpha=.24)
        def ordinate(t, strand):
            if loop and loop[0] <= t <= loop[1]:
                u = (t-loop[0])/(loop[1]-loop[0])
                return .5 + strand*(.17+.12*math.sin(math.pi*u))
            phase = (t-loop[0] if loop and t < loop[0] else t-loop[1] if loop else t)
            return .5+strand*.17*math.cos(phase*turns*math.tau)
        n = round(12*turns)
        for j in range(n+1):
            t = j/n
            a, b = ordinate(t, -1), ordinate(t, 1)
            paired = loop and loop[0] < t < loop[1]
            art.path(f"pair_{j}", (t,b), (t,b-.079 if paired else a),
                     stroke="#D78C6D" if paired else "#A3C5CE", width=.48)
        for sign, col in [(-1,ca),(1,cb)]:
            cut = item.get("cut_site")
            spans = [(0,cut-.009),(cut+.009,1)] if cut is not None else [(0,1)]
            for j,(a,b) in enumerate(spans):
                ts = [a+(b-a)*i/(n*3) for i in range(n*3+1)]
                art.path(f"strand_{sign}_{j}", *((t,ordinate(t,sign)) for t in ts), stroke=col, width=1.02)
            if cut is not None:
                yy = ordinate(cut, sign)
                art.polygon(f"cut_{sign}", (cut,yy), (cut-.014,yy+sign*.086),
                            (cut+.014,yy+sign*.086), fill="#B83341")
        if loop:
            a,b = loop
            art.path("guide_RNA", *((t, ordinate(t,1)-.079) for t in [a+(b-a)*i/40 for i in range(41)]),
                     (b+.025,.46,b+.09,.65,b+.065,.79), (b+.035,.92,b+.1,.98,b+.14,.83),
                     stroke="#DA6235",width=.91)
            art.path("PAM", *((t,ordinate(t,-1)) for t in (b+.008,b+.02,b+.034,b+.046)),stroke="#D69B28",width=1.35)
            label(b+.032,.21,"PAM",6.6,"#895514","middle",True)
    elif kind == "polymer_network_2d":
        rows, state = item.get("rows",4), item.get("state","intact")
        chain = item.get("chain_color","#27758B")
        for row in range(rows):
            yy = .12+.76*row/(rows-1)
            for col in range(6):
                u = .05+.15*col
                if state == "damaged" and col in (2,3):
                    continue
                dy = (-1)**(row+col)*.24/rows
                art.path(f"chain_{row}_{col}", (u,yy),(u+.06,yy-dy,u+.09,yy+dy,u+.15,yy),
                         stroke=chain, width=.62)
            if row == rows-1:
                continue
            for col in range(1,6):
                if state == "damaged" and col == 3:
                    continue
                px, py = x+w*(.05+.15*col), y+h*yy
                mid = py+.38*h/(rows-1)
                restored = state == "healed" and col == 3
                shade = item.get("crosslink_color","#D37F41") if (row+col)%2 or restored else item.get("secondary_link_color","#71B7BD")
                art.path_mm(f"bridge_{row}_{col}", (px,py),(px,2*mid-py),stroke=shade,width=.32,dashed=restored)
                art.round_rect_mm(f"link_{row}_{col}", px-.68,mid-1.34,px+.68,mid+1.34,
                                  r_mm=.65,fill=art.radial(shade))
    elif kind == "band_block_2d":
        layers = item["layers"]
        lo, hi = min(l["vb"] for l in layers), max(l["cb"] for l in layers)
        def energy(e):
            return .18+.56*(hi-e)/(hi-lo)
        for j, layer in enumerate(layers):
            u = (j+.5)/len(layers)
            pad = .39/len(layers)
            col = layer.get("color","#216D88")
            for key, side in (("cb",-1),("vb",1)):
                v = energy(layer[key])
                art.polygon(f"{key}_{j}", (u-pad,v),(u+pad,v),(u+pad+.016,v-.035),
                            (u-pad+.016,v-.035),fill=_lighten_hex(col,.48))
                art.rect(f"edge_{key}_{j}",u-pad,v,u+pad,v+.025,fill=col)
                label(u,v+(.092 if side>0 else -.065),f"{layer[key]:.2f}",6.5,col)
            if "defect_level" in layer:
                v = energy(layer["defect_level"])
                art.path(f"trap_{j}",(u-pad*.9,v),(u-pad*.25,v),stroke="#B85C39",width=.46,dashed=True)
            label(u,.965,layer["name"],7,col,"middle",layer.get("highlight",False))
        for j,tr in enumerate(item.get("transitions", [])):
            a,b = tr["from"],tr["to"]
            u,v = (a+.5)/len(layers),(b+.5)/len(layers)
            top = tr.get("source", "vb")
            end = tr.get("target", "cb")
            ya, yb = energy(layers[a][top]),energy(layers[b][end])
            shade = tr.get("color","#B55F36")
            bend = .10 if top=="vb" or (b<a and any(k["from"]==b and k["to"]==a for k in item["transitions"])) else -.10
            p = art._map((u,ya))
            q = art._map((v,yb))
            control = art._map(((u+v)/2+(.07 if a==b else 0),(ya+yb)/2+(bend if a!=b else 0)))
            art.path_mm(f"transition_{j}",p,(*control,*control,*q),stroke=shade,width=.4)
            angle = math.atan2(q[1]-control[1],q[0]-control[0])
            art.polygon_mm(f"arrow_{j}",q,*[(q[0]-1.9*math.cos(angle+d),q[1]-1.9*math.sin(angle+d))
                                             for d in (-.4,.4)],fill=shade)
    elif kind == "ribbon_arrow":
        p, q = (art._map((item[f"x{i}"],item[f"y{i}"])) for i in (1,2))
        length = math.dist(p,q)
        ux, uy = (q[0]-p[0])/length,(q[1]-p[1])/length
        width = min(item.get("width_mm",2.2),length*.3)
        bend = item.get("bend",0)*length
        def point(t, offset):
            d = 4*bend*t*(1-t)
            slope = 4*bend*(1-2*t)/length
            normal = offset/math.hypot(1,slope)
            return (p[0]+ux*t*length-uy*d-(uy+ux*slope)*normal,
                    p[1]+uy*t*length+ux*d+(ux-uy*slope)*normal)
        base = 1-1.42*width/length
        ts = [i*base/24 for i in range(25)]
        stops = ((0.,color),(1.,item.get("end_color",_darken_hex(color,.7))))
        vertical = abs(uy)>abs(ux)
        if (uy if vertical else ux)<0:
            stops = ((0.,stops[1][1]),(1.,color))
        art.polygon_mm("ribbon", *(point(t,-width/2) for t in ts),point(base,-width),q,point(base,width),
                       *(point(t,width/2) for t in reversed(ts)),fill=_LinearGradient(stops,vertical))
        mx,my = point(.5,0)
        label_mm(mx,my-width/2-1.6,item.get("label"),6.5,_darken_hex(color,.65),"middle",True)
    return art.parts, texts, lines


def _render_svg_schematic_scene(g: ET.Element, p: Dict[str, Any], x: float, y: float, w: float, h: float, *, font_family: str, uid: str) -> None:
    font_tracker: List[float] = []
    def add_text(tx, ty, text, color="#334155", size=7.0, anchor="middle"):
        if text is None or text == "": return
        append_svg_rich_text(g, tx, ty, str(text), size, font_tracker, fill=color, anchor=anchor, weight="600", font_family=font_family)
    def color_of(it, default="#334155"):
        return it.get("color", default)
    if "stage_track" in p:
        parts, track_top = _stage_track(p["stage_track"], x, y, w, h)
        _svg_vector_parts(g, parts, "continuous_stage", f"{uid}_track")
        h *= track_top - .045
    for index, item in enumerate(p.get("items", [])):
        kind = item["kind"]; ix, iy, iw, ih = _schematic_item_box(item, x, y, w, h)
        c = color_of(item, "#334155"); stroke = item.get("stroke", c)
        if kind in COMPOSITE_ITEM_PARAMETERS:
            _svg_vector_parts(g, _composite_parts(item, (ix, iy, iw, ih)), kind, f"{uid}_{index}")
            add_text(ix + iw / 2, iy + ih - min(.6, ih * .04), item.get("label"))
        elif kind in EDITORIAL_ITEM_PARAMETERS:
            parts, texts, lines = _editorial_geometry(item, (ix, iy, iw, ih))
            editorial_group = _svg_vector_parts(g, parts, kind, f"{uid}_{index}")
            if kind == "voronoi_mosaic" and item.get("clip_circle", True):
                clip_id = f"{uid}_{index}_clip"
                defs = ET.SubElement(g, "defs")
                clip = ET.SubElement(defs, "clipPath", {"id": clip_id})
                ET.SubElement(clip, "circle", {"cx": f"{ix + iw * .5:.2f}", "cy": f"{iy + ih * .5:.2f}", "r": f"{min(iw, ih) * .44:.2f}"})
                editorial_group.set("clip-path", f"url(#{clip_id})")
            for line_index, (x1, y1, x2, y2, stroke_color, width, dashed, arrow) in enumerate(lines):
                if arrow:
                    dx, dy = x2 - x1, y2 - y1
                    ln = max(1e-6, math.hypot(dx, dy))
                    ux, uy = dx / ln, dy / ln
                    ah_len, ah_hw = 1.65, 0.72
                    bx, by = x2 - ux * ah_len, y2 - uy * ah_len
                    attrs = {"data-source": kind, "data-part": f"line_{line_index}", "x1": f"{x1:.2f}", "y1": f"{y1:.2f}",
                             "x2": f"{bx:.2f}", "y2": f"{by:.2f}", "stroke": stroke_color,
                             "stroke-width": f"{width:.3f}", "stroke-linecap": "round"}
                    if dashed:
                        attrs["stroke-dasharray"] = "1.5,1.0"
                    g.append(_el("line", attrs))
                    head_pts = f"{x2:.2f},{y2:.2f} {bx - uy * ah_hw:.2f},{by + ux * ah_hw:.2f} {bx + uy * ah_hw:.2f},{by - ux * ah_hw:.2f}"
                    g.append(_el("polygon", {"points": head_pts, "fill": stroke_color, "stroke": "none"}))
                else:
                    attrs = {"data-source": kind, "data-part": f"line_{line_index}", "x1": f"{x1:.2f}", "y1": f"{y1:.2f}",
                             "x2": f"{x2:.2f}", "y2": f"{y2:.2f}", "stroke": stroke_color,
                             "stroke-width": f"{width:.3f}", "stroke-linecap": "round"}
                    if dashed:
                        attrs["stroke-dasharray"] = "1.5,1.0"
                    g.append(_el("line", attrs))
            for tx, ty, text, size, text_color, anchor, bold in texts:
                append_svg_rich_text(g, tx, ty, text, size, font_tracker, fill=text_color,
                                     anchor=anchor, weight="600" if bold else "normal", font_family=font_family)
        elif kind == "photon_wave":
            label = item.get("label")
            pts, (ex, ey) = _photon_geometry(ix, iy, iw, ih, bool(label))
            g.append(_el("polyline", {"points": " ".join(f"{a:.2f},{b:.2f}" for a, b in pts), "fill": "none", "stroke": c, "stroke-width": "0.45", "stroke-linecap": "round", "stroke-linejoin": "round"}))
            append_svg_arrow_line(
                g, pts[-1][0], ey, ex, ey,
                color=c, stroke_width_mm=0.45, linecap="round", head_len_mm=2.25, head_hw_mm=0.79,
            )
            add_text(ix + iw / 2, iy + ih * 0.29, label, c)
        elif kind in ("electron_arrow", "electric_field"):
            n = int(item.get("count", 3 if kind == "electric_field" else 1))
            for j in range(max(1, n)):
                off = (j + 0.5) / max(1, n)
                if kind == "electric_field":
                    yy = iy + ih*off; x1, x2 = ix, ix+iw
                else:
                    yy = iy + ih*0.5; x1, x2 = ix, ix+iw
                append_svg_arrow_line(
                    g, x1, yy, x2, yy,
                    color=c, stroke_width_mm=0.55, head_len_mm=2.75, head_hw_mm=0.96,
                )
        elif kind == "thermal_waves":
            for j in range(3):
                xx = ix + iw*(0.2 + j*0.3)
                pts = [(xx + ih*0.22*math.sin(i*math.pi/4), iy + ih*i/8) for i in range(9)]
                g.append(_el("polyline", {"points": " ".join(f"{a:.2f},{b:.2f}" for a,b in pts), "fill": "none", "stroke": c, "stroke-width": "0.5"}))
        elif kind == "ion_badge":
            ib = _ion_badge_layout(item, ix, iy, iw, ih, font_family)
            if ib["shape"] == "pill":
                g.append(_el("rect", {"x": f"{ib['x']:.2f}", "y": f"{ib['y']:.2f}", "width": f"{ib['w']:.2f}", "height": f"{ib['h']:.2f}", "rx": f"{ib['rx']:.2f}", "ry": f"{ib['rx']:.2f}", "fill": c, "fill-opacity": "0.18", "stroke": c, "stroke-width": "0.5"}))
            else:
                g.append(_el("circle", {"cx": f"{ib['cx']:.2f}", "cy": f"{ib['cy']:.2f}", "r": f"{ib['r']:.2f}", "fill": c, "fill-opacity": "0.18", "stroke": c, "stroke-width": "0.5"}))
            add_text(ib["cx"], ib["baseline_y"], ib["label"], c, ib["font_pt"])
        elif kind in ("electrode_plate", "substrate_block", "membrane_strip"):
            g.append(_el("rect", {"x": f"{ix:.2f}", "y": f"{iy:.2f}", "width": f"{iw:.2f}", "height": f"{ih:.2f}", "rx": "0.8", "fill": c, "fill-opacity": "0.22" if kind == "membrane_strip" else "0.82", "stroke": stroke, "stroke-width": "0.5"}))
            if kind == "membrane_strip":
                for k in range(5):
                    px = ix + iw*(k+0.5)/5
                    g.append(_el("circle", {"cx": f"{px:.2f}", "cy": f"{iy+ih/2:.2f}", "r": f"{min(iw,ih)*0.12:.2f}", "fill": "#FFFFFF", "stroke": stroke, "stroke-width": "0.3"}))
        elif kind == "vessel_2d":
            fraction = item.get("liquid_fill", 0.55)
            outline, liquid = _vessel_geometry(ix, iy, iw, ih, fraction)
            vertices = lambda points: " ".join(f"{px:.2f},{py:.2f}" for px, py in points)
            g.append(_el("polygon", {"data-kind": kind, "points": vertices(outline), "fill": "#EAF3F8", "fill-opacity": "0.45"}))
            if fraction > 0:
                g.append(_el("polygon", {"data-kind": "vessel_liquid", "points": vertices(liquid),
                                        "fill": item.get("liquid_color", "#7DBDD7"), "fill-opacity": "0.55"}))
            g.append(_el("polygon", {"points": vertices(outline), "fill": "none", "stroke": stroke, "stroke-width": "0.45"}))
        elif kind == "nanoparticle_2d":
            label = item.get("label")
            for px, py, r in _nanoparticle_geometry(ix, iy, iw, ih, bool(label)):
                g.append(_el("circle", {"data-kind": kind, "cx": f"{px:.2f}", "cy": f"{py:.2f}", "r": f"{r:.2f}",
                                        "fill": c, "stroke": _darken_hex(c), "stroke-width": "0.25"}))
                g.append(_el("circle", {"cx": f"{px - r * 0.28:.2f}", "cy": f"{py - r * 0.32:.2f}", "r": f"{r * 0.40:.2f}",
                                        "fill": _lighten_hex(c, 0.70), "fill-opacity": "0.65"}))
            add_text(ix + iw / 2, iy + ih * 0.96, label, c)
        elif kind == "energy_level_mini":
            bands, (ax, bottom, top) = _energy_level_geometry(ix, iy, iw, ih)
            for bx, by, bw, bh in bands:
                g.append(_el("rect", {"data-kind": kind, "x": f"{bx:.2f}", "y": f"{by:.2f}",
                                      "width": f"{bw:.2f}", "height": f"{bh:.2f}", "fill": c, "fill-opacity": "0.75"}))
            append_svg_arrow_line(
                g, ax, bottom, ax, top,
                color=c, stroke_width_mm=0.42, head_len_mm=2.10, head_hw_mm=0.74,
            )
        elif kind == "curved_flow":
            append_svg_arrow_quad(
                g, ix, iy + ih, ix + iw * 0.5, iy - ih * 0.5, ix + iw, iy + ih,
                color=c, stroke_width_mm=0.65, head_len_mm=3.25, head_hw_mm=1.14,
            )
        elif kind == "bracket":
            hook = min(iw * 0.28, 3.0)
            g.append(_el("path", {"d": f"M {ix+iw:.2f} {iy:.2f} L {ix:.2f} {iy:.2f} L {ix:.2f} {iy+ih:.2f} L {ix+iw:.2f} {iy+ih:.2f} M {ix:.2f} {iy:.2f} L {ix+hook:.2f} {iy:.2f} M {ix:.2f} {iy+ih:.2f} L {ix+hook:.2f} {iy+ih:.2f}", "fill": "none", "stroke": c, "stroke-width": "0.5"}))
        elif kind == "callout_pill":
            cp = _callout_pill_layout(item, ix, iy, iw, ih, font_family)
            g.append(_el("rect", {"x": f"{cp['x']:.2f}", "y": f"{cp['y']:.2f}", "width": f"{cp['w']:.2f}", "height": f"{cp['h']:.2f}", "rx": f"{cp['rx']:.2f}", "ry": f"{cp['rx']:.2f}", "fill": c, "fill-opacity": "0.12", "stroke": c, "stroke-width": "0.4"}))
            add_text(cp["cx"], cp["baseline_y"], cp["label"], c, cp["font_pt"])
        elif kind == "text_callout":
            align = item.get("align", "center")
            anchor = {"left": "start", "right": "end"}.get(align, "middle")
            tx = ix + (0.8 if align == "left" else iw - 0.8 if align == "right" else iw / 2)
            bg = item.get("bg_color")
            bdr = item.get("border_color")
            has_bg = bool(bg and bg != "none")
            has_bdr = bool(bdr and bdr != "none")
            tc = _text_callout_layout(item, ix, iy, iw, ih)
            if has_bg or has_bdr:
                g.append(_el("rect", {"x": f"{ix:.2f}", "y": f"{tc['draw_y']:.2f}", "width": f"{iw:.2f}", "height": f"{tc['draw_h']:.2f}", "rx": "0.8", "fill": bg if has_bg else "none", "fill-opacity": "0.72" if has_bg else "1.0", "stroke": bdr if has_bdr else "none", "stroke-width": "0.35"}))
            append_svg_rich_text(g, tx, tc["y0"], item["text"], tc["font_pt"], font_tracker, fill=c, anchor=anchor, weight="bold" if item.get("bold") else "normal", font_family=font_family, line_spacing=tc["line_spacing"])
        elif kind == "reaction_profile_mini":
            levels, xs, ys, half_bar, arcs, (ylx, yly) = _reaction_profile_geometry(ix, iy, iw, ih, item)
            fpt = float(item.get("font_pt", 6.0))
            for i, (xx, yy) in enumerate(zip(xs, ys)):
                g.append(_el("line", {"x1": f"{xx - half_bar:.2f}", "y1": f"{yy:.2f}", "x2": f"{xx + half_bar:.2f}", "y2": f"{yy:.2f}", "stroke": c, "stroke-width": "0.52", "stroke-linecap": "round"}))
                append_svg_rich_text(g, xx, yy - 1.4, levels[i], fpt, font_tracker, fill=c, anchor="middle", font_family=font_family)
            for ax1, ay1, acx, acy, ax2, ay2 in arcs:
                g.append(_el("path", {"d": f"M {ax1:.2f} {ay1:.2f} Q {acx:.2f} {acy:.2f} {ax2:.2f} {ay2:.2f}", "fill": "none", "stroke": c, "stroke-width": "0.38", "stroke-dasharray": "1.1,0.8"}))
            append_svg_rich_text(g, ylx, yly, item.get("y_label", "ΔG"), max(6.0, fpt), font_tracker, fill=c, anchor="start", weight="600", font_family=font_family)
        elif kind == "transfer_arc":
            x1, y1, cxp, cyp, x2, y2, lbl_x, lbl_y = _transfer_arc_geometry(x, y, w, h, item)
            tdx, tdy = x2 - cxp, y2 - cyp
            tlen = max(1e-6, math.hypot(tdx, tdy))
            ux, uy = tdx / tlen, tdy / tlen
            ah_len, ah_hw = 1.9, 0.85
            bx, by = x2 - ux * ah_len, y2 - uy * ah_len
            attrs = {"d": f"M {x1:.2f} {y1:.2f} Q {cxp:.2f} {cyp:.2f} {bx:.2f} {by:.2f}", "fill": "none", "stroke": c, "stroke-width": "0.55"}
            if item.get("dashed"): attrs["stroke-dasharray"] = "1.6,1.0"
            g.append(_el("path", attrs))
            head_pts = f"{x2:.2f},{y2:.2f} {bx - uy * ah_hw:.2f},{by + ux * ah_hw:.2f} {bx + uy * ah_hw:.2f},{by - ux * ah_hw:.2f}"
            g.append(_el("polygon", {"points": head_pts, "fill": c, "stroke": "none"}))
            if item.get("label"):
                append_svg_rich_text(g, lbl_x, lbl_y, item["label"], float(item.get("font_pt", 6.0)), font_tracker, fill=c, anchor="middle", weight="600", font_family=font_family)
        elif kind == "molecule_inline":
            lines, labels = _molecule_shapes(item, {}, ix, iy, iw, ih, font_family=font_family)
            for x1, y1, x2, y2, ink, sw in lines:
                g.append(_el("line", {"x1": f"{x1:.2f}", "y1": f"{y1:.2f}", "x2": f"{x2:.2f}", "y2": f"{y2:.2f}", "stroke": ink, "stroke-width": f"{sw:.2f}", "stroke-linecap": "round"}))
            for _sym, label, px, py, pad, font, ink, fill, outline, rx_pad, ry_pad in labels:
                _append_svg_mol_atom_body(g, _sym, px, py, pad, fill, outline, rx_pad, ry_pad, "0.24")
                append_svg_rich_text(g, px, _centered_baseline_y(py, label, font), label, font, font_tracker, fill=ink, anchor="middle", weight="bold", font_family=font_family)


def _has_material_parts(node):
    if node["generator"] != "schematic_scene":
        return False
    params = node.get("params", {})
    return "stage_track" in params or any(item["kind"] in COMPOSITE_ITEM_PARAMETERS for item in params.get("items", []))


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
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
    font_family: str = DEFAULT_FONT_FAMILY,
    placement_id: Optional[str] = None,
) -> ET.Element:
    ff = normalize_font_family(font_family)
    is_25d = modality == "2.5d"
    cx, s = x + w * 0.5, min(w, h)
    coupled = _is_coupled_interface_group(group, obj_map)
    member_gens = [obj_map[oid]["generator"] for oid in group["member_object_ids"]]
    kind_label = "solid_liquid_interface" if coupled else ",".join(member_gens)
    vector_id = placement_id if "external_svg" in member_gens and placement_id else group["group_id"]
    g = _el("g", {"id": f"vec2d_{vector_id}", "data-kind": kind_label, "data-modality": modality})

    skip_generic_shadow = (
        not coupled
        and len(member_gens) == 1
        and (member_gens[0] in ("molecule_2d", "membrane_bilayer", "band_alignment", "energy_profile", "catalytic_cycle", "external_svg")
             or member_gens[0].startswith("ext:") or _has_material_parts(obj_map[group["member_object_ids"][0]]))
    )
    if is_25d and not skip_generic_shadow:
        g.append(
            _el(
                "ellipse",
                {
                    "cx": f"{cx:.2f}",
                    "cy": f"{y + h * 0.87:.2f}",
                    "rx": f"{s * 0.32:.2f}",
                    "ry": f"{min(h * 0.038, s * 0.052):.2f}",
                    "fill": "#94A3B8",
                    "fill-opacity": "0.22",
                },
            )
        )

    if coupled:
        y_sub = y + h * 0.72
        zone_x, zone_y, zone_s = _coupled_active_zone(x, y, w, h)
        # Render actual members in interface layer order so replaced members (e.g. molecule_2d) are NEVER dropped!
        members = [obj_map[oid] for oid in group["member_object_ids"]]
        for _m in members:
            assert_generator_valid(_m["generator"], _m.get("params", {}))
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
                cg = _core_shell_2d_radii(mp, s * 0.20)
                cy_cs = y_sub - cg["rmax"] * 0.85
                if cg["coating_r"] > 0.0:
                    member_g.append(_el("circle", {"data-core-shell": "coating", "cx": f"{cx:.2f}", "cy": f"{cy_cs:.2f}", "r": f"{cg['coating_r']:.2f}", "fill": "#A7D3F5", "fill-opacity": "0.45", "stroke": "#3B82F6", "stroke-width": "0.35"}))
                if cg["shell_r"] > 0.0:
                    member_g.append(_el("circle", {"data-core-shell": "shell", "cx": f"{cx:.2f}", "cy": f"{cy_cs:.2f}", "r": f"{cg['shell_r']:.2f}", "fill": colors.get(mp.get("shell_color_key", "carbon_shell"), "#3D5A80"), "stroke": "#1E293B", "stroke-width": "0.4"}))
                member_g.append(_el("circle", {"data-core-shell": "core", "cx": f"{cx:.2f}", "cy": f"{cy_cs:.2f}", "r": f"{cg['core_r']:.2f}", "fill": colors.get(mp.get("core_color_key", "core_material"), "#C95B3C"), "stroke": "#7F1D1D", "stroke-width": "0.35"}))
            else:
                _render_svg_single_member(
                    member_g, m, group["camera"], colors,
                    zone_x, zone_y, zone_s, zone_s,
                    is_25d=is_25d, evidence_map=evidence_map, entity_map=entity_map, base_dir=base_dir,
                    font_family=ff, placement_id=placement_id or vector_id,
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
        if obj_map[oid]["generator"] == "external_svg":
            params = obj_map[oid]["params"]
            inspection = load_external_svg(params, base_dir, repr((vector_id, oid)))
            place_external_svg(inspection, params, (x, y, w, h))
            panel = ET.SubElement(g, "g", {
                "id": f"external_svg_{vector_id}_{oid}",
                "data-external-svg": "true",
                "data-object-id": oid,
                "data-placement-id": vector_id,
                "data-plotting-tool": params["plotting_tool"],
                "data-svg-sha256": params["svg_sha256"],
                "data-editability-svg": "vector_inline",
                "data-editability-pptx": "whole_panel_movable",
                "data-text-mode": inspection.text_mode,
                "data-text-editability-verified": str(inspection.text_editability_verified).lower(),
            })
            panel.append(inspection.root)
            continue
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
            ext_map=ext_map,
            allow_extensions=allow_extensions,
            trust_mode=trust_mode,
            approval_registry_path=approval_registry_path,
            font_family=ff, placement_id=placement_id or vector_id,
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
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
    font_family: str = DEFAULT_FONT_FAMILY,
    dpi: int = 300,
) -> None:
    ff = normalize_font_family(font_family)
    is_25d = modality == "2.5d"
    cx, cy, s = x + w * 0.5, y + h * 0.52, min(w, h)

    def _rect(rx, ry, rw, rh, fill, stroke=None, alpha=1.0, rounded=False, sw=0.6, name=None):
        sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE, Mm(rx), Mm(ry), Mm(rw), Mm(rh))
        if name:
            sh.name = name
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

    def _oval(ocx, ocy, rad, fill, stroke=None, alpha=1.0, sw=0.6, name=None):
        sh = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(ocx - rad), Mm(ocy - rad), Mm(2 * rad), Mm(2 * rad))
        if name:
            sh.name = name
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

    def _ellipse(ecx, ecy, erx, ery, fill, stroke=None, alpha=1.0, sw=0.5, name=None):
        sh = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(ecx - erx), Mm(ecy - ery), Mm(2 * erx), Mm(2 * ery))
        if name:
            sh.name = name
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

    def _mol_atom_body(px, py, pad, fill, stroke, rx_pad, ry_pad, sw_pt, name):
        expanded = rx_pad > pad + 0.05 or ry_pad > pad + 0.05
        if stroke is not None:
            if expanded:
                rx_s = max(pad, rx_pad)
                ry_s = max(pad, ry_pad)
                sh = slide.shapes.add_shape(
                    MSO_SHAPE.ROUNDED_RECTANGLE,
                    Mm(px - rx_s), Mm(py - ry_s), Mm(2.0 * rx_s), Mm(2.0 * ry_s),
                )
                sh.name = name
                try:
                    sh.adjustments[0] = 0.5
                except Exception:
                    pass
                strip_pptx_shadow(sh)
                sh.fill.solid()
                sh.fill.fore_color.rgb = RGBColor(*_hex_rgb(fill))
                sh.line.color.rgb = RGBColor(*_hex_rgb(stroke))
                sh.line.width = Pt(sw_pt)
            else:
                _oval(px, py, pad, fill, stroke=stroke, sw=sw_pt, name=name)
        else:
            if expanded:
                _ellipse(px, py, rx_pad, ry_pad, fill, stroke=None, sw=0.0, name=name)
            else:
                _oval(px, py, pad, fill, stroke=None, sw=0.0, name=name)

    def _poly(points, fill, stroke=None, alpha=1.0, sw=0.6, name=None):
        # `build_freeform` rounds local coordinates to integers, so use 0.01 mm local units
        # (scale = 360 EMU per unit) instead of bare mm to avoid 0.5 mm vertex snapping.
        local_per_mm = 100.0
        builder = slide.shapes.build_freeform(
            points[0][0] * local_per_mm, points[0][1] * local_per_mm, scale=Mm(1) / local_per_mm
        )
        builder.add_line_segments(
            [(px * local_per_mm, py * local_per_mm) for px, py in points[1:]], close=True
        )
        sh = builder.convert_to_shape()
        if name:
            sh.name = name
        strip_pptx_shadow(sh)
        if fill is None:
            sh.fill.background()
        else:
            sh.fill.solid()
            sh.fill.fore_color.rgb = RGBColor(*_hex_rgb(fill))
            if alpha < 0.999:
                _set_alpha(sh, alpha)
        if stroke:
            sh.line.color.rgb = RGBColor(*_hex_rgb(stroke))
            sh.line.width = Pt(sw)
        else:
            sh.line.fill.background()
        return sh

    def _line(x1, y1, x2, y2, stroke="#334155", sw=0.8, dashed=False, name=None, round_cap=False):
        ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(x1), Mm(y1), Mm(x2), Mm(y2))
        if name:
            ln.name = name
        strip_pptx_shadow(ln)
        ln.line.color.rgb = RGBColor(*_hex_rgb(stroke))
        ln.line.width = Pt(sw)
        ln_el = ln.line._get_or_add_ln()
        if round_cap:
            # ECMA-376 DrawingML ST_LineCap enum: "rnd" | "sq" | "flat" ("round" corrupts PPTX in PowerPoint)
            ln_el.set("cap", "rnd")
        if dashed:
            lxml_et.SubElement(ln_el, "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")
        return ln

    coupled_pptx = _is_coupled_interface_group(group, obj_map)
    member_gens_pptx = [obj_map[oid]["generator"] for oid in group["member_object_ids"]]
    skip_generic_shadow_pptx = (
        not coupled_pptx
        and len(member_gens_pptx) == 1
        and (member_gens_pptx[0] in ("molecule_2d", "membrane_bilayer", "band_alignment", "energy_profile", "catalytic_cycle")
             or member_gens_pptx[0].startswith("ext:") or _has_material_parts(obj_map[group["member_object_ids"][0]]))
    )
    if is_25d and not skip_generic_shadow_pptx:
        _ellipse(cx, y + h * 0.87, s * 0.32, min(h * 0.038, s * 0.052), "#94A3B8", None, alpha=0.22)

    def _render_pptx_member(node: Dict[str, Any], mx: float, my: float, mw: float, mh: float) -> None:
        mcx, mcy, ms = mx + mw * 0.5, my + mh * 0.52, min(mw, mh)
        gen = node["generator"]
        p0 = node.get("params", {})
        if gen == "schematic_scene":
            def add_txt(tx, ty, text, col="#334155", size=7.0):
                if not text: return
                tb=slide.shapes.add_textbox(Mm(tx-10), Mm(ty-2.4), Mm(20), Mm(5)); tb.name=f"schematic_label_{node['object_id']}"
                tb.text_frame.margin_left=tb.text_frame.margin_right=Mm(0.2)
                tb.text_frame.margin_top=tb.text_frame.margin_bottom=0
                add_pptx_rich_text(tb.text_frame, str(text), float(size), [], color_hex=col, bold=True, align=PP_ALIGN.CENTER, font_family=ff)
            if "stage_track" in p0:
                parts, track_top = _stage_track(p0["stage_track"], mx, my, mw, mh)
                _pptx_vector_parts(slide, parts, f"continuous_stage_{node['object_id']}")
                mh *= track_top - .045
            for index, item in enumerate(p0.get("items", [])):
                kind=item["kind"]; ix,iy,iw,ih=_schematic_item_box(item, mx, my, mw, mh); c=item.get("color", "#334155"); rgb=RGBColor(*_hex_rgb(c))
                if kind in COMPOSITE_ITEM_PARAMETERS:
                    name = f"schematic_{node['object_id']}_{kind}_{index}"
                    _pptx_vector_parts(slide, _composite_parts(item, (ix, iy, iw, ih)), name)
                    if item.get("label"):
                        baseline = iy + ih - min(.6, ih * .04)
                        tb = slide.shapes.add_textbox(Mm(ix), Mm(baseline - 2.1), Mm(iw), Mm(3.4))
                        tb.name = f"{name}_label"
                        tf = tb.text_frame
                        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                        add_pptx_rich_text(tf, item["label"], 7., [], color_hex="#334155", bold=True,
                                          align=PP_ALIGN.CENTER, font_family=ff)
                elif kind in EDITORIAL_ITEM_PARAMETERS:
                    name = f"schematic_{node['object_id']}_{kind}_{index}"
                    parts, texts, lines = _editorial_geometry(item, (ix, iy, iw, ih))
                    _pptx_vector_parts(slide, parts, name)
                    for line_index, (x1, y1, x2, y2, stroke_color, width, dashed, arrow) in enumerate(lines):
                        ln = _line(x1, y1, x2, y2, stroke_color, sw=width * 72.0 / 25.4,
                                   dashed=dashed, name=f"{name}_line_{line_index}", round_cap=True)
                        if arrow:
                            lxml_et.SubElement(ln.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd", {"type": "triangle"})
                    for text_index, (tx, ty, text, size, text_color, anchor, bold) in enumerate(texts):
                        align = PP_ALIGN.LEFT if anchor == "start" else PP_ALIGN.RIGHT if anchor == "end" else PP_ALIGN.CENTER
                        width_mm = max(10.0, iw * (0.86 if anchor == "middle" else 0.9))
                        left = tx - width_mm / 2 if anchor == "middle" else (tx if anchor == "start" else tx - width_mm)
                        tb = slide.shapes.add_textbox(Mm(left), Mm(ty - 2.4), Mm(width_mm), Mm(5.0))
                        tb.name = f"{name}_text_{text_index}"
                        tf = tb.text_frame
                        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                        tf.word_wrap = False
                        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                        add_pptx_rich_text(tf, text, size, [], color_hex=text_color, bold=bold,
                                          align=align, font_family=ff)
                elif kind == "callout_pill":
                    cp = _callout_pill_layout(item, ix, iy, iw, ih, ff)
                    sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(cp["x"]), Mm(cp["y"]), Mm(cp["w"]), Mm(cp["h"]))
                    sh.name = f"schematic_{node['object_id']}_callout_pill"
                    try:
                        sh.adjustments[0] = 0.5
                    except Exception:
                        pass
                    strip_pptx_shadow(sh)
                    sh.fill.solid()
                    sh.fill.fore_color.rgb = rgb
                    _set_alpha(sh, 0.12)
                    sh.line.color.rgb = rgb
                    sh.line.width = Pt(0.4 * 72.0 / 25.4)
                    if cp["label"]:
                        tb = slide.shapes.add_textbox(Mm(cp["x"]), Mm(cp["y"]), Mm(cp["w"]), Mm(cp["h"]))
                        tb.name = f"schematic_label_{node['object_id']}"
                        tb.text_frame.margin_left = tb.text_frame.margin_right = tb.text_frame.margin_top = tb.text_frame.margin_bottom = 0
                        tb.text_frame.word_wrap = False
                        tb.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
                        add_pptx_rich_text(tb.text_frame, cp["label"], cp["font_pt"], [], color_hex=c, bold=True, align=PP_ALIGN.CENTER, font_family=ff)
                elif kind in ("electrode_plate","substrate_block","membrane_strip"):
                    sh=slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(ix), Mm(iy), Mm(iw), Mm(ih)); sh.name=f"schematic_{node['object_id']}_{kind}"; strip_pptx_shadow(sh); sh.fill.solid(); sh.fill.fore_color.rgb=rgb; _set_alpha(sh, 0.22 if kind=="membrane_strip" else 0.82); sh.line.color.rgb=rgb; sh.line.width=Pt(0.55)
                    if kind=="membrane_strip":
                        pr = min(iw, ih) * 0.12
                        for k in range(5):
                            px = ix + iw * (k + 0.5) / 5.0
                            pore = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(px - pr), Mm(iy + ih * 0.5 - pr), Mm(pr * 2.0), Mm(pr * 2.0))
                            pore.name = f"schematic_{node['object_id']}_membrane_pore_{k}"
                            strip_pptx_shadow(pore)
                            pore.fill.solid()
                            pore.fill.fore_color.rgb = RGBColor(255, 255, 255)
                            pore.line.color.rgb = rgb
                            pore.line.width = Pt(0.55)
                elif kind in ("electron_arrow","electric_field"):
                    n=int(item.get("count",3 if kind=="electric_field" else 1))
                    for j in range(max(1,n)):
                        yy=iy+ih*(j+.5)/max(1,n); ln=slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(ix), Mm(yy), Mm(ix+iw), Mm(yy)); ln.name=f"schematic_{node['object_id']}_{kind}_{j}"; strip_pptx_shadow(ln); ln.line.color.rgb=rgb; ln.line.width=Pt(0.8); lxml_et.SubElement(ln.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd").set("type", "triangle")
                elif kind == "photon_wave":
                    label = item.get("label")
                    pts, end = _photon_geometry(ix, iy, iw, ih, bool(label))
                    for j, (start, stop) in enumerate(zip(pts, pts[1:])):
                        line = _line(*start, *stop, c, sw=1.28, name=f"schematic_{node['object_id']}_photon_{j}", round_cap=True)
                        strip_pptx_shadow(line)
                    arrow = _line(*pts[-1], *end, c, sw=1.28, name=f"schematic_{node['object_id']}_photon_arrow")
                    strip_pptx_shadow(arrow)
                    lxml_et.SubElement(arrow.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd", {"type": "triangle"})
                    add_txt(ix + iw / 2, iy + ih * 0.29 - 0.85, label, c)
                elif kind == "thermal_waves":
                    for j in range(3):
                        xx=ix+iw*(0.2+j*0.3); pts=[(xx+ih*.22*math.sin(i*math.pi/4), iy+ih*i/8.0) for i in range(9)]
                        for k in range(len(pts)-1):
                            ln=slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(pts[k][0]), Mm(pts[k][1]), Mm(pts[k+1][0]), Mm(pts[k+1][1])); ln.name=f"schematic_{node['object_id']}_thermal_{j}_{k}"; strip_pptx_shadow(ln); ln.line.color.rgb=rgb; ln.line.width=Pt(0.85)
                elif kind == "curved_flow":
                    p0x, p0y = ix, iy + ih
                    cpx, cpy = ix + iw * 0.5, iy - ih * 0.5
                    p2x, p2y = ix + iw, iy + ih
                    cpts = [((1 - t) ** 2 * p0x + 2 * (1 - t) * t * cpx + t ** 2 * p2x,
                             (1 - t) ** 2 * p0y + 2 * (1 - t) * t * cpy + t ** 2 * p2y)
                            for t in (i / 12.0 for i in range(13))]
                    for j in range(len(cpts) - 1):
                        ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(cpts[j][0]), Mm(cpts[j][1]), Mm(cpts[j+1][0]), Mm(cpts[j+1][1]))
                        ln.name = f"schematic_{node['object_id']}_{kind}_{j}"
                        strip_pptx_shadow(ln)
                        ln.line.color.rgb = rgb
                        ln.line.width = Pt(1.1)
                        if j == len(cpts) - 2:
                            lxml_et.SubElement(ln.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd", {"type": "triangle"})
                elif kind == "ion_badge":
                    ib = _ion_badge_layout(item, ix, iy, iw, ih, ff)
                    sh_type = MSO_SHAPE.ROUNDED_RECTANGLE if ib["shape"] == "pill" else MSO_SHAPE.OVAL
                    sh = slide.shapes.add_shape(sh_type, Mm(ib["x"]), Mm(ib["y"]), Mm(ib["w"]), Mm(ib["h"]))
                    sh.name = f"schematic_{node['object_id']}_ion"
                    if ib["shape"] == "pill":
                        try:
                            sh.adjustments[0] = 0.5
                        except Exception:
                            pass
                    strip_pptx_shadow(sh)
                    sh.fill.solid()
                    sh.fill.fore_color.rgb = rgb
                    _set_alpha(sh, 0.18)
                    sh.line.color.rgb = rgb
                    sh.line.width = Pt(0.5 * 72.0 / 25.4)
                    tb = slide.shapes.add_textbox(Mm(ib["x"]), Mm(ib["y"]), Mm(ib["w"]), Mm(ib["h"]))
                    tb.name = f"schematic_label_{node['object_id']}"
                    tb.text_frame.margin_left = tb.text_frame.margin_right = tb.text_frame.margin_top = tb.text_frame.margin_bottom = 0
                    tb.text_frame.word_wrap = False
                    tb.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
                    add_pptx_rich_text(tb.text_frame, ib["label"], ib["font_pt"], [], color_hex=c, bold=True, align=PP_ALIGN.CENTER, font_family=ff)
                elif kind == "vessel_2d":
                    fraction = item.get("liquid_fill", 0.55)
                    outline, liquid = _vessel_geometry(ix, iy, iw, ih, fraction)
                    name = f"schematic_{node['object_id']}_vessel"
                    _poly(outline, "#EAF3F8", alpha=0.45, name=name)
                    if fraction > 0:
                        _poly(liquid, item.get("liquid_color", "#7DBDD7"), alpha=0.55, name=f"{name}_liquid")
                    stroke = item.get("stroke", c)
                    _poly(outline, None, None if stroke == "none" else stroke, sw=1.28, name=f"{name}_outline")
                elif kind == "nanoparticle_2d":
                    label = item.get("label")
                    name = f"schematic_{node['object_id']}_{kind}"
                    for j, (px, py, r) in enumerate(_nanoparticle_geometry(ix, iy, iw, ih, bool(label))):
                        _oval(px, py, r, c, _darken_hex(c), sw=0.71, name=f"{name}_{j}")
                        _oval(px - r * 0.28, py - r * 0.32, r * 0.40, _lighten_hex(c, 0.70),
                              alpha=0.65, name=f"{name}_highlight_{j}")
                    add_txt(ix + iw / 2, iy + ih * 0.96 - 0.85, label, c)
                elif kind == "energy_level_mini":
                    name = f"schematic_{node['object_id']}_{kind}"
                    bands, (ax, bottom, top) = _energy_level_geometry(ix, iy, iw, ih)
                    for j, band in enumerate(bands):
                        _rect(*band, c, alpha=0.75, name=f"{name}_band_{j}")
                    arrow = _line(ax, bottom, ax, top, c, sw=1.19, name=f"{name}_transition")
                    strip_pptx_shadow(arrow)
                    lxml_et.SubElement(arrow.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd", {"type": "triangle"})
                elif kind=="bracket":
                    for x1,y1,x2,y2,suffix in ((ix+iw,iy,ix,iy,"top"),(ix,iy,ix,iy+ih,"side"),(ix,iy+ih,ix+iw,iy+ih,"bottom"),(ix,iy,ix+min(iw*.28,3),iy,"top_hook"),(ix,iy+ih,ix+min(iw*.28,3),iy+ih,"bottom_hook")):
                        ln=slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(x1), Mm(y1), Mm(x2), Mm(y2)); ln.name=f"schematic_{node['object_id']}_bracket_{suffix}"; strip_pptx_shadow(ln); ln.line.color.rgb=rgb; ln.line.width=Pt(.85)
                elif kind == "text_callout":
                    align = item.get("align", "center"); pa = {"left": PP_ALIGN.LEFT, "right": PP_ALIGN.RIGHT}.get(align, PP_ALIGN.CENTER)
                    tc = _text_callout_layout(item, ix, iy, iw, ih)
                    tb = slide.shapes.add_textbox(Mm(ix), Mm(tc["draw_y"]), Mm(iw), Mm(tc["draw_h"])); tb.name = f"schematic_{node['object_id']}_text_callout"
                    tb.text_frame.margin_left = tb.text_frame.margin_right = Mm(0.8); tb.text_frame.margin_top = tb.text_frame.margin_bottom = 0
                    tb.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
                    bg = item.get("bg_color")
                    bdr = item.get("border_color")
                    if bg and bg != "none":
                        tb.fill.solid(); tb.fill.fore_color.rgb = RGBColor(*_hex_rgb(bg)); _set_alpha(tb, 0.72)
                    else:
                        tb.fill.background()
                    if bdr and bdr != "none":
                        tb.line.color.rgb = RGBColor(*_hex_rgb(bdr)); tb.line.width = Pt(0.75)
                    else:
                        tb.line.fill.background()
                    add_pptx_rich_text(tb.text_frame, item["text"], tc["font_pt"], [], color_hex=c, bold=bool(item.get("bold")), align=pa, font_family=ff, line_spacing=tc["line_spacing"] if tc["n_lines"] > 1 else None)
                elif kind == "reaction_profile_mini":
                    levels, xs, ys, half_bar, arcs, (ylx, yly) = _reaction_profile_geometry(ix, iy, iw, ih, item)
                    fpt = float(item.get("font_pt", 6.0))
                    for i, (xx, yy) in enumerate(zip(xs, ys)):
                        _line(xx - half_bar, yy, xx + half_bar, yy, c, sw=1.1, round_cap=True, name=f"schematic_{node['object_id']}_profile_level_{i}")
                        add_txt(xx, yy - 1.8, levels[i], c, size=fpt)
                    for i, (ax1, ay1, acx, acy, ax2, ay2) in enumerate(arcs):
                        pts = [((1-t)**2*ax1 + 2*(1-t)*t*acx + t*t*ax2, (1-t)**2*ay1 + 2*(1-t)*t*acy + t*t*ay2) for t in (j/12 for j in range(13))]
                        for j in range(12):
                            _line(*pts[j], *pts[j+1], c, sw=.75, dashed=True, name=f"schematic_{node['object_id']}_profile_barrier_{i}_{j}")
                    yl_tb = slide.shapes.add_textbox(Mm(ylx), Mm(yly - 2.4), Mm(max(12.0, iw * 0.25)), Mm(5.0))
                    yl_tb.name = f"schematic_{node['object_id']}_profile_ylabel"
                    yl_tb.text_frame.margin_left = yl_tb.text_frame.margin_right = yl_tb.text_frame.margin_top = yl_tb.text_frame.margin_bottom = 0
                    yl_tb.text_frame.word_wrap = False
                    add_pptx_rich_text(yl_tb.text_frame, str(item.get("y_label", "ΔG")), max(6.0, fpt), [], color_hex=c, bold=True, align=PP_ALIGN.LEFT, font_family=ff)
                elif kind == "transfer_arc":
                    x1, y1, cxp, cyp, x2, y2, lbl_x, lbl_y = _transfer_arc_geometry(mx, my, mw, mh, item)
                    pts = [((1-t)**2*x1 + 2*(1-t)*t*cxp + t*t*x2, (1-t)**2*y1 + 2*(1-t)*t*cyp + t*t*y2) for t in (j/12 for j in range(13))]
                    for j in range(12):
                        ln = _line(*pts[j], *pts[j+1], c, sw=1.1, dashed=bool(item.get("dashed")), name=f"schematic_{node['object_id']}_transfer_arc_{j}")
                        if j == 11:
                            lxml_et.SubElement(ln.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd", {"type": "triangle"})
                    if item.get("label"):
                        add_txt(lbl_x, lbl_y, item["label"], c, size=float(item.get("font_pt", 6.0)))
                elif kind=="molecule_inline":
                    lines, labels = _molecule_shapes(item, {}, ix, iy, iw, ih, font_family=ff)
                    for x1, y1, x2, y2, ink, sw in lines:
                        _line(x1, y1, x2, y2, ink, sw=sw/0.3528, round_cap=True, name=f"schematic_{node['object_id']}_mol_bond")
                    for _sym, label, px, py, pad, font, ink, fill, outline, rx_pad, ry_pad in labels:
                        pad_name = f"schematic_{node['object_id']}_mol_{_sym}_pad"
                        _mol_atom_body(px, py, pad, fill, outline, rx_pad, ry_pad, 0.5, pad_name)
                        tb_w = max(pad * 4.0, rx_pad * 2.6)
                        tb_h = max(pad * 1.9, ry_pad * 2.2)
                        tb = slide.shapes.add_textbox(Mm(px - tb_w * 0.5), Mm(py - tb_h * 0.5), Mm(tb_w), Mm(tb_h))
                        tb.name = f"schematic_{node['object_id']}_mol_{_sym}"
                        tb.text_frame.margin_left = tb.text_frame.margin_right = tb.text_frame.margin_top = tb.text_frame.margin_bottom = 0
                        tb.text_frame.word_wrap = False
                        tb.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
                        add_pptx_rich_text(tb.text_frame, label, font, [], color_hex=ink, bold=True, align=PP_ALIGN.CENTER, font_family=ff)
            return

        if uses_diagram_shapes(gen, p0):
            assert_generator_valid(gen,p0)
            for i,(kind,coords,fill) in enumerate(diagram_shapes(node,colors,mcx,mcy,ms,is_25d)):
                name = f"section_{node['object_id']}_{i}"
                if kind=="circle":
                    _oval(*coords,fill,name=name)
                else:
                    _poly(coords,fill,name=name)
            return
        if isinstance(gen, str) and gen.startswith("ext:"):
            from sci_fig.backends.extension_runner import run_extension_script

            ext_id = gen[4:]
            if not ext_map or ext_id not in ext_map:
                raise ValueError(f"EXT_UNKNOWN generator '{gen}' not found in extensions[]")
            ext_res = run_extension_script(
                ext_map[ext_id],
                p0,
                int(node.get("seed", 42)),
                colors,
                base_dir or Path("."),
                allow_extensions=allow_extensions,
                trust_mode=trust_mode,
                approval_registry_path=approval_registry_path,
            )
            prims = ext_res.get("svg_primitives") or []
            if not prims:
                raise ValueError(
                    f"EXT_NO_2D_REPRESENTATION extension '{ext_id}' returned no svg_primitives for 2D/2.5D rendering"
                )
            use_u_p = bool(ext_res.get("preserve_aspect", False)) and abs(mw - mh) > 1e-3
            ox_p = mx + (mw - ms) * 0.5 if use_u_p else mx
            oy_p = my + (mh - ms) * 0.5 if use_u_p else my
            ew_p = ms if use_u_p else mw
            eh_p = ms if use_u_p else mh
            for idx_p, prm in enumerate(prims):
                kind = str(prm["type"]).lower()
                fill_c = _ext_color_resolve(prm.get("fill_key"), colors, "none")
                stroke_c = _ext_color_resolve(prm.get("stroke_key"), colors, "none")
                sw_pt = float(prm.get("stroke_width_mm", 0.35)) * 72.0 / 25.4
                op = float(prm.get("opacity", 1.0))
                fill_arg = None if fill_c == "none" else fill_c
                stroke_arg = None if stroke_c == "none" else stroke_c
                nm = f"ext_{node['object_id']}_{idx_p}"
                if kind == "circle":
                    _oval(ox_p + float(prm["cx"]) * ew_p, oy_p + float(prm["cy"]) * eh_p, float(prm["r"]) * ms, fill_arg or "#FFFFFF", stroke_arg, alpha=op if fill_arg else 0.0, sw=sw_pt, name=nm)
                elif kind == "ellipse":
                    _ellipse(ox_p + float(prm["cx"]) * ew_p, oy_p + float(prm["cy"]) * eh_p, float(prm["rx"]) * ew_p, float(prm["ry"]) * eh_p, fill_arg or "#FFFFFF", stroke_arg, alpha=op if fill_arg else 0.0, sw=sw_pt, name=nm)
                elif kind == "rect":
                    _rect(ox_p + float(prm["x"]) * ew_p, oy_p + float(prm["y"]) * eh_p, float(prm["w"]) * ew_p, float(prm["h"]) * eh_p, fill_arg or "#FFFFFF", stroke_arg, alpha=op if fill_arg else 0.0, rounded=bool(prm.get("rx")), sw=sw_pt, name=nm)
                elif kind == "line":
                    _line(ox_p + float(prm["x1"]) * ew_p, oy_p + float(prm["y1"]) * eh_p, ox_p + float(prm["x2"]) * ew_p, oy_p + float(prm["y2"]) * eh_p, stroke_arg or "#334155", sw=sw_pt, name=nm, round_cap=True)
                elif kind == "polygon":
                    pts_mm = [(ox_p + float(pt[0]) * ew_p, oy_p + float(pt[1]) * eh_p) for pt in prm["points"]]
                    if len(pts_mm) >= 3:
                        _poly(pts_mm, fill_arg or "#FFFFFF", stroke_arg, alpha=op if fill_arg else 0.0, sw=sw_pt, name=nm)
                elif kind in ("polyline", "path"):
                    pts_mm = [(ox_p + float(pt[0]) * ew_p, oy_p + float(pt[1]) * eh_p) for pt in (prm.get("points") or [])]
                    if kind == "path" and prm.get("closed") and len(pts_mm) >= 3 and fill_arg:
                        _poly(pts_mm, fill_arg, stroke_arg, alpha=op, sw=sw_pt, name=nm)
                    else:
                        for j in range(len(pts_mm) - 1):
                            _line(pts_mm[j][0], pts_mm[j][1], pts_mm[j + 1][0], pts_mm[j + 1][1], stroke_arg or "#334155", sw=sw_pt, name=f"{nm}_{j}", round_cap=True)
            return

        assert_generator_valid(gen, p0)

        if gen == "beaker_liquid":
            c_liq = colors.get(p0.get("liquid_color_key", "precursor_liquid"), "#4C9BE8")
            bl = _beaker_2d_layout(p0, mx, my, mw, mh, is_25d)
            bw, bh, bx, by = bl["bw"], bl["bh"], bl["bx"], bl["by"]
            pad = bl["pad_x"]
            _rect(bx, by, bw, bh, "#E8F4FD", "#334155", alpha=0.25, rounded=True, sw=0.8)
            if bl["has_liquid"]:
                _rect(
                    bx + pad, bl["liq_top"], bw - 2.0 * pad,
                    max(0.15, bl["inner_bottom"] - bl["liq_top"]),
                    c_liq, None, alpha=0.72,
                )
                if is_25d:
                    _ellipse(bl["cx"], bl["liq_top"], bw * 0.48, bl["surface_ry"], _lighten_hex(c_liq, 0.35), _darken_hex(c_liq, 0.78), alpha=0.85, sw=0.5)
            if is_25d:
                _ellipse(bl["cx"], by, bw * 0.50, bl["s"] * 0.048, "#F0F9FF", "#334155", alpha=0.35, sw=0.6)
            stb = bl["stir"]
            _rect(stb["x"], stb["y"], stb["w"], stb["h"], "#F8FAFC", "#64748B", rounded=True, sw=0.4)

        elif gen == "core_shell_cutaway":
            cg = _core_shell_2d_radii(p0, ms * 0.36)
            rmax = cg["rmax"]
            if cg["coating_r"] > 0.0:
                _oval(mcx, mcy, cg["coating_r"], "#A7D3F5", "#3B82F6", alpha=0.45, name=f"core_shell_{node['object_id']}_coating")
            if cg["shell_r"] > 0.0:
                _oval(mcx, mcy, cg["shell_r"], colors.get(p0.get("shell_color_key", "carbon_shell"), "#3D5A80"), "#1E293B", sw=0.7, name=f"core_shell_{node['object_id']}_shell")
            _oval(mcx, mcy, cg["core_r"], colors.get(p0.get("core_color_key", "core_material"), "#C95B3C"), "#7F1D1D", name=f"core_shell_{node['object_id']}_core")
            if is_25d:
                _ellipse(mcx - rmax * 0.20, mcy - rmax * 0.24, rmax * 0.22, rmax * 0.12, "#FFFFFF", None, alpha=0.30)
                if bool(p0.get("cut_octant", True)):
                    shell_r = cg["shell_outer_r"]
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
            slab = layout["slab"]
            slab_sw_pt = layout["slab_stroke"] * 72.0 / 25.4
            if slab is not None:
                if is_25d:
                    for face_key, fill_hex in (
                        ("right", _darken_hex(base_col, 0.82)),
                        ("front", _darken_hex(base_col, 0.65)),
                        ("top", _lighten_hex(base_col, 0.18)),
                    ):
                        _poly(slab[face_key], fill_hex, "#1E293B", sw=slab_sw_pt, name=f"slab_{node['object_id']}_{face_key}")
                else:
                    bx, by, bw, bh = slab["bbox"]
                    _rect(bx, by, bw, bh, base_col, "#1E293B", rounded=True, sw=slab_sw_pt, name=f"slab_{node['object_id']}_top")
            pr = layout["pr"]
            rh = layout["rod_h"]
            shape = layout["shape"]
            sw_mm = layout["stroke"]
            rsw_mm = layout["rect_stroke"]
            csw_mm = layout["cap_stroke"]
            sw_pt = sw_mm * 72.0 / 25.4
            rsw_pt = rsw_mm * 72.0 / 25.4
            csw_pt = csw_mm * 72.0 / 25.4
            dark = _darken_hex(col, 0.65)
            for it in layout["items"]:
                px = it["px"]
                rb = it["row_base_y"]
                pname = f"particle_{node['object_id']}_{it['ix']}_{it['iy']}"
                if shape in ("cylinder", "nanorod"):
                    _rect(px - pr + rsw_mm * 0.5, rb - rh + rsw_mm * 0.5, pr * 2 - rsw_mm, rh - rsw_mm, col, dark, rounded=True, sw=rsw_pt, name=pname)
                    if is_25d:
                        eryth = max(1e-6, layout["cap_px"] - csw_mm * 0.5)
                        _ellipse(px, rb - rh, max(1e-6, pr - csw_mm * 0.5), eryth, _lighten_hex(col, 0.30), dark, sw=csw_pt, name=f"particle_cap_{node['object_id']}_{it['ix']}_{it['iy']}")
                elif shape == "cube":
                    cube_side = 1.8 * pr
                    _rect(px - 0.9 * pr + rsw_mm * 0.5, rb - cube_side + rsw_mm * 0.5, cube_side - rsw_mm, cube_side - rsw_mm, col, dark, sw=rsw_pt, name=pname)
                else:
                    _oval(px, it["py"], pr - sw_mm * 0.5, col, dark, sw=sw_pt, name=pname)

        elif gen == "membrane_bilayer":
            layout = _membrane_2d_layout(p0, mx, my, mw, mh)
            n_lipids = layout["n_lipids"]
            head_col = colors.get(p0.get("head_color_key", "membrane_head"), "#E6A8C8")
            tail_col = colors.get(p0.get("tail_color_key", "membrane_tail"), "#B7798B")
            hr = layout["head_fill_r"]
            h_sw = layout["head_stroke"]
            sw = layout["tail_stroke"]
            mid = layout["mid_y"]
            organic = bool(p0.get("organic_style", False))
            undul_px = float(p0.get("undulation", 0.12 if organic else 0.0)) * layout["scale"] if organic else 0.0
            for i in range(n_lipids):
                hx = layout["centers"][i]
                dy_wave = undul_px * math.sin(math.pi * (i / float(max(1, n_lipids - 1)) * 2.0 - 1.0)) if organic else 0.0
                for leaflet, hy, y_from, y_end in (
                    ("top", layout["y_top"] + dy_wave, layout["y_tail_top"] + dy_wave, layout["y_tail_top_end"] + dy_wave),
                    ("bot", layout["y_bot"] + dy_wave, layout["y_tail_bot"] + dy_wave, layout["y_tail_bot_end"] + dy_wave),
                ):
                    for t_idx, off in enumerate(layout["tail_offsets"]):
                        # SVG stroke widths are mm; PPTX line.width is pt -> convert for parity.
                        _line(
                            hx + off, y_from, hx + off, y_end, tail_col,
                            sw=sw * 72.0 / 25.4,
                            name=f"membrane_tail_{node['object_id']}_{i}_{leaflet}_{t_idx}",
                            round_cap=True,
                        )
                    _oval(
                        hx, hy, hr, head_col, _darken_hex(head_col, 0.45), sw=h_sw * 72.0 / 25.4,
                        name=f"membrane_head_{node['object_id']}_{i}_{leaflet}",
                    )
                    if is_25d:
                        _oval(hx - hr * 0.28, hy - hr * 0.28, layout["head_outer_r"] * 0.30, "#FFFFFF", None, alpha=0.40)

        elif gen == "molecule_2d":
            segments, atoms = _molecule_shapes({"display": "ball_stick", **p0}, colors, mx, my, mw, mh, font_family=ff)
            for x1, y1, x2, y2, ink, width in segments:
                line = _line(x1, y1, x2, y2, ink, sw=width / 0.3528, round_cap=True)
                strip_pptx_shadow(line)
            for symbol, label, px, py, pad, font, ink, fill, stroke, rx_pad, ry_pad in atoms:
                atom_name = f"mol_atom_{node['object_id']}_{symbol}"
                _mol_atom_body(px, py, pad, fill, stroke, rx_pad, ry_pad, 0.9, atom_name)
                if "display" in p0:
                    tb_w = max(pad * 4.0, rx_pad * 2.6)
                    tb_h = max(pad * 2.0, ry_pad * 2.2)
                    textbox = slide.shapes.add_textbox(Mm(px - tb_w * 0.5), Mm(py - tb_h * 0.5), Mm(tb_w), Mm(tb_h))
                    textbox.name = f"{atom_name}_label"
                else:
                    textbox = slide.shapes[-1]
                tf = textbox.text_frame
                tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                tf.word_wrap = False
                tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                add_pptx_rich_text(tf, label, font, [], color_hex=ink, bold=True, align=PP_ALIGN.CENTER, font_family=ff)

        elif gen == "crystal_cif":
            proj = _extract_cif_2d_projection(node, group["camera"], colors, evidence_map, entity_map, base_dir)
            for u1, v1, u2, v2 in proj["cell_edges"]:
                _line(mx + u1 * mw, my + v1 * mh, mx + u2 * mw, my + v2 * mh, "#475569", sw=0.65, dashed=True)
            for _, u1, v1, u2, v2 in proj["bonds"]:
                _line(mx + u1 * mw, my + v1 * mh, mx + u2 * mw, my + v2 * mh, "#94A3B8", sw=0.75)
            for a in proj["atoms"]:
                ar = max(0.05, a["r_uv"] * ms)
                _oval(mx + a["u"] * mw, my + a["v"] * mh, ar, a["color"], "#1E293B", sw=0.35)

        elif gen == "ion_cluster":
            col = colors.get(p0.get("color_key", "li_ion"), "#E6A817")
            for ix, iy in [(-0.24, -0.22), (0.22, -0.24), (-0.04, 0.14), (0.26, 0.12)]:
                _oval(mcx + ix * mw, mcy + iy * mh, 1.5, col, "#92400E", sw=0.35)

        elif gen == "sei_ring":
            col = colors.get(p0.get("color_key", "sei_layer"), "#67B99A")
            _oval(mcx, mcy, ms * 0.28, "#FFFFFF", col, alpha=0.01, sw=2.2)

        elif gen == "band_alignment":
            render_pptx_band_alignment(slide, p0, colors, mx, my, mw, mh, font_family=ff)

        elif gen == "energy_profile":
            render_pptx_energy_profile(slide, p0, colors, mx, my, mw, mh, font_family=ff)

        elif gen == "catalytic_cycle":
            render_pptx_catalytic_cycle(slide, p0, colors, mx, my, mw, mh, font_family=ff)

        else:
            raise ValueError(f"Unsupported 2D/2.5D vector generator: {gen}")

    if _is_coupled_interface_group(group, obj_map):
        y_sub = y + h * 0.72
        zone_x, zone_y, zone_s = _coupled_active_zone(x, y, w, h)
        members = [obj_map[oid] for oid in group["member_object_ids"]]
        for _m in members:
            assert_generator_valid(_m["generator"], _m.get("params", {}))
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
                cg = _core_shell_2d_radii(mp, s * 0.20)
                cy_cs = y_sub - cg["rmax"] * 0.85
                if cg["coating_r"] > 0.0:
                    _oval(cx, cy_cs, cg["coating_r"], "#A7D3F5", "#3B82F6", alpha=0.45, sw=0.5, name=f"member_{m['object_id']}_coating")
                if cg["shell_r"] > 0.0:
                    _oval(cx, cy_cs, cg["shell_r"], colors.get(mp.get("shell_color_key", "carbon_shell"), "#3D5A80"), "#1E293B", sw=0.6, name=f"member_{m['object_id']}_shell")
                _oval(cx, cy_cs, cg["core_r"], colors.get(mp.get("core_color_key", "core_material"), "#C95B3C"), "#7F1D1D", sw=0.5, name=f"member_{m['object_id']}_core")
            else:
                _render_pptx_member(m, zone_x, zone_y, zone_s, zone_s)
        for m in members:
            if m["generator"] == "ion_cluster":
                ic = colors.get(m.get("params", {}).get("color_key", "li_ion"), "#E6A817")
                for ix, iy in [(-0.28, -0.24), (0.24, -0.28), (-0.04, -0.34), (0.30, -0.08)]:
                    _oval(cx + ix * w, y_sub + iy * h, 1.4, ic, "#92400E", sw=0.35)
        return

    for oid in group["member_object_ids"]:
        if obj_map[oid]["generator"] == "external_svg":
            params = obj_map[oid]["params"]
            inspection = load_external_svg(params, base_dir, oid)
            px, py, pw, ph = place_external_svg(inspection, params, (x, y, w, h))
            inspection.root.attrib.update({"xmlns": SVG_NS, "x": "0", "y": "0"})
            svg_text = ET.tostring(inspection.root, encoding="unicode")
            payload = rasterize_external_svg_to_png(svg_text, pw, ph, dpi)
            picture = slide.shapes.add_picture(io.BytesIO(payload), Mm(px), Mm(py), Mm(pw), Mm(ph))
            picture.name = f"external_svg:{oid}:whole_panel_movable"
            _embed_svg_blip_with_png_fallback(slide, picture, svg_text.encode("utf-8"))
            strip_pptx_shadow(picture)
            continue
        _render_pptx_member(obj_map[oid], x, y, w, h)
