"""Extension Mode (API 1.0): Stylized-Matte 3D Single-Atom Ni-N4/C Graphene Active Site & CO2RR Trajectory.

Builds an authentic crystallographic hexagonal graphene nanoflake with a central
divacancy (V2) coordinated by 4 N atoms and a central Ni single atom (d(Ni-N)/d(C-C) = 1.323,
matching DFT Ni-N4/C geometry), carrying the adsorbed *COOH rate-determining intermediate,
flanked by approaching linear CO2 (O=C=O double bonds) and desorbing CO (C≡O triple bond)
with delicate curved 3D bead trajectories.

Designed for `lookdev.preset: "stylized_matte"` (Nature minimalist restrained 3D register).
Pure deterministic Python Mesh (`numpy + trimesh + math` only).
"""
from __future__ import annotations

import math
import numpy as np
import trimesh


def _make_sphere(center: tuple[float, float, float], radius: float, sub: int = 3) -> trimesh.Trimesh:
    m = trimesh.creation.icosphere(subdivisions=sub, radius=radius)
    m.apply_translation(list(center))
    return m


def _make_cyl(p0: np.ndarray, p1: np.ndarray, radius: float, sections: int = 12) -> trimesh.Trimesh:
    v = p1 - p0
    d = float(np.linalg.norm(v))
    cyl = trimesh.creation.cylinder(radius=radius, height=max(1e-5, d), sections=sections)
    cyl.apply_transform(trimesh.geometry.align_vectors([0.0, 0.0, 1.0], v / max(1e-6, d)))
    cyl.apply_translation(0.5 * (p0 + p1))
    return cyl


def _make_multi_bond(p0: np.ndarray, p1: np.ndarray, order: int, radius: float, offset: float) -> list[trimesh.Trimesh]:
    v = p1 - p0
    d = float(np.linalg.norm(v))
    u = v / max(1e-6, d)
    ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    if abs(float(np.dot(u, ref))) > 0.92:
        ref = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    n1 = np.cross(u, ref)
    n1 /= max(1e-6, float(np.linalg.norm(n1)))
    if order == 1:
        return [_make_cyl(p0, p1, radius)]
    if order == 2:
        return [
            _make_cyl(p0 + n1 * offset, p1 + n1 * offset, radius),
            _make_cyl(p0 - n1 * offset, p1 - n1 * offset, radius),
        ]
    n2 = np.cross(u, n1)
    n2 /= max(1e-6, float(np.linalg.norm(n2)))
    pts = [
        n1 * offset,
        (-0.5 * n1 + 0.8660254 * n2) * offset,
        (-0.5 * n1 - 0.8660254 * n2) * offset,
    ]
    return [_make_cyl(p0 + o, p1 + o, radius) for o in pts]


def _make_dashed_rod(p0: np.ndarray, p1: np.ndarray, radius: float, n_dashes: int = 3) -> list[trimesh.Trimesh]:
    segs: list[trimesh.Trimesh] = []
    for i in range(n_dashes):
        t0 = 0.14 + (0.72 / n_dashes) * i
        t1 = t0 + (0.44 / n_dashes)
        segs.append(_make_cyl(p0 + (p1 - p0) * t0, p0 + (p1 - p0) * t1, radius, sections=10))
    return segs


def _build_graphene_mn4(a_cc: float = 0.28, r_flake: float = 1.62) -> tuple[list[np.ndarray], list[np.ndarray], list[tuple[np.ndarray, np.ndarray]]]:
    """Generate clean closed-ring hexagonal graphene nanoflake with exact V2 divacancy N4 pocket."""
    v1 = np.array([math.sqrt(3.0) * a_cc, 0.0, 0.0], dtype=np.float64)
    v2 = np.array([0.5 * math.sqrt(3.0) * a_cc, 1.5 * a_cc, 0.0], dtype=np.float64)
    shift = np.array([0.0, -0.5 * a_cc, 0.0], dtype=np.float64)

    raw_pts: list[np.ndarray] = []
    for i in range(-8, 9):
        for j in range(-8, 9):
            base = i * v1 + j * v2 + shift
            for sub in (np.array([0.0, 0.0, 0.0]), np.array([0.0, a_cc, 0.0])):
                pt = base + sub
                r = float(np.hypot(pt[0], pt[1]))
                if a_cc * 0.75 < r <= r_flake:
                    raw_pts.append(pt)

    # Iteratively prune 1-coordinated dangling edge stubs so outer boundary consists of clean closed rings
    pts = list(raw_pts)
    for _ in range(4):
        adj: list[list[int]] = [[] for _ in range(len(pts))]
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                if float(np.linalg.norm(pts[i] - pts[j])) < a_cc * 1.18:
                    adj[i].append(j)
                    adj[j].append(i)
        keep = [i for i in range(len(pts)) if len(adj[i]) >= 2]
        if len(keep) == len(pts):
            break
        pts = [pts[i] for i in keep]

    # Identify exact 4 divacancy N atoms (closest 4 atoms to origin, dist ≈ 1.323 * a_cc)
    dists = sorted([(float(np.hypot(p[0], p[1])), idx) for idx, p in enumerate(pts)])
    n_indices = {idx for _, idx in dists[:4]}

    n_pts = [pts[i] for i in range(len(pts)) if i in n_indices]
    c_pts = [pts[i] for i in range(len(pts)) if i not in n_indices]
    bonds: list[tuple[np.ndarray, np.ndarray]] = []
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            if float(np.linalg.norm(pts[i] - pts[j])) < a_cc * 1.18:
                bonds.append((pts[i], pts[j]))
    return c_pts, n_pts, bonds


