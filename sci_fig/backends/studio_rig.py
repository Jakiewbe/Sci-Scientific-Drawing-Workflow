"""Lightweight Blender Studio Rig & 3D-to-2D UV anchor helpers for custom open-workflow scripts.

Designed to be imported directly from custom Agent/user Blender Python scripts
(`blender -b --factory-startup --python my_scene.py`) so scripts only author
scientific geometry & materials while reusing publication-grade Cycles AgX lighting,
tight transparent cropping, and exact `[u, v]` anchor projection for `free_canvas` overlays.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


def remap_uv_after_crop(
    uv: Tuple[float, float],
    orig_size: Tuple[int, int],
    crop_box: Tuple[int, int, int, int],
) -> Tuple[float, float]:
    """Remap normalized top-left `[u, v]` from `orig_size=(W, H)` into `crop_box=(x0, y0, x1, y1)`."""
    ow, oh = float(orig_size[0]), float(orig_size[1])
    x0, y0, x1, y1 = (float(v) for v in crop_box)
    cw = max(1.0, x1 - x0)
    ch = max(1.0, y1 - y0)
    px = float(uv[0]) * ow
    py = float(uv[1]) * oh
    return (round((px - x0) / cw, 4), round((py - y0) / ch, 4))


def tight_crop_rgba(
    png_path: Path,
    *,
    pad_px: int = 16,
    alpha_threshold: int = 6,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Trim transparent margins from an RGBA studio render while preserving a clean padding ring.

    Returns metadata including `orig_size`, `crop_box`, `new_size`, and `aspect_ratio`.
    """
    from PIL import Image

    src = Path(png_path)
    dst = Path(out_path) if out_path is not None else src
    with Image.open(src) as im:
        rgba = im.convert("RGBA")
        ow, oh = rgba.size
        alpha = rgba.getchannel("A")
        mask = alpha.point(lambda a: 255 if a > alpha_threshold else 0)
        bbox = mask.getbbox()
        if bbox is None:
            crop_box = (0, 0, ow, oh)
            cropped = rgba
        else:
            pad = max(0, int(pad_px))
            x0 = max(0, bbox[0] - pad)
            y0 = max(0, bbox[1] - pad)
            x1 = min(ow, bbox[2] + pad)
            y1 = min(oh, bbox[3] + pad)
            crop_box = (x0, y0, x1, y1)
            cropped = rgba.crop(crop_box)
        cropped.save(dst, format="PNG")
        nw, nh = cropped.size
    return {
        "orig_size": [ow, oh],
        "crop_box": list(crop_box),
        "new_size": [nw, nh],
        "aspect_ratio": round(nw / max(1, nh), 4),
    }


def setup_journal_studio_scene(
    *,
    resolution: Tuple[int, int] = (1800, 1100),
    samples: int = 64,
    transparent: bool = True,
    key_energy: float = 420.0,
    fill_energy: float = 160.0,
    rim_energy: float = 220.0,
) -> Any:
    """Configure a clean Blender 4.x Cycles CPU + AgX transparent studio scene for scientific figures."""
    import bpy  # type: ignore[import-not-found]

    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = int(samples)
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 8
    scene.cycles.diffuse_bounces = 4
    scene.cycles.glossy_bounces = 4
    scene.cycles.transmission_bounces = 6

    scene.render.resolution_x = int(resolution[0])
    scene.render.resolution_y = int(resolution[1])
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = bool(transparent)
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA" if transparent else "RGB"

    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - Punchy"
    except Exception:
        scene.view_settings.view_transform = "Standard"
    scene.view_settings.exposure = 0.0

    # Neutral soft studio world fill (no harsh tinted HDRI cast)
    if scene.world is None:
        scene.world = bpy.data.worlds.new("SciDrawingStudioWorld")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs[0].default_value = (0.96, 0.97, 0.99, 1.0)
        bg.inputs[1].default_value = 0.35

    # Remove default lamps and add balanced 3-point softbox rig
    for obj in list(bpy.data.objects):
        if obj.type == "LIGHT":
            bpy.data.objects.remove(obj, do_unlink=True)

    def _add_area(name: str, loc: Tuple[float, float, float], size: float, energy: float, color: Tuple[float, float, float]) -> None:
        ldata = bpy.data.lights.new(name=name, type="AREA")
        ldata.shape = "RECTANGLE"
        ldata.size = size
        ldata.size_y = size * 0.75
        ldata.energy = energy
        ldata.color = color
        lobj = bpy.data.objects.new(name=name, object_data=ldata)
        scene.collection.objects.link(lobj)
        lobj.location = loc
        from mathutils import Vector  # type: ignore[import-not-found]
        direction = Vector((0.0, 0.0, 0.0)) - lobj.location
        lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

    _add_area("Studio_Key", (6.5, -5.5, 8.0), 5.0, key_energy, (1.0, 0.99, 0.97))
    _add_area("Studio_Fill", (-7.0, -4.0, 4.5), 6.0, fill_energy, (0.92, 0.96, 1.0))
    _add_area("Studio_Rim", (-2.0, 7.5, 6.0), 4.5, rim_energy, (0.98, 0.99, 1.0))
    return scene


