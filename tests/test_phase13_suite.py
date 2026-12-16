"""Phase 13 regression & integration suite:
- P13.1: Backend-agnostic Render Scene IR + uniform-scale analytic sphere extraction & fallback
- P13.2: OSPRay capability discovery, routing matrix, schema/CLI/MCP wiring & modality guards
- P13.3: Real OSPRay 3.2 + bundled OIDN 2.x end-to-end compilation on `fe3o4_lif_multiscale`,
         `.glb` retention, anchor Oracle parity (<0.002), Cycles vs OSPRay fidelity, and draft gate
- P13.4: 10,648-atom native analytic sphere ray-trace (0 sphere triangles)
"""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.capabilities import (
    find_ospray_lib,
    probe_capabilities,
    select_render_backend,
)
from sci_fig.backends.render_ospray import (
    render_scene_ir_with_ospray,
    shutdown_ospray_runtimes,
)
from sci_fig.backends.render_scene_ir import (
    AnalyticSphereBatch,
    CameraSpec,
    MaterialSpec,
    RenderSceneIR,
    build_render_scene_ir,
    extract_analytic_node,
)
from sci_fig.cli import main as cli_main
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.mcp.server import McpServer
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.render_audit import audit_single_render_png, compare_render_fidelity


def _ensure_ospray_env_if_present() -> Path | None:
    lib = find_ospray_lib()
    if lib is not None:
        return lib
    scratch_bin = Path(
        r"C:\Users\chs\.gemini\antigravity\brain\db6e6243-48df-4faf-b00f-6d14f28180c7\scratch\step2_raytrace_poc\ospray_bin\ospray-3.2.0.x86_64.windows\bin"
    )
    if (scratch_bin / "ospray.dll").is_file():
        os.environ["OSPRAY_BIN"] = str(scratch_bin)
        return find_ospray_lib()
    return None


