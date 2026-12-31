"""Validate, inspect, and place independent scientific SVG display assets."""
from __future__ import annotations

import hashlib
import io
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Any

from PIL.ImageColor import getrgb

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
XLINK_HREF_LITERAL = "xlink:href"
XLINK_NS_DECL = "xmlns:xlink"
_ELEMENTS = frozenset("""
    svg g defs title desc path rect circle ellipse line polyline polygon
    text tspan use symbol clipPath mask linearGradient radialGradient stop
    marker pattern style image
""".split())
_PAINTED = frozenset("path rect circle ellipse line polyline polygon text tspan".split())
_PROPERTIES = frozenset("""
    fill fill-opacity fill-rule stroke stroke-opacity stroke-width stroke-linecap
    stroke-linejoin stroke-miterlimit stroke-dasharray stroke-dashoffset
    clip-path clip-rule mask opacity display visibility color stop-color stop-opacity
    marker-start marker-mid marker-end font-family font-size font-style font-weight
    font-stretch text-anchor dominant-baseline alignment-baseline baseline-shift
    letter-spacing word-spacing shape-rendering text-rendering paint-order
""".split())
_ATTRIBUTES = _PROPERTIES | frozenset("""
    id class style version viewBox preserveAspectRatio x y x1 y1 x2 y2 dx dy
    width height rx ry r cx cy fx fy fr d points transform rotate textLength lengthAdjust
    href gradientUnits gradientTransform spreadMethod offset clipPathUnits
    maskUnits maskContentUnits markerUnits markerWidth markerHeight refX refY orient
    patternUnits patternContentUnits patternTransform overflow data-script
    data-color-role data-scidrawing-source data-scidrawing-text-free
    {http://www.w3.org/XML/1998/namespace}space
""".split())
_COLOR_ROLES = frozenset(("shading", "zone_tint"))
_PATH_TOKEN = re.compile(r"[MmZzLlHhVvCcSsQqTtAa]|[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_DECLARATION = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.I)
_FORBIDDEN_VALUE = re.compile(r"javascript\s*:|vbscript\s*:|data\s*:\s*text/html|@import|[\\\x00-\x08\x0e-\x1f]", re.I)
_ID = r"[^\s#'\"()<>\\]+"
_URL = re.compile(r"""url\(\s*(?P<quote>['"]?)#(?P<id>""" + _ID + r""")(?P=quote)\s*\)""", re.I)
_SELECTOR = re.compile(r"(?P<tag>\*|[a-zA-Z][\w-]*)?(?P<qualifier>[.#][\w-]+)?\Z")
_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_FONT_SIZE = re.compile(rf"({_NUMBER})(px|pt|pc|mm|cm|in|em|%|)?\Z", re.I)
_LENGTH_FACTORS = {"": 1, "px": 1, "pt": 96 / 72, "pc": 16, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96}
_GLYPH = re.compile(r"(?:DejaVuSans|Arial|LiberationSans|STIX|ComputerModern)[\w-]*-[0-9a-f]{2,6}$", re.I)


class ExternalSvgError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(f"{code} {message}")


def _reject(message: str) -> None:
    raise ExternalSvgError("EXTERNAL_SVG_SECURITY_VIOLATION", message)


@dataclass(frozen=True)
class SvgText:
    content: str
    font_family: str
    font_size_user: float
    transforms: tuple[str, ...]
    is_script: bool = False


@dataclass
class ExternalSvgInspection:
    root: ET.Element
    view_box: tuple[float, float, float, float]
    texts: list[SvgText]
    colors: set[str]
    outlined_text_detected: bool
    gradient_colors: set[str] = field(default_factory=set)
    edge_text_warnings: list[dict[str, object]] = field(default_factory=list)
    role_excluded_colors: set[str] = field(default_factory=set)

    @property
    def clipped_text_risks(self) -> list[dict[str, object]]:
        return self.edge_text_warnings

    @property
    def has_native_text(self) -> bool:
        return bool(self.texts)

    @property
    def text_mode(self) -> str:
        if self.outlined_text_detected:
            return "mixed_outlined" if self.has_native_text else "outlined_paths"
        return "native_text" if self.has_native_text else "no_text"

    @property
    def text_editability_verified(self) -> bool:
        return self.has_native_text and not self.outlined_text_detected

    @property
    def chromatic_colors(self) -> list[str]:
        return sorted(value for value in self.colors if _chroma(value) > 12)


def _chroma(hex_color: str) -> int:
    channels = [int(hex_color[i:i + 2], 16) for i in (1, 3, 5)]
    return max(channels) - min(channels)


def resolve_external_svg_file(svg_file: str, base_dir: Path | None = None) -> Path | None:
    from sci_fig.ir.validator import resolve_file_in_data_roots

    if not isinstance(svg_file, str) or not svg_file.strip() or "\x00" in svg_file:
        return None
    windows = PureWindowsPath(svg_file)
    path = Path(svg_file)
    if windows.anchor or path.anchor or ".." in windows.parts or ":" in svg_file or path.suffix.lower() != ".svg":
        return None
    return resolve_file_in_data_roots(path, base_dir)


def external_svg_param_errors(params: dict) -> list[str]:
    errors = []
    digest = params.get("svg_sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{16,64}", digest):
        errors.append("svg_sha256 must be a 16–64 digit SHA-256 prefix")
    tool = params.get("plotting_tool")
    if not isinstance(tool, str) or not tool.strip():
        errors.append("plotting_tool must be a non-empty string")
    for flag in ("preserve_aspect", "allow_outlined_text"):
        if flag in params and not isinstance(params[flag], bool):
            errors.append(f"{flag} must be boolean")
    if params.get("background", "transparent") not in ("transparent", "white"):
        errors.append("background must be transparent or white")
    unknown = params.keys() - {"svg_file", "svg_sha256", "plotting_tool", "background", "preserve_aspect", "allow_outlined_text"}
    if unknown:
        errors.append(f"unknown external_svg parameters: {sorted(unknown)}")
    return errors


def load_external_svg(params: dict, base_dir: Path | None = None, namespace_prefix: str = "") -> ExternalSvgInspection:
    path = resolve_external_svg_file(params.get("svg_file"), base_dir)
    if path is None:
        raise ExternalSvgError("EXTERNAL_SVG_INVALID_PATH", "svg_file must resolve inside its allowed root to a relative .svg file")
    return inspect_and_sanitize_external_svg(path, namespace_prefix, expected_sha=params.get("svg_sha256", ""))


def _view_box(root: ET.Element) -> tuple[float, float, float, float]:
    try:
        if "viewBox" in root.attrib:
            x, y, w, h = map(float, re.split(r"[\s,]+", root.attrib["viewBox"].strip()))
        else:
            x, y = 0.0, 0.0
            w, h = (_size(root.get(k, ""), None) for k in ("width", "height"))
        if all(math.isfinite(v) for v in (x, y, w, h)) and w > 0 and h > 0:
            return x, y, w, h
    except (ValueError, TypeError):
        pass
    raise ExternalSvgError("EXTERNAL_SVG_INVALID_VIEWBOX", "expected a positive finite viewBox or absolute width and height")


def _size(value: str, parent: float | None) -> float:
    m = _FONT_SIZE.fullmatch(value.strip())
    if not m:
        return math.nan
    number, unit = float(m[1]), (m[2] or "").lower()
    if unit in ("em", "%"):
        return number * parent / (100 if unit == "%" else 1) if parent is not None else math.nan
    return number * _LENGTH_FACTORS[unit]


def _check_value(value: str) -> None:
    if _FORBIDDEN_VALUE.search(value) or re.search(r"\burl\s*\(", _URL.sub("", value), re.I):
        _reject("external resource or unsupported URL syntax")


def _declarations(css: str) -> dict[str, str]:
    props = {}
    for declaration in css.split(";"):
        if not declaration.strip():
            continue
        key, sep, value = declaration.partition(":")
        key, value = key.strip().lower(), value.strip()
        if not sep or key not in _PROPERTIES or not value or any(ch in value for ch in "!{}@"):
            _reject("unsupported CSS declaration")
        _check_value(value)
        props[key] = value
    return props


def _style_rules(css: str) -> list[tuple[int, str, str, dict[str, str]]]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules = []
    while css.strip():
        match = re.match(r"\s*([^{}]+)\{([^{}]*)\}", css)
        if not match:
            _reject("unsupported SVG stylesheet syntax")
        props = _declarations(match[2])
        for selector in match[1].split(","):
            s = _SELECTOR.fullmatch(selector.strip())
            if not s or not any(s.groups()):
                _reject("unsupported SVG selector")
            tag, qualifier = s[1] or "*", s[2] or ""
            specificity = (100 if qualifier.startswith("#") else 10 if qualifier else 0) + (tag != "*")
            rules.append((specificity, tag, qualifier, props))
        css = css[match.end():]
    return rules


def _paint(color: str, current: str) -> str | None:
    color = color.strip().lower()
    if color == "currentcolor":
        color = current.strip().lower()
    try:
        r, g, b, *alpha = getrgb(color)
    except (ValueError, TypeError):
        return None
    if alpha and alpha[0] == 0:
        return None
    return f"#{r:02X}{g:02X}{b:02X}"


def _nonzero(value: str) -> bool:
    try:
        return float(value.rstrip("%")) > 0
    except ValueError:
        return True


_TRANSFORM_FN = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")


def _affine_mul(
    m1: tuple[float, float, float, float, float, float],
    m2: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float, float, float, float]:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _parse_affine(transform: str | None) -> tuple[float, float, float, float, float, float]:
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    if not transform:
        return m
    for fn, args_str in _TRANSFORM_FN.findall(transform):
        nums = [float(v) for v in re.findall(_NUMBER, args_str)]
        fn_l = fn.lower()
        if fn_l == "matrix" and len(nums) >= 6:
            m = _affine_mul(m, (nums[0], nums[1], nums[2], nums[3], nums[4], nums[5]))
        elif fn_l == "translate" and len(nums) >= 1:
            m = _affine_mul(m, (1.0, 0.0, 0.0, 1.0, nums[0], nums[1] if len(nums) >= 2 else 0.0))
        elif fn_l == "scale" and len(nums) >= 1:
            sx = nums[0]
            sy = nums[1] if len(nums) >= 2 else sx
            m = _affine_mul(m, (sx, 0.0, 0.0, sy, 0.0, 0.0))
        elif fn_l == "rotate" and len(nums) >= 1:
            rad = math.radians(nums[0])
            ca, sa = math.cos(rad), math.sin(rad)
            if len(nums) >= 3:
                cx, cy = nums[1], nums[2]
                m = _affine_mul(m, (1.0, 0.0, 0.0, 1.0, cx, cy))
                m = _affine_mul(m, (ca, sa, -sa, ca, 0.0, 0.0))
                m = _affine_mul(m, (1.0, 0.0, 0.0, 1.0, -cx, -cy))
            else:
                m = _affine_mul(m, (ca, sa, -sa, ca, 0.0, 0.0))
        elif fn_l == "skewx" and len(nums) >= 1:
            m = _affine_mul(m, (1.0, 0.0, math.tan(math.radians(nums[0])), 1.0, 0.0, 0.0))
        elif fn_l == "skewy" and len(nums) >= 1:
            m = _affine_mul(m, (1.0, math.tan(math.radians(nums[0])), 0.0, 1.0, 0.0, 0.0))
    return m


def _coord_value(raw: str | None, ref_size: float | None = None, em_ref: float | None = None) -> float:
    if not raw:
        return math.nan
    tok = re.split(r"[\s,]+", raw.strip())[0]
    m = _FONT_SIZE.fullmatch(tok)
    if not m:
        return math.nan
    number, unit = float(m[1]), (m[2] or "").lower()
    if unit == "%":
        return number * ref_size / 100.0 if ref_size is not None else math.nan
    if unit == "em":
        return number * em_ref if em_ref is not None else math.nan
    return number * _LENGTH_FACTORS[unit]


def _has_descendant_baseline_shift(el: ET.Element) -> bool:
    """Return True if any descendant `<tspan>` carries a `baseline-shift` attribute."""
    return any(
        desc is not el and desc.tag == "tspan" and desc.get("baseline-shift") is not None
        for desc in el.iter()
    )


_CSS_IMPORTANT_RE = re.compile(r"\s*!\s*important\s*$", re.IGNORECASE)


def split_css_declarations(style_str: str) -> list[str]:
    """Split CSS inline declarations on top-level `;` per CSS Syntax §4.3.6.

    Honors comments (`/* ... */`), string literals, backslash escapes, nested
    parentheses, and unquoted `url(...)` tokens (where `/*`, `;`, and quotes do
    not start comments/strings or terminate declarations).
    """
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: str | None = None
    in_unquoted_url = False
    i = 0
    n = len(style_str)
    while i < n:
        ch = style_str[i]
        if in_unquoted_url:
            if ch == "\\" and i + 1 < n:
                buf.append(ch)
                buf.append(style_str[i + 1])
                i += 2
                continue
            buf.append(ch)
            if ch == ")":
                in_unquoted_url = False
                if depth > 0:
                    depth -= 1
            i += 1
            continue
        if quote is None and ch == "/" and i + 1 < n and style_str[i + 1] == "*":
            end_comment = style_str.find("*/", i + 2)
            if end_comment < 0:
                break
            buf.append(" ")
            i = end_comment + 2
            continue
        if ch == "\\" and i + 1 < n:
            buf.append(ch)
            buf.append(style_str[i + 1])
            i += 2
            continue
        if quote is not None:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == "(":
            tail = "".join(buf[-5:])
            is_url_open = (
                len(tail) >= 3
                and tail[-3:].lower() == "url"
                and (len(tail) == 3 or not (tail[-4].isalnum() or tail[-4] in ("_", "-")))
            )
            if is_url_open:
                j = i + 1
                while j < n and style_str[j] in (" ", "\t", "\r", "\n", "\f"):
                    j += 1
                if j < n and style_str[j] not in ("'", '"'):
                    in_unquoted_url = True
            depth += 1
            buf.append(ch)
        elif ch == ")" and depth > 0:
            depth -= 1
            buf.append(ch)
        elif ch == ";" and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    if buf:
        parts.append("".join(buf))
    return parts


def parse_inline_style(style_str: str | None) -> dict[str, str]:
    """Parse CSS inline style declarations honoring `!important` cascade priority."""
    winners: dict[str, tuple[str, bool]] = {}
    if not style_str:
        return {}
    for part in split_css_declarations(style_str):
        if ":" not in part:
            continue
        k, raw_v = part.split(":", 1)
        k = k.strip().lower()
        if not k:
            continue
        is_imp = bool(_CSS_IMPORTANT_RE.search(raw_v))
        v_clean = _CSS_IMPORTANT_RE.sub("", raw_v).strip()
        if not v_clean:
            continue
        prev = winners.get(k)
        # Normal declaration cannot override an earlier `!important` declaration (CSS Cascade 5)
        if prev is not None and prev[1] and not is_imp:
            continue
        winners[k] = (v_clean, is_imp)
    return {k: v for k, (v, _) in winners.items()}


def _get_el_svg_prop(el: ET.Element, name: str) -> str | None:
    """Read SVG presentation property with CSS inline style taking precedence over XML attribute."""
    st = parse_inline_style(el.get("style"))
    if name in st:
        return st[name]
    raw = el.get(name)
    return _CSS_IMPORTANT_RE.sub("", raw).strip() if raw is not None else None


def _is_el_display_none(el: ET.Element) -> bool:
    """Return True iff `display:none` removes this element from SVG layout and rendering."""
    return (_get_el_svg_prop(el, "display") or "").strip().lower() == "none"


def _is_el_invisible_in_layout(el: ET.Element) -> bool:
    """Return True if element still participates in SVG 2 layout but paints no visible glyphs."""
    vis = (_get_el_svg_prop(el, "visibility") or "").strip().lower()
    if vis in ("hidden", "collapse"):
        return True
    op_raw = _get_el_svg_prop(el, "opacity")
    if op_raw is not None:
        s = op_raw.strip()
        try:
            val = float(s[:-1].strip()) / 100.0 if s.endswith("%") else float(s)
            if val <= 1e-6:
                return True
        except ValueError:
            pass
    return False


def _is_el_hidden_for_reset(el: ET.Element) -> bool:
    """Return True if an SVG sibling is hidden/invisible and therefore cannot serve as baseline-reset evidence."""
    return _is_el_display_none(el) or _is_el_invisible_in_layout(el)


def _has_layout_line_break(el: ET.Element) -> bool:
    """Return True if this non-display:none `<tspan>` or any non-display:none descendant sets `x` or `y`."""
    if _is_el_display_none(el):
        return False
    if el.get("x") is not None or el.get("y") is not None:
        return True
    for child in el:
        ctag = child.tag.rsplit("}", 1)[-1] if isinstance(child.tag, str) else ""
        if ctag == "tspan" and _has_layout_line_break(child):
            return True
    return False


def _invisible_subtree_dy_effect(el: ET.Element, parent_size: float, vb_h: float | None) -> float | None:
    """Return net `dy` across an invisible-in-layout `<tspan>` subtree, or None if it breaks the line."""
    if _is_el_display_none(el):
        return 0.0
    if el.get("x") is not None or el.get("y") is not None:
        return None
    own_raw = _get_el_svg_prop(el, "font-size")
    eff_size = _size(own_raw, parent_size) if own_raw not in (None, "inherit") else parent_size
    if not math.isfinite(eff_size) or eff_size <= 0:
        eff_size = parent_size
    total_dy = 0.0
    dy_raw = el.get("dy")
    if dy_raw is not None:
        dy_val = _coord_value(dy_raw, ref_size=vb_h, em_ref=eff_size)
        if math.isfinite(dy_val) and abs(dy_val) > 1e-6:
            if abs(dy_val) > 0.65 * parent_size + 1e-6:
                return None
            total_dy += dy_val
    for child in el:
        ctag = child.tag.rsplit("}", 1)[-1] if isinstance(child.tag, str) else ""
        if ctag == "tspan":
            sub = _invisible_subtree_dy_effect(child, eff_size, vb_h)
            if sub is None:
                return None
            total_dy += sub
    if abs(total_dy) > 0.65 * parent_size + 1e-6:
        return None
    return total_dy


def sync_invisible_tspan_layout(
    el: ET.Element,
    parent_size: float,
    *,
    vb_h: float | None,
    dy_state: dict[str, Any] | None,
) -> None:
    """Propagate SVG 2 layout cursor effects (`x`/`y`/`dy`) of an invisible-in-layout `<tspan>` subtree."""
    if dy_state is None or _is_el_display_none(el):
        return
    tag = el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""
    if tag != "tspan":
        return
    own_raw = _get_el_svg_prop(el, "font-size")
    eff_size = _size(own_raw, parent_size) if own_raw not in (None, "inherit") else parent_size
    if not math.isfinite(eff_size) or eff_size <= 0:
        eff_size = parent_size
    classify_svg_script_tspan(
        "tspan",
        el,
        parent_size,
        eff_size,
        vb_h=vb_h,
        dy_state=dy_state,
        el_is_invisible=True,
    )
    for child in el:
        ctag = child.tag.rsplit("}", 1)[-1] if isinstance(child.tag, str) else ""
        if ctag == "tspan":
            sync_invisible_tspan_layout(child, eff_size, vb_h=vb_h, dy_state=dy_state)


def _build_same_line_reset_table(
    siblings: list[ET.Element] | tuple[ET.Element, ...],
    parent_size: float,
    vb_h: float | None,
) -> list[tuple[float, float] | None]:
    """Single-pass O(N) reverse table mapping `idx -> (target_sib_dy, extra_dy)` for same-line visible resets.

    Per SVG 2 VisibilityControl, `display:none` is removed from layout, whereas
    `visibility:hidden` / `opacity:0` still participate in text positioning (`x`/`y`
    starts a new line, including on nested `<tspan>` descendants) while remaining
    ineligible as visible reset evidence.
    """
    n = len(siblings)
    table: list[tuple[float, float] | None] = [None] * (n + 1)
    for idx in range(n - 1, -1, -1):
        sib = siblings[idx]
        sib_tag = sib.tag.rsplit("}", 1)[-1] if isinstance(sib.tag, str) else ""
        if sib_tag != "tspan":
            table[idx] = table[idx + 1]
            continue
        if _is_el_display_none(sib):
            table[idx] = table[idx + 1]
            continue
        if _has_layout_line_break(sib):
            table[idx] = None
            continue
        if not "".join(sib.itertext()).strip():
            table[idx] = table[idx + 1]
            continue
        sib_hidden = _is_el_hidden_for_reset(sib)
        if sib_hidden:
            net_dy = _invisible_subtree_dy_effect(sib, parent_size, vb_h)
            if net_dy is None:
                table[idx] = None
            elif abs(net_dy) > 1e-6:
                if table[idx + 1] is not None:
                    target_dy, downstream_extra = table[idx + 1]
                    table[idx] = (target_dy, downstream_extra + net_dy)
                else:
                    table[idx] = None
            else:
                table[idx] = table[idx + 1]
            continue
        sib_fs_raw = _get_el_svg_prop(sib, "font-size")
        sib_fs = _size(sib_fs_raw, parent_size) if sib_fs_raw not in (None, "inherit") else parent_size
        if not math.isfinite(sib_fs) or sib_fs <= 0:
            sib_fs = parent_size
        sib_dy_raw = sib.get("dy")
        sib_dy = _coord_value(sib_dy_raw, ref_size=vb_h, em_ref=sib_fs) if sib_dy_raw is not None else 0.0
        if not math.isfinite(sib_dy):
            sib_dy = 0.0
        sib_has_dy = sib_dy_raw is not None and abs(sib_dy) > 1e-6
        if sib_fs > 0.85 * parent_size + 1e-6:
            table[idx] = (sib_dy, 0.0) if sib_has_dy else None
            continue
        if sib_has_dy:
            if abs(sib_dy) > 0.65 * parent_size + 1e-6:
                table[idx] = None
            elif table[idx + 1] is not None:
                target_dy, downstream_extra = table[idx + 1]
                table[idx] = (target_dy, downstream_extra + sib_dy)
            else:
                table[idx] = None
        else:
            table[idx] = table[idx + 1]
    return table


def _has_same_line_body_reset(
    following_siblings: list[ET.Element] | tuple[ET.Element, ...],
    parent_size: float,
    vb_h: float | None,
    *,
    expected_cur_dy: float | None = None,
    start_idx: int = 0,
    dy_state: dict[str, Any] | None = None,
) -> float | None:
    """Return inferred script dy if a following visible normal-size sibling on the same line resets baseline."""
    if not following_siblings or start_idx >= len(following_siblings) or not math.isfinite(parent_size) or parent_size <= 0:
        return None
    cache_key = (
        id(following_siblings),
        len(following_siblings),
        round(parent_size, 6),
        round(vb_h, 6) if vb_h is not None else None,
    )
    table: list[tuple[float, float] | None] | None = None
    if dy_state is not None:
        cache = dy_state.setdefault("_reset_cache", {})
        cached = cache.get(cache_key)
        if cached is not None and cached[0] is following_siblings:
            table = cached[1]
        else:
            table = _build_same_line_reset_table(following_siblings, parent_size, vb_h)
            cache[cache_key] = (following_siblings, table)
    else:
        table = _build_same_line_reset_table(following_siblings, parent_size, vb_h)

    entry = table[start_idx]
    if entry is None:
        return None
    target_sib_dy, extra_dy = entry
    if expected_cur_dy is not None:
        if abs(expected_cur_dy + extra_dy + target_sib_dy) <= max(0.12 * parent_size, 1e-3):
            return round(expected_cur_dy, 4)
        return None
    if max(0.08 * parent_size, 1e-4) <= abs(target_sib_dy) <= 0.65 * parent_size + 1e-6:
        inferred_dy = -(target_sib_dy + extra_dy)
        if max(0.08 * parent_size, 1e-4) <= abs(inferred_dy) <= 0.65 * parent_size + 1e-6:
            return round(inferred_dy, 4)
    return None


def classify_svg_script_tspan(
    tag: str,
    el: ET.Element,
    parent_size: float,
    eff_size: float,
    *,
    vb_h: float | None,
    dy_state: dict[str, Any] | None,
    in_script: bool = False,
    baseline_shift: str = "",
    allow_trusted_data_script: bool = False,
    following_siblings: list[ET.Element] | tuple[ET.Element, ...] = (),
    sibling_start_idx: int = 0,
    trusted_script_dy: float | None = None,
    el_is_invisible: bool = False,
) -> bool:
    """Single-source SVG sub/superscript classifier shared across all SVG auditors.

    Resolves `%` `dy` against `vb_h` (viewBox height, never `parent_size`) and `em`
    against `eff_size`, tracks cumulative baseline `dy_state["cur_dy"]` and confirmed
    `dy_state["active_script"]` per `<text>`, and verifies geometric script offsets/visible
    same-line resets without trusting raw `data-script`.
    """
    if dy_state is None:
        dy_state = {"cur_dy": 0.0, "active_script": 0.0}
    if tag == "text":
        dy_state["cur_dy"] = 0.0
        dy_state["active_script"] = 0.0
        return False
    if tag != "tspan":
        return False

    size_ok = (
        math.isfinite(parent_size)
        and parent_size > 0
        and math.isfinite(eff_size)
        and eff_size > 0
    )
    starts_new_line = (el.get("x") is not None or el.get("y") is not None)
    dy_raw = el.get("dy")
    em_ref = eff_size if (math.isfinite(eff_size) and eff_size > 0) else (
        parent_size if (math.isfinite(parent_size) and parent_size > 0) else None
    )
    dy_val = _coord_value(dy_raw, ref_size=vb_h, em_ref=em_ref) if dy_raw is not None else math.nan
    has_dy = dy_raw is not None and math.isfinite(dy_val) and abs(dy_val) > 1e-6
    small_dy = has_dy and size_ok and abs(dy_val) <= 0.65 * parent_size + 1e-6

    # Invisible-in-layout spans (visibility:hidden / opacity:0) still shift text layout
    # coordinates per SVG 2: when they set x/y or dy they update cur_dy and clear
    # active_script, whereas an unpositioned zero-dy invisible span leaves active_script intact.
    if el_is_invisible:
        if starts_new_line:
            dy_state["cur_dy"] = round(dy_val, 4) if small_dy else 0.0
            dy_state["active_script"] = 0.0
        elif has_dy and not small_dy:
            dy_state["cur_dy"] = 0.0
            dy_state["active_script"] = 0.0
        elif has_dy:
            dy_state["cur_dy"] = round(float(dy_state.get("cur_dy", 0.0)) + dy_val, 4)
            dy_state["active_script"] = 0.0
        return False

    if (
        allow_trusted_data_script
        and trusted_script_dy is not None
        and size_ok
        and abs(trusted_script_dy) >= max(0.08 * parent_size, 1e-4)
        and eff_size <= parent_size * 1.001
    ):
        dy_state["cur_dy"] = round(trusted_script_dy, 4)
        dy_state["active_script"] = 1.0
        return True

    if starts_new_line:
        if small_dy:
            dy_state["cur_dy"] = round(dy_val, 4)
            if (
                abs(dy_val) >= max(0.08 * parent_size, 1e-4)
                and eff_size <= parent_size * 0.85 + 1e-6
                and _has_same_line_body_reset(
                    following_siblings,
                    parent_size,
                    vb_h,
                    expected_cur_dy=dy_val,
                    start_idx=sibling_start_idx,
                    dy_state=dy_state,
                ) is not None
            ):
                dy_state["active_script"] = 1.0
                return True
            dy_state["active_script"] = 0.0
            return False
        if has_dy and size_ok and eff_size <= parent_size * 0.85 + 1e-6:
            inferred = _has_same_line_body_reset(
                following_siblings,
                parent_size,
                vb_h,
                expected_cur_dy=None,
                start_idx=sibling_start_idx,
                dy_state=dy_state,
            )
            if inferred is not None:
                dy_state["cur_dy"] = round(inferred, 4)
                dy_state["active_script"] = 1.0
                return True
        dy_state["cur_dy"] = 0.0
        dy_state["active_script"] = 0.0
        return False

    prev_cur_dy = float(dy_state.get("cur_dy", 0.0))
    prev_active_script = bool(dy_state.get("active_script", 0.0))
    if has_dy and not small_dy:
        if size_ok and eff_size <= parent_size * 0.85 + 1e-6:
            inferred = _has_same_line_body_reset(
                following_siblings,
                parent_size,
                vb_h,
                expected_cur_dy=None,
                start_idx=sibling_start_idx,
                dy_state=dy_state,
            )
            if inferred is not None:
                dy_state["cur_dy"] = round(inferred, 4)
                dy_state["active_script"] = 1.0
                return True
        next_cur_dy = 0.0
        prev_active_script = False
    elif has_dy:
        next_cur_dy = prev_cur_dy + dy_val
    else:
        next_cur_dy = prev_cur_dy
    dy_state["cur_dy"] = round(next_cur_dy, 4)

    bs = (baseline_shift or "").strip().lower()
    ds = (el.get("data-script") or "").strip().lower()
    meaningful_offset = size_ok and abs(next_cur_dy) >= max(0.08 * parent_size, 1e-4)

    is_script = False
    if in_script and bs != "baseline" and (not has_dy or (small_dy and meaningful_offset)):
        is_script = True
    elif size_ok and bs in ("sub", "super") and eff_size <= parent_size * 1.001 and (not has_dy or small_dy):
        is_script = True
    elif (
        allow_trusted_data_script
        and size_ok
        and ds in ("sub", "super")
        and eff_size <= parent_size * 1.001
        and (not has_dy or small_dy)
    ):
        is_script = True
    elif (small_dy or (not has_dy and prev_active_script)) and meaningful_offset and eff_size <= parent_size * 0.85 + 1e-6:
        is_script = True

    dy_state["active_script"] = 1.0 if is_script else 0.0
    return is_script


def _first_coord(raw: str | None, ref_size: float | None = None, *, em_ref: float | None = None) -> float:
    val = _coord_value(raw, ref_size=ref_size, em_ref=em_ref)
    return val if math.isfinite(val) else 0.0


def _fmt_dy(value: float) -> str:
    s = f"{round(value, 2):.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _baseline_shift_target_dy(raw_shift: str, parent_fs: float) -> tuple[float, str | None]:
    """Convert CSS/SVG baseline-shift value into Illustrator-safe SVG 1.1 numeric dy (user units) & script tag."""
    val = raw_shift.strip().lower()
    if val == "sub":
        return round(parent_fs * 0.25, 2), "sub"
    if val == "super":
        return round(-parent_fs * 0.34, 2), "super"
    if val in ("baseline", "0", "0px", "0pt", "0%", "0em"):
        return 0.0, None
    # Positive baseline-shift moves UP (negative dy in SVG y-down coordinates).
    length = _size(val, parent_fs)
    if math.isfinite(length) and abs(length) > 1e-6:
        dy = round(-length, 2)
        return dy, ("sub" if dy > 0 else "super")
    return 0.0, None


def _normalize_baseline_shifts(
    root: ET.Element,
    view_box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0),
) -> dict[int, float]:
    """Replace SVG `<tspan baseline-shift="sub|super">` with SVG 1.1 numeric `dy` + `data-script`.

    Tracks temporary sub/superscript displacement (`script_dy`) separately from permanent
    line-break `dy` across nested `<tspan>` recursion within each `<text>` element,
    never placing `dy` on a whitespace-only `<tspan>`. Returns an in-memory map
    `{id(tspan_el): script_dy}` for normalized script nodes whose `dy` absorbed a wrapper line shift.
    """
    vh = view_box[3] if view_box[3] > 0 else None
    trusted_script_dys: dict[int, float] = {}

    def _walk_container(el: ET.Element, parent_fs: float) -> None:
        own_fs_raw = el.get("font-size")
        eff_fs = _size(own_fs_raw, parent_fs) if own_fs_raw not in (None, "inherit") else parent_fs
        if not math.isfinite(eff_fs) or eff_fs <= 0:
            eff_fs = parent_fs
        if el.tag == "text":
            el.attrib.pop("baseline-shift", None)
            state = {"script_dy": 0.0, "pending_line_dy": 0.0}
            _normalize_text_children(el, eff_fs, 0.0, state)
            return
        for child in list(el):
            _walk_container(child, eff_fs)

    def _emit_reset_tail(
        tail: str,
        target_base_dy: float,
        state: dict[str, float],
    ) -> ET.Element | None:
        delta = round((target_base_dy - state["script_dy"]) + state["pending_line_dy"], 2)
        state["script_dy"] = target_base_dy
        state["pending_line_dy"] = 0.0
        if abs(delta) <= 1e-6:
            return None
        reset_attrs = {"dy": _fmt_dy(delta)}
        if tail != tail.strip() or "  " in tail:
            reset_attrs["{http://www.w3.org/XML/1998/namespace}space"] = "preserve"
        reset_span = ET.Element("tspan", reset_attrs)
        reset_span.text = tail
        return reset_span

    def _normalize_text_children(
        parent_el: ET.Element,
        parent_fs: float,
        target_base_dy: float,
        state: dict[str, float],
    ) -> None:
        new_children: list[ET.Element] = []
        orig_children = list(parent_el)
        for child in orig_children:
            if child.tag != "tspan":
                _walk_container(child, parent_fs)
                new_children.append(child)
                continue

            child_fs_raw = child.get("font-size")
            child_fs = _size(child_fs_raw, parent_fs) if child_fs_raw not in (None, "inherit") else parent_fs
            if not math.isfinite(child_fs) or child_fs <= 0:
                child_fs = parent_fs

            has_explicit_y = child.get("y") is not None
            if has_explicit_y:
                state["script_dy"] = 0.0
                state["pending_line_dy"] = 0.0

            bs_raw = child.attrib.pop("baseline-shift", None)
            existing_dy_raw = child.get("dy")
            existing_dy = _coord_value(existing_dy_raw, ref_size=vh, em_ref=child_fs) if existing_dy_raw else 0.0
            if not math.isfinite(existing_dy):
                existing_dy = 0.0

            has_child_tspans = any(sub.tag == "tspan" for sub in child)
            has_direct_visible = bool((child.text or "").strip())
            has_any_visible = bool("".join(child.itertext()).strip())

            # Whitespace-only <tspan> (no visible text or descendants): never attach script dy;
            # keep script_dy pending until the next visible sibling or tail.
            if not has_any_visible:
                if has_child_tspans:
                    _normalize_text_children(child, child_fs, target_base_dy, state)
                new_children.append(child)
                tail = child.tail
                if tail and tail.strip() and (
                    abs(state["script_dy"] - target_base_dy) > 1e-6 or abs(state["pending_line_dy"]) > 1e-6
                ):
                    reset_span = _emit_reset_tail(tail, target_base_dy, state)
                    if reset_span is not None:
                        child.tail = None
                        new_children.append(reset_span)
                continue

            effective_parent_base = 0.0 if has_explicit_y else target_base_dy
            if bs_raw is not None:
                shift_dy, script_tag = _baseline_shift_target_dy(bs_raw, parent_fs)
                child_base_dy = round(effective_parent_base + shift_dy, 2)
                if script_tag and child.get("x") is None and not has_explicit_y:
                    child.set("data-script", script_tag)
                    if abs(child_base_dy) > 1e-6:
                        trusted_script_dys[id(child)] = child_base_dy
            else:
                child_base_dy = effective_parent_base

            if has_direct_visible or not has_child_tspans:
                need_shift = (
                    bs_raw is not None
                    or abs(child_base_dy - state["script_dy"]) > 1e-6
                    or abs(state["pending_line_dy"]) > 1e-6
                )
                if need_shift:
                    delta = round((child_base_dy - state["script_dy"]) + existing_dy + state["pending_line_dy"], 2)
                    if abs(delta) > 1e-6:
                        child.set("dy", _fmt_dy(delta))
                    else:
                        child.attrib.pop("dy", None)
                    state["script_dy"] = child_base_dy
                    state["pending_line_dy"] = 0.0
                if has_child_tspans:
                    _normalize_text_children(child, child_fs, child_base_dy, state)
            else:
                # Wrapper <tspan> with no direct visible text before nested <tspan> children:
                # defer dy to the first visible descendant so SVG inner dy never overrides outer dy.
                if existing_dy_raw is not None and (
                    bs_raw is not None
                    or abs(child_base_dy - state["script_dy"]) > 1e-6
                    or abs(state["pending_line_dy"]) > 1e-6
                    or _has_descendant_baseline_shift(child)
                ):
                    child.attrib.pop("dy", None)
                    state["pending_line_dy"] = round(state["pending_line_dy"] + existing_dy, 2)
                _normalize_text_children(child, child_fs, child_base_dy, state)

            new_children.append(child)
            tail = child.tail
            if tail and tail.strip() and (
                abs(state["script_dy"] - target_base_dy) > 1e-6 or abs(state["pending_line_dy"]) > 1e-6
            ):
                reset_span = _emit_reset_tail(tail, target_base_dy, state)
                if reset_span is not None:
                    child.tail = None
                    new_children.append(reset_span)

        parent_el[:] = new_children

    _walk_container(root, 16.0)
    return trusted_script_dys


