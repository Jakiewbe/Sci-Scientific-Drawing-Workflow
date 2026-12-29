"""Focused regression & Chrome visual proof tests for 2D vector primitives,
physics plots, external SVG sanitization, and PPTX rich-text extraction."""
from __future__ import annotations

import hashlib
import math
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Mm, Pt

from sci_fig.asset_specs import asset_to_ir
from sci_fig.backends.capabilities import find_chrome_bin
from sci_fig.backends.external_svg import (
    ExternalSvgInspection,
    SvgText,
    inspect_and_sanitize_external_svg,
    place_external_svg,
)
from sci_fig.backends.physics_plots import (
    render_pptx_band_alignment,
    render_pptx_energy_profile,
    render_svg_band_alignment,
    render_svg_energy_profile,
)
from sci_fig.backends.render_vector2d import (
    _editorial_geometry,
    _molecule_shapes,
    render_pptx_vector2d,
    render_svg_vector2d,
)
from sci_fig.compositor.chem_text import add_pptx_rich_text, parse_rich_runs
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.layout_guard import boxes_overlap, estimate_text_bbox_mm
from sci_fig.export.publication import _run_chrome_raster
from sci_fig.pptx_bridge import _extract_rich_text
from sci_fig.validation.critique import audit_figure_project
from test_illustrator_svg11_compat import assert_illustrator_svg11_clean

