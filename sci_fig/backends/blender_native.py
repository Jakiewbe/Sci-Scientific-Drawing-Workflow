"""Blender-native IR validation and deterministic JSON scene construction."""
from __future__ import annotations

import math
import random
import re
from typing import Any, Dict, List, Optional

from sci_fig.backends import material_library as materials
from sci_fig.backends.surface_scatter import SCATTER_GENERATOR, build_scatter_item, scatter_errors

NATIVE_GEOMETRY_VERSION = "1.2"
NATIVE_BLENDER_GENERATORS = frozenset({"blender_layered_stack", SCATTER_GENERATOR})
_DEFAULT_MATERIAL = {
    "dense": "matte_ceramic", "polycrystalline": "polycrystalline_solid",
    "particle_bed": "active_particle", "porous": "porous_carbon",
}


def is_native_blender_node(obj: Dict[str, Any]) -> bool:
    """Only generator nodes bypass GLB export, including unknown ones which must fail validation."""
    gen = obj.get("generator")
    return isinstance(gen, str) and gen.startswith("blender_")


def group_requires_blender_native(group: Dict[str, Any], obj_map: Dict[str, Dict[str, Any]]) -> bool:
    return any(is_native_blender_node(obj) or "material_preset" in obj or "modifiers" in obj
               or (obj.get("generator") == "crystal_cif" and "polyhedra" in obj.get("params", {}))
               for obj in (obj_map[oid] for oid in group["member_object_ids"]))


def _finite(value):
    try:
        return type(value) in (float, int) and math.isfinite(value)
    except OverflowError:
        return False


def clamp_bevel_width(requested_width: float, min_layer_thickness: float,
                      max_bevel: float = 0.08) -> float:
    if not all(map(_finite, (requested_width, min_layer_thickness, max_bevel))):
        raise ValueError("Bevel dimensions must be finite")
    return max(0., min(requested_width, .15 * min_layer_thickness, max_bevel))


def _layer_material(obj, layer):
    default = _DEFAULT_MATERIAL[layer.get("microstructure", "dense")]
    preset = layer.get("material_preset", obj.get("material_preset", default))
    inherited = obj.get("material_overrides", {}) if preset == obj.get("material_preset") else {}
    return preset, {**inherited, **layer.get("material_overrides", {})}


