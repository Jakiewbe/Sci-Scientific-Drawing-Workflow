"""Phase 31 fallback chemistry, native artwork, and MCP critique regressions."""
from __future__ import annotations

import json
import math
import tempfile
import unittest
import zipfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

import yaml
from PIL import Image, ImageDraw

from sci_fig.asset_specs import asset_to_ir
from sci_fig.backends.molecule_adapter import _BUILTIN_SMILES, resolve_molecule_graph
from sci_fig.flow_specs import compile_flow_spec, flow_to_ir, load_flow_spec
from sci_fig.ir.ssot import resolve_ssot_layout
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.mcp.server import McpServer
from sci_fig.modeling import compile_spec
from sci_fig.paper_style import load_paper_style


NS = {
    "s": "http://www.w3.org/2000/svg",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}


def pptx_shapes(slide):
    shapes = {}
    for shape in slide.findall(".//p:spTree/*", NS):
        metadata = shape.find("./*/p:cNvPr", NS)
        if metadata is not None:
            shapes[metadata.get("name")] = shape
    return shapes


def endpoints(shape):
    xfrm = shape.find("p:spPr/a:xfrm", NS)
    offset = xfrm.find("a:off", NS)
    extent = xfrm.find("a:ext", NS)
    x, y = (int(offset.get(key)) / 36000 for key in ("x", "y"))
    w, h = (int(extent.get(key)) / 36000 for key in ("cx", "cy"))
    return ((x + w, x) if xfrm.get("flipH") in ("1", "true") else (x, x + w),
            (y + h, y) if xfrm.get("flipV") in ("1", "true") else (y, y + h))


def svg_super_pairs(svg):
    pairs = set()
    for text_el in svg.findall(".//s:text", NS):
        spans = text_el.findall("s:tspan", NS)
        for cur, nxt in zip(spans, spans[1:]):
            if (
                cur.get("data-script") is None
                and nxt.get("data-script") == "super"
                and float(nxt.get("dy") or 0.0) < 0.0
            ):
                pairs.add((cur.text or "", nxt.text or ""))
    return pairs


def pptx_super_pairs(slide):
    pairs = set()
    for para in slide.findall(".//a:p", NS):
        runs = para.findall("a:r", NS)
        for cur, nxt in zip(runs, runs[1:]):
            cur_rpr = cur.find("a:rPr", NS)
            nxt_rpr = nxt.find("a:rPr", NS)
            cur_base = int(cur_rpr.get("baseline", "0")) if cur_rpr is not None else 0
            nxt_base = int(nxt_rpr.get("baseline", "0")) if nxt_rpr is not None else 0
            if cur_base == 0 and nxt_base > 0:
                cur_t = cur.find("a:t", NS)
                nxt_t = nxt.find("a:t", NS)
                pairs.add((cur_t.text if cur_t is not None else "", nxt_t.text if nxt_t is not None else ""))
    return pairs


