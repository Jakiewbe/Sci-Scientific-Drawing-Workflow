"""Phase 38 open assets, editable canvas and publication contracts."""
import hashlib
import json
import shutil
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

import numpy as np
import trimesh
import yaml
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from sci_fig.asset_specs import asset_to_ir
from sci_fig.backends.geometry_python import build_scene_group_glb
from sci_fig.flow_specs import flow_to_ir, load_flow_spec
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.mcp.server import McpServer
from sci_fig.modeling import compile_spec
from sci_fig.skills_catalog import read_skill
from sci_fig.validation.critique import audit_figure_project


class OpenWorkflow(unittest.TestCase):
    def setUp(self):
        self.d = Path.cwd() / "build" / ("open-" + uuid.uuid4().hex)
        self.d.mkdir(parents=True)
        self.out = self.d / "figure.project"
        self.path = self.d / "flow.yaml"
        Image.new("RGB", (640, 320), "#879789").save(self.d / "sample.png")
        self.image = dict(model="image", image_file="sample.png")
        self.step = dict(asset=self.image, x=0, y=0, w=1, h=1, chrome="none", label_position="none")

    def tearDown(self):
        shutil.rmtree(self.d)

    def flow(self, **kwargs):
        f = dict(layout="mechanism_canvas", style="flat", canvas=[100, 60], steps=[self.step])
        self.path.write_text(yaml.safe_dump({**f, **kwargs}), encoding="utf8")
        return flow_to_ir(load_flow_spec(self.path), self.path, data_dir=self.out)

    def test_photo_alias_evidence_digest_and_version(self):
        ir = asset_to_ir(dict(self.image, model="photo"), self.path, data_dir=self.out)
        p = ir["geometry_nodes"][0]["params"]
        self.assertEqual(p["image_sha256"], hashlib.sha256((self.d/"sample.png").read_bytes()).hexdigest())
        self.assertEqual(ir["evidence"][0]["tier"], "data_derived")
        self.assertEqual(ir["evidence"][0]["data_file"], p["image_file"])
        self.assertFalse(validate_ir_v1(ir, self.out))
        for kind in ("ai_baseplate", "render_3d", "external_figure"):
            p["source_kind"] = kind
            self.assertIn("EVIDENCE", str(validate_ir_v1(ir, self.out)))
        p["source_kind"] = "microscope"
        self.assertFalse(validate_ir_v1(ir, self.out))
        ir["ir_version"] = "1.0.0"
        self.assertIn("VERSION_FEATURE_GATE", str(validate_ir_v1(ir, self.out)))
        ir["ir_version"] = "1.1.0"
        p["image_sha256"] = "0"*64
        self.assertIn("sha256 mismatch", str(validate_ir_v1(ir, self.out)))
        with self.assertRaisesRegex(ValueError, "EVIDENCE"):
            asset_to_ir(dict(self.image, source_kind="ai_baseplate", evidence_type="data_derived"), self.path)

    def test_sandbox_and_mcp(self):
        server = McpServer(self.d)
        for kind, suffix in (("image", "png"), ("mesh", "glb")):
            for path in (f"sub/../sample.{suffix}", f"..\\sample.{suffix}", str(self.d/"sample.png"), "raw.exe"):
                spec = {"model": kind, kind+"_file": path}
                with self.assertRaises(ValueError):
                    asset_to_ir(spec, self.path, data_dir=self.out)
                self.path.write_text(yaml.safe_dump(spec))
                payload, err = server._call_tool_payload("asset_build", {"spec_file": "flow.yaml", "out_dir": "out"})
                self.assertTrue(err)
                self.assertNotIn(str(self.d), str(payload))
        for model in ("image", "mesh"):
            with self.assertRaisesRegex(ValueError, "sha256"):
                if model == "mesh":
                    trimesh.creation.box().export(self.d/"sample.glb")
                asset_to_ir({"model": model, model+"_file": "sample."+("png" if model == "image" else "glb"),
                             model+"_sha256": "0"*64}, self.path)

    def test_symlink_escape(self):
        child = self.d/"inside"
        child.mkdir()
        try:
            (child/"link.png").symlink_to(self.d/"sample.png")
        except OSError:
            import _winapi
            outside = self.d/"outside"
            outside.mkdir()
            shutil.copyfile(self.d/"sample.png", outside/"sample.png")
            _winapi.CreateJunction(str(outside), str(child/"junction"))
            link = "junction/sample.png"
        else:
            link = "link.png"
        with self.assertRaises(ValueError):
            asset_to_ir(dict(self.image, image_file=link), child/"flow.yaml")

    def test_mesh_formats_center_scale_and_material(self):
        mesh = trimesh.creation.box(extents=[2, 4, 8]).apply_translation([11, 9, 3])
        for fmt in ("glb", "obj", "stl", "gltf"):
            with self.subTest(fmt=fmt):
                src = self.d/("model."+fmt)
                if fmt == "gltf":
                    for filename, payload in trimesh.exchange.gltf.export_gltf(mesh.scene()).items():
                        (self.d/filename).write_bytes(payload)
                else:
                    mesh.export(src)
                ir = asset_to_ir(dict(model="mesh", mesh_file=src.name, material_override="#2266AA"), self.path, data_dir=self.out)
                self.assertFalse(validate_ir_v1(ir, self.out))
                target = self.out/"converted.glb"
                build_scene_group_glb(ir["scene_groups"][0], {"object": ir["geometry_nodes"][0]},
                                      {}, {}, {}, target, self.out)
                scene = trimesh.load_scene(target)
                np.testing.assert_allclose(scene.bounds.mean(axis=0), 0, atol=1e-6)
                np.testing.assert_allclose(sorted(scene.extents), [.5, 1, 2], atol=1e-6)
                self.assertEqual(list(next(iter(scene.geometry.values())).visual.material.baseColorFactor[:3]), [34, 102, 170])

    def test_mesh_sidecar_escape(self):
        (self.d/"bad.obj").write_text("mtllib ../secret.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        with self.assertRaisesRegex(ValueError, "dependency"):
            asset_to_ir(dict(model="mesh", mesh_file="bad.obj"), self.path)
        (self.d/"bad.gltf").write_text(json.dumps({"buffers": [{"uri": "https://example.org/x.bin"}]}))
        with self.assertRaises(ValueError):
            asset_to_ir(dict(model="mesh", mesh_file="bad.gltf"), self.path)

    def test_editable_layers_and_rich_text(self):
        top = dict(self.step, asset=dict(self.image, fit="cover", clip="circle", border_width_pt=1),
                   x=.1, y=.15, w=24, h=24, z_index=10,
                   callouts=[dict(anchor=[.2, .6], pos=[.6, .8], leader=False, label="Li^{+}",
                                  font_size_pt=9, color="#123456", bold=True)])
        marks = [dict(id="chem", type="text", text="Fe_{3}O_{4} CO_{2} Li^{+} $x$", pos=[.6, .7], z_index=20),
                 dict(id="arr", type="arrow", **{"from": [.4, .3], "to": [.7, .3]}, z_index=5),
                 dict(id="frame", type="box", x=1, y=1, w=95, h=56, unit="mm", z_index=15)]
        ir = self.flow(steps=[top, dict(self.step, z_index=0)], font_family="Times New Roman", overlays=marks)
        compile_spec(ir, self.out, "final")
        root = ET.parse(self.out/"figure_editable.svg")
        ids = [el.get("id") for el in root.iter()]
        prs = Presentation(self.out/"figure_editable.pptx")
        shapes = {s.name: s for s in prs.slides[0].shapes}
        expected_pptx = ["image_s2_view", "arr", "image_s1_view", "s1_callout_0", "frame", "chem"]
        self.assertEqual([i for i in list(shapes) if i in expected_pptx], expected_pptx)
        # SVG organizes overlays into semantic layers while preserving intra-layer z_index order
        expected_svg = ["image_s2_view", "image_s1_view", "arr", "frame", "s1_callout_0", "chem"]
        self.assertEqual([i for i in ids if i in expected_svg], expected_svg)
        self.assertNotIn("s1_callout_0_leader", ids)
        self.assertNotIn("s1_callout_0_leader", list(shapes))
        self.assertIsNotNone(root.find(".//{*}g[@id='layer_connectors']/{*}g[@id='arr'][@data-arrow='true']"))
        self.assertIsNotNone(root.find(".//{*}g[@id='layer_annotations']/{*}rect[@id='frame']"))
        self.assertIsNotNone(root.find(".//{*}g[@id='layer_labels']/{*}text[@id='chem']"))
        self.assertEqual(shapes["arr"].shape_type, MSO_SHAPE_TYPE.LINE)
        pic = shapes["image_s1_view"]
        self.assertEqual(pic._element.find(".//{*}prstGeom").get("prst"), "ellipse")
        self.assertAlmostEqual(pic.crop_left, .25)
        self.assertEqual(pic.image.size, (640, 320))
        self.assertIsNotNone(root.find(".//{*}clipPath/{*}circle"))
        self.assertIsNone(root.find(".//{*}tspan[@baseline-shift]"))
        sub_span = root.find(".//{*}tspan[@data-script='sub']")
        self.assertIsNotNone(sub_span)
        self.assertGreater(float(sub_span.get("dy")), 0)
        runs = shapes["chem"].text_frame.paragraphs[0].runs
        self.assertTrue(all(r.font.name == "Times New Roman" for r in runs))
        self.assertTrue(any(r.font.italic for r in runs))
        baselines = [int(r._r.rPr.get("baseline", 0)) for r in runs]
        self.assertLess(min(baselines), 0)
        self.assertGreater(max(baselines), 0)
        self.assertTrue(shapes["s1_callout_0"].text_frame.paragraphs[0].runs[0].font.bold)
        self.assertEqual(audit_figure_project(self.out)["summary"]["errors"], 0)
        shapes["chem"].text_frame.clear()
        prs.save(self.out/"figure_editable.pptx")
        self.assertIn("NATIVE_ELEMENT_MISSING", str(audit_figure_project(self.out)["issues"]))

    def test_contain_cover_fill_ppi_and_shape(self):
        for fit, ppi in (("contain", 162.56), ("cover", 135.47), ("fill", 135.47)):
            self.image.update(fit=fit, clip="rounded", corner_radius_mm=2)
            ir = self.flow(overlays=[dict(type="text", text="Label", x=.4, y=.3)])
            compile_spec(ir, self.out, "final")
            pic = Presentation(self.out/"figure_editable.pptx").slides[0].shapes[0]
            self.assertEqual(pic._element.find(".//{*}prstGeom").get("prst"), "roundRect")
            report = audit_figure_project(self.out)
            self.assertEqual(report["overall_status"], "WARN", report["issues"])
            self.assertIn("EFFECTIVE_PPI_BELOW_FLOOR", str(report["issues"]))
            item = report["metrics"]["publication"]["external_images"]["image_s1_view"]
            for key in ("svg_ppi", "pptx_ppi"):
                self.assertAlmostEqual(item[key], ppi, delta=.01)
            self.assertIn("px", report["issues"][0]["message"])

    def test_styles_skip_3d_and_keep_native_vector(self):
        for style in ("flat", "scientific_2.5d", "soft_3d", "editorial_3d"):
            vec = dict(self.step, asset=dict(model="schematic_scene", items=[
                dict(kind="nanoparticle_2d", x=.1, y=.2, w=.4, h=.5)]), z_index=8, name="Particle", label_position="bottom")
            ir = self.flow(style=style, steps=[self.step, vec])
            with patch("sci_fig.compositor.compiler.probe_capabilities", side_effect=AssertionError):
                result = compile_spec(ir, self.out, "final")
            self.assertEqual(result["rendered_groups"], [])
            self.assertEqual(audit_figure_project(self.out)["summary"]["errors"], 0)

    def test_image_only_and_formats(self):
        for suffix in ("jpg", "jpeg", "tif", "tiff", "webp", "png"):
            with self.subTest(suffix=suffix):
                path = self.d/("source."+suffix)
                Image.new("RGB", (1200, 800), "#295A73").save(path)
                self.image.update(image_file=path.name, fit="cover")
                ir = self.flow(style="soft_3d")
                self.assertEqual(validate_ir_v1(ir, self.out), [])
                compile_spec(ir, self.out, "final")
                report = audit_figure_project(self.out)
                self.assertEqual(report["overall_status"], "PASS", report["issues"])
                cached = self.out/ir["geometry_nodes"][0]["params"]["image_file"]
                self.assertEqual(cached.read_bytes(), path.read_bytes())

    def test_2d_leader_and_svg_tampering(self):
        self.step["callouts"] = [dict(label="C^{+}", anchor=[.2, .2], pos=[.6, .3], leader=True)]
        ir = self.flow(overlays=[dict(type="divider", x1=.1, y1=.9, x2=.7, y2=.9)])
        compile_spec(ir, self.out, "final")
        svg = self.out/"figure_editable.svg"
        self.assertEqual(audit_figure_project(self.out)["summary"]["errors"], 0)
        svg.write_text(svg.read_text(encoding="utf8").replace('id="s1_callout_0_leader"', 'id="removed"'), encoding="utf8")
        self.assertIn("NATIVE_ELEMENT_MISSING", str(audit_figure_project(self.out)["issues"]))

    def test_replay_and_optional_mesh_transforms(self):
        from sci_fig.explore import _snapshot
        from sci_fig.backends.geometry_python import _build_node_parts
        self.image.update(source_kind="microscope", evidence_type="data_derived")
        steps = []
        ir = flow_to_ir(dict(steps=[self.step]), self.path, data_dir=self.out, resolved_steps=steps)
        dest = self.d/"variant"
        snapshot = _snapshot(self.out, dest, "flow", dict(steps=steps), Image.new("RGB", (75, 75)), b"preview")
        self.assertIn(dest/ir["geometry_nodes"][0]["params"]["image_file"], snapshot)
        trimesh.creation.box(extents=[3, 4, 5]).apply_translation([4, 6, 8]).export(self.d/"test.obj")
        obj = asset_to_ir(dict(model="mesh", mesh_file="test.obj", normalize_scale=False, auto_center=False),
                          self.path)["geometry_nodes"][0]
        mesh = _build_node_parts(obj, {}, {}, {}, self.d)[0][1]
        np.testing.assert_allclose(mesh.bounds.mean(axis=0), [4, 6, 8])
        np.testing.assert_allclose(mesh.extents, [3, 4, 5])

    def test_input_contract(self):
        for change in (dict(font_family="Comic Sans"), dict(steps=[dict(self.step, z_index=True)]),
                       dict(steps=[dict(self.step, callouts=[dict(anchor=[2, 0], label="bad")])])):
            with self.assertRaises(ValueError):
                self.flow(**change)
        ir = self.flow()
        for key, value in (("border_width_pt", 7), ("clip", "bad"), ("fit", "bad"), ("source_kind", "bad")):
            p = ir["geometry_nodes"][0]["params"]
            old = p.get(key)
            p[key] = value
            self.assertTrue(validate_ir_v1(ir, self.out))
            if old is None:
                p.pop(key)
            else:
                p[key] = old

    def test_open_routes_and_catalog(self):
        data = McpServer(self.d)._tool_list_models({})
        self.assertEqual(data["open_asset_models"], ["image", "photo", "mesh", "plot_svg", "crystal"])
        self.assertFalse(set(data["builtin_quick_primitives"]) & set(data["open_asset_models"]))
        for slug in ("figure-grill-interview", "sci-fig-workflow"):
            content = read_skill(slug)
            for token in ("Route 1", "Route 2", "Route 3", "Route 4", "反降级", "无需 YAML", "可选快速积木"):
                self.assertIn(token, content)


if __name__ == "__main__":
    unittest.main()