def fit_ortho_camera(
    objects: Optional[Iterable[Any]] = None,
    *,
    azimuth_deg: float = 15.0,
    elevation_deg: float = 22.0,
    margin: float = 1.12,
) -> Any:
    """Create/aim an orthographic Blender camera framing `objects` tightly with zero clipping."""
    import bpy  # type: ignore[import-not-found]
    from mathutils import Vector  # type: ignore[import-not-found]

    scene = bpy.context.scene
    targets = list(objects) if objects is not None else [o for o in scene.objects if o.type == "MESH"]
    corners = []
    for obj in targets:
        for corner in obj.bound_box:
            corners.append(obj.matrix_world @ Vector(corner))
    if not corners:
        center = Vector((0.0, 0.0, 0.0))
        radius = 1.5
    else:
        xs = [c.x for c in corners]
        ys = [c.y for c in corners]
        zs = [c.z for c in corners]
        center = Vector(((min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5, (min(zs) + max(zs)) * 0.5))
        radius = max(0.25, max((c - center).length for c in corners))

    cam_obj = scene.camera
    if cam_obj is None:
        cam_data = bpy.data.cameras.new("SciDrawingCamera")
        cam_obj = bpy.data.objects.new("SciDrawingCamera", cam_data)
        scene.collection.objects.link(cam_obj)
        scene.camera = cam_obj

    az = math.radians(float(azimuth_deg))
    el = math.radians(float(elevation_deg))
    dist = max(6.0, radius * 6.0)
    offset = Vector((
        dist * math.cos(el) * math.sin(az),
        -dist * math.cos(el) * math.cos(az),
        dist * math.sin(el),
    ))
    cam_obj.location = center + offset
    cam_obj.rotation_euler = (center - cam_obj.location).to_track_quat("-Z", "Y").to_euler()
    cam_obj.data.type = "ORTHO"
    cam_obj.data.clip_start = 0.05
    cam_obj.data.clip_end = dist * 4.0

    # Project corners into camera view plane to compute tight ortho_scale
    bpy.context.view_layer.update()
    inv_mat = cam_obj.matrix_world.inverted()
    cam_pts = [inv_mat @ c for c in corners] if corners else [Vector((-1, -1, 0)), Vector((1, 1, 0))]
    span_x = max(p.x for p in cam_pts) - min(p.x for p in cam_pts)
    span_y = max(p.y for p in cam_pts) - min(p.y for p in cam_pts)
    aspect = scene.render.resolution_x / max(1.0, float(scene.render.resolution_y))
    cam_obj.data.ortho_scale = max(0.5, max(span_x, span_y * aspect) * float(margin))
    return cam_obj


def project_anchors_uv(
    cam_obj: Any,
    scene: Any,
    named_targets: Mapping[str, Any],
    *,
    crop_box: Optional[Tuple[int, int, int, int]] = None,
    orig_size: Optional[Tuple[int, int]] = None,
    out_json: Optional[Path] = None,
) -> Dict[str, List[float]]:
    """Project named 3D world points or Blender objects into top-left `[u, v]` image anchors."""
    from bpy_extras.object_utils import world_to_camera_view  # type: ignore[import-not-found]
    from mathutils import Vector  # type: ignore[import-not-found]

    anchors: Dict[str, List[float]] = {}
    for name, target in named_targets.items():
        if hasattr(target, "matrix_world"):
            world_pt = target.matrix_world.translation
        else:
            world_pt = Vector(tuple(float(v) for v in target))
        co = world_to_camera_view(scene, cam_obj, world_pt)
        u, v = float(co.x), float(1.0 - co.y)
        if crop_box is not None and orig_size is not None:
            u, v = remap_uv_after_crop((u, v), orig_size, crop_box)
        else:
            u, v = round(u, 4), round(v, 4)
        anchors[str(name)] = [u, v]
    if out_json is not None:
        Path(out_json).write_text(json.dumps(anchors, indent=2, ensure_ascii=False), encoding="utf-8")
    return anchors
