"""Non-destructive in-memory preprocessing and pseudo-text residue detection for external images.

All operations operate strictly on in-memory PIL Image objects and NEVER modify source files on disk.
Authentic experimental/microscopy images (`evidence_type == "data_derived"`) are strictly blocked
from automatic pixel-mutating operations (`auto_trim`, `remove_bg`, `match_exposure`).
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
from PIL import Image

from sci_fig._optional_deps import has_optional, require_optional

REMOVE_BG_MODES = frozenset({"none", "white", "edge"})
MATCH_EXPOSURE_MODES = frozenset({"none", "auto"})


def active_pixel_mutation_options(params: Optional[Mapping[str, Any]]) -> List[str]:
    """Return sorted names of active automatic pixel-mutating options on external_image params."""
    if not isinstance(params, Mapping):
        return []
    active: List[str] = []
    if bool(params.get("auto_trim", False)):
        active.append("auto_trim=true")
    remove_bg = str(params.get("remove_bg", "none") or "none")
    if remove_bg != "none":
        active.append(f"remove_bg={remove_bg!r}")
    match_exposure = str(params.get("match_exposure", "none") or "none")
    if match_exposure != "none":
        active.append(f"match_exposure={match_exposure!r}")
    return active


def has_pixel_mutation_options(params: Optional[Mapping[str, Any]]) -> bool:
    """Return True if any non-default pixel-mutating preprocessing option is requested."""
    return bool(active_pixel_mutation_options(params))


def data_derived_mutation_error(
    params: Optional[Mapping[str, Any]],
    evidence_type: Optional[str],
    *,
    node_id: Optional[str] = None,
) -> Optional[str]:
    """Return hard-guard error string if `data_derived` image requests pixel mutation, else None."""
    if evidence_type != "data_derived":
        return None
    active = active_pixel_mutation_options(params)
    if not active:
        return None
    target = f" external_image '{node_id}'" if node_id else ""
    return (
        f"DATA_DERIVED_PIXEL_MUTATION_BLOCKED{target}: authentic experimental/microscopy images "
        f"(evidence_type='data_derived') cannot apply automatic pixel mutation ({', '.join(active)}); "
        "only explicit crop_uv is permitted. Switch evidence_type to 'schematic' if this is a diagram or 3D render."
    )


def remove_background_floodfill(
    image: Image.Image,
    *,
    mode: str = "white",
    tolerance: float = 24.0,
    feather_px: int = 1,
) -> Image.Image:
    """Border-connected flood-fill background removal preserving interior white cavities.

    Uses 4-connected component labeling from image edges so enclosed interior regions
    (e.g., white cavities, text boxes, hollow cores) are never erased, and applies
    gentle 1 px alpha feathering strictly on foreground boundary pixels adjacent to
    removed background.
    """
    if mode not in REMOVE_BG_MODES:
        raise ValueError(f"Invalid remove_bg mode {mode!r}; choose from {sorted(REMOVE_BG_MODES)}")
    if mode == "none":
        return image.copy()
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)):
        raise ValueError(f"bg_tolerance must be a number in [1, 100], got {tolerance!r}")
    tol = float(tolerance)
    if not (1.0 <= tol <= 100.0):
        raise ValueError(f"bg_tolerance must be in [1, 100], got {tolerance!r}")

    rgba = image.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.float32)
    h, w, _ = arr.shape
    if h == 0 or w == 0:
        return rgba

    rgb = arr[:, :, :3]
    alpha = arr[:, :, 3]

    if mode == "white":
        target_rgb = np.array([255.0, 255.0, 255.0], dtype=np.float32)
    else:
        border_rgba = np.concatenate(
            [arr[0, :, :], arr[-1, :, :], arr[:, 0, :], arr[:, -1, :]],
            axis=0,
        )
        opaque_border = border_rgba[border_rgba[:, 3] > 10.0][:, :3]
        if len(opaque_border) > 0:
            target_rgb = np.median(opaque_border, axis=0).astype(np.float32)
        else:
            target_rgb = np.median(border_rgba[:, :3], axis=0).astype(np.float32)

    dist = np.linalg.norm(rgb - target_rgb.reshape(1, 1, 3), axis=-1)
    candidate = (dist <= tol) | (alpha <= 5.0)

    ndimage = require_optional(
        "scipy.ndimage",
        extra="analysis",
        feature="flood-fill background removal (remove_bg)",
    )
    # 4-connectivity ensures diagonal foreground outlines seal interior cavities cleanly.
    conn4 = ndimage.generate_binary_structure(2, 1)
    labeled, _ = ndimage.label(candidate, structure=conn4)

    border_labels = set(np.unique(labeled[0, :]).tolist())
    border_labels.update(np.unique(labeled[-1, :]).tolist())
    border_labels.update(np.unique(labeled[:, 0]).tolist())
    border_labels.update(np.unique(labeled[:, -1]).tolist())
    border_labels.discard(0)

    if not border_labels:
        return rgba

    bg_mask = np.isin(labeled, list(border_labels))
    out = arr.copy()
    out[bg_mask, 3] = 0.0

    # Gentle 1 px alpha feathering strictly on foreground boundary pixels touching bg_mask.
    if feather_px >= 1:
        boundary = (~bg_mask) & ndimage.binary_dilation(bg_mask, structure=conn4, iterations=1)
        if np.any(boundary):
            fg_float = (~bg_mask).astype(np.float32)
            # 3x3 neighborhood foreground coverage for soft geometric anti-aliasing
            local_cov = ndimage.uniform_filter(fg_float, size=3, mode="nearest")
            # Color-distance ramp softens white-fringed anti-aliased pixels near tolerance threshold
            color_ramp = np.clip((dist - tol) / max(1.0, tol * 1.5), 0.15, 1.0)
            # Combine color ramp with subtle coverage feathering so hard edges stay crisp (~0.85+)
            # while fringed anti-aliased pixels taper cleanly without interior alpha loss.
            geom_feather = np.clip(0.55 + 0.55 * local_cov, 0.55, 1.0)
            feather_factor = np.minimum(color_ramp, geom_feather)
            out[boundary, 3] = np.clip(alpha[boundary] * feather_factor[boundary], 0.0, 255.0)

    return Image.fromarray(np.round(out).clip(0, 255).astype(np.uint8), mode="RGBA")


def auto_trim_image(
    image: Image.Image,
    *,
    pad_px: int = 2,
    tolerance: float = 12.0,
) -> Image.Image:
    """Trim uniform outer whitespace/border or transparent margin while preserving `pad_px`."""
    if isinstance(pad_px, bool) or not isinstance(pad_px, int) or not (0 <= pad_px <= 64):
        raise ValueError(f"pad_px must be an integer in [0, 64], got {pad_px!r}")

    rgba = image.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.float32)
    h, w, _ = arr.shape
    if h == 0 or w == 0:
        return image.copy()

    alpha = arr[:, :, 3]
    border_alpha = np.concatenate([alpha[0, :], alpha[-1, :], alpha[:, 0], alpha[:, -1]])
    has_transparent_border = float(np.mean(border_alpha <= 8.0)) > 0.25

    if has_transparent_border:
        fg_mask = alpha > 8.0
    else:
        rgb = arr[:, :, :3]
        border_rgb = np.concatenate(
            [rgb[0, :, :], rgb[-1, :, :], rgb[:, 0, :], rgb[:, -1, :]],
            axis=0,
        )
        bg_rgb = np.median(border_rgb, axis=0)
        dist = np.linalg.norm(rgb - bg_rgb.reshape(1, 1, 3), axis=-1)
        fg_mask = dist > float(tolerance)

    ys, xs = np.nonzero(fg_mask)
    if xs.size == 0 or ys.size == 0:
        return image.copy()

    left = max(0, int(xs.min()) - pad_px)
    top = max(0, int(ys.min()) - pad_px)
    right = min(w, int(xs.max()) + 1 + pad_px)
    bottom = min(h, int(ys.max()) + 1 + pad_px)
    if left >= right or top >= bottom:
        return image.copy()

    return image.crop((left, top, right, bottom))


def match_exposure_image(
    image: Image.Image,
    *,
    mode: str = "auto",
) -> Image.Image:
    """Gentle deterministic luminance/contrast normalization on opaque foreground pixels."""
    if mode not in MATCH_EXPOSURE_MODES:
        raise ValueError(f"Invalid match_exposure mode {mode!r}; choose from {sorted(MATCH_EXPOSURE_MODES)}")
    if mode == "none":
        return image.copy()

    rgba = image.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.float32)
    alpha = arr[:, :, 3]
    fg_mask = alpha > 16.0
    if int(np.count_nonzero(fg_mask)) < 16:
        return image.copy()

    rgb = arr[:, :, :3]
    lum = 0.2126 * rgb[:, :, 0] + 0.7152 * rgb[:, :, 1] + 0.0722 * rgb[:, :, 2]
    fg_lum = lum[fg_mask]
    p5, p50, p95 = [float(v) for v in np.percentile(fg_lum, [5.0, 50.0, 95.0])]
    span = p95 - p5

    if span < 4.0:
        # Flat/single-tone subject: apply only a tiny bounded luminance nudge if very dim/bright.
        target_mid = float(np.clip(p50, 70.0, 210.0))
        if abs(target_mid - p50) < 1.0:
            return image.copy()
        gain = float(np.clip((target_mid + 8.0) / (p50 + 8.0), 0.85, 1.25))
        out_rgb = np.clip(rgb * gain, 0.0, 255.0)
    else:
        # Target clean publication tonal envelope [24, 232] with bounded gain to avoid clipping.
        raw_gain = (232.0 - 24.0) / max(12.0, span)
        gain = float(np.clip(1.0 + 0.60 * (raw_gain - 1.0), 0.78, 1.32))
        target_mid = 132.0
        new_mid = p50 * gain
        offset = float(np.clip(0.45 * (target_mid - new_mid), -24.0, 24.0))
        # Apply linear luminance gain+offset with soft highlight preservation
        lum_new = np.clip(lum * gain + offset, 0.0, 255.0)
        # Blend per-pixel scale factor gently so hue/chroma stay natural
        scale = np.where(lum > 4.0, lum_new / np.maximum(lum, 4.0), 1.0)
        scale = np.clip(scale, 0.65, 1.45)
        out_rgb = rgb * scale[:, :, None] + np.where(lum <= 4.0, max(0.0, offset) * 0.4, 0.0)[:, :, None]
        # Soft shoulder roll-off above 240 to prevent hard highlight clipping
        over = out_rgb > 240.0
        if np.any(over):
            out_rgb = np.where(over, 240.0 + 15.0 * np.tanh((out_rgb - 240.0) / 25.0), out_rgb)
        out_rgb = np.clip(out_rgb, 0.0, 255.0)

    out = arr.copy()
    out[fg_mask, :3] = out_rgb[fg_mask]
    out_img = Image.fromarray(np.round(out).clip(0, 255).astype(np.uint8), mode="RGBA")
    return out_img if image.mode == "RGBA" else out_img.convert(image.mode)


def apply_image_prep(
    image: Image.Image,
    params: Optional[Mapping[str, Any]],
    *,
    evidence_type: str = "schematic",
) -> Tuple[Image.Image, bool]:
    """Apply requested non-destructive preprocessing in memory, enforcing the evidence-tier guard.

    Returns `(processed_image, was_mutated)`. When no preprocessing option is enabled,
    returns `(image, False)` untouched.
    """
    err = data_derived_mutation_error(params, evidence_type)
    if err is not None:
        raise ValueError(err)

    if not has_pixel_mutation_options(params):
        return image, False

    assert params is not None
    out = image
    remove_bg = str(params.get("remove_bg", "none") or "none")
    bg_tol = params.get("bg_tolerance", 24.0)
    if remove_bg != "none":
        out = remove_background_floodfill(out, mode=remove_bg, tolerance=bg_tol, feather_px=1)

    if bool(params.get("auto_trim", False)):
        pad_px = params.get("pad_px", 2)
        out = auto_trim_image(out, pad_px=pad_px)

    match_exp = str(params.get("match_exposure", "none") or "none")
    if match_exp != "none":
        out = match_exposure_image(out, mode=match_exp)

    return out, True


def _extract_glyph_candidates(
    mask: np.ndarray,
    grad_mag: np.ndarray,
    h: int,
    w: int,
    ndimage: Any = None,
) -> List[Tuple[int, int, int, int]]:
    """Extract stroke-like glyph bounding boxes (x0, y0, x1, y1) from a binary contrast mask."""
    if ndimage is None:
        ndimage = require_optional(
            "scipy.ndimage",
            extra="analysis",
            feature="raster text-residue detection",
        )
    conn8 = np.ones((3, 3), dtype=int)
    labeled, count = ndimage.label(mask, structure=conn8)
    if count == 0:
        return []

    slices = ndimage.find_objects(labeled)
    min_h = max(5, int(round(h * 0.008)))
    max_h = max(16, int(round(h * 0.14)))
    max_w = max(20, int(round(w * 0.14)))
    conn4 = ndimage.generate_binary_structure(2, 1)

    boxes: List[Tuple[int, int, int, int]] = []
    for idx, sl in enumerate(slices, start=1):
        if sl is None:
            continue
        ys, xs = sl
        y0, y1 = int(ys.start), int(ys.stop)
        x0, x1 = int(xs.start), int(xs.stop)
        ch = y1 - y0
        cw = x1 - x0
        if ch < min_h or ch > max_h or cw < 2 or cw > max_w:
            continue
        aspect = cw / float(ch)
        if not (0.10 <= aspect <= 3.6):
            continue

        comp = labeled[y0:y1, x0:x1] == idx
        area = int(np.count_nonzero(comp))
        box_area = ch * cw
        if area < 8:
            continue
        fill_ratio = area / float(box_area)
        if fill_ratio < 0.08 or (fill_ratio > 0.86 and cw > 4):
            continue

        # Boundary crispness + thin-stroke check (rejects smooth shading blobs & solid disks).
        eroded = ndimage.binary_erosion(comp, structure=conn4, border_value=0)
        boundary = comp & ~eroded
        b_px = int(np.count_nonzero(boundary))
        if b_px < 6:
            continue
        mean_half_stroke = area / float(b_px)
        if min(cw, ch) >= 9 and mean_half_stroke > max(3.6, 0.24 * ch):
            continue

        edge_strength = float(np.mean(grad_mag[y0:y1, x0:x1][boundary]))
        if edge_strength < 20.0:
            continue

        boxes.append((x0, y0, x1, y1))
    return boxes


def _cluster_text_lines(
    boxes: List[Tuple[int, int, int, int]],
    mask: np.ndarray,
    gray: np.ndarray,
    grad_mag: np.ndarray,
    h: int,
    w: int,
) -> List[Dict[str, Any]]:
    """Group horizontally aligned glyph candidates into suspected text-line regions."""
    if len(boxes) < 5:
        return []

    n = len(boxes)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj

    # Sort by horizontal start to prune pair comparisons cleanly.
    order = sorted(range(n), key=lambda idx: (boxes[idx][0], boxes[idx][1]))
    sorted_boxes = [boxes[i] for i in order]

    for i in range(n):
        x0a, y0a, x1a, y1a = sorted_boxes[i]
        ha = y1a - y0a
        yca = 0.5 * (y0a + y1a)
        max_reach = x1a + max(18.0, 2.2 * ha)
        for j in range(i + 1, n):
            x0b, y0b, x1b, y1b = sorted_boxes[j]
            if x0b > max_reach:
                break
            hb = y1b - y0b
            ycb = 0.5 * (y0b + y1b)
            h_max = max(ha, hb)
            h_min = min(ha, hb)
            if h_min / float(h_max) < 0.42:
                continue
            if abs(yca - ycb) > 0.52 * h_max:
                continue
            gap_x = x0b - x1a
            if gap_x < -0.25 * h_max or gap_x > 1.85 * h_max:
                continue
            union(i, j)

    groups: Dict[int, List[Tuple[int, int, int, int]]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(sorted_boxes[i])

    regions: List[Dict[str, Any]] = []
    for members in groups.values():
        if len(members) < 5:
            continue
        gx0 = min(b[0] for b in members)
        gy0 = min(b[1] for b in members)
        gx1 = max(b[2] for b in members)
        gy1 = max(b[3] for b in members)
        gw = gx1 - gx0
        gh = gy1 - gy0
        if gh <= 0 or gw <= 0:
            continue

        heights = np.array([b[3] - b[1] for b in members], dtype=np.float32)
        med_h = float(np.median(heights))
        if gw < max(2.2 * gh, 2.8 * med_h):
            continue

        # Height consistency across the run (text lines share consistent cap/x-height).
        in_band = float(np.mean((heights >= 0.50 * med_h) & (heights <= 1.75 * med_h)))
        if in_band < 0.60:
            continue

        # Baseline / cap-line alignment: real text glyphs align horizontally unlike 3D mesh texture.
        ys0 = np.array([b[1] for b in members], dtype=np.float32)
        ys1 = np.array([b[3] for b in members], dtype=np.float32)
        base_std = float(np.std(ys1)) / max(1.0, med_h)
        top_std = float(np.std(ys0)) / max(1.0, med_h)
        if min(base_std, top_std) > 0.28:
            continue

        # Horizontal stroke transition density along the vertical middle band of the line.
        band_y0 = gy0 + max(0, int(round(gh * 0.25)))
        band_y1 = max(band_y0 + 1, gy1 - int(round(gh * 0.25)))
        band = mask[band_y0:band_y1, gx0:gx1]
        if band.size == 0:
            continue
        transitions = np.sum(np.abs(np.diff(band.astype(np.int8), axis=1)), axis=1)
        med_transitions = float(np.median(transitions))
        trans_per_char = med_transitions / max(1.0, gw / max(1.0, med_h))
        if med_transitions < 8.0 or trans_per_char < 1.1:
            continue

        # Local contrast, background uniformity, crisp stroke gradient, and clean above/below margins.
        patch = gray[gy0:gy1, gx0:gx1]
        pmask = mask[gy0:gy1, gx0:gx1]
        pgrad = grad_mag[gy0:gy1, gx0:gx1]
        fg_vals = patch[pmask]
        bg_vals = patch[~pmask]
        if fg_vals.size < 12 or bg_vals.size < 12:
            continue
        contrast = abs(float(np.median(fg_vals)) - float(np.median(bg_vals)))
        bg_std = float(np.std(bg_vals))
        edge_p85 = float(np.percentile(pgrad, 85))
        if contrast < 68.0 or bg_std > 22.0 or edge_p85 < 60.0:
            continue

        pad_y = max(2, gh // 3)
        above = mask[max(0, gy0 - pad_y):gy0, gx0:gx1]
        below = mask[gy1:min(h, gy1 + pad_y), gx0:gx1]
        vert_bleed = 0.5 * (float(np.mean(above)) if above.size else 0.0) + 0.5 * (
            float(np.mean(below)) if below.size else 0.0
        )
        if vert_bleed > 0.055:
            continue

        score = min(
            0.98,
            0.48
            + 0.045 * min(10, len(members))
            + 0.12 * min(1.0, in_band)
            + 0.08 * min(1.0, trans_per_char / 2.5),
        )
        regions.append(
            {
                "bbox_uv": [
                    round(gx0 / float(w), 4),
                    round(gy0 / float(h), 4),
                    round(gx1 / float(w), 4),
                    round(gy1 / float(h), 4),
                ],
                "confidence": round(float(score), 3),
            }
        )
    return regions


def _merge_overlapping_regions(regions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge duplicate/overlapping UV regions across polarities and sort deterministically."""
    if not regions:
        return []
    ordered = sorted(regions, key=lambda r: (r["bbox_uv"][1], r["bbox_uv"][0]))
    merged: List[Dict[str, Any]] = []
    for reg in ordered:
        u0, v0, u1, v1 = reg["bbox_uv"]
        conf = reg["confidence"]
        did_merge = False
        for existing in merged:
            eu0, ev0, eu1, ev1 = existing["bbox_uv"]
            inter_w = max(0.0, min(u1, eu1) - max(u0, eu0))
            inter_h = max(0.0, min(v1, ev1) - max(v0, ev0))
            if inter_w > 0.0 and inter_h > 0.0:
                existing["bbox_uv"] = [
                    round(min(u0, eu0), 4),
                    round(min(v0, ev0), 4),
                    round(max(u1, eu1), 4),
                    round(max(v1, ev1), 4),
                ]
                existing["confidence"] = round(max(existing["confidence"], conf), 3)
                did_merge = True
                break
        if not did_merge:
            merged.append({"bbox_uv": [u0, v0, u1, v1], "confidence": conf})
    return merged


