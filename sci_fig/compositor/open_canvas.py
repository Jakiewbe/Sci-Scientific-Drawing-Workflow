"""Shared print geometry for embedded photographs and editable canvas marks."""
from __future__ import annotations

import base64
import io
import math
import xml.etree.ElementTree as ET

from PIL import Image
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Mm, Pt

from sci_fig.backends.image_prep import apply_image_prep
from sci_fig.backends.open_assets import image_bytes, read_asset
from sci_fig.compositor.chem_text import _figure_cjk, add_pptx_rich_text, append_svg_rich_text, hex_to_rgb



def _set_shape_alpha(shape, alpha):
    solid = shape._element.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}solidFill")
    if solid is None or len(solid) == 0:
        return
    for child in list(solid[0]):
        if child.tag.endswith("alpha"):
            solid[0].remove(child)
    a = OxmlElement("a:alpha")
    a.set("val", str(int(max(0, min(1, float(alpha))) * 100000)))
    solid[0].append(a)


class Picture:
    def __init__(self, params, base, rect, name, tier):
        path, raw, im, _, _ = read_asset("image", params, base)
        self.name, self.tier = name, tier
        with Image.open(io.BytesIO(raw)) as original:
            upright = original.getexif().get(274, 1) == 1
        crop_uv = params.get("crop_uv")
        if crop_uv is not None:
            u0, v0, u1, v1 = crop_uv
            box = (round(im.width*u0), round(im.height*v0), round(im.width*u1), round(im.height*v1))
            if box[0] >= box[2] or box[1] >= box[3]:
                raise ValueError("CROP_INVALID crop_uv contains no pixels")
            im = im.crop(box)
            upright = False
        im, mutated = apply_image_prep(im, params, evidence_type=tier)
        if mutated:
            upright = False
        self.source = raw if path.suffix.lower() in (".jpg", ".jpeg") and upright else image_bytes(im)
        self.png = raw if path.suffix.lower() == ".png" and upright else image_bytes(im)
        self.clip = params.get("clip", "none")
        self.fit = params.get("fit", "contain")
        self.color = params.get("border_color", "#334155")
        self.stroke = params.get("border_width_pt", .75 if "border_color" in params else 0)
        x, y, w, h = rect
        if self.clip == "circle":
            d = min(w, h)
            x, y, w, h = x+(w-d)/2, y+(h-d)/2, d, d
        self.crop = (0, 0)
        if self.fit != "fill":
            factor = (max if self.fit == "cover" else min)(w/im.width, h/im.height)
            fw, fh = im.width*factor, im.height*factor
            if self.fit == "contain" and self.clip == "none":
                x, y, w, h = x+(w-fw)/2, y+(h-fh)/2, fw, fh
            else:
                self.crop = ((1-w/fw)/2, (1-h/fh)/2)
        self.rect = (x, y, w, h)
        self.radius = min(min(w, h)/2, params.get("corner_radius_mm", min(w, h)/6))

    def svg(self, parent, defs):
        x, y, w, h = self.rect
        rect = dict(x=str(x), y=str(y), width=str(w), height=str(h))
        attrs = {**rect, "id": self.name, "data-evidence-tier": self.tier,
                 "xlink:href": "data:image/png;base64," + base64.b64encode(self.png).decode("ascii"),
                 "preserveAspectRatio": {"contain": "xMidYMid meet", "cover": "xMidYMid slice", "fill": "none"}[self.fit]}
        tag, outline = "rect", rect
        if self.clip == "circle":
            d = min(w, h)
            tag, outline = "circle", dict(cx=str(x+w/2), cy=str(y+h/2), r=str(d/2))
        if self.clip == "oval":
            tag, outline = "ellipse", dict(cx=str(x+w/2), cy=str(y+h/2), rx=str(w/2), ry=str(h/2))
        if self.clip == "rounded":
            outline = dict(rect, rx=str(self.radius), ry=str(self.radius))
        if self.clip != "none":
            clip_id = "clip_" + self.name
            ET.SubElement(ET.SubElement(defs, "clipPath", id=clip_id), tag, outline)
            attrs["clip-path"] = f"url(#{clip_id})"
        ET.SubElement(parent, "image", attrs)
        if self.stroke:
            ET.SubElement(parent, tag, {**outline, "fill": "none", "stroke": self.color,
                                        "stroke-width": str(self.stroke*25.4/72)})

    def pptx(self, slide):
        pic = slide.shapes.add_picture(io.BytesIO(self.source), *(Mm(v) for v in self.rect))
        pic.name = self.name
        pic._element.nvPicPr.cNvPr.set("descr", f"evidence-tier:{self.tier}")
        pic.crop_left = pic.crop_right = self.crop[0]
        pic.crop_top = pic.crop_bottom = self.crop[1]
        geom = pic._element.spPr.find("{*}prstGeom")
        if self.clip != "none":
            geom.set("prst", "ellipse" if self.clip in ("circle", "oval") else "roundRect")
        if self.clip == "rounded":
            guide = OxmlElement("a:gd")
            guide.set("name", "adj")
            guide.set("fmla", f"val {round(100000*self.radius/min(self.rect[2:]))}")
            geom.find("{*}avLst").append(guide)
        if self.stroke:
            pic.line.color.rgb = RGBColor(*hex_to_rgb(self.color))
            pic.line.width = Pt(self.stroke)
        return pic


