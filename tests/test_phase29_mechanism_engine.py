"""Phase 29 mechanism topology and native vector element coverage."""
from __future__ import annotations

import json
import re
import tempfile
import uuid
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml

from sci_fig.asset_specs import asset_to_ir
from sci_fig.flow_specs import flow_to_ir, load_flow_spec
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.modeling import compile_spec
from sci_fig.backends.molecule_adapter import _BUILTIN_SMILES
from sci_fig.paper_style import apply_paper_style_to_asset, load_paper_style


class Phase29MechanismEngineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec_path = self.root / "inline.yaml"


    def _compile(self, ir):
        out = self.root / f"out-{uuid.uuid4().hex}"
        result = compile_spec(ir, out, "preview")
        self.assertTrue(Path(result["svg_path"]).is_file())
        self.assertTrue(Path(result["pptx_path"]).is_file())
        return result

    def test_molecule_short_dsl_and_schematic_scene_are_native_vectors(self):
        for model, kwargs in (
            ("molecule", {"smiles": "O=C=O", "display": "skeletal"}),
            ("schematic_scene", {"items": [
                {"kind": "electrode_plate", "x": .1, "y": .2, "w": .8, "h": .12, "color": "#3B82F6"},
                {"kind": "electron_arrow", "x": .15, "y": .48, "w": .7, "h": .1, "color": "#0F766E"},
                {"kind": "ion_badge", "x": .4, "y": .7, "w": .2, "h": .16, "label": "Li+"},
            ]}),
        ):
            ir = asset_to_ir({"model": model, "style": "flat", **kwargs}, self.spec_path)
            self.assertEqual(validate_ir_v1(ir), [])
            result = self._compile(ir)
            svg = Path(result["svg_path"]).read_text(encoding="utf-8")
            self.assertTrue(any(tag in svg for tag in ("<line", "<circle", "<polyline", "<rect")))
            with zipfile.ZipFile(result["pptx_path"]) as zf:
                xml = "".join(zf.read(n).decode("utf-8", "ignore") for n in zf.namelist() if n.startswith("ppt/slides/slide"))
            self.assertNotIn("<a:blip", xml)

    def test_mechanism_canvas_topology_zones_and_reversible_connector(self):
        flow_path = self.root / "mechanism.yaml"
        flow_path.write_text(yaml.safe_dump({
            "title": "Charge transfer cycle", "style": "flat", "layout": "mechanism_canvas", "canvas": [180, 110],
            "steps": [
                {"id": "reactant", "asset": {"model": "molecule", "style": "flat", "smiles": "O"}, "x": .05, "y": .25, "w": .25, "h": .25},
                {"id": "active", "asset": {"model": "schematic_scene", "style": "flat", "items": [{"kind": "ion_badge", "x": .2, "y": .3, "w": .6, "h": .4, "label": "Li+"}]}, "x": .65, "y": .25, "w": .25, "h": .25},
            ],
            "connections": [{"from": "reactant", "to": "active", "style": "reversible_arrow", "condition_top": "oxidation", "condition_bottom": "reduction"}],
            "zones": [{"id": "cycle", "title": "reversible mechanism", "x": .02, "y": .05, "w": .96, "h": .9, "dashed": True}],
        }), encoding="utf-8")
        ir = flow_to_ir(load_flow_spec(flow_path), flow_path)
        self.assertEqual(validate_ir_v1(ir), [])
        self.assertEqual(ir["layout"]["connectors"][0]["style"], "reversible_arrow")
        result = self._compile(ir)
        svg = Path(result["svg_path"]).read_text(encoding="utf-8")
        root = ET.fromstring(svg)
        ns = {"svg": "http://www.w3.org/2000/svg"}
        pair = root.find(".//svg:g[@data-reversible='true']", ns)
        self.assertIsNotNone(pair)
        legs = pair.findall("svg:g[@data-arrow='true']", ns)
        self.assertEqual(len(legs), 2)
        forward, reverse = legs
        f_line, r_line = forward.find("svg:line", ns), reverse.find("svg:line", ns)
        self.assertIsNotNone(forward.find("svg:polygon[@data-arrowhead='end']", ns))
        self.assertIsNotNone(reverse.find("svg:polygon[@data-arrowhead='end']", ns))
        self.assertLess(float(f_line.get("x1")), float(f_line.get("x2")))
        self.assertGreater(float(r_line.get("x1")), float(r_line.get("x2")))
        self.assertIn("zone_cycle", svg)
        self.assertIn("oxidation", svg)
        with zipfile.ZipFile(result["pptx_path"]) as zf:
            slide_xml = "".join(zf.read(n).decode("utf-8", "ignore") for n in zf.namelist() if n.startswith("ppt/slides/slide"))
        self.assertIn('<a:alpha val="55000"', slide_xml)
        self.assertNotIn("conditions", svg)
        for node in ir["layout"]["nodes"]:
            self.assertGreaterEqual(node["w_mm"], 30.0)
            self.assertGreaterEqual(node["h_mm"], 20.0)
            self.assertGreaterEqual(node["x_mm"], 0.0)
            self.assertLessEqual(node["x_mm"] + node["w_mm"], 180.0)
            self.assertGreaterEqual(node["y_mm"], 0.0)
            self.assertLessEqual(node["y_mm"] + node["h_mm"], 110.0)
        for zone in ir["layout"]["zones"]:
            self.assertLessEqual(zone["x_mm"] + zone["w_mm"], 180.0)
            self.assertLessEqual(zone["y_mm"] + zone["h_mm"], 110.0)

    def test_hypothetical_auto_and_single_condition_are_not_duplicated(self):
        flow_path = self.root / "hypo.yaml"
        flow_path.write_text(yaml.safe_dump({
            "title": "Hypothetical path", "style": "flat", "layout": "mechanism_canvas", "canvas": [160, 100],
            "steps": [
                {"id": "a", "asset": {"model": "molecule", "smiles": "O"}, "x": .1, "y": .2, "w": .25, "h": .25},
                {"id": "b", "asset": {"model": "molecule", "smiles": "O=C=O"}, "x": .6, "y": .2, "w": .25, "h": .25},
            ],
            "connections": [{"from": "a", "to": "b", "evidence_type": "hypothetical", "style": "auto", "condition_top": "test only"}],
        }), encoding="utf-8")
        ir = flow_to_ir(load_flow_spec(flow_path), flow_path)
        self.assertEqual(ir["layout"]["connectors"][0]["style"], "dashed_arrow")
        self.assertEqual(ir["layout"]["connectors"][0]["label"], "test only")
        self.assertNotIn("sublabel", ir["layout"]["connectors"][0])
        self.assertNotIn("conditions", ir["scientific_relations"][0])
        result = self._compile(ir)
        svg = Path(result["svg_path"]).read_text(encoding="utf-8")
        self.assertEqual(svg.count("test only"), 1)
        self.assertIn("stroke-dasharray", svg)

    def test_catalytic_cycle_accepts_custom_intermediates(self):
        ir = asset_to_ir({
            "model": "catalytic_cycle", "style": "flat", "center_motif": "single_atom_custom", "metal": "Co", "center_label": "Co–N4",
            "steps": [
                {"label": "A*", "adsorbate": "co", "incoming": "CO", "highlight_arc": True},
                {"label": "B*", "adsorbate": "cooh", "step_note": "PCET", "outgoing": "H2O", "reversible": True},
                {"label": "P", "adsorbate": "bare"},
            ],
        }, self.spec_path)
        self.assertEqual(validate_ir_v1(ir), [])
        result = self._compile(ir)
        svg = Path(result["svg_path"]).read_text(encoding="utf-8")
        self.assertIn("Co", svg)
        self.assertIn("PCET", svg)
        self.assertIn('data-arrowhead="start"', svg)
        self.assertIn('data-arrowhead="end"', svg)
        self.assertNotIn("<marker", svg)

    def test_catalytic_cycle_accepts_short_molecule_dsl_intermediate(self):
        ir = asset_to_ir({
            "model": "catalytic_cycle", "style": "flat", "center_label": "Co–N4",
            "steps": [
                {"label": "CO₂*", "molecule": {"smiles": "O=C=O"}, "incoming": "CO₂"},
                {"label": "COOH*", "molecule": {"smiles": "O=CO"}, "step_note": "PCET"},
                {"label": "P", "adsorbate": "bare"},
            ],
        }, self.spec_path)
        self.assertEqual(validate_ir_v1(ir), [])
        result = self._compile(ir)
        svg = Path(result["svg_path"]).read_text(encoding="utf-8")
        root = ET.fromstring(svg)
        ns = {"svg": "http://www.w3.org/2000/svg"}
        co2_structured = []
        for text_el in root.findall(".//svg:text", ns):
            spans = text_el.findall("svg:tspan", ns)
            for cur, nxt in zip(spans, spans[1:]):
                if (
                    (cur.text or "").endswith("CO")
                    and nxt.get("data-script") == "sub"
                    and nxt.text == "2"
                    and float(nxt.get("dy") or 0.0) > 0.0
                ):
                    co2_structured.append("".join(text_el.itertext()))
        self.assertIn("CO2", co2_structured)
        self.assertIn("CO2*", co2_structured)
        self.assertNotIn("baseline-shift", svg)
        self.assertIn("PCET", svg)

    def test_phase29_catalogue_skeletal_paper_style_and_pptx_alpha(self):
        self.assertGreaterEqual(len(_BUILTIN_SMILES), 25)
        for key in ("O=C=O", "[C-]#[O+]", "O", "O=CO", "C", "N#N", "O=O", "OO", "C=C", "CCO", "c1ccccc1", "c1ccncc1", "Oc1ccccc1", "O=C(O)c1ccccc1", "O=C1OCCO1", "COC(=O)OC", "CCOC(=O)OC", "F[P](F)(F)(F)(F)F"):
            self.assertIn(key, _BUILTIN_SMILES)
        sk = asset_to_ir({"model": "molecule", "style": "flat", "smiles": "c1ccccc1", "display": "skeletal"}, self.spec_path)
        bs = asset_to_ir({"model": "molecule", "style": "flat", "smiles": "c1ccccc1", "display": "ball_stick"}, self.spec_path)
        sk_svg = Path(self._compile(sk)["svg_path"]).read_text(encoding="utf-8")
        bs_svg = Path(self._compile(bs)["svg_path"]).read_text(encoding="utf-8")
        self.assertNotEqual(sk_svg, bs_svg)
        self.assertNotIn("font-size=\"7.00px\"", sk_svg)
        self.assertGreater(bs_svg.count("<circle"), sk_svg.count("<circle"))
        styled = apply_paper_style_to_asset({"model": "schematic_scene", "items": [{"kind": "photon_wave"}]}, load_paper_style("science_crisp"))
        self.assertIn("color", styled["items"][0])
        scene = asset_to_ir({"model": "schematic_scene", "style": "flat", "items": [
            {"kind": "photon_wave", "x": .05, "y": .05, "w": .4, "h": .2},
            {"kind": "thermal_waves", "x": .55, "y": .05, "w": .4, "h": .2},
            {"kind": "curved_flow", "x": .05, "y": .35, "w": .4, "h": .2},
            {"kind": "bracket", "x": .55, "y": .35, "w": .4, "h": .2},
            {"kind": "membrane_strip", "x": .05, "y": .65, "w": .4, "h": .15},
            {"kind": "molecule_inline", "smiles": "O=C=O", "x": .55, "y": .62, "w": .4, "h": .25},
        ]}, self.spec_path)
        result = self._compile(scene)
        with zipfile.ZipFile(result["pptx_path"]) as zf:
            xml = "".join(zf.read(n).decode("utf-8", "ignore") for n in zf.namelist() if n.startswith("ppt/slides/slide"))
        self.assertGreaterEqual(xml.count("schematic_"), 10)
        self.assertIn("membrane_pore_0", xml)
        self.assertIn("curved_flow_11", xml)
        self.assertIn("photon_23", xml)
        self.assertIn("<a:alpha", xml)


if __name__ == "__main__":
    unittest.main()
