"""Phase 17C unit & real-Blender integration tests:
- chem_text math italic/subscript rules + negative guards (sample_a, *COOH untouched)
- Rotated SVG & PPTX y-axis rich-text parity in energy_profile & band_alignment
- Validator physical scale_bar perspective prohibition & schematic_overlay evidence guards
- Real Blender Cycles scene.ray_cast occlusion for occluded_path (solid visible + dashed occluded in SVG & PPTX)
- dimension_line, surface_path, crop_node_id inheritance & SVG/PPTX parity + draft audit rejection
"""
from __future__ import annotations

import copy
import json
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET

from PIL import Image
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.render_engines import shutdown_persistent_workers
from sci_fig.compositor.chem_text import parse_chem_runs, parse_rich_runs, strip_rich_markup
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.layout_guard import estimate_text_bbox_mm
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.critique import audit_figure_project


@contextmanager
def temp_project():
    out = Path(tempfile.gettempdir()) / f"scifig_17c_{uuid4().hex}"
    out.mkdir()
    try:
        yield out
    finally:
        shutil.rmtree(out, ignore_errors=True)


def _base_3d_ir(projection: str = "perspective") -> dict:
    cam = {
        "eye": [0.0, -3.8, 1.3],
        "target": [0.0, 0.0, 0.35],
        "up": [0.0, 0.0, 1.0],
        "fov_deg": 32.0,
        "resolution": [320, 240],
    }
    if projection != "perspective":
        cam["projection"] = projection
    return {
        "ir_version": "1.1.0",
        "meta": {
            "figure_id": "phase17c_test",
            "title": "Phase 17C Overlays",
            "target_venue": "nature_double",
            "style_profile": "advanced_materials",
            "canvas_mm": {"width": 170.0, "height": 85.0},
            "dpi": 300,
        },
        "scientific_entities": [
            {"id": "e_cell", "name": "LiF | Li", "kind": "material", "evidence_type": "schematic"},
        ],
        "scientific_relations": [],
        "evidence": [{"id": "ev_1", "tier": "schematic", "source": "Illustrative Phase 17C test"}],
        "visual_direction": {
            "narrative_flow": "left_to_right",
            "modality": "hybrid_3d",
            "abstraction_level": "detail",
            "color_semantics": {
                "li": "#CBD5E1",
                "lif": "#14B8A6",
                "se": "#D6D3D1",
                "ion": "#D97706",
            },
            "lookdev": {"preset": "calibrated_materials"},
        },
        "geometry_nodes": [
            {
                "object_id": "stack",
                "entity_id": "e_cell",
                "generator": "blender_layered_stack",
                "evidence_type": "schematic",
                "seed": 17,
                "params": {
                    "width": 1.6,
                    "depth": 1.2,
                    "layers": [
                        {"id": "Li", "thickness": 0.28, "color_key": "li", "material_preset": "brushed_metal"},
                        {"id": "LiF", "thickness": 0.06, "color_key": "lif", "material_preset": "matte_ceramic"},
                        {"id": "SE", "thickness": 0.36, "color_key": "se", "material_preset": "matte_ceramic"},
                    ],
                },
                "modifiers": [{"type": "bevel", "width": 0.008, "segments": 2}],
            }
        ],
        "scene_groups": [
            {
                "group_id": "g_main",
                "render_granularity": "scene_group",
                "member_object_ids": ["stack"],
                "camera": cam,
                "lighting": {"rig": "studio_dome"},
            }
        ],
        "layout": {
            "nodes": [
                {
                    "node_id": "n_main",
                    "kind": "scene_group",
                    "ref_id": "g_main",
                    "entity_id": "e_cell",
                    "x_mm": 6.0,
                    "y_mm": 6.0,
                    "w_mm": 88.0,
                    "h_mm": 66.0,
                    "label": "a",
                },
                {
                    "node_id": "n_crop",
                    "kind": "scene_group",
                    "ref_id": "g_main",
                    "entity_id": "e_cell",
                    "x_mm": 104.0,
                    "y_mm": 10.0,
                    "w_mm": 58.0,
                    "h_mm": 58.0,
                    "label": "b",
                },
            ],
            "connectors": [
                {
                    "connector_id": "c_crop",
                    "from_node_id": "n_main",
                    "to_node_id": "n_crop",
                    "style": "zoom_inset",
                    "crop_source": True,
                    "zoom_box_uv": [0.25, 0.25, 0.75, 0.75],
                }
            ],
            "projected_overlays": [],
            "annotations": [],
        },
        "anchors": [],
        "constraints": {"hard": {"min_font_pt": 6.0}, "soft": {}},
        "provenance": {},
        "edit_state": {"locked_objects": [], "user_overrides": {}, "render_cache": {}},
    }


