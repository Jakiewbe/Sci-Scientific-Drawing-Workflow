"""Generate clean, journal-grade vector SVG data plots for diverse disciplines.

All plots emit pure, audit-clean SVG with native Arial text (no outlined paths,
no external links) sized to match their exact panel aspect ratios.
"""
from __future__ import annotations

import math
from pathlib import Path
from xml.etree import ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def _el(tag: str, attrib: dict | None = None, text: str | None = None) -> ET.Element:
    e = ET.Element(f"{{{SVG_NS}}}{tag}", {k: str(v) for k, v in (attrib or {}).items()})
    if text is not None:
        e.text = text
    return e


def _smooth_path(pts: list[tuple[float, float]]) -> str:
    if len(pts) < 2:
        return ""
    segs = [f"M {pts[0][0]:.2f} {pts[0][1]:.2f}"]
    n = len(pts)
    for i in range(n - 1):
        p0 = pts[max(0, i - 1)]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[min(n - 1, i + 2)]
        c1x = p1[0] + (p2[0] - p0[0]) / 6.0
        c1y = p1[1] + (p2[1] - p0[1]) / 6.0
        c2x = p2[0] - (p3[0] - p1[0]) / 6.0
        c2y = p2[1] - (p3[1] - p1[1]) / 6.0
        segs.append(f"C {c1x:.2f} {c1y:.2f} {c2x:.2f} {c2y:.2f} {p2[0]:.2f} {p2[1]:.2f}")
    return " ".join(segs)


def _axes(root: ET.Element, x0: float, y0: float, x1: float, y1: float) -> None:
    root.append(_el("line", {"x1": x0, "y1": y1, "x2": x1, "y2": y1, "stroke": "#334155", "stroke-width": 1.1}))
    root.append(_el("line", {"x1": x0, "y1": y0, "x2": x0, "y2": y1, "stroke": "#334155", "stroke-width": 1.1}))


