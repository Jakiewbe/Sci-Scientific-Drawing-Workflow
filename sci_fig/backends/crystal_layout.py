"""Single source of truth for `crystal_cif` atomic coordinates, radii, bonds, unit-cell box & analytic counts."""
from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from sci_fig._optional_deps import require_optional
from sci_fig.backends.material_library import validate_material_preset
from sci_fig.backends.generator_constraints import crystal_atom_count_errors, crystal_supercell
from sci_fig.backends.molecule_adapter import chemical_symbols as _CHEMICAL_SYMBOLS
from sci_fig.ir.validator import resolve_scientific_data_file

_ATOMIC_NUMBERS: Dict[str, int] = {sym: z for z, sym in enumerate(_CHEMICAL_SYMBOLS)}

ELEMENT_PALETTE: Dict[str, str] = {
    "H": "#E2E8F0",
    "Li": "#7B61FF",
    "C": "#475569",
    "N": "#3B82F6",
    "O": "#DC2626",
    "F": "#3BB273",
    "Na": "#8B5CF6",
    "Mg": "#10B981",
    "Al": "#94A3B8",
    "Si": "#D97706",
    "P": "#EA580C",
    "S": "#EAB308",
    "Cl": "#22C55E",
    "Ti": "#64748B",
    "Mn": "#9333EA",
    "Fe": "#C26D4A",
    "Co": "#2563EB",
    "Ni": "#16A34A",
    "Cu": "#B45309",
    "Zn": "#6366F1",
}
FALLBACK_CYCLE: List[str] = ["#3B82F6", "#10B981", "#F59E0B", "#EC4899", "#8B5CF6", "#14B8A6"]


@dataclass
class CrystalAtomGroup:
    symbol: str
    color_hex: str
    radius: float
    positions: np.ndarray  # (K, 3) float64 scaled local coordinates


@dataclass
class CrystalLayout:
    atom_groups: List[CrystalAtomGroup]
    bonds: List[Tuple[np.ndarray, np.ndarray]]  # (p_start, p_end) local coordinates
    cell_edges: List[Tuple[np.ndarray, np.ndarray]]  # 12 unit cell edges when cell valid
    polyhedra: List["CoordinationPolyhedron"]


@dataclass
class CoordinationPolyhedron:
    center: np.ndarray
    vertices: np.ndarray
    faces: np.ndarray
    edges: List[Tuple[np.ndarray, np.ndarray]]
    bond_lengths_A: np.ndarray


def polyhedra_param_errors(params: dict) -> list[str]:
    spec = params.get("polyhedra")
    if not isinstance(spec, dict):
        return ["CRYSTAL_POLYHEDRA_INVALID polyhedra must be an object"]
    errors = []
    fields = {"center", "ligand", "max_bond_A", "coordination", "color_key", "material_preset"}
    if not fields <= spec.keys() or spec.keys() - fields - {"ligand_radius_scale"}:
        errors.append(f"required fields: {sorted(fields)}; optional: ligand_radius_scale")
    radius_scale = spec.get("ligand_radius_scale", 1.)
    if type(radius_scale) not in (int, float) or not .1 <= radius_scale <= 1.:
        errors.append("ligand_radius_scale must be in [0.1, 1]")
    for field in ("center", "ligand"):
        if not isinstance(spec.get(field), str) or spec[field] not in _ATOMIC_NUMBERS:
            errors.append(f"{field} must be an element symbol")
    cutoff = spec.get("max_bond_A")
    if type(cutoff) not in (int, float) or not 0 < cutoff <= 20:
        errors.append("max_bond_A must be in (0, 20] Å")
    coord = spec.get("coordination")
    if type(coord) is not int or not 4 <= coord <= 12:
        errors.append("coordination must be an integer in [4, 12]")
    if not isinstance(spec.get("color_key"), str) or not spec["color_key"].strip():
        errors.append("color_key must name a semantic color")
    errors.extend(validate_material_preset(spec.get("material_preset")))
    for name in ("show_bonds", "show_cell"):
        if name in params and type(params[name]) is not bool:
            errors.append(f"{name} must be boolean")
    return [f"CRYSTAL_POLYHEDRA_INVALID {msg}" for msg in errors]