NS = {"s": "http://www.w3.org/2000/svg"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class TestVec2dPrimitivesTypography(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="vec2d_typo_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _compile_scene(self, items: list[dict], canvas: tuple[float, float] = (140.0, 90.0)) -> tuple[ET.Element, Presentation, Path]:
        spec = self.root / "scene.yaml"
        ir = asset_to_ir({"model": "schematic_scene", "style": "flat", "items": items}, spec)
        ir["meta"]["canvas_mm"] = {"width": canvas[0], "height": canvas[1]}
        ir["layout"]["nodes"][0].update(x_mm=4.0, y_mm=4.0, w_mm=canvas[0] - 8.0, h_mm=canvas[1] - 8.0)
        ir["layout"]["nodes"][0].setdefault("style", {})["label_position"] = "none"
        out = self.root / f"out_{abs(hash(str(items))) % 100000}"
        res = compile_figure_v1(ir, out, backend_tag="vector2d")
        svg_text = Path(res["svg_path"]).read_text(encoding="utf-8")
        svg_root = assert_illustrator_svg11_clean(svg_text)
        prs = Presentation(res["pptx_path"])
        return svg_root, prs, out

    def test_callout_pill_and_ion_badge_baseline_and_pptx_parity(self):
        items = [
            {"kind": "callout_pill", "x": 0.04, "y": 0.08, "w": 0.24, "h": 0.08, "label": "SO_{4}^{2-}", "color": "#0F766E"},
            {"kind": "callout_pill", "x": 0.34, "y": 0.08, "w": 0.28, "h": 0.08, "label": "Fe^{3+}/H_{2}O", "color": "#B45309"},
            {"kind": "ion_badge", "x": 0.08, "y": 0.35, "w": 0.14, "h": 0.18, "label": "Li^{+}", "color": "#2563EB"},
            {"kind": "ion_badge", "x": 0.36, "y": 0.35, "w": 0.14, "h": 0.16, "label": "SO_{4}^{2-}", "color": "#7C3AED"},
        ]
        svg_root, prs, out = self._compile_scene(items)
        audit = audit_figure_project(out, journal_preset="nature_double")
        self.assertEqual(audit["summary"]["errors"], 0, audit["issues"])

        # Check every callout_pill / ion_badge text sits strictly centered below container center
        # (not stuck at iy + ih/2 where superscripts crash into top stroke).
        vec_g = svg_root.find(".//s:g[@data-kind='schematic_scene']", NS)
        self.assertIsNotNone(vec_g)
        texts = list(vec_g.findall(".//s:text", NS))
        rects = list(vec_g.findall(".//s:rect", NS))
        circles = list(vec_g.findall(".//s:circle", NS))
        self.assertGreaterEqual(len(texts), 4)
        self.assertGreaterEqual(len(circles), 1)  # Li+ stays circular

        # Match each text to its enclosing container (rect or circle)
        containers = []
        for r in rects:
            rx, ry, rw, rh = map(float, (r.get("x"), r.get("y"), r.get("width"), r.get("height")))
            containers.append((rx, ry, rx + rw, ry + rh))
        for c in circles:
            cx, cy, cr = map(float, (c.get("cx"), c.get("cy"), c.get("r")))
            containers.append((cx - cr, cy - cr, cx + cr, cy + cr))

        for t in texts:
            tx, ty = float(t.get("x")), float(t.get("y"))
            fs_mm = float(t.get("font-size"))
            fpt = fs_mm / 0.3528
            self.assertGreaterEqual(fpt, 5.99, f"Font below 6pt floor on {''.join(t.itertext())!r}")
            box = next(
                (b for b in containers if b[0] <= tx <= b[2] and b[1] <= ty <= b[3]),
                None,
            )
            self.assertIsNotNone(box, f"No container enclosing text {''.join(t.itertext())!r}")
            cy = (box[1] + box[3]) * 0.5
            # Baseline must be pushed downward from container center for optical centering
            self.assertGreater(ty, cy + fs_mm * 0.22)
            # Superscript top (~0.88*fs above baseline) must stay inside top stroke
            self.assertGreater(ty - fs_mm * 0.88, box[1] + 0.35)
            # Subscript bottom (~0.35*fs below baseline) must stay inside bottom stroke
            self.assertLess(ty + fs_mm * 0.35, box[3] - 0.35)

        # PPTX parity: shapes and vertically centered textboxes match
        pptx_labels = [sh for sh in prs.slides[0].shapes if sh.name.startswith("schematic_label_")]
        self.assertEqual(len(pptx_labels), 4)
        for tb in pptx_labels:
            self.assertEqual(tb.text_frame.vertical_anchor, MSO_ANCHOR.MIDDLE)

    def test_text_callout_multiline_vertical_centering(self):
        items = [
            {
                "kind": "text_callout", "x": 0.08, "y": 0.10, "w": 0.40, "h": 0.24,
                "text": "H_{2}O + CO_{2}\n+ H^{+} + e^{-}",
                "font_pt": 7.0, "color": "#1E293B", "bg_color": "#F8FAFC", "border_color": "#334155",
            },
            {
                "kind": "text_callout", "x": 0.54, "y": 0.10, "w": 0.38, "h": 0.28,
                "text": "Line 1\nLine 2\nLine 3",
                "font_pt": 6.8, "color": "#0F172A", "bg_color": "#EFF6FF", "border_color": "#2563EB",
            },
        ]
        svg_root, prs, _ = self._compile_scene(items)
        vec_g = svg_root.find(".//s:g[@data-kind='schematic_scene']", NS)
        rects = vec_g.findall(".//s:rect", NS)
        texts = vec_g.findall(".//s:text", NS)
        self.assertEqual(len(rects), 2)
        self.assertEqual(len(texts), 2)

        for rect, txt in zip(rects, texts):
            ry, rh = float(rect.get("y")), float(rect.get("height"))
            y0 = float(txt.get("y"))
            fs = float(txt.get("font-size"))
            line_ys = [y0] + [float(sp.get("y")) for sp in txt if sp.get("y") is not None]
            # Line 0 must be well above the old buggy iy + ih * 0.62 baseline
            self.assertLess(y0, ry + rh * 0.50)
            # First line top (including superscripts) & last line bottom (including subscripts) inside box
            self.assertGreater(line_ys[0] - fs * 0.86, ry + 0.3)
            self.assertLess(line_ys[-1] + fs * 0.35, ry + rh - 0.3)
            # Centered block midpoint near rect vertical midpoint
            mid_ink = ((line_ys[0] - fs * 0.72) + (line_ys[-1] + fs * 0.28)) * 0.5
            self.assertAlmostEqual(mid_ink, ry + rh * 0.5, delta=1.2)

        # Verify line spacing lifted >= 1.30 on script-bearing multiline callout
        first_txt = texts[0]
        first_ys = [float(first_txt.get("y"))] + [float(sp.get("y")) for sp in first_txt if sp.get("y") is not None]
        self.assertEqual(len(first_ys), 2)
        self.assertGreaterEqual(first_ys[1] - first_ys[0], 7.0 * 0.3528 * 1.30)

        callouts = [sh for sh in prs.slides[0].shapes if sh.name.endswith("_text_callout")]
        self.assertEqual(len(callouts), 2)
        self.assertTrue(all(sh.text_frame.vertical_anchor == MSO_ANCHOR.MIDDLE for sh in callouts))

    def test_soft_cluster_pipeline_module_and_titled_frame_clearance(self):
        # 1. soft_cluster bottom clearance >= 1.8 mm
        _, sc_texts, _ = _editorial_geometry(
            {"kind": "soft_cluster", "color": "#E6F4FB", "label": "Catalyst", "sublabel": "CO_{2}RR (g_{p})"},
            (10.0, 10.0, 34.0, 32.0),
        )
        sub_y = next(ty for _, ty, txt, *_ in sc_texts if "CO_{2}" in txt)
        self.assertGreaterEqual((10.0 + 32.0) - sub_y, 1.8)

        # 2. pipeline_module badge & container two-line vertical separation with sub/super scripts
        for style in ("badge", "container", "node"):
            _, pm_texts, _ = _editorial_geometry(
                {
                    "kind": "pipeline_module", "kind_style": style, "color": "#DBEAFE",
                    "title": "Fe–N_{4} Encoder", "subtitle": "10^{3} e^{-}/site",
                },
                (10.0, 10.0, 42.0, 12.0 if style != "container" else 26.0),
            )
            self.assertEqual(len(pm_texts), 2, style)
            title_y, sub_y = pm_texts[0][1], pm_texts[1][1]
            self.assertGreaterEqual(sub_y - title_y, 3.6, f"{style}: title/subtitle too close")

        # 3. titled_frame white title_mask cleanly covers superscripts and subscripts
        tf_parts, tf_texts, _ = _editorial_geometry(
            {"kind": "titled_frame", "color": "#3B82F6", "title": "Fe^{3+} / H_{2}O Zone"},
            (10.0, 10.0, 60.0, 40.0),
        )
        mask = next(p for p in tf_parts if p.name == "title_mask")
        mask_ys = [pt[1] for pt in mask.geometry]
        mask_top, mask_bot = min(mask_ys), max(mask_ys)
        title_y = tf_texts[0][1]
        fs = 7.0 * 0.3528
        self.assertGreaterEqual(mask_bot - mask_top, 4.0)
        self.assertGreater(title_y - fs * 0.86, mask_top)
        self.assertLess(title_y + fs * 0.36, mask_bot)

    def test_molecule_charged_atoms_mask_and_ball_stick_border_clearance(self):
        # 1. [C-]#[O+] in ball_stick (editorial_2d/05 geometry) expands stroked circle cleanly
        _, co_atoms = _molecule_shapes({"smiles": "[C-]#[O+]", "display": "ball_stick"}, {}, 0.0, 0.0, 21.5, 13.1)
        self.assertEqual(len(co_atoms), 2)
        for sym, label, px, py, pad, font, ink, fill, stroke, rx_pad, ry_pad in co_atoms:
            self.assertIsNotNone(stroke)
            self.assertGreaterEqual(pad, 2.0, f"{label} circle pad too small ({pad:.2f} mm) -> border slices charge")
            self.assertGreaterEqual(font, 6.0)

        # 2. Carbonate [O-]C(=O)[O-], Nitrate [O-][N+](=O)[O-], Methane CH4 in skeletal emit charge masks
        items = [
            {"kind": "molecule_inline", "x": 0.04, "y": 0.10, "w": 0.24, "h": 0.22, "smiles": "[C-]#[O+]", "display": "ball_stick"},
            {"kind": "molecule_inline", "x": 0.34, "y": 0.10, "w": 0.28, "h": 0.22, "smiles": "[O-]C(=O)[O-]", "display": "skeletal"},
            {"kind": "molecule_inline", "x": 0.66, "y": 0.10, "w": 0.28, "h": 0.22, "smiles": "[O-][N+](=O)[O-]", "display": "skeletal"},
            {"kind": "molecule_inline", "x": 0.34, "y": 0.50, "w": 0.22, "h": 0.22, "smiles": "C", "display": "skeletal"},
        ]
        svg_root, prs, _ = self._compile_scene(items)
        masks = svg_root.findall(".//s:rect[@data-charge-mask='true']", NS)
        # At least: 2x O- in carbonate + 2x O- & 1x N+ in nitrate + CH4 = 6 charge/multi-char masks
        self.assertGreaterEqual(len(masks), 6)
        for m in masks:
            self.assertEqual(m.get("stroke"), "none")
            self.assertGreater(float(m.get("width")), 2.6)
        # Neutral circles still carry data-element so existing contracts hold
        circles = svg_root.findall(".//s:circle[@data-element]", NS)
        self.assertGreaterEqual(len(circles), 10)
        # PPTX shapes present with expanded oval pads
        pptx_names = [sh.name for sh in prs.slides[0].shapes]
        self.assertTrue(any("mol_O_pad" in n for n in pptx_names))


class TestPhysicsPlotsTypography(unittest.TestCase):
    def test_band_alignment_badges_clear_bars_and_arrow_clears_ef_label(self):
        parent = ET.Element("g")
        render_svg_band_alignment(parent, {"show_transport": True}, {}, 0.0, 0.0, 83.5, 46.5)

        circles = list(parent.iter("circle"))
        self.assertEqual(len(circles), 2)
        radii = [float(c.get("r")) for c in circles]
        self.assertTrue(all(r >= 1.85 for r in radii), radii)

        texts = list(parent.iter("text"))
        txt_map = {"".join(t.itertext()).strip(): t for t in texts}
        # True Greek nu U+03BD
        self.assertIn("h\u03bd", txt_map)
        # Carrier badges at 6.0 pt and vertically centered
        e_txt = next(t for t in texts if "".join(t.itertext()).strip() in ("e−", "e-"))
        h_txt = next(t for t in texts if "".join(t.itertext()).strip() == "h+")
        for c, t in ((circles[0], e_txt), (circles[1], h_txt)):
            fpt = float(t.get("font-size")) / 0.3528
            self.assertAlmostEqual(fpt, 6.0, places=1)
            cy = float(c.get("cy"))
            ty = float(t.get("y"))
            self.assertGreater(ty, cy + 0.65)
            self.assertLess(ty, cy + 1.05)

        # h+ badge clears the -5.5 VB horizontal bar line (top of circle >= vb_y)
        vb_lines = [
            float(ln.get("y1")) for ln in parent.iter("line")
            if ln.get("stroke") == "#B8381E" and abs(float(ln.get("y1")) - float(ln.get("y2"))) < 1e-3
        ]
        vb_y = max(vb_lines)
        h_cy, h_r = float(circles[1].get("cy")), float(circles[1].get("r"))
        self.assertGreaterEqual(h_cy - h_r, vb_y - 0.05)

        # Electron transfer arrowhead tip clears the -4.7 ITO label bounding box
        ito_txt = txt_map["−4.7"]
        ito_bb = estimate_text_bbox_mm(float(ito_txt.get("x")), float(ito_txt.get("y")), "−4.7", 5.8)
        e_head = next(
            el for el in parent.iter("polygon")
            if el.get("fill") == "#1E4D6B" and el.get("data-arrowhead") == "end"
        )
        tip_x, tip_y = map(float, e_head.get("points").split()[0].split(","))
        tip_bb = (tip_x - 0.3, tip_y - 0.5, tip_x + 1.5, tip_y + 0.5)
        self.assertFalse(boxes_overlap(ito_bb, tip_bb, pad=0.2), (ito_bb, tip_bb))

        # PPTX parity for badge size & 6.0pt font
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        render_pptx_band_alignment(slide, {"show_transport": True}, {}, 0.0, 0.0, 83.5, 46.5)
        carrier_shapes = [
            sh for sh in slide.shapes
            if getattr(sh, "has_text_frame", False) and sh.text.strip() in ("e−", "e-", "h+")
        ]
        self.assertEqual(len(carrier_shapes), 2)
        for sh in carrier_shapes:
            self.assertGreaterEqual(sh.width / 36000.0, 3.70)
            self.assertEqual(sh.text_frame.vertical_anchor, MSO_ANCHOR.MIDDLE)
            self.assertAlmostEqual(sh.text_frame.paragraphs[0].runs[0].font.size.pt, 6.0, places=1)

    def test_energy_profile_x_label_bottom_margin_clears_subscripts(self):
        parent = ET.Element("g")
        y0, h = 10.0, 58.0
        render_svg_energy_profile(
            parent,
            {"x_label": "CO_{2}RR (g_{p})"},
            {},
            0.0, y0, 85.0, h,
        )
        x_lbl = next(t for t in parent.iter("text") if "CO2RR" in "".join(t.itertext()))
        clearance = (y0 + h) - float(x_lbl.get("y"))
        self.assertGreaterEqual(clearance, 2.2)

        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        render_pptx_energy_profile(slide, {"x_label": "CO_{2}RR (g_{p})"}, {}, 0.0, y0, 85.0, h)
        self.assertTrue(any(sh.has_text_frame and "CO2RR" in sh.text for sh in slide.shapes))


class TestExternalSvgNormalizationAndInspection(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="extsvg_typo_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _inspect(self, svg_xml: str) -> ExternalSvgInspection:
        p = self.root / "sample.svg"
        p.write_text(svg_xml, encoding="utf-8")
        return inspect_and_sanitize_external_svg(p, "test_ns")

    def test_baseline_shift_normalized_to_svg11_dy_with_exact_reset(self):
        xml = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 80">'
            '<style>.sup { baseline-shift: super; font-size: 7px; }</style>'
            '<text x="15" y="25" font-family="Arial" font-size="10">'
            'H<tspan font-size="7" baseline-shift="sub">2</tspan>O + '
            'SO<tspan font-size="7" baseline-shift="sub">4</tspan>'
            '<tspan class="sup">2−</tspan> ions'
            '</text>'
            '<text x="15" y="50" font-family="Arial" font-size="10">'
            'k<tspan font-size="7" baseline-shift="sub">B</tspan> <tspan font-style="italic">T</tspan>'
            '</text>'
            '</svg>'
        )
        insp = self._inspect(xml)
        serialized = ET.tostring(insp.root, encoding="unicode")
        # Must contain zero baseline-shift anywhere and pass strict Illustrator SVG 1.1 checks
        self.assertNotIn("baseline-shift", serialized)
        assert_illustrator_svg11_clean(serialized)

        # Verify no whitespace-only tspan carries dy
        for sp in insp.root.iter("tspan"):
            if sp.get("dy") is not None:
                self.assertTrue((sp.text or "").strip(), f"Whitespace-only dy tspan: {ET.tostring(sp, encoding='unicode')}")

        # Verify is_script tagging: script tspans True, base/reset spans False
        by_content = {t.content: t for t in insp.texts}
        self.assertTrue(by_content["2"].is_script)
        self.assertTrue(by_content["4"].is_script)
        self.assertTrue(by_content["2−"].is_script)
        self.assertTrue(by_content["B"].is_script)
        self.assertFalse(by_content["H"].is_script)
        self.assertFalse(by_content["O + SO"].is_script)
        self.assertFalse(by_content["ions"].is_script)
        self.assertFalse(by_content["T"].is_script)
        # Default backwards compatibility
        self.assertFalse(SvgText("A", "Arial", 8.0, ()).is_script)

    def test_dy_smaller_than_85_percent_marked_as_script(self):
        xml = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">'
            '<text x="20" y="30" font-family="Arial" font-size="10">'
            'CO<tspan font-size="7.2" dy="2.5">2</tspan><tspan dy="-2.5">RR</tspan>'
            '</text>'
            '</svg>'
        )
        insp = self._inspect(xml)
        by_content = {t.content: t for t in insp.texts}
        self.assertTrue(by_content["2"].is_script)
        self.assertFalse(by_content["RR"].is_script)
        self.assertFalse(by_content["CO"].is_script)

    def test_edge_text_warnings_flags_viewbox_boundary_clipping_risk(self):
        safe_xml = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 80">'
            '<text x="50" y="40" font-family="Arial" font-size="10">Safe interior</text>'
            '</svg>'
        )
        safe = self._inspect(safe_xml)
        self.assertEqual(safe.edge_text_warnings, [])
        self.assertEqual(safe.clipped_text_risks, [])

        risky_xml = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 80">'
            '<text x="50" y="78" font-family="Arial" font-size="10">CO<tspan baseline-shift="sub" font-size="7">2</tspan></text>'
            '<g transform="translate(2, 3)"><text x="0" y="0" font-family="Arial" font-size="10">TopLeft</text></g>'
            '</svg>'
        )
        risky = self._inspect(risky_xml)
        self.assertEqual(len(risky.edge_text_warnings), 2)
        self.assertEqual(risky.clipped_text_risks, risky.edge_text_warnings)
        edges_by_text = {w["content"]: set(w["edges"]) for w in risky.edge_text_warnings}
        self.assertIn("bottom", edges_by_text["CO2"])
        self.assertTrue({"left", "top"}.issubset(edges_by_text["TopLeft"]))


