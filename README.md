<p align="center">
  <img src="assets/hero_banner.jpg" alt="SciDrawing — 参数化 3D/2D 科研示意图与期刊多面板排版工具" width="100%" />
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
  <strong>简体中文</strong> &nbsp;|&nbsp; <a href="README_EN.md">English</a>
</p>

<p align="center">
  <a href="#why"><strong>为什么做这个</strong></a> &nbsp;·&nbsp;
  <a href="#quickstart"><strong>快速上手</strong></a> &nbsp;·&nbsp;
  <a href="#capabilities"><strong>能干什么</strong></a> &nbsp;·&nbsp;
  <a href="#disciplines"><strong>八学科实拍（8 图）</strong></a> &nbsp;·&nbsp;
  <a href="#showcase"><strong>基础素材与五风格</strong></a> &nbsp;·&nbsp;
  <a href="#flagships"><strong>完整 IR 旗舰图</strong></a> &nbsp;·&nbsp;
  <a href="#performance"><strong>CPU 实测耗时</strong></a> &nbsp;·&nbsp;
  <a href="#compatibility"><strong>依赖与边界</strong></a> &nbsp;·&nbsp;
  <a href="#structure"><strong>目录结构</strong></a> &nbsp;·&nbsp;
  <a href="#mcp"><strong>局部修改与 MCP</strong></a>
</p>

<p align="center">
  写十几行 YAML，把实验装置、核壳剖切和 CIF 晶格交给本机 Blender Cycles 渲成透明图。自动排成可编辑的 <code>SVG</code>、<code>PPTX</code> 和 300 DPI 出版图。<br/>
  普通 16 GB 无独显笔记本就能跑。改文字不用重渲三维图，改单步参数只重渲那一步。
</p>

---

<a id="why"></a>

## 为什么做这个工具

画论文里的机理图和合成示意图，平时最容易卡在三个地方。进 Blender/C4D 从零建模太耗时间。拿文生图直接画又改不动局部，想把壳调厚或改两个字就得整张重抽，字还容易糊。拖进 PPT 拼版时更头疼，全是一整张死图，挪不动也没法改字体。

`SciDrawing` 走的是另一条路。拿十几行短 YAML 把几何参数和版式定下来，底层统一编成 `Figure IR v1.1.0`，交给本机 Blender Cycles 和矢量排版器出图。动手前定死了四条底线：

| 常见卡点 | `SciDrawing` 怎么处理 | 守住的边界 |
| :--- | :--- | :--- |
| **建模门槛高** | 15–30 行 YAML 选现成参数化模型，覆盖 16 种模型、8 种期刊版式和 5 种风格。 | 参数越界直接报错。外部 CIF、SVG 和子配置锁在允许目录内，不越界读文件。 |
| **改一处就得全重画** | 常驻 Cycles worker 复用进程，几何和像素分两层缓存，支持 `--set` 单改字段。 | 改文字和箭头 0 次三维重渲（含导出 3.86 秒）。改单步只重渲受影响那组。 |
| **成图看着像样但改不动** | 同步输出透明图 `assets_standalone/`、可编辑 `SVG / PPTX` 和 300 DPI `PNG / PDF`。 | PPTX 里 3D 视口可单拖，文字、引线和 2D 机理图全是原生对象。缺 Chrome 直接报错，不拿低清图顶替。 |
| **示意图和真实结构混着标** | 晶体直接读 CIF 算坐标并记 SHA-256，参数化结构老实标成 `schematic`。 | 候选空位标记不会偷偷删改原始 CIF（除非显式开 `remove_vacancy_atom`），也不把示意能垒当实验值。 |

---

<a id="hero"></a>

<p align="center">
  <img src="examples/disciplines_v3/disciplines_gallery_preview.jpg" alt="SciDrawing 八学科实机成图" width="96%" />
</p>
<p align="center">
  <sub><strong>八学科期刊多面板实机总览</strong>：8 套版式 × 5 种风格，Blender 4.3.2 Cycles CPU 实渲。8/8 通过视觉核验与 PowerPoint 改图重开测试（<a href="#disciplines">点此看大图与源码</a>）。</sub>