def detect_text_residue(image: Image.Image) -> Dict[str, Any]:
    """Detect suspicious baked-in text or pseudo-text label clusters in a raster image.

    Uses deterministic local-contrast stroke extraction, connected-component glyph
    geometry filtering, and horizontal stroke-band transition density analysis.
    """
    _skipped_payload = {
        "suspected": False,
        "regions": [],
        "warning": None,
        "skipped": True,
        "skipped_reason": "scipy not installed; install sci-drawing-workflow[analysis] to enable raster text-residue detection",
    }
    if not has_optional("scipy"):
        return _skipped_payload
    try:
        ndimage = require_optional(
            "scipy.ndimage",
            extra="analysis",
            feature="raster text-residue detection",
        )
    except RuntimeError:
        return _skipped_payload

    rgba = image.convert("RGBA")
    bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    rgb = Image.alpha_composite(bg, rgba).convert("RGB")
    if min(rgb.size) < 48:
        return {"suspected": False, "regions": [], "warning": None}

    work = rgb.copy()
    work.thumbnail((800, 800), Image.Resampling.LANCZOS)
    arr = np.asarray(work, dtype=np.float32)
    h, w, _ = arr.shape
    gray = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]

    # Local background subtraction isolates strokes regardless of smooth illumination gradients.
    win = max(15, min(35, (min(h, w) // 16) | 1))
    local_bg = ndimage.uniform_filter(gray, size=win, mode="nearest")
    diff = gray - local_bg

    gx = np.abs(np.diff(gray, axis=1, append=gray[:, -1:]))
    gy = np.abs(np.diff(gray, axis=0, append=gray[-1:, :]))
    grad_mag = gx + gy

    regions: List[Dict[str, Any]] = []
    for mask in (diff < -24.0, diff > 24.0):
        if int(np.count_nonzero(mask)) < 32:
            continue
        boxes = _extract_glyph_candidates(mask, grad_mag, h, w, ndimage=ndimage)
        regions.extend(_cluster_text_lines(boxes, mask, gray, grad_mag, h, w))

    merged = _merge_overlapping_regions(regions)
    suspected = len(merged) > 0
    warning: Optional[str] = None
    if suspected:
        warning = (
            f"Detected {len(merged)} suspected baked-in raster text or pseudo-text region(s). "
            "Prefer clean text-free raster/3D baseplates and place editable labels via free_canvas overlays."
        )
    return {
        "suspected": suspected,
        "regions": merged,
        "warning": warning,
    }
