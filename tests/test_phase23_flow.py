"""FlowSpec composition, native editability, and changed-step isolation."""
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from pptx import Presentation
from sci_fig.backends.render_engines import shutdown_persistent_workers
from sci_fig.flow_specs import build_flow, load_flow_spec, flow_to_ir
from sci_fig.ir.validator import validate_ir_v1

ROOT = Path(__file__).resolve().parents[1]/"examples/showcase_v3"


class FlowTests(unittest.TestCase):
    def test_two_rows_and_evidence(self):
        path = ROOT/"flow.yaml"
        flow = load_flow_spec(path)
        flow["layout"] = "two_rows"
        flow["steps"][0]["asset"] = "06_lattice.yaml"
        ir = flow_to_ir(flow, path)
        self.assertEqual(validate_ir_v1(ir, ROOT), [])
        self.assertEqual(ir["evidence"][0]["tier"], "data_derived")
        self.assertEqual(ir["layout"]["projected_overlays"][0]["evidence_type"], "schematic")
        self.assertEqual(len(ir["scene_groups"][-1]["member_object_ids"]), 4)
        self.assertEqual([a["from_port"] for a in ir["layout"]["connectors"]], ["right","bottom","left"])
        self.assertEqual(len(ir["layout"]["projected_overlays"]), 5)

    def test_edit(self):
        self.addCleanup(shutdown_persistent_workers)
        with tempfile.TemporaryDirectory() as tmp:
            path, out = Path(tmp)/"flow.json", Path(tmp)/"out"
            flow = {"steps":[{"name":"Coating", "asset":{"model":"core_shell_particle"}},
                             {"name":"Transport", "asset":{"model":"nanosheet"}}]}
            path.write_text(json.dumps(flow))
            first = build_flow(path, out, "preview")
            self.assertEqual(first["rendered_groups"], ["s1_scene", "s2_scene"])
            unchanged = out/"assets_standalone/step_02.png"
            original = unchanged.read_bytes()
            second = build_flow(path, out, "preview", changes=["1.shell.thickness=0.18"])
            self.assertEqual(second["rendered_groups"], ["s1_scene"])
            self.assertEqual(second["cached_groups"], ["s2_scene"])
            self.assertEqual(original, unchanged.read_bytes())
            third = build_flow(path, out, "preview", changes=["1.shell.thickness=0.18", "2.condition=Li⁺"])
            self.assertFalse(third["rendered_groups"])
            self.assertEqual(len(third["cached_groups"]),2)
            self.assertIn("Li", (out/"figure_editable.svg").read_text(encoding="utf8"))
            shapes = Presentation(out/"figure_editable.pptx").slides[0].shapes
            self.assertEqual(sum(s.shape_type==13 for s in shapes),2)
            self.assertTrue(any(s.shape_type==9 for s in shapes))
            self.assertTrue(any(s.has_text_frame and "Li" in s.text for s in shapes))
            with Image.open(out/"figure_300dpi.png") as im:
                self.assertAlmostEqual(im.info["dpi"][0],300,places=1)
            with Image.open(unchanged) as im:
                self.assertEqual(im.size,(512,512))
                self.assertEqual(im.mode,"RGBA")
            self.assertTrue((out/"figure.pdf").read_bytes().startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
