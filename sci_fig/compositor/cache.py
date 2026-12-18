"""Content-addressed cache, host-path metadata sanitization, and tamper-resistant out-of-band lock store (.locks.json)."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from PIL import Image

from sci_fig.backends import blender_native, material_library
from sci_fig.backends.lookdev import has_material_presets
from sci_fig.backends.molecule_adapter import resolve_molecule_graph
from sci_fig.compositor.atomic import atomic_commit_files, file_sha256, project_exclusive_lock

COMPILER_VERSION = "1.4.0"

GENERATOR_DEFAULT_COLOR_KEYS: Dict[str, List[str]] = {
    "beaker_liquid": ["precursor_liquid"],
    "core_shell_cutaway": ["core_material", "carbon_shell"],
    "porous_sphere": ["porous_matrix"],
    "hierarchical_porous": ["porous_matrix"],
    "nanosheet_wrinkled": ["nanosheet"],
    "particle_array": ["catalyst_particle", "substrate"],
    "molecule_2d": ["molecule_accent"],
    "substrate_slab": ["substrate"],
    "sei_ring": ["sei_layer"],
    "electrolyte_slab": ["electrolyte"],
    "ion_cluster": ["li_ion"],
    "crystal_cif": ["li_ion", "sei_layer"],
    "membrane_bilayer": ["membrane_head", "membrane_tail"],
}

_PROTECTED_ID_KEYS = frozenset({"object_id", "node_id", "group_id", "connector_id", "annotation_id"})


def _collect_group_geometry_inputs(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    evidence_map: Dict[str, Dict[str, Any]],
    color_semantics: Dict[str, str],
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Extract all geometry- and material-color-affecting inputs for a scene_group."""
    members = [obj_map[oid] for oid in group["member_object_ids"]]
    used_colors: Dict[str, str] = {}
    linked_evidence: Dict[str, Dict[str, Any]] = {}
    resolved_molecules: Dict[str, Dict[str, Any]] = {}
    for m in members:
        params = m.get("params", {})
        if blender_native.is_native_blender_node(m):
            for layer in params.get("layers", []):
                for field in ("color_key", "matrix_color_key"):
                    key = layer.get(field)
                    if key in color_semantics:
                        used_colors[key] = color_semantics[key]
        if m.get("generator") == "molecule_2d":
            resolved_molecules[m["object_id"]] = resolve_molecule_graph(params)
        for def_k in GENERATOR_DEFAULT_COLOR_KEYS.get(m.get("generator", ""), []):
            if def_k in color_semantics:
                used_colors[def_k] = color_semantics[def_k]
        for pk, pv in params.items():
            if (pk == "color_key" or pk.endswith("_color_key")) and isinstance(pv, str) and pv in color_semantics:
                used_colors[pv] = color_semantics[pv]
            elif pk == "element_color_keys" and isinstance(pv, dict):
                for ek, ev_val in pv.items():
                    if isinstance(ev_val, str) and ev_val in color_semantics:
                        used_colors[ev_val] = color_semantics[ev_val]
            elif pk == "polyhedra" and isinstance(pv, dict):
                key = pv.get("color_key")
                if isinstance(key, str) and key in color_semantics:
                    used_colors[key] = color_semantics[key]
        ent = entity_map.get(m["entity_id"], {})
        ev_ref = ent.get("evidence_ref")
        if ev_ref and ev_ref in evidence_map:
            ev = evidence_map[ev_ref]
            linked_evidence[ev_ref] = {
                "tier": ev.get("tier"),
                "data_file": ev.get("data_file"),
                "sha256": ev.get("sha256"),
            }
    out: Dict[str, Any] = {
        "members": members,
        "resolved_molecules": resolved_molecules,
        "colors": used_colors,
        "linked_evidence": linked_evidence,
    }
    # Members already contain seeds, overrides and ordered modifier lists.
    # Keep the legacy payload byte-for-byte identical for all other groups.
    if blender_native.group_requires_blender_native(group, obj_map):
        out["native_geometry_version"] = blender_native.NATIVE_GEOMETRY_VERSION
        out["material_library_version"] = material_library.MATERIAL_LIBRARY_VERSION
    if any(m.get("generator") == "crystal_cif" and "polyhedra" in m.get("params", {}) for m in members):
        out["coordination_geometry_version"] = "2"
    if ext_map:
        linked_exts = {}
        for m in members:
            gen = m.get("generator", "")
            if isinstance(gen, str) and gen.startswith("ext:"):
                eid = gen[4:]
                if eid in ext_map:
                    linked_exts[eid] = {
                        "sha256": ext_map[eid].get("sha256"),
                        "api_version": ext_map[eid].get("api_version"),
                        "entry": ext_map[eid].get("entry"),
                    }
        if linked_exts:
            import numpy as _np
            import trimesh as _tm
            out["extensions"] = linked_exts
            out["ext_runtime"] = {
                "numpy": ".".join(_np.__version__.split(".")[:2]),
                "trimesh": ".".join(_tm.__version__.split(".")[:2]),
            }
            out["ext_colors"] = dict(color_semantics)
    return out