_CSS_HEX_ALPHA_4 = re.compile(r"^#[0-9a-f]{4}$", re.I)
_CSS_HEX_ALPHA_8 = re.compile(r"^#[0-9a-f]{8}$", re.I)
_CSS_HEX_OPAQUE = re.compile(r"^#(?:[0-9a-f]{3}|[0-9a-f]{6})$", re.I)
_CSS_FUNC_COLOR = re.compile(r"^(rgba?|hsla?)\(\s*([^)]+?)\s*\)$", re.I)


def _parse_css_alpha(tok: str) -> float | None:
    s = tok.strip()
    if not s:
        return None
    try:
        v = float(s[:-1].strip()) / 100.0 if s.endswith("%") else float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _color_has_visible_alpha(value: str, current_color: str = "#000", *, _depth: int = 0) -> bool:
    """Return True if a CSS color value represents a paint with strictly positive alpha."""
    raw = (value or "").strip().lower()
    if not raw or raw in ("none", "transparent"):
        return False
    if raw == "currentcolor":
        if _depth >= 2:
            return False
        return _color_has_visible_alpha(current_color, "#000", _depth=_depth + 1)
    if _CSS_HEX_OPAQUE.fullmatch(raw):
        return True
    if _CSS_HEX_ALPHA_4.fullmatch(raw):
        return int(raw[4], 16) > 0
    if _CSS_HEX_ALPHA_8.fullmatch(raw):
        return int(raw[7:9], 16) > 0
    m = _CSS_FUNC_COLOR.fullmatch(raw)
    if m:
        fn = m.group(1).lower()
        body = m.group(2).strip()
        alpha_tok: str | None = None
        if "/" in body:
            parts = body.split("/")
            if len(parts) != 2:
                return False
            ch_tokens = parts[0].strip().replace(",", " ").split()
            if len(ch_tokens) != 3:
                return False
            alpha_tok = parts[1].strip()
        else:
            parts = [p.strip() for p in body.split(",")] if "," in body else body.split()
            if len(parts) == 4:
                ch_tokens = parts[:3]
                alpha_tok = parts[3]
            elif len(parts) == 3 and fn in ("rgb", "hsl"):
                ch_tokens = parts
            else:
                return False
        for ch in ch_tokens:
            cleaned = re.sub(r"(?:%|deg|rad|grad|turn)$", "", ch, flags=re.I).strip()
            try:
                if not math.isfinite(float(cleaned)):
                    return False
            except ValueError:
                return False
        if alpha_tok is not None:
            alpha_val = _parse_css_alpha(alpha_tok)
            return alpha_val is not None and alpha_val > 0.0
        return True
    return _paint(raw, current_color) is not None


