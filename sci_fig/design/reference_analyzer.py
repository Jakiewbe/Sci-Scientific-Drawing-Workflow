"""Deterministic quantitative reference figure analyzer and layout skeleton extractor.

Composites transparent RGBA reference images over white before analysis so hidden RGB values
under transparent pixels never distort whitespace, background, or palette extraction, checks
BOTH Deuteranopia and Protanopia CVD safety, and extracts non-overlapping `free_canvas` layout
skeletons (exact mm slots + CVD-safe palette) with ZERO pixel copying.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import yaml
from PIL import Image

from sci_fig._optional_deps import require_optional
from sci_fig.validation.color_audit import delta_e_lab, relative_luminance, simulate_cvd_hex, srgb01_to_hex

_CANVAS_PRESETS: Dict[str, Tuple[float, float]] = {
    "nature_single": (89.0, 70.0),
    "nature_double": (183.0, 105.0),
    "thesis_a4": (150.0, 95.0),
    "slide_16x9": (338.67, 190.5),
}

_CVD_FALLBACK_PALETTE: Tuple[str, ...] = (
    "#0072B2",
    "#D55E00",
    "#009E73",
    "#CC79A7",
    "#E69F00",
    "#56B4E9",
)


def _rgb_saturation(rgb01: np.ndarray) -> float:
    mx = float(np.max(rgb01))
    mn = float(np.min(rgb01))
    return 0.0 if mx < 1e-6 else (mx - mn) / mx


def _count_bands(profile_fg_ratio: np.ndarray, threshold: float = 0.04, min_width_frac: float = 0.06) -> int:
    """Count distinct content bands separated by whitespace gutters along a 1D foreground projection."""
    n = len(profile_fg_ratio)
    min_w = max(2, int(round(n * min_width_frac)))
    in_band = False
    start = 0
    bands = 0
    for idx, val in enumerate(profile_fg_ratio):
        if val >= threshold and not in_band:
            in_band = True
            start = idx
        elif val < threshold and in_band:
            if idx - start >= min_w:
                bands += 1
            in_band = False
    if in_band and (n - start) >= min_w:
        bands += 1
    return max(1, bands)


def _find_best_gutter(
    proj: np.ndarray,
    full_axis_len: int,
    *,
    gutter_thresh: float = 0.018,
) -> Optional[Tuple[int, int, float]]:
    """Find the strongest interior whitespace gutter `(start, end, score)` in a 1D projection."""
    n = len(proj)
    min_gutter = max(3, int(round(full_axis_len * 0.018)))
    min_child = max(10, int(round(full_axis_len * 0.11)))
    if n < 2 * min_child + min_gutter:
        return None

    low = proj <= gutter_thresh
    best: Optional[Tuple[int, int, float]] = None
    idx = 0
    while idx < n:
        if not low[idx]:
            idx += 1
            continue
        start = idx
        while idx < n and low[idx]:
            idx += 1
        end = idx
        # Reject outer margins and runs too narrow or creating sliver children
        if start < min_child or (n - end) < min_child:
            continue
        width = end - start
        if width < min_gutter:
            continue
        # Score prefers wider, cleaner (near-zero density) gutters
        cleanliness = 1.0 - float(np.mean(proj[start:end])) / max(1e-6, gutter_thresh)
        score = (width / float(full_axis_len)) * (0.75 + 0.25 * max(0.0, cleanliness))
        if best is None or score > best[2]:
            best = (start, end, score)
    return best


def _tight_bbox(fg_mask: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> Optional[Tuple[int, int, int, int]]:
    sub = fg_mask[y0:y1, x0:x1]
    ys, xs = np.nonzero(sub)
    if xs.size == 0 or ys.size == 0:
        return None
    return (
        x0 + int(xs.min()),
        y0 + int(ys.min()),
        x0 + int(xs.max()) + 1,
        y0 + int(ys.max()) + 1,
    )


def _recursive_xy_split(
    fg_mask: np.ndarray,
    box: Tuple[int, int, int, int],
    full_h: int,
    full_w: int,
    depth: int = 0,
    max_depth: int = 4,
) -> List[Tuple[int, int, int, int]]:
    """Recursively partition a foreground mask along clean horizontal/vertical whitespace gutters."""
    tight = _tight_bbox(fg_mask, *box)
    if tight is None:
        return []
    x0, y0, x1, y1 = tight
    bw, bh = x1 - x0, y1 - y0
    if bw < max(8, int(round(full_w * 0.06))) or bh < max(8, int(round(full_h * 0.06))):
        return []
    sub = fg_mask[y0:y1, x0:x1]
    fg_count = int(np.count_nonzero(sub))
    if fg_count < max(16, int(round(full_h * full_w * 0.004))):
        return []

    if depth >= max_depth:
        return [tight]

    col_proj = np.mean(sub, axis=0)
    row_proj = np.mean(sub, axis=1)
    gx = _find_best_gutter(col_proj, full_w)
    gy = _find_best_gutter(row_proj, full_h)

    if gx is None and gy is None:
        return [tight]

    split_x = gx is not None and (gy is None or gx[2] >= gy[2])
    if split_x and gx is not None:
        s0, s1, _ = gx
        left = _recursive_xy_split(fg_mask, (x0, y0, x0 + s0, y1), full_h, full_w, depth + 1, max_depth)
        right = _recursive_xy_split(fg_mask, (x0 + s1, y0, x1, y1), full_h, full_w, depth + 1, max_depth)
        if left and right:
            return left + right
        return [tight]
    elif gy is not None:
        s0, s1, _ = gy
        top = _recursive_xy_split(fg_mask, (x0, y0, x1, y0 + s0), full_h, full_w, depth + 1, max_depth)
        bottom = _recursive_xy_split(fg_mask, (x0, y0 + s1, x1, y1), full_h, full_w, depth + 1, max_depth)
        if top and bottom:
            return top + bottom
        return [tight]
    return [tight]


def _sort_reading_order(boxes: List[Tuple[int, int, int, int]], h: int) -> List[Tuple[int, int, int, int]]:
    """Sort panel boxes top-to-bottom in row bands, then left-to-right within each band."""
    if len(boxes) <= 1:
        return boxes
    band_tol = max(12.0, h * 0.12)
    ordered = sorted(boxes, key=lambda b: (b[1], b[0]))
    rows: List[List[Tuple[int, int, int, int]]] = []
    for box in ordered:
        placed = False
        for row in rows:
            ref_y0 = min(r[1] for r in row)
            if abs(box[1] - ref_y0) <= band_tol:
                row.append(box)
                placed = True
                break
        if not placed:
            rows.append([box])
    out: List[Tuple[int, int, int, int]] = []
    for row in rows:
        out.extend(sorted(row, key=lambda b: b[0]))
    return out


def _compute_layout_skeleton_uv(arr: np.ndarray, bg_rgb: np.ndarray) -> Dict[str, Any]:
    """Segment foreground panels via morphology + recursive XY gutter splitting into UV skeleton."""
    ndimage = require_optional(
        "scipy.ndimage",
        extra="analysis",
        feature="reference figure layout analysis (analyze-ref)",
    )
    h, w, _ = arr.shape
    dist_bg = np.linalg.norm(arr - bg_rgb.reshape(1, 1, 3), axis=-1)
    fg_raw = dist_bg >= 20.0

    # Gentle morphological closing bridges small internal label/stroke gaps without fusing gutters.
    k = max(3, min(5, int(round(min(h, w) * 0.012))))
    if k % 2 == 0:
        k += 1
    fg_clean = ndimage.binary_closing(fg_raw, structure=np.ones((k, k), dtype=bool))

    # Drop isolated dust speckles
    labeled, n_cc = ndimage.label(fg_clean)
    if n_cc > 0:
        counts = np.bincount(labeled.ravel())
        min_cc = max(9, int(round(h * w * 0.0003)))
        keep = counts >= min_cc
        keep[0] = False
        fg_clean = keep[labeled]

    raw_boxes = _recursive_xy_split(fg_clean, (0, 0, w, h), h, w, depth=0, max_depth=4)
    raw_boxes = _sort_reading_order(raw_boxes, h)[:12]

    panels: List[Dict[str, Any]] = []
    for idx, (x0, y0, x1, y1) in enumerate(raw_boxes):
        u = round(x0 / float(w), 4)
        v = round(y0 / float(h), 4)
        bw = round((x1 - x0) / float(w), 4)
        bh = round((y1 - y0) / float(h), 4)
        letter = chr(ord("a") + idx) if idx < 26 else f"p{idx + 1}"
        panels.append(
            {
                "id": f"panel_{letter}",
                "panel_letter": letter,
                "bbox_uv": [u, v, bw, bh],
                "area_fraction": round(bw * bh, 4),
            }
        )

    if not panels:
        return {
            "panels": [],
            "panel_count": 0,
            "margins_uv": {"left": 0.05, "top": 0.05, "right": 0.05, "bottom": 0.05},
            "estimated_gutter_uv": {"horizontal": 0.025, "vertical": 0.025},
            "hero_panel_index": None,
            "suggested_legend_zone_uv": [0.05, 0.88, 0.90, 0.08],
        }

    u0s = [p["bbox_uv"][0] for p in panels]
    v0s = [p["bbox_uv"][1] for p in panels]
    u1s = [p["bbox_uv"][0] + p["bbox_uv"][2] for p in panels]
    v1s = [p["bbox_uv"][1] + p["bbox_uv"][3] for p in panels]
    m_left = round(max(0.0, min(u0s)), 4)
    m_top = round(max(0.0, min(v0s)), 4)
    m_right = round(max(0.0, 1.0 - max(u1s)), 4)
    m_bottom = round(max(0.0, 1.0 - max(v1s)), 4)

    # Estimate horizontal and vertical inter-panel gutters from adjacent pairs
    h_gaps: List[float] = []
    v_gaps: List[float] = []
    for i in range(len(panels)):
        ui0, vi0, wi, hi = panels[i]["bbox_uv"]
        ui1, vi1 = ui0 + wi, vi0 + hi
        for j in range(len(panels)):
            if i == j:
                continue
            uj0, vj0, wj, hj = panels[j]["bbox_uv"]
            uj1, vj1 = uj0 + wj, vj0 + hj
            # Vertically overlapping -> horizontal neighbor
            if min(vi1, vj1) - max(vi0, vj0) > 0.05 * min(hi, hj) and uj0 > ui1:
                h_gaps.append(uj0 - ui1)
            # Horizontally overlapping -> vertical neighbor
            if min(ui1, uj1) - max(ui0, uj0) > 0.05 * min(wi, wj) and vj0 > vi1:
                v_gaps.append(vj0 - vi1)

    est_h_gutter = round(float(np.min(h_gaps)), 4) if h_gaps else 0.025
    est_v_gutter = round(float(np.min(v_gaps)), 4) if v_gaps else 0.025

    hero_idx = int(max(range(len(panels)), key=lambda i: panels[i]["area_fraction"]))

    # Suggest legend zone in widest available whitespace strip (bottom, top, or right)
    if m_bottom >= max(m_top, m_right, 0.07):
        legend_uv = [round(m_left, 4), round(min(0.92, max(v1s) + 0.01), 4), round(max(0.25, 1.0 - m_left - m_right), 4), round(max(0.05, m_bottom - 0.015), 4)]
    elif m_top >= max(m_right, 0.07):
        legend_uv = [round(m_left, 4), 0.01, round(max(0.25, 1.0 - m_left - m_right), 4), round(max(0.05, m_top - 0.015), 4)]
    elif m_right >= 0.12:
        legend_uv = [round(min(0.88, max(u1s) + 0.01), 4), round(m_top, 4), round(max(0.08, m_right - 0.015), 4), round(min(0.35, 1.0 - m_top - m_bottom), 4)]
    else:
        legend_uv = [round(max(0.02, m_left), 4), 0.90, round(max(0.25, 1.0 - 2 * max(0.02, m_left)), 4), 0.07]

    return {
        "panels": panels,
        "panel_count": len(panels),
        "margins_uv": {"left": m_left, "top": m_top, "right": m_right, "bottom": m_bottom},
        "estimated_gutter_uv": {"horizontal": est_h_gutter, "vertical": est_v_gutter},
        "hero_panel_index": hero_idx,
        "suggested_legend_zone_uv": legend_uv,
    }


def _build_cvd_safe_palette(extracted_hexes: List[str], max_colors: int = 5) -> Tuple[List[str], Dict[str, Any]]:
    """Select extracted colors that pass Deuteranopia+Protanopia separation (>= 9.5) and supplement safely."""
    target_n = max(2, min(6, int(max_colors)))
    chosen: List[str] = []

    def _is_pair_safe(c1: str, c2: str) -> bool:
        de_d = delta_e_lab(simulate_cvd_hex(c1, "deuteranopia"), simulate_cvd_hex(c2, "deuteranopia"))
        de_p = delta_e_lab(simulate_cvd_hex(c1, "protanopia"), simulate_cvd_hex(c2, "protanopia"))
        return min(de_d, de_p) >= 9.5

    for hx in extracted_hexes:
        # Avoid near-white paper shades as primary series colors
        if relative_luminance(hx) > 0.88:
            continue
        if all(_is_pair_safe(hx, prev) for prev in chosen):
            chosen.append(hx)
        if len(chosen) >= target_n:
            break

    for fallback in _CVD_FALLBACK_PALETTE:
        if len(chosen) >= target_n:
            break
        if all(_is_pair_safe(fallback, prev) for prev in chosen):
            chosen.append(fallback)

    min_deut = float("inf")
    min_prot = float("inf")
    for i in range(len(chosen)):
        for j in range(i + 1, len(chosen)):
            min_deut = min(min_deut, delta_e_lab(simulate_cvd_hex(chosen[i], "deuteranopia"), simulate_cvd_hex(chosen[j], "deuteranopia")))
            min_prot = min(min_prot, delta_e_lab(simulate_cvd_hex(chosen[i], "protanopia"), simulate_cvd_hex(chosen[j], "protanopia")))
    check = {
        "min_deuteranopia_delta_e": round(min_deut, 2) if min_deut != float("inf") else None,
        "min_protanopia_delta_e": round(min_prot, 2) if min_prot != float("inf") else None,
        "cvd_safe_recommended": bool(min(min_deut, min_prot) >= 9.5) if len(chosen) >= 2 else None,
    }
    return chosen, check


def analyze_reference_image(image_path: Path, max_colors: int = 5) -> Dict[str, Any]:
    """Extract quantitative visual grammar and layout skeleton from a reference scientific figure.

    Produces a structured `reference_style_brief` (aspect ratio, whitespace ratio, dominant
    chromatic palette + dual Deuteranopia/Protanopia CVD safety assessment, panel rhythm hints,
    and `layout_skeleton` panel geometry summary) without copying scientific content.
    """
    image_path = Path(image_path)
    if not image_path.exists():
        raise FileNotFoundError(f"Reference image not found: {image_path}")
    require_optional(
        "scipy.ndimage",
        extra="analysis",
        feature="reference figure analysis (analyze-ref)",
    )
    kmeans2 = require_optional(
        "scipy.cluster.vq",
        extra="analysis",
        feature="reference figure palette clustering (analyze-ref)",
    ).kmeans2

    with Image.open(image_path) as im:
        orig_w, orig_h = im.size
        rgba = im.convert("RGBA")
        # Composite transparent pixels cleanly onto white paper background before discarding alpha!
        white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        composited_full = Image.alpha_composite(white_bg, rgba).convert("RGB")
        # Higher working resolution (up to 512 px) preserves narrow inter-panel gutters cleanly.
        skel_img = composited_full.copy()
        skel_img.thumbnail((512, 512), Image.Resampling.LANCZOS)
        skel_arr = np.asarray(skel_img, dtype=np.float64)

        composited = composited_full.copy()
        composited.thumbnail((256, 256), Image.Resampling.LANCZOS)
        arr = np.asarray(composited, dtype=np.float64)

    aspect = orig_w / float(max(1, orig_h))
    if aspect < 0.85:
        layout_class = "single_column_vertical"
    elif aspect <= 1.35:
        layout_class = "square_balanced"
    else:
        layout_class = "double_column_horizontal"

    # Estimate background color from median of 2-pixel image perimeter
    border_px = np.concatenate(
        [
            arr[0:2, :, :].reshape(-1, 3),
            arr[-2:, :, :].reshape(-1, 3),
            arr[:, 0:2, :].reshape(-1, 3),
            arr[:, -2:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    bg_rgb = np.median(border_px, axis=0)
    bg_hex = srgb01_to_hex(bg_rgb / 255.0)
    bg_lum = relative_luminance(bg_hex)

    # Whitespace mask: pixels close to background
    dist_bg = np.linalg.norm(arr - bg_rgb.reshape(1, 1, 3), axis=-1)
    bg_mask = dist_bg < 22.0
    fg_mask = ~bg_mask
    whitespace_ratio = float(np.mean(bg_mask))

    # Content rhythm via 1D foreground projections
    col_fg = np.mean(fg_mask, axis=0)
    row_fg = np.mean(fg_mask, axis=1)
    est_cols = _count_bands(col_fg)
    est_rows = _count_bands(row_fg)

    # Edge density (simple gradient magnitude on grayscale)
    gray = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
    gx = np.abs(np.diff(gray, axis=1, append=gray[:, -1:]))
    gy = np.abs(np.diff(gray, axis=0, append=gray[-1:, :]))
    edge_density = float(np.mean((gx + gy) > 25.0))

    # Dominant chromatic palette (exclude near-background and very dark/neutral gray text pixels)
    fg_px = arr[fg_mask]
    palette: List[Dict[str, Any]] = []
    if len(fg_px) >= 20:
        px01 = fg_px / 255.0
        sat = np.where(
            np.max(px01, axis=1) > 1e-6,
            (np.max(px01, axis=1) - np.min(px01, axis=1)) / np.maximum(np.max(px01, axis=1), 1e-6),
            0.0,
        )
        chrom_px = fg_px[sat >= 0.16]
        sample_px = chrom_px if len(chrom_px) >= 30 else fg_px
        k = min(max(1, max_colors), max(1, len(np.unique(np.round(sample_px / 8.0), axis=0))))
        rng = np.random.default_rng(42)
        centroids, labels = kmeans2(sample_px, k, minit="++", iter=15, seed=rng)
        counts = np.bincount(labels, minlength=k)
        order = np.argsort(-counts)
        total_fg = float(len(fg_px))
        for idx in order:
            if counts[idx] == 0:
                continue
            c01 = np.clip(centroids[idx] / 255.0, 0.0, 1.0)
            hx = srgb01_to_hex(c01)
            palette.append(
                {
                    "hex": hx,
                    "fg_share": round(float(counts[idx]) / total_fg, 4),
                    "saturation": round(_rgb_saturation(c01), 3),
                    "luminance": round(relative_luminance(hx), 3),
                }
            )

    # Evaluate BOTH Deuteranopia and Protanopia CVD safety of extracted reference palette!
    min_deut_de = float("inf")
    min_prot_de = float("inf")
    hexes = [p["hex"] for p in palette]
    for i in range(len(hexes)):
        for j in range(i + 1, len(hexes)):
            de_d = delta_e_lab(simulate_cvd_hex(hexes[i], "deuteranopia"), simulate_cvd_hex(hexes[j], "deuteranopia"))
            de_p = delta_e_lab(simulate_cvd_hex(hexes[i], "protanopia"), simulate_cvd_hex(hexes[j], "protanopia"))
            min_deut_de = min(min_deut_de, de_d)
            min_prot_de = min(min_prot_de, de_p)

    if len(hexes) < 2:
        cvd_safe: Any = None
    else:
        cvd_safe = bool(min(min_deut_de, min_prot_de) >= 9.5)

    layout_skeleton = _compute_layout_skeleton_uv(skel_arr, bg_rgb)

    return {
        "schema_version": "1.0.0",
        "source_name": image_path.name,
        "dimensions_px": [orig_w, orig_h],
        "aspect_ratio": round(aspect, 3),
        "estimated_layout_class": layout_class,
        "background": {
            "hex": bg_hex,
            "is_light_background": bg_lum > 0.70,
            "whitespace_ratio": round(whitespace_ratio, 4),
        },
        "visual_rhythm": {
            "estimated_horizontal_bands": est_cols,
            "estimated_vertical_bands": est_rows,
            "edge_density": round(edge_density, 4),
            "style_hint": "minimal_vector_or_clean_schematic" if edge_density < 0.08 else "detailed_3d_or_dense_diagram",
        },
        "dominant_palette": palette,
        "palette_cvd_check": {
            "min_deuteranopia_delta_e": round(min_deut_de, 2) if min_deut_de != float("inf") else None,
            "min_protanopia_delta_e": round(min_prot_de, 2) if min_prot_de != float("inf") else None,
            "cvd_safe_recommended": cvd_safe,
        },
        "layout_skeleton": layout_skeleton,
        "non_copying_notice": "Design grammar brief only. Reuse layout rhythm, whitespace ratio, and tone strategy; NEVER copy scientific structures, data, or wording from reference figures.",
    }


def extract_layout_skeleton(
    image_path: Path,
    *,
    canvas_preset: str = "nature_double",
    max_colors: int = 5,
) -> Dict[str, Any]:
    """Extract a clean non-overlapping `free_canvas` FlowSpec layout skeleton in mm (zero pixel copying).

    Uses morphological foreground segmentation and recursive XY whitespace-gutter splitting
    to map panel boxes onto `canvas_preset` millimeters, paired with a CVD-safe color palette.
    """
    if not isinstance(canvas_preset, str) or re.search(r"[\x00-\x1f\x7f-\x9f]", canvas_preset):
        raise ValueError(
            f"Unsupported canvas_preset {canvas_preset!r}; choose from {sorted(_CANVAS_PRESETS)} "
            "or any SciFigureAtlas journal (e.g. 'cell_single', 'jacs_double', 'am_single')"
        )
    from sci_fig.flow_specs import resolve_canvas_preset_mm

    try:
        cw_ch = resolve_canvas_preset_mm(canvas_preset)
    except ValueError as exc:
        raise ValueError(
            f"Unsupported canvas_preset {canvas_preset!r}; choose from {sorted(_CANVAS_PRESETS)} "
            "or any SciFigureAtlas journal (e.g. 'cell_single', 'jacs_double', 'am_single')"
        ) from exc
    image_path = Path(image_path)
    brief = analyze_reference_image(image_path, max_colors=max_colors)
    cw, ch = cw_ch

    skel = brief["layout_skeleton"]
    uv_panels = list(skel["panels"])
    hero_idx = skel["hero_panel_index"]

    if not uv_panels:
        uv_panels = [
            {"id": "panel_a", "panel_letter": "a", "bbox_uv": [0.05, 0.05, 0.90, 0.84], "area_fraction": 0.756}
        ]
        hero_idx = 0

    margin_floor = 2.0
    panels_mm: List[Dict[str, Any]] = []
    steps: List[Dict[str, Any]] = []
    overlays: List[Dict[str, Any]] = []

    for idx, panel in enumerate(uv_panels):
        u, v, wu, hu = panel["bbox_uv"]
        x0 = max(margin_floor, min(cw - margin_floor - 4.0, round(u * cw, 1)))
        y0 = max(margin_floor, min(ch - margin_floor - 4.0, round(v * ch, 1)))
        x1 = max(x0 + 4.0, min(cw - margin_floor, round((u + wu) * cw, 1)))
        y1 = max(y0 + 4.0, min(ch - margin_floor, round((v + hu) * ch, 1)))
        pw = round(x1 - x0, 1)
        ph = round(y1 - y0, 1)
        pid = panel["id"]
        letter = panel["panel_letter"]

        panels_mm.append(
            {
                "id": pid,
                "panel_letter": letter,
                "x_mm": x0,
                "y_mm": y0,
                "w_mm": pw,
                "h_mm": ph,
                "is_hero": idx == hero_idx,
            }
        )
        steps.append(
            {
                "id": pid,
                "unit": "mm",
                "x": x0,
                "y": y0,
                "w": pw,
                "h": ph,
                "z_index": idx,
                "chrome": "none",
                "label_position": "none",
                "asset": {
                    "model": "image",
                    "image_file": f"{pid}.png",
                    "source_kind": "external_figure",
                    "evidence_type": "schematic",
                    "fit": "contain",
                },
            }
        )
        overlays.append(
            {
                "id": f"slot_{letter}",
                "type": "box",
                "unit": "mm",
                "z_index": 10,
                "pos": [x0, y0],
                "w": pw,
                "h": ph,
                "color": "#CBD5E1",
                "width_pt": 0.6,
                "dashed": True,
            }
        )
        overlays.append(
            {
                "id": f"letter_{letter}",
                "type": "text",
                "unit": "mm",
                "z_index": 20,
                "pos": [round(min(cw - 3.0, x0 + 2.5), 1), round(min(ch - 3.0, y0 + 3.2), 1)],
                "text": letter,
                "font_size_pt": 11,
                "bold": True,
                "color": "#1E293B",
            }
        )

    from sci_fig.compositor.canvas_layout import _parts as _canvas_parts
    from sci_fig.compositor.layout_guard import boxes_overlap as _boxes_overlap
    from sci_fig.compositor.open_canvas import mark_bounds as _mark_bounds

    extracted_hexes = [p["hex"] for p in brief["dominant_palette"]]
    safe_palette, safe_cvd_check = _build_cvd_safe_palette(extracted_hexes, max_colors=max_colors)

    legend_entries = [
        {"kind": "swatch", "label": f"Series {i + 1}", "color": hx}
        for i, hx in enumerate(safe_palette)
    ]

    def _measure_legend(
        lx: float, ly: float, n_cols: int, pt: float
    ) -> Tuple[float, float, List[Tuple[float, float, float, float]]]:
        probe = {
            "id": "palette_legend",
            "type": "legend",
            "x_mm": lx,
            "y_mm": ly,
            "z_index": 20,
            "cols": n_cols,
            "font_size_pt": pt,
            "entries": legend_entries,
            "bg_color": "#FFFFFF",
            "border_color": "#CBD5E1",
            "corner_radius_mm": 1.0,
        }
        parts = list(_canvas_parts(probe, "Arial", {}))
        max_x, max_y = lx, ly
        text_bbs: List[Tuple[float, float, float, float]] = []
        for part in parts:
            if part["type"] == "box":
                max_x = max(max_x, float(part["x_mm"]) + float(part["w_mm"]))
                max_y = max(max_y, float(part["y_mm"]) + float(part["h_mm"]))
            elif part.get("text"):
                bb = _mark_bounds(part, "Arial")
                text_bbs.append(bb)
                max_x = max(max_x, bb[2])
                max_y = max(max_y, bb[3])
        return max_x - lx, max_y - ly, text_bbs

    avail_w = max(10.0, cw - 2.0 * margin_floor)
    avail_h = max(8.0, ch - 2.0 * margin_floor)
    n_entries = max(1, len(legend_entries))
    chosen_cols = min(4, n_entries)
    chosen_pt = 7.5 if cw <= 100.0 else 8.5
    leg_w, leg_h, _ = _measure_legend(0.0, 0.0, chosen_cols, chosen_pt)
    if leg_w > avail_w or leg_h > avail_h:
        found_fit = False
        for pt_cand in ((7.5, 7.0) if cw <= 100.0 else (8.5, 7.5, 7.0)):
            for cols_cand in range(min(4, n_entries), 0, -1):
                tw, th, _ = _measure_legend(0.0, 0.0, cols_cand, pt_cand)
                if tw <= avail_w and th <= avail_h:
                    chosen_cols, chosen_pt, leg_w, leg_h = cols_cand, pt_cand, tw, th
                    found_fit = True
                    break
            if found_fit:
                break
        if not found_fit:
            chosen_pt = 7.0
            chosen_cols = 1
            leg_w, leg_h, _ = _measure_legend(0.0, 0.0, chosen_cols, chosen_pt)

    leg_u, leg_v, _leg_w, _leg_h = skel["suggested_legend_zone_uv"]
    max_x = max(margin_floor, math.floor((cw - margin_floor - leg_w) * 10.0) / 10.0)
    max_y = max(margin_floor, math.floor((ch - margin_floor - leg_h) * 10.0) / 10.0)
    base_x = round(max(margin_floor, min(max_x, leg_u * cw)), 1)
    base_y = round(max(margin_floor, min(max_y, leg_v * ch)), 1)

    existing_text_bbs = [
        _mark_bounds({**ov, "x_mm": ov["pos"][0], "y_mm": ov["pos"][1]}, "Arial")
        for ov in overlays
        if ov.get("type") == "text"
    ]
    candidates = [
        (base_x, base_y),
        (margin_floor, max_y),
        (max_x, max_y),
        (round((margin_floor + max_x) * 0.5, 1), max_y),
        (max_x, margin_floor),
        (round((margin_floor + max_x) * 0.5, 1), margin_floor),
    ]
    leg_x, leg_y = base_x, base_y
    for cx, cy in candidates:
        cx_c = round(max(margin_floor, min(max_x, cx)), 1)
        cy_c = round(max(margin_floor, min(max_y, cy)), 1)
        _, _, leg_bbs = _measure_legend(cx_c, cy_c, chosen_cols, chosen_pt)
        if not any(_boxes_overlap(lb, eb, pad=0.2) for lb in leg_bbs for eb in existing_text_bbs):
            leg_x, leg_y = cx_c, cy_c
            break

    overlays.append(
        {
            "id": "palette_legend",
            "type": "legend",
            "unit": "mm",
            "z_index": 20,
            "pos": [leg_x, leg_y],
            "cols": chosen_cols,
            "font_size_pt": chosen_pt,
            "entries": legend_entries,
            "bg_color": "#FFFFFF",
            "border_color": "#CBD5E1",
            "corner_radius_mm": 1.0,
        }
    )

    flow_spec: Dict[str, Any] = {
        "title": f"Layout skeleton inspired by {image_path.stem} (replace with original content)",
        "layout": "free_canvas",
        "canvas_preset": canvas_preset,
        "canvas": [cw, ch],
        "style": "flat",
        "font_family": "Arial",
        "steps": steps,
        "overlays": overlays,
    }

    return {
        "schema_version": "1.0.0",
        "source_name": image_path.name,
        "canvas_preset": canvas_preset,
        "canvas_mm": {"width": cw, "height": ch},
        "layout_skeleton": skel,
        "panels_mm": panels_mm,
        "palette": safe_palette,
        "palette_cvd_check": safe_cvd_check,
        "flow_spec": flow_spec,
        "non_copying_notice": (
            "Layout skeleton geometry and CVD-safe palette only (ZERO pixels copied). "
            "Replace each panel_*.png placeholder with your own renders, SVGs, or data plots."
        ),
    }


def write_layout_skeleton_yaml(skeleton: Dict[str, Any], out_path: Path) -> Path:
    """Write a comment-ready `free_canvas` FlowSpec YAML skeleton to `out_path`."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    flow_spec = skeleton["flow_spec"] if "flow_spec" in skeleton else skeleton
    palette = skeleton.get("palette", [])
    source_name = skeleton.get("source_name", "reference")
    preset = skeleton.get("canvas_preset", flow_spec.get("canvas_preset", "nature_double"))
    panel_count = len(flow_spec.get("steps", []))

    header_lines = [
        f"# Free-canvas layout skeleton extracted from: {source_name}",
        f"# Target preset: {preset} | Detected panels: {panel_count}",
        f"# CVD-safe palette: {', '.join(palette)}" if palette else "# CVD-safe palette: see legend overlay",
        "# ZERO pixels copied. Replace panel_*.png assets with your own renders, SVGs, or experimental plots.",
        "",
    ]
    body = yaml.safe_dump(flow_spec, sort_keys=False, allow_unicode=True)
    out.write_text("\n".join(header_lines) + body, encoding="utf-8")
    return out
