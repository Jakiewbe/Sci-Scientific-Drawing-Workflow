"""Chemical formula tokenizer and rich-text emitters for SVG and PPTX."""
from __future__ import annotations

import re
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
DEFAULT_FONT_FAMILY: str = "Arial"
DEFAULT_CJK_FONT_FAMILY: str = "SimSun"


_figure_cjk = ContextVar("figure_cjk", default=None)


def with_figure_typography(compile_fn):
    """Apply the figure pair to every rich label, including backend-generated labels."""
    @wraps(compile_fn)
    def compile_with_fonts(ir, *args, **kwargs):
        meta = ir.get("meta") if isinstance(ir, dict) else None
        token = _figure_cjk.set(meta.get("cjk_font_family") if isinstance(meta, dict) else None)
        try:
            return compile_fn(ir, *args, **kwargs)
        finally:
            _figure_cjk.reset(token)
    return compile_with_fonts


def normalize_cjk_font_family(font_family: Optional[str]) -> str:
    if font_family is None or not str(font_family).strip():
        return DEFAULT_CJK_FONT_FAMILY
    cleaned = str(font_family).strip().strip("'\"")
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
    if cleaned not in ALLOWED_FONT_FAMILIES:
        raise ValueError(
            f"DISALLOWED_FONT_FAMILY font_family={font_family!r}; allowed values are {list(ALLOWED_FONT_FAMILIES)}"
        )
    return cleaned

# Unbraced subscripts match digits ONLY (Fe_3O_4 -> Fe + sub(3) + O + sub(4));
# unbraced superscripts match ion charges (Li^+, Fe^3+, SO_4^2-) or digits; braces allow arbitrary text.
_TOKEN_RE = re.compile(r"(_\{[^}]+\}|_[0-9]+|\^\{[^}]+\}|\^[0-9]*[+\-\u2212]|\^[0-9]+)")


def parse_chem_runs(text: str) -> List[Tuple[str, str]]:
    """Split text into [(segment, mode)] where mode in {'normal', 'sub', 'super'}."""
    text = normalize_scientific_symbols(text)
    runs: List[Tuple[str, str]] = []
    pos = 0
    for m in _TOKEN_RE.finditer(text):
        if m.start() > pos:
            runs.append((text[pos : m.start()], "normal"))
        tok = m.group(0)
        mode = "sub" if tok.startswith("_") else "super"
        val = tok[1:]
        if val.startswith("{") and val.endswith("}"):
            val = val[1:-1]
        runs.append((val, mode))
        pos = m.end()
    if pos < len(text):
        runs.append((text[pos:], "normal"))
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
    r"(?P<script>[_^])(?P<value>\{(?:\\mathrm\{[^{}]*\}|[^{}])+\}|\\[A-Za-z]+|[^{}])"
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
    line_spacing: float = 1.15,
) -> ET.Element:
    ff = normalize_font_family(font_family)
    cjk_font_family = cjk_font_family or _figure_cjk.get()
    cjk = normalize_cjk_font_family(cjk_font_family) if cjk_font_family else None
    font_tracker.append(float(font_pt))
    t = ET.SubElement(
        parent,
        "text",
        {
            "x": f"{x:.2f}",
            "y": f"{y:.2f}",
            "font-family": f"'{ff}', '{cjk}', serif" if cjk else ff,
            "font-size": f"{font_pt * 0.3528:.2f}",
            "font-weight": weight,
            "fill": fill,
            "text-anchor": anchor,
        },
    )
    if transform:
        t.set("transform", transform)
    if halo_color and halo_width > 0:
        t.attrib.update({"paint-order": "stroke", "stroke": halo_color,
                         "stroke-width": str(halo_width), "stroke-linejoin": "round"})
    lines = str(text).split("\n")
    for line_i, line in enumerate(lines):
        runs = parse_rich_runs(line)
        for run_i, (seg, mode, italic) in enumerate(runs):
            attrs = {}
            if line_i and run_i == 0:
                attrs.update(x=f"{x:.2f}", y=f"{y + line_i * font_pt * 25.4 / 72 * line_spacing:.2f}")
            if mode == "normal":
                sp = ET.SubElement(t, "tspan", attrs)
                sp.text = seg
            else:
                sp = ET.SubElement(t, "tspan", {**attrs,
                    "font-size": f"{font_pt * 0.3528 * 0.72:.2f}",
                    "baseline-shift": "sub" if mode == "sub" else "super",
                })
                sp.text = seg
            if italic:
                sp.set("font-style", "italic")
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
    font_tracker.append(float(font_pt))
    lines = str(text).split("\n")
    p = text_frame.paragraphs[0] if first_para else text_frame.add_paragraph()
    p.alignment = align
    rgb = RGBColor(*hex_to_rgb(color_hex))
    for line_i, line in enumerate(lines):
        if line_i:
            p = text_frame.add_paragraph()
            p.alignment = align
        if line_spacing is not None:
            p.line_spacing = Pt(font_pt * line_spacing)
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
