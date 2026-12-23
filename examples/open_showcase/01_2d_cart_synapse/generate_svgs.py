"""Procedural 2D editorial vector generator for Showcase Figure 1 (Iteration 2 — Polish):
CAR-T Immune Synapse & Tumor Microenvironment Remodeling (Cell / Nature Medicine style).

Produces 3 pure-vector SVGs (zero bitmaps, CVD-verified palette, physical mm viewBoxes):
  - synapse.svg        (62.75 x 81.00 mm, text-free)
  - tme_remodeling.svg (53.45 x 81.00 mm, text-free)
  - kinetics_plot.svg  (48.80 x 81.00 mm, native Arial >= 7.2 pt)
"""
from __future__ import annotations

from math import atan2, cos, exp, pi, sin, sqrt
from pathlib import Path
from random import Random
from xml.etree import ElementTree as ET

OUT_DIR = Path(__file__).resolve().parent

# CVD-verified chromatic palette (pairwise normal dE >= 26.1,
# deuteranopia >= 9.8, protanopia >= 18.1, tritanopia >= 20.5).
OCEAN = "#166785"   # CAR-T primary, CAR + Reprog curve
MINT = "#2A9D8F"    # Actin, LFA-1, M1 macrophage, CXCL9/10
CORAL = "#C24D2C"   # Tumor cell, Antigen, Conv. CAR-T curve
AMBER = "#D9932B"   # Lipid head, pY sparks, perforin, DC
PLUM = "#6A539B"    # Granzyme B, ICAM-1, M2 macrophage, chromatin
INK = "#192E43"     # Axes, deep outlines, text

# Strictly achromatic neutrals (max(RGB) - min(RGB) <= 12)
CTRL_GRAY = "#7C8288"    # Control curve (chroma 12)
SUB_GRAY = "#545A60"     # Secondary neutral text (chroma 12)
COLLAGEN = "#8E949A"     # Richer collagen ECM ribbons (chroma 12)
COLLAGEN_LT = "#AFB5BB"  # Secondary collagen (chroma 12)
FRAME_GRAY = "#CCD2D8"   # Subtle panel border (chroma 12)
GRID_GRAY = "#E0E4E8"    # Plot gridlines (chroma 8)
WHITE = "#FFFFFF"


class VectorCanvas:
    """Clean physical-mm SVG builder keeping short <path> count low."""

    def __init__(self, path: Path, width_mm: float, height_mm: float, desc: str) -> None:
        self.path = path
        self.w = width_mm
        self.h = height_mm
        self.root = ET.Element(
            "svg",
            xmlns="http://www.w3.org/2000/svg",
            width=f"{width_mm:.2f}mm",
            height=f"{height_mm:.2f}mm",
            viewBox=f"0 0 {width_mm:.2f} {height_mm:.2f}",
        )
        ET.SubElement(self.root, "desc").text = desc
        self.defs = ET.SubElement(self.root, "defs")

    @staticmethod
    def _fmt(attrs: dict) -> dict[str, str]:
        out: dict[str, str] = {}
        for k, v in attrs.items():
            if v is None:
                continue
            key = k.replace("_", "-")
            if isinstance(v, float):
                out[key] = f"{v:.3f}".rstrip("0").rstrip(".") or "0"
            else:
                out[key] = str(v)
        return out

    def add(self, tag: str, parent: ET.Element | None = None, **attrs) -> ET.Element:
        return ET.SubElement(self.root if parent is None else parent, tag, self._fmt(attrs))

    def group(self, parent: ET.Element | None = None, **attrs) -> ET.Element:
        return self.add("g", parent=parent, **attrs)

    def linear_grad(
        self,
        gid: str,
        stops: list[tuple[float, str, float]],
        x1: float = 0.0,
        y1: float = 0.0,
        x2: float = 0.0,
        y2: float = 1.0,
    ) -> str:
        g = ET.SubElement(
            self.defs,
            "linearGradient",
            id=gid,
            x1=f"{x1:.2f}",
            y1=f"{y1:.2f}",
            x2=f"{x2:.2f}",
            y2=f"{y2:.2f}",
        )
        for off, col, op in stops:
            st = {"offset": f"{off:.3f}", "stop-color": col}
            if op < 1.0:
                st["stop-opacity"] = f"{op:.3f}"
            ET.SubElement(g, "stop", st)
        return f"url(#{gid})"

    def radial_grad(
        self,
        gid: str,
        stops: list[tuple[float, str, float]],
        cx: float = 0.35,
        cy: float = 0.30,
        r: float = 0.72,
    ) -> str:
        g = ET.SubElement(
            self.defs,
            "radialGradient",
            id=gid,
            cx=f"{cx:.2f}",
            cy=f"{cy:.2f}",
            r=f"{r:.2f}",
        )
        for off, col, op in stops:
            st = {"offset": f"{off:.3f}", "stop-color": col}
            if op < 1.0:
                st["stop-opacity"] = f"{op:.3f}"
            ET.SubElement(g, "stop", st)
        return f"url(#{gid})"

    def clip_rect(self, cid: str, x: float, y: float, w: float, h: float, rx: float = 0.0) -> str:
        cp = ET.SubElement(self.defs, "clipPath", id=cid)
        self.add("rect", parent=cp, x=x, y=y, width=w, height=h, rx=rx, ry=rx)
        return f"url(#{cid})"

    def rect(self, x: float, y: float, w: float, h: float, parent=None, **attrs) -> ET.Element:
        return self.add("rect", parent=parent, x=x, y=y, width=w, height=h, **attrs)

    def circle(self, cx: float, cy: float, r: float, parent=None, **attrs) -> ET.Element:
        return self.add("circle", parent=parent, cx=cx, cy=cy, r=r, **attrs)

    def ellipse(
        self, cx: float, cy: float, rx: float, ry: float, deg: float = 0.0, parent=None, **attrs
    ) -> ET.Element:
        if abs(deg) > 1e-4:
            attrs["transform"] = f"rotate({deg:.2f} {cx:.3f} {cy:.3f})"
        return self.add("ellipse", parent=parent, cx=cx, cy=cy, rx=rx, ry=ry, **attrs)

    def line(self, x1: float, y1: float, x2: float, y2: float, parent=None, **attrs) -> ET.Element:
        return self.add("line", parent=parent, x1=x1, y1=y1, x2=x2, y2=y2, **attrs)

    def polyline(self, pts: list[tuple[float, float]], parent=None, **attrs) -> ET.Element:
        attrs.setdefault("fill", "none")
        attrs.setdefault("stroke_linecap", "round")
        attrs.setdefault("stroke_linejoin", "round")
        pstr = " ".join(f"{x:.3f},{y:.3f}" for x, y in pts)
        return self.add("polyline", parent=parent, points=pstr, **attrs)

    def polygon(self, pts: list[tuple[float, float]], parent=None, **attrs) -> ET.Element:
        attrs.setdefault("stroke_linejoin", "round")
        pstr = " ".join(f"{x:.3f},{y:.3f}" for x, y in pts)
        return self.add("polygon", parent=parent, points=pstr, **attrs)

    def text(
        self,
        x: float,
        y: float,
        content: str,
        font_pt: float,
        fill: str = INK,
        anchor: str = "middle",
        bold: bool = False,
        rotate_deg: float = 0.0,
        parent=None,
    ) -> ET.Element:
        size_mm = font_pt * 25.4 / 72.0
        attrs = dict(
            x=x,
            y=y,
            fill=fill,
            font_family="Arial",
            font_size=round(size_mm, 3),
            text_anchor=anchor,
            font_weight="bold" if bold else "normal",
        )
        if abs(rotate_deg) > 1e-4:
            attrs["transform"] = f"rotate({rotate_deg:.1f} {x:.3f} {y:.3f})"
        el = self.add("text", parent=parent, **attrs)
        el.text = content
        return el

    def save(self) -> None:
        ET.indent(self.root, space="  ")
        ET.ElementTree(self.root).write(self.path, encoding="utf-8", xml_declaration=False)


