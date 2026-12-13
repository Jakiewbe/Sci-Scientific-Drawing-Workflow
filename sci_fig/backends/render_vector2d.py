"""Unified native 2D scientific vector renderer for both SVG and PPTX (vector_2d modality)."""
from __future__ import annotations

from typing import Any, Dict, List
from xml.etree import ElementTree as ET

from lxml import etree as lxml_et
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Mm, Pt


def _hex_rgb(h: str):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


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


def _classify_group_2d(group: Dict[str, Any], obj_map: Dict[str, Dict[str, Any]]) -> str:
    gens = [obj_map[oid]["generator"] for oid in group["member_object_ids"]]
    if "beaker_liquid" in gens:
        return "beaker_liquid"
    if "substrate_slab" in gens or "electrolyte_slab" in gens:
        return "solid_liquid_interface"
    if "crystal_cif" in gens:
        return "crystal_cif"
    if "core_shell_cutaway" in gens:
        return "core_shell_cutaway"
    if "porous_sphere" in gens:
        return "porous_sphere"
    return gens[0]


def project_anchor_vector2d(
    anchor: Dict[str, Any],
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
) -> tuple[float, float]:
    """Return normalized (u, v) in [0, 1]^2 matching exact drawn feature locations in vector_2d modality."""
    kind = _classify_group_2d(group, obj_map)
    obj = obj_map[anchor["object_id"]]
    gen = obj["generator"]
    p = obj.get("params", {})
    aid = anchor["anchor_id"].lower()

    if kind == "core_shell_cutaway":
        rc = float(p.get("core_radius", 0.52))
        ts = float(p.get("shell_thickness", 0.24))
        to = float(p.get("outer_coating", 0.12))
        tot = max(1e-6, rc + ts + to)
        rmax = 0.36
        if "shell" in aid or "rim" in aid:
            # Outer-right edge inside the C-shell band [rc/tot, (rc+ts)/tot] * rmax
            r_shell_band = rmax * (rc + ts * 0.90) / tot
            return (round(0.5 + r_shell_band * 0.99, 5), round(0.52 + r_shell_band * 0.14, 5))
        return (0.5, 0.52)

    if kind == "solid_liquid_interface":
        if gen == "ion_cluster" or "ion" in aid:
            # Matches upper-center Li+ ion drawn at (-0.04, -0.34) relative to (cx=0.5, y_sub=0.72)
            return (0.46, 0.38)
        if gen == "sei_ring" or "sei" in aid or "front" in aid:
            return (0.5, 0.70)
        # Active particle core centered at (0.5, 0.72 - 0.20*0.85 = 0.55)
        return (0.5, 0.55)

    return (0.5, 0.52)


