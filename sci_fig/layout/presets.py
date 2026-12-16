"""Deterministic physical-mm layout presets for Figure IR v1.1.0.

Agents choose a narrative topology (`flow_row`, `grid_2x2`, `hero_left_zoom`,
`vertical_multiscale`) and get guaranteed non-overlapping canvas/node coordinates
tailored to journal column widths (e.g. Nature double-column 183 mm).
"""
from __future__ import annotations

from typing import Any, Dict, List

LAYOUT_PRESETS = ("flow_row", "grid_2x2", "hero_left_zoom", "vertical_multiscale")


def generate_layout_preset(
    preset: str,
    width_mm: float = 183.0,
    n_panels: int = 4,
    include_legend: bool = True,
    style_profile: str = "nature",
) -> Dict[str, Any]:
    """Generate deterministic `canvas_mm` + `nodes` coordinates in mm for a preset."""
    if preset not in LAYOUT_PRESETS:
        raise ValueError(f"UNKNOWN_LAYOUT_PRESET {preset!r}; choose from {LAYOUT_PRESETS}")
    w = float(width_mm)
    margin = 4.0
    title_h = 11.0
    legend_h = 10.5 if include_legend else 0.0
    legend_gap = 4.0 if include_legend else 0.0
    nodes: List[Dict[str, Any]] = []

    if preset == "flow_row":
        n = max(2, min(6, int(n_panels)))
        gap = 13.5 if n <= 4 else 9.0
        panel_w = round((w - 2 * margin - gap * (n - 1)) / n, 2)
        panel_h = 57.0
        h = round(title_h + panel_h + legend_gap + legend_h + margin, 2)
        for i in range(n):
            px = round(margin + i * (panel_w + gap), 2)
            nodes.append({
                "node_id": f"node_p{i+1}",
                "kind": "scene_group",
                "x_mm": px,
                "y_mm": round(title_h, 2),
                "w_mm": panel_w,
                "h_mm": panel_h,
            })

    elif preset == "grid_2x2":
        gap_x = 12.0
        gap_y = 8.0
        panel_w = round((w - 2 * margin - gap_x) / 2.0, 2)
        panel_h = 54.0
        h = round(title_h + 2 * panel_h + gap_y + legend_gap + legend_h + margin, 2)
        for idx, (r, c) in enumerate([(0, 0), (0, 1), (1, 0), (1, 1)], start=1):
            nodes.append({
                "node_id": f"node_p{idx}",
                "kind": "scene_group",
                "x_mm": round(margin + c * (panel_w + gap_x), 2),
                "y_mm": round(title_h + r * (panel_h + gap_y), 2),
                "w_mm": panel_w,
                "h_mm": panel_h,
            })

    elif preset == "hero_left_zoom":
        # Asymmetric Nature flagship: large hero on left (~54% width), two stacked zoom/mechanism panels on right
        gap_x = 12.0
        gap_y = 6.0
        usable_w = w - 2 * margin - gap_x
        hero_w = round(usable_w * 0.54, 2)
        right_w = round(usable_w - hero_w, 2)
        right_h = 45.0
        hero_h = round(2 * right_h + gap_y, 2)
        h = round(title_h + hero_h + legend_gap + legend_h + margin, 2)
        rx = round(margin + hero_w + gap_x, 2)
        nodes.extend([
            {
                "node_id": "node_hero",
                "kind": "scene_group",
                "x_mm": margin,
                "y_mm": round(title_h, 2),
                "w_mm": hero_w,
                "h_mm": hero_h,
            },
            {
                "node_id": "node_zoom_top",
                "kind": "scene_group",
                "x_mm": rx,
                "y_mm": round(title_h, 2),
                "w_mm": right_w,
                "h_mm": right_h,
            },
            {
                "node_id": "node_zoom_bottom",
                "kind": "scene_group",
                "x_mm": rx,
                "y_mm": round(title_h + right_h + gap_y, 2),
                "w_mm": right_w,
                "h_mm": right_h,
            },
        ])

    else:  # vertical_multiscale
        n = max(2, min(4, int(n_panels)))
        gap_y = 7.0
        panel_w = round(w - 2 * margin, 2)
        panel_h = 42.0
        h = round(title_h + n * panel_h + (n - 1) * gap_y + legend_gap + legend_h + margin, 2)
        for i in range(n):
            nodes.append({
                "node_id": f"node_tier{i+1}",
                "kind": "scene_group",
                "x_mm": margin,
                "y_mm": round(title_h + i * (panel_h + gap_y), 2),
                "w_mm": panel_w,
                "h_mm": panel_h,
            })

    if include_legend:
        nodes.append({
            "node_id": "node_legend",
            "kind": "legend",
            "x_mm": margin,
            "y_mm": round(h - margin - legend_h, 2),
            "w_mm": round(w - 2 * margin, 2),
            "h_mm": legend_h,
        })

    return {
        "preset": preset,
        "style_profile": style_profile,
        "canvas_mm": {"width": round(w, 2), "height": round(h, 2)},
        "nodes": nodes,
    }