def _sample_cubic(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    n: int = 28,
) -> list[tuple[float, float]]:
    pts = []
    for i in range(n + 1):
        t = i / n
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def _organic_blob(
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    phase: float = 0.0,
    wobble1: float = 0.09,
    wobble2: float = 0.05,
    k1: int = 5,
    k2: int = 8,
    n: int = 72,
) -> list[tuple[float, float]]:
    pts = []
    for i in range(n):
        t = 2.0 * pi * i / n
        r = 1.0 + wobble1 * cos(k1 * t + phase) + wobble2 * sin(k2 * t - 0.7 * phase)
        pts.append((cx + rx * r * cos(t), cy + ry * r * sin(t)))
    return pts


def _starburst(
    cx: float, cy: float, r_outer: float, r_inner: float, spikes: int = 6, rot: float = 0.0
) -> list[tuple[float, float]]:
    pts = []
    for i in range(2 * spikes):
        a = rot + pi * i / spikes
        r = r_outer if i % 2 == 0 else r_inner
        pts.append((cx + r * cos(a), cy + r * sin(a)))
    return pts


# =============================================================================
# PANEL A: CAR-T IMMUNE SYNAPSE (62.75 x 81.00 mm, text-free pure 2D vector)
# =============================================================================
def build_synapse_svg() -> None:
    W, H = 62.75, 81.00
    cv = VectorCanvas(
        OUT_DIR / "synapse.svg",
        W,
        H,
        "Panel a: CAR-T immune synapse molecular cross-section (pure 2D vector, text-free).",
    )

    # Smooth gradients — crisp editorial contrast (bright airy center fading to defined cortical rim)
    g_cart_cyto = cv.radial_grad(
        "cartCyto",
        [(0.0, "#FFFFFF", 1.0), (0.64, "#F7FBFC", 1.0), (0.88, "#D5ECF2", 1.0), (1.0, "#9FD0DF", 1.0)],
        cx=0.48,
        cy=0.22,
        r=0.82,
    )
    g_tumor_cyto = cv.radial_grad(
        "tumorCyto",
        [(0.0, "#FFFFFF", 1.0), (0.62, "#FEF8F5", 1.0), (0.88, "#F5D2C4", 1.0), (1.0, "#E3A690", 1.0)],
        cx=0.48,
        cy=0.78,
        r=0.82,
    )
    g_cart_nuc = cv.radial_grad(
        "cartNuc",
        [(0.0, "#EFEBF8", 1.0), (0.58, "#C3B4DF", 1.0), (1.0, "#7D68AE", 1.0)],
        cx=0.45,
        cy=0.45,
        r=0.70,
    )
    g_apop_nuc = cv.radial_grad(
        "apopNuc",
        [(0.0, "#E4DBF3", 1.0), (0.52, "#9F8BC9", 1.0), (1.0, "#59418B", 1.0)],
        cx=0.38,
        cy=0.35,
        r=0.72,
    )
    g_head_amber = cv.radial_grad(
        "headAmber",
        [(0.0, "#FFF4D4", 1.0), (0.50, "#DE9B31", 1.0), (1.0, "#9E5E0B", 1.0)],
        cx=0.32,
        cy=0.28,
        r=0.72,
    )
    g_head_teal = cv.radial_grad(
        "headTeal",
        [(0.0, "#D8EFF6", 1.0), (0.48, "#227896", 1.0), (1.0, "#0D4357", 1.0)],
        cx=0.32,
        cy=0.28,
        r=0.72,
    )
    g_head_coral = cv.radial_grad(
        "headCoral",
        [(0.0, "#FAD9CC", 1.0), (0.50, "#CF5B3A", 1.0), (1.0, "#8B2D13", 1.0)],
        cx=0.32,
        cy=0.28,
        r=0.72,
    )
    g_granule = cv.radial_grad(
        "granuleFill",
        [(0.0, "#FFF8E4", 1.0), (0.62, "#F2CE8A", 1.0), (1.0, "#CF9233", 1.0)],
        cx=0.36,
        cy=0.32,
        r=0.70,
    )
    g_car_ocean = cv.linear_grad(
        "carOcean",
        [(0.0, "#2483A4", 1.0), (0.55, "#166785", 1.0), (1.0, "#0C4256", 1.0)],
        x1=0.0,
        y1=0.0,
        x2=1.0,
        y2=1.0,
    )
    g_car_mint = cv.linear_grad(
        "carMint",
        [(0.0, "#4CBCAE", 1.0), (0.55, "#2A9D8F", 1.0), (1.0, "#196E63", 1.0)],
        x1=0.0,
        y1=0.0,
        x2=1.0,
        y2=1.0,
    )
    g_antigen = cv.linear_grad(
        "antigenGrad",
        [(0.0, "#E37455", 1.0), (0.55, "#C24D2C", 1.0), (1.0, "#852C14", 1.0)],
        x1=0.0,
        y1=0.0,
        x2=1.0,
        y2=1.0,
    )
    g_grzb = cv.radial_grad(
        "grzB",
        [(0.0, "#ECE5F7", 1.0), (0.52, "#8067B4", 1.0), (1.0, "#473274", 1.0)],
        cx=0.32,
        cy=0.30,
        r=0.70,
    )
    g_casp_glow = cv.radial_grad(
        "caspGlow",
        [(0.0, "#F9CE9A", 0.72), (0.55, "#F4BEAA", 0.35), (1.0, "#FFFFFF", 0.0)],
        cx=0.50,
        cy=0.50,
        r=0.50,
    )

    # Open editorial canvas inside Panel a (no box border to collide with left auto callouts;
    # crisp subtle top/bottom clip so curved cell domes terminate cleanly inside the panel plate)
    px0, py0, pw, ph = 0.2, 6.4, W - 0.4, H - 6.8
    clip_id = cv.clip_rect("synClip", px0, py0, pw, ph, rx=1.6)
    scene = cv.group(clip_path=clip_id)

    # Synapse vertical axis centered at cx = 31.8 mm (leaving clean left rail & right flank)
    cx = 31.8

    # Membrane curve functions — graceful organic hemi-cell domes leaving clean white side space
    def y_cart_outer(x: float) -> float:
        dx = (x - cx) / 25.0
        return 35.6 - 13.8 * (dx * dx) + 1.8 * (dx**4)

    def y_cart_slope(x: float) -> float:
        eps = 0.05
        return atan2(y_cart_outer(x + eps) - y_cart_outer(x - eps), 2 * eps)

    def y_tumor_outer(x: float) -> float:
        dx = (x - cx) / 25.0
        indent = 1.65 * exp(-((x - cx) / 10.5) ** 2)
        pore_dip = 0.80 * exp(-((x - 42.4) / 3.2) ** 2)
        return 49.4 + indent + pore_dip + 11.5 * (dx * dx)

    def y_tumor_slope(x: float) -> float:
        eps = 0.05
        return atan2(y_tumor_outer(x + eps) - y_tumor_outer(x - eps), 2 * eps)

    # -------------------------------------------------------------------------
    # 1. TOP CELL: CAR-T CELL DOME (clipped smoothly to [3.0 .. 60.5] mm)
    # -------------------------------------------------------------------------
    x_l, x_r = 2.8, 60.2
    xs_top = [x_l + i * (x_r - x_l) / 76.0 for i in range(77)]
    cart_poly = [(x_l, 6.4), (x_r, 6.4)] + [(x, y_cart_outer(x) - 1.1) for x in reversed(xs_top)]
    cv.polygon(cart_poly, fill=g_cart_cyto, stroke="none", parent=scene)

    # CAR-T nucleus dome peeking at top
    nuc_pts = _organic_blob(cx - 2.2, 7.2, 15.2, 7.0, phase=0.4, wobble1=0.04, wobble2=0.02, k1=4, k2=7)
    cv.polygon(nuc_pts, fill=g_cart_nuc, fill_opacity=0.78, stroke=PLUM, stroke_width=0.28, stroke_opacity=0.68, parent=scene)
    for ang, r1, r2 in [(-0.18, 6.2, 1.4), (0.14, 4.6, 1.1)]:
        cv.ellipse(cx - 2.5 + ang * 16, 10.1 + ang * 3, r1, r2, deg=ang * 40, fill=PLUM, fill_opacity=0.22, parent=scene)

    # Actin cytoskeleton cortex filaments sweeping toward the synaptic MTOC
    actin_curves = [
        ((7.0, 21.5), (15.5, 26.8), (24.5, 30.8), (31.0, 31.6)),
        ((8.8, 19.2), (17.0, 24.2), (25.8, 27.6), (33.5, 29.2)),
        ((56.2, 21.8), (47.5, 26.8), (39.5, 30.5), (33.0, 31.6)),
        ((54.5, 19.2), (46.0, 24.0), (38.0, 27.2), (30.5, 28.8)),
        ((15.0, 17.0), (22.0, 22.8), (29.0, 26.2), (40.5, 25.0)),
        ((48.8, 16.8), (41.2, 22.5), (34.8, 25.6), (23.0, 24.8)),
    ]
    for c0, c1, c2, c3 in actin_curves:
        cv.polyline(
            _sample_cubic(c0, c1, c2, c3, 24),
            stroke=MINT,
            stroke_width=0.24,
            stroke_opacity=0.48,
            parent=scene,
        )

    # MTOC centrosome near upper-right of CAR tail
    mx, my = 39.2, 21.2
    cv.circle(mx, my, 1.15, fill=MINT, fill_opacity=0.30, stroke=MINT, stroke_width=0.24, parent=scene)
    for k in range(8):
        a = k * pi / 4.0 + 0.2
        cv.line(
            mx + 1.15 * cos(a),
            my + 1.15 * sin(a),
            mx + 4.3 * cos(a),
            my + 4.3 * sin(a),
            stroke=MINT,
            stroke_width=0.18,
            stroke_opacity=0.44,
            parent=scene,
        )

    # Polarized Secretory Lytic Granules
    def draw_granule(gx: float, gy: float, r: float, seed: int) -> None:
        r_loc = Random(seed)
        cv.circle(gx, gy, r, fill=g_granule, stroke=OCEAN, stroke_width=0.30, parent=scene)
        n_dots = int(r * 4.5)
        for i in range(n_dots):
            ang = 2.39996 * i + seed
            rad = r * 0.62 * sqrt((i + 0.5) / n_dots)
            dx, dy = rad * cos(ang), rad * sin(ang)
            col = AMBER if (i % 2 == 0) else PLUM
            cv.circle(gx + dx, gy + dy, 0.32 + r_loc.uniform(0.0, 0.08), fill=col, parent=scene)

    granules = [
        (22.4, 21.4, 2.08, 11),
        (18.0, 25.2, 1.78, 17),
        (25.8, 26.4, 1.92, 23),
        (40.2, 26.6, 2.12, 31),
        (45.0, 23.6, 1.78, 37),
        (42.4, 31.2, 1.72, 43),  # Docking granule poised above perforin pore
    ]
    for gx, gy, gr, gseed in granules:
        draw_granule(gx, gy, gr, gseed)

    cv.polyline(
        _sample_cubic((22.4, 23.6), (24.0, 26.0), (25.2, 28.5), (26.4, 31.2), 14),
        stroke=OCEAN,
        stroke_width=0.25,
        stroke_dasharray="0.9,0.7",
        stroke_opacity=0.65,
        parent=scene,
    )
    cv.polyline(
        _sample_cubic((40.2, 28.7), (41.2, 29.7), (41.9, 30.8), (42.4, 32.6), 14),
        stroke=OCEAN,
        stroke_width=0.26,
        stroke_dasharray="0.9,0.7",
        stroke_opacity=0.75,
        parent=scene,
    )

    # -------------------------------------------------------------------------
    # 2. BOTTOM CELL: TUMOR CELL DOME, CLEAVED CASPASE-3 & APOPTOTIC NUCLEUS
    # -------------------------------------------------------------------------
    tumor_poly = [(x, y_tumor_outer(x) + 1.1) for x in xs_top] + [(x_r, H - 0.4), (x_l, H - 0.4)]
    cv.polygon(tumor_poly, fill=g_tumor_cyto, stroke="none", parent=scene)

    # Fragmented Apoptotic Nucleus (karyorrhexis: 4 rich organic chromatin lobes)
    apop_lobes = [
        (25.8, 69.0, 6.2, 4.4, 0.3),
        (33.8, 72.4, 4.5, 3.3, 1.4),
        (20.2, 74.0, 3.6, 2.7, 2.3),
        (35.0, 66.4, 2.8, 2.2, 3.5),
    ]
    for lx, ly, rx, ry, ph_l in apop_lobes:
        pts = _organic_blob(lx, ly, rx, ry, phase=ph_l, wobble1=0.12, wobble2=0.06, k1=4, k2=7, n=56)
        cv.polygon(pts, fill=g_apop_nuc, fill_opacity=0.92, stroke=PLUM, stroke_width=0.34, parent=scene)
        cres = _organic_blob(lx - rx * 0.22, ly + ry * 0.14, rx * 0.48, ry * 0.42, phase=ph_l + 1.0, wobble1=0.10, wobble2=0.04, n=32)
        cv.polygon(cres, fill=PLUM, fill_opacity=0.40, stroke="none", parent=scene)
    for dx, dy, dr in [(30.4, 69.8, 0.56), (23.6, 72.6, 0.48), (32.0, 67.6, 0.42), (28.4, 73.2, 0.45)]:
        cv.circle(dx, dy, dr, fill=PLUM, fill_opacity=0.78, parent=scene)

    # Cleaved Caspase-3 Activation Starburst (directly below Granzyme B entry)
    casx, casy = 43.4, 63.4
    cv.circle(casx, casy, 6.2, fill=g_casp_glow, parent=scene)
    cv.polygon(
        _starburst(casx, casy, 4.4, 2.15, spikes=8, rot=0.18),
        fill=AMBER,
        fill_opacity=0.40,
        stroke=CORAL,
        stroke_width=0.30,
        parent=scene,
    )
    cv.polygon(
        _starburst(casx, casy, 3.0, 1.48, spikes=8, rot=0.38),
        fill=CORAL,
        fill_opacity=0.84,
        stroke=AMBER,
        stroke_width=0.26,
        parent=scene,
    )
    cv.ellipse(casx - 0.78, casy - 0.2, 1.02, 0.68, deg=-22, fill=WHITE, fill_opacity=0.92, stroke=CORAL, stroke_width=0.22, parent=scene)
    cv.ellipse(casx + 0.78, casy + 0.25, 1.02, 0.68, deg=18, fill=WHITE, fill_opacity=0.92, stroke=AMBER, stroke_width=0.22, parent=scene)

    # Apoptotic trigger dashed arrow from cleaved caspase-3 to fragmented nucleus
    cv.polyline(
        _sample_cubic((casx - 3.6, casy + 1.8), (39.2, 66.2), (38.0, 66.4), (37.2, 66.4), 12),
        stroke=CORAL,
        stroke_width=0.40,
        stroke_dasharray="1.0,0.7",
        parent=scene,
    )

    # -------------------------------------------------------------------------
    # 3. DUAL-LAYER PHOSPHOLIPID BILAYERS (CAR-T top & Tumor bottom)
    # -------------------------------------------------------------------------
    def draw_bilayer(
        y_fn,
        slope_fn,
        x_start: float,
        x_end: float,
        step: float,
        thickness: float,
        direction: float,
        outer_grad: str,
        inner_grad: str,
        tail_color: str,
        skip_ranges: list[tuple[float, float]],
    ) -> None:
        x = x_start + 0.4
        idx = 0
        while x <= x_end - 0.3:
            if any(a <= x <= b for a, b in skip_ranges):
                x += step
                idx += 1
                continue
            ang = slope_fn(x)
            tx, ty = cos(ang), sin(ang)
            nx, ny = -sin(ang) * direction, cos(ang) * direction
            yo = y_fn(x)

            def pt(u_lat: float, v_norm: float) -> tuple[float, float]:
                return (x + u_lat * tx + v_norm * nx, yo + u_lat * ty + v_norm * ny)

            for k in (-1, 1):
                wob = 0.08 * (1 if idx % 2 == 0 else -1)
                tail_pts = [
                    pt(0.14 * k, 0.25),
                    pt(0.16 * k + wob, thickness * 0.33),
                    pt(0.13 * k - wob, thickness * 0.66),
                    pt(0.14 * k, thickness - 0.25),
                ]
                cv.polyline(tail_pts, stroke=tail_color, stroke_width=0.16, stroke_opacity=0.80, parent=scene)

            cv.circle(*pt(0.0, 0.0), 0.47, fill=outer_grad, stroke=INK, stroke_width=0.09, stroke_opacity=0.45, parent=scene)
            cv.circle(*pt(0.0, thickness), 0.44, fill=inner_grad, stroke=INK, stroke_width=0.09, stroke_opacity=0.45, parent=scene)
            x += step
            idx += 1

    # CAR-T bilayer (transmembrane slots: pSMAC LFA-1 cluster @ 17.6 & 22.0, cSMAC CAR @ 31.8)
    draw_bilayer(
        y_cart_outer,
        y_cart_slope,
        x_l,
        x_r,
        step=1.08,
        thickness=2.20,
        direction=-1.0,
        outer_grad=g_head_amber,
        inner_grad=g_head_teal,
        tail_color=AMBER,
        skip_ranges=[(16.9, 18.4), (21.3, 22.8), (30.2, 33.4)],
    )

    # Tumor bilayer (transmembrane slots: ICAM-1 @ 17.6 & 22.0, Antigen @ 31.8, Perforin pore @ 40.4..44.4)
    draw_bilayer(
        y_tumor_outer,
        y_tumor_slope,
        x_l,
        x_r,
        step=1.08,
        thickness=2.20,
        direction=+1.0,
        outer_grad=g_head_coral,
        inner_grad=g_head_amber,
        tail_color=CORAL,
        skip_ranges=[(16.9, 18.4), (21.3, 22.8), (30.6, 33.0), (40.4, 44.4)],
    )

    # -------------------------------------------------------------------------
    # 4. CENTRAL CAR–ANTIGEN LOCK-AND-KEY ENGAGEMENT (cx = 31.8 mm)
    # -------------------------------------------------------------------------
    cv.rect(cx - 0.62, 20.8, 1.24, 12.8, rx=0.62, ry=0.62, fill=g_car_ocean, stroke=INK, stroke_width=0.22, parent=scene)
    cv.rect(cx - 1.80, 29.0, 3.60, 3.45, rx=1.1, ry=1.1, fill=g_car_mint, stroke=INK, stroke_width=0.24, parent=scene)
    for iy in (22.3, 24.8, 27.3):
        cv.rect(cx - 1.35, iy - 0.66, 2.70, 1.32, rx=0.62, ry=0.62, fill=g_car_ocean, stroke=WHITE, stroke_width=0.24, parent=scene)

    # Phosphorylation sparks (pY starbursts flanking CD3zeta & CD28)
    for sx, sy, sr in [(cx - 2.75, 22.3, 1.22), (cx + 2.75, 24.8, 1.30), (cx - 2.75, 27.3, 1.22), (cx + 2.95, 30.7, 1.22)]:
        cv.circle(sx, sy, sr * 1.28, fill=AMBER, fill_opacity=0.26, parent=scene)
        cv.polygon(_starburst(sx, sy, sr, sr * 0.45, spikes=6, rot=0.25), fill=AMBER, stroke=CORAL, stroke_width=0.18, parent=scene)
        cv.circle(sx, sy, sr * 0.30, fill=WHITE, parent=scene)

    # Transmembrane helix + flexible hinge
    cv.rect(cx - 1.18, 32.6, 2.36, 3.75, rx=0.75, ry=0.75, fill=g_car_ocean, stroke=INK, stroke_width=0.24, parent=scene)
    for hy in (33.5, 34.4, 35.3):
        cv.line(cx - 0.96, hy, cx + 0.96, hy - 0.35, stroke=WHITE, stroke_width=0.24, stroke_opacity=0.78, parent=scene)
    cv.rect(cx - 0.74, 36.1, 1.48, 2.55, rx=0.4, ry=0.4, fill=g_car_ocean, stroke=INK, stroke_width=0.20, parent=scene)

    # Twin scFv VH/VL lobes forming precision concave binding pocket
    vh_pts = [
        (cx - 0.4, 38.3), (cx - 2.9, 38.7), (cx - 4.1, 40.5),
        (cx - 3.7, 43.3), (cx - 2.0, 44.3), (cx - 1.2, 42.7), (cx - 0.3, 41.9),
    ]
    vl_pts = [
        (cx + 0.4, 38.3), (cx + 2.9, 38.7), (cx + 4.1, 40.5),
        (cx + 3.7, 43.3), (cx + 2.0, 44.3), (cx + 1.2, 42.7), (cx + 0.3, 41.9),
    ]
    cv.polygon(vh_pts, fill=g_car_ocean, stroke=INK, stroke_width=0.26, parent=scene)
    cv.polygon(vl_pts, fill=g_car_mint, stroke=INK, stroke_width=0.26, parent=scene)
    cv.polyline(
        _sample_cubic((cx - 2.6, 38.7), (cx - 1.4, 37.3), (cx + 1.4, 37.3), (cx + 2.6, 38.7), 14),
        stroke=INK,
        stroke_width=0.26,
        parent=scene,
    )

    # Tumor surface antigen fitting snugly into scFv pocket
    cv.rect(cx - 0.84, 46.8, 1.68, 7.0, rx=0.55, ry=0.55, fill=g_antigen, stroke=INK, stroke_width=0.24, parent=scene)
    ag_pts = [
        (cx - 1.15, 47.0), (cx - 2.48, 45.2), (cx - 1.85, 43.2),
        (cx, 42.25), (cx + 1.85, 43.2), (cx + 2.48, 45.2), (cx + 1.15, 47.0),
    ]
    cv.polygon(ag_pts, fill=g_antigen, stroke=INK, stroke_width=0.26, parent=scene)
    cv.ellipse(cx - 0.55, 44.0, 0.75, 0.44, deg=-28, fill=WHITE, fill_opacity=0.45, parent=scene)

    # -------------------------------------------------------------------------
    # 5. pSMAC LFA-1 / ICAM-1 ADHESION RING CLUSTER (left flank: x = 17.6 & 22.0)
    # Canonical polarized secretory synapse layout: adhesion ring on left,
    # cSMAC CAR-Antigen center, secretory cytolytic domain cleanly on right!
    # -------------------------------------------------------------------------
    def draw_adhesion_pair(ax: float, flip: float = 1.0) -> None:
        yt = y_cart_outer(ax)
        yb = y_tumor_outer(ax)
        ymid = 0.5 * (yt + yb)
        for dx in (-0.42, 0.42):
            cv.polyline(
                [(ax + dx * 0.8, yt - 2.2), (ax + dx, yt + 1.2), (ax + dx * 1.2 + 0.30 * flip, ymid - 1.5)],
                stroke=MINT,
                stroke_width=0.48,
                parent=scene,
            )
        cv.ellipse(ax + 0.30 * flip, ymid - 1.05, 1.45, 1.05, deg=10 * flip, fill=g_car_mint, stroke=INK, stroke_width=0.20, parent=scene)
        cv.line(ax, yb + 2.2, ax + 0.22 * flip, ymid + 0.5, stroke=PLUM, stroke_width=0.50, parent=scene)
        for frac in (0.18, 0.46, 0.74):
            by = yb - 0.5 - frac * (yb - ymid - 1.2)
            bx = ax + 0.22 * flip * frac
            cv.ellipse(bx, by, 0.90, 1.18, deg=-8 * flip, fill=g_grzb, stroke=INK, stroke_width=0.18, parent=scene)

    draw_adhesion_pair(17.6, flip=1.0)
    draw_adhesion_pair(22.0, flip=-1.0)

    # -------------------------------------------------------------------------
    # 6. SECRETORY DOMAIN: PERFORIN PORE & GRANZYME B INFLUX (x = 42.4 mm)
    # Completely unobstructed right flank for razor-clean callout leaders!
    # -------------------------------------------------------------------------
    px_pore = 42.4
    yp_top = y_tumor_outer(px_pore) - 0.4

    cv.rect(px_pore - 1.18, yp_top + 0.1, 2.36, 3.0, rx=0.4, ry=0.4, fill="#DCEFF5", stroke="none", parent=scene)
    for side in (-1, 1):
        sx = px_pore + side * 1.46
        cv.rect(sx - 0.54, yp_top - 0.35, 1.08, 3.75, rx=0.46, ry=0.46, fill=g_head_amber, stroke=INK, stroke_width=0.22, parent=scene)
        cv.rect(sx - 0.18, yp_top + 0.1, 0.36, 2.65, rx=0.15, ry=0.15, fill=WHITE, fill_opacity=0.45, parent=scene)
    cv.ellipse(px_pore, yp_top - 0.1, 2.0, 0.56, fill="none", stroke=AMBER, stroke_width=0.40, parent=scene)

    # Released perforin monomers assembling toward the pore
    for m_x, m_y, m_deg in [(39.8, 39.2, 24), (44.0, 41.2, -30), (40.5, 45.2, 12), (44.2, 47.0, -18)]:
        cv.ellipse(m_x, m_y, 0.90, 0.45, deg=m_deg, fill=g_head_amber, stroke=INK, stroke_width=0.15, parent=scene)

    # Granzyme B influx trajectory + globular protease spheres
    grz_traj = _sample_cubic((42.4, 33.4), (42.2, 41.2), (42.4, 48.6), (43.2, 58.6), 24)
    cv.polyline(grz_traj, stroke=PLUM, stroke_width=0.38, stroke_dasharray="1.1,0.75", stroke_opacity=0.88, parent=scene)
    cv.polygon([(43.2, 59.4), (42.5, 57.9), (43.9, 58.0)], fill=PLUM, stroke="none", parent=scene)

    for gx, gy, gr in [
        (42.4, 36.8, 0.76), (41.9, 43.0, 0.80), (42.4, 49.6, 0.82),
        (42.4, 53.6, 0.82), (42.8, 56.8, 0.78), (39.8, 56.4, 0.66),
    ]:
        cv.circle(gx, gy, gr, fill=g_grzb, stroke=INK, stroke_width=0.16, parent=scene)

    # Perforin curved release trajectory
    perf_traj = _sample_cubic((41.2, 33.6), (38.8, 39.5), (39.0, 45.0), (40.8, 49.4), 18)
    cv.polyline(perf_traj, stroke=AMBER, stroke_width=0.36, stroke_dasharray="0.9,0.7", stroke_opacity=0.90, parent=scene)

    cv.save()