def build_lnp_kinetics(out_path: Path) -> None:
    """04 biomedical: wide S-curve delivery & intracellular expression kinetics."""
    W, H = 520.0, 128.0
    x0, y0, x1, y1 = 54.0, 14.0, 502.0, 94.0
    root = _el("svg", {"viewBox": f"0 0 {W:g} {H:g}", "width": f"{W:g}px", "height": f"{H:g}px"})

    # Pad x-axis to [-2, 49] so origin marker at 0 h is never clipped by the y-axis line.
    def px(t: float) -> float:
        return x0 + ((t + 2.0) / 51.0) * (x1 - x0)

    def py(v: float) -> float:
        return y1 - (v / 105.0) * (y1 - y0)

    for gv in (0, 25, 50, 75, 100):
        yy = py(gv)
        if gv > 0:
            root.append(_el("line", {"x1": x0, "y1": f"{yy:.2f}", "x2": x1, "y2": f"{yy:.2f}",
                                     "stroke": "#E2E8F0", "stroke-width": 0.7, "stroke-dasharray": "3 3"}))
        root.append(_el("line", {"x1": x0 - 3.0, "y1": f"{yy:.2f}", "x2": x0, "y2": f"{yy:.2f}",
                                 "stroke": "#334155", "stroke-width": 0.9}))
        root.append(_el("text", {"x": f"{x0 - 6:.1f}", "y": f"{yy + 3:.1f}", "text-anchor": "end",
                                 "font-family": "Arial", "font-size": 8.2, "fill": "#475569"}, str(gv)))

    ticks = [0, 6, 12, 24, 36, 48]
    for t in ticks:
        xx = px(t)
        root.append(_el("line", {"x1": f"{xx:.2f}", "y1": y1, "x2": f"{xx:.2f}", "y2": y1 + 3.5,
                                 "stroke": "#334155", "stroke-width": 0.9}))
        root.append(_el("text", {"x": f"{xx:.1f}", "y": f"{y1 + 13:.1f}", "text-anchor": "middle",
                                 "font-family": "Arial", "font-size": 8.2, "fill": "#334155"}, f"{t}"))

    # Lag phase 0-6 h -> endosomal escape onset at 6 h -> rapid rise 6-24 h -> plateau
    lnp_map = {0: 2.0, 3: 3.0, 6: 9.0, 12: 44.0, 18: 74.0, 24: 87.0, 36: 93.0, 48: 95.0}
    bare_map = {0: 2.0, 3: 2.5, 6: 3.5, 12: 6.5, 18: 9.0, 24: 10.5, 36: 11.0, 48: 10.0}
    ts = sorted(lnp_map)
    lnp_hi = [min(102.0, lnp_map[t] + 5.0) for t in ts]
    lnp_lo = [max(0.0, lnp_map[t] - 5.0) for t in ts]

    band_pts = [(px(t), py(v)) for t, v in zip(ts, lnp_hi)] + [(px(t), py(v)) for t, v in zip(reversed(ts), reversed(lnp_lo))]
    band_d = "M " + " L ".join(f"{x:.2f} {y:.2f}" for x, y in band_pts) + " Z"
    root.append(_el("path", {"d": band_d, "fill": "#C84B7A", "fill-opacity": "0.14", "stroke": "none"}))

    lnp_pts = [(px(t), py(lnp_map[t])) for t in ts]
    bare_pts = [(px(t), py(bare_map[t])) for t in ts]
    root.append(_el("path", {"d": _smooth_path(bare_pts), "fill": "none", "stroke": "#64748B",
                             "stroke-width": 1.6, "stroke-dasharray": "5 3"}))
    root.append(_el("path", {"d": _smooth_path(lnp_pts), "fill": "none", "stroke": "#C84B7A", "stroke-width": 2.2}))

    # Data markers placed strictly at labeled x-axis tick hours
    for t in ticks:
        root.append(_el("circle", {"cx": f"{px(t):.2f}", "cy": f"{py(lnp_map[t]):.2f}", "r": 2.8,
                                   "fill": "#C84B7A", "stroke": "#FFFFFF", "stroke-width": 0.9}))
        root.append(_el("circle", {"cx": f"{px(t):.2f}", "cy": f"{py(bare_map[t]):.2f}", "r": 2.3,
                                   "fill": "#FFFFFF", "stroke": "#64748B", "stroke-width": 1.2}))

    # Endosomal escape onset aligned cleanly with curve inflection at 6 h
    ex = px(6)
    root.append(_el("line", {"x1": f"{ex:.2f}", "y1": y0 + 2, "x2": f"{ex:.2f}", "y2": y1,
                             "stroke": "#C84B7A", "stroke-width": 0.85, "stroke-dasharray": "2.5 2.5", "opacity": "0.6"}))
    root.append(_el("text", {"x": f"{ex + 5:.1f}", "y": f"{y0 + 13:.1f}", "font-family": "Arial",
                             "font-size": 8.0, "fill": "#9D325B"}, "Endosomal escape onset (6 h)"))

    # Legend centered in open middle-right whitespace (y ~ 35-55%, far from 95% curve)
    lx = 342.0
    root.append(_el("line", {"x1": lx, "y1": f"{py(50):.1f}", "x2": lx + 18, "y2": f"{py(50):.1f}", "stroke": "#C84B7A", "stroke-width": 2.2}))
    root.append(_el("text", {"x": lx + 23, "y": f"{py(50) + 3:.1f}", "font-family": "Arial", "font-size": 8.4, "font-weight": "bold", "fill": "#1E293B"}, "Targeted LNP"))
    root.append(_el("line", {"x1": lx, "y1": f"{py(34):.1f}", "x2": lx + 18, "y2": f"{py(34):.1f}", "stroke": "#64748B", "stroke-width": 1.6, "stroke-dasharray": "4 2.5"}))
    root.append(_el("text", {"x": lx + 23, "y": f"{py(34) + 3:.1f}", "font-family": "Arial", "font-size": 8.4, "fill": "#475569"}, "Bare mRNA control"))

    _axes(root, x0, y0, x1, y1)
    root.append(_el("text", {"x": f"{(x0 + x1) * 0.5:.1f}", "y": f"{H - 6:.1f}", "text-anchor": "middle",
                             "font-family": "Arial", "font-size": 8.6, "fill": "#334155"},
                    "Incubation time (h)"))
    root.append(_el("text", {"x": 14, "y": f"{(y0 + y1) * 0.5:.1f}", "text-anchor": "middle",
                             "transform": f"rotate(-90 14 {(y0 + y1) * 0.5:.1f})",
                             "font-family": "Arial", "font-size": 8.8, "fill": "#334155"},
                    "Expression (%)"))
    out_path.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")


