"""Phase 19 lightweight AssetSpec to Figure IR contract."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
import unittest

from sci_fig.modeling import override
from sci_fig.asset_specs import asset_to_ir, load_asset_spec
from sci_fig.flow_specs import flow_to_ir, load_flow_spec
from sci_fig.ir.validator import validate_ir_v1


ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = ROOT / "examples" / "asset_specs"


class AssetSpecTests(unittest.TestCase):
    def test_yaml_subset_loads_nested_blocks(self):
        spec = load_asset_spec(SPEC_DIR / "core_shell_particle.yaml")
        self.assertEqual(spec["model"], "core_shell_particle")
        self.assertEqual(spec["shell"]["thickness"], 0.08)

    def test_supported_models_validate(self):
        for model in ("beaker", "core_shell_particle", "porous_sphere", "nanosheet", "crystal"):
            ir = asset_to_ir({"model": model, "style": "soft_3d", "quality": "preview"}, SPEC_DIR / "beaker.yaml")
            self.assertEqual(validate_ir_v1(ir, ROOT / "examples"), [], model)
            self.assertEqual(len(ir["geometry_nodes"]), 1)
            self.assertEqual(len(ir["scene_groups"]), 1)
            self.assertEqual(ir["visual_direction"]["narrative_flow"], "single_asset")

    def test_style_changes_lookdev_without_changing_generator(self):
        flat = asset_to_ir({"model": "beaker", "style": "flat"}, SPEC_DIR / "beaker.yaml")
        cover = asset_to_ir({"model": "beaker", "style": "cover"}, SPEC_DIR / "beaker.yaml")
        self.assertEqual(flat["geometry_nodes"][0]["generator"], cover["geometry_nodes"][0]["generator"])
        self.assertNotEqual(flat["visual_direction"]["lookdev"]["preset"], cover["visual_direction"]["lookdev"]["preset"])

    def test_each_example_and_unknown_parameters(self):
        for path in SPEC_DIR.glob("*.yaml"):
            ir = asset_to_ir(load_asset_spec(path),path)
            self.assertFalse(validate_ir_v1(ir, path.parent), path)
        with self.assertRaisesRegex(ValueError, "Unknown option"):
            asset_to_ir(dict(model="beaker",liqid_fill=.4),SPEC_DIR/"a.yaml")

    def test_json_and_dotted_edits(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td)/"source.json"
            source.write_text(json.dumps(dict(model="core_shell_particle")))
            spec = load_asset_spec(source)
            override(spec, ["shell.thickness=0.17","shell.color=#AB3321","azimuth=57"])
            ir = asset_to_ir(spec, source)
            self.assertEqual(ir["geometry_nodes"][0]["params"]["shell_thickness"],.17)
            self.assertIn("#AB3321",ir["visual_direction"]["color_semantics"].values())
            self.assertEqual(json.loads(source.read_text()),dict(model="core_shell_particle"))

    def test_unknown_model_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "ASSET_MODEL_UNSUPPORTED"):
            asset_to_ir({"model": "not_a_scientific_object"}, SPEC_DIR / "beaker.yaml")

    def test_flow_composes_independent_assets(self):
        path = ROOT / "examples" / "flows" / "materials_workflow.yaml"
        flow = load_flow_spec(path)
        ir = flow_to_ir(flow, path)
        self.assertEqual(len(ir["geometry_nodes"]), 3)
        self.assertEqual(len(ir["scene_groups"]), 3)
        self.assertEqual(len(ir["layout"]["connectors"]), 2)
        self.assertEqual(validate_ir_v1(ir, ROOT / "examples"), [])


if __name__ == "__main__":
    unittest.main()