def _gradient_is_visible(
    grad_el: ET.Element,
    ids: dict[str, ET.Element],
    current_color: str,
) -> bool:
    """Return True iff a `<linearGradient>`/`<radialGradient>` (following href chains) has >=1 visible `<stop>`."""
    seen: set[int] = {id(grad_el)}
    cur: ET.Element | None = grad_el
    inherited_stop_color: str | None = None
    inherited_stop_opacity: str | None = None
    while cur is not None:
        if cur.tag.rsplit("}", 1)[-1] not in ("linearGradient", "radialGradient"):
            return False
        if inherited_stop_color is None and cur.get("stop-color") not in (None, "inherit"):
            inherited_stop_color = cur.get("stop-color")
        if inherited_stop_opacity is None and cur.get("stop-opacity") not in (None, "inherit"):
            inherited_stop_opacity = cur.get("stop-opacity")
        stops = [child for child in cur if child.tag.rsplit("}", 1)[-1] == "stop"]
        if stops:
            for stop in stops:
                st_op = stop.get("stop-opacity")
                if st_op in (None, "inherit"):
                    st_op = inherited_stop_opacity if inherited_stop_opacity is not None else "1"
                if not _nonzero(st_op):
                    continue
                st_col = stop.get("stop-color")
                if st_col in (None, "inherit"):
                    st_col = inherited_stop_color if inherited_stop_color is not None else "#000"
                if _color_has_visible_alpha(st_col, current_color):
                    return True
            return False
        raw_href = (cur.get("href") or cur.get(XLINK_HREF) or cur.get(XLINK_HREF_LITERAL) or "").strip()
        if not raw_href.startswith("#"):
            return False
        nxt = ids.get(raw_href[1:])
        if nxt is None or id(nxt) in seen:
            return False
        seen.add(id(nxt))
        cur = nxt
    return False


