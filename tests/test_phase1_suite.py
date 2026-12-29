"""Comprehensive Phase 1 test suite covering IR v1, SSOT, T_object projection, multi-member scene_group,
out-of-band locks, sanitizer, Jolteon transparency guard, SVG z-order, leader-vs-badge guard, and CLI.
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

from lxml import etree as lxml_et
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sci_fig.backends.capabilities import select_render_backend
from sci_fig.backends.geometry_python import build_scene_group_glb
from sci_fig.backends.render_engines import render_with_jolteon_cpu
from sci_fig.compositor.cache import compute_group_hash, sanitize_render_meta, unlock_out_of_band_object
from sci_fig.compositor.chem_text import parse_chem_runs
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.layout_guard import segment_intersects_bbox, segments_intersect
from sci_fig.ir.ssot import resolve_ssot_layout
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.projection import apply_object_transform, project_anchor_to_uv

EXAMPLE_IR = ROOT / "examples" / "fe3o4_lif_multiscale.figure.json"


def _dummy_render(rgb=(90, 140, 180)):
    def _fn(group, obj_map, entity_map, evidence_map, colors, out_png: Path):
        out_png.parent.mkdir(parents=True, exist_ok=True)
        # Deliberately embed host-path PNG tEXt metadata like Blender does, so compiler stripping is tested!
        info = PngInfo()
        info.add_text("File", r"D:\secret\host\leak.tmp.blend")
        info.add_text("Date", "2026-12-13T00:00:00")
        Image.new("RGBA", (64, 64), (*rgb, 255)).save(out_png, pnginfo=info)
        return {
            "mesh": {"members_count": len(group["member_object_ids"]), "vertices": 100, "faces": 50},
            "render": {"engine": "dummy", "exit_code": 0, "out_png": r"C:\secret\host\path.png"},
        }

    return _fn


def test_ir_v1_ssot_and_validator_guards() -> None:
    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    assert validate_ir_v1(ir, base_dir=ROOT) == [], f"Example IR failed: {validate_ir_v1(ir, base_dir=ROOT)}"

    # SSOT derives labels, formulas, and dashed_arrow automatically from entities & relations
    ssot = resolve_ssot_layout(ir)
    assert ssot["layout"]["nodes"][0]["label"] == "Precursor Solution"
    assert ssot["layout"]["nodes"][0]["sublabel"] == "FeCl_3·6H_2O + Glucose"
    assert ssot["layout"]["connectors"][0]["label"] == "Hydrothermal"
    assert ssot["layout"]["connectors"][0]["style"] == "solid_arrow"
    assert ssot["layout"]["connectors"][1]["style"] == "dashed_arrow"  # rel_2 is hypothetical!
    assert ssot["layout"]["connectors"][2]["style"] == "dashed_arrow"  # rel_3 is hypothetical!

    # 1. additionalProperties=false rejects typos
    bad_typo = copy.deepcopy(ir)
    bad_typo["meta"]["typo_field"] = 123
    assert any("SCHEMA" in e for e in validate_ir_v1(bad_typo, base_dir=ROOT))

    # 2. data_derived rejects non-scientific file extension (e.g., README.md) and bad SHA-256
    bad_ext = copy.deepcopy(ir)
    bad_ext["evidence"][2]["data_file"] = "REVIEW.md"
    assert any("disallowed extension" in e or "invalid" in e for e in validate_ir_v1(bad_ext, base_dir=ROOT))

    bad_sha = copy.deepcopy(ir)
    bad_sha["evidence"][2]["sha256"] = "0000000000000000"
    assert any("EVIDENCE_HASH_MISMATCH" in e for e in validate_ir_v1(bad_sha, base_dir=ROOT))

    # 3. camera.up non-Z-up rejected
    bad_up = copy.deepcopy(ir)
    bad_up["scene_groups"][0]["camera"]["up"] = [0.0, 1.0, 0.0]
    assert any("camera.up" in e for e in validate_ir_v1(bad_up, base_dir=ROOT))

    # 4. unknown ref_id / relation_id rejected
    bad_ref = copy.deepcopy(ir)
    bad_ref["layout"]["nodes"][0]["ref_id"] = "grp_ghost"
    assert any("unknown scene_group ref_id" in e for e in validate_ir_v1(bad_ref, base_dir=ROOT))

    bad_rel = copy.deepcopy(ir)
    bad_rel["layout"]["connectors"][0]["relation_id"] = "rel_ghost"
    assert any("unknown relation_id" in e for e in validate_ir_v1(bad_rel, base_dir=ROOT))

    # 5. Expanded overclaim detector catches "validated" & "experimentally-verified"
    bad_oc = copy.deepcopy(ir)
    bad_oc["scientific_relations"][1]["conditions"] = "Experimentally-verified Li^+ flux"
    assert any("OVERCLAIM" in e for e in validate_ir_v1(bad_oc, base_dir=ROOT))

    print("PASS test_ir_v1_ssot_and_validator_guards")


def test_t_object_projection_and_multimember_glb() -> None:
    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    obj_map = {o["object_id"]: o for o in ir["geometry_nodes"]}
    ent_map = {e["id"]: e for e in ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in ir["evidence"]}

    # Verify T_object transform: obj_iface_particle has translate=[0,0,0.66], scale=[0.56,0.56,0.56]
    w_pt = apply_object_transform([0.18, -0.18, 0.18], obj_map["obj_iface_particle"]["transform"])
    assert abs(w_pt[0] - 0.18 * 0.56) < 1e-6 and abs(w_pt[2] - (0.66 + 0.18 * 0.56)) < 1e-6

    # Verify 5-member scene_group builds one unified GLB containing all 5 member objects
    grp3 = next(g for g in ir["scene_groups"] if g["group_id"] == "grp_step3_iface")
    with tempfile.TemporaryDirectory() as td:
        meta = build_scene_group_glb(
            grp3, obj_map, ent_map, ev_map, ir["visual_direction"]["color_semantics"], Path(td) / "g3.glb", base_dir=ROOT
        )
        assert meta["members_count"] == 5
        assert meta["has_transparent_materials"] is True
        assert meta["vertices"] > 10000

    # Verify Jolteon transparency guard blocks transparent scenes
    try:
        select_render_backend("jolteon", has_transparent_materials=True)
        raise AssertionError("Expected BACKEND_GUARD ValueError")
    except ValueError as ex:
        assert "BACKEND_GUARD" in str(ex)

    try:
        render_with_jolteon_cpu(Path("dummy.glb"), grp3["camera"], Path("out.png"), has_transparent_materials=True)
        raise AssertionError("Expected JOLTEON_TRANSPARENCY_GUARD ValueError")
    except ValueError as ex:
        assert "JOLTEON_TRANSPARENCY_GUARD" in str(ex)

    print("PASS test_t_object_projection_and_multimember_glb")


def test_sanitizer_out_of_band_locks_badges_zorder_and_leader_guard() -> None:
    # 1. Explicit sanitizer test with real Windows & Unix absolute paths!
    dirty = {
        "render": {"engine": "blender_cycles_cpu_oidn", "exit_code": 0, "out_png": r"D:\secret\user\foo.png", "glb_path": "/home/me/bar.glb"},
        "mesh": {"vertices": 42, "path": r"C:\Users\example\x.glb"},
    }
    clean = sanitize_render_meta(dirty)
    clean_str = json.dumps(clean)
    assert "D:\\" not in clean_str and "C:\\" not in clean_str and "/home/me" not in clean_str
    assert clean["render_engine"] == "blender_cycles_cpu_oidn" and clean["mesh_vertices"] == 42

    # 2. Segment-vs-AABB leader-vs-badge intersection check
    assert segment_intersects_bbox((0.0, 0.0, 10.0, 10.0), (4.0, 4.0, 6.0, 6.0)) is True
    assert segment_intersects_bbox((0.0, 0.0, 3.0, 3.0), (4.0, 4.0, 6.0, 6.0)) is False

    # 3. Compile full example IR with dummy renderer: verify positive `Data` badge, SVG z-order, out-of-band .locks.json
    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "proj"
        res = compile_figure_v1(ir, pdir, render_group_fn=_dummy_render(), backend_tag="dummy", base_dir=ROOT)

        # Positive Data badge test (Step 4 is pure data_derived LiF CIF!)
        svg_root = ET.fromstring(Path(res["svg_path"]).read_text(encoding="utf-8"))
        layer_ids = [el.get("id") for el in svg_root if el.tag.endswith("g")]
        assert layer_ids.index("layer_badges") > layer_ids.index("layer_3d_or_2d_assets"), (
            f"SVG z-order bug: badges must sit above assets, got {layer_ids}"
        )
        svg_txt = Path(res["svg_path"]).read_text(encoding="utf-8")
        assert ">Data<" in svg_txt and ">Schematic<" in svg_txt and ">Proposed<" in svg_txt

        # Verify PPTX has Data badge + 2 dashed arrows (conn_2_3 & conn_3_4 via SSOT!)
        prs = Presentation(res["pptx_path"])
        ev4 = [s.text_frame.text for s in prs.slides[0].shapes if s.name == "ev_badge_node_step4"]
        assert ev4 == ["Data"], f"Expected positive PPTX Data badge on step4, got {ev4}"
        dashed_count = sum(
            1
            for s in prs.slides[0].shapes
            if s.shape_type == 9 and 'prstDash val="dash"' in lxml_et.tostring(s._element, encoding="unicode")
        )
        assert dashed_count == 2, f"Expected 2 SSOT dashed arrows in PPTX, got {dashed_count}"

        # Verify persisted figure_ir.json has ZERO host absolute paths (sanitizer really stripped dummy's C:\secret!)
        saved_ir_txt = Path(res["ir_path"]).read_text(encoding="utf-8")
        assert "C:\\\\secret" not in saved_ir_txt and "D:\\\\" not in saved_ir_txt

        # Verify out-of-band .locks.json enforces locks outside IR payload
        ir_lk = copy.deepcopy(ir)
        ir_lk["edit_state"]["locked_objects"].append("node_step1")
        compile_figure_v1(ir_lk, pdir, render_group_fn=_dummy_render(), backend_tag="dummy", base_dir=ROOT)
        assert (pdir / ".locks.json").exists()
        assert "locked_snapshots" not in Path(res["ir_path"]).read_text(encoding="utf-8")

        # Mutate locked node directly -> MUST fail against out-of-band .locks.json
        ir_lk["layout"]["nodes"][0]["x_mm"] = 9.0
        try:
            compile_figure_v1(ir_lk, pdir, render_group_fn=_dummy_render(), backend_tag="dummy", base_dir=ROOT)
            raise AssertionError("Expected LOCK_VIOLATION from out-of-band .locks.json")
        except ValueError as ex:
            assert "LOCK_VIOLATION" in str(ex)

        # Verify leader-vs-badge guard catches a leader line cutting straight through ev_badge_node_step2
        ir_cross = copy.deepcopy(ir)
        ir_cross["layout"]["annotations"][1]["offset_mm"] = [4.0, -21.0]  # deliberately routes right through top-right Schematic badge!
        # Point anc_shell_left to top-right below badge so line passes through [73.3..86.8, 23.3..27.3]
        ir_cross["anchors"][1]["local_3d"] = [0.68, -0.05, 0.28]
        try:
            compile_figure_v1(ir_cross, Path(td) / "cross", render_group_fn=_dummy_render(), backend_tag="dummy", base_dir=ROOT)
            raise AssertionError("Expected leader_badge_intersection hard fail")
        except ValueError as ex:
            assert "leader_badge_intersection" in str(ex)

    print("PASS test_sanitizer_out_of_band_locks_badges_zorder_and_leader_guard")


def test_round1_review_regressions() -> None:
    """Verify every single Phase 1 Round 1 review finding is mechanically blocked by tests."""
    import base64
    import hashlib
    from ase.build import bulk
    from ase.io import write as ase_write

    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    obj_map = {o["object_id"]: o for o in ir["geometry_nodes"]}
    ent_map = {e["id"]: e for e in ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in ir["evidence"]}
    grp3 = next(g for g in ir["scene_groups"] if g["group_id"] == "grp_step3_iface")
    grp4 = next(g for g in ir["scene_groups"] if g["group_id"] == "grp_step4_cif")

    # 1. Exact "color_key" cache invalidation (substrate_slab / sei_ring / electrolyte_slab / ion_cluster)
    c1 = copy.deepcopy(ir["visual_direction"]["color_semantics"])
    c2 = copy.deepcopy(c1)
    c2["li_ion"] = "#123456"
    h1 = compute_group_hash(grp3, obj_map, ent_map, ev_map, c1, "blender_cpu", {"samples": 20})
    h2 = compute_group_hash(grp3, obj_map, ent_map, ev_map, c2, "blender_cpu", {"samples": 20})
    assert h1 != h2, "Mutating color_semantics['li_ion'] (exact 'color_key') MUST invalidate grp_step3_iface cache hash"

    # 2. Evidence sha256 cache invalidation (crystal_cif)
    ev2 = copy.deepcopy(ev_map)
    ev2["ev_lif_cif"]["sha256"] = "abcdef0123456789"
    hc1 = compute_group_hash(grp4, obj_map, ent_map, ev_map, c1, "blender_cpu", {"samples": 20})
    hc2 = compute_group_hash(grp4, obj_map, ent_map, ev2, c1, "blender_cpu", {"samples": 20})
    assert hc1 != hc2, "Mutating evidence.sha256 MUST invalidate grp_step4_cif cache hash"

    # 3. Generic multi-element / non-Li CIF rendering (NaCl & Si conventional cells + isolated single-atom cell)
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        for name, atoms_obj, expected_parts in [
            ("nacl.cif", bulk("NaCl", "rocksalt", a=5.64, cubic=True), {"Na_atoms", "Cl_atoms", "crystal_bonds", "unit_cell_box"}),
            ("si.cif", bulk("Si", "diamond", a=5.43, cubic=True), {"Si_atoms", "crystal_bonds", "unit_cell_box"}),
            ("nacl_prim.cif", bulk("NaCl", "rocksalt", a=5.64), {"Na_atoms", "Cl_atoms", "unit_cell_box"}),
        ]:
            cif_p = td_path / name
            ase_write(str(cif_p), atoms_obj)
            sha = hashlib.sha256(cif_p.read_bytes()).hexdigest()
            ev_t = {"ev_test": {"id": "ev_test", "tier": "data_derived", "data_file": name, "sha256": sha}}
            ent_t = {"ent_test": {"id": "ent_test", "name": name, "evidence_type": "data_derived", "evidence_ref": "ev_test"}}
            node_t = {
                "object_id": "obj_c",
                "entity_id": "ent_test",
                "evidence_type": "data_derived",
                "generator": "crystal_cif",
                "params": {"supercell": [1, 1, 1]},
            }
            grp_t = {"group_id": "grp_c", "member_object_ids": ["obj_c"]}
            meta_t = build_scene_group_glb(grp_t, {"obj_c": node_t}, ent_t, ev_t, c1, td_path / f"{name}.glb", base_dir=td_path)
            got_parts = {pn.split("__", 1)[1] for pn in meta_t["part_names"]}
            assert got_parts == expected_parts, f"Unexpected parts for {name}: {got_parts}"

    # 4. crystal_cif params.data_file bypass rejected by validator
    bad_cif_bypass = copy.deepcopy(ir)
    cif_node = next(o for o in bad_cif_bypass["geometry_nodes"] if o["generator"] == "crystal_cif")
    cif_node["params"]["data_file"] = "examples/data/lif_rocksalt.cif"
    assert any("BYPASS_FORBIDDEN" in e for e in validate_ir_v1(bad_cif_bypass, base_dir=ROOT))

    # 5. Negative / zero transform.scale rejected & non-zero 3-axis rotate_deg verified
    bad_scale = copy.deepcopy(ir)
    bad_scale["geometry_nodes"][2]["transform"] = {"translate": [0, 0, 0], "rotate_deg": [0, 0, 0], "scale": [-1.0, 1.0, 1.0]}
    assert any("TRANSFORM" in e for e in validate_ir_v1(bad_scale, base_dir=ROOT))
    rot_pt = apply_object_transform([1.0, 0.0, 0.0], {"translate": [0.5, -0.2, 0.3], "rotate_deg": [0.0, 0.0, 90.0], "scale": [2.0, 2.0, 2.0]})
    assert abs(rot_pt[0] - 0.5) < 1e-6 and abs(rot_pt[1] - 1.8) < 1e-6 and abs(rot_pt[2] - 0.3) < 1e-6

    # 6. Multi-member scene_group without explicit layout.nodes[].entity_id rejected
    bad_mm = copy.deepcopy(ir)
    bad_mm["layout"]["nodes"][2].pop("entity_id", None)
    assert any("MUST explicitly specify entity_id" in e for e in validate_ir_v1(bad_mm, base_dir=ROOT))

    # 7. meta.title overclaim word rejected when figure has hypothetical content + solid_arrow rejected on hypothetical connector
    bad_title = copy.deepcopy(ir)
    bad_title["meta"]["title"] = "Directly verified Fe_3O_4 mechanism"
    assert any("OVERCLAIM" in e and "meta.title" in e for e in validate_ir_v1(bad_title, base_dir=ROOT))

    bad_solid = copy.deepcopy(ir)
    bad_solid["layout"]["connectors"][1]["style"] = "solid_arrow"  # rel_2 is hypothetical!
    assert any("EVIDENCE_STYLE" in e for e in validate_ir_v1(bad_solid, base_dir=ROOT))

    # Even if relation_id is omitted, touching a hypothetical node defaults to dashed_arrow and forbids solid_arrow
    no_rel_hypo = copy.deepcopy(ir)
    no_rel_hypo["layout"]["connectors"][1].pop("relation_id", None)
    no_rel_hypo["layout"]["connectors"][1]["style"] = "auto"
    assert resolve_ssot_layout(no_rel_hypo)["layout"]["connectors"][1]["style"] == "dashed_arrow"
    no_rel_hypo["layout"]["connectors"][1]["style"] = "solid_arrow"
    assert any("EVIDENCE_STYLE" in e for e in validate_ir_v1(no_rel_hypo, base_dir=ROOT))

    # 8. Degenerate camera (eye == target) rejected cleanly & malformed schema returns without KeyError
    bad_cam = copy.deepcopy(ir)
    bad_cam["scene_groups"][0]["camera"]["eye"] = list(bad_cam["scene_groups"][0]["camera"]["target"])
    assert any("CAMERA_DEGENERATE" in e for e in validate_ir_v1(bad_cam, base_dir=ROOT))
    assert any("SCHEMA" in e for e in validate_ir_v1({"meta": {}}, base_dir=ROOT))

    # 9. Out-of-band lock silent removal rejected, explicit unlock works, AND failed compile never writes .locks.json!
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "lock_test"
        # First: attempt a compile that FAILS at hard layout guard with a newly locked object -> .locks.json MUST NOT be created!
        ir_fail_lock = copy.deepcopy(ir)
        ir_fail_lock["edit_state"]["locked_objects"] = ["node_step1"]
        ir_fail_lock["layout"]["annotations"][1]["offset_mm"] = [4.0, -21.0]
        ir_fail_lock["anchors"][1]["local_3d"] = [0.68, -0.05, 0.28]
        ir_fail_snapshot = copy.deepcopy(ir_fail_lock)
        try:
            compile_figure_v1(ir_fail_lock, pdir, render_group_fn=_dummy_render(), backend_tag="dummy", base_dir=ROOT)
            raise AssertionError("Expected HARD_CONSTRAINT_FAIL")
        except ValueError as ex:
            assert "HARD_CONSTRAINT_FAIL" in str(ex)
        assert not (pdir / ".locks.json").exists(), ".locks.json must NOT be written when compilation fails!"
        assert ir_fail_lock == ir_fail_snapshot, "Caller's IR dict must NOT be mutated on failed compilation!"

        # Second: successful compile with lock -> verify PNG tEXt metadata stripped & zero .tmp files
        ir_ok = copy.deepcopy(ir)
        ir_ok["edit_state"]["locked_objects"] = ["node_step1"]
        res = compile_figure_v1(ir_ok, pdir, render_group_fn=_dummy_render(), backend_tag="dummy", base_dir=ROOT)
        assert (pdir / ".locks.json").exists()
        png_files = list((pdir / "assets").glob("*.png"))
        assert len(png_files) == 4
        assert not list((pdir / "assets").glob("*.tmp.*")), "Found stray .tmp.* files in assets/"
        for pf in png_files:
            raw_bytes = pf.read_bytes()
            assert b"D:\\secret" not in raw_bytes and b"leak.tmp.blend" not in raw_bytes, f"PNG tEXt leak in {pf}"
            with Image.open(pf) as im:
                assert not im.info, f"Expected stripped PNG metadata, found {im.info}"
        svg_txt = Path(res["svg_path"]).read_text(encoding="utf-8")
        assert base64.b64encode(b"leak.tmp.blend").decode("ascii") not in svg_txt

        # Third: silently drop node_step1 from locked_objects -> MUST fail with LOCK_VIOLATION!
        ir_drop = copy.deepcopy(ir_ok)
        ir_drop["edit_state"]["locked_objects"] = []
        try:
            compile_figure_v1(ir_drop, pdir, render_group_fn=_dummy_render(), backend_tag="dummy", base_dir=ROOT)
            raise AssertionError("Expected LOCK_VIOLATION on silent lock removal")
        except ValueError as ex:
            assert "LOCK_VIOLATION" in str(ex)

        # Fourth: explicit out-of-band unlock succeeds and allows recompilation!
        assert unlock_out_of_band_object(pdir, "node_step1") is True
        compile_figure_v1(ir_drop, pdir, render_group_fn=_dummy_render(), backend_tag="dummy", base_dir=ROOT)

        # Fifth: leader-vs-leader crossing guard catches X-shaped leaders
        assert segments_intersect((0.0, 0.0, 10.0, 10.0), (0.0, 10.0, 10.0, 0.0)) is True
        ir_x = copy.deepcopy(ir)
        ir_x["layout"]["annotations"][0]["offset_mm"] = [30.0, 10.0]
        ir_x["layout"]["annotations"][1]["offset_mm"] = [-35.0, -10.0]
        try:
            compile_figure_v1(ir_x, Path(td) / "cross_leaders", render_group_fn=_dummy_render(), backend_tag="dummy", base_dir=ROOT)
            raise AssertionError("Expected leader_crossing hard fail")
        except ValueError as ex:
            assert "leader_crossing" in str(ex) or "HARD_CONSTRAINT_FAIL" in str(ex)

        # Sixth: conflicting modality='hybrid_3d' + backend_tag='vector2d' rejected
        try:
            compile_figure_v1(ir, Path(td) / "conflict", backend_tag="vector2d", base_dir=ROOT)
            raise AssertionError("Expected BACKEND_MODALITY_CONFLICT")
        except ValueError as ex:
            assert "BACKEND_MODALITY_CONFLICT" in str(ex)

        # Seventh: CLI `--backend vector2d` switches to vector_2d cleanly without crashing
        cli_2d_dir = Path(td) / "cli_2d"
        r_cli = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "build", str(EXAMPLE_IR), "--out-dir", str(cli_2d_dir), "--backend", "vector2d"],
            capture_output=True,
            text=True,
        )
        assert r_cli.returncode == 0, f"CLI --backend vector2d failed: {r_cli.stderr}"
        assert (cli_2d_dir / "figure_editable.svg").exists() and (cli_2d_dir / "figure_editable.pptx").exists()

        # Eighth: Round 2 panel-level entity_id SSOT regressions!
        # (a) Hypothetical panel built from data_derived sub-component MUST get 'Proposed' badge in SVG & PPTX
        #     AND its annotations MUST be scanned by _OVERCLAIM_RE!
        ir_hypo_panel = copy.deepcopy(ir)
        ir_hypo_panel["layout"]["nodes"][3]["entity_id"] = "ent_interface"  # hypothetical entity on data_derived CIF group
        res_hp = compile_figure_v1(
            ir_hypo_panel, Path(td) / "hypo_panel", render_group_fn=_dummy_render(), backend_tag="dummy", base_dir=ROOT
        )
        svg_hp = ET.fromstring(Path(res_hp["svg_path"]).read_text(encoding="utf-8"))
        # Step 4 must NOT receive a Data badge; check PPTX ev_badge_node_step4 == "Proposed"
        prs_hp = Presentation(res_hp["pptx_path"])
        ev4_hp = [s.text_frame.text for s in prs_hp.slides[0].shapes if s.name == "ev_badge_node_step4"]
        assert ev4_hp == ["Proposed"], f"Expected Proposed badge on hypothetical composite panel, got {ev4_hp}"
        # Check SVG badge group has zero 'Data' text when Step 4 is downgraded to hypothetical
        svg_hp_txt = Path(res_hp["svg_path"]).read_text(encoding="utf-8")
        assert ">Data<" not in svg_hp_txt, "SVG must NOT render 'Data' badge on hypothetical composite panel"

        # Annotation pointing into hypothetical composite panel with overclaim phrasing MUST fail validation
        ir_hypo_ann = copy.deepcopy(ir_hypo_panel)
        ir_hypo_ann["anchors"].append({
            "anchor_id": "anc_cif_hypo",
            "group_id": "grp_step4_cif",
            "object_id": "obj_lif_lattice",
            "local_3d": [0.0, 0.0, 0.0],
        })
        ir_hypo_ann["layout"]["annotations"].append({
            "annotation_id": "ann_cif_overclaim",
            "anchor_id": "anc_cif_hypo",
            "text": "Experimentally verified interface",
            "offset_mm": [0.0, -18.0],
            "semantic_color_key": "sei_layer",
        })
        hypo_ann_errs = validate_ir_v1(ir_hypo_ann, base_dir=ROOT)
        assert len(hypo_ann_errs) == 1 and "OVERCLAIM" in hypo_ann_errs[0] and "ann_cif_overclaim" in hypo_ann_errs[0], (
            f"Expected exact single OVERCLAIM on valid fixture, got: {hypo_ann_errs}"
        )

        # (b) Reverse upgrade: hypothetical scene_group binding a data_derived layout entity_id MUST be rejected!
        ir_rev_upgrade = copy.deepcopy(ir)
        ir_rev_upgrade["layout"]["nodes"][2]["entity_id"] = "ent_lif_crystal"  # data_derived on hypothetical grp_step3_iface!
        assert any("EVIDENCE_UPGRADE" in e for e in validate_ir_v1(ir_rev_upgrade, base_dir=ROOT)), (
            "Binding data_derived entity_id onto hypothetical scene_group MUST be rejected!"
        )

        # (c) Symmetric modality/backend conflict: vector_2d + explicit blender/jolteon MUST fail fast!
        ir_vec2d = copy.deepcopy(ir)
        ir_vec2d["visual_direction"]["modality"] = "vector_2d"
        for bad_bk in ("blender", "jolteon"):
            try:
                compile_figure_v1(ir_vec2d, Path(td) / f"conflict_{bad_bk}", backend_tag=bad_bk, base_dir=ROOT)
                raise AssertionError(f"Expected BACKEND_MODALITY_CONFLICT for vector_2d + {bad_bk}")
            except ValueError as ex:
                assert "BACKEND_MODALITY_CONFLICT" in str(ex)

    print("PASS test_round1_review_regressions")


if __name__ == "__main__":
    test_ir_v1_ssot_and_validator_guards()
    test_t_object_projection_and_multimember_glb()
    test_sanitizer_out_of_band_locks_badges_zorder_and_leader_guard()
    test_round1_review_regressions()
    print("ALL PHASE 1 UNIT & GUARD TESTS PASSED!")
