"""Deterministic physical-mm layout presets for Figure IR v1.1.0.

Modality-aware (`hybrid_3d`/`full_3d` vs `vector_2d`/`2.5d`) and journal-width-aware
layouts that compute aspect-matched panel proportions, top-aligned panel baselines,
and recommended 3D camera resolutions (so panels never sit half-empty inside 1:1 boxes).
"""
from __future__ import annotations

from typing import Any, Dict, List

from sci_fig.compositor.chem_text import DEFAULT_FONT_FAMILY, normalize_font_family

LAYOUT_PRESETS = (
    "flow_row",
    "grid_2x2",
    "hero_left_zoom",
    "vertical_multiscale",
    "horizontal_mechanism",
    "hero_loupe_band",
    "cycle_plus_profile",
    "science_infographic",
)


def _recommend_camera_res(w_mm: float, h_mm: float, dpi: int = 330) -> List[int]:
    """Compute crisp aspect-matched 3D camera resolution [W, H] (multiple of 16, >=320 px, <=1280 px)."""
    # Account for typical panel header/caption reserve (~13 mm total vertical, ~2 mm horizontal)
    avail_w = max(16.0, float(w_mm) - 2.0)
    avail_h = max(14.0, float(h_mm) - 13.0)
    ar = max(0.35, min(3.2, avail_w / avail_h))
    px_w = int(round((avail_w / 25.4) * dpi))
    px_h = int(round((avail_h / 25.4) * dpi))
    if px_w < 384 and px_h < 384:
        scale = 384.0 / max(1, min(px_w, px_h))
        px_w = int(round(px_w * scale))
        px_h = int(round(px_h * scale))
    if max(px_w, px_h) > 1280:
        scale = 1280.0 / float(max(px_w, px_h))
        px_w = int(round(px_w * scale))
        px_h = int(round(px_h * scale))
    px_w = max(256, int(round(px_w / 16.0)) * 16)
    px_h = max(256, int(round(px_h / 16.0)) * 16)
    # Keep final aspect strictly aligned within [0.35, 3.2]
    if px_w / float(px_h) > 3.2:
        px_w = int(round((px_h * 3.2) / 16.0)) * 16
    elif px_w / float(px_h) < 0.35:
        px_h = int(round((px_w / 0.35) / 16.0)) * 16
    return [px_w, px_h]


