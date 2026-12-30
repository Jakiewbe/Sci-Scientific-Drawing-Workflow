---
name: sci-fig-workflow
description: Direction A Master Creation Skill — cold-start scientific figure creation, native-editable free_canvas composition, visual self-critique, and strict delivery.
---

# SciDrawing — Master Creation Skill

Open scientific figure workflow, native-editable SVG/PPTX compositor (`free_canvas`), and strict publication verifier for Coding Agents (Claude Code, Codex, Cursor, OpenCode, Antigravity).

**Anti-downgrade redline (反降级红线)**: Never collapse realistic 3D scenes, micrographs, or custom structures into placeholder boxes. Mix Routes 1–4 freely per panel:
- **Route 1 (External raster/photos)**: custom renders, SEM/TEM micrographs, text-free baseplates (`image` / `photo`).
- **Route 2 (External geometry/data)**: meshes (`mesh`), `.cif` (`crystal`), Origin/matplotlib/`draw2d` SVGs (`plot_svg`).
- **Route 3 (Optional quick primitives / 可选快速积木)**: frozen built-in models only when matching.
- **Route 4 (Direct review, 无需 YAML)**: review finished PPTX/SVG/PDF/PNG/TIFF via `scidrawing review <file>` or MCP `review_external_figure`.

## 5-Step Cold-Start Creation Protocol

### 1. Scientific Brief & Text Truth Manifest
- If under-specified, read `sci-fig://skills/figure-grill-interview` first to lock a `Figure Brief` (<= 5 questions).
- Lock core claim, reading path, column width (`nature_single` 89 mm / `nature_double` 183 mm / custom), and evidence tiers: `data_derived` (verified raw data/micrograph only — renders/AI never qualify), `schematic` (illustrative, must disclose), `hypothetical` (dashed + uncertain wording).
- Write `text_manifest.json` (v1) locking approved labels, formulas, units, disclosures, forbidden terms, and editability targets:
`{"version": 1, "required_labels": ["CO_{2}", "500 nm"], "required_disclosures": ["Schematic"], "forbidden_terms": ["TBD"], "editability": {"native_overlays": ["CO_{2}"], "panel_assets": ["panel.svg"]}}`
- Confirm **3-tier PPTX editability** expectations upfront (Step 5).

### 2. Environment Probe & Honest Modality Routing
Call `probe` (`scidrawing probe --redact-paths` / MCP `probe`) first, then route per panel:
- **Precision 2D / 2.5D isometric (zero Blender)**: author a domain script with `from sci_fig.draw2d import Canvas, IsoProjection`, call `mark_anchor(name, x_mm, y_mm)` and `save("panel.svg", anchors_path="panel.anchors.json")` for sanitizer-clean SVG + SHA-256 `*.anchors.json`. Keep labels/arrows out of the script for native Step 3 overlays.
- **Real 3D scientific scenes**:
  - Blender available -> script with `from sci_fig.studio3d import setup_studio, fit_camera, project_anchors, run_blender_script`; host runs `run_blender_script(...)` to emit RGBA PNG + tight-cropped SHA-256 `*.anchors.json`.
  - **Blender unavailable -> explicitly report `BACKEND_UNAVAILABLE` + install guidance and BLOCK. Ask user consent before switching to 2.5D (`draw2d.IsoProjection`); never silently downgrade.**
- **Biology / micrographs / meshes / Origin SVGs**: ingest directly via `image`, `photo`, `mesh` (`scidrawing mesh shoot`), `crystal`, or `plot_svg`.

### 3. Compose with Native Editable Overlays (`free_canvas`)
Compose in `layout: free_canvas` `flow.yaml`. Bind native `overlays` (`text`, `arrow`, `elbow_callout`, `legend`, `colorbar`, `scale_bar`, `ring`, `zoom_connector`, `divider`, `box`) via step `anchors_file: panel.anchors.json` + `{ref: <step_id>, anchor: <name>, offset_mm: [dx, dy]}` (`anchor` XOR `at`). Keep all text, formulas (`CO_{2}`, `Fe^{3+}`, `$x$`), arrows, legends, and colorbars native so SVG/PPTX stay editable.
- **M1 anchor rule**: steps with `anchors_file` require `fit: contain` without `crop_uv` or `auto_trim` (prevents silent mis-pointing).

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

