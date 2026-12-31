"""Thin domain-agnostic 2D & 2.5D isometric SVG creation SDK (`Canvas`, `IsoProjection`).

Architectural redline:
- ZERO discipline-specific constructors (no domain shapes or templates).
- Pure geometry, affine transforms, gradients, isometric projection/shading, named anchors
  (`*.anchors.json` v1), and single-source CVD/contrast palette checking via
  `sci_fig.validation.color_audit`.
- Keep scientific text, formulas, and callouts delegated to native editable `free_canvas`
  overlays rather than baking text into SVG baseplates.
"""
from __future__ import annotations

from contextlib import contextmanager
import math
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET

from sci_fig.anchors import (
    VALID_VISIBILITY,
    build_anchors_payload,
    sha256_file,
    write_anchors_sidecar,
)

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_VALID_ID_RE = re.compile(r"^[^\s#'\"()<>\\]+$")
VALID_COLOR_ROLES = frozenset(("shading", "zone_tint"))


def _validate_color_role(color_role: Optional[str]) -> Optional[str]:
    if color_role is None:
        return None
    if not isinstance(color_role, str) or color_role not in VALID_COLOR_ROLES:
        raise ValueError(
            f"color_role must be None or one of {sorted(VALID_COLOR_ROLES)}, got {color_role!r}"
        )
    return color_role


# ---------------------------------------------------------------------------
# Color & Shading Helpers (domain-agnostic tonal math)
# ---------------------------------------------------------------------------


def hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    """Parse `#RRGGBB` into `(R, G, B)` integers in `[0, 255]`."""
    s = hex_color.strip() if isinstance(hex_color, str) else ""
    if not _HEX_RE.fullmatch(s):
        raise ValueError(f"Expected #RRGGBB hex color, got {hex_color!r}")
    return (int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16))


