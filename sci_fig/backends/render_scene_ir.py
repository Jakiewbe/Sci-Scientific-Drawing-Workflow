"""Backend-agnostic 3D Render Scene IR, shared physical Lookdev/AgX helpers, and analytic-sphere extractor.

Architecture role:
    Figure IR -> Geometry Cache (.glb interchange kept) -> Render Scene IR -> Backend Adapter (Cycles / OSPRay)

Key guarantees:
- Pure Python + NumPy + trimesh (zero `bpy` or `ospray` import on load).
- Exact Z-up world coordinates (`R_x(+90 deg)` inverse from glTF Y-up matches `geometry_python.py`).
- Native analytic sphere representation for `crystal_cif` and `ion_cluster` (0 sphere triangles!)
  whenever `transform.scale` is uniform positive; automatically falls back to triangle meshes for
  non-uniform scales so ellipsoids remain geometrically exact.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

from sci_fig._optional_deps import require_optional
from sci_fig.backends.crystal_layout import compute_crystal_cif_layout, uniform_positive_scale
from sci_fig.backends.geometry_python import _build_node_parts
from sci_fig.projection import build_object_transform_matrix


def srgb_to_linear_arr(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb_arr(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * (c ** (1.0 / 2.4)) - 0.055)


def tonemap_agx_approx(linear_rgb: np.ndarray, exposure: float = 0.15) -> np.ndarray:
    """AgX-inspired filmic tone mapping (exposure -> inset -> sigmoid -> outset -> sRGB [0, 1])."""
    x = np.maximum(0.0, linear_rgb.astype(np.float32)) * float(2.0 ** exposure)
    m_in = np.array(
        [
            [0.84247906, 0.0784336, 0.07922375],
            [0.04232824, 0.87846864, 0.07916613],
            [0.04237565, 0.0784336, 0.87914297],
        ],
        dtype=np.float32,
    )
    m_out = np.linalg.inv(m_in).astype(np.float32)
    y = x @ m_in.T
    eps = 1e-10
    log2_y = np.clip((np.log2(np.maximum(y, eps)) - (-12.47393)) / (4.026069 - (-12.47393)), 0.0, 1.0)
    x2 = log2_y * log2_y
    x4 = x2 * x2
    sig = (
        15.5 * x4 * x2
        - 40.14 * x4 * log2_y
        + 31.96 * x4
        - 6.868 * x2 * log2_y
        + 0.4298 * x2
        + 0.1191 * log2_y
        - 0.00232
    )
    sig = np.clip(np.clip(sig, 0.0, 1.0) ** 1.08, 0.0, 1.0)
    return np.clip(sig @ m_out.T, 0.0, 1.0)


@dataclass
class MaterialSpec:
    name: str
    base_color_srgb: Tuple[float, float, float]
    metallic: float = 0.0
    roughness: float = 0.5
    alpha: float = 1.0
    ior: float = 1.5
    transmission: float = 0.0
    coat_weight: float = 0.0
    subsurface_weight: float = 0.0
    bump_strength: float = 0.0
    bump_scale: float = 12.0
    rim_sheen: float = 0.0
    is_transparent: bool = False

    @property
    def base_color_linear(self) -> Tuple[float, float, float]:
        # geometry_python._make_pbr_mesh writes normalized [r, g, b] directly into glTF baseColorFactor
        # without sRGB decoding; Blender's glTF importer treats baseColorFactor directly as linear RGB.
        # Returning the same clipped triplet preserves exact Cycles <-> OSPRay albedo parity.
        return (
            float(max(0.0, min(1.0, self.base_color_srgb[0]))),
            float(max(0.0, min(1.0, self.base_color_srgb[1]))),
            float(max(0.0, min(1.0, self.base_color_srgb[2]))),
        )


@dataclass
class MeshPrimitive:
    name: str
    vertices: np.ndarray  # (V, 3) float32 Z-up
    faces: np.ndarray     # (F, 3) uint32
    normals: np.ndarray   # (V, 3) float32 Z-up
    material: MaterialSpec
    flat_angle_deg: Optional[float] = None


@dataclass
class AnalyticSphereBatch:
    name: str
    centers: np.ndarray                # (K, 3) float32 Z-up
    radii: Union[float, np.ndarray]    # uniform float OR (K,) float32
    material: MaterialSpec


@dataclass
class CameraSpec:
    eye: Tuple[float, float, float]
    target: Tuple[float, float, float]
    up: Tuple[float, float, float]
    fov_deg: float
    resolution: Tuple[int, int]


@dataclass
class RenderSceneIR:
    group_id: str
    meshes: List[MeshPrimitive]
    sphere_batches: List[AnalyticSphereBatch]
    camera: CameraSpec
    lookdev: Dict[str, Any]
    shadow_catcher_z: Optional[float] = None
    quality: str = "publication"
    samples: Optional[int] = None
    has_transparent_materials: bool = False
    probe_points_3d: Optional[Dict[str, List[float]]] = None

    def summary(self) -> Dict[str, Any]:
        return {
            "group_id": self.group_id,
            "mesh_parts": len(self.meshes),
            "mesh_triangles": int(sum(len(m.faces) for m in self.meshes)),
            "analytic_sphere_batches": len(self.sphere_batches),
            "analytic_spheres": int(sum(len(b.centers) for b in self.sphere_batches)),
            "has_transparent_materials": bool(self.has_transparent_materials),
            "quality": self.quality,
            "resolution": list(self.camera.resolution),
        }


def build_studio_envmap(lookdev: Optional[Dict[str, Any]], width: int = 256, height: int = 128) -> np.ndarray:
    """Build equirectangular float32 HDR studio dome matching `_blender_worker.py` vertical gradient."""
    ld = lookdev if isinstance(lookdev, dict) else {}
    strength = float(ld.get("world_strength", 0.82))
    v = (np.arange(height, dtype=np.float32) + 0.5) / float(height)
    z = np.cos(v * math.pi)
    t = np.clip((z + 1.0) * 0.5, 0.0, 1.0)

    if isinstance(ld.get("world_gradient"), list) and len(ld["world_gradient"]) >= 2:
        stops = sorted(ld["world_gradient"], key=lambda s: float(s["pos"]))
        pos = np.array([float(s["pos"]) for s in stops], dtype=np.float32)
        cols = np.array([s["rgb"] for s in stops], dtype=np.float32)
        col_1d = np.stack([np.interp(t, pos, cols[:, c]) for c in range(3)], axis=-1)
    else:
        wc = np.array(ld.get("world_color_rgb", [0.97, 0.98, 1.0]), dtype=np.float32)
        col_1d = np.broadcast_to(wc[None, :], (height, 3)).copy()

    return np.broadcast_to((col_1d * strength)[:, None, :], (height, width, 3)).copy().astype(np.float32)


def resolve_area_lights(lookdev: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return resolved area light specifications matching `_blender_worker.py`."""
    ld = lookdev if isinstance(lookdev, dict) else {}
    raw = ld.get("lights")
    if isinstance(raw, list) and raw:
        specs = []
        for idx, l in enumerate(raw):
            sx = float(l["size"])
            sy = float(l["size_y"]) if l.get("size_y") is not None else sx
            specs.append(
                {
                    "name": str(l.get("name", f"Light{idx}")),
                    "location": [float(v) for v in l["location"]],
                    "energy": float(l["energy"]),
                    "size_x": sx,
                    "size_y": sy,
                    "color": [float(v) for v in l.get("color", [1.0, 1.0, 1.0])],
                }
            )
        return specs
    return [
        {"name": "KeyLight", "location": [4.5, -4.0, 5.8], "energy": 210.0, "size_x": 3.0, "size_y": 3.0, "color": [1.0, 0.99, 0.97]},
        {"name": "FillLight", "location": [-4.8, -2.5, 3.2], "energy": 105.0, "size_x": 4.2, "size_y": 4.2, "color": [0.93, 0.97, 1.0]},
        {"name": "RimLight", "location": [-1.5, 5.2, 4.6], "energy": 135.0, "size_x": 2.2, "size_y": 2.2, "color": [0.99, 0.995, 1.0]},
    ]


