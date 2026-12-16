# REVIEW.md — Phase 7 Visual Freedom, 3D Lookdev, Extension Mode & Publication Export

## Scope & Baseline
- Baseline is `41ae864` (Phase 6 PASS). Frozen `poc/` and `vendor/` MUST remain untouched.
- Phase 7 deliverables:
  1. `sci_fig/export/publication.py` + CLI `export` + MCP `export` tool + `publication_audit` export DPI/width checks.
  2. `sci_fig/compositor/chrome.py` SSOT + `sci_fig/layout/presets.py` + Schema `1.1.0` (`style_profile`, `panel`/`title`/`formula_box`, `panel_letter`, `chip`/`glyph` evidence tags, `elbow_arrow`/`curved_arrow`/`zoom_inset`).
  3. `sci_fig/backends/lookdev.py` + `_blender_worker.py` procedural micro-bump/Fresnel/SSS/lighting rigs + non-legacy cache hashing + optional `organic_style` undulating curved-tail `membrane_bilayer`.
  4. `sci_fig/backends/extension_runner.py` (`ext:<id>`, AST/audit/isolated `python -I` subprocess, `ext check`/`approve`, explicit CLI `--allow-extensions`, MCP `--enable-extensions` + out-of-workspace SHA-256 registry).
  5. Flagship Nature-style showcase (`examples/targeted_lnp_mechanism.figure.json` + `examples/extensions/lnp_receptor_docking.py`) and `tests/test_phase7_suite.py` wired into `tests/run_regression.py`.

## High-Priority Review Focus
1. **Backwards Compatibility**: `ir_version: "1.0.0"` rejects v1.1.0 features (`VERSION_FEATURE_GATE`); `legacy_card` chrome and legacy lookdev stay bit/hash-identical so Phase 1–6 suites stay green.
2. **Extension Mode Trust Boundary**: Disabled by default; MCP rejects in-workspace approval registries (`SANDBOX_VIOLATION`) and unapproved SHAs (`EXT_PENDING_APPROVAL`); SHA tamper, timeout, face/bbox overflow, `data_derived` laundering, and AST/audit mistake-prevention guards all fail-fast (true security boundary is CLI `--allow-extensions` and MCP human SHA approval).
3. **Export Physical Accuracy**: Vector PDF `/MediaBox` matches `canvas_mm` (<= 0.35 mm Chrome CSS-px quantization); 300/600 DPI PNG & LZW/sRGB TIFF pass exact pixel-ruler and DPI tag checks; Chrome runs with network blocked.
4. **Evidence Integrity & SVG/PPTX Parity**: Compact `chip`/`glyph` preserve `data-evidence-tier` (SVG) and `descr` (PPTX); `hypothetical` + `glyph` without legend is rejected; `panel`/`title`/`formula_box`/`zoom_inset` render cleanly in both SVG and real PowerPoint.

## Noise Reduction
- Skip pure style nitpicks. Merge findings sharing one root cause. Cite exact file paths and line numbers; distinguish verified facts from inferences.
