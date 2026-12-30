"""Phase 2 deterministic visual, CVD, render, and publication quality assurance modules."""
from sci_fig.validation.color_audit import (
    audit_color_semantics,
    delta_e_lab,
    simulate_cvd_hex,
    srgb_to_linear,
    wcag_contrast_ratio,
)
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.publication_audit import JOURNAL_PRESETS, audit_publication_compliance
from sci_fig.validation.render_audit import audit_rendered_assets, find_png_text_chunks
from sci_fig.validation.text_manifest import load_text_manifest, verify_text_manifest

__all__ = [
    "JOURNAL_PRESETS",
    "audit_color_semantics",
    "audit_rendered_assets",
    "audit_publication_compliance",
    "audit_figure_project",
    "delta_e_lab",
    "find_png_text_chunks",
    "load_text_manifest",
    "simulate_cvd_hex",
    "srgb_to_linear",
    "verify_text_manifest",
    "wcag_contrast_ratio",
]
