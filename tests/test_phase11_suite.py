"""Phase 11 regression & runtime suite:
- P11.1: `draft` vs `publication` quality SSOT + decoupled Geometry Cache hash invariance
- P11.2: Official `bpy` Python module discovery, `select_cycles_runtime`, and redacted `probe_capabilities`
- P11.3: Persistent Cycles worker multi-job reuse, Geometry Cache hit on camera/quality upgrade,
         anti-silent-downgrade audit (`DRAFT_QUALITY_NOT_FOR_PUBLICATION`) & export (`EXPORT_DRAFT_FORBIDDEN`),
         and clean zero-orphan worker shutdown
- P11.4: MCP `build(quality="draft")` + `export` draft guard + `edit(quality="publication")` upgrade
"""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.capabilities import (
    find_bpy_python,
    probe_capabilities,
    select_cycles_runtime,
    select_render_backend,
)
from sci_fig.backends.render_engines import (
    _WORKER_POOL,
    _PersistentCyclesWorker,
    resolve_quality_settings,
    shutdown_persistent_workers,
)
from sci_fig.compositor.cache import compute_geometry_hash, compute_group_hash
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.editor import apply_incremental_edit
from sci_fig.export.publication import export_figure_project
from sci_fig.mcp.server import McpServer
from sci_fig.validation.critique import audit_figure_project


def _minimal_3d_ir() -> dict:
    """Real validated built-in 3D IR (electrocatalysis_nanosheet: 3 raster 3D groups + 1 vector 2D group)."""
    return json.loads((EXAMPLES / "electrocatalysis_nanosheet.figure.json").read_text(encoding="utf-8"))