def _fake_3d_render(group, obj_map, ent_map, ev_map, colors, out_png):
    w, h = group["camera"]["resolution"]
    Image.new("RGBA", (w, h), (220, 228, 236, 255)).save(out_png)
    return {"render": {"exit_code": 0, "quality": "publication", "samples": 20}}


class TypographyAndPlotsTests(unittest.TestCase):
    def test_rich_text_math_and_negative_guards(self):
        # Math italic + single/braced subscripts
        self.assertEqual(parse_rich_runs("$E_a$ (eV)"), [("E", "normal", True), ("a", "sub", False), (" (eV)", "normal", False)])
        self.assertEqual(
            parse_rich_runs(r"$\Delta E_a$ = −0.34 eV"),
            [("Δ ", "normal", False), ("E", "normal", True), ("a", "sub", False), (" = −0.34 eV", "normal", False)],
        )
        self.assertEqual(parse_rich_runs("$J_{sc}$"), [("J", "normal", True), ("sc", "sub", False)])
        self.assertEqual(parse_rich_runs(r"$\Delta G^\ddagger$"), [("Δ ", "normal", False), ("G", "normal", True), ("‡", "super", False)])
        # Legacy chemistry preserved
        self.assertEqual(parse_rich_runs("Fe_3O_4"), [("Fe", "normal", False), ("3", "sub", False), ("O", "normal", False), ("4", "sub", False)])
        self.assertEqual(parse_rich_runs("Li^+"), [("Li", "normal", False), ("+", "super", False)])
        self.assertEqual(parse_rich_runs("E_{a}"), [("E", "normal", False), ("a", "sub", False)])
        self.assertEqual(parse_chem_runs("Fe_3O_4"), [("Fe", "normal"), ("3", "sub"), ("O", "normal"), ("4", "sub")])
        # Negative guards: identifiers & catalysis adsorption sites MUST NOT be mangled
        for literal in ("sample_a", "my_var_x", "*COOH", "*OOH", "*OH", "Pt*"):
            self.assertEqual(parse_rich_runs(literal), [(literal, "normal", False)], literal)
            self.assertEqual(strip_rich_markup(literal), literal)
        # Markup stripped from bbox width estimate
        b_plain = estimate_text_bbox_mm(10.0, 10.0, "Ea (eV)", 7.0)
        b_rich = estimate_text_bbox_mm(10.0, 10.0, "$E_a$ (eV)", 7.0)
        self.assertAlmostEqual(b_plain[2] - b_plain[0], b_rich[2] - b_rich[0], places=4)

    def test_rotated_yaxis_rich_text_svg_and_pptx_parity(self):
        ir = {
            "ir_version": "1.1.0",
            "meta": {
                "figure_id": "p17c_plots",
                "title": "Plots",
                "target_venue": "nature_double",
                "style_profile": "advanced_materials",
                "canvas_mm": {"width": 170.0, "height": 78.0},
                "dpi": 300,
            },
            "scientific_entities": [
                {"id": "e1", "name": "Barrier", "kind": "process", "evidence_type": "schematic"},
                {"id": "e2", "name": "Bands", "kind": "process", "evidence_type": "schematic"},
            ],
            "scientific_relations": [],
            "evidence": [{"id": "ev_1", "tier": "schematic", "source": "Illustrative Phase 17C test"}],
            "visual_direction": {
                "narrative_flow": "left_to_right",
                "modality": "vector_2d",
                "abstraction_level": "detail",
                "color_semantics": {"c1": "#0F766E", "c2": "#2563EB"},
            },
            "geometry_nodes": [
                {
                    "object_id": "o_en",
                    "entity_id": "e1",
                    "generator": "energy_profile",
                    "evidence_type": "schematic",
                    "params": {
                        "states": ["Bulk", "*COOH", "Li"],
                        "pathways": [{"label": "sample_a", "values": [0.0, 0.28, 0.05], "color": "#0F766E"}],
                        "y_label": "$E_a$ (eV)",
                        "x_label": "Coordinate",
                    },
                },
                {
                    "object_id": "o_ba",
                    "entity_id": "e2",
                    "generator": "band_alignment",
                    "evidence_type": "schematic",
                    "params": {
                        "y_label": "E_{a} (eV)",
                        "y_range": [-2.0, -8.0],
                        "layers": [
                            {"name": "ITO", "kind": "metal", "ef": -4.7, "color": "#0F766E"},
                            {"name": "PVK", "kind": "semiconductor", "cb": -3.8, "vb": -5.5, "color": "#2563EB"},
                        ],
                    },
                },
            ],
            "scene_groups": [
                {"group_id": "g1", "render_granularity": "scene_group", "member_object_ids": ["o_en"], "camera": {"eye": [0, -1, 0], "target": [0, 0, 0], "fov_deg": 35, "resolution": [320, 320]}},
                {"group_id": "g2", "render_granularity": "scene_group", "member_object_ids": ["o_ba"], "camera": {"eye": [0, -1, 0], "target": [0, 0, 0], "fov_deg": 35, "resolution": [320, 320]}},
            ],
            "layout": {
                "nodes": [
                    {"node_id": "n1", "kind": "scene_group", "ref_id": "g1", "entity_id": "e1", "x_mm": 6, "y_mm": 6, "w_mm": 76, "h_mm": 64, "label": "a"},
                    {"node_id": "n2", "kind": "scene_group", "ref_id": "g2", "entity_id": "e2", "x_mm": 88, "y_mm": 6, "w_mm": 76, "h_mm": 64, "label": "b"},
                ],
                "connectors": [],
                "annotations": [],
            },
            "anchors": [],
            "constraints": {"hard": {"min_font_pt": 6.0}, "soft": {}},
            "provenance": {},
            "edit_state": {"locked_objects": [], "user_overrides": {}, "render_cache": {}},
        }
        with temp_project() as out:
            res = compile_figure_v1(ir, out, backend_tag="vector2d")
            svg_txt = Path(res["svg_path"]).read_text(encoding="utf-8")
            self.assertNotIn("$E_a$", svg_txt)
            self.assertNotIn("E_{a}", svg_txt)
            self.assertIn("*COOH", svg_txt)
            self.assertIn("sample_a", svg_txt)
            root = ET.fromstring(svg_txt)
            rot_texts = [el for el in root.iter() if el.tag.endswith("text") and "rotate(-90" in (el.get("transform") or "")]
            self.assertEqual(len(rot_texts), 2)
            # First y-axis ($E_a$ (eV)) must have italic E and SVG 1.1 dy subscript a
            t0_spans = list(rot_texts[0])
            self.assertTrue(any(sp.text == "E" and sp.get("font-style") == "italic" for sp in t0_spans))
            self.assertTrue(any(sp.text == "a" and sp.get("data-script") == "sub" and float(sp.get("dy", "0")) > 0 for sp in t0_spans))
            self.assertIsNone(root.find(".//{*}tspan[@baseline-shift]"))
            # Second y-axis (E_{a} (eV)) must have SVG 1.1 dy subscript a
            t1_spans = list(rot_texts[1])
            self.assertTrue(any(sp.text == "a" and sp.get("data-script") == "sub" and float(sp.get("dy", "0")) > 0 for sp in t1_spans))

            # PPTX parity: verify italic + baseline subscript runs
            prs = Presentation(res["pptx_path"])
            all_runs = [
                r
                for sh in prs.slides[0].shapes
                if sh.has_text_frame
                for p in sh.text_frame.paragraphs
                for r in p.runs
            ]
            self.assertTrue(any(r.text == "E" and r.font.italic for r in all_runs))
            self.assertTrue(any(r.text == "a" and r._r.rPr is not None and r._r.rPr.get("baseline") == "-25000" for r in all_runs))
            self.assertTrue(any("*COOH" in r.text for r in all_runs))