def _pattern_is_visible(pat_el: ET.Element, ids: dict[str, ET.Element], current_color: str = "#000") -> bool:
    """Return True iff a `<pattern>` (following href chains) contains at least one visible painted element."""
    seen: set[int] = {id(pat_el)}
    cur: ET.Element | None = pat_el
    while cur is not None:
        if cur.tag.rsplit("}", 1)[-1] != "pattern":
            return False
        stack: list[tuple[ET.Element, dict[str, str]]] = [
            (cur, {"fill": "#000", "stroke": "none", "color": current_color})
        ]
        while stack:
            node, inh = stack.pop()
            if node is not cur and (
                node.get("display") == "none"
                or node.get("visibility") in ("hidden", "collapse")
                or not _nonzero(node.get("opacity", "1"))
            ):
                continue
            comp = inh | {k: v for k, v in node.attrib.items() if k in _PROPERTIES and v != "inherit"}
            ntag = node.tag.rsplit("}", 1)[-1]
            if node is not cur and ntag in _PAINTED:
                if (
                    ntag != "line"
                    and _nonzero(comp.get("fill-opacity", "1"))
                    and _color_has_visible_alpha(comp.get("fill", "#000"), comp["color"])
                ):
                    return True
                if (
                    _nonzero(comp.get("stroke-opacity", "1"))
                    and _nonzero(comp.get("stroke-width", "1"))
                    and _color_has_visible_alpha(comp.get("stroke", "none"), comp["color"])
                ):
                    return True
            for ch in node:
                if ch.tag.rsplit("}", 1)[-1] not in {
                    "defs", "clipPath", "mask", "desc", "title", "linearGradient", "radialGradient", "pattern"
                }:
                    stack.append((ch, comp))
        raw_href = (cur.get("href") or cur.get(XLINK_HREF) or cur.get(XLINK_HREF_LITERAL) or "").strip()
        if not raw_href.startswith("#"):
            return False
        nxt = ids.get(raw_href[1:])
        if nxt is None or id(nxt) in seen:
            return False
        seen.add(id(nxt))
        cur = nxt
    return False