def generate_layout_preset(
    preset: str,
    width_mm: float = 183.0,
    n_panels: int = 4,
    include_legend: bool = True,
    style_profile: str = "nature",
    modality: str = "hybrid_3d",
    font_family: str = DEFAULT_FONT_FAMILY,
) -> Dict[str, Any]:
    """Generate deterministic `canvas_mm` + `nodes` coordinates in mm for a preset & modality."""
    if preset not in LAYOUT_PRESETS:
        raise ValueError(f"UNKNOWN_LAYOUT_PRESET {preset!r}; choose from {LAYOUT_PRESETS}")
    ff = normalize_font_family(font_family)
    is_vec = modality in ("vector_2d", "2.5d")
    w = float(width_mm)
    margin = 3.5
    title_h = 9.5
    legend_h = 8.0 if include_legend else 0.0
    legend_gap = 3.0 if include_legend else 0.0
    nodes: List[Dict[str, Any]] = []

    if preset == "flow_row":
        n = max(2, min(6, int(n_panels)))
        gap = (10.0 if n <= 4 else 7.5) if is_vec else (12.0 if n <= 4 else 8.5)
        panel_w = round((w - 2 * margin - gap * (n - 1)) / n, 2)
        # Adaptive panel height matched to column width & modality visual density
        panel_h = round(max(36.0, min(48.0, panel_w * 0.96)), 2) if is_vec else round(max(44.0, min(58.0, panel_w * 1.15)), 2)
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
        gap_x = 8.0 if is_vec else 10.0
        gap_y = 5.5 if is_vec else 7.0
        panel_w = round((w - 2 * margin - gap_x) / 2.0, 2)
        panel_h = round(max(38.0, min(48.0, panel_w * 0.52)), 2) if is_vec else round(max(44.0, min(56.0, panel_w * 0.60)), 2)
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
        if is_vec:
            # 2D/2.5D editorial layout: balanced 46/54 horizontal split with compact vertical proportions
            gap_x = 10.0
            gap_y = 4.5
            usable_w = w - 2 * margin - gap_x
            hero_w = round(usable_w * 0.46, 2)
            right_w = round(usable_w - hero_w, 2)
            right_h = 34.0
            hero_h = round(2 * right_h + gap_y, 2)
        else:
            # 3D Nature flagship: left hero top-aligned with stacked right detail panels, zero nested boxes
            gap_x = 11.0
            gap_y = 6.0
            usable_w = w - 2 * margin - gap_x
            hero_w = round(usable_w * 0.50, 2)
            right_w = round(usable_w - hero_w, 2)
            right_h = 40.0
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

    elif preset == "horizontal_mechanism":
        # Dedicated 2D/2.5D & multi-stage mechanism strip: wider first hero + crisp right cascade
        n = max(3, min(4, int(n_panels)))
        gap_x = 9.0 if is_vec else 10.5
        usable_w = w - 2 * margin - gap_x * (n - 1)
        w0 = round(usable_w * 0.38, 2)
        w_rest = round((usable_w - w0) / float(n - 1), 2)
        panel_h = 54.0 if is_vec else 62.0
        h = round(title_h + panel_h + legend_gap + legend_h + margin, 2)
        cur_x = margin
        for i in range(n):
            pw = w0 if i == 0 else w_rest
            nodes.append({
                "node_id": f"node_stage{i+1}",
                "kind": "scene_group",
                "x_mm": round(cur_x, 2),
                "y_mm": round(title_h, 2),
                "w_mm": pw,
                "h_mm": panel_h,
            })
            cur_x += pw + gap_x

    elif preset == "hero_loupe_band":
        # Non-templated Advanced Materials / Nature Materials asymmetric spread:
        # Full-height commanding left hero (~49%) + top-right circular loupe + bottom-right wide quantitative plot.
        # No forced bottom legend bar or PPT title row!
        top_y = 3.5
        gap_x = 6.0
        gap_y = 5.0
        usable_w = w - 2 * margin - gap_x
        hero_w = round(usable_w * 0.49, 2)
        right_w = round(usable_w - hero_w, 2)
        loupe_h = 51.0 if not is_vec else 46.0
        plot_h = 46.0 if not is_vec else 42.0
        hero_h = round(loupe_h + gap_y + plot_h, 2)
        h = round(top_y + hero_h + (legend_gap + legend_h if include_legend else 0.0) + margin, 2)
        rx = round(margin + hero_w + gap_x, 2)
        nodes.extend([
            {
                "node_id": "node_hero",
                "kind": "scene_group",
                "x_mm": margin,
                "y_mm": top_y,
                "w_mm": hero_w,
                "h_mm": hero_h,
                "style": {"chrome": "none", "evidence_display": "none", "label_position": "none", "asset_fit": "fill"},
            },
            {
                "node_id": "node_loupe",
                "kind": "scene_group",
                "x_mm": rx,
                "y_mm": top_y,
                "w_mm": right_w,
                "h_mm": loupe_h,
                "style": {"chrome": "loupe", "evidence_display": "none", "label_position": "none", "asset_fit": "fill"},
            },
            {
                "node_id": "node_plot",
                "kind": "scene_group",
                "x_mm": rx,
                "y_mm": round(top_y + loupe_h + gap_y, 2),
                "w_mm": right_w,
                "h_mm": plot_h,
                "style": {"chrome": "none", "evidence_display": "none", "label_position": "none", "asset_fit": "fill"},
            },
        ])

    elif preset == "cycle_plus_profile":
        # Non-templated Catalysis / JACS asymmetric spread: 57% circular mechanism hero + 43% quantitative ΔG plot.
        top_y = 3.5
        gap_x = 7.0
        usable_w = w - 2 * margin - gap_x
        left_w = round(usable_w * 0.57, 2)
        right_w = round(usable_w - left_w, 2)
        panel_h = 86.0 if not is_vec else 78.0
        h = round(top_y + panel_h + (legend_gap + legend_h if include_legend else 0.0) + margin, 2)
        nodes.extend([
            {
                "node_id": "node_cycle",
                "kind": "scene_group",
                "x_mm": margin,
                "y_mm": top_y,
                "w_mm": left_w,
                "h_mm": panel_h,
                "style": {"chrome": "none", "evidence_display": "none", "label_position": "none", "asset_fit": "fill"},
            },
            {
                "node_id": "node_profile",
                "kind": "scene_group",
                "x_mm": round(margin + left_w + gap_x, 2),
                "y_mm": top_y,
                "w_mm": right_w,
                "h_mm": panel_h,
                "style": {"chrome": "none", "evidence_display": "none", "label_position": "none", "asset_fit": "fill"},
            },
        ])

    elif preset == "science_infographic":
        # Science crisp structured infographic: wide top hero banner + 2 crisp single-hairline analytical panels below.
        top_y = 3.5
        gap_x = 5.5
        gap_y = 5.0
        usable_w = w - 2 * margin
        top_h = 46.0 if not is_vec else 42.0
        bot_h = 44.0 if not is_vec else 40.0
        half_w = round((usable_w - gap_x) * 0.5, 2)
        h = round(top_y + top_h + gap_y + bot_h + (legend_gap + legend_h if include_legend else 0.0) + margin, 2)
        nodes.extend([
            {
                "node_id": "node_banner",
                "kind": "scene_group",
                "x_mm": margin,
                "y_mm": top_y,
                "w_mm": round(usable_w, 2),
                "h_mm": top_h,
                "style": {"chrome": "frame", "numbering": "panel_letter", "evidence_display": "none", "label_position": "top", "asset_fit": "fill"},
            },
            {
                "node_id": "node_detail_left",
                "kind": "scene_group",
                "x_mm": margin,
                "y_mm": round(top_y + top_h + gap_y, 2),
                "w_mm": half_w,
                "h_mm": bot_h,
                "style": {"chrome": "frame", "numbering": "panel_letter", "evidence_display": "none", "label_position": "top", "asset_fit": "fill"},
            },
            {
                "node_id": "node_detail_right",
                "kind": "scene_group",
                "x_mm": round(margin + half_w + gap_x, 2),
                "y_mm": round(top_y + top_h + gap_y, 2),
                "w_mm": round(usable_w - half_w - gap_x, 2),
                "h_mm": bot_h,
                "style": {"chrome": "frame", "numbering": "panel_letter", "evidence_display": "none", "label_position": "top", "asset_fit": "fill"},
            },
        ])

    else:  # vertical_multiscale
        n = max(2, min(4, int(n_panels)))
        gap_y = 5.5 if is_vec else 6.5
        panel_w = round(w - 2 * margin, 2)
        panel_h = 34.0 if is_vec else 40.0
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

    rec_res = {
        n["node_id"]: _recommend_camera_res(n["w_mm"], n["h_mm"])
        for n in nodes
        if n["kind"] == "scene_group"
    }

    return {
        "preset": preset,
        "style_profile": style_profile,
        "modality": modality,
        "font_family": ff,
        "canvas_mm": {"width": round(w, 2), "height": round(h, 2)},
        "nodes": nodes,
        "recommended_camera_resolutions": rec_res,
    }
