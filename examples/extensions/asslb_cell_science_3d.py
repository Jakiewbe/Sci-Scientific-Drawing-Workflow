"""Extension Mode (API 1.0): All-Solid-State Lithium Metal Battery (Li | Li6PS5Cl | NCM811) L-Cutaway Stack.

Builds a crisp architectural Science-style 3D cross-section cutaway in Z-up coordinates:
- Brushed Al top current collector (notched L-cutaway revealing interior cathode pocket)
- Composite NCM811 cathode matrix + packed secondary spherical NCM811 particles
- Argyrodite Li6PS5Cl solid electrolyte (dense ceramic L-frame + translucent front window with migrating Li+ ions)
- Bright emerald LiF-rich passivating SEI interlayer
- Metallic Li anode + warm brushed Cu bottom current collector

Pure deterministic Python Mesh (`numpy + trimesh + math` only) with matching 2D `svg_primitives`.
"""
from __future__ import annotations

import numpy as np
import trimesh


def _make_box(cx: float, cy: float, cz: float, sx: float, sy: float, sz: float) -> trimesh.Trimesh:
    m = trimesh.creation.box(extents=[sx, sy, sz])
    m.apply_translation([cx, cy, cz])
    return m


def _make_l_slab(x0: float, x1: float, y0: float, y1: float, x_cut: float, y_cut: float, zc: float, sz: float) -> trimesh.Trimesh:
    """Create a sharp L-shaped slab removing the front-right quadrant [x_cut..x1, y0..y_cut]."""
    left_strip = _make_box(0.5 * (x0 + x_cut), 0.5 * (y0 + y1), zc, x_cut - x0, y1 - y0, sz)
    back_right = _make_box(0.5 * (x_cut + x1), 0.5 * (y_cut + y1), zc, x1 - x_cut, y1 - y_cut, sz)
    return trimesh.util.concatenate([left_strip, back_right])


def _make_arrow(cx: float, cy: float, z_top: float, z_bot: float) -> trimesh.Trimesh:
    tip_h = 0.085
    shaft_len = max(0.05, abs(z_top - z_bot) - tip_h)
    shaft = trimesh.creation.cylinder(radius=0.022, height=shaft_len, sections=14)
    shaft.apply_translation([cx, cy, z_top - 0.5 * shaft_len])
    cone = trimesh.creation.cone(radius=0.052, height=tip_h, sections=16)
    cone.apply_transform(trimesh.transformations.rotation_matrix(np.pi, [1.0, 0.0, 0.0]))
    cone.apply_translation([cx, cy, z_top - shaft_len - 0.5 * tip_h])
    return trimesh.util.concatenate([shaft, cone])