def render_svg_vector2d(
    group: Dict[str, Any], obj_map: Dict[str, Dict[str, Any]], colors: Dict[str, str], x: float, y: float, w: float, h: float
) -> ET.Element:
    kind = _classify_group_2d(group, obj_map)
    g = _el("g", {"id": f"vec2d_{group['group_id']}", "data-kind": kind})
    cx, cy, s = x + w * 0.5, y + h * 0.52, min(w, h)
    p0 = obj_map[group["member_object_ids"][0]].get("params", {})

    if kind == "beaker_liquid":
        c_liq = colors.get(p0.get("liquid_color_key", "precursor_liquid"), "#4C9BE8")
        bw, bh = s * 0.52, s * 0.64
        bx, by = cx - bw / 2, cy - bh / 2
        lh = bh * float(p0.get("liquid_fill", 0.62))
        ly = by + bh - lh
        d_liq = f"M {bx+1:.2f},{ly:.2f} Q {cx:.2f},{ly+2:.2f} {bx+bw-1:.2f},{ly:.2f} L {bx+bw-1:.2f},{by+bh-1:.2f} L {bx+1:.2f},{by+bh-1:.2f} Z"
        g.append(_el("path", {"d": d_liq, "fill": c_liq, "fill-opacity": "0.72"}))
        g.append(_el("rect", {"x": f"{bx:.2f}", "y": f"{by:.2f}", "width": f"{bw:.2f}", "height": f"{bh:.2f}", "rx": "1.6", "fill": "#E8F4FD", "fill-opacity": "0.22", "stroke": "#334155", "stroke-width": "0.65"}))
        g.append(_el("rect", {"x": f"{cx-bw*0.24:.2f}", "y": f"{by+bh-2.8:.2f}", "width": f"{bw*0.48:.2f}", "height": "1.8", "rx": "0.9", "fill": "#F8FAFC", "stroke": "#64748B", "stroke-width": "0.3"}))
    elif kind == "core_shell_cutaway":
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
    elif kind == "porous_sphere":
        c_mat = colors.get(p0.get("matrix_color_key", "porous_matrix"), "#2A6F7F")
        rmax = s * 0.36
        g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{cy:.2f}", "r": f"{rmax:.2f}", "fill": c_mat, "stroke": "#134E4A", "stroke-width": "0.55"}))
        for ox, oy, pr in [(-0.45,-0.35,0.15),(0.35,-0.40,0.14),(0.04,0.02,0.17),(-0.46,0.24,0.14),(0.42,0.28,0.15),(0.03,0.54,0.12)]:
            g.append(_el("circle", {"cx": f"{cx+ox*rmax:.2f}", "cy": f"{cy+oy*rmax:.2f}", "r": f"{pr*rmax:.2f}", "fill": "#F8FAFC", "stroke": "#0F3D3E", "stroke-width": "0.3"}))
    elif kind == "crystal_cif":
        c_a = colors.get("li_ion", "#7B61FF")
        c_b = colors.get("sei_layer", "#3BB273")
        box = s * 0.62
        bx, by = cx - box / 2, cy - box / 2
        g.append(_el("rect", {"x": f"{bx:.2f}", "y": f"{by:.2f}", "width": f"{box:.2f}", "height": f"{box:.2f}", "fill": "none", "stroke": "#334155", "stroke-width": "0.45"}))
        for r in range(3):
            for c_i in range(3):
                px, py = bx + (c_i / 2.0) * box, by + (r / 2.0) * box
                is_li = (r + c_i) % 2 == 0
                g.append(_el("circle", {"cx": f"{px:.2f}", "cy": f"{py:.2f}", "r": "2.1" if not is_li else "1.6", "fill": c_a if is_li else c_b, "stroke": "#1E293B", "stroke-width": "0.25"}))
    else:  # solid_liquid_interface
        y_sub = y + h * 0.72
        g.append(_el("rect", {"x": f"{x+2:.2f}", "y": f"{y_sub - h*0.48:.2f}", "width": f"{w-4:.2f}", "height": f"{h*0.48:.2f}", "fill": colors.get("electrolyte", "#A8D5E5"), "fill-opacity": "0.42", "stroke": "#64748B", "stroke-width": "0.3"}))
        g.append(_el("rect", {"x": f"{x+1.5:.2f}", "y": f"{y_sub:.2f}", "width": f"{w-3:.2f}", "height": f"{h*0.18:.2f}", "rx": "1.0", "fill": colors.get("substrate", "#5C677D"), "stroke": "#1E293B", "stroke-width": "0.45"}))
        g.append(_el("rect", {"x": f"{cx-s*0.26:.2f}", "y": f"{y_sub-1.6:.2f}", "width": f"{s*0.52:.2f}", "height": "1.6", "rx": "0.6", "fill": colors.get("sei_layer", "#67B99A"), "stroke": "#065F46", "stroke-width": "0.3"}))
        pr = s * 0.20
        g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{y_sub-pr*0.85:.2f}", "r": f"{pr:.2f}", "fill": colors.get("carbon_shell", "#3D5A80"), "stroke": "#1E293B", "stroke-width": "0.4"}))
        g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{y_sub-pr*0.85:.2f}", "r": f"{pr*0.65:.2f}", "fill": colors.get("core_material", "#C95B3C")}))
        for ix, iy in [(-0.28,-0.24),(0.24,-0.28),(-0.04,-0.34),(0.30,-0.08)]:
            g.append(_el("circle", {"cx": f"{cx+ix*w:.2f}", "cy": f"{y_sub+iy*h:.2f}", "r": "1.4", "fill": colors.get("li_ion", "#E6A817"), "stroke": "#92400E", "stroke-width": "0.25"}))
    return g


