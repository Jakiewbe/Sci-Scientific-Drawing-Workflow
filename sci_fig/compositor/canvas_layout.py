"""Resolve layer-relative coordinates once per layout, then share native geometry."""
from __future__ import annotations

import math
from PIL import ImageDraw, ImageFont

from sci_fig.compositor.layout_guard import measure_rich_text_metrics_mm, measure_text_width_mm


def layer_rects(ir, base, chrome=None, wanted=None):
    from sci_fig.compositor.compiler import _build_node_chrome_map
    from sci_fig.compositor.open_canvas import Picture
    from sci_fig.backends.external_svg import load_external_svg, place_external_svg
    from sci_fig.ir.ssot import effective_node_evidence_tier
    groups = {g["group_id"]: g for g in ir["scene_groups"]}
    objs = {o["object_id"]: o for o in ir["geometry_nodes"]}
    entities = {e["id"]: e for e in ir["scientific_entities"]}
    if chrome is None:
        chrome = _build_node_chrome_map(ir, groups, objs, entities)
    result = {}
    for node in ir["layout"]["nodes"]:
        nid = node["node_id"]
        if nid not in chrome or (wanted is not None and nid not in wanted):
            continue
        rect = chrome[nid]["img_rect"]
        obj = objs[groups[node["ref_id"]]["member_object_ids"][0]]
        params = obj["params"]
        if obj["generator"] == "external_image":
            tier = effective_node_evidence_tier(node, groups, objs, entities)
            rect = Picture(params, base, rect, nid, tier).rect
        elif obj["generator"] == "external_svg":
            rect = place_external_svg(load_external_svg(params, base), params, rect)
        result[nid] = (rect, params.get("clip") == "circle")
    return result


def anchored(binding, rects):
    (x,y,w,h), _ = rects[binding["ref"]]
    u,v = binding["at"]
    dx,dy = binding.get("offset_mm", (0,0))
    return x+u*w+dx, y+v*h+dy


def resolve_mark(item, rects):
    m = item.copy()
    for key, binding in m.get("bindings", {}).items():
        a,b = anchored(binding, rects)
        if key in ("pos","from","target"):
            if m["type"] == "scale_bar":
                m["x2_mm"],m["y2_mm"] = a+(m["x2_mm"]-m["x_mm"]), b
            m["x_mm"],m["y_mm"] = a,b
        elif key == "elbow":
            m["elbow_mm"] = [a,b]
        else:
            m["x2_mm"],m["y2_mm"] = a,b
    if "source_uv" in m:
        spec = m["source_uv"]
        (x,y,w,h), _ = rects[spec["ref"]]
        a,b,c,d = spec["uv"]
        m.update(x_mm=x+a*w, y_mm=y+b*h, w_mm=(c-a)*w, h_mm=(d-b)*h)
    return m


def _zoom_lines(box, dest, circle):
    """Join the two facing support corners to the outer tangents of the loupe."""
    x,y,w,h = box
    u,v,W,H = dest
    cx,cy = u+W/2, v+H/2
    dx,dy = cx-x-w/2, cy-y-h/2
    horizontal = abs(dx) >= abs(dy)
    sign = 1 if (dx if horizontal else dy) >= 0 else -1
    for side in (-1,1):
        sx,sy = (sign,side) if horizontal else (side,sign)
        px,py = x+(sx+1)*w/2, y+(sy+1)*h/2
        if not circle:
            yield (px,py), (cx+(-sx if horizontal else sx)*W/2, cy+(sy if horizontal else -sy)*H/2)
            continue
        a,b = px-cx, py-cy
        d2, r = a*a+b*b, min(W,H)/2
        if d2 <= r*r:
            raise ValueError("zoom_connector selection must be outside the circular inset")
        f = r*math.sqrt(d2-r*r)/d2
        candidates = [(cx+a*r*r/d2-t*b*f, cy+b*r*r/d2+t*a*f) for t in (-1,1)]
        yield (px,py), max(candidates, key=lambda q: side*q[int(horizontal)])


def resolve_callout_side(m):
    """Choose elbow_callout text side; honor arm direction (elbow -> end) when explicit elbow is given."""
    side = m.get("side")
    if side is not None:
        return side
    x, u = float(m["x_mm"]), float(m["x2_mm"])
    elbow = m.get("elbow_mm")
    if isinstance(elbow, (list, tuple)) and len(elbow) == 2 and abs(u - float(elbow[0])) > 1e-6:
        return "right" if u >= float(elbow[0]) else "left"
    return "right" if u >= x else "left"


