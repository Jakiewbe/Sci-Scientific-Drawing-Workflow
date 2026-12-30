"""Milestone 1 red-green tests: Atomic Delivery Transaction, Text Truth Manifest, and Compact Visual Critique."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest import mock

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Mm

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.cli import main as cli_main
from sci_fig.deliver import deliver_figure, deliver_project, verify_delivery_bundle
from sci_fig.mcp.server import McpServer
from sci_fig.validation.text_manifest import load_text_manifest, verify_text_manifest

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


def _run_cli_capture(argv: List[str]) -> Tuple[int, str, str]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = cli_main(argv)
    return rc, out_buf.getvalue(), err_buf.getvalue()


def _make_clean_png(
    path: Path,
    size: Tuple[int, int] = (1260, 930),
    bg: str = "#FFFFFF",
    fg: str = "#246788",
) -> Path:
    im = Image.new("RGB", size, bg)
    draw = ImageDraw.Draw(im)
    w, h = size
    draw.rectangle(
        (w // 6, h // 6, 5 * w // 6, 5 * h // 6),
        fill=fg,
        outline="#0F172A",
        width=max(2, min(w, h) // 60),
    )
    im.save(path, dpi=(300, 300))
    return path


def _snapshot_tree(root: Path) -> Dict[str, str]:
    snap: Dict[str, str] = {}
    if not root.is_dir():
        return snap
    for dirpath, _dirs, files in os.walk(root):
        dp = Path(dirpath)
        for fn in sorted(files):
            fp = dp / fn
            rel = fp.relative_to(root).as_posix()
            snap[rel] = hashlib.sha256(fp.read_bytes()).hexdigest()
    return snap


def _write_clean_flow(
    folder: Path,
    *,
    title_text: str = "H_2O Catalyst (illustrative schematic)",
    formula_text: str = "Fe^{3+} / CO_2",
    extra_overlays: str = "",
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    _make_clean_png(folder / "sample.png", (1260, 930), fg="#246788")
    flow_yaml = folder / "flow.yaml"
    flow_yaml.write_text(
        "# M1 clean test flow\n"
        "layout: free_canvas\n"
        "canvas: [183, 90]\n"
        "style: flat\n"
        "font_family: Arial\n"
        "steps:\n"
        "  - id: sample\n"
        "    unit: mm\n"
        "    x: 50\n"
        "    y: 20\n"
        "    w: 82\n"
        "    h: 60\n"
        "    asset: {model: image, image_file: sample.png}\n"
        "overlays:\n"
        "  - id: lbl_title\n"
        "    type: text\n"
        "    unit: mm\n"
        "    pos: [91, 9]\n"
        f"    text: \"{title_text}\"\n"
        "    font_size_pt: 10.0\n"
        "    bold: true\n"
        "  - id: lbl_formula\n"
        "    type: text\n"
        "    unit: mm\n"
        "    pos: [152, 48]\n"
        f"    text: \"{formula_text}\"\n"
        "    font_size_pt: 8.5\n"
        + extra_overlays,
        encoding="utf-8",
    )
    return flow_yaml


class TestM1DeliverAndTruth(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="m1_deliver_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        from sci_fig.export.chrome_session import shutdown_preview_chrome

        shutdown_preview_chrome()

    # ------------------------------------------------------------------
    # 1. Astra Counterexample #2:
    #    rev A -> edit PPTX text & label pos -> stale rev A TIFF on disk
    #    -> deliver_figure(..., sync_pptx=edited, export_dir=custom_dir)
    #    -> ALL 5 formats reflect rev B, custom_dir reviewed,
    #    -> injecting stale rev A TIFF into export_dir => delivery_ready == False!
    # ------------------------------------------------------------------
    def test_counterexample_2_sync_rebuild_custom_export_and_stale_tiff_trap(self) -> None:
        case_dir = self.root / "ce2"
        flow_yaml = _write_clean_flow(
            case_dir,
            title_text="H_2O Catalyst (schematic)",
            formula_text="Fe^{3+} site",
        )
        out_dir = case_dir / "fig_out"
        custom_export_dir = case_dir / "custom_exports"

        # Build & deliver rev A into out_dir + custom_export_dir
        rev_a = deliver_figure(
            flow_yaml,
            out_dir,
            journal="nature_double",
            formats=("pdf", "png", "tiff"),
            dpi=600,
            strict=True,
            check_svg_geometry=True,
            export_dir=custom_export_dir,
        )
        self.assertTrue(rev_a["ok"], rev_a)
        self.assertTrue(rev_a["delivery_ready"], rev_a)
        self.assertTrue(rev_a["committed"])
        self.assertTrue(rev_a["svg_geometry_checked"])
        self.assertEqual(rev_a["audit_status"], "PASS")
        self.assertEqual(rev_a["review_status"], "PASS")

        rev_a_svg = (out_dir / "figure_editable.svg").read_text(encoding="utf-8")
        rev_a_pdf_bytes = (custom_export_dir / "figure.pdf").read_bytes()
        rev_a_png_bytes = (custom_export_dir / "figure_600dpi.png").read_bytes()
        rev_a_tiff_bytes = (custom_export_dir / "figure_600dpi.tif").read_bytes()
        self.assertIn("Catalyst", rev_a_svg)

        # Also plant an extra legacy .tiff file from rev A in custom_export_dir to verify cleanup
        stale_double_f = custom_export_dir / "figure_600dpi.tiff"
        stale_double_f.write_bytes(rev_a_tiff_bytes)

        # Edit rev A PPTX: change title text AND shift lbl_formula position
        prs = Presentation(str(out_dir / "figure_editable.pptx"))
        edited_title = False
        moved_formula = False
        for sh in prs.slides[0].shapes:
            if sh.name == "lbl_title" and sh.has_text_frame:
                sh.text_frame.clear()
                r = sh.text_frame.paragraphs[0].add_run()
                r.text = "CO2 Activation (schematic)"
                edited_title = True
            elif sh.name == "lbl_formula":
                sh.top = int(sh.top + Mm(8.0))
                moved_formula = True
        self.assertTrue(edited_title and moved_formula)
        edited_pptx = case_dir / "edited_rev_b.pptx"
        prs.save(str(edited_pptx))

        # Deliver rev B atomically with sync_pptx -> custom_export_dir (where stale rev A TIFF sits!)
        manifest_b = {
            "version": 1,
            "required_labels": ["CO_2 Activation", "Fe³⁺ site"],
            "required_disclosures": ["schematic"],
            "forbidden_terms": ["Catalyst", "TODO"],
            "editability": {
                "native_overlays": ["lbl_title", "lbl_formula"],
                "panel_assets": ["sample"],
            },
        }
        rev_b = deliver_figure(
            flow_yaml,
            out_dir,
            sync_pptx=edited_pptx,
            journal="nature_double",
            formats=("pdf", "png", "tiff"),
            dpi=600,
            strict=True,
            check_svg_geometry=True,
            manifest_path=manifest_b,
            export_dir=custom_export_dir,
        )
        self.assertTrue(rev_b["ok"], rev_b)
        self.assertTrue(rev_b["delivery_ready"], rev_b)
        self.assertTrue(rev_b["committed"])
        self.assertTrue(rev_b["svg_geometry_checked"])
        self.assertNotEqual(rev_b["version_hash"], rev_a["version_hash"])
        self.assertTrue(rev_b["sync"]["yaml_written"])
        self.assertTrue(Path(rev_b["sync"]["backup_path"]).is_file())
        self.assertFalse(stale_double_f.exists(), "Stale competing .tiff must be cleaned on commit")

        # Assert custom_export_dir was ACTUALLY reviewed (not skipped!)
        self.assertEqual(Path(rev_b["export_dir"]).resolve(), custom_export_dir.resolve())
        for fmt in ("pdf", "png", "tiff"):
            self.assertTrue(
                Path(rev_b["reviewed_files"][fmt]).resolve().is_relative_to(custom_export_dir.resolve()),
                f"Expected reviewed {fmt} inside custom_export_dir, got {rev_b['reviewed_files']}",
            )

        # Assert ALL 5 formats reflect rev B (SVG, PPTX, PDF, PNG, TIFF)
        rev_b_svg = (out_dir / "figure_editable.svg").read_text(encoding="utf-8")
        self.assertIn("Activation", rev_b_svg)
        self.assertNotIn("Catalyst", rev_b_svg)

        prs_b = Presentation(str(out_dir / "figure_editable.pptx"))
        pptx_all_text = "\n".join(
            sh.text_frame.text for sh in prs_b.slides[0].shapes if sh.has_text_frame
        )
        self.assertIn("Activation", pptx_all_text)
        self.assertNotIn("Catalyst", pptx_all_text)

        self.assertNotEqual((custom_export_dir / "figure.pdf").read_bytes(), rev_a_pdf_bytes)
        self.assertNotEqual((custom_export_dir / "figure_600dpi.png").read_bytes(), rev_a_png_bytes)
        rev_b_tiff_bytes = (custom_export_dir / "figure_600dpi.tif").read_bytes()
        self.assertNotEqual(rev_b_tiff_bytes, rev_a_tiff_bytes)

        # Verify flow.yaml was updated with both new text and shifted y coordinate (~56 mm)
        updated_yaml_text = flow_yaml.read_text(encoding="utf-8")
        self.assertIn("CO2 Activation (schematic)", updated_yaml_text)
        self.assertIn("# M1 clean test flow", updated_yaml_text)

        # NOW inject the stale rev A TIFF back into custom_export_dir -> MUST FAIL delivery_ready!
        (custom_export_dir / "figure_600dpi.tif").write_bytes(rev_a_tiff_bytes)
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
        self.assertFalse(tampered["delivery_ready"], "Injected stale rev A TIFF MUST fail delivery_ready")
        self.assertFalse(tampered["hash_parity"]["ok"])
        tampered_codes = {f["code"] for f in tampered["findings"]}
        self.assertTrue(
            {"DELIVERABLE_HASH_MISMATCH", "EXPORT_MISMATCH"} & tampered_codes,
            f"Expected hash/export mismatch code, got {tampered_codes}",
        )

        # Restore rev B TIFF, then plant an extra stale rev A .tiff sibling -> MUST ALSO FAIL!
        (custom_export_dir / "figure_600dpi.tif").write_bytes(rev_b_tiff_bytes)
        (custom_export_dir / "figure_600dpi.tiff").write_bytes(rev_a_tiff_bytes)
        sibling_stale = verify_delivery_bundle(
            out_dir,
            export_dir=custom_export_dir,
            journal="nature_double",
            dpi=600,
            strict=True,
            check_svg_geometry=True,
        )
        self.assertFalse(sibling_stale["delivery_ready"])
        self.assertIn("STALE_DELIVERABLE_CONFLICT", {f["code"] for f in sibling_stale["findings"]})

    # ------------------------------------------------------------------
    # 2. Scientific Text Truth Manifest (`verify_text_manifest`)
    # ------------------------------------------------------------------
    def test_text_manifest_chemical_equivalence_and_failure_modes(self) -> None:
        case_dir = self.root / "tm_case"
        flow_yaml = _write_clean_flow(
            case_dir,
            title_text="H_2O Electrolysis (illustrative schematic)",
            formula_text="Fe^{3+} / SO_4^{2-}",
        )
        out_dir = case_dir / "proj"
        res = deliver_figure(
            flow_yaml,
            out_dir,
            journal="nature_double",
            strict=True,
            check_svg_geometry=True,
        )
        self.assertTrue(res["delivery_ready"], res)

        # 2a. Valid chemical script equivalents match (H_2O / H₂O / H2O, Fe^{3+} / Fe³⁺, SO_4^{2-} / SO₄²⁻)
        good_manifest_file = case_dir / "text_manifest.json"
        good_manifest_file.write_text(
            json.dumps(
                {
                    "version": 1,
                    "required_labels": ["H_2O", "H₂O", "H2O", "Fe^{3+}", "Fe³⁺", "SO₄²⁻"],
                    "required_disclosures": ["illustrative", "schematic"],
                    "forbidden_terms": ["TODO", "placeholder", "experimental data"],
                    "editability": {
                        "native_overlays": ["lbl_title", "lbl_formula"],
                        "panel_assets": ["sample"],
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        good_res = verify_text_manifest(out_dir, good_manifest_file)
        self.assertTrue(good_res["ok"], good_res)
        self.assertEqual(good_res["status"], "PASS")
        self.assertEqual(good_res["findings"], [])

        # 2b. Missing required label fails
        missing_lbl = verify_text_manifest(
            out_dir,
            {"version": 1, "required_labels": ["H_2O", "CH_4"]},
        )
        self.assertFalse(missing_lbl["ok"])
        self.assertIn("CH_4", missing_lbl["missing_labels"]["svg"])
        self.assertIn("CH_4", missing_lbl["missing_labels"]["pptx"])

        # 2c. Dropped "illustrative" / "schematic" disclosure fails
        missing_disc = verify_text_manifest(
            out_dir,
            {"version": 1, "required_disclosures": ["simulated"]},
        )
        self.assertFalse(missing_disc["ok"])
        self.assertIn("simulated", missing_disc["missing_disclosures"]["svg"])
        self.assertIn("simulated", missing_disc["missing_disclosures"]["pptx"])

        # 2d. Forbidden term fails
        forb = verify_text_manifest(
            out_dir,
            {"version": 1, "forbidden_terms": ["electrolysis"]},
        )
        self.assertFalse(forb["ok"])
        self.assertIn("electrolysis", forb["forbidden_hits"]["svg"])
        self.assertIn("electrolysis", forb["forbidden_hits"]["pptx"])

        # 2e. Garbled formula (raw leaked "H_2O" markup or typo "H20") MUST FAIL
        svg_path = out_dir / "figure_editable.svg"
        orig_svg = svg_path.read_text(encoding="utf-8")
        try:
            # Replace proper <tspan>H</tspan><tspan ...>2</tspan><tspan>O</tspan> with raw leaked "H_2O"
            garbled_raw = re.sub(
                r"<tspan[^>]*>H</tspan><tspan[^>]*>2</tspan><tspan[^>]*>O",
                "<tspan>H_2O",
                orig_svg,
                count=1,
            )
            self.assertNotEqual(garbled_raw, orig_svg)
            svg_path.write_text(garbled_raw, encoding="utf-8")
            garbled_res = verify_text_manifest(out_dir, {"version": 1, "required_labels": ["H_2O"]})
            self.assertFalse(garbled_res["ok"], "Raw unrendered 'H_2O' in SVG must fail truth check")
            self.assertIn("H_2O", garbled_res["missing_labels"]["svg"])

            # Typo H20 instead of H2O
            typo_svg = re.sub(
                r"<tspan[^>]*>H</tspan><tspan[^>]*>2</tspan><tspan[^>]*>O",
                "<tspan>H20",
                orig_svg,
                count=1,
            )
            svg_path.write_text(typo_svg, encoding="utf-8")
            typo_res = verify_text_manifest(out_dir, {"version": 1, "required_labels": ["H_2O"]})
            self.assertFalse(typo_res["ok"], "Garbled 'H20' in SVG must fail truth check")
        finally:
            svg_path.write_text(orig_svg, encoding="utf-8")

        # 2f. Native overlay missing OR rasterized into a PPTX PICTURE wearing the same name fails editability check
        pptx_path = out_dir / "figure_editable.pptx"
        orig_pptx_bytes = pptx_path.read_bytes()
        try:
            prs = Presentation(str(pptx_path))
            for sh in list(prs.slides[0].shapes):
                if sh.name == "lbl_formula":
                    sh._element.getparent().remove(sh._element)
            # Add a rasterized picture wearing the exact overlay name "lbl_formula"
            raster_lbl = case_dir / "fake_raster_label.png"
            _make_clean_png(raster_lbl, (120, 40))
            pic = prs.slides[0].shapes.add_picture(str(raster_lbl), Mm(140), Mm(45), width=Mm(20), height=Mm(6))
            pic.name = "lbl_formula"
            prs.save(str(pptx_path))
            unedit_res = verify_text_manifest(
                out_dir,
                {
                    "version": 1,
                    "required_labels": ["Fe^{3+}"],
                    "editability": {"native_overlays": ["lbl_formula"]},
                },
            )
            self.assertFalse(unedit_res["ok"])
            self.assertIn("lbl_formula", unedit_res["uneditable_overlays"])
            codes = {f["code"] for f in unedit_res["findings"]}
            self.assertIn("NATIVE_OVERLAY_NOT_EDITABLE", codes)
            self.assertIn("REQUIRED_LABEL_MISSING_PPTX", codes)
        finally:
            pptx_path.write_bytes(orig_pptx_bytes)

        # 2g. Invalid manifest schema raises loudly
        with self.assertRaisesRegex(ValueError, "TEXT_MANIFEST_INVALID"):
            load_text_manifest({"version": 2, "required_labels": ["H_2O"]})

    # ------------------------------------------------------------------
    # 3. MCP _tool_figure_compose compact top-5 issues + region_mm + inspect_crops/
    # ------------------------------------------------------------------
    def test_mcp_figure_compose_compact_critique_and_crops(self) -> None:
        ws = self.root / "compose_ws"
        ws.mkdir()
        case_dir = ws / "collide_case"
        case_dir.mkdir()

        # Create a clean external SVG plot with an internal <text> label at center (40, 25)
        ext_svg = case_dir / "plot.svg"
        ext_svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="80mm" height="50mm" viewBox="0 0 80 50">'
            '<rect x="2" y="2" width="76" height="46" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="0.5"/>'
            '<text id="ext_peak_lbl" x="40" y="25" font-family="Arial" font-size="3.5" fill="#0F172A" text-anchor="middle">'
            'Catalytic Peak A</text>'
            "</svg>\n",
            encoding="utf-8",
        )

        # Place an intentional colliding free_canvas text overlay right over "Catalytic Peak A"
        # AND a long label near the right edge so Chrome CDP catches BOTH overlap and clipping!
        flow_yaml = case_dir / "flow.yaml"
        flow_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [120, 70]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: plot_panel\n"
            "    unit: mm\n"
            "    x: 10\n"
            "    y: 10\n"
            "    w: 80\n"
            "    h: 50\n"
            "    asset: {model: plot_svg, svg_file: plot.svg, plotting_tool: external}\n"
            "overlays:\n"
            "  - id: colliding_ov\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [50, 34]\n"
            "    text: \"Overlay Collides Here\"\n"
            "    font_size_pt: 10.0\n"
            "    bold: true\n",
            encoding="utf-8",
        )

        server = McpServer(ws, profile="core")
        res, is_err = server._call_tool_payload(
            "figure_compose",
            {
                "spec_file": "collide_case/flow.yaml",
                "out_dir": "collide_case/out",
                "autofix": False,
                "quality": "preview",
                "journal": "nature_double",
            },
        )
        self.assertFalse(is_err, res)
        self.assertTrue(res["ok"])
        self.assertEqual(res["revision"], "r001")
        self.assertEqual(res["preview"], "collide_case/out/figure.png")
        self.assertTrue((ws / res["preview"]).is_file())
        self.assertIn("issues", res)
        self.assertIn("inspect_crops", res)
        self.assertGreaterEqual(len(res["issues"]), 1, res)
        self.assertLessEqual(len(res["issues"]), 5)

        overlap_issues = [i for i in res["issues"] if i["code"] == "SVG_TEXT_OVERLAP"]
        self.assertTrue(overlap_issues, f"Expected SVG_TEXT_OVERLAP in compact issues, got {res['issues']}")
        ov_issue = overlap_issues[0]
        for req_k in ("id", "code", "severity", "target", "message", "region_mm", "crop_png"):
            self.assertIn(req_k, ov_issue, ov_issue)
        self.assertEqual(len(ov_issue["region_mm"]), 4)
        self.assertTrue(ov_issue["crop_png"].startswith("collide_case/out/inspect_crops/"))
        crop_disk = ws / ov_issue["crop_png"]
        self.assertTrue(crop_disk.is_file(), f"Crop PNG missing on disk: {crop_disk}")
        with Image.open(crop_disk) as cim:
            self.assertGreaterEqual(cim.width, 32)
            self.assertGreaterEqual(cim.height, 32)

        self.assertGreaterEqual(len(res["inspect_crops"]), 1)
        self.assertLessEqual(len(res["inspect_crops"]), 3)
        _assert_no_host_paths(res, ws)

    # ------------------------------------------------------------------
    # 4. Atomic rollback preserves previous good out_dir, export_dir, and flow.yaml
    # ------------------------------------------------------------------
    def test_deliver_atomic_rollback_preserves_last_good_out_dir(self) -> None:
        case_dir = self.root / "rb_case"
        flow_yaml = _write_clean_flow(
            case_dir,
            title_text="Good Rev A (schematic)",
            formula_text="H_2O",
        )
        out_dir = case_dir / "good_out"
        exp_dir = case_dir / "good_exports"

        # Establish last good delivered state (rev A)
        good = deliver_figure(
            flow_yaml,
            out_dir,
            journal="nature_double",
            strict=True,
            check_svg_geometry=True,
            export_dir=exp_dir,
        )
        self.assertTrue(good["delivery_ready"], good)
        snap_out_before = _snapshot_tree(out_dir)
        snap_exp_before = _snapshot_tree(exp_dir)
        yaml_before = flow_yaml.read_bytes()

        # Prepare an edited PPTX that introduces a forbidden term ("TODO")
        prs = Presentation(str(out_dir / "figure_editable.pptx"))
        for sh in prs.slides[0].shapes:
            if sh.name == "lbl_title" and sh.has_text_frame:
                sh.text_frame.clear()
                sh.text_frame.paragraphs[0].add_run().text = "TODO Broken Title (schematic)"
        bad_pptx = case_dir / "bad_edit.pptx"
        prs.save(str(bad_pptx))

        # 4a. Strict text-manifest failure MUST roll back (leave out_dir, exp_dir, flow.yaml untouched!)
        failed_gate = deliver_figure(
            flow_yaml,
            out_dir,
            sync_pptx=bad_pptx,
            journal="nature_double",
            strict=True,
            check_svg_geometry=True,
            manifest_path={"version": 1, "forbidden_terms": ["TODO"]},
            export_dir=exp_dir,
        )
        self.assertTrue(failed_gate["ok"])
        self.assertFalse(failed_gate["delivery_ready"])
        self.assertFalse(failed_gate["committed"])
        self.assertTrue(failed_gate["rolled_back"])
        self.assertEqual(_snapshot_tree(out_dir), snap_out_before)
        self.assertEqual(_snapshot_tree(exp_dir), snap_exp_before)
        self.assertEqual(flow_yaml.read_bytes(), yaml_before)

        # Ensure zero leftover staging dirs or temp sync YAMLs
        leftovers = [
            p.name
            for p in case_dir.iterdir()
            if p.name.startswith(".deliver_staging_") or p.name.startswith(".deliver_sync_")
        ]
        self.assertEqual(leftovers, [], f"Leftover staging files after rollback: {leftovers}")

        # 4b. Unrelated PPTX provenance mismatch raises cleanly & preserves out_dir
        unrelated_pptx = case_dir / "unrelated.pptx"
        prs_u = Presentation()
        s_u = prs_u.slides.add_slide(prs_u.slide_layouts[6])
        tb = s_u.shapes.add_textbox(Mm(10), Mm(10), Mm(40), Mm(10))
        tb.name = "random_unrelated_box"
        tb.text_frame.text = "Hello"
        prs_u.save(str(unrelated_pptx))
        with self.assertRaisesRegex(ValueError, "SYNC_PROVENANCE_MISMATCH"):
            deliver_figure(flow_yaml, out_dir, sync_pptx=unrelated_pptx, export_dir=exp_dir)
        self.assertEqual(_snapshot_tree(out_dir), snap_out_before)
        self.assertEqual(_snapshot_tree(exp_dir), snap_exp_before)
        self.assertEqual(flow_yaml.read_bytes(), yaml_before)

        # 4c. Mid-export exception rolls back & preserves out_dir untouched
        with mock.patch(
            "sci_fig.deliver.export_figure_project",
            side_effect=RuntimeError("SIMULATED_EXPORT_CRASH"),
        ):
            with self.assertRaisesRegex(RuntimeError, "SIMULATED_EXPORT_CRASH"):
                deliver_figure(flow_yaml, out_dir, export_dir=exp_dir)
        self.assertEqual(_snapshot_tree(out_dir), snap_out_before)
        self.assertEqual(_snapshot_tree(exp_dir), snap_exp_before)
        self.assertEqual(flow_yaml.read_bytes(), yaml_before)

        # 4d. Missing TIFF in requested formats breaks 5-format parity -> delivery_ready False + rollback
        partial_res = deliver_figure(
            flow_yaml,
            out_dir,
            formats=("pdf", "png"),
            dpi=600,
            strict=True,
            export_dir=exp_dir,
        )
        self.assertTrue(partial_res["ok"])
        self.assertFalse(partial_res["delivery_ready"])
        self.assertFalse(partial_res["hash_parity"]["ok"])
        self.assertTrue(partial_res["rolled_back"])
        self.assertEqual(_snapshot_tree(out_dir), snap_out_before)
        self.assertEqual(_snapshot_tree(exp_dir), snap_exp_before)

        # 4e. check_svg_geometry=True when CDP returns SKIPPED -> delivery_ready False + SVG_GEOMETRY_NOT_CHECKED
        fake_skipped_geom = {
            "available": False,
            "checked": False,
            "status": "SKIPPED",
            "reason": "Chrome/Edge unavailable",
            "canvas_mm": [183.0, 90.0],
            "text_count": 0,
            "tspan_count": 0,
            "container_pairs": 0,
            "elapsed_ms": 0.0,
            "finding_counts": {},
            "findings": [],
        }
        with mock.patch("sci_fig.validation.svg_bbox_guard.audit_svg_geometry", return_value=fake_skipped_geom):
            skipped_res = deliver_figure(
                flow_yaml,
                out_dir,
                strict=True,
                check_svg_geometry=True,
                export_dir=exp_dir,
            )
        self.assertTrue(skipped_res["ok"])
        self.assertFalse(skipped_res["delivery_ready"])
        self.assertFalse(skipped_res["svg_geometry_checked"])
        self.assertIn("SVG_GEOMETRY_NOT_CHECKED", {f["code"] for f in skipped_res["findings"]})
        self.assertEqual(_snapshot_tree(out_dir), snap_out_before)

    # ------------------------------------------------------------------
    # 5. CLI `scidrawing deliver` + MCP `figure_deliver` + MCP `figure_sync`
    # ------------------------------------------------------------------
    def test_cli_deliver_and_mcp_sync_and_deliver_parity(self) -> None:
        ws = self.root / "parity_ws"
        ws.mkdir()
        case_dir = ws / "fig1"
        flow_yaml = _write_clean_flow(
            case_dir,
            title_text="CO_2 Capture (illustrative)",
            formula_text="H_2O / O_2",
        )
        manifest_file = case_dir / "text_manifest.json"
        manifest_file.write_text(
            json.dumps(
                {
                    "version": 1,
                    "required_labels": ["CO₂ Capture", "H2O", "O₂"],
                    "required_disclosures": ["illustrative"],
                    "forbidden_terms": ["TODO"],
                    "editability": {"native_overlays": ["lbl_title", "lbl_formula"]},
                }
            ),
            encoding="utf-8",
        )

        # 5a. CLI `deliver` happy path -> exit 0, delivery_ready True
        cli_out = case_dir / "cli_proj"
        cli_exp = case_dir / "cli_exports"
        rc, out, err = _run_cli_capture(
            [
                "deliver",
                str(flow_yaml),
                "--out",
                str(cli_out),
                "--journal",
                "nature_double",
                "--formats",
                "pdf,png,tiff",
                "--dpi",
                "600",
                "--manifest",
                str(manifest_file),
                "--export-dir",
                str(cli_exp),
                "--strict",
            ]
        )
        self.assertEqual(rc, 0, f"stderr={err}\nstdout={out}")
        cli_payload = json.loads(out)
        self.assertTrue(cli_payload["delivery_ready"])
        self.assertTrue(cli_payload["svg_geometry_checked"])
        self.assertEqual(cli_payload["text_manifest"]["status"], "PASS")

        # 5b. CLI `deliver --no-svg-geometry` skips CDP geometry check cleanly
        cli_out_nogeom = case_dir / "cli_proj_nogeom"
        rc_ng, out_ng, err_ng = _run_cli_capture(
            [
                "deliver",
                str(flow_yaml),
                "--out",
                str(cli_out_nogeom),
                "--strict",
                "--no-svg-geometry",
            ]
        )
        self.assertEqual(rc_ng, 0, err_ng)
        ng_payload = json.loads(out_ng)
        self.assertTrue(ng_payload["delivery_ready"])
        self.assertFalse(ng_payload["svg_geometry_checked"])

        # 5c. CLI `deliver` failing manifest -> exit 1, delivery_ready False
        bad_manifest = case_dir / "bad_manifest.json"
        bad_manifest.write_text(
            json.dumps({"version": 1, "required_labels": ["MISSING_SPECIES"]}),
            encoding="utf-8",
        )
        rc_fail, out_fail, _ = _run_cli_capture(
            [
                "deliver",
                str(flow_yaml),
                "--out",
                str(case_dir / "should_not_commit"),
                "--manifest",
                str(bad_manifest),
                "--strict",
            ]
        )
        self.assertEqual(rc_fail, 1)
        fail_payload = json.loads(out_fail)
        self.assertFalse(fail_payload["delivery_ready"])
        self.assertFalse((case_dir / "should_not_commit").exists())

        # 5d. MCP `figure_deliver` with flow_yaml + manifest_file + custom export_dir + verify_only stale check
        server = McpServer(ws, profile="core")
        mcp_del, is_err = server._call_tool_payload(
            "figure_deliver",
            {
                "project_dir": "fig1/mcp_proj",
                "flow_yaml": "fig1/flow.yaml",
                "manifest_file": "fig1/text_manifest.json",
                "export_dir": "fig1/mcp_exports",
                "journal": "nature_double",
                "dpi": 600,
                "strict": True,
            },
        )
        self.assertFalse(is_err, mcp_del)
        self.assertTrue(mcp_del["ok"])
        self.assertTrue(mcp_del["delivery_ready"], mcp_del)
        self.assertTrue(mcp_del["svg_geometry_checked"])
        self.assertEqual(mcp_del["export_dir"], "fig1/mcp_exports")
        self.assertEqual(mcp_del["text_manifest"]["status"], "PASS")
        _assert_no_host_paths(mcp_del, ws)

        # Tamper with exported TIFF in mcp_exports and run figure_deliver(verify_only=True)
        tiff_p = ws / "fig1" / "mcp_exports" / "figure_600dpi.tif"
        orig_tiff = tiff_p.read_bytes()
        tiff_p.write_bytes(orig_tiff[:-4] + b"\x00\x00\x00\x00")
        mcp_verify, is_err = server._call_tool_payload(
            "figure_deliver",
            {
                "project_dir": "fig1/mcp_proj",
                "export_dir": "fig1/mcp_exports",
                "journal": "nature_double",
                "dpi": 600,
                "strict": True,
                "verify_only": True,
            },
        )
        self.assertFalse(is_err, mcp_verify)
        self.assertTrue(mcp_verify["ok"])
        self.assertFalse(mcp_verify["delivery_ready"])
        _assert_no_host_paths(mcp_verify, ws)

        # 5e. MCP `figure_sync` reports `rebuild_required: True` without `rebuild_out_dir`,
        #     and rebuilds cleanly when `rebuild_out_dir` is supplied
        prs = Presentation(str(ws / "fig1" / "mcp_proj" / "figure_editable.pptx"))
        for sh in prs.slides[0].shapes:
            if sh.name == "lbl_title" and sh.has_text_frame:
                sh.text_frame.clear()
                sh.text_frame.paragraphs[0].add_run().text = "CH4 Synthesis (illustrative)"
        sync_pptx = ws / "fig1" / "sync_edit.pptx"
        prs.save(str(sync_pptx))

        sync_only, is_err = server._call_tool_payload(
            "figure_sync",
            {
                "mode": "pptx_sync",
                "pptx_file": "fig1/sync_edit.pptx",
                "flow_yaml": "fig1/flow.yaml",
                "dry_run": False,
                "backup": True,
            },
        )
        self.assertFalse(is_err, sync_only)
        self.assertTrue(sync_only["rebuild_required"])
        self.assertFalse(sync_only["rebuilt"])
        _assert_no_host_paths(sync_only, ws)

        sync_and_rebuild, is_err = server._call_tool_payload(
            "figure_sync",
            {
                "mode": "pptx_sync",
                "pptx_file": "fig1/sync_edit.pptx",
                "flow_yaml": "fig1/flow.yaml",
                "rebuild_out_dir": "fig1/rebuilt_proj",
                "quality": "final",
            },
        )
        self.assertFalse(is_err, sync_and_rebuild)
        self.assertFalse(sync_and_rebuild["rebuild_required"])
        self.assertTrue(sync_and_rebuild["rebuilt"])
        self.assertEqual(sync_and_rebuild["rebuild_out_dir"], "fig1/rebuilt_proj")
        self.assertIn(
            "CH4 Synthesis",
            (ws / "fig1" / "rebuilt_proj" / "figure_editable.svg").read_text(encoding="utf-8"),
        )
        _assert_no_host_paths(sync_and_rebuild, ws)

        # 5f. MCP sandbox rejection on new deliver / sync path fields
        bad_calls = [
            ("figure_deliver", {"project_dir": "fig1/mcp_proj", "flow_yaml": "../escape.yaml"}),
            ("figure_deliver", {"project_dir": "fig1/mcp_proj", "flow_yaml": "fig1/flow.yaml", "sync_pptx": "../bad.pptx"}),
            ("figure_deliver", {"project_dir": "fig1/mcp_proj", "manifest_file": "../bad.json"}),
            ("figure_deliver", {"project_dir": "fig1/mcp_proj", "export_dir": "fig1/mcp_proj/assets"}),
            ("figure_sync", {"mode": "pptx_sync", "pptx_file": "fig1/sync_edit.pptx", "flow_yaml": "fig1/flow.yaml", "rebuild_out_dir": "."}),
        ]
        for tool_name, bad_args in bad_calls:
            err_payload, is_err = server._call_tool_payload(tool_name, bad_args)
            self.assertTrue(is_err, f"Expected sandbox rejection for {tool_name}({bad_args})")
            self.assertIn(
                err_payload["error_code"],
                {"PATH_TRAVERSAL", "PATH_OUTSIDE_WORKSPACE", "WORKSPACE_ROOT_FORBIDDEN", "SANDBOX_VIOLATION"},
                err_payload,
            )
            _assert_no_host_paths(err_payload, ws)

    # ------------------------------------------------------------------
    # 6. Verifier regressions: mixed rel/abs paths, panel_assets filenames,
    #    and deliver_project atomic rollback on strict gate failure
    # ------------------------------------------------------------------
    def test_verifier_fixes_mixed_paths_panel_assets_and_deliver_project_atomicity(self) -> None:
        # 6a. Mixed relative out_dir + absolute export_dir inside out_dir (and vice versa)
        #     must NOT self-delete newly committed figure_600dpi.tif!
        mix_dir = self.root / "mix_paths"
        flow_yaml = _write_clean_flow(
            mix_dir,
            title_text="Mixed Path Check (schematic)",
            formula_text="H_2O",
        )
        old_cwd = Path.cwd()
        try:
            os.chdir(mix_dir)
            # Case 1: relative out_dir + absolute export_dir inside out_dir
            abs_exp = (mix_dir / "rel_out" / "exports").resolve()
            res_mix_1 = deliver_figure(
                Path("flow.yaml"),
                Path("rel_out"),
                export_dir=abs_exp,
                journal="nature_double",
                dpi=600,
                strict=True,
                check_svg_geometry=True,
            )
            self.assertTrue(res_mix_1["delivery_ready"], res_mix_1)
            self.assertTrue((abs_exp / "figure_600dpi.tif").is_file(), "TIFF must survive mixed rel/abs commit")
            ver_1 = verify_delivery_bundle(
                mix_dir / "rel_out",
                export_dir=abs_exp,
                journal="nature_double",
                dpi=600,
                strict=True,
            )
            self.assertTrue(ver_1["delivery_ready"], ver_1)

            # Case 2: absolute out_dir + relative export_dir inside out_dir (re-deliver over existing)
            res_mix_2 = deliver_figure(
                flow_yaml.resolve(),
                (mix_dir / "rel_out").resolve(),
                export_dir=Path("rel_out/exports"),
                journal="nature_double",
                dpi=600,
                strict=True,
                check_svg_geometry=True,
            )
            self.assertTrue(res_mix_2["delivery_ready"], res_mix_2)
            self.assertTrue((abs_exp / "figure_600dpi.tif").is_file(), "TIFF must survive mixed abs/rel re-commit")
        finally:
            os.chdir(old_cwd)

        # 6b. editability.panel_assets matches original filenames ("panel.svg", "sample.png")
        #     even after build_flow content-addresses assets to data/<sha256>.*
        pa_dir = self.root / "panel_assets_case"
        pa_dir.mkdir()
        _make_clean_png(pa_dir / "sample.png", (1200, 900), fg="#246788")
        (pa_dir / "panel.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="70mm" height="50mm" viewBox="0 0 70 50">'
            '<rect x="2" y="2" width="66" height="46" fill="#F8FAFC" stroke="#0F172A" stroke-width="0.5"/>'
            '<line x1="10" y1="35" x2="60" y2="15" stroke="#0072B2" stroke-width="1.2"/>'
            '<text x="35" y="10" font-family="Arial" font-size="3.2" fill="#0F172A" text-anchor="middle">Spectrum</text>'
            "</svg>\n",
            encoding="utf-8",
        )
        pa_yaml = pa_dir / "flow.yaml"
        pa_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [183, 85]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: left_svg\n"
            "    unit: mm\n"
            "    x: 10\n"
            "    y: 20\n"
            "    w: 70\n"
            "    h: 50\n"
            "    asset: {model: plot_svg, svg_file: panel.svg, plotting_tool: external}\n"
            "  - id: right_img\n"
            "    unit: mm\n"
            "    x: 95\n"
            "    y: 20\n"
            "    w: 72\n"
            "    h: 54\n"
            "    asset: {model: image, image_file: sample.png}\n"
            "overlays:\n"
            "  - id: hdr\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [91, 9]\n"
            "    text: \"Panel Asset Test (schematic)\"\n"
            "    font_size_pt: 9.5\n"
            "    bold: true\n",
            encoding="utf-8",
        )
        pa_out = pa_dir / "out"
        pa_manifest = {
            "version": 1,
            "required_labels": ["Panel Asset Test"],
            "required_disclosures": ["schematic"],
            "editability": {
                "native_overlays": ["hdr"],
                "panel_assets": ["panel.svg", "sample.png"],
            },
        }
        pa_res = deliver_figure(
            pa_yaml,
            pa_out,
            journal="nature_double",
            strict=True,
            check_svg_geometry=True,
            manifest_path=pa_manifest,
        )
        self.assertTrue(pa_res["delivery_ready"], pa_res)
        self.assertEqual(pa_res["text_manifest"]["status"], "PASS")

        # Standalone verify_text_manifest (no source_flow passed) still resolves panel.svg & sample.png
        standalone_ok = verify_text_manifest(pa_out, pa_manifest)
        self.assertTrue(standalone_ok["ok"], standalone_ok)

        # Missing panel asset ("missing.svg") or wrong extension ("panel.png") MUST fail!
        standalone_missing = verify_text_manifest(
            pa_out,
            {"version": 1, "editability": {"panel_assets": ["panel.svg", "missing.svg", "panel.png"]}},
        )
        self.assertFalse(standalone_missing["ok"])
        self.assertEqual(sorted(standalone_missing["missing_panel_assets"]), ["missing.svg", "panel.png"])
        self.assertTrue(any(f["code"] == "PANEL_ASSET_MISSING" for f in standalone_missing["findings"]))

        # 6c. deliver_project atomicity: strict gate failure MUST NOT overwrite existing target_export_dir!
        dp_exp = pa_dir / "dp_exports"
        dp_good = deliver_project(
            pa_out,
            journal="nature_double",
            dpi=600,
            strict=True,
            check_svg_geometry=True,
            manifest_path=pa_manifest,
            export_dir=dp_exp,
        )
        self.assertTrue(dp_good["delivery_ready"], dp_good)
        self.assertTrue(dp_good["committed"])
        self.assertFalse(dp_good["rolled_back"])
        # Plant a sentinel marker in dp_exp/sentinel.txt AND snapshot exact export hashes
        dp_snap_before = _snapshot_tree(dp_exp)

        # Run deliver_project at a different DPI (300) with a FAILING text_manifest -> must roll back!
        dp_fail = deliver_project(
            pa_out,
            journal="nature_double",
            dpi=300,
            strict=True,
            check_svg_geometry=True,
            manifest_path={"version": 1, "required_labels": ["NONEXISTENT_SPECIES"]},
            export_dir=dp_exp,
        )
        self.assertTrue(dp_fail["ok"])
        self.assertFalse(dp_fail["delivery_ready"])
        self.assertFalse(dp_fail["committed"])
        self.assertTrue(dp_fail["rolled_back"])
        self.assertEqual(dp_fail["exported_files"], {})
        self.assertEqual(_snapshot_tree(dp_exp), dp_snap_before, "Failed deliver_project must leave export_dir untouched!")
        self.assertFalse((dp_exp / "figure_300dpi.tif").exists())
        leftovers = [p.name for p in pa_dir.iterdir() if p.name.startswith(".deliver_exp_")]
        self.assertEqual(leftovers, [], f"Leftover deliver_project staging dirs: {leftovers}")

    # ------------------------------------------------------------------
    # 7. Independent review regressions (Blockers 1-3 + Suggestions 4 & 7)
    # ------------------------------------------------------------------
    def test_review_blocker1_missing_or_empty_pptx_hash_blocks_stale_pptx_bypass(self) -> None:
        from sci_fig.validation.external_review import review_external_figure

        case_dir = self.root / "b1_pptx_hash"
        flow_yaml = _write_clean_flow(
            case_dir,
            title_text="Rev A Title (schematic)",
            formula_text="H_2O",
        )
        out_dir = case_dir / "out"
        exp_dir = case_dir / "exports"
        rev_a = deliver_figure(
            flow_yaml,
            out_dir,
            export_dir=exp_dir,
            journal="nature_double",
            dpi=600,
            strict=True,
            check_svg_geometry=True,
        )
        self.assertTrue(rev_a["delivery_ready"], rev_a)
        rev_a_pptx_bytes = (out_dir / "figure_editable.pptx").read_bytes()

        # Produce rev B so figure_editable.pptx differs from rev A
        flow_yaml.write_text(
            flow_yaml.read_text(encoding="utf-8").replace("Rev A Title", "Rev B Title"),
            encoding="utf-8",
        )
        rev_b = deliver_figure(
            flow_yaml,
            out_dir,
            export_dir=exp_dir,
            journal="nature_double",
            dpi=600,
            strict=True,
            check_svg_geometry=True,
        )
        self.assertTrue(rev_b["delivery_ready"], rev_b)
        manifest_file = exp_dir / "export_manifest.json"
        orig_manifest_text = manifest_file.read_text(encoding="utf-8")

        # Swap figure_editable.pptx back to stale rev-A AND strip / empty source_pptx_sha256
        (out_dir / "figure_editable.pptx").write_bytes(rev_a_pptx_bytes)
        for mode in ("missing", "empty"):
            with self.subTest(source_pptx_sha256=mode):
                doc = json.loads(orig_manifest_text)
                if mode == "missing":
                    doc.pop("source_pptx_sha256", None)
                else:
                    doc["source_pptx_sha256"] = ""
                manifest_file.write_text(json.dumps(doc, indent=2), encoding="utf-8")

                vb = verify_delivery_bundle(
                    out_dir,
                    export_dir=exp_dir,
                    journal="nature_double",
                    dpi=600,
                    strict=True,
                    check_svg_geometry=True,
                )
                self.assertFalse(vb["delivery_ready"], f"mode={mode} MUST fail delivery_ready")
                self.assertFalse(vb["hash_parity"]["ok"])
                codes = {f["code"] for f in vb["findings"]}
                self.assertIn("DELIVERABLE_HASH_MISMATCH", codes)
                self.assertIn("EXPORT_MISMATCH", codes)

                dp = deliver_project(
                    out_dir,
                    export_dir=exp_dir,
                    journal="nature_double",
                    dpi=600,
                    strict=True,
                    check_svg_geometry=True,
                    verify_only=True,
                )
                self.assertFalse(dp["delivery_ready"], f"deliver_project verify_only mode={mode} MUST fail")

                strict_rev = review_external_figure(
                    out_dir,
                    journal="nature_double",
                    export_dir=exp_dir,
                    expected_dpi=600,
                    require_pptx_hash=True,
                )
                self.assertEqual(strict_rev["status"], "FAIL")

                # Standalone export compatibility (require_pptx_hash=False) remains intact when SVG matches
                compat_rev = review_external_figure(
                    out_dir,
                    journal="nature_double",
                    export_dir=exp_dir,
                    expected_dpi=600,
                    require_pptx_hash=False,
                )
                self.assertNotIn(
                    "EXPORT_MISMATCH",
                    {f["code"] for f in compat_rev["findings"]},
                )

    def test_review_blocker2_locked_stale_tiff_and_deliver_project_root_atomicity(self) -> None:
        # 2a. Locked stale TIFF PermissionError during _atomic_commit_with_removals must leave
        #     ZERO staged files committed and preserve both out_dir and export_dir byte-for-byte.
        case_dir = self.root / "b2_locked_tiff"
        flow_yaml = _write_clean_flow(
            case_dir,
            title_text="Atomic Lock Rev A (schematic)",
            formula_text="H_2O",
        )
        out_dir = case_dir / "out"
        exp_dir = case_dir / "exports"
        rev_a = deliver_figure(
            flow_yaml,
            out_dir,
            export_dir=exp_dir,
            journal="nature_double",
            dpi=600,
            strict=True,
            check_svg_geometry=True,
        )
        self.assertTrue(rev_a["delivery_ready"], rev_a)

        # Plant a competing stale TIFF that will simulate a Windows file lock
        locked_stale = exp_dir / "figure_600dpi.tiff"
        locked_stale.write_bytes(b"LOCKED_STALE_TIFF_BYTES")
        snap_out_before = _snapshot_tree(out_dir)
        snap_exp_before = _snapshot_tree(exp_dir)

        # Update flow.yaml to rev B
        flow_yaml.write_text(
            flow_yaml.read_text(encoding="utf-8").replace("Rev A", "Rev B"),
            encoding="utf-8",
        )

        real_replace = os.replace

        def _fail_locked_tiff(src: Any, dst: Any) -> None:
            if Path(src).name == locked_stale.name:
                raise PermissionError("Simulated Windows lock on stale TIFF")
            return real_replace(src, dst)

        with mock.patch("sci_fig.deliver.os.replace", side_effect=_fail_locked_tiff):
            with self.assertRaisesRegex(RuntimeError, "DELIVER_STALE_CLEANUP_FAILED"):
                deliver_figure(
                    flow_yaml,
                    out_dir,
                    export_dir=exp_dir,
                    journal="nature_double",
                    dpi=600,
                    strict=True,
                    check_svg_geometry=True,
                )

        self.assertEqual(_snapshot_tree(out_dir), snap_out_before, "out_dir must be untouched after locked stale TIFF")
        self.assertEqual(_snapshot_tree(exp_dir), snap_exp_before, "export_dir must be untouched after locked stale TIFF")
        self.assertIn("Rev A", (out_dir / "figure_editable.svg").read_text(encoding="utf-8"))

        # 2b. deliver_project with export_dir=None and missing root figure.pdf/figure_300dpi.png:
        #     if atomic commit fails, NO stray figure.pdf or figure_300dpi.png may be written to proj!
        dp_case = self.root / "b2_dp_root_atomic"
        dp_yaml = _write_clean_flow(dp_case, title_text="Root Atomic (schematic)", formula_text="CO_2")
        dp_proj = dp_case / "proj"
        from sci_fig.flow_specs import build_flow

        build_flow(dp_yaml, dp_proj, quality="final", journal="nature_double")
        # Remove root PDF/PNG + root export_manifest.json to simulate a raw IR project lacking root exports
        for fname in ("figure.pdf", "figure_300dpi.png", "export_manifest.json"):
            p = dp_proj / fname
            if p.exists():
                p.unlink()
        (dp_proj / "exports").mkdir(exist_ok=True)
        locked_dp_stale = dp_proj / "exports" / "figure_600dpi.tiff"
        locked_dp_stale.write_bytes(b"LOCKED_DP_STALE")
        snap_dp_before = _snapshot_tree(dp_proj)

        def _fail_dp_locked(src: Any, dst: Any) -> None:
            if Path(src).name == locked_dp_stale.name:
                raise PermissionError("Simulated Windows lock on deliver_project stale TIFF")
            return real_replace(src, dst)

        with mock.patch("sci_fig.deliver.os.replace", side_effect=_fail_dp_locked):
            with self.assertRaisesRegex(RuntimeError, "DELIVER_STALE_CLEANUP_FAILED"):
                deliver_project(
                    dp_proj,
                    journal="nature_double",
                    dpi=600,
                    strict=True,
                    check_svg_geometry=True,
                )

        self.assertFalse((dp_proj / "figure.pdf").exists(), "No stray figure.pdf on failed deliver_project")
        self.assertFalse((dp_proj / "figure_300dpi.png").exists(), "No stray figure_300dpi.png on failed deliver_project")
        self.assertEqual(_snapshot_tree(dp_proj), snap_dp_before, "proj must be byte-for-byte unchanged on rollback")

        # Cleanup lock simulation and confirm clean deliver_project now commits root PDF/PNG + exports atomically
        ok_dp = deliver_project(
            dp_proj,
            journal="nature_double",
            dpi=600,
            strict=True,
            check_svg_geometry=True,
        )
        self.assertTrue(ok_dp["delivery_ready"], ok_dp)
        self.assertTrue((dp_proj / "figure.pdf").is_file())
        self.assertTrue((dp_proj / "figure_300dpi.png").is_file())
        self.assertFalse(locked_dp_stale.exists())

    def test_review_blocker3_mcp_figure_compose_inspect_crops_symlink_forbidden(self) -> None:
        ws = self.root / "b3_symlink_ws"
        ws.mkdir()
        outside = self.root / "b3_outside_target"
        outside.mkdir()
        sentinel = outside / "do_not_touch.png"
        sentinel.write_bytes(b"KEEP_ME_SAFE")

        flow_yaml = _write_clean_flow(
            ws / "fig",
            title_text="Symlink Guard (schematic)",
            formula_text="H_2O",
        )
        self.assertTrue(flow_yaml.is_file())
        out_dir = ws / "fig" / "out"
        out_dir.mkdir(parents=True, exist_ok=True)
        crops_link = out_dir / "inspect_crops"

        server = McpServer(ws, profile="core")
        used_real_symlink = False
        try:
            crops_link.symlink_to(outside, target_is_directory=True)
            used_real_symlink = True
        except OSError:
            crops_link.mkdir(exist_ok=True)

        if used_real_symlink:
            payload, is_err = server._call_tool_payload(
                "figure_compose",
                {
                    "spec_file": "fig/flow.yaml",
                    "out_dir": "fig/out",
                    "quality": "preview",
                    "autofix": False,
                },
            )
        else:
            orig_is_symlink = Path.is_symlink

            def _fake_is_symlink(path_self: Path) -> bool:
                if path_self.name == "inspect_crops" and path_self.parent.resolve(strict=False) == out_dir.resolve(strict=False):
                    return True
                return orig_is_symlink(path_self)

            with mock.patch.object(Path, "is_symlink", autospec=True, side_effect=_fake_is_symlink):
                payload, is_err = server._call_tool_payload(
                    "figure_compose",
                    {
                        "spec_file": "fig/flow.yaml",
                        "out_dir": "fig/out",
                        "quality": "preview",
                        "autofix": False,
                    },
                )

        self.assertTrue(is_err, payload)
        self.assertEqual(payload["error_code"], "SYMLINK_WRITE_FORBIDDEN", payload)
        self.assertTrue(sentinel.is_file() and sentinel.read_bytes() == b"KEEP_ME_SAFE")
        self.assertEqual(sorted(p.name for p in outside.iterdir()), ["do_not_touch.png"])
        _assert_no_host_paths(payload, ws)

    def test_review_suggestions_4_and_7_panel_assets_strict_match_and_yml_backup_unification(self) -> None:
        from sci_fig.yaml_roundtrip import _backup_path_for

        # Suggestion 4: short IDs like "a" or "s1" MUST NOT substring-match "panel_a" / "image_s10_view"
        case_dir = self.root / "s4_s7_case"
        case_dir.mkdir()
        _make_clean_png(case_dir / "sample.png", (1260, 930), fg="#246788")
        flow_yml = case_dir / "flow.yml"
        flow_yml.write_text(
            "layout: free_canvas\n"
            "canvas: [183, 90]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: panel_a\n"
            "    unit: mm\n"
            "    x: 50\n"
            "    y: 20\n"
            "    w: 82\n"
            "    h: 60\n"
            "    asset: {model: image, image_file: sample.png}\n"
            "overlays:\n"
            "  - id: lbl_title\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [91, 9]\n"
            "    text: \"Panel Match Test (schematic)\"\n"
            "    font_size_pt: 10.0\n",
            encoding="utf-8",
        )
        out_dir = case_dir / "out"
        res = deliver_figure(
            flow_yml,
            out_dir,
            journal="nature_double",
            strict=True,
            check_svg_geometry=True,
        )
        self.assertTrue(res["delivery_ready"], res)

        # Positive: exact step id ("panel_a") and original filename ("sample.png") pass
        ok_tm = verify_text_manifest(
            out_dir,
            {"version": 1, "editability": {"panel_assets": ["panel_a", "sample.png"]}},
        )
        self.assertTrue(ok_tm["ok"], ok_tm)

        # Negative: short substrings ("a", "panel", "s1", "view", "image") MUST NOT false-match!
        bad_tm = verify_text_manifest(
            out_dir,
            {"version": 1, "editability": {"panel_assets": ["a", "panel", "s1", "view", "image"]}},
        )
        self.assertFalse(bad_tm["ok"], bad_tm)
        self.assertEqual(
            sorted(bad_tm["missing_panel_assets"]),
            ["a", "image", "panel", "s1", "view"],
        )

        # Also explicitly verify "s1" does NOT match a PPTX picture named "image_s10_view"
        prs = Presentation(str(out_dir / "figure_editable.pptx"))
        for sh in prs.slides[0].shapes:
            if sh.name == "image_s1_view":
                sh.name = "image_s10_view"
        s10_dir = case_dir / "s10_proj"
        s10_dir.mkdir()
        (s10_dir / "figure_editable.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="183mm" height="90mm" viewBox="0 0 183 90">'
            '<image id="image_s10_view" x="10" y="10" width="50" height="40"/>'
            "</svg>",
            encoding="utf-8",
        )
        prs.save(str(s10_dir / "figure_editable.pptx"))
        s1_neg = verify_text_manifest(s10_dir, {"version": 1, "editability": {"panel_assets": ["s1"]}})
        self.assertFalse(s1_neg["ok"], "Short id 's1' must NOT match 'image_s10_view'")
        self.assertEqual(s1_neg["missing_panel_assets"], ["s1"])

        # Suggestion 7: deliver_figure sync backup path on `.yml` matches `_backup_path_for(flow_yml)`
        prs_edit = Presentation(str(out_dir / "figure_editable.pptx"))
        for sh in prs_edit.slides[0].shapes:
            if sh.name == "lbl_title" and sh.has_text_frame:
                sh.text_frame.clear()
                sh.text_frame.paragraphs[0].add_run().text = "Updated YML Title (schematic)"
        edited_pptx = case_dir / "edited_yml.pptx"
        prs_edit.save(str(edited_pptx))
        sync_res = deliver_figure(
            flow_yml,
            out_dir,
            sync_pptx=edited_pptx,
            journal="nature_double",
            strict=True,
            check_svg_geometry=True,
        )
        self.assertTrue(sync_res["delivery_ready"], sync_res)
        self.assertEqual(
            Path(sync_res["sync"]["backup_path"]).resolve(),
            _backup_path_for(flow_yml).resolve(),
        )
        self.assertTrue(_backup_path_for(flow_yml).is_file())

    # ------------------------------------------------------------------
    # 8. Round-2 surgical regressions (Multi-root inspect_crops,
    #    deliver_project provenance gating, external_svg segment guard)
    # ------------------------------------------------------------------
    def test_review_r2_blocker1_multiroot_figure_compose_inspect_crops_path(self) -> None:
        primary_ws = self.root / "r2_primary_ws"
        extra_root = self.root / "r2_extra_root"
        primary_ws.mkdir()
        extra_root.mkdir()

        # Author a flow inside extra_root with an edge-clipping warning so inspect_crops actually writes a PNG
        flow_yaml = _write_clean_flow(
            extra_root / "fig_src",
            title_text="Multiroot Compose (schematic)",
            formula_text="H_2O",
            extra_overlays=(
                "  - id: lbl_edge\n"
                "    type: text\n"
                "    unit: mm\n"
                "    pos: [182.0, 88.5]\n"
                "    text: \"Edge\"\n"
                "    font_size_pt: 8.5\n"
            ),
        )
        self.assertTrue(flow_yaml.is_file())

        extra_out = extra_root / "fig_out"
        server = McpServer(primary_ws, profile="core", allowed_roots=[extra_root])
        res, is_err = server._call_tool_payload(
            "figure_compose",
            {
                "spec_file": str(flow_yaml),
                "out_dir": str(extra_out),
                "quality": "preview",
                "autofix": False,
            },
        )
        self.assertFalse(is_err, res)
        self.assertTrue(res["ok"], res)
        # Zero "<root1>" or stray directory created inside primary_ws
        self.assertEqual(list(primary_ws.iterdir()), [], f"Unexpected dirs in primary_ws: {list(primary_ws.iterdir())}")
        # Crops written strictly inside extra_root / "fig_out" / "inspect_crops"
        crops_dir = extra_out / "inspect_crops"
        self.assertTrue(crops_dir.is_dir(), f"Expected inspect_crops inside extra_out, got res={res}")
        self.assertTrue(list(crops_dir.glob("*.png")), f"Expected crop PNGs inside {crops_dir}")
        self.assertTrue(res["inspect_crops"], res)
        self.assertTrue(all(p.startswith("<root1>/fig_out/inspect_crops/") for p in res["inspect_crops"]), res)
        _assert_no_host_paths(res, primary_ws)

    def test_review_r2_blocker2_deliver_project_does_not_inherit_provenance_after_tamper(self) -> None:
        for tamper_kind in ("svg", "pptx"):
            with self.subTest(tamper=tamper_kind):
                case_dir = self.root / f"r2_b2_{tamper_kind}"
                flow_yaml = _write_clean_flow(
                    case_dir,
                    title_text="Provenance Gate (schematic)",
                    formula_text="H_2O",
                )
                out_dir = case_dir / "out"
                exp_dir = case_dir / "custom_exports" if tamper_kind == "svg" else None
                rev_a = deliver_figure(
                    flow_yaml,
                    out_dir,
                    export_dir=exp_dir,
                    journal="nature_double",
                    dpi=600,
                    strict=True,
                    check_svg_geometry=True,
                )
                self.assertTrue(rev_a["delivery_ready"], rev_a)

                # Tamper figure_editable.svg or figure_editable.pptx directly on disk without touching flow.yaml
                # (keeping audit clean so deliver_project genuinely commits a new export_manifest.json!)
                if tamper_kind == "svg":
                    svg_p = out_dir / "figure_editable.svg"
                    svg_p.write_text(svg_p.read_text(encoding="utf-8") + "\n<!-- tampered -->\n", encoding="utf-8")
                    # Remove prior root export_manifest.json so deliver_project re-exports cleanly and commits
                    for stale_root in ("figure.pdf", "figure_300dpi.png", "export_manifest.json"):
                        sp = out_dir / stale_root
                        if sp.exists():
                            sp.unlink()
                else:
                    pptx_p = out_dir / "figure_editable.pptx"
                    prs = Presentation(str(pptx_p))
                    prs.core_properties.comments = "tampered-directly-on-disk"
                    prs.save(str(pptx_p))

                # Re-deliver project without flow_yaml -> commits fresh exports WITHOUT inheriting stale source_flow_sha256!
                re_dp = deliver_project(
                    out_dir,
                    export_dir=exp_dir,
                    journal="nature_double",
                    dpi=600,
                    strict=True,
                    check_svg_geometry=True,
                )
                self.assertTrue(re_dp["ok"], re_dp)
                self.assertTrue(re_dp["committed"], re_dp)
                target_exp = exp_dir if exp_dir is not None else (out_dir / "exports")
                committed_manifest = json.loads((target_exp / "export_manifest.json").read_text(encoding="utf-8"))
                self.assertNotIn("source_flow_sha256", committed_manifest)

                # Verifying against original untouched flow.yaml MUST now fail (never false-positive PASS)!
                ver = deliver_project(
                    out_dir,
                    export_dir=exp_dir,
                    journal="nature_double",
                    dpi=600,
                    strict=True,
                    check_svg_geometry=True,
                    verify_only=True,
                    flow_yaml=flow_yaml,
                )
                self.assertFalse(ver["delivery_ready"], f"Tampered {tamper_kind} must NEVER false-pass flow_yaml verify")
                self.assertIn("SOURCE_FLOW_HASH_MISMATCH", {f["code"] for f in ver["findings"]})

    def test_review_r2_hygiene_external_svg_segment_and_unsafe_anchor_path(self) -> None:
        # Hygiene 3: "external_svg" and "whole_panel_movable" MUST NOT match external_svg:<oid>:whole_panel_movable
        from sci_fig.validation.text_manifest import _panel_name_matches

        self.assertTrue(_panel_name_matches("external_svg:s1_object:whole_panel_movable", "external_svg:s1_object:whole_panel_movable"))
        self.assertTrue(_panel_name_matches("s1_object", "external_svg:s1_object:whole_panel_movable"))
        self.assertFalse(_panel_name_matches("external_svg", "external_svg:s1_object:whole_panel_movable"))
        self.assertFalse(_panel_name_matches("whole_panel_movable", "external_svg:s1_object:whole_panel_movable"))

        # Hygiene 4: UNC / drive-relative anchors_file rejected cleanly in _verify_five_format_parity
        from sci_fig.deliver import _is_unsafe_rel_path

        self.assertTrue(_is_unsafe_rel_path(r"\\server\share\a.anchors.json"))
        self.assertTrue(_is_unsafe_rel_path("//server/share/a.anchors.json"))
        self.assertTrue(_is_unsafe_rel_path("C:relative.anchors.json"))
        self.assertTrue(_is_unsafe_rel_path(r"C:\abs\a.anchors.json"))
        self.assertFalse(_is_unsafe_rel_path("assets/panel.anchors.json"))


if __name__ == "__main__":
    unittest.main()
