"""Phase 18C perovskite geometry, evidence and publication delivery."""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from ase.io import read
from ase.neighborlist import neighbor_list
from PIL import Image, ImageChops
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from sci_fig.backends.crystal_layout import compute_crystal_cif_layout, polyhedra_param_errors
from sci_fig.backends.render_engines import shutdown_persistent_workers
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.export.publication import export_figure_project
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.projection import project_anchor_to_uv
from sci_fig.validation.critique import audit_figure_project
from test_phase17d_suite import _has_powerpoint_com
from test_phase18b_scatter_polyhedra import fixture, native_payload


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples" / "perovskite_solar_cell_v2.figure.json"
CIF = ROOT / "examples" / "data" / "cspbi3_gamma_cod4127359.cif"
CIF_SHA256 = "bb6621844194759946ed91ef88d2c6704f4ed87cca0b3615e16c050302321c08"
POLYHEDRA = dict(center="Pb", ligand="I", max_bond_A=3.4, coordination=6,
                 color_key="octahedron", material_preset="translucent_crystal",
                 ligand_radius_scale=.7)
EXTERNAL_PICTURE = "external_svg:band_alignment_svg:whole_panel_movable"


def verify_powerpoint_roundtrip(source: Path, output: Path) -> dict:
    """Exercise native PowerPoint editing on a copy and compare both exports."""
    output.mkdir(parents=True, exist_ok=True)
    script = output / "roundtrip.ps1"
    script.write_text(r"""
param($sourcePath, $outputPath, $pictureName)
$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject PowerPoint.Application
try {
    $deck = $app.Presentations.Open($sourcePath, $false, $false, $false)
    try {
        $slide = $deck.Slides.Item(1)
        $text = $slide.Shapes.Item('ann_layer_au')
        $pic = $slide.Shapes.Item($pictureName)
        # Office opens the SVG representation as msoGraphic (28), its PNG fallback as msoPicture (13).
        $initialType = [int]$pic.Type
        if ($initialType -notin @(13, 28) -or $pic.HasTextFrame -ne 0) { throw 'Expected a single non-text picture shape' }
        $before = $text.TextFrame.TextRange.Text.Trim()
        if ($before -ne 'Au') { throw "Unexpected layer label $before" }
        $left = [double]$pic.Left
        $width = [double]$pic.Width
        $height = [double]$pic.Height
        $slide.Export((Join-Path $outputPath 'powerpoint.png'), 'PNG', 1464, 888)
        $text.TextFrame.TextRange.Text = 'Au contact'
        $pic.Left = $left - 12
        $copyPath = Join-Path $outputPath 'edited.pptx'
        $deck.SaveCopyAs($copyPath)
        $deck.Saved = -1
    } finally {
        $deck.Close()
    }
    $copy = $app.Presentations.Open($copyPath, $true, $false, $false)
    try {
        $slide = $copy.Slides.Item(1)
        $text = $slide.Shapes.Item('ann_layer_au')
        $pic = $slide.Shapes.Item($pictureName)
        $slide.Export((Join-Path $outputPath 'powerpoint_reopened.png'), 'PNG', 1464, 888)
        [ordered]@{
            before = $before
            after = $text.TextFrame.TextRange.Text.Trim()
            picture_name = $pic.Name
            initial_type = $initialType
            picture_type = [int]$pic.Type
            has_text_frame = [int]$pic.HasTextFrame
            movement_pt = [Math]::Round(([double]$pic.Left - $left), 3)
            width_delta_pt = [Math]::Round(([double]$pic.Width - $width), 3)
            height_delta_pt = [Math]::Round(([double]$pic.Height - $height), 3)
        } | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $outputPath 'roundtrip.json')
    } finally {
        $copy.Close()
    }
} finally {
    $app.Quit()
    [System.Runtime.Interopservices.Marshal]::ReleaseComObject($app) | Out-Null
}
""", encoding="utf-8")
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script.resolve()),
         str(source.resolve()), str(output.resolve()), EXTERNAL_PICTURE],
        timeout=90, capture_output=True, text=True, errors="replace",
    )
    if proc.returncode:
        raise RuntimeError(f"PowerPoint roundtrip exited {proc.returncode}\n{proc.stdout}\n{proc.stderr}")
    result = json.loads((output / "roundtrip.json").read_text(encoding="utf-8-sig"))
    if source_hash != hashlib.sha256(source.read_bytes()).hexdigest():
        raise AssertionError("PowerPoint modified the source deliverable")
    if result["initial_type"] == 28:
        from zipfile import ZipFile
        with ZipFile(source) as archive:
            slide = ET.fromstring(archive.read("ppt/slides/slide1.xml"))
            pic = next(p for p in slide.iterfind(".//{*}pic") if p.find(".//{*}cNvPr").get("name") == EXTERNAL_PICTURE)
            if pic.find(".//{*}svgBlip") is None:
                raise AssertionError("msoGraphic must have the source SVG representation")
    if (result["after"] != "Au contact" or result["picture_type"] != result["initial_type"] or result["has_text_frame"]
            or abs(result["movement_pt"] + 12) > .05
            or abs(result["width_delta_pt"]) > .05 or abs(result["height_delta_pt"]) > .05):
        raise AssertionError(result)
    with Image.open(output / "powerpoint.png") as original, Image.open(output / "powerpoint_reopened.png") as edited:
        original = original.convert("RGB")
        edited = edited.convert("RGB")
        if original.size != edited.size or not ImageChops.difference(original, edited).getbbox():
            raise AssertionError("PowerPoint roundtrip did not produce a changed export")
    return result


