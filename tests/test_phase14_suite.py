"""Phase 14 regression & integration suite:
- P14.1: `crystal_cif` geometry SSOT parity (`geometry_python` <-> `render_scene_ir` <-> `crystal_layout`)
- P14.2: Conservative high-quality auto-routing (`>2000` analytic spheres), PATH quote stripping, analytic estimator
- P14.3: Explicit `sci-fig install-runtime bpy|ospray` CLI (`--dry-run`, SHA-256 verification, ZipSlip guard & offline archive install)
- P14.4: Binary `RenderSceneIR` bundle round-trip, isolated OSPRay persistent subprocess worker, MCP `finally:` resilience,
         `1024x512` non-square Cycles-vs-OSPRay parity, and `>2000` sphere analytic fast-path (zero `.glb` export)
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import os
import sys
import tempfile
from unittest.mock import patch
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sci_fig.mcp.server as mcp_server_mod
from sci_fig.backends import render_engines as render_engines_mod
from sci_fig.backends import render_ospray as render_ospray_mod
from sci_fig.backends.capabilities import find_ospray_lib, select_render_backend
from sci_fig.backends.crystal_layout import compute_crystal_cif_layout, estimate_analytic_sphere_count
from sci_fig.backends.geometry_python import _build_node_parts
from sci_fig.backends.render_ospray import render_scene_ir_with_ospray, shutdown_ospray_runtimes
from sci_fig.backends.render_scene_ir import (
    AnalyticSphereBatch,
    CameraSpec,
    MaterialSpec,
    MeshPrimitive,
    RenderSceneIR,
    extract_analytic_node,
    load_render_scene_ir_bundle,
    save_render_scene_ir_bundle,
)
from sci_fig.backends.runtime_installer import install_bpy_runtime, install_ospray_runtime
from sci_fig.cli import main as cli_main
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.validation.render_audit import compare_render_fidelity


def test_p141_crystal_cif_ssot_parity() -> None:
    ir = json.loads((EXAMPLES / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    obj_map = {o["object_id"]: o for o in ir["geometry_nodes"]}
    ent_map = {e["id"]: e for e in ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in ir["evidence"]}
    colors = ir["visual_direction"]["color_semantics"]
    cif_node = next(o for o in ir["geometry_nodes"] if o["generator"] == "crystal_cif")
    cif_ident = copy.deepcopy(cif_node)
    cif_ident["transform"] = {"translate": [0.0, 0.0, 0.0], "rotate_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]}

    layout = compute_crystal_cif_layout(cif_ident, colors, ev_map, ent_map, base_dir=ROOT)
    parts = _build_node_parts(cif_ident, colors, ev_map, ent_map, base_dir=ROOT)
    analytic = extract_analytic_node(cif_ident, colors, ev_map, ent_map, base_dir=ROOT)
    assert analytic is not None
    batches, extra_meshes, _trans = analytic

    assert len(layout.atom_groups) == len(batches)
    total_layout_atoms = sum(len(g.positions) for g in layout.atom_groups)
    total_batch_atoms = sum(len(b.centers) for b in batches)
    assert total_layout_atoms == total_batch_atoms == 64

    parts_by_name = {name: mesh for name, mesh, _ in parts}
    for grp, batch in zip(layout.atom_groups, batches):
        assert abs(float(batch.radii) - grp.radius) < 1e-6
        np.testing.assert_allclose(batch.centers, grp.positions, atol=1e-5)
        atom_mesh = parts_by_name[f"{grp.symbol}_atoms"]
        # Centroid of all sphere vertices matches centroid of analytic centers cleanly
        np.testing.assert_allclose(atom_mesh.vertices.mean(axis=0), grp.positions.mean(axis=0), atol=1e-3)

    # Bond & cell-edge mesh counts match layout SSOT
    if layout.bonds:
        assert "crystal_bonds" in parts_by_name
        assert any(m.name.endswith("__crystal_bonds") for m in extra_meshes)
        assert abs(len(parts_by_name["crystal_bonds"].faces) - next(m for m in extra_meshes if m.name.endswith("__crystal_bonds")).faces.shape[0]) == 0
    if layout.cell_edges:
        assert "unit_cell_box" in parts_by_name
        assert any(m.name.endswith("__unit_cell_box") for m in extra_meshes)

    print("PASS test_p141_crystal_cif_ssot_parity")


def test_p142_conservative_routing_and_path_quotes() -> None:
    caps_both = {
        "render": {
            "blender_cpu": {"available": True},
            "ospray_cpu": {"available": True},
            "jolteon_cpu": {"available": True},
        }
    }
    caps_none = {
        "render": {
            "blender_cpu": {"available": False},
            "ospray_cpu": {"available": False},
            "jolteon_cpu": {"available": False},
        }
    }

    # Normal sphere counts keep Cycles as primary baseline
    assert select_render_backend("auto", False, caps=caps_both, analytic_sphere_count=64) == "blender_cpu"
    assert select_render_backend("auto", True, caps=caps_both, analytic_sphere_count=2000) == "blender_cpu"
    # Large analytic sphere count (>2000) without shadow catcher / SSS routes to OSPRay
    assert select_render_backend(
        "auto", False, caps=caps_both, analytic_sphere_count=2500, has_shadow_catcher=False, has_sss_lookdev=False
    ) == "ospray_cpu"
    # Shadow catcher or SSS lookdev preserves Cycles even when >2000 spheres
    assert select_render_backend(
        "auto", False, caps=caps_both, analytic_sphere_count=5000, has_shadow_catcher=True, has_sss_lookdev=False
    ) == "blender_cpu"
    assert select_render_backend(
        "auto", False, caps=caps_both, analytic_sphere_count=5000, has_shadow_catcher=False, has_sss_lookdev=True
    ) == "blender_cpu"

    # Missing all backends gives actionable `sci-fig install-runtime` instructions
    try:
        select_render_backend("auto", True, caps=caps_none)
        raise AssertionError("Expected RuntimeError when no render runtime exists")
    except RuntimeError as exc:
        assert "sci-fig install-runtime" in str(exc), str(exc)

    # Quoted PATH entries on Windows must still resolve OSPRay library
    lib_name = "ospray.dll" if os.name == "nt" else ("libospray.dylib" if sys.platform == "darwin" else "libospray.so")
    old_osp = os.environ.get("OSPRAY_BIN")
    old_path = os.environ.get("PATH", "")
    with tempfile.TemporaryDirectory() as td:
        qdir = Path(td) / "osp_quoted"
        qdir.mkdir()
        (qdir / lib_name).write_bytes(b"stub")
        with patch.object(Path, "home", return_value=Path(td)):
            os.environ.pop("OSPRAY_BIN", None)
            os.environ["PATH"] = f'"{qdir}"' + os.pathsep + old_path
            try:
                found = find_ospray_lib()
                assert found is not None and found.resolve() == (qdir / lib_name).resolve(), found
            finally:
                os.environ["PATH"] = old_path
                if old_osp is not None:
                    os.environ["OSPRAY_BIN"] = old_osp

    # Analytic sphere count estimator
    ir = json.loads((EXAMPLES / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    obj_map = {o["object_id"]: o for o in ir["geometry_nodes"]}
    ent_map = {e["id"]: e for e in ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in ir["evidence"]}
    grp_cif = next(g for g in ir["scene_groups"] if g["group_id"] == "grp_step4_cif")
    cnt, all_ana = estimate_analytic_sphere_count(grp_cif, obj_map, ent_map, ev_map, base_dir=ROOT)
    assert cnt == 64 and all_ana is True, (cnt, all_ana)
    grp_mix = next(g for g in ir["scene_groups"] if g["group_id"] != "grp_step4_cif")
    _c2, all_ana_mix = estimate_analytic_sphere_count(grp_mix, obj_map, ent_map, ev_map, base_dir=ROOT)
    assert all_ana_mix is False

    print("PASS test_p142_conservative_routing_and_path_quotes")


def test_p143_install_runtime_cli_and_security() -> None:
    # 1. CLI --dry-run plans for both bpy and ospray
    for rt in ("bpy", "ospray"):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_main(["install-runtime", rt, "--dry-run"])
        assert rc == 0
        payload = json.loads(buf.getvalue())
        assert payload["ok"] is True and payload["dry_run"] is True and payload["runtime"] == rt

    lib_name = "ospray.dll" if os.name == "nt" else ("libospray.dylib" if sys.platform == "darwin" else "libospray.so")
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)

        # 2. Fake valid zip + SHA-256 mismatch check + valid extraction check
        good_zip = td_p / "good_ospray.zip"
        with zipfile.ZipFile(good_zip, "w") as zf:
            zf.writestr(f"ospray-3.2.0/bin/{lib_name}", b"fake-ospray-bin")
        good_sha = hashlib.sha256(good_zip.read_bytes()).hexdigest()

        try:
            install_ospray_runtime(
                target_dir=td_p / "dst_bad_sha",
                archive_path=good_zip,
                expected_sha256="0" * 64,
                run_smoke=False,
            )
            raise AssertionError("Expected RUNTIME_SHA256_MISMATCH")
        except ValueError as exc:
            assert "RUNTIME_SHA256_MISMATCH" in str(exc), str(exc)

        # 3. ZipSlip archive path traversal MUST fail even with matching SHA-256
        slip_zip = td_p / "slip.zip"
        with zipfile.ZipFile(slip_zip, "w") as zf:
            zf.writestr("../evil_escape.txt", b"boom")
            zf.writestr(f"bin/{lib_name}", b"fake")
        slip_sha = hashlib.sha256(slip_zip.read_bytes()).hexdigest()
        try:
            install_ospray_runtime(
                target_dir=td_p / "dst_slip",
                archive_path=slip_zip,
                expected_sha256=slip_sha,
                run_smoke=False,
            )
            raise AssertionError("Expected RUNTIME_ARCHIVE_UNSAFE_PATH")
        except ValueError as exc:
            assert "RUNTIME_ARCHIVE_UNSAFE_PATH" in str(exc), str(exc)
        assert not (td_p / "evil_escape.txt").exists()

        # 4. Valid offline archive extraction + install_manifest.json
        ok_dst = td_p / "dst_ok"
        res_ok = install_ospray_runtime(
            target_dir=ok_dst,
            archive_path=good_zip,
            expected_sha256=good_sha,
            run_smoke=False,
        )
        assert res_ok["ok"] is True and res_ok["sha256"] == good_sha
        assert (ok_dst / "install_manifest.json").is_file()
        assert Path(res_ok["library"]).is_file()

        # 5. Unmanaged non-empty directory protection (bpy & ospray, with and without --force)
        unmanaged = td_p / "user_important_dir"
        unmanaged.mkdir()
        sentinel = unmanaged / "notes.txt"
        sentinel.write_text("keep-me", encoding="utf-8")
        for force_flag in (False, True):
            try:
                install_bpy_runtime(target_dir=unmanaged, force=force_flag, run_smoke=False)
                raise AssertionError(f"Expected unmanaged guard for bpy force={force_flag}")
            except (FileExistsError, PermissionError) as exc:
                assert ("RUNTIME_EXISTS" in str(exc)) or ("RUNTIME_UNMANAGED_DIR" in str(exc)), str(exc)
            try:
                install_ospray_runtime(
                    target_dir=unmanaged,
                    archive_path=good_zip,
                    expected_sha256=good_sha,
                    force=force_flag,
                    run_smoke=False,
                )
                raise AssertionError(f"Expected unmanaged guard for ospray force={force_flag}")
            except (FileExistsError, PermissionError) as exc:
                assert ("RUNTIME_EXISTS" in str(exc)) or ("RUNTIME_UNMANAGED_DIR" in str(exc)), str(exc)
        assert sentinel.read_text(encoding="utf-8") == "keep-me"

        # 6. Managed bpy `--force` upgrade rolls back cleanly if venv creation fails
        managed_bpy = td_p / "managed_bpy"
        managed_bpy.mkdir()
        (managed_bpy / "install_manifest.json").write_text(json.dumps({"runtime": "bpy"}), encoding="utf-8")
        old_marker = managed_bpy / "prev_marker.txt"
        old_marker.write_text("old-runtime", encoding="utf-8")
        import sci_fig.backends.runtime_installer as ri_mod
        orig_find_py = ri_mod.find_python311_or_uv
        orig_sub_run = ri_mod.subprocess.run

        def _fake_find(explicit_python=None):
            return ("python", Path(sys.executable))

        def _failing_run(*args, **kwargs):
            raise RuntimeError("simulated network/pip failure")

        ri_mod.find_python311_or_uv = _fake_find
        ri_mod.subprocess.run = _failing_run
        try:
            try:
                install_bpy_runtime(target_dir=managed_bpy, force=True, run_smoke=False)
                raise AssertionError("Expected simulated failure")
            except RuntimeError as exc:
                assert "simulated" in str(exc)
            assert old_marker.read_text(encoding="utf-8") == "old-runtime", "Failed bpy --force must restore backup"
        finally:
            ri_mod.find_python311_or_uv = orig_find_py
            ri_mod.subprocess.run = orig_sub_run

        # 7. Fresh-install mid-way failure cleans up half-created dirs so retry without --force succeeds
        fresh_bpy = td_p / "fresh_bpy_retry"
        fail_state = {"pip_fail": True}

        def _half_fail_bpy_run(cmd, *args, **kwargs):
            cmd_str = " ".join(str(x) for x in cmd)
            if "-m venv" in cmd_str:
                py_sub = fresh_bpy / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                py_sub.parent.mkdir(parents=True, exist_ok=True)
                py_sub.write_bytes(b"stub-py")
                return None
            if fail_state["pip_fail"]:
                raise RuntimeError("simulated pip network abort")
            return None

        ri_mod.find_python311_or_uv = _fake_find
        ri_mod.subprocess.run = _half_fail_bpy_run
        try:
            try:
                install_bpy_runtime(target_dir=fresh_bpy, force=False, run_smoke=False)
                raise AssertionError("Expected simulated pip failure")
            except RuntimeError as exc:
                assert "simulated pip" in str(exc)
            assert not fresh_bpy.exists(), "Failed fresh bpy install must clean up partial directory"

            fail_state["pip_fail"] = False
            res_retry_bpy = install_bpy_runtime(target_dir=fresh_bpy, force=False, run_smoke=False)
            assert res_retry_bpy["ok"] is True and (fresh_bpy / "install_manifest.json").is_file()
        finally:
            ri_mod.find_python311_or_uv = orig_find_py
            ri_mod.subprocess.run = orig_sub_run

        fresh_osp = td_p / "fresh_osp_retry"
        orig_smoke_osp = ri_mod._smoke_test_ospray_lib

        def _fail_smoke(_lib):
            raise RuntimeError("simulated ospray smoke failure")

        ri_mod._smoke_test_ospray_lib = _fail_smoke
        try:
            try:
                install_ospray_runtime(
                    target_dir=fresh_osp,
                    archive_path=good_zip,
                    expected_sha256=good_sha,
                    force=False,
                    run_smoke=True,
                )
                raise AssertionError("Expected simulated smoke failure")
            except RuntimeError as exc:
                assert "simulated ospray smoke" in str(exc)
            assert not fresh_osp.exists(), "Failed fresh ospray install must clean up partial directory"
        finally:
            ri_mod._smoke_test_ospray_lib = orig_smoke_osp

        res_retry_osp = install_ospray_runtime(
            target_dir=fresh_osp,
            archive_path=good_zip,
            expected_sha256=good_sha,
            force=False,
            run_smoke=False,
        )
        assert res_retry_osp["ok"] is True and (fresh_osp / "install_manifest.json").is_file()

        # 8. Fail-closed SHA-256 requirement & HTTPS-only mirror check
        try:
            install_ospray_runtime(
                target_dir=td_p / "dst_nosha_url",
                url="https://example.com/ospray.tar.gz",
                expected_sha256=None,
                run_smoke=False,
            )
            raise AssertionError("Expected RUNTIME_SHA256_REQUIRED for custom URL")
        except ValueError as exc:
            assert "RUNTIME_SHA256_REQUIRED" in str(exc), str(exc)

        try:
            install_ospray_runtime(
                target_dir=td_p / "dst_nosha_ver",
                version="9.9.9-unpinned",
                archive_path=good_zip,
                expected_sha256=None,
                run_smoke=False,
            )
            raise AssertionError("Expected RUNTIME_SHA256_REQUIRED for unpinned archive")
        except ValueError as exc:
            assert "RUNTIME_SHA256_REQUIRED" in str(exc), str(exc)

        try:
            install_bpy_runtime(target_dir=td_p / "dst_bad_mirror", mirror="http://insecure.local/simple", dry_run=True)
            raise AssertionError("Expected RUNTIME_INVALID_MIRROR for http:// mirror")
        except ValueError as exc:
            assert "RUNTIME_INVALID_MIRROR" in str(exc), str(exc)

        # 8. Live offline OSPRay archive install + smoke test when OSPRAY_ARCHIVE env is provided
        env_arc = os.environ.get("OSPRAY_ARCHIVE")
        if env_arc and Path(env_arc).is_file():
            live_dst = td_p / "ospray_live_install"
            live_res = install_ospray_runtime(
                target_dir=live_dst,
                archive_path=Path(env_arc),
                run_smoke=True,
            )
            assert live_res["ok"] is True and live_res["smoke_passed"] is True
            assert live_res["smoke_info"]["oidn_denoised"] is True
            assert live_res["smoke_info"]["worker_isolated"] is True
            print(f"  live archive smoke PASS: {live_res['smoke_info']}")
        else:
            print("  (skipped live OSPRAY_ARCHIVE smoke; set OSPRAY_ARCHIVE to run)")

    print("PASS test_p143_install_runtime_cli_and_security")


def test_p144_isolated_ospray_worker_bundle_and_nonsquare_parity() -> None:
    # 1. Binary RenderSceneIR bundle round-trip
    verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=np.float32)
    faces = np.array([[0, 1, 2]], dtype=np.uint32)
    nrms = np.array([[0, 0, 1], [0, 0, 1], [0, 0, 1]], dtype=np.float32)
    mat = MaterialSpec(name="m0", base_color_srgb=(0.2, 0.4, 0.8), metallic=0.3, roughness=0.25)
    sir = RenderSceneIR(
        group_id="grp_rt",
        meshes=[MeshPrimitive(name="tri", vertices=verts, faces=faces, normals=nrms, material=mat)],
        sphere_batches=[
            AnalyticSphereBatch(
                name="sp_scalar",
                centers=np.array([[0.1, 0.2, 0.3]], dtype=np.float32),
                radii=0.15,
                material=mat,
            ),
            AnalyticSphereBatch(
                name="sp_arr",
                centers=np.array([[0.4, 0.5, 0.6], [0.7, 0.8, 0.9]], dtype=np.float32),
                radii=np.array([0.08, 0.12], dtype=np.float32),
                material=mat,
            ),
        ],
        camera=CameraSpec(eye=(2.0, -2.0, 1.5), target=(0.0, 0.0, 0.0), up=(0.0, 0.0, 1.0), fov_deg=32.0, resolution=(320, 240)),
        lookdev={"exposure": 0.18},
        shadow_catcher_z=-0.5,
        quality="draft",
        samples=8,
        has_transparent_materials=False,
        probe_points_3d={"p0": [0.1, 0.2, 0.3]},
    )
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        man_p, _ = save_render_scene_ir_bundle(sir, td_p, "test_bundle")
        loaded = load_render_scene_ir_bundle(man_p)
        assert loaded.group_id == sir.group_id and loaded.shadow_catcher_z == -0.5
        np.testing.assert_allclose(loaded.meshes[0].vertices, verts)
        np.testing.assert_array_equal(loaded.meshes[0].faces, faces)
        assert float(loaded.sphere_batches[0].radii) == 0.15
        np.testing.assert_allclose(loaded.sphere_batches[1].radii, np.array([0.08, 0.12], dtype=np.float32))
        assert loaded.probe_points_3d == {"p0": [0.1, 0.2, 0.3]}

    # 2. MCP finally cleanup resilience (shutdown_persistent_workers raising still executes shutdown_ospray_runtimes)
    orig_cyc_sd = render_engines_mod.shutdown_persistent_workers
    orig_osp_sd = render_ospray_mod.shutdown_ospray_runtimes
    osp_called = {"n": 0}

    def _boom_cyc():
        raise RuntimeError("boom")

    def _track_osp():
        osp_called["n"] += 1

    render_engines_mod.shutdown_persistent_workers = _boom_cyc
    render_ospray_mod.shutdown_ospray_runtimes = _track_osp
    try:
        with tempfile.TemporaryDirectory() as td_ws:
            try:
                mcp_server_mod.run_mcp_server(
                    Path(td_ws),
                    in_stream=io.BytesIO(b""),
                    out_stream=io.BytesIO(),
                )
                raise AssertionError("Expected RuntimeError('boom') from mocked shutdown")
            except RuntimeError as exc:
                assert "boom" in str(exc)
            assert osp_called["n"] == 1, osp_called
    finally:
        render_engines_mod.shutdown_persistent_workers = orig_cyc_sd
        render_ospray_mod.shutdown_ospray_runtimes = orig_osp_sd

    # 3. Live isolated worker + non-square (1024x512) Cycles vs OSPRay parity + >2000 sphere analytic fast-path
    lib = find_ospray_lib()
    if lib is None:
        print("SKIP live isolated OSPRay worker & parity subtests (Intel OSPRay library not found)")
        return

    ir_base = json.loads((EXAMPLES / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        # Sequential jobs through persistent OSPRay worker subprocess
        out1 = td_p / "seq1.png"
        out2 = td_p / "seq2.png"
        sir_seq = RenderSceneIR(
            group_id="seq_test",
            meshes=[],
            sphere_batches=[
                AnalyticSphereBatch(
                    name="sp",
                    centers=np.array([[0.0, 0.0, 0.0]], dtype=np.float32),
                    radii=0.6,
                    material=mat,
                )
            ],
            camera=CameraSpec(eye=(2.6, -2.6, 1.8), target=(0.0, 0.0, 0.0), up=(0.0, 0.0, 1.0), fov_deg=34.0, resolution=(256, 192)),
            lookdev={"exposure": 0.15},
            quality="draft",
            samples=8,
        )
        m1 = render_scene_ir_with_ospray(sir_seq, out1, persistent=True)
        m2 = render_scene_ir_with_ospray(sir_seq, out2, persistent=True)
        assert m1["worker_isolated"] is True and m1["persistent"] is True and m1["oidn_denoised"] is True
        assert m2["worker_isolated"] is True and m2["persistent"] is True
        w_pool = render_ospray_mod._OSPRAY_WORKERS
        assert len(w_pool) == 1 and next(iter(w_pool.values())).jobs_served >= 2
        shutdown_ospray_runtimes()
        assert not render_ospray_mod._OSPRAY_WORKERS

        # Non-square (1024x512) Cycles vs OSPRay parity on LiF crystal
        ir_ns = copy.deepcopy(ir_base)
        ir_ns["ir_version"] = "1.1.0"
        ir_ns["meta"]["style_profile"] = "nature"
        grp_cif = copy.deepcopy(next(g for g in ir_ns["scene_groups"] if g["group_id"] == "grp_step4_cif"))
        grp_cif.pop("shadow_catcher_z", None)
        grp_cif["camera"]["resolution"] = [1024, 512]
        ir_ns["scene_groups"] = [grp_cif]
        ir_ns["anchors"] = [a for a in ir_ns["anchors"] if a["group_id"] == "grp_step4_cif"]
        ir_ns["layout"]["nodes"] = [n for n in ir_ns["layout"]["nodes"] if n.get("ref_id") == "grp_step4_cif"]
        ir_ns["layout"]["nodes"][0]["x_mm"] = 12.0
        ir_ns["layout"]["nodes"][0]["w_mm"] = 90.0
        ir_ns["layout"]["nodes"][0]["h_mm"] = 48.0
        ir_ns["layout"]["nodes"][0].setdefault("style", {})["asset_fit"] = "fill"
        ir_ns["layout"]["connectors"] = []
        ir_ns["layout"]["annotations"] = [
            a for a in ir_ns["layout"]["annotations"] if a["anchor_id"] in {x["anchor_id"] for x in ir_ns["anchors"]}
        ]
        p_cyc = td_p / "ns_cyc.project"
        p_osp = td_p / "ns_osp.project"
        compile_figure_v1(copy.deepcopy(ir_ns), p_cyc, backend_tag="blender", render_params={"quality": "publication"}, base_dir=ROOT)
        compile_figure_v1(copy.deepcopy(ir_ns), p_osp, backend_tag="ospray", render_params={"quality": "publication"}, base_dir=ROOT)
        cyc_ir = json.loads((p_cyc / "figure_ir.json").read_text(encoding="utf-8"))
        osp_ir = json.loads((p_osp / "figure_ir.json").read_text(encoding="utf-8"))
        ref_im = Image.open(p_cyc / cyc_ir["edit_state"]["render_cache"]["grp_step4_cif"]["png_rel_path"]).convert("RGBA")
        cand_im = Image.open(p_osp / osp_ir["edit_state"]["render_cache"]["grp_step4_cif"]["png_rel_path"]).convert("RGBA")
        assert ref_im.size == (1024, 512) and cand_im.size == (1024, 512), (ref_im.size, cand_im.size)
        fid = compare_render_fidelity(np.asarray(ref_im, dtype=np.uint8), np.asarray(cand_im, dtype=np.uint8))
        assert fid["silhouette_iou"] >= 0.92, fid
        assert fid["edge_f1"] >= 0.70, fid
        assert fid["smooth_noise_cand"] <= 0.020, fid

        # >2000 sphere analytic fast-path (ion_cluster 2100 coords, --backend auto -> OSPRay, 0 .glb emitted)
        coords_2100 = [
            [round(float(x), 3), round(float(y), 3), round(float(z), 3)]
            for x in np.linspace(-1.1, 1.1, 15)
            for y in np.linspace(-1.1, 1.1, 14)
            for z in np.linspace(-1.1, 1.1, 10)
        ]
        assert len(coords_2100) == 2100
        ir_big = copy.deepcopy(ir_ns)
        ion_oid = "obj_big_cluster"
        ion_ent = ir_big["scientific_entities"][0]["id"]
        ir_big["geometry_nodes"] = [
            {
                "object_id": ion_oid,
                "entity_id": ion_ent,
                "evidence_type": ir_base["scientific_entities"][0]["evidence_type"],
                "generator": "ion_cluster",
                "params": {"coords": coords_2100, "radius": 0.04, "color_key": "li_ion"},
                "seed": 42,
            }
        ]
        ir_big["scene_groups"] = [
            {
                "group_id": "grp_big_ions",
                "render_granularity": "scene_group",
                "member_object_ids": [ion_oid],
                "camera": {"eye": [5.5, -5.8, 3.8], "target": [0.0, 0.0, 0.0], "up": [0.0, 0.0, 1.0], "fov_deg": 32.0, "resolution": [512, 512]},
            }
        ]
        ir_big["anchors"] = []
        ir_big["layout"]["annotations"] = []
        ir_big["layout"]["nodes"][0]["ref_id"] = "grp_big_ions"
        p_big = td_p / "big_fast.project"
        compile_figure_v1(ir_big, p_big, backend_tag="auto", render_params={"quality": "draft"}, base_dir=ROOT)
        assert not list((p_big / "assets").glob("*.glb")), "Expected zero .glb files on >2000 analytic fast path"
        big_ir = json.loads((p_big / "figure_ir.json").read_text(encoding="utf-8"))
        rc_big = big_ir["edit_state"]["render_cache"]["grp_big_ions"]
        assert rc_big["backend"] == "ospray_cpu"
        assert rc_big["render_meta"]["mesh_skipped_glb_for_analytic"] is True
        assert rc_big["render_meta"]["render_analytic_spheres"] == 2100
        assert rc_big["render_meta"]["render_worker_isolated"] is True

    shutdown_ospray_runtimes()
    print("PASS test_p144_isolated_ospray_worker_bundle_and_nonsquare_parity")


def main() -> None:
    test_p141_crystal_cif_ssot_parity()
    test_p142_conservative_routing_and_path_quotes()
    test_p143_install_runtime_cli_and_security()
    test_p144_isolated_ospray_worker_bundle_and_nonsquare_parity()
    print("ALL PHASE 14 TESTS PASS")


if __name__ == "__main__":
    main()
