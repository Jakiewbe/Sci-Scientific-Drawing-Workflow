---
name: publication-compliance
description: Check journal column dimensions, effective raster PPI, CVD accessibility, honest editable deliverable boundaries, and AI-assisted figure disclosure policies before manuscript submission.
---

# Publication Compliance Skill (L5 QA)

## Journal Dimension Presets (`sci-fig audit --journal <preset>`)
| Preset | Max Width (mm) | Max Height (mm) | Min Effective PPI | Preset Min Font | Source / Note |
|---|---:|---:|---:|---:|---|
| `nature_single` / `nature_double` | 89.0 / 183.0 | 170.0 | 300 | 5.0 pt (rec. 7.0 pt) | Nature Research Figure Guide |
| `acs_single` / `acs_double` | 84.67 / 177.8 | 232.83 | 300 | 6.0 pt (rec. 7.0 pt) | ACS Author Guidelines (single <= 240 pt; double 300–504 pt; height <= 660 pt incl. caption) |
| `science_single` / `science_double` | 55.0 / 175.0 | 230.0 | 300 | 6.0 pt (rec. 7.0 pt) | Typical ceiling; confirm exact journal guide |
| `ieee_single` / `ieee_double` | 88.9 / 181.9 | 240.0 | 300 | 6.0 pt (rec. 8.0 pt) | Typical ceiling; confirm exact journal guide |

> Note: The `sci-fig` IR validator enforces an engine-wide hard legibility floor of `6.0 pt` (`constraints.hard.min_font_pt >= 6.0`); `7.0 pt` is recommended for all callouts and sublabels.

## Submission checks for compiled projects (`sci-fig audit`)
1. Run `sci-fig audit <figure.project> --journal <preset>` (or MCP tool `audit`) and resolve **all `severity: "error"`** findings by routing each finding back to its owning layer (`L1_SEMANTICS` / `L2_COLOR_CVD` / `L3_RENDER` / `L4_LAYOUT` / `L5_PUBLICATION`).
2. Confirm **Color-Vision Deficiency (CVD)** safety across BOTH Deuteranopia and Protanopia: zero collisions (`ΔE_cvd >= 9.5` for all distinct semantic color pairs with `ΔE_normal >= 6.0`).
3. Confirm **Effective Raster Resolution**: every placed 3D raster panel must meet `>= 300 ppi` at its physical print width (`pixel_width / (panel_mm / 25.4)`).
4. Confirm **Scientific Provenance & AI Disclosure**:
   - Every `data_derived` structure binds an immutable input file + SHA-256 (`examples/data/*.cif`, etc.).
   - `provenance.journal_ai_policy_notice` is populated; authors MUST verify the target journal's current policy on AI-assisted procedural illustrations.
5. **Honest Editable Format & QA Scope Boundaries**:
   - `figure_editable.pptx` = native 2D layout, text, connectors, and shapes.
   - `figure_editable.svg` = layered hybrid SVG (`<g id="...">`), NOT equivalent to Adobe Illustrator native `.ai` engineering files.
   - `figure.project/` + `.blend`/`.glb` = complete reproducible source engineering archive.
   - `sci-fig audit` verifies static structural completeness, W3C PNG CRC/IEND integrity, effective PPI, and CSS font floors; full pixel-level rendering visibility (clip-paths, masks, occlusion) still requires visual inspection of headless Chromium SVG rasterization and PowerPoint export previews.

## Open route compatibility
Reference coordinates and built-in primitives are optional. Prefer the author's real assets and open routes, including `free_canvas`, external images or meshes, CJK font pairing, and `review_external_figure`.