def render_pptx_vector2d(
    slide, group: Dict[str, Any], obj_map: Dict[str, Dict[str, Any]], colors: Dict[str, str], x: float, y: float, w: float, h: float
) -> None:
    kind = _classify_group_2d(group, obj_map)
    cx, cy, s = x + w * 0.5, y + h * 0.52, min(w, h)
    p0 = obj_map[group["member_object_ids"][0]].get("params", {})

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

    if kind == "beaker_liquid":
        bw, bh = s * 0.52, s * 0.64
        bx, by = cx - bw / 2, cy - bh / 2
        lh = bh * float(p0.get("liquid_fill", 0.62))
        _rect(bx, by, bw, bh, "#E8F4FD", "#334155", alpha=0.25, rounded=True, sw=0.8)
        _rect(bx + 0.8, by + bh - lh, bw - 1.6, lh - 0.8, colors.get(p0.get("liquid_color_key", "precursor_liquid"), "#4C9BE8"), None, alpha=0.72)
        _rect(cx - bw * 0.24, by + bh - 2.6, bw * 0.48, 1.6, "#F8FAFC", "#64748B", rounded=True, sw=0.4)
    elif kind == "core_shell_cutaway":
        rc = float(p0.get("core_radius", 0.52))
        ts = float(p0.get("shell_thickness", 0.24))
        to = float(p0.get("outer_coating", 0.12))
        tot = max(1e-6, rc + ts + to)
        rmax = s * 0.36
        if to > 1e-4:
            _oval(cx, cy, rmax, "#A7D3F5", "#3B82F6", alpha=0.45)
        _oval(cx, cy, rmax * (rc + ts) / tot, colors.get(p0.get("shell_color_key", "carbon_shell"), "#3D5A80"), "#1E293B", sw=0.7)
        _oval(cx, cy, rmax * rc / tot, colors.get(p0.get("core_color_key", "core_material"), "#C95B3C"), "#7F1D1D")
    elif kind == "porous_sphere":
        rmax = s * 0.36
        _oval(cx, cy, rmax, colors.get(p0.get("matrix_color_key", "porous_matrix"), "#2A6F7F"), "#134E4A", sw=0.7)
        for ox, oy, pr in [(-0.45,-0.35,0.15),(0.35,-0.40,0.14),(0.04,0.02,0.17),(-0.46,0.24,0.14),(0.42,0.28,0.15),(0.03,0.54,0.12)]:
            _oval(cx + ox * rmax, cy + oy * rmax, pr * rmax, "#F8FAFC", "#0F3D3E", sw=0.4)
    elif kind == "crystal_cif":
        box = s * 0.62
        bx, by = cx - box / 2, cy - box / 2
        _rect(bx, by, box, box, "#FFFFFF", "#334155", alpha=0.05, sw=0.6)
        for r in range(3):
            for c_i in range(3):
                is_li = (r + c_i) % 2 == 0
                _oval(bx + (c_i / 2.0) * box, by + (r / 2.0) * box, 1.6 if is_li else 2.1, colors.get("li_ion", "#7B61FF") if is_li else colors.get("sei_layer", "#3BB273"), "#1E293B", sw=0.3)
    else:
        y_sub = y + h * 0.72
        _rect(x + 2, y_sub - h * 0.48, w - 4, h * 0.48, colors.get("electrolyte", "#A8D5E5"), "#64748B", alpha=0.42, sw=0.4)
        _rect(x + 1.5, y_sub, w - 3, h * 0.18, colors.get("substrate", "#5C677D"), "#1E293B", rounded=True)
        _rect(cx - s * 0.26, y_sub - 1.6, s * 0.52, 1.6, colors.get("sei_layer", "#67B99A"), "#065F46", rounded=True, sw=0.4)
        pr = s * 0.20
        _oval(cx, y_sub - pr * 0.85, pr, colors.get("carbon_shell", "#3D5A80"), "#1E293B")
        _oval(cx, y_sub - pr * 0.85, pr * 0.65, colors.get("core_material", "#C95B3C"), None)
        for ix, iy in [(-0.28,-0.24),(0.24,-0.28),(-0.04,-0.34),(0.30,-0.08)]:
            _oval(cx + ix * w, y_sub + iy * h, 1.4, colors.get("li_ion", "#E6A817"), "#92400E", sw=0.35)