def area_light_basis(
    location: List[float],
    target: Tuple[float, float, float] = (0.0, 0.0, 0.4),
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute (right, up, forward) orthonormal basis aiming from `location` to `target`."""
    pos = np.array(location, dtype=np.float64)
    tgt = np.array(target, dtype=np.float64)
    fwd = tgt - pos
    fwd /= max(1e-9, float(np.linalg.norm(fwd)))
    world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    if abs(float(np.dot(fwd, world_up))) > 0.99:
        world_up = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    right = np.cross(fwd, world_up)
    right /= max(1e-9, float(np.linalg.norm(right)))
    up = np.cross(right, fwd)
    up /= max(1e-9, float(np.linalg.norm(up)))
    return right, up, fwd


def split_sharp_normals(
    verts: np.ndarray,
    faces: np.ndarray,
    flat_angle_deg: Optional[float],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute vertex normals; if flat_angle_deg is set, split sharp creases cleanly across faces."""
    v0 = verts[faces[:, 0]]
    v1 = verts[faces[:, 1]]
    v2 = verts[faces[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    fl = np.linalg.norm(fn, axis=1, keepdims=True)
    fn = np.where(fl > 1e-12, fn / np.maximum(fl, 1e-12), np.array([[0.0, 0.0, 1.0]]))

    if flat_angle_deg is None:
        vn = np.zeros_like(verts, dtype=np.float64)
        np.add.at(vn, faces[:, 0], fn)
        np.add.at(vn, faces[:, 1], fn)
        np.add.at(vn, faces[:, 2], fn)
        nl = np.linalg.norm(vn, axis=1, keepdims=True)
        vn = np.where(nl > 1e-12, vn / np.maximum(nl, 1e-12), np.array([[0.0, 0.0, 1.0]]))
        return verts.astype(np.float32), faces.astype(np.uint32), vn.astype(np.float32)

    cos_thresh = math.cos(math.radians(float(flat_angle_deg)))
    n_f = len(faces)
    v2f: List[List[int]] = [[] for _ in range(len(verts))]
    for fi in range(n_f):
        v2f[int(faces[fi, 0])].append(fi)
        v2f[int(faces[fi, 1])].append(fi)
        v2f[int(faces[fi, 2])].append(fi)

    out_verts = verts[faces.reshape(-1)].astype(np.float32)
    out_faces = np.arange(n_f * 3, dtype=np.uint32).reshape(n_f, 3)
    out_nrms = np.zeros((n_f * 3, 3), dtype=np.float64)
    for fi in range(n_f):
        n_ref = fn[fi]
        for k in range(3):
            vi = int(faces[fi, k])
            acc = np.zeros(3, dtype=np.float64)
            for nfi in v2f[vi]:
                if float(np.dot(n_ref, fn[nfi])) >= cos_thresh:
                    acc += fn[nfi]
            ln = float(np.linalg.norm(acc))
            out_nrms[fi * 3 + k] = (acc / ln) if ln > 1e-12 else n_ref
    return out_verts, out_faces, out_nrms.astype(np.float32)


def resolve_pbr_material_for_part(
    mat_name: str,
    base_rgba: Tuple[float, float, float, float],
    metallic: float,
    roughness: float,
    lookdev: Optional[Dict[str, Any]],
) -> MaterialSpec:
    """Resolve scientific glass/liquid/ion upgrades & Lookdev material overrides matching `_blender_worker.py`."""
    ld = lookdev if isinstance(lookdev, dict) else {}
    mdefs = ld.get("material_defaults") or {}
    mat_overrides = ld.get("materials") or {}

    base_rgb = [float(max(0.0, min(1.0, base_rgba[k]))) for k in range(3)]
    alpha = float(max(0.0, min(1.0, base_rgba[3])))
    met = float(metallic)
    rgh = float(roughness)
    ior = 1.5
    transmission = 0.0
    coat_weight = 0.0
    subsurface_weight = float(mdefs.get("subsurface_weight", 0.0))
    bump_strength = float(mdefs.get("bump_strength", 0.0))
    bump_scale = float(mdefs.get("bump_scale", 12.0))
    rim_sheen = float(mdefs.get("rim_sheen", 0.0))
    mn = str(mat_name).lower()

    if "beaker_glass" in mn:
        base_rgb = [0.95, 0.985, 1.0]
        rgh = 0.025
        ior = 1.47
        transmission = 0.95
        coat_weight = 0.55
        alpha = 1.0
    elif "precursor_liquid" in mn:
        rgh = 0.05
        ior = 1.333
        transmission = 0.72
        alpha = 1.0
    elif "electrolyte" in mn:
        rgh = 0.025
        ior = 1.333
        transmission = 0.90
        alpha = 0.42
    elif "outer_coating" in mn:
        rgh = 0.06
        ior = 1.45
        transmission = 0.80
        alpha = 0.65
    elif "li_ions" in mn:
        rgh = 0.14
        met = 0.35
        coat_weight = 0.8

    is_optical_glass = any(k in mn for k in ("beaker_glass", "precursor_liquid", "electrolyte", "outer_coating"))
    prefix = mn.split("__", 1)[0] if "__" in mn else ""
    matched_ov = None
    for ov_k, ov_v in mat_overrides.items():
        ok_low = str(ov_k).lower()
        if ok_low == mn or (prefix and ok_low == prefix) or ok_low in mn:
            matched_ov = ov_v
            break

    r_bias = float(mdefs.get("roughness_bias", 0.0))
    if not is_optical_glass and r_bias != 0.0:
        rgh = max(0.02, min(0.98, rgh + r_bias))
    cw_def = float(mdefs.get("coat_weight", 0.0))
    if not is_optical_glass and cw_def > 0.0:
        coat_weight = max(coat_weight, cw_def)

    if isinstance(matched_ov, dict):
        if matched_ov.get("roughness") is not None:
            rgh = float(matched_ov["roughness"])
        if matched_ov.get("metallic") is not None:
            met = float(matched_ov["metallic"])
        if matched_ov.get("transmission") is not None:
            transmission = float(matched_ov["transmission"])
        if matched_ov.get("coat") is not None:
            coat_weight = float(matched_ov["coat"])
        if matched_ov.get("ior") is not None:
            ior = float(matched_ov["ior"])

    is_trans = (alpha < 0.995) or (transmission > 0.05) or is_optical_glass
    return MaterialSpec(
        name=str(mat_name),
        base_color_srgb=(base_rgb[0], base_rgb[1], base_rgb[2]),
        metallic=met,
        roughness=max(0.02, min(0.98, rgh)),
        alpha=alpha,
        ior=ior,
        transmission=transmission,
        coat_weight=coat_weight,
        subsurface_weight=0.0 if is_optical_glass else subsurface_weight,
        bump_strength=0.0 if is_optical_glass else bump_strength,
        bump_scale=bump_scale,
        rim_sheen=0.0 if is_optical_glass else rim_sheen,
        is_transparent=is_trans,
    )


def _extract_trimesh_material(
    mesh: Any,
    fallback_name: str,
    lookdev: Optional[Dict[str, Any]],
) -> MaterialSpec:
    mat = getattr(mesh.visual, "material", None)
    mat_name = getattr(mat, "name", None) or fallback_name
    base_rgba = [0.7, 0.7, 0.7, 1.0]
    metallic = 0.0
    roughness = 0.5
    if mat is not None:
        bcf = getattr(mat, "baseColorFactor", None)
        if bcf is not None:
            arr = np.asarray(bcf, dtype=np.float64).reshape(-1)
            if len(arr) > 0 and arr.max() > 1.0:
                arr = arr / 255.0
            for k in range(min(4, len(arr))):
                base_rgba[k] = float(arr[k])
        mf = getattr(mat, "metallicFactor", None)
        if mf is not None:
            metallic = float(mf)
        rf = getattr(mat, "roughnessFactor", None)
        if rf is not None:
            roughness = float(rf)
    return resolve_pbr_material_for_part(
        str(mat_name),
        (base_rgba[0], base_rgba[1], base_rgba[2], base_rgba[3]),
        metallic,
        roughness,
        lookdev,
    )


def load_glb_to_mesh_primitives(
    glb_path: Path,
    lookdev: Optional[Dict[str, Any]] = None,
) -> Tuple[List[MeshPrimitive], bool]:
    """Load an interchange `.glb` into Z-up `MeshPrimitive`s with dihedral sharp normals & Lookdev PBR."""
    trimesh = require_optional("trimesh", extra="mesh", feature="3D glTF scene loading")
    sc = trimesh.load(str(glb_path), force="scene")
    yup_to_zup = np.array(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 0.0, -1.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    ld = lookdev if isinstance(lookdev, dict) else {}
    flat_angle_deg = float(ld["flat_angle_deg"]) if ld.get("flat_angle_deg") is not None else None
    meshes: List[MeshPrimitive] = []
    has_trans = False

    for node_name in sc.graph.nodes_geometry:
        xform, geom_name = sc.graph[node_name]
        mesh = sc.geometry[geom_name]
        if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
            continue
        full_xf = yup_to_zup @ xform
        v_hom = np.hstack([mesh.vertices.astype(np.float64), np.ones((len(mesh.vertices), 1), dtype=np.float64)])
        verts = (v_hom @ full_xf.T)[:, :3]
        faces = np.asarray(mesh.faces, dtype=np.int64)
        verts_f, faces_u, nrms_f = split_sharp_normals(verts, faces, flat_angle_deg)
        mat_spec = _extract_trimesh_material(mesh, str(geom_name or node_name), ld)
        if mat_spec.is_transparent:
            has_trans = True
        meshes.append(
            MeshPrimitive(
                name=str(mat_spec.name),
                vertices=verts_f,
                faces=faces_u,
                normals=nrms_f,
                material=mat_spec,
                flat_angle_deg=flat_angle_deg,
            )
        )
    return meshes, has_trans


def _hex_to_rgb01(hex_color: str) -> Tuple[float, float, float]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


def _uniform_positive_scale(transform: Optional[Dict[str, Any]]) -> Optional[float]:
    return uniform_positive_scale(transform)


def _transform_points_zup(pts: np.ndarray, T_obj: np.ndarray) -> np.ndarray:
    hom = np.hstack([pts.astype(np.float64), np.ones((len(pts), 1), dtype=np.float64)])
    return ((hom @ T_obj.T)[:, :3]).astype(np.float32)


def extract_analytic_node(
    node: Dict[str, Any],
    colors: Dict[str, str],
    evidence_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    *,
    base_dir: Optional[Path] = None,
    lookdev: Optional[Dict[str, Any]] = None,
) -> Optional[Tuple[List[AnalyticSphereBatch], List[MeshPrimitive], bool]]:
    """Extract native analytic sphere batches for `crystal_cif` / `ion_cluster` when scale is uniform.

    Returns `None` when the generator is ineligible OR when `transform.scale` is non-uniform
    (caller automatically falls back to exact transformed triangle meshes).
    """
    gen = node.get("generator", "")
    if gen not in ("crystal_cif", "ion_cluster"):
        return None
    uni_s = _uniform_positive_scale(node.get("transform"))
    if uni_s is None:
        return None

    oid = node["object_id"]
    p = node.get("params", {})
    T_obj = build_object_transform_matrix(node.get("transform"))
    ld = lookdev if isinstance(lookdev, dict) else {}
    flat_angle_deg = float(ld["flat_angle_deg"]) if ld.get("flat_angle_deg") is not None else None

    if gen == "ion_cluster":
        coords = np.asarray(p.get("coords", [[0.0, 0.0, 0.0]]), dtype=np.float64).reshape(-1, 3)
        rad = float(p.get("radius", 0.082)) * uni_s
        col_hex = colors.get(p.get("color_key", "li_ion"), "#E6A817")
        r0, g0, b0 = _hex_to_rgb01(col_hex)
        mat_spec = resolve_pbr_material_for_part(f"{oid}__li_ions", (r0, g0, b0, 1.0), 0.35, 0.16, ld)
        centers = _transform_points_zup(coords, T_obj)
        batch = AnalyticSphereBatch(name=f"{oid}__li_ions", centers=centers, radii=float(rad), material=mat_spec)
        return [batch], [], mat_spec.is_transparent

    # crystal_cif (SSOT via crystal_layout.compute_crystal_cif_layout)
    layout = compute_crystal_cif_layout(
        node, colors, evidence_map, entity_map, base_dir=base_dir
    )
    sphere_batches: List[AnalyticSphereBatch] = []
    mesh_prims: List[MeshPrimitive] = []
    has_trans = False

    for grp in layout.atom_groups:
        r_vis = float(grp.radius) * uni_s
        r0, g0, b0 = _hex_to_rgb01(grp.color_hex)
        part_name = f"{oid}__{grp.symbol}_atoms"
        mat_spec = resolve_pbr_material_for_part(part_name, (r0, g0, b0, 1.0), 0.15, 0.26, ld)
        if mat_spec.is_transparent:
            has_trans = True
        centers_world = _transform_points_zup(grp.positions, T_obj)
        sphere_batches.append(
            AnalyticSphereBatch(name=part_name, centers=centers_world, radii=float(r_vis), material=mat_spec)
        )

    def _add_mesh_part(pname: str, tmesh: Any, hex_c: str, met: float, rgh: float) -> None:
        nonlocal has_trans
        gm = tmesh.copy()
        gm.apply_transform(T_obj)
        v_f, f_u, n_f = split_sharp_normals(np.asarray(gm.vertices, dtype=np.float64), np.asarray(gm.faces, dtype=np.int64), flat_angle_deg)
        r0, g0, b0 = _hex_to_rgb01(hex_c)
        mat_spec = resolve_pbr_material_for_part(f"{oid}__{pname}", (r0, g0, b0, 1.0), met, rgh, ld)
        if mat_spec.is_transparent:
            has_trans = True
        mesh_prims.append(MeshPrimitive(name=f"{oid}__{pname}", vertices=v_f, faces=f_u, normals=n_f, material=mat_spec, flat_angle_deg=flat_angle_deg))

    if layout.bonds or layout.cell_edges:
        trimesh = require_optional("trimesh", extra="mesh", feature="crystal bond and unit-cell mesh generation")
        bond_m: List[Any] = []
        for p0, p1 in layout.bonds:
            vec = p1 - p0
            dist = float(np.linalg.norm(vec))
            if dist > 1e-4:
                cyl = trimesh.creation.cylinder(radius=0.022, height=dist, sections=10)
                cyl.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], vec / dist))
                cyl.apply_translation(0.5 * (p0 + p1))
                bond_m.append(cyl)
        if bond_m:
            _add_mesh_part("crystal_bonds", trimesh.util.concatenate(bond_m), "#CBD5E1", 0.30, 0.35)

        frame_m: List[Any] = []
        for p0, p1 in layout.cell_edges:
            vec = p1 - p0
            dist = float(np.linalg.norm(vec))
            if dist > 1e-5:
                cyl = trimesh.creation.cylinder(radius=0.012, height=dist, sections=8)
                cyl.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], vec / dist))
                cyl.apply_translation(0.5 * (p0 + p1))
                frame_m.append(cyl)
        if frame_m:
            _add_mesh_part("unit_cell_box", trimesh.util.concatenate(frame_m), "#334155", 0.50, 0.40)

    return sphere_batches, mesh_prims, has_trans


