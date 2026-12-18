"""Plan a new, editable draft from the scientific relations of a source IR."""
from copy import deepcopy
from pathlib import Path

from sci_fig.compositor.compiler import check_effective_ir_layout_hard_constraints
from sci_fig.ir.ssot import resolve_ssot_layout
from sci_fig.ir.validator import validate_ir_v1


def plan_narrative_layout(source: dict, *, base_dir: Path) -> dict:
    """Reflow only scene rectangles. Leave the source, labels and evidence intact."""
    errors = validate_ir_v1(source, base_dir=base_dir)
    if errors:
        raise ValueError("\n".join(errors))
    ir = deepcopy(source)
    layout = ir["layout"]
    if any(ir.get("edit_state", {}).values()) or layout.get("modality_overrides"):
        raise ValueError("Use a source draft without locks, overrides or cached renders.")
    direction = ir["visual_direction"]
    if direction["modality"] not in ("hybrid_3d", "full_3d"):
        raise ValueError("This planner requires 3D scene panels.")
    flow = direction.get("narrative_flow")
    level = direction.get("abstraction_level")
    if level not in ("detail", "overview"):
        raise ValueError("Set abstraction_level to detail or overview.")
    if flow == "matched_comparison":
        relations = ("comparison",)
        # Physical margins reserve room for left/right material labels.
        left, right, bottom = 10, 10, 1.5
        gaps = [8 if level == "detail" else 16]
        weights = [1, 1]
    elif flow == "comparison_detail":
        relations = ("comparison",)
        left, right, bottom = 10, 8, 1.5
        gaps = [4, 9]
        weights = [54, 54, 41] if level == "detail" else [58, 58, 33]
    elif flow == "section_series":
        relations = ("coating", "cutaway_view")
        left, right, bottom = 1, 8, 2.5
        gaps = [8, 11]
        weights = [6, 6, 7] if level == "detail" else [1, 1, 1]
    else:
        raise ValueError("Expected narrative_flow matched_comparison, comparison_detail or section_series.")

    nodes = layout["nodes"]
    if len(nodes) != len(weights) or any(n["kind"] != "scene_group" for n in nodes):
        raise ValueError(f"{flow} requires {len(weights)} scene panels in reading order.")
    groups = {g["group_id"]: g for g in ir["scene_groups"]}
    objects = {o["object_id"]: o for o in ir["geometry_nodes"]}
    entities = []
    primary = nodes[:2] if flow == "comparison_detail" else nodes
    for node in primary:
        group = groups[node["ref_id"]]
        if len(group["member_object_ids"]) != 1:
            raise ValueError("Each panel must represent one object.")
        obj = objects[group["member_object_ids"][0]]
        entities.append(obj["entity_id"])
        if "seed" not in obj:
            raise ValueError("An explicit object seed is required.")
        view = (group["camera"], group.get("lighting"), obj["seed"], obj.get("transform"))
        if len(entities) == 1:
            first_view = view
        elif view != first_view:
            raise ValueError("Match camera, lighting, object seed and transform across panels.")
    if len(set(entities)) != len(primary):
        raise ValueError("Expected a distinct entity for each panel.")
    for i, role in enumerate(relations):
        matches = [r for r in ir["scientific_relations"] if r["relation_type"] == role
                   and r["source_id"] == entities[i] and r["target_id"] == entities[i+1]]
        if len(matches) != 1:
            raise ValueError(f"Expected one {role} relation from panel {i+1} to {i+2}.")
        if role == "coating":
            coating_id = matches[0]["id"]
    arrows = layout["connectors"]
    if flow == "matched_comparison" and arrows:
        raise ValueError("A matched comparison has no process arrows.")
    if flow == "comparison_detail" and (
        len(arrows) != 1 or not arrows[0].get("crop_source")
        or arrows[0]["from_node_id"] != nodes[1]["node_id"]
        or arrows[0]["to_node_id"] != nodes[2]["node_id"]
    ):
        raise ValueError("Panel 3 must be a pixel crop of panel 2.")
    if flow == "section_series" and (
        len(arrows) != 1 or arrows[0].get("relation_id") != coating_id
        or arrows[0]["from_node_id"] != nodes[0]["node_id"]
        or arrows[0]["to_node_id"] != nodes[1]["node_id"]
    ):
        raise ValueError("Only the coating step (panels 1 to 2) should have an arrow.")

    canvas = ir["meta"]["canvas_mm"]
    available = canvas["width"] - left - right - sum(gaps)
    height = canvas["height"] - 1.5 - bottom
    if min(available, height) <= 0:
        raise ValueError("Canvas too small for panel margins.")
    x = left
    for node, weight, gap in zip(nodes, weights, gaps + [0]):
        width = available * weight / sum(weights)
        node.update(x_mm=round(x, 4), y_mm=1.5, w_mm=round(width, 4), h_mm=height)
        x += width + gap
    errors = validate_ir_v1(ir, base_dir=base_dir)
    if not errors:
        errors = check_effective_ir_layout_hard_constraints(resolve_ssot_layout(ir), base_dir=base_dir)
    if errors:
        raise ValueError("\n".join(errors))
    return ir