def compute_coordination_polyhedra(atoms, spec, origin, scale):
    """Use actual ASE sites, including neighboring periodic cells, in Å."""
    scipy_spatial = require_optional(
        "scipy.spatial",
        extra="crystal",
        feature="crystal coordination polyhedra (crystal_cif)",
    )
    ConvexHull = scipy_spatial.ConvexHull
    QhullError = scipy_spatial.QhullError
    cKDTree = scipy_spatial.cKDTree
    pos = atoms.get_positions(wrap=True)
    symbols = np.asarray(atoms.get_chemical_symbols())
    centers, ligands = pos[symbols == spec["center"]], pos[symbols == spec["ligand"]]
    if not len(centers) or not len(ligands):
        raise ValueError("CRYSTAL_POLYHEDRA_INVALID center and ligand elements must occur in the CIF")
    cutoff = float(spec["max_bond_A"])
    cell = atoms.cell.array
    if np.any(atoms.pbc):
        reciprocal = np.linalg.pinv(cell)
        steps = [math.ceil(cutoff * np.linalg.norm(reciprocal[:, i])) if pbc else 0 for i, pbc in enumerate(atoms.pbc)]
        if math.prod(2 * step + 1 for step in steps) * len(ligands) > 200_000:
            raise ValueError("CRYSTAL_POLYHEDRA_INVALID cutoff exceeds the periodic neighbor budget")
        offsets = np.asarray(list(product(*(range(-step, step + 1) for step in steps)))) @ cell
        ligands = (ligands[None, :, :] + offsets[:, None, :]).reshape(-1, 3)
    tree = cKDTree(ligands)
    result = []
    for site, indices in zip(centers, tree.query_ball_point(centers, cutoff + 1e-9, return_sorted=True)):
        vertices = ligands[indices]
        distances = np.linalg.norm(vertices - site, axis=1)
        vertices, distances = vertices[distances > 1e-8], distances[distances > 1e-8]
        if len(vertices) != spec["coordination"]:
            raise ValueError(f"CRYSTAL_POLYHEDRA_INVALID {spec['center']} at {site.tolist()} has "
                             f"{len(vertices)} {spec['ligand']} neighbors within {cutoff:g} Å, expected {spec['coordination']}")
        try:
            hull = ConvexHull(vertices - site)
        except QhullError as exc:
            raise ValueError("CRYSTAL_POLYHEDRA_INVALID coordination has no three-dimensional hull") from exc
        if len(hull.vertices) != len(vertices) or np.any(hull.equations[:, 3] >= 0):
            raise ValueError("CRYSTAL_POLYHEDRA_INVALID ligand vertices must enclose the center")
        faces = hull.simplices.copy()
        a, b, c = vertices[faces].transpose(1, 0, 2)
        reverse = (np.cross(b - a, c - a) * hull.equations[:, :3]).sum(axis=1) < 0
        faces[reverse] = faces[reverse, ::-1]
        incidences = {}
        for index, face in enumerate(faces):
            for i, j in zip(face, np.roll(face, -1)):
                key = (min(i, j), max(i, j))
                incidences.setdefault(key, []).append(index)
        # Suppress diagonals between coplanar triangles.
        edges = [(i, j) for (i, j), (f, g) in sorted(incidences.items())
                 if not np.allclose(hull.equations[f], hull.equations[g], atol=1e-8)]
        model_vertices = (vertices - origin) * scale
        result.append(CoordinationPolyhedron((site - origin) * scale, model_vertices, faces,
                                            [(model_vertices[i], model_vertices[j]) for i, j in edges], distances))
    return result


def _complete_coordination_sites(atom_groups, polyhedra, spec):
    """Match displayed sites to the same periodic coordinates as the hulls."""
    ConvexHull = require_optional(
        "scipy.spatial",
        extra="crystal",
        feature="crystal coordination polyhedra (crystal_cif)",
    ).ConvexHull
    vertices = np.concatenate([poly.vertices for poly in polyhedra])
    centers = np.asarray([poly.center for poly in polyhedra])
    envelope = ConvexHull(vertices).equations
    center, ligand = spec["center"], spec["ligand"]
    for group in atom_groups:
        if group.symbol == ligand:
            sites = np.vstack([centers, vertices]) if center == ligand else vertices
            _, indices = np.unique(np.round(sites, 9), axis=0, return_index=True)
            group.positions = sites[np.sort(indices)]
            group.radius *= spec.get("ligand_radius_scale", 1.)
        elif group.symbol == center:
            group.positions = centers
        else:
            # Preserve real in-cell spectator sites inside the displayed framework.
            inside = np.all(group.positions @ envelope[:, :3].T + envelope[:, 3] <= 1e-9, axis=1)
            group.positions = group.positions[inside]
    return [group for group in atom_groups if len(group.positions)]


def uniform_positive_scale(transform: Optional[Dict[str, Any]]) -> Optional[float]:
    """Return uniform positive scalar scale when `transform.scale` is isotropic, else None."""
    if not transform or "scale" not in transform:
        return 1.0
    s = [float(v) for v in transform["scale"]]
    if len(s) != 3 or min(s) <= 0.0:
        return None
    if max(s) / min(s) > 1.0 + 1e-4:
        return None
    return s[0]