def _build_mesh_primitives_for_node(
    node: Dict[str, Any],
    colors: Dict[str, str],
    evidence_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    ld: Dict[str, Any],
    flat_angle_deg: Optional[float],
    *,
    base_dir: Optional[Path] = None,
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
) -> Tuple[List[MeshPrimitive], bool]:
    oid = node["object_id"]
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
    out: List[MeshPrimitive] = []
    has_trans = False
    for pname, tmesh, is_trans_p in parts:
        g = tmesh.copy()
        g.apply_transform(T_obj)
        v_f, f_u, n_f = split_sharp_normals(
            np.asarray(g.vertices, dtype=np.float64),
            np.asarray(g.faces, dtype=np.int64),
            flat_angle_deg,
        )
        mat_spec = _extract_trimesh_material(tmesh, f"{oid}__{pname}", ld)
        if not mat_spec.name.lower().startswith(f"{oid.lower()}__"):
            mat_spec = resolve_pbr_material_for_part(
                f"{oid}__{mat_spec.name}",
                (*mat_spec.base_color_srgb, mat_spec.alpha),
                mat_spec.metallic,
                mat_spec.roughness,
                ld,
            )
        if is_trans_p or mat_spec.is_transparent:
            has_trans = True
        out.append(
            MeshPrimitive(
                name=f"{oid}__{pname}",
                vertices=v_f,
                faces=f_u,
                normals=n_f,
                material=mat_spec,
                flat_angle_deg=flat_angle_deg,
            )
        )
    return out, has_trans


