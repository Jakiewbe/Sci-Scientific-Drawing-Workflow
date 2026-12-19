# sci-fig

Build reusable, transparent models and editable diagrams for materials synthesis, reaction mechanisms and scientific illustration. Start with a short YAML or JSON file. The renderer keeps the compiled Figure IR, geometry and image cache for later edits.

## 第一张透明素材和流程图

[中文快速入门](docs/quick_modeling_guide.md) · [七个源模型和流程图](examples/showcase_v3/) · [五种风格](examples/showcase_v3/styles_preview.jpg) · [实测报告](examples/showcase_v3/README.md) · [八学科期刊示意图](examples/disciplines_v3/)

![Seven materials models and a four-step workflow](examples/showcase_v3/gallery_preview.jpg)

安装方法见下方 Quick start。在仓库根目录运行以下命令即可预览、修改壳厚并导出四步流程。

```powershell
.venv/Scripts/sci-fig.exe asset build examples/showcase_v3/03_shell.yaml --out build/particle
.venv/Scripts/sci-fig.exe asset build examples/showcase_v3/03_shell.yaml --out build/particle --set shell.thickness=0.16 --quality final
.venv/Scripts/sci-fig.exe flow build examples/showcase_v3/flow.yaml --out build/process
```

单素材可直接取用 `asset.png`。流程图的 `assets_standalone/` 包含每一步的透明图。PowerPoint 中各个三维场景可独立移动，文字、流程箭头和投影路径可单独编辑。

## 八学科期刊级多面板示意图

![Eight cross-discipline journal-style scientific figures](examples/disciplines_v3/disciplines_gallery_preview.jpg)

同一套短 YAML 语法支持 **16 种参数化 3D/2D 模型**、**8 种期刊多面板版式**、**5 种期刊排版风格**、3D→2D 自动避让标注（`callouts`）、圆形放大镜（`chrome: loupe`）以及外部矢量数据图混排（`plot_svg`）。重型渲染产物（`assets/`、`assets_standalone/`、`figure.pdf`、`figure_editable.pptx`/`svg`、高分辨率 PNG）已加入 `.gitignore`，可按需在本机一键复现：

```powershell
.venv/Scripts/python.exe examples/disciplines_v3/build_discipline_plots.py
.venv/Scripts/python.exe examples/disciplines_v3/render_all_disciplines.py
```

| # | 学科场景 | 期刊风格 / 版式 | 源配置 |
| --- | --- | --- | --- |
| 01 | 固态电池界面 | `nature` · `hero_detail_plot` | [flow.yaml](examples/disciplines_v3/01_solid_state_battery/flow.yaml) |
| 02 | 多相催化机理 | `nature` · `triptych_wide` | [flow.yaml](examples/disciplines_v3/02_heterogeneous_catalysis/flow.yaml) |
| 03 | 钙钛矿光电器件（圆形放大镜） | `advanced_materials` · `hero_loupe_band` | [flow.yaml](examples/disciplines_v3/03_perovskite_optoelectronics/flow.yaml) |
| 04 | 生物医用 LNP 递送 | `editorial_card` · `top_flow_bottom_plot` | [flow.yaml](examples/disciplines_v3/04_biomedical_lnp_delivery/flow.yaml) · [动力学图](examples/disciplines_v3/04_biomedical_lnp_delivery/plot_lnp_kinetics.svg) |
| 05 | 环境膜分离 | `science` · `science_banner_split` | [flow.yaml](examples/disciplines_v3/05_environmental_membrane/flow.yaml) · [截留率图](examples/disciplines_v3/05_environmental_membrane/plot_membrane_perf.svg) |
| 06 | 凝聚态晶体缺陷 | `minimal` · `asymmetric_right_hero` | [flow.yaml](examples/disciplines_v3/06_condensed_matter_crystal/flow.yaml) |
| 07 | 高分子微胶囊响应释放 | `editorial_card` · `serpentine_2x2` | [flow.yaml](examples/disciplines_v3/07_polymer_microcapsule/flow.yaml) |
| 08 | MEMS 薄膜气体传感器 | `nature` · `dual_3d_wide_plot` | [flow.yaml](examples/disciplines_v3/08_mems_thinfilm_sensor/flow.yaml) · [响应曲线](examples/disciplines_v3/08_mems_thinfilm_sensor/plot_sensor_response.svg) |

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

### Advanced Figure IR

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
