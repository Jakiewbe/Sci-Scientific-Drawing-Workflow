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


def geometry_node_evidence_tier(node: Dict[str, Any], entity: Dict[str, Any]) -> str:
    return min(node["evidence_type"], entity.get("evidence_type", "hypothetical"), key=EVIDENCE_RANK.__getitem__)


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


def _apply_modality_layout_overrides(out: Dict[str, Any]) -> None:
    """Apply `layout.modality_overrides` for the active modality without clobbering `edit_state.user_overrides`."""
    mod_ov = out.get("layout", {}).get("modality_overrides")
    if not isinstance(mod_ov, dict) or not mod_ov:
        return
    modality = out.get("visual_direction", {}).get("modality", "hybrid_3d")
    keys = (["vector", modality] if modality in ("vector_2d", "2.5d") else ["3d", modality])
    user_ov = out.get("edit_state", {}).get("user_overrides") or {}
    if not isinstance(user_ov, dict):
        user_ov = {}

    node_by_id = {n["node_id"]: n for n in out.get("layout", {}).get("nodes", [])}
    conn_by_id = {c["connector_id"]: c for c in out.get("layout", {}).get("connectors", [])}
    ann_by_id = {a["annotation_id"]: a for a in out.get("layout", {}).get("annotations", [])}

    for key in keys:
        patch = mod_ov.get(key)
        if not isinstance(patch, dict):
            continue
        if isinstance(patch.get("canvas_mm"), dict):
            out.setdefault("meta", {})["canvas_mm"] = copy.deepcopy(patch["canvas_mm"])
        for npatch in patch.get("nodes", []):
            nid = npatch.get("node_id")
            if nid not in node_by_id:
                continue
            target = node_by_id[nid]
            u_ov = user_ov.get(nid) if isinstance(user_ov.get(nid), dict) else {}
            for k, v in npatch.items():
                if k == "node_id":
                    continue
                if k == "style" and isinstance(v, dict):
                    u_st = u_ov.get("style") if isinstance(u_ov.get("style"), dict) else {}
                    dst_st = target.setdefault("style", {})
                    for sk, sv in v.items():
                        if sk not in u_st:
                            dst_st[sk] = copy.deepcopy(sv)
                elif k not in u_ov:
                    if k == "parent_id" and v is None:
                        target.pop("parent_id", None)
                    else:
                        target[k] = copy.deepcopy(v)
        for cpatch in patch.get("connectors", []):
            cid = cpatch.get("connector_id")
            if cid not in conn_by_id:
                continue
            target = conn_by_id[cid]
            u_ov = user_ov.get(cid) if isinstance(user_ov.get(cid), dict) else {}
            for k, v in cpatch.items():
                if k != "connector_id" and k not in u_ov:
                    target[k] = copy.deepcopy(v)
        for apatch in patch.get("annotations", []):
            aid = apatch.get("annotation_id")
            if aid not in ann_by_id:
                continue
            target = ann_by_id[aid]
            u_ov = user_ov.get(aid) if isinstance(user_ov.get(aid), dict) else {}
            for k, v in apatch.items():
                if k != "annotation_id" and k not in u_ov:
                    target[k] = copy.deepcopy(v)


def resolve_ssot_layout(ir: Dict[str, Any]) -> Dict[str, Any]:
    """Derive default layout node/connector text & dashed style from scientific_entities/relations.

    Explicit values set in layout (or user_overrides) take precedence when present,
    while omitted labels/sublabels/styles are automatically synthesized from SSOT entities & relations.
    """
    out = copy.deepcopy(ir)
    _apply_modality_layout_overrides(out)
    entity_map = {e["id"]: e for e in out.get("scientific_entities", [])}
    rel_map = {r["id"]: r for r in out.get("scientific_relations", [])}
    obj_map = {o["object_id"]: o for o in out.get("geometry_nodes", [])}
    group_map = {g["group_id"]: g for g in out.get("scene_groups", [])}

    ir_ver = out.get("ir_version", "1.0.0")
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
            if ir_ver == "1.0.0":
                if not node.get("label"):
                    node["label"] = ent["name"]
                if not node.get("sublabel") and ent.get("formula"):
                    node["sublabel"] = ent["formula"]
            else:
                if "label" not in node:
                    node["label"] = ent["name"]
                if "sublabel" not in node and ent.get("formula"):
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
            if rel["evidence_type"] == "hypothetical" or touches_hypo:
                # Hypothetical links remain visibly provisional unless the
                # author selected a different explicit non-solid style.
                if style in ("auto", "", None, "solid_arrow"):
                    conn["style"] = "dashed_arrow"
            elif style == "auto" or not style:
                conn["style"] = "solid_arrow"
            conn["_effective_evidence_type"] = rel["evidence_type"]
        else:
            if conn.get("style", "auto") in ("auto", "", None):
                conn["style"] = "dashed_arrow" if touches_hypo else "solid_arrow"

    return out
