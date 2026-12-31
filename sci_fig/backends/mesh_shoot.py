"""Zero-Blender multi-view studio shot generator for workspace 3D meshes and CIF crystals.

Renders clean RGBA transparent views with the existing AgX `journal_studio` Cycles pipeline,
outputs a 2x2 white-backdrop labeled contact sheet, a JSON manifest, and a ready-to-paste
`free_canvas` YAML snippet.
"""
from __future__ import annotations

import hashlib
import math
import re
import uuid
from pathlib import Path, PureWindowsPath
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import yaml
from PIL import Image, ImageDraw, ImageFont

from sci_fig._optional_deps import require_optional
from sci_fig.asset_specs import asset_to_ir, camera as build_camera
from sci_fig.backends.capabilities import select_cycles_runtime
from sci_fig.backends.geometry_python import build_scene_group_glb
from sci_fig.backends.lookdev import LOOKDEV_PRESETS, resolve_lookdev
from sci_fig.backends.open_assets import MESH_TYPES
from sci_fig.backends.render_engines import render_with_blender_cpu
from sci_fig.backends.studio_rig import remap_uv_after_crop, tight_crop_rgba
from sci_fig.projection import project_anchor_to_uv

SHOOT_MESH_TYPES = frozenset((*MESH_TYPES, ".cif"))
DEFAULT_STUDIO_VIEWS: List[Tuple[str, float, float]] = [
    ("front_iso", 35.0, 25.0),
    ("left_iso", -35.0, 25.0),
    ("top_iso", 20.0, 65.0),
    ("side_elev", 80.0, 15.0),
]
NAMED_STUDIO_VIEWS: Dict[str, Tuple[float, float]] = {
    "front_iso": (35.0, 25.0),
    "left_iso": (-35.0, 25.0),
    "top_iso": (20.0, 65.0),
    "side_elev": (80.0, 15.0),
    "iso": (35.0, 25.0),
    "front": (0.0, 0.0),
    "back": (180.0, 0.0),
    "left": (-90.0, 0.0),
    "right": (90.0, 0.0),
    "side": (90.0, 12.0),
    "top": (0.0, 88.0),
    "bottom": (0.0, -88.0),
    "hero": (12.0, 22.0),
}
_VIEW_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$")
_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def normalize_studio_views(raw_views: Any) -> Optional[List[Tuple[str, float, float]]]:
    """Normalize flexible view specifications into `[(name, azimuth_deg, elevation_deg), ...]`.

    Accepts:
    - `None` -> `None` (caller uses `DEFAULT_STUDIO_VIEWS`)
    - 3-tuples / 3-lists: `["front_iso", 35, 25]`
    - dicts: `{"name": "hero", "azimuth": 10, "elevation": 23}` (also `azimuth_deg`/`az`, `elevation_deg`/`el`)
    - named preset strings: `"top"`, `"front_iso"`, `"side"`, `"hero"`
    - colon strings: `"hero:12:22"` or comma-separated `"front_iso,top,hero:12:22"`
    """
    if raw_views is None:
        return None
    items: List[Any]
    if isinstance(raw_views, str):
        items = [tok.strip() for tok in raw_views.split(",") if tok.strip()]
    elif isinstance(raw_views, (list, tuple)):
        items = []
        for entry in raw_views:
            if isinstance(entry, str) and "," in entry:
                items.extend(tok.strip() for tok in entry.split(",") if tok.strip())
            else:
                items.append(entry)
    else:
        raise ValueError(f"MESH_SHOOT_INVALID_VIEWS: unsupported views container {type(raw_views).__name__}")
    if not items:
        raise ValueError("MESH_SHOOT_INVALID_VIEWS: views must be non-empty")

    out: List[Tuple[str, float, float]] = []
    for item in items:
        if isinstance(item, str):
            tok = item.strip()
            if ":" in tok:
                parts = [p.strip() for p in tok.split(":")]
                if len(parts) != 3:
                    raise ValueError(
                        f"MESH_SHOOT_INVALID_VIEWS: invalid view token {tok!r}; expected name:azimuth:elevation or preset name {sorted(NAMED_STUDIO_VIEWS)}"
                    )
                out.append((parts[0], float(parts[1]), float(parts[2])))
            elif tok.lower() in NAMED_STUDIO_VIEWS:
                az, el = NAMED_STUDIO_VIEWS[tok.lower()]
                out.append((tok.lower(), az, el))
            else:
                raise ValueError(
                    f"MESH_SHOOT_INVALID_VIEWS: unknown view preset {tok!r}; use name:azimuth:elevation or one of {sorted(NAMED_STUDIO_VIEWS)}"
                )
        elif isinstance(item, dict):
            vname = str(item.get("name", "")).strip()
            if not vname:
                raise ValueError(f"MESH_SHOOT_INVALID_VIEWS: view dict missing 'name': {item!r}")
            az_raw = item.get("azimuth", item.get("azimuth_deg", item.get("az")))
            el_raw = item.get("elevation", item.get("elevation_deg", item.get("el")))
            if az_raw is None or el_raw is None:
                if vname.lower() in NAMED_STUDIO_VIEWS:
                    def_az, def_el = NAMED_STUDIO_VIEWS[vname.lower()]
                    az_raw = def_az if az_raw is None else az_raw
                    el_raw = def_el if el_raw is None else el_raw
                else:
                    raise ValueError(
                        f"MESH_SHOOT_INVALID_VIEWS: view dict {item!r} requires 'azimuth' and 'elevation'"
                    )
            out.append((vname, float(az_raw), float(el_raw)))
        elif isinstance(item, (tuple, list)) and len(item) == 3:
            out.append((str(item[0]), float(item[1]), float(item[2])))
        else:
            raise ValueError(
                f"MESH_SHOOT_INVALID_VIEWS: each view must be [name, az, el], dict, 'name:az:el', or preset name; got {item!r}"
            )
    return out


