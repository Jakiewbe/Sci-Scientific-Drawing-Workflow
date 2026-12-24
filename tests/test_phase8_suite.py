"""Phase 8 regression & oracle suite:
- P8.1: Publication typography SSOT, mixed per-node font override, and SVG/PPTX audit rejection of disallowed fonts
- P8.2: Aspect-aware fill framing (3D non-square camera + 2D wide panel) & real Blender Cycles non-square anchor oracle
- P8.3: 2D/3D modality layout decoupling (`layout.modality_overrides`), user_overrides precedence, and modality-aware presets
- P8.4: Science inline headers + Times New Roman strict audit, vertical straight arrows, frameless Nature legend, no double 2.5D membrane shadow
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.render_engines import render_with_blender_cpu
from sci_fig.backends.render_vector2d import project_anchor_vector2d, render_svg_vector2d
from sci_fig.compositor.chem_text import ALLOWED_FONT_FAMILIES, normalize_font_family
from sci_fig.compositor.chrome import resolve_node_chrome
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.export.publication import export_figure_project
from sci_fig.ir.ssot import resolve_ssot_layout
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.layout.presets import LAYOUT_PRESETS, generate_layout_preset
from sci_fig.projection import project_anchor_to_uv
from sci_fig.validation.critique import audit_figure_project


def _load_example(name: str) -> dict:
    return json.loads((EXAMPLES / f"{name}.figure.json").read_text(encoding="utf-8"))


def test_p81_font_whitelist_ssot_and_disallowed_font_audit_gate() -> None:
    assert set(ALLOWED_FONT_FAMILIES) == {
        "Arial", "Times New Roman", "Helvetica", "Calibri", "DejaVu Sans", "DejaVu Serif",
        "SimSun", "Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Noto Serif CJK SC", "Songti SC", "PingFang SC",
    }
    for family in ALLOWED_FONT_FAMILIES:
        assert normalize_font_family(family) == family
    assert normalize_font_family("Arial") == "Arial"
    assert normalize_font_family("Times New Roman") == "Times New Roman"
    for bad in ("Comic Sans MS", "Arial, Helvetica, sans-serif", "Segoe UI", "Impact", "Papyrus"):
        try:
            normalize_font_family(bad)
            raise AssertionError(f"Expected DISALLOWED_FONT_FAMILY for {bad!r}")
        except ValueError as ex:
            assert "DISALLOWED_FONT_FAMILY" in str(ex), str(ex)

    # Schema & version gate
    ir_v10 = _load_example("electrocatalysis_nanosheet")
    ir_v10_ff = copy.deepcopy(ir_v10)
    ir_v10_ff["meta"]["font_family"] = "Times New Roman"
    errs_v10 = validate_ir_v1(ir_v10_ff, base_dir=EXAMPLES)
    assert any("VERSION_FEATURE_GATE" in e for e in errs_v10), errs_v10

    ir_bad_ff = _load_example("targeted_lnp_mechanism")
    ir_bad_ff["meta"]["font_family"] = "Comic Sans MS"
    errs_bad = validate_ir_v1(ir_bad_ff, base_dir=EXAMPLES)
    assert any("SCHEMA" in e for e in errs_bad), errs_bad

    # Mixed Arial figure + Times New Roman formula_box node compiles & passes strict audit
    with tempfile.TemporaryDirectory(prefix="scifig_p8_fonts_") as td:
        proj = Path(td) / "mixed_fonts.project"
        ir_mix = _load_example("targeted_lnp_mechanism")
        ir_mix["visual_direction"]["modality"] = "2.5d"
        ir_mix["meta"]["font_family"] = "Arial"
        for n in ir_mix["layout"]["nodes"]:
            if n["node_id"] == "node_formula":
                n.setdefault("style", {})["font_family"] = "Times New Roman"
        compile_figure_v1(ir_mix, proj, backend_tag="vector2d", base_dir=EXAMPLES, allow_extensions=True)
        rep = audit_figure_project(proj, journal_preset="nature_double", base_dir=EXAMPLES)
        assert rep["overall_status"] == "PASS" and rep["summary"]["errors"] == 0, rep
        assert rep["metrics"]["publication"]["observed_font_families"] == ["Arial", "Times New Roman"], rep["metrics"]["publication"]

        # Historical mistake red test 1: legacy fallback stack in SVG MUST trigger DISALLOWED_FONT_FAMILY
        svg_p = proj / "figure_editable.svg"
        orig_svg = svg_p.read_text(encoding="utf-8")
        assert "Helvetica" not in orig_svg and "sans-serif" not in orig_svg
        svg_p.write_text(orig_svg.replace('font-family="Arial"', 'font-family="Arial, Helvetica, sans-serif"', 1), encoding="utf-8")
        rep_bad_svg = audit_figure_project(proj, journal_preset="nature_double", base_dir=EXAMPLES)
        assert "DISALLOWED_FONT_FAMILY" in {i["code"] for i in rep_bad_svg["issues"]}, rep_bad_svg["issues"]
        svg_p.write_text(orig_svg, encoding="utf-8")

        # Historical mistake red test 2: non-whitelist PPTX font run MUST trigger DISALLOWED_FONT_FAMILY
        pptx_p = proj / "figure_editable.pptx"
        prs = Presentation(str(pptx_p))
        for sh in prs.slides[0].shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                sh.text_frame.paragraphs[0].runs[0].font.name = "Comic Sans MS"
                break
        prs.save(str(pptx_p))
        rep_bad_pptx = audit_figure_project(proj, journal_preset="nature_double", base_dir=EXAMPLES)
        assert "DISALLOWED_FONT_FAMILY" in {i["code"] for i in rep_bad_pptx["issues"]}, rep_bad_pptx["issues"]
    print("PASS test_p81_font_whitelist_ssot_and_disallowed_font_audit_gate")


def test_p82_nonsquare_framing_and_blender_aspect_oracle() -> None:
    # 1. Version gate: v1.0.0 rejects non-square resolution, v1.1.0 accepts [960, 384] and rejects extreme aspect
    ir_10 = _load_example("electrocatalysis_nanosheet")
    ir_10["scene_groups"][0]["camera"]["resolution"] = [640, 320]
    errs_10 = validate_ir_v1(ir_10, base_dir=EXAMPLES)
    assert any("non-square" in e for e in errs_10), errs_10

    ir_11 = _load_example("targeted_lnp_mechanism")
    assert validate_ir_v1(ir_11, base_dir=EXAMPLES) == []
    ir_11_ext = copy.deepcopy(ir_11)
    ir_11_ext["scene_groups"][1]["camera"]["resolution"] = [1024, 128]  # 8:1 > 4:1 limit
    errs_ext = validate_ir_v1(ir_11_ext, base_dir=EXAMPLES)
    assert any("aspect ratio" in e for e in errs_ext), errs_ext

    # 2. chrome.py asset_fit='fill' respects real wide aspect instead of locking 1:1 square
    wide_node = {"node_id": "n_w", "kind": "scene_group", "x_mm": 0.0, "y_mm": 0.0, "w_mm": 80.0, "h_mm": 34.0, "label": "Wide"}
    ch_3d = resolve_node_chrome(wide_node, "nature", 2, "schematic", camera_aspect=2.5, is_vector=False)
    _, _, iw3, ih3 = ch_3d["img_rect"]
    assert abs((iw3 / ih3) - 2.5) < 1e-3 and iw3 > 55.0, ch_3d["img_rect"]
    ch_2d = resolve_node_chrome(wide_node, "nature", 2, "schematic", camera_aspect=1.0, is_vector=True)
    _, _, iw2, ih2 = ch_2d["img_rect"]
    assert iw2 > 75.0 and iw2 / ih2 > 2.5, ch_2d["img_rect"]

    # 3. Independent Blender Cycles non-square [320, 160] anchor projection oracle (2:1 aspect)
    import trimesh

    with tempfile.TemporaryDirectory(prefix="scifig_p8_oracle_") as td:
        tmp = Path(td)
        mesh = trimesh.creation.icosphere(subdivisions=2, radius=0.6)
        glb = tmp / "sp.glb"
        trimesh.Scene([mesh]).export(str(glb))
        cam = {"eye": [2.4, -3.1, 1.3], "target": [0.0, 0.0, 0.0], "up": [0.0, 0.0, 1.0], "fov_deg": 32.0, "resolution": [320, 160]}
        probes = {"p_center": [0.0, 0.0, 0.0], "p_right": [0.85, 0.15, 0.25], "p_left": [-0.75, -0.10, -0.20]}
        out_png = tmp / "wide.png"
        r = render_with_blender_cpu(glb, cam, out_png, samples=4, probe_points_3d=probes)
        assert r["exit_code"] == 0, r
        for pk, pt in probes.items():
            u_m, v_m, _, _ = project_anchor_to_uv(pt, None, cam)
            u_b, v_b, _ = r["probe_uvs"][pk]
            err = max(abs(u_m - u_b), abs(v_m - v_b))
            assert err <= 0.002, f"Non-square Blender oracle mismatch on {pk}: math={(u_m, v_m)} blender={(u_b, v_b)}"
    print("PASS test_p82_nonsquare_framing_and_blender_aspect_oracle")


def test_p83_modality_layout_decoupling_and_presets() -> None:
    # 1. Flagship IR resolves to distinct 3D vs 2.5D canvases, panel sizes, zoom_box_uv, and callout offsets
    ir_3d = _load_example("targeted_lnp_mechanism")
    ir_25d = copy.deepcopy(ir_3d)
    ir_25d["visual_direction"]["modality"] = "2.5d"
    eff_3d = resolve_ssot_layout(ir_3d)
    eff_25d = resolve_ssot_layout(ir_25d)
    assert eff_3d["meta"]["canvas_mm"] == {"width": 183.0, "height": 109.0}
    assert eff_25d["meta"]["canvas_mm"] == {"width": 183.0, "height": 95.0}
    h_3d = next(n["h_mm"] for n in eff_3d["layout"]["nodes"] if n["node_id"] == "node_hero")
    h_25d = next(n["h_mm"] for n in eff_25d["layout"]["nodes"] if n["node_id"] == "node_hero")
    assert h_3d > h_25d, (h_3d, h_25d)

    # 2. user_overrides MUST take precedence over modality_overrides
    ir_uov = copy.deepcopy(ir_25d)
    ir_uov["edit_state"]["user_overrides"] = {"node_hero": {"h_mm": 77.0}}
    for n in ir_uov["layout"]["nodes"]:
        if n["node_id"] == "node_hero":
            n["h_mm"] = 77.0
    eff_uov = resolve_ssot_layout(ir_uov)
    h_uov = next(n["h_mm"] for n in eff_uov["layout"]["nodes"] if n["node_id"] == "node_hero")
    assert h_uov == 77.0, f"modality_overrides clobbered user_overrides: {h_uov}"

    # 3. Validator rejects unknown IDs in modality_overrides & v1.0.0 feature gate
    ir_bad_ov = copy.deepcopy(ir_3d)
    ir_bad_ov["layout"]["modality_overrides"]["vector"]["nodes"].append({"node_id": "node_ghost", "w_mm": 50.0})
    errs_ov = validate_ir_v1(ir_bad_ov, base_dir=EXAMPLES)
    assert any("MODALITY_OVERRIDE" in e for e in errs_ov), errs_ov

    # 4. Modality-aware presets produce distinct 3D vs 2.5D dimensions + valid camera resolutions
    for preset in LAYOUT_PRESETS:
        l3 = generate_layout_preset(preset, width_mm=183.0, n_panels=4, modality="hybrid_3d", font_family="Arial")
        l2 = generate_layout_preset(preset, width_mm=183.0, n_panels=4, modality="2.5d", font_family="Times New Roman")
        assert l3["canvas_mm"]["height"] != l2["canvas_mm"]["height"], f"{preset} identical across 3D and 2.5D"
        assert l2["font_family"] == "Times New Roman"
        assert l3["recommended_camera_resolutions"], preset
        for _, res in l3["recommended_camera_resolutions"].items():
            assert 256 <= res[0] <= 1280 and 256 <= res[1] <= 1280
    print("PASS test_p83_modality_layout_decoupling_and_presets")


def test_p84_science_tnr_inline_headers_vertical_arrows_legend_and_no_double_shadow() -> None:
    # 1. Science profile + Times New Roman + inline top headers (sublabel="") passes science_double (<=175 mm)
    with tempfile.TemporaryDirectory(prefix="scifig_p8_sci_") as td:
        proj = Path(td) / "science_tnr.project"
        ir = _load_example("targeted_lnp_mechanism")
        ir["meta"]["style_profile"] = "science"
        ir["meta"]["font_family"] = "Times New Roman"
        ir["meta"]["target_venue"] = "science_double"
        ir["visual_direction"]["modality"] = "2.5d"
        ir["layout"]["modality_overrides"]["vector"]["canvas_mm"] = {"width": 175.0, "height": 95.0}
        for n in ir["layout"]["nodes"]:
            if n["node_id"] == "node_title":
                n["w_mm"] = 168.0
            elif n["kind"] == "scene_group":
                n["style"] = {"asset_fit": "fill"}
                n["sublabel"] = ""
        for np_ov in ir["layout"]["modality_overrides"]["vector"]["nodes"]:
            if np_ov["node_id"] == "node_hero":
                np_ov["w_mm"] = 78.0
            elif np_ov["node_id"] in ("node_zoom_bilayer", "node_escape"):
                np_ov["x_mm"] = 93.0
                np_ov["w_mm"] = 78.5
            elif np_ov["node_id"] == "node_formula":
                np_ov["x_mm"] = 97.0
                np_ov["w_mm"] = 70.5
            elif np_ov["node_id"] == "node_legend":
                np_ov["w_mm"] = 168.0

        compile_figure_v1(ir, proj, backend_tag="vector2d", base_dir=EXAMPLES, allow_extensions=True)
        export_figure_project(proj, formats=("pdf", "png"), dpi=300)
        rep = audit_figure_project(proj, journal_preset="science_double", base_dir=EXAMPLES)
        assert rep["overall_status"] == "PASS" and rep["summary"]["errors"] == 0 and rep["summary"]["warnings"] == 0, rep
        assert rep["metrics"]["publication"]["observed_font_families"] == ["Times New Roman"], rep["metrics"]["publication"]

        svg_root = ET.fromstring((proj / "figure_editable.svg").read_text(encoding="utf-8"))
        # Verify vertical connector is dead-straight (x1 == x2)
        v_arrow_g = next((e for e in svg_root.iter() if e.get("id") == "conn_to_formula"), None)
        assert v_arrow_g is not None, "Missing vertical connector conn_to_formula"
        v_arrow = next((e for e in v_arrow_g if e.tag.endswith("line")), v_arrow_g)
        assert abs(float(v_arrow.get("x1")) - float(v_arrow.get("x2"))) < 1e-4, v_arrow.attrib

        # Verify formatted scientific legend labels (not raw lowercase snake_case)
        all_txt = " ".join("".join(el.itertext()) for el in svg_root.iter() if el.tag.endswith("text"))
        assert "LNP lipid" in all_txt and "mRNA cargo" in all_txt and "Targeting ligand" in all_txt, all_txt

    # 2. membrane_bilayer in 2.5d MUST NOT emit duplicate grey floor ellipses
    ir_mem = _load_example("mrna_lnp_delivery")
    grp_mem = next(g for g in ir_mem["scene_groups"] if g["group_id"] == "grp_membrane")
    obj_map = {o["object_id"]: o for o in ir_mem["geometry_nodes"]}
    svg_mem = render_svg_vector2d(
        grp_mem, obj_map, ir_mem["visual_direction"]["color_semantics"], 0.0, 0.0, 65.0, 24.0, modality="2.5d"
    )
    ellipses = [e for e in svg_mem.iter() if e.tag.endswith("ellipse")]
    assert len(ellipses) == 0, f"Unexpected floor shadow ellipse(s) on 2.5D membrane_bilayer: {len(ellipses)}"
    print("PASS test_p84_science_tnr_inline_headers_vertical_arrows_legend_and_no_double_shadow")


def test_p85_nonsquare_2d_anchors_and_camera_square_guard() -> None:
    import math

    # 1. Non-square 2D anchor ground truth across core_shell_cutaway, particle_array, hierarchical_porous,
    #    nanosheet_wrinkled, membrane_bilayer, and coupled interface on a wide 80x30 mm box
    pw, ph = 80.0, 30.0
    ir_elec = _load_example("electrocatalysis_nanosheet")
    obj_elec = {o["object_id"]: o for o in ir_elec["geometry_nodes"]}
    cols_elec = ir_elec["visual_direction"]["color_semantics"]

    # particle_array: projected tip anchor MUST land on an actual drawn SVG particle rod
    grp_cu = next(g for g in ir_elec["scene_groups"] if g["group_id"] == "grp_cu_array")
    anc_cu = next(a for a in ir_elec["anchors"] if a["group_id"] == "grp_cu_array")
    svg_cu = render_svg_vector2d(grp_cu, obj_elec, cols_elec, 0.0, 0.0, pw, ph, modality="2.5d")
    u_cu, v_cu = project_anchor_vector2d(anc_cu, grp_cu, obj_elec, modality="2.5d", panel_size_mm=(pw, ph))
    ax_cu, ay_cu = u_cu * pw, v_cu * ph
    rod_rects = [e for e in svg_cu.iter() if e.get("data-particle") == "1" and e.tag.endswith("rect")]
    assert rod_rects, "Expected drawn particle_array rods"
    hit_rod = any(
        float(r.get("x")) - 0.3 <= ax_cu <= float(r.get("x")) + float(r.get("width")) + 0.3
        and abs(ay_cu - float(r.get("y"))) <= 0.6
        for r in rod_rects
    )
    assert hit_rod, f"particle_array wide-panel anchor ({ax_cu:.2f}, {ay_cu:.2f}) missed all drawn rods"

    # core_shell_cutaway: projected shell rim anchor MUST land inside drawn shell ring (not stretched to x=70)
    ir_ms = _load_example("fe3o4_lif_multiscale")
    obj_ms = {o["object_id"]: o for o in ir_ms["geometry_nodes"]}
    cols_ms = ir_ms["visual_direction"]["color_semantics"]
    grp_cs = next(g for g in ir_ms["scene_groups"] if g["group_id"] == "grp_step2")
    anc_rim = next(a for a in ir_ms["anchors"] if a["anchor_id"] == "anc_shell_left")
    svg_cs = render_svg_vector2d(grp_cs, obj_ms, cols_ms, 0.0, 0.0, pw, ph, modality="2.5d")
    u_cs, v_cs = project_anchor_vector2d(anc_rim, grp_cs, obj_ms, modality="2.5d", panel_size_mm=(pw, ph))
    ax_cs, ay_cs = u_cs * pw, v_cs * ph
    shell_el = next(e for e in svg_cs.iter() if e.get("data-core-shell") == "shell")
    core_el = next(e for e in svg_cs.iter() if e.get("data-core-shell") == "core")
    dist_cs = math.hypot(ax_cs - float(shell_el.get("cx")), ay_cs - float(shell_el.get("cy")))
    assert float(core_el.get("r")) <= dist_cs <= float(shell_el.get("r")) + 0.25, (
        f"core_shell wide-panel rim anchor dist={dist_cs:.3f} outside [{core_el.get('r')}, {shell_el.get('r')}]"
    )

    # coupled interface core_shell_cutaway: anchor lands directly on drawn coupled core center
    grp_if = next(g for g in ir_ms["scene_groups"] if g["group_id"] == "grp_step3_iface")
    anc_if = next(a for a in ir_ms["anchors"] if a["anchor_id"] == "anc_iface_particle_core")
    svg_if = render_svg_vector2d(grp_if, obj_ms, cols_ms, 0.0, 0.0, pw, ph, modality="2.5d")
    u_if, v_if = project_anchor_vector2d(anc_if, grp_if, obj_ms, modality="2.5d", panel_size_mm=(pw, ph))
    core_if = next(e for e in svg_if.iter() if e.get("data-core-shell") == "core")
    assert math.hypot(u_if * pw - float(core_if.get("cx")), v_if * ph - float(core_if.get("cy"))) < 0.2, (
        u_if * pw, v_if * ph, core_if.attrib
    )

    # 2. Non-square 3D camera + asset_fit='square' / legacy_card MUST fail validation & never distort in chrome.py
    ir_nsq = _load_example("targeted_lnp_mechanism")
    for n in ir_nsq["layout"]["nodes"]:
        if n["node_id"] == "node_zoom_bilayer":
            n["style"]["asset_fit"] = "square"
    errs_nsq = validate_ir_v1(ir_nsq, base_dir=EXAMPLES)
    assert any("CAMERA_ASPECT_REQUIRES_FILL" in e for e in errs_nsq), errs_nsq

    wide_node = {"node_id": "n_sq", "kind": "scene_group", "x_mm": 0.0, "y_mm": 0.0, "w_mm": 60.0, "h_mm": 40.0, "style": {"asset_fit": "square"}}
    ch_sq = resolve_node_chrome(wide_node, "legacy_card", 1, "schematic", camera_aspect=2.5, is_vector=False)
    _, _, iw_sq, ih_sq = ch_sq["img_rect"]
    assert abs((iw_sq / ih_sq) - 2.5) < 1e-3, f"Non-square 3D img_rect distorted in square mode: {ch_sq['img_rect']}"

    # 3. ssot.py v1.0.0 backward compat: explicit empty sublabel still fills entity formula in 1.0.0, suppressed in 1.1.0
    ir_10_empty = copy.deepcopy(ir_elec)
    ir_10_empty["layout"]["nodes"][0]["sublabel"] = ""
    eff_10 = resolve_ssot_layout(ir_10_empty)
    assert eff_10["layout"]["nodes"][0]["sublabel"] != "", "v1.0.0 empty sublabel must still synthesize entity formula"
    ir_11_empty = copy.deepcopy(_load_example("targeted_lnp_mechanism"))
    for n in ir_11_empty["layout"]["nodes"]:
        if n["node_id"] == "node_hero":
            n["sublabel"] = ""
    eff_11 = resolve_ssot_layout(ir_11_empty)
    hero_11 = next(n for n in eff_11["layout"]["nodes"] if n["node_id"] == "node_hero")
    assert hero_11["sublabel"] == "", "v1.1.0 explicit empty sublabel must remain empty"
    print("PASS test_p85_nonsquare_2d_anchors_and_camera_square_guard")


if __name__ == "__main__":
    test_p81_font_whitelist_ssot_and_disallowed_font_audit_gate()
    test_p82_nonsquare_framing_and_blender_aspect_oracle()
    test_p83_modality_layout_decoupling_and_presets()
    test_p84_science_tnr_inline_headers_vertical_arrows_legend_and_no_double_shadow()
    test_p85_nonsquare_2d_anchors_and_camera_square_guard()
    print("\nALL PHASE 8 TYPOGRAPHY, LAYOUT & MODAL-DECOUPLING TESTS PASSED!")