def test_p111_quality_ssot_and_geometry_cache_hash() -> None:
    cam = {"resolution": [1056, 1152]}
    pub = resolve_quality_settings(cam, quality="publication")
    assert pub["resolution"] == [1056, 1152] and pub["samples"] == 20 and pub["save_blend"] is True
    dft = resolve_quality_settings(cam, quality="draft")
    assert dft["resolution"] == [528, 576] and dft["samples"] == 8 and dft["save_blend"] is False
    # Min resolution clamp >= 320 for small canvases AND aspect ratio preservation on non-square canvases
    small_dft = resolve_quality_settings({"resolution": [480, 480]}, quality="draft")
    assert small_dft["resolution"] == [320, 320]
    wide_dft = resolve_quality_settings({"resolution": [900, 400]}, quality="draft")
    assert wide_dft["resolution"] == [720, 320], wide_dft
    assert abs((wide_dft["resolution"][0] / wide_dft["resolution"][1]) - (900.0 / 400.0)) < 0.01
    try:
        resolve_quality_settings(cam, quality="ultra_bogus")
        raise AssertionError("Expected INVALID_RENDER_QUALITY")
    except ValueError as exc:
        assert "INVALID_RENDER_QUALITY" in str(exc)

    ir = _minimal_3d_ir()
    grp = next(g for g in ir["scene_groups"] if g["group_id"] == "grp_cu_array")
    obj_map = {o["object_id"]: o for o in ir["geometry_nodes"]}
    ent_map = {e["id"]: e for e in ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in ir["evidence"]}
    colors = ir["visual_direction"]["color_semantics"]

    gh1 = compute_geometry_hash(grp, obj_map, ent_map, ev_map, colors)
    # Camera / lighting / preferred_render_backend changes MUST NOT invalidate geometry hash
    grp_cam = copy.deepcopy(grp)
    grp_cam["camera"]["eye"] = [4.0, -4.2, 2.8]
    grp_cam["lighting"] = {"exposure": 0.45}
    obj_map_bk = copy.deepcopy(obj_map)
    first_oid = grp["member_object_ids"][0]
    obj_map_bk[first_oid]["preferred_render_backend"] = "blender"
    gh2 = compute_geometry_hash(grp_cam, obj_map_bk, ent_map, ev_map, colors)
    assert gh1 == gh2, (gh1, gh2)

    # Geometry param or color change MUST invalidate geometry hash
    obj_map_geo = copy.deepcopy(obj_map)
    obj_map_geo[first_oid]["params"]["radius"] = 0.25
    assert compute_geometry_hash(grp, obj_map_geo, ent_map, ev_map, colors) != gh1
    first_ck = obj_map[first_oid]["params"]["color_key"]
    colors_mod = dict(colors, **{first_ck: "#1D4ED8"})
    assert compute_geometry_hash(grp, obj_map, ent_map, ev_map, colors_mod) != gh1

    # Render group hash separates draft from publication while keeping legacy publication hash intact
    rh_pub = compute_group_hash(grp, obj_map, ent_map, ev_map, colors, "blender_cpu", render_params={"samples": 20})
    rh_dft = compute_group_hash(
        grp, obj_map, ent_map, ev_map, colors, "blender_cpu", render_params={"samples": 8, "quality": "draft"}
    )
    assert rh_pub != rh_dft

    # Extension trust boundary MUST still trigger even when geometry cache files exist on disk
    from sci_fig.compositor.compiler import make_default_render_fn

    ir_ext = json.loads((EXAMPLES / "perovskite_materials_v3.figure.json").read_text(encoding="utf-8"))
    ext_map = {e["ext_id"]: e for e in ir_ext["extensions"]}
    grp_ext = next(g for g in ir_ext["scene_groups"] if g["group_id"] == "grp_device")
    om_ext = {o["object_id"]: o for o in ir_ext["geometry_nodes"]}
    em_ext = {e["id"]: e for e in ir_ext["scientific_entities"]}
    ev_ext = {e["id"]: e for e in ir_ext["evidence"]}
    col_ext = ir_ext["visual_direction"]["color_semantics"]
    gh_ext = compute_geometry_hash(grp_ext, om_ext, em_ext, ev_ext, col_ext, ext_map=ext_map)
    with tempfile.TemporaryDirectory(prefix="scifig_p111_ext_") as td:
        ad = Path(td)
        (ad / f"grp_device_geom_{gh_ext}.glb").write_bytes(b"glTFdummy")
        (ad / f"grp_device_geom_{gh_ext}.geom.json").write_text('{"has_transparent_materials": true}', encoding="utf-8")
        rfn = make_default_render_fn(ext_map=ext_map, allow_extensions=False, trust_mode="cli")
        try:
            rfn(grp_ext, om_ext, em_ext, ev_ext, col_ext, ad / "out.png", asset_stem=ad / "grp_device_x")
            raise AssertionError("Expected EXT_DISABLED even on geometry cache hit")
        except PermissionError as exc:
            assert "EXT_DISABLED" in str(exc), exc
    print("PASS test_p111_quality_ssot_and_geometry_cache_hash")


def test_p112_bpy_discovery_and_cycles_runtime_selection() -> None:
    old_env = {k: os.environ.get(k) for k in ("SCI_FIG_BPY_PYTHON", "SCI_FIG_CYCLES_RUNTIME")}
    try:
        os.environ["SCI_FIG_BPY_PYTHON"] = sys.executable
        os.environ["SCI_FIG_CYCLES_RUNTIME"] = "bpy"
        found = find_bpy_python()
        assert found is not None and found.resolve() == Path(sys.executable).resolve()
        sel = select_cycles_runtime("auto")
        assert sel is not None and sel[0] == "bpy" and sel[1].resolve() == Path(sys.executable).resolve()

        caps_red = probe_capabilities(redact_paths=True)
        assert caps_red["render"]["bpy_module"]["available"] is True
        assert "path" not in caps_red["render"]["bpy_module"]
        assert caps_red["render"]["blender_cpu"]["available"] is True

        # Simulated bpy-only host (blender_exe unavailable, bpy_module available) still routes blender_cpu!
        fake_caps = copy.deepcopy(caps_red)
        fake_caps["render"]["blender_cpu"]["available"] = True
        fake_caps["render"]["bpy_module"]["available"] = True
        assert select_render_backend("auto", True, caps=fake_caps) == "blender_cpu"
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    print("PASS test_p112_bpy_discovery_and_cycles_runtime_selection")


