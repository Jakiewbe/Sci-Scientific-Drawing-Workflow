"""Chemical formula tokenizer and rich-text emitters for SVG and PPTX."""
from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from typing import List, Optional, Tuple
from xml.etree import ElementTree as ET

from pptx.oxml.xmlchemy import OxmlElement
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Pt

ALLOWED_FONT_FAMILIES: Tuple[str, ...] = (
    "Arial", "Helvetica", "Times New Roman", "Calibri", "DejaVu Sans", "DejaVu Serif",
    "SimSun", "Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Noto Serif CJK SC",
    "Songti SC", "PingFang SC",
)
CJK_FONT_FAMILIES: Tuple[str, ...] = (
    "SimSun", "Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Noto Serif CJK SC",
    "Songti SC", "PingFang SC",
)
CJK_FONT_ALIASES: dict[str, str] = {
    "noto sans sc": "Noto Sans CJK SC",
    "noto serif sc": "Noto Serif CJK SC",
    "source han sans sc": "Noto Sans CJK SC",
    "source han serif sc": "Noto Serif CJK SC",
    "思源黑体": "Noto Sans CJK SC",
    "思源宋体": "Noto Serif CJK SC",
    "宋体": "SimSun",
    "simsun-extb": "SimSun",
    "nsimsun": "SimSun",
    "新宋体": "SimSun",
    "微软雅黑": "Microsoft YaHei",
    "yahei": "Microsoft YaHei",
    "黑体": "SimHei",
    "苹方": "PingFang SC",
    "pingfang": "PingFang SC",
    "华文宋体": "Songti SC",
}
LATIN_FONT_ALIASES: dict[str, str] = {
    "times": "Times New Roman",
    "helvetica neue": "Helvetica",
    "arial unicode ms": "Arial",
}
DEFAULT_FONT_FAMILY: str = "Arial"
DEFAULT_CJK_FONT_FAMILY: str = "SimSun"


_figure_cjk = ContextVar("figure_cjk", default=None)


@contextmanager
def figure_cjk_context(meta_or_font: object):
    """Set figure-level CJK font family in the active ContextVar for all rich-text measurements."""
    cjk = meta_or_font.get("cjk_font_family") if isinstance(meta_or_font, dict) else meta_or_font
    eff = cjk if isinstance(cjk, str) and cjk.strip() else None
    token = _figure_cjk.set(eff)
    try:
        yield eff
    finally:
        _figure_cjk.reset(token)


def with_figure_typography(compile_fn):
    """Apply the figure pair to every rich label, including backend-generated labels."""
    @wraps(compile_fn)
    def compile_with_fonts(ir, *args, **kwargs):
        meta = ir.get("meta") if isinstance(ir, dict) else None
        with figure_cjk_context(meta):
            return compile_fn(ir, *args, **kwargs)
    return compile_with_fonts


def normalize_cjk_font_family(font_family: Optional[str]) -> str:
    if font_family is None or not str(font_family).strip():
        return DEFAULT_CJK_FONT_FAMILY
    cleaned = str(font_family).strip().strip("'\"")
    cleaned = CJK_FONT_ALIASES.get(cleaned.lower(), cleaned)
    if cleaned not in CJK_FONT_FAMILIES:
        raise ValueError(
            f"DISALLOWED_FONT_FAMILY cjk_font_family={font_family!r}; allowed values are {list(CJK_FONT_FAMILIES)}"
        )
    return cleaned


def normalize_font_family(font_family: Optional[str]) -> str:
    """Enforce the global publication font whitelist (Latin and East Asian families)."""
    if font_family is None or not str(font_family).strip():
        return DEFAULT_FONT_FAMILY
    cleaned = str(font_family).strip().strip("'\"")
    low = cleaned.lower()
    cleaned = LATIN_FONT_ALIASES.get(low, CJK_FONT_ALIASES.get(low, cleaned))
    if cleaned not in ALLOWED_FONT_FAMILIES:
        raise ValueError(
            f"DISALLOWED_FONT_FAMILY font_family={font_family!r}; allowed values are {list(ALLOWED_FONT_FAMILIES)}"
        )
    return cleaned

