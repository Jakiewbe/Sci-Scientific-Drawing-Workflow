"""Declarative free_canvas layout resolver, deterministic overlay/callout avoidance solver, and YAML patcher."""
from __future__ import annotations

import copy
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
from PIL import Image, ImageOps

from sci_fig.asset_specs import allowed, color, load_asset_spec, number, resolve_spec_path
from sci_fig.backends.external_svg import _view_box as _svg_view_box, resolve_external_svg_file
from sci_fig.backends.open_assets import IMAGE_TYPES, read_asset, resolve_asset
from sci_fig.compositor.canvas_layout import _parts, layer_rects, resolve_callout_side, resolve_mark
from sci_fig.compositor.chem_text import figure_cjk_context as _figure_cjk_context
from sci_fig.compositor.layout_guard import (
    BBox,
    Segment,
    boxes_overlap,
    outside_canvas,
    segment_intersects_bbox,
    segments_intersect,
)
from sci_fig.compositor.open_canvas import _arrow_shaft_bounds, _text_layout, box_outside_canvas_exact, mark_bounds, tbar_cap_bounds
from sci_fig.modeling import set_fields
from sci_fig.validation.publication_audit import JOURNAL_PRESETS, resolve_journal_preset

_ALIGN_VALUES = ("top", "middle", "bottom", "left", "center", "right")
_STEP_DECL_KEYS = (
    "row",
    "col",
    "row_span",
    "col_span",
    "right_of",
    "left_of",
    "below",
    "above",
    "gap_mm",
    "align",
    "match_height",
    "match_width",
    "aspect",
    "panel_label",
)
_FLOW_DECL_KEYS = ("grid", "margin_mm", "gutter_mm", "auto_panel_labels")
_EDGE_PAD_MM = 0.8
_TEXT_GAP_MM = 0.85


# ---------------------------------------------------------------------------
# 1. Validation & Parsing Helpers
# ---------------------------------------------------------------------------


def _is_finite_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(float(value))


def _parse_margins(raw: Any, label: str = "margin_mm") -> Tuple[float, float, float, float]:
    if raw is None:
        return (4.0, 4.0, 4.0, 4.0)
    if _is_finite_num(raw):
        v = float(raw)
        if v < 0:
            raise ValueError(f"{label} must be non-negative")
        return (v, v, v, v)
    if isinstance(raw, (list, tuple)) and len(raw) == 4 and all(_is_finite_num(v) for v in raw):
        vals = tuple(float(v) for v in raw)
        if any(v < 0 for v in vals):
            raise ValueError(f"{label} values must be non-negative")
        return vals  # (top, right, bottom, left)
    raise ValueError(f"{label} must be a non-negative number or [top, right, bottom, left]")


def _parse_gutters(raw: Any, label: str = "gutter_mm") -> Tuple[float, float]:
    if raw is None:
        return (4.0, 4.0)
    if _is_finite_num(raw):
        v = float(raw)
        if v < 0:
            raise ValueError(f"{label} must be non-negative")
        return (v, v)
    if isinstance(raw, (list, tuple)) and len(raw) == 2 and all(_is_finite_num(v) for v in raw):
        gx, gy = float(raw[0]), float(raw[1])
        if gx < 0 or gy < 0:
            raise ValueError(f"{label} values must be non-negative")
        return (gx, gy)
    raise ValueError(f"{label} must be a non-negative number or [gx, gy]")


def _parse_auto_panel_labels(raw: Any) -> Optional[Dict[str, Any]]:
    if raw is None or raw is False:
        return None
    if raw in ("a", "A"):
        return {"style": raw, "font_size_pt": 9.0, "color": "#0F172A", "offset_mm": None}
    if isinstance(raw, dict):
        allowed(raw, "style font_size_pt color offset_mm")
        style = raw.get("style", "a")
        if style not in ("a", "A"):
            raise ValueError("auto_panel_labels.style must be 'a' or 'A'")
        pt = float(raw.get("font_size_pt", 9.0))
        number(pt, 5.0, 36.0)
        ink = color(raw.get("color", "#0F172A"))
        offset = raw.get("offset_mm")
        if offset is not None:
            if not isinstance(offset, (list, tuple)) or len(offset) != 2 or not all(_is_finite_num(v) for v in offset):
                raise ValueError("auto_panel_labels.offset_mm must be [dx, dy]")
            offset = (float(offset[0]), float(offset[1]))
        return {"style": style, "font_size_pt": pt, "color": ink, "offset_mm": offset}
    raise ValueError("auto_panel_labels must be 'a', 'A', false, or {style, font_size_pt?, color?, offset_mm?}")


def validate_declarative_flow_fields(flow: Dict[str, Any]) -> None:
    """Validate optional declarative free_canvas fields on flow, steps, and overlays."""
    layout = flow.get("layout", "row")
    if "margin_mm" in flow:
        _parse_margins(flow["margin_mm"], "margin_mm")
    if "gutter_mm" in flow:
        _parse_gutters(flow["gutter_mm"], "gutter_mm")
    if "auto_panel_labels" in flow:
        _parse_auto_panel_labels(flow["auto_panel_labels"])
    if "grid" in flow:
        grid = flow["grid"]
        if not isinstance(grid, dict):
            raise ValueError("grid must be a mapping")
        allowed(grid, "cols rows weights_x weights_y margin_mm gutter_mm")
        cols = grid.get("cols")
        if type(cols) is not int or cols < 1:
            raise ValueError("grid.cols must be a positive integer")
        if "rows" in grid and (type(grid["rows"]) is not int or grid["rows"] < 1):
            raise ValueError("grid.rows must be a positive integer")
        if "weights_x" in grid:
            wx = grid["weights_x"]
            if not isinstance(wx, list) or len(wx) != cols or any(not _is_finite_num(v) or float(v) <= 0 for v in wx):
                raise ValueError(f"grid.weights_x must be a list of {cols} positive numbers")
        if "weights_y" in grid:
            wy = grid["weights_y"]
            if not isinstance(wy, list) or not wy or any(not _is_finite_num(v) or float(v) <= 0 for v in wy):
                raise ValueError("grid.weights_y must be a non-empty list of positive numbers")
            if "rows" in grid and len(wy) != grid["rows"]:
                raise ValueError(f"grid.weights_y length must match grid.rows ({grid['rows']})")
        if "margin_mm" in grid:
            _parse_margins(grid["margin_mm"], "grid.margin_mm")
        if "gutter_mm" in grid:
            _parse_gutters(grid["gutter_mm"], "grid.gutter_mm")

    steps = flow.get("steps", [])
    step_ids = [step.get("id", str(i + 1)) for i, step in enumerate(steps)]
    step_id_set = set(step_ids)
    for idx, step in enumerate(steps):
        sid = step_ids[idx]
        for span_key in ("row_span", "col_span"):
            if span_key in step and (type(step[span_key]) is not int or step[span_key] < 1):
                raise ValueError(f"step {sid!r}: {span_key} must be a positive integer")
        for ref_key in ("right_of", "left_of", "below", "above", "match_height", "match_width"):
            if ref_key in step:
                ref = step[ref_key]
                if not isinstance(ref, str) or ref not in step_id_set:
                    raise ValueError(
                        f"LAYOUT_INVALID step {sid!r}: {ref_key} references unknown step.id {ref!r}. "
                        f"Available: {step_ids!r}"
                    )
                if ref == sid:
                    raise ValueError(f"LAYOUT_CYCLE step {sid!r}: {ref_key} cannot reference itself")
        if "gap_mm" in step:
            _parse_gutters(step["gap_mm"], f"step {sid!r}.gap_mm")
        if "align" in step and step["align"] not in _ALIGN_VALUES:
            raise ValueError(f"step {sid!r}: align must be one of {_ALIGN_VALUES}")
        if "aspect" in step:
            asp = step["aspect"]
            if asp != "auto" and (not _is_finite_num(asp) or float(asp) <= 0):
                raise ValueError(f"step {sid!r}: aspect must be 'auto' or a positive number")
        if "panel_label" in step:
            pl = step["panel_label"]
            if type(pl) is not bool and (not isinstance(pl, str) or not 1 <= len(pl) <= 8):
                raise ValueError(f"step {sid!r}: panel_label must be boolean or short text")
        if layout == "free_canvas":
            for rc in ("row", "col"):
                if rc in step and (type(step[rc]) is not int or step[rc] < 0):
                    raise ValueError(f"step {sid!r}: {rc} must be a non-negative integer")

    for ov in flow.get("overlays", []):
        if not isinstance(ov, dict):
            continue
        if "locked" in ov and type(ov["locked"]) is not bool:
            raise ValueError("OVERLAY_INVALID overlay locked must be boolean")
        kind = ov.get("type", ov.get("kind"))
        if ov.get("end") == "auto" and kind != "elbow_callout":
            raise ValueError("OVERLAY_INVALID end: 'auto' is only supported on elbow_callout overlays")
        if ov.get("pos") == "auto" and kind != "text":
            raise ValueError("OVERLAY_INVALID pos: 'auto' is only supported on text overlays")


# ---------------------------------------------------------------------------
# 2. Native Aspect Ratio Inspection
# ---------------------------------------------------------------------------


def _read_step_aspect_ratio(
    step: Dict[str, Any],
    flow_path: Path,
    data_dir: Optional[Path] = None,
) -> float:
    """Resolve native width/height aspect ratio for `aspect: 'auto'` or float."""
    asp = step.get("aspect")
    if asp != "auto":
        return float(asp)

    asset = step.get("asset")
    if isinstance(asset, str):
        asset_path = resolve_spec_path(asset, flow_path, allowed_suffixes=(".yaml", ".yml", ".json"), kind="asset")
        spec = load_asset_spec(asset_path)
        spec_base = asset_path.parent
    elif isinstance(asset, dict):
        spec = copy.deepcopy(asset)
        spec_base = flow_path.parent
    else:
        raise ValueError("Cannot infer aspect: 'auto' without a valid step asset")

    if step.get("set"):
        set_fields(spec, step["set"].items())

    roots: List[Path] = [spec_base]
    if flow_path.parent != spec_base:
        roots.append(flow_path.parent)
    if data_dir is not None and data_dir not in roots:
        roots.append(data_dir)

    if "image_file" in spec:
        img_name = spec["image_file"]
        resolved_path: Optional[Path] = None
        last_exc: Optional[Exception] = None
        for root in roots:
            try:
                resolved_path = resolve_asset(root, img_name, IMAGE_TYPES)
                break
            except ValueError as exc:
                last_exc = exc
        if resolved_path is None:
            raise ValueError(f"aspect: 'auto' could not resolve image_file {img_name!r}: {last_exc}")
        with Image.open(resolved_path) as im:
            im_up = ImageOps.exif_transpose(im)
            iw, ih = float(im_up.width), float(im_up.height)
        crop_uv = spec.get("crop_uv")
        if isinstance(crop_uv, (list, tuple)) and len(crop_uv) == 4:
            u0, v0, u1, v1 = (float(v) for v in crop_uv)
            if u1 > u0 and v1 > v0:
                iw *= (u1 - u0)
                ih *= (v1 - v0)
        if iw <= 0 or ih <= 0:
            raise ValueError(f"aspect: 'auto' encountered invalid image dimensions for {img_name!r}")
        return iw / ih

    if "svg_file" in spec:
        svg_name = spec["svg_file"]
        resolved_svg: Optional[Path] = None
        for root in roots:
            cand = resolve_external_svg_file(svg_name, base_dir=root)
            if cand is not None:
                resolved_svg = cand
                break
        if resolved_svg is None:
            raise ValueError(f"aspect: 'auto' could not resolve svg_file {svg_name!r}")
        root_el = ET.fromstring(resolved_svg.read_text(encoding="utf-8-sig"))
        _, _, vw, vh = _svg_view_box(root_el)
        if vw <= 0 or vh <= 0:
            raise ValueError(f"aspect: 'auto' encountered invalid SVG viewBox in {svg_name!r}")
        return float(vw) / float(vh)

    if "panel_aspect" in step and _is_finite_num(step["panel_aspect"]) and float(step["panel_aspect"]) > 0:
        return float(step["panel_aspect"])
    return 1.0


# ---------------------------------------------------------------------------
# 3. Declarative free_canvas Layout Resolver
# ---------------------------------------------------------------------------


def _panel_letter(index: int, uppercase: bool) -> str:
    base = 65 if uppercase else 97
    if index < 26:
        return chr(base + index)
    q, r = divmod(index, 26)
    return chr(base + q - 1) + chr(base + r)


def _pinned_mm(step: Dict[str, Any], field: str, limit: float) -> Optional[float]:
    if field not in step or step[field] is None:
        return None
    unit = step.get("unit", "auto")
    if unit not in ("auto", "mm", "relative"):
        raise ValueError("free_canvas unit must be auto, mm or relative")
    v = step[field]
    number(v, 0, 1 if unit == "relative" else limit)
    fv = float(v)
    return fv * limit if (unit != "mm" and fv <= 1.0) else fv


def _uses_declarative_layout(flow: Dict[str, Any]) -> bool:
    if any(k in flow and flow[k] is not None and flow[k] is not False for k in _FLOW_DECL_KEYS):
        return True
    for step in flow.get("steps", []):
        if any(k in step for k in _STEP_DECL_KEYS):
            return True
    return False


def _has_step_positioning_rules(flow: Dict[str, Any]) -> bool:
    if "grid" in flow and flow["grid"] is not None:
        return True
    pos_keys = (
        "row",
        "col",
        "row_span",
        "col_span",
        "right_of",
        "left_of",
        "below",
        "above",
        "match_height",
        "match_width",
        "aspect",
    )
    return any(any(k in step for k in pos_keys) for step in flow.get("steps", []))


