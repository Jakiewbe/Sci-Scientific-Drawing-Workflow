"""Phase 36 guards for the 15 editorial and 15 discipline examples."""
from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg
from sci_fig.flow_specs import compile_flow_spec, load_flow_spec
from sci_fig.validation.critique import audit_figure_project

EDITORIAL = ROOT / "examples" / "editorial_2d"
DISCIPLINES = ROOT / "examples" / "disciplines_v3"


class Phase36CorpusAndExamples(unittest.TestCase):
    def test_fifteen_editorial_specs_have_native_vector_contract(self):
        specs = sorted(EDITORIAL.glob("*.yaml"))
        self.assertEqual(len(specs), 15)
        with tempfile.TemporaryDirectory(prefix="phase36_2d_") as tmp:
            out_root = Path(tmp)
            for spec in specs:
                with self.subTest(spec=spec.name):
                    flow = load_flow_spec(spec)
                    out = out_root / spec.stem
                    out.mkdir(parents=True, exist_ok=True)
                    compile_flow_spec(flow, spec, out, "final", None, (), None, None)
                    report = audit_figure_project(out, journal_preset="nature_double", base_dir=out_root)
                    self.assertEqual(report["overall_status"], "PASS", report.get("issues"))
                    self.assertEqual(report["summary"]["errors"], 0)
                    self.assertEqual(report["summary"]["warnings"], 0)
                    root = ET.parse(out / "figure_editable.svg").getroot()
                    self.assertEqual(len(root.findall(".//{http://www.w3.org/2000/svg}image")), 0)
                    with ZipFile(out / "figure_editable.pptx") as deck:
                        slide_xml = b"\n".join(deck.read(name) for name in deck.namelist() if name.startswith("ppt/slides/"))
                    self.assertNotIn(b"<a:blip", slide_xml)

    def test_fifteen_discipline_flows_and_external_plots_are_contained(self):
        flows = sorted(DISCIPLINES.glob("*/flow.yaml"))
        self.assertEqual(len(flows), 15)
        for path in flows:
            with self.subTest(flow=path.parent.name):
                flow = load_flow_spec(path)
                self.assertTrue(flow["steps"])
                for step in flow["steps"]:
                    asset = step["asset"]
                    if not isinstance(asset, dict) or asset.get("model") != "plot_svg":
                        continue
                    svg_path = path.parent / asset["svg_file"]
                    self.assertTrue(svg_path.is_file())
                    digest = hashlib.sha256(svg_path.read_bytes()).hexdigest()
                    inspect = inspect_and_sanitize_external_svg(svg_path, path.stem, expected_sha=digest)
                    self.assertTrue(inspect.has_native_text)
                    self.assertFalse(inspect.outlined_text_detected)

    def test_corpus_report_preserves_actual_api_boundary(self):
        data = json.loads((ROOT / "docs" / "research" / "journal_visual_corpus.json").read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], "phase36-europepmc-figure-corpus-v2")
        self.assertEqual(data["errors"], [])
        self.assertEqual(data["successful_buckets"], 10)
        self.assertEqual(data["returned_rows"], 2500)
        self.assertEqual(data["returned_rows"], sum(bucket["returned"] for bucket in data["buckets"].values()))
        self.assertLessEqual(data["returned_rows"], data["requested_rows"])

    def test_all_editable_example_svgs_use_illustrator_xlink_images(self):
        paths = sorted((ROOT / "examples").rglob("figure_editable.svg"))
        self.assertTrue(paths)
        xlink_href = "{http://www.w3.org/1999/xlink}href"
        for path in paths:
            with self.subTest(path=path.relative_to(ROOT)):
                raw = path.read_text(encoding="utf-8")
                self.assertIn('xmlns:xlink="http://www.w3.org/1999/xlink"', raw)
                self.assertNotIn("ns0:", raw)
                root = ET.fromstring(raw)
                for image in root.iter("{http://www.w3.org/2000/svg}image"):
                    href = image.get(xlink_href)
                    self.assertIsNotNone(href)
                    self.assertTrue(href.startswith("data:image/png;base64,"))
                self.assertIsNone(re.search(r'<image\b[^>]*(?<!xlink:)href="data:', raw))


if __name__ == "__main__":
    unittest.main()
