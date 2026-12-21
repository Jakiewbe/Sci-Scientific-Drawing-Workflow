"""Materials rendering, geometric identity and real delivered asset tests."""
import base64
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
sys.path.insert(0, str(ROOT))

from examples.extensions.aggregate_shell import build
from sci_fig.backends.lookdev import resolve_lookdev
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.layout.narrative import plan_narrative_layout
from sci_fig.validation.critique import audit_figure_project


def source(name="foil_interface"):
    return json.loads((EXAMPLES / f"{name}.figure.json").read_text(encoding="utf-8"))


def plan(ir):
    return plan_narrative_layout(ir, base_dir=EXAMPLES)


def pixels(blob):
    with Image.open(io.BytesIO(blob)) as image:
        return np.array(image.convert("RGBA"))


def image_href(element):
    """Read an SVG image reference after XML namespace expansion."""
    return element.get("href") or element.get("{http://www.w3.org/1999/xlink}href")


class MaterialsTests(unittest.TestCase):
    def test_metal_is_opt_in(self):
        for name, expected in (("lif_contact", 0), ("foil_interface", 1)):
            ir = source(name)
            job = resolve_lookdev(ir["visual_direction"]["lookdev"], ir["scene_groups"][0]["lighting"])
            self.assertEqual(sum(l["name"] == "FoilStrip" for l in job["lights"]), expected)
            self.assertEqual("brush_ratio" in job["materials"]["lithium"], bool(expected))
        ir["scene_groups"][0]["lighting"]["strip_ratio"] = 1.4
        ir["visual_direction"]["lookdev"]["materials"]["lithium"]["brush_ratio"] = -1
        errors = str(validate_ir_v1(ir, base_dir=EXAMPLES))
        self.assertIn("brush_ratio", errors)
        self.assertIn("strip_ratio", errors)

    def test_same_core_and_surviving_shell_vertices(self):
        spec = source("aggregate_carbon")["extensions"][0]
        self.assertEqual(sha256((EXAMPLES / spec["entry"]).read_bytes()).hexdigest(), spec["sha256"])
        for seed in (42, 284):
            objects = {}
            for state in ("bare", "coated", "section"):
                parts = build({"state": state}, np.random.default_rng(seed))["parts"]
                objects[state] = [p["mesh"] for p in parts]
                self.assertTrue(all(m.is_volume for m in objects[state]))
                self.assertLess(sum(len(m.faces) for m in objects[state]), 60000)
                np.testing.assert_array_equal(objects[state][0].vertices, objects["bare"][0].vertices)
                np.testing.assert_array_equal(objects[state][0].faces, objects["bare"][0].faces)
            closed, opened = objects["coated"][1], objects["section"][1]
            self.assertLess(opened.volume, closed.volume)
            self.assertTrue(set(map(tuple, opened.vertices.round(9))) < set(map(tuple, closed.vertices.round(9))))

    def test_planning_and_crop_guards(self):
        for name in ("foil_interface", "aggregate_carbon"):
            ir = source(name)
            self.assertEqual(plan(ir), ir)
            ir["visual_direction"]["abstraction_level"] = "overview"
            self.assertNotEqual(plan(ir)["layout"]["nodes"], ir["layout"]["nodes"])
        for patch in ({"from_node_id": "view_direct"}, {"from_node_id": "detail"},
                      {"zoom_box_uv": [0, 0, .01, .01]}, {"zoom_box_uv": [0, 0, .00001, .5]},
                      {"style": "solid_arrow"}):
            ir = source()
            ir["layout"]["connectors"][0].update(patch)
            with self.assertRaisesRegex(ValueError, "CROP_INVALID"):
                plan(ir)
        ir = source()
        ir["anchors"][0]["crop_node_id"] = "detail"
        with self.assertRaisesRegex(ValueError, "CROP_INVALID"):
            plan(ir)

    def test_crop_edit_reuses_parent_render(self):
        calls = []

        def chart(group, objects, entities, evidence, colors, path):
            # A coordinate grid makes off-by-one shifts and wrong-panel reads visible.
            calls.append(group["group_id"])
            y, x = np.indices((1520, 1840), dtype=np.uint16)
            z = np.full_like(x, 20 if group["group_id"] == "grp_direct" else 190)
            Image.fromarray(np.stack([x, y, z], axis=2).astype("uint8")).save(path)
            return {}

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            ir = source()
            opts = dict(render_group_fn=chart, base_dir=EXAMPLES, allow_extensions=True)
            first = compile_figure_v1(ir, dest, **opts)
            ir["layout"]["connectors"][0]["zoom_box_uv"] = [.6, .5, .96, .9]
            second = compile_figure_v1(ir, dest, **opts)
            self.assertEqual(calls, ["grp_direct", "grp_interlayer"])
            self.assertEqual(first["anchor_canvas_mm"]["a_0"], second["anchor_canvas_mm"]["a_0"])
            self.assertNotEqual(first["anchor_canvas_mm"]["a_2"], second["anchor_canvas_mm"]["a_2"])
            svg = ET.parse(dest / "figure_editable.svg")
            crop = svg.find(".//*[@id='crop_detail']")
            data = pixels(base64.b64decode(image_href(crop).split(",")[1]))
            self.assertEqual(data.shape, (608, 662, 4))
            self.assertEqual(data[0, 0].tolist(), [80, 248, 190, 255])
            slide = Presentation(dest / "figure_editable.pptx").slides[0]
            picture = next(s for s in slide.shapes if s.name == "crop_detail")
            np.testing.assert_array_equal(pixels(picture.image.blob), data)

    def test_draft_quality_crop_matches_scaled_resolution(self):
        from sci_fig.backends.render_engines import resolve_quality_settings

        ir = plan(source("foil_interface"))

        def fake_draft_render(group, obj_map, ent_map, ev_map, colors, out_png):
            w, h = resolve_quality_settings(group["camera"], quality="draft")["resolution"]
            img = np.zeros((h, w, 4), dtype=np.uint8)
            img[..., 0] = np.linspace(0, 255, w, dtype=np.uint8)[None, :]
            img[..., 1] = np.linspace(0, 255, h, dtype=np.uint8)[:, None]
            img[..., 3] = 255
            Image.fromarray(img).save(out_png)
            return {"render": {"exit_code": 0, "quality": "draft", "samples": 8}}

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "draft.project"
            compile_figure_v1(
                ir, project, backend_tag="blender", render_params={"quality": "draft"},
                render_group_fn=fake_draft_render, base_dir=EXAMPLES,
            )
            svg = ET.parse(project / "figure_editable.svg")
            images = {im.get("id"): pixels(base64.b64decode(image_href(im).split(",")[1]))
                      for im in svg.findall(".//{*}image")}
            # Draft scales 1840x1520 -> 920x760; crop box must match the scaled source pixels.
            self.assertEqual(images["asset_grp_interlayer"].shape, (760, 920, 4))
            zuv = ir["layout"]["connectors"][0]["zoom_box_uv"]
            x0, y0, x1, y1 = [round(v * s) for v, s in zip(zuv, (920, 760, 920, 760))]
            expected = images["asset_grp_interlayer"][y0:y1, x0:x1]
            np.testing.assert_array_equal(images["crop_detail"], expected)
            slide = Presentation(project / "figure_editable.pptx").slides[0]
            shapes = {s.name: s for s in slide.shapes}
            np.testing.assert_array_equal(pixels(shapes["crop_detail"].image.blob), expected)

    def test_actual_svg_and_pptx_crops(self):
        # Independent, fixed pixel readings from the published 1840 x 1520 example.
        project = EXAMPLES / "out_foil_interface.project"
        svg = ET.parse(project / "figure_editable.svg")
        images = {im.get("id"): pixels(base64.b64decode(image_href(im).split(",")[1]))
                  for im in svg.findall(".//{*}image")}
        self.assertEqual(images["asset_grp_interlayer"].shape, (1520, 1840, 4))
        expected = images["asset_grp_interlayer"][730:1315, 1058:1720]
        self.assertEqual(expected.shape, (585, 662, 4))
        np.testing.assert_array_equal(images["crop_detail"], expected)
        slide = Presentation(project / "figure_editable.pptx").slides[0]
        shapes = {s.name: s for s in slide.shapes}
        np.testing.assert_array_equal(pixels(shapes["crop_detail"].image.blob), expected)
        np.testing.assert_array_equal(pixels(shapes["asset_grp_interlayer"].image.blob)[730:1315, 1058:1720], expected)
        dot = shapes["dot_label_a_2"]
        self.assertAlmostEqual((dot.left + dot.width/2)/36000, 165.25, delta=.03)
        self.assertAlmostEqual((dot.top + dot.height/2)/36000, 31.79, delta=.03)

    def test_illustrator_svg_uses_xlink_image_references(self):
        def chart(group, objects, entities, evidence, colors, path):
            image = np.zeros((1520, 1840, 4), dtype=np.uint8)
            image[..., 3] = 255
            Image.fromarray(image).save(path)
            return {}

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "illustrator_compat.project"
            compile_figure_v1(source(), project, render_group_fn=chart, base_dir=EXAMPLES)
            raw = (project / "figure_editable.svg").read_text(encoding="utf-8")
            self.assertIn('xmlns:xlink="http://www.w3.org/1999/xlink"', raw)
            self.assertNotIn("ns0:", raw)
            self.assertNotRegex(raw, r'<image\b[^>]*(?<!xlink:)href="data:')
            root = ET.fromstring(raw)
            images = list(root.iter("{http://www.w3.org/2000/svg}image"))
            self.assertTrue(images)
            for image in images:
                self.assertIsNone(image.get("href"))
                href = image.get("{http://www.w3.org/1999/xlink}href")
                self.assertIsNotNone(href)
                self.assertTrue(href.startswith("data:image/png;base64,"))
                pixels(base64.b64decode(href.split(",", 1)[1]))
            audit = audit_figure_project(project, journal_preset="nature_double", base_dir=EXAMPLES)
            self.assertNotIn("SVG_XML_INVALID", {issue["code"] for issue in audit["issues"]})


if __name__ == "__main__":
    unittest.main(verbosity=2)