def build(params: dict, rng: np.random.Generator) -> dict:
    a_cc = float(params.get("a_cc", 0.28))
    r_flake = float(params.get("r_flake", 1.62))
    c_pts, n_pts, cc_bonds = _build_graphene_mn4(a_cc=a_cc, r_flake=r_flake)

    ni_pt = np.array([0.0, 0.0, 0.05], dtype=np.float64)

    # Hero *COOH intermediate on central Ni
    c_ads = np.array([0.0, 0.0, 0.48], dtype=np.float64)
    o_carb = np.array([-0.28, -0.05, 0.72], dtype=np.float64)
    o_hydr = np.array([0.29, 0.05, 0.67], dtype=np.float64)
    h_ads = np.array([0.49, 0.08, 0.87], dtype=np.float64)

    # Flanking incoming CO2 (left-upper) & desorbing CO (right-upper)
    co2_c = np.array([-1.16, -0.14, 1.06], dtype=np.float64)
    co2_dir = np.array([0.88, 0.10, -0.46], dtype=np.float64)
    co2_dir /= float(np.linalg.norm(co2_dir))
    co2_o1 = co2_c - co2_dir * 0.34
    co2_o2 = co2_c + co2_dir * 0.34

    co_c = np.array([1.14, 0.10, 1.02], dtype=np.float64)
    co_dir = np.array([0.42, 0.06, 0.90], dtype=np.float64)
    co_dir /= float(np.linalg.norm(co_dir))
    co_o = co_c + co_dir * 0.34

    # 1. Graphene C atoms (smooth-shaded sub=2 spheres keeping total faces < 55k) & sleek C-C/C-N covalent bonds
    c_meshes = [_make_sphere(tuple(p), 0.098, sub=2) for p in c_pts]
    bond_meshes = [_make_cyl(p0, p1, 0.032, sections=12) for p0, p1 in cc_bonds]

    # 2. 4 coordinating N atoms + Ni-N coordination bonds
    n_meshes = [_make_sphere(tuple(p), 0.132, sub=3) for p in n_pts]
    coord_meshes: list[trimesh.Trimesh] = []
    for np_pt in n_pts:
        coord_meshes.extend(_make_dashed_rod(ni_pt, np_pt, 0.034, n_dashes=3))

    # 3. Central Ni single atom
    ni_mesh = _make_sphere(tuple(ni_pt), 0.185, sub=3)

    # 4. Adsorbate & reactant/product C, O, H atoms + bonds
    ads_c_meshes = [
        _make_sphere(tuple(c_ads), 0.138, sub=3),
        _make_sphere(tuple(co2_c), 0.125, sub=3),
        _make_sphere(tuple(co_c), 0.125, sub=3),
    ]
    o_meshes = [
        _make_sphere(tuple(o_carb), 0.148, sub=3),
        _make_sphere(tuple(o_hydr), 0.148, sub=3),
        _make_sphere(tuple(co2_o1), 0.135, sub=3),
        _make_sphere(tuple(co2_o2), 0.135, sub=3),
        _make_sphere(tuple(co_o), 0.138, sub=3),
    ]
    h_meshes = [_make_sphere(tuple(h_ads), 0.098, sub=3)]

    mol_bond_meshes: list[trimesh.Trimesh] = []
    mol_bond_meshes.extend(_make_multi_bond(ni_pt, c_ads, 1, 0.042, 0.0))
    mol_bond_meshes.extend(_make_multi_bond(c_ads, o_carb, 2, 0.028, 0.036))
    mol_bond_meshes.extend(_make_multi_bond(c_ads, o_hydr, 1, 0.038, 0.0))
    mol_bond_meshes.extend(_make_multi_bond(o_hydr, h_ads, 1, 0.032, 0.0))
    mol_bond_meshes.extend(_make_multi_bond(co2_c, co2_o1, 2, 0.024, 0.032))
    mol_bond_meshes.extend(_make_multi_bond(co2_c, co2_o2, 2, 0.024, 0.032))
    mol_bond_meshes.extend(_make_multi_bond(co_c, co_o, 3, 0.020, 0.034))

    # 5. Subtle 3D curved trajectory beads (CO2 -> *COOH in warm amber, *COOH -> CO in slate)
    traj_in_meshes: list[trimesh.Trimesh] = []
    p_in0 = co2_c + np.array([0.28, 0.04, -0.14])
    p_in1 = np.array([-0.55, -0.06, 0.88])
    p_in2 = c_ads + np.array([-0.24, -0.03, 0.06])
    for k in range(6):
        t = (k + 0.5) / 6.0
        pt = (1 - t) ** 2 * p_in0 + 2 * (1 - t) * t * p_in1 + t ** 2 * p_in2
        traj_in_meshes.append(_make_sphere(tuple(pt), 0.028, sub=2))

    traj_out_meshes: list[trimesh.Trimesh] = []
    p_out0 = c_ads + np.array([0.28, 0.04, 0.24])
    p_out1 = np.array([0.74, 0.08, 1.04])
    p_out2 = co_c + np.array([-0.22, -0.02, -0.04])
    for k in range(6):
        t = (k + 0.5) / 6.0
        pt = (1 - t) ** 2 * p_out0 + 2 * (1 - t) * t * p_out1 + t ** 2 * p_out2
        traj_out_meshes.append(_make_sphere(tuple(pt), 0.028, sub=2))

    parts = [
        {"name": "graphene_bonds", "mesh": trimesh.util.concatenate(bond_meshes), "color_key": "ref_curve", "roughness": 0.34, "metallic": 0.18, "alpha": 1.0, "is_transparent": False},
        {"name": "graphene_c", "mesh": trimesh.util.concatenate(c_meshes), "color_key": "c_graphene", "roughness": 0.26, "metallic": 0.16, "alpha": 1.0, "is_transparent": False},
        {"name": "coord_bonds", "mesh": trimesh.util.concatenate(coord_meshes), "color_key": "ni_active", "roughness": 0.24, "metallic": 0.22, "alpha": 1.0, "is_transparent": False},
        {"name": "n_coord_atoms", "mesh": trimesh.util.concatenate(n_meshes), "color_key": "n_coord", "roughness": 0.20, "metallic": 0.08, "alpha": 1.0, "is_transparent": False},
        {"name": "ni_active_atom", "mesh": ni_mesh, "color_key": "ni_active", "roughness": 0.20, "metallic": 0.24, "alpha": 1.0, "is_transparent": False},
        {"name": "mol_bonds", "mesh": trimesh.util.concatenate(mol_bond_meshes), "color_key": "ref_curve", "roughness": 0.28, "metallic": 0.22, "alpha": 1.0, "is_transparent": False},
        {"name": "ads_c_atoms", "mesh": trimesh.util.concatenate(ads_c_meshes), "color_key": "c_graphene", "roughness": 0.20, "metallic": 0.12, "alpha": 1.0, "is_transparent": False},
        {"name": "o_atoms", "mesh": trimesh.util.concatenate(o_meshes), "color_key": "o_atom", "roughness": 0.18, "metallic": 0.06, "alpha": 1.0, "is_transparent": False},
        {"name": "h_atoms", "mesh": trimesh.util.concatenate(h_meshes), "color_key": "h_atom", "roughness": 0.20, "metallic": 0.02, "alpha": 1.0, "is_transparent": False},
        {"name": "traj_in", "mesh": trimesh.util.concatenate(traj_in_meshes), "color_key": "ni_active", "roughness": 0.24, "metallic": 0.35, "alpha": 1.0, "is_transparent": False},
        {"name": "traj_out", "mesh": trimesh.util.concatenate(traj_out_meshes), "color_key": "ref_curve", "roughness": 0.28, "metallic": 0.18, "alpha": 1.0, "is_transparent": False},
    ]

    # Clean 2D fallback primitives if rendered in vector_2d
    svg_primitives = [
        {"type": "circle", "cx": 0.50, "cy": 0.56, "r": 0.34, "fill_key": "h_atom", "stroke_key": "c_graphene", "stroke_width_mm": 0.35},
        {"type": "circle", "cx": 0.50, "cy": 0.56, "r": 0.07, "fill_key": "ni_active", "stroke_key": "c_graphene", "stroke_width_mm": 0.3},
    ]

    return {
        "parts": parts,
        "preserve_aspect": True,
        "svg_primitives": svg_primitives,
        "anchors": {
            "anc_co2": [0.22, 0.24],
            "anc_cooh": [0.50, 0.36],
            "anc_co": [0.80, 0.22],
            "anc_ni": [0.50, 0.62],
            "anc_graphene": [0.24, 0.78],
        },
    }
