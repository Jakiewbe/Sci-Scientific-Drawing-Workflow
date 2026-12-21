"""Phase 18A external SVG evidence, security, and deliverable contracts."""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.ir.validator import restrict_data_file_root, validate_ir_v1
from sci_fig.validation.color_audit import audit_color_semantics
from sci_fig.validation.critique import audit_figure_project


FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "catalysis_nature_v3.figure.json"
PLOT = """
<defs><clipPath id="p0"><rect width="100" height="100"/></clipPath></defs>
<style>.series { fill: none; stroke: rgb(30, 90, 180); stroke-width: 2 }</style>
<path class="series" clip-path="url(#p0)" d="M5 65 L55 30 L90 50"/>
<text x="12" y="83" font-family="Arial" font-size="8">Independent plot</text>
"""


class ExternalSvgTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="sci_fig_18a_")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.file = self.root / "plot.svg"
        self.ir = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.obj = self.ir["geometry_nodes"][1]
        self.obj["generator"] = "external_svg"
        self.ir["visual_direction"]["modality"] = "hybrid_3d"
        self.project = self.root / "figure.project"
        self.write_plot(PLOT)

    def write_plot(self, inner):
        self.write_xml('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">' + inner + "</svg>")

    def write_xml(self, xml):
        self.file.write_text(xml, encoding="utf-8")
        self.obj["params"] = {
            "svg_file": "plot.svg", "svg_sha256": hashlib.sha256(self.file.read_bytes()).hexdigest(),
            "plotting_tool": "matplotlib",
        }

    def build(self):
        compile_figure_v1(self.ir, self.project, base_dir=self.root)

    def audit(self):
        return audit_figure_project(self.project, journal_preset="nature_double", base_dir=self.root)

    def validate_rejected(self, code):
        errors = validate_ir_v1(self.ir, base_dir=self.root)
        self.assertTrue(any(text.startswith(code + " ") for text in errors), errors)

    def data_derived(self, raw=True):
        entity = next(e for e in self.ir["scientific_entities"] if e["id"] == self.obj["entity_id"])
        self.obj["evidence_type"] = entity["evidence_type"] = "data_derived"
        evidence = next(e for e in self.ir["evidence"] if e["id"] == entity["evidence_ref"])
        evidence["tier"] = "data_derived"
        if raw:
            data = self.root / "measurements.csv"
            data.write_text("time_s,signal_mV\n0,10\n1,11\n", encoding="utf-8")
            evidence.update(data_file=data.name, sha256=hashlib.sha256(data.read_bytes()).hexdigest())
        return evidence

    def test_schematic_deliverables_and_transparency(self):
        self.build()
        audit = self.audit()
        self.assertEqual(audit["overall_status"], "PASS", audit["issues"])
        svg = ET.parse(self.project / "figure_editable.svg")
        group = next(el for el in svg.iter() if el.get("data-external-svg") == "true")
        self.assertEqual(group.get("data-text-mode"), "native_text")
        self.assertEqual(group.get("data-editability-svg"), "vector_inline")
        scope = {el.get("id") for el in group.iter()}
        for el in group.iter():
            if el.get("clip-path"):
                self.assertIn(el.get("clip-path")[5:-1], scope)
        prs = Presentation(str(self.project / "figure_editable.pptx"))
        name = f'external_svg:{self.obj["object_id"]}:whole_panel_movable'
        shape = next(sh for sh in prs.slides[0].shapes if sh.name == name)
        self.assertEqual(shape.shape_type, MSO_SHAPE_TYPE.PICTURE)
        with Image.open(io.BytesIO(shape.image.blob)) as im:
            self.assertEqual(im.mode, "RGBA")
            self.assertEqual(im.getpixel((0, 0))[3], 0)
            self.assertGreater(im.getchannel("A").getextrema()[1], 200)
            self.assertGreaterEqual(min(im.width * 914400 / shape.width, im.height * 914400 / shape.height), 300)
        self.assertNotIn(str(self.root), (self.project / "figure_ir.json").read_text(encoding="utf-8"))

    def test_raw_data_and_asset_have_separate_hashes(self):
        self.data_derived()
        self.build()
        audit = self.audit()
        self.assertEqual(audit["overall_status"], "PASS", audit["issues"])
        panels = audit["metrics"]["publication"]["external_svg_panels"]
        self.assertEqual(panels[0]["evidence_tier"], "data_derived")
        self.assertTrue(panels[0]["has_raw_data_file"])

    def test_svg_digest_cannot_upgrade_evidence(self):
        ev = self.data_derived(raw=False)
        self.validate_rejected("EVIDENCE_SVG_CANNOT_UPGRADE_DATA_DERIVED")
        ev.update(data_file=self.file.name, sha256=self.obj["params"]["svg_sha256"])
        self.validate_rejected("EVIDENCE_SVG_CANNOT_UPGRADE_DATA_DERIVED")
        ev = self.data_derived()
        ev["sha256"] = "1" * 64
        self.validate_rejected("EVIDENCE_HASH_MISMATCH")
        self.validate_rejected("EVIDENCE_SVG_CANNOT_UPGRADE_DATA_DERIVED")

    def test_active_content_and_external_resources_rejected(self):
        for inner in (
            "<script/>", '<rect onclick="example"/>', "<foreignObject/>", "<animate/>",
            '<use href="https://example.invalid/plot.svg#p"/>',
            '<rect fill="url(https://example.invalid/fill)"/>',
            '<style>@import "example.css";</style>', '<style>.series{stroke:url(file:///example)}</style>',
            '<image href="data:image/svg+xml;base64,AAAA"/>',
            '<g id="repeated"/><g id="repeated"/>',
        ):
            with self.subTest(inner=inner):
                self.write_plot(inner)
                self.validate_rejected("EXTERNAL_SVG_SECURITY_VIOLATION")
        self.write_xml('<!DOCTYPE svg><svg width="100" height="100"/>')
        self.validate_rejected("EXTERNAL_SVG_SECURITY_VIOLATION")
        self.write_xml('<?xml-stylesheet href="example.css"?><svg width="100" height="100"/>')
        self.validate_rejected("EXTERNAL_SVG_SECURITY_VIOLATION")

    def test_path_sandbox(self):
        for path in ("../outside.svg", "..\\outside.svg", str(self.file), "plot.svg\x00"):
            with self.subTest(path=path):
                self.obj["params"]["svg_file"] = path
                self.validate_rejected("EXTERNAL_SVG_INVALID_PATH")
        restricted = self.root / "workspace"
        restricted.mkdir()
        self.obj["params"]["svg_file"] = self.file.name
        with restrict_data_file_root(restricted):
            self.validate_rejected("EXTERNAL_SVG_INVALID_PATH")

    def test_symlink_escape(self):
        restricted = self.root / "workspace"
        restricted.mkdir()
        link = restricted / "plot.svg"
        try:
            link.symlink_to(self.file)
        except OSError:
            if os.name != "nt":
                raise
            junction = restricted / "external"
            target = self.root / "outside"
            target.mkdir()
            (target / self.file.name).write_bytes(self.file.read_bytes())
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/j", str(junction), str(target)],
                           check=True, capture_output=True, timeout=15)
            self.addCleanup(junction.rmdir)
            self.obj["params"]["svg_file"] = "external/plot.svg"
            self.assertTrue((junction / self.file.name).is_file())
            with restrict_data_file_root(restricted):
                self.validate_rejected("EXTERNAL_SVG_INVALID_PATH")
            return
        with restrict_data_file_root(restricted):
            self.validate_rejected("EXTERNAL_SVG_INVALID_PATH")

    def test_outlined_paths_and_mixed_text(self):
        glyph = '<g id="text_1"><path d="M4 5 L8 9 L6 11 Z"/></g>'
        self.write_plot(glyph)
        self.build()
        audit = self.audit()
        self.assertIn("EXTERNAL_SVG_OUTLINED_TEXT", {i["code"] for i in audit["issues"] if i["severity"] == "error"})
        self.assertFalse(audit["metrics"]["publication"]["external_svg_panels"][0]["text_editability_verified"])
        self.write_plot(PLOT + glyph)
        self.obj["params"]["allow_outlined_text"] = True
        self.build()
        audit = self.audit()
        self.assertIn("EXTERNAL_SVG_OUTLINED_TEXT_UNVERIFIED", {i["code"] for i in audit["issues"] if i["severity"] == "warning"})
        self.assertFalse(audit["metrics"]["publication"]["external_svg_panels"][0]["text_editability_verified"])
        self.assertEqual(audit["metrics"]["publication"]["external_svg_panels"][0]["text_mode"], "mixed_outlined")

    def test_font_family_and_scaled_size(self):
        self.write_plot(PLOT.replace('font-family="Arial" font-size="8"', 'font-family="Comic Sans MS" font-size="8" transform="scale(0.15)"'))
        self.build()
        codes = {issue["code"] for issue in self.audit()["issues"]}
        self.assertIn("FONT_SIZE_BELOW_JOURNAL_FLOOR", codes)
        self.assertIn("DISALLOWED_FONT_FAMILY", codes)

    def test_cvd_colors_from_css_and_fragment_use(self):
        self.write_plot("""
            <style>.red{stroke:#d62728;fill:none}.green{stroke:#2ca02c;fill:none}</style>
            <defs><path id="curve" d="M0 0 L30 20"/></defs>
            <use href="#curve" class="red"/>
            <g class="green"><path d="M10 10 L40 30"/></g>
            <path display="none" fill="#c999cc" d="M0 0 L10 10 L0 10 Z"/>
        """)
        issues, metrics = audit_color_semantics(self.ir, self.root)
        self.assertEqual(metrics["external_svg_colors"][self.obj["object_id"]]["chromatic"], ["#2CA02C", "#D62728"])
        self.assertTrue(any(i["code"].startswith("CVD_") and self.obj["object_id"] in i["target_id"] for i in issues), issues)

    def test_two_panels_with_identical_ids(self):
        first = self.ir["geometry_nodes"][0]
        first.update(generator="external_svg", params=dict(self.obj["params"]))
        self.build()
        svg = ET.parse(self.project / "figure_editable.svg")
        ids = [el.get("id") for el in svg.iter() if el.get("id")]
        self.assertEqual(len(ids), len(set(ids)))
        refs = {el.get("clip-path") for el in svg.iter() if el.get("clip-path", "").endswith("_p0)")}
        self.assertEqual(len(refs), 2)
        self.assertTrue(all(ref[5:-1] in ids for ref in refs))

    def test_version_route_and_tampering(self):
        self.ir["ir_version"] = "1.0.0"
        self.validate_rejected("VERSION_FEATURE_GATE")
        self.ir["ir_version"] = "1.1.0"
        self.obj["preferred_render_backend"] = "ospray"
        self.validate_rejected("BACKEND_UNSUPPORTED_FEATURE")
        self.obj["preferred_render_backend"] = "auto"
        self.build()
        self.file.write_text(self.file.read_text(encoding="utf-8").replace("Independent", "Changed"), encoding="utf-8")
        self.validate_rejected("EXTERNAL_SVG_HASH_MISMATCH")
        self.assertIn("EXTERNAL_SVG_HASH_MISMATCH", {i["code"] for i in self.audit()["issues"]})

    def test_viewport_fallback_and_nonfinite_viewbox(self):
        self.write_xml('<svg width="72pt" height="25.4mm"><rect width="30" height="12"/></svg>')
        svg = inspect_and_sanitize_external_svg(self.file, "viewport")
        self.assertEqual(svg.view_box, (0, 0, 96, 96))
        self.assertEqual(svg.text_mode, "no_text")
        self.write_xml('<svg viewBox="0 0 inf 96"/>')
        self.validate_rejected("EXTERNAL_SVG_INVALID_VIEWBOX")

    def test_sanitized_svg_preserves_illustrator_xlink_references(self):
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        self.write_xml(
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10">'
            '<defs><path id="shape" d="M0 0 L10 10"/></defs>'
            f'<use xlink:href="#shape"/><image xlink:href="data:image/png;base64,{png}" width="1" height="1"/>'
            '</svg>'
        )
        inspection = inspect_and_sanitize_external_svg(self.file, "xlink", expected_sha=self.obj["params"]["svg_sha256"])
        serialized = ET.tostring(inspection.root, encoding="unicode")
        self.assertIn('xmlns:xlink="http://www.w3.org/1999/xlink"', serialized)
        self.assertIn('xlink:href="#ext_', serialized)
        self.assertIn('xlink:href="data:image/png;base64,', serialized)
        self.assertNotIn(' href="data:image/png;base64,', serialized)
        parsed = ET.fromstring(serialized)
        refs = [el.get("{http://www.w3.org/1999/xlink}href") for el in parsed.iter() if el.tag.endswith(("use", "image"))]
        self.assertTrue(all(refs))


if __name__ == "__main__":
    unittest.main(verbosity=2)
