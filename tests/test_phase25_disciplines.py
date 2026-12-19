"""Pure-Python checks for cross-disciplinary geometry and journal layouts."""
from pathlib import Path
import unittest

from sci_fig.asset_specs import MODELS, asset_to_ir
from sci_fig.backends.geometry_python import _build_node_parts
from sci_fig.backends.material_library import validate_material_preset
from sci_fig.flow_specs import flow_to_ir, load_flow_spec
from sci_fig.ir.validator import validate_ir_v1

ROOT = Path(__file__).resolve().parents[1]


class DisciplineWorkflowTests(unittest.TestCase):
    def test_model_registry_materials_and_mesh_integrity(self):
        for name in ("layered_device", "nanocarrier", "cell_membrane", "separation_membrane",
                     "nanorod_array", "band_diagram", "energy_diagram", "catalytic_cycle"):
            self.assertIn(name, MODELS)
        for preset in ("lipid_shell", "rna_cargo", "ligand_tip", "porous_carbon", "satin_polymer"):
            self.assertEqual(validate_material_preset(preset), [])
        specs = [
            {"model": "nanocarrier", "cargo": "rna_helix", "ligands": 24,
             "core": {"material": "oxide", "radius": .52}, "shell": {"material": "polymer", "thickness": .18}},
            {"model": "cell_membrane", "organic_style": True, "endocytosis_pit": True, "n_lipids": 16, "n_rows": 9},
            {"model": "separation_membrane", "pore_rows": 5, "pore_cols": 7},
            {"model": "crystal", "cif": str(ROOT / "sci_fig" / "lif.cif"), "defect": "vacancy", "site": 2, "show_label": False},
        ]
        for i, spec in enumerate(specs):
            ir = asset_to_ir(spec, ROOT / "tests" / "inline.yaml", prefix=f"m{i}_", data_dir=ROOT / "build" / "phase25_test")
            node = ir["geometry_nodes"][0]
            parts = _build_node_parts(node, ir["visual_direction"]["color_semantics"],
                                      {e["id"]: e for e in ir["evidence"]},
                                      {e["id"]: e for e in ir["scientific_entities"]}, base_dir=ROOT / "build" / "phase25_test")
            self.assertGreater(sum(len(mesh.faces) for _, mesh, _ in parts), 100)
            for _, mesh, _ in parts:
                self.assertTrue(mesh.is_watertight, (spec["model"], mesh))

    def test_all_journal_flows_validate(self):
        seen_layouts = set()
        seen_profiles = set()
        for path in sorted((ROOT / "examples" / "disciplines_v3").glob("*/flow.yaml")):
            flow = load_flow_spec(path)
            seen_layouts.add(flow["layout"])
            seen_profiles.add(flow.get("journal_style", "advanced_materials"))
            ir = flow_to_ir(flow, path, data_dir=ROOT / "build" / "phase25_test")
            self.assertEqual(validate_ir_v1(ir, base_dir=ROOT / "build" / "phase25_test"), [], path.name)
            expected_letters = [chr((65 if flow.get("journal_style") == "science" else 97) + i) for i in range(len(flow["steps"]))]
            self.assertEqual([n["style"]["panel_letter"] for n in ir["layout"]["nodes"]], expected_letters)
        self.assertEqual(len(seen_layouts), 8)
        self.assertGreaterEqual(len(seen_profiles), 4)

    def test_callouts_and_2d_mixed_ir(self):
        path = ROOT / "examples" / "disciplines_v3" / "01_solid_state_battery" / "flow.yaml"
        ir = flow_to_ir(load_flow_spec(path), path, data_dir=ROOT / "build" / "phase25_test")
        self.assertGreaterEqual(len(ir["anchors"]), 3)
        self.assertTrue(any(a["annotation_id"].startswith("ann_s1_callout") for a in ir["layout"]["annotations"]))
        self.assertTrue(any(n["generator"] == "energy_profile" for n in ir["geometry_nodes"]))

    def test_publication_is_fail_closed(self):
        source = (ROOT / "sci_fig" / "export" / "publication.py").read_text(encoding="utf-8")
        self.assertNotIn("_fallback_project_raster", source)
        self.assertNotIn("fallback_im", source)


if __name__ == "__main__":
    unittest.main()
