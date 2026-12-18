"""Phase 17B. Real CPU Cycles geometry checks and standalone visual acceptance renders."""
import argparse
import copy
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from uuid import uuid4

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sci_fig.backends import blender_native as native, material_library, render_engines
from sci_fig.backends.capabilities import find_blender_bin
from sci_fig.backends.lookdev import resolve_lookdev
from sci_fig.compositor.cache import compute_geometry_hash, compute_group_hash
from sci_fig.compositor.compiler import _strip_png_metadata
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.render_audit import audit_single_render_png, validate_png_bytes


def build_benchmark_battery_device_ir(closeup: bool = False):
    """Illustrative dimensions, exaggerated SEI thickness and false colors. No labels."""
    layers = [
        dict(id="Cu", thickness=.095, color="#E18A59", microstructure="dense", material_preset="brushed_metal"),
        dict(id="Li", thickness=.265, color="#CAD2DC", microstructure="dense", material_preset="brushed_metal",
             material_overrides=dict(roughness=.30)),
        dict(id="LiF", thickness=.055, color="#36B8AA", microstructure="dense", material_preset="matte_ceramic"),
        dict(id="LPSCl", thickness=.47, color="#DDD7C3", microstructure="polycrystalline", grain_count=172,
             material_overrides=dict(grain_variance=.34)),
        dict(id="NCM811", thickness=.54, color="#466789", microstructure="particle_bed",
             particle_count=125, radius_range=[.073, .18], matrix_color_key="binder",
             material_overrides=dict(roughness=.45, coat=.1)),
        dict(id="Al", thickness=.088, color="#D0D9E3", microstructure="dense", material_preset="brushed_metal",
             material_overrides=dict(roughness=.235)),
    ]
    section = dict(type="cutaway", mode="l_cut", x_frac=.69, y_frac=.72,
                   z_from_layer="LiF", z_to_layer="Al", layer_overrides={
                       "LiF": dict(x_frac=.137, y_frac=.143), "LPSCl": dict(x_frac=.266, y_frac=.28),
                       "NCM811": dict(x_frac=.635, y_frac=.665)})
    node = dict(object_id="cell", entity_id="device", generator="blender_layered_stack",
                evidence_type="schematic", seed=781,
                params=dict(width=3.5, depth=2.65, layers=layers),
                modifiers=[section, dict(type="bevel", width=.023, segments=4)])
    camera = (dict(eye=[4.3, -5.65, 3.15], target=[.86, -.76, .74], fov_deg=16.8, resolution=[800, 640])
              if closeup else dict(eye=[6.6, -8.8, 6.35], target=[0., 0., .65],
                                   fov_deg=23., resolution=[960, 960]))
    return dict(
        ir_version="1.1.0", meta=dict(figure_id="battery", title="Solid-state cell", dpi=300,
                                     canvas_mm=dict(width=100, height=100)),
        scientific_entities=[dict(id="device", name="Solid-state cell", kind="material", evidence_type="schematic")],
        scientific_relations=[], evidence=[dict(id="ref", tier="schematic", source="Illustrative cross-section")],
        visual_direction=dict(modality="full_3d", narrative_flow="single", color_semantics=dict(binder="#343C46"),
                              lookdev=dict(preset="calibrated_materials")),
        geometry_nodes=[node],
        scene_groups=[dict(group_id="device_view", member_object_ids=["cell"], render_granularity="scene_group",
                           camera=camera, shadow_catcher_z=-.012,
                           lighting=dict(rig="studio_dome", world_strength=.28, key_scale=1.52,
                                         exposure=.25, fill_ratio=.16, rim_ratio=.68, strip_ratio=.22))],
        layout=dict(nodes=[dict(node_id="view", kind="scene_group", ref_id="device_view", entity_id="device",
                                style=dict(asset_fit="fill"), x_mm=10, y_mm=10, w_mm=80, h_mm=64 if closeup else 80)],
                    connectors=[], annotations=[]),
        anchors=[], constraints=dict(hard={}, soft={}), provenance={},
        edit_state=dict(locked_objects=[], user_overrides={}, render_cache={}))


def _args(ir):
    return (ir["scene_groups"][0], {"cell": ir["geometry_nodes"][0]}, {},
            ir["visual_direction"]["color_semantics"])


def _payload(ir):
    return native.build_native_scene_payload(*_args(ir))


@contextmanager
def _workspace():
    # Inherit parent ACLs for the external Blender process on Windows.
    path = Path(tempfile.gettempdir()) / f"scifig_17b_{uuid4().hex}"
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path)


