"""Blender 4.3.2 Cycles AgX 3D scientific scenes for Garnet LLZO Battery Showcase (v2 polished).

Generates three high-contrast RGBA publication renders with matched studio lighting:
  1. bare_llzo_3d.png        (1200x1000) Uncoated Li | LLZO cutaway with voids & GB-locked dendrite
  2. engineered_llzo_3d.png  (1200x1000) Conformal Li3N/Ag GB-engineered cutaway + smooth Li+ flux
  3. garnet_cage_3d.png      (840x840)   Cubic garnet Li7La3Zr2O12 polyhedral cage + 3D Li+ loop
"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Vector

OUT_DIR = Path(__file__).resolve().parent
SAMPLES = 48
ONLY = None
for arg in sys.argv:
    if arg.startswith("--samples="):
        SAMPLES = int(arg.split("=", 1)[1])
    elif arg.startswith("--only="):
        ONLY = arg.split("=", 1)[1]


# ---------------------------------------------------------------------------
# 1. Studio Setup (Cycles + AgX + 3-point softbox lighting)
# ---------------------------------------------------------------------------

def init_studio():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.compression = 15
    scene.render.film_transparent = True

    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 8
    scene.cycles.diffuse_bounces = 4
    scene.cycles.glossy_bounces = 4
    scene.cycles.transmission_bounces = 8
    scene.cycles.transparent_max_bounces = 10
    scene.cycles.adaptive_threshold = 0.018
    scene.cycles.seed = 4103

    prefs = bpy.context.preferences.addons["cycles"].preferences
    device_used = "CPU"
    for api in ("OPTIX", "CUDA", "HIP", "METAL"):
        try:
            prefs.compute_device_type = api
            prefs.get_devices()
            if any(d.type == api for d in prefs.devices):
                for d in prefs.devices:
                    d.use = d.type == api
                scene.cycles.device = "GPU"
                device_used = api
                break
        except TypeError:
            continue
    print(f"[LLZO Studio] Cycles device={device_used}, samples={SAMPLES}", flush=True)

    # Balanced cool-neutral studio environment (preserves brushed silver gradient against white page)
    world = bpy.data.worlds.new("LLZO_Studio")
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.62, 0.68, 0.76, 1.0)
        bg.inputs["Strength"].default_value = 0.52
    scene.world = world

    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = 0.04

    # 3-point softbox rig angled to give metallic sheen WITHOUT blowing out flat top faces to white
    lights = [
        ("KeyLight", (-6.2, -7.2, 7.6), 5.2, 980.0, (1.00, 0.96, 0.90)),
        ("FillLight", (6.8, -3.5, 4.6), 4.6, 560.0, (0.76, 0.89, 1.00)),
        ("RimLight", (-2.8, 7.2, 5.4), 3.4, 720.0, (0.94, 0.98, 1.00)),
        ("BounceLight", (1.4, -5.8, -4.0), 5.0, 210.0, (0.86, 0.91, 0.97)),
    ]
    for name, loc, size, energy, rgb in lights:
        bpy.ops.object.light_add(type="AREA", location=loc)
        ob = bpy.context.object
        ob.name = name
        ob.data.energy = energy
        ob.data.size = size
        ob.data.shape = "DISK"
        ob.data.color = rgb
        aim(ob, (0.0, 0.0, 0.0))

    bpy.ops.object.camera_add()
    cam = scene.camera = bpy.context.object
    cam.name = "StudioCamera"
    cam.data.type = "ORTHO"
    return scene, cam


def aim(obj, target):
    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def clear_scene_geometry():
    for obj in list(bpy.context.scene.objects):
        if obj.type in ("MESH", "CURVE"):
            bpy.data.objects.remove(obj, do_unlink=True)
    for mesh in list(bpy.data.meshes):
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    for curve in list(bpy.data.curves):
        if curve.users == 0:
            bpy.data.curves.remove(curve)


# ---------------------------------------------------------------------------
# 2. PBR Materials (sRGB-tuned for AgX Medium High Contrast)
# ---------------------------------------------------------------------------

def srgb_to_lin(rgb):
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)


def make_material(
    name,
    srgb,
    *,
    metallic=0.0,
    roughness=0.32,
    coat=0.22,
    transmission=0.0,
    ior=1.48,
    alpha=1.0,
    subsurface=0.0,
    emission_srgb=None,
    emission_strength=0.0,
    brushed=False,
    ceramic_grain=False,
):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bs = nt.nodes.get("Principled BSDF")
    lin = srgb_to_lin(srgb)
    bs.inputs["Base Color"].default_value = (*lin, 1.0)
    bs.inputs["Metallic"].default_value = metallic
    bs.inputs["Roughness"].default_value = roughness
    bs.inputs["Coat Weight"].default_value = coat
    bs.inputs["Transmission Weight"].default_value = transmission
    bs.inputs["IOR"].default_value = ior
    bs.inputs["Alpha"].default_value = alpha
    if subsurface > 0.0 and "Subsurface Weight" in bs.inputs:
        bs.inputs["Subsurface Weight"].default_value = subsurface
        if "Subsurface Scale" in bs.inputs:
            bs.inputs["Subsurface Scale"].default_value = 0.075
    if emission_strength > 0.0:
        elin = srgb_to_lin(emission_srgb if emission_srgb is not None else srgb)
        bs.inputs["Emission Color"].default_value = (*elin, 1.0)
        bs.inputs["Emission Strength"].default_value = emission_strength

    if brushed:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (1.5, 28.0, 28.0)
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 10.0
        noise.inputs["Detail"].default_value = 6.0
        noise.inputs["Roughness"].default_value = 0.55
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.065
        bump.inputs["Distance"].default_value = 0.015
        nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bs.inputs["Normal"])

    if ceramic_grain:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 20.0
        noise.inputs["Detail"].default_value = 5.0
        noise.inputs["Roughness"].default_value = 0.65
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.038
        bump.inputs["Distance"].default_value = 0.008
        nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bs.inputs["Normal"])

    return mat


# ---------------------------------------------------------------------------
# 3. Exact 3D Voronoi Polyhedron Generator & Front GB Graph Extractor
# ---------------------------------------------------------------------------

def box_faces(x0, x1, y0, y1, z0, z1):
    p000 = Vector((x0, y0, z0))
    p100 = Vector((x1, y0, z0))
    p110 = Vector((x1, y1, z0))
    p010 = Vector((x0, y1, z0))
    p001 = Vector((x0, y0, z1))
    p101 = Vector((x1, y0, z1))
    p111 = Vector((x1, y1, z1))
    p011 = Vector((x0, y1, z1))
    return [
        [p000, p010, p110, p100],
        [p001, p101, p111, p011],
        [p000, p100, p101, p001],
        [p010, p011, p111, p110],
        [p000, p001, p011, p010],
        [p100, p110, p111, p101],
    ]


def clip_polyhedron(faces, plane_pt: Vector, plane_normal: Vector, eps: float = 1e-6):
    n = plane_normal.normalized()
    new_faces = []
    cap_pts = []

    for face in faces:
        dists = [(v - plane_pt).dot(n) for v in face]
        if all(d > eps for d in dists):
            continue
        if all(d <= eps for d in dists):
            new_faces.append(face)
            for v, d in zip(face, dists):
                if abs(d) <= 1e-4:
                    cap_pts.append(v.copy())
            continue

        clipped = []
        m = len(face)
        for i in range(m):
            a, b = face[i], face[(i + 1) % m]
            da, db = dists[i], dists[(i + 1) % m]
            a_in = da <= eps
            b_in = db <= eps
            if a_in:
                clipped.append(a.copy())
            if a_in != b_in:
                t = da / (da - db)
                inter = a.lerp(b, t)
                clipped.append(inter)
                cap_pts.append(inter.copy())

        clean = []
        for pt in clipped:
            if not clean or (pt - clean[-1]).length > 1e-5:
                clean.append(pt)
        if len(clean) >= 2 and (clean[0] - clean[-1]).length <= 1e-5:
            clean.pop()
        if len(clean) >= 3:
            new_faces.append(clean)

    uniq = []
    for pt in cap_pts:
        if all((pt - q).length > 1e-4 for q in uniq):
            uniq.append(pt)
    if len(uniq) >= 3:
        center = sum(uniq, Vector((0, 0, 0))) / len(uniq)
        ref = Vector((1, 0, 0)) if abs(n.x) < 0.85 else Vector((0, 1, 0))
        u = n.cross(ref).normalized()
        v = n.cross(u).normalized()
        uniq.sort(key=lambda p: math.atan2((p - center).dot(v), (p - center).dot(u)))
        new_faces.append(uniq)

    return new_faces


def build_voronoi_grain_object(name, faces, mat, bevel_width=0.042):
    verts = []
    poly_indices = []
    for face in faces:
        idxs = []
        for pt in face:
            found = None
            for i, v in enumerate(verts):
                if (pt - v).length < 1e-4:
                    found = i
                    break
            if found is None:
                found = len(verts)
                verts.append(pt)
            if not idxs or idxs[-1] != found:
                idxs.append(found)
        if len(idxs) >= 2 and idxs[0] == idxs[-1]:
            idxs.pop()
        if len(idxs) >= 3:
            poly_indices.append(idxs)

    if len(poly_indices) < 4:
        return None

    mesh_data = bpy.data.meshes.new(name)
    mesh_data.from_pydata([tuple(v) for v in verts], [], poly_indices)
    mesh_data.update()

    bm = bmesh.new()
    bm.from_mesh(mesh_data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh_data)
    bm.free()

    obj = bpy.data.objects.new(name, mesh_data)
    bpy.context.scene.collection.objects.link(obj)
    obj.data.materials.append(mat)
    for p in obj.data.polygons:
        p.use_smooth = True

    bev = obj.modifiers.new("Bevel", "BEVEL")
    bev.width = bevel_width
    bev.segments = 3
    bev.limit_method = "ANGLE"
    bev.angle_limit = math.radians(22.0)
    bev.harden_normals = True
    bev.use_clamp_overlap = True

    wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    wn.keep_sharp = False
    return obj


def generate_llzo_seeds():
    """Curated 3D seeds with natural organic staggering on BOTH front and right cutaway faces."""
    front = [
        # Top tier (Z ~ 0.14)
        (-1.62, -0.96, 0.15),
        (-0.74, -1.04, 0.17),
        (0.20, -1.02, 0.13),
        (1.06, -0.98, 0.16),
        (1.78, -0.96, 0.10),
        # Upper-mid tier (Z ~ -0.45)
        (-1.78, -0.98, -0.49),
        (-1.05, -1.02, -0.44),
        (-0.18, -1.06, -0.46),
        (0.68, -1.00, -0.42),
        (1.52, -0.96, -0.47),
        # Lower-mid tier (Z ~ -1.06)
        (-1.46, -0.98, -1.08),
        (-0.62, -1.04, -1.02),
        (0.24, -1.02, -1.08),
        (1.12, -0.98, -1.02),
        (1.82, -0.96, -1.10),
        # Bottom tier (Z ~ -1.52)
        (-1.76, -0.96, -1.54),
        (-0.98, -1.00, -1.52),
        (-0.14, -1.00, -1.54),
        (0.76, -0.98, -1.50),
        (1.58, -0.96, -1.52),
    ]
    # Staggered mid & back layers (varied Z so right face has rich organic sintered polyhedra!)
    mid = [
        (-1.55, -0.05, 0.18), (-0.52, 0.04, 0.24), (0.48, -0.08, 0.10), (1.62, 0.08, -0.08),
        (-1.68, 0.02, -0.58), (-0.75, -0.06, -0.48), (0.28, 0.06, -0.60), (1.44, -0.10, -0.78),
        (-1.40, -0.04, -1.28), (-0.38, 0.05, -1.22), (0.64, -0.06, -1.30), (1.66, 0.06, -1.42),
    ]
    back = [
        (-1.45, 0.96, 0.08), (-0.42, 0.92, 0.18), (0.58, 0.98, 0.14), (1.58, 0.92, 0.22),
        (-1.55, 0.95, -0.62), (-0.55, 0.98, -0.50), (0.50, 0.92, -0.56), (1.58, 0.98, -0.46),
        (-1.48, 0.96, -1.32), (-0.45, 0.94, -1.24), (0.55, 0.98, -1.30), (1.54, 0.92, -1.20),
    ]
    return [Vector(p) for p in (front + mid + back)]


def extract_front_gb_graph(seeds, x0, x1, y0, y1, z0, z1):
    """Extract exact zero-gap front-face Voronoi grain-boundary edges (Y == y0) for exact dendrite routing."""
    nodes = []
    edges = set()

    def get_node(xz):
        for i, p in enumerate(nodes):
            if math.hypot(p[0] - xz[0], p[1] - xz[1]) < 0.025:
                return i
        nodes.append(xz)
        return len(nodes) - 1

    for idx, pi in enumerate(seeds):
        faces = box_faces(x0, x1, y0, y1, z0, z1)
        for jdx, pj in enumerate(seeds):
            if idx == jdx:
                continue
            diff = pj - pi
            dist = diff.length
            if dist > 2.35:
                continue
            n = diff / dist
            mid = 0.5 * (pi + pj)
            faces = clip_polyhedron(faces, mid, n)
            if len(faces) < 4:
                break
        # Find front face (all vertices at y ~= y0)
        for face in faces:
            if all(abs(v.y - y0) < 1e-3 for v in face):
                m = len(face)
                for k in range(m):
                    a, b = face[k], face[(k + 1) % m]
                    # Skip outer pellet boundary edges
                    on_outer = (
                        (abs(a.x - x0) < 1e-3 and abs(b.x - x0) < 1e-3)
                        or (abs(a.x - x1) < 1e-3 and abs(b.x - x1) < 1e-3)
                        or (abs(a.z - z0) < 1e-3 and abs(b.z - z0) < 1e-3)
                        or (abs(a.z - z1) < 1e-3 and abs(b.z - z1) < 1e-3)
                    )
                    if on_outer:
                        continue
                    ia, ib = get_node((a.x, a.z)), get_node((b.x, b.z))
                    if ia != ib:
                        edges.add((min(ia, ib), max(ia, ib)))

    adj = {i: set() for i in range(len(nodes))}
    for a, b in edges:
        adj[a].add(b)
        adj[b].add(a)
    return nodes, adj


def trace_gb_path(nodes, adj, start_xz, target_waypoints_xz):
    """Find shortest path along the actual Voronoi grain-boundary graph visiting waypoints."""
    def nearest(xz):
        return min(range(len(nodes)), key=lambda i: math.hypot(nodes[i][0] - xz[0], nodes[i][1] - xz[1]))

    def bfs_shortest(src, dst):
        from collections import deque
        q = deque([(src, [src])])
        seen = {src}
        while q:
            cur, path = q.popleft()
            if cur == dst:
                return path
            for nxt in sorted(adj[cur], key=lambda k: math.hypot(nodes[k][0] - nodes[dst][0], nodes[k][1] - nodes[dst][1])):
                if nxt not in seen:
                    seen.add(nxt)
                    q.append((nxt, path + [nxt]))
        return [src, dst]

    full = [nearest(start_xz)]
    for wp in target_waypoints_xz:
        seg = bfs_shortest(full[-1], nearest(wp))
        full.extend(seg[1:])
    return [nodes[i] for i in full]


# ---------------------------------------------------------------------------
# 4. Geometry Primitives
# ---------------------------------------------------------------------------

def add_tapered_tube(name, points_radii, mat, resolution=6):
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = 1.0
    curve.bevel_resolution = resolution
    curve.use_fill_caps = True
    spline = curve.splines.new("POLY")
    spline.points.add(len(points_radii) - 1)
    for sp, (pt, r) in zip(spline.points, points_radii):
        sp.co = (pt[0], pt[1], pt[2], 1.0)
        sp.radius = r
    obj = bpy.data.objects.new(name, curve)
    bpy.context.scene.collection.objects.link(obj)
    curve.materials.append(mat)
    return obj


def add_smooth_tube(name, points, radius, mat, resolution=6, cyclic=False):
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = radius
    curve.bevel_resolution = resolution
    curve.use_fill_caps = True
    spline = curve.splines.new("NURBS")
    spline.points.add(len(points) - 1)
    for sp, pt in zip(spline.points, points):
        sp.co = (pt[0], pt[1], pt[2], 1.0)
    if cyclic:
        spline.use_cyclic_u = True
    else:
        spline.use_endpoint_u = True
    spline.order_u = min(4, len(points))
    obj = bpy.data.objects.new(name, curve)
    bpy.context.scene.collection.objects.link(obj)
    curve.materials.append(mat)
    return obj


def add_sphere(name, loc, radius, mat, segs=32, rings=20):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segs, ring_count=rings, radius=radius, location=loc)
    obj = bpy.context.object
    obj.name = name
    obj.data.materials.append(mat)
    for p in obj.data.polygons:
        p.use_smooth = True
    return obj


def add_cone_arrow(name, loc, direction, radius, height, mat):
    bpy.ops.mesh.primitive_cone_add(vertices=20, radius1=radius, radius2=0.0, depth=height, location=loc)
    obj = bpy.context.object
    obj.name = name
    obj.rotation_euler = Vector(direction).normalized().to_track_quat("Z", "Y").to_euler()
    obj.data.materials.append(mat)
    for p in obj.data.polygons:
        p.use_smooth = True
    return obj


def add_li_anode_slab(name, x0, x1, y0, y1, z0, z1, mat, voids=None):
    nx, ny, nz = 56, 22, 6
    verts = []
    for k in range(nz + 1):
        fz = k / nz
        for j in range(ny + 1):
            fy = j / ny
            y = y0 + (y1 - y0) * fy
            for i in range(nx + 1):
                fx = i / nx
                x = x0 + (x1 - x0) * fx
                z_bot = z0
                if voids:
                    for vx, vy, rx, ry, depth in voids:
                        r2 = ((x - vx) / rx) ** 2 + ((y - vy) / ry) ** 2
                        if r2 < 1.0:
                            dome = math.cos(0.5 * math.pi * math.sqrt(r2)) ** 1.35
                            z_bot = max(z_bot, z0 + depth * dome)
                z = z_bot * (1.0 - fz) + z1 * fz
                if fz > 0.99 and voids:
                    z += 0.015 * math.sin(x * 2.2) * math.cos(y * 1.8)
                verts.append((x, y, z))

    def vid(i, j, k):
        return (k * (ny + 1) + j) * (nx + 1) + i

    faces = []
    for j in range(ny):
        for i in range(nx):
            faces.append((vid(i, j, 0), vid(i, j + 1, 0), vid(i + 1, j + 1, 0), vid(i + 1, j, 0)))
            faces.append((vid(i, j, nz), vid(i + 1, j, nz), vid(i + 1, j + 1, nz), vid(i, j + 1, nz)))
    for k in range(nz):
        for i in range(nx):
            faces.append((vid(i, 0, k), vid(i + 1, 0, k), vid(i + 1, 0, k + 1), vid(i, 0, k + 1)))
            faces.append((vid(i, ny, k), vid(i, ny, k + 1), vid(i + 1, ny, k + 1), vid(i + 1, ny, k)))
    for k in range(nz):
        for j in range(ny):
            faces.append((vid(0, j, k), vid(0, j, k + 1), vid(0, j + 1, k + 1), vid(0, j + 1, k)))
            faces.append((vid(nx, j, k), vid(nx, j + 1, k), vid(nx, j + 1, k + 1), vid(nx, j, k + 1)))

    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.data.materials.append(mat)
    for p in obj.data.polygons:
        p.use_smooth = True

    bev = obj.modifiers.new("Bevel", "BEVEL")
    bev.width = 0.032
    bev.segments = 3
    bev.limit_method = "ANGLE"
    bev.angle_limit = math.radians(32.0)
    bev.harden_normals = True
    bev.use_clamp_overlap = True
    obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    return obj


def add_rounded_slab(name, x0, x1, y0, y1, z0, z1, mat, bevel=0.025):
    cx, cy, cz = 0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (z0 + z1)
    sx, sy, sz = x1 - x0, y1 - y0, z1 - z0
    bpy.ops.mesh.primitive_cube_add(location=(cx, cy, cz))
    obj = bpy.context.object
    obj.name = name
    obj.scale = (sx * 0.5, sy * 0.5, sz * 0.5)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(mat)
    for p in obj.data.polygons:
        p.use_smooth = True
    if bevel > 0:
        bev = obj.modifiers.new("Bevel", "BEVEL")
        bev.width = bevel
        bev.segments = 3
        bev.harden_normals = True
        obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    return obj


# ---------------------------------------------------------------------------
# 5. Scene A & Scene B: Bare vs Engineered LLZO Cutaway
# ---------------------------------------------------------------------------

def build_llzo_cutaway(mode: str, scene, cam):
    clear_scene_geometry()
    is_eng = mode == "engineered"

    # Satin-brushed metallic silver Li anode (contrasts cleanly on white page!)
    mat_li = make_material(
        "Li_Anode_Brushed",
        (0.57, 0.65, 0.73),
        metallic=0.88,
        roughness=0.28,
        coat=0.14,
        brushed=True,
    )
    # 4 warm ceramic ivory shades (#EFE6D8 -> #DDD0BC)
    ceramic_shades = [
        (0.91, 0.86, 0.79),
        (0.88, 0.82, 0.74),
        (0.84, 0.77, 0.69),
        (0.93, 0.88, 0.82),
    ]
    mat_grains = [
        make_material(
            f"LLZO_Grain_{i}",
            rgb,
            metallic=0.0,
            roughness=0.35 + 0.03 * (i % 2),
            coat=0.18,
            subsurface=0.15,
            ceramic_grain=True,
        )
        for i, rgb in enumerate(ceramic_shades)
    ]

    mat_gb_dark = make_material(
        "GB_Resistive_Dark",
        (0.10, 0.14, 0.20),
        metallic=0.05,
        roughness=0.68,
        coat=0.04,
    )
    mat_gb_teal = make_material(
        "GB_Li3N_Ag_Coating",
        (0.07, 0.42, 0.49),
        metallic=0.46,
        roughness=0.20,
        coat=0.62,
        emission_srgb=(0.08, 0.47, 0.54),
        emission_strength=0.15,
    )
    mat_interlayer = make_material(
        "Interlayer_Li3N_Ag",
        (0.08, 0.45, 0.52),
        metallic=0.50,
        roughness=0.17,
        coat=0.68,
        emission_srgb=(0.09, 0.48, 0.55),
        emission_strength=0.12,
    )
    # Rich coppery-crimson metallic dendrite (no AgX pastel washout!)
    mat_dendrite = make_material(
        "Li_Dendrite_Crimson",
        (0.76, 0.18, 0.09),
        metallic=0.76,
        roughness=0.17,
        coat=0.48,
        emission_srgb=(0.86, 0.20, 0.08),
        emission_strength=0.58,
    )
    mat_dendrite_core = make_material(
        "Li_Dendrite_Hotspot",
        (0.88, 0.28, 0.10),
        metallic=0.62,
        roughness=0.14,
        emission_srgb=(0.96, 0.30, 0.10),
        emission_strength=0.95,
    )
    # Jewel-like sapphire-azure Li+ hopping spheres (glossy, saturated under AgX)
    mat_li_ion = make_material(
        "Li_Ion_Azure",
        (0.08, 0.46, 0.78),
        metallic=0.24,
        roughness=0.09,
        coat=0.92,
        emission_srgb=(0.12, 0.54, 0.86),
        emission_strength=0.34,
    )
    mat_flux = make_material(
        "Li_Flux_Stream",
        (0.11, 0.52, 0.82),
        metallic=0.12,
        roughness=0.16,
        alpha=0.76,
        emission_srgb=(0.15, 0.58, 0.88),
        emission_strength=0.30,
    )

    # Identical outer dimensions for Panel a and Panel b -> identical auto_trim & horizontal alignment!
    x0, x1 = -2.10, 2.10
    y0, y1 = -1.30, 1.30
    z0, z1 = -1.68, 0.48

    seeds = generate_llzo_seeds()
    gap = 0.062 if not is_eng else 0.058

    for idx, pi in enumerate(seeds):
        faces = box_faces(x0, x1, y0, y1, z0, z1)
        for jdx, pj in enumerate(seeds):
            if idx == jdx:
                continue
            diff = pj - pi
            dist = diff.length
            if dist > 2.35:
                continue
            n = diff / dist
            mid = 0.5 * (pi + pj) - n * (gap * 0.5)
            faces = clip_polyhedron(faces, mid, n)
            if len(faces) < 4:
                break
        if len(faces) >= 4:
            shade_idx = (idx * 3 + (idx // 5)) % len(mat_grains)
            build_voronoi_grain_object(f"LLZO_Grain_{idx:02d}", faces, mat_grains[shade_idx], bevel_width=0.040)

    if not is_eng:
        add_rounded_slab(
            "GB_Matrix_Dark",
            x0 + 0.045, x1 - 0.045,
            y0 + 0.052, y1 - 0.045,
            z0 + 0.045, z1 - 0.030,
            mat_gb_dark,
            bevel=0.02,
        )
        # Bare Li anode slab [0.49 .. 1.12] with crisp arched interfacial voids!
        voids = [
            (-0.27, -1.24, 0.46, 0.52, 0.25),   # Main dendrite nucleation void (exact top of central GB!)
            (1.12, -1.22, 0.38, 0.46, 0.21),    # Secondary right interfacial void
            (-1.42, -1.22, 0.30, 0.42, 0.16),   # Left edge void
        ]
        add_li_anode_slab("Li_Anode_Bare", x0, x1, y0, y1, 0.49, 1.12, mat_li, voids=voids)
        add_rounded_slab(
            "Void_Shadow_Back",
            x0 + 0.06, x1 - 0.06,
            y0 + 0.22, y0 + 0.55,
            0.47, 0.72,
            mat_gb_dark,
            bevel=0.01,
        )

        # EXACT Voronoi grain-boundary-locked metallic Li dendrite!
        nodes, adj = extract_front_gb_graph(seeds, x0, x1, y0, y1, z0, z1)
        yf = y0 - 0.022  # Nestled cleanly inside the front beveled GB channel

        def route_branch(name, start_xz, waypoints_xz, r_start, r_end, mat_use=mat_dendrite, prepend_pt=None):
            pts_xz = trace_gb_path(nodes, adj, start_xz, waypoints_xz)
            pts3 = []
            if prepend_pt is not None:
                pts3.append(prepend_pt)
            for xz in pts_xz:
                pts3.append((xz[0], yf, xz[1]))
            # Subdivide slightly with tiny organic micro-jags staying within the GB channel
            n = max(1, len(pts3) - 1)
            pr = []
            for k, p in enumerate(pts3):
                frac = k / n
                r = r_start * (1.0 - frac) + r_end * frac
                pr.append((p, r))
            add_tapered_tube(name, pr, mat_use, resolution=6)
            return pts3

        # Main dendrite trunk nucleating from top of central GB inside the void and penetrating deep down
        trunk = route_branch(
            "Dendrite_Main",
            (-0.27, 0.48),
            [(-0.27, -0.10), (-0.60, -0.45), (-0.22, -0.82), (-0.20, -1.32)],
            r_start=0.066,
            r_end=0.018,
            prepend_pt=(-0.27, y0 + 0.03, 0.62),  # Anchored into roof of interfacial void
        )
        # Organic flared nucleation root collar inside the void
        add_tapered_tube(
            "Dendrite_VoidRoot",
            [((-0.27, y0 + 0.04, 0.65), 0.095), ((-0.27, y0 + 0.01, 0.54), 0.072), ((-0.27, yf, 0.44), 0.060)],
            mat_dendrite_core,
            resolution=8,
        )
        # Right major branch snapping strictly along right grain boundaries
        route_branch(
            "Dendrite_BranchR1",
            (-0.27, -0.10),
            [(0.24, -0.35), (0.24, -0.68), (0.72, -0.82)],
            r_start=0.048,
            r_end=0.015,
        )
        # Left major branch snapping strictly along left grain boundaries
        route_branch(
            "Dendrite_BranchL1",
            (-0.60, -0.45),
            [(-1.08, -0.78), (-1.12, -1.25)],
            r_start=0.042,
            r_end=0.014,
        )
        # Upper-right twig along grain boundary
        route_branch(
            "Dendrite_BranchR2",
            (0.24, -0.35),
            [(0.66, -0.10)],
            r_start=0.030,
            r_end=0.012,
        )
        # Secondary incipient dendrite filament nucleating from the right interfacial void!
        route_branch(
            "Dendrite_Void2",
            (1.12, 0.48),
            [(1.42, 0.14), (1.12, -0.18)],
            r_start=0.048,
            r_end=0.015,
            prepend_pt=(1.12, y0 + 0.03, 0.58),
        )
        # Subtle glowing crack-tip nodule at bottom of main trunk
        if trunk:
            add_sphere("Dendrite_TipGlow", trunk[-1], 0.032, mat_dendrite_core, segs=18, rings=12)

    else:
        # Glossy-teal conformal Li3N/Ag grain-boundary coating network
        add_rounded_slab(
            "GB_Matrix_Teal",
            x0 + 0.016, x1 - 0.016,
            y0 + 0.018, y1 - 0.016,
            z0 + 0.016, z1 + 0.012,
            mat_gb_teal,
            bevel=0.018,
        )
        # Conformal lithiophilic Li3N/Ag interfacial interlayer [0.48 .. 0.64]
        add_rounded_slab(
            "Interlayer_Li3N_Ag",
            x0 - 0.008, x1 + 0.008,
            y0 - 0.008, y1 + 0.008,
            0.48, 0.64,
            mat_interlayer,
            bevel=0.026,
        )
        # Perfectly flush, void-free brushed Li metal anode slab [0.64 .. 1.12] -> EXACT same top Z=1.12!
        add_li_anode_slab("Li_Anode_Engineered", x0, x1, y0, y1, 0.64, 1.12, mat_li, voids=None)

        # Graceful, organic curved Li+ hopping paths starting cleanly AT the Li3N/Ag interlayer!
        yf = y0 - 0.055
        streams = [
            # Left gentle S-curve through bulk & GB
            [(-1.26, yf, 0.56), (-1.18, yf, 0.12), (-1.30, yf, -0.38), (-1.14, yf, -0.92), (-1.22, yf, -1.42)],
            # Center-left hopping path
            [(-0.34, yf, 0.56), (-0.26, yf, 0.08), (-0.38, yf, -0.44), (-0.24, yf, -0.96), (-0.30, yf, -1.42)],
            # Center-right hopping path
            [(0.54, yf, 0.56), (0.62, yf, 0.10), (0.48, yf, -0.42), (0.62, yf, -0.94), (0.56, yf, -1.42)],
            # Right gentle path
            [(1.42, yf, 0.56), (1.36, yf, 0.08), (1.48, yf, -0.44), (1.38, yf, -0.96), (1.44, yf, -1.42)],
        ]
        for s_idx, pts in enumerate(streams):
            add_smooth_tube(f"Li_Flux_{s_idx}", pts, 0.019, mat_flux, resolution=6)
            for p_idx, pt in enumerate(pts[:-1]):
                rad = 0.088 if p_idx % 2 == 0 else 0.078
                add_sphere(f"Li_Ion_{s_idx}_{p_idx}", pt, rad, mat_li_ion, segs=26, rings=18)
            # Crisp directional downward cone arrowhead at the bottom of each hopping stream!
            p_prev, p_end = Vector(pts[-2]), Vector(pts[-1])
            add_cone_arrow(f"Li_Arrow_{s_idx}", p_end, p_end - p_prev, radius=0.068, height=0.17, mat=mat_li_ion)

        # Subtle 3D Li+ hopping beads on the right cutaway face for depth
        for idx_s, pt in enumerate([(2.15, -0.60, 0.12), (2.15, 0.14, -0.48), (2.15, 0.52, -1.06)]):
            add_sphere(f"Li_Ion_Side_{idx_s}", pt, 0.078, mat_li_ion, segs=24, rings=16)

    # Matched orthographic 3/4 cutaway camera
    cam.location = Vector((3.35, -13.2, 5.45))
    aim(cam, (0.05, 0.0, -0.22))
    cam.data.ortho_scale = 5.42
    scene.render.resolution_x = 1200
    scene.render.resolution_y = 1000
    scene.render.resolution_percentage = 100
    out_path = OUT_DIR / ("engineered_llzo_3d.png" if is_eng else "bare_llzo_3d.png")
    scene.render.filepath = str(out_path)
    t0 = time.perf_counter()
    bpy.ops.render.render(write_still=True)
    dt = time.perf_counter() - t0
    print(f"[LLZO Studio] Rendered {out_path.name} in {dt:.2f}s", flush=True)
    return dt


# ---------------------------------------------------------------------------
# 6. Scene C: Cubic Garnet Li7La3Zr2O12 Polyhedral Cage Inset (840x840)
# ---------------------------------------------------------------------------

def add_polyhedron_with_wireframe(name, center, vertices_local, faces, mat_face, mat_edge, mat_center, center_r=0.22):
    c = Vector(center)
    verts = [c + Vector(v) for v in vertices_local]

    mesh = bpy.data.meshes.new(name + "_Faces")
    mesh.from_pydata([tuple(v) for v in verts], [], faces)
    mesh.update()
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name + "_Faces", mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.data.materials.append(mat_face)

    edges = set()
    for f in faces:
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            edges.add((min(a, b), max(a, b)))
    for e_idx, (a, b) in enumerate(sorted(edges)):
        add_tapered_tube(f"{name}_Edge_{e_idx}", [(verts[a], 0.025), (verts[b], 0.025)], mat_edge, resolution=4)

    add_sphere(f"{name}_Core", c, center_r, mat_center, segs=24, rings=16)
    return verts


def octahedron_geom(radius=0.72, rot_euler=(0.25, 0.35, 0.15)):
    rot = Euler(rot_euler, "XYZ").to_matrix()
    raw = [
        Vector((radius, 0, 0)), Vector((-radius, 0, 0)),
        Vector((0, radius, 0)), Vector((0, -radius, 0)),
        Vector((0, 0, radius)), Vector((0, 0, -radius)),
    ]
    verts = [rot @ v for v in raw]
    faces = [
        (0, 2, 4), (2, 1, 4), (1, 3, 4), (3, 0, 4),
        (2, 0, 5), (1, 2, 5), (3, 1, 5), (0, 3, 5),
    ]
    return verts, faces


def dodecahedron_8coord_geom(radius=0.84, rot_euler=(-0.2, 0.25, 0.4)):
    rot = Euler(rot_euler, "XYZ").to_matrix()
    a, b = 0.42 * radius, 0.90 * radius
    c, d = 0.88 * radius, 0.38 * radius
    raw = [
        Vector((a, 0, b)), Vector((-a, 0, b)),
        Vector((b, 0, -a)), Vector((-b, 0, -a)),
        Vector((0, c, d)), Vector((0, -c, d)),
        Vector((0, d, -c)), Vector((0, -d, -c)),
    ]
    verts = [rot @ v for v in raw]
    faces = [
        (0, 1, 4), (0, 5, 1),
        (0, 4, 2), (0, 2, 5),
        (1, 3, 4), (1, 5, 3),
        (4, 6, 2), (4, 3, 6),
        (5, 2, 7), (5, 7, 3),
        (2, 6, 7), (3, 7, 6),
    ]
    return verts, faces


def build_garnet_cage(scene, cam):
    clear_scene_geometry()

    mat_zro6 = make_material(
        "ZrO6_Emerald_Glass",
        (0.07, 0.48, 0.46),
        metallic=0.05,
        roughness=0.14,
        coat=0.68,
        transmission=0.52,
        ior=1.52,
        alpha=0.74,
    )
    mat_zro6_edge = make_material(
        "ZrO6_Edge",
        (0.04, 0.29, 0.30),
        metallic=0.65,
        roughness=0.22,
        coat=0.4,
    )
    mat_zr_core = make_material(
        "Zr_Core",
        (0.10, 0.54, 0.50),
        metallic=0.75,
        roughness=0.16,
    )

    mat_lao8 = make_material(
        "LaO8_Amber_Glass",
        (0.84, 0.53, 0.15),
        metallic=0.05,
        roughness=0.16,
        coat=0.62,
        transmission=0.48,
        ior=1.52,
        alpha=0.70,
    )
    mat_lao8_edge = make_material(
        "LaO8_Edge",
        (0.54, 0.31, 0.08),
        metallic=0.62,
        roughness=0.24,
        coat=0.35,
    )
    mat_la_core = make_material(
        "La_Core",
        (0.88, 0.56, 0.16),
        metallic=0.72,
        roughness=0.18,
    )

    mat_oxygen = make_material(
        "Oxygen_Pearl",
        (0.86, 0.90, 0.94),
        metallic=0.06,
        roughness=0.20,
        coat=0.55,
    )
    # Rich jewel-like sapphire-azure Li+ spheres & 3D conduction loop (crisp 3D specular under AgX!)
    mat_li_sphere = make_material(
        "Li_Garnet_Ion",
        (0.07, 0.46, 0.80),
        metallic=0.24,
        roughness=0.09,
        coat=0.95,
        emission_srgb=(0.12, 0.56, 0.90),
        emission_strength=0.34,
    )
    mat_li_loop = make_material(
        "Li_Conduction_Loop",
        (0.11, 0.54, 0.86),
        metallic=0.18,
        roughness=0.14,
        coat=0.65,
        emission_srgb=(0.14, 0.60, 0.92),
        emission_strength=0.42,
    )

    all_o_verts = []

    zr_sites = [
        ((-1.06, 0.25, 0.84), (0.35, 0.28, 0.20)),
        ((1.06, 0.35, -0.80), (0.20, -0.35, 0.40)),
        ((-0.92, -0.45, -0.86), (-0.28, 0.42, 0.15)),
        ((0.94, -0.35, 0.88), (0.40, 0.18, -0.30)),
    ]
    for i, (pos, rot) in enumerate(zr_sites):
        vs, fs = octahedron_geom(0.73, rot)
        all_o_verts.extend(
            add_polyhedron_with_wireframe(
                f"ZrO6_{i}", pos, vs, fs, mat_zro6, mat_zro6_edge, mat_zr_core, center_r=0.22
            )
        )

    la_sites = [
        ((0.02, 0.72, 0.04), (0.18, 0.42, 0.25)),
        ((-1.12, -0.10, -0.02), (-0.30, 0.20, 0.55)),
        ((1.10, 0.05, 0.08), (0.25, -0.25, -0.35)),
    ]
    for i, (pos, rot) in enumerate(la_sites):
        vs, fs = dodecahedron_8coord_geom(0.80, rot)
        all_o_verts.extend(
            add_polyhedron_with_wireframe(
                f"LaO8_{i}", pos, vs, fs, mat_lao8, mat_lao8_edge, mat_la_core, center_r=0.26
            )
        )

    placed_o = []
    for v in all_o_verts:
        if all((v - q).length > 0.22 for q in placed_o):
            placed_o.append(v)
            add_sphere(f"O_{len(placed_o)}", v, 0.092, mat_oxygen, segs=18, rings=12)

    # Fully closed cyclic 3D Li+ hopping loop threading through garnet cage
    n_pts = 48
    loop_pts = []
    for i in range(n_pts):
        t = 2.0 * math.pi * i / n_pts
        x = 0.96 * math.cos(t) + 0.16 * math.cos(3.0 * t)
        y = -0.84 + 0.44 * math.sin(2.0 * t)
        z = 0.92 * math.sin(t) - 0.15 * math.sin(3.0 * t)
        loop_pts.append((x, y, z))
    add_smooth_tube("Garnet_Li_Loop_Front", loop_pts, 0.052, mat_li_loop, resolution=8, cyclic=True)

    # Cross-branch connecting TOP Li+ node (idx=12) cleanly through CENTER Li+ to BOTTOM Li+ node (idx=36)!
    p_top = loop_pts[12]
    p_bot = loop_pts[36]
    p_mid = (0.02, -1.04, 0.0)
    cross_pts = [
        p_top,
        (0.5 * p_top[0] - 0.24, -0.78, 0.5 * p_top[2] + 0.08),
        p_mid,
        (0.5 * p_bot[0] + 0.24, -0.78, 0.5 * p_bot[2] - 0.08),
        p_bot,
    ]
    add_smooth_tube("Garnet_Li_Loop_Cross", cross_pts, 0.044, mat_li_loop, resolution=8, cyclic=False)

    # 8 jewel-like Li+ spheres on the closed loop + 1 central 96h hopping node
    for k in range(8):
        idx = int(k * n_pts / 8)
        add_sphere(f"Garnet_Li_{k}", loop_pts[idx], 0.182, mat_li_sphere, segs=28, rings=18)
    add_sphere("Garnet_Li_Center", p_mid, 0.192, mat_li_sphere, segs=28, rings=18)

    # Framed with comfortable breathing room inside inscribed circular clip!
    cam.location = Vector((1.5, -12.0, 2.2))
    aim(cam, (0.0, 0.0, 0.02))
    cam.data.ortho_scale = 5.38
    scene.render.resolution_x = 840
    scene.render.resolution_y = 840
    scene.render.resolution_percentage = 100
    out_path = OUT_DIR / "garnet_cage_3d.png"
    scene.render.filepath = str(out_path)
    t0 = time.perf_counter()
    bpy.ops.render.render(write_still=True)
    dt = time.perf_counter() - t0
    print(f"[LLZO Studio] Rendered {out_path.name} in {dt:.2f}s", flush=True)
    return dt


def main():
    t_total = time.perf_counter()
    scene, cam = init_studio()
    t_a = build_llzo_cutaway("bare", scene, cam) if ONLY in (None, "bare") else 0.0
    t_b = build_llzo_cutaway("engineered", scene, cam) if ONLY in (None, "engineered") else 0.0
    t_c = build_garnet_cage(scene, cam) if ONLY in (None, "cage") else 0.0
    print(
        f"[LLZO Studio] ALL DONE total={time.perf_counter() - t_total:.2f}s "
        f"(bare={t_a:.2f}s, engineered={t_b:.2f}s, cage={t_c:.2f}s)",
        flush=True,
    )


if __name__ == "__main__":
    main()
