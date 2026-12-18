"""Native modeling contracts and real Cycles renders. Missing Blender fails this stage."""
import copy
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sci_fig.backends import blender_native as native, material_library as materials
from sci_fig.backends.capabilities import find_blender_bin
from sci_fig.backends.lookdev import resolve_lookdev
from sci_fig.backends.render_engines import render_with_blender_cpu, shutdown_persistent_workers
from sci_fig.compositor.cache import compute_geometry_hash, compute_group_hash
from sci_fig.compositor.compiler import _select_group_render_backend, compile_figure_v1
from sci_fig.ir.validator import validate_ir_v1


def stack():
    return dict(
        object_id="stack", entity_id="e", evidence_type="schematic", seed=39,
        generator="blender_layered_stack",
        transform=dict(translate=[0, 0, .05], rotate_deg=[0, 0, 12], scale=[1, .9, 1]),
        params=dict(width=2., depth=1.5, layers=[
            dict(id="foil", thickness=.25, color_key="metal", material_preset="brushed_metal"),
            dict(id="LiF", thickness=.04, color="#87AAC2", material_preset="polycrystalline_solid"),
            dict(id="liquid", thickness=.32, color="#69DAD7", material_preset="translucent_electrolyte"),
        ]),
        modifiers=[dict(type="bevel", width=.1, segments=3),
                   dict(type="cutaway", mode="l_cut", x_frac=.42, y_frac=.5, z_from_layer="LiF")],
    )


def figure():
    ions = dict(object_id="ions", entity_id="e", generator="ion_cluster", seed=42,
                params=dict(coords=[[0., 0., 1.15]], radius=.18), evidence_type="schematic")
    return dict(
        ir_version="1.1.0", meta=dict(figure_id="joint", title="Interface", dpi=300,
                                      canvas_mm=dict(width=100, height=100)),
        scientific_entities=[dict(id="e", name="Interface", kind="material", evidence_type="schematic")],
        scientific_relations=[], evidence=[dict(id="ref", tier="schematic", source="Illustration")],
        visual_direction=dict(modality="full_3d", narrative_flow="single",
                              color_semantics=dict(li_ion="#FF1708", metal="#90A8BB"),
                              lookdev=dict(materials={"li_ions": dict(preset="emissive_ion")})),
        geometry_nodes=[ions, stack()],
        scene_groups=[dict(group_id="g", member_object_ids=["ions", "stack"], render_granularity="scene_group",
                           camera=dict(eye=[3., -4., 3.], target=[0., 0., .48], fov_deg=32, resolution=[192, 192]),
                           lighting=dict(rig="studio_dome"), shadow_catcher_z=0.)],
        layout=dict(nodes=[dict(node_id="view", kind="scene_group", ref_id="g", entity_id="e",
                               x_mm=10, y_mm=12, w_mm=80, h_mm=80)], connectors=[], annotations=[]),
        anchors=[], constraints=dict(hard={}, soft={}), provenance={},
        edit_state=dict(locked_objects=[], user_overrides={}, render_cache={}),
    )


