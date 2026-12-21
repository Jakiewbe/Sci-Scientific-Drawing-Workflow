"""Blender Headless CPU worker script (invoked by render_blender.py via subprocess).

LICENSE NOTICE (per blender.org official FAQ):
This script imports `bpy` and `bpy_extras`, which are part of Blender's GNU GPL-3.0 Python API.
If distributed externally, this worker script must be shared under a GPL-3.0-compatible license.
The parent `sci_fig` core communicates with it strictly via CLI + JSON process boundary.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import sys
import time
from array import array
from pathlib import Path
from typing import Any, Dict

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Euler, Matrix, Vector

REPLY_SENTINEL = "__SCIFIG_REPLY__"
READY_SENTINEL = "__SCIFIG_READY__"


_SOCKETS = {
    "roughness": "Roughness", "metallic": "Metallic", "specular": "Specular IOR Level",
    "anisotropy": "Anisotropic", "transmission": "Transmission Weight",
    "ior": "IOR", "coat": "Coat Weight", "sheen": "Sheen Weight",
    "subsurface": "Subsurface Weight", "subsurface_scale": "Subsurface Scale",
    "emission_strength": "Emission Strength",
    "alpha": "Alpha",
}


def _physical_material(mat, spec, seed=0):
    """Build a closed set of node graphs from resolved numbers. Preserve glTF base color."""
    mat.use_nodes = True
    tree = mat.node_tree
    new, link = tree.nodes.new, tree.links.new
    bsdf = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    base = bsdf.inputs["Base Color"]
    if "base_color_rgb" in spec:
        rgb = spec["base_color_rgb"]
        base.default_value = (*[v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb], 1.)
    for key, value in spec["bsdf"].items():
        bsdf.inputs[_SOCKETS[key]].default_value = value
    if spec["preset"] in ("lab_glass", "quartz_tube", "liquid_film", "dispersion"):
        # Thin optical walls read through on transparent slides, with a denser
        # silhouette at grazing angles. Keep the refractive lobe and real IOR.
        weight = new("ShaderNodeLayerWeight")
        edge = new("ShaderNodeMapRange")
        edge.inputs["To Min"].default_value = spec["bsdf"]["alpha"]
        edge.inputs["To Max"].default_value = .68
        link(weight.outputs["Facing"],edge.inputs["Value"])
        link(edge.outputs["Result"],bsdf.inputs["Alpha"])
    if "emission_strength" in spec["bsdf"]:
        bsdf.inputs["Emission Color"].default_value = base.default_value[:]
    p = spec["procedural"]
    if "absorption_density" in p:
        # Cycles integrates the tint over the actual ray length through the closed volume.
        absorption = new("ShaderNodeVolumeAbsorption")
        absorption.inputs["Color"].default_value = base.default_value[:]
        absorption.inputs["Density"].default_value = p["absorption_density"]
        output = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
        link(absorption.outputs["Volume"], output.inputs["Volume"])

    def tint(source, amount):
        mix = new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs[0].default_value = amount
        if base.is_linked:
            link(base.links[0].from_socket, mix.inputs[6])
        else:
            mix.inputs[6].default_value = base.default_value[:]
        link(source, mix.inputs[7])
        link(mix.outputs[2], base)

    if not spec["is_transparent"] and spec["preset"] != "emissive_ion":
        ao = new("ShaderNodeAmbientOcclusion")
        ao.inputs["Distance"].default_value = .24
        ao.samples = 4
        tint(ao.outputs["AO"], .31)
    if "bump_strength" not in p:
        return

    coords = new("ShaderNodeTexCoord").outputs["Object"]
    offset = new("ShaderNodeVectorMath")
    offset.operation = "ADD"
    offset.inputs[1].default_value = tuple(((seed * k) % 10007) / 997 for k in (193, 787, 571))
    link(coords, offset.inputs[0])
    coords = offset.outputs[0]

    def texture(kind, scale):
        node = new(kind)
        node.inputs["Scale"].default_value = scale
        link(coords, node.inputs["Vector"])
        return node

    def vary_roughness(source, amount):
        adjust = new("ShaderNodeMapRange")
        r = spec["bsdf"]["roughness"]
        adjust.inputs["To Min"].default_value = max(0., r - amount / 2)
        adjust.inputs["To Max"].default_value = min(1., r + amount / 2)
        link(source, adjust.inputs["Value"])
        link(adjust.outputs["Result"], bsdf.inputs["Roughness"])

    if "grain_scale" in p:
        edge = texture("ShaderNodeTexVoronoi", p["grain_scale"])
        edge.feature = "DISTANCE_TO_EDGE"
        grains = texture("ShaderNodeTexVoronoi", p["grain_scale"])
        vary_roughness(grains.outputs["Color"], p["grain_variance"])
        mask = new("ShaderNodeMapRange")
        mask.inputs["From Max"].default_value = .045
        link(edge.outputs["Distance"], mask.inputs["Value"])
        height = mask.outputs["Result"]
        tint(height, p["boundary_contrast"])
    else:
        if "brush_ratio" in p:
            axis = "XYZ".index(p["brush_axis"])
            stretch = new("ShaderNodeVectorMath")
            stretch.operation = "MULTIPLY"
            stretch.inputs[1].default_value = tuple(1 / p["brush_ratio"] if i == axis else 1. for i in range(3))
            link(coords, stretch.inputs[0])
            coords = stretch.outputs[0]
            tangent = new("ShaderNodeVectorTransform")
            tangent.vector_type = "VECTOR"
            tangent.convert_from, tangent.convert_to = "OBJECT", "WORLD"
            tangent.inputs[0].default_value = tuple(float(i == axis) for i in range(3))
            link(tangent.outputs[0], bsdf.inputs["Tangent"])
        if spec["preset"] in ("porous_carbon", "active_particle"):
            cells = texture("ShaderNodeTexVoronoi", p["bump_scale"])
            relief = new("ShaderNodeMapRange")
            if spec["preset"] == "porous_carbon":
                relief.inputs["From Min"].default_value = .11
                relief.inputs["From Max"].default_value = .46
            else:
                cells.feature = "DISTANCE_TO_EDGE"
                relief.inputs["From Max"].default_value = .13
            link(cells.outputs["Distance"], relief.inputs["Value"])
            height = relief.outputs["Result"]
            tint(height, .76 if spec["preset"] == "porous_carbon" else .29)
        else:
            height = texture("ShaderNodeTexNoise", p["bump_scale"]).outputs["Fac"]
            if "brush_ratio" in p:
                vary_roughness(height, .19)
                tint(height, .12)
        if "fine_scale" in p:
            detail = texture("ShaderNodeTexNoise", p["fine_scale"])
            blend = new("ShaderNodeMath")
            blend.operation = "MULTIPLY"
            link(height, blend.inputs[0])
            link(detail.outputs["Fac"], blend.inputs[1])
            height = blend.outputs[0]
        if "roughness_variance" in p:
            vary_roughness(height, p["roughness_variance"])
    bump = new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = p["bump_strength"]
    bump.inputs["Distance"].default_value = .009 if "brush_ratio" in p else .017
    link(height, bump.inputs["Height"])
    link(bump.outputs["Normal"], bsdf.inputs["Normal"])


def _mesh_object(name, vertices, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _prism(name, xy, bottom, top):
    """Extrude a CCW footprint into a closed mesh with outward oriented caps."""
    n = len(xy)
    faces = [tuple(reversed(range(n))), tuple(range(n, 2 * n))]
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, j + n, i + n))
    return _mesh_object(name, [(x, y, z) for z in (bottom, top) for x, y in xy], faces)


def _apply_modifiers(obj, modifiers, inset=0.):
    bpy.context.view_layer.objects.active = obj
    bpy.context.view_layer.update()
    (x0, x1), (y0, y1), (z0, z1) = [(min(a), max(a)) for a in zip(*obj.bound_box)]
    x0, x1, y0, y1 = x0 - inset, x1 + inset, y0 - inset, y1 + inset
    w, d = x1 - x0, y1 - y0
    pad = max(w, d, z1 - z0) * .1
    for spec in modifiers:
        cutter = None
        if spec["type"] == "bevel":
            if not spec["width"]:
                continue
            mod = obj.modifiers.new("Edge bevel", "BEVEL")
            mod.width, mod.segments = spec["width"], spec["segments"]
            mod.limit_method = "ANGLE"
            mod.use_clamp_overlap = True
        elif spec["type"] == "cutaway":
            x = x1 - w * spec["x_frac"]
            y = y0 + d * spec["y_frac"]
            right, front = x1 + pad, y0 - pad
            if spec["mode"] == "l_cut":
                footprint = [(x, front), (right, front), (right, y), (x, y)]
            elif spec["mode"] == "step":
                footprint = [(x0 - pad, front), (right, front), (right, y), (x0 - pad, y)]
            elif spec["mode"] == "plane":
                slope = (y - y0) / (x1 - x)
                footprint = [(x - pad / slope, front), (right, front), (right, y + pad * slope)]
            else:
                raise ValueError("Unsupported cutaway mode")
            floor = z0 + spec["shelf"] if "shelf" in spec else z0 - pad
            cutter = _prism("Section tool", footprint, floor, z1 + pad)
            cutter.matrix_world = obj.matrix_world.copy()
            mod = obj.modifiers.new("Capped section", "BOOLEAN")
            mod.operation, mod.solver, mod.object = "DIFFERENCE", "EXACT", cutter
        else:
            raise ValueError("Unsupported modifier")
        try:
            if "FINISHED" not in bpy.ops.object.modifier_apply(modifier=mod.name):
                raise RuntimeError(f"Could not apply modifier to {obj.name}")
        finally:
            if cutter is not None:
                mesh = cutter.data
                bpy.data.objects.remove(cutter, do_unlink=True)
                bpy.data.meshes.remove(mesh)


def _finish(obj, spec, seed, variants=1):
    for i in range(variants):
        mat = bpy.data.materials.new(obj.name)
        delta = (i - (variants - 1) / 2) * spec["procedural"].get("grain_variance", .14)
        shade = dict(spec, base_color_rgb=[min(1., v * (1 + .25 * delta))
                                           for v in spec["base_color_rgb"]])
        shade["bsdf"] = dict(spec["bsdf"], roughness=max(0., min(1., spec["bsdf"]["roughness"] + .23 * delta)))
        _physical_material(mat, shade, seed + i)
        obj.data.materials.append(mat)


def _ceramic(name, layer, mid, seed):
    verts, faces, slots = [], [], []
    for points, triangles, variant in layer["cells"]:
        offset = len(verts)
        verts.extend((x, y, z + mid) for x, y, z in points)
        faces.extend(tuple(offset + j for j in tri) for tri in triangles)
        slots.extend([variant] * len(triangles))
    obj = _mesh_object(name, verts, faces)
    _finish(obj, layer["resolved_material"], seed, 5)
    obj.data.polygons.foreach_set("material_index", slots)
    return obj


def _porous(name, x, y, bottom, top, seed):
    """Closed height field with a solid base, a level rim and two pore sizes."""
    rng = random.Random(seed)
    n = 80
    heights = [[0.] * (n + 1) for _ in range(n + 1)]
    for _ in range(560):
        u, v = rng.uniform(1, n - 1), rng.uniform(1, n - 1)
        r = rng.choice((1.2, 2.7))
        for i in range(max(1, int(u - r)), min(n, int(u + r) + 1)):
            for j in range(max(1, int(v - r)), min(n, int(v + r) + 1)):
                pit = 1 - ((i - u) ** 2 + (j - v) ** 2) / r ** 2
                heights[i][j] = max(heights[i][j], pit)
    depth = min(.42 * (top - bottom), min(x, y) * .045)
    vertices = [(x * (2 * i / n - 1), y * (2 * j / n - 1), top - depth * heights[i][j])
                for i in range(n + 1) for j in range(n + 1)]
    stride = n + 1
    faces = []
    for i in range(n):
        for j in range(n):
            a = i * stride + j
            faces.extend(((a, a + stride, a + stride + 1), (a, a + stride + 1, a + 1)))
    rim = ([i * stride for i in range(n)] + [n * stride + j for j in range(n)]
           + [i * stride + n for i in range(n, 0, -1)] + list(range(n, 0, -1)))
    center = len(vertices)
    vertices.append((0., 0., bottom))
    vertices.extend((*vertices[k][:2], bottom) for k in rim)
    for i, k in enumerate(rim):
        j = (i + 1) % len(rim)
        a, b = center + 1 + i, center + 1 + j
        faces.extend(((a, b, rim[j], k), (center, b, a)))
    return _mesh_object(name, vertices, faces)


def _particles(name, layer, bottom, top, seed):
    import bmesh

    rng = random.Random(seed)
    unit = bmesh.new()
    bmesh.ops.create_icosphere(unit, subdivisions=4, radius=1.)
    unit.verts.index_update()
    directions = [v.co.normalized() for v in unit.verts]
    triangles = [tuple(v.index for v in face.verts) for face in unit.faces]
    unit.free()
    verts, faces, slots, centers = [], [], [], []
    for (x, y, z), radius in layer["balls"]:
        center = Vector((x, y, z + bottom))
        centers.append(center)
        offset = len(verts)
        phases = [rng.uniform(0, math.tau) for _ in range(4)]
        # A low-frequency envelope, finer fused lobes and small planar facets.
        # Normalize the actual outer radius to the ball used for rejection.
        shell = []
        for vec in directions:
            u, v, w = vec
            lobes = (math.sin(4 * u + phases[0]) * math.cos(5 * v + phases[1])
                     + .62 * math.sin(8 * w + 5 * v + phases[2])
                     + .46 * math.cos(15 * u - 10 * w + phases[3]))
            shell.append(vec * (1 + .095 * lobes + rng.uniform(-.055, .055)))
        scale = radius / max(p.length for p in shell)
        verts.extend(center + p * scale for p in shell)
        faces.extend(tuple(offset + j for j in tri) for tri in triangles)
        slots.extend([rng.randrange(5)] * len(triangles))
    obj = _mesh_object(name, verts, faces)
    _finish(obj, layer["resolved_material"], seed, 5)
    obj.data.polygons.foreach_set("material_index", slots)
    # Measure the final float32 Blender vertices, including the displacement.
    radii, z_clearances = [], []
    for i, center in enumerate(centers):
        start = i * len(directions)
        points = [obj.data.vertices[j].co for j in range(start, start + len(directions))]
        z_clearances.append(min(min(p.z - bottom, top - p.z) for p in points))
        if z_clearances[-1] <= 0:
            raise ValueError(f"Particle outside {name}")
        radii.append(max((p - center).length for p in points))
    clearance = min((a - b).length - radii[i] - radii[j]
                    for i, a in enumerate(centers) for j, b in enumerate(centers[:i]))
    if clearance < 0:
        raise ValueError(f"Overlapping particles in {name}")
    return obj, clearance, min(z_clearances)


def _scatter_instances(item):
    """Build one shared mesh, then position bounded instances in the support frame."""
    import bmesh

    params = item["params"]
    shape, oid = params["shape"], item["object_id"]
    if shape == "sphere":
        bm = bmesh.new()
        try:
            bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=12, radius=1)
            mesh = bpy.data.meshes.new(oid)
            bm.to_mesh(mesh)
        finally:
            bm.free()
        for face in mesh.polygons:
            face.use_smooth = True
    elif shape in ("octahedron", "faceted_qd", "rod"):
        sides, rad, dz = {"octahedron": (4, 1., 0.), "faceted_qd": (6, .82, .48), "rod": (10, .28, .96)}[shape]
        vertices = [(rad * math.cos(i * math.tau / sides), rad * math.sin(i * math.tau / sides), z)
                    for z in ((-dz, dz) if dz else (0.,)) for i in range(sides)]
        bottom, top = len(vertices), len(vertices) + 1
        vertices.extend(((0., 0., -1.), (0., 0., 1.)))
        faces = []
        for i in range(sides):
            j = (i + 1) % sides
            faces.append((bottom, j, i))
            if dz:
                faces.append((i, j, j + sides, i + sides))
                faces.append((top, i + sides, j + sides))
            else:
                faces.append((top, i, j))
        mesh = bpy.data.meshes.new(oid)
        mesh.from_pydata(vertices, [], faces)
    else:
        raise ValueError(f"Unsupported scatter shape {shape!r}")
    mesh.update()
    if any(v.co.length > 1.00001 for v in mesh.vertices):
        raise ValueError(f"Scatter prototype exceeds its declared bound: {oid}")
    mat = bpy.data.materials.new(oid)
    _physical_material(mat, params["material"], item["seed"])
    mesh.materials.append(mat)
    transform = item["transform"]
    model = Matrix.LocRotScale(
        Vector(transform.get("translate", (0., 0., 0.))),
        Euler(tuple(map(math.radians, transform.get("rotate_deg", (0., 0., 0.)))), "XYZ"),
        Vector(transform.get("scale", (1., 1., 1.))),
    )
    actual_clearance = math.inf
    z_limits = [min(v.co.z for v in mesh.vertices), max(v.co.z for v in mesh.vertices)]
    radii = params.get("radii", [params["radius"]] * len(params["instances"]))
    for i, ((center, yaw), radius) in enumerate(zip(params["instances"], radii, strict=True)):
        instance = bpy.data.objects.new(f"{oid}__{i:03d}", mesh)
        bpy.context.scene.collection.objects.link(instance)
        scale = Matrix.Diagonal((radius, radius, radius, 1))
        instance.matrix_world = model @ Matrix.Translation(center) @ Matrix.Rotation(yaw, 4, "Z") @ scale
        contact = center[2] + radius * z_limits[0 if params["side"] == 1 else 1]
        clearance = params["side"] * (contact - params["surface_z"])
        if clearance < -1e-7:
            raise ValueError(f"Scatter prototype intersects the support: {instance.name}")
        actual_clearance = min(actual_clearance, clearance)
    return {"count": len(params["instances"]), "min_surface_clearance": actual_clearance, "shape": shape}


def _build_native_scene(payload):
    import bmesh

    bounds, watertight, digests, volumes, counts = {}, {}, {}, {}, {}
    clearances, z_clearances, scatter = [], [], {}
    for item in payload["objects"]:
        if item["generator"] == "blender_surface_scatter":
            scatter[item["object_id"]] = _scatter_instances(item)
            continue
        if item["generator"] != "blender_layered_stack":
            raise ValueError("Unsupported native generator")
        params, transform = item["params"], item["transform"]
        oid = item["object_id"]
        layers = params["layers"]
        x, y = params["width"] / 2, params["depth"] / 2
        bottom = 0.
        for i, layer in enumerate(layers):
            top = bottom + layer["thickness"]
            lid, seed = layer["id"], item["seed"] + i
            name = f"{oid}__{lid}"
            kind = layer.get("microstructure", "dense")
            mods = layer["modifiers"]
            parts = []
            inset = 0.
            if kind == "polycrystalline":
                obj = _ceramic(name, layer, (bottom + top) / 2, seed)
                # Gaps are physical. Avoid folding tiny edges on clipped cells.
                mods = [m for m in mods if m["type"] == "cutaway"]
            else:
                if kind == "porous":
                    obj = _porous(name, x, y, bottom, top, seed)
                    mods = [m for m in mods if m["type"] == "cutaway"]
                else:
                    if kind == "particle_bed":
                        inset = min(.52 * max(r for _, r in layer["balls"]), .1 * min(x, y))
                    a, b = x - inset, y - inset
                    obj = _prism(name, [(-a, -b), (a, -b), (a, b), (-a, b)], bottom, top)
                if kind == "particle_bed":
                    bed_mods = []
                    for m in mods:
                        if m.get("mode") == "l_cut":
                            bed_mods.append(dict(m, shelf=.19 * layer["thickness"]))
                            m = dict(m, x_frac=m["x_frac"] / 2, y_frac=m["y_frac"] / 2)
                        bed_mods.append(m)
                    mods = bed_mods
                    particles, gap, z_gap = _particles(name + "__oxide", layer, bottom, top, seed)
                    parts.append(particles)
                    counts[lid] = len(layer["balls"])
                    clearances.append(gap)
                    z_clearances.append(z_gap)
                _finish(obj, layer["matrix"] if kind == "particle_bed" else layer["resolved_material"], seed)
            _apply_modifiers(obj, mods, inset)
            parts.append(obj)
            digest = hashlib.sha256()
            for part in parts:
                bm = bmesh.new()
                try:
                    bm.from_mesh(part.data)
                    volume = bm.calc_volume(signed=True)
                    if (not bm.faces or volume <= 0 or not all(v.is_manifold for v in bm.verts)
                            or not all(e.is_manifold and e.is_contiguous for e in bm.edges)):
                        raise ValueError(f"Non-watertight mesh {part.name}")
                    if part == obj:
                        zs = [v.co.z for v in bm.verts]
                        bounds[lid] = [min(zs), max(zs)]
                        volumes[lid] = volume
                        if any(not math.isclose(a, b, abs_tol=1e-6, rel_tol=1e-6)
                               for a, b in zip(bounds[lid], (bottom, top))):
                            raise ValueError(f"Section changed Z bounds for {oid}.{lid}")
                finally:
                    bm.free()
                for collection, prop, code, size in ((part.data.vertices, "co", "f", 3),
                                                     (part.data.loops, "vertex_index", "i", 1)):
                    buf = array(code, [0]) * (len(collection) * size)
                    collection.foreach_get(prop, buf)
                    digest.update(buf)
                part.location = transform.get("translate", (0., 0., 0.))
                part.rotation_euler = tuple(map(math.radians, transform.get("rotate_deg", (0., 0., 0.))))
                part.scale = transform.get("scale", (1., 1., 1.))
            digests[lid] = digest.hexdigest()
            bottom = top
        watertight[oid] = True
    return {"native_layer_bounds": bounds, "native_watertight": watertight,
            "native_layer_hashes": digests, "native_layer_volumes": volumes,
            "native_particle_counts": counts, "native_particle_clearance": min(clearances, default=None),
            "native_particle_z_clearance": min(z_clearances, default=None),
            "native_particle_bounds_ok": all(gap > 0 for gap in z_clearances),
            "native_scatter": scatter}


def render_job(job: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    res = job["resolution"]
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = int(job.get("samples", 20))
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = float(job.get("adaptive_threshold", 0.025))
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    max_bounces = int(job.get("max_bounces", 8))
    scene.cycles.max_bounces = max_bounces
    scene.cycles.transparent_max_bounces = int(job.get("transparent_max_bounces", max_bounces))
    scene.cycles.transmission_bounces = int(job.get("transmission_bounces", max_bounces))

    scene.render.resolution_x = int(res[0])
    scene.render.resolution_y = int(res[1])
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    ld = job.get("lookdev")
    if any(slot.get("preset") in ("lab_glass","quartz_tube","dispersion","liquid_film","carbon_coat","polymer_coat")
           for slot in (ld or {}).get("materials",{}).values()):
        scene.cycles.film_transparent_glass = True
        scene.cycles.film_transparent_roughness = .16
        scene.cycles.transparent_max_bounces = 8 if max_bounces <= 4 else 16
        scene.cycles.transmission_bounces = min(10, max_bounces + 2)
        # Cycles denoises the premultiplied color but leaves the stochastic
        # glass coverage untouched. Filter that pass before PNG unpremultiply.
        scene.use_nodes = True
        tree = scene.node_tree
        tree.nodes.clear()
        layers = tree.nodes.new("CompositorNodeRLayers")
        alpha = tree.nodes.new("CompositorNodeDenoise")
        alpha.use_hdr = False
        composite = tree.nodes.new("CompositorNodeComposite")
        combine = tree.nodes.new("CompositorNodeSetAlpha")
        combine.mode = "REPLACE_ALPHA"
        tree.links.new(layers.outputs["Alpha"],alpha.inputs["Image"])
        tree.links.new(layers.outputs["Image"],combine.inputs["Image"])
        tree.links.new(alpha.outputs["Image"],combine.inputs["Alpha"])
        tree.links.new(combine.outputs["Image"],composite.inputs["Image"])
    try:
        scene.view_settings.view_transform = (ld.get("view_transform") if isinstance(ld, dict) else None) or "AgX"
        scene.view_settings.look = (ld.get("look") if isinstance(ld, dict) else None) or "AgX - Medium Contrast"
    except Exception:
        scene.view_settings.view_transform = "Filmic"
    scene.view_settings.exposure = float(ld.get("exposure", 0.15)) if isinstance(ld, dict) else 0.15

    # World & lighting: legacy 3-softbox default when job["lookdev"] is absent; resolved rig otherwise
    world = bpy.data.worlds.new("SciWorld")
    scene.world = world
    world.use_nodes = True
    w_nt = world.node_tree
    bg = w_nt.nodes.get("Background")
    if bg:
        if isinstance(ld, dict) and isinstance(ld.get("world_gradient"), list) and len(ld["world_gradient"]) >= 2:
            # Procedural studio gradient dome (luminous reflections for metallic & glass PBR without flat-slab blowout)
            w_out = w_nt.nodes.get("World Output") or w_nt.nodes.new("ShaderNodeOutputWorld")
            w_nt.nodes.clear()
            w_out = w_nt.nodes.new("ShaderNodeOutputWorld")
            bg = w_nt.nodes.new("ShaderNodeBackground")
            bg.inputs["Strength"].default_value = float(ld.get("world_strength", 0.90))
            w_nt.links.new(bg.outputs["Background"], w_out.inputs["Surface"])
            tc = w_nt.nodes.new("ShaderNodeTexCoord")
            sep = w_nt.nodes.new("ShaderNodeSeparateXYZ")
            mr = w_nt.nodes.new("ShaderNodeMapRange")
            mr.inputs["From Min"].default_value = -1.0
            mr.inputs["From Max"].default_value = 1.0
            mr.inputs["To Min"].default_value = 0.0
            mr.inputs["To Max"].default_value = 1.0
            ramp = w_nt.nodes.new("ShaderNodeValToRGB")
            ramp.color_ramp.interpolation = "B_SPLINE"
            stops = ld["world_gradient"]
            ramp.color_ramp.elements[0].position = float(stops[0]["pos"])
            c0 = stops[0]["rgb"]
            ramp.color_ramp.elements[0].color = (float(c0[0]), float(c0[1]), float(c0[2]), 1.0)
            ramp.color_ramp.elements[1].position = float(stops[1]["pos"])
            c1 = stops[1]["rgb"]
            ramp.color_ramp.elements[1].color = (float(c1[0]), float(c1[1]), float(c1[2]), 1.0)
            for st_extra in stops[2:]:
                el = ramp.color_ramp.elements.new(float(st_extra["pos"]))
                ce = st_extra["rgb"]
                el.color = (float(ce[0]), float(ce[1]), float(ce[2]), 1.0)
            w_nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
            w_nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
            w_nt.links.new(mr.outputs["Result"], ramp.inputs["Fac"])
            w_nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
        elif isinstance(ld, dict):
            wc = ld.get("world_color_rgb", [0.97, 0.98, 1.0])
            bg.inputs["Color"].default_value = (float(wc[0]), float(wc[1]), float(wc[2]), 1.0)
            bg.inputs["Strength"].default_value = float(ld.get("world_strength", 0.82))
        else:
            bg.inputs["Color"].default_value = (0.97, 0.98, 1.0, 1.0)
            bg.inputs["Strength"].default_value = 0.82

    if isinstance(ld, dict) and isinstance(ld.get("lights"), list) and ld["lights"]:
        light_specs = [
            (
                str(l.get("name", f"Light{idx}")),
                tuple(float(v) for v in l["location"]),
                float(l["energy"]),
                float(l["size"]),
                float(l["size_y"]) if l.get("size_y") is not None else None,
                tuple(float(v) for v in l.get("color", [1.0, 1.0, 1.0])),
            )
            for idx, l in enumerate(ld["lights"])
        ]
    else:
        light_specs = [
            ("KeyLight", (4.5, -4.0, 5.8), 210.0, 3.0, None, (1.0, 0.99, 0.97)),
            ("FillLight", (-4.8, -2.5, 3.2), 105.0, 4.2, None, (0.93, 0.97, 1.0)),
            ("RimLight", (-1.5, 5.2, 4.6), 135.0, 2.2, None, (0.99, 0.995, 1.0)),
        ]
    if job.get("native_scene") and (ld or {}).get("rig") == "studio_dome":
        # Broad grazing reflection across rolled foil. Leave legacy GLB rigs alone.
        light_specs.append(("Overhead ribbon", (-4.8, 4.8, 5.4), .48 * light_specs[0][2],
                            6.5, 1.45, (.94, .97, 1.)))
    for name, loc, energy, size, size_y, col in light_specs:
        ldata = bpy.data.lights.new(name, type="AREA")
        ldata.energy, ldata.size, ldata.color = energy, size, col
        if size_y is not None:
            ldata.shape = "RECTANGLE"
            ldata.size_y = size_y
        lobj = bpy.data.objects.new(name, ldata)
        scene.collection.objects.link(lobj)
        if (ld or {}).get("rig") == "journal_softbox":
            view = Vector(job["camera"]["eye"]) - Vector(job["camera"]["target"])
            loc = Matrix.Rotation(math.atan2(view.y,view.x),3,"Z") @ Vector(loc)
        lobj.location = Vector(loc)
        lobj.rotation_euler = (Vector((0.0, 0.0, 0.4)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        # Keep softbox lights invisible to primary camera rays so they never clip into transparent PNG borders
        lobj.visible_camera = False

    if job.get("glb_path"):
        bpy.ops.import_scene.gltf(filepath=str(job["glb_path"]))
    elif not (job.get("native_scene") or {}).get("objects"):
        raise ValueError("Empty Blender scene")
    glb_settings = (ld or {}).get("glb_objects", {})
    if glb_settings:
        for obj in list(scene.objects):
            if obj.type == "MESH":
                settings = glb_settings.get(obj.name.partition("__")[0], {})
                if settings.get("modifiers"):
                    _apply_modifiers(obj, settings["modifiers"])
    flat_angle_deg = float(ld["flat_angle_deg"]) if (isinstance(ld, dict) and ld.get("flat_angle_deg") is not None) else None
    if flat_angle_deg is not None:
        import bmesh as _bm

        rad_thresh = math.radians(flat_angle_deg)
        for obj in bpy.data.objects:
            if obj.type == "MESH":
                bm = _bm.new()
                bm.from_mesh(obj.data)
                sharp = [e for e in bm.edges if len(e.link_faces) == 2 and e.calc_face_angle(0.0) > rad_thresh]
                if sharp:
                    _bm.ops.split_edges(bm, edges=sharp)
                bm.to_mesh(obj.data)
                bm.free()
                for poly in obj.data.polygons:
                    poly.use_smooth = True
    else:
        for obj in bpy.data.objects:
            if obj.type == "MESH":
                for poly in obj.data.polygons:
                    poly.use_smooth = True

    # Upgrade glass / translucent scientific shaders cleanly by material slot name
    for mat in bpy.data.materials:
        if not mat.use_nodes:
            continue
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            continue
        mn = mat.name.lower()
        settings = glb_settings.get(mat.name.partition("__")[0], {})
        if settings.get("external_mesh"):
            continue  # Imported materials must not trigger name-based laboratory shaders.
        prefix, _, suffix = mn.partition("__")
        slot = next((v for k, v in ((ld or {}).get("materials") or {}).items()
                     if "preset" in v and k.lower() in (mn, prefix, suffix)), None)
        physical = settings.get("part_materials", {}).get(suffix) or (slot or settings).get("resolved_material")
        if physical:
            if (ld or {}).get("rig") == "journal_softbox" and physical["preset"] == "lipid_shell":
                physical = dict(physical, bsdf=dict(physical["bsdf"], subsurface=.075, subsurface_scale=.026))
            _physical_material(mat, physical, settings.get("seed", 0))
            continue
        if "beaker_glass" in mn:
            bsdf.inputs["Base Color"].default_value = (0.95, 0.985, 1.0, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.025
            bsdf.inputs["IOR"].default_value = 1.47
            if "Transmission Weight" in bsdf.inputs:
                bsdf.inputs["Transmission Weight"].default_value = 0.95
            if "Coat Weight" in bsdf.inputs:
                bsdf.inputs["Coat Weight"].default_value = 0.55
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = 1.0
        elif "precursor_liquid" in mn:
            bsdf.inputs["Roughness"].default_value = 0.05
            bsdf.inputs["IOR"].default_value = 1.333
            if "Transmission Weight" in bsdf.inputs:
                bsdf.inputs["Transmission Weight"].default_value = 0.72
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = 1.0
        elif "electrolyte" in mn:
            # Preserve semantic Base Color imported from glTF; only upgrade optical transmission/roughness
            bsdf.inputs["Roughness"].default_value = 0.025
            bsdf.inputs["IOR"].default_value = 1.333
            if "Transmission Weight" in bsdf.inputs:
                bsdf.inputs["Transmission Weight"].default_value = 0.90
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = 0.42
        elif "outer_coating" in mn:
            bsdf.inputs["Roughness"].default_value = 0.06
            bsdf.inputs["IOR"].default_value = 1.45
            if "Transmission Weight" in bsdf.inputs:
                bsdf.inputs["Transmission Weight"].default_value = 0.80
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = 0.65
        elif "li_ions" in mn:
            bsdf.inputs["Roughness"].default_value = 0.14
            bsdf.inputs["Metallic"].default_value = 0.35
            if "Coat Weight" in bsdf.inputs:
                bsdf.inputs["Coat Weight"].default_value = 0.8

        # Phase 7 Lookdev upgrades (only active when job["lookdev"] is explicitly provided)
        if isinstance(ld, dict):
            mdefs = ld.get("material_defaults") or {}
            mat_overrides = ld.get("materials") or {}
            is_optical_glass = any(k in mn for k in ("beaker_glass", "precursor_liquid", "electrolyte", "outer_coating"))
            # Match override by exact slot name, object_id prefix (before __), or substring
            matched_ov = None
            prefix = mn.split("__", 1)[0] if "__" in mn else ""
            for ov_k, ov_v in mat_overrides.items():
                ok_low = str(ov_k).lower()
                if ok_low == mn or (prefix and ok_low == prefix) or ok_low in mn:
                    matched_ov = ov_v
                    break

            r_bias = float(mdefs.get("roughness_bias", 0.0))
            if not is_optical_glass and r_bias != 0.0:
                cur_r = float(bsdf.inputs["Roughness"].default_value)
                bsdf.inputs["Roughness"].default_value = max(0.02, min(0.98, cur_r + r_bias))

            sss_w = float(mdefs.get("subsurface_weight", 0.0))
            if not is_optical_glass and sss_w > 0.0 and "Subsurface Weight" in bsdf.inputs:
                bsdf.inputs["Subsurface Weight"].default_value = sss_w
                if "Subsurface Scale" in bsdf.inputs:
                    bsdf.inputs["Subsurface Scale"].default_value = 0.06

            coat_w = float(mdefs.get("coat_weight", 0.0))
            if not is_optical_glass and coat_w > 0.0 and "Coat Weight" in bsdf.inputs:
                bsdf.inputs["Coat Weight"].default_value = max(float(bsdf.inputs["Coat Weight"].default_value), coat_w)

            bump_s = float(mdefs.get("bump_strength", 0.0))
            bump_scale = float(mdefs.get("bump_scale", 18.0))
            rim_s = float(mdefs.get("rim_sheen", 0.0))

            if isinstance(matched_ov, dict):
                if matched_ov.get("roughness") is not None:
                    bsdf.inputs["Roughness"].default_value = float(matched_ov["roughness"])
                if matched_ov.get("metallic") is not None:
                    bsdf.inputs["Metallic"].default_value = float(matched_ov["metallic"])
                if matched_ov.get("subsurface") is not None and "Subsurface Weight" in bsdf.inputs:
                    bsdf.inputs["Subsurface Weight"].default_value = float(matched_ov["subsurface"])
                if matched_ov.get("transmission") is not None and "Transmission Weight" in bsdf.inputs:
                    bsdf.inputs["Transmission Weight"].default_value = float(matched_ov["transmission"])
                if matched_ov.get("coat") is not None and "Coat Weight" in bsdf.inputs:
                    bsdf.inputs["Coat Weight"].default_value = float(matched_ov["coat"])
                if matched_ov.get("ior") is not None and "IOR" in bsdf.inputs:
                    bsdf.inputs["IOR"].default_value = float(matched_ov["ior"])
                if matched_ov.get("bump_strength") is not None:
                    bump_s = float(matched_ov["bump_strength"])

            nodes = mat.node_tree.nodes
            links = mat.node_tree.links
            # Procedural micro-bump (tactile scientific surface, never plastic-smooth)
            if not is_optical_glass and bump_s > 1e-4:
                tex_coord = nodes.new("ShaderNodeTexCoord")
                noise = nodes.new("ShaderNodeTexNoise")
                noise.inputs["Scale"].default_value = bump_scale
                noise.inputs["Detail"].default_value = 4.0
                noise.inputs["Roughness"].default_value = 0.58
                bump = nodes.new("ShaderNodeBump")
                bump.inputs["Strength"].default_value = bump_s
                bump.inputs["Distance"].default_value = 0.025
                coords = tex_coord.outputs["Object"]
                ratio = float((matched_ov or {}).get("brush_ratio") or 1.0)
                if ratio > 1.0:
                    # Elongate the noise along local X, preserving object-space registration.
                    stretch = nodes.new("ShaderNodeVectorMath")
                    stretch.operation = "MULTIPLY"
                    stretch.inputs[1].default_value = (1.6 / ratio, 1.6, 1.6)
                    links.new(coords, stretch.inputs[0])
                    coords = stretch.outputs[0]
                links.new(coords, noise.inputs["Vector"])
                links.new(noise.outputs["Fac"], bump.inputs["Height"])
                links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

            # Fresnel grazing-angle rim sheen (classic Nature/Cell biological & nanoscale depth cue)
            if not is_optical_glass and rim_s > 1e-4 and not bsdf.inputs["Base Color"].is_linked:
                base_col = tuple(bsdf.inputs["Base Color"].default_value)
                rim_col = (
                    min(1.0, base_col[0] * 0.45 + 0.55),
                    min(1.0, base_col[1] * 0.45 + 0.55),
                    min(1.0, base_col[2] * 0.45 + 0.55),
                    1.0,
                )
                lw = nodes.new("ShaderNodeLayerWeight")
                lw.inputs["Blend"].default_value = 0.28
                mix_c = nodes.new("ShaderNodeMix")
                mix_c.data_type = "RGBA"
                mix_c.clamp_factor = True
                math_mul = nodes.new("ShaderNodeMath")
                math_mul.operation = "MULTIPLY"
                math_mul.inputs[1].default_value = rim_s
                mix_c.inputs[6].default_value = base_col
                mix_c.inputs[7].default_value = rim_col
                links.new(lw.outputs["Facing"], math_mul.inputs[0])
                links.new(math_mul.outputs["Value"], mix_c.inputs[0])
                links.new(mix_c.outputs[2], bsdf.inputs["Base Color"])

    native_meta = _build_native_scene(job["native_scene"]) if job.get("native_scene") else {}

    if (ld or {}).get("section_bevel"):
        for obj in scene.objects:
            if obj.type == "MESH" and any(mat and mat.name.partition("__")[2] in ("matrix","cladding")
                                          for mat in obj.data.materials):
                bevel = obj.modifiers.new("Section highlight", "BEVEL")
                bevel.limit_method = "ANGLE"
                bevel.angle_limit = math.radians(44)
                bevel.width = ld["section_bevel"]
                bevel.segments = 2
                bevel.use_clamp_overlap = True

    if (ld or {}).get("ground_shadow"):
        bpy.context.view_layer.update()
        corners = [o.matrix_world @ Vector(p) for o in scene.objects if o.type == "MESH" and not o.hide_render
                   for p in o.bound_box]
        cx, cy = [(min(axis)+max(axis))/2 for axis in list(zip(*corners))[:2]]
        radius = max(math.hypot(p.x-cx,p.y-cy) for p in corners)
        bpy.ops.mesh.primitive_circle_add(vertices=96, radius=2.6*radius, fill_type="NGON",
                                          location=(cx, cy, min(p.z for p in corners)-.002))
        ground = bpy.context.active_object
        ground.name = "Journal contact shadow"
        ground.is_shadow_catcher = True
        mat = bpy.data.materials.new("White matte receiver")
        mat.use_nodes = True
        tree = mat.node_tree
        diffuse = tree.nodes.new("ShaderNodeBsdfDiffuse")
        diffuse.inputs["Color"].default_value = (1.,1.,1.,1.)
        tree.links.new(diffuse.outputs[0], tree.nodes.get("Material Output").inputs["Surface"])
        ground.data.materials.append(mat)
        # Isolate the Cycles catcher pass. Soften only the shadow, preserving
        # the subject's original coverage, including glass and fine ligands.
        scene.view_layers[0].cycles.use_pass_shadow_catcher = True
        if not scene.use_nodes:
            scene.use_nodes = True
            scene.node_tree.nodes.clear()
            tree = scene.node_tree
            layers = tree.nodes.new("CompositorNodeRLayers")
            composite = tree.nodes.new("CompositorNodeComposite")
            subject = layers.outputs["Image"]
        else:
            subject = combine.outputs["Image"]
        tree = scene.node_tree
        link = tree.links.new
        blur = tree.nodes.new("CompositorNodeBlur")
        blur.filter_type = "GAUSS"
        blur.size_x = blur.size_y = max(2, round(min(res)*.009))
        link(layers.outputs["Shadow Catcher"],blur.inputs[0])
        luminance = tree.nodes.new("CompositorNodeRGBToBW")
        link(blur.outputs[0],luminance.inputs[0])
        opacity = tree.nodes.new("CompositorNodeMapRange")
        opacity.use_clamp = True
        for idx, v in enumerate((.32, .975, .31, 0.),1):
            opacity.inputs[idx].default_value = v
        link(luminance.outputs[0],opacity.inputs[0])
        mask = tree.nodes.new("CompositorNodeEllipseMask")
        mask.mask_width, mask.mask_height = .95, .95*res[1]/res[0]
        mask.inputs["Value"].default_value = 1.
        feather = tree.nodes.new("CompositorNodeBlur")
        feather.filter_type = "GAUSS"
        feather.size_x = feather.size_y = round(min(res)*.09)
        link(mask.outputs[0],feather.inputs[0])
        blend = tree.nodes.new("CompositorNodeMath")
        blend.operation = "MULTIPLY"
        link(opacity.outputs[0],blend.inputs[0])
        link(feather.outputs[0],blend.inputs[1])
        shadow = tree.nodes.new("CompositorNodeSetAlpha")
        shadow.inputs[0].default_value = (.018,.028,.048,1.)
        link(blend.outputs[0],shadow.inputs[1])
        over = tree.nodes.new("CompositorNodeAlphaOver")
        link(shadow.outputs[0],over.inputs[1])
        link(subject,over.inputs[2])
        link(over.outputs[0],composite.inputs[0])
    elif job.get("shadow_catcher_z") is not None:
        center_x = center_y = 0.
        radius = 1.55
        if native_meta:
            bpy.context.view_layer.update()
            corners = [o.matrix_world @ Vector(p) for o in scene.objects if o.type == "MESH"
                       for p in o.bound_box]
            center_x, center_y = [(min(axis) + max(axis)) / 2 for axis in list(zip(*corners))[:2]]
            radius = 1.26 * max(math.hypot(p.x - center_x, p.y - center_y) for p in corners)
        bpy.ops.mesh.primitive_circle_add(
            vertices=64, radius=radius * 2 if native_meta else radius, fill_type="NGON",
            location=(center_x, center_y, float(job["shadow_catcher_z"]))
        )
        ground = bpy.context.active_object
        if native_meta:
            # Ray-traced finite-range contact shadow. Beyond AO distance the
            # ground transmits 100%, including at its physical perimeter.
            mat = bpy.data.materials.new("Contact shadow")
            mat.use_nodes = True
            tree = mat.node_tree
            tree.nodes.clear()
            ao = tree.nodes.new("ShaderNodeAmbientOcclusion")
            ao.inputs["Distance"].default_value = radius * .36
            ao.samples = 12
            ramp = tree.nodes.new("ShaderNodeMapRange")
            ramp.inputs["To Min"].default_value = .44
            tree.links.new(ao.outputs["AO"], ramp.inputs["Value"])
            transparent = tree.nodes.new("ShaderNodeBsdfTransparent")
            tree.links.new(ramp.outputs["Result"], transparent.inputs["Color"])
            output = tree.nodes.new("ShaderNodeOutputMaterial")
            tree.links.new(transparent.outputs[0], output.inputs["Surface"])
            ground.data.materials.append(mat)
            ground.visible_shadow = ground.visible_glossy = ground.visible_diffuse = False
        else:
            ground.is_shadow_catcher = True

    cam = job["camera"]
    cam_data = bpy.data.cameras.new("SciCam")
    cam_obj = bpy.data.objects.new("SciCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj
    cam_obj.location = Vector(cam["eye"])
    cam_obj.rotation_euler = (Vector(cam["target"]) - Vector(cam["eye"])).to_track_quat("-Z", "Y").to_euler()
    cam_data.sensor_fit = "VERTICAL"
    cam_data.sensor_height = 24.0
    if cam.get("projection") == "orthographic":
        cam_data.type = "ORTHO"
        dist_et = max(1e-4, (Vector(cam["target"]) - Vector(cam["eye"])).length)
        ortho_h = 2.0 * dist_et * math.tan(math.radians(float(cam.get("fov_deg", 32.0))) * 0.5)
        aspect = float(res[0]) / max(1.0, float(res[1]))
        cam_data.ortho_scale = ortho_h * max(1.0, aspect)
    else:
        cam_data.type = "PERSP"
        cam_data.lens = 24.0 / (2.0 * math.tan(math.radians(float(cam.get("fov_deg", 32.0))) * 0.5))

    probes: Dict[str, Any] = {}
    if job.get("probe_points_3d"):
        bpy.context.view_layer.update()
        for k, pt in job["probe_points_3d"].items():
            co = world_to_camera_view(scene, cam_obj, Vector(pt))
            probes[k] = [round(float(co.x), 5), round(float(1.0 - co.y), 5), round(float(co.z), 5)]
        if job.get("probe_out_json"):
            Path(job["probe_out_json"]).write_text(json.dumps(probes, indent=2), encoding="utf-8")

    overlay_visibility: Dict[str, List[bool]] = {}
    if job.get("overlay_ray_probes"):
        ground_obj = next(
            (o for o in scene.objects if o.type == "MESH" and (o.is_shadow_catcher or any(m and m.name == "Contact shadow" for m in o.data.materials))),
            None,
        )
        if ground_obj is not None:
            ground_obj.hide_viewport = True
        bpy.context.view_layer.update()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        cam_loc = cam_obj.location.copy()
        cam_fwd = (Vector(cam["target"]) - cam_loc).normalized()

        def _is_transparent_obj(hit_obj) -> bool:
            if hit_obj is None or hit_obj.type != "MESH":
                return False
            for m in hit_obj.data.materials:
                if m and m.use_nodes:
                    bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
                    if bsdf is not None:
                        tw = bsdf.inputs.get("Transmission Weight")
                        al = bsdf.inputs.get("Alpha")
                        if (tw is not None and float(tw.default_value) > 0.15) or (al is not None and float(al.default_value) < 0.85):
                            return True
            return False

        try:
            for oid, pts in job["overlay_ray_probes"].items():
                vis_list: List[bool] = []
                for pt in pts:
                    target_v = Vector(pt)
                    if cam_data.type == "ORTHO":
                        depth_along = (target_v - cam_loc).dot(cam_fwd)
                        if depth_along <= 1e-4:
                            vis_list.append(False)
                            continue
                        ray_origin = target_v - cam_fwd * depth_along
                        ray_dir = cam_fwd
                        total_dist = depth_along
                    else:
                        vec = target_v - cam_loc
                        total_dist = vec.length
                        if total_dist <= 1e-4:
                            vis_list.append(True)
                            continue
                        ray_origin = cam_loc.copy()
                        ray_dir = vec / total_dist

                    cur_origin = ray_origin
                    rem_dist = total_dist - 2e-3
                    is_vis = True
                    for _ in range(8):
                        if rem_dist <= 1e-4:
                            break
                        hit, hit_loc, _norm, _idx, hit_obj, _mat = scene.ray_cast(depsgraph, cur_origin, ray_dir, distance=rem_dist)
                        if not hit:
                            break
                        if _is_transparent_obj(hit_obj):
                            step = (hit_loc - cur_origin).length + 1e-3
                            cur_origin = cur_origin + ray_dir * step
                            rem_dist -= step
                            continue
                        is_vis = False
                        break
                    vis_list.append(is_vis)
                overlay_visibility[oid] = vis_list
        finally:
            if ground_obj is not None:
                ground_obj.hide_viewport = False
                bpy.context.view_layer.update()

    if job.get("save_blend"):
        bpy.ops.wm.save_as_mainfile(filepath=str(job["save_blend"]))

    scene.render.filepath = str(job["out_png"])
    bpy.ops.render.render(write_still=True)
    return {
        "ok": True,
        **native_meta,
        "probe_uvs": probes,
        **({"overlay_visibility": overlay_visibility} if overlay_visibility else {}),
        "render_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "blender_version": bpy.app.version_string,
    }


def serve_loop() -> None:
    """Persistent NDJSON Cycles worker loop (avoids repeated Blender/bpy cold-start overhead)."""
    sys.stdout.write(f"\n{READY_SENTINEL} {bpy.app.version_string}\n")
    sys.stdout.flush()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req_id = "unknown"
        reply_path = None
        try:
            req = json.loads(line)
            req_id = str(req.get("id", "unknown"))
            cmd = str(req.get("cmd", "render"))
            reply_path = req.get("reply_json")
            if cmd == "ping":
                payload = {"ok": True, "blender_version": bpy.app.version_string}
            elif cmd == "shutdown":
                payload = {"ok": True}
                if reply_path:
                    Path(reply_path).write_text(json.dumps(payload), encoding="utf-8")
                sys.stdout.write(f"\n{REPLY_SENTINEL} {req_id} ok\n")
                sys.stdout.flush()
                return
            elif cmd == "render":
                payload = render_job(req["job"])
            else:
                payload = {"ok": False, "error": f"Unknown worker command: {cmd!r}"}
            if reply_path:
                tmp_rp = Path(str(reply_path) + ".tmp")
                tmp_rp.write_text(json.dumps(payload), encoding="utf-8")
                os.replace(str(tmp_rp), str(reply_path))
            status_tag = "ok" if payload.get("ok") else "err"
            sys.stdout.write(f"\n{REPLY_SENTINEL} {req_id} {status_tag}\n")
            sys.stdout.flush()
        except Exception as exc:
            err_payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            if reply_path:
                try:
                    tmp_rp = Path(str(reply_path) + ".tmp")
                    tmp_rp.write_text(json.dumps(err_payload), encoding="utf-8")
                    os.replace(str(tmp_rp), str(reply_path))
                except Exception:
                    pass
            sys.stdout.write(f"\n{REPLY_SENTINEL} {req_id} err\n")
            sys.stdout.flush()


def main() -> None:
    argv = sys.argv
    if "--" not in argv:
        raise RuntimeError("Expected `-- <job.json>` or `-- --serve`")
    tail = argv[argv.index("--") + 1 :]
    if not tail:
        raise RuntimeError("Expected `<job.json>` or `--serve` after `--`")
    if tail[0] == "--serve":
        serve_loop()
        return
    job = json.loads(Path(tail[0]).read_text(encoding="utf-8"))
    reply = render_job(job)
    if job.get("reply_json"):
        Path(job["reply_json"]).write_text(json.dumps(reply), encoding="utf-8")


if __name__ == "__main__":
    main()
