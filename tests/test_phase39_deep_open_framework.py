"""Phase 39 deep open workflow contracts."""
import json
import shutil
import unittest
import uuid
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image
from pptx import Presentation

from sci_fig.asset_specs import asset_to_ir
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.flow_specs import flow_to_ir, load_flow_spec
from sci_fig.mcp.server import McpServer
from sci_fig.validation.external_review import review_external_figure


class Phase39DeepOpen(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / "build" / ("phase39-" + uuid.uuid4().hex)
        self.src = self.root / "source"
        self.out = self.root / "project"
        self.src.mkdir(parents=True)
        Image.new("RGB", (1200, 800), "#496A74").save(self.src / "large.png")
        Image.new("RGB", (40, 20), "#9A6B48").save(self.src / "tiny.png")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write_flow(self, flow):
        path = self.src / "flow.yaml"
        import yaml
        path.write_text(yaml.safe_dump(flow, allow_unicode=True), encoding="utf8")
        return path

    def test_free_canvas_preset_and_native_overlay_toolbox(self):
        flow = {
            "layout": "free_canvas", "canvas_preset": "nature_single", "style": "flat",
            "font_family": "Times New Roman", "cjk_font_family": "SimSun",
            "steps": [{"x": 0, "y": 0, "w": 1, "h": 1, "z_index": 0,
                       "chrome": "none", "label_position": "none",
                       "asset": {"model": "image", "image_file": "large.png", "source_kind": "render_3d"}}],
            "overlays": [
                {"type": "text", "id": "multi", "pos": [10, 10], "unit": "mm", "text": "中文说明\nCO_{2}", "align": "left", "w_mm": 30, "bg_color": "#FFFFFF", "bg_opacity": .6, "corner_radius_mm": 2, "halo": True},
                {"type": "box", "id": "panel", "pos": [6, 23], "unit": "mm", "w": 52, "h": 12, "corner_radius_mm": 2, "fill": "#336677", "fill_opacity": .3, "dashed": True},
                {"type": "arrow", "id": "curve", "head_size": 1.4, "label_offset_mm": [1,2], "from": [20, 30], "to": [50, 30], "unit": "mm", "bend_mm": 4, "dashed": True, "bidirectional": True},
                {"type": "ring", "id": "ring", "pos": [55, 40], "unit": "mm", "rx": 8, "ry": 5, "dashed": True},
                {"type": "scale_bar", "id": "scale", "pos": [55, 60], "unit": "mm", "length_mm": 12, "label": "500 nm"},
            ],
        }
        path = self.write_flow(flow)
        ir = flow_to_ir(load_flow_spec(path), path, data_dir=self.out)
        self.assertEqual(ir["meta"]["canvas_mm"], {"width": 89.0, "height": 70.0})
        self.assertEqual(ir["meta"]["cjk_font_family"], "SimSun")
        compile_figure_v1(ir, self.out, backend_tag="vector2d", render_params={"quality": "publication"}, base_dir=self.out)
        svg = ET.parse(self.out / "figure_editable.svg").getroot()
        ids = {el.get("id") for el in svg.iter()}
        self.assertTrue({"multi", "multi_bg", "curve", "ring", "scale"}.issubset(ids))
        self.assertIsNotNone(svg.find(".//{*}path"))
        self.assertIsNotNone(svg.find(".//{*}ellipse"))
        self.assertTrue(any(el.get("stroke-dasharray") for el in svg.iter()))
        prs = Presentation(self.out / "figure_editable.pptx")
        names = {s.name for s in prs.slides[0].shapes}
        self.assertTrue({"multi", "curve", "ring", "scale", "scale_text"}.issubset(names))
        import zipfile
        with zipfile.ZipFile(self.out / "figure_editable.pptx") as z:
            xml = z.read("ppt/slides/slide1.xml")
        ids = {el.get("id"): el for el in svg.iter()}
        multi_g = ids["multi"]
        self.assertEqual(multi_g.get("data-text-halo"), "true")
        multi_texts = multi_g.findall("{*}text")
        self.assertEqual(len(multi_texts), 2)
        self.assertEqual(multi_texts[0].get("fill"), "none")
        self.assertEqual(multi_texts[0].get("stroke"), "#FFFFFF")
        self.assertEqual(multi_texts[1].get("stroke"), "none")
        self.assertEqual(multi_texts[1].get("text-anchor"), "start")
        self.assertIsNone(multi_texts[0].get("paint-order"))
        self.assertIsNone(multi_texts[1].get("paint-order"))
        span_fonts = {sp.get("font-family") for sp in multi_texts[1].findall("{*}tspan")}
        self.assertIn("SimSun", span_fonts)
        self.assertIn("Times New Roman", span_fonts)
        self.assertEqual(ids["multi_bg"].get("fill-opacity"), "0.6")
        curve_g = ids["curve"]
        self.assertEqual(curve_g.get("data-arrow"), "true")
        self.assertIn(" Q ", curve_g.find("{*}path").get("d"))
        self.assertIsNotNone(curve_g.find("{*}polygon[@data-arrowhead='start']"))
        self.assertIsNotNone(curve_g.find("{*}polygon[@data-arrowhead='end']"))
        shapes = {sh.name: sh for sh in prs.slides[0].shapes}
        self.assertEqual(shapes["multi"].text, "中文说明\nCO2")
        self.assertAlmostEqual(shapes["multi"].left/36000, 10, places=3)
        self.assertEqual(shapes["multi_bg"]._element.find(".//{*}alpha").get("val"), "60000")
        self.assertEqual(shapes["panel"]._element.find(".//{*}prstGeom").get("prst"), "roundRect")
        self.assertEqual(shapes["panel"]._element.find(".//{*}alpha").get("val"), "30000")
        for tag in ("quadBezTo","headEnd","tailEnd","prstDash"):
            self.assertIsNotNone(shapes["curve"]._element.find(".//{*}"+tag))
        self.assertIsNotNone(shapes["multi"]._element.find(".//{*}glow"))
        self.assertEqual(shapes["scale_text"].text, "500 nm")
        self.assertLess(shapes["scale_text"].top, shapes["scale"].top)
        self.assertIn(b'<a:ea typeface="SimSun"', xml)
        self.assertIn(b'<a:latin typeface="Times New Roman"', xml)
        self.assertIn(b"typeface=\"Times New Roman\"", xml)

    def test_crop_uv_circle_and_oval(self):
        flow = {"layout": "free_canvas", "canvas": [120, 80], "style": "flat", "steps": [
            {"x": 0, "y": 0, "w": .5, "h": 1, "z_index": 0, "chrome": "none", "label_position": "none",
             "asset": {"model": "image", "image_file": "large.png", "source_kind": "render_3d", "crop_uv": [.1, .2, .9, .8], "clip": "circle"}},
            {"x": .5, "y": 0, "w": .5, "h": 1, "z_index": 1, "chrome": "none", "label_position": "none",
             "asset": {"model": "image", "image_file": "large.png", "source_kind": "render_3d", "clip": "oval"}},
        ]}
        path = self.write_flow(flow)
        ir = flow_to_ir(load_flow_spec(path), path, data_dir=self.out)
        compile_figure_v1(ir, self.out, backend_tag="vector2d", render_params={"quality": "publication"}, base_dir=self.out)
        root = ET.parse(self.out / "figure_editable.svg").getroot()
        circles = root.findall(".//{*}clipPath/{*}circle")
        ellipses = root.findall(".//{*}clipPath/{*}ellipse")
        self.assertEqual(len(circles), 1)
        self.assertEqual(float(circles[0].get("r")), 30.0)
        self.assertEqual(len(ellipses), 1)
        self.assertAlmostEqual(float(ellipses[0].get("rx")), 30.0)
        self.assertAlmostEqual(float(ellipses[0].get("ry")), 40.0)
        pics = [s for s in Presentation(self.out / "figure_editable.pptx").slides[0].shapes if s.shape_type == 13]
        self.assertEqual(len(pics), 2)
        self.assertEqual(pics[0].width, pics[0].height)
        self.assertEqual(pics[0].image.size, (960,480))
        self.assertEqual(pics[0].top/36000, 10)
        self.assertNotEqual(pics[1].width, pics[1].height)
        from sci_fig.validation.critique import audit_figure_project
        images = audit_figure_project(self.out)["metrics"]["publication"]["external_images"]
        self.assertAlmostEqual(images["image_s1_view"]["svg_ppi"], 406.4, places=1)
        self.assertAlmostEqual(images["image_s1_view"]["pptx_ppi"], 406.4, places=1)
        self.assertTrue(all(p._element.find(".//{*}prstGeom").get("prst") == "ellipse" for p in pics))

    def test_cross_directory_cache_survives_source_removal(self):
        ir = asset_to_ir({"model": "photo", "image_file": "large.png", "source_kind": "photo"}, self.src / "spec.yaml", data_dir=None)
        ir["visual_direction"]["modality"] = "vector_2d"
        compile_figure_v1(ir, self.out, backend_tag="vector2d", render_params={"quality": "publication"}, base_dir=self.src)
        cached = json.loads((self.out / "figure_ir.json").read_text(encoding="utf8"))["geometry_nodes"][0]["params"]["image_file"]
        self.assertTrue(cached.startswith("assets/"))
        shutil.rmtree(self.src)
        from sci_fig.validation.critique import audit_figure_project
        self.assertEqual(audit_figure_project(self.out)["summary"]["errors"], 0)

    def test_external_review_positive_and_negative_samples(self):
        good = self.src / "good.png"
        Image.new("RGB", (2400, 1600), "#426B7A").save(good, dpi=(300, 300))
        self.assertEqual(review_external_figure(good, journal="nature_double")["status"], "PASS")
        self.assertEqual(review_external_figure(self.src / "tiny.png", journal="nature_double")["status"], "WARN")
        self.write_flow({"layout": "free_canvas", "canvas": [100, 66.6667], "style": "flat", "steps": [{"x": 0, "y": 0, "w": 1, "h": 1, "chrome": "none", "label_position": "none", "asset": {"model": "image", "image_file": "large.png", "source_kind": "render_3d"}}], "overlays": [{"type": "text", "id": "label", "pos": [50, 10], "unit": "mm", "text": "Editable label"}]})
        ir = flow_to_ir(load_flow_spec(self.src / "flow.yaml"), self.src / "flow.yaml", data_dir=self.out)
        compile_figure_v1(ir, self.out, backend_tag="vector2d", render_params={"quality": "publication"}, base_dir=self.out)
        self.assertEqual(review_external_figure(self.out / "figure_editable.pptx")["status"], "PASS")
        server = McpServer(Path.cwd())
        payload, err = server._call_tool_payload("review_external_figure", {"figure_file": str((self.out / "figure_editable.pptx").relative_to(Path.cwd())).replace("\\", "/")})
        self.assertFalse(err)
        self.assertEqual(payload["status"], "PASS")

    def test_invalid_cjk_font_is_rejected_without_fallback(self):
        flow = {"layout": "free_canvas", "canvas": [100, 60], "font_family": "Comic Sans MS", "steps": [{"asset": {"model": "image", "image_file": "large.png"}}]}
        with self.assertRaisesRegex(ValueError, "DISALLOWED_FONT_FAMILY"):
            load_flow_spec(self.write_flow(flow))
        flow.update(font_family="Arial", cjk_font_family="Comic Sans MS")
        with self.assertRaisesRegex(ValueError, "DISALLOWED_FONT_FAMILY"):
            load_flow_spec(self.write_flow(flow))



    def test_free_canvas_defaults_and_explicit_size(self):
        from sci_fig.flow_specs import CANVAS_PRESETS
        for name, pair in {"nature_single": [89,70], "nature_double": [183,105],
                           "thesis_a4": [150,95], "slide_16x9": [338.67,190.5]}.items():
            self.assertEqual(list(CANVAS_PRESETS[name]), pair)
            flow = dict(layout="free_canvas", canvas_preset=name, style="flat",
                        steps=[dict(asset=dict(model="image", image_file="large.png")),
                               dict(asset=dict(model="image", image_file="tiny.png"), unit="mm",
                                    x=1, y=.5, w=5, h=3, z_index=-1)])
            path = self.write_flow(flow)
            ir = flow_to_ir(load_flow_spec(path), path, data_dir=self.out)
            first, second = ir["layout"]["nodes"]
            self.assertEqual([first["w_mm"], first["h_mm"]], pair)
            self.assertEqual([second["x_mm"], second["y_mm"]], [1,.5])
            self.assertFalse(ir["layout"]["connectors"])
            for field in ("chrome", "numbering", "label_position", "evidence_display"):
                self.assertEqual(first["style"][field], "none")
        flow["canvas"] = [100,75]
        self.assertEqual(flow_to_ir(flow, path, data_dir=self.out)["meta"]["canvas_mm"], {"width":100,"height":75})

    def test_bare_canvas_svg_registers_with_native_marks(self):
        (self.src/"panel.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 113 144">'
            '<line x1="0" y1="0" x2="113" y2="144" stroke="#192E43"/></svg>')
        flow = dict(layout="free_canvas", canvas=[183, 150], style="flat", steps=[
            dict(asset=dict(model="plot_svg", svg_file="panel.svg"), unit="mm",
                 x=5, y=3, w=113, h=144)], overlays=[
            dict(type="divider", unit="mm", id="baseline", **{"from":[5,3], "to":[118,147]})])
        ir = flow_to_ir(flow, self.write_flow(flow))
        from sci_fig.compositor.compiler import _build_node_chrome_map
        group_map = {g["group_id"]: g for g in ir["scene_groups"]}
        obj_map = {n["object_id"]: n for n in ir["geometry_nodes"]}
        entity_map = {e["id"]: e for e in ir["scientific_entities"]}
        chrome = _build_node_chrome_map(ir, group_map, obj_map, entity_map)
        self.assertEqual(chrome["s1_view"]["img_rect"], (5.0, 3.0, 113.0, 144.0))

    def test_mixed_photo_and_vector_without_source_directory(self):
        from sci_fig.validation.critique import audit_figure_project
        (self.src/"plot.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="40mm" viewBox="0 0 40 40">'
            '<path stroke="#335577" fill="none" d="M5 25 L25 12"/>'
            '<text font-family="Arial" font-size="4" x="4" y="32">label</text></svg>')
        flow = dict(layout="free_canvas", style="flat", canvas=[100, 50], steps=[
            dict(asset=dict(model="photo", image_file="large.png"), x=0, y=0, w=.5, h=1),
            dict(asset=dict(model="plot_svg", svg_file="plot.svg"), x=.5, y=0, w=.5, h=1)],
            overlays=[dict(type="text", text="Example", pos=[.5,.1])])
        ir = flow_to_ir(flow, self.write_flow(flow))
        compile_figure_v1(ir, self.out, base_dir=self.src, backend_tag="vector2d")
        shutil.rmtree(self.src)
        saved = json.loads((self.out/"figure_ir.json").read_text(encoding="utf8"))
        compile_figure_v1(saved, self.out, backend_tag="vector2d")
        report = audit_figure_project(self.out)
        self.assertFalse(report["summary"]["errors"], report["issues"])

    def test_cross_directory_mesh_with_texture(self):
        from sci_fig.backends.geometry_python import build_scene_group_glb
        from sci_fig.ir.validator import validate_ir_v1
        from sci_fig.validation.critique import audit_figure_project
        (self.src/"mesh.obj").write_text("mtllib skin.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\n"
                                        "vt 0 0\nvt 1 0\nvt 0 1\nusemtl skin\nf 1/1 2/2 3/3\n")
        (self.src/"skin.mtl").write_text("newmtl skin\nKd 1 1 1\nmap_Kd tiny.png\n")
        ir = asset_to_ir(dict(model="mesh", mesh_file="mesh.obj"), self.src/"spec.yaml")
        def render(group, objects, entities, evidence, colors, out_png):
            build_scene_group_glb(group, objects, entities, evidence, colors, self.out/"geometry.glb", self.out)
            from PIL import ImageDraw
            w, h = group["camera"]["resolution"]
            mock = Image.new("RGBA", (w, h))
            ImageDraw.Draw(mock).polygon([(w//4, h//4), (3*w//4, h//4), (w//4, 3*h//4)], fill="#90B3D2")
            mock.save(out_png)
            return {}
        compile_figure_v1(ir, self.out, render_group_fn=render, backend_tag="test", base_dir=self.src)
        saved = json.loads((self.out/"figure_ir.json").read_text(encoding="utf8"))
        cached = self.out/saved["geometry_nodes"][0]["params"]["mesh_file"]
        for name in ("mesh.obj", "skin.mtl", "tiny.png"):
            self.assertEqual((cached.parent/name).read_bytes(), (self.src/name).read_bytes())
        shutil.rmtree(self.src)
        self.assertFalse(validate_ir_v1(saved, base_dir=self.out))
        compile_figure_v1(saved, self.out, render_group_fn=render, backend_tag="test", base_dir=self.out)
        audit = audit_figure_project(self.out)
        self.assertFalse(audit["summary"]["errors"], audit["issues"])

    def test_review_defects_and_sandbox(self):
        from pptx.util import Pt, Mm
        from PIL import ImageDraw
        from sci_fig.cli import main
        from contextlib import redirect_stdout
        from io import StringIO
        png = self.src/"edge.png"
        im = Image.new("RGB", (300,150), "white")
        ImageDraw.Draw(im).rectangle((0, 10, 90, 140), "#1d4460")
        im.save(png, dpi=(600,600))
        with redirect_stdout(StringIO()) as stream:
            self.assertEqual(main(["review", str(png), "--journal", "nature_double", "--out", str(self.src/"report.json"),
                                   "--board", str(self.src/"board.jpg")]), 1)
        report = json.loads(stream.getvalue())
        self.assertEqual(report, json.loads((self.src/"report.json").read_text(encoding="utf8")))
        self.assertTrue((self.src/"board.jpg").is_file())
        self.assertEqual(report["status"], "WARN")
        self.assertTrue({"EFFECTIVE_PPI_BELOW_FLOOR", "EDGE_CLIPPED"} <= {f["code"] for f in report["findings"]})
        ppt = Presentation()
        first = ppt.slides.add_slide(ppt.slide_layouts[6])
        first.shapes.add_picture(str(png), 0, 0, ppt.slide_width, ppt.slide_height)
        second = ppt.slides.add_slide(ppt.slide_layouts[6])
        group = second.shapes.add_group_shape()
        tf = group.shapes.add_textbox(Mm(2), Mm(2), Mm(60), Mm(15)).text_frame
        for family, pt in (("Comic Sans MS", 4), ("Arial", 12)):
            run = tf.paragraphs[0].add_run()
            run.text, run.font.name, run.font.size = "label", family, Pt(pt)
        target = self.src/"faults.pptx"
        ppt.save(target)
        review = review_external_figure(target)
        self.assertEqual(review["status"], "WARN")
        self.assertEqual(review["metrics"]["median_font_pt"], 8)
        self.assertEqual(review["metrics"]["native_text_shapes"], 1)
        self.assertTrue({"FONT_TOO_SMALL","FLATTENED_PPTX_RISK","IMAGE_ASPECT_STRETCHED","DISALLOWED_FONT_FAMILY",
                         "MIXED_FONT_FAMILIES"} <= {f["code"] for f in review["findings"]})
        svg = self.src/"bad.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96" width="1in" height="1in">'
                       '<g style="font-size: 8pt" transform="scale(.5)"><text>small</text></g>'
                       '<image href="https://example.org/missing.png"/></svg>')
        server = McpServer(self.root)
        for sample, status in ((png,"WARN"), (target,"WARN"), (svg,"FAIL")):
            res, err = server._call_tool_payload("review_external_figure", {"figure_file": "source/"+sample.name, "journal": "thesis_a4"})
            self.assertFalse(err, res)
            self.assertEqual(res["status"], status)
            self.assertNotIn(str(self.root), str(res))
        self.assertEqual(res["metrics"]["min_font_pt"], 4)
        self.assertTrue({"SVG_EXTERNAL_LINK","FONT_TOO_SMALL"} <= {f["code"] for f in res["findings"]})
        for bad in ("../large.png", str(svg.resolve())):
            _, err = server._call_tool_payload("review_external_figure", {"figure_file": bad})
            self.assertTrue(err)
        svg.write_text('<svg viewBox="0 0 30 30" width="30mm" height="30mm"><path d="M0 0L1 2"/></svg>')
        self.assertEqual(review_external_figure(svg)["status"], "WARN")
        svg.write_text("<svg/>")
        self.assertEqual(review_external_figure(svg)["status"], "FAIL")

    def test_raster_formats_and_color_warnings(self):
        from PIL import ImageDraw
        im = Image.new("RGB", (1000, 500), "#FFFFFF")
        draw = ImageDraw.Draw(im)
        draw.rectangle((80, 80, 400, 420), fill="#ff0000")
        draw.rectangle((600, 80, 920, 420), fill="#00b000")
        for suffix in (".png", ".tif", ".tiff", ".jpg", ".jpeg", ".webp"):
            with self.subTest(suffix=suffix):
                path = self.src/("color"+suffix)
                im.save(path)
                report = review_external_figure(path, target_width_mm=80)
                self.assertEqual(report["metrics"]["pixels"], [1000,500])
                self.assertGreater(report["metrics"]["effective_ppi"], 300)
                self.assertIn("tritanopia", report["metrics"]["cvd_min_delta_e"])
                if suffix == ".png":
                    self.assertIn("CVD_LOW_SEPARATION", {f["code"] for f in report["findings"]})
        self.assertEqual(review_external_figure(path, target_width_mm=-1)["status"], "FAIL")

    def test_docs_and_tools_follow_open_routes(self):
        from sci_fig.mcp.server import _build_tool_specs
        root = Path(__file__).resolve().parents[1]
        for file in ("README.md", "README_EN.md", "docs/agent_contract.md", "docs/quick_modeling_guide.md"):
            doc = (root/file).read_text(encoding="utf8")
            self.assertNotIn("按固定闭环工作", doc)
            for token in ("free_canvas", "review_external_figure", "scidrawing review"):
                self.assertIn(token, doc)
        skill = (root/"skills/sci-fig-workflow/SKILL.md").read_text(encoding="utf8")
        self.assertIn("layout: free_canvas", skill.split("\x60\x60\x60yaml")[1].split("\x60\x60\x60")[0])
        for token in ("image", "photo", "plot_svg", "crystal", "mesh", "overlays"):
            self.assertIn(token, skill.split("## Quick reference")[1].split("②")[0])
        server = McpServer(self.root)
        data, err = server._call_tool_payload("list_models", {})
        self.assertFalse(err)
        self.assertIn("review_external_figure", data)
        self.assertIn("review_external_figure", {s["name"] for s in _build_tool_specs()})
        self.assertIn("free_canvas", data["flow_layouts"])
        self.assertIn("SimSun", data["canvas"]["cjk_font_family"])
        self.assertIn("bend_mm", data["canvas"]["overlay_parameters"]["arrow"])
        self.assertIn("scale_bar", data["canvas"]["overlays"])

    def test_frozen_template_counts_and_zero_template_benchmarks(self):
        import yaml
        from sci_fig.asset_specs import BUILTIN_MODELS
        from sci_fig.flow_specs import FLOW_LAYOUTS, JOURNAL_LAYOUTS

        open_entry_models = {"image", "photo", "mesh", "plot_svg", "crystal"}

        def assert_open_guard(builtin_models, flow_layouts, journal_layouts, benchmark_specs):
            if len(builtin_models) != 18:
                raise AssertionError(
                    f"BUILTIN_MODELS is frozen at 18 (got {len(builtin_models)}). "
                    "Fix: do not add new closed discipline models; extend L1 free_canvas/overlays/open assets instead."
                )
            if len(flow_layouts) != 15:
                raise AssertionError(
                    f"FLOW_LAYOUTS is frozen at 15 (got {len(flow_layouts)}). "
                    "Fix: do not add new fixed business layouts; use layout: free_canvas."
                )
            if len(journal_layouts) != 12:
                raise AssertionError(
                    f"JOURNAL_LAYOUTS is frozen at 12 (got {len(journal_layouts)}). "
                    "Fix: do not add new fixed journal templates; use layout: free_canvas."
                )
            if len(benchmark_specs) < 7:
                raise AssertionError(
                    f"Expected >= 7 real external open-workflow benchmarks (got {len(benchmark_specs)})."
                )
            closed_models = set(builtin_models) - open_entry_models
            for name, spec in benchmark_specs:
                if spec.get("layout") != "free_canvas":
                    raise AssertionError(
                        f"Benchmark {name} uses layout={spec.get('layout')!r} instead of 'free_canvas'. "
                        "Fix: keep external benchmarks on free_canvas with 0 legacy fixed layouts."
                    )
                for idx, step in enumerate(spec.get("steps", [])):
                    model = (step.get("asset") or {}).get("model")
                    if model in closed_models or (model and model not in open_entry_models):
                        raise AssertionError(
                            f"Benchmark {name} step[{idx}] calls non-open model {model!r}. "
                            "Fix: external benchmarks must use 0 closed discipline models (only image/photo/mesh/plot_svg/crystal)."
                        )

        root = Path(__file__).resolve().parents[1]
        bm_paths = sorted((root / "examples" / "journal_benchmark_open").glob("*/flow.yaml"))
        bm_specs = [(p.parent.name, yaml.safe_load(p.read_text(encoding="utf8"))) for p in bm_paths]
        assert_open_guard(BUILTIN_MODELS, FLOW_LAYOUTS, JOURNAL_LAYOUTS, bm_specs)

        # Red-case self-check: verify guard actually rejects a 19th model or a closed-template benchmark
        closed_sample = next(iter(sorted(set(BUILTIN_MODELS) - open_entry_models)))
        with self.assertRaisesRegex(AssertionError, "BUILTIN_MODELS is frozen at 18"):
            assert_open_guard({**BUILTIN_MODELS, "fake_19th": {}}, FLOW_LAYOUTS, JOURNAL_LAYOUTS, bm_specs)
        with self.assertRaisesRegex(AssertionError, "non-open model"):
            bad_bms = bm_specs + [("fake_bm", {"layout": "free_canvas", "steps": [{"asset": {"model": closed_sample}}]})]
            assert_open_guard(BUILTIN_MODELS, FLOW_LAYOUTS, JOURNAL_LAYOUTS, bad_bms)


if __name__ == "__main__":
    unittest.main()
