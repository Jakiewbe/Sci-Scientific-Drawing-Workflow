"""Extension Mode (API 1.0): Planar n-i-p Perovskite QD Solar Cell & alpha-CsPbI3 Octahedral Lattice.

Supports two deterministic modes via `params["mode"]`:
  - `device_stack`: Two-layer Glass/ITO substrate, SnO2 ETL, dense 2-layer packed cubic CsPbI3 QD nanocrystal film,
    Spiro-OMeTAD HTL, patterned brushed-Au busbar + 3 parallel finger contacts, and 3 sinusoidal 3D photon waves.
  - `perovskite_crystal`: 2x2x2 corner-sharing [PbI6]4- octahedral network with Pb2+ cores, I- vertices, central Cs+
    A-site cation, and cubic Pm-3m unit-cell wireframe.

Pure deterministic Python Mesh (`numpy + trimesh + math` only) with matching 2D `svg_primitives`.
"""
from __future__ import annotations

import math
import numpy as np
import trimesh


def _make_box(center: tuple[float, float, float], size: tuple[float, float, float], rot_xyz: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> trimesh.Trimesh:
    m = trimesh.creation.box(extents=list(size))
    if any(abs(a) > 1e-6 for a in rot_xyz):
        tf = trimesh.transformations.euler_matrix(rot_xyz[0], rot_xyz[1], rot_xyz[2], axes="sxyz")
        m.apply_transform(tf)
    m.apply_translation(list(center))
    return m


def _make_cyl_segment(p0: np.ndarray, p1: np.ndarray, radius: float, sections: int = 12) -> trimesh.Trimesh:
    v = p1 - p0
    d = float(np.linalg.norm(v))
    cyl = trimesh.creation.cylinder(radius=radius, height=max(1e-5, d), sections=sections)
    cyl.apply_transform(trimesh.geometry.align_vectors([0.0, 0.0, 1.0], v / max(1e-6, d)))
    cyl.apply_translation(0.5 * (p0 + p1))
    return cyl


def _make_photon_arrow(x_off: float, y_off: float, z_start: float, z_tip: float) -> trimesh.Trimesh:
    tip_h = 0.16
    wave_end = z_tip - tip_h * 0.85
    n_pts = 28
    pts = []
    for i in range(n_pts):
        t = i / float(n_pts - 1)
        zz = z_start + t * (wave_end - z_start)
        env = min(1.0, (1.0 - t) * 4.5)
        amp = 0.068 * math.sin(t * 2.25 * 2.0 * math.pi) * env
        pts.append(np.array([x_off + amp * 0.78, y_off + amp * 0.62, zz], dtype=np.float64))
    segs = [_make_cyl_segment(pts[i], pts[i + 1], 0.022, sections=10) for i in range(len(pts) - 1)]
    cone = trimesh.creation.cone(radius=0.064, height=tip_h, sections=16)
    cone.apply_translation([x_off, y_off, z_tip - tip_h])
    segs.append(cone)
    return trimesh.util.concatenate(segs)


def _build_device_stack(seed: int) -> dict:
    rng = np.random.default_rng(seed)
    W, D = 2.15, 1.78

    glass = _make_box((0.0, 0.0, -0.96), (W, D, 0.22))
    ito = _make_box((0.0, 0.0, -0.82), (W * 0.99, D * 0.99, 0.042))
    sno2 = _make_box((0.0, 0.0, -0.46), (W * 0.97, D * 0.97, 0.105))

    qd_a_list, qd_b_list = [], []
    nx, ny = 7, 6
    cube_sz = 0.205
    for iz, z_off in enumerate((-0.02, 0.165)):
        for ix in range(nx):
            ux = (ix / float(nx - 1) - 0.5) * (W * 0.84)
            for iy in range(ny):
                uy = (iy / float(ny - 1) - 0.5) * (D * 0.82)
                jx = float(rng.uniform(-0.014, 0.014))
                jy = float(rng.uniform(-0.014, 0.014))
                jz = float(rng.uniform(-0.006, 0.006))
                s_jit = cube_sz * float(rng.uniform(0.93, 1.04))
                rot = (float(rng.uniform(-0.05, 0.05)), float(rng.uniform(-0.05, 0.05)), float(rng.uniform(-0.11, 0.11)))
                cube = _make_box((ux + jx, uy + jy, z_off + jz), (s_jit, s_jit, s_jit * 0.88), rot)
                if (ix + iy + iz) % 2 == 0:
                    qd_a_list.append(cube)
                else:
                    qd_b_list.append(cube)

    spiro = _make_box((0.0, 0.0, 0.56), (W * 0.97, D * 0.97, 0.105))

    z_au, au_h = 0.84, 0.062
    au_parts = [_make_box((-W * 0.34, 0.0, z_au), (0.32, D * 0.85, au_h))]
    for fy in (-0.52, 0.0, 0.52):
        au_parts.append(_make_box((0.12, fy, z_au), (W * 0.66, 0.19, au_h)))
    au_mesh = trimesh.util.concatenate(au_parts)

    photons = trimesh.util.concatenate([
        _make_photon_arrow(px, py, -1.94, -1.16)
        for px, py in ((-0.28, -0.58), (0.14, -0.52), (0.56, -0.46))
    ])

    svg_prims = [
        {"type": "rect", "x": 0.18, "y": 0.72, "w": 0.64, "h": 0.10, "rx": 0.01, "fill_key": "ito_glass", "stroke_key": "sno2_etl", "stroke_width_mm": 0.22, "opacity": 0.45},
        {"type": "rect", "x": 0.18, "y": 0.67, "w": 0.64, "h": 0.04, "fill_key": "ito_glass", "stroke_key": "none", "opacity": 0.85},
        {"type": "rect", "x": 0.20, "y": 0.54, "w": 0.60, "h": 0.09, "rx": 0.01, "fill_key": "sno2_etl", "stroke_key": "none"},
        {"type": "rect", "x": 0.20, "y": 0.34, "w": 0.60, "h": 0.16, "rx": 0.01, "fill_key": "perovskite_qd", "stroke_key": "none"},
        {"type": "rect", "x": 0.20, "y": 0.22, "w": 0.60, "h": 0.09, "rx": 0.01, "fill_key": "spiro_htl", "stroke_key": "none"},
        {"type": "rect", "x": 0.24, "y": 0.12, "w": 0.52, "h": 0.06, "rx": 0.01, "fill_key": "gold_metal", "stroke_key": "none"},
    ]

    return {
        "parts": [
            {"name": "optical_glass", "mesh": glass, "color_key": "ito_glass", "metallic": 0.0, "roughness": 0.05, "alpha": 0.42, "is_transparent": True},
            {"name": "ito_film", "mesh": ito, "color_key": "ito_glass", "metallic": 0.18, "roughness": 0.20, "alpha": 0.74, "is_transparent": True},
            {"name": "sno2_etl", "mesh": sno2, "color_key": "sno2_etl", "metallic": 0.06, "roughness": 0.28, "alpha": 1.0, "is_transparent": False},
            {"name": "cspbi3_qd_a", "mesh": trimesh.util.concatenate(qd_a_list), "color_key": "perovskite_qd", "metallic": 0.06, "roughness": 0.20, "alpha": 1.0, "is_transparent": False},
            {"name": "cspbi3_qd_b", "mesh": trimesh.util.concatenate(qd_b_list), "color_key": "perovskite_qd", "metallic": 0.04, "roughness": 0.28, "alpha": 1.0, "is_transparent": False},
            {"name": "spiro_htl", "mesh": spiro, "color_key": "spiro_htl", "metallic": 0.0, "roughness": 0.38, "alpha": 1.0, "is_transparent": False},
            {"name": "au_electrode", "mesh": au_mesh, "color_key": "gold_metal", "metallic": 0.88, "roughness": 0.24, "alpha": 1.0, "is_transparent": False},
            {"name": "photon_waves", "mesh": photons, "color_key": "gold_metal", "metallic": 0.15, "roughness": 0.22, "alpha": 1.0, "is_transparent": False},
        ],
        "svg_primitives": svg_prims,
        "anchors": {
            "anc_au": [0.46, 0.15],
            "anc_spiro": [0.35, 0.26],
            "anc_qd": [0.35, 0.42],
            "anc_sno2": [0.35, 0.58],
            "anc_ito": [0.35, 0.69],
            "anc_glass": [0.35, 0.77],
        },
    }


def _build_perovskite_crystal() -> dict:
    a = 0.90
    half = a * 0.5
    oct_meshes, strut_meshes, pb_meshes, i_meshes, cell_meshes = [], [], [], [], []
    pb_centers = []
    i_seen: dict[tuple[float, float, float], np.ndarray] = {}

    faces_idx = np.array([
        [0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4],
        [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5],
    ], dtype=np.int64)
    edge_idx = [
        (0, 2), (2, 1), (1, 3), (3, 0),
        (0, 4), (1, 4), (2, 4), (3, 4),
        (0, 5), (1, 5), (2, 5), (3, 5),
    ]

    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                cx, cy, cz = sx * half, sy * half, sz * half
                pb_centers.append(np.array([cx, cy, cz], dtype=np.float64))
                verts = np.array([
                    [cx + half, cy, cz],
                    [cx - half, cy, cz],
                    [cx, cy + half, cz],
                    [cx, cy - half, cz],
                    [cx, cy, cz + half],
                    [cx, cy, cz - half],
                ], dtype=np.float64)
                oct_m = trimesh.Trimesh(vertices=verts, faces=faces_idx, process=False)
                trimesh.repair.fix_normals(oct_m)
                oct_meshes.append(oct_m)
                for v_pt in verts:
                    key = (round(float(v_pt[0]), 3), round(float(v_pt[1]), 3), round(float(v_pt[2]), 3))
                    i_seen[key] = v_pt
                for e0, e1 in edge_idx:
                    strut_meshes.append(_make_cyl_segment(verts[e0], verts[e1], 0.013, sections=8))

    for pc in pb_centers:
        sp = trimesh.creation.icosphere(subdivisions=2, radius=0.12)
        sp.apply_translation(pc)
        pb_meshes.append(sp)

    for ip in i_seen.values():
        sp = trimesh.creation.icosphere(subdivisions=2, radius=0.080)
        sp.apply_translation(ip)
        i_meshes.append(sp)

    cs_sp = trimesh.creation.icosphere(subdivisions=3, radius=0.235)

    for i in range(len(pb_centers)):
        for j in range(i + 1, len(pb_centers)):
            if abs(float(np.linalg.norm(pb_centers[i] - pb_centers[j])) - a) < 0.05:
                cell_meshes.append(_make_cyl_segment(pb_centers[i], pb_centers[j], 0.008, sections=6))

    svg_prims = [
        {"type": "polygon", "points": [[0.50, 0.16], [0.80, 0.50], [0.50, 0.84], [0.20, 0.50]], "fill_key": "octahedron_teal", "stroke_key": "ink", "stroke_width_mm": 0.30, "opacity": 0.45},
        {"type": "circle", "cx": 0.50, "cy": 0.50, "r": 0.11, "fill_key": "gold_metal", "stroke_key": "ink", "stroke_width_mm": 0.18},
        {"type": "circle", "cx": 0.50, "cy": 0.16, "r": 0.05, "fill_key": "halide_violet", "stroke_key": "ink", "stroke_width_mm": 0.15},
        {"type": "circle", "cx": 0.80, "cy": 0.50, "r": 0.05, "fill_key": "halide_violet", "stroke_key": "ink", "stroke_width_mm": 0.15},
        {"type": "circle", "cx": 0.50, "cy": 0.84, "r": 0.05, "fill_key": "halide_violet", "stroke_key": "ink", "stroke_width_mm": 0.15},
        {"type": "circle", "cx": 0.20, "cy": 0.50, "r": 0.05, "fill_key": "halide_violet", "stroke_key": "ink", "stroke_width_mm": 0.15},
    ]

    return {
        "parts": [
            {"name": "pbi6_octahedra", "mesh": trimesh.util.concatenate(oct_meshes), "color_key": "octahedron_teal", "metallic": 0.02, "roughness": 0.15, "alpha": 0.48, "is_transparent": True},
            {"name": "pbi6_struts", "mesh": trimesh.util.concatenate(strut_meshes), "color_key": "spiro_htl", "metallic": 0.48, "roughness": 0.24, "alpha": 1.0, "is_transparent": False},
            {"name": "pb_cores", "mesh": trimesh.util.concatenate(pb_meshes), "color_key": "spiro_htl", "metallic": 0.80, "roughness": 0.20, "alpha": 1.0, "is_transparent": False},
            {"name": "i_halides", "mesh": trimesh.util.concatenate(i_meshes), "color_key": "halide_violet", "metallic": 0.08, "roughness": 0.22, "alpha": 1.0, "is_transparent": False},
            {"name": "cs_cation", "mesh": cs_sp, "color_key": "gold_metal", "metallic": 0.84, "roughness": 0.20, "alpha": 1.0, "is_transparent": False},
            {"name": "unit_cell_cage", "mesh": trimesh.util.concatenate(cell_meshes), "color_key": "ito_glass", "metallic": 0.25, "roughness": 0.35, "alpha": 1.0, "is_transparent": False},
        ],
        "svg_primitives": svg_prims,
        "preserve_aspect": True,
        "anchors": {
            "anc_oct": [0.64, 0.28],
            "anc_pb": [0.66, 0.38],
            "anc_cs": [0.50, 0.50],
            "anc_i": [0.50, 0.84],
        },
    }


def build(params: dict, rng) -> dict:
    mode = str((params or {}).get("mode", "device_stack")).lower()
    if mode == "perovskite_crystal":
        return _build_perovskite_crystal()
    seed = int(rng.integers(0, 1_000_000)) if hasattr(rng, "integers") else 2026
    return _build_device_stack(seed)
