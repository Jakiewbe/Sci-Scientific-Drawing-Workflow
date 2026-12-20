"""Exercise the native 2D publication pipeline through AssetSpec and FlowSpec."""

from __future__ import annotations

import re
import shutil
import unittest
from pathlib import Path
from tempfile import gettempdir
from uuid import uuid4
from xml.etree import ElementTree as ET

import yaml
from pptx import Presentation
from pptx.dml.color import RGBColor

from sci_fig.asset_specs import asset_to_ir
from sci_fig.backends.render_vector2d import render_svg_vector2d
from sci_fig.flow_specs import compile_flow_spec, flow_to_ir, load_flow_spec
from sci_fig.mcp.server import McpServer
from sci_fig.modeling import compile_spec


NS = {
    "s": "http://www.w3.org/2000/svg",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}
COMPOSITES = {
    "tube_furnace_2d": ({"coils": 8}, {"heating_coil_7", "sample_boat", "outlet_bore"}),
    "electrochemical_cell_2d": ({"liquid_fill": .7, "bubbles": True}, {"meniscus", "left_electrode", "gas_bubble_3"}),
    "layered_device_2d": ({"layers": 5}, {"layer_4_side", "layer_4_front", "contact_trace_3"}),
    "porous_membrane_2d": ({"pore_rows": 2, "pore_cols": 6}, {"pore_mouth_1_5", "open_channel_5", "selective_edge"}),
    "core_shell_cutaway_2d": ({"shell_fraction": .36}, {"shell_depth", "shell_section", "core_section"}),
    "microfluidic_chip_2d": ({"mixing_turns": 4}, {"upper_feed", "lower_feed", "mixing_channel"}),
}


def _outputs(result):
    svg = ET.parse(result["svg_path"]).getroot()
    slide = Presentation(result["pptx_path"]).slides[0]
    return svg, slide, ET.fromstring(slide._element.xml)