def _parts(m, font, rects, cjk_font=None):
    kind = m["type"]
    x,y = m["x_mm"],m["y_mm"]
    ink,pt = m.get("color","#22344B"),m.get("font_size_pt",9)
    eff_cjk = m.get("cjk_font_family") or cjk_font
    line = {k:m[k] for k in ("width_pt","dashed") if k in m}
    text = {k:m[k] for k in ("font_size_pt","bold","halo","line_spacing","cjk_font_family") if k in m}
    def part(suffix, shape, a,b, **kw):
        return dict(id=m["id"]+suffix, type=shape, x_mm=a, y_mm=b, z_index=m["z_index"], _source_type=kind, **kw)
    def label(suffix, a,b, value, align="center"):
        return part(suffix,"text",a,b,text=value,align=align,color=ink,**text)
    if kind == "elbow_callout":
        u,v = m["x2_mm"],m["y2_mm"]
        side = resolve_callout_side(m)
        if side in ("left","right"):
            knee = (x+math.copysign(min(abs(v-y),.75*abs(u-x)),u-x), v)
            start = (u+(1 if side=="right" else -1),v)
            align = "left" if side=="right" else "right"
        else:
            knee = (u,y+math.copysign(min(abs(u-x),.75*abs(v-y)),v-y))
            start = (u,v+(pt*.24+1)*(1 if side=="bottom" else -1))
            align = "center"
        a,b = m.get("elbow_mm",knee)
        if (a,b)==(x,y):
            a,b=u,v
        if (a,b)!=(u,v):
            yield part("_arm","divider",u,v,x2_mm=a,y2_mm=b,color=ink,**line)
        yield part("", "arrow" if m.get("arrow") else "divider",a,b,x2_mm=x,y2_mm=y,color=ink,**line)
        if m.get("dot"):
            yield part("_dot","ring",x,y,rx_mm=.48,ry_mm=.48,fill=ink,fill_opacity=1,color=ink,width_pt=.35)
        yield label("_text",*start,m["text"],align)
    elif kind == "zoom_connector":
        box = (x,y,m["w_mm"],m["h_mm"])
        yield part("","box",x,y,w_mm=box[2],h_mm=box[3],color=m.get("box_color",ink),**line)
        for i,(p,q) in enumerate(_zoom_lines(box,*rects[m["to_ref"]])):
            yield part(f"_ray{i}","divider",*p,x2_mm=q[0],y2_mm=q[1],color=ink,**line)
    elif kind == "legend":
        entries = m["entries"]
        vertical = m.get("direction","horizontal")=="vertical"
        cols = min(len(entries),m.get("cols",1 if vertical else len(entries)))
        rows = math.ceil(len(entries)/cols)
        cells = [divmod(i,rows)[::-1] if vertical else divmod(i,cols) for i in range(len(entries))]
        widths = [0.]*cols
        heights = [0.]*rows
        row_steps = [pt * 25.4 / 72 * m.get("line_spacing", 1.15)] * rows
        for (row,col),e in zip(cells,entries):
            metrics = measure_rich_text_metrics_mm(
                e["label"],
                pt,
                font_family=font,
                bold=m.get("bold", False),
                cjk_font_family=eff_cjk,
                line_spacing=m.get("line_spacing"),
            )
            widths[col] = max(widths[col], 10.0 + metrics["width_mm"])
            entry_h = max(metrics["line_step_mm"] * metrics["line_count"], metrics["height_mm"]) + 2.0
            heights[row] = max(heights[row], entry_h)
            row_steps[row] = max(row_steps[row], metrics["line_step_mm"])
        if "bg_color" in m or "border_color" in m:
            yield part("_bg","box",x,y,w_mm=sum(widths)+1,h_mm=sum(heights)+1,
                       color=m.get("border_color",m.get("bg_color")),width_pt=m.get("border_width_pt",.5) if "border_color" in m else 0,
                       fill=m.get("bg_color"),fill_opacity=m.get("bg_opacity",1),corner_radius_mm=m.get("corner_radius_mm",0))
        for i,((row,col),e) in enumerate(zip(cells,entries)):
            a,b = x+2+sum(widths[:col]),y+1.5+row_steps[row]/2+sum(heights[:row])
            key,c = f"_key{i}",e["color"]
            if e["kind"] in ("circle","swatch"):
                fill = dict(fill=e.get("fill",c),fill_opacity=1,color=c,width_pt=.65)
                if e["kind"]=="circle":
                    yield part(key,"ring",a+2.5,b,rx_mm=1.2,ry_mm=1.2,**fill)
                else:
                    yield part(key,"box",a,b-1.15,w_mm=5,h_mm=2.3,**fill)
            else:
                yield part(key,"arrow" if e["kind"]=="arrow" else "divider",a,b,x2_mm=a+5,y2_mm=b,
                           color=c,width_pt=m.get("width_pt",1.1),dashed=e["kind"]=="dashed")
            yield label(f"_label{i}",a+6.6,b,e["label"],"left")
    elif kind == "colorbar":
        w,h = m["w_mm"],m["h_mm"]
        vertical = m.get("orientation","vertical")=="vertical"
        yield part("","box",x,y,w_mm=w,h_mm=h,color=ink,width_pt=m.get("width_pt",.35),
                   stops=m["stops"],vertical=vertical)
        for i,tick in enumerate(m["ticks"]):
            t = tick["value"]
            a,b = (x+w,y+h*(1-t)) if vertical else (x+w*t,y+h)
            yield part(f"_tick{i}","divider",a,b,x2_mm=a+int(vertical),y2_mm=b+int(not vertical),color=ink,width_pt=.5)
            yield label(f"_value{i}",a+1.8 if vertical else a,b if vertical else b+1.6+pt*.19,
                        tick["label"],"left" if vertical else "center")
        title = " ".join(filter(None,[m.get("title"),m.get("display_unit")]))
        if title:
            yield label("_title",x+w/2,y-2-pt*.42,title)
    else:
        if kind == "arrow" and not m.get("bend_mm"):
            end_s = m.get("head_style") or "arrow"
            start_s = m.get("start_head_style") or (
                end_s if (m.get("bidirectional") and end_s != "none") else ("arrow" if m.get("bidirectional") else "none")
            )
            if end_s == "none" and start_s == "none":
                yield dict(m, type="divider", _source_type=kind)
                return
        yield dict(m, _source_type=kind)


