"""Execute the user-facing quick start and verify the actual transparent crops."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import numpy as np

from lxml import etree
from PIL import Image
from pptx import Presentation

from sci_fig.asset_specs import MODELS, STYLE_PRESETS, asset_to_ir, load_asset_spec
from sci_fig.flow_specs import flow_to_ir, load_flow_spec
from sci_fig.paper_set import load_paper_manifest
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.modeling import build_asset
from sci_fig.skills_catalog import read_skill

ROOT = Path(__file__).resolve().parents[1]
SHOW = ROOT/"examples/showcase_v3"


class QuickStart(unittest.TestCase):
    def test_docs_and_skill(self):
        skill = read_skill("sci-fig-workflow")
        guide = (ROOT/"docs/quick_modeling_guide.md").read_text(encoding="utf8")
        for name in [*MODELS, *STYLE_PRESETS]:
            self.assertIn(name, skill)
        blocks = re.findall(r"```yaml\n(.*?)```", guide+"\n"+skill, re.S)
        self.assertGreaterEqual(len(blocks), 3)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Stage the relative inputs used by the Route 1 recipe in the same sandbox.
            for sample in ("rig.png", "inlet.png"):
                (root/sample).write_bytes((ROOT/"examples/journal_benchmark_open/06_bilingual_process_3d"/sample).read_bytes())
            asset_blocks = []
            for idx, block in enumerate(blocks):
                is_flow = "steps:" in block
                fname = "particle.yaml" if (idx == 0 and not is_flow) else f"doc_block_{idx}.yaml"
                path = root / fname
                path.write_text(block, encoding="utf8")
                if "figures:" in block:
                    load_paper_manifest(path)
                    continue
                if is_flow:
                    ir = flow_to_ir(load_flow_spec(path), path)
                else:
                    ir = asset_to_ir(load_asset_spec(path), path)
                    asset_blocks.append(path)
                self.assertEqual(validate_ir_v1(ir, root), [])
            example_path = asset_blocks[-1]
            out = root/"result"
            proc = subprocess.run([sys.executable,"-m","sci_fig.cli","asset","build",
                str(example_path),"--out",str(out),"--style","flat","--set","shell.thickness=0.16"],
                cwd=ROOT, capture_output=True, timeout=90)
            self.assertEqual(proc.returncode,0,proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["pixels"],512)
            saved = load_asset_spec(out/"asset_spec.json")
            self.assertEqual(saved["shell"]["thickness"],.16)
            self.assertEqual(saved["style"],"flat")
            shapes = Presentation(out/"figure_editable.pptx").slides[0].shapes
            self.assertFalse(any(s.shape_type==13 for s in shapes))
            with patch("sci_fig.modeling._run_chrome_raster", side_effect=AssertionError("unexpected raster")):
                build_asset(out/"asset_spec.json", out)

    def test_crystal_label_in_transparent_crop(self):
        from sci_fig.backends.render_engines import shutdown_persistent_workers
        self.addCleanup(shutdown_persistent_workers)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            build_asset(SHOW/"06_lattice.yaml", out)
            svg = etree.parse(str(out/"figure_editable.svg"))
            self.assertEqual(svg.xpath("string(//*[@id='overlay_site_lbl']/*[@data-halo-fg='true'])"),"Proposed vacancy")
            # Candidate label sits above the lattice, in a transparent margin.
            with Image.open(out/"asset.png") as im:
                crop = im.crop((280,45,480,80)).convert("RGBA")
                pixels = np.asarray(crop, dtype=int)
                self.assertTrue(((pixels[:,:,3] > 100) & (pixels[:,:,0] > pixels[:,:,1]+40)).any())
            with patch("sci_fig.modeling._run_chrome_raster", side_effect=AssertionError("unexpected raster")):
                result = build_asset(out/"asset_spec.json", out)
                self.assertEqual(result["cached_groups"],["scene"])

    def test_examples_portable(self):
        for path in SHOW.glob("0*.yaml"):
            self.assertIn(len(path.read_text(encoding="utf8").splitlines()),range(15,31))
            spec = load_asset_spec(path)
            self.assertIn(spec["model"],MODELS)
        with self.assertRaisesRegex(ValueError,"interstitial"):
            asset_to_ir({"model":"crystal","defect":"interstitial"},SHOW/"test.yaml")


if __name__ == "__main__":
    unittest.main()