def build_render_scene_ir(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    evidence_map: Dict[str, Dict[str, Any]],
    colors: Dict[str, str],
    *,
    lookdev: Optional[Dict[str, Any]] = None,
    glb_path: Optional[Path] = None,
    base_dir: Optional[Path] = None,
    quality: str = "publication",
    samples: Optional[int] = None,
    probe_points_3d: Optional[Dict[str, List[float]]] = None,
    prefer_analytic: bool = True,
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
) -> RenderSceneIR:
    """Assemble backend-agnostic `RenderSceneIR` for a `scene_group` (retaining GLB interchange)."""
    ld = dict(lookdev) if isinstance(lookdev, dict) else {}
    flat_angle_deg = float(ld["flat_angle_deg"]) if ld.get("flat_angle_deg") is not None else None
    cam = group["camera"]
    cam_spec = CameraSpec(
        eye=(float(cam["eye"][0]), float(cam["eye"][1]), float(cam["eye"][2])),
        target=(float(cam["target"][0]), float(cam["target"][1]), float(cam["target"][2])),
        up=(float(cam.get("up", [0.0, 0.0, 1.0])[0]), float(cam.get("up", [0.0, 0.0, 1.0])[1]), float(cam.get("up", [0.0, 0.0, 1.0])[2])),
        fov_deg=float(cam.get("fov_deg", 32.0)),
        resolution=(int(cam["resolution"][0]), int(cam["resolution"][1])),
    )

    meshes: List[MeshPrimitive] = []
    sphere_batches: List[AnalyticSphereBatch] = []
    has_trans = False

    analytic_by_oid: Dict[str, Optional[Tuple[List[AnalyticSphereBatch], List[MeshPrimitive], bool]]] = {}
    any_analytic = False
    if prefer_analytic:
        for oid in group["member_object_ids"]:
            res = extract_analytic_node(
                obj_map[oid],
                colors,
                evidence_map,
                entity_map,
                base_dir=base_dir,
                lookdev=ld,
            )
            analytic_by_oid[oid] = res
            if res is not None:
                any_analytic = True

    if not any_analytic and glb_path is not None and glb_path.is_file():
        meshes, has_trans = load_glb_to_mesh_primitives(glb_path, ld)
    else:
        for oid in group["member_object_ids"]:
            res = analytic_by_oid.get(oid)
            if res is not None:
                s_batches, m_prims, t_flag = res
                sphere_batches.extend(s_batches)
                meshes.extend(m_prims)
                if t_flag:
                    has_trans = True
            else:
                node_meshes, t_flag = _build_mesh_primitives_for_node(
                    obj_map[oid],
                    colors,
                    evidence_map,
                    entity_map,
                    ld,
                    flat_angle_deg,
                    base_dir=base_dir,
                    ext_map=ext_map,
                    allow_extensions=allow_extensions,
                    trust_mode=trust_mode,
                    approval_registry_path=approval_registry_path,
                )
                meshes.extend(node_meshes)
                if t_flag:
                    has_trans = True

    return RenderSceneIR(
        group_id=group["group_id"],
        meshes=meshes,
        sphere_batches=sphere_batches,
        camera=cam_spec,
        lookdev=ld,
        shadow_catcher_z=group.get("shadow_catcher_z"),
        quality=quality,
        samples=samples,
        has_transparent_materials=has_trans,
        probe_points_3d=probe_points_3d,
    )


