# SciDrawing Workspace Guardrails

## 1. Product Identity & Non-Goals (不可违背边界)
- **Core identity**: Open scientific figure workflow, `free_canvas` native-editable compositor (SVG/PPTX/PDF/PNG/TIFF), and zero-YAML standalone review (`scidrawing review` / MCP `review_external_figure`). See [architecture_v2.md](docs/architecture_v2.md).
- **Non-Goals (绝不做成什么)**:
  1. Never drift back into a closed template library. **L3 built-in 18 models (`BUILTIN_MODELS`), 42 2D primitives, 15 `FLOW_LAYOUTS` (14 legacy + `free_canvas`), and 12 `JOURNAL_LAYOUTS` are FROZEN** — bug fixes only; do NOT add a 19th discipline-specific model or new fixed business layout. When a complex figure is hard to draw, upgrade L1/L2 open-canvas primitives, overlays, or external asset ingestion instead.
  2. Never downgrade a user's realistic 3D / external photo / custom asset figure into built-in placeholder boxes. Always prioritize Routes 1–4 (`free_canvas` + `external_image`/`external_mesh`/`external_svg` + native overlays).
  3. Keep `README.md`, `README_EN.md`, `skills/sci-fig-workflow/SKILL.md`, and MCP `list_models` open-workflow-first on the first screen.

## 2. Anti-Echo-Chamber Verification Anchor
- Major framework changes must stay verified against real external open-access top-journal schematics under `examples/journal_benchmark_open/` using `layout: free_canvas` with **0 built-in discipline models** and **0 legacy fixed layouts**.
- Homepage benchmark figures must be genuine **scientific schematics, mechanisms, synthesis flows, or process diagrams** (not microscopy data collages or bioinformatics scatter/bar plots), 100% locally generated via deterministic code / Blender / Matplotlib with zero AI diffusion/watermarks and complete CC BY 4.0 attribution.

## 3. Privacy & Review Boundaries
- Never commit private/unpublished user thesis topics, proprietary experimental photos, or local personal folder paths into tracked files.
- Follow [REVIEW.md](REVIEW.md) (keep `REVIEW.md` ≤ 30 lines) and run relevant pytest gates before claiming completion.