class Contracts(unittest.TestCase):
    def test_materials(self):
        self.assertEqual(set(materials.MATERIAL_PRESETS), {
            "brushed_metal", "matte_ceramic", "polycrystalline_solid", "translucent_electrolyte",
            "satin_polymer", "porous_carbon", "active_particle", "emissive_ion", "translucent_crystal"})
        for name in materials.MATERIAL_PRESETS:
            spec = materials.resolve_material_spec(name, "#1020FF")
            self.assertEqual(spec["material_library_version"], materials.MATERIAL_LIBRARY_VERSION)
            self.assertEqual(spec["base_color_rgb"], [16 / 255, 32 / 255, 1.])
            self.assertEqual(spec["is_transparent"], name in ("translucent_electrolyte", "translucent_crystal"))
            self.assertEqual(spec, json.loads(json.dumps(spec, allow_nan=False)))
        for name, overrides in [("glass", {}), ("emissive_ion", {"emission_strength": 99}),
                                ("brushed_metal", {"brush_axis": "W"}), ("satin_polymer", {"code": "x"}),
                                ("matte_ceramic", {"roughness": True}), ("active_particle", {"coat": float("nan")})]:
            self.assertTrue(materials.validate_material_preset(name, overrides))
            with self.assertRaises(ValueError):
                materials.resolve_material_spec(name, "#003344", overrides)

    def test_payload_and_bevel(self):
        self.assertLessEqual(native.clamp_bevel_width(.4, .04), .006)
        self.assertEqual(native.clamp_bevel_width(-1, 1), 0)
        self.assertEqual(native.clamp_bevel_width(.4, 2), .08)
        g = figure()["scene_groups"][0]
        obj = {"stack": stack(), "ions": {"generator": "ion_cluster", "material_preset": "emissive_ion"}}
        original = copy.deepcopy(obj)
        scene = native.build_native_scene_payload(g, obj, {}, {"metal": "#ABCDEF"})
        self.assertTrue(scene["has_transparent_materials"])
        self.assertEqual([o["object_id"] for o in scene["objects"]], ["stack"])
        self.assertEqual(scene["objects"][0]["modifiers"][0]["width"], .006)
        self.assertEqual(obj, original)
        self.assertEqual(json.loads(json.dumps(scene)), native.build_native_scene_payload(g, obj, {}, {"metal": "#ABCDEF"}))
        g["member_object_ids"] = ["ions"]
        self.assertTrue(native.group_requires_blender_native(g, obj))
        self.assertIsNone(native.build_native_scene_payload(g, obj, {}, {}))

    def test_ir_guards(self):
        self.assertEqual(validate_ir_v1(figure()), [])
        for change in (lambda n: n.pop("seed"), lambda n: n.update(seed=True),
                       lambda n: n["params"].update(width=0), lambda n: n["params"].update(layers=[]),
                       lambda n: n["params"]["layers"][0].update(color_key="missing"),
                       lambda n: n["params"]["layers"][1].update(thickness=-1),
                       lambda n: n["params"]["layers"][0].update(microstructure="invalid"),
                       lambda n: n["params"]["layers"][0].update(material_overrides={"metallic": 2}),
                       lambda n: n["modifiers"][1].update(x_frac=1),
                       lambda n: n["modifiers"][1].update(z_from_layer="missing"),
                       lambda n: n["modifiers"][0].update(segments=0)):
            ir = figure()
            change(ir["geometry_nodes"][1])
            self.assertTrue(validate_ir_v1(ir))
        ir = figure()
        ir["ir_version"] = "1.0.0"
        self.assertIn("VERSION_FEATURE_GATE", str(validate_ir_v1(ir)))
        ir = figure()
        ir["visual_direction"]["lookdev"]["materials"]["li_ions"]["preset"] = "unknown"
        self.assertIn("MATERIAL_PRESET_INVALID", str(validate_ir_v1(ir)))

    def test_hashes(self):
        g = dict(group_id="g", member_object_ids=["ions"])
        ions = dict(object_id="ions", entity_id="e", generator="ion_cluster", params={}, seed=42,
                    evidence_type="schematic")

        def hashes(node, colors):
            args = (g, {node["object_id"]: node}, {}, {}, colors)
            return compute_geometry_hash(*args), compute_group_hash(*args, "blender_cpu")

        # Recorded on the unmodified 4e95be8 checkout.
        self.assertEqual(hashes(ions, {"li_ion": "#3478CC"}), ("bfc9b4b33f01ca18", "ecd7e4e02c04c5b4"))
        g["member_object_ids"] = ["stack"]
        colors = {"metal": "#02468A"}
        baseline = hashes(stack(), colors)

        def changed(pair):
            self.assertNotEqual(pair[0], baseline[0])
            self.assertNotEqual(pair[1], baseline[1])

        for change in (lambda n: n.update(seed=123), lambda n: n["modifiers"].reverse(),
                       lambda n: n["params"]["layers"][0].update(material_preset="matte_ceramic"),
                       lambda n: n["params"]["layers"][0].update(material_overrides={"roughness": .28}),
                       lambda n: n.update(material_preset="satin_polymer")):
            node = stack()
            change(node)
            changed(hashes(node, colors))
        changed(hashes(stack(), {"metal": "#FFFFFF"}))
        for module, attr in ((native, "NATIVE_GEOMETRY_VERSION"), (materials, "MATERIAL_LIBRARY_VERSION")):
            with patch.object(module, attr, "2.0"):
                changed(hashes(stack(), colors))

    def test_fail_closed(self):
        g = dict(group_id="g", member_object_ids=["stack"])
        caps = {"render": {"blender_cpu": {"available": True}}}

        def route(pref, obj, ld=None):
            return _select_group_render_backend(g, {"stack": obj}, {}, {}, pref, ld, False, caps)

        for backend in ("jolteon", "ospray", "vector2d"):
            with self.assertRaisesRegex(ValueError, "BACKEND_UNSUPPORTED_FEATURE"):
                route(backend, stack())
        self.assertEqual(route("auto", stack()), "blender_cpu")
        ld = resolve_lookdev(figure()["visual_direction"]["lookdev"], None)
        with self.assertRaisesRegex(ValueError, "BACKEND_UNSUPPORTED_FEATURE"):
            route("ospray", {"generator": "ion_cluster"}, ld)
        caps["render"]["blender_cpu"]["available"] = False
        for backend in ("auto", "blender"):
            with self.assertRaisesRegex(RuntimeError, "BACKEND_UNAVAILABLE"):
                route(backend, stack())
        caps["render"]["bpy_module"] = {"available": True}
        self.assertEqual(route("auto", stack()), "blender_cpu")
        for feature in (dict(material_preset="brushed_metal"), dict(modifiers=stack()["modifiers"][:1])):
            with self.assertRaisesRegex(ValueError, "BACKEND_UNSUPPORTED_FEATURE"):
                route("ospray", dict(generator="ion_cluster", **feature))

    def test_compile_rejects_unsupported_before_render(self):
        with project() as out:
            for backend in ("jolteon", "ospray", "vector2d"):
                with self.assertRaisesRegex(ValueError, "BACKEND_UNSUPPORTED_FEATURE"):
                    compile_figure_v1(figure(), out, backend_tag=backend)
            self.assertFalse(list(out.rglob("*.glb")))

    def test_legacy_slot_version_and_hash(self):
        ir = figure()
        ir["geometry_nodes"].pop()
        g = ir["scene_groups"][0]
        g["member_object_ids"] = ["ions"]
        ir["ir_version"] = "1.0.0"
        self.assertIn("VERSION_FEATURE_GATE", str(validate_ir_v1(ir)))
        lookdev = resolve_lookdev(ir["visual_direction"]["lookdev"], None)
        args = (g, {"ions": ir["geometry_nodes"][0]}, {}, {}, {}, "blender_cpu")
        previous = compute_group_hash(*args, resolved_lookdev=lookdev)
        with patch.object(materials, "MATERIAL_LIBRARY_VERSION", "2.0"):
            self.assertNotEqual(previous, compute_group_hash(*args, resolved_lookdev=lookdev))
        ir["visual_direction"].pop("lookdev")
        self.assertEqual(validate_ir_v1(ir), [])
        ir["geometry_nodes"][0]["material_preset"] = "emissive_ion"
        self.assertIn("VERSION_FEATURE_GATE", str(validate_ir_v1(ir)))

    def test_hybrid_3d_allows_companion_2d_plot_with_lookdev_preset(self):
        ir = figure()
        ir["scientific_entities"].append(
            {"id": "e_plot", "name": "Barrier", "kind": "process", "evidence_type": "schematic"}
        )
        ir["geometry_nodes"].append({
            "object_id": "plot", "entity_id": "e_plot", "generator": "energy_profile",
            "evidence_type": "schematic",
            "params": {
                "states": ["Bulk", "TS", "Li"],
                "pathways": [{"label": "LiF", "values": [0.0, 0.28, 0.05], "color": "#0F766E"}],
                "y_label": "E_{a} (eV)",
            },
        })
        ir["scene_groups"].append({
            "group_id": "g_plot", "render_granularity": "scene_group", "member_object_ids": ["plot"],
            "camera": {"eye": [0, -1, 0], "target": [0, 0, 0], "up": [0, 0, 1], "fov_deg": 35, "resolution": [320, 320]},
        })
        ir["layout"]["nodes"].append({
            "node_id": "n_plot", "kind": "scene_group", "ref_id": "g_plot", "entity_id": "e_plot",
            "x_mm": 96, "y_mm": 12, "w_mm": 56, "h_mm": 80, "label": "Barrier",
        })
        ir["meta"]["canvas_mm"] = {"width": 160, "height": 100}

        def fake_render(group, obj_map, ent_map, ev_map, colors, out_png):
            Image.new("RGBA", (192, 192), (100, 140, 180, 255)).save(out_png)
            return {"render": {"exit_code": 0}}

        with project() as out:
            res = compile_figure_v1(ir, out, render_group_fn=fake_render)
            self.assertEqual(res["rendered_groups"], ["g"])
            self.assertTrue((out / "figure_editable.svg").is_file())


