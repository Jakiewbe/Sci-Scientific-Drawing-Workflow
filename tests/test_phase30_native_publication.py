"""Phase 30 native publication checks.

The suite stays host-independent while asserting the structural contracts that
the Chromium and PowerPoint COM acceptance run consumes.
"""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
import uuid
import zipfile
from pathlib import Path

from PIL import Image
from pptx import Presentation

from sci_fig.asset_specs import asset_to_ir
from sci_fig.backends.render_vector2d import _embed_svg_blip_with_png_fallback
from sci_fig.compositor.chem_text import parse_chem_runs, parse_rich_runs
from sci_fig.compositor.layout_guard import estimate_text_bbox_mm, measure_text_width_mm
from sci_fig.flow_specs import flow_to_ir, load_flow_spec
from sci_fig.modeling import compile_spec


class Phase30NativePublicationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / ".tmp" / f"phase30-{uuid.uuid4().hex}"
        self.root.mkdir(parents=True)
        self.spec_path = self.root / "inline.yaml"

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _compile(self, spec):
        out = self.root / f"out-{uuid.uuid4().hex}"
        ir = asset_to_ir(spec, self.spec_path)
        result = compile_spec(ir, out, "preview")
        self.assertTrue(Path(result["svg_path"]).is_file())
        self.assertTrue(Path(result["pptx_path"]).is_file())
        return result

    def test_scientific_symbols_and_rich_scripts(self):
        text = r"\alpha + \Beta \rightarrow Li^+ + e^- \rightleftharpoons \Delta G \leq 0"
        normal = "".join(segment for segment, mode in parse_chem_runs(text) if mode == "normal")
        self.assertIn("α", normal)
        self.assertIn("Β", normal)
        self.assertIn("→", normal)
        self.assertIn("⇌", normal)
        self.assertIn("Δ", normal)
        self.assertIn("≤", normal)
        runs = parse_rich_runs(r"$\mu$ + Li^+ + h\nu + 4.027 \AA + \top")
        self.assertTrue(any(seg == "μ" for seg, _mode, _italic in runs))
        self.assertTrue(any(seg == "+" and mode == "super" for seg, mode, _italic in runs))
        joined = "".join(seg for seg, _mode, _italic in runs)
        self.assertIn("Å", joined)
        self.assertIn(r"\top", joined)
        self.assertNotIn("→p", joined)

    def test_real_font_metrics_drive_collision_boxes(self):
        wide = measure_text_width_mm("WWW", 7.0)
        narrow = measure_text_width_mm("iii", 7.0)
        self.assertGreater(wide, narrow * 1.5)
        bbox = estimate_text_bbox_mm(20.0, 12.0, "Li^+ + e^-", 7.0)
        self.assertGreater(bbox[2] - bbox[0], 3.0)
        self.assertLess(bbox[0], 20.0)
        self.assertGreater(bbox[2], 20.0)

    def test_pptx_contains_native_svg_blip_and_png_fallback(self):
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        png = io.BytesIO()
        Image.new("RGBA", (16, 16), (255, 255, 255, 255)).save(png, format="PNG")
        picture = slide.shapes.add_picture(io.BytesIO(png.getvalue()), 0, 0)
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm"><text x="1" y="5">\xce\xb1</text></svg>'
        _embed_svg_blip_with_png_fallback(slide, picture, svg)
        out = self.root / "native.pptx"
        prs.save(out)
        with zipfile.ZipFile(out) as zf:
            names = set(zf.namelist())
            self.assertTrue(any(n.endswith(".svg") for n in names if n.startswith("ppt/media/")))
            self.assertTrue(any(n.endswith(".png") for n in names if n.startswith("ppt/media/")))
            slide_xml = zf.read("ppt/slides/slide1.xml").decode("utf-8")
            self.assertIn("asvg:svgBlip", slide_xml)
            self.assertIn("<a:blip", slide_xml)
            rels = zf.read("ppt/slides/_rels/slide1.xml.rels").decode("utf-8")
            self.assertIn("image/svg+xml", zf.read("[Content_Types].xml").decode("utf-8"))
            self.assertIn("image1.svg", rels)

    def test_native_vector_publication_assets_have_both_ends(self):
        for spec, svg_needles, ppt_needles in (
            ({"model": "band_alignment", "style": "flat", "layers": [
                {"name": "D", "kind": "semiconductor", "cb": -3.6, "vb": -5.4, "highlight": True},
                {"name": "A", "kind": "semiconductor", "cb": -4.0, "vb": -6.1},
                {"name": "M", "kind": "metal", "ef": -4.8},
            ]}, ("D", "hν"), ("D", "hν")),
            ({"model": "catalytic_cycle", "style": "flat", "center_motif": "single_atom_custom", "metal": "Co",
              "steps": [{"label": "A*", "adsorbate": "co", "reversible": True}, {"label": "B*", "adsorbate": "cooh"}, {"label": "P", "adsorbate": "bare"}]},
             ("Co", 'data-arrowhead="start"'), ("Co", "headEnd")),
            ({"model": "schematic_scene", "style": "flat", "items": [
                {"kind": "photon_wave", "x": .05, "y": .1, "w": .35, "h": .2},
                {"kind": "molecule_inline", "smiles": "O=C=O", "display": "skeletal", "x": .55, "y": .12, "w": .35, "h": .24},
                {"kind": "membrane_strip", "x": .05, "y": .55, "w": .85, "h": .18},
            ]}, ("<polyline", "O"), ("schematic_", "membrane_pore_0")),
        ):
            result = self._compile(spec)
            svg = Path(result["svg_path"]).read_text(encoding="utf-8")
            for needle in svg_needles:
                self.assertIn(needle, svg)
            with zipfile.ZipFile(result["pptx_path"]) as zf:
                xml = "".join(zf.read(name).decode("utf-8", "ignore") for name in zf.namelist() if name.startswith("ppt/slides/slide"))
            for needle in ppt_needles:
                self.assertIn(needle, xml)

    def test_two_row_connector_labels_are_centered_once_per_row(self):
        flow = self.root / "labels.json"
        flow.write_text(json.dumps({
            "title": "Two-row labels", "style": "flat", "layout": "mechanism_canvas", "canvas": [160, 100],
            "steps": [
                {"id": "a", "asset": {"model": "molecule", "smiles": "O"}, "x": .08, "y": .30, "w": .24, "h": .24},
                {"id": "b", "asset": {"model": "molecule", "smiles": "O=C=O"}, "x": .68, "y": .30, "w": .24, "h": .24},
            ],
            "connections": [{"from": "a", "to": "b", "condition_top": r"\alpha \rightarrow", "condition_bottom": r"\beta \rightleftharpoons"}],
        }), encoding="utf-8")
        ir = flow_to_ir(load_flow_spec(flow), flow)
        conn = ir["layout"]["connectors"][0]
        self.assertEqual(conn["label"], r"\alpha \rightarrow")
        self.assertEqual(conn["sublabel"], r"\beta \rightleftharpoons")
        out = self.root / "label-out"
        result = compile_spec(ir, out, "preview")
        svg = Path(result["svg_path"]).read_text(encoding="utf-8")
        self.assertEqual(svg.count("α"), 1)
        self.assertEqual(svg.count("β"), 1)
        with zipfile.ZipFile(result["pptx_path"]) as zf:
            xml = "".join(zf.read(name).decode("utf-8", "ignore") for name in zf.namelist() if name.startswith("ppt/slides/slide"))
        self.assertIn("lbl_topology_1", xml)
        self.assertIn("sub_topology_1", xml)


if __name__ == "__main__":
    unittest.main()
