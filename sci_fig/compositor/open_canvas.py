"""Shared print geometry for embedded photographs and editable canvas marks."""
from __future__ import annotations

import base64
import io
import xml.etree.ElementTree as ET

from PIL import Image
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Mm, Pt

from sci_fig.backends.image_prep import apply_image_prep
from sci_fig.backends.open_assets import image_bytes, read_asset
from sci_fig.compositor.chem_text import add_pptx_rich_text, append_svg_rich_text, hex_to_rgb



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


def _text_layout(item, font):
    from sci_fig.compositor.layout_guard import measure_text_width_mm
    import re
    x, y = text_position(item)
    pt = item.get("font_size_pt", 9)
    spacing = item.get("line_spacing", 1.15)
    step = pt * 25.4 / 72 * spacing
    width = item.get("w_mm")
    def measure(line):
        return measure_text_width_mm(line, pt, font, item.get("bold", False))
    lines = []
    for paragraph in item.get("text", item.get("label", "")).split("\n"):
        line = ""
        # Keep formulas and math spans intact when wrapping a constrained label.
        for word in re.findall(r"\$[^$]+\$|[\u3000-\u9fff]|[^\s\u3000-\u9fff$]+|\s+|\$", paragraph):
            if width and line and not word.isspace() and measure(line+word) > width:
                lines.append(line.rstrip())
                line = ""
            line += word
        lines.append(line)
    w = max(width or 0, max(map(measure, lines)) + 0.8)
    left = x - w * {"left": 0, "right": 1, "center": .5}[item.get("align", "center")]
    top = y - step/2
    pad = item.get("pad_mm", 1.2) if item.get("bg_color") or item.get("border_color") else 0
    return "\n".join(lines), (left-pad, top-pad, left+w+pad, top+len(lines)*step+pad), pad


def mark_bounds(item, font):
    return _text_layout(item, font)[1]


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
            bidir = bool(item.get("bidirectional"))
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
                    arrow_end=True,
                    arrow_start=bidir,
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
                    arrow_end=True,
                    arrow_start=bidir,
                    dashed=dashed,
                    group_id=name,
                )
        else:
            if item.get("dashed"): attrs["stroke-dasharray"] = "1.4,1.1"
            ET.SubElement(parent, "line", attrs, x1=str(x), y1=str(y), x2=str(item["x2_mm"]), y2=str(item["y2_mm"]))
    text = item.get("text", item.get("label"))
    if text:
        x, y = text_position(item)
        pt = item.get("font_size_pt", 9)
        text, bb, pad = _text_layout(item, font)
        y += pt*.115
        align = item.get("align", "center")
        anchor = {"left": "start", "right": "end", "center": "middle"}.get(align, "middle")
        if item.get("bg_color") or item.get("border_color"):
            bg = ET.SubElement(parent, "rect", {"id": name+"_bg", "x": str(bb[0]), "y": str(bb[1]),
                "width": str(bb[2]-bb[0]), "height": str(bb[3]-bb[1]), "fill": item.get("bg_color", "none"),
                "fill-opacity": str(item.get("bg_opacity", 1.0))})
            if item.get("corner_radius_mm") is not None: bg.set("rx", str(item["corner_radius_mm"])); bg.set("ry", str(item["corner_radius_mm"]))
            if item.get("border_color"): bg.set("stroke", item["border_color"]); bg.set("stroke-width", str(item.get("border_width_pt", .5)*25.4/72))
        label = append_svg_rich_text(parent, x, y, str(text), pt, sizes, fill=ink,
                                     line_spacing=item.get("line_spacing", 1.15), anchor=anchor, weight="bold" if item.get("bold") else "normal", font_family=font,
                                     cjk_font_family=item.get("cjk_font_family", cjk_font),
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
            factor = item.get("head_size", 1)
            size = "sm" if factor < 1 else ("lg" if factor > 1 else "med")
            for side in (["headEnd", "tailEnd"] if item.get("bidirectional") else ["tailEnd"]):
                head = OxmlElement("a:"+side)
                head.attrib.update({"type": "triangle", "w": size, "len": size})
                line.append(head)
    if item.get("text") or item.get("label"):
        text, bounds, pad = _text_layout(item, font)
        l, t, r, b = bounds
        if item.get("bg_color") or item.get("border_color"):
            bg = _panel(slide, bounds, item.get("corner_radius_mm"), item.get("bg_color"),
                        item.get("bg_opacity", 1), item.get("border_color"), item.get("border_width_pt", .5))
            bg.name = name+"_bg"
        tb = slide.shapes.add_textbox(Mm(l+pad), Mm(t+pad), Mm(r-l-2*pad), Mm(b-t-2*pad))
        tb.name = name if kind == "text" else name+"_text"
        tf = tb.text_frame
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.word_wrap = False
        tf.auto_size = None
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        align = {"left": PP_ALIGN.LEFT, "right": PP_ALIGN.RIGHT, "center": PP_ALIGN.CENTER}[item.get("align", "center")]
        add_pptx_rich_text(tf, text, item.get("font_size_pt", 9), sizes, color_hex=ink,
                           bold=item.get("bold", False), align=align, font_family=font,
                           cjk_font_family=item.get("cjk_font_family", cjk_font), halo=item.get("halo", False),
                           line_spacing=item.get("line_spacing", 1.15))