_UNICODE_SUB_MAP: dict[str, str] = {
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4",
    "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
    "₊": "+", "₋": "−", "₌": "=", "₍": "(", "₎": ")",
    "ₐ": "a", "ₑ": "e", "ₒ": "o", "ₓ": "x", "ₔ": "ə",
    "ₕ": "h", "ₖ": "k", "ₗ": "l", "ₘ": "m", "ₙ": "n",
    "ₚ": "p", "ₛ": "s", "ₜ": "t",
    "ᵢ": "i", "ᵣ": "r", "ᵤ": "u", "ᵥ": "v", "ⱼ": "j",
}
_UNICODE_SUPER_MAP: dict[str, str] = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁺": "+", "⁻": "−", "⁼": "=", "⁽": "(", "⁾": ")",
    "ⁿ": "n", "ⁱ": "i",
}
_UNICODE_SUB_CHARS = "".join(re.escape(c) for c in _UNICODE_SUB_MAP)
_UNICODE_SUPER_CHARS = "".join(re.escape(c) for c in _UNICODE_SUPER_MAP)
_SUB_MINUS_RE = re.compile(r"(?:(?<=^)|(?<=\d)|(?<=[(\s]))-|-(?:(?=$)|(?=\d)|(?=[)\s]))")

# Unbraced subscripts match digits ONLY (Fe_3O_4 -> Fe + sub(3) + O + sub(4));
# unbraced superscripts match ion charges (Li^+, Fe^3+, SO_4^2-) or digits; braces allow arbitrary text.
# Raw Unicode sub/superscripts (₂, ³⁺, ⁻, ₚ, etc.) normalize to the same structured runs.
_TOKEN_RE = re.compile(
    rf"(_\{{[^}}]+\}}|_[0-9]+|\^\{{[^}}]+\}}|\^[0-9]*[+\-\u2212]|\^[0-9]+|[{_UNICODE_SUB_CHARS}]+|[{_UNICODE_SUPER_CHARS}]+)"
)


def _normalize_script_value(val: str, mode: str) -> str:
    """Normalize nested Unicode script glyphs and typographic minus signs inside script runs."""
    if mode == "super":
        val = "".join(_UNICODE_SUPER_MAP.get(ch, ch) for ch in val)
        return val.replace("-", "−")
    if mode == "sub":
        val = "".join(_UNICODE_SUB_MAP.get(ch, ch) for ch in val)
        return _SUB_MINUS_RE.sub("−", val)
    return val


def parse_chem_runs(text: str) -> List[Tuple[str, str]]:
    """Split text into [(segment, mode)] where mode in {'normal', 'sub', 'super'}."""
    text = normalize_scientific_symbols(text)
    runs: List[Tuple[str, str]] = []
    pos = 0
    for m in _TOKEN_RE.finditer(text):
        if m.start() > pos:
            seg = text[pos : m.start()]
            if runs and runs[-1][1] == "normal":
                runs[-1] = (runs[-1][0] + seg, "normal")
            else:
                runs.append((seg, "normal"))
        tok = m.group(0)
        if tok.startswith("_"):
            mode = "sub"
            val = tok[2:-1] if tok.startswith("_{") and tok.endswith("}") else tok[1:]
        elif tok.startswith("^"):
            mode = "super"
            val = tok[2:-1] if tok.startswith("^{") and tok.endswith("}") else tok[1:]
        elif tok[0] in _UNICODE_SUB_MAP:
            mode = "sub"
            val = "".join(_UNICODE_SUB_MAP[c] for c in tok)
        else:
            mode = "super"
            val = "".join(_UNICODE_SUPER_MAP[c] for c in tok)
        val = _normalize_script_value(val, mode)
        if runs and runs[-1][1] == mode:
            runs[-1] = (runs[-1][0] + val, mode)
        else:
            runs.append((val, mode))
        pos = m.end()
    if pos < len(text):
        tail = text[pos:]
        if runs and runs[-1][1] == "normal":
            runs[-1] = (runs[-1][0] + tail, "normal")
        else:
            runs.append((tail, "normal"))
    return runs or [(text, "normal")]


