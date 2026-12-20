"""Phase 34 Nature editorial 2D primitive, true-circle geometry, and native parity checks."""
from __future__ import annotations

import re
import shutil
import unittest
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import yaml
from pptx import Presentation

from sci_fig.asset_specs import asset_to_ir
from sci_fig.flow_specs import compile_flow_spec, load_flow_spec
from sci_fig.mcp.server import McpServer
from sci_fig.modeling import compile_spec
from sci_fig.validation.critique import audit_figure_project


NS = {"s": "http://www.w3.org/2000/svg"}
KINDS = (
    "fade_band", "soft_cluster", "atomic_slab", "circular_loupe", "voronoi_mosaic",
    "solvation_cluster", "titled_frame", "tensor_grid", "pipeline_module",
    "bullet_summary", "divider_line", "legend_bar",
)


class Phase34NatureEditorial2D(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1] / ".tmp" / f"phase34-{uuid4().hex}"
        self.root.mkdir(parents=True, exist_ok=True)
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))

    def _item(self, kind):
        item = {"kind": kind, "x": .02, "y": .02, "w": .96, "h": .24 if kind in ("atomic_slab", "legend_bar") else .96}
        if kind == "atomic_slab":
            item.update(rows=3, cols=10, dopant_sites=[2, 6])
        elif kind == "circular_loupe":
            item.update(target_x=-.35, target_y=.85, title="Magnified SEI", scale_label="6.0 Å")
        elif kind == "voronoi_mosaic":
            item.update(
                path_style="slow",
                grains=[{"label": "LiF"}, {"label": "Li2CO3"}, {"label": "Li2O"}, {"label": "Li3N"}, {"label": "Li2S"}, {"label": "PEO"}],
            )
        elif kind == "solvation_cluster":
            item["ligands"] = [{"label": "EC"}, {"label": "DMC"}, {"label": "FEC"}, {"label": "PF6-", "shape": "circle"}]
        elif kind == "tensor_grid":
            item.update(rows=3, cols=4, dim_label="(L, 20)")
        elif kind == "pipeline_module":
            item.update(kind_style="node", title="Cross Attention", subtitle="Linear & Norm")
        elif kind == "bullet_summary":
            item.update(title="Challenges", bullets=["Slow kinetics", "Strong adsorption"])
        elif kind == "divider_line":
            item.update(points=[[.1, .2], [.5, .2], [.5, .8], [.9, .8]], dashed=False, arrow=True, label="90° route")
        elif kind == "legend_bar":
            item["entries"] = [{"label": "Cu", "color": "#E6A94E", "shape": "circle"}, {"label": "Mo", "color": "#5DB39A", "shape": "pill"}]
        return item

    def test_all_editorial_kinds_compile_native_with_true_circles(self):
        ir = asset_to_ir({"model": "schematic_scene", "style": "flat",
                          "items": [self._item(kind) for kind in KINDS]}, self.root / "scene.yaml")
        out_dir = self.root / "scene"
        result = compile_spec(ir, out_dir, "final")
        svg = ET.parse(result["svg_path"]).getroot()
        self.assertFalse(svg.findall(".//s:image", NS))
        for kind in KINDS:
            self.assertTrue(svg.findall(f".//s:g[@data-kind='{kind}']", NS), kind)

        # Physical circles inside wide rectangular boxes must remain true circles (rx == ry).
        for kind in ("atomic_slab", "legend_bar", "bullet_summary"):
            grp = svg.find(f".//s:g[@data-kind='{kind}']", NS)
            ellipses = grp.findall(".//s:ellipse", NS)
            self.assertTrue(ellipses, kind)
            for el in ellipses:
                self.assertAlmostEqual(float(el.get("rx")), float(el.get("ry")), delta=0.05, msg=kind)

        # 6-grain voronoi_mosaic uses interlocking central + outer ring polygons (not bare triangles).
        mosaic = svg.find(".//s:g[@data-kind='voronoi_mosaic']", NS)
        self.assertEqual(len(mosaic.findall(".//s:path[@data-part]", NS)), 6)

        with ZipFile(result["pptx_path"]) as deck:
            xml = deck.read("ppt/slides/slide1.xml")
        self.assertNotIn(b"<a:blip", xml)
        self.assertNotIn(b'cap="round"', xml)
        self.assertNotIn(b"<a:round", xml)
        self.assertIn(b"<a:gradFill", xml)
        self.assertGreaterEqual(len(Presentation(result["pptx_path"]).slides[0].shapes), len(KINDS))

        for preset in ("custom", "acs_double", "nature_double"):
            rep = audit_figure_project(out_dir, journal_preset=preset)
            self.assertEqual(rep["summary"]["errors"], 0, (preset, rep["issues"]))

    def test_validation_hints_font_floor_and_label_position_none(self):
        base = {"model": "schematic_scene", "style": "flat"}
        with self.assertRaisesRegex(ValueError, "Hint: direction"):
            asset_to_ir({**base, "items": [{"kind": "fade_band", "direction": "diagonal"}]}, self.root / "a.yaml")
        with self.assertRaisesRegex(ValueError, "Hint: grains"):
            asset_to_ir({**base, "items": [{"kind": "voronoi_mosaic", "grains": []}]}, self.root / "b.yaml")
        with self.assertRaisesRegex(ValueError, "Hint: points"):
            asset_to_ir({**base, "items": [{"kind": "divider_line", "points": [[0.1, 0.2]]}]}, self.root / "p.yaml")

        ir = asset_to_ir({**base, "items": [self._item("bullet_summary")]}, self.root / "c.yaml")
        svg_root = ET.parse(compile_spec(ir, self.root / "font", "final")["svg_path"]).getroot()
        sizes_mm = [float(v) for v in re.findall(r'font-size="([0-9.]+)', ET.tostring(svg_root, encoding="unicode"))]
        self.assertTrue(all(v * 72.0 / 25.4 >= 6.0 for v in sizes_mm))

        # Frameless mechanism_canvas step with label_position: none omits redundant bottom caption cleanly.
        fyaml = self.root / "stage.yaml"
        fyaml.write_text(yaml.safe_dump({
            "title": "Continuous stage", "style": "flat", "layout": "mechanism_canvas", "journal_style": "nature",
            "canvas": [183, 100],
            "steps": [{
                "id": "stage", "x": 0.01, "y": 0.01, "w": 0.98, "h": 0.98,
                "chrome": "none", "label_position": "none",
                "asset": {"model": "schematic_scene", "items": [self._item("fade_band"), self._item("atomic_slab"), self._item("bullet_summary")]},
            }],
        }), encoding="utf-8")
        fir, _, _ = compile_flow_spec(load_flow_spec(fyaml), fyaml, self.root / "stage_out", "preview", None, (), None, None)
        self.assertEqual(fir["layout"]["nodes"][0]["style"]["label_position"], "none")
        for preset in ("custom", "nature_double"):
            rep = audit_figure_project(self.root / "stage_out", journal_preset=preset)
            self.assertEqual(rep["summary"]["errors"], 0, (preset, rep["issues"]))

        # MCP list_models exposes all Phase 34 primitives.
        server = McpServer(self.root)
        server.protocol_version = "2025-06-18"
        cat = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": "list_models", "arguments": {}}})["result"]["structuredContent"]
        for kind in KINDS:
            self.assertIn(kind, cat["schematic_item_kinds"])
            self.assertIn(kind, cat["schematic_item_parameters"])

    def test_transparent_none_colors_journal_palette_and_secondary_branches(self):
        # 'none' is supported on border_color / fill_color / halo_color without crashing SVG or PPTX.
        trans_spec = {
            "model": "schematic_scene", "style": "flat", "paper_style": {"journal_style": "jacs"},
            "items": [
                {"kind": "soft_cluster", "x": .02, "y": .02, "w": .28, "h": .28, "border_color": "none", "label": "No border"},
                {"kind": "circular_loupe", "x": .34, "y": .02, "w": .28, "h": .28, "fill_color": "none", "border_color": "none", "title": "Clear loupe"},
                {"kind": "solvation_cluster", "x": .66, "y": .02, "w": .30, "h": .30, "halo_color": "none", "ligands": [{"label": "EC"}, {"label": "DMC"}, {"label": "FEC"}]},
                {"kind": "fade_band", "x": .02, "y": .34, "w": .30, "h": .18, "direction": "right", "title": "Fade R"},
                {"kind": "voronoi_mosaic", "x": .36, "y": .34, "w": .28, "h": .28, "path_style": "fast", "grains": [{"label": "LiF"}, {"label": "Li2O"}, {"label": "Li3N"}]},
                {"kind": "pipeline_module", "x": .68, "y": .34, "w": .28, "h": .26, "kind_style": "container", "title": "Encoder", "subtitle": "Bottom fits"},
                {"kind": "pipeline_module", "x": .02, "y": .66, "w": .24, "h": .14, "kind_style": "badge", "title": "SSFE", "subtitle": "v2"},
                {"kind": "divider_line", "x": .02, "y": .84, "w": .90, "h": .10, "x1": .0, "y1": .5, "x2": 1.0, "y2": .5, "arrow": True},
            ],
        }
        ir = asset_to_ir(trans_spec, self.root / "trans.yaml")
        # Journal 2D palette (jacs) must actually inject semantic colors into editorial items.
        self.assertEqual(ir["geometry_nodes"][0]["params"]["items"][0]["color"], "#E9B765")
        out_dir = self.root / "trans_out"
        compile_spec(ir, out_dir, "final")
        rep = audit_figure_project(out_dir, journal_preset="custom")
        self.assertEqual(rep["summary"]["errors"], 0, rep["issues"])

        # Non-transparent color fields reject None and 'none' cleanly at validation time.
        for bad_item in (
            {"kind": "atomic_slab", "atom_color": "none"},
            {"kind": "atomic_slab", "dopant_color": None},
            {"kind": "bullet_summary", "title_color": None, "bullets": ["A", "B"]},
            {"kind": "bullet_summary", "bullet_color": "none", "bullets": ["A", "B"]},
            {"kind": "soft_cluster", "border_color": None},
        ):
            with self.subTest(bad_item=bad_item), self.assertRaises(ValueError):
                asset_to_ir({"model": "schematic_scene", "style": "flat", "items": [bad_item]}, self.root / "bad.yaml")


if __name__ == "__main__":
    unittest.main()