def _render(ir, path, samples=32):
    errors = validate_ir_v1(ir)
    if errors:
        raise ValueError(errors)
    group = ir["scene_groups"][0]
    camera = group["camera"]
    settings = render_engines.resolve_quality_settings(camera, quality="publication", samples=samples)
    # Read the complete worker reply before the public adapter selects its legacy keys.
    blender = find_blender_bin()
    if not blender:
        raise RuntimeError("Phase 17B requires Blender 4.3+ (set BLENDER_BIN)")
    worker = render_engines._get_persistent_worker("blender_exe", blender)
    with _workspace() as tmp:
        raw = tmp / "cycles.png"
        job = dict(settings, camera=camera, native_scene=_payload(ir), out_png=str(raw),
                   save_blend=None, shadow_catcher_z=group["shadow_catcher_z"],
                   lookdev=resolve_lookdev(ir["visual_direction"]["lookdev"], group["lighting"]))
        result = worker.render_job(job, raw)
        if result["exit_code"]:
            raise RuntimeError(result["stderr_tail"])
        _strip_png_metadata(raw, path)
    return result["reply_data"]


def render_qa(out):
    out.mkdir(parents=True, exist_ok=True)
    try:
        for closeup, filename in ((False, "device_hero_pub.png"), (True, "device_interface_closeup_pub.png")):
            path = out / filename
            reply = _render(build_benchmark_battery_device_ir(closeup), path)
            issues, metrics = audit_single_render_png(path, path.stem)
            print(filename, json.dumps(metrics), reply["render_ms"], "ms",
                  "audit codes", [issue["code"] for issue in issues], flush=True)
            if validate_png_bytes(path.read_bytes()):
                raise ValueError("Invalid PNG")
            # Only the macro view deliberately extends beyond its frame.
            framing = {"OPAQUE_BACKGROUND", "RENDER_BORDER_CLIPPED", "RENDER_TOO_CROWDED"} if closeup else set()
            if any(issue["code"] not in framing for issue in issues):
                raise ValueError(issues)
    finally:
        render_engines.shutdown_persistent_workers()