def resolve_declarative_free_canvas(
    flow: Dict[str, Any],
    flow_path: Path,
    data_dir: Optional[Path] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Resolve declarative grid/relative/aspect rules and auto_panel_labels for layout: free_canvas."""
    if flow.get("layout") != "free_canvas":
        return flow, {"used_declarative": False, "resolved_steps": [], "auto_panel_overlays": []}

    validate_declarative_flow_fields(flow)

    if not _uses_declarative_layout(flow):
        return flow, {"used_declarative": False, "resolved_steps": [], "auto_panel_overlays": []}

    from sci_fig.flow_specs import resolve_canvas_preset_mm

    cp_name = flow.get("canvas_preset")
    raw_canvas = flow.get("canvas")
    if raw_canvas is None:
        raw_canvas = resolve_canvas_preset_mm(cp_name) if cp_name else [180, 110]
    if (
        not isinstance(raw_canvas, (list, tuple))
        or len(raw_canvas) != 2
        or any(not _is_finite_num(v) or float(v) <= 0 for v in raw_canvas)
    ):
        raise ValueError("canvas must be [width_mm, height_mm]")
    W, H = float(raw_canvas[0]), float(raw_canvas[1])

    out_flow = copy.deepcopy(flow)
    steps = out_flow["steps"]
    step_ids = [s.get("id", str(i + 1)) for i, s in enumerate(steps)]
    id_to_idx = {sid: i for i, sid in enumerate(step_ids)}

    base_margins = _parse_margins(out_flow.get("margin_mm", 4.0), "margin_mm")
    base_gutters = _parse_gutters(out_flow.get("gutter_mm", 4.0), "gutter_mm")

    has_pos_rules = _has_step_positioning_rules(out_flow)
    grid_cfg = out_flow.get("grid")
    any_rc = any("row" in s or "col" in s for s in steps)
    use_grid = grid_cfg is not None or any_rc

    # Assign grid cells for steps that participate in the grid
    cell_assignments: Dict[str, Tuple[int, int, int, int]] = {}
    grid_margins = _parse_margins(grid_cfg.get("margin_mm"), "grid.margin_mm") if (grid_cfg and "margin_mm" in grid_cfg) else base_margins
    grid_gutters = _parse_gutters(grid_cfg.get("gutter_mm"), "grid.gutter_mm") if (grid_cfg and "gutter_mm" in grid_cfg) else base_gutters

    if use_grid:
        if grid_cfg is not None:
            cols = int(grid_cfg["cols"])
        else:
            cols = max(
                int(s.get("col", 0)) + int(s.get("col_span", 1))
                for s in steps
                if ("row" in s or "col" in s)
            )
            cols = max(1, cols)

        occupied: Set[Tuple[int, int]] = set()
        # First pass: reserve explicit row/col cells
        for idx, s in enumerate(steps):
            sid = step_ids[idx]
            if "row" in s or "col" in s:
                r = int(s.get("row", 0))
                c = int(s.get("col", 0))
                rs = int(s.get("row_span", 1))
                cs = int(s.get("col_span", 1))
                if c + cs > cols:
                    raise ValueError(
                        f"LAYOUT_INVALID step {sid!r}: col ({c}) + col_span ({cs}) exceeds grid.cols ({cols})"
                    )
                cell_assignments[sid] = (r, c, rs, cs)
                for rr in range(r, r + rs):
                    for cc in range(c, c + cs):
                        occupied.add((rr, cc))

        # Second pass: auto-flow steps into remaining cells if top-level `grid` is defined
        if grid_cfg is not None:
            rel_keys = ("right_of", "left_of", "below", "above")
            for idx, s in enumerate(steps):
                sid = step_ids[idx]
                if sid in cell_assignments:
                    continue
                if any(k in s for k in rel_keys):
                    continue
                if "x" in s and "y" in s:
                    continue
                rs = int(s.get("row_span", 1))
                cs = int(s.get("col_span", 1))
                if cs > cols:
                    raise ValueError(f"LAYOUT_INVALID step {sid!r}: col_span ({cs}) exceeds grid.cols ({cols})")
                placed = False
                r_cursor = 0
                while not placed:
                    for c_cursor in range(0, cols - cs + 1):
                        if all((rr, cc) not in occupied for rr in range(r_cursor, r_cursor + rs) for cc in range(c_cursor, c_cursor + cs)):
                            cell_assignments[sid] = (r_cursor, c_cursor, rs, cs)
                            for rr in range(r_cursor, r_cursor + rs):
                                for cc in range(c_cursor, c_cursor + cs):
                                    occupied.add((rr, cc))
                            placed = True
                            break
                    r_cursor += 1

        max_row_used = max((r + rs for (r, _c, rs, _cs) in cell_assignments.values()), default=1)
        if grid_cfg is not None and "rows" in grid_cfg:
            rows = int(grid_cfg["rows"])
            if max_row_used > rows:
                raise ValueError(
                    f"LAYOUT_INVALID steps require {max_row_used} rows, exceeding grid.rows ({rows})"
                )
        elif grid_cfg is not None and "weights_y" in grid_cfg:
            rows = max(max_row_used, len(grid_cfg["weights_y"]))
        else:
            rows = max(1, max_row_used)

        weights_x = [float(v) for v in grid_cfg["weights_x"]] if (grid_cfg and "weights_x" in grid_cfg) else [1.0] * cols
        if grid_cfg and "weights_y" in grid_cfg:
            weights_y = [float(v) for v in grid_cfg["weights_y"]]
            if len(weights_y) != rows:
                raise ValueError(f"grid.weights_y length ({len(weights_y)}) must match resolved row count ({rows})")
        else:
            weights_y = [1.0] * rows

        mt, mr, mb, ml = grid_margins
        gx, gy = grid_gutters
        avail_w = W - ml - mr - gx * (cols - 1)
        avail_h = H - mt - mb - gy * (rows - 1)
        if avail_w <= 0 or avail_h <= 0:
            raise ValueError(
                f"LAYOUT_INVALID grid margins/gutters leave non-positive space ({avail_w:.2f} x {avail_h:.2f} mm) "
                f"on canvas [{W:.2f}, {H:.2f}] mm"
            )
        sum_wx = sum(weights_x)
        sum_wy = sum(weights_y)
        col_w = [avail_w * wv / sum_wx for wv in weights_x]
        row_h = [avail_h * wv / sum_wy for wv in weights_y]
        col_x = [ml + sum(col_w[:c]) + c * gx for c in range(cols)]
        row_y = [mt + sum(row_h[:r]) + r * gy for r in range(rows)]
    else:
        mt, mr, mb, ml = base_margins
        gx, gy = base_gutters
        col_x = col_w = row_y = row_h = []

    # Build dependency graph and topologically sort steps
    deps: Dict[str, Set[str]] = {sid: set() for sid in step_ids}
    rev_deps: Dict[str, List[str]] = {sid: [] for sid in step_ids}
    for idx, s in enumerate(steps):
        sid = step_ids[idx]
        for ref_key in ("right_of", "left_of", "below", "above", "match_height", "match_width"):
            if ref_key in s:
                target = s[ref_key]
                if target not in deps[sid]:
                    deps[sid].add(target)
                    rev_deps[target].append(sid)

    in_deg = {sid: len(deps[sid]) for sid in step_ids}
    queue = [sid for sid in step_ids if in_deg[sid] == 0]
    order: List[str] = []
    while queue:
        cur = queue.pop(0)
        order.append(cur)
        for nxt in rev_deps[cur]:
            in_deg[nxt] -= 1
            if in_deg[nxt] == 0:
                queue.append(nxt)
    if len(order) != len(step_ids):
        cycle_nodes = [sid for sid in step_ids if in_deg[sid] > 0]
        raise ValueError(f"LAYOUT_CYCLE cyclic step layout dependencies involving: {cycle_nodes!r}")

    # Resolve boxes in topological order
    resolved_boxes: Dict[str, Dict[str, float]] = {}
    step_was_computed: Dict[str, bool] = {}

    for sid in order:
        s = steps[id_to_idx[sid]]
        px = _pinned_mm(s, "x", W)
        py = _pinned_mm(s, "y", H)
        pw = _pinned_mm(s, "w", W)
        ph = _pinned_mm(s, "h", H)

        all_pinned = (px is not None and py is not None and pw is not None and ph is not None)
        if all_pinned:
            # Locked Priority Rule: explicit x, y, w, h ALWAYS win
            x, y, w, h = px, py, pw, ph
            step_was_computed[sid] = False
        elif not has_pos_rules:
            # Only auto_panel_labels was requested; preserve historical free_canvas defaults
            x = 0.0 if px is None else px
            y = 0.0 if py is None else py
            w = W if pw is None else pw
            h = H if ph is None else ph
            step_was_computed[sid] = False
        else:
            step_was_computed[sid] = True
            has_cell = sid in cell_assignments
            if has_cell:
                r, c, rs, cs = cell_assignments[sid]
                cell_x = col_x[c]
                cell_y = row_y[r]
                cell_w = sum(col_w[c : c + cs]) + gx * (cs - 1)
                cell_h = sum(row_h[r : r + rs]) + gy * (rs - 1)
            else:
                cell_x = cell_y = cell_w = cell_h = 0.0

            step_gx, step_gy = _parse_gutters(s["gap_mm"], f"step {sid!r}.gap_mm") if "gap_mm" in s else (gx, gy)
            ar = _read_step_aspect_ratio(s, flow_path, data_dir) if "aspect" in s else None

            # 1) Determine w and h (explicit pinned values always win)
            w = pw
            h = ph
            if w is None and "match_width" in s:
                w = resolved_boxes[s["match_width"]]["w"]
            if h is None and "match_height" in s:
                h = resolved_boxes[s["match_height"]]["h"]

            # Between-anchors span if both right_of & left_of (or below & above) are specified
            if w is None and "right_of" in s and "left_of" in s:
                rx0 = resolved_boxes[s["right_of"]]["x"] + resolved_boxes[s["right_of"]]["w"] + step_gx
                rx1 = resolved_boxes[s["left_of"]]["x"] - step_gx
                if rx1 > rx0:
                    w = rx1 - rx0
            if h is None and "below" in s and "above" in s:
                ry0 = resolved_boxes[s["below"]]["y"] + resolved_boxes[s["below"]]["h"] + step_gy
                ry1 = resolved_boxes[s["above"]]["y"] - step_gy
                if ry1 > ry0:
                    h = ry1 - ry0

            h_ref_id = s.get("right_of") or s.get("left_of")
            v_ref_id = s.get("below") or s.get("above")

            if ar is not None:
                if w is not None and h is None:
                    h = w / ar
                elif h is not None and w is None:
                    w = h * ar
                elif w is None and h is None:
                    if has_cell:
                        if cell_w / cell_h >= ar:
                            h = cell_h
                            w = h * ar
                        else:
                            w = cell_w
                            h = w / ar
                    elif h_ref_id is not None:
                        h = resolved_boxes[h_ref_id]["h"]
                        w = h * ar
                    elif v_ref_id is not None:
                        w = resolved_boxes[v_ref_id]["w"]
                        h = w / ar
                    else:
                        box_w = max(1.0, W - ml - mr)
                        box_h = max(1.0, H - mt - mb)
                        if box_w / box_h >= ar:
                            h = box_h
                            w = h * ar
                        else:
                            w = box_w
                            h = w / ar

            if w is None:
                if has_cell:
                    w = cell_w
                elif v_ref_id is not None:
                    w = resolved_boxes[v_ref_id]["w"]
                elif h_ref_id is not None:
                    w = resolved_boxes[h_ref_id]["w"]
                else:
                    w = max(1.0, W - ml - mr)

            if h is None:
                if has_cell:
                    h = cell_h
                elif h_ref_id is not None:
                    h = resolved_boxes[h_ref_id]["h"]
                elif v_ref_id is not None:
                    h = resolved_boxes[v_ref_id]["h"]
                else:
                    h = max(1.0, H - mt - mb)

            # 2) Determine x and y (explicit pinned values always win)
            align = s.get("align")
            x = px
            y = py

            if x is None:
                if "right_of" in s:
                    ref = resolved_boxes[s["right_of"]]
                    x = ref["x"] + ref["w"] + step_gx
                elif "left_of" in s:
                    ref = resolved_boxes[s["left_of"]]
                    x = ref["x"] - step_gx - w
                elif v_ref_id is not None:
                    ref = resolved_boxes[v_ref_id]
                    if align == "right":
                        x = ref["x"] + ref["w"] - w
                    elif align == "center":
                        x = ref["x"] + (ref["w"] - w) / 2.0
                    else:
                        x = ref["x"]
                elif has_cell:
                    if align == "right":
                        x = cell_x + cell_w - w
                    elif align == "center":
                        x = cell_x + (cell_w - w) / 2.0
                    else:
                        x = cell_x
                else:
                    x = ml

            if y is None:
                if "below" in s:
                    ref = resolved_boxes[s["below"]]
                    y = ref["y"] + ref["h"] + step_gy
                elif "above" in s:
                    ref = resolved_boxes[s["above"]]
                    y = ref["y"] - step_gy - h
                elif h_ref_id is not None:
                    ref = resolved_boxes[h_ref_id]
                    if align == "bottom":
                        y = ref["y"] + ref["h"] - h
                    elif align == "middle":
                        y = ref["y"] + (ref["h"] - h) / 2.0
                    else:
                        y = ref["y"]
                elif has_cell:
                    if align == "bottom":
                        y = cell_y + cell_h - h
                    elif align == "middle":
                        y = cell_y + (cell_h - h) / 2.0
                    else:
                        y = cell_y
                else:
                    y = mt

        # Epsilon clamping and strict canvas bounds verification
        if -1e-6 < x < 0.0:
            x = 0.0
        if -1e-6 < y < 0.0:
            y = 0.0
        if W < x + w <= W + 1e-6:
            w = max(1e-3, W - x)
        if H < y + h <= H + 1e-6:
            h = max(1e-3, H - y)
        if w <= 0 or h <= 0 or x < -1e-6 or y < -1e-6 or x + w > W + 1e-6 or y + h > H + 1e-6:
            raise ValueError(
                f"LAYOUT_OUT_OF_CANVAS step {sid!r} resolved to [x={x:.2f}, y={y:.2f}, w={w:.2f}, h={h:.2f}] mm "
                f"which exceeds canvas [{W:.2f}, {H:.2f}] mm"
            )

        resolved_boxes[sid] = {"x": float(x), "y": float(y), "w": float(w), "h": float(h)}

    # Write resolved coordinates onto steps (preserving pinned steps untouched when no computation occurred)
    resolved_step_records: List[Dict[str, Any]] = []
    for idx, s in enumerate(steps):
        sid = step_ids[idx]
        box = resolved_boxes[sid]
        if step_was_computed[sid]:
            s["unit"] = "mm"
            s["x"] = round(box["x"], 4)
            s["y"] = round(box["y"], 4)
            s["w"] = round(box["w"], 4)
            s["h"] = round(box["h"], 4)
        resolved_step_records.append(
            {
                "id": sid,
                "x": round(box["x"], 4),
                "y": round(box["y"], 4),
                "w": round(box["w"], 4),
                "h": round(box["h"], 4),
                "computed": step_was_computed[sid],
            }
        )

    # Emit auto_panel_labels overlays
    auto_panel_overlays: List[Dict[str, Any]] = []
    panel_cfg = _parse_auto_panel_labels(out_flow.get("auto_panel_labels"))
    if panel_cfg is not None:
        uppercase = panel_cfg["style"] == "A"
        font_pt = float(panel_cfg["font_size_pt"])
        ink = panel_cfg["color"]
        step_h = font_pt * 25.4 / 72.0 * 1.15
        default_dx = 1.2
        default_dy = max(2.2, round(step_h * 0.5 + 0.35, 2))
        dx, dy = panel_cfg["offset_mm"] if panel_cfg["offset_mm"] is not None else (default_dx, default_dy)

        existing_ov_ids = {
            ov.get("id") for ov in out_flow.get("overlays", []) if isinstance(ov, dict) and ov.get("id")
        }
        overlays = list(out_flow.get("overlays", []))
        letter_idx = 0
        font_family = out_flow.get("font_family", "Arial")

        with _figure_cjk_context(out_flow) as fig_cjk:
            for idx, s in enumerate(steps):
                sid = step_ids[idx]
                if s.get("panel_label") is False:
                    continue
                if "panel_letter" in s:
                    letter_idx += 1
                    continue
                label_text = s["panel_label"] if isinstance(s.get("panel_label"), str) else _panel_letter(letter_idx, uppercase)
                letter_idx += 1

                safe_sid = re.sub(r"[^A-Za-z0-9_.-]", "_", str(sid))
                ov_id = f"__panel_label_{safe_sid}"
                if ov_id in existing_ov_ids:
                    continue
                box = resolved_boxes[sid]
                lx = box["x"] + dx
                ly = box["y"] + dy
                # Keep emitted panel label inside canvas bounds
                dummy = {
                    "id": ov_id,
                    "type": "text",
                    "x_mm": 0.0,
                    "y_mm": 0.0,
                    "text": label_text,
                    "font_size_pt": font_pt,
                    "bold": True,
                    "align": "left",
                }
                bb0 = mark_bounds(dummy, font_family, cjk_font=fig_cjk)
                min_lx = max(0.3, -bb0[0] + 0.3)
                max_lx = max(min_lx, W - bb0[2] - 0.3)
                min_ly = max(0.3, -bb0[1] + 0.3)
                max_ly = max(min_ly, H - bb0[3] - 0.3)
                lx = min(max(lx, min_lx), max_lx)
                ly = min(max(ly, min_ly), max_ly)

                ov = {
                    "type": "text",
                    "id": ov_id,
                    "unit": "mm",
                    "pos": [round(lx, 2), round(ly, 2)],
                    "text": label_text,
                    "font_size_pt": font_pt,
                    "bold": True,
                    "align": "left",
                    "color": ink,
                }
                overlays.append(ov)
                auto_panel_overlays.append(ov)
                existing_ov_ids.add(ov_id)

        out_flow["overlays"] = overlays

    return out_flow, {
        "used_declarative": True,
        "canvas_mm": {"width": W, "height": H},
        "resolved_steps": resolved_step_records,
        "auto_panel_overlays": auto_panel_overlays,
    }


# ---------------------------------------------------------------------------
# 4. Pillow + NumPy Visual-Busyness Integral Field
# ---------------------------------------------------------------------------


class _BusynessField:
    """Fast O(1)-query edge-gradient & occupancy busyness field over canvas mm."""

    def __init__(self, ir: Dict[str, Any], base: Path, rects: Dict[str, Tuple[Tuple[float, float, float, float], bool]]):
        self.W = float(ir["meta"]["canvas_mm"]["width"])
        self.H = float(ir["meta"]["canvas_mm"]["height"])
        scale = min(2.0, 320.0 / max(self.W, self.H, 1.0))
        scale = max(scale, 100.0 / max(self.W, self.H, 1.0))
        self.gw = max(32, int(round(self.W * scale)))
        self.gh = max(32, int(round(self.H * scale)))
        self.sx = self.gw / self.W
        self.sy = self.gh / self.H

        busy = np.zeros((self.gh, self.gw), dtype=np.float32)
        occ = np.zeros((self.gh, self.gw), dtype=np.float32)
        fg_mask = np.zeros((self.gh, self.gw), dtype=np.float32)

        groups = {g["group_id"]: g for g in ir.get("scene_groups", [])}
        objs = {o["object_id"]: o for o in ir.get("geometry_nodes", [])}

        for node in ir.get("layout", {}).get("nodes", []):
            if node.get("kind") != "scene_group":
                continue
            nid = node["node_id"]
            if nid in rects:
                rx, ry, rw, rh = rects[nid][0]
            else:
                rx, ry, rw, rh = (
                    float(node["x_mm"]),
                    float(node["y_mm"]),
                    float(node["w_mm"]),
                    float(node["h_mm"]),
                )
            x0 = max(0, min(self.gw - 1, int(math.floor(rx * self.sx))))
            y0 = max(0, min(self.gh - 1, int(math.floor(ry * self.sy))))
            x1 = max(x0 + 1, min(self.gw, int(math.ceil((rx + rw) * self.sx))))
            y1 = max(y0 + 1, min(self.gh, int(math.ceil((ry + rh) * self.sy))))

            grp = groups.get(node.get("ref_id", ""))
            if not grp or not grp.get("member_object_ids"):
                occ[y0:y1, x0:x1] = np.maximum(occ[y0:y1, x0:x1], 0.30)
                continue
            obj = objs.get(grp["member_object_ids"][0], {})
            if obj.get("generator") == "external_image":
                params = obj.get("params", {})
                try:
                    _, _, decoded, _, _ = read_asset("image", params, base)
                    crop_uv = params.get("crop_uv")
                    if isinstance(crop_uv, (list, tuple)) and len(crop_uv) == 4:
                        u0, v0, u1, v1 = (float(v) for v in crop_uv)
                        box = (
                            round(decoded.width * u0),
                            round(decoded.height * v0),
                            round(decoded.width * u1),
                            round(decoded.height * v1),
                        )
                        if box[2] > box[0] and box[3] > box[1]:
                            decoded = decoded.crop(box)
                    pw, ph = x1 - x0, y1 - y0
                    has_alpha = "A" in decoded.getbands()
                    if has_alpha:
                        rgba_im = decoded.convert("RGBA").resize((pw, ph), Image.Resampling.BILINEAR)
                        alpha_arr = np.asarray(rgba_im.getchannel("A"), dtype=np.float32) / 255.0
                        # Composite onto white so transparent margins never turn black in L-mode
                        white_bg = Image.new("RGBA", (pw, ph), (255, 255, 255, 255))
                        comp = Image.alpha_composite(white_bg, rgba_im).convert("L")
                        gray = np.asarray(comp, dtype=np.float32) / 255.0
                        gx_arr = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
                        gy_arr = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
                        grad = np.hypot(gx_arr, gy_arr)
                        ink = np.abs(1.0 - gray)
                        # Transparent regions stay 0.0 (preferred whitespace); opaque subject carries high cost
                        opaque = (alpha_arr > 0.08).astype(np.float32)
                        energy = np.clip((grad * 4.5 + ink * 0.85 + 0.85) * alpha_arr, 0.0, 2.5)
                        busy[y0:y1, x0:x1] = np.maximum(busy[y0:y1, x0:x1], energy)
                        occ[y0:y1, x0:x1] = np.maximum(occ[y0:y1, x0:x1], 0.35 * alpha_arr)
                        fg_mask[y0:y1, x0:x1] = np.maximum(fg_mask[y0:y1, x0:x1], opaque)
                    else:
                        gray_im = decoded.convert("L").resize((pw, ph), Image.Resampling.BILINEAR)
                        gray = np.asarray(gray_im, dtype=np.float32) / 255.0
                        gx_arr = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
                        gy_arr = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
                        grad = np.hypot(gx_arr, gy_arr)
                        bg_val = float(np.median(gray))
                        ink = np.abs(gray - bg_val)
                        energy = np.clip(grad * 4.5 + ink * 0.75, 0.0, 2.5)
                        busy[y0:y1, x0:x1] = np.maximum(busy[y0:y1, x0:x1], energy)
                        occ[y0:y1, x0:x1] = np.maximum(occ[y0:y1, x0:x1], 0.30)
                        fg_mask[y0:y1, x0:x1] = np.maximum(fg_mask[y0:y1, x0:x1], (ink > 0.08).astype(np.float32))
                except Exception:
                    # Graceful fallback when image cannot be read from base
                    busy[y0:y1, x0:x1] = np.maximum(busy[y0:y1, x0:x1], 0.5)
                    occ[y0:y1, x0:x1] = np.maximum(occ[y0:y1, x0:x1], 0.30)
            else:
                occ[y0:y1, x0:x1] = np.maximum(occ[y0:y1, x0:x1], 0.30)
                busy[y0:y1, x0:x1] = np.maximum(busy[y0:y1, x0:x1], 0.35)

        self.field = busy + occ
        self.sat = np.pad(self.field, ((1, 0), (1, 0)), mode="constant").cumsum(axis=0).cumsum(axis=1)
        self.fg_sat = np.pad(fg_mask, ((1, 0), (1, 0)), mode="constant").cumsum(axis=0).cumsum(axis=1)

    def box_score(self, box: BBox) -> float:
        x0 = max(0, min(self.gw - 1, int(math.floor(box[0] * self.sx))))
        y0 = max(0, min(self.gh - 1, int(math.floor(box[1] * self.sy))))
        x1 = max(x0 + 1, min(self.gw, int(math.ceil(box[2] * self.sx))))
        y1 = max(y0 + 1, min(self.gh, int(math.ceil(box[3] * self.sy))))
        area = float((x1 - x0) * (y1 - y0))
        total = float(self.sat[y1, x1] - self.sat[y0, x1] - self.sat[y1, x0] + self.sat[y0, x0])
        return total / max(1.0, area)

    def foreground_overlap_fraction(self, box: BBox) -> float:
        """Return fraction [0, 1] of `box` pixels overlapping opaque/non-background image subjects."""
        x0 = max(0, min(self.gw - 1, int(math.floor(box[0] * self.sx))))
        y0 = max(0, min(self.gh - 1, int(math.floor(box[1] * self.sy))))
        x1 = max(x0 + 1, min(self.gw, int(math.ceil(box[2] * self.sx))))
        y1 = max(y0 + 1, min(self.gh, int(math.ceil(box[3] * self.sy))))
        area = float((x1 - x0) * (y1 - y0))
        total = float(self.fg_sat[y1, x1] - self.fg_sat[y0, x1] - self.fg_sat[y1, x0] + self.fg_sat[y0, x0])
        return total / max(1.0, area)


# ---------------------------------------------------------------------------
# 5. Exact 1D PAVA Minimal-Displacement Interval Relaxation
# ---------------------------------------------------------------------------


def _pava_relax_1d(
    targets: Sequence[float],
    lows: Sequence[float],
    highs: Sequence[float],
    bound_min: float,
    bound_max: float,
    gap: float = 1.2,
) -> List[float]:
    """Exact O(k) Pool Adjacent Violators minimal-displacement 1D spacing inside [bound_min, bound_max]."""
    k = len(targets)
    if k == 0:
        return []
    if k == 1:
        lo = bound_min + lows[0]
        hi = bound_max - highs[0]
        if lo > hi:
            return [(bound_min + bound_max) * 0.5]
        return [min(max(targets[0], lo), hi)]

    total_extent = sum(lows[i] + highs[i] for i in range(k))
    avail = bound_max - bound_min
    eff_gap = gap
    if total_extent + (k - 1) * eff_gap > avail:
        eff_gap = max(0.25, (avail - total_extent) / max(1, k - 1))

    offsets = [0.0] * k
    for i in range(1, k):
        offsets[i] = offsets[i - 1] + highs[i - 1] + lows[i] + eff_gap

    L = bound_min + lows[0]
    U = bound_max - highs[k - 1] - offsets[k - 1]
    if L > U:
        # Tightly pack evenly across available span
        span = max(0.0, (bound_max - highs[k - 1]) - (bound_min + lows[0]))
        return [bound_min + lows[0] + span * (i / max(1, k - 1)) for i in range(k)]

    shifted = [targets[i] - offsets[i] for i in range(k)]
    # PAVA blocks: [start_idx, end_idx_exclusive, sum_val, count]
    blocks: List[List[float]] = []
    for i, val in enumerate(shifted):
        blocks.append([i, i + 1, val, 1.0])
        while len(blocks) >= 2 and (blocks[-2][2] / blocks[-2][3]) > (blocks[-1][2] / blocks[-1][3]):
            b2 = blocks.pop()
            b1 = blocks[-1]
            b1[1] = b2[1]
            b1[2] += b2[2]
            b1[3] += b2[3]

    z = [0.0] * k
    for b in blocks:
        val = min(max(b[2] / b[3], L), U)
        for idx in range(int(b[0]), int(b[1])):
            z[idx] = val

    return [z[i] + offsets[i] for i in range(k)]


# ---------------------------------------------------------------------------
# 6. Overlay Geometry & Violation Inspector
# ---------------------------------------------------------------------------


def _safe_layer_rects(ir: Dict[str, Any], base: Path) -> Dict[str, Tuple[Tuple[float, float, float, float], bool]]:
    try:
        return layer_rects(ir, base)
    except Exception:
        rects: Dict[str, Tuple[Tuple[float, float, float, float], bool]] = {}
        for node in ir.get("layout", {}).get("nodes", []):
            if node.get("kind") == "scene_group":
                rects[node["node_id"]] = (
                    (float(node["x_mm"]), float(node["y_mm"]), float(node["w_mm"]), float(node["h_mm"])),
                    False,
                )
        return rects


def _callout_text_metrics(
    item: Dict[str, Any],
    font: str,
    cjk_font: Optional[str] = None,
) -> Tuple[float, float, float, float]:
    """Return (text_w, above_anchor, below_anchor, total_h) for an elbow_callout's text part."""
    pt = float(item.get("font_size_pt", 9.0))
    dummy = {
        "id": item["id"] + "_text",
        "type": "text",
        "x_mm": 0.0,
        "y_mm": 0.0,
        "text": item["text"],
        "font_size_pt": pt,
        "align": "left",
    }
    for k in ("bold", "halo", "line_spacing", "cjk_font_family"):
        if k in item:
            dummy[k] = item[k]
    _, bb, _ = _text_layout(dummy, font, cjk_font=cjk_font)
    return (bb[2] - bb[0], -bb[1], bb[3], bb[3] - bb[1])


def _text_anchor_extents(
    item: Dict[str, Any],
    font: str,
    cjk_font: Optional[str] = None,
) -> Tuple[float, float, float, float]:
    """Return (left_off, top_off, right_off, bottom_off) relative to item's (x_mm, y_mm)."""
    probe = dict(item, x_mm=0.0, y_mm=0.0)
    bb = mark_bounds(probe, font, cjk_font=cjk_font)
    return (bb[0], bb[1], bb[2], bb[3])


def _callout_geometry(
    item: Dict[str, Any],
    font: str,
    rects: Dict[str, Any],
    cjk_font: Optional[str] = None,
) -> Tuple[List[Segment], BBox, Tuple[float, float]]:
    """Compute exact leader segments, text bbox, and text anchor for an elbow_callout."""
    m = resolve_mark(item, rects) if rects else dict(item)
    x, y = float(m["x_mm"]), float(m["y_mm"])
    u, v = float(m["x2_mm"]), float(m["y2_mm"])
    pt = float(m.get("font_size_pt", 9.0))
    side = resolve_callout_side(m)
    if side in ("left", "right"):
        knee = (x + math.copysign(min(abs(v - y), 0.75 * abs(u - x)), u - x), v)
        start = (u + (1.0 if side == "right" else -1.0), v)
        align = "left" if side == "right" else "right"
    else:
        knee = (u, y + math.copysign(min(abs(u - x), 0.75 * abs(v - y)), v - y))
        start = (u, v + (pt * 0.24 + 1.0) * (1.0 if side == "bottom" else -1.0))
        align = "center"
    a, b = m.get("elbow_mm", knee)
    a, b = float(a), float(b)
    if (a, b) == (x, y):
        a, b = u, v
    segs: List[Segment] = []
    if (a, b) != (u, v):
        segs.append((u, v, a, b))
    segs.append((a, b, x, y))
    text_part = {
        "id": m["id"] + "_text",
        "type": "text",
        "x_mm": start[0],
        "y_mm": start[1],
        "text": m["text"],
        "font_size_pt": pt,
        "align": align,
    }
    for k in ("bold", "halo", "line_spacing", "cjk_font_family"):
        if k in m:
            text_part[k] = m[k]
    tbb = mark_bounds(text_part, font, cjk_font=cjk_font)
    return segs, tbb, start


def _collect_overlay_state(
    ir: Dict[str, Any],
    rects: Dict[str, Any],
    font: str,
    cjk_font: Optional[str] = None,
) -> Tuple[List[Tuple[str, str, BBox]], List[Tuple[str, Segment]], List[Tuple[str, float]], List[Tuple[str, str]]]:
    """Collect (parent_id, part_id, bbox), (parent_id, leader_seg), (parent_id, font_pt), and out-of-canvas records."""
    W = float(ir["meta"]["canvas_mm"]["width"])
    H = float(ir["meta"]["canvas_mm"]["height"])
    eff_cjk = cjk_font if cjk_font is not None else ir.get("meta", {}).get("cjk_font_family")
    text_boxes: List[Tuple[str, str, BBox]] = []
    leader_segs: List[Tuple[str, Segment]] = []
    fonts_seen: List[Tuple[str, float]] = []
    oob_list: List[Tuple[str, str]] = []

    with _figure_cjk_context(eff_cjk):
        for item in ir.get("layout", {}).get("overlays", []):
            oid = item["id"]
            resolved = resolve_mark(item, rects) if rects else dict(item)
            kind = resolved["type"]

            # Raw coordinate bounds check matching validator.py
            if (
                resolved["x_mm"] < -1e-6
                or resolved["x_mm"] > W + 1e-6
                or resolved["y_mm"] < -1e-6
                or resolved["y_mm"] > H + 1e-6
            ):
                oob_list.append((oid, f"outside_canvas: {oid} anchor ({resolved['x_mm']:.2f}, {resolved['y_mm']:.2f})"))
            if "x2_mm" in resolved and (
                resolved["x2_mm"] < -1e-6
                or resolved["x2_mm"] > W + 1e-6
                or resolved["y2_mm"] < -1e-6
                or resolved["y2_mm"] > H + 1e-6
            ):
                oob_list.append((oid, f"outside_canvas: {oid} endpoint ({resolved['x2_mm']:.2f}, {resolved['y2_mm']:.2f})"))

            if kind == "elbow_callout":
                segs, tbb, start = _callout_geometry(resolved, font, {}, cjk_font=eff_cjk)
                for seg in segs:
                    leader_segs.append((oid, seg))
                    if (
                        min(seg[0], seg[2]) < -1e-6
                        or max(seg[0], seg[2]) > W + 1e-6
                        or min(seg[1], seg[3]) < -1e-6
                        or max(seg[1], seg[3]) > H + 1e-6
                    ):
                        oob_list.append((oid, f"outside_canvas: {oid} leader outside canvas"))
                text_boxes.append((oid, oid + "_text", tbb))
                fonts_seen.append((oid, float(resolved.get("font_size_pt", 9.0))))
                if (
                    start[0] < -1e-6
                    or start[0] > W + 1e-6
                    or start[1] < -1e-6
                    or start[1] > H + 1e-6
                    or outside_canvas(tbb, W, H)
                ):
                    oob_list.append((oid, f"outside_canvas: {oid} text box {tuple(round(v, 2) for v in tbb)}"))
            else:
                try:
                    parts = list(_parts(resolved, font, rects, cjk_font=eff_cjk))
                except Exception:
                    parts = [resolved]
                for part in parts:
                    if part.get("text") or part.get("label"):
                        bb = mark_bounds(part, font, cjk_font=eff_cjk)
                        text_boxes.append((oid, part["id"], bb))
                        fonts_seen.append((oid, float(part.get("font_size_pt", resolved.get("font_size_pt", 9.0)))))
                        if outside_canvas(bb, W, H):
                            oob_list.append((oid, f"outside_canvas: {part['id']} box {tuple(round(v, 2) for v in bb)}"))
                    elif part["type"] == "box":
                        bx, by = float(part["x_mm"]), float(part["y_mm"])
                        bw, bh = float(part.get("w_mm", 0.0)), float(part.get("h_mm", 0.0))
                        if bx < -1e-6 or by < -1e-6 or bx + bw > W + 1e-6 or by + bh > H + 1e-6:
                            oob_list.append((oid, f"outside_canvas: {part['id']} box"))
                    if part["type"] == "arrow":
                        shaft_bb = _arrow_shaft_bounds(part)
                        if outside_canvas(shaft_bb, W, H):
                            oob_list.append((oid, f"outside_canvas: {part['id']} shaft {tuple(round(v, 2) for v in shaft_bb)}"))
                        for cap_bb in tbar_cap_bounds(part):
                            if box_outside_canvas_exact(cap_bb, W, H):
                                oob_list.append((oid, f"outside_canvas: {part['id']} tbar cap {tuple(round(v, 2) for v in cap_bb)}"))

    return text_boxes, leader_segs, fonts_seen, oob_list


def _inspect_violations(
    ir: Dict[str, Any],
    rects: Dict[str, Any],
    font: str,
    min_font_pt: float,
    cjk_font: Optional[str] = None,
) -> Dict[str, Any]:
    """Return structured and flat string violation lists across all overlays."""
    eff_cjk = cjk_font if cjk_font is not None else ir.get("meta", {}).get("cjk_font_family")
    text_boxes, leader_segs, fonts_seen, oob_list = _collect_overlay_state(ir, rects, font, cjk_font=eff_cjk)
    messages: List[str] = []
    seen_msgs: Set[str] = set()

    def _add(msg: str) -> None:
        if msg not in seen_msgs:
            seen_msgs.add(msg)
            messages.append(msg)

    oob_ids: Set[str] = set()
    for oid, msg in oob_list:
        oob_ids.add(oid)
        _add(msg)

    small_font_ids: List[str] = []
    for oid, pt in fonts_seen:
        if pt < min_font_pt - 1e-6:
            small_font_ids.append(oid)
            _add(f"min_font_pt: {oid} has {pt} pt < {min_font_pt} pt")

    text_overlaps: List[Tuple[str, str]] = []
    for i in range(len(text_boxes)):
        p1, name1, bb1 = text_boxes[i]
        for j in range(i + 1, len(text_boxes)):
            p2, name2, bb2 = text_boxes[j]
            if p1 == p2:
                continue
            if boxes_overlap(bb1, bb2, pad=0.15):
                text_overlaps.append((p1, p2))
                _add(f"text_overlap: {name1} <-> {name2}")

    leader_crossings: List[Tuple[str, str]] = []
    for i in range(len(leader_segs)):
        p1, s1 = leader_segs[i]
        for j in range(i + 1, len(leader_segs)):
            p2, s2 = leader_segs[j]
            if p1 == p2:
                continue
            if segments_intersect(s1, s2):
                pair = (p1, p2)
                if pair not in leader_crossings and (p2, p1) not in leader_crossings:
                    leader_crossings.append(pair)
                _add(f"leader_crossing: {p1} crosses {p2}")

    leader_text_hits: List[Tuple[str, str]] = []
    for lp, lseg in leader_segs:
        for tp, tname, tbb in text_boxes:
            if lp == tp:
                continue
            if segment_intersects_bbox(lseg, tbb):
                pair = (lp, tp)
                if pair not in leader_text_hits:
                    leader_text_hits.append(pair)
                _add(f"leader_text_intersection: {lp} crosses {tname}")

    return {
        "messages": messages,
        "oob_ids": oob_ids,
        "small_font_ids": small_font_ids,
        "text_overlaps": text_overlaps,
        "leader_crossings": leader_crossings,
        "leader_text_hits": leader_text_hits,
        "text_boxes": text_boxes,
        "leader_segs": leader_segs,
    }


# ---------------------------------------------------------------------------
# 7. Deterministic Overlay & Callout Avoidance Solver
# ---------------------------------------------------------------------------


def _snapshot_overlay(item: Dict[str, Any]) -> Dict[str, Any]:
    snap: Dict[str, Any] = {}
    for k in ("x_mm", "y_mm", "x2_mm", "y2_mm", "side", "font_size_pt"):
        if k in item:
            snap[k] = item[k]
    if "elbow_mm" in item:
        snap["elbow_mm"] = list(item["elbow_mm"])
    return snap


def _apply_pos_update(item: Dict[str, Any], new_x: float, new_y: float) -> None:
    old_x, old_y = float(item["x_mm"]), float(item["y_mm"])
    dx, dy = new_x - old_x, new_y - old_y
    item["x_mm"] = round(new_x, 2)
    item["y_mm"] = round(new_y, 2)
    if item.get("type") == "scale_bar" and "x2_mm" in item and "y2_mm" in item:
        length = float(item["x2_mm"]) - old_x
        item["x2_mm"] = round(item["x_mm"] + length, 2)
        item["y2_mm"] = item["y_mm"]
    bindings = item.get("bindings")
    if isinstance(bindings, dict) and "pos" in bindings:
        off = list(bindings["pos"].get("offset_mm", [0.0, 0.0]))
        bindings["pos"]["offset_mm"] = [round(float(off[0]) + dx, 2), round(float(off[1]) + dy, 2)]


def _apply_callout_update(
    item: Dict[str, Any],
    u: float,
    v: float,
    side: str,
    elbow: Optional[Tuple[float, float]] = None,
) -> None:
    item["x2_mm"] = round(u, 2)
    item["y2_mm"] = round(v, 2)
    item["side"] = side
    if elbow is not None:
        item["elbow_mm"] = [round(elbow[0], 2), round(elbow[1], 2)]
    else:
        item.pop("elbow_mm", None)
    bindings = item.get("bindings")
    if isinstance(bindings, dict):
        bindings.pop("end", None)
        bindings.pop("elbow", None)
        if not bindings:
            item.pop("bindings", None)


def _find_target_layer_rect(
    item: Dict[str, Any],
    rects: Dict[str, Tuple[Tuple[float, float, float, float], bool]],
    W: float,
    H: float,
) -> Tuple[float, float, float, float]:
    bindings = item.get("bindings", {})
    if isinstance(bindings, dict) and "target" in bindings:
        ref = bindings["target"].get("ref")
        if ref in rects:
            return rects[ref][0]
    tx, ty = float(item["x_mm"]), float(item["y_mm"])
    for (rx, ry, rw, rh), _ in rects.values():
        if rx - 1e-6 <= tx <= rx + rw + 1e-6 and ry - 1e-6 <= ty <= ry + rh + 1e-6:
            return (rx, ry, rw, rh)
    return (0.0, 0.0, W, H)


def _side_candidate_rail(
    side: str,
    tx: float,
    ty: float,
    tw: float,
    above: float,
    below: float,
    pt: float,
    layer_rect: Tuple[float, float, float, float],
    W: float,
    H: float,
    busy: _BusynessField,
) -> Optional[Tuple[float, float, float]]:
    """Return (rail_coord, busyness_score, dist_mm) for placing a callout on `side`, or None if infeasible."""
    lx, ly, lw, lh = layer_rect
    margin_gap = 2.8
    min_arm = 3.5

    if side == "right":
        u_max = W - _EDGE_PAD_MM - 1.0 - tw
        u_min = tx + min_arm
        if u_min > u_max:
            return None
        u_ext = lx + lw + margin_gap
        candidates: List[float] = []
        if u_min <= u_ext <= u_max:
            candidates.append(u_ext)
        # Also sample interior/margin rail columns
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            candidates.append(u_min + (u_max - u_min) * frac)
        best = None
        for u in candidates:
            v_clamped = min(max(ty, _EDGE_PAD_MM + above), H - _EDGE_PAD_MM - below)
            bb = (u + 1.0, v_clamped - above, u + 1.0 + tw, v_clamped + below)
            if outside_canvas(bb, W, H):
                continue
            bscore = busy.box_score(bb)
            dist = abs(u - tx)
            # Small bonus for exterior margin rail when clean
            ext_bonus = -0.15 if abs(u - u_ext) < 0.2 else 0.0
            cost = bscore * 2.0 + (dist / max(W, 1.0)) * 0.55 + ext_bonus
            if best is None or cost < best[0]:
                best = (cost, u, bscore, dist)
        return (best[1], best[2], best[3]) if best is not None else None

    if side == "left":
        u_min = _EDGE_PAD_MM + 1.0 + tw
        u_max = tx - min_arm
        if u_min > u_max:
            return None
        u_ext = lx - margin_gap
        candidates = []
        if u_min <= u_ext <= u_max:
            candidates.append(u_ext)
        for frac in (1.0, 0.75, 0.5, 0.25, 0.0):
            candidates.append(u_min + (u_max - u_min) * frac)
        best = None
        for u in candidates:
            v_clamped = min(max(ty, _EDGE_PAD_MM + above), H - _EDGE_PAD_MM - below)
            bb = (u - 1.0 - tw, v_clamped - above, u - 1.0, v_clamped + below)
            if outside_canvas(bb, W, H):
                continue
            bscore = busy.box_score(bb)
            dist = abs(tx - u)
            ext_bonus = -0.15 if abs(u - u_ext) < 0.2 else 0.0
            cost = bscore * 2.0 + (dist / max(W, 1.0)) * 0.55 + ext_bonus
            if best is None or cost < best[0]:
                best = (cost, u, bscore, dist)
        return (best[1], best[2], best[3]) if best is not None else None

    v_off = pt * 0.24 + 1.0
    if side == "top":
        v_min = _EDGE_PAD_MM + v_off + above
        v_max = ty - min_arm
        if v_min > v_max:
            return None
        v_ext = ly - margin_gap
        candidates = []
        if v_min <= v_ext <= v_max:
            candidates.append(v_ext)
        for frac in (1.0, 0.65, 0.35, 0.0):
            candidates.append(v_min + (v_max - v_min) * frac)
        best = None
        for v in candidates:
            u_clamped = min(max(tx, _EDGE_PAD_MM + tw * 0.5), W - _EDGE_PAD_MM - tw * 0.5)
            sy = v - v_off
            bb = (u_clamped - tw * 0.5, sy - above, u_clamped + tw * 0.5, sy + below)
            if outside_canvas(bb, W, H):
                continue
            bscore = busy.box_score(bb)
            dist = abs(ty - v)
            ext_bonus = -0.15 if abs(v - v_ext) < 0.2 else 0.0
            cost = bscore * 2.0 + (dist / max(H, 1.0)) * 0.55 + ext_bonus
            if best is None or cost < best[0]:
                best = (cost, v, bscore, dist)
        return (best[1], best[2], best[3]) if best is not None else None

    # side == "bottom"
    v_min = ty + min_arm
    v_max = H - _EDGE_PAD_MM - v_off - below
    if v_min > v_max:
        return None
    v_ext = ly + lh + margin_gap
    candidates = []
    if v_min <= v_ext <= v_max:
        candidates.append(v_ext)
    for frac in (0.0, 0.35, 0.65, 1.0):
        candidates.append(v_min + (v_max - v_min) * frac)
    best = None
    for v in candidates:
        u_clamped = min(max(tx, _EDGE_PAD_MM + tw * 0.5), W - _EDGE_PAD_MM - tw * 0.5)
        sy = v + v_off
        bb = (u_clamped - tw * 0.5, sy - above, u_clamped + tw * 0.5, sy + below)
        if outside_canvas(bb, W, H):
            continue
        bscore = busy.box_score(bb)
        dist = abs(v - ty)
        ext_bonus = -0.15 if abs(v - v_ext) < 0.2 else 0.0
        cost = bscore * 2.0 + (dist / max(H, 1.0)) * 0.55 + ext_bonus
        if best is None or cost < best[0]:
            best = (cost, v, bscore, dist)
    return (best[1], best[2], best[3]) if best is not None else None


def _place_side_group(
    side: str,
    group_items: List[Dict[str, Any]],
    font: str,
    W: float,
    H: float,
    rects: Dict[str, Tuple[Tuple[float, float, float, float], bool]],
    busy: _BusynessField,
    cjk_font: Optional[str] = None,
) -> None:
    """Place all elbow_callouts assigned to `side` using PAVA 1D relaxation + crossing-free knee routing."""
    if not group_items:
        return

    metrics = [_callout_text_metrics(it, font, cjk_font=cjk_font) for it in group_items]
    pts = [float(it.get("font_size_pt", 9.0)) for it in group_items]

    if side in ("right", "left"):
        # Sort by target y (tie-break by target x and id for determinism)
        order = sorted(
            range(len(group_items)),
            key=lambda i: (float(group_items[i]["y_mm"]), float(group_items[i]["x_mm"]), group_items[i]["id"]),
        )
        ordered_items = [group_items[i] for i in order]
        ordered_metrics = [metrics[i] for i in order]

        targets_y = [float(it["y_mm"]) for it in ordered_items]
        above_list = [m[1] for m in ordered_metrics]
        below_list = [m[2] for m in ordered_metrics]
        v_slots = _pava_relax_1d(targets_y, above_list, below_list, _EDGE_PAD_MM, H - _EDGE_PAD_MM, gap=1.3)

        # Choose a clean shared rail u that keeps every label inside canvas and outside all targets
        tx_vals = [float(it["x_mm"]) for it in ordered_items]
        max_tw = max(m[0] for m in ordered_metrics)
        layer_rects_list = [_find_target_layer_rect(it, rects, W, H) for it in ordered_items]

        if side == "right":
            u_cap = W - _EDGE_PAD_MM - 1.0 - max_tw
            max_tx = max(tx_vals)
            ext_u = max(r[0] + r[2] for r in layer_rects_list) + 2.8
            if max_tx + 3.0 <= ext_u <= u_cap:
                u_rail = ext_u
            elif u_cap >= max_tx + 2.0:
                # Pick cleanest column in [max_tx + 2.5, u_cap]
                u_lo = min(u_cap, max_tx + 3.5)
                best_u = u_cap
                best_sc = float("inf")
                for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
                    uc = u_lo + (u_cap - u_lo) * frac
                    sc = sum(
                        busy.box_score((uc + 1.0, v_slots[i] - above_list[i], uc + 1.0 + ordered_metrics[i][0], v_slots[i] + below_list[i]))
                        for i in range(len(ordered_items))
                    )
                    if sc < best_sc:
                        best_sc = sc
                        best_u = uc
                u_rail = best_u
            else:
                u_rail = max(max_tx + 0.8, min(u_cap, W - _EDGE_PAD_MM - 1.5))

            stub = min(3.0, max(0.6, (u_rail - max_tx) * 0.35)) if u_rail > max_tx + 0.8 else 0.0
            x_knee = max(0.2, min(W - 0.2, u_rail - stub))
        else:
            u_floor = _EDGE_PAD_MM + 1.0 + max_tw
            min_tx = min(tx_vals)
            ext_u = min(r[0] for r in layer_rects_list) - 2.8
            if u_floor <= ext_u <= min_tx - 3.0:
                u_rail = ext_u
            elif u_floor <= min_tx - 2.0:
                u_hi = max(u_floor, min_tx - 3.5)
                best_u = u_floor
                best_sc = float("inf")
                for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
                    uc = u_floor + (u_hi - u_floor) * frac
                    sc = sum(
                        busy.box_score((uc - 1.0 - ordered_metrics[i][0], v_slots[i] - above_list[i], uc - 1.0, v_slots[i] + below_list[i]))
                        for i in range(len(ordered_items))
                    )
                    if sc < best_sc:
                        best_sc = sc
                        best_u = uc
                u_rail = best_u
            else:
                u_rail = min(min_tx - 0.8, max(u_floor, _EDGE_PAD_MM + 1.5))

            stub = min(3.0, max(0.6, (min_tx - u_rail) * 0.35)) if min_tx > u_rail + 0.8 else 0.0
            x_knee = max(0.2, min(W - 0.2, u_rail + stub))

        # Pairwise uncrossing on diagonals T_i -> (x_knee, v_slot[perm[i]])
        n = len(ordered_items)
        perm = list(range(n))
        for _ in range(n * n + 4):
            swapped = False
            for i in range(n):
                ti = (float(ordered_items[i]["x_mm"]), float(ordered_items[i]["y_mm"]))
                for j in range(i + 1, n):
                    tj = (float(ordered_items[j]["x_mm"]), float(ordered_items[j]["y_mm"]))
                    ki = (x_knee, v_slots[perm[i]])
                    kj = (x_knee, v_slots[perm[j]])
                    if segments_intersect((*ti, *ki), (*tj, *kj)):
                        if not segments_intersect((*ti, *kj), (*tj, *ki)):
                            perm[i], perm[j] = perm[j], perm[i]
                            swapped = True
            if not swapped:
                break

        # Re-run PAVA using final uncrossed permutation order so multi-line heights never overlap
        inv_perm = [0] * n
        for item_idx, slot_idx in enumerate(perm):
            inv_perm[slot_idx] = item_idx
        final_items = [ordered_items[inv_perm[s]] for s in range(n)]
        final_metrics = [ordered_metrics[inv_perm[s]] for s in range(n)]
        v_final = _pava_relax_1d(
            [float(it["y_mm"]) for it in final_items],
            [m[1] for m in final_metrics],
            [m[2] for m in final_metrics],
            _EDGE_PAD_MM,
            H - _EDGE_PAD_MM,
            gap=1.3,
        )

        # Final uncrossing pass (recomputing PAVA whenever heights differ)
        for _ in range(n * n + 2):
            swapped = False
            for i in range(n):
                ti = (float(final_items[i]["x_mm"]), float(final_items[i]["y_mm"]))
                ki = (x_knee, v_final[i])
                for j in range(i + 1, n):
                    tj = (float(final_items[j]["x_mm"]), float(final_items[j]["y_mm"]))
                    kj = (x_knee, v_final[j])
                    if segments_intersect((*ti, *ki), (*tj, *kj)) and not segments_intersect((*ti, *kj), (*tj, *ki)):
                        final_items[i], final_items[j] = final_items[j], final_items[i]
                        final_metrics[i], final_metrics[j] = final_metrics[j], final_metrics[i]
                        v_final = _pava_relax_1d(
                            [float(it["y_mm"]) for it in final_items],
                            [m[1] for m in final_metrics],
                            [m[2] for m in final_metrics],
                            _EDGE_PAD_MM,
                            H - _EDGE_PAD_MM,
                            gap=1.3,
                        )
                        swapped = True
                        break
                if swapped:
                    break
            if not swapped:
                break

        for it, m, v_pos in zip(final_items, final_metrics, v_final):
            if side == "right":
                u_i = min(u_rail, W - _EDGE_PAD_MM - 1.0 - m[0])
                u_i = max(0.5, u_i)
                kx = min(u_i, x_knee)
            else:
                u_i = max(u_rail, _EDGE_PAD_MM + 1.0 + m[0])
                u_i = min(W - 0.5, u_i)
                kx = max(u_i, x_knee)
            _apply_callout_update(it, u_i, v_pos, side, elbow=(kx, v_pos))
        return

    # Top / Bottom side (exact transpose)
    order = sorted(
        range(len(group_items)),
        key=lambda i: (float(group_items[i]["x_mm"]), float(group_items[i]["y_mm"]), group_items[i]["id"]),
    )
    ordered_items = [group_items[i] for i in order]
    ordered_metrics = [metrics[i] for i in order]
    ordered_pts = [pts[i] for i in order]

    targets_x = [float(it["x_mm"]) for it in ordered_items]
    half_ws = [m[0] * 0.5 for m in ordered_metrics]
    u_slots = _pava_relax_1d(targets_x, half_ws, half_ws, _EDGE_PAD_MM, W - _EDGE_PAD_MM, gap=1.5)

    ty_vals = [float(it["y_mm"]) for it in ordered_items]
    max_v_off = max(pt * 0.24 + 1.0 for pt in ordered_pts)
    max_above = max(m[1] for m in ordered_metrics)
    max_below = max(m[2] for m in ordered_metrics)
    layer_rects_list = [_find_target_layer_rect(it, rects, W, H) for it in ordered_items]

    if side == "top":
        v_floor = _EDGE_PAD_MM + max_v_off + max_above
        min_ty = min(ty_vals)
        ext_v = min(r[1] for r in layer_rects_list) - 2.8
        if v_floor <= ext_v <= min_ty - 3.0:
            v_rail = ext_v
        elif v_floor <= min_ty - 2.0:
            v_rail = v_floor + (min_ty - 3.0 - v_floor) * 0.25
        else:
            v_rail = max(v_floor, _EDGE_PAD_MM + 1.5)
        stub = min(2.5, max(0.5, (min_ty - v_rail) * 0.35)) if min_ty > v_rail + 0.6 else 0.0
        y_knee = max(0.2, min(H - 0.2, v_rail + stub))
    else:
        v_cap = H - _EDGE_PAD_MM - max_v_off - max_below
        max_ty = max(ty_vals)
        ext_v = max(r[1] + r[3] for r in layer_rects_list) + 2.8
        if max_ty + 3.0 <= ext_v <= v_cap:
            v_rail = ext_v
        elif max_ty + 2.0 <= v_cap:
            v_rail = v_cap - (v_cap - (max_ty + 3.0)) * 0.25
        else:
            v_rail = min(v_cap, H - _EDGE_PAD_MM - 1.5)
        stub = min(2.5, max(0.5, (v_rail - max_ty) * 0.35)) if v_rail > max_ty + 0.6 else 0.0
        y_knee = max(0.2, min(H - 0.2, v_rail - stub))

    n = len(ordered_items)
    perm = list(range(n))
    for _ in range(n * n + 4):
        swapped = False
        for i in range(n):
            ti = (float(ordered_items[i]["x_mm"]), float(ordered_items[i]["y_mm"]))
            for j in range(i + 1, n):
                tj = (float(ordered_items[j]["x_mm"]), float(ordered_items[j]["y_mm"]))
                ki = (u_slots[perm[i]], y_knee)
                kj = (u_slots[perm[j]], y_knee)
                if segments_intersect((*ti, *ki), (*tj, *kj)) and not segments_intersect((*ti, *kj), (*tj, *ki)):
                    perm[i], perm[j] = perm[j], perm[i]
                    swapped = True
        if not swapped:
            break

    inv_perm = [0] * n
    for item_idx, slot_idx in enumerate(perm):
        inv_perm[slot_idx] = item_idx
    final_items = [ordered_items[inv_perm[s]] for s in range(n)]
    final_metrics = [ordered_metrics[inv_perm[s]] for s in range(n)]
    u_final = _pava_relax_1d(
        [float(it["x_mm"]) for it in final_items],
        [m[0] * 0.5 for m in final_metrics],
        [m[0] * 0.5 for m in final_metrics],
        _EDGE_PAD_MM,
        W - _EDGE_PAD_MM,
        gap=1.5,
    )

    for _ in range(n * n + 2):
        swapped = False
        for i in range(n):
            ti = (float(final_items[i]["x_mm"]), float(final_items[i]["y_mm"]))
            ki = (u_final[i], y_knee)
            for j in range(i + 1, n):
                tj = (float(final_items[j]["x_mm"]), float(final_items[j]["y_mm"]))
                kj = (u_final[j], y_knee)
                if segments_intersect((*ti, *ki), (*tj, *kj)) and not segments_intersect((*ti, *kj), (*tj, *ki)):
                    final_items[i], final_items[j] = final_items[j], final_items[i]
                    final_metrics[i], final_metrics[j] = final_metrics[j], final_metrics[i]
                    u_final = _pava_relax_1d(
                        [float(it["x_mm"]) for it in final_items],
                        [m[0] * 0.5 for m in final_metrics],
                        [m[0] * 0.5 for m in final_metrics],
                        _EDGE_PAD_MM,
                        W - _EDGE_PAD_MM,
                        gap=1.5,
                    )
                    swapped = True
                    break
            if swapped:
                break
        if not swapped:
            break

    for it, u_pos in zip(final_items, u_final):
        _apply_callout_update(it, u_pos, v_rail, side, elbow=(u_pos, y_knee))


def _solve_auto_callouts(
    ir: Dict[str, Any],
    auto_callouts: List[Dict[str, Any]],
    font: str,
    rects: Dict[str, Tuple[Tuple[float, float, float, float], bool]],
    busy: _BusynessField,
    cjk_font: Optional[str] = None,
) -> None:
    """Assign optimal clean sides & crossing-free PAVA rails to all `end: 'auto'` elbow_callouts."""
    if not auto_callouts:
        return
    W = float(ir["meta"]["canvas_mm"]["width"])
    H = float(ir["meta"]["canvas_mm"]["height"])
    eff_cjk = cjk_font if cjk_font is not None else ir.get("meta", {}).get("cjk_font_family")

    # Score all 4 sides per callout
    side_choices: Dict[str, List[Tuple[float, str]]] = {}
    assigned_side: Dict[str, str] = {}
    metrics_by_id: Dict[str, Tuple[float, float, float, float]] = {}

    for it in auto_callouts:
        oid = it["id"]
        tx, ty = float(it["x_mm"]), float(it["y_mm"])
        tw, above, below, th = _callout_text_metrics(it, font, cjk_font=eff_cjk)
        metrics_by_id[oid] = (tw, above, below, th)
        pt = float(it.get("font_size_pt", 9.0))
        lrect = _find_target_layer_rect(it, rects, W, H)

        scored: List[Tuple[float, str]] = []
        explicit_side = it.get("side")
        for cand_side in ("right", "left", "top", "bottom"):
            res = _side_candidate_rail(cand_side, tx, ty, tw, above, below, pt, lrect, W, H, busy)
            if res is None:
                continue
            _rail, bscore, dist = res
            norm_dist = dist / max(W, H, 1.0)
            # Mild preference for left/right over top/bottom (matches scientific figure conventions)
            orient_pen = 0.0 if cand_side in ("left", "right") else 0.12
            cost = bscore * 2.0 + norm_dist * 0.65 + orient_pen
            if explicit_side == cand_side:
                cost -= 5.0
            scored.append((cost, cand_side))
        scored.sort(key=lambda pair: (pair[0], pair[1]))
        if not scored:
            # Ultimate fallback: pick side with most canvas space
            scored = [(0.0, "right" if W - tx >= tx else "left")]
        side_choices[oid] = scored
        assigned_side[oid] = scored[0][1]

    # Balance side capacity so no side overflows canvas height/width
    for _ in range(len(auto_callouts) * 2):
        buckets: Dict[str, List[Dict[str, Any]]] = {"left": [], "right": [], "top": [], "bottom": []}
        for it in auto_callouts:
            buckets[assigned_side[it["id"]]].append(it)
        rebalanced = False
        for side, items in buckets.items():
            if len(items) <= 1:
                continue
            if side in ("left", "right"):
                needed = sum(metrics_by_id[it["id"]][3] for it in items) + (len(items) - 1) * 0.6
                cap = H - 2.0 * _EDGE_PAD_MM
            else:
                needed = sum(metrics_by_id[it["id"]][0] for it in items) + (len(items) - 1) * 1.0
                cap = W - 2.0 * _EDGE_PAD_MM
            if needed > cap:
                # Move the item with smallest penalty delta to its next best side
                best_move = None
                for it in items:
                    oid = it["id"]
                    alts = [(c, s) for c, s in side_choices[oid] if s != side]
                    if not alts:
                        continue
                    cur_cost = next((c for c, s in side_choices[oid] if s == side), 0.0)
                    delta = alts[0][0] - cur_cost
                    if best_move is None or delta < best_move[0]:
                        best_move = (delta, oid, alts[0][1])
                if best_move is not None:
                    assigned_side[best_move[1]] = best_move[2]
                    rebalanced = True
                    break
        if not rebalanced:
            break

    def _run_all_sides() -> None:
        buckets: Dict[str, List[Dict[str, Any]]] = {"left": [], "right": [], "top": [], "bottom": []}
        for it in auto_callouts:
            buckets[assigned_side[it["id"]]].append(it)
        for side in ("right", "left", "top", "bottom"):
            _place_side_group(side, buckets[side], font, W, H, rects, busy, cjk_font=eff_cjk)

    _run_all_sides()

    # Cross-side crossing resolution: if two callouts on DIFFERENT sides cross, migrate one to the shared/next clean side
    id_map = {it["id"]: it for it in auto_callouts}
    for _ in range(len(auto_callouts) * 3):
        segs_by_id = {it["id"]: _callout_geometry(it, font, {}, cjk_font=eff_cjk)[0] for it in auto_callouts}
        crossing_pair = None
        ids_list = [it["id"] for it in auto_callouts]
        for i in range(len(ids_list)):
            a = ids_list[i]
            for j in range(i + 1, len(ids_list)):
                b = ids_list[j]
                if any(segments_intersect(sa, sb) for sa in segs_by_id[a] for sb in segs_by_id[b]):
                    crossing_pair = (a, b)
                    break
            if crossing_pair:
                break
        if crossing_pair is None:
            break
        a, b = crossing_pair
        sa, sb = assigned_side[a], assigned_side[b]
        if sa != sb:
            # Prefer moving b to a's side if feasible, else a to b's side, else next alternative
            a_sides = {s for _, s in side_choices[a]}
            b_sides = {s for _, s in side_choices[b]}
            if sa in b_sides:
                assigned_side[b] = sa
            elif sb in a_sides:
                assigned_side[a] = sb
            else:
                alts = [s for _, s in side_choices[b] if s != sb]
                if alts:
                    assigned_side[b] = alts[0]
                else:
                    break
            _run_all_sides()
        else:
            break


def _solve_auto_text(
    item: Dict[str, Any],
    font: str,
    W: float,
    H: float,
    occupied_boxes: Sequence[BBox],
    leader_segs: Sequence[Segment],
    busy: _BusynessField,
    cjk_font: Optional[str] = None,
) -> None:
    """Place a `pos: 'auto'` text overlay at the cleanest conflict-free canvas position."""
    l_off, t_off, r_off, b_off = _text_anchor_extents(item, font, cjk_font=cjk_font)
    x_min = _EDGE_PAD_MM - l_off
    x_max = W - _EDGE_PAD_MM - r_off
    y_min = _EDGE_PAD_MM - t_off
    y_max = H - _EDGE_PAD_MM - b_off
    if x_min > x_max:
        x_min = x_max = W * 0.5
    if y_min > y_max:
        y_min = y_max = H * 0.5

    xs = [x_min + (x_max - x_min) * (i / 12.0) for i in range(13)]
    ys = [y_min + (y_max - y_min) * (j / 8.0) for j in range(9)]

    best_cost = float("inf")
    best_pt = (x_min, y_min)
    for cy in ys:
        for cx in xs:
            bb = (cx + l_off, cy + t_off, cx + r_off, cy + b_off)
            if outside_canvas(bb, W, H):
                continue
            ov_hits = sum(1 for ob in occupied_boxes if boxes_overlap(bb, ob, pad=_TEXT_GAP_MM))
            seg_hits = sum(1 for seg in leader_segs if segment_intersects_bbox(seg, bb))
            bscore = busy.box_score(bb)
            tie = 0.02 * (cy / max(H, 1.0)) + 0.01 * (cx / max(W, 1.0))
            cost = ov_hits * 10000.0 + seg_hits * 5000.0 + bscore + tie
            if cost < best_cost:
                best_cost = cost
                best_pt = (cx, cy)

    _apply_pos_update(item, best_pt[0], best_pt[1])


def _clamp_overlay_to_canvas(
    item: Dict[str, Any],
    font: str,
    W: float,
    H: float,
    rects: Dict[str, Any],
    cjk_font: Optional[str] = None,
) -> bool:
    """Clamp a movable overlay back inside canvas bounds. Returns True if modified."""
    kind = item["type"]
    before = _snapshot_overlay(item)

    if kind == "text":
        l_off, t_off, r_off, b_off = _text_anchor_extents(item, font, cjk_font=cjk_font)
        x_min, x_max = _EDGE_PAD_MM - l_off, W - _EDGE_PAD_MM - r_off
        y_min, y_max = _EDGE_PAD_MM - t_off, H - _EDGE_PAD_MM - b_off
        nx = W * 0.5 if x_min > x_max else min(max(float(item["x_mm"]), x_min), x_max)
        ny = H * 0.5 if y_min > y_max else min(max(float(item["y_mm"]), y_min), y_max)
        _apply_pos_update(item, nx, ny)
    elif kind == "elbow_callout":
        tx, ty = float(item["x_mm"]), float(item["y_mm"])
        u, v = float(item["x2_mm"]), float(item["y2_mm"])
        pt = float(item.get("font_size_pt", 9.0))
        tw, above, below, _ = _callout_text_metrics(item, font, cjk_font=cjk_font)
        side = resolve_callout_side(item)

        # Flip side if current side cannot physically fit
        if side == "right" and W - _EDGE_PAD_MM - 1.0 - tw < _EDGE_PAD_MM:
            side = "left"
        elif side == "left" and _EDGE_PAD_MM + 1.0 + tw > W - _EDGE_PAD_MM:
            side = "right"

        if side == "right":
            u = min(max(u, _EDGE_PAD_MM), max(_EDGE_PAD_MM, W - _EDGE_PAD_MM - 1.0 - tw))
            v = min(max(v, _EDGE_PAD_MM + above), max(_EDGE_PAD_MM + above, H - _EDGE_PAD_MM - below))
        elif side == "left":
            u = max(min(u, W - _EDGE_PAD_MM), min(W - _EDGE_PAD_MM, _EDGE_PAD_MM + 1.0 + tw))
            v = min(max(v, _EDGE_PAD_MM + above), max(_EDGE_PAD_MM + above, H - _EDGE_PAD_MM - below))
        elif side == "top":
            v_off = pt * 0.24 + 1.0
            u = min(max(u, _EDGE_PAD_MM + tw * 0.5), max(_EDGE_PAD_MM + tw * 0.5, W - _EDGE_PAD_MM - tw * 0.5))
            v = min(max(v, _EDGE_PAD_MM + v_off + above), H - _EDGE_PAD_MM)
        else:
            v_off = pt * 0.24 + 1.0
            u = min(max(u, _EDGE_PAD_MM + tw * 0.5), max(_EDGE_PAD_MM + tw * 0.5, W - _EDGE_PAD_MM - tw * 0.5))
            v = max(min(v, H - _EDGE_PAD_MM - v_off - below), _EDGE_PAD_MM)

        elbow = item.get("elbow_mm")
        if elbow is not None:
            ex = min(max(float(elbow[0]), _EDGE_PAD_MM), W - _EDGE_PAD_MM)
            ey = min(max(float(elbow[1]), _EDGE_PAD_MM), H - _EDGE_PAD_MM)
            _apply_callout_update(item, u, v, side, elbow=(ex, ey))
        else:
            _apply_callout_update(item, u, v, side)
    elif kind in ("box", "colorbar", "legend"):
        try:
            parts = list(_parts(resolve_mark(item, rects) if rects else item, font, rects, cjk_font=cjk_font))
        except Exception:
            parts = [item]
        boxes = []
        for p in parts:
            if p.get("text") or p.get("label"):
                boxes.append(mark_bounds(p, font, cjk_font=cjk_font))
            elif p["type"] == "box":
                boxes.append((p["x_mm"], p["y_mm"], p["x_mm"] + p["w_mm"], p["y_mm"] + p["h_mm"]))
        if boxes:
            xmin = min(b[0] for b in boxes)
            ymin = min(b[1] for b in boxes)
            xmax = max(b[2] for b in boxes)
            ymax = max(b[3] for b in boxes)
            dx = 0.0
            dy = 0.0
            if xmin < _EDGE_PAD_MM:
                dx = _EDGE_PAD_MM - xmin
            elif xmax > W - _EDGE_PAD_MM:
                dx = (W - _EDGE_PAD_MM) - xmax
            if ymin < _EDGE_PAD_MM:
                dy = _EDGE_PAD_MM - ymin
            elif ymax > H - _EDGE_PAD_MM:
                dy = (H - _EDGE_PAD_MM) - ymax
            if abs(dx) > 1e-4 or abs(dy) > 1e-4:
                _apply_pos_update(item, float(item["x_mm"]) + dx, float(item["y_mm"]) + dy)
    elif kind == "scale_bar":
        bb = mark_bounds(item, font, cjk_font=cjk_font) if item.get("label") else (item["x_mm"], item["y_mm"], item["x2_mm"], item["y_mm"])
        xmin = min(bb[0], float(item["x_mm"]))
        xmax = max(bb[2], float(item["x2_mm"]))
        ymin = min(bb[1], float(item["y_mm"]))
        ymax = max(bb[3], float(item["y_mm"]))
        dx = (_EDGE_PAD_MM - xmin) if xmin < _EDGE_PAD_MM else ((W - _EDGE_PAD_MM - xmax) if xmax > W - _EDGE_PAD_MM else 0.0)
        dy = (_EDGE_PAD_MM - ymin) if ymin < _EDGE_PAD_MM else ((H - _EDGE_PAD_MM - ymax) if ymax > H - _EDGE_PAD_MM else 0.0)
        if abs(dx) > 1e-4 or abs(dy) > 1e-4:
            _apply_pos_update(item, float(item["x_mm"]) + dx, float(item["y_mm"]) + dy)

    return _snapshot_overlay(item) != before


def _best_local_escape_text(
    item: Dict[str, Any],
    other_boxes: Sequence[BBox],
    leader_segs: Sequence[Segment],
    font: str,
    W: float,
    H: float,
    busy: _BusynessField,
    cjk_font: Optional[str] = None,
) -> Tuple[float, float]:
    """Find minimal-displacement conflict-free position for a movable text overlay."""
    ox, oy = float(item["x_mm"]), float(item["y_mm"])
    l_off, t_off, r_off, b_off = _text_anchor_extents(item, font, cjk_font=cjk_font)
    x_min, x_max = _EDGE_PAD_MM - l_off, W - _EDGE_PAD_MM - r_off
    y_min, y_max = _EDGE_PAD_MM - t_off, H - _EDGE_PAD_MM - b_off
    if x_min > x_max:
        x_min = x_max = W * 0.5
    if y_min > y_max:
        y_min = y_max = H * 0.5

    candidates: List[Tuple[float, float]] = []
    cur_bb = (ox + l_off, oy + t_off, ox + r_off, oy + b_off)

    # Exact 4-direction minimal clearances around every overlapping box
    for ob in other_boxes:
        if boxes_overlap(cur_bb, ob, pad=_TEXT_GAP_MM):
            candidates.append((ox, ob[1] - _TEXT_GAP_MM - b_off))  # push up
            candidates.append((ox, ob[3] + _TEXT_GAP_MM - t_off))  # push down
            candidates.append((ob[0] - _TEXT_GAP_MM - r_off, oy))  # push left
            candidates.append((ob[2] + _TEXT_GAP_MM - l_off, oy))  # push right

    # Expanding local ring search around original position
    for radius in (3.0, 6.0, 10.0, 15.0, 22.0, 32.0):
        for ang_deg in (90, 270, 0, 180, 45, 135, 225, 315):
            rad = math.radians(ang_deg)
            candidates.append((ox + radius * math.cos(rad), oy + radius * math.sin(rad)))

    # Global fallback grid
    for gi in range(7):
        for gj in range(5):
            candidates.append((x_min + (x_max - x_min) * (gi / 6.0), y_min + (y_max - y_min) * (gj / 4.0)))

    best_cost = float("inf")
    best_pt = (min(max(ox, x_min), x_max), min(max(oy, y_min), y_max))
    for cx, cy in candidates:
        cx = min(max(cx, x_min), x_max)
        cy = min(max(cy, y_min), y_max)
        bb = (cx + l_off, cy + t_off, cx + r_off, cy + b_off)
        if outside_canvas(bb, W, H):
            continue
        ov_hits = sum(1 for ob in other_boxes if boxes_overlap(bb, ob, pad=0.45))
        seg_hits = sum(1 for seg in leader_segs if segment_intersects_bbox(seg, bb))
        disp = math.hypot(cx - ox, cy - oy)
        bscore = busy.box_score(bb)
        cost = ov_hits * 10000.0 + seg_hits * 5000.0 + disp * 1.5 + bscore * 1.0
        if cost < best_cost:
            best_cost = cost
            best_pt = (cx, cy)
    return best_pt


def _best_local_escape_callout(
    item: Dict[str, Any],
    other_boxes: Sequence[BBox],
    other_leaders: Sequence[Segment],
    font: str,
    W: float,
    H: float,
    busy: _BusynessField,
    cjk_font: Optional[str] = None,
) -> Tuple[float, float, str, Optional[Tuple[float, float]]]:
    """Find minimal-displacement conflict-free (u, v, side, elbow) for a movable elbow_callout."""
    tx, ty = float(item["x_mm"]), float(item["y_mm"])
    ou, ov = float(item["x2_mm"]), float(item["y2_mm"])
    oside = resolve_callout_side(item)
    pt = float(item.get("font_size_pt", 9.0))
    tw, above, below, th = _callout_text_metrics(item, font, cjk_font=cjk_font)
    v_off = pt * 0.24 + 1.0

    # Generate candidate (u, v, side, elbow)
    candidates: List[Tuple[float, float, str, Optional[Tuple[float, float]]]] = []

    def _add_side_candidates(side: str, base_u: float, base_v: float) -> None:
        if side == "right":
            u_lo, u_hi = max(_EDGE_PAD_MM, tx + 2.0), W - _EDGE_PAD_MM - 1.0 - tw
            v_lo, v_hi = _EDGE_PAD_MM + above, H - _EDGE_PAD_MM - below
            if u_lo > u_hi or v_lo > v_hi:
                return
            u_cands = [min(max(base_u, u_lo), u_hi), u_hi]
            v_cands = [min(max(base_v + d, v_lo), v_hi) for d in (0.0, -5.0, 5.0, -10.0, 10.0, -16.0, 16.0, -24.0, 24.0)]
            for uc in u_cands:
                for vc in v_cands:
                    kx = max(tx + 0.5, uc - min(3.0, max(0.6, (uc - tx) * 0.35)))
                    candidates.append((uc, vc, side, (kx, vc)))
        elif side == "left":
            u_lo, u_hi = _EDGE_PAD_MM + 1.0 + tw, min(W - _EDGE_PAD_MM, tx - 2.0)
            v_lo, v_hi = _EDGE_PAD_MM + above, H - _EDGE_PAD_MM - below
            if u_lo > u_hi or v_lo > v_hi:
                return
            u_cands = [min(max(base_u, u_lo), u_hi), u_lo]
            v_cands = [min(max(base_v + d, v_lo), v_hi) for d in (0.0, -5.0, 5.0, -10.0, 10.0, -16.0, 16.0, -24.0, 24.0)]
            for uc in u_cands:
                for vc in v_cands:
                    kx = min(tx - 0.5, uc + min(3.0, max(0.6, (tx - uc) * 0.35)))
                    candidates.append((uc, vc, side, (kx, vc)))
        elif side == "top":
            u_lo, u_hi = _EDGE_PAD_MM + tw * 0.5, W - _EDGE_PAD_MM - tw * 0.5
            v_lo, v_hi = _EDGE_PAD_MM + v_off + above, min(H - _EDGE_PAD_MM, ty - 2.0)
            if u_lo > u_hi or v_lo > v_hi:
                return
            v_cands = [min(max(base_v, v_lo), v_hi), v_lo]
            u_cands = [min(max(base_u + d, u_lo), u_hi) for d in (0.0, -10.0, 10.0, -20.0, 20.0, -32.0, 32.0)]
            for vc in v_cands:
                for uc in u_cands:
                    ky = min(ty - 0.5, vc + min(2.5, max(0.5, (ty - vc) * 0.35)))
                    candidates.append((uc, vc, side, (uc, ky)))
        else:
            u_lo, u_hi = _EDGE_PAD_MM + tw * 0.5, W - _EDGE_PAD_MM - tw * 0.5
            v_lo, v_hi = max(_EDGE_PAD_MM, ty + 2.0), H - _EDGE_PAD_MM - v_off - below
            if u_lo > u_hi or v_lo > v_hi:
                return
            v_cands = [min(max(base_v, v_lo), v_hi), v_hi]
            u_cands = [min(max(base_u + d, u_lo), u_hi) for d in (0.0, -10.0, 10.0, -20.0, 20.0, -32.0, 32.0)]
            for vc in v_cands:
                for uc in u_cands:
                    ky = max(ty + 0.5, vc - min(2.5, max(0.5, (vc - ty) * 0.35)))
                    candidates.append((uc, vc, side, (uc, ky)))

    _add_side_candidates(oside, ou, ov)
    for alt_side in ("right", "left", "top", "bottom"):
        if alt_side != oside:
            _add_side_candidates(alt_side, tx + (12.0 if alt_side == "right" else (-12.0 if alt_side == "left" else 0.0)),
                                 ty + (10.0 if alt_side == "bottom" else (-10.0 if alt_side == "top" else 0.0)))

    best_cost = float("inf")
    best_res: Tuple[float, float, str, Optional[Tuple[float, float]]] = (ou, ov, oside, tuple(item["elbow_mm"]) if "elbow_mm" in item else None)

    for uc, vc, sc, ec in candidates:
        probe = dict(item, x2_mm=uc, y2_mm=vc, side=sc)
        probe.pop("bindings", None)
        if ec is not None:
            probe["elbow_mm"] = [ec[0], ec[1]]
        else:
            probe.pop("elbow_mm", None)
        segs, tbb, start = _callout_geometry(probe, font, {}, cjk_font=cjk_font)
        if (
            outside_canvas(tbb, W, H)
            or start[0] < 0.0
            or start[0] > W
            or start[1] < 0.0
            or start[1] > H
        ):
            continue
        ov_hits = sum(1 for ob in other_boxes if boxes_overlap(tbb, ob, pad=0.45))
        cross_hits = sum(1 for ls in segs for os_ in other_leaders if segments_intersect(ls, os_))
        lt_hits = sum(1 for ls in segs for ob in other_boxes if segment_intersects_bbox(ls, ob))
        own_lt = sum(1 for ls in segs if segment_intersects_bbox(ls, tbb))
        disp = math.hypot(uc - ou, vc - ov)
        side_pen = 0.0 if sc == oside else 6.0
        bscore = busy.box_score(tbb)
        cost = (
            ov_hits * 10000.0
            + cross_hits * 10000.0
            + (lt_hits + own_lt) * 6000.0
            + disp * 1.2
            + side_pen
            + bscore * 1.0
        )
        if cost < best_cost:
            best_cost = cost
            best_res = (uc, vc, sc, ec)
    return best_res


def solve_canvas_overlays(
    ir: Dict[str, Any],
    base: Path,
    *,
    auto_ids: Optional[Set[str]] = None,
    locked_ids: Optional[Set[str]] = None,
    autofix: bool = False,
    journal: str = "nature_double",
) -> Dict[str, Any]:
    """Deterministically place `auto` overlays and optionally autofix overlaps, crossings, bounds, and small fonts."""
    auto_set: Set[str] = set(auto_ids or ())
    locked_set: Set[str] = set(locked_ids or ())
    overlays: List[Dict[str, Any]] = ir.get("layout", {}).get("overlays", [])
    if not overlays:
        return {"moved": [], "resized": [], "remaining_violations": [], "solved_count": 0}

    W = float(ir["meta"]["canvas_mm"]["width"])
    H = float(ir["meta"]["canvas_mm"]["height"])
    font = ir["meta"].get("font_family", "Arial")

    try:
        journal_min = float(resolve_journal_preset(journal).get("min_font_pt", 6.0))
    except ValueError:
        journal_min = float(JOURNAL_PRESETS.get(journal, {}).get("min_font_pt", 6.0))
    ir_hard_min = float(ir.get("constraints", {}).get("hard", {}).get("min_font_pt", 0.0) or 0.0)
    min_font_pt = max(journal_min, ir_hard_min) if ir_hard_min > 0 else journal_min

    with _figure_cjk_context(ir.get("meta")) as fig_cjk:
        rects = _safe_layer_rects(ir, base)
        busy = _BusynessField(ir, base, rects)

        # Track initial states and move reasons
        initial_snaps: Dict[str, Dict[str, Any]] = {ov["id"]: _snapshot_overlay(ov) for ov in overlays}
        move_reasons: Dict[str, str] = {}
        resized: List[Dict[str, Any]] = []

        # Step 1: Font floor enforcement (when autofix=True)
        if autofix:
            for ov in overlays:
                oid = ov["id"]
                has_text = ov["type"] in ("text", "elbow_callout", "legend", "colorbar") or bool(ov.get("text") or ov.get("label"))
                if not has_text:
                    continue
                cur_pt = float(ov.get("font_size_pt", 9.0))
                if cur_pt < min_font_pt - 1e-6 and oid not in locked_set:
                    ov["font_size_pt"] = round(min_font_pt, 2)
                    resized.append(
                        {
                            "id": oid,
                            "reason": "min_font_pt",
                            "before": {"font_size_pt": cur_pt},
                            "after": {"font_size_pt": ov["font_size_pt"]},
                        }
                    )

        # Step 2: Solve `auto` elbow_callouts first, then `auto` text overlays
        auto_callouts = [ov for ov in overlays if ov["id"] in auto_set and ov["id"] not in locked_set and ov["type"] == "elbow_callout"]
        auto_texts = [ov for ov in overlays if ov["id"] in auto_set and ov["id"] not in locked_set and ov["type"] == "text"]

        if auto_callouts:
            _solve_auto_callouts(ir, auto_callouts, font, rects, busy, cjk_font=fig_cjk)
            for ov in auto_callouts:
                move_reasons[ov["id"]] = "auto_callout"

        if auto_texts:
            # Collect all currently placed boxes & leaders (excluding still-unplaced auto_texts)
            pending_text_ids = {ov["id"] for ov in auto_texts}
            for ov in auto_texts:
                tb_all, ls_all, _, _ = _collect_overlay_state(ir, rects, font, cjk_font=fig_cjk)
                occ_boxes = [bb for pid, _pname, bb in tb_all if pid != ov["id"] and pid not in pending_text_ids]
                occ_segs = [seg for pid, seg in ls_all if pid != ov["id"]]
                _solve_auto_text(ov, font, W, H, occ_boxes, occ_segs, busy, cjk_font=fig_cjk)
                pending_text_ids.discard(ov["id"])
                move_reasons[ov["id"]] = "auto_text"

        # Step 3: Autofix relaxation loop (also polishes any remaining conflicts on auto overlays when auto_set non-empty)
        ov_by_id = {ov["id"]: ov for ov in overlays}

        def _can_move(oid: str) -> bool:
            if oid in locked_set:
                return False
            if autofix:
                return True
            return oid in auto_set

        max_iters = 25 if autofix else (10 if auto_set else 0)
        for _iteration in range(max_iters):
            viol = _inspect_violations(ir, rects, font, min_font_pt, cjk_font=fig_cjk)
            if not (viol["oob_ids"] or viol["text_overlaps"] or viol["leader_crossings"] or viol["leader_text_hits"]):
                break

            changed_this_iter = False

            # 3a. Clamp out-of-canvas movable overlays
            for oid in sorted(viol["oob_ids"]):
                if not _can_move(oid) or oid not in ov_by_id:
                    continue
                if _clamp_overlay_to_canvas(ov_by_id[oid], font, W, H, rects, cjk_font=fig_cjk):
                    move_reasons.setdefault(oid, "out_of_canvas")
                    changed_this_iter = True

            # 3b. Uncross crossing callout leaders
            if viol["leader_crossings"]:
                # First try swapping ends for movable pairs sharing a side
                for a_id, b_id in viol["leader_crossings"]:
                    oa, ob = ov_by_id.get(a_id), ov_by_id.get(b_id)
                    if not oa or not ob or oa["type"] != "elbow_callout" or ob["type"] != "elbow_callout":
                        continue
                    if _can_move(a_id) and _can_move(b_id):
                        # Try swapping (x2, y2, side) directly first if it reduces crossings
                        sa = oa.get("side", "right" if oa["x2_mm"] >= oa["x_mm"] else "left")
                        sb = ob.get("side", "right" if ob["x2_mm"] >= ob["x_mm"] else "left")
                        ua, va = float(oa["x2_mm"]), float(oa["y2_mm"])
                        ub, vb = float(ob["x2_mm"]), float(ob["y2_mm"])
                        if sa == sb:
                            # Swap ends in place (minimal displacement preserving rail topology) with clean shared corridor
                            txa, tya = float(oa["x_mm"]), float(oa["y_mm"])
                            txb, tyb = float(ob["x_mm"]), float(ob["y_mm"])
                            if sa == "right":
                                min_u = min(ua, ub)
                                max_tx = max(txa, txb)
                                stub = min(2.5, max(0.5, (min_u - max_tx) * 0.3)) if min_u > max_tx + 0.6 else 0.0
                                kx = max(0.2, min(W - 0.2, min_u - stub))
                                ea, eb = (kx, vb), (kx, va)
                            elif sa == "left":
                                max_u = max(ua, ub)
                                min_tx = min(txa, txb)
                                stub = min(2.5, max(0.5, (min_tx - max_u) * 0.3)) if min_tx > max_u + 0.6 else 0.0
                                kx = max(0.2, min(W - 0.2, max_u + stub))
                                ea, eb = (kx, vb), (kx, va)
                            elif sa == "top":
                                max_v = max(va, vb)
                                min_ty = min(tya, tyb)
                                stub = min(2.0, max(0.4, (min_ty - max_v) * 0.3)) if min_ty > max_v + 0.5 else 0.0
                                ky = max(0.2, min(H - 0.2, max_v + stub))
                                ea, eb = (ub, ky), (ua, ky)
                            else:
                                min_v = min(va, vb)
                                max_ty = max(tya, tyb)
                                stub = min(2.0, max(0.4, (min_v - max_ty) * 0.3)) if min_v > max_ty + 0.5 else 0.0
                                ky = max(0.2, min(H - 0.2, min_v - stub))
                                ea, eb = (ub, ky), (ua, ky)

                            prev_a, prev_b = copy.deepcopy(oa), copy.deepcopy(ob)
                            _apply_callout_update(oa, ub, vb, sb, elbow=ea)
                            _apply_callout_update(ob, ua, va, sa, elbow=eb)
                            sa_segs = _callout_geometry(oa, font, {}, cjk_font=fig_cjk)[0]
                            sb_segs = _callout_geometry(ob, font, {}, cjk_font=fig_cjk)[0]
                            if not any(segments_intersect(s1, s2) for s1 in sa_segs for s2 in sb_segs):
                                move_reasons.setdefault(a_id, "leader_crossing")
                                move_reasons.setdefault(b_id, "leader_crossing")
                                changed_this_iter = True
                                break
                            # Revert and fall through to escape search if swap did not uncross
                            oa.clear()
                            oa.update(prev_a)
                            ob.clear()
                            ob.update(prev_b)
                    # Otherwise relocate whichever one is movable
                    mover = b_id if _can_move(b_id) else (a_id if _can_move(a_id) else None)
                    if mover is not None:
                        tb_all, ls_all, _, _ = _collect_overlay_state(ir, rects, font, cjk_font=fig_cjk)
                        other_boxes = [bb for pid, _, bb in tb_all if pid != mover]
                        other_leaders = [seg for pid, seg in ls_all if pid != mover]
                        nu, nv, ns, ne = _best_local_escape_callout(
                            ov_by_id[mover], other_boxes, other_leaders, font, W, H, busy, cjk_font=fig_cjk
                        )
                        _apply_callout_update(ov_by_id[mover], nu, nv, ns, ne)
                        move_reasons.setdefault(mover, "leader_crossing")
                        changed_this_iter = True
                        break

            if changed_this_iter:
                continue

            # 3c. Resolve text-text overlaps
            if viol["text_overlaps"]:
                for a_id, b_id in viol["text_overlaps"]:
                    can_a = _can_move(a_id) and a_id in ov_by_id
                    can_b = _can_move(b_id) and b_id in ov_by_id
                    if not can_a and not can_b:
                        continue
                    # Pick mover: prefer unlocked; if both unlocked, prefer auto_set, else move b_id
                    if can_a and not can_b:
                        mover = a_id
                    elif can_b and not can_a:
                        mover = b_id
                    elif a_id in auto_set and b_id not in auto_set:
                        mover = a_id
                    else:
                        mover = b_id

                    ov = ov_by_id[mover]
                    tb_all, ls_all, _, _ = _collect_overlay_state(ir, rects, font, cjk_font=fig_cjk)
                    other_boxes = [bb for pid, _, bb in tb_all if pid != mover]
                    other_leaders = [seg for pid, seg in ls_all if pid != mover]
                    before = _snapshot_overlay(ov)

                    if ov["type"] == "text":
                        nx, ny = _best_local_escape_text(
                            ov, other_boxes, other_leaders, font, W, H, busy, cjk_font=fig_cjk
                        )
                        _apply_pos_update(ov, nx, ny)
                    elif ov["type"] == "elbow_callout":
                        nu, nv, ns, ne = _best_local_escape_callout(
                            ov, other_boxes, other_leaders, font, W, H, busy, cjk_font=fig_cjk
                        )
                        _apply_callout_update(ov, nu, nv, ns, ne)
                    elif ov["type"] in ("legend", "colorbar", "box", "scale_bar"):
                        # Nudge vertically or horizontally by minimal clearance
                        own_bbs = [bb for pid, _, bb in tb_all if pid == mover]
                        if own_bbs:
                            my_bb = (
                                min(b[0] for b in own_bbs),
                                min(b[1] for b in own_bbs),
                                max(b[2] for b in own_bbs),
                                max(b[3] for b in own_bbs),
                            )
                            for ob in other_boxes:
                                if boxes_overlap(my_bb, ob, pad=0.45):
                                    dy_down = ob[3] + _TEXT_GAP_MM - my_bb[1]
                                    dy_up = ob[1] - _TEXT_GAP_MM - my_bb[3]
                                    dy = dy_down if abs(dy_down) <= abs(dy_up) else dy_up
                                    _apply_pos_update(ov, float(ov["x_mm"]), float(ov["y_mm"]) + dy)
                                    _clamp_overlay_to_canvas(ov, font, W, H, rects, cjk_font=fig_cjk)
                                    break

                    if _snapshot_overlay(ov) != before:
                        move_reasons.setdefault(mover, "overlap_avoidance")
                        changed_this_iter = True
                        break

            if changed_this_iter:
                continue

            # 3d. Resolve leader-text intersections
            if viol["leader_text_hits"]:
                for l_id, t_id in viol["leader_text_hits"]:
                    tb_all, ls_all, _, _ = _collect_overlay_state(ir, rects, font, cjk_font=fig_cjk)
                    if _can_move(t_id) and t_id in ov_by_id and ov_by_id[t_id]["type"] == "text":
                        ov = ov_by_id[t_id]
                        before = _snapshot_overlay(ov)
                        other_boxes = [bb for pid, _, bb in tb_all if pid != t_id]
                        other_leaders = [seg for pid, seg in ls_all if pid != t_id]
                        nx, ny = _best_local_escape_text(
                            ov, other_boxes, other_leaders, font, W, H, busy, cjk_font=fig_cjk
                        )
                        _apply_pos_update(ov, nx, ny)
                        if _snapshot_overlay(ov) != before:
                            move_reasons.setdefault(t_id, "leader_text_intersection")
                            changed_this_iter = True
                            break
                    if _can_move(l_id) and l_id in ov_by_id and ov_by_id[l_id]["type"] == "elbow_callout":
                        ov = ov_by_id[l_id]
                        before = _snapshot_overlay(ov)
                        other_boxes = [bb for pid, _, bb in tb_all if pid != l_id]
                        other_leaders = [seg for pid, seg in ls_all if pid != l_id]
                        nu, nv, ns, ne = _best_local_escape_callout(
                            ov, other_boxes, other_leaders, font, W, H, busy, cjk_font=fig_cjk
                        )
                        _apply_callout_update(ov, nu, nv, ns, ne)
                        if _snapshot_overlay(ov) != before:
                            move_reasons.setdefault(l_id, "leader_text_intersection")
                            changed_this_iter = True
                            break

            if not changed_this_iter:
                break

        # Build final diff report
        moved: List[Dict[str, Any]] = []
        for ov in overlays:
            oid = ov["id"]
            before_snap = initial_snaps[oid]
            after_snap = _snapshot_overlay(ov)
            # Check whether geometric coords/side changed (ignore font_size_pt-only changes tracked in resized)
            geom_keys = ("x_mm", "y_mm", "x2_mm", "y2_mm", "elbow_mm", "side")
            geom_changed = any(before_snap.get(k) != after_snap.get(k) for k in geom_keys)
            if geom_changed or oid in auto_set:
                if oid in auto_set:
                    before_rec: Dict[str, Any] = (
                        {"end": "auto"} if ov["type"] == "elbow_callout" else {"pos": "auto"}
                    )
                else:
                    before_rec = {k: before_snap[k] for k in geom_keys if k in before_snap}
                after_rec = {k: after_snap[k] for k in geom_keys if k in after_snap}
                moved.append(
                    {
                        "id": oid,
                        "reason": move_reasons.get(oid, "auto_callout" if ov["type"] == "elbow_callout" else "overlap_avoidance"),
                        "before": before_rec,
                        "after": after_rec,
                    }
                )

        final_viol = _inspect_violations(ir, rects, font, min_font_pt, cjk_font=fig_cjk)
        solved_ids = {r["id"] for r in moved} | {r["id"] for r in resized}
        return {
            "moved": moved,
            "resized": resized,
            "remaining_violations": final_viol["messages"],
            "solved_count": len(solved_ids),
        }


# ---------------------------------------------------------------------------
# 8. Round-Trip YAML Coordinate Patch Helper
# ---------------------------------------------------------------------------


def _flow_pair(a: float, b: float) -> Any:
    from sci_fig import yaml_roundtrip

    return yaml_roundtrip._to_rt_value([round(float(a), 2), round(float(b), 2)])


def _coords_differ(existing: Any, target: Sequence[float], tol: float = 1e-2) -> bool:
    if not isinstance(existing, (list, tuple)) or len(existing) != len(target):
        return True
    for a, b in zip(existing, target):
        if not _is_finite_num(a) or abs(float(a) - float(b)) > tol:
            return True
    return False


def write_back_resolved_yaml(
    yaml_path: Path,
    resolved_steps: Sequence[Dict[str, Any]],
    solved_overlays: Sequence[Dict[str, Any]],
    *,
    backup: bool = True,
) -> Dict[str, Any]:
    """Patch ONLY changed coordinates/font sizes in flow.yaml while preserving comments and key order."""
    from sci_fig import yaml_roundtrip

    yaml_path = Path(yaml_path)
    raw_bytes = yaml_path.read_bytes()
    backup_path: Optional[Path] = None
    if backup:
        backup_path = yaml_path.with_suffix(yaml_path.suffix + ".bak")
        backup_path.write_bytes(raw_bytes)

    is_json = yaml_path.suffix.lower() == ".json"
    if is_json:
        doc = json.loads(raw_bytes.decode("utf-8-sig"))
    else:
        doc = yaml_roundtrip.load_yaml_rt(yaml_path)

    if not isinstance(doc, dict):
        raise ValueError(f"Expected a mapping in {yaml_path}")

    updated_steps: List[str] = []
    updated_overlays: List[str] = []

    # Patch steps
    doc_steps = doc.get("steps")
    if isinstance(doc_steps, list) and resolved_steps:
        by_id = {}
        for idx, rs in enumerate(resolved_steps):
            sid = rs.get("id", str(idx + 1))
            by_id[sid] = rs
        for idx, step in enumerate(doc_steps):
            if not isinstance(step, dict):
                continue
            sid = step.get("id", str(idx + 1))
            rs = by_id.get(sid)
            if rs is None and idx < len(resolved_steps):
                rs = resolved_steps[idx]
            if not isinstance(rs, dict):
                continue
            step_changed = False
            needs_mm = False
            for k in ("x", "y", "w", "h"):
                val = rs.get(k, rs.get(f"{k}_mm"))
                if val is None or not _is_finite_num(val):
                    continue
                new_val = round(float(val), 2)
                old_val = step.get(k)
                if old_val is None or not _is_finite_num(old_val) or abs(float(old_val) - new_val) > 1e-2:
                    step[k] = new_val
                    step_changed = True
                if new_val <= 1.0:
                    needs_mm = True
            if step_changed:
                if needs_mm or step.get("unit") == "relative":
                    step["unit"] = "mm"
                updated_steps.append(str(sid))

    # Patch overlays
    doc_overlays = doc.get("overlays")
    if isinstance(doc_overlays, list) and solved_overlays:
        ov_by_id: Dict[str, Dict[str, Any]] = {}
        for idx, sov in enumerate(solved_overlays):
            if not isinstance(sov, dict):
                continue
            oid = sov.get("id")
            if isinstance(oid, str):
                ov_by_id[oid] = sov

        for idx, ov in enumerate(doc_overlays):
            if not isinstance(ov, dict):
                continue
            oid = ov.get("id", f"canvas_{idx}")
            sov = ov_by_id.get(oid)
            if sov is None:
                continue
            # Support both full IR overlay dicts and solver report {"id", "after": {...}} dicts
            src = sov["after"] if ("after" in sov and isinstance(sov["after"], dict)) else sov
            kind = ov.get("type", ov.get("kind", sov.get("type")))
            ov_changed = False
            needs_mm = False
            updated_keys: Set[str] = set()

            if kind == "elbow_callout":
                if "x2_mm" in src and "y2_mm" in src:
                    target_end = (round(float(src["x2_mm"]), 2), round(float(src["y2_mm"]), 2))
                    if ov.get("end") == "auto" or _coords_differ(ov.get("end"), target_end):
                        ov["end"] = list(target_end) if is_json else _flow_pair(*target_end)
                        ov_changed = True
                        updated_keys.add("end")
                        if target_end[0] <= 1.0 or target_end[1] <= 1.0:
                            needs_mm = True
                if "side" in src and ov.get("side") != src["side"]:
                    ov["side"] = src["side"]
                    ov_changed = True
                    updated_keys.add("side")
                if "elbow_mm" in src and isinstance(src["elbow_mm"], (list, tuple)) and len(src["elbow_mm"]) == 2:
                    target_elbow = (round(float(src["elbow_mm"][0]), 2), round(float(src["elbow_mm"][1]), 2))
                    if _coords_differ(ov.get("elbow"), target_elbow):
                        ov["elbow"] = list(target_elbow) if is_json else _flow_pair(*target_elbow)
                        ov_changed = True
                        updated_keys.add("elbow")
                        if target_elbow[0] <= 1.0 or target_elbow[1] <= 1.0:
                            needs_mm = True
            elif kind in ("arrow", "divider"):
                if "x_mm" in src and "y_mm" in src and not isinstance(ov.get("from"), dict):
                    target_from = (round(float(src["x_mm"]), 2), round(float(src["y_mm"]), 2))
                    if _coords_differ(ov.get("from"), target_from):
                        ov["from"] = list(target_from) if is_json else _flow_pair(*target_from)
                        ov.pop("x1", None)
                        ov.pop("y1", None)
                        ov_changed = True
                        updated_keys.add("from")
                        if target_from[0] <= 1.0 or target_from[1] <= 1.0:
                            needs_mm = True
                if "x2_mm" in src and "y2_mm" in src and not isinstance(ov.get("to"), dict):
                    target_to = (round(float(src["x2_mm"]), 2), round(float(src["y2_mm"]), 2))
                    if _coords_differ(ov.get("to"), target_to):
                        ov["to"] = list(target_to) if is_json else _flow_pair(*target_to)
                        ov.pop("x2", None)
                        ov.pop("y2", None)
                        ov_changed = True
                        updated_keys.add("to")
                        if target_to[0] <= 1.0 or target_to[1] <= 1.0:
                            needs_mm = True
            elif kind in ("text", "legend", "colorbar", "box", "ring", "scale_bar"):
                if "x_mm" in src and "y_mm" in src:
                    target_pos = (round(float(src["x_mm"]), 2), round(float(src["y_mm"]), 2))
                    if isinstance(ov.get("pos"), dict):
                        # Preserve binding; sync offset_mm if available in src bindings
                        src_bind = sov.get("bindings", {}).get("pos") if isinstance(sov.get("bindings"), dict) else None
                        if isinstance(src_bind, dict) and "offset_mm" in src_bind:
                            off = (round(float(src_bind["offset_mm"][0]), 2), round(float(src_bind["offset_mm"][1]), 2))
                            if _coords_differ(ov["pos"].get("offset_mm"), off):
                                ov["pos"]["offset_mm"] = list(off) if is_json else _flow_pair(*off)
                                ov_changed = True
                                updated_keys.add("pos")
                    elif "pos" in ov or ("x" not in ov and "y" not in ov):
                        if ov.get("pos") == "auto" or _coords_differ(ov.get("pos"), target_pos):
                            ov["pos"] = list(target_pos) if is_json else _flow_pair(*target_pos)
                            ov_changed = True
                            updated_keys.add("pos")
                            if target_pos[0] <= 1.0 or target_pos[1] <= 1.0:
                                needs_mm = True
                    else:
                        if _coords_differ([ov.get("x"), ov.get("y")], target_pos):
                            ov["x"] = target_pos[0]
                            ov["y"] = target_pos[1]
                            ov_changed = True
                            updated_keys.update({"x", "y"})
                            if target_pos[0] <= 1.0 or target_pos[1] <= 1.0:
                                needs_mm = True

            if "font_size_pt" in src and _is_finite_num(src["font_size_pt"]):
                new_pt = round(float(src["font_size_pt"]), 2)
                old_pt = ov.get("font_size_pt")
                if old_pt is not None and _is_finite_num(old_pt) and abs(float(old_pt) - new_pt) > 1e-2:
                    ov["font_size_pt"] = new_pt
                    ov_changed = True
                    updated_keys.add("font_size_pt")

            if ov_changed:
                raw_unit = ov.get("unit", ov.get("units", "auto"))
                if kind == "colorbar" and raw_unit not in ("auto", "relative", "mm"):
                    raw_unit = ov.get("units", "mm")
                if raw_unit == "relative" or (needs_mm and raw_unit != "mm"):
                    sibling_patch: Dict[str, Any] = {"unit": "mm"}
                    for k_done in updated_keys:
                        if k_done in ov:
                            sibling_patch[k_done] = ov[k_done]
                    ir_ref = {**sov, **src} if src is not sov else sov
                    yaml_roundtrip.complete_overlay_mm_patch(ov, ir_ref, sibling_patch)
                    for sk, sv in sibling_patch.items():
                        if sk in updated_keys or sk == "unit":
                            continue
                        if isinstance(sv, list) and len(sv) == 2:
                            ov[sk] = list(sv) if is_json else _flow_pair(sv[0], sv[1])
                        else:
                            ov[sk] = sv
                        if sk == "pos":
                            ov.pop("x", None)
                            ov.pop("y", None)
                        elif sk == "from":
                            ov.pop("x1", None)
                            ov.pop("y1", None)
                        elif sk == "to":
                            ov.pop("x2", None)
                            ov.pop("y2", None)
                        elif sk in ("rx", "ry"):
                            ov.pop("r", None)
                    ov["unit"] = "mm"
                    if kind != "colorbar" and "units" in ov:
                        ov.pop("units", None)
                updated_overlays.append(str(oid))

    changed = bool(updated_steps or updated_overlays)
    if changed:
        if is_json:
            yaml_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            yaml_roundtrip.dump_yaml_rt(doc, yaml_path, backup=False)

    return {
        "yaml_path": str(yaml_path),
        "backup_path": str(backup_path) if backup_path is not None else None,
        "updated_steps": updated_steps,
        "updated_overlays": updated_overlays,
        "changed": changed,
    }
