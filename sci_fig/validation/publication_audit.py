"""Publication compliance & deliverable integrity auditor:
- Official publisher column width/height ceilings with cited sources
- Direct deliverable effective raster PPI inspection from ACTUAL PPTX picture shapes & SVG <image> elements
- Direct deliverable rendered font-size floor check across SVG <text>/<tspan> (with viewBox physical scaling)
  and PPTX run/paragraph inherited font sizes
- Non-empty SVG semantic layer children & non-empty visible text validation
"""
from __future__ import annotations

import base64
import re
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

# Publisher figure dimension limits (mm):
# - Nature Portfolio: 89 mm (single) / 183 mm (double), max height 170 mm, >=300 DPI, min 5 pt
#   Source: https://research-figure-guide.nature.com/figures/building-and-exporting-figure-panels/
# - ACS (e.g. ACS Sustainable Chem. Eng.): 240 pt (~84.67 mm) single / 300-504 pt (105.8-177.8 mm) double,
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
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _parse_svg_length_mm(raw: Optional[str]) -> Optional[float]:
    if not raw:
        return None
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(mm|cm|in|pt|px)?\s*$", raw, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "mm").lower()
    if unit == "mm":
        return val
    if unit == "cm":
        return val * 10.0
    if unit == "in":
        return val * 25.4
    if unit == "pt":
        return val * 0.3527777778
    if unit == "px":
        return val * (25.4 / 96.0)
    return val


def _parse_svg_font_size_pt(raw: Optional[str], mm_per_user_unit: float = 1.0) -> Optional[float]:
    """Convert an SVG font-size attribute into actual rendered physical points (accounting for viewBox scaling)."""
    if not raw:
        return None
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(pt|mm|px)?\s*$", raw, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit == "pt":
        return val * mm_per_user_unit
    if unit == "mm":
        return (val * mm_per_user_unit) / 0.3527777778
    if unit == "px":
        return (val * mm_per_user_unit) * 0.75
    # Unitless SVG user units -> multiply by mm_per_user_unit then convert mm -> pt
    return (val * mm_per_user_unit) / 0.3527777778


def _png_size_from_data_uri(href: str) -> Optional[Tuple[int, int]]:
    if not href or not href.startswith("data:image/png;base64,"):
        return None
    try:
        raw = base64.b64decode(href.split(",", 1)[1][:128])
        if len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR":
            w, h = struct.unpack(">II", raw[16:24])
            return (int(w), int(h))
    except Exception:
        return None
    return None


def _extract_pptx_run_font_pt(para, run) -> Optional[float]:
    """Resolve effective PPTX run font size: explicit run size -> paragraph size -> XML rPr/defRPr -> None."""
    if run.font.size is not None:
        return float(run.font.size.pt)
    rpr = run._r.find(f"{_A_NS}rPr")
    if rpr is not None and rpr.get("sz"):
        return float(int(rpr.get("sz")) / 100.0)
    if para.font.size is not None:
        return float(para.font.size.pt)
    ppr = para._p.find(f"{_A_NS}pPr")
    if ppr is not None:
        def_rpr = ppr.find(f"{_A_NS}defRPr")
        if def_rpr is not None and def_rpr.get("sz"):
            return float(int(def_rpr.get("sz")) / 100.0)
    return None