def canvas_marks(ir, base, chrome=None):
    items = ir["layout"].get("overlays",[])
    needed = {b["ref"] for m in items for b in m.get("bindings",{}).values()}
    needed.update(m["to_ref"] for m in items if "to_ref" in m)
    needed.update(m["source_uv"]["ref"] for m in items if "source_uv" in m)
    rects = layer_rects(ir,base,chrome,needed) if needed else {}
    font = ir["meta"].get("font_family","Arial")
    cjk_font = ir["meta"].get("cjk_font_family")
    size = ir["meta"]["canvas_mm"]
    ids = set()
    for item in items:
        for m in _parts(resolve_mark(item,rects),font,rects,cjk_font=cjk_font):
            if m["id"] in ids:
                raise ValueError(f"Duplicate expanded overlay id {m['id']}")
            ids.add(m["id"])
            for axis,key,r,span in (("x","width","rx_mm","w_mm"),("y","height","ry_mm","h_mm")):
                a = m[axis+"_mm"]
                b = m.get(axis+"2_mm",a+(m.get(span,0) if m["type"]=="box" else 0))
                if min(a-m.get(r,0),b)<-1e-6 or max(a+m.get(r,0),b)>size[key]+1e-6:
                    raise ValueError(f"OVERLAY_INVALID {m['id']} outside canvas")
            if m["type"] == "arrow":
                from sci_fig.compositor.open_canvas import _arrow_tbar_segments
                for _, ((lx, ly), (rx, ry)) in _arrow_tbar_segments(m):
                    if (
                        min(lx, rx) < -1e-6
                        or max(lx, rx) > size["width"] + 1e-6
                        or min(ly, ry) < -1e-6
                        or max(ly, ry) > size["height"] + 1e-6
                    ):
                        raise ValueError(f"OVERLAY_INVALID {m['id']} outside canvas")
            yield m


def debug_grid(image, ir, steps, out):
    """Draw only on a preview copy. Grid positions use physical page dimensions."""
    preview = image.convert("RGB")
    draw = ImageDraw.Draw(preview,"RGBA")
    w,h = (ir["meta"]["canvas_mm"][k] for k in ("width","height"))
    sx,sy = preview.width/w, preview.height/h
    font = ImageFont.load_default(size=max(12,round(sx*1.7)))
    for i in range(0,int(w)+1,10):
        draw.line((i*sx,0,i*sx,preview.height),(10,95,190,125),2)
        draw.text((i*sx+2,1),str(i),font=font,fill="#004DA2",stroke_width=2,stroke_fill="white")
    for i in range(10,int(h)+1,10):
        draw.line((0,i*sy,preview.width,i*sy),(10,95,190,125),2)
        draw.text((1,i*sy),str(i),font=font,fill="#004DA2",stroke_width=2,stroke_fill="white")
    rects = layer_rects(ir,out)
    nodes = [n for n in ir["layout"]["nodes"] if n["kind"]=="scene_group"]
    for i,(step,node) in enumerate(zip(steps,nodes),1):
        (x,y,w,h),_ = rects[node["node_id"]]
        draw.rectangle((x*sx,y*sy,(x+w)*sx,(y+h)*sy),outline="#C92F66",width=3)
        draw.text((x*sx+5,y*sy+5),str(step.get("id",i)),font=font,fill="#C92F66",stroke_width=2,stroke_fill="white")
    preview.save(out/"debug_grid.jpg",quality=94,subsampling=0)
