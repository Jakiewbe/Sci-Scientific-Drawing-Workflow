"""Phase 41C tests: yaml_roundtrip, init_from_folder, import/sync PPTX bridge, and preview_server."""
from __future__ import annotations

import json
from pathlib import Path
import threading
import time
import unittest
import urllib.error
import urllib.request
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Mm, Pt

import sci_fig
from sci_fig.compositor.chem_text import add_pptx_rich_text, parse_rich_runs
from sci_fig.flow_specs import build_flow, load_flow_spec
from sci_fig.pptx_bridge import _extract_rich_text, import_from_pptx, init_from_folder, sync_from_pptx
from sci_fig.preview_server import PreviewSession, serve_preview
from sci_fig.yaml_roundtrip import HAS_RUAMEL, dump_yaml_rt, load_yaml_rt, patch_flow_yaml


def _http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict | None = None,
) -> tuple[int, bytes, str]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = dict(headers or {})
    if data is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    # Bypass system/environment proxies for local loopback requests.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5.0) as resp:
            return resp.status, resp.read(), resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers.get("Content-Type", "")


class TestPhase41CBridgeAndPreview(unittest.TestCase):
    def setUp(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _make_png(self, path: Path, size: tuple[int, int], color: str = "#3B6E8C") -> Path:
        im = Image.new("RGB", size, color)
        draw = ImageDraw.Draw(im)
        w, h = size
        draw.rectangle((w // 6, h // 6, 5 * w // 6, 5 * h // 6), outline="#FFFFFF", width=max(2, min(w, h) // 40))
        im.save(path)
        return path

    def _make_svg(self, path: Path, w: int = 400, h: int = 300) -> Path:
        path.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}px" height="{h}px" viewBox="0 0 {w} {h}">'
            f'<rect x="10" y="10" width="{w - 20}" height="{h - 20}" fill="#F8FAFC" stroke="#334155" stroke-width="2"/>'
            f'<path d="M 40 {h - 40} L {w // 2} 80 L {w - 40} {h - 90}" fill="none" stroke="#1D4ED8" stroke-width="4"/>'
            f'<text x="{w // 2}" y="42" font-family="Arial" font-size="22" text-anchor="middle" fill="#0F172A">CV Curve</text>'
            f"</svg>",
            encoding="utf-8",
        )
        return path

    # ------------------------------------------------------------------
    # 1. yaml_roundtrip
    # ------------------------------------------------------------------
    def test_yaml_roundtrip_preserves_comments_and_handles_backup_and_dry_run(self):
        self.assertTrue(HAS_RUAMEL, "ruamel.yaml should be installed in .venv")
        flow_path = self.root / "flow.yaml"
        original_yaml = (
            "# Top-level header comment for manuscript Figure 2\n"
            "layout: free_canvas  # open compositor\n"
            "canvas: [183, 100]\n"
            "style: flat\n"
            "steps:\n"
            "  - id: hero  # main SEM panel\n"
            "    unit: mm\n"
            "    x: 4.0  # left margin\n"
            "    y: 8.0\n"
            "    w: 80.0\n"
            "    h: 60.0\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: hero.png\n"
            "  - unit: mm  # second step without explicit id (matched as '2')\n"
            "    x: 92.0\n"
            "    y: 8.0\n"
            "    w: 80.0\n"
            "    h: 60.0\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: plot.png\n"
            "overlays:\n"
            "  - id: title_lbl  # inline overlay comment\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [20.0, 4.0]\n"
            "    text: Initial Title\n"
            "    font_size_pt: 9.0\n"
            "  - id: untouched_lbl\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [110.0, 4.0]\n"
            "    text: Keep Me\n"
        )
        flow_path.write_text(original_yaml, encoding="utf-8")

        # Dry run must not alter file or create backup.
        dry = patch_flow_yaml(
            flow_path,
            step_updates={"hero": {"x": 12.0}, "2": {"y": 14.0}, "ghost_step": {"x": 1.0}},
            overlay_updates={"title_lbl": {"pos": [25.5, 6.0], "text": "Updated 中文 Title"}, "missing_ov": {"text": "x"}},
            backup=True,
            dry_run=True,
        )
        self.assertEqual(dry["updated_steps"], ["hero", "2"])
        self.assertEqual(dry["updated_overlays"], ["title_lbl"])
        self.assertIn("untouched_lbl", dry["unchanged"])
        self.assertEqual(set(dry["skipped"]), {"ghost_step", "missing_ov"})
        self.assertIsNone(dry["backup_path"])
        self.assertEqual(flow_path.read_text(encoding="utf-8"), original_yaml)
        self.assertFalse((self.root / "flow.yaml.bak").exists())

        # Real write preserves comments and writes atomic .bak.
        res = patch_flow_yaml(
            flow_path,
            step_updates={"hero": {"x": 12.0}, "2": {"y": 14.0}},
            overlay_updates={"title_lbl": {"pos": [25.5, 6.0], "text": "Updated 中文 Title"}},
            backup=True,
            dry_run=False,
        )
        self.assertEqual(res["updated_steps"], ["hero", "2"])
        self.assertEqual(res["updated_overlays"], ["title_lbl"])
        self.assertEqual(res["unchanged"], ["untouched_lbl"])
        self.assertEqual(res["skipped"], [])
        self.assertIsNotNone(res["backup_path"])
        bak = Path(res["backup_path"])
        self.assertTrue(bak.is_file())
        self.assertEqual(bak.read_text(encoding="utf-8"), original_yaml)

        updated_text = flow_path.read_text(encoding="utf-8")
        for expected_comment in (
            "# Top-level header comment for manuscript Figure 2",
            "# open compositor",
            "# main SEM panel",
            "# left margin",
            "# inline overlay comment",
        ):
            self.assertIn(expected_comment, updated_text)

        reloaded = load_yaml_rt(flow_path)
        self.assertEqual(reloaded["steps"][0]["x"], 12.0)
        self.assertEqual(reloaded["steps"][1]["y"], 14.0)
        self.assertEqual(list(reloaded["overlays"][0]["pos"]), [25.5, 6.0])
        self.assertEqual(reloaded["overlays"][0]["text"], "Updated 中文 Title")
        self.assertEqual(reloaded["overlays"][1]["text"], "Keep Me")

        # Direct dump_yaml_rt roundtrip check
        copy_path = self.root / "copy.yaml"
        dump_yaml_rt(reloaded, copy_path, backup=False)
        self.assertIn("# Top-level header comment", copy_path.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------
    # 2. init_from_folder
    # ------------------------------------------------------------------
    def test_init_from_folder_mixed_assets_low_ppi_and_builds_cleanly(self):
        src = self.root / "fig_assets"
        src.mkdir()
        self._make_png(src / "1_sem_highres.png", (1200, 800), "#2B5B84")
        self._make_svg(src / "2_spectrum_曲线.svg", 400, 300)
        self._make_png(src / "10_tiny_lowres.png", (120, 80), "#B45309")

        res = init_from_folder(src, journal="nature_double", build_preview=False)
        flow_yaml = Path(res["flow_yaml"])
        self.assertTrue(flow_yaml.is_file())
        self.assertEqual(res["steps"], 3)
        self.assertEqual(res["overlays"], 3)
        self.assertEqual(res["canvas_mm"][0], 183.0)
        self.assertTrue(res["cjk_detected"])

        # Natural sort order: 1_..., 2_..., 10_...
        files_order = [a["file"] for a in res["assets"]]
        self.assertEqual(files_order, ["1_sem_highres.png", "2_spectrum_曲线.svg", "10_tiny_lowres.png"])

        # Low-PPI warning surfaced upfront for 10_tiny_lowres.png only.
        self.assertEqual(len(res["warnings"]), 1)
        self.assertIn("10_tiny_lowres.png", res["warnings"][0])
        self.assertIn("PPI", res["warnings"][0])

        # Verify open free_canvas spec + aspect ratio preserved (zero distortion).
        flow = load_flow_spec(flow_yaml)
        self.assertEqual(flow["layout"], "free_canvas")
        self.assertEqual(flow["cjk_font_family"], "SimSun")
        self.assertAlmostEqual(flow["steps"][0]["w"] / flow["steps"][0]["h"], 1200 / 800, places=2)
        self.assertAlmostEqual(flow["steps"][1]["w"] / flow["steps"][1]["h"], 400 / 300, places=2)
        self.assertAlmostEqual(flow["steps"][2]["w"] / flow["steps"][2]["h"], 120 / 80, places=2)
        self.assertEqual([ov["text"] for ov in flow["overlays"]], ["a", "b", "c"])

        # Must build cleanly through build_flow!
        proj = src / "figure.project"
        build_res = build_flow(flow_yaml, proj, quality="preview")
        self.assertTrue(Path(build_res["svg_path"]).is_file())
        self.assertTrue(Path(build_res["pptx_path"]).is_file())
        self.assertTrue(Path(build_res["png"]).is_file())
        self.assertTrue(Path(build_res["pdf"]).is_file())

    # ------------------------------------------------------------------
    # 3. import_from_pptx
    # ------------------------------------------------------------------
    def test_import_from_pptx_multishape_and_builds_cleanly(self):
        img1 = self._make_png(self.root / "p1.png", (900, 600), "#2563EB")
        img2 = self._make_png(self.root / "p2.png", (800, 800), "#0F766E")

        prs = Presentation()
        prs.slide_width = Mm(240)
        prs.slide_height = Mm(140)
        slide = prs.slides.add_slide(prs.slide_layouts[6])

        # Picture 1
        pic1 = slide.shapes.add_picture(str(img1), Mm(10), Mm(20), width=Mm(75), height=Mm(50))
        pic1.name = "Hero SEM"

        # Picture 2 (duplicate of img1 to verify SHA-256 deduplication!)
        pic2 = slide.shapes.add_picture(str(img1), Mm(10), Mm(80), width=Mm(60), height=Mm(40))
        pic2.name = "Hero Duplicate"

        # Picture 3: cropped + circle clipped
        pic3 = slide.shapes.add_picture(str(img2), Mm(105), Mm(20), width=Mm(50), height=Mm(50))
        pic3.name = "Loupe Inset"
        pic3.crop_left = 0.1
        pic3.crop_right = 0.1
        pic3.crop_top = 0.15
        pic3.crop_bottom = 0.15
        prst = pic3._element.spPr.find("{*}prstGeom")
        prst.set("prst", "ellipse")

        # Multiline textbox with superscript/subscript + bold + color
        tb = slide.shapes.add_textbox(Mm(10), Mm(4), Mm(95), Mm(12))
        tb.name = "Title Box"
        tf = tb.text_frame
        p0 = tf.paragraphs[0]
        p0.alignment = PP_ALIGN.LEFT
        r1 = p0.add_run()
        r1.text = "CO"
        r1.font.size = Pt(12)
        r1.font.bold = True
        r1.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)
        r2 = p0.add_run()
        r2.text = "2"
        r2.font.size = Pt(12)
        r2.font.bold = True
        r2._r.get_or_add_rPr().set("baseline", "-25000")
        r3 = p0.add_run()
        r3.text = " + Li"
        r3.font.size = Pt(12)
        r3.font.bold = True
        r4 = p0.add_run()
        r4.text = "+"
        r4.font.size = Pt(12)
        r4.font.bold = True
        r4._r.get_or_add_rPr().set("baseline", "30000")
        p1 = tf.add_paragraph()
        p1.alignment = PP_ALIGN.LEFT
        r5 = p1.add_run()
        r5.text = "Reduction Pathway"
        r5.font.size = Pt(10)

        # Arrow connector
        arr = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(86), Mm(45), Mm(103), Mm(45))
        arr.name = "Flow Arrow"
        arr.line.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
        arr.line.width = Pt(1.5)
        ln = arr.line._get_or_add_ln()
        head = OxmlElement("a:tailEnd")
        head.attrib.update({"type": "triangle", "w": "med", "len": "med"})
        ln.append(head)

        # Rounded box
        box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Mm(165), Mm(25), Mm(60), Mm(40))
        box.name = "Summary Box"
        box.fill.solid()
        box.fill.fore_color.rgb = RGBColor(0xEC, 0xFE, 0xFF)
        box.line.color.rgb = RGBColor(0x0E, 0x74, 0x90)
        box.line.width = Pt(1.2)

        draft_pptx = self.root / "draft.pptx"
        prs.save(str(draft_pptx))

        out_dir = self.root / "imported_proj"
        res = import_from_pptx(draft_pptx, out_dir, journal="nature_double")
        flow_yaml = Path(res["flow_yaml"])
        self.assertTrue(flow_yaml.is_file())
        # 3 pictures using 2 unique image blobs -> deduplicated to 2 extracted files!
        self.assertEqual(res["assets_extracted"], 2)
        self.assertEqual(res["steps"], 3)
        self.assertEqual(res["overlays"], 3)
        self.assertEqual(res["canvas_mm"][0], 183.0)
        self.assertAlmostEqual(res["canvas_mm"][0] / res["canvas_mm"][1], 240.0 / 140.0, places=2)

        flow = load_flow_spec(flow_yaml)
        self.assertEqual(flow["layout"], "free_canvas")
        loupe_step = flow["steps"][2]
        self.assertEqual(loupe_step["asset"]["clip"], "circle")
        self.assertEqual(loupe_step["asset"]["crop_uv"], [0.1, 0.15, 0.9, 0.85])
        self.assertEqual(loupe_step["asset"]["evidence_type"], "schematic")

        ov_by_type = {ov["type"]: ov for ov in flow["overlays"]}
        self.assertIn("text", ov_by_type)
        self.assertIn("arrow", ov_by_type)
        self.assertIn("box", ov_by_type)
        self.assertEqual(ov_by_type["text"]["text"], "CO_{2} + Li^{+}\nReduction Pathway")
        self.assertGreaterEqual(ov_by_type["text"]["font_size_pt"], 6.0)
        self.assertIn("corner_radius_mm", ov_by_type["box"])

        # Imported flow.yaml MUST build cleanly via build_flow into valid SVG + PPTX!
        proj_dir = out_dir / "figure.project"
        build_res = build_flow(flow_yaml, proj_dir, quality="preview")
        svg_root = ET.parse(build_res["svg_path"]).getroot()
        self.assertTrue(svg_root.tag.endswith("svg"))
        built_prs = Presentation(build_res["pptx_path"])
        self.assertEqual(len(built_prs.slides), 1)

    # ------------------------------------------------------------------
    # 4. sync_from_pptx
    # ------------------------------------------------------------------
    def test_sync_from_pptx_updates_coords_and_text_preserves_comments_and_ignores_jitter(self):
        src = self.root / "sync_case"
        src.mkdir()
        self._make_png(src / "a.png", (600, 400), "#1D4ED8")
        self._make_png(src / "b.png", (600, 400), "#0F766E")

        flow_yaml = src / "flow.yaml"
        flow_yaml.write_text(
            "# Sync round-trip header comment\n"
            "layout: free_canvas\n"
            "canvas: [183, 100]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: panel_a  # step A comment\n"
            "    unit: mm\n"
            "    x: 10.0\n"
            "    y: 18.0\n"
            "    w: 60.0\n"
            "    h: 40.0\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: a.png\n"
            "  - id: panel_b  # step B untouched\n"
            "    unit: mm\n"
            "    x: 100.0\n"
            "    y: 18.0\n"
            "    w: 60.0\n"
            "    h: 40.0\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: b.png\n"
            "overlays:\n"
            "  - id: lbl_a  # editable title comment\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [40.0, 10.0]\n"
            "    text: Panel A\n"
            "    font_size_pt: 9.0\n"
            "    bold: true\n"
            "  - id: lbl_b\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 10.0]\n"
            "    text: Panel B\n"
            "    font_size_pt: 9.0\n"
            "    bold: true\n"
            "  - id: callout_1\n"
            "    type: elbow_callout\n"
            "    unit: mm\n"
            "    target: {ref: panel_a, at: [0.5, 0.5]}\n"
            "    end: [45.0, 74.0]\n"
            "    text: Active Site\n"
            "    font_size_pt: 8.0\n"
            "  - id: box_1\n"
            "    type: box\n"
            "    unit: mm\n"
            "    pos: [100.0, 68.0]\n"
            "    w: 32.0\n"
            "    h: 16.0\n"
            "    color: '#334155'\n"
            "  - id: scale_1\n"
            "    type: scale_bar\n"
            "    unit: mm\n"
            "    pos: [142.0, 82.0]\n"
            "    length_mm: 16.0\n"
            "    label: 200 nm\n"
            "    font_size_pt: 8.0\n",
            encoding="utf-8",
        )

        proj = src / "figure.project"
        build_res = build_flow(flow_yaml, proj, quality="preview")
        pptx_path = Path(build_res["pptx_path"])

        # Edit figure_editable.pptx via python-pptx:
        # - Move step 1 picture (+8 mm X)
        # - Move lbl_a (+5 mm X, +3 mm Y) and change text
        # - Move callout_1_text (+4 mm X) and change text
        # - Move box_1 (+3 mm Y) and edit scale_1_text label
        # - Add sub-0.2 mm jitter (+0.08 mm) to panel_b and lbl_b (must remain unchanged!)
        prs = Presentation(str(pptx_path))
        shapes = {sh.name: sh for sh in prs.slides[0].shapes}
        self.assertIn("image_s1_view", shapes)
        self.assertIn("image_s2_view", shapes)
        self.assertIn("lbl_a", shapes)
        self.assertIn("callout_1_text", shapes)
        self.assertIn("box_1", shapes)
        self.assertIn("scale_1_text", shapes)

        shapes["image_s1_view"].left = int(shapes["image_s1_view"].left + Mm(8.0))
        shapes["image_s2_view"].left = int(shapes["image_s2_view"].left + Mm(0.08))

        shapes["lbl_a"].left = int(shapes["lbl_a"].left + Mm(5.0))
        shapes["lbl_a"].top = int(shapes["lbl_a"].top + Mm(3.0))
        shapes["lbl_a"].text_frame.paragraphs[0].runs[0].text = "Panel A Revised"

        shapes["lbl_b"].left = int(shapes["lbl_b"].left + Mm(0.08))

        shapes["callout_1_text"].left = int(shapes["callout_1_text"].left + Mm(4.0))
        shapes["callout_1_text"].text_frame.paragraphs[0].runs[0].text = "Catalytic Site"

        shapes["box_1"].top = int(shapes["box_1"].top + Mm(3.0))
        shapes["scale_1_text"].text_frame.paragraphs[0].runs[0].text = "500 nm"

        edited_pptx = src / "figure_edited_by_user.pptx"
        prs.save(str(edited_pptx))

        sync_res = sync_from_pptx(edited_pptx, flow_yaml, backup=True)
        self.assertEqual(sync_res["updated_steps"], ["panel_a"])
        self.assertEqual(set(sync_res["updated_overlays"]), {"lbl_a", "callout_1", "box_1", "scale_1"})
        self.assertIn("panel_b", sync_res["unchanged"])
        self.assertIn("lbl_b", sync_res["unchanged"])
        self.assertTrue(Path(sync_res["backup_path"]).is_file())

        raw_text = flow_yaml.read_text(encoding="utf-8")
        self.assertIn("# Sync round-trip header comment", raw_text)
        self.assertIn("# step A comment", raw_text)
        self.assertIn("# editable title comment", raw_text)

        updated = load_flow_spec(flow_yaml)
        self.assertAlmostEqual(updated["steps"][0]["x"], 18.0, places=1)
        self.assertAlmostEqual(updated["steps"][1]["x"], 100.0, places=2)
        self.assertAlmostEqual(updated["overlays"][0]["pos"][0], 45.0, places=1)
        self.assertAlmostEqual(updated["overlays"][0]["pos"][1], 13.0, places=1)
        self.assertEqual(updated["overlays"][0]["text"], "Panel A Revised")
        self.assertAlmostEqual(updated["overlays"][1]["pos"][0], 130.0, places=2)
        self.assertAlmostEqual(updated["overlays"][2]["end"][0], 49.0, places=1)
        self.assertEqual(updated["overlays"][2]["text"], "Catalytic Site")
        self.assertAlmostEqual(updated["overlays"][3]["pos"][1], 71.0, places=1)
        self.assertEqual(updated["overlays"][4]["label"], "500 nm")

        # Recompile updated flow.yaml cleanly!
        rebuilt = build_flow(flow_yaml, src / "figure_rebuilt.project", quality="preview")
        self.assertTrue(Path(rebuilt["svg_path"]).is_file())
        self.assertTrue(Path(rebuilt["pptx_path"]).is_file())

    # ------------------------------------------------------------------
    # 5. preview_server
    # ------------------------------------------------------------------
    def test_preview_server_lifecycle_csrf_anchor_meta_patch_and_watch(self):
        src = self.root / "preview_case"
        src.mkdir()
        # 1000x750 px at 80x60 mm == 317.5 PPI (>= 300 PPI publication threshold).
        self._make_png(src / "panel.png", (1000, 750), "#335577")
        flow_yaml = src / "flow.yaml"
        flow_yaml.write_text(
            "# Preview server header comment\n"
            "layout: free_canvas\n"
            "canvas: [120, 80]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: main_panel  # inline panel comment\n"
            "    unit: mm\n"
            "    x: 10.0\n"
            "    y: 12.0\n"
            "    w: 80.0\n"
            "    h: 60.0\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: panel.png\n"
            "overlays:\n"
            "  - id: caption_a  # inline overlay comment\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [50.0, 6.0]\n"
            "    text: Sample A\n"
            "    font_size_pt: 9.0\n",
            encoding="utf-8",
        )

        threads_before = {t.ident for t in threading.enumerate()}
        t0 = time.perf_counter()

        with PreviewSession(flow_yaml, out_dir=src / "figure.project", port=0) as session:
            self.assertGreater(session.port, 0)
            self.assertTrue(session.url.startswith("http://127.0.0.1:"))

            # GET / returns HTML UI with embedded CSRF token.
            code, body, ctype = _http_request(session.url)
            self.assertEqual(code, 200)
            self.assertIn("text/html", ctype)
            page = body.decode("utf-8")
            self.assertIn(session.token, page)
            self.assertIn("Anchor Picker", page)
            self.assertIn("Drag-to-Edit", page)
            self.assertIn("Live Critique", page)

            # GET /api/status
            code, body, _ = _http_request(session.url + "api/status")
            self.assertEqual(code, 200)
            status = json.loads(body)
            self.assertTrue(status["ok"])
            self.assertEqual(status["revision"], 1)
            self.assertEqual(status["canvas_mm"], [120.0, 80.0])

            # GET /api/meta returns layer_rects for Anchor Picker
            code, body, _ = _http_request(session.url + "api/meta")
            self.assertEqual(code, 200)
            meta = json.loads(body)
            self.assertIn("main_panel", meta["layer_rects"])
            lr = meta["layer_rects"]["main_panel"]
            self.assertAlmostEqual(lr["x_mm"], 10.0, places=2)
            self.assertAlmostEqual(lr["w_mm"], 80.0, places=2)
            self.assertEqual(meta["critique"]["overall_status"], "PASS")

            # GET /api/svg returns valid SVG document
            code, body, ctype = _http_request(session.url + "api/svg")
            self.assertEqual(code, 200)
            self.assertIn("image/svg+xml", ctype)
            svg_before = body
            self.assertTrue(ET.fromstring(svg_before).tag.endswith("svg"))

            # CSRF enforcement: missing or wrong token -> 403 on ALL mutating endpoints!
            for ep in ("api/patch", "api/rebuild", "api/autofix"):
                code_no, _, _ = _http_request(session.url + ep, method="POST", payload={})
                self.assertEqual(code_no, 403, f"{ep} must reject missing token")
                code_bad, _, _ = _http_request(
                    session.url + ep,
                    method="POST",
                    headers={"X-SciDrawing-Token": "wrong-token"},
                    payload={},
                )
                self.assertEqual(code_bad, 403, f"{ep} must reject invalid token")

            # Valid POST /api/patch updates flow.yaml preserving comments and rebuilds SVG cleanly.
            code, body, _ = _http_request(
                session.url + "api/patch",
                method="POST",
                headers={"X-SciDrawing-Token": session.token},
                payload={
                    "overlay_updates": {"caption_a": {"unit": "mm", "pos": [62.5, 7.0], "text": "Sample B"}},
                    "backup": True,
                    "rebuild": True,
                },
            )
            self.assertEqual(code, 200, body.decode("utf-8", errors="replace"))
            patch_resp = json.loads(body)
            self.assertTrue(patch_resp["ok"])
            self.assertEqual(patch_resp["patch"]["updated_overlays"], ["caption_a"])
            self.assertGreater(patch_resp["revision"], 1)

            yaml_after = flow_yaml.read_text(encoding="utf-8")
            self.assertIn("# Preview server header comment", yaml_after)
            self.assertIn("# inline panel comment", yaml_after)
            self.assertIn("# inline overlay comment", yaml_after)
            self.assertIn("Sample B", yaml_after)

            code, svg_after, _ = _http_request(session.url + "api/svg")
            self.assertEqual(code, 200)
            self.assertIn(b"Sample B", svg_after)
            self.assertNotEqual(svg_before, svg_after)

            # Live file watch: editing flow.yaml on disk triggers rebuild on GET /api/status.
            rev_before_watch = patch_resp["revision"]
            time.sleep(0.02)
            flow_yaml.write_text(yaml_after.replace("Sample B", "Sample C"), encoding="utf-8")
            code, body, _ = _http_request(session.url + "api/status")
            self.assertEqual(code, 200)
            st_after = json.loads(body)
            self.assertGreater(st_after["revision"], rev_before_watch)
            _, svg_watch, _ = _http_request(session.url + "api/svg")
            self.assertIn(b"Sample C", svg_watch)

            # POST /api/autofix with valid token succeeds cleanly.
            code, body, _ = _http_request(
                session.url + "api/autofix",
                method="POST",
                headers={"X-SciDrawing-Token": session.token},
                payload={},
            )
            self.assertEqual(code, 200)
            self.assertTrue(json.loads(body)["ok"])

        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 2.0, f"PreviewSession round-trip exceeded 2s: {elapsed:.2f}s")

        # Verify 0 leaked preview server threads after clean shutdown.
        leaked = [
            t.name
            for t in threading.enumerate()
            if t.ident not in threads_before and t.is_alive() and t.name.startswith("scidrawing-preview-")
        ]
        self.assertEqual(leaked, [], f"Leaked preview threads: {leaked}")

        # Verify serve_preview convenience wrapper starts and stops cleanly on port 0.
        s2 = serve_preview(flow_yaml, out_dir=src / "figure.project", port=0, open_browser=False)
        try:
            code, _, _ = _http_request(s2.url + "api/status")
            self.assertEqual(code, 200)
        finally:
            s2.stop()

    def test_preview_server_autofix_rescues_overlapping_overlays(self):
        src = self.root / "autofix_case"
        src.mkdir()
        self._make_png(src / "panel.png", (1000, 750), "#335577")
        flow_yaml = src / "flow.yaml"
        flow_yaml.write_text(
            "# Autofix recovery test\n"
            "layout: free_canvas\n"
            "canvas: [120, 80]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: p1\n"
            "    unit: mm\n"
            "    x: 10.0\n"
            "    y: 16.0\n"
            "    w: 80.0\n"
            "    h: 60.0\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: panel.png\n"
            "overlays:\n"
            "  - id: ov_a\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [50.0, 6.0]\n"
            "    text: First Label\n"
            "    font_size_pt: 8.0\n"
            "  - id: ov_b\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [50.0, 6.5]\n"
            "    text: Colliding Label\n"
            "    font_size_pt: 6.0\n",
            encoding="utf-8",
        )
        with PreviewSession(flow_yaml, out_dir=src / "figure.project", port=0) as session:
            # Initial build fails hard constraints (text_overlap + min_font_pt < 7.0)
            _, st_body, _ = _http_request(session.url + "api/status")
            self.assertFalse(json.loads(st_body)["ok"])

            # POST /api/autofix rescues the colliding & undersized overlay!
            code, af_body, _ = _http_request(
                session.url + "api/autofix",
                method="POST",
                headers={"X-SciDrawing-Token": session.token},
                payload={},
            )
            self.assertEqual(code, 200, af_body.decode("utf-8", errors="replace"))
            af_res = json.loads(af_body)
            self.assertTrue(af_res["ok"])
            self.assertTrue(af_res["moved"])
            self.assertTrue(af_res["resized"])
            self.assertIn("# Autofix recovery test", flow_yaml.read_text(encoding="utf-8"))
            self.assertEqual(af_res["meta"]["critique"]["overall_status"], "PASS")

    # ------------------------------------------------------------------
    # 6. Round 1 review BLOCKING #2 & #5 regressions
    # ------------------------------------------------------------------
    def test_pptx_rich_text_readback_preserves_set_braces_literal_underscore_and_delimiters(self):
        cases = [
            "$x$ ∈ {$y$, $z$}",
            "$x$ ∉ {$y$, $z$}",
            "$x$_$y$",
            "$x$^$y$",
            "$x$, $y$; $z$: $w$",
            "$x$($y$) [$z$]",
            r"$x$\$y$",
            "$k_B T$",
            "$E_F = k_B T$",
            "$a$ + $b$ − $c$ ≤ $d$",
            "Li^+",
            "CO_2",
        ]
        for expr in cases:
            with self.subTest(expr=expr):
                prs = Presentation()
                slide = prs.slides.add_slide(prs.slide_layouts[6])
                tb = slide.shapes.add_textbox(Mm(10), Mm(10), Mm(90), Mm(12))
                add_pptx_rich_text(tb.text_frame, expr, 9.0, [], font_family="Arial")
                extracted, sz, _, _, _ = _extract_rich_text(tb.text_frame)
                self.assertAlmostEqual(sz, 9.0, places=1)
                self.assertEqual(
                    parse_rich_runs(extracted),
                    parse_rich_runs(expr),
                    f"Readback mutated {expr!r} -> {extracted!r}",
                )

        # Explicit guard on the two reported corruptions:
        # (a) `{` must NOT be dropped on `$x$ ∈ {$y$, $z$}`
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        tb_set = slide.shapes.add_textbox(Mm(10), Mm(10), Mm(80), Mm(12))
        add_pptx_rich_text(tb_set.text_frame, "$x$ ∈ {$y$, $z$}", 9.0, [], font_family="Arial")
        ext_set, _, _, _, _ = _extract_rich_text(tb_set.text_frame)
        self.assertEqual("".join(s for s, _, _ in parse_rich_runs(ext_set)), "x ∈ {y, z}")
        self.assertEqual(ext_set, "$x$ ∈ {$y$, $z$}")

        # (b) literal `_` in `$x$_$y$` must NOT turn `y` into a subscript
        tb_us = slide.shapes.add_textbox(Mm(10), Mm(25), Mm(80), Mm(12))
        add_pptx_rich_text(tb_us.text_frame, "$x$_$y$", 9.0, [], font_family="Arial")
        ext_us, _, _, _, _ = _extract_rich_text(tb_us.text_frame)
        self.assertEqual(
            parse_rich_runs(ext_us),
            [("x", "normal", True), ("_", "normal", False), ("y", "normal", True)],
        )
        self.assertEqual(ext_us, "$x$_$y$")

    def test_sync_from_pptx_unedited_rich_expressions_zero_spurious_rewrites(self):
        src = self.root / "sync_rich_noop"
        src.mkdir()
        self._make_png(src / "a.png", (600, 400), "#1D4ED8")

        flow_yaml = src / "flow.yaml"
        original_yaml = (
            "layout: free_canvas\n"
            "canvas: [183, 110]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: panel_a\n"
            "    unit: mm\n"
            "    x: 8.0\n"
            "    y: 12.0\n"
            "    w: 75.0\n"
            "    h: 50.0\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: a.png\n"
            "overlays:\n"
            "  - id: lbl_set\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 14.0]\n"
            "    text: '$x$ ∈ {$y$, $z$}'\n"
            "    font_size_pt: 9.0\n"
            "  - id: lbl_us\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 26.0]\n"
            "    text: '$x$_$y$'\n"
            "    font_size_pt: 9.0\n"
            "  - id: lbl_kbt\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 38.0]\n"
            "    text: '$k_B T$'\n"
            "    font_size_pt: 9.0\n"
            "  - id: lbl_chem\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 50.0]\n"
            "    text: 'Li^+ / CO_2'\n"
            "    font_size_pt: 9.0\n"
            "  - id: lbl_eg\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 62.0]\n"
            "    text: '$E_g = 1.72$ eV'\n"
            "    font_size_pt: 9.0\n"
            "  - id: lbl_alpha\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 74.0]\n"
            "    text: '$\\alpha$ = 0.5'\n"
            "    font_size_pt: 9.0\n"
        )
        flow_yaml.write_text(original_yaml, encoding="utf-8")

        proj = src / "figure.project"
        build_res = build_flow(flow_yaml, proj, quality="preview")
        pptx_path = Path(build_res["pptx_path"])

        sync_res = sync_from_pptx(pptx_path, flow_yaml, backup=False)
        self.assertEqual(sync_res["changes"], [], f"Unexpected spurious rewrites: {sync_res['changes']}")
        self.assertEqual(sync_res["updated_overlays"], [])
        self.assertEqual(sync_res["updated_steps"], [])
        self.assertEqual(flow_yaml.read_text(encoding="utf-8"), original_yaml)

        # Editing only `lbl_set` in PPTX (`z` -> `w`) must sync cleanly with zero dropped `{`
        # and leave all other unedited rich expressions untouched!
        prs = Presentation(str(pptx_path))
        shapes = {sh.name: sh for sh in prs.slides[0].shapes}
        for run in shapes["lbl_set"].text_frame.paragraphs[0].runs:
            if run.text == "z":
                run.text = "w"
        edited_pptx = src / "edited_set.pptx"
        prs.save(str(edited_pptx))

        edit_res = sync_from_pptx(edited_pptx, flow_yaml, backup=False)
        self.assertEqual(edit_res["updated_overlays"], ["lbl_set"])
        updated = load_flow_spec(flow_yaml)
        by_id = {ov["id"]: ov for ov in updated["overlays"]}
        self.assertEqual(by_id["lbl_set"]["text"], "$x$ ∈ {$y$, $w$}")
        self.assertEqual(by_id["lbl_us"]["text"], "$x$_$y$")
        self.assertEqual(by_id["lbl_kbt"]["text"], "$k_B T$")
        self.assertEqual(by_id["lbl_chem"]["text"], "Li^+ / CO_2")
        self.assertEqual(by_id["lbl_eg"]["text"], "$E_g = 1.72$ eV")
        self.assertEqual(by_id["lbl_alpha"]["text"], r"$\alpha$ = 0.5")

    def test_sync_from_pptx_threads_figure_cjk_font_family_yahei_wrap_zero_drift(self):
        src = self.root / "sync_cjk_yahei"
        src.mkdir()
        self._make_png(src / "a.png", (600, 400), "#0F766E")

        flow_yaml = src / "flow.yaml"
        original_yaml = (
            "layout: free_canvas\n"
            "canvas: [160, 100]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "cjk_font_family: Microsoft YaHei\n"
            "steps:\n"
            "  - id: panel_a\n"
            "    unit: mm\n"
            "    x: 6.0\n"
            "    y: 10.0\n"
            "    w: 60.0\n"
            "    h: 40.0\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: a.png\n"
            "overlays:\n"
            "  - id: cjk_9char\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [95.0, 20.0]\n"
            "    w_mm: 13.0\n"
            "    align: center\n"
            "    text: 单原子催化中心位点\n"
            "    font_size_pt: 9.0\n"
            "    bold: true\n"
            "  - id: cjk_8char\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [122.0, 20.0]\n"
            "    w_mm: 13.0\n"
            "    align: left\n"
            "    text: 单原子催化中心位\n"
            "    font_size_pt: 9.0\n"
            "    bold: true\n"
            "  - id: cjk_callout\n"
            "    type: elbow_callout\n"
            "    unit: mm\n"
            "    target: [50.0, 40.0]\n"
            "    end: [76.0, 62.0]\n"
            "    text: 单原子催化中心位点\n"
            "    font_size_pt: 9.0\n"
            "    bold: true\n"
            "  - id: cjk_box\n"
            "    type: box\n"
            "    unit: mm\n"
            "    pos: [126.0, 56.0]\n"
            "    w: 13.0\n"
            "    h: 18.0\n"
            "    text: 单原子催化中心位点\n"
            "    font_size_pt: 9.0\n"
            "    bold: true\n"
        )
        flow_yaml.write_text(original_yaml, encoding="utf-8")

        proj = src / "figure.project"
        build_res = build_flow(flow_yaml, proj, quality="preview")
        pptx_path = Path(build_res["pptx_path"])

        # Verify PPTX itself wrapped 9-char CJK under Microsoft YaHei 9pt bold @ 13mm as 4/4/1.
        prs = Presentation(str(pptx_path))
        shapes = {sh.name: sh for sh in prs.slides[0].shapes}
        ext_9, _, _, _, _ = _extract_rich_text(shapes["cjk_9char"].text_frame)
        self.assertEqual([len(ln) for ln in ext_9.split("\n")], [4, 4, 1], f"Unexpected wrap: {ext_9!r}")
        ext_box, _, _, _, _ = _extract_rich_text(shapes["cjk_box_text"].text_frame)
        self.assertEqual([len(ln) for ln in ext_box.split("\n")], [4, 4, 1], f"Unexpected box wrap: {ext_box!r}")

        # Unedited PPTX sync must produce 0 spurious diff (neither pos nor text drift!).
        sync_res = sync_from_pptx(pptx_path, flow_yaml, backup=False)
        self.assertEqual(sync_res["changes"], [], f"Unexpected CJK sync drift: {sync_res['changes']}")
        self.assertEqual(sync_res["updated_overlays"], [])
        self.assertEqual(flow_yaml.read_text(encoding="utf-8"), original_yaml)

        # Moving cjk_9char by (+5 mm, +3 mm) must sync ONLY `pos` and NOT rewrite unwrapped `text`!
        shapes["cjk_9char"].left = int(shapes["cjk_9char"].left + Mm(5.0))
        shapes["cjk_9char"].top = int(shapes["cjk_9char"].top + Mm(3.0))
        moved_pptx = src / "moved.pptx"
        prs.save(str(moved_pptx))

        moved_res = sync_from_pptx(moved_pptx, flow_yaml, backup=False)
        self.assertEqual(moved_res["updated_overlays"], ["cjk_9char"])
        self.assertEqual(len(moved_res["changes"]), 1)
        self.assertNotIn("text", moved_res["changes"][0]["updates"])
        reloaded = load_flow_spec(flow_yaml)
        self.assertAlmostEqual(reloaded["overlays"][0]["pos"][0], 100.0, places=1)
        self.assertAlmostEqual(reloaded["overlays"][0]["pos"][1], 23.0, places=1)
        self.assertEqual(reloaded["overlays"][0]["text"], "单原子催化中心位点")

    # ------------------------------------------------------------------
    # 7. Round 2 review BLOCKING #2 & #5 regressions
    # ------------------------------------------------------------------
    def test_pptx_rich_text_readback_lossless_mathrm_and_literal_scripts(self):
        from sci_fig.pptx_bridge import _coalesce_rich_runs, _format_paragraph_rich_runs

        # (a) Direct rich-expression roundtrip via PPTX add_pptx_rich_text -> _extract_rich_text
        rich_cases = [
            r"$x\mathrm{_1}y$",
            r"$x\mathrm{_1}y + 1$",
            r"$x\mathrm{_1}y + z$",
            r"$x$_$y$",
            r"$x$ ∈ {$y$, $z$}",
            r"$\mathrm{a_1}$",
            r"$\mathrm{a_}${1}",
            r"$\mathrm{x^2+}$",
            r"$x$$\mathrm{_}${1}$y$",
        ]
        for expr in rich_cases:
            with self.subTest(expr=expr):
                prs = Presentation()
                slide = prs.slides.add_slide(prs.slide_layouts[6])
                tb = slide.shapes.add_textbox(Mm(10), Mm(10), Mm(100), Mm(12))
                add_pptx_rich_text(tb.text_frame, expr, 9.0, [], font_family="Arial")
                extracted, sz, _, _, _ = _extract_rich_text(tb.text_frame)
                self.assertAlmostEqual(sz, 9.0, places=1)
                self.assertEqual(
                    _coalesce_rich_runs(parse_rich_runs(extracted), normalize_scripts=True),
                    _coalesce_rich_runs(parse_rich_runs(expr), normalize_scripts=True),
                    f"Lossy readback for {expr!r} -> {extracted!r}",
                )

        # (b) Literal normal PPTX runs containing `_1`, `_{1}`, `^2+`, and split PowerPoint runs
        literal_token_cases = [
            ([("a_1", "normal", False)], [("a_1", "normal", False)]),
            ([("x_{1}", "normal", False)], [("x_{1}", "normal", False)]),
            ([("x^2+", "normal", False)], [("x^2+", "normal", False)]),
            ([("a_{1} + b^{2-}", "normal", False)], [("a_{1} + b^{2-}", "normal", False)]),
            (
                [("x", "normal", True), ("_1", "normal", False), ("y", "normal", True)],
                [("x", "normal", True), ("_1", "normal", False), ("y", "normal", True)],
            ),
            # PowerPoint frequently splits edited runs with identical formatting: "_" + "1"
            (
                [("x", "normal", True), ("_", "normal", False), ("1", "normal", False), ("y", "normal", True)],
                [("x", "normal", True), ("_1", "normal", False), ("y", "normal", True)],
            ),
            (
                [("x", "normal", True), ("_{1}", "normal", False), ("y", "normal", True)],
                [("x", "normal", True), ("_{1}", "normal", False), ("y", "normal", True)],
            ),
            (
                [("$", "normal", False), ("1", "sub", False), ("$", "normal", False)],
                [("$", "normal", False), ("1", "sub", False), ("$", "normal", False)],
            ),
            (
                [(r"\alpha", "normal", False)],
                [(r"\alpha", "normal", False)],
            ),
        ]
        for raw_tokens, expected_runs in literal_token_cases:
            with self.subTest(tokens=raw_tokens):
                formatted = _format_paragraph_rich_runs(raw_tokens)
                reparsed = _coalesce_rich_runs(parse_rich_runs(formatted), normalize_scripts=True)
                self.assertEqual(
                    reparsed,
                    expected_runs,
                    f"_format_paragraph_rich_runs({raw_tokens!r}) -> {formatted!r} reparsed as {reparsed!r}",
                )

        # (b2) Empty-runs paragraph fallback path (`para.runs == []`) also escapes literal `_1` / `_{1}` safely
        class _FakeP:
            def find(self, *_args):
                return None

        class _FakePara:
            def __init__(self, text: str):
                self.text = text
                self.runs = []
                self.alignment = None
                self._p = _FakeP()

        class _FakeFrame:
            def __init__(self, text: str):
                self.paragraphs = [_FakePara(text)]

        for raw_txt in ("a_1", "x_{1}", "x^2+"):
            with self.subTest(empty_runs_text=raw_txt):
                ext_empty, _, _, _, _ = _extract_rich_text(_FakeFrame(raw_txt))
                self.assertEqual(
                    _coalesce_rich_runs(parse_rich_runs(ext_empty), normalize_scripts=True),
                    [(raw_txt, "normal", False)],
                )

        # (c) import_from_pptx end-to-end preserves `$x\mathrm{_1}y$` and literal `a_{1} / x^2+`
        prs = Presentation()
        prs.slide_width = Mm(180)
        prs.slide_height = Mm(90)
        slide = prs.slides.add_slide(prs.slide_layouts[6])

        tb_math = slide.shapes.add_textbox(Mm(10), Mm(10), Mm(70), Mm(12))
        tb_math.name = "Math Box"
        add_pptx_rich_text(tb_math.text_frame, r"$x\mathrm{_1}y$", 10.0, [], font_family="Arial")

        tb_lit = slide.shapes.add_textbox(Mm(10), Mm(30), Mm(70), Mm(12))
        tb_lit.name = "Literal Box"
        r_lit = tb_lit.text_frame.paragraphs[0].add_run()
        r_lit.text = "a_{1} / x^2+"
        r_lit.font.size = Pt(10)

        shape_box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(95), Mm(15), Mm(60), Mm(25))
        shape_box.name = "Math Shape"
        add_pptx_rich_text(shape_box.text_frame, r"$x\mathrm{_1}y$", 10.0, [], font_family="Arial")

        draft_pptx = self.root / "mathrm_import.pptx"
        prs.save(str(draft_pptx))

        imported_dir = self.root / "mathrm_imported"
        imp = import_from_pptx(draft_pptx, imported_dir, journal="nature_double")
        imp_flow = load_flow_spec(Path(imp["flow_yaml"]))
        ov_by_id = {ov["id"]: ov for ov in imp_flow["overlays"]}
        self.assertEqual(
            _coalesce_rich_runs(parse_rich_runs(ov_by_id["math_box"]["text"]), normalize_scripts=True),
            [("x", "normal", True), ("_1", "normal", False), ("y", "normal", True)],
        )
        self.assertEqual(
            _coalesce_rich_runs(parse_rich_runs(ov_by_id["literal_box"]["text"]), normalize_scripts=True),
            [("a_{1} / x^2+", "normal", False)],
        )
        self.assertEqual(
            _coalesce_rich_runs(parse_rich_runs(ov_by_id["math_shape"]["text"]), normalize_scripts=True),
            [("x", "normal", True), ("_1", "normal", False), ("y", "normal", True)],
        )

        # (d) Edited sync_from_pptx on `$x\mathrm{_1}y$` -> `$x\mathrm{_1}y + 1$` and literal `a_{1}` / `x^2+`
        src = self.root / "sync_mathrm_edit"
        src.mkdir()
        self._make_png(src / "a.png", (600, 400), "#1D4ED8")
        flow_yaml = src / "flow.yaml"
        original_yaml = (
            "layout: free_canvas\n"
            "canvas: [183, 100]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: panel_a\n"
            "    unit: mm\n"
            "    x: 8.0\n"
            "    y: 12.0\n"
            "    w: 75.0\n"
            "    h: 50.0\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: a.png\n"
            "overlays:\n"
            "  - id: lbl_mathrm\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 16.0]\n"
            "    text: '$x\\mathrm{_1}y$'\n"
            "    font_size_pt: 9.0\n"
            "  - id: lbl_mathrm_inline\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 30.0]\n"
            "    text: '$x\\mathrm{_1}y$'\n"
            "    font_size_pt: 9.0\n"
            "  - id: lbl_plain\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 44.0]\n"
            "    text: 'Sample'\n"
            "    font_size_pt: 9.0\n"
            "  - id: lbl_us\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 58.0]\n"
            "    text: '$x$_$y$'\n"
            "    font_size_pt: 9.0\n"
            "  - id: lbl_set\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [130.0, 72.0]\n"
            "    text: '$x$ ∈ {$y$, $z$}'\n"
            "    font_size_pt: 9.0\n"
        )
        flow_yaml.write_text(original_yaml, encoding="utf-8")
        proj = src / "figure.project"
        build_res = build_flow(flow_yaml, proj, quality="preview")
        pptx_path = Path(build_res["pptx_path"])

        # Unedited sync -> 0 changes
        noop = sync_from_pptx(pptx_path, flow_yaml, backup=False)
        self.assertEqual(noop["changes"], [])
        self.assertEqual(flow_yaml.read_text(encoding="utf-8"), original_yaml)

        # User edits in PPTX:
        # 1) lbl_mathrm: add normal run " + 1" after italic "y"
        # 2) lbl_mathrm_inline: edit italic "y" run in place to "y + 1"
        # 3) lbl_plain: replace with literal "a_{1} / x^2+"
        prs2 = Presentation(str(pptx_path))
        shapes = {sh.name: sh for sh in prs2.slides[0].shapes}
        p_math = shapes["lbl_mathrm"].text_frame.paragraphs[0]
        r_add = p_math.add_run()
        r_add.text = " + 1"
        r_add.font.size = Pt(9)
        r_add.font.italic = False

        p_inline = shapes["lbl_mathrm_inline"].text_frame.paragraphs[0]
        p_inline.runs[-1].text = "y + 1"

        shapes["lbl_plain"].text_frame.paragraphs[0].runs[0].text = "a_{1} / x^2+"

        edited_pptx = src / "edited_mathrm.pptx"
        prs2.save(str(edited_pptx))

        sync_res = sync_from_pptx(edited_pptx, flow_yaml, backup=False)
        self.assertEqual(set(sync_res["updated_overlays"]), {"lbl_mathrm", "lbl_mathrm_inline", "lbl_plain"})

        reloaded = load_flow_spec(flow_yaml)
        ov_map = {ov["id"]: ov for ov in reloaded["overlays"]}
        expected_plus1 = [
            ("x", "normal", True),
            ("_1", "normal", False),
            ("y", "normal", True),
            (" + 1", "normal", False),
        ]
        self.assertEqual(
            _coalesce_rich_runs(parse_rich_runs(ov_map["lbl_mathrm"]["text"]), normalize_scripts=True),
            expected_plus1,
            f"lbl_mathrm corrupted: {ov_map['lbl_mathrm']['text']!r}",
        )
        self.assertEqual(
            _coalesce_rich_runs(parse_rich_runs(ov_map["lbl_mathrm_inline"]["text"]), normalize_scripts=True),
            expected_plus1,
            f"lbl_mathrm_inline corrupted: {ov_map['lbl_mathrm_inline']['text']!r}",
        )
        self.assertEqual(
            _coalesce_rich_runs(parse_rich_runs(ov_map["lbl_plain"]["text"]), normalize_scripts=True),
            [("a_{1} / x^2+", "normal", False)],
            f"lbl_plain corrupted: {ov_map['lbl_plain']['text']!r}",
        )
        self.assertEqual(ov_map["lbl_us"]["text"], "$x$_$y$")
        self.assertEqual(ov_map["lbl_set"]["text"], "$x$ ∈ {$y$, $z$}")

        # Rebuild from synced YAML and confirm second sync is a clean no-op
        rebuilt = build_flow(flow_yaml, src / "figure_rebuilt.project", quality="preview")
        resync = sync_from_pptx(Path(rebuilt["pptx_path"]), flow_yaml, backup=False)
        self.assertEqual(resync["changes"], [], f"Second sync drifted: {resync['changes']}")

    def test_figure_cjk_font_family_yahei_propagation_critique_auto_layout_preview(self):
        import copy
        from sci_fig.compositor.auto_layout import _inspect_violations, _safe_layer_rects, solve_canvas_overlays
        from sci_fig.compositor.open_canvas import _text_layout
        from sci_fig.flow_specs import flow_to_ir
        from sci_fig.preview_server import _fallback_autofix_overlays
        from sci_fig.validation.critique import _audit_layout_bounds, audit_figure_project

        # Confirm the Windows Microsoft YaHei vs SimSun wrap divergence exists on this host;
        # the fixture must sit cleanly inside 60 mm under YaHei ([4, 4], bottom <= 58 mm)
        # while default SimSun wraps [3, 3, 2] past 60 mm.
        probe_item = {
            "id": "cjk_yahei_bottom",
            "type": "text",
            "x_mm": 80.0,
            "y_mm": 52.0,
            "w_mm": 13.0,
            "align": "center",
            "text": "单原子催化中心点",
            "font_size_pt": 9.0,
            "bold": True,
        }
        w_yahei, bb_yahei, _ = _text_layout(probe_item, "Arial", cjk_font="Microsoft YaHei")
        self.assertEqual([len(ln) for ln in w_yahei.split("\n")], [4, 4])
        self.assertLessEqual(bb_yahei[3], 58.0)

        src = self.root / "cjk_yahei_propagation"
        src.mkdir()
        # 500x360 px at 35x25 mm == 363 PPI (>= 300 PPI)
        self._make_png(src / "panel.png", (500, 360), "#2563EB")
        flow_yaml = src / "flow.yaml"
        flow_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [120, 60]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "cjk_font_family: Microsoft YaHei\n"
            "steps:\n"
            "  - id: p1\n"
            "    unit: mm\n"
            "    x: 6.0\n"
            "    y: 6.0\n"
            "    w: 35.0\n"
            "    h: 25.0\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: panel.png\n"
            "overlays:\n"
            "  - id: cjk_yahei_bottom\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [80.0, 52.0]\n"
            "    w_mm: 13.0\n"
            "    align: center\n"
            "    text: 单原子催化中心点\n"
            "    font_size_pt: 9.0\n"
            "    bold: true\n",
            encoding="utf-8",
        )

        proj_dir = src / "figure.project"
        build_flow(flow_yaml, proj_dir, quality="preview")
        flow = load_flow_spec(flow_yaml)
        ir = flow_to_ir(flow, flow_yaml, data_dir=proj_dir)

        # 1. critique._audit_layout_bounds & critique.audit_figure_project: ZERO OVERLAY_TEXT_OUT_OF_CANVAS
        bound_issues = _audit_layout_bounds(ir)
        oob_bound = [i for i in bound_issues if i.get("code") == "OVERLAY_TEXT_OUT_OF_CANVAS"]
        self.assertEqual(oob_bound, [], f"False-positive _audit_layout_bounds: {oob_bound}")

        report = audit_figure_project(proj_dir, base_dir=proj_dir)
        oob_report = [i for i in report.get("issues", []) if i.get("code") == "OVERLAY_TEXT_OUT_OF_CANVAS"]
        self.assertEqual(oob_report, [], f"False-positive audit_figure_project: {oob_report}")
        self.assertEqual(report["overall_status"], "PASS", f"Unexpected audit issues: {report['issues']}")

        # 2. auto_layout: ZERO false overflow violation and ZERO false shift on autofix
        rects = _safe_layer_rects(ir, proj_dir)
        viol = _inspect_violations(ir, rects, ir["meta"]["font_family"], 6.0)
        self.assertEqual(viol["oob_ids"], set(), f"False-positive auto_layout OOB: {viol['messages']}")
        ir_copy = copy.deepcopy(ir)
        solve_rep = solve_canvas_overlays(ir_copy, proj_dir, autofix=True)
        self.assertEqual(solve_rep["moved"], [], f"auto_layout falsely moved overlay: {solve_rep['moved']}")
        self.assertEqual(solve_rep["remaining_violations"], [])
        self.assertAlmostEqual(ir_copy["layout"]["overlays"][0]["y_mm"], 52.0, places=2)

        # Also verify declarative auto_panel_labels propagates figure-level cjk_font_family cleanly
        from sci_fig.compositor.auto_layout import resolve_declarative_free_canvas

        decl_flow = {
            "layout": "free_canvas",
            "canvas": [120, 60],
            "font_family": "Arial",
            "cjk_font_family": "Microsoft YaHei",
            "auto_panel_labels": "a",
            "grid": {"cols": 1},
            "steps": [
                {
                    "id": "p1",
                    "panel_label": "单原子催化中心",
                    "asset": {"model": "image", "image_file": "panel.png"},
                }
            ],
        }
        resolved_flow, decl_meta = resolve_declarative_free_canvas(decl_flow, flow_yaml, data_dir=proj_dir)
        self.assertEqual(len(decl_meta["auto_panel_overlays"]), 1)
        self.assertEqual(resolved_flow["cjk_font_family"], "Microsoft YaHei")

        # 3. preview_server fallback autofix & live PreviewSession /api/meta + /api/autofix
        fb_updates, fb_moved, _ = _fallback_autofix_overlays(flow_yaml, ir, proj_dir)
        self.assertEqual(fb_moved, [], f"_fallback_autofix_overlays falsely moved overlay: {fb_moved}")
        self.assertEqual(fb_updates, {})

        with PreviewSession(flow_yaml, out_dir=proj_dir, port=0) as session:
            code, meta_body, _ = _http_request(session.url + "api/meta")
            self.assertEqual(code, 200)
            meta = json.loads(meta_body)
            ov_meta = next(ov for ov in meta["overlays"] if ov["id"] == "cjk_yahei_bottom")
            self.assertLessEqual(
                ov_meta["bounds"][3],
                58.0,
                f"preview_server reported SimSun-inflated bounds: {ov_meta['bounds']}",
            )
            self.assertEqual(meta["critique"]["overall_status"], "PASS")

            code, af_body, _ = _http_request(
                session.url + "api/autofix",
                method="POST",
                headers={"X-SciDrawing-Token": session.token},
                payload={},
            )
            self.assertEqual(code, 200)
            af_res = json.loads(af_body)
            self.assertTrue(af_res["ok"])
            self.assertEqual(af_res["moved"], [], f"preview_server autofix falsely moved overlay: {af_res['moved']}")
            ov_after = load_flow_spec(flow_yaml)["overlays"][0]
            self.assertAlmostEqual(ov_after["pos"][1], 52.0, places=2)

    def test_r3_blocker2_pptx_literal_underscore_preserves_word_wrap_and_bounds(self):
        """R3 BLOCKING #2: literal `_1` in prose must wrap per-word, not collapse 3 lines into 1."""
        from pptx import Presentation
        from pptx.util import Mm
        from sci_fig.compositor.chem_text import parse_rich_runs
        from sci_fig.compositor.open_canvas import _text_layout, mark_bounds
        from sci_fig.pptx_bridge import _coalesce_rich_runs, _extract_rich_text_with_runs

        prose = "Sample A_1 after thermal treatment"
        prs = Presentation()
        prs.slide_width = Mm(100)
        prs.slide_height = Mm(60)
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        tb = slide.shapes.add_textbox(Mm(10), Mm(10), Mm(20), Mm(20))
        tf = tb.text_frame
        tf.paragraphs[0].text = prose

        readback, *_ = _extract_rich_text_with_runs(tf)
        # 1. Exact literal run equivalence (no subscript mutation of `_1`)
        self.assertEqual(
            _coalesce_rich_runs(parse_rich_runs(readback), normalize_scripts=True),
            [(prose, "normal", False)],
            f"Readback mutated literal runs: {readback!r}",
        )
        # 2. Wrapping at 9pt, w_mm=20, x_mm=20 MUST remain multiline (3 lines) inside [10, 30]mm!
        item = {
            "id": "wrap_prose_a1",
            "type": "text",
            "x_mm": 20.0,
            "y_mm": 20.0,
            "w_mm": 20.0,
            "text": readback,
            "font_size_pt": 9.0,
            "align": "center",
            "color": "#0F172A",
        }
        wrapped, bb, _ = _text_layout(item, "Arial")
        lines = wrapped.split("\n")
        self.assertGreaterEqual(len(lines), 3, f"Readback {readback!r} collapsed wrapping to {lines!r}")
        x0, _y0, x1, _y1 = mark_bounds(item, "Arial")
        self.assertGreaterEqual(x0, 9.5, f"Wrapped bounds overflowed left: {(x0, x1)} for {readback!r}")
        self.assertLessEqual(x1, 30.5, f"Wrapped bounds overflowed right: {(x0, x1)} for {readback!r}")

        # R4 BLOCKING #2: Mixed italic `x` followed by normal ` Sample A_1 after thermal treatment`
        # MUST NOT swallow the prose into `$x\mathrm{ Sample A_1 ...}$` and destroy word wrapping!
        tb2 = slide.shapes.add_textbox(Mm(10), Mm(32), Mm(20), Mm(20))
        p2 = tb2.text_frame.paragraphs[0]
        r_it = p2.add_run()
        r_it.text = "x"
        r_it.font.italic = True
        r_norm = p2.add_run()
        r_norm.text = " Sample A_1 after thermal treatment"
        r_norm.font.italic = False

        readback2, *_ = _extract_rich_text_with_runs(tb2.text_frame)
        self.assertEqual(
            _coalesce_rich_runs(parse_rich_runs(readback2), normalize_scripts=True),
            [("x", "normal", True), (" Sample A_1 after thermal treatment", "normal", False)],
            f"Mixed-italic readback mutated runs: {readback2!r}",
        )
        item2 = {**item, "id": "wrap_mixed_italic_a1", "text": readback2}
        wrapped2, _, _ = _text_layout(item2, "Arial")
        self.assertGreaterEqual(len(wrapped2.split("\n")), 3, f"Mixed-italic readback {readback2!r} collapsed wrap: {wrapped2!r}")
        mx0, _my0, mx1, _my1 = mark_bounds(item2, "Arial")
        self.assertGreaterEqual(mx0, 9.5, f"Mixed-italic bounds overflowed left: {(mx0, mx1)} for {readback2!r}")
        self.assertLessEqual(mx1, 30.5, f"Mixed-italic bounds overflowed right: {(mx0, mx1)} for {readback2!r}")


if __name__ == "__main__":
    unittest.main()
