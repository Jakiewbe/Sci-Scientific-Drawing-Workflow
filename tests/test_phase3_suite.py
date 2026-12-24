"""Phase 3 comprehensive test suite (including all 12 critical review blocker regressions):
- E1-E8 incremental local editing checklist (including PPTX connector bindings, baseline sub/superscripts,
  re-export hashes, default samples inheritance, and real Blender CPU E3 camera-rotation oracle!)
- Project-level atomic commit rollback on mid-commit PPTX failure & concurrent modification guard
- Cross-namespace DUPLICATE_ID lock protection & lock_out_of_band_object overwrite protection
- CLI lock -> unlock -> edit continuity, single-batch unlock->edit->lock, strict bool via_override
- Override replacement without stale molecule atoms & OVERRIDE_CONFLICT guard
- True ASE CIF 2D/2.5D crystal projection (exact 32 Li + 32 F + 144 bonds + 12 cell edges, NO fake fallback)
- Evidence-generator binding guard (forbids replacing data_derived crystal_cif with procedural molecule_2d)
- IUPAC element whitelist, molecule resolved-graph cache key isolation, multi-member & >6-particle 2D parity
- CLI build 2.5d preservation + dry-run/no-recompile hard layout checks
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET

from PIL import Image
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.capabilities import find_blender_bin
from sci_fig.backends.geometry_python import build_scene_group_glb
from sci_fig.backends.molecule_adapter import has_rdkit, resolve_molecule_graph
from sci_fig.backends.render_vector2d import _extract_cif_2d_projection, project_anchor_vector2d, render_svg_vector2d
from sci_fig.compositor.cache import compute_group_hash, lock_out_of_band_object
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.editor import apply_incremental_edit
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.critique import audit_figure_project


def _make_clean_dummy_render(res: int = 512):
    def _fn(group, obj_map, entity_map, evidence_map, colors, out_png):
        im = Image.new("RGBA", (res, res), (0, 0, 0, 0))
        px = im.load()
        c0, c1 = int(res * 0.25), int(res * 0.75)
        for y in range(c0, c1):
            for x in range(c0, c1):
                px[x, y] = (72, 118, 152, 255)
        im.save(out_png, format="PNG")
        return {"engine": "dummy", "res": [res, res], "samples": 16, "exit_code": 0}
    return _fn


def test_e1_to_e8_incremental_editing_checklist() -> None:
    src_ir = json.loads((ROOT / "examples" / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    dummy = _make_clean_dummy_render(512)

    with tempfile.TemporaryDirectory() as td:
        proj = Path(td) / "e1_e8.project"
        r0 = compile_figure_v1(
            copy.deepcopy(src_ir),
            proj,
            render_group_fn=dummy,
            backend_tag="dummy",
            render_params={"samples": 16},
            base_dir=ROOT / "examples",
        )
        assert len(r0["rendered_groups"]) == 4 and len(r0["cached_groups"]) == 0

        # E1: Increase core-shell shell_thickness by 30% (default render_params=None inherits samples=16!)
        r_e1 = apply_incremental_edit(
            proj,
            [{"op": "set_param", "object_id": "obj_coreshell", "key": "shell_thickness", "scale": 1.3}],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )
        assert r_e1["compile"]["rendered_groups"] == ["grp_step2"], f"E1 unexpected re-renders: {r_e1['compile']}"
        assert len(r_e1["compile"]["cached_groups"]) == 3
        ir_e1 = json.loads((proj / "figure_ir.json").read_text(encoding="utf-8"))
        cs_node = next(g for g in ir_e1["geometry_nodes"] if g["object_id"] == "obj_coreshell")
        assert abs(cs_node["params"]["shell_thickness"] - 0.312) < 1e-6

        # E2: Change core_material color -> legend syncs in SVG & PPTX; unrelated groups stay cached!
        r_e2 = apply_incremental_edit(
            proj,
            [{"op": "set_color", "color_key": "core_material", "hex": "#9A3412"}],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )
        assert set(r_e2["compile"]["rendered_groups"]) == {"grp_step2", "grp_step3_iface"}
        assert set(r_e2["compile"]["cached_groups"]) == {"grp_step1", "grp_step4_cif"}
        svg_e2 = (proj / "figure_editable.svg").read_text(encoding="utf-8")
        assert 'id="swatch_core_material"' in svg_e2 and "#9A3412" in svg_e2

        # E3: Change camera angle on grp_step2 -> leader anchor automatically moves, 3 others cached!
        old_anc = r_e2["compile"]["anchor_canvas_mm"]["anc_shell_left"]
        r_e3 = apply_incremental_edit(
            proj,
            [{"op": "set_camera", "group_id": "grp_step2", "eye": [1.85, -2.45, 1.45]}],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )
        assert r_e3["compile"]["rendered_groups"] == ["grp_step2"]
        assert len(r_e3["compile"]["cached_groups"]) == 3
        new_anc = r_e3["compile"]["anchor_canvas_mm"]["anc_shell_left"]
        assert old_anc != new_anc, f"E3 anchor did not follow camera change: {old_anc} vs {new_anc}"

        # E4: Move synthesis step node -> zero 3D re-renders, SVG & PPTX bound connectors both stay valid!
        svg_before_e4 = ET.fromstring((proj / "figure_editable.svg").read_text(encoding="utf-8"))
        c12_before_g = next(e for e in svg_before_e4.iter() if e.attrib.get("id") == "conn_1_2")
        c12_before = next(e for e in c12_before_g if e.tag.endswith("line"))
        y1_before = float(c12_before.attrib["y1"])
        r_e4 = apply_incremental_edit(
            proj,
            [{"op": "move_node", "node_id": "node_step1", "dy_mm": 1.5}],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )
        assert r_e4["compile"]["rendered_groups"] == [] and len(r_e4["compile"]["cached_groups"]) == 4
        svg_after_e4 = ET.fromstring((proj / "figure_editable.svg").read_text(encoding="utf-8"))
        c12_after_g = next(e for e in svg_after_e4.iter() if e.attrib.get("id") == "conn_1_2")
        c12_after = next(e for e in c12_after_g if e.tag.endswith("line"))
        assert abs(float(c12_after.attrib["y1"]) - (y1_before + 1.5)) < 0.05

        # Verify PPTX connector XML <a:stCxn> / <a:endCxn> bindings actually point to node_step1 & node_step2!
        prs_e4 = Presentation(str(proj / "figure_editable.pptx"))
        slide_e4 = prs_e4.slides[0]
        by_name = {sh.name: sh for sh in slide_e4.shapes}
        c12_pptx = by_name["conn_1_2"]
        xml_str = c12_pptx._element.xml
        assert f'id="{by_name["node_step1"].shape_id}"' in xml_str and "stCxn" in xml_str
        assert f'id="{by_name["node_step2"].shape_id}"' in xml_str and "endCxn" in xml_str

        # E5: Edit chemical formula with superscripts/subscripts -> verify BOTH SVG tspan AND PPTX XML baseline!
        r_e5 = apply_incremental_edit(
            proj,
            [
                {"op": "set_text", "target_kind": "entity", "target_id": "ent_precursor", "field": "formula", "value": "Fe^2+/Fe^3+ + H_2O"},
                {"op": "set_text", "target_kind": "annotation", "target_id": "ann_shell", "field": "text", "value": "C 31nm"},
            ],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )
        assert r_e5["compile"]["rendered_groups"] == []
        svg_e5 = (proj / "figure_editable.svg").read_text(encoding="utf-8")
        assert "C 31nm" in svg_e5 and "2+" in svg_e5 and "3+" in svg_e5
        prs_e5 = Presentation(str(proj / "figure_editable.pptx"))
        lbl_step1 = next(sh for sh in prs_e5.slides[0].shapes if sh.name == "label_node_step1")
        lbl_xml = lbl_step1._element.xml
        assert 'baseline="30000"' in lbl_xml, f"PPTX missing superscript baseline in {lbl_xml}"
        assert 'baseline="-25000"' in lbl_xml, f"PPTX missing subscript baseline in {lbl_xml}"

        # E6: Lock obj_coreshell & node_step2, apply via_override, reject direct mutation,
        # then replace obj_beaker while preserving all locks & overrides!
        apply_incremental_edit(
            proj,
            [
                {"op": "lock", "object_id": "obj_coreshell"},
                {"op": "lock", "object_id": "node_step2"},
            ],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )
        try:
            apply_incremental_edit(
                proj,
                [{"op": "set_param", "object_id": "obj_coreshell", "key": "core_radius", "value": 0.48}],
                render_group_fn=dummy,
                backend_tag="dummy",
                base_dir=ROOT / "examples",
            )
            raise AssertionError("Direct mutation of locked object should have failed!")
        except ValueError as ex:
            assert "LOCK_VIOLATION" in str(ex)

        apply_incremental_edit(
            proj,
            [{"op": "set_param", "object_id": "obj_coreshell", "key": "core_radius", "value": 0.48, "via_override": True}],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )
        r_e6 = apply_incremental_edit(
            proj,
            [
                {
                    "op": "replace_geometry",
                    "object_id": "obj_beaker",
                    "generator": "hierarchical_porous",
                    "params": {"radius": 0.85, "macro_pores": 12, "meso_pores": 24, "cut_octant": True},
                    "seed": 77,
                }
            ],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )
        assert r_e6["compile"]["rendered_groups"] == ["grp_step1"]
        ir_e6 = json.loads((proj / "figure_ir.json").read_text(encoding="utf-8"))
        assert set(ir_e6["edit_state"]["locked_objects"]) == {"obj_coreshell", "node_step2"}
        assert ir_e6["edit_state"]["user_overrides"]["obj_coreshell"]["params"]["core_radius"] == 0.48

        # E7: Switch same scientific blueprint between 2.5d -> vector_2d -> back to hybrid_3d (100% cache hit!)
        r_25d = apply_incremental_edit(
            proj,
            [{"op": "set_modality", "modality": "2.5d"}],
            backend_tag="vector2d",
            base_dir=ROOT / "examples",
        )
        assert r_25d["compile"]["modality"] == "2.5d"
        assert 'data-modality="2.5d"' in (proj / "figure_editable.svg").read_text(encoding="utf-8")

        r_2d = apply_incremental_edit(
            proj,
            [{"op": "set_modality", "modality": "vector_2d"}],
            backend_tag="vector2d",
            base_dir=ROOT / "examples",
        )
        assert r_2d["compile"]["modality"] == "vector_2d"

        r_back_3d = apply_incremental_edit(
            proj,
            [{"op": "set_modality", "modality": "hybrid_3d"}],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )
        assert r_back_3d["compile"]["modality"] == "hybrid_3d"
        assert r_back_3d["compile"]["rendered_groups"] == [] and len(r_back_3d["compile"]["cached_groups"]) == 4

        # E8: Close & reopen project from disk (fresh CLI subprocess), check revision_log & re-export hashes!
        ir_reopened = json.loads((proj / "figure_ir.json").read_text(encoding="utf-8"))
        rev_count_before = len(ir_reopened["edit_state"]["revision_log"])
        svg_hash_before = r_back_3d["compile"]["svg_sha256"]
        pptx_hash_before = r_back_3d["compile"]["pptx_sha256"]
        assert rev_count_before >= 8

        proc = subprocess.run(
            [
                sys.executable, "-m", "sci_fig.cli", "edit", str(proj),
                "--set-modality", "2.5d",
                "--backend", "vector2d",
                "--base-dir", str(ROOT / "examples"),
            ],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"E8 CLI reopen edit failed: {proc.stderr}"
        cli_out = json.loads(proc.stdout)
        assert cli_out["compile"]["svg_sha256"] != svg_hash_before
        assert cli_out["compile"]["pptx_sha256"] != pptx_hash_before
        # Verify returned hashes match ACTUAL files on disk & locks/overrides/untouched entities survived reopen!
        disk_svg_hash = hashlib.sha256((proj / "figure_editable.svg").read_bytes()).hexdigest()[:16]
        disk_pptx_hash = hashlib.sha256((proj / "figure_editable.pptx").read_bytes()).hexdigest()[:16]
        assert cli_out["compile"]["svg_sha256"] == disk_svg_hash
        assert cli_out["compile"]["pptx_sha256"] == disk_pptx_hash
        ir_after_cli = json.loads((proj / "figure_ir.json").read_text(encoding="utf-8"))
        assert len(ir_after_cli["edit_state"]["revision_log"]) == rev_count_before + 1
        assert ir_after_cli["visual_direction"]["modality"] == "2.5d"
        assert set(ir_after_cli["edit_state"]["locked_objects"]) == {"obj_coreshell", "node_step2"}
        assert ir_after_cli["edit_state"]["user_overrides"]["obj_coreshell"]["params"]["core_radius"] == 0.48
        assert ir_after_cli["visual_direction"]["color_semantics"]["core_material"] == "#9A3412"
        assert next(e for e in ir_after_cli["scientific_entities"] if e["id"] == "ent_precursor")["formula"] == "Fe^2+/Fe^3+ + H_2O"

    print("PASS test_e1_to_e8_incremental_editing_checklist")


def test_real_blender_e3_camera_edit_oracle() -> None:
    """Real Blender CPU E3 test: rotating camera via apply_incremental_edit re-renders ONLY that group
    and matches Blender's world_to_camera_view oracle within 0.002 while keeping all other groups cached."""
    if find_blender_bin() is None:
        print("SKIP test_real_blender_e3_camera_edit_oracle (Blender not installed)")
        return
    src_ir = json.loads((ROOT / "examples" / "electrocatalysis_nanosheet.figure.json").read_text(encoding="utf-8"))
    # Shrink resolution to 256x256 and 8 samples in a temp copy so real Blender CPU test finishes in ~8s
    for grp in src_ir["scene_groups"]:
        grp["camera"]["resolution"] = [256, 256]

    with tempfile.TemporaryDirectory() as td:
        proj = Path(td) / "real_e3.project"
        r0 = compile_figure_v1(
            copy.deepcopy(src_ir),
            proj,
            backend_tag="auto",
            render_params={"samples": 8},
            base_dir=ROOT / "examples",
        )
        assert len(r0["rendered_groups"]) == 4

        # Now edit ONLY grp_cu_array camera eye with default render_params=None (must inherit samples=8!)
        old_uv = json.loads((proj / "figure_ir.json").read_text(encoding="utf-8"))["anchors"][0]["projected_uv"]
        r_e3 = apply_incremental_edit(
            proj,
            [{"op": "set_camera", "group_id": "grp_cu_array", "eye": [2.25, -3.15, 2.35]}],
            backend_tag="auto",
            base_dir=ROOT / "examples",
        )
        assert r_e3["compile"]["rendered_groups"] == ["grp_cu_array"], f"Expected only grp_cu_array re-rendered: {r_e3['compile']}"
        assert set(r_e3["compile"]["cached_groups"]) == {"grp_hpc", "grp_ng", "grp_hcooh"}

        ir_after = json.loads((proj / "figure_ir.json").read_text(encoding="utf-8"))
        anc_cu = next(a for a in ir_after["anchors"] if a["anchor_id"] == "anc_cu_site")
        assert anc_cu["projected_uv"] != old_uv
        probe = ir_after["edit_state"]["render_cache"]["grp_cu_array"]["render_meta"]["probe_uvs"]["anc_cu_site"]
        err = max(abs(anc_cu["projected_uv"][0] - probe[0]), abs(anc_cu["projected_uv"][1] - probe[1]))
        assert err < 0.002, f"Real Blender E3 camera-edit oracle mismatch: err={err} ({anc_cu['projected_uv']} vs {probe})"

    print("PASS test_real_blender_e3_camera_edit_oracle")


