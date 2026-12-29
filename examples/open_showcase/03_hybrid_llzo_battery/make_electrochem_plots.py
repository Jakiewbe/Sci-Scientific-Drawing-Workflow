"""Generate publication-grade physical-mm vector SVG for Panel c (Nyquist EIS + CCD step cycling).

Output: electrochem_plots.svg beside this script.
Dimensions: 59 mm x 82 mm (167.244 pt x 232.441 pt), Arial >= 7.1 pt, CVD-safe palette.
"""
from __future__ import annotations

import math
from pathlib import Path
from xml.etree import ElementTree as ET

OUT_PATH = Path(__file__).resolve().parent / "electrochem_plots.svg"

# Physical dimensions: 58.4 mm x 79.6 mm -> 1 user unit == 1 pt (exact 1:1 scale in Col 2!)
PT_PER_MM = 72.0 / 25.4
W_MM, H_MM = 58.4, 79.6
W_PT = W_MM * PT_PER_MM
H_PT = H_MM * PT_PER_MM

# CVD-safe palette + pure neutral grays (zero blue-slate CVD collision with #166785!)
C_INK = "#192E43"
C_MUTED = "#595959"
C_GRID = "#E5E5E5"
C_TEAL = "#166785"
C_TERRA = "#C24D2C"
C_BAND = "#F5F5F5"
C_ZERO = "#969696"


def sub(parent, tag, **attrs):
    el = ET.SubElement(parent, tag, {k.replace("_", "-"): str(v) for k, v in attrs.items()})
    return el


def add_rich_text(parent, x, y, parts, *, size=7.4, fill=C_INK, anchor="start", bold=False, transform=None):
    attrs = {
        "x": f"{x:.2f}",
        "y": f"{y:.2f}",
        "font-family": "Arial",
        "font-size": f"{size:.2f}",
        "fill": fill,
        "text-anchor": anchor,
    }
    if bold:
        attrs["font-weight"] = "bold"
    if transform:
        attrs["transform"] = transform
    t = ET.SubElement(parent, "text", attrs)
    if not any(not isinstance(part, str) for part in parts):
        t.text = "".join(parts)
        return t
    sub_dy = round(size * 0.25, 2)
    super_dy = round(-size * 0.34, 2)
    script_size = f"{size * 0.72:.2f}"
    cur_dy = 0.0
    for part in parts:
        if isinstance(part, str):
            target_dy = 0.0
            sp_attrs: dict[str, str] = {}
            delta_dy = round(target_dy - cur_dy, 2)
            if abs(delta_dy) > 1e-6:
                sp_attrs["dy"] = f"{delta_dy:.2f}"
            sp = ET.SubElement(t, "tspan", sp_attrs)
            sp.text = part
            cur_dy = target_dy
        else:
            text_val, shift = part
            target_dy = sub_dy if shift == "sub" else super_dy
            delta_dy = round(target_dy - cur_dy, 2)
            sp_attrs = {
                "font-size": script_size,
            }
            if abs(delta_dy) > 1e-6:
                sp_attrs["dy"] = f"{delta_dy:.2f}"
            sp = ET.SubElement(t, "tspan", sp_attrs)
            sp.text = text_val
            cur_dy = target_dy
    return t


def _indent_svg_preserve_text(elem: ET.Element, level: int = 0, space: str = "  ") -> None:
    """Pretty-print SVG hierarchy without introducing whitespace between <text>/<tspan> siblings."""
    if elem.tag == "text" or len(elem) == 0:
        return
    pad = "\n" + space * (level + 1)
    end_pad = "\n" + space * level
    if not elem.text or not elem.text.strip():
        elem.text = pad
    for idx, child in enumerate(elem):
        _indent_svg_preserve_text(child, level + 1, space)
        child.tail = pad if idx < len(elem) - 1 else end_pad


def zarc_impedance(rb: float, r_int: float, alpha: float, freqs: list[float], tau: float, warburg: float = 0.0):
    pts = []
    for f in freqs:
        w = 2.0 * math.pi * f
        jw_tau = complex(0.0, w * tau) ** alpha
        z = rb + r_int / (1.0 + jw_tau)
        if warburg > 0.0:
            z += warburg / (complex(0.0, w) ** 0.5)
        pts.append((z.real, -z.imag))
    return pts


