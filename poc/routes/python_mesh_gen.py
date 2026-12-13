"""Route B / shared deterministic Python Mesh generators (L0-L2 + CIF data_derived) -> .glb.

Produces watertight, Y-up glTF 2.0 (.glb) meshes from unified Figure IR parameters.
All coordinates in Figure IR are Z-up; export applies standard Z-up -> glTF Y-up conversion
so camera projection math matches across Jolteon and Blender.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import trimesh
from ase.io import read as ase_read
from skimage.measure import marching_cubes


def hex_to_rgba(hex_color: str, alpha: float = 1.0) -> List[int]:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return [r, g, b, int(round(alpha * 255))]


def _make_pbr_mesh(
    mesh: trimesh.Trimesh,
    name: str,
    hex_color: str,
    metallic: float = 0.05,
    roughness: float = 0.45,
    alpha: float = 1.0,
) -> trimesh.Trimesh:
    m = mesh.copy()
    rgba = [c / 255.0 for c in hex_to_rgba(hex_color, alpha)]
    mat = trimesh.visual.material.PBRMaterial(
        name=name,
        baseColorFactor=rgba,
        metallicFactor=float(metallic),
        roughnessFactor=float(roughness),
        alphaMode="BLEND" if alpha < 0.999 else "OPAQUE",
        doubleSided=True,
    )
    m.visual = trimesh.visual.TextureVisuals(material=mat)
    return m


def _z_up_to_gltf_y_up(scene: trimesh.Scene) -> trimesh.Scene:
    """Convert Z-up scientific coordinates to glTF Y-up: (x, y, z) -> (x, z, -y)."""
    rot = np.array(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
            [0.0, -1.0, 0.0, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    out = trimesh.Scene()
    for name, geom in scene.geometry.items():
        g = geom.copy()
        g.apply_transform(rot)
        out.add_geometry(g, node_name=name, geom_name=name)
    return out


def _lathe_mesh(profile_rz: List[Tuple[float, float]], sections: int = 64) -> trimesh.Trimesh:
    """Revolve a closed 2D (r, z) polygon around the Z axis into a watertight mesh."""
    pts = np.asarray(profile_rz, dtype=np.float64)
    n_p = len(pts)
    angles = np.linspace(0.0, 2.0 * np.pi, sections, endpoint=False)
    verts = []
    for a in angles:
        ca, sa = math.cos(a), math.sin(a)
        for r, z in pts:
            verts.append([r * ca, r * sa, z])
    verts = np.asarray(verts, dtype=np.float64)
    faces = []
    for i in range(sections):
        ni = (i + 1) % sections
        for j in range(n_p):
            nj = (j + 1) % n_p
            v00 = i * n_p + j
            v10 = ni * n_p + j
            v11 = ni * n_p + nj
            v01 = i * n_p + nj
            faces.append([v00, v10, v11])
            faces.append([v00, v11, v01])
    mesh = trimesh.Trimesh(vertices=verts, faces=np.asarray(faces), process=True)
    trimesh.repair.fix_normals(mesh)
    return mesh


def build_t01_beaker(params: Dict[str, Any], colors: Dict[str, str]) -> trimesh.Scene:
    r_out = float(params.get("radius", 0.72))
    h = float(params.get("height", 1.65))
    wall = float(params.get("wall_thickness", 0.06))
    r_in = r_out - wall
    fill = float(params.get("liquid_fill", 0.62))
    liq_h = wall + fill * (h - wall - 0.15)
    liq_color = colors.get(params.get("liquid_color_key", "precursor_liquid"), "#4C9BE8")

    # Closed glass cross-section (r > 0 avoids degenerate seam)
    eps = 0.004
    profile_glass = [
        (eps, 0.0),
        (r_out - 0.04, 0.0),
        (r_out, 0.05),
        (r_out, h - 0.04),
        (r_out + 0.055, h),
        (r_out + 0.045, h + 0.03),
        (r_in + 0.01, h + 0.015),
        (r_in, h - 0.03),
        (r_in, wall + 0.03),
        (r_in - 0.03, wall),
        (eps, wall),
    ]
    glass_mesh = _lathe_mesh(profile_glass, sections=72)

    # Liquid with realistic concave meniscus near inner wall
    r_liq = r_in - 0.008
    meniscus_pts = []
    for k in range(12):
        t = k / 11.0
        rk = eps + t * (r_liq - eps)
        zk = liq_h + 0.065 * (t ** 4)  # concave rise near glass wall
        meniscus_pts.append((rk, zk))
    profile_liq = [(eps, wall + 0.006), (r_liq, wall + 0.006)] + list(reversed(meniscus_pts))
    liq_mesh = _lathe_mesh(profile_liq, sections=64)

    # Measurement graduation tick marks on front-facing glass wall (+X, -Y side facing camera)
    tick_meshes = []
    for k in range(5):
        zk = wall + 0.28 + k * 0.24
        arc_deg = 22.0 if (k % 2 == 0) else 13.0
        for s_idx in range(8):
            ang = math.radians(-45.0 - arc_deg / 2.0 + arc_deg * (s_idx / 7.0))
            tx = (r_out + 0.008) * math.cos(ang)
            ty = (r_out + 0.008) * math.sin(ang)
            dot = trimesh.creation.box(extents=[0.022, 0.022, 0.016])
            dot.apply_translation([tx, ty, zk])
            tick_meshes.append(dot)

    # Subtle suspended precursor nanoclusters inside liquid
    rng_b = np.random.default_rng(42)
    cluster_meshes = []
    for _ in range(9):
        rr = rng_b.uniform(0.08, r_liq * 0.65)
        aa = rng_b.uniform(0.0, 2.0 * math.pi)
        zz = rng_b.uniform(wall + 0.22, liq_h - 0.14)
        c_sp = trimesh.creation.icosphere(subdivisions=2, radius=rng_b.uniform(0.032, 0.052))
        c_sp.apply_translation([rr * math.cos(aa), rr * math.sin(aa), zz])
        cluster_meshes.append(c_sp)

    scene = trimesh.Scene()
    scene.add_geometry(
        _make_pbr_mesh(glass_mesh, "beaker_glass", "#E6F4FF", metallic=0.0, roughness=0.03, alpha=0.24),
        node_name="beaker_glass",
        geom_name="beaker_glass",
    )
    scene.add_geometry(
        _make_pbr_mesh(liq_mesh, "precursor_liquid", liq_color, metallic=0.0, roughness=0.06, alpha=0.72),
        node_name="precursor_liquid",
        geom_name="precursor_liquid",
    )
    scene.add_geometry(
        _make_pbr_mesh(trimesh.util.concatenate(tick_meshes), "beaker_graduations", "#FFFFFF", metallic=0.0, roughness=0.35, alpha=1.0),
        node_name="beaker_graduations",
        geom_name="beaker_graduations",
    )
    scene.add_geometry(
        _make_pbr_mesh(trimesh.util.concatenate(cluster_meshes), "precursor_clusters", "#1D4E89", metallic=0.1, roughness=0.25, alpha=0.9),
        node_name="precursor_clusters",
        geom_name="precursor_clusters",
    )
    # Glossy PTFE magnetic stir bar at bottom
    stir = trimesh.creation.capsule(height=0.44, radius=0.06, count=[16, 16])
    stir.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2.0, [0, 1, 0]))
    stir.apply_translation([0.0, 0.0, wall + 0.075])
    scene.add_geometry(
        _make_pbr_mesh(stir, "stir_bar", "#F8FAFC", metallic=0.0, roughness=0.20, alpha=1.0),
        node_name="stir_bar",
        geom_name="stir_bar",
    )
    return scene


def _shell_cutaway_sdf(
    r_inner: float,
    r_outer: float,
    cut_octant: bool = True,
    res: int = 64,
    extent: float = 1.05,
) -> trimesh.Trimesh:
    """Watertight spherical shell with optional +X, -Y, +Z octant cutaway via marching cubes."""
    lin = np.linspace(-extent, extent, res)
    X, Y, Z = np.meshgrid(lin, lin, lin, indexing="ij")
    R = np.sqrt(X * X + Y * Y + Z * Z)
    if r_inner > 1e-4:
        sdf = np.maximum(R - r_outer, r_inner - R)
    else:
        sdf = R - r_outer
    if cut_octant:
        # Remove octant x > 0 and y < 0 and z > 0 (faces camera at +X, -Y, +Z)
        octant_sdf = np.minimum(np.minimum(X, -Y), Z)
        sdf = np.maximum(sdf, octant_sdf)
    verts, faces, _, _ = marching_cubes(sdf, level=0.0)
    step = (2.0 * extent) / (res - 1)
    verts = verts * step - extent
    mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
    trimesh.repair.fix_normals(mesh)
    return mesh


def build_t02_coreshell(params: Dict[str, Any], colors: Dict[str, str]) -> trimesh.Scene:
    r_core = float(params.get("core_radius", 0.52))
    t_shell = float(params.get("shell_thickness", 0.24))
    t_outer = float(params.get("outer_coating", 0.12))
    cut = bool(params.get("cut_octant", True))
    r_mid = r_core + t_shell
    r_out = r_mid + t_outer
    ext = r_out + 0.14

    c_core = colors.get(params.get("core_color_key", "core_material"), "#C95B3C")
    c_shell = colors.get(params.get("shell_color_key", "carbon_shell"), "#3D5A80")

    core = trimesh.creation.icosphere(subdivisions=4, radius=r_core)
    mid_shell = _shell_cutaway_sdf(r_core + 0.008, r_mid, cut_octant=cut, res=84, extent=ext)
    outer_shell = _shell_cutaway_sdf(r_mid + 0.008, r_out, cut_octant=cut, res=84, extent=ext)

    scene = trimesh.Scene()
    scene.add_geometry(
        _make_pbr_mesh(core, "core_fe3o4", c_core, metallic=0.35, roughness=0.28, alpha=1.0),
        node_name="core_fe3o4",
        geom_name="core_fe3o4",
    )
    scene.add_geometry(
        _make_pbr_mesh(mid_shell, "shell_carbon", c_shell, metallic=0.15, roughness=0.42, alpha=1.0),
        node_name="shell_carbon",
        geom_name="shell_carbon",
    )
    scene.add_geometry(
        _make_pbr_mesh(outer_shell, "outer_coating", "#A7D3F5", metallic=0.0, roughness=0.08, alpha=0.42),
        node_name="outer_coating",
        geom_name="outer_coating",
    )
    return scene


def build_t03_porous(params: Dict[str, Any], colors: Dict[str, str], seed: int = 42) -> trimesh.Scene:
    radius = float(params.get("radius", 0.85))
    pore_count = int(params.get("pore_count", 28))
    pore_radius = float(params.get("pore_radius", 0.19))
    color = colors.get(params.get("matrix_color_key", "porous_matrix"), "#2A6F7F")

    rng = np.random.default_rng(seed)
    res = 88
    ext = radius + 0.14
    lin = np.linspace(-ext, ext, res)
    X, Y, Z = np.meshgrid(lin, lin, lin, indexing="ij")
    R = np.sqrt(X * X + Y * Y + Z * Z)
    sdf = R - radius

    # Hollow mesoporous inner cavity so surface pores reveal deep interconnected interior
    inner_cav = R - (radius * 0.38)
    sdf = np.maximum(sdf, -inner_cav)

    # Golden-angle Fibonacci sphere distribution + seeded jitter so pores pierce all faces evenly
    golden = math.pi * (3.0 - math.sqrt(5.0))
    n_surf = max(1, pore_count)
    centers = []
    for i in range(n_surf):
        y_f = 1.0 - (i / float(max(1, n_surf - 1))) * 2.0
        r_f = math.sqrt(max(0.0, 1.0 - y_f * y_f))
        theta = golden * i + rng.uniform(-0.18, 0.18)
        v = np.array([math.cos(theta) * r_f, y_f, math.sin(theta) * r_f], dtype=np.float64)
        v += rng.normal(scale=0.08, size=3)
        v /= np.linalg.norm(v) + 1e-12
        # Place pore centers near outer shell (0.78..0.94 R) so every pore forms a crisp open mouth
        dist = radius * rng.uniform(0.78, 0.94)
        c_pt = v * dist
        centers.append(c_pt)
        pr = pore_radius * rng.uniform(0.78, 1.15)
        p_sdf = np.sqrt((X - c_pt[0]) ** 2 + (Y - c_pt[1]) ** 2 + (Z - c_pt[2]) ** 2) - pr
        sdf = np.maximum(sdf, -p_sdf)

        # Radial throat connecting each surface pore to the inner hollow cavity
        c_len2 = float(np.dot(c_pt, c_pt)) + 1e-12
        t = np.clip((X * c_pt[0] + Y * c_pt[1] + Z * c_pt[2]) / c_len2, 0.25, 1.0)
        dx = X - t * c_pt[0]
        dy = Y - t * c_pt[1]
        dz = Z - t * c_pt[2]
        ch_sdf = np.sqrt(dx * dx + dy * dy + dz * dz) - (pr * 0.52)
        sdf = np.maximum(sdf, -ch_sdf)

    verts, faces, _, _ = marching_cubes(sdf, level=0.0)
    step = (2.0 * ext) / (res - 1)
    verts = verts * step - ext
    mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
    trimesh.repair.fix_normals(mesh)

    scene = trimesh.Scene()
    scene.add_geometry(
        _make_pbr_mesh(mesh, "porous_sphere", color, metallic=0.18, roughness=0.45, alpha=1.0),
        node_name="porous_sphere",
        geom_name="porous_sphere",
    )
    return scene


def _make_wrinkled_sheet(
    size: float,
    thickness: float,
    amp: float,
    freq: float,
    rng: np.random.Generator,
    grid: int = 38,
) -> trimesh.Trimesh:
    u = np.linspace(-size / 2.0, size / 2.0, grid)
    v = np.linspace(-size / 2.0, size / 2.0, grid)
    U, V = np.meshgrid(u, v, indexing="ij")
    p1, p2, p3 = rng.uniform(0, 2 * math.pi, size=3)
    Z = (
        amp * np.sin(freq * U + p1) * np.cos(freq * 0.85 * V + p2)
        + 0.45 * amp * np.sin(freq * 1.9 * (U + V) + p3)
        + 0.14 * amp * ((U / (size * 0.5)) ** 2 - (V / (size * 0.5)) ** 2)
    )
    top = np.stack([U, V, Z + thickness / 2.0], axis=-1).reshape(-1, 3)
    bot = np.stack([U, V, Z - thickness / 2.0], axis=-1).reshape(-1, 3)
    n = grid * grid
    verts = np.vstack([top, bot])
    faces = []

    def idx(i: int, j: int) -> int:
        return i * grid + j

    for i in range(grid - 1):
        for j in range(grid - 1):
            a, b, c, d = idx(i, j), idx(i + 1, j), idx(i + 1, j + 1), idx(i, j + 1)
            faces.append([a, b, c])
            faces.append([a, c, d])
            faces.append([n + a, n + c, n + b])
            faces.append([n + a, n + d, n + c])

    # Stitch boundary walls so sheet is watertight
    for i in range(grid - 1):
        for j, rev in [(0, False), (grid - 1, True)]:
            a, b = idx(i, j), idx(i + 1, j)
            if rev:
                faces.extend([[a, b, n + b], [a, n + b, n + a]])
            else:
                faces.extend([[a, n + b, b], [a, n + a, n + b]])
    for j in range(grid - 1):
        for i, rev in [(0, True), (grid - 1, False)]:
            a, b = idx(i, j), idx(i, j + 1)
            if rev:
                faces.extend([[a, b, n + b], [a, n + b, n + a]])
            else:
                faces.extend([[a, n + b, b], [a, n + a, n + b]])

    mesh = trimesh.Trimesh(vertices=verts, faces=np.asarray(faces), process=True)
    trimesh.repair.fix_normals(mesh)
    return mesh


def build_t04_nanosheets(params: Dict[str, Any], colors: Dict[str, str], seed: int = 42) -> trimesh.Scene:
    layers = int(params.get("layers", 4))
    size = float(params.get("size", 1.75))
    thickness = float(params.get("thickness", 0.032))
    amp = float(params.get("wrinkle_amp", 0.14))
    spacing = float(params.get("layer_spacing", 0.24))

    palette = ["#3A6EA5", "#4D8B9C", "#5E9B8A", "#2C5278"]
    rng = np.random.default_rng(seed)
    scene = trimesh.Scene()
    for k in range(layers):
        sh = _make_wrinkled_sheet(size, thickness, amp, freq=2.6 + 0.25 * k, rng=rng)
        yaw = rng.uniform(-0.32, 0.32)
        tilt = rng.uniform(-0.08, 0.08)
        T = trimesh.transformations.euler_matrix(tilt, -tilt * 0.6, yaw)
        T[:3, 3] = [rng.uniform(-0.08, 0.08), rng.uniform(-0.08, 0.08), (k - (layers - 1) / 2.0) * spacing]
        sh.apply_transform(T)
        name = f"nanosheet_{k}"
        scene.add_geometry(
            _make_pbr_mesh(sh, name, palette[k % len(palette)], metallic=0.35, roughness=0.32, alpha=0.92),
            node_name=name,
            geom_name=name,
        )
    return scene


def build_t05_interface(params: Dict[str, Any], colors: Dict[str, str], seed: int = 42) -> trimesh.Scene:
    sub_size = params.get("substrate_size", [2.2, 1.5, 0.28])
    p_rad = float(params.get("particle_radius", 0.45))
    elec_h = float(params.get("electrolyte_height", 0.72))
    ion_count = int(params.get("ion_count", 7))

    c_sub = colors.get(params.get("substrate_color_key", "substrate"), "#5C677D")
    c_part = colors.get(params.get("particle_color_key", "core_material"), "#C95B3C")
    c_shell = colors.get(params.get("shell_color_key", "carbon_shell"), "#3D5A80")
    c_ion = colors.get(params.get("ion_color_key", "li_ion"), "#E6A817")
    c_elec = colors.get(params.get("electrolyte_color_key", "electrolyte"), "#A8D5E5")

    scene = trimesh.Scene()
    # Electrode substrate slab
    sub = trimesh.creation.box(extents=sub_size)
    sub.apply_translation([0.0, 0.0, sub_size[2] / 2.0])
    scene.add_geometry(
        _make_pbr_mesh(sub, "electrode_substrate", c_sub, metallic=0.65, roughness=0.35, alpha=1.0),
        node_name="electrode_substrate",
        geom_name="electrode_substrate",
    )

    # Active core-shell particle sitting on substrate
    z_base = sub_size[2]
    core = trimesh.creation.icosphere(subdivisions=3, radius=p_rad * 0.68)
    core.apply_translation([0.0, 0.0, z_base + p_rad * 0.85])
    scene.add_geometry(
        _make_pbr_mesh(core, "active_core", c_part, metallic=0.22, roughness=0.40, alpha=1.0),
        node_name="active_core",
        geom_name="active_core",
    )
    shell = _shell_cutaway_sdf(p_rad * 0.70, p_rad, cut_octant=True, res=48, extent=p_rad + 0.1)
    shell.apply_translation([0.0, 0.0, z_base + p_rad * 0.85])
    scene.add_geometry(
        _make_pbr_mesh(shell, "active_shell", c_shell, metallic=0.1, roughness=0.48, alpha=1.0),
        node_name="active_shell",
        geom_name="active_shell",
    )

    # SEI reaction front ring/patches around contact perimeter
    sei = trimesh.creation.annulus(r_min=p_rad * 0.62, r_max=p_rad * 1.15, height=0.06, sections=48)
    sei.apply_translation([0.0, 0.0, z_base + 0.03])
    scene.add_geometry(
        _make_pbr_mesh(sei, "sei_reaction_front", "#67B99A", metallic=0.05, roughness=0.42, alpha=1.0),
        node_name="sei_reaction_front",
        geom_name="sei_reaction_front",
    )

    # Translucent electrolyte layer with gentle organic surface ripples
    gx, gy = 26, 20
    ux = np.linspace(-sub_size[0] * 0.48, sub_size[0] * 0.48, gx)
    vy = np.linspace(-sub_size[1] * 0.48, sub_size[1] * 0.48, gy)
    UX, VY = np.meshgrid(ux, vy, indexing="ij")
    z_bot = z_base + 0.015
    z_top = z_base + elec_h + 0.035 * np.sin(3.4 * UX) * np.cos(3.0 * VY) + 0.02 * np.cos(5.2 * (UX - VY))
    top_v = np.stack([UX, VY, z_top], axis=-1).reshape(-1, 3)
    bot_v = np.stack([UX, VY, np.full_like(UX, z_bot)], axis=-1).reshape(-1, 3)
    n_e = gx * gy
    e_verts = np.vstack([top_v, bot_v])
    e_faces = []
    for i in range(gx - 1):
        for j in range(gy - 1):
            a, b, c, d = i * gy + j, (i + 1) * gy + j, (i + 1) * gy + j + 1, i * gy + j + 1
            e_faces.extend([[a, b, c], [a, c, d], [n_e + a, n_e + c, n_e + b], [n_e + a, n_e + d, n_e + c]])
    for i in range(gx - 1):
        for j, rev in [(0, False), (gy - 1, True)]:
            a, b = i * gy + j, (i + 1) * gy + j
            e_faces.extend([[a, b, n_e + b], [a, n_e + b, n_e + a]] if rev else [[a, n_e + b, b], [a, n_e + a, n_e + b]])
    for j in range(gy - 1):
        for i, rev in [(0, True), (gx - 1, False)]:
            a, b = i * gy + j, i * gy + j + 1
            e_faces.extend([[a, b, n_e + b], [a, n_e + b, n_e + a]] if rev else [[a, n_e + b, b], [a, n_e + a, n_e + b]])
    elec = trimesh.Trimesh(vertices=e_verts, faces=np.asarray(e_faces), process=True)
    trimesh.repair.fix_normals(elec)
    scene.add_geometry(
        _make_pbr_mesh(elec, "electrolyte_phase", c_elec, metallic=0.0, roughness=0.03, alpha=0.22),
        node_name="electrolyte_phase",
        geom_name="electrolyte_phase",
    )

    # Li+ migrating ions (deterministic flux positions, first ion matches anchor [0.25, -0.20, 0.92])
    ion_coords = [
        [0.25, -0.20, 0.92],
        [-0.38, -0.28, 1.08],
        [0.52, 0.14, 1.04],
        [-0.12, 0.30, 0.98],
        [-0.64, 0.08, 0.72],
        [0.66, -0.32, 0.68],
        [0.06, -0.44, 0.80],
    ][: max(1, ion_count)]
    ion_meshes = []
    for xyz in ion_coords:
        s = trimesh.creation.icosphere(subdivisions=3, radius=0.082)
        s.apply_translation(xyz)
        ion_meshes.append(s)
    ions_combined = trimesh.util.concatenate(ion_meshes)
    scene.add_geometry(
        _make_pbr_mesh(ions_combined, "li_ions", c_ion, metallic=0.35, roughness=0.16, alpha=1.0),
        node_name="li_ions",
        geom_name="li_ions",
    )
    return scene


def build_t06_crystal_cif(cif_path: Path, params: Dict[str, Any]) -> Tuple[trimesh.Scene, Dict[str, Any]]:
    """Build a data_derived LiF 2x2x2 supercell from CIF with one explicit Li vacancy defect."""
    atoms = ase_read(str(cif_path))
    supercell_rep = tuple(params.get("supercell", [2, 2, 2]))
    sc = atoms.repeat(supercell_rep)
    positions = sc.get_positions()
    symbols = sc.get_chemical_symbols()
    cell = sc.get_cell().array

    # Center cell around origin and scale Angstrom -> scene units (~1.8 width)
    center = np.mean(positions, axis=0)
    scale = 1.6 / float(np.max(np.linalg.norm(cell, axis=1)))
    pos_scaled = (positions - center) * scale

    # Choose one central Li atom to convert into an explicit Li-vacancy defect
    li_indices = [i for i, sym in enumerate(symbols) if sym == "Li"]
    vac_idx = min(li_indices, key=lambda i: float(np.linalg.norm(pos_scaled[i])))
    vac_pos = pos_scaled[vac_idx]

    li_meshes, f_meshes, bond_meshes = [], [], []
    for i, (sym, p) in enumerate(zip(symbols, pos_scaled)):
        if i == vac_idx:
            continue
        rad = 0.085 if sym == "Li" else 0.118
        sp = trimesh.creation.icosphere(subdivisions=2, radius=rad)
        sp.apply_translation(p)
        if sym == "Li":
            li_meshes.append(sp)
        else:
            f_meshes.append(sp)

    # Nearest-neighbor bonds (< 2.15 A in LiF where a/2 = 2.0135 A)
    cutoff = 2.15 * scale
    for i in range(len(pos_scaled)):
        if i == vac_idx:
            continue
        for j in range(i + 1, len(pos_scaled)):
            if j == vac_idx or symbols[i] == symbols[j]:
                continue
            vec = pos_scaled[j] - pos_scaled[i]
            dist = float(np.linalg.norm(vec))
            if 1e-4 < dist < cutoff:
                cyl = trimesh.creation.cylinder(radius=0.022, height=dist, sections=10)
                mid = 0.5 * (pos_scaled[i] + pos_scaled[j])
                z_axis = np.array([0.0, 0.0, 1.0])
                direction = vec / dist
                rot = trimesh.geometry.align_vectors(z_axis, direction)
                cyl.apply_transform(rot)
                cyl.apply_translation(mid)
                bond_meshes.append(cyl)

    # Unit-cell wireframe bounding edges
    corners_frac = np.array(
        [[i, j, k] for i in (0, 1) for j in (0, 1) for k in (0, 1)], dtype=np.float64
    )
    corners = (corners_frac @ cell - center) * scale
    edge_pairs = [
        (0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3),
        (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7),
    ]
    frame_meshes = []
    for a, b in edge_pairs:
        vec = corners[b] - corners[a]
        dist = float(np.linalg.norm(vec))
        cyl = trimesh.creation.cylinder(radius=0.012, height=dist, sections=8)
        cyl.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], vec / dist))
        cyl.apply_translation(0.5 * (corners[a] + corners[b]))
        frame_meshes.append(cyl)

    # Explicit vacancy marker sphere (translucent red-orange halo)
    vac_halo = trimesh.creation.icosphere(subdivisions=3, radius=0.145)
    vac_halo.apply_translation(vac_pos)

    scene = trimesh.Scene()
    scene.add_geometry(
        _make_pbr_mesh(trimesh.util.concatenate(li_meshes), "Li_atoms", "#7B61FF", metallic=0.15, roughness=0.25),
        node_name="Li_atoms",
        geom_name="Li_atoms",
    )
    scene.add_geometry(
        _make_pbr_mesh(trimesh.util.concatenate(f_meshes), "F_atoms", "#3BB273", metallic=0.1, roughness=0.28),
        node_name="F_atoms",
        geom_name="F_atoms",
    )
    scene.add_geometry(
        _make_pbr_mesh(trimesh.util.concatenate(bond_meshes), "LiF_bonds", "#CBD5E1", metallic=0.3, roughness=0.35),
        node_name="LiF_bonds",
        geom_name="LiF_bonds",
    )
    scene.add_geometry(
        _make_pbr_mesh(trimesh.util.concatenate(frame_meshes), "unit_cell_box", "#334155", metallic=0.5, roughness=0.4),
        node_name="unit_cell_box",
        geom_name="unit_cell_box",
    )
    scene.add_geometry(
        _make_pbr_mesh(vac_halo, "Li_vacancy_defect", "#E63946", metallic=0.0, roughness=0.18, alpha=0.45),
        node_name="Li_vacancy_defect",
        geom_name="Li_vacancy_defect",
    )

    meta = {
        "cif_file": str(cif_path),
        "formula": sc.get_chemical_formula(),
        "lattice_a_angstrom": round(float(atoms.cell.lengths()[0]), 4),
        "total_atoms_before_defect": len(symbols),
        "vacancy_index": vac_idx,
        "vacancy_local_3d": [round(float(x), 4) for x in vac_pos],
    }
    return scene, meta


def export_glb(scene: trimesh.Scene, out_path: Path) -> Dict[str, Any]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    y_up = _z_up_to_gltf_y_up(scene)
    y_up.export(str(out_path))
    n_verts = sum(len(g.vertices) for g in scene.geometry.values())
    n_faces = sum(len(g.faces) for g in scene.geometry.values())
    return {
        "path": str(out_path),
        "size_kb": round(out_path.stat().st_size / 1024.0, 2),
        "parts": list(scene.geometry.keys()),
        "vertices": int(n_verts),
        "faces": int(n_faces),
    }


def generate_case_glb(
    case_id: str,
    out_glb: Path,
    params: Dict[str, Any] | None = None,
    colors: Dict[str, str] | None = None,
    seed: int = 42,
    cif_path: Path | None = None,
) -> Dict[str, Any]:
    params = params or {}
    colors = colors or {}
    extra: Dict[str, Any] = {}
    if case_id == "T01":
        sc = build_t01_beaker(params, colors)
    elif case_id == "T02":
        sc = build_t02_coreshell(params, colors)
    elif case_id == "T03":
        sc = build_t03_porous(params, colors, seed=seed)
    elif case_id == "T04":
        sc = build_t04_nanosheets(params, colors, seed=seed)
    elif case_id == "T05":
        sc = build_t05_interface(params, colors, seed=seed)
    elif case_id == "T06":
        if cif_path is None:
            cif_path = Path(__file__).resolve().parents[1] / "figure_ir" / "data" / "lif_rocksalt.cif"
        sc, extra = build_t06_crystal_cif(cif_path, params)
    else:
        raise ValueError(f"Unknown case_id: {case_id}")
    info = export_glb(sc, out_glb)
    info.update(extra)
    return info