def text_position(item):
    x, y = item["x_mm"], item["y_mm"]
    kind = item["type"]
    if kind == "box":
        x, y = x+item["w_mm"]/2, y+item["h_mm"]/2
    elif kind == "scale_bar":
        x = (x+item["x2_mm"])/2
        gap = item.get("bar_height_mm", .35)/2 + item.get("font_size_pt", 9)*.32
        y += -gap if item.get("position", "above") == "above" else gap
    elif kind in ("arrow", "divider"):
        x, y = (x+item["x2_mm"])/2, (y+item["y2_mm"]+item.get("bend_mm", 0))/2-2
    dx, dy = item.get("label_offset_mm", (0, 0))
    return x+dx, y+dy


def _text_layout_detail(item, font, cjk_font=None):
    from sci_fig.compositor.layout_guard import measure_rich_text_metrics_mm, measure_text_width_mm
    import re
    x, y = text_position(item)
    pt = item.get("font_size_pt", 9)
    bold = bool(item.get("bold", False))
    eff_cjk = item.get("cjk_font_family") or cjk_font or _figure_cjk.get()
    width = item.get("w_mm")
    align = item.get("align", "center")

    def measure(line):
        return measure_text_width_mm(line, pt, font, bold, cjk_font_family=eff_cjk)

    lines = []
    for paragraph in str(item.get("text", item.get("label", ""))).split("\n"):
        line = ""
        # Keep formulas and math spans intact when wrapping a constrained label.
        for word in re.findall(r"\$[^$]+\$|[\u3000-\u9fff]|[^\s\u3000-\u9fff$]+|\s+|\$", paragraph):
            if width and line and not word.isspace() and measure(line + word) > width:
                lines.append(line.rstrip())
                line = ""
            line += word
        lines.append(line)
    wrapped = "\n".join(lines)

    metrics = measure_rich_text_metrics_mm(
        wrapped,
        pt,
        font_family=font,
        bold=bold,
        cjk_font_family=eff_cjk,
        line_spacing=item.get("line_spacing"),
    )
    has_box = bool(item.get("bg_color") or item.get("border_color"))
    pad = float(item.get("pad_mm", 1.2)) if has_box else 0.0
    half_stroke = (
        float(item.get("border_width_pt", 0.5)) * 25.4 / 72.0 * 0.5
        if item.get("border_color")
        else 0.0
    )

    # Guarantee inner clearance inside border strokes even when pad_mm=0.
    inset_x = max(0.0, half_stroke + 0.35 - pad) if (has_box and align in ("left", "right")) else 0.0
    min_extra_w = max(0.8, 2.0 * (half_stroke + 0.45)) if has_box else 0.8
    w = max(float(width or 0.0), metrics["width_mm"] + min_extra_w + inset_x)
    left = x - w * {"left": 0.0, "right": 1.0, "center": 0.5}[align]
    x_svg = x + inset_x if align == "left" else (x - inset_x if align == "right" else x)

    top_ascent = metrics["top_ascent_mm"]
    step = metrics["line_step_mm"]
    n_lines = metrics["line_count"]
    ink_h = metrics["height_mm"]
    inner_v = max(0.0, half_stroke + 0.28 - pad) if has_box else 0.0
    box_h = max(n_lines * step, ink_h + 2.0 * inner_v)
    if n_lines == 1:
        top = y - box_h * 0.5
    else:
        top = y - max(step * 0.5, top_ascent + inner_v)
    bottom = top + box_h
    y_base = top + (box_h - ink_h) * 0.5 + top_ascent
    bounds = (left - pad, top - pad, left + w + pad, bottom + pad)
    return wrapped, bounds, pad, y_base, x_svg, metrics["effective_line_spacing"], inset_x


