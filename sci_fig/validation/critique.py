"""Unified L1-L5 scientific, visual, render, layout, and publication critique orchestrator.

Validates overridden IR against schema_v1 BEFORE calling resolve_ssot_layout so malformed
override types (e.g. ref_id=[], x_mm=null) always return a clean structured FAIL report.
"""
from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from sci_fig.compositor.cache import validate_locks_and_apply_overrides
from sci_fig.ir.ssot import resolve_ssot_layout
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.color_audit import audit_color_semantics
from sci_fig.validation.publication_audit import audit_publication_compliance
from sci_fig.validation.render_audit import audit_rendered_assets
from sci_fig.compositor.chrome import resolve_node_style
from sci_fig.compositor.layout_guard import measure_text_width_mm, segment_intersects_bbox


def _is_num(v: Any) -> bool:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    try:
        return math.isfinite(float(v))
    except (OverflowError, ValueError, TypeError):
        return False


def _audit_layout_bounds(ir: Dict[str, Any]) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    canvas = ir.get("meta", {}).get("canvas_mm", {})
    w_raw, h_raw = canvas.get("width"), canvas.get("height")
    if not _is_num(w_raw) or not _is_num(h_raw):
        return issues
    w, h = float(w_raw), float(h_raw)
    for n in ir.get("layout", {}).get("nodes", []):
        nid = str(n.get("node_id", "<unknown>"))
        vals = (n.get("x_mm"), n.get("y_mm"), n.get("w_mm"), n.get("h_mm"))
        if not all(_is_num(v) for v in vals):
            issues.append(
                {
                    "layer": "L4_LAYOUT",
                    "code": "NODE_INVALID_COORDS",
                    "severity": "error",
                    "target_id": nid,
                    "message": f"Layout node '{nid}' has non-numeric box coordinates: {vals}.",
                    "suggested_patch": {"node_id": nid, "hint": "Provide finite numeric x_mm/y_mm/w_mm/h_mm"},
                }
            )
            continue
        x, y, nw, nh = float(vals[0]), float(vals[1]), float(vals[2]), float(vals[3])
        if x < -1e-6 or y < -1e-6 or x + nw > w + 1e-6 or y + nh > h + 1e-6:
            issues.append(
                {
                    "layer": "L4_LAYOUT",
                    "code": "NODE_OUT_OF_CANVAS",
                    "severity": "error",
                    "target_id": nid,
                    "message": f"Layout node '{nid}' box [{x}, {y}, {x + nw}, {y + nh}] mm exceeds canvas [0, 0, {w}, {h}] mm.",
                    "suggested_patch": {"node_id": nid, "hint": "Clamp x_mm/y_mm/w_mm/h_mm inside canvas margins"},
                }
            )
    return issues


def _node_port(node: Dict[str, Any], port: str) -> tuple[float, float]:
    x, y = float(node.get("x_mm", 0)), float(node.get("y_mm", 0))
    w, h = float(node.get("w_mm", 0)), float(node.get("h_mm", 0))
    if port == "left":
        return (x, y + h / 2)
    if port == "right":
        return (x + w, y + h / 2)
    if port == "top":
        return (x + w / 2, y)
    if port == "bottom":
        return (x + w / 2, y + h)
    return (x + w / 2, y + h / 2)


def _connector_segments(conn: Dict[str, Any], a: Dict[str, Any], b: Dict[str, Any]) -> List[tuple[float, float, float, float]]:
    x1, y1 = _node_port(a, str(conn.get("from_port", "right")))
    x2, y2 = _node_port(b, str(conn.get("to_port", "left")))
    if conn.get("style") == "curved_arrow":
        bend = float(conn.get("bend_mm", -5.5))
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        if abs(y2 - y1) > abs(x2 - x1):
            cx, cy = mx + bend, my
        else:
            cx, cy = mx, my + bend
        pts = [
            ((1 - t) ** 2 * x1 + 2 * (1 - t) * t * cx + t * t * x2,
             (1 - t) ** 2 * y1 + 2 * (1 - t) * t * cy + t * t * y2)
            for t in (j / 12 for j in range(13))
        ]
        return [(pts[j][0], pts[j][1], pts[j + 1][0], pts[j + 1][1]) for j in range(12)]
    return [(x1, y1, x2, y2)]


