"""Native 2D Quantitative Scientific Plot Generators (SVG + Editable Native PPTX).

Provides publication-grade physics/chemistry plots that render identically in both
SVG and native editable PPTX shapes/text, and can be embedded directly inside
`hybrid_3d` figures alongside 3D Blender Cycles panels:
  1. `band_alignment`: Open-continuum semiconductor/metal energy-band alignment diagram
     (CB fades upward, VB fades downward, metallic Fermi seas fade below E_F, hν + e-/h+ cascade).
  2. `energy_profile`: Gibbs free-energy / reaction coordinate step profile
     (multi-pathway solid/dashed comparison + direct inline legend).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from lxml import etree as lxml_et
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Mm, Pt

from sci_fig.compositor.chem_text import (
    DEFAULT_FONT_FAMILY,
    add_pptx_rich_text,
    append_svg_rich_text,
    hex_to_rgb,
    normalize_font_family,
)
from sci_fig.compositor.layout_guard import boxes_overlap, estimate_text_bbox_mm
from sci_fig.compositor.svg_arrows import append_svg_arrow_line, append_svg_arrow_polyline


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


def _default_band_layers() -> List[Dict[str, Any]]:
    return [
        {"name": "ITO", "kind": "metal", "ef": -4.7, "color": "#2B7A9E", "fill_color": "#7EC4E0"},
        {"name": "SnO_2", "kind": "semiconductor", "cb": -4.2, "vb": -7.8, "color": "#2B7A9E"},
        {"name": "CsPbI_3", "kind": "semiconductor", "cb": -3.78, "vb": -5.50, "color": "#B8381E", "highlight": True, "eg_label": "1.72 eV"},
        {"name": "Spiro", "kind": "semiconductor", "cb": -2.2, "vb": -5.2, "color": "#3D4B6E"},
        {"name": "Au", "kind": "metal", "ef": -5.1, "color": "#B7831B", "fill_color": "#E6B442"},
    ]


def _resolve_color(spec: Dict[str, Any], key: str, colors: Dict[str, str], default_hex: str) -> str:
    ck = spec.get(f"{key}_key")
    if isinstance(ck, str) and ck in colors:
        return colors[ck]
    raw = spec.get(key)
    if isinstance(raw, str) and raw.startswith("#") and len(raw) == 7:
        return raw
    return default_hex


def _fmt_tick_minus(val: float, decimals: Optional[int] = None) -> str:
    """Format numeric axis tick with true Unicode minus U+2212 and zero '-0.0' artifacts."""
    if abs(val) < 1e-9:
        return f"{0.0:.{decimals}f}" if decimals is not None else "0"
    if decimals is not None:
        return f"−{abs(val):.{decimals}f}" if val < 0 else f"{val:.{decimals}f}"
    if abs(val - round(val)) < 1e-6:
        return f"−{abs(int(round(val)))}" if val < 0 else f"{int(round(val))}"
    return f"−{abs(val):g}" if val < 0 else f"{val:g}"


def _collision_free_label(x: float, y: float, text: str, font_pt: float, occupied: List[Tuple[float, float, float, float]], *, anchor: str = "middle") -> Tuple[float, float]:
    """Nudge internal plot labels until their measured boxes clear neighbors."""
    candidates = [(x, y), (x, y - 1.8), (x, y + 1.8), (x - 1.8, y), (x + 1.8, y)]
    for cx, cy in candidates:
        bb = estimate_text_bbox_mm(cx, cy, text, font_pt, anchor=anchor)
        if all(not boxes_overlap(bb, other, pad=0.25) for other in occupied):
            occupied.append(bb)
            return cx, cy
    bb = estimate_text_bbox_mm(x, y, text, font_pt, anchor=anchor)
    occupied.append(bb)
    return x, y


_CARRIER_BADGE_R_MM = 1.90
_CARRIER_BADGE_FONT_PT = 6.0


def _band_labels(layers, show, px, slot, bottom, ey):
    """Place numbers against both badge extents before either writer emits text."""
    n = len(layers)
    active = next((i for i,l in enumerate(layers) if l.get("highlight") and l.get("kind")!="metal"), n//2)
    badges = []
    if show and n >= 3 and layers[active].get("kind") != "metal":
        layer = layers[active]
        bw_act = min(slot*.72, 14.5 if layer.get("highlight") else 11.2)
        cx = px+(active+.5)*slot
        if active:
            badges.append((cx - 0.46*bw_act, ey(layer.get("cb",-3.8)) - 1.55))
        if active < n-1:
            badges.append((cx + 0.48*bw_act, ey(layer.get("vb",-5.5)) + 2.05))
    positions = {}
    for i,layer in enumerate(layers):
        if layer.get("kind") == "metal":
            continue
        cx = px+(i+.5)*slot
        for key,default,side in (("cb",-3.8,-1), ("vb",-5.5,1)):
            val = float(layer.get(key,default))
            y = ey(val)
            offset = (-3.1 if i < active and show else -1.35) if side<0 else (4.1 if i>active and show else 2.9)
            if side>0 and bottom-y<4.5:
                offset = -1.25
            label = _fmt_tick_minus(val,decimals=1)
            vb_nudge = 3.4 if side > 0 and len(layers) >= 5 and i == active else 1.4
            primary_x = cx - (vb_nudge if side > 0 else 0.0)
            if key == "vb":
                positions[i,key] = primary_x, y + offset, label
                continue
            for x0,y0 in [(primary_x,y+offset),(cx-side*min(.28*slot,3.),y+offset),
                          (cx,y+(-3.4 if side<0 else 5.1)),(cx,y-3.5),
                          (cx-side*min(.36*slot,3.6),y+offset),(cx,y-4.4)]:
                bb = estimate_text_bbox_mm(x0,y0,label,5.8)
                if all(not boxes_overlap(bb,(u-_CARRIER_BADGE_R_MM,v-_CARRIER_BADGE_R_MM,u+_CARRIER_BADGE_R_MM,v+_CARRIER_BADGE_R_MM),.45) for u,v in badges):
                    positions[i,key] = x0,y0,label
                    break
            else:
                # Preserve the centered carrier label when every conservative
                # probe is occupied. The badge collision is checked by the
                # emitted SVG audit for the strict journal path.
                if key == "vb" and i == active:
                    positions[i,key] = primary_x, y + offset, label
                else:
                    raise ValueError(f"No space for {label} next to carrier")
    return positions


def render_svg_band_alignment(
    parent: ET.Element,
    params: Dict[str, Any],
    colors: Dict[str, str],
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    font_family: str = DEFAULT_FONT_FAMILY,
    uid: str = "ba",
) -> None:
    """Render an open-continuum semiconductor & metal energy-band alignment diagram in SVG."""
    ff = normalize_font_family(font_family)
    layers = params.get("layers") or _default_band_layers()
    e_top, e_bot = [float(v) for v in (params.get("y_range") or [-1.6, -8.4])]
    ticks = [float(v) for v in (params.get("y_ticks") or [-2, -4, -6, -8])]
    y_label = str(params.get("y_label", "Energy (eV)"))
    show_transport = bool(params.get("show_transport", True))

    pad_l, pad_r, pad_t, pad_b = 11.2, 2.4, 2.6, 7.6
    px0, px1 = x + pad_l, x + w - pad_r
    py0, py1 = y + pad_t, y + h - pad_b
    pw = max(12.0, px1 - px0)
    ph = max(12.0, py1 - py0)

    def ey(e_val: float) -> float:
        return py0 + ((e_val - e_top) / (e_bot - e_top)) * ph

    defs = _el("defs")
    parent.append(defs)

    # Minimalist y-axis
    parent.append(_el("line", {"x1": f"{px0:.2f}", "y1": f"{py0:.2f}", "x2": f"{px0:.2f}", "y2": f"{py1:.2f}", "stroke": "#0F172A", "stroke-width": "0.34"}))
    fs_seen: List[float] = []
    internal_label_boxes: List[Tuple[float, float, float, float]] = []
    for tv in ticks:
        if not (e_bot - 1e-6 <= tv <= e_top + 1e-6):
            continue
        yy = ey(tv)
        parent.append(_el("line", {"x1": f"{px0 - 1.2:.2f}", "y1": f"{yy:.2f}", "x2": f"{px0:.2f}", "y2": f"{yy:.2f}", "stroke": "#0F172A", "stroke-width": "0.28"}))
        txt_t = _fmt_tick_minus(tv)
        append_svg_rich_text(parent, px0 - 2.0, yy + 0.72, txt_t, 6.0, fs_seen, fill="#1E293B", anchor="end", font_family=ff)

    ymid = (py0 + py1) * 0.5
    append_svg_rich_text(
        parent, x + 2.6, ymid, y_label, 6.5, fs_seen, weight="bold", font_family=ff,
        transform=f"rotate(-90 {x + 2.6:.2f} {ymid:.2f})",
    )

    n = len(layers)
    slot = pw / max(1, n)
    numbers = _band_labels(layers, show_transport, px0, slot, py1, ey)
    band_fade = min(5.6, ph * 0.16)
    col_geom: List[Dict[str, Any]] = []

    for idx, lyr in enumerate(layers):
        cx = px0 + (idx + 0.5) * slot
        bw = min(slot * 0.72, 14.5 if lyr.get("highlight") else 11.2)
        c_edge = _resolve_color(lyr, "color", colors, "#2B7A9E")
        c_fill = _resolve_color(lyr, "fill_color", colors, c_edge)
        kind = str(lyr.get("kind", "semiconductor")).lower()
        name = str(lyr["name"])
        rec: Dict[str, Any] = {"cx": cx, "bw": bw, "kind": kind, "color": c_edge, "highlight": bool(lyr.get("highlight"))}

        if kind == "metal":
            ef = float(lyr.get("ef", -4.8))
            yf = ey(ef)
            gid_m = f"{uid}_m_{idx}"
            lg = _el("linearGradient", {"id": gid_m, "x1": "0", "y1": "0", "x2": "0", "y2": "1"})
            lg.append(_el("stop", {"offset": "0%", "stop-color": c_fill, "stop-opacity": "0.48"}))
            lg.append(_el("stop", {"offset": "100%", "stop-color": c_fill, "stop-opacity": "0.04"}))
            defs.append(lg)
            fh = min(py1 - yf, max(5.0, ph * 0.32))
            parent.append(_el("rect", {"x": f"{cx - bw * 0.5:.2f}", "y": f"{yf:.2f}", "width": f"{bw:.2f}", "height": f"{max(0.5, fh):.2f}", "fill": f"url(#{gid_m})"}))
            parent.append(_el("line", {"x1": f"{cx - bw * 0.5:.2f}", "y1": f"{yf:.2f}", "x2": f"{cx + bw * 0.5:.2f}", "y2": f"{yf:.2f}", "stroke": c_edge, "stroke-width": "0.62"}))
            ef_lbl_x = cx - (bw * 0.14 if (show_transport and idx == 0) else 0.0)
            ef_lbl_y = yf - (1.90 if (show_transport and idx == 0) else 1.25)
            append_svg_rich_text(parent, ef_lbl_x, ef_lbl_y, f"−{abs(ef):.1f}" if ef < 0 else f"{ef:.1f}", 5.8, fs_seen, fill=c_edge, anchor="middle", font_family=ff)
            rec["ef_y"] = yf
        else:
            cb = float(lyr.get("cb", -3.8))
            vb = float(lyr.get("vb", -5.5))
            y_cb, y_vb = ey(cb), ey(vb)
            gid_up = f"{uid}_up_{idx}"
            lg_u = _el("linearGradient", {"id": gid_up, "x1": "0", "y1": "1", "x2": "0", "y2": "0"})
            lg_u.append(_el("stop", {"offset": "0%", "stop-color": c_fill, "stop-opacity": "0.34"}))
            lg_u.append(_el("stop", {"offset": "100%", "stop-color": c_fill, "stop-opacity": "0.0"}))
            defs.append(lg_u)
            y_cb_top = max(py0, y_cb - band_fade)
            parent.append(_el("rect", {"x": f"{cx - bw * 0.5:.2f}", "y": f"{y_cb_top:.2f}", "width": f"{bw:.2f}", "height": f"{max(0.5, y_cb - y_cb_top):.2f}", "fill": f"url(#{gid_up})"}))
            parent.append(_el("line", {"x1": f"{cx - bw * 0.5:.2f}", "y1": f"{y_cb:.2f}", "x2": f"{cx + bw * 0.5:.2f}", "y2": f"{y_cb:.2f}", "stroke": c_edge, "stroke-width": "0.66" if lyr.get("highlight") else "0.60"}))

            gid_dn = f"{uid}_dn_{idx}"
            lg_d = _el("linearGradient", {"id": gid_dn, "x1": "0", "y1": "0", "x2": "0", "y2": "1"})
            lg_d.append(_el("stop", {"offset": "0%", "stop-color": c_fill, "stop-opacity": "0.34"}))
            lg_d.append(_el("stop", {"offset": "100%", "stop-color": c_fill, "stop-opacity": "0.0"}))
            defs.append(lg_d)
            dh = min(py1 - y_vb, band_fade + 1.2)
            parent.append(_el("rect", {"x": f"{cx - bw * 0.5:.2f}", "y": f"{y_vb:.2f}", "width": f"{bw:.2f}", "height": f"{max(0.5, dh):.2f}", "fill": f"url(#{gid_dn})"}))
            parent.append(_el("line", {"x1": f"{cx - bw * 0.5:.2f}", "y1": f"{y_vb:.2f}", "x2": f"{cx + bw * 0.5:.2f}", "y2": f"{y_vb:.2f}", "stroke": c_edge, "stroke-width": "0.66" if lyr.get("highlight") else "0.60"}))

            for key in ("cb","vb"):
                lx,ly,value = numbers[idx,key]
                append_svg_rich_text(parent,lx,ly,value,5.8,fs_seen,fill=c_edge,anchor="middle",
                                     weight="bold" if lyr.get("highlight") else "normal",font_family=ff)

            if lyr.get("highlight") and show_transport:
                # Photoexcitation vertical arrow + hν / Eg inside open band gap
                append_svg_arrow_line(
                    parent, cx - 2.2, y_vb - 1.0, cx - 2.2, y_cb + 1.2,
                    color=c_edge, stroke_width_mm=0.45, head_style="dart", head_len_mm=1.45,
                )
                ym_gap = (y_cb + y_vb) * 0.5
                h_x, h_y = _collision_free_label(cx + 2.4, ym_gap - 0.3, "hν", 6.0, internal_label_boxes)
                append_svg_rich_text(parent, h_x, h_y, "hν", 6.0, fs_seen, fill=c_edge, weight="bold", anchor="middle", font_family=ff)
                if lyr.get("eg_label"):
                    eg = str(lyr["eg_label"])
                    eg_x, eg_y = _collision_free_label(cx + 2.4, ym_gap + 2.2, eg, 5.4, internal_label_boxes)
                    append_svg_rich_text(parent, eg_x, eg_y, eg, 5.4, fs_seen, fill="#64748B", anchor="middle", font_family=ff)
            rec["cb_y"], rec["vb_y"] = y_cb, y_vb

        append_svg_rich_text(parent, cx, py1 + 4.0, name, 6.2, fs_seen, fill=c_edge if lyr.get("highlight") else "#0F172A", weight="bold", anchor="middle", font_family=ff)
        col_geom.append(rec)

    # Cascade e- (left) & h+ (right) transport paths from highlighted active layer
    if show_transport and n >= 3:
        act_i = next((i for i, g in enumerate(col_geom) if g["highlight"] and "cb_y" in g), n // 2)
        act = col_geom[act_i]
        if "cb_y" in act and act_i > 0:
            pts_e: List[Tuple[float, float]] = [(act["cx"] - act["bw"] * 0.46, act["cb_y"] - 1.55)]
            for j in range(act_i - 1, -1, -1):
                g_j = col_geom[j]
                yj = (g_j.get("cb_y", g_j.get("ef_y", act["cb_y"]))) - (0.85 if j == 0 else 1.15)
                if j > 0:
                    pts_e.append((g_j["cx"] + g_j["bw"] * 0.28, yj))
                    pts_e.append((g_j["cx"] - g_j["bw"] * 0.28, yj))
                else:
                    pts_e.append((g_j["cx"] + g_j["bw"] * 0.44, yj))
            append_svg_arrow_polyline(
                parent, pts_e, color="#1E4D6B", stroke_width_mm=0.46, head_style="dart", head_len_mm=1.50,
            )
            ex, ey_c = pts_e[0]
            parent.append(_el("circle", {"cx": f"{ex:.2f}", "cy": f"{ey_c:.2f}", "r": f"{_CARRIER_BADGE_R_MM:.2f}", "fill": "#1E4D6B", "stroke": "#FFFFFF", "stroke-width": "0.20"}))
            append_svg_rich_text(parent, ex, ey_c + _CARRIER_BADGE_FONT_PT * 0.3528 * 0.40, "e^−", _CARRIER_BADGE_FONT_PT, fs_seen, fill="#FFFFFF", weight="bold", anchor="middle", font_family=ff)

        if "vb_y" in act and act_i < n - 1:
            pts_h: List[Tuple[float, float]] = [(act["cx"] + act["bw"] * 0.48, act["vb_y"] + 2.05)]
            for j in range(act_i + 1, n):
                g_j = col_geom[j]
                yj = (g_j.get("vb_y", g_j.get("ef_y", act["vb_y"]))) + 1.05
                if j < n - 1:
                    pts_h.append((g_j["cx"] - g_j["bw"] * 0.28, yj))
                    pts_h.append((g_j["cx"] + g_j["bw"] * 0.28, yj))
                else:
                    pts_h.append((g_j["cx"] - g_j["bw"] * 0.30, yj))
            append_svg_arrow_polyline(
                parent, pts_h, color="#9A2B14", stroke_width_mm=0.46, head_style="dart", head_len_mm=1.50,
            )
            hx_c, hy_c = pts_h[0]
            parent.append(_el("circle", {"cx": f"{hx_c:.2f}", "cy": f"{hy_c:.2f}", "r": f"{_CARRIER_BADGE_R_MM:.2f}", "fill": "#FFFFFF", "stroke": "#B8381E", "stroke-width": "0.34"}))
            append_svg_rich_text(parent, hx_c, hy_c + _CARRIER_BADGE_FONT_PT * 0.3528 * 0.40, "h^+", _CARRIER_BADGE_FONT_PT, fs_seen, fill="#B8381E", weight="bold", anchor="middle", font_family=ff)


def render_pptx_band_alignment(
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
    """Native editable PPTX counterpart of `band_alignment` (open-continuum bands + editable text)."""
    ff = normalize_font_family(font_family)
    layers = params.get("layers") or _default_band_layers()
    e_top, e_bot = [float(v) for v in (params.get("y_range") or [-1.6, -8.4])]
    ticks = [float(v) for v in (params.get("y_ticks") or [-2, -4, -6, -8])]
    y_label = str(params.get("y_label", "Energy (eV)"))
    show_transport = bool(params.get("show_transport", True))

    pad_l, pad_r, pad_t, pad_b = 11.2, 2.4, 2.6, 7.6
    px0, px1 = x + pad_l, x + w - pad_r
    py0, py1 = y + pad_t, y + h - pad_b
    pw = max(12.0, px1 - px0)
    ph = max(12.0, py1 - py0)
    fs_seen: List[float] = []
    internal_label_boxes: List[Tuple[float, float, float, float]] = []

    def ey(e_val: float) -> float:
        return py0 + ((e_val - e_top) / (e_bot - e_top)) * ph

    def _line(x1, y1, x2, y2, col_hex, pt_w=0.9, arrow=False):
        ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(x1), Mm(y1), Mm(x2), Mm(y2))
        _strip_shadow(ln)
        ln.line.color.rgb = RGBColor(*hex_to_rgb(col_hex))
        ln.line.width = Pt(pt_w)
        if arrow:
            te = lxml_et.SubElement(ln.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd")
            te.set("type", "triangle")
            te.set("w", "sm")
            te.set("len", "sm")

    def _tb(tx, ty, tw, th, txt, pt_sz, col="#0F172A", bold=False, align=PP_ALIGN.CENTER):
        box = slide.shapes.add_textbox(Mm(tx), Mm(ty), Mm(tw), Mm(th))
        tf = box.text_frame
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        add_pptx_rich_text(tf, txt, pt_sz, fs_seen, color_hex=col, bold=bold, align=align, font_family=ff)
        return box

    _line(px0, py0, px0, py1, "#0F172A", pt_w=0.95)
    for tv in ticks:
        if not (e_bot - 1e-6 <= tv <= e_top + 1e-6):
            continue
        yy = ey(tv)
        _line(px0 - 1.2, yy, px0, yy, "#0F172A", pt_w=0.8)
        txt_t = _fmt_tick_minus(tv)
        _tb(px0 - 7.5, yy - 1.7, 5.6, 3.4, txt_t, 6.0, col="#1E293B", align=PP_ALIGN.RIGHT)

    yl = _tb(x - 1.5, (py0 + py1) * 0.5 - 2.0, 14.0, 4.0, y_label, 6.5, col="#0F172A", bold=True)
    yl.rotation = 270

    n = len(layers)
    slot = pw / max(1, n)
    numbers = _band_labels(layers, show_transport, px0, slot, py1, ey)
    band_fade = min(5.4, ph * 0.16)
    col_geom: List[Dict[str, Any]] = []
    for idx, lyr in enumerate(layers):
        cx = px0 + (idx + 0.5) * slot
        bw = min(slot * 0.72, 14.5 if lyr.get("highlight") else 11.2)
        c_edge = _resolve_color(lyr, "color", colors, "#2B7A9E")
        c_fill = _resolve_color(lyr, "fill_color", colors, c_edge)
        kind = str(lyr.get("kind", "semiconductor")).lower()
        rec: Dict[str, Any] = {"cx": cx, "bw": bw, "kind": kind, "color": c_edge, "highlight": bool(lyr.get("highlight"))}

        if kind == "metal":
            ef = float(lyr.get("ef", -4.8))
            yf = ey(ef)
            fh = min(py1 - yf, max(5.0, ph * 0.30))
            sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(cx - bw * 0.5), Mm(yf), Mm(bw), Mm(max(0.5, fh)))
            _strip_shadow(sh)
            sh.fill.solid()
            sh.fill.fore_color.rgb = RGBColor(*hex_to_rgb(c_fill))
            _set_pptx_fill_alpha(sh, 0.24)
            sh.line.fill.background()
            _line(cx - bw * 0.5, yf, cx + bw * 0.5, yf, c_edge, pt_w=1.7)
            ef_lbl_x = cx - (bw * 0.14 if (show_transport and idx == 0) else 0.0)
            ef_lbl_top = yf - (4.25 if (show_transport and idx == 0) else 3.6)
            _tb(ef_lbl_x - 5.5, ef_lbl_top, 11.0, 3.2, f"−{abs(ef):.1f}" if ef < 0 else f"{ef:.1f}", 5.8, col=c_edge)
            rec["ef_y"] = yf
        else:
            cb, vb = float(lyr.get("cb", -3.8)), float(lyr.get("vb", -5.5))
            y_cb, y_vb = ey(cb), ey(vb)
            y_cb_top = max(py0, y_cb - band_fade)
            sh_u = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(cx - bw * 0.5), Mm(y_cb_top), Mm(bw), Mm(max(0.5, y_cb - y_cb_top)))
            _strip_shadow(sh_u)
            sh_u.fill.solid()
            sh_u.fill.fore_color.rgb = RGBColor(*hex_to_rgb(c_fill))
            _set_pptx_fill_alpha(sh_u, 0.18)
            sh_u.line.fill.background()
            _line(cx - bw * 0.5, y_cb, cx + bw * 0.5, y_cb, c_edge, pt_w=1.75)

            dh = min(py1 - y_vb, band_fade + 1.0)
            sh_d = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(cx - bw * 0.5), Mm(y_vb), Mm(bw), Mm(max(0.5, dh)))
            _strip_shadow(sh_d)
            sh_d.fill.solid()
            sh_d.fill.fore_color.rgb = RGBColor(*hex_to_rgb(c_fill))
            _set_pptx_fill_alpha(sh_d, 0.18)
            sh_d.line.fill.background()
            _line(cx - bw * 0.5, y_vb, cx + bw * 0.5, y_vb, c_edge, pt_w=1.75)

            for key in ("cb","vb"):
                lx,ly,value = numbers[idx,key]
                tb = _tb(lx-2.7, ly-2.15, 5.4, 2.8, value, 5.8, col=c_edge, bold=bool(lyr.get("highlight")))
                tb.text_frame.word_wrap = False
            if lyr.get("highlight") and show_transport:
                _line(cx - 2.0, y_vb - 0.8, cx - 2.0, y_cb + 1.0, c_edge, pt_w=1.2, arrow=True)
                h_x, h_y = _collision_free_label(cx + 2.4, (y_cb + y_vb) * 0.5 - 0.3, "hν", 6.0, internal_label_boxes)
                _tb(h_x - 4.0, h_y - 2.1, 8.0, 3.0, "hν", 6.0, col=c_edge, bold=True)
                if lyr.get("eg_label"):
                    eg_txt = str(lyr["eg_label"])
                    eg_x, eg_y = _collision_free_label(cx + 3.5, (y_cb + y_vb) * 0.5 + 2.1, eg_txt, 5.4, internal_label_boxes)
                    _tb(eg_x - 5.0, eg_y - 1.9, 10.0, 2.8, eg_txt, 5.4, col="#64748B")
            rec["cb_y"], rec["vb_y"] = y_cb, y_vb

        _tb(cx - slot * 0.5, py1 + 1.4, slot, 4.2, str(lyr["name"]), 6.2, col=c_edge if lyr.get("highlight") else "#0F172A", bold=True)
        col_geom.append(rec)

    if show_transport and n >= 3:
        act_i = next((i for i, g in enumerate(col_geom) if g["highlight"] and "cb_y" in g), n // 2)
        act = col_geom[act_i]
        if "cb_y" in act and act_i > 0:
            pts_e: List[Tuple[float, float]] = [(act["cx"] - act["bw"] * 0.46, act["cb_y"] - 1.55)]
            for j in range(act_i - 1, -1, -1):
                g_j = col_geom[j]
                yj = (g_j.get("cb_y", g_j.get("ef_y", act["cb_y"]))) - (0.85 if j == 0 else 1.15)
                if j > 0:
                    pts_e.append((g_j["cx"] + g_j["bw"] * 0.28, yj))
                    pts_e.append((g_j["cx"] - g_j["bw"] * 0.28, yj))
                else:
                    pts_e.append((g_j["cx"] + g_j["bw"] * 0.44, yj))
            for k in range(len(pts_e) - 1):
                _line(pts_e[k][0], pts_e[k][1], pts_e[k + 1][0], pts_e[k + 1][1], "#1E4D6B", pt_w=1.2, arrow=(k == len(pts_e) - 2))
            ex, ey_c = pts_e[0]
            r_b = _CARRIER_BADGE_R_MM
            ov_e = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(ex - r_b), Mm(ey_c - r_b), Mm(2.0 * r_b), Mm(2.0 * r_b))
            _strip_shadow(ov_e)
            ov_e.fill.solid()
            ov_e.fill.fore_color.rgb = RGBColor(*hex_to_rgb("#1E4D6B"))
            ov_e.line.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            ov_e.line.width = Pt(0.5)
            ov_e.text_frame.margin_left = ov_e.text_frame.margin_right = ov_e.text_frame.margin_top = ov_e.text_frame.margin_bottom = 0
            ov_e.text_frame.word_wrap = False
            ov_e.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            add_pptx_rich_text(ov_e.text_frame, "e^−", _CARRIER_BADGE_FONT_PT, fs_seen, color_hex="#FFFFFF", bold=True, font_family=ff)

        if "vb_y" in act and act_i < n - 1:
            pts_h: List[Tuple[float, float]] = [(act["cx"] + act["bw"] * 0.48, act["vb_y"] + 2.05)]
            for j in range(act_i + 1, n):
                g_j = col_geom[j]
                yj = (g_j.get("vb_y", g_j.get("ef_y", act["vb_y"]))) + 1.05
                if j < n - 1:
                    pts_h.append((g_j["cx"] - g_j["bw"] * 0.28, yj))
                    pts_h.append((g_j["cx"] + g_j["bw"] * 0.28, yj))
                else:
                    pts_h.append((g_j["cx"] - g_j["bw"] * 0.30, yj))
            for k in range(len(pts_h) - 1):
                _line(pts_h[k][0], pts_h[k][1], pts_h[k + 1][0], pts_h[k + 1][1], "#9A2B14", pt_w=1.2, arrow=(k == len(pts_h) - 2))
            hx_c, hy_c = pts_h[0]
            r_b = _CARRIER_BADGE_R_MM
            ov_h = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(hx_c - r_b), Mm(hy_c - r_b), Mm(2.0 * r_b), Mm(2.0 * r_b))
            _strip_shadow(ov_h)
            ov_h.fill.solid()
            ov_h.fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            ov_h.line.color.rgb = RGBColor(*hex_to_rgb("#B8381E"))
            ov_h.line.width = Pt(0.85)
            ov_h.text_frame.margin_left = ov_h.text_frame.margin_right = ov_h.text_frame.margin_top = ov_h.text_frame.margin_bottom = 0
            ov_h.text_frame.word_wrap = False
            ov_h.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            add_pptx_rich_text(ov_h.text_frame, "h^+", _CARRIER_BADGE_FONT_PT, fs_seen, color_hex="#B8381E", bold=True, font_family=ff)


def _energy_ticks(g_min: float, g_max: float, step_v: float, max_ticks: int = 41) -> List[float]:
    """Return bounded, integer-indexed y-axis tick values (guaranteed finite termination)."""
    if not (math.isfinite(g_min) and math.isfinite(g_max) and math.isfinite(step_v) and step_v > 0.0 and g_max > g_min):
        return []
    k_start = math.ceil(g_min / step_v - 1e-9)
    k_end = math.floor(g_max / step_v + 1e-9)
    if k_end < k_start:
        return []
    count = min(max_ticks, k_end - k_start + 1)
    ticks: List[float] = []
    for i in range(count):
        v = (k_start + i) * step_v
        if v <= g_max + 1e-6:
            ticks.append(v)
    return ticks


def render_svg_energy_profile(
    parent: ET.Element,
    params: Dict[str, Any],
    colors: Dict[str, str],
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    font_family: str = DEFAULT_FONT_FAMILY,
    uid: str = "ep",
) -> None:
    """Render a quantitative Gibbs free-energy step diagram (ΔG vs. Reaction coordinate) in SVG."""
    ff = normalize_font_family(font_family)
    states = [str(s) for s in (params.get("states") or ["CO_2 + *", "*COOH", "*CO", "CO + *"])]
    pathways = params.get("pathways") or [
        {"label": "Ni–N_4/C", "values": [0.0, 0.58, 0.08, 0.20], "color": "#B7791F", "dashed": False},
        {"label": "N-graphene", "values": [0.0, 1.42, 0.36, 0.20], "color": "#94A3B8", "dashed": True},
    ]
    y_label = str(params.get("y_label", "ΔG (eV)"))
    x_label = str(params.get("x_label", "Reaction coordinate"))
    all_vals = [float(v) for pw in pathways for v in pw["values"]]
    y_min_raw = params.get("y_min")
    y_max_raw = params.get("y_max")
    y_step_raw = params.get("y_step")
    g_min = float(y_min_raw) if y_min_raw is not None else min(-0.3, min(all_vals) - 0.3)
    g_max = float(y_max_raw) if y_max_raw is not None else max(1.6, max(all_vals) + 0.3)

    pad_l, pad_r, pad_t, pad_b = 11.2, 3.0, 5.0, 12.0
    px0, px1 = x + pad_l, x + w - pad_r
    py0, py1 = y + pad_t, y + h - pad_b
    pw_mm, ph_mm = max(12.0, px1 - px0), max(12.0, py1 - py0)
    fs_seen: List[float] = []

    def gy(val: float) -> float:
        return py0 + ((g_max - val) / max(1e-6, g_max - g_min)) * ph_mm

    parent.append(_el("line", {"x1": f"{px0:.2f}", "y1": f"{py0:.2f}", "x2": f"{px0:.2f}", "y2": f"{py1:.2f}", "stroke": "#0F172A", "stroke-width": "0.34"}))
    parent.append(_el("line", {"x1": f"{px0:.2f}", "y1": f"{py1:.2f}", "x2": f"{px1:.2f}", "y2": f"{py1:.2f}", "stroke": "#0F172A", "stroke-width": "0.34"}))

    step_v = float(y_step_raw) if y_step_raw is not None else 0.5
    for v_cur in _energy_ticks(g_min, g_max, step_v):
        yy = gy(v_cur)
        parent.append(_el("line", {"x1": f"{px0 - 1.1:.2f}", "y1": f"{yy:.2f}", "x2": f"{px0:.2f}", "y2": f"{yy:.2f}", "stroke": "#0F172A", "stroke-width": "0.28"}))
        if abs(v_cur) < 1e-6:
            parent.append(_el("line", {"x1": f"{px0:.2f}", "y1": f"{yy:.2f}", "x2": f"{px1:.2f}", "y2": f"{yy:.2f}", "stroke": "#CBD5E1", "stroke-width": "0.24", "stroke-dasharray": "1.2,1.0"}))
        v_lbl = _fmt_tick_minus(v_cur, decimals=1)
        append_svg_rich_text(parent, px0 - 1.9, yy + 0.72, v_lbl, 6.0, fs_seen, fill="#1E293B", anchor="end", font_family=ff)

    ymid = (py0 + py1) * 0.5
    append_svg_rich_text(
        parent, x + 2.6, ymid, y_label, 6.5, fs_seen, weight="bold", font_family=ff,
        transform=f"rotate(-90 {x + 2.6:.2f} {ymid:.2f})",
    )
    append_svg_rich_text(parent, (px0 + px1) * 0.5, y + h - 2.5, x_label, 6.2, fs_seen, fill="#0F172A", weight="bold", anchor="middle", font_family=ff)

    n_st = len(states)
    seg_w = (pw_mm / max(1, n_st)) * 0.52
    centers = [px0 + (i + 0.5) * (pw_mm / max(1, n_st)) for i in range(n_st)]
    show_values = bool(params.get("show_values", False))

    for p_i, pw_spec in enumerate(pathways):
        col = _resolve_color(pw_spec, "color", colors, "#B7791F" if p_i == 0 else "#94A3B8")
        vals = [float(v) for v in pw_spec["values"]]
        is_d = bool(pw_spec.get("dashed", False))
        sw_bar = "0.66" if is_d else "0.90"
        for i in range(min(n_st, len(vals))):
            cx = centers[i]
            yv = gy(vals[i])
            parent.append(_el("line", {"x1": f"{cx - seg_w * 0.5:.2f}", "y1": f"{yv:.2f}", "x2": f"{cx + seg_w * 0.5:.2f}", "y2": f"{yv:.2f}", "stroke": col, "stroke-width": sw_bar, "stroke-linecap": "round"}))
            if show_values and i > 0 and not (p_i > 0 and i < len(pathways[0]["values"]) and abs(vals[i] - float(pathways[0]["values"][i])) < 0.03):
                other_vals = pathways[1]["values"] if (p_i == 0 and len(pathways) > 1) else pathways[0]["values"]
                is_shared = (len(pathways) > 1 and i < len(other_vals) and abs(vals[i] - float(other_vals[i])) < 0.03)
                is_lower = (p_i == 0 and len(pathways) > 1 and i < len(pathways[1]["values"]) and vals[i] < float(pathways[1]["values"][i]) - 0.12)
                vy_lbl = yv + 3.2 if is_lower else yv - 1.5
                v_col = "#1E293B" if is_shared else col
                append_svg_rich_text(parent, cx, vy_lbl, _fmt_tick_minus(vals[i], decimals=2), 6.0, fs_seen, fill=v_col, weight="bold" if (not is_d or is_shared) else "normal", anchor="middle", font_family=ff)
            if i + 1 < min(n_st, len(vals)):
                nx, ny = centers[i + 1], gy(vals[i + 1])
                la = {"x1": f"{cx + seg_w * 0.5:.2f}", "y1": f"{yv:.2f}", "x2": f"{nx - seg_w * 0.5:.2f}", "y2": f"{ny:.2f}", "stroke": col, "stroke-width": "0.34"}
                if is_d:
                    la["stroke-dasharray"] = "1.1,0.9"
                parent.append(_el("line", la))
        lx, ly = px1 - 24.0, py0 + 1.8 + p_i * 4.2
        l_at = {"x1": f"{lx:.2f}", "y1": f"{ly:.2f}", "x2": f"{lx + 5.0:.2f}", "y2": f"{ly:.2f}", "stroke": col, "stroke-width": sw_bar}
        if is_d:
            l_at["stroke-dasharray"] = "1.3,0.8"
        parent.append(_el("line", l_at))
        append_svg_rich_text(parent, lx + 6.0, ly + 0.72, str(pw_spec.get("label", f"Path {p_i + 1}")), 6.0, fs_seen, fill="#0F172A" if not is_d else "#475569", weight="bold" if not is_d else "normal", anchor="start", font_family=ff)

    dc = params.get("delta_callout")
    if isinstance(dc, dict) and len(pathways) >= 2:
        st_idx = int(dc.get("state_index", 1))
        if 0 <= st_idx < min(n_st, len(pathways[0]["values"]), len(pathways[1]["values"])):
            v0 = float(pathways[0]["values"][st_idx])
            v1 = float(pathways[1]["values"][st_idx])
            ddg = v0 - v1
            y_hi, y_lo = gy(max(v0, v1)), gy(min(v0, v1))
            if abs(y_lo - y_hi) >= 4.0:
                d_col = _resolve_color(dc, "color", colors, "#C0392B")
                # Place vertical arrow strictly INSIDE the open gap between plateaus (zero diagonal crossing!)
                dx_a = centers[st_idx] - seg_w * 0.44
                append_svg_arrow_line(
                    parent,
                    dx_a,
                    y_hi + 1.1,
                    dx_a,
                    y_lo - 1.1,
                    color=d_col,
                    stroke_width_mm=0.36,
                    arrow_start=True,
                    arrow_end=True,
                    head_style="dart",
                    head_len_mm=1.15,
                    group_id=f"{uid}_darr",
                )
                y_mid_d = (y_hi + y_lo) * 0.5
                prefix_clean = str(dc.get("prefix", "ΔΔG")).replace("=", "").strip()
                append_svg_rich_text(parent, dx_a + 1.2, y_mid_d - 1.0, prefix_clean, 6.0, fs_seen, fill=d_col, weight="bold", anchor="start", font_family=ff)
                append_svg_rich_text(parent, dx_a + 1.2, y_mid_d + 2.2, f"{_fmt_tick_minus(ddg, decimals=2)} eV", 6.0, fs_seen, fill=d_col, weight="bold", anchor="start", font_family=ff)

    for i, st_lbl in enumerate(states):
        append_svg_rich_text(parent, centers[i], py1 + 3.8, st_lbl, 6.0, fs_seen, fill="#0F172A", weight="bold", anchor="middle", font_family=ff)


def render_pptx_energy_profile(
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
    """Native editable PPTX counterpart of `energy_profile`."""
    ff = normalize_font_family(font_family)
    states = [str(s) for s in (params.get("states") or ["CO_2 + *", "*COOH", "*CO", "CO + *"])]
    pathways = params.get("pathways") or [
        {"label": "Ni–N_4/C", "values": [0.0, 0.58, 0.08, 0.20], "color": "#B7791F", "dashed": False},
        {"label": "N-graphene", "values": [0.0, 1.42, 0.36, 0.20], "color": "#94A3B8", "dashed": True},
    ]
    y_label = str(params.get("y_label", "ΔG (eV)"))
    x_label = str(params.get("x_label", "Reaction coordinate"))
    all_vals = [float(v) for pw in pathways for v in pw["values"]]
    y_min_raw = params.get("y_min")
    y_max_raw = params.get("y_max")
    y_step_raw = params.get("y_step")
    g_min = float(y_min_raw) if y_min_raw is not None else min(-0.3, min(all_vals) - 0.3)
    g_max = float(y_max_raw) if y_max_raw is not None else max(1.6, max(all_vals) + 0.3)

    pad_l, pad_r, pad_t, pad_b = 11.2, 3.0, 5.0, 12.0
    px0, px1 = x + pad_l, x + w - pad_r
    py0, py1 = y + pad_t, y + h - pad_b
    pw_mm, ph_mm = max(12.0, px1 - px0), max(12.0, py1 - py0)
    fs_seen: List[float] = []

    def gy(val: float) -> float:
        return py0 + ((g_max - val) / max(1e-6, g_max - g_min)) * ph_mm

    def _line(x1, y1, x2, y2, col_hex, pt_w=0.9, dashed=False, arrow_both=False):
        ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(x1), Mm(y1), Mm(x2), Mm(y2))
        _strip_shadow(ln)
        ln.line.color.rgb = RGBColor(*hex_to_rgb(col_hex))
        ln.line.width = Pt(pt_w)
        ln_el = ln.line._get_or_add_ln()
        if dashed:
            lxml_et.SubElement(ln_el, "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")
        if arrow_both:
            lxml_et.SubElement(ln_el, "{http://schemas.openxmlformats.org/drawingml/2006/main}headEnd", {"type": "triangle", "w": "sm", "len": "sm"})
            lxml_et.SubElement(ln_el, "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd", {"type": "triangle", "w": "sm", "len": "sm"})

    def _tb(tx, ty, tw, th, txt, pt_sz, col="#0F172A", bold=False, align=PP_ALIGN.CENTER):
        box = slide.shapes.add_textbox(Mm(tx), Mm(ty), Mm(tw), Mm(th))
        tf = box.text_frame
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        add_pptx_rich_text(tf, txt, pt_sz, fs_seen, color_hex=col, bold=bold, align=align, font_family=ff)
        return box

    _line(px0, py0, px0, py1, "#0F172A", pt_w=0.95)
    _line(px0, py1, px1, py1, "#0F172A", pt_w=0.95)
    step_v = float(y_step_raw) if y_step_raw is not None else 0.5
    for v_cur in _energy_ticks(g_min, g_max, step_v):
        yy = gy(v_cur)
        _line(px0 - 1.1, yy, px0, yy, "#0F172A", pt_w=0.78)
        if abs(v_cur) < 1e-6:
            _line(px0, yy, px1, yy, "#CBD5E1", pt_w=0.65, dashed=True)
        _tb(px0 - 9.0, yy - 1.5, 7.0, 3.0, _fmt_tick_minus(v_cur, decimals=1), 6.0, col="#1E293B", align=PP_ALIGN.RIGHT)

    yl = _tb(x - 1.5, (py0 + py1) * 0.5 - 2.0, 14.0, 4.0, y_label, 6.5, col="#0F172A", bold=True)
    yl.rotation = 270
    _tb(px0, y + h - 4.9, pw_mm, 3.8, x_label, 6.2, col="#0F172A", bold=True)

    n_st = len(states)
    seg_w = (pw_mm / max(1, n_st)) * 0.52
    centers = [px0 + (i + 0.5) * (pw_mm / max(1, n_st)) for i in range(n_st)]
    show_values = bool(params.get("show_values", False))
    for p_i, pw_spec in enumerate(pathways):
        col = _resolve_color(pw_spec, "color", colors, "#B7791F" if p_i == 0 else "#94A3B8")
        vals = [float(v) for v in pw_spec["values"]]
        is_d = bool(pw_spec.get("dashed", False))
        for i in range(min(n_st, len(vals))):
            cx, yv = centers[i], gy(vals[i])
            _line(cx - seg_w * 0.5, yv, cx + seg_w * 0.5, yv, col, pt_w=1.8 if is_d else 2.4)
            if show_values and i > 0 and not (p_i > 0 and i < len(pathways[0]["values"]) and abs(vals[i] - float(pathways[0]["values"][i])) < 0.03):
                other_vals = pathways[1]["values"] if (p_i == 0 and len(pathways) > 1) else pathways[0]["values"]
                is_shared = (len(pathways) > 1 and i < len(other_vals) and abs(vals[i] - float(other_vals[i])) < 0.03)
                is_lower = (p_i == 0 and len(pathways) > 1 and i < len(pathways[1]["values"]) and vals[i] < float(pathways[1]["values"][i]) - 0.12)
                vy_lbl = yv + 0.6 if is_lower else yv - 3.6
                v_col = "#1E293B" if is_shared else col
                _tb(cx - 5.5, vy_lbl, 11.0, 3.2, _fmt_tick_minus(vals[i], decimals=2), 6.0, col=v_col, bold=(not is_d or is_shared))
            if i + 1 < min(n_st, len(vals)):
                _line(cx + seg_w * 0.5, yv, centers[i + 1] - seg_w * 0.5, gy(vals[i + 1]), col, pt_w=0.95, dashed=is_d)
        lx, ly = px1 - 24.0, py0 + 1.8 + p_i * 4.2
        _line(lx, ly, lx + 5.0, ly, col, pt_w=1.9, dashed=is_d)
        _tb(lx + 5.8, ly - 1.6, 18.0, 3.4, str(pw_spec.get("label", f"Path {p_i + 1}")), 6.0, col="#0F172A" if not is_d else "#475569", bold=not is_d, align=PP_ALIGN.LEFT)

    dc = params.get("delta_callout")
    if isinstance(dc, dict) and len(pathways) >= 2:
        st_idx = int(dc.get("state_index", 1))
        if 0 <= st_idx < min(n_st, len(pathways[0]["values"]), len(pathways[1]["values"])):
            v0 = float(pathways[0]["values"][st_idx])
            v1 = float(pathways[1]["values"][st_idx])
            ddg = v0 - v1
            y_hi, y_lo = gy(max(v0, v1)), gy(min(v0, v1))
            if abs(y_lo - y_hi) >= 4.0:
                d_col = _resolve_color(dc, "color", colors, "#C0392B")
                dx_a = centers[st_idx] - seg_w * 0.44
                _line(dx_a, y_hi + 1.1, dx_a, y_lo - 1.1, d_col, pt_w=1.0, arrow_both=True)
                y_mid_d = (y_hi + y_lo) * 0.5
                prefix_clean = str(dc.get("prefix", "ΔΔG")).replace("=", "").strip()
                _tb(dx_a + 1.0, y_mid_d - 3.4, 14.0, 3.0, prefix_clean, 6.0, col=d_col, bold=True, align=PP_ALIGN.LEFT)
                _tb(dx_a + 1.0, y_mid_d - 0.3, 14.0, 3.0, f"{_fmt_tick_minus(ddg, decimals=2)} eV", 6.0, col=d_col, bold=True, align=PP_ALIGN.LEFT)

    for i, st_lbl in enumerate(states):
        _tb(centers[i] - seg_w * 0.85, py1 + 1.2, seg_w * 1.7, 3.8, st_lbl, 6.0, col="#0F172A", bold=True)
