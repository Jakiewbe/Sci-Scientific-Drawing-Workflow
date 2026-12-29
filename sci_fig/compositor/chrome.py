"""Single-source node chrome & layout geometry resolver shared by layout guards,
anchor projection, SVG rendering, and PPTX rendering.

Guarantees:
- `legacy_card` produces bit-exact identical geometry to Phase 1-6.
- `nature`, `science`, and `minimal` unlock frameless / clean-panel / panel-letter /
  compact-chip / glyph publication layouts while preserving 3-tier scientific evidence
  machine auditability (`data-evidence-tier`) and hard collision checks.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from sci_fig.compositor.chem_text import parse_rich_runs

STYLE_PROFILES = ("legacy_card", "nature", "science", "minimal", "advanced_materials")
CHROME_KINDS = ("card", "frame", "none", "underline", "loupe")
NUMBERING_KINDS = ("step", "panel_letter", "none")
EVIDENCE_DISPLAY_KINDS = ("stamp", "chip", "glyph", "none")
ASSET_FIT_KINDS = ("square", "fill")
LABEL_POSITIONS = ("bottom", "top", "none")

PROFILE_DEFAULTS: Dict[str, Dict[str, str]] = {
    "legacy_card": {
        "chrome": "card",
        "numbering": "step",
        "evidence_display": "stamp",
        "asset_fit": "square",
        "label_position": "bottom",
    },
    "nature": {
        "chrome": "none",
        "numbering": "panel_letter",
        "evidence_display": "chip",
        "asset_fit": "fill",
        "label_position": "bottom",
    },
    "science": {
        "chrome": "frame",
        "numbering": "panel_letter",
        "evidence_display": "chip",
        "asset_fit": "fill",
        "label_position": "top",
    },
    "minimal": {
        "chrome": "underline",
        "numbering": "panel_letter",
        "evidence_display": "glyph",
        "asset_fit": "fill",
        "label_position": "bottom",
    },
    "advanced_materials": {
        "chrome": "none",
        "numbering": "panel_letter",
        "evidence_display": "none",
        "asset_fit": "fill",
        "label_position": "none",
    },
}

EVIDENCE_CHIP_TEXT: Dict[str, str] = {
    "data_derived": "D",
    "schematic": "S",
    "hypothetical": "H?",
}


def default_panel_letter(step_idx: int, style_profile: str) -> str:
    idx = max(0, int(step_idx) - 1)
    ch = chr(ord("a") + (idx % 26))
    return ch.upper() if style_profile == "science" else ch


def resolve_node_style(node: Dict[str, Any], style_profile: str = "legacy_card") -> Dict[str, Any]:
    prof = style_profile if style_profile in PROFILE_DEFAULTS else "legacy_card"
    base = dict(PROFILE_DEFAULTS[prof])
    override = node.get("style")
    if isinstance(override, dict):
        for k in (
            "chrome",
            "numbering",
            "panel_letter",
            "evidence_display",
            "asset_fit",
            "bg_color",
            "border_color",
            "font_size_pt",
            "font_family",
            "label_position",
        ):
            if k in override and override[k] is not None:
                base[k] = override[k]
    base["style_profile"] = prof
    return base


def resolve_node_chrome(
    node: Dict[str, Any],
    style_profile: str,
    step_idx: int,
    tier: str,
    *,
    camera_aspect: Optional[float] = None,
    is_vector: bool = False,
    image_params=None,
) -> Dict[str, Any]:
    """Resolve exact mm geometry for a `scene_group` node across SVG, PPTX, anchors & guards."""
    x = float(node["x_mm"])
    y = float(node["y_mm"])
    w = float(node["w_mm"])
    h = float(node["h_mm"])
    st = resolve_node_style(node, style_profile)
    chrome = st["chrome"]
    numbering = st["numbering"]
    ev_disp = st["evidence_display"]
    asset_fit = st["asset_fit"]
    label_pos = st["label_position"]
    has_label = bool(node.get("label")) or bool(node.get("sublabel"))
    inline_top_header = (
        label_pos == "top"
        and numbering == "panel_letter"
        and style_profile == "science"
        and not node.get("sublabel")
    )

    cam_ar = float(camera_aspect) if (camera_aspect is not None and float(camera_aspect) > 1e-6) else 1.0
    is_non_square_3d = (not is_vector) and abs(cam_ar - 1.0) > 1e-4

    # Legacy exact formula (must remain bit-exact for Phase 1-6 square 1:1 renders)
    is_legacy_geom = (
        style_profile == "legacy_card"
        and asset_fit == "square"
        and label_pos == "bottom"
        and numbering == "step"
        and ev_disp == "stamp"
        and not is_non_square_3d
    )
    if is_legacy_geom:
        img_side = min(w - 2.0, h - 12.0)
        img_x = x + (w - img_side) * 0.5
        img_y = y + 1.0
        img_w = img_side
        img_h = img_side
        num_bbox: Optional[Tuple[float, float, float, float]] = (x + 1.1, y + 1.1, x + 5.7, y + 5.7)
        ev_w = 13.5 if tier != "data_derived" else 9.0
        ev_x, ev_y = x + w - ev_w - 1.2, y + 1.3
        ev_bbox: Optional[Tuple[float, float, float, float]] = (ev_x, ev_y, ev_x + ev_w, ev_y + 4.0)
        ly, sy = y + h - 6.8, y + h - 2.4
        lx = x + w * 0.5
        l_anchor = "middle"
        letter_txt = str(step_idx)
    else:
        pad_x = 1.6 if chrome in ("frame", "card") else 0.8
        top_pad = 1.2
        bot_pad = 1.2
        lbl_txt = str(node.get("label") or "")
        sub_txt = str(node.get("sublabel") or "")
        lbl_runs = parse_rich_runs(lbl_txt) if lbl_txt else []
        sub_runs = parse_rich_runs(sub_txt) if sub_txt else []
        lbl_has_sub = any(m == "sub" and s for s, m, _ in lbl_runs)
        sub_has_sub = any(m == "sub" and s for s, m, _ in sub_runs)
        sub_has_super = any(m == "super" and s for s, m, _ in sub_runs)

        sub_bottom_clear = 2.4 if sub_has_sub else 2.2
        lbl_sub_gap = 3.7 if (lbl_has_sub or sub_has_super) else 3.4
        single_lbl_clear = 2.4 if lbl_has_sub else 2.0

        if label_pos == "top" and has_label:
            if inline_top_header:
                top_pad = 6.2
            else:
                top_pad = 12.6 if node.get("sublabel") else 9.4
        elif label_pos == "bottom" and has_label:
            if node.get("sublabel"):
                bot_pad = max(8.4, sub_bottom_clear + lbl_sub_gap + 3.0)
            else:
                bot_pad = max(5.0, single_lbl_clear + 3.0)

        if numbering == "panel_letter":
            top_pad = max(top_pad, 4.8)
            letter_txt = str(st.get("panel_letter") or default_panel_letter(step_idx, style_profile))
            lx_badge = x + (1.4 if chrome in ("frame", "card") else 0.4)
            num_bbox = (lx_badge, y + 0.4, lx_badge + 4.2, y + 4.8)
        elif numbering == "step":
            top_pad = max(top_pad, 5.2)
            letter_txt = str(step_idx)
            num_bbox = (x + 1.1, y + 1.1, x + 5.7, y + 5.7)
        else:
            letter_txt = ""
            num_bbox = None

        if ev_disp == "stamp":
            ev_w = 13.5 if tier != "data_derived" else 9.0
            ev_x, ev_y = x + w - ev_w - 1.2, y + 1.3
            ev_bbox = (ev_x, ev_y, ev_x + ev_w, ev_y + 4.0)
        elif ev_disp == "chip":
            ev_w = 4.6 if tier != "hypothetical" else 5.8
            ev_x, ev_y = x + w - ev_w - (1.2 if chrome in ("frame", "card") else 0.6), y + 0.9
            ev_bbox = (ev_x, ev_y, ev_x + ev_w, ev_y + 3.4)
        elif ev_disp == "none":
            # Pure editorial mode: zero canvas UI pills; machine-auditable data-evidence-tier remains on panel/asset
            ev_bbox = None
        else:
            # glyph: subtle 2.6x2.6 corner cue (non-text visual symbol + data-evidence-tier)
            ev_x, ev_y = x + w - (3.8 if chrome in ("frame", "card") else 3.0), y + 1.0
            ev_bbox = (ev_x, ev_y, ev_x + 2.6, ev_y + 2.6)

        avail_w = max(4.0, w - 2.0 * pad_x)
        avail_h = max(4.0, h - top_pad - bot_pad)
        loupe_circle: Optional[Tuple[float, float, float]] = None
        if chrome == "loupe":
            # Frameless circular crystallographic magnifier ring inscribed cleanly in node
            loupe_r = max(4.0, min(avail_w, avail_h) * 0.48)
            loupe_cx = x + w * 0.5
            loupe_cy = y + top_pad + avail_h * 0.5
            loupe_circle = (loupe_cx, loupe_cy, loupe_r)
            inscribed = loupe_r * 1.88
            if is_vector:
                img_w = inscribed
                img_h = inscribed
            elif cam_ar >= 1.0:
                img_w = inscribed
                img_h = inscribed / cam_ar
            else:
                img_h = inscribed
                img_w = inscribed * cam_ar
            img_x = loupe_cx - img_w * 0.5
            img_y = loupe_cy - img_h * 0.5
        elif asset_fit == "fill":
            if is_vector:
                img_w = avail_w
                img_h = avail_h
                img_x = x + pad_x
                img_y = y + top_pad
            else:
                box_ar = avail_w / avail_h
                if box_ar >= cam_ar:
                    img_h = avail_h
                    img_w = avail_h * cam_ar
                else:
                    img_w = avail_w
                    img_h = avail_w / cam_ar
                img_x = x + (w - img_w) * 0.5
                img_y = y + top_pad + (avail_h - img_h) * 0.5
        elif is_non_square_3d:
            # Never stretch or letterbox a non-square 3D raster inside a square slot
            side = min(avail_w, avail_h)
            if cam_ar >= 1.0:
                img_w = side
                img_h = side / cam_ar
            else:
                img_h = side
                img_w = side * cam_ar
            img_x = x + (w - img_w) * 0.5
            img_y = y + top_pad + (side - img_h) * 0.5
        else:
            side = min(avail_w, avail_h)
            img_w = side
            img_h = side
            img_x = x + (w - side) * 0.5
            img_y = y + top_pad

        if inline_top_header:
            lx = x + 6.4
            ly = y + 4.2
            sy = y + 7.6
            l_anchor = "start"
        elif label_pos == "top":
            lx = x + w * 0.5
            ly = y + 7.5
            sy = y + 11.1
            l_anchor = "middle"
        else:
            lx = x + w * 0.5
            sy = y + h - sub_bottom_clear
            ly = (sy - lbl_sub_gap) if node.get("sublabel") else (y + h - single_lbl_clear)
            l_anchor = "middle"

    if image_params is not None:
        if chrome == "none" and label_pos == "none":
            img_x, img_y, img_w, img_h = x, y, w, h
        if image_params.get("clip") == "circle":
            side = min(img_w, img_h)
            img_x += (img_w-side)/2
            img_y += (img_h-side)/2
            img_w = img_h = side
    if is_legacy_geom:
        loupe_circle = None
    return {
        "style": st,
        "chrome": chrome,
        "numbering": numbering,
        "panel_letter_text": letter_txt,
        "evidence_display": ev_disp,
        "asset_fit": asset_fit,
        "label_position": label_pos,
        "inline_top_header": bool(not is_legacy_geom and inline_top_header),
        "card_bbox": (x, y, x + w, y + h),
        "img_rect": (img_x, img_y, img_w, img_h),
        "loupe_circle": loupe_circle,
        "num_badge_bbox": num_bbox,
        "ev_badge_bbox": ev_bbox,
        "label_x": lx,
        "label_y": ly,
        "sublabel_y": sy,
        "label_anchor": l_anchor,
        "is_legacy_geom": is_legacy_geom,
    }
