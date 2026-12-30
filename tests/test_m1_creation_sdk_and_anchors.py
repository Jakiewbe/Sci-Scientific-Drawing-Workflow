"""Milestone 1 red-green tests: Named Anchor Protocol v1, draw2d, studio3d, flow_specs, and pptx_bridge."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import types
from unittest import mock

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Mm
import pytest
import yaml

from sci_fig.anchors import (
    ANCHOR_SCHEMA_VERSION,
    ANCHOR_SPACE,
    build_anchors_payload,
    load_anchors_sidecar,
    resolve_anchors_path,
    sha256_file,
    validate_step_anchor_transform,
    write_anchors_sidecar,
)
from sci_fig.backends.external_svg import inspect_and_sanitize_external_svg
from sci_fig.draw2d import (
    Canvas,
    IsoProjection,
    audit_palette,
    compose_transforms,
    iso_face_shades,
    rotate,
    scale,
    shade_hex,
    transform_point,
    translate,
)
from sci_fig.flow_specs import build_flow, flow_to_ir, load_flow_spec
from sci_fig.history import list_history, revert_project
from sci_fig.pptx_bridge import sync_from_pptx
from sci_fig.studio3d import (
    BackendUnavailableError,
    finalize_anchors_sidecar,
    project_anchors,
    run_blender_script,
)


def _make_rgba_png(path: Path, size: tuple[int, int], fg_box: tuple[int, int, int, int] | None = None) -> Path:
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    w, h = size
    box = fg_box or (0, 0, w - 1, h - 1)
    draw.rectangle(box, fill=(38, 114, 156, 255), outline=(25, 46, 67, 255), width=2)
    im.save(path, format="PNG")
    return path


# ---------------------------------------------------------------------------
# 1. Domain-agnostic SDK boundary & Canvas + IsoProjection end-to-end compile
# ---------------------------------------------------------------------------


def test_sdk_has_zero_discipline_specific_constructors():
    import sci_fig.draw2d as draw2d
    import sci_fig.studio3d as studio3d

    forbidden_tokens = (
        "graphene",
        "cell",
        "chip",
        "battery",
        "catalyst",
        "perovskite",
        "lipid",
        "dna",
        "rna",
        "synapse",
        "transmon",
        "hydrogel",
        "furnace",
        "membrane",
    )
    public_symbols = list(draw2d.__all__) + list(studio3d.__all__)
    for sym in public_symbols:
        low = sym.lower()
        for tok in forbidden_tokens:
            assert tok not in low, f"Forbidden discipline-specific symbol found in public SDK: {sym}"


def test_canvas_isoprojection_sidecar_to_svg_and_pptx_e2e(tmp_path: Path):
    c = Canvas(80.0, 60.0, title="Generic Isometric Assembly", desc="Domain-agnostic vector geometry")
    iso = IsoProjection(origin=(40.0, 26.0), scale=4.0, angle_deg=30.0)

    grad_bg = c.linear_gradient(["#F4F7FA", "#DCE5EE"], x1=0.0, y1=0.0, x2=0.0, y2=1.0)
    grad_orb = c.radial_gradient([(0.0, "#FFFFFF", 0.9), (1.0, "#1B5E99", 1.0)])
    c.rect(1.0, 1.0, 78.0, 58.0, fill=grad_bg, stroke="#B8C4CF", stroke_width=0.2, rx=1.5)

    with c.layer(id="solids"):
        box_pts = iso.iso_box(c, 0.0, 0.0, 0.0, 4.0, 3.0, 1.2, fill="#1B5E99")
        hex_fp = [
            (2.0 + 1.2 * __import__("math").cos(i * __import__("math").pi / 3.0),
             1.5 + 1.2 * __import__("math").sin(i * __import__("math").pi / 3.0))
            for i in range(6)
        ]
        prism_pts = iso.iso_prism(c, hex_fp, 1.2, 1.0, fill="#C88A2E")
        cyl_pts = iso.iso_cylinder(c, 2.0, 1.5, 2.2, 0.65, 1.4, fill="#2A8FA8")

    # Exercise affine helpers, circle, polyline, path, shading
    tf = compose_transforms(translate(2.0, 1.0), rotate(15.0, 10.0, 10.0), scale(1.0))
    assert "translate(2 1)" in tf and "rotate(15 10 10)" in tf
    tp = transform_point((10.0, 0.0), rotate_deg=90.0, translate_xy=(5.0, 2.0))
    assert tp[0] == pytest.approx(5.0, abs=1e-6)
    assert tp[1] == pytest.approx(12.0, abs=1e-6)
    assert shade_hex("#2A8FA8", 0.5) != "#2A8FA8"
    assert len(iso_face_shades("#2A8FA8")) == 3

    c.circle(12.0, 12.0, 3.0, fill=grad_orb, stroke="#192E43", stroke_width=0.2)
    c.polyline([(10.0, 50.0), (25.0, 46.0), (40.0, 50.0)], stroke="#C24D2C", stroke_width=0.35)
    c.path("M 55 48 Q 62 42 70 48", stroke="#192E43", stroke_width=0.25)

    uv_top = c.mark_anchor("cylinder_top", *cyl_pts["top_center"])
    uv_prism = c.mark_anchor("prism_center", *prism_pts["top_center"])
    uv_base = c.mark_anchor("box_front", *box_pts["front_top"])
    c.mark_anchor("back_hidden", 40.0, 30.0, visibility="occluded")
    c.mark_anchor("unverified_pt", 20.0, 20.0, "unknown")

    svg_path = tmp_path / "iso_module.svg"
    save_res = c.save(svg_path, check_palette=True)
    anc_path = Path(save_res["anchors_path"])
    assert svg_path.is_file()
    assert anc_path.is_file()
    assert anc_path.name == "iso_module.anchors.json"
    assert save_res["anchor_count"] == 5
    assert "palette_audit" in save_res

    # Direct palette check delegates to sci_fig.validation.color_audit
    bad_pal = audit_palette({"a": "#CC3333", "b": "#339933"})
    assert any("CVD_" in i["code"] for i in bad_pal["issues"])

    # SVG must pass external_svg sanitizer cleanly without outlined-text false positives
    insp = inspect_and_sanitize_external_svg(svg_path, "chk_")
    assert not insp.outlined_text_detected
    assert insp.view_box == (0.0, 0.0, 80.0, 60.0)

    # Validate v1 sidecar contents
    sidecar = load_anchors_sidecar(anc_path, base_dir=tmp_path)
    assert sidecar.version == ANCHOR_SCHEMA_VERSION
    assert sidecar.space == ANCHOR_SPACE
    assert sidecar.asset == "iso_module.svg"
    assert sidecar.asset_sha256 == sha256_file(svg_path)
    assert sidecar.viewbox == (0.0, 0.0, 80.0, 60.0)
    assert sidecar.resolve("cylinder_top").uv == uv_top

    # Compose in free_canvas flow.yaml using named anchors
    flow_yaml = tmp_path / "flow.yaml"
    flow_doc = {
        "layout": "free_canvas",
        "title": "Isometric Assembly Named Anchor Flow",
        "canvas": [140.0, 80.0],
        "style": "flat",
        "font_family": "Arial",
        "steps": [
            {
                "id": "iso_panel",
                "unit": "mm",
                "x": 10.0,
                "y": 10.0,
                "w": 80.0,
                "h": 60.0,
                "anchors_file": "iso_module.anchors.json",
                "asset": {
                    "model": "plot_svg",
                    "svg_file": "iso_module.svg",
                    "plotting_tool": "sci_fig.draw2d",
                },
            }
        ],
        "overlays": [
            {
                "id": "lbl_cyl",
                "type": "elbow_callout",
                "target": {"ref": "iso_panel", "anchor": "cylinder_top"},
                "end": {"ref": "iso_panel", "anchor": "cylinder_top", "offset_mm": [22.0, -6.0]},
                "text": "Top Cylinder",
                "font_size_pt": 8.0,
                "color": "#192E43",
                "dot": True,
            },
            {
                "id": "lbl_base",
                "type": "text",
                "pos": {"ref": "iso_panel", "anchor": "box_front", "offset_mm": [0.0, 12.0]},
                "text": "Front Datum",
                "font_size_pt": 8.0,
                "color": "#192E43",
            },
            {
                "id": "arr_link",
                "type": "arrow",
                "from": {"ref": "iso_panel", "anchor": "prism_center"},
                "to": {"ref": "iso_panel", "anchor": "cylinder_top"},
                "color": "#1B5E99",
                "width_pt": 0.9,
            },
        ],
    }
    flow_yaml.write_text(yaml.safe_dump(flow_doc, sort_keys=False), encoding="utf-8")

    loaded = load_flow_spec(flow_yaml)
    ir = flow_to_ir(loaded, flow_yaml)

    # Verify exact physical mm resolution: panel rect is (10, 10, 80, 60)
    ov_by_id = {ov["id"]: ov for ov in ir["layout"]["overlays"]}
    assert ov_by_id["lbl_cyl"]["x_mm"] == pytest.approx(10.0 + uv_top[0] * 80.0, abs=1e-4)
    assert ov_by_id["lbl_cyl"]["y_mm"] == pytest.approx(10.0 + uv_top[1] * 60.0, abs=1e-4)
    assert ov_by_id["lbl_cyl"]["x2_mm"] == pytest.approx(10.0 + uv_top[0] * 80.0 + 22.0, abs=1e-4)
    assert ov_by_id["lbl_cyl"]["y2_mm"] == pytest.approx(10.0 + uv_top[1] * 60.0 - 6.0, abs=1e-4)
    assert ov_by_id["lbl_base"]["x_mm"] == pytest.approx(10.0 + uv_base[0] * 80.0, abs=1e-4)
    assert ov_by_id["lbl_base"]["y_mm"] == pytest.approx(10.0 + uv_base[1] * 60.0 + 12.0, abs=1e-4)
    assert ov_by_id["arr_link"]["x_mm"] == pytest.approx(10.0 + uv_prism[0] * 80.0, abs=1e-4)

    # Full build_flow -> SVG + PPTX + PNG + PDF + provenance + history invalidation
    out_dir = tmp_path / "build"
    res1 = build_flow(flow_yaml, out_dir, quality="preview")
    assert Path(res1["svg_path"]).is_file()
    assert Path(res1["pptx_path"]).is_file()
    assert res1["rev"] == "r001"

    saved_ir = json.loads((out_dir / "figure_ir.json").read_text(encoding="utf-8"))
    assert "anchor_sidecars" in saved_ir["provenance"]
    sha1 = saved_ir["provenance"]["anchor_sidecars"]["iso_panel"]["anchors_sha256"]

    # Mutate sidecar anchor coordinates (keeping SVG unchanged) -> snapshot/history MUST invalidate!
    mutated_payload = json.loads(anc_path.read_text(encoding="utf-8"))
    mutated_payload["anchors"]["box_front"]["uv"] = [0.75, 0.70]
    write_anchors_sidecar(anc_path, mutated_payload)

    res2 = build_flow(flow_yaml, out_dir, quality="preview")
    assert res2["rev"] == "r002", "Editing *.anchors.json must invalidate build snapshot and advance revision"
    saved_ir2 = json.loads((out_dir / "figure_ir.json").read_text(encoding="utf-8"))
    sha2 = saved_ir2["provenance"]["anchor_sidecars"]["iso_panel"]["anchors_sha256"]
    assert sha2 != sha1
    ov2 = {ov["id"]: ov for ov in saved_ir2["layout"]["overlays"]}
    assert ov2["lbl_base"]["x_mm"] == pytest.approx(10.0 + 0.75 * 80.0, abs=1e-4)

    # Revert to r001 must replay the pinned r001 sidecar cleanly
    rev_res = revert_project(out_dir, "r001", kind="flow")
    assert len(list_history(out_dir)) == 3
    reverted_ir = json.loads((out_dir / "figure_ir.json").read_text(encoding="utf-8"))
    ov_rev = {ov["id"]: ov for ov in reverted_ir["layout"]["overlays"]}
    assert ov_rev["lbl_base"]["x_mm"] == pytest.approx(10.0 + uv_base[0] * 80.0, abs=1e-4)
    assert rev_res["rev"] == "r003"


# ---------------------------------------------------------------------------
# 2. Astra's geometric counterexample & M1 transform guard
# ---------------------------------------------------------------------------


def test_astra_counterexample_200x100_fit_cover_with_anchors_raises(tmp_path: Path):
    """200x100 image in a 100x100 box with fit='cover' MUST raise rather than map u=0.30 to x=30."""
    img_path = _make_rgba_png(tmp_path / "wide_200x100.png", (200, 100))
    anc_path = tmp_path / "wide_200x100.anchors.json"
    write_anchors_sidecar(
        anc_path,
        build_anchors_payload(
            asset="wide_200x100.png",
            asset_sha256=sha256_file(img_path),
            size_px=[200, 100],
            anchors={"landmark": {"uv": [0.30, 0.50], "visibility": "visible"}},
        ),
    )

    def _make_flow(asset_overrides: dict) -> Path:
        doc = {
            "layout": "free_canvas",
            "canvas": [120.0, 120.0],
            "style": "flat",
            "steps": [
                {
                    "id": "panel",
                    "unit": "mm",
                    "x": 10.0,
                    "y": 10.0,
                    "w": 100.0,
                    "h": 100.0,
                    "anchors_file": "wide_200x100.anchors.json",
                    "asset": {
                        "model": "image",
                        "image_file": "wide_200x100.png",
                        "source_kind": "render_3d",
                        "evidence_type": "schematic",
                        **asset_overrides,
                    },
                }
            ],
            "overlays": [
                {
                    "id": "pin",
                    "type": "text",
                    "pos": {"ref": "panel", "anchor": "landmark"},
                    "text": "Landmark",
                }
            ],
        }
        p = tmp_path / "flow.yaml"
        p.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
        return p

    # Counterexample: fit='cover' MUST raise explicit ANCHOR_TRANSFORM_UNSUPPORTED
    with pytest.raises(ValueError, match="ANCHOR_TRANSFORM_UNSUPPORTED"):
        p_cover = _make_flow({"fit": "cover"})
        flow_to_ir(load_flow_spec(p_cover), p_cover)

    # All other M1-forbidden image transforms MUST raise too
    for bad_opts in (
        {"fit": "fill"},
        {"fit": "contain", "crop_uv": [0.1, 0.1, 0.9, 0.9]},
        {"fit": "contain", "auto_trim": True},
        {"fit": "contain", "remove_bg": "white"},
        {"fit": "contain", "clip": "circle"},
    ):
        with pytest.raises(ValueError, match="ANCHOR_TRANSFORM_UNSUPPORTED"):
            p_bad = _make_flow(bad_opts)
            flow_to_ir(load_flow_spec(p_bad), p_bad)

    # SVG preserve_aspect=False MUST raise
    with pytest.raises(ValueError, match="ANCHOR_TRANSFORM_UNSUPPORTED"):
        validate_step_anchor_transform("external_svg", {"preserve_aspect": False}, step_id="s1")

    # fit='contain' with no crop/trim/clip MUST succeed and place landmark on exact letterboxed rect:
    # 200x100 image inside (10, 10, 100, 100) -> fitted rect (10, 35, 100, 50)
    # u=0.30 -> x = 10 + 0.30 * 100 = 40.0 mm; v=0.50 -> y = 35 + 0.50 * 50 = 60.0 mm
    p_ok = _make_flow({"fit": "contain"})
    ir_ok = flow_to_ir(load_flow_spec(p_ok), p_ok)
    ov = ir_ok["layout"]["overlays"][0]
    assert ov["x_mm"] == pytest.approx(40.0, abs=1e-4)
    assert ov["y_mm"] == pytest.approx(60.0, abs=1e-4)


# ---------------------------------------------------------------------------
# 3. Strict validation: hash mismatch, unknown anchor, visibility, path escape, XOR
# ---------------------------------------------------------------------------


def test_anchor_sidecar_strict_validation_and_visibility(tmp_path: Path):
    img = _make_rgba_png(tmp_path / "panel.png", (100, 100))
    sha = sha256_file(img)
    anc = tmp_path / "panel.anchors.json"
    write_anchors_sidecar(
        anc,
        build_anchors_payload(
            asset="panel.png",
            asset_sha256=sha,
            size_px=[100, 100],
            anchors={
                "vis": {"uv": [0.25, 0.50], "visibility": "visible"},
                "occ": {"uv": [0.60, 0.40], "visibility": "occluded"},
                "unk": {"uv": [0.80, 0.20], "visibility": "unknown"},
            },
        ),
    )

    # Visibility semantics
    sidecar = load_anchors_sidecar(anc, base_dir=tmp_path)
    r_vis = sidecar.resolve("vis")
    assert r_vis.visibility == "visible" and r_vis.warning is None

    r_unk = sidecar.resolve("unk")
    assert r_unk.visibility == "unknown" and r_unk.warning is not None

    with pytest.raises(ValueError, match="ANCHOR_OCCLUDED"):
        sidecar.resolve("occ")
    r_occ_ok = sidecar.resolve("occ", allow_occluded=True)
    assert r_occ_ok.visibility == "occluded" and r_occ_ok.uv == (0.60, 0.40)

    # Unknown anchor name
    with pytest.raises(ValueError, match="ANCHOR_NOT_FOUND"):
        sidecar.resolve("nonexistent_site")

    # Hash mismatch after modifying image bytes
    _make_rgba_png(img, (100, 100), fg_box=(10, 10, 90, 90))
    with pytest.raises(ValueError, match="ANCHOR_HASH_MISMATCH"):
        load_anchors_sidecar(anc, base_dir=tmp_path)

    # Duplicate keys rejected
    dup_file = tmp_path / "dup.anchors.json"
    dup_file.write_text(
        '{"version":1,"asset":"panel.png","asset_sha256":"' + sha256_file(img) + '",'
        '"space":"asset_uv_top_left","size_px":[100,100],'
        '"anchors":{"a":{"uv":[0.2,0.3],"visibility":"visible"},"a":{"uv":[0.4,0.5],"visibility":"visible"}}}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="ANCHOR_DUPLICATE_KEY"):
        load_anchors_sidecar(dup_file, base_dir=tmp_path)

    # Out-of-[0,1] UV and NaN UV rejected
    for raw_uv, expected_code in (("[1.2, 0.5]", "ANCHOR_INVALID_UV"), ("[-0.1, 0.5]", "ANCHOR_INVALID_UV"), ("[NaN, 0.5]", "ANCHOR_NON_FINITE")):
        bad_uv = tmp_path / "bad_uv.anchors.json"
        bad_uv.write_text(
            '{"version":1,"asset":"panel.png","asset_sha256":"' + sha256_file(img) + '",'
            '"space":"asset_uv_top_left","size_px":[100,100],'
            f'"anchors":{{"a":{{"uv":{raw_uv},"visibility":"visible"}}}}}}',
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match=expected_code):
            load_anchors_sidecar(bad_uv, base_dir=tmp_path)

    # Unsupported version & space rejected
    bad_ver = tmp_path / "bad_ver.anchors.json"
    bad_ver.write_text(
        json.dumps(
            {
                "version": 2,
                "asset": "panel.png",
                "asset_sha256": sha256_file(img),
                "space": ANCHOR_SPACE,
                "size_px": [100, 100],
                "anchors": {},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="ANCHOR_UNSUPPORTED_VERSION"):
        load_anchors_sidecar(bad_ver, base_dir=tmp_path)

    bad_space = tmp_path / "bad_space.anchors.json"
    bad_space.write_text(
        json.dumps(
            {
                "version": 1,
                "asset": "panel.png",
                "asset_sha256": sha256_file(img),
                "space": "pixel_bottom_left",
                "size_px": [100, 100],
                "anchors": {},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="ANCHOR_UNSUPPORTED_SPACE"):
        load_anchors_sidecar(bad_space, base_dir=tmp_path)

    # Path escape rejections
    ws = tmp_path / "workspace"
    ws.mkdir()
    outside = tmp_path / "secret.anchors.json"
    outside.write_text("{}", encoding="utf-8")
    for escaped in (
        "../secret.anchors.json",
        str(outside),
        r"\\server\share\a.anchors.json",
        "C:rel.anchors.json",
    ):
        with pytest.raises(ValueError, match="ANCHOR_PATH_ESCAPE"):
            resolve_anchors_path(escaped, ws)

    # Escaping asset field inside sidecar rejected
    esc_asset = ws / "esc.anchors.json"
    esc_asset.write_text(
        json.dumps(
            {
                "version": 1,
                "asset": "../panel.png",
                "asset_sha256": sha256_file(img),
                "space": ANCHOR_SPACE,
                "size_px": [100, 100],
                "anchors": {},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="ANCHOR_PATH_ESCAPE"):
        load_anchors_sidecar(esc_asset, base_dir=ws)


def test_flow_specs_enforces_anchor_xor_at_and_occluded_opt_in(tmp_path: Path):
    img = _make_rgba_png(tmp_path / "p.png", (100, 100))
    anc = tmp_path / "p.anchors.json"
    write_anchors_sidecar(
        anc,
        build_anchors_payload(
            asset="p.png",
            asset_sha256=sha256_file(img),
            size_px=[100, 100],
            anchors={
                "vis": {"uv": [0.25, 0.5], "visibility": "visible"},
                "occ": {"uv": [0.5, 0.5], "visibility": "occluded"},
                "unk": {"uv": [0.7, 0.3], "visibility": "unknown"},
            },
        ),
    )

    def _write_flow(overlay_pos: dict) -> Path:
        p = tmp_path / "flow.yaml"
        p.write_text(
            yaml.safe_dump(
                {
                    "layout": "free_canvas",
                    "canvas": [100.0, 100.0],
                    "style": "flat",
                    "steps": [
                        {
                            "id": "p1",
                            "unit": "mm",
                            "x": 10.0,
                            "y": 10.0,
                            "w": 80.0,
                            "h": 80.0,
                            "anchors_file": "p.anchors.json",
                            "asset": {"model": "image", "image_file": "p.png", "fit": "contain"},
                        }
                    ],
                    "overlays": [{"id": "t1", "type": "text", "pos": overlay_pos, "text": "Hi"}],
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        return p

    # Both `anchor` and `at` -> MUST fail
    with pytest.raises(ValueError, match="mutually exclusive"):
        load_flow_spec(_write_flow({"ref": "p1", "anchor": "vis", "at": [0.25, 0.5]}))

    # Neither `anchor` nor `at` -> MUST fail
    with pytest.raises(ValueError, match="mutually exclusive"):
        load_flow_spec(_write_flow({"ref": "p1"}))

    # Occluded anchor blocked by default in flow_to_ir
    p_occ = _write_flow({"ref": "p1", "anchor": "occ"})
    with pytest.raises(ValueError, match="ANCHOR_OCCLUDED"):
        flow_to_ir(load_flow_spec(p_occ), p_occ)

    # Occluded anchor explicitly allowed with allow_occluded: true
    p_occ_ok = _write_flow({"ref": "p1", "anchor": "occ", "allow_occluded": True})
    ir_occ = flow_to_ir(load_flow_spec(p_occ_ok), p_occ_ok)
    assert ir_occ["layout"]["overlays"][0]["x_mm"] == pytest.approx(50.0, abs=1e-4)

    # Unknown visibility resolves cleanly
    p_unk = _write_flow({"ref": "p1", "anchor": "unk"})
    ir_unk = flow_to_ir(load_flow_spec(p_unk), p_unk)
    assert ir_unk["layout"]["overlays"][0]["x_mm"] == pytest.approx(10.0 + 0.7 * 80.0, abs=1e-4)


# ---------------------------------------------------------------------------
# 4. Blender-side import isolation (no PIL / no bpy at top-level) & studio3d
# ---------------------------------------------------------------------------


def test_blender_side_import_isolation_without_pil_or_bpy():
    """Blocking PIL and bpy in sys.modules MUST allow clean imports of studio_rig, studio3d, and anchors."""
    repo_root = str(Path(__file__).resolve().parents[1])
    code = (
        "import sys\n"
        "sys.modules['PIL'] = None\n"
        "sys.modules['PIL.Image'] = None\n"
        "sys.modules['bpy'] = None\n"
        "import sci_fig.anchors as a\n"
        "import sci_fig.backends.studio_rig as sr\n"
        "import sci_fig.studio3d as s3d\n"
        "assert 'PIL' in sys.modules and sys.modules['PIL'] is None\n"
        "assert 'bpy' in sys.modules and sys.modules['bpy'] is None\n"
        "assert hasattr(sr, 'setup_journal_studio_scene')\n"
        "assert hasattr(s3d, 'setup_studio') and hasattr(s3d, 'fit_camera') and hasattr(s3d, 'project_anchors')\n"
        "assert a.ANCHOR_SCHEMA_VERSION == 1\n"
        "print('ISOLATION_OK')\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = repo_root
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Isolation import failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert "ISOLATION_OK" in proc.stdout


def test_project_anchors_raycast_and_unknown_visibility_with_mock_blender(tmp_path: Path):
    png_path = _make_rgba_png(tmp_path / "scene.png", (400, 200))
    out_json = tmp_path / "scene.anchors.json"

    class _Vec:
        def __init__(self, coords):
            self.x, self.y, self.z = float(coords[0]), float(coords[1]), float(coords[2])

        def __sub__(self, other):
            return _Vec((self.x - other.x, self.y - other.y, self.z - other.z))

        def __mul__(self, s):
            return _Vec((self.x * s, self.y * s, self.z * s))

        def dot(self, other):
            return self.x * other.x + self.y * other.y + self.z * other.z

        @property
        def length(self):
            return (self.x ** 2 + self.y ** 2 + self.z ** 2) ** 0.5

        def normalized(self):
            l = self.length or 1.0
            return _Vec((self.x / l, self.y / l, self.z / l))

    class _Mat:
        def __init__(self, t):
            self.translation = _Vec(t)

        def to_3x3(self):
            return self

        def __matmul__(self, v):
            # Camera faces +Y in this mock (maps (0, 0, -1) -> (0, 1, 0))
            return _Vec((0.0, 1.0, 0.0))

    class _Obj:
        def __init__(self, name, pos):
            self.name = name
            self.matrix_world = _Mat(pos)

    cam_obj = _Obj("Cam", (0.0, -5.0, 0.0))
    cam_obj.data = types.SimpleNamespace(type="ORTHO", clip_start=0.05)

    front_obj = _Obj("FrontTarget", (0.0, 0.0, 0.0))
    blocker_obj = _Obj("OccludingWall", (0.0, -1.0, 0.0))

    class _Scene:
        render = types.SimpleNamespace(resolution_x=400, resolution_y=200, resolution_percentage=100)

        def ray_cast(self, depsgraph, origin, direction, distance=100.0):
            # For point at y=0 -> hits front_obj itself (visible)
            # For point at y=2 -> hits blocker_obj at y=-1 (occluded!)
            # For point at x=1 -> misses everything (visible)
            if origin.x > 0.5:
                return (False, _Vec((0, 0, 0)), _Vec((0, 0, 1)), 0, None, None)
            if distance > 5.5:
                return (True, _Vec((0.0, -1.0, 0.0)), _Vec((0, -1, 0)), 0, blocker_obj, None)
            return (True, _Vec((0.0, -0.2, 0.0)), _Vec((0, -1, 0)), 0, front_obj, None)

    fake_bpy = types.SimpleNamespace(context=types.SimpleNamespace(evaluated_depsgraph_get=lambda: object()))
    fake_mathutils = types.SimpleNamespace(Vector=_Vec)

    def _w2c(scene, cam, pt):
        return _Vec((0.25 + 0.25 * pt.x, 0.75 - 0.1 * pt.y, pt.y + 5.0))

    fake_bpy_extras = types.ModuleType("bpy_extras")
    fake_obj_utils = types.ModuleType("bpy_extras.object_utils")
    fake_obj_utils.world_to_camera_view = _w2c

    with mock.patch.dict(
        sys.modules,
        {
            "bpy": fake_bpy,
            "mathutils": fake_mathutils,
            "bpy_extras": fake_bpy_extras,
            "bpy_extras.object_utils": fake_obj_utils,
        },
    ):
        payload = project_anchors(
            cam_obj,
            _Scene(),
            {"front_obj": front_obj, "open_pt": (1.0, 0.0, 0.0), "behind_wall": (0.0, 2.0, 0.0)},
            asset_path=png_path,
            out_json=out_json,
            raycast=True,
        )
        assert payload["anchors"]["front_obj"]["visibility"] == "visible"
        assert payload["anchors"]["open_pt"]["visibility"] == "visible"
        assert payload["anchors"]["behind_wall"]["visibility"] == "occluded"
        assert payload["size_px"] == [400, 200]
        assert payload["asset_sha256"] == sha256_file(png_path)

        # raycast=False MUST mark visibility='unknown'
        payload_no_ray = project_anchors(
            cam_obj,
            _Scene(),
            {"behind_wall": (0.0, 2.0, 0.0)},
            asset_path=png_path,
            raycast=False,
        )
        assert payload_no_ray["anchors"]["behind_wall"]["visibility"] == "unknown"


def test_run_blender_script_tight_crop_uv_remap_and_pythonpath_injection(tmp_path: Path):
    """Simulate a `bpy` runtime via sys.executable to verify PYTHONPATH injection + host-side tight-crop/UV remap."""
    script = tmp_path / "stub_render.py"
    # Script renders an RGBA PNG with transparent margins and writes uncropped v1 anchors
    # WITHOUT importing PIL inside the script (proving Blender-side PIL independence).
    script.write_text(
        "import json, pathlib, sys\n"
        "import sci_fig.studio3d as s3d\n"
        "from sci_fig.anchors import build_anchors_payload, write_anchors_sidecar\n"
        "out_png = pathlib.Path('render.png')\n"
        "anc_path = pathlib.Path('render.anchors.json')\n"
        "# Minimal uncompressed 100x100 PNG written by host fixture pre-seeded or via zlib\n"
        "import struct, zlib\n"
        "w, h = 100, 100\n"
        "rows = []\n"
        "for y in range(h):\n"
        "    row = bytearray([0])\n"
        "    for x in range(w):\n"
        "        if 20 <= x < 80 and 30 <= y < 70:\n"
        "            row.extend([40, 120, 180, 255])\n"
        "        else:\n"
        "            row.extend([0, 0, 0, 0])\n"
        "    rows.append(bytes(row))\n"
        "raw = b''.join(rows)\n"
        "def chunk(tag, data):\n"
        "    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)\n"
        "png_bytes = b'\\x89PNG\\r\\n\\x1a\\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')\n"
        "out_png.write_bytes(png_bytes)\n"
        "payload = build_anchors_payload(\n"
        "    asset='render.png',\n"
        "    asset_sha256='0' * 64,\n"
        "    size_px=[100, 100],\n"
        "    anchors={'center': {'uv': [0.50, 0.50], 'visibility': 'visible'}, 'corner': {'uv': [0.20, 0.30], 'visibility': 'visible'}},\n"
        ")\n"
        "write_anchors_sidecar(anc_path, payload)\n",
        encoding="utf-8",
    )

    with mock.patch("sci_fig.backends.capabilities.select_cycles_runtime", return_value=("bpy", Path(sys.executable))):
        res = run_blender_script(
            script,
            work_dir=tmp_path,
            out_png="render.png",
            anchors_out="render.anchors.json",
            tight_crop=True,
            pad_px=0,
        )

    assert res["ok"] is True
    assert res["crop"] is not None
    assert res["crop"]["orig_size"] == [100, 100]
    assert res["crop"]["crop_box"] == [20, 30, 80, 70]
    assert res["crop"]["new_size"] == [60, 40]

    sidecar = load_anchors_sidecar(tmp_path / "render.anchors.json", base_dir=tmp_path)
    assert sidecar.size_px == (60, 40)
    assert sidecar.asset_sha256 == sha256_file(tmp_path / "render.png")
    # Center (50, 50) in [20..80, 30..70] -> (30/60, 20/40) = (0.5, 0.5)
    assert sidecar.resolve("center").uv == pytest.approx((0.5, 0.5), abs=1e-4)
    # Corner (20, 30) in [20..80, 30..70] -> (0/60, 0/40) = (0.0, 0.0)
    assert sidecar.resolve("corner").uv == pytest.approx((0.0, 0.0), abs=1e-4)


def test_run_blender_script_missing_blender_raises_structured_diagnostic(tmp_path: Path):
    script = tmp_path / "scene.py"
    script.write_text("print('hi')\n", encoding="utf-8")

    with mock.patch("sci_fig.backends.capabilities.select_cycles_runtime", return_value=None):
        with pytest.raises(BackendUnavailableError) as exc_info:
            run_blender_script(script, work_dir=tmp_path, out_png="out.png")

    err = exc_info.value
    assert isinstance(err, RuntimeError)
    assert err.code == "BACKEND_UNAVAILABLE"
    assert "BACKEND_UNAVAILABLE" in str(err)
    assert "install-runtime bpy" in str(err)
    assert err.diagnostic["silent_downgrade"] is False
    assert err.diagnostic["fallback_requires_user_consent"] is True


def test_run_blender_script_blender_exe_flags_and_env_injection(tmp_path: Path):
    script = tmp_path / "scene.py"
    script.write_text("print('ok')\n", encoding="utf-8")
    captured: dict = {}

    def _fake_run(cmd, *, cwd, env, capture_output, text, encoding, errors, timeout, check):
        captured["cmd"] = list(cmd)
        captured["env"] = dict(env)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    with (
        mock.patch("sci_fig.backends.capabilities.select_cycles_runtime", return_value=("blender_exe", Path("blender"))),
        mock.patch("sci_fig.studio3d.subprocess.run", side_effect=_fake_run),
    ):
        res = run_blender_script(script, work_dir=tmp_path, extra_args=("--samples", "32"))

    assert res["ok"] is True
    assert res["runtime"] == "blender_exe"
    cmd = captured["cmd"]
    assert "--background" in cmd
    assert "--factory-startup" in cmd
    assert "--python-exit-code" in cmd
    assert "--python-expr" in cmd
    assert cmd.index("--python-expr") < cmd.index("--python")
    assert cmd[-3:] == ["--", "--samples", "32"]
    pkg_root = str(Path(__file__).resolve().parents[1])
    assert captured["env"]["SCI_FIG_PKG_ROOT"] == pkg_root
    assert captured["env"]["PYTHONPATH"].startswith(pkg_root)


# ---------------------------------------------------------------------------
# 5. pptx_bridge.sync_from_pptx preserves {ref, anchor} and writes offset_mm
# ---------------------------------------------------------------------------


def test_sync_from_pptx_preserves_named_anchor_and_updates_offset_mm(tmp_path: Path):
    img = _make_rgba_png(tmp_path / "device.png", (400, 300))
    anc = tmp_path / "device.anchors.json"
    write_anchors_sidecar(
        anc,
        build_anchors_payload(
            asset="device.png",
            asset_sha256=sha256_file(img),
            size_px=[400, 300],
            anchors={
                "core": {"uv": [0.50, 0.50], "visibility": "visible"},
                "port": {"uv": [0.75, 0.25], "visibility": "visible"},
            },
        ),
    )

    flow_yaml = tmp_path / "flow.yaml"
    flow_yaml.write_text(
        "# Manuscript Figure 1 comment\n"
        "layout: free_canvas\n"
        "canvas: [160.0, 100.0]\n"
        "style: flat\n"
        "font_family: Arial\n"
        "steps:\n"
        "  - id: dev\n"
        "    unit: mm\n"
        "    x: 10.0\n"
        "    y: 10.0\n"
        "    w: 80.0\n"
        "    h: 60.0\n"
        "    anchors_file: device.anchors.json\n"
        "    asset:\n"
        "      model: image\n"
        "      image_file: device.png\n"
        "      fit: contain\n"
        "overlays:\n"
        "  - id: lbl_core  # anchored text label\n"
        "    type: text\n"
        "    pos: {ref: dev, anchor: core, offset_mm: [2.0, -3.0]}\n"
        "    text: Core Region\n"
        "    font_size_pt: 9.0\n"
        "    color: '#192E43'\n"
        "  - id: callout_port\n"
        "    type: elbow_callout\n"
        "    target: {ref: dev, anchor: port}\n"
        "    end: {ref: dev, anchor: port, offset_mm: [25.0, -2.0]}\n"
        "    text: Output Port\n"
        "    font_size_pt: 8.5\n"
        "    color: '#192E43'\n"
        "  - id: link_arrow\n"
        "    type: arrow\n"
        "    from: {ref: dev, anchor: core}\n"
        "    to: {ref: dev, anchor: port}\n"
        "    color: '#1B5E99'\n"
        "    width_pt: 1.0\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "build"
    res1 = build_flow(flow_yaml, out_dir, quality="preview")
    pptx_path = Path(res1["pptx_path"])

    # Move anchored text by (+6.0, +4.0) mm, elbow_callout end by (+5.0, -3.0) mm, and arrow by (+3.0, +2.0) mm
    prs = Presentation(str(pptx_path))
    slide = prs.slides[0]
    found_lbl = False
    found_callout = False
    found_arrow = False
    for sh in slide.shapes:
        if sh.name == "lbl_core":
            sh.left += int(round(Mm(6.0)))
            sh.top += int(round(Mm(4.0)))
            found_lbl = True
        elif sh.name == "callout_port_text":
            sh.left += int(round(Mm(5.0)))
            sh.top -= int(round(Mm(3.0)))
            found_callout = True
        elif sh.name == "link_arrow":
            sh.left += int(round(Mm(3.0)))
            sh.top += int(round(Mm(2.0)))
            found_arrow = True
    assert found_lbl and found_callout and found_arrow

    edited_pptx = tmp_path / "edited.pptx"
    prs.save(str(edited_pptx))

    sync_res = sync_from_pptx(edited_pptx, flow_yaml, backup=True)
    assert set(sync_res["updated_overlays"]) == {"lbl_core", "callout_port", "link_arrow"}

    # Verify YAML preserved comments AND kept {ref, anchor} binding with updated offset_mm!
    synced_text = flow_yaml.read_text(encoding="utf-8")
    assert "# Manuscript Figure 1 comment" in synced_text
    assert "# anchored text label" in synced_text

    reloaded = load_flow_spec(flow_yaml)
    ov_lbl = reloaded["overlays"][0]
    assert isinstance(ov_lbl["pos"], dict), "sync_from_pptx must preserve {ref, anchor} mapping instead of [x, y]"
    assert ov_lbl["pos"]["ref"] == "dev"
    assert ov_lbl["pos"]["anchor"] == "core"
    assert "at" not in ov_lbl["pos"]
    assert ov_lbl["pos"]["offset_mm"][0] == pytest.approx(8.0, abs=0.15)
    assert ov_lbl["pos"]["offset_mm"][1] == pytest.approx(1.0, abs=0.15)

    ov_co = reloaded["overlays"][1]
    assert ov_co["target"] == {"ref": "dev", "anchor": "port"}
    assert isinstance(ov_co["end"], dict)
    assert ov_co["end"]["ref"] == "dev"
    assert ov_co["end"]["anchor"] == "port"
    assert ov_co["end"]["offset_mm"][0] == pytest.approx(30.0, abs=0.15)
    assert ov_co["end"]["offset_mm"][1] == pytest.approx(-5.0, abs=0.15)

    ov_arr = reloaded["overlays"][2]
    assert isinstance(ov_arr["from"], dict) and ov_arr["from"]["anchor"] == "core"
    assert isinstance(ov_arr["to"], dict) and ov_arr["to"]["anchor"] == "port"
    assert ov_arr["from"]["offset_mm"] == pytest.approx([3.0, 2.0], abs=0.15)
    assert ov_arr["to"]["offset_mm"] == pytest.approx([3.0, 2.0], abs=0.15)

    # Rebuild and re-sync unedited rebuilt PPTX -> zero drift!
    res2 = build_flow(flow_yaml, out_dir, quality="preview")
    noop_sync = sync_from_pptx(Path(res2["pptx_path"]), flow_yaml, backup=False)
    assert noop_sync["updated_overlays"] == []
    assert noop_sync["changes"] == []


def test_draw2d_save_validates_temp_before_atomic_write(tmp_path: Path):
    """Failed SVG validation must never leave an unverified SVG or clobber a prior valid SVG."""
    bad = Canvas(40.0, 30.0)
    # Inject a disallowed <script> element so external_svg sanitizer fails
    bad.add("script", id="evil_js")

    fresh_target = tmp_path / "never_written.svg"
    with pytest.raises(Exception):
        bad.save(fresh_target, validate_svg=True)
    assert not fresh_target.exists(), "Failed validation must not create target SVG"
    assert not list(tmp_path.glob("*.svg.tmp")), "Temp validation file must be cleaned up"

    # Existing valid SVG must stay byte-for-byte intact if an overwrite fails validation
    good = Canvas(40.0, 30.0)
    good.rect(2.0, 2.0, 36.0, 26.0, fill="#0072B2", stroke="#222222", stroke_width=0.3)
    existing_target = tmp_path / "existing.svg"
    good.save(existing_target, validate_svg=True)
    orig_bytes = existing_target.read_bytes()

    with pytest.raises(Exception):
        bad.save(existing_target, validate_svg=True)
    assert existing_target.read_bytes() == orig_bytes, "Failed validation must preserve existing valid SVG"
    assert not list(tmp_path.glob("*.svg.tmp")), "Temp validation file must be cleaned up"
