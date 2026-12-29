"""Generate clean, journal-grade vector SVG data plots for diverse disciplines.

All plots emit pure, audit-clean SVG with native Arial text (no outlined paths,
no external links) sized to match their exact panel aspect ratios.
"""
from __future__ import annotations

import math
from pathlib import Path
from xml.etree import ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
ET.register_namespace("", SVG_NS)

_SUB_MAP = {
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4",
    "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
    "₊": "+", "₋": "−",
}
_SUP_MAP = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁺": "+", "⁻": "−",
}


def _el(tag: str, attrib: dict | None = None, text: str | None = None) -> ET.Element:
    e = ET.Element(f"{{{SVG_NS}}}{tag}", {k: str(v) for k, v in (attrib or {}).items()})
    if text is not None:
        e.text = text
    return e


def _fmt_num(val: float) -> str:
    s = f"{round(val, 2):.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _split_script_runs(text: str) -> list[tuple[str, str]]:
    runs: list[tuple[str, str]] = []
    for ch in text:
        if ch in _SUB_MAP:
            mode, out = "sub", _SUB_MAP[ch]
        elif ch in _SUP_MAP:
            mode, out = "super", _SUP_MAP[ch]
        else:
            mode, out = "normal", ch
        if runs and runs[-1][1] == mode:
            runs[-1] = (runs[-1][0] + out, mode)
        else:
            runs.append((out, mode))
    i = 0
    while i < len(runs):
        chunk, _mode = runs[i]
        if chunk.strip() == "" and len(runs) > 1:
            next_ok = i + 1 < len(runs) and runs[i + 1][0].strip() != ""
            prev_ok = i - 1 >= 0 and runs[i - 1][0].strip() != ""
            if next_ok and runs[i + 1][1] == "normal":
                runs[i + 1] = (chunk + runs[i + 1][0], runs[i + 1][1])
                runs.pop(i)
                continue
            if prev_ok and runs[i - 1][1] == "normal":
                runs[i - 1] = (runs[i - 1][0] + chunk, runs[i - 1][1])
                runs.pop(i)
                continue
            if next_ok:
                runs[i + 1] = (chunk + runs[i + 1][0], runs[i + 1][1])
                runs.pop(i)
                continue
            if prev_ok:
                runs[i - 1] = (runs[i - 1][0] + chunk, runs[i - 1][1])
                runs.pop(i)
                continue
        i += 1
    return runs