def save_render_scene_ir_bundle(
    scene_ir: RenderSceneIR,
    bundle_dir: Path,
    stem: str,
) -> Tuple[Path, Path]:
    """Serialize `RenderSceneIR` cleanly to `<stem>.scene.json` + binary `<stem>.scene.npz`."""
    bundle_dir = Path(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = bundle_dir / f"{stem}.scene.json"
    npz_path = bundle_dir / f"{stem}.scene.npz"

    arrays: Dict[str, np.ndarray] = {}
    mesh_entries: List[Dict[str, Any]] = []
    for idx, m in enumerate(scene_ir.meshes):
        vk, fk, nk = f"m_{idx}_v", f"m_{idx}_f", f"m_{idx}_n"
        arrays[vk] = np.ascontiguousarray(m.vertices, dtype=np.float32)
        arrays[fk] = np.ascontiguousarray(m.faces, dtype=np.uint32)
        arrays[nk] = np.ascontiguousarray(m.normals, dtype=np.float32)
        mesh_entries.append(
            {
                "name": m.name,
                "v_key": vk,
                "f_key": fk,
                "n_key": nk,
                "material": asdict(m.material),
                "flat_angle_deg": m.flat_angle_deg,
            }
        )

    batch_entries: List[Dict[str, Any]] = []
    for idx, sb in enumerate(scene_ir.sphere_batches):
        ck = f"sb_{idx}_c"
        arrays[ck] = np.ascontiguousarray(sb.centers, dtype=np.float32)
        if isinstance(sb.radii, (int, float)):
            radii_scalar: Optional[float] = float(sb.radii)
            radii_key: Optional[str] = None
        else:
            radii_scalar = None
            radii_key = f"sb_{idx}_r"
            arrays[radii_key] = np.ascontiguousarray(sb.radii, dtype=np.float32)
        batch_entries.append(
            {
                "name": sb.name,
                "c_key": ck,
                "radii_scalar": radii_scalar,
                "radii_key": radii_key,
                "material": asdict(sb.material),
            }
        )

    manifest = {
        "schema": "render_scene_ir_bundle_v1",
        "npz_file": npz_path.name,
        "group_id": scene_ir.group_id,
        "camera": {
            "eye": list(scene_ir.camera.eye),
            "target": list(scene_ir.camera.target),
            "up": list(scene_ir.camera.up),
            "fov_deg": float(scene_ir.camera.fov_deg),
            "resolution": [int(scene_ir.camera.resolution[0]), int(scene_ir.camera.resolution[1])],
        },
        "lookdev": scene_ir.lookdev,
        "shadow_catcher_z": scene_ir.shadow_catcher_z,
        "quality": scene_ir.quality,
        "samples": scene_ir.samples,
        "has_transparent_materials": bool(scene_ir.has_transparent_materials),
        "probe_points_3d": scene_ir.probe_points_3d,
        "meshes": mesh_entries,
        "sphere_batches": batch_entries,
    }

    fd_z, tmp_z = tempfile.mkstemp(prefix=f"{stem}.", suffix=".tmp.npz", dir=str(bundle_dir))
    os.close(fd_z)
    fd_j, tmp_j = tempfile.mkstemp(prefix=f"{stem}.", suffix=".tmp.json", dir=str(bundle_dir))
    os.close(fd_j)
    try:
        with open(tmp_z, "wb") as fz:
            np.savez(fz, **arrays)
        Path(tmp_j).write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_z, str(npz_path))
        os.replace(tmp_j, str(manifest_path))
    finally:
        for tp in (tmp_z, tmp_j):
            if os.path.exists(tp):
                try:
                    os.unlink(tp)
                except OSError:
                    pass
    return manifest_path, npz_path


