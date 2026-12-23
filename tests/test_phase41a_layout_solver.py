"""Phase 41A tests: L1 declarative free_canvas layout, overlay/callout avoidance solver, autofix, and YAML write-back."""
from __future__ import annotations

import shutil
import unittest
import uuid
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import yaml
from PIL import Image, ImageDraw
from pptx import Presentation

from sci_fig.asset_specs import BUILTIN_MODELS
from sci_fig.compositor.auto_layout import (
    _inspect_violations,
    _safe_layer_rects,
    resolve_declarative_free_canvas,
    solve_canvas_overlays,
    write_back_resolved_yaml,
)
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.layout_guard import boxes_overlap, outside_canvas, segment_intersects_bbox, segments_intersect
from sci_fig.flow_specs import (
    FLOW_LAYOUTS,
    JOURNAL_LAYOUTS,
    build_flow,
    flow_to_ir,
    load_flow_spec,
)
from sci_fig.ir.validator import validate_ir_v1


def _make_textured_png(path: Path, width: int = 800, height: int = 500, *, split_clean_right: bool = False) -> None:
    """Create a deterministic synthetic PNG with high-frequency texture."""
    yy, xx = np.mgrid[0:height, 0:width]
    pattern = ((np.sin(xx * 0.22) * np.cos(yy * 0.19) + np.sin((xx + yy) * 0.15)) * 60.0 + 135.0)
    checker = (((xx // 8) + (yy // 8)) % 2) * 55.0
    rgb = np.zeros((height, width, 3), dtype=np.uint8)
    rgb[:, :, 0] = np.clip(pattern + checker * 0.5, 20, 235).astype(np.uint8)
    rgb[:, :, 1] = np.clip(pattern * 0.85 + 20, 20, 235).astype(np.uint8)
    rgb[:, :, 2] = np.clip(220 - pattern * 0.5 + checker * 0.4, 20, 235).astype(np.uint8)
    if split_clean_right:
        # Make right 35% of image clean uniform light background
        rgb[:, int(width * 0.65) :, :] = 248
    Image.fromarray(rgb, mode="RGB").save(path, dpi=(300, 300))


def _write_test_svg(path: Path, vw: float, vh: float, title: str = "Plot") -> None:
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{vw}mm" height="{vh}mm" viewBox="0 0 {vw} {vh}">'
        f'<rect x="1" y="1" width="{vw - 2}" height="{vh - 2}" fill="#F8FAFC" stroke="#334155" stroke-width="0.5"/>'
        f'<path d="M {vw*0.1:.1f} {vh*0.8:.1f} L {vw*0.5:.1f} {vh*0.3:.1f} L {vw*0.9:.1f} {vh*0.6:.1f}" '
        f'fill="none" stroke="#1D4ED8" stroke-width="1.2"/>'
        f'<text x="{vw*0.5:.1f}" y="{vh*0.18:.1f}" font-family="Arial" font-size="7" text-anchor="middle" fill="#0F172A">{title}</text>'
        f"</svg>",
        encoding="utf-8",
    )


class Phase41ALayoutSolverTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / "build" / ("phase41a-" + uuid.uuid4().hex)
        self.src = self.root / "source"
        self.out = self.root / "project"
        self.src.mkdir(parents=True)
        # Non-trivial aspect ratio (1560x800 => 1.95) and square-ish (600x400 => 1.5)
        Image.new("RGB", (1560, 800), "#3B6B82").save(self.src / "wide.png", dpi=(300, 300))
        Image.new("RGB", (600, 400), "#8A5A44").save(self.src / "photo.png", dpi=(300, 300))
        _make_textured_png(self.src / "textured.png", 800, 500)
        _make_textured_png(self.src / "split_textured.png", 900, 500, split_clean_right=True)
        _write_test_svg(self.src / "spectrum.svg", 195.0, 100.0, "XPS")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _write_yaml(self, data: dict, name: str = "flow.yaml") -> Path:
        p = self.src / name
        p.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return p

    def test_frozen_counts_untouched(self):
        self.assertEqual(len(BUILTIN_MODELS), 18)
        self.assertEqual(len(FLOW_LAYOUTS), 15)
        self.assertEqual(len(JOURNAL_LAYOUTS), 12)

    def test_declarative_grid_aspect_relative_and_auto_panel_labels_compile(self):
        flow = {
            "layout": "free_canvas",
            "canvas": [183, 110],
            "style": "flat",
            "font_family": "Arial",
            "margin_mm": 4,
            "gutter_mm": 4,
            "grid": {
                "cols": 2,
                "weights_x": [1.2, 1.0],
                "margin_mm": 4,
                "gutter_mm": 4,
            },
            "auto_panel_labels": "a",
            "steps": [
                {
                    "id": "hero",
                    "row": 0,
                    "col": 0,
                    "w": 90,
                    "aspect": "auto",
                    "asset": {"model": "image", "image_file": "wide.png", "source_kind": "render_3d"},
                },
                {
                    "id": "side",
                    "right_of": "hero",
                    "match_height": "hero",
                    "aspect": "auto",
                    "gap_mm": 5,
                    "asset": {"model": "image", "image_file": "photo.png", "source_kind": "photo"},
                },
                {
                    "id": "plot",
                    "below": "hero",
                    "match_width": "hero",
                    "aspect": "auto",
                    "gap_mm": 6,
                    "asset": {"model": "plot_svg", "svg_file": "spectrum.svg"},
                },
                {
                    "id": "inset_no_label",
                    "right_of": "plot",
                    "below": "side",
                    "gap_mm": [5, 6],
                    "match_width": "side",
                    "match_height": "plot",
                    "panel_label": False,
                    "asset": {"model": "image", "image_file": "photo.png", "source_kind": "photo"},
                },
            ],
        }
        path = self._write_yaml(flow)
        loaded = load_flow_spec(path)
        ir = flow_to_ir(loaded, path)
        self.assertEqual(validate_ir_v1(ir, base_dir=self.src), [])

        nodes = {n["node_id"]: n for n in ir["layout"]["nodes"]}
        # hero: w=90, aspect=1560/800=1.95 => h=46.1538
        hero = nodes["s1_view"]
        side = nodes["s2_view"]
        plot = nodes["s3_view"]
        inset = nodes["s4_view"]
        self.assertAlmostEqual(hero["x_mm"], 4.0, places=2)
        self.assertAlmostEqual(hero["y_mm"], 4.0, places=2)
        self.assertAlmostEqual(hero["w_mm"], 90.0, places=2)
        self.assertAlmostEqual(hero["h_mm"], 90.0 / 1.95, places=2)

        # side: right_of hero (gap 5), match_height hero, aspect 600/400 = 1.5
        self.assertAlmostEqual(side["x_mm"], hero["x_mm"] + hero["w_mm"] + 5.0, places=2)
        self.assertAlmostEqual(side["y_mm"], hero["y_mm"], places=2)
        self.assertAlmostEqual(side["h_mm"], hero["h_mm"], places=2)
        self.assertAlmostEqual(side["w_mm"], hero["h_mm"] * 1.5, places=2)

        # plot: below hero (gap 6), match_width hero, SVG viewBox 195/100=1.95
        self.assertAlmostEqual(plot["x_mm"], hero["x_mm"], places=2)
        self.assertAlmostEqual(plot["y_mm"], hero["y_mm"] + hero["h_mm"] + 6.0, places=2)
        self.assertAlmostEqual(plot["w_mm"], 90.0, places=2)
        self.assertAlmostEqual(plot["h_mm"], 90.0 / 1.95, places=2)

        # inset: right_of plot + below side, panel_label=False
        self.assertAlmostEqual(inset["x_mm"], plot["x_mm"] + plot["w_mm"] + 5.0, places=2)
        self.assertAlmostEqual(inset["y_mm"], side["y_mm"] + side["h_mm"] + 6.0, places=2)

        # Auto panel labels emitted for hero (a), side (b), plot (c), NOT inset_no_label
        ov_map = {ov["id"]: ov for ov in ir["layout"]["overlays"]}
        self.assertEqual(ov_map["__panel_label_hero"]["text"], "a")
        self.assertEqual(ov_map["__panel_label_side"]["text"], "b")
        self.assertEqual(ov_map["__panel_label_plot"]["text"], "c")
        self.assertNotIn("__panel_label_inset_no_label", ov_map)
        self.assertTrue(ov_map["__panel_label_hero"]["bold"])
        self.assertEqual(ov_map["__panel_label_hero"]["font_size_pt"], 9.0)

        # Compile cleanly to SVG + PPTX with 0 hard-constraint violations
        res = compile_figure_v1(ir, self.out, backend_tag="vector2d", base_dir=self.src)
        self.assertEqual(res["hard_constraints"]["violations"], [])
        svg = ET.parse(self.out / "figure_editable.svg").getroot()
        svg_ids = {el.get("id") for el in svg.iter()}
        self.assertTrue({"__panel_label_hero", "__panel_label_side", "__panel_label_plot"} <= svg_ids)
        prs = Presentation(self.out / "figure_editable.pptx")
        pptx_names = {sh.name for sh in prs.slides[0].shapes}
        self.assertTrue({"__panel_label_hero", "__panel_label_side", "__panel_label_plot"} <= pptx_names)

    def test_locked_priority_rule_and_error_handling(self):
        flow = {
            "layout": "free_canvas",
            "canvas": [180, 100],
            "style": "flat",
            "grid": {"cols": 2, "rows": 1, "margin_mm": 5, "gutter_mm": 5},
            "steps": [
                {
                    "id": "pinned",
                    "row": 0,
                    "col": 0,
                    "unit": "mm",
                    "x": 12.5,
                    "y": 14.0,
                    "w": 44.0,
                    "h": 33.0,
                    "aspect": 2.0,  # explicit w & h MUST win over aspect and grid
                    "asset": {"model": "image", "image_file": "photo.png"},
                },
                {
                    "id": "auto_cell",
                    "row": 0,
                    "col": 1,
                    "asset": {"model": "image", "image_file": "photo.png"},
                },
            ],
        }
        path = self._write_yaml(flow)
        resolved_flow, meta = resolve_declarative_free_canvas(load_flow_spec(path), path)
        self.assertTrue(meta["used_declarative"])
        s0, s1 = resolved_flow["steps"]
        self.assertEqual((s0["x"], s0["y"], s0["w"], s0["h"]), (12.5, 14.0, 44.0, 33.0))
        # Col 1 in 2-col grid on [180, 100] with margin=5, gutter=5 => avail_w=165 => col_w=82.5, col1_x=92.5
        self.assertAlmostEqual(s1["x"], 92.5, places=2)
        self.assertAlmostEqual(s1["y"], 5.0, places=2)
        self.assertAlmostEqual(s1["w"], 82.5, places=2)
        self.assertAlmostEqual(s1["h"], 90.0, places=2)

        # Cycle detection
        cyclic = {
            "layout": "free_canvas",
            "canvas": [180, 100],
            "steps": [
                {"id": "a", "right_of": "b", "w": 40, "h": 40, "asset": {"model": "image", "image_file": "photo.png"}},
                {"id": "b", "right_of": "a", "w": 40, "h": 40, "asset": {"model": "image", "image_file": "photo.png"}},
            ],
        }
        with self.assertRaisesRegex(ValueError, "LAYOUT_CYCLE"):
            resolve_declarative_free_canvas(cyclic, path)

        # Unknown step reference
        bad_ref = {
            "layout": "free_canvas",
            "canvas": [180, 100],
            "steps": [
                {"id": "a", "below": "ghost", "w": 40, "h": 40, "asset": {"model": "image", "image_file": "photo.png"}},
            ],
        }
        with self.assertRaisesRegex(ValueError, "LAYOUT_INVALID"):
            resolve_declarative_free_canvas(bad_ref, path)

        # Out-of-canvas detection
        overflow = {
            "layout": "free_canvas",
            "canvas": [100, 60],
            "steps": [
                {"id": "a", "unit": "mm", "x": 60, "y": 10, "w": 35, "h": 40, "asset": {"model": "image", "image_file": "photo.png"}},
                {"id": "b", "right_of": "a", "w": 30, "h": 40, "asset": {"model": "image", "image_file": "photo.png"}},
            ],
        }
        with self.assertRaisesRegex(ValueError, "LAYOUT_OUT_OF_CANVAS"):
            resolve_declarative_free_canvas(overflow, path)

    def test_auto_callouts_five_crowded_on_textured_png_zero_crossings(self):
        # 5 crowded targets pointing into a textured PNG centered with canvas margins
        flow = {
            "layout": "free_canvas",
            "canvas": [183, 105],
            "style": "flat",
            "font_family": "Arial",
            "steps": [
                {
                    "id": "micro",
                    "unit": "mm",
                    "x": 28,
                    "y": 12,
                    "w": 102,
                    "h": 80,
                    "asset": {"model": "image", "image_file": "textured.png", "source_kind": "microscope"},
                }
            ],
            "overlays": [
                {"type": "elbow_callout", "id": "c1", "target": {"ref": "micro", "at": [0.55, 0.35]}, "end": "auto", "text": "SEI layer", "dot": True},
                {"type": "elbow_callout", "id": "c2", "target": {"ref": "micro", "at": [0.68, 0.38]}, "end": "auto", "text": "Grain boundary", "dot": True},
                {"type": "elbow_callout", "id": "c3", "target": {"ref": "micro", "at": [0.52, 0.42]}, "end": "auto", "text": "Active core", "dot": True},
                {"type": "elbow_callout", "id": "c4", "target": {"ref": "micro", "at": [0.72, 0.44]}, "end": "auto", "text": "Crack tip", "dot": True},
                {"type": "elbow_callout", "id": "c5", "target": {"ref": "micro", "at": [0.60, 0.48]}, "end": "auto", "text": "Pore network", "dot": True},
                {"type": "text", "id": "auto_note", "pos": "auto", "text": "TEM overview", "font_size_pt": 9, "bold": True},
            ],
        }
        path = self._write_yaml(flow, "crowded.yaml")
        report = {}
        ir = flow_to_ir(load_flow_spec(path), path, data_dir=self.out, solver_report=report)
        self.assertEqual(validate_ir_v1(ir, base_dir=self.out), [])
        self.assertEqual(report["remaining_violations"], [], report)
        self.assertEqual(report["solved_count"], 6)

        # Independently verify 0 leader crossings, 0 text overlaps, 0 leader-text intersections, 0 out-of-canvas
        rects = _safe_layer_rects(ir, self.out)
        viol = _inspect_violations(ir, rects, "Arial", 7.0)
        self.assertEqual(viol["messages"], [], viol["messages"])
        self.assertEqual(viol["leader_crossings"], [])
        self.assertEqual(viol["text_overlaps"], [])
        self.assertEqual(viol["leader_text_hits"], [])
        self.assertEqual(viol["oob_ids"], set())

        # Compiles cleanly to SVG + PPTX
        res = compile_figure_v1(ir, self.out, backend_tag="vector2d", base_dir=self.out)
        self.assertEqual(res["hard_constraints"]["violations"], [])

    def test_busyness_prefers_clean_side_on_full_bleed_split_png(self):
        # Full-canvas image: left 65% heavily textured, right 35% clean white -> auto callouts choose right side
        flow = {
            "layout": "free_canvas",
            "canvas": [183, 105],
            "style": "flat",
            "steps": [
                {
                    "id": "img",
                    "unit": "mm",
                    "x": 0,
                    "y": 0,
                    "w": 183,
                    "h": 105,
                    "asset": {"model": "image", "image_file": "split_textured.png"},
                }
            ],
            "overlays": [
                {"type": "elbow_callout", "id": f"p{i}", "unit": "mm", "target": [75 + (i % 3) * 6, 30 + i * 8], "end": "auto", "text": f"Feature {i+1}"}
                for i in range(5)
            ],
        }
        path = self._write_yaml(flow, "split.yaml")
        report = {}
        ir = flow_to_ir(load_flow_spec(path), path, data_dir=self.out, solver_report=report)
        self.assertEqual(report["remaining_violations"], [], report)
        sides = [ov.get("side") for ov in ir["layout"]["overlays"]]
        self.assertTrue(all(s == "right" for s in sides), f"Expected clean right side, got {sides}")
        compile_figure_v1(ir, self.out, backend_tag="vector2d", base_dir=self.out)

    def test_red_case_overlapping_pinned_fails_without_autofix_and_passes_with_autofix_preserving_locked(self):
        flow = {
            "layout": "free_canvas",
            "canvas": [183, 105],
            "style": "flat",
            "font_family": "Arial",
            "steps": [
                {
                    "id": "panel",
                    "unit": "mm",
                    "x": 10,
                    "y": 10,
                    "w": 90,
                    "h": 85,
                    "asset": {"model": "image", "image_file": "photo.png"},
                }
            ],
            "overlays": [
                # Locked overlay MUST NEVER move
                {"type": "text", "id": "locked_title", "unit": "mm", "pos": [55, 20], "text": "Locked Heading", "font_size_pt": 10, "bold": True, "locked": True},
                # Deliberately colliding with locked_title
                {"type": "text", "id": "colliding_note", "unit": "mm", "pos": [56, 20.5], "text": "Overlapping Note", "font_size_pt": 9},
                # Deliberately overlapping AND below min font
                {"type": "text", "id": "tiny_overlap", "unit": "mm", "pos": [55, 20.2], "text": "Small text", "font_size_pt": 4.5},
                # Deliberately overflowing right canvas edge
                {"type": "text", "id": "edge_overflow", "unit": "mm", "pos": [180, 92], "text": "Overflowing Label", "font_size_pt": 9},
                # Two elbow_callouts with deliberately X-crossing leaders
                {"type": "elbow_callout", "id": "cross_a", "unit": "mm", "target": [45, 50], "end": [125, 72], "side": "right", "text": "Upper target"},
                {"type": "elbow_callout", "id": "cross_b", "unit": "mm", "target": [45, 72], "end": [125, 50], "side": "right", "text": "Lower target"},
            ],
        }
        path = self._write_yaml(flow, "red_case.yaml")

        # 1) autofix=False MUST fail hard constraints in compiler AND flag violations
        ir_bad = flow_to_ir(load_flow_spec(path), path, data_dir=self.out, autofix=False)
        # locked must already be stripped from IR -> schema valid!
        self.assertEqual(validate_ir_v1(ir_bad, base_dir=self.out), [])
        self.assertTrue(all("locked" not in ov for ov in ir_bad["layout"]["overlays"]))

        bad_viol = _inspect_violations(ir_bad, _safe_layer_rects(ir_bad, self.out), "Arial", 7.0)
        self.assertTrue(bad_viol["text_overlaps"])
        self.assertTrue(bad_viol["leader_crossings"])
        self.assertTrue(bad_viol["small_font_ids"])
        self.assertIn("edge_overflow", bad_viol["oob_ids"])

        with self.assertRaisesRegex(ValueError, "HARD_CONSTRAINT_FAIL"):
            compile_figure_v1(ir_bad, self.out / "bad_run", backend_tag="vector2d", base_dir=self.out)

        # 2) autofix=True MUST resolve to 0 violations while leaving locked_title at EXACT original coords
        report = {}
        ir_fixed = flow_to_ir(load_flow_spec(path), path, data_dir=self.out, autofix=True, journal="nature_double", solver_report=report)
        self.assertEqual(validate_ir_v1(ir_fixed, base_dir=self.out), [])
        self.assertEqual(report["remaining_violations"], [], report)
        self.assertGreaterEqual(report["solved_count"], 5)

        ov_map = {ov["id"]: ov for ov in ir_fixed["layout"]["overlays"]}
        self.assertEqual((ov_map["locked_title"]["x_mm"], ov_map["locked_title"]["y_mm"]), (55.0, 20.0))
        self.assertEqual(ov_map["locked_title"]["font_size_pt"], 10)
        self.assertNotIn("locked_title", {r["id"] for r in report["moved"]})
        self.assertNotIn("locked_title", {r["id"] for r in report["resized"]})

        # Tiny font was raised to >= 7.0 (satisfying both Nature min and IR hard floor)
        self.assertGreaterEqual(ov_map["tiny_overlap"]["font_size_pt"], 7.0)
        self.assertTrue(any(r["id"] == "tiny_overlap" and r["reason"] == "min_font_pt" for r in report["resized"]))

        # Verify every moved/resized record carries exact {id, reason, before, after} keys
        for rec in report["moved"] + report["resized"]:
            self.assertEqual(set(rec.keys()), {"id", "reason", "before", "after"})

        # Compiles cleanly with 0 hard constraint violations
        res = compile_figure_v1(ir_fixed, self.out / "fixed_run", backend_tag="vector2d", base_dir=self.out)
        self.assertEqual(res["hard_constraints"]["violations"], [])

    def test_locked_small_font_is_not_resized(self):
        flow = {
            "layout": "free_canvas",
            "canvas": [120, 80],
            "style": "flat",
            "steps": [{"id": "s1", "unit": "mm", "x": 5, "y": 5, "w": 60, "h": 60, "asset": {"model": "image", "image_file": "photo.png"}}],
            "overlays": [
                {"type": "text", "id": "locked_tiny", "unit": "mm", "pos": [85, 40], "text": "Fixed", "font_size_pt": 4.0, "locked": True},
            ],
        }
        path = self._write_yaml(flow, "locked_font.yaml")
        report = {}
        ir = flow_to_ir(load_flow_spec(path), path, data_dir=self.out, autofix=True, journal="acs_double", solver_report=report)
        self.assertEqual(ir["layout"]["overlays"][0]["font_size_pt"], 4.0)
        self.assertEqual(report["resized"], [])
        self.assertTrue(any("min_font_pt" in v for v in report["remaining_violations"]))

    def test_write_back_preserves_yaml_comments_and_roundtrips(self):
        yaml_text = (
            "# Top-level workflow comment\n"
            "layout: free_canvas\n"
            "canvas: [183, 105]\n"
            "style: flat\n"
            "grid:\n"
            "  cols: 2  # Two-column layout\n"
            "  margin_mm: 4\n"
            "  gutter_mm: 4\n"
            "steps:\n"
            "  # Left panel comment\n"
            "  - id: left_panel\n"
            "    row: 0\n"
            "    col: 0\n"
            "    w: 75\n"
            "    aspect: auto  # Auto height from wide.png\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: wide.png\n"
            "  - id: right_panel\n"
            "    right_of: left_panel\n"
            "    match_height: left_panel\n"
            "    aspect: auto\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: photo.png\n"
            "overlays:\n"
            "  # Callout comment to preserve\n"
            "  - id: callout_1\n"
            "    type: elbow_callout\n"
            "    target: {ref: left_panel, at: [0.5, 0.5]}\n"
            "    end: auto  # Will be solved\n"
            "    text: Active site\n"
            "  - id: note_1\n"
            "    type: text\n"
            "    pos: auto  # Clean margin text\n"
            "    text: Overview\n"
        )
        yaml_path = self.src / "commented_flow.yaml"
        yaml_path.write_text(yaml_text, encoding="utf-8")

        result = build_flow(yaml_path, self.out, quality="final", autofix=True, write_back=True)
        self.assertIn("autofix", result)
        self.assertEqual(result["autofix"]["remaining_violations"], [])
        self.assertIn("write_back", result)
        self.assertTrue(result["write_back"]["changed"])

        bak_path = yaml_path.with_suffix(".yaml.bak")
        self.assertTrue(bak_path.is_file())
        self.assertEqual(bak_path.read_text(encoding="utf-8"), yaml_text)

        patched_text = yaml_path.read_text(encoding="utf-8")
        # Every user comment must survive ruamel.yaml round-trip
        for comment in (
            "# Top-level workflow comment",
            "# Two-column layout",
            "# Left panel comment",
            "# Auto height from wide.png",
            "# Callout comment to preserve",
            "# Will be solved",
            "# Clean margin text",
        ):
            self.assertIn(comment, patched_text, f"Missing preserved comment: {comment}")

        # Coordinates were concretely written back (no more `end: auto` or `pos: auto`)
        reloaded = load_flow_spec(yaml_path)
        self.assertIn("h", reloaded["steps"][0])
        self.assertAlmostEqual(reloaded["steps"][0]["h"], 75.0 / 1.95, places=1)
        self.assertIsInstance(reloaded["overlays"][0]["end"], list)
        self.assertIsInstance(reloaded["overlays"][1]["pos"], list)

        # Reloaded flow compiles cleanly with 0 violations and autofix=False
        ir2 = flow_to_ir(reloaded, yaml_path, data_dir=self.out / "recheck", autofix=False)
        self.assertEqual(validate_ir_v1(ir2, base_dir=self.out / "recheck"), [])
        res2 = compile_figure_v1(ir2, self.out / "recheck", backend_tag="vector2d", base_dir=self.out / "recheck")
        self.assertEqual(res2["hard_constraints"]["violations"], [])

    def test_grid_spans_autoflow_left_above_align_and_dict_panel_labels(self):
        flow = {
            "layout": "free_canvas",
            "canvas": [180, 100],
            "style": "flat",
            "grid": {
                "cols": 3,
                "weights_x": [1.5, 1.0, 1.0],
                "weights_y": [1.0, 1.0],
                "margin_mm": [5, 5, 5, 5],
                "gutter_mm": [4, 4],
            },
            "auto_panel_labels": {
                "style": "A",
                "font_size_pt": 10.0,
                "color": "#1E293B",
                "offset_mm": [1.5, 2.5],
            },
            "steps": [
                {"id": "tall", "row": 0, "col": 0, "row_span": 2, "asset": {"model": "image", "image_file": "photo.png"}},
                # Auto-flowed into (0, 1) with col_span=2
                {"id": "wide_top", "col_span": 2, "asset": {"model": "image", "image_file": "wide.png"}},
                # Auto-flowed into (1, 1) with explicit panel_letter (should skip auto overlay)
                {"id": "bot_mid", "panel_letter": "C", "asset": {"model": "image", "image_file": "photo.png"}},
                # Auto-flowed into (1, 2)
                {"id": "bot_right", "asset": {"model": "image", "image_file": "photo.png"}},
            ],
        }
        path = self._write_yaml(flow, "spans.yaml")
        ir = flow_to_ir(load_flow_spec(path), path, data_dir=self.out)
        self.assertEqual(validate_ir_v1(ir, base_dir=self.out), [])
        n0, n1, n2, n3 = ir["layout"]["nodes"]
        # tall spans full inner height (100 - 5 - 5 = 90)
        self.assertAlmostEqual(n0["h_mm"], 90.0, places=2)
        # wide_top starts right after tall (x = 5 + col_w[0] + 4) and spans col 1 + col 2
        self.assertAlmostEqual(n1["x_mm"], n0["x_mm"] + n0["w_mm"] + 4.0, places=2)
        self.assertAlmostEqual(n1["x_mm"] + n1["w_mm"], 175.0, places=2)
        # bot_mid and bot_right sit in row 1
        self.assertAlmostEqual(n2["y_mm"], n1["y_mm"] + n1["h_mm"] + 4.0, places=2)
        self.assertAlmostEqual(n3["y_mm"], n2["y_mm"], places=2)
        self.assertAlmostEqual(n3["x_mm"], n2["x_mm"] + n2["w_mm"] + 4.0, places=2)

        ov_map = {ov["id"]: ov for ov in ir["layout"]["overlays"]}
        self.assertEqual(ov_map["__panel_label_tall"]["text"], "A")
        self.assertEqual(ov_map["__panel_label_wide_top"]["text"], "B")
        self.assertNotIn("__panel_label_bot_mid", ov_map)  # explicit panel_letter skipped
        self.assertEqual(ov_map["__panel_label_bot_right"]["text"], "D")
        self.assertEqual(ov_map["__panel_label_tall"]["font_size_pt"], 10.0)
        self.assertEqual(ov_map["__panel_label_tall"]["color"], "#1E293B")

        # Also test left_of + above + align center/bottom + zero-change non-free_canvas passthrough
        rel_flow = {
            "layout": "free_canvas",
            "canvas": [160, 100],
            "style": "flat",
            "steps": [
                {"id": "anchor", "unit": "mm", "x": 80, "y": 55, "w": 60, "h": 35, "asset": {"model": "image", "image_file": "photo.png"}},
                {"id": "left", "left_of": "anchor", "w": 40, "h": 20, "align": "bottom", "gap_mm": 5, "asset": {"model": "image", "image_file": "photo.png"}},
                {"id": "top", "above": "anchor", "w": 30, "h": 25, "align": "center", "gap_mm": 6, "asset": {"model": "image", "image_file": "photo.png"}},
            ],
        }
        rf, _ = resolve_declarative_free_canvas(rel_flow, path)
        s_a, s_l, s_t = rf["steps"]
        self.assertAlmostEqual(s_l["x"], 80.0 - 5.0 - 40.0, places=2)
        self.assertAlmostEqual(s_l["y"], 55.0 + 35.0 - 20.0, places=2)
        self.assertAlmostEqual(s_t["x"], 80.0 + (60.0 - 30.0) / 2.0, places=2)
        self.assertAlmostEqual(s_t["y"], 55.0 - 6.0 - 25.0, places=2)

        non_fc = {"layout": "row", "steps": [{"asset": {"model": "image", "image_file": "photo.png"}}]}
        out_non_fc, meta_non_fc = resolve_declarative_free_canvas(non_fc, path)
        self.assertFalse(meta_non_fc["used_declarative"])
        self.assertIs(out_non_fc, non_fc)

    def test_dense_cluster_full_bleed_and_leader_text_intersection_autofix(self):
        # 5 densely clustered callouts inside a full-bleed uniformly textured PNG
        flow = {
            "layout": "free_canvas",
            "canvas": [183, 105],
            "style": "flat",
            "steps": [
                {"id": "bg", "unit": "mm", "x": 0, "y": 0, "w": 183, "h": 105, "asset": {"model": "image", "image_file": "textured.png"}}
            ],
            "overlays": [
                {"type": "elbow_callout", "id": "d1", "unit": "mm", "target": [85, 45], "end": "auto", "text": "Site alpha"},
                {"type": "elbow_callout", "id": "d2", "unit": "mm", "target": [92, 47], "end": "auto", "text": "Site beta"},
                {"type": "elbow_callout", "id": "d3", "unit": "mm", "target": [88, 50], "end": "auto", "text": "Site gamma"},
                {"type": "elbow_callout", "id": "d4", "unit": "mm", "target": [95, 52], "end": "auto", "text": "Site delta"},
                {"type": "elbow_callout", "id": "d5", "unit": "mm", "target": [89, 55], "end": "auto", "text": "Site epsilon"},
            ],
        }
        path = self._write_yaml(flow, "dense.yaml")
        report = {}
        ir = flow_to_ir(load_flow_spec(path), path, data_dir=self.out, solver_report=report)
        self.assertEqual(report["remaining_violations"], [], report)
        compile_figure_v1(ir, self.out / "dense_out", backend_tag="vector2d", base_dir=self.out)

        # Leader-vs-text intersection autofix test: pinned text directly sits on callout leader
        lt_flow = {
            "layout": "free_canvas",
            "canvas": [180, 90],
            "style": "flat",
            "steps": [{"id": "s1", "unit": "mm", "x": 10, "y": 10, "w": 80, "h": 70, "asset": {"model": "image", "image_file": "photo.png"}}],
            "overlays": [
                {"type": "elbow_callout", "id": "lead", "unit": "mm", "target": [40, 45], "end": [120, 45], "side": "right", "text": "Target", "locked": True},
                {"type": "text", "id": "blocker", "unit": "mm", "pos": [80, 45], "text": "Blocking label", "font_size_pt": 9},
            ],
        }
        lt_path = self._write_yaml(lt_flow, "lt.yaml")
        ir_lt_bad = flow_to_ir(load_flow_spec(lt_path), lt_path, data_dir=self.out, autofix=False)
        bad_v = _inspect_violations(ir_lt_bad, _safe_layer_rects(ir_lt_bad, self.out), "Arial", 7.0)
        self.assertTrue(bad_v["leader_text_hits"], "Expected leader-text intersection before autofix")

        lt_report = {}
        ir_lt_ok = flow_to_ir(load_flow_spec(lt_path), lt_path, data_dir=self.out, autofix=True, solver_report=lt_report)
        self.assertEqual(lt_report["remaining_violations"], [], lt_report)
        # Locked callout stayed untouched; blocker moved off the leader line
        ov_lt = {o["id"]: o for o in ir_lt_ok["layout"]["overlays"]}
        self.assertEqual((ov_lt["lead"]["x2_mm"], ov_lt["lead"]["y2_mm"]), (120.0, 45.0))
        self.assertNotEqual((ov_lt["blocker"]["x_mm"], ov_lt["blocker"]["y_mm"]), (80.0, 45.0))

    def test_relative_unit_auto_callout_write_back_stays_consistent(self):
        yaml_text = (
            "# Relative unit callout test\n"
            "layout: free_canvas\n"
            "canvas: [160, 100]\n"
            "style: flat\n"
            "steps:\n"
            "  - id: img\n"
            "    unit: mm\n"
            "    x: 20\n"
            "    y: 15\n"
            "    w: 80\n"
            "    h: 70\n"
            "    asset: {model: image, image_file: photo.png}\n"
            "overlays:\n"
            "  - id: rel_c\n"
            "    type: elbow_callout\n"
            "    unit: relative\n"
            "    target: [0.4, 0.5]\n"
            "    end: auto\n"
            "    text: Peak A\n"
        )
        p = self.src / "rel_wb.yaml"
        p.write_text(yaml_text, encoding="utf-8")
        ir1 = flow_to_ir(load_flow_spec(p), p, data_dir=self.out)
        wb = write_back_resolved_yaml(p, [], ir1["layout"]["overlays"], backup=True)
        self.assertTrue(wb["changed"])
        reloaded = load_flow_spec(p)
        ir2 = flow_to_ir(reloaded, p, data_dir=self.out)
        # Target must remain at 0.4 * 160 = 64 mm, 0.5 * 100 = 50 mm (NOT 0.4 mm, 0.5 mm!)
        self.assertAlmostEqual(ir2["layout"]["overlays"][0]["x_mm"], 64.0, places=1)
        self.assertAlmostEqual(ir2["layout"]["overlays"][0]["y_mm"], 50.0, places=1)
        self.assertIn("# Relative unit callout test", p.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