_MATH_SPAN = re.compile(r"\$([^$\n]+)\$")
_SYMBOLS = {
    r"\alpha": "α", r"\beta": "β", r"\gamma": "γ", r"\delta": "δ", r"\epsilon": "ε",
    r"\varepsilon": "ϵ", r"\zeta": "ζ", r"\eta": "η", r"\theta": "θ", r"\vartheta": "ϑ",
    r"\iota": "ι", r"\kappa": "κ", r"\lambda": "λ", r"\mu": "μ", r"\nu": "ν",
    r"\xi": "ξ", r"\pi": "π", r"\varpi": "ϖ", r"\rho": "ρ", r"\varrho": "ϱ",
    r"\sigma": "σ", r"\varsigma": "ς", r"\tau": "τ", r"\upsilon": "υ", r"\phi": "φ",
    r"\varphi": "ϕ", r"\chi": "χ", r"\psi": "ψ", r"\omega": "ω",
    r"\Alpha": "Α", r"\Beta": "Β", r"\Epsilon": "Ε", r"\Zeta": "Ζ", r"\Eta": "Η",
    r"\Iota": "Ι", r"\Kappa": "Κ", r"\Mu": "Μ", r"\Nu": "Ν", r"\Omicron": "Ο",
    r"\Rho": "Ρ", r"\Tau": "Τ", r"\Chi": "Χ",
    r"\Gamma": "Γ", r"\Delta": "Δ", r"\Theta": "Θ", r"\Lambda": "Λ", r"\Xi": "Ξ",
    r"\Pi": "Π", r"\Sigma": "Σ", r"\Upsilon": "Υ", r"\Phi": "Φ", r"\Psi": "Ψ", r"\Omega": "Ω",
    r"\pm": "±", r"\mp": "∓", r"\times": "×", r"\cdot": "·", r"\cdots": "⋯",
    r"\degree": "°", r"\circ": "°", r"\infty": "∞", r"\approx": "≈", r"\sim": "∼",
    r"\le": "≤", r"\leq": "≤", r"\ge": "≥", r"\geq": "≥", r"\neq": "≠",
    r"\rightarrow": "→", r"\to": "→", r"\leftarrow": "←", r"\gets": "←",
    r"\leftrightarrow": "↔", r"\rightleftarrows": "⇄", r"\rightleftharpoons": "⇌",
    r"\uparrow": "↑", r"\downarrow": "↓", r"\updownarrow": "↕", r"\dashrightarrow": "⇢",
    r"\hbar": "ℏ", r"\ell": "ℓ", r"\partial": "∂", r"\nabla": "∇", r"\angstrom": "Å", r"\AA": "Å",
    r"\ddagger": "‡", r"\dagger": "†", r"\checkmark": "✓",
}
_SYMBOL_CMD_RE = re.compile(r"\\([A-Za-z]+)")


def normalize_scientific_symbols(text: str) -> str:
    """Convert whole TeX-like scientific commands to stable Unicode glyphs without prefix collisions."""
    return _SYMBOL_CMD_RE.sub(lambda m: _SYMBOLS.get("\\" + m.group(1), m.group(0)), str(text))
_MATH_TOKEN = re.compile(
    rf"(?P<script>[_^])(?P<value>\{{(?:\\mathrm\{{[^{{}}]*\}}|[^{{}}])+\}}|\\[A-Za-z]+|[^{{}}])"
    rf"|(?P<usub>[{_UNICODE_SUB_CHARS}]+)|(?P<usuper>[{_UNICODE_SUPER_CHARS}]+)"
    r"|\\mathrm\{(?P<roman>[^{}]*)\}|\\[A-Za-z]+|[A-Za-z]+|.", re.DOTALL
)


