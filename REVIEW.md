# SciDrawing Review Contract · 0.5.1

- **Architecture**: Direction A Agent-native open scientific figure workflow (`free_canvas`, thin domain-agnostic `draw2d`/`studio3d`/anchor SDKs, 67 built-in molecules, 15 pure-2D editorial + 15 discipline flows, unified CLI & MCP `core|full`, atomic `deliver`, five-format export, standalone `scidrawing review`). L3 built-in models/layouts (18/42/15/12) are frozen (bug fixes only); no discipline-specific constructors in public SDKs.
- **Required Gates & Proof**:
  - Install & probe: `.venv/Scripts/python.exe -m pip install -e . --no-deps`, `scidrawing probe`, `sci-fig probe`.
  - Regression: `.venv/Scripts/python.exe tests/run_regression.py` (57 automated stages; Windows host QA covers Blender 4.3.2 Cycles, Chrome, and PowerPoint COM roundtrips).
  - Pure-2D gate: `examples/editorial_2d/build_editorial_2d.py` (`nature_double` 0 errors/warnings, `0` SVG `<image>`, `0` PPTX `<a:blip>`).
  - Release wheel: verify outside checkout (`28` full / `8` core MCP tools, `11` skill resources over stdio) with full wheel/HEAD parity.
- **Blocking Redlines**:
  1. Reject drive-relative, UNC, or escaping paths; keep `data_derived`, `schematic`, and `hypothetical` evidence distinct; never misrepresent metadata counts as full-text caption stats.
  2. Enforce fonts >= 6 pt, CVD contrast, 3-tier PowerPoint editability truth, README/docs count parity, and clean working tree (zero private thesis topics or local personal paths).
  3. **Wheel/HEAD parity**: built wheel contents, packaged skills, CLI/MCP entrypoints, and tests must match tracked `HEAD` with zero stale or omitted modules.
  4. **Delivery version consistency**: `deliver`/`figure_deliver` must enforce unified source, `*.anchors.json`, 5-format export, and `review_external_figure` version/hash parity on the actual export directory (never ship stale prior-revision artifacts).
  5. **No silent downgrade or missing approved text**: never silently downgrade native PPTX/SVG overlays to raster or real 3D to 2.5D without user confirmation; never drop/garble approved labels, formulas, or required disclosures (`text_manifest`).
  6. **Blind-test integrity**: cold-start unseen-prompt blind tests must run end-to-end with zero author hand-tuning of generated scripts, YAML, or PPTX.
- **Ignore Generated/Vendor Trees**: `build/`, `dist/`, `.venv/`, `vendor/`, `__pycache__/`. ([README](README.md) · [Regression](tests/run_regression.py))