def validate_native_blender_node(obj: Dict[str, Any], context: str = "") -> List[str]:
    prefix = f"NATIVE_INVALID {context or obj.get('object_id', '')}"
    errors = []
    if "material_preset" in obj or "material_overrides" in obj:
        errors.extend(materials.validate_material_preset(
            obj.get("material_preset"), obj.get("material_overrides"), prefix))
    native = is_native_blender_node(obj)
    ids = {}
    if native:
        if obj["generator"] not in NATIVE_BLENDER_GENERATORS:
            return errors + [f"{prefix} unsupported generator {obj['generator']}"]
        if type(obj.get("seed")) is not int:
            errors.append(f"{prefix} explicit integer seed required")
        transform = obj.get("transform", {})
        if not isinstance(transform, dict):
            errors.append(f"{prefix} transform must be an object")
        else:
            for key, values in transform.items():
                if (key not in ("translate", "rotate_deg", "scale") or not isinstance(values, list)
                        or len(values) != 3 or not all(map(_finite, values))
                        or (key == "scale" and any(v < 1e-9 for v in values))):
                    errors.append(f"{prefix} invalid transform.{key}")
        params = obj.get("params")
        if not isinstance(params, dict):
            return errors + [f"{prefix} params must be an object"]
        if obj["generator"] == SCATTER_GENERATOR:
            return errors + scatter_errors(obj, prefix)
        for key in ("width", "depth"):
            if not _finite(params.get(key)) or params[key] <= 0:
                errors.append(f"{prefix} {key} must be positive")
        layers = params.get("layers")
        if not isinstance(layers, list) or not layers:
            return errors + [f"{prefix} layers must be a non-empty list"]
        for i, layer in enumerate(layers):
            label = f"{prefix} layers[{i}]"
            if not isinstance(layer, dict):
                errors.append(f"{label} must be an object")
                continue
            lid = layer.get("id")
            if not isinstance(lid, str) or not lid.strip() or lid in ids:
                errors.append(f"{label} must have a unique non-empty id")
            else:
                ids[lid] = i
            if not _finite(layer.get("thickness")) or layer["thickness"] <= 0:
                errors.append(f"{label} thickness must be positive")
            key, color = layer.get("color_key"), layer.get("color")
            if "color_key" in layer:
                if not isinstance(key, str) or not key.strip() or "color" in layer:
                    errors.append(f"{label} specify exactly one color_key or color")
            elif not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                errors.append(f"{label} requires color_key or #RRGGBB color")
            micro = layer.get("microstructure", "dense")
            if not isinstance(micro, str) or micro not in _DEFAULT_MATERIAL:
                errors.append(f"{label} unknown microstructure")
            elif not isinstance(layer.get("material_overrides", {}), dict):
                errors.append(f"{label} material_overrides must be an object")
            elif isinstance(obj.get("material_overrides", {}), dict):
                errors.extend(materials.validate_material_preset(*_layer_material(obj, layer), context=label))
            for field, kind, lo, hi in (("grain_count", "polycrystalline", 8, 300),
                                        ("particle_count", "particle_bed", 4, 250)):
                if field in layer and (micro != kind or type(layer[field]) is not int
                                       or not lo <= layer[field] <= hi):
                    errors.append(f"{label} {field} requires {kind} and an integer in [{lo}, {hi}]")
            if micro != "particle_bed" and layer.keys() & {
                    "matrix_color_key", "matrix_material_preset", "radius_range"}:
                errors.append(f"{label} matrix and particle parameters require particle_bed")
            if "matrix_color_key" in layer:
                key = layer["matrix_color_key"]
                if not isinstance(key, str) or not key.strip():
                    errors.append(f"{label} invalid matrix_color_key")
            if "matrix_material_preset" in layer:
                errors.extend(materials.validate_material_preset(layer["matrix_material_preset"], context=label))
            if "radius_range" in layer:
                radii = layer["radius_range"]
                dims = (params.get("width"), params.get("depth"), layer.get("thickness"))
                if (not isinstance(radii, list) or len(radii) != 2 or not all(map(_finite, radii))
                        or not all(map(_finite, dims)) or not 0 < radii[0] < radii[1] < min(dims) / 2):
                    errors.append(f"{label} radius_range requires 0 < min < max < half the smallest dimension")

    mods = obj.get("modifiers", [])
    if not isinstance(mods, list):
        return errors + [f"{prefix} modifiers must be a list"]
    for i, mod in enumerate(mods):
        label = f"{prefix} modifiers[{i}]"
        if not isinstance(mod, dict):
            errors.append(f"{label} must be an object")
        elif mod.get("type") == "bevel":
            if not _finite(mod.get("width")) or mod["width"] < 0:
                errors.append(f"{label} width must be non-negative")
            if type(mod.get("segments")) is not int or not 1 <= mod["segments"] <= 32:
                errors.append(f"{label} segments must be an integer in [1, 32]")
            if mod.keys() - {"type", "width", "segments"}:
                errors.append(f"{label} unknown bevel parameter")
        elif mod.get("type") == "cutaway":
            if mod.get("mode") not in ("l_cut", "step", "plane"):
                errors.append(f"{label} invalid cutaway mode")
            for key in ("x_frac", "y_frac"):
                if not _finite(mod.get(key)) or not 0 < mod[key] < 1:
                    errors.append(f"{label} {key} must be in (0, 1)")
            for key in ("z_from_layer", "z_to_layer"):
                if key in mod and (not isinstance(mod[key], str) or mod[key] not in ids):
                    errors.append(f"{label} unknown {key}")
            first, last = mod.get("z_from_layer"), mod.get("z_to_layer")
            if isinstance(first, str) and isinstance(last, str) and ids.get(first, 0) > ids.get(last, len(ids)):
                errors.append(f"{label} reversed layer interval")
            overrides = mod.get("layer_overrides", {})
            if not isinstance(overrides, dict) or (not native and "layer_overrides" in mod):
                errors.append(f"{label} layer_overrides requires a native layer map")
            else:
                for lid, override in overrides.items():
                    if (lid not in ids or not isinstance(override, dict)
                            or override.keys() - {"x_frac", "y_frac", "skip"}
                            or type(override.get("skip", False)) is not bool
                            or any(not _finite(override[k]) or not 0 < override[k] < 1
                                   for k in ("x_frac", "y_frac") if k in override)):
                        errors.append(f"{label} invalid layer_overrides for {lid}")
            if mod.keys() - {"type", "mode", "x_frac", "y_frac", "z_from_layer", "z_to_layer", "layer_overrides"}:
                errors.append(f"{label} unknown cutaway parameter")
        else:
            errors.append(f"{label} unsupported modifier type")
    return errors


