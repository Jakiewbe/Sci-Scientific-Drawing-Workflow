<p align="center">
  <img src="assets/hero_banner.jpg" alt="SciDrawing — Parametric 3D/2D Scientific Illustration and Multi-Panel Journal Engine" width="100%" />
</p>
<p align="center">
  <img src="https://img.shields.io/badge/version-0.1.0-1D4ED8?style=flat-square" alt="Version 0.1.0" />
  <img src="https://img.shields.io/badge/Blender_Cycles-4.3%2B%20(CPU%20verified)-0F766E?style=flat-square" alt="Blender Cycles 4.3+ CPU verified" />
  <img src="https://img.shields.io/badge/models-16%203D%2F2D%20%C2%B7%205%20Styles-334155?style=flat-square" alt="16 3D/2D Models · 5 Styles" />
  <img src="https://img.shields.io/badge/layouts-8%20Journal%20%C2%B7%205%20Profiles-0369A1?style=flat-square" alt="8 Journal Layouts · 5 Profiles" />
  <img src="https://img.shields.io/badge/MCP-9%20Tools%20%C2%B7%2010%20Skills-4338CA?style=flat-square" alt="9 MCP Tools · 10 Skills" />
  <img src="https://img.shields.io/badge/regression-31%20Suites-047857?style=flat-square" alt="31 Regression Suites" />
  <img src="https://img.shields.io/badge/license-MIT%20%2F%20GPL--3.0%20(worker)-475569?style=flat-square" alt="MIT / GPL-3.0 worker" />
</p>

<p align="center">
  <a href="README.md">简体中文</a> &nbsp;|&nbsp; <strong>English</strong>
</p>

<p align="center">
  <a href="#why"><strong>Why SciDrawing</strong></a> &nbsp;·&nbsp;
  <a href="#quickstart"><strong>Quick Start</strong></a> &nbsp;·&nbsp;
  <a href="#capabilities"><strong>Capabilities</strong></a> &nbsp;·&nbsp;
  <a href="#disciplines"><strong>8-Discipline Gallery</strong></a> &nbsp;·&nbsp;
  <a href="#showcase"><strong>Base Assets &amp; Styles</strong></a> &nbsp;·&nbsp;
  <a href="#flagships"><strong>Full IR Flagships</strong></a> &nbsp;·&nbsp;
  <a href="#performance"><strong>CPU Benchmarks</strong></a> &nbsp;·&nbsp;
  <a href="#compatibility"><strong>Requirements &amp; Limits</strong></a> &nbsp;·&nbsp;
  <a href="#structure"><strong>Repository Layout</strong></a> &nbsp;·&nbsp;
  <a href="#mcp"><strong>Edits, Locks &amp; MCP</strong></a>
</p>

<p align="center">
  Write 15–30 lines of YAML for lab apparatus, core–shell cutaways, CIF lattices, and reaction workflows. Render transparent 3D assets locally with Blender Cycles, then compose editable <code>SVG</code>, <code>PPTX</code>, and 300 DPI print figures.<br/>
  Runs on an ordinary 16 GB CPU-only laptop: editing text triggers zero 3D re-renders, and editing one step re-renders only that step.
</p>

---

<a id="why"></a>

## Why SciDrawing Exists

Making schematic and mechanism figures for papers usually gets stuck in one of three places. Modeling from scratch in Blender or C4D takes too long. Text-to-image generators cannot handle local revisions—thickening a shell or fixing two labels forces a full redraw, and small text breaks. Dropping raster pictures into PowerPoint leaves you with one flat bitmap where nothing moves and fonts cannot be changed.

`SciDrawing` takes a different route. You describe geometry parameters and panel layouts in a short YAML file, which compiles cleanly into `Figure IR v1.1.0` and hands off to real Blender Cycles and a vector compositor. Four ground rules keep the workflow practical:

| Everyday Bottleneck | How `SciDrawing` Handles It | Hard Boundaries |
| :--- | :--- | :--- |
| **3D modeling takes too long** | Pick from 16 parameterized 3D/2D models, 8 journal layouts, and 5 styles in 15–30 lines of YAML. | Out-of-range parameters fail immediately. External CIF, SVG, and asset paths stay strictly inside allowed directories. |
| **Small edits force full re-renders** | A persistent Cycles worker stays warm, geometry and pixel hashes cache independently, and `--set` patches single fields. | Text/arrow edits trigger 0 3D re-renders (3.86 s including full export). Single-step geometry edits re-render only that scene group. |
| **Outputs look fine but cannot be edited** | Exports standalone transparent PNGs (`assets_standalone/`), native editable `SVG` / `PPTX`, and 300 DPI `PNG` / `PDF`. | Every 3D view is a separate movable image in PPTX; labels, leaders, arrows, and 2D diagrams are native shapes. Missing Chrome fails closed instead of downgrading silently. |
| **Schematics get mixed with real structures** | Crystal lattices parse real CIF coordinates with SHA-256 checksums, while parameterized drawings stay explicitly tagged `schematic`. | Candidate vacancy markers leave the CIF intact unless `remove_vacancy_atom: true` is set, and illustrative barriers are never disguised as experimental data. |

---

<a id="hero"></a>

<p align="center">
  <img src="examples/disciplines_v3/disciplines_gallery_preview.jpg" alt="Overview of 8 cross-discipline journal-style scientific figures rendered by SciDrawing" width="96%" />
</p>
<p align="center">
  <sub><strong>Eight Cross-Discipline Journal Figures</strong>: 8 distinct layouts × 5 journal styles, rendered locally on Blender 4.3.2 Cycles CPU. All 8/8 passed visual QA and live Windows PowerPoint COM edit/save/reopen roundtrips (<a href="#disciplines">see individual figures and source YAML below</a>).</sub>
</p>

<p align="center">
  <img src="assets/workflow_banner.svg" alt="SciDrawing pipeline from short YAML to Blender Cycles, multi-panel composition, and editable exports" width="100%" />
</p>

---

<a id="quickstart"></a>

## Quick Start

> For a step-by-step walkthrough and full parameter tables (in Chinese), see [docs/quick_modeling_guide.md](docs/quick_modeling_guide.md).

### Setup

- **Python & Blender**: Verified end-to-end on Windows with CPython `3.12` and Blender `4.3.2` (CPU-only). Pure 2D/2.5D styles (`flat` and `scientific_2.5d`) compile directly to native SVG and PPTX without Blender.
- **Browser & Office**: Exporting PDF, 300/600 DPI PNG, and external SVG panels in PPTX requires local Chrome or Edge. Generating `.pptx` files **does not require PowerPoint to be installed**.

```powershell
# 1. Create a virtual environment and install locked dependencies
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
.venv/Scripts/python.exe -m pip install -e . --no-deps

# 2. Check available local runtimes (or install isolated bpy if Blender is not installed)
.venv/Scripts/scidrawing.exe probe
# .venv/Scripts/scidrawing.exe install-runtime --runtime bpy
```

> Backwards-compatible CLI aliases `sci-fig` and `sci-fig-mcp` remain available, and the Python package import name stays `sci_fig`.

### Everyday Commands

```powershell
# 1. Preview a quarter-cutaway porous core-shell particle (512×512 transparent PNG, ~1.66 s warm)
.venv/Scripts/scidrawing.exe asset build examples/showcase_v3/03_shell.yaml --out build/particle

# 2. Thicken the shell, rotate azimuth, and render the 1024×1024 final transparent asset
.venv/Scripts/scidrawing.exe asset build examples/showcase_v3/03_shell.yaml --out build/particle --set shell.thickness=0.16 --set azimuth=33 --quality final

# 3. Build a 4-step synthesis workflow (standalone transparent PNGs + editable SVG/PPTX + 300 DPI PNG & PDF)
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --quality final

# 4. Change only the step-2 atmosphere label (all 4 3D scenes hit cache: 0 re-renders)
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --set "2.condition=Ar / H₂" --quality final

# 5. Reproduce all 8 cross-discipline journal figures locally
.venv/Scripts/python.exe examples/disciplines_v3/build_discipline_plots.py
.venv/Scripts/python.exe examples/disciplines_v3/render_all_disciplines.py
```

### Minimal YAML Examples

**Single transparent 3D asset (`asset build`):**

```yaml
model: core_shell_particle
title: Porous oxide@C
style: soft_3d
core:
  material: porous_oxide
  radius: 0.66
  porosity: 0.26
  color: "#DE8142"
shell:
  material: translucent_carbon
  thickness: 0.11
  opacity: 0.83
  color: "#224662"
cutaway: quarter
azimuth: 18
elevation: 25
seed: 43
background: transparent
```

