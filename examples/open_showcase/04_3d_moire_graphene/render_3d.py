"""Blender 4.3.2 Cycles studio for Showcase Figure 4 (v2 refined):
Magic-Angle Twisted Bilayer Graphene (1.1 deg schematic) Moire Superlattice & Dual-Gate Topology.

Generates:
  - device_3d.png     (1600x1300 RGBA, transparent bg, AgX, 48 samples + OIDN)
  - moire_top_3d.png  (900x900 RGBA, transparent bg, AgX, 48 samples + OIDN)
  - anchors_3d.json   (exact orthographic camera-projected normalized [u, v] landmark coordinates)
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import bmesh
import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

OUT_DIR = Path(__file__).resolve().parent


def log(msg: str) -> None:
    print(msg, flush=True)


# ---------------------------------------------------------------------------
# Color & Studio Setup
# ---------------------------------------------------------------------------

def srgb_to_lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_lin(hex_str: str) -> tuple[float, float, float]:
    h = hex_str.lstrip("#")
    return tuple(srgb_to_lin(int(h[i : i + 2], 16) / 255.0) for i in (0, 2, 4))


def reset_studio(samples: int = 48) -> tuple[bpy.types.Scene, bpy.types.Object]:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = True
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.max_bounces = 8
    scene.cycles.diffuse_bounces = 3
    scene.cycles.glossy_bounces = 5
    scene.cycles.transmission_bounces = 6
    scene.cycles.transparent_max_bounces = 8
    scene.cycles.volume_bounces = 0
    scene.cycles.adaptive_threshold = 0.02

    prefs = bpy.context.preferences.addons["cycles"].preferences
    device_used = "CPU"
    for api in ("OPTIX", "CUDA", "HIP", "METAL"):
        try:
            prefs.compute_device_type = api
            prefs.get_devices()
            matching = [d for d in prefs.devices if d.type == api]
            if matching:
                for d in prefs.devices:
                    d.use = d.type == api
                scene.cycles.device = "GPU"
                device_used = f"GPU ({api})"
                break
        except TypeError:
            continue
    log(f"[render_3d] Cycles device: {device_used}")

    world = bpy.data.worlds.new("StudioWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (0.76, 0.81, 0.87, 1.0)
    bg.inputs["Strength"].default_value = 0.72

    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = 0.04

    bpy.ops.object.camera_add()
    cam = scene.camera = bpy.context.object
    cam.data.type = "ORTHO"
    cam.data.clip_start = 0.05
    cam.data.clip_end = 200.0
    return scene, cam


def aim(obj: bpy.types.Object, target: tuple[float, float, float]) -> None:
    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def add_studio_lights(
    scene: bpy.types.Scene,
    lights: list[tuple[tuple[float, float, float], float, float, tuple[float, float, float], tuple[float, float, float]]],
) -> None:
    for idx, (loc, size, energy, rgb, target) in enumerate(lights):
        bpy.ops.object.light_add(type="AREA", location=loc)
        lt = bpy.context.object
        lt.name = f"StudioLight_{idx}"
        lt.data.shape = "RECTANGLE"
        lt.data.size = size
        lt.data.size_y = size * 0.75
        lt.data.energy = energy
        lt.data.color = rgb
        aim(lt, target)


# ---------------------------------------------------------------------------
# Physically Based Studio Materials
# ---------------------------------------------------------------------------

def make_pbr_mat(
    name: str,
    hex_color: str,
    *,
    metallic: float = 0.0,
    roughness: float = 0.3,
    transmission: float = 0.0,
    ior: float = 1.48,
    coat: float = 0.2,
    coat_rough: float = 0.12,
    alpha: float = 1.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bs = mat.node_tree.nodes.get("Principled BSDF")
    rgb = hex_lin(hex_color)
    bs.inputs["Base Color"].default_value = (*rgb, 1.0)
    bs.inputs["Metallic"].default_value = metallic
    bs.inputs["Roughness"].default_value = roughness
    bs.inputs["Transmission Weight"].default_value = transmission
    bs.inputs["IOR"].default_value = ior
    bs.inputs["Coat Weight"].default_value = coat
    bs.inputs["Coat Roughness"].default_value = coat_rough
    bs.inputs["Alpha"].default_value = alpha
    return mat


def make_brushed_gold_mat(name: str = "Au_Brushed") -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bs = nt.nodes.get("Principled BSDF")
    bs.inputs["Base Color"].default_value = (*hex_lin("#E6B34C"), 1.0)
    bs.inputs["Metallic"].default_value = 0.92
    bs.inputs["Coat Weight"].default_value = 0.20
    bs.inputs["Coat Roughness"].default_value = 0.12

    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (12.0, 120.0, 12.0)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 3.5
    noise.inputs["Detail"].default_value = 5.0
    ramp = nt.nodes.new("ShaderNodeMapRange")
    ramp.inputs["To Min"].default_value = 0.18
    ramp.inputs["To Max"].default_value = 0.25

    nt.links.new(tex_coord.outputs["Object"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Value"])
    nt.links.new(ramp.outputs["Result"], bs.inputs["Roughness"])
    return mat


def make_hbn_crystal_mat(
    name: str,
    hex_color: str = "#9BD3E4",
    transmission: float = 0.72,
    roughness: float = 0.10,
    coat: float = 0.42,
    ior: float = 1.46,
) -> bpy.types.Material:
    """Glassy translucent pale-aquamarine exfoliated hBN slab showing underlying TBG clearly."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bs = mat.node_tree.nodes.get("Principled BSDF")
    bs.inputs["Base Color"].default_value = (*hex_lin(hex_color), 1.0)
    bs.inputs["Metallic"].default_value = 0.0
    bs.inputs["Roughness"].default_value = roughness
    bs.inputs["Transmission Weight"].default_value = transmission
    bs.inputs["IOR"].default_value = ior
    bs.inputs["Coat Weight"].default_value = coat
    bs.inputs["Coat Roughness"].default_value = 0.05
    bs.inputs["Specular IOR Level"].default_value = 0.65
    return mat


