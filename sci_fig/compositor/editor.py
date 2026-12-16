"""Atomic, lock-preserving incremental local editing engine for Figure IR v1 projects.

Supports all Phase 3 incremental editing workflows (E1-E8):
  - set_param (direct value or multiplicative scale, e.g. shell_thickness * 1.3)
  - set_color (updates visual_direction.color_semantics + invalidates dependent caches + syncs legend)
  - set_camera (updates scene_group camera + recomputes 3D->2D leader anchors)
  - move_node (absolute x/y/w/h or relative dx/dy, preserving connector bindings)
  - set_text (updates entity name/formula, relation label/conditions, node label/sublabel, annotation, or title)
  - replace_geometry (swaps a single node's generator/params/seed while keeping all other locks & overrides)
  - set_modality (switches vector_2d / 2.5d / hybrid_3d / full_3d without altering scientific semantics)
  - lock / unlock (transactional lock & re-lock updates committed atomically with project deliverables)
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
import math
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

from sci_fig.compositor.atomic import atomic_commit_files, file_sha256
from sci_fig.compositor.cache import (
    _deep_merge_override,
    _index_editable_objects,
    load_out_of_band_locks,
    serialize_out_of_band_locks,
    validate_locks_and_apply_overrides,
)
from sci_fig.compositor.compiler import check_effective_ir_layout_hard_constraints, compile_figure_v1
from sci_fig.ir.ssot import resolve_ssot_layout
from sci_fig.ir.validator import validate_ir_v1

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_VALID_MODALITIES = frozenset({"vector_2d", "2.5d", "hybrid_3d", "full_3d"})
_VALID_TEXT_FIELDS = {
    "entity": frozenset({"name", "formula", "kind"}),
    "relation": frozenset({"label", "conditions", "relation_type"}),
    "node": frozenset({"label", "sublabel"}),
    "annotation": frozenset({"text", "semantic_color_key", "text_color"}),
    "title": frozenset({"title"}),
}


def _require_bool_field(op_spec: Dict[str, Any], field: str, default: bool = False) -> bool:
    """Strictly require a JSON boolean when `field` is present (rejects null, strings, ints)."""
    if field not in op_spec:
        return default
    val = op_spec[field]
    if not isinstance(val, bool):
        raise ValueError(f"EDIT_ERROR '{field}' must be a JSON boolean (true/false), got {val!r}")
    return val


def _require_finite_number(val: Any, label: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"EDIT_ERROR '{label}' must be a finite number, got {val!r}")
    fval = float(val)
    if not math.isfinite(fval):
        raise ValueError(f"EDIT_ERROR '{label}' must be finite, got {val!r}")
    return fval


def _require_vec3(val: Any, label: str) -> List[float]:
    if not isinstance(val, list) or len(val) != 3:
        raise ValueError(f"EDIT_ERROR '{label}' must be a 3-element numeric list, got {val!r}")
    return [_require_finite_number(v, f"{label}[{i}]") for i, v in enumerate(val)]


def _ensure_not_locked_or_override(
    oid: str,
    locked_set: Set[str],
    via_override: bool,
    op_name: str,
) -> None:
    if oid in locked_set and not via_override:
        raise ValueError(
            f"LOCK_VIOLATION cannot run '{op_name}' directly on locked object '{oid}'; "
            f"pass via_override=True to record a non-destructive override or unlock explicitly first"
        )


def _record_override(ir: Dict[str, Any], oid: str, patch: Dict[str, Any]) -> None:
    overrides = ir.setdefault("edit_state", {}).setdefault("user_overrides", {})
    existing = overrides.get(oid)
    if not isinstance(existing, dict):
        overrides[oid] = copy.deepcopy(patch)
    else:
        _deep_merge_override(existing, patch, oid)


def _effective_object_view(ir: Dict[str, Any], oid: str) -> Dict[str, Any]:
    """Return a deep-copied object with any existing user_overrides merged in (read-only view)."""
    idx = _index_editable_objects(ir)
    if oid not in idx:
        raise ValueError(f"EDIT_ERROR object '{oid}' does not exist in Figure IR")
    obj = copy.deepcopy(idx[oid])
    ov = ir.get("edit_state", {}).get("user_overrides", {}).get(oid)
    if isinstance(ov, dict):
        _deep_merge_override(obj, ov, oid)
    return obj


def _infer_existing_render_state(ir: Dict[str, Any]) -> tuple[Optional[int], Optional[str]]:
    """Infer previously used render samples and quality from edit_state.render_cache so default edits preserve cache hits."""
    cache = ir.get("edit_state", {}).get("render_cache", {})
    if not isinstance(cache, dict):
        return None, None
    found_samples: Optional[int] = None
    found_quality: Optional[str] = None
    for entry in cache.values():
        if not isinstance(entry, dict):
            continue
        rm = entry.get("render_meta", {})
        if isinstance(rm, dict):
            if found_samples is None:
                s = rm.get("render_samples", rm.get("samples"))
                if isinstance(s, int) and not isinstance(s, bool) and s > 0:
                    found_samples = s
            if found_quality is None:
                q = rm.get("render_quality", rm.get("quality"))
                if isinstance(q, str) and q in ("publication", "draft"):
                    found_quality = q
    return found_samples, found_quality


def _apply_single_operation(
    work_ir: Dict[str, Any],
    op_spec: Dict[str, Any],
    explicit_unlocks: Set[str],
    stored_oob_locks: Dict[str, str],
) -> Dict[str, Any]:
    if not isinstance(op_spec, dict) or not isinstance(op_spec.get("op"), str):
        raise ValueError(f"EDIT_ERROR each operation must be a dict with string 'op', got {op_spec!r}")
    op = op_spec["op"]
    edit_state = work_ir.setdefault("edit_state", {"locked_objects": [], "user_overrides": {}, "render_cache": {}})
    locked_list: List[str] = edit_state.setdefault("locked_objects", [])
    locked_set = set(locked_list)

    if op == "lock":
        oid = str(op_spec.get("object_id", "")).strip()
        if not oid:
            raise ValueError("EDIT_ERROR 'lock' requires non-empty 'object_id'")
        idx = _index_editable_objects(work_ir)
        if oid not in idx:
            raise ValueError(f"LOCK_ERROR object '{oid}' does not exist in Figure IR")
        if oid not in locked_set:
            locked_list.append(oid)
        # NOTE: Do NOT discard `oid` from `explicit_unlocks`! If this same batch executed
        # `unlock -> modify -> lock`, keeping `oid` in `explicit_unlocks` tells the lock
        # validator to replace the stale pre-batch digest with the new post-edit digest.
        return {"op": "lock", "object_id": oid}

    if op == "unlock":
        oid = str(op_spec.get("object_id", "")).strip()
        if not oid:
            raise ValueError("EDIT_ERROR 'unlock' requires non-empty 'object_id'")
        if oid not in locked_set and oid not in stored_oob_locks:
            raise ValueError(f"UNLOCK_NOT_FOUND object '{oid}' is not locked")
        edit_state["locked_objects"] = [x for x in locked_list if x != oid]
        explicit_unlocks.add(oid)
        return {"op": "unlock", "object_id": oid}

    if op == "set_param":
        oid = str(op_spec.get("object_id", "")).strip()
        key = str(op_spec.get("key", "")).strip()
        via_override = _require_bool_field(op_spec, "via_override", default=False)
        if not oid or not key:
            raise ValueError("EDIT_ERROR 'set_param' requires 'object_id' and 'key'")
        obj_map = {g["object_id"]: g for g in work_ir.get("geometry_nodes", [])}
        if oid not in obj_map:
            raise ValueError(f"EDIT_ERROR geometry_node '{oid}' not found")
        _ensure_not_locked_or_override(oid, locked_set, via_override, op)
        if not via_override:
            ov_obj = edit_state.get("user_overrides", {}).get(oid)
            if isinstance(ov_obj, dict) and "generator" in ov_obj:
                raise ValueError(
                    f"OVERRIDE_CONFLICT object '{oid}' has an active user_overrides generator replacement; "
                    f"pass via_override=True to edit overridden params or replace base geometry directly"
                )
        if "scale" in op_spec and "value" in op_spec:
            raise ValueError("EDIT_ERROR 'set_param' accepts either 'value' or 'scale', not both")
        if "scale" in op_spec:
            factor = _require_finite_number(op_spec["scale"], "scale")
            eff_obj = _effective_object_view(work_ir, oid)
            cur_val = eff_obj.get("params", {}).get(key)
            cur_num = _require_finite_number(cur_val, f"{oid}.params.{key}")
            new_val: Any = round(cur_num * factor, 6)
        elif "value" in op_spec:
            new_val = copy.deepcopy(op_spec["value"])
        else:
            raise ValueError("EDIT_ERROR 'set_param' requires 'value' or 'scale'")

        if via_override:
            _record_override(work_ir, oid, {"params": {key: new_val}})
        else:
            base_params = obj_map[oid].setdefault("params", {})
            base_params[key] = new_val
            # Enforce molecule_2d smiles <-> atoms/bonds mutual exclusion on direct base edits too!
            if obj_map[oid].get("generator") == "molecule_2d":
                if key == "smiles":
                    base_params.pop("atoms", None)
                    base_params.pop("bonds", None)
                elif key == "atoms":
                    base_params.pop("smiles", None)
            ov_p = edit_state.get("user_overrides", {}).get(oid, {}).get("params")
            if isinstance(ov_p, dict):
                ov_p.pop(key, None)
                if obj_map[oid].get("generator") == "molecule_2d":
                    if key == "smiles":
                        ov_p.pop("atoms", None)
                        ov_p.pop("bonds", None)
                    elif key == "atoms":
                        ov_p.pop("smiles", None)
        return {"op": "set_param", "object_id": oid, "key": key, "value": new_val, "via_override": via_override}

    if op == "set_color":
        ckey = str(op_spec.get("color_key", "")).strip()
        hex_val = str(op_spec.get("hex", "")).strip()
        if not ckey or not _HEX_COLOR_RE.match(hex_val):
            raise ValueError(f"EDIT_ERROR 'set_color' requires non-empty color_key and #RRGGBB hex, got {ckey!r}, {hex_val!r}")
        colors = work_ir.setdefault("visual_direction", {}).setdefault("color_semantics", {})
        old_val = colors.get(ckey)
        colors[ckey] = hex_val.upper()
        return {"op": "set_color", "color_key": ckey, "old_hex": old_val, "hex": hex_val.upper()}

    if op == "set_camera":
        gid = str(op_spec.get("group_id", "")).strip()
        via_override = _require_bool_field(op_spec, "via_override", default=False)
        grp_map = {g["group_id"]: g for g in work_ir.get("scene_groups", [])}
        if gid not in grp_map:
            raise ValueError(f"EDIT_ERROR scene_group '{gid}' not found")
        _ensure_not_locked_or_override(gid, locked_set, via_override, op)
        cam_patch: Dict[str, Any] = {}
        if "eye" in op_spec:
            cam_patch["eye"] = _require_vec3(op_spec["eye"], "camera.eye")
        if "target" in op_spec:
            cam_patch["target"] = _require_vec3(op_spec["target"], "camera.target")
        if "up" in op_spec:
            cam_patch["up"] = _require_vec3(op_spec["up"], "camera.up")
        if "fov_deg" in op_spec:
            fov = _require_finite_number(op_spec["fov_deg"], "camera.fov_deg")
            if not (0.0 < fov < 180.0):
                raise ValueError(f"EDIT_ERROR camera.fov_deg={fov} must be in (0, 180)")
            cam_patch["fov_deg"] = fov
        if "resolution" in op_spec:
            res = op_spec["resolution"]
            if (
                not isinstance(res, list)
                or len(res) != 2
                or any(isinstance(v, bool) or not isinstance(v, int) or v < 64 for v in res)
            ):
                raise ValueError(f"EDIT_ERROR camera.resolution must be [int>=64, int>=64], got {res!r}")
            cam_patch["resolution"] = list(res)
        if not cam_patch:
            raise ValueError("EDIT_ERROR 'set_camera' requires at least one of eye/target/up/fov_deg/resolution")
        if via_override:
            _record_override(work_ir, gid, {"camera": cam_patch})
        else:
            grp_map[gid].setdefault("camera", {}).update(cam_patch)
            ov_c = edit_state.get("user_overrides", {}).get(gid, {}).get("camera")
            if isinstance(ov_c, dict):
                for ck in cam_patch:
                    ov_c.pop(ck, None)
        return {"op": "set_camera", "group_id": gid, "camera_patch": cam_patch, "via_override": via_override}

    if op == "move_node":
        nid = str(op_spec.get("node_id", "")).strip()
        via_override = _require_bool_field(op_spec, "via_override", default=False)
        node_map = {n["node_id"]: n for n in work_ir.get("layout", {}).get("nodes", [])}
        if nid not in node_map:
            raise ValueError(f"EDIT_ERROR layout node '{nid}' not found")
        _ensure_not_locked_or_override(nid, locked_set, via_override, op)
        eff_node = _effective_object_view(work_ir, nid)
        box_patch: Dict[str, float] = {}
        if "dx_mm" in op_spec:
            box_patch["x_mm"] = round(float(eff_node["x_mm"]) + _require_finite_number(op_spec["dx_mm"], "dx_mm"), 3)
        if "dy_mm" in op_spec:
            box_patch["y_mm"] = round(float(eff_node["y_mm"]) + _require_finite_number(op_spec["dy_mm"], "dy_mm"), 3)
        for k in ("x_mm", "y_mm", "w_mm", "h_mm"):
            if k in op_spec:
                val = _require_finite_number(op_spec[k], k)
                if k in ("w_mm", "h_mm") and val <= 0.0:
                    raise ValueError(f"EDIT_ERROR '{k}' must be > 0, got {val}")
                box_patch[k] = round(val, 3)
        if not box_patch:
            raise ValueError("EDIT_ERROR 'move_node' requires at least one of x_mm/y_mm/w_mm/h_mm/dx_mm/dy_mm")
        if via_override:
            _record_override(work_ir, nid, box_patch)
        else:
            node_map[nid].update(box_patch)
            ov_n = edit_state.get("user_overrides", {}).get(nid)
            if isinstance(ov_n, dict):
                for bk in box_patch:
                    ov_n.pop(bk, None)
        return {"op": "move_node", "node_id": nid, "box_patch": box_patch, "via_override": via_override}

    if op == "set_text":
        kind = str(op_spec.get("target_kind", "")).strip()
        tid = str(op_spec.get("target_id", "")).strip()
        field = str(op_spec.get("field", "")).strip()
        via_override = _require_bool_field(op_spec, "via_override", default=False)
        if kind not in _VALID_TEXT_FIELDS:
            raise ValueError(f"EDIT_ERROR invalid target_kind '{kind}'; expected one of {sorted(_VALID_TEXT_FIELDS)}")
        if kind == "title":
            val = str(op_spec.get("value", "")).strip()
            if not val:
                raise ValueError("EDIT_ERROR title value cannot be empty")
            work_ir.setdefault("meta", {})["title"] = val
            return {"op": "set_text", "target_kind": "title", "value": val}

        if field not in _VALID_TEXT_FIELDS[kind]:
            if not (kind == "annotation" and field == "offset_mm"):
                raise ValueError(
                    f"EDIT_ERROR invalid field '{field}' for target_kind='{kind}'; "
                    f"allowed={sorted(_VALID_TEXT_FIELDS[kind])}"
                )

        if kind == "entity":
            ent_map = {e["id"]: e for e in work_ir.get("scientific_entities", [])}
            if tid not in ent_map:
                raise ValueError(f"EDIT_ERROR scientific_entity '{tid}' not found")
            val = str(op_spec.get("value", ""))
            ent_map[tid][field] = val
            return {"op": "set_text", "target_kind": "entity", "target_id": tid, "field": field, "value": val}

        if kind == "relation":
            rel_map = {r["id"]: r for r in work_ir.get("scientific_relations", [])}
            if tid not in rel_map:
                raise ValueError(f"EDIT_ERROR scientific_relation '{tid}' not found")
            val = str(op_spec.get("value", ""))
            rel_map[tid][field] = val
            return {"op": "set_text", "target_kind": "relation", "target_id": tid, "field": field, "value": val}

        if kind == "node":
            node_map = {n["node_id"]: n for n in work_ir.get("layout", {}).get("nodes", [])}
            if tid not in node_map:
                raise ValueError(f"EDIT_ERROR layout node '{tid}' not found")
            _ensure_not_locked_or_override(tid, locked_set, via_override, op)
            val = str(op_spec.get("value", ""))
            if via_override:
                _record_override(work_ir, tid, {field: val})
            else:
                node_map[tid][field] = val
                ov_n = edit_state.get("user_overrides", {}).get(tid)
                if isinstance(ov_n, dict):
                    ov_n.pop(field, None)
            return {"op": "set_text", "target_kind": "node", "target_id": tid, "field": field, "value": val, "via_override": via_override}

        if kind == "annotation":
            ann_map = {a["annotation_id"]: a for a in work_ir.get("layout", {}).get("annotations", [])}
            if tid not in ann_map:
                raise ValueError(f"EDIT_ERROR annotation '{tid}' not found")
            _ensure_not_locked_or_override(tid, locked_set, via_override, op)
            if field == "offset_mm":
                raw_off = op_spec.get("value")
                if not isinstance(raw_off, list) or len(raw_off) != 2:
                    raise ValueError(f"EDIT_ERROR annotation.offset_mm must be [dx, dy], got {raw_off!r}")
                val_any: Any = [_require_finite_number(raw_off[0], "offset_mm[0]"), _require_finite_number(raw_off[1], "offset_mm[1]")]
            else:
                val_any = str(op_spec.get("value", ""))
            if via_override:
                _record_override(work_ir, tid, {field: val_any})
            else:
                ann_map[tid][field] = val_any
                ov_a = edit_state.get("user_overrides", {}).get(tid)
                if isinstance(ov_a, dict):
                    ov_a.pop(field, None)
            return {"op": "set_text", "target_kind": "annotation", "target_id": tid, "field": field, "value": val_any, "via_override": via_override}

    if op == "replace_geometry":
        oid = str(op_spec.get("object_id", "")).strip()
        gen = str(op_spec.get("generator", "")).strip()
        via_override = _require_bool_field(op_spec, "via_override", default=False)
        obj_map = {g["object_id"]: g for g in work_ir.get("geometry_nodes", [])}
        if oid not in obj_map:
            raise ValueError(f"EDIT_ERROR geometry_node '{oid}' not found")
        if not gen:
            raise ValueError("EDIT_ERROR 'replace_geometry' requires non-empty 'generator'")
        _ensure_not_locked_or_override(oid, locked_set, via_override, op)
        if "params" in op_spec and op_spec["params"] is not None and not isinstance(op_spec["params"], dict):
            raise ValueError("EDIT_ERROR 'replace_geometry' params must be a JSON object")
        new_params: Dict[str, Any] = copy.deepcopy(op_spec["params"]) if isinstance(op_spec.get("params"), dict) else {}
        seed_val: Optional[int] = None
        if "seed" in op_spec:
            s_val = op_spec["seed"]
            if isinstance(s_val, bool) or not isinstance(s_val, int):
                raise ValueError(f"EDIT_ERROR 'replace_geometry' seed must be an integer, got {s_val!r}")
            seed_val = s_val
        if via_override:
            overrides = edit_state.setdefault("user_overrides", {})
            cur_ov = copy.deepcopy(overrides.get(oid, {})) if isinstance(overrides.get(oid), dict) else {}
            cur_ov["generator"] = gen
            # Always set params wholesale on replace_geometry (even when omitted -> {}) so old generator params never leak!
            cur_ov["params"] = new_params
            if seed_val is not None:
                cur_ov["seed"] = seed_val
            overrides[oid] = cur_ov
        else:
            obj_map[oid]["generator"] = gen
            obj_map[oid]["params"] = new_params
            if seed_val is not None:
                obj_map[oid]["seed"] = seed_val
            # Clear ONLY stale geometry override fields (generator/params/seed) while PRESERVING manual overrides like transform!
            overrides = edit_state.get("user_overrides", {})
            if isinstance(overrides.get(oid), dict):
                for gk in ("generator", "params", "seed"):
                    overrides[oid].pop(gk, None)
                if not overrides[oid]:
                    del overrides[oid]
        return {"op": "replace_geometry", "object_id": oid, "generator": gen, "via_override": via_override}

    if op == "set_modality":
        mod = str(op_spec.get("modality", "")).strip()
        if mod not in _VALID_MODALITIES:
            raise ValueError(f"EDIT_ERROR invalid modality '{mod}'; expected one of {sorted(_VALID_MODALITIES)}")
        old_mod = work_ir.get("visual_direction", {}).get("modality")
        work_ir.setdefault("visual_direction", {})["modality"] = mod
        return {"op": "set_modality", "old_modality": old_mod, "modality": mod}

    raise ValueError(f"EDIT_ERROR unsupported operation '{op}'")


def apply_incremental_edit(
    project_dir: Path,
    operations: List[Dict[str, Any]],
    *,
    recompile: bool = True,
    backend_tag: str = "auto",
    render_group_fn: Optional[Callable] = None,
    render_params: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path] = None,
    dry_run: bool = False,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Apply a batch of deterministic edits to an existing figure.project/ atomically.

    If ANY validation, lock check, hard layout constraint, render, or file commit fails,
    ZERO files in project_dir (figure_ir.json, .locks.json, SVG, PPTX) remain partially updated.
    """
    ir_path = project_dir / "figure_ir.json"
    if not ir_path.exists():
        raise FileNotFoundError(f"figure_ir.json not found in project directory: {project_dir}")
    if not isinstance(operations, list):
        raise ValueError("EDIT_ERROR operations must be a list of operation dicts")

    expected_ir_sha = file_sha256(ir_path)
    raw_ir = json.loads(ir_path.read_text(encoding="utf-8"))
    resolve_base = base_dir or project_dir

    # Validate pristine source IR & existing lock consistency before editing
    pre_errs = validate_ir_v1(raw_ir, base_dir=resolve_base)
    if pre_errs:
        raise ValueError("Source Figure IR v1 is invalid:\n" + "\n".join(pre_errs))
    validate_locks_and_apply_overrides(raw_ir, project_dir)

    work_ir = copy.deepcopy(raw_ir)
    stored_oob = load_out_of_band_locks(project_dir)
    explicit_unlocks: Set[str] = set()
    applied_summaries: List[Dict[str, Any]] = []

    for op_spec in operations:
        summary = _apply_single_operation(work_ir, op_spec, explicit_unlocks, stored_oob)
        applied_summaries.append(summary)

    # Record deterministic revision log entry
    rev_log = work_ir.setdefault("edit_state", {}).setdefault("revision_log", [])
    next_rev = len(rev_log) + 1
    rev_entry = {
        "rev": next_rev,
        "timestamp_utc": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "operations": applied_summaries,
    }
    rev_log.append(rev_entry)

    # Validate mutated raw IR + locks + effective SSOT IR before touching disk
    post_raw_errs = validate_ir_v1(work_ir, base_dir=resolve_base)
    if post_raw_errs:
        raise ValueError("Edited Figure IR v1 validation failed:\n" + "\n".join(post_raw_errs))
    eff_locked, pending_locks = validate_locks_and_apply_overrides(
        work_ir, project_dir, explicit_unlocks=explicit_unlocks
    )
    eff_ssot = resolve_ssot_layout(eff_locked)
    eff_for_val = json.loads(json.dumps(eff_ssot))
    for c in eff_for_val.get("layout", {}).get("connectors", []):
        if isinstance(c, dict):
            c.pop("_effective_evidence_type", None)
    post_eff_errs = validate_ir_v1(eff_for_val, base_dir=resolve_base, is_effective=True)
    if post_eff_errs:
        raise ValueError("Edited effective Figure IR v1 validation failed:\n" + "\n".join(post_eff_errs))

    # Check modality vs backend conflict early (covers dry_run & no_recompile too!)
    eff_mod = eff_ssot["visual_direction"]["modality"]
    if eff_mod in ("hybrid_3d", "full_3d") and backend_tag == "vector2d":
        raise ValueError(
            f"BACKEND_MODALITY_CONFLICT backend='vector2d' is incompatible with modality='{eff_mod}'"
        )
    if eff_mod in ("vector_2d", "2.5d") and backend_tag in ("blender", "jolteon"):
        raise ValueError(
            f"BACKEND_MODALITY_CONFLICT backend='{backend_tag}' is incompatible with modality='{eff_mod}'"
        )

    # Run hard layout constraint check ALWAYS (including dry_run and no_recompile!)
    layout_violations = check_effective_ir_layout_hard_constraints(
        eff_ssot,
        base_dir=resolve_base,
        allow_extensions=allow_extensions,
        trust_mode=trust_mode,
        approval_registry_path=approval_registry_path,
    )
    if layout_violations:
        raise ValueError("HARD_CONSTRAINT_FAIL:\n" + "\n".join(layout_violations))

    if dry_run:
        return {
            "status": "DRY_RUN_OK",
            "revision": next_rev,
            "operations_applied": applied_summaries,
            "modality": eff_ssot["visual_direction"]["modality"],
            "locked_objects": list(work_ir["edit_state"].get("locked_objects", [])),
            "recompiled": False,
        }

    if not recompile:
        staged: Dict[Path, bytes] = {
            ir_path: json.dumps(work_ir, indent=2, ensure_ascii=False).encode("utf-8"),
        }
        if pending_locks is not None:
            staged[project_dir / ".locks.json"] = serialize_out_of_band_locks(pending_locks)
        atomic_commit_files(staged, expected_ir_sha256=expected_ir_sha, ir_path=ir_path)
        return {
            "status": "EDITED_NO_RECOMPILE",
            "revision": next_rev,
            "operations_applied": applied_summaries,
            "modality": eff_ssot["visual_direction"]["modality"],
            "locked_objects": list(work_ir["edit_state"].get("locked_objects", [])),
            "recompiled": False,
        }

    # Inherit existing render quality & samples when caller did not override them (preserves cache hits!)
    eff_render_params = dict(render_params or {})
    inferred_samples, inferred_quality = _infer_existing_render_state(raw_ir)
    explicit_quality = eff_render_params.get("quality")
    if explicit_quality is None and inferred_quality is not None:
        eff_render_params["quality"] = inferred_quality
    elif explicit_quality is None:
        eff_render_params.pop("quality", None)
    eff_q = eff_render_params.get("quality", "publication")
    quality_changed = explicit_quality is not None and inferred_quality is not None and explicit_quality != inferred_quality
    if "samples" not in eff_render_params or eff_render_params["samples"] is None:
        if inferred_samples is not None and not quality_changed:
            eff_render_params["samples"] = inferred_samples
        else:
            eff_render_params.pop("samples", None)
    # When upgrading from draft to publication without explicit samples, ensure publication default applies (not draft's 8 spp)
    if eff_q == "publication" and quality_changed and "samples" not in eff_render_params:
        eff_render_params["samples"] = 20

    compile_res = compile_figure_v1(
        work_ir,
        project_dir,
        render_group_fn=render_group_fn,
        backend_tag=backend_tag,
        render_params=eff_render_params,
        base_dir=resolve_base,
        explicit_unlocks=explicit_unlocks,
        expected_ir_sha256=expected_ir_sha,
        allow_extensions=allow_extensions,
        trust_mode=trust_mode,
        approval_registry_path=approval_registry_path,
    )
    return {
        "status": "EDITED_AND_COMPILED",
        "revision": next_rev,
        "operations_applied": applied_summaries,
        "locked_objects": list(work_ir["edit_state"].get("locked_objects", [])),
        "recompiled": True,
        "compile": compile_res,
    }
