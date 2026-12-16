"""Phase 12 regression & verification suite:
- P12.1: Phase 11 review polish (EXT_UNKNOWN & unconditional MCP EXT_PENDING_APPROVAL on geometry cache hit,
         `editor.py` quality string normalization, `_PersistentCyclesWorker._kill_locked` stream closing)
- P12.2: Small-feature edge sharpness, smooth-region residual noise MAD, and reference-pair `compare_render_fidelity`
- P12.3: Native Science sharp clean infographic flagship (`solid_state_battery_science_v1`) build & strict `science_double` audit
"""
from __future__ import annotations

import copy
import io
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.render_engines import _PersistentCyclesWorker
from sci_fig.compositor.cache import compute_geometry_hash
from sci_fig.compositor.compiler import compile_figure_v1, make_default_render_fn
from sci_fig.compositor.editor import apply_incremental_edit
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.render_audit import audit_single_render_png, compare_render_fidelity


def test_p121_phase11_review_polish() -> None:
    # 1) Geometry cache hit trust boundary: EXT_UNKNOWN & unconditional MCP EXT_PENDING_APPROVAL
    ir = json.loads((EXAMPLES / "catalysis_nature_3d_v3.figure.json").read_text(encoding="utf-8"))
    grp = next(g for g in ir["scene_groups"] if g["group_id"] == "grp_site_3d")
    obj_map = {o["object_id"]: o for o in ir["geometry_nodes"]}
    ent_map = {e["id"]: e for e in ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in ir["evidence"]}
    colors = ir["visual_direction"]["color_semantics"]
    ext_map = {e["ext_id"]: e for e in ir.get("extensions", [])}

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        assets = td_path / "assets"
        assets.mkdir(parents=True, exist_ok=True)
        reg = td_path / "approved_extensions.json"

        # Case A: ext_map is empty on cache hit -> must fail with EXT_UNKNOWN, never skip check
        gh_empty = compute_geometry_hash(grp, obj_map, ent_map, ev_map, colors, ext_map=None)
        (assets / f"{grp['group_id']}_geom_{gh_empty}.glb").write_bytes(b"glTFdummy")
        (assets / f"{grp['group_id']}_geom_{gh_empty}.geom.json").write_text(
            json.dumps({"has_transparent_materials": False}), encoding="utf-8"
        )
        rfn_unknown = make_default_render_fn(
            allow_extensions=True,
            ext_map={},
            trust_mode="cli",
        )
        try:
            rfn_unknown(grp, obj_map, ent_map, ev_map, colors, assets / "out.png")
            raise AssertionError("Expected EXT_UNKNOWN on undeclared ext cache hit")
        except ValueError as exc:
            assert "EXT_UNKNOWN" in str(exc), exc

        # Case B: MCP mode with valid ext_map & unapproved SHA on cache hit -> EXT_PENDING_APPROVAL
        gh_valid = compute_geometry_hash(grp, obj_map, ent_map, ev_map, colors, ext_map=ext_map)
        (assets / f"{grp['group_id']}_geom_{gh_valid}.glb").write_bytes(b"glTFdummy")
        (assets / f"{grp['group_id']}_geom_{gh_valid}.geom.json").write_text(
            json.dumps({"has_transparent_materials": False}), encoding="utf-8"
        )
        rfn_mcp = make_default_render_fn(
            allow_extensions=True,
            ext_map=ext_map,
            trust_mode="mcp",
            approval_registry_path=reg,
        )
        try:
            rfn_mcp(grp, obj_map, ent_map, ev_map, colors, assets / "out.png")
            raise AssertionError("Expected EXT_PENDING_APPROVAL on unapproved MCP ext cache hit")
        except PermissionError as exc:
            assert "EXT_PENDING_APPROVAL" in str(exc), exc

    # 2) editor.py normalizes " DRAFT " -> "draft" and resets publication samples=20 cleanly
    base_ir = json.loads((EXAMPLES / "electrocatalysis_nanosheet.figure.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "proj"
        seen_samples = []

        def fake_render(grp, obj_map, ent_map, ev_map, colors, out_png, asset_stem=None):
            out_png.parent.mkdir(parents=True, exist_ok=True)
            arr = np.zeros((32, 32, 4), dtype=np.uint8)
            arr[8:24, 8:24] = [40, 120, 200, 255]
            Image.fromarray(arr, "RGBA").save(out_png)
            return {
                "engine": "mock",
                "render_quality": "publication",
                "samples": 20,
                "probe_uvs": {},
                "probe_world_coords": {},
            }

        compile_figure_v1(base_ir, pdir, render_group_fn=fake_render, backend_tag="blender", base_dir=ROOT)

        def fake_render_capture(grp, obj_map, ent_map, ev_map, colors, out_png, asset_stem=None):
            return fake_render(grp, obj_map, ent_map, ev_map, colors, out_png, asset_stem)

        # Verify quality=" DRAFT " updates samples away from legacy 20 (passes eff_render_params["quality"] == "draft")
        ir_on_disk = json.loads((pdir / "figure_ir.json").read_text(encoding="utf-8"))
        for g_entry in ir_on_disk["edit_state"]["render_cache"].values():
            if isinstance(g_entry, dict) and isinstance(g_entry.get("render_meta"), dict):
                g_entry["render_meta"]["samples"] = 20
                g_entry["render_meta"]["quality"] = "publication"
        (pdir / "figure_ir.json").write_text(json.dumps(ir_on_disk, indent=2), encoding="utf-8")

        def spy_render(grp, obj_map, ent_map, ev_map, colors, out_png, asset_stem=None):
            seen_samples.append(True)
            out_png.parent.mkdir(parents=True, exist_ok=True)
            arr = np.zeros((32, 32, 4), dtype=np.uint8)
            arr[8:24, 8:24] = [40, 120, 200, 255]
            Image.fromarray(arr, "RGBA").save(out_png)
            return {"engine": "mock", "probe_uvs": {}, "probe_world_coords": {}}

        edit_res = apply_incremental_edit(
            pdir,
            [{"op": "set_color", "color_key": "nanosheet", "hex": "#1D4ED8"}],
            render_group_fn=spy_render,
            backend_tag="blender",
            render_params={"quality": " DRAFT "},
            base_dir=ROOT,
        )
        assert seen_samples, "Expected recompile to invoke renderer"
        assert edit_res["status"] == "EDITED_AND_COMPILED"
        from sci_fig.backends.lookdev import resolve_lookdev
        from sci_fig.compositor.cache import compute_group_hash
        edited_ir = json.loads((pdir / "figure_ir.json").read_text(encoding="utf-8"))
        e_obj = {o["object_id"]: o for o in edited_ir["geometry_nodes"]}
        e_ent = {e["id"]: e for e in edited_ir["scientific_entities"]}
        e_ev = {e["id"]: e for e in edited_ir["evidence"]}
        e_cols = edited_ir["visual_direction"]["color_semantics"]
        e_ld = edited_ir["visual_direction"].get("lookdev")
        grp_cu = next(g for g in edited_ir["scene_groups"] if g["group_id"] == "grp_cu_array")
        expected_draft_h = compute_group_hash(
            grp_cu,
            e_obj,
            e_ent,
            e_ev,
            e_cols,
            resolved_backend="blender",
            render_params={"samples": 8, "quality": "draft"},
            resolved_lookdev=resolve_lookdev(e_ld, grp_cu.get("lighting")),
        )
        assert edited_ir["edit_state"]["render_cache"]["grp_cu_array"]["hash"] == expected_draft_h

    # 3) _PersistentCyclesWorker._kill_locked explicitly closes stdin/stdout/stderr pipes
    class _TrackStream(io.StringIO):
        def __init__(self):
            super().__init__()
            self.was_closed = False

        def close(self) -> None:
            self.was_closed = True
            super().close()

    class _FakeProc:
        def __init__(self):
            self.stdin = _TrackStream()
            self.stdout = _TrackStream()
            self.stderr = _TrackStream()

        def poll(self):
            return 0  # already exited

    w = _PersistentCyclesWorker("blender_exe", Path("blender"))
    fp = _FakeProc()
    w._proc = fp
    w._ready = True
    w._kill_locked()
    assert fp.stdin.was_closed and fp.stdout.was_closed and fp.stderr.was_closed
    print("PASS test_p121_phase11_review_polish")


def test_p122_noise_sharpness_and_fidelity_gates() -> None:
    # Build crisp synthetic geometric foreground (concentric bands)
    h, w = 256, 256
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[40:216, 40:216] = [48, 108, 178, 255]
    arr[88:168, 88:168] = [212, 130, 26, 255]

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        p_clean = td_path / "clean.png"
        Image.fromarray(arr, "RGBA").save(p_clean)
        iss_c, st_c = audit_single_render_png(p_clean, "grp_clean")
        bad_c = [i["code"] for i in iss_c if i["code"] in ("RENDER_RESIDUAL_NOISE", "RENDER_EXCESSIVE_NOISE", "RENDER_OVERBLURRED")]
        assert not bad_c, iss_c
        assert st_c["smooth_noise_mad"] == 0.0 and st_c["edge_hf_ratio"] > 0.16

        # Red test 1: moderate residual noise -> RENDER_RESIDUAL_NOISE warning (mad > 0.020)
        rng = np.random.default_rng(123)
        na_warn = arr.astype(np.float32) / 255.0
        na_warn[40:216, 40:216, :3] = np.clip(na_warn[40:216, 40:216, :3] + rng.normal(0.0, 0.015, (176, 176, 3)), 0.0, 1.0)
        p_warn = td_path / "noisy_warn.png"
        Image.fromarray(np.round(na_warn * 255.0).astype(np.uint8), "RGBA").save(p_warn)
        iss_w, st_w = audit_single_render_png(p_warn, "grp_noisy_w")
        assert 0.020 < st_w["smooth_noise_mad"] <= 0.045, st_w
        assert any(i["code"] == "RENDER_RESIDUAL_NOISE" and i["severity"] == "warning" for i in iss_w), iss_w

        # Red test 2: excessive noise -> RENDER_EXCESSIVE_NOISE error (mad > 0.045)
        na_err = arr.astype(np.float32) / 255.0
        na_err[40:216, 40:216, :3] = np.clip(na_err[40:216, 40:216, :3] + rng.normal(0.0, 0.06, (176, 176, 3)), 0.0, 1.0)
        p_err = td_path / "noisy_err.png"
        Image.fromarray(np.round(na_err * 255.0).astype(np.uint8), "RGBA").save(p_err)
        iss_e, st_e = audit_single_render_png(p_err, "grp_noisy_e")
        assert st_e["smooth_noise_mad"] > 0.045, st_e
        assert any(i["code"] == "RENDER_EXCESSIVE_NOISE" and i["severity"] == "error" for i in iss_e), iss_e

        # Red test 3: over-blurred render -> RENDER_OVERBLURRED warning
        p_blur = td_path / "blur4.png"
        Image.open(p_clean).filter(ImageFilter.GaussianBlur(radius=4)).save(p_blur)
        iss_b, st_b = audit_single_render_png(p_blur, "grp_blur")
        assert any(i["code"] == "RENDER_OVERBLURRED" and i["severity"] == "warning" for i in iss_b), (st_b, iss_b)

        # Pair fidelity helper: exact self-parity + sensitivity to blur
        ref_rgba = np.asarray(Image.open(p_clean).convert("RGBA"), dtype=np.uint8)
        blur_rgba = np.asarray(Image.open(p_blur).convert("RGBA"), dtype=np.uint8)
        same_m = compare_render_fidelity(ref_rgba, ref_rgba)
        assert same_m["silhouette_iou"] == 1.0 and same_m["fg_psnr_db"] == 99.0 and same_m["edge_f1"] == 1.0
        assert same_m["hf_lap_ratio"] == 1.0
        blur_m = compare_render_fidelity(ref_rgba, blur_rgba)
        assert blur_m["hf_lap_ratio"] < 0.25 and blur_m["edge_f1"] < 0.60, blur_m
    print("PASS test_p122_noise_sharpness_and_fidelity_gates")


def test_p123_science_flagship_strict_audit() -> None:
    ir = json.loads((EXAMPLES / "solid_state_battery_science_v1.figure.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "science_flagship.project"
        res = compile_figure_v1(
            copy.deepcopy(ir),
            pdir,
            backend_tag="blender",
            render_params={"quality": "publication"},
            base_dir=EXAMPLES,
            allow_extensions=True,
        )
        assert res["quality"] == "publication"
        assert res["hard_constraints"]["min_font_pt_seen"] >= 6.0

        aud = audit_figure_project(pdir, journal_preset="science_double", base_dir=ROOT)
        assert aud["overall_status"] == "PASS", json.dumps(aud, indent=2)
        assert aud["summary"]["errors"] == 0 and aud["summary"]["warnings"] == 0, aud["issues"]
        assert aud["metrics"]["publication"]["observed_font_families"] == ["Arial"]
        assert aud["metrics"]["publication"]["min_rendered_font_pt"] >= 6.0
        assert aud["metrics"]["render"]["max_oracle_error"] < 0.002
        for gid, gstat in aud["metrics"]["render"]["groups"].items():
            assert gstat["smooth_noise_mad"] <= 0.020, (gid, gstat)
            assert gstat["edge_hf_ratio"] >= 0.05, (gid, gstat)
    print("PASS test_p123_science_flagship_strict_audit")


def main() -> int:
    test_p121_phase11_review_polish()
    test_p122_noise_sharpness_and_fidelity_gates()
    test_p123_science_flagship_strict_audit()
    print("\nALL PHASE 12 SUITE TESTS PASSED (3/3)!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