def parse_rich_runs(text: str) -> List[Tuple[str, str, bool]]:
    """Keep chemistry outside paired dollars. Only standalone math variables are italic."""
    text = normalize_scientific_symbols(text)
    runs: List[Tuple[str, str, bool]] = []
    pos = 0
    for span in _MATH_SPAN.finditer(text):
        if span.start() > pos:
            runs.extend((s, mode, False) for s, mode in parse_chem_runs(text[pos:span.start()]))
        start = len(runs)
        for token in _MATH_TOKEN.finditer(span[1]):
            value, mode, italic = token[0], "normal", False
            if token["script"]:
                mode = "sub" if token["script"] == "_" else "super"
                value = token["value"]
                if value.startswith("{"):
                    value = value[1:-1]
                value = re.sub(r"\\mathrm\{([^{}]*)\}", r"\1", value)
                value = re.sub(r"\\[A-Za-z]+", lambda m: _SYMBOLS.get(m[0], m[0]), value)
                value = _normalize_script_value(value, mode)
            elif token["usub"]:
                mode = "sub"
                value = _normalize_script_value(token["usub"], "sub")
            elif token["usuper"]:
                mode = "super"
                value = _normalize_script_value(token["usuper"], "super")
            elif token["roman"] is not None:
                value = token["roman"]
            elif value in ("{", "}"):
                continue
            else:
                value = _SYMBOLS.get(value, value)
                italic = len(value) == 1 and value.isascii() and value.isalpha()
            if len(runs) > start and runs[-1][1:] == (mode, italic):
                value = runs.pop()[0] + value
            runs.append((value, mode, italic))
        pos = span.end()
    if pos < len(text) or not runs:
        runs.extend((s, mode, False) for s, mode in parse_chem_runs(text[pos:]))
    return runs


def strip_rich_markup(text: str) -> str:
    return "".join(s for s, _, _ in parse_rich_runs(text))


def hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _is_cjk_char(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x3000 <= cp <= 0x303F
        or 0x3400 <= cp <= 0x4DBF
        or 0x4E00 <= cp <= 0x9FFF
        or 0xF900 <= cp <= 0xFAFF
        or 0xFF00 <= cp <= 0xFFEF
        or 0x20000 <= cp <= 0x2A6DF
    )


def _has_cjk(text: str) -> bool:
    return any(_is_cjk_char(ch) for ch in text)


def _split_script_runs(seg: str, latin_ff: str, cjk_ff: Optional[str]) -> List[Tuple[str, str]]:
    """Split a text segment into contiguous [(chunk, single_font_family)] runs.

    Avoids whitespace-only runs carrying baseline `dy` resets by merging pure-whitespace
    bridges into adjacent runs before coalescing consecutive identical font families.
    """
    if not seg:
        return []
    if not cjk_ff or cjk_ff == latin_ff:
        return [(seg, latin_ff)]
    raw: List[Tuple[str, str]] = []
    cur_chars: List[str] = []
    cur_ff: Optional[str] = None
    for ch in seg:
        ch_ff = cjk_ff if _is_cjk_char(ch) else latin_ff
        if cur_ff is None:
            cur_ff = ch_ff
            cur_chars.append(ch)
        elif ch_ff == cur_ff:
            cur_chars.append(ch)
        else:
            raw.append(("".join(cur_chars), cur_ff))
            cur_chars = [ch]
            cur_ff = ch_ff
    if cur_chars and cur_ff is not None:
        raw.append(("".join(cur_chars), cur_ff))

    # Merge whitespace-only chunks into an adjacent non-whitespace chunk
    merged: List[Tuple[str, str]] = []
    i = 0
    while i < len(raw):
        chunk, chunk_ff = raw[i]
        if chunk.strip() == "" and len(raw) > 1:
            if merged:
                prev_chunk, prev_ff = merged[-1]
                merged[-1] = (prev_chunk + chunk, prev_ff)
            elif i + 1 < len(raw):
                next_chunk, next_ff = raw[i + 1]
                raw[i + 1] = (chunk + next_chunk, next_ff)
            else:
                merged.append((chunk, chunk_ff))
        else:
            if merged and merged[-1][1] == chunk_ff:
                merged[-1] = (merged[-1][0] + chunk, chunk_ff)
            else:
                merged.append((chunk, chunk_ff))
        i += 1
    return merged or [(seg, latin_ff)]


