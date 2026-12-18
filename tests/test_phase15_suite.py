"""End-to-end draft, mesh and label regression tests. No renderer needed."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
sys.path.insert(0, str(ROOT))

from examples.extensions.granular_section import build
from sci_fig.cli import main
from sci_fig.compositor.compiler import check_effective_ir_layout_hard_constraints, compile_figure_v1
from sci_fig.layout.narrative import plan_narrative_layout
from sci_fig.validation.publication_audit import audit_publication_compliance


def source(name):
    return json.loads((EXAMPLES / f"{name}.figure.json").read_text(encoding="utf-8"))


def plan(ir):
    return plan_narrative_layout(ir, base_dir=EXAMPLES)


class NarrativeTests(unittest.TestCase):
    def test_reflow_preserves_science_and_source(self):
        for name in ("lif_contact", "magnetite_carbon"):
            ir = source(name)
            self.assertEqual(plan(ir), ir)
            ir["layout"]["nodes"][0]["x_mm"] = 0
            before = deepcopy(ir)
            draft = plan(ir)
            self.assertEqual(draft, source(name))
            self.assertEqual(before, ir)
            ir["visual_direction"]["abstraction_level"] = "overview"
            panels = plan(ir)["layout"]["nodes"]
            self.assertEqual(len({n["w_mm"] for n in panels}), 1)
            self.assertNotEqual(panels[0]["w_mm"], draft["layout"]["nodes"][0]["w_mm"])

    def test_no_silent_rewrite(self):
        for key, value in (("locked_objects", ["obj_direct"]), ("user_overrides", {"view_direct": {"x_mm": 2}}),
                           ("render_cache", {"grp_direct": {}})):
            ir = source("lif_contact")
            ir["edit_state"][key] = value
            with self.assertRaises(ValueError):
                plan(ir)
        ir = source("lif_contact")
        ir["visual_direction"]["narrative_flow"] = "unknown"
        with self.assertRaisesRegex(ValueError, "narrative_flow"):
            plan(ir)

    def test_comparability_and_false_arrows(self):
        ir = source("lif_contact")
        ir["geometry_nodes"][0]["seed"] += 1
        with self.assertRaisesRegex(ValueError, "seed"):
            plan(ir)
        ir = source("lif_contact")
        ir["scene_groups"][0]["camera"]["eye"][0] += 1
        with self.assertRaisesRegex(ValueError, "camera"):
            plan(ir)
        ir = source("magnetite_carbon")
        ir["layout"]["connectors"].append(dict(connector_id="cut", from_node_id="view_coated",
            to_node_id="view_section", relation_id="rel_section", style="auto"))
        with self.assertRaisesRegex(ValueError, "coating"):
            plan(ir)
        ir = source("lif_contact")
        ir["layout"]["connectors"].append(dict(connector_id="step", from_node_id="view_direct",
            to_node_id="view_interlayer", relation_id="rel_interlayer", style="auto"))
        with self.assertRaisesRegex(ValueError, "process arrows"):
            plan(ir)

    def test_cli_writes_once(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            base = Path(tmp)
            (base / "extensions").mkdir()
            shutil.copy(EXAMPLES / "extensions/granular_section.py", base / "extensions")
            src = Path(shutil.copy(EXAMPLES / "lif_contact.figure.json", base))
            out = base / "draft.json"
            cmd = ["plan", str(src), "--out", str(out)]
            self.assertEqual(main(cmd), 0)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8")), source("lif_contact"))
            out.write_text("keep", encoding="utf-8")
            self.assertEqual(main(cmd), 1)
            self.assertEqual(out.read_text(encoding="utf-8"), "keep")

    def test_mesh_integrity(self):
        for name in ("lif_contact", "magnetite_carbon"):
            spec = source(name)["extensions"][0]
            self.assertEqual(sha256((EXAMPLES / spec["entry"]).read_bytes()).hexdigest(), spec["sha256"])
        meshes = {}
        for state in ("direct", "interlayer", "bare", "coated", "section"):
            parts = build({"state": state}, np.random.default_rng(42))["parts"]
            meshes[state] = [p["mesh"] for p in parts]
            for mesh in meshes[state]:
                self.assertTrue(mesh.is_watertight and mesh.is_winding_consistent and mesh.volume > 0)
        for a, b in (("direct", "interlayer"), ("bare", "coated"), ("coated", "section")):
            np.testing.assert_array_equal(meshes[a][0].vertices, meshes[b][0].vertices)
            np.testing.assert_array_equal(meshes[a][0].faces, meshes[b][0].faces)
        self.assertEqual(meshes["direct"][0].body_count, 154)
        _, metal, film = meshes["interlayer"]
        self.assertAlmostEqual(film.bounds[0, 2], metal.bounds[1, 2])
        self.assertAlmostEqual(film.bounds[1, 2], 0.)
        self.assertLess(meshes["section"][1].volume, meshes["coated"][1].volume)
        self.assertEqual(meshes["section"][1].body_count, 1)

    def test_off_canvas_in_preflight_and_build(self):
        for offset in ([-14, -16], [180, 0], [0, -80], [0, 80]):
            ir = source("lif_contact")
            ir["layout"]["annotations"][0]["offset_mm"] = offset
            with self.assertRaisesRegex(ValueError, "annotation_out_of_canvas"):
                plan(ir)
        ir = source("fe3o4_lif_multiscale")
        ir["visual_direction"]["modality"] = "vector_2d"
        ir["layout"]["annotations"][0]["offset_mm"] = [-300, 0]
        errors = check_effective_ir_layout_hard_constraints(ir, base_dir=EXAMPLES)
        self.assertIn("annotation_out_of_canvas", str(errors))
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "annotation_out_of_canvas"):
                compile_figure_v1(ir, Path(tmp), backend_tag="vector2d", base_dir=EXAMPLES)
            self.assertFalse((Path(tmp) / "figure_editable.svg").exists())
            self.assertFalse((Path(tmp) / "figure_editable.pptx").exists())

    def test_independent_svg_audit(self):
        project = EXAMPLES / "out_lif_contact.project"
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            for name in ("figure_editable.svg", "figure_editable.pptx", "figure_ir.json"):
                shutil.copy(project / name, dest)
            ir = json.loads((dest / "figure_ir.json").read_text(encoding="utf-8"))
            svg = dest / "figure_editable.svg"
            tree = ET.parse(svg)
            label = tree.find(".//*[@id='layer_annotations']/{*}text")
            for x, align, expected in (("15", "end", 0), ("0", "end", 1), ("180", "start", 1), ("0px", "end", 1), ("10 20", "start", 0)):
                label.attrib.update({"x": x, "text-anchor": align})
                tree.write(svg, encoding="utf-8")
                issues, _ = audit_publication_compliance(ir, dest)
                self.assertEqual(sum(i["code"] == "SVG_XML_INVALID" for i in issues), 0, issues)
                self.assertEqual(sum(i["code"] == "ANNOTATION_OUT_OF_CANVAS" for i in issues), expected, issues)


if __name__ == "__main__":
    unittest.main(verbosity=2)