def _text_layout(item, font, cjk_font=None):
    wrapped, bounds, pad, *_ = _text_layout_detail(item, font, cjk_font=cjk_font)
    return wrapped, bounds, pad


def _resolve_overlay_arrow_heads(item):
    end_style = item.get("head_style", "arrow")
    if "start_head_style" in item and item["start_head_style"] is not None:
        start_style = item["start_head_style"]
    elif item.get("bidirectional"):
        start_style = end_style if end_style != "none" else "arrow"
    else:
        start_style = "none"
    return start_style, end_style


def _arrow_tbar_segments(item):
    """Return `[(role, ((lx, ly), (rx, ry))), ...]` for any T-bar caps on an arrow overlay."""
    if item.get("type") != "arrow":
        return []
    start_style, end_style = _resolve_overlay_arrow_heads(item)
    if start_style != "tbar" and end_style != "tbar":
        return []
    from sci_fig.compositor.svg_arrows import _quad_eval, _unit_vec, tbar_endpoints

    p0 = (float(item["x_mm"]), float(item["y_mm"]))
    p2 = (float(item["x2_mm"]), float(item["y2_mm"]))
    bend = item.get("bend_mm")
    if bend:
        p1 = ((p0[0] + p2[0]) * 0.5, (p0[1] + p2[1]) * 0.5 + float(bend))
        pts = [_quad_eval(p0, p1, p2, i / 24.0) for i in range(25)]
        path_len = sum(
            math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
            for i in range(1, len(pts))
        )
        dir_s = _unit_vec(p0[0] - p1[0], p0[1] - p1[1]) or _unit_vec(p0[0] - p2[0], p0[1] - p2[1])
        dir_e = _unit_vec(p2[0] - p1[0], p2[1] - p1[1]) or _unit_vec(p2[0] - p0[0], p2[1] - p0[1])
    else:
        dx, dy = p2[0] - p0[0], p2[1] - p0[1]
        path_len = math.hypot(dx, dy)
        unit = _unit_vec(dx, dy)
        dir_s = (-unit[0], -unit[1]) if unit is not None else None
        dir_e = unit

    stroke_mm = float(item.get("width_pt", 1)) * 25.4 / 72.0
    factor = float(item.get("head_size", 1))
    segments = []
    for role, hstyle, tip, direction in (
        ("start", start_style, p0, dir_s),
        ("end", end_style, p2, dir_e),
    ):
        if hstyle != "tbar" or direction is None:
            continue
        seg = tbar_endpoints(
            tip,
            direction,
            stroke_width_mm=stroke_mm,
            head_size=factor,
            path_length=path_len,
        )
        if seg is not None:
            segments.append((role, seg))
    return segments


def tbar_cap_bounds(item):
    """Return list of `(x0, y0, x1, y1)` bounding boxes for each T-bar cap on an arrow, inflated by half stroke width."""
    tbar_segs = _arrow_tbar_segments(item)
    if not tbar_segs:
        return []
    half_sw = 0.5 * float(item.get("width_pt", 1.0)) * (25.4 / 72.0)
    boxes = []
    for _, ((lx, ly), (rx, ry)) in tbar_segs:
        boxes.append(
            (
                min(lx, rx) - half_sw,
                min(ly, ry) - half_sw,
                max(lx, rx) + half_sw,
                max(ly, ry) + half_sw,
            )
        )
    return boxes


def box_outside_canvas_exact(box, width: float, height: float) -> bool:
    """Strict tol=0.0 canvas boundary check (`bx0 < 0 or by0 < 0 or bx1 > width or by1 > height`)."""
    return box[0] < 0.0 or box[1] < 0.0 or box[2] > float(width) or box[3] > float(height)