</p>

<p align="center">
  <img src="assets/workflow_banner.svg" alt="SciDrawing 流程架构图" width="100%" />
</p>

---

<a id="quickstart"></a>

## 快速上手

> 想照着一步步跑通第一张图，直接看 [中文三分钟入门指南（docs/quick_modeling_guide.md）](docs/quick_modeling_guide.md)。

### 装环境

- **Python 与 Blender**：本机已在 Windows + Python `3.12` + Blender `4.3.2`（纯 CPU）跑通全量测试。如果只画 `flat` 或 `scientific_2.5d` 矢量图，不装 Blender 也能出 SVG 和 PPTX。
- **浏览器与 Office**：导 PDF、300 DPI PNG 以及在 PPTX 里插外部矢量图需要本机装有 Chrome 或 Edge。生成 `.pptx` 文件本身**不需要装 PowerPoint**。

```powershell
# 1. 建虚拟环境并装好锁定版本依赖
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
.venv/Scripts/python.exe -m pip install -e . --no-deps

# 2. 检查本机 Blender / bpy / Chrome / PowerPoint 是否就位（没装 Blender 可以用下面这行单独装 bpy）
.venv/Scripts/scidrawing.exe probe
# .venv/Scripts/scidrawing.exe install-runtime --runtime bpy
```

> CLI 同时保留 `sci-fig` 与 `sci-fig-mcp` 兼容别名，Python 内部包名保持 `sci_fig`。

### 平时怎么用

```powershell
# 1. 先渲一颗 1/4 剖切多孔核壳颗粒看效果（512×512 透明 PNG，热态 1.66 秒）
.venv/Scripts/scidrawing.exe asset build examples/showcase_v3/03_shell.yaml --out build/particle

# 2. 觉得壳太薄、角度不顺眼，命令行直接改参数出 1024×1024 正式透明图
.venv/Scripts/scidrawing.exe asset build examples/showcase_v3/03_shell.yaml --out build/particle --set shell.thickness=0.16 --set azimuth=33 --quality final

# 3. 拼成四步材料制备流程图（同时出每步独立透明 PNG、可编辑 SVG/PPTX、300 DPI PNG 和 PDF）
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --quality final

# 4. 只改第 2 步的气氛文字（4 个 3D 场景全部命中缓存，零重渲）
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --set "2.condition=Ar / H₂" --quality final

# 5. 想在本机把 8 个学科的完整大图全部重跑一遍：
.venv/Scripts/python.exe examples/disciplines_v3/build_discipline_plots.py
.venv/Scripts/python.exe examples/disciplines_v3/render_all_disciplines.py
```

### 两份最小 YAML 长什么样

**单素材：一颗 1/4 剖切多孔核壳颗粒（`asset build`）**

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

**多面板：3D 器件 + 圆形晶体放大镜 + 原生能带图（`flow build`）**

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

## 按偏好挑选风格与整篇论文复用品味

同一颗核壳粒子，从哪个角度最容易看清孔道？激活虚拟环境，跑下面第一行，打开 `build/views/contact_sheet.jpg`。四张小样共用一份结构和随机种子，只有视角不同。

```powershell
scidrawing asset explore examples/showcase_v3/03_shell.yaml --vary view --out build/views
scidrawing asset pick build/views C --quality preview --out build/shell
scidrawing asset pick build/views C --quality preview --set shell.thickness=0.18 --out build/shell
scidrawing asset history build/shell
scidrawing asset revert build/shell r001
scidrawing asset pick build/views C --quality final --out build/final --save-style build/paper_style.yaml
```

这里选了 C，又把壳厚改到 0.18。打开 `build/shell/compare_latest.jpg` 看前后差别。觉得原来的好，就用 `revert` 回到第一版。上面最后一行按原版 C 出正式图，同时保存配色和风格。

下一张图加上 `--paper-style build/paper_style.yaml` 就能沿用这套设置。手写的颜色会保留。想看四套配色，先在配置副本里删掉打算交给色板的颜色字段，再用 `--vary palette`。流程图可以用 `flow explore --vary layout` 比版式。

