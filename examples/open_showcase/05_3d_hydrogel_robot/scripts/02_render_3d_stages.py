"""Render 3 publication-grade Blender 4.3.2 Cycles (AgX) 3D studio stages for Showcase Figure 5.

Outputs (transparent RGBA PNGs):
- stage1_robot_hero.png  (1280 x 1080)  Translucent cutaway helical hydrogel microrobot
- stage2_vascular_nav.png (1440 x 1080) Half-cutaway blood vessel + RBCs + swimming robot + B(t) streamlines
- stage3_release.png     (1280 x 1080)  Target lesion tissue + 808 nm NIR cone + degrading robot + cargo plume
"""
from __future__ import annotations

import json
import math
import random
import time
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector


OUT_DIR = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------


def srgb_to_linear(hex_str: str) -> tuple[float, float, float, float]:
    h = hex_str.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return (_lin(r), _lin(g), _lin(b), 1.0)


def reset_scene(res_x: int, res_y: int, samples: int = 56) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.015
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.max_bounces = 10
    scene.cycles.diffuse_bounces = 4
    scene.cycles.glossy_bounces = 4
    scene.cycles.transmission_bounces = 8
    scene.cycles.transparent_max_bounces = 10
    scene.cycles.volume_bounces = 2
    scene.cycles.caustics_reflective = False
    scene.cycles.caustics_refractive = False

    scene.render.resolution_x = res_x
    scene.render.resolution_y = res_y
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"

    # AgX - Medium High Contrast for crisp scientific studio dynamic range
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.22
    scene.view_settings.gamma = 1.0

    # Clean cool-white studio environment dome
    world = bpy.data.worlds.new("StudioWorld")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = srgb_to_linear("#EEF5FA")
    bg.inputs["Strength"].default_value = 0.55
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def add_area_light(
    name: str,
    location: tuple[float, float, float],
    target: tuple[float, float, float],
    energy: float,
    size: float,
    color_hex: str = "#FFFFFF",
    size_y: float | None = None,
) -> bpy.types.Object:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    ldata.color = srgb_to_linear(color_hex)[:3]
    if size_y is not None:
        ldata.shape = "RECTANGLE"
        ldata.size = size
        ldata.size_y = size_y
    else:
        ldata.shape = "DISK"
        ldata.size = size
    lobj = bpy.data.objects.new(name, ldata)
    bpy.context.collection.objects.link(lobj)
    lobj.location = Vector(location)
    direction = Vector(target) - Vector(location)
    lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return lobj


def setup_studio_lights(target: tuple[float, float, float] = (0.0, 0.0, 0.0), scale: float = 1.0) -> None:
    t = Vector(target)
    # Key warm-white softbox front-left-top
    add_area_light(
        "KeySoftbox",
        tuple(t + Vector((-4.8, -5.2, 5.8)) * scale),
        target,
        energy=290.0 * (scale**2),
        size=4.5 * scale,
        color_hex="#FFFBF5",
    )
    # Cool sky fill right-front
    add_area_light(
        "FillSoftbox",
        tuple(t + Vector((5.8, -3.6, 2.6)) * scale),
        target,
        energy=135.0 * (scale**2),
        size=5.5 * scale,
        color_hex="#EBF5FF",
    )
    # Crisp overhead rim strip for Fresnel hydrogel edge glow
    add_area_light(
        "RimTop",
        tuple(t + Vector((0.8, 5.2, 5.5)) * scale),
        target,
        energy=220.0 * (scale**2),
        size=6.0 * scale,
        size_y=2.2 * scale,
        color_hex="#F0FAFF",
    )
    # Subtle soft underside bounce so dark crevices stay luminous on white page
    add_area_light(
        "UnderBounce",
        tuple(t + Vector((0.0, -2.0, -5.5)) * scale),
        target,
        energy=65.0 * (scale**2),
        size=7.0 * scale,
        color_hex="#F6FAFC",
    )


def setup_camera(
    location: tuple[float, float, float],
    target: tuple[float, float, float],
    lens: float = 55.0,
    ortho_scale: float | None = None,
) -> bpy.types.Object:
    cdata = bpy.data.cameras.new("Camera")
    if ortho_scale is not None:
        cdata.type = "ORTHO"
        cdata.ortho_scale = ortho_scale
    else:
        cdata.type = "PERSP"
        cdata.lens = lens
    cobj = bpy.data.objects.new("Camera", cdata)
    bpy.context.collection.objects.link(cobj)
    cobj.location = Vector(location)
    direction = Vector(target) - Vector(location)
    cobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = cobj
    return cobj


def set_smooth(obj: bpy.types.Object) -> None:
    mesh = obj.data
    if hasattr(mesh, "polygons"):
        for poly in mesh.polygons:
            poly.use_smooth = True


# ---------------------------------------------------------------------------
# Materials (Blender 4.3 Principled BSDF)
# ---------------------------------------------------------------------------


