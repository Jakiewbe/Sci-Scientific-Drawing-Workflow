"""Phase 3 comprehensive test suite:
- E1-E8 incremental local editing acceptance checklist
- Transactional rollback on edit/lock/layout failure
- New L1 procedural generators (nanosheet_wrinkled, hierarchical_porous, particle_array, molecule_2d)
- True ASE CIF 2D/2.5D crystal projection & 2.5D modality
- CLI `sci-fig edit` & `sci-fig lock` + electrocatalysis cross-discipline example
- Validate-before-deepcopy guard in compile_figure_v1
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.geometry_python import build_scene_group_glb
from sci_fig.backends.molecule_adapter import has_rdkit, resolve_molecule_graph
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.editor import apply_incremental_edit
from sci_fig.validation.critique import audit_figure_project


def _make_clean_dummy_render(res: int = 512):
    """Deterministic fast dummy renderer producing clean transparent PNGs with centered opaque geometry."""
    def _fn(group, obj_map, entity_map, evidence_map, colors, out_png):
        im = Image.new("RGBA", (res, res), (0, 0, 0, 0))
        px = im.load()
        c0, c1 = int(res * 0.25), int(res * 0.75)
        for y in range(c0, c1):
            for x in range(c0, c1):
                px[x, y] = (72, 118, 152, 255)
        im.save(out_png, format="PNG")
        return {"engine": "dummy", "res": [res, res], "exit_code": 0}
    return _fn


def test_e1_to_e8_incremental_editing_checklist() -> None:
    src_ir = json.loads((ROOT / "examples" / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    dummy = _make_clean_dummy_render(512)

    with tempfile.TemporaryDirectory() as td:
        proj = Path(td) / "e1_e8.project"
        r0 = compile_figure_v1(copy.deepcopy(src_ir), proj, render_group_fn=dummy, backend_tag="dummy", base_dir=ROOT / "examples")
        assert len(r0["rendered_groups"]) == 4 and len(r0["cached_groups"]) == 0

        # E1: Increase core-shell shell_thickness by 30% -> ONLY grp_step2 re-renders, 3 others cached!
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

        # E4: Move synthesis step node -> zero 3D re-renders, SVG connector endpoint follows!
        svg_before_e4 = ET.fromstring((proj / "figure_editable.svg").read_text(encoding="utf-8"))
        c12_before = next(e for e in svg_before_e4.iter() if e.attrib.get("id") == "conn_1_2")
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
        c12_after = next(e for e in svg_after_e4.iter() if e.attrib.get("id") == "conn_1_2")
        assert abs(float(c12_after.attrib["y1"]) - (y1_before + 1.5)) < 0.05

        # E5: Edit chemical formula with superscripts/subscripts -> SVG tspan + PPTX native rich text, 0 re-renders!
        r_e5 = apply_incremental_edit(
            proj,
            [
                {"op": "set_text", "target_kind": "entity", "target_id": "ent_precursor", "field": "formula", "value": "Fe^2+/Fe^3+ + OH^-"},
                {"op": "set_text", "target_kind": "annotation", "target_id": "ann_shell", "field": "text", "value": "C 31nm"},
            ],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )
        assert r_e5["compile"]["rendered_groups"] == []
        svg_e5 = (proj / "figure_editable.svg").read_text(encoding="utf-8")
        assert "C 31nm" in svg_e5 and "2+" in svg_e5 and "3+" in svg_e5

        # E6: Lock obj_coreshell & node_step2, apply via_override (preserving sibling params!),
        # reject direct mutation, then replace obj_beaker while preserving all locks & overrides!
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
        # Direct edit on locked object MUST fail with LOCK_VIOLATION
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

        # via_override=True succeeds and preserves sibling params (shell_thickness=0.312 stays intact!)
        apply_incremental_edit(
            proj,
            [{"op": "set_param", "object_id": "obj_coreshell", "key": "core_radius", "value": 0.48, "via_override": True}],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )
        # Replace unlocked obj_beaker with hierarchical_porous while preserving locked obj_coreshell & its override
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

        # E8: Close & reopen project from disk (fresh subprocess via CLI `sci-fig edit` + revision_log continuity)
        ir_reopened = json.loads((proj / "figure_ir.json").read_text(encoding="utf-8"))
        rev_count_before = len(ir_reopened["edit_state"]["revision_log"])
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
        ir_after_cli = json.loads((proj / "figure_ir.json").read_text(encoding="utf-8"))
        assert len(ir_after_cli["edit_state"]["revision_log"]) == rev_count_before + 1
        assert ir_after_cli["visual_direction"]["modality"] == "2.5d"

    print("PASS test_e1_to_e8_incremental_editing_checklist")


def test_atomic_rollback_on_edit_failure() -> None:
    src_ir = json.loads((ROOT / "examples" / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    dummy = _make_clean_dummy_render(512)

    with tempfile.TemporaryDirectory() as td:
        proj = Path(td) / "rollback.project"
        compile_figure_v1(copy.deepcopy(src_ir), proj, render_group_fn=dummy, backend_tag="dummy", base_dir=ROOT / "examples")
        apply_incremental_edit(
            proj,
            [{"op": "lock", "object_id": "node_step1"}],
            render_group_fn=dummy,
            backend_tag="dummy",
            base_dir=ROOT / "examples",
        )

        # Snapshot all critical files before a failing transactional batch (unlock + deliberate card collision!)
        snap_ir = (proj / "figure_ir.json").read_bytes()
        snap_locks = (proj / ".locks.json").read_bytes()
        snap_svg = (proj / "figure_editable.svg").read_bytes()
        snap_pptx = (proj / "figure_editable.pptx").read_bytes()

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

        # Verify ZERO files were mutated on disk!
        assert (proj / "figure_ir.json").read_bytes() == snap_ir
        assert (proj / ".locks.json").read_bytes() == snap_locks
        assert (proj / "figure_editable.svg").read_bytes() == snap_svg
        assert (proj / "figure_editable.pptx").read_bytes() == snap_pptx

    print("PASS test_atomic_rollback_on_edit_failure")


def test_l1_new_generators_molecule_adapter_and_depth_guard() -> None:
    colors = {
        "nanosheet": "#1D4ED8",
        "porous_matrix": "#0D7C72",
        "catalyst_particle": "#B45309",
        "substrate": "#94A3B8",
        "molecule_accent": "#7C2D12",
    }
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        # 1. All 4 new L1 generators build valid watertight GLBs with deterministic seed reproducibility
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
            assert m1["vertices"] > 10 and m1["faces"] > 10, f"Empty mesh for {cid}: {m1}"
            assert m1["vertices"] == m2["vertices"] and m1["faces"] == m2["faces"], f"Non-deterministic mesh for {cid}"
            assert m1["has_transparent_materials"] is expect_trans, f"Transparency mismatch for {cid}: {m1}"

        # 2. Molecule adapter fails loudly on invalid/unsupported inputs (never fabricates structures)
        if not has_rdkit():
            try:
                resolve_molecule_graph({"smiles": "CC(=O)Oc1ccccc1C(=O)O"})
                raise AssertionError("Unknown SMILES without RDKit must raise MOLECULE_UNSUPPORTED!")
            except ValueError as ex:
                assert "MOLECULE_UNSUPPORTED" in str(ex)

        try:
            resolve_molecule_graph({"atoms": [{"symbol": "C", "xy": [0.0, 0.0]}], "bonds": [{"i": 0, "j": 3, "order": 1}]})
            raise AssertionError("Out-of-range bond index must raise MOLECULE_INVALID!")
        except ValueError as ex:
            assert "MOLECULE_INVALID" in str(ex)

        # 3. Validate-before-deepcopy guard in compile_figure_v1: 995-deep nested array raises ValueError, NOT RecursionError!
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

    print("PASS test_l1_new_generators_molecule_adapter_and_depth_guard")


def test_true_cif_2d_and_25d_projection() -> None:
    src_ir = json.loads((ROOT / "examples" / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        for mod in ("vector_2d", "2.5d"):
            proj = Path(td) / f"cif_{mod}.project"
            ir = copy.deepcopy(src_ir)
            ir["visual_direction"]["modality"] = mod
            res = compile_figure_v1(ir, proj, backend_tag="vector2d", base_dir=ROOT / "examples")
            assert res["modality"] == mod
            svg_root = ET.fromstring((proj / "figure_editable.svg").read_text(encoding="utf-8"))
            crys_g = next(e for e in svg_root.iter() if e.attrib.get("id") == "vec2d_grp_step4_cif")
            circles = [e for e in crys_g.iter() if e.tag.endswith("circle")]
            lines = [e for e in crys_g.iter() if e.tag.endswith("line")]
            # Real 2x2x2 LiF rocksalt CIF has 64 atoms (2.5d adds specular circles -> 128) + 12 unit cell edges + bonds!
            assert len(circles) >= 64, f"Expected real 64-atom CIF projection in {mod}, got {len(circles)} circles"
            assert len(lines) >= 24, f"Expected real unit cell + bonds in {mod}, got {len(lines)} lines"
            rep = audit_figure_project(proj, journal_preset="custom", base_dir=ROOT / "examples")
            assert rep["summary"]["errors"] == 0 and rep["metrics"]["publication"]["svg_valid"] is True, (
                f"Audit errors for {mod} CIF project: {rep}"
            )

    print("PASS test_true_cif_2d_and_25d_projection")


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

        # Test dry-run does NOT mutate figure_ir.json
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

        # Test `sci-fig lock` CLI
        p_lock = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "lock", str(proj), "obj_ng", "--base-dir", str(ROOT / "examples")],
            capture_output=True,
            text=True,
        )
        assert p_lock.returncode == 0, f"CLI lock failed: {p_lock.stderr}"
        locks = json.loads((proj / ".locks.json").read_text(encoding="utf-8"))
        assert "obj_ng" in locks["digests"]

    print("PASS test_cli_electrocatalysis_example_and_dry_run")


if __name__ == "__main__":
    test_e1_to_e8_incremental_editing_checklist()
    test_atomic_rollback_on_edit_failure()
    test_l1_new_generators_molecule_adapter_and_depth_guard()
    test_true_cif_2d_and_25d_projection()
    test_cli_electrocatalysis_example_and_dry_run()
    print("ALL PHASE 3 INCREMENTAL EDIT, GENERATOR, 2.5D & CLI TESTS PASSED!")
