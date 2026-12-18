# Phase 18 review baseline

## Verify

- Run `.venv/Scripts/python.exe tests/run_regression.py` from the repository root.
- The Windows reference environment uses CPython 3.12, Blender 4.3.2, Chrome and PowerPoint COM. The runner reports unavailable optional Intel OSPRay checks separately.
- Rebuild each flagship in a fresh directory with `--quality publication`. Run `sci-fig audit <project> --journal nature_double --base-dir examples --strict` and require zero errors and warnings.
- Export PDF and 300 DPI PNG. Open the SVG in Chrome. Edit a native label and move a native overlay or an external panel in a PowerPoint copy, then save, reopen and export it.

## Review focus

- **Scientific evidence.** Verify data paths, checksums and sources. The perovskite CIF determines the coordinates for the complete periodic PbI₆ vertices. The device layers, surface grains and energy diagrams are illustrative.
- **Geometry and routing.** Check native/GLB composition, cut bounds, surface-scatter spacing and collisions, transparency, backend rejection and cache invalidation.
- **Vector boundaries.** Check ray-cast visibility and crop propagation for projected overlays. Verify that external SVG IDs and references are isolated and that forbidden elements, URLs and invalid asset paths are rejected.
- **Publication fidelity.** Check scaled text, colors, typography, effective PPI and native PowerPoint editability. Outlined external text remains unverified. An external SVG picture is movable as a whole in PowerPoint.

[Flagship instructions](README.md) · [Architecture](docs/architecture_v2.md) · [Regression entry point](tests/run_regression.py)
