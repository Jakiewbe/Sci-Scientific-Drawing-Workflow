"""Publication compliance & deliverable integrity auditor:
- Official publisher column width/height ceilings with cited sources
- Real effective raster PPI check (actual PNG pixel resolution / physical panel width in inches)
- Real rendered font-size floor check across SVG & PPTX deliverables
- Non-empty SVG semantic layer structure + native PPTX text + hygiene checks
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from pptx import Presentation

# Publisher figure dimension limits (mm):
# - Nature Portfolio: 89 mm (single) / 183 mm (double), max height 170 mm, >=300 DPI, min 5 pt
#   Source: https://research-figure-guide.nature.com/figures/building-and-exporting-figure-panels/
# - ACS (e.g. ACS Sustainable Chem. Eng.): 240 pt (~84.67 mm) single / 504 pt (~177.8 mm) double,
#   max height 660 pt (~232.83 mm) including caption, >=300 DPI
#   Source: https://researcher-resources.acs.org/publish/author_guidelines?coden=ascecg
# - Science / IEEE: typical journal column ceilings (verify exact target journal author instructions)
JOURNAL_PRESETS: Dict[str, Dict[str, Any]] = {
    "nature_single": {"max_width_mm": 89.0, "max_height_mm": 170.0, "min_dpi": 300, "min_font_pt": 5.0, "rec_font_pt": 7.0},
    "nature_double": {"max_width_mm": 183.0, "max_height_mm": 170.0, "min_dpi": 300, "min_font_pt": 5.0, "rec_font_pt": 7.0},
    "acs_single": {"max_width_mm": 84.67, "max_height_mm": 232.83, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "acs_double": {"max_width_mm": 177.8, "max_height_mm": 232.83, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "science_single": {"max_width_mm": 55.0, "max_height_mm": 230.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "science_double": {"max_width_mm": 175.0, "max_height_mm": 230.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
    "ieee_single": {"max_width_mm": 88.9, "max_height_mm": 240.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 8.0},
    "ieee_double": {"max_width_mm": 181.9, "max_height_mm": 240.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 8.0},
    "custom": {"max_width_mm": 210.0, "max_height_mm": 297.0, "min_dpi": 300, "min_font_pt": 6.0, "rec_font_pt": 7.0},
}

_REQUIRED_SVG_LAYERS = ("layer_panels", "layer_3d_or_2d_assets", "layer_badges", "layer_labels")


def _parse_svg_font_size_pt(raw: str) -> Optional[float]:
    if not raw:
        return None
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(pt|mm|px)?\s*$", raw, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "mm").lower()
    if unit == "pt":
        return val
    if unit == "mm":
        return val / 0.3527777778
    if unit == "px":
        return val * 0.75
    return val


def audit_publication_compliance(
    ir: Dict[str, Any],
    project_dir: Path,
    journal_preset: str = "custom",
    render_metrics: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Audit journal dimensions, declared & effective raster PPI, rendered font floor,
    AI policy disclosure, and editable SVG/PPTX deliverable integrity."""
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

    # Effective raster PPI check: actual PNG pixel resolution / physical panel placement size in inches!
    min_eff_ppi: Optional[float] = None
    modality = ir.get("visual_direction", {}).get("modality", "hybrid_3d")
    if modality in ("hybrid_3d", "full_3d") and render_metrics and isinstance(render_metrics.get("groups"), dict):
        group_stats = render_metrics["groups"]
        for node in ir.get("layout", {}).get("nodes", []):
            if node.get("kind") != "scene_group":
                continue
            gid = node.get("ref_id")
            st = group_stats.get(gid, {})
            res = st.get("resolution")
            if not res or len(res) != 2:
                continue
            img_side_mm = min(float(node["w_mm"]) - 2.0, float(node["h_mm"]) - 12.0)
            if img_side_mm <= 0:
                continue
            eff_ppi = min(float(res[0]), float(res[1])) / (img_side_mm / 25.4)
            min_eff_ppi = eff_ppi if min_eff_ppi is None else min(min_eff_ppi, eff_ppi)
            if eff_ppi < spec["min_dpi"] - 1e-6:
                issues.append(
                    {
                        "layer": "L5_PUBLICATION",
                        "code": "EFFECTIVE_PPI_BELOW_FLOOR",
                        "severity": "error",
                        "target_id": gid,
                        "message": (
                            f"Rendered asset '{gid}' ({res[0]}x{res[1]} px placed at {img_side_mm:.1f} mm) "
                            f"yields {eff_ppi:.1f} ppi < '{journal_preset}' minimum ({spec['min_dpi']} ppi)."
                        ),
                        "suggested_patch": {
                            "group_id": gid,
                            "hint": f"Increase camera.resolution to >= {int(round(spec['min_dpi'] * img_side_mm / 25.4))} px",
                        },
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

    # Check SVG export integrity, required semantic layers, non-empty content, z-order, and rendered font sizes
    svg_path = project_dir / "figure_editable.svg"
    svg_ok = False
    svg_min_font_pt: Optional[float] = None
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
            if not root.tag.endswith("svg") or not root.get("viewBox"):
                issues.append(
                    {
                        "layer": "L5_PUBLICATION",
                        "code": "SVG_STRUCTURE_INCOMPLETE",
                        "severity": "error",
                        "target_id": "figure_editable.svg",
                        "message": "SVG root element missing viewBox or invalid root tag.",
                        "suggested_patch": {"action": "rebuild_project"},
                    }
                )
            else:
                layer_ids = [el.get("id") for el in root if el.tag.endswith("g")]
                missing_layers = [lid for lid in _REQUIRED_SVG_LAYERS if lid not in layer_ids]
                text_els = [el for el in root.iter() if el.tag.endswith("text")]
                if missing_layers or len(text_els) == 0:
                    issues.append(
                        {
                            "layer": "L5_PUBLICATION",
                            "code": "SVG_STRUCTURE_INCOMPLETE",
                            "severity": "error",
                            "target_id": "figure_editable.svg",
                            "message": f"SVG missing required layers {missing_layers} or has zero text elements ({len(text_els)}).",
                            "suggested_patch": {"action": "rebuild_project"},
                        }
                    )
                else:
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
                    else:
                        svg_ok = True
                for tel in text_els:
                    fpt = _parse_svg_font_size_pt(tel.get("font-size", ""))
                    if fpt is not None:
                        svg_min_font_pt = fpt if svg_min_font_pt is None else min(svg_min_font_pt, fpt)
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

    # Check PPTX export integrity, native editable text runs, and rendered PPTX font sizes
    pptx_path = project_dir / "figure_editable.pptx"
    pptx_text_shapes = 0
    pptx_min_font_pt: Optional[float] = None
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
                for sh in prs.slides[0].shapes:
                    if sh.has_text_frame and sh.text_frame.text.strip():
                        pptx_text_shapes += 1
                        for para in sh.text_frame.paragraphs:
                            for run in para.runs:
                                if run.font.size is not None:
                                    pt_val = float(run.font.size.pt)
                                    pptx_min_font_pt = pt_val if pptx_min_font_pt is None else min(pptx_min_font_pt, pt_val)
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

    # Enforce actual rendered font floor against journal preset min_font_pt
    observed_fonts = [v for v in (svg_min_font_pt, pptx_min_font_pt) if v is not None]
    min_rendered_font = min(observed_fonts) if observed_fonts else None
    if min_rendered_font is not None and min_rendered_font < spec["min_font_pt"] - 0.05:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "FONT_SIZE_BELOW_JOURNAL_FLOOR",
                "severity": "error",
                "target_id": "typography",
                "message": f"Minimum rendered font {min_rendered_font:.2f} pt is below '{journal_preset}' minimum ({spec['min_font_pt']} pt).",
                "suggested_patch": {"constraints.hard.min_font_pt": spec["min_font_pt"]},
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
        "min_effective_ppi": round(min_eff_ppi, 2) if min_eff_ppi is not None else None,
        "min_rendered_font_pt": round(min_rendered_font, 2) if min_rendered_font is not None else None,
        "svg_valid": svg_ok,
        "pptx_native_text_shapes": pptx_text_shapes,
        "stray_tmp_count": len(tmp_files),
    }
    return issues, metrics