def compute_geometry_hash(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    evidence_map: Dict[str, Dict[str, Any]],
    color_semantics: Dict[str, str],
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> str:
    """Hash ONLY GLB-geometry-affecting inputs (decoupled from camera, lighting, lookdev, quality, and samples)."""
    geom = _collect_group_geometry_inputs(group, obj_map, entity_map, evidence_map, color_semantics, ext_map=ext_map)
    geom_members = []
    for m in geom["members"]:
        mc = {k: v for k, v in m.items() if k != "preferred_render_backend"}
        geom_members.append(mc)
    payload: Dict[str, Any] = {
        "compiler_version": COMPILER_VERSION,
        "group_id": group["group_id"],
        "member_object_ids": list(group["member_object_ids"]),
        "members": geom_members,
        "resolved_molecules": geom["resolved_molecules"],
        "colors": geom["colors"],
        "linked_evidence": geom["linked_evidence"],
    }
    for ek in ("extensions", "ext_runtime", "ext_colors", "native_geometry_version", "material_library_version", "coordination_geometry_version"):
        if ek in geom:
            payload[ek] = geom[ek]
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def compute_group_hash(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    evidence_map: Dict[str, Dict[str, Any]],
    color_semantics: Dict[str, str],
    resolved_backend: str,
    render_params: Optional[Dict[str, Any]] = None,
    resolved_lookdev: Optional[Dict[str, Any]] = None,
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> str:
    """Hash all inputs affecting rendered pixels: geometry, resolved molecule graphs, transforms,
    colors (including exact 'color_key' and generator defaults), linked evidence files/sha256,
    resolved render backend, and render parameters."""
    geom = _collect_group_geometry_inputs(group, obj_map, entity_map, evidence_map, color_semantics, ext_map=ext_map)
    payload: Dict[str, Any] = {
        "compiler_version": COMPILER_VERSION,
        "group": group,
        "members": geom["members"],
        "resolved_molecules": geom["resolved_molecules"],
        "colors": geom["colors"],
        "linked_evidence": geom["linked_evidence"],
        "resolved_backend": resolved_backend,
        "render_params": render_params or {},
    }
    if resolved_lookdev is not None:
        payload["resolved_lookdev"] = resolved_lookdev
    if has_material_presets(resolved_lookdev):
        payload["material_library_version"] = material_library.MATERIAL_LIBRARY_VERSION
    for ek in ("extensions", "ext_runtime", "ext_colors", "native_geometry_version", "material_library_version", "coordination_geometry_version"):
        if ek in geom:
            payload[ek] = geom[ek]
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def verify_png_file(path: Path) -> bool:
    if not path.exists() or path.stat().st_size == 0:
        return False
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im2:
            return im2.width > 0 and im2.height > 0
    except Exception:
        return False


def sanitize_render_meta(meta: Any) -> Dict[str, Any]:
    """Whitelist-only sanitizer removing any host-specific absolute paths before persisting into figure_ir.json."""
    if not isinstance(meta, dict):
        return {}
    clean: Dict[str, Any] = {}
    allowed_scalar = (
        "engine", "runtime", "ospray_version", "persistent", "quality", "res", "samples", "spp",
        "oidn_denoised", "analytic_spheres", "mesh_parts", "shadow_catcher_ignored",
        "worker_isolated", "skipped_glb_for_analytic",
        "exit_code", "elapsed_ms", "peak_rss_mb",
        "members_count", "parts_count", "vertices", "faces", "has_transparent_materials",
        "geometry_hash", "geometry_cache_hit",
    )
    for k in allowed_scalar:
        if k in meta:
            clean[k] = meta[k]
    if "probe_uvs" in meta and isinstance(meta["probe_uvs"], dict):
        clean["probe_uvs"] = meta["probe_uvs"]
    if "probe_world_coords" in meta and isinstance(meta["probe_world_coords"], dict):
        clean["probe_world_coords"] = meta["probe_world_coords"]
    for source in (meta, meta.get("render")):
        if isinstance(source, dict):
            bounds = source.get("native_layer_bounds")
            if isinstance(bounds, dict) and all(
                isinstance(pair, list) and len(pair) == 2
                and all(type(z) in (float, int) and math.isfinite(z) for z in pair) and pair[0] < pair[1]
                for pair in bounds.values()
            ):
                clean["native_layer_bounds"] = bounds
            closed = source.get("native_watertight")
            if isinstance(closed, dict) and all(isinstance(value, bool) for value in closed.values()):
                clean["native_watertight"] = closed
            scatter = source.get("native_scatter")
            if isinstance(scatter, dict) and all(
                isinstance(item, dict)
                and set(item) == {"count", "min_surface_clearance", "shape"}
                and type(item["count"]) is int and item["count"] > 0
                and type(item["min_surface_clearance"]) in (float, int)
                and math.isfinite(item["min_surface_clearance"])
                and item["shape"] in ("sphere", "octahedron", "rod", "faceted_qd")
                for item in scatter.values()
            ):
                clean["native_scatter"] = scatter
            ovis = source.get("overlay_visibility")
            if isinstance(ovis, dict) and all(
                isinstance(k, str) and isinstance(v, list) and all(isinstance(b, bool) for b in v)
                for k, v in ovis.items()
            ):
                clean["overlay_visibility"] = ovis
            oprobes = source.get("overlay_ray_probes")
            if isinstance(oprobes, dict) and all(
                isinstance(k, str) and isinstance(v, list) for k, v in oprobes.items()
            ):
                clean["overlay_ray_probes"] = oprobes
    for sub in ("render", "mesh"):
        if sub in meta and isinstance(meta[sub], dict):
            for k in allowed_scalar:
                if k in meta[sub]:
                    clean[f"{sub}_{k}"] = meta[sub][k]
            if "probe_uvs" in meta[sub] and isinstance(meta[sub]["probe_uvs"], dict):
                clean["probe_uvs"] = meta[sub]["probe_uvs"]
            if "probe_world_coords" in meta[sub] and isinstance(meta[sub]["probe_world_coords"], dict):
                clean["probe_world_coords"] = meta[sub]["probe_world_coords"]
    return clean


def _index_editable_objects(ir: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Index all lockable/editable IR objects, rejecting cross-namespace ID collisions."""
    idx: Dict[str, Dict[str, Any]] = {}

    def _put(key: str, obj: Dict[str, Any], kind: str) -> None:
        if key in idx:
            raise ValueError(f"DUPLICATE_ID editable object ID '{key}' collides across namespaces (duplicate in {kind})")
        idx[key] = obj

    for n in ir.get("layout", {}).get("nodes", []):
        _put(n["node_id"], n, "layout.nodes")
    for c in ir.get("layout", {}).get("connectors", []):
        _put(c["connector_id"], c, "layout.connectors")
    for a in ir.get("layout", {}).get("annotations", []):
        _put(a["annotation_id"], a, "layout.annotations")
    for g in ir.get("geometry_nodes", []):
        _put(g["object_id"], g, "geometry_nodes")
    for sg in ir.get("scene_groups", []):
        _put(sg["group_id"], sg, "scene_groups")
    return idx


def _deep_merge_override(target: Dict[str, Any], patch: Dict[str, Any], oid: str) -> None:
    """Non-destructively merge nested dict fields (params, transform, camera, lighting) while rejecting ID mutation.

    When `patch` explicitly includes `generator` (from replace_geometry) and `params`,
    replace `params` wholesale so parameters from the replaced specification never leak.
    For molecule_2d partial params merges, enforce mutual exclusivity of `smiles` vs `atoms`/`bonds`.
    """
    replacing_geometry = "generator" in patch
    for k, v in patch.items():
        if k in _PROTECTED_ID_KEYS and v != target.get(k):
            raise ValueError(f"OVERRIDE_FORBIDDEN user_overrides['{oid}'] cannot mutate identity key '{k}'")
        if k == "params" and replacing_geometry:
            target[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(target.get(k), dict):
            if k == "params":
                if "smiles" in v and "atoms" not in v:
                    target[k].pop("atoms", None)
                    target[k].pop("bonds", None)
                elif "atoms" in v and "smiles" not in v:
                    target[k].pop("smiles", None)
            _deep_merge_override(target[k], v, oid)
        else:
            target[k] = copy.deepcopy(v)


def _object_digest(obj: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def serialize_out_of_band_locks(digests: Dict[str, str]) -> bytes:
    return json.dumps({"version": 1, "digests": digests}, indent=2, sort_keys=True).encode("utf-8")


def load_out_of_band_locks(project_dir: Path) -> Dict[str, str]:
    lock_file = project_dir / ".locks.json"
    if not lock_file.exists():
        return {}
    data = json.loads(lock_file.read_text(encoding="utf-8"))
    return dict(data.get("digests", {}))


def save_out_of_band_locks(project_dir: Path, digests: Dict[str, str]) -> Path:
    lock_file = project_dir / ".locks.json"
    atomic_commit_files({lock_file: serialize_out_of_band_locks(digests)})
    return lock_file


def unlock_out_of_band_object(project_dir: Path, object_id: str) -> bool:
    """Explicit out-of-band unlock API (used by `sci-fig unlock`).

    Runs inside `project_exclusive_lock` with optimistic SHA-256 verification so unlock cannot
    race with concurrent `sci-fig edit` or `sci-fig build` commits.
    """
    lock_file = project_dir / ".locks.json"
    ir_path = project_dir / "figure_ir.json"

    with project_exclusive_lock(project_dir):
        digests = load_out_of_band_locks(project_dir)
        expected_sha = file_sha256(ir_path)
        found = object_id in digests
        if found:
            del digests[object_id]

        staged: Dict[Path, bytes] = {}
        if ir_path.exists():
            raw_ir = json.loads(ir_path.read_text(encoding="utf-8"))
            if isinstance(raw_ir, dict):
                locked = raw_ir.get("edit_state", {}).get("locked_objects")
                if isinstance(locked, list) and object_id in locked:
                    found = True
                    raw_ir["edit_state"]["locked_objects"] = [x for x in locked if x != object_id]
                    staged[ir_path] = json.dumps(raw_ir, indent=2, ensure_ascii=False).encode("utf-8")

        if not found:
            return False

        staged[lock_file] = serialize_out_of_band_locks(digests)
        atomic_commit_files(
            staged,
            expected_ir_sha256=expected_sha if ir_path.exists() else None,
            ir_path=ir_path if ir_path.exists() else None,
            lock_dir=project_dir,
            _already_locked=True,
        )
        return True


def lock_out_of_band_object(project_dir: Path, ir: Dict[str, Any], object_id: str) -> str:
    """Explicitly record an object's digest in out-of-band .locks.json without silently overwriting a different lock."""
    idx = _index_editable_objects(ir)
    if object_id not in idx:
        raise ValueError(f"LOCK_ERROR object '{object_id}' does not exist in Figure IR")
    digest = _object_digest(idx[object_id])
    with project_exclusive_lock(project_dir):
        digests = load_out_of_band_locks(project_dir)
        if object_id in digests and digests[object_id] != digest:
            raise ValueError(
                f"LOCK_VIOLATION object '{object_id}' is already locked with digest {digests[object_id]} != {digest}; "
                f"unlock explicitly before re-locking"
            )
        digests[object_id] = digest
        atomic_commit_files(
            {project_dir / ".locks.json": serialize_out_of_band_locks(digests)},
            lock_dir=project_dir,
            _already_locked=True,
        )
    return digest


def validate_locks_and_apply_overrides(
    ir: Dict[str, Any],
    project_dir: Path,
    explicit_unlocks: Optional[Set[str]] = None,
) -> tuple[Dict[str, Any], Optional[Dict[str, str]]]:
    """Validate out-of-band .locks.json without mutating disk early, and apply user_overrides.

    Returns `(effective_ir, pending_lock_digests)` where `pending_lock_digests` is non-None
    only if `.locks.json` needs to be updated atomically after all downstream compilation
    and hard-layout checks succeed.
    """
    edit_state = ir.get("edit_state", {})
    locked_ids: List[str] = list(edit_state.get("locked_objects", []))
    overrides = edit_state.get("user_overrides", {})
    unlock_set = set(explicit_unlocks or ())

    raw_index = _index_editable_objects(ir)
    stored_digests = load_out_of_band_locks(project_dir)
    updated_digests = {k: v for k, v in stored_digests.items() if k not in unlock_set}

    # Reject any unauthorized silent removal from locked_objects!
    for oob_id in updated_digests:
        if oob_id not in locked_ids:
            raise ValueError(
                f"LOCK_VIOLATION object '{oob_id}' is locked in out-of-band .locks.json "
                f"but was removed from IR.edit_state.locked_objects; use `sci-fig unlock` to unlock explicitly"
            )

    for lid in locked_ids:
        if lid not in raw_index:
            raise ValueError(f"LOCK_ERROR locked object '{lid}' does not exist in Figure IR")
        cur = _object_digest(raw_index[lid])
        if lid not in updated_digests:
            updated_digests[lid] = cur
        elif updated_digests[lid] != cur:
            raise ValueError(
                f"LOCK_VIOLATION locked object '{lid}' mutated outside user_overrides "
                f"(out-of-band lock digest {updated_digests[lid]} != {cur})"
            )

    pending = updated_digests if updated_digests != stored_digests else None

    eff = copy.deepcopy(ir)
    eff_index = _index_editable_objects(eff)
    for oid, ov in overrides.items():
        if oid in eff_index and isinstance(ov, dict):
            _deep_merge_override(eff_index[oid], ov, oid)
    return eff, pending


def enforce_locks_and_apply_overrides(ir: Dict[str, Any], project_dir: Path) -> Dict[str, Any]:
    """Convenience wrapper that validates locks, persists immediately, and returns effective IR."""
    eff, pending = validate_locks_and_apply_overrides(ir, project_dir)
    if pending is not None:
        save_out_of_band_locks(project_dir, pending)
    return eff
