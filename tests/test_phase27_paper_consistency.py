"""Phase 27. Whole-paper style coverage, flow lookdev, batch builds and PowerPoint roundtrip."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from pptx import Presentation

from sci_fig import __version__
from sci_fig.asset_specs import MODELS, asset_to_ir, load_asset_spec
from sci_fig.backends import render_engines
from sci_fig.backends.lookdev import resolve_lookdev
from sci_fig.compositor.cache import compute_geometry_hash, compute_group_hash
from sci_fig.explore import FLOW_AXES, explore_flow
from sci_fig.flow_specs import build_flow, flow_to_ir
from sci_fig.ir.validator import restrict_data_file_root, validate_ir_v1
from sci_fig.modeling import build_asset
from sci_fig.paper_set import build_paper, load_paper_manifest
from sci_fig.paper_style import (FINISH_PRESETS, LIGHTING_MOODS, apply_paper_style_to_asset,
                                 load_paper_style)

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "examples/showcase_v3/03_shell.yaml"
CIF = ROOT / "examples/data/cspbi3_gamma_cod4127359.cif"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf8"))


class PaperConsistency(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(render_engines.shutdown_persistent_workers)
        self.root = Path(temp.name)
        self.ps = load_paper_style("nature_cool")
        self.source = self.root / "source.json"
        self.source.write_text("{}", encoding="utf8")

    def cli(self, *args, exe="scidrawing"):
        entry = Path(sys.executable).parent / (exe + ".exe" if os.name == "nt" else exe)
        self.assertTrue(entry.is_file(), entry)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(ROOT)}
        proc = subprocess.run([str(entry), *map(str, args)], cwd=ROOT, capture_output=True,
                              timeout=240, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf8", "replace")[-1600:])
        return json.loads(proc.stdout)

    def test_all_15_models_paper_style_and_priority(self):
        pal = self.ps["palette"]
        for model in MODELS:
            if model == "plot_svg":
                continue
            with self.subTest(model=model):
                extra = {"smiles": "O=C=O"} if model == "molecule" else ({"items": [{"kind": "photon_wave"}]} if model == "schematic_scene" else {})
                if model in ("photo", "image"):
                    Image.new("RGB", (128, 96), "white").save(self.root/"test.png")
                    extra = {"image_file": "test.png"}
                elif model == "mesh":
                    (self.root/"test.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
                    extra = {"mesh_file": "test.obj", "style": "soft_3d"}
                spec = {"model": model, "paper_style": "nature_cool", **extra}
                ir = asset_to_ir(spec, self.source, data_dir=self.root)
                self.assertEqual(validate_ir_v1(ir, self.root), [])

        # Verify specific new model color contracts without mutating input dicts.
        nanorod = {"model": "nanorod_array"}
        styled_rod = apply_paper_style_to_asset(nanorod, self.ps)
        self.assertEqual(styled_rod["color"], pal["primary"])
        self.assertEqual(styled_rod["base_color"], pal["neutral"])
        self.assertNotIn("base_color", nanorod)
        explicit_rod = apply_paper_style_to_asset(
            {"model": "nanorod_array", "color": "#010203", "base_color": "#040506"}, self.ps)
        self.assertEqual((explicit_rod["color"], explicit_rod["base_color"]), ("#010203", "#040506"))

        mem2 = {"model": "separation_membrane", "layers": [{"id": "support", "thickness": 0.25}, {"id": "active", "thickness": 0.12}]}
        styled_mem2 = apply_paper_style_to_asset(mem2, self.ps)
        self.assertEqual([x["color"] for x in styled_mem2["layers"]], [pal["neutral"], pal["primary"]])
        self.assertNotIn("color", mem2["layers"][0])
        mem3 = {"model": "separation_membrane", "layers": [
            {"id": "l1", "color": "#112233", "thickness": 0.2}, {"id": "l2", "thickness": 0.15}, {"id": "l3", "thickness": 0.1}]}
        styled_mem3 = apply_paper_style_to_asset(mem3, self.ps)
        self.assertEqual([x["color"] for x in styled_mem3["layers"]], ["#112233", pal["primary"], pal["secondary"]])

        band = {"model": "band_diagram", "layers": [
            {"name": "ETL", "cb": 1.1, "vb": -1.7},
            {"name": "Active", "cb": 0.4, "vb": -1.2, "highlight": True},
            {"name": "HTL", "cb": -0.1, "vb": -1.8, "color": "#334455"},
        ]}
        styled_band = apply_paper_style_to_asset(band, self.ps)
        self.assertEqual([x["color"] for x in styled_band["layers"]], [pal["primary"], pal["accent"], "#334455"])
        self.assertNotIn("color", band["layers"][0])

        energy = {"model": "energy_diagram", "pathways": [
            {"label": "P1", "values": [0, 1.0, -0.2]},
            {"label": "P2", "values": [0, 1.4, -0.1]},
            {"label": "P3", "values": [0, 0.8, -0.3], "color": "#556677"},
        ]}
        styled_energy = apply_paper_style_to_asset(energy, self.ps)
        self.assertEqual([x["color"] for x in styled_energy["pathways"]], [pal["primary"], pal["neutral"], "#556677"])
        self.assertNotIn("color", energy["pathways"][0])

        # Verify crystal.polyhedra uses palette['medium'] when element_colors is absent.
        local_cif = self.root / CIF.name
        shutil.copy2(CIF, local_cif)
        crys = {"model": "crystal", "cif": CIF.name, "supercell": [1, 1, 1],
                "polyhedra": {"center": "Pb", "ligand": "I", "coordination": 6, "max_bond_A": 3.4}}
        styled_crys = apply_paper_style_to_asset(crys, self.ps)
        self.assertEqual(styled_crys["polyhedra"]["color"], pal["medium"])
        self.assertNotIn("color", crys["polyhedra"])
        ir_crys = asset_to_ir(styled_crys, self.source, data_dir=self.root)
        self.assertEqual(validate_ir_v1(ir_crys, self.root), [])
        self.assertIn(pal["medium"], ir_crys["visual_direction"]["color_semantics"].values())
        crys_ec = dict(crys, element_colors={"Pb": "#111111", "I": "#222222"})
        self.assertNotIn("color", apply_paper_style_to_asset(crys_ec, self.ps)["polyhedra"])

        # Verify catalytic_cycle color forwarding and strict validation.
        cat = {"model": "catalytic_cycle", "paper_style": "nature_cool"}
        ir_cat = asset_to_ir(cat, self.source, data_dir=self.root)
        self.assertEqual(validate_ir_v1(ir_cat, self.root), [])
        cp = ir_cat["geometry_nodes"][0]["params"]
        self.assertEqual(cp["metal_color"], pal["accent"])
        self.assertEqual(cp["nitrogen_color"], pal["primary"])
        self.assertEqual(cp["carbon_color"], pal["neutral"])
        self.assertEqual(cp["arc_color"], pal["neutral"])
        with self.assertRaises(ValueError):
            asset_to_ir({"model": "catalytic_cycle", "metal_color": "red"}, self.source)
        with self.assertRaises(ValueError):
            asset_to_ir({"model": "band_diagram", "metal_color": "#112233"}, self.source)

        # Verify rendered SVGs actually pick up themed colors for 2D models.
        for model_spec, expected_hex in ((band, pal["accent"]), (energy, pal["primary"]), (cat, pal["accent"])):
            out = self.root / f"svg_{model_spec['model']}"
            s_path = self.root / f"{model_spec['model']}.json"
            s_path.write_text(json.dumps({**model_spec, "style": "flat", "paper_style": "nature_cool"}), encoding="utf8")
            built = build_asset(s_path, out, quality="preview")
            svg_text = Path(built["svg_path"]).read_text(encoding="utf8")
            self.assertIn(expected_hex.upper(), svg_text.upper(), model_spec["model"])

        # plot_svg stays untouched; empty palette is a zero-diff no-op.
        plot_spec = {"model": "plot_svg", "svg_file": "x.svg", "title": "Plot"}
        self.assertEqual(apply_paper_style_to_asset(plot_spec, self.ps), plot_spec)
        plain = {"model": "beaker", "title": "same"}
        self.assertEqual(apply_paper_style_to_asset(plain, {"palette": {}}), plain)

        # Blocker 6: null layers / pathways must remain valid and fall back to defaults.
        for null_spec in ({"model": "band_diagram", "layers": None, "paper_style": "nature_cool"},
                          {"model": "energy_diagram", "pathways": None, "paper_style": "nature_cool"},
                          {"model": "separation_membrane", "layers": None, "paper_style": "nature_cool"}):
            with self.subTest(null_spec=null_spec["model"]):
                ir_null = asset_to_ir(null_spec, self.source, data_dir=self.root)
                self.assertEqual(validate_ir_v1(ir_null, self.root), [])

        # Blocker 5: 3-layer separation_membrane preserves all layer colors in BOTH 3D and 2D vector output.
        from sci_fig.backends.geometry_python import _build_node_parts
        from sci_fig.backends.material_vectors import diagram_shapes
        mem3_ir = asset_to_ir({
            "model": "separation_membrane", "paper_style": "nature_cool",
            "layers": [{"id": "bot", "thickness": 0.16, "color": "#112233"},
                       {"id": "mid", "thickness": 0.10, "color": "#445566"},
                       {"id": "top", "thickness": 0.14, "color": "#778899"}],
        }, self.source, data_dir=self.root)
        node = mem3_ir["geometry_nodes"][0]
        parts = _build_node_parts(node, {}, {}, {}, mem3_ir["visual_direction"]["color_semantics"])
        part_hex = {
            name: "#{:02X}{:02X}{:02X}".format(*mesh.visual.material.baseColorFactor[:3])
            for name, mesh, _tr in parts if name.startswith("membrane_layer_")
        }
        self.assertEqual(part_hex, {"membrane_layer_0": "#112233", "membrane_layer_1": "#445566", "membrane_layer_2": "#778899"})
        shapes = list(diagram_shapes(node, mem3_ir["visual_direction"]["color_semantics"], 0.0, 0.0, 100.0, False))
        shape_fills = {s[2].upper() for s in shapes if len(s) >= 3 and isinstance(s[2], str)}
        for expected_hex in ("#112233", "#445566", "#778899"):
            self.assertIn(expected_hex, shape_fills)

    def test_phase25_ir_and_cache_baseline(self):
        ir = asset_to_ir(load_asset_spec(SHELL), SHELL)
        self.assertEqual(ir["provenance"]["engine_version"], __version__)
        # Compare the entire IR against the original Phase 25 snapshot, including
        # its historical release stamp. Cache and geometry checks use the live IR.
        baseline = {**ir, "provenance": {**ir["provenance"], "engine_version": "0.1.0"}}
        self.assertEqual(hashlib.sha256(json.dumps(baseline, sort_keys=True).encode()).hexdigest(),
                         "2cc6a96b884c15cd621be25e7bc25ba9e8eba57a42ae9d2ebc7f74ec4d73f5ed")
        vd = ir["visual_direction"]
        group = ir["scene_groups"][0]
        args = [group, {i["object_id"]: i for i in ir["geometry_nodes"]},
                {i["id"]: i for i in ir["scientific_entities"]}, {i["id"]: i for i in ir["evidence"]},
                vd["color_semantics"]]
        self.assertEqual(compute_geometry_hash(*args), "12c03db3261de22c")
        self.assertEqual(compute_group_hash(*args, "blender", dict(quality="draft", samples=2),
                                           resolve_lookdev(vd["lookdev"], group.get("lighting"))), "344addd5c8ee59ee")

    def test_flow_explore_finish_and_lighting_real_cycles(self):
        self.assertEqual(FLOW_AXES, ("palette", "style", "finish", "lighting", "layout", "journal_style"))
        flow_path = self.root / "flow3d.json"
        flow_path.write_text(json.dumps({
            "style": "soft_3d",
            "steps": [{"asset": {"model": "beaker"}, "name": "Mix"},
                      {"asset": {"model": "core_shell_particle"}, "name": "Coat"}],
        }), encoding="utf8")
        for axis, pair in (("finish", ["matte_editorial", "glossy_lab"]),
                           ("lighting", ["soft_studio", "high_contrast"])):
            with self.subTest(axis=axis):
                workers = []
                orig_render = render_engines._PersistentCyclesWorker.render

                def observed(worker, *args, **kwargs):
                    res = orig_render(worker, *args, **kwargs)
                    workers.append(worker._proc.pid)
                    return res

                out = self.root / f"flow_{axis}"
                with patch.object(render_engines._PersistentCyclesWorker, "render", observed):
                    manifest = explore_flow(flow_path, out, vary=axis, variants=pair, samples=2)
                self.assertEqual(manifest["vary"], axis)
                self.assertEqual([v["label"] for v in manifest["variants"]], pair)
                self.assertEqual(manifest["variants"][1]["geometry_cached_groups"], ["s1_scene", "s2_scene"])
                self.assertEqual(len(set(workers)), 1)
                self.assertGreaterEqual(len(workers), 2)
                self.assertFalse(render_engines._WORKER_POOL)
                self.assertTrue((out / "contact_sheet.jpg").is_file())

    def test_paper_manifest_containment_and_validation(self):
        proj = self.root / "proj"
        proj.mkdir()
        local_asset = proj / "a.json"
        local_asset.write_text(json.dumps({"model": "beaker", "style": "flat"}), encoding="utf8")
        outside = self.root / "outside.json"
        outside.write_text(json.dumps({"model": "beaker", "style": "flat"}), encoding="utf8")
        outside_style = self.root / "outside_style.yaml"
        outside_style.write_text("schema_version: '1.0'\nname: ext\nstyle: flat\n", encoding="utf8")
        target_dir = self.root / "linked_target"
        target_dir.mkdir()
        shutil.copy2(outside, target_dir / "linked.json")
        link_dir = proj / "linked"
        if os.name == "nt":
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/j", str(link_dir), str(target_dir)],
                           check=True, timeout=10, capture_output=True)
            self.addCleanup(link_dir.rmdir)
        else:
            link_dir.symlink_to(target_dir, target_is_directory=True)

        bad_manifest = proj / "bad.yaml"
        for bad_body in (
            "schema_version: '0.9'\nfigures: [{id: a, kind: asset, spec: a.json}]\n",
            "schema_version: '1.0'\nfigures: []\n",
            "schema_version: '1.0'\nfigures: [{id: dup, kind: asset, spec: a.json}, {id: DUP, kind: asset, spec: a.json}]\n",
            "schema_version: '1.0'\nfigures: [{id: '../evil', kind: asset, spec: a.json}]\n",
            "schema_version: '1.0'\nfigures: [{id: CON, kind: asset, spec: a.json}]\n",
            "schema_version: '1.0'\nfigures: [{id: com1, kind: asset, spec: a.json}]\n",
        ):
            bad_manifest.write_text(bad_body, encoding="utf8")
            with self.subTest(bad_body=bad_body), self.assertRaises(ValueError):
                load_paper_manifest(bad_manifest)

        # Fail-fast containment BEFORE creating out/ (including on figure #2).
        for ref in ("../outside.json", "C:evil.json", "//server/share/a.json", "linked/linked.json"):
            m = proj / "escape.yaml"
            m.write_text(json.dumps({
                "schema_version": "1.0",
                "figures": [{"id": "ok_fig", "kind": "asset", "spec": "a.json"},
                            {"id": "bad_fig", "kind": "asset", "spec": ref}],
            }), encoding="utf8")
            out_dir = self.root / "must_not_exist"
            with self.subTest(ref=ref), self.assertRaisesRegex(ValueError, "SPEC_PATH_OUTSIDE_ROOT"):
                build_paper(m, out_dir)
            self.assertFalse(out_dir.exists())

        # Manifest paper_style containment + unknown --only.
        m_style = proj / "style_escape.yaml"
        m_style.write_text(json.dumps({
            "schema_version": "1.0", "paper_style": "../outside_style.yaml",
            "figures": [{"id": "fig1", "kind": "asset", "spec": "a.json"}],
        }), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "SPEC_PATH_OUTSIDE_ROOT"):
            build_paper(m_style, self.root / "must_not_exist_style")

        m_ok = proj / "ok.yaml"
        m_ok.write_text(json.dumps({
            "schema_version": "1.0", "paper_style": "nature_cool",
            "figures": [{"id": "fig1", "kind": "asset", "spec": "a.json"}],
        }), encoding="utf8")
        with self.assertRaises(ValueError):
            build_paper(m_ok, self.root / "bad_only", only="nope")
        with restrict_data_file_root(proj), self.assertRaisesRegex(ValueError, "SPEC_PATH_OUTSIDE_ROOT"):
            build_paper(m_ok, self.root / "restricted_out", paper_style=outside_style)

        # Blocker 1: reject manifest.json living inside --out before modifying anything.
        inplace = self.root / "inplace"
        inplace.mkdir()
        inplace_manifest = inplace / "manifest.json"
        original_manifest = json.dumps({"schema_version": "1.0", "figures": [{"id": "f1", "kind": "asset", "spec": "a.json"}]})
        inplace_manifest.write_text(original_manifest, encoding="utf8")
        (inplace / "a.json").write_text(json.dumps({"model": "beaker", "style": "flat"}), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "overwrite"):
            build_paper(inplace_manifest, inplace)
        self.assertEqual(inplace_manifest.read_text(encoding="utf8"), original_manifest)

        # Blocker 2: reject redirected existing output subdirectory (data junction).
        out_redir = self.root / "redir_out"
        (out_redir / "fig1").mkdir(parents=True)
        ext_data = self.root / "ext_data"
        ext_data.mkdir()
        data_link = out_redir / "fig1" / "data"
        if os.name == "nt":
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/j", str(data_link), str(ext_data)],
                           check=True, timeout=10, capture_output=True)
            self.addCleanup(data_link.rmdir)
        else:
            data_link.symlink_to(ext_data, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Redirected"):
            build_paper(m_ok, out_redir)

        # Blocker 3: reject nested FlowSpec escapes and invalid FlowSpec fields before creating out/.
        nested_bad = proj / "nested_escape.json"
        nested_bad.write_text(json.dumps({"style": "flat", "steps": [{"asset": "../outside.json"}]}), encoding="utf8")
        m_nested = proj / "nested_m.yaml"
        m_nested.write_text(json.dumps({
            "schema_version": "1.0",
            "figures": [{"id": "ok_fig", "kind": "asset", "spec": "a.json"},
                        {"id": "bad_flow", "kind": "flow", "spec": "nested_escape.json"}],
        }), encoding="utf8")
        no_out = self.root / "must_not_exist_nested"
        with self.assertRaisesRegex(ValueError, "SPEC_PATH_OUTSIDE_ROOT"):
            build_paper(m_nested, no_out)
        self.assertFalse(no_out.exists())

        typo_flow = proj / "typo_flow.json"
        typo_flow.write_text(json.dumps({
            "style": "flat",
            "steps": [{"asset": {"model": "beaker"}, "callouts": [{"label": "X", "anchor": [0, 0, 0], "side": "rigth"}]}],
        }), encoding="utf8")
        m_typo = proj / "typo_m.yaml"
        m_typo.write_text(json.dumps({"schema_version": "1.0", "figures": [{"id": "f1", "kind": "flow", "spec": "typo_flow.json"}]}), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "callout side"):
            build_paper(m_typo, self.root / "must_not_exist_typo")

        # Blocker 4: dict-form set must preserve '#' literally without YAML comment truncation,
        # and route flow step fields (name/condition/arrow) onto the step itself.
        m_hash = proj / "hash_m.yaml"
        m_hash.write_text(json.dumps({
            "schema_version": "1.0",
            "figures": [
                {"id": "fig_hash", "kind": "asset", "spec": "a.json", "set": {"title": "Sample #2"}},
                {"id": "fig_flow_set", "kind": "flow", "spec": "simple_flow.json",
                 "set": {"1.name": "Mix #1", "1.condition": "Ar #2", "1.arrow": "dashed", "2.shell.thickness": 0.19}},
            ],
        }), encoding="utf8")
        (proj / "simple_flow.json").write_text(json.dumps({
            "style": "flat",
            "steps": [{"asset": {"model": "beaker"}}, {"asset": {"model": "core_shell_particle"}}],
        }), encoding="utf8")
        hash_out = self.root / "hash_out"
        build_paper(m_hash, hash_out, quality="preview")
        self.assertEqual(read_json(hash_out / "fig_hash/asset_spec.json")["title"], "Sample #2")
        flow_saved = read_json(hash_out / "fig_flow_set/flow_spec.json")
        self.assertEqual(flow_saved["steps"][0]["name"], "Mix #1")
        self.assertEqual(flow_saved["steps"][0]["condition"], "Ar #2")
        self.assertEqual(flow_saved["steps"][0]["arrow"], "dashed")
        self.assertEqual(flow_saved["steps"][1]["asset"]["shell"]["thickness"], 0.19)

        # Round-3 review: verify the compiled IR carries the overridden node text
        # and the outgoing connector style, rather than only the saved flow spec.
        flow_ir = read_json(hash_out / "fig_flow_set/figure_ir.json")
        flow_nodes = flow_ir["layout"]["nodes"]
        mix_node = next(node for node in flow_nodes if "Mix #1" in node.get("label", ""))
        self.assertIn("Ar #2", mix_node.get("sublabel", ""))
        mix_connector = next(
            connector for connector in flow_ir["layout"]["connectors"]
            if connector["from_node_id"] == mix_node["node_id"]
        )
        self.assertEqual(mix_connector["style"], "dashed_arrow")

        # Measure SVG against the reference positions, then check PPTX against the same visible labels.
        svg_centers = {}
        import xml.etree.ElementTree as ET
        from sci_fig.backends.physics_plots import render_svg_band_alignment
        for width_mm, layers, expected_x in (
            (35.2, [
                {"name": "A", "kind": "semiconductor", "cb": -3.8, "vb": -5.5, "highlight": True},
                {"name": "B", "kind": "semiconductor", "cb": -4.0, "vb": -6.0},
                {"name": "C", "kind": "semiconductor", "cb": -4.2, "vb": -6.5},
            ], 11.2 + 0.5 * ((35.2 - 11.2 - 2.4) / 3) - 1.4),
            (25.6, [
                {"name": "A", "kind": "semiconductor", "cb": -3.8, "vb": -8.2, "highlight": True},
                {"name": "B", "kind": "semiconductor", "cb": -4.0, "vb": -8.2, "highlight": True},
                {"name": "C", "kind": "semiconductor", "cb": -4.2, "vb": -6.5},
            ], 11.2 + 0.5 * ((25.6 - 11.2 - 2.4) / 3) - 1.4),
            (56.0, [
                {"name": "ITO", "kind": "metal", "ef": -4.7},
                {"name": "SnO_2", "kind": "semiconductor", "cb": -4.2, "vb": -7.8},
                {"name": "CsPbI_3", "kind": "semiconductor", "cb": -3.78, "vb": -5.5, "highlight": True},
                {"name": "Spiro", "kind": "semiconductor", "cb": -2.2, "vb": -5.2},
                {"name": "Au", "kind": "metal", "ef": -5.1},
            ], 11.2 + 2.5 * ((56.0 - 11.2 - 2.4) / 5) - 3.4),
        ):
            band_parent = ET.Element("g")
            render_svg_band_alignment(band_parent, {"layers": layers, "show_transport": True}, {}, 0.0, 0.0, width_mm, 42.0)
            target_lbl = "−8.2" if width_mm == 25.6 else "−5.5"
            xs = sorted(float(el.get("x")) for el in band_parent.iter("text") if "".join(el.itertext()).strip() == target_lbl)
            svg_centers[width_mm] = xs
            self.assertAlmostEqual(xs[0], expected_x, delta=0.05, msg=f"width={width_mm}")
            if width_mm == 25.6:
                self.assertEqual(len(xs), 2)
                self.assertAlmostEqual(xs[1] - xs[0], 4.0, delta=0.05)

        # Native PPTX must use the same panel geometry as SVG.  Check textbox
        # centres in EMU space after rendering the three representative widths.
        from sci_fig.backends.physics_plots import render_pptx_band_alignment
        for width_mm, layers in (
            (35.2, [
                {"name": "A", "kind": "semiconductor", "cb": -3.8, "vb": -5.5, "highlight": True},
                {"name": "B", "kind": "semiconductor", "cb": -4.0, "vb": -6.0},
                {"name": "C", "kind": "semiconductor", "cb": -4.2, "vb": -6.5},
            ]),
            (25.6, [
                {"name": "A", "kind": "semiconductor", "cb": -3.8, "vb": -8.2, "highlight": True},
                {"name": "B", "kind": "semiconductor", "cb": -4.0, "vb": -8.2, "highlight": True},
                {"name": "C", "kind": "semiconductor", "cb": -4.2, "vb": -6.5},
            ]),
            (56.0, [
                {"name": "ITO", "kind": "metal", "ef": -4.7},
                {"name": "SnO_2", "kind": "semiconductor", "cb": -4.2, "vb": -7.8},
                {"name": "CsPbI_3", "kind": "semiconductor", "cb": -3.78, "vb": -5.5, "highlight": True},
                {"name": "Spiro", "kind": "semiconductor", "cb": -2.2, "vb": -5.2},
                {"name": "Au", "kind": "metal", "ef": -5.1},
            ]),
        ):
            prs = Presentation()
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            render_pptx_band_alignment(slide, {"layers": layers, "show_transport": True}, {}, 0.0, 0.0, width_mm, 42.0)
            target = "−8.2" if width_mm == 25.6 else "−5.5"
            centers = []
            for shape in slide.shapes:
                if not getattr(shape, "has_text_frame", False):
                    continue
                if shape.text.strip() == target:
                    centers.append((shape.left + shape.width * 0.5) / 914400.0 * 25.4)
            self.assertGreaterEqual(len(centers), 1, msg=f"PPTX target label missing width={width_mm}")
            slot = (width_mm - 11.2 - 2.4) / len(layers)
            self.assertEqual(len(centers), len(svg_centers[width_mm]))
            for actual, expected_center in zip(sorted(centers), svg_centers[width_mm]):
                self.assertAlmostEqual(actual, expected_center, delta=0.08, msg=f"PPTX width={width_mm}")
            if width_mm == 25.6:
                self.assertEqual(len(centers), 2)
                self.assertAlmostEqual(max(centers) - min(centers), slot, delta=0.08)
        m_bad_arrow = proj / "bad_arrow.yaml"
        m_bad_arrow.write_text(json.dumps({
            "schema_version": "1.0",
            "figures": [{"id": "f1", "kind": "flow", "spec": "simple_flow.json", "set": {"1.arrow": "curved"}}],
        }), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "arrows"):
            build_paper(m_bad_arrow, self.root / "bad_arrow_out", quality="preview")

    def test_paper_build_real_cycles_worker_reuse_and_cli(self):
        proj = self.root / "paper"
        proj.mkdir()
        (proj / "particle.json").write_text(json.dumps({"model": "core_shell_particle", "style": "soft_3d"}), encoding="utf8")
        (proj / "flow3d.json").write_text(json.dumps({
            "style": "soft_3d",
            "steps": [{"asset": {"model": "beaker"}, "name": "Mix"},
                      {"asset": {"model": "tube_furnace"}, "name": "Heat"}],
        }), encoding="utf8")
        (proj / "flow2d.json").write_text(json.dumps({
            "style": "flat",
            "steps": [{"asset": {"model": "band_diagram"}, "name": "Bands"},
                      {"asset": {"model": "energy_diagram"}, "name": "Free energy"},
                      {"asset": {"model": "catalytic_cycle"}, "name": "Cycle"}],
        }), encoding="utf8")
        # Precedence check: fig_custom declares its own paper_style.
        (proj / "custom.json").write_text(json.dumps({"model": "beaker", "style": "flat", "paper_style": "bio_pastel"}), encoding="utf8")
        manifest = proj / "paper.yaml"
        manifest.write_text(json.dumps({
            "schema_version": "1.0",
            "title": "Phase 27 Test Paper",
            "paper_style": "science_crisp",
            "figures": [
                {"id": "fig1_particle", "kind": "asset", "spec": "particle.json"},
                {"id": "fig2_synthesis", "kind": "flow", "spec": "flow3d.json"},
                {"id": "fig3_mechanism", "kind": "flow", "spec": "flow2d.json"},
                {"id": "fig4_custom", "kind": "asset", "spec": "custom.json"},
            ],
        }), encoding="utf8")

        out = self.root / "paper_out"
        workers = []
        orig_render = render_engines._PersistentCyclesWorker.render

        def observed(worker, *args, **kwargs):
            res = orig_render(worker, *args, **kwargs)
            workers.append(worker._proc.pid)
            return res

        with patch.object(render_engines._PersistentCyclesWorker, "render", observed):
            cold = build_paper(manifest, out, quality="preview", samples=2)
        self.assertEqual(cold["paper_style"], "science_crisp")
        self.assertEqual(len(cold["figures"]), 4)
        self.assertEqual(len(set(workers)), 1)
        self.assertGreaterEqual(len(workers), 3)
        self.assertFalse(render_engines._WORKER_POOL)
        self.assertEqual(read_json(out / "fig4_custom/asset_spec.json")["paper_style"]["name"], "bio_pastel")
        self.assertEqual(read_json(out / "fig1_particle/asset_spec.json")["paper_style"]["name"], "science_crisp")
        with Image.open(out / "paper_board.jpg") as im:
            self.assertLessEqual(im.width, 1400)
            # Guard against black alpha compositing on transparent 3D asset tiles.
            corner = im.convert("RGB").getpixel((55, 130))
            self.assertGreater(min(corner), 235, f"Expected white background on transparent tile, got {corner}")
        self.assertTrue((out / "manifest.json").is_file())
        self.assertTrue((out / "fig2_synthesis/figure.pdf").is_file())
        self.assertIsNone(cold["figures"][0]["pdf"])

        # Warm rebuild must hit pixel cache with zero re-renders.
        warm = build_paper(manifest, out, quality="preview", samples=2)
        for fig in warm["figures"]:
            self.assertEqual(fig["rendered_groups"], [], fig["id"])

        # CLI checks with both scidrawing (--only) and sci-fig (--paper-style override).
        cli_only = self.cli("paper", "build", manifest, "--out", out, "--quality", "preview",
                            "--only", "fig3_mechanism", exe="scidrawing")
        self.assertEqual([f["id"] for f in cli_only["figures"]], ["fig3_mechanism"])
        cli_ovr = self.cli("paper", "build", manifest, "--out", self.root / "cli_ovr",
                           "--quality", "preview", "--only", "fig4_custom",
                           "--paper-style", "am_vibrant", exe="sci-fig")
        self.assertEqual(cli_ovr["paper_style"], "am_vibrant")
        self.assertEqual(read_json(self.root / "cli_ovr/fig4_custom/asset_spec.json")["paper_style"]["name"], "am_vibrant")


@unittest.skipUnless(os.name == "nt", "PowerPoint COM is Windows-only")
class PowerPointRoundtrip(unittest.TestCase):
    def test_disciplines_roundtrip(self):
        probe = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command",
             "try { if ([Type]::GetTypeFromProgID('PowerPoint.Application')) { exit 0 } else { exit 1 } } catch { exit 1 }"],
            capture_output=True, timeout=15,
        )
        if probe.returncode != 0:
            self.skipTest("PowerPoint COM is not registered")

        self.addCleanup(render_engines.shutdown_persistent_workers)
        ps_body = r"""
