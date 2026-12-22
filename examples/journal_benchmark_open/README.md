# Open-canvas journal benchmarks

[01 · 2D](01_2d/flow.yaml) · [02 · 2.5D](02_25d/flow.yaml) · [03 · 3D](03_3d/flow.yaml)

## Fig. 1 studies 04–07

All measurements, curves, textures, device views, scale bars and cell coordinates are schematic. The four studies use original artwork and synthetic data. They change the composition, palette and annotations of the cited layouts. No source pixels enter a build. The original figures are available under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The [source manifest](sources40.json) records the full titles, asset URLs and attribution.

### [04_microscopy_multimodal](./04_microscopy_multimodal/preview.jpg)

Lee et al. [Atomic-scale origin of the low grain-boundary resistance in perovskite solid electrolyte Li0.375Sr0.4375Ta0.75Zr0.25O3](https://doi.org/10.1038/s41467-023-37115-6). *Nature Communications* (2023), [Fig. 1](https://pmc.ncbi.nlm.nih.gov/articles/PMC10079928/#Fig1). [Flow](./04_microscopy_multimodal/flow.yaml) · [Generator](./04_microscopy_multimodal/generate.py)

Visual layout benchmark inspired by DOI 10.1038/s41467-023-37115-6 (CC BY 4.0); schematic reproduction

### [05_mesh_cif_data_hybrid](./05_mesh_cif_data_hybrid/preview.jpg)

Pan et al. [Real higher-order Weyl photonic crystal](https://doi.org/10.1038/s41467-023-42457-2). *Nature Communications* (2023), [Fig. 1](https://pmc.ncbi.nlm.nih.gov/articles/PMC10587095/#Fig1). [Flow](./05_mesh_cif_data_hybrid/flow.yaml) · [Generator](./05_mesh_cif_data_hybrid/generate.py)

Visual layout benchmark inspired by DOI 10.1038/s41467-023-42457-2 (CC BY 4.0); schematic reproduction

### [06_bilingual_process_3d](./06_bilingual_process_3d/preview.jpg)

Möller et al. [A CO2 electrolyzer tandem cell system for CO2-CO co-feed valorization in a Ni-N-C/Cu-catalyzed reaction cascade](https://doi.org/10.1038/s41467-023-41278-7). *Nature Communications* (2023), [Fig. 1](https://pmc.ncbi.nlm.nih.gov/articles/PMC10502113/#Fig1). [Flow](./06_bilingual_process_3d/flow.yaml) · [Generator](./06_bilingual_process_3d/generate.py)

Visual layout benchmark inspired by DOI 10.1038/s41467-023-41278-7 (CC BY 4.0); schematic reproduction

### [07_data_infographic_all_formats](./07_data_infographic_all_formats/preview.jpg)

Lu et al. [A single-cell atlas of the multicellular ecosystem of primary and metastatic hepatocellular carcinoma](https://doi.org/10.1038/s41467-022-32283-3). *Nature Communications* (2022), [Fig. 1](https://pmc.ncbi.nlm.nih.gov/articles/PMC9357016/#Fig1). [Flow](./07_data_infographic_all_formats/flow.yaml) · [Generator](./07_data_infographic_all_formats/generate.py)

Visual layout benchmark inspired by DOI 10.1038/s41467-022-32283-3 (CC BY 4.0); schematic reproduction

## Rebuild from the repository root

Use the project environment with Chrome or Edge and Blender Cycles. Recreating the Matplotlib artwork in 05 and 07 also requires Matplotlib (tested with 3.11.2). The supplied artwork and GLB can be built directly. To regenerate them, run the appropriate generator before acceptance. For 06 the optional Blender step recreates the rig and both macro renders.

```powershell
$b = 'examples/journal_benchmark_open'
$py = '.venv/Scripts/python.exe'
& $py "$b/04_microscopy_multimodal/generate.py"
& $py "$b/05_mesh_cif_data_hybrid/generate.py"
blender --background --factory-startup --python "$b/06_bilingual_process_3d/render.py"
& $py "$b/06_bilingual_process_3d/generate.py"
& $py "$b/07_data_infographic_all_formats/generate.py"
& $py "$b/accept40.py" 04 05 06 07
& "$b/office.ps1" -Cases @('04_microscopy_multimodal','05_mesh_cif_data_hybrid','06_bilingual_process_3d','07_data_infographic_all_formats')
```

Each ignored `figure.project/` contains the five deliverables, a separate debug grid and JSON reports. The TIFF is copied byte-for-byte from the CLI's `exports/figure_600dpi.tif`. The editable SVG contains inline plot vectors. PowerPoint keeps native labels, keys, gradients and connectors, with rendered pictures and external plots movable as complete panels. Recompile to resolve layer anchors after layout changes.

Only the optional comparison step reads a paper image. Save each manifest URL locally as `build/journal_refs/<PMCID>.jpg` to create the A/B boards alongside the COM copies and CLI logs. Missing originals skip comparison only. The independent Office check edits copies and verifies the original SHA-256.
