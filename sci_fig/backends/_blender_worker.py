"""Blender Headless CPU worker script (invoked by render_blender.py via subprocess).

LICENSE NOTICE (per blender.org official FAQ):
This script imports `bpy` and `bpy_extras`, which are part of Blender's GNU GPL-3.0 Python API.
If distributed externally, this worker script must be shared under a GPL-3.0-compatible license.
The parent `sci_fig` core communicates with it strictly via CLI + JSON process boundary.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

REPLY_SENTINEL = "__SCIFIG_REPLY__"
READY_SENTINEL = "__SCIFIG_READY__"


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
    for name, loc, energy, size, size_y, col in light_specs:
        ldata = bpy.data.lights.new(name, type="AREA")
        ldata.energy, ldata.size, ldata.color = energy, size, col
        if size_y is not None:
            ldata.shape = "RECTANGLE"
            ldata.size_y = size_y
        lobj = bpy.data.objects.new(name, ldata)
        scene.collection.objects.link(lobj)
        lobj.location = Vector(loc)
        lobj.rotation_euler = (Vector((0.0, 0.0, 0.4)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        # Keep softbox lights invisible to primary camera rays so they never clip into transparent PNG borders
        lobj.visible_camera = False

    bpy.ops.import_scene.gltf(filepath=str(job["glb_path"]))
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

    probes: Dict[str, Any] = {}
    if job.get("probe_points_3d"):
        bpy.context.view_layer.update()
        for k, pt in job["probe_points_3d"].items():
            co = world_to_camera_view(scene, cam_obj, Vector(pt))
            probes[k] = [round(float(co.x), 5), round(float(1.0 - co.y), 5), round(float(co.z), 5)]
        if job.get("probe_out_json"):
            Path(job["probe_out_json"]).write_text(json.dumps(probes, indent=2), encoding="utf-8")

    if job.get("save_blend"):
        bpy.ops.wm.save_as_mainfile(filepath=str(job["save_blend"]))

    scene.render.filepath = str(job["out_png"])
    bpy.ops.render.render(write_still=True)
    return {
        "ok": True,
        "probe_uvs": probes,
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
    render_job(job)


if __name__ == "__main__":
    main()
