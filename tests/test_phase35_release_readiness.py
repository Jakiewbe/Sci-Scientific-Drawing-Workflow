"""Release guards for the repository-owned editorial 2D path."""
from __future__ import annotations

import math
import re
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from sci_fig.asset_specs import BUILTIN_MODELS, MODELS, SCHEMATIC_ITEM_KINDS
from sci_fig.flow_specs import FLOW_LAYOUTS, JOURNAL_STYLES, compile_flow_spec, load_flow_spec
from sci_fig.mcp.server import _build_tool_specs
from sci_fig.skills_catalog import list_skills
from sci_fig.validation.critique import audit_figure_project
import run_regression as regression_runner

EXAMPLES = ROOT / "examples" / "editorial_2d"
NAMES = (
    "01_catalysis_challenges_vs_this_work",
    "02_battery_sei_solvation_loupe",
    "03_ai4sci_multimodal_pipeline",
    "04_photoredox_dual_catalysis",
    "05_sac_co2rr_tandem_pathway",
    "06_aqueous_zn_battery_solvation",
    "07_perovskite_interface_passivation",
    "08_biomimetic_cof_membrane_transport",
    "09_cell_signaling_lnp_endocytosis",
    "10_crispr_enzyme_mechanism",
    "11_supramolecular_dynamic_polymer",
    "12_exciton_tadf_olpl_dynamics",
    "13_self_driving_lab_closed_loop",
    "14_environmental_carbon_nitrogen_cycle",
    "15_review_design_strategy_matrix",
)


def _markdown_anchors(text: str) -> set[str]:
    anchors = set(re.findall(r'<a\s+id=["\']([^"\']+)["\']', text))
    for heading in re.findall(r"^#{1,6}\s+(.+)$", text, flags=re.M):
        slug = re.sub(r"[`*_~()（）·:：/\\\[\].,!?！？<>\"']", "", heading.strip().lower())
        slug = re.sub(r"\s+", "-", slug).strip("-")
        if slug:
            anchors.add(slug)
    return anchors


