"""Strict Figure IR v1 validator (non-bypassable scientific integrity & geometric invariants).

Closes every Phase 0 review finding:
- additionalProperties: false via schema_v1.json
- Non-bypassable hard guard flags + min_font_pt >= 6.0 floor
- data_derived requires existing scientific data file within allowed extensions, no '..' traversal,
  and verified SHA-256 checksum when declared (recommended/required for strict reproducibility)
- Monotonic evidence hierarchy (data_derived > schematic > hypothetical) across entities, nodes, relations
- Expanded whole-word overclaim detector across ALL hypothetical entities, relations, and rendered texts
- Validates scene_group ref_id, connector relation_id, square camera resolution, and Z-up camera.up parity
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import jsonschema

from sci_fig.backends.molecule_adapter import resolve_molecule_graph
from sci_fig.ir.ssot import (
    EVIDENCE_RANK,
    effective_group_evidence_tier,
    effective_node_evidence_tier,
)

SCHEMA_PATH = Path(__file__).resolve().parent / "schema_v1.json"
REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DERIVED_GENERATORS = frozenset({"crystal_cif"})

ALLOWED_SCIENTIFIC_DATA_EXTS = {
    ".cif", ".pdb", ".mmcif", ".xyz", ".poscar", ".vasp",
    ".csv", ".tsv", ".json", ".vtk", ".vtu", ".nc", ".h5", ".hdf5",
}

_OVERCLAIM_RE = re.compile(
    r"\b("
    r"confirmed|confirms|proven|proves|validated|validates|"
    r"directly[\s\-]+verified|experimentally[\s\-]+verified|definitively[\s\-]+proved"
    r")\b",
    re.IGNORECASE,
)


def resolve_scientific_data_file(data_file: str, base_dir: Optional[Path] = None) -> Optional[Path]:
    """Safely resolve a scientific data file inside base_dir or REPO_ROOT with allowed scientific extension."""
    if not isinstance(data_file, str) or not data_file.strip() or "\x00" in data_file:
        return None
    try:
        p = Path(data_file)
        if ".." in p.parts:
            return None
        if p.suffix.lower() not in ALLOWED_SCIENTIFIC_DATA_EXTS:
            return None
        roots = ([base_dir.resolve()] if base_dir is not None else []) + [REPO_ROOT.resolve()]
        if p.is_absolute():
            resolved = p.resolve()
            for r in roots:
                try:
                    resolved.relative_to(r)
                    return resolved if resolved.is_file() else None
                except ValueError:
                    continue
            return None
        for r in roots:
            cand = (r / p).resolve()
            try:
                cand.relative_to(r)
            except ValueError:
                continue
            if cand.is_file():
                return cand
    except (OSError, ValueError):
        return None
    return None


MAX_IR_NESTING_DEPTH = 64


def _scan_non_finite_numbers(root: Any, errors: List[str]) -> None:
    """Iteratively reject gigantic integers (float OverflowError), NaN/Inf, and excessive JSON nesting
    depth (> 64) anywhere in Figure IR so neither validator nor copy.deepcopy can ever hit RecursionError."""
    stack: List[tuple[int, str, Any]] = [(0, "", root)]
    while stack:
        depth, path, obj = stack.pop()
        if depth > MAX_IR_NESTING_DEPTH:
            errors.append(f"SCHEMA {path}: JSON nesting depth exceeds maximum allowed ({MAX_IR_NESTING_DEPTH})")
            continue
        if isinstance(obj, bool) or obj is None:
            continue
        if isinstance(obj, (int, float)):
            try:
                f = float(obj)
                if not math.isfinite(f):
                    errors.append(f"SCHEMA {path}: non-finite number {obj!r}")
            except (OverflowError, ValueError):
                errors.append(f"SCHEMA {path}: numeric value overflows IEEE-754 float64")
            continue
        if isinstance(obj, dict):
            for k, v in obj.items():
                stack.append((depth + 1, f"{path}.{k}" if path else str(k), v))
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                stack.append((depth + 1, f"{path}[{idx}]", item))


def validate_ir_v1(ir: Dict[str, Any], base_dir: Optional[Path] = None) -> List[str]:
    """Validate Figure IR v1 payload. Returns list of error strings (empty == PASS)."""
    errors: List[str] = []
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    for err in sorted(validator.iter_errors(ir), key=lambda e: list(e.path)):
        errors.append(f"SCHEMA {list(err.path)}: {err.message}")
    _scan_non_finite_numbers(ir, errors)
    if errors:
        return errors

    # Non-bypassable hard scientific & legibility guards
    hard = ir.get("constraints", {}).get("hard", {})
    for mandatory_flag in ("require_evidence_tagging", "forbid_hypothetical_overclaim", "forbid_text_overlap"):
        if hard.get(mandatory_flag) is False:
            errors.append(f"GUARD_BYPASS constraints.hard.{mandatory_flag} cannot be disabled")
    min_font = hard.get("min_font_pt", 7.0)
    if not isinstance(min_font, (int, float)) or float(min_font) < 6.0:
        errors.append(f"GUARD_BYPASS constraints.hard.min_font_pt={min_font} cannot be lowered below 6.0 pt")

    entity_map = {e["id"]: e for e in ir.get("scientific_entities", [])}
    evidence_map = {e["id"]: e for e in ir.get("evidence", [])}

    # 1. Entity <-> Evidence integrity + SHA-256 binding for data_derived
    for ent in ir.get("scientific_entities", []):
        eid = ent["id"]
        etier = ent["evidence_type"]
        ev_ref = ent.get("evidence_ref")
        if etier == "data_derived" and not ev_ref:
            errors.append(f"EVIDENCE data_derived entity '{eid}' MUST specify evidence_ref")
        if ev_ref:
            if ev_ref not in evidence_map:
                errors.append(f"EVIDENCE entity '{eid}' references unknown evidence '{ev_ref}'")
            else:
                ev = evidence_map[ev_ref]
                if ev["tier"] != etier:
                    errors.append(f"EVIDENCE mismatch for '{eid}': entity={etier} vs evidence={ev['tier']}")
                if etier == "data_derived":
                    df = ev.get("data_file")
                    if not df:
                        errors.append(f"EVIDENCE data_derived '{ev_ref}' MUST specify data_file")
                    else:
                        resolved = resolve_scientific_data_file(df, base_dir=base_dir)
                        if resolved is None:
                            errors.append(
                                f"EVIDENCE data_file invalid, outside workspace, disallowed extension, or missing for '{ev_ref}': {df}"
                            )
                        else:
                            expected_sha = ev.get("sha256")
                            if not expected_sha:
                                errors.append(f"EVIDENCE data_derived '{ev_ref}' MUST specify sha256 checksum for data_file")
                            else:
                                actual_sha = hashlib.sha256(resolved.read_bytes()).hexdigest()
                                if not actual_sha.lower().startswith(expected_sha.lower()):
                                    errors.append(
                                        f"EVIDENCE_HASH_MISMATCH '{ev_ref}': expected prefix {expected_sha}, got {actual_sha[:16]}"
                                    )

    # 2. Geometry node <-> Entity monotonic evidence tier check + transform.scale > 0 + data-derived generator guard
    obj_map: Dict[str, Dict[str, Any]] = {}
    seen_editable_ids: Dict[str, str] = {}

    def _claim_editable_id(eid_val: str, namespace: str) -> None:
        if eid_val in seen_editable_ids:
            errors.append(
                f"DUPLICATE_ID editable ID '{eid_val}' collides between {seen_editable_ids[eid_val]} and {namespace}"
            )
        else:
            seen_editable_ids[eid_val] = namespace

    for node in ir.get("geometry_nodes", []):
        oid = node["object_id"]
        _claim_editable_id(oid, "geometry_nodes")
        obj_map[oid] = node
        ent = entity_map.get(node["entity_id"])
        if ent is None:
            errors.append(f"ENTITY geometry node '{oid}' references unknown entity '{node['entity_id']}'")
        else:
            if EVIDENCE_RANK[node["evidence_type"]] > EVIDENCE_RANK[ent["evidence_type"]]:
                errors.append(
                    f"EVIDENCE_UPGRADE node '{oid}' claims '{node['evidence_type']}' > entity '{ent['id']}' ('{ent['evidence_type']}')"
                )
            if (node["evidence_type"] == "data_derived" or ent["evidence_type"] == "data_derived") and (
                node["generator"] not in DATA_DERIVED_GENERATORS
            ):
                errors.append(
                    f"EVIDENCE_GENERATOR_MISMATCH node '{oid}' uses procedural generator '{node['generator']}' "
                    f"which does not consume evidence.data_file; cannot bind to data_derived evidence/entity '{ent['id']}'"
                )
            if node["generator"] == "crystal_cif":
                if "data_file" in node.get("params", {}):
                    errors.append(
                        f"BYPASS_FORBIDDEN crystal_cif node '{oid}' must not set params.data_file; "
                        f"bind data_file + sha256 strictly via evidence_ref"
                    )
                if ent["evidence_type"] != "data_derived" or not ent.get("evidence_ref"):
                    errors.append(
                        f"EVIDENCE crystal_cif node '{oid}' requires a data_derived entity with verified evidence_ref"
                    )
                sc_param = node.get("params", {}).get("supercell")
                if sc_param is not None:
                    if (
                        not isinstance(sc_param, list)
                        or len(sc_param) != 3
                        or any(isinstance(v, bool) or not isinstance(v, int) or v < 1 or v > 12 for v in sc_param)
                    ):
                        errors.append(
                            f"CRYSTAL_PARAM_INVALID crystal_cif node '{oid}' params.supercell={sc_param!r} "
                            f"must be 3 positive integers in [1, 12]"
                        )
            if node["generator"] == "molecule_2d":
                try:
                    resolve_molecule_graph(node.get("params", {}))
                except ValueError as mol_ex:
                    errors.append(f"MOLECULE node '{oid}': {mol_ex}")
        tr = node.get("transform")
        if tr and "scale" in tr:
            sc = tr["scale"]
            if len(sc) != 3 or any(float(v) <= 0.0 for v in sc):
                errors.append(f"TRANSFORM geometry node '{oid}' transform.scale={sc} must be strictly positive (> 0)")

    # 3. Scientific relations integrity & monotonic evidence tier
    rel_map: Dict[str, Dict[str, Any]] = {}
    for rel in ir.get("scientific_relations", []):
        rid = rel["id"]
        rel_map[rid] = rel
        src = entity_map.get(rel["source_id"])
        dst = entity_map.get(rel["target_id"])
        if src is None:
            errors.append(f"RELATION '{rid}' references unknown source_id '{rel['source_id']}'")
        if dst is None:
            errors.append(f"RELATION '{rid}' references unknown target_id '{rel['target_id']}'")
        if src is not None and dst is not None:
            max_allowed = min(EVIDENCE_RANK[src["evidence_type"]], EVIDENCE_RANK[dst["evidence_type"]])
            if EVIDENCE_RANK[rel["evidence_type"]] > max_allowed:
                errors.append(
                    f"RELATION_OVERCLAIM '{rid}' claims '{rel['evidence_type']}' > endpoints ({src['evidence_type']}, {dst['evidence_type']})"
                )

    # 4. Scene groups, camera invariants (square resolution + Z-up camera parity)
    group_map: Dict[str, Dict[str, Any]] = {}
    for g in ir.get("scene_groups", []):
        gid = g["group_id"]
        _claim_editable_id(gid, "scene_groups")
        group_map[gid] = g
        members = g.get("member_object_ids", [])
        if not members:
            errors.append(f"SCENE_GROUP '{gid}' has no member_object_ids")
        for oid in members:
            if oid not in obj_map:
                errors.append(f"SCENE_GROUP '{gid}' references unknown object_id '{oid}'")
        cam = g.get("camera", {})
        res = cam.get("resolution", [0, 0])
        if len(res) != 2 or res[0] <= 0 or res[1] <= 0:
            errors.append(f"SCENE_GROUP '{gid}' invalid camera resolution {res}")
        elif res[0] != res[1]:
            errors.append(f"SCENE_GROUP '{gid}' non-square resolution {res} unsupported (require W == H)")
        up = cam.get("up", [0.0, 0.0, 1.0])
        if len(up) == 3 and (abs(up[0]) > 1e-6 or abs(up[1]) > 1e-6 or up[2] <= 0.0):
            errors.append(f"SCENE_GROUP '{gid}' camera.up={up} must be Z-up [0, 0, 1] for Blender/Jolteon parity")
        eye = cam.get("eye")
        target = cam.get("target")
        if isinstance(eye, list) and isinstance(target, list) and len(eye) == 3 and len(target) == 3:
            vx, vy, vz = float(target[0]) - float(eye[0]), float(target[1]) - float(eye[1]), float(target[2]) - float(eye[2])
            vnorm = (vx * vx + vy * vy + vz * vz) ** 0.5
            if vnorm < 1e-6:
                errors.append(f"CAMERA_DEGENERATE scene_group '{gid}' camera.eye equals camera.target")
            else:
                ux, uy, uz = float(up[0]), float(up[1]), float(up[2])
                cx, cy, cz = vy * uz - vz * uy, vz * ux - vx * uz, vx * uy - vy * ux
                if (cx * cx + cy * cy + cz * cz) ** 0.5 / vnorm < 1e-6:
                    errors.append(f"CAMERA_DEGENERATE scene_group '{gid}' camera view direction is parallel to camera.up")

    # 5. Layout referential integrity (node ref_id, multi-member explicit entity_id, connector relation_id & nodes, anchor integrity)
    node_ids = set()
    for n in ir.get("layout", {}).get("nodes", []):
        nid = n["node_id"]
        _claim_editable_id(nid, "layout.nodes")
        node_ids.add(nid)
        if n["kind"] == "scene_group":
            ref_id = n.get("ref_id")
            if not ref_id or ref_id not in group_map:
                errors.append(f"LAYOUT_NODE '{nid}' references unknown scene_group ref_id '{ref_id}'")
            else:
                grp = group_map[ref_id]
                if len(grp.get("member_object_ids", [])) > 1 and not n.get("entity_id"):
                    errors.append(
                        f"LAYOUT_NODE '{nid}' binds multi-member scene_group '{ref_id}' and MUST explicitly specify entity_id"
                    )
        if n.get("entity_id") and n["entity_id"] not in entity_map:
            errors.append(f"LAYOUT_NODE '{nid}' references unknown entity_id '{n['entity_id']}'")
        elif n["kind"] == "scene_group" and n.get("ref_id") in group_map and n.get("entity_id") in entity_map:
            grp = group_map[n["ref_id"]]
            grp_tier = effective_group_evidence_tier(grp, obj_map, entity_map)
            node_ent = entity_map[n["entity_id"]]
            if EVIDENCE_RANK[node_ent["evidence_type"]] > EVIDENCE_RANK[grp_tier]:
                errors.append(
                    f"EVIDENCE_UPGRADE layout node '{nid}' binds entity '{n['entity_id']}' "
                    f"('{node_ent['evidence_type']}') > scene_group '{n['ref_id']}' effective tier ('{grp_tier}')"
                )

    for conn in ir.get("layout", {}).get("connectors", []):
        _claim_editable_id(conn["connector_id"], "layout.connectors")
        if conn["from_node_id"] not in node_ids or conn["to_node_id"] not in node_ids:
            errors.append(f"CONNECTOR '{conn['connector_id']}' binds unknown node")
        rid = conn.get("relation_id")
        if rid and rid not in rel_map:
            errors.append(f"CONNECTOR '{conn['connector_id']}' binds unknown relation_id '{rid}'")

    for ann in ir.get("layout", {}).get("annotations", []):
        _claim_editable_id(ann["annotation_id"], "layout.annotations")

    for anc in ir.get("anchors", []):
        if anc["group_id"] not in group_map:
            errors.append(f"ANCHOR '{anc['anchor_id']}' references unknown group '{anc['group_id']}'")
        if anc["object_id"] not in obj_map:
            errors.append(f"ANCHOR '{anc['anchor_id']}' references unknown object '{anc['object_id']}'")
        elif anc["group_id"] in group_map and anc["object_id"] not in group_map[anc["group_id"]]["member_object_ids"]:
            errors.append(
                f"ANCHOR '{anc['anchor_id']}' object '{anc['object_id']}' is not a member of group '{anc['group_id']}'"
            )

    # 6. Overclaim phrasing scan across hypothetical entities, relations, AND rendered texts
    hypo_entity_ids = {e["id"] for e in ir.get("scientific_entities", []) if e["evidence_type"] == "hypothetical"}
    hypo_obj_ids = {
        n["object_id"]
        for n in ir.get("geometry_nodes", [])
        if n["evidence_type"] == "hypothetical" or n["entity_id"] in hypo_entity_ids
    }
    hypo_group_ids = {
        g["group_id"]
        for g in ir.get("scene_groups", [])
        if any(oid in hypo_obj_ids for oid in g.get("member_object_ids", []))
    }
    hypo_node_ids = {
        n["node_id"]
        for n in ir.get("layout", {}).get("nodes", [])
        if (
            n.get("kind") == "scene_group"
            and effective_node_evidence_tier(n, group_map, obj_map, entity_map) == "hypothetical"
        )
        or (n.get("entity_id") in hypo_entity_ids)
    }
    hypo_panel_group_ids = set(hypo_group_ids) | {
        n["ref_id"]
        for n in ir.get("layout", {}).get("nodes", [])
        if n["node_id"] in hypo_node_ids and n.get("ref_id")
    }
    hypo_anchor_ids = {
        a["anchor_id"]
        for a in ir.get("anchors", [])
        if a["group_id"] in hypo_panel_group_ids or a["object_id"] in hypo_obj_ids
    }

    # Enforce dashed_arrow styling on any connector linked to a hypothetical relation or touching a hypothetical node
    for c in ir.get("layout", {}).get("connectors", []):
        rid = c.get("relation_id")
        is_hypo_rel = bool(rid and rid in rel_map and rel_map[rid]["evidence_type"] == "hypothetical")
        touches_hypo = (c["from_node_id"] in hypo_node_ids) or (c["to_node_id"] in hypo_node_ids)
        if (is_hypo_rel or touches_hypo) and c.get("style") == "solid_arrow":
            errors.append(
                f"EVIDENCE_STYLE connector '{c['connector_id']}' links a hypothetical relation/node "
                f"and cannot use 'solid_arrow' (use 'dashed_arrow' or 'auto')"
            )

    def _scan(ctx: str, txt: str) -> None:
        m = _OVERCLAIM_RE.search(txt or "")
        if m:
            errors.append(f"OVERCLAIM {ctx} uses forbidden certainty phrasing '{m.group(0)}'")

    # Scan meta.title if figure contains any hypothetical entity, geometry node, panel, or relation
    has_any_hypo = (
        bool(hypo_entity_ids)
        or bool(hypo_obj_ids)
        or bool(hypo_node_ids)
        or any(r["evidence_type"] == "hypothetical" for r in ir.get("scientific_relations", []))
    )
    if has_any_hypo:
        _scan("meta.title", ir.get("meta", {}).get("title", ""))

    for ent in ir.get("scientific_entities", []):
        if ent["id"] in hypo_entity_ids:
            _scan(f"hypothetical entity '{ent['id']}'", f"{ent.get('name', '')} {ent.get('formula', '')}")
    for rel in ir.get("scientific_relations", []):
        if rel["evidence_type"] == "hypothetical":
            _scan(f"hypothetical relation '{rel['id']}'", f"{rel.get('label', '')} {rel.get('conditions', '')}")
    for n in ir.get("layout", {}).get("nodes", []):
        if n["node_id"] in hypo_node_ids:
            _scan(f"rendered node '{n['node_id']}'", f"{n.get('label', '')} {n.get('sublabel', '')}")
    for c in ir.get("layout", {}).get("connectors", []):
        rid = c.get("relation_id")
        is_hypo_rel = bool(rid and rid in rel_map and rel_map[rid]["evidence_type"] == "hypothetical")
        if is_hypo_rel or c["from_node_id"] in hypo_node_ids or c["to_node_id"] in hypo_node_ids:
            _scan(f"rendered connector '{c['connector_id']}'", f"{c.get('label', '')} {c.get('sublabel', '')}")
    for a in ir.get("layout", {}).get("annotations", []):
        if a["anchor_id"] in hypo_anchor_ids:
            _scan(f"rendered annotation '{a['annotation_id']}'", a.get("text", ""))

    return errors