@contextmanager
def project():
    # Inherit the test directory ACL so the Blender subprocess can access the project.
    out = Path(tempfile.gettempdir()) / f"scifig_17a_{uuid4().hex}"
    out.mkdir()
    try:
        yield out
    finally:
        shutil.rmtree(out)


class Cycles(unittest.TestCase):
    def tearDown(self):
        shutdown_persistent_workers()

    def test_joint_render(self):
        ir = figure()
        with project() as out:
            opts = dict(samples=4, persistent=True, cycles_runtime="blender_exe")
            result = {}

            def capture(*args, **kwargs):
                self.assertTrue(args[0].is_file())
                self.assertEqual(len(kwargs["native_scene"]["objects"]), 1)
                result.update(render_with_blender_cpu(*args, **kwargs))
                return result

            with patch("sci_fig.compositor.compiler.render_with_blender_cpu", side_effect=capture) as render:
                first = compile_figure_v1(ir, out, render_params=opts)
                self.assertEqual(first["rendered_groups"], ["g"])
                self.assertRegex(str(result.get("blender_version", "")), r"^\d+\.\d+")
                entry = json.loads(Path(first["ir_path"]).read_text("utf-8"))["edit_state"]["render_cache"]["g"]
                meta = entry["render_meta"]
                self.assertEqual(meta["native_watertight"], {"stack": True})
                self.assertTrue(meta["mesh_has_transparent_materials"])
                for lid, expected in {"foil": (0., .25), "LiF": (.25, .29), "liquid": (.29, .61)}.items():
                    lo, hi = meta["native_layer_bounds"][lid]
                    self.assertAlmostEqual(lo, expected[0], delta=.001)
                    self.assertAlmostEqual(hi, expected[1], delta=.001)
                    self.assertAlmostEqual(hi - lo, expected[1] - expected[0], delta=.001)
                png = out / entry["png_rel_path"]
                self.assertGreater(png.stat().st_size, 0)
                with Image.open(png) as image:
                    self.assertEqual(image.size, (192, 192))
                    self.assertGreater(image.convert("L").getextrema()[1] - image.convert("L").getextrema()[0], 40)
                    # Red glTF ion above a cool-colored native slab. Both must reach the camera.
                    r, g, b, a = np.asarray(image.convert("RGBA"), dtype=int).T
                    self.assertGreater(np.count_nonzero((r > g + 50) & (a > 200)), 20)
                    self.assertGreater(np.count_nonzero((b > r + 15) & (a > 200)), 300)
                self.check_saved_scene(next(out.rglob("*.blend")))
                second = compile_figure_v1(ir, out, render_params=opts)
                self.assertEqual(second["cached_groups"], ["g"])
                self.assertEqual(second["rendered_groups"], [])
                self.assertEqual(render.call_count, 1)
                cached = json.loads(Path(second["ir_path"]).read_text("utf-8"))["edit_state"]["render_cache"]["g"]
                self.assertEqual(cached["render_meta"]["native_layer_bounds"], meta["native_layer_bounds"])

    def check_saved_scene(self, blend):
        # Reopen the artifact independently. Verify actual cut volume, transform,
        # and the imported glTF shader, beyond the worker's reply and pixel tests.
        script = """
import bpy, bmesh, math
objects = bpy.context.scene.objects
ions = next(o for o in objects if o.name.startswith('ions__') and o.type == 'MESH')
shader = next(n for n in ions.active_material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
assert abs(shader.inputs['Emission Strength'].default_value - .65) < 1e-5
lif = objects['stack__LiF']
assert abs(lif.location.z - .05) < 1e-5 and abs(lif.scale.y - .9) < 1e-5
assert abs(math.degrees(lif.rotation_euler.z) - 12) < 1e-4
mesh = bmesh.new()
mesh.from_mesh(lif.data)
assert all(e.is_manifold for e in mesh.edges)
assert .093 < mesh.calc_volume() < .095, mesh.calc_volume()
mesh.free()
"""
        proc = subprocess.run([str(find_blender_bin()), "--background", "--disable-autoexec", str(blend),
                               "--python-exit-code", "1", "--python-expr", script],
                              capture_output=True, timeout=60)
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-1200:])

    def test_native_only_one_shot(self):
        ir = figure()
        ir["geometry_nodes"].pop(0)
        ir["scene_groups"][0]["member_object_ids"] = ["stack"]
        node = ir["geometry_nodes"][0]
        node["params"]["layers"] = [
            dict(id=name, thickness=.1, color="#596F83", material_preset=name)
            for name in materials.MATERIAL_PRESETS
        ]
        node["modifiers"] = [dict(type="cutaway", mode="plane", x_frac=.2, y_frac=.3),
                             dict(type="cutaway", mode="step", x_frac=.15, y_frac=.12,
                                  z_from_layer="active_particle"),
                             dict(type="bevel", width=.01, segments=2)]
        with project() as out:
            data = compile_figure_v1(ir, out, render_params=dict(samples=2, persistent=False, quality="draft"))
            self.assertFalse(list(out.rglob("*.glb")))
            entry = json.loads(Path(data["ir_path"]).read_text("utf-8"))["edit_state"]["render_cache"]["g"]
            self.assertEqual(set(entry["render_meta"]["native_layer_bounds"]),
                             {layer["id"] for layer in node["params"]["layers"]})
            self.assertEqual(entry["render_meta"]["native_watertight"], {"stack": True})


if __name__ == "__main__":
    unittest.main(verbosity=2)
