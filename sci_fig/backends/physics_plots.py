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
from pptx.enum.text import PP_ALIGN
from pptx.util import Mm, Pt

from sci_fig.compositor.chem_text import (
    DEFAULT_FONT_FAMILY,
    add_pptx_rich_text,
    append_svg_rich_text,
    hex_to_rgb,
    normalize_font_family,
)


def _el(tag: str, attrs: Optional[Dict[str, str]] = None, text: Optional[str] = None) -> ET.Element:
    e = ET.Element(tag, attrs or {})
    if text is not None:
        e.text = text
    return e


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
    for mid, mcol in ((f"{uid}_arr_e", "#1E4D6B"), (f"{uid}_arr_h", "#9A2B14")):
        mk = _el("marker", {"id": mid, "viewBox": "0 0 10 10", "refX": "8.5", "refY": "5", "markerWidth": "4.0", "markerHeight": "4.0", "orient": "auto"})
        mk.append(_el("path", {"d": "M 1 1.6 L 9 5 L 1 8.4 L 2.8 5 z", "fill": mcol}))
        defs.append(mk)

    # Minimalist y-axis
    parent.append(_el("line", {"x1": f"{px0:.2f}", "y1": f"{py0:.2f}", "x2": f"{px0:.2f}", "y2": f"{py1:.2f}", "stroke": "#0F172A", "stroke-width": "0.34"}))
    fs_seen: List[float] = []
    for tv in ticks:
        if not (e_bot - 1e-6 <= tv <= e_top + 1e-6):
            continue
        yy = ey(tv)
        parent.append(_el("line", {"x1": f"{px0 - 1.2:.2f}", "y1": f"{yy:.2f}", "x2": f"{px0:.2f}", "y2": f"{yy:.2f}", "stroke": "#0F172A", "stroke-width": "0.28"}))
        txt_t = f"−{abs(int(tv))}" if abs(tv - round(tv)) < 1e-6 and tv < 0 else f"{tv:g}"
        append_svg_rich_text(parent, px0 - 2.0, yy + 0.72, txt_t, 6.0, fs_seen, fill="#1E293B", anchor="end", font_family=ff)

    ymid = (py0 + py1) * 0.5
    ytxt = _el(
        "text",
        {
            "x": f"{x + 2.6:.2f}",
            "y": f"{ymid:.2f}",
            "font-family": ff,
            "font-size": "2.20",
            "font-weight": "bold",
            "fill": "#0F172A",
            "text-anchor": "middle",
            "transform": f"rotate(-90 {x + 2.6:.2f} {ymid:.2f})",
        },
        text=y_label,
    )
    parent.append(ytxt)

    n = len(layers)
    slot = pw / max(1, n)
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
            append_svg_rich_text(parent, cx, yf - 1.25, f"−{abs(ef):.1f}" if ef < 0 else f"{ef:.1f}", 5.8, fs_seen, fill=c_edge, anchor="middle", font_family=ff)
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

            cb_y_lbl = y_cb - (2.8 if (idx == 1 and show_transport) else 1.25)
            vb_y_lbl = y_vb - 1.1 if (py1 - y_vb < 4.5) else (y_vb + (3.8 if (idx == n - 2 and show_transport) else 2.7))
            cb_x_lbl = cx + (1.8 if lyr.get("highlight") else 0.0)
            vb_x_lbl = cx - (1.4 if lyr.get("highlight") else 0.0)
            append_svg_rich_text(parent, cb_x_lbl, cb_y_lbl, f"−{abs(cb):.1f}" if cb < 0 else f"{cb:.1f}", 5.8, fs_seen, fill=c_edge, weight="bold" if lyr.get("highlight") else "normal", anchor="middle", font_family=ff)
            append_svg_rich_text(parent, vb_x_lbl, vb_y_lbl, f"−{abs(vb):.1f}" if vb < 0 else f"{vb:.1f}", 5.8, fs_seen, fill=c_edge, weight="bold" if lyr.get("highlight") else "normal", anchor="middle", font_family=ff)

            if lyr.get("highlight") and show_transport:
                # Photoexcitation vertical arrow + hν / Eg inside open band gap
                parent.append(_el("line", {"x1": f"{cx - 2.2:.2f}", "y1": f"{y_vb - 1.0:.2f}", "x2": f"{cx - 2.2:.2f}", "y2": f"{y_cb + 1.2:.2f}", "stroke": c_edge, "stroke-width": "0.45", "marker-end": f"url(#{uid}_arr_h)"}))
                ym_gap = (y_cb + y_vb) * 0.5
                append_svg_rich_text(parent, cx + 2.4, ym_gap - 0.3, "hν", 6.0, fs_seen, fill=c_edge, weight="bold", anchor="middle", font_family=ff)
                if lyr.get("eg_label"):
                    append_svg_rich_text(parent, cx + 2.4, ym_gap + 2.2, str(lyr["eg_label"]), 5.4, fs_seen, fill="#64748B", anchor="middle", font_family=ff)
            rec["cb_y"], rec["vb_y"] = y_cb, y_vb

        append_svg_rich_text(parent, cx, py1 + 4.0, name, 6.2, fs_seen, fill=c_edge if lyr.get("highlight") else "#0F172A", weight="bold", anchor="middle", font_family=ff)
        col_geom.append(rec)

    # Cascade e- (left) & h+ (right) transport paths from highlighted active layer
    if show_transport and n >= 3:
        act_i = next((i for i, g in enumerate(col_geom) if g["highlight"] and "cb_y" in g), n // 2)
        act = col_geom[act_i]
        if "cb_y" in act and act_i > 0:
            pts_e: List[Tuple[float, float]] = [(act["cx"] - act["bw"] * 0.38, act["cb_y"] - 0.8)]
            for j in range(act_i - 1, -1, -1):
                g_j = col_geom[j]
                yj = (g_j.get("cb_y", g_j.get("ef_y", act["cb_y"]))) - 1.15
                if j > 0:
                    pts_e.append((g_j["cx"] + g_j["bw"] * 0.28, yj))
                    pts_e.append((g_j["cx"] - g_j["bw"] * 0.28, yj))
                else:
                    pts_e.append((g_j["cx"] + g_j["bw"] * 0.30, yj))
            d_e = f"M {pts_e[0][0]:.2f} {pts_e[0][1]:.2f} " + " ".join(f"L {px:.2f} {py:.2f}" for px, py in pts_e[1:])
            parent.append(_el("path", {"d": d_e, "fill": "none", "stroke": "#1E4D6B", "stroke-width": "0.46", "marker-end": f"url(#{uid}_arr_e)"}))
            ex, ey_c = pts_e[0]
            parent.append(_el("circle", {"cx": f"{ex:.2f}", "cy": f"{ey_c:.2f}", "r": "1.50", "fill": "#1E4D6B", "stroke": "#FFFFFF", "stroke-width": "0.20"}))
            append_svg_rich_text(parent, ex, ey_c + 0.55, "e^-", 5.4, fs_seen, fill="#FFFFFF", weight="bold", anchor="middle", font_family=ff)

        if "vb_y" in act and act_i < n - 1:
            pts_h: List[Tuple[float, float]] = [(act["cx"] + act["bw"] * 0.38, act["vb_y"] + 0.7)]
            for j in range(act_i + 1, n):
                g_j = col_geom[j]
                yj = (g_j.get("vb_y", g_j.get("ef_y", act["vb_y"]))) + 1.05
                if j < n - 1:
                    pts_h.append((g_j["cx"] - g_j["bw"] * 0.28, yj))
                    pts_h.append((g_j["cx"] + g_j["bw"] * 0.28, yj))
                else:
                    pts_h.append((g_j["cx"] - g_j["bw"] * 0.30, yj))
            d_h = f"M {pts_h[0][0]:.2f} {pts_h[0][1]:.2f} " + " ".join(f"L {px:.2f} {py:.2f}" for px, py in pts_h[1:])
            parent.append(_el("path", {"d": d_h, "fill": "none", "stroke": "#9A2B14", "stroke-width": "0.46", "marker-end": f"url(#{uid}_arr_h)"}))
            hx_c, hy_c = pts_h[0]
            parent.append(_el("circle", {"cx": f"{hx_c:.2f}", "cy": f"{hy_c:.2f}", "r": "1.50", "fill": "#FFFFFF", "stroke": "#B8381E", "stroke-width": "0.34"}))
            append_svg_rich_text(parent, hx_c, hy_c + 0.55, "h^+", 5.4, fs_seen, fill="#B8381E", weight="bold", anchor="middle", font_family=ff)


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
        txt_t = f"−{abs(int(tv))}" if abs(tv - round(tv)) < 1e-6 and tv < 0 else f"{tv:g}"
        _tb(px0 - 7.5, yy - 1.7, 5.6, 3.4, txt_t, 6.0, col="#1E293B", align=PP_ALIGN.RIGHT)

    yl = _tb(x - 1.5, (py0 + py1) * 0.5 - 2.0, 14.0, 4.0, y_label, 6.5, col="#0F172A", bold=True)
    yl.rotation = 270

    n = len(layers)
    slot = pw / max(1, n)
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
            _tb(cx - 5.5, yf - 3.6, 11.0, 3.2, f"−{abs(ef):.1f}" if ef < 0 else f"{ef:.1f}", 5.8, col=c_edge)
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

            cb_y_off = 5.2 if (idx == 1 and show_transport) else 3.8
            vb_y_off = 1.6 if (idx == n - 2 and show_transport) else 0.5
            _tb(cx - 5.5, y_cb - cb_y_off, 11.0, 3.2, f"−{abs(cb):.1f}" if cb < 0 else f"{cb:.1f}", 5.8, col=c_edge, bold=bool(lyr.get("highlight")))
            _tb(cx - 5.5, y_vb + vb_y_off if py1 - y_vb >= 4.5 else y_vb - 3.4, 11.0, 3.2, f"−{abs(vb):.1f}" if vb < 0 else f"{vb:.1f}", 5.8, col=c_edge, bold=bool(lyr.get("highlight")))
            if lyr.get("highlight") and show_transport:
                _line(cx - 2.0, y_vb - 0.8, cx - 2.0, y_cb + 1.0, c_edge, pt_w=1.2, arrow=True)
                _tb(cx - 0.5, (y_cb + y_vb) * 0.5 - 2.4, 8.0, 3.0, "hν", 6.0, col=c_edge, bold=True)
                if lyr.get("eg_label"):
                    _tb(cx - 1.5, (y_cb + y_vb) * 0.5 + 0.2, 10.0, 2.8, str(lyr["eg_label"]), 5.4, col="#64748B")
            rec["cb_y"], rec["vb_y"] = y_cb, y_vb

        _tb(cx - slot * 0.5, py1 + 1.4, slot, 4.2, str(lyr["name"]), 6.2, col=c_edge if lyr.get("highlight") else "#0F172A", bold=True)
        col_geom.append(rec)

    if show_transport and n >= 3:
        act_i = next((i for i, g in enumerate(col_geom) if g["highlight"] and "cb_y" in g), n // 2)
        act = col_geom[act_i]
        if "cb_y" in act and act_i > 0:
            pts_e: List[Tuple[float, float]] = [(act["cx"] - act["bw"] * 0.38, act["cb_y"] - 0.8)]
            for j in range(act_i - 1, -1, -1):
                g_j = col_geom[j]
                yj = (g_j.get("cb_y", g_j.get("ef_y", act["cb_y"]))) - 1.15
                if j > 0:
                    pts_e.append((g_j["cx"] + g_j["bw"] * 0.28, yj))
                    pts_e.append((g_j["cx"] - g_j["bw"] * 0.28, yj))
                else:
                    pts_e.append((g_j["cx"] + g_j["bw"] * 0.30, yj))
            for k in range(len(pts_e) - 1):
                _line(pts_e[k][0], pts_e[k][1], pts_e[k + 1][0], pts_e[k + 1][1], "#1E4D6B", pt_w=1.2, arrow=(k == len(pts_e) - 2))
            ex, ey_c = pts_e[0]
            ov_e = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(ex - 1.55), Mm(ey_c - 1.55), Mm(3.1), Mm(3.1))
            _strip_shadow(ov_e)
            ov_e.fill.solid()
            ov_e.fill.fore_color.rgb = RGBColor(*hex_to_rgb("#1E4D6B"))
            ov_e.line.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            ov_e.line.width = Pt(0.5)
            ov_e.text_frame.margin_left = ov_e.text_frame.margin_right = ov_e.text_frame.margin_top = ov_e.text_frame.margin_bottom = 0
            add_pptx_rich_text(ov_e.text_frame, "e^-", 5.4, fs_seen, color_hex="#FFFFFF", bold=True, font_family=ff)

        if "vb_y" in act and act_i < n - 1:
            pts_h: List[Tuple[float, float]] = [(act["cx"] + act["bw"] * 0.38, act["vb_y"] + 0.7)]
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
            ov_h = slide.shapes.add_shape(MSO_SHAPE.OVAL, Mm(hx_c - 1.55), Mm(hy_c - 1.55), Mm(3.1), Mm(3.1))
            _strip_shadow(ov_h)
            ov_h.fill.solid()
            ov_h.fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            ov_h.line.color.rgb = RGBColor(*hex_to_rgb("#B8381E"))
            ov_h.line.width = Pt(0.85)
            ov_h.text_frame.margin_left = ov_h.text_frame.margin_right = ov_h.text_frame.margin_top = ov_h.text_frame.margin_bottom = 0
            add_pptx_rich_text(ov_h.text_frame, "h^+", 5.4, fs_seen, color_hex="#B8381E", bold=True, font_family=ff)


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
    g_min = float(params.get("y_min", min(-0.3, min(all_vals) - 0.3)))
    g_max = float(params.get("y_max", max(1.6, max(all_vals) + 0.3)))

    pad_l, pad_r, pad_t, pad_b = 11.2, 3.0, 5.0, 11.0
    px0, px1 = x + pad_l, x + w - pad_r
    py0, py1 = y + pad_t, y + h - pad_b
    pw_mm, ph_mm = max(12.0, px1 - px0), max(12.0, py1 - py0)
    fs_seen: List[float] = []

    def gy(val: float) -> float:
        return py0 + ((g_max - val) / max(1e-6, g_max - g_min)) * ph_mm

    parent.append(_el("line", {"x1": f"{px0:.2f}", "y1": f"{py0:.2f}", "x2": f"{px0:.2f}", "y2": f"{py1:.2f}", "stroke": "#0F172A", "stroke-width": "0.34"}))
    parent.append(_el("line", {"x1": f"{px0:.2f}", "y1": f"{py1:.2f}", "x2": f"{px1:.2f}", "y2": f"{py1:.2f}", "stroke": "#0F172A", "stroke-width": "0.34"}))

    step_v = 0.5
    v_cur = math.ceil(g_min / step_v) * step_v
    while v_cur <= g_max + 1e-6:
        yy = gy(v_cur)
        parent.append(_el("line", {"x1": f"{px0 - 1.1:.2f}", "y1": f"{yy:.2f}", "x2": f"{px0:.2f}", "y2": f"{yy:.2f}", "stroke": "#0F172A", "stroke-width": "0.28"}))
        if abs(v_cur) < 1e-6:
            parent.append(_el("line", {"x1": f"{px0:.2f}", "y1": f"{yy:.2f}", "x2": f"{px1:.2f}", "y2": f"{yy:.2f}", "stroke": "#CBD5E1", "stroke-width": "0.22"}))
            v_lbl = "0.0"
        elif v_cur < 0.0:
            v_lbl = f"−{abs(v_cur):.1f}"
        else:
            v_lbl = f"{v_cur:.1f}"
        append_svg_rich_text(parent, px0 - 1.9, yy + 0.72, v_lbl, 5.8, fs_seen, fill="#1E293B", anchor="end", font_family=ff)
        v_cur += step_v

    ymid = (py0 + py1) * 0.5
    parent.append(
        _el(
            "text",
            {"x": f"{x + 2.6:.2f}", "y": f"{ymid:.2f}", "font-family": ff, "font-size": "2.20", "font-weight": "bold", "fill": "#0F172A", "text-anchor": "middle", "transform": f"rotate(-90 {x + 2.6:.2f} {ymid:.2f})"},
            text=y_label,
        )
    )
    append_svg_rich_text(parent, (px0 + px1) * 0.5, y + h - 1.6, x_label, 6.2, fs_seen, fill="#0F172A", weight="bold", anchor="middle", font_family=ff)

    n_st = len(states)
    seg_w = (pw_mm / max(1, n_st)) * 0.52
    centers = [px0 + (i + 0.5) * (pw_mm / max(1, n_st)) for i in range(n_st)]

    for p_i, pw_spec in enumerate(pathways):
        col = _resolve_color(pw_spec, "color", colors, "#B7791F" if p_i == 0 else "#94A3B8")
        vals = [float(v) for v in pw_spec["values"]]
        is_d = bool(pw_spec.get("dashed", False))
        sw_bar = "0.62" if is_d else "0.84"
        for i in range(min(n_st, len(vals))):
            cx = centers[i]
            yv = gy(vals[i])
            parent.append(_el("line", {"x1": f"{cx - seg_w * 0.5:.2f}", "y1": f"{yv:.2f}", "x2": f"{cx + seg_w * 0.5:.2f}", "y2": f"{yv:.2f}", "stroke": col, "stroke-width": sw_bar, "stroke-linecap": "round"}))
            if i + 1 < min(n_st, len(vals)):
                nx, ny = centers[i + 1], gy(vals[i + 1])
                la = {"x1": f"{cx + seg_w * 0.5:.2f}", "y1": f"{yv:.2f}", "x2": f"{nx - seg_w * 0.5:.2f}", "y2": f"{ny:.2f}", "stroke": col, "stroke-width": "0.34"}
                if is_d:
                    la["stroke-dasharray"] = "1.1,0.9"
                parent.append(_el("line", la))
        # Direct inline top-right legend item
        lx, ly = px1 - 22.0, py0 + 1.8 + p_i * 3.8
        l_at = {"x1": f"{lx:.2f}", "y1": f"{ly:.2f}", "x2": f"{lx + 4.4:.2f}", "y2": f"{ly:.2f}", "stroke": col, "stroke-width": sw_bar}
        if is_d:
            l_at["stroke-dasharray"] = "1.3,0.8"
        parent.append(_el("line", l_at))
        append_svg_rich_text(parent, lx + 5.4, ly + 0.72, str(pw_spec.get("label", f"Path {p_i + 1}")), 5.6, fs_seen, fill="#1E293B" if not is_d else "#64748B", weight="bold" if not is_d else "normal", anchor="start", font_family=ff)

    for i, st_lbl in enumerate(states):
        append_svg_rich_text(parent, centers[i], py1 + 3.8, st_lbl, 5.8, fs_seen, fill="#0F172A", weight="bold", anchor="middle", font_family=ff)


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
    g_min = float(params.get("y_min", min(-0.3, min(all_vals) - 0.3)))
    g_max = float(params.get("y_max", max(1.6, max(all_vals) + 0.3)))

    pad_l, pad_r, pad_t, pad_b = 11.2, 3.0, 5.0, 11.0
    px0, px1 = x + pad_l, x + w - pad_r
    py0, py1 = y + pad_t, y + h - pad_b
    pw_mm, ph_mm = max(12.0, px1 - px0), max(12.0, py1 - py0)
    fs_seen: List[float] = []

    def gy(val: float) -> float:
        return py0 + ((g_max - val) / max(1e-6, g_max - g_min)) * ph_mm

    def _line(x1, y1, x2, y2, col_hex, pt_w=0.9, dashed=False):
        ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(x1), Mm(y1), Mm(x2), Mm(y2))
        _strip_shadow(ln)
        ln.line.color.rgb = RGBColor(*hex_to_rgb(col_hex))
        ln.line.width = Pt(pt_w)
        if dashed:
            lxml_et.SubElement(ln.line._get_or_add_ln(), "{http://schemas.openxmlformats.org/drawingml/2006/main}prstDash").set("val", "dash")

    def _tb(tx, ty, tw, th, txt, pt_sz, col="#0F172A", bold=False, align=PP_ALIGN.CENTER):
        box = slide.shapes.add_textbox(Mm(tx), Mm(ty), Mm(tw), Mm(th))
        tf = box.text_frame
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        add_pptx_rich_text(tf, txt, pt_sz, fs_seen, color_hex=col, bold=bold, align=align, font_family=ff)
        return box

    _line(px0, py0, px0, py1, "#0F172A", pt_w=0.95)
    _line(px0, py1, px1, py1, "#0F172A", pt_w=0.95)
    yl = _tb(x - 1.5, (py0 + py1) * 0.5 - 2.0, 14.0, 4.0, y_label, 6.5, col="#0F172A", bold=True)
    yl.rotation = 270
    _tb(px0, y + h - 4.2, pw_mm, 3.8, x_label, 6.2, col="#0F172A", bold=True)

    n_st = len(states)
    seg_w = (pw_mm / max(1, n_st)) * 0.52
    centers = [px0 + (i + 0.5) * (pw_mm / max(1, n_st)) for i in range(n_st)]
    for p_i, pw_spec in enumerate(pathways):
        col = _resolve_color(pw_spec, "color", colors, "#B7791F" if p_i == 0 else "#94A3B8")
        vals = [float(v) for v in pw_spec["values"]]
        is_d = bool(pw_spec.get("dashed", False))
        for i in range(min(n_st, len(vals))):
            cx, yv = centers[i], gy(vals[i])
            _line(cx - seg_w * 0.5, yv, cx + seg_w * 0.5, yv, col, pt_w=1.6 if is_d else 2.1)
            if i + 1 < min(n_st, len(vals)):
                _line(cx + seg_w * 0.5, yv, centers[i + 1] - seg_w * 0.5, gy(vals[i + 1]), col, pt_w=0.9, dashed=is_d)
        lx, ly = px1 - 22.0, py0 + 1.8 + p_i * 3.8
        _line(lx, ly, lx + 4.4, ly, col, pt_w=1.8, dashed=is_d)
        _tb(lx + 5.0, ly - 1.6, 16.5, 3.2, str(pw_spec.get("label", f"Path {p_i + 1}")), 5.6, col="#1E293B", bold=not is_d, align=PP_ALIGN.LEFT)

    for i, st_lbl in enumerate(states):
        _tb(centers[i] - seg_w * 0.8, py1 + 1.2, seg_w * 1.6, 3.8, st_lbl, 5.8, col="#0F172A", bold=True)