def make_ldos_cloud_mat(
    name: str,
    inner_hex: str = "#C24D2C",
    mid_hex: str = "#D48828",
    outer_hex: str = "#166785",
    peak_opacity: float = 0.62,
    emission_strength: float = 1.35,
) -> bpy.types.Material:
    """Rich saturated Fresnel-faded quantum LDOS dome matching colorbar (cobalt->teal->gold->coral)."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    emit = nt.nodes.new("ShaderNodeEmission")
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.38

    inv = nt.nodes.new("ShaderNodeMath")
    inv.operation = "SUBTRACT"
    inv.inputs[0].default_value = 1.0
    nt.links.new(lw.outputs["Facing"], inv.inputs[1])

    pw = nt.nodes.new("ShaderNodeMath")
    pw.operation = "POWER"
    pw.inputs[1].default_value = 1.75
    nt.links.new(inv.outputs["Value"], pw.inputs[0])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "B_SPLINE"
    e0 = ramp.color_ramp.elements[0]
    e0.position = 0.06
    e0.color = (*hex_lin("#103766"), 1.0)
    e1 = ramp.color_ramp.elements[1]
    e1.position = 0.82
    e1.color = (*hex_lin(inner_hex), 1.0)
    e_t = ramp.color_ramp.elements.new(0.28)
    e_t.color = (*hex_lin(outer_hex), 1.0)
    e_g = ramp.color_ramp.elements.new(0.56)
    e_g.color = (*hex_lin(mid_hex), 1.0)
    nt.links.new(pw.outputs["Value"], ramp.inputs["Fac"])

    mul_op = nt.nodes.new("ShaderNodeMath")
    mul_op.operation = "MULTIPLY"
    mul_op.inputs[1].default_value = peak_opacity
    nt.links.new(pw.outputs["Value"], mul_op.inputs[0])

    emit.inputs["Strength"].default_value = emission_strength
    nt.links.new(ramp.outputs["Color"], emit.inputs["Color"])
    nt.links.new(mul_op.outputs["Value"], mix.inputs["Fac"])
    nt.links.new(transp.outputs["BSDF"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat


def make_ldos_heatmap_disc_mat(
    name: str,
    aa_sites: list[tuple[float, float]],
    sigma: float = 0.56,
    base_hex: str = "#EAF3F7",
    is_transparent_outer: bool = False,
) -> bpy.types.Material:
    """Analytical multi-Gaussian LDOS intensity field on a flat plane matching cobalt->teal->gold->coral colorbar."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    tc = nt.nodes.new("ShaderNodeTexCoord")

    # Sum radial Gaussians exp(-((x-ax)^2 + (y-ay)^2) / (2*sigma^2)) in Object XY
    acc = None
    inv_2sig2 = -1.0 / (2.0 * sigma * sigma)
    for ax, ay in aa_sites:
        sub = nt.nodes.new("ShaderNodeVectorMath")
        sub.operation = "SUBTRACT"
        sub.inputs[1].default_value = (ax, ay, 0.0)
        nt.links.new(tc.outputs["Object"], sub.inputs[0])

        # Zero Z so distance is pure 2D XY
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(sub.outputs["Vector"], sep.inputs["Vector"])
        comb = nt.nodes.new("ShaderNodeCombineXYZ")
        nt.links.new(sep.outputs["X"], comb.inputs["X"])
        nt.links.new(sep.outputs["Y"], comb.inputs["Y"])
        comb.inputs["Z"].default_value = 0.0

        dot = nt.nodes.new("ShaderNodeVectorMath")
        dot.operation = "DOT_PRODUCT"
        nt.links.new(comb.outputs["Vector"], dot.inputs[0])
        nt.links.new(comb.outputs["Vector"], dot.inputs[1])

        mul = nt.nodes.new("ShaderNodeMath")
        mul.operation = "MULTIPLY"
        mul.inputs[1].default_value = inv_2sig2
        nt.links.new(dot.outputs["Value"], mul.inputs[0])

        expn = nt.nodes.new("ShaderNodeMath")
        expn.operation = "EXPONENT"
        nt.links.new(mul.outputs["Value"], expn.inputs[0])

        if acc is None:
            acc = expn
        else:
            add = nt.nodes.new("ShaderNodeMath")
            add.operation = "ADD"
            nt.links.new(acc.outputs["Value"], add.inputs[0])
            nt.links.new(expn.outputs["Value"], add.inputs[1])
            acc = add

    clamp = nt.nodes.new("ShaderNodeClamp")
    nt.links.new(acc.outputs["Value"], clamp.inputs["Value"])

    # Colorbar ramp: pale ice (or deep cobalt) -> teal -> gold -> coral
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "B_SPLINE"
    e0 = ramp.color_ramp.elements[0]
    e0.position = 0.0
    e0.color = (*hex_lin(base_hex), 1.0)
    e1 = ramp.color_ramp.elements[1]
    e1.position = 0.96
    e1.color = (*hex_lin("#C24D2C"), 1.0)
    e_c = ramp.color_ramp.elements.new(0.22)
    e_c.color = (*hex_lin("#103766"), 1.0)
    e_t = ramp.color_ramp.elements.new(0.45)
    e_t.color = (*hex_lin("#166785"), 1.0)
    e_g = ramp.color_ramp.elements.new(0.72)
    e_g.color = (*hex_lin("#D48828"), 1.0)
    nt.links.new(clamp.outputs["Result"], ramp.inputs["Fac"])

    if is_transparent_outer:
        # Transparent outside AA hotspots; soft glowing LDOS aura inside AA hotspots
        mix = nt.nodes.new("ShaderNodeMixShader")
        transp = nt.nodes.new("ShaderNodeBsdfTransparent")
        emit = nt.nodes.new("ShaderNodeEmission")
        emit.inputs["Strength"].default_value = 1.15
        nt.links.new(ramp.outputs["Color"], emit.inputs["Color"])

        alpha_mul = nt.nodes.new("ShaderNodeMath")
        alpha_mul.operation = "MULTIPLY"
        alpha_mul.inputs[1].default_value = 0.58
        nt.links.new(clamp.outputs["Result"], alpha_mul.inputs[0])

        nt.links.new(alpha_mul.outputs["Value"], mix.inputs["Fac"])
        nt.links.new(transp.outputs["BSDF"], mix.inputs[1])
        nt.links.new(emit.outputs["Emission"], mix.inputs[2])
        nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    else:
        # Solid crystalline hBN disc with gentle LDOS glow embedded at AA sites
        bs = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bs.inputs["Roughness"].default_value = 0.36
        bs.inputs["Coat Weight"].default_value = 0.16

        # Blend base ice-white with subtle saturated LDOS field so carbon lattice keeps ultra-high contrast!
        mix_col = nt.nodes.new("ShaderNodeMix")
        mix_col.data_type = "RGBA"
        mix_col.inputs["A"].default_value = (*hex_lin(base_hex), 1.0)
        nt.links.new(ramp.outputs["Color"], mix_col.inputs["B"])

        fac_scale = nt.nodes.new("ShaderNodeMath")
        fac_scale.operation = "MULTIPLY"
        fac_scale.inputs[1].default_value = 0.72
        nt.links.new(clamp.outputs["Result"], fac_scale.inputs[0])
        nt.links.new(fac_scale.outputs["Value"], mix_col.inputs["Factor"])

        nt.links.new(mix_col.outputs["Result"], bs.inputs["Base Color"])
        nt.links.new(ramp.outputs["Color"], bs.inputs["Emission Color"])
        em_scale = nt.nodes.new("ShaderNodeMath")
        em_scale.operation = "MULTIPLY"
        em_scale.inputs[1].default_value = 0.38
        nt.links.new(clamp.outputs["Result"], em_scale.inputs[0])
        nt.links.new(em_scale.outputs["Value"], bs.inputs["Emission Strength"])
        nt.links.new(bs.outputs["BSDF"], out.inputs["Surface"])

    return mat


