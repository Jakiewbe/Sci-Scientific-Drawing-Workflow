"""Regression tests for v0.4.2 agent ergonomics, sandbox robustness, and layout awareness."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml
from PIL import Image, ImageDraw

from sci_fig.asset_specs import asset_to_ir
from sci_fig.backends.capabilities import find_chrome_bins
from sci_fig.backends.mesh_shoot import _parse_aspect_ratio, normalize_studio_views
from sci_fig.backends.studio_rig import remap_uv_after_crop, tight_crop_rgba
from sci_fig.compositor.auto_layout import _BusynessField
from sci_fig.compositor.chem_text import normalize_cjk_font_family, normalize_font_family
from sci_fig.export.publication import _run_chrome_pdf
from sci_fig.flow_specs import flow_to_ir, load_flow_spec
from sci_fig.mcp.sandbox import SandboxError, WorkspaceSandbox
from sci_fig.mcp.server import McpServer
from sci_fig.pptx_bridge import init_from_folder
from sci_fig.setup_mcp import setup_mcp_client
from sci_fig.validation.external_review import review_external_figure


class V042ErgonomicsTests(unittest.TestCase):
    def test_chrome_crashpad_hardening_and_edge_fallback(self):
        calls = []

        def fake_run(cmd, *, capture_output, encoding, errors, timeout, env):
            calls.append((cmd, env))
            browser = Path(cmd[0]).name.lower()
            if "chrome" in browser:
                return subprocess.CompletedProcess(
                    cmd, 4294930433, stdout="", stderr="crashpad pipe denied"
                )
            # Secondary browser (msedge) succeeds and writes valid PDF bytes
            pdf_arg = next(a for a in cmd if a.startswith("--print-to-pdf="))
            pdf_path = Path(pdf_arg.split("=", 1)[1])
            pdf_path.write_bytes(b"%PDF-1.4\n" + b"0" * 200)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with mock.patch(
            "sci_fig.export.publication.find_chrome_bins",
            return_value=[Path("chrome.exe"), Path("msedge.exe")],
        ), mock.patch("sci_fig.export.publication.subprocess.run", side_effect=fake_run):
            data = _run_chrome_pdf(
                Path("chrome.exe"),
                '<svg xmlns="http://www.w3.org/2000/svg"/>',
                90.0,
                60.0,
                allow_fallback=True,
            )
            self.assertTrue(data.startswith(b"%PDF-1.4"))
            self.assertEqual(len(calls), 2)
            first_cmd, first_env = calls[0]
            self.assertIn("--disable-crash-reporter", first_cmd)
            self.assertIn("--disable-breakpad", first_cmd)
            self.assertIn("--no-first-run", first_cmd)
            self.assertIn("scifig_pdf_", first_env["TEMP"])
            self.assertIn("scifig_pdf_", first_env["LOCALAPPDATA"])

        # When every browser fails with crashpad error, surface SANDBOX_BROWSER_BLOCKED hint
        def always_fail(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 4294930433, stdout="", stderr="crashpad failed")

        with mock.patch(
            "sci_fig.export.publication.find_chrome_bins",
            return_value=[Path("chrome.exe")],
        ), mock.patch("sci_fig.export.publication.subprocess.run", side_effect=always_fail):
            with self.assertRaisesRegex(RuntimeError, "SANDBOX_BROWSER_BLOCKED"):
                _run_chrome_pdf(Path("chrome.exe"), '<svg xmlns="http://www.w3.org/2000/svg"/>', 90.0, 60.0)

        # Real host discovery returns unique existing binaries
        bins = find_chrome_bins()
        self.assertEqual(len(bins), len({str(p.resolve()).lower() for p in bins}))

    def test_font_aliases_and_asset_evidence_type_parity(self):
        self.assertEqual(normalize_cjk_font_family("Noto Sans SC"), "Noto Sans CJK SC")
        self.assertEqual(normalize_cjk_font_family("Noto Serif SC"), "Noto Serif CJK SC")
        self.assertEqual(normalize_cjk_font_family("宋体"), "SimSun")
        self.assertEqual(normalize_cjk_font_family("微软雅黑"), "Microsoft YaHei")
        self.assertEqual(normalize_font_family("Times"), "Times New Roman")
        self.assertEqual(normalize_font_family("Noto Sans SC"), "Noto Sans CJK SC")
        with self.assertRaisesRegex(ValueError, "DISALLOWED_FONT_FAMILY"):
            normalize_font_family("Comic Sans MS")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spec = root / "flow.yaml"
            spec.write_text(
                yaml.safe_dump(
                    {
                        "layout": "free_canvas",
                        "canvas": [120, 70],
                        "style": "flat",
                        "font_family": "Times",
                        "cjk_font_family": "Noto Sans SC",
                        "steps": [{"id": "m", "x": 10, "y": 10, "w": 40, "h": 40, "asset": {"model": "molecule", "smiles": "O=C=O", "evidence_type": "schematic"}}],
                    },
                    allow_unicode=True,
                ),
                encoding="utf-8",
            )
            loaded = load_flow_spec(spec)
            self.assertEqual(loaded["font_family"], "Times New Roman")
            self.assertEqual(loaded["cjk_font_family"], "Noto Sans CJK SC")

            ir = asset_to_ir({"model": "molecule", "smiles": "O=C=O", "evidence_type": "hypothetical"}, spec)
            self.assertEqual(ir["scientific_entities"][0]["evidence_type"], "hypothetical")
            with self.assertRaisesRegex(ValueError, "EVIDENCE_INVALID"):
                asset_to_ir({"model": "molecule", "smiles": "O=C=O", "evidence_type": "data_derived"}, spec)

    def test_mesh_shoot_flexible_views_aspect_and_tight_crop_uv_remap(self):
        views = normalize_studio_views([
            "top",
            {"name": "hero", "azimuth": 10, "elevation": 23},
            {"name": "side_elev"},
            ["custom", -25, 30],
            "alt:45:15",
        ])
        self.assertEqual(
            views,
            [
                ("top", 0.0, 88.0),
                ("hero", 10.0, 23.0),
                ("side_elev", 80.0, 15.0),
                ("custom", -25.0, 30.0),
                ("alt", 45.0, 15.0),
            ],
        )
        self.assertEqual(normalize_studio_views("front_iso,top"), [("front_iso", 35.0, 25.0), ("top", 0.0, 88.0)])
        self.assertAlmostEqual(_parse_aspect_ratio("16:9"), 16 / 9, places=4)
        self.assertAlmostEqual(_parse_aspect_ratio([3, 2]), 1.5, places=4)
        with self.assertRaisesRegex(ValueError, "MESH_SHOOT_INVALID_ASPECT"):
            _parse_aspect_ratio(10.0)

        with tempfile.TemporaryDirectory() as td:
            png = Path(td) / "render.png"
            im = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
            ImageDraw.Draw(im).rectangle((50, 80, 149, 119), fill=(20, 120, 120, 255))
            im.save(png)
            info = tight_crop_rgba(png, pad_px=10)
            self.assertEqual(info["orig_size"], [200, 200])
            self.assertEqual(info["crop_box"], [40, 70, 160, 130])
            self.assertEqual(info["new_size"], [120, 60])
            # Center pixel (100, 100) was (0.5, 0.5) in original -> still (0.5, 0.5) in symmetric crop
            self.assertEqual(remap_uv_after_crop((0.5, 0.5), (200, 200), (40, 70, 160, 130)), (0.5, 0.5))
            # Top-left corner of rectangle (50, 80) -> (10/120, 10/60)
            u, v = remap_uv_after_crop((0.25, 0.40), (200, 200), (40, 70, 160, 130))
            self.assertAlmostEqual(u, 10 / 120, places=3)
            self.assertAlmostEqual(v, 10 / 60, places=3)

    def test_mcp_multi_root_sandbox_and_setup_python_module(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            root_a = base / "ws_a"
            root_b = base / "ws_b"
            root_c = base / "ws_forbidden"
            for d in (root_a, root_b, root_c):
                d.mkdir()
            img_b = root_b / "sample.png"
            Image.new("RGB", (640, 480), (240, 244, 248)).save(img_b, dpi=(300, 300))
            (root_c / "secret.png").write_bytes(img_b.read_bytes())

            sb = WorkspaceSandbox(root_a, allowed_roots=[root_b])
            self.assertEqual(sb.resolve_path(str(img_b), must_exist=True), img_b.resolve())
            self.assertEqual(sb.owner_root(img_b), root_b.resolve())
            with self.assertRaises(SandboxError) as ctx:
                sb.resolve_path(str(root_c / "secret.png"), must_exist=True)
            self.assertEqual(ctx.exception.code, "PATH_OUTSIDE_WORKSPACE")

            # Multi-root McpServer allows figure_init inside root_b with font_pair="cn_nature"
            srv = McpServer(root_a, allowed_roots=[root_b], profile="core")
            out_yaml = root_b / "flow.yaml"
            res = srv._tool_figure_init({
                "source_dir": str(root_b),
                "out_path": str(out_yaml),
                "journal": "nature_double",
                "font_pair": "cn_nature",
            })
            self.assertTrue(res["ok"])
            doc = yaml.safe_load(out_yaml.read_text(encoding="utf-8"))
            self.assertEqual(doc["font_family"], "Times New Roman")
            self.assertEqual(doc["cjk_font_family"], "SimSun")
            # Forbidden root_c is still blocked
            with self.assertRaises(SandboxError):
                srv._tool_figure_init({"source_dir": str(root_c), "out_path": str(root_c / "flow.yaml")})

            # setup-mcp supports --allow-roots and --use-python-module
            cfg = setup_mcp_client(
                "antigravity",
                root_a,
                profile="core",
                allow_roots=[root_b],
                prefer_python_module=True,
                write=False,
            )
            self.assertEqual(Path(cfg["command"]).resolve(), Path(sys.executable).resolve())
            self.assertEqual(cfg["args"][:2], ["-m", "sci_fig.mcp"])
            self.assertIn("--allow-roots", cfg["args"])
            self.assertEqual(cfg["args"][-2:], ["--profile", "core"])

    def test_external_review_flags_illustrator_svg11_compat_issues(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "legacy.svg"
            bad.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="90mm" height="50mm" viewBox="0 0 90 50">'
                '<defs><marker id="a" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z"/></marker></defs>'
                '<text x="10" y="20" font-family="\'Times New Roman\', \'SimSun\', serif" font-size="3" '
                'paint-order="stroke" stroke="#FFFFFF" stroke-width="1">CO<tspan baseline-shift="sub">2</tspan></text>'
                '</svg>',
                encoding="utf-8",
            )
            rep = review_external_figure(bad, journal="nature_single")
            codes = {f["code"] for f in rep["findings"]}
            self.assertIn("SVG11_ILLUSTRATOR_COMPAT", codes)
            issues = rep["metrics"]["svg11_illustrator_issues"]
            self.assertEqual(issues.get("paint-order"), 1)
            self.assertEqual(issues.get("auto-start-reverse"), 1)
            self.assertEqual(issues.get("baseline-shift"), 1)
            self.assertEqual(issues.get("font-family-stack"), 1)

    def test_alpha_aware_busyness_field_distinguishes_transparent_whitespace(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            png = root / "hero.png"
            im = Image.new("RGBA", (400, 200), (0, 0, 0, 0))
            # Draw opaque dark subject strictly in center [140..260, 60..140]
            ImageDraw.Draw(im).rectangle((140, 60, 260, 140), fill=(30, 50, 70, 255))
            im.save(png)
            flow_path = root / "flow.yaml"
            flow_path.write_text(
                yaml.safe_dump(
                    {
                        "layout": "free_canvas",
                        "canvas": [100.0, 50.0],
                        "style": "flat",
                        "steps": [{
                            "id": "hero", "unit": "mm", "x": 0.0, "y": 0.0, "w": 100.0, "h": 50.0,
                            "chrome": "none", "label_position": "none",
                            "asset": {"model": "image", "image_file": "hero.png", "fit": "fill"},
                        }],
                    }
                ),
                encoding="utf-8",
            )
            ir = flow_to_ir(load_flow_spec(flow_path), flow_path, data_dir=root)
            bf = _BusynessField(ir, root, {"s1_view": ((0.0, 0.0, 100.0, 50.0), False)})
            # Transparent corner [2..18, 2..10] must have ~0 score and 0 foreground overlap
            self.assertLess(bf.box_score((2.0, 2.0, 18.0, 10.0)), 0.05)
            self.assertLess(bf.foreground_overlap_fraction((2.0, 2.0, 18.0, 10.0)), 0.05)
            # Opaque subject center [40..60, 18..32] must have high score and >0.9 overlap
            self.assertGreater(bf.box_score((40.0, 18.0, 60.0, 32.0)), 0.8)
            self.assertGreater(bf.foreground_overlap_fraction((40.0, 18.0, 60.0, 32.0)), 0.9)


if __name__ == "__main__":
    unittest.main(verbosity=2)
