"""Lightweight scientist workflow bridges: folder scaffold, PPTX import, and PPTX coordinate sync."""
from __future__ import annotations

import hashlib
import io
import math
import os
import re
import shutil
from pathlib import Path
from statistics import median
from typing import Any
from xml.etree import ElementTree as ET

from PIL import Image, ImageOps
from pptx import Presentation
from pptx.enum.dml import MSO_FILL
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN

from sci_fig.anchors import load_anchors_sidecar, sha256_file
from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg
from sci_fig.backends.open_assets import IMAGE_TYPES, MESH_TYPES
from sci_fig.compositor.canvas_layout import canvas_marks, layer_rects
from sci_fig.compositor.chem_text import _normalize_script_value, parse_rich_runs
from sci_fig.compositor.layout_guard import boxes_overlap
from sci_fig.compositor.open_canvas import _resolve_overlay_arrow_heads, _text_layout, mark_bounds
from sci_fig.compositor.svg_arrows import _quad_eval, _unit_vec, tbar_endpoints
from sci_fig.flow_specs import CANVAS_PRESETS, build_flow, flow_to_ir, load_flow_spec
from sci_fig.validation.publication_audit import JOURNAL_PRESETS
from sci_fig.yaml_roundtrip import (
    HAS_RUAMEL,
    complete_overlay_mm_patch,
    dump_yaml_rt,
    load_yaml_rt,
    patch_flow_yaml,
)

EMU_PER_MM = 36000.0
EMU_PER_PT = 12700.0
_JITTER_MM = 0.2
_CJK_RE = re.compile(r"[\u3400-\u9FFF\uF900-\uFAFF]")
_SUPPORTED_IMAGE_EXTS = frozenset(IMAGE_TYPES.keys())
_SUPPORTED_MESH_EXTS = frozenset(MESH_TYPES)
_SUPPORTED_SVG_EXTS = frozenset({".svg"})
_SUPPORTED_CIF_EXTS = frozenset({".cif"})
_ALL_SUPPORTED_EXTS = _SUPPORTED_IMAGE_EXTS | _SUPPORTED_SVG_EXTS | _SUPPORTED_MESH_EXTS | _SUPPORTED_CIF_EXTS
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
# Pure ASCII whitespace and plain inline math operators safe to bridge inside `$...$`.
# Explicitly excludes delimiters/special chars (`{`, `}`, `_`, `^`, `\`, `$`, `,`, `;`, `:`, `∈`, `∉`, `()`, `[]`, etc.).
_SAFE_MATH_BRIDGE_CHARS = frozenset(" \t+-−=·/*×<>≤≥≈±≠∓∼")
# Characters that cannot appear verbatim inside `\mathrm{...}` in `parse_rich_runs`.
_MATHRM_FORBIDDEN_RE = re.compile(r"([{}$\n\\])")


def _natural_sort_key(path: Path) -> list[Any]:
    parts = re.split(r"(\d+)", path.name.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def _has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text or ""))


def _panel_letter(index: int) -> str:
    """Return 0-based panel letters: a..z, aa..az, ..."""
    letters = []
    n = index
    while True:
        letters.append(chr(ord("a") + (n % 26)))
        n = n // 26 - 1
        if n < 0:
            break
    return "".join(reversed(letters))


def _sanitize_id(raw: str, fallback: str, used: set[str]) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", (raw or "").strip()).strip("_.-")
    if not cleaned or not re.match(r"^[A-Za-z_]", cleaned):
        cleaned = f"{fallback}_{cleaned}" if cleaned else fallback
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", cleaned)
    if not re.match(r"^[A-Za-z_]", cleaned):
        cleaned = "id_" + cleaned
    candidate = cleaned
    suffix = 2
    while candidate in used:
        candidate = f"{cleaned}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def _journal_dimensions(journal: str) -> tuple[float, float, float]:
    """Return ``(target_width_mm, max_height_mm, min_dpi)`` for a canvas or journal preset."""
    if journal in CANVAS_PRESETS:
        w, default_h = CANVAS_PRESETS[journal]
        max_h = JOURNAL_PRESETS.get(journal, {}).get("max_height_mm", max(default_h, 240.0))
        min_dpi = float(JOURNAL_PRESETS.get(journal, {}).get("min_dpi", 300))
        return float(w), float(max_h), min_dpi
    if journal in JOURNAL_PRESETS:
        jp = JOURNAL_PRESETS[journal]
        return float(jp["max_width_mm"]), float(jp["max_height_mm"]), float(jp.get("min_dpi", 300))
    raise ValueError(
        f"Unsupported journal preset {journal!r}; choose from {sorted(set(CANVAS_PRESETS) | set(JOURNAL_PRESETS))}"
    )


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _r2(val: float) -> float:
    v = round(float(val), 2)
    return 0.0 if v == 0.0 else v


def _build_commented_flow_doc(
    flow_dict: dict[str, Any],
    header_comments: list[str],
    step_comments: dict[int, str] | None = None,
) -> Any:
    """Wrap a flow dict in a ``ruamel.yaml`` CommentedMap with clean header and inline comments."""
    if not HAS_RUAMEL:
        return flow_dict
    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    def _convert(obj: Any, *, flow_leaf_seq: bool = True) -> Any:
        if isinstance(obj, dict):
            cm = CommentedMap()
            for k, v in obj.items():
                cm[k] = _convert(v, flow_leaf_seq=flow_leaf_seq)
            return cm
        if isinstance(obj, list):
            cs = CommentedSeq([_convert(v, flow_leaf_seq=flow_leaf_seq) for v in obj])
            if flow_leaf_seq and len(obj) <= 6 and all(not isinstance(v, (dict, list)) for v in obj):
                cs.fa.set_flow_style()
            return cs
        return obj

    doc = _convert(flow_dict)
    if header_comments:
        doc.yaml_set_start_comment("\n".join(header_comments))
    if step_comments and "steps" in doc:
        for idx, comment in step_comments.items():
            if 0 <= idx < len(doc["steps"]) and isinstance(doc["steps"][idx], CommentedMap):
                doc["steps"][idx].yaml_add_eol_comment(comment, key="id")
    return doc


def _inspect_open_asset(path: Path) -> dict[str, Any]:
    """Read native aspect ratio and pixel/vector dimensions for a supported open asset."""
    ext = path.suffix.lower()
    if ext in _SUPPORTED_IMAGE_EXTS:
        with Image.open(path) as raw_im:
            im = ImageOps.exif_transpose(raw_im)
            px_w, px_h = im.size
        if px_w <= 0 or px_h <= 0:
            raise ValueError(f"Invalid image dimensions in {path.name}")
        return {
            "kind": "image",
            "aspect": float(px_w) / float(px_h),
            "px_w": int(px_w),
            "px_h": int(px_h),
        }
    if ext in _SUPPORTED_SVG_EXTS:
        inspection = inspect_and_sanitize_external_svg(path, path.stem)
        _, _, vw, vh = inspection.view_box
        return {
            "kind": "svg",
            "aspect": float(vw) / float(vh),
            "view_box": list(inspection.view_box),
        }
    if ext in _SUPPORTED_MESH_EXTS:
        from sci_fig.backends.open_assets import _mesh as _load_verified_mesh

        raw = path.read_bytes()
        if not raw:
            raise ValueError(f"Empty mesh file: {path.name}")
        _load_verified_mesh(Path(path.name), raw, path.parent)
        return {"kind": "mesh", "aspect": 1.0}
    if ext in _SUPPORTED_CIF_EXTS:
        import numpy as np
        from ase.io import read as ase_read

        try:
            atoms = ase_read(str(path), format="cif")
        except Exception as exc:
            raise ValueError(f"Invalid CIF file {path.name}: {exc}") from exc
        if atoms is None or len(atoms) == 0:
            raise ValueError(f"CIF file {path.name} contains no atoms")
        positions = np.asarray(atoms.get_positions(), dtype=float)
        cell = np.asarray(atoms.cell.array, dtype=float)
        if positions.size == 0 or not np.isfinite(positions).all() or not np.isfinite(cell).all():
            raise ValueError(f"CIF file {path.name} has invalid or non-finite geometry")
        return {"kind": "cif", "aspect": 1.0}
    raise ValueError(f"Unsupported asset suffix: {ext}")


def _write_asset_exclusive(dest: Path, payload: bytes) -> bool:
    """Atomically create ``dest`` via ``O_CREAT | O_EXCL``; return True if created or identical bytes already exist."""
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(str(dest), flags, 0o666)
    except FileExistsError:
        try:
            return dest.is_file() and dest.read_bytes() == payload
        except OSError:
            return False
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
    except Exception:
        try:
            dest.unlink()
        except OSError:
            pass
        raise
    return True


def _resolve_asset_rel_path(asset_path: Path, yaml_dir: Path) -> str:
    """Return a safe relative POSIX path under ``yaml_dir``, copying into ``assets/`` without clobbering."""
    src = asset_path.resolve()
    root = yaml_dir.resolve()
    if src.is_relative_to(root):
        return src.relative_to(root).as_posix()
    dest_dir = root / "assets"
    dest_dir.mkdir(parents=True, exist_ok=True)
    src_bytes = src.read_bytes()
    dest = dest_dir / src.name
    if _write_asset_exclusive(dest, src_bytes):
        return dest.relative_to(root).as_posix()

    digest = hashlib.sha256(src_bytes).hexdigest()[:8]
    if src.name.lower().endswith(".anchors.json"):
        base_stem = src.name[: -len(".anchors.json")]
        suffix = ".anchors.json"
    else:
        base_stem = src.stem
        suffix = src.suffix
    candidate = dest_dir / f"{base_stem}_{digest}{suffix}"
    counter = 2
    while not _write_asset_exclusive(candidate, src_bytes):
        candidate = dest_dir / f"{base_stem}_{digest}_{counter}{suffix}"
        counter += 1
    return candidate.relative_to(root).as_posix()


FONT_PAIR_PRESETS: dict[str, tuple[str, str | None]] = {
    "en_nature": ("Arial", None),
    "en_serif": ("Times New Roman", None),
    "cn_nature": ("Times New Roman", "SimSun"),
    "cn_sans": ("Arial", "Microsoft YaHei"),
}