def _parse_aspect_ratio(aspect: Any) -> Optional[float]:
    if aspect is None:
        return None
    if isinstance(aspect, (int, float)) and not isinstance(aspect, bool):
        val = float(aspect)
    elif isinstance(aspect, str):
        s = aspect.strip()
        if ":" in s:
            a, b = s.split(":", 1)
            val = float(a) / float(b)
        else:
            val = float(s)
    elif isinstance(aspect, (list, tuple)) and len(aspect) == 2:
        val = float(aspect[0]) / float(aspect[1])
    else:
        raise ValueError(f"MESH_SHOOT_INVALID_ASPECT: unsupported aspect {aspect!r}")
    if not math.isfinite(val) or not (0.25 <= val <= 4.0):
        raise ValueError(f"MESH_SHOOT_INVALID_ASPECT: aspect ratio must be in [0.25, 4.0], got {val!r}")
    return val


def _extract_part_centroids_zup(glb_path: Path) -> Dict[str, List[float]]:
    """Extract named node/geometry centroids in Z-up space from the normalized glTF scene."""
    trimesh = require_optional("trimesh", extra="mesh", feature="3D mesh studio shooting (mesh shoot)")
    scene = trimesh.load_scene(str(glb_path), process=False)
    centroids: Dict[str, List[float]] = {}
    for node_name in scene.graph.nodes_geometry:
        transform, geom_name = scene.graph[node_name]
        geom = scene.geometry.get(geom_name)
        if geom is None or not hasattr(geom, "vertices") or len(geom.vertices) == 0:
            continue
        verts = np.asarray(geom.vertices, dtype=np.float64)
        hom = np.column_stack([verts, np.ones(len(verts), dtype=np.float64)])
        world_y = (hom @ np.asarray(transform, dtype=np.float64).T)[:, :3]
        world_z = np.column_stack([world_y[:, 0], -world_y[:, 2], world_y[:, 1]])
        c = world_z.mean(axis=0)
        label = str(node_name or geom_name)
        if label in centroids:
            label = f"{label}_{len(centroids)}"
        centroids[label] = [round(float(v), 5) for v in c]
    return centroids