def _arrow_shaft_bounds(item):
    """Return `(x0, y0, x1, y1)` geometric bbox of an arrow shaft including quadratic `bend_mm` apex."""
    x0, y0 = float(item["x_mm"]), float(item["y_mm"])
    x2, y2 = float(item["x2_mm"]), float(item["y2_mm"])
    xs = [x0, x2]
    ys = [y0, y2]
    bend = item.get("bend_mm")
    if bend:
        bf = float(bend)
        p1y = (y0 + y2) * 0.5 + bf
        denom = y0 - 2.0 * p1y + y2  # == -2 * bend
        if abs(denom) > 1e-12:
            t_star = (y0 - p1y) / denom
            if 0.0 < t_star < 1.0:
                mt = 1.0 - t_star
                ys.append(mt * mt * y0 + 2.0 * mt * t_star * p1y + t_star * t_star * y2)
        ys.append((y0 + y2) * 0.5 + bf * 0.5)
    return (min(xs), min(ys), max(xs), max(ys))


def mark_bounds(item, font, cjk_font=None):
    if item.get("type") == "arrow" and not (item.get("text") or item.get("label")):
        return _arrow_shaft_bounds(item)
    return _text_layout(item, font, cjk_font=cjk_font)[1]


def svg_mark(item, parent, defs, markers, font, sizes, boxes, cjk_font=None):
    from sci_fig.compositor.svg_arrows import append_svg_arrow_line, append_svg_arrow_quad
    name, kind = item["id"], item["type"]
    x, y = item["x_mm"], item["y_mm"]
    ink = item.get("color", "#22344B")
    stroke_mm = item.get("width_pt", 1) * 25.4 / 72
    attrs = {"id": name, "stroke": ink, "stroke-width": str(stroke_mm)}
    if kind == "box":
        r = ET.SubElement(parent, "rect", {**attrs, "x": str(x), "y": str(y), "width": str(item["w_mm"]),
                      "height": str(item["h_mm"]), "fill": item.get("fill") or "none",
                      "fill-opacity": str(item.get("fill_opacity", 1.0))})
        if "stops" in item:
            gradient = ET.SubElement(defs, "linearGradient", id=name+"_gradient", x1="0",
                                     y1="1" if item["vertical"] else "0", x2="0" if item["vertical"] else "1", y2="0")
            for i, color in enumerate(item["stops"]):
                ET.SubElement(gradient, "stop", {"offset":str(i/(len(item["stops"])-1)), "stop-color":color})
            r.set("fill", f"url(#{name}_gradient)")
        if item.get("corner_radius_mm") is not None: r.set("rx", str(item["corner_radius_mm"])); r.set("ry", str(item["corner_radius_mm"]))
        if item.get("dashed"): r.set("stroke-dasharray", "1.4,1.1")
    elif kind == "ring":
        ET.SubElement(parent, "ellipse", {**attrs, "cx": str(x), "cy": str(y), "rx": str(item["rx_mm"]), "ry": str(item["ry_mm"]),
                                            "fill": item.get("fill", "none"), "fill-opacity": str(item.get("fill_opacity", 0.0)),
                                            **({"stroke-dasharray": "1.4,1.1"} if item.get("dashed") else {})})
    elif kind == "scale_bar":
        ET.SubElement(parent, "line", {**attrs, "x1": str(x), "y1": str(y), "x2": str(item["x2_mm"]), "y2": str(item["y2_mm"]),
                                        "stroke-width": str(item.get("bar_height_mm", stroke_mm))})
    elif kind != "text":
        if kind == "arrow":
            head_size = float(item.get("head_size", 1))
            start_style, end_style = _resolve_overlay_arrow_heads(item)
            dashed = bool(item.get("dashed"))
            if item.get("bend_mm"):
                cx, cy = (x + item["x2_mm"]) / 2, (y + item["y2_mm"]) / 2 + float(item["bend_mm"])
                append_svg_arrow_quad(
                    parent,
                    float(x),
                    float(y),
                    float(cx),
                    float(cy),
                    float(item["x2_mm"]),
                    float(item["y2_mm"]),
                    color=ink,
                    stroke_width_mm=stroke_mm,
                    head_size=head_size,
                    arrow_end=end_style != "none",
                    arrow_start=start_style != "none",
                    head_style=end_style,
                    start_head_style=start_style,
                    dashed=dashed,
                    group_id=name,
                )
            else:
                append_svg_arrow_line(
                    parent,
                    float(x),
                    float(y),
                    float(item["x2_mm"]),
                    float(item["y2_mm"]),
                    color=ink,
                    stroke_width_mm=stroke_mm,
                    head_size=head_size,
                    arrow_end=end_style != "none",
                    arrow_start=start_style != "none",
                    head_style=end_style,
                    start_head_style=start_style,
                    dashed=dashed,
                    group_id=name,
                )
        else:
            if item.get("dashed"): attrs["stroke-dasharray"] = "1.4,1.1"
            ET.SubElement(parent, "line", attrs, x1=str(x), y1=str(y), x2=str(item["x2_mm"]), y2=str(item["y2_mm"]))
    text = item.get("text", item.get("label"))
    if text:
        pt = item.get("font_size_pt", 9)
        eff_cjk = item.get("cjk_font_family") or cjk_font or _figure_cjk.get()
        text, bb, pad, y_base, x_svg, eff_ls, _inset_x = _text_layout_detail(item, font, cjk_font=eff_cjk)
        align = item.get("align", "center")
        anchor = {"left": "start", "right": "end", "center": "middle"}.get(align, "middle")
        if item.get("bg_color") or item.get("border_color"):
            bg = ET.SubElement(parent, "rect", {"id": name+"_bg", "x": str(bb[0]), "y": str(bb[1]),
                "width": str(bb[2]-bb[0]), "height": str(bb[3]-bb[1]), "fill": item.get("bg_color", "none"),
                "fill-opacity": str(item.get("bg_opacity", 1.0))})
            if item.get("corner_radius_mm") is not None: bg.set("rx", str(item["corner_radius_mm"])); bg.set("ry", str(item["corner_radius_mm"]))
            if item.get("border_color"): bg.set("stroke", item["border_color"]); bg.set("stroke-width", str(item.get("border_width_pt", .5)*25.4/72))
        label = append_svg_rich_text(parent, x_svg, y_base, str(text), pt, sizes, fill=ink,
                                     line_spacing=eff_ls, anchor=anchor, weight="bold" if item.get("bold") else "normal", font_family=font,
                                     cjk_font_family=eff_cjk,
                                     halo_color="#FFFFFF" if item.get("halo") else None, halo_width=1.2 if item.get("halo") else 0)
        label.set("id", name if kind == "text" else name+"_text")
        boxes.append((name, bb))



