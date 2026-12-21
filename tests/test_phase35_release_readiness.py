"""Release guards for the repository-owned Phase 35 editorial 2D path."""
from __future__ import annotations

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

from sci_fig.asset_specs import MODELS, SCHEMATIC_ITEM_KINDS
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
    def test_three_editorial_flows_compile_native_and_audit(self):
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
        self.assertEqual(len(MODELS), 18)
        self.assertEqual(len(SCHEMATIC_ITEM_KINDS), 36)
        self.assertEqual(len(FLOW_LAYOUTS), 14)
        self.assertEqual(len(JOURNAL_STYLES), 7)
        self.assertEqual(len(list_skills()), 11)
        self.assertEqual(len(_build_tool_specs()), 23)
        self.assertEqual(len(regression_runner.STAGES), 41)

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
        )
        for doc in (ROOT / "README.md", ROOT / "README_EN.md", ROOT / "docs" / "quick_modeling_guide.md"):
            text = doc.read_text(encoding="utf-8")
            for bad in stale_patterns:
                self.assertNotIn(bad, text, f"stale text {bad!r} in {doc.name}")
            if doc.name in ("README.md", "README_EN.md"):
                for token in ("18%20Models", "36%202D%20Primitives", "14%20Layouts", "7%20Journal%20Styles", "23%20Tools", "11%20Skills", "41%20Suites"):
                    self.assertIn(token, text, f"missing badge count {token} in {doc.name}")
                for preview in ("01_catalysis_editorial.jpg", "02_battery_sei_editorial.jpg", "03_ai4sci_pipeline_editorial.jpg"):
                    self.assertIn(f'<img src="assets/gallery/editorial_2d/{preview}"', text)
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
