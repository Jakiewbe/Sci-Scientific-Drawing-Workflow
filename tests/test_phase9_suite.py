"""Phase 9 Regression & Aesthetic Engine Suite:
- P9.1: advanced_materials profile, chrome='loupe', evidence_display='none' (zero UI buttons + metadata preserved), exact tangent zoom_inset
- P9.2: studio_dome lookdev (calibrated_materials / stylized_matte / editorial_bio) + RED tests for v3.0 blowout & v3.1 dark underexposure
- P9.3: Non-templated presets (hero_loupe_band, cycle_plus_profile, science_infographic, include_legend=False) + band_alignment & energy_profile SVG/PPTX
- P9.4: Phase 8 review polish (modality_overrides CAMERA_ASPECT_REQUIRES_FILL, non-square 3D -> blender routing, aspect-aware fallback PPI)
- P9.5: Native Materials v3 flagship (out_perovskite_materials_v3.project) strict Nature double-column audit + calibrated luminance + vector_2d parity
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.lookdev import LOOKDEV_PRESETS, resolve_lookdev
from sci_fig.compositor.chrome import resolve_node_chrome
from sci_fig.compositor.compiler import _resolve_group_preferred_backend, compile_figure_v1
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.layout.presets import LAYOUT_PRESETS, generate_layout_preset
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.render_audit import audit_single_render_png

EXAMPLES = ROOT / "examples"


def _load_example(name: str) -> dict:
    return json.loads((EXAMPLES / f"{name}.figure.json").read_text(encoding="utf-8"))


def test_p91_editorial_profiles_loupe_and_evidence_none() -> None:
    # 1. Chrome SSOT for advanced_materials + loupe + evidence_display='none'
    node = {
        "node_id": "n_loupe",
        "kind": "scene_group",
        "x_mm": 98.0,
        "y_mm": 4.0,
        "w_mm": 54.0,
        "h_mm": 51.0,
        "style": {"chrome": "loupe", "evidence_display": "none", "label_position": "none", "asset_fit": "fill"},
    }
    ch = resolve_node_chrome(node, "advanced_materials", 2, "schematic", camera_aspect=1.0, is_vector=False)
    assert ch["ev_badge_bbox"] is None, "evidence_display='none' must emit zero badge bbox"
    assert ch["loupe_circle"] is not None, "chrome='loupe' must compute exact circular magnifier geometry"
    lcx, lcy, lr = ch["loupe_circle"]
    assert 15.0 < lr < 26.0, ch["loupe_circle"]

    # 2. Compile a minimal hybrid 2D figure using advanced_materials + loupe + zoom_inset + evidence_display='none'
    ir = copy.deepcopy(_load_example("perovskite_materials_v3"))
    ir["visual_direction"]["modality"] = "vector_2d"
    with tempfile.TemporaryDirectory(prefix="scifig_p91_") as td:
        pdir = Path(td) / "proj"
        compile_figure_v1(ir, pdir, backend_tag="vector2d", base_dir=EXAMPLES, allow_extensions=True)
        svg_txt = (pdir / "figure_editable.svg").read_text(encoding="utf-8")
        # Zero UI pill badges rendered, yet data-evidence-tier stays auditable on panel nodes
        assert "ev_badge_" not in svg_txt, "evidence_display='none' must NOT render ev_badge_* UI pills"
        assert 'data-evidence-tier="schematic"' in svg_txt
        assert "loupe_clip_node_loupe" in svg_txt, "loupe chrome must emit circular clipPath"
        assert "conn_zoom_frustum" in svg_txt, "zoom_inset targeting loupe must emit optical tangent frustum"

        prs = Presentation(str(pdir / "figure_editable.pptx"))
        names = [sh.name for sh in prs.slides[0].shapes]
        assert not any(n.startswith("ev_badge_") for n in names), names
        assert "node_loupe" in names, "PPTX must contain circular loupe ring shape"
        assert "conn_zoom_ray1" in names and "conn_zoom_ray2" in names, names
        loupe_sh = next(sh for sh in prs.slides[0].shapes if sh.name == "node_loupe")
        assert loupe_sh._element.nvSpPr.cNvPr.get("descr") == "evidence-tier:schematic"

    # 3. RED TEST (Blocker 2 guard): hypothetical node MUST NOT silently pass with evidence_display='none'
    hyp_ir = copy.deepcopy(_load_example("perovskite_materials_v3"))
    hyp_ir["evidence"][0]["tier"] = "hypothetical"
    hyp_ir["scientific_entities"][0]["evidence_type"] = "hypothetical"
    hyp_ir["geometry_nodes"][0]["evidence_type"] = "hypothetical"
    hyp_ir["scientific_relations"][0]["evidence_type"] = "hypothetical"
    hyp_errs = validate_ir_v1(hyp_ir, base_dir=EXAMPLES)
    assert any("EVIDENCE_VISIBILITY" in e for e in hyp_errs), hyp_errs
    # Explicit visible evidence_display='chip' resolves the guard cleanly
    hyp_ir["layout"]["nodes"][0].setdefault("style", {})["evidence_display"] = "chip"
    assert validate_ir_v1(hyp_ir, base_dir=EXAMPLES) == []
    print("PASS test_p91_editorial_profiles_loupe_and_evidence_none")


def test_p92_studio_dome_lookdev_and_luminance_audit_red_tests() -> None:
    # 1. New lookdev presets resolve studio_dome + world_gradient + flat_angle_deg
    for pname in ("calibrated_materials", "stylized_matte", "editorial_bio"):
        assert pname in LOOKDEV_PRESETS
        ld = resolve_lookdev({"preset": pname}, None)
        assert ld is not None and ld["rig"] == "studio_dome"
        assert isinstance(ld.get("world_gradient"), list) and len(ld["world_gradient"]) >= 3
        # Ensure Rim light is off horizontal-slab mirror axis (z < 2.2)
        rim = next(l for l in ld["lights"] if "Rim" in l["name"])
        assert rim["location"][2] <= 2.2, rim
    ld_mat = resolve_lookdev({"preset": "calibrated_materials"}, None)
    assert ld_mat["flat_angle_deg"] == 32.0
    ld_sty = resolve_lookdev({"preset": "stylized_matte"}, None)
    assert ld_sty["material_defaults"]["roughness_bias"] >= 0.25 and ld_sty["material_defaults"]["coat_weight"] == 0.0

    # 2. Mechanical RED & GREEN tests for luminance audit (catching v3.0 blowout & v3.1 dark muddy renders)
    with tempfile.TemporaryDirectory(prefix="scifig_p92_") as td:
        td_p = Path(td)
        # RED TEST A: v3.0-style specular blowout (12% clipped white >0.98 on foreground)
        arr_blow = np.zeros((256, 256, 4), dtype=np.uint8)
        arr_blow[48:208, 48:208] = [130, 145, 175, 255]
        arr_blow[70:120, 70:150] = [255, 255, 255, 255]  # ~15.6% blown-out specular patch
        p_blow = td_p / "blowout.png"
        Image.fromarray(arr_blow, "RGBA").save(p_blow)
        iss_b, st_b = audit_single_render_png(p_blow, "grp_blow")
        assert any(i["code"] == "RENDER_HIGHLIGHTS_CLIPPED" for i in iss_b), (iss_b, st_b)

        # RED TEST B: v3.1-style dark underexposed render (sRGB P50 ~ 0.30, P95 ~ 0.48)
        arr_dark = np.zeros((256, 256, 4), dtype=np.uint8)
        arr_dark[48:208, 48:208] = [76, 78, 82, 255]
        p_dark = td_p / "dark.png"
        Image.fromarray(arr_dark, "RGBA").save(p_dark)
        iss_d, st_d = audit_single_render_png(p_dark, "grp_dark")
        assert any(i["code"] == "RENDER_UNDEREXPOSED" for i in iss_d), (iss_d, st_d)
        assert st_d["srgb_p50"] < 0.34

        # GREEN TEST: v3.2-style calibrated studio dome (P50 ~ 0.55, P95 ~ 0.78, clip97 = 0%)
        arr_ok = np.zeros((256, 256, 4), dtype=np.uint8)
        arr_ok[48:208, 48:208] = [138, 142, 150, 255]
        arr_ok[60:95, 60:110] = [196, 200, 206, 255]
        p_ok = td_p / "calibrated.png"
        Image.fromarray(arr_ok, "RGBA").save(p_ok)
        iss_ok, st_ok = audit_single_render_png(p_ok, "grp_ok")
        assert not [i for i in iss_ok if i["code"] in ("RENDER_OVEREXPOSED", "RENDER_HIGHLIGHTS_CLIPPED", "RENDER_UNDEREXPOSED")], (iss_ok, st_ok)
        assert 0.45 <= st_ok["srgb_p50"] <= 0.65 and st_ok["clipped_white_ratio"] == 0.0
    print("PASS test_p92_studio_dome_lookdev_and_luminance_audit_red_tests")


def test_p93_non_templated_presets_and_physics_plots_svg_pptx() -> None:
    # 1. All presets distinct, non-overlapping, in-canvas, including include_legend=False
    sigs = set()
    for preset in LAYOUT_PRESETS:
        for inc_leg in (False, True):
            lay = generate_layout_preset(preset, width_mm=183.0, n_panels=3, include_legend=inc_leg, style_profile="advanced_materials")
            w_c, h_c = lay["canvas_mm"]["width"], lay["canvas_mm"]["height"]
            boxes = []
            for n in lay["nodes"]:
                assert 0 <= n["x_mm"] and 0 <= n["y_mm"]
                assert n["x_mm"] + n["w_mm"] <= w_c + 1e-6
                assert n["y_mm"] + n["h_mm"] <= h_c + 1e-6
                boxes.append((round(n["x_mm"], 1), round(n["y_mm"], 1), round(n["w_mm"], 1), round(n["h_mm"], 1)))
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    x1, y1, w1, h1 = boxes[i]
                    x2, y2, w2, h2 = boxes[j]
                    assert (x1 + w1 <= x2 + 1e-6 or x2 + w2 <= x1 + 1e-6 or y1 + h1 <= y2 + 1e-6 or y2 + h2 <= y1 + 1e-6), f"{preset} overlap"
            if not inc_leg:
                assert not any(n["kind"] == "legend" for n in lay["nodes"])
                sigs.add(tuple(boxes))
    assert len(sigs) == len(LAYOUT_PRESETS), "Every layout preset must have a unique compositional skeleton"

    # 2. Native energy_profile + band_alignment compile cleanly to SVG + editable PPTX
    ir = {
        "ir_version": "1.1.0",
        "meta": {
            "figure_id": "test_physics_plots",
            "title": "Band Alignment and Free Energy Profile",
            "style_profile": "advanced_materials",
            "font_family": "Arial",
            "canvas_mm": {"width": 183.0, "height": 72.0},
            "dpi": 300,
        },
        "scientific_entities": [
            {"id": "e1", "name": "Bands", "kind": "electronic", "evidence_type": "schematic", "evidence_ref": "ev1"},
            {"id": "e2", "name": "Profile", "kind": "thermodynamic", "evidence_type": "schematic", "evidence_ref": "ev1"},
        ],
        "scientific_relations": [],
        "evidence": [{"id": "ev1", "tier": "schematic", "source": "Test quantitative physics plots"}],
        "visual_direction": {"modality": "vector_2d", "narrative_flow": "side_by_side", "color_semantics": {"accent": "#B8381E"}},
        "geometry_nodes": [
            {"object_id": "o_ba", "entity_id": "e1", "generator": "band_alignment", "params": {}, "seed": 1, "evidence_type": "schematic"},
            {"object_id": "o_ep", "entity_id": "e2", "generator": "energy_profile", "params": {}, "seed": 1, "evidence_type": "schematic"},
        ],
        "scene_groups": [
            {"group_id": "g_ba", "member_object_ids": ["o_ba"], "render_granularity": "asset", "camera": {"eye": [0, -2, 0], "target": [0, 0, 0], "up": [0, 0, 1], "fov_deg": 32, "resolution": [600, 400]}},
            {"group_id": "g_ep", "member_object_ids": ["o_ep"], "render_granularity": "asset", "camera": {"eye": [0, -2, 0], "target": [0, 0, 0], "up": [0, 0, 1], "fov_deg": 32, "resolution": [600, 400]}},
        ],
        "anchors": [
            {"anchor_id": "anc_ba_eg", "group_id": "g_ba", "object_id": "o_ba", "local_3d": [0.52, 0.45, 0.0]},
            {"anchor_id": "anc_ep_ts", "group_id": "g_ep", "object_id": "o_ep", "local_3d": [0.40, 0.35, 0.0]},
        ],
        "layout": {
            "nodes": [
                {"node_id": "n_ba", "kind": "scene_group", "ref_id": "g_ba", "x_mm": 4.0, "y_mm": 4.0, "w_mm": 86.0, "h_mm": 64.0},
                {"node_id": "n_ep", "kind": "scene_group", "ref_id": "g_ep", "x_mm": 94.0, "y_mm": 4.0, "w_mm": 85.0, "h_mm": 64.0},
            ],
            "connectors": [],
            "annotations": [
                {"annotation_id": "ann_ba", "anchor_id": "anc_ba_eg", "text": "Eg", "offset_mm": [10.0, -8.0]},
                {"annotation_id": "ann_ep", "anchor_id": "anc_ep_ts", "text": "TS", "offset_mm": [10.0, -8.0]},
            ],
        },
        "constraints": {"hard": {"min_font_pt": 7.0, "forbid_text_overlap": True, "require_evidence_tagging": True, "forbid_hypothetical_overclaim": True}, "soft": {}},
        "provenance": {"engine_version": "0.2.0", "journal_ai_policy_notice": "test"},
        "edit_state": {"locked_objects": [], "user_overrides": {}, "render_cache": {}},
    }
    # RED TEST: band_alignment rejects inverted cb <= vb
    bad_band = copy.deepcopy(ir)
    bad_band["geometry_nodes"][0]["params"] = {"layers": [{"name": "Bad", "kind": "semiconductor", "cb": -6.0, "vb": -4.0}]}
    assert any("cb" in e and "vb" in e for e in validate_ir_v1(bad_band)), validate_ir_v1(bad_band)

    with tempfile.TemporaryDirectory(prefix="scifig_p93_") as td:
        pdir = Path(td) / "plots"
        res = compile_figure_v1(ir, pdir, backend_tag="vector2d")
        assert "anc_ba_eg" in res["anchor_canvas_mm"] and "anc_ep_ts" in res["anchor_canvas_mm"]
        svg_txt = (pdir / "figure_editable.svg").read_text(encoding="utf-8")
        assert "linearGradient" in svg_txt and "Energy (eV)" in svg_txt and "Reaction coordinate" in svg_txt
        prs = Presentation(str(pdir / "figure_editable.pptx"))
        all_txt = " ".join(sh.text for sh in prs.slides[0].shapes if sh.has_text_frame)
        assert "ITO" in all_txt and "CsPbI" in all_txt and "Reaction coordinate" in all_txt
    print("PASS test_p93_non_templated_presets_and_physics_plots_svg_pptx")


def test_p94_phase8_review_polish_guards() -> None:
    # 1. modality_overrides['3d'] forcing asset_fit='square' on non-square camera MUST fail CAMERA_ASPECT_REQUIRES_FILL
    ir = copy.deepcopy(_load_example("perovskite_materials_v3"))
    ir["layout"]["modality_overrides"] = {
        "3d": {"nodes": [{"node_id": "node_hero", "style": {"asset_fit": "square"}}]}
    }
    errs = validate_ir_v1(ir, base_dir=EXAMPLES)
    assert any("CAMERA_ASPECT_REQUIRES_FILL" in e for e in errs), errs

    # 2. Non-square 3D camera routes 'auto' safely to 'blender' (never Jolteon vertical-FOV mismatch)
    grp = {"group_id": "g_wide", "member_object_ids": ["o1"], "camera": {"resolution": [960, 480]}}
    obj_map = {"o1": {"preferred_render_backend": "auto"}}
    assert _resolve_group_preferred_backend(grp, obj_map, "auto") == "blender"
    print("PASS test_p94_phase8_review_polish_guards")


def test_p95_native_materials_v3_flagship_audit_and_hybrid_vector() -> None:
    from sci_fig.export.publication import export_figure_project

    proj = EXAMPLES / "out_perovskite_materials_v3.project"
    has_local_renders = (
        (proj / "figure_editable.svg").is_file()
        and (proj / "assets").is_dir()
        and any((proj / "assets").glob("*.png"))
        and (proj / "exports" / "export_manifest.json").is_file()
    )
    if has_local_renders:
        _assert_flagship_project(proj)
    else:
        # Fresh git checkout where gitignored assets/ & exports/ are absent: build & export hermetically
        ir = _load_example("perovskite_materials_v3")
        with tempfile.TemporaryDirectory(prefix="scifig_p95_") as td:
            tproj = Path(td) / "out_perovskite_materials_v3.project"
            compile_figure_v1(ir, tproj, backend_tag="auto", render_params={"samples": 16}, base_dir=EXAMPLES, allow_extensions=True)
            export_figure_project(tproj, formats=("pdf", "png"), dpi=300)
            _assert_flagship_project(tproj)
    print("PASS test_p95_native_materials_v3_flagship_audit_and_hybrid_vector")


def _assert_flagship_project(proj: Path) -> None:
    report = audit_figure_project(proj, journal_preset="nature_double")
    assert report["overall_status"] == "PASS" and report["summary"]["errors"] == 0 and report["summary"]["warnings"] == 0, json.dumps(report["issues"], indent=2)
    pub = report["metrics"]["publication"]
    assert pub["observed_font_families"] == ["Arial"], pub["observed_font_families"]
    # Verify calibrated luminance telemetry on both 3D groups (no blowout, no muddy dark!)
    g_stats = report["metrics"]["render"]["groups"]
    assert "grp_device" in g_stats and "grp_crystal" in g_stats
    assert "grp_bands" not in g_stats, "Pure-2D band_alignment group must render natively as vector, not raster"
    for gid in ("grp_device", "grp_crystal"):
        st = g_stats[gid]
        assert st["clipped_white_ratio"] < 0.05, (gid, st)
        assert st["srgb_p50"] >= 0.40, (gid, st)
    # Verify PPTX machine-auditable evidence metadata survives evidence_display='none' across raster, loupe & vector panels
    prs = Presentation(str(proj / "figure_editable.pptx"))
    descrs = {}
    for sh in prs.slides[0].shapes:
        c_nv = sh._element.find(".//{http://schemas.openxmlformats.org/presentationml/2006/main}cNvPr")
        if c_nv is not None and c_nv.get("descr"):
            descrs[sh.name] = c_nv.get("descr")
    for expected_name in ("badge_node_hero", "badge_node_loupe", "badge_node_bands", "asset_grp_device", "node_loupe"):
        assert descrs.get(expected_name) == "evidence-tier:schematic", (expected_name, descrs)
    # Verify PPTX loupe picture carries native ellipse clipping (matches SVG clipPath)
    loupe_pic = next(sh for sh in prs.slides[0].shapes if sh.name == "asset_grp_crystal")
    prst_el = loupe_pic._element.spPr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}prstGeom")
    assert prst_el is not None and prst_el.get("prst") == "ellipse", "PPTX loupe picture must clip as ellipse"


if __name__ == "__main__":
    test_p91_editorial_profiles_loupe_and_evidence_none()
    test_p92_studio_dome_lookdev_and_luminance_audit_red_tests()
    test_p93_non_templated_presets_and_physics_plots_svg_pptx()
    test_p94_phase8_review_polish_guards()
    test_p95_native_materials_v3_flagship_audit_and_hybrid_vector()
    print("\nALL PHASE 9 SUITE TESTS PASSED (5/5)!")
