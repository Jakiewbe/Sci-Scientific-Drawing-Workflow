"""Blender-native IR validation and deterministic JSON scene construction."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

from sci_fig.backends import material_library as materials

NATIVE_GEOMETRY_VERSION = "1.0"
NATIVE_BLENDER_GENERATORS = frozenset({"blender_layered_stack"})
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
    ids = set()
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
                ids.add(lid)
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
            if "z_from_layer" in mod and (not isinstance(mod["z_from_layer"], str)
                                          or mod["z_from_layer"] not in ids):
                errors.append(f"{label} unknown z_from_layer")
            if mod.keys() - {"type", "mode", "x_frac", "y_frac", "z_from_layer"}:
                errors.append(f"{label} unknown cutaway parameter")
        else:
            errors.append(f"{label} unsupported modifier type")
    return errors


def build_native_scene_payload(group, obj_map, entity_map, colors) -> Optional[Dict[str, Any]]:
    objects = []
    transparent = False
    seen = set()
    for oid in group["member_object_ids"]:
        obj = obj_map[oid]
        if not is_native_blender_node(obj):
            continue
        errors = validate_native_blender_node(obj, oid)
        if errors:
            raise ValueError("; ".join(errors))
        params = obj["params"]
        layers = []
        for layer in params["layers"]:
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
            layers.append({**layer, "color_rgb": spec["base_color_rgb"], "resolved_material": spec})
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
    if not objects:
        return None
    return {
        "native_geometry_version": NATIVE_GEOMETRY_VERSION,
        "material_library_version": materials.MATERIAL_LIBRARY_VERSION,
        "has_transparent_materials": transparent,
        "objects": objects,
    }