def _resolve_cif_node_atoms(
    node: Dict[str, Any],
    evidence_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    *,
    base_dir: Optional[Path] = None,
) -> Tuple[Any, List[int], str]:
    oid = node["object_id"]
    p = node.get("params", {})
    if "data_file" in p:
        raise ValueError(f"BYPASS_FORBIDDEN crystal_cif '{oid}' must use evidence.data_file, not params.data_file")
    ent = entity_map[node["entity_id"]]
    ev = evidence_map.get(ent.get("evidence_ref", ""), {})
    cif_ref = ev.get("data_file")
    if not cif_ref:
        raise ValueError(f"crystal_cif node '{oid}' missing validated evidence.data_file")
    cif_path = resolve_scientific_data_file(cif_ref, base_dir=base_dir)
    if cif_path is None:
        raise FileNotFoundError(f"CIF file not found or disallowed: {cif_ref}")

    ase_io = require_optional(
        "ase.io",
        extra="crystal",
        feature="CIF crystal structure loading (crystal_cif)",
    )
    atoms = ase_io.read(str(cif_path))
    rep_eff = crystal_supercell(p)
    if rep_eff is None:
        raise ValueError(
            f"CRYSTAL_PARAM_INVALID crystal_cif '{oid}' params.supercell={p.get('supercell', [2, 2, 2])!r} "
            f"must be 3 positive integers in [1, 12]"
        )
    too_large = crystal_atom_count_errors(len(atoms), rep_eff)
    if too_large:
        raise ValueError(f"CRYSTAL_TOO_LARGE crystal_cif '{oid}' {too_large[0]}")
    return atoms, rep_eff, str(cif_ref)


