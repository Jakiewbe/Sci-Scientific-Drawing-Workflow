---
name: sci-fig-workflow
description: Open scientific figure workflow for external imagery, meshes, native labels, optional primitives and design review.
---

# Open scientific figure workflows

SciDrawing 是开放式科研绘图工作流与合成、审计框架。内置 18 个模型和 42 个 2D 原语仅是可选快速积木库。先看作者已有素材、需要保留的科学细节和交付格式，再选路线。不同面板可以自由组合。

- **Route 1 · 写实底图与实物照片**。遇到定制仪器、光学或 SEM/TEM 实拍、非周期缺陷、局部反应或 C4D/VESTA/AI 质感要求，用合适的外部工具准备无字底图和独立照片。用 `layout: free_canvas`、`model: image` 或 `model: photo`、`z_index`、`crop_uv` 和 `overlays` 排版。文字和箭头全部保留为 SVG/PPTX 原生元素，底图和照片仍是图片。按最终毫米尺寸核对有效 PPI，运行 `audit`、`critique_figure` 或 `scidrawing review finished.pptx`。
- **Route 2 · 外部模型与科学数据**。已有 GLB、glTF、OBJ、STL 时选 `mesh` 统一布光，CIF 用 `crystal`，Origin 或 matplotlib 的纯矢量 SVG 用 `plot_svg`。保留原始文件和证据说明。SVG 图表在 PPTX 中整体移动。
- **Route 3 · 可选快速积木**。烧杯、管式炉、核壳、层叠器件、能带、能垒、催化循环或纯 2D 机理图与库中结构吻合时，用 `list_models` 查询参数并预览。
- **Route 4 · 仅参考工作流**。作者在 PPT、Illustrator、Blender 或 C4D 自行作图时，只提供科学访谈、证据分级、配色、字号、CVD 检查和终稿审阅。无需 YAML 或编译，直接使用 `scidrawing review finished.pptx` 或 MCP `review_external_figure`。

**反降级红线**。永远不得为了套用内置模型把复杂写实仪器、实验照片或局部重构晶体降级为方块或框线流程图。积木不匹配时主动切换到 Route 1、Route 2 或 Route 4。渲染和 AI 底图最高只标 `schematic`。只有确有来源的实拍或显微图才可声明 `data_derived`。模拟照片也要显式标为示意。

## Route 1 · 混排起点

在 `examples/journal_benchmark_open/06_bilingual_process_3d/` 中可参考如下自由画布 FlowSpec（模拟视图需明确声明示意等级；实拍照片请填写真实来源，标尺须按原始图像标定）。

```yaml
layout: free_canvas
canvas_preset: nature_double
style: flat
font_family: Times New Roman
cjk_font_family: SimSun
steps:
  - {asset: {model: image, image_file: rig.png, source_kind: render_3d, fit: cover}, x: 0, y: 0, w: 1, h: 1, z_index: 0}
  - {asset: {model: photo, image_file: inlet.png, evidence_type: schematic, clip: circle, fit: cover, crop_uv: [0.1, 0.1, 0.9, 0.9]}, x: 9, y: 28, w: 38, h: 30, z_index: 10}
overlays:
  - type: text
    pos: [10, 10]
    align: left
    text: |-
      串联电解 / CO_{2}
      模拟视图 / Schematic
    bg_color: '#FFFFFF'
    bg_opacity: 0.8
    corner_radius_mm: 2
    halo: true
  - {type: arrow, from: [45, 30], to: [75, 45], bend_mm: -8, dashed: true, bidirectional: true}
  - {type: scale_bar, pos: [13, 66], length_mm: 18, label: '500 nm (demo)', position: below}
```

```sh
scidrawing init assets_folder/ --journal nature_double --out flow.yaml
scidrawing import draft.pptx --out imported_fig --journal nature_double
scidrawing preview flow.yaml
scidrawing flow build flow.yaml --autofix --write-back --quality final --out figure.project
scidrawing sync edited.pptx --to flow.yaml
scidrawing mesh shoot model.glb --out shots/ --preset journal_studio
scidrawing analyze-ref ref.png --skeleton-out skeleton.yaml
scidrawing review figure.project/figure_editable.pptx --journal nature_double
```

Over MCP (`scidrawing-mcp --profile core`), prefer the 4 high-cohesion Facade tools: `figure_init` (folder / PPTX / ref_image), `figure_compose` (build + autofix + critique), `figure_sync` (`pptx_sync` / `mesh_shoot`), and `figure_deliver` (audit + export + 5-format review), configured via `scidrawing setup-mcp --client <client> --profile core`.

## 构建与迭代（按需）

Use `scidrawing` as the primary CLI. The compatibility alias `sci-fig` accepts the same arguments. `layout: free_canvas` supports explicit millimetre or normalized placement, crop_uv, native rings, scale bars, multiline labels, curved arrows and CJK font pairing.

