"""Extension Mode (API 1.0): Targeted mRNA-LNP docking onto a curved endosomal lipid bilayer.

Pure deterministic Python Mesh generator (numpy + trimesh + math only) with matching
normalized 2D vector primitives (`svg_primitives`) and exact anchor coordinates.
"""
from __future__ import annotations

import math
import numpy as np
import trimesh


def _make_tube(points: np.ndarray, radius: float, sections: int = 10, caps: bool = True) -> trimesh.Trimesh:
    """Build a smooth closed-end tube along a 3D polyline."""
    segs = []
    for i in range(len(points) - 1):
        p0, p1 = points[i], points[i + 1]
        v = p1 - p0
        d = float(np.linalg.norm(v))
        if d <= 1e-6:
            continue
        cyl = trimesh.creation.cylinder(radius=radius, height=d * 1.12, sections=sections)
        cyl.apply_transform(trimesh.geometry.align_vectors([0.0, 0.0, 1.0], v / d))
        cyl.apply_translation(0.5 * (p0 + p1))
        segs.append(cyl)
    if caps:
        for idx in (0, -1):
            cap = trimesh.creation.icosphere(subdivisions=1, radius=radius)
            cap.apply_translation(points[idx])
            segs.append(cap)
    return trimesh.util.concatenate(segs)


def _octant_cut_sphere(r_out: float, r_in: float, n_u: int = 36, n_v: int = 24) -> trimesh.Trimesh:
    """Hollow spherical shell with clean front-right-upper octant cutaway (x>0, y<0, z>0)."""
    # Build shell via trimesh spheres + deterministic vertex filtering? Better: parametric 3/4 + cap
    # Use smooth icosphere shell minus octant by SDF marching? Avoid skimage import (keep whitelist minimal):
    # Construct analytical spherical shell patch over 3 quadrants + top-back octant via clean lofting,
    # OR build a rich multi-bead lipid vesicle cutaway (authentic LNP lipid monolayer/bilayer look!).
    beads = []
    golden = math.pi * (3.0 - math.sqrt(5.0))
    n_pts = 112
    bead_r = (r_out - r_in) * 0.60
    r_mid = 0.5 * (r_out + r_in)
    for i in range(n_pts):
        yf = 1.0 - (i / float(n_pts - 1)) * 2.0
        rf = math.sqrt(max(0.0, 1.0 - yf * yf))
        th = golden * i
        x = math.cos(th) * rf * r_mid
        y = math.sin(th) * rf * r_mid
        z = yf * r_mid
        # Cut open front-facing viewing octant (x > 0.02 and y < -0.02 and z > -0.18)
        if x > 0.02 and y < -0.02 and z > -0.18:
            continue
        sp = trimesh.creation.icosphere(subdivisions=1, radius=bead_r)
        sp.apply_translation([x, y, z])
        beads.append(sp)
    return trimesh.util.concatenate(beads)