param($sourcePath, $outputPath)
$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject PowerPoint.Application
try {
    $deck = $app.Presentations.Open($sourcePath, $false, $false, $false)
    try {
        $slide = $deck.Slides.Item(1)
        $textShape = $null
        foreach ($s in $slide.Shapes) {
            if ($s.HasTextFrame -ne 0 -and $s.TextFrame.HasText -ne 0 -and $s.TextFrame.TextRange.Text.Trim().Length -gt 0) {
                $textShape = $s
                break
            }
        }
        if ($null -eq $textShape) { throw 'No editable native textbox found' }
        $shapeName = $textShape.Name
        $before = $textShape.TextFrame.TextRange.Text.Trim()
        $origLeft = [double]$textShape.Left
        $slide.Export((Join-Path $outputPath 'before.png'), 'PNG', 1200, 720)
        $textShape.TextFrame.TextRange.Text = "$before [QA]"
        $textShape.Left = $origLeft + 12
        $copyPath = Join-Path $outputPath 'edited.pptx'
        $deck.SaveCopyAs($copyPath)
        $deck.Saved = -1
    } finally {
        $deck.Close()
    }
    $copy = $app.Presentations.Open($copyPath, $true, $false, $false)
    try {
        $slide = $copy.Slides.Item(1)
        $reopened = $slide.Shapes.Item($shapeName)
        $slide.Export((Join-Path $outputPath 'edited.png'), 'PNG', 1200, 720)
        [ordered]@{
            shape_name = $shapeName
            before = $before
            after = $reopened.TextFrame.TextRange.Text.Trim()
            movement_pt = [Math]::Round(([double]$reopened.Left - $origLeft), 3)
        } | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $outputPath 'roundtrip.json')
    } finally {
        $copy.Close()
    }
} finally {
    $app.Quit()
    [System.Runtime.Interopservices.Marshal]::ReleaseComObject($app) | Out-Null
}
"""
        with tempfile.TemporaryDirectory() as td:
            temp = Path(td)
            script = temp / "roundtrip.ps1"
            script.write_text(ps_body, encoding="utf-8")
            for name in ("03_perovskite_optoelectronics", "04_biomedical_lnp_delivery"):
                with self.subTest(discipline=name):
                    source_dir = ROOT / "examples/disciplines_v3" / name
                    existing = source_dir / "figure_editable.pptx"
                    out_dir = temp / f"rt_{name}"
                    out_dir.mkdir()
                    target = temp / f"{name}.pptx"
                    if existing.is_file():
                        shutil.copy2(existing, target)
                    else:
                        build_flow(source_dir / "flow.yaml", temp / name, quality="preview")
                        shutil.copy2(temp / name / "figure_editable.pptx", target)
                    src_hash = hashlib.sha256(target.read_bytes()).hexdigest()
                    proc = subprocess.run(
                        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                         str(script), str(target), str(out_dir)],
                        capture_output=True, text=True, errors="replace", timeout=120,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
                    self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), src_hash)
                    report = json.loads((out_dir / "roundtrip.json").read_text(encoding="utf-8-sig"))
                    self.assertIn("[QA]", report["after"])
                    self.assertAlmostEqual(report["movement_pt"], 12.0, delta=0.5)
                    self.assertTrue((out_dir / "before.png").is_file())
                    self.assertTrue((out_dir / "edited.png").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
