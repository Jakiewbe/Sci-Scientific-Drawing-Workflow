"""Phase 6 regression suite: quality reliability & engineering close-out.

Covers:
- membrane_bilayer 2D/2.5D true-scale layout (no head overlap for the 40-lipid / width=10 repro, SVG & PPTX parity)
- parameter boundary matrix for every procedural generator (validator + 2D/2.5D render + 3D geometry smoke)
- particle_array 2D spacing/overlap invariants and anchor alignment
- crystal_cif dense-supercell radius scaling and deterministic atom budget
- annotation text_color separation + WCAG contrast strictness across all 4 example IRs
- .gitattributes CIF byte pinning and CRLF hash-mismatch reproduction
- formal Python environment, requirements lock and unified regression entry
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.generator_constraints import generator_param_errors
from sci_fig.backends.geometry_python import build_scene_group_glb
from sci_fig.backends.render_vector2d import project_anchor_vector2d, render_pptx_vector2d, render_svg_vector2d
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.color_audit import audit_color_semantics, wcag_contrast_ratio

EXAMPLE_NAMES = (
    "fe3o4_lif_multiscale",
    "electrocatalysis_nanosheet",
    "perovskite_qd_solar_cell",
    "mrna_lnp_delivery",
)


def _load_ir(name: str) -> dict:
    return json.loads((EXAMPLES / f"{name}.figure.json").read_text(encoding="utf-8"))


def _membrane_setup(ir: dict):
    node = next(n for n in ir["geometry_nodes"] if n["generator"] == "membrane_bilayer")
    oid = node["object_id"]
    grp = next(g for g in ir["scene_groups"] if oid in g["member_object_ids"])
    colors = ir["visual_direction"]["color_semantics"]
    return node, oid, grp, colors


def _svg_membrane_heads(root: ET.Element):
    out = []
    for e in root.iter():
        if e.attrib.get("data-membrane-head") == "1":
            out.append((float(e.attrib["cx"]), float(e.attrib["cy"]), float(e.attrib["r"])))
    return out


def _pptx_named_ovals(prs, prefix: str):
    out = []
    for slide in prs.slides:
        for sh in slide.shapes:
            if sh.name.startswith(prefix):
                x, y = sh.left / 36000.0, sh.top / 36000.0
                w, h = sh.width / 36000.0, sh.height / 36000.0
                out.append((x, y, w, h, sh.name))
    return out


def _assert_no_circle_overlap(centers, label: str, tol: float = 0.03) -> None:
    for i in range(len(centers)):
        for j in range(i + 1, len(centers)):
            x1, y1, r1 = centers[i]
            x2, y2, r2 = centers[j]
            d = ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5
            assert d >= r1 + r2 - tol, f"{label}: circles {i},{j} overlap (dist={d:.3f} < r1+r2={r1 + r2:.3f})"


def _pptx_ovals_as_circles(prs, prefix: str):
    out = []
    for x, y, w, h, _name in _pptx_named_ovals(prs, prefix):
        out.append((x + w * 0.5, y + h * 0.5, min(w, h) * 0.5))
    return out


def _assert_bboxes_disjoint(boxes, label: str, tol: float = 0.03) -> None:
    for i in range(len(boxes)):
        x1, y1, w1, h1 = boxes[i][:4]
        for j in range(i + 1, len(boxes)):
            x2, y2, w2, h2 = boxes[j][:4]
            ox = min(x1 + w1, x2 + w2) - max(x1, x2)
            oy = min(y1 + h1, y2 + h2) - max(y1, y2)
            assert not (ox > tol and oy > tol), f"{label}: boxes {i},{j} overlap by {ox:.3f}x{oy:.3f} mm"


def _assert_inside_panel(points, x: float, y: float, w: float, h: float, label: str, tol: float = 0.05) -> None:
    for px, py in points:
        assert x - tol <= px <= x + w + tol and y - tol <= py <= y + h + tol, (
            f"{label}: point ({px:.2f},{py:.2f}) escapes panel [{x},{y},{w},{h}]"
        )


def test_membrane_bilayer_2d_overlap_boundary_matrix() -> None:
    ir0 = _load_ir("mrna_lnp_delivery")
    node0, oid, grp, colors = _membrane_setup(ir0)
    base_params = dict(node0["params"])

    # Boundary parameter sets that MUST be accepted and drawn without head overlap.
    valid_cases = [
        ("default", dict(base_params)),
        ("report_repro_40x10", {**base_params, "n_lipids": 40, "width": 10.0}),
        (
            "max_density",
            {**base_params, "n_lipids": 40, "width": 39 * 0.22, "n_rows": 8, "depth": 7 * 0.22},
        ),
        ("minimum", {**base_params, "n_lipids": 2, "width": 0.22, "n_rows": 1, "depth": 0.5}),
        ("thickness_floor", {**base_params, "thickness": 10.0 / 3.0 * 0.11 + 1e-6}),
        ("tail_boundary", {**base_params, "tail_radius": (0.4 / 5.1) * 0.999}),
    ]

    for case_name, params in valid_cases:
        bad_ir = copy.deepcopy(ir0)
        n = next(x for x in bad_ir["geometry_nodes"] if x["object_id"] == oid)
        n["params"] = dict(params)
        errs = validate_ir_v1(bad_ir, base_dir=EXAMPLES)
        assert errs == [], f"{case_name}: valid membrane params rejected: {errs}"

        node = {"object_id": oid, "entity_id": node0["entity_id"], "generator": "membrane_bilayer", "params": params}
        n_lipids = params["n_lipids"]
        for modality in ("vector_2d", "2.5d"):
            for size in (31.5, 120.0):
                svg = render_svg_vector2d(grp, {oid: node}, colors, 0.0, 0.0, size, size, modality=modality)
                heads = _svg_membrane_heads(svg)
                assert len(heads) == 2 * n_lipids, f"{case_name}/{modality}/{size}: head count {len(heads)}"
                _assert_no_circle_overlap(heads, f"{case_name}/{modality}/svg/{size}")
                _assert_inside_panel([(h[0], h[1]) for h in heads], 0.0, 0.0, size, size, f"{case_name}/svg/{size}")
                for hx, hy, hr in heads:
                    assert hx - hr >= -0.05 and hx + hr <= size + 0.05, f"{case_name}: head clipped horizontally"
                    assert hy - hr >= -0.05 and hy + hr <= size + 0.05, f"{case_name}: head clipped vertically"

        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        render_pptx_vector2d(slide, grp, {oid: node}, colors, 0.0, 0.0, 31.5, 31.5, modality="2.5d")
        pptx_heads = _pptx_ovals_as_circles(prs, f"membrane_head_{oid}_")
        assert len(pptx_heads) == 2 * n_lipids, f"{case_name}: PPTX head count {len(pptx_heads)}"
        _assert_no_circle_overlap(pptx_heads, f"{case_name}/pptx/2.5d")
        _assert_inside_panel([(h[0], h[1]) for h in pptx_heads], 0.0, 0.0, 31.5, 31.5, f"{case_name}/pptx")

    # Invalid parameter sets must be rejected at validate AND fail-fast in direct render calls.
    invalid_cases = [
        ("head_radius_overlap_x", {**base_params, "head_radius": 0.30}),
        ("thickness_too_small", {**base_params, "thickness": 0.10}),
        ("dense_row_overlap", {**base_params, "n_lipids": 40, "width": 2.0}),
        ("depth_row_overlap", {**base_params, "n_rows": 8}),
        ("tails_too_large", {**base_params, "tail_radius": 0.12}),
        ("n_lipids_over_40", {**base_params, "n_lipids": 41}),
        ("n_rows_over_8", {**base_params, "n_rows": 9}),
        ("tail_radius_zero", {**base_params, "tail_radius": 0.0}),
    ]
    for case_name, params in invalid_cases:
        bad_ir = copy.deepcopy(ir0)
        n = next(x for x in bad_ir["geometry_nodes"] if x["object_id"] == oid)
        n["params"] = dict(params)
        errs = validate_ir_v1(bad_ir, base_dir=EXAMPLES)
        assert any("GENERATOR_PARAM_INVALID membrane_bilayer" in e for e in errs), (
            f"{case_name}: invalid membrane params accepted: {errs}"
        )
        node = {"object_id": oid, "entity_id": node0["entity_id"], "generator": "membrane_bilayer", "params": params}
        for fn in (
            lambda: render_svg_vector2d(grp, {oid: node}, colors, 0.0, 0.0, 80.0, 80.0, modality="2.5d"),
            lambda: project_anchor_vector2d(
                {"anchor_id": "anc_bad", "group_id": grp["group_id"], "object_id": oid, "local_3d": [0.0, 0.0, 0.0]},
                grp,
                {oid: node},
                modality="2.5d",
            ),
        ):
            try:
                fn()
                raise AssertionError(f"{case_name}: renderer accepted invalid membrane params")
            except ValueError as ex:
                assert "GENERATOR_PARAM_INVALID membrane_bilayer" in str(ex), str(ex)

    # Full end-to-end repro from the audit report: mRNA-LNP example with n_lipids=40, width=10
    # must validate, build SVG/PPTX, audit without FAIL and keep drawn heads disjoint.
    repro_ir = copy.deepcopy(ir0)
    rn = next(x for x in repro_ir["geometry_nodes"] if x["object_id"] == oid)
    rn["params"]["n_lipids"] = 40
    rn["params"]["width"] = 10.0
    assert validate_ir_v1(repro_ir, base_dir=EXAMPLES) == []
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        ir_path = tdir / "repro.figure.json"
        ir_path.write_text(json.dumps(repro_ir), encoding="utf-8")
        proj = tdir / "repro.project"
        b = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "build", str(ir_path), "--out-dir", str(proj),
             "--modality", "2.5d", "--backend", "vector2d"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=180,
        )
        assert b.returncode == 0, b.stderr[-2000:]
        svg_root = ET.fromstring((proj / "figure_editable.svg").read_text(encoding="utf-8"))
        svg_heads = _svg_membrane_heads(svg_root)
        assert len(svg_heads) == 80
        _assert_no_circle_overlap(svg_heads, "repro_svg")
        prs = Presentation(str(proj / "figure_editable.pptx"))
        pptx_heads = _pptx_ovals_as_circles(prs, f"membrane_head_{oid}_")
        assert len(pptx_heads) == 80
        _assert_no_circle_overlap(pptx_heads, "repro_pptx")
        audit = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "audit", str(proj), "--journal", "nature_double",
             "--base-dir", str(EXAMPLES)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=180,
        )
        assert audit.returncode == 0, audit.stdout[-2000:] + audit.stderr[-1000:]
        report = json.loads(audit.stdout)
        assert report["overall_status"] != "FAIL", report["issues"][:5]
    print("PASS test_membrane_bilayer_2d_overlap_boundary_matrix")


def test_generator_parameter_boundary_matrix() -> None:
    colors = {
        "nanosheet": "#1D4ED8",
        "porous_matrix": "#0D7C72",
        "catalyst_particle": "#B45309",
        "substrate": "#94A3B8",
        "molecule_accent": "#7C2D12",
        "beaker_glass": "#E6F4FF",
        "precursor_liquid": "#4C9BE8",
        "core_material": "#C95B3C",
        "carbon_shell": "#3D5A80",
        "sei_layer": "#3BB273",
        "li_ion": "#E6A817",
        "electrolyte": "#A8D5E5",
        "membrane_head": "#0072B2",
        "membrane_tail": "#009E73",
    }
    valid_cases = [
        ("beaker_liquid", {"radius": 0.5, "height": 1.0, "wall_thickness": 0.05, "liquid_fill": 0.0}),
        ("beaker_liquid", {"radius": 0.5, "height": 1.0, "wall_thickness": 0.05, "liquid_fill": 0.05}),
        ("beaker_liquid", {"radius": 0.7, "height": 1.6, "wall_thickness": 0.06, "liquid_fill": 1.0}),
        ("core_shell_cutaway", {"core_radius": 0.3, "shell_thickness": 0.0, "outer_coating": 0.0, "cut_octant": False}),
        ("core_shell_cutaway", {"core_radius": 0.52, "shell_thickness": 0.06, "outer_coating": 0.0, "cut_octant": True}),
        ("core_shell_cutaway", {"core_radius": 0.05, "shell_thickness": 0.02, "outer_coating": 0.0, "cut_octant": True}),
        ("porous_sphere", {"radius": 0.5, "pore_radius": 0.42, "pore_count": 1}),
        ("hierarchical_porous", {"radius": 0.88, "macro_radius": 0.6, "meso_radius": 0.5, "macro_pores": 4, "meso_pores": 6, "res": 56}),
        ("nanosheet_wrinkled", {"layers": 1, "layer_gap": 0.01, "wrinkle_amplitude": 0.0, "grid_n": 12, "alpha": 1.0}),
        ("nanosheet_wrinkled", {"layers": 6, "thickness": 0.05, "layer_gap": 0.34, "wrinkle_amplitude": 0.14, "grid_n": 64, "alpha": 0.5}),
        ("particle_array", {"shape": "sphere", "grid": [2, 2], "spacing": 0.28, "radius": 0.11, "jitter": 0.03, "base_slab": False}),
        ("particle_array", {"shape": "nanorod", "grid": [3, 2], "spacing": 0.5, "radius": 0.1, "height": 0.5, "jitter": 0.0, "base_slab": True}),
        ("particle_array", {"shape": "nanorod", "grid": [3, 3], "spacing": 0.28, "radius": 0.11, "height": 0.6, "jitter": 0.03, "base_slab": True}),
        ("particle_array", {"shape": "cube", "grid": [1, 1], "spacing": 0.46, "radius": 0.11, "jitter": 0.0, "base_slab": False}),
        ("membrane_bilayer", {"n_lipids": 2, "n_rows": 1, "width": 0.22, "thickness": 0.367, "head_radius": 0.11, "tail_radius": 0.036}),
        ("membrane_bilayer", {"n_lipids": 7, "n_rows": 2, "width": 2.4, "thickness": 0.64, "head_radius": 0.02, "tail_radius": 0.078}),
        ("substrate_slab", {"size": [0.1, 0.1, 0.1]}),
        ("electrolyte_slab", {"size": [3.0, 2.0, 1.0]}),
        ("sei_ring", {"r_min": 0.1, "r_max": 0.11, "height": 0.01}),
        ("ion_cluster", {"radius": 0.01, "coords": [[0.0, 0.0, 0.0]]}),
    ]
    invalid_cases = [
        ("beaker_liquid", {"liquid_fill": 1.2}),
        ("beaker_liquid", {"wall_thickness": 0.8}),
        ("beaker_liquid", {"radius": 0.7, "height": 0.2, "wall_thickness": 0.06}),
        ("core_shell_cutaway", {"core_radius": 0.0}),
        ("core_shell_cutaway", {"shell_thickness": -0.1}),
        ("core_shell_cutaway", {"cut_octant": 1}),
        ("core_shell_cutaway", {"shell_thickness": 0.005}),
        ("core_shell_cutaway", {"outer_coating": 0.05}),
        ("porous_sphere", {"pore_radius": 0.9}),
        ("porous_sphere", {"pore_count": 201}),
        ("hierarchical_porous", {"macro_radius": 0.9}),
        ("hierarchical_porous", {"meso_radius": 0.9}),
        ("hierarchical_porous", {"macro_pores": 2}),
        ("hierarchical_porous", {"meso_pores": 3}),
        ("hierarchical_porous", {"res": 10}),
        ("nanosheet_wrinkled", {"layer_gap": 0.05}),
        ("nanosheet_wrinkled", {"wrinkle_freq": 0.0}),
        ("nanosheet_wrinkled", {"wrinkle_amplitude": -0.1}),
        ("nanosheet_wrinkled", {"grid_n": 100}),
        ("nanosheet_wrinkled", {"layers": 7}),
        ("particle_array", {"spacing": 0.20, "radius": 0.11, "jitter": 0.03}),
        ("particle_array", {"jitter": -0.01}),
        ("particle_array", {"radius": 0.0}),
        ("particle_array", {"shape": "cone"}),
        ("particle_array", {"grid": [0, 2]}),
        ("particle_array", {"base_slab": "yes"}),
        ("membrane_bilayer", {"tail_radius": 0.12}),
        ("membrane_bilayer", {"head_radius": 0.02, "tail_radius": 0.09, "thickness": 0.64}),
        ("sei_ring", {"r_min": 0.3, "r_max": 0.2}),
        ("sei_ring", {"height": 0.0}),
        ("substrate_slab", {"size": [1.0, 2.0]}),
        ("electrolyte_slab", {"size": [1.0, -2.0, 3.0]}),
        ("ion_cluster", {"radius": 0.0}),
        ("ion_cluster", {"coords": []}),
        ("ion_cluster", {"coords": [[0.0, 0.0]]}),
    ]
    for gen, params in valid_cases:
        errs = generator_param_errors(gen, params)
        assert errs == [], f"valid boundary rejected for {gen} {params}: {errs}"
        if gen in ("substrate_slab", "electrolyte_slab"):
            # Slabs are only defined inside coupled solid/liquid interface groups.
            continue
        w = 80.0
        grp = {"group_id": f"g_{gen}", "member_object_ids": ["obj"], "camera": {"eye": [3, -3, 2], "target": [0, 0, 0], "up": [0, 0, 1], "fov_deg": 35, "resolution": [512, 512]}}
        obj = {"object_id": "obj", "entity_id": "e1", "generator": gen, "params": params}
        for modality in ("vector_2d", "2.5d"):
            svg = render_svg_vector2d(grp, {"obj": obj}, colors, 0.0, 0.0, w, w, modality=modality)
            assert len(list(svg.iter())) >= 3
            prs = Presentation()
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            render_pptx_vector2d(slide, grp, {"obj": obj}, colors, 0.0, 0.0, w, w, modality=modality)
            assert len(slide.shapes) > 0

        # Every accepted boundary must also build in the 3D backend (no accepted-but-crashing params).
        with tempfile.TemporaryDirectory() as td:
            meta = build_scene_group_glb(
                grp, {"obj": obj}, {"e1": {"id": "e1", "evidence_type": "schematic"}},
                {}, colors, Path(td) / "g.glb", base_dir=ROOT,
            )
            assert meta["vertices"] > 0 and meta["faces"] > 0, f"empty 3D build for {gen} {params}"
            if gen == "beaker_liquid" and params.get("liquid_fill") == 0.0:
                assert all(not pn.endswith("__precursor_liquid") for pn in meta["part_names"]), (
                    f"empty beaker must not build a liquid mesh: {meta['part_names']}"
                )

    for gen, params in invalid_cases:
        errs = generator_param_errors(gen, params)
        assert errs, f"invalid params accepted for {gen} {params}"
        if gen in ("substrate_slab", "electrolyte_slab"):
            continue
        bad_grp = {"group_id": "g_bad", "member_object_ids": ["obj"], "camera": {"eye": [3, -3, 2], "target": [0, 0, 0], "up": [0, 0, 1], "fov_deg": 35, "resolution": [512, 512]}}
        bad_obj = {"object_id": "obj", "entity_id": "e1", "generator": gen, "params": params}
        try:
            render_svg_vector2d(bad_grp, {"obj": bad_obj}, colors, 0.0, 0.0, 60.0, 60.0, modality="vector_2d")
            raise AssertionError(f"renderer accepted invalid {gen} params {params}")
        except ValueError as ex:
            assert "GENERATOR_PARAM_INVALID" in str(ex), str(ex)
        with tempfile.TemporaryDirectory() as td:
            try:
                build_scene_group_glb(
                    bad_grp, {"obj": bad_obj}, {"e1": {"id": "e1", "evidence_type": "schematic"}},
                    {}, colors, Path(td) / "bad.glb", base_dir=ROOT,
                )
                raise AssertionError(f"3D backend accepted invalid {gen} params {params}")
            except ValueError as ex:
                assert "GENERATOR_PARAM_INVALID" in str(ex), str(ex)

    # particle_array: dense 20x20 grid at exact spacing boundary renders without overlap in SVG & PPTX
    pa_params = {
        "shape": "sphere",
        "grid": [20, 20],
        "spacing": 0.28,
        "radius": 0.11,
        "jitter": 0.03,
        "base_slab": True,
        "base_thickness": 0.14,
    }
    pa_grp = {"group_id": "g_pa", "member_object_ids": ["obj"], "camera": {"eye": [3, -3, 2], "target": [0, 0, 0], "up": [0, 0, 1], "fov_deg": 35, "resolution": [512, 512]}}
    pa_obj = {"object_id": "obj", "entity_id": "e1", "generator": "particle_array", "params": pa_params}
    for modality in ("vector_2d", "2.5d"):
        for size in (31.5, 120.0):
            svg = render_svg_vector2d(pa_grp, {"obj": pa_obj}, colors, 0.0, 0.0, size, size, modality=modality)
            circles = [
                (float(e.attrib["cx"]), float(e.attrib["cy"]), float(e.attrib["r"]))
                for e in svg.iter()
                if e.attrib.get("data-particle") == "1" and e.tag.endswith("circle")
            ]
            assert len(circles) == 400, f"particle count {len(circles)}"
            _assert_no_circle_overlap(circles, f"particle_array/{modality}/{size}")
            _assert_inside_panel([(c[0], c[1]) for c in circles], 0.0, 0.0, size, size, f"particle/{size}")
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    render_pptx_vector2d(slide, pa_grp, {"obj": pa_obj}, colors, 0.0, 0.0, 31.5, 31.5, modality="2.5d")
    boxes = _pptx_named_ovals(prs, "particle_obj_")
    assert len(boxes) == 400
    _assert_bboxes_disjoint(boxes, "particle_array/pptx")

    # Tall nanorods (height > lateral spacing) must still be row-disjoint on the 2D canvas.
    tall_rods = {
        "object_id": "obj",
        "entity_id": "e1",
        "generator": "particle_array",
        "params": {"shape": "nanorod", "grid": [3, 3], "spacing": 0.28, "radius": 0.11, "height": 0.6, "jitter": 0.03, "base_slab": True, "base_thickness": 0.14},
    }
    for modality in ("vector_2d", "2.5d"):
        svg = render_svg_vector2d(pa_grp, {"obj": tall_rods}, colors, 0.0, 0.0, 31.5, 31.5, modality=modality)
        rod_boxes = [
            (float(e.attrib["x"]), float(e.attrib["y"]), float(e.attrib["width"]), float(e.attrib["height"]))
            for e in svg.iter()
            if e.attrib.get("data-particle") == "1" and e.tag.endswith("rect")
        ]
        assert len(rod_boxes) == 9, f"tall rod count {len(rod_boxes)}"
        _assert_bboxes_disjoint(rod_boxes, f"tall_rods/{modality}")
        _assert_inside_panel(
            [(b[0] + b[2] * 0.5, b[1] + b[3] * 0.5) for b in rod_boxes], 0.0, 0.0, 31.5, 31.5, f"tall_rods/{modality}"
        )
    prs_tall = Presentation()
    slide_tall = prs_tall.slides.add_slide(prs_tall.slide_layouts[6])
    render_pptx_vector2d(slide_tall, pa_grp, {"obj": tall_rods}, colors, 0.0, 0.0, 31.5, 31.5, modality="2.5d")
    tall_boxes = _pptx_named_ovals(prs_tall, "particle_obj_")
    assert len(tall_boxes) == 9
    _assert_bboxes_disjoint(tall_boxes, "tall_rods/pptx")

    # particle_array anchor must still land on an actual particle center (2x2 regression from Phase 3)
    pa22 = {"object_id": "o22", "entity_id": "e1", "generator": "particle_array", "params": {"shape": "sphere", "grid": [2, 2], "spacing": 0.5, "radius": 0.11, "jitter": 0.0, "base_slab": False}}
    g22 = {"group_id": "g22", "member_object_ids": ["o22"], "camera": pa_grp["camera"]}
    u22, v22 = project_anchor_vector2d(
        {"anchor_id": "anc_p", "group_id": "g22", "object_id": "o22", "local_3d": [-0.25, -0.25, 0.1]},
        g22, {"o22": pa22}, modality="vector_2d",
    )
    svg_pa22 = render_svg_vector2d(g22, {"o22": pa22}, colors, 0.0, 0.0, 100.0, 100.0, modality="vector_2d")
    centers = [
        (float(e.attrib["cx"]) / 100.0, float(e.attrib["cy"]) / 100.0)
        for e in svg_pa22.iter()
        if e.attrib.get("data-particle") == "1"
    ]
    assert min(((u22 - cx) ** 2 + (v22 - cy) ** 2) ** 0.5 for cx, cy in centers) < 1e-3

    # crystal_cif: dense supercells shrink atoms instead of overlapping; oversized supercells fail fast.
    qd_ir = _load_ir("perovskite_qd_solar_cell")
    cif_node = next(n for n in qd_ir["geometry_nodes"] if n["generator"] == "crystal_cif")
    cif_oid = cif_node["object_id"]
    cif_grp = next(g for g in qd_ir["scene_groups"] if cif_oid in g["member_object_ids"])
    cif_colors = qd_ir["visual_direction"]["color_semantics"]
    ent_map = {e["id"]: e for e in qd_ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in qd_ir["evidence"]}

    # Default 2x2x2 LiF must stay clearly visible (no global min-distance shrink) and dense
    # supercells must shrink atom radii physically rather than intersecting in 3D / 2D.
    def _render_atom_radii(sc_vals, panel_mm):
        sc_ir = copy.deepcopy(qd_ir)
        sc_node = next(n for n in sc_ir["geometry_nodes"] if n["object_id"] == cif_oid)
        sc_node["params"]["supercell"] = sc_vals
        obj = {"object_id": cif_oid, "entity_id": sc_node["entity_id"], "generator": "crystal_cif", "params": sc_node["params"]}
        svg = render_svg_vector2d(cif_grp, {cif_oid: obj}, cif_colors, 0.0, 0.0, panel_mm, panel_mm, modality="2.5d", evidence_map=ev_map, entity_map=ent_map, base_dir=EXAMPLES)
        atoms = [
            (e.attrib["data-atom-sym"], float(e.attrib["r"]))
            for e in svg.iter()
            if "data-atom-sym" in e.attrib
        ]
        return atoms, obj

    atoms_default, _ = _render_atom_radii([2, 2, 2], 31.5)
    assert len(atoms_default) == 64
    r_default = [r for _sym, r in atoms_default]
    assert min(r_default) >= 0.5, f"default LiF atoms collapsed to invisible radii: {min(r_default)}"
    assert max(r_default) <= 1.5, f"default LiF atoms unexpectedly huge: {max(r_default)}"
    f_max = max(r for sym, r in atoms_default if sym == "F")
    li_max = max(r for sym, r in atoms_default if sym == "Li")
    assert f_max > li_max, "F atoms should be drawn larger than Li atoms in the default LiF crystal"

    atoms_dense, _ = _render_atom_radii([4, 4, 4], 31.5)
    assert len(atoms_dense) == 512
    r_dense = [r for _sym, r in atoms_dense]
    assert min(r_dense) >= 0.35, f"dense 4x4x4 atoms too small to read: {min(r_dense)}"
    assert sum(r_dense) / len(r_dense) < sum(r_default) / len(r_default), "dense supercell atoms must shrink"
    assert max(r_dense) <= max(r_default), "dense supercell atom radius exceeded the sparse lattice radius"

    for sc in ([3, 3, 3], [4, 4, 4]):
        sc_ir = copy.deepcopy(qd_ir)
        sc_node = next(n for n in sc_ir["geometry_nodes"] if n["object_id"] == cif_oid)
        sc_node["params"]["supercell"] = sc
        assert validate_ir_v1(sc_ir, base_dir=EXAMPLES) == []
        obj = {"object_id": cif_oid, "entity_id": sc_node["entity_id"], "generator": "crystal_cif", "params": sc_node["params"]}
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        render_pptx_vector2d(slide, cif_grp, {cif_oid: obj}, cif_colors, 0.0, 0.0, 80.0, 80.0, modality="2.5d", evidence_map=ev_map, entity_map=ent_map, base_dir=EXAMPLES)
        n_ovals = sum(1 for sh in slide.shapes if sh.name.startswith("Oval"))
        assert n_ovals >= 8 * sc[0] * sc[1] * sc[2], f"PPTX atom count {n_ovals}"
        with tempfile.TemporaryDirectory() as td:
            meta = build_scene_group_glb(
                cif_grp, {cif_oid: obj}, ent_map, ev_map, cif_colors, Path(td) / "c.glb", base_dir=EXAMPLES,
            )
            assert meta["vertices"] > 0 and meta["faces"] > 0

    too_big = copy.deepcopy(qd_ir)
    next(n for n in too_big["geometry_nodes"] if n["object_id"] == cif_oid)["params"]["supercell"] = [12, 12, 12]
    errs = validate_ir_v1(too_big, base_dir=EXAMPLES)
    assert any("CRYSTAL_TOO_LARGE" in e for e in errs), errs
    # Direct 2D render/API calls must enforce the same atom budget (no bypassing validator).
    too_big_obj = {
        "object_id": cif_oid,
        "entity_id": cif_node["entity_id"],
        "generator": "crystal_cif",
        "params": dict(cif_node["params"], supercell=[12, 12, 12]),
    }
    try:
        render_svg_vector2d(cif_grp, {cif_oid: too_big_obj}, cif_colors, 0.0, 0.0, 80.0, 80.0, modality="2.5d", evidence_map=ev_map, entity_map=ent_map, base_dir=EXAMPLES)
        raise AssertionError("2D renderer accepted an oversized crystal supercell")
    except ValueError as ex:
        assert "CRYSTAL_TOO_LARGE" in str(ex), str(ex)
    bad_sc = copy.deepcopy(qd_ir)
    next(n for n in bad_sc["geometry_nodes"] if n["object_id"] == cif_oid)["params"]["supercell"] = [0, 2, 2]
    assert any("CRYSTAL_PARAM_INVALID" in e for e in validate_ir_v1(bad_sc, base_dir=EXAMPLES))
    print("PASS test_generator_parameter_boundary_matrix")


def test_annotation_text_color_and_example_contrast() -> None:
    # All four example IRs must produce zero callout contrast issues.
    for name in EXAMPLE_NAMES:
        ir = _load_ir(name)
        assert validate_ir_v1(ir, base_dir=EXAMPLES) == [], f"{name} failed validation"
        issues, _metrics = audit_color_semantics(ir)
        callout_issues = [i for i in issues if i["code"].startswith("CALLOUT_CONTRAST")]
        assert callout_issues == [], f"{name} still has callout contrast issues: {callout_issues}"

    fe_ir = _load_ir("fe3o4_lif_multiscale")
    colors = fe_ir["visual_direction"]["color_semantics"]
    ann_map = {a["annotation_id"]: a for a in fe_ir["layout"]["annotations"]}
    # Object colour stays unchanged; only text uses the darker tone.
    assert ann_map["ann_core"]["semantic_color_key"] == "core_material"
    assert colors[ann_map["ann_core"]["semantic_color_key"]] == "#C95B3C"
    for aid in ("ann_core", "ann_iface_core", "ann_ion", "ann_shell"):
        tc = ann_map[aid].get("text_color")
        assert tc and wcag_contrast_ratio(tc, "#FFFFFF") >= 4.5, f"{aid} text_color {tc} fails WCAG 4.5:1"
    assert ann_map["ann_core"]["text_color"] != colors["core_material"]
    assert ann_map["ann_ion"]["text_color"] != colors["li_ion"]

    # Removing text_color from the light li_ion annotation must re-trigger the WCAG warning.
    stripped = copy.deepcopy(fe_ir)
    stripped["layout"]["annotations"] = [
        {k: v for k, v in a.items() if k != "text_color"} if a["annotation_id"] == "ann_ion" else a
        for a in stripped["layout"]["annotations"]
    ]
    issues, _ = audit_color_semantics(stripped)
    assert any(
        i["code"] == "CALLOUT_CONTRAST_LOW" and i["target_id"] == "ann_ion" for i in issues
    ), f"Expected CALLOUT_CONTRAST_LOW for ann_ion without text_color, got {issues}"

    # Low-contrast text_color still warns; invalid hex errors in audit; invalid schema pattern rejected.
    low = copy.deepcopy(fe_ir)
    next(a for a in low["layout"]["annotations"] if a["annotation_id"] == "ann_ion")["text_color"] = "#E6A817"
    issues_low, _ = audit_color_semantics(low)
    assert any(i["code"] == "CALLOUT_CONTRAST_LOW" and i["target_id"] == "ann_ion" for i in issues_low)

    bad_hex = copy.deepcopy(fe_ir)
    next(a for a in bad_hex["layout"]["annotations"] if a["annotation_id"] == "ann_core")["text_color"] = "#12"
    assert any("SCHEMA" in e for e in validate_ir_v1(bad_hex, base_dir=EXAMPLES))
    issues_hex, _ = audit_color_semantics(bad_hex)
    assert any(i["code"] == "INVALID_HEX_COLOR" and i["target_id"] == "ann_core" for i in issues_hex)

    # Rendered SVG + native PPTX must separate text colour from leader/dot semantic colour.
    with tempfile.TemporaryDirectory() as td:
        proj = Path(td) / "fe_2d.project"
        b = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "build", str(EXAMPLES / "fe3o4_lif_multiscale.figure.json"),
             "--out-dir", str(proj), "--modality", "vector_2d", "--backend", "vector2d"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=180,
        )
        assert b.returncode == 0, b.stderr[-2000:]
        svg_root = ET.fromstring((proj / "figure_editable.svg").read_text(encoding="utf-8"))
        leaders = {e.attrib.get("id"): e.attrib.get("stroke") for e in svg_root.iter() if e.attrib.get("id", "").startswith("leader_")}
        assert leaders["leader_ann_core"] == "#C95B3C"
        assert leaders["leader_ann_ion"] == "#E6A817"
        text_fills = {}
        for e in svg_root.iter():
            if e.tag.endswith("text") or e.tag.endswith("tspan"):
                txt = "".join(e.itertext())
                if txt.strip().startswith("Fe_3O_4") or txt.strip().startswith("Li^+") or "Fe" in txt or "Li" in txt:
                    fill = e.attrib.get("fill")
                    if fill:
                        text_fills[txt] = fill
        layered_fills = {e.attrib.get("fill") for e in svg_root.iter() if e.attrib.get("fill") in ("#7C2D12", "#92400E")}
        assert "#7C2D12" in layered_fills and "#92400E" in layered_fills, f"text_color not applied in SVG: {text_fills}"

        prs = Presentation(str(proj / "figure_editable.pptx"))
        shapes = {sh.name: sh for sl in prs.slides for sh in sl.shapes}
        run = shapes["ann_ann_core"].text_frame.paragraphs[0].runs[0]
        assert str(run.font.color.rgb) == "7C2D12", f"PPTX ann_core text color {run.font.color.rgb}"
        assert str(shapes["leader_ann_core"].line.color.rgb) == "C95B3C"
        run_ion = shapes["ann_ann_ion"].text_frame.paragraphs[0].runs[0]
        assert str(run_ion.font.color.rgb) == "92400E"
        assert str(shapes["leader_ann_ion"].line.color.rgb) == "E6A817"
    print("PASS test_annotation_text_color_and_example_contrast")


def test_gitattributes_pins_cif_bytes() -> None:
    import hashlib

    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "*.cif -text" in attrs, ".gitattributes must disable EOL conversion for *.cif"
    for cif in ("lif_rocksalt.cif", "lif_rocksalt_cod9008667.cif"):
        raw = (EXAMPLES / "data" / cif).read_bytes()
        assert b"\r" not in raw, f"{cif} contains CR bytes; scientific data must stay byte-exact LF"
        blob = subprocess.run(
            ["git", "show", f"HEAD:examples/data/{cif}"], cwd=str(ROOT), capture_output=True, timeout=30
        )
        if blob.returncode == 0:
            assert hashlib.sha256(blob.stdout).hexdigest() == hashlib.sha256(raw).hexdigest(), (
                f"HEAD blob for {cif} differs from working bytes"
            )
    r = subprocess.run(
        ["git", "check-attr", "text", "--", "examples/data/lif_rocksalt.cif", "examples/data/lif_rocksalt_cod9008667.cif"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=30,
    )
    assert r.returncode == 0, r.stderr
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    assert len(lines) == 2 and all(ln.endswith("text: unset") for ln in lines), f"git check-attr: {r.stdout}"

    # Reproduce the cross-device hazard: CRLF-converted CIF must still fail the strict hash check.
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        (tdir / "data").mkdir()
        src = (EXAMPLES / "data" / "lif_rocksalt_cod9008667.cif").read_bytes()
        (tdir / "data" / "lif_crlf.cif").write_bytes(src.replace(b"\n", b"\r\n"))
        ir = copy.deepcopy(_load_ir("perovskite_qd_solar_cell"))
        ev = next(e for e in ir["evidence"] if e.get("data_file"))
        ev["data_file"] = "data/lif_crlf.cif"
        errs = validate_ir_v1(ir, base_dir=tdir)
        assert any("EVIDENCE_HASH_MISMATCH" in e for e in errs), f"CRLF CIF should mismatch hash, got {errs}"
    print("PASS test_gitattributes_pins_cif_bytes")


def test_formal_env_lock_and_regression_entry() -> None:
    assert sys.version_info >= (3, 10), f"Python >= 3.10 required, got {sys.version}"
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'requires-python = ">=3.10"' in pyproject

    lock = ROOT / "requirements-lock.txt"
    assert lock.is_file(), "requirements-lock.txt missing (pip freeze of the formal environment)"
    lock_txt = lock.read_text(encoding="utf-8")
    for pkg in ("numpy==", "scipy==", "trimesh==", "ase==", "scikit-image==", "pillow==", "python-pptx==", "lxml==", "jsonschema==", "psutil=="):
        assert pkg in lock_txt, f"{pkg} missing from requirements-lock.txt"

    venv_dir = ROOT / ".venv"
    if venv_dir.is_dir():
        cfg = (venv_dir / "pyvenv.cfg").read_text(encoding="utf-8") if (venv_dir / "pyvenv.cfg").is_file() else ""
        assert "poc" not in cfg.lower(), f"formal .venv must not reuse the PoC environment: {cfg}"

    probe = subprocess.run(
        [sys.executable, "-m", "sci_fig.cli", "probe", "--redact-paths"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=60,
    )
    assert probe.returncode == 0, probe.stderr
    cap = json.loads(probe.stdout)
    assert cap["geometry"]["python_mesh"]["available"] is True
    assert cap["render"]["vector2d"]["available"] is True

    runner = ROOT / "tests" / "run_regression.py"
    assert runner.is_file(), "unified regression entry tests/run_regression.py missing"
    lst = subprocess.run([sys.executable, str(runner), "--list"], cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert lst.returncode == 0 and all(stage in lst.stdout for stage in ("phase1", "phase2", "phase3", "phase4", "phase5", "phase6", "qa")), lst.stdout
    bad = subprocess.run([sys.executable, str(runner), "--only", "does_not_exist"], cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert bad.returncode != 0
    print("PASS test_formal_env_lock_and_regression_entry")


if __name__ == "__main__":
    test_membrane_bilayer_2d_overlap_boundary_matrix()
    test_generator_parameter_boundary_matrix()
    test_annotation_text_color_and_example_contrast()
    test_gitattributes_pins_cif_bytes()
    test_formal_env_lock_and_regression_entry()
    print("ALL PHASE 6 QUALITY, BOUNDARY, CONTRAST, DATA-INTEGRITY & ENV TESTS PASSED!")