def init_from_folder(
    source_dir: Path,
    out_yaml: Path | None = None,
    *,
    journal: str = "nature_double",
    paper_style: str | None = None,
    cols: int | None = None,
    font_pair: str | None = None,
    build_preview: bool = False,
) -> dict[str, Any]:
    """Scan a folder of open scientific assets and scaffold a clean ``free_canvas`` ``flow.yaml``."""
    src_dir = Path(source_dir)
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Source directory not found: {src_dir}")

    yaml_path = Path(out_yaml) if out_yaml is not None else (src_dir / "flow.yaml")
    yaml_path.parent.mkdir(parents=True, exist_ok=True)

    warnings: list[str] = []
    candidates: list[Path] = []
    for p in src_dir.iterdir():
        if p.name.startswith(".") or p.suffix.lower() not in _ALL_SUPPORTED_EXTS:
            continue
        try:
            if p.is_file():
                candidates.append(p)
        except OSError as exc:
            warnings.append(f"Skipped unreadable entry '{p.name}': {exc}")
    candidates.sort(key=_natural_sort_key)
    if not candidates:
        raise ValueError(
            f"No supported open assets ({sorted(_ALL_SUPPORTED_EXTS)}) found in {src_dir}"
        )

    canvas_w, max_canvas_h, min_dpi = _journal_dimensions(journal)
    narrow = canvas_w <= 95.0
    margin = 3.0 if narrow else 4.0
    gutter_x = 3.5 if narrow else 5.0
    gutter_y = 4.5 if narrow else 6.0
    label_band_h = 4.5

    inspected: list[tuple[Path, dict[str, Any]]] = []
    for asset_path in candidates:
        try:
            info = _inspect_open_asset(asset_path)
        except (
            OSError,
            ValueError,
            Image.UnidentifiedImageError,
            Image.DecompressionBombError,
            ET.ParseError,
        ) as exc:
            warnings.append(f"Skipping unreadable asset '{asset_path.name}': {exc}")
            continue
        inspected.append((asset_path, info))

    if not inspected:
        raise ValueError(
            f"No readable open assets ({sorted(_ALL_SUPPORTED_EXTS)}) found in {src_dir}"
        )

    n = len(inspected)
    if cols is not None:
        n_cols = max(1, min(n, int(cols)))
    elif narrow:
        n_cols = 1 if n <= 2 else 2
    elif n <= 3:
        n_cols = n
    elif n == 4:
        n_cols = 2
    elif n <= 6:
        n_cols = 3
    else:
        n_cols = 4

    rows: list[list[tuple[Path, dict[str, Any]]]] = [
        inspected[i : i + n_cols] for i in range(0, n, n_cols)
    ]

    usable_w = canvas_w - 2.0 * margin
    max_row_h = min(85.0, max(36.0, canvas_w * 0.55))
    min_row_h = 18.0

    # Compute exact aspect-preserving justified heights for each row.
    row_layouts: list[tuple[float, list[tuple[Path, dict[str, Any], float, float]]]] = []
    reference_row_h: float | None = None
    for row_items in rows:
        k = len(row_items)
        avail_w = max(10.0, usable_w - max(0, k - 1) * gutter_x)
        sum_ar = sum(max(0.15, min(6.0, item[1]["aspect"])) for item in row_items)
        ideal_h = avail_w / sum_ar
        # Keep an incomplete trailing row harmonious with preceding full rows.
        if k < n_cols and reference_row_h is not None:
            ideal_h = min(ideal_h, reference_row_h)
        row_h = _clamp(ideal_h, min_row_h, max_row_h)
        widths = [row_h * item[1]["aspect"] for item in row_items]
        total_w = sum(widths) + max(0, k - 1) * gutter_x
        if total_w > usable_w + 1e-6:
            shrink = (usable_w - max(0, k - 1) * gutter_x) / max(sum(widths), 1e-6)
            row_h *= shrink
            widths = [w * shrink for w in widths]
        if k == n_cols and reference_row_h is None:
            reference_row_h = row_h
        row_layouts.append(
            (row_h, [(p, info, w, row_h) for (p, info), w in zip(row_items, widths)])
        )

    total_h = (
        2.0 * margin
        + sum(label_band_h + rh for rh, _ in row_layouts)
        + max(0, len(row_layouts) - 1) * gutter_y
    )
    if total_h > max_canvas_h:
        fixed_h = 2.0 * margin + len(row_layouts) * label_band_h + max(0, len(row_layouts) - 1) * gutter_y
        avail_img_h = max(20.0, max_canvas_h - fixed_h)
        cur_img_h = sum(rh for rh, _ in row_layouts)
        scale_h = avail_img_h / max(cur_img_h, 1e-6)
        scaled_layouts = []
        for rh, items in row_layouts:
            new_rh = rh * scale_h
            scaled_layouts.append((new_rh, [(p, info, w * scale_h, new_rh) for p, info, w, _ in items]))
        row_layouts = scaled_layouts
        total_h = (
            2.0 * margin
            + sum(label_band_h + rh for rh, _ in row_layouts)
            + max(0, len(row_layouts) - 1) * gutter_y
        )

    canvas_w_r = _r2(canvas_w)
    canvas_h_r = _r2(total_h + 0.5)

    raw_title = (src_dir.name or "").strip()
    flow_title = "Scientific figure" if raw_title in ("", ".", "..") else raw_title

    # Pre-assign all step IDs first so panel letter overlay IDs can never collide with any step or IR node ID.
    used_step_ids: set[str] = set()
    assigned_step_ids: list[str] = []
    flat_idx = 0
    for _rh, items in row_layouts:
        for asset_path, _info, _w_mm, _h_mm in items:
            letter = _panel_letter(flat_idx)
            assigned_step_ids.append(
                _sanitize_id(asset_path.stem.lower(), f"panel_{letter}", used_step_ids)
            )
            flat_idx += 1

    used_overlay_ids: set[str] = set(used_step_ids)
    for idx_i in range(1, len(assigned_step_ids) + 1):
        nid = f"s{idx_i}_view"
        used_overlay_ids.update({nid, f"image_{nid}", f"label_{nid}", f"panel_{nid}", f"clip_image_{nid}"})

    steps: list[dict[str, Any]] = []
    overlays: list[dict[str, Any]] = []
    assets_report: list[dict[str, Any]] = []
    step_comments: dict[int, str] = {}
    has_3d_mesh = False
    cjk_detected = _has_cjk(flow_title)
    src_root = src_dir.resolve()

    cur_y = margin
    panel_idx = 0
    for rh, items in row_layouts:
        cur_x = margin
        for asset_path, info, w_mm, h_mm in items:
            letter = _panel_letter(panel_idx)
            step_id = assigned_step_ids[panel_idx]
            rel_path = _resolve_asset_rel_path(asset_path, yaml_path.parent)
            if _has_cjk(asset_path.name):
                cjk_detected = True

            x_r = _r2(cur_x)
            y_r = _r2(cur_y + label_band_h)
            w_r = _r2(min(w_mm, canvas_w_r - x_r))
            h_r = _r2(min(h_mm, canvas_h_r - y_r))

            kind = info["kind"]
            asset_block: dict[str, Any]
            eff_ppi: float | None = None
            anchors_rel: str | None = None
            if kind == "image":
                asset_block = {
                    "model": "image",
                    "image_file": rel_path,
                    "source_kind": "external_figure",
                    "fit": "contain",
                }
                ppi_x = info["px_w"] / (w_r / 25.4)
                ppi_y = info["px_h"] / (h_r / 25.4)
                eff_ppi = round(min(ppi_x, ppi_y), 1)
                if eff_ppi < min_dpi:
                    warn = (
                        f"Low effective resolution for '{rel_path}' (panel {letter}): "
                        f"{eff_ppi:.0f} PPI < {min_dpi:.0f} PPI at {w_r:.1f}x{h_r:.1f} mm "
                        f"({info['px_w']}x{info['px_h']} px)."
                    )
                    warnings.append(warn)
                    step_comments[panel_idx] = f"WARNING: {eff_ppi:.0f} PPI < {min_dpi:.0f} PPI"
            elif kind == "svg":
                asset_block = {
                    "model": "plot_svg",
                    "svg_file": rel_path,
                    "plotting_tool": "external",
                }
            elif kind == "mesh":
                has_3d_mesh = True
                asset_block = {
                    "model": "mesh",
                    "mesh_file": rel_path,
                }
            else:  # cif
                asset_block = {
                    "model": "crystal",
                    "cif": rel_path,
                }

            if kind in ("image", "svg"):
                sidecar_cand = asset_path.with_name(f"{asset_path.stem}.anchors.json")
                try:
                    if sidecar_cand.is_file():
                        asset_sha = sha256_file(asset_path)
                        load_anchors_sidecar(
                            sidecar_cand.resolve(),
                            base_dir=src_root,
                            expected_asset_sha256=asset_sha,
                        )
                        anchors_rel = _resolve_asset_rel_path(sidecar_cand, yaml_path.parent)
                        if kind == "image":
                            asset_block["fit"] = "contain"
                except (ValueError, OSError) as exc:
                    warnings.append(
                        f"Skipped invalid or stale anchor sidecar '{sidecar_cand.name}' for '{asset_path.name}': {exc}"
                    )

            step_entry: dict[str, Any] = {
                "id": step_id,
                "unit": "mm",
                "x": x_r,
                "y": y_r,
                "w": w_r,
                "h": h_r,
                "z_index": panel_idx,
                "asset": asset_block,
            }
            if anchors_rel is not None:
                step_entry["anchors_file"] = anchors_rel
            steps.append(step_entry)

            lbl_id = _sanitize_id(f"lbl_{step_id}", f"lbl_{letter}", used_overlay_ids)
            lbl_x = _r2(max(1.0, cur_x + 0.5))
            lbl_y = _r2(cur_y + 2.2)
            overlays.append(
                {
                    "id": lbl_id,
                    "type": "text",
                    "unit": "mm",
                    "pos": [lbl_x, lbl_y],
                    "text": letter,
                    "font_size_pt": 9.0,
                    "bold": True,
                    "align": "left",
                    "color": "#0F172A",
                }
            )

            report_entry: dict[str, Any] = {
                "id": step_id,
                "panel": letter,
                "file": rel_path,
                "kind": kind,
                "box_mm": [x_r, y_r, w_r, h_r],
                "effective_ppi": eff_ppi,
            }
            if anchors_rel is not None:
                report_entry["anchors_file"] = anchors_rel
            assets_report.append(report_entry)
            cur_x += w_mm + gutter_x
            panel_idx += 1
        cur_y += label_band_h + rh + gutter_y

    if font_pair is not None:
        if font_pair not in FONT_PAIR_PRESETS:
            raise ValueError(
                f"Unsupported font_pair {font_pair!r}; choose from {sorted(FONT_PAIR_PRESETS)}"
            )
        base_ff, pair_cjk = FONT_PAIR_PRESETS[font_pair]
    else:
        base_ff, pair_cjk = "Arial", ("SimSun" if cjk_detected else None)

    flow_doc: dict[str, Any] = {
        "layout": "free_canvas",
        "title": flow_title,
        "canvas": [canvas_w_r, canvas_h_r],
        "style": "soft_3d" if has_3d_mesh else "flat",
        "font_family": base_ff,
    }
    if pair_cjk:
        flow_doc["cjk_font_family"] = pair_cjk
    if paper_style:
        flow_doc["paper_style"] = paper_style
    flow_doc["steps"] = steps
    flow_doc["overlays"] = overlays

    headers = [
        f"Auto-scaffolded open free_canvas workflow for journal preset '{journal}' ({canvas_w_r} x {canvas_h_r} mm).",
        "All step/overlay coordinates are in physical millimetres (unit: mm) preserving native aspect ratios.",
    ]
    if warnings:
        headers.append(f"Preflight warnings ({len(warnings)}): see inline comments and build audit.")

    dump_yaml_rt(_build_commented_flow_doc(flow_doc, headers, step_comments=step_comments), yaml_path, backup=False)

    result: dict[str, Any] = {
        "flow_yaml": str(yaml_path),
        "journal": journal,
        "canvas_mm": [canvas_w_r, canvas_h_r],
        "steps": len(steps),
        "overlays": len(overlays),
        "cjk_detected": cjk_detected,
        "assets": assets_report,
        "warnings": warnings,
    }
    if build_preview:
        proj_dir = yaml_path.parent / "figure.project"
        build_res = build_flow(yaml_path, proj_dir, quality="preview")
        result["preview_project"] = str(proj_dir)
        result["build_result"] = build_res
    return result


# ---------------------------------------------------------------------------
# PPTX -> flow.yaml importer & PPTX <-> flow.yaml bidirectional coordinate sync
# ---------------------------------------------------------------------------


def _color_hex_from_color_format(color_fmt: Any) -> str | None:
    try:
        rgb = color_fmt.rgb
        if rgb is not None:
            return f"#{str(rgb).upper()}"
    except (AttributeError, TypeError, ValueError):
        return None
    return None


def _solid_fill_and_alpha(shape: Any) -> tuple[str | None, float]:
    try:
        if shape.fill.type != MSO_FILL.SOLID:
            return None, 1.0
        hex_c = _color_hex_from_color_format(shape.fill.fore_color)
        if not hex_c:
            return None, 1.0
        alpha = 1.0
        solid = shape._element.find(f".//{_A_NS}solidFill")
        if solid is not None and len(solid):
            a_el = solid[0].find(f"{_A_NS}alpha")
            if a_el is not None and a_el.get("val"):
                alpha = _clamp(int(a_el.get("val")) / 100000.0, 0.0, 1.0)
        return hex_c, round(alpha, 3)
    except Exception:
        return None, 1.0


def _line_style(shape: Any, scale: float = 1.0) -> tuple[str | None, float | None, bool]:
    try:
        ln = shape._element.find(f".//{_A_NS}ln")
        if ln is None or ln.find(f"{_A_NS}noFill") is not None:
            return None, None, False
        col = None
        if shape.line.fill.type == MSO_FILL.SOLID:
            col = _color_hex_from_color_format(shape.line.color)
        elif ln.find(f"{_A_NS}solidFill") is not None:
            srgb = ln.find(f".//{_A_NS}srgbClr")
            if srgb is not None and srgb.get("val"):
                col = "#" + srgb.get("val").upper()
        width_pt: float | None = None
        w_attr = ln.get("w")
        if w_attr is not None:
            width_pt = round(_clamp(int(w_attr) / EMU_PER_PT * scale, 0.3, 6.0), 2)
        elif shape.line.width is not None:
            width_pt = round(_clamp(shape.line.width / EMU_PER_PT * scale, 0.3, 6.0), 2)
        dash = ln.find(f"{_A_NS}prstDash")
        dashed = dash is not None and dash.get("val", "solid") not in ("solid", "")
        return col, width_pt, dashed
    except Exception:
        return None, None, False


def _is_single_ascii_letter_math(txt: str) -> bool:
    """Return True if `txt` (ignoring surrounding whitespace) is a single ASCII math variable."""
    s = txt.strip()
    return len(s) == 1 and s.isascii() and s.isalpha()


def _format_math_script(txt: str, mode: str) -> str:
    prefix = "^" if mode == "super" else "_"
    if len(txt) == 1 and txt.isascii() and txt.isalnum():
        return f"{prefix}{txt}"
    return f"{prefix}{{{txt}}}"


def _coalesce_rich_runs(
    runs: list[tuple[str, str, bool]],
    *,
    normalize_scripts: bool = False,
) -> list[tuple[str, str, bool]]:
    """Coalesce adjacent rich runs with identical (mode, italic) into a canonical visual sequence."""
    out: list[tuple[str, str, bool]] = []
    for seg, mode, italic in runs:
        if not seg:
            continue
        eff_italic = bool(italic) if mode == "normal" else False
        eff_seg = _normalize_script_value(seg, mode) if normalize_scripts and mode in ("sub", "super") else seg
        if out and out[-1][1] == mode and out[-1][2] == eff_italic:
            out[-1] = (out[-1][0] + eff_seg, mode, eff_italic)
        else:
            out.append((eff_seg, mode, eff_italic))
    return out


def _canonical_rich_lines(text: str) -> list[list[tuple[str, str, bool]]]:
    """Parse multi-line rich text into canonical per-paragraph visual runs (matching add_pptx_rich_text)."""
    return [_coalesce_rich_runs(parse_rich_runs(line), normalize_scripts=True) for line in str(text).split("\n")]


