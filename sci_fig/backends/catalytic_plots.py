"""Native 2D Editorial Catalytic Cycle Generator (SVG + Editable Native PPTX).

Renders Nature Catalysis / Nature Chemistry restrained vector catalytic cycles
with an authentic top-down single-atom active-site core (e.g., M-N4/C graphene
coordination lattice), circularly arranged side-view surface intermediates
(*, *COOH, *CO, *OOH, *OH, *O, *H), smooth curved reaction arcs with tangent
reagent/product arrows, and an inline minimalist element key.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from lxml import etree as lxml_et
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Mm, Pt

from sci_fig.compositor.chem_text import (
    DEFAULT_FONT_FAMILY,
    add_pptx_rich_text,
    append_svg_rich_text,
    hex_to_rgb,
    normalize_font_family,
)
from sci_fig.compositor.layout_guard import boxes_overlap, estimate_text_bbox_mm
from sci_fig.backends.molecule_adapter import resolve_molecule_graph


def _el(tag: str, attrs: Optional[Dict[str, str]] = None) -> ET.Element:
    return ET.Element(tag, attrs or {})


def _strip_shadow(shape) -> None:
    try:
        shape.shadow.inherit = False
    except Exception:
        pass
    try:
        spPr = shape._element.spPr
        for child in list(spPr):
            if child.tag.endswith("effectLst"):
                spPr.remove(child)
        lxml_et.SubElement(spPr, "{http://schemas.openxmlformats.org/drawingml/2006/main}effectLst")
    except Exception:
        pass


def _set_pptx_fill_alpha(shape, alpha: float) -> None:
    if alpha >= 0.999:
        return
    try:
        solid = shape.fill._xPr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}solidFill")
        if solid is not None and len(solid) > 0:
            srgb = solid[0]
            for child in list(srgb):
                if child.tag.endswith("alpha"):
                    srgb.remove(child)
            a_el = lxml_et.SubElement(srgb, "{http://schemas.openxmlformats.org/drawingml/2006/main}alpha")
            a_el.set("val", str(int(round(max(0.0, min(1.0, alpha)) * 100000))))
    except Exception:
        pass


def _default_catalytic_steps() -> List[Dict[str, Any]]:
    return [
        {
            "label": "*",
            "adsorbate": "bare",
            "incoming": "CO_2 + H^+ + e^−",
            "step_note": "RDS",
            "highlight_arc": True,
        },
        {
            "label": "*COOH",
            "adsorbate": "cooh",
            "highlight": True,
            "incoming": "H^+ + e^−",
            "outgoing": "H_2O",
        },
        {
            "label": "*CO",
            "adsorbate": "co",
            "outgoing": "CO ↑",
        },
    ]


def _resolve_palette(params: Dict[str, Any], colors: Dict[str, str]) -> Dict[str, str]:
    def _pick(p_key: str, c_key: str, default_hex: str) -> str:
        raw = params.get(p_key)
        if isinstance(raw, str) and raw.startswith("#") and len(raw) == 7:
            return raw
        if c_key in colors and isinstance(colors[c_key], str):
            return colors[c_key]
        return default_hex

    return {
        "metal": _pick("metal_color", "ni_active", "#B86B14"),
        "metal_stroke": "#7A4309",
        "nitrogen": _pick("nitrogen_color", "n_coord", "#2B6CB0"),
        "nitrogen_stroke": "#1B4A7E",
        "carbon": _pick("carbon_color", "c_graphene", "#475569"),
        "carbon_stroke": "#1E293B",
        "oxygen": _pick("oxygen_color", "o_atom", "#C0392B"),
        "oxygen_stroke": "#872319",
        "hydrogen": _pick("hydrogen_color", "h_atom", "#F1F5F9"),
        "hydrogen_stroke": "#475569",
        "arc": _pick("arc_color", "ref_curve", "#334155"),
        "accent": _pick("accent_color", "ni_active", "#B86B14"),
    }


def _mn4_graphene_geometry(cx: float, cy: float, scale: float) -> Tuple[List[Tuple[float, float, float, float, bool]], List[Tuple[float, float, str]]]:
    """Generate clean, textbook square-planar M-N4 embedded in hexagonal graphene lattice.

    Returns:
        bonds: list of (x1, y1, x2, y2, is_dashed)
        atoms: list of (x, y, kind) where kind in {'C', 'N', 'M'}
    """
    s = scale
    # Coordinates in unit lattice units (1.0 ≈ 2.25 mm at s=1.0)
    # Central metal M at (0, 0), 4 coordinating N atoms forming a clean square-planar pocket
    n_pts = [(-1.25, -1.05), (1.25, -1.05), (1.25, 1.05), (-1.25, 1.05)]
    # 5/6-membered aromatic C ring carbons fused cleanly around the M-N4 core
    c_ring = [
        (0.0, -2.15),      # 0: top bridge C
        (-2.45, -1.55),    # 1: top-left outer C
        (2.45, -1.55),     # 2: top-right outer C
        (-2.45, 0.0),      # 3: mid-left C
        (2.45, 0.0),       # 4: mid-right C
        (-2.45, 1.55),     # 5: bottom-left outer C
        (2.45, 1.55),      # 6: bottom-right outer C
        (0.0, 2.15),       # 7: bottom bridge C
        (-1.25, -2.85),    # 8: outer top-left crown
        (1.25, -2.85),     # 9: outer top-right crown
        (-3.55, -0.78),    # 10: outer far-left upper
        (-3.55, 0.78),     # 11: outer far-left lower
        (3.55, -0.78),     # 12: outer far-right upper
        (3.55, 0.78),      # 13: outer far-right lower
        (-1.25, 2.85),     # 14: outer bottom-left crown
        (1.25, 2.85),      # 15: outer bottom-right crown
    ]

    def _pt(u: float, v: float) -> Tuple[float, float]:
        return (cx + u * s, cy + v * s)

    bonds: List[Tuple[float, float, float, float, bool]] = []
    # M···N coordination dashed bonds
    for nu, nv in n_pts:
        x1, y1 = _pt(0.0, 0.0)
        x2, y2 = _pt(nu, nv)
        bonds.append((x1, y1, x2, y2, True))

    # N-C covalent bonds
    nc_pairs = [
        (0, 0), (0, 1),
        (1, 0), (1, 2),
        (2, 6), (2, 7),
        (3, 5), (3, 7),
        (0, 3), (3, 3),
        (1, 4), (2, 4),
    ]
    for ni, ci in nc_pairs:
        x1, y1 = _pt(*n_pts[ni])
        x2, y2 = _pt(*c_ring[ci])
        bonds.append((x1, y1, x2, y2, False))

    # C-C graphene ring bonds
    cc_pairs = [
        (0, 8), (0, 9), (1, 8), (2, 9),
        (1, 3), (3, 5), (2, 4), (4, 6),
        (1, 10), (10, 11), (5, 11),
        (2, 12), (12, 13), (6, 13),
        (5, 14), (7, 14), (6, 15), (7, 15),
    ]
    for i, j in cc_pairs:
        x1, y1 = _pt(*c_ring[i])
        x2, y2 = _pt(*c_ring[j])
        bonds.append((x1, y1, x2, y2, False))

    atoms: List[Tuple[float, float, str]] = []
    for cu, cv in c_ring:
        atoms.append((*_pt(cu, cv), "C"))
    for nu, nv in n_pts:
        atoms.append((*_pt(nu, nv), "N"))
    atoms.append((*_pt(0.0, 0.0), "M"))
    return bonds, atoms


def _center_motif_geometry(params: Dict[str, Any], cx: float, cy: float, scale: float, pal: Dict[str, str]):
    """Return native bonds/atoms for every supported catalytic center motif."""
    raw_motif = params.get("center_motif", params.get("center", "m_n4_graphene"))
    if isinstance(raw_motif, dict):
        motif = str(raw_motif.get("motif", raw_motif.get("center_motif", "m_n4_graphene")))
    else:
        motif = str(raw_motif)
    if motif == "none":
        return [], []
    if motif == "m_n4_graphene":
        return _mn4_graphene_geometry(cx, cy - scale * 0.42, scale)
    if motif == "single_atom_custom":
        metal = str(params.get("metal", params.get("center_label", "Fe"))).split("–")[0].split("-")[0].strip() or "Fe"
        atoms = [(cx, cy, metal)]
        bonds = []
        for ang in (0, math.pi * 0.5, math.pi, math.pi * 1.5):
            lx, ly = cx + math.cos(ang) * scale * 2.2, cy + math.sin(ang) * scale * 2.2
            bonds.append((cx, cy, lx, ly, True)); atoms.append((lx, ly, "N"))
        return bonds, atoms
    if motif == "metal_cluster":
        atoms = []
        bonds = []
        pts = [(cx - scale * 1.7, cy + scale * 0.9), (cx + scale * 1.7, cy + scale * 0.9), (cx, cy - scale * 1.5)]
        for px, py in pts:
            atoms.append((px, py, "M"))
        for i, j in ((0, 1), (1, 2), (2, 0)):
            bonds.append((*pts[i], *pts[j], False))
        return bonds, atoms
    if motif == "organocatalyst_center":
        atoms = [(cx, cy, "N")]
        bonds = []
        for ang in (0, math.pi * 2 / 3, math.pi * 4 / 3):
            px, py = cx + math.cos(ang) * scale * 2.0, cy + math.sin(ang) * scale * 2.0
            atoms.append((px, py, "C")); bonds.append((cx, cy, px, py, False))
        return bonds, atoms
    if motif == "molecule":
        mol_params = params.get("center_molecule")
        if not isinstance(mol_params, dict):
            mol_params = {"smiles": params.get("center_smiles", "O=C=O")}
        graph = resolve_molecule_graph(mol_params)
        span = max((max(a["xy"][0] for a in graph["atoms"]) - min(a["xy"][0] for a in graph["atoms"])),
                   (max(a["xy"][1] for a in graph["atoms"]) - min(a["xy"][1] for a in graph["atoms"])), 1e-6)
        mol_scale = scale * 4.8 / span
        atoms = [(cx + a["xy"][0] * mol_scale, cy - a["xy"][1] * mol_scale, a["symbol"]) for a in graph["atoms"]]
        bonds = [(*atoms[b["i"]][:2], *atoms[b["j"]][:2], False) for b in graph["bonds"]]
        return bonds, atoms
    raise ValueError(f"Unsupported catalytic center_motif: {motif}")


def _adsorbate_geometry(
    adsorbate: str,
    nx: float,
    ny: float,
    r_node: float,
) -> Dict[str, Any]:
    """Compute side-view surface + adsorbate atomic positions & bonds inside node circle."""
    y_surf = ny + r_node * 0.24
    half_surf = r_node * 0.64
    # Flanking N atoms and central M atom on horizontal graphene baseline
    surf_line = (nx - half_surf, y_surf, nx + half_surf, y_surf)
    surf_atoms = [
        (nx - half_surf * 0.56, y_surf, "N"),
        (nx + half_surf * 0.56, y_surf, "N"),
        (nx, y_surf, "M"),
    ]
    bonds: List[Tuple[float, float, float, float, int, bool]] = []  # x1, y1, x2, y2, order (1/2/3), dashed
    atoms: List[Tuple[float, float, str]] = []

    u = r_node * 0.28  # base bond length (~3.1 mm at r_node=11 mm)
    kind = adsorbate.lower().strip()

    if kind == "bare":
        y_surf = ny + r_node * 0.14
        surf_line = (nx - half_surf, y_surf, nx + half_surf, y_surf)
        surf_atoms = [
            (nx - half_surf * 0.56, y_surf, "N"),
            (nx + half_surf * 0.56, y_surf, "N"),
            (nx, y_surf, "M"),
        ]
        # Clean dashed vacant coordination pocket above M (visually balances bare * node)
        bonds.append((nx, y_surf - r_node * 0.16, nx, y_surf - u * 1.42, 1, True))
        bonds.append((nx - u * 0.52, y_surf - u * 1.56, nx + u * 0.52, y_surf - u * 1.56, 1, True))
    elif kind == "cooh":
        # M-C(=O)-OH bent sp2 adsorbate
        c_pt = (nx, y_surf - u * 1.25)
        o1_pt = (c_pt[0] - u * 0.96, c_pt[1] - u * 0.68)  # C=O left
        o2_pt = (c_pt[0] + u * 0.96, c_pt[1] - u * 0.55)  # C-OH right
        h_pt = (o2_pt[0] + u * 0.56, o2_pt[1] - u * 0.68)
        bonds.append((nx, y_surf, c_pt[0], c_pt[1], 1, False))
        bonds.append((c_pt[0], c_pt[1], o1_pt[0], o1_pt[1], 2, False))
        bonds.append((c_pt[0], c_pt[1], o2_pt[0], o2_pt[1], 1, False))
        bonds.append((o2_pt[0], o2_pt[1], h_pt[0], h_pt[1], 1, False))
        atoms.extend([(c_pt[0], c_pt[1], "C"), (o1_pt[0], o1_pt[1], "O"), (o2_pt[0], o2_pt[1], "O"), (h_pt[0], h_pt[1], "H")])
    elif kind == "co":
        # Linear M-C≡O
        c_pt = (nx, y_surf - u * 1.15)
        o_pt = (nx, c_pt[1] - u * 1.18)
        bonds.append((nx, y_surf, c_pt[0], c_pt[1], 1, False))
        bonds.append((c_pt[0], c_pt[1], o_pt[0], o_pt[1], 3, False))
        atoms.extend([(c_pt[0], c_pt[1], "C"), (o_pt[0], o_pt[1], "O")])
    elif kind == "ooh":
        o1_pt = (nx, y_surf - u * 1.15)
        o2_pt = (o1_pt[0] + u * 0.88, o1_pt[1] - u * 0.68)
        h_pt = (o2_pt[0] + u * 0.56, o2_pt[1] + u * 0.42)
        bonds.append((nx, y_surf, o1_pt[0], o1_pt[1], 1, False))
        bonds.append((o1_pt[0], o1_pt[1], o2_pt[0], o2_pt[1], 1, False))
        bonds.append((o2_pt[0], o2_pt[1], h_pt[0], h_pt[1], 1, False))
        atoms.extend([(o1_pt[0], o1_pt[1], "O"), (o2_pt[0], o2_pt[1], "O"), (h_pt[0], h_pt[1], "H")])
    elif kind == "oh":
        o_pt = (nx, y_surf - u * 1.20)
        h_pt = (o_pt[0] + u * 0.72, o_pt[1] - u * 0.58)
        bonds.append((nx, y_surf, o_pt[0], o_pt[1], 1, False))
        bonds.append((o_pt[0], o_pt[1], h_pt[0], h_pt[1], 1, False))
        atoms.extend([(o_pt[0], o_pt[1], "O"), (h_pt[0], h_pt[1], "H")])
    elif kind == "o":
        o_pt = (nx, y_surf - u * 1.25)
        bonds.append((nx, y_surf, o_pt[0], o_pt[1], 2, False))
        atoms.append((o_pt[0], o_pt[1], "O"))
    elif kind == "h":
        h_pt = (nx, y_surf - u * 1.15)
        bonds.append((nx, y_surf, h_pt[0], h_pt[1], 1, False))
        atoms.append((h_pt[0], h_pt[1], "H"))

    return {
        "y_surf": y_surf,
        "surf_line": surf_line,
        "surf_atoms": surf_atoms,
        "bonds": bonds,
        "atoms": atoms,
    }


def _step_adsorbate_geometry(step: Dict[str, Any], nx: float, ny: float, r_node: float) -> Dict[str, Any]:
    """Resolve a cycle intermediate from the short molecule DSL or legacy adsorbate name.

    A step may provide ``molecule: {smiles: ...}`` or explicit ``atoms``/``bonds``.
    Top-level ``smiles``/``atoms``/``bonds`` on the step are accepted as a compact
    spelling. The first atom is attached to the active-site metal unless
    ``attach_atom`` selects another atom index.
    """
    molecule = step.get("molecule")
    if isinstance(molecule, dict):
        mol_params = molecule
    elif any(key in step for key in ("smiles", "atoms", "bonds")):
        mol_params = {key: step[key] for key in ("smiles", "atoms", "bonds", "explicit_hydrogens") if key in step}
    else:
        return _adsorbate_geometry(str(step.get("adsorbate", "bare")), nx, ny, r_node)

    graph = resolve_molecule_graph(mol_params)
    y_surf = ny + r_node * 0.24
    half_surf = r_node * 0.64
    surf_atoms = [
        (nx - half_surf * 0.56, y_surf, "N"),
        (nx + half_surf * 0.56, y_surf, "N"),
        (nx, y_surf, "M"),
    ]
    mol_scale = r_node * float(mol_params.get("scale", 0.34))
    attach = mol_params.get("attach_atom", step.get("attach_atom", 0))
    if not isinstance(attach, int) or isinstance(attach, bool) or not 0 <= attach < len(graph["atoms"]):
        raise ValueError("catalytic_cycle molecule attach_atom must index the molecule atoms")
    attach_xy = graph["atoms"][attach]["xy"]
    atoms = []
    for atom in graph["atoms"]:
        px = nx + (atom["xy"][0] - attach_xy[0]) * mol_scale
        py = y_surf - r_node * 0.34 - (atom["xy"][1] - attach_xy[1]) * mol_scale
        atoms.append((px, py, atom["symbol"]))
    bonds = []
    for bond in graph["bonds"]:
        ax, ay, _ = atoms[bond["i"]]
        bx, by, _ = atoms[bond["j"]]
        bonds.append((ax, ay, bx, by, int(bond.get("order", 1)), False))
    # A short coordination bond makes the attachment explicit in the node.
    ax, ay, _ = atoms[attach]
    bonds.append((nx, y_surf, ax, ay, 1, False))
    return {"y_surf": y_surf, "surf_line": (nx - half_surf, y_surf, nx + half_surf, y_surf), "surf_atoms": surf_atoms, "bonds": bonds, "atoms": atoms}


def _parallel_bond_segments(x1: float, y1: float, x2: float, y2: float, order: int, sep: float) -> List[Tuple[float, float, float, float]]:
    if order <= 1:
        return [(x1, y1, x2, y2)]
    dx, dy = x2 - x1, y2 - y1
    d = max(1e-6, math.hypot(dx, dy))
    nx, ny = -dy / d, dx / d
    if order == 2:
        offs = (-sep * 0.5, sep * 0.5)
    else:
        offs = (-sep * 0.85, 0.0, sep * 0.85)
    return [(x1 + nx * o, y1 + ny * o, x2 + nx * o, y2 + ny * o) for o in offs]


def _compute_cycle_layout(params: Dict[str, Any], x: float, y: float, w: float, h: float) -> Dict[str, Any]:
    steps = params.get("steps") or _default_catalytic_steps()
    n = len(steps)
    show_key = bool(params.get("show_element_key", True))
    key_h = 6.2 if show_key else 0.0
    usable_h = max(24.0, h - key_h)
    s = min(w, usable_h)
    cx = x + w * 0.50
    cy = y + usable_h * 0.50
    ring_r = s * (0.335 if n == 3 else 0.355)
    r_node = s * (0.132 if n == 3 else (0.115 if n == 4 else 0.102))
    start_deg = float(params.get("start_angle_deg", -90.0))
    angles_deg = [start_deg + i * (360.0 / n) for i in range(n)]
    return {
        "steps": steps,
        "n": n,
        "cx": cx,
        "cy": cy,
        "s": s,
        "ring_r": ring_r,
        "r_node": r_node,
        "angles_deg": angles_deg,
        "show_key": show_key,
        "key_y": y + h - 2.6,
    }


def _atom_style(kind: str, pal: Dict[str, str], base_r: float) -> Tuple[float, str, str]:
    if kind == "M":
        return (base_r * 1.42, pal["metal"], pal["metal_stroke"])
    if kind == "N":
        return (base_r * 1.05, pal["nitrogen"], pal["nitrogen_stroke"])
    if kind == "O":
        return (base_r * 1.12, pal["oxygen"], pal["oxygen_stroke"])
    if kind == "H":
        return (base_r * 0.78, pal["hydrogen"], pal["hydrogen_stroke"])
    return (base_r * 0.96, pal["carbon"], pal["carbon_stroke"])


def _arc_label_placement(
    cx: float,
    cy: float,
    ring_r: float,
    mid_rad: float,
    offset_r: float,
) -> Tuple[float, float, str]:
    lx = cx + (ring_r + offset_r) * math.cos(mid_rad)
    ly = cy + (ring_r + offset_r) * math.sin(mid_rad)
    c_val = math.cos(mid_rad)
    if c_val > 0.28:
        anchor = "start"
    elif c_val < -0.28:
        anchor = "end"
    else:
        anchor = "middle"
    return (lx, ly, anchor)


def _collision_free_cycle_label(x: float, y: float, text: str, font_pt: float, occupied: List[Tuple[float, float, float, float]], anchor: str = "middle") -> Tuple[float, float]:
    """Keep ring annotations clear of previously placed internal labels."""
    for cx, cy in ((x, y), (x, y - 1.8), (x, y + 1.8), (x + 1.8, y), (x - 1.8, y)):
        bb = estimate_text_bbox_mm(cx, cy, text, font_pt, anchor=anchor)
        if all(not boxes_overlap(bb, old, pad=0.2) for old in occupied):
            occupied.append(bb)
            return cx, cy
    occupied.append(estimate_text_bbox_mm(x, y, text, font_pt, anchor=anchor))
    return x, y


def render_svg_catalytic_cycle(
    parent: ET.Element,
    params: Dict[str, Any],
    colors: Dict[str, str],
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    font_family: str = DEFAULT_FONT_FAMILY,
    uid: str = "cc",
) -> None:
    """Render a Nature-restrained editorial 2D catalytic cycle diagram in SVG."""
    ff = normalize_font_family(font_family)
    pal = _resolve_palette(params, colors)
    lay = _compute_cycle_layout(params, x, y, w, h)
    cx, cy, ring_r, r_node, s = lay["cx"], lay["cy"], lay["ring_r"], lay["r_node"], lay["s"]
    steps, n, angles_deg = lay["steps"], lay["n"], lay["angles_deg"]
    fs_seen: List[float] = []
    internal_label_boxes: List[Tuple[float, float, float, float]] = []

    defs = _el("defs")
    parent.append(defs)
    for mid, mcol in ((f"{uid}_arr", pal["arc"]), (f"{uid}_arr_hi", pal["accent"])):
        mk = _el(
            "marker",
            {"id": mid, "viewBox": "0 0 10 10", "refX": "8.5", "refY": "5", "markerWidth": "4.6", "markerHeight": "4.6", "orient": "auto"},
        )
        mk.append(_el("path", {"d": "M 1 1.6 L 9 5 L 1 8.4 L 2.8 5 z", "fill": mcol}))
        defs.append(mk)

    # 1. Central active-site motif (top-down M-N4/C graphene lattice)
    center_motif = str(params.get("center_motif", "m_n4_graphene"))
    center_label = str(params.get("center_label", "Ni–N_4/C"))
    core_scale = s * 0.036
    c_bonds, c_atoms = _center_motif_geometry(params, cx, cy - s * 0.015, core_scale, pal)
    for x1, y1, x2, y2, is_d in c_bonds:
        b_attr = {"x1": f"{x1:.2f}", "y1": f"{y1:.2f}", "x2": f"{x2:.2f}", "y2": f"{y2:.2f}", "stroke": pal["metal"] if is_d else "#94A3B8", "stroke-width": "0.38" if is_d else "0.28", "stroke-linecap": "round"}
        if is_d: b_attr["stroke-dasharray"] = "0.9,0.75"
        parent.append(_el("line", b_attr))
    for ax, ay, akind in c_atoms:
        ar, afill, astroke = _atom_style(akind, pal, s * 0.0145)
        if akind == "C": ar = s * 0.0095
        parent.append(_el("circle", {"cx": f"{ax:.2f}", "cy": f"{ay:.2f}", "r": f"{ar:.2f}", "fill": afill, "stroke": astroke, "stroke-width": "0.24"}))
        if center_motif in ("single_atom_custom", "metal_cluster", "organocatalyst_center", "molecule"):
            append_svg_rich_text(parent, ax, ay + ar * 0.42, akind, 4.6, fs_seen, fill="#0F172A", weight="bold", anchor="middle", font_family=ff)
    if center_label:
        append_svg_rich_text(parent, cx, cy + s * 0.135, center_label, 6.6, fs_seen, fill="#0F172A", weight="bold", anchor="middle", font_family=ff)

    # 2. Reaction ring directional arcs + ingress/egress species
    pad_rad = math.asin(min(0.85, (r_node + 2.4) / max(1e-6, ring_r)))
    for i in range(n):
        a0 = math.radians(angles_deg[i])
        a1 = math.radians(angles_deg[(i + 1) % n])
        while a1 <= a0:
            a1 += 2.0 * math.pi
        sa = a0 + pad_rad
        ea = a1 - pad_rad
        if ea <= sa:
            continue
        is_hi = bool(steps[i].get("highlight_arc", False))
        col_a = pal["accent"] if is_hi else pal["arc"]
        mk_id = f"{uid}_arr_hi" if is_hi else f"{uid}_arr"
        sx, sy = cx + ring_r * math.cos(sa), cy + ring_r * math.sin(sa)
        ex, ey = cx + ring_r * math.cos(ea), cy + ring_r * math.sin(ea)
        large = 1 if (ea - sa) > math.pi else 0
        parent.append(
            _el(
                "path",
                {
                    "d": f"M {sx:.2f} {sy:.2f} A {ring_r:.2f} {ring_r:.2f} 0 {large} 1 {ex:.2f} {ey:.2f}",
                    "fill": "none",
                    "stroke": col_a,
                    "stroke-width": "0.60" if is_hi else "0.46",
                    "marker-end": f"url(#{mk_id})",
                },
            )
        )
        if bool(steps[i].get("reversible", False)):
            parent[-1].set("marker-start", f"url(#{mk_id})")

        mid_rad = 0.5 * (sa + ea)
        inc = steps[i].get("incoming")
        outg = steps[i].get("outgoing")
        note = steps[i].get("step_note")

        # Subtle radial tick / curved branch for incoming & outgoing species
        if inc and outg:
            # Dual ingress/egress (e.g., H+ + e- in, H2O out at bottom arc): split symmetrically
            lx_in, ly_in, anc_in = _arc_label_placement(cx, cy, ring_r, mid_rad - 0.14, 5.2)
            lx_out, ly_out, anc_out = _arc_label_placement(cx, cy, ring_r, mid_rad + 0.14, 5.2)
            if math.sin(mid_rad) > 0.65:
                # Bottom arc: put incoming on right side, outgoing on left side cleanly below ring
                append_svg_rich_text(parent, cx + 10.5, cy + ring_r + 5.2, str(inc), 6.2, fs_seen, fill="#1E293B", weight="normal", anchor="start", font_family=ff)
                append_svg_rich_text(parent, cx - 10.5, cy + ring_r + 5.2, str(outg), 6.2, fs_seen, fill=pal["oxygen"], weight="bold", anchor="end", font_family=ff)
                # Tiny curved branch indicators
                parent.append(_el("path", {"d": f"M {cx + 9.2:.2f} {cy + ring_r + 3.8:.2f} Q {cx + 5.0:.2f} {cy + ring_r + 0.8:.2f} {cx + 2.2:.2f} {cy + ring_r + 0.2:.2f}", "fill": "none", "stroke": "#475569", "stroke-width": "0.32"}))
                parent.append(_el("path", {"d": f"M {cx - 2.2:.2f} {cy + ring_r + 0.2:.2f} Q {cx - 5.2:.2f} {cy + ring_r + 1.0:.2f} {cx - 9.2:.2f} {cy + ring_r + 3.8:.2f}", "fill": "none", "stroke": pal["oxygen"], "stroke-width": "0.32", "marker-end": f"url(#{uid}_arr)"}))
            else:
                append_svg_rich_text(parent, lx_in, ly_in, str(inc), 6.2, fs_seen, fill="#1E293B", anchor=anc_in, font_family=ff)
                append_svg_rich_text(parent, lx_out, ly_out, str(outg), 6.2, fs_seen, fill=pal["oxygen"], weight="bold", anchor=anc_out, font_family=ff)
        elif inc:
            lx, ly, anc = _arc_label_placement(cx, cy, ring_r, mid_rad, 4.2)
            # Nudge slightly up on top-right/top-left arcs for clean reading
            ly_adj = ly - 0.5 if math.sin(mid_rad) < 0 else ly + 1.8
            append_svg_rich_text(parent, lx, ly_adj, str(inc), 6.3, fs_seen, fill="#0F172A", weight="bold" if is_hi else "normal", anchor=anc, font_family=ff)
        elif outg:
            lx, ly, anc = _arc_label_placement(cx, cy, ring_r, mid_rad, 4.2)
            ly_adj = ly - 0.5 if math.sin(mid_rad) < 0 else ly + 1.8
            append_svg_rich_text(parent, lx, ly_adj, str(outg), 6.3, fs_seen, fill=pal["accent"] if "CO" in str(outg) else "#0F172A", weight="bold", anchor=anc, font_family=ff)

        if note:
            nx_t = cx + (ring_r - 5.2) * math.cos(mid_rad)
            ny_t = cy + (ring_r - 5.2) * math.sin(mid_rad) + 0.8
            note_txt = str(note)
            nx_t, ny_t = _collision_free_cycle_label(nx_t, ny_t, note_txt, 5.6, internal_label_boxes)
            append_svg_rich_text(parent, nx_t, ny_t, note_txt, 5.6, fs_seen, fill=pal["accent"], weight="bold", anchor="middle", font_family=ff)

    # 3. Intermediate state nodes (crisp white discs + side-view active site + adsorbate)
    for i, st in enumerate(steps):
        ang = math.radians(angles_deg[i])
        nx = cx + ring_r * math.cos(ang)
        ny = cy + ring_r * math.sin(ang)
        is_hl = bool(st.get("highlight", False))
        parent.append(
            _el(
                "circle",
                {
                    "cx": f"{nx:.2f}",
                    "cy": f"{ny:.2f}",
                    "r": f"{r_node:.2f}",
                    "fill": "#FFFBF5" if is_hl else "#FFFFFF",
                    "stroke": pal["accent"] if is_hl else "#CBD5E1",
                    "stroke-width": "0.52" if is_hl else "0.34",
                },
            )
        )
        ads = _step_adsorbate_geometry(st, nx, ny, r_node)
        sx1, sy1, sx2, sy2 = ads["surf_line"]
        parent.append(_el("line", {"x1": f"{sx1:.2f}", "y1": f"{sy1:.2f}", "x2": f"{sx2:.2f}", "y2": f"{sy2:.2f}", "stroke": "#475569", "stroke-width": "0.52", "stroke-linecap": "round"}))

        for bx1, by1, bx2, by2, order, is_d in ads["bonds"]:
            for px1, py1, px2, py2 in _parallel_bond_segments(bx1, by1, bx2, by2, order, sep=0.72):
                la = {"x1": f"{px1:.2f}", "y1": f"{py1:.2f}", "x2": f"{px2:.2f}", "y2": f"{py2:.2f}", "stroke": "#334155", "stroke-width": "0.32" if order >= 2 else "0.40", "stroke-linecap": "round"}
                if is_d:
                    la["stroke"] = pal["accent"]
                    la["stroke-dasharray"] = "0.8,0.7"
                parent.append(_el("line", la))

        for ax, ay, akind in ads["surf_atoms"]:
            ar, afill, astroke = _atom_style(akind, pal, r_node * 0.115)
            parent.append(_el("circle", {"cx": f"{ax:.2f}", "cy": f"{ay:.2f}", "r": f"{ar:.2f}", "fill": afill, "stroke": astroke, "stroke-width": "0.24"}))

        for ax, ay, akind in ads["atoms"]:
            ar, afill, astroke = _atom_style(akind, pal, r_node * 0.128)
            parent.append(_el("circle", {"cx": f"{ax:.2f}", "cy": f"{ay:.2f}", "r": f"{ar:.2f}", "fill": afill, "stroke": astroke, "stroke-width": "0.26"}))

        lbl = str(st.get("label", ""))
        if lbl:
            label_x, label_y = _collision_free_cycle_label(nx, ny + r_node * 0.72, lbl, 6.6, internal_label_boxes)
            append_svg_rich_text(
                parent,
                label_x,
                label_y,
                lbl,
                6.6,
                fs_seen,
                fill=pal["accent"] if is_hl else "#0F172A",
                weight="bold",
                anchor="middle",
                font_family=ff,
            )

    # 4. Minimalist horizontal element color key (no box, no border)
    if lay["show_key"]:
        metal_sym = str(params.get("metal") or "Ni")
        key_items = params.get("element_key") or [
            (metal_sym, "M"),
            ("N", "N"),
            ("C", "C"),
            ("O", "O"),
            ("H", "H"),
        ]
        k_span = min(w * 0.76, len(key_items) * 14.0)
        kx0 = cx - k_span * 0.5 + (k_span / max(1, len(key_items))) * 0.5
        k_step = k_span / max(1, len(key_items))
        ky = lay["key_y"]
        for idx, item in enumerate(key_items):
            sym, ak = item[0], item[1]
            kx = kx0 + idx * k_step
            _, afill, astroke = _atom_style(ak, pal, 1.0)
            parent.append(_el("circle", {"cx": f"{kx - 2.6:.2f}", "cy": f"{ky - 0.7:.2f}", "r": "1.25", "fill": afill, "stroke": astroke, "stroke-width": "0.24"}))
            append_svg_rich_text(parent, kx - 0.6, ky, str(sym), 6.0, fs_seen, fill="#334155", weight="normal", anchor="start", font_family=ff)


def render_pptx_catalytic_cycle(
    slide,
    params: Dict[str, Any],
    colors: Dict[str, str],
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    font_family: str = DEFAULT_FONT_FAMILY,
) -> None:
    """Native editable PPTX counterpart of `catalytic_cycle`."""
    ff = normalize_font_family(font_family)
    pal = _resolve_palette(params, colors)
    lay = _compute_cycle_layout(params, x, y, w, h)
    cx, cy, ring_r, r_node, s = lay["cx"], lay["cy"], lay["ring_r"], lay["r_node"], lay["s"]
    steps, n, angles_deg = lay["steps"], lay["n"], lay["angles_deg"]
    fs_seen: List[float] = []
    internal_label_boxes: List[Tuple[float, float, float, float]] = []

    def _oval(ox: float, oy: float, r: float, fill_hex: str, stroke_hex: Optional[str], sw_pt: float = 0.65) -> None:
        sh = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(ox - r), Mm(oy - r), Mm(2.0 * r), Mm(2.0 * r))
        _strip_shadow(sh)
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor(*hex_to_rgb(fill_hex))
        if stroke_hex:
            sh.line.color.rgb = RGBColor(*hex_to_rgb(stroke_hex))
            sh.line.width = Pt(sw_pt)
        else:
            sh.line.fill.background()

    def _line(x1: float, y1: float, x2: float, y2: float, col_hex: str, sw_pt: float = 0.9, dashed: bool = False, arrow: bool = False, head: bool = False) -> None:
        ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(x1), Mm(y1), Mm(x2), Mm(y2))
        _strip_shadow(ln)
        ln.line.color.rgb = RGBColor(*hex_to_rgb(col_hex))
        ln.line.width = Pt(sw_pt)
        ln_el = ln.line._get_or_add_ln()
        if dashed:
            lxml_et.SubElement(ln_el, "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")
        if arrow:
            lxml_et.SubElement(ln_el, "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd", {"type": "triangle", "w": "med", "len": "med"})
        if head:
            lxml_et.SubElement(ln_el, "{http://schemas.openxmlformats.org/drawingml/2006/main}headEnd", {"type": "triangle", "w": "med", "len": "med"})

    def _tb(tx: float, ty: float, tw: float, th: float, txt: str, pt_sz: float, col: str = "#0F172A", bold: bool = False, align=PP_ALIGN.CENTER) -> None:
        box = slide.shapes.add_textbox(Mm(tx), Mm(ty), Mm(tw), Mm(th))
        tf = box.text_frame
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        add_pptx_rich_text(tf, txt, pt_sz, fs_seen, color_hex=col, bold=bold, align=align, font_family=ff)

    # 1. Central active-site motif
    center_motif = str(params.get("center_motif", "m_n4_graphene"))
    center_label = str(params.get("center_label", "Ni–N_4/C"))
    core_scale = s * 0.036
    c_bonds, c_atoms = _center_motif_geometry(params, cx, cy - s * 0.015, core_scale, pal)
    for x1, y1, x2, y2, is_d in c_bonds:
        _line(x1, y1, x2, y2, pal["metal"] if is_d else "#94A3B8", sw_pt=1.05 if is_d else 0.78, dashed=is_d)
    for ax, ay, akind in c_atoms:
        ar, afill, astroke = _atom_style(akind, pal, s * 0.0145)
        if akind == "C": ar = s * 0.0095
        _oval(ax, ay, ar, afill, astroke, sw_pt=0.65)
        if center_motif in ("single_atom_custom", "metal_cluster", "organocatalyst_center", "molecule"):
            _tb(ax - ar, ay - ar * 0.45, ar * 2, ar * 0.9, akind, 4.6, col="#0F172A", bold=True)
    if center_label:
        _tb(cx - 12.0, cy + s * 0.135 - 2.2, 24.0, 4.0, center_label, 6.6, col="#0F172A", bold=True)

    # 2. Reaction ring segmented arcs + labels
    pad_rad = math.asin(min(0.85, (r_node + 2.4) / max(1e-6, ring_r)))
    for i in range(n):
        a0 = math.radians(angles_deg[i])
        a1 = math.radians(angles_deg[(i + 1) % n])
        while a1 <= a0:
            a1 += 2.0 * math.pi
        sa = a0 + pad_rad
        ea = a1 - pad_rad
        if ea <= sa:
            continue
        is_hi = bool(steps[i].get("highlight_arc", False))
        col_a = pal["accent"] if is_hi else pal["arc"]
        n_seg = 12
        for k in range(n_seg):
            t0 = sa + (ea - sa) * (k / n_seg)
            t1 = sa + (ea - sa) * ((k + 1) / n_seg)
            _line(
                cx + ring_r * math.cos(t0),
                cy + ring_r * math.sin(t0),
                cx + ring_r * math.cos(t1),
                cy + ring_r * math.sin(t1),
                col_a,
                sw_pt=1.65 if is_hi else 1.25,
                arrow=(k == n_seg - 1),
                head=(bool(steps[i].get("reversible", False)) and k == 0),
            )
        mid_rad = 0.5 * (sa + ea)
        inc = steps[i].get("incoming")
        outg = steps[i].get("outgoing")
        note = steps[i].get("step_note")

        def _place_tb(lx: float, ly: float, anc: str, txt: str, col: str, bold: bool) -> None:
            tw = 26.0
            if anc == "start":
                _tb(lx, ly - 2.2, tw, 4.2, txt, 6.2, col=col, bold=bold, align=PP_ALIGN.LEFT)
            elif anc == "end":
                _tb(lx - tw, ly - 2.2, tw, 4.2, txt, 6.2, col=col, bold=bold, align=PP_ALIGN.RIGHT)
            else:
                _tb(lx - tw * 0.5, ly - 2.2, tw, 4.2, txt, 6.2, col=col, bold=bold, align=PP_ALIGN.CENTER)

        if inc and outg:
            if math.sin(mid_rad) > 0.65:
                _place_tb(cx + 10.5, cy + ring_r + 4.8, "start", str(inc), "#1E293B", False)
                _place_tb(cx - 10.5, cy + ring_r + 4.8, "end", str(outg), pal["oxygen"], True)
                # Matching ingress/egress branch connectors (mirrors SVG curved branches)
                _line(cx + 9.2, cy + ring_r + 3.8, cx + 2.2, cy + ring_r + 0.2, "#475569", sw_pt=0.85)
                _line(cx - 2.2, cy + ring_r + 0.2, cx - 9.2, cy + ring_r + 3.8, pal["oxygen"], sw_pt=0.85, arrow=True)
            else:
                lx_in, ly_in, anc_in = _arc_label_placement(cx, cy, ring_r, mid_rad - 0.14, 5.2)
                lx_out, ly_out, anc_out = _arc_label_placement(cx, cy, ring_r, mid_rad + 0.14, 5.2)
                _place_tb(lx_in, ly_in, anc_in, str(inc), "#1E293B", False)
                _place_tb(lx_out, ly_out, anc_out, str(outg), pal["oxygen"], True)
        elif inc:
            lx, ly, anc = _arc_label_placement(cx, cy, ring_r, mid_rad, 4.2)
            _place_tb(lx, ly - (0.5 if math.sin(mid_rad) < 0 else -1.5), anc, str(inc), "#0F172A", is_hi)
        elif outg:
            lx, ly, anc = _arc_label_placement(cx, cy, ring_r, mid_rad, 4.2)
            _place_tb(lx, ly - (0.5 if math.sin(mid_rad) < 0 else -1.5), anc, str(outg), pal["accent"] if "CO" in str(outg) else "#0F172A", True)

        if note:
            nx_t = cx + (ring_r - 5.2) * math.cos(mid_rad)
            ny_t = cy + (ring_r - 5.2) * math.sin(mid_rad)
            note_txt = str(note)
            nx_t, ny_t = _collision_free_cycle_label(nx_t, ny_t, note_txt, 5.6, internal_label_boxes)
            _tb(nx_t - 6.0, ny_t - 1.8, 12.0, 3.6, note_txt, 5.6, col=pal["accent"], bold=True)

    # 3. Intermediate nodes
    for i, st in enumerate(steps):
        ang = math.radians(angles_deg[i])
        nx = cx + ring_r * math.cos(ang)
        ny = cy + ring_r * math.sin(ang)
        is_hl = bool(st.get("highlight", False))
        _oval(nx, ny, r_node, "#FFFBF5" if is_hl else "#FFFFFF", pal["accent"] if is_hl else "#CBD5E1", sw_pt=1.4 if is_hl else 0.9)
        ads = _step_adsorbate_geometry(st, nx, ny, r_node)
        sx1, sy1, sx2, sy2 = ads["surf_line"]
        _line(sx1, sy1, sx2, sy2, "#475569", sw_pt=1.45)

        for bx1, by1, bx2, by2, order, is_d in ads["bonds"]:
            for px1, py1, px2, py2 in _parallel_bond_segments(bx1, by1, bx2, by2, order, sep=0.72):
                _line(px1, py1, px2, py2, pal["accent"] if is_d else "#334155", sw_pt=0.9 if order >= 2 else 1.15, dashed=is_d)

        for ax, ay, akind in ads["surf_atoms"]:
            ar, afill, astroke = _atom_style(akind, pal, r_node * 0.115)
            _oval(ax, ay, ar, afill, astroke, sw_pt=0.65)
        for ax, ay, akind in ads["atoms"]:
            ar, afill, astroke = _atom_style(akind, pal, r_node * 0.128)
            _oval(ax, ay, ar, afill, astroke, sw_pt=0.70)

        lbl = str(st.get("label", ""))
        if lbl:
            label_x, label_y = _collision_free_cycle_label(nx, ny + r_node * 0.72, lbl, 6.6, internal_label_boxes)
            _tb(label_x - r_node * 0.85, label_y - 2.1, r_node * 1.70, 3.8, lbl, 6.6, col=pal["accent"] if is_hl else "#0F172A", bold=True)

    # 4. Minimalist element key
    if lay["show_key"]:
        metal_sym = str(params.get("metal") or "Ni")
        key_items = params.get("element_key") or [
            (metal_sym, "M"),
            ("N", "N"),
            ("C", "C"),
            ("O", "O"),
            ("H", "H"),
        ]
        k_span = min(w * 0.76, len(key_items) * 14.0)
        kx0 = cx - k_span * 0.5 + (k_span / max(1, len(key_items))) * 0.5
        k_step = k_span / max(1, len(key_items))
        ky = lay["key_y"]
        for idx, item in enumerate(key_items):
            sym, ak = item[0], item[1]
            kx = kx0 + idx * k_step
            _, afill, astroke = _atom_style(ak, pal, 1.0)
            _oval(kx - 2.6, ky - 0.7, 1.25, afill, astroke, sw_pt=0.65)
            _tb(kx - 0.6, ky - 2.1, 8.0, 3.6, str(sym), 6.0, col="#334155", align=PP_ALIGN.LEFT)
