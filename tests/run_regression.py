"""Unified regression entry for sci-fig (one command = Phase 1-17A suites + real-machine QA).

Usage:
    python tests/run_regression.py                # everything (Phase 1-17A + PowerPoint/Chrome QA)
    python tests/run_regression.py --skip-qa      # skip real-machine PowerPoint COM + Chrome QA
    python tests/run_regression.py --only phase10 # run selected stages (comma separated)
    python tests/run_regression.py --list         # list available stages
    python tests/run_regression.py --python .venv/Scripts/python.exe   # run with another interpreter
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"

# (stage name, script filename, needs real PowerPoint COM / Chrome, description)
STAGES: List[Tuple[str, str, bool, str]] = [
    ("phase1", "test_phase1_suite.py", False, "IR/validator, T_object projection, locks, badges, leader guards"),
    ("phase2", "test_phase2_suite.py", False, "L1-L5 QA, CVD/contrast, render/publication audit, reference analyzer"),
    ("phase3", "test_phase3_suite.py", False, "incremental editing, atomic rollback, generators, 2.5D, CLI"),
    ("phase4", "test_phase4_suite.py", False, "MCP server, sandbox, locks, CLI parity, packaging"),
    ("phase5", "test_phase5_suite.py", False, "cross-discipline examples, membrane_bilayer, MCP -32603 guard"),
    ("phase6", "test_phase6_suite.py", False, "generator boundaries, 2D overlap guards, text contrast, git attributes, env"),
    ("phase7", "test_phase7_suite.py", False, "v1.1 layout freedom, lookdev/lighting oracle, Extension Mode, PDF/600-DPI export"),
    ("phase8", "test_phase8_suite.py", False, "Arial/TNR font whitelist, non-square aspect framing, 2D/3D modality layout decoupling"),
    ("phase9", "test_phase9_suite.py", False, "advanced_materials/loupe/evidence=none, studio_dome/flat-normals/luminance QA, physics plots & native Materials v3"),
    ("phase10", "test_phase10_suite.py", False, "catalytic_cycle, energy_profile PPTX ticks/ΔΔG, Sculta CSG+.sculta adapter, molecular_satin & Nature 2D/3D flagships"),
    ("phase11", "test_phase11_suite.py", False, "bpy official module discovery, persistent Cycles worker, draft/publication split & decoupled geometry cache"),
    ("phase12", "test_phase12_suite.py", False, "Phase 11 polish, noise/sharpness render audit gates & Science sharp clean flagship"),
    ("phase13", "test_phase13_suite.py", False, "Render Scene IR, native analytic spheres & optional Intel OSPRay 3.2 CPU backend"),
    ("phase14", "test_phase14_suite.py", False, "crystal_cif SSOT, isolated OSPRay worker, conservative auto-routing, install-runtime & MCP cleanup"),
    ("phase15", "test_phase15_suite.py", False, "matched scenes, shell cutaways, draft planning and label bounds"),
    ("phase16", "test_phase16_suite.py", False, "foil lighting, irregular aggregates and matched SVG/PPTX pixel crops"),
    ("phase17a", "test_phase17a_suite.py", False, "native Blender stacks, physical materials and joint GLB rendering"),
    ("phase17b", "test_phase17b_suite.py", False, "native battery microstructures, section geometry and Cycles image audit"),
    ("phase17c", "test_phase17c_suite.py", False, "projected vector overlays, Blender visibility and rich text parity"),
    ("phase17d", "test_phase17d_suite.py", False, "Flagship 1 solid_state_battery_v2 strict Nature audit, draft rejection & PowerPoint COM edit roundtrip"),
    ("phase18a", "test_phase18a_external_svg.py", False, "external SVG evidence, safety, inline vector audit and high-DPI PowerPoint picture"),
    ("phase18b", "test_phase18b_scatter_polyhedra.py", False, "deterministic surface scatter, CIF coordination polyhedra, Cycles shaders and caching"),
    ("phase18c", "test_phase18c_perovskite_v2.py", False, "perovskite coordination and strict publication, Chrome export and PowerPoint edit roundtrip"),
    ("phase19", "test_phase19_asset_specs.py", False, "lightweight AssetSpec parsing, model selection, style mapping and IR validation"),
    ("phase20", "test_phase20_models.py", False, "materials, capped sections and site overlays"),
    ("phase21", "test_phase21_styles.py", False, "five styles and native vector parity"),
    ("phase22", "test_phase22_preview.py", False, "CPU draft geometry and pixel reuse"),
    ("phase23", "test_phase23_flow.py", False, "multi-step FlowSpec edits, PNG, PDF and PowerPoint"),
    ("phase24", "test_phase24_quickstart.py", False, "documented YAML recipes, CLI, editable output and site labels"),
    ("phase25", "test_phase25_disciplines.py", False, "journal multi-panel layouts, cross-discipline 3D models and 3D/2D hybrid flows"),
    ("phase26", "test_phase26_taste_workflow.py", False, "paper styles, contact sheets, pick, cache reuse and revision history"),
    ("phase27", "test_phase27_paper_consistency.py", False, "whole-paper style coverage, flow finish/lighting, paper build, and PowerPoint roundtrip"),
    ("phase28", "test_phase28_agent_workflow.py", False, "high-level MCP workflow, Figure Grill skill, model catalogue, and render inspection"),
    ("phase29", "test_phase29_mechanism_engine.py", False, "mechanism topology DAG, native schematic_scene vectors, molecule DSL, catalytic cycle customization"),
    ("phase30", "test_phase30_native_publication.py", False, "native SVG/PPTX embedding, scientific symbols, font metrics and collision guards"),
    ("phase31", "test_phase31_publication_polish.py", False, "fallback molecular topology, native mechanism art and graduate MCP critique"),
    ("phase32", "test_phase32_end_to_end_polish.py", False, "inline molecule reuse, schematic primitives, composition critique and grill-me protocol"),
    ("phase33", "test_phase33_journal_2d_aesthetics.py", False, "native dual-end gradients, continuous process tracks and scientific composite primitives"),
    ("phase34", "test_phase34_nature_editorial_2d.py", False, "Nature editorial pastel primitives, native SVG/PPTX parity and label positions"),
    ("phase35", "test_phase35_release_readiness.py", False, "release samples, workflow banners, facts-checked docs and native vector guards"),
    ("phase36", "test_phase36_corpus_and_30_examples.py", False, "15 editorial vectors, 15 discipline flows, corpus evidence and SVG containment"),
    ("phase37", "test_phase37_visual_upgrade.py", False, "native gradients, journal lookdev, shadow and aesthetic upgrade"),
    ("phase38", "test_phase38_open_workflow.py", False, "open images, mesh imports, native canvas layers and publication audit"),
    ("phase39", "test_phase39_deep_open_framework.py", False, "free canvas, crop and clip parity, cross-directory assets, CJK typography and external review"),
    ("phase40", "test_phase40_day1_foundation.py", False, "anchors, debug grid, native scientific overlays and delivery review"),
    ("phase41a", "test_phase41a_layout_solver.py", False, "declarative free_canvas layout, overlay avoidance solver and autofix write-back"),
    ("phase41b", "test_phase41b_assets_and_skeleton.py", False, "image prep, text-residue screening, mesh studio shots and layout skeleton extraction"),
    ("phase41c", "test_phase41c_bridge_and_preview.py", False, "comment-preserving YAML roundtrip, folder init, PPTX import/sync and live preview server"),
    ("phase41d", "test_phase41d_fast_preview_cache.py", False, "persistent Chrome CDP fast preview and incremental base-layer cache"),
    ("phase41e", "test_phase41e_cli_mcp_facade.py", False, "unified CLI subcommands, setup-mcp, MCP --profile core|full and 4 Facade tools"),
    ("phase41_audit", "test_phase41_audit_fixes.py", False, "Phase 41 audit fixes: declarative PPTX sync, autofix, toposort, security and SVG-blip"),
    ("release030", "test_release_030.py", False, "release version/gallery/skill parity, continuous ramps, actionable paths and TIFF receipt"),
    ("svg11_compat", "test_illustrator_svg11_compat.py", False, "Adobe Illustrator SVG 1.1 compatibility: explicit arrowheads, dual halos and numeric dy"),
    ("v042_ergonomics", "test_v042_ergonomics.py", False, "v0.4.2 Chrome crashpad fallback, font aliases, mesh_shoot views and multi-root MCP"),
    ("subscript_guard", "test_subscript_typography_guard.py", False, "scientific rich-text scripts, true minus, CJK width parity, PPTX spacing and tight box fit"),
    ("vec2d_extsvg_guard", "test_vec2d_extsvg_typography.py", False, "2D vector primitive typography, band/energy plots, external SVG script normalization and PPTX math roundtrip"),
    ("svg_bbox_guard", "test_svg_bbox_guard.py", False, "Chromium CDP real-glyph SVG geometry QA guard, external SVG audit hooks and cross-module showcase verification"),
    ("qa", "test_end_to_end_qa.py", True, "real-machine PowerPoint COM + headless Chrome export across all 12 example & flagship projects"),
]


def _stage_command(py: str, script_path: Path) -> List[str]:
    """Run unittest/script suites directly, and pytest-only suites via `python -m pytest`."""
    try:
        src = script_path.read_text(encoding="utf-8")
    except OSError:
        return [py, str(script_path)]
    if "__main__" not in src:
        return [py, "-m", "pytest", "-q", str(script_path)]
    return [py, str(script_path)]


def _stage_env() -> dict[str, str]:
    """Ensure child test stages resolve this checkout's `sci_fig` and `tests` packages first."""
    env = os.environ.copy()
    root_str = str(ROOT)
    existing = env.get("PYTHONPATH", "")
    parts = [p for p in existing.split(os.pathsep) if p and p != root_str]
    env["PYTHONPATH"] = os.pathsep.join([root_str, *parts])
    return env