def _is_plain_normal_safe(txt: str) -> bool:
    """Return True if plain text `txt` roundtrips through `parse_rich_runs` as exact upright normal text."""
    if not txt:
        return True
    return _coalesce_rich_runs(parse_rich_runs(txt), normalize_scripts=True) == _coalesce_rich_runs(
        [(txt, "normal", False)], normalize_scripts=True
    )


def _can_embed_in_mathrm(txt: str) -> bool:
    """Return True if `txt` roundtrips verbatim inside `$\\mathrm{...}$`."""
    if not txt or _MATHRM_FORBIDDEN_RE.search(txt):
        return False
    return _coalesce_rich_runs(
        parse_rich_runs(f"$\\mathrm{{{txt}}}$"), normalize_scripts=True
    ) == _coalesce_rich_runs([(txt, "normal", False)], normalize_scripts=True)


def _format_safe_normal_token(txt: str, *, force_wrap: bool = False) -> str:
    """Encode a normal upright run so `parse_rich_runs` recovers it verbatim with zero noise on safe text.

    Splits on whitespace first so wrapping-sensitive prose (e.g. `Sample A_1 after thermal treatment`)
    only wraps the minimal hazardous word token (`$\\mathrm{A_1}$`), keeping every space outside `$...$`
    for exact open_canvas word-wrapping parity.
    """
    if not txt:
        return ""
    expected = _coalesce_rich_runs([(txt, "normal", False)], normalize_scripts=True)
    if not force_wrap and _coalesce_rich_runs(parse_rich_runs(txt), normalize_scripts=True) == expected:
        return txt

    if not force_wrap and re.search(r"\s", txt):
        word_chunks = re.split(r"(\s+)", txt)
        encoded_words = [
            chunk if (not chunk or chunk.isspace()) else _format_safe_normal_token(chunk, force_wrap=False)
            for chunk in word_chunks
        ]
        word_cand = "".join(encoded_words)
        if _coalesce_rich_runs(parse_rich_runs(word_cand), normalize_scripts=True) == expected:
            return word_cand

    parts = _MATHRM_FORBIDDEN_RE.split(txt)

    def _encode_parts(wrap_all: bool) -> str:
        out_parts: list[str] = []
        for idx, part in enumerate(parts):
            if not part:
                continue
            if part == "\\":
                next_part = parts[idx + 1] if idx + 1 < len(parts) else ""
                if wrap_all or (next_part and next_part[0].isascii() and next_part[0].isalpha()):
                    out_parts.append(r"$\mathrm{\}$")
                else:
                    out_parts.append("\\")
                continue
            if part in ("{", "}", "$", "\n"):
                out_parts.append(part)
                continue
            next_part = parts[idx + 1] if idx + 1 < len(parts) else ""
            needs_wrap = (
                wrap_all
                or not _is_plain_normal_safe(part)
                or (next_part == "{" and part[-1] in ("_", "^"))
            )
            if needs_wrap and _can_embed_in_mathrm(part):
                out_parts.append(f"$\\mathrm{{{part}}}$")
            else:
                out_parts.append(part)
        return "".join(out_parts)

    candidate = _encode_parts(wrap_all=force_wrap)
    if _coalesce_rich_runs(parse_rich_runs(candidate), normalize_scripts=True) == expected:
        return candidate
    if not force_wrap:
        wrapped_all = _encode_parts(wrap_all=True)
        if _coalesce_rich_runs(parse_rich_runs(wrapped_all), normalize_scripts=True) == expected:
            return wrapped_all
    return candidate


def _format_paragraph_rich_runs(tokens: list[tuple[str, str, bool]]) -> str:
    """Reconstruct SciDrawing rich markup preserving `^{...}`, `_{...}`, and italic `$...$` math spans."""
    if not tokens:
        return ""

    # Normalize italic single-letter runs (splitting off leading/trailing whitespace so `$E$` stays crisp).
    raw_expanded: list[tuple[str, str, bool]] = []
    for txt, mode, italic in tokens:
        if mode == "normal" and italic and _is_single_ascii_letter_math(txt):
            lead_len = len(txt) - len(txt.lstrip())
            trail_len = len(txt) - len(txt.rstrip())
            core_end = len(txt) - trail_len if trail_len else len(txt)
            if lead_len:
                raw_expanded.append((txt[:lead_len], "normal", False))
            raw_expanded.append((txt[lead_len:core_end], "normal", True))
            if trail_len:
                raw_expanded.append((txt[core_end:], "normal", False))
        elif mode == "normal" and italic:
            # Handle contiguous italic math expressions like "k T" or "x = y" (all words length 1).
            words = re.findall(r"[A-Za-z]+", txt)
            if words and all(len(w) == 1 for w in words) and "$" not in txt:
                for seg in re.split(r"([A-Za-z])", txt):
                    if not seg:
                        continue
                    raw_expanded.append((seg, "normal", len(seg) == 1 and seg.isascii() and seg.isalpha()))
            else:
                raw_expanded.append((txt, "normal", False))
        else:
            raw_expanded.append((txt, mode, False))

    # Coalesce adjacent non-italic runs of the same mode (PowerPoint often splits edited runs like "_" + "1"),
    # while keeping individual italic math variables separate so `$x$$y$` stays italic.
    expanded: list[tuple[str, str, bool]] = []
    for txt, mode, italic in raw_expanded:
        if not txt:
            continue
        if expanded and not italic and not expanded[-1][2] and expanded[-1][1] == mode:
            expanded[-1] = (expanded[-1][0] + txt, mode, False)
        else:
            expanded.append((txt, mode, italic))

    def _is_math_var(idx: int) -> bool:
        t, m, it = expanded[idx]
        return m == "normal" and it and len(t) == 1 and t.isascii() and t.isalpha()

    def _is_safe_math_bridge(idx: int) -> bool:
        t, m, it = expanded[idx]
        if m != "normal" or it or not t:
            return False
        # Allow ONLY pure ASCII whitespace or plain inline math operators so delimiters/scripts never mutate.
        return len(t.strip()) <= 4 and all(ch in _SAFE_MATH_BRIDGE_CHARS for ch in t)

    def _format_plain_token(txt: str, mode: str) -> str:
        if mode == "super":
            return f"^{{{txt}}}"
        if mode == "sub":
            return f"_{{{txt}}}"
        return _format_safe_normal_token(txt)

    def _matches_expanded_slice(candidate: str, start: int, end: int) -> bool:
        expected = _coalesce_rich_runs(expanded[start:end], normalize_scripts=True)
        actual = _coalesce_rich_runs(parse_rich_runs(candidate), normalize_scripts=True)
        return actual == expected

    out: list[str] = []
    n = len(expanded)
    i = 0
    while i < n:
        if _is_math_var(i):
            math_buf: list[str] = [expanded[i][0]]
            prev_was_bare_var = True
            j = i + 1
            while j < n:
                t_j, m_j, it_j = expanded[j]
                if m_j in ("sub", "super") and "$" not in t_j:
                    cand_buf = math_buf + [_format_math_script(t_j, m_j)]
                    if _matches_expanded_slice("$" + "".join(cand_buf) + "$", i, j + 1):
                        math_buf = cand_buf
                        prev_was_bare_var = False
                        j += 1
                        continue
                    break
                if _is_math_var(j) and not prev_was_bare_var:
                    cand_buf = math_buf + [t_j]
                    if _matches_expanded_slice("$" + "".join(cand_buf) + "$", i, j + 1):
                        math_buf = cand_buf
                        prev_was_bare_var = True
                        j += 1
                        continue
                    break
                # Merge single-word hazardous upright tokens (e.g. literal `_1` in `$x\mathrm{_1}y$`)
                # inside `\mathrm{...}` only when no whitespace is swallowed and roundtrip equivalence holds.
                if (
                    m_j == "normal"
                    and not it_j
                    and not re.search(r"\s", t_j)
                    and not _is_plain_normal_safe(t_j)
                    and _can_embed_in_mathrm(t_j)
                ):
                    cand_buf = math_buf + [f"\\mathrm{{{t_j}}}"]
                    if _matches_expanded_slice("$" + "".join(cand_buf) + "$", i, j + 1):
                        math_buf = cand_buf
                        prev_was_bare_var = False
                        j += 1
                        continue
                # Bridge across short safe whitespace/inline-operator runs only when another math var follows.
                if _is_safe_math_bridge(j):
                    k = j + 1
                    while k < n and _is_safe_math_bridge(k):
                        k += 1
                    if k < n and _is_math_var(k):
                        cand_buf = math_buf + [expanded[b][0] for b in range(j, k + 1)]
                        if _matches_expanded_slice("$" + "".join(cand_buf) + "$", i, k + 1):
                            math_buf = cand_buf
                            prev_was_bare_var = True
                            j = k + 1
                            continue
                break
            out.append("$" + "".join(math_buf) + "$")
            i = j
            continue

        txt, mode, _ = expanded[i]
        out.append(_format_plain_token(txt, mode))
        i += 1

    merged_result = "".join(out)
    expected_all = _coalesce_rich_runs(expanded, normalize_scripts=True)
    if _coalesce_rich_runs(parse_rich_runs(merged_result), normalize_scripts=True) == expected_all:
        return merged_result

    # Roundtrip invariant fallback: emit every math variable as an isolated `$x$` token without bridging.
    unmerged_result = "".join(
        f"${txt}$" if _is_math_var(idx) else _format_plain_token(txt, mode)
        for idx, (txt, mode, _it) in enumerate(expanded)
    )
    unmerged_runs = _coalesce_rich_runs(parse_rich_runs(unmerged_result), normalize_scripts=True)
    if unmerged_runs == expected_all:
        return unmerged_result

    # Strict fallback: force-wrap normal tokens and script runs (handles literal `$` adjacent to `$x$` or scripts).
    strict_result = "".join(
        f"${txt}$"
        if _is_math_var(idx)
        else (
            _format_safe_normal_token(txt, force_wrap=True)
            if mode == "normal"
            else (f"${_format_math_script(txt, mode)}$" if "$" not in txt else _format_plain_token(txt, mode))
        )
        for idx, (txt, mode, _it) in enumerate(expanded)
    )
    strict_runs = _coalesce_rich_runs(parse_rich_runs(strict_result), normalize_scripts=True)
    if strict_runs == expected_all:
        return strict_result

    expected_visible = "".join(seg for seg, _, _ in expected_all)
    if "".join(seg for seg, _, _ in unmerged_runs) == expected_visible:
        return unmerged_result
    if "".join(seg for seg, _, _ in strict_runs) == expected_visible:
        return strict_result
    return "".join(_format_plain_token(txt, mode) for txt, mode, _ in expanded)


def _extract_rich_text_with_runs(
    text_frame: Any,
) -> tuple[str, float | None, bool, str | None, str | None, list[list[tuple[str, str, bool]]]]:
    """Extract SciDrawing rich markup, style metadata, and canonical per-paragraph PPTX runs."""
    para_texts: list[str] = []
    para_runs: list[list[tuple[str, str, bool]]] = []
    font_sizes: list[float] = []
    non_script_sizes: list[float] = []
    non_script_ws_sizes: list[float] = []
    bold_votes: list[bool] = []
    colors: list[str] = []
    align: str | None = None

    align_map = {
        PP_ALIGN.LEFT: "left",
        PP_ALIGN.CENTER: "center",
        PP_ALIGN.RIGHT: "right",
    }

    for para in text_frame.paragraphs:
        if align is None and para.alignment in align_map:
            align = align_map[para.alignment]
        p_pr = para._p.find(f"{_A_NS}pPr")
        def_rpr = p_pr.find(f"{_A_NS}defRPr") if p_pr is not None else None
        if para.runs:
            tokens: list[tuple[str, str, bool]] = []
            for run in para.runs:
                txt = run.text or ""
                if not txt:
                    continue
                rpr = run._r.find(f"{_A_NS}rPr")
                baseline = 0
                if rpr is not None and rpr.get("baseline") is not None:
                    try:
                        baseline = int(rpr.get("baseline"))
                    except ValueError:
                        baseline = 0
                if baseline > 0:
                    mode = "super"
                elif baseline < 0:
                    mode = "sub"
                else:
                    mode = "normal"

                if run.font.italic is not None:
                    is_italic = bool(run.font.italic)
                elif rpr is not None and rpr.get("i") is not None:
                    is_italic = rpr.get("i") in ("1", "true")
                elif def_rpr is not None and def_rpr.get("i") is not None:
                    is_italic = def_rpr.get("i") in ("1", "true")
                else:
                    is_italic = False

                tokens.append((txt, mode, is_italic))

                sz_pt: float | None = None
                if run.font.size is not None:
                    sz_pt = float(run.font.size.pt)
                elif rpr is not None and rpr.get("sz"):
                    sz_pt = int(rpr.get("sz")) / 100.0
                elif def_rpr is not None and def_rpr.get("sz"):
                    sz_pt = int(def_rpr.get("sz")) / 100.0
                if sz_pt is not None and sz_pt > 0:
                    font_sizes.append(sz_pt)
                    if mode == "normal":
                        if txt.strip():
                            non_script_sizes.append(sz_pt)
                        else:
                            non_script_ws_sizes.append(sz_pt)

                if run.font.bold is not None:
                    bold_votes.append(bool(run.font.bold))
                col = _color_hex_from_color_format(run.font.color)
                if col:
                    colors.append(col)
            para_texts.append(_format_paragraph_rich_runs(tokens))
            para_runs.append(_coalesce_rich_runs(tokens, normalize_scripts=True))
        else:
            raw_ptxt = para.text or ""
            para_texts.append(_format_safe_normal_token(raw_ptxt))
            para_runs.append(_coalesce_rich_runs([(raw_ptxt, "normal", False)], normalize_scripts=True))
            if def_rpr is not None and def_rpr.get("sz"):
                sz_pt = int(def_rpr.get("sz")) / 100.0
                font_sizes.append(sz_pt)
                if raw_ptxt.strip():
                    non_script_sizes.append(sz_pt)

    while para_texts and not para_texts[-1].strip():
        para_texts.pop()
        para_runs.pop()
    while para_texts and not para_texts[0].strip():
        para_texts.pop(0)
        para_runs.pop(0)

    joined = "\n".join(para_texts)
    if non_script_sizes:
        size_pt: float | None = float(median(non_script_sizes))
    elif non_script_ws_sizes:
        size_pt = float(median(non_script_ws_sizes))
    else:
        size_pt = font_sizes[0] if font_sizes else None
    is_bold = bool(bold_votes) and (sum(1 for b in bold_votes if b) >= len(bold_votes) / 2.0)
    color_hex = colors[0] if colors else None
    return joined, size_pt, is_bold, color_hex, align, para_runs


