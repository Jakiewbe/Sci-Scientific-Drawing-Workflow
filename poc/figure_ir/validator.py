"""Strict Figure IR v0 validator enforcing schema + non-bypassable scientific integrity rules."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import jsonschema

SCHEMA_PATH = Path(__file__).resolve().parent / "schema_v0.json"
REPO_ROOT = Path(__file__).resolve().parents[2]

# Higher rank == stricter empirical claim; downstream objects/relations may NEVER upgrade rank
EVIDENCE_RANK = {
    "hypothetical": 0,
    "schematic": 1,
    "data_derived": 2,
}

# Whole-word overclaim detector (prevents false positives like "unconfirmed")
_OVERCLAIM_RE = re.compile(
    r"\b(confirmed|proven|directly\s+verified|experimentally\s+verified|definitively\s+proved)\b",
    re.IGNORECASE,
)


def _resolve_data_file(data_file: str, base_dir: Optional[Path] = None) -> Optional[Path]:
    p = Path(data_file)
    if ".." in p.parts:
        return None
    if p.is_absolute():
        resolved = p.resolve()
        try:
            resolved.relative_to(REPO_ROOT.resolve())
        except ValueError:
            return None
        return resolved if resolved.exists() else None
    for root in ([base_dir] if base_dir is not None else []) + [REPO_ROOT]:
        cand = (root / p).resolve()
        try:
            cand.relative_to(root.resolve())
        except ValueError:
            continue
        if cand.exists():
            return cand
    return None


def validate_ir(ir: Dict[str, Any], base_dir: Optional[Path] = None) -> List[str]:
    """Return a list of violation messages (empty list == PASS).

    Hard scientific invariants are ALWAYS enforced regardless of flags inside the IR payload.
    """
    errors: List[str] = []
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    for err in sorted(validator.iter_errors(ir), key=lambda e: list(e.path)):
        errors.append(f"SCHEMA {list(err.path)}: {err.message}")

    # Forbid IR payload from disabling mandatory scientific/layout hard guards or lowering font floor
    hard = ir.get("constraints", {}).get("hard", {})
    for mandatory_flag in ("require_evidence_tagging", "forbid_hypothetical_overclaim", "forbid_text_overlap"):
        if hard.get(mandatory_flag) is False:
            errors.append(f"GUARD_BYPASS constraints.hard.{mandatory_flag} cannot be disabled (must be true)")
    min_font = hard.get("min_font_pt", 7.0)
    if not isinstance(min_font, (int, float)) or float(min_font) < 6.0:
        errors.append(f"GUARD_BYPASS constraints.hard.min_font_pt={min_font} cannot be lowered below 6.0 pt")

    entity_map = {e["id"]: e for e in ir.get("scientific_entities", [])}
    evidence_map = {e["id"]: e for e in ir.get("evidence", [])}

    # 1. Entity <-> Evidence integrity & data_derived file verification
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
                    errors.append(
                        f"EVIDENCE mismatch for '{eid}': entity={etier} vs evidence={ev['tier']}"
                    )
                if etier == "data_derived":
                    df = ev.get("data_file")
                    if not df:
                        errors.append(f"EVIDENCE data_derived evidence '{ev_ref}' MUST specify data_file")
                    elif _resolve_data_file(df, base_dir=base_dir) is None:
                        errors.append(f"EVIDENCE data_file not found for '{ev_ref}': {df}")

    # 2. Geometry node <-> Entity monotonic evidence tier check (no silent upgrade)
    obj_map: Dict[str, Dict[str, Any]] = {}
    for node in ir.get("geometry_nodes", []):
        oid = node["object_id"]
        obj_map[oid] = node
        ent = entity_map.get(node["entity_id"])
        if ent is None:
            errors.append(f"ENTITY geometry node '{oid}' references unknown entity '{node['entity_id']}'")
        else:
            if EVIDENCE_RANK[node["evidence_type"]] > EVIDENCE_RANK[ent["evidence_type"]]:
                errors.append(
                    f"EVIDENCE_UPGRADE node '{oid}' claims '{node['evidence_type']}' "
                    f"which exceeds entity '{ent['id']}' ('{ent['evidence_type']}')"
                )

    # 3. Scientific relations: endpoints exist & evidence tier cannot exceed weakest endpoint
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
                    f"RELATION_OVERCLAIM '{rid}' claims '{rel['evidence_type']}' "
                    f"exceeding endpoints ({src['evidence_type']}, {dst['evidence_type']})"
                )

    # 4. Overclaim language check on hypothetical entities, relations, AND rendered screen texts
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
        if n.get("kind") == "scene_group" and n.get("ref_id") in hypo_group_ids
    }
    hypo_anchor_ids = {
        a["anchor_id"]
        for a in ir.get("anchors", [])
        if a["group_id"] in hypo_group_ids or a["object_id"] in hypo_obj_ids
    }

    def _check_overclaim(context: str, text: str) -> None:
        m = _OVERCLAIM_RE.search(text or "")
        if m:
            errors.append(f"OVERCLAIM {context} uses forbidden certainty phrasing '{m.group(0)}'")

    for ent in ir.get("scientific_entities", []):
        if ent["id"] in hypo_entity_ids:
            _check_overclaim(f"hypothetical entity '{ent['id']}'", f"{ent.get('name', '')} {ent.get('formula', '')}")
    for rel in ir.get("scientific_relations", []):
        if rel["evidence_type"] == "hypothetical":
            _check_overclaim(f"hypothetical relation '{rel['id']}'", f"{rel.get('label', '')} {rel.get('conditions', '')}")
    for n in ir.get("layout", {}).get("nodes", []):
        if n["node_id"] in hypo_node_ids:
            _check_overclaim(f"rendered node '{n['node_id']}'", f"{n.get('label', '')} {n.get('sublabel', '')}")
    for c in ir.get("layout", {}).get("connectors", []):
        if c["from_node_id"] in hypo_node_ids or c["to_node_id"] in hypo_node_ids:
            _check_overclaim(f"rendered connector '{c['connector_id']}'", f"{c.get('label', '')} {c.get('sublabel', '')}")
    for a in ir.get("layout", {}).get("annotations", []):
        if a["anchor_id"] in hypo_anchor_ids:
            _check_overclaim(f"rendered annotation '{a['annotation_id']}'", a.get("text", ""))

    # 5. Scene group, anchor, and connector referential integrity + camera resolution check
    group_map = {}
    for g in ir.get("scene_groups", []):
        gid = g["group_id"]
        group_map[gid] = g
        members = g.get("member_object_ids", [])
        if not members:
            errors.append(f"SCENE_GROUP '{gid}' has no member_object_ids")
        for oid in members:
            if oid not in obj_map:
                errors.append(f"SCENE_GROUP '{gid}' references unknown object_id '{oid}'")
        res = g.get("camera", {}).get("resolution", [0, 0])
        if len(res) != 2 or res[0] <= 0 or res[1] <= 0:
            errors.append(f"SCENE_GROUP '{gid}' has invalid camera resolution {res}")
        elif res[0] != res[1]:
            errors.append(f"SCENE_GROUP '{gid}' non-square resolution {res} is not supported in Phase 0 (require W == H)")

    for anc in ir.get("anchors", []):
        if anc["group_id"] not in group_map:
            errors.append(f"ANCHOR '{anc['anchor_id']}' references unknown group '{anc['group_id']}'")
        if anc["object_id"] not in obj_map:
            errors.append(f"ANCHOR '{anc['anchor_id']}' references unknown object '{anc['object_id']}'")

    node_ids = {n["node_id"] for n in ir.get("layout", {}).get("nodes", [])}
    for conn in ir.get("layout", {}).get("connectors", []):
        if conn["from_node_id"] not in node_ids or conn["to_node_id"] not in node_ids:
            errors.append(f"CONNECTOR '{conn['connector_id']}' binds unknown node")

    return errors


if __name__ == "__main__":
    import sys

    path = Path(sys.argv[1])
    data = json.loads(path.read_text(encoding="utf-8"))
    errs = validate_ir(data, base_dir=path.parent)
    if errs:
        for e in errs:
            print("FAIL:", e)
        sys.exit(1)
    print("PASS:", path.name)