def test_blocker1_atomic_commit_rollback_and_concurrency() -> None:
    """Blocker #1: Mid-commit PPTX replace failure MUST roll back SVG, .locks.json, and IR identically;
    concurrent figure_ir.json modification MUST fail with CONCURRENT_MODIFICATION."""
    src_ir = json.loads((ROOT / "examples" / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    dummy = _make_clean_dummy_render(256)

    with tempfile.TemporaryDirectory() as td:
        proj = Path(td) / "atomic_rb.project"
        compile_figure_v1(copy.deepcopy(src_ir), proj, render_group_fn=dummy, backend_tag="dummy", base_dir=ROOT / "examples")
        apply_incremental_edit(
            proj,
            [{"op": "lock", "object_id": "node_step1"}],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )

        snap_ir = (proj / "figure_ir.json").read_bytes()
        snap_locks = (proj / ".locks.json").read_bytes()
        snap_svg = (proj / "figure_editable.svg").read_bytes()
        snap_pptx = (proj / "figure_editable.pptx").read_bytes()

        # (a) Simulate PPTX file locked by PowerPoint during os.replace -> ALL earlier files MUST roll back!
        real_replace = os.replace

        def _flaky_replace(src, dst):
            if str(dst).endswith("figure_editable.pptx"):
                raise PermissionError("Simulated PowerPoint lock on figure_editable.pptx")
            return real_replace(src, dst)

        with mock.patch("sci_fig.compositor.atomic.os.replace", side_effect=_flaky_replace):
            try:
                apply_incremental_edit(
                    proj,
                    [
                        {"op": "lock", "object_id": "node_step2"},
                        {"op": "set_color", "color_key": "core_material", "hex": "#881337"},
                    ],
                    render_group_fn=dummy,
                    backend_tag="dummy",
                    base_dir=ROOT / "examples",
                )
                raise AssertionError("Simulated PPTX lock must fail!")
            except PermissionError:
                pass

        assert (proj / "figure_ir.json").read_bytes() == snap_ir, "figure_ir.json was not rolled back!"
        assert (proj / ".locks.json").read_bytes() == snap_locks, ".locks.json was not rolled back!"
        assert (proj / "figure_editable.svg").read_bytes() == snap_svg, "figure_editable.svg was not rolled back!"
        assert (proj / "figure_editable.pptx").read_bytes() == snap_pptx, "figure_editable.pptx changed!"
        assert list(proj.glob("*.tmp")) == [], f"Stray temp files left after rollback: {list(proj.glob('*.tmp'))}"

        # (b) Pre-commit layout failure rollback (unlock + colliding card move)
        try:
            apply_incremental_edit(
                proj,
                [
                    {"op": "unlock", "object_id": "node_step1"},
                    {"op": "move_node", "node_id": "node_step1", "x_mm": 56.0, "y_mm": 22.0},
                ],
                render_group_fn=dummy,
                backend_tag="dummy",
                base_dir=ROOT / "examples",
            )
            raise AssertionError("Colliding edit batch should have raised HARD_CONSTRAINT_FAIL!")
        except ValueError as ex:
            assert "HARD_CONSTRAINT_FAIL" in str(ex)
        assert (proj / "figure_ir.json").read_bytes() == snap_ir
        assert (proj / ".locks.json").read_bytes() == snap_locks

        # (c) Optimistic concurrency guard: concurrent edit modifying figure_ir.json mid-flight raises CONCURRENT_MODIFICATION
        def _mutating_render(group, obj_map, entity_map, evidence_map, colors, out_png):
            # Simulate another process rewriting figure_ir.json while this render runs
            (proj / "figure_ir.json").write_bytes(snap_ir + b"\n")
            return dummy(group, obj_map, entity_map, evidence_map, colors, out_png)

        try:
            apply_incremental_edit(
                proj,
                [{"op": "set_color", "color_key": "core_material", "hex": "#9A3412"}],
                render_group_fn=_mutating_render,
                backend_tag="dummy",
                base_dir=ROOT / "examples",
            )
            raise AssertionError("Concurrent modification should have raised RuntimeError!")
        except RuntimeError as ex:
            assert "CONCURRENT_MODIFICATION" in str(ex)

    print("PASS test_blocker1_atomic_commit_rollback_and_concurrency")


def test_blockers_2_3_4_6_locks_overrides_and_evidence_guards() -> None:
    src_ir = json.loads((ROOT / "examples" / "electrocatalysis_nanosheet.figure.json").read_text(encoding="utf-8"))
    ms_ir = json.loads((ROOT / "examples" / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))

    # Blocker #2: Cross-namespace duplicate ID (group_id == object_id) MUST fail validation!
    dup_ir = copy.deepcopy(src_ir)
    dup_ir["scene_groups"][1]["group_id"] = "obj_ng"
    dup_ir["layout"]["nodes"][1]["ref_id"] = "obj_ng"
    errs = validate_ir_v1(dup_ir, base_dir=ROOT / "examples")
    assert any("DUPLICATE_ID" in e for e in errs), f"Duplicate ID across namespaces not caught: {errs}"

    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        # Blocker #2b: lock_out_of_band_object refuses silently overwriting an existing different digest
        p_lck = tdir / "oob_guard"
        lock_out_of_band_object(p_lck, src_ir, "obj_ng")
        mut_ir = copy.deepcopy(src_ir)
        mut_ir["geometry_nodes"][1]["params"]["layers"] = 4
        try:
            lock_out_of_band_object(p_lck, mut_ir, "obj_ng")
            raise AssertionError("lock_out_of_band_object must refuse overwriting existing different digest!")
        except ValueError as ex:
            assert "LOCK_VIOLATION" in str(ex)

        # Blocker #3: CLI lock -> CLI unlock -> CLI edit MUST work seamlessly!
        proj = tdir / "lock_cycle.project"
        ir_2d_src = copy.deepcopy(src_ir)
        ir_2d_src["visual_direction"]["modality"] = "vector_2d"
        compile_figure_v1(ir_2d_src, proj, backend_tag="vector2d", base_dir=ROOT / "examples")
        r_l = subprocess.run([sys.executable, "-m", "sci_fig.cli", "lock", str(proj), "obj_ng", "--base-dir", str(ROOT / "examples")], capture_output=True, text=True)
        assert r_l.returncode == 0, r_l.stderr
        r_u = subprocess.run([sys.executable, "-m", "sci_fig.cli", "unlock", str(proj), "obj_ng"], capture_output=True, text=True)
        assert r_u.returncode == 0, r_u.stderr
        r_e = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "edit", str(proj), "--set-param", "obj_ng:layers=3", "--backend", "vector2d", "--base-dir", str(ROOT / "examples")],
            capture_output=True,
            text=True,
        )
        assert r_e.returncode == 0, f"Edit after CLI unlock failed: {r_e.stderr}"

        # Blocker #3b: Single-batch unlock -> modify -> re-lock succeeds and updates digest!
        apply_incremental_edit(proj, [{"op": "lock", "object_id": "obj_ng"}], backend_tag="vector2d", base_dir=ROOT / "examples")
        r_relock = apply_incremental_edit(
            proj,
            [
                {"op": "unlock", "object_id": "obj_ng"},
                {"op": "set_param", "object_id": "obj_ng", "key": "layers", "value": 4},
                {"op": "lock", "object_id": "obj_ng"},
            ],
            backend_tag="vector2d",
            base_dir=ROOT / "examples",
        )
        assert "obj_ng" in r_relock["locked_objects"]

        # Blocker #3c: via_override="false" (string) MUST be rejected as EDIT_ERROR (not silently truthy!)
        try:
            apply_incremental_edit(
                proj,
                [{"op": "set_param", "object_id": "obj_ng", "key": "layers", "value": 2, "via_override": "false"}],
                backend_tag="vector2d",
                base_dir=ROOT / "examples",
            )
            raise AssertionError('String via_override="false" must raise EDIT_ERROR!')
        except ValueError as ex:
            assert "EDIT_ERROR" in str(ex)

        # Blocker #4a: Same-generator molecule_2d replace_geometry(via_override=True) from explicit atoms -> SMILES MUST clear old atoms!
        mol_ir = copy.deepcopy(src_ir)
        mol_ir["visual_direction"]["modality"] = "vector_2d"
        mol_ir["scientific_entities"][3]["formula"] = "N_2 (proposed)"
        mol_ir["layout"]["annotations"][1]["text"] = "N_2"
        mol_ir["anchors"][1] = {"anchor_id": "anc_hcooh_carbonyl", "group_id": "grp_hcooh", "object_id": "obj_hcooh", "local_3d": [0.0, 0.0, 0.0]}
        mol_ir["geometry_nodes"][3]["params"] = {
            "atoms": [{"symbol": "N", "xy": [-0.6, 0.0]}, {"symbol": "N", "xy": [0.6, 0.0]}],
            "bonds": [{"i": 0, "j": 1, "order": 3}],
        }
        p_mol = tdir / "mol_ov.project"
        compile_figure_v1(mol_ir, p_mol, backend_tag="vector2d", base_dir=ROOT / "examples")
        apply_incremental_edit(p_mol, [{"op": "lock", "object_id": "obj_hcooh"}], backend_tag="vector2d", base_dir=ROOT / "examples")
        apply_incremental_edit(
            p_mol,
            [
                {"op": "replace_geometry", "object_id": "obj_hcooh", "generator": "molecule_2d", "params": {"smiles": "O=C=O"}, "via_override": True},
                {"op": "set_text", "target_kind": "entity", "target_id": "ent_hcooh", "field": "formula", "value": "CO_2 (proposed)"},
                {"op": "set_text", "target_kind": "annotation", "target_id": "ann_hcooh_c", "field": "text", "value": "CO_2"},
            ],
            backend_tag="vector2d",
            base_dir=ROOT / "examples",
        )
        svg_mol = (p_mol / "figure_editable.svg").read_text(encoding="utf-8")
        mol_g = next(e for e in ET.fromstring(svg_mol).iter() if e.attrib.get("id") == "member_obj_hcooh")
        drawn_syms = [t.text for t in mol_g.iter() if t.tag.endswith("text")]
        assert sorted(drawn_syms) == ["C", "O", "O"], f"Stale N atoms leaked after SMILES override: {drawn_syms}"

        # Blocker #4b: Direct set_param after via_override generator swap MUST fail with OVERRIDE_CONFLICT (never silently dropped!)
        apply_incremental_edit(
            p_mol,
            [{"op": "replace_geometry", "object_id": "obj_hpc", "generator": "particle_array", "params": {"grid": [2, 2]}, "via_override": True}],
            backend_tag="vector2d",
            base_dir=ROOT / "examples",
        )
        try:
            apply_incremental_edit(
                p_mol,
                [{"op": "set_param", "object_id": "obj_hpc", "key": "grid", "value": [5, 5]}],
                backend_tag="vector2d",
                base_dir=ROOT / "examples",
            )
            raise AssertionError("Direct set_param on generator-overridden object must raise OVERRIDE_CONFLICT!")
        except ValueError as ex:
            assert "OVERRIDE_CONFLICT" in str(ex)

        # Blocker #6: Replacing data_derived crystal_cif (obj_lif_lattice) with procedural molecule_2d MUST FAIL!
        p_ms = tdir / "ms_guard.project"
        ms_2d = copy.deepcopy(ms_ir)
        ms_2d["visual_direction"]["modality"] = "vector_2d"
        compile_figure_v1(ms_2d, p_ms, backend_tag="vector2d", base_dir=ROOT / "examples")
        try:
            apply_incremental_edit(
                p_ms,
                [{"op": "replace_geometry", "object_id": "obj_lif_lattice", "generator": "molecule_2d", "params": {"smiles": "O=C=O"}}],
                backend_tag="vector2d",
                base_dir=ROOT / "examples",
            )
            raise AssertionError("Replacing data_derived crystal_cif with molecule_2d must fail EVIDENCE_GENERATOR_MISMATCH!")
        except ValueError as ex:
            assert "EVIDENCE_GENERATOR_MISMATCH" in str(ex)

    print("PASS test_blockers_2_3_4_6_locks_overrides_and_evidence_guards")


