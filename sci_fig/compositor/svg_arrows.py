"""SVG 1.1 explicit vector arrowhead geometry (zero <marker> / SVG 2.0 dependency).

All arrows emit a `<g>` container holding the retracted shaft (`<line>` or `<path>`)
and explicit solid `<polygon>` arrowhead(s) computed in mm coordinates so Adobe
Illustrator, Inkscape, CairoSVG, and Chromium render identical vector geometry.
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple
from xml.etree import ElementTree as ET

Point = Tuple[float, float]


def _el(tag: str, attrib: Optional[Dict[str, str]] = None) -> ET.Element:
    return ET.Element(tag, attrib or {})


def _unit_vec(dx: float, dy: float) -> Optional[Point]:
    length = math.hypot(dx, dy)
    if length <= 1e-9:
        return None
    return (dx / length, dy / length)


def _arrowhead_polygon(
    tip: Point,
    direction: Point,
    *,
    head_len: float,
    head_hw: float,
    color: str,
    style: str = "triangle",
    role: str = "end",
) -> ET.Element:
    """Build a solid SVG 1.1 `<polygon>` arrowhead pointing along unit `direction` into `tip`."""
    tx, ty = tip
    ux, uy = direction
    nx, ny = -uy, ux
    bx, by = tx - ux * head_len, ty - uy * head_len
    lx, ly = bx + nx * head_hw, by + ny * head_hw
    rx, ry = bx - nx * head_hw, by - ny * head_hw
    if style == "dart":
        # Matches the barbed profile M 1 1.6 L 9 5 L 1 8.4 L 2.8 5 z (notch 22.5% ahead of base)
        ix, iy = bx + ux * (head_len * 0.225), by + uy * (head_len * 0.225)
        pts = f"{tx:.2f},{ty:.2f} {lx:.2f},{ly:.2f} {ix:.2f},{iy:.2f} {rx:.2f},{ry:.2f}"
    else:
        pts = f"{tx:.2f},{ty:.2f} {lx:.2f},{ly:.2f} {rx:.2f},{ry:.2f}"
    return _el(
        "polygon",
        {
            "points": pts,
            "fill": color,
            "stroke": "none",
            "data-arrowhead": role,
        },
    )


def _resolve_head_dims(
    stroke_width_mm: float,
    head_size: float,
    path_length: float,
    *,
    bidirectional: bool,
    style: str = "triangle",
    head_len_mm: Optional[float] = None,
    head_hw_mm: Optional[float] = None,
) -> Tuple[float, float, float]:
    """Return `(head_len, head_hw, retract)` in mm clamped to path length."""
    sw = max(0.08, float(stroke_width_mm))
    if head_len_mm is not None:
        h_len = float(head_len_mm)
    elif style == "dart":
        h_len = 3.2 * float(head_size) * sw
    else:
        # Matches legacy markerWidth = 4.8 * head_size with markerUnits="strokeWidth"
        h_len = 4.8 * float(head_size) * sw
    max_frac = 0.36 if bidirectional else 0.72
    if path_length > 1e-6:
        h_len = min(h_len, path_length * max_frac)
    else:
        h_len = 0.0
    if head_hw_mm is not None:
        h_hw = min(float(head_hw_mm), h_len * 0.65) if h_len > 0 else 0.0
    else:
        ratio = 0.425 if style == "dart" else 0.36
        h_hw = h_len * ratio
    # Retract shaft cleanly inside arrowhead base so line caps never pierce the tip.
    retract_factor = 0.62 if style == "dart" else 0.80
    retract = h_len * retract_factor
    if path_length > 1e-6:
        max_ret = path_length * (0.42 if bidirectional else 0.88)
        retract = min(retract, max_ret)
    return h_len, h_hw, retract


def resolve_arrow_head_styles(
    head_style: str = "triangle",
    start_head_style: Optional[str] = None,
    *,
    arrow_end: bool = True,
    arrow_start: bool = False,
) -> Tuple[str, str]:
    """Normalize `(start_style, end_style)` into `{"none", "triangle", "dart", "tbar"}`."""
    norm_end = "triangle" if head_style == "arrow" else str(head_style)
    eff_end = "none" if (not arrow_end or norm_end == "none") else norm_end
    if start_head_style is not None:
        norm_start = "triangle" if start_head_style == "arrow" else str(start_head_style)
        eff_start = norm_start
    elif arrow_start:
        eff_start = eff_end if eff_end != "none" else "triangle"
    else:
        eff_start = "none"
    return eff_start, eff_end


def tbar_endpoints(
    tip: Point,
    direction: Point,
    *,
    stroke_width_mm: float,
    head_size: float = 1.0,
    path_length: float = 0.0,
) -> Optional[Tuple[Point, Point]]:
    """Compute perpendicular T-bar cap endpoints at `tip` orthogonal to unit `direction`."""
    if path_length <= 1e-6:
        return None
    sw = max(0.08, float(stroke_width_mm))
    bar_hw = min(2.6 * float(head_size) * sw, path_length * 0.45)
    if bar_hw <= 1e-4:
        return None
    nx, ny = -direction[1], direction[0]
    return (
        (tip[0] + nx * bar_hw, tip[1] + ny * bar_hw),
        (tip[0] - nx * bar_hw, tip[1] - ny * bar_hw),
    )


def _tbar_path(
    tip: Point,
    direction: Point,
    *,
    stroke_width_mm: float,
    head_size: float,
    path_length: float,
    color: str,
    role: str = "end",
) -> Optional[ET.Element]:
    """Build an SVG 1.1 `<path>` perpendicular inhibition T-bar (`⊣`) at `tip`."""
    seg = tbar_endpoints(
        tip,
        direction,
        stroke_width_mm=stroke_width_mm,
        head_size=head_size,
        path_length=path_length,
    )
    if seg is None:
        return None
    (lx, ly), (rx, ry) = seg
    return _el(
        "path",
        {
            "d": f"M {lx:.2f} {ly:.2f} L {rx:.2f} {ry:.2f}",
            "fill": "none",
            "stroke": color,
            "stroke-width": f"{stroke_width_mm:.4f}".rstrip("0").rstrip("."),
            "stroke-linecap": "butt",
            "data-arrowhead": role,
            "data-head-style": "tbar",
        },
    )


def _resolve_end_dims(
    style: str,
    stroke_width_mm: float,
    head_size: float,
    path_length: float,
    *,
    bidirectional: bool,
    head_len_mm: Optional[float] = None,
    head_hw_mm: Optional[float] = None,
) -> Tuple[float, float, float]:
    """Return `(head_len, head_hw, retract)` for a single end style."""
    if style == "none":
        return 0.0, 0.0, 0.0
    if style == "tbar":
        if path_length <= 1e-6:
            return 0.0, 0.0, 0.0
        sw = max(0.08, float(stroke_width_mm))
        retract = min(sw * 0.35, path_length * 0.2)
        return 0.0, 0.0, retract
    return _resolve_head_dims(
        stroke_width_mm,
        head_size,
        path_length,
        bidirectional=bidirectional,
        style=style,
        head_len_mm=head_len_mm,
        head_hw_mm=head_hw_mm,
    )


def _build_head_element(
    tip: Point,
    direction: Point,
    *,
    style: str,
    head_len: float,
    head_hw: float,
    stroke_width_mm: float,
    head_size: float,
    path_length: float,
    color: str,
    role: str,
    opacity: Optional[float] = None,
) -> Optional[ET.Element]:
    if style == "none":
        return None
    if style == "tbar":
        el = _tbar_path(
            tip,
            direction,
            stroke_width_mm=stroke_width_mm,
            head_size=head_size,
            path_length=path_length,
            color=color,
            role=role,
        )
    elif head_len > 1e-4:
        el = _arrowhead_polygon(
            tip, direction, head_len=head_len, head_hw=head_hw, color=color, style=style, role=role
        )
    else:
        return None
    if el is not None and opacity is not None:
        el.set("opacity", f"{opacity:.2f}")
    return el


def _make_arrow_group(
    parent: ET.Element,
    *,
    group_id: Optional[str],
    extra_group_attrs: Optional[Dict[str, str]] = None,
) -> ET.Element:
    attrs: Dict[str, str] = {"data-arrow": "true"}
    if group_id:
        attrs["id"] = group_id
    if extra_group_attrs:
        attrs.update(extra_group_attrs)
    g = ET.SubElement(parent, "g", attrs)
    return g


def append_svg_arrow_line(
    parent: ET.Element,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    color: str,
    stroke_width_mm: float,
    head_size: float = 1.0,
    arrow_end: bool = True,
    arrow_start: bool = False,
    dashed: bool = False,
    dasharray: str = "1.4,1.1",
    linecap: Optional[str] = None,
    opacity: Optional[float] = None,
    group_id: Optional[str] = None,
    shaft_id: Optional[str] = None,
    head_style: str = "triangle",
    start_head_style: Optional[str] = None,
    head_len_mm: Optional[float] = None,
    head_hw_mm: Optional[float] = None,
    extra_group_attrs: Optional[Dict[str, str]] = None,
) -> ET.Element:
    """Draw a straight vector arrow inside `<g data-arrow='true'>`."""
    g = _make_arrow_group(parent, group_id=group_id, extra_group_attrs=extra_group_attrs)
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    unit = _unit_vec(dx, dy)
    eff_start, eff_end = resolve_arrow_head_styles(
        head_style, start_head_style, arrow_end=arrow_end, arrow_start=arrow_start
    )
    bidirectional = bool(eff_start != "none" and eff_end != "none")
    h_len_s, h_hw_s, retract_s = _resolve_end_dims(
        eff_start,
        stroke_width_mm,
        head_size,
        length,
        bidirectional=bidirectional,
        head_len_mm=head_len_mm,
        head_hw_mm=head_hw_mm,
    )
    h_len_e, h_hw_e, retract_e = _resolve_end_dims(
        eff_end,
        stroke_width_mm,
        head_size,
        length,
        bidirectional=bidirectional,
        head_len_mm=head_len_mm,
        head_hw_mm=head_hw_mm,
    )
    sx1, sy1, sx2, sy2 = x1, y1, x2, y2
    if unit is not None:
        ux, uy = unit
        if retract_s > 0:
            sx1 += ux * retract_s
            sy1 += uy * retract_s
        if retract_e > 0:
            sx2 -= ux * retract_e
            sy2 -= uy * retract_e

    line_attrs: Dict[str, str] = {
        "x1": f"{sx1:.2f}",
        "y1": f"{sy1:.2f}",
        "x2": f"{sx2:.2f}",
        "y2": f"{sy2:.2f}",
        "stroke": color,
        "stroke-width": f"{stroke_width_mm:.4f}".rstrip("0").rstrip("."),
        "fill": "none",
    }
    if shaft_id:
        line_attrs["id"] = shaft_id
    if dashed:
        line_attrs["stroke-dasharray"] = dasharray
    if linecap:
        line_attrs["stroke-linecap"] = linecap
    if opacity is not None:
        line_attrs["opacity"] = f"{opacity:.2f}"
    g.append(_el("line", line_attrs))

    if unit is not None:
        ux, uy = unit
        head_s = _build_head_element(
            (x1, y1),
            (-ux, -uy),
            style=eff_start,
            head_len=h_len_s,
            head_hw=h_hw_s,
            stroke_width_mm=stroke_width_mm,
            head_size=head_size,
            path_length=length,
            color=color,
            role="start",
            opacity=opacity,
        )
        if head_s is not None:
            g.append(head_s)
        head_e = _build_head_element(
            (x2, y2),
            (ux, uy),
            style=eff_end,
            head_len=h_len_e,
            head_hw=h_hw_e,
            stroke_width_mm=stroke_width_mm,
            head_size=head_size,
            path_length=length,
            color=color,
            role="end",
            opacity=opacity,
        )
        if head_e is not None:
            g.append(head_e)
    return g


def _quad_eval(p0: Point, p1: Point, p2: Point, t: float) -> Point:
    mt = 1.0 - t
    return (
        mt * mt * p0[0] + 2.0 * mt * t * p1[0] + t * t * p2[0],
        mt * mt * p0[1] + 2.0 * mt * t * p1[1] + t * t * p2[1],
    )


def _lerp(a: Point, b: Point, t: float) -> Point:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def _quad_trim(p0: Point, p1: Point, p2: Point, trim_start: float, trim_end: float) -> Tuple[Point, Point, Point]:
    """Subdivide quadratic Bezier `[p0, p1, p2]` by arc-length trims at start and end."""
    steps = 32
    samples = [_quad_eval(p0, p1, p2, i / steps) for i in range(steps + 1)]
    cum = [0.0]
    for i in range(1, steps + 1):
        cum.append(cum[-1] + math.hypot(samples[i][0] - samples[i - 1][0], samples[i][1] - samples[i - 1][1]))
    total = cum[-1]
    if total <= 1e-6:
        return p0, p1, p2

    def t_at_dist(dist: float) -> float:
        d = max(0.0, min(total, dist))
        for i in range(1, steps + 1):
            if cum[i] >= d:
                seg = cum[i] - cum[i - 1]
                frac = (d - cum[i - 1]) / seg if seg > 1e-9 else 0.0
                return ((i - 1) + frac) / steps
        return 1.0

    t0 = t_at_dist(trim_start) if trim_start > 0 else 0.0
    t1 = t_at_dist(total - trim_end) if trim_end > 0 else 1.0
    if t1 <= t0 + 1e-4:
        mid = 0.5 * (t0 + t1)
        m_pt = _quad_eval(p0, p1, p2, mid)
        return m_pt, m_pt, m_pt

    # de Casteljau [0, t1]
    a0 = p0
    a1 = _lerp(p0, p1, t1)
    a2 = _quad_eval(p0, p1, p2, t1)
    if t0 <= 1e-6:
        return a0, a1, a2
    # de Casteljau [u, 1] on [a0, a1, a2]
    u = t0 / t1
    q0 = _quad_eval(a0, a1, a2, u)
    q1 = _lerp(a1, a2, u)
    q2 = a2
    return q0, q1, q2


def append_svg_arrow_quad(
    parent: ET.Element,
    x1: float,
    y1: float,
    cx: float,
    cy: float,
    x2: float,
    y2: float,
    *,
    color: str,
    stroke_width_mm: float,
    head_size: float = 1.0,
    arrow_end: bool = True,
    arrow_start: bool = False,
    dashed: bool = False,
    dasharray: str = "1.4,1.1",
    linecap: Optional[str] = None,
    opacity: Optional[float] = None,
    group_id: Optional[str] = None,
    shaft_id: Optional[str] = None,
    head_style: str = "triangle",
    start_head_style: Optional[str] = None,
    head_len_mm: Optional[float] = None,
    head_hw_mm: Optional[float] = None,
    extra_group_attrs: Optional[Dict[str, str]] = None,
) -> ET.Element:
    """Draw a quadratic Bezier vector arrow (`M ... Q ...`) inside `<g data-arrow='true'>`."""
    g = _make_arrow_group(parent, group_id=group_id, extra_group_attrs=extra_group_attrs)
    p0, p1, p2 = (x1, y1), (cx, cy), (x2, y2)
    # Approximate curve length
    steps = 24
    pts = [_quad_eval(p0, p1, p2, i / steps) for i in range(steps + 1)]
    total_len = sum(math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]) for i in range(1, steps + 1))

    eff_start, eff_end = resolve_arrow_head_styles(
        head_style, start_head_style, arrow_end=arrow_end, arrow_start=arrow_start
    )
    bidirectional = bool(eff_start != "none" and eff_end != "none")
    h_len_s, h_hw_s, retract_s = _resolve_end_dims(
        eff_start,
        stroke_width_mm,
        head_size,
        total_len,
        bidirectional=bidirectional,
        head_len_mm=head_len_mm,
        head_hw_mm=head_hw_mm,
    )
    h_len_e, h_hw_e, retract_e = _resolve_end_dims(
        eff_end,
        stroke_width_mm,
        head_size,
        total_len,
        bidirectional=bidirectional,
        head_len_mm=head_len_mm,
        head_hw_mm=head_hw_mm,
    )
    q0, q1, q2 = _quad_trim(p0, p1, p2, retract_s, retract_e)

    path_attrs: Dict[str, str] = {
        "d": f"M {q0[0]:.2f} {q0[1]:.2f} Q {q1[0]:.2f} {q1[1]:.2f} {q2[0]:.2f} {q2[1]:.2f}",
        "fill": "none",
        "stroke": color,
        "stroke-width": f"{stroke_width_mm:.4f}".rstrip("0").rstrip("."),
    }
    if shaft_id:
        path_attrs["id"] = shaft_id
    if dashed:
        path_attrs["stroke-dasharray"] = dasharray
    if linecap:
        path_attrs["stroke-linecap"] = linecap
    if opacity is not None:
        path_attrs["opacity"] = f"{opacity:.2f}"
    g.append(_el("path", path_attrs))

    if eff_start != "none":
        dir_s = _unit_vec(p0[0] - p1[0], p0[1] - p1[1]) or _unit_vec(p0[0] - p2[0], p0[1] - p2[1])
        if dir_s is not None:
            head_s = _build_head_element(
                p0,
                dir_s,
                style=eff_start,
                head_len=h_len_s,
                head_hw=h_hw_s,
                stroke_width_mm=stroke_width_mm,
                head_size=head_size,
                path_length=total_len,
                color=color,
                role="start",
                opacity=opacity,
            )
            if head_s is not None:
                g.append(head_s)
    if eff_end != "none":
        dir_e = _unit_vec(p2[0] - p1[0], p2[1] - p1[1]) or _unit_vec(p2[0] - p0[0], p2[1] - p0[1])
        if dir_e is not None:
            head_e = _build_head_element(
                p2,
                dir_e,
                style=eff_end,
                head_len=h_len_e,
                head_hw=h_hw_e,
                stroke_width_mm=stroke_width_mm,
                head_size=head_size,
                path_length=total_len,
                color=color,
                role="end",
                opacity=opacity,
            )
            if head_e is not None:
                g.append(head_e)
    return g


def _trim_polyline_end(pts: List[Point], trim_len: float) -> List[Point]:
    """Shorten a polyline from its last point by `trim_len` mm."""
    if len(pts) < 2 or trim_len <= 0:
        return list(pts)
    out = list(pts)
    rem = trim_len
    while len(out) >= 2 and rem > 1e-6:
        p_prev, p_last = out[-2], out[-1]
        seg_len = math.hypot(p_last[0] - p_prev[0], p_last[1] - p_prev[1])
        if seg_len <= 1e-9:
            out.pop()
            continue
        if seg_len > rem:
            t = (seg_len - rem) / seg_len
            out[-1] = _lerp(p_prev, p_last, t)
            rem = 0.0
            break
        rem -= seg_len
        out.pop()
    return out if len(out) >= 2 else [pts[0], pts[0]]


def append_svg_arrow_polyline(
    parent: ET.Element,
    pts: Sequence[Point],
    *,
    color: str,
    stroke_width_mm: float,
    head_size: float = 1.0,
    arrow_end: bool = True,
    arrow_start: bool = False,
    dashed: bool = False,
    dasharray: str = "1.4,1.1",
    linecap: Optional[str] = None,
    linejoin: Optional[str] = None,
    opacity: Optional[float] = None,
    group_id: Optional[str] = None,
    shaft_id: Optional[str] = None,
    head_style: str = "triangle",
    head_len_mm: Optional[float] = None,
    head_hw_mm: Optional[float] = None,
    extra_group_attrs: Optional[Dict[str, str]] = None,
) -> ET.Element:
    """Draw a multi-segment polyline vector arrow (`M ... L ...`) inside `<g data-arrow='true'>`."""
    raw_pts = [(float(x), float(y)) for x, y in pts]
    g = _make_arrow_group(parent, group_id=group_id, extra_group_attrs=extra_group_attrs)
    if len(raw_pts) < 2:
        return g

    total_len = sum(
        math.hypot(raw_pts[i][0] - raw_pts[i - 1][0], raw_pts[i][1] - raw_pts[i - 1][1])
        for i in range(1, len(raw_pts))
    )
    bidirectional = bool(arrow_start and arrow_end)
    h_len, h_hw, retract = _resolve_head_dims(
        stroke_width_mm,
        head_size,
        total_len,
        bidirectional=bidirectional,
        style=head_style,
        head_len_mm=head_len_mm,
        head_hw_mm=head_hw_mm,
    )

    dir_e: Optional[Point] = None
    for i in range(len(raw_pts) - 1, 0, -1):
        dir_e = _unit_vec(raw_pts[i][0] - raw_pts[i - 1][0], raw_pts[i][1] - raw_pts[i - 1][1])
        if dir_e is not None:
            break
    dir_s: Optional[Point] = None
    for i in range(len(raw_pts) - 1):
        dir_s = _unit_vec(raw_pts[i][0] - raw_pts[i + 1][0], raw_pts[i][1] - raw_pts[i + 1][1])
        if dir_s is not None:
            break

    trimmed = list(raw_pts)
    if arrow_end and retract > 0:
        trimmed = _trim_polyline_end(trimmed, retract)
    if arrow_start and retract > 0:
        trimmed = list(reversed(_trim_polyline_end(list(reversed(trimmed)), retract)))

    d_str = f"M {trimmed[0][0]:.2f} {trimmed[0][1]:.2f} " + " ".join(
        f"L {px:.2f} {py:.2f}" for px, py in trimmed[1:]
    )
    path_attrs: Dict[str, str] = {
        "d": d_str,
        "fill": "none",
        "stroke": color,
        "stroke-width": f"{stroke_width_mm:.4f}".rstrip("0").rstrip("."),
    }
    if shaft_id:
        path_attrs["id"] = shaft_id
    if dashed:
        path_attrs["stroke-dasharray"] = dasharray
    if linecap:
        path_attrs["stroke-linecap"] = linecap
    if linejoin:
        path_attrs["stroke-linejoin"] = linejoin
    if opacity is not None:
        path_attrs["opacity"] = f"{opacity:.2f}"
    g.append(_el("path", path_attrs))

    if h_len > 1e-4:
        if arrow_start and dir_s is not None:
            head_s = _arrowhead_polygon(
                raw_pts[0], dir_s, head_len=h_len, head_hw=h_hw, color=color, style=head_style, role="start"
            )
            if opacity is not None:
                head_s.set("opacity", f"{opacity:.2f}")
            g.append(head_s)
        if arrow_end and dir_e is not None:
            head_e = _arrowhead_polygon(
                raw_pts[-1], dir_e, head_len=h_len, head_hw=h_hw, color=color, style=head_style, role="end"
            )
            if opacity is not None:
                head_e.set("opacity", f"{opacity:.2f}")
            g.append(head_e)
    return g


def _cubic_eval(p0: Point, p1: Point, p2: Point, p3: Point, t: float) -> Point:
    mt = 1.0 - t
    return (
        mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0],
        mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1],
    )


def _cubic_trim_end(p0: Point, p1: Point, p2: Point, p3: Point, trim_end: float) -> Tuple[Point, Point, Point, Point]:
    """Subdivide cubic Bezier `[p0, p1, p2, p3]` on `[0, t1]` so arc length `[t1, 1]` equals `trim_end`."""
    if trim_end <= 0:
        return p0, p1, p2, p3
    steps = 24
    samples = [_cubic_eval(p0, p1, p2, p3, i / steps) for i in range(steps + 1)]
    cum = [0.0]
    for i in range(1, steps + 1):
        cum.append(cum[-1] + math.hypot(samples[i][0] - samples[i - 1][0], samples[i][1] - samples[i - 1][1]))
    total = cum[-1]
    if total <= 1e-6:
        return p0, p1, p2, p3
    target = max(0.0, total - trim_end)
    t1 = 1.0
    for i in range(1, steps + 1):
        if cum[i] >= target:
            seg = cum[i] - cum[i - 1]
            frac = (target - cum[i - 1]) / seg if seg > 1e-9 else 0.0
            t1 = ((i - 1) + frac) / steps
            break
    # de Casteljau for [0, t1]
    p01 = _lerp(p0, p1, t1)
    p12 = _lerp(p1, p2, t1)
    p23 = _lerp(p2, p3, t1)
    p012 = _lerp(p01, p12, t1)
    p123 = _lerp(p12, p23, t1)
    p0123 = _lerp(p012, p123, t1)
    return p0, p01, p012, p0123


def append_svg_arrow_catmull_rom(
    parent: ET.Element,
    pts: Sequence[Point],
    *,
    color: str,
    stroke_width_mm: float,
    head_size: float = 1.0,
    arrow_end: bool = True,
    dashed: bool = False,
    dasharray: str = "1.4,1.1",
    linecap: Optional[str] = "round",
    linejoin: Optional[str] = "round",
    opacity: Optional[float] = None,
    group_id: Optional[str] = None,
    shaft_id: Optional[str] = None,
    head_style: str = "triangle",
    head_len_mm: Optional[float] = None,
    head_hw_mm: Optional[float] = None,
    extra_group_attrs: Optional[Dict[str, str]] = None,
) -> ET.Element:
    """Draw a smooth Catmull-Rom cubic Bezier vector arrow (`M ... C ...`) inside `<g data-arrow='true'>`."""
    raw_pts = [(float(x), float(y)) for x, y in pts]
    if len(raw_pts) <= 2:
        return append_svg_arrow_polyline(
            parent,
            raw_pts,
            color=color,
            stroke_width_mm=stroke_width_mm,
            head_size=head_size,
            arrow_end=arrow_end,
            dashed=dashed,
            dasharray=dasharray,
            linecap=linecap,
            linejoin=linejoin,
            opacity=opacity,
            group_id=group_id,
            shaft_id=shaft_id,
            head_style=head_style,
            head_len_mm=head_len_mm,
            head_hw_mm=head_hw_mm,
            extra_group_attrs=extra_group_attrs,
        )

    g = _make_arrow_group(parent, group_id=group_id, extra_group_attrs=extra_group_attrs)
    n = len(raw_pts)
    cubics: List[Tuple[Point, Point, Point, Point]] = []
    for i in range(n - 1):
        p0 = raw_pts[max(0, i - 1)]
        p1 = raw_pts[i]
        p2 = raw_pts[i + 1]
        p3 = raw_pts[min(n - 1, i + 2)]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0)
        cubics.append((p1, c1, c2, p2))

    # Measure total approximate length
    seg_lens: List[float] = []
    for a, b, c, d in cubics:
        s_pts = [_cubic_eval(a, b, c, d, k / 12.0) for k in range(13)]
        seg_lens.append(sum(math.hypot(s_pts[k][0] - s_pts[k - 1][0], s_pts[k][1] - s_pts[k - 1][1]) for k in range(1, 13)))
    total_len = sum(seg_lens)

    h_len, h_hw, retract = _resolve_head_dims(
        stroke_width_mm,
        head_size,
        total_len,
        bidirectional=False,
        style=head_style,
        head_len_mm=head_len_mm,
        head_hw_mm=head_hw_mm,
    )

    last_a, last_b, last_c, last_d = cubics[-1]
    dir_e = (
        _unit_vec(last_d[0] - last_c[0], last_d[1] - last_c[1])
        or _unit_vec(last_d[0] - last_b[0], last_d[1] - last_b[1])
        or _unit_vec(last_d[0] - last_a[0], last_d[1] - last_a[1])
    )

    trimmed_cubics = list(cubics)
    if arrow_end and retract > 0:
        rem = retract
        while len(trimmed_cubics) > 1 and seg_lens[-1] <= rem:
            rem -= seg_lens.pop()
            trimmed_cubics.pop()
        a, b, c, d = trimmed_cubics[-1]
        trimmed_cubics[-1] = _cubic_trim_end(a, b, c, d, rem)

    segs = [f"M {trimmed_cubics[0][0][0]:.2f} {trimmed_cubics[0][0][1]:.2f}"]
    for _, c1, c2, p2 in trimmed_cubics:
        segs.append(f"C {c1[0]:.2f} {c1[1]:.2f} {c2[0]:.2f} {c2[1]:.2f} {p2[0]:.2f} {p2[1]:.2f}")
    path_attrs: Dict[str, str] = {
        "d": " ".join(segs),
        "fill": "none",
        "stroke": color,
        "stroke-width": f"{stroke_width_mm:.4f}".rstrip("0").rstrip("."),
    }
    if shaft_id:
        path_attrs["id"] = shaft_id
    if dashed:
        path_attrs["stroke-dasharray"] = dasharray
    if linecap:
        path_attrs["stroke-linecap"] = linecap
    if linejoin:
        path_attrs["stroke-linejoin"] = linejoin
    if opacity is not None:
        path_attrs["opacity"] = f"{opacity:.2f}"
    g.append(_el("path", path_attrs))

    if arrow_end and dir_e is not None and h_len > 1e-4:
        head_e = _arrowhead_polygon(
            raw_pts[-1], dir_e, head_len=h_len, head_hw=h_hw, color=color, style=head_style, role="end"
        )
        if opacity is not None:
            head_e.set("opacity", f"{opacity:.2f}")
        g.append(head_e)
    return g


def append_svg_arrow_arc(
    parent: ET.Element,
    cx: float,
    cy: float,
    radius: float,
    start_rad: float,
    end_rad: float,
    *,
    color: str,
    stroke_width_mm: float,
    head_size: float = 1.0,
    arrow_end: bool = True,
    arrow_start: bool = False,
    group_id: Optional[str] = None,
    head_style: str = "dart",
    head_len_mm: Optional[float] = None,
    head_hw_mm: Optional[float] = None,
) -> ET.Element:
    """Draw a clockwise circular arc vector arrow (`M ... A ...`) inside `<g data-arrow='true'>`."""
    g = _make_arrow_group(parent, group_id=group_id)
    arc_len = max(0.0, (end_rad - start_rad) * radius)
    bidirectional = bool(arrow_start and arrow_end)
    h_len, h_hw, retract = _resolve_head_dims(
        stroke_width_mm,
        head_size,
        arc_len,
        bidirectional=bidirectional,
        style=head_style,
        head_len_mm=head_len_mm,
        head_hw_mm=head_hw_mm,
    )
    trim_rad = retract / max(1e-6, radius)
    sa_trim = start_rad + (trim_rad if arrow_start else 0.0)
    ea_trim = end_rad - (trim_rad if arrow_end else 0.0)
    if ea_trim > sa_trim + 1e-4:
        sx, sy = cx + radius * math.cos(sa_trim), cy + radius * math.sin(sa_trim)
        ex, ey = cx + radius * math.cos(ea_trim), cy + radius * math.sin(ea_trim)
        large = 1 if (ea_trim - sa_trim) > math.pi else 0
        g.append(
            _el(
                "path",
                {
                    "d": f"M {sx:.2f} {sy:.2f} A {radius:.2f} {radius:.2f} 0 {large} 1 {ex:.2f} {ey:.2f}",
                    "fill": "none",
                    "stroke": color,
                    "stroke-width": f"{stroke_width_mm:.4f}".rstrip("0").rstrip("."),
                },
            )
        )
    if h_len > 1e-4:
        if arrow_start:
            tip_s = (cx + radius * math.cos(start_rad), cy + radius * math.sin(start_rad))
            # Clockwise arc starts going along (-sin, cos), so start head points backwards: (sin, -cos)
            dir_s = (math.sin(start_rad), -math.cos(start_rad))
            g.append(
                _arrowhead_polygon(
                    tip_s, dir_s, head_len=h_len, head_hw=h_hw, color=color, style=head_style, role="start"
                )
            )
        if arrow_end:
            tip_e = (cx + radius * math.cos(end_rad), cy + radius * math.sin(end_rad))
            dir_e = (-math.sin(end_rad), math.cos(end_rad))
            g.append(
                _arrowhead_polygon(
                    tip_e, dir_e, head_len=h_len, head_hw=h_hw, color=color, style=head_style, role="end"
                )
            )
    return g
