# SciDrawing Workspace Guardrails

## 1. Product Identity & Non-Goals (不可违背边界)
- **Primary product goal (Direction A)**: AI Coding Agent end-to-end scientific figure creation (`prompt -> 2D/2.5D/real-3D original assets -> native editable SVG/PPTX -> publication delivery`), built on the open `free_canvas` native-editable compositor (SVG/PPTX/PDF/PNG/TIFF), thin domain-agnostic creation SDKs (`draw2d` / `studio3d` / named anchors), atomic strict delivery (`scidrawing deliver`), and zero-YAML standalone review (`scidrawing review` / MCP `review_external_figure`). See [architecture_v2.md](docs/architecture_v2.md).
- **Non-Goals (绝不做成什么)**:
  1. Never drift back into a closed template library. **L3 built-in 18 models (`BUILTIN_MODELS`), 42 2D primitives, 15 `FLOW_LAYOUTS` (14 legacy + `free_canvas`), and 12 `JOURNAL_LAYOUTS` are FROZEN** — bug fixes only; do NOT add a 19th discipline-specific model or new fixed business layout. **Forbid discipline-specific constructors in public SDKs** (e.g., no `draw_graphene`, `draw_cell`, `draw_chip` in `draw2d`/`studio3d`; every public SDK primitive must be domain-agnostic and reusable across ≥2 disciplines).
  2. Never downgrade a user's realistic 3D / external photo / custom asset figure into built-in placeholder boxes, and **never silently downgrade real 3D to 2.5D**. Always prioritize Routes 1–4 (`free_canvas` + original `draw2d`/`studio3d` assets or `external_image`/`external_mesh`/`external_svg` + native overlays). When real 3D is requested without a usable Blender runtime, emit an explicit actionable diagnostic and block; switch to a 2.5D fallback **only after explicit user confirmation**, with **no default paid cloud rendering**.
  3. Keep `README.md`, `README_EN.md`, `skills/sci-fig-workflow/SKILL.md`, and MCP `list_models` open-workflow-first on the first screen.

## 2. Three-Tier PPTX Editability Truth
Report editability honestly across all docs, skills, and delivery summaries (never over-promise flat raster decomposition):
1. **Native PPTX & SVG objects**: Text labels, chemical formulas/subscripts/superscripts, callouts, arrows, legends, colorbars, and simple shapes are directly editable native objects in PowerPoint and SVG.
2. **2D/2.5D SVG panels (`draw2d` / `plot_svg`)**: Vector source-editable in SVG (and regenerable from script) and movable/resizable as whole panels in PowerPoint, with native Tier-1 overlays anchored on top.
3. **Real 3D renders & meshes/photos (`studio3d` / `mesh` / `image`)**: Re-renderable via their Blender script or mesh/source asset and movable/resizable as whole panels in PowerPoint, with native Tier-1 overlays anchored on top.

## 3. Anti-Echo-Chamber Verification Anchor
- Major framework changes must stay verified against **both**:
  1. Real external open-access top-journal schematics under `examples/journal_benchmark_open/` using `layout: free_canvas` with **0 built-in discipline models** and **0 legacy fixed layouts**; and
  2. **Cold-start unseen-prompt blind tests** from an empty workspace (covering 2D/2.5D and real-3D/no-Blender paths) with **zero author hand-tuning**.
- Homepage benchmark figures must be genuine **scientific schematics, mechanisms, synthesis flows, or process diagrams** (not microscopy data collages or bioinformatics scatter/bar plots), 100% locally generated via deterministic code / Blender / Matplotlib with zero AI diffusion/watermarks and complete CC BY 4.0 attribution.

## 4. Privacy & Review Boundaries
- Never commit private/unpublished user thesis topics, proprietary experimental photos, or local personal folder paths into tracked files.
- Follow [REVIEW.md](REVIEW.md) (keep `REVIEW.md` ≤ 30 lines) and run relevant pytest gates before claiming completion.