def _panel(slide, bounds, radius, fill, opacity, border, stroke, oval=False):
    from sci_fig.compositor.compiler import strip_pptx_shadow
    x, y, right, bottom = bounds
    w, h = right-x, bottom-y
    preset = MSO_SHAPE.OVAL if oval else (MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE)
    shape = slide.shapes.add_shape(preset, Mm(x), Mm(y), Mm(w), Mm(h))
    strip_pptx_shadow(shape)
    if radius and not oval:
        shape.adjustments[0] = min(.5, radius/min(w, h))
    if fill:
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor(*hex_to_rgb(fill))
        _set_shape_alpha(shape, opacity)
    else:
        shape.fill.background()
    if border and stroke:
        shape.line.color.rgb = RGBColor(*hex_to_rgb(border))
        shape.line.width = Pt(stroke)
    else:
        shape.line.fill.background()
    return shape


def _curve(slide, endpoints, bend):
    from sci_fig.compositor.compiler import strip_pptx_shadow
    x, y, x2, y2 = endpoints
    control = ((x+x2)/2, (y+y2)/2+bend)
    points = [(x, y), control, (x2, y2)]
    left, top = map(min, zip(*points))
    w, h = [max(1, Mm(max(values)-min(values))) for values in zip(*points)]
    fb = slide.shapes.build_freeform(Mm(x), Mm(y))
    fb.add_line_segments([(Mm(a), Mm(b)) for a, b in points[1:]], close=False)
    shape = fb.convert_to_shape()
    strip_pptx_shadow(shape)
    shape.fill.background()
    path = shape._element.find(".//{*}path")
    path.clear()
    path.attrib.update({"w": str(w), "h": str(h), "fill": "none"})
    for command, coords in (("moveTo", points[:1]), ("quadBezTo", points[1:])):
        segment = OxmlElement("a:"+command)
        for a, b in coords:
            pt = OxmlElement("a:pt")
            pt.attrib.update({"x": str(Mm(a-left)), "y": str(Mm(b-top))})
            segment.append(pt)
        path.append(segment)
    return shape


