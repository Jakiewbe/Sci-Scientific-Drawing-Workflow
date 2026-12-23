"""Phase 41D tests: Persistent Chrome CDP fast preview & overlay-only incremental base-layer cache."""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

import numpy as np
import psutil
from PIL import Image, ImageDraw
from pptx import Presentation

from sci_fig.backends import external_svg as ext_svg_mod
from sci_fig.backends.capabilities import find_chrome_bin
from sci_fig.compositor.cache import (
    clear_open_layer_cache,
    compute_external_image_layer_key,
    compute_external_svg_layer_key,
    open_layer_cache_stats,
)
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.export.chrome_session import (
    ChromeSessionUnavailable,
    PersistentChromePreview,
    _SimpleWebSocket,
    get_preview_chrome,
    shutdown_preview_chrome,
)
from sci_fig.export.publication import (
    _run_chrome_pdf,
    _run_chrome_raster,
    export_figure_project,
    rasterize_svg_fast,
)
from sci_fig.flow_specs import flow_to_ir
from sci_fig.validation.critique import audit_figure_project


def _make_test_png(path: Path, color: tuple[int, int, int], accent: tuple[int, int, int], size=(640, 480)) -> None:
    im = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(im)
    draw.rectangle([40, 40, size[0] - 40, size[1] - 40], outline=accent, width=12)
    draw.ellipse([size[0] // 3, size[1] // 4, 2 * size[0] // 3, 3 * size[1] // 4], fill=accent)
    im.save(path, format="PNG")


def _make_test_plot_svg(path: Path, label: str = "Signal (a.u.)", stroke: str = "#1D4ED8") -> str:
    content = (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 120 80">'
        '<defs>'
        '<clipPath id="clip_plot"><rect x="10" y="8" width="100" height="58"/></clipPath>'
        '<circle id="marker_dot" r="2.5" fill="#DC2626"/>'
        '</defs>'
        f'<style>.trace {{ fill: none; stroke: {stroke}; stroke-width: 2.2; }}</style>'
        '<rect x="10" y="8" width="100" height="58" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="0.8"/>'
        '<path class="trace" clip-path="url(#clip_plot)" d="M 14 56 L 42 36 L 74 44 L 106 18"/>'
        '<use xlink:href="#marker_dot" x="42" y="36"/>'
        '<use xlink:href="#marker_dot" x="106" y="18"/>'
        f'<text x="60" y="75" text-anchor="middle" font-family="Arial" font-size="7" fill="#0F172A">{label}</text>'
        '</svg>'
    )
    path.write_text(content, encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_svg_with_embedded_image(w_mm: float, h_mm: float, accent: str = "#2563EB") -> str:
    buf = io.BytesIO()
    im = Image.new("RGB", (96, 64), (240, 248, 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle([10, 10, 86, 54], fill=(220, 38, 38))
    im.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{w_mm}mm" height="{h_mm}mm" viewBox="0 0 {w_mm} {h_mm}">'
        f'<rect x="0" y="0" width="{w_mm}" height="{h_mm}" fill="#FFFFFF"/>'
        f'<rect x="8" y="8" width="42" height="28" fill="{accent}"/>'
        f'<image x="60" y="8" width="54" height="36" xlink:href="data:image/png;base64,{b64}"/>'
        f'<text x="14" y="64" font-family="Arial" font-size="6.5" fill="#0F172A">Persistent CDP Preview</text>'
        '</svg>'
    )


def _ws_server_pack(opcode: int, payload: bytes, *, fin: bool = True) -> bytes:
    b0 = (0x80 if fin else 0x00) | (opcode & 0x0F)
    n = len(payload)
    if n < 126:
        hdr = bytes([b0, n])
    elif n < 65536:
        hdr = bytes([b0, 126]) + struct.pack("!H", n)
    else:
        hdr = bytes([b0, 127]) + struct.pack("!Q", n)
    return hdr + payload


def _ws_server_read_frame(conn: socket.socket) -> tuple[bool, int, bytes]:
    def _exact(k: int) -> bytes:
        buf = bytearray()
        while len(buf) < k:
            chunk = conn.recv(k - len(buf))
            if not chunk:
                raise EOFError("client closed")
            buf.extend(chunk)
        return bytes(buf)

    b0, b1 = _exact(2)
    fin = bool(b0 & 0x80)
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    length = b1 & 0x7F
    if length == 126:
        length = struct.unpack("!H", _exact(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _exact(8))[0]
    mask = _exact(4) if masked else b""
    data = bytearray(_exact(length))
    if masked:
        for i in range(length):
            data[i] ^= mask[i & 3]
    return fin, opcode, bytes(data)


class Rfc6455WebSocketTests(unittest.TestCase):
    def test_non_loopback_rejected(self) -> None:
        with self.assertRaises(ChromeSessionUnavailable):
            _SimpleWebSocket.connect("ws://example.com:9222/devtools/page/1", timeout=1.0)

    def test_7bit_16bit_64bit_fragmented_ping_pong_and_close(self) -> None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        server_received: list[tuple[int, bytes]] = []
        server_err: list[Exception] = []

        def _run_server() -> None:
            try:
                conn, _ = srv.accept()
                with conn:
                    conn.settimeout(5.0)
                    raw = b""
                    while b"\r\n\r\n" not in raw:
                        raw += conn.recv(4096)
                    headers = {}
                    for line in raw.decode("iso-8859-1").split("\r\n")[1:]:
                        if ":" in line:
                            k, v = line.split(":", 1)
                            headers[k.strip().lower()] = v.strip()
                    key = headers["sec-websocket-key"]
                    accept = base64.b64encode(
                        hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
                    ).decode("ascii")
                    conn.sendall(
                        (
                            "HTTP/1.1 101 Switching Protocols\r\n"
                            "Upgrade: websocket\r\n"
                            "Connection: Upgrade\r\n"
                            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                        ).encode("ascii")
                    )

                    # Read 3 client frames (7-bit, 16-bit, 64-bit lengths)
                    for _ in range(3):
                        _, op, data = _ws_server_read_frame(conn)
                        server_received.append((op, data))

                    # Send a fragmented message with an interleaved PING in the middle!
                    conn.sendall(_ws_server_pack(0x1, b"hello-", fin=False))
                    conn.sendall(_ws_server_pack(0x9, b"ping-check", fin=True))
                    _, pong_op, pong_data = _ws_server_read_frame(conn)
                    server_received.append((pong_op, pong_data))
                    conn.sendall(_ws_server_pack(0x0, b"fragmented-" + (b"X" * 70000), fin=True))

                    # Then send a CLOSE frame
                    conn.sendall(_ws_server_pack(0x8, struct.pack("!H", 1000), fin=True))
            except Exception as exc:
                server_err.append(exc)
            finally:
                srv.close()

        th = threading.Thread(target=_run_server, daemon=True)
        th.start()

        ws = _SimpleWebSocket.connect(f"ws://127.0.0.1:{port}/devtools/page/test", timeout=5.0)
        try:
            msg_7 = "short"
            msg_16 = "M" * 300
            msg_64 = "L" * 70000
            ws.send_text(msg_7)
            ws.send_text(msg_16)
            ws.send_text(msg_64)

            reply = ws.recv_text(timeout=5.0)
            self.assertEqual(reply, "hello-fragmented-" + ("X" * 70000))

            with self.assertRaises(ConnectionError):
                ws.recv_text(timeout=5.0)
        finally:
            ws.close()
        th.join(timeout=5.0)
        self.assertEqual(server_err, [])
        self.assertEqual(server_received[0], (0x1, b"short"))
        self.assertEqual(server_received[1], (0x1, b"M" * 300))
        self.assertEqual(server_received[2], (0x1, b"L" * 70000))
        self.assertEqual(server_received[3], (0xA, b"ping-check"))


class PersistentChromePreviewTests(unittest.TestCase):
    def tearDown(self) -> None:
        shutdown_preview_chrome()

    def test_persistent_cdp_accuracy_speed_transparency_and_clean_shutdown(self) -> None:
        chrome = find_chrome_bin()
        if chrome is None:
            self.skipTest("Chrome/Edge binary not available on host")

        svg1 = _make_svg_with_embedded_image(180.0, 90.0, accent="#2563EB")
        svg2 = _make_svg_with_embedded_image(180.1, 90.1, accent="#059669")  # odd pixel width at 300 DPI (2127 px, scale=2)
        svg_trans = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<svg xmlns="http://www.w3.org/2000/svg" width="80mm" height="60mm" viewBox="0 0 80 60">'
            '<circle cx="40" cy="30" r="16" fill="#1D4ED8"/>'
            '</svg>'
        )

        # Cold isolated reference timing
        t0 = time.perf_counter()
        ref1 = _run_chrome_raster(chrome, svg1, 180.0, 90.0, 300)
        cold_ms = (time.perf_counter() - t0) * 1000.0

        # Frame 1 via persistent Chrome CDP (includes one-time browser launch)
        t0 = time.perf_counter()
        cdp1 = rasterize_svg_fast(svg1, 180.0, 90.0, dpi=300)
        cdp_first_ms = (time.perf_counter() - t0) * 1000.0

        # Frame 2 (warm, same dims)
        t0 = time.perf_counter()
        cdp1_warm = rasterize_svg_fast(svg1, 180.0, 90.0, dpi=300)
        warm_ms = (time.perf_counter() - t0) * 1000.0

        self.assertEqual(cdp1.size, ref1.size)
        self.assertEqual(cdp1_warm.size, ref1.size)
        self.assertEqual(cdp1_warm.mode, "RGB")
        diff1 = float(np.mean(np.abs(np.asarray(ref1, dtype=np.float32) - np.asarray(cdp1_warm, dtype=np.float32))))
        self.assertLess(diff1, 2.0, f"Mean abs pixel diff {diff1:.4f} >= 2.0")

        # Odd dimensions at scale=2
        ref2 = _run_chrome_raster(chrome, svg2, 180.1, 90.1, 300)
        t0 = time.perf_counter()
        cdp2 = rasterize_svg_fast(svg2, 180.1, 90.1, dpi=300)
        warm2_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(cdp2.size, ref2.size)
        diff2 = float(np.mean(np.abs(np.asarray(ref2, dtype=np.float32) - np.asarray(cdp2, dtype=np.float32))))
        self.assertLess(diff2, 2.0, f"Odd-size mean abs pixel diff {diff2:.4f} >= 2.0")

        # Warm CDP frame must be measurably faster than cold isolated subprocess
        self.assertLess(
            warm_ms,
            cold_ms * 0.65,
            f"Expected warm CDP ({warm_ms:.1f}ms) noticeably faster than cold isolated ({cold_ms:.1f}ms)",
        )
        print(
            f"\n[BENCHMARK CDP] isolated_cold={cold_ms:.1f}ms, cdp_first={cdp_first_ms:.1f}ms, "
            f"cdp_warm={warm_ms:.1f}ms, cdp_warm_odd={warm2_ms:.1f}ms, "
            f"speedup={cold_ms / max(warm_ms, 0.1):.2f}x, diff1={diff1:.4f}, diff2={diff2:.4f}"
        )

        # Transparent RGBA mode: corner alpha == 0, circle center alpha == 255
        tr_im = rasterize_svg_fast(svg_trans, 80.0, 60.0, dpi=150, transparent=True)
        self.assertEqual(tr_im.mode, "RGBA")
        self.assertEqual(tr_im.size, (round(80.0 * 150 / 25.4), round(60.0 * 150 / 25.4)))
        self.assertEqual(tr_im.getpixel((0, 0))[3], 0)
        self.assertEqual(tr_im.getpixel((tr_im.width // 2, tr_im.height // 2))[3], 255)

        # Verify background state resets cleanly when switching back to opaque RGB
        op_im = rasterize_svg_fast(svg_trans, 80.0, 60.0, dpi=150, transparent=False)
        self.assertEqual(op_im.mode, "RGB")
        self.assertEqual(op_im.getpixel((0, 0)), (255, 255, 255))

        # Capture full process tree + temp dir before explicit shutdown
        sess = get_preview_chrome()
        root_pid = sess.pid
        temp_dir = sess.temp_dir
        self.assertIsNotNone(root_pid)
        self.assertIsNotNone(temp_dir)
        assert root_pid is not None and temp_dir is not None
        self.assertTrue(temp_dir.exists())
        tree_pids = [root_pid] + [c.pid for c in psutil.Process(root_pid).children(recursive=True)]

        shutdown_preview_chrome()
        surviving = [p for p in tree_pids if psutil.pid_exists(p)]
        self.assertEqual(surviving, [], f"Lingering Chrome PIDs after shutdown: {surviving}")
        self.assertFalse(temp_dir.exists(), f"Temp dir still exists after shutdown: {temp_dir}")

    def test_crash_recovery_single_retry_and_idle_cleanup(self) -> None:
        chrome = find_chrome_bin()
        if chrome is None:
            self.skipTest("Chrome/Edge binary not available on host")

        svg = _make_svg_with_embedded_image(90.0, 60.0)
        sess = PersistentChromePreview(chrome_bin=chrome, idle_timeout_sec=0.4)
        try:
            im1 = sess.render_svg_png(svg, 90.0, 60.0, 150)
            first_pid = sess.pid
            self.assertIsNotNone(first_pid)
            assert first_pid is not None

            # Simulate unexpected browser crash by killing the Chrome process tree externally
            root = psutil.Process(first_pid)
            for p in root.children(recursive=True) + [root]:
                try:
                    p.kill()
                except psutil.Error:
                    pass
            psutil.wait_procs([root], timeout=3.0)

            # Next render must automatically restart and succeed cleanly
            im2 = sess.render_svg_png(svg, 90.0, 60.0, 150)
            second_pid = sess.pid
            self.assertIsNotNone(second_pid)
            self.assertNotEqual(first_pid, second_pid)
            self.assertEqual(im1.size, im2.size)

            # Wait past idle_timeout_sec -> session must auto-close and remove temp dir
            td = sess.temp_dir
            assert td is not None and second_pid is not None
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline and sess.is_alive:
                time.sleep(0.05)
            self.assertFalse(sess.is_alive)
            self.assertFalse(psutil.pid_exists(second_pid))
            self.assertFalse(td.exists())
        finally:
            sess.close()

    def test_fallback_on_chrome_session_unavailable_and_publication_isolation(self) -> None:
        chrome = find_chrome_bin()
        if chrome is None:
            self.skipTest("Chrome/Edge binary not available on host")

        with tempfile.TemporaryDirectory(prefix="scifig_p41d_pub_") as td:
            pdir = Path(td) / "fig.project"
            pdir.mkdir()
            svg = _make_svg_with_embedded_image(120.0, 70.0)
            (pdir / "figure_editable.svg").write_text(svg, encoding="utf-8")

            # 1. Fallback to _run_chrome_raster when ChromeSessionUnavailable is raised
            with patch(
                "sci_fig.export.chrome_session.PersistentChromePreview.render_svg_png",
                side_effect=ChromeSessionUnavailable("CDP blocked in sandbox"),
            ) as mock_cdp, patch(
                "sci_fig.export.publication._run_chrome_raster",
                wraps=_run_chrome_raster,
            ) as spy_isolated:
                im = rasterize_svg_fast(svg, 120.0, 70.0, dpi=150)
                self.assertEqual(im.size, (round(120.0 * 150 / 25.4), round(70.0 * 150 / 25.4)))
                self.assertEqual(mock_cdp.call_count, 1)
                self.assertEqual(spy_isolated.call_count, 1)

                res_fb = export_figure_project(
                    pdir, formats=("png",), dpi=150, out_dir=pdir / "fb_exp", fast_preview=True
                )
                self.assertTrue(res_fb["ok"])
                self.assertEqual(mock_cdp.call_count, 2)
                self.assertEqual(spy_isolated.call_count, 2)

            # 2. Safety invariant: publication default (fast_preview=False) NEVER touches CDP
            with patch(
                "sci_fig.export.chrome_session.get_preview_chrome",
                side_effect=AssertionError("CDP must NOT be touched when fast_preview=False"),
            ):
                res_pub = export_figure_project(
                    pdir, formats=("pdf", "png", "tiff"), dpi=300, out_dir=pdir / "pub_exp"
                )
                self.assertTrue(res_pub["ok"])
                self.assertEqual(set(res_pub["outputs"]), {"pdf", "png", "tiff"})

            # 3. Safety invariant: even with fast_preview=True, PDF and TIFF ALWAYS use isolated Chrome!
            with patch(
                "sci_fig.export.publication._run_chrome_pdf", wraps=_run_chrome_pdf
            ) as spy_pdf, patch(
                "sci_fig.export.publication._run_chrome_raster", wraps=_run_chrome_raster
            ) as spy_ras, patch(
                "sci_fig.export.chrome_session.PersistentChromePreview.render_svg_png",
                wraps=get_preview_chrome(chrome).render_svg_png,
            ) as spy_cdp:
                # PDF + TIFF only with fast_preview=True -> 0 CDP calls!
                res_pt = export_figure_project(
                    pdir, formats=("pdf", "tiff"), dpi=300, out_dir=pdir / "pt_exp", fast_preview=True
                )
                self.assertTrue(res_pt["ok"])
                self.assertEqual(spy_pdf.call_count, 1)
                self.assertEqual(spy_ras.call_count, 1)
                self.assertEqual(spy_cdp.call_count, 0)

                # PNG-only with fast_preview=True -> uses CDP, 0 isolated raster calls!
                res_fast = export_figure_project(
                    pdir, formats=("png",), dpi=150, out_dir=pdir / "fast_exp", fast_preview=True
                )
                self.assertTrue(res_fast["ok"])
                self.assertEqual(spy_cdp.call_count, 1)
                self.assertEqual(spy_ras.call_count, 1)

                # PDF + PNG + TIFF with fast_preview=True -> PDF isolated, TIFF isolated, PNG via CDP!
                res_all = export_figure_project(
                    pdir, formats=("pdf", "png", "tiff"), dpi=300, out_dir=pdir / "all_exp", fast_preview=True
                )
                self.assertTrue(res_all["ok"])
                self.assertEqual(spy_pdf.call_count, 2)
                self.assertEqual(spy_ras.call_count, 2)
                self.assertEqual(spy_cdp.call_count, 2)


class OverlayIncrementalBaseLayerCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_open_layer_cache()
        self.tmp = tempfile.TemporaryDirectory(prefix="scifig_p41d_cache_")
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(clear_open_layer_cache)
        self.base = Path(self.tmp.name)
        self.png_path = self.base / "microscopy.png"
        self.svg_path = self.base / "plot.svg"
        self.flow_path = self.base / "flow.yaml"
        self.project = self.base / "figure.project"

        _make_test_png(self.png_path, color=(32, 64, 110), accent=(235, 160, 40), size=(900, 600))
        self.svg_sha = _make_test_plot_svg(self.svg_path, label="Baseline Signal", stroke="#1D4ED8")

    def _build_flow(
        self,
        *,
        overlay_text: str = "Catalyst interface",
        overlay_end: tuple[float, float] = (52.0, 74.0),
        crop_uv: list[float] | None = None,
        svg_w: float = 72.0,
    ) -> dict:
        img_asset: dict = {"model": "image", "image_file": "microscopy.png", "clip": "rounded", "corner_radius_mm": 2.0}
        if crop_uv is not None:
            img_asset["crop_uv"] = crop_uv
        return {
            "layout": "free_canvas",
            "style": "flat",
            "canvas": [180, 95],
            "font_family": "Arial",
            "steps": [
                {"id": "panel_img", "x": 8, "y": 8, "w": 76, "h": 54, "asset": img_asset},
                {
                    "id": "panel_svg",
                    "x": 96,
                    "y": 8,
                    "w": svg_w,
                    "h": 54,
                    "asset": {
                        "model": "plot_svg",
                        "svg_file": "plot.svg",
                        "plotting_tool": "matplotlib",
                    },
                },
            ],
            "overlays": [
                {
                    "type": "elbow_callout",
                    "id": "ov_callout",
                    "target": {"ref": "panel_img", "at": [0.5, 0.5]},
                    "end": list(overlay_end),
                    "text": overlay_text,
                    "font_size_pt": 8.0,
                },
                {
                    "type": "text",
                    "id": "ov_title",
                    "pos": [90.0, 86.0],
                    "text": "Free-canvas incremental compile",
                    "font_size_pt": 8.5,
                    "bold": True,
                },
            ],
        }

    def test_key_sensitivity_contract(self) -> None:
        base_params = {"image_file": "a.png", "fit": "contain", "clip": "none"}
        k0 = compute_external_image_layer_key("a" * 64, base_params, (10, 10, 40, 30), "schematic", "image_s1")
        self.assertNotEqual(k0, compute_external_image_layer_key("b" * 64, base_params, (10, 10, 40, 30), "schematic", "image_s1"))
        self.assertNotEqual(k0, compute_external_image_layer_key("a" * 64, {**base_params, "crop_uv": [0.1, 0.1, 0.9, 0.9]}, (10, 10, 40, 30), "schematic", "image_s1"))
        self.assertNotEqual(k0, compute_external_image_layer_key("a" * 64, {**base_params, "remove_bg": "white"}, (10, 10, 40, 30), "schematic", "image_s1"))
        self.assertNotEqual(k0, compute_external_image_layer_key("a" * 64, base_params, (10, 10, 42, 30), "schematic", "image_s1"))
        self.assertNotEqual(k0, compute_external_image_layer_key("a" * 64, base_params, (10, 10, 40, 30), "data_derived", "image_s1"))

        svg_p = {"svg_file": "p.svg", "svg_sha256": "c" * 64, "plotting_tool": "matplotlib"}
        s0 = compute_external_svg_layer_key("c" * 64, svg_p, (96, 8, 72, 54), "panel_svg", "obj_2", 300)
        self.assertNotEqual(s0, compute_external_svg_layer_key("d" * 64, svg_p, (96, 8, 72, 54), "panel_svg", "obj_2", 300))
        self.assertNotEqual(s0, compute_external_svg_layer_key("c" * 64, {**svg_p, "background": "white"}, (96, 8, 72, 54), "panel_svg", "obj_2", 300))
        self.assertNotEqual(s0, compute_external_svg_layer_key("c" * 64, svg_p, (96, 8, 74, 54), "panel_svg", "obj_2", 300))
        self.assertNotEqual(s0, compute_external_svg_layer_key("c" * 64, svg_p, (96, 8, 72, 54), "panel_svg", "obj_2", 600))

    def test_overlay_only_edit_hits_both_layers_matches_cold_and_invalidates_cleanly(self) -> None:
        chrome = find_chrome_bin()
        if chrome is None:
            self.skipTest("Chrome/Edge binary not available on host")

        # 1. Cold compile with external PNG + external SVG
        ir1 = flow_to_ir(self._build_flow(), self.flow_path, data_dir=self.base)
        img_nid = ir1["layout"]["nodes"][0]["node_id"]
        svg_nid = ir1["layout"]["nodes"][1]["node_id"]
        t0 = time.perf_counter()
        res1 = compile_figure_v1(ir1, self.project, base_dir=self.base, backend_tag="vector2d")
        cold_compile_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(res1["base_layers_cached"], [])
        self.assertTrue((self.project / ".cache" / "open_layers").is_dir())
        stats = open_layer_cache_stats()
        self.assertEqual(stats["external_image"]["entries"], 1)
        self.assertEqual(stats["external_svg"]["entries"], 1)

        # 2. Overlay-only edit (move + rename callout) -> BOTH base layers MUST hit cache, 0 Chrome SVG raster calls!
        flow_edited = self._build_flow(overlay_text="Moved active site", overlay_end=(62.0, 76.0))
        ir2 = flow_to_ir(flow_edited, self.flow_path, data_dir=self.base)
        with patch.object(
            ext_svg_mod,
            "rasterize_external_svg_to_png",
            wraps=ext_svg_mod.rasterize_external_svg_to_png,
        ) as spy_svg_ras:
            t0 = time.perf_counter()
            res2 = compile_figure_v1(ir2, self.project, base_dir=self.base, backend_tag="vector2d")
            warm_compile_ms = (time.perf_counter() - t0) * 1000.0
            self.assertEqual(spy_svg_ras.call_count, 0, "External SVG rasterizer should not run on overlay-only edit")

        self.assertEqual(set(res2["base_layers_cached"]), {img_nid, svg_nid})
        self.assertLess(
            warm_compile_ms,
            cold_compile_ms * 0.5,
            f"Expected cached compile ({warm_compile_ms:.1f}ms) much faster than cold ({cold_compile_ms:.1f}ms)",
        )
        print(
            f"\n[BENCHMARK CACHE] cold_compile={cold_compile_ms:.1f}ms, "
            f"overlay_only_cached={warm_compile_ms:.1f}ms, "
            f"speedup={cold_compile_ms / max(warm_compile_ms, 0.1):.2f}x"
        )

        # 3. Byte-identical SVG output vs completely cold non-cached compile of the exact same IR!
        cold_proj = self.base / "cold_verify.project"
        ir2_cold = flow_to_ir(flow_edited, self.flow_path, data_dir=self.base)
        res_cold = compile_figure_v1(
            ir2_cold, cold_proj, base_dir=self.base, backend_tag="vector2d", use_open_layer_cache=False
        )
        self.assertEqual(res_cold["base_layers_cached"], [])
        cached_svg_bytes = (self.project / "figure_editable.svg").read_bytes()
        cold_svg_bytes = (cold_proj / "figure_editable.svg").read_bytes()
        self.assertEqual(cached_svg_bytes, cold_svg_bytes, "Cached SVG output must be byte-identical to cold build")
        self.assertEqual(res2["svg_sha256"], res_cold["svg_sha256"])

        # Verify PPTX parity & full publication audit PASS on cached project
        prs = Presentation(str(self.project / "figure_editable.pptx"))
        shape_names = {sh.name for sh in prs.slides[0].shapes}
        self.assertIn(f"image_{img_nid}", shape_names)
        self.assertTrue(any(n.startswith("external_svg:") and n.endswith(":whole_panel_movable") for n in shape_names))
        audit = audit_figure_project(self.project, journal_preset="nature_double")
        self.assertEqual(audit["overall_status"], "PASS", audit["issues"])

        # 4. Cross-process disk cache hit (clear in-process LRU, edit overlay again -> still hits disk cache!)
        clear_open_layer_cache()
        flow_disk = self._build_flow(overlay_text="Disk cache hit", overlay_end=(58.0, 72.0))
        ir3 = flow_to_ir(flow_disk, self.flow_path, data_dir=self.base)
        with patch.object(
            ext_svg_mod,
            "rasterize_external_svg_to_png",
            side_effect=AssertionError("Disk cache hit must NOT invoke Chrome rasterizer"),
        ):
            res3 = compile_figure_v1(ir3, self.project, base_dir=self.base, backend_tag="vector2d")
        self.assertEqual(set(res3["base_layers_cached"]), {img_nid, svg_nid})

        # Compare disk-cached SVG against fresh cold non-cached compile -> still byte-identical!
        cold_disk_proj = self.base / "cold_disk_verify.project"
        ir3_cold = flow_to_ir(flow_disk, self.flow_path, data_dir=self.base)
        compile_figure_v1(
            ir3_cold, cold_disk_proj, base_dir=self.base, backend_tag="vector2d", use_open_layer_cache=False
        )
        self.assertEqual(
            (self.project / "figure_editable.svg").read_bytes(),
            (cold_disk_proj / "figure_editable.svg").read_bytes(),
        )

        # 5. Invalidation: change crop_uv -> img_nid misses, svg_nid STILL hits!
        ir_crop = flow_to_ir(
            self._build_flow(overlay_text="Cropped", crop_uv=[0.1, 0.1, 0.85, 0.85]),
            self.flow_path,
            data_dir=self.base,
        )
        res_crop = compile_figure_v1(ir_crop, self.project, base_dir=self.base, backend_tag="vector2d")
        self.assertEqual(res_crop["base_layers_cached"], [svg_nid])
        self.assertNotEqual(res_crop["svg_sha256"], res3["svg_sha256"])

        # 6. Invalidation: modify underlying PNG bytes on disk -> img_nid misses, svg_nid STILL hits!
        _make_test_png(self.png_path, color=(150, 30, 30), accent=(20, 200, 140), size=(900, 600))
        ir_new_png = flow_to_ir(
            self._build_flow(overlay_text="Updated PNG", crop_uv=[0.1, 0.1, 0.85, 0.85]),
            self.flow_path,
            data_dir=self.base,
        )
        res_new_png = compile_figure_v1(ir_new_png, self.project, base_dir=self.base, backend_tag="vector2d")
        self.assertEqual(res_new_png["base_layers_cached"], [svg_nid])
        self.assertNotEqual(res_new_png["svg_sha256"], res_crop["svg_sha256"])

        # 7. Invalidation: modify external SVG content & sha -> svg_nid misses, img_nid STILL hits!
        _make_test_plot_svg(self.svg_path, label="Updated Signal", stroke="#DC2626")
        ir_new_svg = flow_to_ir(
            self._build_flow(overlay_text="Updated SVG", crop_uv=[0.1, 0.1, 0.85, 0.85]),
            self.flow_path,
            data_dir=self.base,
        )
        res_new_svg = compile_figure_v1(ir_new_svg, self.project, base_dir=self.base, backend_tag="vector2d")
        self.assertEqual(res_new_svg["base_layers_cached"], [img_nid])

        # 8. Invalidation: change external SVG rect width -> svg_nid misses, img_nid STILL hits!
        ir_resize_svg = flow_to_ir(
            self._build_flow(
                overlay_text="Resized SVG", crop_uv=[0.1, 0.1, 0.85, 0.85], svg_w=68.0
            ),
            self.flow_path,
            data_dir=self.base,
        )
        res_resize_svg = compile_figure_v1(ir_resize_svg, self.project, base_dir=self.base, backend_tag="vector2d")
        self.assertEqual(res_resize_svg["base_layers_cached"], [img_nid])

        # 9. Disk cache corruption self-heals gracefully without crashing
        clear_open_layer_cache()
        for meta_file in (self.project / ".cache" / "open_layers").glob("*.meta.json"):
            meta_file.write_text("{corrupt json", encoding="utf-8")
        ir_heal = flow_to_ir(
            self._build_flow(
                overlay_text="Self-heal check", crop_uv=[0.1, 0.1, 0.85, 0.85], svg_w=68.0
            ),
            self.flow_path,
            data_dir=self.base,
        )
        res_heal = compile_figure_v1(ir_heal, self.project, base_dir=self.base, backend_tag="vector2d")
        self.assertEqual(res_heal["base_layers_cached"], [])
        # Re-running after heal hits both again!
        res_heal2 = compile_figure_v1(copy.deepcopy(ir_heal), self.project, base_dir=self.base, backend_tag="vector2d")
        self.assertEqual(set(res_heal2["base_layers_cached"]), {img_nid, svg_nid})


if __name__ == "__main__":
    unittest.main()