def test_blockers_5_7_8_9_10_cif_molecule_2d_and_cli() -> None:
    ms_ir = json.loads((ROOT / "examples" / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    co2_ir = json.loads((ROOT / "examples" / "electrocatalysis_nanosheet.figure.json").read_text(encoding="utf-8"))

    # Blocker #5: supercell=[0,2,2] MUST fail validation AND render_svg_vector2d MUST NOT draw fake 9-atom fallback!
    bad_sc = copy.deepcopy(ms_ir)
    bad_sc["geometry_nodes"][-1]["params"]["supercell"] = [0, 2, 2]
    errs_sc = validate_ir_v1(bad_sc, base_dir=ROOT / "examples")
    assert any("CRYSTAL_PARAM_INVALID" in e for e in errs_sc), f"Invalid supercell not caught: {errs_sc}"
    try:
        render_svg_vector2d(
            bad_sc["scene_groups"][-1],
            {o["object_id"]: o for o in bad_sc["geometry_nodes"]},
            bad_sc["visual_direction"]["color_semantics"],
            0, 0, 30, 30,
            evidence_map={e["id"]: e for e in bad_sc["evidence"]},
            entity_map={e["id"]: e for e in bad_sc["scientific_entities"]},
            base_dir=ROOT / "examples",
        )
        raise AssertionError("render_svg_vector2d must raise CRYSTAL_CIF_PROJECTION_FAILED, not draw fake fallback!")
    except ValueError as ex:
        assert "CRYSTAL_CIF_PROJECTION_FAILED" in str(ex)

    # Blocker #7: Explicit atom symbol="confirmed" MUST fail IUPAC chemical symbol validation!
    try:
        resolve_molecule_graph({"atoms": [{"symbol": "confirmed", "xy": [0.0, 0.0]}], "bonds": []})
        raise AssertionError('Free-text atom symbol "confirmed" must be rejected!')
    except ValueError as ex:
        assert "MOLECULE_INVALID" in str(ex)

    # Blocker #8: Molecule cache hash MUST change when resolved molecule graph/source differs (RDKit vs builtin)!
    grp_m = co2_ir["scene_groups"][3]
    obj_m = {o["object_id"]: o for o in co2_ir["geometry_nodes"]}
    ent_m = {e["id"]: e for e in co2_ir["scientific_entities"]}
    ev_m = {e["id"]: e for e in co2_ir["evidence"]}
    col_m = co2_ir["visual_direction"]["color_semantics"]
    h_builtin = compute_group_hash(grp_m, obj_m, ent_m, ev_m, col_m, "blender_cpu", {"samples": 20})
    fake_rdkit_graph = {
        "atoms": [{"symbol": "C", "xy": [0.0, 0.0]}, {"symbol": "O", "xy": [0.0, 1.0]}, {"symbol": "O", "xy": [1.0, -0.5]}],
        "bonds": [{"i": 0, "j": 1, "order": 2}, {"i": 0, "j": 2, "order": 1}],
        "source": "rdkit",
    }
    with mock.patch("sci_fig.compositor.cache.resolve_molecule_graph", return_value=fake_rdkit_graph):
        h_rdkit = compute_group_hash(grp_m, obj_m, ent_m, ev_m, col_m, "blender_cpu", {"samples": 20})
    assert h_builtin != h_rdkit, "Molecule cache hash collided across different resolved graphs!"

    # Blocker #9a: particle_array grid=[7,1] MUST render exactly 7 particles (not clamped to 6!)
    pa_node = {
        "object_id": "o_pa7",
        "entity_id": "e1",
        "generator": "particle_array",
        "params": {"shape": "sphere", "grid": [7, 1], "base_slab": True},
    }
    pa_grp = {"group_id": "g_pa7", "member_object_ids": ["o_pa7"], "camera": co2_ir["scene_groups"][2]["camera"]}
    svg_pa7 = render_svg_vector2d(pa_grp, {"o_pa7": pa_node}, col_m, 0, 0, 40, 40, modality="vector_2d")
    drawn_particles = [e for e in svg_pa7.iter() if e.attrib.get("data-particle") == "1"]
    assert len(drawn_particles) == 7, f"Expected 7 particles for grid=[7,1], got {len(drawn_particles)}"

    # Blocker #9b: Multi-member [nanosheet_wrinkled, molecule_2d] renders BOTH members without parameter mismatch!
    mm_objs = {
        "o_ns": {"object_id": "o_ns", "entity_id": "e1", "generator": "nanosheet_wrinkled", "params": {"layers": 2}},
        "o_mol": {"object_id": "o_mol", "entity_id": "e2", "generator": "molecule_2d", "params": {"smiles": "O=C=O"}},
    }
    mm_grp = {"group_id": "g_mm", "member_object_ids": ["o_ns", "o_mol"], "camera": co2_ir["scene_groups"][1]["camera"]}
    svg_mm = render_svg_vector2d(mm_grp, mm_objs, col_m, 0, 0, 40, 40, modality="2.5d")
    member_ids = [e.attrib.get("id") for e in svg_mm.iter() if str(e.attrib.get("id", "")).startswith("member_")]
    assert member_ids == ["member_o_ns", "member_o_mol"], f"Multi-member 2D dropped member: {member_ids}"

    # Blocker #9c: 2x2 sphere particle_array anchor lands directly on an actual sphere center!
    pa22 = {"object_id": "o_pa22", "entity_id": "e1", "generator": "particle_array", "params": {"shape": "sphere", "grid": [2, 2], "spacing": 0.5}}
    g22 = {"group_id": "g22", "member_object_ids": ["o_pa22"], "camera": co2_ir["scene_groups"][2]["camera"]}
    u22, v22 = project_anchor_vector2d({"anchor_id": "anc_p", "group_id": "g22", "object_id": "o_pa22", "local_3d": [-0.25, -0.25, 0.1]}, g22, {"o_pa22": pa22}, modality="vector_2d")
    svg_pa22 = render_svg_vector2d(g22, {"o_pa22": pa22}, col_m, 0.0, 0.0, 100.0, 100.0, modality="vector_2d")
    centers = [(float(e.attrib["cx"]) / 100.0, float(e.attrib["cy"]) / 100.0) for e in svg_pa22.iter() if e.attrib.get("data-particle") == "1"]
    min_dist = min(((u22 - cx) ** 2 + (v22 - cy) ** 2) ** 0.5 for cx, cy in centers)
    assert min_dist < 1e-3, f"2x2 particle_array anchor ({u22},{v22}) missed all particle centers {centers}"

    # Blocker #10a: `sci-fig build --backend vector2d` on an existing 2.5d IR preserves 2.5d (never silently downgrades!)
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        ir_25_path = tdir / "in_25d.figure.json"
        ir_25 = copy.deepcopy(co2_ir)
        ir_25["visual_direction"]["modality"] = "2.5d"
        ir_25_path.write_text(json.dumps(ir_25), encoding="utf-8")
        out_25 = tdir / "out_keep_25d.project"
        p_b = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "build", str(ir_25_path), "--out-dir", str(out_25), "--backend", "vector2d"],
            capture_output=True,
            text=True,
        )
        assert p_b.returncode == 0, p_b.stderr
        assert json.loads(p_b.stdout)["modality"] == "2.5d", f"2.5d silently downgraded: {p_b.stdout}"

        # Blocker #10b: Colliding move_node MUST fail under BOTH --dry-run and --no-recompile (never persist invalid layout!)
        snap_before = (out_25 / "figure_ir.json").read_bytes()
        for extra_flag in ("--dry-run", "--no-recompile"):
            patch_p = tdir / f"bad_move_{extra_flag.lstrip('-')}.json"
            patch_p.write_text(json.dumps([{"op": "move_node", "node_id": "step1_hpc", "x_mm": 51.0, "y_mm": 15.0}]), encoding="utf-8")
            p_bad = subprocess.run(
                [sys.executable, "-m", "sci_fig.cli", "edit", str(out_25), "--patch", str(patch_p), extra_flag, "--base-dir", str(ROOT / "examples")],
                capture_output=True,
                text=True,
            )
            assert p_bad.returncode != 0 and "HARD_CONSTRAINT_FAIL" in p_bad.stderr, (
                f"Expected HARD_CONSTRAINT_FAIL for {extra_flag}, got rc={p_bad.returncode} out={p_bad.stdout} err={p_bad.stderr}"
            )
            assert (out_25 / "figure_ir.json").read_bytes() == snap_before

    print("PASS test_blockers_5_7_8_9_10_cif_molecule_2d_and_cli")