def build_membrane_bars(out_path: Path) -> None:
    """05 environmental: Science-style grouped rejection bar chart with clean headroom."""
    W, H = 264.0, 142.0
    x0, y0, x1, y1 = 42.0, 22.0, 250.0, 110.0
    root = _el("svg", {"viewBox": f"0 0 {W:g} {H:g}", "width": f"{W:g}px", "height": f"{H:g}px"})

    # y-axis headroom up to 120 so 97% label sits cleanly above 100 gridline & below legend
    def py(v: float) -> float:
        return y1 - (v / 118.0) * (y1 - y0)

    for gv in (0, 25, 50, 75, 100):
        yy = py(gv)
        if gv > 0:
            root.append(_el("line", {"x1": x0, "y1": f"{yy:.2f}", "x2": x1, "y2": f"{yy:.2f}",
                                     "stroke": "#E2E8F0", "stroke-width": 0.7}))
        root.append(_el("line", {"x1": x0 - 3.0, "y1": f"{yy:.2f}", "x2": x0, "y2": f"{yy:.2f}",
                                 "stroke": "#334155", "stroke-width": 0.9}))
        root.append(_el("text", {"x": f"{x0 - 5:.1f}", "y": f"{yy + 3:.1f}", "text-anchor": "end",
                                 "font-family": "Arial", "font-size": 8.0, "fill": "#475569"}, str(gv)))

    groups = [
        ("NaCl", 28, 16),
        ("MgSO₄", 89, 54),
        ("Dye", 97, 72),
        ("PFAS", 95, 63),
    ]
    slot_w = (x1 - x0) / len(groups)
    bw = 14.0
    for idx, (label, v_nf, v_ctrl) in enumerate(groups):
        cx = x0 + (idx + 0.5) * slot_w
        h1 = y1 - py(v_nf)
        root.append(_el("rect", {"x": f"{cx - bw - 1.2:.2f}", "y": f"{py(v_nf):.2f}", "width": bw, "height": f"{h1:.2f}",
                                 "rx": 1.6, "fill": "#2B8AB8"}))
        root.append(_el("text", {"x": f"{cx - bw * 0.5 - 1.2:.1f}", "y": f"{py(v_nf) - 3.2:.1f}", "text-anchor": "middle",
                                 "font-family": "Arial", "font-size": 7.4, "font-weight": "bold", "fill": "#1E5F82"}, f"{v_nf}%"))
        h2 = y1 - py(v_ctrl)
        root.append(_el("rect", {"x": f"{cx + 1.2:.2f}", "y": f"{py(v_ctrl):.2f}", "width": bw, "height": f"{h2:.2f}",
                                 "rx": 1.6, "fill": "#94A3B8"}))
        root.append(_el("text", {"x": f"{cx + bw * 0.5 + 1.2:.1f}", "y": f"{py(v_ctrl) - 3.2:.1f}", "text-anchor": "middle",
                                 "font-family": "Arial", "font-size": 7.3, "fill": "#475569"}, f"{v_ctrl}%"))
        root.append(_el("line", {"x1": f"{cx:.2f}", "y1": y1, "x2": f"{cx:.2f}", "y2": y1 + 3.0,
                                 "stroke": "#334155", "stroke-width": 0.9}))
        root.append(_el("text", {"x": f"{cx:.1f}", "y": f"{y1 + 12.5:.1f}", "text-anchor": "middle",
                                 "font-family": "Arial", "font-size": 8.2, "fill": "#1E293B"}, label))

    # Top inline legend well above bar labels
    root.append(_el("rect", {"x": 54, "y": 5, "width": 9, "height": 7, "rx": 1.2, "fill": "#2B8AB8"}))
    root.append(_el("text", {"x": 67, "y": 11.5, "font-family": "Arial", "font-size": 7.9, "font-weight": "bold", "fill": "#1E293B"}, "Porous NF"))
    root.append(_el("rect", {"x": 134, "y": 5, "width": 9, "height": 7, "rx": 1.2, "fill": "#94A3B8"}))
    root.append(_el("text", {"x": 147, "y": 11.5, "font-family": "Arial", "font-size": 7.9, "fill": "#475569"}, "Dense control"))

    _axes(root, x0, y0, x1, y1)
    root.append(_el("text", {"x": f"{(x0 + x1) * 0.5:.1f}", "y": f"{H - 4:.1f}", "text-anchor": "middle",
                             "font-family": "Arial", "font-size": 8.2, "fill": "#334155"},
                    "Solute class"))
    root.append(_el("text", {"x": 13, "y": f"{(y0 + y1) * 0.5:.1f}", "text-anchor": "middle",
                             "transform": f"rotate(-90 13 {(y0 + y1) * 0.5:.1f})",
                             "font-family": "Arial", "font-size": 8.4, "fill": "#334155"},
                    "Rejection (%)"))
    out_path.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")


