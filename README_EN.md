<p align="center">
  <img src="assets/hero_banner.jpg" alt="SciDrawing — Open Scientific Figure Workflow, Free-Canvas Compositor & Independent Review Framework" width="100%" />
</p>

<p align="center">
  <a href="README.md">简体中文</a> &nbsp;|&nbsp; <strong>English</strong>
</p>

<a id="why"></a>

**SciDrawing is an open framework for scientific illustrations, mechanisms and fabrication workflows.** Arrange your own SVGs, Blender renders or experimental photos on `free_canvas`, then add labels, chemical formulas and arrows you can edit in PowerPoint. Already have a figure? Check it directly with `scidrawing review`.

<p align="center">
  <a href="#quickstart">Quick start</a> &nbsp;·&nbsp;
  <a href="#open-workflow">Choose a workflow</a> &nbsp;·&nbsp;
  <a href="#open-showcase">5 original showcases</a> &nbsp;·&nbsp;
  <a href="#journal-benchmarks">7 paper comparisons</a> &nbsp;·&nbsp;
  <a href="#agent">Agent setup</a> &nbsp;·&nbsp;
  <a href="#optional-builtins">30 examples</a> &nbsp;·&nbsp;
  <a href="#reference">Reference</a>
</p>

<table>
<tr>
<th width="33%" align="center">Fabrication</th>
<th width="33%" align="center">3D interfaces</th>
<th width="33%" align="center">Multiscale delivery</th>
</tr>
<tr>
<td align="center" valign="middle"><a href="examples/journal_benchmark_open/04_synthesis_fabrication_flow/preview.jpg"><img src="examples/journal_benchmark_open/04_synthesis_fabrication_flow/preview.jpg" alt="Chiral photonic film" width="100%" /></a></td>
<td align="center" valign="middle"><a href="examples/journal_benchmark_open/05_interface_mechanism_3d/preview.jpg"><img src="examples/journal_benchmark_open/05_interface_mechanism_3d/preview.jpg" alt="Li–S battery interlayers" width="100%" /></a></td>
<td align="center" valign="middle"><a href="examples/journal_benchmark_open/07_multiscale_flowchart_2d/preview.jpg"><img src="examples/journal_benchmark_open/07_multiscale_flowchart_2d/preview.jpg" alt="Nanovesicle uptake" width="100%" /></a></td>
</tr>
<tr>
<td align="center">Chiral photonic film<br/><a href="#fig-04">Compare</a> · <a href="examples/journal_benchmark_open/04_synthesis_fabrication_flow/flow.yaml">YAML</a> · <a href="examples/journal_benchmark_open/04_synthesis_fabrication_flow/render.py">Artwork code</a></td>
<td align="center">Li–S battery interlayers<br/><a href="#fig-05">Compare</a> · <a href="examples/journal_benchmark_open/05_interface_mechanism_3d/flow.yaml">YAML</a> · <a href="examples/journal_benchmark_open/05_interface_mechanism_3d/render.py">Artwork code</a></td>
<td align="center">Nanovesicle uptake<br/><a href="#fig-07">Compare</a> · <a href="examples/journal_benchmark_open/07_multiscale_flowchart_2d/flow.yaml">YAML</a> · <a href="examples/journal_benchmark_open/07_multiscale_flowchart_2d/generate.py">Artwork code</a></td>
</tr>
</table>

<a id="quickstart"></a>

## Quick start

Open PowerShell at the repository root. This example uses Python 3.12 and Chrome or Edge. It reuses the supplied artwork, so you can build it without Blender or PowerPoint. See the [setup guide in Chinese](docs/quick_modeling_guide.md) for other options.

```powershell
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
.venv/Scripts/python.exe -m pip install -e . --no-deps
.venv/Scripts/scidrawing.exe probe
```

### Three-step low-barrier workflow (from a folder or PPTX draft)

Already have plots, photos, meshes, or a PowerPoint draft? Skip writing YAML from scratch (choose one starting path):

```powershell
# 1a. Start from an asset folder -> generates my_figures/flow.yaml
.venv/Scripts/scidrawing.exe init my_figures/ --journal nature_double --out my_figures/flow.yaml

# 1b. Or import an existing PPTX draft -> generates build/imported/flow.yaml (use that path in steps 2–3)
.venv/Scripts/scidrawing.exe import draft.pptx --out build/imported --journal nature_double

# 2. Iterate interactively: live SVG inspector or deterministic autofix + write-back
#    (replace my_figures/flow.yaml with build/imported/flow.yaml if you started from 1b)
.venv/Scripts/scidrawing.exe preview my_figures/flow.yaml
.venv/Scripts/scidrawing.exe flow build my_figures/flow.yaml --out build/fig1 --autofix --write-back --journal nature_double

# 3. Atomic delivery: sync PPTX edits, rebuild at final quality, strictly audit, export 600 DPI, and review all 5 formats
#    (omit `--sync edited.pptx` if you did not edit PPTX; `sync` alone only updates YAML and requires a rebuild before export)
.venv/Scripts/scidrawing.exe deliver my_figures/flow.yaml --sync edited.pptx --out build/fig1 --journal nature_double --strict
```

You can also shoot multi-view transparent Cycles studio PNGs from any workspace 3D mesh via `scidrawing mesh shoot model.glb --out build/shots`, or extract a zero-pixel-copy `free_canvas` layout skeleton from a reference figure via `scidrawing analyze-ref ref.png --skeleton-out skeleton.yaml`.

### Check an existing figure

Replace `finished.pptx` with your file. Standalone review also accepts SVG, PDF, PNG, JPEG and TIFF. No YAML is required.

```powershell
.venv/Scripts/scidrawing.exe review finished.pptx --journal nature_double --out review.json
```

### Build a fabrication diagram

Recreate the first example using [the configuration for 04](examples/journal_benchmark_open/04_synthesis_fabrication_flow/flow.yaml). Audit the project before exporting a 600 DPI TIFF.

