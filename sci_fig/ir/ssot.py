"""Scientific text & evidence Single-Source-of-Truth (SSOT) resolver for Figure IR v1.

Eliminates duplicated hand-copied labels between scientific_entities / scientific_relations and layout.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, List

EVIDENCE_RANK = {
    "hypothetical": 0,
    "schematic": 1,
    "data_derived": 2,
}

EVIDENCE_BADGE_STYLE = {
    "data_derived": ("Data", "#0F766E", "#CCFBF1"),
    "schematic": ("Schematic", "#475569", "#F1F5F9"),
    "hypothetical": ("Proposed", "#9A3412", "#FFEDD5"),
}


def effective_group_evidence_tier(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
) -> str:
    """Authoritative evidence tier for a scene_group: weakest across all member nodes & entities."""
    tiers: List[str] = []
    for oid in group.get("member_object_ids", []):
        node = obj_map.get(oid)
        if node is None:
            continue
        tiers.append(node["evidence_type"])
        ent = entity_map.get(node["entity_id"])
        if ent is not None:
            tiers.append(ent["evidence_type"])
    if not tiers:
        return "hypothetical"
    return min(tiers, key=lambda t: EVIDENCE_RANK[t])


def effective_node_evidence_tier(
    node: Dict[str, Any],
    group_map: Dict[str, Dict[str, Any]],
    obj_map: Dict[str, Dict[str, Any]],
    entity_map: Dict[str, Dict[str, Any]],
) -> str:
    """Single Source of Truth (SSOT) evidence tier for a layout panel node:
    weakest across its bound scene_group members AND its bound layout node entity_id."""
    tiers: List[str] = []
    ref_id = node.get("ref_id")
    if node.get("kind") == "scene_group" and ref_id in group_map:
        tiers.append(effective_group_evidence_tier(group_map[ref_id], obj_map, entity_map))
    eid = node.get("entity_id")
    if eid and eid in entity_map:
        tiers.append(entity_map[eid]["evidence_type"])
    if not tiers:
        return "hypothetical"
    return min(tiers, key=lambda t: EVIDENCE_RANK[t])


def resolve_ssot_layout(ir: Dict[str, Any]) -> Dict[str, Any]:
    """Derive default layout node/connector text & dashed style from scientific_entities/relations.

    Explicit values set in layout (or user_overrides) take precedence when present,
    while omitted labels/sublabels/styles are automatically synthesized from SSOT entities & relations.
    """
    out = copy.deepcopy(ir)
    entity_map = {e["id"]: e for e in out.get("scientific_entities", [])}
    rel_map = {r["id"]: r for r in out.get("scientific_relations", [])}
    obj_map = {o["object_id"]: o for o in out.get("geometry_nodes", [])}
    group_map = {g["group_id"]: g for g in out.get("scene_groups", [])}

    node_tier: Dict[str, str] = {}
    for node in out.get("layout", {}).get("nodes", []):
        if node.get("kind") != "scene_group":
            if node.get("entity_id") and node["entity_id"] in entity_map:
                node_tier[node["node_id"]] = entity_map[node["entity_id"]]["evidence_type"]
            continue
        ent = None
        if node.get("entity_id") and node["entity_id"] in entity_map:
            ent = entity_map[node["entity_id"]]
        elif node.get("ref_id") in group_map:
            grp = group_map[node["ref_id"]]
            first_oid = grp["member_object_ids"][0]
            if first_oid in obj_map and obj_map[first_oid]["entity_id"] in entity_map:
                ent = entity_map[obj_map[first_oid]["entity_id"]]
        if ent is not None:
            if not node.get("label"):
                node["label"] = ent["name"]
            if not node.get("sublabel") and ent.get("formula"):
                node["sublabel"] = ent["formula"]
        node_tier[node["node_id"]] = effective_node_evidence_tier(node, group_map, obj_map, entity_map)

    for conn in out.get("layout", {}).get("connectors", []):
        rel_id = conn.get("relation_id")
        rel = rel_map.get(rel_id) if rel_id else None
        touches_hypo = (
            node_tier.get(conn.get("from_node_id", "")) == "hypothetical"
            or node_tier.get(conn.get("to_node_id", "")) == "hypothetical"
        )
        if rel is not None:
            if "label" not in conn and rel.get("label"):
                conn["label"] = rel["label"]
            if "sublabel" not in conn and rel.get("conditions") and conn.get("style") != "zoom_inset":
                conn["sublabel"] = rel["conditions"]
            style = conn.get("style", "auto")
            if style == "auto" or not style:
                conn["style"] = "dashed_arrow" if (rel["evidence_type"] == "hypothetical" or touches_hypo) else "solid_arrow"
            conn["_effective_evidence_type"] = rel["evidence_type"]
        else:
            if conn.get("style", "auto") in ("auto", "", None):
                conn["style"] = "dashed_arrow" if touches_hypo else "solid_arrow"

    return out
