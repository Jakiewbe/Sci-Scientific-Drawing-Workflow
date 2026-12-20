"""Single source of truth for procedural generator parameter bounds & geometric invariants.

Figure IR validation, the 3D geometry backend and the 2D/2.5D vector backends all call into
this module. A parameter set that is rejected at `validate` time can therefore never slip
through a renderer and produce silently overlapping geometry (e.g. membrane head groups,
particle arrays, stacked nanosheets or oversized crystal supercells).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

MAX_CRYSTAL_ATOMS = 4096

MEMBRANE_DEFAULTS: Dict[str, Any] = {
    "n_lipids": 7,
    "n_rows": 2,
    "width": 2.4,
    "depth": 1.2,
    "thickness": 0.64,
    "head_radius": 0.11,
    "tail_radius": 0.036,
}
PARTICLE_ARRAY_DEFAULTS: Dict[str, Any] = {
    "shape": "sphere",
    "grid": [3, 3],
    "spacing": 0.46,
    "radius": 0.11,
    "height": 0.36,
    "jitter": 0.03,
    "base_slab": True,
    "base_thickness": 0.14,
}
NANOSHEET_DEFAULTS: Dict[str, Any] = {
    "width": 1.85,
    "depth": 1.55,
    "thickness": 0.055,
    "layers": 2,
    "layer_gap": 0.34,
    "wrinkle_amplitude": 0.14,
    "wrinkle_freq": 2.8,
    "grid_n": 34,
    "alpha": 1.0,
}
BEAKER_DEFAULTS: Dict[str, Any] = {
    "radius": 0.72,
    "height": 1.65,
    "wall_thickness": 0.06,
    "liquid_fill": 0.62,
}
POROUS_SPHERE_DEFAULTS: Dict[str, Any] = {"radius": 0.85, "pore_radius": 0.19, "pore_count": 28}
HIERARCHICAL_POROUS_DEFAULTS: Dict[str, Any] = {
    "radius": 0.88,
    "macro_radius": 0.21,
    "meso_radius": 0.085,
    "macro_pores": 16,
    "meso_pores": 38,
    "res": 80,
}
SEI_RING_DEFAULTS: Dict[str, Any] = {"r_min": 0.28, "r_max": 0.52, "height": 0.06}
SUBSTRATE_SLAB_DEFAULTS: Dict[str, Any] = {"size": [2.2, 1.5, 0.28]}
ELECTROLYTE_SLAB_DEFAULTS: Dict[str, Any] = {"size": [2.12, 1.44, 0.72]}
ION_CLUSTER_DEFAULTS: Dict[str, Any] = {"radius": 0.082}
CORE_SHELL_DEFAULTS: Dict[str, Any] = {"core_radius": 0.52, "shell_thickness": 0.24, "outer_coating": 0.12}


def _is_finite_number(v: Any) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    return math.isfinite(float(v))


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_pos_num(v: Any, allow_zero: bool = False) -> bool:
    if not _is_finite_number(v):
        return False
    return float(v) >= 0.0 if allow_zero else float(v) > 0.0


def _merged(defaults: Dict[str, Any], params: Dict[str, Any], kinds: Dict[str, str]) -> Dict[str, Any]:
    """Merge caller params over generator defaults, ignoring values of the wrong type."""
    eff = dict(defaults)
    for k, kind in kinds.items():
        if k not in params:
            continue
        v = params[k]
        if kind == "int" and _is_int(v):
            eff[k] = int(v)
        elif kind == "pos" and _is_num_any(v):
            eff[k] = float(v)
        elif kind == "size3" and isinstance(v, list) and len(v) == 3 and all(_is_pos_num(x) for x in v):
            eff[k] = [float(x) for x in v]
        elif kind == "bool" and isinstance(v, bool):
            eff[k] = v
        elif kind == "str" and isinstance(v, str):
            eff[k] = v
    return eff


def _is_num_any(v: Any) -> bool:
    return _is_finite_number(v)


def membrane_effective_params(params: Dict[str, Any]) -> Dict[str, Any]:
    eff = _merged(
        MEMBRANE_DEFAULTS,
        params,
        {
            "n_lipids": "int",
            "n_rows": "int",
            "width": "pos",
            "depth": "pos",
            "thickness": "pos",
            "head_radius": "pos",
            "tail_radius": "pos",
        },
    )
    return eff


def membrane_head_z(head_radius: float, thickness: float) -> float:
    """Z offset of leaflet head centres in world units (shared by 3D geometry and 2D layout)."""
    return max(0.65 * head_radius, 0.30 * thickness)


def particle_array_effective_params(params: Dict[str, Any]) -> Dict[str, Any]:
    eff = _merged(
        PARTICLE_ARRAY_DEFAULTS,
        params,
        {
            "shape": "str",
            "grid": "size3",
            "spacing": "pos",
            "radius": "pos",
            "height": "pos",
            "jitter": "pos",
            "base_slab": "bool",
            "base_thickness": "pos",
        },
    )
    gr = params.get("grid")
    if isinstance(gr, list) and len(gr) == 2 and all(_is_int(v) for v in gr):
        eff["grid"] = [int(gr[0]), int(gr[1])]
    for k in ("spacing", "radius", "height", "jitter", "base_thickness"):
        if k in params and _is_finite_number(params[k]):
            eff[k] = float(params[k])
    return eff


def nanosheet_effective_params(params: Dict[str, Any]) -> Dict[str, Any]:
    eff = _merged(
        NANOSHEET_DEFAULTS,
        params,
        {
            "width": "pos",
            "depth": "pos",
            "thickness": "pos",
            "layers": "int",
            "layer_gap": "pos",
            "wrinkle_amplitude": "pos",
            "wrinkle_freq": "pos",
            "grid_n": "int",
            "alpha": "pos",
        },
    )
    return eff


def beaker_effective_params(params: Dict[str, Any]) -> Dict[str, Any]:
    return _merged(
        BEAKER_DEFAULTS,
        params,
        {"radius": "pos", "height": "pos", "wall_thickness": "pos", "liquid_fill": "pos"},
    )


def porous_sphere_effective_params(params: Dict[str, Any]) -> Dict[str, Any]:
    eff = _merged(POROUS_SPHERE_DEFAULTS, params, {"radius": "pos", "pore_radius": "pos", "pore_count": "int"})
    return eff


def hierarchical_porous_effective_params(params: Dict[str, Any]) -> Dict[str, Any]:
    return _merged(
        HIERARCHICAL_POROUS_DEFAULTS,
        params,
        {
            "radius": "pos",
            "macro_radius": "pos",
            "meso_radius": "pos",
            "macro_pores": "int",
            "meso_pores": "int",
            "res": "int",
        },
    )


def sei_ring_effective_params(params: Dict[str, Any]) -> Dict[str, Any]:
    return _merged(SEI_RING_DEFAULTS, params, {"r_min": "pos", "r_max": "pos", "height": "pos"})


def ion_cluster_effective_params(params: Dict[str, Any]) -> Dict[str, Any]:
    return _merged(ION_CLUSTER_DEFAULTS, params, {"radius": "pos"})


def core_shell_effective_params(params: Dict[str, Any]) -> Dict[str, Any]:
    return _merged(
        CORE_SHELL_DEFAULTS,
        params,
        {"core_radius": "pos", "shell_thickness": "pos", "outer_coating": "pos"},
    )


def crystal_supercell(params: Dict[str, Any]) -> Optional[List[int]]:
    sc = params.get("supercell", [2, 2, 2])
    if not isinstance(sc, list) or len(sc) != 3:
        return None
    if any(not (_is_int(v) and 1 <= v <= 12) for v in sc):
        return None
    return [int(v) for v in sc]


def crystal_atom_count_errors(unit_atom_count: int, supercell: Any) -> List[str]:
    if not isinstance(supercell, list) or len(supercell) != 3 or any(not _is_int(v) or v < 1 for v in supercell):
        return []
    total = int(unit_atom_count) * int(supercell[0]) * int(supercell[1]) * int(supercell[2])
    if total > MAX_CRYSTAL_ATOMS:
        return [
            f"supercell={supercell!r} would draw {total} atoms (> {MAX_CRYSTAL_ATOMS} deterministic render budget); "
            f"reduce supercell"
        ]
    return []


def generator_param_errors(gen: str, params: Dict[str, Any]) -> List[str]:
    """Return ordered parameter/invariant error messages (without the `GENERATOR_PARAM_INVALID` prefix)."""
    if not isinstance(params, dict):
        return []
    if gen == "external_svg":
        from sci_fig.backends.external_svg import external_svg_param_errors

        return external_svg_param_errors(params)
    errs: List[str] = []

    for key, (lo, hi) in {
        "beaker_liquid": {"particles":(0,300)}, "tube_furnace":{"coils":(3,30)},
        "nanosheet_wrinkled":{"loading":(0,250)}, "core_shell_cutaway":{"mesh_grid":(56,144)},
        "hierarchical_porous":{"mesh_grid":(56,144)}
    }.get(gen,{}).items():
        if key in params and not (_is_int(params[key]) and lo<=params[key]<=hi):
            errs.append(f"{key} must be an integer between {lo} and {hi}")
    ranges = {
        "beaker_liquid": {"vortex":(0,.45)},
        "nanosheet_wrinkled": {"curl":(0,.4),"particle_radius":(.012,.18)},
    }.get(gen,{})
    if gen in ("core_shell_cutaway","hierarchical_porous") and "mesh_grid" in params:
        ranges = {"porosity":(0,.62), "pore_radius":(.001,100), "cut_degrees":(0,180)}
        if gen == "core_shell_cutaway":
            ranges["shell_opacity"] = (.05,1)
        if params.get("morphology") not in ("sphere","irregular_sphere"):
            errs.append("Expected sphere or irregular_sphere")
        for name in ranges:
            if name not in params:
                errs.append(f"Missing {name}")
    for key,(lo,hi) in ranges.items():
        if key in params and not (_is_finite_number(params[key]) and lo<=params[key]<=hi):
            errs.append(f"{key} must be in [{lo}, {hi}]")
    if gen=="tube_furnace":
        for name in ("body_color_key","sample_color_key","coils"):
            if name not in params:
                errs.append(f"Missing {name}")
    if gen == "beaker_liquid":
        for k in ("radius", "height", "wall_thickness"):
            if k in params and not _is_pos_num(params[k]):
                errs.append(f"params.{k}={params[k]!r} must be > 0")
        if "liquid_fill" in params and not (_is_pos_num(params["liquid_fill"], allow_zero=True) and float(params["liquid_fill"]) <= 1.0):
            errs.append(f"params.liquid_fill={params['liquid_fill']!r} must be in [0, 1]")
        eff = beaker_effective_params(params)
        if eff["wall_thickness"] >= eff["radius"]:
            errs.append(
                f"wall_thickness must be < radius (effective wall_thickness={eff['wall_thickness']!r}, radius={eff['radius']!r})"
            )
        else:
            r_inner = eff["radius"] - eff["wall_thickness"]
            min_inner = max(0.002, 0.02 * eff["radius"])
            if r_inner < min_inner - 1e-12:
                errs.append(
                    f"wall_thickness leaves inner radius {r_inner!r} below the meshable minimum "
                    f"max(0.002, 2% of radius)={min_inner!r} "
                    f"(radius={eff['radius']!r}, wall_thickness={eff['wall_thickness']!r})"
                )
        if eff["height"] < eff["wall_thickness"] + 0.15:
            errs.append(
                f"height must be >= wall_thickness + 0.15 (effective height={eff['height']!r}, wall_thickness={eff['wall_thickness']!r})"
            )

    elif gen == "core_shell_cutaway":
        if "core_radius" in params and not _is_pos_num(params["core_radius"]):
            errs.append("core_radius must be > 0")
        for k in ("shell_thickness", "outer_coating"):
            if k in params and not _is_pos_num(params[k], allow_zero=True):
                errs.append(f"{k}={params[k]!r} must be >= 0")
        if "cut_octant" in params and not isinstance(params["cut_octant"], bool):
            errs.append(f"cut_octant={params['cut_octant']!r} must be bool")
        eff = core_shell_effective_params(params)
        ro = eff["core_radius"] + eff["shell_thickness"] + eff["outer_coating"]
        # A radial band must be 0 (disabled) or meshable on the 80^3 marching-cubes shell grid:
        # at least 0.02 world units AND >= 10% of the outer radius (~3 voxels across the band).
        min_shell = max(0.02, 0.10 * ro)
        for k in ("shell_thickness", "outer_coating"):
            val = eff[k]
            if val > 0.0 and val < min_shell * (1.0 - 1e-9):
                errs.append(
                    f"{k} must be 0 (disabled) or >= max(0.02, 10% of outer radius) "
                    f"(effective {k}={val!r}, required minimum={min_shell:.6g}, outer radius={ro:.6g})"
                )

    elif gen in ("porous_sphere", "hierarchical_porous"):
        if "radius" in params and not _is_pos_num(params["radius"]):
            errs.append(f"params.radius={params['radius']!r} must be > 0")
        for k in ("pore_count", "macro_pores", "meso_pores"):
            if k in params and not (_is_int(params[k]) and 1 <= params[k] <= 200):
                errs.append(f"params.{k}={params[k]!r} must be int in [1, 200]")
        eff_any = (
            porous_sphere_effective_params(params)
            if gen == "porous_sphere"
            else hierarchical_porous_effective_params(params)
        )
        rad_val = float(eff_any["radius"])
        radius_bounded = 0.02 - 1e-12 <= rad_val <= 100.0 + 1e-12
        if not radius_bounded:
            errs.append(
                f"params.radius={eff_any['radius']!r} must be in [0.02, 100] so the marching-cubes grid "
                f"resolves the sphere and pore-volume budgets cannot overflow"
            )
        if gen == "porous_sphere":
            if "pore_radius" in params and not _is_pos_num(params["pore_radius"]):
                errs.append(f"params.pore_radius={params['pore_radius']!r} must be > 0")
            eff = eff_any
            if eff["pore_radius"] >= eff["radius"]:
                errs.append(
                    f"pore_radius must be < radius (effective pore_radius={eff['pore_radius']!r}, radius={eff['radius']!r})"
                )
            elif radius_bounded:
                # Carved pore budget: the geometry carves up to 1.15*pore_radius per pore. Extreme
                # over-carving (summed pore volume > 6x sphere) is rejected; borderline cases are
                # still guaranteed meshable by the backend's solid fallback in `_marching_sdf_mesh`.
                pore_budget = eff["pore_count"] * (1.15 * eff["pore_radius"]) ** 3
                pore_limit = 1.2 * eff["radius"] ** 3
                if pore_budget > pore_limit + 1e-12:
                    errs.append(
                        f"pore coverage too high: pore_count*(1.15*pore_radius)^3={pore_budget:.6g} "
                        f"must be <= 1.2 * radius^3={pore_limit:.6g} (pore_count={eff['pore_count']}, "
                        f"pore_radius={eff['pore_radius']!r}, radius={eff['radius']!r})"
                    )
        else:
            # Geometry clamps macro_pores >= 4 and meso_pores >= 6; validator uses the same floors
            # so requested pore counts always match what is rendered.
            for k, lo in (("macro_pores", 4), ("meso_pores", 6)):
                if k in params and not (_is_int(params[k]) and lo <= params[k] <= 200):
                    errs.append(f"params.{k}={params[k]!r} must be int in [{lo}, 200]")
            for k in ("macro_radius", "meso_radius"):
                if k in params and not _is_pos_num(params[k]):
                    errs.append(f"params.{k}={params[k]!r} must be > 0")
            if "res" in params and not (_is_int(params["res"]) and 56 <= params["res"] <= 100):
                errs.append(f"params.res={params['res']!r} must be int in [56, 100]")
            eff = eff_any
            radii_ok = radius_bounded
            for k in ("macro_radius", "meso_radius"):
                if eff[k] >= eff["radius"]:
                    errs.append(f"{k} must be < radius (effective {k}={eff[k]!r}, radius={eff['radius']!r})")
                    radii_ok = False
            if radii_ok:
                # Macro (incl. channels) + meso carved pore budget: reject extreme over-carving
                # (> 8x sphere); accepted borderline sets are meshable via `_marching_sdf_mesh`.
                carve_budget = (
                    1.2 * eff["macro_pores"] * (1.12 * eff["macro_radius"]) ** 3
                    + eff["meso_pores"] * (1.18 * eff["meso_radius"]) ** 3
                )
                carve_limit = 5.0 * eff["radius"] ** 3
                if carve_budget > carve_limit + 1e-12:
                    errs.append(
                        f"pore coverage too high: 1.2*macro_pores*(1.12*macro_radius)^3 + "
                        f"meso_pores*(1.18*meso_radius)^3={carve_budget:.6g} must be <= 5 * radius^3="
                        f"{carve_limit:.6g} (macro_pores={eff['macro_pores']}, macro_radius={eff['macro_radius']!r}, "
                        f"meso_pores={eff['meso_pores']}, meso_radius={eff['meso_radius']!r}, radius={eff['radius']!r})"
                    )

    elif gen == "nanosheet_wrinkled":
        if "layers" in params and not (_is_int(params["layers"]) and 1 <= params["layers"] <= 6):
            errs.append(f"params.layers={params['layers']!r} must be an integer in [1, 6]")
        if "alpha" in params:
            a = params["alpha"]
            if not _is_pos_num(a) or float(a) > 1.0:
                errs.append(f"params.alpha={a!r} must be in (0, 1]")
        for k in ("width", "depth", "thickness", "layer_gap", "wrinkle_freq"):
            if k in params and not _is_pos_num(params[k]):
                errs.append(f"params.{k}={params[k]!r} must be > 0")
        if "wrinkle_amplitude" in params and not _is_pos_num(params["wrinkle_amplitude"], allow_zero=True):
            errs.append(f"params.wrinkle_amplitude={params['wrinkle_amplitude']!r} must be >= 0")
        if "grid_n" in params and not (_is_int(params["grid_n"]) and 12 <= params["grid_n"] <= 64):
            errs.append(f"params.grid_n={params['grid_n']!r} must be int in [12, 64]")
        eff = nanosheet_effective_params(params)
        # 3D geometry clamps sheet thickness to >= 0.015 world units; validate against the same value.
        eff_thickness = max(0.015, float(eff["thickness"]))
        if eff["layers"] > 1 and eff["layer_gap"] < eff_thickness + 2.0 * eff["wrinkle_amplitude"] - 1e-9:
            errs.append(
                f"layers overlap; layer_gap must be >= max(0.015, thickness) + 2 * wrinkle_amplitude "
                f"(effective layer_gap={eff['layer_gap']!r}, thickness={eff_thickness!r}, "
                f"wrinkle_amplitude={eff['wrinkle_amplitude']!r})"
            )

    elif gen == "particle_array":
        if "grid" in params:
            gr = params["grid"]
            if not isinstance(gr, list) or len(gr) != 2 or any(not (_is_int(v) and 1 <= v <= 20) for v in gr):
                errs.append(f"params.grid={gr!r} must be [int 1..20, int 1..20]")
        if "shape" in params and params["shape"] not in ("sphere", "cylinder", "nanorod", "cube"):
            errs.append(f"params.shape={params['shape']!r} unsupported")
        if "base_slab" in params and not isinstance(params["base_slab"], bool):
            errs.append(f"params.base_slab={params['base_slab']!r} must be bool")
        for k in ("radius", "spacing", "height", "base_thickness"):
            if k in params and not _is_pos_num(params[k]):
                errs.append(f"params.{k}={params[k]!r} must be > 0")
        if "jitter" in params and not _is_pos_num(params["jitter"], allow_zero=True):
            errs.append(f"params.jitter={params['jitter']!r} must be >= 0")
        eff = particle_array_effective_params(params)
        needed = 2.0 * eff["radius"] + 2.0 * eff["jitter"]
        if eff["spacing"] < needed * (1.0 - 1e-9):
            errs.append(
                f"particles overlap; spacing must be >= 2*radius + 2*jitter "
                f"(effective spacing={eff['spacing']!r}, radius={eff['radius']!r}, jitter={eff['jitter']!r})"
            )
        if eff["shape"] in ("cylinder", "nanorod") and eff["height"] < 0.02 - 1e-12:
            errs.append(
                f"rod height must be >= 0.02 so the 2D/2.5D rod body and cap stay renderable "
                f"(effective height={eff['height']!r}, shape={eff['shape']!r})"
            )
        if eff["radius"] < 1e-4 - 1e-15:
            errs.append(
                f"radius must be >= 0.0001 so particles/rods remain renderable in SVG/PPTX physical units "
                f"(effective radius={eff['radius']!r})"
            )
        if eff["spacing"] > 500.0 * eff["radius"] + 1e-12:
            errs.append(
                f"spacing must be <= 500 * radius so rendered particles keep non-zero size at sample panel scales "
                f"(effective spacing={eff['spacing']!r}, radius={eff['radius']!r})"
            )

    elif gen == "membrane_bilayer":
        if "n_lipids" in params and not (_is_int(params["n_lipids"]) and 2 <= params["n_lipids"] <= 40):
            errs.append(f"params.n_lipids={params['n_lipids']!r} must be int in [2, 40]")
        if "n_rows" in params and not (_is_int(params["n_rows"]) and 1 <= params["n_rows"] <= 12):
            errs.append(f"params.n_rows={params['n_rows']!r} must be int in [1, 12]")
        for k in ("width", "depth", "thickness", "head_radius", "tail_radius"):
            if k in params and not _is_pos_num(params[k]):
                errs.append(f"params.{k}={params[k]!r} must be > 0")
        for k in ("head_color_key", "tail_color_key"):
            if k in params and (not isinstance(params[k], str) or not params[k]):
                errs.append(f"params.{k}={params[k]!r} must be a non-empty color-key string")
        if "organic_style" in params and not isinstance(params["organic_style"], bool):
            errs.append(f"params.organic_style={params['organic_style']!r} must be a boolean")
        if "undulation" in params and not (_is_finite_number(params["undulation"]) and 0.0 <= float(params["undulation"]) <= 0.35):
            errs.append(f"params.undulation={params['undulation']!r} must be a finite number in [0.0, 0.35]")
        eff = membrane_effective_params(params)
        hr = float(eff["head_radius"])
        tolerance = 1.0 - 1e-9
        z_head = membrane_head_z(hr, float(eff["thickness"]))
        if z_head < hr * tolerance:
            errs.append(
                f"head groups overlap; thickness must be >= 10/3 * head_radius "
                f"(effective thickness={eff['thickness']!r}, head_radius={eff['head_radius']!r})"
            )
        tail_r_val = float(eff["tail_radius"])
        if tail_r_val < 0.002 - 1e-12 or tail_r_val < 0.05 * hr - 1e-12:
            errs.append(
                f"tail_radius must be >= max(0.002, 5% of head_radius) so 2D/3D tail strokes are visible "
                f"(effective tail_radius={eff['tail_radius']!r}, head_radius={eff['head_radius']!r})"
            )
        tail_len_val = z_head - hr * 0.55
        if tail_len_val < 1.05 * tail_r_val * tolerance:
            errs.append(
                f"tails too short for a continuous 2D/3D tail segment; z_head - 0.55*head_radius must be "
                f">= 1.05*tail_radius (tail length={tail_len_val!r}, tail_radius={eff['tail_radius']!r}, "
                f"head_radius={eff['head_radius']!r}, thickness={eff['thickness']!r})"
            )
        steps: List[tuple] = []
        if eff["n_lipids"] > 1:
            x_step = float(eff["width"]) / (eff["n_lipids"] - 1)
            steps.append(("x", x_step))
            if x_step < 2.0 * hr * tolerance:
                errs.append(
                    f"head groups overlap along x; width / (n_lipids - 1) must be >= 2 * head_radius "
                    f"(effective width={eff['width']!r}, n_lipids={eff['n_lipids']!r}, head_radius={eff['head_radius']!r})"
                )
        if eff["n_rows"] > 1:
            y_step = float(eff["depth"]) / (eff["n_rows"] - 1)
            steps.append(("y", y_step))
            if y_step < 2.0 * hr * tolerance:
                errs.append(
                    f"head groups overlap along y; depth / (n_rows - 1) must be >= 2 * head_radius "
                    f"(effective depth={eff['depth']!r}, n_rows={eff['n_rows']!r}, head_radius={eff['head_radius']!r})"
                )
        for axis, step in steps:
            if step < 2.0 * hr * tolerance:
                continue
            if 2.55 * float(eff["tail_radius"]) > (step - hr) * (1.0 + 1e-9):
                errs.append(
                    f"tails overlap neighbouring head groups along {axis}; 2.55 * tail_radius must be <= step - head_radius "
                    f"(effective tail_radius={eff['tail_radius']!r}, step={step!r}, head_radius={eff['head_radius']!r})"
                )
            if 5.1 * float(eff["tail_radius"]) > step * (1.0 + 1e-9):
                errs.append(
                    f"tails overlap neighbouring tails along {axis}; 5.1 * tail_radius must be <= step "
                    f"(effective tail_radius={eff['tail_radius']!r}, step={step!r})"
                )

    elif gen == "separation_membrane":
        for k in ("width", "depth", "pore_radius"):
            if k in params and not _is_pos_num(params[k]):
                errs.append(f"params.{k} must be > 0")
        for k in ("pore_rows", "pore_cols", "contaminants", "water_count"):
            if k in params and not (_is_int(params[k]) and params[k] >= 0):
                errs.append(f"params.{k} must be a non-negative integer")

    elif gen in ("substrate_slab", "electrolyte_slab"):
        if "size" in params:
            sz = params["size"]
            if not isinstance(sz, list) or len(sz) != 3 or any(not _is_pos_num(v) for v in sz):
                errs.append(f"params.size={sz!r} must be a list of 3 positive numbers")

    elif gen == "sei_ring":
        for k in ("r_min", "r_max", "height"):
            if k in params and not _is_pos_num(params[k]):
                errs.append(f"params.{k}={params[k]!r} must be > 0")
        eff = sei_ring_effective_params(params)
        if eff["r_max"] <= eff["r_min"]:
            errs.append(f"r_max must be > r_min (effective r_min={eff['r_min']!r}, r_max={eff['r_max']!r})")

    elif gen == "ion_cluster":
        if "radius" in params and not _is_pos_num(params["radius"]):
            errs.append(f"params.radius={params['radius']!r} must be > 0")
        if "coords" in params:
            coords = params["coords"]
            ok = (
                isinstance(coords, list)
                and len(coords) > 0
                and all(isinstance(c, list) and len(c) == 3 and all(_is_finite_number(x) for x in c) for c in coords)
            )
            if not ok:
                errs.append(f"params.coords={coords!r} must be a non-empty list of [x, y, z] finite numbers")

    elif gen == "band_alignment":
        layers = params.get("layers")
        if layers is not None:
            if not isinstance(layers, list) or len(layers) == 0:
                errs.append("params.layers must be a non-empty list of layer band specs")
            else:
                for i, lyr in enumerate(layers):
                    if not isinstance(lyr, dict) or not lyr.get("name"):
                        errs.append(f"params.layers[{i}] must be an object with non-empty 'name'")
                        continue
                    lkind = str(lyr.get("kind", "semiconductor")).lower()
                    if lkind == "metal":
                        if "ef" in lyr and not _is_finite_number(lyr["ef"]):
                            errs.append(f"params.layers[{i}].ef={lyr['ef']!r} must be a finite number")
                    else:
                        cb_v, vb_v = lyr.get("cb"), lyr.get("vb")
                        if cb_v is not None and not _is_finite_number(cb_v):
                            errs.append(f"params.layers[{i}].cb={cb_v!r} must be a finite number")
                        if vb_v is not None and not _is_finite_number(vb_v):
                            errs.append(f"params.layers[{i}].vb={vb_v!r} must be a finite number")
                        if _is_finite_number(cb_v) and _is_finite_number(vb_v) and float(cb_v) <= float(vb_v):
                            errs.append(f"params.layers[{i}] requires cb ({cb_v}) > vb ({vb_v})")
                        elif _is_finite_number(cb_v) and _is_finite_number(vb_v) and isinstance(lyr.get("eg_label"), str):
                            import re as _re
                            m_eg = _re.search(r"([0-9]+(?:\.[0-9]+)?)\s*eV", lyr["eg_label"])
                            if m_eg:
                                eg_declared = float(m_eg.group(1))
                                eg_actual = float(cb_v) - float(vb_v)
                                if abs(eg_declared - eg_actual) > 0.05:
                                    errs.append(
                                        f"params.layers[{i}].eg_label='{lyr['eg_label']}' disagrees with cb-vb={eg_actual:.2f} eV"
                                    )
        y_rng = params.get("y_range")
        if y_rng is not None:
            if not (isinstance(y_rng, list) and len(y_rng) == 2 and all(_is_finite_number(v) for v in y_rng) and float(y_rng[0]) > float(y_rng[1])):
                errs.append(f"params.y_range={y_rng!r} must be [e_top, e_bottom] with e_top > e_bottom")

    elif gen == "catalytic_cycle":
        _ALLOWED_ADSORBATES = frozenset({"bare", "cooh", "co", "ooh", "oh", "o", "h"})
        steps = params.get("steps")
        if steps is not None:
            if not isinstance(steps, list) or not (3 <= len(steps) <= 6):
                errs.append("params.steps must be a list of 3 to 6 catalytic intermediate steps")
            else:
                for i, st in enumerate(steps):
                    if not isinstance(st, dict) or not st.get("label"):
                        errs.append(f"params.steps[{i}] must be an object with non-empty 'label'")
                    elif isinstance(st, dict):
                        molecule = st.get("molecule") if isinstance(st.get("molecule"), dict) else st
                        has_molecule_dsl = any(key in molecule for key in ("smiles", "atoms", "bonds"))
                        if has_molecule_dsl and not (isinstance(molecule.get("smiles"), str) or (isinstance(molecule.get("atoms"), list) and isinstance(molecule.get("bonds"), list))):
                            errs.append(f"params.steps[{i}] molecule requires smiles or atoms+bonds")
                        elif "adsorbate" in st and not has_molecule_dsl and str(st["adsorbate"]).lower().strip() not in _ALLOWED_ADSORBATES:
                            errs.append(
                                f"params.steps[{i}].adsorbate={st['adsorbate']!r} must be one of {sorted(_ALLOWED_ADSORBATES)}"
                            )

    elif gen == "energy_profile":
        states = params.get("states")
        if states is not None and (not isinstance(states, list) or len(states) < 2):
            errs.append("params.states must be a list of at least 2 reaction state labels")
        pathways = params.get("pathways")
        pw_len: Optional[int] = None
        all_vals_chk: List[float] = []
        if pathways is not None:
            if not isinstance(pathways, list) or len(pathways) == 0:
                errs.append("params.pathways must be a non-empty list")
            else:
                for i, pw in enumerate(pathways):
                    if not isinstance(pw, dict) or not isinstance(pw.get("values"), list) or len(pw["values"]) < 2:
                        errs.append(f"params.pathways[{i}] must have 'values' list with >=2 finite numbers")
                    elif any(not _is_finite_number(v) for v in pw["values"]):
                        errs.append(f"params.pathways[{i}].values must be finite numbers")
                    else:
                        if pw_len is None:
                            pw_len = len(pw["values"])
                        elif len(pw["values"]) != pw_len:
                            errs.append(
                                f"params.pathways[{i}].values length ({len(pw['values'])}) must match pathways[0] ({pw_len})"
                            )
                        all_vals_chk.extend(float(v) for v in pw["values"])
        if isinstance(states, list) and pw_len is not None and len(states) != pw_len:
            errs.append(f"params.states length ({len(states)}) must match pathway values length ({pw_len})")
        if "y_min" in params and not _is_finite_number(params["y_min"]):
            errs.append(f"params.y_min={params['y_min']!r} must be a finite number")
        if "y_max" in params and not _is_finite_number(params["y_max"]):
            errs.append(f"params.y_max={params['y_max']!r} must be a finite number")
        if "y_step" in params and not _is_pos_num(params["y_step"]):
            errs.append(f"params.y_step={params['y_step']!r} must be a finite positive number (> 0)")
        y_min_p = params.get("y_min")
        y_max_p = params.get("y_max")
        y_step_p = params.get("y_step")
        g_min_eff = float(y_min_p) if _is_finite_number(y_min_p) else (min(-0.3, min(all_vals_chk) - 0.3) if all_vals_chk else -0.3)
        g_max_eff = float(y_max_p) if _is_finite_number(y_max_p) else (max(1.6, max(all_vals_chk) + 0.3) if all_vals_chk else 1.6)
        if g_max_eff <= g_min_eff:
            errs.append(f"params.y_max ({g_max_eff}) must be > y_min ({g_min_eff})")
        step_v_eff = float(y_step_p) if _is_pos_num(y_step_p) else (0.5 if "y_step" not in params else None)
        if step_v_eff is not None and g_max_eff > g_min_eff:
            if not (g_min_eff + step_v_eff > g_min_eff and g_max_eff - step_v_eff < g_max_eff):
                errs.append(
                    f"params.y_step={step_v_eff!r} is below float precision at y range [{g_min_eff}, {g_max_eff}]"
                )
            elif ((g_max_eff - g_min_eff) / step_v_eff) > 40.0:
                errs.append(
                    f"params.y_step={step_v_eff!r} generates too many ticks (> 40) for y range [{g_min_eff}, {g_max_eff}]"
                )
        dc_p = params.get("delta_callout")
        if dc_p is not None:
            if not isinstance(dc_p, dict):
                errs.append("params.delta_callout must be an object")
            elif "state_index" in dc_p:
                si = dc_p["state_index"]
                n_states_eff = len(states) if isinstance(states, list) else 4
                pw_len_eff = pw_len if pw_len is not None else 4
                max_idx = min(pw_len_eff, n_states_eff) - 1
                if not _is_int(si) or si < 0 or si > max_idx:
                    errs.append(f"params.delta_callout.state_index={si!r} must be integer in [0, {max_idx}]")

    return errs


def assert_generator_valid(gen: str, params: Dict[str, Any]) -> None:
    """Fail-fast guard used by 3D geometry and 2D/2.5D vector backends."""
    errs = generator_param_errors(gen, params)
    if errs:
        raise ValueError(f"GENERATOR_PARAM_INVALID {gen} {errs[0]}")
