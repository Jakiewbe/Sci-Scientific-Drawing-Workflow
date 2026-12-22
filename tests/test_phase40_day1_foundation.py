"""Real open-canvas round trips plus negative checks for delivery and positioning."""
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import yaml
from PIL import Image
from pptx import Presentation
from pptx.util import Mm, Pt

from sci_fig.cli import main
from sci_fig.compositor.canvas_layout import canvas_marks, _zoom_lines
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.export.publication import _run_chrome_raster, _run_chrome_pdf
from sci_fig.flow_specs import flow_to_ir, load_flow_spec
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.external_review import review_external_figure


class DayOne(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.out = self.base/"figure.project"
        self.path = self.base/"flow.yaml"
        Image.new("RGB",(720,720),"#406488").save(self.base/"sample.png")
        self.flow = dict(layout="free_canvas", style="flat", canvas=[183,100], font_family="Arial",
            cjk_font_family="SimSun", steps=[
                dict(id="spec",x=10,y=10,w=30,h=30,asset=dict(model="image",image_file="sample.png")),
                dict(id="zoom",x=70,y=10,w=32,h=32,asset=dict(model="image",image_file="sample.png",clip="circle"))],
            overlays=[
                dict(type="elbow_callout",id="label",target=dict(ref="spec",at=[.5,.6],offset_mm=[1,-2]),
                     end=[45,53],text="CO_{2}\n气体",dot=True,arrow=True),
                dict(type="colorbar",id="bar",pos=[140,25],w_mm=4,h_mm=45,stops=["#000000","#FFFFFF","#B14731"],
                     ticks=[dict(value=0,label="0"),dict(value=1,label="1")],title="Test",unit="K"),
                dict(type="legend",id="key",pos=[10,68],cols=3,entries=[
                    dict(kind=k,label=k,color="#335577") for k in ("swatch","circle","arrow","line","dashed")],
                    bg_color="#FFFFFF",border_color="#335577",corner_radius_mm=1),
                dict(type="zoom_connector",id="focus",to_ref="zoom",from_box=dict(ref="spec",uv=[.6,.4,.8,.6]))])

    def test_bindings_survive_ir_move_and_resize(self):
        self.flow["overlays"].extend([dict(type="ring",id="spot",pos=dict(ref="spec",at=[.5,.5]),r=1),
            {"type":"arrow","id":"bridge","from":{"ref":"spec","at":[0,0]},"to":{"ref":"zoom","at":[1,1]}}])
        ir = flow_to_ir(self.flow,self.path)
        self.assertEqual(ir["layout"]["overlays"][0]["x_mm"],26)
        ir["layout"]["nodes"][0].update(x_mm=12,y_mm=9,w_mm=40,h_mm=40)
        marks = {m["id"]:m for m in canvas_marks(ir,self.base)}
        self.assertEqual((marks["label"]["x2_mm"],marks["label"]["y2_mm"]),(33,31))
        self.assertEqual((marks["spot"]["x_mm"],marks["spot"]["y_mm"]),(32,29))
        self.assertEqual((marks["bridge"]["x_mm"],marks["bridge"]["x2_mm"]),(12,102))
        self.assertEqual(marks["focus"]["x_mm"],36)
        ir["layout"]["overlays"][0]["bindings"]["target"]["ref"]="absent"
        self.assertIn("unknown layer ref"," ".join(validate_ir_v1(ir,base_dir=self.base)))
        self.flow["overlays"][0]["target"]["ref"]="missing"
        with self.assertRaisesRegex(ValueError,"missing"):
            flow_to_ir(self.flow,self.path)
        self.path.write_text(yaml.safe_dump(self.flow),encoding="utf8")
        with self.assertRaisesRegex(ValueError, "target.*missing"):
            load_flow_spec(self.path)

    def test_anchors_use_fitted_bounds_and_mixed_units(self):
        self.flow["steps"][0].update(w=50,h=30)
        self.flow["overlays"] = [{"type":"arrow","id":"pointer","unit":"relative",
                                  "from":[.5,.25],"to":{"ref":"spec","at":[0,1],"offset_mm":[2,0]}}]
        ir = flow_to_ir(self.flow, self.path)
        arrow, = canvas_marks(ir, self.base)
        # 30 mm square image centred in a 50 mm box at x=10, plus 2 mm offset.
        self.assertEqual((arrow["x_mm"],arrow["y_mm"],arrow["x2_mm"],arrow["y2_mm"]),(91.5,25,22,40))

    def test_native_geometry_and_tangency(self):
        ir = flow_to_ir(self.flow,self.path,data_dir=self.out)
        compile_figure_v1(ir,self.out,backend_tag="vector2d")
        svg = ET.parse(self.out/"figure_editable.svg")
        with ZipFile(self.out/"figure_editable.pptx") as z:
            slide = ET.fromstring(z.read("ppt/slides/slide1.xml"))
        self.assertEqual(len(svg.findall(".//{*}linearGradient/{*}stop")),3)
        self.assertEqual(len(slide.findall(".//{*}gradFill/{*}gsLst/{*}gs")),3)
        self.assertTrue(any(e.get("typeface")=="SimSun" for e in slide.iterfind(".//{*}ea")))
        for name in ("label","label_arm","label_text","label_dot","key_bg","key_key4","key_label2",
                     "focus","focus_ray0","focus_ray1","bar","bar_tick1","bar_title"):
            self.assertIsNotNone(svg.find(f".//*[@id='{name}']"),name)
            self.assertIsNotNone(slide.find(f".//{{*}}cNvPr[@name='{name}']"),name)
        for (a,b),(x,y) in _zoom_lines((12,15,6,7),(70,10,32,32),True):
            self.assertAlmostEqual(math.hypot(x-86,y-26),16)
            self.assertAlmostEqual((x-a)*(x-86)+(y-b)*(y-26),0)
        self.assertEqual(list(_zoom_lines((2,4,8,4),(22,4,8,4),False)),
                         [((10,4),(22,4)),((10,8),(22,8))])

    def test_grid_and_five_formats(self):
        self.path.write_text(yaml.safe_dump(self.flow),encoding="utf8")
        args = ["flow","build",str(self.path),"--out",str(self.out),"--quality","final"]
        self.assertEqual(main(args),0)
        master = (self.out/"figure_editable.svg").read_bytes()
        png = (self.out/"figure_300dpi.png").read_bytes()
        def native_content():
            from pypdf import PdfReader
            with ZipFile(self.out/"figure_editable.pptx") as z:
                slide = z.read("ppt/slides/slide1.xml")
            page = PdfReader(self.out/"figure.pdf").pages[0]
            return slide, page.get_contents().get_data()
        content = native_content()
        self.assertFalse((self.out/"debug_grid.jpg").exists())
        self.assertEqual(main(args+["--debug-grid"]),0)
        self.assertEqual(master,(self.out/"figure_editable.svg").read_bytes())
        self.assertEqual(png,(self.out/"figure_300dpi.png").read_bytes())
        self.assertEqual(content,native_content())
        self.assertTrue((self.out/"debug_grid.jpg").is_file())
        self.assertEqual(review_external_figure(self.out)["status"],"FAIL")
        Image.new("RGB",(4323,2363),"white").save(self.out/"figure_600dpi.tiff",dpi=(600,600))
        report = review_external_figure(self.out)
        json.dumps(report)  # TIFF DPI can be a Pillow IFDRational.
        self.assertEqual(len(report["metrics"]["files"]),5)
        self.assertEqual(report["status"],"PASS",report["findings"])
        Image.new("L",(600,300)).save(self.out/"figure_600dpi.tiff",dpi=(300,300))
        codes = {f["code"] for f in review_external_figure(self.out)["findings"]}
        self.assertTrue({"RASTER_COLOR_MODE","DPI_METADATA_MISMATCH","DELIVERY_SIZE_MISMATCH"}<=codes)

    def test_chrome_profiles_and_dumps_cleaned_on_failure(self):
        roots = set()
        def failed(cmd,**opts):
            dirs = [Path(a.split("=",1)[1]) for a in cmd if a.startswith(("--user-data-dir=","--crash-dumps-dir="))]
            self.assertEqual(len(dirs),2)
            self.assertNotEqual(*dirs)
            self.assertEqual(dirs[0].parent,dirs[1].parent)
            roots.add(dirs[0].parent)
            return subprocess.CompletedProcess(cmd,1,stderr="crashpad failure")
        with patch("sci_fig.export.publication.subprocess.run",side_effect=failed):
            for fn in (_run_chrome_raster,_run_chrome_pdf):
                with self.assertRaisesRegex(RuntimeError,"crashpad"):
                    fn(Path("chrome"),'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"/>',10,10,300)
        self.assertEqual(len(roots),2)
        self.assertFalse(any(p.exists() for p in roots))

    def test_overlap_and_font_hierarchy(self):
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        for n,label,size in [("panel","a",5),("title","Heading",12),("caption","Annotation",8)]:
            sh = slide.shapes.add_textbox(Mm(10),Mm(10),Mm(36),Mm(7))
            sh.name,sh.text = n,label
            sh.text_frame.paragraphs[0].runs[0].font.size=Pt(size)
        path = self.base/"bad.pptx"
        prs.save(path)
        codes = {f["code"] for f in review_external_figure(path)["findings"]}
        self.assertTrue({"TEXT_BOX_OVERLAP","FONT_HIERARCHY","FONT_TOO_SMALL"}<=codes)
        svg = self.base/"bad.svg"
        svg.write_text('<svg width="10mm" height="10mm" viewBox="0 0 10 10"><text font-size="1">a</text>'
                       '<text id="title" font-size="4">Heading</text></svg>')
        self.assertIn("FONT_HIERARCHY",{f["code"] for f in review_external_figure(svg)["findings"]})

    def test_named_panels_are_not_axis_ticks(self):
        svg = self.base/"bands.svg"
        svg.write_text('<svg width="100mm" height="50mm" viewBox="0 0 100 50">'
                       '<text id="panel_a" font-size="4">a</text><text id="title_a" font-size="3.5">Bands</text>'
                       '<text font-size="3">R</text><text font-size="3">S</text></svg>')
        report = review_external_figure(svg)
        self.assertGreater(report["metrics"]["font_hierarchy_pt"]["panel"],11)
        self.assertNotIn("FONT_HIERARCHY",{f["code"] for f in report["findings"]})


if __name__=="__main__":
    unittest.main()