SCRIPT_MULTILINE_LINE_SPACING: float = 1.35


def effective_line_spacing(
    text: str,
    line_spacing: Optional[float] = None,
    *,
    default: float = 1.15,
) -> float:
    """Resolve script-safe multiline line pitch.

    Plain text keeps `default` (1.15). Multiline text lifts automatically to
    >= 1.35 when `line_spacing` is omitted and scripts exist, or whenever
    adjacent lines have a subscript on line `i` above a superscript or CJK
    glyph on line `i + 1`.
    """
    lines = str(text).split("\n")
    if len(lines) <= 1:
        return float(default if line_spacing is None else line_spacing)
    parsed = [parse_rich_runs(ln) for ln in lines]
    has_sub = [any(mode == "sub" and seg for seg, mode, _ in runs) for runs in parsed]
    has_super = [any(mode == "super" and seg for seg, mode, _ in runs) for runs in parsed]
    has_cjk = [any(_has_cjk(seg) for seg, _, _ in runs) for runs in parsed]
    has_sub_to_upper = any(
        has_sub[i] and (has_super[i + 1] or has_cjk[i + 1])
        for i in range(len(lines) - 1)
    )
    if line_spacing is None:
        if has_sub_to_upper or any(has_sub) or any(has_super):
            return max(float(default), SCRIPT_MULTILINE_LINE_SPACING)
        return float(default)
    eff = float(line_spacing)
    if has_sub_to_upper:
        eff = max(eff, SCRIPT_MULTILINE_LINE_SPACING)
    return eff


def _fold_whitespace_spans(
    spans: List[Tuple[str, str, bool, str]],
) -> List[Tuple[str, str, bool, str]]:
    """Fold whitespace-only spans onto adjacent visible spans so `dy` never lands on whitespace."""
    if len(spans) <= 1:
        return spans
    # First coalesce consecutive whitespace-only spans so neighbor checks always see visible glyphs.
    work: List[Tuple[str, str, bool, str]] = []
    for sp in spans:
        if work and work[-1][0].strip() == "" and sp[0].strip() == "":
            prev = work[-1]
            work[-1] = (prev[0] + sp[0], prev[1], prev[2], prev[3])
        else:
            work.append(sp)

    i = 0
    while i < len(work):
        chunk, _mode, _italic, _ff = work[i]
        if chunk.strip() == "" and len(work) > 1:
            next_ok = i + 1 < len(work) and work[i + 1][0].strip() != ""
            prev_ok = i - 1 >= 0 and work[i - 1][0].strip() != ""
            if next_ok and work[i + 1][1] == "normal":
                nc, nm, ni, nff = work[i + 1]
                work[i + 1] = (chunk + nc, nm, ni, nff)
                work.pop(i)
                continue
            if prev_ok and work[i - 1][1] == "normal":
                pc, pm, pi, pff = work[i - 1]
                work[i - 1] = (pc + chunk, pm, pi, pff)
                work.pop(i)
                continue
            if next_ok:
                nc, nm, ni, nff = work[i + 1]
                work[i + 1] = (chunk + nc, nm, ni, nff)
                work.pop(i)
                continue
            if prev_ok:
                pc, pm, pi, pff = work[i - 1]
                work[i - 1] = (pc + chunk, pm, pi, pff)
                work.pop(i)
                continue
        i += 1
    return work


