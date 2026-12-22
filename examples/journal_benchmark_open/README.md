# Open-canvas journal benchmarks

[01 · Nanopore sensing](01_2d/flow.yaml) · [02 · Ion transport](02_25d/flow.yaml) · [03 · Exciton topology](03_3d/flow.yaml)

## Fig. 1 studies 04–07

These visual studies combine independent artwork, native annotations and editable process paths. The comparisons show the original Fig. 1 on the left, resized proportionally, and a schematic reproduction on the right. The drawings change layout, geometry, labels and color. No original pixels enter the generated figures. All physical dimensions, particle counts and molecular details are illustrative.

[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) covers the cited originals. The [manifest](sources40.json) lists the full article titles and PMC source URLs. The author credit, DOI and license appear with each comparison in the [main gallery](../../README_EN.md#journal-benchmarks).

### 04 · Four-stage fabrication of a chiral photonic film

Shi et al. [Recyclable soft photonic crystal film with overall improved circularly polarized luminescence](https://doi.org/10.1038/s41467-023-41884-5). *Nature Communications* (2023), [Fig. 1](https://pmc.ncbi.nlm.nih.gov/articles/PMC10542380/#Fig1) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Four illustrated stages from precursor components through UV curing, washing and reversible guest loading. [Side by side](../../assets/gallery/journal_benchmarks/compare_04_synthesis_flow.jpg) · [Preview](04_synthesis_fabrication_flow/preview.jpg) · [Flow](04_synthesis_fabrication_flow/flow.yaml) · [Generator](04_synthesis_fabrication_flow/generate.py) · [Cycles scene](04_synthesis_fabrication_flow/render.py)

Visual layout benchmark inspired by DOI 10.1038/s41467-023-41884-5 (CC BY 4.0); schematic reproduction

### 05 · Polysulfide conversion at Li–S interlayers

Lee et al. [Development of high-energy non-aqueous lithium-sulfur batteries via redox-active interlayer strategy](https://doi.org/10.1038/s41467-022-31943-8). *Nature Communications* (2022), [Fig. 1](https://pmc.ncbi.nlm.nih.gov/articles/PMC9360432/#Fig1) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Three exploded Li–S cells compare interlayer chemistry, soluble species transport and lithium anode protection. [Side by side](../../assets/gallery/journal_benchmarks/compare_05_interface_3d.jpg) · [Preview](05_interface_mechanism_3d/preview.jpg) · [Flow](05_interface_mechanism_3d/flow.yaml) · [Generator](05_interface_mechanism_3d/generate.py) · [Cycles scene](05_interface_mechanism_3d/render.py)

Visual layout benchmark inspired by DOI 10.1038/s41467-022-31943-8 (CC BY 4.0); schematic reproduction

### 06 · Bilingual tandem electrolysis

Möller et al. [A CO2 electrolyzer tandem cell system for CO2-CO co-feed valorization in a Ni-N-C/Cu-catalyzed reaction cascade](https://doi.org/10.1038/s41467-023-41278-7). *Nature Communications* (2023), [Fig. 1](https://pmc.ncbi.nlm.nih.gov/articles/PMC10502113/#Fig1) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

The two electrolyzers and macro views are simulated Cycles renders with native Chinese and English labels. [Side by side](../../assets/gallery/journal_benchmarks/compare_06_bilingual_3d.jpg) · [Preview](06_bilingual_process_3d/preview.jpg) · [Flow](06_bilingual_process_3d/flow.yaml) · [Generator](06_bilingual_process_3d/generate.py) · [Cycles scene](06_bilingual_process_3d/render.py)

Visual layout benchmark inspired by DOI 10.1038/s41467-023-41278-7 (CC BY 4.0); schematic reproduction

### 07 · Nanovesicles from circulation to cellular uptake

Miao et al. [Regulating protein corona on nanovesicles by glycosylated polyhydroxy polymer modification for efficient drug delivery](https://doi.org/10.1038/s41467-024-45254-7). *Nature Communications* (2024), [Fig. 1](https://pmc.ncbi.nlm.nih.gov/articles/PMC10850157/#Fig1) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Vesicle design, circulation, protein adsorption and cell uptake are shown as linked molecular, tissue and cellular diagrams. [Side by side](../../assets/gallery/journal_benchmarks/compare_07_multiscale_flow.jpg) · [Preview](07_multiscale_flowchart_2d/preview.jpg) · [Flow](07_multiscale_flowchart_2d/flow.yaml) · [Generator](07_multiscale_flowchart_2d/generate.py)

Visual layout benchmark inspired by DOI 10.1038/s41467-024-45254-7 (CC BY 4.0); schematic reproduction

## Rebuild from the repository root

The supplied artwork builds offline in the project environment with Chrome or Edge. Only regeneration of the text-free 3D assets needs Blender. The two new scenes use the shared [studio](studio.py) and were rendered with Blender 4.3.2 Cycles. The 05 scene builds directly in Blender. The 07 generator writes four text-free vector modules. Its composed SVG keeps the artwork as vectors. PowerPoint retains editable labels, connectors, legend keys, backgrounds and independently movable picture panels.

```powershell
$b = 'examples/journal_benchmark_open'
$py = '.venv/Scripts/python.exe'
# Optional regeneration of the source artwork
blender --background --factory-startup --python-exit-code 1 --python "$b/04_synthesis_fabrication_flow/render.py"
blender --background --factory-startup --python-exit-code 1 --python "$b/05_interface_mechanism_3d/render.py"
& $py "$b/04_synthesis_fabrication_flow/generate.py"
& $py "$b/05_interface_mechanism_3d/generate.py"
& $py "$b/07_multiscale_flowchart_2d/generate.py"
# Production builds, export, strict audit and review
& $py "$b/accept40.py" 04 05 07
& "$b/office.ps1" -Cases @('04_synthesis_fabrication_flow','05_interface_mechanism_3d','07_multiscale_flowchart_2d')
```

For 06 use its own `render.py` and `generate.py`, then pass `06` to `accept40.py` and `06_bilingual_process_3d` to `office.ps1`. The Office check modifies copies, reopens them and verifies both the edits and the original file hash.

Each ignored `figure.project/` contains the five deliverables, grid preview and JSON review reports. The TIFF is copied byte-for-byte from the CLI export. Recompile to update layer anchors after editing the layout.

To regenerate the 1800 px comparison boards, save the original figure from the manifest under `build/journal_refs/<PMCID>.jpg` before running acceptance. Only the comparison step reads it. A missing original skips that step. The 04, 05 and 07 boards are written to `assets/gallery/journal_benchmarks/`. CLI logs and Office screenshots stay in `build/journal_refs/`.
