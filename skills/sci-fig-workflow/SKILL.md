---
name: sci-fig-workflow
description: Direction A Master Creation Skill — free_canvas creation, visual self-critique, and strict delivery.
---

# SciDrawing — Master Creation Skill

Open scientific figure workflow, native-editable `free_canvas` SVG/PPTX compositor & strict verifier.

**Anti-downgrade redline (反降级红线)**: Never collapse realistic 3D scenes, micrographs, or custom structures into placeholder boxes. Mix Routes 1–4 per panel:
- **Route 1 (Raster/photos)**: renders, micrographs, text-free baseplates (`image`/`photo`).
- **Route 2 (Geometry/data)**: meshes (`mesh`), `.cif` (`crystal`), Origin/matplotlib/`draw2d` SVGs (`plot_svg`).
- **Route 3 (可选快速积木)**: frozen built-in models only when matching.
- **Route 4 (Direct review, 无需 YAML)**: `scidrawing review <file>` or MCP `review_external_figure`.

## 5-Step Cold-Start Creation Protocol

### 1. Brief, Font Floor & Artwork Hygiene
- Under-specified? Load `sci-fig://skills/figure-grill-interview` (`Figure Brief`, <=5 questions).
- Lock claim, reading path, width (`nature_single` 89 / `nature_double` 183 mm / `custom`), and evidence (`data_derived`: raw data/micrograph only; `schematic`; `hypothetical`: dashed).
- **Font floor**: `min_font_pt` error floor 5–6 pt; strict `rec_font_pt` **`>= 7.0 pt`** (`nature_*`/`acs_*`/`science_*`/`custom`), **`>= 8.0 pt`** (`ieee_*`/`thesis_a4`/`slide_16x9`).
- **Artwork vs Report Metadata Hygiene**: NEVER stamp pipeline/fallback/compliance notes on rendered PNG/SVG artwork (ban `(hypothetical)`, duplicate `Schematic / Illustrative` stamps, or `(Cycles 3D script saved separately)`). Put provenance/fallback notes in the delivery report or caption; keep at most one subtle editorial disclosure.
- Write `text_manifest.json` (v1):
`{"version":1,"required_labels":["CO_{2}","500 nm"],"required_disclosures":["Schematic"],"forbidden_terms":["TBD"],"editability":{"native_overlays":["CO_{2}"],"panel_assets":["panel.svg"]}}`

### 2. Probe & Honest Modality Routing
Run `probe` (`scidrawing probe --redact-paths` / MCP `probe` — CLI already outputs JSON; no `--json` flag), then route per panel:
- **2D/2.5D (`draw2d`, zero Blender)**: `from sci_fig.draw2d import Canvas, IsoProjection`; call `mark_anchor(name, x_mm, y_mm)` + `save("panel.svg", anchors_path="panel.anchors.json")` for clean SVG + SHA-256 `*.anchors.json`. Keep labels/arrows native in Step 3.
  - **SDK facts**: `Canvas.clip_rect()` returns `"url(#id)"`; `draw2d.shade_hex(hex, factor)` takes multiplicative `factor >= 0`; tag washes/shading with `color_role="zone_tint"` or `color_role="shading"` so CVD audits focus on semantic entities.
  - **Organic Biology & Soft-Matter 2D**: Use curved contours (`Canvas.path`), pastel washes (`color_role="zone_tint"`), depth shading (`color_role="shading"`), `head_style: tbar` inhibition (`⊣`), and frameless whitespace — avoid thick outer frames or uniform black outlines on every lipid/cell.
- **Real 3D (`studio3d`)**: `from sci_fig.studio3d import setup_studio, fit_camera, project_anchors, run_blender_script` -> RGBA PNG + tight-cropped `*.anchors.json`. **No Blender -> emit `BACKEND_UNAVAILABLE` + install guidance and BLOCK; ask user consent before 2.5D (`draw2d.IsoProjection`); never silently downgrade.**
- **External assets**: `image`, `photo`, `mesh` (`scidrawing mesh shoot`), `crystal`, `plot_svg`.

### 3. Compose Native Overlays (`free_canvas`)
Compose `layout: free_canvas` `flow.yaml`. Bind native `overlays` via `anchors_file: panel.anchors.json` + `{ref: <step_id>, anchor: <name>, offset_mm: [dx, dy]}` (`anchor` XOR `at`). Keep text, formulas (`CO_{2}`), arrows, legends & colorbars native.
- **M1 `anchors_file` rule**: `fit: contain` (no `crop_uv`/`auto_trim`/`remove_bg`/`clip`) applies to **`image`/`photo` steps ONLY** (`plot_svg` rejects `fit` and uses `preserve_aspect: true` by default).
- **Overlay Cheatsheet** (required keys):
  - `text`: `pos`, `text`, `font_size_pt` (`>=7.0`/`8.0` strict); opt `align`, `w_mm`, `bg_color`, `bg_opacity`, `halo`
  - `arrow`: `from`, `to`; opt `bend_mm`, `dashed`, `bidirectional`, `head_style: arrow|tbar|none` (`tbar` = inhibition `⊣`), `start_head_style`
  - `elbow_callout`: `target`, `end` (or `end: auto`); opt `elbow`, `side`, `dot`, `halo`
  - `legend`: `pos`, `entries: [{kind: swatch|circle|line|dashed|arrow, label, color}]`; opt `direction` (`horizontal`|`vertical`), `cols`
  - `divider` (`from`, `to`), `colorbar` (`pos`, `w_mm`, `h_mm`, `stops`, `ticks`), `zoom_connector` (`from_box`, `to_ref`)
  - `scale_bar` (`pos`, `length_mm`, `label`), `ring` (`pos`, `r`/`rx`/`ry`), `box` (`pos`, `w`, `h`)

