"""Regression & negative guard tests welded directly from Round 1 Critical Review (B1-B4)."""
from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from poc.compositor.hybrid_compositor import compile_figure_project, parse_chem_runs
from poc.compositor.projection import project_point_3d_to_uv
from poc.figure_ir.validator import validate_ir

T07_SRC = ROOT / "poc" / "figure_ir" / "cases" / "t07_synthesis_flow.json"


def _dummy_render(color_rgb):
    def _fn(group, obj_map, colors, out_png: Path):
        out_png.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (64, 64), (*color_rgb, 255)).save(out_png)
        return {"render": {"cold": {"exit_code": 0}}}

    return _fn


def test_b1_chem_formula_tokenizer() -> None:
    runs = parse_chem_runs("Fe_3O_4@C")
    assert runs == [
        ("Fe", "normal"),
        ("3", "sub"),
        ("O", "normal"),
        ("4", "sub"),
        ("@C", "normal"),
    ], f"B1 regression: {runs}"
    assert not any(mode == "sub" and "O" in seg for seg, mode in runs), "O must never be subscripted!"

    runs_h2o = parse_chem_runs("FeCl_3·6H_2O")
    assert ("O", "normal") in runs_h2o and ("2", "sub") in runs_h2o, f"H2O failed: {runs_h2o}"

    runs_ion = parse_chem_runs("Li^+ / SO_4^2-")
    assert ("+", "super") in runs_ion and ("2-", "super") in runs_ion and ("4", "sub") in runs_ion, f"Ion failed: {runs_ion}"
    print("PASS test_b1_chem_formula_tokenizer")


