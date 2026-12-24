"""Regression guard tests for Adobe Illustrator SVG 1.1 compatibility.

Verifies that SciDrawing exports (`figure_editable.svg`) avoid SVG 2.0 / CSS
constructs broken in Adobe Illustrator 2025:
  1. Zero `<marker>`, `marker-start`/`marker-end`, or `orient="auto-start-reverse"`;
     all arrows render retracted shafts + explicit `<polygon>` arrowheads inside `<g>`.
  2. Zero `paint-order="stroke"`; halo labels emit dual-layer `<text>` (white stroke
     layer underneath + solid foreground layer on top) inside `<g>`.
  3. Zero comma-separated or quoted `font-family` stacks; bilingual text splits
     Latin/digits vs CJK runs into single-font `<tspan>` elements, and sub/superscripts
     use standard SVG 1.1 numeric `dy` with exact baseline reset (zero `baseline-shift`).
  4. Semantic layer routing: overlay arrows/dividers -> `layer_connectors`,
     callouts/rings/boxes -> `layer_annotations`, text labels -> `layer_labels`,
     legends/colorbars -> `layer_legend` (never dumped into `layer_3d_or_2d_assets`).
"""
from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml
from PIL import Image

from sci_fig.asset_specs import asset_to_ir
from sci_fig.compositor.chem_text import ALLOWED_FONT_FAMILIES
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.flow_specs import flow_to_ir, load_flow_spec
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.external_review import review_external_figure
from sci_fig.validation.critique import audit_figure_project


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def assert_illustrator_svg11_clean(svg_text: str, *, expect_arrows: int = 0) -> ET.Element:
    """Assert strict SVG 1.1 Adobe Illustrator compatibility on an SVG document string."""
    if "paint-order" in svg_text:
        raise AssertionError("Disallowed SVG 2.0/CSS 'paint-order' found in SVG")
    if "auto-start-reverse" in svg_text:
        raise AssertionError("Disallowed SVG 2.0 'auto-start-reverse' found in SVG")
    if "baseline-shift" in svg_text:
        raise AssertionError("Disallowed 'baseline-shift' found in SVG; use numeric dy with reset")

    root = ET.fromstring(svg_text)

    markers = [el for el in root.iter() if _local(el.tag) == "marker"]
    if markers:
        raise AssertionError(f"Disallowed <marker> elements found: {[m.get('id') for m in markers]}")

    for el in root.iter():
        for attr in ("marker-start", "marker-mid", "marker-end", "paint-order", "baseline-shift"):
            if el.get(attr) is not None:
                raise AssertionError(f"Disallowed attribute {attr!r} on <{_local(el.tag)} id={el.get('id')!r}>")
        ff = el.get("font-family")
        if ff is not None:
            if "," in ff or "'" in ff or '"' in ff:
                raise AssertionError(f"Non-Illustrator font-family stack {ff!r} on <{_local(el.tag)}>")
            if ff not in ALLOWED_FONT_FAMILIES:
                raise AssertionError(f"Unknown font-family {ff!r} not in ALLOWED_FONT_FAMILIES")

    arrow_groups = [el for el in root.iter() if _local(el.tag) == "g" and el.get("data-arrow") == "true"]
    if len(arrow_groups) < expect_arrows:
        raise AssertionError(f"Expected at least {expect_arrows} explicit vector arrow groups, found {len(arrow_groups)}")

    for ag in arrow_groups:
        shafts = [ch for ch in ag if _local(ch.tag) in ("line", "path", "polyline")]
        heads = [
            ch for ch in ag
            if _local(ch.tag) in ("polygon", "path") and ch.get("data-arrowhead") in ("start", "end")
        ]
        if not shafts or not heads:
            raise AssertionError(
                f"Arrow group <g id={ag.get('id')!r}> must contain both shaft and explicit vector arrowhead"
            )
        # Verify straight arrow shaft is retracted behind arrowhead tip (never pierces tip)
        if len(shafts) == 1 and _local(shafts[0].tag) == "line":
            ln = shafts[0]
            sx1, sy1 = float(ln.get("x1")), float(ln.get("y1"))
            sx2, sy2 = float(ln.get("x2")), float(ln.get("y2"))
            for hd in heads:
                tip_x, tip_y = map(float, hd.get("points").split()[0].split(","))
                role = hd.get("data-arrowhead")
                end_x, end_y = (sx2, sy2) if role == "end" else (sx1, sy1)
                dist = math.hypot(tip_x - end_x, tip_y - end_y)
                if dist <= 0.05:
                    raise AssertionError(
                        f"Arrow shaft in <g id={ag.get('id')!r}> was not retracted behind {role} tip (dist={dist:.3f})"
                    )

    # Verify every dual-layer halo group has stroke-only white <text> behind solid foreground <text>
    for hg in (el for el in root.iter() if _local(el.tag) == "g" and el.get("data-text-halo") == "true"):
        texts = [ch for ch in hg if _local(ch.tag) == "text"]
        if len(texts) != 2:
            raise AssertionError(f"Halo group <g id={hg.get('id')!r}> must have 2 <text> layers, found {len(texts)}")
        bg_t, fg_t = texts
        if bg_t.get("fill") != "none" or not bg_t.get("stroke") or bg_t.get("stroke") == "none":
            raise AssertionError(f"Halo background <text> in {hg.get('id')!r} must be stroke-only (fill='none')")
        if fg_t.get("stroke") != "none" or not fg_t.get("fill") or fg_t.get("fill") == "none":
            raise AssertionError(f"Halo foreground <text> in {hg.get('id')!r} must be solid fill with stroke='none'")
        if "".join(bg_t.itertext()) != "".join(fg_t.itertext()):
            raise AssertionError(f"Halo text mismatch in {hg.get('id')!r}")

    # Verify sub/super dy polarity and baseline reset on every <text>
    for t in (el for el in root.iter() if _local(el.tag) == "text"):
        cur_dy = 0.0
        for sp in t:
            if _local(sp.tag) != "tspan":
                continue
            if sp.get("x") is not None and sp.get("y") is not None:
                cur_dy = 0.0
            dy_val = float(sp.get("dy", "0") or "0")
            cur_dy = round(cur_dy + dy_val, 2)
            script = sp.get("data-script")
            if script == "sub" and cur_dy <= 0:
                raise AssertionError(f"Subscript tspan {sp.text!r} must shift downward (cur_dy={cur_dy})")
            if script == "super" and cur_dy >= 0:
                raise AssertionError(f"Superscript tspan {sp.text!r} must shift upward (cur_dy={cur_dy})")
            if script is None and abs(cur_dy) > 0.02:
                raise AssertionError(f"Normal tspan {sp.text!r} failed to reset baseline dy (cur_dy={cur_dy})")

    return root


