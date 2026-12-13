"""Deterministic quantitative reference figure analyzer (design grammar extraction, zero pixel copying).

Composites transparent RGBA reference images over white before analysis so hidden RGB values
under transparent pixels never distort whitespace, background, or palette extraction, and checks
BOTH Deuteranopia and Protanopia CVD safety.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image
from scipy.cluster.vq import kmeans2

from sci_fig.validation.color_audit import delta_e_lab, relative_luminance, simulate_cvd_hex, srgb01_to_hex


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


def analyze_reference_image(image_path: Path, max_colors: int = 5) -> Dict[str, Any]:
    """Extract quantitative visual grammar from a reference scientific figure image.

    Produces a structured `reference_style_brief` (aspect ratio, whitespace ratio, dominant
    chromatic palette + dual Deuteranopia/Protanopia CVD safety assessment, panel rhythm hints)
    without copying scientific content.
    """
    if not image_path.exists():
        raise FileNotFoundError(f"Reference image not found: {image_path}")

    with Image.open(image_path) as im:
        orig_w, orig_h = im.size
        rgba = im.convert("RGBA")
        # Composite transparent pixels cleanly onto white paper background before discarding alpha!
        white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        composited = Image.alpha_composite(white_bg, rgba).convert("RGB")
        composited.thumbnail((256, 256), Image.Resampling.LANCZOS)
        arr = np.asarray(composited, dtype=np.float64)

    h, w, _ = arr.shape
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
        "non_copying_notice": "Design grammar brief only. Reuse layout rhythm, whitespace ratio, and tone strategy; NEVER copy scientific structures, data, or wording from reference figures.",
    }
