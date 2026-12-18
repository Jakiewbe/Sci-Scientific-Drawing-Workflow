"""Phase 18B geometry, backend routing, Cycles materials and render caching."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
from ase import Atoms
from ase.io import read
from PIL import Image

from sci_fig.backends.blender_native import build_native_scene_payload
from sci_fig.backends.capabilities import find_blender_bin
from sci_fig.backends.crystal_layout import compute_coordination_polyhedra, compute_crystal_cif_layout
from sci_fig.backends.material_library import resolve_material_spec
from sci_fig.backends.render_engines import shutdown_persistent_workers
from sci_fig.compositor.cache import compute_geometry_hash, compute_group_hash
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.ir.validator import validate_ir_v1
from test_phase17a_suite import figure


ROOT = Path(__file__).resolve().parents[1]
CIF = ROOT / "examples" / "data" / "lif_rocksalt_cod9008667.cif"


def fixture():
    ir = figure()
    stack = next(node for node in ir["geometry_nodes"] if node["object_id"] == "stack")
    stack.update(transform=dict(translate=[0, 0, .03], rotate_deg=[0, 0, -8], scale=[1., .95, 1.]))
    stack["params"] = dict(width=3., depth=2., layers=[
        dict(id="base", thickness=.24, color="#A3BBD1"),
        dict(id="cap", thickness=.13, color="#D4DAE5", material_preset="satin_polymer"),
    ])
    stack["modifiers"] = [dict(type="cutaway", mode="step", x_frac=.3, y_frac=.65, z_from_layer="cap")]
    grain = dict(object_id="grains", entity_id="e", evidence_type="schematic", seed=77,
                 generator="blender_surface_scatter", material_preset="matte_ceramic",
                 params=dict(surface=dict(stack_id="stack", layer_id="base", side="top"),
                             shape="faceted_qd", radius=.095, count=12, min_spacing=.3, color_key="grains"))
    crystal = dict(object_id="lattice", entity_id="lif", generator="crystal_cif", evidence_type="data_derived",
                   params=dict(supercell=[1, 1, 1], show_cell=False, show_bonds=False,
                               polyhedra=dict(center="Li", ligand="F", coordination=6, max_bond_A=2.2,
                                              material_preset="translucent_crystal", color_key="polyhedron")))
    ir["geometry_nodes"] = [stack, grain, crystal]
    ir["scientific_entities"].append(dict(id="lif", name="LiF", kind="material", formula="LiF",
                                          evidence_type="data_derived", evidence_ref="lif_cif"))
    ir["evidence"].append(dict(id="lif_cif", tier="data_derived", source="COD 9008667",
                               data_file=CIF.relative_to(ROOT).as_posix(),
                               sha256=hashlib.sha256(CIF.read_bytes()).hexdigest()))
    colors = ir["visual_direction"]["color_semantics"]
    colors.update(grains="#82517F", polyhedron="#67ADC7")
    ir["visual_direction"].pop("lookdev")
    ir["scene_groups"][0].update(member_object_ids=["grains", "stack"], camera=dict(
        eye=[4.7, -5.8, 4.2], target=[0, 0, .2], fov_deg=32, resolution=[208, 192]))
    ir["scene_groups"].append(dict(group_id="cell", member_object_ids=["lattice"], render_granularity="asset",
                                   camera=dict(eye=[3.3, -5., 3.2], target=[0, 0, 0], fov_deg=26, resolution=[192, 192])))
    ir["meta"]["canvas_mm"] = dict(width=170, height=90)
    ir["layout"]["nodes"][0].update(x_mm=3, y_mm=16, w_mm=80, h_mm=68, style=dict(asset_fit="fill"))
    ir["layout"]["nodes"].append(dict(node_id="cell_view", kind="scene_group", ref_id="cell",
                                     entity_id="lif", x_mm=88, y_mm=16, w_mm=78, h_mm=68))
    return ir


def maps(ir):
    return (
        {obj["object_id"]: obj for obj in ir["geometry_nodes"]},
        {ent["id"]: ent for ent in ir["scientific_entities"]},
        {ev["id"]: ev for ev in ir["evidence"]},
        ir["visual_direction"]["color_semantics"],
    )


def native_payload(ir):
    objects, entities, _, colors = maps(ir)
    return build_native_scene_payload(ir["scene_groups"][0], objects, entities, colors)


class ScatterPolyhedraTests(unittest.TestCase):
    def setUp(self):
        self.ir = fixture()
        self.stack, self.grain, self.crystal = self.ir["geometry_nodes"]

    def test_exposed_step_and_spacing(self):
        self.assertEqual(validate_ir_v1(self.ir, base_dir=ROOT), [])
        payload = native_payload(self.ir)
        self.assertEqual(payload, native_payload(copy.deepcopy(self.ir)))
        scatter = payload["objects"][1]
        p = scatter["params"]
        self.assertEqual(scatter["transform"], self.stack["transform"])
        self.assertEqual(len(p["instances"]), 12)
        self.assertEqual(p["surface_z"], .24)
        pts = [pt for pt, _ in p["instances"]]
        for x, y, z in pts:
            self.assertLessEqual(abs(x) + .095, 1.5)
            self.assertGreaterEqual(y - .095, -1.)
            self.assertLessEqual(y + .095, .3)
            self.assertGreater(z - .095, .24)
        self.assertTrue(all(math.dist(a, b) >= .3 for i, a in enumerate(pts) for b in pts[i+1:]))
        self.grain["seed"] += 1
        self.assertNotEqual(native_payload(self.ir)["objects"][1]["params"]["instances"], p["instances"])

    def test_cutaway_and_impossible_packing_fail_closed(self):
        self.grain["params"]["surface"].update(layer_id="cap")
        self.grain["params"].update(radius=.09, count=8, min_spacing=.24)
        self.stack["modifiers"][0].update(mode="l_cut")
        points = [p for p, _ in native_payload(self.ir)["objects"][1]["params"]["instances"]]
        for x, y, _ in points:
            self.assertGreaterEqual(math.hypot(max(0., .6 - x), max(0., y - .3)), .09)
        self.grain["params"]["surface"].update(layer_id="base")
        self.stack["modifiers"].clear()
        with self.assertRaisesRegex(ValueError, "NATIVE_SCATTER_PACKING"):
            native_payload(self.ir)

    def test_bottom_and_explicit_plane(self):
        self.grain["params"]["surface"].update(side="bottom")
        bottom = native_payload(self.ir)["objects"][1]["params"]
        self.assertTrue(all(center[2] + bottom["radius"] < 0 for center, _ in bottom["instances"]))
        self.ir["scene_groups"][0]["member_object_ids"] = ["grains"]
        self.grain["params"].pop("surface")
        self.grain["params"].update(z=.8, width=3., depth=2.)
        for shape in ("sphere", "rod", "octahedron", "faceted_qd"):
            self.grain["params"]["shape"] = shape
            data = native_payload(self.ir)["objects"][0]["params"]
            self.assertEqual(data["shape"], shape)
            self.assertTrue(all(center[2] - data["radius"] >= .8 for center, _ in data["instances"]))

    def test_scatter_nodes_share_exclusion_bounds(self):
        other = copy.deepcopy(self.grain)
        other.update(object_id="more_grains", seed=181)
        other["params"]["count"] = 6
        self.ir["geometry_nodes"].append(other)
        self.ir["scene_groups"][0]["member_object_ids"].append(other["object_id"])
        a, b = native_payload(self.ir)["objects"][1:]
        self.assertTrue(all(math.dist(x, y) >= .3
                            for x, _ in a["params"]["instances"]
                            for y, _ in b["params"]["instances"]))

    def test_parameter_and_route_guards(self):
        for mutation in (
            lambda n: n.pop("seed"),
            lambda n: n["params"].update(shape="cone"),
            lambda n: n["params"].update(min_spacing=.05),
            lambda n: n["params"]["surface"].update(stack_id="other"),
            lambda n: n["params"]["surface"].update(layer_id="absent"),
            lambda n: n.update(material_preset="glass"),
            lambda n: n.update(preferred_render_backend="ospray"),
        ):
            with self.subTest(mutation=mutation):
                ir = copy.deepcopy(self.ir)
                mutation(ir["geometry_nodes"][1])
                errors = validate_ir_v1(ir, base_dir=ROOT)
                self.assertTrue(errors, ir)
        self.crystal["preferred_render_backend"] = "jolteon"
        self.assertIn("BACKEND_UNSUPPORTED_FEATURE", str(validate_ir_v1(self.ir, base_dir=ROOT)))
        self.crystal.pop("preferred_render_backend")
        self.crystal["params"]["polyhedra"]["coordination"] = 5
        self.assertIn("CRYSTAL_POLYHEDRA_INVALID", str(validate_ir_v1(self.ir, base_dir=ROOT)))

    def test_lif_coordination_against_rocksalt_cell(self):
        _, entity_map, evidence_map, colors = maps(self.ir)
        layout = compute_crystal_cif_layout(self.crystal, colors, evidence_map, entity_map, base_dir=ROOT)
        self.assertEqual(len(layout.polyhedra), 4)
        for poly in layout.polyhedra:
            self.assertEqual(len(poly.vertices), 6)
            self.assertEqual(len(poly.faces), 8)
            self.assertEqual(len(poly.edges), 12)
            np.testing.assert_allclose(poly.bond_lengths_A, 2.00865, atol=1e-5)
        params = self.crystal["params"]["polyhedra"]
        incomplete = dict(params, max_bond_A=1.9)
        with self.assertRaisesRegex(ValueError, "has 0 F neighbors"):
            compute_coordination_polyhedra(read(CIF), incomplete, np.zeros(3), 1.)
        planar = Atoms("LiF4", positions=[[0, 0, 0], [1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, -1, 0]])
        with self.assertRaisesRegex(ValueError, "no three-dimensional hull"):
            compute_coordination_polyhedra(planar, dict(params, coordination=4), np.zeros(3), 1.)
        self.assertTrue(resolve_material_spec("translucent_crystal", "#67ADC7")["is_transparent"])

    def test_hashes_include_surface_and_coordination_inputs(self):
        def hashes(ir, index):
            group = ir["scene_groups"][index]
            return compute_geometry_hash(group, *maps(ir)), compute_group_hash(group, *maps(ir), "blender_cpu")

        for index, mutate in (
            (0, lambda ir: ir["geometry_nodes"][1].update(seed=5)),
            (0, lambda ir: ir["geometry_nodes"][1]["params"].update(shape="rod")),
            (0, lambda ir: ir["geometry_nodes"][0]["modifiers"][0].update(y_frac=.53)),
            (0, lambda ir: ir["geometry_nodes"][1].update(material_preset="satin_polymer")),
            (1, lambda ir: ir["geometry_nodes"][2]["params"]["polyhedra"].update(max_bond_A=2.15)),
            (1, lambda ir: ir["visual_direction"]["color_semantics"].update(polyhedron="#4A78B1")),
        ):
            altered = copy.deepcopy(self.ir)
            mutate(altered)
            for original, modified in zip(hashes(self.ir, index), hashes(altered, index)):
                self.assertNotEqual(original, modified)

    def test_real_cycles_shader_and_render_cache(self):
        blender = find_blender_bin()
        self.assertIsNotNone(blender, "Blender executable required")
        self.addCleanup(shutdown_persistent_workers)
        with tempfile.TemporaryDirectory(prefix="scifig_18b_") as tmp:
            out = Path(tmp) / "figure.project"
            opts = dict(base_dir=ROOT, render_params=dict(samples=8, cycles_runtime="blender_exe"))
            for backend in ("ospray", "vector2d", "jolteon"):
                with self.assertRaisesRegex(ValueError, "BACKEND_UNSUPPORTED_FEATURE"):
                    compile_figure_v1(copy.deepcopy(self.ir), out, backend_tag=backend, **opts)
            first = compile_figure_v1(self.ir, out, **opts)
            self.assertEqual(set(first["rendered_groups"]), {"g", "cell"})
            entries = self.ir["edit_state"]["render_cache"]
            self.assertEqual(entries["g"]["render_meta"]["native_scatter"]["grains"]["count"], 12)
            self.assertGreaterEqual(entries["g"]["render_meta"]["native_scatter"]["grains"]["min_surface_clearance"], 0)
            self.assertTrue(entries["cell"]["render_meta"]["mesh_has_transparent_materials"])
            for entry in entries.values():
                with Image.open(out / entry["png_rel_path"]) as image:
                    self.assertGreater(image.convert("RGBA").getchannel("A").getextrema()[1], 240)
            saved = next(out.rglob("cell_*.blend"))
            expr = (
                "import bpy; "
                "m = next(m for m in bpy.data.materials if m.name.endswith('__coordination_faces')); "
                "s = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'); "
                "assert abs(s.inputs['Alpha'].default_value - .43) < 1e-5; "
                "assert abs(s.inputs['Transmission Weight'].default_value - .24) < 1e-5"
            )
            proc = subprocess.run([str(blender), "-b", str(saved), "--python-exit-code", "1", "--python-expr", expr],
                                  timeout=60, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            device_check = """
import bpy
from mathutils.bvhtree import BVHTree
objects = bpy.context.scene.objects
instances = [o for o in objects if o.name.startswith('grains__') and o.type == 'MESH']
assert len(instances) == 12 and len({ob.data.name for ob in instances}) == 1
def world_bvh(obj):
    verts = [obj.matrix_world @ v.co for v in obj.data.vertices]
    return BVHTree.FromPolygons(verts, [f.vertices[:] for f in obj.data.polygons])
particles = [world_bvh(o) for o in instances]
layers = [world_bvh(objects[name]) for name in ('stack__base', 'stack__cap')]
assert not any(a.overlap(b) for a in particles for b in layers)
assert not any(a.overlap(b) for i, a in enumerate(particles) for b in particles[i + 1:])
"""
            device_scene = next(out.rglob("g_*.blend"))
            proc = subprocess.run([str(blender), "-b", str(device_scene), "--python-exit-code", "1",
                                   "--python-expr", device_check], timeout=60, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            second = compile_figure_v1(self.ir, out, **opts)
            self.assertEqual(set(second["cached_groups"]), {"g", "cell"})
            self.assertEqual(second["rendered_groups"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
