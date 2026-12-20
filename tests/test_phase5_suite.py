"""Phase 5 regression suite: optoelectronic and biomedical examples, membrane_bilayer generator,
MCP -32603 isolation guard, and domain Design Skills publishing."""
from __future__ import annotations

import copy
import io
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from pptx import Presentation
from unittest import mock
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sci_fig.mcp.server as mcp_server
from sci_fig.backends.geometry_python import build_scene_group_glb
from sci_fig.backends.render_vector2d import project_anchor_vector2d, render_pptx_vector2d, render_svg_vector2d
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.skills_catalog import list_skills, read_skill

EXAMPLES = (
    ("perovskite_qd_solar_cell", "crystal_cif", "optoelectronic-device-figures"),
    ("mrna_lnp_delivery", "membrane_bilayer", "biomedical-delivery-figures"),
)


def _load_ir(name: str) -> dict:
    return json.loads((ROOT / "examples" / f"{name}.figure.json").read_text(encoding="utf-8"))


def test_new_examples_validate_and_strict_vector_build_audit() -> None:
    with tempfile.TemporaryDirectory() as td:
        out_root = Path(td)
        for name, marker_generator, _skill_id in EXAMPLES:
            ir_path = ROOT / "examples" / f"{name}.figure.json"
            ir = _load_ir(name)
            errors = validate_ir_v1(ir, base_dir=ROOT / "examples")
            assert errors == [], f"{name} validation errors: {errors}"
            assert len(ir["scene_groups"]) == 4
            assert all(len(g["member_object_ids"]) == 1 for g in ir["scene_groups"])
            assert any(n["generator"] == marker_generator for n in ir["geometry_nodes"])
            ev_ids = {e["id"] for e in ir["evidence"]}
            used_ev = {e["evidence_ref"] for e in ir["scientific_entities"] if e.get("evidence_ref")}
            assert used_ev == ev_ids, f"{name} unreferenced evidence: {ev_ids - used_ev}"
            if name == "perovskite_qd_solar_cell":
                ent_lif = next(e for e in ir["scientific_entities"] if e["id"] == "ent_lif")
                assert ent_lif["name"] == "LiF Crystal"
                assert ent_lif["evidence_type"] == "data_derived"
                rel_lif = next(r for r in ir["scientific_relations"] if r["id"] == "rel_qd_lif")
                assert rel_lif["evidence_type"] == "hypothetical"
                ev_lif = next(e for e in ir["evidence"] if e["id"] == "ev_lif_cif")
                assert ev_lif["data_file"] == "examples/data/lif_rocksalt_cod9008667.cif"
                cif_text = (ROOT / ev_lif["data_file"]).read_text(encoding="utf-8")
                assert "9008667" in ev_lif["source"]
                assert re.search(r"_cell_length_a\s+4\.0173", cif_text)

            project = out_root / f"{name}.project"
            build = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "sci_fig.cli",
                    "build",
                    str(ir_path),
                    "--out-dir",
                    str(project),
                    "--modality",
                    "2.5d",
                    "--backend",
                    "vector2d",
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert build.returncode == 0, build.stderr[-2000:]
            for filename in ("figure_editable.svg", "figure_editable.pptx", "figure_ir.json"):
                assert (project / filename).is_file(), f"Missing {filename} for {name}"

            audit = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "sci_fig.cli",
                    "audit",
                    str(project),
                    "--journal",
                    "nature_double",
                    "--strict",
                    "--base-dir",
                    str(ROOT / "examples"),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert audit.returncode == 0, audit.stdout[-2000:] + audit.stderr[-1000:]
            report = json.loads(audit.stdout)
            assert report["overall_status"] == "PASS"
            assert report["summary"]["errors"] == 0
            assert report["summary"]["warnings"] == 0
            core_node = next(n for n in ir["geometry_nodes"] if n["generator"] == "core_shell_cutaway")
            prs = Presentation(str(project / "figure_editable.pptx"))
            shape_names = {shape.name for slide in prs.slides for shape in slide.shapes}
            assert f"cutaway_{core_node['object_id']}_vertical" in shape_names
            assert f"cutaway_{core_node['object_id']}_horizontal" in shape_names
    print("PASS test_new_examples_validate_and_strict_vector_build_audit")