def build_sensor_response(out_path: Path) -> None:
    """08 MEMS sensor: wide dynamic gas pulse response-recovery transient matching Panel b."""
    W, H = 560.0, 138.0
    x0, y0, x1, y1 = 50.0, 32.0, 542.0, 102.0
    root = _el("svg", {"viewBox": f"0 0 {W:g} {H:g}", "width": f"{W:g}px", "height": f"{H:g}px"})

    def px(t: float) -> float:
        return x0 + (t / 300.0) * (x1 - x0)

    def py(v: float) -> float:
        return y1 - (v / 60.0) * (y1 - y0)

    pulses = [(35, 75, "1 ppm", 14.0, 4.5), (125, 165, "5 ppm", 31.0, 10.0), (215, 255, "20 ppm", 52.0, 16.5)]
    for t_on, t_off, lbl, _, _ in pulses:
        root.append(_el("rect", {"x": f"{px(t_on):.2f}", "y": y0, "width": f"{px(t_off) - px(t_on):.2f}",
                                 "height": f"{y1 - y0:.2f}", "fill": "#F59E0B", "fill-opacity": "0.10"}))
        root.append(_el("text", {"x": f"{(px(t_on) + px(t_off)) * 0.5:.1f}", "y": f"{y0 - 4:.1f}",
                                 "text-anchor": "middle", "font-family": "Arial", "font-size": 8.2,
                                 "font-weight": "bold", "fill": "#9A5B13"}, lbl))

    for gv in (0, 20, 40, 60):
        yy = py(gv)
        if gv > 0:
            root.append(_el("line", {"x1": x0, "y1": f"{yy:.2f}", "x2": x1, "y2": f"{yy:.2f}",
                                     "stroke": "#E2E8F0", "stroke-width": 0.7, "stroke-dasharray": "3 3"}))
        root.append(_el("line", {"x1": x0 - 3.0, "y1": f"{yy:.2f}", "x2": x0, "y2": f"{yy:.2f}",
                                 "stroke": "#334155", "stroke-width": 0.9}))
        root.append(_el("text", {"x": f"{x0 - 6:.1f}", "y": f"{yy + 3:.1f}", "text-anchor": "end",
                                 "font-family": "Arial", "font-size": 8.4, "fill": "#475569"}, str(gv)))

    for t in (0, 60, 120, 180, 240, 300):
        xx = px(t)
        root.append(_el("line", {"x1": f"{xx:.2f}", "y1": y1, "x2": f"{xx:.2f}", "y2": y1 + 3.5,
                                 "stroke": "#334155", "stroke-width": 0.9}))
        root.append(_el("text", {"x": f"{xx:.1f}", "y": f"{y1 + 13:.1f}", "text-anchor": "middle",
                                 "font-family": "Arial", "font-size": 8.4, "fill": "#334155"}, str(t)))

    def synth_trace(is_rod: bool) -> list[tuple[float, float]]:
        pts = []
        v = 0.0
        dt = 2.5
        t = 0.0
        while t <= 300.0 + 1e-6:
            target = 0.0
            for t_on, t_off, _, a_rod, a_cube in pulses:
                if t_on <= t <= t_off:
                    target = a_rod if is_rod else a_cube
                    break
            tau = (7.5 if target > v else 11.5) if is_rod else (14.0 if target > v else 18.0)
            v += (target - v) * (1.0 - math.exp(-dt / tau))
            pts.append((px(t), py(v)))
            t += dt
        return pts

    cube_pts = synth_trace(False)
    rod_pts = synth_trace(True)
    root.append(_el("path", {"d": "M " + " L ".join(f"{x:.2f} {y:.2f}" for x, y in cube_pts),
                             "fill": "none", "stroke": "#64748B", "stroke-width": 1.6, "stroke-dasharray": "5 3"}))
    root.append(_el("path", {"d": "M " + " L ".join(f"{x:.2f} {y:.2f}" for x, y in rod_pts),
                             "fill": "none", "stroke": "#C87828", "stroke-width": 2.2}))

    # Single-row legend cleanly above the plot area (zero overlap with 1 ppm shaded pulse)
    root.append(_el("line", {"x1": x0 + 6, "y1": 10, "x2": x0 + 24, "y2": 10, "stroke": "#C87828", "stroke-width": 2.2}))
    root.append(_el("text", {"x": x0 + 29, "y": 13, "font-family": "Arial", "font-size": 8.4, "font-weight": "bold", "fill": "#1E293B"}, "Nanorod array"))
    root.append(_el("line", {"x1": x0 + 114, "y1": 10, "x2": x0 + 132, "y2": 10, "stroke": "#64748B", "stroke-width": 1.6, "stroke-dasharray": "4 2.5"}))
    root.append(_el("text", {"x": x0 + 137, "y": 13, "font-family": "Arial", "font-size": 8.4, "fill": "#475569"}, "Nanocube control"))

    _axes(root, x0, y0, x1, y1)
    root.append(_el("text", {"x": f"{(x0 + x1) * 0.5:.1f}", "y": f"{H - 8:.1f}", "text-anchor": "middle",
                             "font-family": "Arial", "font-size": 8.6, "fill": "#334155"},
                    "Time (s)"))
    root.append(_el("text", {"x": 14, "y": f"{(y0 + y1) * 0.5:.1f}", "text-anchor": "middle",
                             "transform": f"rotate(-90 14 {(y0 + y1) * 0.5:.1f})",
                             "font-family": "Arial", "font-size": 8.8, "fill": "#334155"},
                    "ΔR / R₀ (%)"))
    out_path.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")


