"""Blender Headless CPU worker script (invoked by render_blender.py via subprocess).

LICENSE NOTICE (per blender.org official FAQ):
This script imports `bpy` and `bpy_extras`, which are part of Blender's GNU GPL-3.0 Python API.
If distributed externally, this worker script must be shared under a GPL-3.0-compatible license.
The parent `sci_fig` core communicates with it strictly via CLI + JSON process boundary.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector


def main() -> None:
    argv = sys.argv
    if "--" not in argv:
        raise RuntimeError("Expected `-- <job.json>`")
    job = json.loads(Path(argv[argv.index("--") + 1]).read_text(encoding="utf-8"))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    res = job["resolution"]
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = int(job.get("samples", 20))
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.025
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    scene.cycles.max_bounces = 8
    scene.cycles.transparent_max_bounces = 8
    scene.cycles.transmission_bounces = 8

    scene.render.resolution_x = int(res[0])
    scene.render.resolution_y = int(res[1])
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - Medium Contrast"
    except Exception:
        scene.view_settings.view_transform = "Filmic"
    scene.view_settings.exposure = 0.15

    # Studio softbox lighting
    world = bpy.data.worlds.new("SciWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.97, 0.98, 1.0, 1.0)
        bg.inputs["Strength"].default_value = 0.82

    for name, loc, energy, size, col in [
        ("KeyLight", (4.5, -4.0, 5.8), 210.0, 3.0, (1.0, 0.99, 0.97)),
        ("FillLight", (-4.8, -2.5, 3.2), 105.0, 4.2, (0.93, 0.97, 1.0)),
        ("RimLight", (-1.5, 5.2, 4.6), 135.0, 2.2, (0.99, 0.995, 1.0)),
    ]:
        ldata = bpy.data.lights.new(name, type="AREA")
        ldata.energy, ldata.size, ldata.color = energy, size, col
        lobj = bpy.data.objects.new(name, ldata)
        scene.collection.objects.link(lobj)
        lobj.location = Vector(loc)
        lobj.rotation_euler = (Vector((0.0, 0.0, 0.4)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        # Keep softbox lights invisible to primary camera rays so they never clip into transparent PNG borders
        lobj.visible_camera = False

    bpy.ops.import_scene.gltf(filepath=str(job["glb_path"]))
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

    if job.get("shadow_catcher_z") is not None:
        bpy.ops.mesh.primitive_circle_add(
            vertices=64, radius=1.55, fill_type="NGON", location=(0.0, 0.0, float(job["shadow_catcher_z"]))
        )
        bpy.context.active_object.is_shadow_catcher = True

    cam = job["camera"]
    cam_data = bpy.data.cameras.new("SciCam")
    cam_obj = bpy.data.objects.new("SciCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj
    cam_obj.location = Vector(cam["eye"])
    cam_obj.rotation_euler = (Vector(cam["target"]) - Vector(cam["eye"])).to_track_quat("-Z", "Y").to_euler()
    cam_data.type = "PERSP"
    cam_data.sensor_fit = "VERTICAL"
    cam_data.sensor_height = 24.0
    cam_data.lens = 24.0 / (2.0 * math.tan(math.radians(float(cam.get("fov_deg", 32.0))) * 0.5))

    if job.get("probe_points_3d") and job.get("probe_out_json"):
        bpy.context.view_layer.update()
        probes = {}
        for k, pt in job["probe_points_3d"].items():
            co = world_to_camera_view(scene, cam_obj, Vector(pt))
            probes[k] = [round(float(co.x), 5), round(float(1.0 - co.y), 5), round(float(co.z), 5)]
        Path(job["probe_out_json"]).write_text(json.dumps(probes, indent=2), encoding="utf-8")

    if job.get("save_blend"):
        bpy.ops.wm.save_as_mainfile(filepath=str(job["save_blend"]))

    scene.render.filepath = str(job["out_png"])
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