def _resolve_workspace_mesh(mesh_file: Path, base_dir: Optional[Path]) -> Tuple[Path, Path]:
    """Resolve and sandbox-validate a workspace mesh/CIF path. Returns `(resolved_file, workspace_root)`."""
    from sci_fig.ir.validator import _RESTRICTED_DATA_ROOT

    raw_str = str(mesh_file)
    if not raw_str.strip() or "\x00" in raw_str:
        raise ValueError("MESH_PATH_INVALID: mesh_file must be a non-empty path")
    win = PureWindowsPath(raw_str)
    if (win.drive and not win.is_absolute()) or raw_str.replace("/", "\\").startswith("\\\\"):
        raise ValueError(f"MESH_PATH_OUTSIDE_WORKSPACE: unsupported path form {raw_str!r}")

    p = Path(mesh_file)
    sandbox = _RESTRICTED_DATA_ROOT.get()
    if base_dir is not None:
        root = Path(base_dir).resolve()
        cand = (p if p.is_absolute() else (root / p)).resolve()
        if not cand.is_relative_to(root):
            raise ValueError(
                f"MESH_PATH_OUTSIDE_WORKSPACE: {p.name!r} escapes workspace root. "
                "Place the mesh inside the project workspace and pass a relative or contained path."
            )
    else:
        if p.is_absolute():
            cand = p.resolve()
            root = sandbox.resolve() if sandbox is not None else cand.parent
            if not cand.is_relative_to(root):
                raise ValueError(
                    f"MESH_PATH_OUTSIDE_WORKSPACE: {p.name!r} escapes sandbox root."
                )
        else:
            root = Path.cwd().resolve()
            if ".." in p.parts:
                raise ValueError(
                    f"MESH_PATH_OUTSIDE_WORKSPACE: relative path {raw_str!r} cannot traverse outside workspace."
                )
            cand = (root / p).resolve()
            if not cand.is_relative_to(root):
                raise ValueError(f"MESH_PATH_OUTSIDE_WORKSPACE: {raw_str!r} escapes workspace root.")

    if sandbox is not None and not cand.is_relative_to(sandbox.resolve()):
        raise ValueError(f"MESH_PATH_OUTSIDE_WORKSPACE: {p.name!r} escapes restricted workspace root.")

    if cand.suffix.lower() not in SHOOT_MESH_TYPES:
        raise ValueError(
            f"MESH_UNSUPPORTED_FORMAT: unsupported extension {cand.suffix.lower()!r}. "
            f"Supported formats: {sorted(SHOOT_MESH_TYPES)}."
        )
    if not cand.is_file():
        raise ValueError(
            f"MESH_NOT_FOUND: mesh file {cand.name!r} does not exist. Check the workspace path."
        )
    return cand, root


def _load_label_font(size_px: int) -> ImageFont.ImageFont:
    for candidate in (
        "arial.ttf",
        "Arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size=size_px)
        except OSError:
            continue
    return ImageFont.load_default()


def _compose_contact_sheet(
    rendered_views: List[Dict[str, Any]],
    out_jpg: Path,
    *,
    cell_size: int = 512,
) -> Path:
    """Compose a white-backdrop 2x2 (or grid) labeled JPEG contact sheet from RGBA renders."""
    n = len(rendered_views)
    cols = 1 if n == 1 else (2 if n <= 4 else 3)
    rows = max(1, math.ceil(n / cols))
    pad = 18
    label_h = 34
    sheet_w = cols * cell_size + (cols + 1) * pad
    sheet_h = rows * (cell_size + label_h) + (rows + 1) * pad

    sheet = Image.new("RGB", (sheet_w, sheet_h), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)
    font = _load_label_font(max(13, int(round(cell_size * 0.032))))

    for idx, view in enumerate(rendered_views):
        r, c = divmod(idx, cols)
        x0 = pad + c * (cell_size + pad)
        y0 = pad + r * (cell_size + label_h + pad)
        with Image.open(view["path"]) as im:
            rgba = im.convert("RGBA")
            rgba.thumbnail((cell_size - 8, cell_size - 8), Image.Resampling.LANCZOS)
            tile = Image.new("RGBA", (cell_size, cell_size), (255, 255, 255, 255))
            ox = (cell_size - rgba.width) // 2
            oy = (cell_size - rgba.height) // 2
            tile.alpha_composite(rgba, (ox, oy))
            sheet.paste(tile.convert("RGB"), (x0, y0))

        draw.rectangle(
            [x0, y0, x0 + cell_size - 1, y0 + cell_size + label_h - 1],
            outline=(203, 213, 225),
            width=1,
        )
        draw.line(
            [(x0, y0 + cell_size), (x0 + cell_size - 1, y0 + cell_size)],
            fill=(226, 232, 240),
            width=1,
        )
        caption = f"{view['name']}  (az={view['azimuth_deg']:g}°, el={view['elevation_deg']:g}°)"
        draw.text((x0 + 10, y0 + cell_size + 8), caption, fill=(30, 41, 59), font=font)

    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_jpg, format="JPEG", quality=92, subsampling=0)
    return out_jpg


