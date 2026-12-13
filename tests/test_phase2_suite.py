"""Phase 2 verification suite: CVD color audit, pixel-level render audit, publication compliance,
layered critique routing, reference figure analyzer, and CLI audit/analyze-ref commands.
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image
from PIL.PngImagePlugin import PngInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sci_fig.design.reference_analyzer import analyze_reference_image
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.color_audit import audit_color_semantics, delta_e_lab, simulate_cvd_hex, wcag_contrast_ratio
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.publication_audit import audit_publication_compliance
from sci_fig.validation.render_audit import audit_single_render_png

EXAMPLE_IR = ROOT / "examples" / "fe3o4_lif_multiscale.figure.json"
P3_DIR = ROOT / "examples" / "out_multiscale_3d.project"
P2_DIR = ROOT / "examples" / "out_multiscale_2d.project"


def test_cvd_color_and_contrast_audit() -> None:
    # 1. Verify Machado 2009 Deuteranopia simulation collapses iso-luminant red vs green!
    red_hex, green_hex = "#B83010", "#5A7D18"
    de_norm = delta_e_lab(red_hex, green_hex)
    de_deut = delta_e_lab(simulate_cvd_hex(red_hex, "deuteranopia"), simulate_cvd_hex(green_hex, "deuteranopia"))
    assert de_norm > 60.0 and de_deut < 9.5, f"Expected red/green CVD collapse, got norm={de_norm}, deut={de_deut}"

    # 2. Inject red-green collision + near-duplicate + pale yellow callout into IR -> MUST flag all three!
    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    bad_ir = copy.deepcopy(ir)
    bad_ir["visual_direction"]["color_semantics"]["core_material"] = "#B83010"
    bad_ir["visual_direction"]["color_semantics"]["sei_layer"] = "#5A7D18"  # collapses under deuteranopia!
    bad_ir["visual_direction"]["color_semantics"]["dup_tone"] = "#5C7E19"   # near-duplicate of sei_layer!
    bad_ir["visual_direction"]["color_semantics"]["li_ion"] = "#F5EC99"     # pale yellow (< 2.0 contrast on white!)
    issues, metrics = audit_color_semantics(bad_ir)
    codes = {i["code"] for i in issues}
    assert "CVD_DEUTERANOPIA_COLLISION" in codes, f"Missing CVD collision detection, got {codes}"
    assert "COLOR_NEAR_DUPLICATE" in codes, f"Missing near-duplicate detection, got {codes}"
    assert "CALLOUT_CONTRAST_FAIL" in codes, f"Missing low-contrast callout error, got {codes}"
    assert metrics["min_deuteranopia_delta_e"] < 10.0

    # 3. Verify WCAG white-on-black = 21.0 and white-on-white = 1.0
    assert abs(wcag_contrast_ratio("#000000", "#FFFFFF") - 21.0) < 0.01
    assert abs(wcag_contrast_ratio("#FFFFFF", "#FFFFFF") - 1.0) < 0.01
    print("PASS test_cvd_color_and_contrast_audit")


def test_render_pixel_audit_detectors() -> None:
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)

        # 1. Clean centered transparent subject -> ZERO issues!
        clean = np.zeros((128, 128, 4), dtype=np.uint8)
        clean[32:96, 32:96, :] = [70, 120, 175, 255]
        p_clean = tdir / "clean.png"
        Image.fromarray(clean, "RGBA").save(p_clean, pnginfo=PngInfo())
        issues, stats = audit_single_render_png(p_clean, "grp_clean")
        assert issues == [], f"Clean PNG unexpectedly flagged: {issues}"
        assert 0.20 < stats["fg_ratio"] < 0.30

        # 2. Border-clipped subject -> MUST raise RENDER_BORDER_CLIPPED!
        clipped = np.zeros((128, 128, 4), dtype=np.uint8)
        clipped[0:80, 30:98, :] = [120, 90, 80, 255]  # touches top edge!
        p_clip = tdir / "clipped.png"
        Image.fromarray(clipped, "RGBA").save(p_clip, pnginfo=PngInfo())
        c_issues, _ = audit_single_render_png(p_clip, "grp_clip")
        assert any(i["code"] == "RENDER_BORDER_CLIPPED" and i["severity"] == "error" for i in c_issues)

        # 3. Overexposed blown-out subject + PNG tEXt leak -> MUST raise both!
        over = np.zeros((128, 128, 4), dtype=np.uint8)
        over[24:104, 24:104, :] = [255, 255, 255, 255]
        p_over = tdir / "over.png"
        info = PngInfo()
        info.add_text("File", r"D:\leak\scene.blend")
        Image.fromarray(over, "RGBA").save(p_over, pnginfo=info)
        o_issues, _ = audit_single_render_png(p_over, "grp_over")
        o_codes = {i["code"] for i in o_issues}
        assert "RENDER_OVEREXPOSED" in o_codes and "PNG_METADATA_LEAK" in o_codes

        # 4. Opaque non-transparent background -> MUST raise OPAQUE_BACKGROUND!
        opaque = np.full((128, 128, 4), [240, 240, 240, 255], dtype=np.uint8)
        p_opq = tdir / "opaque.png"
        Image.fromarray(opaque, "RGBA").save(p_opq, pnginfo=PngInfo())
        q_issues, _ = audit_single_render_png(p_opq, "grp_opq")
        assert any(i["code"] == "OPAQUE_BACKGROUND" for i in q_issues)

    print("PASS test_render_pixel_audit_detectors")


def test_publication_compliance_and_journal_presets() -> None:
    ir = json.loads((P3_DIR / "figure_ir.json").read_text(encoding="utf-8"))

    # 196 mm example passes 'custom' (<= 210 mm), but MUST fail 'nature_single' (89 mm) and 'nature_double' (183 mm)!
    issues_custom, _ = audit_publication_compliance(ir, P3_DIR, journal_preset="custom")
    assert not [i for i in issues_custom if i["severity"] == "error"], f"Unexpected custom errors: {issues_custom}"

    issues_ns, _ = audit_publication_compliance(ir, P3_DIR, journal_preset="nature_single")
    assert any(i["code"] == "JOURNAL_WIDTH_EXCEEDED" for i in issues_ns)

    # Low DPI -> MUST flag DPI_BELOW_JOURNAL_FLOOR!
    ir_low_dpi = copy.deepcopy(ir)
    ir_low_dpi["meta"]["dpi"] = 150
    issues_dpi, _ = audit_publication_compliance(ir_low_dpi, P3_DIR, journal_preset="custom")
    assert any(i["code"] == "DPI_BELOW_JOURNAL_FLOOR" for i in issues_dpi)

    print("PASS test_publication_compliance_and_journal_presets")


def test_reference_analyzer_and_phase1_review_cleanups() -> None:
    # 1. Analyze real Phase 1 2D PowerPoint export preview (aspect ~2:1, white background, clean palette)
    brief = analyze_reference_image(P2_DIR / "qa_phase1_2d_ppt.jpg", max_colors=5)
    assert brief["estimated_layout_class"] == "double_column_horizontal"
    assert brief["background"]["is_light_background"] is True
    assert brief["background"]["whitespace_ratio"] > 0.50
    assert len(brief["dominant_palette"]) >= 3
    assert "non_copying_notice" in brief

    # 2. Verify Phase 1 Round 3 note cleanups:
    # (a) Geometry-node-level downgrade to hypothetical ALSO triggers meta.title overclaim scan!
    ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
    # Strip existing hypothetical entities/relations so ONLY a geometry node is downgraded to hypothetical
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
    ir_geo_hypo["geometry_nodes"][0]["evidence_type"] = "hypothetical"  # single geometry-node downgrade!
    ir_geo_hypo["meta"]["title"] = "Directly verified synthesis mechanism"
    assert any("OVERCLAIM" in e and "meta.title" in e for e in validate_ir_v1(ir_geo_hypo, base_dir=ROOT))

    # (b) CLI implicit IR modality=vector_2d + --backend blender exits cleanly with code 2!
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
        assert r.returncode == 2 and "conflicts" in r.stderr, f"Expected clean exit 2, got rc={r.returncode} stderr={r.stderr}"

    print("PASS test_reference_analyzer_and_phase1_review_cleanups")


def test_end_to_end_cli_audit_and_analyze_ref() -> None:
    # Run `sci-fig audit` on BOTH real Phase 1 3D and 2D example projects!
    for label, pdir in [("3D", P3_DIR), ("2D", P2_DIR)]:
        r = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "audit", str(pdir), "--journal", "custom", "--base-dir", str(ROOT)],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, f"CLI audit failed on {label}: {r.stdout}\n{r.stderr}"
        rep = json.loads(r.stdout)
        assert rep["overall_status"] in ("PASS", "WARN"), f"Unexpected errors in {label} audit: {rep['issues']}"
        assert rep["summary"]["errors"] == 0
        if label == "3D":
            assert rep["metrics"]["render"]["raster_groups_audited"] == 4
            assert rep["metrics"]["render"]["oracle_anchors_verified"] == 4
            assert rep["metrics"]["render"]["max_oracle_error"] == 0.0

    # Run `sci-fig audit --journal nature_single` -> MUST exit 1 due to width 196 mm > 89 mm!
    r_fail = subprocess.run(
        [sys.executable, "-m", "sci_fig.cli", "audit", str(P3_DIR), "--journal", "nature_single", "--base-dir", str(ROOT)],
        capture_output=True,
        text=True,
    )
    assert r_fail.returncode == 1
    assert json.loads(r_fail.stdout)["overall_status"] == "FAIL"

    # Run `sci-fig analyze-ref` CLI
    r_ref = subprocess.run(
        [sys.executable, "-m", "sci_fig.cli", "analyze-ref", str(P2_DIR / "qa_phase1_2d_ppt.jpg")],
        capture_output=True,
        text=True,
    )
    assert r_ref.returncode == 0
    assert json.loads(r_ref.stdout)["estimated_layout_class"] == "double_column_horizontal"
    print("PASS test_end_to_end_cli_audit_and_analyze_ref")


if __name__ == "__main__":
    test_cvd_color_and_contrast_audit()
    test_render_pixel_audit_detectors()
    test_publication_compliance_and_journal_presets()
    test_reference_analyzer_and_phase1_review_cleanups()
    test_end_to_end_cli_audit_and_analyze_ref()
    print("ALL PHASE 2 VISUAL, CVD, RENDER, PUBLICATION & REFERENCE TESTS PASSED!")