def _extract_rich_text(text_frame: Any) -> tuple[str, float | None, bool, str | None, str | None]:
    """Extract SciDrawing rich markup (preserving `^{...}`, `_{...}`, italic `$...$` math),
    non-script median font size, bold, color, and alignment."""
    joined, size_pt, is_bold, color_hex, align, _ = _extract_rich_text_with_runs(text_frame)
    return joined, size_pt, is_bold, color_hex, align


def _iter_slide_shapes(
    shapes: Any,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
) -> list[tuple[Any, float, float, float, float]]:
    """Flatten slide shapes (including grouped shapes) into slide-EMU bounding boxes."""
    out: list[tuple[Any, float, float, float, float]] = []
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            grp_sp_pr = sh._element.find("{*}grpSpPr")
            xfrm = grp_sp_pr.find(f"{_A_NS}xfrm") if grp_sp_pr is not None else None
            if xfrm is not None:
                off = xfrm.find(f"{_A_NS}off")
                ext = xfrm.find(f"{_A_NS}ext")
                ch_off = xfrm.find(f"{_A_NS}chOff")
                ch_ext = xfrm.find(f"{_A_NS}chExt")
                if None not in (off, ext, ch_off, ch_ext):
                    gx = float(off.get("x", 0))
                    gy = float(off.get("y", 0))
                    gw = max(1.0, float(ext.get("cx", 1)))
                    gh = max(1.0, float(ext.get("cy", 1)))
                    cx = float(ch_off.get("x", 0))
                    cy = float(ch_off.get("y", 0))
                    cw = max(1.0, float(ch_ext.get("cx", 1)))
                    ch = max(1.0, float(ch_ext.get("cy", 1)))
                    nsx = scale_x * (gw / cw)
                    nsy = scale_y * (gh / ch)
                    nox = offset_x + gx * scale_x - cx * nsx
                    noy = offset_y + gy * scale_y - cy * nsy
                    out.extend(_iter_slide_shapes(sh.shapes, nox, noy, nsx, nsy))
                    continue
            out.extend(_iter_slide_shapes(sh.shapes, offset_x, offset_y, scale_x, scale_y))
            continue

        left = offset_x + float(sh.left or 0) * scale_x
        top = offset_y + float(sh.top or 0) * scale_y
        width = float(sh.width or 0) * scale_x
        height = float(sh.height or 0) * scale_y
        out.append((sh, left, top, width, height))
    return out


def _clamp_text_overlay_in_canvas(
    overlay: dict[str, Any],
    canvas_w: float,
    canvas_h: float,
    font_family: str = "Arial",
    cjk_font_family: str | None = None,
) -> None:
    """Nudge a text overlay's ``pos`` strictly inside canvas bounds if its bbox protrudes."""
    tmp = {
        "id": overlay["id"],
        "type": "text",
        "x_mm": overlay["pos"][0],
        "y_mm": overlay["pos"][1],
        "text": overlay["text"],
        "font_size_pt": overlay.get("font_size_pt", 9.0),
        "bold": overlay.get("bold", False),
        "align": overlay.get("align", "center"),
        "bg_color": overlay.get("bg_color"),
        "border_color": overlay.get("border_color"),
        "pad_mm": overlay.get("pad_mm", 1.2),
    }
    if "w_mm" in overlay:
        tmp["w_mm"] = overlay["w_mm"]
    if "cjk_font_family" in overlay:
        tmp["cjk_font_family"] = overlay["cjk_font_family"]
    x0, y0, x1, y1 = mark_bounds(tmp, font_family, cjk_font=cjk_font_family)
    dx = 0.0
    dy = 0.0
    margin = 0.5
    if x0 < margin:
        dx = margin - x0
    elif x1 > canvas_w - margin:
        dx = (canvas_w - margin) - x1
    if y0 < margin:
        dy = margin - y0
    elif y1 > canvas_h - margin:
        dy = (canvas_h - margin) - y1
    overlay["pos"] = [
        _r2(_clamp(overlay["pos"][0] + dx, margin, canvas_w - margin)),
        _r2(_clamp(overlay["pos"][1] + dy, margin, canvas_h - margin)),
    ]


def _connector_endpoints_mm(
    shape: Any,
    left_emu: float,
    top_emu: float,
    width_emu: float,
    height_emu: float,
    scale: float,
) -> tuple[float, float, float, float]:
    """Read connector start/end coordinates honoring DrawingML ``flipH`` / ``flipV``."""
    xfrm = shape._element.find(f".//{_A_NS}xfrm")
    flip_h = xfrm is not None and xfrm.get("flipH") in ("1", "true")
    flip_v = xfrm is not None and xfrm.get("flipV") in ("1", "true")
    x1_emu = left_emu + width_emu if flip_h else left_emu
    x2_emu = left_emu if flip_h else left_emu + width_emu
    y1_emu = top_emu + height_emu if flip_v else top_emu
    y2_emu = top_emu if flip_v else top_emu + height_emu
    return (
        x1_emu / EMU_PER_MM * scale,
        y1_emu / EMU_PER_MM * scale,
        x2_emu / EMU_PER_MM * scale,
        y2_emu / EMU_PER_MM * scale,
    )


