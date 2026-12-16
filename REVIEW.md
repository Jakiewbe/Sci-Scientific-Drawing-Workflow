# REVIEW.md — Phase 8–9 Typography, Modality Decoupling & Multi-Register Aesthetic Engine

## Scope & Baseline
- Baseline is `74042d0` (`origin/main`). Frozen `poc/` and `vendor/` MUST remain untouched.
- Phase 8–9 deliverables:
  1. Strict 2-font whitelist (`Arial` / `Times New Roman`) across SVG, PPTX, layout guards & `publication_audit` (legacy examples re-baselined cleanly to pure `Arial`).
  2. Non-square 3D/2D aspect framing (`CAMERA_ASPECT_REQUIRES_FILL` on base & `modality_overrides`, non-square 3D auto-routed to Blender CPU, aspect-aware fallback PPI, uniform `svg_primitives` `preserve_aspect`).
  3. Multi-register editorial engine: `style_profile: "advanced_materials"` (zero auto-title banner, zero UI pills), `evidence_display: "none"` (metadata preserved in SVG `data-evidence-tier` & PPTX `descr`), `chrome: "loupe"` (circular magnifier + exact tangent `zoom_inset`), and non-templated layout presets (`hero_loupe_band`, `cycle_plus_profile`, `science_infographic`).
  4. Calibrated 3D lookdev (`calibrated_materials`, `stylized_matte`, `editorial_bio`, procedural `studio_dome` off-mirror-axis lighting, dihedral `flat_angle_deg` normal splitting) + quantitative luminance/clipping QA gates in `render_audit.py`.
  5. Native hybrid 3D + 2D quantitative physics plots (`band_alignment`, `energy_profile`) in SVG & editable PPTX + flagship `examples/perovskite_materials_v3.figure.json` + `tests/test_phase8_suite.py` & `tests/test_phase9_suite.py`.

## High-Priority Review Focus
1. **Backwards Compatibility**: `ir_version: "1.0.0"` rejects v1.1.0 features (`VERSION_FEATURE_GATE`); `legacy_card`, `nature`, `science`, `minimal` preserve existing Phase 1–7 contracts.
2. **Evidence & Security Integrity**: `evidence_display="none"` never drops machine-auditable `data-evidence-tier` / PPTX `descr`; procedural generators cannot launder `data_derived` evidence; Extension Mode sandbox/SHA boundary untouched.
3. **Hybrid 3D + 2D Parity & Audit Accuracy**: Pure-2D groups inside `hybrid_3d` figures render cleanly in SVG & PPTX and are handled consistently by `render_audit.py` and `publication_audit.py`.
4. **Quantitative Luminance & Font Gates**: Overexposed specular blowouts (`>5%`) and muddy dark renders (`srgb_p50 < 0.34 & srgb_p95 < 0.56`) trigger deterministic `render_audit` warnings; non-Arial/TNR fonts fail hard.

## Noise Reduction
- Skip pure style nitpicks. Merge findings sharing one root cause. Cite exact file paths and line numbers; distinguish verified facts from inferences.
