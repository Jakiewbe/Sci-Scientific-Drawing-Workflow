"""Deterministic placement of conservative particle bounds on a layer or plane."""
from __future__ import annotations

import math
import random

import numpy as np

from sci_fig.projection import build_object_transform_matrix


SCATTER_GENERATOR = "blender_surface_scatter"
SCATTER_SHAPES = ("sphere", "faceted_qd", "octahedron", "rod")


def _number(value):
    try:
        return type(value) in (float, int) and math.isfinite(value)
    except OverflowError:
        return False


def scatter_errors(obj: dict, prefix: str) -> list[str]:
    params = obj.get("params", {})
    errors = []
    valid_keys = {"shape", "radius", "radius_range", "count", "min_spacing", "color_key", "surface", "z", "width", "depth"}
    if params.keys() - valid_keys:
        errors.append(f"{prefix} unexpected scatter parameters {sorted(params.keys() - valid_keys)}")
    if params.get("shape") not in SCATTER_SHAPES:
        errors.append(f"{prefix} shape requires one of {SCATTER_SHAPES}")
    color_key = params.get("color_key")
    if not isinstance(color_key, str) or not color_key.strip():
        errors.append(f"{prefix} scatter requires a color_key")
    if not obj.get("material_preset"):
        errors.append(f"{prefix} scatter requires material_preset")
    if obj.get("modifiers"):
        errors.append(f"{prefix} scatter inherits sectioning from its target")
    radius = params.get("radius")
    if "radius_range" in params:
        limits = params["radius_range"]
        if ("radius" in params or not isinstance(limits, list) or len(limits) != 2
                or not all(map(_number, limits)) or not 0 < limits[0] < limits[1]):
            errors.append(f"{prefix} radius_range requires [min, max] with 0 < min < max and excludes radius")
            radius = None
        else:
            radius = limits[1]
    elif not _number(radius) or radius <= 0:
        errors.append(f"{prefix} radius must be finite and positive")
        radius = None
    if radius is not None:
        spacing = params.get("min_spacing", 2 * radius)
        if not _number(spacing) or spacing < 2 * radius:
            errors.append(f"{prefix} min_spacing must be at least twice the largest radius")
    count = params.get("count")
    if type(count) is not int or not 1 <= count <= 512:
        errors.append(f"{prefix} count must be an integer in [1, 512]")
    if "surface" in params:
        surface = params["surface"]
        if (
            not isinstance(surface, dict) or set(surface) != {"stack_id", "layer_id", "side"}
            or any(not isinstance(surface[key], str) or not surface[key].strip() for key in ("stack_id", "layer_id"))
            or surface["side"] not in ("top", "bottom")
        ):
            errors.append(f"{prefix} surface requires stack_id, layer_id and side top/bottom")
        if params.keys() & {"z", "width", "depth"}:
            errors.append(f"{prefix} specify a stack surface or an explicit z plane")
        if obj.get("transform"):
            errors.append(f"{prefix} a surface attachment inherits its stack transform")
    else:
        for key in ("z", "width", "depth"):
            value = params.get(key)
            if not _number(value) or (key != "z" and value <= 0):
                errors.append(f"{prefix} a z plane requires finite z and positive width/depth")
    return errors


def scatter_target_errors(scatter: dict, stacks: dict[str, dict]) -> list[str]:
    params = scatter["params"]
    prefix = f"NATIVE_INVALID {scatter['object_id']}"
    surface = params.get("surface")
    if surface is not None:
        stack = stacks.get(surface["stack_id"])
        if stack is None:
            return [f"{prefix} surface target must be a same-group blender_layered_stack"]
        if surface["layer_id"] not in {layer["id"] for layer in stack["params"]["layers"]}:
            return [f"{prefix} surface target has no layer {surface['layer_id']!r}"]
    elif len(stacks) > 1 or (stacks and scatter.get("transform")):
        return [f"{prefix} attach explicitly when the z plane cannot inherit a unique stack transform"]
    return []


def _cut_clearance(cut, x, y, width, depth):
    """Signed clearance outside the removed half-plane or rectangular corner."""
    x_cut = width * (.5 - cut["x_frac"])
    y_cut = depth * (cut["y_frac"] - .5)
    if cut["mode"] == "step":
        return y - y_cut
    if cut["mode"] == "plane":
        slope = depth * cut["y_frac"] / (width * cut["x_frac"])
        return (y + depth / 2 - slope * (x - x_cut)) / math.hypot(1, slope)
    if x >= x_cut and y <= y_cut:
        return -min(x - x_cut, y_cut - y)
    return math.hypot(max(0., x_cut - x), max(0., y - y_cut))


def _cuts(layer, *, obstacles=False):
    for mod in layer["modifiers"]:
        if mod["type"] != "cutaway":
            continue
        if obstacles and mod["mode"] == "l_cut" and layer.get("microstructure") == "particle_bed":
            yield {**mod, "x_frac": mod["x_frac"] / 2, "y_frac": mod["y_frac"] / 2}
        else:
            yield mod