def _build_free_canvas_snippet(
    mesh_name: str,
    rendered_views: List[Dict[str, Any]],
) -> str:
    """Build a ready-to-paste `free_canvas` FlowSpec YAML referencing the rendered studio views."""
    n = len(rendered_views)
    canvas_w, canvas_h = 183.0, 105.0
    margin = 5.0
    gap = 4.0
    cols = 1 if n == 1 else (2 if n <= 4 else 3)
    rows = max(1, math.ceil(n / cols))
    cell_w = round((canvas_w - 2 * margin - (cols - 1) * gap) / cols, 1)
    cell_h = round((canvas_h - 2 * margin - (rows - 1) * gap) / rows, 1)

    steps: List[Dict[str, Any]] = []
    overlays: List[Dict[str, Any]] = []
    for idx, view in enumerate(rendered_views):
        r, c = divmod(idx, cols)
        x_mm = round(margin + c * (cell_w + gap), 1)
        y_mm = round(margin + r * (cell_h + gap), 1)
        letter = chr(ord("a") + idx) if idx < 26 else f"p{idx + 1}"
        steps.append(
            {
                "id": view["name"],
                "unit": "mm",
                "x": x_mm,
                "y": y_mm,
                "w": cell_w,
                "h": cell_h,
                "z_index": idx,
                "chrome": "none",
                "label_position": "none",
                "asset": {
                    "model": "image",
                    "image_file": view["file"],
                    "source_kind": "render_3d",
                    "evidence_type": "schematic",
                    "fit": "contain",
                    "auto_trim": True,
                },
            }
        )
        overlays.append(
            {
                "id": f"panel_{letter}",
                "type": "text",
                "unit": "mm",
                "z_index": 20,
                "pos": [round(x_mm + 2.5, 1), round(y_mm + 3.5, 1)],
                "text": letter,
                "font_size_pt": 11,
                "bold": True,
                "color": "#1E293B",
            }
        )

    flow_doc = {
        "title": f"Studio multi-view composition ({mesh_name})",
        "layout": "free_canvas",
        "canvas_preset": "nature_double",
        "style": "flat",
        "font_family": "Arial",
        "steps": steps,
        "overlays": overlays,
    }
    return yaml.safe_dump(flow_doc, sort_keys=False, allow_unicode=True)


def _project_cam_uv(pt3: Sequence[float], cam: Dict[str, Any]) -> Tuple[float, float]:
    """Project a Z-up 3D world point to top-left `[u, v]` matching orthographic or perspective camera."""
    if cam.get("projection") == "orthographic":
        p = np.asarray(pt3, dtype=np.float64)
        e = np.asarray(cam["eye"], dtype=np.float64)
        t = np.asarray(cam["target"], dtype=np.float64)
        u_vec = np.asarray(cam.get("up", [0.0, 0.0, 1.0]), dtype=np.float64)
        fwd = t - e
        dist = float(np.linalg.norm(fwd))
        if dist < 1e-9:
            return (0.5, 0.5)
        fwd = fwd / dist
        right = np.cross(fwd, u_vec)
        rn = float(np.linalg.norm(right))
        if rn < 1e-6:
            return (0.5, 0.5)
        right = right / rn
        true_up = np.cross(right, fwd)
        rel = p - t
        x_cam = float(np.dot(rel, right))
        y_cam = float(np.dot(rel, true_up))
        res = cam["resolution"]
        aspect = float(res[0]) / max(1.0, float(res[1]))
        half_h = dist * math.tan(math.radians(float(cam["fov_deg"])) * 0.5)
        half_w = half_h * aspect
        u = 0.5 + x_cam / max(1e-6, 2.0 * half_w)
        v = 0.5 - y_cam / max(1e-6, 2.0 * half_h)
        return (u, v)
    u, v, _, _ = project_anchor_to_uv(pt3, None, cam)
    return (u, v)