def make_hydrogel_material(
    name: str = "Mat_Hydrogel",
    base_hex: str = "#399CB0",
    transmission: float = 0.45,
    subsurface: float = 0.25,
    coat: float = 0.38,
    roughness: float = 0.15,
    bump_strength: float = 0.08,
    rim_tint_hex: str = "#9CE6F2",
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")

    # Subtle Fresnel edge luminescence blend for authentic hydrated gel look
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.30
    mix_col = nt.nodes.new("ShaderNodeMix")
    mix_col.data_type = "RGBA"
    mix_col.inputs["A"].default_value = srgb_to_linear(base_hex)
    mix_col.inputs["B"].default_value = srgb_to_linear(rim_tint_hex)
    nt.links.new(lw.outputs["Facing"], mix_col.inputs["Factor"])
    nt.links.new(mix_col.outputs["Result"], bsdf.inputs["Base Color"])

    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["IOR"].default_value = 1.37
    bsdf.inputs["Transmission Weight"].default_value = transmission
    bsdf.inputs["Subsurface Weight"].default_value = subsurface
    bsdf.inputs["Subsurface Scale"].default_value = 0.14
    bsdf.inputs["Subsurface Radius"].default_value = (0.35, 0.85, 1.0)
    bsdf.inputs["Coat Weight"].default_value = coat
    bsdf.inputs["Coat Roughness"].default_value = 0.07
    bsdf.inputs["Specular IOR Level"].default_value = 0.55

    # Procedural porous Voronoi micro-dimple bump
    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.feature = "F1"
    vor.inputs["Scale"].default_value = 16.0
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = bump_strength
    bump.inputs["Distance"].default_value = 0.03
    nt.links.new(tex_coord.outputs["Object"], vor.inputs["Vector"])
    nt.links.new(vor.outputs["Distance"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_hydrogel_cutface_material(name: str = "Mat_HydrogelCut") -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = srgb_to_linear("#65BECA")
    bsdf.inputs["Roughness"].default_value = 0.20
    bsdf.inputs["Transmission Weight"].default_value = 0.20
    bsdf.inputs["Subsurface Weight"].default_value = 0.30
    bsdf.inputs["Subsurface Scale"].default_value = 0.10
    bsdf.inputs["Coat Weight"].default_value = 0.35
    return mat


def make_magnetite_material(name: str = "Mat_Fe3O4") -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = srgb_to_linear("#263240")
    bsdf.inputs["Metallic"].default_value = 0.88
    bsdf.inputs["Roughness"].default_value = 0.24
    bsdf.inputs["Coat Weight"].default_value = 0.30
    bsdf.inputs["Coat Roughness"].default_value = 0.12
    return mat


def make_cargo_material(
    name: str = "Mat_Cargo",
    base_hex: str = "#D9562F",
    emit_hex: str = "#FF8B54",
    emit_strength: float = 0.35,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = srgb_to_linear(base_hex)
    bsdf.inputs["Roughness"].default_value = 0.14
    bsdf.inputs["Subsurface Weight"].default_value = 0.22
    bsdf.inputs["Subsurface Scale"].default_value = 0.08
    bsdf.inputs["Coat Weight"].default_value = 0.60
    bsdf.inputs["Coat Roughness"].default_value = 0.05
    bsdf.inputs["Emission Color"].default_value = srgb_to_linear(emit_hex)
    bsdf.inputs["Emission Strength"].default_value = emit_strength
    return mat


def make_vessel_material(
    name: str = "Mat_Vessel",
    base_hex: str = "#E8B0A4",
    bump_scale: float = 10.0,
    bump_strength: float = 0.06,
    transmission: float = 0.08,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")

    bsdf.inputs["Base Color"].default_value = srgb_to_linear(base_hex)
    bsdf.inputs["Roughness"].default_value = 0.28
    bsdf.inputs["Subsurface Weight"].default_value = 0.45
    bsdf.inputs["Subsurface Scale"].default_value = 0.18
    bsdf.inputs["Subsurface Radius"].default_value = (1.0, 0.42, 0.34)
    bsdf.inputs["Transmission Weight"].default_value = transmission
    bsdf.inputs["Coat Weight"].default_value = 0.25
    bsdf.inputs["Coat Roughness"].default_value = 0.16

    tc = nt.nodes.new("ShaderNodeTexCoord")
    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.feature = "SMOOTH_F1"
    vor.inputs["Scale"].default_value = bump_scale
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = bump_strength
    bump.inputs["Distance"].default_value = 0.04
    nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])
    nt.links.new(vor.outputs["Distance"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_rbc_material(name: str = "Mat_RBC") -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = srgb_to_linear("#B83B32")
    bsdf.inputs["Roughness"].default_value = 0.20
    bsdf.inputs["Subsurface Weight"].default_value = 0.30
    bsdf.inputs["Subsurface Scale"].default_value = 0.10
    bsdf.inputs["Subsurface Radius"].default_value = (1.0, 0.20, 0.15)
    bsdf.inputs["Coat Weight"].default_value = 0.55
    bsdf.inputs["Coat Roughness"].default_value = 0.08
    return mat


def make_field_streamline_material(name: str = "Mat_BField") -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = srgb_to_linear("#166785")
    bsdf.inputs["Roughness"].default_value = 0.18
    bsdf.inputs["Coat Weight"].default_value = 0.45
    bsdf.inputs["Emission Color"].default_value = srgb_to_linear("#268CB0")
    bsdf.inputs["Emission Strength"].default_value = 0.35
    bsdf.inputs["Alpha"].default_value = 0.85
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_nir_cone_material(name: str = "Mat_NIR_Cone", intensity: float = 0.42) -> bpy.types.Material:
    """Soft-edged volumetric-feeling translucent 808 nm NIR light beam with zero hard edges."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = srgb_to_linear("#F5A82E")
    emit.inputs["Strength"].default_value = 1.65

    # Soft radial falloff: bright center, zero at silhouette edges (Facing ^ 2.2)
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.5
    inv = nt.nodes.new("ShaderNodeMath")
    inv.operation = "SUBTRACT"
    inv.inputs[0].default_value = 1.0
    nt.links.new(lw.outputs["Facing"], inv.inputs[1])

    pow_edge = nt.nodes.new("ShaderNodeMath")
    pow_edge.operation = "POWER"
    pow_edge.inputs[1].default_value = 2.4
    nt.links.new(inv.outputs["Value"], pow_edge.inputs[0])

    # Soft axial fade from beam emitter to tissue surface using Generated Z
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])

    # Gentle bell fade along Z so top & bottom edges feather smoothly
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.02
    ramp.color_ramp.elements[0].color = (0.25, 0.25, 0.25, 1.0)
    e_mid = ramp.color_ramp.elements.new(0.45)
    e_mid.color = (1.0, 1.0, 1.0, 1.0)
    ramp.color_ramp.elements[-1].position = 0.98
    ramp.color_ramp.elements[-1].color = (0.05, 0.05, 0.05, 1.0)
    nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])

    mul1 = nt.nodes.new("ShaderNodeMath")
    mul1.operation = "MULTIPLY"
    nt.links.new(pow_edge.outputs["Value"], mul1.inputs[0])
    nt.links.new(ramp.outputs["Color"], mul1.inputs[1])

    mul2 = nt.nodes.new("ShaderNodeMath")
    mul2.operation = "MULTIPLY"
    mul2.inputs[1].default_value = intensity
    nt.links.new(mul1.outputs["Value"], mul2.inputs[0])

    nt.links.new(mul2.outputs["Value"], mix.inputs["Fac"])
    nt.links.new(transp.outputs["BSDF"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat


# ---------------------------------------------------------------------------
# Parametric 3D Geometry Builders
# ---------------------------------------------------------------------------


def create_tube_mesh(
    name: str,
    points: list[Vector],
    radii: list[float],
    n_radial: int = 24,
    cap_ends: bool = True,
    mat: bpy.types.Material | None = None,
    cap_mat: bpy.types.Material | None = None,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    if mat is not None:
        obj.data.materials.append(mat)
    if cap_mat is not None:
        obj.data.materials.append(cap_mat)

    bm = bmesh.new()
    n = len(points)
    tangents = []
    for i in range(n):
        if i == 0:
            t = points[1] - points[0]
        elif i == n - 1:
            t = points[-1] - points[-2]
        else:
            t = points[i + 1] - points[i - 1]
        tangents.append(t.normalized())

    ref = Vector((0, 0, 1)) if abs(tangents[0].z) < 0.9 else Vector((1, 0, 0))
    normal = tangents[0].cross(ref).normalized()
    normals = [normal]
    for i in range(1, n):
        rot = tangents[i - 1].rotation_difference(tangents[i])
        n_cur = rot @ normals[-1]
        n_cur = (n_cur - tangents[i] * n_cur.dot(tangents[i])).normalized()
        normals.append(n_cur)

    rings = []
    for i in range(n):
        p = points[i]
        r = radii[i]
        nrm = normals[i]
        bnm = tangents[i].cross(nrm).normalized()
        ring = []
        for j in range(n_radial):
            ang = 2.0 * math.pi * j / n_radial
            v = bm.verts.new(p + r * (math.cos(ang) * nrm + math.sin(ang) * bnm))
            ring.append(v)
        rings.append(ring)

    for i in range(n - 1):
        for j in range(n_radial):
            jn = (j + 1) % n_radial
            f = bm.faces.new((rings[i][j], rings[i + 1][j], rings[i + 1][jn], rings[i][jn]))
            f.smooth = True
            f.material_index = 0

    if cap_ends:
        c0 = bm.verts.new(points[0])
        c1 = bm.verts.new(points[-1])
        cap_idx = 1 if cap_mat is not None else 0
        for j in range(n_radial):
            jn = (j + 1) % n_radial
            f0 = bm.faces.new((c0, rings[0][jn], rings[0][j]))
            f0.smooth = False
            f0.material_index = cap_idx
            f1 = bm.faces.new((c1, rings[-1][j], rings[-1][jn]))
            f1.smooth = False
            f1.material_index = cap_idx

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return obj


def create_sphere(
    name: str,
    loc: Vector,
    radius: float,
    mat: bpy.types.Material,
    subdivisions: int = 3,
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    smooth: bool = True,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdivisions, radius=radius)
    bm.to_mesh(mesh)
    bm.free()
    obj.location = loc
    obj.scale = Vector(scale)
    obj.data.materials.append(mat)
    if smooth:
        set_smooth(obj)
    return obj


def build_helical_robot_assembly(
    parent_name: str,
    mat_hydro: bpy.types.Material,
    mat_cut: bpy.types.Material,
    mat_mag: bpy.types.Material,
    mat_cargo: bpy.types.Material,
    *,
    cutaway: bool = False,
    degrading: bool = False,
    seed: int = 101,
    scale: float = 1.0,
) -> bpy.types.Object:
    """Build a complete multi-component helical hydrogel microrobot parented under an Empty."""
    rng = random.Random(seed)
    root = bpy.data.objects.new(parent_name, None)
    bpy.context.collection.objects.link(root)

    turns = 3.1
    length = 4.5
    n_pts = 150

    def helix_envelope(u: float) -> float:
        base = 0.64 * (0.48 + 0.52 * (math.sin(math.pi * (0.12 + 0.78 * u)) ** 0.55))
        nose = math.cos((u - 0.84) / 0.16 * math.pi * 0.42) if u > 0.84 else 1.0
        swell = (1.0 + 0.24 * max(0.0, (u - 0.42) / 0.58)) if degrading else 1.0
        return base * nose * swell

    def strand_radius(u: float) -> float:
        nose = math.cos((u - 0.84) / 0.16 * math.pi * 0.42) if u > 0.84 else 1.0
        swell = (1.0 + 0.28 * max(0.0, (u - 0.45) / 0.55)) if degrading else 1.0
        return 0.175 * (0.86 + 0.15 * math.sin(u * 26.0 * math.pi)) * (0.55 + 0.45 * nose) * swell

    # Twin helical hydrogel strands
    for s_idx, phase in enumerate((0.0, math.pi)):
        segments = []
        if cutaway and s_idx == 0:
            # Precision cutaway window along front middle turn [0.34 .. 0.66] exposing internal cargo & Fe3O4
            segments = [(0.0, 0.34), (0.66, 1.0)]
        elif degrading and s_idx == 0:
            # Degrading hydrogel opens and fragments near the NIR-irradiated front end
            segments = [(0.0, 0.54), (0.64, 0.78)]
        elif degrading and s_idx == 1:
            segments = [(0.0, 0.66), (0.76, 0.88)]
        else:
            segments = [(0.0, 1.0)]

        for seg_i, (u0, u1) in enumerate(segments):
            k_pts = max(24, int(round(n_pts * (u1 - u0))))
            pts = []
            rads = []
            for k in range(k_pts):
                u = u0 + (u1 - u0) * (k / (k_pts - 1))
                th = u * turns * 2.0 * math.pi + phase
                r_loc = helix_envelope(u)
                z_loc = (u - 0.5) * length
                pts.append(Vector((r_loc * math.cos(th), r_loc * math.sin(th), z_loc)))
                rads.append(strand_radius(u))
            tube = create_tube_mesh(
                f"{parent_name}_Strand_{s_idx}_{seg_i}",
                pts,
                rads,
                n_radial=26,
                cap_ends=True,
                mat=mat_hydro,
                cap_mat=mat_cut if (cutaway or degrading) else mat_hydro,
            )
            tube.parent = root

    # Interconnected porous cross-struts linking the twin helices
    strut_fracs = [0.10 + 0.082 * i for i in range(10)]
    for i, frac in enumerate(strut_fracs):
        if cutaway and 0.34 < frac < 0.65:
            continue
        if degrading and frac > 0.58:
            continue
        th = frac * turns * 2.0 * math.pi
        r_loc = helix_envelope(frac)
        z_loc = (frac - 0.5) * length
        p0 = Vector((r_loc * math.cos(th), r_loc * math.sin(th), z_loc))
        p1 = Vector((-r_loc * math.cos(th), -r_loc * math.sin(th), z_loc))
        s_pts = []
        s_rads = []
        for k in range(12):
            s = k / 11.0
            arch = Vector((0.0, 0.0, 0.14 * math.sin(math.pi * s)))
            s_pts.append(p0.lerp(p1, s) + arch)
            s_rads.append(0.062 * (1.0 - 0.22 * math.sin(math.pi * s)))
        strut = create_tube_mesh(
            f"{parent_name}_Strut_{i}",
            s_pts,
            s_rads,
            n_radial=14,
            cap_ends=True,
            mat=mat_hydro,
        )
        strut.parent = root

    # Rounded hydrodynamic nose tip + propulsion tail ring
    if not degrading:
        tip = create_sphere(
            f"{parent_name}_NoseTip",
            Vector((0.0, 0.0, length * 0.5 + 0.04)),
            radius=0.18,
            mat=mat_hydro,
            subdivisions=3,
            scale=(1.0, 1.0, 1.45),
        )
        tip.parent = root

    tail_r = helix_envelope(0.0)
    tail_pts = []
    tail_rads = []
    for k in range(37):
        ang = 2.0 * math.pi * k / 36.0
        tail_pts.append(Vector((tail_r * math.cos(ang), tail_r * math.sin(ang), -length * 0.5)))
        tail_rads.append(0.085)
    tail = create_tube_mesh(f"{parent_name}_TailRing", tail_pts, tail_rads, n_radial=16, cap_ends=False, mat=mat_hydro)
    tail.parent = root

    # Embedded Fe3O4 magnetic nanoparticles (dark faceted octahedra/icosahedra inside and along strands)
    n_mag = 74 if cutaway else 42
    for i in range(n_mag):
        u = 0.06 + 0.86 * (i / max(1, n_mag - 1))
        phase = 0.0 if (i % 2 == 0) else math.pi
        if cutaway and phase == 0.0 and 0.33 < u < 0.67:
            # Place several right along the cut cross-section edges
            u = 0.325 if i % 4 == 0 else 0.675
        if degrading and u > 0.72:
            continue
        th = u * turns * 2.0 * math.pi + phase
        r_loc = helix_envelope(u)
        sr = strand_radius(u)
        ang = rng.uniform(0.0, 2.0 * math.pi)
        radial_off = rng.uniform(0.45, 0.90) * sr if cutaway else rng.uniform(0.15, 0.72) * sr
        pos = Vector((
            (r_loc + radial_off * math.cos(ang)) * math.cos(th),
            (r_loc + radial_off * math.cos(ang)) * math.sin(th),
            (u - 0.5) * length + radial_off * math.sin(ang),
        ))
        np_obj = create_sphere(
            f"{parent_name}_Fe3O4_{i}",
            pos,
            radius=rng.uniform(0.064, 0.094) if cutaway else rng.uniform(0.052, 0.082),
            mat=mat_mag,
            subdivisions=1,  # Faceted crystalline magnetite look!
            smooth=False,
        )
        np_obj.rotation_euler = Euler((rng.uniform(0, 6.28), rng.uniform(0, 6.28), rng.uniform(0, 6.28)))
        np_obj.parent = root

    # Therapeutic cargo nanospheres tucked inside the porous core & cutaway cavity
    n_cargo = 82 if cutaway else (46 if not degrading else 32)
    for i in range(n_cargo):
        u = 0.09 + 0.79 * (i / max(1, n_cargo - 1))
        if degrading and u > 0.62:
            continue
        th = u * turns * 2.0 * math.pi + rng.uniform(0.0, 2.0 * math.pi)
        r_loc = helix_envelope(u) * rng.uniform(0.08, 0.76)
        z_loc = (u - 0.5) * length + rng.uniform(-0.14, 0.14)
        c_obj = create_sphere(
            f"{parent_name}_Cargo_{i}",
            Vector((r_loc * math.cos(th), r_loc * math.sin(th), z_loc)),
            radius=rng.uniform(0.068, 0.105),
            mat=mat_cargo,
            subdivisions=2,
            smooth=True,
        )
        c_obj.parent = root

    root.scale = Vector((scale, scale, scale))
    return root


def create_biconcave_rbc(
    name: str,
    loc: Vector,
    rot_euler: tuple[float, float, float],
    radius: float,
    mat: bpy.types.Material,
) -> bpy.types.Object:
    """Physiological Evans & Fung (1972) biconcave discoid red blood cell mesh."""
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)

    bm = bmesh.new()
    n_u = 32  # azimuth
    n_v = 24  # profile from top center to bottom center
    c0, c1, c2 = 0.207, 2.003, -1.123

    # Build smooth closed parametric profile t in [-pi/2, pi/2] where r = cos(t), sign = sin(t)
    rings = []
    v_top = bm.verts.new(Vector((0.0, 0.0, 0.5 * c0 * radius)))
    v_bot = bm.verts.new(Vector((0.0, 0.0, -0.5 * c0 * radius)))

    for iv in range(1, n_v):
        # Parameter s in (0, pi): 0=top center, pi/2=equator, pi=bottom center
        s = math.pi * iv / n_v
        rr = math.sin(s)  # 0 -> 1 -> 0
        # Evans & Fung thickness profile
        sq = max(0.0, 1.0 - rr * rr)
        h = 0.5 * math.sqrt(sq) * (c0 + c1 * (rr**2) + c2 * (rr**4))
        z = (h if s <= math.pi * 0.5 else -h) * radius
        r_phys = rr * radius
        ring = []
        for iu in range(n_u):
            ang = 2.0 * math.pi * iu / n_u
            ring.append(bm.verts.new(Vector((r_phys * math.cos(ang), r_phys * math.sin(ang), z))))
        rings.append(ring)

    # Top cap
    for iu in range(n_u):
        iun = (iu + 1) % n_u
        f = bm.faces.new((v_top, rings[0][iu], rings[0][iun]))
        f.smooth = True
    # Body quads
    for ir in range(len(rings) - 1):
        for iu in range(n_u):
            iun = (iu + 1) % n_u
            f = bm.faces.new((rings[ir][iu], rings[ir + 1][iu], rings[ir + 1][iun], rings[ir][iun]))
            f.smooth = True
    # Bottom cap
    for iu in range(n_u):
        iun = (iu + 1) % n_u
        f = bm.faces.new((v_bot, rings[-1][iun], rings[-1][iu]))
        f.smooth = True

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    obj.location = loc
    obj.rotation_euler = Euler(rot_euler)
    return obj


def create_cutaway_vessel(
    name: str,
    mat_outer: bpy.types.Material,
    mat_inner: bpy.types.Material,
    mat_cut: bpy.types.Material,
) -> tuple[bpy.types.Object, list[Vector], list[Vector]]:
    """Build a gracefully curved organic half-cutaway blood vessel lumen with beveled wall thickness."""
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat_outer)  # 0
    obj.data.materials.append(mat_inner)  # 1
    obj.data.materials.append(mat_cut)    # 2

    n_long = 72
    n_arc = 36
    r_in = 1.28
    r_out = 1.60

    # Smooth graceful S-curve centerline from lower-left to upper-right
    centers: list[Vector] = []
    tangents: list[Vector] = []
    for i in range(n_long):
        u = i / (n_long - 1)
        x = (u - 0.5) * 9.2
        y = 0.55 * math.sin(u * math.pi * 1.15 - 0.4)
        z = -0.75 + 1.50 * u + 0.32 * math.sin(u * math.pi * 1.4)
        centers.append(Vector((x, y, z)))

    for i in range(n_long):
        if i == 0:
            t = centers[1] - centers[0]
        elif i == n_long - 1:
            t = centers[-1] - centers[-2]
        else:
            t = centers[i + 1] - centers[i - 1]
        tangents.append(t.normalized())

    # Cutaway angular sector: keep back & bottom walls (open towards camera at -Y, slightly +Z)
    # Local frame: normal = +Y (away from camera), binormal = +Z (up)
    # Angle phi = 0 is +Y (back), phi = pi/2 is +Z (top), phi = -pi/2 is -Z (bottom)
    phi_start = math.radians(-112.0)  # front-bottom lip
    phi_end = math.radians(102.0)     # top-back lip

    bm = bmesh.new()
    outer_rings = []
    inner_rings = []

    for i in range(n_long):
        u = i / (n_long - 1)
        t = tangents[i]
        # Stable frame: binormal close to global +Z
        up_ref = Vector((0.0, 0.0, 1.0))
        back = up_ref.cross(t).normalized()  # roughly +Y (back wall away from camera at -Y)
        if back.y < 0:
            back = -back
        up = t.cross(back).normalized()
        if up.z < 0:
            up = -up

        o_ring = []
        i_ring = []
        # Subtle organic radius breathing along vessel length
        pulse = 1.0 + 0.035 * math.sin(u * 4.0 * math.pi)
        for j in range(n_arc):
            frac = j / (n_arc - 1)
            phi = phi_start + (phi_end - phi_start) * frac
            dir_v = math.cos(phi) * back + math.sin(phi) * up
            # Smoothly taper edges slightly for realistic rounded cutaway wall
            o_ring.append(bm.verts.new(centers[i] + (r_out * pulse) * dir_v))
            i_ring.append(bm.verts.new(centers[i] + (r_in * pulse) * dir_v))
        outer_rings.append(o_ring)
        inner_rings.append(i_ring)

    # Outer wall (material 0), inner lumen lining (material 1), longitudinal cutaway lips (material 2)
    for i in range(n_long - 1):
        for j in range(n_arc - 1):
            fo = bm.faces.new((outer_rings[i][j], outer_rings[i + 1][j], outer_rings[i + 1][j + 1], outer_rings[i][j + 1]))
            fo.smooth = True
            fo.material_index = 0

            fi = bm.faces.new((inner_rings[i][j + 1], inner_rings[i + 1][j + 1], inner_rings[i + 1][j], inner_rings[i][j]))
            fi.smooth = True
            fi.material_index = 1

        # Bottom cutaway face (j=0) and top cutaway face (j=n_arc-1)
        fb = bm.faces.new((outer_rings[i][0], inner_rings[i][0], inner_rings[i + 1][0], outer_rings[i + 1][0]))
        fb.smooth = False
        fb.material_index = 2

        ft = bm.faces.new((inner_rings[i][-1], outer_rings[i][-1], outer_rings[i + 1][-1], inner_rings[i + 1][-1]))
        ft.smooth = False
        ft.material_index = 2

    # End wall cross-section caps at i=0 and i=n_long-1
    for j in range(n_arc - 1):
        f0 = bm.faces.new((outer_rings[0][j + 1], inner_rings[0][j + 1], inner_rings[0][j], outer_rings[0][j]))
        f0.smooth = False
        f0.material_index = 2

        f1 = bm.faces.new((inner_rings[-1][j + 1], outer_rings[-1][j + 1], outer_rings[-1][j], inner_rings[-1][j]))
        f1.smooth = False
        f1.material_index = 2

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return obj, centers, tangents


# ---------------------------------------------------------------------------
# Stage 1 Render: Translucent Cutaway Helical Hydrogel Microrobot
# ---------------------------------------------------------------------------


def render_stage1(out_path: Path, samples: int = 56) -> float:
    t0 = time.perf_counter()
    reset_scene(1280, 1080, samples=samples)

    mat_hydro = make_hydrogel_material(
        "Mat_Hydrogel_S1",
        base_hex="#399CB0",
        transmission=0.45,
        subsurface=0.26,
        coat=0.40,
        roughness=0.14,
        bump_strength=0.08,
        rim_tint_hex="#A4ECF7",
    )
    mat_cut = make_hydrogel_cutface_material("Mat_HydrogelCut_S1")
    mat_mag = make_magnetite_material("Mat_Fe3O4_S1")
    mat_cargo = make_cargo_material("Mat_Cargo_S1", base_hex="#D9542C", emit_hex="#FF945E", emit_strength=0.38)

    robot = build_helical_robot_assembly(
        "Stage1_Robot",
        mat_hydro,
        mat_cut,
        mat_mag,
        mat_cargo,
        cutaway=True,
        degrading=False,
        seed=42,
        scale=1.0,
    )
    # Orient in a true heroic 3/4 broadside diagonal (tail lower-left -> tapered nose upper-right)
    # Robot local +Z points along (1.0, 0.24, 0.36) so all 3 helical turns & central cutaway face camera (-Y)
    axis_dir = Vector((1.0, 0.24, 0.36)).normalized()
    quat = axis_dir.to_track_quat("Z", "Y")
    # Roll slightly around robot's own axis so the front cutaway opens directly toward the camera (-Y)
    roll = Matrix.Rotation(math.radians(-35.0), 4, axis_dir).to_quaternion()
    robot.rotation_mode = "QUATERNION"
    robot.rotation_quaternion = roll @ quat
    # Center cleanly with breathing room at top-left for Panel 'a' + title
    robot.location = Vector((0.05, 0.0, -0.25))

    setup_studio_lights(target=(0.05, 0.0, -0.20), scale=1.05)
    # Extra crisp specular backlight specifically highlighting the translucent teal hydrogel pores
    add_area_light("GelRimGlow", (-2.2, 4.2, -1.0), (0.05, 0.0, -0.20), energy=165.0, size=3.8, color_hex="#C4F4FF")

    setup_camera(location=(0.0, -7.8, 1.15), target=(0.0, 0.0, 0.02), lens=58.0)

    bpy.context.scene.render.filepath = str(out_path)
    bpy.ops.render.render(write_still=True)
    return time.perf_counter() - t0


# ---------------------------------------------------------------------------
# Stage 2 Render: Rotating Magnetic Field B(t) Vascular Navigation
# ---------------------------------------------------------------------------


def render_stage2(out_path: Path, samples: int = 56) -> float:
    t0 = time.perf_counter()
    reset_scene(1440, 1080, samples=samples)

    mat_vessel_out = make_vessel_material("Mat_VesselOut", base_hex="#EBB7AC", bump_scale=10.0, bump_strength=0.05, transmission=0.08)
    mat_vessel_in = make_vessel_material("Mat_VesselIn", base_hex="#DF9C90", bump_scale=14.0, bump_strength=0.07, transmission=0.04)
    mat_vessel_cut = make_vessel_material("Mat_VesselCut", base_hex="#D6867A", bump_scale=18.0, bump_strength=0.02, transmission=0.02)
    mat_rbc = make_rbc_material("Mat_RBC_S2")
    mat_hydro = make_hydrogel_material(
        "Mat_Hydrogel_S2",
        base_hex="#3398AD",
        transmission=0.45,
        subsurface=0.25,
        coat=0.40,
        roughness=0.14,
        bump_strength=0.07,
        rim_tint_hex="#A8EFFA",
    )
    mat_cut = make_hydrogel_cutface_material("Mat_HydrogelCut_S2")
    mat_mag = make_magnetite_material("Mat_Fe3O4_S2")
    mat_cargo = make_cargo_material("Mat_Cargo_S2", base_hex="#D9542C", emit_hex="#FF945E", emit_strength=0.40)
    mat_bfield = make_field_streamline_material("Mat_BField_S2")

    vessel, centers, tangents = create_cutaway_vessel(
        "BloodVessel_Cutaway",
        mat_vessel_out,
        mat_vessel_in,
        mat_vessel_cut,
    )
    vessel.location = Vector((0.0, 0.0, -0.35))

    # Place swimming helical hydrogel microrobot prominently inside the middle lumen
    mid_idx = int(len(centers) * 0.50)
    robot_pos = centers[mid_idx] + Vector((0.0, -0.08, -0.32))
    robot_tan = tangents[mid_idx]

    robot = build_helical_robot_assembly(
        "Stage2_Robot",
        mat_hydro,
        mat_cut,
        mat_mag,
        mat_cargo,
        cutaway=False,
        degrading=False,
        seed=77,
        scale=0.62,
    )
    robot.location = robot_pos
    # Align robot +Z axis with vessel flow tangent (swimming upstream-right)
    robot.rotation_euler = robot_tan.to_track_quat("Z", "Y").to_euler()

    # Place 15 authentic biconcave red blood cells flowing naturally inside the lumen
    rng = random.Random(2026)
    rbc_placements = [
        (0.10, -0.25, 0.35), (0.16, 0.25, -0.38), (0.21, -0.30, -0.10),
        (0.26, 0.20, 0.42),  (0.32, 0.38, -0.45), (0.37, -0.18, 0.52),
        (0.42, 0.42, -0.48), (0.58, 0.40, 0.48),  (0.64, -0.18, -0.50),
        (0.69, 0.32, -0.18), (0.74, -0.24, 0.35), (0.80, 0.22, -0.42),
        (0.85, -0.28, 0.08), (0.90, 0.26, 0.36),  (0.94, -0.12, -0.32),
    ]
    for idx, (u_frac, y_off, z_off) in enumerate(rbc_placements):
        ci = int(round(u_frac * (len(centers) - 1)))
        c_pt = centers[ci] + Vector((0.0, y_off, z_off - 0.35))
        create_biconcave_rbc(
            f"RBC_{idx}",
            c_pt,
            (
                rng.uniform(0.3, 2.7),
                rng.uniform(0.2, 2.8),
                rng.uniform(0.0, 6.28),
            ),
            radius=rng.uniform(0.30, 0.38),
            mat=mat_rbc,
        )

    # Dashed 3D helical rotating magnetic field B(t) streamlines coiling gracefully around the vessel!
    n_stream = 2
    for st in range(n_stream):
        phase0 = st * math.pi
        # Build clean dashed segments (9 dashes per coil)
        n_dashes = 10
        for d in range(n_dashes):
            u_start = 0.14 + (0.72 / n_dashes) * d
            u_end = u_start + (0.72 / n_dashes) * 0.62
            pts = []
            rads = []
            for k in range(14):
                u = u_start + (u_end - u_start) * (k / 13.0)
                ci_f = u * (len(centers) - 1)
                ci0 = min(len(centers) - 2, int(ci_f))
                frac = ci_f - ci0
                c_pt = centers[ci0].lerp(centers[ci0 + 1], frac) + Vector((0.0, 0.0, -0.35))
                t_vec = tangents[ci0].lerp(tangents[ci0 + 1], frac).normalized()
                up_ref = Vector((0.0, 0.0, 1.0))
                back = up_ref.cross(t_vec).normalized()
                up = t_vec.cross(back).normalized()
                ang = u * 2.4 * 2.0 * math.pi + phase0
                r_coil = 1.98
                pts.append(c_pt + r_coil * (math.cos(ang) * back + math.sin(ang) * up))
                # Gentle tapered ends on each dashed ribbon
                taper = 1.0 if 1 <= k <= 12 else 0.72
                rads.append(0.048 * taper)
            create_tube_mesh(
                f"BField_Coil_{st}_{d}",
                pts,
                rads,
                n_radial=12,
                cap_ends=True,
                mat=mat_bfield,
            )

    setup_studio_lights(target=(0.0, 0.0, -0.25), scale=1.45)
    setup_camera(location=(0.0, -11.4, 2.25), target=(0.0, 0.0, 0.15), lens=54.0)

    bpy.context.scene.render.filepath = str(out_path)
    bpy.ops.render.render(write_still=True)
    return time.perf_counter() - t0


# ---------------------------------------------------------------------------
# Stage 3 Render: 808 nm NIR / pH 5.5 Triggered On-Demand Release
# ---------------------------------------------------------------------------


def create_lesion_tissue_bed(
    mat_bed: bpy.types.Material,
    mat_lesion: bpy.types.Material,
    mat_cut: bpy.types.Material,
) -> None:
    """Sculpted translucent cross-section tissue bed topped with lush organic tumor/lesion cell lobules."""
    # 1) Translucent cross-sectional tissue substrate slab (curved organic mound)
    mesh = bpy.data.meshes.new("TissueSlab")
    obj = bpy.data.objects.new("TissueSlab", mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat_bed)
    obj.data.materials.append(mat_cut)

    nx, ny = 42, 26
    w, d, h_base = 6.8, 4.2, 1.35
    bm = bmesh.new()
    top_grid = []
    bot_grid = []

    for iy in range(ny):
        v = iy / (ny - 1)
        y = (v - 0.5) * d
        t_row = []
        b_row = []
        for ix in range(nx):
            u = ix / (nx - 1)
            x = (u - 0.5) * w
            # Gentle rounded tissue dome rising slightly toward the central lesion bed
            r2 = (x / 2.6) ** 2 + (y / 2.0) ** 2
            mound = 0.52 * math.exp(-0.85 * r2)
            ripple = 0.06 * math.sin(x * 2.4) * math.cos(y * 2.6)
            edge_drop = -0.22 * ((2.0 * u - 1.0) ** 4)
            z_top = -0.75 + mound + ripple + edge_drop
            z_bot = -0.75 - h_base + 0.12 * math.sin(u * math.pi)
            t_row.append(bm.verts.new(Vector((x, y, z_top))))
            b_row.append(bm.verts.new(Vector((x, y, z_bot))))
        top_grid.append(t_row)
        bot_grid.append(b_row)

    # Top & bottom faces
    for iy in range(ny - 1):
        for ix in range(nx - 1):
            ft = bm.faces.new((top_grid[iy][ix], top_grid[iy][ix + 1], top_grid[iy + 1][ix + 1], top_grid[iy + 1][ix]))
            ft.smooth = True
            ft.material_index = 0
            fb = bm.faces.new((bot_grid[iy][ix + 1], bot_grid[iy][ix], bot_grid[iy + 1][ix], bot_grid[iy + 1][ix + 1]))
            fb.smooth = True
            fb.material_index = 0

    # Front cross-section slice (iy = 0) & side walls (translucent cut tissue)
    for ix in range(nx - 1):
        ff = bm.faces.new((bot_grid[0][ix], bot_grid[0][ix + 1], top_grid[0][ix + 1], top_grid[0][ix]))
        ff.smooth = False
        ff.material_index = 1
        fr = bm.faces.new((top_grid[-1][ix], top_grid[-1][ix + 1], bot_grid[-1][ix + 1], bot_grid[-1][ix]))
        fr.smooth = False
        fr.material_index = 1
    for iy in range(ny - 1):
        fl = bm.faces.new((top_grid[iy][0], bot_grid[iy][0], bot_grid[iy + 1][0], top_grid[iy + 1][0]))
        fl.smooth = False
        fl.material_index = 1
        fr2 = bm.faces.new((bot_grid[iy][-1], top_grid[iy][-1], top_grid[iy + 1][-1], bot_grid[iy + 1][-1]))
        fr2.smooth = False
        fr2.material_index = 1

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()

    # 2) Organic packed cellular tumor/lesion lobules across the upper tissue surface
    rng = random.Random(303)
    for ix in range(-6, 7):
        for iy in range(-3, 4):
            x = ix * 0.48 + rng.uniform(-0.14, 0.14)
            y = iy * 0.48 + rng.uniform(-0.14, 0.14)
            if abs(x) > 3.05 or abs(y) > 1.75:
                continue
            r2 = (x / 2.6) ** 2 + (y / 2.0) ** 2
            mound = 0.52 * math.exp(-0.85 * r2)
            edge_drop = -0.22 * ((x / 3.4) ** 4)
            z = -0.78 + mound + edge_drop
            dist_lesion = math.hypot(x - 0.15, y + 0.1)
            use_mat = mat_lesion if dist_lesion < 1.75 else mat_bed
            rad = rng.uniform(0.24, 0.34) * (1.12 if dist_lesion < 1.5 else 0.96)
            lob = create_sphere(
                f"TissueCell_{ix}_{iy}",
                Vector((x, y, z)),
                radius=rad,
                mat=use_mat,
                subdivisions=2,
                scale=(1.15, 1.10, 0.62),
                smooth=True,
            )
            lob.rotation_euler = Euler((0.0, 0.0, rng.uniform(0, 6.28)))


def create_nir_beam_cones(mat_inner: bpy.types.Material, mat_outer: bpy.types.Material) -> None:
    """Create nested soft-feathered translucent 808 nm NIR light cones illuminating the anchored robot."""
    origin = Vector((-1.95, -0.35, 3.65))
    target = Vector((0.20, 0.0, -0.15))
    axis = target - origin
    height = axis.length
    mid = (origin + target) * 0.5
    rot = (-axis).to_track_quat("Z", "Y").to_euler()

    for name, r_top, r_bot, mat in (
        ("NIR_Cone_Outer", 0.34, 1.75, mat_outer),
        ("NIR_Cone_Inner", 0.20, 1.15, mat_inner),
    ):
        mesh = bpy.data.meshes.new(name)
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.collection.objects.link(obj)
        bm = bmesh.new()
        bmesh.ops.create_cone(
            bm,
            cap_ends=False,
            cap_tris=False,
            segments=48,
            radius1=r_bot,
            radius2=r_top,
            depth=height,
        )
        bm.to_mesh(mesh)
        bm.free()
        set_smooth(obj)
        obj.location = mid
        obj.rotation_euler = rot
        obj.data.materials.append(mat)
        # Prevent light cones from casting opaque shadows!
        obj.visible_shadow = False


def render_stage3(out_path: Path, samples: int = 56) -> float:
    t0 = time.perf_counter()
    reset_scene(1280, 1080, samples=samples)

    mat_bed = make_vessel_material("Mat_TissueBed", base_hex="#E5ABA0", bump_scale=12.0, bump_strength=0.05, transmission=0.05)
    mat_lesion = make_vessel_material("Mat_Lesion", base_hex="#CF7667", bump_scale=16.0, bump_strength=0.08, transmission=0.06)
    mat_tcut = make_vessel_material("Mat_TissueCut", base_hex="#DDA095", bump_scale=18.0, bump_strength=0.03, transmission=0.32)

    mat_hydro = make_hydrogel_material(
        "Mat_Hydrogel_S3",
        base_hex="#47B2C4",
        transmission=0.52,
        subsurface=0.30,
        coat=0.35,
        roughness=0.16,
        bump_strength=0.10,
        rim_tint_hex="#C6F5FA",
    )
    mat_cut = make_hydrogel_cutface_material("Mat_HydrogelCut_S3")
    mat_mag = make_magnetite_material("Mat_Fe3O4_S3")
    mat_cargo_coral = make_cargo_material("Mat_CargoCoral_S3", base_hex="#D94D28", emit_hex="#FF8A52", emit_strength=0.55)
    mat_cargo_gold = make_cargo_material("Mat_CargoGold_S3", base_hex="#E89228", emit_hex="#FFD166", emit_strength=0.55)

    create_lesion_tissue_bed(mat_bed, mat_lesion, mat_tcut)

    # Swelling & partially degrading helical hydrogel microrobot anchored softly on the lesion surface
    robot = build_helical_robot_assembly(
        "Stage3_Robot",
        mat_hydro,
        mat_cut,
        mat_mag,
        mat_cargo_coral,
        cutaway=False,
        degrading=True,
        seed=88,
        scale=0.68,
    )
    robot.location = Vector((-0.05, 0.05, 0.45))
    robot.rotation_euler = Euler((math.radians(78.0), math.radians(-16.0), math.radians(-22.0)))

    # Detached swollen hydrogel degradation fragments drifting near the NIR focal zone
    rng = random.Random(808)
    for i in range(18):
        ang = rng.uniform(0.0, 2.0 * math.pi)
        rad = rng.uniform(0.45, 1.65)
        pos = Vector((
            0.35 + rad * math.cos(ang),
            rng.uniform(-0.85, 0.75),
            0.15 + rng.uniform(-0.25, 0.95),
        ))
        frag = create_sphere(
            f"HydrogelFrag_{i}",
            pos,
            radius=rng.uniform(0.065, 0.145),
            mat=mat_hydro,
            subdivisions=2,
            scale=(rng.uniform(0.7, 1.5), rng.uniform(0.6, 1.3), rng.uniform(0.5, 1.2)),
            smooth=True,
        )
        frag.rotation_euler = Euler((rng.uniform(0, 6.28), rng.uniform(0, 6.28), rng.uniform(0, 6.28)))

    # Radiant plume of released therapeutic drug nanospheres bursting outward + penetrating into tissue bed!
    # 1) Plume cloud radiating from degrading robot pores
    for i in range(88):
        theta = rng.uniform(0.0, 2.0 * math.pi)
        phi = rng.uniform(-0.35, 1.15)
        dist = rng.uniform(0.35, 2.15)
        pos = Vector((
            0.25 + dist * math.cos(theta) * math.cos(phi) * 1.12,
            -0.05 + dist * math.sin(theta) * math.cos(phi) * 0.75,
            0.30 + dist * math.sin(phi) * 0.72,
        ))
        # Keep above tissue surface for airborne plume
        if pos.z < -0.22:
            pos.z = rng.uniform(-0.18, 0.35)
        mat_c = mat_cargo_coral if (i % 3 != 0) else mat_cargo_gold
        create_sphere(
            f"PlumeDrug_{i}",
            pos,
            radius=rng.uniform(0.052, 0.088),
            mat=mat_c,
            subdivisions=2,
            smooth=True,
        )

    # 2) Tissue-penetrating drug spheres embedded right inside the translucent front lesion cutaway!
    for i in range(44):
        x = rng.uniform(-1.55, 1.85)
        y = rng.uniform(-2.02, -1.25)  # Close to front cutaway face so clearly visible inside translucent tissue!
        depth = rng.uniform(0.10, 0.95)
        r2 = (x / 2.6) ** 2 + (y / 2.0) ** 2
        z_surf = -0.75 + 0.52 * math.exp(-0.85 * r2)
        pos = Vector((x, y, z_surf - depth))
        mat_c = mat_cargo_coral if (i % 2 == 0) else mat_cargo_gold
        create_sphere(
            f"PenetratedDrug_{i}",
            pos,
            radius=rng.uniform(0.055, 0.082),
            mat=mat_c,
            subdivisions=2,
            smooth=True,
        )

    # 808 nm NIR golden-amber translucent light beam cone + warm localized NIR spotlight!
    mat_nir_inner = make_nir_cone_material("Mat_NIR_Inner", intensity=0.34)
    mat_nir_outer = make_nir_cone_material("Mat_NIR_Outer", intensity=0.20)
    create_nir_beam_cones(mat_nir_inner, mat_nir_outer)

    # Dedicated warm amber NIR focal illumination on robot & lesion bed
    add_area_light("NIR_FocalGlow", (-1.8, -0.4, 3.3), (0.2, 0.0, -0.1), energy=190.0, size=1.4, color_hex="#FFBA42")

    setup_studio_lights(target=(0.0, 0.0, -0.15), scale=1.15)
    setup_camera(location=(0.10, -8.3, 2.05), target=(0.05, 0.0, 0.15), lens=54.0)

    bpy.context.scene.render.filepath = str(out_path)
    bpy.ops.render.render(write_still=True)
    return time.perf_counter() - t0


def main() -> None:
    import sys

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    timings_path = OUT_DIR / "blender_timings.json"
    timings = json.loads(timings_path.read_text(encoding="utf-8")) if timings_path.is_file() else {}
    only = None
    if "--only" in sys.argv:
        idx = sys.argv.index("--only")
        if idx + 1 < len(sys.argv):
            only = sys.argv[idx + 1]

    if only in (None, "stage1"):
        timings["stage1_robot_hero_s"] = round(render_stage1(OUT_DIR / "stage1_robot_hero.png", samples=56), 2)
    if only in (None, "stage2"):
        timings["stage2_vascular_nav_s"] = round(render_stage2(OUT_DIR / "stage2_vascular_nav.png", samples=56), 2)
    if only in (None, "stage3"):
        timings["stage3_release_s"] = round(render_stage3(OUT_DIR / "stage3_release.png", samples=56), 2)
    timings_path.write_text(json.dumps(timings, indent=2), encoding="utf-8")
    print("BLENDER_RENDER_COMPLETE:", json.dumps(timings))


if __name__ == "__main__":
    main()