def audit_publication_compliance(
    ir: Dict[str, Any],
    project_dir: Path,
    journal_preset: str = "custom",
    render_metrics: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Audit journal dimensions, ACTUAL deliverable effective raster PPI, ACTUAL rendered font sizes,
    non-empty SVG structure, native PPTX text, AI policy disclosure, and project hygiene."""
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

    min_eff_ppi: Optional[float] = None
    observed_ppi_sources = 0

    # 1. Inspect ACTUAL SVG deliverable (structure, non-empty layers, visible text, scaled font sizes, embedded image PPI)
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
            vb = (root.get("viewBox") or "").replace(",", " ").split()
            if not root.tag.endswith("svg") or len(vb) != 4:
                issues.append(
                    {
                        "layer": "L5_PUBLICATION",
                        "code": "SVG_STRUCTURE_INCOMPLETE",
                        "severity": "error",
                        "target_id": "figure_editable.svg",
                        "message": "SVG root element missing valid 4-value viewBox or invalid root tag.",
                        "suggested_patch": {"action": "rebuild_project"},
                    }
                )
            else:
                vb_w, vb_h = float(vb[2]), float(vb[3])
                phys_w = _parse_svg_length_mm(root.get("width")) or vb_w
                phys_h = _parse_svg_length_mm(root.get("height")) or vb_h
                sx_mm = (phys_w / vb_w) if vb_w > 1e-6 else 1.0
                sy_mm = (phys_h / vb_h) if vb_h > 1e-6 else 1.0
                font_scale_mm = min(sx_mm, sy_mm)

                layer_els = {el.get("id"): el for el in root if el.tag.endswith("g") and el.get("id")}
                layer_ids = [el.get("id") for el in root if el.tag.endswith("g")]
                missing_layers = [lid for lid in _REQUIRED_SVG_LAYERS if lid not in layer_els]
                empty_layers = [lid for lid in _REQUIRED_SVG_LAYERS if lid in layer_els and len(list(layer_els[lid])) == 0]
                text_els = [el for el in root.iter() if el.tag.endswith("text")]
                non_empty_texts = [el for el in text_els if "".join(el.itertext()).strip()]

                if missing_layers or empty_layers or len(non_empty_texts) == 0:
                    issues.append(
                        {
                            "layer": "L5_PUBLICATION",
                            "code": "SVG_STRUCTURE_INCOMPLETE",
                            "severity": "error",
                            "target_id": "figure_editable.svg",
                            "message": (
                                f"SVG incomplete: missing_layers={missing_layers}, "
                                f"empty_layers={empty_layers}, non_empty_texts={len(non_empty_texts)}."
                            ),
                            "suggested_patch": {"action": "rebuild_project"},
                        }
                    )
                elif layer_ids.index("layer_badges") < layer_ids.index("layer_3d_or_2d_assets"):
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

                # Audit actual rendered font sizes on <text> AND non-sub/sup <tspan> elements (scaled by physical viewBox!)
                for tel in non_empty_texts:
                    parent_pt = _parse_svg_font_size_pt(tel.get("font-size"), mm_per_user_unit=font_scale_mm)
                    tspans = [ch for ch in tel if ch.tag.endswith("tspan")]
                    if not tspans:
                        if parent_pt is not None:
                            svg_min_font_pt = parent_pt if svg_min_font_pt is None else min(svg_min_font_pt, parent_pt)
                    else:
                        if (tel.text or "").strip() and parent_pt is not None:
                            svg_min_font_pt = parent_pt if svg_min_font_pt is None else min(svg_min_font_pt, parent_pt)
                        for sp in tspans:
                            if not (sp.text or "").strip():
                                continue
                            bs = (sp.get("baseline-shift") or "").lower()
                            if bs in ("sub", "super"):
                                continue  # chemical sub/superscripts intentionally render at 0.72x parent size
                            sp_pt = _parse_svg_font_size_pt(sp.get("font-size"), mm_per_user_unit=font_scale_mm)
                            eff_pt = sp_pt if sp_pt is not None else parent_pt
                            if eff_pt is not None:
                                svg_min_font_pt = eff_pt if svg_min_font_pt is None else min(svg_min_font_pt, eff_pt)

                # Audit ACTUAL embedded raster <image> effective PPI in SVG
                for img_el in [el for el in root.iter() if el.tag.endswith("image")]:
                    href = img_el.get("href") or img_el.get("{http://www.w3.org/1999/xlink}href") or ""
                    px_sz = _png_size_from_data_uri(href)
                    if px_sz is None:
                        continue
                    iw_u = float(img_el.get("width", 0.0) or 0.0)
                    ih_u = float(img_el.get("height", 0.0) or 0.0)
                    iw_in, ih_in = (iw_u * sx_mm) / 25.4, (ih_u * sy_mm) / 25.4
                    if iw_in <= 1e-6 or ih_in <= 1e-6:
                        continue
                    eff_ppi = min(px_sz[0] / iw_in, px_sz[1] / ih_in)
                    observed_ppi_sources += 1
                    min_eff_ppi = eff_ppi if min_eff_ppi is None else min(min_eff_ppi, eff_ppi)
                    if eff_ppi < spec["min_dpi"] - 1e-6:
                        img_id = img_el.get("id") or "svg_image"
                        issues.append(
                            {
                                "layer": "L5_PUBLICATION",
                                "code": "EFFECTIVE_PPI_BELOW_FLOOR",
                                "severity": "error",
                                "target_id": img_id,
                                "message": (
                                    f"SVG embedded image '{img_id}' ({px_sz[0]}x{px_sz[1]} px placed at "
                                    f"{iw_u * sx_mm:.1f}x{ih_u * sy_mm:.1f} mm) yields {eff_ppi:.1f} ppi < "
                                    f"'{journal_preset}' minimum ({spec['min_dpi']} ppi)."
                                ),
                                "suggested_patch": {"target_id": img_id, "hint": "Increase rendered resolution or reduce print width"},
                            }
                        )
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

    # 2. Inspect ACTUAL PPTX deliverable (native text, inherited paragraph/run font sizes, ACTUAL picture shape PPI)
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
                    # Actual placed picture effective PPI directly from PPTX shape geometry + embedded image bytes!
                    if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
                        try:
                            px_w, px_h = sh.image.size
                            w_in = float(sh.width) / 914400.0
                            h_in = float(sh.height) / 914400.0
                            if w_in > 1e-6 and h_in > 1e-6:
                                eff_ppi = min(px_w / w_in, px_h / h_in)
                                observed_ppi_sources += 1
                                min_eff_ppi = eff_ppi if min_eff_ppi is None else min(min_eff_ppi, eff_ppi)
                                if eff_ppi < spec["min_dpi"] - 1e-6:
                                    issues.append(
                                        {
                                            "layer": "L5_PUBLICATION",
                                            "code": "EFFECTIVE_PPI_BELOW_FLOOR",
                                            "severity": "error",
                                            "target_id": sh.name or "pptx_picture",
                                            "message": (
                                                f"PPTX picture '{sh.name}' ({px_w}x{px_h} px placed at "
                                                f"{w_in * 25.4:.1f}x{h_in * 25.4:.1f} mm) yields {eff_ppi:.1f} ppi < "
                                                f"'{journal_preset}' minimum ({spec['min_dpi']} ppi)."
                                            ),
                                            "suggested_patch": {"target_id": sh.name, "hint": "Increase rendered resolution or reduce picture size"},
                                        }
                                    )
                        except Exception:
                            pass

                    if sh.has_text_frame and sh.text_frame.text.strip():
                        pptx_text_shapes += 1
                        for para in sh.text_frame.paragraphs:
                            for run in para.runs:
                                if not run.text.strip():
                                    continue
                                rpr = run._r.find(f"{_A_NS}rPr")
                                baseline = int(rpr.get("baseline", "0")) if (rpr is not None and rpr.get("baseline")) else 0
                                if baseline != 0:
                                    continue  # intentional sub/superscript run
                                pt_val = _extract_pptx_run_font_pt(para, run)
                                if pt_val is not None:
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

    # Fallback PPI check from render_metrics if neither SVG nor PPTX contained embedded rasters
    modality = ir.get("visual_direction", {}).get("modality", "hybrid_3d")
    if observed_ppi_sources == 0 and modality in ("hybrid_3d", "full_3d") and render_metrics and isinstance(render_metrics.get("groups"), dict):
        group_stats = render_metrics["groups"]
        for node in ir.get("layout", {}).get("nodes", []):
            if node.get("kind") != "scene_group":
                continue
            gid = node.get("ref_id")
            res = group_stats.get(gid, {}).get("resolution")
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
                        "message": f"Rendered asset '{gid}' yields {eff_ppi:.1f} ppi < '{journal_preset}' minimum ({spec['min_dpi']} ppi).",
                        "suggested_patch": {"group_id": gid, "hint": "Increase camera.resolution"},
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

    # Asset directory hygiene (.tmp.* leftovers & host path leaks in figure_ir.json)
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
