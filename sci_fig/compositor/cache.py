"""Content-addressed cache, host-path metadata sanitization, and tamper-resistant out-of-band lock store (.locks.json)."""
from __future__ import annotations

import base64
import collections
import copy
import hashlib
import io
import json
import math
import os
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from xml.etree import ElementTree as ET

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
            from sci_fig._optional_deps import require_optional

            _tm = require_optional(
                "trimesh",
                extra="mesh",
                feature="Python mesh extension caching",
            )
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


# ---------------------------------------------------------------------------
# Overlay-Only Incremental Base-Layer Cache (external_image & external_svg)
# ---------------------------------------------------------------------------

OPEN_LAYER_CACHE_VERSION = "1"
MAX_OPEN_LAYER_LRU_ENTRIES = 64
MAX_OPEN_LAYER_LRU_BYTES = 128 * 1024 * 1024  # 128 MiB in-process cap
_HEX_SHA_PREFIX_RE = re.compile(r"^[0-9a-fA-F]{16,64}$")


class _SizedLruCache:
    """Thread-safe bounded in-process LRU cache for prepared open-canvas base layers."""

    def __init__(self, max_entries: int = MAX_OPEN_LAYER_LRU_ENTRIES, max_bytes: int = MAX_OPEN_LAYER_LRU_BYTES) -> None:
        self._max_entries = max(1, int(max_entries))
        self._max_bytes = max(1024 * 1024, int(max_bytes))
        self._lock = threading.RLock()
        self._items: "collections.OrderedDict[str, Tuple[Any, int]]" = collections.OrderedDict()
        self._total_bytes: int = 0

    def get(self, key: str) -> Any:
        with self._lock:
            pair = self._items.get(key)
            if pair is None:
                return None
            self._items.move_to_end(key)
            return pair[0]

    def put(self, key: str, value: Any, size_bytes: int) -> None:
        sz = max(0, int(size_bytes))
        if sz > self._max_bytes:
            return
        with self._lock:
            old = self._items.pop(key, None)
            if old is not None:
                self._total_bytes -= old[1]
            self._items[key] = (value, sz)
            self._total_bytes += sz
            while len(self._items) > self._max_entries or self._total_bytes > self._max_bytes:
                _, (_, ev_sz) = self._items.popitem(last=False)
                self._total_bytes -= ev_sz

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._total_bytes = 0

    def stats(self) -> Dict[str, int]:
        with self._lock:
            return {"entries": len(self._items), "bytes": self._total_bytes}


_OPEN_IMAGE_LRU = _SizedLruCache()
_OPEN_SVG_LRU = _SizedLruCache()


def clear_open_layer_cache() -> None:
    """Clear in-process LRU caches for prepared external_image and external_svg base layers."""
    _OPEN_IMAGE_LRU.clear()
    _OPEN_SVG_LRU.clear()


def open_layer_cache_stats() -> Dict[str, Dict[str, int]]:
    """Return in-process LRU cache telemetry for external_image and external_svg layers."""
    return {
        "external_image": _OPEN_IMAGE_LRU.stats(),
        "external_svg": _OPEN_SVG_LRU.stats(),
    }


def resolve_open_layer_cache_dir(project_dir: Optional[Path]) -> Optional[Path]:
    """Safely resolve `<project_dir>/.cache/open_layers` rejecting symlinks escaping `project_dir`."""
    if project_dir is None:
        return None
    try:
        proj_root = Path(project_dir).resolve()
        dot_cache = proj_root / ".cache"
        if dot_cache.is_symlink():
            return None
        open_layers = dot_cache / "open_layers"
        if open_layers.is_symlink():
            return None
        resolved = open_layers.resolve()
        resolved.relative_to(proj_root)
        return resolved
    except Exception:
        return None


