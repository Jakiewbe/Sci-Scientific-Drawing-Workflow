"""Unified L1-L5 scientific, visual, render, layout, and publication critique orchestrator."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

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

    Returns a structured critique report routing every finding to its exact owning layer
    (L1_SEMANTICS | L2_COLOR_CVD | L3_RENDER | L4_LAYOUT | L5_PUBLICATION) so an Agent
    can execute targeted local revisions instead of regenerating the entire figure.
    """
    ir_path = project_dir / "figure_ir.json"
    if not ir_path.exists():
        raise FileNotFoundError(f"figure_ir.json not found in project directory: {project_dir}")

    ir = json.loads(ir_path.read_text(encoding="utf-8"))
    issues: List[Dict[str, Any]] = []

    # L1: Scientific semantics & IR integrity
    l1_errs = validate_ir_v1(ir, base_dir=base_dir or project_dir)
    for err in l1_errs:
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

    # L2: Semantic color separation, CVD safety & callout legibility
    color_issues, color_metrics = audit_color_semantics(ir)
    issues.extend(color_issues)

    # L3: Rendered asset pixel-level framing, exposure, transparency & Oracle parity
    render_issues, render_metrics = audit_rendered_assets(ir, project_dir)
    issues.extend(render_issues)

    # L4: Layout canvas bounds
    issues.extend(_audit_layout_bounds(ir))

    # L5: Publication compliance & export integrity
    pub_issues, pub_metrics = audit_publication_compliance(ir, project_dir, journal_preset=journal_preset)
    issues.extend(pub_issues)

    error_count = sum(1 for i in issues if i["severity"] == "error")
    warn_count = sum(1 for i in issues if i["severity"] == "warning")
    overall = "FAIL" if error_count > 0 else ("WARN" if warn_count > 0 else "PASS")

    by_layer: Dict[str, int] = {}
    for i in issues:
        by_layer[i["layer"]] = by_layer.get(i["layer"], 0) + 1

    return {
        "schema_version": "1.0.0",
        "figure_id": ir.get("meta", {}).get("figure_id"),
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
