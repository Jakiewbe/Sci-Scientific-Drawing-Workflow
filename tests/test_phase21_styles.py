from pathlib import Path
import tempfile
import unittest

from pptx import Presentation
from sci_fig.asset_specs import STYLE_PRESETS, asset_to_ir, load_asset_spec
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.modeling import compile_spec

ROOT = Path(__file__).resolve().parents[1]/"examples"/"showcase_v3"


class Styles(unittest.TestCase):
    def test_all_style_contracts(self):
        with tempfile.TemporaryDirectory() as tmp:
            for src in sorted(ROOT.glob("0*.yaml")):
                for style in STYLE_PRESETS:
                    dest=Path(tmp)/src.stem/style
                    ir=asset_to_ir(dict(load_asset_spec(src),style=style),src,data_dir=dest)
                    self.assertEqual(validate_ir_v1(ir,dest),[],(src,style))
                    if style in ("flat","scientific_2.5d"):
                        result=compile_spec(ir,dest,"preview")
                        self.assertEqual(result["rendered_groups"],[])
                        shapes=Presentation(result["pptx_path"]).slides[0].shapes
                        self.assertFalse(any(s.shape_type==13 for s in shapes))
                        self.assertGreater(len(shapes),3)


if __name__=="__main__":
    unittest.main()
