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
from sci_fig.backends.render_vector2d import (
    _beaker_2d_layout,
    _core_shell_2d_radii,
    _particle_array_2d_layout,
    project_anchor_vector2d,
    render_pptx_vector2d,
    render_svg_vector2d,
)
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


def _line_width_mm_pptx(sh) -> float:
    try:
        lw = sh.line.width
        if lw is None:
            return 0.0
        return float(lw.pt) * 25.4 / 72.0
    except Exception:
        return 0.0


def _pptx_outer_bbox(sh):
    """Final painted bounding box (mm) of a PPTX shape: geometry bbox expanded by line width/2."""
    x, y = sh.left / 36000.0, sh.top / 36000.0
    w, h = sh.width / 36000.0, sh.height / 36000.0
    half = _line_width_mm_pptx(sh) * 0.5
    return (x - half, y - half, w + 2.0 * half, h + 2.0 * half)


def _svg_painted_outer_radius(e) -> float:
    return float(e.attrib["r"]) + float(e.attrib.get("stroke-width", 0) or 0) * 0.5


def _svg_painted_outer_bbox(e):
    """Final painted bounding box (mm) of an SVG circle/rect/ellipse, including centered stroke."""
    tag = e.tag.split("}")[-1]
    sw = float(e.attrib.get("stroke-width", 0) or 0)
    if tag == "circle":
        cx, cy = float(e.attrib["cx"]), float(e.attrib["cy"])
        r = _svg_painted_outer_radius(e)
        return (cx - r, cy - r, 2.0 * r, 2.0 * r)
    if tag == "ellipse":
        cx, cy = float(e.attrib["cx"]), float(e.attrib["cy"])
        rx = float(e.attrib["rx"]) + sw * 0.5
        ry = float(e.attrib["ry"]) + sw * 0.5
        return (cx - rx, cy - ry, 2.0 * rx, 2.0 * ry)
    if tag == "rect":
        x, y = float(e.attrib["x"]), float(e.attrib["y"])
        w, h = float(e.attrib["width"]), float(e.attrib["height"])
        return (x - sw * 0.5, y - sw * 0.5, w + sw, h + sw)
    raise AssertionError(f"Unsupported SVG element for painted bbox: {tag}")


def _svg_membrane_heads(root: ET.Element):
    """(cx, cy, painted_outer_radius) including stroke width."""
    out = []
    for e in root.iter():
        if e.attrib.get("data-membrane-head") == "1":
            out.append((float(e.attrib["cx"]), float(e.attrib["cy"]), _svg_painted_outer_radius(e)))
    return out


def _svg_tail_capsules(root: ET.Element):
    """(x, y_min, y_max, half_stroke_mm) for every membrane tail line (round caps included)."""
    out = []
    for e in root.iter():
        if e.attrib.get("data-membrane-tail") == "1":
            x1, y1 = float(e.attrib["x1"]), float(e.attrib["y1"])
            y2 = float(e.attrib["y2"])
            half = float(e.attrib.get("stroke-width", 0) or 0) * 0.5
            out.append((x1, min(y1, y2) - half, max(y1, y2) + half, half))
    return out


def _pptx_named_ovals(prs, prefix: str):
    """All shapes with name prefix as (painted_x, painted_y, painted_w, painted_h, name) incl. stroke."""
    out = []
    for slide in prs.slides:
        for sh in slide.shapes:
            if sh.name.startswith(prefix):
                bx, by, bw, bh = _pptx_outer_bbox(sh)
                out.append((bx, by, bw, bh, sh.name))
    return out


def _pptx_shapes_by_prefix(prs, prefix: str):
    out = []
    for slide in prs.slides:
        for sh in slide.shapes:
            if sh.name.startswith(prefix):
                out.append(sh)
    return out


def _pptx_tail_capsules(prs, prefix: str):
    out = []
    for sh in _pptx_shapes_by_prefix(prs, prefix):
        ln_el = sh.line._get_or_add_ln()
        # ECMA-376 DrawingML ST_LineCap requires "rnd" (PowerPoint rejects "round" as corrupted XML).
        assert ln_el.get("cap") == "rnd", f"PPTX tail connector {sh.name} missing OOXML round cap 'rnd' (cap={ln_el.get('cap')!r})"
        gain = _line_width_mm_pptx(sh)
        half = gain * 0.5
        x, y = sh.left / 36000.0, sh.top / 36000.0
        w, h = sh.width / 36000.0, sh.height / 36000.0
        # Membrane tails are vertical connectors; round caps add `half` beyond both endpoints and sides.
        out.append((x + w * 0.5, y - half, y + h + half, half))
    return out


def _assert_no_circle_overlap(centers, label: str, tol: float = 0.03) -> None:
    for i in range(len(centers)):
        for j in range(i + 1, len(centers)):
            x1, y1, r1 = centers[i]
            x2, y2, r2 = centers[j]
            d = ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5
            assert d >= r1 + r2 - tol, f"{label}: circles {i},{j} overlap (dist={d:.3f} < r1+r2={r1 + r2:.3f})"


def _assert_capsules_disjoint(caps, label: str, tol: float = 0.03) -> None:
    for i in range(len(caps)):
        x1, ya1, yb1, h1 = caps[i]
        for j in range(i + 1, len(caps)):
            x2, ya2, yb2, h2 = caps[j]
            # Upper/lower leaflet tails of the same lipid now meet exactly at the midplane
            # (each round cap stops one cap radius short) and must not overlap either.
            ox = (h1 + h2) - abs(x1 - x2)
            oy = min(yb1, yb2) - max(ya1, ya2)
            assert not (ox > tol and oy > tol), f"{label}: tail capsules {i},{j} overlap by {ox:.3f}x{oy:.3f} mm"


def _segment_circle_distance(seg_x: float, y1: float, y2: float, cx: float, cy: float) -> float:
    yy = min(max(cy, y1), y2)
    return ((seg_x - cx) ** 2 + (yy - cy) ** 2) ** 0.5


def _assert_membrane_painted_invariants(heads, tails, panel, label: str, tol: float = 0.002) -> None:
    px, py, pw, ph = panel
    _assert_no_circle_overlap(heads, label, tol=tol)
    for hx, hy, hr in heads:
        assert hx - hr >= px - 0.05 and hx + hr <= px + pw + 0.05 and hy - hr >= py - 0.05 and hy + hr <= py + ph + 0.05, (
            f"{label}: painted head at ({hx:.2f},{hy:.2f}) r={hr:.3f} escapes panel"
        )
    cols = sorted({round(hx, 4) for hx, _hy, _hr in heads})
    if len(cols) > 1:
        min_pitch = min(cols[i + 1] - cols[i] for i in range(len(cols) - 1))
        max_head_d = 2.0 * max(hr for _hx, _hy, hr in heads)
        assert max_head_d <= min_pitch + tol, f"{label}: painted head diameter {max_head_d:.4f} exceeds column pitch {min_pitch:.4f}"
    if tails:
        for tx, ya, yb, half in tails:
            assert px - 0.05 <= tx - half and tx + half <= px + pw + 0.05 and py - 0.05 <= ya and yb <= py + ph + 0.05, (
                f"{label}: painted tail capsule at x={tx:.2f} escapes panel"
            )
        _assert_capsules_disjoint(tails, label, tol=tol)
        head_col_idx = [min(range(len(cols)), key=lambda i: abs(cols[i] - hx)) for hx, _hy, _hr in heads]
        for tx, ya, yb, half in tails:
            owner_idx = min(range(len(cols)), key=lambda i: abs(cols[i] - tx))
            for (hx, hy, hr), j_idx in zip(heads, head_col_idx):
                if j_idx == owner_idx:
                    continue
                d = _segment_circle_distance(tx, ya, yb, hx, hy)
                assert d >= hr + half - tol, (
                    f"{label}: tail at x={tx:.2f} overlaps neighbouring head at ({hx:.2f},{hy:.2f}) (d={d:.4f} < {hr + half:.4f})"
                )


