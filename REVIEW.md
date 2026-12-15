# REVIEW.md — Phase 6 Quality Reliability & Engineering Close-out

## Scope & Baseline
- Phase 6 deliverables: shared generator constraint SSOT (`sci_fig/backends/generator_constraints.py`) wired into validator, 3D geometry and 2D/2.5D renderers; true-scale overlap-free `membrane_bilayer` + `particle_array` 2D/2.5D layouts with shared anchor projection; dense `crystal_cif` radius scaling + deterministic atom budget (`CRYSTAL_TOO_LARGE`); `core_shell_cutaway` zero-shell guard; annotation `text_color` (schema, compiler SVG/PPTX, color audit, editor, Fe₃O₄ example); `.gitattributes` CIF byte pinning; independent `.venv` + `requirements-lock.txt`; `tests/run_regression.py`; expanded real-machine QA for all 8 example projects; `tests/test_phase6_suite.py`; refreshed example deliverables/QA previews and docs.
- Baseline for this review is `daab472`. Frozen `poc/` and `vendor/` MUST remain untouched.

## High-Priority Review Focus
1. **No Silent Overlap**: `validate_ir_v1` must reject every under-spaced parameter set that `generator_param_errors` flags; SVG/PPTX renderers and `project_anchor_vector2d` must share the same layout math and fail-fast on invalid params (no fixed-radius floor that overlaps at dense `n_lipids`/`grid` or small panels; no panel clipping). Anchors must land on drawn head/particle centres.
2. **Boundary Matrix Completeness**: every generator's bounds/types/invariants (membrane head & tail spacing, particle spacing vs radius+jitter, nanosheet layer gap vs thickness+wrinkle, pore radius vs radius, beaker fill/wall/height, slab size, sei ring r_max>r_min, ion coords, crystal supercell/atom budget) must match geometry backend behaviour — no crash path (e.g. zero shell) or accepted-but-unrenderable case.
3. **Scientific Integrity & Contrast**: object colours stay unchanged; only annotation text uses darker `text_color`; WCAG 2.2 AA (>= 4.5:1) audit evaluates effective text colour and still warns/errors on low contrast or invalid hex. All 4 example IRs pass strict audit with 0 errors and 0 warnings.
4. **Data Portability**: `.gitattributes` keeps `*.cif` byte-exact; CIF files contain no CR; CRLF conversion still trips `EVIDENCE_HASH_MISMATCH`; existing evidence hashes unchanged.
5. **Environment & Regression Entry**: `.venv` independent of `poc/.venv`, Python >= 3.10 (verified 3.12), lock complete; `tests/run_regression.py` runs phase1..phase6 + qa (or `--skip-qa`) and exits non-zero on failure; Phase 1–5 suites stay green (expectations updated only where Phase 6 intentionally changed layout/contrast).
6. **Real-Machine QA**: PowerPoint COM + headless Chrome export succeeds for all 8 example projects, rejects blank renders, refreshes tracked preview JPGs, no host path leakage.

## Noise Reduction
- Skip pure style nitpicks. Merge findings sharing one root cause. Cite exact file paths and line numbers; distinguish verified facts from inferences.
