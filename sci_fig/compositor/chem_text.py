"""Chemical formula tokenizer and rich-text emitters for SVG and PPTX."""
from __future__ import annotations

import re
from typing import List, Optional, Tuple
from xml.etree import ElementTree as ET

from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Pt

ALLOWED_FONT_FAMILIES: Tuple[str, ...] = ("Arial", "Times New Roman")
DEFAULT_FONT_FAMILY: str = "Arial"


def normalize_font_family(font_family: Optional[str]) -> str:
    """Enforce the global publication font whitelist (`Arial` or `Times New Roman` only)."""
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
) -> ET.Element:
    ff = normalize_font_family(font_family)
    font_tracker.append(float(font_pt))
    t = ET.SubElement(
        parent,
        "text",
        {
            "x": f"{x:.2f}",
            "y": f"{y:.2f}",
            "font-family": ff,
            "font-size": f"{font_pt * 0.3528:.2f}",
            "font-weight": weight,
            "fill": fill,
            "text-anchor": anchor,
        },
    )
    for seg, mode in parse_chem_runs(text):
        if mode == "normal":
            sp = ET.SubElement(t, "tspan")
            sp.text = seg
        else:
            sp = ET.SubElement(
                t,
                "tspan",
                {
                    "font-size": f"{font_pt * 0.3528 * 0.72:.2f}",
                    "baseline-shift": "sub" if mode == "sub" else "super",
                },
            )
            sp.text = seg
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
) -> None:
    ff = normalize_font_family(font_family)
    font_tracker.append(float(font_pt))
    p = text_frame.paragraphs[0] if first_para else text_frame.add_paragraph()
    p.alignment = align
    rgb = RGBColor(*hex_to_rgb(color_hex))
    for seg, mode in parse_chem_runs(text):
        run = p.add_run()
        run.text = seg
        run.font.name = ff
        run.font.size = Pt(font_pt)
        run.font.bold = bold
        run.font.color.rgb = rgb
        if mode in ("sub", "super"):
            rPr = run._r.get_or_add_rPr()
            rPr.set("baseline", "-25000" if mode == "sub" else "30000")
