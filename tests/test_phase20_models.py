import unittest
from pathlib import Path

from sci_fig.asset_specs import asset_to_ir, load_asset_spec
from sci_fig.backends.geometry_python import _build_node_parts
from sci_fig.ir.validator import validate_ir_v1

ROOT = Path(__file__).resolve().parents[1]/"examples"/"showcase_v3"


class Models(unittest.TestCase):
    def test_examples(self):
        files = sorted(ROOT.glob("0*.yaml"))
        self.assertEqual(len(files),7)
        for f in files:
            spec=load_asset_spec(f)
            ir=asset_to_ir(spec,f)
            self.assertEqual(validate_ir_v1(ir,f.parent),[],f.name)
            if spec["model"]=="crystal":
                self.assertEqual(ir["geometry_nodes"][0]["evidence_type"],"data_derived")
                self.assertEqual(ir["layout"]["projected_overlays"][0]["evidence_type"],"schematic")
            if spec["model"]=="interface":
                self.assertEqual(len(ir["geometry_nodes"]),4)
                self.assertTrue(all(x["kind"]=="occluded_path" for x in ir["layout"]["projected_overlays"]))

    def test_closed_sections(self):
        f=ROOT/"03_shell.yaml"
        for angle in ("quarter","half","wedge","none"):
            ir=asset_to_ir(dict(load_asset_spec(f),cutaway=angle),f)
            parts=_build_node_parts(ir["geometry_nodes"][0],ir["visual_direction"]["color_semantics"],{},{})
            self.assertEqual(len(parts),2)
            for name,mesh,_ in parts:
                self.assertTrue(mesh.is_volume,(angle,name))

    def test_bounds(self):
        for spec in [dict(model="beaker",particles=-5),dict(model="nanosheet",loading=1.5),
                     dict(model="core_shell_particle",cutaway=260),dict(model="porous_sphere",porosity=.99)]:
            with self.assertRaises(ValueError):
                asset_to_ir(spec,ROOT/"test.yaml")


if __name__=="__main__":
    unittest.main()
