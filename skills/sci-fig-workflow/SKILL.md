---
name: sci-fig-workflow
description: Build and revise transparent scientific assets, materials preparation diagrams and mechanism figures from a short brief with SciDrawing. Use Figure IR and sci-fig-mcp for advanced editing.
---

# Materials and chemistry figures

Use `scidrawing` as the primary CLI. The compatibility alias `sci-fig` accepts the same arguments.

1. Identify the object, visible transformation, view, color constraints and output. Default to a transparent soft_3d schematic. Preserve provided chemical identities. Omit missing temperatures, times, barriers and measured values.
2. For one asset write a short YAML or JSON file. For a sequence write a flow with ordered steps, each containing an asset path relative to the flow or an inline mapping. Use one style for the flow. Keep seeds stable during edits.
3. Lock the scientific structure and seed first. When the look is open, use `scidrawing asset explore particle.yaml --vary view --out build/views` or `scidrawing flow explore flow.yaml --vary layout --out build/layouts`. Show the contact_sheet.jpg and let the author choose. For a reference, use `scidrawing analyze-ref ref.png --paper-style-out paper_style.yaml` and inspect source_ref for color vision warnings.
4. Run `scidrawing asset pick build/views B --quality preview --out build/particle`. Inspect the PNG on white and light gray for clipping, glass edges, section faces and arrow direction. Repeat with --set, review compare_latest.jpg and use `scidrawing asset history build/particle` or `scidrawing asset revert build/particle r001`. The same commands work for flow. Reapply earlier overrides when starting from the same variant. Preserve locked or manually edited work.
5. Pick the approved version with --quality final and --save-style paper_style.yaml. Reuse with --paper-style paper_style.yaml. Explicit colors stay fixed. Deliver the final PNG and source spec with data/. For flows include assets_standalone/, editable SVG and PPTX, PDF and figure_300dpi.png. Distinguish movable 3D pictures from native text and arrows.

When a request is still a vague scientific description, first read `sci-fig://skills/figure-grill-interview` and produce a confirmed Figure Brief. The standard agent loop is `explore` → `inspect_render` on white and light-gray backgrounds → user `pick` → targeted `--set` edits with `compare_latest.jpg` → save and reuse `paper_style.yaml`. MCP exposes the same loop through `asset_*`, `flow_*`, `paper_build`, `list_models`, and `inspect_render`. All MCP paths remain workspace-relative.

```yaml
model: core_shell_particle
title: Oxide core with carbon coating
style: soft_3d
core:
  material: porous_oxide
  morphology: irregular_sphere
  porosity: 0.25
  radius: 0.66
shell:
  material: translucent_carbon
  thickness: 0.10
  opacity: 0.80
cutaway: quarter
azimuth: 18
elevation: 25
seed: 43
background: transparent
```

```sh
scidrawing asset build particle.yaml --out build/particle --quality preview
scidrawing asset build particle.yaml --out build/particle --set shell.thickness=0.15 --quality final
scidrawing flow build flow.yaml --out build/process --quality preview
scidrawing flow build flow.yaml --out build/process --set 2.condition="Ar / H₂" --quality final
```

## Quick reference

For specialist layouts, the 9 modular Design Skills include optoelectronic-device-figures and biomedical-delivery-figures. Read the relevant one when adapting a device or delivery system.

| model | Useful fields |
| --- | --- |
| beaker | liquid_fill, liquid_color, particles, vortex, stirrer, graduations, dropper |
| tube_furnace | coils, direction (left or right), body_color, sample_color |
| core_shell_particle | core.porosity, shell.thickness, shell.opacity, cutaway |
| porous_sphere | radius, porosity, pore_radius, hollow, morphology |
| nanosheet | layers, layer_gap, wrinkle_amplitude, curl, loading, particle_radius |
| crystal | cif, source, supercell, defect, site or polyhedra |
| interface | film_thickness, grains, ion_radius, ion_color, electrode_color |
| layered_device | layers (one or more), scatter.layer (existing layer id, defaults to top) |
| nanocarrier | core, shell, cutaway, ligands, ligand_color, cargo (rna_helix or drug_beads), cargo_color |
| cell_membrane | organic_style, undulation, n_lipids |
| separation_membrane | layers, pore_rows, pore_cols, pore_radius, contaminants, water_count |
| nanorod_array | grid, shape, spacing, height |
| band_diagram | layers |
| energy_diagram | states, pathways |
| catalytic_cycle | steps |
| plot_svg | svg_file, plotting_tool, background |
| molecule | smiles 或 atoms/bonds、display、highlight_atoms、highlight_bonds |
| schematic_scene | items、title，用于原生 SVG/PPTX 机理元件 |

`catalytic_cycle.steps` 可复用 `molecule` 的短 DSL（`smiles` 或显式 `atoms`/`bonds`）定义循环中间体，避免依赖固定吸附物种名称。

Styles are flat, scientific_2.5d, soft_3d, realistic_3d and cover. Choose row, two_rows, quad_grid, or one of the 8 journal layouts (hero_detail_plot, triptych_wide, hero_loupe_band, top_flow_bottom_plot, science_banner_split, asymmetric_right_hero, serpentine_2x2, dual_3d_wide_plot) with journal_style (nature, science, advanced_materials, minimal, editorial_card). Each step accepts name, subtitle, condition, arrow (solid, dashed, none), chrome (none, frame, card, underline, loupe), zoom_box, callouts, and a set mapping of dotted parameters. Step numbers start at 1. Use quoted hex colors. Use schematic for generated shapes and data_derived for the CIF lattice. A proposed defect marks a site on an intact lattice unless remove_vacancy_atom is explicitly enabled. Avoid attributing that defect to the CIF.

See examples/showcase_v3/flow.yaml and docs/quick_modeling_guide.md in a source checkout. The short workflow commands are available both via CLI and via `sci-fig-mcp` (`asset_*`, `flow_*`, `paper_build`, `list_models`, `inspect_render`). For explicit Figure IR, use `sci-fig-mcp` within its configured workspace or use scidrawing validate, build, audit, lock, edit and export. Use the full IR for custom geometry, journal profiles, external_svg panels and manual placements. Keep original source files intact.

For Phase 32 schematic panels, use `text_callout`, `reaction_profile_mini`, and `transfer_arc` for editable annotations and energy/charge paths. Prefer `molecule_inline` with `display: skeletal` for inline intermediates. Run `critique_figure` after `flow_build` and resolve composition warnings before publication export.

## Release-ready editorial 2D path

For a pure 2D Nature-style figure, start with `figure-grill-interview`, then use `examples/editorial_2d/` or author a short `FlowSpec`. The three release samples build without Blender and emit native SVG/PPTX. Keep every label at or above 6 pt. Check `critique_figure` before publication and confirm SVG has no `<image>` and PPTX has no `<a:blip>`.