def _text(attrib: dict, value: object) -> ET.Element:
    """Emit plain <text> or SVG 1.1 <tspan dy font-size data-script> runs with clean baseline reset."""
    raw = str(value)
    runs = _split_script_runs(raw)
    if not any(mode != "normal" for _, mode in runs):
        return _el("text", attrib, raw)
    fs = float(attrib.get("font-size", 9.0))
    script_fs = _fmt_num(fs * 0.72)
    sub_dy = round(fs * 0.25, 2)
    sup_dy = round(-fs * 0.34, 2)
    el = _el("text", attrib)
    cur_dy = 0.0
    for chunk, mode in runs:
        sp_attrib: dict[str, str] = {}
        is_ws_only = chunk.strip() == ""
        if mode == "sub":
            target_dy = sub_dy
            sp_attrib["font-size"] = script_fs
            sp_attrib["data-script"] = "sub"
        elif mode == "super":
            target_dy = sup_dy
            sp_attrib["font-size"] = script_fs
            sp_attrib["data-script"] = "super"
        else:
            target_dy = 0.0
        if not is_ws_only:
            delta = round(target_dy - cur_dy, 2)
            if abs(delta) > 1e-6:
                sp_attrib["dy"] = _fmt_num(delta)
            cur_dy = target_dy
        if is_ws_only or "  " in chunk or chunk != chunk.strip():
            sp_attrib[XML_SPACE] = "preserve"
        el.append(_el("tspan", sp_attrib, chunk))
    return el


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
    root.append(_el("line", {"x1": x0, "y1": y1, "x2": x1, "y2": y1, "stroke": "#383D42", "stroke-width": 1.1}))
    root.append(_el("line", {"x1": x0, "y1": y0, "x2": x0, "y2": y1, "stroke": "#383D42", "stroke-width": 1.1}))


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
                                 "stroke": "#383D42", "stroke-width": 0.9}))
        root.append(_el("text", {"x": f"{x0 - 6:.1f}", "y": f"{yy + 3:.1f}", "text-anchor": "end",
                                 "font-family": "Arial", "font-size": 8.2, "fill": "#4D5258"}, str(gv)))

    ticks = [0, 6, 12, 24, 36, 48]
    for t in ticks:
        xx = px(t)
        root.append(_el("line", {"x1": f"{xx:.2f}", "y1": y1, "x2": f"{xx:.2f}", "y2": y1 + 3.5,
                                 "stroke": "#383D42", "stroke-width": 0.9}))
        root.append(_el("text", {"x": f"{xx:.1f}", "y": f"{y1 + 13:.1f}", "text-anchor": "middle",
                                 "font-family": "Arial", "font-size": 8.2, "fill": "#383D42"}, f"{t}"))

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
    root.append(_el("path", {"d": _smooth_path(bare_pts), "fill": "none", "stroke": "#686C72",
                             "stroke-width": 1.6, "stroke-dasharray": "5 3"}))
    root.append(_el("path", {"d": _smooth_path(lnp_pts), "fill": "none", "stroke": "#C84B7A", "stroke-width": 2.2}))

    # Data markers placed strictly at labeled x-axis tick hours
    for t in ticks:
        root.append(_el("circle", {"cx": f"{px(t):.2f}", "cy": f"{py(lnp_map[t]):.2f}", "r": 2.8,
                                   "fill": "#C84B7A", "stroke": "#FFFFFF", "stroke-width": 0.9}))
        root.append(_el("circle", {"cx": f"{px(t):.2f}", "cy": f"{py(bare_map[t]):.2f}", "r": 2.3,
                                   "fill": "#FFFFFF", "stroke": "#686C72", "stroke-width": 1.2}))

    # Endosomal escape onset aligned cleanly with curve inflection at 6 h
    ex = px(6)
    root.append(_el("line", {"x1": f"{ex:.2f}", "y1": y0 + 2, "x2": f"{ex:.2f}", "y2": y1,
                             "stroke": "#C84B7A", "stroke-width": 0.85, "stroke-dasharray": "2.5 2.5", "opacity": "0.6"}))
    root.append(_el("text", {"x": f"{ex + 5:.1f}", "y": f"{y0 + 13:.1f}", "font-family": "Arial",
                             "font-size": 8.0, "fill": "#9D325B"}, "Endosomal escape onset (6 h)"))

    # Legend centered in open middle-right whitespace (y ~ 35-55%, far from 95% curve)
    lx = 342.0
    root.append(_el("line", {"x1": lx, "y1": f"{py(50):.1f}", "x2": lx + 18, "y2": f"{py(50):.1f}", "stroke": "#C84B7A", "stroke-width": 2.2}))
    root.append(_el("text", {"x": lx + 23, "y": f"{py(50) + 3:.1f}", "font-family": "Arial", "font-size": 8.4, "font-weight": "bold", "fill": "#22262C"}, "Targeted LNP"))
    root.append(_el("line", {"x1": lx, "y1": f"{py(34):.1f}", "x2": lx + 18, "y2": f"{py(34):.1f}", "stroke": "#686C72", "stroke-width": 1.6, "stroke-dasharray": "4 2.5"}))
    root.append(_el("text", {"x": lx + 23, "y": f"{py(34) + 3:.1f}", "font-family": "Arial", "font-size": 8.4, "fill": "#4D5258"}, "Bare mRNA control"))

    _axes(root, x0, y0, x1, y1)
    root.append(_el("text", {"x": f"{(x0 + x1) * 0.5:.1f}", "y": f"{H - 6:.1f}", "text-anchor": "middle",
                             "font-family": "Arial", "font-size": 8.6, "fill": "#383D42"},
                    "Incubation time (h)"))
    root.append(_el("text", {"x": 14, "y": f"{(y0 + y1) * 0.5:.1f}", "text-anchor": "middle",
                             "transform": f"rotate(-90 14 {(y0 + y1) * 0.5:.1f})",
                             "font-family": "Arial", "font-size": 8.8, "fill": "#383D42"},
                    "Expression (%)"))
    out_path.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")


