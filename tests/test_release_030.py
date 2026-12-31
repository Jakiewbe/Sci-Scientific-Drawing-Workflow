"""Focused release checks, complementary to the host-specific regression runner."""
import hashlib
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from PIL import Image
import yaml

from sci_fig import __version__
from sci_fig.asset_specs import asset_to_ir
from sci_fig.backends.molecule_adapter import resolve_molecule_graph
from sci_fig.backends.open_assets import IMAGE_TYPES, resolve_asset
from sci_fig.cli import main
from sci_fig.flow_specs import load_flow_spec
from sci_fig.skills_catalog import list_skills, read_skill
from sci_fig.validation.color_audit import audit_color_semantics
from sci_fig.validation.external_review import review_external_figure


ROOT = Path(__file__).resolve().parents[1]


def test_version_gallery_and_resources():
    assert __version__ == "0.4.2"
    assert f'version = "{__version__}"' in (ROOT / "pyproject.toml").read_text(encoding="utf8")
    assert asset_to_ir({"model": "beaker"}, ROOT / "sample.yaml")["provenance"]["engine_version"] == __version__
    skills = list_skills()
    assert len(skills) == 11
    for skill in skills:
        source = ROOT / "skills" / skill["id"] / "SKILL.md"
        assert read_skill(skill["id"]) == source.read_text(encoding="utf8")
    assert "57 automated stages" in (ROOT / "docs/agent_contract.md").read_text(encoding="utf8")
    assert "67 built-in molecules" in (ROOT / "REVIEW.md").read_text(encoding="utf8")
    for lang, gallery_rel in (("README.md", "docs/gallery.md"), ("README_EN.md", "docs/gallery_en.md")):
        doc = (ROOT / lang).read_text(encoding="utf8")
        assert f"badge/version-{__version__}-" in doc
        assert "--object-id" not in doc and "lock build/perovskite.project device_stack" in doc
        assert gallery_rel in doc
        for token in ("draw2d", "free_canvas", "BACKEND_UNAVAILABLE", "Tier 1", "Tier 2", "Tier 3"):
            assert token in doc, f"missing Direction A token {token!r} in {lang}"
        showcases = re.findall(r'<img src="(examples/open_showcase/\d\d_[^"]+/preview\.jpg)"', doc)
        assert len(set(showcases)) == 5
        gallery = (ROOT / gallery_rel).read_text(encoding="utf8")
        pairs = re.findall(r'<img src="\.\./(assets/gallery/journal_benchmarks/compare_[^"]+)"[^>]+width="100%"', gallery)
        assert len(set(pairs)) == len(pairs) == 7
        assert {ROOT / name for name in pairs} == set((ROOT / "assets/gallery/journal_benchmarks").glob("compare_*.jpg"))
        assert len(set(re.findall(r'https://doi.org/([^"]+)', gallery))) == 7
        for section in ("editorial_2d", "disciplines"):
            assert len(set(re.findall(fr'<img src="\.\./assets/gallery/{section}/(\d\d_[^"]+)"', gallery))) == 15


def _audit_svg(tmp_path, body):
    svg = tmp_path / "plot.svg"
    svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="90mm" height="60mm" '
                   f'viewBox="0 0 90 60">{body}<text x="4" y="10" font-size="4" font-family="Arial">A</text></svg>')
    params = {"svg_file": svg.name, "plotting_tool": "test", "svg_sha256": hashlib.sha256(svg.read_bytes()).hexdigest()}
    node = {"object_id": "plot", "generator": "external_svg", "params": params}
    return audit_color_semantics({"geometry_nodes": [node]}, tmp_path)


def test_continuous_ramp_keeps_discrete_series_and_hard_stops(tmp_path):
    stops = "".join(f'<stop offset="{i/255}" stop-color="#{i:02x}4090"/>' for i in range(256))
    bar = (f'<defs><linearGradient id="scale">{stops}</linearGradient></defs>'
           '<rect width="90" height="5" fill="url(#scale)"/>')
    issues, metrics = _audit_svg(tmp_path, bar)
    assert not issues
    assert metrics["external_svg_colors"]["plot"]["gradient_stop_count_distinct"] == 256
    assert review_external_figure(tmp_path / "plot.svg")["status"] == "PASS"
    # Two flat marks reuse values from the continuous ramp. They must still be audited.
    marks = '<circle r="2" fill="#504090"/><circle r="3" fill="#514090"/>'
    issues, _ = _audit_svg(tmp_path, bar + marks)
    assert any(i["code"] == "COLOR_NEAR_DUPLICATE" and i["severity"] == "error" for i in issues)
    discrete = '<stop offset="50%" stop-color="#D62728"/><stop offset=".5" stop-color="#2CA02C"/>'
    issues, _ = _audit_svg(tmp_path, bar.replace(stops, discrete))
    assert any(i["code"].startswith("CVD_") for i in issues)