def rgb_to_hex(rgb: Sequence[float]) -> str:
    """Format `(R, G, B)` channels in `[0, 255]` as uppercase `#RRGGBB`."""
    r, g, b = (max(0, min(255, int(round(float(c))))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def mix_hex(hex_a: str, hex_b: str, t: float) -> str:
    """Linearly blend two `#RRGGBB` colors with `t in [0, 1]`."""
    t_clamped = max(0.0, min(1.0, float(t)))
    ra, ga, ba = hex_to_rgb(hex_a)
    rb, gb, bb = hex_to_rgb(hex_b)
    return rgb_to_hex(
        (
            ra + (rb - ra) * t_clamped,
            ga + (gb - ga) * t_clamped,
            ba + (bb - ba) * t_clamped,
        )
    )


def shade_hex(hex_color: str, factor: float) -> str:
    """Scale brightness of `#RRGGBB` by a multiplicative `factor >= 0` (NOT a signed delta).

    - `0 <= factor < 1`: darken channels multiplicatively (`channel * factor`).
    - `factor == 1`: unchanged.
    - `factor > 1`: lighten toward `#FFFFFF` by `min(1.0, factor - 1.0)`.
    """
    f = float(factor)
    if not math.isfinite(f) or f < 0.0:
        raise ValueError(f"shade_hex factor must be finite and >= 0, got {factor!r}")
    if f <= 1.0:
        r, g, b = hex_to_rgb(hex_color)
        return rgb_to_hex((r * f, g * f, b * f))
    lift = min(1.0, f - 1.0)
    return mix_hex(hex_color, "#FFFFFF", lift)


def iso_face_shades(
    base_hex: str,
    *,
    top_lift: float = 0.18,
    left_shade: float = 0.88,
    right_shade: float = 0.70,
) -> Tuple[str, str, str]:
    """Derive harmonious `(top_hex, left_hex, right_hex)` isometric face colors from one base hex."""
    return (
        mix_hex(base_hex, "#FFFFFF", top_lift),
        shade_hex(base_hex, left_shade),
        shade_hex(base_hex, right_shade),
    )


def audit_palette(colors: Mapping[str, str] | Sequence[str]) -> Dict[str, Any]:
    """Audit a palette using the single-source `sci_fig.validation.color_audit` CVD & contrast engine."""
    from sci_fig.validation.color_audit import audit_color_semantics

    if isinstance(colors, Mapping):
        color_map = {str(k): str(v) for k, v in colors.items()}
    else:
        color_map = {f"c{idx}": str(c) for idx, c in enumerate(colors)}

    minimal_ir: Dict[str, Any] = {
        "visual_direction": {"color_semantics": color_map},
        "layout": {"annotations": []},
        "geometry_nodes": [],
    }
    issues, metrics = audit_color_semantics(minimal_ir)
    has_errors = any(item.get("severity") == "error" for item in issues)
    return {"ok": not has_errors, "issues": issues, "metrics": metrics}


# ---------------------------------------------------------------------------
# Affine Transform Helpers
# ---------------------------------------------------------------------------


def _fmt_num(val: float, digits: int = 4) -> str:
    fv = float(val)
    if not math.isfinite(fv):
        raise ValueError(f"SVG coordinate/number must be finite, got {val!r}")
    s = f"{fv:.{digits}f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def translate(tx: float, ty: float = 0.0) -> str:
    return f"translate({_fmt_num(tx)} {_fmt_num(ty)})"


def rotate(angle_deg: float, cx: Optional[float] = None, cy: Optional[float] = None) -> str:
    if cx is not None and cy is not None:
        return f"rotate({_fmt_num(angle_deg)} {_fmt_num(cx)} {_fmt_num(cy)})"
    return f"rotate({_fmt_num(angle_deg)})"


def scale(sx: float, sy: Optional[float] = None) -> str:
    if sy is None:
        return f"scale({_fmt_num(sx)})"
    return f"scale({_fmt_num(sx)} {_fmt_num(sy)})"


def skew_x(angle_deg: float) -> str:
    return f"skewX({_fmt_num(angle_deg)})"


def skew_y(angle_deg: float) -> str:
    return f"skewY({_fmt_num(angle_deg)})"


def compose_transforms(*transforms: Optional[str]) -> str:
    return " ".join(t.strip() for t in transforms if isinstance(t, str) and t.strip())


def transform_point(
    pt: Tuple[float, float],
    *,
    translate_xy: Tuple[float, float] = (0.0, 0.0),
    rotate_deg: float = 0.0,
    scale_xy: Tuple[float, float] = (1.0, 1.0),
    origin: Tuple[float, float] = (0.0, 0.0),
) -> Tuple[float, float]:
    """Apply scale -> rotate -> translate to a 2D point in physical mm coordinates."""
    ox, oy = float(origin[0]), float(origin[1])
    x = (float(pt[0]) - ox) * float(scale_xy[0])
    y = (float(pt[1]) - oy) * float(scale_xy[1])
    if abs(float(rotate_deg)) > 1e-12:
        rad = math.radians(float(rotate_deg))
        ca, sa = math.cos(rad), math.sin(rad)
        x, y = x * ca - y * sa, x * sa + y * ca
    return (x + ox + float(translate_xy[0]), y + oy + float(translate_xy[1]))


def transform_points(
    pts: Sequence[Tuple[float, float]],
    *,
    translate_xy: Tuple[float, float] = (0.0, 0.0),
    rotate_deg: float = 0.0,
    scale_xy: Tuple[float, float] = (1.0, 1.0),
    origin: Tuple[float, float] = (0.0, 0.0),
) -> List[Tuple[float, float]]:
    return [
        transform_point(
            p,
            translate_xy=translate_xy,
            rotate_deg=rotate_deg,
            scale_xy=scale_xy,
            origin=origin,
        )
        for p in pts
    ]


# ---------------------------------------------------------------------------
# Physical-mm SVG Canvas + Named Anchor Emitter
# ---------------------------------------------------------------------------


def _pts_str(pts: Sequence[Tuple[float, float]]) -> str:
    if len(pts) < 2:
        raise ValueError("Polyline/polygon requires at least 2 points.")
    return " ".join(f"{_fmt_num(x, 3)},{_fmt_num(y, 3)}" for x, y in pts)


def _normalize_gradient_stops(
    stops: Sequence[Any],
) -> List[Tuple[float, str, float]]:
    if len(stops) < 2:
        raise ValueError("Gradient requires at least 2 stops.")
    if all(isinstance(s, str) for s in stops):
        n = len(stops)
        return [(i / float(n - 1), str(col), 1.0) for i, col in enumerate(stops)]
    out: List[Tuple[float, str, float]] = []
    for entry in stops:
        if not isinstance(entry, (tuple, list)) or len(entry) not in (2, 3):
            raise ValueError(
                "Each gradient stop must be '#RRGGBB', (offset, color), or (offset, color, opacity)."
            )
        off = float(entry[0])
        if not math.isfinite(off) or not (0.0 <= off <= 1.0):
            raise ValueError(f"Gradient stop offset must be in [0, 1], got {entry[0]!r}")
        col = str(entry[1])
        op = float(entry[2]) if len(entry) == 3 else 1.0
        if not math.isfinite(op) or not (0.0 <= op <= 1.0):
            raise ValueError(f"Gradient stop opacity must be in [0, 1], got {op!r}")
        out.append((off, col, op))
    return out


class Canvas:
    """Sanitizer-compliant physical-mm SVG builder with Named Anchor v1 sidecar emission.

    Produces clean vector baseplates for `free_canvas` (`model: plot_svg`). Scientific text
    labels, formulas, arrows, legends, and callouts belong in native `free_canvas` overlays
    bound to anchors marked via `Canvas.mark_anchor(...)`.
    """

    def __init__(
        self,
        width_mm: float,
        height_mm: float,
        *,
        origin: Tuple[float, float] = (0.0, 0.0),
        title: str = "",
        desc: str = "",
    ) -> None:
        w = float(width_mm)
        h = float(height_mm)
        ox = float(origin[0])
        oy = float(origin[1])
        if not (math.isfinite(w) and math.isfinite(h) and w > 0.0 and h > 0.0):
            raise ValueError(f"Canvas dimensions must be positive finite numbers, got ({width_mm!r}, {height_mm!r})")
        if not (math.isfinite(ox) and math.isfinite(oy)):
            raise ValueError(f"Canvas origin must be finite numbers, got {origin!r}")

        self.width_mm = w
        self.height_mm = h
        self.origin_x = ox
        self.origin_y = oy
        self.viewbox: Tuple[float, float, float, float] = (ox, oy, w, h)

        self.root = ET.Element(
            "svg",
            {
                "xmlns": "http://www.w3.org/2000/svg",
                "width": f"{_fmt_num(w, 3)}mm",
                "height": f"{_fmt_num(h, 3)}mm",
                "viewBox": f"{_fmt_num(ox, 3)} {_fmt_num(oy, 3)} {_fmt_num(w, 3)} {_fmt_num(h, 3)}",
                "data-scidrawing-source": "draw2d",
            },
        )
        if title:
            ET.SubElement(self.root, "title").text = str(title)
        if desc:
            ET.SubElement(self.root, "desc").text = str(desc)
        self.defs = ET.SubElement(self.root, "defs")

        self._parent_stack: List[ET.Element] = [self.root]
        self._parent_of: Dict[ET.Element, ET.Element] = {}
        self._used_ids: set[str] = set()
        self._def_counter: int = 0
        self._anchors: Dict[str, Dict[str, Any]] = {}
        self._recorded_colors: List[str] = []

    @property
    def anchors(self) -> Dict[str, Dict[str, Any]]:
        return {k: {"uv": list(v["uv"]), "visibility": v["visibility"]} for k, v in self._anchors.items()}

    def _register_id(self, raw_id: Optional[str], prefix: str = "el") -> str:
        if raw_id is not None:
            sid = str(raw_id)
            if not sid or not _VALID_ID_RE.fullmatch(sid):
                raise ValueError(f"Invalid SVG id: {raw_id!r}")
            if sid in self._used_ids:
                raise ValueError(f"Duplicate SVG id: {sid!r}")
            self._used_ids.add(sid)
            return sid
        while True:
            self._def_counter += 1
            cand = f"{prefix}_{self._def_counter}"
            if cand not in self._used_ids:
                self._used_ids.add(cand)
                return cand

    def _record_hex_if_color(self, val: Any) -> None:
        if isinstance(val, str) and _HEX_RE.fullmatch(val.strip()):
            c = val.strip().upper()
            if c not in self._recorded_colors:
                self._recorded_colors.append(c)

    def _effective_color_role(
        self,
        parent: Optional[ET.Element],
        explicit_role: Optional[str],
    ) -> Optional[str]:
        if explicit_role is not None:
            return explicit_role
        cur: Optional[ET.Element] = self._target(parent)
        while cur is not None:
            role = cur.get("data-color-role")
            if role in VALID_COLOR_ROLES:
                return role
            cur = self._parent_of.get(cur)
        return None

    def _format_attrs(
        self,
        attrs: Mapping[str, Any],
        *,
        record_colors: bool = True,
    ) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for k, v in attrs.items():
            if v is None:
                continue
            key = k.replace("_", "-")
            if key == "id":
                out[key] = self._register_id(str(v))
                continue
            if key == "data-color-role":
                out[key] = _validate_color_role(str(v)) or ""
                continue
            if record_colors and key in ("fill", "stroke", "stop-color"):
                self._record_hex_if_color(v)
            if isinstance(v, bool):
                out[key] = "true" if v else "false"
            elif isinstance(v, float):
                out[key] = _fmt_num(v, 4)
            else:
                out[key] = str(v)
        return out

    def _target(self, parent: Optional[ET.Element]) -> ET.Element:
        return self._parent_stack[-1] if parent is None else parent

    def add(
        self,
        tag: str,
        *,
        parent: Optional[ET.Element] = None,
        color_role: Optional[str] = None,
        **attrs: Any,
    ) -> ET.Element:
        attrs = dict(attrs)
        raw_dash = attrs.pop("data-color-role", None)
        raw_under = attrs.pop("data_color_role", None)
        validated_role = _validate_color_role(color_role)
        if validated_role is None and raw_under is not None:
            validated_role = _validate_color_role(raw_under)
        if validated_role is None and raw_dash is not None:
            validated_role = _validate_color_role(raw_dash)
        if validated_role is not None:
            attrs["data-color-role"] = validated_role
        eff_role = self._effective_color_role(parent, validated_role)
        target = self._target(parent)
        el = ET.SubElement(target, tag, self._format_attrs(attrs, record_colors=(eff_role is None)))
        self._parent_of[el] = target
        return el

    # --- Grouping & Clipping ---

    def group(
        self,
        *,
        id: Optional[str] = None,
        transform: Optional[str] = None,
        opacity: Optional[float] = None,
        clip_path: Optional[str] = None,
        color_role: Optional[str] = None,
        parent: Optional[ET.Element] = None,
        **attrs: Any,
    ) -> ET.Element:
        return self.add(
            "g",
            parent=parent,
            color_role=color_role,
            id=id,
            transform=transform,
            opacity=opacity,
            clip_path=clip_path,
            **attrs,
        )

    @contextmanager
    def layer(
        self,
        *,
        id: Optional[str] = None,
        transform: Optional[str] = None,
        opacity: Optional[float] = None,
        clip_path: Optional[str] = None,
        color_role: Optional[str] = None,
        **attrs: Any,
    ) -> Iterator[ET.Element]:
        """Context manager pushing a `<g>` onto the active parent stack.

        Pass `color_role="shading"` or `color_role="zone_tint"` to mark decorative
        2.5D shading layers or subtle background zone washes as non-categorical for
        `L2_COLOR_CVD` while keeping all untagged semantic entities strictly audited.
        """
        g = self.group(
            id=id,
            transform=transform,
            opacity=opacity,
            clip_path=clip_path,
            color_role=color_role,
            **attrs,
        )
        self._parent_stack.append(g)
        try:
            yield g
        finally:
            self._parent_stack.pop()

    def clip_rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        *,
        rx: float = 0.0,
        id: Optional[str] = None,
    ) -> str:
        """Define a rectangular `<clipPath>` in `<defs>` and return `"url(#<id>)"` directly.

        Pass the returned value directly to `clip_path=...` without wrapping in another `url(#...)`.
        """
        cid = self._register_id(id, prefix="clip")
        cp = ET.SubElement(self.defs, "clipPath", {"id": cid})
        attrs: Dict[str, Any] = {"x": float(x), "y": float(y), "width": float(w), "height": float(h)}
        if rx > 0.0:
            attrs["rx"] = float(rx)
            attrs["ry"] = float(rx)
        ET.SubElement(cp, "rect", self._format_attrs(attrs, record_colors=False))
        return f"url(#{cid})"

    def clip_circle(self, cx: float, cy: float, r: float, *, id: Optional[str] = None) -> str:
        """Define a circular `<clipPath>` in `<defs>` and return `"url(#<id>)"` directly.

        Pass the returned value directly to `clip_path=...` without wrapping in another `url(#...)`.
        """
        cid = self._register_id(id, prefix="clip")
        cp = ET.SubElement(self.defs, "clipPath", {"id": cid})
        ET.SubElement(cp, "circle", self._format_attrs({"cx": float(cx), "cy": float(cy), "r": float(r)}, record_colors=False))
        return f"url(#{cid})"

    # --- Gradients ---

    def linear_gradient(
        self,
        stops: Sequence[Any],
        *,
        x1: float = 0.0,
        y1: float = 0.0,
        x2: float = 1.0,
        y2: float = 0.0,
        id: Optional[str] = None,
        gradient_units: Optional[str] = None,
        gradient_transform: Optional[str] = None,
    ) -> str:
        gid = self._register_id(id, prefix="lg")
        norm_stops = _normalize_gradient_stops(stops)
        attrs = self._format_attrs(
            {
                "x1": float(x1),
                "y1": float(y1),
                "x2": float(x2),
                "y2": float(y2),
                "gradientUnits": gradient_units,
                "gradientTransform": gradient_transform,
            }
        )
        attrs["id"] = gid
        grad = ET.SubElement(self.defs, "linearGradient", attrs)
        smooth = len(norm_stops) > 1 and all(
            0.0 <= a[0] < b[0] <= 1.0 for a, b in zip(norm_stops, norm_stops[1:])
        )
        for off, col, op in norm_stops:
            if not smooth:
                self._record_hex_if_color(col)
            st: Dict[str, str] = {"offset": _fmt_num(off, 4), "stop-color": col}
            if op < 0.9999:
                st["stop-opacity"] = _fmt_num(op, 4)
            ET.SubElement(grad, "stop", st)
        return f"url(#{gid})"

    def radial_gradient(
        self,
        stops: Sequence[Any],
        *,
        cx: float = 0.35,
        cy: float = 0.30,
        r: float = 0.72,
        fx: Optional[float] = None,
        fy: Optional[float] = None,
        id: Optional[str] = None,
        gradient_units: Optional[str] = None,
        gradient_transform: Optional[str] = None,
    ) -> str:
        gid = self._register_id(id, prefix="rg")
        norm_stops = _normalize_gradient_stops(stops)
        attrs = self._format_attrs(
            {
                "cx": float(cx),
                "cy": float(cy),
                "r": float(r),
                "fx": float(fx) if fx is not None else None,
                "fy": float(fy) if fy is not None else None,
                "gradientUnits": gradient_units,
                "gradientTransform": gradient_transform,
            }
        )
        attrs["id"] = gid
        grad = ET.SubElement(self.defs, "radialGradient", attrs)
        smooth = len(norm_stops) > 1 and all(
            0.0 <= a[0] < b[0] <= 1.0 for a, b in zip(norm_stops, norm_stops[1:])
        )
        for off, col, op in norm_stops:
            if not smooth:
                self._record_hex_if_color(col)
            st: Dict[str, str] = {"offset": _fmt_num(off, 4), "stop-color": col}
            if op < 0.9999:
                st["stop-opacity"] = _fmt_num(op, 4)
            ET.SubElement(grad, "stop", st)
        return f"url(#{gid})"

    # --- 2D Geometry Primitives ---

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        *,
        fill: str = "none",
        stroke: str = "none",
        stroke_width: float = 0.25,
        rx: Optional[float] = None,
        ry: Optional[float] = None,
        opacity: Optional[float] = None,
        fill_opacity: Optional[float] = None,
        stroke_opacity: Optional[float] = None,
        dasharray: Optional[str] = None,
        transform: Optional[str] = None,
        color_role: Optional[str] = None,
        id: Optional[str] = None,
        parent: Optional[ET.Element] = None,
        **attrs: Any,
    ) -> ET.Element:
        kw: Dict[str, Any] = {
            "x": float(x),
            "y": float(y),
            "width": float(w),
            "height": float(h),
            "fill": fill,
            "rx": float(rx) if rx is not None else None,
            "ry": float(ry) if ry is not None else (float(rx) if rx is not None else None),
            "opacity": float(opacity) if opacity is not None else None,
            "fill_opacity": float(fill_opacity) if fill_opacity is not None else None,
            "transform": transform,
            "id": id,
        }
        if stroke != "none":
            kw["stroke"] = stroke
            kw["stroke_width"] = float(stroke_width)
            if stroke_opacity is not None:
                kw["stroke_opacity"] = float(stroke_opacity)
            if dasharray:
                kw["stroke_dasharray"] = dasharray
        kw.update(attrs)
        return self.add("rect", parent=parent, color_role=color_role, **kw)

    def circle(
        self,
        cx: float,
        cy: float,
        r: float,
        *,
        fill: str = "none",
        stroke: str = "none",
        stroke_width: float = 0.25,
        opacity: Optional[float] = None,
        fill_opacity: Optional[float] = None,
        stroke_opacity: Optional[float] = None,
        dasharray: Optional[str] = None,
        transform: Optional[str] = None,
        color_role: Optional[str] = None,
        id: Optional[str] = None,
        parent: Optional[ET.Element] = None,
        **attrs: Any,
    ) -> ET.Element:
        kw: Dict[str, Any] = {
            "cx": float(cx),
            "cy": float(cy),
            "r": float(r),
            "fill": fill,
            "opacity": float(opacity) if opacity is not None else None,
            "fill_opacity": float(fill_opacity) if fill_opacity is not None else None,
            "transform": transform,
            "id": id,
        }
        if stroke != "none":
            kw["stroke"] = stroke
            kw["stroke_width"] = float(stroke_width)
            if stroke_opacity is not None:
                kw["stroke_opacity"] = float(stroke_opacity)
            if dasharray:
                kw["stroke_dasharray"] = dasharray
        kw.update(attrs)
        return self.add("circle", parent=parent, color_role=color_role, **kw)

    def ellipse(
        self,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        *,
        rotate_deg: float = 0.0,
        fill: str = "none",
        stroke: str = "none",
        stroke_width: float = 0.25,
        opacity: Optional[float] = None,
        fill_opacity: Optional[float] = None,
        stroke_opacity: Optional[float] = None,
        dasharray: Optional[str] = None,
        transform: Optional[str] = None,
        color_role: Optional[str] = None,
        id: Optional[str] = None,
        parent: Optional[ET.Element] = None,
        **attrs: Any,
    ) -> ET.Element:
        eff_tf = transform
        if abs(float(rotate_deg)) > 1e-6:
            rot = rotate(rotate_deg, cx, cy)
            eff_tf = compose_transforms(eff_tf, rot)
        kw: Dict[str, Any] = {
            "cx": float(cx),
            "cy": float(cy),
            "rx": float(rx),
            "ry": float(ry),
            "fill": fill,
            "opacity": float(opacity) if opacity is not None else None,
            "fill_opacity": float(fill_opacity) if fill_opacity is not None else None,
            "transform": eff_tf,
            "id": id,
        }
        if stroke != "none":
            kw["stroke"] = stroke
            kw["stroke_width"] = float(stroke_width)
            if stroke_opacity is not None:
                kw["stroke_opacity"] = float(stroke_opacity)
            if dasharray:
                kw["stroke_dasharray"] = dasharray
        kw.update(attrs)
        return self.add("ellipse", parent=parent, color_role=color_role, **kw)

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        stroke: str = "#192E43",
        stroke_width: float = 0.25,
        linecap: str = "round",
        opacity: Optional[float] = None,
        stroke_opacity: Optional[float] = None,
        dasharray: Optional[str] = None,
        transform: Optional[str] = None,
        color_role: Optional[str] = None,
        id: Optional[str] = None,
        parent: Optional[ET.Element] = None,
        **attrs: Any,
    ) -> ET.Element:
        kw: Dict[str, Any] = {
            "x1": float(x1),
            "y1": float(y1),
            "x2": float(x2),
            "y2": float(y2),
            "stroke": stroke,
            "stroke_width": float(stroke_width),
            "stroke_linecap": linecap,
            "opacity": float(opacity) if opacity is not None else None,
            "stroke_opacity": float(stroke_opacity) if stroke_opacity is not None else None,
            "stroke_dasharray": dasharray,
            "transform": transform,
            "id": id,
        }
        kw.update(attrs)
        return self.add("line", parent=parent, color_role=color_role, **kw)

    def polyline(
        self,
        points: Sequence[Tuple[float, float]],
        *,
        stroke: str = "#192E43",
        stroke_width: float = 0.25,
        fill: str = "none",
        linecap: str = "round",
        linejoin: str = "round",
        opacity: Optional[float] = None,
        stroke_opacity: Optional[float] = None,
        dasharray: Optional[str] = None,
        transform: Optional[str] = None,
        color_role: Optional[str] = None,
        id: Optional[str] = None,
        parent: Optional[ET.Element] = None,
        **attrs: Any,
    ) -> ET.Element:
        kw: Dict[str, Any] = {
            "points": _pts_str(points),
            "fill": fill,
            "stroke": stroke,
            "stroke_width": float(stroke_width),
            "stroke_linecap": linecap,
            "stroke_linejoin": linejoin,
            "opacity": float(opacity) if opacity is not None else None,
            "stroke_opacity": float(stroke_opacity) if stroke_opacity is not None else None,
            "stroke_dasharray": dasharray,
            "transform": transform,
            "id": id,
        }
        kw.update(attrs)
        return self.add("polyline", parent=parent, color_role=color_role, **kw)

    def polygon(
        self,
        points: Sequence[Tuple[float, float]],
        *,
        fill: str = "none",
        stroke: str = "none",
        stroke_width: float = 0.25,
        linejoin: str = "round",
        opacity: Optional[float] = None,
        fill_opacity: Optional[float] = None,
        stroke_opacity: Optional[float] = None,
        dasharray: Optional[str] = None,
        transform: Optional[str] = None,
        color_role: Optional[str] = None,
        id: Optional[str] = None,
        parent: Optional[ET.Element] = None,
        **attrs: Any,
    ) -> ET.Element:
        if len(points) < 3:
            raise ValueError("Polygon requires at least 3 points.")
        kw: Dict[str, Any] = {
            "points": _pts_str(points),
            "fill": fill,
            "opacity": float(opacity) if opacity is not None else None,
            "fill_opacity": float(fill_opacity) if fill_opacity is not None else None,
            "transform": transform,
            "id": id,
        }
        if stroke != "none":
            kw["stroke"] = stroke
            kw["stroke_width"] = float(stroke_width)
            kw["stroke_linejoin"] = linejoin
            if stroke_opacity is not None:
                kw["stroke_opacity"] = float(stroke_opacity)
            if dasharray:
                kw["stroke_dasharray"] = dasharray
        kw.update(attrs)
        return self.add("polygon", parent=parent, color_role=color_role, **kw)

    def path(
        self,
        d: str,
        *,
        fill: str = "none",
        stroke: str = "none",
        stroke_width: float = 0.25,
        linecap: str = "round",
        linejoin: str = "round",
        opacity: Optional[float] = None,
        fill_opacity: Optional[float] = None,
        stroke_opacity: Optional[float] = None,
        dasharray: Optional[str] = None,
        transform: Optional[str] = None,
        color_role: Optional[str] = None,
        id: Optional[str] = None,
        parent: Optional[ET.Element] = None,
        **attrs: Any,
    ) -> ET.Element:
        if not isinstance(d, str) or not d.strip():
            raise ValueError("SVG path 'd' attribute must be a non-empty string.")
        kw: Dict[str, Any] = {
            "d": d,
            "fill": fill,
            "opacity": float(opacity) if opacity is not None else None,
            "fill_opacity": float(fill_opacity) if fill_opacity is not None else None,
            "transform": transform,
            "id": id,
        }
        if stroke != "none":
            kw["stroke"] = stroke
            kw["stroke_width"] = float(stroke_width)
            kw["stroke_linecap"] = linecap
            kw["stroke_linejoin"] = linejoin
            if stroke_opacity is not None:
                kw["stroke_opacity"] = float(stroke_opacity)
            if dasharray:
                kw["stroke_dasharray"] = dasharray
        kw.update(attrs)
        return self.add("path", parent=parent, color_role=color_role, **kw)

    # --- Named Anchors ---

    def mark_anchor(
        self,
        name: str,
        x_mm: float,
        y_mm: float,
        visibility: str = "visible",
        *,
        overwrite: bool = False,
    ) -> Tuple[float, float]:
        """Record a named landmark at physical `(x_mm, y_mm)` converted to top-left UV `[0, 1]`."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Anchor name must be a non-empty string.")
        if not overwrite and name in self._anchors:
            raise ValueError(f"Duplicate anchor name {name!r}; pass overwrite=True to replace.")
        if visibility not in VALID_VISIBILITY:
            raise ValueError(f"visibility must be one of {sorted(VALID_VISIBILITY)}, got {visibility!r}")
        xf, yf = float(x_mm), float(y_mm)
        if not (math.isfinite(xf) and math.isfinite(yf)):
            raise ValueError(f"Anchor {name!r} coordinates must be finite, got ({x_mm!r}, {y_mm!r})")

        u = (xf - self.origin_x) / self.width_mm
        v = (yf - self.origin_y) / self.height_mm
        eps = 1e-9
        if not (-eps <= u <= 1.0 + eps and -eps <= v <= 1.0 + eps):
            raise ValueError(
                f"Anchor {name!r} at ({xf}, {yf}) mm lies outside canvas viewBox {self.viewbox}."
            )
        u_clean = round(min(1.0, max(0.0, u)), 6)
        v_clean = round(min(1.0, max(0.0, v)), 6)
        self._anchors[name] = {"uv": [u_clean, v_clean], "visibility": visibility}
        return (u_clean, v_clean)

    # --- Palette Audit & Serialization ---

    def check_palette(self, colors: Optional[Mapping[str, str] | Sequence[str]] = None) -> Dict[str, Any]:
        """Run single-source CVD/contrast palette check via `sci_fig.validation.color_audit`."""
        if colors is not None:
            return audit_palette(colors)
        chromatic = []
        for hx in self._recorded_colors:
            r, g, b = hex_to_rgb(hx)
            if max(r, g, b) - min(r, g, b) > 12:
                chromatic.append(hx)
        return audit_palette(chromatic)

    def to_svg(self) -> str:
        """Render clean, indented UTF-8 SVG text."""
        root_copy = ET.fromstring(ET.tostring(self.root, encoding="unicode"))
        root_copy.set("data-scidrawing-source", "draw2d")
        has_text = any(el.tag.rsplit("}", 1)[-1] == "text" for el in root_copy.iter())
        if not has_text:
            root_copy.set("data-scidrawing-text-free", "true")
        else:
            root_copy.attrib.pop("data-scidrawing-text-free", None)
        # Remove empty <defs/> so output stays minimal
        defs_el = root_copy.find("defs")
        if defs_el is not None and len(defs_el) == 0:
            root_copy.remove(defs_el)
        ET.indent(root_copy, space="  ")
        return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root_copy, encoding="unicode") + "\n"

    def save(
        self,
        svg_path: Path | str,
        anchors_path: Optional[Path | str] = None,
        *,
        validate_svg: bool = True,
        check_palette: bool = False,
    ) -> Dict[str, Any]:
        """Write sanitizer-verified SVG and schema-v1 `*.anchors.json` sidecar with exact SHA-256.

        Returns metadata including `"svg_path"`, `"svg_sha256"`, `"anchors_path"`, `"anchor_count"`,
        `"viewbox"`, plus `"anchors"` (dict of written anchors) whenever the sidecar is written.
        """
        svg_p = Path(svg_path)
        svg_p.parent.mkdir(parents=True, exist_ok=True)
        svg_text = self.to_svg()

        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{svg_p.stem}.",
            suffix=".svg.tmp",
            dir=str(svg_p.parent),
        )
        tmp_svg = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(svg_text.encode("utf-8"))
            if validate_svg:
                from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg

                inspect_and_sanitize_external_svg(tmp_svg, "draw2d")
            svg_sha = sha256_file(tmp_svg)
            os.replace(str(tmp_svg), str(svg_p))
        except Exception:
            if tmp_svg.exists():
                try:
                    tmp_svg.unlink()
                except OSError:
                    pass
            raise

        written_anchors: Optional[Path] = None
        target_anchors: Optional[Path] = None
        if anchors_path is not None:
            target_anchors = Path(anchors_path)
        elif self._anchors:
            target_anchors = svg_p.with_suffix(".anchors.json")

        if target_anchors is not None:
            try:
                asset_rel = svg_p.resolve().relative_to(target_anchors.resolve().parent).as_posix()
            except ValueError:
                asset_rel = svg_p.name
            payload = build_anchors_payload(
                asset=asset_rel,
                asset_sha256=svg_sha,
                viewbox=self.viewbox,
                anchors=self._anchors,
            )
            written_anchors = write_anchors_sidecar(target_anchors, payload)

        result: Dict[str, Any] = {
            "svg_path": str(svg_p),
            "svg_sha256": svg_sha,
            "anchors_path": str(written_anchors) if written_anchors is not None else None,
            "anchor_count": len(self._anchors),
            "viewbox": list(self.viewbox),
        }
        if written_anchors is not None:
            result["anchors"] = self.anchors
        if check_palette:
            result["palette_audit"] = self.check_palette()
        return result


# ---------------------------------------------------------------------------
# Configurable 2.5D Isometric Projection & Domain-Agnostic Geometric Solids
# ---------------------------------------------------------------------------


def _polygon_signed_area(pts: Sequence[Tuple[float, float]]) -> float:
    area2 = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        area2 += x0 * y1 - x1 * y0
    return 0.5 * area2


class IsoProjection:
    """Configurable isometric projector (`angle_deg=30.0` default) with solid geometry primitives.

    Coordinate convention (right-handed 3D -> SVG top-left mm):
      - `+x` projects down-right (`+cos(angle), +sin(angle)`)
      - `+y` projects down-left (`-cos(angle), +sin(angle)`)
      - `+z` projects straight up (`0, -z_scale`)
    """

    def __init__(
        self,
        ox: float = 0.0,
        oy: float = 0.0,
        scale: float = 1.0,
        *,
        angle_deg: float = 30.0,
        z_scale: Optional[float] = None,
        origin: Optional[Tuple[float, float]] = None,
    ) -> None:
        if origin is not None:
            ox, oy = float(origin[0]), float(origin[1])
        ang = float(angle_deg)
        sc = float(scale)
        zsc = sc if z_scale is None else float(z_scale)
        if not (math.isfinite(ang) and 1.0 <= ang <= 85.0):
            raise ValueError(f"angle_deg must be in [1, 85], got {angle_deg!r}")
        if not (math.isfinite(sc) and sc > 0.0 and math.isfinite(zsc) and zsc > 0.0):
            raise ValueError(f"scale and z_scale must be positive finite numbers, got ({scale!r}, {z_scale!r})")

        self.ox = float(ox)
        self.oy = float(oy)
        self.scale = sc
        self.z_scale = zsc
        self.angle_deg = ang
        self._cos = math.cos(math.radians(ang))
        self._sin = math.sin(math.radians(ang))

    def project(self, x: float, y: float, z: float) -> Tuple[float, float]:
        """Project 3D `(x, y, z)` coordinates into 2D SVG `(u_mm, v_mm)`."""
        xf, yf, zf = float(x), float(y), float(z)
        return (
            self.ox + (xf - yf) * self._cos * self.scale,
            self.oy + (xf + yf) * self._sin * self.scale - zf * self.z_scale,
        )

    def project_many(self, points_3d: Sequence[Tuple[float, float, float]]) -> List[Tuple[float, float]]:
        return [self.project(x, y, z) for x, y, z in points_3d]

    @staticmethod
    def depth_key(x: float, y: float, z: float) -> Tuple[float, float]:
        """Painter's-algorithm back-to-front sort key (ascending order draws back before front)."""
        return (float(x) + float(y), float(z))

    @staticmethod
    def _shaded_wall_gradient(canvas: Canvas, base_hex: str) -> str:
        """Create a subtle vertical linear gradient for auto-shaded 2.5D side walls.

        Keeping shaded walls as smooth tonal gradients (like `iso_cylinder`) avoids
        false-positive categorical palette collisions while keeping each solid's lit
        top face flat so inter-solid CVD checks remain strictly enforced.
        """
        return canvas.linear_gradient(
            [
                (0.0, mix_hex(base_hex, "#FFFFFF", 0.06), 1.0),
                (1.0, shade_hex(base_hex, 0.94), 1.0),
            ],
            x1=0.0,
            y1=0.0,
            x2=0.0,
            y2=1.0,
        )

    def iso_box(
        self,
        canvas: Canvas,
        x0: float,
        y0: float,
        z0: float,
        dx: float,
        dy: float,
        dz: float,
        *,
        fill: str = "#2A8FA8",
        top_fill: Optional[str] = None,
        left_fill: Optional[str] = None,
        right_fill: Optional[str] = None,
        stroke: str = "#192E43",
        stroke_width: float = 0.18,
        bevel_color: Optional[str] = "#FFFFFF",
        bevel_opacity: float = 0.45,
        opacity: Optional[float] = None,
        fill_opacity: Optional[float] = None,
        color_role: Optional[str] = None,
        parent: Optional[ET.Element] = None,
    ) -> Dict[str, Tuple[float, float]]:
        """Draw a 3-face shaded isometric rectangular box using `<polygon>` elements only."""
        if dx <= 0 or dy <= 0 or dz <= 0:
            raise ValueError(f"iso_box extents (dx, dy, dz) must be positive, got ({dx}, {dy}, {dz})")
        top_role = _validate_color_role(color_role)
        left_role = top_role if left_fill is not None else (top_role or "shading")
        right_role = top_role if right_fill is not None else (top_role or "shading")
        bevel_role = top_role or "shading"
        is_hex = _HEX_RE.fullmatch(fill) is not None
        auto_top, auto_left, auto_right = iso_face_shades(fill) if is_hex else (fill, fill, fill)
        tf = top_fill or auto_top
        if left_fill is not None:
            lf = left_fill
        elif is_hex:
            lf = self._shaded_wall_gradient(canvas, auto_left)
        else:
            lf = fill
        if right_fill is not None:
            rf = right_fill
        elif is_hex:
            rf = self._shaded_wall_gradient(canvas, auto_right)
        else:
            rf = fill

        x1, y1, z1 = x0 + dx, y0 + dy, z0 + dz
        left_face = self.project_many([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)])
        right_face = self.project_many([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)])
        top_face = self.project_many([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)])

        canvas.polygon(left_face, fill=lf, stroke=stroke, stroke_width=stroke_width, opacity=opacity, fill_opacity=fill_opacity, color_role=left_role, parent=parent)
        canvas.polygon(right_face, fill=rf, stroke=stroke, stroke_width=stroke_width, opacity=opacity, fill_opacity=fill_opacity, color_role=right_role, parent=parent)
        canvas.polygon(top_face, fill=tf, stroke=stroke, stroke_width=stroke_width, opacity=opacity, fill_opacity=fill_opacity, color_role=top_role, parent=parent)

        if bevel_color and bevel_opacity > 0.0:
            canvas.polyline(
                self.project_many([(x0, y1, z1), (x1, y1, z1), (x1, y0, z1)]),
                stroke=bevel_color,
                stroke_width=max(0.12, stroke_width * 1.1),
                opacity=bevel_opacity,
                color_role=bevel_role,
                parent=parent,
            )
            p_top = self.project(x1, y1, z1)
            p_bot = self.project(x1, y1, z0)
            canvas.line(
                p_top[0],
                p_top[1],
                p_bot[0],
                p_bot[1],
                stroke=bevel_color,
                stroke_width=max(0.10, stroke_width * 0.85),
                opacity=bevel_opacity * 0.6,
                color_role=bevel_role,
                parent=parent,
            )

        return {
            "top_center": self.project(x0 + dx * 0.5, y0 + dy * 0.5, z1),
            "bottom_center": self.project(x0 + dx * 0.5, y0 + dy * 0.5, z0),
            "left_center": self.project(x0 + dx * 0.5, y1, z0 + dz * 0.5),
            "right_center": self.project(x1, y0 + dy * 0.5, z0 + dz * 0.5),
            "front_top": self.project(x1, y1, z1),
            "center": self.project(x0 + dx * 0.5, y0 + dy * 0.5, z0 + dz * 0.5),
        }

    def iso_prism(
        self,
        canvas: Canvas,
        footprint_xy: Sequence[Tuple[float, float]],
        z0: float,
        dz: float,
        *,
        fill: str = "#2A8FA8",
        top_fill: Optional[str] = None,
        left_fill: Optional[str] = None,
        right_fill: Optional[str] = None,
        stroke: str = "#192E43",
        stroke_width: float = 0.18,
        opacity: Optional[float] = None,
        fill_opacity: Optional[float] = None,
        color_role: Optional[str] = None,
        parent: Optional[ET.Element] = None,
    ) -> Dict[str, Tuple[float, float]]:
        """Extrude an arbitrary 2D polygon footprint vertically from `z0` to `z0 + dz`."""
        if len(footprint_xy) < 3:
            raise ValueError("iso_prism footprint_xy requires at least 3 vertices.")
        if dz <= 0:
            raise ValueError(f"iso_prism dz must be positive, got {dz!r}")
        top_role = _validate_color_role(color_role)

        pts = [(float(x), float(y)) for x, y in footprint_xy]
        area = _polygon_signed_area(pts)
        if abs(area) <= 1e-12:
            raise ValueError("iso_prism footprint_xy has zero area.")
        if area < 0.0:
            pts = list(reversed(pts))  # Ensure CCW winding so outward normal of (p0->p1) is (dy, -dx)

        is_hex = _HEX_RE.fullmatch(fill) is not None
        auto_top, auto_left, auto_right = iso_face_shades(fill) if is_hex else (fill, fill, fill)
        tf = top_fill or auto_top
        lf = left_fill or auto_left
        rf = right_fill or auto_right
        auto_wall_gradients = left_fill is None and right_fill is None and is_hex
        use_smooth_blend = _HEX_RE.fullmatch(lf) is not None and _HEX_RE.fullmatch(rf) is not None

        z1 = float(z0) + float(dz)
        n = len(pts)
        visible_walls: List[Tuple[float, List[Tuple[float, float]], str, Optional[str]]] = []
        for i in range(n):
            ax, ay = pts[i]
            bx, by = pts[(i + 1) % n]
            ex, ey = bx - ax, by - ay
            edge_len = math.hypot(ex, ey)
            if edge_len <= 1e-12:
                continue
            nx, ny = ey / edge_len, -ex / edge_len  # Outward unit normal in XY
            # Viewer looks from (+1, +1) direction in XY plane
            if nx + ny > 1e-6:
                mx, my = 0.5 * (ax + bx), 0.5 * (ay + by)
                # Blend smoothly from left_fill (normal along +y) to right_fill (normal along +x)
                if use_smooth_blend:
                    blend = max(0.0, min(1.0, 0.5 * (1.0 + (nx - ny) / math.sqrt(2.0))))
                    wall_hex = mix_hex(lf, rf, blend)
                    face_fill = (
                        self._shaded_wall_gradient(canvas, wall_hex)
                        if auto_wall_gradients
                        else wall_hex
                    )
                    face_role = (top_role or "shading") if (left_fill is None and right_fill is None) else top_role
                else:
                    use_left = ny >= nx
                    face_fill = lf if use_left else rf
                    is_auto = (left_fill is None) if use_left else (right_fill is None)
                    face_role = (top_role or "shading") if is_auto else top_role
                quad = self.project_many([(ax, ay, z0), (bx, by, z0), (bx, by, z1), (ax, ay, z1)])
                visible_walls.append((mx + my, quad, face_fill, face_role))

        visible_walls.sort(key=lambda item: item[0])
        for _, quad, face_fill, face_role in visible_walls:
            canvas.polygon(
                quad,
                fill=face_fill,
                stroke=stroke,
                stroke_width=stroke_width,
                opacity=opacity,
                fill_opacity=fill_opacity,
                color_role=face_role,
                parent=parent,
            )

        top_poly = self.project_many([(x, y, z1) for x, y in pts])
        canvas.polygon(
            top_poly,
            fill=tf,
            stroke=stroke,
            stroke_width=stroke_width,
            opacity=opacity,
            fill_opacity=fill_opacity,
            color_role=top_role,
            parent=parent,
        )

        cx = sum(x for x, _ in pts) / float(n)
        cy = sum(y for _, y in pts) / float(n)
        return {
            "top_center": self.project(cx, cy, z1),
            "bottom_center": self.project(cx, cy, z0),
            "center": self.project(cx, cy, z0 + dz * 0.5),
        }

    def iso_cylinder(
        self,
        canvas: Canvas,
        cx: float,
        cy: float,
        z0: float,
        radius: float,
        height: float,
        *,
        segments: int = 36,
        fill: str = "#2A8FA8",
        top_fill: Optional[str] = None,
        side_fill: Optional[str] = None,
        stroke: str = "#192E43",
        stroke_width: float = 0.18,
        opacity: Optional[float] = None,
        fill_opacity: Optional[float] = None,
        color_role: Optional[str] = None,
        parent: Optional[ET.Element] = None,
    ) -> Dict[str, Tuple[float, float]]:
        """Draw a smooth isometric vertical cylinder using `<polygon>` elements only."""
        r = float(radius)
        h = float(height)
        segs = max(12, int(segments))
        if r <= 0 or h <= 0:
            raise ValueError(f"iso_cylinder radius and height must be positive, got ({radius!r}, {height!r})")
        top_role = _validate_color_role(color_role)
        side_role = top_role if side_fill is not None else (top_role or "shading")

        z1 = float(z0) + h
        auto_top, auto_left, auto_right = iso_face_shades(fill) if _HEX_RE.fullmatch(fill) else (fill, fill, fill)
        tf = top_fill or auto_top
        if side_fill is not None:
            sf = side_fill
        elif _HEX_RE.fullmatch(fill):
            sf = canvas.linear_gradient(
                [
                    (0.0, auto_left, 1.0),
                    (0.32, mix_hex(fill, "#FFFFFF", 0.25), 1.0),
                    (0.68, fill, 1.0),
                    (1.0, auto_right, 1.0),
                ],
                x1=0.0,
                y1=0.0,
                x2=1.0,
                y2=0.0,
            )
        else:
            sf = fill

        # Visible front silhouette arc runs from t=-pi/4 (rightmost) through +pi/4 (front) to +3*pi/4 (leftmost)
        half_segs = max(6, segs // 2)
        t_start = -math.pi * 0.25
        t_end = math.pi * 0.75
        front_angles = [t_start + (t_end - t_start) * i / float(half_segs) for i in range(half_segs + 1)]

        bottom_arc = [
            self.project(cx + r * math.cos(t), cy + r * math.sin(t), z0)
            for t in front_angles
        ]
        top_arc_rev = [
            self.project(cx + r * math.cos(t), cy + r * math.sin(t), z1)
            for t in reversed(front_angles)
        ]
        body_poly = bottom_arc + top_arc_rev
        canvas.polygon(
            body_poly,
            fill=sf,
            stroke=stroke,
            stroke_width=stroke_width,
            opacity=opacity,
            fill_opacity=fill_opacity,
            color_role=side_role,
            parent=parent,
        )

        top_ring = [
            self.project(
                cx + r * math.cos(2.0 * math.pi * i / float(segs)),
                cy + r * math.sin(2.0 * math.pi * i / float(segs)),
                z1,
            )
            for i in range(segs)
        ]
        canvas.polygon(
            top_ring,
            fill=tf,
            stroke=stroke,
            stroke_width=stroke_width,
            opacity=opacity,
            fill_opacity=fill_opacity,
            color_role=top_role,
            parent=parent,
        )

        return {
            "top_center": self.project(cx, cy, z1),
            "bottom_center": self.project(cx, cy, z0),
            "center": self.project(cx, cy, z0 + h * 0.5),
            "front_rim": self.project(cx + r * math.cos(math.pi * 0.25), cy + r * math.sin(math.pi * 0.25), z1),
        }


__all__ = [
    "Canvas",
    "IsoProjection",
    "VALID_COLOR_ROLES",
    "audit_palette",
    "compose_transforms",
    "hex_to_rgb",
    "iso_face_shades",
    "mix_hex",
    "rgb_to_hex",
    "rotate",
    "scale",
    "shade_hex",
    "skew_x",
    "skew_y",
    "transform_point",
    "transform_points",
    "translate",
]