def test_p113_persistent_worker_draft_pub_and_geometry_cache_hit() -> None:
    if select_cycles_runtime("auto") is None:
        print("SKIP test_p113 (no Cycles runtime available)")
        return

    ir = _minimal_3d_ir()
    expected_3d = {"grp_hpc", "grp_ng", "grp_cu_array", "grp_hcooh"}
    try:
        with tempfile.TemporaryDirectory(prefix="scifig_p113_") as td:
            pdir = Path(td) / "proj"
            # 1. Draft build (persistent worker starts & serves all 3 raster 3D groups, geometry cache miss)
            res_dft = compile_figure_v1(
                copy.deepcopy(ir),
                pdir,
                backend_tag="blender",
                render_params={"quality": "draft", "persistent": True},
                base_dir=EXAMPLES,
            )
            assert res_dft["quality"] == "draft"
            assert set(res_dft["rendered_groups"]) == expected_3d
            assert res_dft["geometry_cached_groups"] == []
            ir_saved = json.loads((pdir / "figure_ir.json").read_text(encoding="utf-8"))
            rm_dft = ir_saved["edit_state"]["render_cache"]["grp_cu_array"]["render_meta"]
            assert rm_dft["render_quality"] == "draft"
            assert rm_dft["render_samples"] == 8
            assert rm_dft["render_res"] == [320, 320]
            assert rm_dft["render_persistent"] is True
            assert not list((pdir / "assets").glob("*.blend")), "Draft mode must skip .blend write"

            # 2. RED-TEST: audit MUST fail with DRAFT_QUALITY_NOT_FOR_PUBLICATION
            rep_dft = audit_figure_project(pdir, journal_preset="nature_double", base_dir=EXAMPLES)
            assert rep_dft["overall_status"] == "FAIL"
            assert any(i["code"] == "DRAFT_QUALITY_NOT_FOR_PUBLICATION" for i in rep_dft["issues"]), rep_dft["issues"]

            # 3. RED-TEST: export MUST refuse draft unless allow_draft=True
            try:
                export_figure_project(pdir, formats=("pdf",))
                raise AssertionError("Expected EXPORT_DRAFT_FORBIDDEN on draft project")
            except ValueError as exc:
                assert "EXPORT_DRAFT_FORBIDDEN" in str(exc), exc

            # 4. Upgrade to publication + tweak camera eye -> MUST hit Geometry Cache & reuse persistent worker!
            edit_res = apply_incremental_edit(
                pdir,
                [{"op": "set_camera", "group_id": "grp_cu_array", "eye": [2.6, -2.5, 1.8]}],
                backend_tag="blender",
                render_params={"quality": "publication", "persistent": True},
                base_dir=EXAMPLES,
            )
            comp_pub = edit_res["compile"]
            assert comp_pub["quality"] == "publication"
            assert set(comp_pub["rendered_groups"]) == expected_3d
            assert set(comp_pub["geometry_cached_groups"]) == expected_3d, comp_pub
            ir_pub = json.loads((pdir / "figure_ir.json").read_text(encoding="utf-8"))
            rm_pub = ir_pub["edit_state"]["render_cache"]["grp_cu_array"]["render_meta"]
            assert rm_pub["render_quality"] == "publication"
            assert rm_pub["render_samples"] == 20, "Upgrading draft->publication must not inherit draft 8 spp"
            assert rm_pub["render_res"] == [512, 512]
            assert rm_pub["mesh_geometry_cache_hit"] is True
            assert list((pdir / "assets").glob("*.blend")), "Publication mode must preserve .blend source"

            # Verify persistent worker actually served >= 8 jobs in the same live process
            assert _WORKER_POOL, "Expected active persistent Cycles worker in pool"
            worker = next(iter(_WORKER_POOL.values()))
            assert worker.is_alive() and worker.jobs_served >= 8, (worker.is_alive(), worker.jobs_served)

            # Audit now has ZERO draft errors
            rep_pub = audit_figure_project(pdir, journal_preset="nature_double", base_dir=EXAMPLES)
            assert not any(i["code"] == "DRAFT_QUALITY_NOT_FOR_PUBLICATION" for i in rep_pub["issues"]), rep_pub["issues"]

            # 5. Blocker 1 regression test: persistent worker recycle (max_jobs=2 across 3 renders) + crash recovery
            sel = select_cycles_runtime("auto")
            assert sel is not None
            rt_kind, exe_p = sel
            glb_sample = next((pdir / "assets").glob("*_geom_*.glb"))
            w_cyc = _PersistentCyclesWorker(rt_kind, exe_p, max_jobs=2)
            try:
                base_j = {
                    "glb_path": str(glb_sample.resolve()),
                    "camera": ir["scene_groups"][0]["camera"],
                    "resolution": [160, 160],
                    "samples": 4,
                    "adaptive_threshold": 0.08,
                    "max_bounces": 2,
                    "shadow_catcher_z": None,
                    "save_blend": None,
                    "probe_points_3d": None,
                    "probe_out_json": None,
                    "lookdev": None,
                }
                pids = []
                for idx in range(3):
                    out_p = Path(td) / f"rec_{idx}.png"
                    r_rec = w_cyc.render({**base_j, "out_png": str(out_p.resolve())})
                    assert r_rec["exit_code"] == 0 and out_p.is_file(), (idx, r_rec)
                    assert w_cyc._proc is not None
                    pids.append(w_cyc._proc.pid)
                assert pids[0] == pids[1] and pids[2] != pids[1], f"Expected clean recycle after max_jobs=2, got PIDs {pids}"

                # Simulate unexpected worker kill between calls -> must respawn cleanly and succeed
                assert w_cyc._proc is not None
                w_cyc._proc.kill()
                w_cyc._proc.wait(timeout=5)
                out_respawn = Path(td) / "rec_respawn.png"
                r_respawn = w_cyc.render({**base_j, "out_png": str(out_respawn.resolve())})
                assert r_respawn["exit_code"] == 0 and out_respawn.is_file(), r_respawn
            finally:
                w_cyc.shutdown()
    finally:
        shutdown_persistent_workers()
        assert not _WORKER_POOL, "shutdown_persistent_workers must clear pool cleanly"
    print("PASS test_p113_persistent_worker_draft_pub_and_geometry_cache_hit")