def build_phase36_plot(out_path: Path, title: str, x_label: str, y_label: str,
                       series: list[tuple[str, str, list[float]]]) -> None:
    """Emit a compact, deterministic SVG plot for the Phase 36 mixed figures."""
    W, H = 520.0, 154.0
    x0, y0, x1, y1 = 54.0, 28.0, 502.0, 116.0
    root = _el("svg", {"viewBox": f"0 0 {W:g} {H:g}", "width": f"{W:g}px", "height": f"{H:g}px"})
    max_len = max(len(values) for _, _, values in series)
    ymax = max(max(values) for _, _, values in series) * 1.14 or 1.0
    def px(i: int) -> float:
        return x0 + i / max(1, max_len - 1) * (x1 - x0)
    def py(v: float) -> float:
        return y1 - v / ymax * (y1 - y0)
    for gv in (0.0, ymax * .5, ymax):
        yy = py(gv)
        root.append(_el("line", {"x1": x0, "y1": f"{yy:.2f}", "x2": x1, "y2": f"{yy:.2f}",
                                 "stroke": "#E2E8F0", "stroke-width": 0.7, "stroke-dasharray": "3 3"}))
        root.append(_el("text", {"x": x0 - 6, "y": f"{yy + 3:.1f}", "text-anchor": "end",
                                 "font-family": "Arial", "font-size": 8.2, "fill": "#475569"}, f"{gv:.1f}"))
    for i in range(max_len):
        xx = px(i)
        root.append(_el("line", {"x1": f"{xx:.2f}", "y1": y1, "x2": f"{xx:.2f}", "y2": y1 + 3.5,
                                 "stroke": "#334155", "stroke-width": 0.9}))
        root.append(_el("text", {"x": f"{xx:.1f}", "y": y1 + 14, "text-anchor": "middle",
                                 "font-family": "Arial", "font-size": 8.0, "fill": "#334155"}, str(i + 1)))
    for idx, (label, stroke, values) in enumerate(series):
        pts = [(px(i), py(v)) for i, v in enumerate(values)]
        root.append(_el("path", {"d": _smooth_path(pts), "fill": "none", "stroke": stroke,
                                 "stroke-width": 2.1 if idx == 0 else 1.6,
                                 "stroke-dasharray": "5 3" if idx else "none"}))
        lx = x1 - (len(series) - idx) * 116.0
        root.append(_el("line", {"x1": lx, "y1": 13, "x2": lx + 18, "y2": 13,
                                 "stroke": stroke, "stroke-width": 2.1 if idx == 0 else 1.6,
                                 "stroke-dasharray": "5 3" if idx else "none"}))
        root.append(_el("text", {"x": lx + 23, "y": 16, "font-family": "Arial", "font-size": 8.2,
                                 "font-weight": "bold" if idx == 0 else "normal", "fill": "#334155"}, label))
    _axes(root, x0, y0, x1, y1)
    root.append(_el("text", {"x": (x0 + x1) * .5, "y": H - 7, "text-anchor": "middle",
                             "font-family": "Arial", "font-size": 8.4, "fill": "#334155"}, x_label))
    root.append(_el("text", {"x": 14, "y": (y0 + y1) * .5, "text-anchor": "middle",
                             "transform": f"rotate(-90 14 {(y0 + y1) * .5:.1f})",
                             "font-family": "Arial", "font-size": 8.4, "fill": "#334155"}, y_label))
    root.append(_el("text", {"x": x0, "y": 16, "font-family": "Arial", "font-size": 8.8,
                             "font-weight": "bold", "fill": "#1E293B"}, title))
    out_path.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")