def _assert_bboxes_disjoint(boxes, label: str, tol: float = 0.03) -> None:
    for i in range(len(boxes)):
        x1, y1, w1, h1 = boxes[i][:4]
        for j in range(i + 1, len(boxes)):
            x2, y2, w2, h2 = boxes[j][:4]
            ox = min(x1 + w1, x2 + w2) - max(x1, x2)
            oy = min(y1 + h1, y2 + h2) - max(y1, y2)
            assert not (ox > tol and oy > tol), f"{label}: boxes {i},{j} overlap by {ox:.3f}x{oy:.3f} mm"


def _assert_boxes_inside_panel(boxes, x: float, y: float, w: float, h: float, label: str, tol: float = 0.05) -> None:
    for bx, by, bw, bh in (b[:4] for b in boxes):
        assert bx >= x - tol and by >= y - tol and bx + bw <= x + w + tol and by + bh <= y + h + tol, (
            f"{label}: painted bbox ({bx:.2f},{by:.2f},{bw:.2f},{bh:.2f}) escapes panel [{x},{y},{w},{h}]"
        )


def _assert_inside_panel(points, x: float, y: float, w: float, h: float, label: str, tol: float = 0.05) -> None:
    for px, py in points:
        assert x - tol <= px <= x + w + tol and y - tol <= py <= y + h + tol, (
            f"{label}: point ({px:.2f},{py:.2f}) escapes panel [{x},{y},{w},{h}]"
        )