# =============================================================================
# PANEL B: TME REMODELING (53.45 x 81.00 mm, text-free pure 2D vector)
# =============================================================================
def build_tme_svg() -> None:
    W, H = 53.45, 81.00
    cv = VectorCanvas(
        OUT_DIR / "tme_remodeling.svg",
        W,
        H,
        "Panel b: Spatial transition from Cold immunosuppressive TME to Hot infiltrated TME (text-free).",
    )
    rng = Random(4101)

    # Ultra-airy compartment washes (keep backdrop crisp white-leaning so cells & fibers pop!)
    g_cold_bg = cv.linear_grad(
        "coldBg",
        [(0.0, "#F7F6FA", 1.0), (0.65, "#FAF9FC", 1.0), (1.0, "#FFFFFF", 1.0)],
        x1=0.0,
        y1=0.0,
        x2=1.0,
        y2=1.0,
    )
    g_hot_bg = cv.linear_grad(
        "hotBg",
        [(0.0, "#F3FAF8", 1.0), (0.65, "#F8FDFB", 1.0), (1.0, "#FFFFFF", 1.0)],
        x1=0.0,
        y1=0.0,
        x2=1.0,
        y2=1.0,
    )
    g_lactate = cv.radial_grad(
        "lactateHaze",
        [(0.0, "#D3C6EB", 0.58), (0.58, "#E8E0F5", 0.28), (1.0, "#FFFFFF", 0.0)],
        cx=0.50,
        cy=0.50,
        r=0.50,
    )
    g_chemokine = cv.radial_grad(
        "chemokinePlume",
        [(0.0, "#ADE4D8", 0.62), (0.55, "#DAF4EE", 0.30), (1.0, "#FFFFFF", 0.0)],
        cx=0.50,
        cy=0.50,
        r=0.50,
    )
    # Richer, higher-contrast biological cell gradients (Cell / Nature Medicine print punch)
    g_tumor = cv.radial_grad(
        "tmeTumor",
        [(0.0, "#FDE8DF", 1.0), (0.52, "#E7997E", 1.0), (1.0, "#C24D2C", 1.0)],
        cx=0.36,
        cy=0.34,
        r=0.72,
    )
    g_tumor_apop = cv.radial_grad(
        "tmeTumorApop",
        [(0.0, "#FDEFE9", 1.0), (0.55, "#EBB5A2", 1.0), (1.0, "#CD6E51", 1.0)],
        cx=0.40,
        cy=0.36,
        r=0.72,
    )
    g_cart = cv.radial_grad(
        "tmeCart",
        [(0.0, "#DCF1F7", 1.0), (0.48, "#4C9CB8", 1.0), (1.0, "#12556F", 1.0)],
        cx=0.34,
        cy=0.30,
        r=0.70,
    )
    g_m2 = cv.radial_grad(
        "tmeM2",
        [(0.0, "#EFEAF8", 1.0), (0.52, "#AE99D4", 1.0), (1.0, "#6A539B", 1.0)],
        cx=0.38,
        cy=0.34,
        r=0.72,
    )
    g_m1 = cv.radial_grad(
        "tmeM1",
        [(0.0, "#E4F8F4", 1.0), (0.52, "#6AC7B9", 1.0), (1.0, "#208478", 1.0)],
        cx=0.38,
        cy=0.34,
        r=0.72,
    )
    g_dc = cv.radial_grad(
        "tmeDC",
        [(0.0, "#FFF6DE", 1.0), (0.52, "#EBB85B", 1.0), (1.0, "#C27D1A", 1.0)],
        cx=0.40,
        cy=0.35,
        r=0.70,
    )
    g_vessel = cv.linear_grad(
        "vesselFill",
        [(0.0, "#EEAE9A", 0.80), (0.50, "#FBE0D7", 0.85), (1.0, "#EEAE9A", 0.80)],
        x1=0.0,
        y1=0.0,
        x2=1.0,
        y2=0.0,
    )

    def draw_cart(parent, x: float, y: float, r: float = 1.90, angle_car: float = 0.0) -> None:
        cv.circle(x, y, r, fill=g_cart, stroke=OCEAN, stroke_width=0.28, parent=parent)
        cv.circle(x - r * 0.10, y + r * 0.06, r * 0.62, fill=INK, fill_opacity=0.52, parent=parent)
        for k in (-0.55, 0.0, 0.55):
            a = angle_car + k
            p1 = (x + r * cos(a), y + r * sin(a))
            p2 = (x + (r + 0.68) * cos(a), y + (r + 0.68) * sin(a))
            p3a = (x + (r + 1.08) * cos(a - 0.25), y + (r + 1.08) * sin(a - 0.25))
            p3b = (x + (r + 1.08) * cos(a + 0.25), y + (r + 1.08) * sin(a + 0.25))
            cv.polyline([p1, p2, p3a], stroke=OCEAN, stroke_width=0.24, parent=parent)
            cv.polyline([p2, p3b], stroke=OCEAN, stroke_width=0.24, parent=parent)

    def draw_macrophage(parent, x: float, y: float, r: float, fill_g: str, stroke_c: str, phase: float) -> None:
        pts = _organic_blob(x, y, r * 1.24, r * 0.88, phase=phase, wobble1=0.22, wobble2=0.11, k1=5, k2=9, n=64)
        cv.polygon(pts, fill=fill_g, stroke=stroke_c, stroke_width=0.28, parent=parent)
        cv.ellipse(x + r * 0.20, y - r * 0.05, r * 0.44, r * 0.28, deg=-22 + phase * 18, fill=stroke_c, fill_opacity=0.56, parent=parent)
        for vx, vy in [(-0.42, 0.24), (-0.25, -0.30), (0.05, 0.36)]:
            cv.circle(x + vx * r, y + vy * r, r * 0.11, fill=WHITE, fill_opacity=0.78, parent=parent)

    def draw_dendritic_cell(parent, x: float, y: float, r: float, phase: float) -> None:
        n = 84
        pts = []
        for i in range(n):
            t = 2.0 * pi * i / n
            spike = max(0.0, cos(7 * (t + phase))) ** 4
            rad = r * (0.64 + 0.88 * spike + 0.08 * sin(3 * t))
            pts.append((x + rad * cos(t), y + rad * sin(t)))
        cv.polygon(pts, fill=g_dc, stroke=AMBER, stroke_width=0.28, parent=parent)
        cv.ellipse(x, y, r * 0.34, r * 0.24, deg=18, fill=CORAL, fill_opacity=0.55, parent=parent)

    def draw_tumor_cell(parent, x: float, y: float, rx: float, ry: float, phase: float, apoptotic: bool = False) -> None:
        pts = _organic_blob(x, y, rx, ry, phase=phase, wobble1=0.11 if not apoptotic else 0.18, wobble2=0.06, k1=5, k2=8, n=52)
        cv.polygon(
            pts,
            fill=g_tumor_apop if apoptotic else g_tumor,
            stroke=CORAL,
            stroke_width=0.28,
            stroke_dasharray="0.9,0.6" if apoptotic else None,
            parent=parent,
        )
        if apoptotic:
            cv.circle(x - rx * 0.22, y - ry * 0.10, rx * 0.22, fill=PLUM, fill_opacity=0.62, parent=parent)
            cv.circle(x + rx * 0.20, y + ry * 0.16, rx * 0.18, fill=PLUM, fill_opacity=0.58, parent=parent)
        else:
            cv.ellipse(x + rx * 0.06, y, rx * 0.42, ry * 0.36, deg=phase * 25, fill=CORAL, fill_opacity=0.46, parent=parent)

    # -------------------------------------------------------------------------
    # TOP COMPARTMENT: COLD / IMMUNOSUPPRESSIVE TME (y = 6.6..39.0 mm)
    # -------------------------------------------------------------------------
    tx0, ty0, tw, th = 0.4, 6.6, W - 0.8, 32.4
    cv.rect(tx0, ty0, tw, th, rx=1.8, ry=1.8, fill=g_cold_bg, stroke=PLUM, stroke_width=0.34, stroke_opacity=0.48)
    cold_clip = cv.clip_rect("coldClip", tx0 + 0.15, ty0 + 0.15, tw - 0.3, th - 0.3, rx=1.65)
    cold = cv.group(clip_path=cold_clip)

    cv.ellipse(34.5, 22.0, 16.5, 11.2, fill=g_lactate, parent=cold)

    # Dense crosslinked collagen ECM wall (x = 15..20.5)
    wall_curves = [
        ((15.6, 7.0), (17.2, 15.2), (15.0, 24.5), (16.8, 38.6)),
        ((17.1, 7.0), (15.2, 16.5), (18.2, 25.5), (15.8, 38.6)),
        ((18.6, 7.0), (20.2, 14.5), (16.8, 26.5), (19.2, 38.6)),
        ((20.0, 7.2), (17.8, 17.5), (21.0, 27.0), (18.4, 38.6)),
        ((14.0, 11.2), (25.0, 10.2), (37.0, 12.0), (51.5, 10.0)),
        ((14.4, 12.8), (27.0, 11.4), (39.5, 13.2), (51.8, 11.8)),
        ((14.5, 32.8), (26.0, 34.0), (38.5, 32.8), (51.5, 34.2)),
    ]
    for idx, (c0, c1, c2, c3) in enumerate(wall_curves):
        pts = _sample_cubic(c0, c1, c2, c3, 28)
        col = COLLAGEN if idx % 2 == 0 else COLLAGEN_LT
        cv.polyline(pts, stroke=col, stroke_width=0.56 if idx < 4 else 0.42, stroke_opacity=0.88, parent=cold)
        cv.polyline([(x + 0.16, y) for x, y in pts], stroke=WHITE, stroke_width=0.14, stroke_opacity=0.45, parent=cold)

    # Tightly packed tumor nest (shifted 1.5 mm higher to leave bottom strip clean for labels!)
    cold_tumors = [
        (31.2, 17.8, 3.5, 2.9, 0.2),
        (37.4, 17.0, 3.7, 2.9, 1.1),
        (43.2, 19.6, 3.3, 3.0, 2.0),
        (28.8, 23.2, 3.5, 2.9, 2.8),
        (35.0, 22.8, 3.9, 3.1, 3.6),
        (41.2, 25.0, 3.5, 2.9, 4.4),
        (33.8, 28.4, 3.6, 2.8, 5.1),
    ]
    for cx_t, cy_t, rx, ry, ph in cold_tumors:
        draw_tumor_cell(cold, cx_t, cy_t, rx, ry, ph, apoptotic=False)

    # M2 immunosuppressive macrophages
    draw_macrophage(cold, 23.8, 16.6, 2.85, g_m2, PLUM, phase=0.5)
    draw_macrophage(cold, 24.4, 29.6, 3.00, g_m2, PLUM, phase=2.2)
    draw_macrophage(cold, 46.6, 29.2, 2.65, g_m2, PLUM, phase=4.1)

    for _ in range(28):
        lx = rng.uniform(20.5, 49.5)
        ly = rng.uniform(12.5, 32.8)
        cv.circle(lx, ly, rng.uniform(0.26, 0.45), fill=PLUM, fill_opacity=0.56, parent=cold)

    # Excluded CAR-T cells trapped on the left outside collagen barrier
    for tx_c, ty_c, ang in [(6.2, 15.8, 0.1), (10.0, 20.6, -0.15), (6.2, 25.8, 0.2), (10.2, 30.2, -0.1)]:
        draw_cart(cold, tx_c, ty_c, r=1.84, angle_car=ang)
        cv.polyline(
            [(tx_c + 2.4, ty_c), (tx_c + 4.1, ty_c - 0.5), (tx_c + 3.2, ty_c - 1.3)],
            stroke=OCEAN,
            stroke_width=0.26,
            stroke_opacity=0.68,
            parent=cold,
        )

    # -------------------------------------------------------------------------
    # BOTTOM COMPARTMENT: HOT / INFILTRATED TME (y = 48.0..80.4 mm)
    # -------------------------------------------------------------------------
    bx0, by0, bw, bh = 0.4, 48.0, W - 0.8, 32.4
    cv.rect(bx0, by0, bw, bh, rx=1.8, ry=1.8, fill=g_hot_bg, stroke=MINT, stroke_width=0.38, stroke_opacity=0.68)
    hot_clip = cv.clip_rect("hotClip", bx0 + 0.15, by0 + 0.15, bw - 0.3, bh - 0.3, rx=1.65)
    hot = cv.group(clip_path=hot_clip)

    cv.ellipse(31.8, 63.2, 18.5, 11.8, fill=g_chemokine, parent=hot)

    # Loosened, degraded ECM strands
    for c0, c1, c2, c3 in [
        ((15.5, 50.6), (22.0, 52.8), (33.0, 51.2), (49.5, 53.2)),
        ((17.0, 73.6), (27.5, 72.4), (38.0, 74.2), (50.0, 73.0)),
    ]:
        cv.polyline(
            _sample_cubic(c0, c1, c2, c3, 22),
            stroke=COLLAGEN,
            stroke_width=0.32,
            stroke_dasharray="1.8,1.4",
            stroke_opacity=0.52,
            parent=hot,
        )

    # Normalized tumor micro-vessel along left flank
    vl = _sample_cubic((4.2, 47.8), (2.4, 57.5), (6.4, 68.5), (3.8, 80.6), 26)
    vr = _sample_cubic((9.4, 47.8), (7.6, 57.5), (11.6, 68.5), (9.0, 80.6), 26)
    cv.polygon(vl + list(reversed(vr)), fill=g_vessel, stroke="none", parent=hot)
    cv.polyline(vl, stroke=CORAL, stroke_width=0.38, stroke_opacity=0.88, parent=hot)
    cv.polyline(vr, stroke=CORAL, stroke_width=0.38, stroke_opacity=0.88, stroke_dasharray="4.2,2.2", parent=hot)
    for ex, ey, edeg in [(3.7, 54.0, -82), (8.9, 55.6, -80), (5.2, 65.5, 78), (10.4, 68.2, 80), (4.6, 75.8, -76)]:
        cv.ellipse(ex, ey, 1.38, 0.38, deg=edeg, fill=CORAL, fill_opacity=0.68, parent=hot)
    for rx_c, ry_c, rdeg in [(6.2, 52.2, 16), (6.8, 62.2, -20), (7.2, 74.2, 14)]:
        cv.ellipse(rx_c, ry_c, 1.30, 0.65, deg=rdeg, fill=CORAL, fill_opacity=0.45, stroke=CORAL, stroke_width=0.16, parent=hot)

    # CXCL9/10 chemokine directional dots
    for _ in range(36):
        kx = rng.uniform(11.5, 48.0)
        ky = rng.uniform(52.0, 74.0)
        cv.circle(kx, ky, rng.uniform(0.28, 0.48), fill=MINT, fill_opacity=0.68, parent=hot)

    # Shrinking & apoptotic tumor nest (shifted slightly up so bottom strip is 100% open)
    hot_tumors = [
        (33.2, 59.6, 2.7, 2.3, 0.8),
        (38.8, 61.6, 2.8, 2.4, 1.9),
        (34.4, 65.6, 2.6, 2.2, 3.1),
        (40.2, 67.0, 2.3, 2.0, 4.2),
    ]
    for cx_t, cy_t, rx, ry, ph in hot_tumors:
        draw_tumor_cell(hot, cx_t, cy_t, rx, ry, ph, apoptotic=True)

    # Infiltrating CAR-T cells swarming the shrinking tumor nest
    for ix, iy, iang in [
        (9.6, 59.2, 0.15), (17.4, 57.6, 0.20), (28.8, 58.6, 0.25),
        (35.8, 55.2, 1.35), (43.8, 60.6, 2.95), (29.8, 67.0, -0.35), (38.6, 71.4, -1.35),
    ]:
        draw_cart(hot, ix, iy, r=1.80, angle_car=iang)

    for sx, sy in [(31.0, 59.0), (35.2, 57.6), (41.3, 61.2), (32.0, 66.4), (39.3, 69.2)]:
        cv.polygon(_starburst(sx, sy, 1.12, 0.44, spikes=6, rot=0.3), fill=AMBER, stroke=CORAL, stroke_width=0.16, parent=hot)

    cv.polyline(
        _sample_cubic((11.6, 59.0), (14.2, 58.4), (19.5, 58.0), (26.2, 58.4), 14),
        stroke=OCEAN,
        stroke_width=0.30,
        stroke_dasharray="1.0,0.7",
        stroke_opacity=0.80,
        parent=hot,
    )

    # M1 pro-inflammatory macrophages & stellate Dendritic Cells
    draw_macrophage(hot, 22.8, 65.8, 2.85, g_m1, MINT, phase=1.0)
    draw_macrophage(hot, 46.2, 69.4, 2.70, g_m1, MINT, phase=3.4)
    draw_dendritic_cell(hot, 23.6, 54.4, 2.95, phase=0.2)
    draw_dendritic_cell(hot, 45.6, 54.6, 2.75, phase=0.8)

    cv.save()