def coord_set(points):
    return {tuple(np.round(point, 8)) for point in points}


class PreviewGeometryTests(unittest.TestCase):
    def test_complete_polyhedra_match_periodic_ase_neighbors(self):
        self.assertEqual(hashlib.sha256(CIF.read_bytes()).hexdigest(), CIF_SHA256)
        params = dict(supercell=[1, 1, 1])
        node = dict(object_id="crystal", generator="crystal_cif", entity_id="perovskite", params=params)
        args = (node, {"octahedron": "#79ADB9"},
                {"cod": {"data_file": CIF.relative_to(ROOT).as_posix()}},
                {"perovskite": {"evidence_ref": "cod"}})
        plain = compute_crystal_cif_layout(*args, base_dir=ROOT)
        params["polyhedra"] = POLYHEDRA
        complete = compute_crystal_cif_layout(*args, base_dir=ROOT)
        orig = {group.symbol: group for group in plain.atom_groups}
        groups = {group.symbol: group for group in complete.atom_groups}
        self.assertAlmostEqual(groups["I"].radius / orig["I"].radius, .70)

        atoms = read(CIF)
        atoms.wrap()
        syms = np.asarray(atoms.get_chemical_symbols())
        i, j, shifts = neighbor_list("ijS", atoms, 3.4)
        pos = atoms.positions
        cell = atoms.cell.array
        origin = np.sum(cell, axis=0) * .5
        scale = 1.6 / max(np.linalg.norm(cell, axis=1))
        oracle = {}
        for pb in np.where(syms == "Pb")[0]:
            pair = (i == pb) & (syms[j] == "I")
            center = next(iter(coord_set([(pos[pb] - origin) * scale])))
            oracle[center] = coord_set((pos[j[pair]] + shifts[pair] @ cell - origin) * scale)
            self.assertEqual(len(oracle[center]), 6)

        actual = {center: coord_set(poly.vertices) for poly in complete.polyhedra
                  for center in coord_set([poly.center])}
        self.assertEqual(actual, oracle)
        self.assertEqual(coord_set(groups["I"].positions), set.union(*oracle.values()))
        self.assertEqual(len(groups["I"].positions), len(coord_set(groups["I"].positions)))
        self.assertTrue(coord_set(groups["I"].positions) - coord_set(orig["I"].positions))
        self.assertTrue(coord_set(orig["I"].positions) - coord_set(groups["I"].positions))
        self.assertEqual(coord_set(groups["Pb"].positions), set(oracle))
        self.assertGreater(len(groups["Cs"].positions), 0)
        self.assertLess(len(groups["Cs"].positions), len(orig["Cs"].positions))
        self.assertTrue(coord_set(groups["Cs"].positions) <= coord_set(orig["Cs"].positions))
        self.assertEqual(len(complete.bonds), 24)

    def test_reject_invalid_ligand_radius_scales(self):
        for bad in (True, 0, 1.01, -1, "0.7"):
            with self.subTest(bad=bad):
                self.assertIn("ligand_radius_scale", str(polyhedra_param_errors({
                    "polyhedra": dict(POLYHEDRA, ligand_radius_scale=bad),
                })))

    def test_variable_radius_contact_spacing_and_seed(self):
        ir = fixture()
        grain = ir["geometry_nodes"][1]
        grain["params"].pop("radius")
        grain["params"].update(radius_range=[.031, .083], min_spacing=.169)
        self.assertEqual(validate_ir_v1(ir, base_dir=ROOT), [])
        data = native_payload(ir)["objects"][1]["params"]
        self.assertEqual(data, native_payload(ir)["objects"][1]["params"])
        self.assertEqual(len(data["radii"]), 12)
        self.assertGreater(max(data["radii"]) - min(data["radii"]), .04)
        for index, (((x, y, z), _), radius) in enumerate(zip(data["instances"], data["radii"], strict=True)):
            self.assertAlmostEqual(z - radius, .24, places=5)
            self.assertLessEqual(y + radius, .3)
            for (other, _), other_radius in zip(data["instances"][:index], data["radii"][:index], strict=True):
                self.assertGreaterEqual(math.dist(other, (x, y, z)), radius + other_radius)
        grain["seed"] += 1
        self.assertNotEqual(data["radii"], native_payload(ir)["objects"][1]["params"]["radii"])

    def test_reject_invalid_radius_range(self):
        for bad in ([.05], [.09, .04], [-.01, .04], [True, .1], [.02, .2]):
            with self.subTest(bad=bad):
                ir = fixture()
                grain = ir["geometry_nodes"][1]
                grain["params"].pop("radius")
                grain["params"]["radius_range"] = bad
                errors = validate_ir_v1(ir, base_dir=ROOT)
                self.assertTrue(any("radius" in error for error in errors), errors)
        ir = fixture()
        ir["geometry_nodes"][1]["params"]["radius_range"] = [.02, .06]
        self.assertIn("excludes radius", str(validate_ir_v1(ir, base_dir=ROOT)))


class FlagshipDeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workspace = tempfile.TemporaryDirectory(prefix="scifig_18c_")
        cls.addClassCleanup(workspace.cleanup)
        cls.addClassCleanup(shutdown_persistent_workers)
        cls.project = Path(workspace.name) / "perovskite.project"
        cls.ir = json.loads(SOURCE.read_text(encoding="utf-8"))
        cls.result = compile_figure_v1(
            cls.ir, cls.project, base_dir=SOURCE.parent,
            render_params={"quality": "publication", "samples": 16},
        )
        export_figure_project(cls.project, formats=("pdf", "png"), dpi=300)

    def test_centering_and_editorial_evidence(self):
        node = next(n for n in self.ir["geometry_nodes"] if n["generator"] == "crystal_cif")
        crystal_layout = compute_crystal_cif_layout(
            node, self.ir["visual_direction"]["color_semantics"],
            {e["id"]: e for e in self.ir["evidence"]},
            {e["id"]: e for e in self.ir["scientific_entities"]},
            base_dir=SOURCE.parent,
        )
        points = np.unique(np.round(np.concatenate([p.vertices for p in crystal_layout.polyhedra]), 12), axis=0)
        camera = next(g["camera"] for g in self.ir["scene_groups"] if g["group_id"] == "crystal")
        np.testing.assert_allclose(camera["target"], points.mean(axis=0), atol=1e-8)
        uv = project_anchor_to_uv(points.mean(axis=0), node.get("transform"), camera)[:2]
        self.assertEqual(uv, (.5, .5))
        self.assertEqual(node["evidence_type"], "data_derived")
        plot = next(n for n in self.ir["geometry_nodes"] if n["generator"] == "external_svg")
        self.assertEqual(plot["evidence_type"], "schematic")
        self.assertNotIn("data_file", next(e for e in self.ir["evidence"] if e["id"] == "band_schematic"))

    def test_strict_audit_and_real_publication_exports(self):
        self.assertEqual(set(self.result["rendered_groups"]), {"device", "crystal"})
        self.assertEqual(self.result["cached_groups"], [])
        audit = audit_figure_project(self.project, journal_preset="nature_double", base_dir=SOURCE.parent)
        self.assertEqual(audit["overall_status"], "PASS", audit["issues"])
        self.assertEqual((audit["summary"]["errors"], audit["summary"]["warnings"]), (0, 0))
        self.assertEqual(audit["metrics"]["render"]["oracle_anchors_verified"], 5)
        pub = audit["metrics"]["publication"]
        self.assertTrue(pub["export_manifest_checked"])
        self.assertEqual(pub["observed_font_families"], ["Arial"])
        self.assertGreaterEqual(pub["min_effective_ppi"], 300)
        self.assertGreaterEqual(pub["min_rendered_font_pt"], 5)
        [external] = pub["external_svg_panels"]
        self.assertEqual(external["evidence_tier"], "schematic")
        self.assertFalse(external["has_raw_data_file"])
        self.assertEqual(external["svg_editability"], "vector_inline")
        self.assertEqual(external["pptx_editability"], "whole_panel_movable")
        self.assertEqual(external["text_mode"], "native_text")
        self.assertTrue(external["text_editability_verified"])
        chart_colors = audit["metrics"]["color"]["external_svg_colors"]["band_alignment_svg"]["chromatic"]
        self.assertEqual(chart_colors, ["#2F6180", "#95502F"])
        with Image.open(self.project / "exports" / "figure_300dpi.png") as image:
            self.assertEqual(image.size, (2161, 1311))
            self.assertAlmostEqual(image.info["dpi"][0], 300., places=2)
        self.assertTrue((self.project / "exports" / "figure.pdf").read_bytes().startswith(b"%PDF"))

    def test_inline_text_pptx_picture_and_layer_label_parity(self):
        tree = ET.parse(self.project / "figure_editable.svg")
        [chart] = [el for el in tree.iter() if el.get("data-external-svg") == "true"]
        [viewport] = list(chart)
        self.assertTrue(viewport.tag.endswith("}svg"))
        self.assertTrue(any(el.tag.endswith("}text") and el.text == "Illustrative band alignment" for el in viewport.iter()))
        self.assertFalse(any(el.get("baseline-shift") for el in viewport.iter()))
        self.assertTrue(
            any(
                el.tag.endswith("}tspan")
                and el.get("data-script") == "sub"
                and float(el.get("dy", "0")) > 0
                for el in viewport.iter()
            )
        )
        shapes = list(Presentation(str(self.project / "figure_editable.pptx")).slides[0].shapes)
        [pic] = [shape for shape in shapes if shape.name == EXTERNAL_PICTURE]
        self.assertEqual(pic.shape_type, MSO_SHAPE_TYPE.PICTURE)
        self.assertFalse(pic.has_text_frame)
        layer_shapes = [s for s in shapes if s.name.startswith("ann_layer_")]
        self.assertEqual({s.text_frame.text for s in layer_shapes}, {"Au", "Spiro-OMeTAD", "γ-CsPbI3", "SnO2", "ITO"})
        subscript_runs = [
            run for shape in layer_shapes for para in shape.text_frame.paragraphs for run in para.runs
            if int(run._r.get_or_add_rPr().get("baseline", "0")) < 0
        ]
        self.assertEqual({r.text for r in subscript_runs}, {"2", "3"})

    def test_powerpoint_edit_save_and_reopen(self):
        if not _has_powerpoint_com():
            self.skipTest("PowerPoint COM is unavailable")
        with tempfile.TemporaryDirectory(prefix="scifig_18c_com_") as td:
            result = verify_powerpoint_roundtrip(self.project / "figure_editable.pptx", Path(td))
        self.assertEqual(result["picture_name"], EXTERNAL_PICTURE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
