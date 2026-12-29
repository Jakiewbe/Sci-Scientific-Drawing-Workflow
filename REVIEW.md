# SciDrawing Review Contract · 0.4.2

- **Architecture**: Open scientific figure workflow (`free_canvas`, 67 built-in molecules, 15 pure-2D editorial + 15 discipline flows, unified CLI & MCP `core|full`, five-format export, standalone `scidrawing review`). L3 built-in models/layouts are frozen (bug fixes only).
- **Required Gates & Proof**:
  - Install & probe: `.venv/Scripts/python.exe -m pip install -e . --no-deps`, `scidrawing probe`, `sci-fig probe`.
  - Regression: `.venv/Scripts/python.exe tests/run_regression.py` (57 automated stages; Windows host QA covers Blender 4.3.2 Cycles, Chrome, and PowerPoint COM roundtrips).
  - Pure-2D gate: `examples/editorial_2d/build_editorial_2d.py` (`nature_double` 0 errors/warnings, `0` SVG `<image>`, `0` PPTX `<a:blip>`).
  - Release wheel: verify outside checkout (`28` full / `8` core MCP tools, `11` skill resources over stdio).
- **Blocking Redlines**:
  1. Reject drive-relative, UNC, or escaping paths; keep `data_derived`, `schematic`, and `hypothetical` evidence distinct; never misrepresent metadata counts as full-text caption stats.
  2. Enforce fonts >= 6 pt, CVD contrast, PowerPoint native shape editability, README/docs count parity, and clean working tree (zero private thesis topics or local personal paths).
- **Ignore Generated/Vendor Trees**: `build/`, `dist/`, `.venv/`, `vendor/`, `__pycache__/`. ([README](README.md) · [Regression](tests/run_regression.py))
