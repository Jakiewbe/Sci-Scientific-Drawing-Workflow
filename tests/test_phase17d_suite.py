"""Phase 17D Flagship 1 (solid_state_battery_v2) strict audit, SVG/PPTX parity & real PowerPoint COM roundtrip test."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.render_engines import shutdown_persistent_workers
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.export.publication import export_figure_project
from sci_fig.validation.critique import audit_figure_project


def _has_powerpoint_com() -> bool:
    if sys.platform != "win32":
        return False
    probe = subprocess.run(
        [
            "powershell", "-NoProfile", "-Command",
            "try { $t = [Type]::GetTypeFromProgID('PowerPoint.Application'); if ($t) { exit 0 } else { exit 1 } } catch { exit 1 }",
        ],
        capture_output=True,
        timeout=15,
    )
    return probe.returncode == 0


def _com_export_and_edit_roundtrip(pptx_path: Path, thumb_out: Path) -> dict:
    """Open PPTX via real PowerPoint COM, export clean thumb, edit text + move vector curve, save, reopen & verify."""
    with tempfile.TemporaryDirectory(prefix="scifig_17d_ppt_") as td:
        tmp = Path(td)
        clean_png = tmp / "clean_slide.png"
        edited_pptx = tmp / "edited.pptx"
        edited_png = tmp / "edited_slide.png"
        report_json = tmp / "com_report.json"
        ps_script = tmp / "roundtrip.ps1"
        ps_script.write_text(
            r"""