def _pptx_ovals_as_circles(prs, prefix: str):
    out = []
    for x, y, w, h, _name in _pptx_named_ovals(prs, prefix):
        out.append((x + w * 0.5, y + h * 0.5, min(w, h) * 0.5))
    return out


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
        # Tail-dominated envelopes (tail_radius >> head_radius) must still fit inside the panel.
        (
            "tail_dominated_envelope",
            {**base_params, "n_lipids": 3, "n_rows": 2, "width": 2.0, "depth": 1.2, "thickness": 0.75, "head_radius": 0.02, "tail_radius": 0.17},
        ),
        (
            "two_lipid_tail_limit",
            {**base_params, "n_lipids": 2, "n_rows": 3, "width": 2.0, "depth": 2.0, "thickness": 0.75, "head_radius": 0.02, "tail_radius": (1.0 / 5.1) * 0.999},
        ),
        (
            "high_n_rounding_repro",
            {**base_params, "n_lipids": 37, "width": 7.92, "head_radius": 0.11, "tail_radius": 0.03},
        ),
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
                tails = _svg_tail_capsules(svg)
                assert len(heads) == 2 * n_lipids, f"{case_name}/{modality}/{size}: head count {len(heads)}"
                assert len(tails) == 4 * n_lipids, f"{case_name}/{modality}/{size}: tail count {len(tails)}"
                _assert_membrane_painted_invariants(
                    heads, tails, (0.0, 0.0, size, size), f"{case_name}/{modality}/svg/{size}"
                )

        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        render_pptx_vector2d(slide, grp, {oid: node}, colors, 0.0, 0.0, 31.5, 31.5, modality="2.5d")
        pptx_heads = _pptx_ovals_as_circles(prs, f"membrane_head_{oid}_")
        pptx_tails = _pptx_tail_capsules(prs, f"membrane_tail_{oid}_")
        assert len(pptx_heads) == 2 * n_lipids, f"{case_name}: PPTX head count {len(pptx_heads)}"
        assert len(pptx_tails) == 4 * n_lipids, f"{case_name}: PPTX tail count {len(pptx_tails)}"
        _assert_membrane_painted_invariants(pptx_heads, pptx_tails, (0.0, 0.0, 31.5, 31.5), f"{case_name}/pptx/2.5d")

    # Tail-line anchor: the mRNA example anchor sits on a drawn tail (x = column + 1.55*tail_r),
    # so its projected uv must land on an actual drawn tail segment, not between two tails.
    anc_tail_line = next(a for a in ir0["anchors"] if a["anchor_id"] == "anc_membrane_core")
    au, av = project_anchor_vector2d(anc_tail_line, grp, {oid: node0}, modality="2.5d")
    svg_a = render_svg_vector2d(grp, {oid: node0}, colors, 0.0, 0.0, 31.5, 31.5, modality="2.5d")
    target_x, target_y = au * 31.5, av * 31.5
    tail_els = [e for e in svg_a.iter() if e.attrib.get("data-membrane-tail") == "1"]
    assert any(
        abs(float(e.attrib["x1"]) - target_x) <= 0.02
        and min(float(e.attrib["y1"]), float(e.attrib["y2"])) - float(e.attrib.get("stroke-width", 0) or 0) * 0.5
        <= target_y
        <= max(float(e.attrib["y1"]), float(e.attrib["y2"])) + float(e.attrib.get("stroke-width", 0) or 0) * 0.5
        for e in tail_els
    ), f"membrane tail anchor ({target_x:.3f},{target_y:.3f}) does not land on any drawn tail"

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
        svg_tails = _svg_tail_capsules(svg_root)
        assert len(svg_heads) == 80 and len(svg_tails) == 160
        repro_panel = (146.0, 16.0, 31.5, 31.5)  # node_step4_membrane img_side placement
        _assert_membrane_painted_invariants(svg_heads, svg_tails, repro_panel, "repro_svg")
        cols = sorted({round(h[0], 2) for h in svg_heads})
        min_pitch = min(cols[i + 1] - cols[i] for i in range(len(cols) - 1))
        outer_d_svg = 2.0 * max(h[2] for h in svg_heads)
        assert outer_d_svg <= min_pitch + 0.03, f"SVG painted outer diameter {outer_d_svg:.3f} > pitch {min_pitch:.3f}"
        prs = Presentation(str(proj / "figure_editable.pptx"))
        pptx_heads = _pptx_ovals_as_circles(prs, f"membrane_head_{oid}_")
        pptx_tails = _pptx_tail_capsules(prs, f"membrane_tail_{oid}_")
        assert len(pptx_heads) == 80 and len(pptx_tails) == 160
        _assert_membrane_painted_invariants(pptx_heads, pptx_tails, repro_panel, "repro_pptx")
        pcols = sorted({round(h[0], 2) for h in pptx_heads})
        pmin_pitch = min(pcols[i + 1] - pcols[i] for i in range(len(pcols) - 1))
        outer_d_pptx = 2.0 * max(h[2] for h in pptx_heads)
        assert outer_d_pptx <= pmin_pitch + 0.05, f"PPTX painted outer diameter {outer_d_pptx:.3f} > pitch {pmin_pitch:.3f}"
        print(
            f"  repro painted: SVG pitch={min_pitch:.3f}mm outer_d={outer_d_svg:.3f}mm; "
            f"PPTX pitch={pmin_pitch:.3f}mm outer_d={outer_d_pptx:.3f}mm"
        )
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
        ("membrane_bilayer", {"n_lipids": 3, "n_rows": 2, "width": 2.0, "depth": 1.2, "thickness": 0.75, "head_radius": 0.02, "tail_radius": 0.17}),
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
        layout_pa = _particle_array_2d_layout(pa_params, 0.0, 0.0, 31.5, 31.5, modality == "2.5d")
        layout_pa120 = _particle_array_2d_layout(pa_params, 0.0, 0.0, 120.0, 120.0, modality == "2.5d")
        for size, expected_layout in ((31.5, layout_pa), (120.0, layout_pa120)):
            svg = render_svg_vector2d(pa_grp, {"obj": pa_obj}, colors, 0.0, 0.0, size, size, modality=modality)
            # Final painted circles: radius + stroke/2 must equal the validated physical envelope `pr`.
            circles = [
                (float(e.attrib["cx"]), float(e.attrib["cy"]), _svg_painted_outer_radius(e))
                for e in svg.iter()
                if e.attrib.get("data-particle") == "1" and e.tag.endswith("circle")
            ]
            assert len(circles) == 400, f"particle count {len(circles)}"
            for _cx, _cy, r_out in circles:
                assert abs(r_out - expected_layout["pr"]) <= 0.03, (
                    f"painted particle radius {r_out:.3f} != physical envelope pr {expected_layout['pr']:.3f}"
                )
            _assert_no_circle_overlap(circles, f"particle_array/{modality}/{size}")
            _assert_boxes_inside_panel(
                [(c[0] - c[2], c[1] - c[2], 2.0 * c[2], 2.0 * c[2]) for c in circles],
                0.0, 0.0, size, size, f"particle/{modality}/{size}",
            )
            slab_shapes = [e for e in svg.iter() if e.attrib.get("data-slab") is not None]
            assert slab_shapes, "slab missing"
            for se in slab_shapes:
                if se.tag.endswith("polygon"):
                    pts = [tuple(float(v) for v in p.split(",")) for p in se.attrib["points"].split()]
                    sw = float(se.attrib.get("stroke-width", 0) or 0)
                    xs = [p[0] for p in pts]
                    ys = [p[1] for p in pts]
                    _assert_boxes_inside_panel(
                        [(min(xs) - sw * 0.5, min(ys) - sw * 0.5, max(xs) - min(xs) + sw, max(ys) - min(ys) + sw)],
                        0.0, 0.0, size, size, f"slab/{modality}/{size}",
                    )
                else:
                    _assert_boxes_inside_panel([_svg_painted_outer_bbox(se)], 0.0, 0.0, size, size, f"slab/{modality}/{size}")
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    render_pptx_vector2d(slide, pa_grp, {"obj": pa_obj}, colors, 0.0, 0.0, 31.5, 31.5, modality="2.5d")
    boxes = _pptx_named_ovals(prs, "particle_obj_")  # painted bbox incl. stroke
    assert len(boxes) == 400
    _assert_bboxes_disjoint(boxes, "particle_array/pptx")
    _assert_boxes_inside_panel(boxes, 0.0, 0.0, 31.5, 31.5, "particle_array/pptx")

    # Tall nanorods (height > lateral spacing) must still be row-disjoint after stroke + 2.5D caps.
    tall_params = {"shape": "nanorod", "grid": [3, 3], "spacing": 0.28, "radius": 0.11, "height": 0.6, "jitter": 0.03, "base_slab": True, "base_thickness": 0.14}
    tall_rods = {"object_id": "obj", "entity_id": "e1", "generator": "particle_array", "params": tall_params}
    for modality in ("vector_2d", "2.5d"):
        layout_t = _particle_array_2d_layout(tall_params, 0.0, 0.0, 31.5, 31.5, modality == "2.5d")
        exp_w = 2.0 * layout_t["pr"]
        exp_h = layout_t["rod_h"] + (layout_t["cap_px"] if modality == "2.5d" else 0.0)
        svg = render_svg_vector2d(pa_grp, {"obj": tall_rods}, colors, 0.0, 0.0, 31.5, 31.5, modality=modality)
        rect_boxes = [
            _svg_painted_outer_bbox(e)
            for e in svg.iter()
            if e.attrib.get("data-particle") == "1" and e.tag.endswith("rect")
        ]
        cap_boxes = [
            _svg_painted_outer_bbox(e)
            for e in svg.iter()
            if e.attrib.get("data-particle-cap") == "1"
        ]
        assert len(rect_boxes) == 9, f"tall rod count {len(rect_boxes)}"
        assert len(cap_boxes) == (9 if modality == "2.5d" else 0)
        # True-scale projection: depth rows stay at the input 3D spacing (tall rods occlude the
        # rows behind them in painter's order, they are not re-pitched).
        row_bases = sorted({round(it["row_base_y"], 6) for it in layout_t["items"]})
        assert len(row_bases) == 3
        exp_step = tall_params["spacing"] * layout_t["scale"]
        for i in range(len(row_bases) - 1):
            assert abs((row_bases[i + 1] - row_bases[i]) - exp_step) <= 0.01, (
                f"tall rod depth row step {row_bases[i + 1] - row_bases[i]:.4f} != input spacing*scale {exp_step:.4f}"
            )
        unions = []
        for rb in rect_boxes:
            u = list(rb)
            rcx = rb[0] + rb[2] * 0.5
            for cb in cap_boxes:
                ccx = cb[0] + cb[2] * 0.5
                if abs(ccx - rcx) < 0.05 and abs((cb[1] + cb[3]) - rb[1]) <= max(0.6, 2.5 * layout_t["cap_px"] + 0.05):
                    x0 = min(u[0], cb[0])
                    y0 = min(u[1], cb[1])
                    x1 = max(u[0] + u[2], cb[0] + cb[2])
                    y1 = max(u[1] + u[3], cb[1] + cb[3])
                    u = [x0, y0, x1 - x0, y1 - y0]
                    break
            assert abs(u[2] - exp_w) <= 0.06, f"{modality}: painted rod width {u[2]:.3f} != envelope {exp_w:.3f}"
            assert abs(u[3] - exp_h) <= 0.08, f"{modality}: painted rod height {u[3]:.3f} != envelope {exp_h:.3f}"
            unions.append(tuple(u))
        _assert_boxes_inside_panel(unions, 0.0, 0.0, 31.5, 31.5, f"tall_rods/{modality}")

    # Short rods (height <= row spacing) remain fully disjoint row-to-row after stroke + 2.5D caps.
    short_params = {"shape": "nanorod", "grid": [3, 3], "spacing": 0.5, "radius": 0.11, "height": 0.24, "jitter": 0.0, "base_slab": True, "base_thickness": 0.14}
    short_rods = {"object_id": "obj", "entity_id": "e1", "generator": "particle_array", "params": short_params}
    for modality in ("vector_2d", "2.5d"):
        svg_s = render_svg_vector2d(pa_grp, {"obj": short_rods}, colors, 0.0, 0.0, 31.5, 31.5, modality=modality)
        rect_s = [_svg_painted_outer_bbox(e) for e in svg_s.iter() if e.attrib.get("data-particle") == "1" and e.tag.endswith("rect")]
        cap_s = [_svg_painted_outer_bbox(e) for e in svg_s.iter() if e.attrib.get("data-particle-cap") == "1"]
        assert len(rect_s) == 9 and len(cap_s) == (9 if modality == "2.5d" else 0)
        short_unions = []
        for rb in rect_s:
            u = list(rb)
            rcx = rb[0] + rb[2] * 0.5
            for cb in cap_s:
                if abs((cb[0] + cb[2] * 0.5) - rcx) < 0.05 and abs((cb[1] + cb[3]) - rb[1]) <= max(0.6, 3.0 * cb[3]):
                    u = [
                        min(u[0], cb[0]), min(u[1], cb[1]),
                        max(u[0] + u[2], cb[0] + cb[2]) - min(u[0], cb[0]),
                        max(u[1] + u[3], cb[1] + cb[3]) - min(u[1], cb[1]),
                    ]
                    break
            short_unions.append(tuple(u))
        _assert_bboxes_disjoint(short_unions, f"short_rods/{modality}")
    prs_tall = Presentation()
    slide_tall = prs_tall.slides.add_slide(prs_tall.slide_layouts[6])
    render_pptx_vector2d(slide_tall, pa_grp, {"obj": tall_rods}, colors, 0.0, 0.0, 31.5, 31.5, modality="2.5d")
    rect_boxes_p = _pptx_named_ovals(prs_tall, "particle_obj_")
    cap_boxes_p = _pptx_named_ovals(prs_tall, "particle_cap_obj_")
    assert len(rect_boxes_p) == 9 and len(cap_boxes_p) == 9
    caps_by_suffix = {b[4][len("particle_cap_obj_"):]: b for b in cap_boxes_p}
    unions_p = []
    for b in rect_boxes_p:
        suffix = b[4][len("particle_obj_"):]
        u = list(b[:4])
        if suffix in caps_by_suffix:
            cb = caps_by_suffix[suffix]
            x0 = min(u[0], cb[0])
            y0 = min(u[1], cb[1])
            x1 = max(u[0] + u[2], cb[0] + cb[2])
            y1 = max(u[1] + u[3], cb[1] + cb[3])
            u = [x0, y0, x1 - x0, y1 - y0]
        unions_p.append(tuple(u))
    _assert_boxes_inside_panel(unions_p, 0.0, 0.0, 31.5, 31.5, "tall_rods/pptx")
    for u in unions_p:
        assert abs(u[2] - 2.0 * layout_t["pr"]) <= 0.05, f"PPTX rod painted width {u[2]:.3f} != 2*pr {2 * layout_t['pr']:.3f}"
        assert abs(u[3] - (layout_t["rod_h"] + layout_t["cap_px"])) <= 0.05, f"PPTX rod painted height {u[3]:.3f} != envelope"

    # nanosheet_wrinkled: extreme valid wrinkle_amplitude must stay inside the SVG panel (amplitude clamped to panel budget).
    import re as _re

    ns_params = {"layers": 1, "wrinkle_amplitude": 5.0, "grid_n": 12, "alpha": 1.0}
    ns_obj = {"object_id": "obj", "entity_id": "e1", "generator": "nanosheet_wrinkled", "params": ns_params}
    svg_ns = render_svg_vector2d(pa_grp, {"obj": ns_obj}, colors, 0.0, 0.0, 80.0, 80.0, modality="vector_2d")
    ns_coords = []
    for pe in svg_ns.iter():
        if pe.tag.endswith("path"):
            nums = _re.findall(r"-?\d+\.\d+", pe.attrib.get("d", ""))
            ns_coords.extend((float(nums[i]), float(nums[i + 1])) for i in range(0, len(nums) - 1, 2))
    assert ns_coords, "nanosheet SVG path missing"
    _assert_inside_panel(ns_coords, 0.0, 0.0, 80.0, 80.0, "nanosheet_extreme_amplitude")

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
    # Direct color-audit calls must reject hex strings lacking '#' or with non-hex characters.
    for bad_tc in ("123456", "##123456", "#12G456"):
        bad_tc_ir = copy.deepcopy(fe_ir)
        next(a for a in bad_tc_ir["layout"]["annotations"] if a["annotation_id"] == "ann_ion")["text_color"] = bad_tc
        iss_tc, _ = audit_color_semantics(bad_tc_ir)
        assert any(i["code"] == "INVALID_HEX_COLOR" and i["target_id"] == "ann_ion" for i in iss_tc), (
            f"color audit accepted malformed text_color {bad_tc!r}: {iss_tc}"
        )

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