### 4. Visual Self-Critique Loop (max 3 targeted rounds)
- Call MCP `figure_compose` (or `scidrawing flow build flow.yaml --out figure.project --autofix --write-back --debug-grid`).
- Inspect `preview` + top-5 `issues` (`{code, severity, id, target, message, region_mm?}`) and `out_dir/inspect_crops/` PNGs.
- Patch only flagged object IDs (`offset_mm`, `w_mm`, anchor, contrast) instead of rewriting scripts; cap at 3 rounds.

### 5. Atomic Strict Delivery & PPTX Revision
```sh
scidrawing deliver flow.yaml --out figure.project --manifest text_manifest.json --journal nature_double --dpi 600 --strict
scidrawing deliver flow.yaml --sync edited.pptx --out figure.project --manifest text_manifest.json --strict
```
- Over MCP (`scidrawing-mcp --profile core` / `sci-fig-mcp`), call `figure_deliver` (`project_dir` required; optional `flow_yaml`, `sync_pptx`, `manifest_file`, `export_dir`, `strict: true`). Never export after `sync` without rebuilding.
- Verify **`delivery_ready == True`** (strict audit + SVG geometry + `text_manifest` + actual-export `review_external_figure` + 5-format SHA-256 parity; failure keeps prior good `out_dir` intact).
- Report the **3-tier PPTX editability boundary**:
  1. **Tier 1 (Native editable in SVG & PPTX)**: all `overlays` (text, formulas, callouts, arrows, legends, colorbars, scale bars, rings, connectors) and native 2D primitives.
  2. **Tier 2 (Source-editable SVG + `whole_panel_movable` in PPTX)**: `draw2d` / Origin / matplotlib `plot_svg` panels (vector-editable in SVG/script; >=300 ppi movable panel in PPTX; overlays stay Tier 1 native).
  3. **Tier 3 (Script/mesh re-renderable + `whole_panel_movable` in PPTX)**: `studio3d` Blender renders, meshes, photos/micrographs (re-renderable via script/mesh; movable panel in SVG/PPTX; overlays stay Tier 1 native).

## Specialist Skills on Demand (`sci-fig://skills/<id>`)
Load the 10 specialist skills on demand (`figure-grill-interview` + 9 modular Design Skills):
- `sci-fig://skills/figure-grill-interview` — <=5-question Brief, `text_manifest.json`, modality plan
- `sci-fig://skills/scientific-semantics` — entities, relations, 3-tier evidence
- `sci-fig://skills/visual-narrative-composition` — reading path, hierarchy, whitespace
- `sci-fig://skills/semantic-color-lookdev` — CVD-safe palettes & lookdev
- `sci-fig://skills/reference-analysis` — layout/style grammar extraction
- `sci-fig://skills/typography-chem-notation` — font floors (>=6 pt), formulas, SI, WCAG
- `sci-fig://skills/publication-compliance` — column widths, PPI, editability, disclosure
- `sci-fig://skills/figure-critique-compliance` — L1–L5 audit & SVG/PPTX parity
- `sci-fig://skills/optoelectronic-device-figures` — perovskite/QD/thin-film devices
- `sci-fig://skills/biomedical-delivery-figures` — mRNA-LNP, carriers, membranes

## Quick reference
- **Open assets & overlays**: `image`, `photo`, `mesh`, `crystal`, `plot_svg`; `overlays` + `anchors_file` (`*.anchors.json`) + `{ref, anchor, offset_mm}` / `{ref, at}`.
- **CLI & MCP (`scidrawing setup-mcp --profile core`)**: `probe`, `figure_init` (`init`/`import`/`analyze-ref`), `figure_compose`, `figure_sync` (`sync`/`mesh shoot`), `figure_deliver` (`deliver`), `review_external_figure` (`review`), `critique_figure`, `list_models`, `preview`.
- **Optional L3 quick primitives** (frozen; query `list_models`, never force-fit): `beaker`, `core_shell_particle`, `nanosheet`, `porous_sphere`, `crystal`, `tube_furnace`, `interface`, `layered_device`, `nanocarrier`, `cell_membrane`, `separation_membrane`, `nanorod_array`, `band_diagram`, `energy_diagram`, `catalytic_cycle`, `plot_svg`, `molecule`, `schematic_scene`; styles: `flat`, `scientific_2.5d`, `soft_3d`, `realistic_3d`, `editorial_3d`, `cover`.