def compute_crystal_cif_layout(
    node: Dict[str, Any],
    colors: Dict[str, str],
    evidence_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    *,
    base_dir: Optional[Path] = None,
) -> CrystalLayout:
    """Single source of truth computing scaled local atom positions, radii, bonds & cell edges for `crystal_cif`."""
    p = node.get("params", {})
    ase_data = require_optional(
        "ase.data",
        extra="crystal",
        feature="CIF crystal structure layout (crystal_cif)",
    )
    cKDTree = require_optional(
        "scipy.spatial",
        extra="crystal",
        feature="CIF crystal structure layout (crystal_cif)",
    ).cKDTree
    atomic_numbers = ase_data.atomic_numbers
    covalent_radii = ase_data.covalent_radii
    atoms, rep_eff, cif_ref = _resolve_cif_node_atoms(
        node, evidence_map, entity_map, base_dir=base_dir
    )
    sc = atoms.repeat(tuple(rep_eff))
    positions = sc.get_positions()
    symbols = sc.get_chemical_symbols()
    if len(positions) == 0:
        raise ValueError(f"CIF file '{cif_ref}' contains zero atoms")

    cell = sc.get_cell().array
    cell_norms = np.linalg.norm(cell, axis=1)
    has_valid_cell = float(np.max(cell_norms)) > 1e-6
    center = 0.5 * np.sum(cell, axis=0) if has_valid_cell else 0.5 * (np.min(positions, axis=0) + np.max(positions, axis=0))
    max_cell = float(np.max(cell_norms)) if has_valid_cell else float(np.max(np.ptp(positions, axis=0)) or 1.0)
    scale = 1.6 / max_cell
    pos_s = (positions - center) * scale

    if len(pos_s) > 1:
        tree = cKDTree(pos_s)
        nn_d, _ = tree.query(pos_s, k=2)
        dmin_scaled = float(max(np.min(nn_d[:, 1]), 0.0))
    else:
        tree = None
        dmin_scaled = None
    r_cap = 0.45 * dmin_scaled if dmin_scaled is not None else None

    unique_syms = sorted(set(symbols), key=lambda s: atomic_numbers.get(s, 999))
    explicit_el_colors = p.get("element_color_keys", {}) if isinstance(p.get("element_color_keys"), dict) else {}

    def _color_for_symbol(sym: str, idx: int) -> str:
        if sym in explicit_el_colors:
            v = explicit_el_colors[sym]
            return colors.get(v, v) if isinstance(v, str) else "#64748B"
        if len(unique_syms) == 2:
            if idx == 0:
                return colors.get(p.get("cation_color_key", "li_ion"), ELEMENT_PALETTE.get(sym, "#7B61FF"))
            return colors.get(p.get("anion_color_key", "sei_layer"), ELEMENT_PALETTE.get(sym, "#3BB273"))
        return ELEMENT_PALETTE.get(sym, FALLBACK_CYCLE[idx % len(FALLBACK_CYCLE)])

    cov_r = {s: float(covalent_radii[atomic_numbers.get(s, 6)]) or 1.0 for s in unique_syms}
    by_sym_pts: Dict[str, List[np.ndarray]] = {s: [] for s in unique_syms}
    for sym, pos in zip(symbols, pos_s):
        by_sym_pts[sym].append(pos)

    atom_groups: List[CrystalAtomGroup] = []
    for idx, sym in enumerate(unique_syms):
        pts_list = by_sym_pts[sym]
        if not pts_list:
            continue
        r_vis = float(np.clip(0.055 + 0.045 * cov_r[sym], 0.072, 0.128))
        if len(unique_syms) == 2 and sym == "Li":
            r_vis = 0.085
        elif len(unique_syms) == 2 and sym == "F":
            r_vis = 0.118
        if r_cap is not None:
            r_vis = max(1e-4, min(r_vis, r_cap))
        atom_groups.append(
            CrystalAtomGroup(
                symbol=sym,
                color_hex=_color_for_symbol(sym, idx),
                radius=float(r_vis),
                positions=np.asarray(pts_list, dtype=np.float64),
            )
        )

    bonds: List[Tuple[np.ndarray, np.ndarray]] = []
    if tree is not None and unique_syms:
        allow_same = len(unique_syms) == 1
        max_cov = max(cov_r.values())
        max_cutoff = 1.25 * (2.0 * max_cov) * scale + 1e-9
        pairs = sorted((min(i, j), max(i, j)) for i, j in tree.query_pairs(r=max_cutoff))
        for i, j in pairs:
            si, sj = symbols[i], symbols[j]
            if not allow_same and si == sj:
                continue
            cutoff_s = 1.25 * (cov_r[si] + cov_r[sj]) * scale
            dist = float(np.linalg.norm(pos_s[j] - pos_s[i]))
            if 1e-4 < dist < cutoff_s:
                bonds.append((pos_s[i].copy(), pos_s[j].copy()))

    cell_edges: List[Tuple[np.ndarray, np.ndarray]] = []
    if has_valid_cell:
        corners_f = np.array([[i, j, k] for i in (0, 1) for j in (0, 1) for k in (0, 1)], dtype=np.float64)
        corners = (corners_f @ cell - center) * scale
        for a, b in [(0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3), (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7)]:
            vec = corners[b] - corners[a]
            if float(np.linalg.norm(vec)) > 1e-5:
                cell_edges.append((corners[a].copy(), corners[b].copy()))

    polyhedra = []
    if "polyhedra" in p:
        errors = polyhedra_param_errors(p)
        if errors:
            raise ValueError("; ".join(errors))
        polyhedra = compute_coordination_polyhedra(sc, p["polyhedra"], center, scale)
        atom_groups = _complete_coordination_sites(atom_groups, polyhedra, p["polyhedra"])
        bonds = [(poly.center, site) for poly in polyhedra for site in poly.vertices] if p.get("show_bonds", True) else []
        if not p.get("show_cell", True):
            cell_edges = []
    return CrystalLayout(atom_groups=atom_groups, bonds=bonds, cell_edges=cell_edges, polyhedra=polyhedra)


def estimate_analytic_sphere_count(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    evidence_map: Dict[str, Dict[str, Any]],
    *,
    base_dir: Optional[Path] = None,
) -> Tuple[int, bool]:
    """Return `(total_spheres, all_members_analytic)` without triangulating any meshes.

    Eligible generators are `crystal_cif` and `ion_cluster` with uniform positive scale.
    Returns `(0, False)` cleanly if any check or file resolution fails so downstream validation handles errors.
    """
    mids = group.get("member_object_ids") or []
    if not mids:
        return 0, False
    total = 0
    all_analytic = True
    for oid in mids:
        node = obj_map.get(oid)
        if not isinstance(node, dict):
            return 0, False
        gen = node.get("generator", "")
        if gen not in ("crystal_cif", "ion_cluster"):
            all_analytic = False
            continue
        if uniform_positive_scale(node.get("transform")) is None:
            all_analytic = False
            continue
        p = node.get("params", {})
        if gen == "ion_cluster":
            coords = p.get("coords", [[0.0, 0.0, 0.0]])
            total += len(coords) if isinstance(coords, list) else 1
        else:
            try:
                atoms, rep_eff, _ = _resolve_cif_node_atoms(
                    node, evidence_map, entity_map, base_dir=base_dir
                )
                total += int(len(atoms)) * int(math.prod(rep_eff))
            except Exception:
                return 0, False
    return int(total), bool(all_analytic)