def main() -> None:
    root = Path(__file__).resolve().parent
    build_lnp_kinetics(root / "04_biomedical_lnp_delivery" / "plot_lnp_kinetics.svg")
    build_membrane_bars(root / "05_environmental_membrane" / "plot_membrane_perf.svg")
    build_sensor_response(root / "08_mems_thinfilm_sensor" / "plot_sensor_response.svg")
    phase36 = {
        "09_electrocatalysis_co2rr_gde/plot_co2rr_free_energy.svg": ("CO2RR free energy", "reaction coordinate", "ΔG (eV)", [("CO2RR", "#2B8AB8", [0.1, 0.62, 0.28, 0.05])]),
        "11_nanofluidic_ion_sieving/plot_ion_selectivity.svg": ("Ion selectivity", "ion radius", "rejection (%)", [("2D membrane", "#2B8AB8", [92, 86, 70, 44]), ("control", "#64748B", [68, 62, 55, 48])]),
        "12_flexible_wearable_sensor/plot_wearable_response.svg": ("Pressure response", "cycle", "ΔR/R₀ (%)", [("nanostructured", "#C87828", [3, 14, 8, 18, 10, 21]), ("control", "#64748B", [2, 8, 5, 9, 6, 10])]),
        "13_targeted_nanomedicine_tme/plot_tme_release.svg": ("Tumor release", "time (h)", "released (%)", [("targeted", "#C84B7A", [4, 18, 45, 68, 84]), ("control", "#64748B", [3, 10, 22, 35, 50])]),
        "14_porous_mof_carbon_capture/plot_mof_uptake.svg": ("CO2 uptake", "pressure", "uptake (mmol g⁻¹)", [("MOF", "#3E8790", [0.1, 0.8, 1.6, 2.1, 2.4]), ("reference", "#64748B", [0.1, 0.5, 0.9, 1.2, 1.4])]),
    }
    for rel, (title, xlabel, ylabel, series) in phase36.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        build_phase36_plot(path, title, xlabel, ylabel, series)
    print("[ok] generated 3 polished discipline vector SVG plots")


if __name__ == "__main__":
    main()