def _grain_cells(width, depth, height, count, seed):
    """Intersect shrunken perpendicular bisectors with six *unmoved* box planes.

    Work in layer-local coordinates. Qhull runs in the parent, so Blender
    needs neither SciPy nor a geometry plugin. Each cell has its own vertices.
    """
    import numpy as np
    from sci_fig._optional_deps import require_optional

    scipy_spatial = require_optional(
        "scipy.spatial",
        extra="mesh",
        feature="polycrystalline Voronoi grain mesh generation",
    )
    ConvexHull = scipy_spatial.ConvexHull
    HalfspaceIntersection = scipy_spatial.HalfspaceIntersection

    rng = np.random.default_rng(seed % (1 << 64))
    size = np.array([width, depth, height])
    sites = (rng.random((count, 3)) - .5) * size
    box = np.column_stack((np.vstack((np.eye(3), -np.eye(3))), -np.tile(size / 2, 2)))
    cells = []
    for i, site in enumerate(sites):
        normals = np.delete(sites, i, axis=0) - site
        offsets = -(normals @ site + .985 * .5 * (normals ** 2).sum(axis=1))
        planes = np.vstack((box, np.column_stack((normals, offsets))))
        vertices = HalfspaceIntersection(planes, site).intersections
        vertices = np.clip(vertices, -size / 2, size / 2)
        hull = ConvexHull(vertices)
        triangles = hull.simplices.copy()
        a, b, c = vertices[triangles].transpose(1, 0, 2)
        reverse = (np.cross(b - a, c - a) * hull.equations[:, :3]).sum(axis=1) < 0
        triangles[reverse] = triangles[reverse, ::-1]
        cells.append((vertices.tolist(), triangles.tolist(), int(rng.integers(5))))
    return cells


def _pack_particles(width, depth, layer, cuts, seed):
    """Pack conservative bounding balls, largest first. Never silently drop a particle."""
    rng = random.Random(seed)
    height = layer["thickness"]
    count = layer.get("particle_count", 52)
    pockets = [m for m in cuts if m["mode"] == "l_cut"]
    front = max((depth * m["y_frac"] for m in cuts if m["mode"] == "step"), default=0.)
    planes = [(width * (1 - m["x_frac"]), depth * m["y_frac"] / (width * m["x_frac"]))
              for m in cuts if m["mode"] == "plane"]
    rmax = min(.44 * min(width, depth - front, height), .43 * math.sqrt(width * (depth - front) / count))
    lo, hi = layer.get("radius_range", (.53 * rmax, rmax))
    radii = sorted((rng.uniform(lo, hi) for _ in range(count)), reverse=True)
    gap = min(lo * .015, (min(width, depth, height) - 2 * hi) * .2)
    balls = []
    for radius in radii:
        margin = radius + gap
        if 2 * margin >= depth - front:
            raise ValueError(f"NATIVE_INVALID {layer['id']} particle exceeds remaining depth")
        for attempt in range(1500):
            x = rng.uniform(margin, width - margin)
            y = rng.uniform(front + margin, depth - margin)
            if attempt < 24 and rng.random() < .35:
                if rng.random() < .5:
                    x = width - margin
                else:
                    y = front + margin
            if any(y - slope * (x - start) < margin * math.hypot(1., slope) for start, slope in planes):
                continue
            # The open pocket retains a low binder shelf. Keep the outside
            # corner clear all the way through to the underlying ceramic.
            if any(math.hypot(max(0., width * (1 - cut["x_frac"] / 2) - x),
                              max(0., y - depth * cut["y_frac"] / 2)) < margin for cut in pockets):
                continue
            z = rng.uniform(margin, height - margin)
            if pockets:
                # Embed exposed oxide into either the shelf or a recess wall.
                wall = max(min(x - width * (1 - m["x_frac"]), depth * m["y_frac"] - y) for m in pockets)
                if wall > .4 * radius:
                    z = min(z, margin + rng.uniform(.015, .095) * height)
                elif attempt < 24 and wall < -.55 * radius and min(width - x, y) > margin:
                    continue
            center = (x - width / 2, y - depth / 2, z)
            if all(math.dist(center, other) >= margin + r for other, r in balls):
                balls.append((center, radius))
                break
        else:
            raise ValueError(f"NATIVE_INVALID {layer['id']} cannot pack {count} particles within radius_range")
    return balls


