"""Versioned, declarative Principled materials. RGB values in the payload are sRGB."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

MATERIAL_LIBRARY_VERSION = "1.2"

# Only parameters declared by a preset can be overridden. No node names or code
# are accepted from IR. Distances and volume density use Blender scene units.
MATERIAL_PRESETS = {
    "brushed_metal": dict(roughness=.32, metallic=.94, anisotropy=.78,
                          brush_ratio=48., brush_axis="X", bump_strength=.075, bump_scale=78.),
    "matte_ceramic": dict(roughness=.65, specular=.29, bump_strength=.055, bump_scale=105.),
    "polycrystalline_solid": dict(roughness=.49, specular=.38, grain_scale=32.,
                                   boundary_contrast=.095, grain_variance=.15, bump_strength=.095),
    "translucent_electrolyte": dict(roughness=.12, transmission=.76, ior=1.41,
                                    absorption_density=.38, coat=.16),
    "satin_polymer": dict(roughness=.43, specular=.32, sheen=.18, subsurface=.055,
                           subsurface_scale=.04),
    "porous_carbon": dict(roughness=.9, specular=.12, bump_strength=.42,
                          bump_scale=22., fine_scale=115., roughness_variance=.17),
    "active_particle": dict(roughness=.53, coat=.045, sheen=.055, bump_strength=.34,
                            bump_scale=26., fine_scale=90.),
    "emissive_ion": dict(roughness=.21, specular=.48, coat=.4, emission_strength=.65),
    "translucent_crystal": dict(roughness=.39, specular=.14, transmission=.24, ior=1.16, alpha=.43),
}

_RANGES = {
    "ior": (1., 2.6), "brush_ratio": (1., 64.), "transmission": (0., .98),
    "absorption_density": (0., 20.), "emission_strength": (0., 3.),
    "bump_strength": (0., .5), "grain_variance": (0., .5),
    **{key: (.01, 1000.) for key in ("grain_scale", "bump_scale", "fine_scale")},
}
_BSDF = frozenset(("roughness", "metallic", "specular", "anisotropy", "transmission",
                   "ior", "coat", "sheen", "subsurface", "subsurface_scale", "emission_strength", "alpha"))


def validate_material_preset(preset_name: str, overrides: Optional[dict] = None,
                             context: str = "") -> List[str]:
    prefix = f"MATERIAL_PRESET_INVALID {context}"
    if not isinstance(preset_name, str) or preset_name not in MATERIAL_PRESETS:
        return [f"{prefix} unknown material_preset {preset_name!r}"]
    if overrides is not None and not isinstance(overrides, dict):
        return [f"{prefix} material_overrides must be an object"]
    errors = []
    for key, value in (overrides or {}).items():
        if key not in MATERIAL_PRESETS[preset_name]:
            errors.append(f"{prefix} unsupported override {key!r} for {preset_name}")
        elif key == "brush_axis":
            if value not in ("X", "Y", "Z", "x", "y", "z"):
                errors.append(f"{prefix} brush_axis must be X, Y or Z")
        else:
            lo, hi = _RANGES.get(key, (0., 1.))
            if type(value) not in (int, float) or not lo <= value <= hi or not math.isfinite(value):
                errors.append(f"{prefix} {key} must be finite in [{lo}, {hi}]")
    return errors


def resolve_slot_material(preset_name: str, overrides: Optional[dict] = None) -> Dict[str, Any]:
    """Resolve physical properties independently of the imported glTF base color."""
    errors = validate_material_preset(preset_name, overrides)
    if errors:
        raise ValueError("; ".join(errors))
    values = {"metallic": 0., **MATERIAL_PRESETS[preset_name], **(overrides or {})}
    if "brush_axis" in values:
        values["brush_axis"] = values["brush_axis"].upper()
    transparent = values.get("transmission", 0.) > 0 or values.get("alpha", 1.) < 1.
    return {
        "material_library_version": MATERIAL_LIBRARY_VERSION,
        "preset": preset_name,
        "bsdf": {k: v for k, v in values.items() if k in _BSDF},
        "procedural": {k: v for k, v in values.items() if k not in _BSDF},
        "is_transparent": transparent,
        "visualization_transparency": transparent,
    }


def resolve_material_spec(preset_name: str, base_color_hex: str,
                          overrides: Optional[dict] = None) -> Dict[str, Any]:
    if not isinstance(base_color_hex, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", base_color_hex):
        raise ValueError("Material base color must be #RRGGBB")
    spec = resolve_slot_material(preset_name, overrides)
    spec["base_color_rgb"] = [int(base_color_hex[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return spec
