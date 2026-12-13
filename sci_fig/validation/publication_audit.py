"""Publication compliance & export integrity auditor (journal presets, DPI, fonts, SVG/PPTX hygiene)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple
from xml.etree import ElementTree as ET

from pptx import Presentation

# Verified publisher column width ceilings (mm) & DPI/font guidelines
JOURNAL_PRESETS: Dict[str, Dict[str, Any]] = {
    "nature_single": {"max_width_mm": 89.0, "max_height_mm": 247.0, "min_dpi": 300, "min_font_pt": 5.0, "rec_font_pt": 7.0},
    "nature_double": {"max_width_mm": 183.0, "max_height_mm": 247.0, "min_dpi": 300, "min_font_pt": 5.0, "rec_font_pt": 7.0},
    "science_single": {"max_width_mm": 55.0, "max_height_mm": 230.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "science_double": {"max_width_mm": 175.0, "max_height_mm": 230.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "acs_single": {"max_width_mm": 82.5, "max_height_mm": 240.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "acs_double": {"max_width_mm": 178.0, "max_height_mm": 240.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "ieee_single": {"max_width_mm": 88.9, "max_height_mm": 240.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 8.0},
    "ieee_double": {"max_width_mm": 181.9, "max_height_mm": 240.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 8.0},
    "custom": {"max_width_mm": 210.0, "max_height_mm": 297.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
}


def audit_publication_compliance(
    ir: Dict[str, Any],
    project_dir: Path,
    journal_preset: str = "custom",
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Audit journal dimensions, DPI, AI policy disclosure, and editable SVG/PPTX export integrity."""
    if journal_preset not in JOURNAL_PRESETS:
        raise ValueError(f"Unknown journal_preset '{journal_preset}'; choose from {sorted(JOURNAL_PRESETS)}")

    spec = JOURNAL_PRESETS[journal_preset]
    issues: List[Dict[str, Any]] = []
    meta = ir.get("meta", {})
    canvas = meta.get("canvas_mm", {})
    w_mm = float(canvas.get("width", 0.0))
    h_mm = float(canvas.get("height", 0.0))
    dpi = int(meta.get("dpi", 0))

    if w_mm > spec["max_width_mm"] + 1e-6:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "JOURNAL_WIDTH_EXCEEDED",
                "severity": "error",
                "target_id": "meta.canvas_mm.width",
                "message": f"Canvas width {w_mm} mm exceeds '{journal_preset}' limit ({spec['max_width_mm']} mm).",
                "suggested_patch": {"meta.canvas_mm.width": spec["max_width_mm"]},
            }
        )
    if h_mm > spec["max_height_mm"] + 1e-6:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "JOURNAL_HEIGHT_EXCEEDED",
                "severity": "error",
                "target_id": "meta.canvas_mm.height",
                "message": f"Canvas height {h_mm} mm exceeds '{journal_preset}' limit ({spec['max_height_mm']} mm).",
                "suggested_patch": {"meta.canvas_mm.height": spec["max_height_mm"]},
            }
        )
    if dpi < spec["min_dpi"]:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "DPI_BELOW_JOURNAL_FLOOR",
                "severity": "error",
                "target_id": "meta.dpi",
                "message": f"Declared DPI {dpi} is below '{journal_preset}' minimum ({spec['min_dpi']} DPI).",
                "suggested_patch": {"meta.dpi": spec["min_dpi"]},
            }
        )

    notice = (ir.get("provenance", {}).get("journal_ai_policy_notice") or "").strip()
    if not notice:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "MISSING_AI_DISCLOSURE_NOTICE",
                "severity": "warning",
                "target_id": "provenance.journal_ai_policy_notice",
                "message": "provenance.journal_ai_policy_notice is empty; include a disclosure reminder for submission.",
                "suggested_patch": {"provenance.journal_ai_policy_notice": "Verify target journal AI-assisted figure disclosure policy before submission."},
            }
        )

    # Check SVG export integrity & z-order
    svg_path = project_dir / "figure_editable.svg"
    svg_ok = False
    if not svg_path.exists():
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "SVG_EXPORT_MISSING",
                "severity": "error",
                "target_id": "figure_editable.svg",
                "message": "Editable SVG deliverable is missing from project directory.",
                "suggested_patch": {"action": "rebuild_project"},
            }
        )
    else:
        try:
            root = ET.fromstring(svg_path.read_text(encoding="utf-8"))
            layer_ids = [el.get("id") for el in root if el.tag.endswith("g")]
            if "layer_badges" in layer_ids and "layer_3d_or_2d_assets" in layer_ids:
                if layer_ids.index("layer_badges") < layer_ids.index("layer_3d_or_2d_assets"):
                    issues.append(
                        {
                            "layer": "L5_PUBLICATION",
                            "code": "SVG_BADGE_ZORDER_INVERTED",
                            "severity": "error",
                            "target_id": "figure_editable.svg",
                            "message": "SVG layer_badges is placed beneath layer_3d_or_2d_assets.",
                            "suggested_patch": {"action": "rebuild_project"},
                        }
                    )
            svg_ok = True
        except Exception as exc:
            issues.append(
                {
                    "layer": "L5_PUBLICATION",
                    "code": "SVG_XML_INVALID",
                    "severity": "error",
                    "target_id": "figure_editable.svg",
                    "message": f"SVG XML parse failure: {exc}",
                    "suggested_patch": {"action": "rebuild_project"},
                }
            )

    # Check PPTX export integrity & native editable text runs
    pptx_path = project_dir / "figure_editable.pptx"
    pptx_text_shapes = 0
    if not pptx_path.exists():
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "PPTX_EXPORT_MISSING",
                "severity": "error",
                "target_id": "figure_editable.pptx",
                "message": "Editable PPTX deliverable is missing from project directory.",
                "suggested_patch": {"action": "rebuild_project"},
            }
        )
    else:
        try:
            prs = Presentation(str(pptx_path))
            if len(prs.slides) > 0:
                pptx_text_shapes = sum(1 for sh in prs.slides[0].shapes if sh.has_text_frame and sh.text_frame.text.strip())
            if pptx_text_shapes == 0:
                issues.append(
                    {
                        "layer": "L5_PUBLICATION",
                        "code": "PPTX_NO_EDITABLE_TEXT",
                        "severity": "error",
                        "target_id": "figure_editable.pptx",
                        "message": "PPTX contains zero native editable text shapes.",
                        "suggested_patch": {"action": "rebuild_project"},
                    }
                )
        except Exception as exc:
            issues.append(
                {
                    "layer": "L5_PUBLICATION",
                    "code": "PPTX_INVALID",
                    "severity": "error",
                    "target_id": "figure_editable.pptx",
                    "message": f"PPTX load failure: {exc}",
                    "suggested_patch": {"action": "rebuild_project"},
                }
            )

    # Check asset directory hygiene (.tmp.* leftovers & host path leaks in figure_ir.json)
    assets_dir = project_dir / "assets"
    tmp_files = sorted(p.name for p in assets_dir.glob("*.tmp.*")) if assets_dir.exists() else []
    if tmp_files:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "STRAY_TMP_ASSETS",
                "severity": "error",
                "target_id": "assets/",
                "message": f"Project assets/ contains stray temporary files: {tmp_files}",
                "suggested_patch": {"action": "clean_tmp_files"},
            }
        )

    ir_file = project_dir / "figure_ir.json"
    if ir_file.exists():
        ir_raw = ir_file.read_text(encoding="utf-8")
        if "C:\\\\" in ir_raw or "D:\\\\" in ir_raw or "/Users/" in ir_raw or "/home/" in ir_raw:
            issues.append(
                {
                    "layer": "L5_PUBLICATION",
                    "code": "HOST_PATH_LEAK_IN_IR",
                    "severity": "error",
                    "target_id": "figure_ir.json",
                    "message": "Persisted figure_ir.json contains host-specific absolute path strings.",
                    "suggested_patch": {"action": "sanitize_render_cache_and_rebuild"},
                }
            )

    metrics = {
        "journal_preset": journal_preset,
        "canvas_mm": [w_mm, h_mm],
        "dpi": dpi,
        "svg_valid": svg_ok,
        "pptx_native_text_shapes": pptx_text_shapes,
        "stray_tmp_count": len(tmp_files),
    }
    return issues, metrics