def build(params: dict, rng) -> dict:
    p = params or {}
    w = float(p.get("width", 2.10))
    d = float(p.get("depth", 1.76))
    hx, hy = 0.5 * w, 0.5 * d
    x_cut = float(p.get("x_cut", -0.04 * hx))
    y_cut = float(p.get("y_cut", 0.08 * hy))

    # 1. Bottom Cu current collector & Li metal anode
    cu_mesh = _make_box(0.0, 0.0, -1.04, w, d, 0.10)
    li_mesh = _make_box(0.0, 0.0, -0.76, w * 0.985, d * 0.985, 0.44)

    # 2. Thin uniform LiF-rich passivating SEI interlayer
    lif_mesh = _make_box(0.0, 0.0, -0.49, w * 0.992, d * 0.992, 0.075)

    # 3. Argyrodite Li6PS5Cl solid electrolyte (opaque-ceramic L-body + translucent front pocket window)
    se_z, se_h = -0.16, 0.54
    se_body = _make_l_slab(-hx * 0.98, hx * 0.98, -hy * 0.98, hy * 0.98, x_cut, y_cut, se_z, se_h)
    se_win = _make_box(
        0.5 * (x_cut + hx * 0.96),
        0.5 * (-hy * 0.96 + y_cut),
        se_z,
        (hx * 0.96 - x_cut),
        (y_cut + hy * 0.96),
        se_h * 0.98,
    )

    # Migrating Li+ ions + transport arrows inside the translucent front-right window
    ion_spheres = []
    ion_arrows = []
    ion_coords = [
        (0.24, -0.48, 0.00),
        (0.68, -0.52, -0.04),
        (0.46, -0.22, -0.16),
        (0.80, -0.16, -0.28),
        (0.26, -0.18, -0.31),
        (0.58, -0.50, -0.34),
    ]
    for ix, iy, iz in ion_coords:
        sp = trimesh.creation.icosphere(subdivisions=3, radius=0.068)
        sp.apply_translation([ix, iy, iz])
        ion_spheres.append(sp)
    ion_arrows.append(_make_arrow(0.44, -0.36, 0.06, -0.34))
    ion_arrows.append(_make_arrow(0.72, -0.34, 0.04, -0.36))
    li_ions_mesh = trimesh.util.concatenate(ion_spheres + ion_arrows)

    # 4. NCM811 Composite Cathode (L-frame matrix + exposed secondary NCM811 spheres in cutaway pocket)
    cat_z, cat_h = 0.45, 0.62
    cat_matrix = _make_l_slab(-hx * 0.98, hx * 0.98, -hy * 0.98, hy * 0.98, x_cut, y_cut, cat_z, cat_h)

    ncm_spheres = []
    # Two layers of cleanly packed spherical secondary particles in the front-right cutaway
    xs = np.linspace(x_cut + 0.16, hx * 0.80, 3)
    ys = np.linspace(-hy * 0.78, y_cut - 0.14, 3)
    zs = [0.28, 0.56]
    for kz, zz in enumerate(zs):
        for kx, xx in enumerate(xs):
            for ky, yy in enumerate(ys):
                # Slight checkerboard stagger while remaining non-overlapping & deterministic
                if kz == 1 and kx == 2 and ky == 0:
                    continue
                jx = float(rng.uniform(-0.02, 0.02))
                jy = float(rng.uniform(-0.02, 0.02))
                r_p = float(rng.uniform(0.115, 0.138))
                sp = trimesh.creation.icosphere(subdivisions=3, radius=r_p)
                sp.apply_translation([float(xx) + jx, float(yy) + jy, float(zz)])
                ncm_spheres.append(sp)
    ncm_mesh = trimesh.util.concatenate(ncm_spheres)

    # 5. Top Al current collector cap with slightly wider cutaway notch to expose cathode particles cleanly
    al_mesh = _make_l_slab(-hx, hx, -hy, hy, x_cut + 0.06, y_cut - 0.06, 0.85, 0.10)

    svg_prims = [
        {"type": "rect", "x": 0.16, "y": 0.12, "w": 0.68, "h": 0.06, "rx": 0.01, "fill_key": "metal_silver", "stroke_key": "none"},
        {"type": "rect", "x": 0.16, "y": 0.19, "w": 0.68, "h": 0.22, "rx": 0.01, "fill_key": "ncm_blue", "stroke_key": "none"},
        {"type": "rect", "x": 0.16, "y": 0.42, "w": 0.68, "h": 0.22, "rx": 0.01, "fill_key": "se_teal", "stroke_key": "none", "opacity": 0.85},
        {"type": "rect", "x": 0.16, "y": 0.65, "w": 0.68, "h": 0.05, "fill_key": "lif_emerald", "stroke_key": "none"},
        {"type": "rect", "x": 0.16, "y": 0.71, "w": 0.68, "h": 0.14, "rx": 0.01, "fill_key": "metal_silver", "stroke_key": "none"},
        {"type": "rect", "x": 0.16, "y": 0.86, "w": 0.68, "h": 0.06, "rx": 0.01, "fill_key": "cu_bronze", "stroke_key": "none"},
    ]

    return {
        "parts": [
            {"name": "cu_collector", "mesh": cu_mesh, "color_key": "cu_bronze", "metallic": 0.88, "roughness": 0.22, "alpha": 1.0, "is_transparent": False},
            {"name": "li_anode", "mesh": li_mesh, "color_key": "metal_silver", "metallic": 0.72, "roughness": 0.26, "alpha": 1.0, "is_transparent": False},
            {"name": "lif_sei_interlayer", "mesh": lif_mesh, "color_key": "lif_emerald", "metallic": 0.04, "roughness": 0.26, "alpha": 1.0, "is_transparent": False},
            {"name": "lpscl_se_body", "mesh": se_body, "color_key": "se_teal", "metallic": 0.02, "roughness": 0.22, "alpha": 1.0, "is_transparent": False},
            {"name": "lpscl_se_window", "mesh": se_win, "color_key": "se_teal", "metallic": 0.0, "roughness": 0.08, "alpha": 0.34, "is_transparent": True},
            {"name": "li_ions_flux", "mesh": li_ions_mesh, "color_key": "li_amber", "metallic": 0.18, "roughness": 0.20, "alpha": 1.0, "is_transparent": False},
            {"name": "cathode_matrix", "mesh": cat_matrix, "color_key": "cathode_navy", "metallic": 0.08, "roughness": 0.34, "alpha": 1.0, "is_transparent": False},
            {"name": "ncm811_particles", "mesh": ncm_mesh, "color_key": "ncm_blue", "metallic": 0.30, "roughness": 0.22, "alpha": 1.0, "is_transparent": False},
            {"name": "al_collector", "mesh": al_mesh, "color_key": "metal_silver", "metallic": 0.88, "roughness": 0.20, "alpha": 1.0, "is_transparent": False},
        ],
        "svg_primitives": svg_prims,
        "anchors": {
            "anc_al": [0.30, 0.15],
            "anc_ncm": [0.65, 0.30],
            "anc_se": [0.62, 0.52],
            "anc_lif": [0.35, 0.67],
            "anc_li": [0.35, 0.78],
            "anc_cu": [0.35, 0.89],
        },
        "declared_bbox": [-hx, -hy, -1.10, hx, hy, 0.91],
    }