class Phase35ReleaseReadiness(unittest.TestCase):
    def test_fifteen_editorial_flows_compile_native_and_audit(self):
        with tempfile.TemporaryDirectory(prefix="phase35_editorial_") as tmp:
            tmp_root = Path(tmp)
            for name in NAMES:
                with self.subTest(name=name):
                    spec = EXAMPLES / f"{name}.yaml"
                    flow = load_flow_spec(spec)
                    out = tmp_root / name
                    out.mkdir(parents=True, exist_ok=True)
                    compile_flow_spec(flow, spec, out, "final", None, (), None, None)
                    report = audit_figure_project(out, journal_preset="nature_double", base_dir=tmp_root)
                    self.assertEqual(report["overall_status"], "PASS")
                    self.assertEqual(report["summary"]["errors"], 0)
                    self.assertEqual(report["summary"]["warnings"], 0)
                    svg = ET.parse(out / "figure_editable.svg").getroot()
                    self.assertEqual(len(svg.findall(".//{http://www.w3.org/2000/svg}image")), 0)
                    with ZipFile(out / "figure_editable.pptx") as deck:
                        slide_xml = b"\n".join(deck.read(n) for n in deck.namelist() if n.startswith("ppt/slides/"))
                    self.assertNotIn(b"<a:blip", slide_xml)

    def test_loupe_scale_geometry_is_inset_and_safe(self):
        from sci_fig.backends.render_vector2d import _editorial_geometry

        for box in ((0.0, 0.0, 40.0, 24.0), (0.0, 0.0, 10.0, 4.0)):
            parts, _texts, lines = _editorial_geometry(
                {"kind": "circular_loupe", "scale_label": "6.0 Å", "x": 0.1, "y": 0.1, "w": 0.8, "h": 0.8},
                box,
            )
            scale_lines = [line for line in lines if line[6] and abs(line[1] - line[3]) < 1e-6]
            self.assertEqual(len(scale_lines), 1)
            scale_line = scale_lines[0]
            self.assertFalse(scale_line[7], "scale bar line must not duplicate right arrowhead")
            left_head = next(part for part in parts if part.name == "scale_head_left")
            right_head = next(part for part in parts if part.name == "scale_head_right")
            left_tip = min(pt[0] for pt in left_head.geometry)
            right_tip = max(pt[0] for pt in right_head.geometry)
            self.assertGreater(scale_line[0], left_tip)
            self.assertLess(scale_line[2], right_tip)
            self.assertGreaterEqual(scale_line[2] - scale_line[0], 0.29)

    def test_mosaic_ion_paths_follow_boundaries_and_clear_labels(self):
        from sci_fig.backends.render_vector2d import _editorial_geometry

        def distance(point, a, b):
            dx, dy = b[0] - a[0], b[1] - a[1]
            t = ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / (dx * dx + dy * dy)
            t = max(0., min(1., t))
            return math.dist(point, (a[0] + t * dx, a[1] + t * dy))

        for n in range(3, 13):
            lengths = {}
            for style in ("slow", "fast"):
                with self.subTest(grains=n, style=style):
                    item = {"kind": "voronoi_mosaic", "path_style": style,
                            "grains": [{"label": f"G{i}"} for i in range(n)]}
                    parts, texts, lines = _editorial_geometry(item, (5., 7., 40., 38.))
                    center, (radius, _) = next(p.geometry for p in parts if p.name == "mosaic_outline")
                    grains = [p.geometry for p in parts if p.name.startswith("grain_")]
                    edges = [(a, b) for poly in grains for a, b in zip(poly, poly[1:] + poly[:1])]
                    lengths[style] = sum(math.dist(line[:2], line[2:4]) for line in lines)
                    labels = [t[:2] for t in texts if t[2].startswith("G")]
                    self.assertEqual(len(labels), n)
                    caption = next(t[:2] for t in texts if t[2] == f"{style.title()} Li⁺")
                    self.assertGreater(math.dist(center, caption), radius + 1.2)
                    self.assertGreaterEqual(math.dist(center, caption), 1.16 * radius)
                    self.assertTrue(5 <= caption[0] <= 45 and 7 <= caption[1] <= 45)
                    self.assertEqual([i for i, line in enumerate(lines) if line[7]], [len(lines) - 1])
                    if n >= 5:
                        self.assertIn(len(lines) - 2, (3, 4) if style == "slow" else (1, 2))
                        self.assertLess(lines[0][1], center[1])
                        self.assertGreater(lines[-1][3], center[1])
                        self.assertLess(lines[-1][2], center[0])
                    for i, line in enumerate(lines):
                        p, q = line[:2], line[2:4]
                        if i:
                            self.assertEqual(p, lines[i - 1][2:4])
                        self.assertTrue(any(max(distance(p, a, b), distance(q, a, b)) < 1e-8
                                            for a, b in edges), (p, q))
                        self.assertGreaterEqual(min(distance(label, p, q) for label in labels), .14 * radius)
            self.assertGreater(lengths["slow"], lengths["fast"], n)

    def test_mosaic_caption_clamps_inside_compact_tiles(self):
        from sci_fig.backends.render_vector2d import _editorial_geometry
        from sci_fig.compositor.layout_guard import measure_text_width_mm

        for w, h in ((20., 20.), (20., 34.), (34., 20.)):
            for style in ("slow", "fast"):
                parts, texts, _ = _editorial_geometry(
                    {"kind": "voronoi_mosaic", "path_style": style}, (0., 0., w, h))
                center, (radius, _) = next(p.geometry for p in parts if p.name == "mosaic_outline")
                x, y, label, size, _, anchor, bold = texts[-1]
                width = measure_text_width_mm(label, size, bold=bold)
                right = x if anchor == "end" else x + width / 2
                self.assertTrue(width <= right <= w and 2. <= y <= h / 2)
                self.assertGreater(math.dist(center, (x, y)), radius + 1.2)
                self.assertGreaterEqual(math.dist(center, (x, y)), 1.16 * radius - 1e-8)

    def test_workflow_banners_are_self_contained_and_locale_clean(self):
        for name, terms in {
            "workflow_banner.svg": ("Figure Brief", "critique_figure", "原生"),
            "workflow_banner_en.svg": ("Figure Brief", "critique_figure", "Editable"),
        }.items():
            root = ET.parse(ROOT / "assets" / name).getroot()
            text = " ".join(root.itertext())
            self.assertEqual(len(root.findall(".//{http://www.w3.org/2000/svg}image")), 0)
            self.assertNotRegex(text, r"https?://")
            for term in terms:
                self.assertIn(term, text)
            if name == "workflow_banner_en.svg":
                self.assertIsNone(re.search(r"[\u4e00-\u9fff]", text), "English workflow banner contains CJK text")

    def test_document_facts_and_links(self):
        self.assertEqual(len(BUILTIN_MODELS), 18)
        self.assertEqual(MODELS, {**BUILTIN_MODELS, "image": "external_image", "photo": "external_image", "mesh": "external_mesh"})
        self.assertEqual(len(SCHEMATIC_ITEM_KINDS), 42)
        self.assertEqual(len(FLOW_LAYOUTS), 15)
        self.assertEqual(len(JOURNAL_STYLES), 7)
        self.assertEqual(len(list_skills()), 11)
        self.assertEqual(len(_build_tool_specs()), 28)
        self.assertEqual(len(regression_runner.STAGES), len({stage[0] for stage in regression_runner.STAGES}))
        self.assertIn("phase36", {stage[0] for stage in regression_runner.STAGES})

        stale_patterns = (
            "04_refreshed_hardware_atlas",
            "9 个带路径沙箱的工具",
            "9 path-sandboxed tools",
            "9 sandboxed tools",
            "10 个 Agent Skill",
            "10 modular",
            "Phase 1–25",
            "Phase 1–26",
            "31 个阶段",
            "31 stages",
            "重跑 8 学科",
            "all 8 cross-discipline",
            "New 3D renders remain a host-machine handoff",
            "OpenAlex",
        )
        for doc in (
            ROOT / "README.md",
            ROOT / "README_EN.md",
            ROOT / "docs" / "gallery.md",
            ROOT / "docs" / "gallery_en.md",
            ROOT / "docs" / "quick_modeling_guide.md",
        ):
            text = doc.read_text(encoding="utf-8")
            for bad in stale_patterns:
                self.assertNotIn(bad, text, f"stale text {bad!r} in {doc.name}")
            if doc.name in ("README.md", "README_EN.md"):
                for token in ("18%20Models", "42%202D%20Primitives", "15%20Layouts", "7%20Journal%20Styles", "28%20Tools", "11%20Skills", "57%20Suites"):
                    self.assertIn(token, text, f"missing badge count {token} in {doc.name}")
                gallery_link = "docs/gallery.md" if doc.name == "README.md" else "docs/gallery_en.md"
                self.assertIn(gallery_link, text, f"missing gallery archive link {gallery_link} in {doc.name}")
                for token in ("draw2d", "free_canvas", "BACKEND_UNAVAILABLE", "Tier 1", "Tier 2", "Tier 3"):
                    self.assertIn(token, text, f"missing Direction A content {token!r} in {doc.name}")
                showcases = re.findall(r'<img src="(examples/open_showcase/\d\d_[^"]+/preview\.jpg)"', text)
                self.assertEqual(len(set(showcases)), 5, f"expected 5 open_showcase previews in {doc.name}")
            elif doc.name in ("gallery.md", "gallery_en.md"):
                for preview in ("01_catalysis_editorial.jpg", "02_battery_sei_editorial.jpg", "03_ai4sci_pipeline_editorial.jpg"):
                    self.assertIn(f'<img src="../assets/gallery/editorial_2d/{preview}"', text)
                pairs = re.findall(r'<img src="\.\./(assets/gallery/journal_benchmarks/compare_[^"]+)"[^>]+width="100%"', text)
                self.assertEqual(len(set(pairs)), 7, f"expected 7 unique benchmark pairs in {doc.name}")
                self.assertEqual(len(set(re.findall(r'https://doi.org/([^"]+)', text))), 7, f"expected 7 unique DOIs in {doc.name}")
                for section in ("editorial_2d", "disciplines"):
                    self.assertEqual(
                        len(set(re.findall(fr'<img src="\.\./assets/gallery/{section}/(\d\d_[^"]+)"', text))),
                        15,
                        f"expected 15 {section} thumbnails in {doc.name}",
                    )
            own_anchors = _markdown_anchors(text)
            for raw_link in re.findall(r"\]\(([^)]+)\)", text):
                if raw_link.startswith(("http://", "https://", "mailto:")):
                    continue
                if raw_link.startswith("#"):
                    self.assertIn(raw_link[1:], own_anchors, f"dead anchor {doc.name}: {raw_link}")
                    continue
                file_part, _, frag = raw_link.partition("#")
                target = (doc.parent / file_part).resolve()
                self.assertTrue(target.is_file() or target.is_dir(), f"dead link {doc.name}: {raw_link}")
                if frag and target.is_file() and target.suffix.lower() == ".md":
                    target_anchors = _markdown_anchors(target.read_text(encoding="utf-8"))
                    self.assertIn(frag, target_anchors, f"dead cross-doc anchor {doc.name}: {raw_link}")
            for raw_href in re.findall(r'(?:href|src)="([^"]+)"', text):
                if raw_href.startswith(("http://", "https://", "mailto:")):
                    continue
                if raw_href.startswith("#"):
                    self.assertIn(raw_href[1:], own_anchors, f"dead html anchor {doc.name}: {raw_href}")
                    continue
                file_part, _, _frag = raw_href.partition("#")
                target = (doc.parent / file_part).resolve()
                self.assertTrue(target.is_file() or target.is_dir(), f"dead html link {doc.name}: {raw_href}")
            for block in re.findall(r"```(?:yaml|yml)\s*\n(.*?)```", text, flags=re.S):
                yaml.safe_load(block)
        self.assertLessEqual(len((ROOT / "REVIEW.md").read_text(encoding="utf-8").splitlines()), 30)
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertNotIn("License ::", pyproject, "PEP 639 forbids License classifiers alongside license expression")


if __name__ == "__main__":
    unittest.main()
