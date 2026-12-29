"""Layout collision & legibility guard: text AABBs, card borders, badges, leader-vs-badge,
leader-vs-leader crossings, and leader-vs-text intersections."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import ImageFont

from sci_fig.compositor.chem_text import (
    CJK_FONT_FAMILIES,
    DEFAULT_CJK_FONT_FAMILY,
    DEFAULT_FONT_FAMILY,
    _figure_cjk,
    _has_cjk,
    _is_cjk_char,
    _split_script_runs,
    effective_line_spacing,
    normalize_cjk_font_family,
    normalize_font_family,
    parse_rich_runs,
    strip_rich_markup,
)

BBox = Tuple[float, float, float, float]
Segment = Tuple[float, float, float, float]

_FONT_DIRS: Tuple[Path, ...] = (
    Path(r"C:\Windows\Fonts"),
    Path.home() / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts",
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/truetype/liberation2"),
    Path("/usr/share/fonts/truetype/liberation"),
    Path("/usr/share/fonts/truetype/crosextra"),
    Path("/usr/share/fonts/opentype/noto"),
    Path("/usr/share/fonts/truetype/noto"),
    Path("/usr/share/fonts/truetype/wqy"),
    Path("/usr/share/fonts/noto-cjk"),
    Path("/System/Library/Fonts"),
    Path("/System/Library/Fonts/Supplemental"),
    Path("/Library/Fonts"),
)

# Per-family candidate files: (regular_candidates, bold_candidates).
# CJK families MUST only list CJK-capable font files (never Latin-only fonts like times.ttf).
_FONT_CANDIDATES: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
    "Arial": (
        ("arial.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"),
        ("arialbd.ttf", "arial.ttf", "LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"),
    ),
    "Helvetica": (
        ("Helvetica.ttc", "arial.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"),
        ("Helvetica.ttc", "arialbd.ttf", "arial.ttf", "LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf"),
    ),
    "Calibri": (
        ("calibri.ttf", "Carlito-Regular.ttf", "arial.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"),
        ("calibrib.ttf", "calibri.ttf", "Carlito-Bold.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"),
    ),
    "Times New Roman": (
        ("times.ttf", "LiberationSerif-Regular.ttf", "DejaVuSerif.ttf", "DejaVuSans.ttf"),
        ("timesbd.ttf", "times.ttf", "LiberationSerif-Bold.ttf", "DejaVuSerif-Bold.ttf", "DejaVuSerif.ttf"),
    ),
    "DejaVu Sans": (
        ("DejaVuSans.ttf", "LiberationSans-Regular.ttf", "arial.ttf"),
        ("DejaVuSans-Bold.ttf", "DejaVuSans.ttf", "LiberationSans-Bold.ttf", "arialbd.ttf"),
    ),
    "DejaVu Serif": (
        ("DejaVuSerif.ttf", "LiberationSerif-Regular.ttf", "times.ttf"),
        ("DejaVuSerif-Bold.ttf", "DejaVuSerif.ttf", "LiberationSerif-Bold.ttf", "timesbd.ttf"),
    ),
    "SimSun": (
        ("simsun.ttc", "simsunb.ttf", "STSONG.TTF", "NotoSerifCJK-Regular.ttc", "NotoSerifSC-VF.ttf", "NotoSansCJK-Regular.ttc", "wqy-zenhei.ttc", "msyh.ttc"),
        ("simsun.ttc", "simsunb.ttf", "STSONG.TTF", "NotoSerifCJK-Bold.ttc", "NotoSerifCJK-Regular.ttc", "NotoSerifSC-VF.ttf", "msyhbd.ttc", "msyh.ttc"),
    ),
    "Microsoft YaHei": (
        ("msyh.ttc", "NotoSansCJK-Regular.ttc", "NotoSansSC-VF.ttf", "simhei.ttf", "wqy-microhei.ttc"),
        ("msyhbd.ttc", "msyh.ttc", "NotoSansCJK-Bold.ttc", "NotoSansSC-VF.ttf", "simhei.ttf"),
    ),
    "SimHei": (
        ("simhei.ttf", "msyh.ttc", "NotoSansCJK-Regular.ttc", "NotoSansSC-VF.ttf", "wqy-zenhei.ttc"),
        ("simhei.ttf", "msyhbd.ttc", "msyh.ttc", "NotoSansCJK-Bold.ttc", "NotoSansSC-VF.ttf"),
    ),
    "Noto Sans CJK SC": (
        ("NotoSansSC-VF.ttf", "NotoSansCJK-Regular.ttc", "NotoSansCJKsc-Regular.otf", "msyh.ttc", "simhei.ttf"),
        ("NotoSansSC-VF.ttf", "NotoSansCJK-Bold.ttc", "NotoSansCJKsc-Bold.otf", "msyhbd.ttc", "msyh.ttc", "simhei.ttf"),
    ),
    "Noto Serif CJK SC": (
        ("NotoSerifSC-VF.ttf", "NotoSerifCJK-Regular.ttc", "NotoSerifCJKsc-Regular.otf", "simsun.ttc", "STSONG.TTF"),
        ("NotoSerifSC-VF.ttf", "NotoSerifCJK-Bold.ttc", "NotoSerifCJKsc-Bold.otf", "simsun.ttc", "STSONG.TTF"),
    ),
    "Songti SC": (
        ("Songti.ttc", "STSONG.TTF", "simsun.ttc", "NotoSerifCJK-Regular.ttc", "NotoSerifSC-VF.ttf"),
        ("Songti.ttc", "STSONG.TTF", "simsun.ttc", "NotoSerifCJK-Bold.ttc", "NotoSerifCJK-Regular.ttc"),
    ),
    "PingFang SC": (
        ("PingFang.ttc", "msyh.ttc", "Deng.ttf", "NotoSansCJK-Regular.ttc", "NotoSansSC-VF.ttf", "simhei.ttf"),
        ("PingFang.ttc", "msyhbd.ttc", "msyh.ttc", "Dengb.ttf", "NotoSansCJK-Bold.ttc", "simhei.ttf"),
    ),
}

# Regular-only CJK font files where Windows/Chrome synthesizes faux-bold slightly wider than regular.
_FAUX_BOLD_CJK_FILES = frozenset({"simsun.ttc", "simsunb.ttf", "simhei.ttf", "stsong.ttf"})

_DESCENDER_CHARS = frozenset("gjpqy()[]{},;_|μγβρηφχψξζςϱϑ")
_TALL_LATIN_CHARS = frozenset("ÅÄÖÜÉÈÊÎÔÛÑĆŚŹŻŁĐℏ‡†()[]{}/|\\")


def _canonical_family(font_family: str) -> str:
    try:
        return normalize_font_family(font_family)
    except ValueError:
        return font_family or DEFAULT_FONT_FAMILY


@lru_cache(maxsize=64)
def _font_path(font_family: str, bold: bool = False) -> str:
    canon = _canonical_family(font_family)
    reg_cands, bold_cands = _FONT_CANDIDATES.get(
        canon,
        _FONT_CANDIDATES["Arial"],
    )
    cands = bold_cands if bold else reg_cands
    for fname in cands:
        for d in _FONT_DIRS:
            p = d / fname
            if p.is_file():
                return str(p)
    # Never fall back to Latin-only fonts for CJK families (they render .notdef tofu ~23% too narrow).
    if canon in CJK_FONT_FAMILIES:
        return ""
    for fallback in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ):
        if Path(fallback).is_file():
            return fallback
    return ""


@lru_cache(maxsize=128)
def _load_font(path: str, size_px: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size_px)


def _fallback_char_factor(ch: str) -> float:
    if _is_cjk_char(ch):
        return 1.0
    if ord(ch) > 0x2E7F:
        return 0.96
    if ch in "iIl1|.,:;!'`":
        return 0.30
    if ch in "MWmw@%":
        return 0.78
    return 0.54


def _resolve_metric_fonts(
    text: str,
    font_family: str,
    cjk_font_family: Optional[str],
) -> Tuple[str, Optional[str]]:
    latin_ff = _canonical_family(font_family)
    eff_cjk = cjk_font_family or _figure_cjk.get()
    if eff_cjk:
        try:
            eff_cjk = normalize_cjk_font_family(eff_cjk)
        except ValueError:
            pass
    if latin_ff in CJK_FONT_FAMILIES:
        return latin_ff, latin_ff
    if eff_cjk is None and _has_cjk(text):
        eff_cjk = DEFAULT_CJK_FONT_FAMILY
    return latin_ff, eff_cjk


def _measure_chunk_width_mm(
    chunk: str,
    font_pt: float,
    span_ff: str,
    bold: bool,
    *,
    is_script: bool = False,
) -> float:
    if not chunk:
        return 0.0
    path = _font_path(span_ff, bold)
    if not path:
        scale_mm = font_pt * 0.3528
        # Keep CJK fallback at 1.0 * em per glyph when no CJK font file exists on host.
        return sum(_fallback_char_factor(ch) for ch in chunk) * scale_mm * (0.72 if is_script else 1.0)
    # Measure at 4x DPI (384 DPI) to avoid +/-0.5px integer font-size quantization jitter.
    # Keep horizontal advance stable for chemistry subscripts and superscripts so
    # label clearance stays conservative and markup-stripped width invariants hold.
    size_px = max(4, round(font_pt * 384.0 / 72.0))
    font = _load_font(path, size_px)
    w_mm = float(font.getlength(chunk)) * 25.4 / 384.0
    if bold and span_ff in CJK_FONT_FAMILIES and Path(path).name.lower() in _FAUX_BOLD_CJK_FILES and _has_cjk(chunk):
        w_mm *= 1.04
    return w_mm


def _measure_chunk_vertical_mm(
    chunk: str,
    font_pt: float,
    span_ff: str,
    bold: bool,
    mode: str,
) -> Tuple[float, float]:
    """Return conservative (ascent_above_main_baseline_mm, descent_below_main_baseline_mm) for one chunk."""
    fs = float(font_pt) * 0.3528
    sub_fs = fs * 0.72
    sub_dy = round(fs * 0.25, 2)
    super_dy = abs(round(-fs * 0.34, 2))
    has_cjk = _has_cjk(chunk)
    has_desc = any(ch in _DESCENDER_CHARS for ch in chunk)
    has_tall = any(ch in _TALL_LATIN_CHARS for ch in chunk)

    # Analytical conservative floor (matches Chrome DirectWrite/Skia + SVG sub/super geometry).
    if mode == "super":
        asc_mm = super_dy + (0.90 if (has_cjk or has_tall) else 0.84) * sub_fs
        desc_mm = max(0.0, (0.22 if has_desc else 0.04) * sub_fs - super_dy)
        measure_pt = float(font_pt) * 0.72
    elif mode == "sub":
        asc_mm = max(0.0, (0.86 if has_cjk else 0.74) * sub_fs - sub_dy)
        desc_mm = sub_dy + (0.32 if has_desc else (0.20 if has_cjk else 0.14)) * sub_fs
        measure_pt = float(font_pt) * 0.72
    else:
        asc_mm = (0.88 if has_cjk else (0.84 if has_tall else 0.78)) * fs
        desc_mm = (0.26 if has_desc else (0.20 if has_cjk else 0.18)) * fs
        measure_pt = float(font_pt)

    # Refine upward with real FreeType glyph bounding box when the font file is available.
    if chunk.strip():
        path = _font_path(span_ff, bold)
        if path:
            size_px = max(4, round(measure_pt * 384.0 / 72.0))
            font = _load_font(path, size_px)
            try:
                bb = font.getbbox(chunk, anchor="ls")
            except Exception:
                bb = None
            if bb is not None:
                glyph_asc = max(0.0, -float(bb[1])) * 25.4 / 384.0
                glyph_desc = max(0.0, float(bb[3])) * 25.4 / 384.0
                pad_aa = 0.05 * fs
                if mode == "super":
                    asc_mm = max(asc_mm, super_dy + glyph_asc + pad_aa)
                    desc_mm = max(desc_mm, glyph_desc - super_dy + pad_aa)
                elif mode == "sub":
                    asc_mm = max(asc_mm, glyph_asc - sub_dy + pad_aa)
                    desc_mm = max(desc_mm, sub_dy + glyph_desc + pad_aa)
                else:
                    asc_mm = max(asc_mm, glyph_asc + pad_aa)
                    desc_mm = max(desc_mm, glyph_desc + pad_aa)

    return asc_mm, desc_mm


def measure_text_width_mm(
    text: str,
    font_pt: float,
    font_family: str = "Arial",
    bold: bool = False,
    cjk_font_family: Optional[str] = None,
) -> float:
    """Measure rich scientific text width (mm) with real Latin + CJK font glyphs."""
    raw = str(text)
    if not raw:
        return 0.0
    latin_ff, eff_cjk = _resolve_metric_fonts(raw, font_family, cjk_font_family)
    best = 0.0
    for line in raw.split("\n"):
        if not line:
            continue
        runs = parse_rich_runs(line)
        line_w = 0.0
        for segment, mode, _italic in runs:
            for chunk, span_ff in _split_script_runs(segment, latin_ff, eff_cjk):
                line_w += _measure_chunk_width_mm(
                    chunk, font_pt, span_ff, bold, is_script=(mode in ("sub", "super"))
                )
        if line_w > best:
            best = line_w
    return best


def measure_rich_text_metrics_mm(
    text: str,
    font_pt: float,
    font_family: str = "Arial",
    bold: bool = False,
    cjk_font_family: Optional[str] = None,
    line_spacing: Optional[float] = None,
) -> Dict[str, Any]:
    """Measure full 2D typography metrics for single- or multi-line rich scientific text.

    Returns width, total ink height, top ascent above first baseline (accounting for
    superscripts and CJK), bottom descent below last baseline (accounting for subscripts
    and descenders), effective line step, effective line spacing, and per-line metrics.
    """
    raw = str(text)
    fs = float(font_pt) * 0.3528
    latin_ff, eff_cjk = _resolve_metric_fonts(raw, font_family, cjk_font_family)
    eff_ls = effective_line_spacing(raw, line_spacing)
    step_mm = float(font_pt) * 25.4 / 72.0 * eff_ls
    lines_raw = raw.split("\n")

    line_metrics: List[Dict[str, Any]] = []
    max_w = 0.0
    for line in lines_raw:
        runs = parse_rich_runs(line) if line else []
        line_w = 0.0
        line_asc = 0.78 * fs
        line_desc = 0.18 * fs
        has_sub = False
        has_super = False
        has_cjk = False
        for segment, mode, _italic in runs:
            if mode == "sub" and segment:
                has_sub = True
            elif mode == "super" and segment:
                has_super = True
            if _has_cjk(segment):
                has_cjk = True
            for chunk, span_ff in _split_script_runs(segment, latin_ff, eff_cjk):
                line_w += _measure_chunk_width_mm(
                    chunk, font_pt, span_ff, bold, is_script=(mode in ("sub", "super"))
                )
                c_asc, c_desc = _measure_chunk_vertical_mm(chunk, font_pt, span_ff, bold, mode)
                if c_asc > line_asc:
                    line_asc = c_asc
                if c_desc > line_desc:
                    line_desc = c_desc
        if line_w > max_w:
            max_w = line_w
        line_metrics.append({
            "text": line,
            "width_mm": line_w,
            "ascent_mm": line_asc,
            "descent_mm": line_desc,
            "has_sub": has_sub,
            "has_super": has_super,
            "has_cjk": has_cjk,
        })

    n_lines = len(line_metrics)
    top_ascent_mm = max(lm["ascent_mm"] - idx * step_mm for idx, lm in enumerate(line_metrics))
    last_offset = (n_lines - 1) * step_mm
    bottom_descent_mm = max(
        (idx * step_mm + lm["descent_mm"]) - last_offset
        for idx, lm in enumerate(line_metrics)
    )
    total_height_mm = last_offset + top_ascent_mm + bottom_descent_mm

    return {
        "width_mm": max_w,
        "height_mm": total_height_mm,
        "top_ascent_mm": top_ascent_mm,
        "bottom_descent_mm": bottom_descent_mm,
        "line_step_mm": step_mm,
        "effective_line_spacing": eff_ls,
        "line_count": n_lines,
        "lines": line_metrics,
    }


def estimate_text_bbox_mm(
    x: float,
    y: float,
    text: str,
    font_pt: float,
    anchor: str = "middle",
    font_family: str = "Arial",
    *,
    bold: bool = False,
    cjk_font_family: Optional[str] = None,
    line_spacing: Optional[float] = None,
) -> BBox:
    m = measure_rich_text_metrics_mm(
        text,
        font_pt,
        font_family=font_family,
        bold=bold,
        cjk_font_family=cjk_font_family,
        line_spacing=line_spacing,
    )
    w_mm = m["width_mm"]
    top = y - m["top_ascent_mm"]
    bottom = y + (m["line_count"] - 1) * m["line_step_mm"] + m["bottom_descent_mm"]
    if anchor == "middle":
        return (x - w_mm / 2, top, x + w_mm / 2, bottom)
    if anchor == "end":
        return (x - w_mm, top, x, bottom)
    return (x, top, x + w_mm, bottom)


def outside_canvas(box: BBox, width: float, height: float) -> bool:
    # Allow for rounding coordinates and font sizes when serializing SVG.
    return box[0] < -0.05 or box[1] < -0.05 or box[2] > width + 0.05 or box[3] > height + 0.05


def boxes_overlap(a: BBox, b: BBox, pad: float = 0.15) -> bool:
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def segment_intersects_bbox(seg: Segment, box: BBox) -> bool:
    """Exact Liang-Barsky line-segment vs AABB intersection test."""
    x1, y1, x2, y2 = seg
    xmin, ymin, xmax, ymax = box
    dx, dy = x2 - x1, y2 - y1
    p = [-dx, dx, -dy, dy]
    q = [x1 - xmin, xmax - x1, y1 - ymin, ymax - y1]
    u1, u2 = 0.0, 1.0
    for pi, qi in zip(p, q):
        if abs(pi) < 1e-12:
            if qi < 0.0:
                return False
        else:
            t = qi / pi
            if pi < 0.0:
                if t > u2:
                    return False
                if t > u1:
                    u1 = t
            else:
                if t < u1:
                    return False
                if t < u2:
                    u2 = t
    return u1 <= u2


def segments_intersect(s1: Segment, s2: Segment) -> bool:
    """Proper/touching 2D line-segment intersection test (for detecting crossing callout leaders)."""
    x1, y1, x2, y2 = s1
    x3, y3, x4, y4 = s2

    def _orient(ax, ay, bx, by, cx, cy) -> float:
        return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)

    def _on_seg(ax, ay, bx, by, cx, cy) -> bool:
        return min(ax, bx) - 1e-9 <= cx <= max(ax, bx) + 1e-9 and min(ay, by) - 1e-9 <= cy <= max(ay, by) + 1e-9

    o1 = _orient(x1, y1, x2, y2, x3, y3)
    o2 = _orient(x1, y1, x2, y2, x4, y4)
    o3 = _orient(x3, y3, x4, y4, x1, y1)
    o4 = _orient(x3, y3, x4, y4, x2, y2)

    if (o1 * o2 < -1e-9) and (o3 * o4 < -1e-9):
        return True
    if abs(o1) <= 1e-9 and _on_seg(x1, y1, x2, y2, x3, y3):
        return True
    if abs(o2) <= 1e-9 and _on_seg(x1, y1, x2, y2, x4, y4):
        return True
    if abs(o3) <= 1e-9 and _on_seg(x3, y3, x4, y4, x1, y1):
        return True
    if abs(o4) <= 1e-9 and _on_seg(x3, y3, x4, y4, x2, y2):
        return True
    return False


def check_layout_hard_constraints(
    text_bboxes: List[Tuple[str, BBox]],
    conn_label_bboxes: List[Tuple[str, BBox]],
    card_bboxes: List[Tuple[str, BBox]],
    badge_bboxes: List[Tuple[str, BBox]],
    leader_segments: List[Tuple[str, Segment]],
    font_sizes_seen: List[float],
    min_font_req: float,
) -> List[str]:
    """Return list of hard layout violations (empty == PASS)."""
    violations: List[str] = []
    min_seen = min(font_sizes_seen) if font_sizes_seen else 0.0
    if min_seen < min_font_req:
        violations.append(f"min_font_pt violated: seen {min_seen} pt < required {min_font_req} pt")

    for i in range(len(text_bboxes)):
        for j in range(i + 1, len(text_bboxes)):
            if boxes_overlap(text_bboxes[i][1], text_bboxes[j][1]):
                violations.append(f"text_overlap: {text_bboxes[i][0]} <-> {text_bboxes[j][0]}")

    for cname, cbb in conn_label_bboxes:
        for card_id, card_bb in card_bboxes:
            if boxes_overlap(cbb, card_bb, pad=0.0):
                violations.append(f"connector_card_overlap: {cname} <-> card:{card_id}")

    # Leader vs badge boxes
    for lname, lseg in leader_segments:
        for bname, bbb in badge_bboxes:
            if segment_intersects_bbox(lseg, bbb):
                violations.append(f"leader_badge_intersection: {lname} crosses {bname}")

    # Leader vs leader crossings (B3.2 fix)
    for i in range(len(leader_segments)):
        for j in range(i + 1, len(leader_segments)):
            if segments_intersect(leader_segments[i][1], leader_segments[j][1]):
                violations.append(f"leader_crossing: {leader_segments[i][0]} crosses {leader_segments[j][0]}")

    # Leader vs unrelated text boxes (skip own label box & badge boxes already checked)
    badge_names = {bn for bn, _ in badge_bboxes}
    for lname, lseg in leader_segments:
        own_ann_id = lname[len("leader_") :] if lname.startswith("leader_") else ""
        for tname, tbb in text_bboxes:
            if tname == own_ann_id or tname in badge_names:
                continue
            if segment_intersects_bbox(lseg, tbb):
                violations.append(f"leader_text_intersection: {lname} crosses {tname}")

    return violations
