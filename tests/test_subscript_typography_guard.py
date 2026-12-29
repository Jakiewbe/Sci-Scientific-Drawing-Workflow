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

    def test_external_svg_baseline_shift_nested_multiline_and_trailing_ws(self) -> None:
        from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg

        def _inspect(svg_xml: str):
            with tempfile.TemporaryDirectory(prefix="extsvg_b3_") as td:
                p = Path(td) / "case.svg"
                p.write_text(svg_xml, encoding="utf-8")
                return inspect_and_sanitize_external_svg(p, "b3")

        # 3a. Nested <tspan><tspan baseline-shift="sub">2</tspan></tspan>O MUST reset outer trailing 'O'
        nested_xml = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60">'
            '<text x="20" y="30" font-family="Arial" font-size="10">'
            'H<tspan><tspan font-size="7" baseline-shift="sub">2</tspan></tspan>O'
            '</text>'
            '<text x="20" y="48" font-family="Arial" font-size="10">'
            'H<tspan font-size="7" baseline-shift="sub">2<tspan font-style="italic">x</tspan></tspan>O'
            '</text>'
            '</svg>'
        )
        insp_nested = _inspect(nested_xml)
        ser_nested = ET.tostring(insp_nested.root, encoding="unicode")
        self.assertNotIn("baseline-shift", ser_nested)
        texts_nested = list(insp_nested.root.iter("text"))
        self.assertEqual(len(texts_nested), 2)
        for t_el in texts_nested:
            # Find the <tspan> carrying trailing 'O' and check its dy resets baseline (-2.5)
            o_spans = [sp for sp in t_el.iter("tspan") if "O" in (sp.text or "")]
            self.assertEqual(len(o_spans), 1, ET.tostring(t_el, encoding="unicode"))
            self.assertIsNotNone(o_spans[0].get("dy"), f"Outer trailing O lost baseline reset: {ET.tostring(t_el, encoding='unicode')}")
            self.assertAlmostEqual(float(o_spans[0].get("dy")), -2.5, places=2)
            # Net dy across all tspans in this <text> MUST return to 0.0
            net_dy = sum(float(sp.get("dy")) for sp in t_el.iter("tspan") if sp.get("dy") is not None)
            self.assertAlmostEqual(net_dy, 0.0, places=2, msg=ET.tostring(t_el, encoding="unicode"))
        # Inner italic 'x' inside baseline-shift="sub" must stay on subscript baseline (no premature reset)
        x_span = next(sp for sp in texts_nested[1].iter("tspan") if sp.text == "x")
        self.assertIsNone(x_span.get("dy"), f"Inner x inside sub was wrongly shifted: {ET.tostring(texts_nested[1], encoding='unicode')}")

        # 3b. New line with explicit dy="12" after subscript MUST NOT pull trailing text back up by -12
        multiline_xml = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 140 80">'
            '<text x="20" y="25" font-family="Arial" font-size="10">'
            'H<tspan font-size="7" baseline-shift="sub">2</tspan>'
            '<tspan x="20" dy="12">line 2</tspan>tail'
            '</text>'
            '<text x="20" y="55" font-family="Arial" font-size="10">'
            'H<tspan font-size="7" baseline-shift="sub">2</tspan>'
            '<tspan dy="12">line 2</tspan>tail'
            '</text>'
            '</svg>'
        )
        insp_ml = _inspect(multiline_xml)
        ser_ml = ET.tostring(insp_ml.root, encoding="unicode")
        self.assertNotIn("baseline-shift", ser_ml)
        for t_el in insp_ml.root.iter("text"):
            line2_span = next(sp for sp in t_el.iter("tspan") if sp.text == "line 2")
            self.assertAlmostEqual(float(line2_span.get("dy")), 9.5, places=2, msg=ET.tostring(t_el, encoding="unicode"))
            # Trailing 'tail' MUST NOT be wrapped in a negative-dy tspan pulling it back up onto line 1
            tail_spans = [sp for sp in t_el.iter("tspan") if "tail" in (sp.text or "")]
            self.assertEqual(tail_spans, [], f"Trailing text after line break erroneously shifted: {ET.tostring(t_el, encoding='unicode')}")
            self.assertEqual(line2_span.tail, "tail")
            net_dy = sum(float(sp.get("dy")) for sp in t_el.iter("tspan") if sp.get("dy") is not None)
            self.assertAlmostEqual(net_dy, 12.0, places=2, msg=ET.tostring(t_el, encoding="unicode"))

        # 3c. Trailing whitespace-only <tspan> </tspan> after subscript MUST NOT receive dy
        ws_xml = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60">'
            '<text x="20" y="25" font-family="Arial" font-size="10">'
            'H<tspan font-size="7" baseline-shift="sub">2</tspan><tspan> </tspan>'
            '</text>'
            '<text x="20" y="45" font-family="Arial" font-size="10">'
            'H<tspan font-size="7" baseline-shift="sub">2</tspan><tspan> </tspan>O'
            '</text>'
            '</svg>'
        )
        insp_ws = _inspect(ws_xml)
        ser_ws = ET.tostring(insp_ws.root, encoding="unicode")
        self.assertNotIn("baseline-shift", ser_ws)
        for sp in insp_ws.root.iter("tspan"):
            if "".join(sp.itertext()).strip() == "":
                self.assertIsNone(sp.get("dy"), f"Whitespace-only tspan received dy: {ET.tostring(sp, encoding='unicode')}")
        # Second text's visible tail 'O' after whitespace-only <tspan> </tspan> MUST still reset baseline
        ws_texts = list(insp_ws.root.iter("text"))
        o_sp = next((sp for sp in ws_texts[1].iter("tspan") if (sp.text or "").strip() == "O"), None)
        self.assertIsNotNone(o_sp, ET.tostring(ws_texts[1], encoding="unicode"))
        self.assertAlmostEqual(float(o_sp.get("dy")), -2.5, places=2)
        net_dy_ws1 = sum(float(sp.get("dy")) for sp in ws_texts[1].iter("tspan") if sp.get("dy") is not None)
        self.assertAlmostEqual(net_dy_ws1, 0.0, places=2)

    def test_font_floor_cannot_be_bypassed_by_spoofed_script_or_newline_tspan(self) -> None:
        from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg
        from sci_fig.validation.publication_audit import audit_publication_compliance

        # 4a. Spoofed raw data-script on <text>/<tspan> and new-line small caption MUST NOT get is_script=True
        spoof_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 80">'
            '<text x="20" y="20" font-family="Arial" font-size="4" data-script="super">spoof text</text>'
            '<text x="20" y="40" font-family="Arial" font-size="10">'
            'Body<tspan data-script="super" font-size="4">spoof span</tspan>'
            '</text>'
            '<text x="20" y="55" font-family="Arial" font-size="10">'
            'Line1<tspan x="20" dy="12" font-size="5">newline caption</tspan>'
            '</text>'
            '</svg>'
        )
        with tempfile.TemporaryDirectory(prefix="extsvg_b4_") as td:
            p = Path(td) / "spoof.svg"
            p.write_text(spoof_svg, encoding="utf-8")
            insp = inspect_and_sanitize_external_svg(p, "b4")
        by_txt = {t.content: t for t in insp.texts}
        self.assertFalse(by_txt["spoof text"].is_script)
        self.assertFalse(by_txt["spoof span"].is_script)
        self.assertFalse(by_txt["newline caption"].is_script)
        # Untrusted raw data-script must be stripped
        self.assertNotIn("data-script", ET.tostring(insp.root, encoding="unicode"))

        # 4b. Our regenerated discipline plot SVGs (with <tspan font-size="6.48" data-script="sub" dy="2.25">)
        #     MUST still recognize genuine geometric subscripts as is_script=True and keep 0 edge warnings
        for plot_svg in sorted((ROOT / "examples" / "disciplines_v3").glob("*/plot_*.svg")):
            insp_disc = inspect_and_sanitize_external_svg(plot_svg, plot_svg.stem)
            self.assertEqual(insp_disc.edge_text_warnings, [], f"{plot_svg.name}: {insp_disc.edge_text_warnings}")
            for t in insp_disc.texts:
                if t.content in ("2", "4", "0", "−1") and t.font_size_user < 6.6:
                    self.assertTrue(t.is_script, f"Expected real script in {plot_svg.name}: {t}")
                elif "(%)" in t.content or "RR" in t.content:
                    self.assertFalse(t.is_script, f"Reset span misclassified as script in {plot_svg.name}: {t}")

        # 4c. Native figure_editable.svg audit MUST catch spoofed <text data-script="super" font-size="1.4">
        #     and new-line small caption <tspan x="10" dy="4.2" font-size="1.75"> as FONT_SIZE_BELOW_JOURNAL_FLOOR
        ir = build_chrome_verification_ir()
        with tempfile.TemporaryDirectory(prefix="pub_b4_") as td:
            proj = Path(td) / "b4.project"
            compile_figure_v1(ir, proj, backend_tag="vector2d")
            svg_p = proj / "figure_editable.svg"
            base_svg = svg_p.read_text(encoding="utf-8")
            for snippet_name, snippet in (
                (
                    "spoof_text_attr",
                    '<text id="spoof_t" x="30" y="20" font-family="Arial" font-size="1.4" data-script="super" fill="#0F172A">tiny4pt</text>',
                ),
                (
                    "newline_caption",
                    '<text id="cap_t" x="30" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    'Heading<tspan x="30" dy="4.2" font-size="1.75">tiny5ptcaption</tspan></text>',
                ),
            ):
                with self.subTest(case=snippet_name):
                    svg_p.write_text(
                        base_svg.replace("</svg>", f'<g id="tmp_b4">{snippet}</g></svg>', 1),
                        encoding="utf-8",
                    )
                    issues, _ = audit_publication_compliance(ir, proj, journal_preset="acs_double")
                    codes = [i["code"] for i in issues if i["severity"] == "error"]
                    self.assertIn("FONT_SIZE_BELOW_JOURNAL_FLOOR", codes, issues)

        # 4d. End-to-end embedded external_svg audit MUST reject spoofed data-script & new-line small caption
        if find_chrome_bin() is not None:
            import json as _json
            from sci_fig.flow_specs import compile_flow_spec

            for ext_case, ext_snippet in (
                (
                    "ext_spoof_data_script",
                    '<text x="70" y="30" text-anchor="middle" font-family="Arial" font-size="1.4" data-script="super" fill="#0F172A">spoof4pt</text>',
                ),
                (
                    "ext_newline_small_caption",
                    '<text x="70" y="25" text-anchor="middle" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    'Header<tspan x="70" dy="6.0" font-size="1.75">caption5pt</tspan></text>',
                ),
            ):
                with self.subTest(case=ext_case), tempfile.TemporaryDirectory(prefix="extsvg_pub_b4_") as td:
                    td_root = Path(td)
                    src = td_root / "src"
                    src.mkdir()
                    (src / "panel.svg").write_text(
                        '<?xml version="1.0" encoding="utf-8"?>'
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 140 60">'
                        '<path d="M12 45 L55 18 L128 32" fill="none" stroke="#1B5E99" stroke-width="1.2"/>'
                        f"{ext_snippet}"
                        "</svg>",
                        encoding="utf-8",
                    )
                    flow_spec = {
                        "layout": "free_canvas",
                        "canvas": [160.0, 80.0],
                        "style": "flat",
                        "font_family": "Arial",
                        "steps": [
                            {
                                "id": "plot_panel",
                                "unit": "mm",
                                "x": 10.0,
                                "y": 10.0,
                                "w": 140.0,
                                "h": 60.0,
                                "chrome": "none",
                                "label_position": "none",
                                "asset": {
                                    "model": "plot_svg",
                                    "svg_file": "panel.svg",
                                    "plotting_tool": "python-test",
                                },
                            }
                        ],
                        "overlays": [
                            {
                                "id": "panel_title",
                                "type": "text",
                                "unit": "mm",
                                "pos": [12.0, 6.0],
                                "align": "left",
                                "text": "Panel a",
                                "font_size_pt": 8.5,
                                "bold": True,
                                "color": "#0F172A",
                            }
                        ],
                    }
                    spec_p = src / "flow.yaml"
                    spec_p.write_text(_json.dumps(flow_spec), encoding="utf-8")
                    out_p = td_root / "out.project"
                    out_p.mkdir()
                    compile_flow_spec(flow_spec, spec_p, out_p, "final", None, (), None, None)
                    saved_ir = _json.loads((out_p / "figure_ir.json").read_text(encoding="utf-8"))
                    ext_issues, _ = audit_publication_compliance(saved_ir, out_p, journal_preset="acs_double")
                    self.assertTrue(
                        any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" and i["severity"] == "error" for i in ext_issues),
                        ext_issues,
                    )

    def test_figure_level_cjk_font_family_wrapping_parity_svg_pptx_audit(self) -> None:
        from sci_fig.compositor.chem_text import _figure_cjk
        from sci_fig.compositor.open_canvas import _text_layout
        from sci_fig.validation.critique import audit_figure_project

        sample_text = "单原子催化中心位点"
        probe_item = {
            "id": "cjk_wrap_probe",
            "type": "text",
            "x_mm": 60.0,
            "y_mm": 30.0,
            "w_mm": 13.0,
            "text": sample_text,
            "font_size_pt": 9.0,
            "bold": True,
            "align": "center",
            "color": "#0F172A",
            "z_index": 20,
        }
        explicit_wrapped, _, _ = _text_layout(probe_item, "Arial", cjk_font="Microsoft YaHei")
        # ContextVar fallback inside _text_layout_detail must match explicit cjk_font
        tok = _figure_cjk.set("Microsoft YaHei")
        try:
            ctx_wrapped, _, _ = _text_layout(probe_item, "Arial")
        finally:
            _figure_cjk.reset(tok)
        self.assertEqual(ctx_wrapped, explicit_wrapped)

        # Full compile + audit with figure-level cjk_font_family="Microsoft YaHei" (no item-level override)
        ir = build_chrome_verification_ir()
        ir["meta"]["cjk_font_family"] = "Microsoft YaHei"
        ir["layout"]["nodes"][0]["style"]["label_position"] = "none"
        ir["layout"]["overlays"] = [
            probe_item,
            {
                "id": "hdr_cjk_parity",
                "type": "text",
                "x_mm": 91.5,
                "y_mm": 6.0,
                "z_index": 20,
                "text": "CJK Wrapping Parity Check",
                "align": "center",
                "font_size_pt": 9.0,
                "bold": True,
                "color": "#0F172A",
            },
        ]
        with tempfile.TemporaryDirectory(prefix="cjk_parity_") as td:
            proj = Path(td) / "cjk_msyh.project"
            res = compile_figure_v1(ir, proj, backend_tag="vector2d")
            # Inspect SVG wrapped lines
            svg_root = ET.fromstring(Path(res["svg_path"]).read_text(encoding="utf-8"))
            svg_el = svg_root.find(".//*[@id='cjk_wrap_probe']")
            self.assertIsNotNone(svg_el)
            svg_text = (svg_el.text or "") + "".join(
                ("\n" if sp.get("x") and (sp.get("y") or sp.get("dy")) else "")
                + "".join(sp.itertext()) + (sp.tail or "")
                for sp in svg_el
            )
            # Inspect PPTX wrapped lines
            prs = Presentation(res["pptx_path"])
            pptx_sh = next(sh for sh in prs.slides[0].shapes if sh.name == "cjk_wrap_probe")
            pptx_text = pptx_sh.text_frame.text

            self.assertEqual(svg_text, explicit_wrapped)
            self.assertEqual(pptx_text, explicit_wrapped)
            if _font_path("Microsoft YaHei", True):
                self.assertEqual([len(ln) for ln in svg_text.split("\n")], [4, 4, 1], repr(svg_text))

            audit = audit_figure_project(proj, journal_preset="nature_double")
            missing = [i for i in audit["issues"] if i["code"] == "NATIVE_ELEMENT_MISSING"]
            self.assertEqual(missing, [], audit["issues"])
            self.assertEqual(audit["summary"]["errors"], 0, audit["issues"])

    def test_publication_audit_cdp_geometry_error_fails_closed(self) -> None:
        from sci_fig.validation.publication_audit import audit_publication_compliance

        ir = build_chrome_verification_ir()
        with tempfile.TemporaryDirectory(prefix="cdp_failclosed_") as td:
            proj = Path(td) / "cdp.project"
            compile_figure_v1(ir, proj, backend_tag="vector2d")

            # 6a. status="ERROR" with empty findings MUST still emit severity="error" SVG_GEOMETRY_AUDIT_FAILED
            err_payload_empty = {
                "available": True,
                "checked": False,
                "status": "ERROR",
                "reason": "CDP Runtime.evaluate timed out after retry",
                "text_count": 0,
                "tspan_count": 0,
                "container_pairs": 0,
                "elapsed_ms": 15000.0,
                "finding_counts": {},
                "findings": [],
            }
            with mock.patch("sci_fig.validation.svg_bbox_guard.audit_svg_geometry", return_value=err_payload_empty):
                issues, metrics = audit_publication_compliance(ir, proj, check_svg_geometry=True)
            geom_errs = [i for i in issues if i["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and i["severity"] == "error"]
            self.assertEqual(len(geom_errs), 1, issues)
            self.assertEqual(metrics["svg_geometry_audit"]["status"], "ERROR")

            # 6b. status="ERROR" with finding using 'suggestion' key MUST emit single error without KeyError
            err_payload_finding = {
                "available": True,
                "checked": False,
                "status": "ERROR",
                "reason": "JS exception in CDP",
                "findings": [
                    {
                        "code": "SVG_GEOMETRY_AUDIT_FAILED",
                        "severity": "error",
                        "message": "CDP JS eval failed",
                        "suggestion": "Inspect Chrome CDP session",
                    }
                ],
            }
            with mock.patch("sci_fig.validation.svg_bbox_guard.audit_svg_geometry", return_value=err_payload_finding):
                issues_f, metrics_f = audit_publication_compliance(ir, proj, check_svg_geometry=True)
            geom_errs_f = [i for i in issues_f if i["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and i["severity"] == "error"]
            self.assertEqual(len(geom_errs_f), 1, issues_f)
            self.assertEqual(metrics_f["svg_geometry_audit"]["status"], "ERROR")

            # 6c. Uncaught exception from audit_svg_geometry MUST emit SVG_GEOMETRY_AUDIT_FAILED (NOT SVG_XML_INVALID)
            with mock.patch("sci_fig.validation.svg_bbox_guard.audit_svg_geometry", side_effect=RuntimeError("CDP socket reset")):
                issues_exc, metrics_exc = audit_publication_compliance(ir, proj, check_svg_geometry=True)
            self.assertTrue(
                any(i["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and i["severity"] == "error" for i in issues_exc),
                issues_exc,
            )
            self.assertFalse(any(i["code"] == "SVG_XML_INVALID" for i in issues_exc), issues_exc)
            self.assertTrue(metrics_exc["svg_valid"])
            self.assertEqual(metrics_exc["svg_geometry_audit"]["status"], "ERROR")

            # 6d. Genuine Chrome absence (available=False, status="SKIPPED") skips cleanly with 0 error issues
            skip_payload = {
                "available": False,
                "checked": False,
                "status": "SKIPPED",
                "reason": "Chrome/Edge unavailable",
                "text_count": 0,
                "tspan_count": 0,
                "container_pairs": 0,
                "elapsed_ms": 0.0,
                "finding_counts": {},
                "findings": [],
            }
            with mock.patch("sci_fig.validation.svg_bbox_guard.audit_svg_geometry", return_value=skip_payload):
                issues_skip, metrics_skip = audit_publication_compliance(ir, proj, journal_preset="nature_double", check_svg_geometry=True)
            self.assertFalse(any(i["code"] == "SVG_GEOMETRY_AUDIT_FAILED" for i in issues_skip), issues_skip)
            self.assertEqual(metrics_skip["svg_geometry_audit"]["status"], "SKIPPED")

    def test_percent_coords_and_multiline_tspan_actual_positions(self) -> None:
        from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg
        from sci_fig.validation.publication_audit import audit_publication_compliance

        # 8a. External SVG % coordinates resolve against viewBox (50%, 50%) -> (50.0, 30.0), 0 false edge warnings
        with tempfile.TemporaryDirectory(prefix="pct_extsvg_") as td:
            p_ok = Path(td) / "pct_center.svg"
            p_ok.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">'
                '<text x="50%" y="50%" text-anchor="middle" font-family="Arial" font-size="10">Centered</text>'
                '</svg>',
                encoding="utf-8",
            )
            insp_ok = inspect_and_sanitize_external_svg(p_ok, "pct_ok")
            self.assertEqual(insp_ok.edge_text_warnings, [], insp_ok.edge_text_warnings)

            p_edge = Path(td) / "pct_edge.svg"
            p_edge.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">'
                '<text x="2%" y="50%" font-family="Arial" font-size="10">LeftEdge</text>'
                '</svg>',
                encoding="utf-8",
            )
            insp_edge = inspect_and_sanitize_external_svg(p_edge, "pct_edge")
            self.assertEqual(len(insp_edge.edge_text_warnings), 1)
            self.assertIn("left", insp_edge.edge_text_warnings[0]["edges"])
            self.assertAlmostEqual(insp_edge.edge_text_warnings[0]["x"], 2.0, places=2)
            self.assertAlmostEqual(insp_edge.edge_text_warnings[0]["y"], 30.0, places=2)

        # 8b. publication_audit catches per-line shifted <tspan> coordinates, %, em, and CJK extents
        ir = build_chrome_verification_ir()
        ir["meta"]["cjk_font_family"] = "Microsoft YaHei"
        with tempfile.TemporaryDirectory(prefix="ml_coords_") as td:
            proj = Path(td) / "ml.project"
            compile_figure_v1(ir, proj, backend_tag="vector2d")
            svg_p = proj / "figure_editable.svg"
            base_svg = svg_p.read_text(encoding="utf-8")

            def _inject_ann(snippet: str) -> None:
                if '<g id="layer_annotations">' in base_svg:
                    patched = base_svg.replace('<g id="layer_annotations">', f'<g id="layer_annotations">{snippet}', 1)
                else:
                    patched = base_svg.replace("</svg>", f'<g id="layer_annotations">{snippet}</g></svg>', 1)
                svg_p.write_text(patched, encoding="utf-8")

            # Shifted 2nd tspan x="250" dy="5" off 183 mm canvas MUST be caught
            _inject_ann(
                '<text id="ml_shifted_x" x="20" y="20" font-family="Arial" font-size="3.18" fill="#0F172A">'
                '<tspan>Line 1</tspan><tspan x="250" dy="5">Line 2 off right</tspan></text>'
            )
            issues_x, _ = audit_publication_compliance(ir, proj, journal_preset="nature_double")
            self.assertTrue(
                any(i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "ml_shifted_x" for i in issues_x),
                issues_x,
            )

            # % and em coordinates: 105% off right edge -> caught; 50%/50% + 1.2em centered -> clean
            _inject_ann(
                '<text id="ml_pct_off" x="20" y="20" font-family="Arial" font-size="3.18" fill="#0F172A">'
                '<tspan>Line 1</tspan><tspan x="105%" dy="2em">Pct off right</tspan></text>'
                '<text id="ml_pct_ok" x="50%" y="50%" font-family="Arial" font-size="3.18" text-anchor="middle" fill="#0F172A">'
                '<tspan>Center 1</tspan><tspan x="50%" dy="1.2em">Center 2</tspan></text>'
            )
            issues_pct, _ = audit_publication_compliance(ir, proj, journal_preset="nature_double")
            oob_ids = {i["target_id"] for i in issues_pct if i["code"] == "ANNOTATION_OUT_OF_CANVAS"}
            self.assertIn("ml_pct_off", oob_ids, issues_pct)
            self.assertNotIn("ml_pct_ok", oob_ids, issues_pct)

            # CJK line shifted near right edge extends beyond 183 mm canvas -> caught
            _inject_ann(
                '<text id="ml_cjk_off" x="20" y="20" font-family="Arial" font-size="3.18" fill="#0F172A">'
                '<tspan>Line 1</tspan><tspan x="172" dy="5">单原子催化中心</tspan></text>'
            )
            issues_cjk, _ = audit_publication_compliance(ir, proj, journal_preset="nature_double")
            self.assertTrue(
                any(i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "ml_cjk_off" for i in issues_cjk),
                issues_cjk,
            )

    def test_external_svg_nested_wrapper_dy_preserved_with_descendant_baseline_shift(self) -> None:
        """BLOCKING #3: wrapper <tspan x='20' dy='12'> with descendant baseline-shift must defer dy to first visible descendant."""
        from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg

        cases = (
            (
                "one_level_wrapper",
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60">'
                '<text x="20" y="30" font-family="Arial" font-size="10">'
                'Line1<tspan id="wrap1" x="20" dy="12"><tspan font-size="7" baseline-shift="sub">2</tspan>O</tspan>'
                '</text>'
                '</svg>',
            ),
            (
                "two_level_wrapper",
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60">'
                '<text x="20" y="30" font-family="Arial" font-size="10">'
                'Line1<tspan id="wrap1" x="20" dy="12">'
                '<tspan id="wrap2" font-style="italic"><tspan font-size="7" baseline-shift="sub">2</tspan></tspan>O'
                '</tspan>'
                '</text>'
                '</svg>',
            ),
        )
        for name, svg_xml in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory(prefix="extsvg_r2_b3_") as td:
                p = Path(td) / "case.svg"
                p.write_text(svg_xml, encoding="utf-8")
                insp = inspect_and_sanitize_external_svg(p, f"r2_b3_{name}")
                ser = ET.tostring(insp.root, encoding="unicode")
                self.assertNotIn("baseline-shift", ser)
                t_el = next(insp.root.iter("text"))
                wrappers = [sp for sp in t_el.iter("tspan") if (sp.get("id") or "").endswith(("wrap1", "wrap2"))]
                self.assertGreaterEqual(len(wrappers), 1, ser)
                for w_el in wrappers:
                    self.assertIsNone(w_el.get("dy"), f"{name}: wrapper kept dy: {ser}")
                sub_span = next(sp for sp in t_el.iter("tspan") if (sp.text or "") == "2")
                self.assertIsNotNone(sub_span.get("dy"), f"{name}: sub span missing dy: {ser}")
                self.assertAlmostEqual(float(sub_span.get("dy")), 14.5, places=2, msg=ser)
                o_span = next(sp for sp in t_el.iter("tspan") if (sp.text or "") == "O")
                self.assertIsNotNone(o_span.get("dy"), f"{name}: trailing O missing reset dy: {ser}")
                self.assertAlmostEqual(float(o_span.get("dy")), -2.5, places=2, msg=ser)
                net_dy = sum(float(sp.get("dy")) for sp in t_el.iter("tspan") if sp.get("dy") is not None)
                self.assertAlmostEqual(net_dy, 12.0, places=2, msg=ser)

    def test_single_source_script_classifier_blocks_percent_dy_reset_and_spoofed_y(self) -> None:
        """BLOCKING #4: single-source script classifier blocks % dy vs viewBox, cur_dy==0 reset, and spoofed data-script."""
        from sci_fig.validation.external_review import review_external_figure
        from sci_fig.validation.publication_audit import audit_publication_compliance

        with tempfile.TemporaryDirectory(prefix="r2_b4_extrev_") as td:
            # 4a. external_review: dy="20%" on 100mm/100u SVG shifts 20u (NOT 0.7u) -> 3.97pt caption MUST fail floor
            p_pct = Path(td) / "pct_dy.svg"
            p_pct.write_text(
                '<?xml version="1.0" encoding="utf-8"?>'
                '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100">'
                '<text x="20" y="30" font-family="Arial" font-size="3.5" fill="#0F172A">'
                'Body<tspan dy="20%" font-size="1.4">caption</tspan>'
                '</text></svg>',
                encoding="utf-8",
            )
            rep_pct = review_external_figure(p_pct, journal="nature_double")
            self.assertIn("FONT_TOO_SMALL", {f["code"] for f in rep_pct["findings"]}, rep_pct)
            self.assertIsNotNone(rep_pct["metrics"]["min_font_pt"])
            self.assertLess(rep_pct["metrics"]["min_font_pt"], 5.0, rep_pct["metrics"])

            # 4b. external_review: dy="1" followed by dy="-1" returns to cur_dy==0 -> span 2 MUST fail floor
            p_reset = Path(td) / "dy_reset.svg"
            p_reset.write_text(
                '<?xml version="1.0" encoding="utf-8"?>'
                '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100">'
                '<text x="20" y="30" font-family="Arial" font-size="3.5" fill="#0F172A">'
                'Body<tspan dy="1" font-size="1.4">a</tspan>'
                '<tspan dy="-1" font-size="1.4">body back</tspan>'
                '</text></svg>',
                encoding="utf-8",
            )
            rep_reset = review_external_figure(p_reset, journal="nature_double")
            self.assertIn("FONT_TOO_SMALL", {f["code"] for f in rep_reset["findings"]}, rep_reset)
            self.assertIsNotNone(rep_reset["metrics"]["min_font_pt"])
            self.assertLess(rep_reset["metrics"]["min_font_pt"], 5.0, rep_reset["metrics"])

        # 4c. publication_audit: spoofed <tspan data-script="sub" x="20" y="60" dy="0.1" font-size="1.4"> MUST fail floor
        ir = build_chrome_verification_ir()
        with tempfile.TemporaryDirectory(prefix="r2_b4_pub_") as td:
            proj = Path(td) / "b4_r2.project"
            compile_figure_v1(ir, proj, backend_tag="vector2d")
            svg_p = proj / "figure_editable.svg"
            base_svg = svg_p.read_text(encoding="utf-8")
            for case_name, snippet in (
                (
                    "spoof_x_y_tiny_dy",
                    '<text id="spoof_xy" x="20" y="40" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    'Body<tspan data-script="sub" x="20" y="60" dy="0.1" font-size="1.4">fake sub</tspan></text>',
                ),
                (
                    "spoof_tiny_dy_no_xy",
                    '<text id="spoof_dy" x="20" y="40" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    'Body<tspan data-script="sub" dy="0.1" font-size="1.4">tiny dy</tspan></text>',
                ),
            ):
                with self.subTest(case=case_name):
                    svg_p.write_text(
                        base_svg.replace("</svg>", f'<g id="tmp_r2_b4">{snippet}</g></svg>', 1),
                        encoding="utf-8",
                    )
                    issues, _ = audit_publication_compliance(ir, proj, journal_preset="acs_double")
                    codes = [i["code"] for i in issues if i["severity"] == "error"]
                    self.assertIn("FONT_SIZE_BELOW_JOURNAL_FLOOR", codes, issues)

    def test_publication_audit_tspan_y_without_x_continues_from_prev_end_x(self) -> None:
        """BLOCKING #6: <tspan y='40'> without x inherits previous chunk's end x per SVG 1.1."""
        import copy
        from sci_fig.validation.publication_audit import audit_publication_compliance

        ir = copy.deepcopy(build_chrome_verification_ir())
        ir["meta"]["canvas_mm"] = {"width": 100.0, "height": 60.0}
        ir["layout"]["nodes"] = [
            {
                "node_id": "n_probe",
                "kind": "scene_group",
                "ref_id": "g_probe",
                "entity_id": "e_f",
                "x_mm": 8.0,
                "y_mm": 12.0,
                "w_mm": 32.0,
                "h_mm": 22.0,
                "label": "CO_{2}",
                "style": {"chrome": "frame", "label_position": "bottom", "numbering": "none", "evidence_display": "none"},
            }
        ]
        ir["layout"]["overlays"] = [
            {
                "id": "hdr_100",
                "type": "text",
                "x_mm": 50.0,
                "y_mm": 6.0,
                "z_index": 20,
                "text": "Canvas 100mm",
                "align": "center",
                "font_size_pt": 9.0,
                "color": "#0F172A",
            }
        ]
        with tempfile.TemporaryDirectory(prefix="r2_b6_tspan_y_") as td:
            proj = Path(td) / "b6.project"
            compile_figure_v1(ir, proj, backend_tag="vector2d")
            svg_p = proj / "figure_editable.svg"
            base_svg = svg_p.read_text(encoding="utf-8")

            def _inject_ann(snippet: str) -> None:
                if '<g id="layer_annotations">' in base_svg:
                    patched = base_svg.replace('<g id="layer_annotations">', f'<g id="layer_annotations">{snippet}', 1)
                else:
                    patched = base_svg.replace("</svg>", f'<g id="layer_annotations">{snippet}</g></svg>', 1)
                svg_p.write_text(patched, encoding="utf-8")

            # <tspan y="40"> without x continues from end of first "WWW" (~99mm -> ~108mm > 100mm) -> MUST flag!
            _inject_ann(
                '<text id="tspan_y_only_off" x="90" y="30" font-family="Arial" font-size="3.18" fill="#0F172A">'
                'WWW<tspan y="40">WWW</tspan></text>'
            )
            issues_off, _ = audit_publication_compliance(ir, proj, journal_preset="custom")
            self.assertTrue(
                any(i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "tspan_y_only_off" for i in issues_off),
                issues_off,
            )

            # Explicit x="90" y="40" stays inside [90, ~99mm] <= 100mm -> 0 ANNOTATION_OUT_OF_CANVAS!
            _inject_ann(
                '<text id="tspan_xy_ok" x="90" y="30" font-family="Arial" font-size="3.18" fill="#0F172A">'
                'WWW<tspan x="90" y="40">WWW</tspan></text>'
            )
            issues_ok, _ = audit_publication_compliance(ir, proj, journal_preset="custom")
            self.assertEqual(
                [i for i in issues_ok if i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "tspan_xy_ok"],
                [],
                issues_ok,
            )

            # R3 BLOCKING #3: Mixed font sizes before <tspan y="40"> must sum per-segment widths (~91.14mm <= 100mm)
            _inject_ann(
                '<text id="tspan_y_mixed_fs_ok" x="60" y="30" font-family="Arial" font-size="8" fill="#0F172A">'
                'W<tspan font-size="3">WWW</tspan><tspan y="40">WW</tspan></text>'
            )
            issues_mixed, _ = audit_publication_compliance(ir, proj, journal_preset="custom")
            self.assertEqual(
                [
                    i
                    for i in issues_mixed
                    if i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "tspan_y_mixed_fs_ok"
                ],
                [],
                issues_mixed,
            )

            # R4 BLOCKING #3: Script-shifted small tspan must measure with its OWN sp_fs=3 (not parent fs=8 -> ~96.98mm <= 100mm)
            _inject_ann(
                '<text id="tspan_script_own_fs_ok" x="80" y="30" font-family="Arial" font-size="8" fill="#0F172A">'
                '<tspan font-size="3">W</tspan><tspan font-size="3" dy="2">WWW</tspan><tspan y="40" font-size="3">WW</tspan></text>'
            )
            issues_script_fs, _ = audit_publication_compliance(ir, proj, journal_preset="custom")
            self.assertEqual(
                [
                    i
                    for i in issues_script_fs
                    if i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "tspan_script_own_fs_ok"
                ],
                [],
                issues_script_fs,
            )

            # R5 BLOCKING #2a: Adding dx="0.1" on the script-shifted small tspan triggers repositioned branch;
            # must STILL measure with sp_fs=3 (~97.08mm <= 100mm), NOT parent fs=8 (~105.50mm).
            _inject_ann(
                '<text id="tspan_script_dx_own_fs_ok" x="80" y="30" font-family="Arial" font-size="8" fill="#0F172A">'
                '<tspan font-size="3">W</tspan><tspan font-size="3" dy="2" dx="0.1">WWW</tspan><tspan y="40" font-size="3">WW</tspan></text>'
            )
            issues_script_dx, _ = audit_publication_compliance(ir, proj, journal_preset="custom")
            self.assertEqual(
                [
                    i
                    for i in issues_script_dx
                    if i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "tspan_script_dx_own_fs_ok"
                ],
                [],
                issues_script_dx,
            )

            # R5 BLOCKING #2b: Script-shifted small tspan with dy="-3" at y="4" extends above canvas top (~-1.15mm < 0)
            # and MUST trigger ANNOTATION_OUT_OF_CANVAS.
            _inject_ann(
                '<text id="tspan_script_neg_dy_top_clip" x="10" y="4" font-family="Arial" font-size="8" fill="#0F172A">'
                '<tspan font-size="3">W</tspan><tspan font-size="3" dy="-3">W</tspan></text>'
            )
            issues_neg_dy, _ = audit_publication_compliance(ir, proj, journal_preset="custom")
            self.assertTrue(
                any(
                    i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "tspan_script_neg_dy_top_clip"
                    for i in issues_neg_dy
                ),
                issues_neg_dy,
            )

            # R6 BLOCKING #2: Hidden repositioned <tspan y="30" visibility="hidden">X</tspan> moves baseline to y=30
            # for trailing tail "W" (no false ANNOTATION_OUT_OF_CANVAS from prior dy="-4").
            _inject_ann(
                '<text id="tspan_hidden_y30_tail_ok" x="10" y="7.5" font-family="Arial" font-size="8" fill="#0F172A">'
                '<tspan dy="-4" font-size="3">W</tspan><tspan y="30" visibility="hidden">X</tspan>W</text>'
            )
            issues_hidden_tail, _ = audit_publication_compliance(ir, proj, journal_preset="custom")
            self.assertEqual(
                [
                    i
                    for i in issues_hidden_tail
                    if i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "tspan_hidden_y30_tail_ok"
                ],
                [],
                issues_hidden_tail,
            )

            # R6 BLOCKING #3: Relative dx="0.1" on end-anchored <text x="15"> does NOT start a new anchored chunk;
            # combined width (~7.55 + 0.1 + 11.32 = 18.97mm) extends past x=0 -> MUST flag ANNOTATION_OUT_OF_CANVAS!
            _inject_ann(
                '<text id="tspan_end_anchor_dx_clip" x="15" y="20" text-anchor="end" font-family="Arial" font-size="8" fill="#0F172A">'
                'W<tspan dy="2" dx="0.1" font-size="3">WWWW</tspan></text>'
            )
            issues_end_dx, _ = audit_publication_compliance(ir, proj, journal_preset="custom")
            self.assertTrue(
                any(
                    i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "tspan_end_anchor_dx_clip"
                    for i in issues_end_dx
                ),
                issues_end_dx,
            )

    def test_r3_blocker1_script_classification_line_start_dy_native_multiline_mixed_font_and_wrapper(self) -> None:
        """R3 BLOCKING #1: verify line-start dy leak, native A\\n^{13}C & A_{x中}, and wrapper-merged dy script."""
        import copy
        from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg
        from sci_fig.validation.external_review import review_external_figure
        from sci_fig.validation.publication_audit import audit_publication_compliance

        with tempfile.TemporaryDirectory(prefix="r3_b1_scripts_") as td:
            td_p = Path(td)

            # 1a. <tspan y="20" dy="1">B</tspan><tspan dy="-1" font-size="1.4">caption</tspan>
            #     Span 2 returns to body baseline (cur_dy == 0) -> 3.97pt MUST NOT be exempted in ANY auditor!
            leak_svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="60mm" viewBox="0 0 100 60">'
                '<text x="10" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
                '<tspan y="20" dy="1">B</tspan>'
                '<tspan dy="-1" font-size="1.4">caption</tspan>'
                '</text></svg>'
            )
            leak_path = td_p / "leak_y_dy.svg"
            leak_path.write_text(leak_svg, encoding="utf-8")

            insp_leak = inspect_and_sanitize_external_svg(leak_path, "r3_1a")
            cap_runs = [t for t in insp_leak.texts if "caption" in t.content]
            self.assertEqual(len(cap_runs), 1, insp_leak.texts)
            self.assertFalse(cap_runs[0].is_script, f"Returned-to-baseline caption falsely marked script: {cap_runs}")

            rep_leak = review_external_figure(leak_path, journal="acs_double", check_svg_geometry=False)
            self.assertLess(rep_leak["metrics"]["min_font_pt"], 5.0, rep_leak["metrics"])
            self.assertTrue(
                any(f["code"] in ("FONT_TOO_SMALL", "FONT_SIZE_BELOW_FLOOR") for f in rep_leak["findings"]),
                rep_leak["findings"],
            )

            # 1c. Wrapper dy="4.2" + child baseline-shift="sub" (font-size 1.8 under 3.5 -> merged dy=5.08):
            #     MUST remain is_script=True in external_svg AND not trigger FONT_TOO_SMALL in external_review!
            wrap_svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="60mm" viewBox="0 0 100 60">'
                '<text x="20" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
                'Line1<tspan x="20" dy="4.2"><tspan font-size="1.8" baseline-shift="sub">2</tspan>O</tspan>'
                '</text></svg>'
            )
            wrap_path = td_p / "wrap_dy_sub.svg"
            wrap_path.write_text(wrap_svg, encoding="utf-8")
            insp_wrap = inspect_and_sanitize_external_svg(wrap_path, "r3_1c")
            sub_runs = [t for t in insp_wrap.texts if t.content == "2"]
            o_runs = [t for t in insp_wrap.texts if t.content == "O"]
            self.assertEqual(len(sub_runs), 1, insp_wrap.texts)
            self.assertTrue(sub_runs[0].is_script, f"Wrapper-merged subscript lost is_script: {insp_wrap.texts}")
            self.assertEqual(len(o_runs), 1, insp_wrap.texts)
            self.assertFalse(o_runs[0].is_script, f"Trailing O falsely marked script: {insp_wrap.texts}")

            # Also check serialized normalized SVG through standalone external_review
            norm_path = td_p / "wrap_dy_sub_norm.svg"
            insp_wrap.root.set("width", "100mm")
            insp_wrap.root.set("height", "60mm")
            norm_path.write_text(ET.tostring(insp_wrap.root, encoding="unicode"), encoding="utf-8")
            rep_wrap = review_external_figure(norm_path, journal="acs_double", check_svg_geometry=False)
            self.assertGreaterEqual(rep_wrap["metrics"]["min_font_pt"], 9.0, rep_wrap["metrics"])

            # 1b. Native 7pt multiline isotope A\n^{13}C and mixed-font subscript A_{x中}:
            #     5.05pt scripts MUST NOT trigger ACS FONT_SIZE_BELOW_JOURNAL_FLOOR!
            ir = copy.deepcopy(build_chrome_verification_ir())
            ir["layout"]["nodes"][0]["style"]["label_position"] = "none"
            ir["layout"]["overlays"] = [
                {
                    "id": "iso_multiline",
                    "type": "text",
                    "x_mm": 50.0,
                    "y_mm": 20.0,
                    "z_index": 20,
                    "text": "A\n^{13}C",
                    "align": "center",
                    "font_size_pt": 7.0,
                    "color": "#0F172A",
                },
                {
                    "id": "mixed_cjk_sub",
                    "type": "text",
                    "x_mm": 120.0,
                    "y_mm": 20.0,
                    "z_index": 20,
                    "text": "A_{x中}",
                    "align": "center",
                    "font_size_pt": 7.0,
                    "color": "#0F172A",
                },
            ]
            proj = td_p / "native_7pt.project"
            compile_figure_v1(ir, proj, backend_tag="vector2d")
            issues_7pt, metrics_7pt = audit_publication_compliance(ir, proj, journal_preset="acs_double")
            font_errs = [i for i in issues_7pt if i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR"]
            self.assertEqual(font_errs, [], f"Native 7pt scripts falsely triggered ACS font floor: {font_errs}")
            self.assertGreaterEqual(metrics_7pt["min_rendered_font_pt"], 6.9, metrics_7pt)

            # Confirm 1a leak ALSO caught inside publication_audit when injected into figure_editable.svg
            svg_p = proj / "figure_editable.svg"
            base_svg = svg_p.read_text(encoding="utf-8")
            svg_p.write_text(
                base_svg.replace(
                    "</svg>",
                    '<text id="leak_y_dy" x="10" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    '<tspan y="20" dy="1">B</tspan><tspan dy="-1" font-size="1.4">caption</tspan></text></svg>',
                    1,
                ),
                encoding="utf-8",
            )
            issues_leak, _ = audit_publication_compliance(ir, proj, journal_preset="acs_double")
            self.assertTrue(
                any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in issues_leak),
                issues_leak,
            )

    def test_r4_blocker1_and_blocker4_inherited_body_dy_hidden_reset_and_css_comment_apostrophe(self) -> None:
        """R4 BLOCKING #1 & #4: inherited body dy, display:none reset sibling, and CSS comment apostrophe."""
        import copy
        from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg
        from sci_fig.validation.external_review import review_external_figure
        from sci_fig.validation.publication_audit import audit_publication_compliance

        with tempfile.TemporaryDirectory(prefix="r4_b1_b4_") as td:
            td_p = Path(td)
            cases = [
                (
                    "inherited_body_dy_no_script",
                    '<text x="10" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    '<tspan y="20" dy="1">B</tspan><tspan font-size="1.4">caption</tspan></text>',
                ),
                (
                    "hidden_display_none_reset_sibling",
                    '<text x="10" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    '<tspan x="10" dy="10" font-size="1.4">caption</tspan>'
                    '<tspan dy="-1" display="none">X</tspan></text>',
                ),
                (
                    "css_comment_apostrophe_hides_font_size",
                    '<text x="10" y="20" font-family="Arial" font-size="3.5" '
                    'style="fill:#000 /* don\'t scale */;font-size:1.4px">caption</text>',
                ),
                (
                    "r5_b1_hidden_visibility_repositioned_breaks_line",
                    '<text x="10" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    '<tspan x="10" dy="10" font-size="1.4">caption</tspan>'
                    '<tspan y="50" visibility="hidden">X</tspan>'
                    '<tspan dy="-1">B</tspan></text>',
                ),
                (
                    "r5_b1_hidden_opacity0_repositioned_breaks_line",
                    '<text x="10" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    '<tspan x="10" dy="10" font-size="1.4">caption</tspan>'
                    '<tspan y="50" opacity="0">X</tspan>'
                    '<tspan dy="-1">B</tspan></text>',
                ),
                (
                    "r5_b1_hidden_repositioned_clears_active_script",
                    '<text x="10" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    '<tspan dy="0.8" font-size="2">2</tspan>'
                    '<tspan y="50" visibility="hidden">X</tspan>'
                    '<tspan font-size="1.4">caption</tspan></text>',
                ),
                (
                    "r5_b3_css_unquoted_url_slash_star_preserves_font_size",
                    '<defs><linearGradient id="a/*b"><stop offset="0%" stop-color="#000"/></linearGradient></defs>'
                    '<text x="10" y="20" font-family="Arial" font-size="3.5" '
                    'style="fill:url(#a/*b) #000;font-size:1.4px">caption</text>',
                ),
                (
                    "r6_b1a_invisible_opacity0_own_em_dy_return_to_baseline",
                    '<text x="10" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    '<tspan opacity="0" font-size="1" dy="-0.2em">X</tspan>'
                    '<tspan font-size="1.4" dy="0.2">caption</tspan></text>',
                ),
                (
                    "r6_b1c_hidden_wrapper_nested_y50_breaks_line",
                    '<text x="10" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
                    '<tspan x="10" dy="10" font-size="1.4">caption</tspan>'
                    '<tspan visibility="hidden"><tspan y="50">X</tspan></tspan>'
                    '<tspan dy="-1">B</tspan></text>',
                ),
            ]

            ir = copy.deepcopy(build_chrome_verification_ir())
            ir["layout"]["nodes"][0]["style"]["label_position"] = "none"
            proj = td_p / "r4_audit.project"
            compile_figure_v1(ir, proj, backend_tag="vector2d")
            svg_p = proj / "figure_editable.svg"
            base_svg = svg_p.read_text(encoding="utf-8")

            for name, snippet in cases:
                with self.subTest(case=name):
                    case_svg = (
                        '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="60mm" viewBox="0 0 100 60">'
                        f'{snippet}</svg>'
                    )
                    p = td_p / f"{name}.svg"
                    p.write_text(case_svg, encoding="utf-8")

                    # 1. external_svg (for non-comment cases or all cases)
                    insp = inspect_and_sanitize_external_svg(p, f"r4_{name}")
                    cap = [t for t in insp.texts if "caption" in t.content]
                    self.assertEqual(len(cap), 1, insp.texts)
                    self.assertFalse(cap[0].is_script, f"{name}: external_svg marked caption as script: {cap}")
                    self.assertLess(cap[0].font_size_user, 2.0, f"{name}: external_svg missed 1.4 font size: {cap}")

                    # 2. external_review
                    rep = review_external_figure(p, journal="acs_double", check_svg_geometry=False)
                    self.assertLess(rep["metrics"]["min_font_pt"], 5.0, f"{name}: {rep['metrics']}")

                    # 3. publication_audit
                    svg_p.write_text(
                        base_svg.replace("</svg>", f'<g id="r4_{name}">{snippet}</g></svg>', 1),
                        encoding="utf-8",
                    )
                    issues, metrics = audit_publication_compliance(ir, proj, journal_preset="acs_double")
                    self.assertTrue(
                        any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" for i in issues),
                        f"{name}: publication_audit missed 3.97pt caption (min={metrics.get('min_rendered_font_pt')}): {issues}",
                    )

    def test_r5_suggestion1_reset_lookahead_linear_complexity(self) -> None:
        """R5 Suggestion #1: 128 consecutive hidden small tspans must inspect siblings in O(N), not O(N^2)."""
        from unittest.mock import patch
        import sci_fig.backends.external_svg as ext_svg

        spans = "".join(
            f'<tspan x="10" y="{10 + i * 2}" dy="1" font-size="1.4" visibility="hidden">H{i}</tspan>'
            for i in range(128)
        )
        unpos_spans = "".join(
            '<tspan dy="0" font-size="1.4" visibility="hidden">U</tspan>'
            for _ in range(128)
        )
        root = ET.fromstring(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 300">'
            f'<text x="10" y="10" font-size="3.5">{spans}{unpos_spans}</text></svg>'
        )
        text_el = root.find("{http://www.w3.org/2000/svg}text")
        assert text_el is not None
        children = list(text_el)
        dy_state: dict = {"cur_dy": 0.0, "active_script": 0.0}

        calls = 0
        orig_hidden = ext_svg._is_el_hidden_for_reset

        def counted_hidden(el: ET.Element) -> bool:
            nonlocal calls
            calls += 1
            return orig_hidden(el)

        with patch.object(ext_svg, "_is_el_hidden_for_reset", side_effect=counted_hidden):
            for idx, ch in enumerate(children):
                ext_svg.classify_svg_script_tspan(
                    "tspan",
                    ch,
                    3.5,
                    1.4,
                    vb_h=300.0,
                    dy_state=dy_state,
                    following_siblings=children,
                    sibling_start_idx=idx + 1,
                )

        # Strict O(N): 256 siblings must not trigger O(N^2) (~32,640) hidden checks
        self.assertLessEqual(calls, len(children) * 4, f"Lookahead regressed to quadratic: {calls} checks for {len(children)} spans")

        # Also test visible small-dy candidates with cached single reverse-table build (R6 Suggestion #1)
        vis_spans = "".join(
            f'<tspan x="10" y="{10 + i * 2}" dy="1" font-size="1.4">V{i}</tspan>'
            f'<tspan dy="0" font-size="1.4" visibility="hidden">H{i}</tspan>'
            for i in range(64)
        )
        root2 = ET.fromstring(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 300">'
            f'<text x="10" y="10" font-size="3.5">{vis_spans}</text></svg>'
        )
        text_el2 = root2.find("{http://www.w3.org/2000/svg}text")
        assert text_el2 is not None
        children2 = list(text_el2)
        dy_state2: dict = {"cur_dy": 0.0, "active_script": 0.0}
        table_builds = 0
        hidden_calls2 = 0
        orig_build = ext_svg._build_same_line_reset_table

        def counted_build(*args, **kwargs):
            nonlocal table_builds
            table_builds += 1
            return orig_build(*args, **kwargs)

        def counted_hidden2(el: ET.Element) -> bool:
            nonlocal hidden_calls2
            hidden_calls2 += 1
            return orig_hidden(el)

        with patch.object(ext_svg, "_build_same_line_reset_table", side_effect=counted_build), \
             patch.object(ext_svg, "_is_el_hidden_for_reset", side_effect=counted_hidden2):
            for idx, ch in enumerate(children2):
                ext_svg.classify_svg_script_tspan(
                    "tspan",
                    ch,
                    3.5,
                    1.4,
                    vb_h=300.0,
                    dy_state=dy_state2,
                    following_siblings=children2,
                    sibling_start_idx=idx + 1,
                    el_is_invisible=(ch.get("visibility") == "hidden"),
                )
        self.assertEqual(table_builds, 1, f"Reset table built {table_builds} times instead of once")
        self.assertLessEqual(hidden_calls2, len(children2) * 2, f"Hidden checks exceeded O(N): {hidden_calls2}")

    def test_r6_blocker1b_unpositioned_invisible_span_preserves_active_script(self) -> None:
        """R6 BLOCKING #1b: unpositioned, zero-dy invisible span between active superscripts preserves active_script."""
        import copy
        from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg
        from sci_fig.validation.external_review import review_external_figure
        from sci_fig.validation.publication_audit import audit_publication_compliance

        snippet = (
            '<text x="10" y="20" font-family="Arial" font-size="3.5" fill="#0F172A">'
            'A<tspan dy="-1" font-size="1.4">1</tspan>'
            '<tspan opacity="0">X</tspan>'
            '<tspan font-size="1.4">2</tspan>'
            '<tspan dy="1">B</tspan></text>'
        )
        with tempfile.TemporaryDirectory(prefix="r6_b1b_") as td:
            td_p = Path(td)
            p = td_p / "active_script_inv.svg"
            p.write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="60mm" viewBox="0 0 100 60">{snippet}</svg>',
                encoding="utf-8",
            )
            insp = inspect_and_sanitize_external_svg(p, "r6_b1b")
            two_runs = [t for t in insp.texts if t.content == "2"]
            self.assertEqual(len(two_runs), 1, insp.texts)
            self.assertTrue(two_runs[0].is_script, f"external_svg dropped active_script across opacity=0 span: {insp.texts}")

            rep = review_external_figure(p, journal="acs_double", check_svg_geometry=False)
            self.assertGreaterEqual(rep["metrics"]["min_font_pt"], 9.0, rep["metrics"])

            ir = copy.deepcopy(build_chrome_verification_ir())
            ir["layout"]["nodes"][0]["style"]["label_position"] = "none"
            proj = td_p / "r6_b1b.project"
            compile_figure_v1(ir, proj, backend_tag="vector2d")
            svg_p = proj / "figure_editable.svg"
            svg_p.write_text(svg_p.read_text(encoding="utf-8").replace("</svg>", f"{snippet}</svg>", 1), encoding="utf-8")
            issues, _ = audit_publication_compliance(ir, proj, journal_preset="acs_double")
            self.assertEqual(
                [i for i in issues if i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR"],
                [],
                issues,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