def test_dense_palette_summarizes_every_collision(tmp_path):
    marks = "".join(f'<rect x="{i}" width="1" height="5" fill="#{i:02x}4090"/>' for i in range(180))
    issues, _ = _audit_svg(tmp_path, marks)
    assert len(issues) == len({(i["code"], i["severity"]) for i in issues})
    assert any(i["severity"] == "error" and i.get("affected_pairs", 0) > 100 for i in issues)
    assert len(issues) <= 6


def test_actionable_paths_dependencies_and_anchors(tmp_path, capsys):
    check = unittest.TestCase()
    with check.assertRaisesRegex(ValueError, "relative path.*png"):
        resolve_asset(tmp_path, "sample.bmp", IMAGE_TYPES)
    with check.assertRaisesRegex(ValueError, "sample.png.*beside"):
        resolve_asset(tmp_path, "sample.png", IMAGE_TYPES)
    with check.assertRaisesRegex(ValueError, "relative .svg path"):
        asset_to_ir({"model": "plot_svg", "svg_file": "absent.svg"}, tmp_path / "flow.yaml")
    with check.assertRaisesRegex(ValueError, "relative to flow.yaml"):
        asset_to_ir({"model": "crystal", "cif": "absent.cif"}, tmp_path / "flow.yaml")
    with patch("sci_fig.backends.molecule_adapter.has_rdkit", return_value=False):
        with check.assertRaisesRegex(ValueError, "RDKit.*pip install.*atoms"):
            resolve_molecule_graph({"smiles": "CCCCCCCCCCCCCCCCCCCCCCCCCCCC"})
    file = tmp_path / "flow.yaml"
    assert main(["flow", "build", str(file), "--out", str(tmp_path / "build")]) == 1
    assert "relative to the current directory" in capsys.readouterr().err
    flow = {"layout": "free_canvas", "steps": [{"id": "film", "asset": {"model": "beaker"}}],
            "overlays": [{"type": "text", "pos": {"ref": "flim", "at": [.3, .5]}}]}
    file.write_text(yaml.safe_dump(flow))
    with check.assertRaisesRegex(ValueError, "pos.*flim.*film"):
        load_flow_spec(file)


def test_review_has_specific_remedies(tmp_path):
    image = tmp_path / "low.png"
    assert review_external_figure(image)["findings"][0]["code"] == "FILE_NOT_FOUND"
    Image.new("RGB", (300, 100), "white").save(image, dpi=(300, 300))
    report = review_external_figure(image, target_width_mm=50.8)
    warning = next(f for f in report["findings"] if f["code"] == "EFFECTIVE_PPI_BELOW_FLOOR")
    assert "200%" in warning["suggested_action"] and "50.0%" in warning["suggested_action"]
    unsupported = tmp_path / "figure.xyz"
    unsupported.touch()
    assert ".xyz" in review_external_figure(unsupported)["findings"][0]["message"]


def test_default_tiff_export_requires_current_receipt(tmp_path):
    svg = tmp_path / "figure_editable.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="25.4mm" height="25.4mm" viewBox="0 0 10 10"/>')
    dest = tmp_path / "exports"
    dest.mkdir()
    image = dest / "figure_600dpi.tif"
    Image.new("RGB", (600, 600), "white").save(image, dpi=(600, 600))
    receipt = dest / "export_manifest.json"
    receipt.write_text(json.dumps({"source_svg_sha256": hashlib.sha256(svg.read_bytes()).hexdigest(),
                                   "outputs": {"tiff": {"filename": image.name,
                                                        "sha256": hashlib.sha256(image.read_bytes()).hexdigest()}}}))
    report = review_external_figure(tmp_path)
    assert report["metrics"]["files"]["tiff"]["status"] == "PASS"
    assert "MISSING_DELIVERABLE" in {f["code"] for f in report["findings"]}  # other formats absent
    svg.write_text(svg.read_text() + "\n")
    assert "EXPORT_MISMATCH" in {f["code"] for f in review_external_figure(tmp_path)["findings"]}
    receipt.write_text("invalid")
    assert "EXPORT_MISMATCH" in {f["code"] for f in review_external_figure(tmp_path)["findings"]}
