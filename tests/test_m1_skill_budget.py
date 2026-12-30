"""Milestone 1 skill budget, archaeology cleanup, and agent contract verification."""
from __future__ import annotations

import re
from pathlib import Path

from sci_fig.skills_catalog import list_skills, read_skill

ROOT = Path(__file__).resolve().parents[1]

EXPECTED_SKILL_IDS = {
    "biomedical-delivery-figures",
    "figure-critique-compliance",
    "figure-grill-interview",
    "optoelectronic-device-figures",
    "publication-compliance",
    "reference-analysis",
    "sci-fig-workflow",
    "scientific-semantics",
    "semantic-color-lookdev",
    "typography-chem-notation",
    "visual-narrative-composition",
}

PHASE_ARCHAEOLOGY_RE = re.compile(r"\bphase\s*3[1-6]\b", re.IGNORECASE)


def test_all_11_skills_load_and_preserve_uris() -> None:
    skills = list_skills()
    assert len(skills) == 11
    assert {entry["id"] for entry in skills} == EXPECTED_SKILL_IDS
    for entry in skills:
        skill_id = entry["id"]
        assert entry["uri"] == f"sci-fig://skills/{skill_id}"
        disk_text = (ROOT / "skills" / skill_id / "SKILL.md").read_text(encoding="utf-8")
        loaded = read_skill(skill_id)
        assert loaded == disk_text
        assert loaded.strip()


def test_master_creation_skill_budget_and_direction_a_coverage() -> None:
    text = read_skill("sci-fig-workflow")
    assert len(text) <= 9000, f"sci-fig-workflow exceeded 9000-char budget: {len(text)}"
    assert len(text) <= 8500, f"sci-fig-workflow exceeded 8500-char target: {len(text)}"
    assert not PHASE_ARCHAEOLOGY_RE.search(text), (
        f"Phase 31-36 archaeology leaked in sci-fig-workflow: {PHASE_ARCHAEOLOGY_RE.findall(text)}"
    )
    assert "| model |" not in text, "Giant legacy built-in model table must be stripped from sci-fig-workflow"

    required_tokens = (
        "draw2d",
        "Canvas",
        "IsoProjection",
        "studio3d",
        "setup_studio",
        "fit_camera",
        "project_anchors",
        "run_blender_script",
        "anchors.json",
        "anchors_file",
        "text_manifest",
        "deliver",
        "delivery_ready",
        "Tier 1",
        "Tier 2",
        "Tier 3",
        "whole_panel_movable",
        "BACKEND_UNAVAILABLE",
        "probe",
        "figure_compose",
        "figure_deliver",
        "project_dir",
        "export_dir",
        "region_mm",
    )
    for token in required_tokens:
        assert token in text, f"Missing required Direction A token {token!r} in sci-fig-workflow"

    # Must point agents to all 10 specialist skill URIs on demand
    for specialist_id in sorted(EXPECTED_SKILL_IDS - {"sci-fig-workflow"}):
        uri = f"sci-fig://skills/{specialist_id}"
        assert uri in text, f"Missing specialist URI {uri} in sci-fig-workflow"


def test_figure_grill_interview_cleaned_and_no_blender_consent() -> None:
    text = read_skill("figure-grill-interview")
    assert not PHASE_ARCHAEOLOGY_RE.search(text), (
        f"Phase 31-36 archaeology leaked in figure-grill-interview: {PHASE_ARCHAEOLOGY_RE.findall(text)}"
    )
    assert "Figure Brief" in text
    assert "text_manifest" in text
    assert "<= 5" in text or "不超过 5" in text or "5 个问题" in text
    assert "Blender" in text
    assert "BACKEND_UNAVAILABLE" in text
    assert ("同意" in text or "consent" in text.lower()) and ("静默降级" in text or "silent downgrade" in text.lower())


def test_agent_contract_m1_parity_and_client_configs() -> None:
    doc = (ROOT / "docs" / "agent_contract.md").read_text(encoding="utf-8")
    # Preserve existing release_030 & phase39 contract assertions
    assert "57 automated stages" in doc
    for legacy_token in ("free_canvas", "review_external_figure", "scidrawing review"):
        assert legacy_token in doc

    # M1 parity, thin creation SDK, anchor/manifest contracts, 3-tier PPTX editability, client paths
    m1_tokens = (
        "scidrawing deliver",
        "figure_deliver({project_dir,",
        "export_dir?",
        "verify_only?",
        "delivery_ready",
        "anchors_file",
        "anchors.json",
        "text_manifest",
        "sci_fig.draw2d",
        "sci_fig.studio3d",
        "Tier 1",
        "Tier 2",
        "Tier 3",
        "whole_panel_movable",
        "config.toml",
        "[mcp_servers.scidrawing]",
        "mcp.servers",
        "opencode.json",
    )
    for token in m1_tokens:
        assert token in doc, f"Missing required M1 contract token {token!r} in docs/agent_contract.md"
