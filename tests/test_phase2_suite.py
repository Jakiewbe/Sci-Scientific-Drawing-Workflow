"""Phase 2 comprehensive verification suite:
Covers CVD color audit, WCAG 2.2 AA 4.5:1 contrast, linearized luminance, pre/post-IDAT PNG chunk audit,
asset path confinement, effective-IR override auditing, live anchor/Oracle staleness checks,
official Nature/ACS journal presets + effective PPI + non-empty SVG + rendered font floor,
transparent RGBA & Protanopia reference analyzer, CLI --out overwrite protection, and clone-safe fixtures.
"""
from __future__ import annotations

import copy
import json
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

import numpy as np
from PIL import Image
from PIL.PngImagePlugin import PngInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.design.reference_analyzer import analyze_reference_image
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.color_audit import audit_color_semantics, delta_e_lab, simulate_cvd_hex, wcag_contrast_ratio
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.publication_audit import audit_publication_compliance
from sci_fig.validation.render_audit import audit_single_render_png

EXAMPLE_IR = ROOT / "examples" / "fe3o4_lif_multiscale.figure.json"
P3_DIR = ROOT / "examples" / "out_multiscale_3d.project"
P2_DIR = ROOT / "examples" / "out_multiscale_2d.project"


def _make_clean_dummy_render(res: int = 512):
    def _fn(group, obj_map, entity_map, evidence_map, colors, out_png: Path):
        out_png.parent.mkdir(parents=True, exist_ok=True)
        arr = np.zeros((res, res, 4), dtype=np.uint8)
        m = res // 4
        arr[m : res - m, m : res - m, :] = [128, 128, 128, 255]
        Image.fromarray(arr, "RGBA").save(out_png, pnginfo=PngInfo())
        return {
            "mesh": {"members_count": len(group["member_object_ids"]), "vertices": 100, "faces": 50},
            "render": {"engine": "dummy", "exit_code": 0},
        }

    return _fn


def _append_post_idat_text_chunk(png_path: Path, key: str, value: str) -> None:
    """Insert a valid PNG tEXt chunk strictly AFTER IDAT and BEFORE IEND."""
    raw = png_path.read_bytes()
    iend_pos = raw.rfind(b"IEND") - 4
    assert iend_pos > 8
    data = key.encode("latin-1") + b"\x00" + value.encode("latin-1")
    chunk = struct.pack(">I", len(data)) + b"tEXt" + data + struct.pack(">I", zlib.crc32(b"tEXt" + data) & 0xFFFFFFFF)
    png_path.write_bytes(raw[:iend_pos] + chunk + raw[iend_pos:])


def test_cvd_unconditional_and_wcag_22_aa_audit() -> None:
    # 1. Iso-luminant red/green collapses under Deuteranopia
    red_hex, green_hex = "#B83010", "#5A7D18"
    de_norm = delta_e_lab(red_hex, green_hex)
    de_deut = delta_e_lab(simulate_cvd_hex(red_hex, "deuteranopia"), simulate_cvd_hex(green_hex, "deuteranopia"))
    assert de_norm > 60.0 and de_deut < 9.5

    # 2. Blocker #5 counterexample: #83DDB8 vs #9DD5BA (de_norm=12.01, de_deut=1.67, de_prot=4.49) MUST NOT slip past!
    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    ir_gap = copy.deepcopy(ir)
    ir_gap["visual_direction"]["color_semantics"] = {"a": "#83DDB8", "b": "#9DD5BA"}
    ir_gap["layout"]["annotations"] = []
    gap_issues, _ = audit_color_semantics(ir_gap)
    gap_codes = {i["code"] for i in gap_issues}
    assert "CVD_DEUTERANOPIA_COLLISION" in gap_codes and "CVD_PROTANOPIA_COLLISION" in gap_codes, (
        f"Unconditional CVD check missed #83DDB8/#9DD5BA: {gap_issues}"
    )

    # 3. Blocker #7: 7pt bold callouts follow W3C WCAG 2.2 AA (>= 4.5:1), so #C95B3C (4.16:1) MUST emit warning!
    ex_issues, _ = audit_color_semantics(ir)
    low_targets = {i["target_id"] for i in ex_issues if i["code"] == "CALLOUT_CONTRAST_LOW"}
    assert {"ann_core", "ann_iface_core", "ann_ion"}.issubset(low_targets), f"Expected 4.5:1 AA warnings, got {low_targets}"

    # 4. Near-duplicate + illegible callout (< 2.0) + invalid hex handled gracefully without crashing
    bad_ir = copy.deepcopy(ir)
    bad_ir["visual_direction"]["color_semantics"]["dup_a"] = "#5A7D18"
    bad_ir["visual_direction"]["color_semantics"]["dup_b"] = "#5C7E19"
    bad_ir["visual_direction"]["color_semantics"]["li_ion"] = "#F5EC99"
    bad_ir["visual_direction"]["color_semantics"]["broken"] = "not-a-hex"
    issues, _ = audit_color_semantics(bad_ir)
    codes = {i["code"] for i in issues}
    assert {"COLOR_NEAR_DUPLICATE", "CALLOUT_CONTRAST_FAIL", "INVALID_HEX_COLOR"}.issubset(codes)

    assert abs(wcag_contrast_ratio("#000000", "#FFFFFF") - 21.0) < 0.01
    assert abs(wcag_contrast_ratio("#FFFFFF", "#FFFFFF") - 1.0) < 0.01
    print("PASS test_cvd_unconditional_and_wcag_22_aa_audit")