def test_b2_cache_rollback_and_failure_isolation() -> None:
    base = json.loads(T07_SRC.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "proj"

        # Compile state A (red dummy image)
        ir_a = copy.deepcopy(base)
        res_a = compile_figure_project(ir_a, pdir, _dummy_render((220, 20, 20)), backend_tag="dummy")
        png_a = pdir / ir_a["edit_state"]["render_cache"]["grp_step2"]["png_rel_path"]
        assert Image.open(png_a).getpixel((0, 0))[:3] == (220, 20, 20)
        assert not Path(ir_a["edit_state"]["render_cache"]["grp_step2"]["png_rel_path"]).is_absolute()

        # Mutate to state B (blue dummy image)
        ir_b = copy.deepcopy(ir_a)
        for g in ir_b["geometry_nodes"]:
            if g["object_id"] == "obj_coreshell":
                g["params"]["shell_thickness"] = 0.35
        res_b = compile_figure_project(ir_b, pdir, _dummy_render((20, 20, 220)), backend_tag="dummy")
        assert res_b["rendered_groups"] == ["grp_step2"]
        png_b = pdir / ir_b["edit_state"]["render_cache"]["grp_step2"]["png_rel_path"]
        assert Image.open(png_b).getpixel((0, 0))[:3] == (20, 20, 220)

        # Rollback B -> A: MUST serve A's red PNG (not B's blue PNG!)
        ir_a2 = copy.deepcopy(ir_b)
        for g in ir_a2["geometry_nodes"]:
            if g["object_id"] == "obj_coreshell":
                g["params"]["shell_thickness"] = 0.24
        res_a2 = compile_figure_project(ir_a2, pdir, _dummy_render((20, 220, 20)), backend_tag="dummy")
        assert "grp_step2" in res_a2["cached_groups"]
        png_a2 = pdir / ir_a2["edit_state"]["render_cache"]["grp_step2"]["png_rel_path"]
        assert Image.open(png_a2).getpixel((0, 0))[:3] == (220, 20, 20), "B2 rollback bug: served stale B image!"

        # Failing renderer MUST raise and never poison cache
        def _fail_render(group, obj_map, colors, out_png: Path):
            out_png.write_bytes(b"corrupt")
            return {"render": {"cold": {"exit_code": 1, "stderr_tail": "simulated fail"}}}

        ir_c = copy.deepcopy(ir_a2)
        for g in ir_c["geometry_nodes"]:
            if g["object_id"] == "obj_coreshell":
                g["params"]["shell_thickness"] = 0.41
        try:
            compile_figure_project(ir_c, pdir, _fail_render, backend_tag="dummy")
            raise AssertionError("Expected failed render to raise RuntimeError")
        except RuntimeError:
            pass
    print("PASS test_b2_cache_rollback_and_failure_isolation")


def test_b3_validator_negative_suite() -> None:
    base = json.loads(T07_SRC.read_text(encoding="utf-8"))
    assert validate_ir(base) == [], f"Baseline IR unexpectedly failed: {validate_ir(base)}"

    # 1. data_derived entity missing evidence_ref -> FAIL
    ir1 = copy.deepcopy(base)
    ir1["scientific_entities"][0]["evidence_type"] = "data_derived"
    ir1["scientific_entities"][0].pop("evidence_ref", None)
    assert any("MUST specify evidence_ref" in e for e in validate_ir(ir1))

    # 2. data_derived evidence pointing to nonexistent data_file -> FAIL
    ir1b = copy.deepcopy(base)
    ir1b["evidence"].append({"id": "ev_bad_cif", "tier": "data_derived", "source": "x", "data_file": "no_such_file.cif"})
    ir1b["scientific_entities"][0]["evidence_type"] = "data_derived"
    ir1b["scientific_entities"][0]["evidence_ref"] = "ev_bad_cif"
    assert any("data_file not found" in e for e in validate_ir(ir1b))

    # 3. schematic node pointing to hypothetical entity (silent upward upgrade) -> FAIL
    ir2 = copy.deepcopy(base)
    for n in ir2["geometry_nodes"]:
        if n["object_id"] == "obj_interface":
            n["evidence_type"] = "schematic"
    assert any("EVIDENCE_UPGRADE" in e for e in validate_ir(ir2))

    # 4. IR attempting to disable require_evidence_tagging -> FAIL
    ir3 = copy.deepcopy(base)
    ir3["constraints"]["hard"]["require_evidence_tagging"] = False
    assert any("GUARD_BYPASS" in e for e in validate_ir(ir3))

    # 5. Relation referencing unknown endpoint -> FAIL
    ir4 = copy.deepcopy(base)
    ir4["scientific_relations"][0]["target_id"] = "ent_nonexistent"
    assert any("unknown target_id" in e for e in validate_ir(ir4))

    # 6. Overclaim "confirmed" inside rendered node sublabel -> FAIL
    ir5 = copy.deepcopy(base)
    for n in ir5["layout"]["nodes"]:
        if n["node_id"] == "node_step4":
            n["sublabel"] = "Confirmed Li^+ pathway"
    assert any("OVERCLAIM" in e for e in validate_ir(ir5))

    # 7. Word boundary check: "unconfirmed" MUST NOT false-positive -> PASS
    ir6 = copy.deepcopy(base)
    for n in ir6["layout"]["nodes"]:
        if n["node_id"] == "node_step4":
            n["sublabel"] = "Unconfirmed Li^+ pathway"
    assert validate_ir(ir6) == [], f"False positive on 'unconfirmed': {validate_ir(ir6)}"

    # 8. Override trying to smuggle overclaim word past validator -> FAIL in compositor
    with tempfile.TemporaryDirectory() as td:
        ir7 = copy.deepcopy(base)
        ir7["edit_state"]["user_overrides"]["node_step4"] = {"sublabel": "Experimentally verified Li^+"}
        try:
            compile_figure_project(ir7, Path(td) / "p", _dummy_render((100, 100, 100)), backend_tag="dummy")
            raise AssertionError("Expected override overclaim to fail")
        except ValueError as ex:
            assert "OVERCLAIM" in str(ex)

        # 9. Round-2 Blocker fix A: data_derived entity + schematic node -> card badge MUST be Schematic (NEVER Data!)
        ir_badge_a = copy.deepcopy(base)
        ir_badge_a["evidence"].append(
            {
                "id": "ev_real_cif",
                "tier": "data_derived",
                "source": "Wyckoff LiF Fm-3m",
                "data_file": "poc/figure_ir/data/lif_rocksalt.cif",
            }
        )
        ir_badge_a["scientific_entities"][0]["evidence_type"] = "data_derived"
        ir_badge_a["scientific_entities"][0]["evidence_ref"] = "ev_real_cif"
        # obj_beaker remains schematic (weaker than entity)
        res_ba = compile_figure_project(ir_badge_a, Path(td) / "ba", _dummy_render((100, 100, 100)), backend_tag="dummy")
        svg_ba = Path(res_ba["svg_path"]).read_text(encoding="utf-8")
        assert ">Data<" not in svg_ba, "Blocker regression: Data badge shown for schematic node!"
        from pptx import Presentation as _PptxPres
        prs_ba = _PptxPres(res_ba["pptx_path"])
        ev_sh_ba = [s.text_frame.text for s in prs_ba.slides[0].shapes if s.name == "ev_badge_node_step1"]
        assert ev_sh_ba == ["Schematic"], f"Expected PPTX badge Schematic, got {ev_sh_ba}"

        # 10. Round-2 Blocker fix B: schematic entity + user_overrides node -> hypothetical => badge MUST be Proposed!
        ir_badge_b = copy.deepcopy(base)
        ir_badge_b["edit_state"]["user_overrides"]["obj_beaker"] = {"evidence_type": "hypothetical"}
        res_bb = compile_figure_project(ir_badge_b, Path(td) / "bb", _dummy_render((100, 100, 100)), backend_tag="dummy")
        prs_bb = _PptxPres(res_bb["pptx_path"])
        ev_sh_bb = [s.text_frame.text for s in prs_bb.slides[0].shapes if s.name == "ev_badge_node_step1"]
        assert ev_sh_bb == ["Proposed"], f"Expected PPTX badge Proposed on hypothetical override, got {ev_sh_bb}"
        svg_bb = Path(res_bb["svg_path"]).read_text(encoding="utf-8")
        assert svg_bb.count(">Proposed<") == 2, f"Expected 2 Proposed badges in SVG (step1 & step4), got {svg_bb.count('>Proposed<')}"

        # 11. Path traversal in evidence.data_file -> rejected
        ir_trav = copy.deepcopy(base)
        ir_trav["evidence"].append(
            {"id": "ev_trav", "tier": "data_derived", "source": "x", "data_file": "../README.md"}
        )
        ir_trav["scientific_entities"][0]["evidence_type"] = "data_derived"
        ir_trav["scientific_entities"][0]["evidence_ref"] = "ev_trav"
        assert any("data_file not found" in e for e in validate_ir(ir_trav))

    print("PASS test_b3_validator_negative_suite (11 negative/badge/boundary cases)")


def test_b4_hard_constraints_and_locks() -> None:
    base = json.loads(T07_SRC.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "p"

        # 1. Force connector-vs-card overlap by shrinking gap -> MUST raise HARD_CONSTRAINT_FAIL
        ir_ov = copy.deepcopy(base)
        ir_ov["layout"]["nodes"][1]["x_mm"] = 40.0  # gap = 3 mm < "Hydrothermal"
        try:
            compile_figure_project(ir_ov, pdir, _dummy_render((100, 100, 100)), backend_tag="dummy")
            raise AssertionError("Expected overlap to raise ValueError")
        except ValueError as ex:
            assert "HARD_CONSTRAINT_FAIL" in str(ex)

        # 2. Enforce locked_objects: direct programmatic mutation outside user_overrides -> MUST raise LOCK_VIOLATION
        ir_lk = copy.deepcopy(base)
        ir_lk["edit_state"]["locked_objects"].append("node_step1")
        res_lk = compile_figure_project(ir_lk, pdir, _dummy_render((100, 100, 100)), backend_tag="dummy")
        # Verify PPTX dashed_arrow XML has prstDash="dash" & persisted render_cache has no absolute Windows paths
        from lxml import etree as _let
        from pptx import Presentation as _PptxPres
        prs_lk = _PptxPres(res_lk["pptx_path"])
        dashed_xml = [
            _let.tostring(s._element, encoding="unicode")
            for s in prs_lk.slides[0].shapes
            if s.name == "conn_3_4"
        ]
        assert dashed_xml and 'val="dash"' in dashed_xml[0], "PPTX conn_3_4 missing prstDash=dash!"
        saved_ir_txt = Path(res_lk["ir_path"]).read_text(encoding="utf-8")
        assert "D:\\\\" not in saved_ir_txt and "C:\\\\" not in saved_ir_txt, "render_cache leaked host absolute path!"

        # Now mutate node_step1 directly without using user_overrides
        ir_lk["layout"]["nodes"][0]["label"] = "Unauthorized overwrite"
        try:
            compile_figure_project(ir_lk, pdir, _dummy_render((100, 100, 100)), backend_tag="dummy")
            raise AssertionError("Expected locked object mutation to raise LOCK_VIOLATION")
        except ValueError as ex:
            assert "LOCK_VIOLATION" in str(ex)

    # 3. min_font_pt lower-bound guard & non-square resolution guard
    ir_mf = copy.deepcopy(base)
    ir_mf["constraints"]["hard"]["min_font_pt"] = 4.0
    assert any("GUARD_BYPASS" in e and "min_font_pt" in e for e in validate_ir(ir_mf))

    ir_ns = copy.deepcopy(base)
    ir_ns["scene_groups"][0]["camera"]["resolution"] = [640, 480]
    assert any("non-square" in e for e in validate_ir(ir_ns))

    # 4. Projection fail-fast invariants
    try:
        project_point_3d_to_uv([5.0, -5.0, 5.0], eye=[2.0, -2.0, 2.0], target=[0.0, 0.0, 0.0])
        raise AssertionError("Expected point behind camera to raise ValueError")
    except ValueError:
        pass
    try:
        project_point_3d_to_uv([0.0, 0.0, 0.0], eye=[0.0, 0.0, 5.0], target=[0.0, 0.0, 0.0], up=[0.0, 0.0, 1.0])
        raise AssertionError("Expected parallel up vector to raise ValueError")
    except ValueError:
        pass

    print("PASS test_b4_hard_constraints_and_locks")


if __name__ == "__main__":
    test_b1_chem_formula_tokenizer()
    test_b2_cache_rollback_and_failure_isolation()
    test_b3_validator_negative_suite()
    test_b4_hard_constraints_and_locks()
    print("ALL GUARD TESTS PASSED!")