def append_svg_rich_text(
    parent: ET.Element,
    x: float,
    y: float,
    text: str,
    font_pt: float,
    font_tracker: List[float],
    fill: str = "#0F172A",
    anchor: str = "middle",
    weight: str = "normal",
    font_family: str = DEFAULT_FONT_FAMILY,
    transform: Optional[str] = None,
    halo_color: Optional[str] = None,
    halo_width: float = 0.0,
    cjk_font_family: Optional[str] = None,
    line_spacing: Optional[float] = None,
) -> ET.Element:
    ff = normalize_font_family(font_family)
    cjk_font_family = cjk_font_family or _figure_cjk.get()
    cjk = normalize_cjk_font_family(cjk_font_family) if cjk_font_family else None
    raw_text = str(text)
    if cjk is None and ff not in CJK_FONT_FAMILIES and _has_cjk(raw_text):
        cjk = DEFAULT_CJK_FONT_FAMILY
    font_tracker.append(float(font_pt))

    fs = font_pt * 0.3528
    sub_fs = fs * 0.72
    sub_dy = round(fs * 0.25, 2)
    super_dy = round(-fs * 0.34, 2)
    eff_line_spacing = effective_line_spacing(raw_text, line_spacing)

    # Pre-split all lines into script-tagged runs so both halo and foreground <text> match 1:1.
    lines = raw_text.split("\n")
    line_spans: List[List[Tuple[str, str, bool, str]]] = []
    observed_span_fonts = set()
    for line in lines:
        spans: List[Tuple[str, str, bool, str]] = []
        for seg, mode, italic in parse_rich_runs(line):
            for chunk, span_ff in _split_script_runs(seg, ff, cjk):
                spans.append((chunk, mode, italic, span_ff))
        spans = _fold_whitespace_spans(spans)
        for _chunk, _mode, _italic, span_ff in spans:
            observed_span_fonts.add(span_ff)
        line_spans.append(spans)

    # Single clean Illustrator-native font name (no inner quotes, no comma CSS fallback stack)
    multi_script = len(observed_span_fonts) > 1
    root_ff = next(iter(observed_span_fonts)) if len(observed_span_fonts) == 1 else ff

    def _populate_tspans(text_el: ET.Element) -> None:
        for line_i, spans in enumerate(line_spans):
            cur_dy = 0.0
            for span_i, (chunk, mode, italic, span_ff) in enumerate(spans):
                attrs: dict[str, str] = {"font-family": span_ff} if multi_script else {}
                if line_i and span_i == 0:
                    attrs["x"] = f"{x:.2f}"
                    attrs["y"] = f"{y + line_i * font_pt * 25.4 / 72 * eff_line_spacing:.2f}"
                is_ws_only = chunk.strip() == ""
                if mode == "sub":
                    target_dy = sub_dy
                    attrs["font-size"] = f"{sub_fs:.2f}"
                    attrs["data-script"] = "sub"
                elif mode == "super":
                    target_dy = super_dy
                    attrs["font-size"] = f"{sub_fs:.2f}"
                    attrs["data-script"] = "super"
                else:
                    target_dy = 0.0
                if not is_ws_only:
                    delta_dy = round(target_dy - cur_dy, 2)
                    if abs(delta_dy) > 1e-6:
                        attrs["dy"] = f"{delta_dy:.2f}"
                    cur_dy = target_dy
                if italic:
                    attrs["font-style"] = "italic"
                if is_ws_only or "  " in chunk or chunk != chunk.strip():
                    attrs["{http://www.w3.org/XML/1998/namespace}space"] = "preserve"
                sp = ET.SubElement(text_el, "tspan", attrs)
                sp.text = chunk

    base_attrs = {
        "x": f"{x:.2f}",
        "y": f"{y:.2f}",
        "font-family": root_ff,
        "font-size": f"{fs:.2f}",
        "font-weight": weight,
        "text-anchor": anchor,
    }
    if transform:
        base_attrs["transform"] = transform

    if halo_color and halo_width > 0:
        # SVG 1.1 dual-layer halo: stroke-only white text behind solid foreground text (no paint-order)
        g = ET.SubElement(parent, "g", {"data-text-halo": "true"})
        t_halo = ET.SubElement(
            g,
            "text",
            {
                **base_attrs,
                "fill": "none",
                "stroke": halo_color,
                "stroke-width": str(halo_width),
                "stroke-linejoin": "round",
                "stroke-linecap": "round",
                "data-halo": "true",
            },
        )
        _populate_tspans(t_halo)
        t_fg = ET.SubElement(
            g,
            "text",
            {
                **base_attrs,
                "fill": fill,
                "stroke": "none",
                "data-halo-fg": "true",
            },
        )
        _populate_tspans(t_fg)
        return g

    t = ET.SubElement(parent, "text", {**base_attrs, "fill": fill, "stroke": "none"})
    _populate_tspans(t)
    return t


