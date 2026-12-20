"""Phase 32 natural-language workflow, native schematic primitives and critique checks."""
from __future__ import annotations

import shutil
import unittest
import zipfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

import yaml

from sci_fig.asset_specs import SCHEMATIC_ITEM_KINDS, asset_to_ir
from sci_fig.backends.molecule_adapter import _BUILTIN_SMILES, resolve_molecule_graph
from sci_fig.flow_specs import compile_flow_spec, flow_to_ir, load_flow_spec
from sci_fig.modeling import compile_spec
from sci_fig.validation.critique import _audit_composition

NS = {
    "s": "http://www.w3.org/2000/svg",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}


class Phase32EndToEndPolishTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / ".tmp" / "phase32_test"
        self.root.mkdir(parents=True, exist_ok=True)
        self.spec_path = self.root / "scene.json"

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_schematic_primitives_and_inline_skeletal_are_native(self):
        spec = {"model": "schematic_scene", "style": "flat", "items": [
            {"kind": "text_callout", "x": .04, "y": .03, "w": .42, "h": .12, "text": r"ΔG = -0.42 eV", "font_pt": 7, "align": "left", "bg_color": "#F8FAFC"},
            {"kind": "reaction_profile_mini", "x": .04, "y": .20, "w": .42, "h": .34, "levels": ["* + CO_2", "*COOH", "*CO", "CO(g)"], "barrier_heights": [.6, 1.0, .4]},
            {"kind": "transfer_arc", "x": .03, "y": .60, "w": .90, "h": .22, "x1": .10, "y1": .78, "x2": .90, "y2": .78, "bend": -8, "dashed": True, "label": "e^-"},
            {"kind": "molecule_inline", "smiles": "O=C=O", "display": "skeletal", "x": .56, "y": .04, "w": .34, "h": .18},
            {"kind": "molecule_inline", "smiles": "[O-]S(=O)(=O)[O-]", "display": "skeletal", "x": .56, "y": .26, "w": .34, "h": .22},
        ]}
        ir = asset_to_ir(spec, self.spec_path)
        result = compile_spec(ir, self.root / "out", "preview")
        svg_text = Path(result["svg_path"]).read_text(encoding="utf-8")
        svg_root = ET.fromstring(svg_text)
        # Skeletal molecule_inline renders white strokeless pads so bonds never pierce letters.
        pads = svg_root.findall(".//s:circle[@data-element]", NS)
        self.assertGreaterEqual(len(pads), 7)
        self.assertTrue(all(p.get("fill") == "#FFFFFF" and p.get("stroke") == "none" for p in pads))
        # Reaction profile barrier curves stay inside panel bounds (peak_y >= top margin, not inverted min()).
        barrier_paths = [p for p in svg_root.findall(".//s:path", NS) if p.get("stroke-dasharray") == "1.1,0.8"]
        self.assertEqual(len(barrier_paths), 3)
        peak_ys = [float(p.get("d").split()[5]) for p in barrier_paths]
        self.assertGreater(min(peak_ys), 0.0)
        self.assertNotEqual(round(peak_ys[0], 2), round(peak_ys[1], 2))
        self.assertIn("<tspan>e</tspan>", svg_text)
        self.assertIn("O⁻", "".join(t.text or "" for t in svg_root.findall(".//s:tspan", NS)))

        with zipfile.ZipFile(result["pptx_path"]) as zf:
            slide_xml = zf.read("ppt/slides/slide1.xml").decode("utf-8", "ignore")
        slide_root = ET.fromstring(slide_xml)
        self.assertIn("text_callout", slide_xml)
        self.assertIn("profile_level_0", slide_xml)
        self.assertIn("transfer_arc_11", slide_xml)
        self.assertIn("mol_O_pad", slide_xml)
        self.assertIn("O⁻", "".join(t.text or "" for t in slide_root.findall(".//a:t", NS)))
        # Connectors emitted via _line() must strip default PowerPoint shadows.
        connectors = slide_root.findall(".//p:cxnSp", NS)
        self.assertTrue(connectors and all(c.find("p:spPr/a:effectLst", NS) is not None for c in connectors))
        self.assertEqual(len([x for x in SCHEMATIC_ITEM_KINDS if x in ("text_callout", "reaction_profile_mini", "transfer_arc")]), 3)

    def test_catalogue_topology_and_friendly_missing_rdkit_hint(self):
        self.assertGreaterEqual(len(_BUILTIN_SMILES), 50)
        with patch("sci_fig.backends.molecule_adapter.has_rdkit", return_value=False):
            # DMSO: central S bonded to O(=) and two methyl C atoms
            dmso = resolve_molecule_graph({"smiles": "CS(=O)C"})
            self.assertEqual(Counter(a["symbol"] for a in dmso["atoms"]), Counter({"S": 1, "O": 1, "C": 2}))
            s_idx = next(i for i, a in enumerate(dmso["atoms"]) if a["symbol"] == "S")
            self.assertEqual(sum(1 for b in dmso["bonds"] if s_idx in (b["i"], b["j"])), 3)

            # DMF: 5 heavy atoms (C3 N O), N bonded to 3 carbons
            dmf = resolve_molecule_graph({"smiles": "CN(C)C=O"})
            self.assertEqual(Counter(a["symbol"] for a in dmf["atoms"]), Counter({"C": 3, "N": 1, "O": 1}))
            n_idx = next(i for i, a in enumerate(dmf["atoms"]) if a["symbol"] == "N")
            self.assertEqual(sum(1 for b in dmf["bonds"] if n_idx in (b["i"], b["j"])), 3)

            # DEC: 8 heavy atoms (C5 O3), central carbonyl carbon bonded to 3 oxygens
            dec = resolve_molecule_graph({"smiles": "CCOC(=O)OCC"})
            self.assertEqual(Counter(a["symbol"] for a in dec["atoms"]), Counter({"C": 5, "O": 3}))
            self.assertEqual(sum(b["order"] == 2 for b in dec["bonds"]), 1)

            # LiPF6: ionic pair (Li+ detached, P- 6-coordinate)
            lipf6 = resolve_molecule_graph({"smiles": "LiPF6"})
            self.assertEqual(Counter(a["symbol"] for a in lipf6["atoms"]), Counter({"Li": 1, "P": 1, "F": 6}))
            li_idx = next(i for i, a in enumerate(lipf6["atoms"]) if a["symbol"] == "Li")
            p_idx = next(i for i, a in enumerate(lipf6["atoms"]) if a["symbol"] == "P")
            self.assertEqual(sum(1 for b in lipf6["bonds"] if li_idx in (b["i"], b["j"])), 0)
            self.assertEqual(sum(1 for b in lipf6["bonds"] if p_idx in (b["i"], b["j"])), 6)
            self.assertEqual(lipf6["atoms"][li_idx].get("charge"), 1)
            self.assertEqual(lipf6["atoms"][p_idx].get("charge"), -1)

            # Acetaldehyde (CC=O / CH3CHO): 2C, 1O, 1H — never carboxylic acid (2O)
            for smi in ("CC=O", "CH3CHO"):
                ald = resolve_molecule_graph({"smiles": smi})
                self.assertEqual(Counter(a["symbol"] for a in ald["atoms"]), Counter({"C": 2, "O": 1, "H": 1}))

            # Oxyanions: SO4^2-, ClO4-, ClO3-, NO3-
            so4 = resolve_molecule_graph({"smiles": "[O-]S(=O)(=O)[O-]"})
            self.assertEqual(Counter(a["symbol"] for a in so4["atoms"]), Counter({"S": 1, "O": 4}))
            self.assertEqual(sum(a.get("charge", 0) for a in so4["atoms"]), -2)
            clo3 = resolve_molecule_graph({"smiles": "[O-]Cl(=O)=O"})
            self.assertEqual(Counter(a["symbol"] for a in clo3["atoms"]), Counter({"Cl": 1, "O": 3}))
            self.assertEqual(sum(a.get("charge", 0) for a in clo3["atoms"]), -1)

            with self.assertRaisesRegex(ValueError, r'sci-fig\[chemistry\]'):
                resolve_molecule_graph({"smiles": "C1=CC=CC=C1N(=O)=O"})

    def test_mock_rdkit_path_preserves_normalized_coordinates(self):
        fake = {"atoms": [{"symbol": "C", "xy": [0.0, 0.0]}, {"symbol": "O", "xy": [2.0, 0.0], "charge": -1}], "bonds": [{"i": 0, "j": 1, "order": 2}], "source": "rdkit"}
        with patch("sci_fig.backends.molecule_adapter.has_rdkit", return_value=True), patch("sci_fig.backends.molecule_adapter._from_rdkit_smiles", return_value=fake):
            graph = resolve_molecule_graph({"smiles": "CO"})
        self.assertEqual(graph["source"], "rdkit")
        self.assertEqual(graph["atoms"][1]["charge"], -1)
        self.assertAlmostEqual(graph["atoms"][0]["xy"][0], -1.0)
        self.assertAlmostEqual(graph["atoms"][1]["xy"][0], 1.0)

    def test_auto_facing_ports_prevent_reverse_arrow_piercing(self):
        spec = self.root / "mech_ports.yaml"
        spec.write_text(yaml.safe_dump({
            "title": "Ports", "style": "flat", "layout": "mechanism_canvas", "canvas": [180, 110],
            "steps": [
                {"id": "left", "x": .05, "y": .25, "w": .35, "h": .45, "asset": {"model": "molecule", "smiles": "O=C=O"}},
                {"id": "right", "x": .60, "y": .25, "w": .35, "h": .45, "asset": {"model": "molecule", "smiles": "N#N"}},
            ],
            "connections": [
                {"from": "left", "to": "right", "style": "reversible_arrow"},
                {"from": "right", "to": "left", "style": "curved_arrow", "bend_mm": -12},
            ],
        }, allow_unicode=True), encoding="utf-8")
        ir = flow_to_ir(load_flow_spec(spec), spec)
        fwd, rev = ir["layout"]["connectors"]
        self.assertEqual((fwd["from_port"], fwd["to_port"]), ("right", "left"))
        self.assertEqual((rev["from_port"], rev["to_port"]), ("top", "top"))

    def test_composition_critique_reports_actionable_warnings_and_clears_on_curve(self):
        ir = {
            "meta": {"canvas_mm": {"width": 180, "height": 110}},
            "layout": {
                "mode": "mechanism_canvas",
                "nodes": [
                    {"node_id": "a", "kind": "scene_group", "x_mm": 4, "y_mm": 4, "w_mm": 20, "h_mm": 15, "label": "A very long label that should be shortened substantially"},
                    {"node_id": "b", "kind": "scene_group", "x_mm": 48, "y_mm": 4, "w_mm": 20, "h_mm": 15},
                    {"node_id": "mid", "kind": "scene_group", "x_mm": 26, "y_mm": 2, "w_mm": 20, "h_mm": 19},
                ],
                "connectors": [{"connector_id": "c1", "from_node_id": "a", "to_node_id": "b", "from_port": "right", "to_port": "left"}],
            },
            "geometry_nodes": [
                {"generator": "schematic_scene", "params": {"items": [
                    {"kind": "text_callout", "color": c}
                    for c in ("#FF0000", "#00CC00", "#0044FF", "#FFAA00", "#CC00CC", "#00CCCC", "#AA5500")
                ]}}
            ],
        }
        issues = _audit_composition(ir)
        codes = {i["code"] for i in issues}
        self.assertTrue({"CONNECTOR_CROSSES_NODE", "LAYOUT_BALANCE_SKEWED", "LABEL_TEXT_DENSE", "COLOR_PALETTE_FRAGMENTED"} <= codes, codes)
        for issue in issues:
            self.assertIn("message_zh", issue)
            self.assertIn("suggested_patch", issue)

        # Routing around mid via bottom-to-bottom curved_arrow + bend_mm clears CONNECTOR_CROSSES_NODE.
        ir["layout"]["connectors"][0].update(from_port="bottom", to_port="bottom", style="curved_arrow", bend_mm=14.0)
        codes_after = {i["code"] for i in _audit_composition(ir)}
        self.assertNotIn("CONNECTOR_CROSSES_NODE", codes_after)

    def test_skill_protocol_mentions_phase32_loop(self):
        text = Path("skills/figure-grill-interview/SKILL.md").read_text(encoding="utf-8")
        for keyword in ("mechanism_canvas", "reaction_profile_mini", "transfer_arc", "critique_figure", "Figure Brief"):
            self.assertIn(keyword, text)


if __name__ == "__main__":
    unittest.main()