def _mat_from_dict(d: Dict[str, Any]) -> MaterialSpec:
    bcs = d["base_color_srgb"]
    return MaterialSpec(
        name=str(d["name"]),
        base_color_srgb=(float(bcs[0]), float(bcs[1]), float(bcs[2])),
        metallic=float(d.get("metallic", 0.0)),
        roughness=float(d.get("roughness", 0.5)),
        alpha=float(d.get("alpha", 1.0)),
        ior=float(d.get("ior", 1.5)),
        transmission=float(d.get("transmission", 0.0)),
        coat_weight=float(d.get("coat_weight", 0.0)),
        subsurface_weight=float(d.get("subsurface_weight", 0.0)),
        bump_strength=float(d.get("bump_strength", 0.0)),
        bump_scale=float(d.get("bump_scale", 12.0)),
        rim_sheen=float(d.get("rim_sheen", 0.0)),
        is_transparent=bool(d.get("is_transparent", False)),
    )


def load_render_scene_ir_bundle(manifest_path: Path) -> RenderSceneIR:
    """Reconstruct `RenderSceneIR` from `<stem>.scene.json` + `<stem>.scene.npz`."""
    manifest_path = Path(manifest_path)
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    npz_path = manifest_path.parent / data["npz_file"]
    meshes: List[MeshPrimitive] = []
    sphere_batches: List[AnalyticSphereBatch] = []

    with np.load(npz_path, allow_pickle=False) as z:
        for me in data.get("meshes", []):
            meshes.append(
                MeshPrimitive(
                    name=str(me["name"]),
                    vertices=np.asarray(z[me["v_key"]], dtype=np.float32),
                    faces=np.asarray(z[me["f_key"]], dtype=np.uint32),
                    normals=np.asarray(z[me["n_key"]], dtype=np.float32),
                    material=_mat_from_dict(me["material"]),
                    flat_angle_deg=me.get("flat_angle_deg"),
                )
            )
        for sbe in data.get("sphere_batches", []):
            radii: Union[float, np.ndarray] = (
                np.asarray(z[sbe["radii_key"]], dtype=np.float32)
                if sbe.get("radii_key") is not None
                else float(sbe["radii_scalar"])
            )
            sphere_batches.append(
                AnalyticSphereBatch(
                    name=str(sbe["name"]),
                    centers=np.asarray(z[sbe["c_key"]], dtype=np.float32),
                    radii=radii,
                    material=_mat_from_dict(sbe["material"]),
                )
            )

    cam_d = data["camera"]
    return RenderSceneIR(
        group_id=str(data["group_id"]),
        meshes=meshes,
        sphere_batches=sphere_batches,
        camera=CameraSpec(
            eye=(float(cam_d["eye"][0]), float(cam_d["eye"][1]), float(cam_d["eye"][2])),
            target=(float(cam_d["target"][0]), float(cam_d["target"][1]), float(cam_d["target"][2])),
            up=(float(cam_d["up"][0]), float(cam_d["up"][1]), float(cam_d["up"][2])),
            fov_deg=float(cam_d["fov_deg"]),
            resolution=(int(cam_d["resolution"][0]), int(cam_d["resolution"][1])),
        ),
        lookdev=dict(data.get("lookdev") or {}),
        shadow_catcher_z=data.get("shadow_catcher_z"),
        quality=str(data.get("quality", "publication")),
        samples=data.get("samples"),
        has_transparent_materials=bool(data.get("has_transparent_materials", False)),
        probe_points_3d=data.get("probe_points_3d"),
    )