**Multi-panel journal figure with 3D device, circular crystal loupe, and native band diagram (`flow build`):**

```yaml
title: Perovskite optoelectronic device
style: soft_3d
layout: hero_loupe_band
journal_style: advanced_materials
steps:
  - name: n–i–p perovskite solar cell
    callouts:
      - {label: Au, anchor: [-1.225, -0.825, 0.86], side: left}
      - {label: γ-CsPbI_3, anchor: [-1.225, -0.825, 0.46], side: left}
    asset:
      model: layered_device
      layers:
        - {id: ITO, thickness: 0.16, color: "#8BB2C4", material: brushed_metal}
        - {id: CsPbI3, thickness: 0.32, color: "#4B5E71", material: polycrystalline_solid}
        - {id: Au, thickness: 0.16, color: "#C6A34B", material: brushed_metal}
  - name: γ-CsPbI_3 lattice
    chrome: loupe
    zoom_box: [0.48, 0.46, 0.58, 0.55]
    asset: {model: crystal, cif: ../../data/cspbi3_gamma_cod4127359.cif, polyhedra: {center: Pb, ligand: I, coordination: 6, max_bond_A: 3.4}}
  - name: Band alignment
    asset:
      model: band_diagram
      layers:
        - {name: ITO, kind: metal, ef: -4.7, color: "#2B7A9E"}
        - {name: CsPbI_3, kind: semiconductor, cb: -3.78, vb: -5.50, color: "#B8381E", highlight: true, eg_label: 1.72 eV}
```

---

<a id="paper-style"></a>

## Pick a look and reuse it across a paper

Which view shows the pore openings most clearly? Activate the virtual environment and run the first command. Open `build/views/contact_sheet.jpg` to compare four views with the same geometry and seed.

```powershell
scidrawing asset explore examples/showcase_v3/03_shell.yaml --vary view --out build/views
scidrawing asset pick build/views C --quality preview --out build/shell
scidrawing asset pick build/views C --quality preview --set shell.thickness=0.18 --out build/shell
scidrawing asset history build/shell
scidrawing asset revert build/shell r001
scidrawing asset pick build/views C --quality final --out build/final --save-style build/paper_style.yaml
```

This example picks C, changes the shell thickness to 0.18 and compares both versions in `build/shell/compare_latest.jpg`. The revert restores the first version. The last command renders the original C at final quality and saves its style.

Pass `--paper-style build/paper_style.yaml` to the next build. Explicit colors in the source take priority. To try four palettes, remove the relevant color fields from a working copy and use `--vary palette`. Compare layouts with `flow explore --vary layout`.

