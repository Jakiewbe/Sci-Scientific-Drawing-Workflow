"""Publication compliance & deliverable integrity auditor.

Scope contract (L5 static deliverable audit vs headless browser raster QA):
- Verifies journal column width/height ceilings, declared & effective raster PPI, W3C PNG byte-stream
  integrity (CRC32 + IEND) + Pillow decode on embedded SVG/PPTX PNGs, CSS Cascade `!important` &
  W3C CSS Values 4 font-size floor, required SVG semantic layer structure & basic paint/geometry checks,
  native PPTX editable text, and shared project `assets/` boundary hygiene.
- Full pixel-level rendering visibility (complex CSS clip-path/mask/blend modes, off-canvas occlusion)
  is checked by visual inspection of headless Chromium SVG rasterization + PowerPoint COM export previews.
"""
from __future__ import annotations

import base64
import io
import math
import re
from pathlib import Path
import hashlib
from typing import Any, Dict, Iterator, List, Optional, Tuple
from xml.etree import ElementTree as ET

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from sci_fig.backends.external_svg import (
    _is_el_display_none,
    classify_svg_script_tspan,
    parse_inline_style,
    split_css_declarations,
    sync_invisible_tspan_layout,
)
from sci_fig.compositor.chem_text import ALLOWED_FONT_FAMILIES, CJK_FONT_FAMILIES, effective_line_spacing, strip_rich_markup
from sci_fig.compositor.chrome import resolve_node_style
from sci_fig.compositor.layout_guard import estimate_text_bbox_mm, measure_text_width_mm, outside_canvas
from sci_fig.validation.render_audit import resolve_project_assets_dir, validate_png_bytes

