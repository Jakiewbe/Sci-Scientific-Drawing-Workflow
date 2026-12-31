"""Workspace-only inputs. No filenames or URLs are handed to mesh importers."""
from __future__ import annotations

import hashlib
import io
import json
import struct
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote

from PIL import Image, ImageOps

IMAGE_TYPES = {".png": "PNG", ".jpeg": "JPEG", ".jpg": "JPEG", ".tif": "TIFF", ".tiff": "TIFF", ".webp": "WEBP"}
MESH_TYPES = (".glb", ".gltf", ".obj", ".stl")
IMAGE_FIELDS = "image_file image_sha256 source_kind fit clip crop_uv corner_radius_mm border_color border_width_pt auto_trim pad_px remove_bg bg_tolerance match_exposure"
MESH_FIELDS = "mesh_file mesh_sha256 auto_center normalize_scale preserve_materials material_override"


def _relative(name, extensions):
    if not isinstance(name, str) or not name or ":" in name or "\x00" in name:
        raise ValueError("Invalid external asset path. Use a relative filename inside the spec directory.")
    path = PureWindowsPath(name)
    if (path.anchor or any(p.rstrip(" .") != p for p in path.parts)
            or ".." in path.parts or path.suffix.lower() not in extensions):
        raise ValueError(f"Use a safe relative path inside the spec directory. Supported extensions: {sorted(extensions)}")
    return Path(*path.parts)


def resolve_asset(root, name, extensions):
    from sci_fig.ir.validator import _RESTRICTED_DATA_ROOT
    path = _relative(name, extensions)
    root = Path(root or ".").resolve()
    sandbox = _RESTRICTED_DATA_ROOT.get()
    resolved = (root / path).resolve()
    if (not resolved.is_relative_to(root) or not resolved.is_file()
            or (sandbox is not None and not resolved.is_relative_to(sandbox.resolve()))
            or resolved.suffix.lower() not in extensions):
        raise ValueError(f"External asset missing or outside workspace: {path.name!r}. Place it beside the spec or in a subdirectory and check the relative path.")
    return resolved


def _read(root, name, extensions):
    path = _relative(name, extensions)
    return path, resolve_asset(root, name, extensions).read_bytes()


def _dependencies(path, data):
    """Preload allowlisted sidecars. Trimesh gets only an in-memory mapping."""
    suffix = path.suffix.lower()
    if suffix == ".glb":
        size = struct.unpack_from("<I", data, 12)[0]
        data = data[20:20 + size]
    if suffix in (".glb", ".gltf"):
        doc = json.loads(data)
        for section, extensions in (("buffers", (".bin",)), ("images", IMAGE_TYPES)):
            for entry in doc.get(section, []):
                uri = entry.get("uri")
                if uri and not uri.startswith("data:"):
                    yield uri, extensions
    if suffix in (".obj", ".mtl"):
        for line in data.decode("utf-8-sig").splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2:
                key, name = parts
                if key.lower() == "mtllib" and suffix == ".obj":
                    yield name, (".mtl",)
                elif key.lower().startswith("map_") and suffix == ".mtl":
                    yield name, IMAGE_TYPES


def _mesh(path, raw, base):
    import numpy as np
    from sci_fig._optional_deps import require_optional

    trimesh = require_optional(
        "trimesh",
        extra="mesh",
        feature="3D external mesh loading (external_mesh)",
        exc_type=ValueError,
    )

    resources = {}
    try:
        def collect(file, payload):
            for key, extensions in _dependencies(file, payload):
                rel, data = _read(base / path.parent, unquote(key), extensions)
                resources[key] = data
                if rel.suffix.lower() == ".mtl":
                    collect(rel, data)
        collect(path, raw)
        scene = trimesh.load_scene(io.BytesIO(raw), file_type=path.suffix[1:].lower(),
                                   resolver=resources, allow_remote=False, process=False)
        parts = list(scene.dump())
        if not parts or any(not isinstance(m, trimesh.Trimesh) or not len(m.faces)
                            or not np.isfinite(m.vertices).all() or m.faces.min() < 0
                            or m.faces.max() >= len(m.vertices) for m in parts):
            raise ValueError("Invalid triangular mesh")
        if path.suffix.lower() in (".glb", ".gltf"):
            for m in parts:
                m.apply_transform([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]])
        bounds = np.array([m.bounds for m in parts])
        lo, hi = bounds[:, 0].min(axis=0), bounds[:, 1].max(axis=0)
        if not np.isfinite(hi-lo).all() or max(hi-lo) <= 0:
            raise ValueError("Empty mesh bounds")
        return (parts, lo, hi), resources
    except Exception as exc:
        raise ValueError("Invalid mesh or unsafe/missing mesh dependency") from exc