def _layer_modifiers(modifiers, indices, lid, thickness):
    resolved = []
    for mod in modifiers:
        if mod["type"] == "bevel":
            resolved.append({**mod, "width": clamp_bevel_width(mod["width"], thickness)})
            continue
        first = indices.get(mod.get("z_from_layer"), 0)
        last = indices.get(mod.get("z_to_layer"), len(indices) - 1)
        override = mod.get("layer_overrides", {}).get(lid, {})
        if first <= indices[lid] <= last and not override.get("skip"):
            section = {k: override.get(k, mod[k]) for k in ("type", "mode", "x_frac", "y_frac")}
            if section["mode"] == "step":
                section["y_frac"] = 1 - (1 - section["y_frac"]) * (1 - section["x_frac"]) ** (indices[lid] - first)
            resolved.append(section)
    return resolved


def build_native_scene_payload(group, obj_map, entity_map, colors) -> Optional[Dict[str, Any]]:
    objects = []
    transparent = False
    seen = set()
    scatter_nodes = []
    for oid in group["member_object_ids"]:
        obj = obj_map[oid]
        if not is_native_blender_node(obj):
            continue
        errors = validate_native_blender_node(obj, oid)
        if errors:
            raise ValueError("; ".join(errors))
        if obj["generator"] == SCATTER_GENERATOR:
            scatter_nodes.append(obj)
            continue
        params = obj["params"]
        layers = []
        indices = {layer["id"]: i for i, layer in enumerate(params["layers"])}
        for i, layer in enumerate(params["layers"]):
            lid = layer["id"]
            if lid in seen:
                raise ValueError(f"NATIVE_INVALID duplicate layer id in scene: {lid}")
            seen.add(lid)
            color = colors.get(layer["color_key"]) if "color_key" in layer else layer["color"]
            if color is None:
                raise ValueError(f"NATIVE_INVALID {oid}.{lid} unknown color_key {layer['color_key']}")
            preset, overrides = _layer_material(obj, layer)
            spec = materials.resolve_material_spec(preset, color, overrides)
            transparent |= spec["is_transparent"]
            seed = obj["seed"] + i
            mods = _layer_modifiers(obj.get("modifiers", []), indices, lid, layer["thickness"])
            if layer.get("microstructure", "dense") == "dense" and not any(m["type"] == "bevel" for m in mods):
                mods.append(dict(type="bevel", width=clamp_bevel_width(.012, layer["thickness"]), segments=3))
            data = dict(layer, color_rgb=spec["base_color_rgb"], resolved_material=spec, modifiers=mods)
            if layer.get("microstructure") == "polycrystalline":
                data["cells"] = _grain_cells(params["width"], params["depth"], layer["thickness"],
                                             layer.get("grain_count", 86), seed)
            elif layer.get("microstructure") == "particle_bed":
                key = layer.get("matrix_color_key")
                if key is not None and key not in colors:
                    raise ValueError(f"NATIVE_INVALID {oid}.{lid} unknown matrix_color_key {key}")
                matrix = materials.resolve_material_spec(layer.get("matrix_material_preset", "porous_carbon"),
                                                         colors[key] if key else "#30343C")
                transparent |= matrix["is_transparent"]
                data["matrix"] = matrix
                cuts = [m for m in mods if m["type"] == "cutaway"]
                data["balls"] = _pack_particles(params["width"], params["depth"], layer, cuts, seed)
            layers.append(data)
        thinnest = min(layer["thickness"] for layer in layers)
        modifiers = [dict(m) for m in obj.get("modifiers", [])]
        for m in modifiers:
            if m["type"] == "bevel":
                m["width"] = clamp_bevel_width(m["width"], thinnest)
        objects.append({
            "object_id": oid, "generator": obj["generator"], "seed": obj["seed"],
            "transform": obj.get("transform", {}), "params": {**params, "layers": layers},
            "modifiers": modifiers,
        })
    stacks = {item["object_id"]: item for item in objects}
    scatters = []
    for obj in scatter_nodes:
        color_key = obj["params"]["color_key"]
        if color_key not in colors:
            raise ValueError(f"NATIVE_INVALID {obj['object_id']} unknown color_key {color_key!r}")
        spec = materials.resolve_material_spec(obj["material_preset"], colors[color_key], obj.get("material_overrides"))
        scatters.append(build_scatter_item(obj, stacks, spec, scatters))
        transparent |= spec["is_transparent"]
    objects.extend(scatters)
    if not objects:
        return None
    return {
        "native_geometry_version": NATIVE_GEOMETRY_VERSION,
        "material_library_version": materials.MATERIAL_LIBRARY_VERSION,
        "has_transparent_materials": transparent,
        "objects": objects,
    }
