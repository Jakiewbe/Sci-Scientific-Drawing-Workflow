# SciDrawing review baseline · 0.3.0 · Phases 1–41

## Verify
- Run `.venv/Scripts/python.exe -m pip install -e . --no-deps`, `scidrawing probe`, and `sci-fig probe`.
- Run `.venv/Scripts/python.exe tests/run_regression.py`.
- Rebuild all 15 pure 2D editorial samples via `examples/editorial_2d/build_editorial_2d.py` and require `nature_double` zero errors/warnings, `0` SVG `<image>`, and `0` PPTX `<a:blip>`.
- Check external `plot_*.svg` hashes, native text, containment, and all 15 discipline flows (`01..15`).
- Windows host checks use CPython 3.12, Blender 4.3.2 Cycles CPU, Chrome, and PowerPoint COM roundtrips.

## Review focus
- **19–25.** Validate AssetSpec/FlowSpec YAML, materials, CIF markers, 8 journal layouts, plots, and callouts.
- **26–30.** Check paper styles, cache reuse, mechanism topology, native SVG/PPTX embedding, and collision guards.
- **31–34.** Check 67 built-in molecules, skeletal artwork, reaction profiles, transfer arcs, and Nature editorial pastel primitives.
- **35.** Check `circular_loupe` inset scale bar (`arrow=False`), `voronoi_mosaic` grain-boundary paths (zero text collision, exterior labels), bilingual workflow banners, PEP 639 packaging, and README/docs count parity.
- **36.** Check 15 pure 2D editorial templates, 15 3D/hybrid discipline flows (`09..15` Blender Cycles + clean plot legends + 3D polyhedra), `bullet_summary` >= 3.6 mm pitch, and reproducible 2,500-paper Europe PMC corpus (`docs/research/journal_visual_corpus.json`).
- **37–41.** Verify all seven credited comparisons, free-canvas anchors, declarative layout/autofix, PPTX bridge, fast preview, unified CLI/MCP facades, five formats and independent review.
- **Release.** Verify the installed wheel outside the checkout, 28 tool schemas (8 in `--profile core`) and 11 skill resources over stdio. Run all 50 automated stages plus Chrome and PowerPoint host QA.
- **Containment & evidence.** Reject drive-relative/UNC/escaping paths; keep `data_derived`, `schematic`, and `hypothetical` distinct; never misrepresent metadata counts as full-text caption statistics.
- **Fidelity.** Verify fonts >= 6 pt, CVD contrast, PowerPoint native shape editability, and clean working tree.

[README](README.md) · [Corpus Report](docs/journal_visual_corpus_report.md) · [Regression Runner](tests/run_regression.py)