class OverlayValidatorAndParityTests(unittest.TestCase):
    def test_scale_bar_perspective_and_schematic_evidence_guards(self):
        ir = _base_3d_ir("perspective")
        ir["layout"]["projected_overlays"] = [
            {"overlay_id": "sb1", "kind": "scale_bar", "group_id": "g_main", "length_world": 0.4, "label": "50 nm"}
        ]
        errs = validate_ir_v1(ir)
        self.assertTrue(any("SCALE_BAR_PERSPECTIVE_FORBIDDEN" in e for e in errs), errs)

        # Adding explicit calibrated_plane makes perspective scale_bar valid
        ir["layout"]["projected_overlays"][0]["calibrated_plane"] = {"origin": [0.0, -0.6, 0.3], "axis": [1.0, 0.0, 0.0]}
        self.assertEqual(validate_ir_v1(ir), [])

        # Orthographic camera also allows scale_bar without calibrated_plane
        ir_ortho = _base_3d_ir("orthographic")
        ir_ortho["layout"]["projected_overlays"] = [
            {"overlay_id": "sb_o", "kind": "scale_bar", "group_id": "g_main", "length_world": 0.4, "label": "50 nm"}
        ]
        self.assertEqual(validate_ir_v1(ir_ortho), [])

        # schematic_overlay cannot claim data_derived or omit overlay_mode
        ir_sch = _base_3d_ir("perspective")
        ir_sch["scientific_entities"].append(
            {"id": "e_data", "name": "Crystal", "kind": "material", "evidence_type": "data_derived", "evidence_ref": "ev_data"}
        )
        ir_sch["evidence"].append(
            {"id": "ev_data", "tier": "data_derived", "source": "COD 9008667", "data_file": "data/lif_cod9008667.cif"}
        )
        ir_sch["layout"]["projected_overlays"] = [
            {
                "overlay_id": "sch_bad",
                "kind": "schematic_overlay",
                "group_id": "g_main",
                "entity_id": "e_data",
                "overlay_mode": "schematic_always_on_top",
                "points_3d": [[0, -0.5, 0.2], [0, -0.5, 0.6]],
            }
        ]
        errs_sch = validate_ir_v1(ir_sch)
        self.assertTrue(any("EVIDENCE_UPGRADE" in e for e in errs_sch), errs_sch)

        # v1.0.0 rejects projected_overlays
        ir_v1 = _base_3d_ir("perspective")
        ir_v1["ir_version"] = "1.0.0"
        ir_v1["layout"]["projected_overlays"] = [
            {"overlay_id": "sp1", "kind": "surface_path", "group_id": "g_main", "points_3d": [[0, -0.6, 0.2], [0, -0.6, 0.5]]}
        ]
        errs_v1 = validate_ir_v1(ir_v1)
        self.assertTrue(any("VERSION_FEATURE_GATE" in e for e in errs_v1), errs_v1)

    def test_crop_inheritance_dimension_line_and_svg_pptx_parity(self):
        ir = _base_3d_ir("perspective")
        ir["layout"]["projected_overlays"] = [
            {
                "overlay_id": "path_crop",
                "kind": "surface_path",
                "group_id": "g_main",
                "object_id": "stack",
                "crop_node_id": "n_crop",
                "points_3d": [[0.0, -0.6, 0.20], [0.0, -0.6, 0.35], [0.0, -0.6, 0.50]],
                "semantic_color_key": "ion",
                "label": "Li^+ path",
                "halo": True,
            },
            {
                "overlay_id": "dim_lif",
                "kind": "dimension_line",
                "group_id": "g_main",
                "object_id": "stack",
                "crop_node_id": "n_crop",
                "p0_3d": [0.15, -0.6, 0.28],
                "p1_3d": [0.15, -0.6, 0.34],
                "offset_mm": 3.0,
                "label": "~50 nm",
                "color": "#0F172A",
                "halo": True,
            },
        ]
        self.assertEqual(validate_ir_v1(ir), [])
        with temp_project() as out:
            res = compile_figure_v1(ir, out, backend_tag="blender", render_group_fn=_fake_3d_render)
            svg_root = ET.fromstring(Path(res["svg_path"]).read_text(encoding="utf-8"))
            dim_el = svg_root.find(".//*[@id='overlay_dim_lif_dim']")
            self.assertIsNotNone(dim_el)
            self.assertEqual(dim_el.get("data-arrow"), "true")
            start_head = dim_el.find(".//{*}polygon[@data-arrowhead='start']")
            end_head = dim_el.find(".//{*}polygon[@data-arrowhead='end']")
            self.assertIsNotNone(start_head)
            self.assertIsNotNone(end_head)
            sx1, sy1 = map(float, start_head.get("points").split()[0].split(","))
            sx2, sy2 = map(float, end_head.get("points").split()[0].split(","))
            # Must land inside n_crop box [104, 10, 162, 68]
            self.assertTrue(104.0 <= sx1 <= 162.0 and 10.0 <= sy1 <= 68.0, (sx1, sy1))

            prs = Presentation(res["pptx_path"])
            shapes = {sh.name: sh for sh in prs.slides[0].shapes}
            self.assertIn("overlay_path_crop_vis_0", shapes)
            self.assertIn("overlay_dim_lif_dim", shapes)
            p_dim = shapes["overlay_dim_lif_dim"]
            px0, py0 = p_dim.begin_x / 36000.0, p_dim.begin_y / 36000.0
            px1, py1 = p_dim.end_x / 36000.0, p_dim.end_y / 36000.0
            self.assertAlmostEqual(sx1, px0, delta=0.15)
            self.assertAlmostEqual(sy1, py0, delta=0.15)
            self.assertAlmostEqual(sx2, px1, delta=0.15)
            self.assertAlmostEqual(sy2, py1, delta=0.15)