def import_from_pptx(
    pptx_path: Path,
    out_dir: Path,
    *,
    journal: str = "nature_double",
    paper_style: str | None = None,
    slide_index: int = 0,
) -> dict[str, Any]:
    """Import a PowerPoint draft slide into a clean, immediately buildable ``free_canvas`` project."""
    src_pptx = Path(pptx_path)
    if not src_pptx.is_file():
        raise FileNotFoundError(f"PPTX file not found: {src_pptx}")

    dest_dir = Path(out_dir)
    assets_dir = dest_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    prs = Presentation(str(src_pptx))
    if not prs.slides:
        raise ValueError(f"PPTX contains no slides: {src_pptx}")
    if not 0 <= slide_index < len(prs.slides):
        raise ValueError(f"slide_index={slide_index} out of range (0..{len(prs.slides) - 1})")
    slide = prs.slides[slide_index]

    slide_w_mm = prs.slide_width / EMU_PER_MM
    slide_h_mm = prs.slide_height / EMU_PER_MM
    target_w_mm, _, _ = _journal_dimensions(journal)
    scale = target_w_mm / max(slide_w_mm, 1e-6)
    canvas_w = _r2(target_w_mm)
    canvas_h = _r2(slide_h_mm * scale)

    steps: list[dict[str, Any]] = []
    overlays: list[dict[str, Any]] = []
    warnings: list[str] = []
    extracted_by_sha: dict[str, str] = {}
    used_step_ids: set[str] = set()
    used_overlay_ids: set[str] = set()
    cjk_detected = False

    flat_shapes = _iter_slide_shapes(slide.shapes)
    for z_idx, (sh, l_emu, t_emu, w_emu, h_emu) in enumerate(flat_shapes):
        x = l_emu / EMU_PER_MM * scale
        y = t_emu / EMU_PER_MM * scale
        w = w_emu / EMU_PER_MM * scale
        h = h_emu / EMU_PER_MM * scale

        is_placeholder = sh.shape_type == MSO_SHAPE_TYPE.PLACEHOLDER
        is_pic_placeholder = is_placeholder and sh._element.tag.endswith("}pic")

        # 1. Embedded pictures (and populated picture placeholders) -> free_canvas image steps
        if sh.shape_type in (MSO_SHAPE_TYPE.PICTURE, MSO_SHAPE_TYPE.LINKED_PICTURE) or is_pic_placeholder:
            if w <= 0.2 or h <= 0.2:
                warnings.append(f"Skipped degenerate picture '{sh.name}' ({w:.2f}x{h:.2f} mm).")
                continue
            try:
                blob = sh.image.blob
                raw_ext = "." + (sh.image.ext or "png").lower().lstrip(".")
            except Exception as exc:
                # Office 16 / PowerPoint 365 may store SVG pictures via <asvg:svgBlip r:embed="..."/>
                # with no fallback raster on <a:blip>. Extract the native vector SVG losslessly!
                svg_blob = None
                try:
                    for sub in sh._element.iter():
                        if sub.tag.rsplit("}", 1)[-1] == "svgBlip":
                            rid = sub.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
                            if rid and rid in sh.part.rels:
                                rel_obj = sh.part.rels[rid]
                                if not getattr(rel_obj, "is_external", False):
                                    cand = rel_obj.target_part.blob
                                    head = cand.lstrip()[:256].lower()
                                    if b"<svg" in head or str(rel_obj.target_ref).lower().endswith(".svg"):
                                        svg_blob = cand
                                        break
                except Exception:
                    svg_blob = None
                if svg_blob is not None:
                    digest = hashlib.sha256(svg_blob).hexdigest()
                    if digest not in extracted_by_sha:
                        fname = f"svg_{digest[:16]}.svg"
                        (assets_dir / fname).write_bytes(svg_blob)
                        extracted_by_sha[digest] = f"assets/{fname}"
                    rel_svg = extracted_by_sha[digest]
                    x_c = _r2(_clamp(x, 0.0, max(0.0, canvas_w - 0.5)))
                    y_c = _r2(_clamp(y, 0.0, max(0.0, canvas_h - 0.5)))
                    w_c = _r2(_clamp(w, 0.5, canvas_w - x_c))
                    h_c = _r2(_clamp(h, 0.5, canvas_h - y_c))
                    step_id = _sanitize_id(sh.name.lower().removeprefix("external_svg:"), f"svg_{len(steps) + 1}", used_step_ids)
                    steps.append({
                        "id": step_id,
                        "unit": "mm",
                        "x": x_c,
                        "y": y_c,
                        "w": w_c,
                        "h": h_c,
                        "z_index": z_idx,
                        "chrome": "none",
                        "label_position": "none",
                        "asset": {
                            "model": "plot_svg",
                            "svg_file": rel_svg,
                            "plotting_tool": "PowerPoint imported SVG",
                        },
                    })
                    continue
                part_hint = ""
                try:
                    blip = sh._element.find(f".//{_A_NS}blip")
                    if blip is not None:
                        rid = blip.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed") or blip.get(
                            "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}link"
                        )
                        if rid and rid in sh.part.rels:
                            target_ref = str(sh.part.rels[rid].target_ref)
                            suffix = Path(target_ref).suffix.lower()
                            if suffix:
                                part_hint = f" (format '{suffix}')"
                except Exception:
                    part_hint = ""
                warnings.append(f"Skipped unreadable or linked picture '{sh.name}'{part_hint}: {exc}")
                continue
            if raw_ext == ".jpeg":
                raw_ext = ".jpg"
            if raw_ext not in _SUPPORTED_IMAGE_EXTS:
                try:
                    with Image.open(io.BytesIO(blob)) as conv_im:
                        buf = io.BytesIO()
                        conv_im.convert("RGBA").save(buf, format="PNG")
                        blob = buf.getvalue()
                    raw_ext = ".png"
                except Exception as exc:
                    warnings.append(
                        f"Skipped unsupported picture '{sh.name}' (format '{raw_ext}'): {exc}"
                    )
                    continue
            digest = hashlib.sha256(blob).hexdigest()
            if digest not in extracted_by_sha:
                fname = f"img_{digest[:16]}{raw_ext}"
                (assets_dir / fname).write_bytes(blob)
                extracted_by_sha[digest] = f"assets/{fname}"
            rel_img = extracted_by_sha[digest]

            x_c = _r2(_clamp(x, 0.0, max(0.0, canvas_w - 0.5)))
            y_c = _r2(_clamp(y, 0.0, max(0.0, canvas_h - 0.5)))
            w_c = _r2(_clamp(w, 0.5, canvas_w - x_c))
            h_c = _r2(_clamp(h, 0.5, canvas_h - y_c))

            asset: dict[str, Any] = {
                "model": "image",
                "image_file": rel_img,
                "source_kind": "external_figure",
                "evidence_type": "schematic",
                "fit": "contain",
            }
            cl = float(getattr(sh, "crop_left", 0.0) or 0.0)
            cr = float(getattr(sh, "crop_right", 0.0) or 0.0)
            ct = float(getattr(sh, "crop_top", 0.0) or 0.0)
            cb = float(getattr(sh, "crop_bottom", 0.0) or 0.0)
            if any(abs(v) > 1e-4 for v in (cl, cr, ct, cb)):
                u0 = _clamp(cl, 0.0, 0.98)
                v0 = _clamp(ct, 0.0, 0.98)
                u1 = _clamp(1.0 - cr, u0 + 0.01, 1.0)
                v1 = _clamp(1.0 - cb, v0 + 0.01, 1.0)
                if u1 > u0 + 1e-3 and v1 > v0 + 1e-3:
                    asset["crop_uv"] = [round(u0, 4), round(v0, 4), round(u1, 4), round(v1, 4)]

            prst_el = sh._element.spPr.find(f"{_A_NS}prstGeom")
            prst = prst_el.get("prst") if prst_el is not None else None
            if prst == "ellipse":
                asset["clip"] = "circle"
                asset["fit"] = "cover"
            elif prst == "roundRect":
                asset["clip"] = "rounded"
                asset["fit"] = "cover"

            line_col, line_w, _ = _line_style(sh, scale=scale)
            if line_col and line_w and line_w > 0:
                asset["border_color"] = line_col
                asset["border_width_pt"] = line_w

            step_id = _sanitize_id(sh.name.lower().removeprefix("image_"), f"img_{len(steps) + 1}", used_step_ids)
            steps.append(
                {
                    "id": step_id,
                    "unit": "mm",
                    "x": x_c,
                    "y": y_c,
                    "w": w_c,
                    "h": h_c,
                    "z_index": z_idx,
                    "asset": asset,
                }
            )
            continue

        # 2. Connectors / Lines / Arrows -> arrow or divider overlay
        if sh.shape_type == MSO_SHAPE_TYPE.LINE or hasattr(sh, "begin_x"):
            x1, y1, x2, y2 = _connector_endpoints_mm(sh, l_emu, t_emu, w_emu, h_emu, scale)
            x1 = _r2(_clamp(x1, 0.2, canvas_w - 0.2))
            y1 = _r2(_clamp(y1, 0.2, canvas_h - 0.2))
            x2 = _r2(_clamp(x2, 0.2, canvas_w - 0.2))
            y2 = _r2(_clamp(y2, 0.2, canvas_h - 0.2))
            if math.hypot(x2 - x1, y2 - y1) < 0.2:
                continue

            ln = sh._element.find(f".//{_A_NS}ln")
            head_el = ln.find(f"{_A_NS}headEnd") if ln is not None else None
            tail_el = ln.find(f"{_A_NS}tailEnd") if ln is not None else None
            has_head = head_el is not None and head_el.get("type", "none") not in ("none", "")
            has_tail = tail_el is not None and tail_el.get("type", "none") not in ("none", "")

            line_col, line_w, dashed = _line_style(sh, scale=scale)
            ov_kind = "arrow" if (has_head or has_tail) else "divider"
            if has_head and not has_tail:
                x1, y1, x2, y2 = x2, y2, x1, y1

            ov_id = _sanitize_id(sh.name.lower(), f"{ov_kind}_{len(overlays) + 1}", used_overlay_ids)
            ov: dict[str, Any] = {
                "id": ov_id,
                "type": ov_kind,
                "unit": "mm",
                "from": [x1, y1],
                "to": [x2, y2],
                "z_index": z_idx,
                "color": line_col or "#22344B",
                "width_pt": line_w or 1.0,
            }
            if has_head and has_tail:
                ov["bidirectional"] = True
            if dashed:
                ov["dashed"] = True
            overlays.append(ov)
            continue

        # 3. Text boxes & text placeholders -> native text overlay
        if sh.shape_type == MSO_SHAPE_TYPE.TEXT_BOX or (
            is_placeholder
            and getattr(sh, "has_text_frame", False)
            and not getattr(sh, "has_table", False)
            and not getattr(sh, "has_chart", False)
        ):
            if not sh.has_text_frame:
                continue
            rich_txt, raw_pt, is_bold, text_col, align = _extract_rich_text(sh.text_frame)
            if not rich_txt.strip():
                continue
            if _has_cjk(rich_txt):
                cjk_detected = True
            scaled_pt = (raw_pt if raw_pt is not None else 10.0) * scale
            # Compiler enforces hard min_font_pt >= 7.0 (which also satisfies >= 6.0 pt).
            if scaled_pt < 7.0:
                warnings.append(
                    f"Clamped textbox '{sh.name}' font size from {scaled_pt:.1f} pt to 7.0 pt for journal legibility."
                )
            font_pt = round(_clamp(scaled_pt, 7.0, 72.0), 1)
            eff_align = align or "left"
            n_lines = max(1, len(rich_txt.split("\n")))
            line_step = font_pt * 25.4 / 72.0 * 1.15
            if eff_align == "left":
                px = x
            elif eff_align == "right":
                px = x + w
            else:
                px = x + w * 0.5
            py = y + max(line_step * 0.5, (h - (n_lines - 1) * line_step) * 0.5)

            ov_id = _sanitize_id(sh.name.lower(), f"text_{len(overlays) + 1}", used_overlay_ids)
            ov_txt: dict[str, Any] = {
                "id": ov_id,
                "type": "text",
                "unit": "mm",
                "pos": [_r2(px), _r2(py)],
                "text": rich_txt,
                "font_size_pt": font_pt,
                "align": eff_align,
                "color": text_col or "#1E293B",
                "z_index": z_idx,
            }
            if is_bold:
                ov_txt["bold"] = True
            bg_col, bg_alpha = _solid_fill_and_alpha(sh)
            if bg_col:
                ov_txt["bg_color"] = bg_col
                if bg_alpha < 0.999:
                    ov_txt["bg_opacity"] = bg_alpha
            bd_col, bd_w, _ = _line_style(sh, scale=scale)
            if bd_col and bd_w:
                ov_txt["border_color"] = bd_col
                ov_txt["border_width_pt"] = bd_w
            _clamp_text_overlay_in_canvas(
                ov_txt, canvas_w, canvas_h, cjk_font_family=("SimSun" if cjk_detected else None)
            )
            overlays.append(ov_txt)
            continue

        # 4. AutoShapes -> box / ring / arrow overlays
        if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
            if w <= 0.2 or h <= 0.2:
                continue
            prst_el = sh._element.spPr.find(f"{_A_NS}prstGeom")
            prst = prst_el.get("prst") if prst_el is not None else ""
            fill_col, fill_alpha = _solid_fill_and_alpha(sh)
            line_col, line_w, dashed = _line_style(sh, scale=scale)

            # Directional block arrows -> clean native arrow overlay
            if prst in ("rightArrow", "leftArrow", "upArrow", "downArrow", "leftRightArrow"):
                cy = _r2(_clamp(y + h * 0.5, 0.2, canvas_h - 0.2))
                cx = _r2(_clamp(x + w * 0.5, 0.2, canvas_w - 0.2))
                if prst == "rightArrow":
                    p0, p1 = [_r2(_clamp(x, 0.2, canvas_w - 0.2)), cy], [_r2(_clamp(x + w, 0.2, canvas_w - 0.2)), cy]
                elif prst == "leftArrow":
                    p0, p1 = [_r2(_clamp(x + w, 0.2, canvas_w - 0.2)), cy], [_r2(_clamp(x, 0.2, canvas_w - 0.2)), cy]
                elif prst == "downArrow":
                    p0, p1 = [cx, _r2(_clamp(y, 0.2, canvas_h - 0.2))], [cx, _r2(_clamp(y + h, 0.2, canvas_h - 0.2))]
                elif prst == "upArrow":
                    p0, p1 = [cx, _r2(_clamp(y + h, 0.2, canvas_h - 0.2))], [cx, _r2(_clamp(y, 0.2, canvas_h - 0.2))]
                else:
                    p0, p1 = [_r2(_clamp(x, 0.2, canvas_w - 0.2)), cy], [_r2(_clamp(x + w, 0.2, canvas_w - 0.2)), cy]
                ov_id = _sanitize_id(sh.name.lower(), f"arrow_{len(overlays) + 1}", used_overlay_ids)
                ov_arr: dict[str, Any] = {
                    "id": ov_id,
                    "type": "arrow",
                    "unit": "mm",
                    "from": p0,
                    "to": p1,
                    "z_index": z_idx,
                    "color": fill_col or line_col or "#22344B",
                    "width_pt": line_w or 1.4,
                }
                if prst == "leftRightArrow":
                    ov_arr["bidirectional"] = True
                overlays.append(ov_arr)
                continue

            rich_txt, raw_pt, is_bold, text_col, _ = (
                _extract_rich_text(sh.text_frame) if sh.has_text_frame else ("", None, False, None, None)
            )
            if _has_cjk(rich_txt):
                cjk_detected = True

            if prst == "ellipse" or getattr(sh, "auto_shape_type", None) == MSO_SHAPE.OVAL:
                rx = _r2(max(0.4, min(w * 0.5, canvas_w * 0.5 - 0.2)))
                ry = _r2(max(0.4, min(h * 0.5, canvas_h * 0.5 - 0.2)))
                cx = _r2(_clamp(x + w * 0.5, rx + 0.1, canvas_w - rx - 0.1))
                cy = _r2(_clamp(y + h * 0.5, ry + 0.1, canvas_h - ry - 0.1))
                ov_id = _sanitize_id(sh.name.lower(), f"ring_{len(overlays) + 1}", used_overlay_ids)
                ov_ring: dict[str, Any] = {
                    "id": ov_id,
                    "type": "ring",
                    "unit": "mm",
                    "pos": [cx, cy],
                    "rx": rx,
                    "ry": ry,
                    "z_index": z_idx,
                    "color": line_col or fill_col or "#22344B",
                    "width_pt": line_w or 1.0,
                }
                if fill_col:
                    ov_ring["fill"] = fill_col
                    ov_ring["fill_opacity"] = fill_alpha
                if dashed:
                    ov_ring["dashed"] = True
                if rich_txt.strip():
                    ov_ring["text"] = rich_txt
                    ov_ring["font_size_pt"] = round(_clamp((raw_pt or 10.0) * scale, 7.0, 72.0), 1)
                    if is_bold:
                        ov_ring["bold"] = True
                overlays.append(ov_ring)
                continue

            # Rectangles / rounded rectangles / fallback closed shapes -> box overlay
            x_c = _r2(_clamp(x, 0.1, max(0.1, canvas_w - 0.6)))
            y_c = _r2(_clamp(y, 0.1, max(0.1, canvas_h - 0.6)))
            w_c = _r2(_clamp(w, 0.5, canvas_w - x_c - 0.1))
            h_c = _r2(_clamp(h, 0.5, canvas_h - y_c - 0.1))
            ov_id = _sanitize_id(sh.name.lower(), f"box_{len(overlays) + 1}", used_overlay_ids)
            ov_box: dict[str, Any] = {
                "id": ov_id,
                "type": "box",
                "unit": "mm",
                "pos": [x_c, y_c],
                "w": w_c,
                "h": h_c,
                "z_index": z_idx,
                "color": line_col or text_col or "#22344B",
                "width_pt": line_w or 0.8,
            }
            if prst == "roundRect":
                adj = 0.16667
                try:
                    if len(sh.adjustments) > 0:
                        adj = float(sh.adjustments[0])
                except Exception:
                    pass
                ov_box["corner_radius_mm"] = _r2(_clamp(adj * min(w_c, h_c), 0.2, min(w_c, h_c) * 0.5))
            if fill_col:
                ov_box["fill"] = fill_col
                ov_box["fill_opacity"] = fill_alpha
            if dashed:
                ov_box["dashed"] = True
            if rich_txt.strip():
                ov_box["text"] = rich_txt
                ov_box["font_size_pt"] = round(_clamp((raw_pt or 10.0) * scale, 7.0, 72.0), 1)
                if is_bold:
                    ov_box["bold"] = True
            overlays.append(ov_box)
            continue

        # 5. Warn on unsupported shapes (TABLE, FREEFORM, CHART, etc.)
        if getattr(sh, "has_table", False):
            shape_kind = "TABLE"
        elif getattr(sh, "has_chart", False):
            shape_kind = "CHART"
        else:
            shape_kind = getattr(sh.shape_type, "name", str(sh.shape_type))
        warnings.append(f"Skipped unsupported PPTX shape '{sh.name}' (type={shape_kind}).")

    # Resolve accidental text-overlay overlaps (e.g. after clamping tiny PPTX fonts up to 7 pt)
    # so the imported flow.yaml always builds cleanly without HARD_CONSTRAINT_FAIL.
    imp_cjk = "SimSun" if cjk_detected else None
    text_ovs = [ov for ov in overlays if ov.get("type") == "text"]
    for _ in range(4):
        shifted = False
        for i in range(len(text_ovs)):
            for j in range(i + 1, len(text_ovs)):
                a, b = text_ovs[i], text_ovs[j]
                tmp_a = {**a, "x_mm": a["pos"][0], "y_mm": a["pos"][1]}
                tmp_b = {**b, "x_mm": b["pos"][0], "y_mm": b["pos"][1]}
                ba, bb = mark_bounds(tmp_a, "Arial", cjk_font=imp_cjk), mark_bounds(tmp_b, "Arial", cjk_font=imp_cjk)
                if boxes_overlap(ba, bb, pad=0.25):
                    dy = (ba[3] + 0.4) - bb[1]
                    b["pos"] = [b["pos"][0], _r2(b["pos"][1] + dy)]
                    _clamp_text_overlay_in_canvas(b, canvas_w, canvas_h, cjk_font_family=imp_cjk)
                    shifted = True
        if not shifted:
            break

    # free_canvas requires at least one step; synthesize a transparent backdrop if PPTX had 0 pictures.
    if not steps:
        bg_path = assets_dir / "canvas_backdrop.png"
        Image.new("RGBA", (64, 64), (255, 255, 255, 0)).save(bg_path)
        steps.append(
            {
                "id": "canvas_backdrop",
                "unit": "mm",
                "x": 0.0,
                "y": 0.0,
                "w": canvas_w,
                "h": canvas_h,
                "z_index": -1,
                "asset": {
                    "model": "image",
                    "image_file": "assets/canvas_backdrop.png",
                    "source_kind": "external_figure",
                    "evidence_type": "schematic",
                    "fit": "fill",
                },
            }
        )
        warnings.append(
            "No embedded pictures found on slide; added a transparent backdrop step so flow.yaml builds cleanly."
        )

    flow_doc: dict[str, Any] = {
        "layout": "free_canvas",
        "title": src_pptx.stem,
        "canvas": [canvas_w, canvas_h],
        "style": "flat",
        "font_family": "Arial",
    }
    if cjk_detected:
        flow_doc["cjk_font_family"] = "SimSun"
    if paper_style:
        flow_doc["paper_style"] = paper_style
    flow_doc["steps"] = steps
    if overlays:
        flow_doc["overlays"] = overlays

    flow_yaml_path = dest_dir / "flow.yaml"
    headers = [
        f"Imported from '{src_pptx.name}' (slide {slide_index + 1}) scaled proportionally to '{journal}' ({canvas_w} x {canvas_h} mm).",
        "Edit coordinates or text here, or use sync_from_pptx / preview_server for interactive layout tweaks.",
    ]
    dump_yaml_rt(_build_commented_flow_doc(flow_doc, headers), flow_yaml_path, backup=False)

    return {
        "flow_yaml": str(flow_yaml_path),
        "assets_extracted": len(extracted_by_sha),
        "steps": len(steps),
        "overlays": len(overlays),
        "canvas_mm": [canvas_w, canvas_h],
        "warnings": warnings,
    }


