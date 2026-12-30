<p align="center">
  <img src="assets/hero_banner.jpg" alt="SciDrawing 开放式科研绘图工作流与合成审计框架" width="100%" />
</p>

<p align="center">
  <strong>简体中文</strong> &nbsp;|&nbsp; <a href="README_EN.md">English</a>
</p>

<a id="why"></a>

**SciDrawing 是一个开放式科研绘图框架，适合绘制机理图、结构示意图和制备流程图。** 把自己绘制的 SVG、Blender 渲染图或实验照片放进 `free_canvas`，再加上可在 PowerPoint 中编辑的文字、化学式和箭头。已有成图可以直接用 `scidrawing review` 检查。

<p align="center">
  <a href="#quickstart">快速上手</a> &nbsp;·&nbsp;
  <a href="#open-workflow">选择画法</a> &nbsp;·&nbsp;
  <a href="#open-showcase">5 张原创实战图</a> &nbsp;·&nbsp;
  <a href="#journal-benchmarks">7 组论文对照</a> &nbsp;·&nbsp;
  <a href="#agent">接入 Agent</a> &nbsp;·&nbsp;
  <a href="#optional-builtins">30 套示例</a> &nbsp;·&nbsp;
  <a href="#reference">技术参考</a>
</p>

<table>
<tr>
<th width="33%" align="center">制备流程</th>
<th width="33%" align="center">三维界面机理</th>
<th width="33%" align="center">跨尺度递送</th>
</tr>
<tr>
<td align="center" valign="middle"><a href="examples/journal_benchmark_open/04_synthesis_fabrication_flow/preview.jpg"><img src="examples/journal_benchmark_open/04_synthesis_fabrication_flow/preview.jpg" alt="手性光子晶体薄膜" width="100%" /></a></td>
<td align="center" valign="middle"><a href="examples/journal_benchmark_open/05_interface_mechanism_3d/preview.jpg"><img src="examples/journal_benchmark_open/05_interface_mechanism_3d/preview.jpg" alt="锂硫电池中间层" width="100%" /></a></td>
<td align="center" valign="middle"><a href="examples/journal_benchmark_open/07_multiscale_flowchart_2d/preview.jpg"><img src="examples/journal_benchmark_open/07_multiscale_flowchart_2d/preview.jpg" alt="纳米囊泡与细胞摄取" width="100%" /></a></td>
</tr>
<tr>
<td align="center">手性光子晶体薄膜<br/><a href="#fig-04">原刊对照</a> · <a href="examples/journal_benchmark_open/04_synthesis_fabrication_flow/flow.yaml">YAML</a> · <a href="examples/journal_benchmark_open/04_synthesis_fabrication_flow/render.py">绘图源码</a></td>
<td align="center">锂硫电池中间层<br/><a href="#fig-05">原刊对照</a> · <a href="examples/journal_benchmark_open/05_interface_mechanism_3d/flow.yaml">YAML</a> · <a href="examples/journal_benchmark_open/05_interface_mechanism_3d/render.py">绘图源码</a></td>
<td align="center">纳米囊泡与细胞摄取<br/><a href="#fig-07">原刊对照</a> · <a href="examples/journal_benchmark_open/07_multiscale_flowchart_2d/flow.yaml">YAML</a> · <a href="examples/journal_benchmark_open/07_multiscale_flowchart_2d/generate.py">绘图源码</a></td>
</tr>
</table>

<a id="quickstart"></a>

## 快速上手

在仓库根目录打开 PowerShell。以下示例用 Python 3.12 和本机 Chrome 或 Edge，直接复用仓内的无字底图，无需安装 Blender 或 PowerPoint。更多安装选项见[建模指南](docs/quick_modeling_guide.md)。

```powershell
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
.venv/Scripts/python.exe -m pip install -e . --no-deps
.venv/Scripts/scidrawing.exe probe
```

### 三步低门槛出图（从文件夹或 PPT 草稿起手）

手头已有实验图、SVG、3D 模型或 PowerPoint 草稿时，不必从零手写 YAML（二选一起手）：

```powershell
# 1a. 从素材文件夹起手 -> 生成 my_figures/flow.yaml
.venv/Scripts/scidrawing.exe init my_figures/ --journal nature_double --out my_figures/flow.yaml

# 1b. 或从已有 PPTX 草稿起手 -> 生成 build/imported/flow.yaml（后续步骤将路径替换为该文件）
.venv/Scripts/scidrawing.exe import draft.pptx --out build/imported --journal nature_double

# 2. 可视化微调：本地实时预览拖拽 / 自动避让并回写 YAML（若走 1b，请改为 build/imported/flow.yaml）
.venv/Scripts/scidrawing.exe preview my_figures/flow.yaml
.venv/Scripts/scidrawing.exe flow build my_figures/flow.yaml --out build/fig1 --autofix --write-back --journal nature_double

# 3. 原子交付：同步 PPTX 改动后自动以 final 质量重建、严格审计、导出 600 DPI 并复检五格式（避免旧版导出残留）
#    若未改动 PPTX，省略 `--sync edited.pptx` 即可；单独 `sync` 仅回写 YAML，导出前必须重建
.venv/Scripts/scidrawing.exe deliver my_figures/flow.yaml --sync edited.pptx --out build/fig1 --journal nature_double --strict
```

此外，对外部 3D 模型可用 `scidrawing mesh shoot model.glb --out build/shots` 批量拍摄多视角透明棚拍图，对参考顶刊图可用 `scidrawing analyze-ref ref.png --skeleton-out skeleton.yaml` 提取无像素拷贝的 `free_canvas` 布局骨架。

### 已有成图，直接检查

把 `finished.pptx` 换成自己的文件。独立检查无需 YAML，也可用于 SVG、PDF、PNG、JPEG 和 TIFF。

```powershell
.venv/Scripts/scidrawing.exe review finished.pptx --journal nature_double --out review.json
```

### 从示例开始，画一张制备流程图

用 [04 的配置](examples/journal_benchmark_open/04_synthesis_fabrication_flow/flow.yaml) 复现上方第一张图。构建后先检查项目，再导出 600 DPI TIFF。

```powershell
.venv/Scripts/scidrawing.exe flow build examples/journal_benchmark_open/04_synthesis_fabrication_flow/flow.yaml --out build/readme-film --quality final
.venv/Scripts/scidrawing.exe audit build/readme-film --journal nature_double --strict
.venv/Scripts/scidrawing.exe review build/readme-film/figure_editable.pptx --journal nature_double
.venv/Scripts/scidrawing.exe export build/readme-film --formats tiff --dpi 600
.venv/Scripts/scidrawing.exe review build/readme-film --journal nature_double
```

打开 `build/readme-film/figure_editable.pptx`，试着改动工艺条件或移动圆形放大窗。同目录还有 `figure_editable.svg`、`figure.pdf` 和 `figure_300dpi.png`。TIFF 位于 `exports/figure_600dpi.tif`。

