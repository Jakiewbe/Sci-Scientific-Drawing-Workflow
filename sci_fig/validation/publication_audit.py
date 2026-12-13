"""Publication compliance & deliverable integrity auditor:
- Official publisher column width/height ceilings with cited sources
- Recursive PPTX shape walker (supports GROUP shapes, group scaling, picture crop_left/right/top/bottom,
  inherited paragraph/run font sizes, and unreadable picture errors)
- Recursive SVG walker (accumulates transform matrices, parses inline CSS style + attributes, handles
  W3C SVG 2 px==user-unit scaling, nested <tspan>, preserveAspectRatio meet/slice/none, and visibility pruning)
- Shared project assets/ boundary verification (rejects external symlinks/junctions before globbing)
"""
from __future__ import annotations

import base64
import math
import re
import struct
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from sci_fig.validation.render_audit import resolve_project_assets_dir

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
_VISIBLE_GRAPHIC_TAGS = {"rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "image"}
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_TRANSFORM_RE = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_inline_style(style_str: Optional[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not style_str:
        return out
    for part in style_str.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            k, v = k.strip().lower(), v.strip()
            if k:
                out[k] = v
    return out


def _get_svg_prop(el: ET.Element, name: str) -> Optional[str]:
    """Read SVG presentation property with CSS inline style taking precedence over XML attribute."""
    st = _parse_inline_style(el.get("style"))
    if name in st:
        return st[name]
    return el.get(name)


def _is_svg_element_hidden(el: ET.Element) -> bool:
    disp = (_get_svg_prop(el, "display") or "").strip().lower()
    if disp == "none":
        return True
    vis = (_get_svg_prop(el, "visibility") or "").strip().lower()
    if vis in ("hidden", "collapse"):
        return True
    op = _get_svg_prop(el, "opacity")
    if op is not None:
        try:
            if float(op) <= 1e-6:
                return True
        except ValueError:
            pass
    return False


def _mat2_mul(m1: Tuple[float, float, float, float], m2: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
    """Multiply two 2x2 linear matrices stored as (a, b, c, d) = [[a, c], [b, d]]."""
    a1, b1, c1, d1 = m1
    a2, b2, c2, d2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
    )


def _parse_svg_transform_mat2(transform_str: Optional[str]) -> Tuple[float, float, float, float]:
    """Parse SVG transform list into a 2x2 linear matrix (a, b, c, d) = [[a, c], [b, d]]."""
    m = (1.0, 0.0, 0.0, 1.0)
    if not transform_str:
        return m
    for fn, args_str in _TRANSFORM_RE.findall(transform_str):
        nums = [float(x) for x in re.findall(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", args_str)]
        fn_l = fn.lower()
        if fn_l == "matrix" and len(nums) >= 6:
            m = _mat2_mul(m, (nums[0], nums[1], nums[2], nums[3]))
        elif fn_l == "scale" and len(nums) >= 1:
            sx = nums[0]
            sy = nums[1] if len(nums) >= 2 else sx
            m = _mat2_mul(m, (sx, 0.0, 0.0, sy))
        elif fn_l == "rotate" and len(nums) >= 1:
            rad = math.radians(nums[0])
            ca, sa = math.cos(rad), math.sin(rad)
            m = _mat2_mul(m, (ca, sa, -sa, ca))
        elif fn_l == "skewx" and len(nums) >= 1:
            m = _mat2_mul(m, (1.0, 0.0, math.tan(math.radians(nums[0])), 1.0))
        elif fn_l == "skewy" and len(nums) >= 1:
            m = _mat2_mul(m, (1.0, math.tan(math.radians(nums[0])), 0.0, 1.0))
        # translate(...) does not alter linear scale
    return m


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
        return val * (25.4 / 72.0)
    if unit == "px":
        return val * (25.4 / 96.0)
    return val


def _parse_svg_user_length(raw: Optional[str]) -> Optional[float]:
    """Parse an SVG length attribute in local user units (per W3C SVG 2, 1px == 1 user unit)."""
    if not raw:
        return None
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(px|pt|mm|cm|in)?\s*$", raw, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit in ("", "px"):
        return val
    if unit == "pt":
        return val * (96.0 / 72.0)
    if unit == "mm":
        return val * (96.0 / 25.4)
    if unit == "cm":
        return val * (960.0 / 25.4)
    if unit == "in":
        return val * 96.0
    return val


def _parse_svg_font_size_pt(raw: Optional[str], mm_per_user_unit: float) -> Optional[float]:
    """Convert an SVG font-size (unitless, px, pt, mm, cm, in) into physical rendered points.

    Per W3C SVG 2, `px` is identical to unitless SVG user coordinates (`1px == 1 user unit`),
    so `font-size="2.47"` and `font-size="2.47px"` yield identical physical points.
    """
    if not raw:
        return None
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(px|pt|mm|cm|in)?\s*$", raw, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit in ("", "px"):
        return (val * mm_per_user_unit) * (72.0 / 25.4)
    if unit == "pt":
        return val * mm_per_user_unit
    if unit == "mm":
        return (val * mm_per_user_unit) * (72.0 / 25.4)
    if unit == "cm":
        return (val * 10.0 * mm_per_user_unit) * (72.0 / 25.4)
    if unit == "in":
        return val * 72.0 * mm_per_user_unit
    return None


def _png_size_from_data_uri(href: str) -> Optional[Tuple[int, int]]:
    if not href or not href.startswith("data:image/png;base64,"):
        return None
    try:
        raw = base64.b64decode(href.split(",", 1)[1][:128])
        if len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR":
            w, h = struct.unpack(">II", raw[16:24])
            if w > 0 and h > 0:
                return (int(w), int(h))
    except Exception:
        return None
    return None


def _walk_svg_text_nodes(
    el: ET.Element,
    parent_pt: Optional[float],
    in_sub_super: bool,
    mm_per_user_unit: float,
    collected_pts: List[float],
    visible_chunks: List[str],
) -> None:
    """Recursively traverse `<text>` and arbitrarily nested `<tspan>` children respecting visibility,
    CSS `style="font-size:..."`, and `baseline-shift` inheritance."""
    if _is_svg_element_hidden(el):
        return
    bs = (_get_svg_prop(el, "baseline-shift") or "").strip().lower()
    is_sub = in_sub_super or (bs in ("sub", "super"))
    own_pt = _parse_svg_font_size_pt(_get_svg_prop(el, "font-size"), mm_per_user_unit)
    eff_pt = own_pt if own_pt is not None else parent_pt

    if (el.text or "").strip():
        visible_chunks.append(el.text.strip())
        if not is_sub and eff_pt is not None:
            collected_pts.append(eff_pt)

    for child in el:
        ctag = _local_tag(child.tag)
        if ctag == "tspan":
            _walk_svg_text_nodes(child, eff_pt, is_sub, mm_per_user_unit, collected_pts, visible_chunks)
        if (child.tail or "").strip():
            visible_chunks.append(child.tail.strip())
            if not is_sub and eff_pt is not None:
                collected_pts.append(eff_pt)


def _iter_pptx_shapes(
    shapes,
    acc_sx: float = 1.0,
    acc_sy: float = 1.0,
) -> Iterator[Tuple[Any, float, float]]:
    """Recursively yield `(shape, acc_sx, acc_sy)` descending cleanly into PPTX `GROUP` shapes."""
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            gsx, gsy = 1.0, 1.0
            grp_sp_pr = sh._element.find(f"{_P_NS}grpSpPr")
            if grp_sp_pr is not None:
                xfrm = grp_sp_pr.find(f"{_A_NS}xfrm")
                if xfrm is not None:
                    ext = xfrm.find(f"{_A_NS}ext")
                    ch_ext = xfrm.find(f"{_A_NS}chExt")
                    if ext is not None and ch_ext is not None:
                        ecx = int(ext.get("cx", "0") or 0)
                        ecy = int(ext.get("cy", "0") or 0)
                        ccx = int(ch_ext.get("cx", "0") or 0)
                        ccy = int(ch_ext.get("cy", "0") or 0)
                        if ccx > 0 and ecx > 0:
                            gsx = ecx / float(ccx)
                        if ccy > 0 and ecy > 0:
                            gsy = ecy / float(ccy)
            yield from _iter_pptx_shapes(sh.shapes, acc_sx * gsx, acc_sy * gsy)
        else:
            yield (sh, acc_sx, acc_sy)


def _extract_pptx_run_font_pt(para, run) -> Optional[float]:
    """Resolve effective PPTX run font size: run.font -> XML rPr -> para.font -> XML defRPr."""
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
    """Audit journal dimensions, ACTUAL deliverable effective raster PPI (incl. PPTX groups/crops &
    SVG transforms/preserveAspectRatio), ACTUAL rendered font sizes, visible SVG structure, and hygiene."""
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

    # 1. Recursive inspection of ACTUAL SVG deliverable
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
            if _local_tag(root.tag) != "svg" or len(vb) != 4:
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

                layer_els = {el.get("id"): el for el in root if _local_tag(el.tag) == "g" and el.get("id")}
                layer_ids = [el.get("id") for el in root if _local_tag(el.tag) == "g"]
                missing_layers = [lid for lid in _REQUIRED_SVG_LAYERS if lid not in layer_els]

                layer_visible_primitives: Dict[str, int] = {lid: 0 for lid in _REQUIRED_SVG_LAYERS}
                all_visible_texts: List[str] = []
                svg_font_pts: List[float] = []

                def _walk_svg(
                    el: ET.Element,
                    mat2: Tuple[float, float, float, float],
                    active_layer: Optional[str],
                    inherited_font_raw: Optional[str],
                ) -> None:
                    nonlocal min_eff_ppi, observed_ppi_sources
                    if _is_svg_element_hidden(el):
                        return
                    cur_mat = _mat2_mul(mat2, _parse_svg_transform_mat2(el.get("transform")))
                    tag = _local_tag(el.tag)
                    a, b, c, d = cur_mat
                    loc_sx_mm = math.hypot(a * sx_mm, b * sy_mm)
                    loc_sy_mm = math.hypot(c * sx_mm, d * sy_mm)
                    loc_font_mm = min(loc_sx_mm, loc_sy_mm)
                    cur_font_raw = _get_svg_prop(el, "font-size") or inherited_font_raw

                    if tag == "text":
                        t_pts: List[float] = []
                        t_chunks: List[str] = []
                        base_pt = _parse_svg_font_size_pt(inherited_font_raw, loc_font_mm)
                        _walk_svg_text_nodes(el, base_pt, False, loc_font_mm, t_pts, t_chunks)
                        if t_chunks:
                            all_visible_texts.extend(t_chunks)
                            svg_font_pts.extend(t_pts)
                            if active_layer in layer_visible_primitives:
                                layer_visible_primitives[active_layer] += 1
                        return

                    if tag in _VISIBLE_GRAPHIC_TAGS:
                        if active_layer in layer_visible_primitives:
                            layer_visible_primitives[active_layer] += 1
                        if tag == "image":
                            img_id = el.get("id") or "svg_image"
                            href = el.get("href") or el.get("{http://www.w3.org/1999/xlink}href") or ""
                            px_sz = _png_size_from_data_uri(href)
                            iw_u = _parse_svg_user_length(el.get("width"))
                            ih_u = _parse_svg_user_length(el.get("height"))
                            if px_sz is None or iw_u is None or ih_u is None or iw_u <= 0 or ih_u <= 0:
                                issues.append(
                                    {
                                        "layer": "L5_PUBLICATION",
                                        "code": "SVG_IMAGE_UNREADABLE",
                                        "severity": "error",
                                        "target_id": img_id,
                                        "message": f"SVG <image id='{img_id}'> has unreadable PNG data URI or invalid dimensions.",
                                        "suggested_patch": {"target_id": img_id, "hint": "Embed valid PNG image with positive width/height"},
                                    }
                                )
                            else:
                                box_w_mm = iw_u * loc_sx_mm
                                box_h_mm = ih_u * loc_sy_mm
                                par = (el.get("preserveAspectRatio") or "xMidYMid meet").strip().lower()
                                if par.startswith("none"):
                                    rend_w_mm, rend_h_mm = box_w_mm, box_h_mm
                                elif "slice" in par:
                                    fit = max(box_w_mm / float(px_sz[0]), box_h_mm / float(px_sz[1]))
                                    rend_w_mm, rend_h_mm = px_sz[0] * fit, px_sz[1] * fit
                                else:  # default SVG `meet`
                                    fit = min(box_w_mm / float(px_sz[0]), box_h_mm / float(px_sz[1]))
                                    rend_w_mm, rend_h_mm = px_sz[0] * fit, px_sz[1] * fit
                                iw_in, ih_in = rend_w_mm / 25.4, rend_h_mm / 25.4
                                if iw_in > 1e-6 and ih_in > 1e-6:
                                    eff_ppi = min(px_sz[0] / iw_in, px_sz[1] / ih_in)
                                    observed_ppi_sources += 1
                                    min_eff_ppi = eff_ppi if min_eff_ppi is None else min(min_eff_ppi, eff_ppi)
                                    if eff_ppi < spec["min_dpi"] - 1e-6:
                                        issues.append(
                                            {
                                                "layer": "L5_PUBLICATION",
                                                "code": "EFFECTIVE_PPI_BELOW_FLOOR",
                                                "severity": "error",
                                                "target_id": img_id,
                                                "message": (
                                                    f"SVG embedded image '{img_id}' ({px_sz[0]}x{px_sz[1]} px rendered at "
                                                    f"{rend_w_mm:.1f}x{rend_h_mm:.1f} mm) yields {eff_ppi:.1f} ppi < "
                                                    f"'{journal_preset}' minimum ({spec['min_dpi']} ppi)."
                                                ),
                                                "suggested_patch": {"target_id": img_id, "hint": "Increase rendered resolution or reduce print width"},
                                            }
                                        )
                        return

                    if tag == "defs":
                        return

                    for child in el:
                        next_layer = active_layer
                        if el is root and _local_tag(child.tag) == "g" and child.get("id") in layer_visible_primitives:
                            next_layer = child.get("id")
                        _walk_svg(child, cur_mat, next_layer, cur_font_raw)

                _walk_svg(root, (1.0, 0.0, 0.0, 1.0), None, None)

                empty_layers = [lid for lid in _REQUIRED_SVG_LAYERS if lid in layer_els and layer_visible_primitives[lid] == 0]
                if missing_layers or empty_layers or len(all_visible_texts) == 0:
                    issues.append(
                        {
                            "layer": "L5_PUBLICATION",
                            "code": "SVG_STRUCTURE_INCOMPLETE",
                            "severity": "error",
                            "target_id": "figure_editable.svg",
                            "message": (
                                f"SVG incomplete: missing_layers={missing_layers}, "
                                f"empty_or_hidden_layers={empty_layers}, visible_texts={len(all_visible_texts)}."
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

                if svg_font_pts:
                    svg_min_font_pt = min(svg_font_pts)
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

    # 2. Recursive inspection of ACTUAL PPTX deliverable (GROUP shapes, picture crops, inherited font sizes)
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
                for sh, acc_sx, acc_sy in _iter_pptx_shapes(prs.slides[0].shapes):
                    if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
                        try:
                            px_w, px_h = sh.image.size
                            crop_l = float(getattr(sh, "crop_left", 0.0) or 0.0)
                            crop_r = float(getattr(sh, "crop_right", 0.0) or 0.0)
                            crop_t = float(getattr(sh, "crop_top", 0.0) or 0.0)
                            crop_b = float(getattr(sh, "crop_bottom", 0.0) or 0.0)
                            vis_px_w = px_w * (1.0 - crop_l - crop_r)
                            vis_px_h = px_h * (1.0 - crop_t - crop_b)
                            w_in = (float(sh.width) * acc_sx) / 914400.0
                            h_in = (float(sh.height) * acc_sy) / 914400.0
                            if vis_px_w <= 0 or vis_px_h <= 0 or w_in <= 1e-6 or h_in <= 1e-6:
                                raise ValueError(
                                    f"Invalid visible picture dimensions ({vis_px_w}x{vis_px_h} px in {w_in:.3f}x{h_in:.3f} in)"
                                )
                            eff_ppi = min(vis_px_w / w_in, vis_px_h / h_in)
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
                                            f"PPTX picture '{sh.name}' ({vis_px_w:.0f}x{vis_px_h:.0f} visible px placed at "
                                            f"{w_in * 25.4:.1f}x{h_in * 25.4:.1f} mm) yields {eff_ppi:.1f} ppi < "
                                            f"'{journal_preset}' minimum ({spec['min_dpi']} ppi)."
                                        ),
                                        "suggested_patch": {"target_id": sh.name, "hint": "Increase rendered resolution or reduce picture/crop scale"},
                                    }
                                )
                        except Exception as pic_exc:
                            issues.append(
                                {
                                    "layer": "L5_PUBLICATION",
                                    "code": "PPTX_IMAGE_UNREADABLE",
                                    "severity": "error",
                                    "target_id": sh.name or "pptx_picture",
                                    "message": f"PPTX picture '{sh.name}' failed resolution/image audit: {pic_exc}",
                                    "suggested_patch": {"target_id": sh.name, "hint": "Rebuild PPTX with valid embedded PNG"},
                                }
                            )

                    if sh.has_text_frame and sh.text_frame.text.strip():
                        pptx_text_shapes += 1
                        for para in sh.text_frame.paragraphs:
                            for run in para.runs:
                                if not run.text.strip():
                                    continue
                                rpr = run._r.find(f"{_A_NS}rPr")
                                baseline = int(rpr.get("baseline", "0")) if (rpr is not None and rpr.get("baseline")) else 0
                                if baseline != 0:
                                    continue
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

    # Fallback PPI check from render_metrics ONLY when neither deliverable provided embedded rasters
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

    # Shared project assets/ boundary check BEFORE enumerating *.tmp.* (prevents external symlink/junction listing!)
    safe_assets = resolve_project_assets_dir(project_dir)
    tmp_files: List[str] = []
    if safe_assets is None:
        issues.append(
            {
                "layer": "L5_PUBLICATION",
                "code": "ASSET_DIR_OUT_OF_BOUNDS",
                "severity": "error",
                "target_id": "assets/",
                "message": "Project assets/ directory is a symlink or junction pointing outside project directory.",
                "suggested_patch": {"action": "replace_external_assets_link_with_local_directory"},
            }
        )
    elif safe_assets.is_dir():
        tmp_files = sorted(p.name for p in safe_assets.glob("*.tmp.*"))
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