def _resolve_canvas_mm(flow: dict[str, Any]) -> tuple[float, float]:
    raw = flow.get("canvas") or CANVAS_PRESETS.get(flow.get("canvas_preset"), (180.0, 110.0))
    return float(raw[0]), float(raw[1])


def _step_yaml_rect_mm(step: dict[str, Any], canvas_w: float, canvas_h: float) -> tuple[float, float, float, float]:
    unit = step.get("unit", "auto")
    vals = []
    for axis, size, dim in (("x", "w", canvas_w), ("y", "h", canvas_h)):
        for field, default in ((axis, 0.0), (size, dim if unit == "mm" else 1.0)):
            v = float(step.get(field, default))
            vals.append(v * dim if unit != "mm" and v <= 1.0 else v)
    return vals[0], vals[2], vals[1], vals[3]


def _text_changed(
    old_text: str,
    new_rich_text: str,
    *,
    expected_wrapped: str | None = None,
    pptx_runs: list[list[tuple[str, str, bool]]] | None = None,
) -> bool:
    """Return True only when PPTX text differs visually from the existing spec/wrapped text."""
    candidates = [old_text]
    if expected_wrapped is not None and expected_wrapped != old_text:
        candidates.append(expected_wrapped)
    if any(cand == new_rich_text for cand in candidates):
        return False
    new_lines = _canonical_rich_lines(new_rich_text)
    for cand in candidates:
        cand_lines = _canonical_rich_lines(cand)
        if cand_lines == new_lines:
            return False
        if pptx_runs is not None and cand_lines == pptx_runs:
            return False
    return True