def build(params: dict, rng: np.random.Generator) -> dict:
    lnp_r = float(params.get("lnp_radius", 0.66))
    lnp_z = float(params.get("lnp_z", 0.58))
    mem_w = float(params.get("membrane_width", 2.35))
    mem_d = float(params.get("membrane_depth", 1.15))

    # 1. Lipid nanoparticle outer amphiphilic shell (cut open to reveal coiled mRNA cargo)
    shell_mesh = _octant_cut_sphere(lnp_r, lnp_r * 0.72)
    shell_mesh.apply_translation([0.0, 0.0, lnp_z])

    # Inner translucent core cavity envelope
    inner_core = trimesh.creation.icosphere(subdivisions=3, radius=lnp_r * 0.64)
    inner_core.apply_translation([0.0, 0.0, lnp_z])

    # 2. Helical coiled mRNA strand inside the open LNP cavity
    t = np.linspace(0.0, 5.2 * math.pi, 72)
    helix_r = lnp_r * (0.28 + 0.14 * np.sin(0.6 * t))
    hx = helix_r * np.cos(t) + 0.06
    hy = helix_r * np.sin(t) - 0.06
    hz = lnp_z + np.linspace(-lnp_r * 0.38, lnp_r * 0.42, len(t))
    mrna_mesh = _make_tube(np.stack([hx, hy, hz], axis=1), radius=0.052, sections=10)

    # 3. Surface targeting ligands (PEG-GalNAc / antibody stubs around LNP corona)
    ligand_meshes = []
    golden = math.pi * (3.0 - math.sqrt(5.0))
    for i in range(18):
        yf = 1.0 - ((i + 0.5) / 18.0) * 2.0
        rf = math.sqrt(max(0.0, 1.0 - yf * yf))
        th = golden * i + 0.4
        nv = np.array([math.cos(th) * rf, math.sin(th) * rf, yf], dtype=np.float64)
        # Skip inside the cutaway window
        if nv[0] > 0.08 and nv[1] < -0.08 and nv[2] > -0.15:
            continue
        p0 = np.array([0.0, 0.0, lnp_z]) + nv * (lnp_r * 0.94)
        p1 = np.array([0.0, 0.0, lnp_z]) + nv * (lnp_r * 1.18)
        stem = _make_tube(np.vstack([p0, p1]), radius=0.022, sections=8)
        tip = trimesh.creation.icosphere(subdivisions=2, radius=0.048)
        tip.apply_translation(p1)
        ligand_meshes.extend([stem, tip])
    ligands_mesh = trimesh.util.concatenate(ligand_meshes)

    # 4. Gently curved undulating endosomal phospholipid bilayer below LNP
    nx, ny = 9, 4
    xs = np.linspace(-mem_w * 0.5, mem_w * 0.5, nx)
    ys = np.linspace(-mem_d * 0.5, mem_d * 0.5, ny)
    head_r = 0.082
    tail_r = 0.022
    z_base = -0.52
    bilayer_half = 0.165
    heads_list = []
    tails_list = []
    for ix, xx in enumerate(xs):
        for iy, yy in enumerate(ys):
            # Subtle indentation cup directly beneath the docking LNP
            r2 = float(xx * xx + yy * yy)
            cup = -0.14 * math.exp(-r2 / 0.55) + 0.05 * math.sin(1.8 * float(xx))
            zc = z_base + cup
            for leaflet in (1.0, -1.0):
                hc = trimesh.creation.icosphere(subdivisions=1, radius=head_r)
                hc.apply_translation([float(xx), float(yy), zc + leaflet * bilayer_half])
                heads_list.append(hc)
                for off_x in (-tail_r * 1.5, tail_r * 1.5):
                    p_top = np.array([float(xx) + off_x, float(yy), zc + leaflet * (bilayer_half - head_r * 0.5)])
                    p_mid = np.array([float(xx) + off_x * 1.25, float(yy) + 0.015 * leaflet, zc + leaflet * (bilayer_half * 0.48)])
                    p_end = np.array([float(xx) + off_x, float(yy), zc + leaflet * 0.02])
                    tails_list.append(_make_tube(np.vstack([p_top, p_mid, p_end]), radius=tail_r, sections=8, caps=False))

    # 5. Transmembrane docking receptor pocket embedded in the curved bilayer
    rec_pts = []
    for ang_deg in (-35.0, 35.0, 145.0, 215.0):
        a = math.radians(ang_deg)
        p0 = np.array([0.24 * math.cos(a), 0.24 * math.sin(a), z_base - 0.34])
        p1 = np.array([0.22 * math.cos(a), 0.22 * math.sin(a), z_base - 0.02])
        p2 = np.array([0.32 * math.cos(a), 0.32 * math.sin(a), z_base + 0.24])
        rec_pts.append(_make_tube(np.vstack([p0, p1, p2]), radius=0.048, sections=10))
    receptor_mesh = trimesh.util.concatenate(rec_pts)

    # Matching clean 2D vector primitives (normalized [0,1]^2) for vector_2d / 2.5d modality parity
    svg_prims = [
        # Soft membrane band & curved heads
        {"type": "ellipse", "cx": 0.50, "cy": 0.77, "rx": 0.42, "ry": 0.075, "fill_key": "membrane_tail", "stroke_key": "none", "opacity": 0.35},
    ]
    for k in range(9):
        u = 0.14 + k * (0.72 / 8.0)
        dip = 0.045 * math.exp(-((u - 0.50) ** 2) / 0.04)
        svg_prims.append({"type": "circle", "cx": round(u, 4), "cy": round(0.71 + dip, 4), "r": 0.028, "fill_key": "membrane_head", "stroke_key": "ink", "stroke_width_mm": 0.22})
        svg_prims.append({"type": "circle", "cx": round(u, 4), "cy": round(0.81 + dip, 4), "r": 0.028, "fill_key": "membrane_head", "stroke_key": "ink", "stroke_width_mm": 0.22})
    # Receptor arms
    svg_prims.extend([
        {"type": "line", "x1": 0.43, "y1": 0.84, "x2": 0.39, "y2": 0.66, "stroke_key": "receptor", "stroke_width_mm": 0.9},
        {"type": "line", "x1": 0.57, "y1": 0.84, "x2": 0.61, "y2": 0.66, "stroke_key": "receptor", "stroke_width_mm": 0.9},
        # LNP outer shell + core + coiled mRNA + ligands
        {"type": "circle", "cx": 0.50, "cy": 0.38, "r": 0.23, "fill_key": "lnp_lipid", "stroke_key": "ink", "stroke_width_mm": 0.35},
        {"type": "circle", "cx": 0.50, "cy": 0.38, "r": 0.16, "fill_key": "white", "stroke_key": "lnp_lipid", "stroke_width_mm": 0.25, "opacity": 0.82},
        {"type": "polyline", "points": [[0.42, 0.31], [0.56, 0.34], [0.43, 0.39], [0.57, 0.42], [0.45, 0.46]], "fill_key": "none", "stroke_key": "mrna_cargo", "stroke_width_mm": 0.85},
        {"type": "circle", "cx": 0.26, "cy": 0.32, "r": 0.022, "fill_key": "targeting_ligand", "stroke_key": "ink", "stroke_width_mm": 0.18},
        {"type": "circle", "cx": 0.74, "cy": 0.32, "r": 0.022, "fill_key": "targeting_ligand", "stroke_key": "ink", "stroke_width_mm": 0.18},
        {"type": "circle", "cx": 0.50, "cy": 0.13, "r": 0.022, "fill_key": "targeting_ligand", "stroke_key": "ink", "stroke_width_mm": 0.18},
    ])

    return {
        "parts": [
            {"name": "lnp_lipid_shell", "mesh": shell_mesh, "color_key": "lnp_lipid", "metallic": 0.04, "roughness": 0.32, "alpha": 1.0, "is_transparent": False},
            {"name": "lnp_inner_matrix", "mesh": inner_core, "color_key": "lnp_lipid", "metallic": 0.0, "roughness": 0.18, "alpha": 0.28, "is_transparent": True},
            {"name": "mrna_helix", "mesh": mrna_mesh, "color_key": "mrna_cargo", "metallic": 0.08, "roughness": 0.28, "alpha": 1.0, "is_transparent": False},
            {"name": "targeting_ligands", "mesh": ligands_mesh, "color_key": "targeting_ligand", "metallic": 0.12, "roughness": 0.30, "alpha": 1.0, "is_transparent": False},
            {"name": "endosomal_heads", "mesh": trimesh.util.concatenate(heads_list), "color_key": "membrane_head", "metallic": 0.04, "roughness": 0.28, "alpha": 1.0, "is_transparent": False},
            {"name": "endosomal_tails", "mesh": trimesh.util.concatenate(tails_list), "color_key": "membrane_tail", "metallic": 0.02, "roughness": 0.44, "alpha": 1.0, "is_transparent": False},
            {"name": "docking_receptor", "mesh": receptor_mesh, "color_key": "receptor", "metallic": 0.10, "roughness": 0.34, "alpha": 1.0, "is_transparent": False},
        ],
        "svg_primitives": svg_prims,
        "anchors": {
            "anc_mrna_coil": [0.51, 0.39],
            "anc_ligand": [0.74, 0.32],
            "anc_receptor": [0.41, 0.72],
        },
    }