1. Identify the object, visible transformation, view, color constraints and output. Choose the route that preserves the requested detail. Preserve provided chemical identities. Omit missing temperatures, times, barriers and measured values.
2. For a compiled asset write a short YAML or JSON file. For a sequence write a flow with ordered steps, each containing an asset path relative to the flow or an inline mapping. Use one style for the flow. Keep seeds stable during edits.
3. Lock the scientific structure and seed first. When the look is open, use `scidrawing asset explore particle.yaml --vary view --out build/views` or `scidrawing flow explore flow.yaml --vary layout --out build/layouts`. Show the contact_sheet.jpg and let the author choose. For a reference, use `scidrawing analyze-ref ref.png --paper-style-out paper_style.yaml` and inspect source_ref for color vision warnings.
4. Run `scidrawing asset pick build/views B --quality preview --out build/particle`. Inspect the PNG on white and light gray for clipping, glass edges, section faces and arrow direction. Repeat with --set, review compare_latest.jpg and use `scidrawing asset history build/particle` or `scidrawing asset revert build/particle r001`. The same commands work for flow. Reapply earlier overrides when starting from the same variant. Preserve locked or manually edited work.
5. Pick the approved version with --quality final and --save-style paper_style.yaml. Reuse with --paper-style paper_style.yaml. Explicit colors stay fixed. Deliver the final PNG and source spec with data/. For flows include assets_standalone/, editable SVG and PPTX, PDF and figure_300dpi.png. Distinguish movable 3D pictures from native text and arrows.

When a request is still a vague scientific description, first read `sci-fig://skills/figure-grill-interview` and produce a confirmed Figure Brief. The optional preview loop is `explore` → `inspect_render` on white and light-gray backgrounds → user `pick` → targeted `--set` edits with `compare_latest.jpg` → save and reuse `paper_style.yaml`. MCP exposes the same loop through `asset_*`, `flow_*`, `paper_build`, `list_models`, and `inspect_render`. All MCP paths remain workspace-relative.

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

### ① 开放资产与自由画布

| Open asset / canvas route | Useful fields |
| --- | --- |
| image / photo | image_file, crop_uv, clip, fit, source_kind |
| mesh | mesh_file, auto_center, normalize_scale, preserve_materials |
| plot_svg | svg_file, plotting_tool, background |
| crystal | cif, supercell, site, polyhedra |
| free_canvas overlays | multiline text, align, bg_opacity, halo, curved dashed arrow, ring, scale_bar |
| layer anchors | `pos`, `from`, `to`, `target`, `end`, `elbow` accept `{ref: pore_inset, at: [0.52, 0.48], offset_mm: [0, 1]}` in the displayed layer rectangle |
| grid preview | `scidrawing flow build flow.yaml --out figure.project --debug-grid` writes a separate 10 mm `debug_grid.jpg` |
| init / import / sync / preview | `scidrawing init <dir>`, `import <pptx> --out <dir>`, `sync <pptx> --to flow.yaml`, `preview flow.yaml`, and `flow build --autofix --write-back` |
| mesh shoot / skeleton | `scidrawing mesh shoot <mesh> --out <dir>` renders studio RGBA views; `analyze-ref <img.png> --skeleton-out skel.yaml` extracts a non-overlapping layout skeleton |
| MCP Facades (`--profile core`) | `figure_init`, `figure_compose`, `figure_sync`, `figure_deliver` (+ `review_external_figure`, `critique_figure`, `list_models`, `probe`) |
| elbow_callout | `target`, optional `elbow`, `end`, `side`, multiline `text`, `dot`, `arrow`, `halo` |
| legend | `pos`, `entries` (swatch, circle, line, dashed, arrow), `direction`, `cols`, optional background and border |
| colorbar | `pos`, `w_mm`, `h_mm`, `orientation`, 2–7 `stops`, normalized `ticks`, `title`, `unit`. Use `display_unit` for a literal mm label. |
| zoom_connector | `from_box: {ref: bulk, uv: [0.2, 0.2, 0.6, 0.6]}` or [x,y,w,h], `to_ref` selects the rectangular or circular inset |
| review | `scidrawing review figure.project --journal nature_double` checks SVG, PPTX, PDF, PNG and TIFF together. A single file also works with CLI or MCP `review_external_figure`. |

### ② 可选内置快速积木（18 个模型，仅按需选用，禁止硬套）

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

Styles are flat, scientific_2.5d, soft_3d, realistic_3d, editorial_3d and cover. Choose row, two_rows, quad_grid, or one of the 8 journal layouts (hero_detail_plot, triptych_wide, hero_loupe_band, top_flow_bottom_plot, science_banner_split, asymmetric_right_hero, serpentine_2x2, dual_3d_wide_plot) with journal_style (nature, science, advanced_materials, minimal, editorial_card). Each step accepts name, subtitle, condition, arrow (solid, dashed, none), chrome (none, frame, card, underline, loupe), zoom_box, callouts, and a set mapping of dotted parameters. Step numbers start at 1. Use quoted hex colors. Use schematic for generated shapes and data_derived for the CIF lattice. A proposed defect marks a site on an intact lattice unless remove_vacancy_atom is explicitly enabled. Avoid attributing that defect to the CIF.

See examples/showcase_v3/flow.yaml and docs/quick_modeling_guide.md in a source checkout. The short workflow commands are available both via CLI and via `sci-fig-mcp` (`asset_*`, `flow_*`, `paper_build`, `list_models`, `inspect_render`). For explicit Figure IR, use `sci-fig-mcp` within its configured workspace or use scidrawing validate, build, audit, lock, edit and export. Use the full IR for custom geometry, journal profiles, external_svg panels and manual placements. Keep original source files intact.

For Phase 32 schematic panels, use `text_callout`, `reaction_profile_mini`, and `transfer_arc` for editable annotations and energy/charge paths. Prefer `molecule_inline` with `display: skeletal` for inline intermediates. Run `critique_figure` after `flow_build` and resolve composition warnings before publication export.

## Release-ready editorial 2D path

For a pure 2D Nature-style figure, start with `figure-grill-interview`, then use `examples/editorial_2d/` or author a short `FlowSpec`. The three release samples build without Blender and emit native SVG/PPTX. Keep every label at or above 6 pt. Check `critique_figure` before publication and confirm SVG has no `<image>` and PPTX has no `<a:blip>`.