def _paint_ref_is_visible(
    value: str,
    current_color: str,
    ids: dict[str, ET.Element] | None,
) -> bool:
    ref = _URL.search(value)
    if not ref:
        return _color_has_visible_alpha(value, current_color)
    if ids is None:
        return False
    target = ids.get(ref["id"])
    if target is None:
        tail = value[ref.end():].strip()
        return _color_has_visible_alpha(tail, current_color) if tail else False
    ttag = target.tag.rsplit("}", 1)[-1]
    if ttag in ("linearGradient", "radialGradient"):
        return _gradient_is_visible(target, ids, current_color)
    if ttag == "pattern":
        return _pattern_is_visible(target, ids, current_color)
    return False


def _has_visible_fill(computed: dict[str, str], ids: dict[str, ET.Element] | None = None) -> bool:
    """Return True if a `<path>` paints a visible non-transparent fill (never true for stroke-only paths)."""
    if not _nonzero(computed.get("fill-opacity", "1")):
        return False
    value = computed.get("fill", "#000").strip()
    if value.lower() in ("none", "transparent"):
        return False
    return _paint_ref_is_visible(value, computed.get("color", "#000"), ids)


def _has_visible_stroke(
    computed: dict[str, str],
    parent_size: float = 16.0,
    ids: dict[str, ET.Element] | None = None,
) -> bool:
    """Return True if a `<path>` paints a visible non-zero-width, non-transparent stroke."""
    if not _nonzero(computed.get("stroke-opacity", "1")):
        return False
    sw = computed.get("stroke-width", "1").strip()
    if not _nonzero(sw):
        return False
    sw_num = _size(sw, parent_size)
    if math.isfinite(sw_num) and sw_num <= 0.0:
        return False
    value = computed.get("stroke", "none").strip()
    if value.lower() in ("none", "transparent"):
        return False
    return _paint_ref_is_visible(value, computed.get("color", "#000"), ids)