# ---------------------------------------------------------------------------
# Procedural Beveled Architecture Helpers
# ---------------------------------------------------------------------------

def finish_mesh(obj: bpy.types.Object, mat: bpy.types.Material, bevel: float = 0.0, segments: int = 4) -> bpy.types.Object:
    obj.data.materials.append(mat)
    if bevel > 0:
        b = obj.modifiers.new("Bevel", "BEVEL")
        b.width = bevel
        b.segments = segments
        b.limit_method = "ANGLE"
        b.angle_limit = math.radians(28)
        b.harden_normals = True
        obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    return obj


def extrude_polygon_slab(
    name: str,
    poly_xy: list[tuple[float, float]],
    z0: float,
    z1: float,
    mat: bpy.types.Material,
    bevel: float = 0.03,
) -> bpy.types.Object:
    bm = bmesh.new()
    bot_verts = [bm.verts.new((x, y, z0)) for x, y in poly_xy]
    top_verts = [bm.verts.new((x, y, z1)) for x, y in poly_xy]
    bm.faces.new(list(reversed(bot_verts)))
    bm.faces.new(top_verts)
    n = len(poly_xy)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new([bot_verts[i], bot_verts[j], top_verts[j], top_verts[i]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return finish_mesh(obj, mat, bevel=bevel)


def chamfer_rect(x0: float, x1: float, y0: float, y1: float, ch: float = 0.25) -> list[tuple[float, float]]:
    if ch <= 0:
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return [
        (x0 + ch, y0),
        (x1 - ch, y0),
        (x1, y0 + ch),
        (x1, y1 - ch),
        (x1 - ch, y1),
        (x0 + ch, y1),
        (x0, y1 - ch),
        (x0, y0 + ch),
    ]


def build_stepped_lead(
    name: str,
    pts_xz: list[tuple[float, float]],
    y_center: float,
    width_y: float,
    thickness: float,
    mat: bpy.types.Material,
    bevel: float = 0.015,
) -> bpy.types.Object:
    bm = bmesh.new()
    y0, y1 = y_center - width_y / 2.0, y_center + width_y / 2.0
    front_bot, front_top, back_bot, back_top = [], [], [], []
    for x, z in pts_xz:
        front_bot.append(bm.verts.new((x, y0, z)))
        front_top.append(bm.verts.new((x, y0, z + thickness)))
        back_bot.append(bm.verts.new((x, y1, z)))
        back_top.append(bm.verts.new((x, y1, z + thickness)))
    n = len(pts_xz)
    bm.faces.new([front_bot[0], front_top[0], back_top[0], back_bot[0]])
    bm.faces.new([front_bot[-1], back_bot[-1], back_top[-1], front_top[-1]])
    for i in range(n - 1):
        bm.faces.new([front_top[i], front_top[i + 1], back_top[i + 1], back_top[i]])
        bm.faces.new([front_bot[i], back_bot[i], back_bot[i + 1], front_bot[i + 1]])
        bm.faces.new([front_bot[i], front_bot[i + 1], front_top[i + 1], front_top[i]])
        bm.faces.new([back_bot[i], back_top[i], back_top[i + 1], back_bot[i + 1]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return finish_mesh(obj, mat, bevel=bevel, segments=3)


# ---------------------------------------------------------------------------
# Vectorized O(N) NumPy Twisted Bilayer Graphene Builder
# ---------------------------------------------------------------------------

def generate_honeycomb_atoms_bonds(
    a: float,
    angle_deg: float,
    z: float,
    bounds_fn,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    ang = math.radians(angle_deg)
    ca, sa = math.cos(ang), math.sin(ang)

    def rot(x: float, y: float) -> tuple[float, float]:
        return (ca * x - sa * y, sa * x + ca * y)

    a1 = (a, 0.0)
    a2 = (0.5 * a, 0.5 * math.sqrt(3.0) * a)
    sA = (0.5 * a, a / (2.0 * math.sqrt(3.0)))
    sB = (0.0, a / math.sqrt(3.0))

    grid: dict[tuple[int, int, int], tuple[float, float, float]] = {}
    lim = 26
    for i in range(-lim, lim + 1):
        for j in range(-lim, lim + 1):
            rx = i * a1[0] + j * a2[0]
            ry = i * a1[1] + j * a2[1]
            for sub, (ox, oy) in ((0, sA), (1, sB)):
                px, py = rot(rx + ox, ry + oy)
                if bounds_fn(px, py):
                    grid[(i, j, sub)] = (px, py, z)

    atoms = np.array(list(grid.values()), dtype=np.float32)
    b0, b1 = [], []
    for (i, j, sub), pA in grid.items():
        if sub != 0:
            continue
        for ni, nj in ((i, j), (i + 1, j), (i + 1, j - 1)):
            pB = grid.get((ni, nj, 1))
            if pB is not None:
                b0.append(pA)
                b1.append(pB)
    return atoms, np.array(b0, dtype=np.float32), np.array(b1, dtype=np.float32)


def _unit_sphere_template(u_seg: int = 14, v_ring: int = 8) -> tuple[np.ndarray, np.ndarray]:
    verts = [(0.0, 0.0, 1.0)]
    for ri in range(1, v_ring):
        theta = math.pi * ri / v_ring
        st, ct = math.sin(theta), math.cos(theta)
        for si in range(u_seg):
            phi = 2.0 * math.pi * si / u_seg
            verts.append((st * math.cos(phi), st * math.sin(phi), ct))
    south_idx = len(verts)
    verts.append((0.0, 0.0, -1.0))

    tris = []
    for si in range(u_seg):
        sj = (si + 1) % u_seg
        tris.append((0, 1 + si, 1 + sj))
    for ri in range(v_ring - 2):
        r0 = 1 + ri * u_seg
        r1 = 1 + (ri + 1) * u_seg
        for si in range(u_seg):
            sj = (si + 1) % u_seg
            tris.append((r0 + si, r1 + si, r1 + sj))
            tris.append((r0 + si, r1 + sj, r0 + sj))
    last_ring = 1 + (v_ring - 2) * u_seg
    for si in range(u_seg):
        sj = (si + 1) % u_seg
        tris.append((last_ring + si, south_idx, last_ring + sj))
    return np.array(verts, dtype=np.float32), np.array(tris, dtype=np.int32)


def build_spheres_fast(
    name: str,
    centers: np.ndarray,
    radius: float,
    mat: bpy.types.Material,
    u_seg: int = 14,
    v_ring: int = 8,
) -> bpy.types.Object:
    t_verts, t_tris = _unit_sphere_template(u_seg, v_ring)
    n = len(centers)
    nv = len(t_verts)
    all_verts = (t_verts[None, :, :] * radius + centers[:, None, :]).reshape(-1, 3)
    offsets = (np.arange(n, dtype=np.int32) * nv)[:, None, None]
    all_tris = (t_tris[None, :, :] + offsets).reshape(-1, 3)

    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(all_verts))
    mesh.vertices.foreach_set("co", all_verts.ravel())
    mesh.loops.add(len(all_tris) * 3)
    mesh.loops.foreach_set("vertex_index", all_tris.ravel())
    mesh.polygons.add(len(all_tris))
    mesh.polygons.foreach_set("loop_start", np.arange(0, len(all_tris) * 3, 3, dtype=np.int32))
    mesh.polygons.foreach_set("loop_total", np.full(len(all_tris), 3, dtype=np.int32))
    mesh.polygons.foreach_set("use_smooth", np.ones(len(all_tris), dtype=bool))
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def build_cylinders_fast(
    name: str,
    p0: np.ndarray,
    p1: np.ndarray,
    radius: float,
    mat: bpy.types.Material,
    seg: int = 10,
) -> bpy.types.Object:
    m = len(p0)
    angles = np.linspace(0.0, 2.0 * math.pi, seg, endpoint=False, dtype=np.float32)
    ca = np.cos(angles) * radius
    sa = np.sin(angles) * radius

    diff = p1 - p0
    lengths = np.linalg.norm(diff, axis=1, keepdims=True)
    w = diff / np.maximum(lengths, 1e-6)
    up = np.where(np.abs(w[:, 2:3]) < 0.9, np.array([[0.0, 0.0, 1.0]], dtype=np.float32), np.array([[1.0, 0.0, 0.0]], dtype=np.float32))
    u = np.cross(up, w)
    u /= np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1e-6)
    v = np.cross(w, u)

    ring_off = ca[None, :, None] * u[:, None, :] + sa[None, :, None] * v[:, None, :]
    ring0 = p0[:, None, :] + ring_off
    ring1 = p1[:, None, :] + ring_off

    all_verts = np.concatenate([ring0, ring1], axis=1).reshape(-1, 3)
    nv = 2 * seg
    idx0 = np.arange(seg, dtype=np.int32)
    idx1 = (idx0 + 1) % seg
    t_tris = []
    for s0, s1 in zip(idx0, idx1):
        t_tris.append((s0, s1, seg + s1))
        t_tris.append((s0, seg + s1, seg + s0))

    t_tris_arr = np.array(t_tris, dtype=np.int32)
    offsets = (np.arange(m, dtype=np.int32) * nv)[:, None, None]
    all_tris = (t_tris_arr[None, :, :] + offsets).reshape(-1, 3)

    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(all_verts))
    mesh.vertices.foreach_set("co", all_verts.ravel())
    mesh.loops.add(len(all_tris) * 3)
    mesh.loops.foreach_set("vertex_index", all_tris.ravel())
    mesh.polygons.add(len(all_tris))
    mesh.polygons.foreach_set("loop_start", np.arange(0, len(all_tris) * 3, 3, dtype=np.int32))
    mesh.polygons.foreach_set("loop_total", np.full(len(all_tris), 3, dtype=np.int32))
    mesh.polygons.foreach_set("use_smooth", np.ones(len(all_tris), dtype=bool))
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def compute_aa_sites(a: float, theta_deg: float, bounds_fn) -> list[tuple[float, float]]:
    L_M = a / (2.0 * math.sin(math.radians(theta_deg) * 0.5))
    AM1 = (0.0, L_M)
    AM2 = (0.5 * math.sqrt(3.0) * L_M, 0.5 * L_M)
    sites = []
    for m in range(-4, 5):
        for n in range(-4, 5):
            x = m * AM1[0] + n * AM2[0]
            y = m * AM1[1] + n * AM2[1]
            if bounds_fn(x, y):
                sites.append((x, y))
    return sites


def add_ldos_domes(
    aa_sites: list[tuple[float, float]],
    z_base: float,
    mat_outer: bpy.types.Material,
    mat_core: bpy.types.Material,
    r_outer: float = 0.72,
    h_outer: float = 0.34,
    r_core: float = 0.38,
    h_core: float = 0.44,
) -> None:
    def make_gaussian_dome(name: str, cx: float, cy: float, r_max: float, h_max: float, mat: bpy.types.Material) -> None:
        bm = bmesh.new()
        rings, segs = 14, 32
        apex = bm.verts.new((cx, cy, z_base + h_max))
        ring_verts = []
        for ri in range(1, rings + 1):
            frac = ri / rings
            r = r_max * frac
            z = z_base + h_max * math.exp(-3.1 * frac * frac) * (1.0 - frac ** 4)
            row = [bm.verts.new((cx + r * math.cos(2.0 * math.pi * si / segs), cy + r * math.sin(2.0 * math.pi * si / segs), z)) for si in range(segs)]
            ring_verts.append(row)
        for si in range(segs):
            sj = (si + 1) % segs
            bm.faces.new([apex, ring_verts[0][si], ring_verts[0][sj]])
        for ri in range(rings - 1):
            for si in range(segs):
                sj = (si + 1) % segs
                bm.faces.new([ring_verts[ri][si], ring_verts[ri + 1][si], ring_verts[ri + 1][sj], ring_verts[ri][sj]])
        for f in bm.faces:
            f.smooth = True
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        bm.free()
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        obj.data.materials.append(mat)
        obj.visible_shadow = False

    for idx, (ax, ay) in enumerate(aa_sites):
        make_gaussian_dome(f"LDOS_Outer_{idx}", ax, ay, r_outer, h_outer, mat_outer)
        make_gaussian_dome(f"LDOS_Core_{idx}", ax, ay, r_core, h_core, mat_core)


def project_uv(scene: bpy.types.Scene, cam: bpy.types.Object, xyz: tuple[float, float, float]) -> list[float]:
    co = world_to_camera_view(scene, cam, Vector(xyz))
    return [round(float(co.x), 4), round(float(1.0 - co.y), 4)]


# ---------------------------------------------------------------------------
# Scene 1: Full-3D Dual-Gate Cutaway TBG Device (Panel a, 1600x1300 RGBA)
# ---------------------------------------------------------------------------

def render_device_3d() -> dict:
    t0 = time.time()
    scene, cam = reset_studio(samples=48)

    add_studio_lights(
        scene,
        [
            ((6.8, -10.8, 11.8), 7.8, 2250, (1.0, 0.94, 0.87), (0.0, 0.0, 0.0)),
            ((-9.5, -4.5, 7.5), 6.2, 1300, (0.76, 0.90, 1.0), (0.0, 0.0, 0.0)),
            ((-2.8, 10.8, 7.2), 6.5, 1550, (0.94, 0.98, 1.0), (0.0, 0.0, 0.2)),
        ],
    )

    mat_si = make_pbr_mat("Si_Substrate", "#253447", metallic=0.35, roughness=0.25, coat=0.28)
    mat_sio2 = make_pbr_mat("SiO2_Oxide", "#486888", metallic=0.06, roughness=0.17, coat=0.50)
    mat_graphite = make_pbr_mat("Graphite_BG", "#2F3D50", metallic=0.38, roughness=0.33, coat=0.18)
    # Upgraded glassy translucent pale aquamarine hBN crystals!
    mat_hbn_bot = make_hbn_crystal_mat("hBN_Bottom", "#98CFE0", transmission=0.56, roughness=0.12, coat=0.40, ior=1.48)
    mat_hbn_top = make_hbn_crystal_mat("hBN_Top", "#B6E2EE", transmission=0.80, roughness=0.07, coat=0.48, ior=1.45)
    mat_cr = make_pbr_mat("Cr_Adhesion", "#94A3B8", metallic=0.88, roughness=0.25, coat=0.10)
    mat_au = make_brushed_gold_mat("Au_Electrodes")
    mat_gr_bot_a = make_pbr_mat("Graphene_Bot_Atom", "#145D7A", metallic=0.32, roughness=0.20, coat=0.45)
    mat_gr_bot_b = make_pbr_mat("Graphene_Bot_Bond", "#1B7699", metallic=0.26, roughness=0.24, coat=0.35)
    mat_gr_top_a = make_pbr_mat("Graphene_Top_Atom", "#D68A24", metallic=0.62, roughness=0.18, coat=0.45)
    mat_gr_top_b = make_pbr_mat("Graphene_Top_Bond", "#E09A36", metallic=0.52, roughness=0.22, coat=0.35)

    # Rich saturated cobalt->teal->gold->coral LDOS cloud materials (no AgX pastel washout!)
    mat_ldos_outer = make_ldos_cloud_mat(
        "LDOS_Outer", inner_hex="#D48828", mid_hex="#166785", outer_hex="#103766", peak_opacity=0.44, emission_strength=1.15
    )
    mat_ldos_core = make_ldos_cloud_mat(
        "LDOS_Core", inner_hex="#C24D2C", mid_hex="#DF8924", outer_hex="#1E8BA8", peak_opacity=0.68, emission_strength=1.55
    )

    # 1) Beveled Si / SiO2 wafer substrate
    extrude_polygon_slab("Wafer_Si", chamfer_rect(-5.35, 5.45, -4.45, 4.45, 0.30), -1.35, -0.72, mat_si, bevel=0.06)
    extrude_polygon_slab("Wafer_SiO2", chamfer_rect(-5.30, 5.40, -4.40, 4.40, 0.28), -0.72, -0.48, mat_sio2, bevel=0.03)

    # 2) Exfoliated Graphite Back-Gate (V_bg) with exposed front-left graphite tab + gold contact pad
    graphite_poly = [
        (-4.30, -2.55), (-3.80, -3.45), (3.55, -3.45), (4.10, -2.75),
        (4.10, 2.95), (3.45, 3.55), (-3.55, 3.55), (-4.25, 2.70), (-4.25, -1.55),
        (-4.70, -1.78), (-4.70, -2.55),
    ]
    extrude_polygon_slab("BackGate_Graphite", graphite_poly, -0.48, -0.29, mat_graphite, bevel=0.028)
    # Sleek V_bg gold contact pad on front-left corner
    extrude_polygon_slab("Vbg_Pad_Cr", chamfer_rect(-5.10, -4.32, -3.65, -2.42, 0.08), -0.48, -0.44, mat_cr, bevel=0.008)
    extrude_polygon_slab("Vbg_Pad_Au", chamfer_rect(-5.10, -4.32, -3.65, -2.42, 0.08), -0.44, -0.30, mat_au, bevel=0.02)
    build_stepped_lead(
        "Vbg_Lead_Au",
        [(-4.65, -0.44), (-4.38, -0.44), (-4.20, -0.29), (-3.95, -0.29)],
        y_center=-2.18,
        width_y=0.44,
        thickness=0.11,
        mat=mat_au,
        bevel=0.014,
    )

    # 3) Bottom Translucent Dielectric hBN Slab
    hbn_bot_poly = [
        (-3.95, -2.85), (-3.25, -3.30), (3.45, -3.30), (3.95, -2.55),
        (3.95, 2.65), (3.30, 3.25), (-3.35, 3.25), (-3.95, 2.55),
    ]
    extrude_polygon_slab("hBN_Bottom_Slab", hbn_bot_poly, -0.29, -0.02, mat_hbn_bot, bevel=0.04)

    # 4) HERO: Real Geometric Twisted Bilayer Graphene
    a_lat = 0.32
    theta_deg = 7.341

    def tbg_bounds(x: float, y: float) -> bool:
        return (-3.32 <= x <= 3.38) and (-2.78 <= y <= 2.78) and (abs(x) + abs(y) * 0.72 <= 4.95)

    t_mesh = time.time()
    bot_atoms, bot_b0, bot_b1 = generate_honeycomb_atoms_bonds(a_lat, -theta_deg * 0.5, z=0.06, bounds_fn=tbg_bounds)
    top_atoms, top_b0, top_b1 = generate_honeycomb_atoms_bonds(a_lat, +theta_deg * 0.5, z=0.22, bounds_fn=tbg_bounds)
    build_spheres_fast("TBG_Bot_Atoms", bot_atoms, 0.058, mat_gr_bot_a, u_seg=14, v_ring=8)
    build_cylinders_fast("TBG_Bot_Bonds", bot_b0, bot_b1, 0.025, mat_gr_bot_b, seg=10)
    build_spheres_fast("TBG_Top_Atoms", top_atoms, 0.058, mat_gr_top_a, u_seg=14, v_ring=8)
    build_cylinders_fast("TBG_Top_Bonds", top_b0, top_b1, 0.025, mat_gr_top_b, seg=10)
    log(f"[render_3d] Built TBG bilayer ({len(bot_atoms)+len(top_atoms)} atoms) in {time.time()-t_mesh:.2f}s")

    aa_sites = compute_aa_sites(a_lat, theta_deg, lambda x, y: -2.85 <= x <= 2.85 and -2.55 <= y <= 2.55)
    # Soft glowing LDOS underglow sheet right at z=-0.008 on top of bottom hBN!
    mat_underglow = make_ldos_heatmap_disc_mat("LDOS_Underglow", aa_sites, sigma=0.52, is_transparent_outer=True)
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0.0, 0.0, -0.008))
    ug = bpy.context.object
    ug.scale = (6.6, 5.5, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    ug.data.materials.append(mat_underglow)
    ug.visible_shadow = False

    # Rising 3D quantum LDOS domes at every AA node
    add_ldos_domes(aa_sites, z_base=0.04, mat_outer=mat_ldos_outer, mat_core=mat_ldos_core, r_outer=0.72, h_outer=0.34, r_core=0.38, h_core=0.44)

    # 5) Top Cutaway Translucent Glassy hBN Encapsulation Slab (graphene shines clearly beneath!)
    hbn_top_poly = [
        (-3.82, -2.65), (-3.20, -3.12), (-0.75, -3.12), (-1.45, 3.10), (-3.25, 3.10), (-3.82, 2.45),
    ]
    extrude_polygon_slab("hBN_Top_Cutaway", hbn_top_poly, 0.34, 0.68, mat_hbn_top, bevel=0.036)

    # 6) Brushed Au/Cr Top Gate (V_tg) + sleek stepped lead to back-left pad
    vtg_poly = [(-3.18, -1.68), (-1.45, -1.68), (-1.68, 1.78), (-3.18, 1.78)]
    extrude_polygon_slab("Vtg_Cr", vtg_poly, 0.68, 0.71, mat_cr, bevel=0.008)
    extrude_polygon_slab("Vtg_Au", vtg_poly, 0.71, 0.85, mat_au, bevel=0.022)
    build_stepped_lead(
        "Vtg_Lead_Au",
        [(-4.90, -0.44), (-4.12, -0.44), (-3.96, -0.26), (-3.84, 0.02), (-3.72, 0.68), (-3.05, 0.68)],
        y_center=0.95,
        width_y=0.52,
        thickness=0.12,
        mat=mat_au,
        bevel=0.015,
    )
    extrude_polygon_slab("Vtg_Pad_Cr", chamfer_rect(-5.10, -4.28, 0.38, 1.56, 0.08), -0.48, -0.44, mat_cr, bevel=0.008)
    extrude_polygon_slab("Vtg_Pad_Au", chamfer_rect(-5.10, -4.28, 0.38, 1.56, 0.08), -0.44, -0.30, mat_au, bevel=0.02)

    # 7) Sleek Micro-Fabricated Brushed Au/Cr Side Edge-Contact Electrodes
    for idx, y_lead in enumerate((-1.85, 0.0, 1.85)):
        build_stepped_lead(
            f"EdgeContact_Cr_{idx}",
            [(3.08, 0.18), (3.45, 0.18), (3.94, -0.02), (4.16, -0.29), (4.35, -0.48), (5.00, -0.48)],
            y_center=y_lead,
            width_y=0.44,
            thickness=0.03,
            mat=mat_cr,
            bevel=0.006,
        )
        build_stepped_lead(
            f"EdgeContact_Au_{idx}",
            [(3.08, 0.21), (3.45, 0.21), (3.94, 0.01), (4.16, -0.26), (4.35, -0.45), (5.00, -0.45)],
            y_center=y_lead,
            width_y=0.42,
            thickness=0.10,
            mat=mat_au,
            bevel=0.014,
        )
        extrude_polygon_slab(
            f"EdgePad_Au_{idx}",
            chamfer_rect(4.42, 5.16, y_lead - 0.46, y_lead + 0.46, 0.07),
            -0.45,
            -0.30,
            mat_au,
            bevel=0.02,
        )

    # Centered camera framing with balanced clean margin for Phase 41 callouts
    cam.location = (8.8, -11.4, 9.2)
    aim(cam, (0.05, -0.22, -0.22))
    cam.data.ortho_scale = 14.0

    scene.render.resolution_x = 1600
    scene.render.resolution_y = 1300
    scene.render.resolution_percentage = 100
    out_path = OUT_DIR / "device_3d.png"
    scene.render.filepath = str(out_path)

    bpy.context.view_layer.update()
    L_M = a_lat / (2.0 * math.sin(math.radians(theta_deg) * 0.5))
    # Tight crisp zoom box framing the central exposed AA rosette & AB/BA neighborhood!
    zoom_corners = [
        project_uv(scene, cam, (0.0 - 1.15, 0.0 - 1.15, 0.16)),
        project_uv(scene, cam, (0.0 + 1.15, 0.0 - 1.15, 0.16)),
        project_uv(scene, cam, (0.0 + 1.15, 0.0 + 1.15, 0.16)),
        project_uv(scene, cam, (0.0 - 1.15, 0.0 + 1.15, 0.16)),
    ]
    u0 = min(p[0] for p in zoom_corners)
    u1 = max(p[0] for p in zoom_corners)
    v0 = min(p[1] for p in zoom_corners)
    v1 = max(p[1] for p in zoom_corners)

    anchors = {
        "vtg_top": project_uv(scene, cam, (-2.30, 0.20, 0.85)),
        "hbn_top": project_uv(scene, cam, (-1.85, -2.55, 0.68)),
        "tbg_exposed": project_uv(scene, cam, (0.55, 1.35, 0.24)),
        "aa_node_center": project_uv(scene, cam, (0.0, 0.0, 0.38)),
        "aa_node_front": project_uv(scene, cam, (0.0, -L_M, 0.36)),
        "aa_node_right": project_uv(scene, cam, (0.5 * math.sqrt(3.0) * L_M, 0.5 * L_M, 0.36)),
        "au_contact": project_uv(scene, cam, (4.78, 0.0, -0.30)),
        "hbn_bot": project_uv(scene, cam, (2.25, -3.22, -0.10)),
        "vbg_graphite": project_uv(scene, cam, (-4.70, -3.05, -0.30)),
        "graphite_edge": project_uv(scene, cam, (-1.90, -3.42, -0.38)),
        "sio2_si": project_uv(scene, cam, (-0.30, -4.38, -0.98)),
        "zoom_uv": [round(u0, 4), round(v0, 4), round(u1, 4), round(v1, 4)],
    }

    log("[render_3d] Rendering v2 device_3d.png (1600x1300)...")
    bpy.ops.render.render(write_still=True)
    dt = time.time() - t0
    log(f"[render_3d] Rendered device_3d.png in {dt:.1f}s")
    anchors["render_seconds"] = round(dt, 2)
    return anchors


# ---------------------------------------------------------------------------
# Scene 2: Top-Down 3D Moire Superlattice Zoom Inset (Panel b, 900x900 RGBA)
# ---------------------------------------------------------------------------

def render_moire_top_3d() -> dict:
    t0 = time.time()
    scene, cam = reset_studio(samples=48)

    add_studio_lights(
        scene,
        [
            ((3.5, -4.5, 7.5), 4.5, 1300, (1.0, 0.94, 0.88), (0.0, 0.0, 0.1)),
            ((-4.8, 3.2, 6.2), 4.5, 950, (0.76, 0.90, 1.0), (0.0, 0.0, 0.1)),
            ((0.0, 5.0, 4.2), 4.0, 700, (0.95, 0.99, 1.0), (0.0, 0.0, 0.1)),
        ],
    )

    a_lat = 0.32
    theta_deg = 7.341
    L_M = a_lat / (2.0 * math.sin(math.radians(theta_deg) * 0.5))
    aa_sites = compute_aa_sites(a_lat, theta_deg, lambda x, y: (x * x + y * y) <= (3.5 * 3.5))

    # Analytical LDOS heatmap embedded right onto the pale crystalline hBN backdrop disc!
    mat_backdrop = make_ldos_heatmap_disc_mat("hBN_LDOS_Backdrop", aa_sites, sigma=0.58, base_hex="#EEF5F8", is_transparent_outer=False)
    bpy.ops.mesh.primitive_cylinder_add(vertices=72, radius=4.8, depth=0.12, location=(0.0, 0.0, -0.18))
    bpy.context.object.data.materials.append(mat_backdrop)

    # High-contrast deep ocean teal & burnished gold carbon honeycomb lattices
    mat_gr_bot_a = make_pbr_mat("Moire_Bot_Atom", "#125773", metallic=0.30, roughness=0.22, coat=0.42)
    mat_gr_bot_b = make_pbr_mat("Moire_Bot_Bond", "#186E90", metallic=0.24, roughness=0.26, coat=0.32)
    mat_gr_top_a = make_pbr_mat("Moire_Top_Atom", "#D68A24", metallic=0.58, roughness=0.18, coat=0.45)
    mat_gr_top_b = make_pbr_mat("Moire_Top_Bond", "#E29B34", metallic=0.48, roughness=0.22, coat=0.35)

    def disc_bounds(x: float, y: float) -> bool:
        return (x * x + y * y) <= (4.15 * 4.15)

    t_mesh = time.time()
    bot_atoms, bot_b0, bot_b1 = generate_honeycomb_atoms_bonds(a_lat, -theta_deg * 0.5, z=0.02, bounds_fn=disc_bounds)
    top_atoms, top_b0, top_b1 = generate_honeycomb_atoms_bonds(a_lat, +theta_deg * 0.5, z=0.16, bounds_fn=disc_bounds)
    build_spheres_fast("Moire_Bot_Atoms", bot_atoms, 0.062, mat_gr_bot_a, u_seg=16, v_ring=9)
    build_cylinders_fast("Moire_Bot_Bonds", bot_b0, bot_b1, 0.026, mat_gr_bot_b, seg=10)
    build_spheres_fast("Moire_Top_Atoms", top_atoms, 0.062, mat_gr_top_a, u_seg=16, v_ring=9)
    build_cylinders_fast("Moire_Top_Bonds", top_b0, top_b1, 0.026, mat_gr_top_b, seg=10)
    log(f"[render_3d] Built top-down Moire ({len(bot_atoms)+len(top_atoms)} atoms) in {time.time()-t_mesh:.2f}s")

    # Subtle translucent LDOS domes at AA nodes (leaving carbon hexagons crystal-clear!)
    mat_ldos_outer = make_ldos_cloud_mat("Moire_LDOS_Outer", inner_hex="#DF8924", mid_hex="#1E8BA8", outer_hex="#103766", peak_opacity=0.20, emission_strength=0.95)
    mat_ldos_core = make_ldos_cloud_mat("Moire_LDOS_Core", inner_hex="#C24D2C", mid_hex="#E59835", outer_hex="#1E8BA8", peak_opacity=0.34, emission_strength=1.25)
    add_ldos_domes(aa_sites, z_base=-0.04, mat_outer=mat_ldos_outer, mat_core=mat_ldos_core, r_outer=0.70, h_outer=0.14, r_core=0.36, h_core=0.18)

    cam.location = (0.0, 0.0, 10.0)
    cam.rotation_euler = (0.0, 0.0, 0.0)
    cam.data.ortho_scale = 6.5

    scene.render.resolution_x = 900
    scene.render.resolution_y = 900
    scene.render.resolution_percentage = 100
    out_path = OUT_DIR / "moire_top_3d.png"
    scene.render.filepath = str(out_path)

    bpy.context.view_layer.update()
    ab_site = (0.5 * math.sqrt(3.0) * L_M / 3.0, 0.5 * L_M, 0.16)
    ba_site = (math.sqrt(3.0) * L_M / 3.0, 0.0, 0.16)
    # Exact rhombus vertices in UV for native vector dashed Moire unit cell overlay!
    rhombus_uv = [
        project_uv(scene, cam, (0.0, 0.0, 0.18)),
        project_uv(scene, cam, (0.5 * math.sqrt(3.0) * L_M, 0.5 * L_M, 0.18)),
        project_uv(scene, cam, (0.5 * math.sqrt(3.0) * L_M, -0.5 * L_M, 0.18)),
        project_uv(scene, cam, (0.0, -L_M, 0.18)),
    ]
    anchors = {
        "aa_center": project_uv(scene, cam, (0.0, 0.0, 0.18)),
        "aa_top": project_uv(scene, cam, (0.0, L_M, 0.18)),
        "aa_upper_left": project_uv(scene, cam, (-0.5 * math.sqrt(3.0) * L_M, 0.5 * L_M, 0.18)),
        "ab_site": project_uv(scene, cam, ab_site),
        "ba_site": project_uv(scene, cam, ba_site),
        "rhombus_uv": rhombus_uv,
        "L_M_frac_of_width": round(L_M / 6.5, 4),
    }

    log("[render_3d] Rendering v2 moire_top_3d.png (900x900)...")
    bpy.ops.render.render(write_still=True)
    dt = time.time() - t0
    log(f"[render_3d] Rendered moire_top_3d.png in {dt:.1f}s")
    anchors["render_seconds"] = round(dt, 2)
    return anchors


def main() -> None:
    t_total = time.time()
    dev = render_device_3d()
    top = render_moire_top_3d()
    summary = {
        "device_3d": dev,
        "moire_top_3d": top,
        "total_render_seconds": round(time.time() - t_total, 2),
    }
    (OUT_DIR / "anchors_3d.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    log(f"[render_3d] Total Blender time: {summary['total_render_seconds']}s")


if __name__ == "__main__":
    main()