def sync_from_pptx(
    pptx_path: Path,
    flow_yaml: Path,
    *,
    slide_index: int = 0,
    dry_run: bool = False,
    backup: bool = True,
) -> dict[str, Any]:
    """Sync shape moves/resizes and text edits from an edited PPTX back into ``flow.yaml``."""
    src_pptx = Path(pptx_path)
    yaml_path = Path(flow_yaml)
    if not src_pptx.is_file():
        raise FileNotFoundError(f"PPTX file not found: {src_pptx}")
    if not yaml_path.is_file():
        raise FileNotFoundError(f"flow.yaml not found: {yaml_path}")

    prs = Presentation(str(src_pptx))
    if not prs.slides or not 0 <= slide_index < len(prs.slides):
        raise ValueError(f"slide_index={slide_index} out of range (0..{len(prs.slides) - 1})")
    slide = prs.slides[slide_index]

    try:
        flow = load_flow_spec(yaml_path)
    except Exception:
        flow = dict(load_yaml_rt(yaml_path))

    canvas_w, canvas_h = _resolve_canvas_mm(flow)
    slide_w_mm = prs.slide_width / EMU_PER_MM
    slide_h_mm = prs.slide_height / EMU_PER_MM
    sx = canvas_w / max(slide_w_mm, 1e-6)
    sy = canvas_h / max(slide_h_mm, 1e-6)

    # Compute exact expected emitted geometry via flow_to_ir + layer_rects + canvas_marks.
    expected_step_rects: dict[str, tuple[float, float, float, float]] = {}
    resolved_step_slots: dict[str, tuple[float, float, float, float]] = {}
    expected_overlays_ir: dict[str, dict[str, Any]] = {}
    expected_parts_by_id: dict[str, dict[str, Any]] = {}
    overlay_draw_order: dict[str, tuple[int | float, int]] = {}
    fig_font = flow.get("font_family", "Arial")
    fig_cjk = flow.get("cjk_font_family")
    try:
        ir = flow_to_ir(flow, yaml_path, data_dir=None)
        fig_font = ir["meta"].get("font_family", fig_font)
        fig_cjk = ir["meta"].get("cjk_font_family", fig_cjk)
        rects = layer_rects(ir, yaml_path.parent)
        scene_nodes = [n for n in ir["layout"]["nodes"] if n["kind"] == "scene_group"]
        for idx, (step, node) in enumerate(zip(flow.get("steps", []), scene_nodes)):
            canon = str(step.get("id") if step.get("id") is not None else idx + 1)
            nid = node["node_id"]
            slot_rect = (
                float(node["x_mm"]),
                float(node["y_mm"]),
                float(node["w_mm"]),
                float(node["h_mm"]),
            )
            resolved_step_slots[canon] = slot_rect
            if nid in rects:
                expected_step_rects[canon] = tuple(float(v) for v in rects[nid][0])
            else:
                expected_step_rects[canon] = slot_rect
        num_layout_nodes = len(ir["layout"].get("nodes", []))
        for ov_idx, ov_ir in enumerate(ir["layout"].get("overlays", [])):
            expected_overlays_ir[ov_ir["id"]] = ov_ir
            z_val = ov_ir.get("z_index")
            overlay_draw_order[ov_ir["id"]] = (
                z_val if isinstance(z_val, (int, float)) and not isinstance(z_val, bool) else (num_layout_nodes + ov_idx),
                ov_idx,
            )
        for part in canvas_marks(ir, yaml_path.parent):
            expected_parts_by_id[part["id"]] = part
    except Exception:
        # Fallback if flow contains future/unrecognized fields: derive directly from raw YAML.
        for idx, step in enumerate(flow.get("steps", [])):
            canon = str(step.get("id") if step.get("id") is not None else idx + 1)
            expected_step_rects[canon] = _step_yaml_rect_mm(step, canvas_w, canvas_h)
        for ov_idx, ov in enumerate(flow.get("overlays", [])):
            if isinstance(ov, dict):
                oid = str(ov.get("id") if ov.get("id") is not None else f"canvas_{ov_idx}")
                z_val = ov.get("z_index")
                overlay_draw_order.setdefault(
                    oid,
                    (z_val if isinstance(z_val, (int, float)) and not isinstance(z_val, bool) else ov_idx, ov_idx),
                )

    def _is_bare_line_connector(sh: Any) -> bool:
        is_line = sh.shape_type == MSO_SHAPE_TYPE.LINE or (hasattr(sh, "begin_x") and hasattr(sh, "end_x"))
        return bool(is_line) and not bool(getattr(sh, "has_text_frame", False))

    def _expected_tbar_cap_box(ir_ov: dict[str, Any] | None, role: str) -> tuple[float, float, float, float] | None:
        if not ir_ov or ir_ov.get("type") != "arrow":
            return None
        start_style, end_style = _resolve_overlay_arrow_heads(ir_ov)
        if (role == "start" and start_style != "tbar") or (role == "end" and end_style != "tbar"):
            return None
        p0 = (float(ir_ov["x_mm"]), float(ir_ov["y_mm"]))
        p2 = (float(ir_ov["x2_mm"]), float(ir_ov["y2_mm"]))
        bend = ir_ov.get("bend_mm")
        if bend:
            p1 = ((p0[0] + p2[0]) * 0.5, (p0[1] + p2[1]) * 0.5 + float(bend))
            pts = [_quad_eval(p0, p1, p2, i / 24.0) for i in range(25)]
            path_len = sum(
                math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
                for i in range(1, len(pts))
            )
            direction = (
                (_unit_vec(p0[0] - p1[0], p0[1] - p1[1]) or _unit_vec(p0[0] - p2[0], p0[1] - p2[1]))
                if role == "start"
                else (_unit_vec(p2[0] - p1[0], p2[1] - p1[1]) or _unit_vec(p2[0] - p0[0], p2[1] - p0[1]))
            )
        else:
            dx_a, dy_a = p2[0] - p0[0], p2[1] - p0[1]
            path_len = math.hypot(dx_a, dy_a)
            unit = _unit_vec(dx_a, dy_a)
            direction = ((-unit[0], -unit[1]) if unit is not None else None) if role == "start" else unit
        if direction is None:
            return None
        tip = p0 if role == "start" else p2
        stroke_mm = float(ir_ov.get("width_pt", 1.0)) * 25.4 / 72.0
        factor = float(ir_ov.get("head_size", 1.0))
        seg = tbar_endpoints(tip, direction, stroke_width_mm=stroke_mm, head_size=factor, path_length=path_len)
        if seg is None:
            return None
        (elx, ely), (erx, ery) = seg
        return (min(elx, erx), min(ely, ery), max(elx, erx), max(ely, ery))

    def _entry_line_box_mm(entry: tuple[Any, float, float, float, float]) -> tuple[float, float, float, float]:
        sh, l_emu, t_emu, w_emu, h_emu = entry
        ax1, ay1, ax2, ay2 = _connector_endpoints_mm(sh, l_emu, t_emu, w_emu, h_emu, scale=1.0)
        ax1, ay1, ax2, ay2 = ax1 * sx, ay1 * sy, ax2 * sx, ay2 * sy
        return (min(ax1, ax2), min(ay1, ay2), max(ax1, ax2), max(ay1, ay2))

    def _box_dist(b1: tuple[float, float, float, float], b2: tuple[float, float, float, float]) -> float:
        return max(abs(a - b) for a, b in zip(b1, b2))

    _tbar_prefixes = (
        ("__scidrawing_tbar_start:", "start"),
        ("__scidrawing_tbar_end:", "end"),
    )
    explicit_overlay_ids = {
        str(ov.get("id") if ov.get("id") is not None else f"canvas_{idx}")
        for idx, ov in enumerate(flow.get("overlays", []))
        if isinstance(ov, dict)
    }
    legacy_tbar_owners: dict[str, tuple[str, str]] = {}
    for idx, ov in enumerate(flow.get("overlays", [])):
        if not isinstance(ov, dict) or ov.get("type", ov.get("kind")) != "arrow":
            continue
        oid = str(ov.get("id") if ov.get("id") is not None else f"canvas_{idx}")
        start_style, end_style = _resolve_overlay_arrow_heads(expected_overlays_ir.get(oid) or ov)
        for role, hstyle in (("start", start_style), ("end", end_style)):
            if hstyle != "tbar":
                continue
            legacy_tbar_owners[f"{oid}_tbar_{role}"] = (oid, role)

    shapes_by_name: dict[str, tuple[Any, float, float, float, float]] = {}
    tbar_helper_shapes: dict[tuple[str, str], tuple[str, tuple[Any, float, float, float, float]]] = {}
    colliding_legacy_entries: dict[str, list[tuple[Any, float, float, float, float]]] = {}
    for entry in _iter_slide_shapes(slide.shapes):
        sh = entry[0]
        if not sh.name:
            continue
        matched_tbar = False
        for prefix, role in _tbar_prefixes:
            if sh.name.startswith(prefix):
                owner_oid = sh.name[len(prefix):]
                tbar_helper_shapes[(owner_oid, role)] = (sh.name, entry)
                matched_tbar = True
                break
        if not matched_tbar and sh.name in legacy_tbar_owners:
            if sh.name in explicit_overlay_ids:
                colliding_legacy_entries.setdefault(sh.name, []).append(entry)
            else:
                owner_oid, role = legacy_tbar_owners[sh.name]
                tbar_helper_shapes.setdefault((owner_oid, role), (sh.name, entry))
            matched_tbar = True
        if not matched_tbar:
            shapes_by_name[sh.name] = entry

    # Disambiguate colliding legacy PPTX shapes purely from emitted PPTX shape types + exact compiler draw order.
    for coll_name, entries in colliding_legacy_entries.items():
        owner_oid, role = legacy_tbar_owners[coll_name]
        if (owner_oid, role) in tbar_helper_shapes:
            shapes_by_name[coll_name] = entries[0]
            continue
        bare_lines = [e for e in entries if _is_bare_line_connector(e[0])]
        non_lines = [e for e in entries if not _is_bare_line_connector(e[0])]
        if len(bare_lines) == 1 and non_lines:
            # One bare-line cap + non-line explicit overlay (text, box, ring, curved arrow with any non-zero bend_mm).
            tbar_helper_shapes[(owner_oid, role)] = (coll_name, bare_lines[0])
            shapes_by_name[coll_name] = non_lines[-1]
        elif len(bare_lines) >= 2:
            # Multiple bare-line shapes (divider, scale_bar, straight arrow, elbow_callout leader + legacy cap):
            # match exact compiler draw order (raw z_index, ov_idx) without float truncation.
            owner_key = overlay_draw_order.get(owner_oid, (0, 0))
            ov_key = overlay_draw_order.get(coll_name, (0, 0))
            if owner_key < ov_key:
                tbar_helper_shapes[(owner_oid, role)] = (coll_name, bare_lines[0])
                shapes_by_name[coll_name] = non_lines[-1] if non_lines else bare_lines[-1]
            else:
                shapes_by_name[coll_name] = non_lines[0] if non_lines else bare_lines[0]
                tbar_helper_shapes[(owner_oid, role)] = (coll_name, bare_lines[-1])
        elif len(entries) == 1 and len(bare_lines) == 1:
            part_spec = expected_parts_by_id.get(coll_name)
            if part_spec is not None and part_spec.get("_source_type") == "elbow_callout":
                lx1, ly1 = float(part_spec["x_mm"]), float(part_spec["y_mm"])
                lx2, ly2 = float(part_spec["x2_mm"]), float(part_spec["y2_mm"])
                leader_box = (min(lx1, lx2), min(ly1, ly2), max(lx1, lx2), max(ly1, ly2))
                if _box_dist(_entry_line_box_mm(bare_lines[0]), leader_box) <= _JITTER_MM:
                    shapes_by_name[coll_name] = bare_lines[0]
                else:
                    tbar_helper_shapes[(owner_oid, role)] = (coll_name, bare_lines[0])
            else:
                emits_bare_line = (
                    part_spec is not None
                    and (
                        part_spec.get("type") in ("divider", "scale_bar")
                        or (part_spec.get("type") == "arrow" and not part_spec.get("bend_mm"))
                    )
                )
                if not emits_bare_line:
                    tbar_helper_shapes[(owner_oid, role)] = (coll_name, bare_lines[0])
                else:
                    shapes_by_name[coll_name] = entries[0]
        else:
            shapes_by_name[coll_name] = entries[0]

    step_updates: dict[str, dict[str, Any]] = {}
    step_rendered_rects: dict[str, tuple[float, float, float, float]] = {}
    overlay_updates: dict[str, dict[str, Any]] = {}
    shaft_moved_ids: set[str] = set()
    changes: list[dict[str, Any]] = []
    sync_warnings: list[str] = []

    # 1. Match and sync steps
    for idx, step in enumerate(flow.get("steps", []), start=1):
        canon = str(step.get("id") if step.get("id") is not None else idx)
        candidate_names = [
            f"image_s{idx}_view",
            f"asset_s{idx}_scene",
            f"crop_s{idx}_view",
            f"external_svg:s{idx}_object:whole_panel_movable",
            f"s{idx}_view",
            canon,
            f"image_{canon}",
            f"node_step_{idx}",
            f"step_{idx}",
        ]
        matched = None
        for cname in candidate_names:
            if cname in shapes_by_name:
                matched = shapes_by_name[cname]
                break
        if matched is None:
            continue

        _, l_emu, t_emu, w_emu, h_emu = matched
        nx = l_emu / EMU_PER_MM * sx
        ny = t_emu / EMU_PER_MM * sy
        nw = w_emu / EMU_PER_MM * sx
        nh = h_emu / EMU_PER_MM * sy

        ex, ey, ew, eh = expected_step_rects.get(canon, _step_yaml_rect_mm(step, canvas_w, canvas_h))
        yx, yy, yw, yh = resolved_step_slots.get(canon, _step_yaml_rect_mm(step, canvas_w, canvas_h))

        dx = nx - ex
        dy = ny - ey
        dw = nw - ew
        dh = nh - eh
        if max(abs(dx), abs(dy), abs(dw), abs(dh)) <= _JITTER_MM:
            continue

        if abs(dw) > _JITTER_MM or abs(dh) > _JITTER_MM:
            new_x = _r2(_clamp(nx, 0.0, max(0.0, canvas_w - 0.5)))
            new_y = _r2(_clamp(ny, 0.0, max(0.0, canvas_h - 0.5)))
            new_w = _r2(_clamp(nw, 0.5, canvas_w - new_x))
            new_h = _r2(_clamp(nh, 0.5, canvas_h - new_y))
            step_rendered_rects[canon] = (new_x, new_y, new_w, new_h)
        else:
            new_w = _r2(_clamp(yw, 0.5, canvas_w))
            new_h = _r2(_clamp(yh, 0.5, canvas_h))
            new_x = _r2(_clamp(yx + dx, 0.0, max(0.0, canvas_w - new_w)))
            new_y = _r2(_clamp(yy + dy, 0.0, max(0.0, canvas_h - new_h)))
            step_rendered_rects[canon] = (ex + (new_x - yx), ey + (new_y - yy), ew, eh)

        step_updates[canon] = {
            "unit": "mm",
            "x": new_x,
            "y": new_y,
            "w": new_w,
            "h": new_h,
        }
        changes.append(
            {
                "kind": "step",
                "id": canon,
                "before": [_r2(yx), _r2(yy), _r2(yw), _r2(yh)],
                "after": [new_x, new_y, new_w, new_h],
            }
        )

    # 2. Match and sync overlays
    def _build_point_patch(
        raw_ov: dict[str, Any],
        ir_ov: dict[str, Any],
        key: str,
        new_x: float,
        new_y: float,
        *,
        old_x: float,
        old_y: float,
    ) -> tuple[Any, bool]:
        """Preserve `{ref, anchor}` bindings by updating `offset_mm` instead of clobbering to `[x, y]`."""
        raw_val = raw_ov.get(key)
        if isinstance(raw_val, dict) and "anchor" in raw_val and "ref" in raw_val:
            ref_id = str(raw_val["ref"])
            ir_bind = (ir_ov.get("bindings") or {}).get(key) if isinstance(ir_ov.get("bindings"), dict) else None
            if ref_id in step_rendered_rects and isinstance(ir_bind, dict) and isinstance(ir_bind.get("at"), (list, tuple)) and len(ir_bind["at"]) == 2:
                rx, ry, rw, rh = step_rendered_rects[ref_id]
                base_x = rx + float(ir_bind["at"][0]) * rw
                base_y = ry + float(ir_bind["at"][1]) * rh
            else:
                old_off = raw_val.get("offset_mm", [0.0, 0.0])
                old_ox = float(old_off[0]) if isinstance(old_off, (list, tuple)) and len(old_off) == 2 else 0.0
                old_oy = float(old_off[1]) if isinstance(old_off, (list, tuple)) and len(old_off) == 2 else 0.0
                base_x = old_x - old_ox
                base_y = old_y - old_oy
            updated = dict(raw_val)
            updated["offset_mm"] = [_r2(new_x - base_x), _r2(new_y - base_y)]
            return updated, True
        return [_r2(new_x), _r2(new_y)], False

    def _sync_text_fields(
        text_frame: Any,
        orig_txt: str,
        orig_pt: float,
        patch_dict: dict[str, Any],
        *,
        expected_wrapped: str | None = None,
        text_key: str = "text",
    ) -> None:
        new_txt, new_pt, _, _, _, pptx_runs = _extract_rich_text_with_runs(text_frame)
        if new_txt.strip() and _text_changed(
            orig_txt,
            new_txt,
            expected_wrapped=expected_wrapped,
            pptx_runs=pptx_runs,
        ):
            patch_dict[text_key] = new_txt
        if new_pt is not None and abs(new_pt - orig_pt) > 0.2:
            patch_dict["font_size_pt"] = round(max(5.0, new_pt), 1)

    for idx, ov in enumerate(flow.get("overlays", [])):
        if not isinstance(ov, dict):
            continue
        oid = str(ov.get("id") if ov.get("id") is not None else f"canvas_{idx}")
        otype = ov.get("type", ov.get("kind"))
        ir_ov = expected_overlays_ir.get(oid)
        patch: dict[str, Any] = {}

        if otype == "text":
            matched = shapes_by_name.get(oid)
            if matched is not None and ir_ov is not None:
                sh, l_emu, t_emu, w_emu, h_emu = matched
                nx = l_emu / EMU_PER_MM * sx
                ny = t_emu / EMU_PER_MM * sy
                nw = w_emu / EMU_PER_MM * sx
                expected_wrapped, bounds, pad = _text_layout(ir_ov, fig_font, cjk_font=fig_cjk)
                exp_l, exp_t, exp_r, _ = bounds
                exp_left = exp_l + pad
                exp_top = exp_t + pad
                exp_w = (exp_r - exp_l) - 2.0 * pad
                align = ir_ov.get("align", "center")
                if align == "left":
                    dx = nx - exp_left
                elif align == "right":
                    dx = (nx + nw) - (exp_left + exp_w)
                else:
                    dx = (nx + nw * 0.5) - (exp_left + exp_w * 0.5)
                dy = ny - exp_top
                if abs(dx) > _JITTER_MM or abs(dy) > _JITTER_MM:
                    new_px = _r2(_clamp(float(ir_ov["x_mm"]) + dx, 0.1, canvas_w - 0.1))
                    new_py = _r2(_clamp(float(ir_ov["y_mm"]) + dy, 0.1, canvas_h - 0.1))
                    pos_val, used_anchor = _build_point_patch(
                        ov,
                        ir_ov,
                        "pos",
                        new_px,
                        new_py,
                        old_x=float(ir_ov["x_mm"]),
                        old_y=float(ir_ov["y_mm"]),
                    )
                    if not used_anchor:
                        patch["unit"] = "mm"
                    patch["pos"] = pos_val
                if sh.has_text_frame:
                    _sync_text_fields(
                        sh.text_frame,
                        str(ov.get("text", "")),
                        float(ov.get("font_size_pt", 9.0)),
                        patch,
                        expected_wrapped=expected_wrapped,
                    )

        elif otype == "elbow_callout":
            text_part = expected_parts_by_id.get(f"{oid}_text")
            matched_txt = shapes_by_name.get(f"{oid}_text")
            if matched_txt is not None and ir_ov is not None and text_part is not None:
                sh, l_emu, t_emu, w_emu, h_emu = matched_txt
                nx = l_emu / EMU_PER_MM * sx
                ny = t_emu / EMU_PER_MM * sy
                nw = w_emu / EMU_PER_MM * sx
                expected_wrapped, bounds, pad = _text_layout(text_part, fig_font, cjk_font=fig_cjk)
                exp_l, exp_t, exp_r, _ = bounds
                exp_left = exp_l + pad
                exp_top = exp_t + pad
                exp_w = (exp_r - exp_l) - 2.0 * pad
                align = text_part.get("align", "left")
                if align == "left":
                    dx = nx - exp_left
                elif align == "right":
                    dx = (nx + nw) - (exp_left + exp_w)
                else:
                    dx = (nx + nw * 0.5) - (exp_left + exp_w * 0.5)
                dy = ny - exp_top
                if abs(dx) > _JITTER_MM or abs(dy) > _JITTER_MM:
                    new_ex = _r2(_clamp(float(ir_ov["x2_mm"]) + dx, 0.5, canvas_w - 0.5))
                    new_ey = _r2(_clamp(float(ir_ov["y2_mm"]) + dy, 0.5, canvas_h - 0.5))
                    end_val, used_anchor = _build_point_patch(
                        ov,
                        ir_ov,
                        "end",
                        new_ex,
                        new_ey,
                        old_x=float(ir_ov["x2_mm"]),
                        old_y=float(ir_ov["y2_mm"]),
                    )
                    if not used_anchor:
                        patch["unit"] = "mm"
                    patch["end"] = end_val
                if sh.has_text_frame:
                    _sync_text_fields(
                        sh.text_frame,
                        str(ov.get("text", "")),
                        float(ov.get("font_size_pt", 9.0)),
                        patch,
                        expected_wrapped=expected_wrapped,
                    )

        elif otype == "box":
            matched = shapes_by_name.get(oid) or shapes_by_name.get(f"{oid}_bg")
            if matched is not None and ir_ov is not None:
                _, l_emu, t_emu, w_emu, h_emu = matched
                nx = l_emu / EMU_PER_MM * sx
                ny = t_emu / EMU_PER_MM * sy
                nw = w_emu / EMU_PER_MM * sx
                nh = h_emu / EMU_PER_MM * sy
                pos_moved = max(abs(nx - float(ir_ov["x_mm"])), abs(ny - float(ir_ov["y_mm"]))) > _JITTER_MM
                size_changed = max(abs(nw - float(ir_ov["w_mm"])), abs(nh - float(ir_ov["h_mm"]))) > _JITTER_MM
                if pos_moved or size_changed:
                    cx = _r2(_clamp(nx, 0.0, max(0.0, canvas_w - 0.5)))
                    cy = _r2(_clamp(ny, 0.0, max(0.0, canvas_h - 0.5)))
                    pos_val, used_anchor = _build_point_patch(
                        ov,
                        ir_ov,
                        "pos",
                        cx,
                        cy,
                        old_x=float(ir_ov["x_mm"]),
                        old_y=float(ir_ov["y_mm"]),
                    )
                    if not used_anchor or size_changed:
                        patch["unit"] = "mm"
                    if pos_moved or not used_anchor:
                        patch["pos"] = pos_val
                    if size_changed or not used_anchor:
                        patch["w"] = _r2(_clamp(nw, 0.5, canvas_w - cx))
                        patch["h"] = _r2(_clamp(nh, 0.5, canvas_h - cy))
            matched_txt = shapes_by_name.get(f"{oid}_text")
            if matched_txt is not None and matched_txt[0].has_text_frame:
                exp_w_txt = (
                    _text_layout(ir_ov, fig_font, cjk_font=fig_cjk)[0]
                    if ir_ov is not None and (ir_ov.get("text") or ir_ov.get("label"))
                    else None
                )
                _sync_text_fields(
                    matched_txt[0].text_frame,
                    str(ov.get("text", ov.get("label", ""))),
                    float(ov.get("font_size_pt", 9.0)),
                    patch,
                    expected_wrapped=exp_w_txt,
                )

        elif otype == "ring":
            matched = shapes_by_name.get(oid)
            if matched is not None and ir_ov is not None:
                _, l_emu, t_emu, w_emu, h_emu = matched
                cx = (l_emu + w_emu * 0.5) / EMU_PER_MM * sx
                cy = (t_emu + h_emu * 0.5) / EMU_PER_MM * sy
                rx = (w_emu * 0.5) / EMU_PER_MM * sx
                ry = (h_emu * 0.5) / EMU_PER_MM * sy
                pos_moved = max(abs(cx - float(ir_ov["x_mm"])), abs(cy - float(ir_ov["y_mm"]))) > _JITTER_MM
                size_changed = max(abs(rx - float(ir_ov["rx_mm"])), abs(ry - float(ir_ov["ry_mm"]))) > _JITTER_MM
                if pos_moved or size_changed:
                    new_cx = _r2(_clamp(cx, 0.5, canvas_w - 0.5))
                    new_cy = _r2(_clamp(cy, 0.5, canvas_h - 0.5))
                    pos_val, used_anchor = _build_point_patch(
                        ov,
                        ir_ov,
                        "pos",
                        new_cx,
                        new_cy,
                        old_x=float(ir_ov["x_mm"]),
                        old_y=float(ir_ov["y_mm"]),
                    )
                    if not used_anchor or size_changed:
                        patch["unit"] = "mm"
                    if pos_moved or not used_anchor:
                        patch["pos"] = pos_val
                    if size_changed or not used_anchor:
                        if "r" in ov and not isinstance(ov.get("r"), list) and abs(rx - ry) <= _JITTER_MM:
                            patch["r"] = _r2(max(0.3, (rx + ry) * 0.5))
                        else:
                            patch["rx"] = _r2(max(0.3, rx))
                            patch["ry"] = _r2(max(0.3, ry))
            matched_txt = shapes_by_name.get(f"{oid}_text")
            if matched_txt is not None and matched_txt[0].has_text_frame:
                exp_w_txt = (
                    _text_layout(ir_ov, fig_font, cjk_font=fig_cjk)[0]
                    if ir_ov is not None and (ir_ov.get("text") or ir_ov.get("label"))
                    else None
                )
                _sync_text_fields(
                    matched_txt[0].text_frame,
                    str(ov.get("text", ov.get("label", ""))),
                    float(ov.get("font_size_pt", 9.0)),
                    patch,
                    expected_wrapped=exp_w_txt,
                )

        elif otype in ("arrow", "divider"):
            matched = shapes_by_name.get(oid)
            if matched is not None and ir_ov is not None:
                sh, l_emu, t_emu, w_emu, h_emu = matched
                if sh.shape_type == MSO_SHAPE_TYPE.LINE or hasattr(sh, "begin_x"):
                    x1, y1, x2, y2 = _connector_endpoints_mm(sh, l_emu, t_emu, w_emu, h_emu, scale=1.0)
                    x1, y1, x2, y2 = x1 * sx, y1 * sy, x2 * sx, y2 * sy
                    from_moved = max(abs(x1 - float(ir_ov["x_mm"])), abs(y1 - float(ir_ov["y_mm"]))) > _JITTER_MM
                    to_moved = max(abs(x2 - float(ir_ov["x2_mm"])), abs(y2 - float(ir_ov["y2_mm"]))) > _JITTER_MM
                    if from_moved or to_moved:
                        nx1, ny1 = _r2(_clamp(x1, 0.0, canvas_w)), _r2(_clamp(y1, 0.0, canvas_h))
                        nx2, ny2 = _r2(_clamp(x2, 0.0, canvas_w)), _r2(_clamp(y2, 0.0, canvas_h))
                        needs_mm = False
                        if from_moved or not (isinstance(ov.get("from"), dict) and "anchor" in ov["from"]):
                            from_val, used_from_anchor = _build_point_patch(
                                ov,
                                ir_ov,
                                "from",
                                nx1,
                                ny1,
                                old_x=float(ir_ov["x_mm"]),
                                old_y=float(ir_ov["y_mm"]),
                            )
                            patch["from"] = from_val
                            needs_mm = needs_mm or (not used_from_anchor)
                        if to_moved or not (isinstance(ov.get("to"), dict) and "anchor" in ov["to"]):
                            to_val, used_to_anchor = _build_point_patch(
                                ov,
                                ir_ov,
                                "to",
                                nx2,
                                ny2,
                                old_x=float(ir_ov["x2_mm"]),
                                old_y=float(ir_ov["y2_mm"]),
                            )
                            patch["to"] = to_val
                            needs_mm = needs_mm or (not used_to_anchor)
                        if needs_mm:
                            patch["unit"] = "mm"
                else:
                    # Curved freeform arrow: track bounding-box translation delta.
                    ox1, oy1, ox2, oy2 = float(ir_ov["x_mm"]), float(ir_ov["y_mm"]), float(ir_ov["x2_mm"]), float(ir_ov["y2_mm"])
                    bend = float(ir_ov.get("bend_mm", 0.0))
                    exp_l = min(ox1, ox2, (ox1 + ox2) * 0.5)
                    exp_t = min(oy1, oy2, (oy1 + oy2) * 0.5 + bend)
                    dx = l_emu / EMU_PER_MM * sx - exp_l
                    dy = t_emu / EMU_PER_MM * sy - exp_t
                    if abs(dx) > _JITTER_MM or abs(dy) > _JITTER_MM:
                        nx1, ny1 = _r2(_clamp(ox1 + dx, 0.0, canvas_w)), _r2(_clamp(oy1 + dy, 0.0, canvas_h))
                        nx2, ny2 = _r2(_clamp(ox2 + dx, 0.0, canvas_w)), _r2(_clamp(oy2 + dy, 0.0, canvas_h))
                        from_val, used_from_anchor = _build_point_patch(
                            ov, ir_ov, "from", nx1, ny1, old_x=ox1, old_y=oy1
                        )
                        to_val, used_to_anchor = _build_point_patch(
                            ov, ir_ov, "to", nx2, ny2, old_x=ox2, old_y=oy2
                        )
                        if not (used_from_anchor and used_to_anchor):
                            patch["unit"] = "mm"
                        patch["from"] = from_val
                        patch["to"] = to_val
            if "from" in patch or "to" in patch:
                shaft_moved_ids.add(oid)
            matched_txt = shapes_by_name.get(f"{oid}_text")
            if matched_txt is not None and matched_txt[0].has_text_frame:
                exp_w_txt = (
                    _text_layout(ir_ov, fig_font, cjk_font=fig_cjk)[0]
                    if ir_ov is not None and (ir_ov.get("text") or ir_ov.get("label"))
                    else None
                )
                _sync_text_fields(
                    matched_txt[0].text_frame,
                    str(ov.get("text", ov.get("label", ""))),
                    float(ov.get("font_size_pt", 9.0)),
                    patch,
                    expected_wrapped=exp_w_txt,
                )

        elif otype == "scale_bar":
            matched = shapes_by_name.get(oid)
            if matched is not None and ir_ov is not None:
                sh, l_emu, t_emu, w_emu, h_emu = matched
                x1, y1, x2, _ = _connector_endpoints_mm(sh, l_emu, t_emu, w_emu, h_emu, scale=1.0)
                x1, y1, x2 = x1 * sx, y1 * sy, x2 * sx
                new_len = abs(x2 - x1)
                orig_len = abs(float(ir_ov["x2_mm"]) - float(ir_ov["x_mm"]))
                if abs(min(x1, x2) - float(ir_ov["x_mm"])) > _JITTER_MM or abs(y1 - float(ir_ov["y_mm"])) > _JITTER_MM:
                    new_px = _r2(_clamp(min(x1, x2), 0.0, canvas_w))
                    new_py = _r2(_clamp(y1, 0.0, canvas_h))
                    pos_val, used_anchor = _build_point_patch(
                        ov,
                        ir_ov,
                        "pos",
                        new_px,
                        new_py,
                        old_x=float(ir_ov["x_mm"]),
                        old_y=float(ir_ov["y_mm"]),
                    )
                    if not used_anchor:
                        patch["unit"] = "mm"
                    patch["pos"] = pos_val
                if abs(new_len - orig_len) > _JITTER_MM and new_len > 0.2:
                    patch["length_mm"] = _r2(new_len)
            matched_txt = shapes_by_name.get(f"{oid}_text")
            if matched_txt is not None and matched_txt[0].has_text_frame:
                exp_w_txt = (
                    _text_layout(ir_ov, fig_font, cjk_font=fig_cjk)[0]
                    if ir_ov is not None and (ir_ov.get("text") or ir_ov.get("label"))
                    else None
                )
                _sync_text_fields(
                    matched_txt[0].text_frame,
                    str(ov.get("label", "")),
                    float(ov.get("font_size_pt", 9.0)),
                    patch,
                    expected_wrapped=exp_w_txt,
                    text_key="label",
                )

        elif otype in ("legend", "colorbar"):
            matched = shapes_by_name.get(f"{oid}_bg") if otype == "legend" else shapes_by_name.get(oid)
            if matched is not None and ir_ov is not None:
                _, l_emu, t_emu, _, _ = matched
                nx = l_emu / EMU_PER_MM * sx
                ny = t_emu / EMU_PER_MM * sy
                if abs(nx - float(ir_ov["x_mm"])) > _JITTER_MM or abs(ny - float(ir_ov["y_mm"])) > _JITTER_MM:
                    new_px = _r2(_clamp(nx, 0.0, canvas_w - 1.0))
                    new_py = _r2(_clamp(ny, 0.0, canvas_h - 1.0))
                    pos_val, used_anchor = _build_point_patch(
                        ov,
                        ir_ov,
                        "pos",
                        new_px,
                        new_py,
                        old_x=float(ir_ov["x_mm"]),
                        old_y=float(ir_ov["y_mm"]),
                    )
                    if not used_anchor:
                        patch["unit"] = "mm"
                    patch["pos"] = pos_val

        if patch:
            if patch.get("unit") == "mm":
                complete_overlay_mm_patch(ov, ir_ov, patch)
            overlay_updates[oid] = patch
            changes.append({"kind": "overlay", "id": oid, "updates": patch})

    # Detect standalone edits on T-bar cap helper shapes when the parent arrow shaft did not move
    # (even if the arrow's text/label was edited in the same PPTX).
    for (oid, role), (cap_name, cap_entry) in tbar_helper_shapes.items():
        if oid in shaft_moved_ids or oid not in expected_overlays_ir:
            continue
        exp_box = _expected_tbar_cap_box(expected_overlays_ir[oid], role)
        if exp_box is None:
            continue
        act_box = _entry_line_box_mm(cap_entry)
        if _box_dist(act_box, exp_box) > _JITTER_MM:
            sync_warnings.append(
                f"Skipped standalone edit on T-bar cap helper shape '{cap_name}' because parent arrow '{oid}' "
                f"did not move; move '{oid}' instead to reposition the arrow and its T-bar."
            )

    res = patch_flow_yaml(
        yaml_path,
        step_updates=step_updates,
        overlay_updates=overlay_updates,
        backup=backup,
        dry_run=dry_run,
    )
    res["changes"] = changes
    res["warnings"] = sync_warnings
    res["dry_run"] = dry_run
    return res
