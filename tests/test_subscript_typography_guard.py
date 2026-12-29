"""Regression guards for scientific rich-text scripts, CJK metrics, PPTX spacing, and box fit."""
from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from pptx import Presentation
from pptx.util import Mm

from sci_fig.backends.capabilities import find_chrome_bin
from sci_fig.compositor.chem_text import (
    add_pptx_rich_text,
    append_svg_rich_text,
    effective_line_spacing,
    parse_chem_runs,
    parse_rich_runs,
    strip_rich_markup,
)
from sci_fig.compositor.chrome import resolve_node_chrome
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.layout_guard import (
    _font_path,
    estimate_text_bbox_mm,
    measure_rich_text_metrics_mm,
    measure_text_width_mm,
)
from sci_fig.export.chrome_session import get_preview_chrome, shutdown_preview_chrome
try:
    from tests.test_illustrator_svg11_compat import assert_illustrator_svg11_clean
except ImportError:
    from test_illustrator_svg11_compat import assert_illustrator_svg11_clean


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def build_chrome_verification_ir() -> dict:
    """Build a free_canvas IR exercising pad_mm=0 tight boxes, default boxes, CJK, scripts, and legends."""
    box_cases = [
        ("box_co2_h2o", 12.0, 14.0, "CO_{2} + H_{2}O", "left", 9.0, 0.0, False),
        ("box_multiline", 12.0, 31.0, "H_{2}O\n+ H^{+} + e^{-}", "left", 9.0, 0.0, False),
        ("box_kbt", 76.0, 14.0, "$k_B T$", "center", 9.0, 0.0, False),
        ("box_cjk_mix", 118.0, 14.0, "单原子 Fe–N_{4}/C 电催化", "center", 9.0, 0.0, False),
        ("box_fe_gp", 118.0, 31.0, "Fe^{3+} / Fe^{2+} (g_{p})", "center", 9.0, 0.0, False),
        ("box_unicode", 76.0, 31.0, "SO₄²⁻ + 2e⁻ (kₐ)", "center", 9.0, 0.0, False),
        ("box_cjk_bold", 118.0, 48.0, "单原子 Fe–N_{4}/C 电催化", "center", 9.0, 0.0, True),
        ("box_padded", 12.0, 48.0, "Fe^{3+} / Fe^{2+} (g_{p})\nCO_{2} + 2H^{+} + 2e^{-}", "left", 8.5, 1.2, False),
    ]
    overlays = [
        {
            "id": "hdr_title",
            "type": "text",
            "x_mm": 91.5,
            "y_mm": 5.0,
            "z_index": 20,
            "text": "Typography & Box-Fit Guard (pad_mm=0 tight borders + CJK + scripts)",
            "align": "center",
            "font_size_pt": 9.0,
            "bold": True,
            "color": "#0F172A",
        }
    ]
    for oid, x_mm, y_mm, txt, align, pt, pad_mm, bold in box_cases:
        overlays.append(
            {
                "id": oid,
                "type": "text",
                "x_mm": x_mm,
                "y_mm": y_mm,
                "z_index": 20,
                "text": txt,
                "align": align,
                "font_size_pt": pt,
                "bold": bold,
                "color": "#0F172A",
                "bg_color": "#FFFFFF",
                "border_color": "#2563EB",
                "border_width_pt": 0.6,
                "pad_mm": pad_mm,
            }
        )
    overlays.append(
        {
            "id": "cjk_legend",
            "type": "legend",
            "x_mm": 48.0,
            "y_mm": 68.0,
            "z_index": 20,
            "direction": "horizontal",
            "font_size_pt": 8.0,
            "bg_color": "#F8FAFC",
            "border_color": "#94A3B8",
            "border_width_pt": 0.5,
            "corner_radius_mm": 1.0,
            "entries": [
                {"kind": "circle", "label": "单原子 Fe–N_{4}", "color": "#0E7C7B", "fill": "#0E7C7B"},
                {"kind": "swatch", "label": "CO_{2} 还原", "color": "#2563EB", "fill": "#2563EB"},
                {"kind": "arrow", "label": "2e^{-} 转移", "color": "#B45309"},
            ],
        }
    )
    return {
        "ir_version": "1.1.0",
        "meta": {
            "figure_id": "subscript_typography_guard",
            "title": "Subscript Typography Guard",
            "target_venue": "nature_double",
            "style_profile": "advanced_materials",
            "font_family": "Arial",
            "cjk_font_family": "SimSun",
            "canvas_mm": {"width": 183.0, "height": 84.0},
            "dpi": 300,
        },
        "scientific_entities": [
            {"id": "e_f", "name": "CO_{2}RR", "formula": "CO_{2} + 2H^{+} + 2e^{-}", "kind": "process", "evidence_type": "schematic"}
        ],
        "scientific_relations": [],
        "evidence": [{"id": "ev_1", "tier": "schematic", "source": "Typography regression guard"}],
        "visual_direction": {
            "narrative_flow": "left_to_right",
            "modality": "vector_2d",
            "abstraction_level": "detail",
            "color_semantics": {"accent": "#2563EB"},
        },
        "geometry_nodes": [
            {
                "object_id": "mol_probe",
                "entity_id": "e_f",
                "generator": "molecule_2d",
                "evidence_type": "schematic",
                "params": {"smiles": "O=C=O", "display": "skeletal"},
            }
        ],
        "scene_groups": [
            {
                "group_id": "g_probe",
                "render_granularity": "scene_group",
                "member_object_ids": ["mol_probe"],
                "camera": {"eye": [0, -1, 0], "target": [0, 0, 0], "fov_deg": 35, "resolution": [320, 320]},
            }
        ],
        "layout": {
            "nodes": [
                {
                    "node_id": "n_probe",
                    "kind": "scene_group",
                    "ref_id": "g_probe",
                    "entity_id": "e_f",
                    "x_mm": 12.0,
                    "y_mm": 62.0,
                    "w_mm": 32.0,
                    "h_mm": 18.0,
                    "label": "CO_{2}",
                    "sublabel": "k_{B}T (g_{p})",
                    "style": {"chrome": "frame", "label_position": "bottom", "numbering": "none", "evidence_display": "none"},
                },
                {
                    "node_id": "fbox_sub",
                    "kind": "formula_box",
                    "entity_id": "e_f",
                    "x_mm": 124.0,
                    "y_mm": 64.0,
                    "w_mm": 54.0,
                    "h_mm": 14.0,
                    "label": "CO_{2} + 2H^{+} + 2e^{-}",
                    "sublabel": "ΔG_{RDS} (g_{p})",
                    "style": {"bg_color": "#F8FAFC", "border_color": "#94A3B8"},
                },
            ],
            "connectors": [],
            "annotations": [],
            "overlays": overlays,
        },
        "anchors": [],
        "constraints": {"hard": {"min_font_pt": 6.0}, "soft": {}},
        "provenance": {},
        "edit_state": {"locked_objects": [], "user_overrides": {}, "render_cache": {}},
    }


