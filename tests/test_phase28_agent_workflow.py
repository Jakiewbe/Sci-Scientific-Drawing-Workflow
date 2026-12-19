"""Phase 28. Agent-facing MCP workflow and final-artwork inspection."""
from __future__ import annotations

import json
import shutil
import uuid
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from sci_fig.mcp.server import McpServer
from sci_fig.skills_catalog import list_skills, read_skill


class Phase28AgentWorkflowTests(unittest.TestCase):
    def setUp(self):
        # Use a directly-created project scratch directory. Some managed
        # Windows runners deny writes to mkdtemp-created directories.
        self.root = Path.cwd() / ".tmp" / f"phase28-{uuid.uuid4().hex}"
        self.root.mkdir(parents=True)
        self.server = McpServer(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_tools_list_schemas_and_models(self):
        names = {item["name"] for item in self.server._tool_specs}
        expected = {f"{kind}_{action}" for kind in ("asset", "flow") for action in
                    ("build", "explore", "pick", "history", "revert")}
        expected |= {"paper_build", "list_models", "inspect_render"}
        self.assertTrue(expected <= names)
        for item in self.server._tool_specs:
            self.assertIn("inputSchema", item)
            self.assertEqual(item["inputSchema"].get("type"), "object")
        payload, is_error = self.server._call_tool_payload("list_models", {})
        self.assertFalse(is_error)
        self.assertIn("separation_membrane", payload["models"])
        self.assertEqual(set(payload["parameters"].keys()), set(payload["models"]))
        self.assertNotIn("metal_center", payload["parameters"]["catalytic_cycle"])
        self.assertLessEqual(payload["limits"]["explore_variants_max"], 6)

    def test_grill_skill_is_discoverable(self):
        ids = {item["id"] for item in list_skills()}
        self.assertIn("figure-grill-interview", ids)
        text = read_skill("figure-grill-interview")
        self.assertIn("Figure Brief", text)
        resources = self.server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "resources/list"})
        uris = {item["uri"] for item in resources["result"]["resources"]}
        self.assertIn("sci-fig://skills/figure-grill-interview", uris)

    def test_inspect_render_dual_background_and_edge_detection(self):
        out = self.root / "render.project"
        out.mkdir()
        image = Image.new("RGBA", (120, 80), (255, 255, 255, 0))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 10, 30, 65), fill=(20, 80, 160, 255))
        image.save(out / "figure_300dpi.png", dpi=(300, 300))
        payload, is_error = self.server._call_tool_payload("inspect_render", {"out_dir": "render.project"})
        self.assertFalse(is_error, payload)
        self.assertTrue(payload["edge_clipped"])
        self.assertEqual(payload["dpi"], [300.0, 300.0])
        self.assertTrue((out / "inspect_render.jpg").is_file())
        self.assertTrue((out / "inspect_render.json").is_file())
        self.assertNotIn(str(self.root), json.dumps(payload))
        self.assertNotIn("<workspace>", json.dumps(payload))
        self.assertIn("message_zh", payload["issues"][0])

        # Image name relative to out_dir is accepted, and faint low-alpha edges trigger contrast warning
        # (a 9/255 alpha dark stroke would falsely look high-contrast without alpha compositing)
        faint = Image.new("RGBA", (120, 80), (255, 255, 255, 0))
        ImageDraw.Draw(faint).rectangle((30, 20, 90, 60), fill=(10, 10, 10, 9))
        faint.save(out / "faint.png")
        faint_res, faint_err = self.server._call_tool_payload(
            "inspect_render", {"out_dir": "render.project", "image": "faint.png"}
        )
        self.assertFalse(faint_err, faint_res)
        self.assertTrue(faint_res["background_contrast_warning"])

    def test_inspect_render_rejects_outside_image(self):
        out = self.root / "render.project"
        out.mkdir()
        outside = self.root / "outside.png"
        Image.new("RGBA", (12, 12), "red").save(outside)
        payload, is_error = self.server._call_tool_payload(
            "inspect_render", {"out_dir": "render.project", "image": "outside.png"}
        )
        self.assertTrue(is_error)
        self.assertEqual(payload["error_code"], "PATH_OUTSIDE_WORKSPACE")

    def test_high_level_build_and_history_have_relative_paths(self):
        spec = self.root / "band.yaml"
        spec.write_text(
            """model: band_diagram\nstyle: flat\nlayers:\n  - {name: Electrode, kind: metal, ef: -4.7, color: '#2B7A9E'}\n  - {name: Active, kind: semiconductor, cb: -3.8, vb: -5.5, color: '#B8381E'}\n""",
            encoding="utf-8",
        )
        payload, is_error = self.server._call_tool_payload(
            "asset_build", {"spec_file": "band.yaml", "out_dir": "band.project", "quality": "preview"}
        )
        if is_error and "WinError 5" in payload.get("message", ""):
            self.skipTest("managed Windows TEMP ACL blocks Chrome raster scratch files")
        self.assertFalse(is_error, payload)
        self.assertEqual(payload["out_dir"], "band.project")
        self.assertTrue((self.root / "band.project" / "asset.png").is_file())
        hist, hist_error = self.server._call_tool_payload("asset_history", {"out_dir": "band.project"})
        self.assertFalse(hist_error, hist)
        self.assertEqual(hist["out_dir"], "band.project")
        self.assertTrue(hist["revisions"])
        serialized = json.dumps(payload)
        self.assertNotIn(str(self.root), serialized)
        self.assertNotIn("<workspace>", serialized)
        self.assertEqual(payload["asset_png"], "band.project/asset.png")
        self.assertEqual(payload["svg_path"], "band.project/figure_editable.svg")
        self.assertEqual(payload["pptx_path"], "band.project/figure_editable.pptx")

    def test_flow_explore_pick_and_paper_build_relative_paths(self):
        flow = self.root / "flow.yaml"
        flow.write_text(
            """title: Two-step 2D check
style: flat
layout: row
steps:
  - name: Band
    asset:
      model: band_diagram
      layers:
        - {name: ETL, cb: -4.0, vb: -6.2}
        - {name: Active, cb: -3.8, vb: -5.5, highlight: true}
  - name: Energy
    asset:
      model: energy_diagram
      states: [R, TS, P]
      pathways:
        - {label: Main, values: [0.0, 0.9, -0.4]}
""",
            encoding="utf-8",
        )
        exp, err = self.server._call_tool_payload(
            "flow_explore",
            {"spec_file": "flow.yaml", "out_dir": "exp_flow", "vary": "palette", "variants": ["nature_cool", "editorial_vector"]},
        )
        if err and "WinError 5" in exp.get("message", ""):
            self.skipTest("managed Windows TEMP ACL blocks Chrome raster scratch files")
        self.assertFalse(err, exp)
        self.assertEqual(exp["out_dir"], "exp_flow")
        self.assertNotIn("<workspace>", json.dumps(exp))

        picked, perr = self.server._call_tool_payload(
            "flow_pick",
            {"explore_dir": "exp_flow", "choice": "A", "out_dir": "picked_flow", "quality": "preview", "save_style": "picked_style.yaml"},
        )
        self.assertFalse(perr, picked)
        self.assertEqual(picked["png"], "picked_flow/figure.png")
        self.assertEqual(picked["pdf"], "picked_flow/figure.pdf")
        self.assertEqual(picked["saved_style"], "picked_style.yaml")
        self.assertNotIn("<workspace>", json.dumps(picked))

        paper = self.root / "paper.yaml"
        paper.write_text(
            """schema_version: "1.0"
title: Mini paper
paper_style: picked_style.yaml
figures:
  - id: Fig1
    kind: flow
    spec: flow.yaml
    quality: preview
""",
            encoding="utf-8",
        )
        built, berr = self.server._call_tool_payload(
            "paper_build",
            {"paper_yaml": "paper.yaml", "out_dir": "paper_out", "quality": "preview"},
        )
        self.assertFalse(berr, built)
        self.assertEqual(built["out_dir"], "paper_out")
        self.assertNotIn("<workspace>", json.dumps(built))
        self.assertTrue((self.root / "paper_out" / "paper_board.jpg").is_file())

    def test_high_level_tools_reject_parent_and_unc_paths(self):
        for name, args in (
            ("asset_build", {"spec_file": "../x.yaml", "out_dir": "x.project"}),
            ("paper_build", {"paper_yaml": r"C:secret.yaml", "out_dir": "paper.project"}),
            ("flow_history", {"out_dir": r"\\server\share\x"}),
        ):
            payload, is_error = self.server._call_tool_payload(name, args)
            self.assertTrue(is_error, (name, payload))
            self.assertIn(payload["error_code"], {"PATH_TRAVERSAL", "PATH_OUTSIDE_WORKSPACE"})


if __name__ == "__main__":
    unittest.main()