def test_core_shell_cutaway_honors_cut_octant() -> None:
    ir = _load_ir("perovskite_qd_solar_cell")
    node = next(n for n in ir["geometry_nodes"] if n["generator"] == "core_shell_cutaway")
    oid = node["object_id"]
    grp = next(g for g in ir["scene_groups"] if oid in g["member_object_ids"])
    colors = ir["visual_direction"]["color_semantics"]
    params = node["params"]
    rc = float(params.get("core_radius", 0.52))
    ts = float(params.get("shell_thickness", 0.24))
    to = float(params.get("outer_coating", 0.12))
    tot = max(1e-6, rc + ts + to)
    size = 80.0
    cx = size * 0.5
    cy = size * 0.52
    shell_r = size * 0.36 * (rc + ts) / tot

    for cut_octant in (True, False):
        varied = copy.deepcopy(node)
        varied["params"]["cut_octant"] = cut_octant
        obj_map = {oid: varied}
        svg = render_svg_vector2d(grp, obj_map, colors, 0.0, 0.0, size, size, modality="2.5d")
        cutaways = [e for e in svg.iter() if e.attrib.get("data-cutaway") == oid]
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        render_pptx_vector2d(slide, grp, obj_map, colors, 0.0, 0.0, size, size, modality="2.5d")
        shapes = {shape.name: shape for shape in slide.shapes}
        vertical = f"cutaway_{oid}_vertical"
        horizontal = f"cutaway_{oid}_horizontal"
        if cut_octant:
            assert len(cutaways) == 1
            expected_d = (
                f"M {cx:.2f},{cy - shell_r:.2f} "
                f"L {cx:.2f},{cy:.2f} "
                f"L {cx + shell_r:.2f},{cy:.2f}"
            )
            assert cutaways[0].attrib["d"] == expected_d
            assert vertical in shapes and horizontal in shapes
            assert [
                round(v / 36000.0, 2)
                for v in (
                    shapes[vertical].begin_x,
                    shapes[vertical].begin_y,
                    shapes[vertical].end_x,
                    shapes[vertical].end_y,
                )
            ] == [round(cx, 2), round(cy - shell_r, 2), round(cx, 2), round(cy, 2)]
            assert [
                round(v / 36000.0, 2)
                for v in (
                    shapes[horizontal].begin_x,
                    shapes[horizontal].begin_y,
                    shapes[horizontal].end_x,
                    shapes[horizontal].end_y,
                )
            ] == [round(cx, 2), round(cy, 2), round(cx + shell_r, 2), round(cy, 2)]
        else:
            assert cutaways == []
            assert vertical not in shapes and horizontal not in shapes
    print("PASS test_core_shell_cutaway_honors_cut_octant")