手头已有参考图时，运行 `scidrawing analyze-ref ref.png --paper-style-out build/paper_style.yaml`。先看文件里的色觉辨识提示，再决定要不要调整。更多用法见[建模指南](docs/quick_modeling_guide.md#paper-style)。

---

<a id="capabilities"></a>

## 能干什么

1. **短配置和完整 IR 共用一套引擎**。[`asset_specs.py`](sci_fig/asset_specs.py) 和 [`flow_specs.py`](sci_fig/flow_specs.py) 把短 YAML 转成标准 `Figure IR v1.1.0`。平时写短 YAML 很快，需要手控坐标或加扩展脚本时也能直接切回完整 IR。
2. **16 种常见科研模型，5 种风格随时切**。涵盖烧杯、管式炉、核壳剖切、褶皱纳米片、多孔微球、CIF 晶格和固液界面。也覆盖多层器件、LNP/微胶囊、双层细胞膜、SDF 蜂窝分离膜、纳米棒阵列，以及原生 2D 机理图和外部 `plot_svg`。同一份配置可以切 `flat`、`scientific_2.5d`、`soft_3d`、`realistic_3d` 和 `cover`。
3. **8 种期刊版式配 5 种排版风格**。除单行 `row`、双行 `two_rows` 和四宫格 `quad_grid` 外，还内置了 8 种期刊多面板版式（如 `hero_detail_plot`、`hero_loupe_band`、`science_banner_split`、`serpentine_2x2` 等）。支持 `nature`、`science`（自动大写 `A/B/C`）、`advanced_materials`、`minimal` 和 `editorial_card`。
4. **引线自动避让，放大镜不叠色**。3D 迁移路径用 Blender 光线投射做遮挡判断。`callouts` 投影到画布后会自动错开文字、不冲出边界。`chrome: loupe` 按外弧切线连出圆形放大镜，不会把圆盘叠成难看的半圆色块。
5. **输出目录自带复现包，换机器也能接着改**。构建时会把引用的 CIF 和 `plot_svg` 按 SHA-256 拷进输出目录的 `data/`，并改写好 `asset_spec.json` / `flow_spec.json`。把输出文件夹单独拷走，不靠原目录照样能重新编译。
6. **审稿前自检和 Agent 技能开箱即用**。内置色盲友好（CVD）、对比度、有效分辨率、物理字号和外部 SVG 净化检查。仓里配有 10 个 [Design Skills](skills/) 和 9 个 [`scidrawing-mcp`](sci_fig/mcp/server.py) 工具，能直接接进 AI 编程助手。

---

<a id="disciplines"></a>

## 八学科期刊多面板实拍（8 组实机成图）

下面 8 张图全是用十几到二十几行的 `flow.yaml`，在本机 Blender 4.3.2 Cycles（纯 CPU）直接渲出来的。每组都逐张肉眼验过图。我们也拿本机桌面版 Windows PowerPoint 跑了一轮「打开 → 挪图 → 改字 → 另存重开」测试，8/8 全部通过且原文件一个字节没变。点图片可以看大图。

> 说明：为了不把几百 MB 的渲染缓存塞进 Git，每组目录里的 `assets/`、`assets_standalone/`、PDF、PPTX 和高分辨率 PNG 都写进了 `.gitignore`。仓库只留 `flow.yaml`、源矢量图 `plot_*.svg` 和紧凑预览图。跑上面两行命令就能在本机原样重出。

<table>
<tr>
<td width="50%" align="center">
<strong>01 · 固态电池界面（Nature Energy 风格）</strong><br/>
<a href="assets/gallery/disciplines/01_solid_state_battery.jpg">
<img src="assets/gallery/disciplines/01_solid_state_battery.jpg" alt="01 固态电池界面 hero_detail_plot nature"/>
</a><br/>
<code>hero_detail_plot</code> · <code>nature</code><br/>
左侧多层阶梯剖切，右侧 LiF 固液界面迁移 + 原生迁移能垒台阶<br/>
<a href="examples/disciplines_v3/01_solid_state_battery/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>02 · 多相催化机理（Nature Catalysis 风格）</strong><br/>
<a href="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg">
<img src="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg" alt="02 多相催化机理 triptych_wide nature"/>
</a><br/>
<code>triptych_wide</code> · <code>nature</code><br/>
三联横排：褶皱纳米片负载 → 核壳活性位点 → 原生二维催化循环<br/>
<a href="examples/disciplines_v3/02_heterogeneous_catalysis/flow.yaml">flow.yaml</a>
</td>
</tr>
<tr>
<td width="50%" align="center">
<strong>03 · 钙钛矿光电器件（Advanced Materials 风格）</strong><br/>
<a href="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg">
<img src="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg" alt="03 钙钛矿光电器件 hero_loupe_band advanced_materials"/>
</a><br/>
<code>hero_loupe_band</code> · <code>advanced_materials</code><br/>
五层太阳能电池 + 圆形放大镜拉出 COD 4127359 八面体 + 原生能带对齐<br/>
<a href="examples/disciplines_v3/03_perovskite_optoelectronics/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>04 · 生物医用 LNP 递送（Nature Biomed. Eng. / Cell 风格）</strong><br/>
<a href="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg">
<img src="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg" alt="04 生物医用 LNP 递送 top_flow_bottom_plot editorial_card"/>
</a><br/>
<code>top_flow_bottom_plot</code> · <code>editorial_card</code><br/>
上方靶向 LNP 与细胞膜内吞凹坑，下方整行排入外部矢量动力学曲线<br/>
<a href="examples/disciplines_v3/04_biomedical_lnp_delivery/flow.yaml">flow.yaml</a> · <a href="examples/disciplines_v3/04_biomedical_lnp_delivery/plot_lnp_kinetics.svg">plot_lnp_kinetics.svg</a>
</td>
</tr>
<tr>
<td width="50%" align="center">
<strong>05 · 环境膜分离（Science Advances 风格）</strong><br/>
<a href="assets/gallery/disciplines/05_environmental_membrane.jpg">
<img src="assets/gallery/disciplines/05_environmental_membrane.jpg" alt="05 环境膜分离 science_banner_split science"/>
</a><br/>
<code>science_banner_split</code> · <code>science</code><br/>
顶部通栏 3D SDF 蜂窝纳米孔分离膜，下方左筛分路径 + 右截留率柱图<br/>
<a href="examples/disciplines_v3/05_environmental_membrane/flow.yaml">flow.yaml</a> · <a href="examples/disciplines_v3/05_environmental_membrane/plot_membrane_perf.svg">plot_membrane_perf.svg</a>
</td>
<td width="50%" align="center">
<strong>06 · 凝聚态晶体缺陷（Nature Physics / PRL 风格）</strong><br/>
<a href="assets/gallery/disciplines/06_condensed_matter_crystal.jpg">
<img src="assets/gallery/disciplines/06_condensed_matter_crystal.jpg" alt="06 凝聚态晶体缺陷 asymmetric_right_hero minimal"/>
</a><br/>
<code>asymmetric_right_hero</code> · <code>minimal</code><br/>
右侧放真实删原子空位大主图，左侧上下配异质纳米片与能带变化<br/>
<a href="examples/disciplines_v3/06_condensed_matter_crystal/flow.yaml">flow.yaml</a>
</td>
</tr>
<tr>
<td width="50%" align="center">
<strong>07 · 高分子微胶囊响应释放（Macromolecules / Angew. 风格）</strong><br/>
<a href="assets/gallery/disciplines/07_polymer_microcapsule.jpg">
<img src="assets/gallery/disciplines/07_polymer_microcapsule.jpg" alt="07 高分子微胶囊响应释放 serpentine_2x2 editorial_card"/>
</a><br/>
<code>serpentine_2x2</code> · <code>editorial_card</code><br/>
四步蛇形折返排布：烧杯乳化 → 载药微囊 → 刺激破壳 → 药物扩散<br/>
<a href="examples/disciplines_v3/07_polymer_microcapsule/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>08 · MEMS 薄膜气体传感器（Nature Electronics 风格）</strong><br/>
<a href="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg">
<img src="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg" alt="08 MEMS 薄膜气体传感器 dual_3d_wide_plot nature"/>
</a><br/>
<code>dual_3d_wide_plot</code> · <code>nature</code><br/>
上方双 3D 视图（纳米棒传感阵列 + 薄膜器件），下方宽幅脉冲响应曲线<br/>
<a href="examples/disciplines_v3/08_mems_thinfilm_sensor/flow.yaml">flow.yaml</a> · <a href="examples/disciplines_v3/08_mems_thinfilm_sensor/plot_sensor_response.svg">plot_sensor_response.svg</a>
</td>
</tr>
</table>

---

<a id="showcase"></a>

## 七大基础透明素材与五种风格

不想排整张大图、只想单出透明 PNG 拖进 PPT 拼版时，直接用 `asset build`。下面这组放了材料和化学最常用的 7 个基础模型，外加一套四步制备流程图。每张图的视觉检查和文件哈希记在 [实测报告](examples/showcase_v3/README.md) 里。

<p align="center">
  <img src="examples/showcase_v3/gallery_preview.jpg" alt="七大基础透明素材与四步制备流程图" width="96%" />
</p>
<p align="center">
  <sub><strong>7 个独立透明素材与四步流程图</strong>（<a href="examples/showcase_v3/">源 YAML 目录</a> · <a href="examples/showcase_v3/flow.yaml">flow.yaml</a> · <a href="examples/showcase_v3/build_gallery.py">重跑脚本 build_gallery.py</a>）</sub>
</p>

<p align="center">
  <img src="examples/showcase_v3/styles_preview.jpg" alt="同一核壳模型的五种风格对比：flat, scientific_2.5d, soft_3d, realistic_3d, cover" width="92%" />
</p>
<p align="center">
  <sub><strong>同一份核壳配置只换 <code>style</code> 的五种效果</strong>。依次为 <code>flat</code>（纯矢量）、<code>scientific_2.5d</code>（矢量浮雕）、<code>soft_3d</code>（白底柔光）、<code>realistic_3d</code>（高光更强）和 <code>cover</code>（明暗反差更大）。</sub>
</p>

---

<a id="flagships"></a>

## 完整 Figure IR 旗舰样例（过 Nature 双栏严格审计）

短 YAML 省事，但如果你要手控每个节点坐标，或者要跑 `scidrawing audit --journal nature_double --strict` 这种零警告严格检查，可以直接写完整 `Figure IR v1.1.0` JSON。下面两张是过完严格审计的完整样例：

<table>
<tr>
<td width="50%" align="center" valign="top">
<strong>旗舰 1 · 固态电池 LiF 界面层与迁移能垒</strong><br/>
<a href="examples/out_solid_state_battery_v2.project/qa_v2_svg_thumb.jpg">
<img src="examples/out_solid_state_battery_v2.project/qa_v2_svg_thumb.jpg" alt="固态电池 LiF 界面阶梯剖切与能垒图"/>
</a><br/>
<sub>阶梯剖切多层结构 + 放大 LiF 界面 + 光线投射离子路径 + 原生 2D 能垒图（能垒值仅作示意对比，不代表实验或 DFT 计算结果）</sub><br/>
<a href="examples/solid_state_battery_v2.figure.json">Figure IR</a> · <a href="examples/out_solid_state_battery_v2.project/figure_editable.svg">SVG</a> · <a href="examples/out_solid_state_battery_v2.project/figure_editable.pptx">PPTX</a> · <a href="examples/out_solid_state_battery_v2.project/qa_v2_ppt_thumb.jpg">PPT 实机图</a>
</td>
<td width="50%" align="center" valign="top">
<strong>旗舰 2 · γ-CsPbI₃ 钙钛矿光伏与配位八面体</strong><br/>
<a href="examples/out_perovskite_solar_cell_v2.project/qa_v2_svg_thumb.jpg">
<img src="examples/out_perovskite_solar_cell_v2.project/qa_v2_svg_thumb.jpg" alt="γ-CsPbI3 钙钛矿电池五层剖切、COD 4127359 配位八面体与能带图"/>
</a><br/>
<sub>五层器件加 76 颗界面晶粒。Panel b 直接从 COD 4127359 CIF 算出 4 个共角 PbI₆ 八面体并绑 SHA-256。Panel c 嵌入外部 matplotlib 定性能带 SVG。</sub><br/>
<a href="examples/perovskite_solar_cell_v2.figure.json">Figure IR</a> · <a href="examples/data/cspbi3_gamma_cod4127359.cif">COD CIF</a> · <a href="examples/plots/perovskite_band_alignment.svg">Band SVG</a> · <a href="examples/out_perovskite_solar_cell_v2.project/figure_editable.svg">SVG</a> · <a href="examples/out_perovskite_solar_cell_v2.project/figure_editable.pptx">PPTX</a>
</td>
</tr>
</table>

```powershell
# 完整 Figure IR 走一遍校验 → 出版级渲染 → 导出 300 DPI → Nature 双栏严格审计
.venv/Scripts/scidrawing.exe validate examples/perovskite_solar_cell_v2.figure.json
.venv/Scripts/scidrawing.exe build examples/perovskite_solar_cell_v2.figure.json --out-dir build/perovskite.project --backend auto --quality publication --samples 48
.venv/Scripts/scidrawing.exe export build/perovskite.project --formats pdf,png --dpi 300
.venv/Scripts/scidrawing.exe audit build/perovskite.project --journal nature_double --base-dir examples --strict
```

<details>
<summary><strong>展开：全部 16 种短模型、11 种版式和其他 Figure IR 样例</strong></summary>

### 16 种短模型（`AssetSpec`）
- **实验装置与材料形貌（7 种）**：`beaker`、`tube_furnace`、`core_shell_particle`、`nanosheet`、`porous_sphere`、`crystal`、`interface`
- **跨学科器件与生物/膜结构（5 种）**：`layered_device`、`nanocarrier`、`cell_membrane`、`separation_membrane`、`nanorod_array`
- **原生 2D 机理图与外部数据图（4 种）**：`band_diagram`、`energy_diagram`、`catalytic_cycle`、`plot_svg`

### 11 种流程版式（`layout`）与 5 种期刊风格（`journal_style`）
- **8 种期刊多面板版式**：`hero_detail_plot`、`triptych_wide`、`hero_loupe_band`、`top_flow_bottom_plot`、`science_banner_split`、`asymmetric_right_hero`、`serpentine_2x2`、`dual_3d_wide_plot`
- **3 种通用版式**：`row`、`two_rows`、`quad_grid`
- **5 种期刊风格**：`nature`、`science`、`advanced_materials`、`minimal`、`editorial_card`

### 其他领域 Figure IR 样例

| 领域 | Figure IR 文件 |
| :--- | :--- |
| 电池与固液界面 | [LiF contact](examples/lif_contact.figure.json)、[Foil interface](examples/foil_interface.figure.json)、[Fe₃O₄/LiF](examples/fe3o4_lif_multiscale.figure.json)、[Battery (Science)](examples/solid_state_battery_science_v1.figure.json) |
| 材料微纳形貌 | [Magnetite@C](examples/magnetite_carbon.figure.json)、[Irregular aggregate cutaway](examples/aggregate_carbon.figure.json) |
| 光电器件 | [Perovskite QD processing](examples/perovskite_qd_solar_cell.figure.json)、[Perovskite materials & bands](examples/perovskite_materials_v3.figure.json) |
| 电催化 | [Nanosheet morphology](examples/electrocatalysis_nanosheet.figure.json)、[Ni–N₄ cycle & energy](examples/catalysis_nature_v3.figure.json)、[3D electrocatalysis](examples/catalysis_nature_3d_v3.figure.json) |
| 生物递送 | [mRNA–LNP delivery](examples/mrna_lnp_delivery.figure.json)、[Targeted LNP mechanism](examples/targeted_lnp_mechanism.figure.json) |

> 提醒：有几份高级样例用了外部 Python 几何扩展脚本，跑 `--allow-extensions` 之前先看一眼 [examples/extensions/](examples/extensions/) 里的源码。

</details>

---

<a id="performance"></a>

## CPU 实测耗时（无独显笔记本）

很多同学实验室电脑没有独显，所以一开始就按普通笔记本定死了速度线。要求很简单：512 预览压在 3 秒内，1024 正式图压在 30 秒内，峰值内存不超过 2 GB。下面是在一台 Windows、15.9 GiB 内存、Blender `4.3.2` Cycles 纯 CPU 笔记本上的实测数，原始记录在 [cpu.json](examples/showcase_v3/verification/cpu.json)：

| 模型 | 512 预览 (s) | 1024 冷启 (s) | 1024 热态 (s) | 缓存重建 (s) | 峰值 (MiB) | GLB 面数（预/正） |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| 烧杯（`beaker`） | 2.005 | 24.477 | 19.510 | 0.348 | 1212.2 | 24,276 / 24,276 |
| 管式炉（`tube_furnace`） | 2.346 | 14.621 | 11.437 | 0.264 | 1216.0 | 20,864 / 20,864 |
| 核壳剖切（`core_shell_particle`） | 1.663 | 16.323 | 12.641 | 0.389 | 1258.2 | 76,482 / 175,850 |
| 纳米片（`nanosheet`） | 1.373 | 10.240 | 8.733 | 0.268 | 1227.3 | 31,476 / 54,180 |
| 多孔微球（`porous_sphere`） | 1.492 | 13.798 | 9.765 | 0.341 | 1285.5 | 73,790 / 170,368 |
| LiF 晶格（`crystal`） | 2.315 | 9.628 | 7.186 | 0.357 | 1211.3 | 26,624 / 26,624 |
| 固液界面（`interface`） | 2.937 | 14.934 | 12.602 | 0.336 | 1216.3 | 12,316 / 12,316 |

- **四步流程实测局部修改**：把第 3 步碳壳从 `0.11` 改厚到 `0.16`，只有第 3 步重渲，另三步透明图哈希一字节没变（含导出 `24.49 s`）。接着只改第 2 步气氛文字，**4 个三维场景全中缓存、0 次重渲**，导完全套文件只要 `3.86 s`。
- 想在自己机器上复测，直接跑 `benchmarks/` 目录下的 `asset_performance.py`、`flow_performance.py` 和 `check_flow_pptx.ps1`。

---

<a id="compatibility"></a>

## 依赖与适用边界

把能做的和做不到的都摊开讲清楚，免得白折腾：

| 环节 | 需要什么 | 实机验证 | 边界和限制 |
| :--- | :--- | :---: | :--- |
| **3D Cycles 渲染** | Blender `4.3+` 或 `scidrawing install-runtime --runtime bpy`。 | 实机全量跑通 | 纯 CPU 就能跑。没装 Blender 会明确报错，不偷偷降级成假 2D。 |
| **2D / 2.5D 矢量图** | 只要 Python 依赖，不用装 Blender。 | 实机全量跑通 | SVG 和 PPTX 共用控制点，全是原生矢量。要看精确微结构请切 3D。 |
| **PDF / 300 DPI PNG 与外部 SVG** | 本机 Chrome 或 Edge（可设 `SCI_FIG_CHROME_BIN`）。 | 实机全量跑通 | 找不到浏览器直接报 `EXPORT_BACKEND_MISSING`，不拿低清图顶替。 |
| **PPTX 导出与编辑** | 导出只要 `python-pptx`。COM 自动验证需 Windows PowerPoint。 | 8 学科 + 旗舰全过 | 3D 视口在 PPT 里是独立透明图。改单个零件回 YAML 调，文字箭头在 PPT 里直接改。 |
| **可选 Intel OSPRay 3.2** | 需自行准备动态库。 | 本机未装库自动跳过 | 默认走 Cycles。只有显式指定且本机有库才切过去。 |

---

<a id="structure"></a>

## 目录结构

```text
Sci Scientific Drawing Workflow/
├── README.md / README_EN.md
├── REVIEW.md                           # 审查和验收清单
├── pyproject.toml / requirements-lock.txt
├── assets/
│   ├── hero_banner.jpg                 # 顶部门头图
│   ├── workflow_banner.svg             # 建模、缓存、排版与交付流程图
│   └── gallery/disciplines/            # 八学科期刊示意图独立大图（01–08）
├── docs/
│   ├── quick_modeling_guide.md         # 中文三分钟快速入门与参数速查
│   ├── architecture_v2.md              # Figure IR v1.1.0 架构说明
│   └── poc_spec.md                     # 轻量化性能目标与产品边界
├── sci_fig/
│   ├── asset_specs.py / flow_specs.py  # 短 YAML 解析、目录沙箱检查与 IR 编译
│   ├── modeling.py / cli.py            # asset/flow 入口、缓存复用与命令行
│   ├── lif.cif                         # 内置 LiF 晶体结构（COD 9008667）
│   ├── ir/                             # schema_v1.json、SSOT 与 validator.py
│   ├── backends/                       # Cycles worker、material_meshes/vectors、散射、外部 SVG 与 vector2d
│   ├── compositor/                     # 多面板合成（含圆形 Loupe）、原子锁、局部编辑与缓存
│   ├── export/                         # 出版级 PDF/PNG/TIFF 导出（publication.py）
│   ├── layout/                         # 叙事版式与物理毫米坐标
│   ├── validation/                     # L1–L5 科学、色盲/对比度、渲染清晰度与出版分辨率检查
│   ├── design/                         # 参考图视觉风格定量提取（reference_analyzer.py）
│   └── mcp/                            # 带路径沙箱的 stdio MCP 服务（9 工具 + 资源）
├── skills/                             # 10 个 Agent Skill（sci-fig-workflow + 9 个领域与排版技能）
├── examples/
│   ├── disciplines_v3/                 # 8 个跨学科 flow.yaml、源矢量图和批量渲染脚本
│   ├── showcase_v3/                    # 7 个基础模型 YAML、四步流程和实测记录
│   ├── asset_specs/ & flows/           # 最小短配置样例
│   └── *.figure.json / extensions/     # 旗舰与各学科完整 Figure IR 样例
├── benchmarks/                         # CPU 性能与 PowerPoint COM 复测脚本
└── tests/
    ├── run_regression.py               # 统一回归入口（Phase 1–25 共 30 阶段 + 真机 QA）
    └── test_phase1..25_*.py            # 几何闭合、路径沙箱、缓存、导出与真机往返测试
```

---

<a id="mcp"></a>

## 局部修改、对象锁与 MCP 接口

如果图已经排得差不多，只想改某个局部、不想误碰调好的主结构，可以先把对象锁起来再打补丁（锁信息单独存在 `.locks.json` 里，不混进 IR）：

```powershell
.venv/Scripts/scidrawing.exe lock build/perovskite.project --object-id obj_device
.venv/Scripts/scidrawing.exe edit build/perovskite.project --patch patch.json
.venv/Scripts/scidrawing.exe audit build/perovskite.project --journal nature_double --strict
.venv/Scripts/scidrawing.exe unlock build/perovskite.project --object-id obj_device
```

- **MCP 服务（`scidrawing-mcp` / `scidrawing mcp`）**：通过 stdio 提供 9 个带路径沙箱的工具，包括 `probe`、`validate`、`build`、`edit`、`lock`、`unlock`、`audit`、`analyze-ref` 和 `export`。同时把 `Figure IR v1` Schema 和 10 个 [Design Skills](skills/) 作为标准 MCP Resources 暴露出来（兼容旧别名 `sci-fig-mcp`）。
- **回归测试**：在仓库根目录运行 `.venv/Scripts/python.exe tests/run_regression.py --skip-qa`。覆盖 Phase 1–26 共 31 个阶段。

---

## License

- 核心代码（`sci_fig`）：[MIT License](LICENSE)。
- 可选 Blender 子进程脚本（`sci_fig/backends/_blender_worker.py`）：在独立子进程中导入 `bpy`，随 Blender 分发时兼容 GPL-3.0-or-later，详见 [pyproject.toml](pyproject.toml)。