def _scene_bounding_sphere_zup(glb_path: Path) -> Tuple[List[float], float]:
    """Compute Z-up center and bounding sphere radius from an exported Y-up glTF scene."""
    trimesh = require_optional("trimesh", extra="mesh", feature="3D mesh studio shooting (mesh shoot)")
    scene = trimesh.load_scene(str(glb_path), process=False)
    parts = list(scene.dump())
    if not parts:
        return [0.0, 0.0, 0.0], 1.2
    # Invert Z-up -> glTF Y-up transform: (x_y, y_y, z_y) = (x_z, z_z, -y_z) => (x_z, y_z, z_z) = (x_y, -z_y, y_y)
    pts_y = np.vstack([np.asarray(m.vertices, dtype=np.float64) for m in parts if len(m.vertices)])
    pts_z = np.column_stack([pts_y[:, 0], -pts_y[:, 2], pts_y[:, 1]])
    lo = pts_z.min(axis=0)
    hi = pts_z.max(axis=0)
    center = 0.5 * (lo + hi)
    radius = float(np.max(np.linalg.norm(pts_z - center.reshape(1, 3), axis=1)))
    return [round(float(v), 5) for v in center], max(0.25, radius)


def shoot_external_mesh(
    mesh_file: Path,
    out_dir: Path,
    *,
    preset: str = "journal_studio",
    views: Optional[Sequence[Any]] = None,
    resolution: int = 1024,
    aspect: Optional[Any] = None,
    tight_crop: bool = False,
    crop_pad_px: int = 16,
    samples: int = 24,
    ortho: bool = True,
    transparent: bool = True,
    material_override: Optional[str] = None,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Render publication-grade studio multi-views of a `.glb`/`.gltf`/`.obj`/`.stl`/`.cif` asset.

    Outputs:
    - `out_dir/<view_name>.png`: RGBA transparent (or white-backdrop) Cycles AgX studio renders
    - `out_dir/contact_sheet.jpg`: white-backdrop 2x2 labeled overview
    - `out_dir/shoot_manifest.json`: structured manifest + ready-to-paste `free_canvas` YAML
    """
    from sci_fig.ir.validator import _RESTRICTED_DATA_ROOT

    resolved_mesh, _workspace_root = _resolve_workspace_mesh(Path(mesh_file), base_dir)
    out_raw = str(out_dir)
    if not out_raw.strip() or "\x00" in out_raw:
        raise ValueError("MESH_OUT_DIR_INVALID: out_dir must be a non-empty path")
    out_win = PureWindowsPath(out_raw)
    if (out_win.drive and not out_win.is_absolute()) or out_raw.replace("/", "\\").startswith("\\\\"):
        raise ValueError(f"MESH_OUT_DIR_OUTSIDE_WORKSPACE: unsupported path form {out_raw!r}")
    out_path = Path(out_dir)
    sandbox = _RESTRICTED_DATA_ROOT.get()
    if sandbox is not None and not out_path.resolve().is_relative_to(sandbox.resolve()):
        raise ValueError("MESH_OUT_DIR_OUTSIDE_WORKSPACE: out_dir escapes restricted workspace root.")
    if preset not in LOOKDEV_PRESETS:
        raise ValueError(f"MESH_SHOOT_INVALID_PRESET: {preset!r} not in {LOOKDEV_PRESETS}")
    if isinstance(resolution, bool) or not isinstance(resolution, int) or not (64 <= resolution <= 4096):
        raise ValueError(f"MESH_SHOOT_INVALID_RESOLUTION: resolution must be int in [64, 4096], got {resolution!r}")
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < 1:
        raise ValueError(f"MESH_SHOOT_INVALID_SAMPLES: samples must be int >= 1, got {samples!r}")
    if material_override is not None and (not isinstance(material_override, str) or not _HEX_RE.match(material_override)):
        raise ValueError(f"MESH_SHOOT_INVALID_COLOR: material_override must be '#RRGGBB', got {material_override!r}")

    aspect_val = _parse_aspect_ratio(aspect)
    if aspect_val is None:
        res_w, res_h = resolution, resolution
    elif aspect_val >= 1.0:
        res_w = resolution
        res_h = max(64, int(round(resolution / aspect_val)))
    else:
        res_h = resolution
        res_w = max(64, int(round(resolution * aspect_val)))

    normalized_views = normalize_studio_views(views) if views is not None else list(DEFAULT_STUDIO_VIEWS)
    assert normalized_views is not None
    view_list: List[Tuple[str, float, float]] = normalized_views
    seen_names: set[str] = set()
    for vname, az, el in view_list:
        if not isinstance(vname, str) or not _VIEW_NAME_RE.match(vname):
            raise ValueError(f"MESH_SHOOT_INVALID_VIEW_NAME: unsafe view name {vname!r}")
        if vname in seen_names:
            raise ValueError(f"MESH_SHOOT_DUPLICATE_VIEW: duplicate view name {vname!r}")
        seen_names.add(vname)
        if not (-360.0 <= float(az) <= 360.0) or not (-89.0 <= float(el) <= 89.0):
            raise ValueError(f"MESH_SHOOT_INVALID_ANGLE: view {vname!r} angles ({az}, {el}) out of range")

    if select_cycles_runtime("auto") is None:
        raise RuntimeError(
            "BACKEND_UNAVAILABLE: Blender/Cycles runtime is unavailable for `mesh shoot`. "
            "Install Blender 4.3+ (set BLENDER_BIN) or official `bpy` (set SCI_FIG_BPY_PYTHON)."
        )

    require_optional("trimesh", extra="mesh", feature="3D mesh studio shooting (mesh shoot)")

    out_path.mkdir(parents=True, exist_ok=True)
    source_sha256 = hashlib.sha256(resolved_mesh.read_bytes()).hexdigest()

    spec_root = resolved_mesh.parent
    virtual_spec_path = spec_root / "_mesh_shoot_spec.yaml"
    suffix = resolved_mesh.suffix.lower()
    if suffix == ".cif":
        spec: Dict[str, Any] = {
            "model": "crystal",
            "cif": resolved_mesh.name,
            "style": "editorial_3d",
            "lookdev_preset": preset,
        }
        if material_override is not None:
            spec["cation_color"] = material_override
    else:
        spec = {
            "model": "mesh",
            "mesh_file": resolved_mesh.name,
            "style": "editorial_3d",
            "lookdev_preset": preset,
            "auto_center": True,
            "normalize_scale": True,
            "preserve_materials": material_override is None,
        }
        if material_override is not None:
            spec["material_override"] = material_override

    ir = asset_to_ir(spec, virtual_spec_path, data_dir=None)
    group = ir["scene_groups"][0]
    obj_map = {n["object_id"]: n for n in ir["geometry_nodes"]}
    entity_map = {e["id"]: e for e in ir["scientific_entities"]}
    evidence_map = {e["id"]: e for e in ir["evidence"]}
    colors = ir["visual_direction"]["color_semantics"]
    oid = ir["geometry_nodes"][0]["object_id"]

    ld = resolve_lookdev({"preset": preset}, None)
    if suffix != ".cif":
        ld = dict(ld or {})
        ld["glb_objects"] = {oid: {"external_mesh": True}}

    tmp_glb = out_path / f"_mesh_shoot_{uuid.uuid4().hex[:8]}.glb"
    rendered_views: List[Dict[str, Any]] = []
    try:
        mesh_stats = build_scene_group_glb(
            group,
            obj_map,
            entity_map,
            evidence_map,
            colors,
            tmp_glb,
            base_dir=spec_root,
        )
        center, bound_radius = _scene_bounding_sphere_zup(tmp_glb)
        part_centroids = _extract_part_centroids_zup(tmp_glb)
        frame_width = max(2.2, 2.45 * bound_radius)
        anchors_by_view: Dict[str, Dict[str, List[float]]] = {}

        for vname, az_deg, el_deg in view_list:
            cam = build_camera(frame_width, center, float(az_deg), float(el_deg), resolution)
            cam["resolution"] = [res_w, res_h]
            cam["projection"] = "orthographic" if ortho else "perspective"
            view_png = out_path / f"{vname}.png"
            render_res = render_with_blender_cpu(
                tmp_glb,
                cam,
                view_png,
                samples=samples,
                lookdev=ld,
                quality="publication",
                persistent=True,
            )
            if render_res.get("exit_code", 1) != 0 or not view_png.is_file():
                raise RuntimeError(
                    f"MESH_SHOOT_RENDER_FAILED view={vname!r}: {render_res.get('stderr_tail', 'unknown error')}"
                )
            crop_info: Optional[Dict[str, Any]] = None
            if tight_crop and transparent:
                crop_info = tight_crop_rgba(view_png, pad_px=crop_pad_px)
            if not transparent:
                with Image.open(view_png) as im:
                    rgba = im.convert("RGBA")
                    bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                    Image.alpha_composite(bg, rgba).convert("RGB").save(view_png, format="PNG")
            view_anchors: Dict[str, List[float]] = {}
            for pname, pt3 in part_centroids.items():
                u, v = _project_cam_uv(pt3, cam)
                if crop_info is not None:
                    u, v = remap_uv_after_crop(
                        (u, v),
                        (crop_info["orig_size"][0], crop_info["orig_size"][1]),
                        tuple(crop_info["crop_box"]),  # type: ignore[arg-type]
                    )
                else:
                    u, v = round(u, 4), round(v, 4)
                view_anchors[pname] = [u, v]
            anchors_by_view[vname] = view_anchors
            with Image.open(view_png) as final_im:
                final_size = list(final_im.size)
            rendered_views.append(
                {
                    "name": vname,
                    "azimuth_deg": float(az_deg),
                    "elevation_deg": float(el_deg),
                    "file": view_png.name,
                    "path": str(view_png),
                    "pixels": final_size,
                    "anchors_uv": view_anchors,
                    "elapsed_ms": render_res.get("elapsed_ms"),
                    "sha256": hashlib.sha256(view_png.read_bytes()).hexdigest(),
                }
            )
    finally:
        if tmp_glb.exists():
            try:
                tmp_glb.unlink()
            except OSError:
                pass

    contact_sheet_path = _compose_contact_sheet(
        rendered_views,
        out_path / "contact_sheet.jpg",
        cell_size=min(512, max(256, resolution)),
    )
    free_canvas_yaml = _build_free_canvas_snippet(resolved_mesh.name, rendered_views)

    manifest_views = [
        {k: v for k, v in item.items() if k != "path"}
        for item in rendered_views
    ]
    manifest: Dict[str, Any] = {
        "schema_version": "1.0.0",
        "source_mesh": resolved_mesh.name,
        "source_sha256": source_sha256,
        "preset": preset,
        "resolution": [res_w, res_h],
        "tight_crop": bool(tight_crop),
        "samples": samples,
        "projection": "orthographic" if ortho else "perspective",
        "transparent": bool(transparent),
        "material_override": material_override,
        "mesh_stats": {
            "vertices": mesh_stats.get("vertices", 0),
            "faces": mesh_stats.get("faces", 0),
            "parts_count": mesh_stats.get("parts_count", 0),
        },
        "views": manifest_views,
        "anchors_uv_file": "anchors_uv.json",
        "contact_sheet": contact_sheet_path.name,
        "free_canvas_yaml": free_canvas_yaml,
    }
    manifest_path = out_path / "shoot_manifest.json"
    anchors_path = out_path / "anchors_uv.json"
    import json
    anchors_path.write_text(json.dumps(anchors_by_view, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        **manifest,
        "out_dir": str(out_path),
        "manifest_path": str(manifest_path),
        "anchors_uv_path": str(anchors_path),
        "contact_sheet_path": str(contact_sheet_path),
        "view_paths": {item["name"]: item["path"] for item in rendered_views},
    }
