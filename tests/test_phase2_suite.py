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

    # 3. Blocker #7: 7pt bold callouts follow W3C WCAG 2.2 AA (>= 4.5:1). The shipped example now separates
    #    object colour (unchanged) from darker annotation text_color, so it must be clean; stripping text_color
    #    must re-expose #C95B3C (4.16:1) and #E6A817 (2.10:1) warnings.
    ex_issues, _ = audit_color_semantics(ir)
    assert not [i for i in ex_issues if i["code"].startswith("CALLOUT_CONTRAST")], ex_issues
    ir_no_text = copy.deepcopy(ir)
    for ann in ir_no_text["layout"]["annotations"]:
        ann.pop("text_color", None)
    low_issues, _ = audit_color_semantics(ir_no_text)
    low_targets = {i["target_id"] for i in low_issues if i["code"] == "CALLOUT_CONTRAST_LOW"}
    assert {"ann_core", "ann_iface_core", "ann_ion"}.issubset(low_targets), f"Expected 4.5:1 AA warnings, got {low_targets}"

    # 4. Near-duplicate + illegible callout (< 2.0) + invalid hex handled gracefully without crashing
    bad_ir = copy.deepcopy(ir_no_text)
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
            # Override both the semantic key and the explicit text_color: contrast 1.58 < 2.0 -> CALLOUT_CONTRAST_FAIL!
            "ann_ion": {"semantic_color_key": "electrolyte", "text_color": "#A8D5E5"},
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


