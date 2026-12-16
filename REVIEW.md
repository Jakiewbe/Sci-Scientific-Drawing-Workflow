# REVIEW.md — Phase 10 Nature Minimalist Register, Sculta Adapter & Molecular Satin Lookdev

## Scope & Baseline
- Baseline is `cf425e1` (`origin/main` after Phase 9 PASS). Frozen `poc/` and `vendor/` MUST remain untouched.
- Phase 10 deliverables:
  1. Native `catalytic_cycle` 2D vector generator (`sci_fig/backends/catalytic_plots.py`) + upgraded `energy_profile` (`physics_plots.py`: PPTX y-axis ticks, zero line, auto-derived `delta_callout`, Unicode minus `−` ticks) + `chem_text.py` `^−` superscript support + `band_alignment` `eg_label` consistency check (`generator_constraints.py`).
  2. Formal `Sculta` pure-Rust CAD geometry adapter (`sci_fig/backends/geometry_sculta.py`) with isolated CLI subprocess (`--scene --no-fs --strict`, stdin piping, exact `_YUP_TO_ZUP` coordinate round-trip), supporting built-in CAD generators (`preferred_geometry_backend: "sculta"`) and controlled `.sculta` Extension Mode (`extension_runner.py`, `validator.py`).
  3. `molecular_satin` Blender lookdev preset (`lookdev.py`) for 3D ball-and-stick specular/shadow sculpting + Jolteon Key+Rim rig upgrade (`render_engines.py`) + top-flush auto-title suppression (`compiler.py`, `publication_audit.py`) + PPTX `preserve_aspect` parity (`render_vector2d.py`).
  4. Native Nature Minimalist 2D (`examples/catalysis_nature_v3.figure.json`) & 3D (`examples/catalysis_nature_3d_v3.figure.json` + `examples/extensions/catalysis_ni_n4_3d.py`) flagships + `tests/test_phase10_suite.py`.

## High-Priority Review Focus
1. **Security & Isolation (`geometry_sculta.py`, `extension_runner.py`, `validator.py`)**: `.sculta` extensions enforce SHA-256 tamper check, CLI `--allow-extensions` / MCP human approval, `--no-fs` sandboxing, `max_faces` & `declared_bbox` bounds; unsupported built-in generators fail fast with `SCULTA_UNSUPPORTED_GENERATOR`.
2. **Coordinate & Anchor Parity**: Sculta GLB `_YUP_TO_ZUP` matches `geometry_python.py` `z_to_y` inverse; `catalytic_cycle` anchors project cleanly without errors; `preserve_aspect` matches across SVG and PPTX.
3. **Backwards Compatibility**: Legacy `y_mm >= 12` figures retain auto-title banner; Phase 1–9 suites and existing lookdev presets remain unaffected.
4. **Scientific Integrity**: `eg_label` disagrees check catches mismatched `cb - vb`; `delta_callout` derives `ΔΔG` strictly from plotted pathway numbers.

## Noise Reduction
- Skip pure style nitpicks. Merge findings sharing one root cause. Cite exact file paths and line numbers; distinguish verified facts from inferences.
