"""Phase 41B tests: non-destructive image prep, evidence-tier guard, text residue, mesh shoot, and layout skeleton."""
from __future__ import annotations

import hashlib
import json
import shutil
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import numpy as np
import trimesh
import yaml
from PIL import Image, ImageDraw, ImageFont

from sci_fig.asset_specs import asset_to_ir
from sci_fig.backends.image_prep import (
    apply_image_prep,
    auto_trim_image,
    detect_text_residue,
    match_exposure_image,
    remove_background_floodfill,
)
from sci_fig.backends.mesh_shoot import DEFAULT_STUDIO_VIEWS, shoot_external_mesh
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.open_canvas import Picture
from sci_fig.design.reference_analyzer import (
    analyze_reference_image,
    extract_layout_skeleton,
    write_layout_skeleton_yaml,
)
from sci_fig.flow_specs import flow_to_ir, load_flow_spec
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.external_review import review_external_figure


def _make_diagram_with_cavity(bg_rgb: tuple[int, int, int] = (255, 255, 255)) -> Image.Image:
    """Create a 200x160 diagram with uniform outer margin, colored ring wall, and enclosed white cavity."""
    arr = np.zeros((160, 200, 3), dtype=np.uint8)
    arr[:, :] = bg_rgb
    # Outer solid colored box (margins: left=40, right=40, top=30, bottom=30 -> 120x100 foreground)
    arr[30:130, 40:160] = (42, 108, 152)
    # Enclosed pure-white cavity inside the diagram (must NEVER be erased by remove_bg!)
    arr[55:105, 70:130] = (255, 255, 255)
    return Image.fromarray(arr, mode="RGB")