def _point_in_polygon(px: float, py: float, poly) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > py) != (y2 > py)) and (px < (x2 - x1) * (py - y1) / (y2 - y1) + x1):
            inside = not inside
    return inside


def test_example_25d_oblique_slab_alignment() -> None:
    """Perovskite + electrocatalysis 2.5D examples: slab, particles/rods, anchors share one oblique projection."""
    cases = [
        ("perovskite_qd_solar_cell", "obj_qd_film", None),
        ("electrocatalysis_nanosheet", "obj_cu_array", "anc_cu_site"),
    ]
    for name, obj_id, anchor_id in cases:
        ir = _load_ir(name)
        node = next(n for n in ir["geometry_nodes"] if n["object_id"] == obj_id)
        grp = next(g for g in ir["scene_groups"] if obj_id in g["member_object_ids"])
        node_layout = next(n for n in ir["layout"]["nodes"] if n.get("ref_id") == grp["group_id"])
        img_side = min(node_layout["w_mm"] - 2.0, node_layout["h_mm"] - 12.0)
        img_x = node_layout["x_mm"] + (node_layout["w_mm"] - img_side) * 0.5
        img_y = node_layout["y_mm"] + 1.0
        layout = _particle_array_2d_layout(node["params"], img_x, img_y, img_side, img_side, True)
        assert layout["oblique_k"] > 0.0 and layout["slab"] is not None
        is_rod = layout["shape"] in ("cylinder", "nanorod")

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / f"{name}_25d.project"
            b = subprocess.run(
                [sys.executable, "-m", "sci_fig.cli", "build", str(EXAMPLES / f"{name}.figure.json"),
                 "--out-dir", str(proj), "--modality", "2.5d", "--backend", "vector2d"],
                cwd=str(ROOT), capture_output=True, text=True, timeout=180,
            )
            assert b.returncode == 0, b.stderr[-1500:]
            svg_root = ET.fromstring((proj / "figure_editable.svg").read_text(encoding="utf-8"))

            # 1. SVG slab top face equals the shared oblique layout polygon (and is genuinely tilted).
            top_el = next(e for e in svg_root.iter() if e.attrib.get("data-slab") == "top")
            pts = [tuple(float(v) for v in p.split(",")) for p in top_el.attrib["points"].split()]
            exp_top = layout["slab"]["top"]
            assert len(pts) == 4
            for got, exp in zip(pts, exp_top):
                assert abs(got[0] - exp[0]) <= 0.05 and abs(got[1] - exp[1]) <= 0.05, f"{name}: slab vertex {got} != {exp}"
            dx_back = pts[2][0] - pts[1][0]
            dy_back = pts[2][1] - pts[1][1]
            assert dx_back > 0.5 * layout["pr"] and dy_back < -2.0 * layout["pr"], (
                f"{name}: slab top face not oblique (dx={dx_back:.2f}, ny={dy_back:.2f})"
            )
            for face in ("front", "right"):
                assert any(e.attrib.get("data-slab") == face for e in svg_root.iter()), f"{name}: slab face {face} missing"

            # 2. Every drawn particle matches the shared oblique layout, sits on the slab top face and stays inside the panel.
            shapes = [e for e in svg_root.iter() if e.attrib.get("data-particle") == "1"]
            assert len(shapes) == layout["nx"] * layout["ny"]
            drawn = []
            for e in shapes:
                bb = _svg_painted_outer_bbox(e)
                if e.tag.endswith("rect"):
                    drawn.append((bb[0] + bb[2] * 0.5, bb[1] + bb[3], bb))
                else:
                    drawn.append((bb[0] + bb[2] * 0.5, bb[1] + bb[3] * 0.5, bb))
            for it in layout["items"]:
                target = (it["px"], it["row_base_y"]) if is_rod else (it["px"], it["py"])
                dmin = min(((d[0] - target[0]) ** 2 + (d[1] - target[1]) ** 2) ** 0.5 for d in drawn)
                assert dmin <= 0.06, f"{name}: drawn particle missing for {(it['ix'], it['iy'])} (d={dmin})"
                assert _point_in_polygon(it["px"], it["row_base_y"] - 0.02, exp_top), (
                    f"{name}: particle {(it['ix'], it['iy'])} base not on slab top face"
                )
            _assert_boxes_inside_panel(
                [d[2] for d in drawn], img_x, img_y, img_side, img_side, f"{name}/svg_particles"
            )
            # Staircase check: back rows shift along the oblique depth vector (+x, -y).
            front = next(it for it in layout["items"] if it["ix"] == 0 and it["iy"] == 0)
            back = next(it for it in layout["items"] if it["ix"] == 0 and it["iy"] == layout["ny"] - 1)
            assert back["px"] > front["px"] + 0.02 and back["row_base_y"] < front["row_base_y"] - 0.02, (
                f"{name}: depth rows do not follow the oblique vector"
            )

            # 3. PPTX uses the same freeform slab faces and the same particle positions.
            prs = Presentation(str(proj / "figure_editable.pptx"))
            shp = {sh.name: sh for sl in prs.slides for sh in sl.shapes}
            for face in ("top", "front", "right"):
                assert f"slab_{obj_id}_{face}" in shp, f"{name}: PPTX slab face {face} missing"
            sh_top = shp[f"slab_{obj_id}_top"]
            tb = (sh_top.left / 36000.0, sh_top.top / 36000.0, sh_top.width / 36000.0, sh_top.height / 36000.0)
            ex = (
                min(p[0] for p in exp_top),
                min(p[1] for p in exp_top),
                max(p[0] for p in exp_top) - min(p[0] for p in exp_top),
                max(p[1] for p in exp_top) - min(p[1] for p in exp_top),
            )
            assert abs(tb[0] - ex[0]) <= 0.15 and abs(tb[1] - ex[1]) <= 0.15 and abs(tb[2] - ex[2]) <= 0.15 and abs(tb[3] - ex[3]) <= 0.15, (
                f"{name}: PPTX slab top geometry bbox {tb} inconsistent with shared layout bbox {ex}"
            )
            pptx_particles = [sh for sh in shp.values() if sh.name.startswith(f"particle_{obj_id}_")]
            assert len(pptx_particles) == layout["nx"] * layout["ny"]
            for sh in pptx_particles:
                bb = _pptx_outer_bbox(sh)
                cx = bb[0] + bb[2] * 0.5
                cy = (bb[1] + bb[3]) if is_rod else (bb[1] + bb[3] * 0.5)
                dmin = min(
                    ((cx - it["px"]) ** 2 + (cy - (it["row_base_y"] if is_rod else it["py"])) ** 2) ** 0.5
                    for it in layout["items"]
                )
                assert dmin <= 0.12, f"{name}: PPTX particle {sh.name} mismatches shared layout (d={dmin})"
                _assert_boxes_inside_panel([bb], img_x, img_y, img_side, img_side, f"{name}/pptx_{sh.name}")

            # 4. Anchor (Cu site) must land on the drawn centre rod tip.
            if anchor_id:
                fir = json.loads((proj / "figure_ir.json").read_text(encoding="utf-8"))
                anc = next(a for a in fir["anchors"] if a["anchor_id"] == anchor_id)
                au, av = anc["projected_uv"]
                ax, ay = img_x + au * img_side, img_y + av * img_side
                center_it = next(it for it in layout["items"] if it["ix"] == layout["nx"] // 2 and it["iy"] == layout["ny"] // 2)
                assert abs(ax - center_it["px"]) <= 0.12 and abs(ay - center_it["tip_y"]) <= 0.12, (
                    f"{name}: anchor {anchor_id} at ({ax:.2f},{ay:.2f}) misses drawn rod tip ({center_it['px']:.2f},{center_it['tip_y']:.2f})"
                )
    print("PASS test_example_25d_oblique_slab_alignment")


def test_beaker_and_core_shell_consistency() -> None:
    """Beaker 2D/3D robustness for empty/low-fill/thin beakers and coupled core_shell shell/coating parity."""
    import re as _re

    colors = {
        "precursor_liquid": "#4C9BE8",
        "core_material": "#C95B3C",
        "carbon_shell": "#3D5A80",
        "substrate": "#5C677D",
        "electrolyte": "#A8D5E5",
    }
    cam = {"eye": [3, -3, 2], "target": [0, 0, 0], "up": [0, 0, 1], "fov_deg": 35, "resolution": [512, 512]}

    # 1. Beaker 2D/2.5D: empty beaker draws no liquid; low-fill/tiny panels keep positive shape sizes inside the glass/panel.
    beaker_cases = [
        {"radius": 0.5, "height": 1.0, "wall_thickness": 0.05, "liquid_fill": 0.0},
        {"radius": 0.5, "height": 1.0, "wall_thickness": 0.05, "liquid_fill": 0.02},
        {"radius": 0.12, "wall_thickness": 0.115, "height": 0.6, "liquid_fill": 0.5},
    ]
    for params in beaker_cases:
        assert generator_param_errors("beaker_liquid", params) == []
        grp = {"group_id": "g_b", "member_object_ids": ["b"], "camera": cam}
        obj = {"object_id": "b", "entity_id": "e1", "generator": "beaker_liquid", "params": params}
        for modality in ("vector_2d", "2.5d"):
            for size in (20.0, 31.5, 80.0):
                bl = _beaker_2d_layout(params, 0.0, 0.0, size, size, modality == "2.5d")
                svg = render_svg_vector2d(grp, {"b": obj}, colors, 0.0, 0.0, size, size, modality=modality)
                liq_paths = [e for e in svg.iter() if e.attrib.get("data-beaker-liquid") == "1"]
                if params["liquid_fill"] == 0.0:
                    assert not liq_paths, f"fill=0 must not draw a liquid path ({modality}/{size})"
                else:
                    assert len(liq_paths) == 1, f"missing liquid path ({modality}/{size})"
                    nums = [float(x) for x in _re.findall(r"-?\d+\.\d+", liq_paths[0].attrib["d"])]
                    pts = list(zip(nums[0::2], nums[1::2]))
                    assert pts
                    for lx, ly in pts:
                        assert bl["bx"] - 0.05 <= lx <= bl["bx"] + bl["bw"] + 0.05
                        assert bl["by"] - 0.05 <= ly <= bl["inner_bottom"] + 0.05, (
                            f"liquid path escapes inner glass ({modality}/{size}): {ly} > {bl['inner_bottom']}"
                        )
                for e in svg.iter():
                    if e.tag.split("}")[-1] in ("circle", "rect", "ellipse"):
                        _assert_boxes_inside_panel([_svg_painted_outer_bbox(e)], 0.0, 0.0, size, size, f"beaker_svg/{modality}/{size}")
            prs = Presentation()
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            render_pptx_vector2d(slide, grp, {"b": obj}, colors, 0.0, 0.0, 20.0, 20.0, modality=modality)
            for sh in slide.shapes:
                assert sh.width > 0 and sh.height > 0, f"non-positive shape size in beaker PPTX: {sh.name} {sh.width}x{sh.height}"
                _assert_boxes_inside_panel([_pptx_outer_bbox(sh)], 0.0, 0.0, 20.0, 20.0, f"beaker_pptx/{modality}")

    # 2. 3D beaker: thin wall / tiny radius / empty / low fill stay watertight and inside the envelope.
    from sci_fig.backends.geometry_python import _build_node_parts

    beaker3d = [
        {"radius": 0.101, "wall_thickness": 0.0985, "height": 1.0},
        {"radius": 0.01, "wall_thickness": 0.005, "height": 0.2},
        {"radius": 0.5, "height": 1.0, "wall_thickness": 0.05, "liquid_fill": 0.0},
        {"radius": 0.5, "height": 1.0, "wall_thickness": 0.05, "liquid_fill": 0.05},
        {"radius": 0.7, "height": 1.6, "wall_thickness": 0.06, "liquid_fill": 1.0},
    ]
    for params in beaker3d:
        assert generator_param_errors("beaker_liquid", params) == []
        node = {"object_id": "b", "entity_id": "e1", "generator": "beaker_liquid", "params": params}
        parts = _build_node_parts(node, colors, {}, {}, base_dir=ROOT)
        r_out = float(params.get("radius", 0.72))
        h = float(params.get("height", 1.65))
        wall = float(params.get("wall_thickness", 0.06))
        r_in = r_out - wall
        rim = min(0.055, r_out * 0.18)
        by_name = {nm.split("__", 1)[-1]: mesh for nm, mesh, _ in parts}
        assert "beaker_glass" in by_name and "stir_bar" in by_name
        if params.get("liquid_fill", 0.62) == 0.0:
            assert "precursor_liquid" not in by_name, "empty beaker must not build liquid mesh"
        r_lim = r_out + rim + 0.02 * max(r_out, 0.1)
        for name, mesh in by_name.items():
            if name != "precursor_clusters":
                assert mesh.is_watertight, f"3D part {name} not watertight for {params}"
            bmin, bmax = mesh.bounds
            assert abs(bmin[0]) <= r_lim and abs(bmax[0]) <= r_lim and abs(bmin[1]) <= r_lim and abs(bmax[1]) <= r_lim, (
                f"3D part {name} escapes beaker radius envelope {r_lim:.4f} for {params}: {mesh.bounds}"
            )
            assert bmin[2] >= -1e-4 and bmax[2] <= h + 0.05 * max(h, 1.0) + 1e-3, (
                f"3D part {name} escapes beaker height {h} for {params}: z=[{bmin[2]:.4f},{bmax[2]:.4f}]"
            )
            if name in ("precursor_liquid", "precursor_clusters"):
                assert max(abs(bmin[0]), abs(bmax[0]), abs(bmin[1]), abs(bmax[1])) <= r_in + 1e-3, (
                    f"{name} escapes inner beaker radius {r_in} for {params}"
                )
                assert bmax[2] <= h + 1e-3

    # 3. Coupled core_shell_cutaway: zero shell/coating respected, drawn radii follow effective params in SVG & PPTX.
    for params, expected_parts in (
        ({"core_radius": 0.52, "shell_thickness": 0.0, "outer_coating": 0.0, "cut_octant": False}, {"core"}),
        ({"core_radius": 0.52, "shell_thickness": 0.0, "outer_coating": 0.12, "cut_octant": False}, {"core", "coating"}),
        ({"core_radius": 0.52, "shell_thickness": 0.24, "outer_coating": 0.12, "cut_octant": True}, {"core", "shell", "coating"}),
    ):
        assert generator_param_errors("core_shell_cutaway", params) == []
        grp = {"group_id": "g_cs", "member_object_ids": ["sub", "cs", "elec"], "camera": cam}
        objmap = {
            "sub": {"object_id": "sub", "entity_id": "e1", "generator": "substrate_slab", "params": {"size": [2.0, 1.0, 0.3]}},
            "elec": {"object_id": "elec", "entity_id": "e1", "generator": "electrolyte_slab", "params": {"size": [2.0, 1.0, 0.6]}},
            "cs": {"object_id": "cs", "entity_id": "e1", "generator": "core_shell_cutaway", "params": params},
        }
        radii = _core_shell_2d_radii(params, 80.0 * 0.20)
        exp_rmap = {"core": radii["core_r"], "shell": radii["shell_r"], "coating": radii["coating_r"]}
        for modality in ("vector_2d", "2.5d"):
            svg = render_svg_vector2d(grp, objmap, colors, 0.0, 0.0, 80.0, 80.0, modality=modality)
            cs_g = next(e for e in svg.iter() if e.attrib.get("id") == "member_cs")
            circles = [e for e in cs_g.iter() if e.attrib.get("data-core-shell") is not None]
            got_kinds = {e.attrib["data-core-shell"] for e in circles}
            assert got_kinds == expected_parts, f"coupled SVG core_shell parts {got_kinds} != {expected_parts} for {params}"
            for e in circles:
                kind = e.attrib["data-core-shell"]
                assert abs(float(e.attrib["r"]) - exp_rmap[kind]) <= 0.05, (kind, e.attrib["r"], exp_rmap[kind])
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        render_pptx_vector2d(slide, grp, objmap, colors, 0.0, 0.0, 80.0, 80.0, modality="2.5d")
        names = {sh.name for sh in slide.shapes if sh.name.startswith("member_cs_")}
        assert names == {f"member_cs_{k}" for k in expected_parts}, f"coupled PPTX core_shell parts {names} != {expected_parts}"
    print("PASS test_beaker_and_core_shell_consistency")


def test_porous_budget_and_micro_particle_boundaries() -> None:
    """Over-carved porous generators fail fast; tiny-but-valid particle rods stay precise and disjoint."""
    from sci_fig.backends.geometry_python import _build_node_parts

    # 1. Pore coverage budget: accepted params must keep a meshable solid; overload is rejected.
    over_p = {"radius": 0.85, "pore_radius": 0.6, "pore_count": 28}
    errs_p = generator_param_errors("porous_sphere", over_p)
    assert errs_p and "pore coverage too high" in errs_p[0], errs_p
    over_h = {"radius": 0.88, "macro_radius": 0.8, "meso_radius": 0.085, "macro_pores": 16, "meso_pores": 38, "res": 80}
    errs_h = generator_param_errors("hierarchical_porous", over_h)
    assert errs_h and "pore coverage too high" in errs_h[0], errs_h

    colors = {"porous_matrix": "#2A6F7F"}
    cam = {"eye": [3, -3, 2], "target": [0, 0, 0], "up": [0, 0, 1], "fov_deg": 35, "resolution": [512, 512]}
    valid_porous = [
        ("porous_sphere", {"radius": 0.85, "pore_radius": 0.19, "pore_count": 28}),
        ("porous_sphere", {"radius": 1.0, "pore_radius": 0.1, "pore_count": 200}),
        ("hierarchical_porous", {}),
        ("hierarchical_porous", {"radius": 0.88, "macro_radius": 0.25, "meso_radius": 0.09, "macro_pores": 4, "meso_pores": 6}),
    ]
    for gen, params in valid_porous:
        assert generator_param_errors(gen, params) == [], (gen, params, generator_param_errors(gen, params))
        node = {"object_id": "x", "entity_id": "e1", "generator": gen, "params": params}
        parts = _build_node_parts(node, colors, {}, {}, base_dir=ROOT)
        assert len(parts) == 1
        mesh = parts[0][1]
        assert len(mesh.vertices) > 0 and len(mesh.faces) > 0, f"{gen} built empty mesh for {params}"
        assert float(mesh.extents.max()) > 0.05, f"{gen} collapsed mesh for {params}"
        grp = {"group_id": "g_p", "member_object_ids": ["x"], "camera": cam}
        obj = {"object_id": "x", "entity_id": "e1", "generator": gen, "params": params}
        svg = render_svg_vector2d(grp, {"x": obj}, colors, 0.0, 0.0, 80.0, 80.0, modality="vector_2d")
        circles = [e for e in svg.iter() if e.tag.endswith("circle")]
        assert circles, f"{gen} 2D SVG missing circles"

    # 2. Near-equal beaker wall is rejected (meshable inner radius); generator validation throws fail-fast.
    for bad in (
        {"radius": 0.10001, "wall_thickness": 0.1, "height": 0.3},
        {"radius": 0.1, "wall_thickness": 0.0985, "height": 0.3},
    ):
        errs = generator_param_errors("beaker_liquid", bad)
        assert errs and "inner radius" in errs[0], (bad, errs)
        node = {"object_id": "b", "entity_id": "e1", "generator": "beaker_liquid", "params": bad}
        grp = {"group_id": "g_bad", "member_object_ids": ["b"], "camera": cam}
        try:
            render_svg_vector2d(grp, {"b": node}, colors, 0.0, 0.0, 40.0, 40.0, modality="vector_2d")
            raise AssertionError(f"beaker near-equal wall accepted by renderer: {bad}")
        except ValueError as e:
            assert "GENERATOR_PARAM_INVALID beaker_liquid" in str(e)

    # 3. particle_array micro rods: unrenderably thin height rejected; valid tiny rod renders with
    #    distinct, non-overlapping rows and positive shape sizes in SVG & PPTX.
    bad_rod = {"shape": "nanorod", "grid": [1, 2], "spacing": 0.0002, "radius": 0.0001, "height": 1e-9, "jitter": 0.0, "base_slab": True, "base_thickness": 0.14}
    errs_r = generator_param_errors("particle_array", bad_rod)
    assert errs_r and "rod height" in errs_r[0], errs_r
    tiny_radius = {"shape": "nanorod", "grid": [1, 2], "spacing": 2e-8, "radius": 1e-8, "height": 0.02, "jitter": 0.0, "base_slab": False}
    errs_tr = generator_param_errors("particle_array", tiny_radius)
    assert errs_tr and "radius must be >= 0.0001" in errs_tr[0], errs_tr
    tiny = {"shape": "nanorod", "grid": [1, 2], "spacing": 0.025, "radius": 0.0001, "height": 0.02, "jitter": 0.0, "base_slab": True, "base_thickness": 0.14}
    assert generator_param_errors("particle_array", tiny) == [], generator_param_errors("particle_array", tiny)
    pa_colors = {"catalyst_particle": "#D97706", "substrate": "#475569"}
    pa_grp = {"group_id": "g_tiny", "member_object_ids": ["obj"], "camera": cam}
    pa_obj = {"object_id": "obj", "entity_id": "e1", "generator": "particle_array", "params": tiny}
    for modality in ("vector_2d", "2.5d"):
        for size in (31.5, 80.0):
            svg = render_svg_vector2d(pa_grp, {"obj": pa_obj}, pa_colors, 0.0, 0.0, size, size, modality=modality)
            rects = [_svg_painted_outer_bbox(e) for e in svg.iter() if e.attrib.get("data-particle") == "1" and e.tag.endswith("rect")]
            assert len(rects) == 2, f"micro rod count {len(rects)}"
            caps = [_svg_painted_outer_bbox(e) for e in svg.iter() if e.attrib.get("data-particle-cap") == "1"]
            assert len(caps) == (2 if modality == "2.5d" else 0)
            assert all(r[2] > 1e-5 and r[3] > 1e-4 for r in rects), f"micro rod collapsed: {rects}"
            assert abs(rects[0][1] - rects[1][1]) > 1e-4, f"micro rod rows collapsed onto same coordinate: {rects}"
            # Painted outer extents: upper union (rod + cap) must not overlap the other rod.
            for i in range(2):
                u_top = rects[i][1]
                if caps:
                    cap = min(caps, key=lambda cb: abs((cb[0] + cb[2] * 0.5) - (rects[i][0] + rects[i][2] * 0.5)))
                    u_top = min(u_top, cap[1])
                for j in range(2):
                    if i == j:
                        continue
                    if rects[i][0] < rects[j][0] + rects[j][2] and rects[j][0] < rects[i][0] + rects[i][2]:
                        # same column x-overlap only allowed for the same rod; rows differ in y
                        overlap = min(rects[i][1] + rects[i][3], rects[j][1] + rects[j][3]) - max(u_top, rects[j][1])
                        assert overlap <= 3e-5, f"micro rod rows overlap {overlap}"
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        render_pptx_vector2d(slide, pa_grp, {"obj": pa_obj}, pa_colors, 0.0, 0.0, 31.5, 31.5, modality=modality)
        tiny_shapes = [sh for sh in slide.shapes if sh.name.startswith("particle_obj_") or sh.name.startswith("particle_cap_obj_")]
        assert tiny_shapes and all(sh.width > 0 and sh.height > 0 for sh in tiny_shapes)
        rod_tops = sorted(sh.top for sh in slide.shapes if sh.name.startswith("particle_obj_"))
        assert len(rod_tops) == 2 and abs(rod_tops[0] - rod_tops[1]) > 100, f"micro rod PPTX rows collapsed: {rod_tops}"
    print("PASS test_porous_budget_and_micro_particle_boundaries")


def test_round8_export_edge_boundaries() -> None:
    """Round-8 blockers: cube/cap layout parity, spacing-boundary rounding, outer tail anchor,
    crystal transform scaling, low-fill beaker watertightness, coupled direct-entry validation."""
    cam = {"eye": [3, -3, 2], "target": [0, 0, 0], "up": [0, 0, 1], "fov_deg": 35, "resolution": [512, 512]}

    # 1. particle_array: cube side uses 1.8*radius (matches 3D), cap uses layout cap_px,
    #    spacing-boundary circles stay disjoint with 4-dp precision, huge spacing/radius rejected.
    pa_colors = {"catalyst_particle": "#D97706", "substrate": "#475569"}
    grp_pa = {"group_id": "g_pa8", "member_object_ids": ["obj"], "camera": cam}
    cube_params = {"shape": "cube", "grid": [2, 2], "spacing": 0.5, "radius": 0.11, "jitter": 0.0, "base_slab": False}
    assert generator_param_errors("particle_array", cube_params) == []
    lay_cube = _particle_array_2d_layout(cube_params, 0.0, 0.0, 80.0, 80.0, False)
    svg_cube = render_svg_vector2d(grp_pa, {"obj": {"object_id": "obj", "entity_id": "e1", "generator": "particle_array", "params": cube_params}}, pa_colors, 0.0, 0.0, 80.0, 80.0, modality="vector_2d")
    cube_boxes = [_svg_painted_outer_bbox(e) for e in svg_cube.iter() if e.attrib.get("data-particle") == "1"]
    assert len(cube_boxes) == 4
    for b in cube_boxes:
        assert abs(b[2] - 1.8 * lay_cube["pr"]) <= 0.02 and abs(b[3] - 1.8 * lay_cube["pr"]) <= 0.02, (
            f"cube side painted {b[2]:.3f}x{b[3]:.3f} != 1.8*pr {1.8 * lay_cube['pr']:.3f}"
        )
    prs_cube = Presentation(); slide_cube = prs_cube.slides.add_slide(prs_cube.slide_layouts[6])
    render_pptx_vector2d(slide_cube, grp_pa, {"obj": {"object_id": "obj", "entity_id": "e1", "generator": "particle_array", "params": cube_params}}, pa_colors, 0.0, 0.0, 80.0, 80.0, modality="vector_2d")
    for sh in slide_cube.shapes:
        if sh.name.startswith("particle_obj_"):
            assert abs(_pptx_outer_bbox(sh)[2] - 1.8 * lay_cube["pr"]) <= 0.02

    edge_params = {"shape": "sphere", "grid": [3, 1], "spacing": 0.1, "radius": 0.05, "jitter": 0.0, "base_slab": False}
    assert generator_param_errors("particle_array", edge_params) == []
    for size in (31.5, 80.0):
        svg_e = render_svg_vector2d(grp_pa, {"obj": {"object_id": "obj", "entity_id": "e1", "generator": "particle_array", "params": edge_params}}, pa_colors, 0.0, 0.0, size, size, modality="vector_2d")
        circles_e = [
            (float(e.attrib["cx"]), float(e.attrib["cy"]), _svg_painted_outer_radius(e))
            for e in svg_e.iter() if e.attrib.get("data-particle") == "1" and e.tag.endswith("circle")
        ]
        assert len(circles_e) == 3
        _assert_no_circle_overlap(circles_e, f"edge_spacing/{size}", tol=0.001)
    big_params = {"shape": "sphere", "grid": [20, 20], "spacing": 5.0, "radius": 0.0001, "jitter": 0.0, "base_slab": False}
    errs_big = generator_param_errors("particle_array", big_params)
    assert errs_big and "spacing must be <= 500 * radius" in errs_big[0], errs_big

    # Short rod (radius=0.6, height=0.02): cap bottom must not protrude below the rod base in 2.5D.
    short_params = {"shape": "nanorod", "grid": [1, 1], "spacing": 1.2, "radius": 0.6, "height": 0.02, "jitter": 0.0, "base_slab": False}
    assert generator_param_errors("particle_array", short_params) == [], generator_param_errors("particle_array", short_params)
    lay_short = _particle_array_2d_layout(short_params, 0.0, 0.0, 31.5, 31.5, True)
    it_short = lay_short["items"][0]
    assert it_short["row_base_y"] - lay_short["rod_h"] + lay_short["cap_px"] <= it_short["row_base_y"] + 1e-9, (
        "2.5D short-rod cap protrudes below the rod base in shared layout"
    )
    svg_short = render_svg_vector2d(grp_pa, {"obj": {"object_id": "obj", "entity_id": "e1", "generator": "particle_array", "params": short_params}}, pa_colors, 0.0, 0.0, 31.5, 31.5, modality="2.5d")
    short_rect = [_svg_painted_outer_bbox(e) for e in svg_short.iter() if e.attrib.get("data-particle") == "1"][0]
    short_cap = [_svg_painted_outer_bbox(e) for e in svg_short.iter() if e.attrib.get("data-particle-cap") == "1"][0]
    assert short_cap[1] + short_cap[3] <= short_rect[1] + short_rect[3] + 0.02, (
        f"short rod cap bottom {short_cap[1] + short_cap[3]:.3f} below rod base {short_rect[1] + short_rect[3]:.3f}"
    )

    # 2. Membrane outer tail anchor and tiny tail_radius rejection.
    ir0 = _load_ir("mrna_lnp_delivery")
    node0, oid, grp_m, colors_m = _membrane_setup(ir0)
    width_m = float(node0["params"]["width"]); tr_m = float(node0["params"]["tail_radius"])
    outer_lx = 0.5 * width_m + 1.55 * tr_m
    uv_out = project_anchor_vector2d(
        {"anchor_id": "anc_outer_tail", "group_id": grp_m["group_id"], "object_id": oid, "local_3d": [outer_lx, 0.0, 0.1]},
        grp_m, {oid: node0}, modality="2.5d",
    )
    svg_m = render_svg_vector2d(grp_m, {oid: node0}, colors_m, 0.0, 0.0, 31.5, 31.5, modality="2.5d")
    ox, oy = uv_out[0] * 31.5, uv_out[1] * 31.5
    tails_m = [e for e in svg_m.iter() if e.attrib.get("data-membrane-tail") == "1"]
    assert any(
        abs(float(e.attrib["x1"]) - ox) <= 0.02
        and min(float(e.attrib["y1"]), float(e.attrib["y2"])) - float(e.attrib["stroke-width"]) * 0.5 <= oy
        <= max(float(e.attrib["y1"]), float(e.attrib["y2"])) + float(e.attrib["stroke-width"]) * 0.5
        for e in tails_m
    ), f"outer membrane tail anchor ({ox:.3f},{oy:.3f}) missed drawn tail"
    errs_tiny_tail = generator_param_errors("membrane_bilayer", {**node0["params"], "tail_radius": 0.000001})
    assert errs_tiny_tail and "tail_radius must be >=" in errs_tiny_tail[0], errs_tiny_tail

    # 3. Crystal with transform.scale=[0.1,0.1,0.1] keeps atom radii proportional and inside panel.
    qd_ir = _load_ir("perovskite_qd_solar_cell")
    cif_node = next(n for n in qd_ir["geometry_nodes"] if n["generator"] == "crystal_cif")
    cif_oid = cif_node["object_id"]
    cif_grp = next(g for g in qd_ir["scene_groups"] if cif_oid in g["member_object_ids"])
    cif_colors = qd_ir["visual_direction"]["color_semantics"]
    ent_map = {e["id"]: e for e in qd_ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in qd_ir["evidence"]}

    def _atom_radii_for_scale(scale_vec):
        obj = {"object_id": cif_oid, "entity_id": cif_node["entity_id"], "generator": "crystal_cif", "params": dict(cif_node["params"])}
        if scale_vec is not None:
            obj["transform"] = {"scale": scale_vec}
        svg = render_svg_vector2d(cif_grp, {cif_oid: obj}, cif_colors, 0.0, 0.0, 31.5, 31.5, modality="2.5d", evidence_map=ev_map, entity_map=ent_map, base_dir=EXAMPLES)
        rs = []
        for e in svg.iter():
            if "data-atom-sym" in e.attrib:
                rs.append((float(e.attrib["r"]), _svg_painted_outer_bbox(e)))
        return rs

    base_atoms = _atom_radii_for_scale(None)
    scaled_atoms = _atom_radii_for_scale([0.1, 0.1, 0.1])
    base_max_r = max(r for r, _b in base_atoms)
    scaled_max_r = max(r for r, _b in scaled_atoms)
    assert scaled_max_r <= base_max_r * 1.15 + 0.05, (
        f"scaled crystal atoms blew up: {scaled_max_r:.3f} vs baseline {base_max_r:.3f}"
    )
    for _r, b in scaled_atoms:
        _assert_boxes_inside_panel([b], 0.0, 0.0, 31.5, 31.5, "crystal_scaled_2.5d", tol=0.3)

    # 4. Beaker 3D low-fill liquid is watertight and distinct from full fill at minimum height.
    from sci_fig.backends.geometry_python import _build_node_parts

    beaker_colors = {"precursor_liquid": "#4C9BE8"}
    low_def = {"radius": 0.5, "height": 1.0, "wall_thickness": 0.05, "liquid_fill": 0.001}
    min_low = {"radius": 0.5, "height": 0.21, "wall_thickness": 0.06, "liquid_fill": 0.001}
    min_full = {"radius": 0.5, "height": 0.21, "wall_thickness": 0.06, "liquid_fill": 1.0}
    liquid_bounds = {}
    for label, params in (("low_def", low_def), ("min_low", min_low), ("min_full", min_full)):
        assert generator_param_errors("beaker_liquid", params) == [], params
        parts = _build_node_parts({"object_id": "b", "entity_id": "e1", "generator": "beaker_liquid", "params": params}, beaker_colors, {}, {}, base_dir=ROOT)
        by_name = {nm.split("__", 1)[-1]: mesh for nm, mesh, _ in parts}
        assert "precursor_liquid" in by_name, f"{label}: liquid mesh missing"
        liq = by_name["precursor_liquid"]
        assert liq.is_watertight, f"{label}: liquid mesh not watertight"
        assert float(liq.volume) > 0.0, f"{label}: liquid volume {liq.volume}"
        for name, mesh in by_name.items():
            if name != "precursor_clusters":
                assert mesh.is_watertight, f"{label}: {name} not watertight"
        liquid_bounds[label] = tuple(round(float(v), 5) for v in list(liq.bounds[0]) + list(liq.bounds[1]))
    assert liquid_bounds["min_low"] != liquid_bounds["min_full"], f"min-height beaker low/full liquid identical: {liquid_bounds}"

    # 5. Coupled interface direct render/anchor entries enforce the shared generator validation.
    coupled_colors = {"core_material": "#C95B3C", "carbon_shell": "#3D5A80", "substrate": "#5C677D", "electrolyte": "#A8D5E5", "sei_layer": "#67B99A", "li_ion": "#E6A817"}
    base_members = {
        "sub": {"object_id": "sub", "entity_id": "e1", "generator": "substrate_slab", "params": {"size": [2.0, 1.0, 0.3]}},
        "elec": {"object_id": "elec", "entity_id": "e1", "generator": "electrolyte_slab", "params": {"size": [2.0, 1.0, 0.6]}},
        "sei": {"object_id": "sei", "entity_id": "e1", "generator": "sei_ring", "params": {"r_min": 0.28, "r_max": 0.52, "height": 0.06}},
        "ion": {"object_id": "ion", "entity_id": "e1", "generator": "ion_cluster", "params": {"radius": 0.082, "coords": [[0.0, 0.0, 0.0]]}},
        "cs": {"object_id": "cs", "entity_id": "e1", "generator": "core_shell_cutaway", "params": {"core_radius": 0.52, "shell_thickness": 0.24, "outer_coating": 0.12}},
    }
    coupled_grp = {"group_id": "g_coupled8", "member_object_ids": list(base_members.keys()), "camera": cam}
    for bad_oid, bad_params in (
        ("sub", {"size": [0.0, 1.0, 0.3]}),
        ("sei", {"r_min": 0.5, "r_max": 0.3, "height": 0.06}),
        ("ion", {"coords": []}),
        ("cs", {"core_radius": 0.0}),
    ):
        bad_map = copy.deepcopy(base_members)
        bad_map[bad_oid]["params"] = bad_params
        prs_bad = Presentation()
        slide_bad = prs_bad.slides.add_slide(prs_bad.slide_layouts[6])
        for fn in (
            lambda bm=bad_map: render_svg_vector2d(coupled_grp, bm, coupled_colors, 0.0, 0.0, 80.0, 80.0, modality="vector_2d"),
            lambda bm=bad_map, sb=slide_bad: render_pptx_vector2d(sb, coupled_grp, bm, coupled_colors, 0.0, 0.0, 80.0, 80.0, modality="vector_2d"),
            lambda bm=bad_map, bo=bad_oid: project_anchor_vector2d(
                {"anchor_id": "anc_x", "group_id": coupled_grp["group_id"], "object_id": bo, "local_3d": [0.0, 0.0, 0.0]},
                coupled_grp, bm, modality="vector_2d",
            ),
        ):
            try:
                fn()
                raise AssertionError(f"coupled direct entry accepted invalid member {bad_oid} {bad_params}")
            except ValueError as ex:
                assert "GENERATOR_PARAM_INVALID" in str(ex), str(ex)
    print("PASS test_round8_export_edge_boundaries")


if __name__ == "__main__":
    test_membrane_bilayer_2d_overlap_boundary_matrix()
    test_generator_parameter_boundary_matrix()
    test_beaker_and_core_shell_consistency()
    test_porous_budget_and_micro_particle_boundaries()
    test_round8_export_edge_boundaries()
    test_example_25d_oblique_slab_alignment()
    test_annotation_text_color_and_example_contrast()
    test_gitattributes_pins_cif_bytes()
    test_formal_env_lock_and_regression_entry()
    print("ALL PHASE 6 QUALITY, BOUNDARY, CONTRAST, DATA-INTEGRITY & ENV TESTS PASSED!")