def test_render_pixel_audit_linear_luminance_and_post_idat_chunks() -> None:
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)

        # 1. Blocker #8: Clean centered #808080 gray square -> linear relative luminance MUST be ~0.21586 (NOT 0.502!)
        clean = np.zeros((128, 128, 4), dtype=np.uint8)
        clean[32:96, 32:96, :] = [128, 128, 128, 255]
        p_clean = tdir / "clean_gray.png"
        Image.fromarray(clean, "RGBA").save(p_clean, pnginfo=PngInfo())
        issues, stats = audit_single_render_png(p_clean, "grp_clean")
        assert issues == [], f"Clean PNG unexpectedly flagged: {issues}"
        assert abs(stats["mean_relative_luminance"] - 0.21586) < 0.001, (
            f"Expected linear relative luminance ~0.21586 for #808080, got {stats['mean_relative_luminance']}"
        )

        # 2. Blocker #9: Post-IDAT tEXt chunk leak MUST be caught!
        p_post = tdir / "post_idat_leak.png"
        Image.fromarray(clean, "RGBA").save(p_post, pnginfo=PngInfo())
        _append_post_idat_text_chunk(p_post, "File", r"D:\secret\post_idat.blend")
        post_issues, _ = audit_single_render_png(p_post, "grp_post")
        assert any(i["code"] == "PNG_METADATA_LEAK" for i in post_issues), (
            f"Post-IDAT PNG tEXt chunk was NOT caught: {post_issues}"
        )

        # 3. Border-clipped, overexposed, opaque background, and corrupt PNG
        clipped = np.zeros((128, 128, 4), dtype=np.uint8)
        clipped[0:80, 30:98, :] = [120, 90, 80, 255]
        p_clip = tdir / "clipped.png"
        Image.fromarray(clipped, "RGBA").save(p_clip, pnginfo=PngInfo())
        assert any(i["code"] == "RENDER_BORDER_CLIPPED" for i in audit_single_render_png(p_clip, "grp_clip")[0])

        over = np.zeros((128, 128, 4), dtype=np.uint8)
        over[24:104, 24:104, :] = [255, 255, 255, 255]
        p_over = tdir / "over.png"
        Image.fromarray(over, "RGBA").save(p_over, pnginfo=PngInfo())
        assert any(i["code"] == "RENDER_OVEREXPOSED" for i in audit_single_render_png(p_over, "grp_over")[0])

        opaque = np.full((128, 128, 4), [240, 240, 240, 255], dtype=np.uint8)
        p_opq = tdir / "opaque.png"
        Image.fromarray(opaque, "RGBA").save(p_opq, pnginfo=PngInfo())
        assert any(i["code"] == "OPAQUE_BACKGROUND" for i in audit_single_render_png(p_opq, "grp_opq")[0])

        p_corrupt = tdir / "corrupt.png"
        p_corrupt.write_bytes(b"not a valid png file")
        assert any(i["code"] == "RENDER_PNG_CORRUPT" for i in audit_single_render_png(p_corrupt, "grp_bad")[0])

    print("PASS test_render_pixel_audit_linear_luminance_and_post_idat_chunks")