```powershell
.venv/Scripts/scidrawing.exe flow build examples/journal_benchmark_open/04_synthesis_fabrication_flow/flow.yaml --out build/readme-film --quality final
.venv/Scripts/scidrawing.exe audit build/readme-film --journal nature_double --strict
.venv/Scripts/scidrawing.exe review build/readme-film/figure_editable.pptx --journal nature_double
.venv/Scripts/scidrawing.exe export build/readme-film --formats tiff --dpi 600
.venv/Scripts/scidrawing.exe review build/readme-film --journal nature_double
```

Open `build/readme-film/figure_editable.pptx` and try changing a process label or moving the circular inset. The same folder contains `figure_editable.svg`, `figure.pdf` and `figure_300dpi.png`. Find the TIFF under `exports/figure_600dpi.tif`.

<a id="open-workflow"></a>

## Choose a workflow by what you already have

| Starting point | How to use SciDrawing | Examples |
| --- | --- | --- |
| ① Photos or text-free renders | Place an `image` or `photo`, clean margins/backgrounds with `auto_trim`/`remove_bg`, crop detail views and add `end: auto` callouts. | [Moiré graphene](#show-04) · [LLZO battery](#show-03) · [Film fabrication](#fig-04) |
| ② Vector art, meshes or crystal data | Import SVG with `plot_svg`, import or shoot studio renders of GLB/OBJ/STL with `mesh` / `scidrawing mesh shoot`, and read CIF with `crystal`. | [CAR-T synapse](#show-01) · [Quantum chip](#show-02) · [Hydrogel robot](#show-05) |
| ③ A blank canvas or PPTX draft | Scaffold with `init`/`import`, or mix 18 optional models and 42 native 2D primitives with your own assets. | [Three-step start](#quickstart) · [Vector gallery](#editorial-2d) |
| ④ A finished figure or slide | Run `scidrawing review` for format-specific checks; sync PowerPoint edits back into YAML via `scidrawing sync`. | [Standalone review](#quickstart) |

<a id="hero"></a>

<p align="center">
  <img src="assets/workflow_banner_en.svg" alt="SciDrawing open workflow and optional deterministic compilation pipeline" width="100%" />
</p>

<a id="capabilities"></a>

**What can you edit?** Labels, chemical subscripts and superscripts, arrows and legends are native objects. In PowerPoint, photos, 3D renders and imported SVG panels move as individual pictures. Edit the artwork source to change pore geometry or particle positions. Example 07 retains vector paths in SVG. Its PPTX contains four picture panels, 25 text boxes and 26 native vector shapes.

**Subscript/superscript typography & live glyph geometry guard.** Chemical formulas, isotopes and math scripts (such as `H_2O`, `Fe^{2+}`, `^{13}C`, `Li_7La_3Zr_2O_{12}`, and Unicode sub/superscripts) are normalized into Illustrator-compatible SVG 1.1 numeric `dy` shifts/resets and native PPTX `baseline` offsets, preserving italic math variables, literal underscores and line wrapping across `scidrawing sync` round-trips. Bilingual Latin/CJK labels use full-width `cjk_font_family` metrics and script-aware line spacing so subscripts do not clip at box edges or collide across lines. Imported external SVGs automatically normalize `baseline-shift` and flag edge-clipping risks; for rendered-glyph verification, `audit_publication_compliance(..., check_svg_geometry=True)`, `review_external_figure(..., check_svg_geometry=True)`, and `svg_bbox_guard.audit_svg_geometry()` inspect real Chromium CDP bounding boxes inside an isolated sandbox to catch canvas clipping, container overflow, multiline collisions and label overlap.

<details>
<summary>How a callout follows an image</summary>

In 04, `washed` is the film after extraction. The target lies 65% across and 28% down from its top left. Move the layer and rebuild to keep the leader on the same pore. The label endpoint uses separate canvas coordinates in `end`.

```yaml
overlays:
  - type: elbow_callout
    id: cavity
    unit: mm
    z_index: 20
    target: {ref: washed, at: [0.65, 0.28]}
    end: [156, 84]
    text: Pore
    color: '#192E43'
    side: right
    dot: true
    font_size_pt: 8
    halo: true
```

</details>

<a id="open-showcase"></a>

## Five original multi-modal showcases (2D, 2.5D & 3D)

All five cross-discipline originals below were built locally with the open workflow (`layout: free_canvas`, declarative `grid`/relative placement, `end: auto` avoidance, `--autofix`, `auto_trim`, `scidrawing mesh shoot`, and native rich chemical text) using **zero built-in discipline models, zero legacy fixed layouts, and zero AI diffusion**. Every figure passed `scidrawing audit --journal nature_double --strict` (0 errors, 0 warnings) and five-format `scidrawing review` across SVG, PPTX, PDF, 300 DPI PNG, and 600 DPI TIFF (0 findings). Quantitative curves are illustrative.

[01 CAR-T synapse (2D)](#show-01) · [02 Transmon chip (2.5D)](#show-02) · [03 LLZO battery (2.5D+3D)](#show-03) · [04 Moiré graphene (3D)](#show-04) · [05 Hydrogel robot (3D + mesh shoot)](#show-05)

<a id="show-01"></a>

### 01 · Pure 2D zero-bitmap vector: CAR-T immune synapse & TME remodeling

<p align="center">
  <a href="examples/open_showcase/01_2d_cart_synapse/preview.jpg">
    <img src="examples/open_showcase/01_2d_cart_synapse/preview.jpg" alt="Pure 2D vector showcase: CAR-T immune synapse activation and tumor microenvironment remodeling" width="100%" />
  </a><br/>
  Zero-bitmap vector SVG + editable PPTX (27 native text boxes, 3-column declarative <code>grid</code>, <code>end: auto</code> callouts) · <a href="examples/open_showcase/01_2d_cart_synapse/flow.yaml">YAML</a> · <a href="examples/open_showcase/01_2d_cart_synapse/generate_svgs.py">Vector code</a>
</p>

<a id="show-02"></a>

### 02 · 2.5D isometric hardware: 3D flip-chip superconducting transmon & cryogenic readout

<p align="center">
  <a href="examples/open_showcase/02_25d_quantum_chip/preview.jpg">
    <img src="examples/open_showcase/02_25d_quantum_chip/preview.jpg" alt="2.5D isometric showcase: 3D flip-chip superconducting transmon architecture and cryogenic readout" width="100%" />
  </a><br/>
  30° exploded isometric hardware + circular Josephson junction inset (<code>zoom_connector</code>) + native <code>300 K → 10 mK</code> colorbar + 7 auto callouts · <a href="examples/open_showcase/02_25d_quantum_chip/flow.yaml">YAML</a> · <a href="examples/open_showcase/02_25d_quantum_chip/generate_assets.py">Vector code</a>
</p>

<a id="show-03"></a>

### 03 · 2.5D + real 3D Cycles hybrid: Garnet LLZO grain-boundary engineering

<p align="center">
  <a href="examples/open_showcase/03_hybrid_llzo_battery/preview.jpg">
    <img src="examples/open_showcase/03_hybrid_llzo_battery/preview.jpg" alt="2.5D + 3D Cycles hybrid showcase: Garnet LLZO solid-state electrolyte grain-boundary engineering" width="100%" />
  </a><br/>
  Blender 4.3.2 Cycles AgX 3D cutaways (<code>auto_trim</code>, 494–814 PPI) + <code>Li₇La₃Zr₂O₁₂</code> polyhedral cage inset + vector Nyquist/CCD curves · <a href="examples/open_showcase/03_hybrid_llzo_battery/flow.yaml">YAML</a> · <a href="examples/open_showcase/03_hybrid_llzo_battery/render_llzo_scenes.py">Cycles code</a> · <a href="examples/open_showcase/03_hybrid_llzo_battery/make_electrochem_plots.py">Plot code</a>
</p>

<a id="show-04"></a>

### 04 · Full 3D condensed-matter studio: Magic-angle twisted bilayer graphene Moiré device

<p align="center">
  <a href="examples/open_showcase/04_3d_moire_graphene/preview.jpg">
    <img src="examples/open_showcase/04_3d_moire_graphene/preview.jpg" alt="Full 3D Cycles showcase: Magic-angle twisted bilayer graphene Moire superlattice and dual-gate hBN device" width="100%" />
  </a><br/>
  1,654 carbon atoms &amp; 2,380 C–C bonds under cutaway translucent hBN + top-down Moiré circular inset (564 PPI) + flat-band LDOS colorbar &amp; plot · <a href="examples/open_showcase/04_3d_moire_graphene/flow.yaml">YAML</a> · <a href="examples/open_showcase/04_3d_moire_graphene/render_3d.py">Cycles code</a> · <a href="examples/open_showcase/04_3d_moire_graphene/generate_plot.py">Plot code</a>
</p>

<a id="show-05"></a>

### 05 · Full 3D soft robotics + `mesh shoot`: Magneto-responsive hydrogel microrobot

<p align="center">
  <a href="examples/open_showcase/05_3d_hydrogel_robot/preview.jpg">
    <img src="examples/open_showcase/05_3d_hydrogel_robot/preview.jpg" alt="Full 3D bio-microrobotics showcase: Magneto-responsive helical hydrogel microrobot for vascular delivery" width="100%" />
  </a><br/>
  3-stage translucent SSS hydrogel 3D narrative + zero-code <code>scidrawing mesh shoot</code> OBJ studio shots (705–751 PPI) + propulsion &amp; release curves · <a href="examples/open_showcase/05_3d_hydrogel_robot/flow.yaml">YAML</a> · <a href="examples/open_showcase/05_3d_hydrogel_robot/scripts/01_build_helical_mesh.py">Mesh code</a> · <a href="examples/open_showcase/05_3d_hydrogel_robot/scripts/02_render_3d_stages.py">Cycles code</a>
</p>

<details>
<summary>Rebuild any showcase offline without Blender (reusing supplied artwork)</summary>

```powershell
# Example: rebuild 04 Moire graphene with autofix and run strict five-format checks
.venv/Scripts/scidrawing.exe flow build examples/open_showcase/04_3d_moire_graphene/flow.yaml --out build/open-moire --autofix --journal nature_double --quality final
.venv/Scripts/scidrawing.exe audit build/open-moire --journal nature_double --strict
.venv/Scripts/scidrawing.exe export build/open-moire --formats pdf,png,tiff --dpi 600
.venv/Scripts/scidrawing.exe review build/open-moire --journal nature_double
```

</details>

<a id="journal-benchmarks"></a>

## Seven published figures and their schematic reproductions

Each pair shows the original Fig. 1 at left, scaled proportionally, and an independently drawn schematic at right. The reproductions use local code and Blender, with no AI-generated images or copied source pixels. Curves, textures and dimensions are illustrative. Click to enlarge or see [sources, licenses and rebuild instructions](examples/journal_benchmark_open/README.md).

[01 Nanopore sensing](#fig-01) · [02 Ion transport](#fig-02) · [03 Excitons](#fig-03) · [04 Film fabrication](#fig-04) · [05 Li–S cells](#fig-05) · [06 Electrolysis](#fig-06) · [07 Delivery](#fig-07)

<a id="fig-01"></a>

### 01 · 2D multiplexed nanopore sensing

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_01_2d.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_01_2d.jpg" alt="01 Original vs 2D open reproduction: multiplexed nanopore sensing" width="100%" />
  </a><br/>
  Custom vector panels and editable pathways · <a href="examples/journal_benchmark_open/01_2d/preview.jpg">Preview</a> · <a href="examples/journal_benchmark_open/01_2d/flow.yaml">YAML</a><br/>
  <sub>Original · Ren et al., <em>Nature Communications</em> (2023), Fig. 1 · <a href="https://doi.org/10.1038/s41467-023-43004-9">10.1038/s41467-023-43004-9</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-02"></a>

### 02 · 2.5D hBN nanofluidic synapse

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_02_25d.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_02_25d.jpg" alt="02 Original vs 2.5D open reproduction: hBN nanofluidic synapse" width="100%" />
  </a><br/>
  Isometric cross-section, inset and schematic energy barrier · <a href="examples/journal_benchmark_open/02_25d/preview.jpg">Preview</a> · <a href="examples/journal_benchmark_open/02_25d/flow.yaml">YAML</a><br/>
  <sub>Original · Noh et al., <em>Science Advances</em> (2024), Fig. 1 · <a href="https://doi.org/10.1126/sciadv.adr1531">10.1126/sciadv.adr1531</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-03"></a>

### 03 · 3D excitonic topology in organic semiconductors

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_03_3d.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_03_3d.jpg" alt="03 Original vs 3D open reproduction: excitonic topology" width="100%" />
  </a><br/>
  Cycles geometry and a magnified detail · <a href="examples/journal_benchmark_open/03_3d/preview.jpg">Preview</a> · <a href="examples/journal_benchmark_open/03_3d/flow.yaml">YAML</a><br/>
  <sub>Original · Jankowski et al., <em>Nature Communications</em> (2025), Fig. 1 · <a href="https://doi.org/10.1038/s41467-025-59257-5">10.1038/s41467-025-59257-5</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-04"></a>

### 04 · Four-stage fabrication of a chiral photonic film

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_04_synthesis_flow.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_04_synthesis_flow.jpg" alt="04 Original and schematic reproduction of Four-stage fabrication of a chiral photonic film" width="100%" />
  </a><br/>
  UV curing, extraction and dye loading · <a href="examples/journal_benchmark_open/04_synthesis_fabrication_flow/preview.jpg">Preview</a> · <a href="examples/journal_benchmark_open/04_synthesis_fabrication_flow/flow.yaml">YAML</a><br/>
  <sub>Original · Shi et al., <em>Nature Communications</em> (2023), <a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC10542380/#Fig1">Fig. 1</a> · <a href="https://doi.org/10.1038/s41467-023-41884-5">10.1038/s41467-023-41884-5</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-05"></a>

### 05 · Polysulfide conversion at Li–S interlayers

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_05_interface_3d.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_05_interface_3d.jpg" alt="05 Original and schematic reproduction of Polysulfide conversion at Li–S interlayers" width="100%" />
  </a><br/>
  Polysulfide shuttling, retention and conversion · <a href="examples/journal_benchmark_open/05_interface_mechanism_3d/preview.jpg">Preview</a> · <a href="examples/journal_benchmark_open/05_interface_mechanism_3d/flow.yaml">YAML</a><br/>
  <sub>Original · Lee et al., <em>Nature Communications</em> (2022), <a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC9360432/#Fig1">Fig. 1</a> · <a href="https://doi.org/10.1038/s41467-022-31943-8">10.1038/s41467-022-31943-8</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-06"></a>

### 06 · Bilingual 3D tandem electrolyzer

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_06_bilingual_3d.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_06_bilingual_3d.jpg" alt="06 Original vs bilingual 3D tandem electrolyzer reproduction" width="100%" />
  </a><br/>
  Tandem electrolyzers with bilingual labels and insets · <a href="examples/journal_benchmark_open/06_bilingual_process_3d/preview.jpg">Preview</a> · <a href="examples/journal_benchmark_open/06_bilingual_process_3d/flow.yaml">YAML</a><br/>
  <sub>Original · Möller et al., <em>Nature Communications</em> (2023), Fig. 1 · <a href="https://doi.org/10.1038/s41467-023-41278-7">10.1038/s41467-023-41278-7</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-07"></a>

### 07 · Nanovesicles from circulation to cellular uptake

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_07_multiscale_flow.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_07_multiscale_flow.jpg" alt="07 Original and schematic reproduction of Nanovesicles from circulation to cellular uptake" width="100%" />
  </a><br/>
  Vector panels tracing protein corona formation and uptake · <a href="examples/journal_benchmark_open/07_multiscale_flowchart_2d/preview.jpg">Preview</a> · <a href="examples/journal_benchmark_open/07_multiscale_flowchart_2d/flow.yaml">YAML</a><br/>
  <sub>Original · Miao et al., <em>Nature Communications</em> (2024), <a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC10850157/#Fig1">Fig. 1</a> · <a href="https://doi.org/10.1038/s41467-024-45254-7">10.1038/s41467-024-45254-7</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

**Delivery checks** · Examples 04, 05 and 07 passed strict `nature_double` audits and individual reviews of SVG, PPTX, PDF, 300 DPI PNG and 600 DPI TIFF. Each presentation was edited in Windows PowerPoint 16.0, saved as a copy and reopened to verify the label and layer changes.

<a id="agent"></a>

## Draw or review with an agent

Generate or atomically merge your MCP client configuration in one command (`--profile core` exposes 8 high-cohesion core tools to keep context lean; `--profile full` exposes all 28 tools; dry-run by default, pass `--write` to merge safely without touching unrelated servers):

```powershell
.venv/Scripts/scidrawing.exe setup-mcp --client claude-code --workspace "<your-workspace>" --profile core
# Add --write to merge into the client config (supports claude-desktop, cursor, antigravity, codex, opencode, generic)
```

Or add the snippet manually to any stdio MCP client (set `command` to the absolute path of `.venv/Scripts/scidrawing-mcp.exe` if the client runs outside the virtual environment):

```json
{
  "mcpServers": {
    "scidrawing": {
      "command": "scidrawing-mcp",
      "args": ["--workspace", "<your-workspace>", "--profile", "core"]
    }
  }
}
```

**For a new figure**

> Place my text-free rendering behind two circular sample photos. Keep their original sources. Pair Times New Roman with SimSun. Use editable multiline notes, chemistry subscripts and curved arrows. Add a scale bar only if the image is calibrated. Deliver editable SVG and PPTX plus PDF and a 300 DPI PNG.

**For a finished figure**

> Run `review_external_figure` on finished.pptx and figure.png for a 183 mm column. Report image PPI, distortion, font consistency, minimum type size and flattened slides. Flag any checks that still need visual inspection. Leave the original files untouched.

<details>
<summary>More prompts for battery mechanisms and perovskite devices</summary>

**Pure 2D Nature-Style Mechanism Figure (Zero Blender, Zero Bitmaps)**

```text
First read sci-fig://skills/figure-grill-interview and align with me in at most 5 concise questions, then build the figure through the scidrawing MCP server.
I need a Nature double-column pure 2D mechanism comparison for lithium-metal SEI design:
- Left frame ("Without additive"): EC/FEC/DMC solvation cluster + loose fragile SEI (PEO / LiF / Li2CO3) with a dashed "Slow Li+" path.
- Right frame ("With additives"): NO3-/FEC/3SF solvation cluster + compact robust SEI (Li3N / LiF / Li2O) with a "Fast Li+" path.
- Schematic claims only, clean white-ground pastel editorial palette, native editable SVG and PPTX, zero critique_figure errors or warnings.
```

**3D Device + Real CIF Lattice + Native 2D Band Alignment**

```text
Use figure-grill-interview to confirm the scientific brief, then call scidrawing MCP to build an Advanced Materials multi-panel figure:
- Left: stepped 3D cutaway perovskite solar cell (ITO / CsPbI3 / Au) with collision-free callout leaders;
- Center: circular loupe pulling real PbI6 coordination octahedra from data/cspbi3.cif;
- Right: native 2D band alignment diagram; finish with inspect_render, critique_figure, and save paper_style.yaml.
```

</details>

See the [agent contract](docs/agent_contract.md), [skills](skills/) and [MCP tools](#mcp).

<a id="optional-builtins"></a>

## Reusable scientific examples

Click a thumbnail to enlarge it. Open the YAML below an image to change materials, structures or labels.

<p align="center">
  <a href="#editorial-2d">15 native vector figures</a> &nbsp;·&nbsp;
  <a href="#disciplines">15 mixed figures</a> &nbsp;·&nbsp;
  <a href="#flagships">Full Figure IR</a>
</p>

<a id="editorial-2d"></a>

### Native 2D vectors

These 15 examples use built-in 2D primitives and run without Blender. Text, molecules, grains and paths remain individually editable in PowerPoint.

<p align="center">
  <strong>09 · Cell signaling &amp; targeted LNP endocytosis</strong><br/>
  <a href="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg">
    <img src="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg" alt="Cell signaling and targeted LNP endocytosis" width="96%" />
  </a>
</p>

<table>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/01_catalysis_editorial.jpg"><img src="assets/gallery/editorial_2d/01_catalysis_editorial.jpg" alt="01 Catalysis challenges vs this work" width="100%" /></a><br/>01 Catalysis challenges vs this work · <a href="examples/editorial_2d/01_catalysis_challenges_vs_this_work.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/02_battery_sei_editorial.jpg"><img src="assets/gallery/editorial_2d/02_battery_sei_editorial.jpg" alt="02 Battery SEI and solvation" width="100%" /></a><br/>02 Battery SEI and solvation · <a href="examples/editorial_2d/02_battery_sei_solvation_loupe.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg"><img src="assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg" alt="03 AI4Science multimodal pipeline" width="100%" /></a><br/>03 AI4Science multimodal pipeline · <a href="examples/editorial_2d/03_ai4sci_multimodal_pipeline.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/04_photoredox_dual_catalysis.jpg"><img src="assets/gallery/editorial_2d/04_photoredox_dual_catalysis.jpg" alt="04 Photoredox dual catalysis" width="100%" /></a><br/>04 Photoredox dual catalysis · <a href="examples/editorial_2d/04_photoredox_dual_catalysis.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/05_sac_co2rr_tandem_pathway.jpg"><img src="assets/gallery/editorial_2d/05_sac_co2rr_tandem_pathway.jpg" alt="05 Single-atom CO2RR tandem pathway" width="100%" /></a><br/>05 Single-atom CO2RR tandem pathway · <a href="examples/editorial_2d/05_sac_co2rr_tandem_pathway.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/06_aqueous_zn_battery_solvation.jpg"><img src="assets/gallery/editorial_2d/06_aqueous_zn_battery_solvation.jpg" alt="06 Aqueous Zn-ion battery solvation" width="100%" /></a><br/>06 Aqueous Zn-ion battery solvation · <a href="examples/editorial_2d/06_aqueous_zn_battery_solvation.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/07_perovskite_interface_passivation.jpg"><img src="assets/gallery/editorial_2d/07_perovskite_interface_passivation.jpg" alt="07 Perovskite interface passivation" width="100%" /></a><br/>07 Perovskite interface passivation · <a href="examples/editorial_2d/07_perovskite_interface_passivation.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/08_biomimetic_cof_membrane_transport.jpg"><img src="assets/gallery/editorial_2d/08_biomimetic_cof_membrane_transport.jpg" alt="08 Biomimetic COF membrane sieving" width="100%" /></a><br/>08 Biomimetic COF membrane sieving · <a href="examples/editorial_2d/08_biomimetic_cof_membrane_transport.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg"><img src="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg" alt="09 Cell signaling and targeted LNP endocytosis" width="100%" /></a><br/>09 Cell signaling and targeted LNP endocytosis · <a href="examples/editorial_2d/09_cell_signaling_lnp_endocytosis.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/10_crispr_enzyme_mechanism.jpg"><img src="assets/gallery/editorial_2d/10_crispr_enzyme_mechanism.jpg" alt="10 CRISPR mechanism" width="100%" /></a><br/>10 CRISPR mechanism · <a href="examples/editorial_2d/10_crispr_enzyme_mechanism.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/11_supramolecular_dynamic_polymer.jpg"><img src="assets/gallery/editorial_2d/11_supramolecular_dynamic_polymer.jpg" alt="11 Self-healing dynamic polymer" width="100%" /></a><br/>11 Self-healing dynamic polymer · <a href="examples/editorial_2d/11_supramolecular_dynamic_polymer.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/12_exciton_tadf_olpl_dynamics.jpg"><img src="assets/gallery/editorial_2d/12_exciton_tadf_olpl_dynamics.jpg" alt="12 TADF exciton dynamics" width="100%" /></a><br/>12 TADF exciton dynamics · <a href="examples/editorial_2d/12_exciton_tadf_olpl_dynamics.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/13_self_driving_lab_closed_loop.jpg"><img src="assets/gallery/editorial_2d/13_self_driving_lab_closed_loop.jpg" alt="13 Closed-loop self-driving laboratory" width="100%" /></a><br/>13 Closed-loop self-driving laboratory · <a href="examples/editorial_2d/13_self_driving_lab_closed_loop.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/14_environmental_carbon_nitrogen_cycle.jpg"><img src="assets/gallery/editorial_2d/14_environmental_carbon_nitrogen_cycle.jpg" alt="14 Environmental carbon-nitrogen cycle" width="100%" /></a><br/>14 Environmental carbon-nitrogen cycle · <a href="examples/editorial_2d/14_environmental_carbon_nitrogen_cycle.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/15_review_design_strategy_matrix.jpg"><img src="assets/gallery/editorial_2d/15_review_design_strategy_matrix.jpg" alt="15 Review design strategy matrix" width="100%" /></a><br/>15 Review design strategy matrix · <a href="examples/editorial_2d/15_review_design_strategy_matrix.yaml">YAML</a></td>
</tr>
</table>

<p align="center"><a href="assets/gallery/editorial_2d/editorial_2d_gallery_preview.jpg"><img src="assets/gallery/editorial_2d/editorial_2d_gallery_preview.jpg" alt="Overview of 15 examples" width="96%" /></a></p>

<details>
<summary>Rebuild these 15 figures</summary>

```powershell
.venv/Scripts/python.exe examples/editorial_2d/build_editorial_2d.py --out build/editorial_2d
```

</details>

<a id="disciplines"></a>

### 3D structures with 2D panels

These examples combine Cycles renders of devices, materials or biological structures with vector annotations, insets and illustrative curves. Rebuilding the 3D artwork requires Blender.

<table>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/01_solid_state_battery.jpg"><img src="assets/gallery/disciplines/01_solid_state_battery.jpg" alt="01 Solid-state battery interface" width="100%" /></a><br/>01 Solid-state battery interface · <a href="examples/disciplines_v3/01_solid_state_battery/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg"><img src="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg" alt="02 Heterogeneous catalysis" width="100%" /></a><br/>02 Heterogeneous catalysis · <a href="examples/disciplines_v3/02_heterogeneous_catalysis/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg"><img src="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg" alt="03 Perovskite optoelectronics" width="100%" /></a><br/>03 Perovskite optoelectronics · <a href="examples/disciplines_v3/03_perovskite_optoelectronics/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg"><img src="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg" alt="04 Biomedical LNP delivery" width="100%" /></a><br/>04 Biomedical LNP delivery · <a href="examples/disciplines_v3/04_biomedical_lnp_delivery/flow.yaml">YAML</a> · <a href="examples/disciplines_v3/04_biomedical_lnp_delivery/plot_lnp_kinetics.svg">SVG</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/05_environmental_membrane.jpg"><img src="assets/gallery/disciplines/05_environmental_membrane.jpg" alt="05 Environmental membrane separation" width="100%" /></a><br/>05 Environmental membrane separation · <a href="examples/disciplines_v3/05_environmental_membrane/flow.yaml">YAML</a> · <a href="examples/disciplines_v3/05_environmental_membrane/plot_membrane_perf.svg">SVG</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/06_condensed_matter_crystal.jpg"><img src="assets/gallery/disciplines/06_condensed_matter_crystal.jpg" alt="06 Condensed-matter crystal defect" width="100%" /></a><br/>06 Condensed-matter crystal defect · <a href="examples/disciplines_v3/06_condensed_matter_crystal/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/07_polymer_microcapsule.jpg"><img src="assets/gallery/disciplines/07_polymer_microcapsule.jpg" alt="07 Responsive polymer microcapsule" width="100%" /></a><br/>07 Responsive polymer microcapsule · <a href="examples/disciplines_v3/07_polymer_microcapsule/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg"><img src="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg" alt="08 MEMS thin-film gas sensor" width="100%" /></a><br/>08 MEMS thin-film gas sensor · <a href="examples/disciplines_v3/08_mems_thinfilm_sensor/flow.yaml">YAML</a> · <a href="examples/disciplines_v3/08_mems_thinfilm_sensor/plot_sensor_response.svg">SVG</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/09_electrocatalysis_co2rr_gde.jpg"><img src="assets/gallery/disciplines/09_electrocatalysis_co2rr_gde.jpg" alt="09 CO2RR gas-liquid-solid GDE" width="100%" /></a><br/>09 CO2RR gas-liquid-solid GDE · <a href="examples/disciplines_v3/09_electrocatalysis_co2rr_gde/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/10_photocatalysis_heterojunction.jpg"><img src="assets/gallery/disciplines/10_photocatalysis_heterojunction.jpg" alt="10 Photocatalytic core-shell heterojunction" width="100%" /></a><br/>10 Photocatalytic core-shell heterojunction · <a href="examples/disciplines_v3/10_photocatalysis_heterojunction/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/11_nanofluidic_ion_sieving.jpg"><img src="assets/gallery/disciplines/11_nanofluidic_ion_sieving.jpg" alt="11 Nanofluidic 2D ion sieving" width="100%" /></a><br/>11 Nanofluidic 2D ion sieving · <a href="examples/disciplines_v3/11_nanofluidic_ion_sieving/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/12_flexible_wearable_sensor.jpg"><img src="assets/gallery/disciplines/12_flexible_wearable_sensor.jpg" alt="12 Flexible wearable pressure sensor" width="100%" /></a><br/>12 Flexible wearable pressure sensor · <a href="examples/disciplines_v3/12_flexible_wearable_sensor/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/13_targeted_nanomedicine_tme.jpg"><img src="assets/gallery/disciplines/13_targeted_nanomedicine_tme.jpg" alt="13 Targeted TME nanomedicine delivery" width="100%" /></a><br/>13 Targeted TME nanomedicine delivery · <a href="examples/disciplines_v3/13_targeted_nanomedicine_tme/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/14_porous_mof_carbon_capture.jpg"><img src="assets/gallery/disciplines/14_porous_mof_carbon_capture.jpg" alt="14 Porous MOF carbon capture" width="100%" /></a><br/>14 Porous MOF carbon capture · <a href="examples/disciplines_v3/14_porous_mof_carbon_capture/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/15_cvd_thermal_synthesis.jpg"><img src="assets/gallery/disciplines/15_cvd_thermal_synthesis.jpg" alt="15 High-temperature CVD synthesis" width="100%" /></a><br/>15 High-temperature CVD synthesis · <a href="examples/disciplines_v3/15_cvd_thermal_synthesis/flow.yaml">YAML</a></td>
</tr>
</table>

<p align="center"><a href="assets/gallery/disciplines/disciplines_gallery_preview.jpg"><img src="assets/gallery/disciplines/disciplines_gallery_preview.jpg" alt="Overview of 15 examples" width="96%" /></a></p>

<details>
<summary>Rebuild these 15 figures</summary>

```powershell
.venv/Scripts/python.exe examples/disciplines_v3/build_discipline_plots.py
.venv/Scripts/python.exe examples/disciplines_v3/render_all_disciplines.py
```

</details>

<a id="flagships"></a>

### Figure IR for precise object placement

Edit Figure IR JSON directly to place individual objects or extend the geometry. Both figures passed the strict Nature double-column audit.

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

<details>
<summary>Build and audit the perovskite device from Figure IR</summary>

```powershell
.venv/Scripts/scidrawing.exe validate examples/perovskite_solar_cell_v2.figure.json
.venv/Scripts/scidrawing.exe build examples/perovskite_solar_cell_v2.figure.json --out-dir build/perovskite.project --backend auto --quality publication --samples 48
.venv/Scripts/scidrawing.exe export build/perovskite.project --formats pdf,png --dpi 300
.venv/Scripts/scidrawing.exe audit build/perovskite.project --journal nature_double --base-dir examples --strict
```

</details>

<a id="reference"></a>

## Technical reference

<p align="center">
  <img src="https://img.shields.io/badge/version-0.4.2-1D4ED8?style=flat-square" alt="Version 0.4.2" />
  <img src="https://img.shields.io/badge/Open_Workflow-Free_Canvas_%C2%B7_Review-0F766E?style=flat-square" alt="Open workflow · Free canvas · Review" />
  <img src="https://img.shields.io/badge/2D_Native-Zero_Blender_%C2%B7_0_Bitmap-047857?style=flat-square" alt="Pure 2D Zero Blender · 0 Bitmap" />
  <img src="https://img.shields.io/badge/Blender_Cycles-4.3%2B%20(CPU%20verified)-0F766E?style=flat-square" alt="Blender Cycles 4.3+ CPU verified" />
  <img src="https://img.shields.io/badge/models-18%20Models%20%C2%B7%2042%202D%20Primitives-334155?style=flat-square" alt="18 Models · 42 2D Primitives" />
  <img src="https://img.shields.io/badge/layouts-15%20Layouts%20%C2%B7%207%20Journal%20Styles-0369A1?style=flat-square" alt="15 Layouts · 7 Journal Styles" />
  <img src="https://img.shields.io/badge/MCP-28%20Tools%20%C2%B7%2011%20Skills-4338CA?style=flat-square" alt="28 MCP Tools · 11 Skills" />
  <img src="https://img.shields.io/badge/regression-57%20Suites%20%2B%20QA-047857?style=flat-square" alt="57 automated suites plus live QA" />
  <img src="https://img.shields.io/badge/license-MIT%20%2F%20GPL--3.0%20(worker)-475569?style=flat-square" alt="MIT / GPL-3.0 worker" />
</p>

<p align="center">
  <a href="#compatibility">Requirements</a> &nbsp;·&nbsp;
  <a href="#paper-style">Paper style</a> &nbsp;·&nbsp;
  <a href="#performance">CPU timings</a> &nbsp;·&nbsp;
  <a href="#mcp">Editing and MCP</a> &nbsp;·&nbsp;
  <a href="#structure">Source map</a>
</p>

<a id="compatibility"></a>

### Runtime and export requirements

| Task | Requirements |
| --- | --- |
| Arrange layers, draw native 2D shapes or inspect files | Python 3.10+ and the project dependencies. The CLI accepts both `scidrawing` and `sci-fig`. |
| Export PDF, PNG or TIFF, or place imported SVGs in PPTX | Chrome or Edge. Set `SCI_FIG_CHROME_BIN` to specify the browser path. |
| Render 3D geometry | Blender 4.3+ with CPU rendering supported. The built-in renderer can also use `scidrawing install-runtime bpy`. |
| Export and verify PPTX | Creating a presentation requires no Office installation. Automated COM editing, saving and reopening require PowerPoint for Windows. |
| Draw chemical structures | Use 67 offline molecules or explicit `atoms/bonds`. For other SMILES, install RDKit with `pip install -e ".[chemistry]"`. |

Preserve the sources of photos, crystal data and measured curves. Use `data_derived` for data-backed content, `schematic` for illustrations and `hypothetical` for proposed pathways. Authors still need to verify the mechanism, arrow directions, scales and captions.

<details>
<summary><strong>Expand: All 18 Models, 42 2D Primitives, 15 Layouts &amp; Additional Figure IR Examples</strong></summary>

### 18 Models (`AssetSpec`)
- **Lab & Materials Morphology (7)**: `beaker`, `tube_furnace`, `core_shell_particle`, `nanosheet`, `porous_sphere`, `crystal`, `interface`
- **Cross-Discipline Devices & Bio/Membranes (5)**: `layered_device`, `nanocarrier`, `cell_membrane`, `separation_membrane`, `nanorod_array`
- **Native 2D Mechanisms, Molecules & External Plots (6)**: `band_diagram`, `energy_diagram`, `catalytic_cycle`, `molecule`, `schematic_scene`, `plot_svg`

### 42 Native `schematic_scene` 2D Primitives
- **12 Nature Editorial Pastel Primitives**: `fade_band`, `soft_cluster`, `atomic_slab`, `circular_loupe`, `voronoi_mosaic`, `solvation_cluster`, `titled_frame`, `tensor_grid`, `pipeline_module`, `bullet_summary`, `divider_line`, `legend_bar`
- **6 biology, materials and path primitives** · `lipid_bilayer_2d`, `lnp_cutaway_2d`, `dna_helix_2d`, `polymer_network_2d`, `band_block_2d`, `ribbon_arrow`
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

<details>
<summary>Two YAML examples for a single particle and a multi-panel device</summary>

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

</details>

<a id="paper-style"></a>

### Compare views and reuse a paper style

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

<a id="performance"></a>

### CPU Performance Baseline (No Dedicated GPU)

These measurements cover seven built-in models. Custom scenes vary with geometry, sampling and resolution. Measurements were taken serially on a Windows laptop (15.9 GiB RAM, Blender `4.3.2` Cycles **CPU-only**, browser GPU disabled). Performance targets: `< 3 s` warm 512 preview, `< 30 s` 1024 final render, `< 2 GiB` peak RSS. Raw measurements live in [verification/cpu.json](examples/showcase_v3/verification/cpu.json).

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
- **Fast free-canvas iteration (Phase 41)**: Overlay-only edits hit content-addressed base-layer caching, speeding mixed PNG+SVG rebuilds from `924.5 ms` down to **`67.4 ms` (13.72× faster, byte-identical SVG)**. Warm 300 DPI previews via the persistent headless Chrome CDP session drop from `954.8 ms` to **`156.8 ms` (6.09× faster, mean pixel diff `0.024/255`)**, while final PDF/TIFF exports stay on fresh isolated browser processes.
- Reproduce locally with `benchmarks/asset_performance.py`, `benchmarks/flow_performance.py`, and `benchmarks/check_flow_pptx.ps1`.

<a id="mcp"></a>

### Incremental Edits, Object Locks, MCP Server & Regression Suite

Once a main figure is close to final, lock critical objects in out-of-band `.locks.json` before applying atomic patches:

```powershell
.venv/Scripts/scidrawing.exe lock build/perovskite.project device_stack
.venv/Scripts/scidrawing.exe edit build/perovskite.project --patch patch.json --base-dir examples
.venv/Scripts/scidrawing.exe audit build/perovskite.project --journal nature_double --base-dir examples --strict
.venv/Scripts/scidrawing.exe unlock build/perovskite.project device_stack
```

- **MCP stdio server (`scidrawing-mcp` / `scidrawing mcp`)**: Exposes **28 path-sandboxed tools** (or **8 core tools** via `--profile core`), plus `Figure IR v1` Schema and all **11 [Agent Skills](skills/)** as standard MCP Resources (`sci-fig-mcp` stays supported as an alias).
- **Regression suite**: Run `.venv/Scripts/python.exe tests/run_regression.py --skip-qa` from the repository root to execute all 57 automated suites (Phases 1–41 plus typography and compatibility guards). Omitting `--skip-qa` adds one live Chrome + PowerPoint COM QA stage, for 58 stages total.

<details>
<summary><strong>Expand: All 28 MCP Tools &amp; 11 Agent Skills</strong></summary>

- **28 MCP Tools**:
  - High-cohesion core facades (4, included in `--profile core`): `figure_init`, `figure_compose`, `figure_sync`, `figure_deliver`
  - High-level modeling & exploration (11): `asset_build`, `asset_explore`, `asset_pick`, `asset_history`, `asset_revert`, `flow_build`, `flow_explore`, `flow_pick`, `flow_history`, `flow_revert`, `paper_build`
  - Discovery, inspection & critique (4; 3 in `--profile core`): `review_external_figure`, `list_models`, `inspect_render`, `critique_figure`
  - Low-level Figure IR, locks & export (9; `probe` in `--profile core`): `probe`, `validate`, `build`, `edit`, `lock`, `unlock`, `audit`, `analyze-ref`, `export`
- **11 Agent Skills**: `figure-grill-interview`, `sci-fig-workflow`, `figure-critique-compliance`, `publication-compliance`, `reference-analysis`, `scientific-semantics`, `semantic-color-lookdev`, `typography-chem-notation`, `visual-narrative-composition`, `biomedical-delivery-figures`, `optoelectronic-device-figures`

</details>

<a id="structure"></a>

### Source code and research materials

- **Drawing and composition** · [Asset import](sci_fig/backends/open_assets.py) · [Image prep](sci_fig/backends/image_prep.py) · [Mesh studio shoot](sci_fig/backends/mesh_shoot.py) · [Free canvas](sci_fig/compositor/open_canvas.py) · [Chemistry & CJK typography](sci_fig/compositor/chem_text.py) · [Auto layout & solver](sci_fig/compositor/auto_layout.py) · [Export & fast preview](sci_fig/export/) · [File review](sci_fig/validation/external_review.py) · [CDP glyph geometry guard](sci_fig/validation/svg_bbox_guard.py)
- **Interactive bridges & integration** · [PPTX bridge](sci_fig/pptx_bridge.py) · [Local previewer](sci_fig/preview_server.py) · [MCP server](sci_fig/mcp/server.py) · [MCP setup](sci_fig/setup_mcp.py) · [Agent skills](skills/) · [Regression tests](tests/run_regression.py)
- **Examples** · [Original showcases](examples/open_showcase/) · [Published figures](examples/journal_benchmark_open/) · [2D primitives](examples/editorial_2d/) · [Mixed panels](examples/disciplines_v3/) · [3D assets](examples/showcase_v3/)
- **Literature corpus** · The [collection script](docs/research/collect_journal_figure_corpus.py) and [report](docs/journal_visual_corpus_report.md) document the metadata and selection criteria for 2,500 open-access papers in Europe PMC.

## Licensing and attribution

- Core package (`sci_fig`): [MIT License](LICENSE).
- Optional Blender subprocess script (`sci_fig/backends/_blender_worker.py`, importing `bpy` inside an isolated subprocess): GPL-3.0-or-later compatible when distributed with Blender (see [pyproject.toml](pyproject.toml)).
- The original figures on the left of each comparison are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Keep the [author, source, license and description of changes](#journal-benchmarks) when sharing them.
