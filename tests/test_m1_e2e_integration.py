"""Milestone 1 cross-branch E2E integration test.

Exercises all 4 Milestone 1 pillars together:
- `sci_fig.draw2d.Canvas` + `IsoProjection` + `mark_anchor` -> SVG + v1 `*.anchors.json`
- `free_canvas` `flow.yaml` with `anchors_file` + `{ref, anchor}` callouts + `text_manifest.json`
- MCP `figure_compose` -> SVG + PPTX + compact `issues` + zero host-path leakage
- `python-pptx` label edit + anchor-bound overlay move -> atomic `deliver_figure(..., sync_pptx=..., export_dir=...)`
- 5-format rev-B parity, `{ref, anchor}` + updated `offset_mm` preservation, and stale rev-A TIFF rejection
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.util import Mm

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.anchors import ANCHOR_SCHEMA_VERSION, ANCHOR_SPACE, load_anchors_sidecar, sha256_file
from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg
from sci_fig.deliver import deliver_figure, deliver_project, verify_delivery_bundle
from sci_fig.draw2d import Canvas, IsoProjection
from sci_fig.flow_specs import load_flow_spec
from sci_fig.mcp.server import McpServer

_LEAK_PATTERNS = [
    re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:(?:\\|/(?!\s))"),
    re.compile(r"\\\\[A-Za-z0-9_.-]+\\"),
    re.compile(r"(?<![A-Za-z0-9_.:/-])/(?:Users|home|root|tmp|var|etc|opt|usr|private|mnt|Volumes)/"),
]


def _iter_strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_strings(item)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _iter_strings(v)


def _assert_no_host_paths(payload: Any, workspace: Path) -> None:
    raw = json.dumps(payload, ensure_ascii=False)
    forbidden = {
        str(ROOT),
        ROOT.as_posix(),
        str(workspace.resolve()),
        workspace.resolve().as_posix(),
        str(Path.home().resolve()),
        Path.home().resolve().as_posix(),
        str(Path(tempfile.gettempdir()).resolve()),
        Path(tempfile.gettempdir()).resolve().as_posix(),
    }
    low = raw.lower() if os.name == "nt" else raw
    for lit in forbidden:
        if not lit:
            continue
        needle = lit.lower() if os.name == "nt" else lit
        assert needle not in low, f"Host path literal leaked: {lit!r} in {raw[:400]!r}"
    for s in _iter_strings(payload):
        for pat in _LEAK_PATTERNS:
            m = pat.search(s)
            assert m is None, f"Host path pattern {m.group(0)!r} leaked in string: {s[:400]!r}"


def _build_25d_stack_asset(work_dir: Path) -> tuple[Path, Path, dict[str, Any]]:
    """Create an original domain-agnostic 2.5D isometric stack SVG + v1 anchor sidecar."""
    canvas = Canvas(
        84.0,
        58.0,
        title="Isometric Layered Solid Assembly",
        desc="Original 2.5D vector baseplate generated with sci_fig.draw2d",
    )
    iso = IsoProjection(origin=(42.0, 39.0), scale=4.0, angle_deg=30.0)

    # Keep panel card crisp white so solid-geometry foreground contrast stays high on paper
    canvas.rect(1.0, 1.0, 82.0, 56.0, fill="#FFFFFF", stroke="#404448", stroke_width=0.25, rx=1.8)

    with canvas.layer(id="iso_stack"):
        # Bottom metallic substrate slab (deep charcoal)
        base_pts = iso.iso_box(canvas, -3.0, -2.4, 0.0, 6.0, 4.8, 1.4, fill="#404448", stroke="#1C1F22")
        # Middle LLZO ceramic electrolyte layer (Okabe-Ito deep blue)
        mid_pts = iso.iso_box(canvas, -3.0, -2.4, 1.4, 6.0, 4.8, 1.7, fill="#0072B2", stroke="#1C1F22")
        # Upper hexagonal cathode prism (Okabe-Ito deep orange-amber)
        hex_fp = [
            (1.75 * math.cos(i * math.pi / 3.0), 1.75 * math.sin(i * math.pi / 3.0))
            for i in range(6)
        ]
        iso.iso_prism(canvas, hex_fp, 3.1, 1.2, fill="#D55E00", stroke="#1C1F22")
        # Top contact cylinder (Okabe-Ito deep teal-green)
        top_pts = iso.iso_cylinder(canvas, 0.0, 0.0, 4.3, 0.95, 1.3, fill="#007A59", stroke="#1C1F22")

    canvas.mark_anchor("cathode_top", *top_pts["top_center"], visibility="visible")
    canvas.mark_anchor("electrolyte_edge", *mid_pts["right_center"], visibility="visible")
    canvas.mark_anchor("anode_base", *base_pts["right_center"], visibility="visible")

    svg_path = work_dir / "stack_25d.svg"
    save_info = canvas.save(svg_path, check_palette=True)
    anc_path = Path(save_info["anchors_path"])
    return svg_path, anc_path, save_info


class TestM1CrossBranchE2E(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="m1_e2e_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        from sci_fig.export.chrome_session import shutdown_preview_chrome

        shutdown_preview_chrome()

    def test_draw2d_anchors_compose_pptx_edit_and_atomic_deliver_e2e(self) -> None:
        ws = self.root / "ws"
        ws.mkdir(parents=True, exist_ok=True)

        # 1. Create original 2.5D schematic asset via Canvas + IsoProjection + mark_anchor
        svg_path, anc_path, save_info = _build_25d_stack_asset(ws)
        self.assertTrue(svg_path.is_file())
        self.assertTrue(anc_path.is_file())
        self.assertEqual(anc_path.name, "stack_25d.anchors.json")
        self.assertEqual(save_info["anchor_count"], 3)
        self.assertTrue(save_info["palette_audit"]["ok"], save_info["palette_audit"])

        insp = inspect_and_sanitize_external_svg(svg_path, "e2e_")
        self.assertFalse(insp.outlined_text_detected)
        self.assertEqual(insp.view_box, (0.0, 0.0, 84.0, 58.0))

        sidecar = load_anchors_sidecar(anc_path, base_dir=ws)
        self.assertEqual(sidecar.version, ANCHOR_SCHEMA_VERSION)
        self.assertEqual(sidecar.space, ANCHOR_SPACE)
        self.assertEqual(sidecar.asset, "stack_25d.svg")
        self.assertEqual(sidecar.asset_sha256, sha256_file(svg_path))
        self.assertEqual(sidecar.viewbox, (0.0, 0.0, 84.0, 58.0))

        # 2. Author free_canvas flow.yaml using anchors_file + {ref, anchor} callouts + text_manifest.json
        flow_yaml = ws / "flow.yaml"
        flow_yaml.write_text(
            "# Milestone 1 cross-branch E2E flow\n"
            "layout: free_canvas\n"
            "canvas: [183.0, 95.0]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: stack_panel\n"
            "    unit: mm\n"
            "    x: 12.0\n"
            "    y: 22.0\n"
            "    w: 84.0\n"
            "    h: 58.0\n"
            "    anchors_file: stack_25d.anchors.json\n"
            "    asset:\n"
            "      model: plot_svg\n"
            "      svg_file: stack_25d.svg\n"
            "      plotting_tool: sci_fig.draw2d\n"
            "overlays:\n"
            "  - id: lbl_title\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [91.5, 9.0]\n"
            "    text: \"Li_7La_3Zr_2O_{12} Solid Electrolyte Stack (schematic)\"\n"
            "    font_size_pt: 9.5\n"
            "    bold: true\n"
            "    color: '#0F172A'\n"
            "  - id: callout_top\n"
            "    type: elbow_callout\n"
            "    target: {ref: stack_panel, anchor: cathode_top}\n"
            "    end: {ref: stack_panel, anchor: cathode_top, offset_mm: [52.0, -3.0]}\n"
            "    text: \"Top Collector\"\n"
            "    font_size_pt: 8.5\n"
            "    color: '#192E43'\n"
            "    dot: true\n"
            "  - id: callout_mid\n"
            "    type: elbow_callout\n"
            "    target: {ref: stack_panel, anchor: electrolyte_edge}\n"
            "    end: {ref: stack_panel, anchor: electrolyte_edge, offset_mm: [44.0, 0.0]}\n"
            "    text: \"Li_7La_3Zr_2O_{12} Core\"\n"
            "    font_size_pt: 8.5\n"
            "    color: '#192E43'\n"
            "    dot: true\n"
            "  - id: lbl_anode\n"
            "    type: text\n"
            "    pos: {ref: stack_panel, anchor: anode_base, offset_mm: [58.0, 7.0]}\n"
            "    text: \"Anode Substrate\"\n"
            "    font_size_pt: 8.5\n"
            "    color: '#192E43'\n",
            encoding="utf-8",
        )

        manifest_a = ws / "text_manifest_a.json"
        manifest_a.write_text(
            json.dumps(
                {
                    "version": 1,
                    "required_labels": [
                        "Li_7La_3Zr_2O_{12}",
                        "Li₇La₃Zr₂O₁₂",
                        "Top Collector",
                        "Anode Substrate",
                    ],
                    "required_disclosures": ["schematic"],
                    "forbidden_terms": ["TODO", "placeholder"],
                    "editability": {
                        "native_overlays": ["lbl_title", "callout_top", "callout_mid", "lbl_anode"],
                        "panel_assets": ["stack_25d.svg"],
                    },
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # 3. Run MCP figure_compose -> verify SVG + PPTX + compact issues + zero host path leaks
        server = McpServer(ws, profile="core")
        compose_res, is_err = server._call_tool_payload(
            "figure_compose",
            {
                "spec_file": "flow.yaml",
                "out_dir": "compose_out",
                "quality": "final",
                "journal": "nature_double",
                "autofix": True,
            },
        )
        self.assertFalse(is_err, compose_res)
        self.assertTrue(compose_res["ok"], compose_res)
        self.assertEqual(compose_res["verdict"], "PASS", compose_res)
        self.assertTrue((ws / compose_res["svg_path"]).is_file())
        self.assertTrue((ws / compose_res["pptx_path"]).is_file())
        self.assertIsInstance(compose_res["issues"], list)
        self.assertLessEqual(len(compose_res["issues"]), 5)
        self.assertIsInstance(compose_res["inspect_crops"], list)
        _assert_no_host_paths(compose_res, ws)

        # Deliver rev-A baseline into out_dir + custom_export_dir to leave a real rev-A TIFF on disk
        out_dir = ws / "fig_out"
        custom_export_dir = ws / "custom_exports"
        rev_a = deliver_figure(
            flow_yaml,
            out_dir,
            export_dir=custom_export_dir,
            journal="nature_double",
            formats=("pdf", "png", "tiff"),
            dpi=600,
            strict=True,
            check_svg_geometry=True,
            manifest_path=manifest_a,
        )
        self.assertTrue(rev_a["ok"], rev_a)
        self.assertTrue(rev_a["delivery_ready"], rev_a)
        self.assertTrue(rev_a["committed"])
        self.assertTrue(rev_a["svg_geometry_checked"])
        self.assertEqual(rev_a["text_manifest"]["status"], "PASS")

        rev_a_svg = (out_dir / "figure_editable.svg").read_text(encoding="utf-8")
        rev_a_pdf = (custom_export_dir / "figure.pdf").read_bytes()
        rev_a_png = (custom_export_dir / "figure_600dpi.png").read_bytes()
        rev_a_tiff = (custom_export_dir / "figure_600dpi.tif").read_bytes()
        self.assertIn("Top Collector", rev_a_svg)

        # Plant an extra stale competing rev-A .tiff sibling on disk to verify stale cleanup
        stale_sibling = custom_export_dir / "figure_600dpi.tiff"
        stale_sibling.write_bytes(rev_a_tiff)

        # 4. Modify a text label AND move anchor-bound overlays in figure_editable.pptx -> edited.pptx
        prs = Presentation(str(out_dir / "figure_editable.pptx"))
        edited_callout = False
        moved_anode = False
        for sh in prs.slides[0].shapes:
            if sh.name == "callout_top_text" and sh.has_text_frame:
                sh.text_frame.clear()
                sh.text_frame.paragraphs[0].add_run().text = "Cathode Cap"
                sh.left += int(round(Mm(4.0)))
                sh.top -= int(round(Mm(2.5)))
                edited_callout = True
            elif sh.name == "lbl_anode":
                sh.left += int(round(Mm(5.0)))
                sh.top += int(round(Mm(3.5)))
                moved_anode = True
        self.assertTrue(edited_callout and moved_anode)
        edited_pptx = ws / "edited.pptx"
        prs.save(str(edited_pptx))

        # 5. Run deliver_figure(..., sync_pptx=edited_pptx, export_dir=custom_export_dir, ...)
        manifest_b = ws / "text_manifest.json"
        manifest_b.write_text(
            json.dumps(
                {
                    "version": 1,
                    "required_labels": [
                        "Li_7La_3Zr_2O_{12}",
                        "Li₇La₃Zr₂O₁₂",
                        "Cathode Cap",
                        "Anode Substrate",
                    ],
                    "required_disclosures": ["schematic"],
                    "forbidden_terms": ["Top Collector", "TODO"],
                    "editability": {
                        "native_overlays": ["lbl_title", "callout_top", "callout_mid", "lbl_anode"],
                        "panel_assets": ["stack_25d.svg"],
                    },
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        rev_b = deliver_figure(
            flow_yaml,
            out_dir,
            sync_pptx=edited_pptx,
            export_dir=custom_export_dir,
            journal="nature_double",
            formats=("pdf", "png", "tiff"),
            dpi=600,
            manifest_path=manifest_b,
            strict=True,
            check_svg_geometry=True,
        )
        self.assertTrue(rev_b["ok"], rev_b)
        self.assertTrue(rev_b["delivery_ready"], rev_b)
        self.assertTrue(rev_b["committed"])
        self.assertFalse(rev_b["rolled_back"])
        self.assertTrue(rev_b["svg_geometry_checked"])
        self.assertEqual(rev_b["audit_status"], "PASS")
        self.assertEqual(rev_b["review_status"], "PASS")
        self.assertEqual(rev_b["text_manifest"]["status"], "PASS")
        self.assertNotEqual(rev_b["version_hash"], rev_a["version_hash"])
        self.assertTrue(rev_b["sync"]["yaml_written"])
        self.assertTrue(Path(rev_b["sync"]["backup_path"]).is_file())
        self.assertFalse(stale_sibling.exists(), "Stale rev-A .tiff sibling must be removed on commit")

        # Verify {ref, anchor} preserved with updated offset_mm (and comment preserved) in flow.yaml
        yaml_text = flow_yaml.read_text(encoding="utf-8")
        self.assertIn("# Milestone 1 cross-branch E2E flow", yaml_text)
        reloaded = load_flow_spec(flow_yaml)
        ov_by_id = {ov["id"]: ov for ov in reloaded["overlays"]}

        co_top = ov_by_id["callout_top"]
        self.assertEqual(co_top["text"], "Cathode Cap")
        self.assertEqual(co_top["target"], {"ref": "stack_panel", "anchor": "cathode_top"})
        self.assertIsInstance(co_top["end"], dict)
        self.assertEqual(co_top["end"]["ref"], "stack_panel")
        self.assertEqual(co_top["end"]["anchor"], "cathode_top")
        self.assertNotIn("at", co_top["end"])
        self.assertAlmostEqual(co_top["end"]["offset_mm"][0], 56.0, delta=0.2)
        self.assertAlmostEqual(co_top["end"]["offset_mm"][1], -5.5, delta=0.2)

        lbl_anode = ov_by_id["lbl_anode"]
        self.assertIsInstance(lbl_anode["pos"], dict)
        self.assertEqual(lbl_anode["pos"]["ref"], "stack_panel")
        self.assertEqual(lbl_anode["pos"]["anchor"], "anode_base")
        self.assertNotIn("at", lbl_anode["pos"])
        self.assertAlmostEqual(lbl_anode["pos"]["offset_mm"][0], 63.0, delta=0.2)
        self.assertAlmostEqual(lbl_anode["pos"]["offset_mm"][1], 10.5, delta=0.2)

        # Verify custom_export_dir was actually reviewed
        self.assertEqual(Path(rev_b["export_dir"]).resolve(), custom_export_dir.resolve())
        for fmt in ("pdf", "png", "tiff"):
            self.assertTrue(
                Path(rev_b["reviewed_files"][fmt]).resolve().is_relative_to(custom_export_dir.resolve()),
                f"Expected reviewed {fmt} inside custom_export_dir, got {rev_b['reviewed_files']}",
            )

        # Verify ALL 5 formats reflect rev-B
        rev_b_svg = (out_dir / "figure_editable.svg").read_text(encoding="utf-8")
        self.assertIn("Cathode Cap", rev_b_svg)
        self.assertNotIn("Top Collector", rev_b_svg)
        self.assertNotEqual(rev_b_svg, rev_a_svg)

        prs_b = Presentation(str(out_dir / "figure_editable.pptx"))
        pptx_text = "\n".join(
            sh.text_frame.text for sh in prs_b.slides[0].shapes if sh.has_text_frame
        )
        self.assertIn("Cathode Cap", pptx_text)
        self.assertNotIn("Top Collector", pptx_text)

        self.assertNotEqual((custom_export_dir / "figure.pdf").read_bytes(), rev_a_pdf)
        self.assertNotEqual((custom_export_dir / "figure_600dpi.png").read_bytes(), rev_a_png)
        rev_b_tiff = (custom_export_dir / "figure_600dpi.tif").read_bytes()
        self.assertNotEqual(rev_b_tiff, rev_a_tiff)

        # 6. Inject stale rev-A TIFF -> delivery_ready MUST become False!
        (custom_export_dir / "figure_600dpi.tif").write_bytes(rev_a_tiff)
        tampered = verify_delivery_bundle(
            out_dir,
            export_dir=custom_export_dir,
            journal="nature_double",
            dpi=600,
            strict=True,
            check_svg_geometry=True,
            manifest_path=manifest_b,
        )
        self.assertTrue(tampered["ok"])
        self.assertFalse(tampered["delivery_ready"], "Stale rev-A TIFF MUST fail delivery_ready")
        self.assertFalse(tampered["hash_parity"]["ok"])
        tampered_codes = {f["code"] for f in tampered["findings"]}
        self.assertTrue(
            {"DELIVERABLE_HASH_MISMATCH", "EXPORT_MISMATCH"} & tampered_codes,
            f"Expected hash/export mismatch code, got {tampered_codes}",
        )

        # Also verify deliver_project(..., verify_only=True) rejects the stale rev-A TIFF
        dp_verify = deliver_project(
            out_dir,
            export_dir=custom_export_dir,
            journal="nature_double",
            dpi=600,
            strict=True,
            check_svg_geometry=True,
            manifest_path=manifest_b,
            verify_only=True,
        )
        self.assertTrue(dp_verify["ok"])
        self.assertFalse(dp_verify["delivery_ready"])

        # 7. Restore rev-B TIFF and verify optional flow_yaml checks source_flow_sha256 & anchor_files_sha256
        (custom_export_dir / "figure_600dpi.tif").write_bytes(rev_b_tiff)
        clean_src_verify = deliver_project(
            out_dir,
            export_dir=custom_export_dir,
            journal="nature_double",
            dpi=600,
            strict=True,
            check_svg_geometry=True,
            manifest_path=manifest_b,
            verify_only=True,
            flow_yaml=flow_yaml,
        )
        self.assertTrue(clean_src_verify["delivery_ready"], clean_src_verify)

        # Also check MCP figure_deliver(verify_only=True, flow_yaml="flow.yaml")
        mcp_clean, is_err = server._call_tool_payload(
            "figure_deliver",
            {
                "project_dir": "fig_out",
                "export_dir": "custom_exports",
                "flow_yaml": "flow.yaml",
                "manifest_file": "text_manifest.json",
                "journal": "nature_double",
                "dpi": 600,
                "strict": True,
                "verify_only": True,
            },
        )
        self.assertFalse(is_err, mcp_clean)
        self.assertTrue(mcp_clean["delivery_ready"], mcp_clean)
        _assert_no_host_paths(mcp_clean, ws)

        # Mutate flow.yaml on disk -> verify_only with flow_yaml MUST detect SOURCE_FLOW_HASH_MISMATCH
        orig_flow_bytes = flow_yaml.read_bytes()
        try:
            flow_yaml.write_text(flow_yaml.read_text(encoding="utf-8") + "\n# mutated after delivery\n", encoding="utf-8")
            drift_flow = verify_delivery_bundle(
                out_dir,
                export_dir=custom_export_dir,
                journal="nature_double",
                dpi=600,
                strict=True,
                check_svg_geometry=True,
                manifest_path=manifest_b,
                flow_yaml=flow_yaml,
            )
            self.assertFalse(drift_flow["delivery_ready"])
            self.assertIn("SOURCE_FLOW_HASH_MISMATCH", {f["code"] for f in drift_flow["findings"]})
        finally:
            flow_yaml.write_bytes(orig_flow_bytes)

        # Mutate stack_25d.anchors.json on disk -> verify_only with flow_yaml MUST detect ANCHOR_HASH_MISMATCH
        orig_anc_bytes = anc_path.read_bytes()
        try:
            anc_doc = json.loads(anc_path.read_text(encoding="utf-8"))
            anc_doc["anchors"]["cathode_top"]["uv"] = [0.51, 0.25]
            anc_path.write_text(json.dumps(anc_doc, indent=2), encoding="utf-8")
            drift_anc = deliver_project(
                out_dir,
                export_dir=custom_export_dir,
                journal="nature_double",
                dpi=600,
                strict=True,
                check_svg_geometry=True,
                manifest_path=manifest_b,
                verify_only=True,
                flow_yaml=flow_yaml,
            )
            self.assertFalse(drift_anc["delivery_ready"])
            self.assertIn("ANCHOR_HASH_MISMATCH", {f["code"] for f in drift_anc["findings"]})
        finally:
            anc_path.write_bytes(orig_anc_bytes)

    def test_draw2d_iso_shading_preserves_inter_solid_cvd_detection(self) -> None:
        """Auto-shaded 2.5D walls must not self-collide, while red/green solids must still fail CVD audit."""
        from sci_fig.validation.color_audit import audit_color_semantics

        ws = self.root / "cvd_check"
        ws.mkdir(parents=True, exist_ok=True)
        canvas = Canvas(60.0, 40.0)
        iso = IsoProjection(origin=(30.0, 26.0), scale=3.5)
        iso.iso_box(canvas, -2.5, -1.0, 0.0, 2.0, 2.0, 1.5, fill="#CC3333", stroke="#222222")
        iso.iso_box(canvas, 0.5, -1.0, 0.0, 2.0, 2.0, 1.5, fill="#339933", stroke="#222222")
        svg_path = ws / "bad_cvd.svg"
        save_info = canvas.save(svg_path, check_palette=True)
        self.assertFalse(save_info["palette_audit"]["ok"])
        self.assertTrue(any("CVD_" in i["code"] for i in save_info["palette_audit"]["issues"]))

        node = {
            "object_id": "bad_panel",
            "generator": "external_svg",
            "params": {
                "svg_file": svg_path.name,
                "plotting_tool": "sci_fig.draw2d",
                "svg_sha256": sha256_file(svg_path),
            },
        }
        issues, _ = audit_color_semantics({"geometry_nodes": [node]}, ws)
        self.assertTrue(
            any(i["code"].startswith("CVD_") and i["severity"] == "error" for i in issues),
            f"Expected hard CVD error between red and green iso_box solids, got {issues}",
        )


if __name__ == "__main__":
    unittest.main()
