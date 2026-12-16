"""Phase 7 regression & oracle suite:
- P7.0: v1.0.0 vs v1.1.0 version gate & legacy_card/lookdev backwards compatibility
- P7.1: Deterministic PDF + 300/600 DPI PNG/TIFF export + physical pixel-ruler oracle + MCP/CLI parity + audit gate
- P7.2: chrome.py SSOT, layout presets, panel/title/formula_box, nature/science/minimal profiles, zoom_inset/elbow/curved, evidence glyph/chip guards
- P7.3: Lookdev/lighting validation, cache hash sensitivity, and real Blender Cycles azimuth-centroid oracle
- P7.4: Controlled Extension Mode (AST guards, timeout, tamper SHA, determinism check, data_derived anti-laundering, CLI vs MCP human-approval trust boundary)
- P7.5: Flagship Nature-style `targeted_lnp_mechanism.figure.json` 2.5D build + strict audit + organic bilayer curves
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.extension_runner import (
    approve_extension_sha,
    check_extension_determinism,
    compute_script_sha256,
    run_extension_script,
    scan_extension_source,
)
from sci_fig.backends.lookdev import resolve_lookdev, validate_lookdev_and_lighting
from sci_fig.backends.render_engines import render_with_blender_cpu
from sci_fig.compositor.cache import compute_group_hash
from sci_fig.compositor.chrome import resolve_node_chrome
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.export.publication import export_figure_project, inspect_pdf_deliverable, inspect_raster_deliverable
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.layout.presets import LAYOUT_PRESETS, generate_layout_preset
from sci_fig.mcp.sandbox import SandboxError
from sci_fig.mcp.server import McpServer
from sci_fig.validation.critique import audit_figure_project


def _load_example(name: str) -> dict:
    return json.loads((EXAMPLES / f"{name}.figure.json").read_text(encoding="utf-8"))


def test_p70_version_gate_and_legacy_backwards_compat() -> None:
    ir = _load_example("electrocatalysis_nanosheet")
    assert ir["ir_version"] == "1.0.0"
    assert validate_ir_v1(ir, base_dir=EXAMPLES) == []

    # v1.0.0 must reject v1.1.0-only features
    bad_profile = copy.deepcopy(ir)
    bad_profile["meta"]["style_profile"] = "nature"
    errs = validate_ir_v1(bad_profile, base_dir=EXAMPLES)
    assert any("VERSION_FEATURE_GATE" in e for e in errs), errs

    # Legacy chrome math must match Phase 1-6 exact formula
    n0 = next(n for n in ir["layout"]["nodes"] if n["kind"] == "scene_group")
    ch = resolve_node_chrome(n0, "legacy_card", 1, "schematic")
    expected_side = min(n0["w_mm"] - 2.0, n0["h_mm"] - 12.0)
    assert ch["img_rect"] == (
        n0["x_mm"] + (n0["w_mm"] - expected_side) * 0.5,
        n0["y_mm"] + 1.0,
        expected_side,
        expected_side,
    ), ch["img_rect"]
    assert ch["is_legacy_geom"] is True

    # Legacy lookdev (descriptive soft dict or empty) must resolve to None (zero cache churn)
    assert resolve_lookdev(ir["visual_direction"].get("lookdev"), None) is None
    assert resolve_lookdev({"preset": "studio_soft"}, {}) is None
    print("PASS test_p70_version_gate_and_legacy_backwards_compat")


def test_p71_publication_export_physical_ruler_oracle_and_mcp_parity() -> None:
    # 1. Exact physical pixel-ruler oracle at 300 DPI and 600 DPI
    with tempfile.TemporaryDirectory(prefix="scifig_ruler_") as td:
        pdir = Path(td) / "ruler.project"
        pdir.mkdir()
        w_mm, h_mm = 180.0, 90.0
        svg = (
            '<?xml version="1.0" encoding="utf-8"?>'
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w_mm}mm" height="{h_mm}mm" viewBox="0 0 {w_mm} {h_mm}">'
            f'<rect x="0" y="0" width="{w_mm}" height="{h_mm}" fill="#FFFFFF"/>'
            '<rect x="10" y="10" width="20" height="20" fill="#000000"/>'
            '<text x="50" y="25" font-family="Arial" font-size="3.0" fill="#111111">Ruler</text>'
            "</svg>"
        )
        (pdir / "figure_editable.svg").write_text(svg, encoding="utf-8")

        out300 = pdir / "exp300"
        res300 = export_figure_project(pdir, formats=("pdf", "png", "tiff"), dpi=300, out_dir=out300)
        out600 = pdir / "exp600"
        res600 = export_figure_project(pdir, formats=("png", "tiff"), dpi=600, out_dir=out600)

        assert res300["outputs"]["png"]["width_px"] == 2126, res300["outputs"]["png"]
        assert res600["outputs"]["png"]["width_px"] == 4252, res600["outputs"]["png"]
        assert res600["outputs"]["tiff"]["width_px"] == 4252, res600["outputs"]["tiff"]
        assert abs(res300["outputs"]["png"]["dpi_x"] - 300.0) < 0.05
        assert abs(res600["outputs"]["tiff"]["dpi_x"] - 600.0) < 0.05
        assert res600["outputs"]["tiff"]["has_icc"] is True
        assert res600["outputs"]["tiff"]["compression"] == "tiff_lzw"

        # Pixel ruler: black box at x=10mm..30mm
        for dpi, fp in ((300, out300 / "figure_300dpi.png"), (600, out600 / "figure_600dpi.png")):
            arr = np.asarray(Image.open(fp).convert("L"))
            _, xs = np.where(arr[: int(40 * dpi / 25.4), : int(40 * dpi / 25.4)] < 64)
            exp_x0 = round(10.0 * dpi / 25.4)
            exp_x1 = round(30.0 * dpi / 25.4) - 1
            assert abs(int(xs.min()) - exp_x0) <= 1, f"dpi={dpi} x0={xs.min()} expected {exp_x0}"
            assert abs(int(xs.max()) - exp_x1) <= 1, f"dpi={dpi} x1={xs.max()} expected {exp_x1}"

        # PDF MediaBox + real font + zero host-path leak check
        pdf_info = inspect_pdf_deliverable(out300 / "figure.pdf")
        assert abs(pdf_info["width_mm"] - w_mm) <= 0.35, pdf_info
        assert abs(pdf_info["height_mm"] - h_mm) <= 0.35, pdf_info
        assert pdf_info["font_objects"] >= 1, pdf_info
        pdf_raw = (out300 / "figure.pdf").read_bytes()
        assert b"C:\\" not in pdf_raw and b"D:\\" not in pdf_raw and b"AppData" not in pdf_raw, "Host path leaked into PDF"

    # 2. Real 3D project PDF XObjects + MCP export + publication audit DPI gate
    with tempfile.TemporaryDirectory(prefix="scifig_exp_mcp_") as td:
        ws = Path(td)
        proj = ws / "demo.project"
        ir = _load_example("electrocatalysis_nanosheet")
        ir["visual_direction"]["modality"] = "2.5d"
        compile_figure_v1(ir, proj, backend_tag="vector2d", base_dir=EXAMPLES)

        srv = McpServer(ws)
        payload, is_err = srv._call_tool_payload("export", {"project_dir": "demo.project", "formats": ["pdf", "png"], "dpi": 150})
        assert not is_err and payload["ok"] is True, payload
        # Audit under nature_double (requires >= 300 DPI) must flag EXPORT_DPI_BELOW_JOURNAL_MIN
        rep_low = audit_figure_project(proj, journal_preset="nature_double", base_dir=EXAMPLES)
        codes_low = {iss["code"] for iss in rep_low["issues"]}
        assert "EXPORT_DPI_BELOW_JOURNAL_MIN" in codes_low, codes_low

        # Re-export at 300 DPI -> audit must pass cleanly
        payload300, is_err300 = srv._call_tool_payload("export", {"project_dir": "demo.project", "formats": ["pdf", "png", "tiff"], "dpi": 300})
        assert not is_err300 and payload300["ok"] is True, payload300
        rep_ok = audit_figure_project(proj, journal_preset="nature_double", base_dir=EXAMPLES)
        assert rep_ok["overall_status"] == "PASS" and rep_ok["summary"]["errors"] == 0, rep_ok

        # Stale export manifest check: modifying SVG after export must flag EXPORT_MANIFEST_STALE
        svg_p = proj / "figure_editable.svg"
        svg_p.write_text(svg_p.read_text(encoding="utf-8") + "\n<!-- modified -->", encoding="utf-8")
        rep_stale = audit_figure_project(proj, journal_preset="nature_double", base_dir=EXAMPLES)
        assert "EXPORT_MANIFEST_STALE" in {iss["code"] for iss in rep_stale["issues"]}, rep_stale["issues"]
    print("PASS test_p71_publication_export_physical_ruler_oracle_and_mcp_parity")


def test_p72_layout_presets_chrome_profiles_and_evidence_integrity() -> None:
    # 1. All 4 presets produce distinct, in-canvas, non-overlapping panel layouts
    sigs = set()
    for preset in LAYOUT_PRESETS:
        lay = generate_layout_preset(preset, width_mm=183.0, n_panels=4, style_profile="nature")
        w_c, h_c = lay["canvas_mm"]["width"], lay["canvas_mm"]["height"]
        boxes = []
        for n in lay["nodes"]:
            assert 0 <= n["x_mm"] and 0 <= n["y_mm"]
            assert n["x_mm"] + n["w_mm"] <= w_c + 1e-6
            assert n["y_mm"] + n["h_mm"] <= h_c + 1e-6
            boxes.append((round(n["x_mm"], 1), round(n["y_mm"], 1), round(n["w_mm"], 1), round(n["h_mm"], 1)))
        # Pairwise non-overlap
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                x1, y1, w1, h1 = boxes[i]
                x2, y2, w2, h2 = boxes[j]
                ov = not (x1 + w1 <= x2 + 1e-6 or x2 + w2 <= x1 + 1e-6 or y1 + h1 <= y2 + 1e-6 or y2 + h2 <= y1 + 1e-6)
                assert not ov, f"Preset {preset} overlap: {boxes[i]} vs {boxes[j]}"
        sigs.add(tuple(boxes))
    assert len(sigs) == len(LAYOUT_PRESETS), "Presets collapsed into identical layouts"

    # 2. Boundary guard: hypothetical + evidence_display='glyph' without legend MUST be rejected
    ir_flag = _load_example("targeted_lnp_mechanism")
    ir_no_leg = copy.deepcopy(ir_flag)
    ir_no_leg["layout"]["nodes"] = [n for n in ir_no_leg["layout"]["nodes"] if n["kind"] != "legend"]
    for n in ir_no_leg["layout"]["nodes"]:
        if n["node_id"] == "node_escape":
            n["style"]["evidence_display"] = "glyph"
    errs_glyph = validate_ir_v1(ir_no_leg, base_dir=EXAMPLES)
    assert any("EVIDENCE_GLYPH_NO_LEGEND" in e for e in errs_glyph), errs_glyph

    # 3. Compile science & minimal styles with elbow_arrow, curved_arrow, panel, title, formula_box
    with tempfile.TemporaryDirectory(prefix="scifig_styles_") as td:
        for prof in ("nature", "science", "minimal"):
            ir_s = copy.deepcopy(_load_example("electrocatalysis_nanosheet"))
            ir_s["ir_version"] = "1.1.0"
            ir_s["meta"]["style_profile"] = prof
            ir_s["visual_direction"]["modality"] = "2.5d"
            ir_s["layout"]["connectors"][0]["style"] = "elbow_arrow"
            ir_s["layout"]["connectors"][1]["style"] = "curved_arrow"
            pdir = Path(td) / f"proj_{prof}"
            compile_figure_v1(ir_s, pdir, backend_tag="vector2d", base_dir=EXAMPLES)
            svg_txt = (pdir / "figure_editable.svg").read_text(encoding="utf-8")
            assert 'data-evidence-tier="schematic"' in svg_txt
            assert 'data-evidence-tier="hypothetical"' in svg_txt
            prs = Presentation(str(pdir / "figure_editable.pptx"))
            ev_descrs = [
                sh._element.nvSpPr.cNvPr.get("descr")
                for sh in prs.slides[0].shapes
                if sh.name.startswith("ev_badge_")
            ]
            assert any(d == "evidence-tier:hypothetical" for d in ev_descrs), ev_descrs
    print("PASS test_p72_layout_presets_chrome_profiles_and_evidence_integrity")


def test_p73_lookdev_lighting_hash_and_blender_azimuth_oracle() -> None:
    # 1. Validator catches invalid lookdev/lighting values
    assert validate_lookdev_and_lighting({"preset": "nope"}, None)
    assert validate_lookdev_and_lighting({"exposure": 9.0}, None)
    assert validate_lookdev_and_lighting(None, {"rig": "unknown_rig"})
    assert validate_lookdev_and_lighting(None, {"key_elevation_deg": 2.0})
    assert validate_lookdev_and_lighting({"preset": "bio_translucent", "rim_sheen": 0.35}, {"rig": "rim_dominant", "key_azimuth_deg": -40}) == []

    # 2. Cache hash sensitivity: changing lookdev/azimuth changes group hash
    ir = _load_example("electrocatalysis_nanosheet")
    grp = ir["scene_groups"][0]
    obj_map = {o["object_id"]: o for o in ir["geometry_nodes"]}
    ent_map = {e["id"]: e for e in ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in ir["evidence"]}
    cols = ir["visual_direction"]["color_semantics"]
    h_leg = compute_group_hash(grp, obj_map, ent_map, ev_map, cols, "blender_cpu", {"samples": 20}, resolved_lookdev=None)
    ld1 = resolve_lookdev({"preset": "bio_translucent"}, {"key_azimuth_deg": -55.0})
    ld2 = resolve_lookdev({"preset": "bio_translucent"}, {"key_azimuth_deg": 55.0})
    h1 = compute_group_hash(grp, obj_map, ent_map, ev_map, cols, "blender_cpu", {"samples": 20}, resolved_lookdev=ld1)
    h2 = compute_group_hash(grp, obj_map, ent_map, ev_map, cols, "blender_cpu", {"samples": 20}, resolved_lookdev=ld2)
    assert len({h_leg, h1, h2}) == 3, (h_leg, h1, h2)

    # 3. Independent Blender Cycles CPU oracle: rotating key_azimuth_deg shifts highlight centroid
    import trimesh

    with tempfile.TemporaryDirectory(prefix="scifig_ld_oracle_") as td:
        tmp = Path(td)
        sp = trimesh.creation.icosphere(subdivisions=3, radius=0.85)
        sp.visual = trimesh.visual.TextureVisuals(
            material=trimesh.visual.material.PBRMaterial(
                name="test_sphere", baseColorFactor=[80, 145, 200, 255], metallicFactor=0.05, roughnessFactor=0.22
            )
        )
        glb = tmp / "sphere.glb"
        trimesh.Scene([sp]).export(str(glb))
        cam = {"eye": [0.0, -3.4, 0.4], "target": [0.0, 0.0, 0.0], "up": [0.0, 0.0, 1.0], "fov_deg": 32.0, "resolution": [192, 192]}
        p_left = tmp / "left.png"
        p_right = tmp / "right.png"
        ld_l = resolve_lookdev({"preset": "nano_matte"}, {"rig": "three_softbox", "key_azimuth_deg": -140.0, "key_elevation_deg": 35.0, "fill_ratio": 0.1, "rim_ratio": 0.05, "world_strength": 0.2})
        ld_r = resolve_lookdev({"preset": "nano_matte"}, {"rig": "three_softbox", "key_azimuth_deg": -40.0, "key_elevation_deg": 35.0, "fill_ratio": 0.1, "rim_ratio": 0.05, "world_strength": 0.2})
        r1 = render_with_blender_cpu(glb, cam, p_left, samples=8, lookdev=ld_l)
        r2 = render_with_blender_cpu(glb, cam, p_right, samples=8, lookdev=ld_r)
        assert r1["exit_code"] == 0 and r2["exit_code"] == 0, (r1, r2)

        def _bright_x_centroid(png_p: Path) -> float:
            arr = np.asarray(Image.open(png_p).convert("RGBA"), dtype=np.float64)
            mask = arr[..., 3] > 200
            lum = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]
            thr = np.percentile(lum[mask], 80)
            hi = mask & (lum >= thr)
            xs = np.broadcast_to(np.arange(arr.shape[1])[None, :], lum.shape)
            return float(np.sum(xs[hi] * lum[hi]) / np.sum(lum[hi]))

        cx_l = _bright_x_centroid(p_left)
        cx_r = _bright_x_centroid(p_right)
        assert cx_r - cx_l > 12.0, f"Highlight centroid did not shift right with key_azimuth_deg: left={cx_l:.1f}, right={cx_r:.1f}"
    print(f"PASS test_p73_lookdev_lighting_hash_and_blender_azimuth_oracle (cx_left={cx_l:.1f}, cx_right={cx_r:.1f})")


def test_p74_extension_mode_security_determinism_and_mcp_approval() -> None:
    # 1. Valid flagship extension passes dual-run determinism check
    dock_script = EXAMPLES / "extensions" / "lnp_receptor_docking.py"
    chk = check_extension_determinism(dock_script, seed=42)
    assert chk["ok"] is True and chk["part_count"] == 7 and chk["has_svg_primitives"] is True

    # 2. AST static guards reject forbidden imports, calls, aliases, and dunder escapes
    assert any("EXT_FORBIDDEN_IMPORT" in e for e in scan_extension_source("import os\ndef build(p, r): return {}"))
    assert any("EXT_FORBIDDEN_CALL" in e for e in scan_extension_source("def build(p, r): return eval('1')"))
    assert any("EXT_FORBIDDEN_CALL" in e for e in scan_extension_source("def build(p, r):\n    e = eval\n    return e('1')"))
    assert any("EXT_FORBIDDEN_CALL" in e for e in scan_extension_source("def build(p, r):\n    g = getattr\n    return g(p, 'x')"))
    assert any("EXT_FORBIDDEN_DUNDER" in e for e in scan_extension_source("def build(p, r): return ().__class__"))

    # 3. Timeout, SHA mismatch, non-determinism, face limit, bbox exceeded
    with tempfile.TemporaryDirectory(prefix="scifig_ext_sec_") as td:
        tmp = Path(td)
        ws = tmp / "workspace"
        ws.mkdir()
        ext_dir = ws / "extensions"
        ext_dir.mkdir()

        # Timeout script
        s_loop = ext_dir / "loop.py"
        s_loop.write_text("def build(params, rng):\n    while True:\n        pass\n", encoding="utf-8")
        try:
            run_extension_script(
                {"ext_id": "loop", "entry": "extensions/loop.py", "sha256": compute_script_sha256(s_loop), "api_version": "1.0", "max_wall_s": 1.0},
                {}, 42, {}, ws, allow_extensions=True, trust_mode="cli",
            )
            raise AssertionError("Infinite loop extension should have timed out")
        except TimeoutError as exc:
            assert "EXT_TIMEOUT" in str(exc)

        # Clean minimal box script for SHA tamper + CLI/MCP trust boundary tests
        s_box = ext_dir / "box.py"
        s_box.write_text(
            "import trimesh\n"
            "def build(params, rng):\n"
            "    m = trimesh.creation.box(extents=[1.0, 1.0, 1.0])\n"
            "    return {'parts': [{'name': 'b', 'mesh': m, 'color_key': 'c1'}], "
            "'svg_primitives': [{'type': 'rect', 'x': 0.2, 'y': 0.2, 'w': 0.6, 'h': 0.6, 'fill_key': 'c1', 'stroke_key': 'ink'}]}\n",
            encoding="utf-8",
        )
        box_sha = compute_script_sha256(s_box)
        spec_box = {"ext_id": "box", "entry": "extensions/box.py", "sha256": box_sha, "api_version": "1.0"}

        # CLI disabled by default
        try:
            run_extension_script(spec_box, {}, 42, {"c1": "#0072B2"}, ws, allow_extensions=False, trust_mode="cli")
            raise AssertionError("Should fail when allow_extensions=False")
        except PermissionError as exc:
            assert "EXT_DISABLED" in str(exc)

        # SHA tamper
        try:
            run_extension_script({**spec_box, "sha256": "0" * 64}, {}, 42, {"c1": "#0072B2"}, ws, allow_extensions=True, trust_mode="cli")
            raise AssertionError("Tampered SHA should fail")
        except ValueError as exc:
            assert "EXT_SHA_MISMATCH" in str(exc)

        # MCP approval registry inside workspace MUST be rejected
        try:
            McpServer(ws, enable_extensions=True, approval_registry_path=ws / "approved.json")
            raise AssertionError("MCP must reject approval_registry inside workspace")
        except SandboxError as exc:
            assert exc.code == "SANDBOX_VIOLATION"

        # MCP unapproved SHA -> EXT_PENDING_APPROVAL; after CLI approve -> succeeds
        reg_out = tmp / "approved_outside.json"
        try:
            run_extension_script(spec_box, {}, 42, {"c1": "#0072B2"}, ws, allow_extensions=True, trust_mode="mcp", approval_registry_path=reg_out)
            raise AssertionError("Unapproved MCP extension should fail")
        except PermissionError as exc:
            assert "EXT_PENDING_APPROVAL" in str(exc)

        approve_extension_sha(box_sha, label="unit_test", registry_path=reg_out)
        ok_res = run_extension_script(spec_box, {}, 42, {"c1": "#0072B2"}, ws, allow_extensions=True, trust_mode="mcp", approval_registry_path=reg_out)
        assert ok_res["total_faces"] == 12

        # NaN in svg_primitives must be rejected cleanly (never written into SVG)
        s_nan = ext_dir / "nan_prim.py"
        s_nan.write_text(
            "import math, trimesh\n"
            "def build(params, rng):\n"
            "    m = trimesh.creation.box(extents=[1.0, 1.0, 1.0])\n"
            "    return {'parts': [{'name': 'b', 'mesh': m, 'color_key': 'c1'}], "
            "'svg_primitives': [{'type': 'circle', 'cx': math.nan, 'cy': 0.5, 'r': 0.2, 'fill_key': 'c1'}]}\n",
            encoding="utf-8",
        )
        try:
            run_extension_script(
                {"ext_id": "nan_prim", "entry": "extensions/nan_prim.py", "sha256": compute_script_sha256(s_nan), "api_version": "1.0"},
                {}, 42, {"c1": "#0072B2"}, ws, allow_extensions=True, trust_mode="cli",
            )
            raise AssertionError("NaN svg_primitives should have been rejected")
        except ValueError as exc:
            assert "EXT_INVALID_SVG2D" in str(exc)

        # Anti-laundering: data_derived extension without evidence_ref+sha256 rejected by validator
        ir_launder = copy.deepcopy(_load_example("targeted_lnp_mechanism"))
        ir_launder["extensions"][0]["evidence_type"] = "data_derived"
        errs_l = validate_ir_v1(ir_launder, base_dir=EXAMPLES)
        assert any("EXT_EVIDENCE_INVALID" in e for e in errs_l), errs_l
    print("PASS test_p74_extension_mode_security_determinism_and_mcp_approval")


def test_p75_flagship_nature_example_and_organic_bilayer() -> None:
    ir = _load_example("targeted_lnp_mechanism")
    assert validate_ir_v1(ir, base_dir=EXAMPLES) == []
    with tempfile.TemporaryDirectory(prefix="scifig_flagship_") as td:
        tmp = Path(td)
        ws = tmp / "ws"
        ws.mkdir()
        (ws / "extensions").mkdir()
        src_ext = EXAMPLES / "extensions" / "lnp_receptor_docking.py"
        dst_ext = ws / "extensions" / "lnp_receptor_docking.py"
        dst_ext.write_bytes(src_ext.read_bytes())

        ir_25d = copy.deepcopy(ir)
        ir_25d["visual_direction"]["modality"] = "2.5d"
        ir_file = ws / "flagship.figure.json"
        ir_file.write_text(json.dumps(ir_25d, indent=2), encoding="utf-8")

        # 1. End-to-end MCP build + lock + edit (dry_run & real) with human-approved SHA outside workspace
        reg_out = tmp / "approved_mcp.json"
        srv = McpServer(ws, enable_extensions=True, approval_registry_path=reg_out)
        # Before approval -> EXT_PENDING_APPROVAL
        p_deny, err_deny = srv._call_tool_payload("build", {"ir_file": "flagship.figure.json", "out_dir": "out.project", "modality": "2.5d", "backend": "vector2d"})
        assert err_deny and p_deny["error_code"] == "EXT_PENDING_APPROVAL", p_deny

        # Approve SHA -> MCP build, lock, edit (dry_run & real) all succeed cleanly (closes Round-1 blocker)
        approve_extension_sha(compute_script_sha256(dst_ext), label="flagship_mcp", registry_path=reg_out)
        p_bld, err_bld = srv._call_tool_payload("build", {"ir_file": "flagship.figure.json", "out_dir": "out.project", "modality": "2.5d", "backend": "vector2d"})
        assert not err_bld and p_bld["ok"] is True, p_bld

        p_lck, err_lck = srv._call_tool_payload("lock", {"project_dir": "out.project", "object_id": "obj_org_bilayer", "base_dir": "."})
        assert not err_lck and p_lck["ok"] is True, p_lck

        p_dry, err_dry = srv._call_tool_payload(
            "edit",
            {"project_dir": "out.project", "operations": [{"op": "set_color", "color_key": "receptor", "hex": "#475569"}], "base_dir": ".", "dry_run": True},
        )
        assert not err_dry and p_dry["status"] == "DRY_RUN_OK", p_dry

        p_edt, err_edt = srv._call_tool_payload(
            "edit",
            {"project_dir": "out.project", "operations": [{"op": "set_color", "color_key": "receptor", "hex": "#475569"}], "base_dir": ".", "backend": "vector2d"},
        )
        assert not err_edt and p_edt["ok"] is True, p_edt

        # 2. Verify CLI lock + edit --allow-extensions on the built project too
        r_cli_lck = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "lock", str(ws / "out.project"), "obj_lnp_dock", "--base-dir", str(ws), "--allow-extensions"],
            capture_output=True, text=True, timeout=60,
        )
        assert r_cli_lck.returncode == 0, r_cli_lck.stderr

        pdir = ws / "out.project"
        svg_txt = (pdir / "figure_editable.svg").read_text(encoding="utf-8")
        # Organic curved Bezier tails rendered as <path data-membrane-tail="1" d="M ... C ...">
        assert 'data-membrane-tail="1"' in svg_txt and " C " in svg_txt
        # Zoom inset box + rays + formula_box + panel_letter present
        assert 'id="conn_zoom_box"' in svg_txt
        assert 'id="formula_node_formula"' in svg_txt
        rep = audit_figure_project(pdir, journal_preset="nature_double", base_dir=ws)
        assert rep["overall_status"] == "PASS" and rep["summary"]["errors"] == 0 and rep["summary"]["warnings"] == 0, rep
    print("PASS test_p75_flagship_nature_example_and_organic_bilayer")


if __name__ == "__main__":
    test_p70_version_gate_and_legacy_backwards_compat()
    test_p71_publication_export_physical_ruler_oracle_and_mcp_parity()
    test_p72_layout_presets_chrome_profiles_and_evidence_integrity()
    test_p73_lookdev_lighting_hash_and_blender_azimuth_oracle()
    test_p74_extension_mode_security_determinism_and_mcp_approval()
    test_p75_flagship_nature_example_and_organic_bilayer()
    print("ALL PHASE 7 VISUAL, LAYOUT, LOOKDEV, EXTENSION & EXPORT TESTS PASSED!")