# =============================================================================
# PANEL C: CYTOLYTIC KINETICS PLOT (48.80 x 81.00 mm, native Arial >= 7.2 pt)
# =============================================================================
def build_kinetics_svg() -> None:
    W, H = 48.80, 81.00
    cv = VectorCanvas(
        OUT_DIR / "kinetics_plot.svg",
        W,
        H,
        "Panel c: Illustrative tumor lysis and IFN-gamma secretion kinetics (pure vector plot).",
    )

    # Crisp white editorial frame matching Panel b's clean card rhythm
    cv.rect(0.4, 6.4, W - 0.8, H - 6.8, rx=1.8, ry=1.8, fill=WHITE, stroke=FRAME_GRAY, stroke_width=0.32)

    times = [0.0, 6.0, 12.0, 18.0, 24.0, 36.0, 48.0]

    lysis_reprog = [(4, 1.5), (19, 3.0), (44, 4.2), (68, 4.5), (82, 4.0), (92, 3.0), (96, 2.2)]
    lysis_conv   = [(4, 1.5), (11, 2.2), (24, 3.2), (35, 3.6), (43, 3.8), (47, 3.5), (45, 3.8)]
    lysis_ctrl   = [(3, 1.2), (4, 1.3),  (5, 1.5),  (6, 1.6),  (7, 1.6),  (8, 1.8),  (9, 1.8)]

    ifn_reprog = [(0.3, 0.15), (2.2, 0.45), (6.4, 0.80), (10.5, 0.95), (12.8, 1.05), (13.6, 0.90), (13.0, 0.95)]
    ifn_conv   = [(0.3, 0.15), (1.1, 0.25), (3.1, 0.48), (4.8, 0.62),  (5.5, 0.68),  (5.0, 0.65),  (4.1, 0.60)]
    ifn_ctrl   = [(0.2, 0.10), (0.3, 0.12), (0.4, 0.14), (0.5, 0.15),  (0.6, 0.16),  (0.7, 0.18),  (0.6, 0.16)]

    ax_x0, ax_x1 = 12.6, 45.8
    sub1_y0, sub1_y1 = 10.6, 39.8  # Top subplot: Tumor lysis (0..100%)
    sub2_y0, sub2_y1 = 46.2, 72.2  # Bottom subplot: IFN-gamma (0..15 ng/mL)

    def draw_marker(cx: float, cy: float, kind: str, color: str) -> None:
        if kind == "circle":
            cv.circle(cx, cy, 0.92, fill=color, stroke=WHITE, stroke_width=0.24)
        elif kind == "square":
            s = 1.58
            cv.rect(cx - s / 2, cy - s / 2, s, s, fill=color, stroke=WHITE, stroke_width=0.24)
        elif kind == "diamond":
            r = 0.98
            pts = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
            cv.polygon(pts, fill=WHITE, stroke=color, stroke_width=0.38)

    def draw_subplot(
        y0: float,
        y1: float,
        y_max: float,
        y_ticks: list[int],
        y_label: str,
        series_list: list[tuple[list[tuple[float, float]], str, str, bool]],
        show_xticks: bool,
    ) -> None:
        def map_x(t: float) -> float:
            return ax_x0 + (t / 48.0) * (ax_x1 - ax_x0)

        def map_y(v: float) -> float:
            return y1 - (v / y_max) * (y1 - y0)

        for tv in y_ticks:
            yy = map_y(float(tv))
            if tv > 0:
                cv.line(ax_x0, yy, ax_x1, yy, stroke=GRID_GRAY, stroke_width=0.22)
            cv.line(ax_x0 - 1.0, yy, ax_x0, yy, stroke=INK, stroke_width=0.32)
            cv.text(ax_x0 - 1.6, yy + 0.85, str(tv), font_pt=7.2, fill=INK, anchor="end")

        for tx_val in (0, 12, 24, 36, 48):
            xx = map_x(float(tx_val))
            cv.line(xx, y1, xx, y1 + 1.0, stroke=INK, stroke_width=0.32)
            if show_xticks:
                cv.text(xx, y1 + 3.45, str(tx_val), font_pt=7.2, fill=INK, anchor="middle")

        # Shaded +-SD ribbons
        for data, col, _mk, _dash in series_list:
            upper = [(map_x(t), map_y(min(y_max, m + sd))) for t, (m, sd) in zip(times, data)]
            lower = [(map_x(t), map_y(max(0.0, m - sd))) for t, (m, sd) in zip(times, data)]
            cv.polygon(upper + list(reversed(lower)), fill=col, fill_opacity=0.16, stroke="none")

        # Crisp L-shaped axes
        cv.polyline([(ax_x0, y0), (ax_x0, y1), (ax_x1, y1)], stroke=INK, stroke_width=0.40)

        # Curves + markers
        for data, col, mk, dashed in series_list:
            pts = [(map_x(t), map_y(m)) for t, (m, _sd) in zip(times, data)]
            cv.polyline(
                pts,
                stroke=col,
                stroke_width=0.68 if not dashed else 0.52,
                stroke_dasharray="1.5,1.0" if dashed else None,
            )
            for cx, cy in pts:
                draw_marker(cx, cy, mk, col)

        cv.text(3.9, 0.5 * (y0 + y1), y_label, font_pt=7.4, fill=INK, anchor="middle", bold=True, rotate_deg=-90.0)

    # Top subplot: Tumor lysis (%)
    draw_subplot(
        sub1_y0,
        sub1_y1,
        100.0,
        [0, 25, 50, 75, 100],
        "Tumor lysis (%)",
        [
            (lysis_ctrl, CTRL_GRAY, "diamond", True),
            (lysis_conv, CORAL, "square", False),
            (lysis_reprog, OCEAN, "circle", False),
        ],
        show_xticks=False,
    )

    # Direct labels placed in wide open whitespace — ZERO overlap with curves or ribbons!
    # At t=22..48: Reprog is y=17.0..11.8, Conv is y=27.5..26.7, Control is y=37.8..37.2.
    cv.text(45.8, 22.0, "CAR-T + Reprog.", font_pt=7.2, fill=OCEAN, anchor="end", bold=True)
    cv.text(45.8, 32.0, "Conv. CAR-T", font_pt=7.2, fill=CORAL, anchor="end", bold=True)
    cv.text(45.8, 36.0, "Control", font_pt=7.2, fill=SUB_GRAY, anchor="end", bold=False)
    cv.text(13.8, 13.6, "Mean ± SD", font_pt=7.2, fill=SUB_GRAY, anchor="start")

    # Bottom subplot: IFN-gamma (ng/mL)
    draw_subplot(
        sub2_y0,
        sub2_y1,
        15.0,
        [0, 5, 10, 15],
        "IFN-γ (ng/mL)",
        [
            (ifn_ctrl, CTRL_GRAY, "diamond", True),
            (ifn_conv, CORAL, "square", False),
            (ifn_reprog, OCEAN, "circle", False),
        ],
        show_xticks=True,
    )
    # At t=24..48: Reprog is y=50.0..48.6 (SD bot 51.8), Conv is y=62.7..65.1 (SD top 61.5).
    cv.text(45.5, 55.8, "Sustained", font_pt=7.2, fill=OCEAN, anchor="end", bold=True)
    cv.text(45.5, 60.8, "Exhausted", font_pt=7.2, fill=CORAL, anchor="end")
    cv.text(13.8, 49.0, "Illustrative", font_pt=7.2, fill=SUB_GRAY, anchor="start")

    cv.text(0.5 * (ax_x0 + ax_x1), 78.8, "Co-culture time (h)", font_pt=7.4, fill=INK, anchor="middle", bold=True)

    cv.save()


def main() -> None:
    build_synapse_svg()
    build_tme_svg()
    build_kinetics_svg()
    print(f"Generated 3 polished pure-vector SVGs in {OUT_DIR}")


if __name__ == "__main__":
    main()