def add_pptx_rich_text(
    text_frame,
    text: str,
    font_pt: float,
    font_tracker: List[float],
    color_hex: str = "#0F172A",
    bold: bool = False,
    align=PP_ALIGN.CENTER,
    first_para: bool = True,
    font_family: str = DEFAULT_FONT_FAMILY,
    halo: bool = False,
    cjk_font_family: Optional[str] = None,
    line_spacing: Optional[float] = None,
) -> None:
    ff = normalize_font_family(font_family)
    cjk_font_family = cjk_font_family or _figure_cjk.get()
    cjk = normalize_cjk_font_family(cjk_font_family) if cjk_font_family else None
    raw_text = str(text)
    if cjk is None and ff not in CJK_FONT_FAMILIES and _has_cjk(raw_text):
        cjk = DEFAULT_CJK_FONT_FAMILY
    font_tracker.append(float(font_pt))
    lines = raw_text.split("\n")
    eff_line_spacing = effective_line_spacing(raw_text, line_spacing)
    p = text_frame.paragraphs[0] if first_para else text_frame.add_paragraph()
    p.alignment = align
    rgb = RGBColor(*hex_to_rgb(color_hex))
    for line_i, line in enumerate(lines):
        if line_i:
            p = text_frame.add_paragraph()
            p.alignment = align
        if line_spacing is not None or len(lines) > 1:
            p.line_spacing = float(eff_line_spacing)
            p.space_before = p.space_after = Pt(0)
        for seg, mode, italic in parse_rich_runs(line):
            run = p.add_run()
            run.text = seg
            run.font.name = ff
            if cjk:
                rpr = run._r.get_or_add_rPr()
                latin = rpr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}latin")
                if latin is None:
                    latin = OxmlElement("a:latin")
                    rpr.append(latin)
                latin.set("typeface", ff)
                ea = rpr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}ea")
                if ea is None:
                    ea = OxmlElement("a:ea")
                    rpr.append(ea)
                ea.set("typeface", cjk)
            run.font.size = Pt(font_pt)
            run.font.bold = bold
            run.font.color.rgb = rgb
            if italic:
                run.font.italic = True
            if halo:
                props = run._r.get_or_add_rPr()
                effects = OxmlElement("a:effectLst")
                props.insert_element_before(effects, "a:latin")
                glow = OxmlElement("a:glow")
                glow.set("rad", str(int(Pt(0.85))))
                white = OxmlElement("a:srgbClr")
                white.set("val", "FFFFFF")
                glow.append(white)
                effects.append(glow)
            if mode in ("sub", "super"):
                rPr = run._r.get_or_add_rPr()
                rPr.set("baseline", "-25000" if mode == "sub" else "30000")