<a id="open-workflow"></a>

## 按手头的素材选择画法

| 手头的素材 | 在 SciDrawing 中怎么做 | 示例 |
| --- | --- | --- |
| ① 照片或无字渲染图 | 用 `image` 或 `photo` 放置底图，支持 `auto_trim`/`remove_bg` 清洗、`crop_uv` 局部视窗与 `end: auto` 自动避让引线。 | [魔角石墨烯](#show-04) · [LLZO 电池](#show-03) · [薄膜制备](#fig-04) |
| ② 自制矢量图、三维模型或晶体数据 | 用 `plot_svg` 接入矢量插图，`mesh` / `scidrawing mesh shoot` 接入或棚拍 GLB/OBJ/STL，`crystal` 读取 CIF。 | [CAR-T 突触](#show-01) · [超导量子芯片](#show-02) · [水凝胶微机器人](#show-05) |
| ③ 从空白画布或 PPT 草稿起稿 | 用 `init`/`import` 一键起手，或按需选用 18 个模型和 42 个二维图元与外部素材混排。 | [三步起图](#quickstart) · [原生矢量图库](#editorial-2d) |
| ④ 已完成的图或幻灯片 | `scidrawing review` 按文件类型检查分辨率、字体、拉伸和色彩；PPTX 拖改后可用 `sync` 回写 YAML。 | [独立检查](#quickstart) |

<a id="hero"></a>

<p align="center">
  <img src="assets/workflow_banner.svg" alt="SciDrawing 开放工作流与可选编译闭环" width="100%" />
</p>

<a id="capabilities"></a>

**哪些部分能直接改？** 文字、化学上下标、箭头和图例是原生对象。照片、三维渲染图和外部 SVG 面板在 PPTX 里可以整块移动。要改变孔道形貌或粒子位置，请改绘图源码。07 的合成 SVG 保留矢量路径，在 PPTX 中则是 4 个插图面板、25 个文本框和 26 个原生矢量形状。

**上下标排版与真机字形防遮挡。** 化学式、同位素与数学上下标（如 `H_2O`、`Fe^{2+}`、`^{13}C`、`Li_7La_3Zr_2O_{12}` 及 Unicode 上下标）在 SVG 中统一以 Illustrator 兼容的 SVG 1.1 数值 `dy` 偏移与复位输出，在 PPTX 中映射为原生 `baseline` 偏移，并在 `scidrawing sync` 双向回写时保持斜体数学变量、字面下划线与段落换行一致。中英混排按 `cjk_font_family` 真实全角字宽和上下标扩增行距计算背景框与避让留白，减少下标被底边截断或行间碰撞。外部 SVG 导入自动规范化 `baseline-shift` 并提示画布边缘文字裁切风险；需要逐字形核验时，可通过 `audit_publication_compliance(..., check_svg_geometry=True)`、`review_external_figure(..., check_svg_geometry=True)` 或 `svg_bbox_guard.audit_svg_geometry()` 在沙箱无头 Chrome CDP 中读取真实渲染包围盒，检出上下标越界、容器溢出、多行碰撞和标签重叠。

<details>
<summary>看一个标注如何跟随底图移动</summary>

04 的 `washed` 图层表示洗脱后的薄膜。下面的 `target` 从图层左上角向右取宽度的 65%，向下取高度的 28%。移动底图后重新构建，引线仍指向同一个孔，文字端点由 `end` 单独控制。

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

## 5 张全新原创实战图（2D / 2.5D / 3D 全模态）

以下 5 张跨学科原创示意图完全基于开放工作流（`layout: free_canvas` 声明式网格与相对定位、`end: auto` 自动避让、`--autofix`、`auto_trim`、`scidrawing mesh shoot` 与原生化学上下标）在本地确定性生成，**零内置学科模型、零旧版固定模板、零 AI 扩散生图**。全部 5 张均通过 `nature_double` 严格审计（0 errors, 0 warnings）与五格式联合复审（SVG / PPTX / PDF / 300 DPI PNG / 600 DPI TIFF 全部 0 findings）。数据曲线均为示意性绘制。

[01 CAR-T 免疫突触（纯 2D）](#show-01) · [02 超导量子芯片（2.5D）](#show-02) · [03 LLZO 固态电池（2.5D+3D）](#show-03) · [04 魔角石墨烯（全 3D）](#show-04) · [05 水凝胶微机器人（全 3D + mesh shoot）](#show-05)

<a id="show-01"></a>

### 01 · 纯 2D 零位图矢量：CAR-T 免疫突触与肿瘤微环境重塑

<p align="center">
  <a href="examples/open_showcase/01_2d_cart_synapse/preview.jpg">
    <img src="examples/open_showcase/01_2d_cart_synapse/preview.jpg" alt="纯 2D 原生矢量：CAR-T 免疫突触激活与肿瘤微环境重塑" width="100%" />
  </a><br/>
  零位图纯矢量 SVG + 原生 PPTX（27 文本框、3 列声明式 <code>grid</code>、<code>end: auto</code> 避让引线） · <a href="examples/open_showcase/01_2d_cart_synapse/flow.yaml">YAML</a> · <a href="examples/open_showcase/01_2d_cart_synapse/generate_svgs.py">矢量源码</a>
</p>

<a id="show-02"></a>

### 02 · 2.5D 等轴测物理硬件：超导量子比特 3D 倒装焊与低温读出链路

<p align="center">
  <a href="examples/open_showcase/02_25d_quantum_chip/preview.jpg">
    <img src="examples/open_showcase/02_25d_quantum_chip/preview.jpg" alt="2.5D 等轴测物理器件：超导 Transmon 量子比特 3D 倒装焊与低温读出链路" width="100%" />
  </a><br/>
  30° 等轴测爆炸图 + 约瑟夫森结圆形放大窗（<code>zoom_connector</code>）+ <code>300 K → 10 mK</code> 原生色条 + 7 条自动引线 · <a href="examples/open_showcase/02_25d_quantum_chip/flow.yaml">YAML</a> · <a href="examples/open_showcase/02_25d_quantum_chip/generate_assets.py">矢量源码</a>
</p>

<a id="show-03"></a>

### 03 · 2.5D + 真 3D Cycles 混排：石榴石 LLZO 固态电池晶界工程

<p align="center">
  <a href="examples/open_showcase/03_hybrid_llzo_battery/preview.jpg">
    <img src="examples/open_showcase/03_hybrid_llzo_battery/preview.jpg" alt="2.5D 与真 3D Cycles 混排：石榴石 LLZO 固态电池晶界工程与立方晶格多面体" width="100%" />
  </a><br/>
  Blender 4.3.2 Cycles AgX 3D 剖面（<code>auto_trim</code>、494–814 PPI）+ <code>Li₇La₃Zr₂O₁₂</code> 配位多面体圆窗 + Nyquist / CCD 矢量曲线 · <a href="examples/open_showcase/03_hybrid_llzo_battery/flow.yaml">YAML</a> · <a href="examples/open_showcase/03_hybrid_llzo_battery/render_llzo_scenes.py">Cycles 源码</a> · <a href="examples/open_showcase/03_hybrid_llzo_battery/make_electrochem_plots.py">曲线源码</a>
</p>

<a id="show-04"></a>

### 04 · 全 3D 凝聚态棚拍：魔角扭转双层石墨烯 Moiré 超晶格与双栅极器件

<p align="center">
  <a href="examples/open_showcase/04_3d_moire_graphene/preview.jpg">
    <img src="examples/open_showcase/04_3d_moire_graphene/preview.jpg" alt="全 3D Cycles 凝聚态棚拍：双层魔角石墨烯 Moiré 超晶格与双栅极 hBN 器件" width="100%" />
  </a><br/>
  1,654 颗碳原子 + 2,380 根 C–C 键透射 hBN 双栅极 Cycles 棚拍 + Moiré 俯视圆窗（564 PPI）+ 平带 LDOS 色条与曲线 · <a href="examples/open_showcase/04_3d_moire_graphene/flow.yaml">YAML</a> · <a href="examples/open_showcase/04_3d_moire_graphene/render_3d.py">Cycles 源码</a> · <a href="examples/open_showcase/04_3d_moire_graphene/generate_plot.py">能带源码</a>
</p>

<a id="show-05"></a>

### 05 · 全 3D 软体机器人 + `mesh shoot`：磁响应螺旋水凝胶微机器人靶向释药

<p align="center">
  <a href="examples/open_showcase/05_3d_hydrogel_robot/preview.jpg">
    <img src="examples/open_showcase/05_3d_hydrogel_robot/preview.jpg" alt="全 3D 生物软体机器人与 mesh shoot：磁响应螺旋水凝胶微机器人穿越血管靶向释药" width="100%" />
  </a><br/>
  三阶段半透明 SSS 水凝胶 3D 叙事 + <code>scidrawing mesh shoot</code> 零代码 OBJ 棚拍（705–751 PPI）+ 磁推进与按需释药曲线 · <a href="examples/open_showcase/05_3d_hydrogel_robot/flow.yaml">YAML</a> · <a href="examples/open_showcase/05_3d_hydrogel_robot/scripts/01_build_helical_mesh.py">网格源码</a> · <a href="examples/open_showcase/05_3d_hydrogel_robot/scripts/02_render_3d_stages.py">Cycles 源码</a>
</p>

<details>
<summary>离线复现任意一张原创实战图（免 Blender，复用仓内已生成底图）</summary>

```powershell
# 以 04 魔角石墨烯为例，直接离线编译、自动避让并走严格五格式检查
.venv/Scripts/scidrawing.exe flow build examples/open_showcase/04_3d_moire_graphene/flow.yaml --out build/open-moire --autofix --journal nature_double --quality final
.venv/Scripts/scidrawing.exe audit build/open-moire --journal nature_double --strict
.venv/Scripts/scidrawing.exe export build/open-moire --formats pdf,png,tiff --dpi 600
.venv/Scripts/scidrawing.exe review build/open-moire --journal nature_double
```

</details>

<a id="journal-benchmarks"></a>

## 7 组论文 Fig. 1 与示意重绘

左侧是按比例缩放的原刊 Fig. 1，右侧是用本地代码和 Blender 独立绘制的示意图。重绘未使用 AI 生图或原刊像素。示意曲线、纹理和尺寸不能作为实验测量值。点击图片放大，或查看[来源、许可与复现步骤](examples/journal_benchmark_open/README.md)。

[01 纳米孔检测](#fig-01) · [02 跨膜传输](#fig-02) · [03 拓扑激子](#fig-03) · [04 薄膜制备](#fig-04) · [05 锂硫电池](#fig-05) · [06 串联电解](#fig-06) · [07 纳米递送](#fig-07)

<a id="fig-01"></a>

### 01 · 2D 纳米孔多路检测

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_01_2d.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_01_2d.jpg" alt="01 原刊与 2D 开放复刻并排对比：纳米孔多路检测" width="100%" />
  </a><br/>
  定制矢量插图与原生路径标注 · <a href="examples/journal_benchmark_open/01_2d/preview.jpg">独立成图</a> · <a href="examples/journal_benchmark_open/01_2d/flow.yaml">YAML</a><br/>
  <sub>左图 · Ren et al., <em>Nature Communications</em> (2023), Fig. 1 · <a href="https://doi.org/10.1038/s41467-023-43004-9">10.1038/s41467-023-43004-9</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-02"></a>

### 02 · 2.5D hBN 跨膜突触

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_02_25d.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_02_25d.jpg" alt="02 原刊与 2.5D 开放复刻并排对比：hBN 跨膜离子传输" width="100%" />
  </a><br/>
  等轴测剖面、圆形放大窗与示意能垒 · <a href="examples/journal_benchmark_open/02_25d/preview.jpg">独立成图</a> · <a href="examples/journal_benchmark_open/02_25d/flow.yaml">YAML</a><br/>
  <sub>左图 · Noh et al., <em>Science Advances</em> (2024), Fig. 1 · <a href="https://doi.org/10.1126/sciadv.adr1531">10.1126/sciadv.adr1531</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-03"></a>

### 03 · 3D 有机半导体拓扑激子

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_03_3d.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_03_3d.jpg" alt="03 原刊与 3D 开放复刻并排对比：有机半导体拓扑激子" width="100%" />
  </a><br/>
  Cycles 三维结构与局部放大窗 · <a href="examples/journal_benchmark_open/03_3d/preview.jpg">独立成图</a> · <a href="examples/journal_benchmark_open/03_3d/flow.yaml">YAML</a><br/>
  <sub>左图 · Jankowski et al., <em>Nature Communications</em> (2025), Fig. 1 · <a href="https://doi.org/10.1038/s41467-025-59257-5">10.1038/s41467-025-59257-5</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-04"></a>

### 04 · 手性光子晶体薄膜的四步制备

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_04_synthesis_flow.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_04_synthesis_flow.jpg" alt="04 手性光子晶体薄膜的四步制备，原刊与示意重绘对照" width="100%" />
  </a><br/>
  从紫外固化、洗脱到染料装载 · <a href="examples/journal_benchmark_open/04_synthesis_fabrication_flow/preview.jpg">独立成图</a> · <a href="examples/journal_benchmark_open/04_synthesis_fabrication_flow/flow.yaml">YAML</a><br/>
  <sub>左图 · Shi et al., <em>Nature Communications</em> (2023), <a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC10542380/#Fig1">Fig. 1</a> · <a href="https://doi.org/10.1038/s41467-023-41884-5">10.1038/s41467-023-41884-5</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-05"></a>

### 05 · 锂硫电池中间层与多硫化物转化

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_05_interface_3d.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_05_interface_3d.jpg" alt="05 锂硫电池中间层与多硫化物转化，原刊与示意重绘对照" width="100%" />
  </a><br/>
  对比多硫化物的穿梭、吸附与转化 · <a href="examples/journal_benchmark_open/05_interface_mechanism_3d/preview.jpg">独立成图</a> · <a href="examples/journal_benchmark_open/05_interface_mechanism_3d/flow.yaml">YAML</a><br/>
  <sub>左图 · Lee et al., <em>Nature Communications</em> (2022), <a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC9360432/#Fig1">Fig. 1</a> · <a href="https://doi.org/10.1038/s41467-022-31943-8">10.1038/s41467-022-31943-8</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-06"></a>

### 06 · 双语写实 3D 串联电解装置

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_06_bilingual_3d.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_06_bilingual_3d.jpg" alt="06 原刊与双语写实 3D 串联电解装置并排对比" width="100%" />
  </a><br/>
  串联电解装置、圆窗与双语标注 · <a href="examples/journal_benchmark_open/06_bilingual_process_3d/preview.jpg">独立成图</a> · <a href="examples/journal_benchmark_open/06_bilingual_process_3d/flow.yaml">YAML</a><br/>
  <sub>左图 · Möller et al., <em>Nature Communications</em> (2023), Fig. 1 · <a href="https://doi.org/10.1038/s41467-023-41278-7">10.1038/s41467-023-41278-7</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

<a id="fig-07"></a>

### 07 · 纳米囊泡从血液循环到细胞摄取

<p align="center">
  <a href="assets/gallery/journal_benchmarks/compare_07_multiscale_flow.jpg">
    <img src="assets/gallery/journal_benchmarks/compare_07_multiscale_flow.jpg" alt="07 纳米囊泡从血液循环到细胞摄取，原刊与示意重绘对照" width="100%" />
  </a><br/>
  从蛋白冠形成到细胞摄取的矢量示意图 · <a href="examples/journal_benchmark_open/07_multiscale_flowchart_2d/preview.jpg">独立成图</a> · <a href="examples/journal_benchmark_open/07_multiscale_flowchart_2d/flow.yaml">YAML</a><br/>
  <sub>左图 · Miao et al., <em>Nature Communications</em> (2024), <a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC10850157/#Fig1">Fig. 1</a> · <a href="https://doi.org/10.1038/s41467-024-45254-7">10.1038/s41467-024-45254-7</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></sub>
</p>

**交付验证**　04、05、07 通过了 `nature_double` 严格审计，SVG、PPTX、PDF、300 DPI PNG 和 600 DPI TIFF 逐件通过检查。三份演示文稿均在 Windows PowerPoint 16.0 上改字、移动图层、保存副本并重开核验。

<a id="agent"></a>

## 用 Agent 绘图或审阅成品

支持一键生成或安全合并 MCP 客户端配置（默认 `--profile core` 只暴露 8 个高内聚核心工具以省上下文；加 `--profile full` 暴露全部 28 个工具；默认干跑，加 `--write` 原子合并，绝不覆盖已有其他服务）：

```powershell
.venv/Scripts/scidrawing.exe setup-mcp --client claude-code --workspace "<your-workspace>" --profile core
# 确认输出无误后加 --write 写入客户端配置（也支持 claude-desktop / cursor / antigravity / codex / opencode / generic）
```

如需手动配置，可在支持 stdio MCP 的客户端加入以下片段（未激活虚拟环境时将 `command` 换成 `.venv/Scripts/scidrawing-mcp.exe` 绝对路径）：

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

**新图**

> 用我提供的无字渲染图铺底，把两张实物照裁成圆窗，保留原图和来源。按 Nature 双栏排版，西文用 Times New Roman，中文用宋体。把多行说明、化学上下标、虚线曲线箭头与比例尺做成可编辑对象。没有标定信息时先留空标尺。请交付 SVG、PPTX、PDF 和 300 DPI PNG。

**已有成图**

> 直接用 `review_external_figure` 检查我的 finished.pptx 和 figure.png。按 183 mm 双栏报告图片有效 PPI、字体、最小字号、拉伸与整页位图风险。标明哪些检查需要目视确认，保留原文件。

<details>
<summary>电池机理与钙钛矿器件提示词</summary>

**纯 2D 顶刊机理图（免装 Blender，输出零位图 SVG + PPTX）**

```text
请先读取 sci-fig://skills/figure-grill-interview，用最多 5 轮简短问题和我对齐需求，再调用 scidrawing MCP 出图。
我要画一张 Nature 双栏风格的纯 2D 锂金属电池 SEI 机理对比图：
- 左框 Without additive：EC/FEC/DMC 溶剂化壳 + 疏松易碎 SEI（PEO / LiF / Li2CO3，标出 Slow Li+ 慢路径）。
- 右框 With additives：NO3-/FEC/3SF 溶剂化壳 + 致密坚固 SEI（Li3N / LiF / Li2O，标出 Fast Li+ 快路径）。
- 全图均为示意性主张，纯白底粉彩风格，导出原生可编辑 SVG 和 PPTX，并通过 critique_figure 零告警检查。
```

**3D 器件 + CIF 晶格 + 2D 能带混排图**

```text
请先按 figure-grill-interview 和我确认信息，再调用 scidrawing MCP 生成一张 Advanced Materials 风格的多面板图：
- 左侧 3D 阶梯剖切钙钛矿太阳能电池（ITO / CsPbI3 / Au）并带自动避让引线；
- 中间圆形放大镜拉出本地 data/cspbi3.cif 的真实 PbI6 配位八面体；
- 右侧配原生 2D 能带对齐图，最后执行 inspect_render 和 critique_figure 并保存 paper_style.yaml。
```

</details>

更多用法见 [Agent 协作约定](docs/agent_contract.md)、[技能目录](skills/) 和 [MCP 工具清单](#mcp)。

<a id="optional-builtins"></a>

## 可复用的科研绘图示例

每张缩略图都可点开查看大图。下方的 YAML 链接对应这张图的源配置，方便替换材料、结构或标签。

<p align="center">
  <a href="#editorial-2d">15 张原生矢量图</a> &nbsp;·&nbsp;
  <a href="#disciplines">15 张混排图</a> &nbsp;·&nbsp;
  <a href="#flagships">完整 Figure IR</a>
</p>

<a id="editorial-2d"></a>

### 原生二维矢量图

这 15 张图由内置二维图元构成，无需 Blender。文字、分子、晶粒和路径在 PowerPoint 中可以分别编辑。

<p align="center">
  <strong>09 · 细胞信号与靶向 LNP 内吞</strong><br/>
  <a href="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg">
    <img src="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg" alt="细胞信号与靶向 LNP 内吞" width="96%" />
  </a>
</p>

<table>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/01_catalysis_editorial.jpg"><img src="assets/gallery/editorial_2d/01_catalysis_editorial.jpg" alt="01 电催化挑战对比" width="100%" /></a><br/>01 电催化挑战对比 · <a href="examples/editorial_2d/01_catalysis_challenges_vs_this_work.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/02_battery_sei_editorial.jpg"><img src="assets/gallery/editorial_2d/02_battery_sei_editorial.jpg" alt="02 电池 SEI 与溶剂化" width="100%" /></a><br/>02 电池 SEI 与溶剂化 · <a href="examples/editorial_2d/02_battery_sei_solvation_loupe.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg"><img src="assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg" alt="03 AI4Science 多模态流程" width="100%" /></a><br/>03 AI4Science 多模态流程 · <a href="examples/editorial_2d/03_ai4sci_multimodal_pipeline.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/04_photoredox_dual_catalysis.jpg"><img src="assets/gallery/editorial_2d/04_photoredox_dual_catalysis.jpg" alt="04 光氧化还原双循环" width="100%" /></a><br/>04 光氧化还原双循环 · <a href="examples/editorial_2d/04_photoredox_dual_catalysis.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/05_sac_co2rr_tandem_pathway.jpg"><img src="assets/gallery/editorial_2d/05_sac_co2rr_tandem_pathway.jpg" alt="05 单原子 CO2RR 串联" width="100%" /></a><br/>05 单原子 CO2RR 串联 · <a href="examples/editorial_2d/05_sac_co2rr_tandem_pathway.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/06_aqueous_zn_battery_solvation.jpg"><img src="assets/gallery/editorial_2d/06_aqueous_zn_battery_solvation.jpg" alt="06 水系锌电池溶剂化" width="100%" /></a><br/>06 水系锌电池溶剂化 · <a href="examples/editorial_2d/06_aqueous_zn_battery_solvation.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/07_perovskite_interface_passivation.jpg"><img src="assets/gallery/editorial_2d/07_perovskite_interface_passivation.jpg" alt="07 钙钛矿界面钝化" width="100%" /></a><br/>07 钙钛矿界面钝化 · <a href="examples/editorial_2d/07_perovskite_interface_passivation.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/08_biomimetic_cof_membrane_transport.jpg"><img src="assets/gallery/editorial_2d/08_biomimetic_cof_membrane_transport.jpg" alt="08 COF 膜离子筛分" width="100%" /></a><br/>08 COF 膜离子筛分 · <a href="examples/editorial_2d/08_biomimetic_cof_membrane_transport.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg"><img src="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg" alt="09 细胞信号与靶向 LNP 内吞" width="100%" /></a><br/>09 细胞信号与靶向 LNP 内吞 · <a href="examples/editorial_2d/09_cell_signaling_lnp_endocytosis.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/10_crispr_enzyme_mechanism.jpg"><img src="assets/gallery/editorial_2d/10_crispr_enzyme_mechanism.jpg" alt="10 CRISPR 机理" width="100%" /></a><br/>10 CRISPR 机理 · <a href="examples/editorial_2d/10_crispr_enzyme_mechanism.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/11_supramolecular_dynamic_polymer.jpg"><img src="assets/gallery/editorial_2d/11_supramolecular_dynamic_polymer.jpg" alt="11 自修复高分子" width="100%" /></a><br/>11 自修复高分子 · <a href="examples/editorial_2d/11_supramolecular_dynamic_polymer.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/12_exciton_tadf_olpl_dynamics.jpg"><img src="assets/gallery/editorial_2d/12_exciton_tadf_olpl_dynamics.jpg" alt="12 TADF 激子动力学" width="100%" /></a><br/>12 TADF 激子动力学 · <a href="examples/editorial_2d/12_exciton_tadf_olpl_dynamics.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/13_self_driving_lab_closed_loop.jpg"><img src="assets/gallery/editorial_2d/13_self_driving_lab_closed_loop.jpg" alt="13 闭环自动化实验" width="100%" /></a><br/>13 闭环自动化实验 · <a href="examples/editorial_2d/13_self_driving_lab_closed_loop.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/14_environmental_carbon_nitrogen_cycle.jpg"><img src="assets/gallery/editorial_2d/14_environmental_carbon_nitrogen_cycle.jpg" alt="14 环境碳氮循环" width="100%" /></a><br/>14 环境碳氮循环 · <a href="examples/editorial_2d/14_environmental_carbon_nitrogen_cycle.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/editorial_2d/15_review_design_strategy_matrix.jpg"><img src="assets/gallery/editorial_2d/15_review_design_strategy_matrix.jpg" alt="15 综述设计矩阵" width="100%" /></a><br/>15 综述设计矩阵 · <a href="examples/editorial_2d/15_review_design_strategy_matrix.yaml">YAML</a></td>
</tr>
</table>

<p align="center"><a href="assets/gallery/editorial_2d/editorial_2d_gallery_preview.jpg"><img src="assets/gallery/editorial_2d/editorial_2d_gallery_preview.jpg" alt="15 张示例总览" width="96%" /></a></p>

<details>
<summary>重建这 15 张图</summary>

```powershell
.venv/Scripts/python.exe examples/editorial_2d/build_editorial_2d.py --out build/editorial_2d
```

</details>

<a id="disciplines"></a>

### 三维结构与二维面板混排

这些示例把 Cycles 渲染的器件、材料或生物结构与矢量标注、局部视图和示意曲线组合在一起。重建三维素材需要 Blender。

<table>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/01_solid_state_battery.jpg"><img src="assets/gallery/disciplines/01_solid_state_battery.jpg" alt="01 固态电池界面" width="100%" /></a><br/>01 固态电池界面 · <a href="examples/disciplines_v3/01_solid_state_battery/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg"><img src="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg" alt="02 多相催化机理" width="100%" /></a><br/>02 多相催化机理 · <a href="examples/disciplines_v3/02_heterogeneous_catalysis/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg"><img src="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg" alt="03 钙钛矿光电器件" width="100%" /></a><br/>03 钙钛矿光电器件 · <a href="examples/disciplines_v3/03_perovskite_optoelectronics/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg"><img src="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg" alt="04 生物医用 LNP 递送" width="100%" /></a><br/>04 生物医用 LNP 递送 · <a href="examples/disciplines_v3/04_biomedical_lnp_delivery/flow.yaml">YAML</a> · <a href="examples/disciplines_v3/04_biomedical_lnp_delivery/plot_lnp_kinetics.svg">SVG</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/05_environmental_membrane.jpg"><img src="assets/gallery/disciplines/05_environmental_membrane.jpg" alt="05 环境膜分离" width="100%" /></a><br/>05 环境膜分离 · <a href="examples/disciplines_v3/05_environmental_membrane/flow.yaml">YAML</a> · <a href="examples/disciplines_v3/05_environmental_membrane/plot_membrane_perf.svg">SVG</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/06_condensed_matter_crystal.jpg"><img src="assets/gallery/disciplines/06_condensed_matter_crystal.jpg" alt="06 凝聚态晶体缺陷" width="100%" /></a><br/>06 凝聚态晶体缺陷 · <a href="examples/disciplines_v3/06_condensed_matter_crystal/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/07_polymer_microcapsule.jpg"><img src="assets/gallery/disciplines/07_polymer_microcapsule.jpg" alt="07 高分子微胶囊响应释放" width="100%" /></a><br/>07 高分子微胶囊响应释放 · <a href="examples/disciplines_v3/07_polymer_microcapsule/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg"><img src="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg" alt="08 MEMS 薄膜气体传感器" width="100%" /></a><br/>08 MEMS 薄膜气体传感器 · <a href="examples/disciplines_v3/08_mems_thinfilm_sensor/flow.yaml">YAML</a> · <a href="examples/disciplines_v3/08_mems_thinfilm_sensor/plot_sensor_response.svg">SVG</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/09_electrocatalysis_co2rr_gde.jpg"><img src="assets/gallery/disciplines/09_electrocatalysis_co2rr_gde.jpg" alt="09 CO2RR 三相电极" width="100%" /></a><br/>09 CO2RR 三相电极 · <a href="examples/disciplines_v3/09_electrocatalysis_co2rr_gde/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/10_photocatalysis_heterojunction.jpg"><img src="assets/gallery/disciplines/10_photocatalysis_heterojunction.jpg" alt="10 光催化核壳异质结" width="100%" /></a><br/>10 光催化核壳异质结 · <a href="examples/disciplines_v3/10_photocatalysis_heterojunction/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/11_nanofluidic_ion_sieving.jpg"><img src="assets/gallery/disciplines/11_nanofluidic_ion_sieving.jpg" alt="11 纳流控 2D 异质膜" width="100%" /></a><br/>11 纳流控 2D 异质膜 · <a href="examples/disciplines_v3/11_nanofluidic_ion_sieving/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/12_flexible_wearable_sensor.jpg"><img src="assets/gallery/disciplines/12_flexible_wearable_sensor.jpg" alt="12 柔性可穿戴传感" width="100%" /></a><br/>12 柔性可穿戴传感 · <a href="examples/disciplines_v3/12_flexible_wearable_sensor/flow.yaml">YAML</a></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/13_targeted_nanomedicine_tme.jpg"><img src="assets/gallery/disciplines/13_targeted_nanomedicine_tme.jpg" alt="13 靶向纳米递送" width="100%" /></a><br/>13 靶向纳米递送 · <a href="examples/disciplines_v3/13_targeted_nanomedicine_tme/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/14_porous_mof_carbon_capture.jpg"><img src="assets/gallery/disciplines/14_porous_mof_carbon_capture.jpg" alt="14 多孔 MOF 碳捕集" width="100%" /></a><br/>14 多孔 MOF 碳捕集 · <a href="examples/disciplines_v3/14_porous_mof_carbon_capture/flow.yaml">YAML</a></td>
<td width="33%" align="center" valign="top"><a href="assets/gallery/disciplines/15_cvd_thermal_synthesis.jpg"><img src="assets/gallery/disciplines/15_cvd_thermal_synthesis.jpg" alt="15 高温 CVD 合成" width="100%" /></a><br/>15 高温 CVD 合成 · <a href="examples/disciplines_v3/15_cvd_thermal_synthesis/flow.yaml">YAML</a></td>
</tr>
</table>

<p align="center"><a href="assets/gallery/disciplines/disciplines_gallery_preview.jpg"><img src="assets/gallery/disciplines/disciplines_gallery_preview.jpg" alt="15 张示例总览" width="96%" /></a></p>

<details>
<summary>重建这 15 张图</summary>

```powershell
.venv/Scripts/python.exe examples/disciplines_v3/build_discipline_plots.py
.venv/Scripts/python.exe examples/disciplines_v3/render_all_disciplines.py
```

</details>

<a id="flagships"></a>

### 精确控制对象坐标的 Figure IR 示例

需要逐个指定对象坐标或添加自定义几何时，可以直接编辑 Figure IR JSON。以下两张图均通过 Nature 双栏严格审计。

<table>
<tr>
<td width="50%" align="center" valign="top">
<strong>旗舰 1 · 固态电池 LiF 界面层与迁移能垒</strong><br/>
<a href="examples/out_solid_state_battery_v2.project/qa_v2_svg_thumb.jpg">
  <img src="examples/out_solid_state_battery_v2.project/qa_v2_svg_thumb.jpg" alt="旗舰1 电池" />
</a><br/>
<sub>阶梯剖切多层结构 + 放大 LiF 界面 + 光线投射离子路径 + 原生 2D 能垒图（能垒值仅作示意对比，不代表实验或 DFT 计算结果）</sub><br/>
<a href="examples/solid_state_battery_v2.figure.json">Figure IR</a>
<a href="examples/out_solid_state_battery_v2.project/figure_editable.svg">SVG</a>
· <a href="examples/out_solid_state_battery_v2.project/figure_editable.pptx">PPTX</a>
· <a href="examples/out_solid_state_battery_v2.project/qa_v2_ppt_thumb.jpg">PPT 图</a>
</td>
<td width="50%" align="center" valign="top">
<strong>旗舰 2 · γ-CsPbI₃ 钙钛矿光伏与配位八面体</strong><br/>
<a href="examples/out_perovskite_solar_cell_v2.project/qa_v2_svg_thumb.jpg">
  <img src="examples/out_perovskite_solar_cell_v2.project/qa_v2_svg_thumb.jpg" alt="旗舰2 钙钛矿" />
</a><br/>
<sub>五层器件加 76 颗界面晶粒。Panel b 直接从 COD 4127359 CIF 算出 4 个共角 PbI₆ 八面体并绑 SHA-256。Panel c 嵌入外部 matplotlib 定性能带 SVG。</sub><br/>
<a href="examples/perovskite_solar_cell_v2.figure.json">Figure IR</a>
· <a href="examples/data/cspbi3_gamma_cod4127359.cif">COD CIF</a>
· <a href="examples/plots/perovskite_band_alignment.svg">Band SVG</a>
· <a href="examples/out_perovskite_solar_cell_v2.project/figure_editable.svg">SVG</a>
· <a href="examples/out_perovskite_solar_cell_v2.project/figure_editable.pptx">PPTX</a>
</td>
</tr>
</table>

<details>
<summary>从 Figure IR 构建并审计钙钛矿器件图</summary>

```powershell
# 完整 Figure IR 走一遍校验 → 出版级渲染 → 导出 300 DPI → Nature 双栏严格审计
.venv/Scripts/scidrawing.exe validate examples/perovskite_solar_cell_v2.figure.json
.venv/Scripts/scidrawing.exe build examples/perovskite_solar_cell_v2.figure.json --out-dir build/perovskite.project --backend auto --quality publication --samples 48
.venv/Scripts/scidrawing.exe export build/perovskite.project --formats pdf,png --dpi 300
.venv/Scripts/scidrawing.exe audit build/perovskite.project --journal nature_double --base-dir examples --strict
```

</details>

<a id="reference"></a>

## 技术参考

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
  <a href="#compatibility">运行环境</a> &nbsp;·&nbsp;
  <a href="#paper-style">风格复用</a> &nbsp;·&nbsp;
  <a href="#performance">CPU 实测</a> &nbsp;·&nbsp;
  <a href="#mcp">局部编辑与 MCP</a> &nbsp;·&nbsp;
  <a href="#structure">源码目录</a>
</p>

<a id="compatibility"></a>

### 运行环境和导出要求

| 要做的事 | 环境要求 |
| --- | --- |
| 编排图层、绘制原生二维图元、检查成图 | Python 3.10+ 和项目依赖。CLI 同时支持 `scidrawing` 与 `sci-fig`。 |
| 导出 PDF、PNG、TIFF 或在 PPTX 中放置外部 SVG | Chrome 或 Edge，可用 `SCI_FIG_CHROME_BIN` 指定浏览器路径。 |
| 重新渲染三维模型 | Blender 4.3+。内置渲染也可用 `scidrawing install-runtime bpy`。支持 CPU 渲染。 |
| 导出与核验 PPTX | 生成文件无需安装 Office。COM 自动改字、移动、保存和重开核验需要 Windows PowerPoint。 |
| 绘制化学结构 | 支持 67 种离线分子及显式 `atoms/bonds`。解析其他 SMILES 可用 `pip install -e ".[chemistry]"` 安装 RDKit。 |

请保留照片、晶体数据和实验曲线的来源。用 `data_derived` 标识有数据依据的内容，`schematic` 标识示意图，`hypothetical` 标识假设路径。自动检查不能判断机理是否成立，箭头指向、标尺和图注仍需作者核对。

<details>
<summary><strong>展开：全部 18 种模型、42 个 2D 原语、15 种版式与其他 Figure IR 样例</strong></summary>

### 18 种模型（`AssetSpec`）
- **实验装置与材料形貌（7 种）**：`beaker`、`tube_furnace`、`core_shell_particle`、`nanosheet`、`porous_sphere`、`crystal`、`interface`
- **跨学科器件与生物/膜结构（5 种）**：`layered_device`、`nanocarrier`、`cell_membrane`、`separation_membrane`、`nanorod_array`
- **原生 2D 机理图、分子与外部数据图（6 种）**：`band_diagram`、`energy_diagram`、`catalytic_cycle`、`molecule`、`schematic_scene`、`plot_svg`

### 42 个 `schematic_scene` 原生 2D 原语
- **12 个 Nature Editorial 粉彩原语**：`fade_band`、`soft_cluster`、`atomic_slab`、`circular_loupe`、`voronoi_mosaic`、`solvation_cluster`、`titled_frame`、`tensor_grid`、`pipeline_module`、`bullet_summary`、`divider_line`、`legend_bar`
- **6 个生物、材料与路径图元** · `lipid_bilayer_2d`, `lnp_cutaway_2d`, `dna_helix_2d`, `polymer_network_2d`, `band_block_2d`, `ribbon_arrow`
- **6 个渐变 2D 科学器件原语**：`tube_furnace_2d`、`electrochemical_cell_2d`、`layered_device_2d`、`porous_membrane_2d`、`core_shell_cutaway_2d`、`microfluidic_chip_2d`
- **18 个机理、分子与物理符号原语**：`molecule_inline`、`reaction_profile_mini`、`transfer_arc`、`text_callout`、`photon_wave`、`electron_arrow`、`ion_badge`、`thermal_waves`、`electric_field`、`curved_flow`、`electrode_plate`、`substrate_block`、`membrane_strip`、`vessel_2d`、`nanoparticle_2d`、`energy_level_mini`、`bracket`、`callout_pill`

### 15 种版式（`layout`）与 7 种期刊风格（`journal_style`）
- **8 种期刊多面板版式**：`hero_detail_plot`、`triptych_wide`、`hero_loupe_band`、`top_flow_bottom_plot`、`science_banner_split`、`asymmetric_right_hero`、`serpentine_2x2`、`dual_3d_wide_plot`
- **3 种通用网格版式**：`row`、`two_rows`、`quad_grid`
- **4 种自由机理与连续工艺画布**：`free_canvas`、`free_grid`、`mechanism_canvas`、`continuous_process`
- **7 种期刊风格**：`nature`、`science`、`advanced_materials`、`jacs`、`joule`、`minimal`、`editorial_card`

### 其他领域 Figure IR 样例

- **电池与固液界面**。
  - [LiF contact](examples/lif_contact.figure.json)
  - [Foil interface](examples/foil_interface.figure.json)
  - [Fe₃O₄/LiF](examples/fe3o4_lif_multiscale.figure.json)
  - [Battery (Science)](examples/solid_state_battery_science_v1.figure.json)
- **材料微纳形貌**。
  - [Magnetite@C](examples/magnetite_carbon.figure.json)
  - [Irregular aggregate cutaway](examples/aggregate_carbon.figure.json)
- **光电器件**。
  - [Perovskite QD](examples/perovskite_qd_solar_cell.figure.json)
  - [Perovskite bands](examples/perovskite_materials_v3.figure.json)
- **电催化**。
  - [Nanosheet](examples/electrocatalysis_nanosheet.figure.json)
  - [Ni–N₄ cycle](examples/catalysis_nature_v3.figure.json)
  - [3D catalysis](examples/catalysis_nature_3d_v3.figure.json)
- **生物递送**。
  - [mRNA–LNP](examples/mrna_lnp_delivery.figure.json)
  - [Targeted LNP](examples/targeted_lnp_mechanism.figure.json)

> 提醒：有几份高级样例用了外部 Python 几何扩展脚本，跑 `--allow-extensions` 之前先看一眼 [examples/extensions/](examples/extensions/) 里的源码。

</details>

<details>
<summary>两个完整 YAML 示例：单颗粒与多面板器件</summary>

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

</details>

<a id="paper-style"></a>

### 比较视角，复用论文配色

同一颗核壳粒子，从哪个角度最容易看清孔道？激活虚拟环境，跑下面第一行，打开 `build/views/contact_sheet.jpg`。四张小样共用一份结构和随机种子，只有视角不同。

```powershell
scidrawing asset explore examples/showcase_v3/03_shell.yaml --vary view --out build/views
scidrawing asset pick build/views C --quality preview --out build/shell
scidrawing asset pick build/views C --quality preview --set shell.thickness=0.18 --out build/shell
scidrawing asset history build/shell
scidrawing asset revert build/shell r001
scidrawing asset pick build/views C --quality final --out build/final --save-style build/paper_style.yaml
```

这里选了 C，又把壳厚改到 0.18。打开 `build/shell/compare_latest.jpg` 看前后差别。觉得原来的好，就用 `revert` 回到第一版。上面最后一行按原版 C 出正式图，同时保存配色、打光和材质配置。

下一张图加上 `--paper-style build/paper_style.yaml` 就能沿用整篇论文的统一风格，手写颜色自动优先保留。流程图也支持 `flow explore --vary layout|palette|lighting|finish|journal_style`，多张图可统一交给 `scidrawing paper build` 批量输出总览板。手头已有参考图时，可跑 `scidrawing analyze-ref ref.png --paper-style-out build/paper_style.yaml` 提取色板并检查色觉辨识距离。更多用法见[建模指南](docs/quick_modeling_guide.md#paper-style)。

<a id="performance"></a>

### CPU 渲染耗时

下表只覆盖七种内置模型。自定义场景的耗时取决于几何复杂度、采样数与输出分辨率。

以下为 Windows（15.9 GiB 内存、Blender `4.3.2` Cycles 纯 CPU）实测数据。原始记录见 [cpu.json](examples/showcase_v3/verification/cpu.json)：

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
- **开放画布高频微调实测（Phase 41）**：仅修改 `overlays` 文字/标注时命中底图内容寻址缓存，PNG+SVG 混排重编译由 `924.5 ms` 降至 **`67.4 ms`（13.72× 提速，SVG 字节一致）**；预览期启用常驻无头 Chrome DevTools 会话后，300 DPI 光栅预览由 `954.8 ms` 降至 **`156.8 ms`（6.09× 提速，像素均差 `0.024/255`）**，正式 PDF/TIFF 仍保持全隔离进程。
- 想在自己机器上复测，直接跑 `benchmarks/` 目录下的 `asset_performance.py`、`flow_performance.py` 和 `check_flow_pptx.ps1`。

<a id="mcp"></a>

### 局部修改、对象锁、MCP 接口与回归测试

如果图已经排得差不多，只想改某个局部、不想误碰调好的主结构，可以先把对象锁起来再打补丁（锁信息单独存在 `.locks.json` 里，不混进 IR）：

```powershell
.venv/Scripts/scidrawing.exe lock build/perovskite.project device_stack
.venv/Scripts/scidrawing.exe edit build/perovskite.project --patch patch.json --base-dir examples
.venv/Scripts/scidrawing.exe audit build/perovskite.project --journal nature_double --base-dir examples --strict
.venv/Scripts/scidrawing.exe unlock build/perovskite.project device_stack
```

- **MCP 服务（`scidrawing-mcp` / `scidrawing mcp`）**：通过 stdio 暴露 **28 个带路径沙箱的工具**（支持 `--profile core` 精简为 **8 个核心工具**），并保留 `sci-fig-mcp` 兼容别名。同时把 `Figure IR v1` Schema 和 **11 个 [Agent Skills](skills/)** 作为标准 MCP Resources 暴露出来。
- **回归测试**：在仓库根目录运行 `.venv/Scripts/python.exe tests/run_regression.py --skip-qa` 可执行全部 57 项自动回归（Phase 1–41 及专项守卫）。去掉 `--skip-qa` 会再执行 1 项真机 Chrome + PowerPoint COM QA，共 58 个阶段。

<details>
<summary><strong>展开：全部 28 个 MCP 工具与 11 个 Agent Skills 清单</strong></summary>

- **28 个 MCP 工具**：
  - 高内聚核心门面（4 个，含于 `--profile core`）：`figure_init`、`figure_compose`、`figure_sync`、`figure_deliver`。
  - 高阶建模与探索（11 个）：`asset_build`、`asset_explore`、`asset_pick`、`asset_history`、`asset_revert`。以及 `flow_build`、`flow_explore`、`flow_pick`、`flow_history`、`flow_revert`、`paper_build`。
  - 发现、体检与审稿（4 个，其中 3 个含于 `--profile core`）：`review_external_figure`、`list_models`、`inspect_render`、`critique_figure`。
  - 底层 Figure IR、锁定与导出（9 个，其中 `probe` 含于 `--profile core`）：`probe`、`validate`、`build`、`edit`、`lock`、`unlock`、`audit`、`analyze-ref`、`export`。
- **11 个 Agent Skills**：
  - 入口与审阅：`figure-grill-interview`、`sci-fig-workflow`、`figure-critique-compliance`、`publication-compliance`。
  - 领域与视觉：`reference-analysis`、`scientific-semantics`、`semantic-color-lookdev`、`typography-chem-notation`。
  - 构图与专精：`visual-narrative-composition`、`biomedical-delivery-figures`、`optoelectronic-device-figures`。

</details>

<a id="structure"></a>

### 源码与研究资料

- **绘图与合成**　[开放素材](sci_fig/backends/open_assets.py) · [底图清洗](sci_fig/backends/image_prep.py) · [一键棚拍](sci_fig/backends/mesh_shoot.py) · [自由画布](sci_fig/compositor/open_canvas.py) · [化学式与中英排版](sci_fig/compositor/chem_text.py) · [自动排版与避让](sci_fig/compositor/auto_layout.py) · [导出与极速预览](sci_fig/export/) · [成图检查](sci_fig/validation/external_review.py) · [真机字形几何门禁](sci_fig/validation/svg_bbox_guard.py)
- **轻交互与集成**　[PPTX 双向桥](sci_fig/pptx_bridge.py) · [本地预览器](sci_fig/preview_server.py) · [MCP 服务](sci_fig/mcp/server.py) · [一键接入](sci_fig/setup_mcp.py) · [Agent 技能](skills/) · [回归测试](tests/run_regression.py)
- **示例**　[原创全模态实战图](examples/open_showcase/) · [论文对照](examples/journal_benchmark_open/) · [二维图元](examples/editorial_2d/) · [跨学科混排](examples/disciplines_v3/) · [三维素材](examples/showcase_v3/)
- **论文语料**　[检索脚本](docs/research/collect_journal_figure_corpus.py)和[调研报告](docs/journal_visual_corpus_report.md)记录了 Europe PMC 中 2,500 篇开放论文的元数据与筛选范围。

## 许可与署名

- 核心代码（`sci_fig`）：[MIT License](LICENSE)。
- 可选 Blender 子进程脚本：`sci_fig/backends/_blender_worker.py`。它在独立子进程中导入 `bpy`，随 Blender 分发时兼容 GPL-3.0-or-later，详见 [pyproject.toml](pyproject.toml)。
- 论文对照图左侧的原刊图片按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 使用。转载时请保留[对应作者、论文链接、许可与改动说明](#journal-benchmarks)。
