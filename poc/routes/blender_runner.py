"""Route C: Headless Blender 4.3.2 CPU-only scientific renderer.

Invoked inside Blender via:
  blender --background --factory-startup --python poc/routes/blender_runner.py -- <job.json>

Forces CPU Cycles + OpenImageDenoise, transparent background, exact vertical FOV camera,
scientific studio softbox lighting, and optional .blend project save.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def setup_cycles_cpu(scene: bpy.types.Scene, width: int, height: int, samples: int, transparent: bool) -> None:
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = int(samples)
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.03
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    scene.cycles.max_bounces = 8
    scene.cycles.transparent_max_bounces = 8
    scene.cycles.transmission_bounces = 8

    scene.render.resolution_x = int(width)
    scene.render.resolution_y = int(height)
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = bool(transparent)
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA" if transparent else "RGB"
    scene.render.image_settings.color_depth = "8"

    # Neutral clean tone mapping (AgX if available)
    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - Medium Contrast"
    except Exception:
        scene.view_settings.view_transform = "Filmic"
    scene.view_settings.exposure = 0.15


def setup_camera(scene: bpy.types.Scene, eye, target, fov_deg: float) -> bpy.types.Object:
    cam_data = bpy.data.cameras.new("SciCam")
    cam_obj = bpy.data.objects.new("SciCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    cam_obj.location = Vector(eye)
    direction = Vector(target) - Vector(eye)
    rot_quat = direction.to_track_quat("-Z", "Y")
    cam_obj.rotation_euler = rot_quat.to_euler()

    cam_data.type = "PERSP"
    cam_data.sensor_fit = "VERTICAL"
    cam_data.sensor_height = 24.0
    cam_data.lens = 24.0 / (2.0 * math.tan(math.radians(fov_deg) * 0.5))
    cam_data.clip_start = 0.05
    cam_data.clip_end = 100.0
    return cam_obj


def setup_studio_lighting(scene: bpy.types.Scene) -> None:
    world = bpy.data.worlds.new("SciWorld")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    bg = nt.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.97, 0.98, 1.0, 1.0)
        bg.inputs["Strength"].default_value = 0.82

    lights = [
        ("KeyLight", (4.5, -4.0, 5.8), 210.0, 3.0, (1.0, 0.99, 0.97)),
        ("FillLight", (-4.8, -2.5, 3.2), 105.0, 4.2, (0.93, 0.97, 1.0)),
        ("RimLight", (-1.5, 5.2, 4.6), 135.0, 2.2, (0.99, 0.995, 1.0)),
    ]
    for name, loc, energy, size, col in lights:
        ldata = bpy.data.lights.new(name, type="AREA")
        ldata.energy = energy
        ldata.size = size
        ldata.color = col
        lobj = bpy.data.objects.new(name, ldata)
        scene.collection.objects.link(lobj)
        lobj.location = Vector(loc)
        direction = Vector((0.0, 0.0, 0.4)) - Vector(loc)
        lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def upgrade_imported_materials(material_overrides: dict) -> None:
    """Enhance imported glTF materials with physically accurate Cycles glass/translucent shaders."""
    for mat in bpy.data.materials:
        if not mat.use_nodes:
            continue
        bsdf = None
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                bsdf = node
                break
        if bsdf is None:
            continue

        # Check explicit scientific shader hints by name
        mname = mat.name.lower()
        if "beaker_glass" in mname:
            bsdf.inputs["Base Color"].default_value = (0.95, 0.985, 1.0, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.025
            bsdf.inputs["IOR"].default_value = 1.47
            if "Transmission Weight" in bsdf.inputs:
                bsdf.inputs["Transmission Weight"].default_value = 0.95
            if "Coat Weight" in bsdf.inputs:
                bsdf.inputs["Coat Weight"].default_value = 0.55
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = 1.0
        elif "precursor_liquid" in mname:
            bsdf.inputs["Roughness"].default_value = 0.05
            bsdf.inputs["IOR"].default_value = 1.333
            if "Transmission Weight" in bsdf.inputs:
                bsdf.inputs["Transmission Weight"].default_value = 0.72
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = 1.0
        elif "electrolyte" in mname:
            bsdf.inputs["Base Color"].default_value = (0.86, 0.95, 0.99, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.025
            bsdf.inputs["IOR"].default_value = 1.333
            if "Transmission Weight" in bsdf.inputs:
                bsdf.inputs["Transmission Weight"].default_value = 0.90
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = 0.42
        elif "outer_coating" in mname:
            bsdf.inputs["Roughness"].default_value = 0.06
            bsdf.inputs["IOR"].default_value = 1.45
            if "Transmission Weight" in bsdf.inputs:
                bsdf.inputs["Transmission Weight"].default_value = 0.80
            if "Coat Weight" in bsdf.inputs:
                bsdf.inputs["Coat Weight"].default_value = 0.5
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = 0.65
        elif "li_ions" in mname:
            bsdf.inputs["Roughness"].default_value = 0.14
            bsdf.inputs["Metallic"].default_value = 0.35
            if "Coat Weight" in bsdf.inputs:
                bsdf.inputs["Coat Weight"].default_value = 0.8
        elif "vacancy" in mname:
            bsdf.inputs["Roughness"].default_value = 0.18
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = 0.45

        if mat.name in material_overrides:
            ov = material_overrides[mat.name]
            if "base_color" in ov:
                c = ov["base_color"]
                bsdf.inputs["Base Color"].default_value = (c[0], c[1], c[2], 1.0)


def apply_smooth_shading() -> None:
    for obj in bpy.data.objects:
        if obj.type == "MESH":
            for poly in obj.data.polygons:
                poly.use_smooth = True


def add_shadow_catcher(scene: bpy.types.Scene, z_level: float) -> None:
    # Compact circular shadow catcher avoids rectangular shadow bands near transparent PNG edges
    bpy.ops.mesh.primitive_circle_add(vertices=64, radius=1.55, fill_type="NGON", location=(0.0, 0.0, z_level))
    disc = bpy.context.active_object
    disc.name = "SciShadowCatcher"
    disc.is_shadow_catcher = True


def main() -> None:
    argv = sys.argv
    if "--" not in argv:
        raise RuntimeError("Expected `-- <job.json>`")
    job_path = Path(argv[argv.index("--") + 1])
    job = json.loads(job_path.read_text(encoding="utf-8"))

    clear_scene()
    scene = bpy.context.scene
    res = job.get("resolution", [512, 512])
    samples = int(job.get("samples", 24))
    transparent = bool(job.get("transparent", True))
    setup_cycles_cpu(scene, res[0], res[1], samples, transparent)
    setup_studio_lighting(scene)

    glb_path = job.get("glb_path")
    if glb_path:
        bpy.ops.import_scene.gltf(filepath=str(glb_path))

    apply_smooth_shading()
    upgrade_imported_materials(job.get("material_overrides", {}))

    if job.get("shadow_catcher_z") is not None:
        add_shadow_catcher(scene, float(job["shadow_catcher_z"]))

    cam = job["camera"]
    cam_obj = setup_camera(scene, cam["eye"], cam["target"], float(cam.get("fov_deg", 32.0)))

    # Optional independent ground-truth projection oracle via Blender's native world_to_camera_view
    if job.get("probe_points_3d") and job.get("probe_out_json"):
        bpy.context.view_layer.update()
        probes = {}
        for k, pt in job["probe_points_3d"].items():
            co_ndc = world_to_camera_view(scene, cam_obj, Vector(pt))
            # Convert Blender bottom-left (x, y) to top-left (u, v)
            probes[k] = [round(float(co_ndc.x), 5), round(float(1.0 - co_ndc.y), 5), round(float(co_ndc.z), 5)]
        Path(job["probe_out_json"]).write_text(json.dumps(probes, indent=2), encoding="utf-8")

    if job.get("save_blend"):
        blend_out = Path(job["save_blend"])
        blend_out.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(blend_out))

    out_png = Path(job["out_png"])
    out_png.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(out_png)
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
