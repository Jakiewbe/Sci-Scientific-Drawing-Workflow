"""Phase 26. Real CLI, Chrome and Cycles integration with isolated outputs."""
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

from sci_fig import __version__
from sci_fig.asset_specs import MODELS, asset_to_ir, load_asset_spec
from sci_fig.backends import render_engines
from sci_fig.compositor.cache import compute_geometry_hash, compute_group_hash
from sci_fig.backends.lookdev import resolve_lookdev
from sci_fig.explore import explore_asset, explore_flow, pick_variant
from sci_fig.flow_specs import build_flow, flow_to_ir
from sci_fig.ir.validator import restrict_data_file_root, validate_ir_v1
from sci_fig.modeling import build_asset, list_history, revert_project
from sci_fig.paper_style import (BUILTIN_PAPER_STYLES, FINISH_PRESETS, apply_paper_style_to_asset,
                                 load_paper_style, reference_brief_to_paper_style)
from sci_fig.validation.color_audit import audit_color_semantics

ROOT = Path(__file__).resolve().parents[1]
SHOW = ROOT / "examples/showcase_v3"
SHELL = SHOW / "03_shell.yaml"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


class TasteWorkflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(render_engines.shutdown_persistent_workers)
        self.root = Path(temp.name)
        self.asset = self.root/"asset.json"
        self.asset.write_text(json.dumps(dict(model="core_shell_particle", style="flat")))
        self.flow = self.root/"flow.json"
        steps = [dict(asset=dict(model=model), name=name) for model, name in
                 (("beaker", "Mix"), ("tube_furnace", "Heat"), ("core_shell_particle", "Coat"))]
        self.flow.write_text(json.dumps(dict(style="flat", steps=steps)))

    def cli(self, *args, exe=None):
        cmd = [sys.executable, "-m", "sci_fig.cli"]
        if exe:
            entry = Path(sys.executable).parent / (exe+".exe" if os.name=="nt" else exe)
            self.assertTrue(entry.is_file(), entry)
            cmd = [str(entry)]
        proc = subprocess.run([*cmd, *map(str, args)], cwd=ROOT, capture_output=True, timeout=180,
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf8", "replace")[-1600:])
        return json.loads(proc.stdout)

    def test_presets_cvd_and_controls(self):
        self.assertEqual(len(BUILTIN_PAPER_STYLES), 6)
        for name in BUILTIN_PAPER_STYLES:
            ps = load_paper_style(name)
            self.assertEqual(load_paper_style(ps), ps)
            self.assertEqual(len(ps["palette"]), 5)
            issues, metrics = audit_color_semantics({"visual_direction": {"color_semantics": ps["palette"]}})
            for mode in ("deuteranopia", "protanopia"):
                self.assertGreaterEqual(metrics[f"min_{mode}_delta_e"], 9.5, (name, issues))
            ps["palette"].clear()
            self.assertEqual(len(load_paper_style(name)["palette"]), 5)
            for model in MODELS:
                if model == "plot_svg":
                    continue
                with self.subTest(name=name, model=model):
                    extra = {"smiles": "O=C=O"} if model == "molecule" else ({"items": [{"kind": "photon_wave"}]} if model == "schematic_scene" else {})
                    if model in ("photo", "image"):
                        Image.new("RGB", (128, 96), "white").save(self.root/"test.png")
                        extra = {"image_file": "test.png"}
                    elif model == "mesh":
                        (self.root/"test.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
                        extra = {"mesh_file": "test.obj", "style": "soft_3d"}
                    ir = asset_to_ir(dict(model=model, paper_style=name, **extra), self.asset, data_dir=self.root)
                    self.assertEqual(validate_ir_v1(ir, self.root), [])
        for invalid in (dict(extra=1), dict(schema_version=1), dict(palette={"primary": "red"}),
                        dict(palette={"bad": "#123456"}), dict(style="wrong"), dict(journal_style="new"),
                        dict(card_bg="#345"), dict(finish="glitter"), dict(lighting="sun"),
                        dict(source_ref={"cvd_safe": "yes"}), dict(source_ref={"path": "secret"})):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                load_paper_style(invalid)
        for key in ("finish", "lighting"):
            with self.assertRaises(ValueError):
                asset_to_ir({"model": "beaker", "style": "flat", key: "unknown"}, self.asset)

    def test_phase25_ir_and_cache_baseline(self):
        # Captured from commit 36b78a3, before introducing any style fields.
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
        flow = read(self.flow)
        self.assertEqual(flow_to_ir(flow, self.flow), flow_to_ir(dict(flow, paper_style={"palette": {}}), self.flow))

    def test_style_containment(self):
        sub = self.root/"project"
        sub.mkdir()
        outside = self.root/"outside.yaml"
        outside.write_text("name: test\nstyle: flat\n", encoding="utf8")
        self.assertEqual(load_paper_style(outside)["style"], "flat")
        dirs = sub/"linked"
        target = self.root/"outside"
        target.mkdir()
        shutil.copyfile(outside, target/"style.yaml")
        if os.name == "nt":
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/j", str(dirs), str(target)],
                           check=True, timeout=10, capture_output=True)
            self.addCleanup(dirs.rmdir)
        else:
            dirs.symlink_to(target, target_is_directory=True)
        for ref in ("../outside.yaml", "C:evil.yaml", "//server/share/a.yaml", "linked/style.yaml"):
            for fn, spec in ((asset_to_ir, read(self.asset)), (flow_to_ir, read(self.flow))):
                with self.subTest(fn=fn.__name__, ref=ref), self.assertRaisesRegex(ValueError, "SPEC_PATH_OUTSIDE_ROOT"):
                    fn(dict(spec, paper_style=ref), sub/"input.yaml")
        with restrict_data_file_root(sub), self.assertRaisesRegex(ValueError, "SPEC_PATH_OUTSIDE_ROOT"):
            load_paper_style("outside.yaml", self.asset)
        with restrict_data_file_root(sub), self.assertRaisesRegex(ValueError, "SPEC_PATH_OUTSIDE_ROOT"):
            load_paper_style(outside)

    def test_field_priority_and_portable_rebuild(self):
        ps = load_paper_style("nature_cool")
        src = dict(model="layered_device", layers=[dict(id="L1", color="#123456"), dict(id="L2")],
                   scatter=dict(layer="L2"), finish="glossy_lab")
        applied = apply_paper_style_to_asset(src, ps)
        self.assertEqual(applied["layers"][0]["color"], "#123456")
        self.assertNotIn("color", src["layers"][1])
        self.assertIn("color", applied["layers"][1])
        self.assertEqual(applied["scatter"]["color"], ps["palette"]["accent"])
        self.assertEqual(applied["finish"], "glossy_lab")
        style_file = self.root/"paper.yaml"
        style_file.write_text(json.dumps(ps))
        self.asset.write_text(json.dumps(dict(read(self.asset), paper_style="paper.yaml", core={"color":"#817263"})))
        self.flow.write_text(json.dumps(dict(read(self.flow), paper_style="paper.yaml")))
        for kind, fn, path, change in (("asset", build_asset, self.asset, "shell.color=#994433"),
                                       ("flow", build_flow, self.flow, "3.shell.color=#994433")):
            out = self.root/kind
            fn(path, out, quality="preview", changes=[change])
            ir = read(out/"figure_ir.json")
            colors = ir["visual_direction"]["color_semantics"]
            self.assertEqual(ir["visual_direction"]["modality"], "vector_2d")
            self.assertIn("#994433", colors.values())
            self.assertIn("#817263" if kind == "asset" else ps["palette"]["medium"], colors.values())
            self.assertEqual(read(out/f"{kind}_spec.json")["paper_style"], ps)
        style_file.unlink()
        for kind, fn in (("asset", build_asset), ("flow", build_flow)):
            saved = self.root/kind/f"{kind}_spec.json"
            fn(saved, self.root/(kind+"2"), quality="preview")
            self.assertEqual(read(saved.parent/"figure_ir.json")["visual_direction"],
                             read(self.root/(kind+"2")/"figure_ir.json")["visual_direction"])

    def test_analyze_and_styles_cli(self):
        styles = self.cli("styles", "list", exe="scidrawing")
        self.assertEqual(styles["paper_styles"], BUILTIN_PAPER_STYLES)
        self.assertEqual([len(styles[k]) for k in ("styles", "finishes", "lighting")], [6, 5, 4])
        style, brief = self.root/"paper.yaml", self.root/"brief.json"
        self.cli("analyze-ref", SHOW/"gallery_preview.jpg", "--out", brief, "--paper-style-out", style,
                 "--style", "soft_3d", "--journal-style", "science")
        ps = load_paper_style(style)
        self.assertEqual(ps, reference_brief_to_paper_style(read(brief), style="soft_3d", journal_style="science"))
        self.assertEqual(ps["source_ref"]["image"], "gallery_preview.jpg")
        self.assertEqual(ps["palette"]["primary"], read(brief)["dominant_palette"][0]["hex"])
        for fn, spec in ((asset_to_ir, dict(model="nanocarrier")), (flow_to_ir, read(self.flow))):
            ir = fn(dict(spec, paper_style=style.name), self.asset)
            self.assertEqual(validate_ir_v1(ir, self.root), [])
        warning = reference_brief_to_paper_style(dict(palette=["#112233"], cvd_safe=False))
        self.assertIn("cvd_warning", warning["source_ref"])
        self.assertEqual(len(warning["palette"]), 5)

    def test_cli_explore_pick_history_revert(self):
        for kind, source, vary, change in (("asset", self.asset, "palette", "shell.thickness=0.21"),
                                           ("flow", self.flow, "layout", "2.condition=argon")):
            with self.subTest(kind=kind):
                choices, out = self.root/(kind+"-choices"), self.root/(kind+"-picked")
                self.cli(kind, "explore", source, "--out", choices, "--vary", vary, exe="scidrawing")
                manifest = read(choices/"manifest.json")
                self.assertEqual(manifest["kind"], kind)
                self.assertEqual([v["id"] for v in manifest["variants"]], list("ABCD"))
                with Image.open(choices/"contact_sheet.jpg") as sheet:
                    self.assertGreater(sheet.width, 900)
                for v in manifest["variants"]:
                    self.assertTrue((choices/v["spec_path"]).is_file())
                    self.assertTrue((choices/v["preview_path"]).is_file())
                    self.assertFalse(v["rendered_groups"])
                    with Image.open(choices/v["original_path"]) as im:
                        self.assertEqual(im.mode, "RGBA")
                        self.assertEqual(max(im.size), 512)
                        self.assertEqual(im.getchannel("A").getextrema(), (0, 255))
                style = self.root/f"{kind}.yaml"
                choice = "b" if kind=="asset" else "TRIPTYCH_WIDE"
                extra = ["--set", "shell.color=#994433"] if kind=="asset" else []
                self.cli(kind, "pick", choices, choice, "--quality", "preview", *extra, "--out", out, "--save-style", style)
                saved_style = load_paper_style(style)
                self.assertEqual(saved_style["style"], "flat")
                saved = out/f"{kind}_spec.json"
                initial = read(saved)
                if kind == "asset":
                    self.assertEqual(initial["paper_style"]["name"], "science_crisp")
                    self.assertEqual(saved_style["palette"]["primary"], "#994433")
                    self.cli("asset", "build", self.asset, "--paper-style", style, "--out", self.root/"reuse")
                else:
                    self.assertEqual(initial["layout"], "triptych_wide")
                self.cli(kind, "build", saved, "--quality", "preview", "--set", change, "--out", out)
                self.assertNotEqual(read(saved), initial)
                self.assertEqual(len(self.cli(kind, "history", out, exe="sci-fig")), 2)
                with Image.open(out/"compare_latest.jpg") as image:
                    self.assertGreater(image.width, image.height)
                self.cli(kind, "revert", out, "r001")
                self.assertEqual(read(saved), initial)
                self.assertEqual(list_history(out)[-1]["reverted_from"], "r001")
                with self.assertRaises(ValueError):
                    revert_project(out, "../r001", kind=kind)

    def test_real_view_cache_and_revert(self):
        choices = self.root/"views"
        workers = []
        render = render_engines._PersistentCyclesWorker.render

        def observed(worker, *args, **kwargs):
            result = render(worker, *args, **kwargs)
            workers.append(worker._proc.pid)
            return result

        with patch.object(render_engines._PersistentCyclesWorker, "render", observed):
            variants = explore_asset(SHELL, choices, vary="view", variants=["left", "original"])["variants"]
        self.assertEqual(variants[1]["geometry_cached_groups"], ["scene"])
        self.assertEqual(len(workers), 2)
        self.assertEqual(len(set(workers)), 1)
        self.assertFalse(render_engines._WORKER_POOL)
        out = self.root/"cycles"
        first = build_asset(SHELL, out)
        build_asset(SHELL, out, changes=["azimuth=31"])
        build_asset(SHELL, out, changes=["azimuth=31"])
        self.assertEqual(len(list_history(out)), 2)
        self.assertEqual(read(out/"asset_spec.json")["azimuth"], 31)
        reverted = revert_project(out, first["rev"], kind="asset")
        self.assertEqual(reverted["rendered_groups"], [])
        self.assertEqual(reverted["cached_groups"], ["scene"])
        self.assertEqual(read(out/"asset_spec.json")["azimuth"], 18)
        self.assertEqual(read(out/"figure_ir.json")["edit_state"]["revision_log"], [])

    def test_flow_pixels_and_variant_data(self):
        flow = dict(steps=[dict(asset=dict(model="crystal")), dict(asset=dict(model="nanorod_array"))])
        self.flow.write_text(json.dumps(flow))
        choices = self.root/"choices"
        manifest = explore_flow(self.flow, choices, vary="layout")
        self.assertEqual(manifest["variants"][1]["rendered_groups"], [])
        self.assertEqual(manifest["variants"][1]["cached_groups"], ["s1_scene", "s2_scene"])
        folder = choices/"variants/B"
        self.assertTrue((folder/read(folder/"spec.json")["steps"][0]["asset"]["cif"]).is_file())
        shutil.rmtree(choices/"_work")
        out = self.root/"relocated"
        pick_variant(choices, "two_rows", out, quality="preview", style="flat")
        self.assertTrue((out/"figure.png").exists())
        build_flow(out/"flow_spec.json", out, "preview", changes=["1.condition=edited"])
        revert_project(out, "r001", kind="flow")
        self.assertNotIn("condition", read(out/"flow_spec.json")["steps"][0])

    def test_history_fifo_and_bad_selections(self):
        out = self.root/"history"
        for i in range(12):
            build_asset(self.asset, out, changes=[f"title=Sample {i}"])
        self.assertEqual([m["rev"] for m in list_history(out)], [f"r{i:03d}" for i in range(3, 13)])
        self.assertFalse((out/".history/r002").exists())
        self.assertLess(sum(p.stat().st_size for p in (out/".history").rglob("*") if p.is_file()), 500_000)
        with self.assertRaises(ValueError):
            revert_project(out, "r001", kind="asset")
        with self.assertRaises(ValueError):
            explore_asset(self.asset, self.root/"invalid", variants=["flat"]*7)
        with self.assertRaises(ValueError):
            explore_flow(self.flow, self.root/"invalid", vary="layout", variants=["serpentine_2x2"])
        finishes = explore_asset(self.asset, self.root/"finishes", vary="finish")
        self.assertEqual(finishes["vary"], "finish")
        self.assertEqual([v["label"] for v in finishes["variants"]], list(FINISH_PRESETS))
        samples_out = self.root/"samples"
        build_asset(self.asset, samples_out, quality="preview", samples=4)
        build_asset(self.asset, samples_out, quality="preview", samples=8)
        build_asset(self.asset, samples_out, quality="preview", samples=8)
        self.assertEqual([m["samples"] for m in list_history(samples_out)], [4, 8])


if __name__ == "__main__":
    unittest.main(verbosity=2)
