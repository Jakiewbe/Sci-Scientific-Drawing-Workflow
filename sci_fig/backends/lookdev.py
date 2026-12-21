"""Single-source 3D Lookdev & Lighting resolver (pure Python, zero bpy dependency).

Shared by:
- `sci_fig/ir/validator.py` (schema & range validation)
- `sci_fig/compositor/cache.py` (deterministic cache hashing; legacy projects stay hash-identical)
- `sci_fig/backends/_blender_worker.py` (procedural micro-bump, Fresnel rim sheen, SSS, lighting rigs)
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from sci_fig.backends.material_library import resolve_slot_material, validate_material_preset

LOOKDEV_PRESETS: Tuple[str, ...] = (
    "studio_soft",
    "bio_translucent",
    "nano_matte",
    "glass_lab",
    "scientific_dramatic",
    "flat_clay",
    "calibrated_materials",
    "stylized_matte",
    "editorial_bio",
    "molecular_satin",
    "journal_studio",
)

LIGHTING_RIGS: Tuple[str, ...] = (
    "three_softbox",
    "rim_dominant",
    "top_flat",
    "gradient_world",
    "studio_dome",
    "journal_softbox",
)

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

_PRESET_CONFIG: Dict[str, Dict[str, Any]] = {
    "journal_studio": {
        "rig": "journal_softbox",
        "exposure": 0.26,
        "world_color": "#EBF3FB",
        "world_strength": 0.48,
        "view_transform": "AgX",
        "look": "AgX - Medium High Contrast",
        "material_defaults": {
            "roughness_bias": 0.0, "bump_strength": 0.035, "bump_scale": 22.0,
            "rim_sheen": 0.24, "subsurface_weight": 0.0, "coat_weight": 0.22,
        },
    },
    "studio_soft": {
        "rig": "three_softbox",
        "exposure": 0.15,
        "world_color": "#F7FAFF",
        "world_strength": 0.82,
        "view_transform": "AgX",
        "look": "AgX - Medium Contrast",
        "material_defaults": {
            "roughness_bias": 0.0,
            "bump_strength": 0.0,
            "bump_scale": 12.0,
            "rim_sheen": 0.0,
            "subsurface_weight": 0.0,
            "coat_weight": 0.0,
        },
    },
    "bio_translucent": {
        "rig": "rim_dominant",
        "exposure": 0.22,
        "world_color": "#F4F9FC",
        "world_strength": 0.90,
        "view_transform": "AgX",
        "look": "AgX - Medium High Contrast",
        "material_defaults": {
            "roughness_bias": 0.04,
            "bump_strength": 0.055,
            "bump_scale": 18.0,
            "rim_sheen": 0.38,
            "subsurface_weight": 0.42,
            "coat_weight": 0.28,
        },
    },
    "nano_matte": {
        "rig": "three_softbox",
        "exposure": 0.18,
        "world_color": "#FAFBFD",
        "world_strength": 0.78,
        "view_transform": "AgX",
        "look": "AgX - Medium High Contrast",
        "material_defaults": {
            "roughness_bias": 0.10,
            "bump_strength": 0.09,
            "bump_scale": 26.0,
            "rim_sheen": 0.18,
            "subsurface_weight": 0.0,
            "coat_weight": 0.08,
        },
    },
    "glass_lab": {
        "rig": "gradient_world",
        "exposure": 0.20,
        "world_color": "#F6FAFF",
        "world_strength": 0.95,
        "view_transform": "AgX",
        "look": "AgX - Medium Contrast",
        "material_defaults": {
            "roughness_bias": -0.05,
            "bump_strength": 0.015,
            "bump_scale": 20.0,
            "rim_sheen": 0.22,
            "subsurface_weight": 0.0,
            "coat_weight": 0.45,
        },
    },
    "scientific_dramatic": {
        "rig": "rim_dominant",
        "exposure": 0.12,
        "world_color": "#EEF2F7",
        "world_strength": 0.62,
        "view_transform": "AgX",
        "look": "AgX - High Contrast",
        "material_defaults": {
            "roughness_bias": 0.02,
            "bump_strength": 0.075,
            "bump_scale": 22.0,
            "rim_sheen": 0.42,
            "subsurface_weight": 0.08,
            "coat_weight": 0.20,
        },
    },
    "flat_clay": {
        "rig": "top_flat",
        "exposure": 0.20,
        "world_color": "#FFFFFF",
        "world_strength": 1.05,
        "view_transform": "AgX",
        "look": "AgX - Base Contrast",
        "material_defaults": {
            "roughness_bias": 0.35,
            "bump_strength": 0.02,
            "bump_scale": 16.0,
            "rim_sheen": 0.0,
            "subsurface_weight": 0.0,
            "coat_weight": 0.0,
        },
    },
    "calibrated_materials": {
        "rig": "studio_dome",
        "exposure": 0.24,
        "world_color": "#EEF4FA",
        "world_strength": 0.90,
        "view_transform": "AgX",
        "look": "AgX - Medium Contrast",
        "flat_angle_deg": 32.0,
        "material_defaults": {
            "roughness_bias": -0.02,
            "bump_strength": 0.015,
            "bump_scale": 55.0,
            "rim_sheen": 0.08,
            "subsurface_weight": 0.0,
            "coat_weight": 0.16,
        },
    },
    "stylized_matte": {
        "rig": "studio_dome",
        "exposure": 0.22,
        "world_color": "#F5F8FC",
        "world_strength": 0.96,
        "view_transform": "AgX",
        "look": "AgX - Base Contrast",
        "flat_angle_deg": 32.0,
        "material_defaults": {
            "roughness_bias": 0.28,
            "bump_strength": 0.0,
            "bump_scale": 16.0,
            "rim_sheen": 0.12,
            "subsurface_weight": 0.0,
            "coat_weight": 0.0,
        },
    },
    "editorial_bio": {
        "rig": "studio_dome",
        "exposure": 0.26,
        "world_color": "#F6FAFD",
        "world_strength": 0.85,
        "view_transform": "AgX",
        "look": "AgX - Medium Contrast",
        "material_defaults": {
            "roughness_bias": 0.02,
            "bump_strength": 0.03,
            "bump_scale": 22.0,
            "rim_sheen": 0.30,
            "subsurface_weight": 0.36,
            "coat_weight": 0.24,
        },
    },
    "molecular_satin": {
        "rig": "studio_dome",
        "exposure": 0.16,
        "world_color": "#E6EEF8",
        "world_strength": 0.54,
        "view_transform": "AgX",
        "look": "AgX - Medium High Contrast",
        "key_scale": 1.38,
        "rim_ratio": 0.72,
        "material_defaults": {
            "roughness_bias": -0.06,
            "bump_strength": 0.0,
            "bump_scale": 24.0,
            "rim_sheen": 0.14,
            "subsurface_weight": 0.0,
            "coat_weight": 0.42,
        },
    },
}

_ALLOWED_LOOKDEV_KEYS = frozenset({
    "preset",
    "exposure",
    "world_color",
    "world_strength",
    "bump_strength",
    "rim_sheen",
    "subsurface_weight",
    "materials",
    "ground_shadow",
    # Keep backwards compatibility with existing descriptive Phase 1-6 soft strings
    "lighting",
    "shadow",
    "finish",
    "style",
    "shading",
    "palette",
    "background",
    "camera_style",
    "notes",
})

_ALLOWED_LIGHTING_KEYS = frozenset({
    "rig",
    "key_azimuth_deg",
    "key_elevation_deg",
    "key_scale",
    "fill_ratio",
    "rim_ratio",
    "strip_ratio",
    "world_color",
    "world_strength",
    "exposure",
    # Descriptive legacy keys if any
    "preset",
    "style",
})


def _hex_to_rgb01(hx: str) -> List[float]:
    h = hx.lstrip("#")
    return [round(int(h[i : i + 2], 16) / 255.0, 5) for i in (0, 2, 4)]


def _is_finite_num(v: Any) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(float(v))


def validate_lookdev_and_lighting(
    lookdev: Optional[Dict[str, Any]],
    lighting: Optional[Dict[str, Any]],
    context: str = "lookdev",
) -> List[str]:
    errs: List[str] = []
    if lookdev is not None:
        if not isinstance(lookdev, dict):
            errs.append(f"LOOKDEV_INVALID {context} must be an object")
        else:
            preset = lookdev.get("preset")
            if preset is not None and preset not in LOOKDEV_PRESETS:
                errs.append(f"LOOKDEV_INVALID {context}.preset={preset!r} not in {LOOKDEV_PRESETS}")
            for num_k, lo, hi in (
                ("exposure", -2.0, 2.0),
                ("world_strength", 0.0, 3.0),
                ("bump_strength", 0.0, 0.5),
                ("rim_sheen", 0.0, 1.0),
                ("subsurface_weight", 0.0, 1.0),
            ):
                if num_k in lookdev and lookdev[num_k] is not None:
                    v = lookdev[num_k]
                    if not _is_finite_num(v) or not (lo <= float(v) <= hi):
                        errs.append(f"LOOKDEV_INVALID {context}.{num_k}={v!r} must be finite in [{lo}, {hi}]")
            if "ground_shadow" in lookdev and type(lookdev["ground_shadow"]) is not bool:
                errs.append(f"LOOKDEV_INVALID {context}.ground_shadow must be boolean")
            wc = lookdev.get("world_color")
            if wc is not None and (not isinstance(wc, str) or not _HEX_RE.match(wc)):
                errs.append(f"LOOKDEV_INVALID {context}.world_color={wc!r} must be #RRGGBB")
            mats = lookdev.get("materials")
            if mats is not None:
                if not isinstance(mats, dict):
                    errs.append(f"LOOKDEV_INVALID {context}.materials must be an object")
                else:
                    for mk, mv in mats.items():
                        if not isinstance(mv, dict):
                            errs.append(f"LOOKDEV_INVALID {context}.materials[{mk!r}] must be an object")
                            continue
                        if "preset" in mv:
                            errs.extend(validate_material_preset(
                                mv["preset"], {k: v for k, v in mv.items() if k != "preset"},
                                f"{context}.materials[{mk!r}]"))
                            continue
                        for pk, lo, hi in (
                            ("roughness", 0.0, 1.0),
                            ("metallic", 0.0, 1.0),
                            ("subsurface", 0.0, 1.0),
                            ("transmission", 0.0, 1.0),
                            ("coat", 0.0, 1.0),
                            ("bump_strength", 0.0, 0.5),
                            ("brush_ratio", 1.0, 64.0),
                            ("ior", 1.0, 2.6),
                        ):
                            if pk in mv and mv[pk] is not None:
                                if not _is_finite_num(mv[pk]) or not (lo <= float(mv[pk]) <= hi):
                                    errs.append(f"LOOKDEV_INVALID {context}.materials[{mk!r}].{pk}={mv[pk]!r} out of [{lo}, {hi}]")

    if lighting is not None:
        if not isinstance(lighting, dict):
            errs.append(f"LIGHTING_INVALID {context} must be an object")
        else:
            rig = lighting.get("rig")
            if "strip_ratio" in lighting and rig != "studio_dome":
                errs.append(f"LIGHTING_INVALID {context}.strip_ratio requires explicit studio_dome rig")
            if rig is not None and rig not in LIGHTING_RIGS:
                errs.append(f"LIGHTING_INVALID {context}.rig={rig!r} not in {LIGHTING_RIGS}")
            for num_k, lo, hi in (
                ("key_azimuth_deg", -360.0, 360.0),
                ("key_elevation_deg", 5.0, 88.0),
                ("key_scale", 0.1, 4.0),
                ("fill_ratio", 0.0, 2.0),
                ("rim_ratio", 0.0, 3.0),
                ("strip_ratio", 0.0, 1.0),
                ("world_strength", 0.0, 3.0),
                ("exposure", -2.0, 2.0),
            ):
                if num_k in lighting and lighting[num_k] is not None:
                    v = lighting[num_k]
                    if not _is_finite_num(v) or not (lo <= float(v) <= hi):
                        errs.append(f"LIGHTING_INVALID {context}.{num_k}={v!r} must be finite in [{lo}, {hi}]")
            wc = lighting.get("world_color")
            if wc is not None and (not isinstance(wc, str) or not _HEX_RE.match(wc)):
                errs.append(f"LIGHTING_INVALID {context}.world_color={wc!r} must be #RRGGBB")
    return errs


def is_active_lookdev(
    visual_direction_lookdev: Optional[Dict[str, Any]],
    group_lighting: Optional[Dict[str, Any]],
) -> bool:
    """Return True only when explicit Phase-7 structured lookdev/lighting controls are active.

    Keeps Phase 1-6 legacy IRs (which only had free-form soft lookdev comments like
    `{"lighting": "soft_studio"}` or empty `{}`) 100% hash-identical and render-identical.
    """
    structured_ld = {
        "preset",
        "exposure",
        "world_color",
        "world_strength",
        "bump_strength",
        "rim_sheen",
        "subsurface_weight",
        "materials",
        "ground_shadow",
    }
    structured_lt = {
        "rig",
        "key_azimuth_deg",
        "key_elevation_deg",
        "key_scale",
        "fill_ratio",
        "rim_ratio",
        "world_color",
        "world_strength",
        "exposure",
    }
    if isinstance(visual_direction_lookdev, dict):
        active_ld = {k for k in structured_ld if visual_direction_lookdev.get(k) is not None}
        if not visual_direction_lookdev.get("ground_shadow"):
            active_ld.discard("ground_shadow")
        if active_ld and not (active_ld == {"preset"} and visual_direction_lookdev.get("preset") == "studio_soft"):
            return True
    if isinstance(group_lighting, dict):
        if any(group_lighting.get(k) is not None for k in structured_lt):
            return True
    return False


def _spherical_pos(dist: float, az_deg: float, el_deg: float) -> List[float]:
    az = math.radians(az_deg)
    el = math.radians(el_deg)
    r_xy = dist * math.cos(el)
    return [
        round(r_xy * math.cos(az), 4),
        round(r_xy * math.sin(az), 4),
        round(dist * math.sin(el), 4),
    ]


def _resolve_slots(ld):
    slots = {}
    for name, slot in (ld.get("materials") or {}).items():
        if "preset" in slot:
            overrides = {k: v for k, v in slot.items() if k != "preset"}
            spec = resolve_slot_material(slot["preset"], overrides)
            slot = {"preset": slot["preset"], "resolved_material": spec}
        slots[name] = slot
    return slots


def has_material_presets(lookdev):
    return any("preset" in slot for slot in ((lookdev or {}).get("materials") or {}).values())


def resolve_lookdev(
    visual_direction_lookdev: Optional[Dict[str, Any]],
    group_lighting: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Resolve deterministic Blender lookdev & lighting job payload, or None for legacy default."""
    # A flow can contain two identically named mesh parts with different
    # finishes. Keep their resolved material slots local to the render group.
    if isinstance(group_lighting, dict):
        overrides = {k: group_lighting[k] for k in ("materials","ground_shadow") if k in group_lighting}
        if "lookdev_preset" in group_lighting:
            overrides["preset"] = group_lighting["lookdev_preset"]
        visual_direction_lookdev = {**(visual_direction_lookdev or {}), **overrides}
    if not is_active_lookdev(visual_direction_lookdev, group_lighting):
        return None
    ld = visual_direction_lookdev if isinstance(visual_direction_lookdev, dict) else {}
    lt = group_lighting if isinstance(group_lighting, dict) else {}

    preset_name = str(ld.get("preset") or "studio_soft")
    if preset_name not in _PRESET_CONFIG:
        preset_name = "studio_soft"
    base = _PRESET_CONFIG[preset_name]

    rig = str(lt.get("rig") or base["rig"])
    exposure = float(lt.get("exposure") if lt.get("exposure") is not None else (ld.get("exposure") if ld.get("exposure") is not None else base["exposure"]))
    world_hex = str(lt.get("world_color") or ld.get("world_color") or base["world_color"])
    world_strength = float(
        lt.get("world_strength")
        if lt.get("world_strength") is not None
        else (ld.get("world_strength") if ld.get("world_strength") is not None else base["world_strength"])
    )

    mat_defs = dict(base["material_defaults"])
    for k in ("bump_strength", "rim_sheen", "subsurface_weight"):
        if ld.get(k) is not None:
            mat_defs[k] = float(ld[k])

    # Compute physical 3-point light rig geometry from rig preset + spherical controls
    default_az = -42.0 if rig != "top_flat" else -20.0
    default_el = 44.0 if rig != "top_flat" else 74.0
    key_az = float(lt.get("key_azimuth_deg") if lt.get("key_azimuth_deg") is not None else default_az)
    key_el = float(lt.get("key_elevation_deg") if lt.get("key_elevation_deg") is not None else default_el)
    key_scale = float(lt.get("key_scale") if lt.get("key_scale") is not None else base.get("key_scale", 1.0))

    if rig == "studio_dome":
        # Physically calibrated studio dome: off-mirror-axis Key + Rim (sculpts 3D spheres without blowing out flat slabs)
        key_e = 240.0 * key_scale
        fill_r = float(lt.get("fill_ratio") if lt.get("fill_ratio") is not None else 0.0)
        rim_r = float(lt.get("rim_ratio") if lt.get("rim_ratio") is not None else base.get("rim_ratio", 0.60))
        is_mol = preset_name == "molecular_satin"
        lights = [
            {
                "name": "KeyWarmSoft",
                "location": [4.6, -3.4, 5.0] if is_mol else [5.2, -3.2, 4.8],
                "energy": round(key_e, 3),
                "size": 2.4 if is_mol else 4.4,
                "size_y": 2.2 if is_mol else 3.8,
                "color": [1.0, 0.985, 0.94],
            },
            {
                "name": "RimLowCool",
                "location": [-4.8, 3.6, 2.8] if is_mol else [-6.0, 0.8, 1.6],
                "energy": round(key_e * rim_r, 3),
                "size": 1.8 if is_mol else 2.0,
                "size_y": 3.2 if is_mol else 4.4,
                "color": [0.88, 0.95, 1.0],
            },
        ]
        # Low strip light reflects in vertical foils facing -Y, below the key.
        strip = lt.get("strip_ratio")
        if strip:
            lights.append({
                "name": "FoilStrip", "location": [-2.35, -4.2, -2.0],
                "energy": round(key_e * strip, 3), "size": 0.84, "size_y": 3.6,
                "color": [0.95, 0.97, 1.0],
            })
        if fill_r > 1e-4:
            lights.append({
                "name": "FillSubtle",
                "location": [-4.8, -4.4, 2.4],
                "energy": round(key_e * fill_r, 3),
                "size": 4.8,
                "color": [0.90, 0.95, 1.0],
            })
        dome_grad = (
            [
                {"pos": 0.12, "rgb": [0.22, 0.26, 0.34]},
                {"pos": 0.50, "rgb": [0.58, 0.65, 0.75]},
                {"pos": 0.85, "rgb": [0.94, 0.96, 1.00]},
            ]
            if is_mol
            else [
                {"pos": 0.15, "rgb": [0.52, 0.56, 0.62]},
                {"pos": 0.52, "rgb": [0.74, 0.79, 0.86]},
                {"pos": 0.82, "rgb": [0.94, 0.96, 1.00]},
            ]
        )
        payload: Dict[str, Any] = {
            "preset": preset_name,
            "rig": rig,
            "exposure": round(exposure, 4),
            "world_color_rgb": _hex_to_rgb01(world_hex),
            "world_strength": round(world_strength, 4),
            "world_gradient": dome_grad,
            "view_transform": base["view_transform"],
            "look": base["look"],
            "lights": lights,
            "material_defaults": {k: round(float(v), 5) for k, v in mat_defs.items()},
            "materials": _resolve_slots(ld),
        }
        if base.get("flat_angle_deg") is not None:
            payload["flat_angle_deg"] = float(base["flat_angle_deg"])
        if ld.get("ground_shadow"):
            payload["ground_shadow"] = True
        return payload

    if rig == "journal_softbox":
        key_scale = float(lt.get("key_scale") if lt.get("key_scale") is not None else 1.45)
        fill_ratio = float(lt.get("fill_ratio") if lt.get("fill_ratio") is not None else .34)
        rim_ratio = float(lt.get("rim_ratio") if lt.get("rim_ratio") is not None else .85)
        key_az = float(lt.get("key_azimuth_deg") if lt.get("key_azimuth_deg") is not None else 42.0)
        key_el = float(lt.get("key_elevation_deg") if lt.get("key_elevation_deg") is not None else 48.0)
        key_e = 210.0 * key_scale
        lights = [
            {"name": "KeyLight", "location": _spherical_pos(8.4, key_az, key_el), "energy": round(key_e, 3), "size": 2.6, "color": [1.0, .975, .935]},
            {"name": "FillLight", "location": _spherical_pos(7.0, key_az - 108.0, 22.0), "energy": round(key_e * fill_ratio, 3), "size": 5.2, "color": [.85, .93, 1.0]},
            {"name": "RimLight", "location": _spherical_pos(7.4, key_az + 148.0, 42.0), "energy": round(key_e * rim_ratio, 3), "size": 2.2, "color": [.96, .99, 1.0]},
            {"name": "TopRibbon", "location": [-2.8, 3.8, 6.2], "energy": round(key_e * .72, 3), "size": 6.8, "size_y": 1.3, "color": [.98, .99, 1.0]},
        ]
        payload = {
            "preset": preset_name, "rig": rig, "exposure": round(exposure, 4),
            "world_color_rgb": _hex_to_rgb01(world_hex), "world_strength": round(world_strength, 4),
            "world_gradient": [{"pos": pos, "rgb": _hex_to_rgb01(tint)} for pos,tint in
                               ((0., "#E5EBF2"), (.5, "#BCCBD9"), (.74, "#EBF3FB"), (1., "#FFFFFF"))],
            "view_transform": base["view_transform"], "look": base["look"], "lights": lights,
            "material_defaults": {k: round(float(v), 5) for k, v in mat_defs.items()},
            "materials": _resolve_slots(ld), "ground_shadow": bool(ld.get("ground_shadow", False)),
            "journal_version": 3, "section_bevel": lt.get("section_bevel", 0.),
        }
        return payload

    if rig == "rim_dominant":
        key_e = 185.0 * key_scale
        fill_r = float(lt.get("fill_ratio") if lt.get("fill_ratio") is not None else 0.42)
        rim_r = float(lt.get("rim_ratio") if lt.get("rim_ratio") is not None else 1.25)
        key_size, fill_size, rim_size = 2.6, 4.5, 2.0
    elif rig == "top_flat":
        key_e = 170.0 * key_scale
        fill_r = float(lt.get("fill_ratio") if lt.get("fill_ratio") is not None else 0.72)
        rim_r = float(lt.get("rim_ratio") if lt.get("rim_ratio") is not None else 0.35)
        key_size, fill_size, rim_size = 5.5, 5.5, 4.0
    elif rig == "gradient_world":
        key_e = 230.0 * key_scale
        fill_r = float(lt.get("fill_ratio") if lt.get("fill_ratio") is not None else 0.55)
        rim_r = float(lt.get("rim_ratio") if lt.get("rim_ratio") is not None else 0.85)
        key_size, fill_size, rim_size = 3.2, 4.8, 2.4
    else:  # three_softbox
        key_e = 210.0 * key_scale
        fill_r = float(lt.get("fill_ratio") if lt.get("fill_ratio") is not None else 0.50)
        rim_r = float(lt.get("rim_ratio") if lt.get("rim_ratio") is not None else 0.64)
        key_size, fill_size, rim_size = 3.0, 4.2, 2.2

    lights = [
        {
            "name": "KeyLight",
            "location": _spherical_pos(8.4, key_az, key_el),
            "energy": round(key_e, 3),
            "size": key_size,
            "color": [1.0, 0.99, 0.97],
        },
        {
            "name": "FillLight",
            "location": _spherical_pos(6.8, key_az - 108.0, max(18.0, key_el * 0.65)),
            "energy": round(key_e * fill_r, 3),
            "size": fill_size,
            "color": [0.93, 0.97, 1.0],
        },
        {
            "name": "RimLight",
            "location": _spherical_pos(7.2, key_az + 148.0, max(25.0, min(68.0, key_el * 0.9))),
            "energy": round(key_e * rim_r, 3),
            "size": rim_size,
            "color": [0.98, 0.995, 1.0],
        },
    ]

    payload_std: Dict[str, Any] = {
        "preset": preset_name,
        "rig": rig,
        "exposure": round(exposure, 4),
        "world_color_rgb": _hex_to_rgb01(world_hex),
        "world_strength": round(world_strength, 4),
        "view_transform": base["view_transform"],
        "look": base["look"],
        "lights": lights,
        "material_defaults": {k: round(float(v), 5) for k, v in mat_defs.items()},
        "materials": _resolve_slots(ld),
        **({"ground_shadow": True} if ld.get("ground_shadow") else {}),
    }
    if base.get("flat_angle_deg") is not None:
        payload_std["flat_angle_deg"] = float(base["flat_angle_deg"])
    return payload_std