def test_publication_presets_effective_ppi_and_deliverable_checks() -> None:
    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "proj"
        compile_figure_v1(ir, pdir, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        saved_ir = json.loads((pdir / "figure_ir.json").read_text(encoding="utf-8"))

        # Blocker #10: Official Nature max height = 170 mm & ACS = 84.67 / 177.8 x 232.83 mm
        ir_nat_tall = copy.deepcopy(saved_ir)
        ir_nat_tall["meta"]["canvas_mm"] = {"width": 180.0, "height": 200.0}
        assert any(i["code"] == "JOURNAL_HEIGHT_EXCEEDED" for i in audit_publication_compliance(ir_nat_tall, pdir, "nature_double")[0])

        ir_acs_ok = copy.deepcopy(saved_ir)
        ir_acs_ok["meta"]["canvas_mm"] = {"width": 84.0, "height": 120.0}
        assert not any(
            i["code"] in ("JOURNAL_WIDTH_EXCEEDED", "JOURNAL_HEIGHT_EXCEEDED")
            for i in audit_publication_compliance(ir_acs_ok, pdir, "acs_single")[0]
        )

        ir_acs_tall = copy.deepcopy(saved_ir)
        ir_acs_tall["meta"]["canvas_mm"] = {"width": 175.0, "height": 235.0}
        assert any(i["code"] == "JOURNAL_HEIGHT_EXCEEDED" for i in audit_publication_compliance(ir_acs_tall, pdir, "acs_double")[0])

        # Blocker #11a: Effective raster PPI check (128 px in 30 mm panel = 108.37 ppi < 300 ppi -> ERROR!)
        low_res_dir = Path(td) / "low_res"
        compile_figure_v1(ir, low_res_dir, render_group_fn=_make_clean_dummy_render(128), backend_tag="dummy", base_dir=ROOT)
        rep_low = audit_figure_project(low_res_dir, journal_preset="custom", base_dir=ROOT)
        assert any(i["code"] == "EFFECTIVE_PPI_BELOW_FLOOR" for i in rep_low["issues"]), (
            f"Expected EFFECTIVE_PPI_BELOW_FLOOR on 128px asset, got {rep_low['issues']}"
        )
        assert rep_low["metrics"]["publication"]["min_effective_ppi"] < 120.0

        # Blocker #11b: Blank <svg/> MUST fail SVG_STRUCTURE_INCOMPLETE (svg_valid == False)
        blank_dir = Path(td) / "blank_svg"
        compile_figure_v1(ir, blank_dir, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        (blank_dir / "figure_editable.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
        pub_blank, m_blank = audit_publication_compliance(saved_ir, blank_dir, "custom")
        assert m_blank["svg_valid"] is False and any(i["code"] == "SVG_STRUCTURE_INCOMPLETE" for i in pub_blank)

        # Blocker #11c: Rendered font below journal floor (1.41 mm = 4.0 pt < 6.0 pt) MUST fail FONT_SIZE_BELOW_JOURNAL_FLOOR!
        tiny_dir = Path(td) / "tiny_font"
        compile_figure_v1(ir, tiny_dir, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        svg_p = tiny_dir / "figure_editable.svg"
        svg_txt = svg_p.read_text(encoding="utf-8")
        assert 'font-size="2.47"' in svg_txt
        svg_p.write_text(svg_txt.replace('font-size="2.47"', 'font-size="1.41"', 1), encoding="utf-8")
        pub_tiny, _ = audit_publication_compliance(saved_ir, tiny_dir, "custom")
        assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in pub_tiny)

    print("PASS test_publication_presets_effective_ppi_and_deliverable_checks")


def test_security_effective_ir_staleness_and_cli_overwrite_guards() -> None:
    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "proj"
        compile_figure_v1(ir, pdir, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)

        # Clean baseline clone-safe project MUST have 0 errors!
        rep_clean = audit_figure_project(pdir, journal_preset="custom", base_dir=ROOT)
        assert rep_clean["summary"]["errors"] == 0, f"Clean compiled project failed audit: {rep_clean['issues']}"

        # Blocker #1: Path traversal via png_rel_path MUST be blocked with ASSET_PATH_OUT_OF_BOUNDS!
        p_trav = Path(td) / "trav"
        compile_figure_v1(ir, p_trav, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        ir_trav = json.loads((p_trav / "figure_ir.json").read_text(encoding="utf-8"))
        ir_trav["edit_state"]["render_cache"]["grp_step1"]["png_rel_path"] = "../proj/figure_editable.svg"
        (p_trav / "figure_ir.json").write_text(json.dumps(ir_trav), encoding="utf-8")
        rep_trav = audit_figure_project(p_trav, journal_preset="custom", base_dir=ROOT)
        assert any(i["code"] == "ASSET_PATH_OUT_OF_BOUNDS" for i in rep_trav["issues"])

        # Blocker #3: user_overrides MUST be applied before L1/L2/L4 audit!
        p_ov = Path(td) / "overrides"
        compile_figure_v1(ir, p_ov, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        ir_ov = json.loads((p_ov / "figure_ir.json").read_text(encoding="utf-8"))
        ir_ov["edit_state"]["user_overrides"] = {
            "ann_ion": {"semantic_color_key": "electrolyte"},  # contrast 1.58 < 2.0 -> CALLOUT_CONTRAST_FAIL!
            "node_step1": {"x_mm": 500.0},                     # out of canvas -> NODE_OUT_OF_CANVAS!
            "node_step3": {"label": "Experimentally verified"}, # hypothetical overclaim -> OVERCLAIM!
        }
        (p_ov / "figure_ir.json").write_text(json.dumps(ir_ov), encoding="utf-8")
        rep_ov = audit_figure_project(p_ov, journal_preset="custom", base_dir=ROOT)
        ov_codes = {i["code"] for i in rep_ov["issues"]}
        assert {"CALLOUT_CONTRAST_FAIL", "NODE_OUT_OF_CANVAS", "OVERCLAIM"}.issubset(ov_codes), (
            f"Effective-IR override audit missed violations: {ov_codes}"
        )
        assert not (p_ov / ".locks.json").exists(), "Read-only audit must NEVER write .locks.json!"

        # Blocker #4: Mutating anchor local_3d without recompiling MUST raise ANCHOR_PROJECTION_STALE!
        p_stale = Path(td) / "stale"
        compile_figure_v1(ir, p_stale, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        ir_st = json.loads((p_stale / "figure_ir.json").read_text(encoding="utf-8"))
        ir_st["anchors"][0]["local_3d"] = [0.0, 0.0, 0.0]
        (p_stale / "figure_ir.json").write_text(json.dumps(ir_st), encoding="utf-8")
        rep_st = audit_figure_project(p_stale, journal_preset="custom", base_dir=ROOT)
        assert any(i["code"] == "ANCHOR_PROJECTION_STALE" and i["target_id"] == "anc_core_exposed" for i in rep_st["issues"])

        # Blocker #2: CLI --out MUST reject overwriting protected project deliverables or input reference image!
        orig_ir_bytes = (pdir / "figure_ir.json").read_bytes()
        r_ovw = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "audit", str(pdir), "--out", str(pdir / "figure_ir.json"), "--base-dir", str(ROOT)],
            capture_output=True,
            text=True,
        )
        assert r_ovw.returncode == 2 and (pdir / "figure_ir.json").read_bytes() == orig_ir_bytes

        ref_img = Path(td) / "ref.png"
        Image.new("RGB", (64, 64), (255, 255, 255)).save(ref_img)
        orig_img_bytes = ref_img.read_bytes()
        r_ref_ovw = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "analyze-ref", str(ref_img), "--out", str(ref_img)],
            capture_output=True,
            text=True,
        )
        assert r_ref_ovw.returncode == 2 and ref_img.read_bytes() == orig_img_bytes

        # Graceful structured FAIL on malformed schema (no uncaught exception)
        p_broken = Path(td) / "broken"
        p_broken.mkdir()
        (p_broken / "figure_ir.json").write_text('{"meta": {}}', encoding="utf-8")
        rep_broken = audit_figure_project(p_broken, journal_preset="custom", base_dir=ROOT)
        assert rep_broken["overall_status"] == "FAIL" and rep_broken["summary"]["errors"] >= 1

    print("PASS test_security_effective_ir_staleness_and_cli_overwrite_guards")


def test_reference_analyzer_transparency_protanopia_and_live_projects() -> None:
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)

        # Blocker #6: Transparent RGBA images differing ONLY in hidden RGB under alpha=0 MUST yield identical results!
        a1 = np.zeros((100, 100, 4), dtype=np.uint8)
        a1[:, :, :3] = [0, 0, 0]       # hidden black under transparent pixels
        a1[20:80, 20:80, :] = [20, 20, 20, 255]
        a2 = np.zeros((100, 100, 4), dtype=np.uint8)
        a2[:, :, :3] = [255, 0, 255]   # hidden magenta under transparent pixels!
        a2[20:80, 20:80, :] = [20, 20, 20, 255]
        p1, p2 = tdir / "t1.png", tdir / "t2.png"
        Image.fromarray(a1, "RGBA").save(p1)
        Image.fromarray(a2, "RGBA").save(p2)
        b1, b2 = analyze_reference_image(p1), analyze_reference_image(p2)
        assert b1["background"] == b2["background"] and b1["dominant_palette"] == b2["dominant_palette"], (
            f"Transparent pixels leaked hidden RGB: b1={b1['background']} vs b2={b2['background']}"
        )
        assert abs(b1["background"]["whitespace_ratio"] - 0.64) < 0.03

        # Blocker #5b: Protanopia trap (#F9037C vs #705D79 -> deut=31.1, prot=1.47) MUST return cvd_safe_recommended=False!
        prot_arr = np.full((120, 200, 3), 255, dtype=np.uint8)
        prot_arr[20:100, 20:90, :] = [0xF9, 0x03, 0x7C]
        prot_arr[20:100, 110:180, :] = [0x70, 0x5D, 0x79]
        p_prot = tdir / "prot_trap.png"
        Image.fromarray(prot_arr, "RGB").save(p_prot)
        bp = analyze_reference_image(p_prot, max_colors=2)
        assert bp["palette_cvd_check"]["cvd_safe_recommended"] is False, f"Protanopia trap falsely marked safe: {bp}"
        assert bp["palette_cvd_check"]["min_protanopia_delta_e"] < 5.0

        # Empty/blank reference image (<2 colors) -> cvd_safe_recommended is None (never misleading True)
        p_blank = tdir / "blank.png"
        Image.new("RGB", (64, 64), (255, 255, 255)).save(p_blank)
        assert analyze_reference_image(p_blank)["palette_cvd_check"]["cvd_safe_recommended"] is None

    # Real 2D & 3D example projects (skip 3D raster check only on fresh clones without built assets/)
    r2 = subprocess.run(
        [sys.executable, "-m", "sci_fig.cli", "audit", str(P2_DIR), "--journal", "custom", "--base-dir", str(ROOT)],
        capture_output=True,
        text=True,
    )
    assert r2.returncode == 0, f"2D example CLI audit failed: {r2.stdout}\n{r2.stderr}"

    if (P3_DIR / "assets").exists() and list((P3_DIR / "assets").glob("*.png")):
        r3 = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "audit", str(P3_DIR), "--journal", "custom", "--base-dir", str(ROOT)],
            capture_output=True,
            text=True,
        )
        assert r3.returncode == 0, f"3D example CLI audit failed: {r3.stdout}\n{r3.stderr}"
        rep3 = json.loads(r3.stdout)
        assert rep3["summary"]["errors"] == 0
        assert rep3["metrics"]["render"]["oracle_anchors_verified"] == 4
        assert rep3["metrics"]["render"]["max_oracle_error"] == 0.0
        assert rep3["metrics"]["publication"]["min_effective_ppi"] >= 300.0

    # Verify Phase 1 Round 3 note cleanups (geometry-node hypothetical triggers meta.title scan + CLI exit 2)
    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    ir_geo_hypo = copy.deepcopy(ir)
    for ent in ir_geo_hypo["scientific_entities"]:
        if ent["evidence_type"] == "hypothetical":
            ent["evidence_type"] = "schematic"
            ent["evidence_ref"] = "ev_synth"
    for rel in ir_geo_hypo["scientific_relations"]:
        if rel["evidence_type"] == "hypothetical":
            rel["evidence_type"] = "schematic"
    for n in ir_geo_hypo["geometry_nodes"]:
        n["evidence_type"] = "schematic" if n["evidence_type"] == "hypothetical" else n["evidence_type"]
    ir_geo_hypo["geometry_nodes"][0]["evidence_type"] = "hypothetical"
    ir_geo_hypo["meta"]["title"] = "Directly verified synthesis mechanism"
    assert any("OVERCLAIM" in e and "meta.title" in e for e in validate_ir_v1(ir_geo_hypo, base_dir=ROOT))

    with tempfile.TemporaryDirectory() as td:
        ir_2d_path = Path(td) / "vec2d.figure.json"
        ir_2d = copy.deepcopy(ir)
        ir_2d["visual_direction"]["modality"] = "vector_2d"
        ir_2d_path.write_text(json.dumps(ir_2d), encoding="utf-8")
        r = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "build", str(ir_2d_path), "--out-dir", str(Path(td) / "out"), "--backend", "blender"],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 2 and "conflicts" in r.stderr

    print("PASS test_reference_analyzer_transparency_protanopia_and_live_projects")


if __name__ == "__main__":
    test_cvd_unconditional_and_wcag_22_aa_audit()
    test_render_pixel_audit_linear_luminance_and_post_idat_chunks()
    test_publication_presets_effective_ppi_and_deliverable_checks()
    test_security_effective_ir_staleness_and_cli_overwrite_guards()
    test_reference_analyzer_transparency_protanopia_and_live_projects()
    print("ALL PHASE 2 VISUAL, CVD, RENDER, PUBLICATION & REFERENCE TESTS PASSED!")