def _audit_composition(ir: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Small deterministic composition checks for mechanism/free-grid figures."""
    layout = ir.get("layout", {}) if isinstance(ir.get("layout"), dict) else {}
    canvas = ir.get("meta", {}).get("canvas_mm", {})
    width, height = float(canvas.get("width", 0) or 0), float(canvas.get("height", 0) or 0)
    nodes = {n.get("node_id"): n for n in layout.get("nodes", []) if isinstance(n, dict)}
    issues: List[Dict[str, Any]] = []
    if width <= 0 or height <= 0 or not nodes:
        return issues
    scene_nodes = [n for n in nodes.values() if n.get("kind", "scene_group") == "scene_group"]
    is_freeform = layout.get("mode", layout.get("layout_mode")) in ("mechanism_canvas", "free_grid") or bool(layout.get("zones"))
    if len(scene_nodes) >= 3 and is_freeform:
        cx = sum(float(n.get("x_mm", 0)) + float(n.get("w_mm", 0)) / 2 for n in scene_nodes) / len(scene_nodes)
        cy = sum(float(n.get("y_mm", 0)) + float(n.get("h_mm", 0)) / 2 for n in scene_nodes) / len(scene_nodes)
        if abs(cx - width / 2) > width * .35 or abs(cy - height / 2) > height * .35:
            direction = "向右下移动节点" if cx < width / 2 and cy < height / 2 else "向画布中心收拢节点"
            issues.append({"layer": "L4_LAYOUT", "code": "LAYOUT_BALANCE_SKEWED", "severity": "warning", "target_id": "layout",
                           "message": f"节点重心偏离画布中心 ({cx:.1f}, {cy:.1f}) mm。", "message_zh": f"构图重心偏置，建议{direction}。",
                           "suggested_patch": {"hint": direction, "center_mm": [round(width/2, 2), round(height/2, 2)]}})
    for conn in layout.get("connectors", []):
        if not isinstance(conn, dict) or conn.get("from_node_id") not in nodes or conn.get("to_node_id") not in nodes:
            continue
        a, b = nodes[conn["from_node_id"]], nodes[conn["to_node_id"]]
        segs = _connector_segments(conn, a, b)
        ay = (float(a.get("y_mm", 0)) + float(a.get("h_mm", 0)) / 2 + float(b.get("y_mm", 0)) + float(b.get("h_mm", 0)) / 2) / 2
        for other_id, other in nodes.items():
            if other_id in (conn["from_node_id"], conn["to_node_id"]) or other.get("kind", "scene_group") != "scene_group":
                continue
            ox, oy = float(other.get("x_mm", 0)), float(other.get("y_mm", 0))
            ow, oh = float(other.get("w_mm", 0)), float(other.get("h_mm", 0))
            pad = min(0.5, ow * 0.1, oh * 0.1)
            box = (ox + pad, oy + pad, ox + ow - pad, oy + oh - pad)
            if any(segment_intersects_bbox(seg, box) for seg in segs):
                bend = -14.0 if (box[1] + box[3]) / 2 >= ay else 14.0
                port = "top" if bend < 0 else "bottom"
                issues.append({"layer": "L4_LAYOUT", "code": "CONNECTOR_CROSSES_NODE", "severity": "warning", "target_id": conn.get("connector_id", "connector"),
                               "message": f"连接线穿过节点 {other_id} 的主体边界。", "message_zh": f"连接线穿过节点 {other_id}，建议绕行。",
                               "suggested_patch": {"connector_id": conn.get("connector_id"), "style": "curved_arrow", "from_port": port, "to_port": port, "bend_mm": bend}})
                break
    style_profile = str(ir.get("meta", {}).get("style_profile", "legacy_card"))
    for n in scene_nodes:
        if resolve_node_style(n, style_profile).get("label_position") == "none":
            continue
        nw = max(float(n.get("w_mm", 20) or 20), 10.0)
        for field, fpt in (("label", 8.0), ("sublabel", 7.0)):
            text = str(n.get(field, "") or "").strip()
            if not text:
                continue
            max_line_w = max(measure_text_width_mm(line, fpt) for line in text.splitlines())
            if max_line_w > max(nw * 1.05, 18.0):
                issues.append({"layer": "L4_LAYOUT", "code": "LABEL_TEXT_DENSE", "severity": "warning", "target_id": n.get("node_id"),
                               "message": f"节点 {n.get('node_id')} 的{field}渲染宽度 ({max_line_w:.1f} mm) 超过节点宽度 ({nw:.1f} mm)。",
                               "message_zh": "标注文字过密且超出节点宽度，建议缩短为顶刊式短语或拆分为两行。",
                               "suggested_patch": {"node_id": n.get("node_id"), field: "缩短为 3–8 个词或分行"}})
    colors = set()
    def walk(v):
        if isinstance(v, dict):
            for x in v.values(): walk(x)
        elif isinstance(v, list):
            for x in v: walk(x)
        elif isinstance(v, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", v): colors.add(v.lower())
    walk(ir.get("layout", {}))
    for gnode in ir.get("geometry_nodes", []):
        if isinstance(gnode, dict) and gnode.get("generator") == "schematic_scene":
            walk(gnode.get("params", {}))
    vivid = [c for c in colors if max(int(c[i:i+2], 16) for i in (1, 3, 5)) - min(int(c[i:i+2], 16) for i in (1, 3, 5)) > 70]
    if len(vivid) > 6:
        issues.append({"layer": "L2_COLOR_CVD", "code": "COLOR_PALETTE_FRAGMENTED", "severity": "warning", "target_id": "layout",
                       "message": f"检测到 {len(vivid)} 个高饱和硬编码色值。", "message_zh": "颜色语义过于分散，建议收敛到 paper_style 的主色、辅色和强调色。",
                       "suggested_patch": {"paper_style": "nature_cool", "hint": "保留主色 <= 3 个并设置 1 个强调色"}})
    return issues


def _early_fail_report(figure_id: Any, journal_preset: str, issues: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_layer: Dict[str, int] = {}
    for i in issues:
        by_layer[i["layer"]] = by_layer.get(i["layer"], 0) + 1
    return {
        "schema_version": "1.0.0",
        "figure_id": figure_id,
        "journal_preset": journal_preset,
        "overall_status": "FAIL",
        "summary": {
            "errors": sum(1 for i in issues if i["severity"] == "error"),
            "warnings": sum(1 for i in issues if i["severity"] == "warning"),
            "by_layer": by_layer,
        },
        "metrics": {"color": {}, "render": {}, "publication": {}},
        "issues": issues,
    }


def audit_figure_project(
    project_dir: Path,
    journal_preset: str = "custom",
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run complete L1-L5 deterministic audit on a compiled figure.project/ directory.

    Read-only: never modifies .locks.json or any project deliverable.
    """
    ir_path = project_dir / "figure_ir.json"
    if not ir_path.exists():
        raise FileNotFoundError(f"figure_ir.json not found in project directory: {project_dir}")

    try:
        raw_ir = json.loads(ir_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return _early_fail_report(
            None,
            journal_preset,
            [
                {
                    "layer": "L1_SEMANTICS",
                    "code": "JSON_PARSE_ERROR",
                    "severity": "error",
                    "target_id": "figure_ir.json",
                    "message": f"Invalid JSON in figure_ir.json: {exc}",
                    "suggested_patch": {"hint": "Fix JSON syntax in figure_ir.json"},
                }
            ],
        )

    if not isinstance(raw_ir, dict):
        return _early_fail_report(
            None,
            journal_preset,
            [
                {
                    "layer": "L1_SEMANTICS",
                    "code": "SCHEMA",
                    "severity": "error",
                    "target_id": "figure_ir.json",
                    "message": f"Figure IR root must be a JSON object, got {type(raw_ir).__name__}.",
                    "suggested_patch": {"hint": "Provide a valid Figure IR v1 JSON object"},
                }
            ],
        )

    fig_id = raw_ir.get("meta", {}).get("figure_id") if isinstance(raw_ir.get("meta"), dict) else None
    resolve_base = base_dir or project_dir
    issues: List[Dict[str, Any]] = []

    # L1a: Validate raw IR first (fail early on schema violations before downstream dereferencing)
    raw_errs = validate_ir_v1(raw_ir, base_dir=resolve_base)
    has_raw_schema_err = any(e.startswith("SCHEMA ") for e in raw_errs)
    for err in raw_errs:
        issues.append(
            {
                "layer": "L1_SEMANTICS",
                "code": err.split(" ", 1)[0],
                "severity": "error",
                "target_id": "figure_ir",
                "message": err,
                "suggested_patch": {"hint": "Fix scientific entity/evidence/relation or overclaim wording in Figure IR"},
            }
        )

    if has_raw_schema_err:
        return _early_fail_report(fig_id, journal_preset, issues)

    # L1b: Apply user_overrides (read-only!) and validate schema BEFORE calling resolve_ssot_layout!
    try:
        eff_locked, _ = validate_locks_and_apply_overrides(raw_ir, project_dir)
    except ValueError as lock_ex:
        issues.append(
            {
                "layer": "L1_SEMANTICS",
                "code": str(lock_ex).split(" ", 1)[0],
                "severity": "error",
                "target_id": "edit_state.locked_objects",
                "message": str(lock_ex),
                "suggested_patch": {"hint": "Restore locked object or run `sci-fig unlock` explicitly"},
            }
        )
        eff_locked = copy.deepcopy(raw_ir)

    pre_ssot_errs = validate_ir_v1(eff_locked, base_dir=resolve_base, is_effective=True)
    has_pre_schema_err = any(e.startswith("SCHEMA ") for e in pre_ssot_errs)
    seen_l1 = {i["message"] for i in issues}
    for err in pre_ssot_errs:
        if err not in seen_l1:
            seen_l1.add(err)
            issues.append(
                {
                    "layer": "L1_SEMANTICS",
                    "code": err.split(" ", 1)[0],
                    "severity": "error",
                    "target_id": "effective_figure_ir",
                    "message": err,
                    "suggested_patch": {"hint": "Fix scientific/schema violation introduced via user_overrides"},
                }
            )

    if has_pre_schema_err:
        return _early_fail_report(fig_id, journal_preset, issues)

    # Now safe to resolve SSOT layout on schema-valid overridden IR
    eff_ir = resolve_ssot_layout(eff_locked)
    eff_for_val = copy.deepcopy(eff_ir)
    for c in eff_for_val.get("layout", {}).get("connectors", []):
        if isinstance(c, dict):
            c.pop("_effective_evidence_type", None)
    eff_errs = validate_ir_v1(eff_for_val, base_dir=resolve_base, is_effective=True)
    has_eff_schema_err = any(e.startswith("SCHEMA ") for e in eff_errs)
    for err in eff_errs:
        if err not in seen_l1:
            seen_l1.add(err)
            issues.append(
                {
                    "layer": "L1_SEMANTICS",
                    "code": err.split(" ", 1)[0],
                    "severity": "error",
                    "target_id": "effective_figure_ir",
                    "message": err,
                    "suggested_patch": {"hint": "Fix scientific/schema violation introduced via user_overrides"},
                }
            )

    if has_eff_schema_err:
        return _early_fail_report(fig_id, journal_preset, issues)

    # L2: Semantic color separation, CVD safety & WCAG 2.2 AA callout contrast (on EFFECTIVE IR)
    color_issues, color_metrics = audit_color_semantics(eff_ir, base_dir=resolve_base)
    issues.extend(color_issues)

    # L3: Rendered asset pixel-level framing, linear luminance, PNG chunk/CRC hygiene & LIVE anchor/Oracle parity
    render_issues, render_metrics = audit_rendered_assets(eff_ir, project_dir)
    issues.extend(render_issues)

    # L4: Effective layout canvas bounds
    issues.extend(_audit_layout_bounds(eff_ir))
    issues.extend(_audit_composition(eff_ir))

    # L5: Publication compliance, ACTUAL deliverable effective PPI, rendered font floor & SVG/PPTX integrity
    pub_issues, pub_metrics = audit_publication_compliance(
        eff_ir, project_dir, journal_preset=journal_preset, render_metrics=render_metrics, base_dir=resolve_base
    )
    issues.extend(pub_issues)

    error_count = sum(1 for i in issues if i["severity"] == "error")
    warn_count = sum(1 for i in issues if i["severity"] == "warning")
    overall = "FAIL" if error_count > 0 else ("WARN" if warn_count > 0 else "PASS")

    by_layer: Dict[str, int] = {}
    for i in issues:
        by_layer[i["layer"]] = by_layer.get(i["layer"], 0) + 1

    return {
        "schema_version": "1.0.0",
        "figure_id": eff_ir.get("meta", {}).get("figure_id"),
        "journal_preset": journal_preset,
        "overall_status": overall,
        "summary": {
            "errors": error_count,
            "warnings": warn_count,
            "by_layer": by_layer,
        },
        "metrics": {
            "color": color_metrics,
            "render": render_metrics,
            "publication": pub_metrics,
        },
        "issues": issues,
    }
