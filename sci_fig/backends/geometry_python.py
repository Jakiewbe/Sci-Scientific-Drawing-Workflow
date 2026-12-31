"""Multi-member Python Mesh & ASE CIF geometry backend with full T_object transform support.

Builds single-object or multi-member scene_groups into one unified watertight Y-up glTF (.glb),
reporting `has_transparent_materials` for safe render-backend routing.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from sci_fig._optional_deps import require_optional
from sci_fig.backends.crystal_layout import compute_crystal_cif_layout
from sci_fig.backends.material_library import resolve_material_spec
from sci_fig.backends.generator_constraints import assert_generator_valid
from sci_fig.backends.molecule_adapter import ELEMENT_COLORS, resolve_molecule_graph
from sci_fig.projection import build_object_transform_matrix


def _trimesh() -> Any:
    return require_optional("trimesh", extra="mesh", feature="3D Python mesh generation")


def _marching_cubes() -> Any:
    return require_optional("skimage.measure", extra="mesh", feature="3D isosurface mesh generation").marching_cubes


def _ndimage() -> Any:
    return require_optional("scipy.ndimage", extra="mesh", feature="3D SDF mesh filtering")


def _hex_to_rgba(hex_color: str, alpha: float = 1.0) -> List[float]:
    h = hex_color.lstrip("#")
    return [int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0, float(alpha)]


def _make_pbr_mesh(
    mesh: Any,
    mat_name: str,
    hex_color: str,
    metallic: float = 0.08,
    roughness: float = 0.42,
    alpha: float = 1.0,
) -> Any:
    trimesh = _trimesh()
    m = mesh.copy()
    mat = trimesh.visual.material.PBRMaterial(
        name=mat_name,
        baseColorFactor=_hex_to_rgba(hex_color, alpha),
        metallicFactor=float(metallic),
        roughnessFactor=float(roughness),
        alphaMode="BLEND" if alpha < 0.999 else "OPAQUE",
        doubleSided=True,
    )
    m.visual = trimesh.visual.TextureVisuals(material=mat)
    return m


def _lathe(profile_rz: List[Tuple[float, float]], sections: int = 64) -> Any:
    trimesh = _trimesh()
    pts = np.asarray(profile_rz, dtype=np.float64)
    n_p = len(pts)
    angles = np.linspace(0.0, 2.0 * math.pi, sections, endpoint=False)
    verts = [[r * math.cos(a), r * math.sin(a), z] for a in angles for r, z in pts]
    faces = []
    for i in range(sections):
        ni = (i + 1) % sections
        for j in range(n_p):
            nj = (j + 1) % n_p
            v00, v10, v11, v01 = i * n_p + j, ni * n_p + j, ni * n_p + nj, i * n_p + nj
            faces.extend([[v00, v10, v11], [v00, v11, v01]])
    mesh = trimesh.Trimesh(vertices=np.asarray(verts), faces=np.asarray(faces), process=True)
    trimesh.repair.fix_normals(mesh)
    return mesh


def _shell_cutaway(r_in: float, r_out: float, cut_octant: bool = True, res: int = 80, ext: float = 1.05) -> Any:
    trimesh = _trimesh()
    marching_cubes = _marching_cubes()
    lin = np.linspace(-ext, ext, res)
    X, Y, Z = np.meshgrid(lin, lin, lin, indexing="ij")
    R = np.sqrt(X * X + Y * Y + Z * Z)
    sdf = np.maximum(R - r_out, r_in - R) if r_in > 1e-4 else (R - r_out)
    if cut_octant:
        sdf = np.maximum(sdf, np.minimum(np.minimum(X, -Y), Z))
    verts, faces, _, _ = marching_cubes(sdf, level=0.0)
    verts = verts * ((2.0 * ext) / (res - 1)) - ext
    mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
    trimesh.repair.fix_normals(mesh)
    return mesh


def _build_node_parts(
    node: Dict[str, Any],
    colors: Dict[str, str],
    evidence_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    base_dir: Optional[Path] = None,
    *,
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
) -> List[Tuple[str, Any, bool]]:
    """Build local-space (name, mesh, is_transparent) parts for one geometry_node."""
    trimesh = _trimesh()
    gen = node["generator"]
    p = node.get("params", {})
    seed = int(node.get("seed", 42))

    if gen == "external_mesh":
        from sci_fig.backends.open_assets import read_asset
        meshes, lo, hi = read_asset("mesh", p, base_dir)[2]
        result = []
        for i, mesh in enumerate(meshes):
            if p.get("auto_center", True):
                mesh.apply_translation(-(lo + hi) / 2)
            if p.get("normalize_scale", True):
                mesh.apply_scale(2 / max(hi - lo))
            name = f"mesh_{i}"
            if not p.get("preserve_materials", True) or "material_override" in p:
                mesh = _make_pbr_mesh(mesh, name, p.get("material_override", "#9BAFC2"))
            mat = getattr(mesh.visual, "material", None)
            result.append((name, mesh, getattr(mat, "alphaMode", None) == "BLEND"))
        return result

    if isinstance(gen, str) and gen.startswith("ext:"):
        from sci_fig.backends.extension_runner import run_extension_script

        ext_id = gen[4:]
        if not ext_map or ext_id not in ext_map:
            raise ValueError(f"EXT_UNKNOWN generator '{gen}' not found in extensions[]")
        ext_res = run_extension_script(
            ext_map[ext_id],
            p,
            seed,
            colors,
            base_dir or Path("."),
            allow_extensions=allow_extensions,
            trust_mode=trust_mode,
            approval_registry_path=approval_registry_path,
        )
        out_parts: List[Tuple[str, trimesh.Trimesh, bool]] = []
        for pt in ext_res["parts"]:
            ck = pt.get("color_key")
            raw_m = pt["mesh"]
            if ck is None and hasattr(raw_m.visual, "material") and raw_m.visual.material is not None:
                # Preserve native PBR material produced by .sculta extensions
                out_parts.append((pt["name"], raw_m.copy(), bool(pt["is_transparent"])))
            else:
                col = colors.get(ck, "#475569") if isinstance(ck, str) else "#475569"
                pm = _make_pbr_mesh(
                    raw_m,
                    pt["name"],
                    col,
                    pt["metallic"],
                    pt["roughness"],
                    pt["alpha"],
                )
                out_parts.append((pt["name"], pm, bool(pt["is_transparent"])))
        return out_parts

    if node.get("preferred_geometry_backend") == "sculta":
        from sci_fig.backends.geometry_sculta import build_sculta_node_parts

        return build_sculta_node_parts(node, colors)

    assert_generator_valid(gen, p)

    if gen == "tube_furnace":
        from sci_fig.backends.material_meshes import tube_furnace
        return tube_furnace(p,seed,colors,_make_pbr_mesh)
    if gen in ("core_shell_cutaway","hierarchical_porous") and "mesh_grid" in p:
        from sci_fig.backends.material_meshes import particle_parts
        return particle_parts(p,seed,colors,gen=="core_shell_cutaway",_make_pbr_mesh)

    if gen == "beaker_liquid":
        r_out = float(p.get("radius", 0.72))
        h = float(p.get("height", 1.65))
        wall = float(p.get("wall_thickness", 0.06))
        r_in = r_out - wall
        fill = float(p.get("liquid_fill", 0.62))
        has_liquid = fill > 1e-6
        usable_h = max(1e-4, h - wall)
        # Keep the liquid base strictly above the inner floor and below the rim for every valid
        # height, so positive fills (including h = wall + 0.15) never coincide with the bottom
        # ring (which would weld the lathe into a non-watertight mesh).
        bottom_gap = min(0.006, usable_h * 0.05)
        top_margin = min(0.15, usable_h * 0.25)
        liq_base_z = wall + bottom_gap
        liq_span = max(1e-4, usable_h - bottom_gap - top_margin)
        if has_liquid:
            liq_h = liq_base_z + max(fill * liq_span, min(0.004 * usable_h, liq_span * 0.5))
        else:
            liq_h = liq_base_z
        liq_color = colors.get(p.get("liquid_color_key", "precursor_liquid"), "#4C9BE8")
        # All insets/fins scale with the beaker size: thin or small validated beakers stay
        # watertight and no part (rim, ticks, stir bar, liquid, clusters) escapes the glass.
        r_inner = float(r_in)
        eps_g = min(0.004, max(1e-4, r_inner * 0.15))
        base_fillet = min(0.04, r_out * 0.15)
        rim = min(0.055, r_out * 0.18)
        rim_drop = min(0.03, h * 0.05)
        lip_z = h + min(0.03, h * 0.05)
        lip_in = min(0.015, h * 0.03)
        inner_bottom_z = wall + min(0.03, max(0.004, (h - wall) * 0.15))
        # A profile that terminates on the axis forms two flat caps. The
        # legacy ring mesh leaves an axial air channel visible in refraction.
        def vessel(profile, segments):
            if "vortex" not in p:
                return _lathe(profile, segments)
            profile[0] = (0.,profile[0][1])
            profile[-1] = (0.,profile[-1][1])
            return trimesh.creation.revolve(profile, sections=segments)

        glass = vessel([
            (eps_g, 0.0),
            (max(eps_g, r_out - base_fillet), 0.0),
            (r_out, min(0.05, h * 0.1)),
            (r_out, max(h - 0.04, inner_bottom_z + 0.004)),
            (r_out + rim, h),
            (r_out + rim * 0.82, lip_z),
            (r_inner + min(0.01, r_inner * 0.1), h + lip_in),
            (r_inner, max(h - rim_drop, inner_bottom_z + 0.002)),
            (r_inner, inner_bottom_z),
            (max(eps_g, r_inner - min(0.03, r_inner * 0.2)), wall),
            (eps_g, wall),
        ], 72)
        r_liq = max(1e-4, r_inner * (.984 if "vortex" in p else .92))
        eps_l = min(0.004, max(1e-4, r_liq * 0.15))
        ticks = []
        tick_box = max(0.002, min(0.022, r_out * 0.06))
        tick_r = r_out + tick_box * 0.4
        for k in range(0 if "vortex" in p else 4):
            zk = wall + (h - wall) * (0.24 + 0.15 * k)
            arc = 22.0 if k % 2 == 0 else 13.0
            for s_idx in range(8):
                ang = math.radians(-45.0 - arc / 2.0 + arc * (s_idx / 7.0))
                d = trimesh.creation.box(extents=[tick_box, tick_box, tick_box * 0.72])
                d.apply_translation([tick_r * math.cos(ang), tick_r * math.sin(ang), zk])
                ticks.append(d)
        clusters = []
        z_lo = wall + min(0.22, (h - wall) * 0.30)
        z_hi = liq_h - min(0.14, (h - wall) * 0.20) - (liq_h-liq_base_z)*p.get("vortex",0)
        if has_liquid and r_liq >= 0.012 and z_hi > z_lo + 1e-9:
            rng = np.random.default_rng(seed)
            c_rad_hi = max(0.004, min(0.052, r_liq * 0.28))
            for _ in range(p.get("particles",9)):
                rr = rng.uniform(max(1e-4, r_liq * 0.15), max(r_liq * 0.16, r_liq * (0.91 if "particles" in p else 0.65)))
                aa = rng.uniform(0, 2 * math.pi)
                zz = rng.uniform(z_lo, z_hi)
                c = trimesh.creation.icosphere(subdivisions=2, radius=rng.uniform(max(1e-4, c_rad_hi * 0.55), c_rad_hi))
                rad_pos = max(0.0, min(rr, r_liq - c_rad_hi - 1e-4))
                c.apply_translation([rad_pos * math.cos(aa), rad_pos * math.sin(aa), zz])
                clusters.append(c)
        stir_r = min(0.06, max(0.004, r_inner * 0.22))
        stir_len = min(0.44, max(0.03, 1.4 * r_inner))
        stir = trimesh.creation.capsule(height=max(0.02, stir_len), radius=max(0.002, min(stir_r, stir_len * 0.45)), count=[16, 16])
        stir.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2.0, [0, 1, 0]))
        max_bar_x = 2.0 * r_inner * 0.70
        bar_span = max(float(stir.extents[0]), float(stir.extents[1]), 1e-9)
        if bar_span > max_bar_x:
            stir.apply_scale(max_bar_x / bar_span)
        if "vortex" in p:
            stir.apply_scale(1.35)
            stir.apply_translation([0,-.28*r_inner,0])
        stir_zmin = float(stir.bounds[0][2])
        gap_z = min(0.015, max(0.002, (h - wall) * 0.08))
        stir.apply_translation([0.0, 0.0, wall + gap_z - stir_zmin])
        parts: List[Tuple[str, trimesh.Trimesh, bool]] = [
            ("beaker_glass", _make_pbr_mesh(glass, "beaker_glass", "#E6F4FF", 0.0, 0.03, 0.24), True),
        ]
        if has_liquid:
            dome = min(0.065, max(0.002, 0.08 * (h - wall)), max(0.002, 0.5 * max(h - liq_h, 0.0)))
            meniscus = [(eps_l + (k / 11.0) * (r_liq - eps_l), liq_h + dome * ((k / 11.0) ** 4)) for k in range(12)]
            if "vortex" in p:
                meniscus = [(r,z-p["vortex"]*(liq_h-liq_base_z)*math.exp(-9*(r/r_liq)**2))
                            for r,z in meniscus]
            liq = vessel([(eps_l, liq_base_z), (r_liq, liq_base_z)] + list(reversed(meniscus)), 64)
            parts.append(("precursor_liquid", _make_pbr_mesh(liq, "precursor_liquid", liq_color, 0.0, 0.06, 0.72), True))
        if p.get("graduations",True):
            if "vortex" in p:
                ticks = []
                for i in range(11):
                    a = math.radians(-96)
                    length = .24 if i%5==0 else .135 if i%2==0 else .088
                    tick = trimesh.creation.box([r_out*length,.006,.012])
                    tick.apply_transform(trimesh.transformations.rotation_matrix(a+math.pi/2,[0,0,1]))
                    tick.apply_translation([(r_out+.005)*math.cos(a),(r_out+.005)*math.sin(a), h*(.22+.056*i)])
                    ticks.append(tick)
            parts.append(("beaker_graduations", _make_pbr_mesh(trimesh.util.concatenate(ticks), "beaker_graduations", "#FFFFFF", 0.0, 0.35, 1.0), False))
        if clusters:
            parts.append(("precursor_clusters", _make_pbr_mesh(trimesh.util.concatenate(clusters), "precursor_clusters", "#1D4E89", 0.1, 0.25, 0.9), True))
        if p.get("stirrer",True):
            parts.append(("stir_bar", _make_pbr_mesh(stir, "stir_bar", "#F8FAFC", 0.0, 0.20, 1.0), False))
        if p.get("dropper"):
            barrel = trimesh.creation.cylinder(radius=.052,height=.38,sections=36).apply_translation([0,0,h+.54])
            tip = trimesh.creation.cone(radius=.052,height=.16,sections=36)
            tip.apply_transform(trimesh.transformations.rotation_matrix(math.pi,[1,0,0]))
            tip.apply_translation([0,0,h+.35])
            drop = trimesh.creation.icosphere(subdivisions=3,radius=.047)
            drop.vertices[:,2] *= 1.45
            drop.apply_translation([0,0,h+.08])
            parts += [("dropper",_make_pbr_mesh(trimesh.util.concatenate([barrel,tip]),"dropper","#537088",.25,.25),False),
                      ("drop",_make_pbr_mesh(drop,"drop",liq_color),False)]
        return parts

    if gen == "core_shell_cutaway":
        rc = float(p.get("core_radius", 0.52))
        ts = float(p.get("shell_thickness", 0.24))
        to = float(p.get("outer_coating", 0.12))
        cut = bool(p.get("cut_octant", True))
        rm, ro = rc + ts, rc + ts + to
        ext = ro + 0.14
        c_core = colors.get(p.get("core_color_key", "core_material"), "#C95B3C")
        c_shell = colors.get(p.get("shell_color_key", "carbon_shell"), "#3D5A80")
        parts: List[Tuple[str, trimesh.Trimesh, bool]] = [
            ("core_fe3o4", _make_pbr_mesh(trimesh.creation.icosphere(subdivisions=4, radius=rc), "core_fe3o4", c_core, 0.35, 0.28, 1.0), False),
        ]
        # Keep the marching-cubes band strictly positive even for thin shells (validator enforces
        # a meshable minimum; the min() keeps direct calls from ever building r_in >= r_out).
        if ts > 1e-4:
            shell_in = rc + min(0.008, 0.25 * ts)
            parts.append(("shell_carbon", _make_pbr_mesh(_shell_cutaway(shell_in, rm, cut, 80, ext), "shell_carbon", c_shell, 0.15, 0.42, 1.0), False))
        if to > 1e-4:
            coat_in = rm + min(0.008, 0.25 * to)
            parts.append(("outer_coating", _make_pbr_mesh(_shell_cutaway(coat_in, ro, cut, 80, ext), "outer_coating", "#A7D3F5", 0.0, 0.08, 0.42), True))
        return parts

    if gen == "separation_membrane":
        # Smooth cylindrical honeycomb-pore nanofiltration membrane via 3D SDF
        # (replaces harsh grid-bar waffle look with realistic rounded nanopores).
        _ndi = _ndimage()
        _mc = _marching_cubes()

        w, d = float(p.get("width", 2.50)), float(p.get("depth", 1.65))
        mem_layers = p.get("layers") or [{"thickness": 0.14}, {"thickness": 0.17}]
        if len(mem_layers) >= 2:
            support_layers = mem_layers[:-1]
            active_layer = mem_layers[-1]
        else:
            support_layers = mem_layers
            active_layer = {}
        support_thicknesses = [float(lyr.get("thickness", 0.14)) for lyr in support_layers]
        th_sup = sum(support_thicknesses)
        th_act = float(active_layer.get("thickness", 0.17))
        use_layer_colors = bool(p.get("use_layer_colors"))
        col_act = active_layer.get("color", "#67A9B8")
        nx, ny = int(p.get("pore_cols", 6)), int(p.get("pore_rows", 4))
        pr = float(p.get("pore_radius", 0.095))

        # Generate hexagonal-staggered cylindrical pore centers inside the membrane
        pore_centers = []
        dx = (w - 0.42) / max(1, nx - 1)
        dy = (d - 0.36) / max(1, ny - 1)
        for iy in range(ny):
            y0 = -0.5 * (d - 0.36) + iy * dy
            row_off = 0.25 * dx if (iy % 2 == 1) else -0.25 * dx
            for ix in range(nx):
                x0 = -0.5 * (w - 0.42) + ix * dx + row_off
                if abs(x0) <= w * 0.44 and abs(y0) <= d * 0.42:
                    pore_centers.append((x0, y0))

        # Build smooth beveled active membrane slab with cylindrical through-pores via SDF
        pad = 0.08
        gx = np.linspace(-w * 0.5 - pad, w * 0.5 + pad, 104, dtype=np.float32)
        gy = np.linspace(-d * 0.5 - pad, d * 0.5 + pad, 72, dtype=np.float32)
        gz = np.linspace(th_sup - pad, th_sup + th_act + pad, 34, dtype=np.float32)
        X, Y, Z = np.meshgrid(gx, gy, gz, indexing="ij")
        # Rounded box SDF for active polymer layer
        bx, by, bz = w * 0.5 - 0.03, d * 0.5 - 0.03, th_act * 0.5 - 0.02
        zc = th_sup + th_act * 0.5
        qx = np.maximum(np.abs(X) - bx, 0.0)
        qy = np.maximum(np.abs(Y) - by, 0.0)
        qz = np.maximum(np.abs(Z - zc) - bz, 0.0)
        sdf = np.sqrt(qx * qx + qy * qy + qz * qz) - 0.03
        # Subtract smooth cylindrical pores with gently flared mouth rims
        for px0, py0 in pore_centers:
            r2d = np.sqrt((X - px0) ** 2 + (Y - py0) ** 2)
            mouth_flare = 0.018 * np.exp(-((Z - (th_sup + th_act)) / 0.045) ** 2)
            cyl = -(r2d - (pr + mouth_flare))
            sdf = np.maximum(sdf, cyl)
        sdf = _ndi.gaussian_filter(sdf, sigma=0.55)
        sdf[0, :, :] = sdf[-1, :, :] = 0.1
        sdf[:, 0, :] = sdf[:, -1, :] = 0.1
        sdf[:, :, 0] = sdf[:, :, -1] = 0.1
        verts, faces, _, _ = _mc(sdf, level=0.0, allow_degenerate=True)
        sx = (gx[-1] - gx[0]) / (len(gx) - 1)
        sy = (gy[-1] - gy[0]) / (len(gy) - 1)
        sz = (gz[-1] - gz[0]) / (len(gz) - 1)
        v_world = np.column_stack([gx[0] + verts[:, 0] * sx, gy[0] + verts[:, 1] * sy, gz[0] + verts[:, 2] * sz])
        active_mesh = trimesh.Trimesh(v_world, faces, process=True)
        if active_mesh.volume < 0:
            active_mesh.invert()
        if not active_mesh.is_watertight:
            trimesh.repair.fill_holes(active_mesh)
        trimesh.repair.fix_normals(active_mesh)

        # Translucent bright porous support substrate underneath (lets pore bottoms read light, not pitch black)
        parts = []
        z_cur = 0.0
        for idx_l, (lyr, th_l) in enumerate(zip(support_layers, support_thicknesses)):
            col_l = lyr.get("color", "#D4DFE6") if use_layer_colors else "#D4DFE6"
            slab = trimesh.creation.box([w - 0.04, d - 0.04, th_l]).apply_translation([0.0, 0.0, z_cur + th_l * 0.5])
            parts.append((f"membrane_layer_{idx_l}", _make_pbr_mesh(slab, f"membrane_layer_{idx_l}", col_l, 0.04, 0.45, 0.72), True))
            z_cur += th_l
        act_name = f"membrane_layer_{len(support_layers)}"
        parts.append((act_name, _make_pbr_mesh(active_mesh, act_name, col_act, 0.05, 0.36, 1.0), False))

        z_top = th_sup + th_act
        rng = np.random.default_rng(seed)
        # Place larger rejected solute spheres seated right over pores & hovering slightly above;
        # pin the first solute deterministically for exact callout targeting.
        contaminants = []
        pinned_solute = np.array([-0.68, -0.36, z_top + 0.14])
        solute_coords = [pinned_solute]
        for idx_p in rng.permutation(len(pore_centers))[: max(1, int(p.get("contaminants", 9)) - 1)]:
            px0, py0 = pore_centers[int(idx_p)]
            cand = np.array([px0 + rng.uniform(-0.04, 0.04), py0 + rng.uniform(-0.04, 0.04), z_top + rng.uniform(0.11, 0.34)])
            if all(np.linalg.norm(cand - prev) > 0.28 for prev in solute_coords):
                solute_coords.append(cand)
        for q in solute_coords:
            contaminants.append(trimesh.creation.icosphere(subdivisions=3, radius=0.125).apply_translation(q))
        if contaminants:
            parts.append(("retained_contaminants", _make_pbr_mesh(trimesh.util.concatenate(contaminants), "retained_contaminants", "#C96A4B", 0.05, 0.34, 1.0), False))

        # Place bright permeated water droplets emerging directly beneath the pores;
        # pin the first droplet deterministically well below the support slab for exact callout targeting.
        waters = []
        pinned_water = np.array([-0.55, -0.35, -0.34])
        water_coords = [pinned_water]
        n_water = max(6, int(p.get("water_count", 22)))
        for idx_w in range(n_water - 1):
            px0, py0 = pore_centers[idx_w % len(pore_centers)]
            cand = np.array([px0 + rng.uniform(-0.05, 0.05), py0 + rng.uniform(-0.05, 0.05), rng.uniform(-0.40, -0.10)])
            water_coords.append(cand)
        for q in water_coords:
            waters.append(trimesh.creation.icosphere(subdivisions=2, radius=0.056).apply_translation(q))
        if waters:
            water_color = colors.get(p.get("liquid_color_key"), "#2BA6D8")
            parts.append(("permeated_water", _make_pbr_mesh(trimesh.util.concatenate(waters), "permeated_water", water_color, 0.02, 0.14, 0.90), True))
        return parts

    if gen == "porous_sphere":
        marching_cubes = _marching_cubes()
        radius = float(p.get("radius", 0.85))
        pore_count = max(1, int(p.get("pore_count", 28)))
        pore_radius = float(p.get("pore_radius", 0.19))
        col = colors.get(p.get("matrix_color_key", "porous_matrix"), "#2A6F7F")
        res = 84
        ext = radius + 0.14
        lin = np.linspace(-ext, ext, res)
        X, Y, Z = np.meshgrid(lin, lin, lin, indexing="ij")
        R = np.sqrt(X * X + Y * Y + Z * Z)
        base_sdf = np.maximum(R - radius, -(R - radius * 0.38))
        golden = math.pi * (3.0 - math.sqrt(5.0))
        mesh = None
        # Progressively attenuate the carved pores until the SDF keeps a valid zero level set:
        # this always produces a porous mesh (never a silent solid sphere) and never fails on a
        # validated parameter set.
        for carve_scale in (1.0, 0.85, 0.7, 0.55, 0.4, 0.3, 0.2, 0.1, 0.04):
            rng = np.random.default_rng(seed)
            sdf = base_sdf.copy()
            for i in range(pore_count):
                yf = 1.0 - (i / float(max(1, pore_count - 1))) * 2.0
                rf = math.sqrt(max(0.0, 1.0 - yf * yf))
                th = golden * i + rng.uniform(-0.18, 0.18)
                v = np.array([math.cos(th) * rf, yf, math.sin(th) * rf]) + rng.normal(scale=0.08, size=3)
                v /= np.linalg.norm(v) + 1e-12
                cpt = v * (radius * rng.uniform(0.78, 0.94))
                pr = pore_radius * rng.uniform(0.78, 1.15) * carve_scale
                sdf = np.maximum(sdf, -(np.sqrt((X - cpt[0]) ** 2 + (Y - cpt[1]) ** 2 + (Z - cpt[2]) ** 2) - pr))
                cl2 = float(np.dot(cpt, cpt)) + 1e-12
                t = np.clip((X * cpt[0] + Y * cpt[1] + Z * cpt[2]) / cl2, 0.25, 1.0)
                sdf = np.maximum(sdf, -(np.sqrt((X - t * cpt[0]) ** 2 + (Y - t * cpt[1]) ** 2 + (Z - t * cpt[2]) ** 2) - pr * 0.52))
            if float(np.min(sdf)) < 0.0 < float(np.max(sdf)):
                verts, faces, _, _ = marching_cubes(sdf, level=0.0)
                if len(faces) > 0:
                    mesh = trimesh.Trimesh(vertices=verts * ((2.0 * ext) / (res - 1)) - ext, faces=faces, process=True)
                    trimesh.repair.fix_normals(mesh)
                    break
        if mesh is None:
            raise ValueError(
                f"POROUS_MESH_FAILED porous_sphere radius={radius!r} pore_radius={pore_radius!r} pore_count={pore_count!r}"
            )
        return [("porous_sphere", _make_pbr_mesh(mesh, "porous_sphere", col, 0.18, 0.45, 1.0), False)]
    if gen == "substrate_slab":
        size = p.get("size", [2.2, 1.5, 0.28])
        col = colors.get(p.get("color_key", "substrate"), "#5C677D")
        sub = trimesh.creation.box(extents=size)
        sub.apply_translation([0.0, 0.0, float(size[2]) * 0.5])
        return [("electrode_substrate", _make_pbr_mesh(sub, "electrode_substrate", col, 0.65, 0.35, 1.0), False)]

    if gen == "sei_ring":
        r_min = float(p.get("r_min", 0.28))
        r_max = float(p.get("r_max", 0.52))
        h = float(p.get("height", 0.06))
        col = colors.get(p.get("color_key", "sei_layer"), "#67B99A")
        ring = trimesh.creation.annulus(r_min=r_min, r_max=r_max, height=h, sections=48)
        ring.apply_translation([0.0, 0.0, h * 0.5])
        return [("sei_reaction_front", _make_pbr_mesh(ring, "sei_reaction_front", col, 0.05, 0.42, 1.0), False)]

    if gen == "electrolyte_slab":
        size = p.get("size", [2.12, 1.44, 0.72])
        col = colors.get(p.get("color_key", "electrolyte"), "#A8D5E5")
        gx, gy = 26, 20
        ux = np.linspace(-size[0] * 0.5, size[0] * 0.5, gx)
        vy = np.linspace(-size[1] * 0.5, size[1] * 0.5, gy)
        UX, VY = np.meshgrid(ux, vy, indexing="ij")
        z_top = float(size[2]) + 0.035 * np.sin(3.4 * UX) * np.cos(3.0 * VY) + 0.02 * np.cos(5.2 * (UX - VY))
        top_v = np.stack([UX, VY, z_top], axis=-1).reshape(-1, 3)
        bot_v = np.stack([UX, VY, np.zeros_like(UX)], axis=-1).reshape(-1, 3)
        ne = gx * gy
        efaces = []
        for i in range(gx - 1):
            for j in range(gy - 1):
                a, b, c, d = i * gy + j, (i + 1) * gy + j, (i + 1) * gy + j + 1, i * gy + j + 1
                efaces.extend([[a, b, c], [a, c, d], [ne + a, ne + c, ne + b], [ne + a, ne + d, ne + c]])
        for i in range(gx - 1):
            for j, rev in [(0, False), (gy - 1, True)]:
                a, b = i * gy + j, (i + 1) * gy + j
                efaces.extend([[a, b, ne + b], [a, ne + b, ne + a]] if rev else [[a, ne + b, b], [a, ne + a, ne + b]])
        for j in range(gy - 1):
            for i, rev in [(0, True), (gx - 1, False)]:
                a, b = i * gy + j, i * gy + j + 1
                efaces.extend([[a, b, ne + b], [a, ne + b, ne + a]] if rev else [[a, ne + b, b], [a, ne + a, ne + b]])
        elec = trimesh.Trimesh(vertices=np.vstack([top_v, bot_v]), faces=np.asarray(efaces), process=True)
        trimesh.repair.fix_normals(elec)
        return [("electrolyte_phase", _make_pbr_mesh(elec, "electrolyte_phase", col, 0.0, 0.03, 0.22), True)]

    if gen == "ion_cluster":
        coords = p.get("coords", [[0.0, 0.0, 0.0]])
        rad = float(p.get("radius", 0.082))
        col = colors.get(p.get("color_key", "li_ion"), "#E6A817")
        meshes = []
        for xyz in coords:
            s = trimesh.creation.icosphere(subdivisions=3, radius=rad)
            s.apply_translation(xyz)
            meshes.append(s)
        return [("li_ions", _make_pbr_mesh(trimesh.util.concatenate(meshes), "li_ions", col, 0.35, 0.16, 1.0), False)]

    if gen == "crystal_cif":
        layout = compute_crystal_cif_layout(
            node, colors, evidence_map, entity_map, base_dir=base_dir
        )
        vac_xyz = np.asarray(p["vacancy_xyz"], dtype=float) if p.get("vacancy_xyz") is not None else None
        remove_vac = bool(p.get("remove_vacancy_atom", False)) and vac_xyz is not None
        parts: List[Tuple[str, trimesh.Trimesh, bool]] = []
        for grp in layout.atom_groups:
            atom_meshes = []
            for pos in grp.positions:
                if remove_vac and float(np.linalg.norm(pos - vac_xyz)) < 0.05:
                    continue
                sp = trimesh.creation.icosphere(subdivisions=2, radius=grp.radius)
                sp.apply_translation(pos)
                atom_meshes.append(sp)
            if atom_meshes:
                part_name = f"{grp.symbol}_atoms"
                parts.append((part_name, _make_pbr_mesh(trimesh.util.concatenate(atom_meshes), part_name, grp.color_hex, 0.15, 0.26, 1.0), False))

        bond_m: List[trimesh.Trimesh] = []
        for p0, p1 in layout.bonds:
            if remove_vac and (float(np.linalg.norm(p0 - vac_xyz)) < 0.05 or float(np.linalg.norm(p1 - vac_xyz)) < 0.05):
                continue
            vec = p1 - p0
            dist = float(np.linalg.norm(vec))
            if dist > 1e-4:
                cyl = trimesh.creation.cylinder(radius=0.022, height=dist, sections=10)
                cyl.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], vec / dist))
                cyl.apply_translation(0.5 * (p0 + p1))
                bond_m.append(cyl)
        if bond_m:
            parts.append(("crystal_bonds", _make_pbr_mesh(trimesh.util.concatenate(bond_m), "crystal_bonds", "#CBD5E1", 0.30, 0.35, 1.0), False))

        frame_m: List[trimesh.Trimesh] = []
        for p0, p1 in layout.cell_edges:
            vec = p1 - p0
            dist = float(np.linalg.norm(vec))
            if dist > 1e-5:
                cyl = trimesh.creation.cylinder(radius=0.012, height=dist, sections=8)
                cyl.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], vec / dist))
                cyl.apply_translation(0.5 * (p0 + p1))
                frame_m.append(cyl)
        if frame_m:
            parts.append(("unit_cell_box", _make_pbr_mesh(trimesh.util.concatenate(frame_m), "unit_cell_box", "#334155", 0.50, 0.40, 1.0), False))
        if layout.polyhedra:
            spec = p["polyhedra"]
            col = colors[spec["color_key"]]
            surfaces = [trimesh.Trimesh(vertices=poly.vertices, faces=poly.faces, process=False)
                        for poly in layout.polyhedra]
            name = "coordination_faces"
            material = resolve_material_spec(spec["material_preset"], col)
            alpha = material["bsdf"].get("alpha", 1.)
            roughness = material["bsdf"]["roughness"]
            mesh = _make_pbr_mesh(trimesh.util.concatenate(surfaces), name, col, 0., roughness, alpha)
            parts.append((name, mesh, material["is_transparent"]))
            edges = {}
            for poly in layout.polyhedra:
                for p0, p1 in poly.edges:
                    key = tuple(sorted((tuple(np.round(p0, 9)), tuple(np.round(p1, 9)))))
                    edges[key] = p0, p1
            tubes = []
            for p0, p1 in edges.values():
                vec = p1 - p0
                dist = float(np.linalg.norm(vec))
                cyl = trimesh.creation.cylinder(radius=min(.005, dist * .026), height=dist, sections=8)
                cyl.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], vec / dist))
                cyl.apply_translation(.5 * (p0 + p1))
                tubes.append(cyl)
            if tubes:
                name = "coordination_edges"
                edge_col = "#" + "".join(f"{round(int(col[i:i + 2], 16) * .55):02x}" for i in (1, 3, 5))
                parts.append((name, _make_pbr_mesh(trimesh.util.concatenate(tubes), name, edge_col, 0., .54, 1.), False))
        if p.get("vacancy_xyz") is not None:
            # Independent translucent dual-ring halo at the proposed vacancy site.
            c = np.asarray(p["vacancy_xyz"], dtype=float)
            ring1 = trimesh.creation.torus(major_radius=.15, minor_radius=.024, major_sections=32, minor_sections=10)
            ring2 = trimesh.creation.torus(major_radius=.15, minor_radius=.024, major_sections=32, minor_sections=10)
            ring2.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))
            halo = trimesh.util.concatenate([ring1, ring2])
            halo.apply_translation(c)
            parts.append(("vacancy_indicator", _make_pbr_mesh(halo, "vacancy_indicator", "#EA580C", 0.0, .18, .92), True))
        return parts

    if gen == "nanosheet_wrinkled":
        w = float(p.get("width", 1.85))
        d = float(p.get("depth", 1.55))
        th = max(0.015, float(p.get("thickness", 0.055)))
        raw_layers = p.get("layers", 2)
        if isinstance(raw_layers, bool) or not isinstance(raw_layers, int) or not (1 <= raw_layers <= 6):
            raise ValueError(f"GENERATOR_PARAM_INVALID nanosheet_wrinkled layers={raw_layers!r} must be int in [1, 6]")
        layers = raw_layers
        gap = float(p.get("layer_gap", 0.34))
        amp = float(p.get("wrinkle_amplitude", 0.14))
        freq = float(p.get("wrinkle_freq", 2.8))
        gn = max(12, min(64, int(p.get("grid_n", 34))))
        col = colors.get(p.get("color_key", "nanosheet"), "#3B6E8C")
        alpha = float(p.get("alpha", 1.0))
        is_trans = alpha < 0.999
        rng = np.random.default_rng(seed)

        ux = np.linspace(-w * 0.5, w * 0.5, gn)
        vy = np.linspace(-d * 0.5, d * 0.5, gn)
        UX, VY = np.meshgrid(ux, vy, indexing="ij")
        ne = gn * gn

        base_faces = []
        for i in range(gn - 1):
            for j in range(gn - 1):
                a, b, c, dd = i * gn + j, (i + 1) * gn + j, (i + 1) * gn + j + 1, i * gn + j + 1
                base_faces.extend([[a, b, c], [a, c, dd], [ne + a, ne + c, ne + b], [ne + a, ne + dd, ne + c]])
        for i in range(gn - 1):
            for j, rev in [(0, False), (gn - 1, True)]:
                a, b = i * gn + j, (i + 1) * gn + j
                base_faces.extend([[a, b, ne + b], [a, ne + b, ne + a]] if rev else [[a, ne + b, b], [a, ne + a, ne + b]])
        for j in range(gn - 1):
            for i, rev in [(0, True), (gn - 1, False)]:
                a, b = i * gn + j, i * gn + j + 1
                base_faces.extend([[a, b, ne + b], [a, ne + b, ne + a]] if rev else [[a, ne + b, b], [a, ne + a, ne + b]])
        faces_arr = np.asarray(base_faces, dtype=np.int64)

        alt_col = colors.get(p["alt_color_key"], col) if p.get("alt_color_key") else col
        parts: List[Tuple[str, trimesh.Trimesh, bool]] = []
        z_start = -0.5 * (layers - 1) * gap
        for li in range(layers):
            ph1, ph2, ph3 = rng.uniform(0.0, 2.0 * math.pi, size=3)
            z_mid = (
                z_start
                + li * gap
                + amp * 0.55 * np.sin(freq * UX + ph1) * np.cos(freq * 0.85 * VY + ph2)
                + amp * 0.30 * np.cos(freq * 1.45 * (UX - 0.7 * VY) + ph3)
                + amp * 0.15 * np.sin(freq * 2.1 * (UX + 0.5 * VY) + ph1 * 0.5)
            )
            if "curl" in p:
                z_mid += p["curl"]*((2*UX/w)**6+(2*VY/d)**6)*.5
            top_v = np.stack([UX, VY, z_mid + th * 0.5], axis=-1).reshape(-1, 3)
            bot_v = np.stack([UX, VY, z_mid - th * 0.5], axis=-1).reshape(-1, 3)
            sheet = trimesh.Trimesh(vertices=np.vstack([top_v, bot_v]), faces=faces_arr, process=True)
            trimesh.repair.fix_normals(sheet)
            pname = f"nanosheet_layer_{li}"
            layer_col = alt_col if (li % 2 == 1) else col
            parts.append((pname, _make_pbr_mesh(sheet, pname, layer_col, 0.22, 0.36, alpha), is_trans))
        if p.get("loading",0):
            metal = []
            rad = p["particle_radius"]
            sites = []
            for k in rng.permutation(gn*gn):
                i,j=divmod(int(k),gn)
                if not (2<=i<gn-2 and 2<=j<gn-2):
                    continue
                normal=np.cross(top_v[k+gn]-top_v[k-gn],top_v[k+1]-top_v[k-1])
                xyz=top_v[k]+normal/np.linalg.norm(normal)*rad*.94
                if any(np.linalg.norm(xyz-other)<2.45*rad for other in sites):
                    continue
                sites.append(xyz)
                metal.append(trimesh.creation.icosphere(subdivisions=2,radius=rad).apply_translation(xyz))
                if len(metal)==p["loading"]:
                    break
            if len(metal)!=p["loading"]:
                raise ValueError("Requested loading exceeds available nanosheet area")
            parts.append(("supported_metal",_make_pbr_mesh(trimesh.util.concatenate(metal),"supported_metal",
                         colors[p["metal_color_key"]],.68,.24),False))
        return parts

    if gen == "hierarchical_porous":
        marching_cubes = _marching_cubes()
        radius = float(p.get("radius", 0.88))
        macro_n = max(4, int(p.get("macro_pores", 16)))
        meso_n = max(6, int(p.get("meso_pores", 38)))
        macro_r = float(p.get("macro_radius", 0.21))
        meso_r = float(p.get("meso_radius", 0.085))
        cut_octant = bool(p.get("cut_octant", True))
        col = colors.get(p.get("matrix_color_key", "porous_matrix"), "#2A6F7F")
        res = max(56, min(100, int(p.get("res", 80))))
        ext = radius + 0.14
        lin = np.linspace(-ext, ext, res)
        X, Y, Z = np.meshgrid(lin, lin, lin, indexing="ij")
        R = np.sqrt(X * X + Y * Y + Z * Z)
        base_sdf = np.maximum(R - radius, -(R - radius * 0.26))
        golden = math.pi * (3.0 - math.sqrt(5.0))
        mesh = None
        # Attenuate carving progressively until the SDF keeps a valid zero level set, keeping the
        # octant cut and pore structure rather than silently collapsing to a solid sphere.
        for carve_scale in (1.0, 0.85, 0.7, 0.55, 0.4, 0.3, 0.2, 0.1, 0.04):
            rng = np.random.default_rng(seed)
            sdf = base_sdf.copy()
            for i in range(macro_n):
                yf = 1.0 - (i / float(max(1, macro_n - 1))) * 2.0
                rf = math.sqrt(max(0.0, 1.0 - yf * yf))
                th = golden * i + rng.uniform(-0.15, 0.15)
                v = np.array([math.cos(th) * rf, yf, math.sin(th) * rf])
                v /= np.linalg.norm(v) + 1e-12
                cpt = v * (radius * rng.uniform(0.74, 0.92))
                pr = macro_r * rng.uniform(0.85, 1.12) * carve_scale
                sdf = np.maximum(sdf, -(np.sqrt((X - cpt[0]) ** 2 + (Y - cpt[1]) ** 2 + (Z - cpt[2]) ** 2) - pr))
                cl2 = float(np.dot(cpt, cpt)) + 1e-12
                t = np.clip((X * cpt[0] + Y * cpt[1] + Z * cpt[2]) / cl2, 0.22, 1.0)
                sdf = np.maximum(sdf, -(np.sqrt((X - t * cpt[0]) ** 2 + (Y - t * cpt[1]) ** 2 + (Z - t * cpt[2]) ** 2) - pr * 0.48))
            for i in range(meso_n):
                vec = rng.normal(size=3)
                vec /= np.linalg.norm(vec) + 1e-12
                cpt = vec * (radius * rng.uniform(0.42, 0.95))
                pr = meso_r * rng.uniform(0.82, 1.18) * carve_scale
                sdf = np.maximum(sdf, -(np.sqrt((X - cpt[0]) ** 2 + (Y - cpt[1]) ** 2 + (Z - cpt[2]) ** 2) - pr))
            if cut_octant:
                sdf = np.maximum(sdf, np.minimum(np.minimum(X, -Y), Z))
            if float(np.min(sdf)) < 0.0 < float(np.max(sdf)):
                verts, faces, _, _ = marching_cubes(sdf, level=0.0)
                if len(faces) > 0:
                    mesh = trimesh.Trimesh(vertices=verts * ((2.0 * ext) / (res - 1)) - ext, faces=faces, process=True)
                    trimesh.repair.fix_normals(mesh)
                    break
        if mesh is None:
            raise ValueError(
                f"POROUS_MESH_FAILED hierarchical_porous radius={radius!r} macro_radius={macro_r!r} "
                f"meso_radius={meso_r!r}"
            )
        return [("hierarchical_porous_matrix", _make_pbr_mesh(mesh, "hierarchical_porous_matrix", col, 0.18, 0.44, 1.0), False)]

    if gen == "particle_array":
        shape = str(p.get("shape", "sphere"))
        grid = p.get("grid", [3, 3])
        nx, ny = max(1, int(grid[0])), max(1, int(grid[1]))
        spacing = float(p.get("spacing", 0.46))
        rad = float(p.get("radius", 0.11))
        height = float(p.get("height", 0.36))
        jitter = float(p.get("jitter", 0.03))
        base_slab = bool(p.get("base_slab", True))
        base_th = float(p.get("base_thickness", 0.14))
        col = colors.get(p.get("color_key", "catalyst_particle"), "#D97706")
        base_col = colors.get(p.get("base_color_key", "substrate"), "#475569")
        rng = np.random.default_rng(seed)

        parts = []
        z0 = base_th if base_slab else 0.0
        if base_slab:
            bw = max(0.8, (nx - 1) * spacing + 2.0 * rad + 0.36)
            bd = max(0.8, (ny - 1) * spacing + 2.0 * rad + 0.36)
            slab = trimesh.creation.box(extents=[bw, bd, base_th])
            slab.apply_translation([0.0, 0.0, base_th * 0.5])
            parts.append(("array_substrate", _make_pbr_mesh(slab, "array_substrate", base_col, 0.55, 0.38, 1.0), False))

        elem_meshes: List[trimesh.Trimesh] = []
        for ix in range(nx):
            for iy in range(ny):
                px = (ix - (nx - 1) * 0.5) * spacing + float(rng.uniform(-jitter, jitter))
                py = (iy - (ny - 1) * 0.5) * spacing + float(rng.uniform(-jitter, jitter))
                if shape in ("cylinder", "nanorod"):
                    m = trimesh.creation.cylinder(radius=rad, height=height, sections=20)
                    m.apply_translation([px, py, z0 + height * 0.5])
                elif shape == "cube":
                    m = trimesh.creation.box(extents=[rad * 1.8, rad * 1.8, rad * 1.8])
                    m.apply_translation([px, py, z0 + rad * 0.9])
                else:
                    m = trimesh.creation.icosphere(subdivisions=3, radius=rad)
                    m.apply_translation([px, py, z0 + rad * 0.92])
                elem_meshes.append(m)
        parts.append(("array_particles", _make_pbr_mesh(trimesh.util.concatenate(elem_meshes), "array_particles", col, 0.38, 0.24, 1.0), False))
        return parts

    if gen == "membrane_bilayer":
        n_lipids = int(p.get("n_lipids", 7))
        n_rows = int(p.get("n_rows", 2))
        width = float(p.get("width", 2.4))
        depth = float(p.get("depth", 1.2))
        thickness = float(p.get("thickness", 0.64))
        head_r = float(p.get("head_radius", 0.11))
        tail_r = float(p.get("tail_radius", 0.036))
        head_col = colors.get(p.get("head_color_key", "membrane_head"), "#E6A8C8")
        tail_col = colors.get(p.get("tail_color_key", "membrane_tail"), "#B7798B")
        xs = np.linspace(-width * 0.5, width * 0.5, n_lipids) if n_lipids > 1 else np.array([0.0])
        ys = np.linspace(-depth * 0.5, depth * 0.5, n_rows) if n_rows > 1 else np.array([0.0])
        z_head = max(head_r * 0.65, thickness * 0.30)
        tail_len = max(0.0, z_head - head_r * 0.55)
        organic = bool(p.get("organic_style", False))
        undul = float(p.get("undulation", 0.12 if organic else 0.0)) if organic else 0.0
        pit_depth = 0.26 if bool(p.get("endocytosis_pit", False)) else 0.0
        head_meshes = []
        tail_meshes = []
        for leaflet in (1.0, -1.0):
            for ix, xx in enumerate(xs):
                for iy, yy in enumerate(ys):
                    z_wave = undul * math.sin(math.pi * float(xx) / max(0.25, 0.5 * width) + 0.55 * float(yy)) if organic else 0.0
                    if pit_depth > 0.0:
                        z_wave -= pit_depth * math.exp(-((float(xx) ** 2 + float(yy) ** 2) / 0.52))
                    if p.get("endocytosis_pit"):
                        z_wave -= .24 * math.exp(-((float(xx)/(.55*width))**2 + (float(yy)/(.55*depth))**2))
                    hc = trimesh.creation.icosphere(subdivisions=3 if organic else 2, radius=head_r)
                    hc.apply_translation([float(xx), float(yy), z_wave + leaflet * z_head])
                    head_meshes.append(hc)
                    for t_idx, off in enumerate((-tail_r * 1.55, tail_r * 1.55)):
                        if not organic:
                            tl = trimesh.creation.cylinder(radius=tail_r, height=tail_len, sections=10)
                            tl.apply_translation(
                                [float(xx) + off, float(yy), leaflet * (z_head - head_r * 0.55 - tail_len * 0.5)]
                            )
                            tail_meshes.append(tl)
                        else:
                            # Organic curved dual hydrocarbon tail: 4 smooth cylindrical segments with gentle S-wiggle
                            n_seg = 4
                            z_start = z_wave + leaflet * (z_head - head_r * 0.50)
                            z_end = z_wave + leaflet * max(0.01, head_r * 0.12)
                            wiggle = tail_r * 0.85 * (1.0 if (t_idx == 0) else -1.0)
                            phase = 0.7 * ix + 1.1 * iy + t_idx * 1.3
                            pts = []
                            for s in range(n_seg + 1):
                                t_frac = s / float(n_seg)
                                z_pt = z_start + (z_end - z_start) * t_frac
                                wx = float(xx) + off + wiggle * math.sin(math.pi * 1.5 * t_frac + phase) * math.sin(math.pi * t_frac)
                                wy = float(yy) + wiggle * 0.5 * math.cos(math.pi * 1.2 * t_frac + phase) * math.sin(math.pi * t_frac)
                                pts.append(np.array([wx, wy, z_pt], dtype=np.float64))
                            for s in range(n_seg):
                                p0_s, p1_s = pts[s], pts[s + 1]
                                vec = p1_s - p0_s
                                d_s = float(np.linalg.norm(vec))
                                if d_s <= 1e-5:
                                    continue
                                seg = trimesh.creation.cylinder(radius=tail_r, height=d_s * 1.08, sections=10)
                                seg.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], vec / d_s))
                                seg.apply_translation(0.5 * (p0_s + p1_s))
                                tail_meshes.append(seg)
        parts = [
            (
                "membrane_heads",
                _make_pbr_mesh(trimesh.util.concatenate(head_meshes), "membrane_heads", head_col, 0.05, 0.30 if organic else 0.35, 1.0),
                False,
            ),
            (
                "membrane_tails",
                _make_pbr_mesh(trimesh.util.concatenate(tail_meshes), "membrane_tails", tail_col, 0.05, 0.42 if organic else 0.45, 1.0),
                False,
            ),
        ]
        if p.get("endocytosis_pit"):
            ves = trimesh.creation.icosphere(subdivisions=3, radius=.22)
            ves.apply_translation([0, 0, .72])
            parts.append(("uptake_vesicle", _make_pbr_mesh(ves, "uptake_vesicle", "#D79CCB", 0.0, .28, .58), True))
        return parts

    if gen == "molecule_2d":
        graph = resolve_molecule_graph(p)
        mol_scale = float(p.get("scale", 0.78))
        explicit_el_colors = p.get("element_color_keys", {}) if isinstance(p.get("element_color_keys"), dict) else {}
        by_sym: Dict[str, List[trimesh.Trimesh]] = {}
        atom_pts: List[np.ndarray] = []
        for a in graph["atoms"]:
            sym = a["symbol"]
            pt = np.array([a["xy"][0] * mol_scale, 0.0, a["xy"][1] * mol_scale], dtype=np.float64)
            atom_pts.append(pt)
            r_a = 0.095 if sym == "H" else (0.145 if sym in ("O", "N", "F", "C") else 0.165)
            sp = trimesh.creation.icosphere(subdivisions=3, radius=r_a)
            sp.apply_translation(pt)
            by_sym.setdefault(sym, []).append(sp)
        bond_meshes: List[trimesh.Trimesh] = []
        for b in graph["bonds"]:
            p1, p2 = atom_pts[b["i"]], atom_pts[b["j"]]
            vec = p2 - p1
            dist = float(np.linalg.norm(vec))
            if dist <= 1e-5:
                continue
            direction = vec / dist
            # Perpendicular in XZ molecule plane
            perp = np.array([-direction[2], 0.0, direction[0]], dtype=np.float64)
            pn = float(np.linalg.norm(perp))
            perp = perp / pn if pn > 1e-6 else np.array([0.0, 1.0, 0.0])
            order = b["order"]
            offsets = [0.0] if order == 1 else ([-0.042, 0.042] if order == 2 else [-0.062, 0.0, 0.062])
            for off in offsets:
                cyl = trimesh.creation.cylinder(radius=0.026 if order > 1 else 0.036, height=dist, sections=14)
                cyl.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], direction))
                cyl.apply_translation(0.5 * (p1 + p2) + perp * off)
                bond_meshes.append(cyl)
        parts = []
        for sym, mlist in sorted(by_sym.items()):
            if sym in explicit_el_colors:
                ev_c = explicit_el_colors[sym]
                col_s = colors.get(ev_c, ev_c) if isinstance(ev_c, str) else "#64748B"
            else:
                col_s = ELEMENT_COLORS.get(sym, colors.get(p.get("color_key", "molecule_accent"), "#2563EB"))
            parts.append((f"mol_{sym}", _make_pbr_mesh(trimesh.util.concatenate(mlist), f"mol_{sym}", col_s, 0.18, 0.25, 1.0), False))
        if bond_meshes:
            parts.append(("mol_bonds", _make_pbr_mesh(trimesh.util.concatenate(bond_meshes), "mol_bonds", "#94A3B8", 0.35, 0.30, 1.0), False))
        return parts

    raise ValueError(f"Unsupported geometry generator: {gen}")


def build_scene_group_glb(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    evidence_map: Dict[str, Dict[str, Any]],
    colors: Dict[str, str],
    out_glb: Path,
    base_dir: Optional[Path] = None,
    *,
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Assemble ALL member geometry_nodes of a scene_group with their exact T_object transforms -> .glb."""
    trimesh = _trimesh()
    z_to_y = np.array(
        [[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]],
        dtype=np.float64,
    )
    scene = trimesh.Scene()
    has_transparent = False
    total_verts = 0
    total_faces = 0
    part_names: List[str] = []

    for oid in group["member_object_ids"]:
        node = obj_map[oid]
        T_obj = build_object_transform_matrix(node.get("transform"))
        parts = _build_node_parts(
            node,
            colors,
            evidence_map,
            entity_map,
            base_dir=base_dir,
            ext_map=ext_map,
            allow_extensions=allow_extensions,
            trust_mode=trust_mode,
            approval_registry_path=approval_registry_path,
        )
        for pname, mesh, is_trans in parts:
            if is_trans:
                has_transparent = True
            g = mesh.copy()
            # B2.2 fix: prefix material name with `{oid}__` so multi-member scene_groups never collide on glTF material slots
            if hasattr(g.visual, "material") and g.visual.material is not None:
                mat_copy = g.visual.material.copy()
                mat_copy.name = f"{oid}__{mat_copy.name or pname}"
                g.visual.material = mat_copy
            # Apply T_object in Z-up world coordinates first, then convert Z-up -> glTF Y-up
            g.apply_transform(z_to_y @ T_obj)
            full_name = f"{oid}__{pname}"
            scene.add_geometry(g, node_name=full_name, geom_name=full_name)
            total_verts += len(g.vertices)
            total_faces += len(g.faces)
            part_names.append(full_name)

    out_glb.parent.mkdir(parents=True, exist_ok=True)
    scene.export(str(out_glb))
    return {
        "glb_size_kb": round(out_glb.stat().st_size / 1024.0, 2),
        "members_count": len(group["member_object_ids"]),
        "parts_count": len(part_names),
        "part_names": part_names,
        "vertices": int(total_verts),
        "faces": int(total_faces),
        "has_transparent_materials": has_transparent,
    }