def _path_bbox_transformed(
    d: str,
    affine: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float, float] | None:
    """Estimate transformed bounding box `(min_x, min_y, max_x, max_y)` of an SVG path `d`."""
    tokens = _PATH_TOKEN.findall(d)
    if not tokens:
        return None
    pts: list[tuple[float, float]] = []
    cx = cy = sx = sy = 0.0
    cmd = ""
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok.isalpha():
            cmd = tok
            i += 1
            if cmd in ("Z", "z"):
                cx, cy = sx, sy
            continue
        if not cmd:
            break
        try:
            if cmd in ("M", "m", "L", "l", "T", "t"):
                if i + 1 >= n:
                    break
                x, y = float(tokens[i]), float(tokens[i + 1])
                i += 2
                if cmd.islower():
                    cx, cy = cx + x, cy + y
                else:
                    cx, cy = x, y
                if cmd in ("M", "m"):
                    sx, sy = cx, cy
                    cmd = "l" if cmd == "m" else "L"
                pts.append((cx, cy))
            elif cmd in ("H", "h"):
                x = float(tokens[i])
                i += 1
                cx = cx + x if cmd == "h" else x
                pts.append((cx, cy))
            elif cmd in ("V", "v"):
                y = float(tokens[i])
                i += 1
                cy = cy + y if cmd == "v" else y
                pts.append((cx, cy))
            elif cmd in ("C", "c"):
                if i + 5 >= n:
                    break
                nums = [float(tokens[i + k]) for k in range(6)]
                i += 6
                if cmd == "c":
                    pts.append((cx + nums[0], cy + nums[1]))
                    pts.append((cx + nums[2], cy + nums[3]))
                    cx, cy = cx + nums[4], cy + nums[5]
                else:
                    pts.append((nums[0], nums[1]))
                    pts.append((nums[2], nums[3]))
                    cx, cy = nums[4], nums[5]
                pts.append((cx, cy))
            elif cmd in ("S", "s", "Q", "q"):
                if i + 3 >= n:
                    break
                nums = [float(tokens[i + k]) for k in range(4)]
                i += 4
                if cmd.islower():
                    pts.append((cx + nums[0], cy + nums[1]))
                    cx, cy = cx + nums[2], cy + nums[3]
                else:
                    pts.append((nums[0], nums[1]))
                    cx, cy = nums[2], nums[3]
                pts.append((cx, cy))
            elif cmd in ("A", "a"):
                if i + 6 >= n:
                    break
                x, y = float(tokens[i + 5]), float(tokens[i + 6])
                i += 7
                cx, cy = (cx + x, cy + y) if cmd == "a" else (x, y)
                pts.append((cx, cy))
            else:
                i += 1
        except ValueError:
            break
    if not pts:
        return None
    a, b, c, d_m, e, f = affine
    xs = [a * px + c * py + e for px, py in pts]
    ys = [b * px + d_m * py + f for px, py in pts]
    if not all(math.isfinite(v) for v in xs + ys):
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _has_glyph_text_cluster(
    filled_short_paths: list[tuple[str, str, bool, tuple[float, float, float, float, float, float]]],
    view_box: tuple[float, float, float, float],
) -> bool:
    """Detect baseline-aligned clusters of varied, small, unstroked closed glyph paths."""
    _, _, vw, vh = view_box
    if vw <= 0 or vh <= 0 or len(filled_short_paths) < 8:
        return False
    by_fill: dict[str, list[tuple[float, float, float, float, float, float, int]]] = {}
    for d, norm_fill, has_visible_stroke, affine in filled_short_paths:
        if "z" not in d.lower():
            continue
        if has_visible_stroke:
            continue
        bbox = _path_bbox_transformed(d, affine)
        if bbox is None:
            continue
        x0, y0, x1, y1 = bbox
        w, h = x1 - x0, y1 - y0
        if not (0.0 < w <= 0.15 * vw and 0.0 < h <= 0.15 * vh):
            continue
        by_fill.setdefault(norm_fill, []).append((x0, y0, x1, y1, w, h, len(d)))

    def _check_axis(items: list[tuple[float, float, float, float, float, float, int]], vertical: bool) -> bool:
        if len(items) < 8:
            return False
        # Sort by baseline coordinate (y1 for horizontal text, x1 for vertical text).
        ordered = sorted(items, key=(lambda it: (it[2], it[1])) if vertical else (lambda it: (it[3], it[0])))
        bands: list[list[tuple[float, float, float, float, float, float, int]]] = []
        for it in ordered:
            base = it[2] if vertical else it[3]
            size = it[4] if vertical else it[5]
            placed = False
            for band in reversed(bands):
                ref = band[-1]
                ref_base = ref[2] if vertical else ref[3]
                ref_size = ref[4] if vertical else ref[5]
                tol = 0.6 * max(size, ref_size, 1e-3)
                if abs(base - ref_base) <= tol and abs(size - ref_size) <= 0.9 * max(size, ref_size, 1e-3):
                    band.append(it)
                    placed = True
                    break
            if not placed:
                bands.append([it])
        for band in bands:
            if len(band) < 8:
                continue
            band.sort(key=(lambda it: it[1]) if vertical else (lambda it: it[0]))
            advances = sorted(it[5] if vertical else it[4] for it in band)
            med_adv = advances[len(advances) // 2]
            if med_adv <= 0:
                continue
            run = [band[0]]
            for nxt in band[1:]:
                prev = run[-1]
                gap = (nxt[1] - prev[3]) if vertical else (nxt[0] - prev[2])
                if -0.6 * med_adv <= gap <= 3.5 * med_adv:
                    run.append(nxt)
                else:
                    if len(run) >= 8 and len({(round(g[4], 2), round(g[5], 2), g[6]) for g in run}) >= 4:
                        return True
                    run = [nxt]
            if len(run) >= 8 and len({(round(g[4], 2), round(g[5], 2), g[6]) for g in run}) >= 4:
                return True
        return False

    for group in by_fill.values():
        if _check_axis(group, vertical=False) or _check_axis(group, vertical=True):
            return True
    return False


def _inspect_content(
    root: ET.Element,
    ids: dict[str, ET.Element],
    view_box: tuple[float, float, float, float],
    trusted_script_dys: dict[int, float] | None = None,
) -> tuple[
    list[SvgText],
    set[str],
    set[str],
    list[dict[str, object]],
    set[str],
    list[tuple[str, str, bool, tuple[float, float, float, float, float, float]]],
]:
    texts: list[SvgText] = []
    colors: set[str] = set()
    gradient_colors: set[str] = set()
    role_excluded_colors: set[str] = set()
    edge_warnings: list[dict[str, object]] = []
    filled_short_paths: list[tuple[str, str, bool, tuple[float, float, float, float, float, float]]] = []
    vx, vy, vw, vh = view_box
    visits = 0

    def walk(el: ET.Element, inherited: dict, parent_size: float, transforms: tuple[str, ...],
             refs: frozenset[str], *, referenced: bool = False, in_script: bool = False,
             in_text: bool = False, text_dy_state: dict[str, Any] | None = None,
             following_siblings: list[ET.Element] | tuple[ET.Element, ...] = (),
             sibling_start_idx: int = 0,
             affine: tuple[float, float, float, float, float, float] = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0),
             color_role: str | None = None,
             in_decorative: bool = False) -> None:
        nonlocal visits
        visits += 1
        if visits > 200_000 or len(refs) > 32:
            _reject("SVG reference expansion exceeds inspection limits")
        tag = el.tag
        if tag in {"defs", "clipPath", "mask", "desc", "title", "linearGradient", "radialGradient"}:
            return
        if tag in {"symbol", "pattern", "marker"} and not referenced:
            return
        if el.get("display") == "none":
            return
        if not _nonzero(el.get("opacity", "1")):
            if tag == "tspan" and in_text and text_dy_state is not None:
                sync_invisible_tspan_layout(el, parent_size, vb_h=vh, dy_state=text_dy_state)
            return
        eff_color_role = el.get("data-color-role") or color_role
        skip_cat_color = eff_color_role in _COLOR_ROLES
        computed = inherited | {k: v for k, v in el.attrib.items() if k in _PROPERTIES and v != "inherit"}
        size = _size(el.attrib["font-size"], parent_size) if el.get("font-size") not in (None, "inherit") else parent_size
        if el.get("transform"):
            transforms += (el.attrib["transform"],)
            affine = _affine_mul(affine, _parse_affine(el.attrib["transform"]))
        bs_val = (el.get("baseline-shift") or computed.get("baseline-shift") or "").strip().lower()
        next_in_text = in_text or (tag == "text")
        visible = computed.get("visibility") not in ("hidden", "collapse")
        if tag == "text":
            child_dy_state: dict[str, Any] | None = {"cur_dy": 0.0}
            is_script = classify_svg_script_tspan(
                tag,
                el,
                parent_size,
                size,
                vb_h=vh,
                dy_state=child_dy_state,
                in_script=False,
                baseline_shift=bs_val,
                allow_trusted_data_script=True,
            )
        elif tag == "tspan" and in_text:
            child_dy_state = text_dy_state if text_dy_state is not None else {"cur_dy": 0.0, "active_script": 0.0}
            is_script = classify_svg_script_tspan(
                tag,
                el,
                parent_size,
                size,
                vb_h=vh,
                dy_state=child_dy_state,
                in_script=in_script,
                baseline_shift=bs_val,
                allow_trusted_data_script=True,
                following_siblings=following_siblings,
                sibling_start_idx=sibling_start_idx,
                trusted_script_dy=(trusted_script_dys or {}).get(id(el)),
                el_is_invisible=(not visible),
            )
        else:
            child_dy_state = text_dy_state
            is_script = False
        if visible and tag in _PAINTED:
            if tag == "path" and not in_decorative:
                d_attr = el.get("d", "")
                if len(d_attr) <= 400 and _has_visible_fill(computed, ids):
                    fill_val = computed.get("fill", "#000")
                    norm_fill = _paint(fill_val, computed["color"]) or re.sub(r"\s+", "", fill_val.strip().lower())
                    filled_short_paths.append(
                        (d_attr, norm_fill, _has_visible_stroke(computed, size, ids), affine)
                    )
            painted = False
            channel_opacity = ("fill-opacity", "stroke-opacity")
            for channel, opacity in zip(("fill", "stroke"), channel_opacity):
                if not _nonzero(computed.get(opacity, "1")):
                    continue
                if channel == "stroke" and not _nonzero(computed.get("stroke-width", "1")):
                    continue
                if channel == "fill" and tag == "line":
                    continue
                value = computed[channel]
                if value.strip().lower() in ("none", "transparent"):
                    continue
                painted = True
                ref = _URL.search(value)
                if ref:
                    target = ids[ref["id"]]
                    if target.tag == "pattern" and ref["id"] not in refs:
                        walk(
                            target,
                            computed,
                            size,
                            transforms,
                            refs | {ref["id"]},
                            referenced=True,
                            in_script=is_script,
                            affine=affine,
                            color_role=eff_color_role,
                            in_decorative=True,
                        )
                    seen = {ref["id"]}
                    while target.tag in {"linearGradient", "radialGradient"}:
                        stops = list(target.iter("stop"))
                        if stops or not target.get("href"):
                            # Repeated offsets mark abrupt changes, e.g. discrete legend bins.
                            # Only smooth stops are excluded from categorical comparisons.
                            offsets = []
                            for stop in stops:
                                offset = stop.get("offset", "0").strip()
                                try:
                                    offsets.append(float(offset.rstrip("%")) / (100 if offset.endswith("%") else 1))
                                except ValueError:
                                    offsets.append(0.0)
                            smooth = len(stops) > 1 and all(0 <= a < b <= 1 for a,b in zip(offsets, offsets[1:]))
                            for stop in stops:
                                if _nonzero(stop.get("stop-opacity", target.get("stop-opacity", "1"))):
                                    color = _paint(stop.get("stop-color", target.get("stop-color", "#000")), computed["color"])
                                    if color:
                                        if smooth:
                                            gradient_colors.add(color)
                                        elif skip_cat_color:
                                            role_excluded_colors.add(color)
                                        else:
                                            colors.add(color)
                            break
                        next_id = target.attrib["href"][1:]
                        if next_id in seen:
                            break
                        seen.add(next_id)
                        target = ids[next_id]
                else:
                    color = _paint(value, computed["color"])
                    if color:
                        if skip_cat_color:
                            role_excluded_colors.add(color)
                        else:
                            colors.add(color)
            if painted and tag in ("text", "tspan"):
                content = ((el.text or "") + "".join(child.tail or "" for child in el)).strip()
                if content:
                    texts.append(SvgText(content, computed.get("font-family", ""), size, transforms, is_script=is_script))
            if painted and tag == "text" and not referenced:
                full_text = "".join(el.itertext()).strip()
                if full_text and math.isfinite(size) and size > 0:
                    lx = _first_coord(el.get("x"), vw, em_ref=size) if el.get("x") is not None else (
                        _first_coord(el[0].get("x"), vw, em_ref=size) if len(el) and el[0].tag == "tspan" and el[0].get("x") is not None else 0.0
                    )
                    ly = _first_coord(el.get("y"), vh, em_ref=size) if el.get("y") is not None else (
                        _first_coord(el[0].get("y"), vh, em_ref=size) if len(el) and el[0].tag == "tspan" and el[0].get("y") is not None else 0.0
                    )
                    if el.get("dx") is not None:
                        lx += _first_coord(el.get("dx"), vw, em_ref=size)
                    elif not (el.text or "").strip() and len(el) and el[0].tag == "tspan" and el[0].get("dx") is not None:
                        lx += _first_coord(el[0].get("dx"), vw, em_ref=size)
                    if el.get("dy") is not None:
                        ly += _first_coord(el.get("dy"), vh, em_ref=size)
                    elif not (el.text or "").strip() and len(el) and el[0].tag == "tspan" and el[0].get("dy") is not None:
                        ly += _first_coord(el[0].get("dy"), vh, em_ref=size)
                    a, b, c, d, e, f = affine
                    tx = a * lx + c * ly + e
                    ty = b * lx + d * ly + f
                    scale_f = min(math.hypot(a, b), math.hypot(c, d))
                    eff_fs = size * scale_f
                    if math.isfinite(tx) and math.isfinite(ty) and math.isfinite(eff_fs) and eff_fs > 0:
                        threshold = 0.45 * eff_fs
                        near_edges = []
                        if tx - vx < threshold:
                            near_edges.append("left")
                        if (vx + vw) - tx < threshold:
                            near_edges.append("right")
                        if ty - vy < threshold:
                            near_edges.append("top")
                        if (vy + vh) - ty < threshold:
                            near_edges.append("bottom")
                        if near_edges:
                            edge_warnings.append({
                                "content": full_text,
                                "x": round(tx, 3),
                                "y": round(ty, 3),
                                "font_size_user": round(eff_fs, 3),
                                "edges": near_edges,
                                "threshold_user": round(threshold, 3),
                                "message": (
                                    f"Text {full_text!r} at ({tx:.2f}, {ty:.2f}) is within 0.45*font_size "
                                    f"({threshold:.2f}) of viewBox {', '.join(near_edges)} boundary"
                                ),
                            })
        if tag == "use":
            ref = el.get("href", "")[1:]
            if ref in ids and ref not in refs:
                target = ids[ref]
                if any(t.tag in {"text", "tspan"} for t in target.iter()):
                    _reject("cloned SVG text is unsupported for font and editability audit")
                ux = _first_coord(el.get("x"), vw, em_ref=size) if el.get("x") is not None else 0.0
                uy = _first_coord(el.get("y"), vh, em_ref=size) if el.get("y") is not None else 0.0
                use_affine = _affine_mul(affine, (1.0, 0.0, 0.0, 1.0, ux, uy)) if (ux or uy) else affine
                walk(
                    target,
                    computed,
                    size,
                    transforms,
                    refs | {ref},
                    referenced=True,
                    in_script=is_script,
                    affine=use_affine,
                    color_role=eff_color_role,
                    in_decorative=in_decorative,
                )
        if visible and tag in _PAINTED:
            for marker in ("marker-start", "marker-mid", "marker-end"):
                ref = _URL.search(computed.get(marker, ""))
                if ref and ref["id"] not in refs:
                    walk(
                        ids[ref["id"]],
                        computed,
                        size,
                        transforms,
                        refs | {ref["id"]},
                        referenced=True,
                        in_script=is_script,
                        affine=affine,
                        color_role=eff_color_role,
                        in_decorative=True,
                    )
        children = list(el)
        for idx, child in enumerate(children):
            walk(
                child,
                computed,
                size,
                transforms,
                refs,
                in_script=is_script,
                in_text=next_in_text,
                text_dy_state=child_dy_state,
                following_siblings=children if next_in_text else (),
                sibling_start_idx=(idx + 1) if next_in_text else 0,
                affine=affine,
                color_role=eff_color_role,
                in_decorative=in_decorative,
            )

    walk(root, {"fill": "#000", "stroke": "none", "color": "#000"}, 16, (), frozenset())
    return texts, colors, gradient_colors, edge_warnings, role_excluded_colors, filled_short_paths