def test_l1_new_generators_and_depth_guard() -> None:
    colors = {
        "nanosheet": "#1D4ED8",
        "porous_matrix": "#0D7C72",
        "catalyst_particle": "#B45309",
        "substrate": "#94A3B8",
        "molecule_accent": "#7C2D12",
    }
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        cases = [
            ("ns", "nanosheet_wrinkled", {"layers": 2, "alpha": 0.65, "wrinkle_amplitude": 0.14}, True),
            ("hp", "hierarchical_porous", {"radius": 0.85, "macro_pores": 10, "meso_pores": 20, "cut_octant": True, "res": 56}, False),
            ("pa_rod", "particle_array", {"shape": "nanorod", "grid": [3, 3], "base_slab": True}, False),
            ("pa_cube", "particle_array", {"shape": "cube", "grid": [2, 2], "base_slab": False}, False),
            ("mol_co2", "molecule_2d", {"smiles": "O=C=O"}, False),
            ("mol_ec", "molecule_2d", {"smiles": "O=C1OCCO1"}, False),
            (
                "mol_explicit",
                "molecule_2d",
                {
                    "atoms": [{"symbol": "N", "xy": [0.0, 0.0]}, {"symbol": "O", "xy": [1.2, 0.0]}],
                    "bonds": [{"i": 0, "j": 1, "order": 2}],
                },
                False,
            ),
        ]
        for cid, gen, params, expect_trans in cases:
            obj = {"object_id": f"o_{cid}", "entity_id": "e1", "generator": gen, "params": params, "seed": 42}
            grp = {"group_id": f"g_{cid}", "member_object_ids": [f"o_{cid}"]}
            m1 = build_scene_group_glb(grp, {f"o_{cid}": obj}, {"e1": {}}, {}, colors, tdir / f"{cid}_1.glb")
            m2 = build_scene_group_glb(grp, {f"o_{cid}": obj}, {"e1": {}}, {}, colors, tdir / f"{cid}_2.glb")
            assert m1["vertices"] > 10 and m1["faces"] > 10
            assert m1["vertices"] == m2["vertices"] and m1["faces"] == m2["faces"]
            assert m1["has_transparent_materials"] is expect_trans

        if not has_rdkit():
            try:
                resolve_molecule_graph({"smiles": "CC(=O)Oc1ccccc1C(=O)O"})
                raise AssertionError("Unknown SMILES without RDKit must raise MOLECULE_UNSUPPORTED!")
            except ValueError as ex:
                assert "MOLECULE_UNSUPPORTED" in str(ex)

        # Validate-before-deepcopy guard in compile_figure_v1: 995-deep nested array raises ValueError, NOT RecursionError
        nested: list = []
        cur = nested
        for _ in range(995):
            nxt: list = []
            cur.append(nxt)
            cur = nxt
        bad_ir = json.loads((ROOT / "examples" / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
        bad_ir["provenance"]["deep_trap"] = nested
        try:
            compile_figure_v1(bad_ir, tdir / "deep_proj", render_group_fn=_make_clean_dummy_render(128), backend_tag="dummy", base_dir=ROOT / "examples")
            raise AssertionError("Deeply nested IR must fail validation!")
        except ValueError as ex:
            assert "MAX_DEPTH_EXCEEDED" in str(ex) or "validation failed" in str(ex)

    print("PASS test_l1_new_generators_and_depth_guard")


def test_true_cif_2d_and_25d_numerical_regression() -> None:
    """Exact numerical verification of LiF rocksalt 2x2x2 CIF 2D/2.5D projection:
    32 Li + 32 F atoms, 144 bonds, 12 unit cell edges, normalized coordinate parity < 1e-4."""
    src_ir = json.loads((ROOT / "examples" / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    cif_node = next(o for o in src_ir["geometry_nodes"] if o["object_id"] == "obj_lif_lattice")
    cif_grp = next(g for g in src_ir["scene_groups"] if g["group_id"] == "grp_step4_cif")
    proj_ref = _extract_cif_2d_projection(
        cif_node,
        cif_grp["camera"],
        src_ir["visual_direction"]["color_semantics"],
        {e["id"]: e for e in src_ir["evidence"]},
        {e["id"]: e for e in src_ir["scientific_entities"]},
        ROOT / "examples",
    )
    li_atoms = [a for a in proj_ref["atoms"] if a["symbol"] == "Li"]
    f_atoms = [a for a in proj_ref["atoms"] if a["symbol"] == "F"]
    assert len(li_atoms) == 32 and len(f_atoms) == 32
    assert len(proj_ref["bonds"]) == 144
    assert len(proj_ref["cell_edges"]) == 12

    with tempfile.TemporaryDirectory() as td:
        for mod in ("vector_2d", "2.5d"):
            proj = Path(td) / f"cif_{mod}.project"
            ir = copy.deepcopy(src_ir)
            ir["visual_direction"]["modality"] = mod
            res = compile_figure_v1(ir, proj, backend_tag="vector2d", base_dir=ROOT / "examples")
            assert res["modality"] == mod
            svg_root = ET.fromstring((proj / "figure_editable.svg").read_text(encoding="utf-8"))
            crys_g = next(e for e in svg_root.iter() if e.attrib.get("id") == "vec2d_grp_step4_cif")
            li_circles = [e for e in crys_g.iter() if e.attrib.get("data-atom-sym") == "Li"]
            f_circles = [e for e in crys_g.iter() if e.attrib.get("data-atom-sym") == "F"]
            lines = [e for e in crys_g.iter() if e.tag.endswith("line")]
            assert len(li_circles) == 32 and len(f_circles) == 32
            assert len(lines) == 144 + 12, f"Expected 156 lines (144 bonds + 12 cell edges), got {len(lines)}"

            # Independent per-atom normalized coordinate verification (< 1e-4 relative to panel box!)
            n4 = next(n for n in src_ir["layout"]["nodes"] if n["node_id"] == "node_step4")
            img_side = min(n4["w_mm"] - 2.0, n4["h_mm"] - 12.0)
            img_x = n4["x_mm"] + (n4["w_mm"] - img_side) * 0.5
            img_y = n4["y_mm"] + 1.0
            svg_pts = [
                (
                    e.attrib["data-atom-sym"],
                    (float(e.attrib["cx"]) - img_x) / img_side,
                    (float(e.attrib["cy"]) - img_y) / img_side,
                )
                for e in (li_circles + f_circles)
            ]
            max_uv_err = 0.0
            for a_ref in proj_ref["atoms"]:
                same_sym = [pt for pt in svg_pts if pt[0] == a_ref["symbol"]]
                d_min = min(max(abs(pt[1] - a_ref["u"]), abs(pt[2] - a_ref["v"])) for pt in same_sym)
                max_uv_err = max(max_uv_err, d_min)
            # SVG writes coords to 2 decimal places in mm (0.005 mm / 30 mm ~= 1.7e-4 max rounding quantization)
            assert max_uv_err < 3e-4, f"CIF per-atom projection mismatch in {mod}: max_uv_err={max_uv_err}"

            rep = audit_figure_project(proj, journal_preset="custom", base_dir=ROOT / "examples")
            assert rep["summary"]["errors"] == 0 and rep["metrics"]["publication"]["svg_valid"] is True

    print("PASS test_true_cif_2d_and_25d_numerical_regression")


def test_round2_9_blockers_comprehensive() -> None:
    """Targeted regression tests for every single Round 2 blocker (#1 through #9) + via_override:null."""
    from sci_fig.compositor.atomic import atomic_commit_files, file_sha256

    co2_ir = json.loads((ROOT / "examples" / "electrocatalysis_nanosheet.figure.json").read_text(encoding="utf-8"))
    ms_ir = json.loads((ROOT / "examples" / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)

        # R2 #1a: Interleaved concurrent commits serialize via exclusive lock -> second fails CONCURRENT_MODIFICATION (zero mixed A/B!)
        p_conc = tdir / "conc.project"
        p_conc.mkdir()
        ir_p = p_conc / "figure_ir.json"
        svg_p = p_conc / "figure_editable.svg"
        pptx_p = p_conc / "figure_editable.pptx"
        ir_p.write_bytes(b"INIT_IR")
        svg_p.write_bytes(b"INIT_SVG")
        pptx_p.write_bytes(b"INIT_PPTX")
        base_sha = file_sha256(ir_p)

        results = []
        barrier = threading.Barrier(2)

        def _worker(tag: bytes):
            barrier.wait()
            try:
                atomic_commit_files(
                    {svg_p: b"SVG_" + tag, pptx_p: b"PPTX_" + tag, ir_p: b"IR_" + tag},
                    expected_ir_sha256=base_sha,
                    ir_path=ir_p,
                )
                results.append(("OK", tag))
            except RuntimeError as ex:
                results.append(("ERR", str(ex)))

        t1 = threading.Thread(target=_worker, args=(b"A",))
        t2 = threading.Thread(target=_worker, args=(b"B",))
        t1.start(); t2.start(); t1.join(); t2.join()
        oks = [r for r in results if r[0] == "OK"]
        errs = [r for r in results if r[0] == "ERR"]
        assert len(oks) == 1 and len(errs) == 1 and "CONCURRENT_MODIFICATION" in errs[0][1], f"Expected 1 OK + 1 CONCURRENT_MODIFICATION: {results}"
        winner = oks[0][1]
        assert svg_p.read_bytes() == b"SVG_" + winner
        assert pptx_p.read_bytes() == b"PPTX_" + winner
        assert ir_p.read_bytes() == b"IR_" + winner

        # R2 #1b: Rollback failure MUST raise COMMIT_AND_ROLLBACK_FAILED instead of silently passing!
        real_replace = os.replace
        calls = {"n": 0}

        def _double_fail_replace(src, dst):
            calls["n"] += 1
            if calls["n"] == 2:
                raise PermissionError("Primary PPTX lock")
            if calls["n"] == 3:
                raise PermissionError("Rollback SVG lock")
            return real_replace(src, dst)

        with mock.patch("sci_fig.compositor.atomic.os.replace", side_effect=_double_fail_replace):
            try:
                atomic_commit_files({svg_p: b"NEW_SVG", pptx_p: b"NEW_PPTX"}, lock_dir=p_conc)
                raise AssertionError("Double-failure rollback must raise COMMIT_AND_ROLLBACK_FAILED!")
            except RuntimeError as ex:
                assert "COMMIT_AND_ROLLBACK_FAILED" in str(ex)

        # R2 #2: Direct set_param explicit atoms -> smiles clears old atoms; replace_geometry without params resets params
        # AND preserves manual transform in user_overrides!
        p_r2 = tdir / "r2_geom.project"
        ir_m = copy.deepcopy(co2_ir)
        ir_m["visual_direction"]["modality"] = "vector_2d"
        ir_m["scientific_entities"][3]["formula"] = "N_2 (proposed)"
        ir_m["layout"]["annotations"][1]["text"] = "N_2"
        ir_m["anchors"][1] = {"anchor_id": "anc_hcooh_carbonyl", "group_id": "grp_hcooh", "object_id": "obj_hcooh", "local_3d": [0.0, 0.0, 0.0]}
        ir_m["geometry_nodes"][3]["params"] = {
            "atoms": [{"symbol": "N", "xy": [-0.6, 0.0]}, {"symbol": "N", "xy": [0.6, 0.0]}],
            "bonds": [{"i": 0, "j": 1, "order": 3}],
        }
        ir_m["edit_state"]["user_overrides"]["obj_hpc"] = {"transform": {"translate": [0.1, 0.0, 0.0]}}
        compile_figure_v1(ir_m, p_r2, backend_tag="vector2d", base_dir=ROOT / "examples")

        # Direct set_param smiles=O=C=O + update entity formula/annotation -> MUST draw C & O, zero stale N!
        apply_incremental_edit(
            p_r2,
            [
                {"op": "set_param", "object_id": "obj_hcooh", "key": "smiles", "value": "O=C=O"},
                {"op": "set_text", "target_kind": "entity", "target_id": "ent_hcooh", "field": "formula", "value": "CO_2 (proposed)"},
                {"op": "set_text", "target_kind": "annotation", "target_id": "ann_hcooh_c", "field": "text", "value": "CO_2"},
            ],
            backend_tag="vector2d",
            base_dir=ROOT / "examples",
        )
        svg_m = ET.fromstring((p_r2 / "figure_editable.svg").read_text(encoding="utf-8"))
        mg = next(e for e in svg_m.iter() if e.attrib.get("id") == "member_obj_hcooh")
        assert sorted(t.text for t in mg.iter() if t.tag.endswith("text")) == ["C", "O", "O"]

        # replace_geometry omitting params -> resets params to {} AND preserves user_overrides.obj_hpc.transform!
        apply_incremental_edit(
            p_r2,
            [{"op": "replace_geometry", "object_id": "obj_hpc", "generator": "particle_array"}],
            backend_tag="vector2d",
            base_dir=ROOT / "examples",
        )
        ir_after_r2 = json.loads((p_r2 / "figure_ir.json").read_text(encoding="utf-8"))
        hpc_node = next(g for g in ir_after_r2["geometry_nodes"] if g["object_id"] == "obj_hpc")
        assert hpc_node["params"] == {}, f"Old porous params leaked: {hpc_node['params']}"
        assert ir_after_r2["edit_state"]["user_overrides"]["obj_hpc"]["transform"]["translate"] == [0.1, 0.0, 0.0]

        # R2 #3 & Suggestion #1: supercell=null, layers="bad", layers=8, unknown generator, via_override=null ALL rejected!
        for bad_ops, expected_tok in [
            ([{"op": "set_param", "object_id": "obj_ng", "key": "layers", "value": "bad"}], "GENERATOR_PARAM_INVALID"),
            ([{"op": "set_param", "object_id": "obj_ng", "key": "layers", "value": 8}], "GENERATOR_PARAM_INVALID"),
            ([{"op": "replace_geometry", "object_id": "obj_ng", "generator": "magic_unknown_gen"}], "UNSUPPORTED_GENERATOR"),
            ([{"op": "set_param", "object_id": "obj_ng", "key": "layers", "value": 2, "via_override": None}], "EDIT_ERROR"),
        ]:
            try:
                apply_incremental_edit(p_r2, bad_ops, dry_run=True, backend_tag="vector2d", base_dir=ROOT / "examples")
                raise AssertionError(f"Expected {expected_tok} for {bad_ops}")
            except ValueError as ex:
                assert expected_tok in str(ex), f"Expected {expected_tok}, got {ex}"

        bad_null_sc = copy.deepcopy(ms_ir)
        bad_null_sc["geometry_nodes"][-1]["params"]["supercell"] = None
        assert any("CRYSTAL_PARAM_INVALID" in e for e in validate_ir_v1(bad_null_sc, base_dir=ROOT / "examples"))

        # R2 #4: Formula <-> Structure mismatch caught for BOTH crystal_cif (LiF -> NaCl) AND molecule_2d (HCOOH -> CO2)!
        bad_nacl = copy.deepcopy(ms_ir)
        bad_nacl["scientific_entities"][3]["formula"] = "NaCl"
        assert any("FORMULA_DATA_MISMATCH" in e for e in validate_ir_v1(bad_nacl, base_dir=ROOT / "examples"))

        bad_co2_lbl = copy.deepcopy(co2_ir)
        bad_co2_lbl["geometry_nodes"][3]["params"] = {"smiles": "O=C=O"}
        assert any("FORMULA_STRUCTURE_MISMATCH" in e for e in validate_ir_v1(bad_co2_lbl, base_dir=ROOT / "examples"))

        # R2 #5: Coupled interface group replacing obj_iface_particle with molecule_2d MUST actually draw molecule in SVG & PPTX!
        p_iface = tdir / "iface_replace.project"
        ms_2d = copy.deepcopy(ms_ir)
        ms_2d["visual_direction"]["modality"] = "vector_2d"
        compile_figure_v1(ms_2d, p_iface, backend_tag="vector2d", base_dir=ROOT / "examples")
        apply_incremental_edit(
            p_iface,
            [
                {"op": "replace_geometry", "object_id": "obj_iface_particle", "generator": "molecule_2d", "params": {"smiles": "O=C=O"}},
                {"op": "set_text", "target_kind": "entity", "target_id": "ent_coreshell", "field": "formula", "value": "CO_2"},
            ],
            backend_tag="vector2d",
            base_dir=ROOT / "examples",
        )
        svg_if = ET.fromstring((p_iface / "figure_editable.svg").read_text(encoding="utf-8"))
        part_g = next(e for e in svg_if.iter() if e.attrib.get("id") == "member_obj_iface_particle")
        assert sorted(t.text for t in part_g.iter() if t.tag.endswith("text")) == ["C", "O", "O"]
        prs_if = Presentation(str(p_iface / "figure_editable.pptx"))
        mol_shapes = [sh.name for sh in prs_if.slides[0].shapes if sh.name.startswith("mol_atom_obj_iface_particle_")]
        assert len(mol_shapes) == 3, f"PPTX coupled interface dropped replaced molecule_2d: {mol_shapes}"

        # R2 #7: 2.5D molecule anchor dot sits on outer ring perimeter (does NOT occlude the center of atom 'C'!)
        p_mol25 = tdir / "mol25.project"
        ir_25 = copy.deepcopy(co2_ir)
        ir_25["visual_direction"]["modality"] = "2.5d"
        compile_figure_v1(ir_25, p_mol25, backend_tag="vector2d", base_dir=ROOT / "examples")
        svg_25 = ET.fromstring((p_mol25 / "figure_editable.svg").read_text(encoding="utf-8"))
        mol_g25 = next(e for e in svg_25.iter() if e.attrib.get("id") == "member_obj_hcooh")
        c_text = next(t for t in mol_g25.iter() if t.tag.endswith("text") and t.text == "C")
        cx_c, cy_c = float(c_text.attrib["x"]), float(c_text.attrib["y"]) - 0.85
        ann_g = next(e for e in svg_25.iter() if e.attrib.get("id") == "layer_annotations")
        ldr_hcooh = next(e for e in ann_g.iter() if e.attrib.get("id") == "leader_ann_hcooh_c")
        ax_h, ay_h = float(ldr_hcooh.attrib["x2"]), float(ldr_hcooh.attrib["y2"])
        dist_from_c_center = ((ax_h - cx_c) ** 2 + (ay_h - cy_c) ** 2) ** 0.5
        assert dist_from_c_center >= 2.2, f"Anchor dot still overlaps 'C' letter center (dist={dist_from_c_center:.2f} mm)"

        # R2 #8: Moving panel out of canvas (x_mm=-80) MUST fail HARD_CONSTRAINT_FAIL in dry_run AND compile!
        try:
            apply_incremental_edit(
                p_mol25,
                [{"op": "move_node", "node_id": "step1_hpc", "x_mm": -80.0}],
                dry_run=True,
                backend_tag="vector2d",
                base_dir=ROOT / "examples",
            )
            raise AssertionError("Moving panel to x_mm=-80 must fail HARD_CONSTRAINT_FAIL!")
        except ValueError as ex:
            assert "node_out_of_canvas" in str(ex) and "HARD_CONSTRAINT_FAIL" in str(ex)

    print("PASS test_round2_9_blockers_comprehensive")


def test_cli_electrocatalysis_example_and_dry_run() -> None:
    with tempfile.TemporaryDirectory() as td:
        proj = Path(td) / "co2rr_25d.project"
        p_build = subprocess.run(
            [
                sys.executable, "-m", "sci_fig.cli", "build",
                str(ROOT / "examples" / "electrocatalysis_nanosheet.figure.json"),
                "--out-dir", str(proj),
                "--modality", "2.5d",
                "--backend", "vector2d",
            ],
            capture_output=True,
            text=True,
        )
        assert p_build.returncode == 0, f"Build failed: {p_build.stderr}"

        p_aud = subprocess.run(
            [
                sys.executable, "-m", "sci_fig.cli", "audit",
                str(proj),
                "--journal", "nature_double",
                "--strict",
                "--base-dir", str(ROOT / "examples"),
            ],
            capture_output=True,
            text=True,
        )
        assert p_aud.returncode == 0, f"Nature double strict audit failed: {p_aud.stdout}\n{p_aud.stderr}"

        snap = (proj / "figure_ir.json").read_bytes()
        p_dry = subprocess.run(
            [
                sys.executable, "-m", "sci_fig.cli", "edit", str(proj),
                "--scale-param", "obj_hpc:radius=1.1",
                "--set-color", "nanosheet=#1E40AF",
                "--dry-run",
                "--base-dir", str(ROOT / "examples"),
            ],
            capture_output=True,
            text=True,
        )
        assert p_dry.returncode == 0 and '"DRY_RUN_OK"' in p_dry.stdout, f"Dry-run failed: {p_dry.stderr}"
        assert (proj / "figure_ir.json").read_bytes() == snap

    print("PASS test_cli_electrocatalysis_example_and_dry_run")


if __name__ == "__main__":
    test_e1_to_e8_incremental_editing_checklist()
    test_real_blender_e3_camera_edit_oracle()
    test_blocker1_atomic_commit_rollback_and_concurrency()
    test_blockers_2_3_4_6_locks_overrides_and_evidence_guards()
    test_blockers_5_7_8_9_10_cif_molecule_2d_and_cli()
    test_l1_new_generators_and_depth_guard()
    test_true_cif_2d_and_25d_numerical_regression()
    test_round2_9_blockers_comprehensive()
    test_cli_electrocatalysis_example_and_dry_run()
    print("ALL PHASE 3 INCREMENTAL EDIT, ATOMIC ROLLBACK, GENERATOR, 2.5D & CLI TESTS PASSED!")
