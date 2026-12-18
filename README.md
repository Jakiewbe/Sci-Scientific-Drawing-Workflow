# sci-fig

A reproducible workflow for scientific figures that combine 3D cutaways, crystal structures and 2D diagrams. A versioned Figure IR records scientific claims, source files, geometry, layout and edit history. The compiler builds SVG, PowerPoint and publication exports with a defined level of editability for each asset. The design goal is to make the scientific relationship clear with as little visual complexity as it requires.

## Flagship figures

### 1. LiF interlayer in a solid-state battery

![Solid-state battery cutaway, LiF interface detail and illustrative migration barriers](examples/out_solid_state_battery_v2.project/qa_v2_svg_thumb.jpg)

The stepped cutaway shows the layer stack and an enlarged LiF interface. Blender ray casting supplies visibility for the projected ion path. The device dimensions, transport paths and plotted activation barriers are schematic. The energy values illustrate the comparison and carry no experimental or DFT claim. The labels, leaders and native 2D plot can be edited in PowerPoint. The 3D views are independent pictures.

[Figure IR](examples/solid_state_battery_v2.figure.json) · [SVG](examples/out_solid_state_battery_v2.project/figure_editable.svg) · [PowerPoint](examples/out_solid_state_battery_v2.project/figure_editable.pptx) · [PowerPoint preview](examples/out_solid_state_battery_v2.project/qa_v2_ppt_thumb.jpg)

### 2. γ-CsPbI₃ solar cell and coordination structure

![Five-layer solar-cell cutaway, four complete CsPbI3 coordination octahedra and schematic band alignment](examples/out_perovskite_solar_cell_v2.project/qa_v2_svg_thumb.jpg)

Panel **a** shows the ITO / SnO₂ / γ-CsPbI₃ / Spiro-OMeTAD / Au stack with illustrative thicknesses and 76 illustrative interface grains. Panel **b** derives four complete corner-sharing PbI₆ octahedra from the orthorhombic γ-CsPbI₃ structure in COD 4127359. The CIF and its SHA-256 bind the crystal evidence. Colors and rendered atom sizes are visual encodings. Panel **c** is a qualitative matplotlib band diagram without numerical energies. Its SVG checksum identifies the display asset.

PowerPoint preserves the native layer labels, leaders and captions. The external chart is one movable transparent picture at publication resolution. In SVG, the chart is inlined as vectors with native Arial text. The 3D views remain raster pictures in both formats.

[Figure IR](examples/perovskite_solar_cell_v2.figure.json) · [COD CIF](examples/data/cspbi3_gamma_cod4127359.cif) · [Band SVG](examples/plots/perovskite_band_alignment.svg) · [matplotlib source](examples/plots/render_perovskite_band_alignment.py) · [SVG](examples/out_perovskite_solar_cell_v2.project/figure_editable.svg) · [PowerPoint](examples/out_perovskite_solar_cell_v2.project/figure_editable.pptx) · [PowerPoint preview](examples/out_perovskite_solar_cell_v2.project/qa_v2_ppt_thumb.jpg)

## Architecture and quick start

1. **Author** the scientific entities, evidence tiers and layout in Figure IR v1.1.0. Use the design skills to guide the visual narrative, typography and journal checks.
2. **Compile** each scene group. Cycles can render Blender-native layer stacks and surface scatter together with imported GLB meshes. Vector-only groups use the 2D compositor.
3. **Compose and audit** the outputs. Projected annotations share scene anchors, external SVG assets pass the sanitizer and evidence checks, and the publication audit measures the effective resolution and text size in the deliverables.
4. **Revise** the IR for geometry or camera changes and rebuild. Use a separate delivery copy for manual edits in an SVG editor or PowerPoint.

[Architecture](docs/architecture_v2.md) · [Figure IR schema](sci_fig/ir/schema_v1.json) · [Design skills](skills/) · [Review and verification](REVIEW.md)

The following uses the verified Windows environment with CPython 3.12. Run from the repository root. Both flagships require Blender Cycles. Install Chrome or Edge for publication exports and the external SVG picture in PowerPoint. The native PowerPoint roundtrip requires PowerPoint desktop on Windows.

```powershell
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
.venv/Scripts/python.exe -m pip install -e . --no-deps
.venv/Scripts/python.exe -m sci_fig.cli probe

.venv/Scripts/python.exe -m sci_fig.cli validate examples/perovskite_solar_cell_v2.figure.json
.venv/Scripts/python.exe -m sci_fig.cli build examples/perovskite_solar_cell_v2.figure.json --out-dir build/perovskite.project --backend auto --quality publication --samples 48
.venv/Scripts/python.exe -m sci_fig.cli export build/perovskite.project --formats pdf,png --dpi 300
.venv/Scripts/python.exe -m sci_fig.cli audit build/perovskite.project --journal nature_double --base-dir examples --strict
```

For the battery, use `examples/solid_state_battery_v2.figure.json` and a separate output directory. Keep `--base-dir examples` when auditing either example. Choose a fresh output directory for a full rerender. Use `--quality draft` for layout iterations and rebuild in publication quality for the strict audit.

## Other examples

| Domain | Editable figure inputs |
| --- | --- |
| Batteries and interfaces | [LiF contact](examples/lif_contact.figure.json), [Foil and LiF interface](examples/foil_interface.figure.json), [Fe₃O₄/LiF multiscale](examples/fe3o4_lif_multiscale.figure.json), [Solid-state battery, Science layout](examples/solid_state_battery_science_v1.figure.json) |
| Materials morphology | [Magnetite core and carbon shell](examples/magnetite_carbon.figure.json), [Irregular aggregate cutaway](examples/aggregate_carbon.figure.json) |
| Optoelectronics | [Perovskite quantum-dot processing](examples/perovskite_qd_solar_cell.figure.json), [Perovskite materials and energy levels](examples/perovskite_materials_v3.figure.json) |
| Electrocatalysis | [Nanosheet morphology](examples/electrocatalysis_nanosheet.figure.json), [Ni–N₄ catalytic cycle and energy profile](examples/catalysis_nature_v3.figure.json), [3D electrocatalysis figure](examples/catalysis_nature_3d_v3.figure.json) |
| Biomedical delivery | [mRNA–LNP delivery](examples/mrna_lnp_delivery.figure.json), [Targeted LNP mechanism](examples/targeted_lnp_mechanism.figure.json) |

Some examples use declared geometry extensions. Review the source under [examples/extensions](examples/extensions/) before enabling `--allow-extensions`.