class Contracts(unittest.TestCase):
    def setUp(self):
        self.ir = build_benchmark_battery_device_ir()
        self.node = self.ir["geometry_nodes"][0]
        self.layers = self.node["params"]["layers"]

    def test_benchmark(self):
        self.assertEqual((native.NATIVE_GEOMETRY_VERSION, material_library.MATERIAL_LIBRARY_VERSION),
                         ("1.2", "1.2"))
        for close, size in ((False, [960, 960]), (True, [800, 640])):
            ir = build_benchmark_battery_device_ir(close)
            self.assertEqual(validate_ir_v1(ir), [])
            self.assertEqual(ir["scene_groups"][0]["camera"]["resolution"], size)
            self.assertEqual(ir["layout"]["annotations"], [])
            self.assertEqual(ir["geometry_nodes"], [self.node])
        self.assertEqual([l["id"] for l in self.layers], ["Cu", "Li", "LiF", "LPSCl", "NCM811", "Al"])

    def test_resolved_presets(self):
        for name in material_library.MATERIAL_PRESETS:
            spec = material_library.resolve_material_spec(name, "#1020FF")
            self.assertEqual(spec["material_library_version"], "1.2")
            self.assertEqual(spec["base_color_rgb"], [16 / 255, 32 / 255, 1.])
            self.assertEqual(spec["is_transparent"], name in ("translucent_electrolyte", "translucent_crystal"))
            self.assertEqual(spec, json.loads(json.dumps(spec, allow_nan=False)))
        for name, overrides in [("glass", {}), ("emissive_ion", {"emission_strength": 99}),
                                ("brushed_metal", {"brush_axis": "W"}), ("satin_polymer", {"code": "x"}),
                                ("matte_ceramic", {"roughness": True}), ("active_particle", {"coat": float("nan")})]:
            with self.assertRaises(ValueError):
                material_library.resolve_material_spec(name, "#003344", overrides)

    def test_guards(self):
        for index, field, invalid in (
                (3, "grain_count", [7, 301, 12.5, True]), (4, "particle_count", [3, 251, 6.0, False]),
                (4, "radius_range", [[], [1], [.1, .1], [0, .1], [.2, .1], [.08, .27], [.01, float("nan")]]),
                (4, "matrix_material_preset", ["coal", None]), (4, "matrix_color_key", ["missing", [], ""]),
                (3, "particle_count", [20]), (0, "grain_count", [40])):
            for value in invalid:
                with self.subTest(field=field, value=value):
                    ir = copy.deepcopy(self.ir)
                    ir["geometry_nodes"][0]["params"]["layers"][index][field] = value
                    self.assertTrue(validate_ir_v1(ir))
                    if field != "matrix_color_key" or not isinstance(value, str):
                        self.assertIn("NATIVE_INVALID", str(native.validate_native_blender_node(ir["geometry_nodes"][0])))
        for change in (dict(z_to_layer="missing"), dict(z_to_layer="Li"),
                       *(dict(layer_overrides=o) for o in [[], {"absent": {}}, {"Cu": {"skip": 1}},
                                                           {"Li": {"x_frac": 0}}, {"LiF": {"foo": .2}}])):
            ir = copy.deepcopy(self.ir)
            ir["geometry_nodes"][0]["modifiers"][0].update(change)
            self.assertTrue(validate_ir_v1(ir))
        for grain_count, particle_count in ((8, 4), (300, 250)):
            self.layers[3]["grain_count"] = grain_count
            self.layers[4]["particle_count"] = particle_count
            self.assertEqual(validate_ir_v1(self.ir), [])

    def test_voronoi_solids_and_reproducibility(self):
        before = copy.deepcopy(self.ir)
        payload = _payload(self.ir)
        self.assertEqual(self.ir, before)
        self.assertEqual(json.dumps(payload, allow_nan=False), json.dumps(_payload(self.ir)))
        layers = payload["objects"][0]["params"]["layers"]
        self.assertLessEqual(layers[2]["modifiers"][-1]["width"], .15 * .055)
        self.assertEqual(layers[4]["matrix"]["preset"], "porous_carbon")
        cells = layers[3]["cells"]
        self.assertEqual(len(cells), self.layers[3]["grain_count"])
        self.assertEqual(len({slot for _, _, slot in cells}), 5)
        volume = 0.
        internal_z = 0
        for vertices, faces, _ in cells:
            mesh = trimesh.Trimesh(vertices, faces, process=False)
            self.assertTrue(mesh.is_volume and mesh.is_convex)
            self.assertTrue(np.all(np.abs(mesh.vertices) <= [1.75, 1.325, .235]))
            internal_z += int(np.ptp(mesh.vertices[:, 2]) < .46)
            volume += mesh.volume
        self.assertGreater(internal_z, len(cells) // 3)
        self.assertTrue(.92 < volume / (3.5 * 2.65 * .47) < 1.)
        self.node["seed"] += 1
        changed = _payload(self.ir)["objects"][0]["params"]["layers"]
        self.assertNotEqual(cells, changed[3]["cells"])
        self.assertNotEqual(layers[4]["balls"], changed[4]["balls"])

    def test_packing(self):
        from scipy.spatial.distance import pdist
        for mode in ("l_cut", "step", "plane"):
            cut = self.node["modifiers"][0]
            cut.update(mode=mode, z_from_layer="NCM811", layer_overrides={}, x_frac=.32, y_frac=.25)
            bed = self.layers[4]
            if mode != "l_cut":
                bed.pop("radius_range", None)
                bed["particle_count"] = 52
            balls = _payload(self.ir)["objects"][0]["params"]["layers"][4]["balls"]
            xyz, r = map(np.asarray, zip(*balls))
            self.assertEqual(len(balls), bed["particle_count"])
            self.assertGreater(np.ptp(r), .02)
            self.assertTrue(np.all(np.abs(xyz - [0, 0, .27]) + r[:, None] < [1.75, 1.325, .27]))
            self.assertTrue(np.all(pdist(xyz) > (r[:, None] + r)[np.triu_indices(len(r), 1)]))
            if mode == "l_cut":
                self.assertTrue(np.all((.073 <= r) & (r <= .18)))
            if mode == "step":
                self.assertTrue(np.all(xyz[:, 1] - r >= -.6625))
        bed.update(radius_range=[.26, .265], particle_count=250)
        with self.assertRaisesRegex(ValueError, "cannot pack"):
            _payload(self.ir)

    def test_cache_inputs(self):
        def hashes(ir):
            group, obj, entities, colors = _args(ir)
            args = (group, obj, entities, {}, colors)
            return compute_geometry_hash(*args), compute_group_hash(*args, "blender_cpu")

        base = hashes(self.ir)
        for change in (lambda n: n["params"]["layers"][3].update(grain_count=90),
                       lambda n: n["params"]["layers"][4].update(particle_count=62),
                       lambda n: n["modifiers"][0]["layer_overrides"].update(Al=dict(skip=True)),
                       lambda n: n["modifiers"][0].update(z_to_layer="NCM811")):
            ir = copy.deepcopy(self.ir)
            change(ir["geometry_nodes"][0])
            self.assertTrue(all(a != b for a, b in zip(base, hashes(ir))))
        self.ir["visual_direction"]["color_semantics"]["binder"] = "#222222"
        self.assertTrue(all(a != b for a, b in zip(base, hashes(self.ir))))


class Cycles(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        render_engines.shutdown_persistent_workers()

    def check_geometry(self, ir, reply):
        self.assertEqual(reply["native_watertight"], {"cell": True})
        self.assertIs(reply["native_particle_bounds_ok"], True)
        self.assertGreater(reply["native_particle_clearance"], 0)
        self.assertGreater(reply["native_particle_z_clearance"], 0)
        z = 0.
        for layer in ir["geometry_nodes"][0]["params"]["layers"]:
            top = z + layer["thickness"]
            np.testing.assert_allclose(reply["native_layer_bounds"][layer["id"]], [z, top], atol=.001, rtol=0)
            if layer["microstructure"] == "particle_bed":
                self.assertEqual(reply["native_particle_counts"][layer["id"]], layer["particle_count"])
            z = top

    def test_cut_interval_and_repeatability(self):
        ir = build_benchmark_battery_device_ir()
        node = ir["geometry_nodes"][0]
        layers = node["params"]["layers"]
        layers[3]["grain_count"] = 42
        layers[4]["particle_count"] = 24
        layers.insert(3, dict(id="carbon", thickness=.16, color="#303741", microstructure="porous"))
        cut = node["modifiers"][0]
        cut.update(z_from_layer="Li", z_to_layer="NCM811", x_frac=.32, y_frac=.31)
        cut["layer_overrides"]["LiF"] = dict(skip=True)
        ir["scene_groups"][0]["camera"]["resolution"] = [96, 96]
        with _workspace() as tmp:
            first = _render(ir, tmp / "a.png", 1)
            second = _render(ir, tmp / "b.png", 1)
            self.check_geometry(ir, first)
            self.assertEqual(first["native_layer_hashes"], second["native_layer_hashes"])
            self.assertEqual(first["native_layer_bounds"], second["native_layer_bounds"])
            node["modifiers"].remove(cut)
            whole = _render(ir, tmp / "uncut.png", 1)
            self.check_geometry(ir, whole)
            for lid in ("Cu", "LiF", "Al"):
                self.assertEqual(first["native_layer_hashes"][lid], whole["native_layer_hashes"][lid])
            for lid in ("Li", "carbon", "LPSCl", "NCM811"):
                self.assertLess(first["native_layer_volumes"][lid], whole["native_layer_volumes"][lid])
            self.assertAlmostEqual(first["native_layer_volumes"]["Li"] / whole["native_layer_volumes"]["Li"],
                                   1 - .32 * .31, delta=.001)

    def test_hero_audit(self):
        ir = build_benchmark_battery_device_ir()
        ir["scene_groups"][0]["camera"]["resolution"] = [480, 480]
        with _workspace() as tmp:
            path = tmp / "hero.png"
            reply = _render(ir, path, 12)
            self.check_geometry(ir, reply)
            self.assertEqual(validate_png_bytes(path.read_bytes()), [])
            issues, metrics = audit_single_render_png(path, "device_view")
            print("Cycles", reply["blender_version"], "clearance", reply["native_particle_clearance"],
                  "Z clearance", reply["native_particle_z_clearance"],
                  "bounds", reply["native_layer_bounds"], "audit", metrics, flush=True)
            self.assertEqual(issues, [])
            self.assertGreater(metrics["fg_ratio"], .25)
            self.assertEqual(metrics["max_edge_hit"], 0.)
            self.assertLess(metrics["clipped_white_ratio"], .05)
            self.assertTrue(.34 < metrics["srgb_p50"] < .85)
            self.assertLess(metrics["smooth_noise_mad"], .02)
            self.assertGreater(metrics["edge_sharpness_p99"], .5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--render-qa", type=Path)
    options, rest = parser.parse_known_args()
    if options.render_qa:
        render_qa(options.render_qa)
    else:
        unittest.main(argv=[sys.argv[0], *rest], verbosity=2)