def read_asset(kind, params, base):
    """Return verified bytes, decoded content, sidecars and their content digest."""
    base = Path(base or ".")
    path, raw = _read(base, params[kind+"_file"], IMAGE_TYPES if kind == "image" else MESH_TYPES)
    digest = hashlib.sha256(raw).hexdigest()
    if str(params.get(kind+"_sha256", digest)).lower() != digest:
        raise ValueError(f"{kind}_sha256 mismatch")
    resources = {}
    if kind == "image":
        try:
            with Image.open(io.BytesIO(raw), formats=[IMAGE_TYPES[path.suffix.lower()]]) as im:
                im.load()
                decoded = ImageOps.exif_transpose(im)
        except Exception as exc:
            raise ValueError("Invalid external image") from exc
    else:
        decoded, resources = _mesh(path, raw, base)
    fingerprint = hashlib.sha256(raw)
    for key, data in sorted(resources.items()):
        fingerprint.update(hashlib.sha256(key.encode()).digest())
        fingerprint.update(hashlib.sha256(data).digest())
    return path, raw, decoded, resources, fingerprint.hexdigest()


def resource_files(path, raw, resources):
    files = {Path(path.name): raw}
    for key, data in resources.items():
        files[_relative(unquote(key), (*IMAGE_TYPES, ".mtl", ".bin"))] = data
    return files


def _store_files(assets, fingerprint, files):
    folder = assets / fingerprint
    for rel, payload in files.items():
        dest = folder / rel
        if not dest.resolve().is_relative_to(assets):
            raise ValueError("Unsafe project asset destination")
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            with dest.open("xb") as stream:
                stream.write(payload)
        except FileExistsError:
            if dest.read_bytes() != payload:
                raise ValueError("Asset cache contents changed")


def pin_project_inputs(ir, base, out, assets):
    """Rebase every file in a mixed image/mesh project before changing its resolution root."""
    from sci_fig.backends.external_svg import resolve_external_svg_file
    from sci_fig.ir.validator import resolve_scientific_data_file

    nodes = ir["geometry_nodes"]
    opened = [n for n in nodes if n["generator"] in ("external_image", "external_mesh")]
    if not opened:
        return base
    images = {}
    for node in opened:
        kind = "image" if node["generator"] == "external_image" else "mesh"
        params = node["params"]
        original = params[kind+"_file"]
        prepare_asset(kind, params, base, out)
        if kind == "image":
            images[original] = params["image_file"]

    def pin(path):
        if path is None:
            raise ValueError("Missing or unsafe companion asset")
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        _store_files(assets, digest, {Path(path.name): raw})
        return (Path("assets") / digest / path.name).as_posix()

    cross_directory = base.resolve() != out.resolve()
    for evidence in ir["evidence"]:
        name = evidence.get("data_file")
        if name in images:
            evidence["data_file"] = images[name]
        elif name and cross_directory and evidence["tier"] == "data_derived":
            evidence["data_file"] = pin(resolve_scientific_data_file(name, base))
    if cross_directory:
        for node in nodes:
            if node["generator"] == "external_svg":
                params = node["params"]
                params["svg_file"] = pin(resolve_external_svg_file(params["svg_file"], base))
    return out


def prepare_asset(kind, params, base, out):
    """Pin the exact inputs, including glTF buffers and OBJ materials, for replay."""
    path, raw, decoded, resources, fingerprint = read_asset(kind, params, base)
    params[kind+"_sha256"] = hashlib.sha256(raw).hexdigest()
    if out is not None:
        from sci_fig.validation.render_audit import resolve_project_assets_dir
        assets = resolve_project_assets_dir(out)
        if assets is None:
            raise ValueError("Unsafe project assets directory")
        _store_files(assets, fingerprint, resource_files(path, raw, resources))
        path = Path("assets") / fingerprint / path.name
    params[kind+"_file"] = path.as_posix()
    return decoded


def image_bytes(image):
    buf = io.BytesIO()
    image.convert("RGBA").save(buf, format="PNG")
    return buf.getvalue()
