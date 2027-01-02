"""Compile independent short models into one editable Figure IR project."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

from PIL import Image

from sci_fig.anchors import (
    load_anchors_sidecar,
    resolve_anchors_path,
    sha256_bytes,
    validate_step_anchor_transform,
)
from sci_fig.asset_specs import (
    STYLE_PRESETS, allowed, asset_to_ir, choice_hint, color, load_asset_spec, load_spec_document, number, resolve_spec_path,
)
from sci_fig.backends.render_engines import resolve_quality_settings
from sci_fig.export.publication import export_figure_project
from sci_fig.history import commit_build, list_history, revert_project
from sci_fig.modeling import compile_spec, parse_change, set_fields, panel_image, png
from sci_fig.paper_style import (
    JOURNAL_2D_PALETTES, JOURNAL_STYLES, apply_paper_style_to_flow, embed_paper_style, validate_controls,
)


JOURNAL_LAYOUTS = (
    "row",
    "two_rows",
    "hero_detail_plot",
    "quad_grid",
    "triptych_wide",
    "hero_loupe_band",
    "top_flow_bottom_plot",
    "science_banner_split",
    "asymmetric_right_hero",
    "serpentine_2x2",
    "dual_3d_wide_plot",
    "continuous_process",
)

FLOW_LAYOUTS = (*JOURNAL_LAYOUTS, "free_grid", "mechanism_canvas", "free_canvas")
CANVAS_PRESETS = {
    "nature_single": (89.0, 70.0),
    "nature_double": (183.0, 105.0),
    "thesis_a4": (150.0, 95.0),
    "slide_16x9": (338.67, 190.5),
}


def resolve_canvas_preset_mm(preset: str) -> tuple[float, float]:
    """Resolve a canvas preset OR any SciFigureAtlas journal preset into `(width_mm, height_mm)` without exceeding bounds."""
    if preset in CANVAS_PRESETS:
        w, h = CANVAS_PRESETS[preset]
        return float(w), float(h)
    from sci_fig.validation.publication_audit import canonicalize_journal_preset, resolve_journal_preset

    canon = canonicalize_journal_preset(preset, allow_canvas=True)
    if canon in CANVAS_PRESETS:
        w, h = CANVAS_PRESETS[canon]
        return float(w), float(h)
    jp = resolve_journal_preset(canon)
    w_raw = float(jp.get("target_width_mm") or jp.get("max_width_mm") or jp.get("min_width_mm") or 183.0)
    max_w = jp.get("max_width_mm")
    min_w = jp.get("min_width_mm")
    w = round(w_raw, 1)
    if max_w is not None and w > float(max_w) + 1e-9:
        w = math.floor(float(max_w) * 10.0 + 1e-9) / 10.0
    if min_w is not None and w < float(min_w) - 1e-9:
        w = math.ceil(float(min_w) * 10.0 - 1e-9) / 10.0
    max_h = jp.get("max_height_mm") or jp.get("max_height_advisory_mm")
    raw_h = round(max(55.0, w * (0.78 if w < 110.0 else 0.58)), 1)
    if max_h is not None:
        h_cap = math.floor(float(max_h) * 10.0 + 1e-9) / 10.0
        h = min(raw_h, h_cap)
    else:
        h = raw_h
    return float(w), float(h)
_NUMBERING = ("step", "panel_letter", "none")
_CONNECTION_STYLES = ("auto", "solid_arrow", "dashed_arrow", "elbow_arrow", "curved_arrow", "reversible_arrow")


def load_flow_spec(path: Path) -> dict:
    flow = load_spec_document(path)
    allowed(flow, "font_family cjk_font_family canvas_preset overlays title style layout journal_style card_bg card_border steps connections zones canvas paper_style finish lighting ground_shadow lookdev_preset grid margin_mm gutter_mm auto_panel_labels")
    from sci_fig.compositor.chem_text import normalize_font_family, normalize_cjk_font_family
    if flow.get("font_family") is not None:
        flow["font_family"] = normalize_font_family(flow["font_family"])
    if flow.get("cjk_font_family") is not None:
        flow["cjk_font_family"] = normalize_cjk_font_family(flow["cjk_font_family"])
    if flow.get("canvas_preset") is not None:
        cp_raw = flow["canvas_preset"]
        if not isinstance(cp_raw, str):
            raise ValueError(f"Unsupported canvas_preset {cp_raw!r}")
        if cp_raw not in CANVAS_PRESETS:
            from sci_fig.validation.publication_audit import canonicalize_journal_preset
            try:
                flow["canvas_preset"] = canonicalize_journal_preset(cp_raw, allow_canvas=True)
            except ValueError as exc:
                raise ValueError(f"Unsupported canvas_preset {cp_raw}") from exc
    if not isinstance(flow.get("overlays", []), list):
        raise ValueError("overlays must be a list")
    layout = flow.get("layout", "row")
    journal = flow.get("journal_style", "advanced_materials")
    style = flow.get("style", "soft_3d")
    if layout not in FLOW_LAYOUTS:
        raise ValueError(f"Unsupported layout; choose from {', '.join(JOURNAL_LAYOUTS)}"
                         + choice_hint("layout", layout, FLOW_LAYOUTS))
    if journal not in JOURNAL_STYLES:
        raise ValueError(f"Unsupported journal_style; choose from {', '.join(JOURNAL_STYLES)}"
                         + choice_hint("journal_style", journal, JOURNAL_STYLES))
    if not isinstance(style, str) or style not in STYLE_PRESETS:
        raise ValueError(f"Unsupported style {style}" + choice_hint("style", style, STYLE_PRESETS))
    if "ground_shadow" in flow and type(flow["ground_shadow"]) is not bool:
        raise ValueError("ground_shadow must be boolean")
    if "lookdev_preset" in flow:
        from sci_fig.backends.lookdev import LOOKDEV_PRESETS
        if flow["lookdev_preset"] not in LOOKDEV_PRESETS:
            raise ValueError(f"Unsupported lookdev_preset {flow['lookdev_preset']}")
    for key in ("card_bg", "card_border"):
        if key in flow:
            color(flow[key])
    if not isinstance(flow.get("steps"), list) or not flow["steps"]:
        raise ValueError("FLOW_SPEC_INVALID requires a non-empty steps list")
    for step in flow["steps"]:
        allowed(step, "unit z_index id asset anchors_file anchors_sha256 name condition arrow set callouts subtitle chrome label_position zoom_box bg_color border_color row col row_span col_span right_of left_of below above gap_mm align match_height match_width aspect panel_label x y w h numbering panel_letter stage_color panel_aspect")
        if type(step.get("z_index", 0)) is not int:
            raise ValueError("z_index must be an integer")
        if not isinstance(step.get("asset"), (str, dict)):
            raise ValueError("Each step requires an asset path or inline mapping")
        if "anchors_file" in step and (not isinstance(step["anchors_file"], str) or not step["anchors_file"].strip()):
            raise ValueError("anchors_file must be a non-empty relative path string")
        if "anchors_sha256" in step:
            ash = step["anchors_sha256"]
            if not isinstance(ash, str) or len(ash) != 64 or any(c not in "0123456789abcdefABCDEF" for c in ash):
                raise ValueError("anchors_sha256 must be a 64-character hex SHA-256 digest")
        if step.get("arrow", "solid") not in ("solid", "dashed", "none"):
            raise ValueError("Use solid, dashed or none for outgoing arrows")
        if "chrome" in step and step["chrome"] not in ("none", "frame", "card", "underline", "loupe"):
            raise ValueError("chrome must be none, frame, card, underline or loupe")
        if "label_position" in step and step["label_position"] not in ("bottom", "top", "none"):
            raise ValueError("label_position must be bottom, top or none Hint: label_position: none")
        if "numbering" in step and step["numbering"] not in _NUMBERING:
            raise ValueError("numbering must be step, panel_letter or none"
                             + choice_hint("numbering", step["numbering"], _NUMBERING))
        if "panel_letter" in step and (not isinstance(step["panel_letter"], str) or not 1 <= len(step["panel_letter"]) <= 4):
            raise ValueError("panel_letter must be text of 1–4 characters")
        for key in ("bg_color", "border_color", "stage_color"):
            if key in step:
                color(step[key])
        if "zoom_box" in step:
            zb = step["zoom_box"]
            if not isinstance(zb, list) or len(zb) != 4 or any(type(v) not in (int, float) for v in zb):
                raise ValueError("zoom_box must be [u0, v0, u1, v1]")
        if not isinstance(step.get("set", {}), dict):
            raise ValueError("Expected a mapping of dotted parameters")
        for key in ("name", "condition"):
            if key in step and not isinstance(step[key], str):
                raise ValueError(f"Expected text for {key}")
        if "callouts" in step:
            if not isinstance(step["callouts"], list):
                raise ValueError("callouts must be a list")
            for callout in step["callouts"]:
                if not isinstance(callout, dict) or not isinstance(callout.get("label"), str):
                    raise ValueError("Each callout requires a label")
                point = callout.get("anchor", [0, 0, 0])
                if isinstance(point, list) and len(point) == 2:
                    _check_callout(callout)
                    continue
                if not isinstance(point, list) or len(point) != 3 or any(type(v) not in (int, float) for v in point):
                    raise ValueError("callout anchor must be [x, y, z]")
                if callout.get("side", "left") not in ("left", "right"):
                    raise ValueError("callout side must be left or right")
    step_ids = [step.get("id", str(i + 1)) for i, step in enumerate(flow["steps"])]
    if len(set(step_ids)) != len(step_ids):
        raise ValueError("Each flow step id must be unique")
    steps_with_anchors = {
        step.get("id", str(i + 1))
        for i, step in enumerate(flow["steps"])
        if "anchors_file" in step
    }
    for idx, overlay in enumerate(flow.get("overlays", [])):
        if not isinstance(overlay, dict):
            raise ValueError("Each overlay must be a mapping")
        oid = overlay.get("id", f"canvas_{idx}")
        kind = overlay.get("type", overlay.get("kind"))
        ctx = f"overlay id={oid} (type={kind})"
        for key in ("pos", "from", "to", "target", "end", "elbow", "from_box", "to_ref"):
            value = overlay.get(key)
            if isinstance(value, dict) or (key == "to_ref" and key in overlay):
                ref = value.get("ref") if isinstance(value, dict) else value
                if not isinstance(ref, str) or ref not in step_ids:
                    raise ValueError(
                        f"OVERLAY_INVALID {ctx}: {key} references unknown step.id {ref!r}. Use one of {step_ids!r}."
                    )
                if isinstance(value, dict) and key in ("pos", "from", "to", "target", "end", "elbow"):
                    has_at = "at" in value
                    has_anchor = "anchor" in value
                    if has_at == has_anchor:
                        raise ValueError(
                            f"OVERLAY_INVALID {ctx}: {key} binding must specify exactly one of 'at' or 'anchor' (mutually exclusive)."
                        )
                    if has_anchor:
                        if not isinstance(value["anchor"], str) or not value["anchor"].strip():
                            raise ValueError(f"OVERLAY_INVALID {ctx}: {key}.anchor must be a non-empty string.")
                        if ref not in steps_with_anchors:
                            raise ValueError(
                                f"OVERLAY_INVALID {ctx}: {key} references named anchor {value['anchor']!r} on step {ref!r}, "
                                "which does not declare 'anchors_file'."
                            )
    if "connections" in flow:
        if not isinstance(flow["connections"], list):
            raise ValueError("connections must be a list")
        for conn in flow["connections"]:
            if not isinstance(conn, dict):
                raise ValueError("Each connection must be a mapping")
            allowed(conn, "from to style condition_top condition_bottom evidence_type label sublabel from_port to_port bend_mm")
            if conn.get("from") not in step_ids or conn.get("to") not in step_ids:
                raise ValueError("connection from/to must reference step ids")
            if conn.get("style", "solid_arrow") not in _CONNECTION_STYLES:
                raise ValueError("Unsupported connection style" + choice_hint("style", conn["style"], _CONNECTION_STYLES))
            if "bend_mm" in conn:
                number(conn["bend_mm"], -40, 40)
            if conn.get("evidence_type", "schematic") not in ("data_derived", "schematic", "hypothetical"):
                raise ValueError("Unsupported connection evidence_type")
    if "zones" in flow:
        if not isinstance(flow["zones"], list):
            raise ValueError("zones must be a list")
        for zone in flow["zones"]:
            if not isinstance(zone, dict):
                raise ValueError("Each zone must be a mapping")
            allowed(zone, "id title x y w h style fill border dashed")
            if not isinstance(zone.get("id"), str) or not zone["id"]:
                raise ValueError("Each zone requires a non-empty id")
            for key in ("x", "y", "w", "h"):
                if key in zone and type(zone[key]) not in (int, float):
                    raise ValueError(f"zone {key} must be numeric")
            for key in ("fill", "border"):
                if key in zone:
                    color(zone[key])
    from sci_fig.compositor.auto_layout import validate_declarative_flow_fields
    validate_declarative_flow_fields(flow)
    return flow


def _check_callout(callout):
    allowed(callout, "anchor pos label leader font_size_pt bold color side")
    for pair in (callout["anchor"], callout.get("pos", callout["anchor"])):
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Expected [u, v] coordinates")
        for v in pair:
            number(v, 0, 1)
    if type(callout.get("leader", True)) is not bool:
        raise ValueError("leader must be boolean")


_ARROW_HEAD_STYLES = ("arrow", "tbar", "none")
_VALID_OVERLAY_TYPES = (
    "text",
    "arrow",
    "box",
    "divider",
    "ring",
    "scale_bar",
    "legend",
    "colorbar",
    "elbow_callout",
    "zoom_connector",
)
_ALL_OVERLAY_KEYS = frozenset(
    (
        "type kind id z_index unit units pos x y w h from to x1 y1 x2 y2 color fill "
        "width_pt text font_size_pt bold align line_spacing w_mm bg_color bg_opacity "
        "border_color border_width_pt corner_radius_mm pad_mm halo dashed bidirectional "
        "bend_mm head_size head_style start_head_style label_offset_mm r rx ry "
        "fill_opacity length_mm label bar_height_mm position cjk_font_family target "
        "elbow end side dot arrow direction cols entries h_mm orientation stops ticks "
        "title from_box to_ref box_color display_unit locked"
    ).split()
)
_BINDING_KEYS = frozenset({"ref", "at", "anchor", "offset_mm", "allow_occluded"})
_OVERLAY_TYPE_GUIDANCE = {
    "text": (
        "text requires 'pos' (or 'x'/'y', or pos: 'auto') and 'text'; "
        "valid keys: pos, x, y, text, font_size_pt, bold, color, align, line_spacing, w_mm, "
        "bg_color, bg_opacity, border_color, border_width_pt, corner_radius_mm, pad_mm, halo, "
        "label_offset_mm, cjk_font_family, unit, z_index, locked"
    ),
    "arrow": (
        "arrow requires 'from' and 'to'; "
        "valid keys: from, to, x1, y1, x2, y2, color, width_pt, dashed, bidirectional, bend_mm, "
        "head_size, head_style (arrow|tbar|none), start_head_style (none|arrow|tbar), text, label, "
        "font_size_pt, bold, align, halo, label_offset_mm, cjk_font_family, unit, z_index, locked"
    ),
    "divider": (
        "divider requires 'from' and 'to'; "
        "valid keys: from, to, x1, y1, x2, y2, color, width_pt, dashed, text, label, "
        "font_size_pt, bold, align, halo, label_offset_mm, cjk_font_family, unit, z_index, locked"
    ),
    "box": (
        "box requires 'pos' (or 'x'/'y') and 'w', 'h'; "
        "valid keys: pos, x, y, w, h, color, fill, fill_opacity, width_pt, dashed, corner_radius_mm, "
        "text, label, font_size_pt, bold, align, halo, label_offset_mm, cjk_font_family, unit, z_index, locked"
    ),
    "ring": (
        "ring requires 'pos' (or 'x'/'y') and positive 'r' (or 'rx'/'ry'); "
        "valid keys: pos, x, y, r, rx, ry, color, fill, fill_opacity, width_pt, dashed, "
        "text, label, font_size_pt, bold, align, halo, label_offset_mm, cjk_font_family, unit, z_index, locked"
    ),
    "scale_bar": (
        "scale_bar requires 'pos' (or 'x'/'y') and positive 'length_mm'; "
        "valid keys: pos, x, y, length_mm, color, width_pt, bar_height_mm, position (above|below), "
        "label, text, font_size_pt, bold, align, halo, label_offset_mm, cjk_font_family, unit, z_index, locked"
    ),
    "elbow_callout": (
        "elbow_callout requires 'target', 'end' (or end: 'auto'), and 'text'; "
        "valid keys: target, elbow, end, side (left|right|top|bottom), text, dot, arrow, "
        "color, width_pt, dashed, font_size_pt, bold, halo, line_spacing, cjk_font_family, unit, z_index, locked"
    ),
    "legend": (
        "legend requires 'pos' and 'entries' (items with kind in swatch|circle|line|dashed|arrow, label, color); "
        "valid keys: pos, entries, direction (horizontal|vertical), cols, color, width_pt, "
        "font_size_pt, bold, line_spacing, bg_color, bg_opacity, border_color, border_width_pt, "
        "corner_radius_mm, cjk_font_family, unit, z_index, locked"
    ),
    "colorbar": (
        "colorbar requires 'pos', 'w_mm', 'h_mm', 'stops', and 'ticks'; "
        "valid keys: pos, w_mm, h_mm, orientation (vertical|horizontal), stops, ticks, title, "
        "display_unit, color, width_pt, font_size_pt, bold, line_spacing, cjk_font_family, unit, units, z_index, locked"
    ),
    "zoom_connector": (
        "zoom_connector requires 'from_box' ({ref, uv} or [x, y, w, h]) and 'to_ref'; "
        "valid keys: from_box, to_ref, color, box_color, width_pt, dashed, unit, z_index, locked"
    ),
}


def _overlay_guidance(kind) -> str:
    if isinstance(kind, str) and kind in _OVERLAY_TYPE_GUIDANCE:
        return _OVERLAY_TYPE_GUIDANCE[kind]
    return f"valid overlay types: {', '.join(_VALID_OVERLAY_TYPES)}"


def _canvas_element(raw, canvas, index, default_z, refs, rects, *, auto_ids=None, locked_ids=None, step_anchors=None):
    from sci_fig.compositor.canvas_layout import anchored, resolve_mark
    raw = dict(raw)
    oid = raw.get("id", f"canvas_{index}")
    kind = raw.get("type", raw.get("kind"))
    ctx = f"overlay id={oid} (type={kind})"

    def node_id(ref):
        if not isinstance(ref, str) or ref not in refs:
            raise ValueError(f"OVERLAY_INVALID {ctx}: unknown step.id {ref!r}. Use one of {list(refs)!r}.")
        return refs[ref]

    bindings = {}
    for key in ("pos", "from", "to", "target", "end", "elbow"):
        binding = raw.get(key)
        if not isinstance(binding, dict):
            continue
        extra_b = sorted(binding.keys() - _BINDING_KEYS, key=str)
        if extra_b:
            raise ValueError(
                f"OVERLAY_INVALID {ctx} field '{key}': Unknown option(s): {extra_b}. "
                f"Valid binding keys: ref, at, anchor, offset_mm, allow_occluded."
            )
        has_at = "at" in binding
        has_anchor = "anchor" in binding
        if has_at == has_anchor:
            raise ValueError(
                f"OVERLAY_INVALID {ctx} {key} binding must specify exactly one of 'at' or 'anchor' (mutually exclusive)."
            )
        offset = binding.get("offset_mm", [0, 0])
        if not isinstance(offset, list) or len(offset) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in offset):
            raise ValueError(f"OVERLAY_INVALID {ctx}: {key}.offset_mm requires two finite numbers")
        ref_step = binding.get("ref")
        nid = node_id(ref_step)
        if has_anchor:
            anchor_name = binding.get("anchor")
            if not isinstance(anchor_name, str) or not anchor_name.strip():
                raise ValueError(f"OVERLAY_INVALID {ctx}: {key}.anchor must be a non-empty string.")
            allow_occluded = binding.get("allow_occluded", False)
            if type(allow_occluded) is not bool:
                raise ValueError(f"OVERLAY_INVALID {ctx}: {key}.allow_occluded must be boolean.")
            if step_anchors is None or ref_step not in step_anchors:
                raise ValueError(
                    f"OVERLAY_INVALID {ctx}: {key} references named anchor {anchor_name!r} on step {ref_step!r}, "
                    "which does not declare 'anchors_file'."
                )
            try:
                resolved_anchor = step_anchors[ref_step].resolve(anchor_name, allow_occluded=allow_occluded)
            except ValueError as exc:
                raise ValueError(f"OVERLAY_INVALID {ctx}: {exc}") from exc
            uv = [resolved_anchor.uv[0], resolved_anchor.uv[1]]
        else:
            uv = binding.get("at")
            if not isinstance(uv, list) or len(uv) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in uv):
                raise ValueError(f"OVERLAY_INVALID {ctx}: {key}.at requires two finite numbers")
            if not all(0 <= v <= 1 for v in uv):
                raise ValueError(f"OVERLAY_INVALID {ctx}: {key}.at must be normalized to [0,1]")
        canon_binding = {"ref": nid, "at": list(uv)}
        if "offset_mm" in binding:
            canon_binding["offset_mm"] = list(offset)
        bindings[key] = canon_binding
        raw[key] = list(anchored(bindings[key], rects))

    extra = sorted(raw.keys() - _ALL_OVERLAY_KEYS, key=str)
    if extra:
        raise ValueError(
            f"OVERLAY_INVALID {ctx}: Unknown option(s): {extra}. {_overlay_guidance(kind)}."
        )
    is_locked = raw.pop("locked", False)
    if type(is_locked) is not bool:
        raise ValueError(f"OVERLAY_INVALID {ctx}: overlay locked must be boolean")
    unit = raw.get("unit", raw.get("units", "auto"))
    if kind == "colorbar" and unit not in ("auto", "relative", "mm"):
        raw["display_unit"] = unit
        unit = raw.get("units", "mm")
    if not isinstance(kind, str) or kind not in _VALID_OVERLAY_TYPES:
        raise ValueError(
            f"OVERLAY_INVALID {ctx}: Invalid overlay type {kind!r}; choose from {', '.join(_VALID_OVERLAY_TYPES)}"
            + (choice_hint("type", kind, _VALID_OVERLAY_TYPES) if isinstance(kind, str) else "")
        )
    if unit not in ("auto", "mm", "relative"):
        raise ValueError(
            f"OVERLAY_INVALID {ctx}: Invalid overlay unit {unit!r}; choose from auto, mm, relative."
        )
    if "head_style" in raw or "start_head_style" in raw:
        if kind != "arrow":
            bad_head_keys = [k for k in ("head_style", "start_head_style") if k in raw]
            raise ValueError(
                f"OVERLAY_INVALID {ctx}: Unknown option(s): {bad_head_keys} "
                f"(only supported on 'arrow' overlays). {_overlay_guidance(kind)}."
            )
        for hkey in ("head_style", "start_head_style"):
            if hkey in raw and (not isinstance(raw[hkey], str) or raw[hkey] not in _ARROW_HEAD_STYLES):
                raise ValueError(
                    f"OVERLAY_INVALID {ctx}: Invalid {hkey}={raw[hkey]!r}; "
                    f"choose from {', '.join(_ARROW_HEAD_STYLES)}"
                    + choice_hint(hkey, raw[hkey], _ARROW_HEAD_STYLES)
                )
    if raw.get("end") == "auto" and kind != "elbow_callout":
        raise ValueError(f"OVERLAY_INVALID {ctx}: end: 'auto' is only supported on elbow_callout overlays")
    if raw.get("pos") == "auto" and kind != "text":
        raise ValueError(f"OVERLAY_INVALID {ctx}: pos: 'auto' is only supported on text overlays")

    def point(pair, key_name="coordinate"):
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError(
                f"OVERLAY_INVALID {ctx}: Expected an overlay coordinate pair for '{key_name}' "
                f"(got {pair!r}). {_overlay_guidance(kind)}."
            )
        result = []
        for v, limit in zip(pair, (canvas["width"], canvas["height"])):
            try:
                number(v, 0, 1 if unit == "relative" else limit)
            except ValueError as exc:
                raise ValueError(
                    f"OVERLAY_INVALID {ctx}: Expected an overlay coordinate pair for '{key_name}' "
                    f"(got {pair!r}; {exc}). {_overlay_guidance(kind)}."
                ) from exc
            result.append(v * limit if unit != "mm" and v <= 1 else v)
        return result

    obj = dict(id=oid, type=kind, z_index=raw.get("z_index", default_z))
    if is_locked and locked_ids is not None:
        locked_ids.add(obj["id"])
    obj.update({
        k: raw[k]
        for k in (
            "color", "fill", "width_pt", "text", "font_size_pt", "bold", "align",
            "line_spacing", "w_mm", "bg_color", "bg_opacity", "border_color",
            "border_width_pt", "corner_radius_mm", "pad_mm", "halo", "dashed",
            "bidirectional", "bend_mm", "head_size", "head_style", "start_head_style",
            "label_offset_mm", "fill_opacity", "label", "bar_height_mm", "position",
            "cjk_font_family",
        )
        if k in raw
    })
    if bindings:
        obj["bindings"] = bindings

    def coord(key, fallback=None):
        if key in bindings:
            return raw[key]
        val = raw.get(key)
        if val is None and fallback is not None:
            val = fallback
        return point(val, key_name=key)

    for field in ("side", "dot", "arrow", "entries", "direction", "cols", "orientation", "stops", "ticks", "title", "display_unit", "h_mm", "box_color"):
        if field in raw:
            obj[field] = raw[field]
    if kind in ("arrow", "divider"):
        from_fb = [raw.get("x1"), raw.get("y1")] if ("x1" in raw or "y1" in raw) else None
        to_fb = [raw.get("x2"), raw.get("y2")] if ("x2" in raw or "y2" in raw) else None
        obj["x_mm"], obj["y_mm"] = coord("from", from_fb)
        obj["x2_mm"], obj["y2_mm"] = coord("to", to_fb)
    elif kind == "elbow_callout":
        obj["x_mm"], obj["y_mm"] = coord("target")
        if raw.get("end") == "auto":
            seed_x = min(max(obj["x_mm"] + 4.0, 2.0), max(2.0, canvas["width"] - 2.0))
            seed_y = min(max(obj["y_mm"], 2.0), max(2.0, canvas["height"] - 2.0))
            obj["x2_mm"], obj["y2_mm"] = seed_x, seed_y
            if auto_ids is not None:
                auto_ids.add(obj["id"])
        else:
            obj["x2_mm"], obj["y2_mm"] = coord("end")
        if "elbow" in raw:
            obj["elbow_mm"] = coord("elbow")
    elif kind in ("legend", "colorbar"):
        obj["x_mm"], obj["y_mm"] = coord("pos")
        if kind == "legend":
            entries = raw.get("entries")
            if not isinstance(entries, list) or not entries:
                raise ValueError(
                    f"OVERLAY_INVALID {ctx}: legend requires non-empty 'entries' list. {_overlay_guidance(kind)}."
                )
            valid_entry_kinds = ("swatch", "circle", "line", "dashed", "arrow")
            for ei, entry in enumerate(entries):
                if not isinstance(entry, dict):
                    raise ValueError(
                        f"OVERLAY_INVALID {ctx} entries[{ei}]: each entry must be a mapping. {_overlay_guidance(kind)}."
                    )
                extra_e = sorted(entry.keys() - {"kind", "label", "color", "fill"}, key=str)
                if extra_e:
                    raise ValueError(
                        f"OVERLAY_INVALID {ctx} entries[{ei}]: Unknown option(s): {extra_e}. "
                        f"Valid entry keys: kind ({'|'.join(valid_entry_kinds)}), label, color, fill."
                    )
                ek = entry.get("kind")
                if ek not in valid_entry_kinds:
                    raise ValueError(
                        f"OVERLAY_INVALID {ctx} entries[{ei}]: Invalid kind={ek!r}; "
                        f"choose from {'|'.join(valid_entry_kinds)}."
                    )
    elif kind == "zoom_connector":
        obj["to_ref"] = node_id(raw.get("to_ref"))
        box = raw.get("from_box")
        if isinstance(box, dict):
            extra_fb = sorted(box.keys() - {"ref", "uv"}, key=str)
            if extra_fb:
                raise ValueError(
                    f"OVERLAY_INVALID {ctx} from_box: Unknown option(s): {extra_fb}. Valid keys: ref, uv."
                )
            uv = box.get("uv")
            if (not isinstance(uv, list) or len(uv) != 4 or any(type(v) not in (int, float) for v in uv)
                    or not (0 <= uv[0] < uv[2] <= 1 and 0 <= uv[1] < uv[3] <= 1)):
                raise ValueError(f"OVERLAY_INVALID {ctx}: zoom_connector requires increasing normalized uv bounds")
            obj["source_uv"] = dict(ref=node_id(box.get("ref")), uv=uv)
            obj = resolve_mark(obj, rects)
        elif isinstance(box, list) and len(box) == 4:
            obj["x_mm"], obj["y_mm"] = point(box[:2], key_name="from_box[0:2]")
            obj["w_mm"], obj["h_mm"] = point(box[2:], key_name="from_box[2:4]")
        else:
            raise ValueError(f"OVERLAY_INVALID {ctx}: zoom_connector requires from_box. {_overlay_guidance(kind)}.")
    elif kind in ("text", "box"):
        if kind == "text" and raw.get("pos") == "auto":
            obj["x_mm"], obj["y_mm"] = canvas["width"] * 0.5, canvas["height"] * 0.5
            if auto_ids is not None:
                auto_ids.add(obj["id"])
        else:
            pos_fb = [raw.get("x"), raw.get("y")] if ("x" in raw or "y" in raw) else None
            obj["x_mm"], obj["y_mm"] = coord("pos", pos_fb)
        if kind == "box":
            obj["w_mm"], obj["h_mm"] = point([raw.get("w"), raw.get("h")], key_name="w/h")
    elif kind == "ring":
        pos_fb = [raw.get("x"), raw.get("y")] if ("x" in raw or "y" in raw) else None
        obj["x_mm"], obj["y_mm"] = coord("pos", pos_fb)
        if isinstance(raw.get("r"), list):
            obj["rx_mm"], obj["ry_mm"] = point(raw["r"], key_name="r")
        elif "rx" in raw or "ry" in raw:
            obj["rx_mm"], obj["ry_mm"] = point([raw.get("rx", raw.get("r")), raw.get("ry", raw.get("r"))], key_name="rx/ry")
        else:
            obj["rx_mm"] = obj["ry_mm"] = float(raw.get("r", 0)) * (canvas["width"] if unit == "relative" and raw.get("r", 0) <= 1 else 1)
        if obj["rx_mm"] <= 0 or obj["ry_mm"] <= 0:
            raise ValueError(f"OVERLAY_INVALID {ctx}: ring requires positive r or rx/ry. {_overlay_guidance(kind)}.")
    else:
        pos_fb = [raw.get("x"), raw.get("y")] if ("x" in raw or "y" in raw) else None
        obj["x_mm"], obj["y_mm"] = coord("pos", pos_fb)
        obj["x2_mm"] = obj["x_mm"] + float(raw.get("length_mm", 0))
        obj["y2_mm"] = obj["y_mm"]
        if obj["x2_mm"] <= obj["x_mm"]:
            raise ValueError(f"OVERLAY_INVALID {ctx}: scale_bar requires positive length_mm. {_overlay_guidance(kind)}.")
    return obj


def _asset(step, flow_path, flow, i, data_dir):
    asset = step["asset"]
    if isinstance(asset, str):
        path = resolve_spec_path(asset, flow_path, allowed_suffixes=(".yaml", ".yml", ".json"), kind="asset")
        spec = load_asset_spec(path)
    else:
        path, spec = flow_path, copy.deepcopy(asset)
    if not isinstance(spec.get("model"), str):
        raise ValueError(f"Missing model for step {i} Hint: YAML 写法：asset: {{model: molecule, smiles: CCO}}")
    set_fields(spec, step.get("set", {}).items())
    if spec.get("model") == "plot_svg" and "fit" in spec:
        raise ValueError(
            f"Step {step.get('id', i)!r}: plot_svg does not accept 'fit'; "
            "use preserve_aspect: true (default) — 'fit: contain' applies to image/photo steps."
        )
    if flow.get("layout") == "continuous_process" and spec["model"] != "schematic_scene":
        raise ValueError(f"continuous_process step {i} requires model: schematic_scene")
    embed_paper_style(spec, path)
    # A flow uses one modality. Keep inherited defaults out of the saved step
    # so another paper palette can be selected without overwriting hand edits.
    effective = dict(spec, style=flow.get("style", "soft_3d"))
    if "lookdev_preset" in flow and "lookdev_preset" not in effective:
        effective["lookdev_preset"] = flow["lookdev_preset"]
    if "ground_shadow" in flow and "ground_shadow" not in effective:
        effective["ground_shadow"] = flow["ground_shadow"]
    if "paper_style" not in flow:
        spec["style"] = effective["style"]
    if "paper_style" not in effective and "paper_style" in flow:
        effective["paper_style"] = flow["paper_style"]
    if effective.get("model") == "schematic_scene" and flow.get("journal_style") in JOURNAL_2D_PALETTES:
        # A local paper style can provide alternate colors for this stage.
        effective["paper_style"] = {"journal_style": flow["journal_style"], **effective.get("paper_style", {})}
    for key in ("finish", "lighting"):
        if key in flow and key not in spec.get("paper_style", {}):
            effective.setdefault(key, flow[key])
    ir = asset_to_ir(effective, path, prefix=f"s{i}_", data_dir=data_dir)
    if ir["geometry_nodes"][0]["generator"] == "crystal_cif":
        spec.update(cif=ir["evidence"][0]["data_file"], source=ir["evidence"][0]["source"])
    if ir["geometry_nodes"] and ir["geometry_nodes"][0].get("generator") == "external_svg":
        spec["svg_file"] = ir["geometry_nodes"][0]["params"]["svg_file"]
    for key in ("image_file", "mesh_file"):
        if key in spec:
            spec[key] = ir["geometry_nodes"][0]["params"][key]
    return ir, spec


def _mix_color(left, right, fraction):
    return "#" + "".join(f"{round(int(left[i:i+2], 16) * (1 - fraction) + int(right[i:i+2], 16) * fraction):02X}"
                         for i in (1, 3, 5))


def _continuous_process(flow, journal_style):
    steps = flow["steps"]
    canvas = flow.get("canvas", [max(84, 44 * len(steps) + 8), 52])
    if (not isinstance(canvas, list) or len(canvas) != 2
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in canvas)
            or canvas[0] < 8 + 8 * len(steps) or canvas[1] < 24):
        raise ValueError("continuous_process canvas must fit all stages and their labels")
    if "connections" in flow:
        raise ValueError("continuous_process uses step order; use mechanism_canvas for explicit connections")
    palette = {**JOURNAL_2D_PALETTES.get(journal_style, JOURNAL_2D_PALETTES["nature"]),
               **flow.get("paper_style", {}).get("palette", {})}
    paints = [color(step["stage_color"]) if "stage_color" in step else
              _mix_color(palette["primary"], palette["secondary"], i / max(1, len(steps) - 1))
              for i, step in enumerate(steps)]
    for step in steps:
        if step.get("arrow", "solid") not in ("solid", "none"):
            raise ValueError("continuous_process supports solid stages or arrow: none; use mechanism_canvas for dashed paths")
        if step.get("chrome", "none") != "none" or any(key in step for key in ("x", "y", "w", "h", "row", "col", "zoom_box")):
            raise ValueError("continuous_process places frameless stages automatically")
    return {"width": canvas[0], "height": canvas[1]}, paints


def _add_stage_track(node, params, ir_profile, steps, paints, index):
    from sci_fig.compositor.chrome import resolve_node_chrome

    x, y, w, h = resolve_node_chrome(node, ir_profile, index + 1, "schematic", is_vector=True)["img_rect"]
    first = index == 0 or steps[index - 1].get("arrow") == "none"
    last = index == len(steps) - 1 or steps[index].get("arrow") == "none"
    left = node["x_mm"] + (.9 if first else 0.)
    right = node["x_mm"] + node["w_mm"] - (.9 if last else 0.)
    top = node["y_mm"] + node["h_mm"] - 12.
    center = paints[index]
    start = center if first else _mix_color(paints[index - 1], center, .5)
    end = center if last else _mix_color(center, paints[index + 1], .5)
    params["stage_track"] = dict(track=[(left - x) / w, (top - y) / h, (right - left) / w, 2.2 / h],
                                 colors=[start, center, end], first=first, last=last,
                                 arrow=steps[index].get("arrow") != "none")


def flow_to_ir(flow, flow_path, *, data_dir=None, resolved_steps=None, autofix=False, journal="nature_double", solver_report=None):
    steps = flow["steps"]
    explicit_z = any("z_index" in s for s in steps)
    if "paper_style" in flow:
        flow = dict(flow)
        embed_paper_style(flow, flow_path)
        flow = apply_paper_style_to_flow(flow, flow["paper_style"], inline=False)
    validate_controls(flow)
    layout_mode = flow.get("layout", "row")
    if layout_mode == "free_canvas":
        from sci_fig.compositor.auto_layout import resolve_declarative_free_canvas
        flow, _decl_meta = resolve_declarative_free_canvas(flow, flow_path, data_dir=data_dir)
        steps = flow["steps"]
    journal_style = flow.get("journal_style", "advanced_materials")
    if layout_mode != "continuous_process" and any("stage_color" in step for step in steps):
        raise ValueError("stage_color requires layout: continuous_process")
    two = layout_mode in ("two_rows", "quad_grid", "serpentine_2x2") and len(steps) > 1
    cols = 2 if layout_mode in ("quad_grid", "serpentine_2x2") else ((len(steps)+1)//2 if two else len(steps))
    width, height, gap = 39, 47, 7

    _FIXED_LAYOUTS = {
        "hero_detail_plot": (dict(width=188, height=106), [(26, 5, 86, 96), (116, 5, 68, 45), (116, 56, 68, 45)]),
        "triptych_wide": (dict(width=204, height=84), [(4, 5, 56, 74), (68, 5, 58, 74), (134, 5, 58, 74)]),
        "hero_loupe_band": (dict(width=196, height=98), [(24, 5, 68, 88), (96, 18, 38, 50), (137, 8, 56, 82)]),
        "top_flow_bottom_plot": (dict(width=188, height=115), [(6, 5, 84, 56), (98, 5, 84, 56), (6, 66, 176, 44)]),
        "science_banner_split": (dict(width=186, height=114), [(4, 5, 178, 55), (4, 64, 86, 46), (96, 64, 86, 46)]),
        "asymmetric_right_hero": (dict(width=188, height=106), [(4, 5, 68, 45), (4, 56, 68, 45), (76, 5, 84, 96)]),
        "serpentine_2x2": (dict(width=172, height=122), [(6, 5, 76, 50), (90, 5, 76, 50), (90, 67, 76, 50), (6, 67, 76, 50)]),
        "dual_3d_wide_plot": (dict(width=188, height=115), [(22, 5, 74, 54), (104, 5, 74, 54), (10, 64, 168, 46)]),
    }
    if layout_mode == "continuous_process":
        canvas, stage_paints = _continuous_process(flow, journal_style)
        flow = dict(flow)
        flow.setdefault("style", "flat")
        flow.setdefault("journal_style", journal_style)
        stage_width = (canvas["width"] - 8.) / len(steps)
        fixed_positions = [(4. + i * stage_width, 3., stage_width, canvas["height"] - 6.) for i in range(len(steps))]
    elif layout_mode in _FIXED_LAYOUTS:
        canvas, fixed_positions = _FIXED_LAYOUTS[layout_mode]
    elif layout_mode in ("free_grid", "mechanism_canvas", "free_canvas"):
        cp_name = flow.get("canvas_preset")
        raw_canvas = flow.get("canvas")
        if raw_canvas is None:
            raw_canvas = resolve_canvas_preset_mm(cp_name) if cp_name else [180, 110]
        if not isinstance(raw_canvas, (list, tuple)) or len(raw_canvas) != 2 or any(type(v) not in (int, float) or v <= 0 for v in raw_canvas):
            raise ValueError("canvas must be [width_mm, height_mm]")
        canvas = {"width": float(raw_canvas[0]), "height": float(raw_canvas[1])}
        fixed_positions = None
    elif layout_mode == "quad_grid":
        width, height, gap = 84, 48, 6
        canvas = dict(width=180, height=108)
        fixed_positions = None
    else:
        canvas = dict(width=cols*(width+gap)-gap+6, height=height+6+(height+10 if two else 0))
        fixed_positions = None

    ir_profile = {"editorial_card": "advanced_materials", "jacs": "nature",
                  "joule": "advanced_materials"}.get(journal_style, journal_style)
    step_anchors = {}
    anchor_provenance = {}
    for index, step in enumerate(steps):
        i = index + 1
        step_id = step.get("id", str(i))
        src, spec = _asset(step, flow_path, flow, i, data_dir)
        resolved_anchors_file = None
        resolved_anchors_sha = None
        if "anchors_file" in step:
            node0 = src["geometry_nodes"][0]
            gen0 = node0["generator"]
            params0 = node0["params"]
            validate_step_anchor_transform(gen0, params0, step_id=step_id)
            expected_asset_sha = params0.get("image_sha256") if gen0 == "external_image" else params0.get("svg_sha256")
            anchors_abs = resolve_anchors_path(step["anchors_file"], flow_path.parent)
            raw_anchors_bytes = anchors_abs.read_bytes()
            resolved_anchors_sha = sha256_bytes(raw_anchors_bytes)
            if "anchors_sha256" in step and str(step["anchors_sha256"]).lower() != resolved_anchors_sha:
                raise ValueError(
                    f"ANCHOR_SIDECAR_HASH_MISMATCH: step {step_id!r} anchors_sha256 mismatch for {step['anchors_file']!r}."
                )
            sidecar = load_anchors_sidecar(
                anchors_abs,
                base_dir=flow_path.parent,
                expected_asset_sha256=expected_asset_sha,
            )
            step_anchors[step_id] = sidecar
            if data_dir is not None:
                pinned_rel = f"data/{resolved_anchors_sha}.anchors.json"
                dest = Path(data_dir) / pinned_rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.exists():
                    dest.write_bytes(raw_anchors_bytes)
                resolved_anchors_file = pinned_rel
            else:
                resolved_anchors_file = step["anchors_file"]
            anchor_provenance[step_id] = {
                "anchors_file": resolved_anchors_file,
                "anchors_sha256": resolved_anchors_sha,
                "asset_sha256": sidecar.asset_sha256,
            }
        if resolved_steps is not None:
            rstep = {**step, "asset": spec}
            rstep.pop("set", None)
            if resolved_anchors_file is not None:
                rstep["anchors_file"] = resolved_anchors_file
                rstep["anchors_sha256"] = resolved_anchors_sha
            resolved_steps.append(rstep)
        if index == 0:
            ir = copy.deepcopy(src)
            ir["meta"].update(figure_id="materials_flow", canvas_mm=canvas,
                              title=flow.get("title", "Materials workflow"),
                              style_profile=ir_profile)
            if "font_family" in flow:
                ir["meta"]["font_family"] = flow["font_family"]
            if "cjk_font_family" in flow:
                ir["meta"]["cjk_font_family"] = flow["cjk_font_family"]
            ir["layout"] = dict(nodes=[], connectors=[], annotations=[])
            for key in ("geometry_nodes", "scene_groups", "evidence", "anchors", "scientific_entities"):
                ir[key] = []
            vd = ir["visual_direction"]
            vd["narrative_flow"] = "continuous_process" if layout_mode == "continuous_process" else ("two_rows" if two else "left_to_right")
            vd["lookdev"].pop("materials", None)
        group = src["scene_groups"][0]
        local = src["visual_direction"]["lookdev"]
        if "ground_shadow" in local or "ground_shadow" in vd["lookdev"]:
            group.setdefault("lighting", {})["ground_shadow"] = local.get("ground_shadow", False)
            if index == 0:
                vd["lookdev"].pop("ground_shadow", None)
        if "lookdev_preset" in spec or "lookdev_preset" in flow or vd["lookdev"]["preset"] == "journal_studio":
            group.setdefault("lighting", {})["lookdev_preset"] = local["preset"]
        slots = local.get("materials")
        if slots:
            group.setdefault("lighting", {})["materials"] = slots
        vd["color_semantics"].update(src["visual_direction"]["color_semantics"])
        for key in ("geometry_nodes", "scene_groups", "evidence", "anchors", "scientific_entities"):
            ir[key].extend(src[key])
        layout = ir["layout"]
        for key in ("annotations", "projected_overlays"):
            for overlay in src["layout"].get(key, []):
                # Overlay sizes in the single-asset IR are in millimetres on
                # an 84 mm panel. Preserve the relative weight on smaller panels.
                scale = (width-1.6)/82.4
                if "stroke_width_mm" in overlay:
                    overlay["stroke_width_mm"] *= scale
                for field in ("offset_mm", "label_offset_mm"):
                    if field in overlay:
                        overlay[field] = [v*scale for v in overlay[field]]
                layout.setdefault(key, []).append(overlay)
        row, col = divmod(index, cols)
        if row and layout_mode == "two_rows":
            col = cols-1-col
        node = src["layout"]["nodes"][0]
        if fixed_positions is not None:
            if index >= len(fixed_positions):
                raise ValueError(f"{layout_mode} supports at most {len(fixed_positions)} steps")
            px, py, pw, ph = fixed_positions[index]
            node.update(x_mm=px, y_mm=py, w_mm=pw, h_mm=ph)
        elif layout_mode == "free_canvas":
            unit = step.get("unit", "auto")
            if unit not in ("auto", "mm", "relative"):
                raise ValueError("free_canvas unit must be mm or relative")
            for axis, size, dim in (("x", "w", "width"), ("y", "h", "height")):
                limit = canvas[dim]
                for field, default in ((axis, 0), (size, limit if unit == "mm" else 1)):
                    v = step.get(field, default)
                    number(v, 0, 1 if unit == "relative" else limit)
                    node[field+"_mm"] = v*limit if unit != "mm" and v <= 1 else v
                if node[size+"_mm"] <= 0 or node[axis+"_mm"]+node[size+"_mm"] > limit+1e-8:
                    raise ValueError(f"free_canvas step {i} outside canvas")
        elif layout_mode in ("free_grid", "mechanism_canvas") and ("x" in step or "y" in step or "row" in step or "col" in step):
            pw = float(step.get("w", min(width, canvas["width"] * 0.23)))
            ph = float(step.get("h", min(height, canvas["height"] * 0.28)))
            # Free-grid/mechanism coordinates accept normalized fractions for
            # every geometric field.  Convert them before placing the node so
            # values such as ``w: 0.25`` cannot become 0.25 mm slivers.
            if 0.0 < pw <= 1.0:
                pw *= canvas["width"]
            if 0.0 < ph <= 1.0:
                ph *= canvas["height"]
            pw = min(pw, canvas["width"])
            ph = min(ph, canvas["height"])
            if "x" in step or "y" in step:
                sx, sy = float(step.get("x", 0.05)), float(step.get("y", 0.05))
                px = sx * canvas["width"] if 0 <= sx <= 1 else sx
                py = sy * canvas["height"] if 0 <= sy <= 1 else sy
            else:
                rr, cc = int(step.get("row", 0)), int(step.get("col", index))
                px = 5 + cc * (pw + 8)
                py = 8 + rr * (ph + 10)
            px = max(0.0, min(px, canvas["width"] - pw))
            py = max(0.0, min(py, canvas["height"] - ph))
            node.update(x_mm=px, y_mm=py, w_mm=pw, h_mm=ph)
        elif layout_mode == "quad_grid":
            node.update(x_mm=3+col*(width+gap), y_mm=3+row*(height+gap), w_mm=width, h_mm=height)
        else:
            node.update(x_mm=3+col*(width+gap), y_mm=3+row*(height+10), w_mm=width, h_mm=height)
        node["label"] = step.get("name", spec.get("title", node["label"]))
        src_gen = src["geometry_nodes"][0]["generator"]
        if layout_mode == "free_canvas" or explicit_z or flow.get("overlays") or src_gen == "external_image":
            node["z_index"] = step.get("z_index", index)
        node["style"]["asset_fit"] = "fill" if src_gen in ("band_alignment", "energy_profile", "catalytic_cycle", "external_svg", "external_image", "schematic_scene", "molecule_2d") else "square"
        if layout_mode == "continuous_process":
            node["style"].update(chrome="none", label_position="bottom")
        elif layout_mode == "free_canvas":
            node["style"].update(chrome="none", label_position="none", numbering="none", evidence_display="none")
        elif layout_mode not in ("row", "two_rows", "free_canvas"):
            letter = chr(65 + index) if journal_style == "science" else chr(97 + index)
            node["style"].update(evidence_display="none")
            if layout_mode != "mechanism_canvas":
                node["style"].update(numbering="panel_letter", panel_letter=letter)
            else:
                node["style"]["numbering"] = "none"
            if journal_style == "science":
                node["style"].update(chrome="frame", label_position="top", border_color=flow.get("card_border", "#CBD5E1"))
            elif journal_style == "minimal":
                node["style"].update(chrome="underline", label_position="bottom", border_color=flow.get("card_border", "#94A3B8"))
            elif journal_style == "editorial_card":
                node["style"].update(
                    chrome="card",
                    label_position="bottom",
                    bg_color=step.get("bg_color", flow.get("card_bg", "#F8FAFC")),
                    border_color=step.get("border_color", flow.get("card_border", "#E2E8F0")),
                )
            else:
                node["style"].update(chrome="none", label_position="bottom")
        if "panel_letter" in step:
            node["style"].update(numbering="panel_letter", panel_letter=step["panel_letter"])
        if "numbering" in step:
            node["style"]["numbering"] = step["numbering"]
            if step["numbering"] == "panel_letter":
                node["style"].setdefault("panel_letter", chr((65 if journal_style == "science" else 97) + index))
        if layout_mode == "hero_loupe_band" and index == 1:
            node["style"].update(chrome="loupe", label_position="bottom")
        if "chrome" in step:
            node["style"]["chrome"] = step["chrome"]
        if "label_position" in step:
            node["style"]["label_position"] = step["label_position"]
        if "bg_color" in step:
            node["style"]["bg_color"] = step["bg_color"]
        if "border_color" in step:
            node["style"]["border_color"] = step["border_color"]
        node.pop("sublabel", None)
        if step.get("condition"):
            node["sublabel"] = step["condition"]
        if step.get("subtitle"):
            node["sublabel"] = step["subtitle"]
        if layout_mode == "continuous_process":
            _add_stage_track(node, src["geometry_nodes"][0]["params"], ir_profile, steps, stage_paints, index)
        if "panel_aspect" in step and node["style"]["asset_fit"] != "square":
            raise ValueError("panel_aspect requires a 3D asset")
        if (local.get("preset") == "journal_studio" or "panel_aspect" in step) and node["style"]["asset_fit"] == "square":
            from sci_fig.compositor.chrome import resolve_node_chrome
            aspect = number(step.get("panel_aspect", 1), .5, 2.)
            if aspect != 1:
                node["style"]["asset_fit"] = "fill"
            rect = resolve_node_chrome(node, ir_profile, i, "schematic", is_vector=False, camera_aspect=aspect)["img_rect"]
            # Size the sampling grid to the final physical panel, allowing headroom above 300 dpi.
            side = min(1024, max(640, math.ceil(max(rect[2:])*12.5)))
            group["camera"]["resolution"] = [round(side*min(aspect, 1)), round(side/max(aspect, 1))]
        layout["nodes"].append(node)
        callouts = list(step.get("callouts", []))
        if callouts:
            from sci_fig.compositor.compiler import _build_node_chrome_map, _project_world_point_uv
            from sci_fig.compositor.layout_guard import estimate_text_bbox_mm
            ch_map = _build_node_chrome_map(
                ir,
                {g["group_id"]: g for g in ir["scene_groups"]},
                {n["object_id"]: n for n in ir["geometry_nodes"]},
                {e["id"]: e for e in ir["scientific_entities"]},
            )
            ix, iy, iw, ih = ch_map[node["node_id"]]["img_rect"]
            cam = group["camera"]
            side_buckets = {"left": [], "right": []}
            for ci, callout in enumerate(callouts):
                local_3d = list(callout.get("anchor", [0, 0, 0]))
                if len(local_3d) == 2:
                    _check_callout(callout)
                    u, v = local_3d
                    leader = callout.get("leader", True)
                    tx, ty = callout.get("pos", [(.78 if u < .5 else .22) if leader else u, v])
                    x, y = ix + iw*tx, iy + ih*ty
                    aid = f"s{i}_callout_{ci}"
                    z = node.get("z_index", index)
                    items = layout.setdefault("overlays", [])
                    ink = callout.get("color", "#334155")
                    if leader:
                        # End the leader at the text margin, never through the glyphs.
                        pt = callout.get("font_size_pt", 8)
                        number(pt, 1, 300)
                        left, top, right, bottom = estimate_text_bbox_mm(
                            x, y, callout["label"], pt, font_family=ir["meta"].get("font_family", "Arial"))
                        dx, dy = ix+iw*u-x, iy+ih*v-y
                        distance = max(abs(dx)/((right-left)/2+.7), abs(dy)/((bottom-top)/2+.7))
                        if distance <= 1:
                            raise ValueError("2D callout leader too short for label; move pos or set leader: false")
                        items.append(dict(id=aid+"_leader", type="divider", z_index=z, color=ink,
                                          x_mm=ix+iw*u, y_mm=iy+ih*v, x2_mm=x+dx/distance, y2_mm=y+dy/distance))
                    items.append(dict(id=aid, type="text", x_mm=x, y_mm=y, text=callout["label"],
                                      font_size_pt=callout.get("font_size_pt", 8), bold=callout.get("bold", False),
                                      color=ink, z_index=z))
                    continue
                u, v = _project_world_point_uv(local_3d, cam)
                ax_mm = ix + u * iw
                ay_mm = iy + v * ih
                side = "right" if callout.get("side") == "right" else "left"
                side_buckets[side].append((ay_mm, ci, callout, local_3d, ax_mm))
            for side, entries in side_buckets.items():
                if not entries:
                    continue
                entries.sort(key=lambda item: item[0])
                placed_y = []
                min_y = max(9.0, node["y_mm"] + 7.5)
                max_y = min(canvas["height"] - 11.0, node["y_mm"] + node["h_mm"] - 9.0)
                min_gap = 6.5
                for ay_mm, ci, callout, local_3d, ax_mm in entries:
                    ty = max(min_y, min(max_y, ay_mm))
                    if placed_y and ty < placed_y[-1] + min_gap:
                        ty = placed_y[-1] + min_gap
                    placed_y.append(ty)
                if placed_y and placed_y[-1] > max_y:
                    shift = placed_y[-1] - max_y
                    placed_y = [max(min_y, y - shift) for y in placed_y]
                    for idx_p in range(len(placed_y) - 2, -1, -1):
                        if placed_y[idx_p] > placed_y[idx_p + 1] - min_gap:
                            placed_y[idx_p] = max(min_y, placed_y[idx_p + 1] - min_gap)
                for (ay_mm, ci, callout, local_3d, ax_mm), ty in zip(entries, placed_y):
                    aid = f"s{i}_callout_{ci}"
                    ir["anchors"].append(dict(anchor_id=aid, group_id=group["group_id"],
                        object_id=src["geometry_nodes"][0]["object_id"], local_3d=local_3d))
                    label = callout["label"]
                    bb = estimate_text_bbox_mm(0.0, 0.0, label, 7.0, anchor="end" if side == "left" else "start")
                    text_w = bb[2] - bb[0]
                    boxed = node["style"].get("chrome") in ("card", "frame")
                    min_left = (node["x_mm"] + 2.6) if boxed else 1.8
                    max_right = (node["x_mm"] + node["w_mm"] - 2.6) if boxed else (canvas["width"] - 1.8)
                    if side == "left":
                        target_x = min(ix - 2.4, ax_mm - 5.0) if not boxed else min(ix + 1.5, ax_mm - 4.0)
                        tx = max(min_left + text_w + 0.8, target_x)
                        ox = min(-2.5, tx - ax_mm)
                        if ax_mm + ox - 0.6 - text_w < min_left:
                            ox = (min_left + text_w + 0.6) - ax_mm
                    else:
                        target_x = max(ix + iw + 2.4, ax_mm + 5.0) if not boxed else max(ix + iw - 1.5, ax_mm + 4.0)
                        tx = min(max_right - text_w - 0.8, target_x)
                        ox = max(2.5, tx - ax_mm)
                        if ax_mm + ox + 0.6 + text_w > max_right:
                            ox = (max_right - text_w - 0.6) - ax_mm
                    layout["annotations"].append(dict(annotation_id=f"ann_{aid}", anchor_id=aid,
                        text=label, offset_mm=[round(ox, 2), round(ty - ay_mm, 2)]))
        if index:
            prev = layout["nodes"][-2]
            if layout_mode == "hero_loupe_band" and index == 1:
                rid = "zoom_detail_1"
                ir["scientific_relations"].append(dict(id=rid, source_id=prev["entity_id"],
                    target_id=node["entity_id"], relation_type="structural_detail", evidence_type="schematic"))
                layout["connectors"].append(dict(connector_id="conn_loupe_zoom", relation_id=rid,
                    from_node_id=prev["node_id"], to_node_id=node["node_id"], from_port="right", to_port="left",
                    style="zoom_inset", zoom_box_uv=list(step.get("zoom_box", [0.48, 0.36, 0.58, 0.46]))))
            elif layout_mode in ("triptych_wide", "top_flow_bottom_plot", "serpentine_2x2") and steps[index-1].get("arrow", "solid") != "none":
                if layout_mode == "top_flow_bottom_plot" and index > 1:
                    ports = None
                elif layout_mode == "serpentine_2x2":
                    ports = [("right", "left"), ("bottom", "top"), ("left", "right")][index - 1]
                else:
                    ports = ("right", "left")
                if ports is not None:
                    rid = f"sequence_{index}"
                    ir["scientific_relations"].append(dict(id=rid, source_id=prev["entity_id"],
                        target_id=node["entity_id"], relation_type="process_sequence", evidence_type="schematic"))
                    layout["connectors"].append(dict(connector_id=f"arrow_{index}", relation_id=rid,
                        from_node_id=prev["node_id"], to_node_id=node["node_id"], from_port=ports[0], to_port=ports[1],
                        style=steps[index-1].get("arrow", "solid")+"_arrow"))
            elif layout_mode in ("row", "two_rows", "continuous_process") and steps[index-1].get("arrow") != "none":
                ports = ("bottom","top") if index == cols else (("left","right") if row else ("right","left"))
                rid = f"sequence_{index}"
                ir["scientific_relations"].append(dict(id=rid, source_id=prev["entity_id"],
                    target_id=node["entity_id"], relation_type="process_sequence", evidence_type="schematic"))
                if layout_mode != "continuous_process":
                    layout["connectors"].append(dict(connector_id=f"arrow_{index}", relation_id=rid,
                        from_node_id=prev["node_id"], to_node_id=node["node_id"], from_port=ports[0], to_port=ports[1],
                        style=steps[index-1].get("arrow","solid")+"_arrow"))
    if flow.get("connections") is not None:
        step_node = {step.get("id", str(i + 1)): ir["layout"]["nodes"][i] for i, step in enumerate(steps)}
        ir["layout"]["connectors"] = []
        ir["scientific_relations"] = [r for r in ir.get("scientific_relations", []) if r.get("relation_type") != "process_sequence"]
        conn_pairs = {(c["from"], c["to"]) for c in flow["connections"]}
        for ci, conn in enumerate(flow["connections"]):
            fn = step_node[conn["from"]]; tn = step_node[conn["to"]]
            src_ent = fn.get("entity_id"); dst_ent = tn.get("entity_id")
            evidence_type = conn.get("evidence_type", "schematic")
            rid = f"topology_{ci + 1}"
            # Connector text is the single source of truth.  Keeping the same
            # condition in relation.conditions made SSOT synthesize a second
            # copy below the arrow.  Two explicit conditions map to the two
            # connector rows, while a single condition remains one row.
            relation_fields = dict(id=rid, source_id=src_ent, target_id=dst_ent,
                relation_type="mechanism_connection", evidence_type=evidence_type)
            if conn.get("label") and not conn.get("condition_top"):
                relation_fields["label"] = conn["label"]
            ir["scientific_relations"].append(relation_fields)
            style_c = conn.get("style", "solid_arrow")
            if evidence_type == "hypothetical" and style_c in ("auto", "solid_arrow", None, ""):
                style_c = "dashed_arrow"
            # Infer facing ports when omitted so reverse/vertical edges never pierce node bodies.
            fdx = (float(tn["x_mm"]) + float(tn["w_mm"]) / 2) - (float(fn["x_mm"]) + float(fn["w_mm"]) / 2)
            fdy = (float(tn["y_mm"]) + float(tn["h_mm"]) / 2) - (float(fn["y_mm"]) + float(fn["h_mm"]) / 2)
            has_reverse_pair = (conn["to"], conn["from"]) in conn_pairs
            if abs(fdx) >= abs(fdy):
                if fdx >= 0:
                    auto_from, auto_to = "right", "left"
                elif style_c == "curved_arrow" and has_reverse_pair:
                    bend_val = float(conn.get("bend_mm", -5.5))
                    auto_from = auto_to = "bottom" if bend_val > 0 else "top"
                else:
                    auto_from, auto_to = "left", "right"
            else:
                if fdy >= 0:
                    auto_from, auto_to = "bottom", "top"
                elif style_c == "curved_arrow" and has_reverse_pair:
                    bend_val = float(conn.get("bend_mm", -5.5))
                    auto_from = auto_to = "right" if bend_val > 0 else "left"
                else:
                    auto_from, auto_to = "top", "bottom"
            top_cond = conn.get("condition_top")
            bot_cond = conn.get("condition_bottom")
            single_cond = top_cond if top_cond and not bot_cond else (bot_cond if bot_cond and not top_cond else None)
            ir["layout"]["connectors"].append(dict(connector_id=f"topology_{ci + 1}", relation_id=rid,
                from_node_id=fn["node_id"], to_node_id=tn["node_id"],
                from_port=conn.get("from_port", auto_from), to_port=conn.get("to_port", auto_to), style=style_c,
                **({"label": top_cond, "sublabel": bot_cond} if top_cond and bot_cond else ({"label": single_cond} if single_cond else ({"label": conn["label"]} if conn.get("label") else {}))),
                **({"sublabel": conn["sublabel"]} if (not top_cond and not bot_cond and conn.get("sublabel")) else {}),
                **({"bend_mm": conn["bend_mm"]} if "bend_mm" in conn else {}),
                evidence_type=evidence_type))
    if flow.get("zones"):
        zones = []
        for zone in flow["zones"]:
            zx, zy = float(zone.get("x", 0.03)), float(zone.get("y", 0.03))
            zw, zh = float(zone.get("w", 0.25)), float(zone.get("h", 0.25))
            if 0 <= zx <= 1: zx *= canvas["width"]
            if 0 <= zy <= 1: zy *= canvas["height"]
            if 0 < zw <= 1: zw *= canvas["width"]
            if 0 < zh <= 1: zh *= canvas["height"]
            zw = min(zw, canvas["width"])
            zh = min(zh, canvas["height"])
            zx = max(0.0, min(zx, canvas["width"] - zw))
            zy = max(0.0, min(zy, canvas["height"] - zh))
            zones.append(dict(id=zone["id"], title=zone.get("title", ""), x_mm=zx, y_mm=zy, w_mm=zw, h_mm=zh,
                style=zone.get("style", "solid"), fill=zone.get("fill", "#F8FAFC"), border=zone.get("border", "#CBD5E1"), dashed=bool(zone.get("dashed", False))))
        ir["layout"]["zones"] = zones
    if explicit_z or layout_mode == "free_canvas":
        ir["layout"].setdefault("overlays", [])
    top = max(n.get("z_index", i) for i, n in enumerate(ir["layout"]["nodes"])) + 1
    overlays = flow.get("overlays", [])
    refs = {s.get("id",str(i+1)):n["node_id"] for i,(s,n) in enumerate(zip(steps,
            (n for n in ir["layout"]["nodes"] if n["kind"]=="scene_group")))}
    from sci_fig.compositor.canvas_layout import layer_rects
    wanted = {refs[v["ref"]] for m in overlays for v in m.values()
              if isinstance(v,dict) and isinstance(v.get("ref"),str) and v["ref"] in refs}
    rects = layer_rects(ir,data_dir or flow_path.parent,wanted=wanted) if wanted else {}
    if anchor_provenance:
        ir.setdefault("provenance", {})["anchor_sidecars"] = anchor_provenance
    auto_ids = set()
    locked_ids = set()
    for i, item in enumerate(overlays):
        ir["layout"].setdefault("overlays", []).append(
            _canvas_element(
                item,
                canvas,
                i,
                top + i,
                refs,
                rects,
                auto_ids=auto_ids,
                locked_ids=locked_ids,
                step_anchors=step_anchors,
            )
        )
    if auto_ids or autofix:
        from sci_fig.compositor.auto_layout import solve_canvas_overlays
        report = solve_canvas_overlays(
            ir,
            data_dir or flow_path.parent,
            auto_ids=auto_ids,
            locked_ids=locked_ids,
            autofix=autofix,
            journal=journal,
        )
        if solver_report is not None:
            solver_report.update(report)
    return ir


def compile_flow_spec(flow, path, out, quality, style, changes, samples, paper_style, *,
                      autofix=False, write_back=False, journal="nature_double", dpi: int | None = None):
    """Compile the same IR for contact-sheet previews and full publication builds."""
    embed_paper_style(flow, path, paper_style)
    if style:
        flow["style"] = style
    for edit in changes:
        if edit.partition("=")[0] in ("finish", "lighting", "journal_style", "style", "layout", "card_bg", "card_border"):
            key, value = parse_change(edit)
            flow[key] = value
            continue
        step_id, sep, change = edit.partition(".")
        if not sep or not step_id.isdigit() or not 1 <= int(step_id) <= len(flow["steps"]):
            raise ValueError("Use --set 1.condition=... or --set 2.shell.thickness=0.1")
        step = flow["steps"][int(step_id)-1]
        field, _, value = change.partition("=")
        if field in ("name", "condition", "arrow"):
            if not value:
                raise ValueError("Missing step value")
            if field == "arrow" and value not in ("solid", "dashed", "none"):
                raise ValueError("Use solid, dashed or none for outgoing arrows")
            step[field] = value
        else:
            key, parsed = parse_change(change)
            step.setdefault("set", {})[key] = parsed
    resolved = []
    for key, choices, default in (("layout", FLOW_LAYOUTS, "row"), ("journal_style", JOURNAL_STYLES, "advanced_materials")):
        value = flow.get(key, default)
        if value not in choices:
            raise ValueError("Invalid flow layout or journal_style" + choice_hint(key, value, choices))
    solver_report = {}
    ir = flow_to_ir(
        flow, path, data_dir=out, resolved_steps=resolved,
        autofix=autofix, journal=journal, solver_report=solver_report,
    )
    eff_dpi = 300
    try:
        from sci_fig.validation.publication_audit import resolve_journal_preset

        eff_dpi = max(eff_dpi, int(resolve_journal_preset(journal).get("min_dpi", 300)))
    except ValueError:
        pass
    if dpi is not None:
        eff_dpi = max(eff_dpi, int(dpi))
    ir["meta"]["dpi"] = eff_dpi
    result = compile_spec(ir, out, quality, samples)
    if solver_report:
        result["autofix"] = solver_report
    if write_back and path is not None and Path(path).is_file():
        from sci_fig.compositor.auto_layout import write_back_resolved_yaml
        result["write_back"] = write_back_resolved_yaml(
            Path(path), resolved, ir["layout"].get("overlays", []), backup=True,
        )
    return ir, result, {**flow, "steps": resolved}


def build_flow(path: Path, out: Path, quality="final", style=None, changes=(), samples=None,
               paper_style=None, *, _spec=None, _reverted_from=None, debug_grid=False,
               autofix=False, write_back=False, journal="nature_double",
               fast_preview: bool | None = None, dpi: int | None = None):
    flow = load_flow_spec(path) if _spec is None else _spec
    changes = tuple(changes)
    ir, result, snapshot = compile_flow_spec(
        flow, path, out, quality, style, changes, samples, paper_style,
        autofix=autofix, write_back=write_back, journal=journal, dpi=dpi,
    )
    eff_dpi = int(ir.get("meta", {}).get("dpi", 300) or 300)
    # Keep quality="final" strictly isolated on fresh headless Chrome subprocesses.
    # Only preview PNG rasterization may use the persistent CDP fast-preview path.
    eff_fast_preview = False if quality == "final" else (True if fast_preview is None else bool(fast_preview))
    export_figure_project(
        out,
        formats=("png", "pdf"),
        dpi=eff_dpi,
        out_dir=out,
        allow_draft=quality == "preview",
        fast_preview=eff_fast_preview,
    )
    standalone = out/"assets_standalone"
    staged = {}
    for i, group in enumerate(ir["scene_groups"], 1):
        size = resolve_quality_settings(group["camera"], "draft" if quality == "preview" else "publication")["resolution"]
        image = panel_image(ir, out, group, size)
        staged[standalone/f"step_{i:02}.png"] = png(image)
    saved = out/"flow_spec.json"
    if _reverted_from or path.resolve() != saved.resolve() or (out/".history/index.json").is_file():
        staged[saved] = json.dumps(snapshot, ensure_ascii=False, indent=2).encode()
    png_path = out / f"figure_{eff_dpi}dpi.png"
    staged[out/"figure.png"] = png_path.read_bytes()
    with Image.open(png_path) as image:
        if debug_grid:
            from sci_fig.compositor.canvas_layout import debug_grid as draw_grid
            draw_grid(image,ir,snapshot["steps"],out)
            result["debug_grid"] = str(out/"debug_grid.jpg")
        result["rev"] = commit_build(out, staged, snapshot, result, image, kind="flow", quality=quality,
                                     changes=changes, samples=samples, reverted_from=_reverted_from)
    return {**result, "assets_standalone": str(standalone), "png": str(out/"figure.png"), "pdf": str(out/"figure.pdf")}
