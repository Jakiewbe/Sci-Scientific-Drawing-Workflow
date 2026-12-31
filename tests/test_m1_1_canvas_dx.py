"""M1.1 Track 2 (canvas-dx) regression tests.

Covers all 4 high-frequency canvas / overlay / init DX fixes:
1. Biology/signaling inhibition T-bar (`head_style: tbar`, `start_head_style: tbar`,
   `none`, backwards-compatible `bidirectional: true`) in SVG 1.1 (zero `<marker>`),
   native editable PPTX (zero `<a:blip>` on arrow/T-bar shapes, native `__scidrawing_tbar_*:<id>`),
   strict publication audit (`audit --strict`), and `sync_from_pptx` round-trip.
2. Actionable overlay validation errors including `overlay id=<oid> (type=<kind>)`,
   offending/missing key, and valid/required keys, plus crisp `plot_svg` + `fit` hint.
3. `elbow_callout` default `side` orientation honoring explicit `elbow -> end` arm
   direction (preventing left-edge clipping when `end.x > elbow.x` and `end.x < target.x`).
4. `init_from_folder` non-empty `title` fallback (e.g. `Path(".")`), non-colliding
   overlay IDs (e.g. `panel_a.svg`), and automatic valid `*.anchors.json` sidecar binding.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
import yaml
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Mm

from sci_fig.anchors import build_anchors_payload, sha256_file, write_anchors_sidecar
from sci_fig.asset_specs import asset_to_ir
from sci_fig.cli import main as cli_main
from sci_fig.compositor.auto_layout import _callout_geometry, _inspect_violations
from sci_fig.compositor.canvas_layout import _parts, canvas_marks, resolve_callout_side
from sci_fig.compositor.layout_guard import boxes_overlap, outside_canvas
from sci_fig.compositor.open_canvas import box_outside_canvas_exact, mark_bounds, pptx_mark, tbar_cap_bounds
from sci_fig.deliver import deliver_figure
from sci_fig.draw2d import Canvas, shade_hex
from sci_fig.flow_specs import build_flow, flow_to_ir, load_flow_spec
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.pptx_bridge import init_from_folder, sync_from_pptx
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.external_review import review_external_figure
from tests.test_illustrator_svg11_compat import assert_illustrator_svg11_clean


_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _make_clean_svg_baseplate(path: Path, *, with_anchors: bool = False) -> tuple[Path, Path | None]:
    c = Canvas(width_mm=160.0, height_mm=80.0)
    c.rect(4.0, 4.0, 152.0, 72.0, rx=3.0, fill="#FFFFFF", stroke="#334155", stroke_width=0.4)
    c.rect(16.0, 26.0, 32.0, 24.0, rx=3.0, fill="#FFFFFF", stroke="#0072B2", stroke_width=0.6)
    c.rect(112.0, 26.0, 32.0, 24.0, rx=3.0, fill="#FFFFFF", stroke="#D55E00", stroke_width=0.6)
    c.mark_anchor("source_node", 32.0, 38.0)
    c.mark_anchor("target_node", 128.0, 38.0)
    anc_path = path.with_suffix(".anchors.json") if with_anchors else None
    c.save(path, anchors_path=anc_path, validate_svg=True)
    return path, anc_path


def _make_highres_png(path: Path, size: tuple[int, int] = (1200, 800), color: str = "#1E3A5F") -> Path:
    im = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(im)
    w, h = size
    draw.rectangle((w // 5, h // 5, 4 * w // 5, 4 * h // 5), outline="#E2E8F0", width=max(4, min(w, h) // 40))
    im.save(path, dpi=(300, 300))
    return path


def _parse_simple_line_path(d_attr: str) -> tuple[tuple[float, float], tuple[float, float]]:
    m = re.fullmatch(
        r"\s*M\s+([-0-9.]+)[,\s]+([-0-9.]+)\s+L\s+([-0-9.]+)[,\s]+([-0-9.]+)\s*",
        d_attr or "",
    )
    assert m is not None, f"Expected simple M x1 y1 L x2 y2 path, got {d_attr!r}"
    return (float(m.group(1)), float(m.group(2))), (float(m.group(3)), float(m.group(4)))


# ---------------------------------------------------------------------------
# 1. Biology / Signaling Inhibition T-bar (`head_style` / `start_head_style`)
# ---------------------------------------------------------------------------


def test_tbar_arrow_svg_pptx_strict_audit_and_sync_roundtrip(tmp_path: Path):
    svg_panel, _ = _make_clean_svg_baseplate(tmp_path / "signaling.svg", with_anchors=False)

    flow_yaml = tmp_path / "flow.yaml"
    flow_yaml.write_text(
        "# Signaling pathway with T-bar inhibition arrows\n"
        "layout: free_canvas\n"
        "title: Signaling Inhibition Pathway\n"
        "canvas: [183.0, 95.0]\n"
        "style: flat\n"
        "font_family: Arial\n"
        "steps:\n"
        "  - id: pathway_bg\n"
        "    unit: mm\n"
        "    x: 11.5\n"
        "    y: 10.0\n"
        "    w: 160.0\n"
        "    h: 80.0\n"
        "    z_index: 0\n"
        "    asset:\n"
        "      model: plot_svg\n"
        "      svg_file: signaling.svg\n"
        "      plotting_tool: draw2d\n"
        "overlays:\n"
        "  - id: panel_lbl\n"
        "    type: text\n"
        "    unit: mm\n"
        "    pos: [12.0, 5.5]\n"
        "    text: 'a  Inhibition Pathway'\n"
        "    font_size_pt: 8.5\n"
        "    bold: true\n"
        "    align: left\n"
        "    color: '#0F172A'\n"
        "  - id: inh_straight\n"
        "    type: arrow\n"
        "    unit: mm\n"
        "    from: [48.0, 38.0]\n"
        "    to: [112.0, 38.0]\n"
        "    color: '#BE185D'\n"
        "    width_pt: 1.2\n"
        "    head_style: tbar\n"
        "    head_size: 1.2\n"
        "  - id: inh_curved\n"
        "    type: arrow\n"
        "    unit: mm\n"
        "    from: [48.0, 52.0]\n"
        "    to: [112.0, 58.0]\n"
        "    bend_mm: -10.0\n"
        "    color: '#0E7490'\n"
        "    width_pt: 1.1\n"
        "    dashed: true\n"
        "    head_style: tbar\n"
        "  - id: inh_mutual\n"
        "    type: arrow\n"
        "    unit: mm\n"
        "    from: [48.0, 72.0]\n"
        "    to: [112.0, 72.0]\n"
        "    color: '#334155'\n"
        "    width_pt: 1.0\n"
        "    head_style: tbar\n"
        "    start_head_style: tbar\n"
        "  - id: classic_bidir\n"
        "    type: arrow\n"
        "    unit: mm\n"
        "    from: [48.0, 82.0]\n"
        "    to: [112.0, 82.0]\n"
        "    color: '#1D4ED8'\n"
        "    width_pt: 1.0\n"
        "    bidirectional: true\n",
        encoding="utf-8",
    )

    proj_dir = tmp_path / "figure.project"
    res = build_flow(flow_yaml, proj_dir, quality="final")
    svg_path = Path(res["svg_path"])
    pptx_path = Path(res["pptx_path"])
    assert svg_path.is_file() and pptx_path.is_file()

    # 1a. Illustrator SVG 1.1 cleanliness: zero <marker>, explicit perpendicular T-bar <path>
    svg_text = svg_path.read_text(encoding="utf-8")
    root = assert_illustrator_svg11_clean(svg_text, expect_arrows=4)

    def _find_group(gid: str) -> ET.Element:
        el = root.find(f".//*[@id='{gid}']")
        assert el is not None, f"Missing SVG group id={gid!r}"
        return el

    # Straight horizontal T-bar -> bar must be vertical (dx == 0, dy > 0) and centered at (112, 38)
    g_straight = _find_group("inh_straight")
    tbar_end = g_straight.find("./*[@data-arrowhead='end']")
    assert tbar_end is not None and tbar_end.get("data-head-style") == "tbar"
    assert g_straight.find("./*[@data-arrowhead='start']") is None
    (lx, ly), (rx, ry) = _parse_simple_line_path(tbar_end.get("d", ""))
    assert abs(lx - rx) < 1e-2, f"Expected vertical T-bar for horizontal arrow, got {(lx, ly)} -> {(rx, ry)}"
    assert abs((lx + rx) * 0.5 - 112.0) < 0.05
    assert abs((ly + ry) * 0.5 - 38.0) < 0.05
    assert math.hypot(rx - lx, ry - ly) > 1.5

    # Curved quadratic T-bar -> bar must be orthogonal to end tangent (p2 - p1)
    g_curved = _find_group("inh_curved")
    tbar_curved = g_curved.find("./*[@data-arrowhead='end']")
    assert tbar_curved is not None and tbar_curved.get("data-head-style") == "tbar"
    (clx, cly), (crx, cry) = _parse_simple_line_path(tbar_curved.get("d", ""))
    p1x, p1y = (48.0 + 112.0) * 0.5, (52.0 + 58.0) * 0.5 - 10.0  # (80, 45)
    tx, ty = 112.0 - p1x, 58.0 - p1y  # (32, 13)
    bx, by = crx - clx, cry - cly
    dot = abs(tx * bx + ty * by) / (math.hypot(tx, ty) * math.hypot(bx, by))
    assert dot < 0.02, f"Curved T-bar not orthogonal to Bezier tangent (|cos|={dot:.4f})"

    # Double T-bar -> both start and end have data-head-style="tbar"
    g_mutual = _find_group("inh_mutual")
    assert g_mutual.find("./*[@data-arrowhead='start']").get("data-head-style") == "tbar"
    assert g_mutual.find("./*[@data-arrowhead='end']").get("data-head-style") == "tbar"

    # Backwards-compatible bidirectional: true -> two solid <polygon> arrowheads
    g_bidir = _find_group("classic_bidir")
    assert g_bidir.find("./{*}polygon[@data-arrowhead='start']") is not None
    assert g_bidir.find("./{*}polygon[@data-arrowhead='end']") is not None

    # 1b. Native editable PPTX: shaft without triangle head + native __scidrawing_tbar_{start|end}:<id> lines
    prs = Presentation(str(pptx_path))
    slide = prs.slides[0]
    shapes_by_name = {sh.name: sh for sh in slide.shapes if sh.name}
    for expected_shape in (
        "inh_straight",
        "__scidrawing_tbar_end:inh_straight",
        "inh_curved",
        "__scidrawing_tbar_end:inh_curved",
        "inh_mutual",
        "__scidrawing_tbar_start:inh_mutual",
        "__scidrawing_tbar_end:inh_mutual",
        "classic_bidir",
    ):
        assert expected_shape in shapes_by_name, f"Missing PPTX shape {expected_shape!r}"
        sh = shapes_by_name[expected_shape]
        assert sh._element.find(f".//{_A_NS}blip") is None, f"Arrow/T-bar shape {expected_shape!r} must not be rasterized"

    # Shaft for T-bar must NOT draw a triangle arrowhead at the T-bar end
    for name in ("inh_straight", "inh_curved", "inh_mutual"):
        ln = shapes_by_name[name]._element.find(f".//{_A_NS}ln")
        assert ln is not None
        tail = ln.find(f"{_A_NS}tailEnd")
        assert tail is None or tail.get("type") == "none"
        head = ln.find(f"{_A_NS}headEnd")
        assert head is None or head.get("type") == "none"

    # T-bar caps are native LINE connector shapes with zero triangle heads
    for cap_name in (
        "__scidrawing_tbar_end:inh_straight",
        "__scidrawing_tbar_end:inh_curved",
        "__scidrawing_tbar_start:inh_mutual",
        "__scidrawing_tbar_end:inh_mutual",
    ):
        cap_sh = shapes_by_name[cap_name]
        assert cap_sh.shape_type == MSO_SHAPE_TYPE.LINE
        cap_ln = cap_sh._element.find(f".//{_A_NS}ln")
        assert cap_ln.find(f"{_A_NS}tailEnd") is None
        assert cap_ln.find(f"{_A_NS}headEnd") is None

    # Direct pptx_mark test on a blank slide confirms literally zero <a:blip> anywhere on slide
    blank_prs = Presentation()
    blank_prs.slide_width = Mm(183)
    blank_prs.slide_height = Mm(95)
    blank_slide = blank_prs.slides.add_slide(blank_prs.slide_layouts[6])
    pptx_mark(
        {
            "id": "pure_tbar",
            "type": "arrow",
            "x_mm": 20.0,
            "y_mm": 40.0,
            "x2_mm": 80.0,
            "y2_mm": 40.0,
            "color": "#BE185D",
            "width_pt": 1.2,
            "head_style": "tbar",
            "start_head_style": "tbar",
        },
        blank_slide,
        "Arial",
        [],
    )
    assert blank_slide._element.find(f".//{_A_NS}blip") is None
    blank_names = {sh.name for sh in blank_slide.shapes}
    assert {"pure_tbar", "__scidrawing_tbar_start:pure_tbar", "__scidrawing_tbar_end:pure_tbar"} <= blank_names

    # 1c. Strict publication audit passes cleanly (`audit --strict` -> exit 0, overall_status == PASS)
    audit = audit_figure_project(proj_dir, journal_preset="nature_double", check_svg_geometry=True)
    assert audit["overall_status"] == "PASS", f"Strict audit failed: {audit['issues']}"
    assert cli_main(["audit", str(proj_dir), "--journal", "nature_double", "--strict"]) == 0

    # 1d. sync_from_pptx round-trip: unedited -> zero drift & zero warnings; edited shaft -> updates coords & preserves head_style
    noop = sync_from_pptx(pptx_path, flow_yaml, backup=False)
    assert noop["changes"] == [], f"Expected zero drift on unedited T-bar PPTX, got {noop['changes']}"
    assert noop["updated_overlays"] == []
    assert noop["warnings"] == [], f"Expected zero warnings on unedited T-bar PPTX, got {noop['warnings']}"

    # Moving ONLY a T-bar cap helper shape without moving its parent arrow shaft MUST emit an explicit warning
    cap_only_prs = Presentation(str(pptx_path))
    for sh in cap_only_prs.slides[0].shapes:
        if sh.name == "__scidrawing_tbar_end:inh_straight":
            sh.left += Mm(5.0)
            sh.top += Mm(3.0)
    cap_only_pptx = tmp_path / "cap_only_moved.pptx"
    cap_only_prs.save(str(cap_only_pptx))
    cap_sync = sync_from_pptx(cap_only_pptx, flow_yaml, dry_run=True, backup=False)
    assert any("__scidrawing_tbar_end:inh_straight" in w and "inh_straight" in w for w in cap_sync["warnings"]), cap_sync

    # REAL T-bar arrow 'a' (with label) drawn AFTER explicit user overlay 'a_tbar_end':
    # (a) untouched PPTX -> 0 spurious changes & 0 warnings;
    # (b) editing 'a_tbar_end' syncs cleanly (zero collision with __scidrawing_tbar_end:a);
    # (c) moving __scidrawing_tbar_end:a + editing 'a' label (WITHOUT moving shaft 'a') STILL emits detached-cap warning!
    real_tbar_yaml = tmp_path / "real_tbar_namespace.yaml"
    real_tbar_yaml.write_text(
        "layout: free_canvas\n"
        "title: Real T-bar Namespace Safety\n"
        "canvas: [183.0, 90.0]\n"
        "style: flat\n"
        "steps:\n"
        "  - id: bg\n"
        "    unit: mm\n"
        "    x: 11.5\n"
        "    y: 5.0\n"
        "    w: 160.0\n"
        "    h: 80.0\n"
        "    asset: {model: plot_svg, svg_file: signaling.svg, plotting_tool: draw2d}\n"
        "overlays:\n"
        "  - id: a_tbar_end\n"
        "    type: text\n"
        "    unit: mm\n"
        "    pos: [120.0, 20.0]\n"
        "    text: 'Original Label'\n"
        "    font_size_pt: 8.0\n"
        "  - id: a\n"
        "    type: arrow\n"
        "    unit: mm\n"
        "    from: [48.0, 38.0]\n"
        "    to: [112.0, 38.0]\n"
        "    head_style: tbar\n"
        "    text: 'Inhibits'\n"
        "    font_size_pt: 8.0\n"
        "    color: '#192E43'\n",
        encoding="utf-8",
    )
    real_tbar_proj = tmp_path / "real_tbar.project"
    real_tbar_built = build_flow(real_tbar_yaml, real_tbar_proj, quality="preview")
    rt_noop = sync_from_pptx(Path(real_tbar_built["pptx_path"]), real_tbar_yaml, dry_run=True, backup=False)
    assert rt_noop["changes"] == [] and rt_noop["warnings"] == [], rt_noop

    rt_prs = Presentation(str(real_tbar_built["pptx_path"]))
    for sh in rt_prs.slides[0].shapes:
        if sh.name == "a_tbar_end" and sh.has_text_frame:
            sh.text_frame.clear()
            sh.text_frame.paragraphs[0].add_run().text = "Updated Label"
            sh.left += Mm(4.0)
        elif sh.name == "a_text" and sh.has_text_frame:
            sh.text_frame.clear()
            sh.text_frame.paragraphs[0].add_run().text = "Blocks"
        elif sh.name == "__scidrawing_tbar_end:a":
            sh.left += Mm(5.0)
            sh.top += Mm(2.0)
    rt_edited = tmp_path / "real_tbar_edited.pptx"
    rt_prs.save(str(rt_edited))
    rt_sync = sync_from_pptx(rt_edited, real_tbar_yaml, backup=False)
    assert {"a_tbar_end", "a"} <= set(rt_sync["updated_overlays"]), rt_sync
    assert any("__scidrawing_tbar_end:a" in w and "'a'" in w for w in rt_sync["warnings"]), rt_sync
    rt_reloaded = load_flow_spec(real_tbar_yaml)
    rt_by_id = {ov["id"]: ov for ov in rt_reloaded["overlays"]}
    assert rt_by_id["a_tbar_end"]["text"] == "Updated Label"
    assert rt_by_id["a"]["text"] == "Blocks"

    # Shift straight T-bar shaft by (+4.0, +2.0) mm and curved T-bar shaft by (+3.0, -2.0) mm
    edit_prs = Presentation(str(pptx_path))
    for sh in edit_prs.slides[0].shapes:
        if sh.name == "inh_straight":
            sh.left += Mm(4.0)
            sh.top += Mm(2.0)
        elif sh.name == "inh_curved":
            sh.left += Mm(3.0)
            sh.top -= Mm(2.0)
    edited_pptx = tmp_path / "edited.pptx"
    edit_prs.save(str(edited_pptx))

    synced = sync_from_pptx(edited_pptx, flow_yaml, backup=False)
    assert set(synced["updated_overlays"]) == {"inh_straight", "inh_curved"}
    assert "inh_mutual" in synced["unchanged"]

    reloaded = yaml.safe_load(flow_yaml.read_text(encoding="utf-8"))
    by_id = {ov["id"]: ov for ov in reloaded["overlays"]}
    assert by_id["inh_straight"]["head_style"] == "tbar"
    assert by_id["inh_straight"]["from"] == [52.0, 40.0]
    assert by_id["inh_straight"]["to"] == [116.0, 40.0]
    assert by_id["inh_curved"]["head_style"] == "tbar"
    assert by_id["inh_curved"]["from"] == [51.0, 50.0]
    assert by_id["inh_curved"]["to"] == [115.0, 56.0]
    assert by_id["inh_mutual"]["head_style"] == "tbar"
    assert by_id["inh_mutual"]["start_head_style"] == "tbar"

    # Rebuilt project after sync still passes strict audit
    proj_dir_2 = tmp_path / "figure_rebuilt.project"
    build_flow(flow_yaml, proj_dir_2, quality="final")
    audit2 = audit_figure_project(proj_dir_2, journal_preset="nature_double", check_svg_geometry=True)
    assert audit2["overall_status"] == "PASS", f"Rebuilt audit failed: {audit2['issues']}"
    assert cli_main(["audit", str(proj_dir_2), "--journal", "nature_double", "--strict"]) == 0


def test_head_style_validation_and_headless_arrow(tmp_path: Path):
    svg_panel, _ = _make_clean_svg_baseplate(tmp_path / "base.svg")

    def _ir_with_overlay(ov: dict):
        p = tmp_path / "f.yaml"
        doc = {
            "layout": "free_canvas",
            "title": "Test",
            "canvas": [180, 90],
            "style": "flat",
            "steps": [{"id": "s1", "unit": "mm", "x": 10, "y": 5, "w": 160, "h": 80, "asset": {"model": "plot_svg", "svg_file": "base.svg"}}],
            "overlays": [ov],
        }
        p.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
        return flow_to_ir(load_flow_spec(p), p)

    # Invalid head_style enum value rejected with overlay context
    with pytest.raises(ValueError) as exc_bad_val:
        _ir_with_overlay({"id": "a_bad", "type": "arrow", "unit": "mm", "from": [10, 10], "to": [50, 10], "head_style": "diamond"})
    msg = str(exc_bad_val.value)
    assert "overlay id=a_bad (type=arrow)" in msg
    assert "head_style" in msg and "tbar" in msg

    # head_style on non-arrow rejected with overlay context
    with pytest.raises(ValueError) as exc_non_arrow:
        _ir_with_overlay({"id": "d_bad", "type": "divider", "unit": "mm", "from": [10, 10], "to": [50, 10], "head_style": "tbar"})
    msg2 = str(exc_non_arrow.value)
    assert "overlay id=d_bad (type=divider)" in msg2
    assert "head_style" in msg2

    # head_style: none + start_head_style: tbar is accepted and passes through to IR
    ir = _ir_with_overlay({
        "id": "a_rev_tbar",
        "type": "arrow",
        "unit": "mm",
        "from": [20, 30],
        "to": [80, 30],
        "head_style": "none",
        "start_head_style": "tbar",
    })
    ov_ir = ir["layout"]["overlays"][0]
    assert ov_ir["head_style"] == "none"
    assert ov_ir["start_head_style"] == "tbar"

    # Explicit start_head_style=None in canvas_layout._parts must fall back cleanly (matching open_canvas.py)
    none_bidir_parts = list(
        _parts(
            {
                "id": "a_none_bidir",
                "type": "arrow",
                "x_mm": 10.0,
                "y_mm": 10.0,
                "x2_mm": 40.0,
                "y2_mm": 10.0,
                "head_style": "none",
                "start_head_style": None,
                "bidirectional": True,
            },
            "Arial",
            {},
        )
    )
    assert len(none_bidir_parts) == 1 and none_bidir_parts[0]["type"] == "arrow"

    none_headless_parts = list(
        _parts(
            {
                "id": "a_none_plain",
                "type": "arrow",
                "x_mm": 10.0,
                "y_mm": 10.0,
                "x2_mm": 40.0,
                "y2_mm": 10.0,
                "head_style": "none",
                "start_head_style": None,
                "bidirectional": False,
            },
            "Arial",
            {},
        )
    )
    assert len(none_headless_parts) == 1 and none_headless_parts[0]["type"] == "divider"

    none_head_style_parts = list(
        _parts(
            {
                "id": "a_head_none",
                "type": "arrow",
                "x_mm": 10.0,
                "y_mm": 10.0,
                "x2_mm": 40.0,
                "y2_mm": 10.0,
                "head_style": None,
                "start_head_style": "none",
                "bidirectional": False,
            },
            "Arial",
            {},
        )
    )
    assert len(none_head_style_parts) == 1 and none_head_style_parts[0]["type"] == "arrow"

    # T-bar cap bounding box extends beyond canvas:
    # (1) (15, 3) -> (75, 3) with width_pt=1.2, head_size=5 reaches y = 3 - 5.503 - 0.212 = -2.715 mm
    # (2) (15, 20) -> (179.9, 20) on 180 mm canvas with width_pt=1.2 reaches x = 179.9 + 0.2117 = 180.1117 mm > 180 mm!
    clip_arrow = {
        "id": "clip_tbar",
        "type": "arrow",
        "z_index": 5,
        "x_mm": 15.0,
        "y_mm": 3.0,
        "x2_mm": 75.0,
        "y2_mm": 3.0,
        "width_pt": 1.2,
        "head_style": "tbar",
        "head_size": 5.0,
        "color": "#192E43",
    }
    cap_boxes = tbar_cap_bounds(clip_arrow)
    assert len(cap_boxes) == 1 and cap_boxes[0][1] < -2.4, f"Expected T-bar cap top < -2.4 mm, got {cap_boxes}"
    assert outside_canvas(cap_boxes[0], 180.0, 90.0)

    # Half-stroke overhang counterexample: (15, 20) -> (179.9, 20) with width_pt=1.2 reaches x=180.1117 > 180.0 mm
    edge_arrow = {
        "id": "edge_tbar",
        "type": "arrow",
        "z_index": 5,
        "x_mm": 15.0,
        "y_mm": 20.0,
        "x2_mm": 179.9,
        "y2_mm": 20.0,
        "width_pt": 1.2,
        "head_style": "tbar",
        "head_size": 1.0,
        "color": "#192E43",
    }
    edge_caps = tbar_cap_bounds(edge_arrow)
    assert len(edge_caps) == 1 and edge_caps[0][2] > 180.10, f"Expected half-stroke overhang > 180.10 mm, got {edge_caps}"
    assert outside_canvas(edge_caps[0], 180.0, 90.0)

    # Curved T-bar arrow whose perpendicular cap extends outside top canvas edge
    clip_curved = dict(clip_arrow, id="clip_tbar_curved", y_mm=6.0, y2_mm=6.0, bend_mm=-4.0, head_size=6.0)
    assert any(outside_canvas(cb, 180.0, 90.0) for cb in tbar_cap_bounds(clip_curved))

    # Exact tol=0.0 sub-0.05mm cap overhang: (15, 0.198) -> (75, 0.198), width_pt=0.2, head_size=1.0
    # cap reaches y = 0.198 - 0.208 - 0.03528 = -0.04528 mm (< 0.0, even though > -0.05!)
    sub_tol_arrow = {
        "id": "sub_tol_tbar",
        "type": "arrow",
        "z_index": 5,
        "x_mm": 15.0,
        "y_mm": 0.198,
        "x2_mm": 75.0,
        "y2_mm": 0.198,
        "width_pt": 0.2,
        "head_style": "tbar",
        "head_size": 1.0,
        "color": "#192E43",
    }
    sub_tol_caps = tbar_cap_bounds(sub_tol_arrow)
    assert len(sub_tol_caps) == 1 and -0.05 < sub_tol_caps[0][1] < -0.04, sub_tol_caps
    assert box_outside_canvas_exact(sub_tol_caps[0], 180.0, 90.0)

    # Unlabeled curved T-bar shaft apex outside canvas: (15, 10) -> (120, 10), bend_mm=-30 reaches y = -5.0 mm
    curved_shaft_arrow = {
        "id": "curved_shaft_tbar",
        "type": "arrow",
        "z_index": 5,
        "x_mm": 15.0,
        "y_mm": 10.0,
        "x2_mm": 120.0,
        "y2_mm": 10.0,
        "bend_mm": -30.0,
        "width_pt": 1.2,
        "head_style": "tbar",
        "head_size": 1.0,
        "color": "#192E43",
    }
    shaft_bb = mark_bounds(curved_shaft_arrow, "Arial")
    assert shaft_bb[1] <= -4.99, f"Expected curved shaft apex y <= -5.0 mm, got {shaft_bb}"
    assert outside_canvas(shaft_bb, 180.0, 90.0)

    # Verify validate_ir_v1 / canvas_marks / auto_layout / audit --strict catch top-clip, stroke-overhang, AND sub-0.05mm tol=0.0 overhang
    for ov_spec, oid in (
        (
            {"id": "clip_tbar", "type": "arrow", "unit": "mm", "from": [15, 3], "to": [75, 3], "width_pt": 1.2, "head_style": "tbar", "head_size": 5.0},
            "clip_tbar",
        ),
        (
            {"id": "edge_tbar", "type": "arrow", "unit": "mm", "from": [15, 20], "to": [179.9, 20], "width_pt": 1.2, "head_style": "tbar", "head_size": 1.0},
            "edge_tbar",
        ),
        (
            {"id": "sub_tol_tbar", "type": "arrow", "unit": "mm", "from": [15, 0.198], "to": [75, 0.198], "width_pt": 0.2, "head_style": "tbar", "head_size": 1.0},
            "sub_tol_tbar",
        ),
    ):
        clip_ir = _ir_with_overlay(ov_spec)
        ir_errs = validate_ir_v1(clip_ir, base_dir=tmp_path)
        assert any(oid in e and "outside canvas" in e for e in ir_errs), ir_errs
        with pytest.raises(ValueError, match="outside canvas"):
            list(canvas_marks(clip_ir, tmp_path))
        viol = _inspect_violations(clip_ir, {}, "Arial", 7.0)
        assert any("outside_canvas" in m and oid in m for m in viol["messages"]), viol

    # Verify unlabeled curved T-bar shaft apex (y=-5.0 mm) is caught by auto_layout AND critique
    curved_shaft_ir = _ir_with_overlay({
        "id": "curved_shaft_tbar",
        "type": "arrow",
        "unit": "mm",
        "from": [15, 10],
        "to": [120, 10],
        "bend_mm": -30.0,
        "width_pt": 1.2,
        "head_style": "tbar",
        "head_size": 1.0,
    })
    curved_viol = _inspect_violations(curved_shaft_ir, {}, "Arial", 7.0)
    assert any("outside_canvas" in m and "curved_shaft_tbar" in m for m in curved_viol["messages"]), curved_viol

    # Verify LABELED curved T-bar whose label box AND caps are inside canvas, while shaft reaches y=-5.0 mm,
    # is STILL caught as out-of-canvas in BOTH auto_layout and critique!
    labeled_curved_ir = _ir_with_overlay({
        "id": "labeled_curved_tbar",
        "type": "arrow",
        "unit": "mm",
        "from": [15, 10],
        "to": [120, 10],
        "bend_mm": -30.0,
        "width_pt": 1.2,
        "head_style": "tbar",
        "head_size": 1.0,
        "text": "A",
        "font_size_pt": 8.0,
        "label_offset_mm": [0, 20],
    })
    lbl_arr = labeled_curved_ir["layout"]["overlays"][0]
    assert not outside_canvas(mark_bounds(lbl_arr, "Arial"), 180.0, 90.0), "Label box must be inside canvas"
    assert not any(box_outside_canvas_exact(cb, 180.0, 90.0) for cb in tbar_cap_bounds(lbl_arr)), "T-bar caps must be inside canvas"
    lbl_curved_viol = _inspect_violations(labeled_curved_ir, {}, "Arial", 7.0)
    assert any("outside_canvas" in m and "labeled_curved_tbar" in m for m in lbl_curved_viol["messages"]), lbl_curved_viol

    ok_yaml = tmp_path / "tbar_ok_for_audit.yaml"
    ok_yaml.write_text(
        "layout: free_canvas\n"
        "title: T-bar Clip Audit\n"
        "canvas: [180.0, 90.0]\n"
        "style: flat\n"
        "steps:\n"
        "  - id: s1\n"
        "    unit: mm\n"
        "    x: 10.0\n"
        "    y: 5.0\n"
        "    w: 160.0\n"
        "    h: 80.0\n"
        "    asset: {model: plot_svg, svg_file: base.svg, plotting_tool: draw2d}\n"
        "overlays:\n"
        "  - id: clip_tbar\n"
        "    type: arrow\n"
        "    unit: mm\n"
        "    from: [15.0, 20.0]\n"
        "    to: [75.0, 20.0]\n"
        "    width_pt: 1.2\n"
        "    head_style: tbar\n"
        "    head_size: 1.2\n",
        encoding="utf-8",
    )
    clip_proj = tmp_path / "tbar_clip.project"
    build_flow(ok_yaml, clip_proj, quality="preview")
    # Mutate figure_ir.json for top-clip, right stroke-overhang, sub-0.05mm tol=0.0 overhang,
    # unlabeled curved shaft apex y=-5mm, AND labeled curved shaft apex y=-5mm (with label inside canvas)
    ir_file = clip_proj / "figure_ir.json"
    base_ir_obj = json.loads(ir_file.read_text(encoding="utf-8"))
    for patch, expected_kind in (
        ({"y_mm": 3.0, "y2_mm": 3.0, "head_size": 5.0}, "cap"),
        ({"x2_mm": 179.9, "y_mm": 20.0, "y2_mm": 20.0, "head_size": 1.0}, "cap"),
        ({"y_mm": 0.198, "y2_mm": 0.198, "width_pt": 0.2, "head_size": 1.0}, "cap"),
        ({"x2_mm": 120.0, "y_mm": 10.0, "y2_mm": 10.0, "bend_mm": -30.0, "width_pt": 1.2, "head_size": 1.0}, "shaft"),
        ({"x2_mm": 120.0, "y_mm": 10.0, "y2_mm": 10.0, "bend_mm": -30.0, "width_pt": 1.2, "head_size": 1.0, "text": "A", "font_size_pt": 8.0, "label_offset_mm": [0, 20]}, "labeled_shaft"),
    ):
        ir_mut = json.loads(json.dumps(base_ir_obj))
        ir_mut["layout"]["overlays"][0].update(patch)
        ir_file.write_text(json.dumps(ir_mut, indent=2), encoding="utf-8")
        clip_audit = audit_figure_project(clip_proj, journal_preset="nature_double")
        assert clip_audit["overall_status"] == "FAIL", clip_audit["issues"]
        if expected_kind == "cap":
            assert any(
                i["code"] == "OVERLAY_OUT_OF_CANVAS" and i["target_id"] == "clip_tbar" and "T-bar cap" in i["message"]
                for i in clip_audit["issues"]
            ), clip_audit["issues"]
            assert any(
                i["code"] == "OVERLAY_INVALID" and "clip_tbar" in i["message"]
                for i in clip_audit["issues"]
            ), clip_audit["issues"]
        else:
            assert any(
                i["code"] == "OVERLAY_OUT_OF_CANVAS" and i["target_id"] == "clip_tbar" and "shaft/curve" in i["message"]
                for i in clip_audit["issues"]
            ), clip_audit["issues"]
            if expected_kind == "labeled_shaft":
                assert not any(i["code"] == "OVERLAY_TEXT_OUT_OF_CANVAS" for i in clip_audit["issues"]), clip_audit["issues"]
                assert not any("T-bar cap" in i["message"] for i in clip_audit["issues"]), clip_audit["issues"]
        assert cli_main(["audit", str(clip_proj), "--journal", "nature_double", "--strict"]) == 1

    # Labeled T-bar arrow (15, 20) -> (120, 20) with text "A" + standalone text "B" at (95, 24)
    # MUST NOT report false text_overlap because mark_bounds returns ONLY the label box (never T-bar cap coordinates)!
    no_overlap_yaml = tmp_path / "tbar_labeled_no_overlap.yaml"
    no_overlap_yaml.write_text(
        "layout: free_canvas\n"
        "title: Labeled T-bar No False Overlap\n"
        "canvas: [180.0, 90.0]\n"
        "style: flat\n"
        "steps:\n"
        "  - id: s1\n"
        "    unit: mm\n"
        "    x: 10.0\n"
        "    y: 5.0\n"
        "    w: 160.0\n"
        "    h: 80.0\n"
        "    asset: {model: plot_svg, svg_file: base.svg, plotting_tool: draw2d}\n"
        "overlays:\n"
        "  - id: labeled_tbar\n"
        "    type: arrow\n"
        "    unit: mm\n"
        "    from: [15.0, 20.0]\n"
        "    to: [120.0, 20.0]\n"
        "    width_pt: 1.2\n"
        "    head_style: tbar\n"
        "    text: 'A'\n"
        "    font_size_pt: 8.0\n"
        "    color: '#0F172A'\n"
        "  - id: txt_b\n"
        "    type: text\n"
        "    unit: mm\n"
        "    pos: [95.0, 24.0]\n"
        "    text: 'B'\n"
        "    font_size_pt: 8.0\n"
        "    color: '#0F172A'\n",
        encoding="utf-8",
    )
    no_ov_ir = flow_to_ir(load_flow_spec(no_overlap_yaml), no_overlap_yaml)
    arr_ov, txt_ov = no_ov_ir["layout"]["overlays"]
    assert not boxes_overlap(mark_bounds(arr_ov, "Arial"), mark_bounds(txt_ov, "Arial"))
    no_ov_viol = _inspect_violations(no_ov_ir, {}, "Arial", 7.0)
    assert not any("text_overlap" in m for m in no_ov_viol["messages"]), no_ov_viol
    no_ov_proj = tmp_path / "tbar_no_overlap.project"
    build_flow(no_overlap_yaml, no_ov_proj, quality="final")
    no_ov_audit = audit_figure_project(no_ov_proj, journal_preset="nature_double", check_svg_geometry=True)
    assert no_ov_audit["overall_status"] == "PASS", no_ov_audit["issues"]
    assert cli_main(["audit", str(no_ov_proj), "--journal", "nature_double", "--strict"]) == 0

    # Direct Figure IR JSON Schema rejects head_style / start_head_style on non-arrow overlays (e.g. divider)
    div_ir = _ir_with_overlay({"id": "div_ok", "type": "divider", "unit": "mm", "from": [10, 20], "to": [50, 20]})
    div_ir["layout"]["overlays"][0]["head_style"] = "tbar"
    div_errs = validate_ir_v1(div_ir, base_dir=tmp_path)
    assert any(e.startswith("SCHEMA ") for e in div_errs), div_errs

    div_ir_start = _ir_with_overlay({"id": "div_ok2", "type": "divider", "unit": "mm", "from": [10, 20], "to": [50, 20]})
    div_ir_start["layout"]["overlays"][0]["start_head_style"] = "tbar"
    div_errs_start = validate_ir_v1(div_ir_start, base_dir=tmp_path)
    assert any(e.startswith("SCHEMA ") for e in div_errs_start), div_errs_start


# ---------------------------------------------------------------------------
# 2. Actionable overlay validation errors & plot_svg fit hint
# ---------------------------------------------------------------------------


def test_actionable_overlay_validation_errors_and_plot_svg_fit_hint(tmp_path: Path):
    _make_clean_svg_baseplate(tmp_path / "panel.svg")

    def _compile_ir(steps: list[dict], overlays: list[dict]):
        p = tmp_path / "flow.yaml"
        doc = {
            "layout": "free_canvas",
            "title": "Validation Test",
            "canvas": [180, 90],
            "style": "flat",
            "steps": steps,
            "overlays": overlays,
        }
        p.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
        return flow_to_ir(load_flow_spec(p), p)

    base_steps = [
        {"id": "p1", "unit": "mm", "x": 10, "y": 5, "w": 160, "h": 80, "asset": {"model": "plot_svg", "svg_file": "panel.svg"}}
    ]

    # 2a. Unknown option on arrow includes overlay id, type, offending key, and valid keys
    with pytest.raises(ValueError) as exc_unk:
        _compile_ir(
            base_steps,
            [{"id": "flow_arr", "type": "arrow", "unit": "mm", "from": [10, 20], "to": [60, 20], "line_style": "dashed"}],
        )
    msg = str(exc_unk.value)
    assert "overlay id=flow_arr (type=arrow)" in msg
    assert "Unknown option(s)" in msg
    assert "line_style" in msg
    assert "from" in msg and "to" in msg and "head_style" in msg

    # 2b. Missing coordinate pair on elbow_callout names id, type, missing key, and target/end requirement
    with pytest.raises(ValueError) as exc_callout:
        _compile_ir(
            base_steps,
            [{"id": "call_site", "type": "elbow_callout", "unit": "mm", "from": [20, 20], "to": [40, 40], "text": "Site"}],
        )
    msg = str(exc_callout.value)
    assert "overlay id=call_site (type=elbow_callout)" in msg
    assert "Expected an overlay coordinate pair" in msg
    assert "'target'" in msg
    assert "target" in msg and "end" in msg

    # 2c. Missing coordinate pair on arrow names id, type, missing key 'to'
    with pytest.raises(ValueError) as exc_arr_to:
        _compile_ir(
            base_steps,
            [{"id": "half_arr", "type": "arrow", "unit": "mm", "from": [20, 20]}],
        )
    msg = str(exc_arr_to.value)
    assert "overlay id=half_arr (type=arrow)" in msg
    assert "Expected an overlay coordinate pair" in msg
    assert "'to'" in msg

    # 2d. Legend missing pos and invalid entry kind both give actionable context
    with pytest.raises(ValueError) as exc_leg_pos:
        _compile_ir(
            base_steps,
            [{"id": "leg_main", "type": "legend", "unit": "mm", "entries": [{"kind": "swatch", "label": "A", "color": "#1D4ED8"}]}],
        )
    msg = str(exc_leg_pos.value)
    assert "overlay id=leg_main (type=legend)" in msg
    assert "'pos'" in msg
    assert "swatch|circle|line|dashed|arrow" in msg

    with pytest.raises(ValueError) as exc_leg_kind:
        _compile_ir(
            base_steps,
            [{
                "id": "leg_bad_kind",
                "type": "legend",
                "unit": "mm",
                "pos": [10, 10],
                "entries": [{"kind": "rect", "label": "A", "color": "#1D4ED8"}],
            }],
        )
    msg = str(exc_leg_kind.value)
    assert "overlay id=leg_bad_kind (type=legend)" in msg
    assert "rect" in msg
    assert "swatch|circle|line|dashed|arrow" in msg

    # 2e. plot_svg receiving 'fit' emits crisp hint (both via flow_to_ir and direct asset_to_ir)
    bad_svg_steps = [
        {
            "id": "svg_step",
            "unit": "mm",
            "x": 10,
            "y": 5,
            "w": 160,
            "h": 80,
            "asset": {"model": "plot_svg", "svg_file": "panel.svg", "fit": "contain"},
        }
    ]
    with pytest.raises(ValueError) as exc_fit_flow:
        _compile_ir(bad_svg_steps, [])
    msg_flow = str(exc_fit_flow.value)
    assert "plot_svg does not accept 'fit'" in msg_flow
    assert "preserve_aspect: true" in msg_flow
    assert "image/photo" in msg_flow

    with pytest.raises(ValueError) as exc_fit_asset:
        asset_to_ir({"model": "plot_svg", "svg_file": "panel.svg", "fit": "contain"}, tmp_path / "flow.yaml")
    msg_asset = str(exc_fit_asset.value)
    assert "plot_svg does not accept 'fit'" in msg_asset
    assert "preserve_aspect: true" in msg_asset

    # 2f. Pre-validation binding errors at load_flow_spec/flow_to_ir MUST include overlay id and type
    with pytest.raises(ValueError) as exc_unk_ref:
        _compile_ir(
            base_steps,
            [{"id": "arr_bad_ref", "type": "arrow", "from": {"ref": "missing_step", "at": [0.5, 0.5]}, "to": [50, 20]}],
        )
    assert "overlay id=arr_bad_ref (type=arrow)" in str(exc_unk_ref.value)

    with pytest.raises(ValueError) as exc_at_anchor:
        _compile_ir(
            base_steps,
            [{"id": "lbl_both", "type": "text", "pos": {"ref": "p1", "at": [0.5, 0.5], "anchor": "x"}, "text": "Hi"}],
        )
    assert "overlay id=lbl_both (type=text)" in str(exc_at_anchor.value)

    with pytest.raises(ValueError) as exc_no_anc:
        _compile_ir(
            base_steps,
            [{"id": "call_no_anc", "type": "elbow_callout", "target": {"ref": "p1", "anchor": "tip"}, "end": [50, 20], "text": "Tip"}],
        )
    assert "overlay id=call_no_anc (type=elbow_callout)" in str(exc_no_anc.value)

    # 2g. Unhashable overlay type (type: []) + unknown key MUST raise ValueError (never TypeError)
    with pytest.raises(ValueError) as exc_list_type_unk:
        _compile_ir(
            base_steps,
            [{"id": "bad_list_ov", "type": [], "unknown_opt": 123}],
        )
    assert "overlay id=bad_list_ov" in str(exc_list_type_unk.value)

    with pytest.raises(ValueError) as exc_list_type_plain:
        _compile_ir(
            base_steps,
            [{"id": "bad_list_ov2", "type": []}],
        )
    assert "Invalid overlay type" in str(exc_list_type_plain.value)

    # 2h. Mixed int/str unknown keys in overlay / binding / legend entry / zoom_connector raise ValueError (never TypeError)
    with pytest.raises(ValueError) as exc_mixed_ov:
        _compile_ir(
            base_steps,
            [{"id": "mix_ov", "type": "text", "pos": [20, 20], "text": "Hi", 1: "x", "bad": "y"}],
        )
    assert "overlay id=mix_ov (type=text)" in str(exc_mixed_ov.value)
    assert "Unknown option(s)" in str(exc_mixed_ov.value)

    with pytest.raises(ValueError) as exc_mixed_bind:
        _compile_ir(
            base_steps,
            [{"id": "mix_b", "type": "text", "pos": {"ref": "p1", "at": [0.5, 0.5], 1: "x", "bad": "y"}, "text": "Hi"}],
        )
    assert "overlay id=mix_b (type=text)" in str(exc_mixed_bind.value)

    # 2i. Missing and occluded named anchor resolve errors include overlay id and type context
    svg_with_anc = tmp_path / "panel_anc.svg"
    anc_file = tmp_path / "panel_anc.anchors.json"
    c_anc = Canvas(100.0, 50.0)
    c_anc.rect(5.0, 5.0, 90.0, 40.0, fill="#0072B2")
    c_anc.mark_anchor("hidden_site", 50.0, 25.0, visibility="occluded")
    c_anc.save(svg_with_anc, anchors_path=anc_file, validate_svg=True)
    anc_steps = [
        {
            "id": "p_anc",
            "unit": "mm",
            "x": 10,
            "y": 5,
            "w": 160,
            "h": 80,
            "anchors_file": anc_file.name,
            "asset": {"model": "plot_svg", "svg_file": svg_with_anc.name},
        }
    ]
    with pytest.raises(ValueError) as exc_missing_anc:
        _compile_ir(
            anc_steps,
            [{"id": "call_missing", "type": "elbow_callout", "target": {"ref": "p_anc", "anchor": "nonexistent"}, "end": [50, 20], "text": "Tip"}],
        )
    assert "overlay id=call_missing (type=elbow_callout)" in str(exc_missing_anc.value)

    with pytest.raises(ValueError) as exc_occ_anc:
        _compile_ir(
            anc_steps,
            [{"id": "call_occ", "type": "elbow_callout", "target": {"ref": "p_anc", "anchor": "hidden_site"}, "end": [50, 20], "text": "Tip"}],
        )
    assert "overlay id=call_occ (type=elbow_callout)" in str(exc_occ_anc.value)


# ---------------------------------------------------------------------------
# 3. elbow_callout auto-side orientation with explicit elbow
# ---------------------------------------------------------------------------


def test_elbow_callout_auto_side_respects_explicit_elbow_arm_direction(tmp_path: Path):
    # Blind Test #4 regression case: target.x=50, elbow.x=18, end.x=26
    # end.x < target.x, BUT end.x > elbow.x -> text must align to the RIGHT (align='left', x=27)
    mark_right = {
        "id": "c_right",
        "type": "elbow_callout",
        "z_index": 5,
        "x_mm": 50.0,
        "y_mm": 30.0,
        "elbow_mm": [18.0, 60.0],
        "x2_mm": 26.0,
        "y2_mm": 60.0,
        "text": "Active Domain",
        "font_size_pt": 8.0,
    }
    assert resolve_callout_side(mark_right) == "right"
    parts_r = {p["id"]: p for p in _parts(mark_right, "Arial", {})}
    assert parts_r["c_right_text"]["align"] == "left"
    assert parts_r["c_right_text"]["x_mm"] == pytest.approx(27.0)
    _, tbb_r, start_r = _callout_geometry(mark_right, "Arial", {})
    assert start_r == pytest.approx((27.0, 60.0))
    assert tbb_r[0] >= 26.0, f"Text bbox should extend rightward from end.x=26, got {tbb_r}"

    # Symmetric mirror: target.x=50, elbow.x=82, end.x=74 -> end.x > target.x but end.x < elbow.x -> 'left'
    mark_left = {
        "id": "c_left",
        "type": "elbow_callout",
        "z_index": 5,
        "x_mm": 50.0,
        "y_mm": 30.0,
        "elbow_mm": [82.0, 60.0],
        "x2_mm": 74.0,
        "y2_mm": 60.0,
        "text": "Left Arm",
        "font_size_pt": 8.0,
    }
    assert resolve_callout_side(mark_left) == "left"
    parts_l = {p["id"]: p for p in _parts(mark_left, "Arial", {})}
    assert parts_l["c_left_text"]["align"] == "right"
    assert parts_l["c_left_text"]["x_mm"] == pytest.approx(73.0)

    # Vertical arm (end.x == elbow.x) falls back to end.x >= target.x
    mark_vert = {**mark_right, "id": "c_vert", "elbow_mm": [26.0, 45.0]}
    assert resolve_callout_side(mark_vert) == "left"

    # No explicit elbow -> preserves existing behavior (end.x >= target.x -> right, else left)
    mark_no_elbow_l = {k: v for k, v in mark_right.items() if k != "elbow_mm"}
    assert resolve_callout_side(mark_no_elbow_l) == "left"
    mark_no_elbow_r = {**mark_no_elbow_l, "x2_mm": 65.0}
    assert resolve_callout_side(mark_no_elbow_r) == "right"

    # Explicit side always overrides auto orientation
    assert resolve_callout_side({**mark_right, "side": "left"}) == "left"

    # Full build_flow + strict audit verifies zero left-edge clipping on a narrow left margin
    _make_clean_svg_baseplate(tmp_path / "bg.svg")
    flow_yaml = tmp_path / "callout_flow.yaml"
    flow_yaml.write_text(
        "layout: free_canvas\n"
        "title: Callout Orientation Check\n"
        "canvas: [183.0, 90.0]\n"
        "style: flat\n"
        "steps:\n"
        "  - id: bg\n"
        "    unit: mm\n"
        "    x: 11.5\n"
        "    y: 5.0\n"
        "    w: 160.0\n"
        "    h: 80.0\n"
        "    asset: {model: plot_svg, svg_file: bg.svg, plotting_tool: draw2d}\n"
        "overlays:\n"
        "  - id: near_left_callout\n"
        "    type: elbow_callout\n"
        "    unit: mm\n"
        "    target: [55.0, 35.0]\n"
        "    elbow: [4.0, 68.0]\n"
        "    end: [10.0, 68.0]\n"
        "    text: 'Long Biological Domain Label'\n"
        "    font_size_pt: 8.0\n"
        "    color: '#0F172A'\n",
        encoding="utf-8",
    )
    proj = tmp_path / "callout.project"
    res = build_flow(flow_yaml, proj, quality="final")
    svg_root = ET.fromstring(Path(res["svg_path"]).read_text(encoding="utf-8"))
    txt_el = svg_root.find(".//*[@id='near_left_callout_text']")
    assert txt_el is not None
    assert txt_el.get("text-anchor") == "start", "Text must align rightward (text-anchor='start') instead of clipping left"
    audit = audit_figure_project(proj, journal_preset="nature_double", check_svg_geometry=True)
    assert audit["overall_status"] == "PASS", f"Expected PASS without left clipping, got {audit['issues']}"
    assert cli_main(["audit", str(proj), "--journal", "nature_double", "--strict"]) == 0


# ---------------------------------------------------------------------------
# 4. init_from_folder DX fixes (non-empty title, non-colliding IDs, anchors)
# ---------------------------------------------------------------------------


def test_init_from_folder_title_ids_anchors_and_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    work = tmp_path / "ws_init"
    work.mkdir()

    # Create assets whose names previously triggered collisions (panel_a.svg, lbl_panel_a.png)
    svg_p, svg_anc = _make_clean_svg_baseplate(work / "panel_a.svg", with_anchors=True)
    assert svg_anc is not None and svg_anc.is_file()

    png_p = _make_highres_png(work / "hero_render.png", (1200, 800))
    png_anc = work / "hero_render.anchors.json"
    write_anchors_sidecar(
        png_anc,
        build_anchors_payload(
            asset="hero_render.png",
            asset_sha256=sha256_file(png_p),
            size_px=[1200, 800],
            anchors={"center_site": {"uv": [0.5, 0.5], "visibility": "visible"}},
        ),
    )

    # Asset whose stem literally matches "lbl_panel_a" (tests two-pass collision avoidance)
    _make_highres_png(work / "lbl_panel_a.png", (1200, 800), "#0F766E")

    # Asset with a STALE (mismatched SHA-256) sidecar -> must warn & skip instead of breaking build_flow
    stale_png = _make_highres_png(work / "stale_sample.png", (1200, 800), "#B45309")
    write_anchors_sidecar(
        work / "stale_sample.anchors.json",
        build_anchors_payload(
            asset=stale_png.name,
            asset_sha256="0" * 64,
            size_px=[1200, 800],
            anchors={"bad": {"uv": [0.5, 0.5], "visibility": "visible"}},
        ),
    )

    # Invoke with Path(".") to verify empty src_dir.name falls back to non-empty title!
    monkeypatch.chdir(work)
    res = init_from_folder(Path("."), journal="nature_double", build_preview=False)
    flow_yaml = Path(res["flow_yaml"]).resolve()
    assert flow_yaml.is_file()

    flow = load_flow_spec(flow_yaml)
    assert isinstance(flow["title"], str) and flow["title"].strip() == "Scientific figure"

    step_ids = {s["id"] for s in flow["steps"]}
    overlay_ids = {ov["id"] for ov in flow["overlays"]}
    assert step_ids.isdisjoint(overlay_ids), f"Step and overlay IDs collided: {step_ids & overlay_ids}"
    assert len(step_ids) == 4 and len(overlay_ids) == 4

    steps_by_id = {s["id"]: s for s in flow["steps"]}
    assert steps_by_id["panel_a"].get("anchors_file") == "panel_a.anchors.json"
    assert steps_by_id["hero_render"].get("anchors_file") == "hero_render.anchors.json"
    assert steps_by_id["hero_render"]["asset"]["fit"] == "contain"
    assert "anchors_file" not in steps_by_id["stale_sample"]
    assert any("stale_sample.anchors.json" in w for w in res["warnings"])

    # Verify the generated flow.yaml builds cleanly end-to-end with build_flow!
    proj_dir = work / "figure.project"
    build_res = build_flow(flow_yaml, proj_dir, quality="preview")
    assert Path(build_res["svg_path"]).is_file()
    assert Path(build_res["pptx_path"]).is_file()
    assert Path(build_res["png"]).is_file()

    # Verify named anchor binding works immediately on auto-attached anchors_file
    doc_raw = yaml.safe_load(flow_yaml.read_text(encoding="utf-8"))
    doc_raw["overlays"].append(
        {
            "id": "call_from_anchor",
            "type": "elbow_callout",
            "unit": "mm",
            "target": {"ref": "hero_render", "anchor": "center_site"},
            "end": {"ref": "hero_render", "anchor": "center_site", "offset_mm": [8.0, -6.0]},
            "text": "Auto-anchored",
            "font_size_pt": 7.5,
        }
    )
    flow_yaml.write_text(yaml.safe_dump(doc_raw, sort_keys=False), encoding="utf-8")
    ir = flow_to_ir(load_flow_spec(flow_yaml), flow_yaml)
    assert any(ov["id"] == "call_from_anchor" for ov in ir["layout"]["overlays"])

    # OSError while reading an adjacent *.anchors.json warns and skips instead of aborting init_from_folder
    import sci_fig.pptx_bridge as pb

    work_oserr = tmp_path / "ws_oserr"
    work_oserr.mkdir()
    _make_clean_svg_baseplate(work_oserr / "ok_panel.svg", with_anchors=True)
    orig_loader = pb.load_anchors_sidecar

    def _boom_oserror(*args, **kwargs):
        raise OSError("permission denied")

    monkeypatch.setattr(pb, "load_anchors_sidecar", _boom_oserror)
    try:
        res_err = init_from_folder(work_oserr, journal="nature_double", build_preview=False)
    finally:
        monkeypatch.setattr(pb, "load_anchors_sidecar", orig_loader)
    assert any("ok_panel.anchors.json" in w and "permission denied" in w for w in res_err["warnings"])
    flow_oserr = load_flow_spec(Path(res_err["flow_yaml"]))
    assert "anchors_file" not in flow_oserr["steps"][0]

    # PermissionError on Path.is_file() specifically for the .anchors.json sidecar OR a locked sibling asset,
    # plus corrupted PNGs, DecompressionBombError, invalid GLB/CIF, and PermissionError during Image.open/decode,
    # must warn cleanly and still scaffold a valid flow.yaml for healthy assets in the same directory
    work_perm = tmp_path / "ws_perm_isfile"
    work_perm.mkdir()
    _make_clean_svg_baseplate(work_perm / "perm_panel.svg", with_anchors=True)
    _make_highres_png(work_perm / "locked_sibling.png", (1200, 800), "#334155")
    (work_perm / "corrupt_sibling.png").write_bytes(b"not a valid png image payload")
    _make_highres_png(work_perm / "unreadable_open.png", (1200, 800), "#0F766E")
    _make_highres_png(work_perm / "bomb_sibling.png", (1200, 800), "#7C3AED")
    (work_perm / "bad.glb").write_bytes(b"glTF")
    (work_perm / "empty_scene.gltf").write_text("{}", encoding="utf-8")
    (work_perm / "garbage.obj").write_text("not a valid wavefront obj\n", encoding="utf-8")
    (work_perm / "garbage.stl").write_bytes(b"not a valid stl payload")
    (work_perm / "bad.cif").write_text("data_x\n_foo bar\n", encoding="utf-8")
    orig_is_file = Path.is_file
    orig_img_open = pb.Image.open

    def _perm_is_file(self: Path) -> bool:
        if self.name == "perm_panel.anchors.json":
            raise PermissionError("access denied probing anchors sidecar")
        if self.name == "locked_sibling.png":
            raise PermissionError("access denied probing locked asset")
        return orig_is_file(self)

    def _perm_img_open(fp, *args, **kwargs):
        name = Path(fp).name
        if name == "unreadable_open.png":
            raise PermissionError("access denied opening png")
        if name == "bomb_sibling.png":
            raise Image.DecompressionBombError("image size exceeds limit")
        return orig_img_open(fp, *args, **kwargs)

    monkeypatch.setattr(Path, "is_file", _perm_is_file)
    monkeypatch.setattr(pb.Image, "open", _perm_img_open)
    try:
        res_perm = init_from_folder(work_perm, journal="nature_double", build_preview=False)
    finally:
        monkeypatch.setattr(Path, "is_file", orig_is_file)
        monkeypatch.setattr(pb.Image, "open", orig_img_open)
    assert any("perm_panel.anchors.json" in w and "access denied" in w for w in res_perm["warnings"])
    assert any("locked_sibling.png" in w and "access denied" in w for w in res_perm["warnings"])
    assert any("corrupt_sibling.png" in w for w in res_perm["warnings"])
    assert any("unreadable_open.png" in w and "access denied" in w for w in res_perm["warnings"])
    assert any("bomb_sibling.png" in w for w in res_perm["warnings"])
    assert any("bad.glb" in w for w in res_perm["warnings"])
    assert any("empty_scene.gltf" in w for w in res_perm["warnings"])
    assert any("garbage.obj" in w for w in res_perm["warnings"])
    assert any("garbage.stl" in w for w in res_perm["warnings"])
    assert any("bad.cif" in w for w in res_perm["warnings"])
    flow_perm = load_flow_spec(Path(res_perm["flow_yaml"]))
    assert [s["id"] for s in flow_perm["steps"]] == ["perm_panel"]
    assert "anchors_file" not in flow_perm["steps"][0]

    # Non-clobbering copy when out_yaml lies outside source_dir and assets/panel.anchors.json already exists
    src_ext = tmp_path / "src_ext_copy"
    out_ext = tmp_path / "out_ext_copy"
    src_ext.mkdir()
    (out_ext / "assets").mkdir(parents=True)
    src_png = _make_highres_png(src_ext / "panel.png", (1200, 800), "#1E3A5F")
    write_anchors_sidecar(
        src_ext / "panel.anchors.json",
        build_anchors_payload(
            asset="panel.png",
            asset_sha256=sha256_file(src_png),
            size_px=[1200, 800],
            anchors={"site": {"uv": [0.9, 0.9], "visibility": "visible"}},
        ),
    )
    preexisting_sidecar = out_ext / "assets" / "panel.anchors.json"
    write_anchors_sidecar(
        preexisting_sidecar,
        build_anchors_payload(
            asset="panel.png",
            asset_sha256="a" * 64,
            size_px=[1200, 800],
            anchors={"user_site": {"uv": [0.1, 0.1], "visibility": "visible"}},
        ),
    )
    preexisting_bytes = preexisting_sidecar.read_bytes()

    res_copy = init_from_folder(
        src_ext,
        out_yaml=out_ext / "flow.yaml",
        journal="nature_double",
        build_preview=False,
    )
    assert preexisting_sidecar.read_bytes() == preexisting_bytes, "Existing assets/panel.anchors.json was clobbered!"
    flow_copy = load_flow_spec(Path(res_copy["flow_yaml"]))
    copied_anc_rel = flow_copy["steps"][0]["anchors_file"]
    assert copied_anc_rel != "assets/panel.anchors.json"
    assert copied_anc_rel.startswith("assets/panel_") and copied_anc_rel.endswith(".anchors.json")
    assert (out_ext / copied_anc_rel).read_bytes() == (src_ext / "panel.anchors.json").read_bytes()

    # Cross-directory copy PermissionError on asset #1 warns & skips while asset #2 still scaffolds a valid flow.yaml
    src_cp = tmp_path / "src_copy_perm"
    out_cp = tmp_path / "out_copy_perm"
    src_cp.mkdir()
    _make_highres_png(src_cp / "a_blocked.png", (1200, 800), "#0072B2")
    _make_highres_png(src_cp / "b_healthy.png", (1200, 800), "#D55E00")
    orig_read_bytes = Path.read_bytes

    def _perm_copy_read(self: Path) -> bytes:
        if self.name == "a_blocked.png":
            raise PermissionError("access denied copying asset")
        return orig_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", _perm_copy_read)
    try:
        res_cp = init_from_folder(
            src_cp,
            out_yaml=out_cp / "flow.yaml",
            journal="nature_double",
            build_preview=False,
        )
    finally:
        monkeypatch.setattr(Path, "read_bytes", orig_read_bytes)
    assert any("a_blocked.png" in w and "during copy" in w for w in res_cp["warnings"]), res_cp["warnings"]
    flow_cp = load_flow_spec(Path(res_cp["flow_yaml"]))
    assert [s["id"] for s in flow_cp["steps"]] == ["b_healthy"]
    assert (out_cp / flow_cp["steps"][0]["asset"]["image_file"]).is_file()

    # If ALL assets fail copy with PermissionError, init_from_folder raises ValueError cleanly
    src_cp_all = tmp_path / "src_copy_all_fail"
    out_cp_all = tmp_path / "out_copy_all_fail"
    src_cp_all.mkdir()
    _make_highres_png(src_cp_all / "a_blocked.png", (1200, 800), "#0072B2")
    monkeypatch.setattr(Path, "read_bytes", _perm_copy_read)
    try:
        with pytest.raises(ValueError, match="No readable open assets"):
            init_from_folder(src_cp_all, out_yaml=out_cp_all / "flow.yaml", journal="nature_double", build_preview=False)
    finally:
        monkeypatch.setattr(Path, "read_bytes", orig_read_bytes)


# ---------------------------------------------------------------------------
# 5. Cross-branch M1.1 E2E (Track 1 + Track 2 + Track 3 contracts together)
# ---------------------------------------------------------------------------


def test_m1_1_cross_branch_pastel_curves_init_tbar_deliver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Cross-branch M1.1 E2E: pastel zone_tint + shading + >=40 curves + init + T-bar + explicit-elbow + deliver + sync."""
    work = tmp_path / "m1_1_cross_branch"
    work.mkdir()

    # 1. Author draw2d asset exercising Track 1 (zone_tint, shading, >=40 curved fill='none' paths, anchors key)
    svg_path = work / "panel_a.svg"
    anc_path = work / "panel_a.anchors.json"

    canvas = Canvas(
        width_mm=175.0,
        height_mm=85.0,
        title="Signaling Compartment Cross-Branch Schematic",
    )
    # Large pastel compartment washes (~75% of canvas) tagged color_role="zone_tint"
    with canvas.layer(id="compartments", color_role="zone_tint"):
        canvas.rect(2.0, 2.0, 171.0, 81.0, rx=3.0, fill="#EAF7F2", stroke="#C6E8DC", stroke_width=0.35)
        canvas.rect(86.0, 4.0, 85.0, 77.0, rx=2.5, fill="#FCEEEB", stroke="#F3CFC7", stroke_width=0.3)

    # Depth shadows with close tonal shades tagged color_role="shading" (excluded from CVD collision checks)
    with canvas.layer(id="depth_shadows", color_role="shading"):
        canvas.rect(23.5, 15.5, 34.0, 24.0, rx=2.5, fill=shade_hex("#0072B2", 0.85))
        canvas.rect(24.0, 16.0, 33.0, 23.0, rx=2.5, fill=shade_hex("#0072B2", 0.90))
        canvas.rect(119.5, 15.5, 34.0, 24.0, rx=2.5, fill=shade_hex("#D55E00", 0.85))

    # Untagged CVD-safe primary semantic entities with crisp dark ink for strong ink stratum contrast
    canvas.rect(22.0, 14.0, 34.0, 24.0, rx=2.5, fill="#0072B2", stroke="#192E43", stroke_width=0.55)
    canvas.rect(118.0, 14.0, 34.0, 24.0, rx=2.5, fill="#D55E00", stroke="#192E43", stroke_width=0.55)
    canvas.circle(72.0, 48.0, 4.5, fill="#192E43", stroke="#192E43", stroke_width=0.4)

    # 48 curved fill="none" <path> curves (>= 40) that must NOT trigger EXTERNAL_SVG_OUTLINED_TEXT
    for i in range(48):
        x = 86.0 + (i % 24) * 3.1
        y0 = 52.0 if i < 24 else 72.0
        dy = 8.0 if i < 24 else -8.0
        d = f"M {x:.2f} {y0:.2f} Q {x + 1.1:.2f} {y0 + dy * 0.5:.2f} {x:.2f} {y0 + dy:.2f}"
        canvas.path(d, fill="none", stroke="#192E43", stroke_width=0.30)

    canvas.mark_anchor("inhibitor_out", 56.0, 26.0)
    canvas.mark_anchor("target_in", 118.0, 26.0)
    canvas.mark_anchor("domain_site", 72.0, 48.0)

    save_info = canvas.save(svg_path, anchors_path=anc_path, validate_svg=True, check_palette=True)
    assert "anchors" in save_info
    assert set(save_info["anchors"].keys()) == {"inhibitor_out", "target_in", "domain_site"}
    assert save_info["palette_audit"]["ok"], save_info["palette_audit"]

    # 2. Scaffold via init_from_folder(Path(".")) -> non-empty title, auto-attached anchors_file, non-colliding IDs
    monkeypatch.chdir(work)
    init_res = init_from_folder(Path("."), journal="nature_double", build_preview=False)
    flow_yaml = Path(init_res["flow_yaml"]).resolve()
    assert flow_yaml.is_file()

    flow = load_flow_spec(flow_yaml)
    assert isinstance(flow["title"], str) and flow["title"].strip() == "Scientific figure"

    step_ids = {s["id"] for s in flow["steps"]}
    overlay_ids = {ov["id"] for ov in flow["overlays"]}
    assert step_ids.isdisjoint(overlay_ids), f"Step/overlay ID collision: {step_ids & overlay_ids}"
    steps_by_id = {s["id"]: s for s in flow["steps"]}
    assert "panel_a" in steps_by_id
    assert steps_by_id["panel_a"].get("anchors_file") == "panel_a.anchors.json"

    # 3. Add anchor-bound T-bar arrow and explicit-elbow callout (end.x > elbow.x and end.x < target.x)
    doc_raw = yaml.safe_load(flow_yaml.read_text(encoding="utf-8"))
    doc_raw["overlays"].extend(
        [
            {
                "id": "inh_tbar",
                "type": "arrow",
                "from": {"ref": "panel_a", "anchor": "inhibitor_out", "offset_mm": [4.0, 0.0]},
                "to": {"ref": "panel_a", "anchor": "target_in", "offset_mm": [-4.0, 0.0]},
                "color": "#192E43",
                "width_pt": 1.2,
                "head_style": "tbar",
                "head_size": 1.2,
            },
            {
                "id": "callout_domain",
                "type": "elbow_callout",
                "target": {"ref": "panel_a", "anchor": "domain_site"},
                "elbow": {"ref": "panel_a", "anchor": "domain_site", "offset_mm": [-58.0, 16.0]},
                "end": {"ref": "panel_a", "anchor": "domain_site", "offset_mm": [-50.0, 16.0]},
                "text": "Signaling Domain",
                "font_size_pt": 8.0,
                "color": "#0F172A",
                "dot": True,
            },
        ]
    )
    flow_yaml.write_text(yaml.safe_dump(doc_raw, sort_keys=False), encoding="utf-8")

    # Sanity-check compiled IR geometry satisfies end.x > elbow.x and end.x < target.x
    ir = flow_to_ir(load_flow_spec(flow_yaml), flow_yaml)
    callout_ir = next(ov for ov in ir["layout"]["overlays"] if ov["id"] == "callout_domain")
    assert callout_ir["x2_mm"] > callout_ir["elbow_mm"][0]
    assert callout_ir["x2_mm"] < callout_ir["x_mm"]

    # 4. Run strict deliver_figure with SVG geometry checks enabled
    out_dir = work / "delivered"
    rev_a = deliver_figure(
        flow_yaml,
        out_dir,
        journal="nature_double",
        formats=("pdf", "png", "tiff"),
        dpi=300,
        strict=True,
        check_svg_geometry=True,
    )
    assert rev_a["ok"] is True, rev_a
    assert rev_a["delivery_ready"] is True, rev_a
    assert rev_a["committed"] is True
    assert rev_a["audit_status"] == "PASS", rev_a["findings"]
    assert rev_a["findings_summary"]["audit_errors"] == 0, rev_a["findings"]
    assert rev_a["findings_summary"]["audit_warnings"] == 0, rev_a["findings"]
    assert rev_a["review_status"] == "PASS", rev_a["findings"]

    finding_codes = {f.get("code") for f in rev_a["findings"]}
    finding_layers = {f.get("layer") for f in rev_a["findings"]}
    assert "EXTERNAL_SVG_OUTLINED_TEXT" not in finding_codes
    assert "L2_COLOR_CVD" not in finding_layers
    assert not any(str(c).startswith("CVD_") or c == "COLOR_NEAR_DUPLICATE" for c in finding_codes)
    assert "LOW_CONTRAST" not in finding_codes

    # Confirm the exported PNG genuinely exercised Track 1's pastel ink stratum without LOW_CONTRAST
    png_report = review_external_figure(Path(rev_a["exported_files"]["png"]), journal="nature_double")
    assert "LOW_CONTRAST" not in {f["code"] for f in png_report["findings"]}, png_report["findings"]
    assert png_report["metrics"]["foreground_background_contrast"] < 1.5
    assert png_report["metrics"]["foreground_ink_contrast"] >= 3.0

    # Zero <marker> in SVG + native T-bar path + rightward elbow_callout text alignment
    svg_text = (out_dir / "figure_editable.svg").read_text(encoding="utf-8")
    assert "<marker" not in svg_text
    svg_root = assert_illustrator_svg11_clean(svg_text, expect_arrows=1)
    inh_group = svg_root.find(".//*[@id='inh_tbar']")
    assert inh_group is not None
    tbar_el = inh_group.find("./*[@data-arrowhead='end']")
    assert tbar_el is not None and tbar_el.get("data-head-style") == "tbar"
    callout_txt = svg_root.find(".//*[@id='callout_domain_text']")
    assert callout_txt is not None and callout_txt.get("text-anchor") == "start"

    # Native T-bar LINE shape in PPTX (zero <a:blip> on arrow/T-bar)
    pptx_path = out_dir / "figure_editable.pptx"
    prs = Presentation(str(pptx_path))
    shapes_by_name = {sh.name: sh for sh in prs.slides[0].shapes if sh.name}
    assert "inh_tbar" in shapes_by_name
    assert "__scidrawing_tbar_end:inh_tbar" in shapes_by_name
    assert shapes_by_name["__scidrawing_tbar_end:inh_tbar"].shape_type == MSO_SHAPE_TYPE.LINE
    for name in ("inh_tbar", "__scidrawing_tbar_end:inh_tbar"):
        assert shapes_by_name[name]._element.find(f".//{_A_NS}blip") is None

    # 5. PPTX edit + deliver_figure(..., sync_pptx=edited) round-trip preserves {ref, anchor} + offset_mm
    for sh in prs.slides[0].shapes:
        if sh.name == "inh_tbar":
            sh.left += int(round(Mm(2.0)))
            sh.top += int(round(Mm(2.5)))
        elif sh.name == "callout_domain_text" and sh.has_text_frame:
            sh.text_frame.clear()
            sh.text_frame.paragraphs[0].add_run().text = "Active Domain"
            sh.left += int(round(Mm(4.0)))
            sh.top -= int(round(Mm(2.0)))
    edited_pptx = work / "edited.pptx"
    prs.save(str(edited_pptx))

    rev_b = deliver_figure(
        flow_yaml,
        out_dir,
        sync_pptx=edited_pptx,
        journal="nature_double",
        formats=("pdf", "png", "tiff"),
        dpi=300,
        strict=True,
        check_svg_geometry=True,
    )
    assert rev_b["ok"] is True, rev_b
    assert rev_b["delivery_ready"] is True, rev_b
    assert rev_b["committed"] is True
    assert rev_b["audit_status"] == "PASS", rev_b["findings"]
    assert rev_b["review_status"] == "PASS", rev_b["findings"]
    assert rev_b["findings_summary"]["audit_errors"] == 0, rev_b["findings"]
    assert rev_b["findings_summary"]["audit_warnings"] == 0, rev_b["findings"]
    assert rev_b["sync"] is not None and rev_b["sync"]["yaml_written"] is True
    assert rev_b["warnings"] == []

    reloaded = load_flow_spec(flow_yaml)
    ov_by_id = {ov["id"]: ov for ov in reloaded["overlays"]}

    inh_synced = ov_by_id["inh_tbar"]
    assert inh_synced["head_style"] == "tbar"
    assert inh_synced["from"]["ref"] == "panel_a"
    assert inh_synced["from"]["anchor"] == "inhibitor_out"
    assert inh_synced["from"]["offset_mm"][0] == pytest.approx(6.0, abs=0.25)
    assert inh_synced["from"]["offset_mm"][1] == pytest.approx(2.5, abs=0.25)
    assert inh_synced["to"]["ref"] == "panel_a"
    assert inh_synced["to"]["anchor"] == "target_in"
    assert inh_synced["to"]["offset_mm"][0] == pytest.approx(-2.0, abs=0.25)
    assert inh_synced["to"]["offset_mm"][1] == pytest.approx(2.5, abs=0.25)

    callout_synced = ov_by_id["callout_domain"]
    assert callout_synced["text"] == "Active Domain"
    assert callout_synced["target"] == {"ref": "panel_a", "anchor": "domain_site"}
    assert callout_synced["elbow"]["ref"] == "panel_a"
    assert callout_synced["elbow"]["anchor"] == "domain_site"
    assert callout_synced["end"]["ref"] == "panel_a"
    assert callout_synced["end"]["anchor"] == "domain_site"
    assert callout_synced["end"]["offset_mm"][0] == pytest.approx(-46.0, abs=0.25)
    assert callout_synced["end"]["offset_mm"][1] == pytest.approx(14.0, abs=0.25)

    # Post-sync deliverables remain Illustrator-clean SVG 1.1 with native PPTX T-bar
    svg_b_text = (out_dir / "figure_editable.svg").read_text(encoding="utf-8")
    assert "<marker" not in svg_b_text
    assert_illustrator_svg11_clean(svg_b_text, expect_arrows=1)
    prs_b = Presentation(str(out_dir / "figure_editable.pptx"))
    assert "__scidrawing_tbar_end:inh_tbar" in {sh.name for sh in prs_b.slides[0].shapes if sh.name}

    # Moving ONLY the T-bar cap in PPTX and calling deliver_figure(..., sync_pptx=...) surfaces the sync warning!
    for sh in prs_b.slides[0].shapes:
        if sh.name == "__scidrawing_tbar_end:inh_tbar":
            sh.left += int(round(Mm(4.0)))
            sh.top += int(round(Mm(2.0)))
    cap_warn_pptx = work / "cap_warn.pptx"
    prs_b.save(str(cap_warn_pptx))
    rev_c = deliver_figure(
        flow_yaml,
        out_dir,
        sync_pptx=cap_warn_pptx,
        journal="nature_double",
        formats=("pdf", "png", "tiff"),
        dpi=300,
        strict=True,
        check_svg_geometry=True,
    )
    assert rev_c["delivery_ready"] is True, rev_c
    assert any("__scidrawing_tbar_end:inh_tbar" in w and "inh_tbar" in w for w in rev_c["warnings"]), rev_c
    assert rev_c["sync"]["warnings"] == rev_c["warnings"]