def _atomic_write_bytes(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(str(tmp_path), str(dest))
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _normalized_open_params(params: Dict[str, Any], file_key: str) -> Dict[str, Any]:
    norm = {k: v for k, v in params.items() if k != file_key}
    raw_path = params.get(file_key)
    if isinstance(raw_path, str):
        norm["_file_ext"] = Path(raw_path).suffix.lower()
    return norm


def compute_external_image_layer_key(
    source_sha256: str,
    params: Dict[str, Any],
    rect: Sequence[float],
    tier: str,
    name: str,
) -> str:
    """Content-addressed cache key for a prepared external_image layer."""
    payload = {
        "cache_version": OPEN_LAYER_CACHE_VERSION,
        "compiler_version": COMPILER_VERSION,
        "kind": "external_image",
        "file_sha256": str(source_sha256).lower(),
        "params": _normalized_open_params(params, "image_file"),
        "rect": list(rect),
        "tier": str(tier),
        "name": str(name),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def compute_external_svg_layer_key(
    source_sha256: str,
    params: Dict[str, Any],
    rect: Sequence[float],
    vector_id: str,
    oid: str,
    dpi: int,
) -> str:
    """Content-addressed cache key for a prepared external_svg layer (SVG + PPTX raster)."""
    payload = {
        "cache_version": OPEN_LAYER_CACHE_VERSION,
        "compiler_version": COMPILER_VERSION,
        "kind": "external_svg",
        "file_sha256": str(source_sha256).lower(),
        "params": _normalized_open_params(params, "svg_file"),
        "rect": list(rect),
        "vector_id": str(vector_id),
        "oid": str(oid),
        "dpi": max(320, int(dpi)),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def _et_to_dict(el: ET.Element) -> Dict[str, Any]:
    """Serialize ElementTree node preserving literal attribute names (e.g. xlink:href, xmlns:xlink)."""
    return {
        "t": el.tag,
        "a": list(el.attrib.items()),
        "x": el.text,
        "l": el.tail,
        "c": [_et_to_dict(ch) for ch in el],
    }


def _et_from_dict(data: Dict[str, Any]) -> ET.Element:
    el = ET.Element(data["t"], dict(data["a"]))
    el.text = data["x"]
    el.tail = data["l"]
    for ch in data["c"]:
        el.append(_et_from_dict(ch))
    return el


@dataclass(frozen=True)
class CachedImageLayer:
    """Pre-encoded external_image layer with byte-identical SVG and PPTX emitters."""

    key: str
    name: str
    tier: str
    rect: Tuple[Any, Any, Any, Any]
    crop: Tuple[Any, Any]
    clip: str
    fit: str
    color: str
    stroke: Any
    radius: Any
    source: bytes
    png_b64: str

    def byte_size(self) -> int:
        return len(self.source) + len(self.png_b64)

    def svg(self, parent: ET.Element, defs: ET.Element) -> None:
        x, y, w, h = self.rect
        rect = dict(x=str(x), y=str(y), width=str(w), height=str(h))
        attrs = {
            **rect,
            "id": self.name,
            "data-evidence-tier": self.tier,
            "xlink:href": "data:image/png;base64," + self.png_b64,
            "preserveAspectRatio": {"contain": "xMidYMid meet", "cover": "xMidYMid slice", "fill": "none"}[self.fit],
        }
        tag, outline = "rect", rect
        if self.clip == "circle":
            d = min(w, h)
            tag, outline = "circle", dict(cx=str(x + w / 2), cy=str(y + h / 2), r=str(d / 2))
        if self.clip == "oval":
            tag, outline = "ellipse", dict(cx=str(x + w / 2), cy=str(y + h / 2), rx=str(w / 2), ry=str(h / 2))
        if self.clip == "rounded":
            outline = dict(rect, rx=str(self.radius), ry=str(self.radius))
        if self.clip != "none":
            clip_id = "clip_" + self.name
            ET.SubElement(ET.SubElement(defs, "clipPath", id=clip_id), tag, outline)
            attrs["clip-path"] = f"url(#{clip_id})"
        ET.SubElement(parent, "image", attrs)
        if self.stroke:
            ET.SubElement(
                parent,
                tag,
                {**outline, "fill": "none", "stroke": self.color, "stroke-width": str(self.stroke * 25.4 / 72)},
            )

    def pptx(self, slide: Any) -> Any:
        from pptx.dml.color import RGBColor
        from pptx.oxml.xmlchemy import OxmlElement
        from pptx.util import Mm, Pt

        from sci_fig.compositor.chem_text import hex_to_rgb

        pic = slide.shapes.add_picture(io.BytesIO(self.source), *(Mm(v) for v in self.rect))
        pic.name = self.name
        pic._element.nvPicPr.cNvPr.set("descr", f"evidence-tier:{self.tier}")
        pic.crop_left = pic.crop_right = self.crop[0]
        pic.crop_top = pic.crop_bottom = self.crop[1]
        geom = pic._element.spPr.find("{*}prstGeom")
        if self.clip != "none":
            geom.set("prst", "ellipse" if self.clip in ("circle", "oval") else "roundRect")
        if self.clip == "rounded":
            guide = OxmlElement("a:gd")
            guide.set("name", "adj")
            guide.set("fmla", f"val {round(100000 * self.radius / min(self.rect[2:]))}")
            geom.find("{*}avLst").append(guide)
        if self.stroke:
            pic.line.color.rgb = RGBColor(*hex_to_rgb(self.color))
            pic.line.width = Pt(self.stroke)
        return pic


def _load_image_layer_from_disk(cache_dir: Path, key: str) -> Optional[CachedImageLayer]:
    meta_path = cache_dir / f"img_{key}.meta.json"
    src_path = cache_dir / f"img_{key}.src"
    b64_path = cache_dir / f"img_{key}.b64"
    if not (meta_path.is_file() and src_path.is_file() and b64_path.is_file()):
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("version") != OPEN_LAYER_CACHE_VERSION or meta.get("key") != key:
            return None
        src_bytes = src_path.read_bytes()
        b64_bytes = b64_path.read_bytes()
        if (
            hashlib.sha256(src_bytes).hexdigest() != meta.get("source_sha256")
            or hashlib.sha256(b64_bytes).hexdigest() != meta.get("png_b64_sha256")
        ):
            return None
        rect = meta["rect"]
        crop = meta["crop"]
        if len(rect) != 4 or len(crop) != 2:
            return None
        return CachedImageLayer(
            key=key,
            name=str(meta["name"]),
            tier=str(meta["tier"]),
            rect=(rect[0], rect[1], rect[2], rect[3]),
            crop=(crop[0], crop[1]),
            clip=str(meta["clip"]),
            fit=str(meta["fit"]),
            color=str(meta["color"]),
            stroke=meta["stroke"],
            radius=meta["radius"],
            source=src_bytes,
            png_b64=b64_bytes.decode("ascii"),
        )
    except Exception:
        return None


def _save_image_layer_to_disk(cache_dir: Path, layer: CachedImageLayer) -> None:
    try:
        b64_bytes = layer.png_b64.encode("ascii")
        _atomic_write_bytes(cache_dir / f"img_{layer.key}.src", layer.source)
        _atomic_write_bytes(cache_dir / f"img_{layer.key}.b64", b64_bytes)
        meta = {
            "version": OPEN_LAYER_CACHE_VERSION,
            "key": layer.key,
            "name": layer.name,
            "tier": layer.tier,
            "rect": list(layer.rect),
            "crop": list(layer.crop),
            "clip": layer.clip,
            "fit": layer.fit,
            "color": layer.color,
            "stroke": layer.stroke,
            "radius": layer.radius,
            "source_sha256": hashlib.sha256(layer.source).hexdigest(),
            "png_b64_sha256": hashlib.sha256(b64_bytes).hexdigest(),
        }
        _atomic_write_bytes(
            cache_dir / f"img_{layer.key}.meta.json",
            json.dumps(meta, sort_keys=True, ensure_ascii=False).encode("utf-8"),
        )
    except OSError:
        pass


def get_or_build_cached_image_layer(
    params: Dict[str, Any],
    base_dir: Optional[Path],
    rect: Sequence[Any],
    name: str,
    tier: str,
    *,
    cache_dir: Optional[Path] = None,
    use_cache: bool = True,
) -> Tuple[CachedImageLayer, bool]:
    """Return `(CachedImageLayer, cache_hit)` for an external_image node.

    Always verifies source file path containment and SHA-256 on disk before
    accepting a cache hit so any underlying file edit invalidates immediately.
    """
    from sci_fig.backends.open_assets import IMAGE_TYPES, resolve_asset
    from sci_fig.compositor.open_canvas import Picture

    resolved = resolve_asset(base_dir, params["image_file"], IMAGE_TYPES)
    actual_sha = file_sha256(resolved)
    if not actual_sha:
        raise ValueError("Invalid external image")
    if str(params.get("image_sha256", actual_sha)).lower() != actual_sha:
        raise ValueError("image_sha256 mismatch")

    key = compute_external_image_layer_key(actual_sha, params, rect, tier, name)
    if use_cache:
        mem = _OPEN_IMAGE_LRU.get(key)
        if isinstance(mem, CachedImageLayer):
            return mem, True
        if cache_dir is not None:
            disk = _load_image_layer_from_disk(cache_dir, key)
            if disk is not None:
                _OPEN_IMAGE_LRU.put(key, disk, disk.byte_size())
                return disk, True

    pic = Picture(params, base_dir, rect, name, tier)
    layer = CachedImageLayer(
        key=key,
        name=pic.name,
        tier=pic.tier,
        rect=pic.rect,
        crop=pic.crop,
        clip=pic.clip,
        fit=pic.fit,
        color=pic.color,
        stroke=pic.stroke,
        radius=pic.radius,
        source=pic.source,
        png_b64=base64.b64encode(pic.png).decode("ascii"),
    )
    if use_cache:
        _OPEN_IMAGE_LRU.put(key, layer, layer.byte_size())
        if cache_dir is not None:
            _save_image_layer_to_disk(cache_dir, layer)
    return layer, False


@dataclass(frozen=True)
class CachedExternalSvgLayer:
    """Pre-sanitized external_svg panel (exact SVG ElementTree + PPTX raster PNG/SVG)."""

    key: str
    oid: str
    vector_id: str
    panel_tree: Dict[str, Any]
    pptx_rect: Tuple[float, float, float, float]
    pptx_svg_bytes: bytes
    pptx_png_bytes: bytes

    def build_svg_panel(self) -> ET.Element:
        return _et_from_dict(self.panel_tree)

    def byte_size(self) -> int:
        return len(self.pptx_svg_bytes) + len(self.pptx_png_bytes) + 4096


def _load_svg_layer_from_disk(cache_dir: Path, key: str) -> Optional[CachedExternalSvgLayer]:
    meta_path = cache_dir / f"svg_{key}.meta.json"
    png_path = cache_dir / f"svg_{key}.pptx.png"
    svg_path = cache_dir / f"svg_{key}.pptx.svg"
    if not (meta_path.is_file() and png_path.is_file() and svg_path.is_file()):
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("version") != OPEN_LAYER_CACHE_VERSION or meta.get("key") != key:
            return None
        png_bytes = png_path.read_bytes()
        svg_bytes = svg_path.read_bytes()
        if (
            hashlib.sha256(png_bytes).hexdigest() != meta.get("pptx_png_sha256")
            or hashlib.sha256(svg_bytes).hexdigest() != meta.get("pptx_svg_sha256")
        ):
            return None
        pr = meta["pptx_rect"]
        if len(pr) != 4:
            return None
        return CachedExternalSvgLayer(
            key=key,
            oid=str(meta["oid"]),
            vector_id=str(meta["vector_id"]),
            panel_tree=meta["panel_tree"],
            pptx_rect=(float(pr[0]), float(pr[1]), float(pr[2]), float(pr[3])),
            pptx_svg_bytes=svg_bytes,
            pptx_png_bytes=png_bytes,
        )
    except Exception:
        return None


def _save_svg_layer_to_disk(cache_dir: Path, layer: CachedExternalSvgLayer) -> None:
    try:
        _atomic_write_bytes(cache_dir / f"svg_{layer.key}.pptx.png", layer.pptx_png_bytes)
        _atomic_write_bytes(cache_dir / f"svg_{layer.key}.pptx.svg", layer.pptx_svg_bytes)
        meta = {
            "version": OPEN_LAYER_CACHE_VERSION,
            "key": layer.key,
            "oid": layer.oid,
            "vector_id": layer.vector_id,
            "panel_tree": layer.panel_tree,
            "pptx_rect": list(layer.pptx_rect),
            "pptx_png_sha256": hashlib.sha256(layer.pptx_png_bytes).hexdigest(),
            "pptx_svg_sha256": hashlib.sha256(layer.pptx_svg_bytes).hexdigest(),
        }
        _atomic_write_bytes(
            cache_dir / f"svg_{layer.key}.meta.json",
            json.dumps(meta, sort_keys=True, ensure_ascii=False).encode("utf-8"),
        )
    except OSError:
        pass


def get_or_build_cached_external_svg_layer(
    params: Dict[str, Any],
    base_dir: Optional[Path],
    rect: Sequence[float],
    vector_id: str,
    oid: str,
    dpi: int,
    *,
    cache_dir: Optional[Path] = None,
    use_cache: bool = True,
) -> Tuple[CachedExternalSvgLayer, bool]:
    """Return `(CachedExternalSvgLayer, cache_hit)` for an external_svg node.

    Caches sanitized inline SVG panel tree, PPTX SVG blip bytes, and Chrome-rasterized
    PPTX fallback PNG bytes keyed by actual file SHA-256 + params + rect + vector_id + oid + dpi.
    """
    from sci_fig.backends.external_svg import (
        ExternalSvgError,
        SVG_NS,
        load_external_svg,
        place_external_svg,
        rasterize_external_svg_to_png,
        resolve_external_svg_file,
    )

    svg_path = resolve_external_svg_file(params.get("svg_file"), base_dir)
    if svg_path is None:
        raise ExternalSvgError(
            "EXTERNAL_SVG_INVALID_PATH",
            "svg_file must resolve inside its allowed root to a relative .svg file",
        )
    actual_sha = file_sha256(svg_path)
    if not actual_sha:
        raise ExternalSvgError("EXTERNAL_SVG_INVALID_PATH", f"could not read {svg_path.name}")
    expected_sha = params.get("svg_sha256", "")
    if (
        not isinstance(expected_sha, str)
        or not _HEX_SHA_PREFIX_RE.fullmatch(expected_sha)
        or not actual_sha.startswith(expected_sha.lower())
    ):
        raise ExternalSvgError(
            "EXTERNAL_SVG_HASH_MISMATCH",
            f"{svg_path.name} has SHA-256 prefix {actual_sha[:16]}",
        )

    key = compute_external_svg_layer_key(actual_sha, params, rect, vector_id, oid, dpi)
    if use_cache:
        mem = _OPEN_SVG_LRU.get(key)
        if isinstance(mem, CachedExternalSvgLayer):
            return mem, True
        if cache_dir is not None:
            disk = _load_svg_layer_from_disk(cache_dir, key)
            if disk is not None:
                _OPEN_SVG_LRU.put(key, disk, disk.byte_size())
                return disk, True

    box = (rect[0], rect[1], rect[2], rect[3])
    inspection_svg = load_external_svg(params, base_dir, repr((vector_id, oid)))
    place_external_svg(inspection_svg, params, box)
    panel = ET.Element(
        "g",
        {
            "id": f"external_svg_{vector_id}_{oid}",
            "data-external-svg": "true",
            "data-object-id": oid,
            "data-placement-id": vector_id,
            "data-plotting-tool": params["plotting_tool"],
            "data-svg-sha256": params["svg_sha256"],
            "data-editability-svg": "vector_inline",
            "data-editability-pptx": "whole_panel_movable",
            "data-text-mode": inspection_svg.text_mode,
            "data-text-editability-verified": str(inspection_svg.text_editability_verified).lower(),
        },
    )
    panel.append(inspection_svg.root)

    inspection_pptx = load_external_svg(params, base_dir, oid)
    px, py, pw, ph = place_external_svg(inspection_pptx, params, box)
    inspection_pptx.root.attrib.update({"xmlns": SVG_NS, "x": "0", "y": "0"})
    pptx_svg_text = ET.tostring(inspection_pptx.root, encoding="unicode")
    pptx_png_bytes = rasterize_external_svg_to_png(pptx_svg_text, pw, ph, dpi)

    layer = CachedExternalSvgLayer(
        key=key,
        oid=oid,
        vector_id=vector_id,
        panel_tree=_et_to_dict(panel),
        pptx_rect=(px, py, pw, ph),
        pptx_svg_bytes=pptx_svg_text.encode("utf-8"),
        pptx_png_bytes=pptx_png_bytes,
    )
    if use_cache:
        _OPEN_SVG_LRU.put(key, layer, layer.byte_size())
        if cache_dir is not None:
            _save_svg_layer_to_disk(cache_dir, layer)
    return layer, False
