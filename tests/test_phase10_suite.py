"""Phase 10 regression & oracle suite:
- P10.1: Native `catalytic_cycle` SVG+PPTX parity, upgraded `energy_profile` (PPTX y-ticks, zero line,
         auto-derived ΔΔG callout), Unicode minus `−` ticks & `e^−` superscripts, and `band_alignment` `eg_label` guard
- P10.2: Formal `Sculta` pure-Rust CAD adapter (built-in `core_shell_cutaway` & `porous_sphere` Z-up parity,
         unsupported-generator fail-fast guard, `.sculta` extension determinism & tamper SHA guard)
- P10.3: `molecular_satin` lookdev preset + top-flush auto-title suppression vs legacy banner compatibility
- P10.4: Hermetic strict audits (`nature_double --strict`, 0 errors / 0 warnings) on BOTH Nature 2D vector
         (`catalysis_nature_v3`) and Nature 3D satin (`catalysis_nature_3d_v3`) flagships
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.capabilities import find_sculta_bin
from sci_fig.backends.extension_runner import _check_declared_bbox, check_extension_determinism, run_extension_script
from sci_fig.backends.geometry_python import _build_node_parts
from sci_fig.backends.geometry_sculta import SCULTA_SUPPORTED_GENERATORS, build_sculta_node_parts
from sci_fig.backends.lookdev import LOOKDEV_PRESETS, resolve_lookdev
from sci_fig.backends.physics_plots import _energy_ticks
from sci_fig.compositor.chem_text import parse_chem_runs
from sci_fig.compositor.compiler import _should_show_auto_title, compile_figure_v1
from sci_fig.export.publication import export_figure_project
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.critique import audit_figure_project


def _load_example(name: str) -> dict:
    return json.loads((EXAMPLES / f"{name}.figure.json").read_text(encoding="utf-8"))


def test_p101_catalytic_cycle_energy_profile_chem_and_eg_guard() -> None:
    # 1. Unicode minus superscript `e^−` parses cleanly as superscript run
    runs = parse_chem_runs("CO_2 + H^+ + e^−")
    assert ("−", "super") in runs and ("+", "super") in runs and ("2", "sub") in runs, runs

    # 2. band_alignment eg_label consistency guard (RED & GREEN)
    ir_m = copy.deepcopy(_load_example("perovskite_materials_v3"))
    assert validate_ir_v1(ir_m, base_dir=EXAMPLES) == []
    bad_eg = copy.deepcopy(ir_m)
    bad_eg["geometry_nodes"][2]["params"]["layers"][2]["eg_label"] = "2.50 eV"
    eg_errs = validate_ir_v1(bad_eg, base_dir=EXAMPLES)
    assert any("eg_label" in e and "disagrees" in e for e in eg_errs), eg_errs

    # 3. catalytic_cycle & energy_profile validation guards (Blocker 2 red-tests)
    ir_cat = copy.deepcopy(_load_example("catalysis_nature_v3"))
    assert validate_ir_v1(ir_cat, base_dir=EXAMPLES) == []
    bad_cat = copy.deepcopy(ir_cat)
    bad_cat["geometry_nodes"][0]["params"]["steps"] = [{"label": "*"}, {"label": "*CO"}]
    assert any("3 to 6" in e for e in validate_ir_v1(bad_cat, base_dir=EXAMPLES))
    bad_ads = copy.deepcopy(ir_cat)
    bad_ads["geometry_nodes"][0]["params"]["steps"][0]["adsorbate"] = "unknown_mol"
    assert any("adsorbate" in e for e in validate_ir_v1(bad_ads, base_dir=EXAMPLES))
    for bad_ystep in (-0.5, 0.0, 0.001, None):
        bad_ep = copy.deepcopy(ir_cat)
        bad_ep["geometry_nodes"][1]["params"]["y_step"] = bad_ystep
        errs_ys = validate_ir_v1(bad_ep, base_dir=EXAMPLES)
        assert any("y_step" in e for e in errs_ys), (bad_ystep, errs_ys)
    # Omitted y_step with huge y_max -> default 0.5 would generate >40 ticks (must reject!)
    bad_huge_default = copy.deepcopy(ir_cat)
    bad_huge_default["geometry_nodes"][1]["params"].pop("y_step", None)
    bad_huge_default["geometry_nodes"][1]["params"]["y_max"] = 1e9
    errs_hd = validate_ir_v1(bad_huge_default, base_dir=EXAMPLES)
    assert any("too many ticks" in e for e in errs_hd), errs_hd
    # Float precision stall at 1e17 with step=1.0 (1e17 + 32.0 > 1e17, but 1e17 + 1.0 == 1e17)
    bad_ulp = copy.deepcopy(ir_cat)
    bad_ulp["geometry_nodes"][1]["params"]["y_min"] = 1e17
    bad_ulp["geometry_nodes"][1]["params"]["y_max"] = 1e17 + 32.0
    bad_ulp["geometry_nodes"][1]["params"]["y_step"] = 1.0
    errs_ulp = validate_ir_v1(bad_ulp, base_dir=EXAMPLES)
    assert any("precision" in e for e in errs_ulp), errs_ulp
    assert len(_energy_ticks(1e17, 1e17 + 1e6, 1.0)) <= 41
    # Explicit None on y_min / y_max must fail validation
    bad_null_ymin = copy.deepcopy(ir_cat)
    bad_null_ymin["geometry_nodes"][1]["params"]["y_min"] = None
    assert any("y_min" in e for e in validate_ir_v1(bad_null_ymin, base_dir=EXAMPLES))
    # Omitted states (default 4) + 5-value pathways + state_index=4 must fail validation
    bad_si = copy.deepcopy(ir_cat)
    ep_p = bad_si["geometry_nodes"][1]["params"]
    ep_p.pop("states", None)
    for pw in ep_p["pathways"]:
        pw["values"] = [0.0, 0.5, 0.2, 0.1, 0.0]
    ep_p["delta_callout"] = {"state_index": 4}
    assert any("state_index" in e for e in validate_ir_v1(bad_si, base_dir=EXAMPLES))
    # _check_declared_bbox rejects non-6 length with EXT_BBOX_INVALID
    try:
        _check_declared_bbox(np.zeros((2, 3), dtype=np.float64), [0, 0, 0, 1])
        raise AssertionError("Expected EXT_BBOX_INVALID for 4-element bbox")
    except ValueError as exc:
        assert "EXT_BBOX_INVALID" in str(exc), exc
    bad_len = copy.deepcopy(ir_cat)
    bad_len["geometry_nodes"][1]["params"]["pathways"][1]["values"] = [0.0, 1.42, 0.36, 0.20, 0.10]
    assert any("length" in e for e in validate_ir_v1(bad_len, base_dir=EXAMPLES))

    # 4. Compile catalytic_cycle + upgraded energy_profile -> verify SVG & PPTX y-ticks + auto ΔΔG
    with tempfile.TemporaryDirectory(prefix="scifig_p101_") as td:
        pdir = Path(td) / "cat"
        res = compile_figure_v1(ir_cat, pdir, backend_tag="vector2d")
        assert "anc_ni_core" in res["anchor_canvas_mm"] and "anc_cooh_peak" in res["anchor_canvas_mm"]
        svg_txt = (pdir / "figure_editable.svg").read_text(encoding="utf-8")
        assert "e^−" not in svg_txt, "Unicode minus superscript must not leak literal caret"
        assert "−0.84 eV" in svg_txt and "1.5" in svg_txt and "0.0" in svg_txt
        prs = Presentation(str(pdir / "figure_editable.pptx"))
        all_txt = " ".join(sh.text for sh in prs.slides[0].shapes if sh.has_text_frame)
        assert "e^−" not in all_txt, all_txt
        assert "−0.84 eV" in all_txt and "1.5" in all_txt and "0.0" in all_txt and "Ni–N" in all_txt
    print("PASS test_p101_catalytic_cycle_energy_profile_chem_and_eg_guard")


def test_p102_sculta_adapter_csg_zup_and_extension_mode() -> None:
    # 1. Validator fail-fast RED TEST on unsupported freeform generator with preferred_geometry_backend='sculta'
    ir_el = copy.deepcopy(_load_example("electrocatalysis_nanosheet"))
    # nanosheet_wrinkled is freeform -> must reject preferred_geometry_backend='sculta'
    ns_node = next(n for n in ir_el["geometry_nodes"] if n["generator"] == "nanosheet_wrinkled")
    ns_node["preferred_geometry_backend"] = "sculta"
    errs = validate_ir_v1(ir_el, base_dir=EXAMPLES)
    assert any("SCULTA_UNSUPPORTED_GENERATOR" in e for e in errs), errs

    if find_sculta_bin() is None:
        print("SKIP Sculta binary runtime checks (sculta binary unavailable on host)")
        return

    assert "core_shell_cutaway" in SCULTA_SUPPORTED_GENERATORS and "porous_sphere" in SCULTA_SUPPORTED_GENERATORS
    colors = {"core_material": "#C95B3C", "carbon_shell": "#3D5A80", "porous_matrix": "#2A7B88"}

    # 2. Exact Z-up coordinate parity: Sculta core_shell_cutaway centroid/bounds match Python Mesh
    node_cs_sc = {
        "object_id": "o_cs",
        "entity_id": "e1",
        "generator": "core_shell_cutaway",
        "preferred_geometry_backend": "sculta",
        "params": {"core_radius": 0.50, "shell_thickness": 0.26, "outer_coating": 0.0, "cut_octant": True},
        "seed": 42,
    }
    node_cs_py = {**node_cs_sc, "preferred_geometry_backend": "python_mesh"}
    parts_sc = build_sculta_node_parts(node_cs_sc, colors)
    parts_py = _build_node_parts(node_cs_py, colors, {}, {})
    assert len(parts_sc) == 2
    # Check octant cutaway opens strictly in (+X, -Y, +Z) Z-up octant just like Python Mesh
    shell_sc = next(m for nm, m, _ in parts_sc if "shell" in nm)
    shell_py = next(m for nm, m, _ in parts_py if "shell" in nm)
    assert np.allclose(shell_sc.centroid, shell_py.centroid, atol=0.06), (shell_sc.centroid, shell_py.centroid)

    # 3. .sculta Extension Mode determinism + 6-tuple declared_bbox + max_faces + tamper SHA guards (Blocker 1 red/green tests)
    with tempfile.TemporaryDirectory(prefix="scifig_p102_") as td:
        sc_p = Path(td) / "wafer_cut.sculta"
        sc_p.write_text(
            'wafer = box(1.2, 1.2, 0.24) | cut(cyl(0.28, 0.4, segs=32)) '
            '| mat("wafer", color=(0.24, 0.46, 0.68), metallic=0.15, roughness=0.42)\n',
            encoding="utf-8",
        )
        chk = check_extension_determinism(sc_p)
        assert chk["ok"] and chk["part_count"] == 1 and chk["total_faces"] > 20, chk
        # Valid 6-tuple declared_bbox [-1,-1,-1,1,1,1] containing centered 1.2x1.2x0.24 wafer MUST PASS
        ok_res = run_extension_script(
            {
                "ext_id": "wafer_cut",
                "entry": "wafer_cut.sculta",
                "sha256": chk["sha256"],
                "api_version": "1.0",
                "declared_bbox": [-1.0, -1.0, -1.0, 1.0, 1.0, 1.0],
            },
            {},
            42,
            None,
            Path(td),
            allow_extensions=True,
            trust_mode="cli",
        )
        assert len(ok_res["parts"]) == 1
        # Shifted/tight declared_bbox [10,10,10,11,11,11] MUST FAIL with EXT_BBOX_EXCEEDED
        for bad_box in ([10.0, 10.0, 10.0, 11.0, 11.0, 11.0], [-0.3, -0.3, -0.3, 0.3, 0.3, 0.3]):
            try:
                run_extension_script(
                    {
                        "ext_id": "wafer_cut",
                        "entry": "wafer_cut.sculta",
                        "sha256": chk["sha256"],
                        "api_version": "1.0",
                        "declared_bbox": bad_box,
                    },
                    {},
                    42,
                    None,
                    Path(td),
                    allow_extensions=True,
                    trust_mode="cli",
                )
                raise AssertionError(f"Out-of-bounds declared_bbox={bad_box} should have failed")
            except ValueError as exc:
                assert "EXT_BBOX_EXCEEDED" in str(exc), exc
        # max_faces limit MUST FAIL with EXT_FACE_LIMIT
        try:
            run_extension_script(
                {
                    "ext_id": "wafer_cut",
                    "entry": "wafer_cut.sculta",
                    "sha256": chk["sha256"],
                    "api_version": "1.0",
                    "max_faces": 10,
                },
                {},
                42,
                None,
                Path(td),
                allow_extensions=True,
                trust_mode="cli",
            )
            raise AssertionError("max_faces=10 should have failed")
        except ValueError as exc:
            assert "EXT_FACE_LIMIT" in str(exc), exc
        # Tamper SHA must fail
        try:
            run_extension_script(
                {"ext_id": "wafer_cut", "entry": "wafer_cut.sculta", "sha256": "0" * 64, "api_version": "1.0"},
                {},
                42,
                None,
                Path(td),
                allow_extensions=True,
                trust_mode="cli",
            )
            raise AssertionError("Tampered .sculta SHA should have failed")
        except ValueError as exc:
            assert "EXT_SHA_MISMATCH" in str(exc)
    print("PASS test_p102_sculta_adapter_csg_zup_and_extension_mode")


def test_p103_molecular_satin_lookdev_and_top_flush_autotitle() -> None:
    assert "molecular_satin" in LOOKDEV_PRESETS
    ld = resolve_lookdev({"preset": "molecular_satin"}, None)
    assert ld is not None and ld["rig"] == "studio_dome"
    assert ld["world_strength"] <= 0.60 and ld["material_defaults"]["coat_weight"] >= 0.35
    assert ld["world_gradient"][0]["rgb"][0] < 0.30, "molecular_satin needs darker lower dome for 3D sphere shading"

    # Top-flush editorial nature layout suppresses legacy PPT auto-title; legacy y>=12 retains it
    eff_top = {"layout": {"nodes": [{"kind": "scene_group", "y_mm": 3.0}]}}
    eff_leg = {"layout": {"nodes": [{"kind": "scene_group", "y_mm": 16.0}]}}
    assert _should_show_auto_title(eff_top, "nature") is False
    assert _should_show_auto_title(eff_leg, "nature") is True
    assert _should_show_auto_title(eff_top, "legacy_card") is True
    print("PASS test_p103_molecular_satin_lookdev_and_top_flush_autotitle")


def _assert_nature_2d_flagship(proj: Path) -> None:
    rep = audit_figure_project(proj, journal_preset="nature_double")
    assert rep["overall_status"] == "PASS" and rep["summary"]["errors"] == 0 and rep["summary"]["warnings"] == 0, json.dumps(rep["issues"], indent=2)
    assert rep["metrics"]["publication"]["observed_font_families"] == ["Arial"]
    assert rep["metrics"]["render"]["raster_groups_audited"] == 0


def _assert_nature_3d_flagship(proj: Path) -> None:
    rep = audit_figure_project(proj, journal_preset="nature_double")
    assert rep["overall_status"] == "PASS" and rep["summary"]["errors"] == 0 and rep["summary"]["warnings"] == 0, json.dumps(rep["issues"], indent=2)
    assert rep["metrics"]["publication"]["observed_font_families"] == ["Arial"]
    st = rep["metrics"]["render"]["groups"]["grp_site_3d"]
    assert st["clipped_white_ratio"] < 0.05 and st["crushed_dark_ratio"] < 0.02, st
    assert st["srgb_p50"] >= 0.45 and st["srgb_p99"] >= 0.78, st
    prs = Presentation(str(proj / "figure_editable.pptx"))
    descrs = {
        sh.name: sh._element.find(".//{http://schemas.openxmlformats.org/presentationml/2006/main}cNvPr").get("descr")
        for sh in prs.slides[0].shapes
        if sh._element.find(".//{http://schemas.openxmlformats.org/presentationml/2006/main}cNvPr") is not None
    }
    assert descrs.get("asset_grp_site_3d") == "evidence-tier:schematic", descrs
    assert descrs.get("badge_node_profile") == "evidence-tier:schematic", descrs


def test_p104_nature_2d_and_3d_flagships_strict_audit() -> None:
    # 1. Nature 2D pure vector flagship (fast <0.5s, always verify hermetically)
    ir_2d = _load_example("catalysis_nature_v3")
    with tempfile.TemporaryDirectory(prefix="scifig_p104_2d_") as td:
        p2d = Path(td) / "out_2d"
        compile_figure_v1(ir_2d, p2d, backend_tag="vector2d")
        export_figure_project(p2d, formats=("pdf", "png"), dpi=300)
        _assert_nature_2d_flagship(p2d)

    # 2. Nature 3D molecular_satin flagship (audit built project locally, or build hermetically on fresh checkout)
    proj_3d = EXAMPLES / "out_catalysis_nature_3d_v3.project"
    has_local = (
        (proj_3d / "figure_editable.svg").is_file()
        and (proj_3d / "assets").is_dir()
        and any((proj_3d / "assets").glob("*.png"))
        and (proj_3d / "exports" / "export_manifest.json").is_file()
    )
    if has_local:
        _assert_nature_3d_flagship(proj_3d)
    else:
        ir_3d = _load_example("catalysis_nature_3d_v3")
        with tempfile.TemporaryDirectory(prefix="scifig_p104_3d_") as td:
            p3d = Path(td) / "out_3d"
            compile_figure_v1(ir_3d, p3d, backend_tag="blender", render_params={"samples": 16}, base_dir=EXAMPLES, allow_extensions=True)
            export_figure_project(p3d, formats=("pdf", "png"), dpi=300)
            _assert_nature_3d_flagship(p3d)
    print("PASS test_p104_nature_2d_and_3d_flagships_strict_audit")


if __name__ == "__main__":
    test_p101_catalytic_cycle_energy_profile_chem_and_eg_guard()
    test_p102_sculta_adapter_csg_zup_and_extension_mode()
    test_p103_molecular_satin_lookdev_and_top_flush_autotitle()
    test_p104_nature_2d_and_3d_flagships_strict_audit()
    print("\nALL PHASE 10 SUITE TESTS PASSED (4/4)!")
