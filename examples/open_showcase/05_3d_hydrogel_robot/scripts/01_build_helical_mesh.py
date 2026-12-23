"""Generate a parametric porous double-helix hydrogel microrobot OBJ (+MTL) for `scidrawing mesh shoot`."""
from __future__ import annotations

import math
from pathlib import Path
import numpy as np
import trimesh


def _make_tube_along_curve(
    pts: np.ndarray,
    radii: np.ndarray,
    n_radial: int = 20,
    cap_ends: bool = True,
) -> trimesh.Trimesh:
    """Sweep a smooth circular cross-section with parallel-transport (Bishop) frames."""
    n = len(pts)
    tangents = np.zeros_like(pts)
    tangents[0] = pts[1] - pts[0]
    tangents[-1] = pts[-1] - pts[-2]
    tangents[1:-1] = pts[2:] - pts[:-2]
    tangents /= np.maximum(np.linalg.norm(tangents, axis=1, keepdims=True), 1e-12)

    # Initial normal orthogonal to tangents[0]
    ref = np.array([0.0, 0.0, 1.0]) if abs(tangents[0, 2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    normal = np.cross(tangents[0], ref)
    normal /= np.linalg.norm(normal)

    normals = np.zeros_like(pts)
    binormals = np.zeros_like(pts)
    normals[0] = normal
    binormals[0] = np.cross(tangents[0], normal)

    for i in range(1, n):
        v = np.cross(tangents[i - 1], tangents[i])
        s = np.linalg.norm(v)
        if s > 1e-8:
            axis = v / s
            angle = math.asin(min(1.0, s))
            c = math.cos(angle)
            sn = math.sin(angle)
            # Rodrigues rotation of normals[i-1] around axis
            n_prev = normals[i - 1]
            n_cur = n_prev * c + np.cross(axis, n_prev) * sn + axis * np.dot(axis, n_prev) * (1.0 - c)
        else:
            n_cur = normals[i - 1]
        n_cur -= tangents[i] * np.dot(n_cur, tangents[i])
        n_cur /= max(np.linalg.norm(n_cur), 1e-12)
        normals[i] = n_cur
        binormals[i] = np.cross(tangents[i], n_cur)

    angles = np.linspace(0.0, 2.0 * math.pi, n_radial, endpoint=False)
    cos_a = np.cos(angles)[None, :, None]
    sin_a = np.sin(angles)[None, :, None]

    ring_offsets = (
        radii[:, None, None]
        * (cos_a * normals[:, None, :] + sin_a * binormals[:, None, :])
    )
    verts = (pts[:, None, :] + ring_offsets).reshape(-1, 3)

    faces = []
    for i in range(n - 1):
        base0 = i * n_radial
        base1 = (i + 1) * n_radial
        for j in range(n_radial):
            jn = (j + 1) % n_radial
            faces.append([base0 + j, base1 + j, base1 + jn])
            faces.append([base0 + j, base1 + jn, base0 + jn])

    if cap_ends:
        c0_idx = len(verts)
        c1_idx = len(verts) + 1
        verts = np.vstack([verts, pts[0:1], pts[-1:]])
        for j in range(n_radial):
            jn = (j + 1) % n_radial
            faces.append([c0_idx, jn, j])
            base_last = (n - 1) * n_radial
            faces.append([c1_idx, base_last + j, base_last + jn])

    mesh = trimesh.Trimesh(vertices=verts, faces=np.asarray(faces, dtype=np.int64), process=True)
    mesh.fix_normals()
    return mesh


def build_helical_microrobot_obj(out_dir: Path) -> Path:
    """Build a multi-part sculptural double-helix porous hydrogel microrobot mesh."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(42)

    turns = 3.0
    length = 4.6
    n_pts = 160
    t = np.linspace(0.0, 1.0, n_pts)
    theta = t * turns * 2.0 * math.pi
    z = (t - 0.5) * length

    # Taper gently at the nose (t -> 1) and slightly narrow at the tail (t -> 0)
    envelope = 0.62 * (0.48 + 0.52 * np.sin(math.pi * (0.12 + 0.78 * t)) ** 0.55)
    # Slight smooth nose taper
    nose_taper = np.where(t > 0.85, np.cos((t - 0.85) / 0.15 * math.pi * 0.42), 1.0)
    helix_r = envelope * nose_taper

    # Subtle periodic porous bead modulation along strand radius
    strand_r = 0.155 * (0.85 + 0.18 * np.sin(t * 28.0 * math.pi)) * (0.55 + 0.45 * nose_taper)

    hydrogel_parts = []
    # Twin intertwined helical hydrogel strands (phase 0 and pi)
    for phase in (0.0, math.pi):
        x = helix_r * np.cos(theta + phase)
        y = helix_r * np.sin(theta + phase)
        pts = np.column_stack([x, y, z])
        hydrogel_parts.append(_make_tube_along_curve(pts, strand_r, n_radial=22, cap_ends=True))

    # Porous helical cross-struts connecting the twin strands (creating macroporous scaffold)
    for frac in np.linspace(0.08, 0.90, 11):
        th = frac * turns * 2.0 * math.pi
        idx = int(round(frac * (n_pts - 1)))
        r_loc = float(helix_r[idx])
        z_loc = float(z[idx])
        p0 = np.array([r_loc * math.cos(th), r_loc * math.sin(th), z_loc])
        p1 = np.array([-r_loc * math.cos(th), -r_loc * math.sin(th), z_loc])
        # Slightly arched strut through center-offset so inner cavity looks organic
        s_vals = np.linspace(0.0, 1.0, 14)
        arch = np.sin(math.pi * s_vals)[:, None] * np.array([0.0, 0.0, 0.14])
        strut_pts = (1.0 - s_vals)[:, None] * p0 + s_vals[:, None] * p1 + arch
        strut_rad = np.full(len(s_vals), 0.058) * (1.0 - 0.25 * np.sin(math.pi * s_vals))
        hydrogel_parts.append(_make_tube_along_curve(strut_pts, strut_rad, n_radial=12, cap_ends=True))

    # Rounded hydrodynamic nose tip cap + propulsion tail ring
    tip = trimesh.creation.icosphere(subdivisions=3, radius=0.16)
    tip.apply_scale([1.0, 1.0, 1.45])
    tip.apply_translation([0.0, 0.0, length * 0.5 + 0.02])
    hydrogel_parts.append(tip)

    tail_ring = trimesh.creation.torus(major_radius=float(helix_r[0]), minor_radius=0.072, major_sections=40, minor_sections=16)
    tail_ring.apply_translation([0.0, 0.0, -length * 0.5])
    hydrogel_parts.append(tail_ring)

    # Embedded Fe3O4 magnetite nanoparticles perched along the helical ridges
    magnetite_parts = []
    for i in range(36):
        frac = 0.07 + 0.84 * (i / 35.0)
        phase = 0.0 if (i % 2 == 0) else math.pi
        th = frac * turns * 2.0 * math.pi + phase
        idx = int(round(frac * (n_pts - 1)))
        r_loc = float(helix_r[idx])
        sr = float(strand_r[idx])
        ang = rng.uniform(0.0, 2.0 * math.pi)
        cx = (r_loc + sr * 0.72 * math.cos(ang)) * math.cos(th)
        cy = (r_loc + sr * 0.72 * math.cos(ang)) * math.sin(th)
        cz = float(z[idx]) + sr * 0.72 * math.sin(ang)
        np_mesh = trimesh.creation.icosphere(subdivisions=1, radius=float(rng.uniform(0.052, 0.074)))
        np_mesh.apply_translation([cx, cy, cz])
        magnetite_parts.append(np_mesh)

    # Therapeutic cargo nanospheres tucked inside the porous helical core
    cargo_parts = []
    for i in range(44):
        frac = 0.10 + 0.78 * (i / 43.0)
        th = frac * turns * 2.0 * math.pi + math.pi * 0.5 + rng.uniform(-0.45, 0.45)
        idx = int(round(frac * (n_pts - 1)))
        r_loc = float(helix_r[idx]) * rng.uniform(0.18, 0.68)
        cz = float(z[idx]) + rng.uniform(-0.12, 0.12)
        c_mesh = trimesh.creation.icosphere(subdivisions=2, radius=float(rng.uniform(0.068, 0.095)))
        c_mesh.apply_translation([r_loc * math.cos(th), r_loc * math.sin(th), cz])
        cargo_parts.append(c_mesh)

    hydrogel_mesh = trimesh.util.concatenate(hydrogel_parts)
    magnetite_mesh = trimesh.util.concatenate(magnetite_parts)
    cargo_mesh = trimesh.util.concatenate(cargo_parts)

    # Rotate so main axis lies nicely at a gentle diagonal in XY for orthographic studio views
    rot_x = trimesh.transformations.rotation_matrix(math.radians(72.0), [1, 0, 0])
    rot_z = trimesh.transformations.rotation_matrix(math.radians(-22.0), [0, 0, 1])
    xform = rot_z @ rot_x
    for m in (hydrogel_mesh, magnetite_mesh, cargo_mesh):
        m.apply_transform(xform)

    # Assign clean PBR materials so OBJ + MTL preserves multi-material colors in `scidrawing mesh shoot`
    hydrogel_mesh.visual = trimesh.visual.TextureVisuals(
        material=trimesh.visual.material.SimpleMaterial(
            name="hydrogel_teal",
            diffuse=[48, 152, 174, 255],
            ambient=[20, 70, 82, 255],
            specular=[220, 245, 252, 255],
            glossiness=64.0,
        )
    )
    magnetite_mesh.visual = trimesh.visual.TextureVisuals(
        material=trimesh.visual.material.SimpleMaterial(
            name="fe3o4_slate",
            diffuse=[48, 60, 76, 255],
            ambient=[20, 26, 35, 255],
            specular=[210, 220, 230, 255],
            glossiness=96.0,
        )
    )
    cargo_mesh.visual = trimesh.visual.TextureVisuals(
        material=trimesh.visual.material.SimpleMaterial(
            name="cargo_terracotta",
            diffuse=[212, 86, 48, 255],
            ambient=[90, 34, 18, 255],
            specular=[255, 225, 200, 255],
            glossiness=80.0,
        )
    )

    scene = trimesh.Scene()
    scene.add_geometry(hydrogel_mesh, node_name="hydrogel_helix", geom_name="hydrogel_helix")
    scene.add_geometry(magnetite_mesh, node_name="fe3o4_nanoparticles", geom_name="fe3o4_nanoparticles")
    scene.add_geometry(cargo_mesh, node_name="therapeutic_cargo", geom_name="therapeutic_cargo")

    obj_path = out_dir / "helical_microrobot.obj"
    scene.export(str(obj_path))
    total_v = len(hydrogel_mesh.vertices) + len(magnetite_mesh.vertices) + len(cargo_mesh.vertices)
    total_f = len(hydrogel_mesh.faces) + len(magnetite_mesh.faces) + len(cargo_mesh.faces)
    print(f"Exported {obj_path} (vertices={total_v}, faces={total_f})")
    return obj_path


if __name__ == "__main__":
    out = Path(__file__).resolve().parents[1]
    build_helical_microrobot_obj(out)
