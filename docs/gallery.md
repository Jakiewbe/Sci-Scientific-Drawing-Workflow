# SciDrawing 完整图库与论文对照归档

<p align="center">
  <a href="../README.md">← 返回中文主页</a> &nbsp;|&nbsp;
  <strong>简体中文图库</strong> &nbsp;|&nbsp;
  <a href="gallery_en.md">English Gallery</a>
</p>

<p align="center">
  <a href="#journal-benchmarks">7 组论文 Fig. 1 对照</a> &nbsp;·&nbsp;
  <a href="#editorial-2d">15 张原生二维矢量图</a> &nbsp;·&nbsp;
  <a href="#disciplines">15 张三维混排示例</a> &nbsp;·&nbsp;
  <a href="#flagships">2 张 Figure IR 旗舰图</a>
</p>

本页归档 SciDrawing 的全部 7 组开放论文对照基准、30 套可复用科研绘图示例与 2 张完整 Figure IR 旗舰图。每张缩略图均可点开查看大图，下方链接直达对应的 YAML、脚本或 Figure IR 源码。

<a id="journal-benchmarks"></a>

## 7 组论文 Fig. 1 与示意重绘

左侧是按比例缩放的原刊 Fig. 1，右侧是用本地代码和 Blender 在 `layout: free_canvas` 下独立绘制的示意图（0 内置学科模型、0 旧版固定版式、0 AI 扩散生图、0 原刊像素拷贝）。示意曲线、纹理和尺寸不能作为实验测量值。完整来源与复现步骤见 [journal_benchmark_open/README.md](../examples/journal_benchmark_open/README.md)。