def inspect_and_sanitize_external_svg(
    svg_path: Path, namespace_prefix: str, *, expected_sha: str | None = None,
) -> ExternalSvgInspection:
    try:
        raw = svg_path.read_bytes()
    except OSError as exc:
        raise ExternalSvgError("EXTERNAL_SVG_INVALID_PATH", f"could not read {svg_path.name}") from exc
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha is not None and (
        not isinstance(expected_sha, str)
        or not re.fullmatch(r"[0-9a-fA-F]{16,64}", expected_sha)
        or not digest.startswith(expected_sha.lower())
    ):
        raise ExternalSvgError("EXTERNAL_SVG_HASH_MISMATCH", f"{svg_path.name} has SHA-256 prefix {digest[:16]}")
    try:
        content = raw.decode("utf-8-sig")
        if "\x00" in content or _DECLARATION.search(content) or re.search(r"<\?(?!xml\s)", content, re.I):
            _reject("XML declarations other than the XML header, DOCTYPE and entities are forbidden")
        root = ET.fromstring(content)
    except (ET.ParseError, UnicodeDecodeError) as exc:
        raise ExternalSvgError("EXTERNAL_SVG_SECURITY_VIOLATION", "invalid UTF-8 SVG XML") from exc
    if root.tag not in ("svg", f"{{{SVG_NS}}}svg"):
        _reject("expected an SVG root")
    view_box = _view_box(root)
    rules = []
    ids: dict[str, ET.Element] = {}
    prefix = f"ext_{hashlib.sha256(namespace_prefix.encode()).hexdigest()}_"
    outlined = False
    stack = [(root, 0)]
    while stack:
        el, depth = stack.pop()
        if depth > 64:
            _reject("SVG nesting exceeds 64 levels")
        el.tag = el.tag.removeprefix(f"{{{SVG_NS}}}")
        if el.tag not in _ELEMENTS:
            _reject(f"unsupported SVG element: {el.tag}")
        if el is not root and el.tag == "svg":
            _reject("nested SVG viewports are unsupported")
        href = el.attrib.pop(XLINK_HREF, None)
        if href is not None:
            if "href" in el.attrib:
                _reject("ambiguous href")
            el.set("href", href)
        for attr, value in el.attrib.items():
            if attr not in _ATTRIBUTES:
                _reject(f"unsupported SVG attribute: {attr}")
            _check_value(value)
            if attr == "data-script" and value not in ("sub", "super"):
                _reject(f"unsupported data-script value: {value}")
            if attr == "data-color-role" and (el is root or value not in _COLOR_ROLES):
                _reject(f"unsupported data-color-role value: {value}")
            if attr == "data-scidrawing-source" and (el is not root or value != "draw2d"):
                _reject(f"unsupported data-scidrawing-source value: {value}")
            if attr == "data-scidrawing-text-free" and (el is not root or value not in ("true", "false")):
                _reject(f"unsupported data-scidrawing-text-free value: {value}")
            if attr == "href":
                if el.tag == "image":
                    if not re.fullmatch(r"data:image/(?:png|jpeg);base64,[A-Za-z0-9+/]+={0,2}", value):
                        _reject("SVG images require embedded PNG or JPEG")
                elif not re.fullmatch(rf"#{_ID}", value):
                    _reject("only local fragment href references are allowed")
        original_id = el.get("id")
        if original_id is not None:
            if original_id in ids or not re.fullmatch(_ID, original_id):
                _reject("invalid or duplicate SVG ID")
            ids[original_id] = el
            if original_id.startswith("text_"):
                tags = {child.tag.rsplit("}", 1)[-1] for child in el.iter()}
                outlined |= bool(tags & {"path", "use"}) and "text" not in tags
            outlined |= el.tag == "path" and bool(_GLYPH.search(original_id))
        for child in list(el):
            child_tag = child.tag.removeprefix(f"{{{SVG_NS}}}")
            if child_tag in {"metadata", "style"}:
                el.remove(child)
                if child_tag == "style":
                    if len(child) or set(child.attrib) - {"type"}:
                        _reject("invalid SVG style element")
                    rules.extend(_style_rules(child.text or ""))
            else:
                stack.append((child, depth + 1))

    rules.sort(key=lambda row: row[0])
    for el in root.iter():
        style = {}
        for _, tag, qualifier, props in rules:
            if tag not in ("*", el.tag):
                continue
            if qualifier.startswith("#") and el.get("id") != qualifier[1:]:
                continue
            if qualifier.startswith(".") and qualifier[1:] not in el.get("class", "").split():
                continue
            style.update(props)
        style.update(_declarations(el.attrib.pop("style", "")))
        el.attrib.update(style)
        for value in el.attrib.values():
            for ref in _URL.finditer(value):
                if ref["id"] not in ids:
                    _reject("unresolved SVG fragment reference")
        if el.get("href", "").startswith("#") and el.attrib["href"][1:] not in ids:
            _reject("unresolved SVG href reference")
    # Strip any untrusted raw data-script attributes before normalization so ONLY
    # legitimately normalized baseline-shift elements carry internal data-script.
    for el in root.iter():
        el.attrib.pop("data-script", None)
    trusted_script_dys = _normalize_baseline_shifts(root, view_box)
    (
        texts,
        colors,
        gradient_colors,
        edge_warnings,
        role_excluded_colors,
        filled_short_paths,
    ) = _inspect_content(root, ids, view_box, trusted_script_dys)
    glyph_like_paths = len(filled_short_paths)
    is_draw2d_text_free = (
        root.get("data-scidrawing-source") == "draw2d"
        and root.get("data-scidrawing-text-free") == "true"
        and not texts
    )
    if not texts and glyph_like_paths >= 20:
        if is_draw2d_text_free:
            outlined |= _has_glyph_text_cluster(filled_short_paths, view_box)
        else:
            outlined = True

    for el in root.iter():
        for attr, value in el.attrib.items():
            if attr == "id":
                el.set(attr, prefix + value)
            elif attr == "href" and value.startswith("#"):
                el.set(attr, "#" + prefix + value[1:])
            else:
                el.set(attr, _URL.sub(lambda m: f"url(#{prefix}{m['id']})", value))
        el.attrib.pop("class", None)
        if "href" in el.attrib:
            el.set(XLINK_HREF_LITERAL, el.attrib.pop("href"))
    # Keep sanitized SVGs valid both as standalone rasterization inputs and
    # when they are embedded in the compiler's SVG document.  Literal keys are
    # intentional here because the project serializes unqualified ElementTree
    # tags and attributes without registering an XML namespace prefix.
    root.set(XLINK_NS_DECL, "http://www.w3.org/1999/xlink")
    root.set("viewBox", " ".join(map(str, view_box)))
    root.set("overflow", "hidden")
    return ExternalSvgInspection(
        root,
        view_box,
        texts,
        colors,
        outlined,
        gradient_colors,
        edge_warnings,
        role_excluded_colors,
    )