For an existing reference, run `scidrawing analyze-ref ref.png --paper-style-out build/paper_style.yaml`. Check the color vision warning before reusing the palette. See the [modeling guide](docs/quick_modeling_guide.md#paper-style) for more options.

---

<a id="capabilities"></a>

## What It Does

1. **One engine behind both short YAML and full Figure IR**. [`asset_specs.py`](sci_fig/asset_specs.py) and [`flow_specs.py`](sci_fig/flow_specs.py) compile short YAML directly into `Figure IR v1.1.0`. Start fast with YAML, and drop down to full IR whenever you need manual coordinates or custom geometry extensions.
2. **16 scientific models across 5 switchable styles**. Includes `beaker`, `tube_furnace`, `core_shell_particle`, `nanosheet` (including alternating-color heterostructures), `porous_sphere`, `crystal` (coordination polyhedra and optional real vacancy removal), `interface`, `layered_device` (stepped L-cut + surface scatter), `nanocarrier` (mRNA helix / drug beads + ligands + release), `cell_membrane` (organic bilayer with endocytosis pit), `separation_membrane` (watertight 3D SDF honeycomb nanopores), `nanorod_array`, plus native 2D `band_diagram`, `energy_diagram`, `catalytic_cycle`, and audited `plot_svg`. Switch any spec between `flat`, `scientific_2.5d`, `soft_3d`, `realistic_3d`, and `cover`.
3. **8 journal multi-panel layouts × 5 journal styles**. Beyond `row`, `two_rows`, and `quad_grid`, built-in journal layouts cover `hero_detail_plot`, `triptych_wide`, `hero_loupe_band`, `top_flow_bottom_plot`, `science_banner_split`, `asymmetric_right_hero`, `serpentine_2x2`, and `dual_3d_wide_plot`, paired with `nature`, `science` (automatic uppercase `A/B/C`), `advanced_materials`, `minimal`, and `editorial_card`.
4. **3D-to-2D occlusion, callout anti-collision, and circular loupes**. Ion transport overlays use Blender ray casting for depth visibility. Projected `callouts` automatically separate overlapping labels and clamp within panel bounds. `chrome: loupe` connects circular callout zoom boxes via clean outer-arc frustum tangents without half-circle tint artifacts.
5. **Self-contained output directories for later rebuilds**. Referenced CIFs and `plot_svg` files are copied by SHA-256 into `data/` inside the output directory, and saved `asset_spec.json` / `flow_spec.json` rewrite their paths accordingly—move the output folder anywhere and it still rebuilds cleanly.
6. **Pre-submission checks, Design Skills, and MCP server**. Includes color-vision-deficiency (CVD) and contrast checks, effective PPI and physical font-size gates, external SVG sanitization, 10 modular [Design Skills](skills/), and 9 sandboxed tools via [`scidrawing-mcp`](sci_fig/mcp/server.py).

---

<a id="disciplines"></a>

## Eight Cross-Discipline Journal Figures

All eight figures below were rendered locally from short `flow.yaml` specs on Blender 4.3.2 Cycles (CPU-only). Every figure passed visual inspection and a real Windows PowerPoint COM roundtrip test (open → move a 3D picture → edit a native textbox → save copy → reopen and verify, with source SHA-256 untouched: **8/8 PASS**). Click any preview to view full size.

> Note: Heavy regenerable render outputs (`assets/`, `assets_standalone/`, PDFs, PPTXs, and full-size PNGs) are gitignored to keep the repo light. All source `flow.yaml`, custom `plot_*.svg` vectors, and compact previews are tracked; run the two commands in Quick Start to rebuild full deliverables locally.

<table>
<tr>
<td width="50%" align="center">
<strong>01 · Solid-State Battery Interface (Nature Energy style)</strong><br/>
<a href="assets/gallery/disciplines/01_solid_state_battery.jpg">
<img src="assets/gallery/disciplines/01_solid_state_battery.jpg" alt="01 Solid-state battery interface hero_detail_plot nature"/>
</a><br/>
<code>hero_detail_plot</code> · <code>nature</code><br/>
Stepped multilayer cutaway + LiF interface migration + native barrier profile<br/>
<a href="examples/disciplines_v3/01_solid_state_battery/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>02 · Heterogeneous Catalysis (Nature Catalysis style)</strong><br/>
<a href="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg">
<img src="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg" alt="02 Heterogeneous catalysis triptych_wide nature"/>
</a><br/>
<code>triptych_wide</code> · <code>nature</code><br/>
Wrinkled nanosheet support → core–shell active site → native catalytic cycle<br/>
<a href="examples/disciplines_v3/02_heterogeneous_catalysis/flow.yaml">flow.yaml</a>
</td>
</tr>
<tr>
<td width="50%" align="center">
<strong>03 · Perovskite Optoelectronics (Advanced Materials style)</strong><br/>
<a href="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg">
<img src="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg" alt="03 Perovskite optoelectronics hero_loupe_band advanced_materials"/>
</a><br/>
<code>hero_loupe_band</code> · <code>advanced_materials</code><br/>
5-layer device with surface scatter + circular COD 4127359 octahedra loupe + band alignment<br/>
<a href="examples/disciplines_v3/03_perovskite_optoelectronics/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>04 · Biomedical LNP Delivery (Nature Biomed. Eng. / Cell style)</strong><br/>
<a href="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg">
<img src="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg" alt="04 Biomedical LNP delivery top_flow_bottom_plot editorial_card"/>
</a><br/>
<code>top_flow_bottom_plot</code> · <code>editorial_card</code><br/>
Targeted LNP + cell-membrane endocytosis pit + full-width vector kinetics SVG<br/>
<a href="examples/disciplines_v3/04_biomedical_lnp_delivery/flow.yaml">flow.yaml</a> · <a href="examples/disciplines_v3/04_biomedical_lnp_delivery/plot_lnp_kinetics.svg">plot_lnp_kinetics.svg</a>
</td>
</tr>
<tr>
<td width="50%" align="center">
<strong>05 · Environmental Membrane Separation (Science Advances style)</strong><br/>
<a href="assets/gallery/disciplines/05_environmental_membrane.jpg">
<img src="assets/gallery/disciplines/05_environmental_membrane.jpg" alt="05 Environmental membrane science_banner_split science"/>
</a><br/>
<code>science_banner_split</code> · <code>science</code><br/>
Top-banner 3D SDF honeycomb nanopore membrane + sieving view + rejection bar SVG<br/>
<a href="examples/disciplines_v3/05_environmental_membrane/flow.yaml">flow.yaml</a> · <a href="examples/disciplines_v3/05_environmental_membrane/plot_membrane_perf.svg">plot_membrane_perf.svg</a>
</td>
<td width="50%" align="center">
<strong>06 · Condensed-Matter Crystal Defect (Nature Physics / PRL style)</strong><br/>
<a href="assets/gallery/disciplines/06_condensed_matter_crystal.jpg">
<img src="assets/gallery/disciplines/06_condensed_matter_crystal.jpg" alt="06 Condensed matter crystal defect asymmetric_right_hero minimal"/>
</a><br/>
<code>asymmetric_right_hero</code> · <code>minimal</code><br/>
Right-side hero crystal with real removed vacancy atom + heterostructure nanosheet + band shift<br/>
<a href="examples/disciplines_v3/06_condensed_matter_crystal/flow.yaml">flow.yaml</a>
</td>
</tr>
<tr>
<td width="50%" align="center">
<strong>07 · Responsive Polymer Microcapsule (Macromolecules / Angew. style)</strong><br/>
<a href="assets/gallery/disciplines/07_polymer_microcapsule.jpg">
<img src="assets/gallery/disciplines/07_polymer_microcapsule.jpg" alt="07 Polymer microcapsule serpentine_2x2 editorial_card"/>
</a><br/>
<code>serpentine_2x2</code> · <code>editorial_card</code><br/>
4-step serpentine flow: emulsification beaker → loaded capsule → trigger rupture → diffusion<br/>
<a href="examples/disciplines_v3/07_polymer_microcapsule/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>08 · MEMS Thin-Film Gas Sensor (Nature Electronics style)</strong><br/>
<a href="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg">
<img src="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg" alt="08 MEMS thin-film sensor dual_3d_wide_plot nature"/>
</a><br/>
<code>dual_3d_wide_plot</code> · <code>nature</code><br/>
Dual 3D views (nanorod sensing array + thin-film stack) + wide dynamic pulse response SVG<br/>
<a href="examples/disciplines_v3/08_mems_thinfilm_sensor/flow.yaml">flow.yaml</a> · <a href="examples/disciplines_v3/08_mems_thinfilm_sensor/plot_sensor_response.svg">plot_sensor_response.svg</a>
</td>
</tr>
</table>

---

<a id="showcase"></a>

## Base Transparent Assets & Five Rendering Styles

If you just want clean transparent PNGs to drag into your own slides, use `asset build`. This showcase covers 7 everyday materials/chemistry models (beaker, tube furnace, porous core–shell cutaway, wrinkled nanosheet, porous sphere, COD 9008667 LiF lattice, solid–liquid interface) plus a 4-step workflow. Full inspection notes and checksums are in [examples/showcase_v3/README.md](examples/showcase_v3/README.md).

<p align="center">
  <img src="examples/showcase_v3/gallery_preview.jpg" alt="Seven transparent materials assets and a four-step workflow" width="96%" />
</p>
<p align="center">
  <sub><strong>7 standalone transparent assets &amp; 4-step workflow</strong> (<a href="examples/showcase_v3/">source YAMLs</a> · <a href="examples/showcase_v3/flow.yaml">flow.yaml</a> · <a href="examples/showcase_v3/build_gallery.py">build_gallery.py</a>)</sub>
</p>

<p align="center">
  <img src="examples/showcase_v3/styles_preview.jpg" alt="Same core-shell model rendered in five styles: flat, scientific_2.5d, soft_3d, realistic_3d, cover" width="92%" />
</p>
<p align="center">
  <sub><strong>Five styles from one identical spec</strong>: <code>flat</code> (pure vector), <code>scientific_2.5d</code> (vector relief), <code>soft_3d</code> (default for white slides), <code>realistic_3d</code> (stronger specular), and <code>cover</code> (high-contrast lighting).</sub>
</p>

---

<a id="flagships"></a>

## Full Figure IR Flagships (Strict Nature Double-Column Audit)

When you want explicit coordinate control, custom geometry extensions, or zero-warning `scidrawing audit --journal nature_double --strict` checks, author `Figure IR v1.1.0` JSON directly:

<table>
<tr>
<td width="50%" align="center" valign="top">
<strong>Flagship 1 · LiF Interlayer in a Solid-State Battery</strong><br/>
<a href="examples/out_solid_state_battery_v2.project/qa_v2_svg_thumb.jpg">
<img src="examples/out_solid_state_battery_v2.project/qa_v2_svg_thumb.jpg" alt="Solid-state battery cutaway, LiF interface detail, and illustrative migration barriers"/>
</a><br/>
<sub>Stepped cutaway stack + enlarged LiF interface + ray-cast projected ion paths + native 2D migration barriers (illustrative values only; no experimental or DFT claim).</sub><br/>
<a href="examples/solid_state_battery_v2.figure.json">Figure IR</a> · <a href="examples/out_solid_state_battery_v2.project/figure_editable.svg">SVG</a> · <a href="examples/out_solid_state_battery_v2.project/figure_editable.pptx">PPTX</a> · <a href="examples/out_solid_state_battery_v2.project/qa_v2_ppt_thumb.jpg">PowerPoint preview</a>
</td>
<td width="50%" align="center" valign="top">
<strong>Flagship 2 · γ-CsPbI₃ Solar Cell &amp; Coordination Octahedra</strong><br/>
<a href="examples/out_perovskite_solar_cell_v2.project/qa_v2_svg_thumb.jpg">
<img src="examples/out_perovskite_solar_cell_v2.project/qa_v2_svg_thumb.jpg" alt="Five-layer perovskite solar cell, COD 4127359 coordination octahedra, and band alignment"/>
</a><br/>
<sub>5-layer stack with 76 interface grains. Panel b derives 4 complete corner-sharing PbI₆ octahedra from COD 4127359 (SHA-256 bound). Panel c embeds a qualitative matplotlib SVG.</sub><br/>
<a href="examples/perovskite_solar_cell_v2.figure.json">Figure IR</a> · <a href="examples/data/cspbi3_gamma_cod4127359.cif">COD CIF</a> · <a href="examples/plots/perovskite_band_alignment.svg">Band SVG</a> · <a href="examples/out_perovskite_solar_cell_v2.project/figure_editable.svg">SVG</a> · <a href="examples/out_perovskite_solar_cell_v2.project/figure_editable.pptx">PPTX</a>
</td>
</tr>
</table>

```powershell
.venv/Scripts/scidrawing.exe validate examples/perovskite_solar_cell_v2.figure.json
.venv/Scripts/scidrawing.exe build examples/perovskite_solar_cell_v2.figure.json --out-dir build/perovskite.project --backend auto --quality publication --samples 48
.venv/Scripts/scidrawing.exe export build/perovskite.project --formats pdf,png --dpi 300
.venv/Scripts/scidrawing.exe audit build/perovskite.project --journal nature_double --base-dir examples --strict
```

<details>
<summary><strong>Expand: All 16 Short Models, 11 Layouts &amp; Additional Figure IR Examples</strong></summary>

### 16 Short Models (`AssetSpec`)
- **Lab & Materials Morphology (7)**: `beaker`, `tube_furnace`, `core_shell_particle`, `nanosheet`, `porous_sphere`, `crystal`, `interface`
- **Cross-Discipline Devices & Bio/Membranes (5)**: `layered_device`, `nanocarrier`, `cell_membrane`, `separation_membrane`, `nanorod_array`
- **Native 2D Diagrams & External Vector Plots (4)**: `band_diagram`, `energy_diagram`, `catalytic_cycle`, `plot_svg`

### 11 Layouts & 5 Journal Profiles
- **8 Journal Layouts**: `hero_detail_plot`, `triptych_wide`, `hero_loupe_band`, `top_flow_bottom_plot`, `science_banner_split`, `asymmetric_right_hero`, `serpentine_2x2`, `dual_3d_wide_plot`
- **3 General Layouts**: `row`, `two_rows`, `quad_grid`
- **5 Journal Styles**: `nature`, `science`, `advanced_materials`, `minimal`, `editorial_card`

### Additional Figure IR Examples

| Domain | Figure IR Inputs |
| :--- | :--- |
| Batteries & Interfaces | [LiF contact](examples/lif_contact.figure.json), [Foil interface](examples/foil_interface.figure.json), [Fe₃O₄/LiF](examples/fe3o4_lif_multiscale.figure.json), [Battery (Science)](examples/solid_state_battery_science_v1.figure.json) |
| Materials Morphology | [Magnetite@C](examples/magnetite_carbon.figure.json), [Irregular aggregate cutaway](examples/aggregate_carbon.figure.json) |
| Optoelectronics | [Perovskite QD processing](examples/perovskite_qd_solar_cell.figure.json), [Perovskite materials & bands](examples/perovskite_materials_v3.figure.json) |
| Electrocatalysis | [Nanosheet morphology](examples/electrocatalysis_nanosheet.figure.json), [Ni–N₄ cycle & energy](examples/catalysis_nature_v3.figure.json), [3D electrocatalysis](examples/catalysis_nature_3d_v3.figure.json) |
| Biomedical Delivery | [mRNA–LNP delivery](examples/mrna_lnp_delivery.figure.json), [Targeted LNP mechanism](examples/targeted_lnp_mechanism.figure.json) |

> Review custom geometry extension scripts under [examples/extensions/](examples/extensions/) before passing `--allow-extensions`.

</details>

---

<a id="performance"></a>

## CPU Performance Baseline (No Dedicated GPU)

Measured serially on a Windows laptop (15.9 GiB RAM, Blender `4.3.2` Cycles **CPU-only**, browser GPU disabled). Performance targets: `< 3 s` warm 512 preview, `< 30 s` 1024 final render, `< 2 GiB` peak RSS. Raw measurements live in [verification/cpu.json](examples/showcase_v3/verification/cpu.json).

| Model | 512 Warm (s) | 1024 Cold (s) | 1024 Warm (s) | Cache Rebuild (s) | Peak RSS (MiB) | GLB Faces (Prev / Final) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `beaker` | 2.005 | 24.477 | 19.510 | 0.348 | 1212.2 | 24,276 / 24,276 |
| `tube_furnace` | 2.346 | 14.621 | 11.437 | 0.264 | 1216.0 | 20,864 / 20,864 |
| `core_shell_particle` | 1.663 | 16.323 | 12.641 | 0.389 | 1258.2 | 76,482 / 175,850 |
| `nanosheet` | 1.373 | 10.240 | 8.733 | 0.268 | 1227.3 | 31,476 / 54,180 |
| `porous_sphere` | 1.492 | 13.798 | 9.765 | 0.341 | 1285.5 | 73,790 / 170,368 |
| `crystal` (LiF) | 2.315 | 9.628 | 7.186 | 0.357 | 1211.3 | 26,624 / 26,624 |
| `interface` | 2.937 | 14.934 | 12.602 | 0.336 | 1216.3 | 12,316 / 12,316 |

- **4-step workflow local edits**: Changing step-3 shell thickness (`0.11 → 0.16`) re-rendered only step 3 while the other 3 standalone PNG hashes stayed byte-identical (`24.49 s` including full exports). Next, changing only the step-2 atmosphere text hit cache on **4/4 3D scenes (0 re-renders)** and finished SVG/PPTX/PNG/PDF export in `3.86 s`.
- Reproduce locally with `benchmarks/asset_performance.py`, `benchmarks/flow_performance.py`, and `benchmarks/check_flow_pptx.ps1`.

---

<a id="compatibility"></a>

## Requirements & Boundaries

| Capability | Requirement | Verification | Practical Boundaries |
| :--- | :--- | :---: | :--- |
| **3D Cycles (`soft_3d` / `realistic_3d` / `cover`)** | Blender `4.3+` or `scidrawing install-runtime --runtime bpy` | Live-verified | Runs on CPU-only laptops. Missing Blender errors cleanly without silent 2D downgrade. |
| **2D / 2.5D Vector (`flat` / `scientific_2.5d`)** | Python dependencies only (no Blender) | Live-verified | SVG and PPTX share identical control points as native shapes. Switch to 3D for exact microstructure detail. |
| **PDF / 300–600 DPI PNG & External SVG** | Chrome or Edge (`SCI_FIG_CHROME_BIN` supported) | Live-verified | Missing browser fails closed with `EXPORT_BACKEND_MISSING`. |
| **PPTX Export & Editing** | Export needs only `python-pptx`; COM roundtrip tests need Windows PowerPoint | 8 disciplines + flagships PASS | 3D views are movable transparent pictures; labels, leaders, arrows, and 2D plots are native shapes. Edit individual 3D parts in YAML. |
| **Optional Intel OSPRay 3.2 CPU** | External native shared library | Skipped when absent | Cycles is default; OSPRay activates only when explicitly selected and installed. |

---

<a id="structure"></a>

## Repository Layout

```text
Sci Scientific Drawing Workflow/
├── README.md / README_EN.md
├── REVIEW.md                           # Review & verification checklist
├── pyproject.toml / requirements-lock.txt
├── assets/
│   ├── hero_banner.jpg                 # README hero banner
│   ├── workflow_banner.svg             # Pipeline overview diagram
│   └── gallery/disciplines/            # Individual previews for all 8 disciplines (01–08)
├── docs/
│   ├── quick_modeling_guide.md         # 3-minute quickstart & full parameter guide (ZH)
│   ├── architecture_v2.md              # Figure IR v1.1.0 architecture
│   └── poc_spec.md                     # Product positioning & CPU performance baseline
├── sci_fig/
│   ├── asset_specs.py / flow_specs.py  # Short YAML parser, path containment & IR lowering
│   ├── modeling.py / cli.py            # asset/flow entrypoints, caching & CLI
│   ├── lif.cif                         # Bundled default LiF CIF (COD 9008667)
│   ├── ir/                             # schema_v1.json, SSOT & validator.py
│   ├── backends/                       # Cycles worker, material_meshes/vectors, scatter, external_svg, vector2d
│   ├── compositor/                     # Multi-panel compiler (incl. loupe), atomic locks, incremental edits & cache
│   ├── export/                         # Fail-closed PDF/PNG/TIFF publication export
│   ├── layout/                         # Narrative layout & physical-mm presets
│   ├── validation/                     # L1–L5 scientific, CVD/contrast, render & publication audits
│   ├── design/                         # Reference figure visual grammar analyzer
│   └── mcp/                            # Path-sandboxed stdio MCP server (9 tools + resources)
├── skills/                             # 10 modular Agent Skills (sci-fig-workflow + 9 specialist skills)
├── examples/
│   ├── disciplines_v3/                 # 8 cross-discipline flow.yaml specs, plot SVGs & batch runner
│   ├── showcase_v3/                    # 7 base models, 4-step flow & CPU/PPTX benchmarks
│   ├── asset_specs/ & flows/           # Minimal spec recipes
│   └── *.figure.json / extensions/     # Flagship & domain full Figure IR examples
├── benchmarks/                         # CPU timing & PowerPoint COM roundtrip scripts
└── tests/
    ├── run_regression.py               # Unified regression runner (Phase 1–25: 30 stages + live QA)
    └── test_phase1..25_*.py            # Watertight mesh, path sandbox, cache, export & COM tests
```

---

<a id="mcp"></a>

## Incremental Edits, Object Locks & MCP Server

Once a main figure is close to final, lock critical objects in out-of-band `.locks.json` before applying atomic patches:

```powershell
.venv/Scripts/scidrawing.exe lock build/perovskite.project --object-id obj_device
.venv/Scripts/scidrawing.exe edit build/perovskite.project --patch patch.json
.venv/Scripts/scidrawing.exe audit build/perovskite.project --journal nature_double --strict
.venv/Scripts/scidrawing.exe unlock build/perovskite.project --object-id obj_device
```

- **MCP stdio server (`scidrawing-mcp` / `scidrawing mcp`)**: Exposes 9 path-sandboxed tools (`probe`, `validate`, `build`, `edit`, `lock`, `unlock`, `audit`, `analyze-ref`, `export`), plus `Figure IR v1` Schema and all 10 [Design Skills](skills/) as standard MCP Resources (`sci-fig-mcp` stays supported as an alias).
- **Regression suite**: Run `.venv/Scripts/python.exe tests/run_regression.py --skip-qa` from the repository root to execute all 31 stages across Phases 1–26.

---

## License

- Core package (`sci_fig`): [MIT License](LICENSE).
- Optional Blender subprocess script (`sci_fig/backends/_blender_worker.py`, importing `bpy` inside an isolated subprocess): GPL-3.0-or-later compatible when distributed with Blender (see [pyproject.toml](pyproject.toml)).
