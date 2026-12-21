# SciDrawing review baseline · Phases 19–35

## Verify

- From the repository root run `.venv/Scripts/python.exe -m pip install -e . --no-deps`. Check both `scidrawing probe` and the compatibility alias `sci-fig probe`.
- Run `.venv/Scripts/python.exe tests/run_regression.py --only phase4,phase19,phase20,phase21,phase22,phase23,phase24,phase25,phase26,phase27,phase28,phase29,phase30,phase31,phase32,phase33,phase34,phase35`.
- For vector changes also run `--only phase5,phase6,phase8,phase9,phase17a,phase18a`. Use the full runner for release QA.
- The Windows reference environment uses CPython 3.12, Blender 4.3.2, Chrome and PowerPoint COM. The runner reports unavailable optional Intel OSPRay checks separately.
- Rebuild each flagship in a fresh directory with `--quality publication`. Run `scidrawing audit <project> --journal nature_double --base-dir examples --strict` and require zero errors and warnings.
- Export PDF and 300 DPI PNG. Open the SVG in Chrome. Edit a native label and move a native overlay or an external panel in a PowerPoint copy, then save, reopen and export it.

## Review focus

- **19–20.** Validate AssetSpec YAML and JSON, dotted edits, material sections, cut faces and CIF site markers against Figure IR v1.1.0.
- **21–22.** Check all five styles, SVG and PowerPoint control points, CPU preview, transparent crops and pixel reuse after edits.
- **23–24.** Run FlowSpec builds and documented recipes. Rebuild saved specs in fresh directories and check exported PNG, PDF and editable panels.
- **25.** Check the eight journal layouts, panel letters, mixed plots and callouts. Exercise all five material models in both native vector styles, including one-layer devices and invalid scatter targets.
- **26.** Check reference provenance, both CVD distances, explicit color priority, portable picks, worker reuse and layout cache hits. Revert a snapshot and verify unchanged IR edit locks.
- **27.** Check all 15 parameterized models under `paper_style` (`plot_svg` untouched), flow `finish`/`lighting` exploration cache hits, `paper build` containment/IDs/single-worker/warm-rebuild, and `disciplines_v3` 03/04 PowerPoint COM roundtrip.
- Follow with `--only phase2,phase7,phase9,phase17a,phase18a`. Inspect contact_sheet.jpg, compare_latest.jpg and paper_board.jpg.
- **Containment.** Reject drive-relative paths, UNC, escaping links and sandbox violations before copying data. Check saved external SVG inputs and explicit export failures.
- **Scientific evidence.** Verify data paths, checksums and sources. The perovskite CIF determines the coordinates for the complete periodic PbI₆ vertices. The device layers, surface grains and energy diagrams are illustrative.
- **Geometry and routing.** Check native/GLB composition, cut bounds, surface-scatter spacing and collisions, transparency, backend rejection and cache invalidation.
- **Vector boundaries.** Check ray-cast visibility and crop propagation for projected overlays. Verify that external SVG IDs and references are isolated and that forbidden elements, URLs and invalid asset paths are rejected.
- **Publication fidelity.** Check scaled text, colors, typography, effective PPI and native PowerPoint editability. Outlined external text remains unverified. An external SVG picture is movable as a whole in PowerPoint.

[Flagship instructions](README.md) · [Architecture](docs/architecture_v2.md) · [Regression entry point](tests/run_regression.py)
## Phases 28–33
- Phase 28 covers paper-style semantics, MCP workflow, model catalogue and render inspection. Phase 29 covers normalized mechanism canvases, evidence-aware reversible topology, native molecule/schematic vectors, catalytic centers and paper-style inheritance. Phase 30 covers native SVG/PPTX fallback, scientific symbols, font metrics, collision guards and publication samples.
- Phase 31–32 cover fallback molecules, editable skeletal artwork, reaction profiles, transfer arcs, composition diagnostics and grill-me guidance; keep hypothetical connections dashed. Phase 33 adds six gradient/highlight scientific composites, four journal palettes, and frameless `continuous_process` stages. Phase 34 adds Nature editorial pastel primitives, `label_position`, deterministic native SVG/PPTX geometry, and zero-image vector checks. Phase 35 closes the release path with three repository-owned 2D samples, bilingual workflow banners, facts-checked README entry points, and release guards.