class SubscriptTypographyGuardTests(unittest.TestCase):
    def tearDown(self) -> None:
        shutdown_preview_chrome()

    def test_unicode_sub_super_normalization_and_negative_guards(self) -> None:
        self.assertEqual(parse_chem_runs("CO₂ + H₂O"), [("CO", "normal"), ("2", "sub"), (" + H", "normal"), ("2", "sub"), ("O", "normal")])
        self.assertEqual(parse_chem_runs("SO₄²⁻"), [("SO", "normal"), ("4", "sub"), ("2−", "super")])
        self.assertEqual(parse_chem_runs("Fe³⁺ / Fe²⁺"), [("Fe", "normal"), ("3+", "super"), (" / Fe", "normal"), ("2+", "super")])
        self.assertEqual(parse_chem_runs("T₁ gₚ kₐ xⁿ aⁱ bᵢ"), [
            ("T", "normal"), ("1", "sub"), (" g", "normal"), ("p", "sub"),
            (" k", "normal"), ("a", "sub"), (" x", "normal"), ("n", "super"),
            (" a", "normal"), ("i", "super"), (" b", "normal"), ("i", "sub"),
        ])
        self.assertEqual(parse_chem_runs("x₊₋₌₍₎"), [("x", "normal"), ("+−=()", "sub")])
        self.assertEqual(parse_chem_runs("y⁺⁻⁼⁽⁾"), [("y", "normal"), ("+−=()", "super")])
        self.assertEqual(parse_chem_runs("Aₐₑₒₓₕₖₗₘₙₚₛₜ"), [("A", "normal"), ("aeoxhklmnpst", "sub")])
        self.assertEqual(parse_chem_runs("B⁰¹²³⁴⁵⁶⁷⁸⁹"), [("B", "normal"), ("0123456789", "super")])
        # Math span Unicode scripts also normalize cleanly
        self.assertEqual(parse_rich_runs("$kₐ T₁ + x²$"), [
            ("k", "normal", True), ("a", "sub", False), (" ", "normal", False),
            ("T", "normal", True), ("1", "sub", False), (" + ", "normal", False),
            ("x", "normal", True), ("2", "super", False),
        ])
        # Negative guards remain untouched
        for literal in ("sample_a", "my_var_x", "*COOH", "*OOH", "*OH", "Pt*"):
            self.assertEqual(parse_rich_runs(literal), [(literal, "normal", False)], literal)
            self.assertEqual(strip_rich_markup(literal), literal)

    def test_true_unicode_minus_in_scripts(self) -> None:
        self.assertEqual(parse_chem_runs("e^-"), [("e", "normal"), ("−", "super")])
        self.assertEqual(parse_chem_runs("2e^{-}"), [("2e", "normal"), ("−", "super")])
        self.assertEqual(parse_chem_runs("cm^{-2}"), [("cm", "normal"), ("−2", "super")])
        self.assertEqual(parse_chem_runs("SO_4^{2-}"), [("SO", "normal"), ("4", "sub"), ("2−", "super")])
        self.assertEqual(parse_rich_runs("$e^- + 10^{-3}$"), [
            ("e", "normal", True), ("−", "super", False), (" + 10", "normal", False), ("−3", "super", False),
        ])
        # Subscript stoichiometric/charge minus converts while alphabetic bond hyphens stay hyphen
        self.assertEqual(parse_chem_runs("Fe_{3-x}O_4"), [("Fe", "normal"), ("3−x", "sub"), ("O", "normal"), ("4", "sub")])
        self.assertEqual(parse_chem_runs("A_{2-}"), [("A", "normal"), ("2−", "sub")])
        self.assertEqual(parse_chem_runs("E_{Fe-N}"), [("E", "normal"), ("Fe-N", "sub")])

    def test_no_whitespace_only_dy_tspans_on_kbt_and_math(self) -> None:
        svg = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": "80mm", "height": "40mm", "viewBox": "0 0 80 40"})
        sizes = []
        for idx, sample in enumerate(("$k_B T$", "$E_F$ $k_B T$", "CO_{2} $T$", "能量 $k_B T$ 曲线", "CO_{2} ")):
            append_svg_rich_text(svg, 40.0, 8.0 + idx * 6.0, sample, 9.0, sizes, font_family="Times New Roman", cjk_font_family="SimSun")
        svg_txt = ET.tostring(svg, encoding="unicode")
        root = assert_illustrator_svg11_clean(svg_txt)
        for t in root.findall("{*}text"):
            for sp in t.findall("{*}tspan"):
                if (sp.text or "").strip() == "":
                    self.assertIsNone(sp.get("dy"), f"Whitespace-only tspan carries dy: {ET.tostring(t, encoding='unicode')}")
        # Specifically inspect $k_B T$: T must reset dy back to 0 on a visible glyph tspan
        kbt_text = root.findall("{*}text")[0]
        kbt_spans = [(sp.text, sp.get("dy"), sp.get("data-script"), sp.get("font-style")) for sp in kbt_text.findall("{*}tspan")]
        self.assertEqual("".join(s[0] or "" for s in kbt_spans), "kB T")
        t_span = [s for s in kbt_spans if s[0] and "T" in s[0]][0]
        self.assertIsNotNone(t_span[1], f"Expected baseline-reset dy on visible T tspan, got {kbt_spans}")
        self.assertLess(float(t_span[1]), 0.0)
        self.assertEqual(t_span[3], "italic")

    def test_multiline_script_line_spacing_and_pptx_spcpct_xml(self) -> None:
        self.assertAlmostEqual(effective_line_spacing("Line 1\nLine 2"), 1.15, places=4)
        self.assertGreaterEqual(effective_line_spacing("H_{2}O\n+ H^{+} + e^{-}"), 1.32)
        self.assertGreaterEqual(effective_line_spacing("H_{2}O\n+ H^{+} + e^{-}", 1.15), 1.32)
        self.assertGreaterEqual(effective_line_spacing("CO_{2}\n单原子催化", 1.15), 1.32)
        # Explicit safe override without sub->super/CJK collision is respected
        self.assertAlmostEqual(effective_line_spacing("+ H^{+}\n- H_{2}O", 1.14), 1.14, places=4)

        # PPTX proportional <a:spcPct> instead of fixed <a:spcPts>
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        tb = slide.shapes.add_textbox(Mm(10), Mm(10), Mm(60), Mm(20))
        add_pptx_rich_text(
            tb.text_frame,
            "H_{2}O\n+ H^{+} + e^{-}",
            9.0,
            [],
            font_family="Arial",
            line_spacing=1.15,
        )
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "spacing.pptx"
            prs.save(str(out))
            with zipfile.ZipFile(out) as zf:
                xml = zf.read("ppt/slides/slide1.xml").decode("utf-8")
        self.assertIn('<a:lnSpc><a:spcPct val="135000"/></a:lnSpc>', xml)
        self.assertNotIn("<a:lnSpc><a:spcPts", xml)
        self.assertIn("−", xml)

    def test_cjk_font_resolution_width_parity_and_metrics(self) -> None:
        # Non-Arial Latin and CJK families must not collapse onto times.ttf
        simsun_path = _font_path("SimSun", False)
        msyh_path = _font_path("Microsoft YaHei", False)
        calibri_path = _font_path("Calibri", False)
        if simsun_path:
            self.assertNotIn("times.ttf", simsun_path.lower())
        if msyh_path:
            self.assertNotIn("times.ttf", msyh_path.lower())
        if calibri_path:
            self.assertNotIn("times.ttf", calibri_path.lower())

        # Six CJK chars at 9 pt (em = 3.175 mm) must measure ~6.0 em (~19.05 mm), NOT ~14.5 mm (.notdef tofu)
        cjk_w = measure_text_width_mm("单原子电催化", 9.0, font_family="Times New Roman", cjk_font_family="SimSun")
        expected_em_mm = 6 * (9.0 * 0.3528)
        self.assertGreaterEqual(cjk_w, expected_em_mm * 0.94, f"CJK width under-measured: {cjk_w:.2f} vs {expected_em_mm:.2f}")
        self.assertLessEqual(cjk_w, expected_em_mm * 1.10)

        # Fallback when no CJK font file exists on host must yield exact 1.0 * em per CJK char
        with mock.patch("sci_fig.compositor.layout_guard._font_path", return_value=""):
            fb_w = measure_text_width_mm("单原子电催化", 9.0, font_family="Times New Roman", cjk_font_family="SimSun")
            self.assertAlmostEqual(fb_w, expected_em_mm, places=3)

        # Rich metrics distinguish super ascent, sub+descender descent, and multiline height
        m_plain = measure_rich_text_metrics_mm("CO", 9.0)
        m_super = measure_rich_text_metrics_mm("Fe^{3+}", 9.0)
        m_sub = measure_rich_text_metrics_mm("CO_{2}", 9.0)
        m_sub_desc = measure_rich_text_metrics_mm("g_{p}", 9.0)
        m_multi = measure_rich_text_metrics_mm("H_{2}O\n+ H^{+} + e^{-}", 9.0)
        self.assertGreater(m_super["top_ascent_mm"], m_plain["top_ascent_mm"])
        self.assertGreater(m_sub["bottom_descent_mm"], m_plain["bottom_descent_mm"])
        self.assertGreater(m_sub_desc["bottom_descent_mm"], m_sub["bottom_descent_mm"])
        self.assertEqual(m_multi["line_count"], 2)
        self.assertGreaterEqual(m_multi["effective_line_spacing"], 1.32)
        self.assertGreater(m_multi["height_mm"], m_plain["height_mm"] * 1.8)

        # estimate_text_bbox_mm handles multiline and subscript extents
        bb_single = estimate_text_bbox_mm(20.0, 20.0, "H_{2}O", 9.0)
        bb_multi = estimate_text_bbox_mm(20.0, 20.0, "H_{2}O\n+ H^{+} + e^{-}", 9.0)
        self.assertGreater(bb_multi[3] - bb_multi[1], (bb_single[3] - bb_single[1]) * 1.5)

    def test_chrome_nonlegacy_bottom_and_legacy_bit_exact(self) -> None:
        node = {"node_id": "n1", "kind": "scene_group", "x_mm": 10.0, "y_mm": 10.0, "w_mm": 40.0, "h_mm": 44.0, "label": "Step 1", "sublabel": "CO_{2} (g_{p})"}
        # Legacy card geometry stays bit-exact (Phase 1-6 invariant)
        ch_leg = resolve_node_chrome(node, "legacy_card", 1, "schematic")
        self.assertTrue(ch_leg["is_legacy_geom"])
        self.assertAlmostEqual(ch_leg["label_y"], 10.0 + 44.0 - 6.8, places=6)
        self.assertAlmostEqual(ch_leg["sublabel_y"], 10.0 + 44.0 - 2.4, places=6)
        self.assertEqual(ch_leg["img_rect"], (14.0, 11.0, 32.0, 32.0))

        # Non-legacy bottom sublabel with subscripts gets >= 2.2 mm bottom clearance
        ch_nat = resolve_node_chrome(node, "nature", 1, "schematic")
        self.assertFalse(ch_nat["is_legacy_geom"])
        self.assertGreaterEqual((node["y_mm"] + node["h_mm"]) - ch_nat["sublabel_y"], 2.2)
        self.assertGreaterEqual(ch_nat["sublabel_y"] - ch_nat["label_y"], 3.39)

    def test_chrome_300dpi_zero_ink_overflow_and_line_clearance(self) -> None:
        if find_chrome_bin() is None:
            self.skipTest("Headless Chrome/Edge binary not available on host")

        ir = build_chrome_verification_ir()
        with tempfile.TemporaryDirectory(prefix="scifig_typo_chrome_") as td:
            proj = Path(td) / "verify.project"
            res = compile_figure_v1(ir, proj, backend_tag="vector2d")
            svg_path = Path(res["svg_path"])
            svg_text = svg_path.read_text(encoding="utf-8")
            root = assert_illustrator_svg11_clean(svg_text)

            # Verify formula_box bottom clearance >= 2.2 mm
            fsub_el = [
                el for el in root.iter()
                if _local(el.tag) == "text" and "RDS" in "".join(el.itertext())
            ]
            self.assertEqual(len(fsub_el), 1)
            self.assertGreaterEqual((64.0 + 14.0) - float(fsub_el[0].get("y")), 2.2)

            # Verify PPTX proportional spacing on compiled figure
            with zipfile.ZipFile(res["pptx_path"]) as zf:
                slide_xml = zf.read("ppt/slides/slide1.xml").decode("utf-8")
            self.assertIn("<a:lnSpc><a:spcPct ", slide_xml)
            self.assertNotIn("<a:lnSpc><a:spcPts", slide_xml)

            # Collect exact rect boxes for all 5 required tight pad_mm=0 probes + bonus probes
            target_ids = [
                "box_co2_h2o",
                "box_multiline",
                "box_kbt",
                "box_cjk_mix",
                "box_fe_gp",
                "box_unicode",
                "box_cjk_bold",
                "box_padded",
            ]
            rects_mm = {}
            for oid in target_ids:
                r_el = root.find(f".//*[@id='{oid}_bg']")
                self.assertIsNotNone(r_el, f"Missing background rect for {oid}")
                rects_mm[oid] = (
                    float(r_el.get("x")),
                    float(r_el.get("y")),
                    float(r_el.get("width")),
                    float(r_el.get("height")),
                    float(r_el.get("stroke-width") or 0.0),
                )

            # Build ink-only SVG (hide *_bg rects and legend/formula_box rects) to measure pure glyph pixels
            ET.register_namespace("", "http://www.w3.org/2000/svg")
            ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
            ink_root = ET.fromstring(svg_text)
            for el in ink_root.iter():
                eid = el.get("id") or ""
                if eid.endswith("_bg") or eid.startswith("formula_"):
                    el.set("visibility", "hidden")
            ink_svg = ET.tostring(ink_root, encoding="unicode")

            W = float(ir["meta"]["canvas_mm"]["width"])
            H = float(ir["meta"]["canvas_mm"]["height"])
            dpi = 300
            chrome = get_preview_chrome()
            full_img = chrome.render_svg_png(svg_text, W, H, dpi=dpi)
            ink_img = chrome.render_svg_png(ink_svg, W, H, dpi=dpi)
            self.assertGreater(full_img.width, 1000)

            arr = np.asarray(ink_img.convert("RGB"))
            px_per_mm_x = arr.shape[1] / W
            px_per_mm_y = arr.shape[0] / H

            # Search margin around each box to catch ANY ink protruding outside the border
            probe_pad_mm = 3.0
            for oid in target_ids:
                bx, by, bw, bh, sw = rects_mm[oid]
                half_sw = sw * 0.5
                inner_x0 = (bx + half_sw) * px_per_mm_x
                inner_y0 = (by + half_sw) * px_per_mm_y
                inner_x1 = (bx + bw - half_sw) * px_per_mm_x
                inner_y1 = (by + bh - half_sw) * px_per_mm_y

                sx0 = max(0, int(round((bx - probe_pad_mm) * px_per_mm_x)))
                sy0 = max(0, int(round((by - probe_pad_mm) * px_per_mm_y)))
                sx1 = min(arr.shape[1], int(round((bx + bw + probe_pad_mm) * px_per_mm_x)))
                sy1 = min(arr.shape[0], int(round((by + bh + probe_pad_mm) * px_per_mm_y)))

                patch = arr[sy0:sy1, sx0:sx1]
                ink_mask = patch.min(axis=2) < 235
                ys, xs = np.nonzero(ink_mask)
                self.assertGreater(len(xs), 20, f"No rendered ink detected for {oid}")
                ink_x0 = float(sx0 + xs.min())
                ink_x1 = float(sx0 + xs.max() + 1)
                ink_y0 = float(sy0 + ys.min())
                ink_y1 = float(sy0 + ys.max() + 1)

                left_over_mm = max(0.0, (inner_x0 - ink_x0) / px_per_mm_x)
                right_over_mm = max(0.0, (ink_x1 - inner_x1) / px_per_mm_x)
                top_over_mm = max(0.0, (inner_y0 - ink_y0) / px_per_mm_y)
                bot_over_mm = max(0.0, (ink_y1 - inner_y1) / px_per_mm_y)

                self.assertEqual(
                    (left_over_mm, top_over_mm, right_over_mm, bot_over_mm),
                    (0.0, 0.0, 0.0, 0.0),
                    f"{oid} ink overflowed border (mm): L={left_over_mm:.3f}, T={top_over_mm:.3f}, R={right_over_mm:.3f}, B={bot_over_mm:.3f}",
                )

                # Multiline sub->super check: verify clean blank white row band separating line 0 and line 1
                if oid == "box_multiline":
                    row_has_ink = ink_mask.any(axis=1)
                    ink_rows = np.nonzero(row_has_ink)[0]
                    gaps = np.nonzero(~row_has_ink[ink_rows[0] : ink_rows[-1] + 1])[0]
                    self.assertGreaterEqual(
                        len(gaps),
                        3,
                        f"box_multiline lines collided or had <3px vertical gap at 300 DPI (gaps={len(gaps)})",
                    )

                # $k_B T$ baseline check: T must have a clear horizontal space after k_B and sit back on k's baseline
                if oid == "box_kbt":
                    col_has_ink = ink_mask.any(axis=0)
                    runs = []
                    in_run = False
                    start = 0
                    for c_i, v in enumerate(col_has_ink):
                        if v and not in_run:
                            start = c_i
                            in_run = True
                        elif not v and in_run:
                            runs.append((start, c_i))
                            in_run = False
                    if in_run:
                        runs.append((start, len(col_has_ink)))
                    # Italic `k` overhang can touch `B` in x-projection, yielding 2 runs (`kB`, `T`) or 3 (`k`, `B`, `T`).
                    self.assertGreaterEqual(len(runs), 2, f"Expected space-separated T run in $k_B T$, got {runs}")
                    t_start, t_end = runs[-1]
                    kb_start, kb_end = runs[0][0], runs[-2][1]
                    self.assertGreaterEqual(t_start - kb_end, 6, f"Missing visible space before T in $k_B T$: {runs}")
                    kb_bot = int(np.nonzero(ink_mask[:, kb_start:kb_end])[0].max())
                    t_bot = int(np.nonzero(ink_mask[:, t_start:t_end])[0].max())
                    # Subscript B extends > 5 px below T's restored normal baseline at 300 DPI.
                    self.assertGreater(kb_bot - t_bot, 5, f"T appears stuck on subscript baseline: kb_bot={kb_bot}, t_bot={t_bot}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