def test_membrane_bilayer_validation_2d_3d_and_anchor() -> None:
    ir = _load_ir("mrna_lnp_delivery")
    assert validate_ir_v1(ir, base_dir=ROOT / "examples") == []
    node = next(n for n in ir["geometry_nodes"] if n["generator"] == "membrane_bilayer")
    oid = node["object_id"]
    grp = next(g for g in ir["scene_groups"] if oid in g["member_object_ids"])
    colors = ir["visual_direction"]["color_semantics"]

    invalid_cases = [
        ("n_lipids", 1),
        ("n_lipids", True),
        ("n_rows", 9),
        ("width", -1.0),
        ("head_radius", 0.30),
        ("head_radius", 0.4),
        ("head_color_key", []),
        ("tail_color_key", 7),
    ]
    for key, value in invalid_cases:
        bad = copy.deepcopy(ir)
        bad_node = next(n for n in bad["geometry_nodes"] if n["object_id"] == oid)
        bad_node["params"][key] = value
        errs = validate_ir_v1(bad, base_dir=ROOT / "examples")
        assert any("GENERATOR_PARAM_INVALID membrane_bilayer" in e for e in errs), (
            f"Expected membrane_bilayer validation failure for {key}={value!r}, got {errs}"
        )

    for only_params in (
        {"head_radius": 0.4},
        {"thickness": 0.1},
        {"n_lipids": 40},
        {"n_rows": 8},
        {"head_radius": 1e-13, "thickness": 1e-13},
    ):
        bad = copy.deepcopy(ir)
        bad_node = next(n for n in bad["geometry_nodes"] if n["object_id"] == oid)
        bad_node["params"] = only_params
        errs = validate_ir_v1(bad, base_dir=ROOT / "examples")
        assert any("head groups overlap" in e for e in errs), (
            f"Expected default-merged membrane geometry validation failure for {only_params!r}, got {errs}"
        )

    svg = render_svg_vector2d(grp, {oid: node}, colors, 0.0, 0.0, 80.0, 80.0, modality="2.5d")
    heads = [e for e in svg.iter() if e.attrib.get("data-membrane-head") == "1"]
    tails = [e for e in svg.iter() if e.attrib.get("data-membrane-tail") == "1"]
    assert len(heads) == 2 * node["params"]["n_lipids"], f"Unexpected head count: {len(heads)}"
    assert len(tails) == 4 * node["params"]["n_lipids"], f"Unexpected tail count: {len(tails)}"

    default_svg = render_svg_vector2d(
        grp,
        {oid: {"object_id": oid, "entity_id": node["entity_id"], "generator": "membrane_bilayer", "params": {}}},
        colors,
        0.0,
        0.0,
        80.0,
        80.0,
        modality="vector_2d",
    )
    assert len([e for e in default_svg.iter() if e.attrib.get("data-membrane-head") == "1"]) == 14

    for anchor_id, local_3d, expected in (
        ("anc_head", [0.0, -0.6, 0.192], (0.5, 0.36491)),
        ("anc_neg_head", [-0.4, 0.6, -0.192], (0.37481, 0.48509)),
        ("anc_tail", [0.0, 0.0, 0.0], (0.5, 0.425)),
        ("anc_tail_top", [0.0, 0.0, 0.1], (0.5, 0.3937)),
    ):
        got = project_anchor_vector2d(
            {"anchor_id": anchor_id, "group_id": grp["group_id"], "object_id": oid, "local_3d": local_3d},
            grp,
            {oid: node},
            modality="vector_2d",
        )
        assert got == expected, f"Anchor {anchor_id} projected to {got}, expected {expected}"

    actual_anchor = next(a for a in ir["anchors"] if a["anchor_id"] == "anc_membrane_core")
    actual_uv = project_anchor_vector2d(actual_anchor, grp, {oid: node}, modality="2.5d")
    assert actual_uv == (0.51746, 0.425), f"mRNA example membrane anchor projected to {actual_uv}, expected (0.51746, 0.425)"

    # Out-of-range local x clamps to the outermost membrane extent (width/2), not a snapped head column.
    clamped = project_anchor_vector2d(
        {
            "anchor_id": "anc_out_of_bounds",
            "group_id": grp["group_id"],
            "object_id": oid,
            "local_3d": [1.0, 0.0, 0.25],
        },
        grp,
        {oid: node},
        modality="2.5d",
    )
    assert clamped == (0.81298, 0.36491), f"Out-of-bounds anchor projected to {clamped}"

    # Subnormal/degenerate widths would overlap head groups, so BOTH anchor projection and 2D
    # rendering must fail-fast instead of emitting silently overlapping heads.
    for subnormal_width in (1e-310, 5e-324):
        bad_obj = {
            oid: {
                "object_id": oid,
                "entity_id": node["entity_id"],
                "generator": "membrane_bilayer",
                "params": {"width": subnormal_width},
            }
        }
        for fn in (
            lambda: project_anchor_vector2d(
                {
                    "anchor_id": "anc_subnormal_width",
                    "group_id": grp["group_id"],
                    "object_id": oid,
                    "local_3d": [1.0, 0.0, 0.0],
                },
                grp,
                bad_obj,
                modality="2.5d",
            ),
            lambda: render_svg_vector2d(grp, bad_obj, colors, 0.0, 0.0, 80.0, 80.0, modality="2.5d"),
        ):
            try:
                fn()
                raise AssertionError(f"Degenerate membrane width={subnormal_width} must be rejected")
            except ValueError as ex:
                assert "GENERATOR_PARAM_INVALID membrane_bilayer" in str(ex), str(ex)

    coupled_grp = {
        **grp,
        "group_id": grp["group_id"] + "_coupled_roi",
        "member_object_ids": [oid, "obj_test_substrate"],
    }
    coupled_obj_map = {
        oid: node,
        "obj_test_substrate": {
            "object_id": "obj_test_substrate",
            "entity_id": node["entity_id"],
            "generator": "substrate_slab",
            "params": {},
        },
    }
    coupled_uv = project_anchor_vector2d(
        {
            "anchor_id": "anc_coupled_site",
            "group_id": coupled_grp["group_id"],
            "object_id": oid,
            "local_3d": [1.2, 0.0, 0.192],
        },
        coupled_grp,
        coupled_obj_map,
        modality="2.5d",
    )
    assert coupled_uv == (0.73285, 0.37584), f"Coupled active-zone anchor projected to {coupled_uv}"

    obj_map = {n["object_id"]: n for n in ir["geometry_nodes"]}
    ent_map = {e["id"]: e for e in ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in ir["evidence"]}
    with tempfile.TemporaryDirectory() as td:
        glb = Path(td) / "membrane.glb"
        meta = build_scene_group_glb(grp, obj_map, ent_map, ev_map, colors, glb, base_dir=ROOT / "examples")
        assert meta["members_count"] == 1
        assert meta["vertices"] > 0 and meta["faces"] > 0 and meta["glb_size_kb"] > 0
        assert any(p.endswith("__membrane_heads") for p in meta["part_names"])
        assert any(p.endswith("__membrane_tails") for p in meta["part_names"])
        assert meta["has_transparent_materials"] is False
    print("PASS test_membrane_bilayer_validation_2d_3d_and_anchor")


