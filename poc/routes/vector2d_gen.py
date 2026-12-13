"""Route D: Pure 2D scientific vector SVG generator (T02 cutaway, T05 interface, T07 2D modality)."""
from __future__ import annotations

import math
from typing import Any, Dict, List
from xml.etree import ElementTree as ET


def _el(tag: str, attrib: Dict[str, Any], text: str | None = None) -> ET.Element:
    e = ET.Element(tag, {k: str(v) for k, v in attrib.items()})
    if text is not None:
        e.text = text
    return e


def render_group_vector2d(
    group_id: str,
    generator: str,
    params: Dict[str, Any],
    colors: Dict[str, str],
    x: float,
    y: float,
    w: float,
    h: float,
) -> ET.Element:
    """Return an SVG <g> containing clean native 2D scientific schematic vector geometry."""
    g = _el("g", {"id": f"vec2d_{group_id}", "data-generator": generator})
    cx = x + w * 0.5
    cy = y + h * 0.52
    s = min(w, h)

    if generator == "beaker_liquid":
        c_liq = colors.get(params.get("liquid_color_key", "precursor_liquid"), "#4C9BE8")
        fill = float(params.get("liquid_fill", 0.62))
        bw, bh = s * 0.52, s * 0.64
        bx, by = cx - bw / 2, cy - bh / 2
        lh = bh * fill
        ly = by + bh - lh
        # Liquid with concave meniscus path
        d_liq = (
            f"M {bx+1.2:.2f},{ly:.2f} "
            f"Q {cx:.2f},{ly+2.2:.2f} {bx+bw-1.2:.2f},{ly:.2f} "
            f"L {bx+bw-1.2:.2f},{by+bh-1.2:.2f} "
            f"L {bx+1.2:.2f},{by+bh-1.2:.2f} Z"
        )
        g.append(_el("path", {"d": d_liq, "fill": c_liq, "fill-opacity": "0.72", "stroke": "none"}))
        # Stir bar
        g.append(
            _el(
                "rect",
                {
                    "x": f"{cx - bw*0.24:.2f}",
                    "y": f"{by + bh - 3.0:.2f}",
                    "width": f"{bw*0.48:.2f}",
                    "height": "2.0",
                    "rx": "1.0",
                    "fill": "#F4F6F8",
                    "stroke": "#64748B",
                    "stroke-width": "0.3",
                },
            )
        )
        # Beaker glass outline with pouring rim
        d_glass = (
            f"M {bx-1.5:.2f},{by:.2f} L {bx:.2f},{by+1.2:.2f} "
            f"L {bx:.2f},{by+bh-1.5:.2f} Q {bx:.2f},{by+bh:.2f} {bx+1.5:.2f},{by+bh:.2f} "
            f"L {bx+bw-1.5:.2f},{by+bh:.2f} Q {bx+bw:.2f},{by+bh:.2f} {bx+bw:.2f},{by+bh-1.5:.2f} "
            f"L {bx+bw:.2f},{by+1.2:.2f} L {bx+bw+1.5:.2f},{by:.2f}"
        )
        g.append(
            _el(
                "path",
                {
                    "d": d_glass,
                    "fill": "#E8F4FD",
                    "fill-opacity": "0.22",
                    "stroke": "#334155",
                    "stroke-width": "0.65",
                    "stroke-linecap": "round",
                },
            )
        )
        # Graduation marks
        for k in range(3):
            gy = by + bh * (0.3 + 0.2 * k)
            g.append(
                _el(
                    "line",
                    {
                        "x1": f"{bx+bw-3.5:.2f}",
                        "y1": f"{gy:.2f}",
                        "x2": f"{bx+bw-0.8:.2f}",
                        "y2": f"{gy:.2f}",
                        "stroke": "#475569",
                        "stroke-width": "0.35",
                    },
                )
            )
        return g

    if generator == "core_shell_cutaway":
        c_core = colors.get(params.get("core_color_key", "core_material"), "#C95B3C")
        c_shell = colors.get(params.get("shell_color_key", "carbon_shell"), "#3D5A80")
        r_core_p = float(params.get("core_radius", 0.52))
        t_shell_p = float(params.get("shell_thickness", 0.24))
        t_out_p = float(params.get("outer_coating", 0.12))
        tot = r_core_p + t_shell_p + t_out_p
        r_max = s * 0.36
        r_out = r_max
        r_mid = r_max * (r_core_p + t_shell_p) / tot
        r_core = r_max * r_core_p / tot
        # Outer translucent coating
        g.append(
            _el(
                "circle",
                {
                    "cx": f"{cx:.2f}",
                    "cy": f"{cy:.2f}",
                    "r": f"{r_out:.2f}",
                    "fill": "#9EC5E8",
                    "fill-opacity": "0.45",
                    "stroke": "#3B82F6",
                    "stroke-width": "0.45",
                    "stroke-dasharray": "1.6,0.9",
                },
            )
        )
        # Middle carbon shell
        g.append(
            _el(
                "circle",
                {
                    "cx": f"{cx:.2f}",
                    "cy": f"{cy:.2f}",
                    "r": f"{r_mid:.2f}",
                    "fill": c_shell,
                    "stroke": "#1E293B",
                    "stroke-width": "0.5",
                },
            )
        )
        # Core cross section
        g.append(
            _el(
                "circle",
                {
                    "cx": f"{cx:.2f}",
                    "cy": f"{cy:.2f}",
                    "r": f"{r_core:.2f}",
                    "fill": c_core,
                    "stroke": "#7F1D1D",
                    "stroke-width": "0.45",
                },
            )
        )
        return g

    if generator == "porous_sphere":
        c_mat = colors.get(params.get("matrix_color_key", "porous_matrix"), "#2A6F7F")
        r_max = s * 0.36
        g.append(
            _el(
                "circle",
                {
                    "cx": f"{cx:.2f}",
                    "cy": f"{cy:.2f}",
                    "r": f"{r_max:.2f}",
                    "fill": c_mat,
                    "stroke": "#134E4A",
                    "stroke-width": "0.55",
                },
            )
        )
        # Deterministic 2D pore cross-section circles
        pore_offsets = [
            (-0.45, -0.35, 0.16), (0.35, -0.42, 0.14), (0.05, 0.02, 0.18),
            (-0.48, 0.25, 0.15), (0.42, 0.28, 0.16), (-0.08, -0.58, 0.12),
            (0.02, 0.56, 0.13), (-0.18, 0.28, 0.11), (0.32, -0.05, 0.12),
        ]
        for ox, oy, pr in pore_offsets:
            g.append(
                _el(
                    "circle",
                    {
                        "cx": f"{cx + ox*r_max:.2f}",
                        "cy": f"{cy + oy*r_max:.2f}",
                        "r": f"{pr*r_max:.2f}",
                        "fill": "#F8FAFC",
                        "stroke": "#0F3D3E",
                        "stroke-width": "0.3",
                    },
                )
            )
        return g

    if generator == "solid_liquid_interface":
        c_sub = colors.get(params.get("substrate_color_key", "substrate"), "#5C677D")
        c_core = colors.get(params.get("particle_color_key", "core_material"), "#C95B3C")
        c_shell = colors.get(params.get("shell_color_key", "carbon_shell"), "#3D5A80")
        c_ion = colors.get(params.get("ion_color_key", "li_ion"), "#E6A817")
        c_elec = colors.get(params.get("electrolyte_color_key", "electrolyte"), "#A8D5E5")

        sub_h = h * 0.18
        elec_h = h * 0.52
        y_sub = y + h * 0.72
        y_elec = y_sub - elec_h
        # Electrolyte region
        g.append(
            _el(
                "rect",
                {
                    "x": f"{x+2.0:.2f}",
                    "y": f"{y_elec:.2f}",
                    "width": f"{w-4.0:.2f}",
                    "height": f"{elec_h:.2f}",
                    "fill": c_elec,
                    "fill-opacity": "0.42",
                    "stroke": "#64748B",
                    "stroke-width": "0.3",
                    "stroke-dasharray": "1.2,0.8",
                },
            )
        )
        # Electrode substrate
        g.append(
            _el(
                "rect",
                {
                    "x": f"{x+1.5:.2f}",
                    "y": f"{y_sub:.2f}",
                    "width": f"{w-3.0:.2f}",
                    "height": f"{sub_h:.2f}",
                    "rx": "1.0",
                    "fill": c_sub,
                    "stroke": "#1E293B",
                    "stroke-width": "0.45",
                },
            )
        )
        # Reaction front (SEI)
        g.append(
            _el(
                "rect",
                {
                    "x": f"{cx - s*0.26:.2f}",
                    "y": f"{y_sub - 1.6:.2f}",
                    "width": f"{s*0.52:.2f}",
                    "height": "1.6",
                    "rx": "0.6",
                    "fill": "#67B99A",
                    "stroke": "#065F46",
                    "stroke-width": "0.3",
                },
            )
        )
        # Active particle on substrate
        pr = s * 0.20
        py = y_sub - pr * 0.85
        g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{py:.2f}", "r": f"{pr:.2f}", "fill": c_shell, "stroke": "#1E293B", "stroke-width": "0.4"}))
        g.append(_el("circle", {"cx": f"{cx:.2f}", "cy": f"{py:.2f}", "r": f"{pr*0.66:.2f}", "fill": c_core}))
        # Li+ ions with migration arrows
        for ix, iy in [(-0.28, -0.25), (0.24, -0.28), (-0.05, -0.34), (0.30, -0.08)]:
            px, pyi = cx + ix * w, y_sub + iy * h
            g.append(_el("circle", {"cx": f"{px:.2f}", "cy": f"{pyi:.2f}", "r": "1.5", "fill": c_ion, "stroke": "#92400E", "stroke-width": "0.25"}))
        return g

    # Generic placeholder box
    g.append(_el("rect", {"x": f"{x+2:.2f}", "y": f"{y+2:.2f}", "width": f"{w-4:.2f}", "height": f"{h-4:.2f}", "fill": "#E2E8F0", "stroke": "#475569"}))
    return g


def export_standalone_vector_svg(
    out_svg: str,
    case_id: str,
    generator: str,
    params: Dict[str, Any],
    colors: Dict[str, str],
) -> None:
    svg = ET.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "width": "120mm",
            "height": "120mm",
            "viewBox": "0 0 120 120",
        },
    )
    svg.append(_el("rect", {"x": "0", "y": "0", "width": "120", "height": "120", "fill": "#FFFFFF"}))
    svg.append(render_group_vector2d(case_id, generator, params, colors, 10, 10, 100, 100))
    ET.ElementTree(svg).write(out_svg, encoding="utf-8", xml_declaration=True)