def build_scatter_item(scatter, stacks, material, existing):
    """Compile radius-bounded instances. Distances are in the support frame."""
    errors = scatter_target_errors(scatter, stacks)
    if errors:
        raise ValueError("; ".join(errors))
    params = scatter["params"]
    surface = params.get("surface")
    stack_id = surface["stack_id"] if surface else next(iter(stacks), None)
    stack = stacks.get(stack_id)
    transform = stack["transform"] if stack else scatter.get("transform", {})
    layer_intervals = []
    if stack:
        sp = stack["params"]
        bottom = 0.
        for layer in sp["layers"]:
            top = bottom + layer["thickness"]
            layer_intervals.append((bottom, top, layer))
            bottom = top
    if surface:
        bottom, top, support = next((a, b, layer) for a, b, layer in layer_intervals if layer["id"] == surface["layer_id"])
        side = 1 if surface["side"] == "top" else -1
        z = top if side == 1 else bottom
        width, depth = sp["width"], sp["depth"]
    else:
        side, z = 1, params["z"]
        width, depth = params["width"], params["depth"]
        support = min(layer_intervals, key=lambda interval: max(interval[0] - z, z - interval[1], 0))[2] if stack else None
    limits = params.get("radius_range")
    radius = limits[1] if limits else params["radius"]
    gap = max(1e-7, radius * 1e-5)
    center_z = z + side * (radius + gap)
    bevel = max((mod["width"] for mod in support["modifiers"] if mod["type"] == "bevel"), default=0.) if support else 0.
    margin = radius + gap + bevel
    if stack:
        usable_w, usable_d = min(width, sp["width"]), min(depth, sp["depth"])
    else:
        usable_w, usable_d = width, depth
    if min(usable_w, usable_d) <= 2 * margin:
        raise ValueError(f"NATIVE_SCATTER_PACKING {scatter['object_id']} radius exceeds the usable surface")
    obstacles = [
        layer for low, high, layer in layer_intervals
        if high > center_z - radius and low < center_z + radius
    ]
    target_cuts = list(_cuts(support)) if support else []
    obstacle_cuts = [list(_cuts(layer, obstacles=True)) for layer in obstacles]
    rng = random.Random(scatter["seed"])
    count = params["count"]
    if limits:
        # One seeded draw per equal-width bin gives predictable size coverage.
        lo, hi = limits
        radii = [lo + (hi - lo) * (i + rng.random()) / count for i in reversed(range(count))]
    else:
        radii = [radius] * count
    spacing = max(params.get("min_spacing", 2 * radius), 2 * (radius + gap))
    instances = []
    frame = build_object_transform_matrix(transform)
    world_scale = max(transform.get("scale", [1., 1., 1.]))
    neighbors, world_neighbors = [], []
    for item in existing:
        other_frame = build_object_transform_matrix(item["transform"])
        other_params = item["params"]
        other_radii = other_params.get("radii", [other_params["radius"]] * len(other_params["instances"]))
        particles = zip(other_params["instances"], other_radii)
        if np.array_equal(frame, other_frame):
            neighbors.extend((tuple(pos), r, other_params["min_spacing"]) for (pos, _), r in particles)
        else:
            other_scale = max(item["transform"].get("scale", [1., 1., 1.]))
            world_neighbors.extend(((other_frame @ (*pos, 1.))[:3], r * other_scale) for (pos, _), r in particles)
    other_stacks = []
    for oid, other in stacks.items():
        if oid == stack_id:
            continue
        to_local = np.linalg.solve(build_object_transform_matrix(other["transform"]), frame)
        bound = radius * np.linalg.norm(to_local[:3, :3], ord=2)
        other_params = other["params"]
        half_w, half_d = other_params["width"] / 2, other_params["depth"] / 2
        height = math.fsum(layer["thickness"] for layer in other_params["layers"])
        other_stacks.append((to_local, bound, half_w, half_d, height))
    budget = max(2000, 300 * params["count"])
    for _ in range(budget):
        x = rng.uniform(-usable_w / 2 + margin, usable_w / 2 - margin)
        y = rng.uniform(-usable_d / 2 + margin, usable_d / 2 - margin)
        if stack:
            if any(_cut_clearance(cut, x, y, sp["width"], sp["depth"]) < margin for cut in target_cuts):
                continue
            if any(
                not any(_cut_clearance(cut, x, y, sp["width"], sp["depth"]) <= -(radius + gap) for cut in cuts)
                for cuts in obstacle_cuts
            ):
                continue
        particle_radius = radii[len(instances)]
        pos = (x, y, z + side * (particle_radius + gap))
        if any(math.dist(pos, point) < max(spacing, other_spacing, particle_radius + other_radius + gap)
               for point, other_radius, other_spacing in neighbors):
            continue
        if world_neighbors:
            point = (frame @ (*pos, 1.))[:3]
            if any(math.dist(point, other) < world_scale * particle_radius + other_radius + gap
                   for other, other_radius in world_neighbors):
                continue
        blocked = False
        for to_local, bound, half_w, half_d, height in other_stacks:
            lx, ly, lz = (to_local @ (*pos, 1.))[:3]
            blocked |= (abs(lx) < half_w + bound and abs(ly) < half_d + bound
                        and -bound < lz < height + bound)
        if blocked:
            continue
        instances.append((list(pos), rng.uniform(0, math.tau)))
        neighbors.append((pos, particle_radius, spacing))
        if len(instances) == params["count"]:
            break
    else:
        raise ValueError(
            f"NATIVE_SCATTER_PACKING {scatter['object_id']} placed {len(instances)} of {params['count']} "
            "instances inside the exposed footprint with the declared radius and spacing"
        )
    return {
        "object_id": scatter["object_id"],
        "generator": SCATTER_GENERATOR, "seed": scatter["seed"], "transform": transform,
        "params": {"shape": params["shape"], "radius": radius, "instances": instances,
                   **({"radii": radii} if limits else {}),
                   "min_spacing": spacing, "surface_z": z, "side": side, "material": material},
    }