def _select(only: str | None, skip_qa: bool) -> List[Tuple[str, str, bool, str]]:
    chosen = list(STAGES)
    if only:
        wanted = {s.strip().lower() for s in only.split(",") if s.strip()}
        unknown = wanted - {s[0] for s in chosen}
        if unknown:
            raise SystemExit(f"Unknown stage(s): {sorted(unknown)}; available: {[s[0] for s in chosen]}")
        chosen = [s for s in chosen if s[0] in wanted]
    if skip_qa:
        chosen = [s for s in chosen if not s[2]]
    return chosen


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Unified sci-fig regression runner")
    ap.add_argument("--only", default=None, help="Comma-separated stage names (see --list)")
    ap.add_argument("--skip-qa", action="store_true", help="Skip real-machine PowerPoint/Chrome QA stage")
    ap.add_argument("--list", action="store_true", help="List stages and exit")
    ap.add_argument("--python", default=None, help="Interpreter to run suites with (default: this interpreter)")
    args = ap.parse_args(argv)

    if args.list:
        for name, script, needs_qa, desc in STAGES:
            print(f"{name:16s} {script:34s} qa={'yes' if needs_qa else 'no ':3s} {desc}")
        return 0

    py = args.python or sys.executable
    selected = _select(args.only, args.skip_qa)
    if not selected:
        print("No stages selected.")
        return 0

    results: List[Tuple[str, bool, float, str]] = []
    stage_env = _stage_env()
    t_all = time.perf_counter()
    for name, script, _needs_qa, _desc in selected:
        script_path = TESTS / script
        if not script_path.is_file():
            results.append((name, False, 0.0, f"missing test script {script_path}"))
            print(f"[{name}] FAILED: missing {script_path}")
            continue
        print(f"\n===== [{name}] {script} =====", flush=True)
        t0 = time.perf_counter()
        proc = subprocess.run(_stage_command(py, script_path), cwd=str(ROOT), env=stage_env)
        dt = time.perf_counter() - t0
        results.append((name, proc.returncode == 0, dt, f"exit={proc.returncode}"))
    total = time.perf_counter() - t_all

    print("\n================ REGRESSION SUMMARY ================")
    failed = 0
    for name, ok, dt, note in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name:16s} {dt:7.1f}s  {note}")
        if not ok:
            failed += 1
    print(f"Stages: {len(results) - failed}/{len(results)} passed in {total:.1f}s")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