def place_external_svg(inspection: ExternalSvgInspection, params: dict, box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    x, y, w, h = box
    vx, vy, vw, vh = inspection.view_box
    root = inspection.root
    if params.get("preserve_aspect", True):
        scale = min(w / vw, h / vh)
        fitted_w, fitted_h = vw * scale, vh * scale
        x, y = x + (w - fitted_w) / 2, y + (h - fitted_h) / 2
        w, h = fitted_w, fitted_h
    root.attrib.update({"x": str(x), "y": str(y), "width": str(w), "height": str(h), "preserveAspectRatio": "none"})
    if params.get("background") == "white":
        root.insert(0, ET.Element("rect", {"x": str(vx), "y": str(vy), "width": str(vw), "height": str(vh), "fill": "#fff"}))
    return x, y, w, h


def rasterize_external_svg_to_png(sanitized_svg_text: str, width_mm: float, height_mm: float, dpi: int) -> bytes:
    from sci_fig.backends.capabilities import find_chrome_bin
    from sci_fig.export.publication import _run_chrome_raster

    chrome = find_chrome_bin()
    if chrome is None:
        raise RuntimeError("BACKEND_UNAVAILABLE headless Chrome/Edge is required for an external SVG picture")
    dpi = max(320, int(dpi))
    image = _run_chrome_raster(chrome, sanitized_svg_text, width_mm, height_mm, dpi, transparent=True)
    out = io.BytesIO()
    image.save(out, format="PNG", dpi=(dpi, dpi))
    return out.getvalue()