class TestPptxBridgeRichTextExtraction(unittest.TestCase):
    def _roundtrip_rich(self, markup: str, font_pt: float = 9.0) -> str:
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        tb = slide.shapes.add_textbox(Mm(10), Mm(10), Mm(60), Mm(12))
        add_pptx_rich_text(tb.text_frame, markup, font_pt, [], font_family="Arial")
        extracted, sz, _, _, _ = _extract_rich_text(tb.text_frame)
        self.assertAlmostEqual(sz, font_pt, places=1)
        return extracted

    def test_extract_rich_text_preserves_italic_math_variables_and_roundtrips(self):
        for src, expected_literal in (
            ("$E_F$", "$E_F$"),
            ("$k_B T$", "$k_B T$"),
            ("$E_F = k_B T$", "$E_F = k_B T$"),
            ("Energy $E_g$ = 1.72 eV", "Energy $E_g$ = 1.72 eV"),
            ("Fe_{3}O_{4} CO_{2} Li^{+} $x$", "Fe_{3}O_{4} CO_{2} Li^{+} $x$"),
        ):
            with self.subTest(src=src):
                extracted = self._roundtrip_rich(src)
                self.assertEqual(extracted, expected_literal)
                self.assertEqual(parse_rich_runs(extracted), parse_rich_runs(src))

        # Multi-letter italic prose is NOT erroneously wrapped in $...$
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        tb = slide.shapes.add_textbox(Mm(10), Mm(10), Mm(60), Mm(12))
        r = tb.text_frame.paragraphs[0].add_run()
        r.text = "in situ XRD"
        r.font.italic = True
        r.font.size = Pt(9.0)
        extracted, _, _, _, _ = _extract_rich_text(tb.text_frame)
        self.assertEqual(extracted, "in situ XRD")

        # Adjacent single-letter italic runs remain italic after parse_rich_runs
        tb2 = slide.shapes.add_textbox(Mm(10), Mm(30), Mm(40), Mm(12))
        p2 = tb2.text_frame.paragraphs[0]
        for ch in ("x", "y"):
            run = p2.add_run()
            run.text = ch
            run.font.italic = True
            run.font.size = Pt(9.0)
        ext2, _, _, _, _ = _extract_rich_text(tb2.text_frame)
        self.assertEqual(parse_rich_runs(ext2), [("x", "normal", True), ("y", "normal", True)])

    def test_extract_rich_text_uses_median_non_script_font_size(self):
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])

        # Leading superscript 5.5pt followed by 9.0pt body text -> must pick 9.0pt, NOT 5.5pt!
        tb = slide.shapes.add_textbox(Mm(10), Mm(10), Mm(50), Mm(12))
        p = tb.text_frame.paragraphs[0]
        r_sup = p.add_run()
        r_sup.text = "13"
        r_sup.font.size = Pt(5.5)
        r_sup._r.get_or_add_rPr().set("baseline", "30000")
        r_body = p.add_run()
        r_body.text = "C NMR"
        r_body.font.size = Pt(9.0)
        txt, sz, _, _, _ = _extract_rich_text(tb.text_frame)
        self.assertEqual(txt, "^{13}C NMR")
        self.assertAlmostEqual(sz, 9.0, places=2)

        # Fallback to font_sizes[0] when ALL runs are scripts
        tb_all_script = slide.shapes.add_textbox(Mm(10), Mm(25), Mm(30), Mm(10))
        r_only = tb_all_script.text_frame.paragraphs[0].add_run()
        r_only.text = "2+"
        r_only.font.size = Pt(7.5)
        r_only._r.get_or_add_rPr().set("baseline", "30000")
        _, sz_fallback, _, _, _ = _extract_rich_text(tb_all_script.text_frame)
        self.assertAlmostEqual(sz_fallback, 7.5, places=2)