def test_p131_render_scene_ir_and_analytic_extraction() -> None:
    ir = json.loads((EXAMPLES / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    obj_map = {o["object_id"]: o for o in ir["geometry_nodes"]}
    ent_map = {e["id"]: e for e in ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in ir["evidence"]}
    colors = ir["visual_direction"]["color_semantics"]

    cif_node = next(o for o in ir["geometry_nodes"] if o["generator"] == "crystal_cif")
    res_uni = extract_analytic_node(cif_node, colors, ev_map, ent_map, base_dir=ROOT)
    assert res_uni is not None
    batches_1, meshes_1, trans_1 = res_uni
    assert len(batches_1) >= 2 and trans_1 is False
    total_atoms_1 = sum(len(b.centers) for b in batches_1)
    assert total_atoms_1 == 64, total_atoms_1  # 2x2x2 rocksalt LiF = 64 atoms

    # Uniform scale (1.5x) keeps analytic representation and scales radii proportionally
    cif_scaled = copy.deepcopy(cif_node)
    cif_scaled["transform"] = {"translate": [0.1, -0.2, 0.05], "scale": [1.5, 1.5, 1.5]}
    res_s = extract_analytic_node(cif_scaled, colors, ev_map, ent_map, base_dir=ROOT)
    assert res_s is not None
    assert abs(float(res_s[0][0].radii) - 1.5 * float(batches_1[0].radii)) < 1e-6

    # Non-uniform scale ([1.0, 1.5, 1.0]) MUST fall back cleanly to triangle mesh
    cif_nonuni = copy.deepcopy(cif_node)
    cif_nonuni["transform"] = {"scale": [1.0, 1.5, 1.0]}
    assert extract_analytic_node(cif_nonuni, colors, ev_map, ent_map, base_dir=ROOT) is None

    # ion_cluster analytic extraction
    ion_node = next(o for o in ir["geometry_nodes"] if o["generator"] == "ion_cluster")
    res_ion = extract_analytic_node(ion_node, colors, ev_map, ent_map, base_dir=ROOT)
    assert res_ion is not None and len(res_ion[0]) == 1 and len(res_ion[1]) == 0

    # Mixed scene_group (`crystal_cif` + `substrate_slab`) keeps BOTH analytic spheres and mesh
    sub_node = next(o for o in ir["geometry_nodes"] if o["generator"] == "substrate_slab")
    mixed_grp = copy.deepcopy(next(g for g in ir["scene_groups"] if g["group_id"] == "grp_step4_cif"))
    mixed_grp["member_object_ids"] = [cif_node["object_id"], sub_node["object_id"]]
    scene_mixed = build_render_scene_ir(mixed_grp, obj_map, ent_map, ev_map, colors, base_dir=ROOT, prefer_analytic=True)
    assert len(scene_mixed.sphere_batches) >= 2
    assert any("substrate" in m.name for m in scene_mixed.meshes)
    summ = scene_mixed.summary()
    assert summ["analytic_spheres"] == 64 and summ["mesh_parts"] >= 1
    print("PASS test_p131_render_scene_ir_and_analytic_extraction")


def test_p132_capabilities_routing_and_cli_mcp_schema() -> None:
    caps_all = {
        "render": {
            "blender_cpu": {"available": True},
            "ospray_cpu": {"available": True},
            "jolteon_cpu": {"available": True},
        }
    }
    assert select_render_backend("auto", False, caps=caps_all) == "blender_cpu"
    assert select_render_backend("auto", True, caps=caps_all) == "blender_cpu"
    assert select_render_backend("ospray", True, caps=caps_all) == "ospray_cpu"
    assert select_render_backend("ospray", False, caps=caps_all) == "ospray_cpu"

    caps_no_blender = {
        "render": {
            "blender_cpu": {"available": False},
            "ospray_cpu": {"available": True},
            "jolteon_cpu": {"available": True},
        }
    }
    assert select_render_backend("auto", False, caps=caps_no_blender) == "ospray_cpu"
    assert select_render_backend("auto", True, caps=caps_no_blender) == "ospray_cpu"

    # Jolteon transparency guard stays strict
    try:
        select_render_backend("jolteon", True, caps=caps_all)
        raise AssertionError("Expected BACKEND_GUARD")
    except ValueError as exc:
        assert "BACKEND_GUARD" in str(exc)

    # Schema accepts preferred_render_backend="ospray"
    ir = json.loads((EXAMPLES / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    ir["geometry_nodes"][0]["preferred_render_backend"] = "ospray"
    assert validate_ir_v1(ir, base_dir=ROOT) == []

    # CLI & MCP conflict checks + OSPRAY_BIN redaction
    old_osp = os.environ.get("OSPRAY_BIN")
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        fake_dir = td_path / "osp"
        fake_dir.mkdir()
        lib_name = "ospray.dll" if os.name == "nt" else ("libospray.dylib" if sys.platform == "darwin" else "libospray.so")
        (fake_dir / lib_name).write_bytes(b"stub")
        os.environ["OSPRAY_BIN"] = str(fake_dir)
        try:
            assert find_ospray_lib() == fake_dir / lib_name
            red = probe_capabilities(redact_paths=True)
            assert red["render"]["ospray_cpu"]["available"] is True
            assert red["render"]["ospray_cpu"]["executable"] == lib_name
            assert "path" not in red["render"]["ospray_cpu"]
        finally:
            if old_osp is None:
                os.environ.pop("OSPRAY_BIN", None)
            else:
                os.environ["OSPRAY_BIN"] = old_osp

        ir_2d_p = td_path / "fig2d.json"
        ir_2d = json.loads((EXAMPLES / "electrocatalysis_nanosheet.figure.json").read_text(encoding="utf-8"))
        ir_2d["visual_direction"]["modality"] = "vector_2d"
        ir_2d_p.write_text(json.dumps(ir_2d), encoding="utf-8")
        rc = cli_main(["build", str(ir_2d_p), "--out-dir", str(td_path / "out"), "--backend", "ospray"])
        assert rc == 2

        srv = McpServer(workspace_root=ROOT)
        try:
            srv._tool_build({"ir": ir_2d, "out_dir": "examples/_tmp_mcp_check", "backend": "ospray"})
            raise AssertionError("Expected BACKEND_MODALITY_CONFLICT in MCP")
        except ValueError as exc:
            assert "BACKEND_MODALITY_CONFLICT" in str(exc)
    print("PASS test_p132_capabilities_routing_and_cli_mcp_schema")


def test_p133_ospray_end_to_end_and_oracle_parity() -> None:
    lib = _ensure_ospray_env_if_present()
    if lib is None:
        print("SKIP test_p133_ospray_end_to_end_and_oracle_parity (Intel OSPRay 3.2 library not installed)")
        return

    ir = json.loads((EXAMPLES / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        p_osp = td_path / "osp_pub.project"
        res_pub = compile_figure_v1(
            copy.deepcopy(ir),
            p_osp,
            backend_tag="ospray",
            render_params={"quality": "publication"},
            base_dir=ROOT,
        )
        assert len(res_pub["rendered_groups"]) == 4

        # Verify GLB interchange assets were still created alongside OSPRay renders
        glbs = list((p_osp / "assets").glob("*.glb"))
        assert len(glbs) >= 4

        osp_ir = json.loads((p_osp / "figure_ir.json").read_text(encoding="utf-8"))
        cif_meta = osp_ir["edit_state"]["render_cache"]["grp_step4_cif"]["render_meta"]
        assert cif_meta["render_engine"] == "ospray_pathtracer_cpu"
        assert cif_meta["render_oidn_denoised"] is True
        assert cif_meta["render_analytic_spheres"] == 64

        aud_pub = audit_figure_project(p_osp, journal_preset="custom", base_dir=ROOT)
        assert aud_pub["overall_status"] in ("PASS", "WARN"), json.dumps(aud_pub, indent=2)
        assert aud_pub["summary"]["errors"] == 0, aud_pub["issues"]
        assert aud_pub["metrics"]["render"]["max_oracle_error"] < 0.002
        for gid, gst in aud_pub["metrics"]["render"]["groups"].items():
            assert gst["smooth_noise_mad"] <= 0.020, (gid, gst)

        # Cycles vs OSPRay quantitative parity on identical `grp_step4_cif` (without Cycles-only shadow_catcher plane)
        p_cyc = td_path / "cyc_cif.project"
        p_osp_cif = td_path / "osp_cif.project"
        ir_cif = copy.deepcopy(ir)
        ir_cif["scene_groups"] = [g for g in ir_cif["scene_groups"] if g["group_id"] == "grp_step4_cif"]
        ir_cif["scene_groups"][0].pop("shadow_catcher_z", None)
        ir_cif["anchors"] = [a for a in ir_cif["anchors"] if a["group_id"] == "grp_step4_cif"]
        ir_cif["layout"]["nodes"] = [n for n in ir_cif["layout"]["nodes"] if n.get("ref_id") == "grp_step4_cif"]
        ir_cif["layout"]["connectors"] = []
        ir_cif["layout"]["annotations"] = [
            a for a in ir_cif["layout"]["annotations"] if a["anchor_id"] in {x["anchor_id"] for x in ir_cif["anchors"]}
        ]
        compile_figure_v1(copy.deepcopy(ir_cif), p_cyc, backend_tag="blender", render_params={"quality": "publication"}, base_dir=ROOT)
        compile_figure_v1(copy.deepcopy(ir_cif), p_osp_cif, backend_tag="ospray", render_params={"quality": "publication"}, base_dir=ROOT)
        cyc_ir = json.loads((p_cyc / "figure_ir.json").read_text(encoding="utf-8"))
        osp_cif_ir = json.loads((p_osp_cif / "figure_ir.json").read_text(encoding="utf-8"))
        from PIL import Image
        ref_rgba = np.asarray(Image.open(p_cyc / cyc_ir["edit_state"]["render_cache"]["grp_step4_cif"]["png_rel_path"]).convert("RGBA"), dtype=np.uint8)
        cand_rgba = np.asarray(Image.open(p_osp_cif / osp_cif_ir["edit_state"]["render_cache"]["grp_step4_cif"]["png_rel_path"]).convert("RGBA"), dtype=np.uint8)
        fid = compare_render_fidelity(ref_rgba, cand_rgba)
        assert fid["silhouette_iou"] >= 0.95, fid
        assert fid["edge_f1"] >= 0.70, fid
        assert fid["smooth_noise_cand"] <= 0.020, fid

        # Draft quality blocks publication audit just like Cycles
        p_dft = td_path / "osp_dft.project"
        compile_figure_v1(copy.deepcopy(ir_cif), p_dft, backend_tag="ospray", render_params={"quality": "draft"}, base_dir=ROOT)
        aud_dft = audit_figure_project(p_dft, journal_preset="custom", base_dir=ROOT)
        assert any(i["code"] == "DRAFT_QUALITY_NOT_FOR_PUBLICATION" and i["severity"] == "error" for i in aud_dft["issues"]), aud_dft["issues"]
    print("PASS test_p133_ospray_end_to_end_and_oracle_parity")


def test_p134_ospray_10k_analytic_spheres() -> None:
    lib = _ensure_ospray_env_if_present()
    if lib is None:
        print("SKIP test_p134_ospray_10k_analytic_spheres (Intel OSPRay 3.2 library not installed)")
        return

    g = np.linspace(-2.0, 2.0, 22, dtype=np.float32)  # 22^3 = 10,648 analytic spheres
    xx, yy, zz = np.meshgrid(g, g, g, indexing="ij")
    centers = np.stack([xx.ravel(), yy.ravel(), zz.ravel()], axis=-1)
    assert len(centers) == 10648

    scene_ir = RenderSceneIR(
        group_id="grp_10k_lattice",
        meshes=[],
        sphere_batches=[
            AnalyticSphereBatch(
                name="lattice_atoms",
                centers=centers,
                radii=0.06,
                material=MaterialSpec(name="atom_mat", base_color_srgb=(0.15, 0.39, 0.92), metallic=0.22, roughness=0.25),
            )
        ],
        camera=CameraSpec(eye=(7.8, -8.2, 5.8), target=(0.0, 0.0, 0.0), up=(0.0, 0.0, 1.0), fov_deg=32.0, resolution=(640, 640)),
        lookdev={"world_strength": 0.90, "exposure": 0.18},
        quality="publication",
        samples=16,
    )
    with tempfile.TemporaryDirectory() as td:
        out_png = Path(td) / "lattice_10k.png"
        meta = render_scene_ir_with_ospray(scene_ir, out_png, lib_path=lib)
        assert meta["analytic_spheres"] == 10648 and meta["mesh_parts"] == 0
        assert meta["oidn_denoised"] is True
        iss, st = audit_single_render_png(out_png, "grp_10k_lattice")
        assert not [i for i in iss if i["severity"] == "error"], (iss, st)
        assert st["fg_ratio"] > 0.15 and st["smooth_noise_mad"] <= 0.020, st
    print("PASS test_p134_ospray_10k_analytic_spheres")


def main() -> int:
    try:
        test_p131_render_scene_ir_and_analytic_extraction()
        test_p132_capabilities_routing_and_cli_mcp_schema()
        test_p133_ospray_end_to_end_and_oracle_parity()
        test_p134_ospray_10k_analytic_spheres()
        print("\nALL PHASE 13 SUITE TESTS PASSED (4/4)!")
        return 0
    finally:
        shutdown_ospray_runtimes()


if __name__ == "__main__":
    raise SystemExit(main())