def _make_smooth_sphere_render(size: int = 512) -> Image.Image:
    """Render a smooth shaded 3D-like sphere on clean white backdrop (zero text)."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    cx = cy = size * 0.5
    rad = size * 0.32
    dx, dy = (xx - cx) / rad, (yy - cy) / rad
    r2 = dx * dx + dy * dy
    inside = r2 <= 1.0
    nz = np.sqrt(np.clip(1.0 - r2, 0.0, 1.0))
    lambert = np.clip(-0.42 * dx - 0.44 * dy + 0.79 * nz, 0.0, 1.0)
    spec = np.clip((-0.24 * dx - 0.25 * dy + 0.94 * nz), 0.0, 1.0) ** 28
    arr = np.full((size, size, 3), 255, dtype=np.uint8)
    shade = 0.22 + 0.78 * lambert
    arr[inside, 0] = np.clip(shade[inside] * 64 + spec[inside] * 140, 0, 255).astype(np.uint8)
    arr[inside, 1] = np.clip(shade[inside] * 132 + spec[inside] * 140, 0, 255).astype(np.uint8)
    arr[inside, 2] = np.clip(shade[inside] * 188 + spec[inside] * 140, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGB")


def _make_text_banner_image() -> Image.Image:
    """Create a synthetic raster image with clear baked-in horizontal text lines."""
    im = Image.new("RGB", (640, 320), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 26)
    except OSError:
        font = ImageFont.load_default()
    draw.text((40, 60), "Baked Raster Label CO2 Reduction", fill=(20, 28, 42), font=font)
    draw.text((40, 145), "Pseudo Text Residue Warning Test", fill=(24, 34, 48), font=font)
    return im


def _make_three_panel_layout_image() -> Image.Image:
    """Create a clean synthetic 3-panel scientific layout (left hero + 2 stacked right panels)."""
    im = Image.new("RGB", (1200, 800), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    # Panel A: left hero
    draw.rectangle((45, 50, 560, 745), fill=(36, 112, 168), outline=(22, 68, 108), width=4)
    draw.ellipse((140, 220, 460, 540), fill=(230, 159, 0))
    # Panel B: top-right
    draw.rectangle((630, 50, 1155, 365), fill=(0, 158, 115), outline=(14, 96, 72), width=4)
    # Panel C: bottom-right
    draw.rectangle((630, 430, 1155, 745), fill=(213, 94, 0), outline=(136, 58, 0), width=4)
    return im


class Phase41BAssetsAndSkeleton(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / "build" / ("phase41b-" + uuid.uuid4().hex)
        self.root.mkdir(parents=True)
        self.out = self.root / "project"

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_remove_bg_preserves_enclosed_white_cavity_white_and_edge(self):
        for mode, bg in (("white", (255, 255, 255)), ("edge", (236, 241, 246))):
            with self.subTest(mode=mode):
                src = _make_diagram_with_cavity(bg_rgb=bg)
                cleaned = remove_background_floodfill(src, mode=mode, tolerance=24.0)
                self.assertEqual(cleaned.mode, "RGBA")
                arr = np.asarray(cleaned)
                # Exterior corners and margins must be fully transparent (alpha=0)
                self.assertEqual(int(arr[2, 2, 3]), 0)
                self.assertEqual(int(arr[155, 195, 3]), 0)
                self.assertEqual(int(arr[10, 100, 3]), 0)
                # Solid diagram interior stays fully opaque
                self.assertEqual(int(arr[40, 55, 3]), 255)
                # Enclosed interior white cavity MUST stay fully opaque (alpha=255) and white!
                self.assertEqual(int(arr[80, 100, 3]), 255)
                self.assertEqual(tuple(arr[80, 100, :3].tolist()), (255, 255, 255))

    def test_auto_trim_and_match_exposure_nondestructive(self):
        src = _make_diagram_with_cavity((255, 255, 255))
        for pad in (0, 2, 10):
            with self.subTest(pad_px=pad):
                trimmed = auto_trim_image(src, pad_px=pad)
                # Original foreground is 120x100; trimmed should be (120 + 2*pad) x (100 + 2*pad)
                self.assertEqual(trimmed.size, (120 + 2 * pad, 100 + 2 * pad))

        # Dark low-contrast render normalized gently by match_exposure without clipping
        yy, xx = np.mgrid[0:128, 0:128].astype(np.float32)
        dark = np.zeros((128, 128, 4), dtype=np.uint8)
        mask = (xx - 64) ** 2 + (yy - 64) ** 2 <= 42 ** 2
        grad = (25 + 45 * (xx / 128.0)).astype(np.uint8)
        dark[mask, 0] = grad[mask]
        dark[mask, 1] = np.clip(grad[mask] + 8, 0, 255)
        dark[mask, 2] = np.clip(grad[mask] + 16, 0, 255)
        dark[mask, 3] = 255
        dark_im = Image.fromarray(dark, "RGBA")
        normed = match_exposure_image(dark_im, mode="auto")
        norm_arr = np.asarray(normed)
        self.assertGreater(float(norm_arr[mask, :3].mean()), float(dark[mask, :3].mean()))
        # Alpha channel strictly untouched
        np.testing.assert_array_equal(norm_arr[:, :, 3], dark[:, :, 3])
        self.assertLess(int(norm_arr[mask, :3].max()), 255)

        # End-to-end schematic compilation leaves source disk image byte-identical
        diag_path = self.root / "diagram.png"
        src.save(diag_path)
        orig_bytes = diag_path.read_bytes()
        flow_path = self.root / "flow.yaml"
        flow = {
            "layout": "free_canvas",
            "canvas": [120, 80],
            "style": "flat",
            "steps": [
                {
                    "id": "diag",
                    "x": 10,
                    "y": 10,
                    "w": 100,
                    "h": 60,
                    "unit": "mm",
                    "asset": {
                        "model": "image",
                        "image_file": "diagram.png",
                        "source_kind": "external_figure",
                        "evidence_type": "schematic",
                        "remove_bg": "white",
                        "bg_tolerance": 24,
                        "auto_trim": True,
                        "pad_px": 4,
                        "match_exposure": "auto",
                    },
                }
            ],
        }
        flow_path.write_text(yaml.safe_dump(flow), encoding="utf-8")
        ir = flow_to_ir(load_flow_spec(flow_path), flow_path, data_dir=self.out)
        self.assertEqual(validate_ir_v1(ir, self.out), [])
        compile_figure_v1(ir, self.out, backend_tag="vector2d", base_dir=self.out)
        self.assertEqual(diag_path.read_bytes(), orig_bytes)
        self.assertTrue((self.out / "figure_editable.svg").is_file())
        self.assertTrue((self.out / "figure_editable.pptx").is_file())

    def test_data_derived_pixel_mutation_blocked_in_validator_and_picture(self):
        photo_path = self.root / "microscopy.png"
        _make_diagram_with_cavity((255, 255, 255)).save(photo_path)
        spec_path = self.root / "photo.yaml"

        base_ir = asset_to_ir(
            {"model": "photo", "image_file": "microscopy.png", "source_kind": "microscope"},
            spec_path,
            data_dir=self.out,
        )
        for bad_opts in (
            {"remove_bg": "white"},
            {"remove_bg": "edge"},
            {"auto_trim": True},
            {"match_exposure": "auto"},
        ):
            with self.subTest(bad_opts=bad_opts):
                # Early guard at AssetSpec lowering blocks data_derived pixel mutation immediately
                with self.assertRaisesRegex(ValueError, "DATA_DERIVED_PIXEL_MUTATION_BLOCKED"):
                    asset_to_ir(
                        {"model": "photo", "image_file": "microscopy.png", "source_kind": "microscope", **bad_opts},
                        spec_path,
                        data_dir=self.out,
                    )
                # Defense-in-depth: validator, Picture, and apply_image_prep also block mutated IR
                import copy

                ir = copy.deepcopy(base_ir)
                ir["geometry_nodes"][0]["params"].update(bad_opts)
                errs = validate_ir_v1(ir, self.out)
                self.assertTrue(
                    any("DATA_DERIVED_PIXEL_MUTATION_BLOCKED" in e for e in errs),
                    f"Expected DATA_DERIVED_PIXEL_MUTATION_BLOCKED in validator errors, got {errs}",
                )
                params = ir["geometry_nodes"][0]["params"]
                with self.assertRaisesRegex(ValueError, "DATA_DERIVED_PIXEL_MUTATION_BLOCKED"):
                    Picture(params, self.out, (0.0, 0.0, 80.0, 60.0), "image_s1", "data_derived")
                with Image.open(photo_path) as opened_im:
                    with self.assertRaisesRegex(ValueError, "DATA_DERIVED_PIXEL_MUTATION_BLOCKED"):
                        apply_image_prep(opened_im, params, evidence_type="data_derived")

        # Explicit crop_uv WITHOUT pixel mutation remains permitted for data_derived!
        ir_ok = asset_to_ir(
            {"model": "photo", "image_file": "microscopy.png", "source_kind": "microscope", "crop_uv": [0.1, 0.1, 0.9, 0.9]},
            spec_path,
            data_dir=self.out,
        )
        self.assertEqual(validate_ir_v1(ir_ok, self.out), [])
        pic = Picture(ir_ok["geometry_nodes"][0]["params"], self.out, (0.0, 0.0, 80.0, 60.0), "image_ok", "data_derived")
        self.assertGreater(len(pic.png), 0)

        # Schema range validation rejects invalid preprocessing params
        ir_bad_schema = asset_to_ir(
            {"model": "image", "image_file": "microscopy.png", "remove_bg": "white", "bg_tolerance": 500},
            spec_path,
            data_dir=self.out,
        )
        self.assertTrue(any("SCHEMA" in e for e in validate_ir_v1(ir_bad_schema, self.out)))

        # Zero behavioral change when no preprocessing option is active: raw PNG bytes preserved verbatim
        ir_raw = asset_to_ir({"model": "image", "image_file": "microscopy.png"}, spec_path, data_dir=self.out)
        pic_raw = Picture(ir_raw["geometry_nodes"][0]["params"], self.out, (0.0, 0.0, 80.0, 60.0), "image_raw", "schematic")
        self.assertEqual(pic_raw.png, photo_path.read_bytes())

    def test_detect_text_residue_banner_vs_clean_sphere_and_external_review(self):
        banner_im = _make_text_banner_image()
        sphere_im = _make_smooth_sphere_render(512)

        res_banner = detect_text_residue(banner_im)
        res_sphere = detect_text_residue(sphere_im)

        self.assertTrue(res_banner["suspected"], res_banner)
        self.assertGreaterEqual(len(res_banner["regions"]), 1)
        for reg in res_banner["regions"]:
            u0, v0, u1, v1 = reg["bbox_uv"]
            self.assertTrue(0.0 <= u0 < u1 <= 1.0 and 0.0 <= v0 < v1 <= 1.0)
            self.assertTrue(0.5 <= reg["confidence"] <= 1.0)
        self.assertIsInstance(res_banner["warning"], str)

        self.assertFalse(res_sphere["suspected"], res_sphere)
        self.assertEqual(res_sphere["regions"], [])
        self.assertIsNone(res_sphere["warning"])

        # Wire-up check via review_external_figure on standalone rasters
        banner_path = self.root / "banner.png"
        sphere_path = self.root / "sphere.png"
        banner_im.save(banner_path, dpi=(300, 300))
        sphere_im.save(sphere_path, dpi=(300, 300))

        rep_banner = review_external_figure(banner_path, target_width_mm=50.0)
        banner_codes = {f["code"] for f in rep_banner["findings"]}
        self.assertIn("TEXT_RESIDUE_SUSPECTED", banner_codes)
        self.assertEqual(rep_banner["status"], "WARN")

        rep_sphere = review_external_figure(sphere_path, target_width_mm=40.0)
        sphere_codes = {f["code"] for f in rep_sphere["findings"]}
        self.assertNotIn("TEXT_RESIDUE_SUSPECTED", sphere_codes)

    def test_analyze_ref_and_extract_layout_skeleton_three_panel(self):
        ref_path = self.root / "three_panel_ref.png"
        _make_three_panel_layout_image().save(ref_path)

        brief = analyze_reference_image(ref_path, max_colors=5)
        self.assertIn("layout_skeleton", brief)
        skel_uv = brief["layout_skeleton"]
        self.assertGreaterEqual(skel_uv["panel_count"], 2)
        self.assertEqual(skel_uv["panel_count"], 3)
        self.assertEqual(skel_uv["hero_panel_index"], 0)
        self.assertEqual(len(skel_uv["suggested_legend_zone_uv"]), 4)

        skeleton = extract_layout_skeleton(ref_path, canvas_preset="nature_double", max_colors=4)
        self.assertEqual(skeleton["canvas_preset"], "nature_double")
        self.assertEqual(skeleton["canvas_mm"], {"width": 183.0, "height": 105.0})
        self.assertGreaterEqual(len(skeleton["panels_mm"]), 2)
        self.assertEqual(len(skeleton["panels_mm"]), 3)
        self.assertTrue(skeleton["palette_cvd_check"]["cvd_safe_recommended"])

        # Verify extracted mm boxes are non-overlapping and strictly inside canvas
        boxes = skeleton["panels_mm"]
        for b in boxes:
            self.assertGreater(b["w_mm"], 0.0)
            self.assertGreater(b["h_mm"], 0.0)
            self.assertGreaterEqual(b["x_mm"], 0.0)
            self.assertGreaterEqual(b["y_mm"], 0.0)
            self.assertLessEqual(b["x_mm"] + b["w_mm"], 183.0 + 1e-6)
            self.assertLessEqual(b["y_mm"] + b["h_mm"], 105.0 + 1e-6)
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                ix = max(0.0, min(a["x_mm"] + a["w_mm"], b["x_mm"] + b["w_mm"]) - max(a["x_mm"], b["x_mm"]))
                iy = max(0.0, min(a["y_mm"] + a["h_mm"], b["y_mm"] + b["h_mm"]) - max(a["y_mm"], b["y_mm"]))
                self.assertEqual(ix * iy, 0.0, f"Overlapping skeleton panels: {a} vs {b}")

        # Write YAML and validate with load_flow_spec
        out_yaml = self.root / "skeleton_flow.yaml"
        write_layout_skeleton_yaml(skeleton, out_yaml)
        self.assertTrue(out_yaml.is_file())
        loaded = load_flow_spec(out_yaml)
        self.assertEqual(loaded["layout"], "free_canvas")
        self.assertEqual(loaded["canvas_preset"], "nature_double")
        self.assertEqual(len(loaded["steps"]), 3)

    def test_mesh_shoot_real_blender_studio_and_guards(self):
        mesh = trimesh.creation.icosahedron()
        obj_path = self.root / "octa_sample.obj"
        mesh.export(obj_path)

        shoot_out = self.root / "studio_out"
        result = shoot_external_mesh(
            obj_path,
            shoot_out,
            preset="journal_studio",
            resolution=384,
            samples=8,
            ortho=True,
            transparent=True,
            material_override="#3B7EA1",
            base_dir=self.root,
        )

        # Verify all 4 default RGBA PNGs have transparent corners and shaded opaque center
        self.assertEqual(len(result["views"]), len(DEFAULT_STUDIO_VIEWS))
        for vname, _, _ in DEFAULT_STUDIO_VIEWS:
            vp = shoot_out / f"{vname}.png"
            self.assertTrue(vp.is_file(), f"Missing view PNG {vp}")
            with Image.open(vp) as im:
                self.assertEqual(im.size, (384, 384))
                self.assertEqual(im.mode, "RGBA")
                arr = np.asarray(im)
                # All 4 background corners must be transparent
                for cy, cx in ((4, 4), (4, 379), (379, 4), (379, 379)):
                    self.assertEqual(int(arr[cy, cx, 3]), 0, f"{vname} corner ({cx},{cy}) not transparent")
                # Center must contain non-empty shaded geometry
                center_patch = arr[128:256, 128:256]
                self.assertGreater(int(np.count_nonzero(center_patch[:, :, 3] > 200)), 500)
                fg_rgb = center_patch[center_patch[:, :, 3] > 200][:, :3]
                self.assertGreater(float(np.std(fg_rgb)), 2.0)

        # Verify contact sheet JPEG and manifest JSON + ready-to-paste free_canvas YAML
        cs_path = shoot_out / "contact_sheet.jpg"
        manifest_path = shoot_out / "shoot_manifest.json"
        self.assertTrue(cs_path.is_file())
        self.assertTrue(manifest_path.is_file())
        with Image.open(cs_path) as cs:
            self.assertEqual(cs.format, "JPEG")
            self.assertEqual(cs.mode, "RGB")
            self.assertGreater(cs.width, 500)
            self.assertGreater(cs.height, 500)

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["source_mesh"], "octa_sample.obj")
        self.assertEqual(manifest["source_sha256"], hashlib.sha256(obj_path.read_bytes()).hexdigest())
        self.assertEqual(len(manifest["views"]), 4)
        self.assertEqual(manifest["contact_sheet"], "contact_sheet.jpg")

        snippet_path = shoot_out / "studio_flow.yaml"
        snippet_path.write_text(manifest["free_canvas_yaml"], encoding="utf-8")
        loaded_flow = load_flow_spec(snippet_path)
        self.assertEqual(loaded_flow["layout"], "free_canvas")
        self.assertEqual(len(loaded_flow["steps"]), 4)

        # Guard checks: workspace escape + unavailable Blender runtime
        with self.assertRaisesRegex(ValueError, "MESH_PATH_OUTSIDE_WORKSPACE"):
            shoot_external_mesh(Path("../outside.obj"), shoot_out, base_dir=self.root)
        with patch("sci_fig.backends.mesh_shoot.select_cycles_runtime", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "BACKEND_UNAVAILABLE"):
                shoot_external_mesh(obj_path, shoot_out / "no_blender", base_dir=self.root)

        # Also verify .cif crystal studio shot (1 fast view)
        bundled_cif = Path(__file__).resolve().parents[1] / "sci_fig" / "lif.cif"
        cif_copy = self.root / "lif_sample.cif"
        shutil.copyfile(bundled_cif, cif_copy)
        cif_out = self.root / "cif_studio_out"
        cif_res = shoot_external_mesh(
            cif_copy,
            cif_out,
            views=[("front_iso", 30.0, 22.0)],
            resolution=256,
            samples=4,
            ortho=True,
            transparent=True,
            base_dir=self.root,
        )
        self.assertEqual(len(cif_res["views"]), 1)
        cif_png = cif_out / "front_iso.png"
        self.assertTrue(cif_png.is_file())
        with Image.open(cif_png) as cim:
            self.assertEqual(cim.size, (256, 256))
            carr = np.asarray(cim.convert("RGBA"))
            self.assertEqual(int(carr[2, 2, 3]), 0)
            self.assertGreater(int(np.count_nonzero(carr[:, :, 3] > 200)), 400)


if __name__ == "__main__":
    unittest.main()