class RealBlenderOcclusionAndAuditTests(unittest.TestCase):
    def tearDown(self):
        shutdown_persistent_workers()

    def test_real_blender_raycast_occlusion_and_draft_audit_gate(self):
        ir = _base_3d_ir("perspective")
        # Remove crop node so the scene stays focused and fast
        ir["layout"]["nodes"] = [ir["layout"]["nodes"][0]]
        ir["layout"]["connectors"] = []
        ir["meta"]["canvas_mm"] = {"width": 100.0, "height": 78.0}
        # Path starts in front of the slab (y=-0.95, visible), passes BEHIND the opaque slab
        # (y=+0.85, occluded by the slab at y in [-0.6, 0.6]), and emerges in front again (y=-0.95)
        ir["layout"]["projected_overlays"] = [
            {
                "overlay_id": "ion_occ",
                "kind": "occluded_path",
                "group_id": "g_main",
                "object_id": "stack",
                "points_3d": [
                    [-0.45, -0.95, 0.35],
                    [0.0, 0.85, 0.35],
                    [0.45, -0.95, 0.35],
                ],
                "occluded_style": "dashed",
                "occluded_opacity": 0.45,
                "semantic_color_key": "ion",
                "label": "Li^+",
                "halo": True,
            },
            {
                "overlay_id": "dim_stack",
                "kind": "dimension_line",
                "group_id": "g_main",
                "object_id": "stack",
                "p0_3d": [0.8, -0.6, 0.0],
                "p1_3d": [0.8, -0.6, 0.70],
                "offset_mm": 3.5,
                "label": "700 nm",
                "color": "#0F172A",
                "halo": True,
            },
        ]
        self.assertEqual(validate_ir_v1(ir), [])
        with temp_project() as out:
            res = compile_figure_v1(
                ir, out, backend_tag="blender",
                render_params={"quality": "draft", "samples": 4, "persistent": True, "cycles_runtime": "blender_exe"},
            )
            saved_ir = json.loads(Path(res["ir_path"]).read_text(encoding="utf-8"))
            rmeta = saved_ir["edit_state"]["render_cache"]["g_main"]["render_meta"]
            vis = rmeta.get("overlay_visibility", {}).get("ion_occ")
            self.assertIsInstance(vis, list)
            self.assertTrue(any(vis) and not all(vis), f"Expected mixed visible/occluded samples, got {vis}")

            svg_root = ET.fromstring(Path(res["svg_path"]).read_text(encoding="utf-8"))
            vis_paths = [el for el in svg_root.iter() if (el.get("id") or "").startswith("overlay_ion_occ_vis_")]
            occ_paths = [el for el in svg_root.iter() if (el.get("id") or "").startswith("overlay_ion_occ_occ_")]
            self.assertTrue(vis_paths, "Expected solid visible SVG path segments")
            self.assertTrue(occ_paths, "Expected dashed occluded SVG path segments")
            self.assertTrue(all(el.get("stroke-dasharray") for el in occ_paths))

            prs = Presentation(res["pptx_path"])
            names = {sh.name for sh in prs.slides[0].shapes}
            self.assertTrue(any(n.startswith("overlay_ion_occ_vis_") for n in names))
            self.assertTrue(any(n.startswith("overlay_ion_occ_occ_") for n in names))

            # Draft build MUST be rejected by publication audit
            report = audit_figure_project(out, journal_preset="nature_double")
            codes = {i["code"] for i in report["issues"]}
            self.assertIn("DRAFT_QUALITY_NOT_FOR_PUBLICATION", codes, codes)
            self.assertEqual(report["overall_status"], "FAIL")

            # Moving occluded_path entirely in front of the slab must invalidate stale occlusion metadata
            ir2 = copy.deepcopy(ir)
            ir2["layout"]["projected_overlays"][0]["points_3d"] = [
                [-0.45, -0.95, 0.35],
                [0.0, -0.95, 0.35],
                [0.45, -0.95, 0.35],
            ]
            res2 = compile_figure_v1(
                ir2, out, backend_tag="blender",
                render_params={"quality": "draft", "samples": 4, "persistent": True, "cycles_runtime": "blender_exe"},
            )
            saved_ir2 = json.loads(Path(res2["ir_path"]).read_text(encoding="utf-8"))
            vis2 = saved_ir2["edit_state"]["render_cache"]["g_main"]["render_meta"]["overlay_visibility"]["ion_occ"]
            self.assertTrue(all(vis2), f"Expected all-visible samples after moving path in front, got {vis2}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
