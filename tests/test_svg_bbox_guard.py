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
            self.assertTrue(rep_unavail["available"])
            self.assertFalse(rep_unavail["checked"])
            self.assertEqual(rep_unavail["status"], "ERROR")
            self.assertIn("sandbox blocked", rep_unavail["reason"])
            self.assertTrue(
                any(
                    f["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and f["severity"] == "error"
                    for f in rep_unavail["findings"]
                ),
                rep_unavail["findings"],
            )

    # ------------------------------------------------------------------
    # Codex Round 1 fixes: Security boundary, fail-closed CDP errors,
    # circle/rounded-rect containment, and per-line multiline overlap
    # ------------------------------------------------------------------
    def test_security_external_svg_blocks_http_trap_and_scripts(self) -> None:
        """BLOCKING #1: untrusted SVG with scripts/foreignObject/HTTP refs triggers 0 HTTP hits & 0 JS."""
        import base64
        import http.server
        import io
        import socketserver
        import threading
        import time

        self._require_chrome()
        hits: list[str] = []

        class _TrapHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                hits.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"trapped")

            def log_message(self, *args) -> None:
                pass

        srv = socketserver.TCPServer(("127.0.0.1", 0), _TrapHandler)
        port = srv.server_address[1]
        server_thread = threading.Thread(target=srv.serve_forever, daemon=True)
        server_thread.start()

        try:
            malicious_svg = (
                '<?xml version="1.0" encoding="utf-8"?>'
                f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                f'width="120mm" height="60mm" viewBox="0 0 120 60" onload="window.__xss_onload=1">'
                f'<style>@import url(http://127.0.0.1:{port}/trap.css); '
                f'.bg {{ fill: url(http://127.0.0.1:{port}/trap_style.png); }}</style>'
                f'<script>window.__xss_script=1; fetch("http://127.0.0.1:{port}/trap_js");</script>'
                f'<rect x="0" y="0" width="120" height="60" fill="#FFFFFF"/>'
                f'<image x="5" y="5" width="20" height="20" href="http://127.0.0.1:{port}/trap.png"/>'
                f'<image x="30" y="5" width="20" height="20" xlink:href="http://127.0.0.1:{port}/trap_xlink.png"/>'
                f'<foreignObject x="55" y="5" width="40" height="20">'
                f'<img xmlns="http://www.w3.org/1999/xhtml" src="http://127.0.0.1:{port}/trap_fo.png" '
                f'onerror="window.__xss_fo=1"/>'
                f'</foreignObject>'
                f'<set attributeName="href" to="http://127.0.0.1:{port}/trap_set.png"/>'
                f'<a href="javascript:window.__xss_href=1">'
                f'<text id="safe_lbl" onclick="window.__xss_click=1" x="15" y="42" '
                f'font-family="Arial" font-size="3.18" fill="#0F172A">Safe Label</text>'
                f'</a>'
                f'</svg>'
            )

            with tempfile.TemporaryDirectory(prefix="scifig_sec_svg_") as td:
                svg_path = Path(td) / "untrusted.svg"
                svg_path.write_text(malicious_svg, encoding="utf-8")

                # 1. review_external_figure detects SVG_EXTERNAL_LINK, blocks CDP, and returns FAIL
                with patch(
                    "sci_fig.validation.svg_bbox_guard.audit_svg_geometry",
                    side_effect=AssertionError("CDP audit_svg_geometry must NOT run when SVG_EXTERNAL_LINK is detected"),
                ):
                    rep_ext = review_external_figure(svg_path, journal="nature_double", check_svg_geometry=True)
                self.assertEqual(rep_ext["status"], "FAIL")
                self.assertIn("SVG_EXTERNAL_LINK", {f["code"] for f in rep_ext["findings"]})
                self.assertEqual(rep_ext["metrics"]["svg_geometry_audit"]["checked"], False)
                self.assertEqual(rep_ext["metrics"]["svg_geometry_audit"]["status"], "BLOCKED_EXTERNAL_REF")
                self.assertEqual(hits, [], f"HTTP trap hit during review_external_figure: {hits}")

            # 2. Direct audit_svg_geometry() sanitizes SVG + enforces CSP & CDP network block (0 HTTP hits, 0 JS)
            rep_direct = audit_svg_geometry(malicious_svg)
            self.assertTrue(rep_direct["available"])
            self.assertEqual(rep_direct["status"], "PASS", rep_direct["findings"])
            self.assertEqual(rep_direct["text_count"], 1)

            sess = get_preview_chrome()
            probe = sess.eval_svg_metrics(
                malicious_svg,
                120.0,
                60.0,
                "(() => {"
                "  const csp = document.querySelector('meta[http-equiv=\"Content-Security-Policy\"]');"
                "  const imgs = Array.from(document.querySelectorAll('image'));"
                "  return {"
                "    xss_script: Boolean(window.__xss_script),"
                "    xss_onload: Boolean(window.__xss_onload),"
                "    xss_fo: Boolean(window.__xss_fo),"
                "    xss_href: Boolean(window.__xss_href),"
                "    xss_click: Boolean(window.__xss_click),"
                "    dangerous_count: document.querySelectorAll('script, foreignObject, iframe, object, embed, audio, video, animate, set, handler').length,"
                "    img_hrefs: imgs.map(i => i.getAttribute('href') || i.getAttributeNS('http://www.w3.org/1999/xlink', 'href') || ''),"
                "    a_href: document.querySelector('a') ? (document.querySelector('a').getAttribute('href') || '') : '',"
                "    has_csp: Boolean(csp && (csp.getAttribute('content') || '').includes(\"default-src 'none'\")),"
                "    label: document.getElementById('safe_lbl') ? document.getElementById('safe_lbl').textContent : null"
                "  };"
                "})()",
            )
            time.sleep(0.1)
            self.assertFalse(probe["xss_script"])
            self.assertFalse(probe["xss_onload"])
            self.assertFalse(probe["xss_fo"])
            self.assertFalse(probe["xss_href"])
            self.assertFalse(probe["xss_click"])
            self.assertEqual(probe["dangerous_count"], 0)
            self.assertTrue(all(h == "" for h in probe["img_hrefs"]), probe["img_hrefs"])
            self.assertEqual(probe["a_href"], "")
            self.assertTrue(probe["has_csp"])
            self.assertEqual(probe["label"], "Safe Label")
            self.assertEqual(hits, [], f"HTTP trap hit during direct audit_svg_geometry/eval_svg_metrics: {hits}")

            # 3. Browser-layer CDP network block + CSP holds EVEN if raw unsanitized HTML hits _eval_once_unlocked
            raw_attack_html = (
                '<!doctype html><html><head><meta charset="utf-8">'
                '<meta http-equiv="Content-Security-Policy" '
                'content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; '
                'font-src \'none\'; connect-src \'none\'; script-src \'none\';">'
                f'<style>@import url(http://127.0.0.1:{port}/trap_raw.css);</style></head><body>'
                f'<svg xmlns="http://www.w3.org/2000/svg" width="120px" height="60px" viewBox="0 0 120 60" onload="window.__raw_xss=1">'
                f'<script>window.__raw_xss=2;</script>'
                f'<image href="http://127.0.0.1:{port}/trap_raw.png" width="10" height="10"/>'
                f'</svg></body></html>'
            )
            with sess._lock:
                sess._ensure_started_unlocked()
                raw_probe = sess._eval_once_unlocked(
                    raw_attack_html,
                    120.0,
                    60.0,
                    "({ raw_xss: Boolean(window.__raw_xss) })",
                    timeout_sec=10.0,
                )
            time.sleep(0.1)
            self.assertFalse(raw_probe["raw_xss"])
            self.assertEqual(hits, [], f"Browser-layer CDP block leaked HTTP requests: {hits}")

            # 4. Malformed XML and <!ENTITY> declarations fail cleanly (ERROR + SVG_GEOMETRY_AUDIT_FAILED, 0 HTTP hits)
            xxe_svg = (
                '<?xml version="1.0"?>'
                f'<!DOCTYPE svg [<!ENTITY xxe SYSTEM "http://127.0.0.1:{port}/trap_xxe">]>'
                '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 50">'
                '<text x="10" y="20">&xxe;</text></svg>'
            )
            rep_xxe = audit_svg_geometry(xxe_svg)
            self.assertEqual(rep_xxe["status"], "ERROR")
            self.assertTrue(any(f["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and f["severity"] == "error" for f in rep_xxe["findings"]))
            self.assertEqual(hits, [], f"HTTP trap hit on XXE SVG: {hits}")

            malformed_svg = '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm"><text>unclosed'
            rep_bad_xml = audit_svg_geometry(malformed_svg)
            self.assertEqual(rep_bad_xml["status"], "ERROR")
            self.assertTrue(any(f["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and f["severity"] == "error" for f in rep_bad_xml["findings"]))

            # 5. Legitimate data:image/png;base64,... and local #fragment hrefs remain intact
            buf = io.BytesIO()
            Image.new("RGB", (8, 8), (30, 120, 200)).save(buf, format="PNG")
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            safe_data_svg = _svg_wrap(
                '<defs><circle id="dot_ref" r="2" fill="#0F172A"/></defs>'
                f'<image id="ok_img" x="5" y="5" width="10" height="10" href="data:image/png;base64,{b64}"/>'
                '<use id="ok_use" xlink:href="#dot_ref" x="30" y="10"/>'
                '<text id="ok_t" x="50" y="30" font-family="Arial" font-size="3.18" fill="#0F172A">OK</text>'
            ).replace(
                'xmlns="http://www.w3.org/2000/svg"',
                'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"',
            )
            data_probe = sess.eval_svg_metrics(
                safe_data_svg,
                120.0,
                60.0,
                "({ imgHref: document.getElementById('ok_img').getAttribute('href') || '', "
                "useHref: document.getElementById('ok_use').getAttribute('xlink:href') || document.getElementById('ok_use').getAttributeNS('http://www.w3.org/1999/xlink', 'href') || '' })",
            )
            self.assertTrue(data_probe["imgHref"].startswith("data:image/png;base64,"))
            self.assertEqual(data_probe["useHref"], "#dot_ref")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_cdp_failure_paths_double_timeout_and_js_error_must_fail(self) -> None:
        """BLOCKING #6: double timeout and _JsEvalError return ERROR/FAIL, never silent SKIPPED/PASS."""
        self._require_chrome()
        clean_svg = _svg_wrap(
            '<text id="ok" x="20" y="25" font-family="Arial" font-size="3.18" fill="#0F172A">Clean Label</text>'
        )

        with tempfile.TemporaryDirectory(prefix="scifig_cdp_fail_") as td:
            svg_path = Path(td) / "clean.svg"
            svg_path.write_text(clean_svg, encoding="utf-8")

            # 1. Simulated double timeout on active Chrome session
            with patch(
                "sci_fig.export.chrome_session.PersistentChromePreview._eval_once_unlocked",
                side_effect=TimeoutError("simulated CDP timeout"),
            ):
                rep_to = audit_svg_geometry(clean_svg)
                self.assertTrue(rep_to["available"])
                self.assertFalse(rep_to["checked"])
                self.assertEqual(rep_to["status"], "ERROR")
                self.assertIn("timeout", rep_to["reason"].lower())
                self.assertTrue(
                    any(f["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and f["severity"] == "error" for f in rep_to["findings"]),
                    rep_to["findings"],
                )

                ext_to = review_external_figure(svg_path, journal="nature_double", check_svg_geometry=True)
                self.assertEqual(ext_to["status"], "FAIL", ext_to)
                self.assertEqual(ext_to["metrics"]["svg_geometry_audit"]["status"], "ERROR")
                self.assertTrue(
                    any(f["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and f["severity"] == "error" for f in ext_to["findings"]),
                    ext_to["findings"],
                )

            # 2. Simulated _JsEvalError during CDP evaluation
            with patch(
                "sci_fig.export.chrome_session.PersistentChromePreview.eval_svg_metrics",
                side_effect=_JsEvalError("ReferenceError: simulated js crash"),
            ):
                rep_js = audit_svg_geometry(clean_svg)
                self.assertTrue(rep_js["available"])
                self.assertFalse(rep_js["checked"])
                self.assertEqual(rep_js["status"], "ERROR")
                self.assertIn("simulated js crash", rep_js["reason"])
                self.assertTrue(
                    any(f["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and f["severity"] == "error" for f in rep_js["findings"]),
                    rep_js["findings"],
                )

                ext_js = review_external_figure(svg_path, journal="nature_double", check_svg_geometry=True)
                self.assertEqual(ext_js["status"], "FAIL", ext_js)
                self.assertEqual(ext_js["metrics"]["svg_geometry_audit"]["status"], "ERROR")
                self.assertTrue(
                    any(f["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and f["severity"] == "error" for f in ext_js["findings"]),
                    ext_js["findings"],
                )

            # 3. Uncaught exception directly from audit_svg_geometry inside external_review
            with patch(
                "sci_fig.validation.svg_bbox_guard.audit_svg_geometry",
                side_effect=_JsEvalError("direct js boom"),
            ):
                ext_direct_err = review_external_figure(svg_path, journal="nature_double", check_svg_geometry=True)
                self.assertEqual(ext_direct_err["status"], "FAIL", ext_direct_err)
                self.assertEqual(ext_direct_err["metrics"]["svg_geometry_audit"]["status"], "ERROR")
                self.assertTrue(
                    any(
                        f["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and f["severity"] == "error"
                        for f in ext_direct_err["findings"]
                    ),
                    ext_direct_err["findings"],
                )

    def test_circle_ellipse_and_rounded_rect_corner_containment(self) -> None:
        """NON-BLOCKING #2a: catch text poking outside circular/elliptical/rounded-rect corners."""
        self._require_chrome()
        svg = _svg_wrap(
            # 1. Circle corner overflow: circle (22, 30) r=5.0 -> outer square [17, 25, 27, 35].
            #    Text stays strictly inside [17, 25, 27, 35] on all 4 edges, yet corners poke past r=5.0!
            '<circle id="circ_ovf_bg" cx="22" cy="30" r="5.0" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="0.25"/>'
            '<text id="circ_ovf" x="22" y="29.0" text-anchor="middle" font-family="Arial" font-size="3.4" fill="#0F172A">'
            '<tspan x="22" y="29.0">MW</tspan><tspan x="22" y="33.0">MW</tspan>'
            '</text>'
            # 2. Ellipse corner overflow: ellipse (52, 30) rx=8.0 ry=5.0 -> outer box [44, 25, 60, 35].
            #    Text stays inside [44, 25, 60, 35], yet corners poke outside the ellipse boundary!
            '<ellipse id="ell_ovf_bg" cx="52" cy="30" rx="8.0" ry="5.0" fill="#F5F3FF" stroke="#7C3AED" stroke-width="0.25"/>'
            '<text id="ell_ovf" x="52" y="29.0" text-anchor="middle" font-family="Arial" font-size="3.2" fill="#0F172A">'
            '<tspan x="52" y="29.0">CATALYT</tspan><tspan x="52" y="33.2">SURFACE</tspan>'
            '</text>'
            # 3. Clean circle with generous radius (0 findings)
            '<circle id="circ_ok_bg" cx="76" cy="30" r="6.5" fill="#ECFDF5" stroke="#059669" stroke-width="0.25"/>'
            '<text id="circ_ok" x="76" y="31.0" text-anchor="middle" font-family="Arial" font-size="3.0" fill="#0F172A">Fe</text>'
            # 4. Rounded-rect (pill) corner overflow: rect [92, 25, 108, 35], rx=5, ry=5.
            #    Text spans ~[92.8, 26.0, 107.2, 34.0] (inside outer rect on all 4 sides, outside rx=5 corners!)
            '<rect id="pill_ovf_bg" x="92" y="25" width="16" height="10" rx="5.0" ry="5.0" '
            'fill="#FEF3C7" stroke="#D97706" stroke-width="0.25"/>'
            '<text id="pill_ovf" x="100" y="29.0" text-anchor="middle" font-family="Arial" font-size="3.2" fill="#0F172A">'
            '<tspan x="100" y="29.0">CATALYT</tspan><tspan x="100" y="33.2">SURFACE</tspan>'
            '</text>',
            w_mm=125.0,
            h_mm=60.0,
        )
        meas = measure_svg_text_geometry(svg)
        self.assertTrue(meas["available"])
        by_id = {t["id"]: t for t in meas["texts"]}
        # Confirm all 3 counterexamples lie strictly inside their outer axis-aligned bounding boxes!
        for tid in ("circ_ovf", "ell_ovf", "pill_ovf"):
            tr = by_id[tid]["rect"]
            cr = by_id[tid]["container"]["rect"]
            self.assertGreater(tr["x0"], cr["x0"], f"{tid} should be inside outer left edge")
            self.assertLess(tr["x1"], cr["x1"], f"{tid} should be inside outer right edge")
            self.assertGreater(tr["y0"], cr["y0"], f"{tid} should be inside outer top edge")
            self.assertLess(tr["y1"], cr["y1"], f"{tid} should be inside outer bottom edge")

        rep = audit_svg_geometry(svg)
        ovf_ids = {f["target_id"] for f in rep["findings"] if f["code"] == "SVG_TEXT_OVERFLOWS_CONTAINER"}
        self.assertEqual(ovf_ids, {"circ_ovf", "ell_ovf", "pill_ovf"}, rep["findings"])
        self.assertNotIn("circ_ok", ovf_ids)

    def test_multiline_per_line_overlap_no_false_positive_and_true_collision_caught(self) -> None:
        """NON-BLOCKING #2b: staggered disjoint multiline captions -> 0 FP; colliding lines -> caught."""
        self._require_chrome()
        # 1. Staggered multiline captions: outer bboxes strongly overlap, individual visual lines are disjoint!
        svg_staggered = _svg_wrap(
            '<text id="cap_a" x="10" y="18" text-anchor="start" font-family="Arial" font-size="3.18" fill="#0F172A">'
            '<tspan x="10" y="18">Long Top Header Caption Line</tspan>'
            '<tspan x="10" y="23.5">End</tspan>'
            '</text>'
            '<text id="cap_b" x="26" y="23.5" text-anchor="start" font-family="Arial" font-size="3.18" fill="#0E7C7B">'
            '<tspan x="26" y="23.5">Staggered Right Caption</tspan>'
            '<tspan x="26" y="29.0">Second Bottom Line</tspan>'
            '</text>',
            w_mm=120.0,
            h_mm=50.0,
        )
        meas = measure_svg_text_geometry(svg_staggered)
        by_id = {t["id"]: t for t in meas["texts"]}
        ra, rb = by_id["cap_a"]["rect"], by_id["cap_b"]["rect"]
        # Confirm coarse outer bboxes truly intersect (>5mm x >2mm)
        outer_ox = min(ra["x1"], rb["x1"]) - max(ra["x0"], rb["x0"])
        outer_oy = min(ra["y1"], rb["y1"]) - max(ra["y0"], rb["y0"])
        self.assertGreater(outer_ox, 5.0)
        self.assertGreater(outer_oy, 2.0)

        rep_ok = audit_svg_geometry(svg_staggered)
        self.assertEqual(
            [f for f in rep_ok["findings"] if f["code"] == "SVG_TEXT_OVERLAP"],
            [],
            rep_ok["findings"],
        )

        # 2. Move cap_b line 0 left to x="12" so cap_a line 1 ("End") actually collides with cap_b line 0!
        svg_colliding = _svg_wrap(
            '<text id="cap_a" x="10" y="18" text-anchor="start" font-family="Arial" font-size="3.18" fill="#0F172A">'
            '<tspan x="10" y="18">Long Top Header Caption Line</tspan>'
            '<tspan x="10" y="23.5">End Text</tspan>'
            '</text>'
            '<text id="cap_b" x="13" y="23.5" text-anchor="start" font-family="Arial" font-size="3.18" fill="#0E7C7B">'
            '<tspan x="13" y="23.5">Colliding Right Caption</tspan>'
            '<tspan x="13" y="29.0">Second Bottom Line</tspan>'
            '</text>',
            w_mm=120.0,
            h_mm=50.0,
        )
        rep_bad = audit_svg_geometry(svg_colliding)
        overlaps = [f for f in rep_bad["findings"] if f["code"] == "SVG_TEXT_OVERLAP"]
        self.assertEqual(len(overlaps), 1, rep_bad["findings"])
        self.assertEqual(
            {overlaps[0]["details"]["target_a"], overlaps[0]["details"]["target_b"]},
            {"cap_a", "cap_b"},
        )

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

    # ------------------------------------------------------------------
    # Codex Round 2 fixes: quoted/spaced local #fragment URLs, CDP payload
    # schema validation, rotated container & multiline corner containment
    # ------------------------------------------------------------------
    def test_external_review_quoted_spaced_local_fragment_urls_and_external_rejection(self) -> None:
        """BLOCKING #1: quoted/spaced local #fragment URLs pass review + CDP; real external URLs still fail."""
        self._require_chrome()
        with tempfile.TemporaryDirectory(prefix="scifig_r2_b1_urls_") as td:
            base = Path(td)
            safe_svg = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<svg xmlns="http://www.w3.org/2000/svg" width="120mm" height="60mm" viewBox="0 0 120 60">'
                '<defs><linearGradient id="grad"><stop offset="0%" stop-color="#E0F2FE"/>'
                '<stop offset="100%" stop-color="#BAE6FD"/></linearGradient></defs>'
                '<style>.card { fill: /* local */ url( \'#grad\' ); }</style>'
                '<rect x="0" y="0" width="120" height="60" fill="#FFFFFF"/>'
                '<rect x="6" y="8" width="22" height="12" style="fill:url(\'#grad\')"/>'
                '<rect x="34" y="8" width="22" height="12" style="fill:url( #grad )"/>'
                '<rect x="62" y="8" width="22" height="12" fill="url( \'#grad\' )"/>'
                '<rect x="90" y="8" width="22" height="12" class="card"/>'
                '<text id="lbl_ok" x="60" y="40" text-anchor="middle" font-family="Arial" font-size="3.18" fill="#0F172A">'
                'Local Fragment Gradients</text>'
                '</svg>'
            )
            safe_path = base / "local_frag.svg"
            safe_path.write_text(safe_svg, encoding="utf-8")
            rep_ok = review_external_figure(safe_path, journal="nature_double", check_svg_geometry=True)
            self.assertNotIn("SVG_EXTERNAL_LINK", {f["code"] for f in rep_ok["findings"]}, rep_ok["findings"])
            self.assertEqual(rep_ok["status"], "PASS", rep_ok["findings"])
            self.assertTrue(rep_ok["metrics"]["svg_geometry_audit"]["checked"])
            self.assertEqual(rep_ok["metrics"]["svg_geometry_audit"]["status"], "PASS")

            evil_cases = (
                ("http_quoted", '<rect x="10" y="10" width="20" height="10" style="fill:url(\'http://evil/x\')"/>'),
                ("file_scheme", '<rect x="10" y="10" width="20" height="10" style="fill:url(file:///c:/x)"/>'),
                ("css_import", '<style>@import url("http://evil/a.css");</style>'),
                ("data_html", '<rect x="10" y="10" width="20" height="10" style="fill:url(data:text/html,x)"/>'),
                ("attr_http", '<rect x="10" y="10" width="20" height="10" fill="url(\'http://evil/x\')"/>'),
                ("unclosed_url", '<rect x="10" y="10" width="20" height="10" style="fill:url(http://evil/x"/>'),
                ("hex_escaped_import", '<style>@\\69 mport "http://evil/a.css";</style>'),
            )
            for name, snippet in evil_cases:
                with self.subTest(case=name):
                    p = base / f"evil_{name}.svg"
                    p.write_text(
                        _svg_wrap(
                            f'{snippet}<text id="t" x="60" y="40" font-family="Arial" font-size="3.18" fill="#0F172A">X</text>'
                        ),
                        encoding="utf-8",
                    )
                    with patch(
                        "sci_fig.validation.svg_bbox_guard.audit_svg_geometry",
                        side_effect=AssertionError("CDP must be blocked when external ref is present"),
                    ):
                        rep_evil = review_external_figure(p, journal="nature_double", check_svg_geometry=True)
                    self.assertEqual(rep_evil["status"], "FAIL", rep_evil)
                    self.assertIn("SVG_EXTERNAL_LINK", {f["code"] for f in rep_evil["findings"]}, rep_evil["findings"])
                    self.assertEqual(rep_evil["metrics"]["svg_geometry_audit"]["status"], "BLOCKED_EXTERNAL_REF")
                    self.assertFalse(rep_evil["metrics"]["svg_geometry_audit"]["checked"])

    def test_malformed_cdp_payload_schema_fails_closed(self) -> None:
        """Round 2 suggestion: empty or malformed eval_svg_metrics payloads must return ERROR, never PASS."""
        svg = _svg_wrap('<text id="t" x="20" y="25" font-family="Arial" font-size="3.18">OK</text>')
        bad_payloads = (
            ("empty_dict", {}),
            ("none_svg_rect_px", {"svg_rect_px": None}),
            ("zero_svg_rect_px", {"svg_rect_px": {"width": 0, "height": 50}, "texts": []}),
            ("bad_texts_type", {"svg_rect_px": {"width": 100, "height": 50}, "texts": "oops"}),
            ("bad_text_rect", {"svg_rect_px": {"width": 100, "height": 50}, "texts": [{"id": "t", "rect": None}]}),
        )
        for name, payload in bad_payloads:
            with self.subTest(case=name), patch(
                "sci_fig.validation.svg_bbox_guard.find_chrome_bin", return_value=Path("chrome.exe")
            ), patch(
                "sci_fig.export.chrome_session.PersistentChromePreview.eval_svg_metrics",
                return_value=payload,
            ):
                rep = audit_svg_geometry(svg)
                self.assertEqual(rep["status"], "ERROR", f"{name}: {rep}")
                self.assertFalse(rep["checked"], f"{name}: {rep}")
                self.assertTrue(rep["available"], f"{name}: {rep}")
                self.assertTrue(
                    any(f["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and f["severity"] == "error" for f in rep["findings"]),
                    f"{name}: {rep['findings']}",
                )

    def test_rotated_container_and_multiline_corner_containment(self) -> None:
        """Round 2 suggestion: rotated rounded-rect/ellipse and multiline corner protrusion checks."""
        self._require_chrome()
        svg = _svg_wrap(
            # 1. Rotated rounded-rect (30 deg around (28, 25)) with unrotated text protruding past rotated edges/corners
            #    while remaining inside the container's world AABB!
            '<rect id="rot_rect_ovf_bg" x="18" y="21" width="20" height="8" rx="3" ry="3" '
            'transform="rotate(30 28 25)" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="0.25"/>'
            '<text id="rot_rect_ovf" x="28" y="26.0" text-anchor="middle" font-family="Arial" font-size="3.18" fill="#0F172A">'
            'CATALYST</text>'
            # 2. Rotated ellipse (30 deg around (72, 25)) with unrotated text protruding outside rotated ellipse boundary
            '<ellipse id="rot_ell_ovf_bg" cx="72" cy="25" rx="11" ry="4.5" '
            'transform="rotate(30 72 25)" fill="#F5F3FF" stroke="#7C3AED" stroke-width="0.25"/>'
            '<text id="rot_ell_ovf" x="72" y="26.0" text-anchor="middle" font-family="Arial" font-size="3.18" fill="#0F172A">'
            'REACTION</text>'
            # 3. Centered short text inside rotated rounded-rect -> MUST pass cleanly
            '<rect id="rot_rect_ok_bg" x="18" y="42" width="20" height="9" rx="3" ry="3" '
            'transform="rotate(30 28 46.5)" fill="#ECFDF5" stroke="#059669" stroke-width="0.25"/>'
            '<text id="rot_rect_ok" x="28" y="47.5" text-anchor="middle" font-family="Arial" font-size="2.8" fill="#0F172A">'
            'Fe</text>'
            # 4. Co-rotated text cleanly inside rotated rounded-rect -> MUST pass cleanly
            '<g transform="rotate(30 72 46.5)">'
            '<rect id="rot_both_ok_bg" x="58" y="42" width="28" height="9" rx="3" ry="3" '
            'fill="#ECFDF5" stroke="#059669" stroke-width="0.25"/>'
            '<text id="rot_both_ok" x="72" y="47.5" text-anchor="middle" font-family="Arial" font-size="2.8" fill="#0F172A">'
            'Catalyst</text>'
            '</g>'
            # 5. Multiline text inside rounded container where line 1's bottom corners protrude outside rx=5 arc
            #    while staying strictly inside the outer rectangle [98, 20, 116, 31] on all 4 edges!
            '<rect id="ml_round_ovf_bg" x="98" y="20" width="18" height="11" rx="5" ry="5" '
            'fill="#FEF3C7" stroke="#D97706" stroke-width="0.25"/>'
            '<text id="ml_round_ovf" x="107" y="24.2" text-anchor="middle" font-family="Arial" font-size="3.1" fill="#0F172A">'
            '<tspan x="107" y="24.2">Fe</tspan>'
            '<tspan x="107" y="29.8">CATALYST</tspan>'
            '</text>',
            w_mm=125.0,
            h_mm=60.0,
        )
        meas = measure_svg_text_geometry(svg)
        self.assertTrue(meas["available"])
        by_id = {t["id"]: t for t in meas["texts"]}
        # Confirm all 3 overflow counterexamples stay strictly inside their containers' world AABBs
        for tid in ("rot_rect_ovf", "rot_ell_ovf", "ml_round_ovf"):
            tr = by_id[tid]["rect"]
            cr = by_id[tid]["container"]["rect"]
            self.assertGreater(tr["x0"], cr["x0"], f"{tid} should be inside world AABB left")
            self.assertLess(tr["x1"], cr["x1"], f"{tid} should be inside world AABB right")
            self.assertGreater(tr["y0"], cr["y0"], f"{tid} should be inside world AABB top")
            self.assertLess(tr["y1"], cr["y1"], f"{tid} should be inside world AABB bottom")

        rep = audit_svg_geometry(svg)
        ovf_by_id = {f["target_id"]: f for f in rep["findings"] if f["code"] == "SVG_TEXT_OVERFLOWS_CONTAINER"}
        self.assertEqual(set(ovf_by_id.keys()), {"rot_rect_ovf", "rot_ell_ovf", "ml_round_ovf"}, rep["findings"])
        self.assertNotIn("rot_rect_ok", ovf_by_id)
        self.assertNotIn("rot_both_ok", ovf_by_id)
        ml_corners = ovf_by_id["ml_round_ovf"]["details"].get("corner_protrusions_mm") or {}
        self.assertTrue(
            any(k.startswith("line1_") for k in ml_corners),
            f"Expected per-line line1_* corner protrusion on ml_round_ovf, got {ml_corners}",
        )

    def test_r3_blocker4_external_ref_marker_end_and_data_uri_mask_semicolon(self) -> None:
        """R3 BLOCKING #4 + Suggestion #2: catch marker-end/cursor external refs & allow data:image/png;base64 in style."""
        import base64
        from sci_fig.validation.external_review import _css_has_external_ref

        # Valid 1x1 PNG data URI (contains `;base64,` which naive `;` split used to truncate!)
        tiny_png_b64 = base64.b64encode(
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00"
            b"\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
        ).decode("ascii")
        safe_data_uri = f"data:image/png;base64,{tiny_png_b64}"

        with tempfile.TemporaryDirectory(prefix="r3_b4_extref_") as td:
            # 1. marker-end external URL MUST trigger SVG_EXTERNAL_LINK and block CDP!
            marker_svg = _svg_wrap(
                '<line x1="10" y1="20" x2="80" y2="20" stroke="#0F172A" '
                'marker-end="url(https://evil.example/marker.svg#arrow)"/>'
                '<text x="20" y="40" font-family="Arial" font-size="3.18" fill="#0F172A">Marker</text>'
            )
            marker_p = Path(td) / "marker_ext.svg"
            marker_p.write_text(marker_svg, encoding="utf-8")
            with patch(
                "sci_fig.validation.svg_bbox_guard.audit_svg_geometry",
                side_effect=AssertionError("CDP must NOT run when marker-end has external URL"),
            ):
                rep_m = review_external_figure(marker_p, journal="nature_double", check_svg_geometry=True)
            self.assertEqual(rep_m["status"], "FAIL", rep_m["findings"])
            self.assertTrue(any(f["code"] == "SVG_EXTERNAL_LINK" for f in rep_m["findings"]), rep_m["findings"])
            self.assertEqual(rep_m["metrics"]["svg_geometry_audit"]["status"], "BLOCKED_EXTERNAL_REF")

            # 2. cursor external URL MUST also trigger SVG_EXTERNAL_LINK and block CDP!
            cursor_svg = _svg_wrap(
                '<rect x="10" y="10" width="30" height="20" cursor="url(https://evil.example/a.cur), pointer" fill="#CBD5E1"/>'
                '<text x="20" y="45" font-family="Arial" font-size="3.18" fill="#0F172A">Cursor</text>'
            )
            cursor_p = Path(td) / "cursor_ext.svg"
            cursor_p.write_text(cursor_svg, encoding="utf-8")
            with patch(
                "sci_fig.validation.svg_bbox_guard.audit_svg_geometry",
                side_effect=AssertionError("CDP must NOT run when cursor has external URL"),
            ):
                rep_c = review_external_figure(cursor_p, journal="nature_double", check_svg_geometry=True)
            self.assertEqual(rep_c["status"], "FAIL", rep_c["findings"])
            self.assertTrue(any(f["code"] == "SVG_EXTERNAL_LINK" for f in rep_c["findings"]), rep_c["findings"])

            # 3. Legitimate inline style="mask:url(data:image/png;base64,...);fill:#0F172A" MUST NOT false-positive!
            mask_svg = _svg_wrap(
                f'<rect x="10" y="10" width="20" height="10" style="mask:url({safe_data_uri});fill:#0F172A"/>'
                '<text x="20" y="40" font-family="Arial" font-size="3.18" fill="#0F172A">Safe mask</text>'
            )
            mask_p = Path(td) / "safe_data_mask.svg"
            mask_p.write_text(mask_svg, encoding="utf-8")
            rep_ok = review_external_figure(mask_p, journal="nature_double", check_svg_geometry=True)
            self.assertEqual(
                [f for f in rep_ok["findings"] if f["code"] == "SVG_EXTERNAL_LINK"],
                [],
                rep_ok["findings"],
            )
            self.assertNotEqual(rep_ok["metrics"]["svg_geometry_audit"]["status"], "BLOCKED_EXTERNAL_REF")

        # 4. Linear-time single-pass scan on repeated unclosed `url(` inputs
        self.assertTrue(_css_has_external_ref("url(a " * 300))

    def test_r3_suggestion1_cdp_payload_reversed_rect_missing_id_text_and_bad_spans(self) -> None:
        """R3 Suggestion #1: reversed rect, missing id/text, and malformed spans=[None] must fail closed."""
        svg = _svg_wrap(
            '<text id="ok" x="20" y="25" font-family="Arial" font-size="3.18" fill="#0F172A">Label</text>'
        )
        bad_payloads = [
            (
                "reversed_rect_missing_id_text",
                {
                    "svg_rect_px": {"width": 400.0, "height": 200.0},
                    "texts": [{"rect": {"x0": 30.0, "y0": 20.0, "x1": 10.0, "y1": 10.0}}],
                },
            ),
            (
                "spans_contains_none",
                {
                    "svg_rect_px": {"width": 400.0, "height": 200.0},
                    "texts": [
                        {
                            "id": "ok",
                            "text": "Label",
                            "rect": {"x0": 10.0, "y0": 10.0, "x1": 30.0, "y1": 20.0},
                            "spans": [None],
                        }
                    ],
                },
            ),
            (
                "bad_container_rect",
                {
                    "svg_rect_px": {"width": 400.0, "height": 200.0},
                    "texts": [
                        {
                            "id": "ok",
                            "text": "Label",
                            "rect": {"x0": 10.0, "y0": 10.0, "x1": 30.0, "y1": 20.0},
                            "container": {"id": "c1", "rect": {"x0": 50.0, "y0": 10.0, "x1": 10.0, "y1": 20.0}},
                        }
                    ],
                },
            ),
            (
                "span_line_is_none",
                {
                    "svg_rect_px": {"width": 400.0, "height": 200.0},
                    "texts": [
                        {
                            "id": "ok",
                            "text": "Label",
                            "rect": {"x0": 10.0, "y0": 10.0, "x1": 30.0, "y1": 20.0},
                            "spans": [{"text": "Label", "rect": {"x0": 10.0, "y0": 10.0, "x1": 20.0, "y1": 20.0}, "line": None}],
                        }
                    ],
                },
            ),
            (
                "span_line_is_bool",
                {
                    "svg_rect_px": {"width": 400.0, "height": 200.0},
                    "texts": [
                        {
                            "id": "ok",
                            "text": "Label",
                            "rect": {"x0": 10.0, "y0": 10.0, "x1": 30.0, "y1": 20.0},
                            "spans": [{"text": "Label", "rect": {"x0": 10.0, "y0": 10.0, "x1": 20.0, "y1": 20.0}, "line": True}],
                        }
                    ],
                },
            ),
            (
                "span_local_rect_reversed",
                {
                    "svg_rect_px": {"width": 400.0, "height": 200.0},
                    "texts": [
                        {
                            "id": "ok",
                            "text": "Label",
                            "rect": {"x0": 10.0, "y0": 10.0, "x1": 30.0, "y1": 20.0},
                            "spans": [
                                {
                                    "text": "Label",
                                    "rect": {"x0": 10.0, "y0": 10.0, "x1": 20.0, "y1": 20.0},
                                    "local_rect": {"x0": 30.0, "y0": 10.0, "x1": 10.0, "y1": 20.0},
                                    "line": 0,
                                }
                            ],
                        }
                    ],
                },
            ),
            (
                "container_id_not_str",
                {
                    "svg_rect_px": {"width": 400.0, "height": 200.0},
                    "texts": [
                        {
                            "id": "ok",
                            "text": "Label",
                            "rect": {"x0": 10.0, "y0": 10.0, "x1": 30.0, "y1": 20.0},
                            "container": {"id": 123, "rect": {"x0": 5.0, "y0": 5.0, "x1": 40.0, "y1": 30.0}},
                        }
                    ],
                },
            ),
            (
                "span_missing_text",
                {
                    "svg_rect_px": {"width": 400.0, "height": 200.0},
                    "texts": [
                        {
                            "id": "ok",
                            "text": "Label",
                            "rect": {"x0": 10.0, "y0": 10.0, "x1": 30.0, "y1": 20.0},
                            "spans": [{"rect": {"x0": 10.0, "y0": 10.0, "x1": 20.0, "y1": 20.0}, "line": 0}],
                        }
                    ],
                },
            ),
        ]
        for name, payload in bad_payloads:
            with self.subTest(case=name):
                from unittest.mock import MagicMock

                fake_sess = MagicMock()
                fake_sess.eval_svg_metrics.return_value = payload
                with patch("sci_fig.validation.svg_bbox_guard.find_chrome_bin", return_value=Path("chrome.exe")), \
                     patch("sci_fig.validation.svg_bbox_guard.get_preview_chrome", return_value=fake_sess):
                    rep = audit_svg_geometry(svg)
                self.assertEqual(rep["status"], "ERROR", f"{name}: {rep}")
                self.assertFalse(rep["checked"], f"{name}: {rep}")
                self.assertTrue(
                    any(f["code"] == "SVG_GEOMETRY_AUDIT_FAILED" and f["severity"] == "error" for f in rep["findings"]),
                    rep,
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