class Phase33JournalAesthetics(unittest.TestCase):
    def setUp(self):
        self.root = Path(gettempdir()).resolve() / f"sci-fig-phase33-{uuid4().hex}"
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)

    def test_six_composites_compile_with_matching_native_gradients(self):
        items = [
            {"kind": kind, "x": .04 + .48 * (i % 2), "y": .04 + .32 * (i // 2), "w": .44, "h": .28,
             "color": "#395D7E", "end_color": "#8A5947", "label": "Li^+" if i == 1 else "",
             **options}
            for i, (kind, (options, _)) in enumerate(COMPOSITES.items())
        ]
        ir = asset_to_ir({"model": "schematic_scene", "style": "flat", "items": items}, self.root / "scene.yaml")
        result = compile_spec(ir, self.root / "scene", "final")
        svg, slide, pptx = _outputs(result)
        self.assertFalse(svg.findall(".//s:image", NS))
        self.assertFalse(pptx.findall(".//p:pic", NS))
        defs = svg.findall(".//s:linearGradient", NS)
        paint_by_id = {gradient.get("id"): gradient for gradient in defs}
        self.assertEqual(len(defs), len(paint_by_id))
        groups = {shape.name: shape for shape in slide.shapes}
        for index, (kind, (_, features)) in enumerate(COMPOSITES.items()):
            with self.subTest(kind=kind):
                svg_group = svg.find(f".//s:g[@data-kind='{kind}']", NS)
                elements = {element.get("data-part"): element for element in svg_group if element.get("data-part")}
                pptx_group = groups[f"schematic_object_{kind}_{index}"]
                shapes = {shape.name: shape for shape in pptx_group.shapes}
                self.assertEqual(elements.keys(), shapes.keys())
                self.assertTrue(features <= elements.keys())
                self.assertGreaterEqual(len(shapes), 12)
                for name, element in elements.items():
                    match = re.fullmatch(r"url\(#(.+)\)", element.get("fill"))
                    if not match:
                        continue
                    gradient = paint_by_id[match[1]]
                    fill = ET.fromstring(shapes[name]._element.xml).find("p:spPr/a:gradFill", NS)
                    self.assertIsNotNone(fill, name)
                    svg_stops = [(round(float(stop.get("offset")) * 100000), stop.get("stop-color").upper())
                                 for stop in gradient]
                    native_stops = [(int(stop.get("pos")), "#" + stop.find("a:srgbClr", NS).get("val"))
                                    for stop in fill.findall("a:gsLst/a:gs", NS)]
                    self.assertEqual(svg_stops, native_stops)
                    self.assertEqual(fill.find("a:lin", NS).get("ang"),
                                     "5400000" if gradient.get("y2") == "100%" else "0")
                    self.assertGreaterEqual(len({tint for _, tint in svg_stops}), 3)
        self.assertTrue(pptx.findall(".//a:cubicBezTo", NS))
        self.assertIn("Li+", "".join(run.text or "" for run in pptx.findall(".//a:t", NS)))
        self.assertTrue(pptx.findall(".//a:rPr[@baseline='30000']", NS))
        deck = Presentation(result["pptx_path"])
        furnace = next(shape for shape in deck.slides[0].shapes if shape.name == "schematic_object_tube_furnace_2d_0")
        housing = next(shape for shape in furnace.shapes if shape.name == "housing")
        housing.fill.gradient_stops[0].color.rgb = RGBColor.from_string("19344B")
        edited_path = self.root / "edited.pptx"
        deck.save(str(edited_path))
        reopened = Presentation(str(edited_path)).slides[0]
        furnace = next(shape for shape in reopened.shapes if shape.name == furnace.name)
        housing = next(shape for shape in furnace.shapes if shape.name == "housing")
        self.assertEqual(str(housing.fill.gradient_stops[0].color.rgb), "19344B")

    def test_flat_option_validation_and_gradient_scope(self):
        base = {"model": "schematic_scene", "style": "flat"}
        for invalid in (
            {"coils": True}, {"coils": 17}, {"x": float("nan")}, {"w": 0},
            {"x": .6, "w": .6}, {"end_color": "red"}, {"shading": "radial"}, {"bands": 3},
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, r"schematic_scene item\[0\]"):
                    asset_to_ir(dict(base, items=[{"kind": "tube_furnace_2d", **invalid}]), self.root / "a.yaml")

        items = [{"kind": "electrochemical_cell_2d", "shading": "flat", "liquid_fill": 0}]
        ir = asset_to_ir(dict(base, items=items), self.root / "a.yaml")
        svg, _, slide = _outputs(compile_spec(ir, self.root / "flat", "preview"))
        self.assertFalse(svg.findall(".//s:linearGradient", NS))
        self.assertFalse(slide.findall(".//a:gradFill", NS))
        self.assertIsNone(svg.find(".//s:path[@data-part='electrolyte']", NS))

        items = [{"kind": "core_shell_cutaway_2d"}]
        ir = asset_to_ir(dict(base, items=items), self.root / "a.yaml")
        objects = {node["object_id"]: node for node in ir["geometry_nodes"]}
        group = ir["scene_groups"][0]
        markup = [ET.tostring(render_svg_vector2d(group, objects, {}, 0, 0, 40, 40, placement_id=placement))
                  for placement in ("a", "b", "a")]
        self.assertEqual(markup[0], markup[2])
        ids = [set(re.findall(rb'<linearGradient id="([^"]+)"', output)) for output in markup]
        self.assertTrue(ids[0] and ids[1] and ids[0].isdisjoint(ids[1]))

    def _process(self):
        steps = [
            {"name": "Heat treatment", "condition": "Ar", "stage_color": "#286578", "asset": {
                "model": "schematic_scene", "items": [{"kind": "tube_furnace_2d"}]}},
            {"name": "Coat substrate", "stage_color": "#7A86A3", "asset": {
                "model": "schematic_scene", "items": [{"kind": "layered_device_2d"}]}},
            {"name": "Test selectivity", "stage_color": "#537E71", "asset": {
                "model": "schematic_scene", "items": [{"kind": "porous_membrane_2d"}]}},
        ]
        return dict(layout="continuous_process", journal_style="jacs", canvas=[150, 50], steps=steps)

    def test_continuous_process_has_aligned_track_native_shapes_and_evidence(self):
        flow = self._process()
        path = self.root / "flow.yaml"
        path.write_text(yaml.safe_dump(flow), encoding="utf-8")
        ir, result, snapshot = compile_flow_spec(load_flow_spec(path), path, self.root / "flow",
                                                 "preview", None, (), None, None)
        svg, pptx, _ = _outputs(result)
        bands = svg.findall(".//s:g[@data-kind='continuous_stage']", NS)
        self.assertEqual(len(bands), 3)
        native_tracks = [shape for shape in pptx.shapes if shape.name.startswith("continuous_stage_")]
        self.assertEqual(len(native_tracks), 3)
        self.assertEqual(ir["meta"]["style_profile"], "nature")
        self.assertFalse(ir["layout"]["connectors"])
        self.assertEqual([relation["evidence_type"] for relation in ir["scientific_relations"]], ["schematic"] * 2)
        self.assertTrue(all(node["style"]["chrome"] == "none" for node in ir["layout"]["nodes"]))
        self.assertEqual([step["name"] for step in snapshot["steps"]], [step["name"] for step in flow["steps"]])
        track_xml = [band.find("s:path[@data-part='conduit']", NS).get("d") for band in bands]
        track_top_ys = [float(d.split()[2]) for d in track_xml]
        self.assertEqual(track_top_ys, [35.] * 3)
        self.assertEqual(len({group.shapes[0].top for group in native_tracks}), 1)
        for left, right in zip(native_tracks, native_tracks[1:]):
            self.assertAlmostEqual((left.shapes[0].left + left.shapes[0].width - right.shapes[0].left) / 36000,
                                   .08, delta=.001)
        for first, second in zip(bands, bands[1:]):
            gradient1 = first.find("s:defs/s:linearGradient", NS)
            gradient2 = second.find("s:defs/s:linearGradient", NS)
            self.assertEqual(gradient1[-1].get("stop-color"), gradient2[0].get("stop-color"))

        flow["steps"][0]["arrow"] = "none"
        ir = flow_to_ir(flow, path)
        tracks = [node["params"]["stage_track"] for node in ir["geometry_nodes"]]
        self.assertTrue(tracks[0]["last"] and tracks[1]["first"])
        self.assertFalse(tracks[0]["arrow"])
        self.assertEqual(len(ir["scientific_relations"]), 1)
        flow["steps"][0]["arrow"] = "dashed"
        with self.assertRaisesRegex(ValueError, "mechanism_canvas"):
            flow_to_ir(flow, path)

    def test_journal_palette_defaults_and_mcp_discovery(self):
        catalogue = McpServer._tool_list_models(None, {})
        self.assertIn("continuous_process", catalogue["flow_layouts"])
        self.assertTrue(COMPOSITES.keys() <= set(catalogue["schematic_item_kinds"]))
        accents = set()
        for journal in ("nature", "jacs", "joule", "advanced_materials"):
            self.assertIn(journal, catalogue["journal_styles"])
            ir = asset_to_ir({"model": "schematic_scene", "paper_style": {"journal_style": journal},
                              "items": [{"kind": "tube_furnace_2d", "color": "#102030"}]}, self.root / "asset.yaml")
            item = ir["geometry_nodes"][0]["params"]["items"][0]
            self.assertEqual(item["color"], "#102030")
            self.assertEqual(item["end_color"], catalogue["journal_2d_palettes"][journal]["primary"])
            accents.add(item["accent_color"])
        self.assertEqual(len(accents), 4)


if __name__ == "__main__":
    unittest.main()