```yaml
layout: free_canvas
canvas_preset: nature_double
style: flat
font_family: Times New Roman
cjk_font_family: SimSun
steps:
  - {id: rig, asset: {model: image, image_file: rig.png, source_kind: render_3d, fit: cover}, x: 0, y: 0, w: 1, h: 1, z_index: 0}
  - {id: inlet, asset: {model: photo, image_file: inlet.png, evidence_type: schematic, clip: circle, fit: cover, crop_uv: [0.1, 0.1, 0.9, 0.9]}, x: 9, y: 28, w: 38, h: 30, z_index: 10}
overlays:
  - {id: title, type: text, pos: [10, 10], align: left, text: "CO_{2} Electrolysis\nSchematic", bg_color: '#FFFFFF', bg_opacity: 0.85, halo: true}
  - {id: flow_arrow, type: arrow, from: [45, 30], to: [75, 45], bend_mm: -8, dashed: true, bidirectional: true}
  - {id: bar, type: scale_bar, pos: [13, 66], length_mm: 18, label: '500 nm (demo)', position: below}
```

### 4. Visual Self-Critique (max 3 rounds)
Run `figure_compose` (or `scidrawing flow build flow.yaml --out figure.project --autofix --write-back --debug-grid`). Inspect `preview`, top-5 `issues` (`{code, severity, id, target, message, region_mm?}`), and `out_dir/inspect_crops/`; patch only flagged IDs (`offset_mm`, `w_mm`, anchor, contrast).

### 5. Atomic Strict Delivery & PPTX Revision
```sh
scidrawing deliver flow.yaml --out figure.project --manifest text_manifest.json --journal nature_double --dpi 600 --strict
scidrawing deliver flow.yaml --sync edited.pptx --out figure.project --manifest text_manifest.json --strict
```
- MCP (`scidrawing-mcp --profile core` / `sci-fig-mcp`): `figure_deliver` (`project_dir` required; opt `flow_yaml`, `sync_pptx`, `manifest_file`, `export_dir`, `strict: true`). Rebuild after `sync`; verify **`delivery_ready == True`** (failure keeps prior `out_dir`).
- **3-tier PPTX editability**:
  1. **Tier 1 (Native SVG & PPTX)**: all `overlays` & native 2D primitives.
  2. **Tier 2 (Editable SVG + `whole_panel_movable` PPTX)**: `draw2d`/Origin/matplotlib `plot_svg` (>=300 ppi; overlays stay Tier 1).
  3. **Tier 3 (Re-renderable + `whole_panel_movable` PPTX)**: `studio3d` renders, meshes, photos/micrographs (overlays stay Tier 1).

## Specialist Skills (`sci-fig://skills/<id>`)
Load 10 specialist skills on demand (`figure-grill-interview` + 9 modular Design Skills):
- `sci-fig://skills/figure-grill-interview` — <=5-question Brief, `text_manifest.json`, modality
- `sci-fig://skills/scientific-semantics` — entities, relations, evidence
- `sci-fig://skills/visual-narrative-composition` — reading path, hierarchy, whitespace
- `sci-fig://skills/semantic-color-lookdev` — CVD-safe palettes & lookdev
- `sci-fig://skills/reference-analysis` — layout/style extraction
- `sci-fig://skills/typography-chem-notation` — fonts (5–6 pt min; >=7.0/8.0 pt strict), SI, WCAG
- `sci-fig://skills/publication-compliance` — widths, PPI, editability, disclosure
- `sci-fig://skills/figure-critique-compliance` — L1–L5 audit & parity
- `sci-fig://skills/optoelectronic-device-figures` — perovskite/QD/thin-film
- `sci-fig://skills/biomedical-delivery-figures` — mRNA-LNP, carriers, membranes

## Quick reference
- **Open assets & overlays**: `image`, `photo`, `mesh`, `crystal`, `plot_svg`; `overlays` + `anchors_file` (`*.anchors.json`) + `{ref, anchor, offset_mm}` / `{ref, at}`.
- **CLI & MCP (`scidrawing setup-mcp --profile core`)**: `probe`, `figure_init`, `figure_compose`, `figure_sync`, `figure_deliver`, `review_external_figure`, `critique_figure`, `list_models`, `preview`.
- **Optional L3 primitives** (frozen; query `list_models`, never force-fit): `beaker`, `core_shell_particle`, `nanosheet`, `porous_sphere`, `crystal`, `tube_furnace`, `interface`, `layered_device`, `nanocarrier`, `cell_membrane`, `separation_membrane`, `nanorod_array`, `band_diagram`, `energy_diagram`, `catalytic_cycle`, `plot_svg`, `molecule`, `schematic_scene`; styles: `flat`, `scientific_2.5d`, `soft_3d`, `realistic_3d`, `editorial_3d`, `cover`.