def test_round2_codex_blockers() -> None:
    """Explicit red->green regression guards for all 8 Round 2 Codex gpt-6.3-astra blockers."""
    from unittest.mock import patch
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.util import Mm, Pt
    from sci_fig.validation.render_audit import resolve_project_asset_png

    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        pdir = tdir / "proj"
        compile_figure_v1(ir, pdir, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        saved_ir = json.loads((pdir / "figure_ir.json").read_text(encoding="utf-8"))

        # 1. Blocker #1: Symlink/junction assets/ pointing outside project_dir MUST be rejected!
        orig_resolve = Path.resolve
        ext_dir = (tdir / "external_dir").resolve()
        ext_dir.mkdir(exist_ok=True)
        assets_p = pdir / "assets"

        def _fake_resolve(self, strict=False):
            if self == assets_p:
                return ext_dir
            if self == assets_p / "test.png":
                return ext_dir / "test.png"
            return orig_resolve(self, strict=strict)

        with patch.object(Path, "resolve", _fake_resolve):
            assert resolve_project_asset_png(pdir, "assets/test.png") is None, (
                "assets/ junction resolving outside project_dir MUST be rejected!"
            )

        # 2. Blocker #2: Input file named `ref.png.tmp` with `--out ref.png` MUST NOT clobber `ref.png.tmp`!
        in_tmp_img = tdir / "ref.png.tmp"
        out_json = tdir / "ref.png"
        Image.new("RGB", (64, 64), (240, 240, 240)).save(in_tmp_img, format="PNG")
        orig_bytes = in_tmp_img.read_bytes()
        r_tmp = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "analyze-ref", str(in_tmp_img), "--out", str(out_json)],
            capture_output=True,
            text=True,
        )
        assert r_tmp.returncode == 0, f"analyze-ref failed: {r_tmp.stderr}"
        assert in_tmp_img.exists() and in_tmp_img.read_bytes() == orig_bytes, "Input ref.png.tmp was clobbered!"
        assert json.loads(out_json.read_text(encoding="utf-8"))["source_name"] == "ref.png.tmp"

        # 3. Blocker #3: Malformed root `[]`, override `x_mm=null`, behind-camera anchor, `probe_world_coords=[]`
        # (a) Root JSON is `[]`
        p_arr = tdir / "root_list"
        p_arr.mkdir()
        (p_arr / "figure_ir.json").write_text("[]", encoding="utf-8")
        rep_arr = audit_figure_project(p_arr, "custom", base_dir=ROOT)
        assert rep_arr["overall_status"] == "FAIL" and any(i["code"] == "SCHEMA" for i in rep_arr["issues"])

        # (b) Override `node_step1.x_mm = null`
        p_null = tdir / "null_override"
        compile_figure_v1(ir, p_null, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        ir_null = json.loads((p_null / "figure_ir.json").read_text(encoding="utf-8"))
        ir_null["edit_state"]["user_overrides"] = {"node_step1": {"x_mm": None}}
        (p_null / "figure_ir.json").write_text(json.dumps(ir_null), encoding="utf-8")
        rep_null = audit_figure_project(p_null, "custom", base_dir=ROOT)
        assert rep_null["overall_status"] == "FAIL" and any(i["code"] == "SCHEMA" for i in rep_null["issues"])

        # (c) Anchor behind camera -> structured ANCHOR_PROJECTION_ERROR (no uncaught ValueError)
        p_beh = tdir / "behind_cam"
        compile_figure_v1(ir, p_beh, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        ir_beh = json.loads((p_beh / "figure_ir.json").read_text(encoding="utf-8"))
        ir_beh["anchors"][0]["local_3d"] = [10.0, -10.0, 10.0]  # behind eye [2.5, -2.5, 1.5]
        (p_beh / "figure_ir.json").write_text(json.dumps(ir_beh), encoding="utf-8")
        rep_beh = audit_figure_project(p_beh, "custom", base_dir=ROOT)
        assert any(i["code"] == "ANCHOR_PROJECTION_ERROR" for i in rep_beh["issues"])

        # (d) Malformed `probe_world_coords[aid] = []` -> structured ORACLE_PROJECTION_UNVERIFIABLE (no IndexError)
        p_pw = tdir / "bad_probe_w"
        compile_figure_v1(ir, p_pw, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        ir_pw = json.loads((p_pw / "figure_ir.json").read_text(encoding="utf-8"))
        ir_pw["edit_state"]["render_cache"]["grp_step2"]["render_meta"] = {
            "probe_uvs": {"anc_core_exposed": list(ir_pw["anchors"][0]["projected_uv"])},
            "probe_world_coords": {"anc_core_exposed": []},
        }
        (p_pw / "figure_ir.json").write_text(json.dumps(ir_pw), encoding="utf-8")
        rep_pw = audit_figure_project(p_pw, "custom", base_dir=ROOT)
        assert any(i["code"] == "ORACLE_PROJECTION_UNVERIFIABLE" for i in rep_pw["issues"])
        assert rep_pw["metrics"]["render"]["oracle_anchors_verified"] == 0

        # 4. Blocker #4: Missing `probe_world_coords` MUST NOT count as verified, and exact 0.002 float diff MUST fail!
        p_missw = tdir / "missing_probe_w"
        compile_figure_v1(ir, p_missw, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        ir_mw = json.loads((p_missw / "figure_ir.json").read_text(encoding="utf-8"))
        ir_mw["edit_state"]["render_cache"]["grp_step2"]["render_meta"] = {
            "probe_uvs": {"anc_core_exposed": list(ir_mw["anchors"][0]["projected_uv"])},
        }
        # Exact 0.002 float subtraction edge case (0.27223 -> 0.27423 gives 0.0019999999999999463)
        ion_anc = next(a for a in ir_mw["anchors"] if a["anchor_id"] == "anc_iface_ion")
        ion_anc["projected_uv"][1] = round(ion_anc["projected_uv"][1] + 0.002, 5)
        (p_missw / "figure_ir.json").write_text(json.dumps(ir_mw), encoding="utf-8")
        rep_mw = audit_figure_project(p_missw, "custom", base_dir=ROOT)
        mw_codes = {i["code"] for i in rep_mw["issues"]}
        assert "ORACLE_PROJECTION_UNVERIFIABLE" in mw_codes
        assert "ANCHOR_PROJECTION_STALE" in mw_codes
        assert rep_mw["metrics"]["render"]["oracle_anchors_verified"] == 0

        # 5. Blocker #5: Corrupt PNGs (missing IEND, truncated IEND CRC, bad IDAT CRC) MUST ALL fail RENDER_PNG_CORRUPT!
        arr = np.zeros((64, 64, 4), dtype=np.uint8)
        arr[16:48, 16:48, :] = [120, 120, 120, 255]
        p_base = tdir / "base.png"
        Image.fromarray(arr, "RGBA").save(p_base, pnginfo=PngInfo())
        raw_ok = p_base.read_bytes()
        iend_pos = raw_ok.rfind(b"IEND") - 4

        p_no_iend = tdir / "no_iend.png"
        p_no_iend.write_bytes(raw_ok[:iend_pos])
        assert any(i["code"] == "RENDER_PNG_CORRUPT" for i in audit_single_render_png(p_no_iend, "g")[0])

        p_trunc_crc = tdir / "trunc_crc.png"
        p_trunc_crc.write_bytes(raw_ok[:-2])
        assert any(i["code"] == "RENDER_PNG_CORRUPT" for i in audit_single_render_png(p_trunc_crc, "g")[0])

        idat_pos = raw_ok.find(b"IDAT")
        idat_len = struct.unpack(">I", raw_ok[idat_pos - 4 : idat_pos])[0]
        crc_offset = idat_pos + 4 + idat_len
        bad_idat = bytearray(raw_ok)
        bad_idat[crc_offset] ^= 0xFF
        p_bad_crc = tdir / "bad_idat_crc.png"
        p_bad_crc.write_bytes(bytes(bad_idat))
        assert any(i["code"] == "RENDER_PNG_CORRUPT" for i in audit_single_render_png(p_bad_crc, "g")[0])

        # 6. Blocker #6: Stretching PPTX 512px picture to 60 mm (216.75 ppi) caught DIRECTLY without render_metrics!
        p_ppi = tdir / "pptx_ppi"
        compile_figure_v1(ir, p_ppi, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        prs = Presentation(str(p_ppi / "figure_editable.pptx"))
        pic = next(sh for sh in prs.slides[0].shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE)
        pic.width = Mm(60.0)
        pic.height = Mm(60.0)
        prs.save(str(p_ppi / "figure_editable.pptx"))
        pub_ppi, m_ppi = audit_publication_compliance(saved_ir, p_ppi, "custom")  # NO render_metrics passed!
        assert any(i["code"] == "EFFECTIVE_PPI_BELOW_FLOOR" for i in pub_ppi), f"Missed stretched PPTX PPI: {pub_ppi}"
        assert 210.0 < m_ppi["min_effective_ppi"] < 225.0

        # 7. Blocker #7: SVG normal tspan 0.50 mm, SVG halved physical size, and PPTX inherited para.font.size=3pt!
        # (a) SVG normal tspan font-size="0.50"
        p_tsp = tdir / "svg_tspan"
        compile_figure_v1(ir, p_tsp, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        sp = p_tsp / "figure_editable.svg"
        sp.write_text(sp.read_text(encoding="utf-8").replace("<tspan>", '<tspan font-size="0.50">', 1), encoding="utf-8")
        assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in audit_publication_compliance(saved_ir, p_tsp, "custom")[0])

        # (b) SVG physical dimensions halved (width="98.0mm" height="49.0mm" with viewBox="0 0 196.0 98.0") -> 7pt renders at 3.5pt!
        p_scl = tdir / "svg_scaled"
        compile_figure_v1(ir, p_scl, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        sp2 = p_scl / "figure_editable.svg"
        sp2.write_text(
            sp2.read_text(encoding="utf-8").replace('width="196.0mm"', 'width="98.0mm"').replace('height="98.0mm"', 'height="49.0mm"'),
            encoding="utf-8",
        )
        assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in audit_publication_compliance(saved_ir, p_scl, "custom")[0])

        # (c) PPTX inherited paragraph font size = 3 pt (run.font.size is None)
        p_inh = tdir / "pptx_inh"
        compile_figure_v1(ir, p_inh, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        prs_i = Presentation(str(p_inh / "figure_editable.pptx"))
        tb = prs_i.slides[0].shapes.add_textbox(Mm(5), Mm(5), Mm(20), Mm(5))
        tb.text_frame.paragraphs[0].font.size = Pt(3.0)
        run_i = tb.text_frame.paragraphs[0].add_run()
        run_i.text = "tiny inherited"
        prs_i.save(str(p_inh / "figure_editable.pptx"))
        assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in audit_publication_compliance(saved_ir, p_inh, "custom")[0])

        # 8. Blocker #8: Skeleton SVG with 4 empty layer IDs + empty <text/> MUST fail SVG_STRUCTURE_INCOMPLETE!
        p_skel = tdir / "svg_skel"
        compile_figure_v1(ir, p_skel, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        (p_skel / "figure_editable.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="196mm" height="98mm" viewBox="0 0 196 98">'
            '<g id="layer_panels"/><g id="layer_3d_or_2d_assets"/><g id="layer_badges"/>'
            '<g id="layer_labels"><text/></g></svg>',
            encoding="utf-8",
        )
        pub_sk, m_sk = audit_publication_compliance(saved_ir, p_skel, "custom")
        assert m_sk["svg_valid"] is False and any(i["code"] == "SVG_STRUCTURE_INCOMPLETE" for i in pub_sk)

    print("PASS test_round2_codex_blockers")


def test_round3_codex_blockers() -> None:
    """Explicit red->green regression guards for ALL 6 Round 3 Codex gpt-6.3-astra counterexamples."""
    from unittest.mock import patch
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.util import Mm, Pt

    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)

        # 1. Blocker #1: External assets/ junction MUST NOT be globbed by L5 publication_audit!
        p_junc = tdir / "junc_proj"
        compile_figure_v1(ir, p_junc, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        ext_dir = (tdir / "external_assets").resolve()
        ext_dir.mkdir()
        (ext_dir / "secret.tmp.txt").write_text("leaked", encoding="utf-8")
        orig_resolve = Path.resolve
        junc_assets = p_junc / "assets"

        def _fake_junc_resolve(self, strict=False):
            if self == junc_assets:
                return ext_dir
            if self.parent == junc_assets:
                return ext_dir / self.name
            return orig_resolve(self, strict=strict)

        with patch.object(Path, "resolve", _fake_junc_resolve), patch.object(Path, "glob", side_effect=AssertionError("glob called on external assets!")) as m_glob:
            rep_j = audit_figure_project(p_junc, "custom", base_dir=ROOT)
            assert any(i["code"] == "ASSET_DIR_OUT_OF_BOUNDS" for i in rep_j["issues"])
            assert "secret.tmp.txt" not in json.dumps(rep_j), "L5 leaked external junction filenames!"
            assert m_glob.call_count == 0

        # 2. Blocker #2: Exception-free structured FAIL on ref_id=[], render_meta=[], huge int 10**400, NUL path
        p_crash = tdir / "crash_cases"
        compile_figure_v1(ir, p_crash, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        base_saved = json.loads((p_crash / "figure_ir.json").read_text(encoding="utf-8"))

        # (a) user_overrides.node_step1.ref_id = []
        ir_a = copy.deepcopy(base_saved)
        ir_a["edit_state"]["user_overrides"] = {"node_step1": {"ref_id": []}}
        (p_crash / "figure_ir.json").write_text(json.dumps(ir_a), encoding="utf-8")
        rep_a = audit_figure_project(p_crash, "custom", base_dir=ROOT)
        assert rep_a["overall_status"] == "FAIL" and any(i["code"] == "SCHEMA" for i in rep_a["issues"])

        # (b) render_meta = []
        ir_b = copy.deepcopy(base_saved)
        ir_b["edit_state"]["render_cache"]["grp_step1"]["render_meta"] = []
        (p_crash / "figure_ir.json").write_text(json.dumps(ir_b), encoding="utf-8")
        rep_b = audit_figure_project(p_crash, "custom", base_dir=ROOT)
        assert rep_b["overall_status"] == "FAIL" and any(i["code"] == "RENDER_META_INVALID" for i in rep_b["issues"])

        # (c) huge int 10**400 in probe_world_coords -> blocked cleanly at L1 SCHEMA (and L3 defense-in-depth if called directly!)
        ir_c = copy.deepcopy(base_saved)
        ir_c["edit_state"]["render_cache"]["grp_step2"]["render_meta"] = {
            "probe_uvs": {"anc_core_exposed": list(ir_c["anchors"][0]["projected_uv"])},
            "probe_world_coords": {"anc_core_exposed": [10**400, 0, 0]},
        }
        (p_crash / "figure_ir.json").write_text(json.dumps(ir_c), encoding="utf-8")
        rep_c = audit_figure_project(p_crash, "custom", base_dir=ROOT)
        assert rep_c["overall_status"] == "FAIL" and any(i["code"] in ("SCHEMA", "ORACLE_PROJECTION_UNVERIFIABLE") for i in rep_c["issues"])
        from sci_fig.validation.render_audit import audit_rendered_assets
        r3_issues, _ = audit_rendered_assets(ir_c, p_crash)
        assert any(i["code"] == "ORACLE_PROJECTION_UNVERIFIABLE" for i in r3_issues)

        # (d) NUL byte in png_rel_path (no ValueError!)
        ir_d = copy.deepcopy(base_saved)
        ir_d["edit_state"]["render_cache"]["grp_step1"]["png_rel_path"] = "assets/foo\x00.png"
        (p_crash / "figure_ir.json").write_text(json.dumps(ir_d), encoding="utf-8")
        rep_d = audit_figure_project(p_crash, "custom", base_dir=ROOT)
        assert any(i["code"] == "ASSET_PATH_OUT_OF_BOUNDS" for i in rep_d["issues"])

        # 3. Blocker #3: NaN projection (1e308), exact Decimal boundary (0.0019996 PASS vs 0.002 FAIL),
        #    max_oracle_error includes failing drift (0.08), and probe_uvs=[] fails!
        # (a) eye=[1e308,0,1.5], target=[-1e308,0,0] -> NaN projection MUST fail ANCHOR_PROJECTION_ERROR!
        ir_nan = copy.deepcopy(base_saved)
        ir_nan["scene_groups"][1]["camera"]["eye"] = [1e308, 0.0, 1.5]
        ir_nan["scene_groups"][1]["camera"]["target"] = [-1e308, 0.0, 0.0]
        (p_crash / "figure_ir.json").write_text(json.dumps(ir_nan), encoding="utf-8")
        rep_nan = audit_figure_project(p_crash, "custom", base_dir=ROOT)
        assert any(i["code"] == "ANCHOR_PROJECTION_ERROR" for i in rep_nan["issues"])
        assert rep_nan["metrics"]["render"]["oracle_anchors_verified"] == 0

        # (b) Exact 0.0019996 diff passes (NO false positive), 0.08 drift fails AND max_oracle_error == 0.08!
        from sci_fig.projection import project_anchor_to_uv
        obj_map = {o["object_id"]: o for o in base_saved["geometry_nodes"]}
        grp_map = {g["group_id"]: g for g in base_saved["scene_groups"]}
        a0, a1 = base_saved["anchors"][0], base_saved["anchors"][1]
        u0, v0, _, w0 = project_anchor_to_uv(a0["local_3d"], obj_map[a0["object_id"]].get("transform"), grp_map[a0["group_id"]]["camera"])
        u1, v1, _, w1 = project_anchor_to_uv(a1["local_3d"], obj_map[a1["object_id"]].get("transform"), grp_map[a1["group_id"]]["camera"])
        ir_tol = copy.deepcopy(base_saved)
        ir_tol["edit_state"]["render_cache"]["grp_step2"]["render_meta"] = {
            "probe_uvs": {
                a0["anchor_id"]: [u0, v0 + 0.0019996],  # < 0.002 -> MUST PASS!
                a1["anchor_id"]: [u1, v1 + 0.08],       # >= 0.002 -> MUST FAIL & appear in max_oracle_error!
            },
            "probe_world_coords": {a0["anchor_id"]: w0, a1["anchor_id"]: w1},
        }
        (p_crash / "figure_ir.json").write_text(json.dumps(ir_tol), encoding="utf-8")
        rep_tol = audit_figure_project(p_crash, "custom", base_dir=ROOT)
        drift_ids = {i["target_id"] for i in rep_tol["issues"] if i["code"] == "ORACLE_PROJECTION_DRIFT"}
        assert drift_ids == {a1["anchor_id"]}, f"Expected only a1 drift (a0 0.0019996 must pass), got {drift_ids}"
        assert abs(rep_tol["metrics"]["render"]["max_oracle_error"] - 0.08) < 1e-4
        assert rep_tol["metrics"]["render"]["oracle_anchors_verified"] == 1

        # (c) probe_uvs = [] MUST raise ORACLE_PROJECTION_UNVERIFIABLE!
        ir_plist = copy.deepcopy(base_saved)
        ir_plist["edit_state"]["render_cache"]["grp_step2"]["render_meta"] = {"probe_uvs": []}
        (p_crash / "figure_ir.json").write_text(json.dumps(ir_plist), encoding="utf-8")
        rep_pl = audit_figure_project(p_crash, "custom", base_dir=ROOT)
        assert any(i["code"] == "ORACLE_PROJECTION_UNVERIFIABLE" for i in rep_pl["issues"])

        # 4. Blocker #4: PPTX GROUP + 60 mm picture, PPTX 25%+25% crop, SVG scale(2), SVG 60x30 xMidYMid meet!
        # (a) PPTX picture enlarged to 60 mm inside a GROUP shape -> 216.75 ppi ERROR!
        p_grp = tdir / "pptx_grp"
        compile_figure_v1(ir, p_grp, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        prs_g = Presentation(str(p_grp / "figure_editable.pptx"))
        grp_sh = prs_g.slides[0].shapes.add_group_shape()
        any_png = next((p_grp / "assets").glob("*.png"))
        grp_sh.shapes.add_picture(str(any_png), Mm(10), Mm(10), width=Mm(60), height=Mm(60))
        prs_g.save(str(p_grp / "figure_editable.pptx"))
        pub_g, m_g = audit_publication_compliance(base_saved, p_grp, "custom")
        assert any(i["code"] == "EFFECTIVE_PPI_BELOW_FLOOR" for i in pub_g) and 210.0 < m_g["min_effective_ppi"] < 225.0

        # (b) PPTX 30 mm picture cropped 25% left + 25% right -> 216.75 ppi ERROR!
        p_crop = tdir / "pptx_crop"
        compile_figure_v1(ir, p_crop, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        prs_c = Presentation(str(p_crop / "figure_editable.pptx"))
        pic_c = next(sh for sh in prs_c.slides[0].shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE)
        pic_c.crop_left = 0.25
        pic_c.crop_right = 0.25
        prs_c.save(str(p_crop / "figure_editable.pptx"))
        pub_c, m_c = audit_publication_compliance(base_saved, p_crop, "custom")
        assert any(i["code"] == "EFFECTIVE_PPI_BELOW_FLOOR" for i in pub_c) and 210.0 < m_c["min_effective_ppi"] < 225.0

        # (c) SVG 30 mm image wrapped in transform="scale(2)" -> 216.75 ppi ERROR!
        p_sc2 = tdir / "svg_scale2"
        compile_figure_v1(ir, p_sc2, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        sp_sc2 = p_sc2 / "figure_editable.svg"
        sp_sc2.write_text(
            sp_sc2.read_text(encoding="utf-8").replace('id="asset_grp_step1"', 'id="asset_grp_step1" transform="scale(2)"', 1),
            encoding="utf-8",
        )
        pub_sc2, m_sc2 = audit_publication_compliance(base_saved, p_sc2, "custom")
        assert any(i["code"] == "EFFECTIVE_PPI_BELOW_FLOOR" for i in pub_sc2) and 210.0 < m_sc2["min_effective_ppi"] < 225.0

        # (d) SVG image box 60x30 mm with preserveAspectRatio="xMidYMid meet" (square 512px -> 30x30 mm = 433.49 ppi, NO false positive!)
        p_meet = tdir / "svg_meet"
        compile_figure_v1(ir, p_meet, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        sp_m = p_meet / "figure_editable.svg"
        sp_m.write_text(
            sp_m.read_text(encoding="utf-8").replace('width="30.00" height="30.00"', 'width="60.00" height="30.00"', 1),
            encoding="utf-8",
        )
        pub_m, m_m = audit_publication_compliance(base_saved, p_meet, "custom")
        assert not any(i["code"] == "EFFECTIVE_PPI_BELOW_FLOOR" for i in pub_m), f"False positive on xMidYMid meet: {pub_m}"
        assert m_m["min_effective_ppi"] > 400.0

        # 5. Blocker #5: Nested tspan 0.5, scale(0.5) text, inline CSS font-size, PPTX GROUP inherited 3pt, and 2.47px == 2.47!
        # (a) Nested <tspan><tspan font-size="0.50">tiny</tspan></tspan>
        p_nt = tdir / "svg_nested_tspan"
        compile_figure_v1(ir, p_nt, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        sp_nt = p_nt / "figure_editable.svg"
        sp_nt.write_text(
            sp_nt.read_text(encoding="utf-8").replace("<tspan>", '<tspan><tspan font-size="0.50">x</tspan>', 1),
            encoding="utf-8",
        )
        assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in audit_publication_compliance(base_saved, p_nt, "custom")[0])

        # (b) Text under transform="scale(0.5)" + inline CSS style="font-size:0.5"
        p_css = tdir / "svg_css_scale"
        compile_figure_v1(ir, p_css, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        sp_css = p_css / "figure_editable.svg"
        sp_css.write_text(
            sp_css.read_text(encoding="utf-8").replace('id="layer_labels">', 'id="layer_labels" transform="scale(0.5)">', 1),
            encoding="utf-8",
        )
        assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in audit_publication_compliance(base_saved, p_css, "custom")[0])

        p_st = tdir / "svg_inline_css"
        compile_figure_v1(ir, p_st, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        sp_st = p_st / "figure_editable.svg"
        sp_st.write_text(
            sp_st.read_text(encoding="utf-8").replace("<tspan>", '<tspan style="font-size:0.50">', 1),
            encoding="utf-8",
        )
        assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in audit_publication_compliance(base_saved, p_st, "custom")[0])

        # (c) W3C SVG 2 unit equivalence: font-size="2.47px" == font-size="2.47" (~7.00 pt, NOT 1.85 pt!)
        p_px = tdir / "svg_px_unit"
        compile_figure_v1(ir, p_px, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        sp_px = p_px / "figure_editable.svg"
        sp_px.write_text(sp_px.read_text(encoding="utf-8").replace('font-size="2.47"', 'font-size="2.47px"'), encoding="utf-8")
        pub_px, m_px = audit_publication_compliance(base_saved, p_px, "custom")
        assert not any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in pub_px)
        assert abs(m_px["min_rendered_font_pt"] - 7.0) < 0.05

        # (d) PPTX GROUP containing textbox with inherited paragraph font 3 pt -> MUST fail!
        p_gtxt = tdir / "pptx_grp_txt"
        compile_figure_v1(ir, p_gtxt, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        prs_gt = Presentation(str(p_gtxt / "figure_editable.pptx"))
        grp_t = prs_gt.slides[0].shapes.add_group_shape()
        tb_g = grp_t.shapes.add_textbox(Mm(5), Mm(5), Mm(20), Mm(5))
        tb_g.text_frame.paragraphs[0].font.size = Pt(3.0)
        tb_g.text_frame.paragraphs[0].add_run().text = "grouped tiny"
        prs_gt.save(str(p_gtxt / "figure_editable.pptx"))
        assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in audit_publication_compliance(base_saved, p_gtxt, "custom")[0])

        # 6. Blocker #6: Empty <g/> inside all 4 layers + display="none" text -> MUST fail SVG_STRUCTURE_INCOMPLETE!
        p_hid = tdir / "svg_hidden"
        compile_figure_v1(ir, p_hid, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        (p_hid / "figure_editable.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="196mm" height="98mm" viewBox="0 0 196 98">'
            '<g id="layer_panels"><g/></g><g id="layer_3d_or_2d_assets"><g/></g>'
            '<g id="layer_badges"><g/></g>'
            '<g id="layer_labels"><text display="none" font-size="2.47">Invisible</text></g></svg>',
            encoding="utf-8",
        )
        pub_h, m_h = audit_publication_compliance(base_saved, p_hid, "custom")
        assert m_h["svg_valid"] is False and any(i["code"] == "SVG_STRUCTURE_INCOMPLETE" for i in pub_h)

    print("PASS test_round3_codex_blockers")


def test_round4_codex_blockers() -> None:
    """Explicit red->green regression guards for ALL 5 Round 4 Codex gpt-6.3-astra counterexamples."""
    import base64
    import zipfile

    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        p_base = tdir / "base"
        compile_figure_v1(ir, p_base, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        base_saved = json.loads((p_base / "figure_ir.json").read_text(encoding="utf-8"))

        # 1. Blocker #1: 10**400 OverflowError in transform.scale/camera/canvas/min_font_pt & NUL in evidence.data_file -> clean FAIL!
        p_ovf = tdir / "ovf"
        compile_figure_v1(ir, p_ovf, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        for mut_name, mut_fn in [
            ("override_scale", lambda d: d["edit_state"]["user_overrides"].update({"obj_coreshell": {"transform": {"translate": [0, 0, 0], "rotate_deg": [0, 0, 0], "scale": [10**400, 1, 1]}}})),
            ("huge_canvas", lambda d: d["meta"]["canvas_mm"].update({"width": 10**400})),
            ("huge_min_font", lambda d: d["constraints"]["hard"].update({"min_font_pt": 10**400})),
            ("nul_evidence", lambda d: d["evidence"][2].update({"data_file": "examples/data/lif\x00.cif"})),
        ]:
            d_mut = copy.deepcopy(base_saved)
            mut_fn(d_mut)
            (p_ovf / "figure_ir.json").write_text(json.dumps(d_mut), encoding="utf-8")
            rep_m = audit_figure_project(p_ovf, "custom", base_dir=ROOT)
            assert rep_m["overall_status"] == "FAIL", f"Expected structured FAIL for {mut_name}, got {rep_m}"

        # 2. Blocker #2: Non-uniform SVG transform `scale(2 1)` on 30x30 mm 512px image -> 216.75 ppi ERROR!
        p_nu = tdir / "svg_scale_2_1"
        compile_figure_v1(ir, p_nu, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        sp_nu = p_nu / "figure_editable.svg"
        sp_nu.write_text(
            sp_nu.read_text(encoding="utf-8").replace('id="asset_grp_step1"', 'id="asset_grp_step1" transform="scale(2 1)"', 1),
            encoding="utf-8",
        )
        pub_nu, m_nu = audit_publication_compliance(base_saved, p_nu, "custom")
        assert any(i["code"] == "EFFECTIVE_PPI_BELOW_FLOOR" for i in pub_nu) and 210.0 < m_nu["min_effective_ppi"] < 225.0

        # 3. Blocker #3: Truncated 24-byte SVG PNG & 41-byte PPTX PNG MUST fail IMAGE_UNREADABLE!
        any_png = next((p_base / "assets").glob("*.png")).read_bytes()
        trunc24_b64 = base64.b64encode(any_png[:24]).decode("ascii")
        p_t24 = tdir / "svg_trunc24"
        compile_figure_v1(ir, p_t24, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        sp_t24 = p_t24 / "figure_editable.svg"
        import re
        sp_t24.write_text(
            re.sub(r'data:image/png;base64,[A-Za-z0-9+/=]+', f'data:image/png;base64,{trunc24_b64}', sp_t24.read_text(encoding="utf-8"), count=1),
            encoding="utf-8",
        )
        assert any(i["code"] == "SVG_IMAGE_UNREADABLE" for i in audit_publication_compliance(base_saved, p_t24, "custom")[0])

        p_t41 = tdir / "pptx_trunc41"
        compile_figure_v1(ir, p_t41, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        orig_pptx = p_t41 / "figure_editable.pptx"
        mod_pptx = p_t41 / "mod.pptx"
        with zipfile.ZipFile(orig_pptx, "r") as zin, zipfile.ZipFile(mod_pptx, "w") as zout:
            truncated_one = False
            for item in zin.infolist():
                data = zin.read(item.filename)
                if not truncated_one and item.filename.startswith("ppt/media/") and item.filename.endswith(".png"):
                    data = data[:41]
                    truncated_one = True
                zout.writestr(item, data)
        mod_pptx.replace(orig_pptx)
        assert any(i["code"] == "PPTX_IMAGE_UNREADABLE" for i in audit_publication_compliance(base_saved, p_t41, "custom")[0])

        # 4. Blocker #4: `.5px`, `50%`, `0.5em`, `0.5px !important` MUST ALL trigger FONT_SIZE_BELOW_JOURNAL_FLOOR,
        #    and W3C CSS Values 4 `2pt` == `2.66666667px` MUST yield identical rendered pt!
        for tok in ('.5px', '50%', '0.5em', '0.5px !important'):
            p_tok = tdir / f"tok_{abs(hash(tok))}"
            compile_figure_v1(ir, p_tok, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
            sp_tok = p_tok / "figure_editable.svg"
            sp_tok.write_text(sp_tok.read_text(encoding="utf-8").replace("<tspan>", f'<tspan style="font-size:{tok}">', 1), encoding="utf-8")
            assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in audit_publication_compliance(base_saved, p_tok, "custom")[0]), (
                f"Failed to catch tiny font token '{tok}'"
            )

        p_2pt, p_2px = tdir / "u_2pt", tdir / "u_2px"
        compile_figure_v1(ir, p_2pt, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        compile_figure_v1(ir, p_2px, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        (p_2pt / "figure_editable.svg").write_text(
            (p_2pt / "figure_editable.svg").read_text(encoding="utf-8").replace('font-size="2.47"', 'font-size="2pt"'), encoding="utf-8"
        )
        (p_2px / "figure_editable.svg").write_text(
            (p_2px / "figure_editable.svg").read_text(encoding="utf-8").replace('font-size="2.47"', 'font-size="2.66666667px"'), encoding="utf-8"
        )
        _, m_2pt = audit_publication_compliance(base_saved, p_2pt, "custom")
        _, m_2px = audit_publication_compliance(base_saved, p_2px, "custom")
        assert abs(m_2pt["min_rendered_font_pt"] - m_2px["min_rendered_font_pt"]) < 0.02

        # 5. Blocker #5: Zero-width rect, empty <path/>, fill="none" unstroked text, and opacity="0%" MUST ALL fail SVG_STRUCTURE_INCOMPLETE!
        p_inv = tdir / "svg_degen_invis"
        compile_figure_v1(ir, p_inv, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        (p_inv / "figure_editable.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="196mm" height="98mm" viewBox="0 0 196 98">'
            '<g id="layer_panels"><rect width="0" height="10" fill="#000"/></g>'
            '<g id="layer_3d_or_2d_assets"><path d=""/></g>'
            '<g id="layer_badges"><rect width="0" height="4" fill="#000"/></g>'
            '<g id="layer_labels"><text fill="none" font-size="2.47">Ghost</text></g></svg>',
            encoding="utf-8",
        )
        pub_inv, m_inv = audit_publication_compliance(base_saved, p_inv, "custom")
        assert m_inv["svg_valid"] is False and any(i["code"] == "SVG_STRUCTURE_INCOMPLETE" for i in pub_inv)

        p_op0 = tdir / "svg_op0pct"
        compile_figure_v1(ir, p_op0, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        sp_op0 = p_op0 / "figure_editable.svg"
        sp_op0.write_text(sp_op0.read_text(encoding="utf-8").replace("<text ", '<text opacity="0%" '), encoding="utf-8")
        pub_op0, m_op0 = audit_publication_compliance(base_saved, p_op0, "custom")
        assert m_op0["svg_valid"] is False and any(i["code"] == "SVG_STRUCTURE_INCOMPLETE" for i in pub_op0)

    print("PASS test_round4_codex_blockers")


def test_round5_codex_blockers() -> None:
    """Explicit red->green regression guards for ALL 4 Round 5 Codex findings (single-factor isolated tests)."""
    import base64
    import io
    import re
    import zipfile

    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        p_base = tdir / "base"
        compile_figure_v1(ir, p_base, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        base_saved = json.loads((p_base / "figure_ir.json").read_text(encoding="utf-8"))
        base_svg_txt = (p_base / "figure_editable.svg").read_text(encoding="utf-8")

        # 1. Blocker #4: 995-deep nested array in user_overrides MUST NOT raise RecursionError (returns structured FAIL/SCHEMA!)
        p_deep = tdir / "deep_nest"
        compile_figure_v1(ir, p_deep, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        nested: list = []
        cur = nested
        for _ in range(995):
            nxt: list = []
            cur.append(nxt)
            cur = nxt
        d_deep = copy.deepcopy(base_saved)
        d_deep["edit_state"]["user_overrides"] = {"a": nested}
        (p_deep / "figure_ir.json").write_text(json.dumps(d_deep), encoding="utf-8")
        rep_deep = audit_figure_project(p_deep, "custom", base_dir=ROOT)
        assert rep_deep["overall_status"] == "FAIL" and any(i["code"] == "SCHEMA" for i in rep_deep["issues"])

        # 2. Blocker #2: Embedded PNG missing IEND, flipped IDAT CRC (both SVG & PPTX), and BMP-as-PNG data URI!
        orig_png = next((p_base / "assets").glob("*.png")).read_bytes()
        iend_pos = orig_png.rfind(b"IEND") - 4
        no_iend_png = orig_png[:iend_pos]
        idat_pos = orig_png.find(b"IDAT")
        idat_len = struct.unpack(">I", orig_png[idat_pos - 4 : idat_pos])[0]
        bad_crc_ba = bytearray(orig_png)
        bad_crc_ba[idat_pos + 4 + idat_len] ^= 0xFF
        bad_crc_png = bytes(bad_crc_ba)
        bmp_buf = io.BytesIO()
        Image.new("RGB", (64, 64), (100, 100, 100)).save(bmp_buf, format="BMP")
        bmp_bytes = bmp_buf.getvalue()

        for tag, payload in [("no_iend", no_iend_png), ("bad_crc", bad_crc_png), ("bmp_spoof", bmp_bytes)]:
            p_s = tdir / f"svg_{tag}"
            compile_figure_v1(ir, p_s, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
            b64 = base64.b64encode(payload).decode("ascii")
            (p_s / "figure_editable.svg").write_text(
                re.sub(r"data:image/png;base64,[A-Za-z0-9+/=]+", f"data:image/png;base64,{b64}", base_svg_txt, count=1),
                encoding="utf-8",
            )
            assert any(i["code"] == "SVG_IMAGE_UNREADABLE" for i in audit_publication_compliance(base_saved, p_s, "custom")[0]), (
                f"SVG missed corrupt embedded PNG ({tag})"
            )

        for tag, payload in [("no_iend", no_iend_png), ("bad_crc", bad_crc_png), ("bmp_spoof", bmp_bytes)]:
            p_p = tdir / f"pptx_{tag}"
            compile_figure_v1(ir, p_p, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
            orig_pptx = p_p / "figure_editable.pptx"
            mod_pptx = p_p / "mod.pptx"
            with zipfile.ZipFile(orig_pptx, "r") as zin, zipfile.ZipFile(mod_pptx, "w") as zout:
                swapped = False
                for item in zin.infolist():
                    data = zin.read(item.filename)
                    if not swapped and item.filename.startswith("ppt/media/") and item.filename.endswith(".png"):
                        data = payload
                        swapped = True
                    zout.writestr(item, data)
            mod_pptx.replace(orig_pptx)
            assert any(i["code"] == "PPTX_IMAGE_UNREADABLE" for i in audit_publication_compliance(base_saved, p_p, "custom")[0]), (
                f"PPTX missed corrupt embedded PNG ({tag})"
            )

        # 3. Blocker #3: CSS `!important` cascade priority & root default font-size for `1%` / `.01em`!
        p_imp = tdir / "css_imp"
        compile_figure_v1(ir, p_imp, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
        (p_imp / "figure_editable.svg").write_text(
            base_svg_txt.replace("<tspan>", '<tspan style="font-size:.5px !important; font-size:3px">', 1),
            encoding="utf-8",
        )
        assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in audit_publication_compliance(base_saved, p_imp, "custom")[0])

        for root_tok in ("1%", ".01em"):
            p_rt = tdir / f"root_{abs(hash(root_tok))}"
            compile_figure_v1(ir, p_rt, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
            (p_rt / "figure_editable.svg").write_text(
                base_svg_txt.replace('<g id="layer_labels">', f'<g id="layer_labels"><text x="10" y="10" font-size="{root_tok}">tiny</text>', 1),
                encoding="utf-8",
            )
            assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in audit_publication_compliance(base_saved, p_rt, "custom")[0]), (
                f"Missed root-inherited relative font '{root_tok}'"
            )

        # 4. Blocker #1: Valid `%` rect & negative-coord translated line PASS; isolated invisible primitives FAIL!
        def _svg_with_panel(panel_inner: str, labels_inner: str = '<text x="10" y="10" font-size="2.47" fill="#000">OK</text>') -> str:
            return (
                '<svg xmlns="http://www.w3.org/2000/svg" width="196mm" height="98mm" viewBox="0 0 196 98">'
                f'<g id="layer_panels">{panel_inner}</g>'
                '<g id="layer_3d_or_2d_assets"><rect x="1" y="1" width="10" height="10" fill="#123"/></g>'
                '<g id="layer_badges"><circle cx="5" cy="5" r="2" fill="#000"/></g>'
                f'<g id="layer_labels">{labels_inner}</g></svg>'
            )

        # (a) Valid SVGs MUST PASS (zero false positives!)
        for vname, inner in [
            ("pct_rect", '<rect x="0" y="0" width="50%" height="50%" fill="#EEE"/>'),
            ("neg_line", '<g transform="translate(20,20)"><line x1="-10" y1="0" x2="-2" y2="0" stroke="#000" stroke-width="0.5"/></g>'),
            ("implicit_m_lineto", '<path d="M10 10 40 10 40 40Z" fill="#C95B3C"/>'),
            ("implicit_rel_m_lineto", '<path d="m10 10 10 10" stroke="#000" stroke-width="0.5" fill="none"/>'),
            ("zero_len_round_cap", '<path d="m10 10 0 0" stroke="#000" stroke-width="4" stroke-linecap="round" fill="none"/>'),
            ("zero_len_square_cap", '<path d="m10 10 0 0" stroke="#000" stroke-width="4" stroke-linecap="square" fill="none"/>'),
            ("inherited_round_cap", '<g stroke-linecap="round"><path d="m10 10 0 0" stroke="#000" stroke-width="4" fill="none"/></g>'),
            ("bowtie_self_intersect", '<path d="M10 10 50 50 10 50 50 10Z" fill="#000" stroke="none"/>'),
            ("scaled_tiny_fill", '<path d="M0 0 .001 0 .001 .001Z" transform="translate(10 10) scale(40000)" fill="#000" stroke="none"/>'),
            ("tiny_first_seg_tri", '<path d="M0 0 .00000001 0 40 0 40 40Z" fill="#000" stroke="none"/>'),
            ("many_bowties_252_edges", '<path d="' + " ".join(f"M{k*1.5} 10 {k*1.5+1} 50 {k*1.5} 50 {k*1.5+1} 10Z" for k in range(126)) + '" fill="#000" stroke="none"/>'),
            ("closepath_then_rel_m", '<path d="M10 20 20 20 20 30 10 30Z m0 -10 0 10 10 0 0 -10Z" fill="#000" stroke="none" fill-rule="evenodd"/>'),
        ]:
            p_v = tdir / f"valid_{vname}"
            compile_figure_v1(ir, p_v, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
            (p_v / "figure_editable.svg").write_text(_svg_with_panel(inner), encoding="utf-8")
            pub_v, m_v = audit_publication_compliance(base_saved, p_v, "custom")
            assert m_v["svg_valid"] is True and not any(i["code"] == "SVG_STRUCTURE_INCOMPLETE" for i in pub_v), (
                f"Valid SVG '{vname}' falsely rejected: {pub_v}"
            )

        # (b) Isolated single-factor invisible primitives MUST EACH FAIL SVG_STRUCTURE_INCOMPLETE!
        for iname, p_in, l_in in [
            ("unstroked_line", '<line x1="0" y1="0" x2="10" y2="0"/>', '<text x="10" y="10" font-size="2.47">OK</text>'),
            ("moveto_only_path", '<path d="M 2 2" fill="#000"/>', '<text x="10" y="10" font-size="2.47">OK</text>'),
            ("two_movetos_only", '<path d="M2 2 M8 8" stroke="#000" stroke-width="0.5" fill="none"/>', '<text x="10" y="10" font-size="2.47">OK</text>'),
            ("zero_rel_moveto", '<path d="m10 10 0 0" stroke="#000" stroke-width="0.5" fill="none"/>', '<text x="10" y="10" font-size="2.47">OK</text>'),
            ("fill_only_2pt_line", '<path d="m10 10 10 10" fill="#000" stroke="none"/>', '<text x="10" y="10" font-size="2.47">OK</text>'),
            ("hairpin_backtrack_fill", '<path d="M10 10 50 10 50 50 50 10Z" fill="#000" stroke="none"/>', '<text x="10" y="10" font-size="2.47">OK</text>'),
            ("dup_polygon", '<polygon points="5,5 5,5 5,5" fill="#000"/>', '<text x="10" y="10" font-size="2.47">OK</text>'),
            ("scale0_rect", '<rect transform="scale(0)" width="10" height="10" fill="#000"/>', '<text x="10" y="10" font-size="2.47">OK</text>'),
            ("fill_inherit_none", '<rect width="10" height="10" fill="#000"/>', '<g fill="none"><text fill="inherit" font-size="2.47">Ghost</text></g>'),
            ("stroke_0pct", '<rect width="10" height="10" fill="#000"/>', '<text fill="none" stroke="#000" stroke-width="0%" font-size="2.47">Ghost</text>'),
        ]:
            p_i = tdir / f"invis_{iname}"
            compile_figure_v1(ir, p_i, render_group_fn=_make_clean_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
            (p_i / "figure_editable.svg").write_text(_svg_with_panel(p_in, l_in), encoding="utf-8")
            pub_i, m_i = audit_publication_compliance(base_saved, p_i, "custom")
            assert m_i["svg_valid"] is False and any(i["code"] == "SVG_STRUCTURE_INCOMPLETE" for i in pub_i), (
                f"Invisible SVG '{iname}' was NOT caught: {pub_i}"
            )

        # Direct exact numerical area check on _exact_polygon_filled_area_mm2
        from sci_fig.validation.publication_audit import _exact_polygon_filled_area_mm2

        bowties_126 = [
            [(k * 1.5, 10.0), (k * 1.5 + 1.0, 50.0), (k * 1.5, 50.0), (k * 1.5 + 1.0, 10.0)]
            for k in range(126)
        ]
        area_252 = _exact_polygon_filled_area_mm2(bowties_126, "nonzero")
        assert abs(area_252 - 2520.0) < 1e-4, f"Expected 2520.0 mm^2 for 126 bowties, got {area_252}"

        disjoint_squares = [
            [(10.0, 20.0), (20.0, 20.0), (20.0, 30.0), (10.0, 30.0)],
            [(10.0, 10.0), (10.0, 20.0), (20.0, 20.0), (20.0, 10.0)],
        ]
        area_z = _exact_polygon_filled_area_mm2(disjoint_squares, "evenodd")
        assert abs(area_z - 200.0) < 1e-4, f"Expected 200.0 mm^2 for two disjoint 10x10 squares after Z reset, got {area_z}"

    print("PASS test_round5_codex_blockers")


if __name__ == "__main__":
    test_cvd_unconditional_and_wcag_22_aa_audit()
    test_render_pixel_audit_linear_luminance_and_post_idat_chunks()
    test_publication_presets_effective_ppi_and_deliverable_checks()
    test_security_effective_ir_staleness_and_cli_overwrite_guards()
    test_reference_analyzer_transparency_protanopia_and_live_projects()
    test_round2_codex_blockers()
    test_round3_codex_blockers()
    test_round4_codex_blockers()
    test_round5_codex_blockers()
    print("ALL PHASE 2 VISUAL, CVD, RENDER, PUBLICATION & REFERENCE TESTS PASSED!")
