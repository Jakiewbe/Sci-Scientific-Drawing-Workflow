"""Validate, inspect, and place independent scientific SVG display assets."""
from __future__ import annotations

import hashlib
import io
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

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
    patternUnits patternContentUnits patternTransform overflow
    {http://www.w3.org/XML/1998/namespace}space
""".split())
_DECLARATION = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.I)
_FORBIDDEN_VALUE = re.compile(r"javascript\s*:|vbscript\s*:|data\s*:\s*text/html|@import|[\\\x00-\x08\x0e-\x1f]", re.I)
_ID = r"[^\s#'\"()<>\\]+"
_URL = re.compile(r"""url\(\s*(?P<quote>['"]?)#(?P<id>""" + _ID + r""")(?P=quote)\s*\)""", re.I)
_SELECTOR = re.compile(r"(?P<tag>\*|[a-zA-Z][\w-]*)?(?P<qualifier>[.#][\w-]+)?\Z")
_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_FONT_SIZE = re.compile(rf"({_NUMBER})(px|pt|pc|mm|cm|in|em|%|)?\Z")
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


@dataclass
class ExternalSvgInspection:
    root: ET.Element
    view_box: tuple[float, float, float, float]
    texts: list[SvgText]
    colors: set[str]
    outlined_text_detected: bool
    gradient_colors: set[str] = field(default_factory=set)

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
    number, unit = float(m[1]), m[2] or ""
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


def _inspect_content(root: ET.Element, ids: dict[str, ET.Element]) -> tuple[list[SvgText], set[str], set[str]]:
    texts: list[SvgText] = []
    colors: set[str] = set()
    gradient_colors: set[str] = set()
    visits = 0

    def walk(el: ET.Element, inherited: dict, parent_size: float, transforms: tuple[str, ...],
             refs: frozenset[str], *, referenced: bool = False) -> None:
        nonlocal visits
        visits += 1
        if visits > 200_000 or len(refs) > 32:
            _reject("SVG reference expansion exceeds inspection limits")
        tag = el.tag
        if tag in {"defs", "clipPath", "mask", "desc", "title", "linearGradient", "radialGradient"}:
            return
        if tag in {"symbol", "pattern", "marker"} and not referenced:
            return
        if el.get("display") == "none" or not _nonzero(el.get("opacity", "1")):
            return
        computed = inherited | {k: v for k, v in el.attrib.items() if k in _PROPERTIES and v != "inherit"}
        size = _size(el.attrib["font-size"], parent_size) if el.get("font-size") not in (None, "inherit") else parent_size
        if el.get("transform"):
            transforms += (el.attrib["transform"],)
        visible = computed.get("visibility") not in ("hidden", "collapse")
        if visible and tag in _PAINTED:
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
                        walk(target, computed, size, transforms, refs | {ref["id"]}, referenced=True)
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
                                        (gradient_colors if smooth else colors).add(color)
                            break
                        next_id = target.attrib["href"][1:]
                        if next_id in seen:
                            break
                        seen.add(next_id)
                        target = ids[next_id]
                else:
                    color = _paint(value, computed["color"])
                    if color:
                        colors.add(color)
            if painted and tag in ("text", "tspan"):
                content = ((el.text or "") + "".join(child.tail or "" for child in el)).strip()
                if content:
                    texts.append(SvgText(content, computed.get("font-family", ""), size, transforms))
        if tag == "use":
            ref = el.get("href", "")[1:]
            if ref in ids and ref not in refs:
                target = ids[ref]
                if any(t.tag in {"text", "tspan"} for t in target.iter()):
                    _reject("cloned SVG text is unsupported for font and editability audit")
                walk(target, computed, size, transforms, refs | {ref}, referenced=True)
        if visible and tag in _PAINTED:
            for marker in ("marker-start", "marker-mid", "marker-end"):
                ref = _URL.search(computed.get(marker, ""))
                if ref and ref["id"] not in refs:
                    walk(ids[ref["id"]], computed, size, transforms, refs | {ref["id"]}, referenced=True)
        for child in el:
            walk(child, computed, size, transforms, refs)

    walk(root, {"fill": "#000", "stroke": "none", "color": "#000"}, 16, (), frozenset())
    return texts, colors, gradient_colors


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
    glyph_like_paths = 0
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
        if el.tag in {"path", "use"} and len(el.get("d", "")) <= 400:
            glyph_like_paths += 1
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
    texts, colors, gradient_colors = _inspect_content(root, ids)
    outlined |= not texts and glyph_like_paths >= 20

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
    return ExternalSvgInspection(root, view_box, texts, colors, outlined, gradient_colors)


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