def build_svg():
    svg = ET.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "width": f"{W_MM:.2f}mm",
            "height": f"{H_MM:.2f}mm",
            "viewBox": f"0 0 {W_PT:.3f} {H_PT:.3f}",
        },
    )

    # Subtle clean white plot background (transparent-safe for overlay composition)
    # -----------------------------------------------------------------------
    # TOP SUBPLOT: Nyquist EIS (true 1:1 aspect ratio: 600 vs 300 Ohm cm2)
    # -----------------------------------------------------------------------
    g_eis = sub(svg, "g", id="nyquist_eis")
    px0, py0 = 33.0, 18.5
    pw, ph = 124.0, 62.0  # 2:1 box for 600:300 data -> exact 1:1 circular semicircle, 600 tick unclipped!

    def ex(val):
        return px0 + (val / 600.0) * pw

    def ey(val):
        return py0 + ph - (val / 300.0) * ph

    # Subplot header
    add_rich_text(g_eis, px0, 10.5, ["Nyquist EIS (illustrative)"], size=7.8, fill=C_INK, bold=True)

    # Light gridlines
    for gx in (200, 400, 600):
        sub(g_eis, "line", x1=f"{ex(gx):.2f}", y1=f"{py0:.2f}", x2=f"{ex(gx):.2f}", y2=f"{py0+ph:.2f}",
            stroke=C_GRID, stroke_width="0.48", stroke_dasharray="2.0,1.6")
    for gy in (100, 200, 300):
        sub(g_eis, "line", x1=f"{px0:.2f}", y1=f"{ey(gy):.2f}", x2=f"{px0+pw:.2f}", y2=f"{ey(gy):.2f}",
            stroke=C_GRID, stroke_width="0.48", stroke_dasharray="2.0,1.6")

    # Axes spines (left + bottom)
    sub(g_eis, "line", x1=f"{px0:.2f}", y1=f"{py0:.2f}", x2=f"{px0:.2f}", y2=f"{py0+ph:.2f}",
        stroke=C_INK, stroke_width="0.80")
    sub(g_eis, "line", x1=f"{px0:.2f}", y1=f"{py0+ph:.2f}", x2=f"{px0+pw:.2f}", y2=f"{py0+ph:.2f}",
        stroke=C_INK, stroke_width="0.80")

    # Ticks & tick labels
    for gx in (0, 200, 400, 600):
        x = ex(gx)
        sub(g_eis, "line", x1=f"{x:.2f}", y1=f"{py0+ph:.2f}", x2=f"{x:.2f}", y2=f"{py0+ph+2.4:.2f}",
            stroke=C_INK, stroke_width="0.70")
        add_rich_text(g_eis, x, py0 + ph + 9.6, [str(gx)], size=7.2, fill=C_INK, anchor="middle")
    for gy in (0, 100, 200, 300):
        y = ey(gy)
        sub(g_eis, "line", x1=f"{px0-2.4:.2f}", y1=f"{y:.2f}", x2=f"{px0:.2f}", y2=f"{y:.2f}",
            stroke=C_INK, stroke_width="0.70")
        add_rich_text(g_eis, px0 - 4.2, y + 2.5, [str(gy)], size=7.2, fill=C_INK, anchor="end")

    # Axis titles
    add_rich_text(g_eis, px0 + pw * 0.5, py0 + ph + 19.2, ["Z\u2032 (Ω cm", ("2", "super"), ")"], size=7.5, fill=C_INK, anchor="middle")
    yc_eis = py0 + ph * 0.5
    add_rich_text(
        g_eis, 10.5, yc_eis, ["\u2212Z\u2033 (Ω cm", ("2", "super"), ")"],
        size=7.5, fill=C_INK, anchor="middle",
        transform=f"rotate(-90 10.50 {yc_eis:.2f})",
    )

    # Bare LLZO EIS curve (Rb=28, Rint=480 Ohm cm2, depressed arc + gentle tail)
    freqs_bare = [10 ** (6.0 - 5.4 * i / 36.0) for i in range(37)]
    pts_bare = zarc_impedance(rb=28.0, r_int=482.0, alpha=0.88, freqs=freqs_bare, tau=1.2e-4, warburg=105.0)
    pts_bare = [(x, y) for x, y in pts_bare if x <= 585.0 and y <= 290.0]

    # Soft translucent fill under bare arc for immediate visual mass contrast
    poly_bare_pts = [(ex(pts_bare[0][0]), ey(0.0))] + [(ex(x), ey(y)) for x, y in pts_bare] + [(ex(pts_bare[-1][0]), ey(0.0))]
    sub(
        g_eis, "polygon",
        points=" ".join(f"{x:.2f},{y:.2f}" for x, y in poly_bare_pts),
        fill=C_TERRA, fill_opacity="0.09", stroke="none",
    )
    sub(
        g_eis, "polyline",
        points=" ".join(f"{ex(x):.2f},{ey(y):.2f}" for x, y in pts_bare),
        fill="none", stroke=C_TERRA, stroke_width="1.35", stroke_linejoin="round",
    )
    for idx in range(0, len(pts_bare), 3):
        x, y = pts_bare[idx]
        sub(g_eis, "circle", cx=f"{ex(x):.2f}", cy=f"{ey(y):.2f}", r="1.85",
            fill="#FFFFFF", stroke=C_TERRA, stroke_width="0.90")

    # Engineered LLZO EIS curve (Rb=28, Rint=14 Ohm cm2, tiny crisp low-impedance arc!)
    freqs_eng = [10 ** (6.0 - 5.0 * i / 24.0) for i in range(25)]
    pts_eng = zarc_impedance(rb=28.0, r_int=16.0, alpha=0.90, freqs=freqs_eng, tau=4.5e-5, warburg=12.0)
    pts_eng = [(x, y) for x, y in pts_eng if x <= 90.0 and y <= 60.0]
    sub(
        g_eis, "polyline",
        points=" ".join(f"{ex(x):.2f},{ey(y):.2f}" for x, y in pts_eng),
        fill="none", stroke=C_TEAL, stroke_width="1.55", stroke_linejoin="round",
    )
    for idx in (0, 6, 12, 18, len(pts_eng) - 1):
        x, y = pts_eng[idx]
        sub(g_eis, "circle", cx=f"{ex(x):.2f}", cy=f"{ey(y):.2f}", r="1.65",
            fill=C_TEAL, stroke="#FFFFFF", stroke_width="0.45")

    # Direct clean labels (zero legend clutter, high contrast)
    add_rich_text(g_eis, ex(300), ey(256), ["Bare LLZO"], size=7.5, fill=C_TERRA, anchor="middle", bold=True)
    add_rich_text(g_eis, ex(300), ey(216), ["R", ("int", "sub"), " ≈ 480 Ω cm", ("2", "super")], size=7.2, fill=C_TERRA, anchor="middle")

    # Leader pointer to tiny Engineered LLZO arc
    tx, ty = ex(42), ey(16)
    ax, ay = ex(148), ey(98)
    sub(g_eis, "polyline", points=f"{tx+1.5:.2f},{ty-1.5:.2f} {ax-3.0:.2f},{ay+1.5:.2f} {ax+2.0:.2f},{ay+1.5:.2f}",
        fill="none", stroke=C_TEAL, stroke_width="0.80")
    sub(g_eis, "circle", cx=f"{tx+1.2:.2f}", cy=f"{ty-1.2:.2f}", r="1.4", fill=C_TEAL, stroke="none")
    add_rich_text(g_eis, ax + 5.0, ay - 0.5, ["Engineered"], size=7.5, fill=C_TEAL, anchor="start", bold=True)
    add_rich_text(g_eis, ax + 5.0, ay + 9.2, ["R", ("int", "sub"), " ≈ 14 Ω cm", ("2", "super")], size=7.2, fill=C_TEAL, anchor="start")

    # -----------------------------------------------------------------------
    # BOTTOM SUBPLOT: Critical Current Density (CCD) Step-Cycling Profile
    # -----------------------------------------------------------------------
    g_ccd = sub(svg, "g", id="ccd_cycling")
    cx0, cy0 = 33.0, 125.0
    cw, ch = 128.0, 72.0

    t_max = 14.0
    v_min, v_max = -0.26, 0.28

    def cx(t):
        return cx0 + (t / t_max) * cw

    def cy(v):
        return cy0 + ch - ((v - v_min) / (v_max - v_min)) * ch

    # Subplot header
    add_rich_text(g_ccd, cx0, 117.5, ["CCD step cycling (illustrative)"], size=7.8, fill=C_INK, bold=True)

    # Subtle alternating step background bands (7 steps of 2 h each)
    steps_j = [0.2, 0.6, 1.0, 1.4, 1.8, 2.2, 2.4]
    for s_idx in range(len(steps_j)):
        if s_idx % 2 == 1:
            x_a, x_b = cx(s_idx * 2.0), cx((s_idx + 1) * 2.0)
            sub(g_ccd, "rect", x=f"{x_a:.2f}", y=f"{cy0:.2f}", width=f"{x_b-x_a:.2f}", height=f"{ch:.2f}",
                fill=C_BAND, stroke="none")

    # Horizontal gridlines + 0 V reference line
    for gv in (-0.2, 0.0, 0.2):
        y = cy(gv)
        is_zero = abs(gv) < 1e-6
        sub(
            g_ccd, "line",
            x1=f"{cx0:.2f}", y1=f"{y:.2f}", x2=f"{cx0+cw:.2f}", y2=f"{y:.2f}",
            stroke=C_ZERO if is_zero else C_GRID,
            stroke_width="0.60" if is_zero else "0.48",
            stroke_dasharray="none" if is_zero else "2.0,1.6",
        )

    # Axes spines (left + bottom)
    sub(g_ccd, "line", x1=f"{cx0:.2f}", y1=f"{cy0:.2f}", x2=f"{cx0:.2f}", y2=f"{cy0+ch:.2f}",
        stroke=C_INK, stroke_width="0.80")
    sub(g_ccd, "line", x1=f"{cx0:.2f}", y1=f"{cy0+ch:.2f}", x2=f"{cx0+cw:.2f}", y2=f"{cy0+ch:.2f}",
        stroke=C_INK, stroke_width="0.80")

    # Ticks & tick labels
    for gt in (0, 4, 8, 12):
        x = cx(gt)
        sub(g_ccd, "line", x1=f"{x:.2f}", y1=f"{cy0+ch:.2f}", x2=f"{x:.2f}", y2=f"{cy0+ch+2.4:.2f}",
            stroke=C_INK, stroke_width="0.70")
        add_rich_text(g_ccd, x, cy0 + ch + 9.6, [str(gt)], size=7.2, fill=C_INK, anchor="middle")
    for gv, lbl in ((-0.2, "\u22120.2"), (0.0, "0"), (0.2, "0.2")):
        y = cy(gv)
        sub(g_ccd, "line", x1=f"{cx0-2.4:.2f}", y1=f"{y:.2f}", x2=f"{cx0:.2f}", y2=f"{y:.2f}",
            stroke=C_INK, stroke_width="0.70")
        add_rich_text(g_ccd, cx0 - 4.2, y + 2.5, [lbl], size=7.2, fill=C_INK, anchor="end")

    # Axis titles
    add_rich_text(g_ccd, cx0 + cw * 0.5, cy0 + ch + 19.2, ["Time (h)"], size=7.5, fill=C_INK, anchor="middle")
    yc_ccd = cy0 + ch * 0.5
    add_rich_text(
        g_ccd, 10.5, yc_ccd, ["Voltage (V)"],
        size=7.5, fill=C_INK, anchor="middle",
        transform=f"rotate(-90 10.50 {yc_ccd:.2f})",
    )

    # Generate Engineered LLZO symmetric square-wave cycling waveform (0 -> 14 h, stable to 2.4 mA cm-2)
    eng_pts = [(0.0, 0.0)]
    for s_idx, j_val in enumerate(steps_j):
        t0 = s_idx * 2.0
        amp = 0.056 * j_val  # ~11 mV @ 0.2 -> 134 mV @ 2.4 mA cm-2
        # 2 full charge/discharge cycles per 2 h step (0.5 h half-cycle)
        for c_idx in range(2):
            tc = t0 + c_idx * 1.0
            # Positive plating half-cycle
            eng_pts.append((tc + 0.03, amp * 0.96))
            eng_pts.append((tc + 0.25, amp))
            eng_pts.append((tc + 0.47, amp * 1.02))
            # Negative stripping half-cycle
            eng_pts.append((tc + 0.53, -amp * 0.96))
            eng_pts.append((tc + 0.75, -amp))
            eng_pts.append((tc + 0.97, -amp * 1.02))
    eng_pts.append((14.0, 0.0))

    sub(
        g_ccd, "polyline",
        points=" ".join(f"{cx(t):.2f},{cy(v):.2f}" for t, v in eng_pts),
        fill="none", stroke=C_TEAL, stroke_width="1.05", stroke_linejoin="round",
    )

    # Generate Bare LLZO waveform: high overpotential @ 0.2, polarization spike & short-circuit @ 0.6 mA cm-2!
    bare_pts = [
        (0.0, 0.0),
        # Step 1: 0.2 mA cm-2 (0..2 h) - high overpotential with slight void polarization drift
        (0.04, 0.095), (0.28, 0.104), (0.47, 0.114),
        (0.53, -0.098), (0.78, -0.108), (0.97, -0.120),
        (1.03, 0.108), (1.28, 0.120), (1.47, 0.132),
        (1.53, -0.112), (1.78, -0.124), (1.97, -0.138),
        # Step 2: 0.6 mA cm-2 (2..3.05 h) - sharp polarization spike then abrupt internal short to ~0 V!
        (2.04, 0.185), (2.26, 0.215), (2.46, 0.238),
        (2.54, -0.195), (2.78, -0.228), (2.94, -0.236),
        # Dendrite penetrates! Instantaneous collapse to ~0 V (short circuit)
        (3.02, -0.012), (3.12, 0.008), (3.35, -0.005), (3.65, 0.006), (4.05, -0.004), (4.55, 0.004),
    ]
    sub(
        g_ccd, "polyline",
        points=" ".join(f"{cx(t):.2f},{cy(v):.2f}" for t, v in bare_pts),
        fill="none", stroke=C_TERRA, stroke_width="1.25", stroke_linejoin="round",
    )

    # Crisp short-circuit highlight marker at t=3.02 h
    sx, sy = cx(3.02), cy(-0.012)
    sub(g_ccd, "circle", cx=f"{sx:.2f}", cy=f"{sy:.2f}", r="2.6", fill="none", stroke=C_TERRA, stroke_width="0.95")
    sub(g_ccd, "line", x1=f"{sx-1.7:.2f}", y1=f"{sy-1.7:.2f}", x2=f"{sx+1.7:.2f}", y2=f"{sy+1.7:.2f}",
        stroke=C_TERRA, stroke_width="0.90")
    sub(g_ccd, "line", x1=f"{sx-1.7:.2f}", y1=f"{sy+1.7:.2f}", x2=f"{sx+1.7:.2f}", y2=f"{sy-1.7:.2f}",
        stroke=C_TERRA, stroke_width="0.90")

    # Clean non-overlapping callouts inside CCD plot
    sc_ax, sc_ay = cx(3.3), cy(0.232)
    sub(g_ccd, "polyline", points=f"{cx(2.50):.2f},{cy(0.238):.2f} {sc_ax-2.0:.2f},{sc_ay+1.2:.2f}",
        fill="none", stroke=C_TERRA, stroke_width="0.72")
    add_rich_text(
        g_ccd, sc_ax + 1.0, sc_ay + 2.0,
        ["Short @ 0.6 mA cm", ("\u22122", "super")],
        size=7.2, fill=C_TERRA, anchor="start", bold=True,
    )

    add_rich_text(
        g_ccd, cx(13.7), cy(-0.210),
        ["CCD = 2.4 mA cm", ("\u22122", "super")],
        size=7.3, fill=C_TEAL, anchor="end", bold=True,
    )
    add_rich_text(
        g_ccd, cx(13.7), cy(0.145),
        ["0.2 → 2.4 mA cm", ("\u22122", "super")],
        size=7.2, fill=C_MUTED, anchor="end",
    )

    # Write clean UTF-8 SVG
    _indent_svg_preserve_text(svg, space="  ")
    OUT_PATH.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(svg, encoding="unicode") + "\n",
        encoding="utf-8",
    )
    print(f"[Plots] Wrote {OUT_PATH} ({OUT_PATH.stat().st_size} bytes)", flush=True)


if __name__ == "__main__":
    build_svg()
