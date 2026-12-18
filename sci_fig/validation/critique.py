"""Unified L1-L5 scientific, visual, render, layout, and publication critique orchestrator.

Validates overridden IR against schema_v1 BEFORE calling resolve_ssot_layout so malformed
override types (e.g. ref_id=[], x_mm=null) always return a clean structured FAIL report.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

from sci_fig.compositor.cache import validate_locks_and_apply_overrides
from sci_fig.ir.ssot import resolve_ssot_layout
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.color_audit import audit_color_semantics
from sci_fig.validation.publication_audit import audit_publication_compliance
from sci_fig.validation.render_audit import audit_rendered_assets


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
