"""Layout collision & legibility guard: text AABBs, card borders, badges, leader-vs-badge,
leader-vs-leader crossings, and leader-vs-text intersections."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List, Tuple

from PIL import ImageFont

from sci_fig.compositor.chem_text import parse_rich_runs, strip_rich_markup

BBox = Tuple[float, float, float, float]
Segment = Tuple[float, float, float, float]


@lru_cache(maxsize=16)
def _font_path(font_family: str, bold: bool = False) -> str:
    root = Path(r"C:\Windows\Fonts")
    candidates = (
        ("arialbd.ttf", "arial.ttf") if font_family == "Arial" else ("timesbd.ttf", "times.ttf")
    )[0 if bold else 1]
    path = root / candidates
    if path.is_file():
        return str(path)
    # Linux/CI fallback keeps the measurement real and deterministic when the
    # Windows reference fonts are absent.
    for fallback in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"):
        if Path(fallback).is_file():
            return fallback
    return ""


@lru_cache(maxsize=64)
def _load_font(path: str, size_px: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size_px)


def _fallback_char_factor(ch: str) -> float:
    if ord(ch) > 0x2E7F:
        return 0.96
    if ch in "iIl1|.,:;!'`":
        return 0.30
    if ch in "MWmw@%":
        return 0.78
    return 0.54


def measure_text_width_mm(text: str, font_pt: float, font_family: str = "Arial", bold: bool = False) -> float:
    """Measure rich scientific text with the actual publication font glyphs."""
    runs = parse_rich_runs(text)
    path = _font_path(font_family, bold)
    if not path:
        scale_mm = font_pt * 0.3528
        return sum(
            sum(_fallback_char_factor(ch) for ch in seg) * scale_mm * (0.72 if mode in ("sub", "super") else 1.0)
            for seg, mode, _italic in runs
        )
    width_px = 0.0
    for segment, mode, _italic in runs:
        # Measure at 4x DPI (384 DPI) to avoid +/-0.5px integer font-size quantization jitter.
        # Keep horizontal advance stable for chemistry subscripts and
        # superscripts. Their visual size changes in the renderer, while the
        # label clearance follows the full token width.
        size_px = max(4, round(font_pt * 384.0 / 72.0))
        font = _load_font(path, size_px)
        width_px += float(font.getlength(segment))
    return width_px * 25.4 / 384.0


def estimate_text_bbox_mm(
    x: float,
    y: float,
    text: str,
    font_pt: float,
    anchor: str = "middle",
    font_family: str = "Arial",
) -> BBox:
    h_mm = font_pt * 0.3528 * 1.15
    w_mm = measure_text_width_mm(text, font_pt, font_family)
    if anchor == "middle":
        return (x - w_mm / 2, y - h_mm * 0.8, x + w_mm / 2, y + h_mm * 0.25)
    if anchor == "end":
        return (x - w_mm, y - h_mm * 0.8, x, y + h_mm * 0.25)
    return (x, y - h_mm * 0.8, x + w_mm, y + h_mm * 0.25)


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