def test_mcp_loop_returns_32603_and_survives_notification_errors() -> None:
    frames = [
        {"jsonrpc": "2.0", "id": 7, "method": "boom"},
        {"jsonrpc": "2.0", "method": "boom"},
        {"jsonrpc": "2.0", "id": 8, "method": "ping"},
    ]
    payload = "".join(json.dumps(frame) + "\n" for frame in frames).encode("utf-8")
    original = mcp_server.McpServer.handle_message

    def flaky(self, req):
        if isinstance(req, dict) and req.get("method") == "boom":
            raise PermissionError("cannot read C:\\Users\\secret\\data.txt")
        return original(self, req)

    out = io.BytesIO()
    with tempfile.TemporaryDirectory() as td, mock.patch.object(
        mcp_server.McpServer, "handle_message", new=flaky
    ):
        rc = mcp_server.run_mcp_server(
            Path(td),
            in_stream=io.BytesIO(payload),
            out_stream=out,
        )
    assert rc == 0
    responses = [json.loads(line) for line in out.getvalue().decode("utf-8").splitlines() if line.strip()]
    assert len(responses) == 2, f"Unexpected responses: {responses}"
    err_resp = responses[0]
    assert err_resp["id"] == 7
    assert err_resp["error"]["code"] == -32603
    message = err_resp["error"]["message"]
    assert message.startswith("Internal error:")
    assert "C:\\Users" not in message and "secret" not in message
    assert "<redacted-path>" in message
    ping_resp = responses[1]
    assert ping_resp["id"] == 8 and ping_resp["result"] == {}
    print("PASS test_mcp_loop_returns_32603_and_survives_notification_errors")


