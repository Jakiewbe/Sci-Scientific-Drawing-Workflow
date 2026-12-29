"""Tests for Chromium CDP real-glyph SVG geometry QA guard and validation hooks."""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import psutil
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from sci_fig.backends.capabilities import find_chrome_bin
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.export.chrome_session import (
    ChromeSessionUnavailable,
    _JsEvalError,
    get_preview_chrome,
    shutdown_preview_chrome,
)
from sci_fig.flow_specs import compile_flow_spec, flow_to_ir, load_flow_spec
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.external_review import review_external_figure
from sci_fig.validation.publication_audit import audit_publication_compliance
from sci_fig.validation.svg_bbox_guard import (
    audit_svg_geometry,
    measure_svg_text_geometry,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_IR = ROOT / "examples" / "fe3o4_lif_multiscale.figure.json"


def _svg_wrap(body: str, w_mm: float = 120.0, h_mm: float = 60.0) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w_mm}mm" height="{h_mm}mm" '
        f'viewBox="0 0 {w_mm} {h_mm}">'
        f'<rect x="0" y="0" width="{w_mm}" height="{h_mm}" fill="#FFFFFF"/>'
        f"{body}"
        "</svg>"
    )


def _make_dummy_render(res: int = 512):
    def _fn(group, obj_map, entity_map, evidence_map, colors, out_png: Path):
        out_png.parent.mkdir(parents=True, exist_ok=True)
        arr = np.zeros((res, res, 4), dtype=np.uint8)
        m = res // 4
        arr[m : res - m, m : res - m, :] = [128, 128, 128, 255]
        Image.fromarray(arr, "RGBA").save(out_png, pnginfo=PngInfo())
        return {
            "mesh": {"members_count": len(group["member_object_ids"]), "vertices": 100, "faces": 50},
            "render": {"engine": "dummy", "exit_code": 0},
        }

    return _fn


class SvgBboxGuardTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls) -> None:
        shutdown_preview_chrome()

    def _require_chrome(self) -> Path:
        chrome = find_chrome_bin()
        if chrome is None:
            self.skipTest("Chrome/Edge binary not available on host")
        return chrome

    # ------------------------------------------------------------------
    # Mandatory historical-bug RED tests (must catch every defect)
    # ------------------------------------------------------------------
    def test_red_1_subscript_gp_protruding_out_of_bg_box(self) -> None:
        """Historical bug #1: subscript g_p poking below its *_bg border box."""
        self._require_chrome()
        svg = _svg_wrap(
            '<rect id="lbl_gp_bg" x="15" y="12" width="14" height="3.6" '
            'fill="#F8FAFC" stroke="#334155" stroke-width="0.25"/>'
            '<text id="lbl_gp" x="22" y="14.9" text-anchor="middle" '
            'font-family="Arial" font-size="3.18" fill="#0F172A">'
            '<tspan>g</tspan>'
            '<tspan font-size="2.29" data-script="sub" dy="0.79">p</tspan>'
            '</text>'
        )
        rep = audit_svg_geometry(svg)
        self.assertTrue(rep["available"])
        self.assertTrue(rep["checked"])
        self.assertEqual(rep["container_pairs"], 1)
        ovfs = [f for f in rep["findings"] if f["code"] == "SVG_TEXT_OVERFLOWS_CONTAINER"]
        self.assertEqual(len(ovfs), 1, rep["findings"])
        self.assertEqual(ovfs[0]["target_id"], "lbl_gp")
        self.assertEqual(ovfs[0]["details"]["container_id"], "lbl_gp_bg")
        self.assertIn("bottom", ovfs[0]["details"]["protrusion_mm"])
        self.assertGreater(ovfs[0]["details"]["protrusion_mm"]["bottom"], 0.20)

    def test_red_2_cjk_label_overflowing_narrow_bg_box(self) -> None:
        """Historical bug #2: CJK label under-measured and overflowing its too-narrow *_bg box."""
        self._require_chrome()
        # "单原子 Fe–N4/C 电催化" at 9pt (~3.18mm) renders ~33.7 mm wide in SimSun+Arial; box is 24 mm wide
        svg = _svg_wrap(
            '<rect id="lbl_cjk_bg" x="12" y="18" width="24" height="6.0" '
            'fill="#FFFFFF" stroke="#334155" stroke-width="0.25"/>'
            '<text id="lbl_cjk" x="13" y="22.0" text-anchor="start" '
            'font-family="Arial" font-size="3.18" fill="#0F172A">'
            '<tspan font-family="SimSun">单原子 </tspan>'
            '<tspan font-family="Arial">Fe–N</tspan>'
            '<tspan font-family="Arial" font-size="2.29" data-script="sub" dy="0.79">4</tspan>'
            '<tspan font-family="Arial" dy="-0.79">/C </tspan>'
            '<tspan font-family="SimSun">电催化</tspan>'
            '</text>'
        )
        rep = audit_svg_geometry(svg)
        ovfs = [f for f in rep["findings"] if f["code"] == "SVG_TEXT_OVERFLOWS_CONTAINER"]
        self.assertEqual(len(ovfs), 1, rep["findings"])
        self.assertEqual(ovfs[0]["target_id"], "lbl_cjk")
        self.assertEqual(ovfs[0]["details"]["container_id"], "lbl_cjk_bg")
        self.assertIn("right", ovfs[0]["details"]["protrusion_mm"])
        self.assertGreater(ovfs[0]["details"]["protrusion_mm"]["right"], 2.0)

    def test_red_3_script_clipped_by_canvas_bottom_and_top_edge(self) -> None:
        """Historical bug #3: subscript clipped at canvas bottom and superscript clipped at canvas top."""
        self._require_chrome()
        svg = _svg_wrap(
            # Subscript clipped at bottom (H=40 mm, baseline at 39.2 -> sub descends past 40.5 mm)
            '<text id="bot_sub" x="20" y="39.2" text-anchor="start" '
            'font-family="Arial" font-size="3.18" fill="#0F172A">'
            '<tspan>CO</tspan>'
            '<tspan font-size="2.29" data-script="sub" dy="0.79">2</tspan>'
            '<tspan dy="-0.79"> (g</tspan>'
            '<tspan font-size="2.29" data-script="sub" dy="0.79">p</tspan>'
            '<tspan dy="-0.79">)</tspan>'
            '</text>'
            # Superscript clipped at top (y=0, baseline at 2.6 -> super rises above -0.6 mm)
            '<text id="top_sup" x="65" y="2.6" text-anchor="start" '
            'font-family="Arial" font-size="3.18" fill="#0F172A">'
            '<tspan>Fe</tspan>'
            '<tspan font-size="2.29" data-script="super" dy="-1.08">3+</tspan>'
            '</text>',
            w_mm=110.0,
            h_mm=40.0,
        )
        rep = audit_svg_geometry(svg)
        self.assertEqual(rep["status"], "FAIL")
        clips = {f["target_id"]: f for f in rep["findings"] if f["code"] == "SVG_TEXT_CLIPPED_CANVAS"}
        self.assertEqual(set(clips.keys()), {"bot_sub", "top_sup"}, rep["findings"])
        self.assertIn("bottom", clips["bot_sub"]["details"]["protrusion_mm"])
        self.assertTrue(
            any(s["script"] == "sub" for s in clips["bot_sub"]["details"]["clipped_scripts"]),
            clips["bot_sub"],
        )
        self.assertIn("top", clips["top_sup"]["details"]["protrusion_mm"])
        self.assertTrue(
            any(s["script"] == "super" for s in clips["top_sup"]["details"]["clipped_scripts"]),
            clips["top_sup"],
        )

    def test_red_4_two_overlapping_text_labels(self) -> None:
        """Historical bug #4: two distinct visible <text> labels colliding."""
        self._require_chrome()
        svg = _svg_wrap(
            '<text id="lbl_a" x="30" y="25" text-anchor="start" '
            'font-family="Arial" font-size="3.18" fill="#0F172A">'
            '<tspan>Catalyst Active Site</tspan></text>'
            '<text id="lbl_b" x="38" y="25.8" text-anchor="start" '
            'font-family="Arial" font-size="3.18" fill="#0E7C7B">'
            '<tspan>Active Surface</tspan></text>'
        )
        rep = audit_svg_geometry(svg)
        overlaps = [f for f in rep["findings"] if f["code"] == "SVG_TEXT_OVERLAP"]
        self.assertEqual(len(overlaps), 1, rep["findings"])
        pair = {overlaps[0]["details"]["target_a"], overlaps[0]["details"]["target_b"]}
        self.assertEqual(pair, {"lbl_a", "lbl_b"})
        self.assertGreater(overlaps[0]["details"]["overlap_x_mm"], 0.25)
        self.assertGreater(overlaps[0]["details"]["overlap_y_mm"], 0.25)
        self.assertGreater(overlaps[0]["details"]["overlap_area_frac"], 0.12)

    def test_red_5_multiline_tight_line_spacing_095_script_collision(self) -> None:
        """Historical bug #5: multiline line_spacing=0.95 with line 0 sub colliding with line 1 super."""
        self._require_chrome()
        # 9pt = 3.175mm; 0.95 * 3.175 = 3.016mm line pitch
        svg = _svg_wrap(
            '<text id="ml_tight" x="25" y="20.0" text-anchor="start" '
            'font-family="Arial" font-size="3.18" fill="#0F172A">'
            '<tspan>H</tspan>'
            '<tspan font-size="2.29" data-script="sub" dy="0.79">2</tspan>'
            '<tspan dy="-0.79">O + g</tspan>'
            '<tspan font-size="2.29" data-script="sub" dy="0.79">p</tspan>'
            '<tspan x="25" y="23.02">+ H</tspan>'
            '<tspan font-size="2.29" data-script="super" dy="-1.08">+</tspan>'
            '<tspan dy="1.08"> + Fe</tspan>'
            '<tspan font-size="2.29" data-script="super" dy="-1.08">3+</tspan>'
            '</text>'
        )
        rep = audit_svg_geometry(svg)
        colls = [f for f in rep["findings"] if f["code"] == "SVG_SCRIPT_LINE_COLLISION"]
        self.assertEqual(len(colls), 1, rep["findings"])
        self.assertEqual(colls[0]["target_id"], "ml_tight")
        self.assertEqual(colls[0]["details"]["line_a"], 0)
        self.assertEqual(colls[0]["details"]["line_b"], 1)
        self.assertGreater(colls[0]["details"]["vertical_overlap_mm"], 0.15)

        # Also verify dy-based multiline break + baseline-shift="sub|super" detection
        svg_bs = _svg_wrap(
            '<text id="ml_bs" x="25" y="20.0" text-anchor="start" '
            'font-family="Arial" font-size="3.18" fill="#0F172A">'
            '<tspan>CO</tspan><tspan font-size="2.29" baseline-shift="sub">2</tspan>'
            '<tspan x="25" dy="3.02">Fe</tspan><tspan font-size="2.29" baseline-shift="super">3+</tspan>'
            '</text>'
        )
        rep_bs = audit_svg_geometry(svg_bs)
        colls_bs = [f for f in rep_bs["findings"] if f["code"] == "SVG_SCRIPT_LINE_COLLISION"]
        self.assertEqual(len(colls_bs), 1, rep_bs["findings"])
        self.assertEqual(colls_bs[0]["target_id"], "ml_bs")

    # ------------------------------------------------------------------
    # Clean SVG pass + dual-layer halo, parent <g> badges, hidden, external SVG
    # ------------------------------------------------------------------
    def test_clean_svg_with_dual_layer_halos_scripts_and_cjk_passes_zero_findings(self) -> None:
        """Clean SVG with dual-layer data-text-halo, boxed scripts, CJK, and spaced multiline -> 0 findings."""
        self._require_chrome()
        svg = _svg_wrap(
            # 1. Generous boxed subscript g_p with dual-layer halo (must NOT self-overlap!)
            '<rect id="halo_box_bg" x="8" y="8" width="24" height="8.0" '
            'fill="#F8FAFC" stroke="#334155" stroke-width="0.25"/>'
            '<g id="halo_box" data-text-halo="true">'
            '<text x="20" y="12.6" text-anchor="middle" font-family="Arial" font-size="3.18" '
            'fill="none" stroke="#FFFFFF" stroke-width="1.2" data-halo="true">'
            '<tspan>Fe</tspan><tspan font-size="2.29" data-script="super" dy="-1.08">3+</tspan>'
            '<tspan dy="1.08"> / g</tspan><tspan font-size="2.29" data-script="sub" dy="0.79">p</tspan>'
            '</text>'
            '<text x="20" y="12.6" text-anchor="middle" font-family="Arial" font-size="3.18" '
            'fill="#0F172A" stroke="none" data-halo-fg="true">'
            '<tspan>Fe</tspan><tspan font-size="2.29" data-script="super" dy="-1.08">3+</tspan>'
            '<tspan dy="1.08"> / g</tspan><tspan font-size="2.29" data-script="sub" dy="0.79">p</tspan>'
            '</text>'
            '</g>'
            # 2. Properly sized CJK box
            '<rect id="cjk_ok_bg" x="42" y="8" width="44" height="8.0" '
            'fill="#FFFFFF" stroke="#0E7C7B" stroke-width="0.25"/>'
            '<text id="cjk_ok" x="45" y="12.8" text-anchor="start" font-family="Arial" font-size="3.18" fill="#0F172A">'
            '<tspan font-family="SimSun">单原子 </tspan>'
            '<tspan font-family="Arial">Fe–N</tspan>'
            '<tspan font-family="Arial" font-size="2.29" data-script="sub" dy="0.79">4</tspan>'
            '<tspan font-family="Arial" dy="-0.79">/C </tspan>'
            '<tspan font-family="SimSun">电催化</tspan>'
            '</text>'
            # 3. Well-spaced multiline label with sub on line 0 and super on line 1 (pitch = 4.65mm ~ 1.46x)
            '<text id="ml_clean" x="12" y="30.0" text-anchor="start" font-family="Arial" font-size="3.18" fill="#0F172A">'
            '<tspan>H</tspan><tspan font-size="2.29" data-script="sub" dy="0.79">2</tspan><tspan dy="-0.79">O</tspan>'
            '<tspan x="12" y="34.65">+ H</tspan><tspan font-size="2.29" data-script="super" dy="-1.08">+</tspan>'
            '<tspan dy="1.08"> + e</tspan><tspan font-size="2.29" data-script="super" dy="-1.08">−</tspan>'
            '</text>'
            # 4. Hidden text overlapping ml_clean must be skipped cleanly
            '<text id="hid_disp" x="12" y="30.0" display="none" font-family="Arial" font-size="3.18">HIDDEN</text>'
            '<text id="hid_vis" x="12" y="30.0" visibility="hidden" font-family="Arial" font-size="3.18">HIDDEN</text>'
            '<text id="hid_op" x="12" y="30.0" opacity="0" font-family="Arial" font-size="3.18">HIDDEN</text>'
            '<g opacity="0"><text id="hid_parent" x="12" y="30.0" font-family="Arial" font-size="3.18">HIDDEN</text></g>'
            # 5. Direct parent <g> pill badge that fits cleanly
            '<g id="pill_ok">'
            '<rect x="65" y="28" width="24" height="8.0" rx="4.0" fill="#E0F2FE" stroke="#0284C7" stroke-width="0.3"/>'
            '<text x="77" y="33.0" text-anchor="middle" font-family="Arial" font-size="2.82" fill="#0F172A">'
            '<tspan>Li</tspan><tspan font-size="2.03" data-script="super" dy="-0.96">+</tspan>'
            '</text>'
            '</g>',
            w_mm=120.0,
            h_mm=55.0,
        )
        rep = audit_svg_geometry(svg)
        self.assertTrue(rep["available"])
        self.assertEqual(rep["status"], "PASS", rep["findings"])
        self.assertEqual(rep["findings"], [])
        self.assertEqual(rep["text_count"], 4)  # halo_box(fg only), cjk_ok, ml_clean, pill_ok; all 4 hidden skipped
        self.assertEqual(rep["container_pairs"], 3)  # halo_box_bg, cjk_ok_bg, pill_ok rect

    def test_halo_group_and_parent_badge_overflow_plus_external_svg_isolation(self) -> None:
        """Catch overflow on <g data-text-halo='true'> + parent <g> badge; ignore internal external_svg clutter."""
        self._require_chrome()
        svg = _svg_wrap(
            # Halo group overflowing its *_bg box
            '<rect id="h_ovf_bg" x="10" y="10" width="8" height="3.2" fill="#FFFFFF" stroke="#334155" stroke-width="0.2"/>'
            '<g id="h_ovf" data-text-halo="true">'
            '<text x="14" y="12.5" text-anchor="middle" font-family="Arial" font-size="3.18" fill="none" stroke="#FFFFFF" stroke-width="1.2" data-halo="true">'
            '<tspan>Long Halo Label</tspan></text>'
            '<text x="14" y="12.5" text-anchor="middle" font-family="Arial" font-size="3.18" fill="#0F172A" stroke="none" data-halo-fg="true">'
            '<tspan>Long Halo Label</tspan></text>'
            '</g>'
            # Direct parent <g> circle badge with overflowing text
            '<g id="tight_badge">'
            '<circle cx="55" cy="25" r="2.0" fill="#FEE2E2" stroke="#DC2626" stroke-width="0.3"/>'
            '<text id="badge_txt" x="55" y="25.8" text-anchor="middle" font-family="Arial" font-size="2.82" fill="#991B1B">'
            '<tspan>SO</tspan><tspan font-size="2.03" data-script="sub" dy="0.70">4</tspan>'
            '<tspan font-size="2.03" data-script="super" dy="-1.66">2−</tspan>'
            '</text>'
            '</g>'
            # Nested third-party data-external-svg="true" with overlapping internal ticks (must NOT flag internal overlap)
            '<g data-external-svg="true" data-object-id="ext_plot_1">'
            '<svg x="75" y="10" width="40" height="30" viewBox="0 0 40 30">'
            '<text id="ext_t1" x="10" y="15" font-family="Arial" font-size="3.0">100</text>'
            '<text id="ext_t2" x="11" y="15.2" font-family="Arial" font-size="3.0">105</text>'
            '</svg>'
            '</g>',
            w_mm=125.0,
            h_mm=50.0,
        )
        rep = audit_svg_geometry(svg)
        ovf_ids = {f["target_id"] for f in rep["findings"] if f["code"] == "SVG_TEXT_OVERFLOWS_CONTAINER"}
        self.assertEqual(ovf_ids, {"h_ovf", "badge_txt"}, rep["findings"])
        self.assertEqual([f for f in rep["findings"] if f["code"] == "SVG_TEXT_OVERLAP"], [])

    # ------------------------------------------------------------------
    # Warm speed, JS error resilience, Chrome-absent graceful skip & cleanup
    # ------------------------------------------------------------------
    def test_warm_cdp_speed_js_error_recovery_and_zero_leaked_chrome_pids(self) -> None:
        self._require_chrome()
        svg = _svg_wrap(
            '<script>window.__xss = 1;</script>'
            '<text id="ok_lbl" onload="window.__xss=2" x="20" y="25" font-family="Arial" font-size="3.18" fill="#0F172A">'
            'Reaction onset=0.5 V</text>'
        )
        # Warm up persistent Chrome session
        first = audit_svg_geometry(svg)
        self.assertEqual(first["status"], "PASS")

        # Verify <script> and onload attrs were stripped while text content 'onset=0.5 V' stays intact
        sess = get_preview_chrome()
        eval_info = sess.eval_svg_metrics(
            svg,
            120.0,
            60.0,
            "({ xss: Boolean(window.__xss), text: document.getElementById('ok_lbl').textContent })",
        )
        self.assertFalse(eval_info["xss"])
        self.assertEqual(eval_info["text"], "Reaction onset=0.5 V")

        # Verify JS error does not kill the persistent Chrome process
        pid_before = sess.pid
        with self.assertRaises(_JsEvalError):
            sess.eval_svg_metrics(svg, 120.0, 60.0, "(() => { throw new Error('boom'); })()")
        self.assertEqual(sess.pid, pid_before)
        self.assertTrue(sess.is_alive)

        # Warm call latency must stay strictly < 300 ms
        warm = audit_svg_geometry(svg)
        self.assertEqual(warm["status"], "PASS")
        self.assertLess(warm["elapsed_ms"], 300.0, f"Warm CDP eval took {warm['elapsed_ms']} ms >= 300 ms")

        # Verify zero leaked Chrome PIDs and temp profile cleanup after shutdown_preview_chrome()
        root_pid = sess.pid
        temp_dir = sess.temp_dir
        self.assertIsNotNone(root_pid)
        self.assertIsNotNone(temp_dir)
        assert root_pid is not None and temp_dir is not None
        tree_pids = [root_pid] + [c.pid for c in psutil.Process(root_pid).children(recursive=True)]

        shutdown_preview_chrome()
        surviving = [p for p in tree_pids if psutil.pid_exists(p)]
        self.assertEqual(surviving, [], f"Leaked Chrome PIDs: {surviving}")
        self.assertFalse(temp_dir.exists(), f"Leaked Chrome temp dir: {temp_dir}")

    def test_graceful_skip_when_chrome_binary_absent_or_unavailable(self) -> None:
        svg = _svg_wrap('<text id="t" x="10" y="20" font-family="Arial" font-size="3.18">CO2</text>')
        with patch("sci_fig.validation.svg_bbox_guard.find_chrome_bin", return_value=None):
            rep = audit_svg_geometry(svg)
            self.assertFalse(rep["available"])
            self.assertFalse(rep["checked"])
            self.assertEqual(rep["status"], "SKIPPED")
            self.assertEqual(rep["findings"], [])
            meas = measure_svg_text_geometry(svg)
            self.assertFalse(meas["available"])

        with patch(
            "sci_fig.export.chrome_session.PersistentChromePreview.eval_svg_metrics",
            side_effect=ChromeSessionUnavailable("sandbox blocked"),
        ), patch("sci_fig.validation.svg_bbox_guard.find_chrome_bin", return_value=Path("chrome.exe")):
            rep_unavail = audit_svg_geometry(svg)
            self.assertFalse(rep_unavail["available"])
            self.assertEqual(rep_unavail["status"], "SKIPPED")
            self.assertIn("sandbox blocked", rep_unavail["reason"])

    # ------------------------------------------------------------------
    # Integration hooks: external_review.py & publication_audit.py
    # ------------------------------------------------------------------
    def test_external_review_svg_geometry_hook(self) -> None:
        self._require_chrome()
        with tempfile.TemporaryDirectory(prefix="scifig_rev_geom_") as td:
            base = Path(td)
            clean_svg = base / "clean.svg"
            clean_svg.write_text(
                _svg_wrap(
                    '<rect id="k_bg" x="10" y="10" width="26" height="8" fill="#FFFFFF" stroke="#334155" stroke-width="0.25"/>'
                    '<text id="k" x="23" y="15.0" text-anchor="middle" font-family="Arial" font-size="3.18" fill="#0F172A">'
                    '<tspan>CO</tspan><tspan font-size="2.29" data-script="sub" dy="0.79">2</tspan></text>'
                ),
                encoding="utf-8",
            )
            rep_ok = review_external_figure(clean_svg, journal="nature_double", check_svg_geometry=True)
            self.assertEqual(rep_ok["status"], "PASS", rep_ok["findings"])
            self.assertTrue(rep_ok["metrics"]["svg_geometry_audit"]["checked"])
            self.assertEqual(rep_ok["metrics"]["svg_geometry_audit"]["status"], "PASS")

            bad_svg = base / "bad.svg"
            bad_svg.write_text(
                _svg_wrap(
                    '<text id="a" x="20" y="20" font-family="Arial" font-size="3.18" fill="#0F172A">Label Alpha</text>'
                    '<text id="b" x="24" y="20.5" font-family="Arial" font-size="3.18" fill="#0F172A">Label Beta</text>'
                    '<text id="clip_edge" x="10" y="59.4" font-family="Arial" font-size="3.18" fill="#0F172A">'
                    '<tspan>g</tspan><tspan font-size="2.29" data-script="sub" dy="0.79">p</tspan></text>'
                ),
                encoding="utf-8",
            )
            rep_bad = review_external_figure(bad_svg, journal="nature_double", check_svg_geometry=True)
            codes = {f["code"] for f in rep_bad["findings"]}
            self.assertIn("SVG_TEXT_OVERLAP", codes)
            self.assertIn("SVG_TEXT_CLIPPED_CANVAS", codes)
            self.assertEqual(rep_bad["status"], "FAIL")

            # Default check_svg_geometry=False stays static (no svg_geometry_audit key)
            rep_static = review_external_figure(bad_svg, journal="nature_double")
            self.assertNotIn("svg_geometry_audit", rep_static["metrics"])

            # Project directory review propagates check_svg_geometry=True to figure_editable.svg
            proj_dir = base / "proj_dir"
            proj_dir.mkdir()
            (proj_dir / "figure_editable.svg").write_text(bad_svg.read_text(encoding="utf-8"), encoding="utf-8")
            rep_dir = review_external_figure(proj_dir, journal="nature_double", check_svg_geometry=True)
            dir_codes = {f["code"] for f in rep_dir["findings"]}
            self.assertIn("SVG_TEXT_OVERLAP", dir_codes)
            self.assertIn("SVG_TEXT_CLIPPED_CANVAS", dir_codes)
            self.assertTrue(rep_dir["metrics"]["files"]["svg"]["metrics"]["svg_geometry_audit"]["checked"])

    def test_publication_audit_svg_geometry_hook(self) -> None:
        self._require_chrome()
        ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="scifig_pub_geom_") as td:
            pdir = Path(td) / "proj"
            compile_figure_v1(ir, pdir, render_group_fn=_make_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
            saved_ir = json.loads((pdir / "figure_ir.json").read_text(encoding="utf-8"))

            # Default (check_svg_geometry=False) exposes SKIPPED metadata without launching Chrome
            _, m_skip = audit_publication_compliance(saved_ir, pdir, "custom")
            self.assertEqual(m_skip["svg_geometry_audit"]["checked"], False)

            # Enabled (check_svg_geometry=True) inspects the compiled SVG cleanly
            issues_ok, m_ok = audit_publication_compliance(saved_ir, pdir, "custom", check_svg_geometry=True)
            self.assertTrue(m_ok["svg_geometry_audit"]["available"])
            self.assertTrue(m_ok["svg_geometry_audit"]["checked"])
            self.assertGreater(m_ok["svg_geometry_audit"]["text_count"], 0)
            self.assertEqual(
                [i for i in issues_ok if i["code"].startswith("SVG_TEXT_") or i["code"] == "SVG_SCRIPT_LINE_COLLISION"],
                [],
            )

            # Inject a clipped subscript at the bottom canvas edge into figure_editable.svg -> MUST flag!
            svg_p = pdir / "figure_editable.svg"
            raw_svg = svg_p.read_text(encoding="utf-8")
            injected = raw_svg.replace(
                "</svg>",
                '<text id="bad_clip" x="10" y="97.5" font-family="Arial" font-size="3.18" fill="#0F172A">'
                '<tspan>g</tspan><tspan font-size="2.29" data-script="sub" dy="0.79">p</tspan></text></svg>',
            )
            svg_p.write_text(injected, encoding="utf-8")
            issues_bad, m_bad = audit_publication_compliance(saved_ir, pdir, "custom", check_svg_geometry=True)
            self.assertTrue(any(i["code"] == "SVG_TEXT_CLIPPED_CANVAS" and i["target_id"] == "bad_clip" for i in issues_bad))
            self.assertEqual(m_bad["svg_geometry_audit"]["status"], "FAIL")

            # Offline / Chrome-absent graceful degradation inside publication_audit
            with patch("sci_fig.validation.svg_bbox_guard.find_chrome_bin", return_value=None):
                issues_off, m_off = audit_publication_compliance(saved_ir, pdir, "custom", check_svg_geometry=True)
                self.assertFalse(m_off["svg_geometry_audit"]["available"])
                self.assertEqual(m_off["svg_geometry_audit"]["status"], "SKIPPED")
                self.assertEqual([i for i in issues_off if i["code"] == "SVG_TEXT_CLIPPED_CANVAS"], [])

    # ------------------------------------------------------------------
    # Wave 2 integrated cross-module & external_svg publication_audit tests
    # ------------------------------------------------------------------
    def test_integrated_bilingual_and_open_showcases_pass_svg_geometry_gate(self) -> None:
        """Prove typo-core + vec2d-extsvg + cdp-gate pass cleanly on bilingual Fe-N4/C and 3 open showcases."""
        self._require_chrome()
        try:
            from tests.test_illustrator_svg11_compat import _make_bilingual_fe_n4_flow
        except ImportError:
            from test_illustrator_svg11_compat import _make_bilingual_fe_n4_flow

        geom_codes = {
            "SVG_TEXT_CLIPPED_CANVAS",
            "SVG_TEXT_OVERFLOWS_CONTAINER",
            "SVG_SCRIPT_LINE_COLLISION",
            "SVG_TEXT_OVERLAP",
        }

        with tempfile.TemporaryDirectory(prefix="scifig_wave2_integ_") as td:
            td_root = Path(td)

            # 1. Bilingual Fe-N4/C fixture (Fe–N_{4} 平面配位\n活性中心, + H^{+} + e^{-}\n−H_{2}O, CO_{2})
            bdir = td_root / "bilingual_fe_n4"
            bdir.mkdir()
            flow_path = _make_bilingual_fe_n4_flow(bdir)
            flow_txt = flow_path.read_text(encoding="utf-8")
            self.assertIn("Fe–N_{4} 平面配位", flow_txt)
            self.assertIn("+ H^{+} + e^{-}", flow_txt)
            self.assertIn("CO_{2}", flow_txt)
            ir = flow_to_ir(load_flow_spec(flow_path), flow_path, data_dir=bdir)
            bout = bdir / "out.project"
            res = compile_figure_v1(
                ir, bout, backend_tag="vector2d", render_params={"quality": "publication"}, base_dir=bdir
            )
            rep_bi = review_external_figure(Path(res["svg_path"]), journal="nature_double", check_svg_geometry=True)
            self.assertEqual(rep_bi["status"], "PASS", rep_bi["findings"])
            self.assertTrue(rep_bi["metrics"]["svg_geometry_audit"]["checked"])
            self.assertEqual(rep_bi["metrics"]["svg_geometry_audit"]["status"], "PASS")
            self.assertEqual([f for f in rep_bi["findings"] if f["code"] in geom_codes], [])

            # 2. Real open_showcase figures (2D CAR-T synapse, 2.5D quantum chip, hybrid LLZO battery, 3D Moire graphene)
            for rel in (
                "examples/open_showcase/01_2d_cart_synapse/flow.yaml",
                "examples/open_showcase/02_25d_quantum_chip/flow.yaml",
                "examples/open_showcase/03_hybrid_llzo_battery/flow.yaml",
                "examples/open_showcase/04_3d_moire_graphene/flow.yaml",
            ):
                spec = ROOT / rel
                with self.subTest(showcase=spec.parent.name):
                    out = td_root / spec.parent.name
                    out.mkdir(parents=True, exist_ok=True)
                    compile_flow_spec(load_flow_spec(spec), spec, out, "final", None, (), None, None)
                    audit = audit_figure_project(out, journal_preset="nature_double")
                    self.assertEqual(audit["summary"]["errors"], 0, audit["issues"])
                    self.assertEqual(audit["summary"]["warnings"], 0, audit["issues"])
                    svg_p = out / "figure_editable.svg"
                    rep = review_external_figure(svg_p, journal="nature_double", check_svg_geometry=True)
                    self.assertEqual(rep["status"], "PASS", rep["findings"])
                    self.assertEqual(rep["findings"], [], rep["findings"])
                    self.assertTrue(rep["metrics"]["svg_geometry_audit"]["checked"])
                    self.assertEqual(rep["metrics"]["svg_geometry_audit"]["status"], "PASS")
                    self.assertGreater(rep["metrics"]["svg_geometry_audit"]["text_count"], 0)
                    self.assertEqual([f for f in rep["findings"] if f["code"] in geom_codes], [])

    def test_publication_audit_multiline_tspan_and_cjk_bbox_guard(self) -> None:
        """Verify publication_audit preserves multiline <tspan> breaks and forwards cjk_font_family to bbox guard."""
        from sci_fig.compositor.layout_guard import estimate_text_bbox_mm as real_estimate_text_bbox_mm

        ir = json.loads(EXAMPLE_IR.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="scifig_ml_audit_") as td:
            pdir = Path(td) / "proj"
            compile_figure_v1(ir, pdir, render_group_fn=_make_dummy_render(512), backend_tag="dummy", base_dir=ROOT)
            saved_ir = json.loads((pdir / "figure_ir.json").read_text(encoding="utf-8"))
            svg_p = pdir / "figure_editable.svg"
            base_svg = svg_p.read_text(encoding="utf-8")

            def _inject_annotations(snippet: str) -> None:
                if '<g id="layer_annotations">' in base_svg:
                    patched = base_svg.replace('<g id="layer_annotations">', f'<g id="layer_annotations">{snippet}', 1)
                else:
                    patched = base_svg.replace("</svg>", f'<g id="layer_annotations">{snippet}</g></svg>', 1)
                svg_p.write_text(patched, encoding="utf-8")

            # 1. Multiline <tspan> labels (y-break and dy-break) fit cleanly inside x=12.05 with text-anchor="end"
            #    (would falsely trigger ANNOTATION_OUT_OF_CANVAS if concatenated into 'Lyticgranules' / 'Apoptoticnucleus')
            ml_ok_snippet = (
                '<g data-text-halo="true" id="ml_granules">'
                '<text x="12.05" y="26.02" font-family="Arial" font-size="2.54" text-anchor="end" '
                'fill="none" stroke="#FFFFFF" stroke-width="0.9" data-halo="true">'
                '<tspan>Lytic</tspan><tspan x="12.05" y="28.94">granules</tspan></text>'
                '<text x="12.05" y="26.02" font-family="Arial" font-size="2.54" text-anchor="end" '
                'fill="#192E43" stroke="none" data-halo-fg="true">'
                '<tspan>Lytic</tspan><tspan x="12.05" y="28.94">granules</tspan></text>'
                '</g>'
                '<text id="ml_apop" x="12.05" y="48.0" font-family="Arial" font-size="2.54" text-anchor="end" fill="#6A539B">'
                '<tspan>Apoptotic</tspan><tspan x="12.05" dy="2.92">nucleus</tspan></text>'
            )
            _inject_annotations(ml_ok_snippet)
            issues_ok, _ = audit_publication_compliance(saved_ir, pdir, "custom")
            self.assertEqual([i for i in issues_ok if i["code"] == "ANNOTATION_OUT_OF_CANVAS"], [], issues_ok)

            # 2. Genuine off-canvas multiline <tspan> label MUST still fail ANNOTATION_OUT_OF_CANVAS with '\n' preserved
            _inject_annotations(
                '<text id="ml_overflow" x="12.05" y="48.0" font-family="Arial" font-size="2.54" text-anchor="end" fill="#192E43">'
                '<tspan>Short</tspan><tspan x="12.05" y="50.92">ExtremelyLongOverflowLine</tspan></text>'
            )
            issues_bad, _ = audit_publication_compliance(saved_ir, pdir, "custom")
            ovf = [i for i in issues_bad if i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "ml_overflow"]
            self.assertEqual(len(ovf), 1, issues_bad)
            self.assertIn("Short\nExtremelyLongOverflowLine", ovf[0]["message"])

            # 3. cjk_font_family is forwarded from <tspan> and from ir["meta"]["cjk_font_family"]
            _inject_annotations(
                '<text id="cjk_from_span" x="40.0" y="25.0" font-family="Arial" font-size="3.18" text-anchor="start" fill="#0F172A">'
                '<tspan font-family="SimSun">单原子</tspan><tspan x="40.0" y="29.0" font-family="Arial">Fe-N4</tspan></text>'
                '<text id="cjk_from_meta" x="10.0" y="38.0" font-family="Arial" font-size="3.18" text-anchor="end" fill="#0F172A">'
                '<tspan>单原子电催化中心</tspan></text>'
            )
            ir_cjk = copy.deepcopy(saved_ir)
            ir_cjk["meta"]["cjk_font_family"] = "Microsoft YaHei"
            seen_calls = []

            def _spy_estimate(*args, **kwargs):
                seen_calls.append((args[2], kwargs.get("cjk_font_family")))
                return real_estimate_text_bbox_mm(*args, **kwargs)

            with patch("sci_fig.validation.publication_audit.estimate_text_bbox_mm", side_effect=_spy_estimate):
                issues_cjk, _ = audit_publication_compliance(ir_cjk, pdir, "custom")

            self.assertIn(("单原子\nFe-N4", "SimSun"), seen_calls, seen_calls)
            self.assertIn(("单原子电催化中心", "Microsoft YaHei"), seen_calls, seen_calls)
            cjk_ovf = [i for i in issues_cjk if i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "cjk_from_meta"]
            self.assertEqual(len(cjk_ovf), 1, issues_cjk)
            self.assertEqual(
                [i for i in issues_cjk if i["code"] == "ANNOTATION_OUT_OF_CANVAS" and i["target_id"] == "cjk_from_span"],
                [],
                issues_cjk,
            )

    def test_publication_audit_external_svg_skips_scripts_and_warns_edge_text(self) -> None:
        """Verify publication_audit skips SvgText.is_script=True font-floor checks and flags edge text risks."""
        self._require_chrome()

        def _compile_and_audit(svg_body: str, journal: str = "acs_double"):
            with tempfile.TemporaryDirectory(prefix="scifig_extsvg_audit_") as td:
                td_root = Path(td)
                src = td_root / "src"
                src.mkdir()
                (src / "panel.svg").write_text(
                    '<?xml version="1.0" encoding="utf-8"?>'
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 140 60">'
                    '<path d="M12 45 L55 18 L128 32" fill="none" stroke="#1B5E99" stroke-width="1.2"/>'
                    f"{svg_body}"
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
                spec_path = src / "flow.yaml"
                spec_path.write_text(json.dumps(flow_spec), encoding="utf-8")
                out = td_root / "out.project"
                out.mkdir()
                compile_flow_spec(flow_spec, spec_path, out, "final", None, (), None, None)
                saved_ir = json.loads((out / "figure_ir.json").read_text(encoding="utf-8"))
                return audit_publication_compliance(saved_ir, out, journal_preset=journal)

        # 1. Valid 5.5pt sub/superscript runs inside an 8.0pt body label under acs_double (6.0pt floor) -> 0 errors, 0 edge warnings
        issues_ok, metrics_ok = _compile_and_audit(
            '<text x="70" y="30" text-anchor="middle" font-family="Arial" font-size="2.82" fill="#0F172A">'
            'Fe<tspan font-size="1.94" baseline-shift="super">3+</tspan> / '
            'CO<tspan font-size="1.94" baseline-shift="sub">2</tspan>'
            "</text>",
            journal="acs_double",
        )
        self.assertEqual([i for i in issues_ok if i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR"], [], issues_ok)
        self.assertEqual([i for i in issues_ok if i["code"] == "EXTERNAL_SVG_EDGE_TEXT_RISK"], [], issues_ok)
        self.assertEqual([i for i in issues_ok if i["severity"] == "error"], [], issues_ok)
        self.assertIsNotNone(metrics_ok["min_rendered_font_pt"])
        self.assertGreaterEqual(metrics_ok["min_rendered_font_pt"], 7.5)

        # 2. Non-script body text below 6.0pt floor MUST still fail FONT_SIZE_BELOW_JOURNAL_FLOOR
        issues_tiny, _ = _compile_and_audit(
            '<text x="70" y="30" text-anchor="middle" font-family="Arial" font-size="1.5" fill="#0F172A">tiny body</text>',
            journal="acs_double",
        )
        self.assertTrue(
            any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" and i["severity"] == "error" for i in issues_tiny),
            issues_tiny,
        )

        # 3. Edge-hugging text inside external SVG triggers advisory EXTERNAL_SVG_EDGE_TEXT_RISK warning with padding hint
        issues_edge, _ = _compile_and_audit(
            '<text x="70" y="59.0" text-anchor="middle" font-family="Arial" font-size="2.82" fill="#0F172A">Bottom Edge Label</text>',
            journal="acs_double",
        )
        edge_warns = [i for i in issues_edge if i["code"] == "EXTERNAL_SVG_EDGE_TEXT_RISK"]
        self.assertEqual(len(edge_warns), 1, issues_edge)
        self.assertEqual(edge_warns[0]["layer"], "L5_PUBLICATION")
        self.assertEqual(edge_warns[0]["severity"], "warning")
        self.assertIn("viewBox", edge_warns[0]["message"])
        self.assertIn("padding", edge_warns[0]["suggested_patch"].get("hint", "").lower())
        self.assertEqual([i for i in issues_edge if i["severity"] == "error"], [], issues_edge)


if __name__ == "__main__":
    unittest.main(verbosity=2)