def _make_bilingual_fe_n4_flow(base: Path) -> Path:
    """Create a portable bilingual Fe-N4/C CO2RR free_canvas flow mirroring the real demo."""
    assets = base / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    # High-DPI synthetic assets (>= 300 ppi at target print sizes)
    Image.new("RGBA", (1000, 515), (244, 248, 250, 255)).save(assets / "hero_3d.png", dpi=(300, 300))
    Image.new("RGB", (400, 400), (24, 34, 46)).save(assets / "haadf_stem.tif", dpi=(300, 300))
    Image.new("RGB", (1050, 840), (255, 255, 255)).save(assets / "gibbs_plot.tif", dpi=(300, 300))

    flow = {
        "layout": "free_canvas",
        "title": "Fe-N4/C 电催化 CO2 还原配位微环境与反应路径",
        "canvas": [183.0, 81.5],
        "style": "flat",
        "font_family": "Times New Roman",
        "cjk_font_family": "SimSun",
        "steps": [
            {
                "id": "hero_3d_mechanism",
                "unit": "mm",
                "x": 16.0, "y": 18.0, "w": 78.0, "h": 40.15, "z_index": 1,
                "chrome": "none", "label_position": "none",
                "asset": {"model": "image", "image_file": "assets/hero_3d.png", "source_kind": "render_3d", "evidence_type": "schematic", "fit": "contain"},
            },
            {
                "id": "haadf_stem_loupe",
                "unit": "mm",
                "x": 4.2, "y": 55.2, "w": 20.5, "h": 20.5, "z_index": 5,
                "chrome": "none", "label_position": "none",
                "asset": {"model": "photo", "image_file": "assets/haadf_stem.tif", "source_kind": "microscope", "evidence_type": "schematic", "fit": "cover", "clip": "circle", "border_color": "#0E7C7B", "border_width_pt": 1.4},
            },
            {
                "id": "gibbs_free_energy",
                "unit": "mm",
                "x": 99.0, "y": 11.5, "w": 80.0, "h": 64.2, "z_index": 2,
                "chrome": "none", "label_position": "none",
                "asset": {"model": "image", "image_file": "assets/gibbs_plot.tif", "source_kind": "external_figure", "evidence_type": "schematic", "fit": "contain"},
            },
        ],
        "overlays": [
            {"id": "panel_divider", "type": "divider", "unit": "mm", "z_index": 3, "from": [96.8, 11.5], "to": [96.8, 75.7], "color": "#E2E8F0", "width_pt": 0.6},
            {"id": "label_panel_a", "type": "text", "unit": "mm", "z_index": 25, "pos": [4.2, 4.4], "align": "left", "text": "a", "font_size_pt": 10.0, "bold": True, "color": "#1D283D"},
            {"id": "title_panel_a", "type": "text", "unit": "mm", "z_index": 25, "pos": [8.8, 4.6], "align": "left", "text": "Fe–N_{4}/C 单原子电催化 CO_{2} 还原机理", "font_size_pt": 8.2, "bold": True, "color": "#1D283D"},
            {"id": "label_panel_c", "type": "text", "unit": "mm", "z_index": 25, "pos": [99.2, 4.4], "align": "left", "text": "c", "font_size_pt": 10.0, "bold": True, "color": "#1D283D"},
            {"id": "title_panel_c", "type": "text", "unit": "mm", "z_index": 25, "pos": [103.8, 4.6], "align": "left", "text": "CO_{2} 还原吉布斯自由能路径", "font_size_pt": 8.2, "bold": True, "color": "#1D283D"},
            {"id": "stage_co2", "type": "text", "unit": "mm", "z_index": 22, "pos": [29.0, 12.6], "align": "center", "text": "CO_{2}(g) 吸附活化", "font_size_pt": 7.4, "bold": True, "color": "#1D283D", "halo": True},
            {"id": "stage_cooh", "type": "text", "unit": "mm", "z_index": 22, "pos": [55.1, 12.6], "align": "center", "text": "*COOH 关键中间体", "font_size_pt": 7.4, "bold": True, "color": "#0E7C7B", "halo": True},
            {"id": "stage_co", "type": "text", "unit": "mm", "z_index": 22, "pos": [80.5, 12.6], "align": "center", "text": "CO(g) 脱附", "font_size_pt": 7.4, "bold": True, "color": "#1D283D", "halo": True},
            {"id": "arrow_co2_to_cooh", "type": "arrow", "unit": "mm", "z_index": 20, "from": [39.0, 23.6], "to": [46.8, 28.4], "bend_mm": -2.6, "color": "#0E7C7B", "width_pt": 1.15, "head_size": 2.1},
            {"id": "label_step1_pcet", "type": "text", "unit": "mm", "z_index": 24, "pos": [43.8, 19.6], "align": "center", "text": "+ H^{+} + e^{-}", "font_size_pt": 7.0, "bold": False, "color": "#1D283D", "halo": True},
            {"id": "arrow_cooh_to_co", "type": "arrow", "unit": "mm", "z_index": 20, "from": [64.6, 27.6], "to": [74.2, 24.8], "bend_mm": -2.4, "color": "#0E7C7B", "width_pt": 1.15, "head_size": 2.1},
            {"id": "label_step2_pcet", "type": "text", "unit": "mm", "z_index": 24, "pos": [67.2, 17.5], "align": "center", "text": "+ H^{+} + e^{-}\n−H_{2}O", "font_size_pt": 7.0, "bold": False, "color": "#1D283D", "line_spacing": 1.14, "halo": True},
            {"id": "fe_site_ring", "type": "ring", "unit": "mm", "z_index": 15, "pos": [55.1, 44.5], "r": 3.1, "color": "#0E7C7B", "width_pt": 0.95, "dashed": True, "fill_opacity": 0.0},
            {"id": "loupe_leader_arrow", "type": "arrow", "unit": "mm", "z_index": 18, "from": [22.8, 59.1], "to": [52.2, 45.8], "color": "#0E7C7B", "width_pt": 0.85, "head_size": 1.7},
            {"id": "label_panel_b", "type": "text", "unit": "mm", "z_index": 25, "pos": [4.2, 52.0], "align": "left", "text": "b", "font_size_pt": 10.0, "bold": True, "color": "#1D283D", "halo": True},
            {"id": "caption_loupe_b", "type": "text", "unit": "mm", "z_index": 24, "pos": [26.2, 62.2], "align": "left", "text": "球差电镜单原子分散示意\n(HAADF-STEM)", "font_size_pt": 7.0, "bold": False, "color": "#1D283D", "line_spacing": 1.18, "halo": True},
            {"id": "callout_fen4_site", "type": "elbow_callout", "unit": "mm", "z_index": 22, "target": [63.6, 45.3], "elbow": [67.8, 62.2], "end": [70.2, 62.2], "side": "right", "text": "Fe–N_{4} 平面配位\n活性中心", "font_size_pt": 7.0, "bold": True, "color": "#0E7C7B", "width_pt": 0.85, "dot": True, "halo": True},
            {
                "id": "atom_legend", "type": "legend", "unit": "mm", "z_index": 22,
                "pos": [26.2, 70.4], "direction": "horizontal", "font_size_pt": 7.0,
                "bg_color": "#FFFFFF", "bg_opacity": 0.92, "border_color": "#CBD5E1", "corner_radius_mm": 1.2,
                "entries": [
                    {"label": "Fe铁", "kind": "circle", "color": "#DF7A28", "fill": "#DF7A28"},
                    {"label": "N氮", "kind": "circle", "color": "#0E7C7B", "fill": "#0E7C7B"},
                    {"label": "C碳", "kind": "circle", "color": "#546275", "fill": "#546275"},
                    {"label": "O氧", "kind": "circle", "color": "#CC3D3D", "fill": "#CC3D3D"},
                    {"label": "H氢", "kind": "circle", "color": "#94A3B8", "fill": "#F1F5F9"},
                ],
            },
        ],
    }
    flow_path = base / "fe_n4_co2rr_flow.yaml"
    flow_path.write_text(yaml.safe_dump(flow, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return flow_path


class IllustratorSvg11CompatTests(unittest.TestCase):
    def test_guard_rejects_legacy_svg20_constructs(self):
        """Ensure our guard catches all four historical Illustrator-breaking regressions."""
        legacy_cases = [
            '<svg xmlns="http://www.w3.org/2000/svg"><text paint-order="stroke" font-family="Arial">X</text></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg"><defs><marker id="m" orient="auto-start-reverse"/></defs></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg"><text font-family="Arial"><tspan baseline-shift="sub">2</tspan></text></svg>',
            """<svg xmlns="http://www.w3.org/2000/svg"><text font-family="'Times New Roman', 'SimSun', serif">CO2</text></svg>""",
        ]
        for bad_svg in legacy_cases:
            with self.assertRaises(AssertionError, msg=f"Guard failed to reject: {bad_svg}"):
                assert_illustrator_svg11_clean(bad_svg)

    def test_bilingual_fe_n4_free_canvas_svg11_layers_and_review(self):
        with tempfile.TemporaryDirectory(prefix="scidrawing_ai_svg11_") as td:
            root_dir = Path(td)
            flow_path = _make_bilingual_fe_n4_flow(root_dir)
            out_dir = root_dir / "out.project"
            ir = flow_to_ir(load_flow_spec(flow_path), flow_path, data_dir=root_dir)
            self.assertEqual(validate_ir_v1(ir, base_dir=root_dir), [])
            res = compile_figure_v1(
                ir, out_dir, backend_tag="vector2d", render_params={"quality": "publication"}, base_dir=root_dir
            )
            svg_path = Path(res["svg_path"])
            svg_text = svg_path.read_text(encoding="utf-8")
            svg_root = assert_illustrator_svg11_clean(svg_text, expect_arrows=3)

            # Verify semantic layer placement (overlays must NOT be dumped into layer_3d_or_2d_assets)
            layers = {el.get("id"): el for el in svg_root if _local(el.tag) == "g" and el.get("id")}
            asset_ids = {el.get("id") for el in layers["layer_3d_or_2d_assets"].iter() if el.get("id")}
            conn_ids = {el.get("id") for el in layers["layer_connectors"].iter() if el.get("id")}
            ann_ids = {el.get("id") for el in layers["layer_annotations"].iter() if el.get("id")}
            label_ids = {el.get("id") for el in layers["layer_labels"].iter() if el.get("id")}
            legend_ids = {el.get("id") for el in layers["layer_legend"].iter() if el.get("id")}

            self.assertTrue({"panel_divider", "loupe_leader_arrow", "arrow_co2_to_cooh", "arrow_cooh_to_co"}.issubset(conn_ids))
            self.assertTrue({"fe_site_ring", "callout_fen4_site", "callout_fen4_site_text"}.issubset(ann_ids))
            self.assertTrue({"label_panel_a", "title_panel_a", "stage_co2", "label_step1_pcet", "caption_loupe_b"}.issubset(label_ids))
            self.assertTrue({"atom_legend_bg", "atom_legend_key0", "atom_legend_label0"}.issubset(legend_ids))
            self.assertFalse(asset_ids & {"arrow_co2_to_cooh", "stage_co2", "callout_fen4_site", "atom_legend_bg"})

            # Verify bilingual script splitting on mixed title
            title_a = layers["layer_labels"].find(".//*[@id='title_panel_a']")
            self.assertIsNotNone(title_a)
            title_spans = [(sp.text, sp.get("font-family")) for sp in title_a if _local(sp.tag) == "tspan"]
            self.assertIn(("Fe–N", "Times New Roman"), title_spans)
            self.assertIn(("4", "Times New Roman"), title_spans)
            self.assertTrue(any("单原子电催化" in (txt or "") and ff == "SimSun" for txt, ff in title_spans))
            self.assertTrue(any("还原机理" in (txt or "") and ff == "SimSun" for txt, ff in title_spans))

            # Verify publication audit and independent review both pass cleanly
            audit = audit_figure_project(out_dir, journal_preset="nature_double", base_dir=root_dir)
            self.assertEqual(audit["summary"]["errors"], 0, audit["issues"])
            self.assertEqual(audit["summary"]["warnings"], 0, audit["issues"])

            svg_review = review_external_figure(svg_path, journal="nature_double")
            self.assertEqual(svg_review["status"], "PASS", svg_review["findings"])
            self.assertEqual(svg_review["findings"], [])
            self.assertEqual(svg_review["metrics"]["fonts"], ["SimSun", "Times New Roman"])

            pptx_review = review_external_figure(Path(res["pptx_path"]), journal="nature_double")
            self.assertEqual(pptx_review["status"], "PASS", pptx_review["findings"])
            self.assertEqual(pptx_review["findings"], [])

    def test_builtin_plots_and_connectors_emit_svg11_vector_arrows(self):
        """Verify physics_plots (delta_callout), catalytic_cycle, and mechanism connectors have zero markers."""
        with tempfile.TemporaryDirectory(prefix="scidrawing_ai_plots_") as td:
            root_dir = Path(td)
            spec_dummy = root_dir / "spec.yaml"
            spec_dummy.write_text("model: energy_profile\n", encoding="utf-8")

            # 1. energy_profile with bidirectional delta_callout (formerly orient="auto-start-reverse")
            ir_ep = asset_to_ir(
                {
                    "model": "energy_profile",
                    "style": "flat",
                    "states": ["CO_{2}+*", "*COOH", "*CO", "CO+*"],
                    "pathways": [
                        {"label": "Fe–N_{4}/C", "values": [0.0, 0.48, 0.18, 0.12], "color": "#0E7C7B"},
                        {"label": "N-C", "values": [0.0, 1.32, 0.56, 0.12], "color": "#C0392B", "dashed": True},
                    ],
                },
                spec_dummy,
            )
            ir_ep["geometry_nodes"][0]["params"]["delta_callout"] = {
                "state_index": 1, "prefix": "ΔΔG", "color": "#0E7C7B"
            }
            res_ep = compile_figure_v1(ir_ep, root_dir / "ep.project", backend_tag="vector2d")
            assert_illustrator_svg11_clean(Path(res_ep["svg_path"]).read_text(encoding="utf-8"), expect_arrows=1)

            # 2. band_alignment + catalytic_cycle
            for name, spec in (
                ("band", {"model": "band_alignment", "style": "flat"}),
                (
                    "cat",
                    {
                        "model": "catalytic_cycle",
                        "style": "flat",
                        "steps": [
                            {"label": "CO_{2}*", "adsorbate": "co", "reversible": True},
                            {"label": "*COOH", "adsorbate": "cooh"},
                            {"label": "*CO", "adsorbate": "bare"},
                        ],
                    },
                ),
            ):
                ir_m = asset_to_ir(spec, spec_dummy)
                res_m = compile_figure_v1(ir_m, root_dir / f"{name}.project", backend_tag="vector2d")
                assert_illustrator_svg11_clean(Path(res_m["svg_path"]).read_text(encoding="utf-8"), expect_arrows=1)

            # 3. mechanism_canvas connectors (curved, elbow, reversible)
            mech_path = root_dir / "mech.yaml"
            mech_path.write_text(
                yaml.safe_dump(
                    {
                        "title": "Mechanism connectors",
                        "style": "flat",
                        "layout": "mechanism_canvas",
                        "canvas": [160, 95],
                        "steps": [
                            {"id": "a", "asset": {"model": "molecule", "style": "flat", "smiles": "O=C=O"}, "x": 0.05, "y": 0.12, "w": 0.22, "h": 0.26},
                            {"id": "b", "asset": {"model": "molecule", "style": "flat", "smiles": "O=CO"}, "x": 0.68, "y": 0.12, "w": 0.22, "h": 0.26},
                            {"id": "c", "asset": {"model": "molecule", "style": "flat", "smiles": "O"}, "x": 0.68, "y": 0.60, "w": 0.22, "h": 0.26},
                        ],
                        "connections": [
                            {"from": "a", "to": "b", "style": "curved_arrow", "bend_mm": -8},
                            {"from": "b", "to": "c", "style": "elbow_arrow"},
                            {"from": "c", "to": "a", "style": "reversible_arrow"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            ir_mech = flow_to_ir(load_flow_spec(mech_path), mech_path)
            res_mech = compile_figure_v1(ir_mech, root_dir / "mech.project", backend_tag="vector2d")
            assert_illustrator_svg11_clean(Path(res_mech["svg_path"]).read_text(encoding="utf-8"), expect_arrows=4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