def pptx_mark(item, slide, font, sizes, cjk_font=None):
    from sci_fig.compositor.compiler import _add_pptx_connector
    x, y = item["x_mm"], item["y_mm"]
    name, kind = item["id"], item["type"]
    ink, stroke = item.get("color", "#22344B"), item.get("width_pt", 1)
    if kind != "text":
        if kind in ("box", "ring"):
            if kind == "ring":
                rx, ry = item["rx_mm"], item["ry_mm"]
                bounds = (x-rx, y-ry, x+rx, y+ry)
            else:
                bounds = (x, y, x+item["w_mm"], y+item["h_mm"])
            shape = _panel(slide, bounds, item.get("corner_radius_mm"), item.get("fill"),
                           item.get("fill_opacity", 0 if kind == "ring" else 1), ink, stroke, kind == "ring")
        else:
            ends = (x, y, item["x2_mm"], item["y2_mm"])
            if kind == "arrow" and item.get("bend_mm"):
                shape = _curve(slide, ends, item["bend_mm"])
            else:
                shape = _add_pptx_connector(slide, name, ends, arrow=False)
            shape.line.color.rgb = RGBColor(*hex_to_rgb(ink))
            shape.line.width = Mm(item["bar_height_mm"]) if kind == "scale_bar" and "bar_height_mm" in item else Pt(stroke)
        if "stops" in item:
            shape.fill.gradient()
            shape.fill.gradient_angle = 90 if item["vertical"] else 0
            stops = shape._element.spPr.find(".//{*}gsLst")
            stops.clear()
            for i,color in enumerate(item["stops"]):
                stop = OxmlElement("a:gs")
                stop.set("pos",str(round(i*100000/(len(item["stops"])-1))))
                rgb = OxmlElement("a:srgbClr")
                rgb.set("val",color[1:].upper())
                stop.append(rgb)
                stops.append(stop)
        shape.name = name
        line = shape.line._get_or_add_ln()
        if item.get("dashed"):
            dash = OxmlElement("a:prstDash")
            dash.set("val", "dash")
            line.append(dash)
        if kind == "arrow":
            start_style, end_style = _resolve_overlay_arrow_heads(item)
            factor = float(item.get("head_size", 1))
            size = "sm" if factor < 1 else ("lg" if factor > 1 else "med")
            if start_style == "arrow":
                head = OxmlElement("a:headEnd")
                head.attrib.update({"type": "triangle", "w": size, "len": size})
                line.append(head)
            if end_style == "arrow":
                tail = OxmlElement("a:tailEnd")
                tail.attrib.update({"type": "triangle", "w": size, "len": size})
                line.append(tail)
            else:
                # Explicit OOXML type="none" draws zero arrowhead while preserving native arrow identity.
                tail = OxmlElement("a:tailEnd")
                tail.set("type", "none")
                line.append(tail)
            for role, ((lx, ly), (rx, ry)) in _arrow_tbar_segments(item):
                cap = _add_pptx_connector(
                    slide, f"__scidrawing_tbar_{role}:{name}", (lx, ly, rx, ry), dashed=False, arrow=False
                )
                cap.line.color.rgb = RGBColor(*hex_to_rgb(ink))
                cap.line.width = Pt(stroke)
                cap.line._get_or_add_ln().set("cap", "flat")
    if item.get("text") or item.get("label"):
        eff_cjk = item.get("cjk_font_family") or cjk_font or _figure_cjk.get()
        text, bounds, pad, _y_base, _x_svg, eff_ls, inset_x = _text_layout_detail(item, font, cjk_font=eff_cjk)
        l, t, r, b = bounds
        if item.get("bg_color") or item.get("border_color"):
            bg = _panel(slide, bounds, item.get("corner_radius_mm"), item.get("bg_color"),
                        item.get("bg_opacity", 1), item.get("border_color"), item.get("border_width_pt", .5))
            bg.name = name+"_bg"
        tb = slide.shapes.add_textbox(Mm(l+pad), Mm(t+pad), Mm(r-l-2*pad), Mm(b-t-2*pad))
        tb.name = name if kind == "text" else name+"_text"
        tf = tb.text_frame
        tf.margin_left = Mm(inset_x) if (inset_x > 0 and item.get("align") == "left") else 0
        tf.margin_right = Mm(inset_x) if (inset_x > 0 and item.get("align") == "right") else 0
        tf.margin_top = tf.margin_bottom = 0
        tf.word_wrap = False
        tf.auto_size = None
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        align = {"left": PP_ALIGN.LEFT, "right": PP_ALIGN.RIGHT, "center": PP_ALIGN.CENTER}[item.get("align", "center")]
        add_pptx_rich_text(tf, text, item.get("font_size_pt", 9), sizes, color_hex=ink,
                           bold=item.get("bold", False), align=align, font_family=font,
                           cjk_font_family=eff_cjk, halo=item.get("halo", False),
                           line_spacing=eff_ls)
