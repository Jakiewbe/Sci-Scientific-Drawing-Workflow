<p align="center">
  <img src="assets/hero_banner.jpg" alt="SciDrawing — Open Scientific Figure Workflow, Free-Canvas Compositor & Independent Review Framework" width="100%" />
</p>
<p align="center">
  <img src="https://img.shields.io/badge/version-0.2.0-1D4ED8?style=flat-square" alt="Version 0.2.0" />
  <img src="https://img.shields.io/badge/Open_Workflow-Free_Canvas_%C2%B7_Review-0F766E?style=flat-square" alt="Open workflow · Free canvas · Review" />
  <img src="https://img.shields.io/badge/2D_Native-Zero_Blender_%C2%B7_0_Bitmap-047857?style=flat-square" alt="Pure 2D Zero Blender · 0 Bitmap" />
  <img src="https://img.shields.io/badge/Blender_Cycles-4.3%2B%20(CPU%20verified)-0F766E?style=flat-square" alt="Blender Cycles 4.3+ CPU verified" />
  <img src="https://img.shields.io/badge/models-18%20Models%20%C2%B7%2042%202D%20Primitives-334155?style=flat-square" alt="18 Models · 42 2D Primitives" />
  <img src="https://img.shields.io/badge/layouts-15%20Layouts%20%C2%B7%207%20Journal%20Styles-0369A1?style=flat-square" alt="15 Layouts · 7 Journal Styles" />
  <img src="https://img.shields.io/badge/MCP-24%20Tools%20%C2%B7%2011%20Skills-4338CA?style=flat-square" alt="24 MCP Tools · 11 Skills" />
  <img src="https://img.shields.io/badge/regression-45%20Suites%20%2B%20QA-047857?style=flat-square" alt="45 automated suites plus live QA" />
  <img src="https://img.shields.io/badge/license-MIT%20%2F%20GPL--3.0%20(worker)-475569?style=flat-square" alt="MIT / GPL-3.0 worker" />
</p>

<p align="center">
  <a href="README.md">简体中文</a> &nbsp;|&nbsp; <strong>English</strong>
</p>

<p align="center">
  <a href="#open-workflow"><strong>Open 4 Routes</strong></a> &nbsp;·&nbsp;
  <a href="#journal-benchmarks"><strong>2D/2.5D/3D Benchmarks</strong></a> &nbsp;·&nbsp;
  <a href="#why"><strong>Why SciDrawing</strong></a> &nbsp;·&nbsp;
  <a href="#agent"><strong>AI Agent Workflow</strong></a> &nbsp;·&nbsp;
  <a href="#quickstart"><strong>Quick Start</strong></a> &nbsp;·&nbsp;
  <a href="#optional-builtins"><strong>Optional Built-ins</strong></a> &nbsp;·&nbsp;
  <a href="#performance"><strong>CPU Benchmarks</strong></a> &nbsp;·&nbsp;
  <a href="#compatibility"><strong>Requirements &amp; Limits</strong></a> &nbsp;·&nbsp;
  <a href="#mcp"><strong>MCP &amp; Tests</strong></a>
</p>

<p align="center">
  <strong>SciDrawing is an open scientific figure workflow, free-canvas compositor, and standalone publication review framework</strong>—not a closed template generator.<br/>
  Combine external realistic renders, optical/EM photographs, custom SVG/Blender 3D assets, and scientific data into <strong>100% natively editable SVG / PPTX</strong> (with Latin + CJK dual-font support), or audit any finished PPTX/PNG/SVG directly via <code>scidrawing review</code> without YAML. The 18 built-in models and 42 2D primitives remain below as <strong>optional quick building blocks</strong>.
</p>

---

<a id="open-workflow"></a>

## Four Open Routes (Zero Template Lock-In)

Choose whichever creation route preserves your scientific fidelity—or mix routes panel by panel. **Never downgrade a complex instrument, real micrograph, or non-periodic structure into boxy built-in primitives**:

| Route | Best For | How `SciDrawing` Helps |
| :--- | :--- | :--- |
| **Route 1 · Realistic Baseplates & Real Photos** | Custom instruments, optical/SEM/TEM photos, non-periodic defects, C4D/VESTA/Blender/AI text-free 3D renders | Compose on `layout: free_canvas` with `model: image` / `photo` (`z_index`, `crop_uv`, `clip: circle/oval/rounded`) + native `overlays` (multiline text, Latin+CJK dual fonts, halos, curved dashed arrows, rings, scale bars) into editable SVG/PPTX. |
| **Route 2 · External 3D Meshes & Scientific Data** | Existing `.glb`/`.gltf`/`.obj`/`.stl` meshes, real `.cif` lattices, or Origin/matplotlib `.svg` plots | Bring assets in via `mesh`, `crystal`, and `plot_svg` with unified lighting, layout, and evidence provenance checks. |
| **Route 3 · Optional Quick Primitives** | Standard labware, core-shell particles, layered stacks, band/energy diagrams, or pure-2D pastel mechanisms | Pick from the [18 optional models & 42 2D primitives](#optional-builtins) when they fit; switch to Route 1/2 whenever custom fidelity matters. |
| **Route 4 · Workflow Reference & Standalone Review** | Authors finishing figures directly in C4D, Blender, VESTA, Illustrator, or PowerPoint | No YAML or compilation required: use `figure-grill-interview` for scientific scoping and run `scidrawing review finished.pptx` (MCP `review_external_figure`) for effective PPI, font consistency, minimum type size, aspect distortion, and CVD checks. |

<p align="center">
  <a href="examples/open_workflow_hybrid/preview.jpg">
    <img src="examples/open_workflow_hybrid/preview.jpg" alt="Free-canvas open hybrid scientific figure composite" width="88%" />
  </a><br/>
  <sub><strong>Free-canvas hybrid example (<code>examples/open_workflow_hybrid/flow.yaml</code>)</strong>: text-free render + circular cropped sample views + Times New Roman / SimSun multiline cards, curved dashed bidirectional arrows, dashed ring, and scale bar, all natively editable in PowerPoint (textures and scale are illustrative).</sub>
</p>

```powershell
python examples/open_workflow_hybrid/generate.py
scidrawing flow build examples/open_workflow_hybrid/flow.yaml --out examples/open_workflow_hybrid/figure.project --quality final
scidrawing audit examples/open_workflow_hybrid/figure.project --journal nature_double --strict
scidrawing review examples/open_workflow_hybrid/figure.project/figure_editable.pptx --journal nature_double
```

---

<a id="journal-benchmarks"></a>

## Top-Journal Open-Workflow Benchmarks: 2D · 2.5D · 3D

To stress-test the open framework beyond built-in templates, we recreated the visual architecture of **3 open-access (CC BY 4.0) top-journal Fig. 1 benchmarks** from scratch across 2D, 2.5D, and 3D modalities. Every figure passed strict `audit`, standalone PPTX/PNG/SVG `review`, and real Windows **PowerPoint 16.0 COM edit → move → save → reopen** verification:

<table>
<tr>
<td width="33.3%" align="center" valign="top">
<strong>01 · 2D Multiplexed Nanopore Sensing</strong><br/>
<a href="examples/journal_benchmark_open/01_2d/preview.jpg">
  <img src="examples/journal_benchmark_open/01_2d/preview.jpg" alt="2D open benchmark: nanopore sensing" />
</a><br/>
<sub>Ref: <em>Nat. Commun.</em> (2023) Fig. 1 · DOI <code>10.1038/s41467-023-43004-9</code><br/>
Route: <code>free_canvas</code> + custom SVG + native overlays<br/>
Verified: 300.08 PPI · <strong>61 editable PPTX shapes</strong> · review PASS</sub><br/>
<a href="examples/journal_benchmark_open/01_2d/flow.yaml">Source YAML</a>
</td>
<td width="33.3%" align="center" valign="top">
<strong>02 · 2.5D hBN Nanofluidic Synapse</strong><br/>
<a href="examples/journal_benchmark_open/02_25d/preview.jpg">
  <img src="examples/journal_benchmark_open/02_25d/preview.jpg" alt="2.5D open benchmark: hBN ion transport" />
</a><br/>
<sub>Ref: <em>Sci. Adv.</em> (2024) Fig. 1 · DOI <code>10.1126/sciadv.adr1531</code><br/>
Route: isometric SVG + circular inset + barrier/conductance plots<br/>
Verified: 300.08 PPI · <strong>77 editable PPTX shapes</strong> · review PASS</sub><br/>
<a href="examples/journal_benchmark_open/02_25d/flow.yaml">Source YAML</a>
</td>
<td width="33.3%" align="center" valign="top">
<strong>03 · 3D Excitonic Topology in Organic Semiconductors</strong><br/>
<a href="examples/journal_benchmark_open/03_3d/preview.jpg">
  <img src="examples/journal_benchmark_open/03_3d/preview.jpg" alt="3D open benchmark: excitonic topology" />
</a><br/>
<sub>Ref: <em>Nat. Commun.</em> (2025) Fig. 1 · DOI <code>10.1038/s41467-025-59257-5</code><br/>
Route: custom Blender Cycles baseplate + circular inset + native labels<br/>
Verified: 300.08 PPI · <strong>17 editable PPTX shapes</strong> · review PASS</sub><br/>
<a href="examples/journal_benchmark_open/03_3d/flow.yaml">Source YAML</a>
</td>
</tr>
</table>

> Scientific & copyright disclosure: All three benchmarks were rebuilt from scratch with zero pixels reused from the original papers. Traces, energy profiles, textures, and scale bars are illustrative layout reproductions (`schematic`) and do not represent experimental data. Full sources live in [`examples/journal_benchmark_open/`](examples/journal_benchmark_open/).

### Four More Multi-Modal Fig. 1 Benchmarks in Five Formats (`04`–`07`)

All four *Nature Communications* layout studies below were built **100% locally via deterministic Python, Blender Cycles, Matplotlib, and NumPy (zero AI image generation, zero watermarks, fully reproducible offline)**. Each delivers **SVG, PPTX, PDF, 300 DPI PNG, and 600 DPI TIFF**, passing strict audit, 5-format standalone `review`, and Windows PowerPoint 16.0 COM roundtrip verification ([sources, attribution, and rebuild instructions](examples/journal_benchmark_open/README.md)):

<table>
<tr>
<td width="50%" align="center" valign="top">
<strong>04 · Multimodal Microscopy &amp; Diffraction</strong><br/>
<a href="examples/journal_benchmark_open/04_microscopy_multimodal/preview.jpg">
  <img src="examples/journal_benchmark_open/04_microscopy_multimodal/preview.jpg" alt="04 Multimodal microscopy benchmark" />
</a><br/>
<sub>Ref: <em>Nat. Commun.</em> (2023) Fig. 1 · DOI <code>10.1038/s41467-023-37115-6</code><br/>
Route: synthetic atomic STEM + FFT/SAED + <code>zoom_connector</code> dual-tangent inset + native <code>colorbar</code><br/>
Verified: 600 DPI TIFF (4323×3756) · min 354.30 PPI · 5/5 format review PASS</sub><br/>
<a href="examples/journal_benchmark_open/04_microscopy_multimodal/flow.yaml">Source YAML</a>
</td>
<td width="50%" align="center" valign="top">
<strong>05 · External GLB Mesh &amp; Quantitative Bands</strong><br/>
<a href="examples/journal_benchmark_open/05_mesh_cif_data_hybrid/preview.jpg">
  <img src="examples/journal_benchmark_open/05_mesh_cif_data_hybrid/preview.jpg" alt="05 External GLB and quantitative curves benchmark" />
</a><br/>
<sub>Ref: <em>Nat. Commun.</em> (2023) Fig. 1 · DOI <code>10.1038/s41467-023-42457-2</code><br/>
Route: multi-material <code>.glb</code> via Cycles + Matplotlib vector bands/cones + shared native <code>legend</code><br/>
Verified: 600 DPI TIFF (4323×3733) · min 319.88 PPI · 5/5 format review PASS</sub><br/>
<a href="examples/journal_benchmark_open/05_mesh_cif_data_hybrid/flow.yaml">Source YAML</a>
</td>
</tr>
<tr>
<td width="50%" align="center" valign="top">
<strong>06 · Bilingual Photorealistic 3D Tandem Electrolyzer</strong><br/>
<a href="examples/journal_benchmark_open/06_bilingual_process_3d/preview.jpg">
  <img src="examples/journal_benchmark_open/06_bilingual_process_3d/preview.jpg" alt="06 Bilingual 3D tandem electrolyzer benchmark" />
</a><br/>
<sub>Ref: <em>Nat. Commun.</em> (2023) Fig. 1 · DOI <code>10.1038/s41467-023-41278-7</code><br/>
Route: custom Blender Cycles twin cells + circular macro insets + Times New Roman / SimSun pairing<br/>
Verified: 600 DPI TIFF (4323×3662) · min 455.13 PPI · 5/5 format review PASS</sub><br/>
<a href="examples/journal_benchmark_open/06_bilingual_process_3d/flow.yaml">Source YAML</a>
</td>
<td width="50%" align="center" valign="top">
<strong>07 · High-Density Single-Cell Quantitative Infographic</strong><br/>
<a href="examples/journal_benchmark_open/07_data_infographic_all_formats/preview.jpg">
  <img src="examples/journal_benchmark_open/07_data_infographic_all_formats/preview.jpg" alt="07 High-density single-cell infographic benchmark" />
</a><br/>
<sub>Ref: <em>Nat. Commun.</em> (2022) Fig. 1 · DOI <code>10.1038/s41467-022-32283-3</code><br/>
Route: t-SNE clusters + 21-row dot matrix + 6 gene maps + stacked bars + shared <code>legend</code> &amp; dual <code>colorbar</code><br/>
Verified: 600 DPI TIFF (4323×4016) · min 319.90 PPI · 5/5 format review PASS</sub><br/>
<a href="examples/journal_benchmark_open/07_data_infographic_all_formats/flow.yaml">Source YAML</a>
</td>
</tr>
</table>


<a id="hero"></a>

<p align="center">
  <img src="assets/workflow_banner_en.svg" alt="SciDrawing open workflow and optional deterministic compilation pipeline" width="100%" />
</p>

---

<a id="why"></a>

## Why SciDrawing Exists

Making publication figures usually breaks in one of four ways: modeling everything from scratch takes too long; pure text-to-image outputs cannot be edited locally and mangle small formulas; closed template generators downgrade complex custom science into boxy diagrams; and flat bitmaps pasted into PowerPoint lock out last-minute label revisions.

`SciDrawing` separates **free visual creation** from **deterministic editable compositing & publication auditing**—use the best tool for the artwork, and let the framework guarantee editable typography, honest evidence tagging, and print readiness:

| Everyday Bottleneck | How `SciDrawing` Handles It | Hard Boundaries |
| :--- | :--- | :--- |
| **Ambiguous prompts or wrong route** | Built-in `figure-grill-interview` skill aligns claims, evidence tiers, and Route 1–4 before any rendering begins. | Anti-downgrade rule forbids forcing custom scenes into boxy primitives; external files stay inside the workspace sandbox. |
| **High-end renders break text editing in PPT** | `free_canvas` layers text-free renders and cropped photos beneath native SVG/PPTX `overlays` with Latin+CJK dual fonts and chemical sub/superscripts. | Labels, formulas, curved arrows, rings, and scale bars stay 100% natively editable with 0 re-renders on text edits. |
| **Finished external PPTX/PNG lacks QA** | Standalone `scidrawing review` (MCP `review_external_figure`) audits any external PNG/JPG/SVG/PPTX with zero YAML. | Flags effective PPI < 300, undersized type, mixed fonts, stretched images, CVD convergence, and flattened slides. |
| **Schematics get mixed with real data** | Verified photos/micrographs and CIF lattices can bind `data_derived` with SHA-256; AI/3D renders cap at `schematic`; hypotheses render dashed. | Simulated baseplates cannot claim `data_derived`, and candidate vacancies never mutate raw CIF coordinates silently. |

---

<a id="agent"></a>

## From Research Language to Editable Figures via AI Agent (Recommended)

Once `scidrawing-mcp` is connected, share your scientific goal and existing assets (photos, renders, CIFs, Origin SVGs, or a finished PPTX) with Claude Code, Codex, Cursor, or any stdio MCP client. The agent routes freely across Routes 1–4 without forcing external artwork into built-in templates.

For review alone, jump straight to **Example B**. For a new composition, combine any of these steps as needed:

1. **Scientific alignment & routing (`figure-grill-interview`)**: Asks up to 5 high-signal questions, inventories existing assets, selects among Routes 1–4, and locks a `Figure Brief`.
2. **Open compositing or optional primitives**: Calls `list_models` to inspect open asset entries (`image`/`photo`/`mesh`/`plot_svg`/`crystal`) alongside optional built-ins, then compiles via `flow_build` / `flow_explore`.
3. **Inspection & standalone audit**: Runs `inspect_render`, `critique_figure`, or zero-YAML `review_external_figure` for PPI, font, CVD, and collision gates.
4. **Lossless refinement & manuscript consistency**: Edits native text/arrows with 0 3D re-renders and optionally saves `paper_style.yaml` for manuscript-wide reuse.

### Step 1: Connect the MCP Server

Add this entry to your MCP client configuration (replace `<your-workspace>` with your manuscript project folder):

```json
{
  "mcpServers": {
    "scidrawing": {
      "command": "scidrawing-mcp",
      "args": ["--workspace", "<your-workspace>"]
    }
  }
}
```

### Choose a starting prompt

**Example A · Realistic rendering, photographs and native PowerPoint labels (Route 1)**

> Place my text-free rendering behind two circular sample photos. Keep their original sources. Pair Times New Roman with SimSun. Use editable multiline notes, chemistry subscripts and curved arrows. Add a scale bar only if the image is calibrated. Deliver editable SVG and PPTX plus PDF and a 300 DPI PNG.

**Example B · Review a finished figure (Route 4, zero YAML)**

> Run `review_external_figure` on finished.pptx and figure.png for a 183 mm column. Report image PPI, distortion, font consistency, minimum type size and flattened slides. Flag any checks that still need visual inspection. Leave the original files untouched.

```powershell
scidrawing review finished.pptx --journal thesis_a4 --out review.json
scidrawing review figure.png --target-width-mm 183 --board comparison.jpg
```

The next two prompts illustrate **optional built-in workflows (Route 3)**:

**Example C · Pure 2D Nature-Style Mechanism Figure (Zero Blender, Zero Bitmaps)**

```text
First read sci-fig://skills/figure-grill-interview and align with me in at most 5 concise questions, then build the figure through the scidrawing MCP server.
I need a Nature double-column pure 2D mechanism comparison for lithium-metal SEI design:
- Left frame ("Without additive"): EC/FEC/DMC solvation cluster + loose fragile SEI (PEO / LiF / Li2CO3) with a dashed "Slow Li+" path.
- Right frame ("With additives"): NO3-/FEC/3SF solvation cluster + compact robust SEI (Li3N / LiF / Li2O) with a "Fast Li+" path.
- Schematic claims only, clean white-ground pastel editorial palette, native editable SVG and PPTX, zero critique_figure errors or warnings.
```

**Example D · 3D Device + Real CIF Lattice + Native 2D Band Alignment**

```text
Use figure-grill-interview to confirm the scientific brief, then call scidrawing MCP to build an Advanced Materials multi-panel figure:
- Left: stepped 3D cutaway perovskite solar cell (ITO / CsPbI3 / Au) with collision-free callout leaders;
- Center: circular loupe pulling real PbI6 coordination octahedra from data/cspbi3.cif;
- Right: native 2D band alignment diagram; finish with inspect_render, critique_figure, and save paper_style.yaml.
```

<details>
<summary><strong>Expand: What a typical 5-question <code>/grill-me</code> interview covers</strong></summary>

- **Q1 (Core claim)**: What single scientific takeaway must a reader grasp in 3 seconds, and what stays in the caption?
- **Q2 (Existing assets & route)**: Do you already have optical/EM photos, VESTA/C4D/Blender renders, `.glb`/`.cif`, or Origin `.svg` plots? Which route (1–4) fits best?
- **Q3 (Evidence tier)**: Which panels use verified data (`data_derived`), which are `schematic`, and are any pathways `hypothetical` (dashed)?
- **Q4 (Journal, width & fonts)**: Target column/page width (e.g., 89 mm, 183 mm, thesis A4 150 mm) and Latin/CJK font pairing?
- **Q5 (Deliverables & style reuse)**: Editable PPTX / SVG / 300 DPI PNG / PDF, and whether to reuse an existing `paper_style.yaml`?

</details>

---

<a id="quickstart"></a>

## Quick Start (CLI & Short YAML)

> For a step-by-step walkthrough and full parameter tables (in Chinese), see [docs/quick_modeling_guide.md](docs/quick_modeling_guide.md).

### Setup

- **Pure 2D Vector Figures**: Requires only Python `3.10+` (verified end-to-end on Windows + CPython `3.12`)—**no Blender required**. Install optional RDKit via `pip install -e ".[chemistry]"` for arbitrary SMILES; without it, 67 built-in molecules and explicit `atoms`/`bonds` still work offline.
- **3D Cycles Rendering**: Requires Blender `4.3+` or `scidrawing install-runtime bpy` (CPU-only laptops supported).
- **Browser & Office**: Exporting PDF, 300–600 DPI PNG, and external SVG panels in PPTX requires local Chrome or Edge. Generating `.pptx` files **does not require PowerPoint to be installed**.

```powershell
# 1. Create a virtual environment and install locked dependencies
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
.venv/Scripts/python.exe -m pip install -e . --no-deps

# 2. Check available local runtimes (or install isolated bpy if Blender is not installed)
.venv/Scripts/scidrawing.exe probe
# .venv/Scripts/scidrawing.exe install-runtime bpy
```

> Backwards-compatible CLI aliases `sci-fig` and `sci-fig-mcp` remain available, and the Python package import name stays `sci_fig`.

### Everyday Commands

```powershell
# 1. Open free canvas: text-free baseplate + circular photos + bilingual native PPTX/SVG (no Blender)
.venv/Scripts/scidrawing.exe flow build examples/open_workflow_hybrid/flow.yaml --out build/open_hybrid --quality final

# 2. Standalone review: audit any finished PPTX / PNG / SVG with zero YAML
.venv/Scripts/scidrawing.exe review build/open_hybrid/figure_editable.pptx --journal nature_double

# 3. Optional pure-2D built-in primitive: compile a mechanism figure (no Blender; zero bitmaps)
.venv/Scripts/scidrawing.exe flow build examples/editorial_2d/02_battery_sei_solvation_loupe.yaml --out build/sei_2d --quality final

# 2. 3D asset preview: quarter-cutaway porous core-shell particle (512×512 transparent PNG, ~1.66 s warm)
.venv/Scripts/scidrawing.exe asset build examples/showcase_v3/03_shell.yaml --out build/particle

# 3. Local parameter tweak: thicken shell, rotate azimuth, export 1024×1024 final transparent PNG
.venv/Scripts/scidrawing.exe asset build examples/showcase_v3/03_shell.yaml --out build/particle --set shell.thickness=0.16 --set azimuth=33 --quality final

# 4. 3D workflow edit: change only step-2 atmosphere label (4/4 3D scenes hit cache: 0 re-renders)
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --quality final
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --set "2.condition=Ar / H₂" --quality final

# 5. Whole-paper multi-figure build with shared style and overview board:
# .venv/Scripts/scidrawing.exe paper build paper.yaml --out build/paper --quality final

# 6. Reproduce all 15 cross-discipline 3D/2D journal figures locally:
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

## Pick a Look and Reuse It Across a Paper

Which view shows the pore openings most clearly? Activate the virtual environment and run the first command. Open `build/views/contact_sheet.jpg` to compare four views with the same geometry and seed.

```powershell
scidrawing asset explore examples/showcase_v3/03_shell.yaml --vary view --out build/views
scidrawing asset pick build/views C --quality preview --out build/shell
scidrawing asset pick build/views C --quality preview --set shell.thickness=0.18 --out build/shell
scidrawing asset history build/shell
scidrawing asset revert build/shell r001
scidrawing asset pick build/views C --quality final --out build/final --save-style build/paper_style.yaml
```

This example picks C, changes the shell thickness to 0.18, and compares both versions in `build/shell/compare_latest.jpg`. The revert restores the first version. The last command renders C at final quality and saves its style.

Pass `--paper-style build/paper_style.yaml` to the next build (explicit colors stay prioritized), or orchestrate all figures in a manuscript via `scidrawing paper build`. Flows also support `flow explore --vary layout|palette|lighting|finish|journal_style`. For an existing reference image, run `scidrawing analyze-ref ref.png --paper-style-out build/paper_style.yaml` and review its CVD warnings. See the [modeling guide](docs/quick_modeling_guide.md#paper-style) for more options.

---

---

<a id="capabilities"></a>

## Core Capabilities

1. **Open asset ingestion + `free_canvas` layered compositor**. [`open_assets.py`](sci_fig/backends/open_assets.py) and [`open_canvas.py`](sci_fig/compositor/open_canvas.py) ingest workspace-checked PNG/JPG/TIFF/WebP (`image`/`photo` with `crop_uv` and `clip: circle/oval/rounded`), external 3D meshes (`.glb`/`.gltf`/`.obj`/`.stl`), CIF structures, and vector `plot_svg`, layered by `z_index` with multiline text, translucent rounded boxes, halos, curved dashed/bidirectional arrows, rings, and scale bars.
2. **Zero-YAML standalone review (`scidrawing review` / `review_external_figure`)**. [`external_review.py`](sci_fig/validation/external_review.py) audits any external PNG/JPG/TIFF/SVG/PPTX for effective PPI, font consistency, minimum type size, aspect distortion, CVD separation, and flattened-slide risks.
3. **Bilingual Latin + CJK chemical typography**. Supports 13 publication fonts and native `<a:latin>` / `<a:ea>` PPTX font pairing (e.g., `Times New Roman` + `SimSun`) plus live SVG `<tspan>` sub/superscripts.
4. **Optional quick building blocks (18 models + 42 native 2D primitives + 67 offline molecules)**. Ready whenever standard labware, core-shell particles, layered devices, band/energy diagrams, or pastel 2D mechanisms fit—freely mixable with external assets.
5. **15 layouts × 7 journal styles × 6 paper style presets**. Includes `free_canvas`, `free_grid`, `mechanism_canvas`, `continuous_process`, and 8 journal multi-panel layouts, outputting self-contained SHA-256 project bundles.
6. **Agent Skills & MCP server out of the box**. Ships **11 modular [Agent Skills](skills/)** and **24 sandboxed tools via [`scidrawing-mcp`](sci_fig/mcp/server.py)**.

---

<a id="optional-builtins"></a>

## Optional Built-in Quick Primitives & Reference Galleries

> Everything below is preserved as **optional quick building blocks** and visual regression benchmarks (**15 pure-2D vector samples**, **15 cross-discipline 3D/2D templates**, base assets, and full IR flagships). They are never mandatory—for custom instruments, micrographs, or bespoke scenes, start with the open routes above.

<a id="editorial-2d"></a>

### Pure 2D Editorial Vector Primitives Gallery (No Blender · Zero Bitmaps)

For clean top-journal 2D mechanism diagrams, interface comparisons, and AI4Science architectures, `SciDrawing` ships **42 native 2D vector primitives** (including 12 Nature editorial pastel primitives), **67 offline built-in molecules** (skeletal and ball-and-stick with zero external dependencies, plus optional RDKit for arbitrary SMILES), and **4 calibrated journal pastel palettes** (`nature`, `jacs`, `joule`, `advanced_materials`).

All 15 examples live directly in [`examples/editorial_2d/`](examples/editorial_2d/) and **compile in under a second without Blender**. Every build passes `nature_double` audit (`0 errors / 0 warnings`) with `0` SVG `<image>` elements and `0` PPTX `<a:blip>` elements—every atom, grain, arrow, and label stays directly editable in PowerPoint. Click any image to view full size:

### Phase 37 visual upgrade

This upgrade covers all 15 pure-2D editorial figures and all 15 3D/2D discipline figures. Pure 2D adds native radial gradients, organic Voronoi grain paths, inward ring double bonds, and new lipid, DNA, polymer, band, and membrane primitives. The hybrid set adds the `journal_studio` CPU Cycles lookdev, transparent soft contact shadows, wide-panel framing, and polished illustrative external SVG plots. Rebuild the galleries with:

```powershell
.venv\Scripts\python.exe examples\editorial_2d\build_editorial_2d.py --out build\editorial_2d
.venv\Scripts\python.exe examples\disciplines_v3\build_discipline_plots.py
.venv\Scripts\python.exe examples\disciplines_v3\render_all_disciplines.py
```

`tests/test_phase37_visual_upgrade.py` checks native gradients on both output sides, the six new primitives, connected Voronoi paths, and the `journal_studio` configuration. The unified regression entry runs 45 automated suites across Phases 1–40 and can add the live Chrome/PowerPoint QA stage.

### SVG opening compatibility fix

Some older browsers, Illustrator builds, and Office versions opened exported SVG files as a blank canvas or dropped embedded external vector panels. The compiler now declares `xmlns:xlink` on the root element and writes image references as compatible `xlink:href` attributes. The external-SVG sanitizer also converts legacy `href` attributes to `xlink:href`. The resulting files open standalone and remain parseable through the composed SVG, Chrome, and PowerPoint export paths. Pure 2D output remains native vector and gains no bitmap fallback.

<table>
<tr>
<td width="33.3%" align="center" valign="top">
<strong>01 · Catalysis Challenges vs This Work (Nature)</strong><br/>
<a href="assets/gallery/editorial_2d/01_catalysis_editorial.jpg">
  <img src="assets/gallery/editorial_2d/01_catalysis_editorial.jpg" alt="Pure 2D electrocatalysis challenges vs this work Nature editorial vector" />
</a><br/>
<sub>Atomic slab + skeletal molecules + soft fade comparison bands + element legend</sub><br/>
<a href="examples/editorial_2d/01_catalysis_challenges_vs_this_work.yaml">YAML source</a>
</td>
<td width="33.3%" align="center" valign="top">
<strong>02 · Battery SEI &amp; Solvation Loupe (Nature)</strong><br/>
<a href="assets/gallery/editorial_2d/02_battery_sei_editorial.jpg">
  <img src="assets/gallery/editorial_2d/02_battery_sei_editorial.jpg" alt="Pure 2D battery SEI and solvation loupe Nature editorial vector" />
</a><br/>
<sub>Titled frames + radial solvation clusters + tangent circular loupes + grain mosaic</sub><br/>
<a href="examples/editorial_2d/02_battery_sei_solvation_loupe.yaml">YAML source</a>
</td>
<td width="33.3%" align="center" valign="top">
<strong>03 · AI4Science Multimodal Pipeline (Nature)</strong><br/>
<a href="assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg">
  <img src="assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg" alt="Pure 2D AI4Science multimodal architecture Nature editorial vector" />
</a><br/>
<sub>Feature tensor grids + orthogonal connectors + modular pipeline blocks</sub><br/>
<a href="examples/editorial_2d/03_ai4sci_multimodal_pipeline.yaml">YAML source</a>
</td>
</tr>
</table>

<p align="center">
  <strong>09 · Cell signaling &amp; targeted LNP endocytosis (Phase 37 flagship)</strong><br/>
  <a href="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg">
    <img src="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg" alt="Cell signaling and targeted LNP endocytosis" width="96%" />
  </a>
</p>

**2D-09 current figure (open the full-size image directly)**

![2D-09 cell signaling and targeted LNP endocytosis](assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg)

<p align="center">
  <img src="assets/gallery/editorial_2d/editorial_2d_gallery_preview.jpg" alt="Overview of all 15 pure 2D Nature editorial vector templates" width="96%" />
</p>

### All 15 updated pure-2D figures

<table>
<tr>
<td width="33%"><img src="assets/gallery/editorial_2d/01_catalysis_editorial.jpg" alt="01 Catalysis challenges vs this work" /></td>
<td width="33%"><img src="assets/gallery/editorial_2d/02_battery_sei_editorial.jpg" alt="02 Battery SEI and solvation" /></td>
<td width="33%"><img src="assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg" alt="03 AI4Science multimodal pipeline" /></td>
</tr>
<tr>
<td><img src="assets/gallery/editorial_2d/04_photoredox_dual_catalysis.jpg" alt="04 Photoredox dual catalysis" /></td>
<td><img src="assets/gallery/editorial_2d/05_sac_co2rr_tandem_pathway.jpg" alt="05 Single-atom CO2RR tandem pathway" /></td>
<td><img src="assets/gallery/editorial_2d/06_aqueous_zn_battery_solvation.jpg" alt="06 Aqueous Zn-ion battery solvation" /></td>
</tr>
<tr>
<td><img src="assets/gallery/editorial_2d/07_perovskite_interface_passivation.jpg" alt="07 Perovskite interface passivation" /></td>
<td><img src="assets/gallery/editorial_2d/08_biomimetic_cof_membrane_transport.jpg" alt="08 Biomimetic COF membrane sieving" /></td>
<td><img src="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg" alt="09 Cell signaling and targeted LNP endocytosis" /></td>
</tr>
<tr>
<td><img src="assets/gallery/editorial_2d/10_crispr_enzyme_mechanism.jpg" alt="10 CRISPR mechanism" /></td>
<td><img src="assets/gallery/editorial_2d/11_supramolecular_dynamic_polymer.jpg" alt="11 Self-healing dynamic polymer" /></td>
<td><img src="assets/gallery/editorial_2d/12_exciton_tadf_olpl_dynamics.jpg" alt="12 TADF exciton dynamics" /></td>
</tr>
<tr>
<td><img src="assets/gallery/editorial_2d/13_self_driving_lab_closed_loop.jpg" alt="13 Closed-loop self-driving laboratory" /></td>
<td><img src="assets/gallery/editorial_2d/14_environmental_carbon_nitrogen_cycle.jpg" alt="14 Environmental carbon-nitrogen cycle" /></td>
<td><img src="assets/gallery/editorial_2d/15_review_design_strategy_matrix.jpg" alt="15 Review design strategy matrix" /></td>
</tr>
</table>

<details>
<summary><strong>Expand: All 15 Pure 2D Editorial Previews &amp; YAML Sources (01–15)</strong></summary>

- `01` Electrocatalysis challenges vs this work: [preview](assets/gallery/editorial_2d/01_catalysis_editorial.jpg) · [YAML](examples/editorial_2d/01_catalysis_challenges_vs_this_work.yaml)
- `02` Battery SEI & solvation loupe: [preview](assets/gallery/editorial_2d/02_battery_sei_editorial.jpg) · [YAML](examples/editorial_2d/02_battery_sei_solvation_loupe.yaml)
- `03` AI4Science multimodal pipeline: [preview](assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg) · [YAML](examples/editorial_2d/03_ai4sci_multimodal_pipeline.yaml)
- `04` Photoredox dual catalysis: [preview](assets/gallery/editorial_2d/04_photoredox_dual_catalysis.jpg) · [YAML](examples/editorial_2d/04_photoredox_dual_catalysis.yaml)
- `05` Single-atom CO₂RR tandem pathway: [preview](assets/gallery/editorial_2d/05_sac_co2rr_tandem_pathway.jpg) · [YAML](examples/editorial_2d/05_sac_co2rr_tandem_pathway.yaml)
- `06` Aqueous Zn-ion battery solvation: [preview](assets/gallery/editorial_2d/06_aqueous_zn_battery_solvation.jpg) · [YAML](examples/editorial_2d/06_aqueous_zn_battery_solvation.yaml)
- `07` Perovskite interface passivation: [preview](assets/gallery/editorial_2d/07_perovskite_interface_passivation.jpg) · [YAML](examples/editorial_2d/07_perovskite_interface_passivation.yaml)
- `08` Biomimetic COF membrane sieving: [preview](assets/gallery/editorial_2d/08_biomimetic_cof_membrane_transport.jpg) · [YAML](examples/editorial_2d/08_biomimetic_cof_membrane_transport.yaml)
- `09` Cell signaling & LNP endocytosis: [preview](assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg) · [YAML](examples/editorial_2d/09_cell_signaling_lnp_endocytosis.yaml)
- `10` CRISPR-Cas9 enzyme mechanism: [preview](assets/gallery/editorial_2d/10_crispr_enzyme_mechanism.jpg) · [YAML](examples/editorial_2d/10_crispr_enzyme_mechanism.yaml)
- `11` Dynamic covalent self-healing polymer: [preview](assets/gallery/editorial_2d/11_supramolecular_dynamic_polymer.jpg) · [YAML](examples/editorial_2d/11_supramolecular_dynamic_polymer.yaml)
- `12` TADF / OLPL exciton dynamics: [preview](assets/gallery/editorial_2d/12_exciton_tadf_olpl_dynamics.jpg) · [YAML](examples/editorial_2d/12_exciton_tadf_olpl_dynamics.yaml)
- `13` Closed-loop self-driving laboratory: [preview](assets/gallery/editorial_2d/13_self_driving_lab_closed_loop.jpg) · [YAML](examples/editorial_2d/13_self_driving_lab_closed_loop.yaml)
- `14` Coupled environmental C–N cycle: [preview](assets/gallery/editorial_2d/14_environmental_carbon_nitrogen_cycle.jpg) · [YAML](examples/editorial_2d/14_environmental_carbon_nitrogen_cycle.yaml)
- `15` Review design strategy matrix: [preview](assets/gallery/editorial_2d/15_review_design_strategy_matrix.jpg) · [YAML](examples/editorial_2d/15_review_design_strategy_matrix.yaml)

</details>

```powershell
# Rebuild all 15 pure 2D editorial figures locally without Blender (SVG + PPTX + critique_figure)
.venv/Scripts/python.exe examples/editorial_2d/build_editorial_2d.py --out build/editorial_2d
```

---

---

<a id="disciplines"></a>

## 15 Cross-Discipline 3D/2D Templates (Optional Built-in Presets)

<p align="center">
  <img src="assets/gallery/disciplines/disciplines_gallery_preview.jpg" alt="Overview of 15 cross-discipline journal-style scientific figures rendered by SciDrawing" width="96%" />
</p>
<p align="center">
  <sub><strong>15 Cross-Discipline 3D/2D Journal Figures</strong>: all 15 rendered locally on Blender 4.3.2 Cycles CPU with PowerPoint COM edit/save/reopen verification.</sub>
</p>

The original eight figures below were rendered locally from short `flow.yaml` specs on Blender 4.3.2 Cycles (CPU-only). Every figure passed visual inspection and a real Windows PowerPoint COM roundtrip test (open → move a 3D picture → edit a native textbox → save copy → reopen and verify, with source SHA-256 untouched: **8/8 PASS for the original baseline**). Click any preview to view full size.

> Note: Heavy regenerable render outputs (`assets/`, `assets_standalone/`, PDFs, PPTXs, and full-size PNGs) are gitignored to keep the repo light. All source `flow.yaml`, custom `plot_*.svg` vectors, and compact previews are tracked; run the two commands in Quick Start to rebuild full deliverables locally.

<table>
<tr>
<td width="50%" align="center">
<strong>01 · Solid-State Battery Interface (Nature Energy style)</strong><br/>
<a href="assets/gallery/disciplines/01_solid_state_battery.jpg">
  <img src="assets/gallery/disciplines/01_solid_state_battery.jpg" alt="01 Solid-state battery interface hero_detail_plot nature" />
</a><br/>
<code>hero_detail_plot</code> · <code>nature</code><br/>
Stepped multilayer cutaway + LiF interface migration + native barrier profile<br/>
<a href="examples/disciplines_v3/01_solid_state_battery/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>02 · Heterogeneous Catalysis (Nature Catalysis style)</strong><br/>
<a href="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg">
  <img src="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg" alt="02 Heterogeneous catalysis triptych_wide nature" />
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
  <img src="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg" alt="03 Perovskite optoelectronics hero_loupe_band advanced_materials" />
</a><br/>
<code>hero_loupe_band</code> · <code>advanced_materials</code><br/>
5-layer device with surface scatter + circular COD 4127359 octahedra loupe + band alignment<br/>
<a href="examples/disciplines_v3/03_perovskite_optoelectronics/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>04 · Biomedical LNP Delivery (Nature Biomed. Eng. / Cell style)</strong><br/>
<a href="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg">
  <img src="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg" alt="04 Biomedical LNP delivery top_flow_bottom_plot editorial_card" />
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
  <img src="assets/gallery/disciplines/05_environmental_membrane.jpg" alt="05 Environmental membrane science_banner_split science" />
</a><br/>
<code>science_banner_split</code> · <code>science</code><br/>
Top-banner 3D SDF honeycomb nanopore membrane + sieving view + rejection bar SVG<br/>
<a href="examples/disciplines_v3/05_environmental_membrane/flow.yaml">flow.yaml</a> · <a href="examples/disciplines_v3/05_environmental_membrane/plot_membrane_perf.svg">plot_membrane_perf.svg</a>
</td>
<td width="50%" align="center">
<strong>06 · Condensed-Matter Crystal Defect (Nature Physics / PRL style)</strong><br/>
<a href="assets/gallery/disciplines/06_condensed_matter_crystal.jpg">
  <img src="assets/gallery/disciplines/06_condensed_matter_crystal.jpg" alt="06 Condensed matter crystal defect asymmetric_right_hero minimal" />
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
  <img src="assets/gallery/disciplines/07_polymer_microcapsule.jpg" alt="07 Polymer microcapsule serpentine_2x2 editorial_card" />
</a><br/>
<code>serpentine_2x2</code> · <code>editorial_card</code><br/>
4-step serpentine flow: emulsification beaker → loaded capsule → trigger rupture → diffusion<br/>
<a href="examples/disciplines_v3/07_polymer_microcapsule/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>08 · MEMS Thin-Film Gas Sensor (Nature Electronics style)</strong><br/>
<a href="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg">
  <img src="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg" alt="08 MEMS thin-film sensor dual_3d_wide_plot nature" />
</a><br/>
<code>dual_3d_wide_plot</code> · <code>nature</code><br/>
Dual 3D views (nanorod sensing array + thin-film stack) + wide dynamic pulse response SVG<br/>
<a href="examples/disciplines_v3/08_mems_thinfilm_sensor/flow.yaml">flow.yaml</a> · <a href="examples/disciplines_v3/08_mems_thinfilm_sensor/plot_sensor_response.svg">plot_sensor_response.svg</a>
</td>
</tr>
</table>

### All 15 updated 3D/2D hybrid figures

<table>
<tr>
<td width="33%"><img src="assets/gallery/disciplines/01_solid_state_battery.jpg" alt="01 Solid-state battery interface" /></td>
<td width="33%"><img src="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg" alt="02 Heterogeneous catalysis" /></td>
<td width="33%"><img src="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg" alt="03 Perovskite optoelectronics" /></td>
</tr>
<tr>
<td><img src="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg" alt="04 Biomedical LNP delivery" /></td>
<td><img src="assets/gallery/disciplines/05_environmental_membrane.jpg" alt="05 Environmental membrane separation" /></td>
<td><img src="assets/gallery/disciplines/06_condensed_matter_crystal.jpg" alt="06 Condensed-matter crystal defect" /></td>
</tr>
<tr>
<td><img src="assets/gallery/disciplines/07_polymer_microcapsule.jpg" alt="07 Responsive polymer microcapsule" /></td>
<td><img src="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg" alt="08 MEMS thin-film gas sensor" /></td>
<td><img src="assets/gallery/disciplines/09_electrocatalysis_co2rr_gde.jpg" alt="09 CO2RR gas-liquid-solid GDE" /></td>
</tr>
<tr>
<td><img src="assets/gallery/disciplines/10_photocatalysis_heterojunction.jpg" alt="10 Photocatalytic core-shell heterojunction" /></td>
<td><img src="assets/gallery/disciplines/11_nanofluidic_ion_sieving.jpg" alt="11 Nanofluidic 2D ion sieving" /></td>
<td><img src="assets/gallery/disciplines/12_flexible_wearable_sensor.jpg" alt="12 Flexible wearable pressure sensor" /></td>
</tr>
<tr>
<td><img src="assets/gallery/disciplines/13_targeted_nanomedicine_tme.jpg" alt="13 Targeted TME nanomedicine delivery" /></td>
<td><img src="assets/gallery/disciplines/14_porous_mof_carbon_capture.jpg" alt="14 Porous MOF carbon capture" /></td>
<td><img src="assets/gallery/disciplines/15_cvd_thermal_synthesis.jpg" alt="15 High-temperature CVD synthesis" /></td>
</tr>
</table>

<details>
<summary><strong>Expand: 7 New Live-Rendered 3D/2D Discipline Figures (09–15)</strong></summary>

- `09` CO₂RR gas–liquid–solid GDE: [preview](assets/gallery/disciplines/09_electrocatalysis_co2rr_gde.jpg) · [flow.yaml](examples/disciplines_v3/09_electrocatalysis_co2rr_gde/flow.yaml)
- `10` Photocatalytic core–shell heterojunction: [preview](assets/gallery/disciplines/10_photocatalysis_heterojunction.jpg) · [flow.yaml](examples/disciplines_v3/10_photocatalysis_heterojunction/flow.yaml)
- `11` Nanofluidic 2D ion sieving: [preview](assets/gallery/disciplines/11_nanofluidic_ion_sieving.jpg) · [flow.yaml](examples/disciplines_v3/11_nanofluidic_ion_sieving/flow.yaml)
- `12` Flexible wearable pressure sensor: [preview](assets/gallery/disciplines/12_flexible_wearable_sensor.jpg) · [flow.yaml](examples/disciplines_v3/12_flexible_wearable_sensor/flow.yaml)
- `13` Targeted TME nanomedicine delivery: [preview](assets/gallery/disciplines/13_targeted_nanomedicine_tme.jpg) · [flow.yaml](examples/disciplines_v3/13_targeted_nanomedicine_tme/flow.yaml)
- `14` Porous MOF carbon capture: [preview](assets/gallery/disciplines/14_porous_mof_carbon_capture.jpg) · [flow.yaml](examples/disciplines_v3/14_porous_mof_carbon_capture/flow.yaml)
- `15` High-temperature CVD 4-step synthesis: [preview](assets/gallery/disciplines/15_cvd_thermal_synthesis.jpg) · [flow.yaml](examples/disciplines_v3/15_cvd_thermal_synthesis/flow.yaml)

</details>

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
  <img src="examples/out_solid_state_battery_v2.project/qa_v2_svg_thumb.jpg" alt="Solid-state battery cutaway, LiF interface detail, and illustrative migration barriers" />
</a><br/>
<sub>Stepped cutaway stack + enlarged LiF interface + ray-cast projected ion paths + native 2D migration barriers (illustrative values only; no experimental or DFT claim).</sub><br/>
<a href="examples/solid_state_battery_v2.figure.json">Figure IR</a> · <a href="examples/out_solid_state_battery_v2.project/figure_editable.svg">SVG</a> · <a href="examples/out_solid_state_battery_v2.project/figure_editable.pptx">PPTX</a> · <a href="examples/out_solid_state_battery_v2.project/qa_v2_ppt_thumb.jpg">PowerPoint preview</a>
</td>
<td width="50%" align="center" valign="top">
<strong>Flagship 2 · γ-CsPbI₃ Solar Cell &amp; Coordination Octahedra</strong><br/>
<a href="examples/out_perovskite_solar_cell_v2.project/qa_v2_svg_thumb.jpg">
  <img src="examples/out_perovskite_solar_cell_v2.project/qa_v2_svg_thumb.jpg" alt="Five-layer perovskite solar cell, COD 4127359 coordination octahedra, and band alignment" />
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
<summary><strong>Expand: All 18 Models, 42 2D Primitives, 15 Layouts &amp; Additional Figure IR Examples</strong></summary>

### 18 Models (`AssetSpec`)
- **Lab & Materials Morphology (7)**: `beaker`, `tube_furnace`, `core_shell_particle`, `nanosheet`, `porous_sphere`, `crystal`, `interface`
- **Cross-Discipline Devices & Bio/Membranes (5)**: `layered_device`, `nanocarrier`, `cell_membrane`, `separation_membrane`, `nanorod_array`
- **Native 2D Mechanisms, Molecules & External Plots (6)**: `band_diagram`, `energy_diagram`, `catalytic_cycle`, `molecule`, `schematic_scene`, `plot_svg`

### 42 Native `schematic_scene` 2D Primitives
- **12 Nature Editorial Pastel Primitives**: `fade_band`, `soft_cluster`, `atomic_slab`, `circular_loupe`, `voronoi_mosaic`, `solvation_cluster`, `titled_frame`, `tensor_grid`, `pipeline_module`, `bullet_summary`, `divider_line`, `legend_bar`
- **6 Shaded 2D Scientific Composites**: `tube_furnace_2d`, `electrochemical_cell_2d`, `layered_device_2d`, `porous_membrane_2d`, `core_shell_cutaway_2d`, `microfluidic_chip_2d`
- **18 Mechanism, Molecular & Physical Primitives**: `molecule_inline`, `reaction_profile_mini`, `transfer_arc`, `text_callout`, `photon_wave`, `electron_arrow`, `ion_badge`, `thermal_waves`, `electric_field`, `curved_flow`, `electrode_plate`, `substrate_block`, `membrane_strip`, `vessel_2d`, `nanoparticle_2d`, `energy_level_mini`, `bracket`, `callout_pill`

### 15 Layouts & 7 Journal Styles
- **8 Journal Multi-Panel Layouts**: `hero_detail_plot`, `triptych_wide`, `hero_loupe_band`, `top_flow_bottom_plot`, `science_banner_split`, `asymmetric_right_hero`, `serpentine_2x2`, `dual_3d_wide_plot`
- **3 General Grid Layouts**: `row`, `two_rows`, `quad_grid`
- **4 Free Mechanism & Continuous Canvases**: `free_canvas`, `free_grid`, `mechanism_canvas`, `continuous_process`
- **7 Journal Styles**: `nature`, `science`, `advanced_materials`, `jacs`, `joule`, `minimal`, `editorial_card`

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
| **Pure 2D / 2.5D Native Vector (`flat` / `scientific_2.5d`)** | Python dependencies only (**no Blender**) | Live-verified | SVG and PPTX share deterministic geometry with zero bitmaps. Switch to 3D for volumetric microstructure detail. |
| **Molecular Structures** | 67 offline molecules + explicit `atoms`/`bonds`; optional `pip install -e ".[chemistry]"` (RDKit) | Offline verified | Without RDKit, unknown SMILES fail clearly with install command and explicit `atoms`/`bonds` guidance. |
| **3D Cycles (`soft_3d` / `realistic_3d` / `cover`)** | Blender `4.3+` or `scidrawing install-runtime bpy` | Live-verified | Runs on CPU-only laptops. Missing Blender errors cleanly without silent 2D downgrade. |
| **PDF / 300–600 DPI PNG & External SVG** | Chrome or Edge (`SCI_FIG_CHROME_BIN` supported) | Live-verified | Missing browser fails closed with `EXPORT_BACKEND_MISSING`. |
| **PPTX Export & Editing** | Export needs only `python-pptx`; COM roundtrip tests need Windows PowerPoint | 15 2D + 15 disciplines + flagships PASS | 2D elements, molecules, arrows, and labels are native shapes; 3D views are movable transparent pictures. |
| **Optional Intel OSPRay 3.2 CPU** | External native shared library | Skipped when absent | Cycles is default; OSPRay activates only when explicitly selected and installed. |

---

<a id="structure"></a>

## Repository Layout

```text
Sci Scientific Drawing Workflow/
├── README.md / README_EN.md
├── REVIEW.md                           # Phases 19–37 review & verification checklist
├── pyproject.toml / requirements-lock.txt
├── assets/
│   ├── hero_banner.jpg                 # README hero banner
│   ├── workflow_banner.svg             # Chinese 5-stage pipeline diagram
│   ├── workflow_banner_en.svg          # English 5-stage pipeline diagram
│   └── gallery/
│       ├── editorial_2d/               # 15 pure 2D Nature editorial previews + overview
│       └── disciplines/                # Individual 3D/2D previews for all 15 templates (01–15)
├── docs/
│   ├── quick_modeling_guide.md         # 3-minute quickstart, agent setup & parameter guide (ZH)
│   ├── journal_visual_corpus_report.md # 2,500-paper Europe PMC corpus report & visual grammar
│   ├── architecture_v2.md              # Figure IR v1.1.0 architecture
│   └── poc_spec.md                     # Product positioning & CPU performance baseline
├── sci_fig/
│   ├── asset_specs.py / flow_specs.py  # 18 models & 15 layouts, path containment & IR lowering
│   ├── paper_style.py / explore.py     # Paper style presets, 4-up exploration & cross-figure reuse
│   ├── history.py / modeling.py / cli.py # Revision history, revert comparisons, caching & CLI
│   ├── lif.cif                         # Bundled default LiF CIF (COD 9008667)
│   ├── ir/                             # schema_v1.json, SSOT & validator.py
│   ├── backends/                       # Cycles worker, molecule_adapter, vector2d (42 primitives) & external_svg
│   ├── compositor/                     # Multi-panel compiler (incl. loupe), atomic locks, edits & cache
│   ├── export/                         # Fail-closed PDF/PNG/TIFF publication export
│   ├── layout/                         # Narrative layout & physical-mm presets
│   ├── validation/                     # L1–L5 scientific, CVD/contrast, render_audit & critique gates
│   ├── design/                         # Reference figure visual grammar analyzer
│   └── mcp/                            # Path-sandboxed stdio MCP server (24 tools + 11 Skill resources)
├── skills/                             # 11 modular Agent Skills (figure-grill-interview + sci-fig-workflow + 9 domain skills)
├── examples/
│   ├── editorial_2d/                   # 15 zero-Blender pure 2D editorial YAMLs & build script
│   ├── disciplines_v3/                 # 15 cross-discipline flow.yaml specs, plot SVGs & batch runner
│   ├── showcase_v3/                    # 7 base models, 4-step flow & CPU/PPTX benchmarks
│   ├── asset_specs/ & flows/           # Minimal spec recipes
│   └── *.figure.json / extensions/     # Flagship & domain full Figure IR examples
├── benchmarks/                         # CPU timing & PowerPoint COM roundtrip scripts
└── tests/
    ├── run_regression.py               # Unified regression runner (Phases 1–40: 45 automated suites + 1 live QA)
    └── test_phase1..37_*.py            # Watertight mesh, sandbox, cache, native 2D & release readiness tests
```

---

<a id="mcp"></a>

## Incremental Edits, Object Locks, MCP Server & Regression Suite

Once a main figure is close to final, lock critical objects in out-of-band `.locks.json` before applying atomic patches:

```powershell
.venv/Scripts/scidrawing.exe lock build/perovskite.project --object-id obj_device
.venv/Scripts/scidrawing.exe edit build/perovskite.project --patch patch.json
.venv/Scripts/scidrawing.exe audit build/perovskite.project --journal nature_double --strict
.venv/Scripts/scidrawing.exe unlock build/perovskite.project --object-id obj_device
```

- **MCP stdio server (`scidrawing-mcp` / `scidrawing mcp`)**: Exposes **24 path-sandboxed tools**, plus `Figure IR v1` Schema and all **11 [Agent Skills](skills/)** as standard MCP Resources (`sci-fig-mcp` stays supported as an alias).
- **Regression suite**: Run `.venv/Scripts/python.exe tests/run_regression.py --skip-qa` from the repository root to execute all 45 automated suites across Phases 1–40. Omitting `--skip-qa` adds one live Chrome + PowerPoint COM QA stage, for 46 stages total.

<details>
<summary><strong>Expand: All 24 MCP Tools &amp; 11 Agent Skills</strong></summary>

- **24 MCP Tools**:
  - High-level modeling & exploration (11): `asset_build`, `asset_explore`, `asset_pick`, `asset_history`, `asset_revert`, `flow_build`, `flow_explore`, `flow_pick`, `flow_history`, `flow_revert`, `paper_build`
  - Discovery, inspection & critique (4): `review_external_figure`, `list_models`, `inspect_render`, `critique_figure`
  - Low-level Figure IR, locks & export (9): `probe`, `validate`, `build`, `edit`, `lock`, `unlock`, `audit`, `analyze-ref`, `export`
- **11 Agent Skills**: `figure-grill-interview`, `sci-fig-workflow`, `figure-critique-compliance`, `publication-compliance`, `reference-analysis`, `scientific-semantics`, `semantic-color-lookdev`, `typography-chem-notation`, `visual-narrative-composition`, `biomedical-delivery-figures`, `optoelectronic-device-figures`

</details>

---

## License

- Core package (`sci_fig`): [MIT License](LICENSE).
- Optional Blender subprocess script (`sci_fig/backends/_blender_worker.py`, importing `bpy` inside an isolated subprocess): GPL-3.0-or-later compatible when distributed with Blender (see [pyproject.toml](pyproject.toml)).

## Cross-Discipline Template Library & Corpus Survey

The repository ships **15 pure 2D editorial vector specs** ([`examples/editorial_2d/`](examples/editorial_2d/)) and **15 3D/2D hybrid discipline flows** ([`examples/disciplines_v3/`](examples/disciplines_v3/), all 15 live-rendered on Blender 4.3.2 Cycles CPU with PowerPoint COM edit verification). Build the vector library with `examples/editorial_2d/build_editorial_2d.py --out <dir>` (filter via `--only "04,09"`).

Live corpus collection via the Europe PMC REST API retrieved **2,500 open-access 2021–2025 papers** across 10 mainstream discipline buckets with 0 errors (including 241 *Nature Communications* and 63 *Science Advances* records). See [`collect_journal_figure_corpus.py`](docs/research/collect_journal_figure_corpus.py) and [`journal_visual_corpus_report.md`](docs/journal_visual_corpus_report.md) for the exact queries, DOIs, and scope boundary.