# Publisher figure dimension limits (mm):
# - Nature Portfolio: 89 mm (single) / 183 mm (double), max height 170 mm, >=300 DPI, min 5 pt
#   Source: https://research-figure-guide.nature.com/figures/building-and-exporting-figure-panels/
# - ACS (e.g. ACS Sustainable Chem. Eng.): 240 pt (~84.67 mm) single / 300-504 pt (105.8-177.8 mm) double,
#   max height 660 pt (~232.83 mm) including caption, >=300 DPI
#   Source: https://researcher-resources.acs.org/publish/author_guidelines?coden=ascecg
# - Science / IEEE: typical journal column ceilings (verify exact target journal author instructions)
JOURNAL_PRESETS: Dict[str, Dict[str, Any]] = {
    "nature_single": {"max_width_mm": 89.0, "max_height_mm": 170.0, "min_dpi": 300, "min_font_pt": 5.0, "rec_font_pt": 7.0},
    "nature_double": {"max_width_mm": 183.0, "max_height_mm": 170.0, "min_dpi": 300, "min_font_pt": 5.0, "rec_font_pt": 7.0},
    "acs_single": {"max_width_mm": 84.67, "max_height_mm": 232.83, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "acs_double": {"max_width_mm": 177.8, "max_height_mm": 232.83, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "science_single": {"max_width_mm": 55.0, "max_height_mm": 230.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "science_double": {"max_width_mm": 175.0, "max_height_mm": 230.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "ieee_single": {"max_width_mm": 88.9, "max_height_mm": 240.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 8.0},
    "ieee_double": {"max_width_mm": 181.9, "max_height_mm": 240.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 8.0},
    "custom": {"max_width_mm": 210.0, "max_height_mm": 297.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
}

_SCIFIGURE_CATALOG_PATH = Path(__file__).resolve().parent / "scifigure_catalog.json"


def scifigure_catalog_summary() -> Dict[str, Any]:
    """Return metadata for the bundled 253-journal SciFigureAtlas SSOT catalog."""
    if not _SCIFIGURE_CATALOG_PATH.is_file():
        return {"available": False, "total_journals": 0, "total_publishers": 0}
    try:
        from sci_fig.validation.scifigure_registry import load_catalog

        cat = load_catalog(_SCIFIGURE_CATALOG_PATH)
        return {
            "available": True,
            "total_journals": int(cat.get("total_journals", 0)),
            "total_publishers": int(cat.get("total_publishers", 0)),
            "verified_date": str(cat.get("verified_date", "")),
        }
    except Exception:
        return {"available": False, "total_journals": 0, "total_publishers": 0}


def resolve_journal_preset(journal_preset: str) -> Dict[str, Any]:
    """Resolve a built-in `JOURNAL_PRESETS` key OR any of the 253 SciFigureAtlas journals.

    Built-in keys in `JOURNAL_PRESETS` always take precedence for 100% backward compatibility.
    Other journal names, abbreviations, aliases, or column-suffixed strings (e.g. `'cell_single'`,
    `'jacs_double'`, `'am_single'`, `'science_2col'`, `'cvpr_double'`, `'nsr_single'`) resolve
    deterministically from `sci_fig/validation/scifigure_catalog.json`.
    """
    if not isinstance(journal_preset, str) or re.search(r"[\x00-\x1f\x7f-\x9f]", journal_preset):
        raise ValueError(f"Invalid journal_preset {journal_preset!r}: control characters are not allowed")
    key = journal_preset.strip()
    if key in JOURNAL_PRESETS:
        return dict(JOURNAL_PRESETS[key])
    low = key.lower()
    if low in JOURNAL_PRESETS:
        return dict(JOURNAL_PRESETS[low])
    if key and _SCIFIGURE_CATALOG_PATH.is_file():
        from sci_fig.validation.scifigure_registry import resolve_journal, to_scidrawing_preset

        resolved = resolve_journal(journal_preset, catalog_path=_SCIFIGURE_CATALOG_PATH)
        if resolved is not None:
            return to_scidrawing_preset(resolved)
    raise ValueError(
        f"Unknown journal_preset '{journal_preset}'; choose from {sorted(JOURNAL_PRESETS)} "
        "or any of 253 SciFigureAtlas journals (e.g. 'cell_single', 'jacs_double', 'am_single', 'science_2col')"
    )


def canonicalize_journal_preset(journal_preset: str, *, allow_canvas: bool = False) -> str:
    """Return canonical preset string for built-in, canvas, or SciFigureAtlas journal presets; raises ValueError if invalid."""
    if not isinstance(journal_preset, str) or re.search(r"[\x00-\x1f\x7f-\x9f]", journal_preset):
        raise ValueError(f"Invalid journal preset {journal_preset!r}: control characters are not allowed")
    key = journal_preset.strip()
    if not key:
        raise ValueError("Empty journal preset")
    if key in JOURNAL_PRESETS:
        return key
    low = key.lower()
    if low in JOURNAL_PRESETS:
        return low
    if allow_canvas:
        from sci_fig.flow_specs import CANVAS_PRESETS

        if key in CANVAS_PRESETS:
            return key
        if low in CANVAS_PRESETS:
            return low
    # Validate via SciFigureAtlas SSOT catalog (pass raw input so control-char guard stays consistent)
    resolve_journal_preset(journal_preset)
    return key


def is_valid_journal_preset(journal_preset: str, *, allow_canvas: bool = False) -> bool:
    """Return True when `journal_preset` is a valid built-in preset, SciFigureAtlas journal, or (optionally) canvas preset."""
    try:
        canonicalize_journal_preset(journal_preset, allow_canvas=allow_canvas)
        return True
    except ValueError:
        return False

_REQUIRED_SVG_LAYERS = ("layer_panels", "layer_3d_or_2d_assets", "layer_badges", "layer_labels")
_VISIBLE_GRAPHIC_TAGS = {"rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "image"}
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_TRANSFORM_RE = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")
_NUM_RE = r"(?:\d+(?:\.\d*)?|\.\d+)"
_SIGNED_NUM_RE = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
_CSS_IMPORTANT_RE = re.compile(r"\s*!\s*important\s*$", re.IGNORECASE)
_SVG_INITIAL_FONT_USER = 16.0  # CSS/SVG initial `medium` font size (16px == 16 user units)


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


_split_css_declarations = split_css_declarations
_parse_inline_style = parse_inline_style


def _get_svg_prop(el: ET.Element, name: str) -> Optional[str]:
    """Read SVG presentation property with CSS inline style taking precedence over XML attribute."""
    st = _parse_inline_style(el.get("style"))
    if name in st:
        return st[name]
    raw = el.get(name)
    return _CSS_IMPORTANT_RE.sub("", raw).strip() if raw is not None else None


def _parse_opacity(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    s = raw.strip()
    if s.endswith("%"):
        try:
            return float(s[:-1].strip()) / 100.0
        except ValueError:
            return None
    try:
        return float(s)
    except ValueError:
        return None


def _is_svg_element_hidden(el: ET.Element) -> bool:
    disp = (_get_svg_prop(el, "display") or "").strip().lower()
    if disp == "none":
        return True
    vis = (_get_svg_prop(el, "visibility") or "").strip().lower()
    if vis in ("hidden", "collapse"):
        return True
    op = _parse_opacity(_get_svg_prop(el, "opacity"))
    if op is not None and op <= 1e-6:
        return True
    return False


def _resolve_paint_prop(raw: Optional[str], inherited: str) -> str:
    if raw is None:
        return inherited
    v = raw.strip().lower()
    return inherited if (not v or v == "inherit") else v


def _is_svg_painted(
    el: ET.Element,
    inherited_fill: str,
    inherited_stroke: str,
    inherited_stroke_width: float,
    inherited_fill_opacity: float,
    inherited_stroke_opacity: float,
    vb_diag_ref: float,
) -> Tuple[bool, bool, str, str, float, float, float]:
    """Resolve inherited SVG paint state (honoring `inherit` and `%` stroke-width).

    Returns `(has_fill, has_stroke, fill, stroke, sw, fop, sop)`.
    """
    fill = _resolve_paint_prop(_get_svg_prop(el, "fill"), inherited_fill)
    stroke = _resolve_paint_prop(_get_svg_prop(el, "stroke"), inherited_stroke)

    fop_s = _get_svg_prop(el, "fill-opacity")
    fop = inherited_fill_opacity if (fop_s is None or fop_s.lower() == "inherit") else (_parse_opacity(fop_s) if _parse_opacity(fop_s) is not None else inherited_fill_opacity)
    sop_s = _get_svg_prop(el, "stroke-opacity")
    sop = inherited_stroke_opacity if (sop_s is None or sop_s.lower() == "inherit") else (_parse_opacity(sop_s) if _parse_opacity(sop_s) is not None else inherited_stroke_opacity)

    sw_s = _get_svg_prop(el, "stroke-width")
    if sw_s is None or sw_s.lower() == "inherit":
        sw = inherited_stroke_width
    else:
        parsed_sw = _parse_svg_user_length(sw_s, pct_ref=vb_diag_ref)
        sw = parsed_sw if parsed_sw is not None else inherited_stroke_width

    has_fill = (fill not in ("none", "transparent")) and (fop > 1e-6)
    has_stroke = (stroke not in ("none", "transparent")) and (sop > 1e-6) and (sw > 1e-6)
    return has_fill, has_stroke, fill, stroke, sw, fop, sop


def _mat2_mul(m1: Tuple[float, float, float, float], m2: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
    """Multiply two 2x2 linear matrices stored as (a, b, c, d) = [[a, c], [b, d]]."""
    a1, b1, c1, d1 = m1
    a2, b2, c2, d2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
    )


def _parse_svg_transform_mat2(transform_str: Optional[str]) -> Tuple[float, float, float, float]:
    """Parse SVG transform list into a 2x2 linear matrix (a, b, c, d) = [[a, c], [b, d]]."""
    m = (1.0, 0.0, 0.0, 1.0)
    if not transform_str:
        return m
    for fn, args_str in _TRANSFORM_RE.findall(transform_str):
        nums = [float(x) for x in re.findall(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", args_str)]
        fn_l = fn.lower()
        if fn_l == "matrix" and len(nums) >= 6:
            m = _mat2_mul(m, (nums[0], nums[1], nums[2], nums[3]))
        elif fn_l == "scale" and len(nums) >= 1:
            sx = nums[0]
            sy = nums[1] if len(nums) >= 2 else sx
            m = _mat2_mul(m, (sx, 0.0, 0.0, sy))
        elif fn_l == "rotate" and len(nums) >= 1:
            rad = math.radians(nums[0])
            ca, sa = math.cos(rad), math.sin(rad)
            m = _mat2_mul(m, (ca, sa, -sa, ca))
        elif fn_l == "skewx" and len(nums) >= 1:
            m = _mat2_mul(m, (1.0, 0.0, math.tan(math.radians(nums[0])), 1.0))
        elif fn_l == "skewy" and len(nums) >= 1:
            m = _mat2_mul(m, (1.0, math.tan(math.radians(nums[0])), 0.0, 1.0))
    return m


def _parse_svg_length_mm(raw: Optional[str]) -> Optional[float]:
    if not raw:
        return None
    m = re.match(rf"^\s*({_NUM_RE})\s*(mm|cm|in|pt|px)?\s*$", raw, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "mm").lower()
    if unit == "mm":
        return val
    if unit == "cm":
        return val * 10.0
    if unit == "in":
        return val * 25.4
    if unit == "pt":
        return val * (25.4 / 72.0)
    if unit == "px":
        return val * (25.4 / 96.0)
    return val


def _parse_svg_user_length(raw: Optional[str], pct_ref: Optional[float] = None, allow_signed: bool = False) -> Optional[float]:
    """Parse an SVG length in local user units (W3C CSS Values 4 + SVG 2; supports `%` and signed coords)."""
    if not raw:
        return None
    s = _CSS_IMPORTANT_RE.sub("", raw).strip()
    if not s:
        return None
    pat = _SIGNED_NUM_RE if allow_signed else _NUM_RE
    m = re.match(rf"^\s*({pat})\s*(px|pt|mm|cm|in|%)?\s*$", s, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit in ("", "px"):
        return val
    if unit == "pt":
        return val * (96.0 / 72.0)
    if unit == "mm":
        return val * (96.0 / 25.4)
    if unit == "cm":
        return val * (960.0 / 25.4)
    if unit == "in":
        return val * 96.0
    if unit == "%":
        return (pct_ref * val / 100.0) if pct_ref is not None else None
    return None


def _parse_svg_coord_user(
    raw: Optional[str],
    pct_ref: Optional[float] = None,
    em_ref: Optional[float] = None,
) -> Optional[float]:
    """Parse an SVG coordinate or offset list (first value) into local user units.

    Resolves `%` against `pct_ref` (viewBox width/height) and `em` against `em_ref` (font size).
    """
    if not raw:
        return None
    s = _CSS_IMPORTANT_RE.sub("", raw).strip()
    if not s:
        return None
    tok = re.split(r"[\s,]+", s)[0]
    m = re.match(rf"^\s*({_SIGNED_NUM_RE})\s*(px|pt|mm|cm|in|%|em)?\s*$", tok, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit in ("", "px"):
        return val
    if unit == "pt":
        return val * (96.0 / 72.0)
    if unit == "mm":
        return val * (96.0 / 25.4)
    if unit == "cm":
        return val * (960.0 / 25.4)
    if unit == "in":
        return val * 96.0
    if unit == "%":
        return (pct_ref * val / 100.0) if pct_ref is not None else None
    if unit == "em":
        return (em_ref * val) if em_ref is not None else None
    return None


def _parse_svg_font_size_user(raw: Optional[str], parent_user: float) -> Optional[float]:
    """Parse SVG/CSS font-size into local SVG user units (resolves `%`/`em` against `parent_user`)."""
    if not raw:
        return None
    s = _CSS_IMPORTANT_RE.sub("", raw).strip()
    if not s or s.lower() == "inherit":
        return None
    m = re.match(rf"^\s*({_NUM_RE})\s*(px|pt|mm|cm|in|%|em)?\s*$", s, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit in ("", "px"):
        return val
    if unit == "pt":
        return val * (96.0 / 72.0)
    if unit == "mm":
        return val * (96.0 / 25.4)
    if unit == "cm":
        return val * (960.0 / 25.4)
    if unit == "in":
        return val * 96.0
    if unit == "%":
        return parent_user * val / 100.0
    if unit == "em":
        return parent_user * val
    return None


def _decode_png_data_uri(href: str) -> Optional[Tuple[int, int]]:
    """Verify full W3C PNG byte stream (signature, CRC32, IEND) AND Pillow decode on an embedded PNG data URI."""
    if not href or not href.startswith("data:image/png;base64,"):
        return None
    try:
        raw = base64.b64decode(href.split(",", 1)[1], validate=False)
        validate_png_bytes(raw)
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
            w, h = im.size
            if w > 0 and h > 0:
                return (int(w), int(h))
    except Exception:
        return None
    return None


def _exact_polygon_filled_area_mm2(
    subpaths_phys: List[List[Tuple[float, float]]],
    fill_rule: str = "nonzero",
) -> float:
    """Compute exact 2D Lebesgue filled area (mm^2) of piecewise-linear SVG subpaths via exact
    horizontal scanline integration over all critical Y levels (vertices + edge intersections).

    Exact for convex, concave, self-intersecting (bowtie), hairpin-backtracking, multi-subpath,
    and tiny-initial-edge polygons under both W3C SVG 2 `nonzero` and `evenodd` fill rules.
    """
    edges: List[Tuple[float, float, float, float]] = []
    ys_set: set[float] = set()
    for pts in subpaths_phys:
        if len(pts) < 2:
            continue
        m = len(pts)
        for k in range(m):
            x1, y1 = pts[k]
            x2, y2 = pts[(k + 1) % m]
            if abs(y2 - y1) > 1e-12:
                edges.append((x1, y1, x2, y2))
                ys_set.add(y1)
                ys_set.add(y2)
    if not edges:
        return 0.0

    # Exact X-interval sweep for all pairwise segment-intersection Y coordinates (no arbitrary edge cap!)
    # Sorting by x_lo makes disjoint subpaths (e.g. hundreds of side-by-side bowties) O(N log N).
    edges_x = sorted(
        ((min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2), x1, y1, x2, y2) for (x1, y1, x2, y2) in edges),
        key=lambda e: e[0],
    )
    ne = len(edges_x)
    for i in range(ne):
        _, x1_hi, y1_lo, y1_hi, x1, y1, x2, y2 = edges_x[i]
        dx1, dy1 = x2 - x1, y2 - y1
        for j in range(i + 1, ne):
            x2_lo, _, y2_lo, y2_hi, x3, y3, x4, y4 = edges_x[j]
            if x2_lo > x1_hi:
                break
            if y2_hi < y1_lo or y1_hi < y2_lo:
                continue
            dx2, dy2 = x4 - x3, y4 - y3
            denom = dx1 * dy2 - dy1 * dx2
            if abs(denom) <= 1e-15:
                continue
            t = ((x3 - x1) * dy2 - (y3 - y1) * dx2) / denom
            u = ((x3 - x1) * dy1 - (y3 - y1) * dx1) / denom
            if 0.0 < t < 1.0 and 0.0 < u < 1.0:
                ys_set.add(y1 + t * dy1)

    ys = sorted(ys_set)
    even_odd = fill_rule.strip().lower() == "evenodd"
    total_area = 0.0
    for idx in range(len(ys) - 1):
        y_lo, y_hi = ys[idx], ys[idx + 1]
        dy = y_hi - y_lo
        if dy <= 1e-12:
            continue
        ym = 0.5 * (y_lo + y_hi)
        hits: List[Tuple[float, int]] = []
        for x1, y1, x2, y2 in edges:
            if (y1 <= ym < y2) or (y2 <= ym < y1):
                xh = x1 + (ym - y1) * (x2 - x1) / (y2 - y1)
                hits.append((xh, 1 if y2 > y1 else -1))
        if len(hits) < 2:
            continue
        hits.sort(key=lambda h: h[0])
        winding = 0
        for k in range(len(hits) - 1):
            winding += hits[k][1]
            dx = hits[k + 1][0] - hits[k][0]
            if dx > 1e-12:
                inside = (winding % 2 != 0) if even_odd else (winding != 0)
                if inside:
                    total_area += dx * dy
    return total_area


def _path_has_implicit_lineto(
    d: str,
    has_fill: bool,
    has_stroke: bool,
    linecap: str,
    fill_rule: str,
    mat_mm: Tuple[float, float, float, float],
) -> bool:
    """Per W3C SVG 2 §9.3.3 + Painting/Linecap specs, parse each M/m subpath independently in physical mm:
    - Filled visibility uses exact scanline 2D area (`_exact_polygon_filled_area_mm2 > 1e-6` mm^2).
    - Stroked visibility requires either a non-zero physical segment OR a zero-length segment with round/square cap.
    """
    tokens = re.findall(r"[A-Za-z]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", d)
    subpaths: List[List[Tuple[float, float]]] = []
    cur_pts: List[Tuple[float, float]] = []
    cmd = ""
    i = 0
    cur_x, cur_y = 0.0, 0.0
    while i < len(tokens):
        tok = tokens[i]
        if tok.isalpha():
            cmd = tok
            if cmd in ("Z", "z"):
                # Per W3C SVG 2 §9.3.4, closepath resets current point to the start of the current subpath
                if cur_pts:
                    cur_x, cur_y = cur_pts[0]
                    subpaths.append(cur_pts)
                    cur_pts = []
            elif cmd in ("M", "m") and cur_pts:
                subpaths.append(cur_pts)
                cur_pts = []
            i += 1
            continue
        if cmd in ("M", "m"):
            if i + 1 >= len(tokens) or tokens[i + 1].isalpha():
                break
            x, y = float(tokens[i]), float(tokens[i + 1])
            i += 2
            if cmd == "M":
                cur_x, cur_y = x, y
                cmd = "L"
            else:
                cur_x, cur_y = cur_x + x, cur_y + y
                cmd = "l"
            cur_pts = [(cur_x, cur_y)]
        elif cmd == "L":
            if i + 1 >= len(tokens) or tokens[i + 1].isalpha():
                break
            nx, ny = float(tokens[i]), float(tokens[i + 1])
            i += 2
            cur_x, cur_y = nx, ny
            cur_pts.append((cur_x, cur_y))
        elif cmd == "l":
            if i + 1 >= len(tokens) or tokens[i + 1].isalpha():
                break
            dx, dy = float(tokens[i]), float(tokens[i + 1])
            i += 2
            cur_x, cur_y = cur_x + dx, cur_y + dy
            cur_pts.append((cur_x, cur_y))
        else:
            i += 1
    if cur_pts:
        subpaths.append(cur_pts)

    ma, mb, mc, md = mat_mm
    subpaths_phys: List[List[Tuple[float, float]]] = []
    for pts in subpaths:
        if len(pts) < 2:
            continue
        phys = [(x * ma + y * mc, x * mb + y * md) for x, y in pts]
        subpaths_phys.append(phys)
        if has_stroke:
            has_nonzero_seg = any(
                math.hypot(phys[k + 1][0] - phys[k][0], phys[k + 1][1] - phys[k][1]) > 1e-6
                for k in range(len(phys) - 1)
            )
            if has_nonzero_seg or linecap in ("round", "square"):
                return True

    if has_fill and subpaths_phys:
        return _exact_polygon_filled_area_mm2(subpaths_phys, fill_rule=fill_rule) > 1e-6
    return False


def _is_svg_primitive_visible(
    el: ET.Element,
    tag: str,
    has_fill: bool,
    has_stroke: bool,
    linecap: str,
    fill_rule: str,
    mat_mm: Tuple[float, float, float, float],
    vb_w: float,
    vb_h: float,
    vb_diag: float,
) -> bool:
    """Confirm a graphic primitive has non-degenerate geometry and valid paint (handles `%` & signed coords)."""
    if tag == "line":
        if not has_stroke:
            return False
        x1 = _parse_svg_user_length(el.get("x1"), pct_ref=vb_w, allow_signed=True) or 0.0
        y1 = _parse_svg_user_length(el.get("y1"), pct_ref=vb_h, allow_signed=True) or 0.0
        x2 = _parse_svg_user_length(el.get("x2"), pct_ref=vb_w, allow_signed=True) or 0.0
        y2 = _parse_svg_user_length(el.get("y2"), pct_ref=vb_h, allow_signed=True) or 0.0
        return math.hypot(x2 - x1, y2 - y1) > 1e-6

    if not (has_fill or has_stroke):
        return False

    if tag == "rect":
        w = _parse_svg_user_length(el.get("width"), pct_ref=vb_w)
        h = _parse_svg_user_length(el.get("height"), pct_ref=vb_h)
        return (w is not None and w > 1e-6) and (h is not None and h > 1e-6)
    if tag == "circle":
        r = _parse_svg_user_length(el.get("r"), pct_ref=vb_diag)
        return r is not None and r > 1e-6
    if tag == "ellipse":
        rx = _parse_svg_user_length(el.get("rx"), pct_ref=vb_w)
        ry = _parse_svg_user_length(el.get("ry"), pct_ref=vb_h)
        return (rx is not None and rx > 1e-6) and (ry is not None and ry > 1e-6)
    if tag == "path":
        d = (el.get("d") or "").strip()
        if not d:
            return False
        # Explicit drawing segment commands (L/H/V/C/S/Q/T/A)
        if re.search(r"[LHVCQSTAlhvcqsta]", d) and re.search(r"\d", d):
            return True
        # Per W3C SVG 2 §9.3.3, subsequent coordinate pairs after M/m are implicit lineto commands
        if re.search(r"[Mm]", d):
            return _path_has_implicit_lineto(d, has_fill, has_stroke, linecap, fill_rule, mat_mm)
        return False
    if tag in ("polygon", "polyline"):
        nums = [float(x) for x in re.findall(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", el.get("points") or "")]
        pts = {(round(nums[i], 6), round(nums[i + 1], 6)) for i in range(0, len(nums) - 1, 2)}
        return len(pts) >= 2
    return True


def _walk_svg_text_nodes(
    el: ET.Element,
    parent_user: float,
    in_sub_super: bool,
    mm_per_user_unit: float,
    paint_state: Tuple[str, str, float, float, float],
    vb_diag: float,
    collected_pts: List[float],
    visible_chunks: List[str],
    inherited_font_family: Optional[str] = None,
    collected_families: Optional[List[str]] = None,
    vb_h: Optional[float] = None,
    dy_state: Optional[Dict[str, Any]] = None,
    following_siblings: List[ET.Element] | Tuple[ET.Element, ...] = (),
    sibling_start_idx: int = 0,
) -> None:
    """Recursively traverse `<text>` and nested `<tspan>` children respecting visibility, paint, and CSS cascade."""
    if _is_el_display_none(el):
        return
    tag = _local_tag(el.tag)
    if _is_svg_element_hidden(el):
        if tag == "tspan" and dy_state is not None:
            sync_invisible_tspan_layout(el, parent_user, vb_h=vb_h, dy_state=dy_state)
        return
    has_fill, has_stroke, fill, stroke, sw, fop, sop = _is_svg_painted(el, *paint_state, vb_diag)
    painted = has_fill or has_stroke
    next_paint = (fill, stroke, sw, fop, sop)
    bs = (_get_svg_prop(el, "baseline-shift") or "").strip().lower()
    own_user = _parse_svg_font_size_user(_get_svg_prop(el, "font-size"), parent_user)
    eff_user = own_user if own_user is not None else parent_user
    if tag == "text":
        child_dy_state: Optional[Dict[str, Any]] = {"cur_dy": 0.0}
    elif tag == "tspan":
        child_dy_state = dy_state if dy_state is not None else {"cur_dy": 0.0}
    else:
        child_dy_state = dy_state
    is_sub = classify_svg_script_tspan(
        tag,
        el,
        parent_user,
        eff_user,
        vb_h=vb_h,
        dy_state=child_dy_state,
        in_script=in_sub_super,
        baseline_shift=bs,
        allow_trusted_data_script=False,
        following_siblings=following_siblings,
        sibling_start_idx=sibling_start_idx,
    )
    eff_pt = eff_user * mm_per_user_unit * (72.0 / 25.4)
    own_ff = _get_svg_prop(el, "font-family")
    eff_ff = own_ff.strip() if (own_ff and own_ff.strip()) else inherited_font_family

    if painted and (el.text or "").strip():
        visible_chunks.append(el.text.strip())
        if collected_families is not None:
            collected_families.append(eff_ff or "")
        if not is_sub:
            collected_pts.append(eff_pt)

    children = list(el)
    for idx, child in enumerate(children):
        ctag = _local_tag(child.tag)
        if ctag == "tspan":
            _walk_svg_text_nodes(
                child,
                eff_user,
                is_sub,
                mm_per_user_unit,
                next_paint,
                vb_diag,
                collected_pts,
                visible_chunks,
                inherited_font_family=eff_ff,
                collected_families=collected_families,
                vb_h=vb_h,
                dy_state=child_dy_state,
                following_siblings=children,
                sibling_start_idx=idx + 1,
            )
        if painted and (child.tail or "").strip():
            visible_chunks.append(child.tail.strip())
            if collected_families is not None:
                collected_families.append(eff_ff or "")
            if not is_sub:
                collected_pts.append(eff_pt)


def _split_latin_and_cjk_family(
    raw_ff: Optional[str],
    inherited_latin: str,
    inherited_cjk: Optional[str],
) -> Tuple[str, Optional[str]]:
    if not raw_ff or not raw_ff.strip():
        return inherited_latin, inherited_cjk
    parts = [p.strip().strip("'\"") for p in raw_ff.split(",") if p.strip()]
    latin = inherited_latin
    cjk = inherited_cjk
    for p in parts:
        if p in CJK_FONT_FAMILIES:
            cjk = p
        elif p in ALLOWED_FONT_FAMILIES:
            latin = p
    return latin, cjk


def _estimate_svg_text_canvas_bbox(
    el: ET.Element,
    vb_x: float,
    vb_y: float,
    vb_w: float,
    vb_h: float,
    sx_mm: float,
    sy_mm: float,
    loc_font_mm: float,
    text_font_user: float,
    text_ff: str,
    text_cjk_ff: Optional[str],
    fallback_chunks: List[str],
) -> Tuple[str, Optional[Tuple[float, float, float, float]]]:
    """Resolve per-line SVG `<text>` / `<tspan>` coordinates (`x`, `y`, `dx`, `dy`, `%`, `em`)
    and compute the union bounding box in physical mm."""
    first_sp = next((ch for ch in el if _local_tag(ch.tag) == "tspan" and not _is_el_display_none(ch)), None)
    x_raw = el.get("x") if el.get("x") is not None else (first_sp.get("x") if first_sp is not None else None)
    y_raw = el.get("y") if el.get("y") is not None else (first_sp.get("y") if first_sp is not None else None)
    base_x_u = _parse_svg_coord_user(x_raw, pct_ref=vb_w, em_ref=text_font_user)
    base_y_u = _parse_svg_coord_user(y_raw, pct_ref=vb_h, em_ref=text_font_user)
    if base_x_u is None or base_y_u is None:
        return "", None
    root_dx_u = _parse_svg_coord_user(el.get("dx"), pct_ref=vb_w, em_ref=text_font_user) or 0.0
    root_dy_u = _parse_svg_coord_user(el.get("dy"), pct_ref=vb_h, em_ref=text_font_user) or 0.0
    base_x_u += root_dx_u
    base_y_u += root_dy_u

    root_anchor = (_get_svg_prop(el, "text-anchor") or "start").strip().lower()
    root_latin, root_cjk = _split_latin_and_cjk_family(text_ff, "Arial", text_cjk_ff)
    root_weight = (_get_svg_prop(el, "font-weight") or "").strip().lower()
    root_bold = root_weight in ("bold", "700", "800", "900")

    lines: List[Dict[str, Any]] = []
    cur_line: Optional[Dict[str, Any]] = None
    cur_x_u = base_x_u
    cur_y_u = base_y_u
    cur_script_dy_u = 0.0
    pending_dx_u = 0.0

    def _new_line(x_u: float, y_u: float, fs_u: float, anchor: str, latin: str, cjk: Optional[str], bold: bool) -> Dict[str, Any]:
        ln = {
            "x_u": x_u,
            "y_u": y_u,
            "chunks": [],
            "segments": [],
            "font_user": fs_u,
            "anchor": anchor,
            "latin_ff": latin,
            "cjk_ff": cjk,
            "bold": bold,
        }
        lines.append(ln)
        return ln

    def _append_chunk(
        txt: Optional[str],
        fs_u: float,
        anchor: str,
        latin: str,
        cjk: Optional[str],
        bold: bool,
        dy_u: float = 0.0,
        visible: bool = True,
    ) -> None:
        nonlocal cur_line, pending_dx_u
        if not txt:
            return
        if txt.strip():
            piece = txt.strip("\r\n")
        elif "\n" not in txt and "\r" not in txt and cur_line is not None and cur_line["segments"]:
            piece = txt
        else:
            return
        if cur_line is None:
            cur_line = _new_line(cur_x_u, cur_y_u, fs_u, anchor, latin, cjk, bold)
        dx_u = pending_dx_u
        pending_dx_u = 0.0
        if visible:
            cur_line["chunks"].append(piece)
        cur_line["segments"].append((piece, fs_u, dx_u, dy_u, latin, cjk, bold, visible))

    def _line_width_mm(ln: Optional[Dict[str, Any]]) -> float:
        if ln is None or not ln["segments"]:
            return 0.0
        total_mm = 0.0
        for piece, seg_fs_u, seg_dx_u, _seg_dy_u, seg_latin, seg_cjk, seg_bold, _seg_vis in ln["segments"]:
            if not piece:
                continue
            total_mm += seg_dx_u * sx_mm + measure_text_width_mm(
                piece,
                seg_fs_u * loc_font_mm / 0.3528,
                font_family=seg_latin,
                bold=seg_bold,
                cjk_font_family=seg_cjk,
            )
        return total_mm

    def _line_uniform_style(ln: Dict[str, Any]) -> Optional[Tuple[float, float, str, Optional[str], bool]]:
        segs = ln.get("segments") or []
        if not segs:
            return None
        _, fs0, dx0, dy0, lat0, cjk0, b0, vis0 = segs[0]
        if not vis0 or abs(dx0) > 1e-6:
            return None
        if any(
            (not vis) or abs(dx) > 1e-6 or abs(fs - fs0) > 1e-3 or abs(dy - dy0) > 1e-3
            or lat != lat0 or cjk != cjk0 or b != b0
            for _, fs, dx, dy, lat, cjk, b, vis in segs[1:]
        ):
            return None
        return (fs0, dy0, lat0, cjk0, b0)

    def _line_bbox_mm(ln: Dict[str, Any], txt: str) -> Tuple[float, float, float, float]:
        x_mm = (ln["x_u"] - vb_x) * sx_mm
        y_mm = (ln["y_u"] - vb_y) * sy_mm
        segs = ln.get("segments") or []
        if not segs:
            return estimate_text_bbox_mm(
                x_mm,
                y_mm,
                txt,
                ln["font_user"] * loc_font_mm / 0.3528,
                anchor=ln["anchor"],
                font_family=ln["latin_ff"],
                bold=ln["bold"],
                cjk_font_family=ln["cjk_ff"],
            )
        uniform = _line_uniform_style(ln)
        if uniform is not None:
            u_fs, u_dy, u_lat, u_cjk, u_bold = uniform
            return estimate_text_bbox_mm(
                x_mm,
                y_mm + u_dy * sy_mm,
                txt,
                u_fs * loc_font_mm / 0.3528,
                anchor=ln["anchor"],
                font_family=u_lat,
                bold=u_bold,
                cjk_font_family=u_cjk,
            )
        total_mm = _line_width_mm(ln)
        anc = ln["anchor"]
        if anc == "middle":
            chunk_x0 = x_mm - 0.5 * total_mm
        elif anc == "end":
            chunk_x0 = x_mm - total_mm
        else:
            chunk_x0 = x_mm
        cursor_x = chunk_x0
        x0_min = float("inf")
        y0_min = float("inf")
        x1_max = float("-inf")
        y1_max = float("-inf")
        for piece, seg_fs_u, seg_dx_u, seg_dy_u, seg_latin, seg_cjk, seg_bold, seg_vis in segs:
            if not piece:
                continue
            cursor_x += seg_dx_u * sx_mm
            seg_pt = seg_fs_u * loc_font_mm / 0.3528
            seg_w = measure_text_width_mm(
                piece,
                seg_pt,
                font_family=seg_latin,
                bold=seg_bold,
                cjk_font_family=seg_cjk,
            )
            if seg_vis and piece.strip():
                sb = estimate_text_bbox_mm(
                    cursor_x,
                    y_mm + seg_dy_u * sy_mm,
                    piece,
                    seg_pt,
                    anchor="start",
                    font_family=seg_latin,
                    bold=seg_bold,
                    cjk_font_family=seg_cjk,
                )
                x0_min = min(x0_min, sb[0])
                y0_min = min(y0_min, sb[1])
                x1_max = max(x1_max, sb[2])
                y1_max = max(y1_max, sb[3])
            cursor_x += seg_w
        if not math.isfinite(y0_min):
            _, fs0, _dx0, dy0, lat0, cjk0, b0, _vis0 = segs[0]
            return estimate_text_bbox_mm(
                x_mm,
                y_mm + dy0 * sy_mm,
                txt,
                fs0 * loc_font_mm / 0.3528,
                anchor=anc,
                font_family=lat0,
                bold=b0,
                cjk_font_family=cjk0,
            )
        return (x0_min, y0_min, x1_max, y1_max)

    def _approx_line_width_u(ln: Optional[Dict[str, Any]]) -> float:
        if ln is None or not ln["segments"] or sx_mm <= 1e-6:
            return 0.0
        if not any(seg[0].strip() for seg in ln["segments"]):
            return 0.0
        return _line_width_mm(ln) / sx_mm

    def _line_end_x_u(x_u: float, ln: Optional[Dict[str, Any]], fallback_anchor: str) -> float:
        prev_w = _approx_line_width_u(ln)
        if prev_w <= 0.0:
            return x_u
        prev_anchor = ln["anchor"] if ln is not None else fallback_anchor
        if prev_anchor == "start":
            return x_u + prev_w
        if prev_anchor == "middle":
            return x_u + 0.5 * prev_w
        return x_u

    if el.text:
        _append_chunk(el.text, text_font_user, root_anchor, root_latin, root_cjk, root_bold, visible=True)

    def _walk_spans(
        parent: ET.Element,
        p_fs: float,
        p_anchor: str,
        p_latin: str,
        p_cjk: Optional[str],
        p_bold: bool,
        p_visible: bool = True,
    ) -> None:
        nonlocal cur_line, cur_x_u, cur_y_u, cur_script_dy_u, pending_dx_u
        for ch in parent:
            if _local_tag(ch.tag) == "tspan" and not _is_el_display_none(ch):
                sp_visible = p_visible and not _is_svg_element_hidden(ch)
                sp_own_fs = _parse_svg_font_size_user(_get_svg_prop(ch, "font-size"), p_fs)
                sp_fs = sp_own_fs if sp_own_fs is not None else p_fs
                sp_anchor = (_get_svg_prop(ch, "text-anchor") or p_anchor).strip().lower()
                sp_latin, sp_cjk = _split_latin_and_cjk_family(_get_svg_prop(ch, "font-family"), p_latin, p_cjk)
                sp_w = (_get_svg_prop(ch, "font-weight") or "").strip().lower()
                sp_bold = (sp_w in ("bold", "700", "800", "900")) if sp_w else p_bold

                sp_x = _parse_svg_coord_user(ch.get("x"), pct_ref=vb_w, em_ref=sp_fs)
                sp_y = _parse_svg_coord_user(ch.get("y"), pct_ref=vb_h, em_ref=sp_fs)
                sp_dx = _parse_svg_coord_user(ch.get("dx"), pct_ref=vb_w, em_ref=sp_fs)
                sp_dy = _parse_svg_coord_user(ch.get("dy"), pct_ref=vb_h, em_ref=sp_fs)

                ds = (ch.get("data-script") or "").strip().lower()
                bs = (_get_svg_prop(ch, "baseline-shift") or "").strip().lower()
                has_dy = sp_dy is not None and abs(sp_dy) > 1e-6
                small_dy = has_dy and p_fs > 0 and abs(sp_dy) <= 0.65 * p_fs + 1e-6
                is_script_span = (
                    (ds in ("sub", "super") or bs in ("sub", "super"))
                    and sp_fs <= p_fs * 1.001
                    and (not has_dy or small_dy)
                ) or (
                    sp_x is None
                    and sp_y is None
                    and small_dy
                    and sp_fs <= p_fs * 0.85 + 1e-6
                    and abs(cur_script_dy_u + (sp_dy or 0.0)) > 1e-6
                )
                is_baseline_reset = (
                    sp_x is None
                    and sp_y is None
                    and has_dy
                    and abs(cur_script_dy_u) > 1e-6
                    and abs(cur_script_dy_u + (sp_dy or 0.0)) <= max(0.15 * p_fs, 1e-3)
                )
                has_any_text = bool("".join(ch.itertext()))

                # Per SVG 1.1 §10.7.2, only absolute x/y (or a multiline dy line break)
                # starts a new independently-anchored text chunk; relative dx stays in the
                # current text chunk so middle/end anchoring applies to the combined width.
                repositioned = False
                if sp_x is not None or sp_y is not None:
                    repositioned = True
                    if sp_x is not None:
                        nx = sp_x + (sp_dx or 0.0)
                    else:
                        nx = _line_end_x_u(cur_x_u, cur_line, p_anchor) + (sp_dx or 0.0) + pending_dx_u
                    pending_dx_u = 0.0
                    if sp_y is not None:
                        if is_script_span and small_dy:
                            ny = sp_y
                            cur_script_dy_u = sp_dy or 0.0
                        else:
                            ny = sp_y + (sp_dy or 0.0)
                            cur_script_dy_u = 0.0
                    else:
                        if has_dy:
                            ny = cur_y_u + cur_script_dy_u + (sp_dy or 0.0)
                            cur_script_dy_u = 0.0
                        else:
                            ny = cur_y_u
                    cur_x_u, cur_y_u = nx, ny
                elif is_script_span:
                    if has_dy:
                        cur_script_dy_u = round(cur_script_dy_u + (sp_dy or 0.0), 4)
                    if sp_dx is not None and abs(sp_dx) > 1e-6 and has_any_text:
                        pending_dx_u += sp_dx
                elif is_baseline_reset:
                    cur_script_dy_u = 0.0
                    if sp_dx is not None and abs(sp_dx) > 1e-6 and has_any_text:
                        pending_dx_u += sp_dx
                elif has_dy:
                    repositioned = True
                    if sp_anchor == "start":
                        cur_x_u = cur_x_u + _approx_line_width_u(cur_line) + (sp_dx or 0.0) + pending_dx_u
                    elif sp_dx is not None or abs(pending_dx_u) > 1e-6:
                        cur_x_u = cur_x_u + (sp_dx or 0.0) + pending_dx_u
                    pending_dx_u = 0.0
                    cur_y_u = cur_y_u + cur_script_dy_u + (sp_dy or 0.0)
                    cur_script_dy_u = 0.0
                elif sp_dx is not None and abs(sp_dx) > 1e-6 and has_any_text:
                    pending_dx_u += sp_dx

                if repositioned:
                    line_fs = sp_fs
                    if cur_line is not None and cur_line["segments"]:
                        cur_line = _new_line(cur_x_u, cur_y_u, line_fs, sp_anchor, sp_latin, sp_cjk, sp_bold)
                    elif cur_line is not None:
                        cur_line.update(
                            x_u=cur_x_u,
                            y_u=cur_y_u,
                            font_user=line_fs,
                            anchor=sp_anchor,
                            latin_ff=sp_latin,
                            cjk_ff=sp_cjk,
                            bold=sp_bold,
                        )
                    else:
                        cur_line = _new_line(cur_x_u, cur_y_u, line_fs, sp_anchor, sp_latin, sp_cjk, sp_bold)

                if ch.text:
                    _append_chunk(
                        ch.text,
                        sp_fs,
                        sp_anchor,
                        sp_latin,
                        sp_cjk,
                        sp_bold,
                        dy_u=cur_script_dy_u,
                        visible=sp_visible,
                    )
                if len(ch):
                    _walk_spans(ch, sp_fs, sp_anchor, sp_latin, sp_cjk, sp_bold, p_visible=sp_visible)
            if ch.tail:
                _append_chunk(
                    ch.tail,
                    p_fs,
                    p_anchor,
                    p_latin,
                    p_cjk,
                    p_bold,
                    dy_u=cur_script_dy_u,
                    visible=p_visible,
                )

    _walk_spans(el, text_font_user, root_anchor, root_latin, root_cjk, root_bold, p_visible=True)

    visible_lines = [ln for ln in lines if any(seg[7] and seg[0].strip() for seg in ln["segments"])]
    if not visible_lines:
        fallback = "".join(fallback_chunks)
        if not fallback.strip():
            return "", None
        box = estimate_text_bbox_mm(
            (base_x_u - vb_x) * sx_mm,
            (base_y_u - vb_y) * sy_mm,
            fallback,
            text_font_user * loc_font_mm / 0.3528,
            anchor=root_anchor,
            font_family=root_latin,
            bold=root_bold,
            cjk_font_family=root_cjk,
        )
        return fallback, box

    line_texts = ["".join(ln["chunks"]) for ln in visible_lines]
    full_label = "\n".join(line_texts)

    # Fast exact path for single-line or uniformly aligned & spaced multiline blocks
    # (mathematically equivalent to per-line union when line_spacing matches actual dy).
    if len(visible_lines) == 1:
        ln0 = visible_lines[0]
        return full_label, _line_bbox_mm(ln0, line_texts[0])

    ln0 = visible_lines[0]
    uniform_styles = [_line_uniform_style(ln) for ln in visible_lines]
    u0 = uniform_styles[0]
    same_style = (
        u0 is not None
        and abs(u0[1]) <= 1e-6
        and all(
            u is not None
            and abs(u[1]) <= 1e-6
            and abs(ln["x_u"] - ln0["x_u"]) <= 1e-3
            and ln["anchor"] == ln0["anchor"]
            and abs(u[0] - u0[0]) <= 1e-3
            and u[2] == u0[2]
            and u[3] == u0[3]
            and u[4] == u0[4]
            for ln, u in zip(visible_lines[1:], uniform_styles[1:])
        )
    )
    if same_style and u0 is not None:
        dys_mm = [
            (visible_lines[i]["y_u"] - visible_lines[i - 1]["y_u"]) * sy_mm
            for i in range(1, len(visible_lines))
        ]
        fs_mm = u0[0] * loc_font_mm
        if fs_mm > 1e-6 and all(0.8 * fs_mm <= d <= 1.8 * fs_mm for d in dys_mm):
            if max(dys_mm) - min(dys_mm) <= 0.05:
                measured_ls = dys_mm[0] / fs_mm
                if abs(effective_line_spacing(full_label, measured_ls) - measured_ls) <= 1e-4:
                    box = estimate_text_bbox_mm(
                        (ln0["x_u"] - vb_x) * sx_mm,
                        (ln0["y_u"] - vb_y) * sy_mm,
                        full_label,
                        u0[0] * loc_font_mm / 0.3528,
                        anchor=ln0["anchor"],
                        font_family=u0[2],
                        bold=u0[4],
                        cjk_font_family=u0[3],
                        line_spacing=measured_ls,
                    )
                    return full_label, box

    # General per-line bounding box union across actual resolved <tspan> positions
    union_box: Optional[Tuple[float, float, float, float]] = None
    for ln, txt in zip(visible_lines, line_texts):
        b = _line_bbox_mm(ln, txt)
        if union_box is None:
            union_box = b
        else:
            union_box = (
                min(union_box[0], b[0]),
                min(union_box[1], b[1]),
                max(union_box[2], b[2]),
                max(union_box[3], b[3]),
            )
    return full_label, union_box


def _iter_pptx_shapes(
    shapes,
    acc_sx: float = 1.0,
    acc_sy: float = 1.0,
) -> Iterator[Tuple[Any, float, float]]:
    """Recursively yield `(shape, acc_sx, acc_sy)` descending cleanly into PPTX `GROUP` shapes."""
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            gsx, gsy = 1.0, 1.0
            grp_sp_pr = sh._element.find(f"{_P_NS}grpSpPr")
            if grp_sp_pr is not None:
                xfrm = grp_sp_pr.find(f"{_A_NS}xfrm")
                if xfrm is not None:
                    ext = xfrm.find(f"{_A_NS}ext")
                    ch_ext = xfrm.find(f"{_A_NS}chExt")
                    if ext is not None and ch_ext is not None:
                        ecx = int(ext.get("cx", "0") or 0)
                        ecy = int(ext.get("cy", "0") or 0)
                        ccx = int(ch_ext.get("cx", "0") or 0)
                        ccy = int(ch_ext.get("cy", "0") or 0)
                        if ccx > 0 and ecx > 0:
                            gsx = ecx / float(ccx)
                        if ccy > 0 and ecy > 0:
                            gsy = ecy / float(ccy)
            yield from _iter_pptx_shapes(sh.shapes, acc_sx * gsx, acc_sy * gsy)
        else:
            yield (sh, acc_sx, acc_sy)


def _extract_pptx_run_font_name(para, run) -> Optional[str]:
    """Resolve effective PPTX run font family: run.font -> XML rPr/latin -> para.font -> XML defRPr/latin."""
    if run.font.name:
        return str(run.font.name).strip()
    rpr = run._r.find(f"{_A_NS}rPr")
    if rpr is not None:
        lat = rpr.find(f"{_A_NS}latin")
        if lat is not None and lat.get("typeface"):
            return str(lat.get("typeface")).strip()
    if para.font.name:
        return str(para.font.name).strip()
    ppr = para._p.find(f"{_A_NS}pPr")
    if ppr is not None:
        def_rpr = ppr.find(f"{_A_NS}defRPr")
        if def_rpr is not None:
            lat = def_rpr.find(f"{_A_NS}latin")
            if lat is not None and lat.get("typeface"):
                return str(lat.get("typeface")).strip()
    return None


def _is_allowed_font_family(raw: Optional[str]) -> bool:
    if not raw or not str(raw).strip():
        return False
    generic = {"serif", "sans-serif", "monospace", "system-ui", "cursive", "fantasy"}
    families = [part.strip().strip("'\"") for part in str(raw).split(",") if part.strip()]
    if families and families[-1].lower() in generic:
        families.pop()
    return (len(families) in (1, 2) and families[0] in ALLOWED_FONT_FAMILIES
            and (len(families) == 1 or families[1] in CJK_FONT_FAMILIES))


def _extract_pptx_run_font_pt(para, run) -> Optional[float]:
    """Resolve effective PPTX run font size: run.font -> XML rPr -> para.font -> XML defRPr."""
    if run.font.size is not None:
        return float(run.font.size.pt)
    rpr = run._r.find(f"{_A_NS}rPr")
    if rpr is not None and rpr.get("sz"):
        return float(int(rpr.get("sz")) / 100.0)
    if para.font.size is not None:
        return float(para.font.size.pt)
    ppr = para._p.find(f"{_A_NS}pPr")
    if ppr is not None:
        def_rpr = ppr.find(f"{_A_NS}defRPr")
        if def_rpr is not None and def_rpr.get("sz"):
            return float(int(def_rpr.get("sz")) / 100.0)
    return None


def audit_publication_compliance(
    ir: Dict[str, Any],
    project_dir: Path,
    journal_preset: str = "custom",
    render_metrics: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path] = None,
    check_svg_geometry: bool = False,
    export_dir: Optional[Path] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Audit journal dimensions, ACTUAL deliverable effective raster PPI, W3C PNG stream integrity,
    rendered font floor, required SVG semantic layer structure, native PPTX text, and project hygiene."""
    spec = resolve_journal_preset(journal_preset)
    issues: List[Dict[str, Any]] = []
    from sci_fig.backends.external_svg import ExternalSvgError, load_external_svg, place_external_svg
    from sci_fig.ir.ssot import geometry_node_evidence_tier
    from sci_fig.ir.validator import resolve_scientific_data_file

    external_nodes = {n["object_id"]: n for n in ir.get("geometry_nodes", []) if n["generator"] == "external_svg"}
    external_panels: Dict[str, Dict[str, Any]] = {}
    external_places: Dict[str, set[str]] = {oid: set() for oid in external_nodes}
    external_inspections = {}
    entities = {e["id"]: e for e in ir.get("scientific_entities", [])}
    evidence = {e["id"]: e for e in ir.get("evidence", [])}
    groups = {g["group_id"]: g["member_object_ids"] for g in ir.get("scene_groups", [])}
    placements = {
        (oid, panel["node_id"])
        for panel in ir.get("layout", {}).get("nodes", [])
        if panel.get("kind") == "scene_group"
        for oid in groups.get(panel.get("ref_id"), [])
        if oid in external_nodes
    }

    def external_issue(
        code: str,
        oid: str,
        message: str,
        severity: str = "error",
        suggested_patch: Optional[Dict[str, Any]] = None,
    ) -> None:
        issues.append({
            "layer": "L5_PUBLICATION", "code": code, "severity": severity,
            "target_id": oid, "message": message, "suggested_patch": suggested_patch or {},
        })

    images = {o["object_id"]: o for o in ir.get("geometry_nodes", []) if o["generator"] == "external_image"}
    image_ppi = {}
    native_svg, native_pptx, expected_native = {}, {}, {}
    layout = ir["layout"]
    layered = bool(images or "overlays" in layout)
    no_text_requested = bool(images and len(images) == len(ir["geometry_nodes"])
                             and not any(m.get("text") or m.get("label") for m in layout.get("overlays", []))
                             and not layout.get("annotations")
                             and all(n["kind"] == "scene_group" and n.get("style", {}).get("label_position") == "none"
                                     for n in layout["nodes"]))
    if layered:
        for panel in layout["nodes"]:
            if panel["kind"] != "scene_group":
                continue
            nid = panel["node_id"]
            for oid in groups.get(panel.get("ref_id"), []):
                if oid not in images:
                    continue
                obj = images[oid]
                source_kind = obj["params"].get("source_kind", "external_figure")
                ent = entities.get(obj["entity_id"], {})
                ev = evidence.get(ent.get("evidence_ref"), {})
                if source_kind not in ("photo", "microscope") and "data_derived" in (
                    obj["evidence_type"], ent.get("evidence_type"), ev.get("tier")
                ):
                    external_issue("IMAGE_EVIDENCE_OVERCLAIM", oid, f"{source_kind} cannot be data_derived")
                image_ppi["image_"+nid] = {"source_kind": source_kind}
            if panel.get("label") and resolve_node_style(panel, ir["meta"].get("style_profile", "legacy_card"))["label_position"] != "none":
                expected_native["label_"+nid] = strip_rich_markup(panel["label"])
        for ann in layout.get("annotations", []):
            expected_native["ann_"+ann["annotation_id"]] = strip_rich_markup(ann["text"])
            expected_native["leader_"+ann["annotation_id"]] = "divider"
        from sci_fig.compositor.canvas_layout import canvas_marks
        try:
            marks_iter = list(canvas_marks(ir, base_dir or project_dir))
        except ValueError as exc:
            external_issue("OVERLAY_INVALID", "overlays", str(exc))
            marks_iter = []
        for mark in marks_iter:
            if mark["type"] != "text":
                expected_native[mark["id"]] = mark["type"]
            if mark.get("text") or mark.get("label"):
                if mark.get("bg_color") or mark.get("border_color"):
                    if (mark.get("bg_color") and mark.get("bg_opacity", 1)) or (mark.get("border_color") and mark.get("border_width_pt", .5)):
                        expected_native[mark["id"]+"_bg"] = "box"
                from sci_fig.compositor.open_canvas import _text_layout
                text, _, _ = _text_layout(
                    mark,
                    ir["meta"].get("font_family", "Arial"),
                    cjk_font=ir["meta"].get("cjk_font_family"),
                )
                key = mark["id"] if mark["type"] == "text" else mark["id"]+"_text"
                expected_native[key] = strip_rich_markup(text)

    for oid, node in external_nodes.items():
        params = node["params"]
        ent = entities.get(node["entity_id"], {})
        ev = evidence.get(ent.get("evidence_ref"), {})
        source = resolve_scientific_data_file(ev.get("data_file", ""), base_dir or project_dir)
        raw_verified = False
        if source and ev.get("tier") == "data_derived" and ev.get("sha256") and ev.get("source", "").strip():
            try:
                raw_verified = hashlib.sha256(source.read_bytes()).hexdigest().startswith(ev["sha256"].lower())
            except OSError:
                pass
        tier = geometry_node_evidence_tier(node, ent)
        if tier == "data_derived" and not raw_verified:
            external_issue("EVIDENCE_SVG_CANNOT_UPGRADE_DATA_DERIVED", oid, "The source data checksum could not be verified.")
        panel = external_panels[oid] = {
            "node_id": oid, "plotting_tool": params.get("plotting_tool"), "evidence_tier": tier,
            "has_raw_data_file": raw_verified, "svg_editability": None, "pptx_editability": None,
            "text_mode": None, "text_editability_verified": False, "effective_ppi": None,
        }
        try:
            svg = load_external_svg(params, base_dir or project_dir)
        except ExternalSvgError as exc:
            external_issue(exc.code, oid, str(exc))
            continue
        external_inspections[oid] = svg
        panel["text_mode"] = svg.text_mode
        if svg.outlined_text_detected:
            allowed = params.get("allow_outlined_text", False)
            external_issue(
                "EXTERNAL_SVG_OUTLINED_TEXT_UNVERIFIED" if allowed else "EXTERNAL_SVG_OUTLINED_TEXT",
                oid, "Outlined glyph paths prevent verification of original font, size and text editability.",
                "warning" if allowed else "error",
            )
        if svg.edge_text_warnings:
            for warn in svg.edge_text_warnings:
                raw_msg = str(
                    warn.get("message")
                    or f"External SVG text {warn.get('content', '')!r} sits close to the viewBox boundary"
                )
                external_issue(
                    "EXTERNAL_SVG_EDGE_TEXT_RISK",
                    oid,
                    f"{raw_msg}. Widen the external SVG viewBox padding so edge labels do not risk clipping.",
                    "warning",
                    suggested_patch={
                        "hint": "Widen the external SVG viewBox padding (e.g., increase margins or pad_inches) so text stays at least 0.45*font_size from the boundary.",
                        "content": warn.get("content"),
                        "edges": list(warn.get("edges") or []),
                    },
                )

    external_pictures: Dict[str, List[float]] = {oid: [] for oid in external_nodes}
    meta = ir.get("meta", {})
    canvas = meta.get("canvas_mm", {})
    try:
        w_mm = float(canvas.get("width", 0.0))
        h_mm = float(canvas.get("height", 0.0))
        dpi = int(meta.get("dpi", 0))
    except (OverflowError, ValueError, TypeError) as exc:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "INVALID_META_DIMENSIONS",
                "severity": "error",
                "target_id": "meta",
                "message": f"Invalid canvas dimensions or DPI in meta: {exc}",
                "suggested_patch": {"hint": "Use finite numeric width/height/dpi"},
            }
        )
        return issues, {"journal_preset": journal_preset, "svg_valid": False}

    max_w = spec.get("max_width_mm")
    min_w = spec.get("min_width_mm")
    max_h = spec.get("max_height_mm")
    if max_w is not None and w_mm > float(max_w) + 1e-6:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "JOURNAL_WIDTH_EXCEEDED",
                "severity": "error",
                "target_id": "meta.canvas_mm.width",
                "message": f"Canvas width {w_mm} mm exceeds '{journal_preset}' limit ({max_w} mm).",
                "suggested_patch": {"meta.canvas_mm.width": max_w},
            }
        )
    if min_w is not None and w_mm < float(min_w) - 1e-6:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "JOURNAL_WIDTH_BELOW_MIN",
                "severity": "error",
                "target_id": "meta.canvas_mm.width",
                "message": f"Canvas width {w_mm} mm is below '{journal_preset}' minimum width ({min_w} mm).",
                "suggested_patch": {"meta.canvas_mm.width": min_w},
            }
        )
    if max_h is not None and h_mm > float(max_h) + 1e-6:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "JOURNAL_HEIGHT_EXCEEDED",
                "severity": "error",
                "target_id": "meta.canvas_mm.height",
                "message": f"Canvas height {h_mm} mm exceeds '{journal_preset}' limit ({max_h} mm).",
                "suggested_patch": {"meta.canvas_mm.height": max_h},
            }
        )
    elif (
        spec.get("max_height_mode") == "conditional"
        and spec.get("max_height_advisory_mm") is not None
        and h_mm > float(spec["max_height_advisory_mm"]) + 1e-6
    ):
        adv_h = spec["max_height_advisory_mm"]
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "JOURNAL_HEIGHT_CONDITIONAL",
                "severity": "warning",
                "target_id": "meta.canvas_mm.height",
                "message": (
                    f"Canvas height {h_mm} mm exceeds '{journal_preset}' conservative caption-dependent height "
                    f"({adv_h} mm for long captions); verify caption word count against official tiers."
                ),
                "suggested_patch": {"meta.canvas_mm.height": adv_h},
            }
        )
    if dpi < spec["min_dpi"]:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "DPI_BELOW_JOURNAL_FLOOR",
                "severity": "error",
                "target_id": "meta.dpi",
                "message": f"Declared DPI {dpi} is below '{journal_preset}' minimum ({spec['min_dpi']} DPI).",
                "suggested_patch": {"meta.dpi": spec["min_dpi"]},
            }
        )
    elif spec.get("rec_dpi") and dpi < int(spec["rec_dpi"]):
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "DPI_BELOW_JOURNAL_RECOMMENDED",
                "severity": "warning",
                "target_id": "meta.dpi",
                "message": f"Declared DPI {dpi} is below '{journal_preset}' recommended resolution ({spec['rec_dpi']} DPI).",
                "suggested_patch": {"meta.dpi": spec["rec_dpi"]},
            }
        )

    notice = (ir.get("provenance", {}).get("journal_ai_policy_notice") or "").strip()
    if not notice:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "MISSING_AI_DISCLOSURE_NOTICE",
                "severity": "warning",
                "target_id": "provenance.journal_ai_policy_notice",
                "message": "provenance.journal_ai_policy_notice is empty; include a disclosure reminder for submission.",
                "suggested_patch": {"provenance.journal_ai_policy_notice": "Verify target journal AI-assisted figure disclosure policy before submission."},
            }
        )

    min_eff_ppi: Optional[float] = None
    observed_ppi_sources = 0

    # 1. Recursive inspection of ACTUAL SVG deliverable
    svg_path = project_dir / "figure_editable.svg"
    svg_ok = False
    svg_min_font_pt: Optional[float] = None
    svg_font_families: set[str] = set()
    pptx_font_families: set[str] = set()
    disallowed_fonts: set[str] = set()
    svg_geometry_audit: Dict[str, Any] = {"checked": False, "available": None, "status": "SKIPPED"}
    if not svg_path.exists():
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "SVG_EXPORT_MISSING",
                "severity": "error",
                "target_id": "figure_editable.svg",
                "message": "Editable SVG deliverable is missing from project directory.",
                "suggested_patch": {"action": "rebuild_project"},
            }
        )
    else:
        try:
            root = ET.fromstring(svg_path.read_text(encoding="utf-8"))
            vb = (root.get("viewBox") or "").replace(",", " ").split()
            if _local_tag(root.tag) != "svg" or len(vb) != 4:
                issues.append(
                    {
                        "layer": "L5_PUBLICATION",
                        "code": "SVG_STRUCTURE_INCOMPLETE",
                        "severity": "error",
                        "target_id": "figure_editable.svg",
                        "message": "SVG root element missing valid 4-value viewBox or invalid root tag.",
                        "suggested_patch": {"action": "rebuild_project"},
                    }
                )
            else:
                vb_w, vb_h = float(vb[2]), float(vb[3])
                vb_diag = math.hypot(vb_w, vb_h) / math.sqrt(2.0)
                phys_w = _parse_svg_length_mm(root.get("width")) or vb_w
                phys_h = _parse_svg_length_mm(root.get("height")) or vb_h
                sx_mm = (phys_w / vb_w) if vb_w > 1e-6 else 1.0
                sy_mm = (phys_h / vb_h) if vb_h > 1e-6 else 1.0

                layer_els = {el.get("id"): el for el in root if _local_tag(el.tag) == "g" and el.get("id")}
                # Generated labels are direct, untransformed children. The scale-only
                # transform walker cannot locate translated or rotated editor groups.
                annotations = layer_els.get("layer_annotations")
                plain_labels = set()
                if annotations is not None and not root.get("transform") and not annotations.get("transform"):
                    for el in annotations:
                        ltag = _local_tag(el.tag)
                        if ltag == "text" and not any(child.get("transform") or child.get("rotate") for child in el.iter()):
                            plain_labels.add(el)
                        elif ltag == "g" and el.get("data-text-halo") == "true" and not el.get("transform"):
                            for sub in el:
                                if _local_tag(sub.tag) == "text" and sub.get("data-halo") != "true" and not any(c.get("transform") or c.get("rotate") for c in sub.iter()):
                                    plain_labels.add(sub)
                layer_ids = [el.get("id") for el in root if _local_tag(el.tag) == "g"]
                missing_layers = [lid for lid in _REQUIRED_SVG_LAYERS if lid not in layer_els]

                layer_visible_primitives: Dict[str, int] = {lid: 0 for lid in (*_REQUIRED_SVG_LAYERS, "layer_annotations")}
                all_visible_texts: List[str] = []
                svg_font_pts: List[float] = []

                def _walk_svg(
                    el: ET.Element,
                    mat2: Tuple[float, float, float, float],
                    active_layer: Optional[str],
                    inherited_font_user: float,
                    paint_state: Tuple[str, str, float, float, float],
                    inherited_linecap: str,
                    inherited_fill_rule: str,
                    inherited_font_family: Optional[str] = None,
                ) -> None:
                    nonlocal min_eff_ppi, observed_ppi_sources
                    if _is_svg_element_hidden(el):
                        return
                    cur_mat = _mat2_mul(mat2, _parse_svg_transform_mat2(el.get("transform")))
                    tag = _local_tag(el.tag)
                    a, b, c, d = cur_mat
                    loc_sx_mm = math.hypot(a * sx_mm, b * sy_mm)
                    loc_sy_mm = math.hypot(c * sx_mm, d * sy_mm)
                    # Prune zero-scale transforms (e.g. transform="scale(0)")
                    if loc_sx_mm <= 1e-6 or loc_sy_mm <= 1e-6:
                        return
                    loc_font_mm = min(loc_sx_mm, loc_sy_mm)

                    if el.get("data-external-svg") == "true":
                        oid, pid = el.get("data-object-id", ""), el.get("data-placement-id", "")
                        if oid not in external_inspections:
                            external_issue("EXTERNAL_SVG_DELIVERY_MISMATCH", oid, "External SVG source could not be verified.")
                            return
                        svg = external_inspections[oid]
                        params = external_nodes[oid]["params"]
                        child = el[0] if len(el) == 1 else None
                        if (
                            child is None or _local_tag(child.tag) != "svg"
                            or (oid, pid) not in placements or pid in external_places[oid]
                            or el.get("data-svg-sha256") != params["svg_sha256"]
                            or el.get("data-editability-svg") != "vector_inline"
                            or el.get("data-editability-pptx") != "whole_panel_movable"
                            or el.get("data-text-mode") != svg.text_mode
                            or el.get("data-text-editability-verified") != str(svg.text_editability_verified).lower()
                        ):
                            external_issue("EXTERNAL_SVG_DELIVERY_MISMATCH", oid, "Inline SVG panel or editability metadata differs from the source.")
                            return
                        placed_w = _parse_svg_user_length(child.get("width"))
                        placed_h = _parse_svg_user_length(child.get("height"))
                        if not placed_w or not placed_h or min(placed_w, placed_h) <= 0:
                            external_issue("EXTERNAL_SVG_DELIVERY_MISMATCH", oid, "Inline SVG viewport has invalid dimensions.")
                            return
                        expected = load_external_svg(params, base_dir or project_dir, repr((pid, oid)))
                        place_external_svg(expected, dict(params, preserve_aspect=False), (0, 0, placed_w, placed_h))

                        def content_signature(element):
                            attrs = {}
                            for key, value in element.attrib.items():
                                # ElementTree expands xlink attributes when it parses
                                # the final document, while the sanitized in-memory
                                # asset intentionally keeps the literal prefix for
                                # serialization without a registered namespace.
                                if key == "{http://www.w3.org/1999/xlink}href":
                                    key = "xlink:href"
                                if key == "xmlns:xlink":
                                    continue
                                if element in (child, expected.root) and key in {"x", "y", "width", "height"}:
                                    continue
                                attrs[key] = value
                            return (
                                _local_tag(element.tag), attrs,
                                element.text, tuple((content_signature(c), c.tail) for c in element),
                            )

                        if content_signature(child) != content_signature(expected.root):
                            external_issue("EXTERNAL_SVG_DELIVERY_MISMATCH", oid, "Inline SVG content differs from the verified asset.")
                            return
                        external_places[oid].add(pid)
                        if active_layer in layer_visible_primitives:
                            layer_visible_primitives[active_layer] += 1
                        x_user = placed_w / svg.view_box[2]
                        y_user = placed_h / svg.view_box[3]
                        for run in svg.texts:
                            mat = _mat2_mul(cur_mat, (x_user, 0, 0, y_user))
                            for transform in run.transforms:
                                mat = _mat2_mul(mat, _parse_svg_transform_mat2(transform))
                            ta, tb, tc, td = mat
                            pt = run.font_size_user * min(math.hypot(ta * sx_mm, tb * sy_mm), math.hypot(tc * sx_mm, td * sy_mm)) * 72 / 25.4
                            all_visible_texts.append(run.content)
                            if not getattr(run, "is_script", False):
                                if not math.isfinite(pt) or pt < spec["min_font_pt"] - 1e-6:
                                    external_issue("FONT_SIZE_BELOW_JOURNAL_FLOOR", oid, f"External text {run.content!r} renders at {pt:.2f} pt, floor {spec['min_font_pt']} pt.")
                                if math.isfinite(pt):
                                    svg_font_pts.append(pt)
                            if not _is_allowed_font_family(run.font_family):
                                external_issue("DISALLOWED_FONT_FAMILY", oid, f"External text {run.content!r} declares {run.font_family or '<missing>'!r}.")
                            elif run.font_family:
                                svg_font_families.add(run.font_family.strip().strip("'\""))
                        return

                    has_fill, has_stroke, fill, stroke, sw, fop, sop = _is_svg_painted(el, *paint_state, vb_diag)
                    next_paint = (fill, stroke, sw, fop, sop)
                    cur_linecap = _resolve_paint_prop(_get_svg_prop(el, "stroke-linecap"), inherited_linecap)
                    cur_fill_rule = _resolve_paint_prop(_get_svg_prop(el, "fill-rule"), inherited_fill_rule)
                    own_font_user = _parse_svg_font_size_user(_get_svg_prop(el, "font-size"), inherited_font_user)
                    cur_font_user = own_font_user if own_font_user is not None else inherited_font_user
                    own_ff = _get_svg_prop(el, "font-family")
                    cur_ff = own_ff.strip() if (own_ff and own_ff.strip()) else inherited_font_family

                    if tag == "text":
                        if el.get("data-halo") == "true":
                            return
                        t_pts: List[float] = []
                        t_chunks: List[str] = []
                        t_fams: List[str] = []
                        _walk_svg_text_nodes(
                            el,
                            inherited_font_user,
                            False,
                            loc_font_mm,
                            paint_state,
                            vb_diag,
                            t_pts,
                            t_chunks,
                            inherited_font_family=inherited_font_family,
                            collected_families=t_fams,
                            vb_h=vb_h,
                        )
                        if t_chunks:
                            all_visible_texts.extend(t_chunks)
                            if el.get("id") in expected_native:
                                native_svg[el.get("id")] = (el.text or "") + "".join(
                                    ("\n" if sp.get("x") is not None and (sp.get("y") is not None or sp.get("dy") is not None) else "")
                                    + "".join(sp.itertext()) + (sp.tail or "") for sp in el)
                            if el in plain_labels:
                                cjk_ff = next(
                                    (
                                        part
                                        for ff in t_fams
                                        for part in (p.strip().strip("'\"") for p in ff.split(","))
                                        if part in CJK_FONT_FAMILIES
                                    ),
                                    None,
                                ) or meta.get("cjk_font_family")
                                label, box = _estimate_svg_text_canvas_bbox(
                                    el,
                                    float(vb[0]),
                                    float(vb[1]),
                                    vb_w,
                                    vb_h,
                                    sx_mm,
                                    sy_mm,
                                    loc_font_mm,
                                    cur_font_user,
                                    cur_ff or "Arial",
                                    cjk_ff,
                                    t_chunks,
                                )
                                if box is not None and outside_canvas(box, phys_w, phys_h):
                                    issues.append({
                                        "layer": "L5_PUBLICATION", "severity": "error",
                                        "code": "ANNOTATION_OUT_OF_CANVAS",
                                        "target_id": el.get("id") or "layer_annotations",
                                        "message": f"Estimated bounds for '{label}' extend beyond the SVG canvas.",
                                        "suggested_patch": {"action": "adjust_annotation_offset"},
                                    })
                            svg_font_pts.extend(t_pts)
                            for ff in t_fams:
                                ff_clean = ff.strip().strip("'\"")
                                if ff_clean:
                                    svg_font_families.update(f.strip().strip("'\"") for f in ff.split(",")
                                                             if f.strip().strip("'\"") in ALLOWED_FONT_FAMILIES)
                                if not _is_allowed_font_family(ff):
                                    disallowed_fonts.add(f"SVG:{ff or '<missing>'}")
                            if active_layer in layer_visible_primitives:
                                layer_visible_primitives[active_layer] += 1
                        return

                    if tag in _VISIBLE_GRAPHIC_TAGS:
                        if tag == "image":
                            img_id = el.get("id") or "svg_image"
                            href = el.get("href") or el.get("{http://www.w3.org/1999/xlink}href") or ""
                            px_sz = _decode_png_data_uri(href)
                            iw_u = _parse_svg_user_length(el.get("width"), pct_ref=vb_w)
                            ih_u = _parse_svg_user_length(el.get("height"), pct_ref=vb_h)
                            if px_sz is None or iw_u is None or ih_u is None or iw_u <= 0 or ih_u <= 0:
                                issues.append(
                                    {
                                        "layer": "L5_PUBLICATION",
                                        "code": "SVG_IMAGE_UNREADABLE",
                                        "severity": "error",
                                        "target_id": img_id,
                                        "message": f"SVG <image id='{img_id}'> failed W3C PNG integrity/decode check or has invalid dimensions.",
                                        "suggested_patch": {"target_id": img_id, "hint": "Embed valid complete PNG image with positive width/height"},
                                    }
                                )
                            else:
                                if active_layer in layer_visible_primitives:
                                    layer_visible_primitives[active_layer] += 1
                                par = (el.get("preserveAspectRatio") or "xMidYMid meet").strip().lower()
                                if par.startswith("none"):
                                    local_w, local_h = iw_u, ih_u
                                elif "slice" in par:
                                    fit = max(iw_u / float(px_sz[0]), ih_u / float(px_sz[1]))
                                    local_w, local_h = px_sz[0] * fit, px_sz[1] * fit
                                else:
                                    fit = min(iw_u / float(px_sz[0]), ih_u / float(px_sz[1]))
                                    local_w, local_h = px_sz[0] * fit, px_sz[1] * fit
                                rend_w_mm = local_w * loc_sx_mm
                                rend_h_mm = local_h * loc_sy_mm
                                iw_in, ih_in = rend_w_mm / 25.4, rend_h_mm / 25.4
                                if iw_in > 1e-6 and ih_in > 1e-6:
                                    eff_ppi = min(px_sz[0] / iw_in, px_sz[1] / ih_in)
                                    observed_ppi_sources += 1
                                    min_eff_ppi = eff_ppi if min_eff_ppi is None else min(min_eff_ppi, eff_ppi)
                                    if img_id in image_ppi:
                                        image_ppi[img_id].update(svg_ppi=round(eff_ppi, 2), pixels=list(px_sz),
                                            required_pixels=[math.ceil(v*spec["min_dpi"]) for v in (iw_in, ih_in)])
                                    if eff_ppi < spec["min_dpi"] - 1e-6:
                                        issues.append(
                                            {
                                                "layer": "L5_PUBLICATION",
                                                "code": "EFFECTIVE_PPI_BELOW_FLOOR",
                                                "severity": "warning" if img_id in image_ppi else "error",
                                                "target_id": img_id,
                                                "message": (
                                                    f"SVG embedded image '{img_id}' ({px_sz[0]}x{px_sz[1]} px rendered at "
                                                    f"{rend_w_mm:.1f}x{rend_h_mm:.1f} mm) yields {eff_ppi:.1f} ppi < "
                                                    f"'{journal_preset}' minimum ({spec['min_dpi']} ppi). "
                                                    f"Supply at least {math.ceil(iw_in*spec['min_dpi'])}x{math.ceil(ih_in*spec['min_dpi'])} px."
                                                ),
                                                "suggested_patch": {"target_id": img_id, "hint": "Increase rendered resolution or reduce print width"},
                                            }
                                        )
                        elif _is_svg_primitive_visible(
                            el, tag, has_fill, has_stroke, cur_linecap, cur_fill_rule,
                            (a * sx_mm, b * sy_mm, c * sx_mm, d * sy_mm), vb_w, vb_h, vb_diag,
                        ):
                            if el.get("id") in expected_native:
                                expected_kind = expected_native[el.get("id")]
                                if tag == "rect":
                                    native_svg[el.get("id")] = "box"
                                elif tag == "ellipse":
                                    native_svg[el.get("id")] = "ring"
                                elif tag == "path":
                                    native_svg[el.get("id")] = "arrow" if el.get("marker-end") else "divider"
                                elif tag == "line":
                                    native_svg[el.get("id")] = "scale_bar" if expected_kind == "scale_bar" else ("arrow" if el.get("marker-end") else "divider")
                            if active_layer in layer_visible_primitives:
                                layer_visible_primitives[active_layer] += 1
                        return

                    if tag == "defs":
                        return

                    if tag == "g" and el.get("id") in expected_native:
                        gid = el.get("id")
                        if el.get("data-arrow") == "true":
                            has_shaft = any(_local_tag(ch.tag) in ("line", "path", "polyline") for ch in el)
                            has_head = any(
                                _local_tag(ch.tag) in ("polygon", "path") and ch.get("data-arrowhead") in ("start", "end")
                                for ch in el
                            )
                            if has_shaft and has_head:
                                native_svg[gid] = "arrow"
                        elif el.get("data-text-halo") == "true":
                            fg = next(
                                (ch for ch in el if _local_tag(ch.tag) == "text" and ch.get("data-halo") != "true"),
                                None,
                            )
                            if fg is not None:
                                native_svg[gid] = (fg.text or "") + "".join(
                                    ("\n" if sp.get("x") and (sp.get("y") or sp.get("dy")) else "")
                                    + "".join(sp.itertext()) + (sp.tail or "") for sp in fg
                                )

                    for child in el:
                        next_layer = active_layer
                        if el is root and _local_tag(child.tag) == "g" and child.get("id") in layer_visible_primitives:
                            next_layer = child.get("id")
                        if layered and child.get("data-layer") in layer_visible_primitives:
                            next_layer = child.get("data-layer")
                        _walk_svg(child, cur_mat, next_layer, cur_font_user, next_paint, cur_linecap, cur_fill_rule, cur_ff)

                _walk_svg(root, (1.0, 0.0, 0.0, 1.0), None, _SVG_INITIAL_FONT_USER, ("black", "none", 1.0, 1.0, 1.0), "butt", "nonzero")

                # Enforce Illustrator SVG 1.1 cleanliness on SciDrawing-generated SVG nodes
                # (skipping third-party inline `data-external-svg="true"` panels).
                ai_compat_hits: Dict[str, int] = {}
                def _scan_ai_compat(node: ET.Element) -> None:
                    if node is not root and node.get("data-external-svg") == "true":
                        return
                    ltag = _local_tag(node.tag)
                    if ltag == "marker" and (node.get("orient") or "").strip().lower() == "auto-start-reverse":
                        ai_compat_hits["auto-start-reverse"] = ai_compat_hits.get("auto-start-reverse", 0) + 1
                    if (_get_svg_prop(node, "paint-order") or "").strip():
                        ai_compat_hits["paint-order"] = ai_compat_hits.get("paint-order", 0) + 1
                    if (_get_svg_prop(node, "baseline-shift") or "").strip():
                        ai_compat_hits["baseline-shift"] = ai_compat_hits.get("baseline-shift", 0) + 1
                    raw_ff = node.get("font-family")
                    if raw_ff and ("," in raw_ff or "'" in raw_ff or '"' in raw_ff):
                        ai_compat_hits["font-family-stack"] = ai_compat_hits.get("font-family-stack", 0) + 1
                    for ch in node:
                        _scan_ai_compat(ch)

                _scan_ai_compat(root)
                if ai_compat_hits:
                    summary = ", ".join(f"{k}={v}" for k, v in sorted(ai_compat_hits.items()))
                    issues.append(
                        {
                            "layer": "L5_PUBLICATION",
                            "code": "SVG11_ILLUSTRATOR_COMPAT",
                            "severity": "warning",
                            "target_id": "figure_editable.svg",
                            "message": (
                                f"SVG contains SVG 2.0/CSS constructs incompatible with Adobe Illustrator ({summary})."
                            ),
                            "suggested_patch": {
                                "hint": "Recompile with SciDrawing v0.4.1+ to emit SVG 1.1 vector arrowheads, dual-layer halos, single-font tspans, and numeric dy scripts."
                            },
                        }
                    )

                empty_layers = [lid for lid in _REQUIRED_SVG_LAYERS if lid in layer_els and layer_visible_primitives[lid] == 0]
                _layout_nodes = ir.get("layout", {}).get("nodes", [])
                _sp = ir.get("meta", {}).get("style_profile", "legacy_card")
                _is_top_flush_no_panel_labels = (
                    _sp in ("nature", "science", "minimal", "advanced_materials")
                    and not any(n.get("kind") in ("title", "formula_box") for n in _layout_nodes)
                    and (_sp == "advanced_materials" or any(float(n.get("y_mm", 99.0)) < 10.0 for n in _layout_nodes))
                    and all(
                        resolve_node_style(n, _sp).get("label_position") == "none" or (not n.get("label") and not n.get("sublabel"))
                        for n in _layout_nodes
                        if n.get("kind") == "scene_group"
                    )
                )
                if (
                    "layer_labels" in empty_layers
                    and len(all_visible_texts) > 0
                    and (
                        layer_visible_primitives.get("layer_annotations", 0) > 0
                        or _is_top_flush_no_panel_labels
                    )
                ):
                    empty_layers = [lid for lid in empty_layers if lid != "layer_labels"]
                _scene_group_nodes = [n for n in _layout_nodes if n.get("kind") == "scene_group"]
                if layered and all(resolve_node_style(n, _sp)["chrome"] == "none" for n in _scene_group_nodes):
                    empty_layers = [lid for lid in empty_layers if lid != "layer_panels"]
                _no_badges_requested = bool(_scene_group_nodes) and all(
                    resolve_node_style(n, _sp).get("numbering") == "none"
                    and resolve_node_style(n, _sp).get("evidence_display") == "none"
                    for n in _scene_group_nodes
                )
                if (
                    "layer_badges" in empty_layers
                    and _no_badges_requested
                    and not _is_svg_element_hidden(layer_els["layer_badges"])
                ):
                    empty_layers = [lid for lid in empty_layers if lid != "layer_badges"]
                if no_text_requested:
                    empty_layers = [lid for lid in empty_layers if lid != "layer_labels"]
                if missing_layers or empty_layers or (not no_text_requested and not all_visible_texts):
                    issues.append(
                        {
                            "layer": "L5_PUBLICATION",
                            "code": "SVG_STRUCTURE_INCOMPLETE",
                            "severity": "error",
                            "target_id": "figure_editable.svg",
                            "message": (
                                f"SVG incomplete: missing_layers={missing_layers}, "
                                f"empty_or_hidden_layers={empty_layers}, visible_texts={len(all_visible_texts)}."
                            ),
                            "suggested_patch": {"action": "rebuild_project"},
                        }
                    )
                elif layer_ids.index("layer_badges") < layer_ids.index("layer_3d_or_2d_assets"):
                    issues.append(
                        {
                            "layer": "L5_PUBLICATION",
                            "code": "SVG_BADGE_ZORDER_INVERTED",
                            "severity": "error",
                            "target_id": "figure_editable.svg",
                            "message": "SVG layer_badges is placed beneath layer_3d_or_2d_assets.",
                            "suggested_patch": {"action": "rebuild_project"},
                        }
                    )
                else:
                    svg_ok = True

                if svg_font_pts:
                    svg_min_font_pt = min(svg_font_pts)

                if check_svg_geometry:
                    from sci_fig.validation.svg_bbox_guard import audit_svg_geometry

                    try:
                        geom = audit_svg_geometry(svg_path)
                    except Exception as geom_exc:
                        svg_geometry_audit = {
                            "available": True,
                            "checked": False,
                            "status": "ERROR",
                            "text_count": 0,
                            "tspan_count": 0,
                            "container_pairs": 0,
                            "elapsed_ms": 0.0,
                            "finding_counts": {"SVG_GEOMETRY_AUDIT_FAILED": 1},
                            "reason": str(geom_exc),
                        }
                        issues.append(
                            {
                                "layer": "L5_PUBLICATION",
                                "code": "SVG_GEOMETRY_AUDIT_FAILED",
                                "severity": "error",
                                "target_id": "figure_editable.svg",
                                "message": f"SVG CDP geometry audit failed: {geom_exc}",
                                "suggested_patch": {
                                    "action": "Check headless Chrome/Edge CDP availability and re-run geometry audit.",
                                },
                            }
                        )
                    else:
                        geom_status = str(geom.get("status") or "ERROR")
                        geom_avail = geom.get("available")
                        if geom_status == "SKIPPED" and geom_avail is not False:
                            geom_status = "ERROR"
                        geom_findings = list(geom.get("findings") or [])
                        svg_geometry_audit = {
                            "available": geom_avail,
                            "checked": bool(geom.get("checked", False)),
                            "status": geom_status,
                            "text_count": int(geom.get("text_count", 0)),
                            "tspan_count": int(geom.get("tspan_count", 0)),
                            "container_pairs": int(geom.get("container_pairs", 0)),
                            "elapsed_ms": float(geom.get("elapsed_ms", 0.0)),
                            "finding_counts": dict(geom.get("finding_counts") or {}),
                            **({"reason": geom["reason"]} if "reason" in geom else {}),
                        }
                        emitted_audit_failed = False
                        for gf in geom_findings:
                            code = gf["code"]
                            sev = gf.get("severity", "error")
                            if code == "SVG_GEOMETRY_AUDIT_FAILED" and sev == "error":
                                emitted_audit_failed = True
                            action = gf.get("suggested_action") or gf.get("suggestion") or ""
                            issues.append(
                                {
                                    "layer": "L5_PUBLICATION",
                                    "code": code,
                                    "severity": sev,
                                    "target_id": gf.get("target_id") or "figure_editable.svg",
                                    "message": gf["message"],
                                    "suggested_patch": {
                                        "action": action,
                                        **(gf.get("details") or {}),
                                    },
                                }
                            )
                        if geom_status not in ("PASS", "WARN", "FAIL", "SKIPPED") and not emitted_audit_failed:
                            reason = geom.get("reason") or f"unexpected SVG geometry audit status {geom_status!r}"
                            svg_geometry_audit["status"] = "ERROR"
                            svg_geometry_audit["finding_counts"]["SVG_GEOMETRY_AUDIT_FAILED"] = (
                                svg_geometry_audit["finding_counts"].get("SVG_GEOMETRY_AUDIT_FAILED", 0) + 1
                            )
                            issues.append(
                                {
                                    "layer": "L5_PUBLICATION",
                                    "code": "SVG_GEOMETRY_AUDIT_FAILED",
                                    "severity": "error",
                                    "target_id": "figure_editable.svg",
                                    "message": f"SVG CDP geometry audit failed: {reason}",
                                    "suggested_patch": {
                                        "action": "Check headless Chrome/Edge CDP availability and re-run geometry audit.",
                                    },
                                }
                            )
        except Exception as exc:
            issues.append(
                {
                    "layer": "L5_PUBLICATION",
                    "code": "SVG_XML_INVALID",
                    "severity": "error",
                    "target_id": "figure_editable.svg",
                    "message": f"SVG XML parse failure: {exc}",
                    "suggested_patch": {"action": "rebuild_project"},
                }
            )

    # 2. Recursive inspection of ACTUAL PPTX deliverable (GROUP shapes, W3C PNG CRC/IEND + Pillow decode, crops, fonts)
    pptx_path = project_dir / "figure_editable.pptx"
    pptx_text_shapes = 0
    pptx_min_font_pt: Optional[float] = None
    if not pptx_path.exists():
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "PPTX_EXPORT_MISSING",
                "severity": "error",
                "target_id": "figure_editable.pptx",
                "message": "Editable PPTX deliverable is missing from project directory.",
                "suggested_patch": {"action": "rebuild_project"},
            }
        )
    else:
        try:
            prs = Presentation(str(pptx_path))
            if len(prs.slides) > 0:
                for sh, acc_sx, acc_sy in _iter_pptx_shapes(prs.slides[0].shapes):
                    if sh.name in expected_native:
                        expected_kind = expected_native[sh.name]
                        if sh.shape_type == MSO_SHAPE_TYPE.LINE:
                            native_pptx[sh.name] = "scale_bar" if expected_kind == "scale_bar" else ("arrow" if sh._element.find(".//{*}tailEnd") is not None else "divider")
                        elif sh.shape_type == MSO_SHAPE_TYPE.FREEFORM:
                            if sh._element.find(".//{*}tailEnd") is not None:
                                native_pptx[sh.name] = "arrow"
                        elif sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
                            geom = sh._element.find(".//{*}prstGeom")
                            if geom is not None:
                                native_pptx[sh.name] = {"ellipse": "ring", "rect": "box", "roundRect": "box"}.get(geom.get("prst"))
                        elif sh.has_text_frame and sh.text_frame.paragraphs:
                            native_pptx[sh.name] = sh.text_frame.text
                    if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
                        try:
                            blob = sh.image.blob
                            ext = (sh.image.ext or "").lower()
                            declared_png = ext == "png"
                            r_id = getattr(sh._pic, "blip_rId", None)
                            if r_id:
                                rel_part = sh.part.related_part(r_id)
                                part_name = str(getattr(rel_part, "partname", "")).lower()
                                part_ct = str(getattr(rel_part, "content_type", "")).lower()
                                if part_name.endswith(".png") or part_ct == "image/png":
                                    declared_png = True
                            if declared_png or blob.startswith(b"\x89PNG"):
                                validate_png_bytes(blob)
                            with Image.open(io.BytesIO(blob)) as im_pic:
                                im_pic.load()
                                px_w, px_h = im_pic.size
                            crop_l = float(getattr(sh, "crop_left", 0.0) or 0.0)
                            crop_r = float(getattr(sh, "crop_right", 0.0) or 0.0)
                            crop_t = float(getattr(sh, "crop_top", 0.0) or 0.0)
                            crop_b = float(getattr(sh, "crop_bottom", 0.0) or 0.0)
                            vis_px_w = px_w * (1.0 - crop_l - crop_r)
                            vis_px_h = px_h * (1.0 - crop_t - crop_b)
                            w_in = (float(sh.width) * acc_sx) / 914400.0
                            h_in = (float(sh.height) * acc_sy) / 914400.0
                            if vis_px_w <= 0 or vis_px_h <= 0 or w_in <= 1e-6 or h_in <= 1e-6:
                                raise ValueError(
                                    f"Invalid visible picture dimensions ({vis_px_w}x{vis_px_h} px in {w_in:.3f}x{h_in:.3f} in)"
                                )
                            eff_ppi = min(vis_px_w / w_in, vis_px_h / h_in)
                            if sh.name in image_ppi:
                                image_ppi[sh.name]["pptx_ppi"] = round(eff_ppi, 2)
                            for oid in external_pictures:
                                if sh.name == f"external_svg:{oid}:whole_panel_movable" and declared_png:
                                    external_pictures[oid].append(eff_ppi)
                            observed_ppi_sources += 1
                            min_eff_ppi = eff_ppi if min_eff_ppi is None else min(min_eff_ppi, eff_ppi)
                            if eff_ppi < spec["min_dpi"] - 1e-6:
                                issues.append(
                                    {
                                        "layer": "L5_PUBLICATION",
                                        "code": "EFFECTIVE_PPI_BELOW_FLOOR",
                                        "severity": "warning" if sh.name in image_ppi else "error",
                                        "target_id": sh.name or "pptx_picture",
                                        "message": (
                                            f"PPTX picture '{sh.name}' ({vis_px_w:.0f}x{vis_px_h:.0f} visible px placed at "
                                            f"{w_in * 25.4:.1f}x{h_in * 25.4:.1f} mm) yields {eff_ppi:.1f} ppi < "
                                            f"'{journal_preset}' minimum ({spec['min_dpi']} ppi). "
                                            f"Supply at least {math.ceil(w_in*px_w/vis_px_w*spec['min_dpi'])}x"
                                            f"{math.ceil(h_in*px_h/vis_px_h*spec['min_dpi'])} px."
                                        ),
                                        "suggested_patch": {"target_id": sh.name, "hint": "Increase rendered resolution or reduce picture/crop scale"},
                                    }
                                )
                        except Exception as pic_exc:
                            issues.append(
                                {
                                    "layer": "L5_PUBLICATION",
                                    "code": "PPTX_IMAGE_UNREADABLE",
                                    "severity": "error",
                                    "target_id": sh.name or "pptx_picture",
                                    "message": f"PPTX picture '{sh.name}' failed PNG stream/decode audit: {pic_exc}",
                                    "suggested_patch": {"target_id": sh.name, "hint": "Rebuild PPTX with valid complete PNG"},
                                }
                            )

                    if sh.has_text_frame and sh.text_frame.text.strip():
                        pptx_text_shapes += 1
                        for para in sh.text_frame.paragraphs:
                            for run in para.runs:
                                if not run.text.strip():
                                    continue
                                fn_val = _extract_pptx_run_font_name(para, run)
                                if fn_val:
                                    pptx_font_families.add(fn_val.strip().strip("'\""))
                                if not _is_allowed_font_family(fn_val):
                                    disallowed_fonts.add(f"PPTX:{fn_val or '<missing>'}")
                                rpr = run._r.find(f"{_A_NS}rPr")
                                ea = rpr.find(f"{_A_NS}ea") if rpr is not None else None
                                if ea is not None and ea.get("typeface"):
                                    family = ea.get("typeface")
                                    pptx_font_families.add(family)
                                    if family not in ALLOWED_FONT_FAMILIES:
                                        disallowed_fonts.add(f"PPTX:{family}")
                                baseline = int(rpr.get("baseline", "0")) if (rpr is not None and rpr.get("baseline")) else 0
                                if baseline != 0:
                                    continue
                                pt_val = _extract_pptx_run_font_pt(para, run)
                                if pt_val is not None:
                                    pptx_min_font_pt = pt_val if pptx_min_font_pt is None else min(pptx_min_font_pt, pt_val)
            if pptx_text_shapes == 0 and not no_text_requested:
                issues.append(
                    {
                        "layer": "L5_PUBLICATION",
                        "code": "PPTX_NO_EDITABLE_TEXT",
                        "severity": "error",
                        "target_id": "figure_editable.pptx",
                        "message": "PPTX contains zero native editable text shapes.",
                        "suggested_patch": {"action": "rebuild_project"},
                    }
                )
        except Exception as exc:
            issues.append(
                {
                    "layer": "L5_PUBLICATION",
                    "code": "PPTX_INVALID",
                    "severity": "error",
                    "target_id": "figure_editable.pptx",
                    "message": f"PPTX load failure: {exc}",
                    "suggested_patch": {"action": "rebuild_project"},
                }
            )

    modality = ir.get("visual_direction", {}).get("modality", "hybrid_3d")
    if observed_ppi_sources == 0 and modality in ("hybrid_3d", "full_3d") and render_metrics and isinstance(render_metrics.get("groups"), dict):
        from sci_fig.compositor.chrome import resolve_node_chrome

        group_stats = render_metrics["groups"]
        style_profile = ir.get("meta", {}).get("style_profile", "legacy_card")
        step_i = 0
        for node in ir.get("layout", {}).get("nodes", []):
            if node.get("kind") != "scene_group":
                continue
            step_i += 1
            gid = node.get("ref_id")
            res = group_stats.get(gid, {}).get("resolution")
            if not res or len(res) != 2 or float(res[0]) <= 0 or float(res[1]) <= 0:
                continue
            cam_ar = float(res[0]) / float(res[1])
            ch_fb = resolve_node_chrome(node, style_profile, step_i, "schematic", camera_aspect=cam_ar, is_vector=False)
            _, _, img_w, img_h = ch_fb["img_rect"]
            if img_w <= 0 or img_h <= 0:
                continue
            eff_ppi = min(float(res[0]) / (img_w / 25.4), float(res[1]) / (img_h / 25.4))
            min_eff_ppi = eff_ppi if min_eff_ppi is None else min(min_eff_ppi, eff_ppi)
            if eff_ppi < spec["min_dpi"] - 1e-6:
                issues.append(
                    {
                        "layer": "L5_PUBLICATION",
                        "code": "EFFECTIVE_PPI_BELOW_FLOOR",
                        "severity": "error",
                        "target_id": gid,
                        "message": f"Rendered asset '{gid}' yields {eff_ppi:.1f} ppi < '{journal_preset}' minimum ({spec['min_dpi']} ppi).",
                        "suggested_patch": {"group_id": gid, "hint": "Increase camera.resolution"},
                    }
                )

    if disallowed_fonts:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "DISALLOWED_FONT_FAMILY",
                "severity": "error",
                "target_id": "typography",
                "message": (
                    f"Disallowed font families detected ({sorted(disallowed_fonts)}); "
                    f"only {list(ALLOWED_FONT_FAMILIES)} are permitted."
                ),
                "suggested_patch": {"meta.font_family": "Arial"},
            }
        )

    observed_fonts = [v for v in (svg_min_font_pt, pptx_min_font_pt) if v is not None]
    min_rendered_font = min(observed_fonts) if observed_fonts else None
    if min_rendered_font is not None and min_rendered_font < spec["min_font_pt"] - 0.05:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "FONT_SIZE_BELOW_JOURNAL_FLOOR",
                "severity": "error",
                "target_id": "typography",
                "message": f"Minimum rendered font {min_rendered_font:.2f} pt is below '{journal_preset}' minimum ({spec['min_font_pt']} pt).",
                "suggested_patch": {"constraints.hard.min_font_pt": spec["min_font_pt"]},
            }
        )

    safe_assets = resolve_project_assets_dir(project_dir)
    tmp_files: List[str] = []
    if safe_assets is None:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "ASSET_DIR_OUT_OF_BOUNDS",
                "severity": "error",
                "target_id": "assets/",
                "message": "Project assets/ directory is a symlink or junction pointing outside project directory.",
                "suggested_patch": {"action": "replace_external_assets_link_with_local_directory"},
            }
        )
    elif safe_assets.is_dir():
        tmp_files = sorted(p.name for p in safe_assets.glob("*.tmp.*"))
        if tmp_files:
            issues.append(
                {
                    "layer": "L5_PUBLICATION",
                    "code": "STRAY_TMP_ASSETS",
                    "severity": "error",
                    "target_id": "assets/",
                    "message": f"Project assets/ contains stray temporary files: {tmp_files}",
                    "suggested_patch": {"action": "clean_tmp_files"},
                }
            )

    ir_file = project_dir / "figure_ir.json"
    if ir_file.exists():
        ir_raw = ir_file.read_text(encoding="utf-8")
        if "C:\\\\" in ir_raw or "D:\\\\" in ir_raw or "/Users/" in ir_raw or "/home/" in ir_raw:
            issues.append(
                {
                    "layer": "L5_PUBLICATION",
                    "code": "HOST_PATH_LEAK_IN_IR",
                    "severity": "error",
                    "target_id": "figure_ir.json",
                    "message": "Persisted figure_ir.json contains host-specific absolute path strings.",
                    "suggested_patch": {"action": "sanitize_render_cache_and_rebuild"},
                }
            )

    # Optional Phase 7 publication export manifest check (prefer explicit `export_dir`, else `exports/export_manifest.json`)
    if export_dir is not None:
        manifest_root = Path(export_dir).resolve()
        export_manifest_path = Path(export_dir) / "export_manifest.json"
    else:
        manifest_root = project_dir.resolve()
        export_manifest_path = project_dir / "exports" / "export_manifest.json"
        if not export_manifest_path.is_file() and layered and (project_dir / "export_manifest.json").is_file():
            export_manifest_path = project_dir / "export_manifest.json"
    export_checked = False
    if export_manifest_path.is_file() and export_manifest_path.resolve().is_relative_to(manifest_root):
        export_checked = True
        try:
            import hashlib as _hashlib
            import json as _json

            eman = _json.loads(export_manifest_path.read_text(encoding="utf-8"))
            cur_svg_path = project_dir / "figure_editable.svg"
            if cur_svg_path.is_file() and eman.get("source_svg_sha256"):
                cur_svg_sha = _hashlib.sha256(cur_svg_path.read_bytes()).hexdigest()
                if cur_svg_sha != eman.get("source_svg_sha256"):
                    issues.append(
                        {
                            "layer": "L5_PUBLICATION",
                            "code": "EXPORT_MANIFEST_STALE",
                            "severity": "error",
                            "target_id": "exports/export_manifest.json",
                            "message": "Exported deliverables are stale relative to current figure_editable.svg; re-run `sci-fig export`.",
                            "suggested_patch": {"action": "rerun sci-fig export"},
                        }
                    )
            exp_dpi = int(eman.get("dpi", 0))
            if exp_dpi < spec["min_dpi"]:
                issues.append(
                    {
                        "layer": "L5_PUBLICATION",
                        "code": "EXPORT_DPI_BELOW_JOURNAL_MIN",
                        "severity": "error",
                        "target_id": "exports/export_manifest.json",
                        "message": f"Exported DPI {exp_dpi} is below '{journal_preset}' minimum ({spec['min_dpi']} DPI).",
                        "suggested_patch": {"action": f"sci-fig export --dpi {spec['min_dpi']}"},
                    }
                )
            for fmt_k, fmt_v in (eman.get("outputs") or {}).items():
                if not isinstance(fmt_v, dict):
                    continue
                fname = fmt_v.get("filename")
                if fname and (Path(fname).name != fname or ":" in fname or
                              not (export_manifest_path.parent / fname).resolve().is_relative_to(manifest_root)
                              or not (export_manifest_path.parent / fname).is_file()):
                    issues.append(
                        {
                            "layer": "L5_PUBLICATION",
                            "code": "EXPORT_FILE_MISSING",
                            "severity": "error",
                            "target_id": f"exports/{fname}",
                            "message": f"Export manifest references missing file exports/{fname}.",
                            "suggested_patch": {"action": "rerun sci-fig export"},
                        }
                    )
                exp_w = float(fmt_v.get("width_mm", 0.0))
                if max_w is not None and exp_w > float(max_w) + 0.5:
                    issues.append(
                        {
                            "layer": "L5_PUBLICATION",
                            "code": "EXPORT_WIDTH_EXCEEDS_JOURNAL_COLUMN",
                            "severity": "error",
                            "target_id": f"exports/{fname or fmt_k}",
                            "message": f"Exported {fmt_k} width {exp_w} mm exceeds '{journal_preset}' limit ({max_w} mm).",
                            "suggested_patch": {"meta.canvas_mm.width": max_w},
                        }
                    )
                if min_w is not None and exp_w > 0.0 and exp_w < float(min_w) - 0.5:
                    issues.append(
                        {
                            "layer": "L5_PUBLICATION",
                            "code": "EXPORT_WIDTH_BELOW_JOURNAL_MIN",
                            "severity": "error",
                            "target_id": f"exports/{fname or fmt_k}",
                            "message": f"Exported {fmt_k} width {exp_w} mm is below '{journal_preset}' minimum ({min_w} mm).",
                            "suggested_patch": {"meta.canvas_mm.width": min_w},
                        }
                    )
        except Exception as exc:
            issues.append(
                {
                    "layer": "L5_PUBLICATION",
                    "code": "EXPORT_MANIFEST_UNREADABLE",
                    "severity": "error",
                    "target_id": "exports/export_manifest.json",
                    "message": f"Export manifest could not be parsed: {exc}",
                    "suggested_patch": {"action": "rerun sci-fig export"},
                }
            )

    for oid, panel in external_panels.items():
        expected_places = {pid for obj, pid in placements if obj == oid}
        if expected_places and external_places[oid] == expected_places:
            panel["svg_editability"] = "vector_inline"
            panel["text_editability_verified"] = external_inspections[oid].text_editability_verified
        else:
            external_issue("EXTERNAL_SVG_DELIVERY_MISMATCH", oid, "Missing verified inline SVG placement.")
        ppis = external_pictures[oid]
        if expected_places and len(ppis) == len(expected_places) and min(ppis) >= max(300, spec["min_dpi"]) - 1e-6:
            panel["pptx_editability"] = "whole_panel_movable"
            panel["effective_ppi"] = round(min(ppis), 2)
        else:
            external_issue("EXTERNAL_SVG_PPTX_PICTURE_MISSING", oid, "Expected one named PNG picture per placement at the required effective PPI.")

    for name, item in image_ppi.items():
        if "svg_ppi" not in item or "pptx_ppi" not in item:
            external_issue("EXTERNAL_IMAGE_MISSING", name, "Missing or invalid embedded SVG/PPTX picture")
        else:
            item["effective_ppi"] = min(item["svg_ppi"], item["pptx_ppi"])
    for name, value in expected_native.items():
        for fmt, found in (("SVG", native_svg), ("PPTX", native_pptx)):
            if found.get(name) != value:
                external_issue("NATIVE_ELEMENT_MISSING", name, f"{fmt} native element missing or changed: {name}")
    metrics = {
        "external_images": image_ppi, "native_elements_expected": len(expected_native),
        "journal_preset": journal_preset,
        "canvas_mm": [w_mm, h_mm],
        "dpi": dpi,
        "min_effective_ppi": round(min_eff_ppi, 2) if min_eff_ppi is not None else None,
        "min_rendered_font_pt": round(min_rendered_font, 2) if min_rendered_font is not None else None,
        "observed_font_families": sorted(svg_font_families | pptx_font_families),
        "svg_valid": svg_ok,
        "pptx_native_text_shapes": pptx_text_shapes,
        "stray_tmp_count": len(tmp_files),
        "export_manifest_checked": export_checked,
        "external_svg_panels": list(external_panels.values()),
        "svg_geometry_audit": svg_geometry_audit,
    }
    return issues, metrics
