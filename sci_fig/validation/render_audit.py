"""Deterministic pixel-level 3D asset render auditor:
- Strict project assets/ directory & file boundary enforcement (shared with L5 publication_audit)
- W3C PNG-3 full-stream chunk verification (CRC32 + mandatory IEND + pre/post-IDAT tEXt/iTXt/zTXt detection)
- Linearized relative luminance (IEC 61966-2-1 sRGB -> linear RGB)
- Framing/border-clipping, exposure, alpha background, and LIVE recomputed 3D->2D anchor + strict Oracle parity
"""
from __future__ import annotations

import math
import json
import struct
import zlib
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

from sci_fig.backends.molecule_adapter import resolve_anchor_local_3d
from sci_fig.projection import project_anchor_to_uv
from sci_fig.validation.color_audit import srgb_to_linear

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_TEXT_CHUNKS = {b"tEXt", b"iTXt", b"zTXt"}
_UV_TOL = Decimal("0.002")


def _inspection_foreground(rgba: np.ndarray) -> np.ndarray:
    """Return a conservative foreground mask for transparent or flattened figures."""
    rgb = rgba[:, :, :3].astype(np.int16)
    alpha = rgba[:, :, 3]
    # Alpha is authoritative for transparent deliverables. For flattened PNGs,
    # retain pixels that differ materially from a white/near-white page.
    if np.all(alpha >= 248):
        h, w = rgb.shape[:2]
        corners = np.concatenate((rgb[: max(1, h // 20), : max(1, w // 20)].reshape(-1, 3),
                                  rgb[: max(1, h // 20), -max(1, w // 20):].reshape(-1, 3),
                                  rgb[-max(1, h // 20):, : max(1, w // 20)].reshape(-1, 3),
                                  rgb[-max(1, h // 20):, -max(1, w // 20):].reshape(-1, 3)))
        background = np.median(corners, axis=0)
    else:
        background = np.array([255, 255, 255], dtype=np.int16)
    nonwhite = np.max(np.abs(rgb - background), axis=2) > 10
    nongray = np.max(rgb, axis=2) - np.min(rgb, axis=2) > 8
    return (alpha > 8) & ((alpha < 248) | nonwhite | nongray)


def inspect_render_image(image_path: Path, output_dir: Path) -> Dict[str, Any]:
    """Create a white/gray dual-background inspection board and pixel diagnostics.

    This is intentionally independent from the publication audit. It is a small
    final-artwork check that can be called by an agent after every build.
    """
    image_path = Path(image_path).resolve()
    output_dir = Path(output_dir).resolve()
    with Image.open(image_path) as source:
        source.load()
        raw_dpi = source.info.get("dpi")
        if isinstance(raw_dpi, (tuple, list)) and len(raw_dpi) >= 2:
            dpi_value = [round(float(raw_dpi[0]), 2), round(float(raw_dpi[1]), 2)]
        else:
            dpi_value = None
        image = source.convert("RGBA")
        rgba = np.asarray(image, dtype=np.uint8)
    h, w = rgba.shape[:2]
    mask = _inspection_foreground(rgba)
    count = int(mask.sum())
    ys, xs = np.where(mask) if count else (np.array([], dtype=int), np.array([], dtype=int))
    bbox = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if count else None
    if count:
        bbox_area = max(0, bbox[2] - bbox[0]) * max(0, bbox[3] - bbox[1])
        occupancy = bbox_area / float(w * h)
        edge_margin = min(bbox[0], bbox[1], w - bbox[2], h - bbox[3])
        edge_hit_fraction = float(
            np.count_nonzero(mask[0, :]) + np.count_nonzero(mask[-1, :])
            + np.count_nonzero(mask[:, 0]) + np.count_nonzero(mask[:, -1])
        ) / float(max(1, 2 * w + 2 * h))
    else:
        occupancy, edge_margin, edge_hit_fraction = 0.0, min(w, h), 0.0

    issues: List[Dict[str, Any]] = []
    edge_clipped = bool(count and (edge_margin <= 1 or edge_hit_fraction > 0.001))
    if edge_clipped:
        issues.append({
            "code": "EDGE_CLIPPED",
            "severity": "error",
            "message_zh": "主体像素贴近画布边缘，可能发生裁切。",
            "message_en": "Foreground pixels touch the canvas edge and may be clipped.",
            "suggested_patch": "增大边距或缩小主体 / increase margin or reduce subject scale",
        })
    if count == 0:
        issues.append({
            "code": "NO_FOREGROUND",
            "severity": "error",
            "message_zh": "未检测到主体像素。",
            "message_en": "No foreground pixels were detected.",
            "suggested_patch": "检查透明度和导出文件 / check transparency and exported file",
        })
    elif occupancy < 0.06:
        issues.append({
            "code": "EXCESSIVE_WHITESPACE",
            "severity": "warning",
            "message_zh": f"主体占据画布约 {occupancy:.1%}，留白可能过多。",
            "message_en": f"Foreground occupies only {occupancy:.1%} of the canvas.",
            "suggested_patch": "适当放大主体或收紧画布 / enlarge the subject or tighten the canvas",
        })
    elif occupancy > 0.90:
        issues.append({
            "code": "OVERFULL_FRAME",
            "severity": "warning",
            "message_zh": f"主体占据画布约 {occupancy:.1%}，边距可能不足。",
            "message_en": f"Foreground occupies {occupancy:.1%} of the canvas and leaves little margin.",
            "suggested_patch": "缩小主体或增加画布边距 / reduce subject scale or add margin",
        })

    alpha = rgba[:, :, 3]
    transparent = bool(np.any(alpha < 248))
    if transparent and count:
        fg_rgb = rgba[mask, :3].astype(np.float32) / 255.0
        fg_a = (rgba[mask, 3:4].astype(np.float32) / 255.0)
        # Composite onto white (#FFFFFF) and light gray (#E5E7EB) before measuring
        # luminance contrast so faint low-alpha edges are scored honestly.
        white_bg = np.array([1.0, 1.0, 1.0], dtype=np.float32)
        gray_bg = np.array([229.0 / 255.0, 231.0 / 255.0, 235.0 / 255.0], dtype=np.float32)
        comp_w = fg_rgb * fg_a + white_bg * (1.0 - fg_a)
        comp_g = fg_rgb * fg_a + gray_bg * (1.0 - fg_a)
        lum_w = 0.2126 * comp_w[:, 0] + 0.7152 * comp_w[:, 1] + 0.0722 * comp_w[:, 2]
        lum_g = 0.2126 * comp_g[:, 0] + 0.7152 * comp_g[:, 1] + 0.0722 * comp_g[:, 2]
        bg_lum_g = float(0.2126 * gray_bg[0] + 0.7152 * gray_bg[1] + 0.0722 * gray_bg[2])
        white_contrast = float(np.mean(np.abs(1.0 - lum_w)))
        gray_contrast = float(np.mean(np.abs(bg_lum_g - lum_g)))
        if white_contrast < 0.035 or gray_contrast < 0.025:
            issues.append({
                "code": "TRANSPARENCY_CONTRAST",
                "severity": "warning",
                "message_zh": "透明素材在白底或浅灰底上对比度偏低。",
                "message_en": "Transparent artwork has low contrast on the white/gray inspection backgrounds.",
                "suggested_patch": "加深描边或调整颜色 / strengthen outlines or adjust colors",
            })
    else:
        white_contrast = gray_contrast = None

    # The board is deliberately simple and symmetric for a multimodal agent to read.
    target_w = 640
    scale = min(1.0, target_w / max(1, w))
    shown = image.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
    margin, gap, pad, header = 16, 16, 16, 34
    card_w = shown.width + pad * 2
    card_h = header + shown.height + pad
    board = Image.new("RGB", (margin * 2 + card_w * 2 + gap, margin * 2 + card_h), "#E2E8F0")
    draw = ImageDraw.Draw(board)
    for idx, (label, bg) in enumerate((("White background", "#FFFFFF"), ("Light gray background", "#E5E7EB"))):
        x = margin + idx * (card_w + gap)
        y = margin
        draw.rectangle((x, y, x + card_w - 1, y + card_h - 1), fill=bg)
        draw.text((x + pad, y + 10), label, fill="#1F2937")
        board.paste(shown, (x + pad, y + header), shown)
    output_dir.mkdir(parents=True, exist_ok=True)
    board_path = output_dir / "inspect_render.jpg"
    board.save(board_path, format="JPEG", quality=92, subsampling=0, optimize=True)
    metrics = {
        "source": image_path.name,
        "resolution": [w, h],
        "dpi": dpi_value,
        "foreground_pixels": count,
        "foreground_bbox": bbox,
        "occupancy_ratio": round(float(occupancy), 5),
        "whitespace_ratio": round(float(max(0.0, 1.0 - occupancy)), 5),
        "edge_margin_px": int(edge_margin),
        "edge_hit_fraction": round(float(edge_hit_fraction), 6),
        "edge_clipped": edge_clipped,
        "transparent": transparent,
        "white_contrast": None if white_contrast is None else round(white_contrast, 5),
        "gray_contrast": None if gray_contrast is None else round(gray_contrast, 5),
        "background_contrast_warning": any(i["code"] == "TRANSPARENCY_CONTRAST" for i in issues),
        "issues": issues,
        "inspection_image": board_path.name,
    }
    report_path = output_dir / "inspect_render.json"
    report_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    return metrics


# Public short name used by the MCP tool and by direct Python callers.
inspect_render = inspect_render_image


def _comp_white_f32(rgba: np.ndarray) -> np.ndarray:
    """Composite uint8 or float32 RGBA image onto pure white (1, 1, 1) in float32 [0, 1]."""
    arr = rgba.astype(np.float32, copy=False)
    if arr.max() > 1.0 or rgba.dtype == np.uint8:
        arr = arr / 255.0
    a = np.clip(arr[:, :, 3:4], 0.0, 1.0)
    rgb = np.clip(arr[:, :, :3], 0.0, 1.0)
    return rgb * a + (1.0 - a) * 1.0


def _sobel_mag(gray: np.ndarray) -> np.ndarray:
    """3x3 Sobel gradient magnitude over interior (h-2, w-2) slice."""
    gx = (
        -gray[:-2, :-2] + gray[:-2, 2:]
        - 2.0 * gray[1:-1, :-2] + 2.0 * gray[1:-1, 2:]
        - gray[2:, :-2] + gray[2:, 2:]
    )
    gy = (
        -gray[:-2, :-2] - 2.0 * gray[:-2, 1:-1] - gray[:-2, 2:]
        + gray[2:, :-2] + 2.0 * gray[2:, 1:-1] + gray[2:, 2:]
    )
    return np.hypot(gx, gy)


def _laplacian(gray: np.ndarray) -> np.ndarray:
    """Discrete 4-neighbor Laplacian over interior (h-2, w-2) slice."""
    return (
        -4.0 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1] + gray[2:, 1:-1]
        + gray[1:-1, :-2] + gray[1:-1, 2:]
    )


def compare_render_fidelity(ref_rgba: np.ndarray, cand_rgba: np.ndarray) -> Dict[str, float]:
    """Compare two equal-resolution RGBA renders on geometry, edge preservation, HF sharpness & smooth noise."""
    if ref_rgba.shape != cand_rgba.shape:
        raise ValueError(f"RENDER_COMPARE_SHAPE_MISMATCH {ref_rgba.shape} != {cand_rgba.shape}")
    if ref_rgba.ndim != 3 or ref_rgba.shape[2] != 4:
        raise ValueError(f"RENDER_COMPARE_INVALID_CHANNELS expected HxWx4 RGBA, got {ref_rgba.shape}")

    m_ref = ref_rgba[:, :, 3] > 12.0
    m_cand = cand_rgba[:, :, 3] > 12.0
    union = np.logical_or(m_ref, m_cand)
    inter = np.logical_and(m_ref, m_cand)
    iou = float(inter.sum() / max(1, union.sum())) if union.any() else 1.0

    ref_w = _comp_white_f32(ref_rgba)
    cand_w = _comp_white_f32(cand_rgba)
    diff_u8 = np.abs(ref_w - cand_w) * 255.0
    fg_diff = diff_u8[union] if union.any() else diff_u8
    mae = float(fg_diff.mean())
    mse = float((fg_diff ** 2).mean())
    psnr = 99.0 if mse < 1e-6 else float(10.0 * math.log10((255.0 ** 2) / mse))

    y_ref = 0.2126 * ref_w[:, :, 0] + 0.7152 * ref_w[:, :, 1] + 0.0722 * ref_w[:, :, 2]
    y_cand = 0.2126 * cand_w[:, :, 0] + 0.7152 * cand_w[:, :, 1] + 0.0722 * cand_w[:, :, 2]

    if ref_rgba.shape[0] >= 5 and ref_rgba.shape[1] >= 5:
        s_ref = _sobel_mag(y_ref)
        s_cand = _sobel_mag(y_cand)
        m_inner = m_ref[1:-1, 1:-1]
        thr = max(0.08, float(np.percentile(s_ref[m_inner], 75)) if m_inner.any() else 0.1)
        e_ref = (s_ref > thr) & m_inner
        e_cand = (s_cand > thr) & m_inner
        denom_edges = int(e_ref.sum() + e_cand.sum())
        if denom_edges == 0:
            edge_f1 = 1.0
        else:
            tp_r = int(np.logical_and(e_ref, e_cand).sum())
            edge_f1 = float((2.0 * tp_r) / denom_edges)

        lap_ref = np.abs(_laplacian(y_ref))
        lap_cand = np.abs(_laplacian(y_cand))
        hf_ref = float(lap_ref[m_inner].mean()) if m_inner.any() else 1e-6
        hf_cand = float(lap_cand[m_inner].mean()) if m_inner.any() else 1e-6
        hf_ratio = float(hf_cand / max(1e-6, hf_ref))

        smooth_mask = m_inner & (s_ref < 0.04)
        noise_ref = float(np.median(lap_ref[smooth_mask])) if smooth_mask.any() else 0.0
        noise_cand = float(np.median(lap_cand[smooth_mask])) if smooth_mask.any() else 0.0
    else:
        edge_f1, hf_ratio, noise_ref, noise_cand = 1.0, 1.0, 0.0, 0.0

    yc_fg = y_cand[m_cand] if m_cand.any() else y_cand.ravel()
    yr_fg = y_ref[m_ref] if m_ref.any() else y_ref.ravel()
    return {
        "silhouette_iou": round(iou, 4),
        "fg_mae_255": round(mae, 2),
        "fg_psnr_db": round(psnr, 2),
        "edge_f1": round(edge_f1, 3),
        "hf_lap_ratio": round(hf_ratio, 3),
        "smooth_noise_ref": round(noise_ref, 5),
        "smooth_noise_cand": round(noise_cand, 5),
        "ref_luma_p50": round(float(np.percentile(yr_fg, 50)), 3),
        "cand_luma_p50": round(float(np.percentile(yc_fg, 50)), 3),
        "cand_clip_pct": round(float((yc_fg > 0.985).mean() * 100.0), 2),
    }


def _is_finite_number(v: Any) -> bool:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    try:
        return math.isfinite(float(v))
    except (OverflowError, ValueError, TypeError):
        return False


def _uv_exceeds_tol(a: float, b: float) -> bool:
    """Exact decimal comparison against 0.002 tolerance (avoids IEEE-754 0.0019999999999999463 drift
    without falsely failing values like 0.0019996)."""
    try:
        return abs(Decimal(str(a)) - Decimal(str(b))) >= _UV_TOL
    except (InvalidOperation, ValueError):
        return True


def resolve_project_assets_dir(project_dir: Path) -> Optional[Path]:
    """Safely resolve `<project_dir>/assets` and verify it is NOT a symlink/junction escaping `<project_dir>`."""
    try:
        proj_root = project_dir.resolve()
        assets_raw = project_dir / "assets"
        if assets_raw.is_symlink():
            return None
        assets_root = assets_raw.resolve()
        assets_root.relative_to(proj_root)
        return assets_root
    except (OSError, ValueError):
        return None


def resolve_project_asset_png(project_dir: Path, rel_path: str) -> Optional[Path]:
    """Safely resolve a render_cache PNG path strictly inside `<project_dir>/assets/`."""
    if not isinstance(rel_path, str) or not rel_path.strip() or "\x00" in rel_path:
        return None
    try:
        p = Path(rel_path)
        if p.is_absolute() or ".." in p.parts:
            return None
        proj_root = project_dir.resolve()
        assets_root = resolve_project_assets_dir(project_dir)
        if assets_root is None:
            return None
        cand_raw = project_dir / p
        if cand_raw.is_symlink():
            return None
        cand = cand_raw.resolve()
        cand.relative_to(assets_root)
        cand.relative_to(proj_root)
        return cand
    except (OSError, ValueError):
        return None


def validate_png_bytes(raw: bytes) -> List[str]:
    """Validate full PNG byte stream per W3C PNG spec (signature, CRC32 on every chunk, mandatory zero-length IEND)
    and return any embedded tEXt/iTXt/zTXt metadata chunk keys (pre- or post-IDAT)."""
    if len(raw) < 8 or raw[:8] != _PNG_SIGNATURE:
        raise ValueError("Invalid PNG signature")
    found: List[str] = []
    pos = 8
    n = len(raw)
    seen_iend = False
    while pos + 12 <= n:
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        data_start = pos + 8
        data_end = data_start + length
        if data_end + 4 > n:
            raise ValueError(f"Truncated PNG chunk '{ctype.decode('latin-1', errors='replace')}'")
        chunk_data = raw[data_start:data_end]
        expected_crc = struct.unpack(">I", raw[data_end : data_end + 4])[0]
        actual_crc = zlib.crc32(ctype + chunk_data) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            raise ValueError(
                f"PNG CRC mismatch in chunk '{ctype.decode('latin-1', errors='replace')}' "
                f"(expected 0x{expected_crc:08x}, got 0x{actual_crc:08x})"
            )
        if ctype in _PNG_TEXT_CHUNKS:
            key = chunk_data.split(b"\x00", 1)[0].decode("latin-1", errors="replace")
            found.append(f"{ctype.decode('ascii')}:{key}")
        pos = data_end + 4
        if ctype == b"IEND":
            if length != 0:
                raise ValueError(f"Invalid non-empty IEND chunk (length={length})")
            seen_iend = True
            break
    if not seen_iend:
        raise ValueError("Missing mandatory IEND terminator chunk")
    return found


def find_png_text_chunks(png_path: Path) -> List[str]:
    """Validate full PNG file chunk stream per W3C PNG spec and return any embedded metadata chunk keys."""
    return validate_png_bytes(png_path.read_bytes())


def audit_single_render_png(png_path: Path, group_id: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Inspect a single rendered transparent-background 3D PNG asset for quality & security defects."""
    issues: List[Dict[str, Any]] = []
    if not png_path.exists():
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_PNG_MISSING",
                "severity": "error",
                "target_id": group_id,
                "message": f"Rendered PNG missing for scene_group '{group_id}': {png_path.name}",
                "suggested_patch": {"action": "rebuild_group", "group_id": group_id},
            }
        )
        return issues, {"exists": False}

    try:
        text_chunks = find_png_text_chunks(png_path)
        with Image.open(png_path) as im:
            im.load()
            png_info = dict(im.info or {})
            rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
    except Exception as exc:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_PNG_CORRUPT",
                "severity": "error",
                "target_id": group_id,
                "message": f"PNG '{png_path.name}' failed integrity/decode verification: {exc}",
                "suggested_patch": {"action": "rebuild_group", "group_id": group_id},
            }
        )
        return issues, {"exists": True, "corrupt": True}

    if text_chunks or png_info:
        leaked = sorted(set(text_chunks) | {f"info:{k}" for k in png_info.keys()})
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "PNG_METADATA_LEAK",
                "severity": "error",
                "target_id": group_id,
                "message": f"PNG '{png_path.name}' retains embedded metadata chunks: {leaked}",
                "suggested_patch": {"action": "strip_png_metadata", "group_id": group_id},
            }
        )

    h, w, _ = rgba.shape
    alpha = rgba[:, :, 3]
    corners = [int(alpha[0, 0]), int(alpha[0, w - 1]), int(alpha[h - 1, 0]), int(alpha[h - 1, w - 1])]
    if max(corners) > 200:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "OPAQUE_BACKGROUND",
                "severity": "error",
                "target_id": group_id,
                "message": f"Rendered asset '{group_id}' corners are opaque (corner alpha={corners} > 200).",
                "suggested_patch": {"group_id": group_id, "hint": "Ensure film_transparent=True / transparent PNG output"},
            }
        )

    fg_mask = alpha > 16
    fg_count = int(np.count_nonzero(fg_mask))
    if fg_count == 0:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "EMPTY_RENDER",
                "severity": "error",
                "target_id": group_id,
                "message": f"Rendered asset '{group_id}' has zero visible foreground pixels.",
                "suggested_patch": {"group_id": group_id, "hint": "Check camera target/eye and geometry bounds"},
            }
        )
        return issues, {"exists": True, "resolution": [w, h], "fg_ratio": 0.0}

    fg_ratio = fg_count / float(h * w)
    core_mask = alpha > 200
    top_hit = float(np.mean(core_mask[0, :]))
    bot_hit = float(np.mean(core_mask[h - 1, :]))
    left_hit = float(np.mean(core_mask[:, 0]))
    right_hit = float(np.mean(core_mask[:, w - 1]))
    max_edge_hit = max(top_hit, bot_hit, left_hit, right_hit)

    if max_edge_hit > 0.02:
        clipped_sides = [
            name
            for name, val in (("top", top_hit), ("bottom", bot_hit), ("left", left_hit), ("right", right_hit))
            if val > 0.02
        ]
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_BORDER_CLIPPED",
                "severity": "error",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' clips frame border(s) {clipped_sides} (edge coverage={max_edge_hit:.2%}).",
                "suggested_patch": {"group_id": group_id, "hint": "Pull camera.eye back by 15-25% or widen fov_deg"},
            }
        )

    if fg_ratio < 0.06:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_TOO_SMALL",
                "severity": "warning",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' occupies only {fg_ratio:.1%} of the canvas (< 6%).",
                "suggested_patch": {"group_id": group_id, "hint": "Move camera.eye closer or narrow fov_deg"},
            }
        )
    elif fg_ratio > 0.90:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_TOO_CROWDED",
                "severity": "warning",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' occupies {fg_ratio:.1%} of the canvas (> 90%).",
                "suggested_patch": {"group_id": group_id, "hint": "Pull camera.eye back slightly for panel breathing room"},
            }
        )

    eval_mask = core_mask if int(np.count_nonzero(core_mask)) > 0 else fg_mask
    rgb_fg = rgba[eval_mask, :3].astype(np.float64) / 255.0
    lin_fg = srgb_to_linear(rgb_fg)
    rel_lum = 0.2126 * lin_fg[:, 0] + 0.7152 * lin_fg[:, 1] + 0.0722 * lin_fg[:, 2]
    mean_rel_lum = float(np.mean(rel_lum))
    srgb_lum = 0.2126 * rgb_fg[:, 0] + 0.7152 * rgb_fg[:, 1] + 0.0722 * rgb_fg[:, 2]
    srgb_p10 = float(np.percentile(srgb_lum, 10))
    srgb_p50 = float(np.percentile(srgb_lum, 50))
    srgb_p95 = float(np.percentile(srgb_lum, 95))
    srgb_p99 = float(np.percentile(srgb_lum, 99))
    crushed_dark = float(np.mean(srgb_lum < 0.15))
    clipped_white = float(np.mean((rgb_fg[:, 0] > 0.98) & (rgb_fg[:, 1] > 0.98) & (rgb_fg[:, 2] > 0.98)))

    if clipped_white > 0.35:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_OVEREXPOSED",
                "severity": "error",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' is heavily overexposed ({clipped_white:.1%} clipped-white pixels).",
                "suggested_patch": {"group_id": group_id, "hint": "Use lookdev.preset='calibrated_materials' (off-mirror-axis studio dome)"},
            }
        )
    elif clipped_white > 0.05:
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_HIGHLIGHTS_CLIPPED",
                "severity": "warning",
                "target_id": group_id,
                "message": f"Subject in '{group_id}' has clipped specular highlights ({clipped_white:.1%} > 5%).",
                "suggested_patch": {"group_id": group_id, "hint": "Move rim light off mirror-reflection cone or lower exposure"},
            }
        )

    if mean_rel_lum < 0.04 or (srgb_p50 < 0.34 and srgb_p95 < 0.56):
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_UNDEREXPOSED",
                "severity": "warning",
                "target_id": group_id,
                "message": (
                    f"Subject in '{group_id}' is underexposed/muddy "
                    f"(sRGB P50={srgb_p50:.3f}, P95={srgb_p95:.3f}, linear mean={mean_rel_lum:.3f})."
                ),
                "suggested_patch": {"group_id": group_id, "hint": "Use procedural studio dome (world_strength~0.90) so metals/glass reflect cleanly"},
            }
        )

    smooth_noise_mad = 0.0
    smooth_px = 0
    edge_density = 0.0
    edge_sharpness_p99 = 0.0
    edge_hf_ratio = 0.0
    if h >= 5 and w >= 5:
        comp_w = _comp_white_f32(rgba)
        y_img = 0.2126 * comp_w[:, :, 0] + 0.7152 * comp_w[:, :, 1] + 0.0722 * comp_w[:, :, 2]
        sobel = _sobel_mag(y_img)
        lap = np.abs(_laplacian(y_img))

        core_inner = (
            core_mask[:-2, :-2] & core_mask[:-2, 1:-1] & core_mask[:-2, 2:]
            & core_mask[1:-1, :-2] & core_mask[1:-1, 1:-1] & core_mask[1:-1, 2:]
            & core_mask[2:, :-2] & core_mask[2:, 1:-1] & core_mask[2:, 2:]
        )
        smooth_mask = core_inner & (sobel < 0.08)
        smooth_px = int(np.count_nonzero(smooth_mask))
        if smooth_px >= 64:
            smooth_noise_mad = float(np.median(lap[smooth_mask]))
            if smooth_noise_mad > 0.045:
                issues.append(
                    {
                        "layer": "L3_RENDER",
                        "code": "RENDER_EXCESSIVE_NOISE",
                        "severity": "error",
                        "target_id": group_id,
                        "message": (
                            f"Subject in '{group_id}' has excessive residual path-tracing noise "
                            f"(smooth_noise_mad={smooth_noise_mad:.4f} > 0.045)."
                        ),
                        "suggested_patch": {
                            "group_id": group_id,
                            "hint": "Increase samples, enable OIDN with albedo/normal guides, or use publication quality",
                        },
                    }
                )
            elif smooth_noise_mad > 0.020:
                issues.append(
                    {
                        "layer": "L3_RENDER",
                        "code": "RENDER_RESIDUAL_NOISE",
                        "severity": "warning",
                        "target_id": group_id,
                        "message": (
                            f"Subject in '{group_id}' shows visible residual noise in smooth regions "
                            f"(smooth_noise_mad={smooth_noise_mad:.4f} > 0.020)."
                        ),
                        "suggested_patch": {
                            "group_id": group_id,
                            "hint": "Increase render samples or ensure OIDN denoiser passes cleanly",
                        },
                    }
                )

        fg_band = (
            fg_mask[:-2, :-2] | fg_mask[:-2, 1:-1] | fg_mask[:-2, 2:]
            | fg_mask[1:-1, :-2] | fg_mask[1:-1, 1:-1] | fg_mask[1:-1, 2:]
            | fg_mask[2:, :-2] | fg_mask[2:, 1:-1] | fg_mask[2:, 2:]
        )
        if fg_count >= 256 and (1.0 - srgb_p10) > 0.15 and fg_band.any():
            sob_fg = sobel[fg_band]
            edge_density = float(np.mean(sob_fg > 0.12))
            edge_sharpness_p99 = float(np.percentile(sob_fg, 99))
            strong_thr = max(0.05, float(np.percentile(sob_fg, 98)))
            strong = fg_band & (sobel >= strong_thr)
            if strong.any():
                edge_hf_ratio = float(np.mean(lap[strong]) / max(1e-6, float(np.mean(sobel[strong]))))
            if (edge_hf_ratio < 0.045 and edge_sharpness_p99 < 1.0) or (edge_sharpness_p99 < 0.35 and edge_hf_ratio < 0.16):
                issues.append(
                    {
                        "layer": "L3_RENDER",
                        "code": "RENDER_OVERBLURRED",
                        "severity": "warning",
                        "target_id": group_id,
                        "message": (
                            f"Subject in '{group_id}' appears over-blurred with softened small-feature edges "
                            f"(edge_sharpness_p99={edge_sharpness_p99:.3f}, edge_hf_ratio={edge_hf_ratio:.3f})."
                        ),
                        "suggested_patch": {
                            "group_id": group_id,
                            "hint": "Use higher samples or albedo/normal-guided OIDN so micro-features stay sharp",
                        },
                    }
                )

    stats = {
        "exists": True,
        "resolution": [w, h],
        "fg_ratio": round(fg_ratio, 4),
        "max_edge_hit": round(max_edge_hit, 4),
        "mean_relative_luminance": round(mean_rel_lum, 5),
        "srgb_p10": round(srgb_p10, 4),
        "srgb_p50": round(srgb_p50, 4),
        "srgb_p95": round(srgb_p95, 4),
        "srgb_p99": round(srgb_p99, 4),
        "crushed_dark_ratio": round(crushed_dark, 4),
        "clipped_white_ratio": round(clipped_white, 4),
        "smooth_noise_mad": round(smooth_noise_mad, 5),
        "smooth_pixel_count": smooth_px,
        "edge_density": round(edge_density, 4),
        "edge_sharpness_p99": round(edge_sharpness_p99, 4),
        "edge_hf_ratio": round(edge_hf_ratio, 4),
    }
    return issues, stats


def audit_rendered_assets(ir: Dict[str, Any], project_dir: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Audit all rendered 3D assets (strictly confined to project assets/) and LIVE-recomputed anchor/Oracle parity."""
    issues: List[Dict[str, Any]] = []
    group_stats: Dict[str, Any] = {}
    modality = ir.get("visual_direction", {}).get("modality", "hybrid_3d")

    if modality not in ("hybrid_3d", "full_3d"):
        return issues, {"modality": modality, "raster_groups_audited": 0}

    cache = ir.get("edit_state", {}).get("render_cache", {})
    if not isinstance(cache, dict):
        issues.append(
            {
                "layer": "L3_RENDER",
                "code": "RENDER_CACHE_INVALID",
                "severity": "error",
                "target_id": "edit_state.render_cache",
                "message": f"edit_state.render_cache must be an object, got {type(cache).__name__}.",
                "suggested_patch": {"action": "rebuild_project"},
            }
        )
        cache = {}

    from sci_fig.ir.validator import is_vector_group, is_image_group

    obj_map = {o["object_id"]: o for o in ir.get("geometry_nodes", [])}
    group_map = {g["group_id"]: g for g in ir.get("scene_groups", [])}
    vector_group_ids = set()

    for grp in ir.get("scene_groups", []):
        gid = grp["group_id"]
        if is_vector_group(grp, obj_map) or is_image_group(grp, obj_map):
            vector_group_ids.add(gid)
            continue
        entry = cache.get(gid)
        if not isinstance(entry, dict) or not entry.get("png_rel_path"):
            issues.append(
                {
                    "layer": "L3_RENDER",
                    "code": "RENDER_CACHE_ENTRY_MISSING",
                    "severity": "error",
                    "target_id": gid,
                    "message": f"Scene group '{gid}' has no recorded render_cache entry in figure_ir.json.",
                    "suggested_patch": {"action": "rebuild_project"},
                }
            )
            continue
        png_path = resolve_project_asset_png(project_dir, entry["png_rel_path"])
        if png_path is None:
            issues.append(
                {
                    "layer": "L3_RENDER",
                    "code": "ASSET_PATH_OUT_OF_BOUNDS",
                    "severity": "error",
                    "target_id": gid,
                    "message": f"render_cache['{gid}'].png_rel_path='{entry['png_rel_path']}' escapes project assets/ directory.",
                    "suggested_patch": {"group_id": gid, "hint": "Use a relative path confined to non-symlink project assets/"},
                }
            )
            continue
        g_issues, g_stat = audit_single_render_png(png_path, gid)
        issues.extend(g_issues)
        rm = entry.get("render_meta", {}) if isinstance(entry.get("render_meta"), dict) else {}
        r_qual = str(rm.get("render_quality", rm.get("quality", "publication"))).lower()
        g_stat["render_quality"] = r_qual
        if r_qual == "draft":
            issues.append(
                {
                    "layer": "L3_RENDER",
                    "code": "DRAFT_QUALITY_NOT_FOR_PUBLICATION",
                    "severity": "error",
                    "target_id": gid,
                    "message": (
                        f"Scene group '{gid}' was rendered in 'draft' preview mode; "
                        f"recompile with `--quality publication` before journal export."
                    ),
                    "suggested_patch": {"action": "recompile_publication", "group_id": gid, "quality": "publication"},
                }
            )
        group_stats[gid] = g_stat

    # Validate render_meta / probe_uvs container types cleanly before anchor loop
    bad_meta_groups = set()
    for gid, entry in cache.items():
        if not isinstance(entry, dict):
            continue
        if "render_meta" in entry and not isinstance(entry["render_meta"], dict):
            bad_meta_groups.add(gid)
            issues.append(
                {
                    "layer": "L4_LAYOUT",
                    "code": "RENDER_META_INVALID",
                    "severity": "error",
                    "target_id": gid,
                    "message": f"render_cache['{gid}'].render_meta must be an object, got {type(entry['render_meta']).__name__}.",
                    "suggested_patch": {"group_id": gid, "hint": "Re-render group to regenerate render_meta"},
                }
            )
            continue
        rm = entry.get("render_meta")
        if isinstance(rm, dict) and "probe_uvs" in rm and not isinstance(rm["probe_uvs"], dict):
            bad_meta_groups.add(gid)
            issues.append(
                {
                    "layer": "L4_LAYOUT",
                    "code": "ORACLE_PROJECTION_UNVERIFIABLE",
                    "severity": "error",
                    "target_id": gid,
                    "message": f"render_cache['{gid}'].render_meta.probe_uvs must be an object, got {type(rm['probe_uvs']).__name__}.",
                    "suggested_patch": {"group_id": gid, "hint": "Re-render group to regenerate probe_uvs"},
                }
            )

    # LIVE recompute 3D->2D anchor projections; guard NaN/Inf, exact Decimal 0.002 tol, and truthful max_oracle_error
    oracle_verified = 0
    oracle_compared = 0
    max_oracle_err = 0.0
    for anc in ir.get("anchors", []):
        gid, aid, oid = anc["group_id"], anc["anchor_id"], anc["object_id"]
        if gid in vector_group_ids or gid not in group_map or oid not in obj_map:
            continue
        try:
            local_3d_live = resolve_anchor_local_3d(anc, obj_map[oid])
            u_live, v_live, _, world_live = project_anchor_to_uv(
                local_3d_live, obj_map[oid].get("transform"), group_map[gid]["camera"]
            )
            if not (
                _is_finite_number(u_live)
                and _is_finite_number(v_live)
                and isinstance(world_live, list)
                and len(world_live) == 3
                and all(_is_finite_number(c) for c in world_live)
            ):
                raise ValueError(f"Non-finite projection result uv=({u_live}, {v_live}), world={world_live}")
        except Exception as exc:
            issues.append(
                {
                    "layer": "L4_LAYOUT",
                    "code": "ANCHOR_PROJECTION_ERROR",
                    "severity": "error",
                    "target_id": aid,
                    "message": f"Failed to project anchor '{aid}' with current transform/camera: {exc}",
                    "suggested_patch": {"anchor_id": aid, "hint": "Ensure anchor and camera coordinates produce finite in-front projection"},
                }
            )
            continue

        uv_saved = anc.get("projected_uv")
        if (
            not isinstance(uv_saved, list)
            or len(uv_saved) < 2
            or not _is_finite_number(uv_saved[0])
            or not _is_finite_number(uv_saved[1])
            or _uv_exceeds_tol(float(u_live), float(uv_saved[0]))
            or _uv_exceeds_tol(float(v_live), float(uv_saved[1]))
        ):
            issues.append(
                {
                    "layer": "L4_LAYOUT",
                    "code": "ANCHOR_PROJECTION_STALE",
                    "severity": "error",
                    "target_id": aid,
                    "message": (
                        f"Saved projected_uv {uv_saved} for anchor '{aid}' does not match live recomputed "
                        f"projection [{u_live}, {v_live}] from current local_3d/transform/camera."
                    ),
                    "suggested_patch": {"anchor_id": aid, "hint": "Recompile project to update projected_uv and leader coordinates"},
                }
            )
            continue

        if gid in bad_meta_groups:
            continue
        entry = cache.get(gid)
        render_meta = entry.get("render_meta", {}) if isinstance(entry, dict) and isinstance(entry.get("render_meta"), dict) else {}
        probe_uvs = render_meta.get("probe_uvs", {})
        probe_world = render_meta.get("probe_world_coords", {})
        if isinstance(probe_uvs, dict) and aid in probe_uvs:
            saved_w = probe_world.get(aid) if isinstance(probe_world, dict) else None
            if (
                not isinstance(saved_w, list)
                or len(saved_w) != 3
                or not all(_is_finite_number(c) for c in saved_w)
            ):
                issues.append(
                    {
                        "layer": "L4_LAYOUT",
                        "code": "ORACLE_PROJECTION_UNVERIFIABLE",
                        "severity": "error",
                        "target_id": aid,
                        "message": (
                            f"Stored Blender probe_uvs for '{aid}' lacks valid finite 3D probe_world_coords ({saved_w}); "
                            f"cannot verify probe freshness against live world_3d {world_live}."
                        ),
                        "suggested_patch": {"anchor_id": aid, "hint": "Re-render group to persist fresh probe_world_coords"},
                    }
                )
                continue

            if max(abs(float(saved_w[k]) - float(world_live[k])) for k in range(3)) > 1e-4:
                issues.append(
                    {
                        "layer": "L4_LAYOUT",
                        "code": "ORACLE_PROJECTION_STALE",
                        "severity": "error",
                        "target_id": aid,
                        "message": f"Stored Blender probe_uvs for '{aid}' came from stale world_3d {saved_w} != live {world_live}.",
                        "suggested_patch": {"anchor_id": aid, "hint": "Re-render group to refresh Blender Oracle probe"},
                    }
                )
                continue

            uv_oracle = probe_uvs[aid]
            if (
                not isinstance(uv_oracle, list)
                or len(uv_oracle) < 2
                or not _is_finite_number(uv_oracle[0])
                or not _is_finite_number(uv_oracle[1])
            ):
                issues.append(
                    {
                        "layer": "L4_LAYOUT",
                        "code": "ORACLE_PROJECTION_UNVERIFIABLE",
                        "severity": "error",
                        "target_id": aid,
                        "message": f"Stored Blender probe_uvs for '{aid}' is malformed: {uv_oracle}",
                        "suggested_patch": {"anchor_id": aid, "hint": "Re-render group to refresh Blender Oracle probe"},
                    }
                )
                continue

            err_u = abs(float(u_live) - float(uv_oracle[0]))
            err_v = abs(float(v_live) - float(uv_oracle[1]))
            err = max(err_u, err_v)
            oracle_compared += 1
            max_oracle_err = max(max_oracle_err, err)
            if _uv_exceeds_tol(float(u_live), float(uv_oracle[0])) or _uv_exceeds_tol(float(v_live), float(uv_oracle[1])):
                issues.append(
                    {
                        "layer": "L4_LAYOUT",
                        "code": "ORACLE_PROJECTION_DRIFT",
                        "severity": "error",
                        "target_id": aid,
                        "message": f"Anchor '{aid}' live projection [{u_live}, {v_live}] drifts from Blender Oracle {uv_oracle[:2]} (err={err:.5f}).",
                        "suggested_patch": {"anchor_id": aid, "hint": "Rebuild group to synchronize T_object & camera projection"},
                    }
                )
            else:
                oracle_verified += 1

    return issues, {
        "modality": modality,
        "raster_groups_audited": len(group_stats),
        "oracle_anchors_verified": oracle_verified,
        "max_oracle_error": round(max_oracle_err, 7) if oracle_compared else None,
        "groups": group_stats,
    }