def build_membrane_bars(out_path: Path) -> None:
    """05 environmental: Science-style grouped rejection bar chart with clean headroom."""
    W, H = 264.0, 142.0
    x0, y0, x1, y1 = 42.0, 22.0, 250.0, 108.0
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
                                 "font-family": "Arial", "font-size": 7.9, "font-weight": "bold", "fill": "#1E5F82"}, f"{v_nf}%"))
        h2 = y1 - py(v_ctrl)
        root.append(_el("rect", {"x": f"{cx + 1.2:.2f}", "y": f"{py(v_ctrl):.2f}", "width": bw, "height": f"{h2:.2f}",
                                 "rx": 1.6, "fill": "#94A3B8"}))
        root.append(_el("text", {"x": f"{cx + bw * 0.5 + 1.2:.1f}", "y": f"{py(v_ctrl) - 3.2:.1f}", "text-anchor": "middle",
                                 "font-family": "Arial", "font-size": 7.9, "fill": "#475569"}, f"{v_ctrl}%"))
        root.append(_el("line", {"x1": f"{cx:.2f}", "y1": y1, "x2": f"{cx:.2f}", "y2": y1 + 3.0,
                                 "stroke": "#334155", "stroke-width": 0.9}))
        root.append(_text({"x": f"{cx:.1f}", "y": f"{y1 + 12.5:.1f}", "text-anchor": "middle",
                           "font-family": "Arial", "font-size": 8.2, "fill": "#1E293B"}, label))

    # Top inline legend well above bar labels
    root.append(_el("rect", {"x": 54, "y": 5, "width": 9, "height": 7, "rx": 1.2, "fill": "#2B8AB8"}))
    root.append(_el("text", {"x": 67, "y": 11.5, "font-family": "Arial", "font-size": 7.9, "font-weight": "bold", "fill": "#1E293B"}, "Porous NF"))
    root.append(_el("rect", {"x": 134, "y": 5, "width": 9, "height": 7, "rx": 1.2, "fill": "#94A3B8"}))
    root.append(_el("text", {"x": 147, "y": 11.5, "font-family": "Arial", "font-size": 7.9, "fill": "#475569"}, "Dense control"))

    _axes(root, x0, y0, x1, y1)
    root.append(_el("text", {"x": f"{(x0 + x1) * 0.5:.1f}", "y": f"{H - 5.5:.1f}", "text-anchor": "middle",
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
    root.append(_text({"x": 14, "y": f"{(y0 + y1) * 0.5:.1f}", "text-anchor": "middle",
                       "transform": f"rotate(-90 14 {(y0 + y1) * 0.5:.1f})",
                       "font-family": "Arial", "font-size": 8.8, "fill": "#334155"},
                      "ΔR / R₀ (%)"))
    out_path.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")


def build_discipline_plot(out_path, x_label, y_label, ticks, ymax, series, *, wide=False, staircase=False):
    """Illustrative series only. Shaded area encodes magnitude, never uncertainty."""
    width, height = (490, 107) if wide else (195, 111)
    if "mof" in out_path.name:
        width, height = 232, 220
    left, right, top, bottom = 38, width - 9, 19, height - 30
    root = _el("svg", {"viewBox": f"0 0 {width} {height}", "width": f"{width}pt", "height": f"{height}pt"})
    def text(x,y,value,anchor="middle",**props):
        root.append(_text({"x": x, "y": y, "font-family": "Arial", "font-size": 9,
                           "text-anchor": anchor, "fill": "#24384E", **props}, value))
    def line(a,b,c,d,col,weight):
        root.append(_el("line",dict(x1=a,y1=b,x2=c,y2=d,stroke=col,**{"stroke-width":weight})))
    xs = [left+(i+.5)*(right-left)/len(ticks) for i in range(len(ticks))]
    for i in range(5):
        y = bottom-(bottom-top)*i/4
        line(left-2,y,right,y,"#DAE4EB",.48)
        text(left-4,y+3,f"{ymax*i/4:g}","end")
    for x,tick in zip(xs,ticks):
        text(x,bottom+11,tick)
        line(x,bottom,x,bottom+2,"#405069",.72)
    for k,(name,tint,values) in enumerate(series):
        pts = [(u,bottom-v/ymax*(bottom-top)) for u,v in zip(xs,values,strict=True)]
        delta = (right-left)/len(ticks)*.28
        if staircase:
            pts = [(u+d,v) for u,v in pts for d in (-delta,delta)]
        if not k:
            coords = [ (pts[0][0],bottom),*pts,(pts[-1][0],bottom)]
            root.append(_el("polygon",{"points":" ".join(f"{u:.2f},{v:.2f}" for u,v in coords),
                                       "fill":tint,"fill-opacity":.12}))
        for i,((u,v),(a,b)) in enumerate(zip(pts,pts[1:])):
            line(u,v,a,b,tint,1.7 if not staircase or i%2==0 else .85)
            if k or staircase and i%2:
                root[-1].set("stroke-dasharray","3 2")
        for u,v in zip(xs,[bottom-v/ymax*(bottom-top) for v in values]):
            root.append(_el("circle",{"cx":u,"cy":v,"r":2.65,"fill":tint,"stroke":"white","stroke-width":.9}))
        x = left+k*(right-left)/len(series)
        line(x,8,x+10,8,tint,1.8)
        if k:
            root[-1].set("stroke-dasharray","3 2")
        text(x+14,11,name,"start")
    line(left,top,left,bottom,"#405069",.85)
    line(left,bottom,right,bottom,"#405069",.85)
    text((left+right)/2,height-6,x_label)
    mid = (top+bottom)/2
    text(12,mid,y_label,transform=f"rotate(-90 12 {mid})")
    out_path.write_text(ET.tostring(root,encoding="unicode"),encoding="utf8")


def main() -> None:
    root = Path(__file__).resolve().parent
    build_lnp_kinetics(root / "04_biomedical_lnp_delivery" / "plot_lnp_kinetics.svg")
    build_membrane_bars(root / "05_environmental_membrane" / "plot_membrane_perf.svg")
    build_sensor_response(root / "08_mems_thinfilm_sensor" / "plot_sensor_response.svg")
    build_discipline_plot(root/"09_electrocatalysis_co2rr_gde/plot_co2rr_free_energy.svg",
                          "Reaction coordinate","ΔG (eV)",["CO₂","*COOH","*CO","CO"],.8,
                          [("CO₂RR   ·   schematic","#B56924",[.1,.62,.28,.05])],staircase=True)
    build_discipline_plot(root/"11_nanofluidic_ion_sieving/plot_ion_selectivity.svg",
                          "Ion radius (relative)","Rejection (%)",[1,2,3,4],100,
                          [("Membrane","#177D96",[92,86,70,44]),("Control","#6A6E74",[68,62,55,48])])
    build_discipline_plot(root/"12_flexible_wearable_sensor/plot_wearable_response.svg",
                          "Cycle","ΔR/R₀ (%)",range(1,7),24,
                          [("Nanostructured","#B46A20",[3,14,8,18,10,21]),("Control","#627589",[2,8,5,9,6,10])],wide=True)
    build_discipline_plot(root/"13_targeted_nanomedicine_tme/plot_tme_release.svg",
                          "Time (h)","Release (%)",range(1,6),100,
                          [("Targeted","#B74368",[4,18,45,68,84]),("Control","#668594",[3,10,22,35,50])],wide=True)
    build_discipline_plot(root/"14_porous_mof_carbon_capture/plot_mof_uptake.svg",
                          "Time (relative)","Uptake (mmol g⁻¹)",range(1,6),2.8,
                          [("MOF model","#257D80",[2.6*(1-math.exp(-.65*t)) for t in range(1,6)]),
                           ("Reference","#6A6E74",[1.7*(1-math.exp(-.4*t)) for t in range(1,6)])])
    print("[ok] generated 8 polished discipline vector SVG plots")


if __name__ == "__main__":
    main()
