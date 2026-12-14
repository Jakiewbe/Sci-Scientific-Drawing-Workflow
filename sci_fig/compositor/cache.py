"""Content-addressed cache, host-path metadata sanitization, and tamper-resistant out-of-band lock store (.locks.json)."""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from PIL import Image

COMPILER_VERSION = "1.3.0"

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
}

_PROTECTED_ID_KEYS = frozenset({"object_id", "node_id", "group_id", "connector_id", "annotation_id"})


def compute_group_hash(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
    evidence_map: Dict[str, Dict[str, Any]],
    color_semantics: Dict[str, str],
    resolved_backend: str,
    render_params: Optional[Dict[str, Any]] = None,
) -> str:
    """Hash all inputs affecting rendered pixels: geometry, transforms, colors (including exact 'color_key'
    and generator defaults), linked evidence files/sha256, resolved render backend, and render parameters."""
    members = [obj_map[oid] for oid in group["member_object_ids"]]
    used_colors: Dict[str, str] = {}
    linked_evidence: Dict[str, Dict[str, Any]] = {}
    for m in members:
        params = m.get("params", {})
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
        ent = entity_map.get(m["entity_id"], {})
        ev_ref = ent.get("evidence_ref")
        if ev_ref and ev_ref in evidence_map:
            ev = evidence_map[ev_ref]
            linked_evidence[ev_ref] = {
                "tier": ev.get("tier"),
                "data_file": ev.get("data_file"),
                "sha256": ev.get("sha256"),
            }
    payload = {
        "compiler_version": COMPILER_VERSION,
        "group": group,
        "members": members,
        "colors": used_colors,
        "linked_evidence": linked_evidence,
        "resolved_backend": resolved_backend,
        "render_params": render_params or {},
    }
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
        "engine", "res", "samples", "spp", "exit_code", "elapsed_ms", "peak_rss_mb",
        "members_count", "parts_count", "vertices", "faces", "has_transparent_materials",
    )
    for k in allowed_scalar:
        if k in meta:
            clean[k] = meta[k]
    if "probe_uvs" in meta and isinstance(meta["probe_uvs"], dict):
        clean["probe_uvs"] = meta["probe_uvs"]
    if "probe_world_coords" in meta and isinstance(meta["probe_world_coords"], dict):
        clean["probe_world_coords"] = meta["probe_world_coords"]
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
    idx: Dict[str, Dict[str, Any]] = {}
    for n in ir.get("layout", {}).get("nodes", []):
        idx[n["node_id"]] = n
    for c in ir.get("layout", {}).get("connectors", []):
        idx[c["connector_id"]] = c
    for a in ir.get("layout", {}).get("annotations", []):
        idx[a["annotation_id"]] = a
    for g in ir.get("geometry_nodes", []):
        idx[g["object_id"]] = g
    for sg in ir.get("scene_groups", []):
        idx[sg["group_id"]] = sg
    return idx


def _deep_merge_override(target: Dict[str, Any], patch: Dict[str, Any], oid: str) -> None:
    """Non-destructively merge nested dict fields (params, transform, camera, lighting) while rejecting ID mutation.

    When a patch swaps `generator` to a different generator name and supplies `params`,
    replace `params` wholesale so parameters from the previous generator do not leak.
    """
    swapping_generator = (
        isinstance(patch.get("generator"), str)
        and isinstance(target.get("generator"), str)
        and patch.get("generator") != target.get("generator")
    )
    for k, v in patch.items():
        if k in _PROTECTED_ID_KEYS and v != target.get(k):
            raise ValueError(f"OVERRIDE_FORBIDDEN user_overrides['{oid}'] cannot mutate identity key '{k}'")
        if k == "params" and swapping_generator:
            target[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(target.get(k), dict):
            _deep_merge_override(target[k], v, oid)
        else:
            target[k] = copy.deepcopy(v)


def _object_digest(obj: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def load_out_of_band_locks(project_dir: Path) -> Dict[str, str]:
    lock_file = project_dir / ".locks.json"
    if not lock_file.exists():
        return {}
    data = json.loads(lock_file.read_text(encoding="utf-8"))
    return dict(data.get("digests", {}))


def save_out_of_band_locks(project_dir: Path, digests: Dict[str, str]) -> Path:
    project_dir.mkdir(parents=True, exist_ok=True)
    lock_file = project_dir / ".locks.json"
    tmp = project_dir / ".locks.tmp.json"
    tmp.write_text(json.dumps({"version": 1, "digests": digests}, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(str(tmp), str(lock_file))
    return lock_file


def unlock_out_of_band_object(project_dir: Path, object_id: str) -> bool:
    """Explicit out-of-band unlock API (used by `sci-fig unlock`). Returns True if removed."""
    digests = load_out_of_band_locks(project_dir)
    if object_id not in digests:
        return False
    del digests[object_id]
    save_out_of_band_locks(project_dir, digests)
    return True


def lock_out_of_band_object(project_dir: Path, ir: Dict[str, Any], object_id: str) -> str:
    """Explicitly record an object's digest in out-of-band .locks.json. Returns the digest."""
    idx = _index_editable_objects(ir)
    if object_id not in idx:
        raise ValueError(f"LOCK_ERROR object '{object_id}' does not exist in Figure IR")
    digests = load_out_of_band_locks(project_dir)
    digest = _object_digest(idx[object_id])
    digests[object_id] = digest
    save_out_of_band_locks(project_dir, digests)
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

    # First, reject any unauthorized silent removal from locked_objects!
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