class Phase31PublicationPolishTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec = self.root / "recipe.yaml"

    def read_vectors(self, result):
        svg = ET.parse(result["svg_path"]).getroot()
        with zipfile.ZipFile(result["pptx_path"]) as zf:
            slide = ET.fromstring(zf.read("ppt/slides/slide1.xml"))
        self.assertIsNone(svg.find(".//s:image", NS))
        self.assertIsNone(slide.find(".//a:blip", NS))
        return svg, slide

    def test_all_builtin_stoichiometry_and_bond_graphs(self):
        # Expected drawn atoms (implicit H omitted) and covalent edges from
        # the formulas and bond orders of the named molecules.
        expected = {
            "O=C=O": (3, 2), "[C-]#[O+]": (2, 1), "O": (3, 2), "O=CO": (5, 4), "C": (5, 4),
            "c1ccccc1": (6, 6), "c1ccncc1": (6, 6), "Oc1ccccc1": (7, 7), "O=C(O)c1ccccc1": (9, 9),
            "O=C1OCCO1": (6, 6), "N": (4, 3), "NN": (6, 5), "N#N": (2, 1), "O=O": (2, 1),
            "OO": (4, 3), "[H][H]": (2, 1), "C=C": (2, 1), "CC": (2, 1), "CO": (2, 1),
            "CCO": (3, 2), "CCN": (3, 2), "CC(=O)O": (4, 3), "CC(=O)C": (4, 3), "C=O": (2, 1),
            "COC(=O)OC": (6, 5), "CCOC(=O)OC": (7, 6), "F[P](F)(F)(F)(F)F": (7, 6),
            "F[P-](F)(F)(F)(F)F": (7, 6), "C#C": (2, 1), "C=C=O": (3, 2),
            "CS": (2, 1), "CCl": (2, 1), "PF": (2, 1),
        }
        self.assertTrue(expected.keys() <= _BUILTIN_SMILES.keys())
        with patch("sci_fig.backends.molecule_adapter.has_rdkit", return_value=False):
            for smiles, (n_atoms, n_bonds) in expected.items():
                with self.subTest(smiles=smiles):
                    graph = resolve_molecule_graph({"smiles": smiles})
                    self.assertEqual(graph["source"], "builtin_verified_smiles")
                    points = [tuple(atom["xy"]) for atom in graph["atoms"]]
                    self.assertEqual(len(points), n_atoms)
                    self.assertEqual(len(set(points)), n_atoms)
                    for axis in zip(*points):
                        self.assertAlmostEqual(min(axis) + max(axis), 0, places=4)
                        self.assertLessEqual(max(map(abs, axis)), 1)
                    edges = set()
                    adjacency = [set() for _ in points]
                    for b in graph["bonds"]:
                        i, j = b["i"], b["j"]
                        self.assertTrue(0 <= i < n_atoms and 0 <= j < n_atoms and i != j)
                        self.assertIn(b["order"], (1, 2, 3))
                        self.assertGreater(math.dist(points[i], points[j]), 0.05)
                        edges.add(tuple(sorted((i, j))))
                        adjacency[i].add(j)
                        adjacency[j].add(i)
                    self.assertEqual(len(edges), n_bonds)
                    self.assertEqual(len(graph["bonds"]), n_bonds)
                    reached = {0}
                    for _ in points:
                        reached.update(j for i in tuple(reached) for j in adjacency[i])
                    self.assertEqual(len(reached), n_atoms)

    def test_aromatic_carbonyl_and_coordination_topology(self):
        for smiles, ring_n, oxygen_n in (("c1ccccc1", 0, 0), ("c1ccncc1", 1, 0),
                                          ("Oc1ccccc1", 0, 1), ("O=C(O)c1ccccc1", 0, 2)):
            with self.subTest(smiles=smiles):
                graph = _BUILTIN_SMILES[smiles]
                symbols = [a["symbol"] for a in graph["atoms"]]
                self.assertEqual(Counter(symbols)["N"], ring_n)
                self.assertEqual(Counter(symbols)["O"], oxygen_n)
                # Iteratively remove substituent leaves. The surviving ring
                # must have six degree-two vertices with alternating bond orders.
                edges = [(b["i"], b["j"], b["order"]) for b in graph["bonds"]]
                for _ in symbols:
                    degree = Counter(i for a, b, _ in edges for i in (a, b))
                    edges = [(a, b, order) for a, b, order in edges if degree[a] > 1 and degree[b] > 1]
                self.assertEqual(sorted(Counter(i for a, b, _ in edges for i in (a, b)).values()), [2] * 6)
                self.assertEqual(Counter(order for _, _, order in edges), {1: 3, 2: 3})
                for idx in {i for a, b, _ in edges for i in (a, b)}:
                    self.assertEqual(sorted(order for a, b, order in edges if idx in (a, b)), [1, 2])
        for smiles, oxygen_n in (("CC(=O)O", 2), ("CC(=O)C", 1), ("COC(=O)OC", 3),
                                  ("CCOC(=O)OC", 3), ("O=C(O)c1ccccc1", 2)):
            graph = _BUILTIN_SMILES[smiles]
            symbols = [a["symbol"] for a in graph["atoms"]]
            self.assertEqual(symbols.count("O"), oxygen_n)
            pairs = [(b["i"], b["j"]) for b in graph["bonds"] if b["order"] == 2
                     and {symbols[b["i"]], symbols[b["j"]]} == {"C", "O"}]
            self.assertEqual(len(pairs), 1, smiles)
            carbonyl = next(i for i in pairs[0] if symbols[i] == "C")
            self.assertEqual(sum(carbonyl in (b["i"], b["j"]) for b in graph["bonds"]), 3)
        # Hexafluorophosphate's legacy spelling also resolves with RDKit available.
        with patch("sci_fig.backends.molecule_adapter.has_rdkit", return_value=True):
            pf6 = resolve_molecule_graph({"smiles": "F[P](F)(F)(F)(F)F"})
        for graph, symbol, n in ((pf6, "P", 6), (_BUILTIN_SMILES["N"], "N", 3)):
            elements = [a["symbol"] for a in graph["atoms"]]
            center = elements.index(symbol)
            degree = Counter(i for b in graph["bonds"] for i in (b["i"], b["j"]))
            self.assertEqual(degree.pop(center), n)
            self.assertEqual(list(degree.values()), [1] * n)
        self.assertEqual(pf6["atoms"][0]["charge"], -1)
        for smiles in ("CCO", "CCN"):
            a, b, c = [atom["xy"] for atom in _BUILTIN_SMILES[smiles]["atoms"]]
            ab, bc, ac = math.dist(a, b), math.dist(b, c), math.dist(a, c)
            self.assertAlmostEqual((ab * ab + bc * bc - ac * ac) / (2 * ab * bc), -0.5)

    def test_skeletal_labeled_pad_is_editable_and_carbon_is_implicit(self):
        with patch("sci_fig.backends.molecule_adapter.has_rdkit", return_value=False):
            for i, (smiles, elements) in enumerate((("Oc1ccccc1", 1), ("O=C(O)c1ccccc1", 2), ("COC(=O)OC", 3))):
                with self.subTest(smiles=smiles):
                    ir = asset_to_ir({"model": "molecule", "style": "flat", "smiles": smiles,
                                      "display": "skeletal"}, self.spec)
                    svg, slide = self.read_vectors(compile_spec(ir, self.root / f"mol{i}", "preview"))
                    pads = svg.findall(".//s:circle[@data-element]", NS)
                    self.assertEqual([p.get("data-element") for p in pads], ["O"] * elements)
                    self.assertTrue(all(p.get("stroke") == "none" and p.get("fill") == "#FFFFFF" for p in pads))
                    self.assertEqual(sum((t.text or "").startswith("O") for t in svg.findall(".//s:tspan", NS)), elements)
                    pads = [s for n, s in pptx_shapes(slide).items() if n.startswith("mol_atom_") and not n.endswith("_label")]
                    # Several same-element pads share the editable shape name.
                    self.assertTrue(pads and all(p.find("p:spPr/a:ln/a:noFill", NS) is not None for p in pads))
                    self.assertFalse(any(name.endswith(("_C", "_C_label", "_H", "_H_label"))
                                         for name in pptx_shapes(slide) if name.startswith("mol_atom_")))
                    self.assertEqual(sum((t.text or "").startswith("O") for t in slide.findall(".//a:t", NS)), elements)

    def test_carbon_hiding_preserves_highlighted_and_isolated_atoms(self):
        carbons = [{"symbol": "C", "xy": [0, 0]}, {"symbol": "C", "xy": [1, 0]},
                   {"symbol": "H", "xy": [0, 1]}, {"symbol": "C", "xy": [-1, 0]}]
        bonds = [{"i": 0, "j": 1}, {"i": 0, "j": 2}]
        for display, n, strokes in (("skeletal", 2, {"none", "#D97706"}),
                                     ("ball_stick", 4, {"#334155", "#475569", "#D97706"})):
            ir = asset_to_ir({"model": "molecule", "title": "Atoms", "style": "flat", "display": display,
                              "atoms": carbons, "bonds": bonds, "highlight_atoms": [1]}, self.spec)
            svg, slide = self.read_vectors(compile_spec(ir, self.root / display, "preview"))
            pads = svg.findall(".//s:circle[@data-element]", NS)
            self.assertEqual(len(pads), n)
            self.assertEqual({pad.get("stroke") for pad in pads}, strokes)
            labels = [t.text for t in slide.findall(".//a:t", NS)]
            self.assertEqual(labels.count("C"), n if display == "skeletal" else n - 1)
            self.assertEqual(labels.count("H"), int(display == "ball_stick"))

        # Charged carbon ([C-]#[O+]) stays visible in skeletal mode and charged terminal O is never rewritten to OH.
        with patch("sci_fig.backends.molecule_adapter.has_rdkit", return_value=False):
            co_ir = asset_to_ir({"model": "molecule", "style": "flat", "smiles": "[C-]#[O+]", "display": "skeletal"}, self.spec)
            co_svg, co_slide = self.read_vectors(compile_spec(co_ir, self.root / "co_charged", "preview"))
            co_svg_super = svg_super_pairs(co_svg)
            co_ppt_super = pptx_super_pairs(co_slide)
            self.assertIn(("C", "−"), co_svg_super)
            self.assertIn(("O", "+"), co_svg_super)
            self.assertIn(("C", "−"), co_ppt_super)
            self.assertIn(("O", "+"), co_ppt_super)
            self.assertNotIn("baseline-shift", ET.tostring(co_svg, encoding="unicode"))
        oxy_ir = asset_to_ir({
            "model": "molecule", "style": "flat", "display": "skeletal",
            "atoms": [{"symbol": "C", "xy": [0.0, 0.0]}, {"symbol": "O", "xy": [1.0, 0.0], "charge": -1}],
            "bonds": [{"i": 0, "j": 1, "order": 1}],
        }, self.spec)
        oxy_svg, oxy_slide = self.read_vectors(compile_spec(oxy_ir, self.root / "oxy_charged", "preview"))
        oxy_texts = ["".join(t.itertext()) for t in oxy_svg.findall(".//s:text", NS)]
        self.assertIn(("O", "−"), svg_super_pairs(oxy_svg))
        self.assertIn(("O", "−"), pptx_super_pairs(oxy_slide))
        self.assertNotIn("OH", oxy_texts)

        # Multivalent charges (|charge| >= 2) render with structured superscript magnitude + sign in SVG & PPTX.
        multi_ir = asset_to_ir({
            "model": "molecule", "style": "flat", "display": "skeletal",
            "atoms": [{"symbol": "Fe", "xy": [0.0, 0.0], "charge": 3}, {"symbol": "O", "xy": [1.0, 0.0], "charge": -2}],
            "bonds": [{"i": 0, "j": 1, "order": 1}],
        }, self.spec)
        multi_svg, multi_slide = self.read_vectors(compile_spec(multi_ir, self.root / "multi_charged", "preview"))
        multi_svg_super = svg_super_pairs(multi_svg)
        multi_ppt_super = pptx_super_pairs(multi_slide)
        self.assertIn(("Fe", "3+"), multi_svg_super)
        self.assertIn(("O", "2−"), multi_svg_super)
        self.assertIn(("Fe", "3+"), multi_ppt_super)
        self.assertIn(("O", "2−"), multi_ppt_super)
        self.assertNotIn("baseline-shift", ET.tostring(multi_svg, encoding="unicode"))

    def write_flow(self, **fields):
        base = {
            "title": "Mechanism", "style": "flat", "layout": "mechanism_canvas",
            "canvas": [180, 112], "steps": [
                {"id": "a", "x": .05, "y": .36, "w": .26, "h": .24,
                 "asset": {"model": "molecule", "title": "Reactant", "smiles": "O=C=O"}},
                {"id": "b", "x": .65, "y": .36, "w": .29, "h": .24,
                 "asset": {"model": "molecule", "title": "Product", "smiles": "N#N"}},
            ],
        }
        base.update(fields)
        self.spec.write_text(yaml.safe_dump(base, allow_unicode=True), encoding="utf-8")
        return load_flow_spec(self.spec)

    def test_connector_geometry_and_backward_compatible_default(self):
        connections = [
            {"from": "a", "to": "b", "style": "curved_arrow", "bend_mm": 18,
             "condition_top": "Return", "condition_bottom": "Recovery"},
            {"from": "a", "to": "b", "style": "curved_arrow", "bend_mm": -18},
            {"from": "a", "to": "b", "style": "curved_arrow"},
            {"from": "a", "to": "b", "style": "reversible_arrow",
             "evidence_type": "hypothetical"},
        ]
        flow = self.write_flow(connections=connections)
        ir, output, _ = compile_flow_spec(flow, self.spec, self.root / "mechanism", "preview",
                                          style=None, changes=(), samples=None, paper_style=None)
        self.assertEqual(validate_ir_v1(ir), [])
        self.assertTrue(all(n["style"]["numbering"] == "none" for n in ir["layout"]["nodes"]))
        self.assertTrue(all(n["style"]["asset_fit"] == "fill" for n in ir["layout"]["nodes"]))
        self.assertNotIn("bend_mm", ir["layout"]["connectors"][2])
        svg, slide = self.read_vectors(output)
        shapes = pptx_shapes(slide)
        for i, bend in enumerate((18, -18, -5.5), start=1):
            name = f"topology_{i}"
            arr_g = svg.find(f".//s:g[@id='{name}'][@data-arrow='true']", NS)
            self.assertIsNotNone(arr_g)
            path = arr_g.find("s:path", NS)
            head = arr_g.find("s:polygon[@data-arrowhead='end']", NS)
            self.assertIsNotNone(path)
            self.assertIsNotNone(head)
            _, x1, y1, q, cx, cy, qx2, qy2 = path.get("d").split()
            self.assertEqual(q, "Q")
            x1, y1, cx, cy, qx2, qy2 = map(float, (x1, y1, cx, cy, qx2, qy2))
            x2, y2 = map(float, head.get("points").split()[0].split(","))
            # Trimmed quadratic Bezier apex lies near (y1+y2)/2 + bend/2 on the same side
            mid_y = 0.25 * y1 + 0.5 * cy + 0.25 * qy2
            self.assertEqual(math.copysign(1, mid_y - (y1 + y2) / 2), math.copysign(1, bend))
            self.assertAlmostEqual(mid_y - (y1 + y2) / 2, bend / 2, delta=0.8)
            segments = [shapes[f"{name}_segment_{j:02}"] for j in range(1, 13)]
            self.assertAlmostEqual(endpoints(segments[5])[1][1] - (y1 + y2) / 2, bend / 2, delta=0.02)
            self.assertEqual(sum(s.find(".//a:tailEnd[@type='triangle']", NS) is not None for s in segments), 1)
            self.assertIsNotNone(segments[-1].find(".//a:tailEnd[@type='triangle']", NS))
            self.assertTrue(all(s.find("p:spPr/a:effectLst", NS) is not None for s in segments))
            if i == 1:
                apex = (y1 + y2) / 2 + bend / 2
                for label, shape_name in (("Return", "lbl_topology_1"), ("Recovery", "sub_topology_1")):
                    text = next(t for t in svg.findall(".//s:text", NS) if "".join(t.itertext()) == label)
                    self.assertGreater(float(text.get("y")) - 2, apex)
                    y = shapes[shape_name].find("p:spPr/a:xfrm/a:off", NS).get("y")
                    self.assertGreater(int(y) / 36000, apex)
        group = svg.find(".//s:g[@id='topology_4'][@data-reversible='true']", NS)
        forward_g, reverse_g = group.findall("s:g[@data-arrow='true']", NS)
        forward, reverse = forward_g.find("s:line", NS), reverse_g.find("s:line", NS)
        self.assertLess(float(forward.get("x1")), float(forward.get("x2")))
        self.assertGreater(float(reverse.get("x1")), float(reverse.get("x2")))
        self.assertAlmostEqual(float(reverse.get("y1")) - float(forward.get("y2")), 1.7, places=2)
        for leg_g, leg in ((forward_g, forward), (reverse_g, reverse)):
            self.assertIsNotNone(leg_g.find("s:polygon[@data-arrowhead='end']", NS))
            self.assertIsNone(leg_g.find("s:polygon[@data-arrowhead='start']", NS))
            self.assertIn("stroke-dasharray", leg.attrib)
        pptx_y = []
        for i, sign in ((1, 1), (2, -1)):
            shape = shapes[f"topology_4_{i}"]
            ((x1, x2), (y1, y2)) = endpoints(shape)
            pptx_y.append(y1)
            self.assertAlmostEqual(y1, y2, places=3)
            self.assertGreater((x2 - x1) * sign, 0)
            self.assertIsNotNone(shape.find(".//a:tailEnd[@type='triangle']", NS))
            self.assertIsNotNone(shape.find(".//a:prstDash", NS))
        self.assertAlmostEqual(pptx_y[1] - pptx_y[0], 1.7, places=3)

    def test_bend_schema_in_base_and_modality_override(self):
        flow = self.write_flow(connections=[{"from": "a", "to": "b", "style": "curved_arrow", "bend_mm": -40}])
        ir = flow_to_ir(flow, self.spec)
        override = {"connector_id": "topology_1", "bend_mm": 40}
        ir["layout"]["modality_overrides"] = {"vector": {"connectors": [override]}}
        self.assertEqual(validate_ir_v1(ir), [])
        self.assertEqual(resolve_ssot_layout(ir)["layout"]["connectors"][0]["bend_mm"], 40)
        override["bend_mm"] = 41
        self.assertTrue(any("bend_mm" in error for error in validate_ir_v1(ir)))

    def test_schematic_scene_and_opt_in_numbering(self):
        style = load_paper_style("editorial_vector")
        items = [
            {"kind": "vessel_2d", "x": .10, "y": .42, "w": .36, "h": .48},
            {"kind": "photon_wave", "x": .06, "y": .10, "w": .36, "h": .26, "label": "hν"},
            {"kind": "nanoparticle_2d", "x": .47, "y": .40, "w": .24, "h": .48, "label": "Catalyst", "color": "#123456"},
            {"kind": "energy_level_mini", "x": .75, "y": .40, "w": .19, "h": .46},
        ]
        flow = self.write_flow(paper_style="editorial_vector", connections=[])
        flow["steps"][0].update(panel_letter="S1", asset={"model": "schematic_scene", "items": items, "title": "Scene"})
        flow["steps"][1]["numbering"] = "step"
        self.spec.write_text(yaml.safe_dump(flow, allow_unicode=True), encoding="utf-8")
        ir, result, _ = compile_flow_spec(load_flow_spec(self.spec), self.spec, self.root / "scene", "preview",
                                          style=None, changes=(), samples=None, paper_style=None)
        node, second = ir["layout"]["nodes"]
        self.assertEqual(node["style"]["asset_fit"], "fill")
        self.assertEqual(node["style"]["panel_letter"], "S1")
        self.assertEqual(node["style"]["numbering"], "panel_letter")
        self.assertEqual(second["style"]["numbering"], "step")
        clean = ir["geometry_nodes"][0]["params"]["items"]
        self.assertEqual(clean[0]["liquid_color"], style["palette"]["medium"])
        self.assertEqual(clean[1]["color"], style["palette"]["accent"])
        self.assertEqual(clean[2]["color"], "#123456")
        self.assertEqual(clean[3]["color"], style["palette"]["accent"])
        svg, slide = self.read_vectors(result)
        liquid = svg.find(".//s:polygon[@data-kind='vessel_liquid']", NS)
        self.assertEqual(liquid.get("fill"), style["palette"]["medium"])
        self.assertEqual(liquid.get("fill-opacity"), "0.55")
        vessel = svg.find(".//s:polygon[@data-kind='vessel_2d']", NS)
        xs = [float(point.split(",")[0]) for point in vessel.get("points").split()]
        self.assertGreater(max(xs) - min(xs), items[0]["w"] * node["h_mm"])
        self.assertEqual(len(svg.findall(".//s:circle[@data-kind='nanoparticle_2d']", NS)), 3)
        self.assertEqual(len(svg.findall(".//s:rect[@data-kind='energy_level_mini']", NS)), 2)
        self.assertTrue({"hν", "Catalyst"}.issubset({t.text for t in svg.findall(".//s:tspan", NS)}))
        self.assertTrue({"hν", "Catalyst"}.issubset({t.text for t in slide.findall(".//a:t", NS)}))
        shapes = pptx_shapes(slide)
        for suffix in ("vessel_liquid", "nanoparticle_2d_highlight_2", "energy_level_mini_band_1", "energy_level_mini_transition"):
            self.assertTrue(any(name.endswith(suffix) for name in shapes), suffix)
        liquid_shape = next(s for name, s in shapes.items() if name.endswith("vessel_liquid"))
        self.assertIsNotNone(liquid_shape.find(".//a:alpha[@val='55000']", NS))
        jump = next(s for name, s in shapes.items() if name.endswith("energy_level_mini_transition"))
        self.assertIsNotNone(jump.find(".//a:tailEnd[@type='triangle']", NS))

    def test_critique_mcp_reads_audit_safely_and_suggests_repairs(self):
        workspace = self.root / "workspace"
        project = workspace / "result"
        project.mkdir(parents=True)
        server = McpServer(workspace)
        server.protocol_version = "2025-06-18"

        def call(name, **args):
            response = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                              "params": {"name": name, "arguments": args}})
            payload = response["result"]["structuredContent"]
            data = json.dumps(payload, ensure_ascii=False)
            self.assertNotIn("<workspace>", data)
            self.assertNotIn(workspace.as_posix(), data)
            self.assertNotIn(str(workspace).replace("\\", "\\\\"), data)
            return payload

        image = Image.new("RGBA", (96, 72), (0, 0, 0, 0))
        ImageDraw.Draw(image).rectangle((12, 12, 82, 58), fill="#224466")
        image.save(project / "figure.png")
        good = call("critique_figure", out_dir="result")
        self.assertEqual(good["verdict"], "PASS")
        self.assertEqual(good["recommended_actions"], [])
        self.assertIsNone(good["audit"])
        self.assertTrue((workspace / good["inspection"]["inspection_image"]).is_file())
        ImageDraw.Draw(image).rectangle((0, 0, 20, 20), fill="#224466")
        image.save(project / "figure.png")
        # Real read-only schema audit with an invalid IR and a host path to redact.
        raw = json.dumps({"meta": {"figure_id": str(workspace / "secret")}})
        (project / "figure_ir.json").write_text(raw, encoding="utf-8")
        bad = call("critique_figure", out_dir="result", image="figure.png", journal="custom")
        self.assertTrue(bad["ok"])
        self.assertEqual(bad["verdict"], "NEEDS_REVISION")
        self.assertEqual(bad["audit"]["overall_status"], "FAIL")
        self.assertEqual(bad["audit"]["figure_id"], "secret")
        self.assertEqual((project / "figure_ir.json").read_text(encoding="utf-8"), raw)
        self.assertIn("EDGE_CLIPPED", {i["code"] for i in bad["recommended_actions"]})
        self.assertTrue(all(a["message_zh"] and a["suggested_patch"] for a in bad["recommended_actions"]))
        for args, code in (({"out_dir": "../outside"}, "PATH_TRAVERSAL"),
                           ({"out_dir": "result", "image": "../outside.png"}, "PATH_TRAVERSAL"),
                           ({"out_dir": "result", "image": str(project / "figure.png")}, "PATH_OUTSIDE_WORKSPACE")):
            self.assertEqual(call("critique_figure", **args)["error_code"], code)
        catalogue = call("list_models")
        self.assertIn("nanoparticle_2d", catalogue["schematic_item_kinds"])
        self.assertIn("energy_level_mini", catalogue["schematic_item_kinds"])

        # Default unnumbered mechanism_canvas must pass full audit + critique_figure cleanly (no false SVG_STRUCTURE_INCOMPLETE).
        mech_dir = workspace / "mech_clean"
        mech_spec = workspace / "mech_clean.yaml"
        mech_spec.write_text(yaml.safe_dump({
            "title": "Clean mechanism", "style": "flat", "layout": "mechanism_canvas", "canvas": [180, 110],
            "steps": [
                {"id": "a", "x": .08, "y": .32, "w": .28, "h": .30,
                 "asset": {"model": "schematic_scene", "title": "Donor",
                           "items": [{"kind": "photon_wave", "x": .1, "y": .2, "w": .8, "h": .5, "label": "hν"}]}},
                {"id": "b", "x": .64, "y": .32, "w": .28, "h": .30,
                 "asset": {"model": "schematic_scene", "title": "Acceptor",
                           "items": [{"kind": "nanoparticle_2d", "x": .2, "y": .15, "w": .6, "h": .7, "label": "NP"}]}},
            ],
            "connections": [{"from": "a", "to": "b", "style": "reversible_arrow", "condition_top": "e^-"}],
        }, allow_unicode=True), encoding="utf-8")
        compile_flow_spec(load_flow_spec(mech_spec), mech_spec, mech_dir, "preview", None, (), None, None)
        preview_img = Image.new("RGBA", (180, 110), (255, 255, 255, 255))
        ImageDraw.Draw(preview_img).rectangle((24, 24, 156, 86), fill="#2B6CB0")
        preview_img.save(mech_dir / "figure.png", dpi=(300, 300))
        mech_crit = call("critique_figure", out_dir="mech_clean", image="figure.png", journal="custom")
        self.assertTrue(mech_crit["ok"], mech_crit)
        self.assertEqual(mech_crit["audit"]["overall_status"], "PASS", mech_crit["audit"])
        self.assertEqual(mech_crit["verdict"], "PASS", mech_crit)

        # Style-profile inherited evidence_display='none' (e.g. advanced_materials with numbering='none' only) also passes.
        am_ir = json.loads((mech_dir / "figure_ir.json").read_text(encoding="utf-8"))
        am_ir["meta"]["style_profile"] = "advanced_materials"
        for node in am_ir["layout"]["nodes"]:
            if node.get("kind") == "scene_group":
                node["style"] = {"numbering": "none", "asset_fit": "fill"}
        am_dir = workspace / "mech_am"
        compile_spec(am_ir, am_dir, "preview")
        preview_img.save(am_dir / "figure.png", dpi=(300, 300))
        am_crit = call("critique_figure", out_dir="mech_am", image="figure.png", journal="custom")
        self.assertTrue(am_crit["ok"], am_crit)
        self.assertEqual(am_crit["audit"]["overall_status"], "PASS", am_crit["audit"])
        self.assertEqual(am_crit["verdict"], "PASS", am_crit)

    def test_friendly_hints_and_bend_validation(self):
        for spec, error in [
            ({"model": "molecul"}, r"ASSET_MODEL_UNSUPPORTED molecul.*Hint:.*model: molecule"),
            ({"model": "molecule", "style": "scientific_2.5"}, r"Unsupported style scientific_2.5.*Hint:.*style: scientific_2.5d"),
            ({"model": "molecule"}, r"molecule requires smiles or explicit atoms and bonds.*Hint:.*smiles:"),
            ({"model": "schematic_scene"}, r"requires a non-empty items list.*Hint:.*items:"),
            ({"model": "schematic_scene", "items": [{"kind": "vessel_2d", "liquid_color": "blue"}]},
             r"Use quoted '#RRGGBB' colors.*Hint:.*'#334155'"),
        ]:
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, error):
                asset_to_ir(spec, self.spec)
        with self.assertRaisesRegex(ValueError, "Unsupported layout.*Hint:.*layout: mechanism_canvas"):
            self.write_flow(layout="mechanism_canva")
        with self.assertRaisesRegex(ValueError, "Hint:.*paper_style: nature_cool"):
            load_paper_style("nature_col", self.spec)
        for bend in (-41, 41, True, "-5.5"):
            with self.subTest(bend=bend), self.assertRaisesRegex(ValueError, r"number in \[-40, 40\]"):
                self.write_flow(connections=[{"from": "a", "to": "b", "bend_mm": bend}])


if __name__ == "__main__":
    unittest.main()