def test_p114_mcp_draft_and_export_guard() -> None:
    if select_cycles_runtime("auto") is None:
        print("SKIP test_p114 (no Cycles runtime available)")
        return
    try:
        with tempfile.TemporaryDirectory(prefix="scifig_p114_") as td:
            ws = Path(td)
            srv = McpServer(ws)
            ir = _minimal_3d_ir()
            # Build draft via MCP
            r_bld, is_err = srv._call_tool_payload(
                "build",
                {"ir": ir, "out_dir": "out_mcp_dft", "backend": "blender", "quality": "draft"},
            )
            assert not is_err and r_bld["ok"] and r_bld["quality"] == "draft", r_bld
            # Export via MCP must fail with EXPORT_DRAFT_FORBIDDEN
            r_exp, is_err_e = srv._call_tool_payload(
                "export",
                {"project_dir": "out_mcp_dft", "formats": ["pdf"]},
            )
            assert is_err_e and r_exp.get("error_code") == "EXPORT_DRAFT_FORBIDDEN", r_exp
    finally:
        shutdown_persistent_workers()
    print("PASS test_p114_mcp_draft_and_export_guard")


if __name__ == "__main__":
    test_p111_quality_ssot_and_geometry_cache_hash()
    test_p112_bpy_discovery_and_cycles_runtime_selection()
    test_p113_persistent_worker_draft_pub_and_geometry_cache_hit()
    test_p114_mcp_draft_and_export_guard()
    print("\nALL PHASE 11 SUITE TESTS PASSED (4/4)!")
