"""Unified L1-L5 scientific, visual, render, layout, and publication critique orchestrator.

Audits the EFFECTIVE Figure IR (after read-only application of user_overrides & resolve_ssot_layout)
so overridden colors, positions, and text wording can never slip past audit undetected.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from sci_fig.compositor.cache import validate_locks_and_apply_overrides
from sci_fig.ir.ssot import resolve_ssot_layout
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.color_audit import audit_color_semantics
from sci_fig.validation.publication_audit import audit_publication_compliance
from sci_fig.validation.render_audit import audit_rendered_assets


def _audit_layout_bounds(ir: Dict[str, Any]) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    canvas = ir.get("meta", {}).get("canvas_mm", {})
    w = float(canvas.get("width", 0.0))
    h = float(canvas.get("height", 0.0))
    for n in ir.get("layout", {}).get("nodes", []):
        nid = n["node_id"]
        x, y, nw, nh = float(n["x_mm"]), float(n["y_mm"]), float(n["w_mm"]), float(n["h_mm"])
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

    raw_ir = json.loads(ir_path.read_text(encoding="utf-8"))
    resolve_base = base_dir or project_dir
    issues: List[Dict[str, Any]] = []

    # L1a: Validate raw IR first (fail early before downstream dereferencing if schema/structure broken)
    raw_errs = validate_ir_v1(raw_ir, base_dir=resolve_base)
    has_schema_err = any(e.startswith("SCHEMA ") for e in raw_errs)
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

    if has_schema_err:
        return {
            "schema_version": "1.0.0",
            "figure_id": raw_ir.get("meta", {}).get("figure_id") if isinstance(raw_ir.get("meta"), dict) else None,
            "journal_preset": journal_preset,
            "overall_status": "FAIL",
            "summary": {"errors": len(issues), "warnings": 0, "by_layer": {"L1_SEMANTICS": len(issues)}},
            "metrics": {"color": {}, "render": {}, "publication": {}},
            "issues": issues,
        }

    # L1b: Apply user_overrides (read-only!) + resolve_ssot_layout -> audit EFFECTIVE IR!
    eff_ir = copy.deepcopy(raw_ir)
    try:
        eff_locked, _ = validate_locks_and_apply_overrides(raw_ir, project_dir)
        eff_ir = resolve_ssot_layout(eff_locked)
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
        eff_ir = resolve_ssot_layout(raw_ir)

    eff_for_val = copy.deepcopy(eff_ir)
    for c in eff_for_val.get("layout", {}).get("connectors", []):
        c.pop("_effective_evidence_type", None)
    eff_errs = validate_ir_v1(eff_for_val, base_dir=resolve_base)
    seen_l1 = {i["message"] for i in issues}
    for err in eff_errs:
        if err not in seen_l1:
            issues.append(
                {
                    "layer": "L1_SEMANTICS",
                    "code": err.split(" ", 1)[0],
                    "severity": "error",
                    "target_id": "effective_figure_ir",
                    "message": err,
                    "suggested_patch": {"hint": "Fix scientific/overclaim violation introduced via user_overrides"},
                }
            )

    # L2: Semantic color separation, CVD safety & WCAG 2.2 AA callout contrast (on EFFECTIVE IR)
    color_issues, color_metrics = audit_color_semantics(eff_ir)
    issues.extend(color_issues)

    # L3: Rendered asset pixel-level framing, linear luminance, PNG chunk hygiene & LIVE anchor/Oracle parity
    render_issues, render_metrics = audit_rendered_assets(eff_ir, project_dir)
    issues.extend(render_issues)

    # L4: Effective layout canvas bounds
    issues.extend(_audit_layout_bounds(eff_ir))

    # L5: Publication compliance, effective PPI, rendered font floor & deliverable integrity
    pub_issues, pub_metrics = audit_publication_compliance(
        eff_ir, project_dir, journal_preset=journal_preset, render_metrics=render_metrics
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