class TestHeadlessChromeVisualProbe(unittest.TestCase):
    def test_chrome_renders_composite_typography_probe_cleanly(self):
        chrome = find_chrome_bin()
        if chrome is None:
            self.skipTest("Headless Chrome/Edge unavailable")

        with tempfile.TemporaryDirectory(prefix="vec2d_chrome_probe_") as td:
            root_dir = Path(td)
            ext_svg_file = root_dir / "ext_plot.svg"
            ext_svg_file.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 72">'
                '<rect x="2" y="2" width="116" height="68" rx="4" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1"/>'
                '<path d="M16 54 L42 26 L70 38 L104 16" fill="none" stroke="#0369A1" stroke-width="2"/>'
                '<text x="60" y="13" font-family="Arial" font-size="8" font-weight="bold" text-anchor="middle" fill="#0F172A">'
                'External SVG: Fe<tspan font-size="5.8" baseline-shift="super">3+</tspan> / '
                'H<tspan font-size="5.8" baseline-shift="sub">2</tspan>O'
                '</text>'
                '<text x="60" y="64" font-family="Arial" font-size="7.5" text-anchor="middle" fill="#334155">'
                'k<tspan font-size="5.5" baseline-shift="sub">B</tspan> <tspan font-style="italic">T</tspan> (eV)'
                '</text>'
                '</svg>',
                encoding="utf-8",
            )
            insp = inspect_and_sanitize_external_svg(ext_svg_file, "probe")
            self.assertEqual(insp.edge_text_warnings, [])

            w_mm, h_mm = 183.0, 118.0
            svg = ET.Element("svg", {
                "xmlns": "http://www.w3.org/2000/svg",
                "xmlns:xlink": "http://www.w3.org/1999/xlink",
                "width": f"{w_mm}mm",
                "height": f"{h_mm}mm",
                "viewBox": f"0 0 {w_mm} {h_mm}",
            })
            ET.SubElement(svg, "rect", {"x": "0", "y": "0", "width": str(w_mm), "height": str(h_mm), "fill": "#FFFFFF"})

            # Panel 1: pills, badges, multiline text_callout, charged molecules
            scene_node = {
                "object_id": "probe_scene",
                "generator": "schematic_scene",
                "params": {
                    "items": [
                        {"kind": "callout_pill", "x": 0.02, "y": 0.04, "w": 0.22, "h": 0.10, "label": "SO_{4}^{2-}", "color": "#0F766E"},
                        {"kind": "callout_pill", "x": 0.27, "y": 0.04, "w": 0.28, "h": 0.10, "label": "Fe^{3+}/H_{2}O", "color": "#B45309"},
                        {"kind": "ion_badge", "x": 0.59, "y": 0.02, "w": 0.14, "h": 0.16, "label": "Li^{+}", "color": "#2563EB"},
                        {"kind": "ion_badge", "x": 0.77, "y": 0.02, "w": 0.20, "h": 0.16, "label": "SO_{4}^{2-}", "color": "#7C3AED"},
                        {"kind": "text_callout", "x": 0.02, "y": 0.22, "w": 0.44, "h": 0.22, "text": "H_{2}O + CO_{2}\n+ H^{+} + e^{-}", "font_pt": 7.0, "color": "#1E293B", "bg_color": "#F8FAFC", "border_color": "#334155"},
                        {"kind": "molecule_inline", "x": 0.49, "y": 0.20, "w": 0.23, "h": 0.24, "smiles": "[C-]#[O+]", "display": "ball_stick"},
                        {"kind": "molecule_inline", "x": 0.74, "y": 0.20, "w": 0.24, "h": 0.24, "smiles": "[O-]C(=O)[O-]", "display": "skeletal"},
                        {"kind": "titled_frame", "x": 0.02, "y": 0.49, "w": 0.44, "h": 0.47, "title": "Fe^{3+} / CO_{2} Module", "color": "#0369A1"},
                        {"kind": "pipeline_module", "x": 0.06, "y": 0.62, "w": 0.36, "h": 0.28, "kind_style": "badge", "color": "#DBEAFE", "title": "Fe–N_{4} Site", "subtitle": "10^{3} e^{-}"},
                        {"kind": "soft_cluster", "x": 0.50, "y": 0.48, "w": 0.46, "h": 0.48, "color": "#E6F4FB", "label": "Cluster", "sublabel": "CO_{2}RR (g_{p})"},
                    ],
                },
            }
            svg.append(
                render_svg_vector2d(
                    {"group_id": "g_probe", "member_object_ids": ["probe_scene"], "camera": {}},
                    {"probe_scene": scene_node},
                    {},
                    4.0, 4.0, 90.0, 56.0,
                )
            )
            # Panel 2: sanitized external SVG with normalized baseline-shift
            place_external_svg(insp, {"preserve_aspect": True}, (98.0, 6.0, 80.0, 50.0))
            svg.append(insp.root)

            # Panel 3: band_alignment
            g_ba = ET.SubElement(svg, "g", {"id": "probe_band_alignment"})
            render_svg_band_alignment(g_ba, {"show_transport": True}, {}, 4.0, 64.0, 86.0, 50.0)

            # Panel 4: energy_profile with subscripted x_label
            g_ep = ET.SubElement(svg, "g", {"id": "probe_energy_profile"})
            render_svg_energy_profile(g_ep, {"x_label": "CO_{2}RR (g_{p})"}, {}, 94.0, 64.0, 85.0, 50.0)

            svg_text = ET.tostring(svg, encoding="unicode")
            assert_illustrator_svg11_clean(svg_text)

            im = _run_chrome_raster(chrome, svg_text, w_mm, h_mm, dpi=200)
            self.assertGreater(im.width, 1000)
            self.assertGreater(im.height, 600)


if __name__ == "__main__":
    unittest.main(verbosity=2)
