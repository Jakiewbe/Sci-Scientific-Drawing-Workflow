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

STYLE_PROFILES = ("legacy_card", "nature", "science", "minimal")
CHROME_KINDS = ("card", "frame", "none", "underline")
NUMBERING_KINDS = ("step", "panel_letter", "none")
EVIDENCE_DISPLAY_KINDS = ("stamp", "chip", "glyph")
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

    # Legacy exact formula (must remain bit-exact for Phase 1-6)
    is_legacy_geom = (
        style_profile == "legacy_card"
        and asset_fit == "square"
        and label_pos == "bottom"
        and numbering == "step"
        and ev_disp == "stamp"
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
        letter_txt = str(step_idx)
    else:
        top_pad = 1.2
        bot_pad = 1.2
        if label_pos == "top" and has_label:
            top_pad = 13.2 if node.get("sublabel") else 9.8
        elif label_pos == "bottom" and has_label:
            bot_pad = 10.5 if node.get("sublabel") else 6.5

        if numbering == "panel_letter":
            top_pad = max(top_pad, 5.2)
            letter_txt = str(st.get("panel_letter") or default_panel_letter(step_idx, style_profile))
            num_bbox = (x + 0.6, y + 0.4, x + 5.0, y + 5.0)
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
            ev_w = 5.4 if tier != "hypothetical" else 6.6
            ev_x, ev_y = x + w - ev_w - 0.8, y + 0.8
            ev_bbox = (ev_x, ev_y, ev_x + ev_w, ev_y + 3.8)
        else:
            # glyph: tiny 3.2x3.2 corner marker (non-text visual symbol + data-evidence-tier)
            ev_x, ev_y = x + w - 4.0, y + 0.8
            ev_bbox = (ev_x, ev_y, ev_x + 3.2, ev_y + 3.2)

        avail_w = max(4.0, w - 2.0)
        avail_h = max(4.0, h - top_pad - bot_pad)
        if asset_fit == "fill":
            # Keep square aspect centered inside available box (3D renders are square 1:1)
            side = min(avail_w, avail_h)
            img_w = side
            img_h = side
            img_x = x + (w - img_w) * 0.5
            img_y = y + top_pad + (avail_h - img_h) * 0.5
        else:
            side = min(avail_w, avail_h)
            img_w = side
            img_h = side
            img_x = x + (w - side) * 0.5
            img_y = y + top_pad

        if label_pos == "top":
            ly = y + 7.4
            sy = y + 11.2
        else:
            ly = y + h - 6.2 if node.get("sublabel") else y + h - 2.6
            sy = y + h - 2.2

    return {
        "style": st,
        "chrome": chrome,
        "numbering": numbering,
        "panel_letter_text": letter_txt,
        "evidence_display": ev_disp,
        "asset_fit": asset_fit,
        "label_position": label_pos,
        "card_bbox": (x, y, x + w, y + h),
        "img_rect": (img_x, img_y, img_w, img_h),
        "num_badge_bbox": num_bbox,
        "ev_badge_bbox": ev_bbox,
        "label_y": ly,
        "sublabel_y": sy,
        "is_legacy_geom": is_legacy_geom,
    }
