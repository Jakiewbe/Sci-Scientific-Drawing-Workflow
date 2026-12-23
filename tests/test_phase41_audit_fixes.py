"""Phase 41 Wave-1 Audit Fix Regression Suite: locks all 11 HIGH & MEDIUM audit findings."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zipfile

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Mm, Pt
import trimesh
import yaml

from sci_fig import yaml_roundtrip
from sci_fig.asset_specs import asset_to_ir
from sci_fig.backends.mesh_shoot import shoot_external_mesh
from sci_fig.compositor.auto_layout import (
    resolve_declarative_free_canvas,
    solve_canvas_overlays,
    write_back_resolved_yaml,
)
from sci_fig.compositor.canvas_layout import canvas_marks, layer_rects
from sci_fig.design.reference_analyzer import extract_layout_skeleton, write_layout_skeleton_yaml
from sci_fig.export.chrome_session import get_preview_chrome, shutdown_preview_chrome
from sci_fig.flow_specs import build_flow, compile_flow_spec, flow_to_ir, load_flow_spec
from sci_fig.ir.validator import restrict_data_file_root
from sci_fig.pptx_bridge import import_from_pptx, sync_from_pptx
from sci_fig.preview_server import PreviewSession
from sci_fig.yaml_roundtrip import load_yaml_rt, patch_flow_yaml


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
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5.0) as resp:
            return resp.status, resp.read(), resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers.get("Content-Type", "")


def _make_png(path: Path, size: tuple[int, int] = (600, 400), color: str = "#3B6E8C") -> Path:
    im = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(im)
    w, h = size
    draw.rectangle((w // 6, h // 6, 5 * w // 6, 5 * h // 6), outline="#FFFFFF", width=max(2, min(w, h) // 40))
    im.save(path, dpi=(300, 300))
    return path


def _make_2x2_reference_image(path: Path) -> Path:
    """Create a 2x2 5-color reference figure that previously overflowed palette_legend on nature_single/double."""
    im = Image.new("RGB", (1200, 900), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle((40, 40, 560, 410), fill=(0, 114, 178), outline=(15, 23, 42), width=3)
    draw.ellipse((180, 120, 420, 340), fill=(230, 159, 0))
    draw.rectangle((640, 40, 1160, 410), fill=(0, 158, 115), outline=(15, 23, 42), width=3)
    draw.rectangle((40, 490, 560, 860), fill=(213, 94, 0), outline=(15, 23, 42), width=3)
    draw.rectangle((640, 490, 1160, 860), fill=(204, 121, 167), outline=(15, 23, 42), width=3)
    im.save(path, dpi=(300, 300))
    return path


class TestPhase41AuditFixes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="scifig_audit_fixes_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    # ------------------------------------------------------------------
    # Finding 1 (HIGH): sync_from_pptx on declarative free_canvas steps
    # ------------------------------------------------------------------
    def test_01_sync_from_pptx_declarative_free_canvas_preserves_ir_slot(self) -> None:
        src = self.root / "f1_decl_sync"
        src.mkdir()
        _make_png(src / "a.png", (600, 400), "#1D4ED8")
        _make_png(src / "b.png", (600, 400), "#0F766E")
        flow_yaml = src / "flow.yaml"
        flow_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [180, 100]\n"
            "style: flat\n"
            "grid:\n"
            "  cols: 2\n"
            "  margin_mm: 5\n"
            "  gutter_mm: 6\n"
            "steps:\n"
            "  - id: left_s\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: a.png\n"
            "  - id: right_s\n"
            "    asset:\n"
            "      model: image\n"
            "      image_file: b.png\n",
            encoding="utf-8",
        )
        # Compute resolved IR slot before editing PPTX
        ir_before = flow_to_ir(load_flow_spec(flow_yaml), flow_yaml, data_dir=None)
        node0 = [n for n in ir_before["layout"]["nodes"] if n["kind"] == "scene_group"][0]
        orig_x, orig_y, orig_w, orig_h = (
            float(node0["x_mm"]),
            float(node0["y_mm"]),
            float(node0["w_mm"]),
            float(node0["h_mm"]),
        )
        self.assertLess(orig_w, 100.0)

        proj = src / "figure.project"
        build_res = build_flow(flow_yaml, proj, quality="preview")
        prs = Presentation(build_res["pptx_path"])
        shapes = {sh.name: sh for sh in prs.slides[0].shapes}
        self.assertIn("image_s1_view", shapes)
        # Translate step 1 by (+4 mm, +3 mm) WITHOUT resizing
        shapes["image_s1_view"].left = int(shapes["image_s1_view"].left + Mm(4.0))
        shapes["image_s1_view"].top = int(shapes["image_s1_view"].top + Mm(3.0))
        edited = src / "edited.pptx"
        prs.save(str(edited))

        sync_res = sync_from_pptx(edited, flow_yaml, backup=False)
        self.assertEqual(sync_res["updated_steps"], ["left_s"])
        raw_after = load_yaml_rt(flow_yaml)
        s0 = raw_after["steps"][0]
        # Must NOT blow up to full canvas (0, 0, 180, 100)!
        self.assertAlmostEqual(float(s0["w"]), orig_w, places=1)
        self.assertAlmostEqual(float(s0["h"]), orig_h, places=1)
        self.assertAlmostEqual(float(s0["x"]), orig_x + 4.0, places=1)
        self.assertAlmostEqual(float(s0["y"]), orig_y + 3.0, places=1)

        rebuilt = build_flow(flow_yaml, src / "rebuilt.project", quality="preview")
        self.assertTrue(Path(rebuilt["svg_path"]).is_file())

    # ------------------------------------------------------------------
    # Finding 2 (HIGH): autofix side/elbow/bindings + relative->mm siblings
    # ------------------------------------------------------------------
    def test_02a_preview_autofix_writes_side_elbow_and_preserves_bindings(self) -> None:
        src = self.root / "f2a_autofix"
        src.mkdir()
        _make_png(src / "panel.png", (1000, 750), "#335577")
        flow_yaml = src / "flow.yaml"
        flow_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [180, 100]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: p1\n"
            "    unit: mm\n"
            "    x: 10\n"
            "    y: 10\n"
            "    w: 150\n"
            "    h: 80\n"
            "    asset: {model: image, image_file: panel.png}\n"
            "overlays:\n"
            "  - id: c1\n"
            "    type: elbow_callout\n"
            "    unit: mm\n"
            "    target: [152.0, 40.0]\n"
            "    end: [170.0, 40.0]\n"
            "    side: right\n"
            "    text: Very long label overflowing right edge\n"
            "    font_size_pt: 9.0\n"
            "  - id: right_wall\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [152.0, 40.0]\n"
            "    text: Locked Right Margin Block\n"
            "    font_size_pt: 9.0\n"
            "    locked: true\n"
            "  - id: fixed_lbl\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [85.0, 50.0]\n"
            "    text: Locked Anchor\n"
            "    font_size_pt: 9.0\n"
            "    locked: true\n"
            "  - id: bound_lbl\n"
            "    type: text\n"
            "    pos: {ref: p1, at: [0.5, 0.5]}\n"
            "    text: Bound Note\n"
            "    font_size_pt: 9.0\n",
            encoding="utf-8",
        )
        with PreviewSession(flow_yaml, out_dir=src / "figure.project", port=0) as session:
            code, body, _ = _http_request(
                session.url + "api/autofix",
                method="POST",
                headers={"X-SciDrawing-Token": session.token},
                payload={},
            )
            self.assertEqual(code, 200, body.decode("utf-8", errors="replace"))
            payload = json.loads(body)
            self.assertTrue(payload["ok"])

        raw_after = load_yaml_rt(flow_yaml)
        ov_by_id = {ov["id"]: ov for ov in raw_after["overlays"]}
        # c1 must flip side from right to left (or top/bottom) and persist side + elbow!
        self.assertNotEqual(ov_by_id["c1"].get("side"), "right")
        self.assertIn("elbow", ov_by_id["c1"])
        # bound_lbl must retain {ref, at} dict binding with offset_mm (never overwritten with raw [x, y])!
        self.assertIsInstance(ov_by_id["bound_lbl"]["pos"], dict)
        self.assertEqual(ov_by_id["bound_lbl"]["pos"]["ref"], "p1")
        self.assertEqual(list(ov_by_id["bound_lbl"]["pos"]["at"]), [0.5, 0.5])
        self.assertIn("offset_mm", ov_by_id["bound_lbl"]["pos"])

    def test_02b_relative_and_auto_siblings_converted_across_all_three_writers(self) -> None:
        # 1. preview_server autofix + Drag-to-Edit /api/patch on relative & auto<=1 overlays
        src = self.root / "f2b_rel"
        src.mkdir()
        _make_png(src / "panel.png", (1000, 600), "#2B5B84")
        flow_yaml = src / "flow.yaml"
        flow_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [180, 100]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: p1\n"
            "    unit: mm\n"
            "    x: 10\n"
            "    y: 10\n"
            "    w: 160\n"
            "    h: 80\n"
            "    asset: {model: image, image_file: panel.png}\n"
            "overlays:\n"
            "  - id: rel_c\n"
            "    type: elbow_callout\n"
            "    unit: relative\n"
            "    target: [0.3, 0.3]\n"
            "    end: [0.65, 0.7]\n"
            "    text: Peak\n"
            "    font_size_pt: 9.0\n"
            "  - id: rel_box\n"
            "    type: box\n"
            "    unit: relative\n"
            "    pos: [0.1, 0.1]\n"
            "    w: 0.25\n"
            "    h: 0.3\n"
            "  - id: rel_ring\n"
            "    type: ring\n"
            "    unit: relative\n"
            "    pos: [0.5, 0.5]\n"
            "    r: [0.08, 0.1]\n"
            "  - id: auto_box\n"
            "    type: box\n"
            "    unit: auto\n"
            "    pos: [0.1, 0.55]\n"
            "    w: 0.2\n"
            "    h: 0.2\n"
            "  - id: rel_arrow\n"
            "    type: arrow\n"
            "    unit: relative\n"
            "    from: [0.2, 0.85]\n"
            "    to: [0.5, 0.85]\n",
            encoding="utf-8",
        )
        with PreviewSession(flow_yaml, out_dir=src / "figure.project", port=0) as session:
            # Simulate Drag-to-Edit partial patches sending unit: mm + moved primary coord only
            code, body, _ = _http_request(
                session.url + "api/patch",
                method="POST",
                headers={"X-SciDrawing-Token": session.token},
                payload={
                    "overlay_updates": {
                        "rel_c": {"unit": "mm", "end": [125.0, 68.0]},
                        "rel_box": {"unit": "mm", "pos": [22.0, 12.0]},
                        "rel_ring": {"unit": "mm", "pos": [95.0, 52.0]},
                        "auto_box": {"unit": "mm", "pos": [20.0, 58.0]},
                        "rel_arrow": {"unit": "mm", "from": [40.0, 85.0]},
                    },
                    "backup": False,
                    "rebuild": True,
                },
            )
            self.assertEqual(code, 200, body.decode("utf-8", errors="replace"))

        ir_after = flow_to_ir(load_flow_spec(flow_yaml), flow_yaml, data_dir=None)
        by_id = {ov["id"]: ov for ov in ir_after["layout"]["overlays"]}
        # target stayed at (0.3*180, 0.3*100) = (54, 30) mm, NOT (0.3, 0.3) mm!
        self.assertAlmostEqual(by_id["rel_c"]["x_mm"], 54.0, places=1)
        self.assertAlmostEqual(by_id["rel_c"]["y_mm"], 30.0, places=1)
        # rel_box w/h stayed 45 x 30 mm (NOT 0.25 x 0.3 mm!)
        self.assertAlmostEqual(by_id["rel_box"]["w_mm"], 45.0, places=1)
        self.assertAlmostEqual(by_id["rel_box"]["h_mm"], 30.0, places=1)
        # rel_ring rx/ry stayed 14.4 x 10.0 mm
        self.assertAlmostEqual(by_id["rel_ring"]["rx_mm"], 14.4, places=1)
        self.assertAlmostEqual(by_id["rel_ring"]["ry_mm"], 10.0, places=1)
        # auto_box w/h stayed 36 x 20 mm
        self.assertAlmostEqual(by_id["auto_box"]["w_mm"], 36.0, places=1)
        self.assertAlmostEqual(by_id["auto_box"]["h_mm"], 20.0, places=1)
        # rel_arrow `to` stayed (90, 85) mm
        self.assertAlmostEqual(by_id["rel_arrow"]["x2_mm"], 90.0, places=1)
        self.assertAlmostEqual(by_id["rel_arrow"]["y2_mm"], 85.0, places=1)

        # 2. pptx_bridge.sync_from_pptx on unit: relative elbow_callout
        sync_dir = self.root / "f2b_sync"
        sync_dir.mkdir()
        _make_png(sync_dir / "panel.png", (800, 500), "#2B5B84")
        sync_yaml = sync_dir / "flow.yaml"
        sync_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [180, 100]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: p1\n"
            "    unit: mm\n"
            "    x: 10\n"
            "    y: 10\n"
            "    w: 160\n"
            "    h: 80\n"
            "    asset: {model: image, image_file: panel.png}\n"
            "overlays:\n"
            "  - id: rel_c\n"
            "    type: elbow_callout\n"
            "    unit: relative\n"
            "    target: [0.3, 0.3]\n"
            "    end: [0.65, 0.7]\n"
            "    text: Feature\n"
            "    font_size_pt: 9.0\n",
            encoding="utf-8",
        )
        b_res = build_flow(sync_yaml, sync_dir / "figure.project", quality="preview")
        prs = Presentation(b_res["pptx_path"])
        shapes = {sh.name: sh for sh in prs.slides[0].shapes}
        shapes["rel_c_text"].left = int(shapes["rel_c_text"].left + Mm(5.0))
        edited = sync_dir / "edited.pptx"
        prs.save(str(edited))
        sync_from_pptx(edited, sync_yaml, backup=False)
        ir_sync = flow_to_ir(load_flow_spec(sync_yaml), sync_yaml, data_dir=None)
        self.assertAlmostEqual(ir_sync["layout"]["overlays"][0]["x_mm"], 54.0, places=1)
        self.assertAlmostEqual(ir_sync["layout"]["overlays"][0]["y_mm"], 30.0, places=1)
        self.assertAlmostEqual(ir_sync["layout"]["overlays"][0]["x2_mm"], 122.0, places=1)

        # 3. auto_layout.write_back_resolved_yaml on relative box/ring + auto<=1 needs_mm callout
        wb_dir = self.root / "f2b_wb"
        wb_dir.mkdir()
        _make_png(wb_dir / "panel.png", (800, 500), "#2B5B84")
        wb_yaml = wb_dir / "flow.yaml"
        wb_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [180, 100]\n"
            "style: flat\n"
            "steps:\n"
            "  - id: p1\n"
            "    unit: mm\n"
            "    x: 10\n"
            "    y: 10\n"
            "    w: 160\n"
            "    h: 80\n"
            "    asset: {model: image, image_file: panel.png}\n"
            "overlays:\n"
            "  - id: b_rel\n"
            "    type: box\n"
            "    unit: relative\n"
            "    pos: [0.1, 0.1]\n"
            "    w: 0.25\n"
            "    h: 0.3\n"
            "  - id: r_rel\n"
            "    type: ring\n"
            "    unit: relative\n"
            "    pos: [0.5, 0.5]\n"
            "    r: [0.08, 0.1]\n"
            "  - id: c_auto\n"
            "    type: elbow_callout\n"
            "    unit: auto\n"
            "    target: [0.3, 0.3]\n"
            "    end: [0.65, 0.7]\n"
            "    text: Peak\n",
            encoding="utf-8",
        )
        ir_wb = flow_to_ir(load_flow_spec(wb_yaml), wb_yaml, data_dir=None)
        ovs_wb = copy.deepcopy(ir_wb["layout"]["overlays"])
        ovs_wb[0]["x_mm"] = 25.0  # move relative box
        ovs_wb[1]["x_mm"] = 98.0  # move relative ring
        ovs_wb[2]["x2_mm"] = 0.9  # <=1 triggers needs_mm on unit: auto callout!
        ovs_wb[2]["y2_mm"] = 45.0
        write_back_resolved_yaml(wb_yaml, [], ovs_wb, backup=False)

        ir_wb2 = flow_to_ir(load_flow_spec(wb_yaml), wb_yaml, data_dir=None)
        m2 = {o["id"]: o for o in ir_wb2["layout"]["overlays"]}
        self.assertAlmostEqual(m2["b_rel"]["w_mm"], 45.0, places=1)
        self.assertAlmostEqual(m2["b_rel"]["h_mm"], 30.0, places=1)
        self.assertAlmostEqual(m2["r_rel"]["rx_mm"], 14.4, places=1)
        self.assertAlmostEqual(m2["r_rel"]["ry_mm"], 10.0, places=1)
        self.assertAlmostEqual(m2["c_auto"]["x_mm"], 54.0, places=1)
        self.assertAlmostEqual(m2["c_auto"]["y_mm"], 30.0, places=1)

    # ------------------------------------------------------------------
    # Finding 3 (HIGH): topological sort edge deduplication & cycle guard
    # ------------------------------------------------------------------
    def test_03_declarative_toposort_dedup_edges_and_cycle_detection(self) -> None:
        src = self.root / "f3_topo"
        src.mkdir()
        _make_png(src / "p.png", (400, 300))
        dummy_path = src / "flow.yaml"

        # Multi-key ref to `a` (right_of + match_height) PLUS ref to non-root `b` (depends on `d`)
        valid_flow = {
            "layout": "free_canvas",
            "canvas": [180, 120],
            "steps": [
                {"id": "a", "unit": "mm", "x": 5, "y": 5, "w": 40, "h": 35, "asset": {"model": "image", "image_file": "p.png"}},
                {"id": "d", "unit": "mm", "x": 55, "y": 85, "w": 40, "h": 25, "asset": {"model": "image", "image_file": "p.png"}},
                {"id": "b", "above": "d", "w": 40, "h": 25, "gap_mm": 5, "asset": {"model": "image", "image_file": "p.png"}},
                {
                    "id": "c",
                    "right_of": "a",
                    "match_height": "a",
                    "above": "b",
                    "w": 40,
                    "gap_mm": 5,
                    "asset": {"model": "image", "image_file": "p.png"},
                },
            ],
        }
        resolved, meta = resolve_declarative_free_canvas(valid_flow, dummy_path)
        self.assertTrue(meta["used_declarative"])
        by_id = {s["id"]: s for s in resolved["steps"]}
        self.assertAlmostEqual(by_id["c"]["x"], 50.0, places=2)
        self.assertAlmostEqual(by_id["c"]["h"], 35.0, places=2)
        self.assertAlmostEqual(by_id["c"]["y"], by_id["b"]["y"] - 5.0 - 35.0, places=2)

        # Cycle b <-> c where c ALSO has 2 keys referencing root a (must still raise LAYOUT_CYCLE!)
        cyclic_flow = {
            "layout": "free_canvas",
            "canvas": [180, 120],
            "steps": [
                {"id": "a", "unit": "mm", "x": 5, "y": 5, "w": 40, "h": 35, "asset": {"model": "image", "image_file": "p.png"}},
                {
                    "id": "c",
                    "right_of": "a",
                    "match_height": "a",
                    "above": "b",
                    "w": 40,
                    "asset": {"model": "image", "image_file": "p.png"},
                },
                {"id": "b", "below": "c", "w": 40, "h": 25, "asset": {"model": "image", "image_file": "p.png"}},
            ],
        }
        with self.assertRaisesRegex(ValueError, "LAYOUT_CYCLE"):
            resolve_declarative_free_canvas(cyclic_flow, dummy_path)

    # ------------------------------------------------------------------
    # Finding 4 (HIGH): extract_layout_skeleton compiles on single & double
    # ------------------------------------------------------------------
    def test_04_extract_layout_skeleton_compiles_on_nature_single_and_double(self) -> None:
        ref_path = self.root / "ref_2x2.png"
        _make_2x2_reference_image(ref_path)

        for preset in ("nature_single", "nature_double"):
            with self.subTest(preset=preset):
                case_dir = self.root / f"skel_{preset}"
                case_dir.mkdir()
                skeleton = extract_layout_skeleton(ref_path, canvas_preset=preset, max_colors=5)
                yaml_path = case_dir / "flow.yaml"
                write_layout_skeleton_yaml(skeleton, yaml_path)
                # Populate matching placeholder PNGs for each skeleton step
                for step in skeleton["flow_spec"]["steps"]:
                    img_name = step["asset"]["image_file"]
                    _make_png(case_dir / img_name, (600, 450), "#475569")

                out_dir = case_dir / "figure.project"
                ir, _, _ = compile_flow_spec(
                    load_flow_spec(yaml_path),
                    yaml_path,
                    out_dir,
                    "preview",
                    style=None,
                    changes=(),
                    samples=None,
                    paper_style=None,
                )
                self.assertTrue((out_dir / "figure_editable.svg").is_file())
                # Verify palette_legend_bg strictly inside canvas
                cw = float(ir["meta"]["canvas_mm"]["width"])
                ch = float(ir["meta"]["canvas_mm"]["height"])
                marks = list(canvas_marks(ir, out_dir))
                bg_marks = [m for m in marks if m["id"] == "palette_legend_bg"]
                self.assertEqual(len(bg_marks), 1)
                bg = bg_marks[0]
                self.assertGreaterEqual(bg["x_mm"], 0.0)
                self.assertGreaterEqual(bg["y_mm"], 0.0)
                self.assertLessEqual(bg["x_mm"] + bg["w_mm"], cw + 1e-6)
                self.assertLessEqual(bg["y_mm"] + bg["h_mm"], ch + 1e-6)

    # ------------------------------------------------------------------
    # Finding 5 (HIGH): DNS-rebinding Host/Origin guard + safe renderCritique
    # ------------------------------------------------------------------
    def test_05_preview_server_host_origin_rebinding_and_xss_safe_critique(self) -> None:
        src = self.root / "f5_sec"
        src.mkdir()
        _make_png(src / "p.png", (800, 600), "#335577")
        flow_yaml = src / "flow.yaml"
        flow_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [120, 80]\n"
            "style: flat\n"
            "steps:\n"
            "  - id: p1\n"
            "    unit: mm\n"
            "    x: 10\n"
            "    y: 10\n"
            "    w: 80\n"
            "    h: 60\n"
            "    asset: {model: image, image_file: p.png}\n",
            encoding="utf-8",
        )
        with PreviewSession(flow_yaml, out_dir=src / "figure.project", port=0) as session:
            # 1. Evil Host on GET / must return 403 and NEVER leak CSRF token
            code, body, _ = _http_request(
                session.url,
                method="GET",
                headers={"Host": f"attacker.example:{session.port}"},
            )
            self.assertEqual(code, 403)
            self.assertNotIn(session.token.encode("utf-8"), body)

            # 2. Evil Host on GET /api/status and POST /api/patch must return 403
            code_st, _, _ = _http_request(
                session.url + "api/status",
                method="GET",
                headers={"Host": f"evil.local:{session.port}"},
            )
            self.assertEqual(code_st, 403)

            code_post_host, _, _ = _http_request(
                session.url + "api/patch",
                method="POST",
                headers={
                    "Host": f"attacker.example:{session.port}",
                    "X-SciDrawing-Token": session.token,
                },
                payload={},
            )
            self.assertEqual(code_post_host, 403)

            # 3. Evil / null Origin on POST must return 403 even with valid Host & token
            for bad_origin in (f"http://attacker.example:{session.port}", "null", "http://127.0.0.1:1"):
                code_orig, _, _ = _http_request(
                    session.url + "api/patch",
                    method="POST",
                    headers={
                        "Origin": bad_origin,
                        "X-SciDrawing-Token": session.token,
                    },
                    payload={},
                )
                self.assertEqual(code_orig, 403, f"Origin {bad_origin!r} must be rejected")

            # 4. Matching loopback Origin on POST succeeds
            code_ok, _, _ = _http_request(
                session.url + "api/patch",
                method="POST",
                headers={
                    "Origin": f"http://127.0.0.1:{session.port}",
                    "X-SciDrawing-Token": session.token,
                },
                payload={"rebuild": False},
            )
            self.assertEqual(code_ok, 200)

            # 5. HTML renderCritique uses .textContent DOM creation (zero li.innerHTML interpolation)
            code_html, html_bytes, _ = _http_request(session.url)
            self.assertEqual(code_html, 200)
            html_text = html_bytes.decode("utf-8")
            start = html_text.index("function renderCritique()")
            end = html_text.index("async function apiPost", start)
            rc_src = html_text[start:end]
            self.assertNotIn("innerHTML", rc_src)
            self.assertIn("target.textContent = issue.target_id", rc_src)
            self.assertIn("sev.textContent = issue.code", rc_src)

    # ------------------------------------------------------------------
    # Finding 6 (HIGH): import_from_pptx EMF guard, PLACEHOLDER, warnings
    # ------------------------------------------------------------------
    def test_06_import_from_pptx_emf_guard_placeholders_and_shape_warnings(self) -> None:
        src = self.root / "f6_pptx"
        src.mkdir()
        img_png = _make_png(src / "sample.png", (600, 400), "#0F766E")

        # 1. Standard Title & Content slide (placeholders) + TABLE + FREEFORM + broken .emf picture
        prs = Presentation()
        prs.slide_width = Mm(200)
        prs.slide_height = Mm(120)
        slide = prs.slides.add_slide(prs.slide_layouts[1])  # Title & Content
        slide.shapes.title.text = "Catalytic Mechanism Title"
        slide.placeholders[1].text = "Reaction pathway notes"
        # Add a normal picture to later rewrite its media entry into an invalid .emf blob in zip
        pic = slide.shapes.add_picture(str(img_png), Mm(110), Mm(25), width=Mm(50), height=Mm(35))
        pic.name = "Origin Vector EMF"
        # Add a TABLE and a FREEFORM
        tbl = slide.shapes.add_table(2, 2, Mm(15), Mm(75), Mm(60), Mm(25))
        tbl.name = "Data Table"
        fb = slide.shapes.build_freeform(Mm(110), Mm(75))
        fb.add_line_segments([(Mm(140), Mm(75)), (Mm(130), Mm(95))], close=True)
        ff = fb.convert_to_shape()
        ff.name = "Custom Freeform"

        raw_pptx = src / "raw.pptx"
        prs.save(str(raw_pptx))

        # Corrupt the embedded image entry to an unsupported .emf blob (triggers UnidentifiedImageError)
        emf_pptx = src / "with_emf.pptx"
        with zipfile.ZipFile(raw_pptx, "r") as zin, zipfile.ZipFile(emf_pptx, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "ppt/media/image1.png":
                    zout.writestr("ppt/media/image1.emf", b"\x01\x00\x00\x00NOT_A_VALID_RASTER_EMF")
                elif item.filename == "ppt/slides/_rels/slide1.xml.rels":
                    data = data.replace(b"image1.png", b"image1.emf")
                    zout.writestr(item, data)
                elif item.filename == "[Content_Types].xml":
                    if b'Extension="emf"' not in data:
                        data = data.replace(
                            b"<Types ",
                            b"<Types ",
                        ).replace(
                            b"</Types>",
                            b'<Default Extension="emf" ContentType="image/x-emf"/></Types>',
                        )
                    zout.writestr(item, data)
                else:
                    zout.writestr(item, data)

        out_dir = src / "imported"
        res = import_from_pptx(emf_pptx, out_dir, journal="nature_double")
        flow = load_flow_spec(Path(res["flow_yaml"]))
        texts = [ov["text"] for ov in flow.get("overlays", []) if ov.get("type") == "text"]
        self.assertIn("Catalytic Mechanism Title", texts)
        self.assertIn("Reaction pathway notes", texts)
        warn_blob = "\n".join(res["warnings"])
        self.assertIn(".emf", warn_blob)
        self.assertIn("TABLE", warn_blob)
        self.assertIn("FREEFORM", warn_blob)

        # Must build cleanly!
        build_res = build_flow(Path(res["flow_yaml"]), out_dir / "figure.project", quality="preview")
        self.assertTrue(Path(build_res["svg_path"]).is_file())

        # 2. Picture placeholder (layout 8: Picture with Caption)
        prs_pic = Presentation()
        prs_pic.slide_width = Mm(200)
        prs_pic.slide_height = Mm(120)
        slide_p = prs_pic.slides.add_slide(prs_pic.slide_layouts[8])
        slide_p.shapes.title.text = "Microscopy Panel"
        slide_p.placeholders[1].insert_picture(str(img_png))
        pic_pptx = src / "pic_placeholder.pptx"
        prs_pic.save(str(pic_pptx))

        out_pic = src / "imported_pic_ph"
        res_pic = import_from_pptx(pic_pptx, out_pic, journal="nature_double")
        self.assertEqual(res_pic["assets_extracted"], 1)
        self.assertEqual(res_pic["steps"], 1)
        self.assertGreaterEqual(res_pic["overlays"], 1)
        build_pic = build_flow(Path(res_pic["flow_yaml"]), out_pic / "figure.project", quality="preview")
        self.assertTrue(Path(build_pic["svg_path"]).is_file())

    # ------------------------------------------------------------------
    # Finding 7 (MEDIUM): horizontal scale_bar & clean callout swap revert
    # ------------------------------------------------------------------
    def test_07_auto_layout_scale_bar_horizontal_and_callout_swap_revert_clean(self) -> None:
        src = self.root / "f7_geom"
        src.mkdir()
        _make_png(src / "p.png", (600, 400))

        # (a) scale_bar overlapping a locked text label must stay strictly horizontal after autofix shift
        flow_sb = {
            "layout": "free_canvas",
            "canvas": [160, 100],
            "style": "flat",
            "steps": [{"id": "s1", "unit": "mm", "x": 5, "y": 5, "w": 150, "h": 90, "asset": {"model": "image", "image_file": "p.png"}}],
            "overlays": [
                {"id": "locked_lbl", "type": "text", "unit": "mm", "pos": [20.0, 77.5], "text": "Locked Label", "font_size_pt": 9.0, "locked": True},
                {"id": "sb1", "type": "scale_bar", "unit": "mm", "pos": [10.0, 80.0], "length_mm": 20.0, "label": "500 nm", "font_size_pt": 8.0},
            ],
        }
        p_sb = src / "sb.yaml"
        p_sb.write_text(yaml.safe_dump(flow_sb), encoding="utf-8")
        ir_sb = flow_to_ir(load_flow_spec(p_sb), p_sb, data_dir=None, autofix=True)
        sb = [o for o in ir_sb["layout"]["overlays"] if o["id"] == "sb1"][0]
        self.assertEqual(sb["y_mm"], sb["y2_mm"], f"scale_bar became diagonal: {sb}")
        self.assertAlmostEqual(sb["x2_mm"] - sb["x_mm"], 20.0, places=2)

        # (b) Failed leader swap revert must NOT leak stale elbow_mm/side or drop bindings
        # Construct two callouts with collinear/identical target that still intersect after swap trial
        ir_swap = {
            "meta": {"canvas_mm": {"width": 180.0, "height": 100.0}, "font_family": "Arial"},
            "constraints": {"hard": {"min_font_pt": 7.0}},
            "scene_groups": [],
            "geometry_nodes": [],
            "scientific_entities": [],
            "layout": {
                "nodes": [],
                "overlays": [
                    {
                        "id": "ca",
                        "type": "elbow_callout",
                        "x_mm": 60.0,
                        "y_mm": 50.0,
                        "x2_mm": 130.0,
                        "y2_mm": 40.0,
                        "z_index": 20,
                        "text": "Alpha",
                        "font_size_pt": 9.0,
                        "bindings": {"end": {"ref": "s1", "at": [0.7, 0.4]}},
                    },
                    {
                        "id": "cb",
                        "type": "elbow_callout",
                        "x_mm": 60.0,
                        "y_mm": 50.0,
                        "x2_mm": 130.0,
                        "y2_mm": 60.0,
                        "z_index": 20,
                        "text": "Beta",
                        "font_size_pt": 9.0,
                    },
                ],
            },
        }
        # Stub escape search so we directly observe the reverted state of oa (`ca`) after failed swap!
        with patch(
            "sci_fig.compositor.auto_layout._best_local_escape_callout",
            return_value=(130.0, 60.0, "right", (127.0, 60.0)),
        ):
            solve_canvas_overlays(ir_swap, src, autofix=True)
        ca = ir_swap["layout"]["overlays"][0]
        # `ca` was NOT the mover (`cb` was mover), so after failed swap revert `ca` must have
        # NO leaked elbow_mm/side and MUST preserve its original bindings!
        self.assertNotIn("elbow_mm", ca)
        self.assertNotIn("side", ca)
        self.assertIn("bindings", ca)
        self.assertIn("end", ca["bindings"])

    # ------------------------------------------------------------------
    # Finding 8 (MEDIUM): ring with list r: [rx, ry] resize clears r
    # ------------------------------------------------------------------
    def test_08_ring_list_r_resize_clears_r_and_takes_effect_on_rebuild(self) -> None:
        src = self.root / "f8_ring"
        src.mkdir()
        _make_png(src / "p.png", (800, 500), "#335577")
        flow_yaml = src / "flow.yaml"
        flow_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [180, 100]\n"
            "style: flat\n"
            "steps:\n"
            "  - id: p1\n"
            "    unit: mm\n"
            "    x: 10\n"
            "    y: 10\n"
            "    w: 160\n"
            "    h: 80\n"
            "    asset: {model: image, image_file: p.png}\n"
            "overlays:\n"
            "  - id: r1\n"
            "    type: ring\n"
            "    unit: mm\n"
            "    pos: [90.0, 50.0]\n"
            "    r: [15.0, 10.0]\n"
            "    color: '#DC2626'\n",
            encoding="utf-8",
        )
        b_res = build_flow(flow_yaml, src / "figure.project", quality="preview")
        prs = Presentation(b_res["pptx_path"])
        shapes = {sh.name: sh for sh in prs.slides[0].shapes}
        # Resize r1 width to 50 mm (rx = 25 mm), keeping center at (90, 50)
        sh = shapes["r1"]
        sh.left = int(Mm(90.0 - 25.0))
        sh.width = int(Mm(50.0))
        edited = src / "edited.pptx"
        prs.save(str(edited))

        sync_from_pptx(edited, flow_yaml, backup=False)
        raw_after = load_yaml_rt(flow_yaml)
        r1_raw = raw_after["overlays"][0]
        self.assertNotIn("r", r1_raw)
        self.assertAlmostEqual(float(r1_raw["rx"]), 25.0, places=1)
        self.assertAlmostEqual(float(r1_raw["ry"]), 10.0, places=1)

        ir_rebuilt = flow_to_ir(load_flow_spec(flow_yaml), flow_yaml, data_dir=None)
        self.assertAlmostEqual(ir_rebuilt["layout"]["overlays"][0]["rx_mm"], 25.0, places=1)
        self.assertAlmostEqual(ir_rebuilt["layout"]["overlays"][0]["ry_mm"], 10.0, places=1)

        # Reverse direction: writing scalar `r` deletes `rx`/`ry`
        patch_flow_yaml(flow_yaml, overlay_updates={"r1": {"r": 12.0}}, backup=False)
        r1_scalar = load_yaml_rt(flow_yaml)["overlays"][0]
        self.assertNotIn("rx", r1_scalar)
        self.assertNotIn("ry", r1_scalar)
        self.assertEqual(r1_scalar["r"], 12.0)

        # Partial axis update (`rx` only) onto `r: [15, 10]` preserves `ry: 10` and deletes `r`
        patch_flow_yaml(flow_yaml, overlay_updates={"r1": {"r": [15.0, 10.0]}}, backup=False)
        patch_flow_yaml(flow_yaml, overlay_updates={"r1": {"rx": 22.0}}, backup=False)
        r1_partial = load_yaml_rt(flow_yaml)["overlays"][0]
        self.assertNotIn("r", r1_partial)
        self.assertEqual(r1_partial["rx"], 22.0)
        self.assertEqual(r1_partial["ry"], 10.0)

    # ------------------------------------------------------------------
    # Finding 9 (MEDIUM): write_back_resolved_yaml fallback without ruamel
    # ------------------------------------------------------------------
    def test_09_write_back_resolved_yaml_works_without_ruamel(self) -> None:
        src = self.root / "f9_noruamel"
        src.mkdir()
        _make_png(src / "p.png", (600, 400))
        yaml_path = src / "flow.yaml"
        yaml_path.write_text(
            "layout: free_canvas\n"
            "canvas: [160, 100]\n"
            "style: flat\n"
            "steps:\n"
            "  - id: p1\n"
            "    unit: mm\n"
            "    x: 10\n"
            "    y: 10\n"
            "    w: 80\n"
            "    h: 60\n"
            "    asset: {model: image, image_file: p.png}\n"
            "overlays:\n"
            "  - id: note1\n"
            "    type: text\n"
            "    pos: auto\n"
            "    text: Label\n",
            encoding="utf-8",
        )
        # 1. In-process fallback with HAS_RUAMEL=False
        with patch.object(yaml_roundtrip, "HAS_RUAMEL", False):
            res = write_back_resolved_yaml(
                yaml_path,
                [{"id": "p1", "x": 12.0, "y": 14.0, "w": 80.0, "h": 60.0}],
                [{"id": "note1", "type": "text", "x_mm": 120.0, "y_mm": 30.0}],
                backup=True,
            )
            self.assertTrue(res["changed"])
        reloaded = load_flow_spec(yaml_path)
        self.assertEqual(reloaded["steps"][0]["x"], 12.0)
        self.assertEqual(reloaded["overlays"][0]["pos"], [120.0, 30.0])

        # 2. Subprocess with ruamel completely blocked from import
        yaml_path2 = src / "flow2.yaml"
        yaml_path2.write_text(
            "layout: free_canvas\ncanvas: [160, 100]\nsteps:\n"
            "  - id: p1\n    unit: mm\n    x: 5\n    y: 5\n    w: 50\n    h: 50\n"
            "    asset: {model: image, image_file: p.png}\n"
            "overlays:\n  - id: t1\n    type: text\n    pos: auto\n    text: Hi\n",
            encoding="utf-8",
        )
        script = src / "run_no_ruamel.py"
        script.write_text(
            "import sys\n"
            "from pathlib import Path\n"
            "class BlockRuamel:\n"
            "    def find_spec(self, fullname, path, target=None):\n"
            "        if fullname == 'ruamel' or fullname.startswith('ruamel.'):\n"
            "            raise ModuleNotFoundError('ruamel blocked')\n"
            "        return None\n"
            "sys.meta_path.insert(0, BlockRuamel())\n"
            "from sci_fig.compositor.auto_layout import write_back_resolved_yaml\n"
            f"res = write_back_resolved_yaml(Path({str(yaml_path2)!r}), [], [{{'id': 't1', 'type': 'text', 'x_mm': 80.0, 'y_mm': 25.0}}], backup=False)\n"
            "assert res['changed'] is True\n"
            "print('OK_NO_RUAMEL')\n",
            encoding="utf-8",
        )
        env = os.environ.copy()
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        proc = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("OK_NO_RUAMEL", proc.stdout)

    # ------------------------------------------------------------------
    # Finding 10 (MEDIUM): get_preview_chrome() vs get_preview_chrome(bin)
    # ------------------------------------------------------------------
    def test_10_chrome_session_singleton_reused_across_default_and_explicit_bin(self) -> None:
        shutdown_preview_chrome()
        self.addCleanup(shutdown_preview_chrome)

        sub = self.root / "chrome_dir" / "nested"
        sub.mkdir(parents=True)
        fake_bin = self.root / "chrome_dir" / "chrome.exe"
        fake_bin.write_bytes(b"")
        unnormalized_bin = sub / ".." / "chrome.exe"
        other_bin = self.root / "chrome_dir" / "edge.exe"
        other_bin.write_bytes(b"")

        with patch("sci_fig.export.chrome_session.find_chrome_bin", return_value=fake_bin):
            s1 = get_preview_chrome()
            with patch.object(s1, "close", wraps=s1.close) as spy_close:
                s2 = get_preview_chrome(fake_bin)
                s3 = get_preview_chrome(unnormalized_bin)
                s4 = get_preview_chrome()
                self.assertIs(s1, s2)
                self.assertIs(s2, s3)
                self.assertIs(s3, s4)
                self.assertEqual(spy_close.call_count, 0)

                # Different executable path MUST cleanly rotate the singleton
                s5 = get_preview_chrome(other_bin)
                self.assertIsNot(s1, s5)
                self.assertEqual(spy_close.call_count, 1)

    # ------------------------------------------------------------------
    # Finding 11 (MEDIUM): mesh_shoot out_dir sandbox + early data_derived guards
    # ------------------------------------------------------------------
    def test_11_mesh_shoot_out_dir_sandbox_and_data_derived_early_guards(self) -> None:
        # (a) mesh_shoot enforces _RESTRICTED_DATA_ROOT on out_dir
        sandbox = self.root / "sandbox"
        outside = self.root / "outside_dir"
        sandbox.mkdir()
        outside.mkdir()
        obj_path = sandbox / "cube.obj"
        trimesh.creation.box().export(obj_path)
        escaped_out = outside / "leaked_renders"

        with restrict_data_file_root(sandbox):
            with self.assertRaisesRegex(ValueError, "MESH_OUT_DIR_OUTSIDE_WORKSPACE"):
                shoot_external_mesh(obj_path, escaped_out, base_dir=sandbox)
        self.assertFalse(escaped_out.exists(), "Escaped out_dir must never be created outside sandbox")

        # (b) asset_to_ir blocks data_derived + pixel mutation immediately
        img_path = sandbox / "microscopy.png"
        _make_png(img_path, (400, 300), "#334155")
        spec_path = sandbox / "flow.yaml"
        for opt in ({"auto_trim": True}, {"remove_bg": "white"}, {"match_exposure": "auto"}):
            with self.subTest(opt=opt):
                with self.assertRaisesRegex(ValueError, "DATA_DERIVED_PIXEL_MUTATION_BLOCKED"):
                    asset_to_ir(
                        {"model": "photo", "image_file": "microscopy.png", "source_kind": "microscope", **opt},
                        spec_path,
                    )

        # (c) flow_to_ir also fails early on photo + auto_trim
        bad_flow = {
            "layout": "free_canvas",
            "canvas": [120, 80],
            "steps": [
                {
                    "id": "em",
                    "x": 10,
                    "y": 10,
                    "w": 80,
                    "h": 60,
                    "asset": {"model": "photo", "image_file": "microscopy.png", "auto_trim": True},
                }
            ],
        }
        with self.assertRaisesRegex(ValueError, "DATA_DERIVED_PIXEL_MUTATION_BLOCKED"):
            flow_to_ir(bad_flow, spec_path)

        # (d) canvas_layout.layer_rects passes effective evidence tier (data_derived), NOT hardcoded "schematic"!
        good_flow = {
            "layout": "free_canvas",
            "canvas": [120, 80],
            "steps": [
                {
                    "id": "em",
                    "x": 10,
                    "y": 10,
                    "w": 80,
                    "h": 60,
                    "asset": {"model": "photo", "image_file": "microscopy.png"},
                }
            ],
        }
        ir = flow_to_ir(good_flow, spec_path)
        ir["geometry_nodes"][0]["params"]["auto_trim"] = True
        with self.assertRaisesRegex(ValueError, "DATA_DERIVED_PIXEL_MUTATION_BLOCKED"):
            layer_rects(ir, sandbox)

    # ------------------------------------------------------------------
    # Finding 12 (E2E): external_review nested <svg viewBox> font-size scaling
    # ------------------------------------------------------------------
    def test_12_external_review_nested_svg_viewbox_font_scale(self) -> None:
        from sci_fig.validation.external_review import review_external_figure

        src = self.root / "f12_nested_svg"
        src.mkdir()
        # Outer canvas is 183x84 mm; nested 96dpi plot SVG has viewBox 0 0 226.77 204.09
        # placed into 60x54 mm box -> 11.5px text inside nested SVG is ~8.6 pt, NOT 32.6 pt!
        svg_path = src / "composed.svg"
        svg_path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="183mm" height="84mm" viewBox="0 0 183 84">'
            '<text id="panel_a" x="5" y="10" font-family="Arial" font-size="3.175" font-weight="bold" fill="#192E43">a</text>'
            '<svg x="115" y="10" width="60" height="54" viewBox="0 0 226.77 204.09">'
            '<rect x="10" y="10" width="200" height="180" fill="none" stroke="#192E43" stroke-width="1"/>'
            '<text x="30" y="100" font-family="Arial" font-size="11.5px" fill="#192E43">Uptake (cm3/g)</text>'
            '</svg>'
            '</svg>',
            encoding="utf-8",
        )
        rep = review_external_figure(svg_path, journal="nature_double")
        self.assertEqual(rep["status"], "PASS", rep)
        self.assertLess(rep["metrics"]["font_hierarchy_pt"]["annotation"], 10.0, rep["metrics"])
        self.assertGreater(rep["metrics"]["min_font_pt"], 7.0, rep["metrics"])

    # ------------------------------------------------------------------
    # Finding 13 (E2E): import_from_pptx extracts Office 16 <asvg:svgBlip> losslessly
    # ------------------------------------------------------------------
    def test_13_import_from_pptx_office16_svg_blip_lossless(self) -> None:
        from pptx import Presentation
        from pptx.opc.constants import RELATIONSHIP_TYPE as RT
        from pptx.opc.packuri import PackURI
        from pptx.opc.package import Part
        from pptx.oxml.ns import qn
        from pptx.oxml.xmlchemy import OxmlElement
        from pptx.util import Mm

        src = self.root / "f13_svgblip"
        src.mkdir()
        img_png = _make_png(src / "seed.png", (200, 200), "#1D4ED8")
        prs = Presentation()
        prs.slide_width = Mm(183)
        prs.slide_height = Mm(90)
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        pic = slide.shapes.add_picture(str(img_png), Mm(10), Mm(10), Mm(60), Mm(50))
        pic.name = "external_svg:s3_object:whole_panel_movable"

        # Simulate Office 16 saving an SVG-only picture (<asvg:svgBlip r:embed=.../> without <a:blip r:embed>)
        svg_bytes = (
            b'<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="50mm" viewBox="0 0 60 50">'
            b'<rect x="2" y="2" width="56" height="46" fill="#F8FAFC" stroke="#192E43" stroke-width="0.5"/>'
            b'<text x="30" y="26" font-family="Arial" font-size="3.0" text-anchor="middle" fill="#192E43">Curve</text>'
            b'</svg>'
        )
        svg_part = Part(PackURI("/ppt/media/image99.svg"), "image/svg+xml", prs.part.package, svg_bytes)
        svg_rid = slide.part.relate_to(svg_part, RT.IMAGE)
        blip = pic._element.find(f".//{qn('a:blip')}")
        for attr in list(blip.attrib):
            del blip.attrib[attr]
        ext_lst = OxmlElement("a:extLst")
        ext = OxmlElement("a:ext")
        ext.set("uri", "{96DAC541-7B7A-43D3-8B79-37D633B846F1}")
        svg_blip = OxmlElement("asvg:svgBlip") if False else None
        from lxml import etree
        asvg_ns = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
        svg_blip = etree.Element(f"{{{asvg_ns}}}svgBlip")
        svg_blip.set(qn("r:embed"), svg_rid)
        ext.append(svg_blip)
        ext_lst.append(ext)
        blip.append(ext_lst)

        pptx_path = src / "office16_svg.pptx"
        prs.save(pptx_path)

        out_dir = src / "imported"
        res = import_from_pptx(pptx_path, out_dir, journal="nature_double")
        self.assertEqual(res["steps"], 1, res)
        self.assertEqual(res["warnings"], [], res)
        flow = load_flow_spec(Path(res["flow_yaml"]))
        self.assertEqual(flow["steps"][0]["asset"]["model"], "plot_svg")
        built = build_flow(Path(res["flow_yaml"]), out_dir / "figure.project", quality="preview")
        self.assertEqual(built["hard_constraints"]["violations"], [])


if __name__ == "__main__":
    unittest.main()