param($srcPptx, $cleanPng, $editedPptx, $editedPng, $reportJson)
$ErrorActionPreference = 'Stop'
$ppt = New-Object -ComObject PowerPoint.Application
try {
    $pres = $ppt.Presentations.Open($srcPptx, $false, $false, $false)
    try {
        $slide = $pres.Slides.Item(1)
        $slide.Export($cleanPng, 'PNG', 1600, 927)
        $txtShape = $null
        $curveShape = $null
        foreach ($sh in $slide.Shapes) {
            if ($sh.Name -eq 'ann_ann_lif_detail') { $txtShape = $sh }
            if ($sh.Name -eq 'overlay_ov_ion_flow_detail_vis_0') { $curveShape = $sh }
        }
        if (-not $txtShape) { throw 'Missing editable text shape ann_lif_detail' }
        if (-not $curveShape) { throw 'Missing editable curve shape overlay_ov_ion_flow_detail_vis_0' }
        $origText = $txtShape.TextFrame.TextRange.Text
        $origLeft = [double]$curveShape.Left
        $txtShape.TextFrame.TextRange.Text = 'LiF SEI (COM edited)'
        $curveShape.Left = $origLeft + 18.0
        $pres.SaveCopyAs($editedPptx)
    } finally {
        $pres.Close()
    }
    $pres2 = $ppt.Presentations.Open($editedPptx, $true, $false, $false)
    try {
        $slide2 = $pres2.Slides.Item(1)
        $slide2.Export($editedPng, 'PNG', 1200, 695)
        $reopenedText = ''
        $reopenedLeft = -1.0
        foreach ($sh in $slide2.Shapes) {
            if ($sh.Name -eq 'ann_ann_lif_detail') { $reopenedText = $sh.TextFrame.TextRange.Text }
            if ($sh.Name -eq 'overlay_ov_ion_flow_detail_vis_0') { $reopenedLeft = [double]$sh.Left }
        }
        @{
            orig_text = $origText
            reopened_text = $reopenedText
            orig_left = $origLeft
            reopened_left = $reopenedLeft
            delta_left = [math]::Round($reopenedLeft - $origLeft, 3)
        } | ConvertTo-Json | Set-Content -Encoding UTF8 $reportJson
    } finally {
        $pres2.Close()
    }
} finally {
    $ppt.Quit()
    [System.Runtime.Interopservices.Marshal]::ReleaseComObject($ppt) | Out-Null
}
""",
            encoding="utf-8",
        )
        proc = subprocess.run(
            [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_script),
                "-srcPptx", str(pptx_path.resolve()),
                "-cleanPng", str(clean_png.resolve()),
                "-editedPptx", str(edited_pptx.resolve()),
                "-editedPng", str(edited_png.resolve()),
                "-reportJson", str(report_json.resolve()),
            ],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"PowerPoint COM roundtrip failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        assert clean_png.is_file() and clean_png.stat().st_size > 10_000
        assert edited_png.is_file() and edited_png.stat().st_size > 10_000
        im = Image.open(clean_png).convert("RGB")
        im.thumbnail((1024, 1024))
        thumb_out.parent.mkdir(parents=True, exist_ok=True)
        im.save(thumb_out, quality=85)
        return json.loads(report_json.read_text(encoding="utf-8-sig"))


class Phase17DFlagshipTests(unittest.TestCase):
    _fresh_td: tempfile.TemporaryDirectory[str] | None = None
    _fresh_proj: Path | None = None

    @classmethod
    def tearDownClass(cls):
        shutdown_persistent_workers()
        if cls._fresh_td is not None:
            cls._fresh_td.cleanup()
            cls._fresh_td = None
            cls._fresh_proj = None

    @classmethod
    def _ensure_fresh_flagship(cls) -> Path:
        """Compile and export Flagship 1 hermetically into a temp dir (never audit stale repo artifacts)."""
        if cls._fresh_proj is not None and (cls._fresh_proj / "figure_editable.svg").is_file():
            return cls._fresh_proj
        ir = json.loads((EXAMPLES / "solid_state_battery_v2.figure.json").read_text(encoding="utf-8"))
        td = tempfile.TemporaryDirectory(prefix="scifig_17d_fresh_")
        try:
            tproj = Path(td.name) / "out_v2.project"
            compile_figure_v1(ir, tproj, backend_tag="blender", render_params={"samples": 24}, base_dir=EXAMPLES)
            export_figure_project(tproj, formats=("pdf", "png"), dpi=300)
        except Exception:
            td.cleanup()
            raise
        cls._fresh_td = td
        cls._fresh_proj = tproj
        return tproj

    def tearDown(self):
        shutdown_persistent_workers()

    def test_flagship_v2_strict_audit_and_svg_pptx_semantics(self):
        tproj = self._ensure_fresh_flagship()
        self._assert_flagship(tproj)

    def _assert_flagship(self, proj: Path) -> None:
        report = audit_figure_project(proj, journal_preset="nature_double")
        self.assertEqual(report["overall_status"], "PASS", json.dumps(report["issues"], indent=2))
        self.assertEqual(report["summary"]["errors"], 0, report["issues"])
        self.assertEqual(report["summary"]["warnings"], 0, report["issues"])
        pub = report["metrics"]["publication"]
        self.assertEqual(pub["observed_font_families"], ["Arial"])
        self.assertGreaterEqual(pub["min_effective_ppi"], 300.0)

        svg_txt = (proj / "figure_editable.svg").read_text(encoding="utf-8")
        self.assertNotIn("$E_a$", svg_txt)
        self.assertNotIn(r"$\Delta E_a$", svg_txt)
        root = ET.fromstring(svg_txt)
        rot_axes = [el for el in root.iter() if el.tag.endswith("text") and "rotate(-90" in (el.get("transform") or "")]
        self.assertEqual(len(rot_axes), 1)
        spans = list(rot_axes[0])
        self.assertTrue(any(sp.text == "E" and sp.get("font-style") == "italic" for sp in spans))
        self.assertTrue(
            any(
                sp.text == "a"
                and sp.get("data-script") == "sub"
                and float(sp.get("dy", "0")) > 0
                for sp in spans
            )
        )
        self.assertNotIn("baseline-shift", svg_txt)
        self.assertTrue(any((el.get("id") or "").startswith("overlay_ov_ion_flow_hero_vis_") for el in root.iter()))
        self.assertTrue(any((el.get("id") or "").startswith("overlay_ov_ion_flow_hero_occ_") for el in root.iter()))
        self.assertTrue(any((el.get("id") or "") == "overlay_ov_ion_flow_detail_vis_0" for el in root.iter()))

        prs = Presentation(str(proj / "figure_editable.pptx"))
        names = {sh.name for sh in prs.slides[0].shapes}
        self.assertIn("ann_ann_lif_detail", names)
        self.assertIn("overlay_ov_ion_flow_detail_vis_0", names)
        all_runs = [r for sh in prs.slides[0].shapes if sh.has_text_frame for p in sh.text_frame.paragraphs for r in p.runs]
        self.assertTrue(any(r.text == "E" and r.font.italic for r in all_runs))

    def test_flagship_v2_draft_builds_and_fails_publication_audit(self):
        ir = json.loads((EXAMPLES / "solid_state_battery_v2.figure.json").read_text(encoding="utf-8"))
        # Lower resolution for fast draft smoke while keeping identical geometry/overlays
        ir["scene_groups"][0]["camera"]["resolution"] = [900, 900]
        with tempfile.TemporaryDirectory(prefix="scifig_17d_draft_") as td:
            dproj = Path(td) / "draft.project"
            compile_figure_v1(
                ir, dproj, backend_tag="blender",
                render_params={"quality": "draft", "samples": 4},
                base_dir=EXAMPLES,
            )
            rep = audit_figure_project(dproj, journal_preset="nature_double")
            codes = {i["code"] for i in rep["issues"]}
            self.assertIn("DRAFT_QUALITY_NOT_FOR_PUBLICATION", codes, codes)
            self.assertEqual(rep["overall_status"], "FAIL")

    @unittest.skipUnless(_has_powerpoint_com(), "PowerPoint COM not available on this host")
    def test_real_powerpoint_com_edit_save_reopen_roundtrip(self):
        tproj = self._ensure_fresh_flagship()
        pptx = tproj / "figure_editable.pptx"
        res = _com_export_and_edit_roundtrip(pptx, tproj / "qa_v2_ppt_thumb.jpg")
        self.assertEqual(res["reopened_text"].strip(), "LiF SEI (COM edited)")
        self.assertAlmostEqual(res["delta_left"], 18.0, delta=0.25)


if __name__ == "__main__":
    unittest.main(verbosity=2)