def test_mcp_repo_root_workspace_validates_and_builds_example() -> None:
    server = mcp_server.McpServer(workspace_root=ROOT)

    def _call(call_id: int, name: str, arguments: dict):
        resp = server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": call_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )
        result = resp["result"]
        return json.loads(result["content"][0]["text"]), bool(result.get("isError"))

    payload, is_error = _call(
        1, "validate", {"ir_file": "examples/perovskite_qd_solar_cell.figure.json"}
    )
    assert not is_error and payload["ok"] is True and payload["errors"] == [], payload
    bio_payload, bio_error = _call(
        2, "validate", {"ir_file": "examples/mrna_lnp_delivery.figure.json"}
    )
    assert not bio_error and bio_payload["ok"] is True, bio_payload

    with tempfile.TemporaryDirectory(dir=ROOT / "examples") as td:
        project = Path(td) / "project"
        out_rel = project.relative_to(ROOT).as_posix()
        build_payload, build_error = _call(
            3,
            "build",
            {
                "ir_file": "examples/perovskite_qd_solar_cell.figure.json",
                "out_dir": out_rel,
                "modality": "2.5d",
                "backend": "vector2d",
            },
        )
        assert not build_error and build_payload["ok"] is True, build_payload
        for filename in ("figure_editable.svg", "figure_editable.pptx", "figure_ir.json"):
            assert (project / filename).is_file(), f"Missing MCP-built {filename}"
    print("PASS test_mcp_repo_root_workspace_validates_and_builds_example")


def test_domain_skills_are_catalogued_and_served_as_mcp_resources() -> None:
    skills = {s["id"] for s in list_skills()}
    expected = {
        "sci-fig-workflow",
        "scientific-semantics",
        "visual-narrative-composition",
        "semantic-color-lookdev",
        "reference-analysis",
        "typography-chem-notation",
        "publication-compliance",
        "figure-critique-compliance",
        "optoelectronic-device-figures",
        "biomedical-delivery-figures",
        "figure-grill-interview",
    }
    assert skills == expected, f"Unexpected skill catalog: {sorted(skills)}"
    workflow = read_skill("sci-fig-workflow")
    assert "9 modular Design Skills" in workflow
    assert "optoelectronic-device-figures" in workflow and "biomedical-delivery-figures" in workflow
    assert "crystal_cif" in read_skill("optoelectronic-device-figures")
    assert "membrane_bilayer" in read_skill("biomedical-delivery-figures")

    with tempfile.TemporaryDirectory() as td:
        server = mcp_server.McpServer(workspace_root=Path(td))
        rlist = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "resources/list"})
        uris = {r["uri"] for r in rlist["result"]["resources"]}
        assert len(uris) == len(expected) + 1
        for skill_id in ("optoelectronic-device-figures", "biomedical-delivery-figures"):
            assert f"sci-fig://skills/{skill_id}" in uris
        read = server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "resources/read",
                "params": {"uri": "sci-fig://skills/biomedical-delivery-figures"},
            }
        )
        assert "membrane_bilayer" in read["result"]["contents"][0]["text"]
    print("PASS test_domain_skills_are_catalogued_and_served_as_mcp_resources")


if __name__ == "__main__":
    test_new_examples_validate_and_strict_vector_build_audit()
    test_core_shell_cutaway_honors_cut_octant()
    test_membrane_bilayer_validation_2d_3d_and_anchor()
    test_mcp_loop_returns_32603_and_survives_notification_errors()
    test_mcp_repo_root_workspace_validates_and_builds_example()
    test_domain_skills_are_catalogued_and_served_as_mcp_resources()
    print("ALL PHASE 5 CROSS-DISCIPLINE, GENERATOR, MCP GUARD & SKILL TESTS PASSED!")