[01 纳米孔检测](#fig-01) · [02 跨膜传输](#fig-02) · [03 拓扑激子](#fig-03) · [04 薄膜制备](#fig-04) · [05 锂硫电池](#fig-05) · [06 串联电解](#fig-06) · [07 纳米递送](#fig-07)

<a id="fig-01"></a>

### 01 · 2D 纳米孔多路检测

<p align="center">
  <a href="../assets/gallery/journal_benchmarks/compare_01_2d.jpg">
    <img src="../assets/gallery/journal_benchmarks/compare_01_2d.jpg" alt="01 原刊与 2D 开放复刻并排对比：纳米孔多路检测" width="100%" />
  </a><br/>
  定制矢量插图与原生路径标注 · <a href="../examples/journal_benchmark_open/01_2d/preview.jpg">独立成图</a> · <a href="../examples/journal_benchmark_open/01_2d/flow.yaml">YAML</a><br/>
  <sub>左图 · Ren et al., <em>Nature Communications</em> (2023), Fig. 1 · <a href="https://doi.org/10.1038/s41467-023-43004-9">10.1038/s41467-023-43004-9</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-02"></a>

### 02 · 2.5D hBN 跨膜突触

<p align="center">
  <a href="../assets/gallery/journal_benchmarks/compare_02_25d.jpg">
    <img src="../assets/gallery/journal_benchmarks/compare_02_25d.jpg" alt="02 原刊与 2.5D 开放复刻并排对比：hBN 跨膜离子传输" width="100%" />
  </a><br/>
  等轴测剖面、圆形放大窗与示意能垒 · <a href="../examples/journal_benchmark_open/02_25d/preview.jpg">独立成图</a> · <a href="../examples/journal_benchmark_open/02_25d/flow.yaml">YAML</a><br/>
  <sub>左图 · Noh et al., <em>Science Advances</em> (2024), Fig. 1 · <a href="https://doi.org/10.1126/sciadv.adr1531">10.1126/sciadv.adr1531</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-03"></a>

### 03 · 3D 有机半导体拓扑激子

<p align="center">
  <a href="../assets/gallery/journal_benchmarks/compare_03_3d.jpg">
    <img src="../assets/gallery/journal_benchmarks/compare_03_3d.jpg" alt="03 原刊与 3D 开放复刻并排对比：有机半导体拓扑激子" width="100%" />
  </a><br/>
  Cycles 三维结构与局部放大窗 · <a href="../examples/journal_benchmark_open/03_3d/preview.jpg">独立成图</a> · <a href="../examples/journal_benchmark_open/03_3d/flow.yaml">YAML</a><br/>
  <sub>左图 · Jankowski et al., <em>Nature Communications</em> (2025), Fig. 1 · <a href="https://doi.org/10.1038/s41467-025-59257-5">10.1038/s41467-025-59257-5</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-04"></a>

### 04 · 手性光子晶体薄膜的四步制备

<p align="center">
  <a href="../assets/gallery/journal_benchmarks/compare_04_synthesis_flow.jpg">
    <img src="../assets/gallery/journal_benchmarks/compare_04_synthesis_flow.jpg" alt="04 手性光子晶体薄膜的四步制备，原刊与示意重绘对照" width="100%" />
  </a><br/>
  从紫外固化、洗脱到染料装载 · <a href="../examples/journal_benchmark_open/04_synthesis_fabrication_flow/preview.jpg">独立成图</a> · <a href="../examples/journal_benchmark_open/04_synthesis_fabrication_flow/flow.yaml">YAML</a> · <a href="../examples/journal_benchmark_open/04_synthesis_fabrication_flow/render.py">绘图源码</a><br/>
  <sub>左图 · Shi et al., <em>Nature Communications</em> (2023), <a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC10542380/#Fig1">Fig. 1</a> · <a href="https://doi.org/10.1038/s41467-023-41884-5">10.1038/s41467-023-41884-5</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-05"></a>

### 05 · 锂硫电池中间层与多硫化物转化

<p align="center">
  <a href="../assets/gallery/journal_benchmarks/compare_05_interface_3d.jpg">
    <img src="../assets/gallery/journal_benchmarks/compare_05_interface_3d.jpg" alt="05 锂硫电池中间层与多硫化物转化，原刊与示意重绘对照" width="100%" />
  </a><br/>
  对比多硫化物的穿梭、吸附与转化 · <a href="../examples/journal_benchmark_open/05_interface_mechanism_3d/preview.jpg">独立成图</a> · <a href="../examples/journal_benchmark_open/05_interface_mechanism_3d/flow.yaml">YAML</a> · <a href="../examples/journal_benchmark_open/05_interface_mechanism_3d/render.py">绘图源码</a><br/>
  <sub>左图 · Lee et al., <em>Nature Communications</em> (2022), <a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC9360432/#Fig1">Fig. 1</a> · <a href="https://doi.org/10.1038/s41467-022-31943-8">10.1038/s41467-022-31943-8</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-06"></a>

### 06 · 双语写实 3D 串联电解装置

<p align="center">
  <a href="../assets/gallery/journal_benchmarks/compare_06_bilingual_3d.jpg">
    <img src="../assets/gallery/journal_benchmarks/compare_06_bilingual_3d.jpg" alt="06 原刊与双语写实 3D 串联电解装置并排对比" width="100%" />
  </a><br/>
  串联电解装置、圆窗与双语标注 · <a href="../examples/journal_benchmark_open/06_bilingual_process_3d/preview.jpg">独立成图</a> · <a href="../examples/journal_benchmark_open/06_bilingual_process_3d/flow.yaml">YAML</a><br/>
  <sub>左图 · Möller et al., <em>Nature Communications</em> (2023), Fig. 1 · <a href="https://doi.org/10.1038/s41467-023-41278-7">10.1038/s41467-023-41278-7</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-07"></a>

### 07 · 纳米囊泡从血液循环到细胞摄取

<p align="center">
  <a href="../assets/gallery/journal_benchmarks/compare_07_multiscale_flow.jpg">
    <img src="../assets/gallery/journal_benchmarks/compare_07_multiscale_flow.jpg" alt="07 纳米囊泡从血液循环到细胞摄取，原刊与示意重绘对照" width="100%" />
  </a><br/>
  从蛋白冠形成到细胞摄取的矢量示意图 · <a href="../examples/journal_benchmark_open/07_multiscale_flowchart_2d/preview.jpg">独立成图</a> · <a href="../examples/journal_benchmark_open/07_multiscale_flowchart_2d/flow.yaml">YAML</a> · <a href="../examples/journal_benchmark_open/07_multiscale_flowchart_2d/generate.py">绘图源码</a><br/>
  <sub>左图 · Miao et al., <em>Nature Communications</em> (2024), <a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC10850157/#Fig1">Fig. 1</a> · <a href="https://doi.org/10.1038/s41467-024-45254-7">10.1038/s41467-024-45254-7</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

**交付验证**：04、05、07 通过 `nature_double --strict` 审计，SVG、PPTX、PDF、300 DPI PNG 与 600 DPI TIFF 五格式逐件通过复核，并在 Windows PowerPoint 16.0 上完成改字、移动图层、保存副本与重开核验。

<a id="editorial-2d"></a>

## 15 张原生二维矢量图（零位图，免 Blender）

这 15 张示例由内置二维图元构成，无需 Blender。文字、分子、晶粒与路径在 SVG 和 PowerPoint 中均可逐项编辑。

<table>
<tr>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/01_catalysis_editorial.jpg"><img src="../assets/gallery/editorial_2d/01_catalysis_editorial.jpg" alt="01 电催化挑战对比" width="100%" /></a><br/>01 电催化挑战对比 · <a href="../examples/editorial_2d/01_catalysis_challenges_vs_this_work.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/02_battery_sei_editorial.jpg"><img src="../assets/gallery/editorial_2d/02_battery_sei_editorial.jpg" alt="02 电池 SEI 与溶剂化" width="100%" /></a><br/>02 电池 SEI 与溶剂化 · <a href="../examples/editorial_2d/02_battery_sei_solvation_loupe.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg"><img src="../assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg" alt="03 AI4Science 多模态流程" width="100%" /></a><br/>03 AI4Science 多模态流程 · <a href="../examples/editorial_2d/03_ai4sci_multimodal_pipeline.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/04_photoredox_dual_catalysis.jpg"><img src="../assets/gallery/editorial_2d/04_photoredox_dual_catalysis.jpg" alt="04 光氧化还原双循环" width="100%" /></a><br/>04 光氧化还原双循环 · <a href="../examples/editorial_2d/04_photoredox_dual_catalysis.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/05_sac_co2rr_tandem_pathway.jpg"><img src="../assets/gallery/editorial_2d/05_sac_co2rr_tandem_pathway.jpg" alt="05 单原子 CO2RR 串联" width="100%" /></a><br/>05 单原子 CO2RR 串联 · <a href="../examples/editorial_2d/05_sac_co2rr_tandem_pathway.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/06_aqueous_zn_battery_solvation.jpg"><img src="../assets/gallery/editorial_2d/06_aqueous_zn_battery_solvation.jpg" alt="06 水系锌电池溶剂化" width="100%" /></a><br/>06 水系锌电池溶剂化 · <a href="../examples/editorial_2d/06_aqueous_zn_battery_solvation.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/07_perovskite_interface_passivation.jpg"><img src="../assets/gallery/editorial_2d/07_perovskite_interface_passivation.jpg" alt="07 钙钛矿界面钝化" width="100%" /></a><br/>07 钙钛矿界面钝化 · <a href="../examples/editorial_2d/07_perovskite_interface_passivation.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/08_biomimetic_cof_membrane_transport.jpg"><img src="../assets/gallery/editorial_2d/08_biomimetic_cof_membrane_transport.jpg" alt="08 COF 膜离子筛分" width="100%" /></a><br/>08 COF 膜离子筛分 · <a href="../examples/editorial_2d/08_biomimetic_cof_membrane_transport.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg"><img src="../assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg" alt="09 细胞信号与靶向 LNP 内吞" width="100%" /></a><br/>09 细胞信号与靶向 LNP 内吞 · <a href="../examples/editorial_2d/09_cell_signaling_lnp_endocytosis.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/10_crispr_enzyme_mechanism.jpg"><img src="../assets/gallery/editorial_2d/10_crispr_enzyme_mechanism.jpg" alt="10 CRISPR 机理" width="100%" /></a><br/>10 CRISPR 机理 · <a href="../examples/editorial_2d/10_crispr_enzyme_mechanism.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/11_supramolecular_dynamic_polymer.jpg"><img src="../assets/gallery/editorial_2d/11_supramolecular_dynamic_polymer.jpg" alt="11 自修复高分子" width="100%" /></a><br/>11 自修复高分子 · <a href="../examples/editorial_2d/11_supramolecular_dynamic_polymer.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/12_exciton_tadf_olpl_dynamics.jpg"><img src="../assets/gallery/editorial_2d/12_exciton_tadf_olpl_dynamics.jpg" alt="12 TADF 激子动力学" width="100%" /></a><br/>12 TADF 激子动力学 · <a href="../examples/editorial_2d/12_exciton_tadf_olpl_dynamics.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/13_self_driving_lab_closed_loop.jpg"><img src="../assets/gallery/editorial_2d/13_self_driving_lab_closed_loop.jpg" alt="13 闭环自动化实验" width="100%" /></a><br/>13 闭环自动化实验 · <a href="../examples/editorial_2d/13_self_driving_lab_closed_loop.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/14_environmental_carbon_nitrogen_cycle.jpg"><img src="../assets/gallery/editorial_2d/14_environmental_carbon_nitrogen_cycle.jpg" alt="14 环境碳氮循环" width="100%" /></a><br/>14 环境碳氮循环 · <a href="../examples/editorial_2d/14_environmental_carbon_nitrogen_cycle.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/editorial_2d/15_review_design_strategy_matrix.jpg"><img src="../assets/gallery/editorial_2d/15_review_design_strategy_matrix.jpg" alt="15 综述设计矩阵" width="100%" /></a><br/>15 综述设计矩阵 · <a href="../examples/editorial_2d/15_review_design_strategy_matrix.yaml">YAML</a></td>
</tr>
</table>

<p align="center"><a href="../assets/gallery/editorial_2d/editorial_2d_gallery_preview.jpg"><img src="../assets/gallery/editorial_2d/editorial_2d_gallery_preview.jpg" alt="15 张原生二维示例总览" width="96%" /></a></p>

```powershell
python examples/editorial_2d/build_editorial_2d.py --out build/editorial_2d
```

<a id="disciplines"></a>

## 15 张三维结构与二维面板混排示例

以下示例将 Cycles 渲染的器件、材料或生物结构与原生矢量标注、局部放大窗及示意曲线组合在一起。重建三维底图需要安装 Blender 4.3+。

<table>
<tr>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/01_solid_state_battery.jpg"><img src="../assets/gallery/disciplines/01_solid_state_battery.jpg" alt="01 固态电池界面" width="100%" /></a><br/>01 固态电池界面 · <a href="../examples/disciplines_v3/01_solid_state_battery/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/02_heterogeneous_catalysis.jpg"><img src="../assets/gallery/disciplines/02_heterogeneous_catalysis.jpg" alt="02 多相催化机理" width="100%" /></a><br/>02 多相催化机理 · <a href="../examples/disciplines_v3/02_heterogeneous_catalysis/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/03_perovskite_optoelectronics.jpg"><img src="../assets/gallery/disciplines/03_perovskite_optoelectronics.jpg" alt="03 钙钛矿光电器件" width="100%" /></a><br/>03 钙钛矿光电器件 · <a href="../examples/disciplines_v3/03_perovskite_optoelectronics/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg"><img src="../assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg" alt="04 生物医用 LNP 递送" width="100%" /></a><br/>04 生物医用 LNP 递送 · <a href="../examples/disciplines_v3/04_biomedical_lnp_delivery/flow.yaml">YAML</a> · <a href="../examples/disciplines_v3/04_biomedical_lnp_delivery/plot_lnp_kinetics.svg">SVG</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/05_environmental_membrane.jpg"><img src="../assets/gallery/disciplines/05_environmental_membrane.jpg" alt="05 环境膜分离" width="100%" /></a><br/>05 环境膜分离 · <a href="../examples/disciplines_v3/05_environmental_membrane/flow.yaml">YAML</a> · <a href="../examples/disciplines_v3/05_environmental_membrane/plot_membrane_perf.svg">SVG</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/06_condensed_matter_crystal.jpg"><img src="../assets/gallery/disciplines/06_condensed_matter_crystal.jpg" alt="06 凝聚态晶体缺陷" width="100%" /></a><br/>06 凝聚态晶体缺陷 · <a href="../examples/disciplines_v3/06_condensed_matter_crystal/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/07_polymer_microcapsule.jpg"><img src="../assets/gallery/disciplines/07_polymer_microcapsule.jpg" alt="07 高分子微胶囊响应释放" width="100%" /></a><br/>07 高分子微胶囊响应释放 · <a href="../examples/disciplines_v3/07_polymer_microcapsule/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg"><img src="../assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg" alt="08 MEMS 薄膜气体传感器" width="100%" /></a><br/>08 MEMS 薄膜气体传感器 · <a href="../examples/disciplines_v3/08_mems_thinfilm_sensor/flow.yaml">YAML</a> · <a href="../examples/disciplines_v3/08_mems_thinfilm_sensor/plot_sensor_response.svg">SVG</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/09_electrocatalysis_co2rr_gde.jpg"><img src="../assets/gallery/disciplines/09_electrocatalysis_co2rr_gde.jpg" alt="09 CO2RR 三相电极" width="100%" /></a><br/>09 CO2RR 三相电极 · <a href="../examples/disciplines_v3/09_electrocatalysis_co2rr_gde/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/10_photocatalysis_heterojunction.jpg"><img src="../assets/gallery/disciplines/10_photocatalysis_heterojunction.jpg" alt="10 光催化核壳异质结" width="100%" /></a><br/>10 光催化核壳异质结 · <a href="../examples/disciplines_v3/10_photocatalysis_heterojunction/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/11_nanofluidic_ion_sieving.jpg"><img src="../assets/gallery/disciplines/11_nanofluidic_ion_sieving.jpg" alt="11 纳流控 2D 异质膜" width="100%" /></a><br/>11 纳流控 2D 异质膜 · <a href="../examples/disciplines_v3/11_nanofluidic_ion_sieving/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/12_flexible_wearable_sensor.jpg"><img src="../assets/gallery/disciplines/12_flexible_wearable_sensor.jpg" alt="12 柔性可穿戴传感" width="100%" /></a><br/>12 柔性可穿戴传感 · <a href="../examples/disciplines_v3/12_flexible_wearable_sensor/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/13_targeted_nanomedicine_tme.jpg"><img src="../assets/gallery/disciplines/13_targeted_nanomedicine_tme.jpg" alt="13 靶向纳米递送" width="100%" /></a><br/>13 靶向纳米递送 · <a href="../examples/disciplines_v3/13_targeted_nanomedicine_tme/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/14_porous_mof_carbon_capture.jpg"><img src="../assets/gallery/disciplines/14_porous_mof_carbon_capture.jpg" alt="14 多孔 MOF 碳捕集" width="100%" /></a><br/>14 多孔 MOF 碳捕集 · <a href="../examples/disciplines_v3/14_porous_mof_carbon_capture/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="../assets/gallery/disciplines/15_cvd_thermal_synthesis.jpg"><img src="../assets/gallery/disciplines/15_cvd_thermal_synthesis.jpg" alt="15 高温 CVD 合成" width="100%" /></a><br/>15 高温 CVD 合成 · <a href="../examples/disciplines_v3/15_cvd_thermal_synthesis/flow.yaml">YAML</a></td>
</tr>
</table>

<p align="center"><a href="../assets/gallery/disciplines/disciplines_gallery_preview.jpg"><img src="../assets/gallery/disciplines/disciplines_gallery_preview.jpg" alt="15 张三维混排示例总览" width="96%" /></a></p>

```powershell
python examples/disciplines_v3/build_discipline_plots.py
python examples/disciplines_v3/render_all_disciplines.py
```

<a id="flagships"></a>

## 2 张 Figure IR 旗舰图

需要逐个指定对象坐标、绑定真实 CIF 配位多面体或编写自定义几何扩展时，可直接编辑 Figure IR JSON。以下两张图均通过 `nature_double --strict` 审计。

<table>
<tr>
<td width="50%" align="center" valign="top">
<strong>旗舰 1 · 固态电池 LiF 界面层与迁移能垒</strong><br/>
<a href="../examples/out_solid_state_battery_v2.project/qa_v2_svg_thumb.jpg">
  <img src="../examples/out_solid_state_battery_v2.project/qa_v2_svg_thumb.jpg" alt="旗舰1 固态电池 LiF 界面层" width="100%" />
</a><br/>
<sub>阶梯剖切多层结构 + 放大 LiF 界面 + 光线投射离子路径 + 原生 2D 能垒图（能垒值仅作示意对比）</sub><br/>
<a href="../examples/solid_state_battery_v2.figure.json">Figure IR</a> ·
<a href="../examples/out_solid_state_battery_v2.project/figure_editable.svg">SVG</a> ·
<a href="../examples/out_solid_state_battery_v2.project/figure_editable.pptx">PPTX</a> ·
<a href="../examples/out_solid_state_battery_v2.project/qa_v2_ppt_thumb.jpg">PPT 预览</a>
</td>
<td width="50%" align="center" valign="top">
<strong>旗舰 2 · γ-CsPbI₃ 钙钛矿光伏与配位八面体</strong><br/>
<a href="../examples/out_perovskite_solar_cell_v2.project/qa_v2_svg_thumb.jpg">
  <img src="../examples/out_perovskite_solar_cell_v2.project/qa_v2_svg_thumb.jpg" alt="旗舰2 钙钛矿光伏与配位八面体" width="100%" />
</a><br/>
<sub>五层器件 + 76 颗界面晶粒；Panel b 从 COD 4127359 CIF 计算 4 个共角 PbI₆ 八面体并绑 SHA-256；Panel c 嵌入外部定性能带 SVG。</sub><br/>
<a href="../examples/perovskite_solar_cell_v2.figure.json">Figure IR</a> ·
<a href="../examples/data/cspbi3_gamma_cod4127359.cif">COD CIF</a> ·
<a href="../examples/plots/perovskite_band_alignment.svg">Band SVG</a> ·
<a href="../examples/out_perovskite_solar_cell_v2.project/figure_editable.svg">SVG</a> ·
<a href="../examples/out_perovskite_solar_cell_v2.project/figure_editable.pptx">PPTX</a>
</td>
</tr>
</table>

```powershell
scidrawing validate examples/perovskite_solar_cell_v2.figure.json
scidrawing build examples/perovskite_solar_cell_v2.figure.json --out-dir build/perovskite.project --backend auto --quality publication --samples 48
scidrawing export build/perovskite.project --formats pdf,png --dpi 300
scidrawing audit build/perovskite.project --journal nature_double --base-dir examples --strict
```

<p align="center">
  <a href="../README.md">← 返回 SciDrawing 中文主页</a>
</p>
