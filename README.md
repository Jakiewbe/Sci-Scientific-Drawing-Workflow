<p align="center">
  <img src="assets/hero_banner.jpg" alt="SciDrawing 开放式科研绘图工作流与合成审计框架" width="100%" />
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
  <strong>简体中文</strong> &nbsp;|&nbsp; <a href="README_EN.md">English</a>
</p>

<p align="center">
  <a href="#open-workflow"><strong>开放四路线</strong></a> &nbsp;·&nbsp;
  <a href="#journal-benchmarks"><strong>2D/2.5D/3D 顶刊实战</strong></a> &nbsp;·&nbsp;
  <a href="#why"><strong>为什么做这个</strong></a> &nbsp;·&nbsp;
  <a href="#agent"><strong>AI Agent 协同</strong></a> &nbsp;·&nbsp;
  <a href="#quickstart"><strong>快速上手</strong></a> &nbsp;·&nbsp;
  <a href="#optional-builtins"><strong>可选积木与样板库</strong></a> &nbsp;·&nbsp;
  <a href="#performance"><strong>CPU 实测耗时</strong></a> &nbsp;·&nbsp;
  <a href="#compatibility"><strong>依赖与边界</strong></a> &nbsp;·&nbsp;
  <a href="#mcp"><strong>MCP 与回归</strong></a>
</p>

<p align="center">
  <strong>SciDrawing 是开放式科研绘图工作流、自由画布合成与独立成品审稿框架</strong>——不是封闭的模板生成器。<br/>
  自由接入外部写实底图、实物/显微照片、定制 SVG/Blender 3D 模型与科学数据，合成 <strong>100% 原生可编辑 SVG / PPTX</strong>（支持西文 + 中文双字体）；也可不写 YAML 直接用 <code>scidrawing review</code> 体检任意成品图或 PPTX。原有 18 个模型与 42 个 2D 原语保留在文末作为<strong>可选快速积木</strong>。
</p>

---

<a id="open-workflow"></a>

## 开放式四路线工作流（不绑死工具，反降级硬红线）

不同科研图适合不同画法。先看作者已有素材和要保留的科学细节，再自由选一条或混用多条路线，**永远不为了硬套内置积木把复杂写实图降级为简陋方块图**：

| 路线 | 适用场景 | 怎么配合 `SciDrawing` 使用 |
| :--- | :--- | :--- |
| **Route 1 · 写实底图 / 实物照片 + 原生排版** | 定制仪器、光学/SEM/TEM 实拍、非周期缺陷、C4D/VESTA/Blender/AI 无字 3D 主底图 | 用 `layout: free_canvas` + `model: image` / `photo`（支持 `z_index`、`crop_uv`、`clip: circle/oval/rounded`）+ 原生 `overlays`（多行文本、Times New Roman + 宋体双字体、光晕、曲线虚线箭头、圆环、标尺）输出可编辑 PPTX/SVG。 |
| **Route 2 · 外部 3D 模型与科学数据** | 已有 `.glb`/`.gltf`/`.obj`/`.stl`、真实 `.cif` 晶体或 Origin/matplotlib 纯矢量 `.svg` | 用 `mesh`、`crystal`、`plot_svg` 直接接入统一布光、自由混排与证据溯源审计。 |
| **Route 3 · 可选内置快速积木** | 常规烧杯、管式炉、核壳、层叠器件、能带/能垒/催化循环、纯 2D 粉彩机理图 | 按需调用[文末 18 模型与 42 个 2D 原语](#optional-builtins)快速起稿，不匹配时随时换回 Route 1/2。 |
| **Route 4 · 仅参考工作流与独立审稿** | 习惯在 C4D / Blender / VESTA / Illustrator / PowerPoint 自行完成全图 | 不写 YAML、不编译；只用 `figure-grill-interview` 做科学访谈与规范参考，终稿直接跑 `scidrawing review finished.pptx`（或 MCP `review_external_figure`）核查 PPI、字体、字号、拉伸变形与色盲对比。 |

<p align="center">
  <a href="examples/open_workflow_hybrid/preview.jpg">
    <img src="examples/open_workflow_hybrid/preview.jpg" alt="Phase 39 自由画布中英文混排示例" width="88%" />
  </a><br/>
  <sub><strong>自由画布混排最小示例（<code>examples/open_workflow_hybrid/flow.yaml</code>）</strong>：无字底图 + 圆形裁切照片 + Times New Roman / 宋体双字体多行卡片、曲线虚线双向箭头、重点圆环与标尺，PPTX 全文字可改（示例纹理与标尺均为模拟演示）。</sub>
</p>

```powershell
python examples/open_workflow_hybrid/generate.py
scidrawing flow build examples/open_workflow_hybrid/flow.yaml --out examples/open_workflow_hybrid/figure.project --quality final
scidrawing audit examples/open_workflow_hybrid/figure.project --journal nature_double --strict
scidrawing review examples/open_workflow_hybrid/figure.project/figure_editable.pptx --journal nature_double
```

---

<a id="journal-benchmarks"></a>

## 顶刊实战基准：2D · 2.5D · 3D 开放工作流复刻

为了验证开放式框架脱离旧模板后的真实上限，我们在 `v0.2.0-open-framework` 基线上选取 **3 篇真实开放获取（CC BY 4.0）顶刊论文的 Fig. 1**，按 2D / 2.5D / 3D 三种模态从零重绘，全部通过严格出版审计、PPTX/PNG/SVG 三端独立体检与本机 **PowerPoint 16.0 COM 实机改字/移图/保存重开验证**：

<table>
<tr>
<td width="33.3%" align="center" valign="top">
<strong>01 · 2D 纳米孔多路检测</strong><br/>
<a href="examples/journal_benchmark_open/01_2d/preview.jpg">
  <img src="examples/journal_benchmark_open/01_2d/preview.jpg" alt="2D 顶刊开放复刻：纳米孔多路检测" />
</a><br/>
<sub>对标 <em>Nat. Commun.</em> (2023) Fig. 1 · DOI <code>10.1038/s41467-023-43004-9</code><br/>
路线：<code>free_canvas</code> + 定制 SVG + 原生 overlays<br/>
实测：300.08 PPI · PPTX <strong>61 个可编辑对象</strong> · 三端 review PASS</sub><br/>
<a href="examples/journal_benchmark_open/01_2d/flow.yaml">YAML 源码</a>
</td>
<td width="33.3%" align="center" valign="top">
<strong>02 · 2.5D hBN 跨膜突触</strong><br/>
<a href="examples/journal_benchmark_open/02_25d/preview.jpg">
  <img src="examples/journal_benchmark_open/02_25d/preview.jpg" alt="2.5D 顶刊开放复刻：hBN 跨膜离子传输" />
</a><br/>
<sub>对标 <em>Sci. Adv.</em> (2024) Fig. 1 · DOI <code>10.1126/sciadv.adr1531</code><br/>
路线：等轴测 SVG + 圆形放大窗 + 能垒/电导曲线<br/>
实测：300.08 PPI · PPTX <strong>77 个可编辑对象</strong> · 三端 review PASS</sub><br/>
<a href="examples/journal_benchmark_open/02_25d/flow.yaml">YAML 源码</a>
</td>
<td width="33.3%" align="center" valign="top">
<strong>03 · 3D 有机半导体拓扑激子</strong><br/>
<a href="examples/journal_benchmark_open/03_3d/preview.jpg">
  <img src="examples/journal_benchmark_open/03_3d/preview.jpg" alt="3D 顶刊开放复刻：有机半导体激子" />
</a><br/>
<sub>对标 <em>Nat. Commun.</em> (2025) Fig. 1 · DOI <code>10.1038/s41467-025-59257-5</code><br/>
路线：定制 Blender Cycles 无字底图 + 圆窗 + 原生标注<br/>
实测：300.08 PPI · PPTX <strong>17 个可编辑对象</strong> · 三端 review PASS</sub><br/>
<a href="examples/journal_benchmark_open/03_3d/flow.yaml">YAML 源码</a>
</td>
</tr>
</table>

> 证据与版权声明：以上 3 套基准图均从零绘制/建模，未使用任何原论文像素；图中信号曲线、能垒轮廓、纹理与标尺均为视觉布局对照用的示意复现（`schematic`），不替代原作者实验数据。完整源码在 [`examples/journal_benchmark_open/`](examples/journal_benchmark_open/)。

### 新增四套全模态 Fig. 1 五格式基准（`04`–`07`）

以下四套 *Nature Communications* 基准图均为**纯代码 + 本机 Blender Cycles / Matplotlib / NumPy 从零程序化生成（零 AI 生图、零水印、离线可复现）**。每套同步交付 **SVG、PPTX、PDF、300 DPI PNG 与 600 DPI TIFF** 五种出版格式，全部通过严格审计、五格式独立体检与本机 PowerPoint 16.0 COM 改字/移图/保存重开验证（[来源、署名与复现步骤](examples/journal_benchmark_open/README.md)）：

<table>
<tr>
<td width="50%" align="center" valign="top">
<strong>04 · 多模态显微与衍射表征</strong><br/>
<a href="examples/journal_benchmark_open/04_microscopy_multimodal/preview.jpg">
  <img src="examples/journal_benchmark_open/04_microscopy_multimodal/preview.jpg" alt="04 多模态显微表征基准" />
</a><br/>
<sub>对标 <em>Nat. Commun.</em> (2023) Fig. 1 · DOI <code>10.1038/s41467-023-37115-6</code><br/>
路线：模拟原子晶界 + FFT/SAED + <code>zoom_connector</code> 双切线圆窗 + 原生渐变 <code>colorbar</code><br/>
实测：600 DPI TIFF（4323×3756）· 最低 354.30 PPI · 5/5 格式 review PASS</sub><br/>
<a href="examples/journal_benchmark_open/04_microscopy_multimodal/flow.yaml">YAML 源码</a>
</td>
<td width="50%" align="center" valign="top">
<strong>05 · 外部 GLB 网格与物理能带混排</strong><br/>
<a href="examples/journal_benchmark_open/05_mesh_cif_data_hybrid/preview.jpg">
  <img src="examples/journal_benchmark_open/05_mesh_cif_data_hybrid/preview.jpg" alt="05 外部 GLB 与定量曲线混排基准" />
</a><br/>
<sub>对标 <em>Nat. Commun.</em> (2023) Fig. 1 · DOI <code>10.1038/s41467-023-42457-2</code><br/>
路线：多材质 <code>.glb</code> 经 Cycles 渲染 + Matplotlib 矢量能带/色散锥 + 共享原生 <code>legend</code><br/>
实测：600 DPI TIFF（4323×3733）· 最低 319.88 PPI · 5/5 格式 review PASS</sub><br/>
<a href="examples/journal_benchmark_open/05_mesh_cif_data_hybrid/flow.yaml">YAML 源码</a>
</td>
</tr>
<tr>
<td width="50%" align="center" valign="top">
<strong>06 · 双语写实 3D 串联电解装置（中英文大论文范本）</strong><br/>
<a href="examples/journal_benchmark_open/06_bilingual_process_3d/preview.jpg">
  <img src="examples/journal_benchmark_open/06_bilingual_process_3d/preview.jpg" alt="06 双语写实 3D 串联电解装置基准" />
</a><br/>
<sub>对标 <em>Nat. Commun.</em> (2023) Fig. 1 · DOI <code>10.1038/s41467-023-41278-7</code><br/>
路线：定制 Blender Cycles 写实双电解槽 + 独立微距圆窗 + Times New Roman / 宋体混排<br/>
实测：600 DPI TIFF（4323×3662）· 最低 455.13 PPI · 5/5 格式 review PASS</sub><br/>
<a href="examples/journal_benchmark_open/06_bilingual_process_3d/flow.yaml">YAML 源码</a>
</td>
<td width="50%" align="center" valign="top">
<strong>07 · 高密度单细胞统计信息图</strong><br/>
<a href="examples/journal_benchmark_open/07_data_infographic_all_formats/preview.jpg">
  <img src="examples/journal_benchmark_open/07_data_infographic_all_formats/preview.jpg" alt="07 高密度定量信息图基准" />
</a><br/>
<sub>对标 <em>Nat. Commun.</em> (2022) Fig. 1 · DOI <code>10.1038/s41467-022-32283-3</code><br/>
路线：t-SNE 细胞簇 + 21 行标记矩阵 + 6 基因视图 + 堆积图 + 共享图例与双 <code>colorbar</code><br/>
实测：600 DPI TIFF（4323×4016）· 最低 319.90 PPI · 5/5 格式 review PASS</sub><br/>
<a href="examples/journal_benchmark_open/07_data_infographic_all_formats/flow.yaml">YAML 源码</a>
</td>
</tr>
</table>


<a id="hero"></a>

<p align="center">
  <img src="assets/workflow_banner.svg" alt="SciDrawing 开放工作流与可选编译闭环" width="100%" />
</p>

---

<a id="why"></a>

## 为什么做这个框架

画论文里的机理图、结构图和流程图，平时最容易卡在四个地方：自己从零手搓太费时间；直接抽文生图改不动局部、字容易糊；硬套封闭绘图模板又做不出顶刊复杂质感；拼进 PowerPoint 后成了一张死位图，改字换字体都要返工。

`SciDrawing` 把**「自由视觉创作」**和**「确定性可编辑排版与出版审计」**拆开又接通——画什么由你和最合适的工具决定，合图、活字、证据与质检由框架兜底：

| 常见卡点 | `SciDrawing` 怎么处理 | 守住的边界 |
| :--- | :--- | :--- |
| **需求说不清、路线选错反复返工** | 内置 `figure-grill-interview` 科研访谈技能，先对齐科学主张、证据边界与 Route 1–4 路线，再动手。 | 严禁为了硬套内置模板降级画面；所有外部图片、模型、CIF 与 SVG 锁在工作区沙箱内。 |
| **高质感视觉层进 PPT 改不动字** | `free_canvas` 把无字底图、圆裁实拍与原生 `overlays` 分层合成，支持西文 + 中文双字体（如 Times New Roman + 宋体）与化学上下标。 | 文字、公式、曲线箭头、圆环与标尺均为 PPTX/SVG 原生对象；改字 0 次重渲。 |
| **手头已有成品图/PPT 缺把关工具** | 提供零 YAML 独立的 `scidrawing review`（MCP `review_external_figure`），直接体检任意外部 PNG/JPG/SVG/PPTX。 | 自动检出有效 PPI < 300、字号过小、字体混用、图片拉伸变形、色盲冲突与整页死位图风险。 |
| **示意图和真实数据混着标** | 实拍/显微图与真实 CIF 可标 `data_derived` 并绑 SHA-256；AI/3D 渲染底图上限 `schematic`，推测路径虚线标 `hypothetical`。 | 不允许模拟底图冒充实验数据，也不允许候选空位静默篡改原始 CIF。 |

---

<a id="agent"></a>

## 用 AI Agent 自由协同出图与独立审稿（推荐用法）

接入 `scidrawing-mcp` 后，把想法、现有素材（照片、底图、CIF、Origin SVG 或已有 PPTX）直接交给 Claude Code、Codex、Cursor 或其他支持 stdio MCP 的 AI Agent。它会按最合适的路线自由协同，开放素材和人工绘制路线无需强行套用内置模板：

已有成品可直接走**示例 B**；需要新构图时，可按需组合以下步骤：

1. **科研访谈与路线选择（`figure-grill-interview`）**：最多追问 5 个高信息量问题，盘点已有外部素材，在 Route 1–4 中选定路线并锁定 `Figure Brief`。
2. **自由合成或按需取用积木**：调用 `list_models` 查看开放资产入口（`image`/`photo`/`mesh`/`plot_svg`/`crystal`）与可选内置积木，用 `flow_build` / `flow_explore` 合成初稿。
3. **双底色体检与独立审稿**：用 `inspect_render`、`critique_figure` 或零 YAML 的 `review_external_figure` 检查有效 PPI、字体、字号、色盲（CVD）与碰撞。
4. **无损局部微调与整篇复用**：改文字/箭头 0 次 3D 重渲，确认后可导出 `paper_style.yaml` 供整篇论文复用统一风格。

### 第一步：给 AI Agent 配上 MCP

把下面这段配置加进你的 MCP 客户端（将 `<your-workspace>` 换成论文项目目录）：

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

### 按已有素材选一条路线

**示例 A · 写实底图、实物照与原生可编辑 PPTX（Route 1）**

> 用我提供的无字渲染图铺底，把两张实物照裁成圆窗，保留原图和来源。按 Nature 双栏排版，西文用 Times New Roman，中文用宋体。把多行说明、化学上下标、虚线曲线箭头与比例尺做成可编辑对象。没有标定信息时先留空标尺。请交付 SVG、PPTX、PDF 和 300 DPI PNG。

**示例 B · 独立体检已有成品（Route 4，零 YAML）**

> 直接用 `review_external_figure` 检查我的 finished.pptx 和 figure.png。按 183 mm 双栏报告图片有效 PPI、字体、最小字号、拉伸与整页位图风险。标明哪些检查需要目视确认，保留原文件。

```powershell
scidrawing review finished.pptx --journal thesis_a4 --out review.json
scidrawing review figure.png --target-width-mm 183 --board comparison.jpg
```

以下两条是按需使用的**可选内置积木路线（Route 3）**：

**示例 C · 纯 2D 顶刊机理图（免装 Blender，输出零位图 SVG + PPTX）**

```text
请先读取 sci-fig://skills/figure-grill-interview，用最多 5 轮简短问题和我对齐需求，再调用 scidrawing MCP 出图。
我要画一张 Nature 双栏风格的纯 2D 锂金属电池 SEI 机理对比图：
- 左框 Without additive：EC/FEC/DMC 溶剂化壳 + 疏松易碎 SEI（PEO / LiF / Li2CO3，标出 Slow Li+ 慢路径）。
- 右框 With additives：NO3-/FEC/3SF 溶剂化壳 + 致密坚固 SEI（Li3N / LiF / Li2O，标出 Fast Li+ 快路径）。
- 全图均为示意性主张，纯白底粉彩风格，导出原生可编辑 SVG 和 PPTX，并通过 critique_figure 零告警检查。
```

**示例 D · 3D 器件 + CIF 晶格 + 2D 能带混排图**

```text
请先按 figure-grill-interview 和我确认信息，再调用 scidrawing MCP 生成一张 Advanced Materials 风格的多面板图：
- 左侧 3D 阶梯剖切钙钛矿太阳能电池（ITO / CsPbI3 / Au）并带自动避让引线；
- 中间圆形放大镜拉出本地 data/cspbi3.cif 的真实 PbI6 配位八面体；
- 右侧配原生 2D 能带对齐图，最后执行 inspect_render 和 critique_figure 并保存 paper_style.yaml。
```

<details>
<summary><strong>展开看一次真实的 <code>/grill-me</code> 访谈对齐长什么样</strong></summary>

- **Agent 追问 1（科学主张）**：这张图最核心的对比结论是一句话什么？哪些信息必须放进图里，哪些放到图注？
- **Agent 追问 2（素材与路线）**：手头有没有真实照片、SEM/TEM、VESTA/C4D 渲染底图、`.glb`/`.cif` 或 Origin SVG？更适合 Route 1 自由混排、Route 2 外部数据、Route 3 内置积木，还是 Route 4 仅审稿？
- **Agent 追问 3（证据分级）**：哪些属于真实数据（`data_derived`），哪些是示意图（`schematic`），是否有虚线标注的推测路径（`hypothetical`）？
- **Agent 追问 4（期刊、版宽与字体）**：目标期刊或学位论文版宽是多少（如 Nature 双栏 183 mm / A4 论文 150 mm）？是否需要西文 Times New Roman + 中文宋体双字体？
- **Agent 追问 5（交付与复核）**：需要哪些交付件（可编辑 PPTX / SVG / 300 DPI PNG / PDF），以及是否沿用已有 `paper_style.yaml`？

回答完这几句，Agent 锁定 `Figure Brief`，按选定路线推进构图、体检、审稿和导出。

</details>

---

<a id="quickstart"></a>

## 快速上手（命令行与短 YAML）

> 想照着一步步跑通第一张图，直接看 [中文三分钟入门指南（docs/quick_modeling_guide.md）](docs/quick_modeling_guide.md)。

### 装环境

- **纯 2D 矢量绘图**：只需要 Python `3.10+`（本机在 Windows + CPython `3.12` 全量验证），**无需安装 Blender**。如需支持任意外部 SMILES，可选装 `pip install -e ".[chemistry]"`（RDKit）；不装也内置了 67 种常见分子与显式 `atoms/bonds` 输入。
- **3D Cycles 渲染**：需 Blender `4.3+` 或运行 `scidrawing install-runtime bpy`，纯 CPU 笔记本即可运行。
- **浏览器与 Office**：导 PDF、300–600 DPI PNG 以及在 PPTX 里插外部矢量图需要本机装有 Chrome 或 Edge。生成 `.pptx` 文件本身**不需要装 PowerPoint**。

```powershell
# 1. 建虚拟环境并装好锁定版本依赖
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
.venv/Scripts/python.exe -m pip install -e . --no-deps

# 2. 检查本机 Python / Blender / Chrome / PowerPoint 运行状态
.venv/Scripts/scidrawing.exe probe
# 需要 3D 渲染但没装 Blender 时，可单独装隔离版 bpy：
# .venv/Scripts/scidrawing.exe install-runtime bpy
```

> CLI 同时保留 `sci-fig` 与 `sci-fig-mcp` 兼容别名，Python 内部包名保持 `sci_fig`。

### 平时怎么用

```powershell
# 1. 开放自由画布：无字底图 + 圆形照片 + 中英文原生可编辑 PPTX/SVG（免 Blender）
.venv/Scripts/scidrawing.exe flow build examples/open_workflow_hybrid/flow.yaml --out build/open_hybrid --quality final

# 2. 独立成品体检：不写 YAML、不编译，直接审阅任意外部 PPTX / PNG / SVG
.venv/Scripts/scidrawing.exe review build/open_hybrid/figure_editable.pptx --journal nature_double

# 3. 可选纯 2D 内置积木：直接编译单套顶刊机理图（免 Blender，输出零位图 SVG / PPTX）
.venv/Scripts/scidrawing.exe flow build examples/editorial_2d/02_battery_sei_solvation_loupe.yaml --out build/sei_2d --quality final

# 2. 3D 单素材：先渲一颗 1/4 剖切多孔核壳颗粒（512×512 透明 PNG，热态 1.66 秒）
.venv/Scripts/scidrawing.exe asset build examples/showcase_v3/03_shell.yaml --out build/particle

# 3. 局部调参：命令行直接加厚碳壳、转视角并出 1024×1024 正式透明图
.venv/Scripts/scidrawing.exe asset build examples/showcase_v3/03_shell.yaml --out build/particle --set shell.thickness=0.16 --set azimuth=33 --quality final

# 4. 3D 多步流程：只改第 2 步气氛文字（4 个 3D 场景全部命中缓存，零重渲）
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --quality final
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --set "2.condition=Ar / H₂" --quality final

# 5. 整篇论文多图统一风格：按 paper.yaml 一次构建多张图并生成总览板
# .venv/Scripts/scidrawing.exe paper build paper.yaml --out build/paper --quality final

# 6. 重跑 15 学科完整 3D/2D 混排大图：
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

这里选了 C，又把壳厚改到 0.18。打开 `build/shell/compare_latest.jpg` 看前后差别。觉得原来的好，就用 `revert` 回到第一版。上面最后一行按原版 C 出正式图，同时保存配色、打光和材质配置。

下一张图加上 `--paper-style build/paper_style.yaml` 就能沿用整篇论文的统一风格，手写颜色自动优先保留。流程图也支持 `flow explore --vary layout|palette|lighting|finish|journal_style`，多张图可统一交给 `scidrawing paper build` 批量输出总览板。手头已有参考图时，可跑 `scidrawing analyze-ref ref.png --paper-style-out build/paper_style.yaml` 提取色板并检查色觉辨识距离。更多用法见[建模指南](docs/quick_modeling_guide.md#paper-style)。

---

---

<a id="capabilities"></a>

## 核心能力总览

1. **开放资产接入 + `free_canvas` 自由分层画布**。[`open_assets.py`](sci_fig/backends/open_assets.py) 与 [`open_canvas.py`](sci_fig/compositor/open_canvas.py) 原生接入 PNG/JPG/TIFF/WebP（`image`/`photo`，支持 `crop_uv` 无损局裁、`clip: circle/oval/rounded`）、外部 3D 网格（`.glb`/`.gltf`/`.obj`/`.stl`）、CIF 晶体与外部纯矢量 `plot_svg`，按 `z_index` 自由叠放，并支持多行文本、半透明圆角框、文字光晕、曲线虚线双向箭头、圆环与标尺覆盖层。
2. **零 YAML 独立成品审稿（`scidrawing review` / `review_external_figure`）**。[`external_review.py`](sci_fig/validation/external_review.py) 直接对任意外部 PNG/JPG/TIFF/SVG/PPTX 检查有效 PPI、字体一致性、最小字号、图片拉伸变形、CVD 色盲区分度与整页死位图风险。
3. **中英文双字体原生化学排版**。支持 13 种出版字体及西文 + 东亚双字体绑定（如 `Times New Roman` + `SimSun`），自动输出 SVG `<tspan>` 与 PPTX 原生 `<a:latin>`/`<a:ea>` 上下标。
4. **可选内置快速积木（18 模型 + 42 个原生 2D 原语 + 67 种离线分子）**。覆盖常见实验装置、材料形貌、生物器件、能带/能垒/催化循环与 Nature Editorial 2D 原语，可与外部资产在同一画布里自由混排。
5. **15 种版式 × 7 种期刊风格 × 6 套论文品味预设**。含 `free_canvas`、`free_grid`、`mechanism_canvas`、`continuous_process` 与 8 种期刊多面板版式，输出目录自带 SHA-256 资产缓存与复现包。
6. **Agent 生态开箱即用**。仓里自带 **11 个 [Agent Skills](skills/)** 和 **24 个 [`scidrawing-mcp`](sci_fig/mcp/server.py) 工具**，覆盖访谈、合成、双底色体检、出版审计与外部成品审稿。

---

<a id="optional-builtins"></a>

## 可选内置快速积木与样板库（按需选用，非强制）

> 下方保留了仓库沉淀的全部 **15 套纯 2D 原生矢量样板**、**15 套 3D/2D 期刊多面板样板**、**基础透明素材**与 **完整 IR 旗舰图**。它们既是可直接复用的快速积木参考，也是 45 套回归测试的视觉验证基准——**绝非强制模板**，遇到复杂定制场景请优先使用上方的开放四路线。

<a id="editorial-2d"></a>

### 纯 2D 顶刊原生矢量积木样板（免 Blender · 0 位图）

面向常见的顶刊纯 2D 机理图、界面对比图和 AI4Science 架构图，`SciDrawing` 内置了 **42 个原生 2D 矢量原语**（含 12 个 Nature Editorial 粉彩原语）。同时自带 **67 种离线化学分子**（无需 RDKit 即可画骨骼式与球棍式，装上 RDKit 支持任意 SMILES）以及 **4 套校准顶刊粉彩色板**（`nature`、`jacs`、`joule`、`advanced_materials`）。

下面 15 套样板直接入仓在 [`examples/editorial_2d/`](examples/editorial_2d/)，**不装 Blender 也能 1 秒出图**。全部通过 `nature_double` 严格审查（`0 errors / 0 warnings`），SVG `0` 个 `<image>`、PPTX `0` 个 `<a:blip>`。在 PowerPoint 里可逐个拖改原子、晶粒、箭头和文字，点图片看大图：

### Phase 37 视觉升级

本轮升级覆盖 15 套纯 2D 样板和 15 套 3D/2D 混排样板。纯 2D 新增原生径向渐变、真实 Voronoi 晶界路径、双键环内偏移、LNP/DNA/聚合物/能带/膜层原语。混排样板新增 `journal_studio` CPU Cycles 影棚光、透明底柔和接触阴影、宽幅面板取景和示意外部 SVG 图表。可用下面的命令重建样板库：

```powershell
.venv\Scripts\python.exe examples\editorial_2d\build_editorial_2d.py --out build\editorial_2d
.venv\Scripts\python.exe examples\disciplines_v3\build_discipline_plots.py
.venv\Scripts\python.exe examples\disciplines_v3\render_all_disciplines.py
```

`tests/test_phase37_visual_upgrade.py` 检查双端原生渐变、6 个新增原语、Voronoi 路径连通和 `journal_studio` 配置。完整回归入口会运行 Phase 1–40 的 45 个自动套件，并可追加宿主 Chrome/PowerPoint QA。

### SVG 打开兼容修复

之前部分浏览器、Illustrator 和 Office 版本打开导出的 SVG 时会出现空白画布或外部矢量图丢失。现在编译器在根节点声明 `xmlns:xlink`，图片引用统一写为兼容的 `xlink:href`，外部 SVG 清洗器也会把旧式 `href` 自动转换为 `xlink:href`。这样生成的文件既能独立打开，也能在合成 SVG、Chrome 和 PowerPoint 导出链路中继续解析。纯 2D 图仍保持原生矢量，不会因此引入位图。

<table>
<tr>
<td width="33.3%" align="center" valign="top">
<strong>01 · 电催化挑战对比（Nature 风格）</strong><br/>
<a href="assets/gallery/editorial_2d/01_catalysis_editorial.jpg">
  <img src="assets/gallery/editorial_2d/01_catalysis_editorial.jpg" alt="电催化对比" />
</a><br/>
<sub>原子层板 + 分子反应式 + 柔和渐隐对比带 + 底部元素图例</sub><br/>
<a href="examples/editorial_2d/01_catalysis_challenges_vs_this_work.yaml">YAML 源码</a>
</td>
<td width="33.3%" align="center" valign="top">
<strong>02 · 电池 SEI 与溶剂化放大镜（Nature 风格）</strong><br/>
<a href="assets/gallery/editorial_2d/02_battery_sei_editorial.jpg">
  <img src="assets/gallery/editorial_2d/02_battery_sei_editorial.jpg" alt="电池 SEI 对比" />
</a><br/>
<sub>标题框对照 + 径向溶剂化团簇 + 圆形放大镜切线 + 多晶粒拼嵌与快/慢路径</sub><br/>
<a href="examples/editorial_2d/02_battery_sei_solvation_loupe.yaml">YAML 源码</a>
</td>
<td width="33.3%" align="center" valign="top">
<strong>03 · AI4Science 多模态流程（Nature 风格）</strong><br/>
<a href="assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg">
  <img src="assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg" alt="AI4Science 流程" />
</a><br/>
<sub>多模态特征张量网格 + 正交连线 + 模块容器与预测头</sub><br/>
<a href="examples/editorial_2d/03_ai4sci_multimodal_pipeline.yaml">YAML 源码</a>
</td>
</tr>
</table>

<p align="center">
  <strong>09 · 细胞信号与靶向 LNP 内吞（Phase 37 重点图）</strong><br/>
  <a href="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg">
    <img src="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg" alt="细胞信号与靶向 LNP 内吞" width="96%" />
  </a>
</p>

**2D-09 当前图（可直接打开原图）**

![2D-09 细胞信号与靶向 LNP 内吞](assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg)

<p align="center">
  <img src="assets/gallery/editorial_2d/editorial_2d_gallery_preview.jpg"
       alt="15 套纯 2D 样板" width="96%" />
</p>

### 全部 15 张最新纯 2D 图

<table>
<tr>
<td width="33%"><img src="assets/gallery/editorial_2d/01_catalysis_editorial.jpg" alt="01 电催化挑战对比" /></td>
<td width="33%"><img src="assets/gallery/editorial_2d/02_battery_sei_editorial.jpg" alt="02 电池 SEI 与溶剂化" /></td>
<td width="33%"><img src="assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg" alt="03 AI4Science 多模态流程" /></td>
</tr>
<tr>
<td><img src="assets/gallery/editorial_2d/04_photoredox_dual_catalysis.jpg" alt="04 光氧化还原双循环" /></td>
<td><img src="assets/gallery/editorial_2d/05_sac_co2rr_tandem_pathway.jpg" alt="05 单原子 CO2RR 串联" /></td>
<td><img src="assets/gallery/editorial_2d/06_aqueous_zn_battery_solvation.jpg" alt="06 水系锌电池溶剂化" /></td>
</tr>
<tr>
<td><img src="assets/gallery/editorial_2d/07_perovskite_interface_passivation.jpg" alt="07 钙钛矿界面钝化" /></td>
<td><img src="assets/gallery/editorial_2d/08_biomimetic_cof_membrane_transport.jpg" alt="08 COF 膜离子筛分" /></td>
<td><img src="assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg" alt="09 细胞信号与靶向 LNP 内吞" /></td>
</tr>
<tr>
<td><img src="assets/gallery/editorial_2d/10_crispr_enzyme_mechanism.jpg" alt="10 CRISPR 机理" /></td>
<td><img src="assets/gallery/editorial_2d/11_supramolecular_dynamic_polymer.jpg" alt="11 自修复高分子" /></td>
<td><img src="assets/gallery/editorial_2d/12_exciton_tadf_olpl_dynamics.jpg" alt="12 TADF 激子动力学" /></td>
</tr>
<tr>
<td><img src="assets/gallery/editorial_2d/13_self_driving_lab_closed_loop.jpg" alt="13 闭环自动化实验" /></td>
<td><img src="assets/gallery/editorial_2d/14_environmental_carbon_nitrogen_cycle.jpg" alt="14 环境碳氮循环" /></td>
<td><img src="assets/gallery/editorial_2d/15_review_design_strategy_matrix.jpg" alt="15 综述设计矩阵" /></td>
</tr>
</table>

<details>
<summary><strong>展开：全部 15 套纯 2D 样板预览与 YAML 源码清单（01–15）</strong></summary>

| 编号 | 主题 | 实机预览 | YAML 源码 |
| :--- | :--- | :--- | :--- |
| 01 | 电催化挑战对比 | [JPG](assets/gallery/editorial_2d/01_catalysis_editorial.jpg)。 | [YAML](examples/editorial_2d/01_catalysis_challenges_vs_this_work.yaml) |
| 02 | 电池 SEI 放大镜 | [JPG](assets/gallery/editorial_2d/02_battery_sei_editorial.jpg)。 | [YAML](examples/editorial_2d/02_battery_sei_solvation_loupe.yaml) |
| 03 | AI4Science 流程 | [JPG](assets/gallery/editorial_2d/03_ai4sci_pipeline_editorial.jpg)。 | [YAML](examples/editorial_2d/03_ai4sci_multimodal_pipeline.yaml) |
| 04 | 光氧化还原双循环 | [JPG](assets/gallery/editorial_2d/04_photoredox_dual_catalysis.jpg)。 | [YAML](examples/editorial_2d/04_photoredox_dual_catalysis.yaml) |
| 05 | 单原子 CO₂RR 串联 | [JPG](assets/gallery/editorial_2d/05_sac_co2rr_tandem_pathway.jpg)。 | [YAML](examples/editorial_2d/05_sac_co2rr_tandem_pathway.yaml) |
| 06 | 水系锌电池溶剂化 | [JPG](assets/gallery/editorial_2d/06_aqueous_zn_battery_solvation.jpg)。 | [YAML](examples/editorial_2d/06_aqueous_zn_battery_solvation.yaml) |
| 07 | 钙钛矿界面钝化 | [JPG](assets/gallery/editorial_2d/07_perovskite_interface_passivation.jpg)。 | [YAML](examples/editorial_2d/07_perovskite_interface_passivation.yaml) |
| 08 | COF 膜离子筛分 | [JPG](assets/gallery/editorial_2d/08_biomimetic_cof_membrane_transport.jpg)。 | [YAML](examples/editorial_2d/08_biomimetic_cof_membrane_transport.yaml) |
| 09 | 细胞 LNP 内吞 | [JPG](assets/gallery/editorial_2d/09_cell_signaling_lnp_endocytosis.jpg)。 | [YAML](examples/editorial_2d/09_cell_signaling_lnp_endocytosis.yaml) |
| 10 | CRISPR 机理 | [JPG](assets/gallery/editorial_2d/10_crispr_enzyme_mechanism.jpg)。 | [YAML](examples/editorial_2d/10_crispr_enzyme_mechanism.yaml) |
| 11 | 自修复高分子 | [JPG](assets/gallery/editorial_2d/11_supramolecular_dynamic_polymer.jpg)。 | [YAML](examples/editorial_2d/11_supramolecular_dynamic_polymer.yaml) |
| 12 | TADF 激子动力学 | [JPG](assets/gallery/editorial_2d/12_exciton_tadf_olpl_dynamics.jpg)。 | [YAML](examples/editorial_2d/12_exciton_tadf_olpl_dynamics.yaml) |
| 13 | 闭环自动化实验 | [JPG](assets/gallery/editorial_2d/13_self_driving_lab_closed_loop.jpg)。 | [YAML](examples/editorial_2d/13_self_driving_lab_closed_loop.yaml) |
| 14 | 环境碳氮循环 | [JPG](assets/gallery/editorial_2d/14_environmental_carbon_nitrogen_cycle.jpg)。 | [YAML](examples/editorial_2d/14_environmental_carbon_nitrogen_cycle.yaml) |
| 15 | 综述设计矩阵 | [JPG](assets/gallery/editorial_2d/15_review_design_strategy_matrix.jpg)。 | [YAML](examples/editorial_2d/15_review_design_strategy_matrix.yaml) |

</details>

```powershell
# 无需 Blender，一键在本机重出全部 15 套纯 2D 顶刊样板（SVG + PPTX + critique_figure 校验）
.venv/Scripts/python.exe examples/editorial_2d/build_editorial_2d.py --out build/editorial_2d
```

---

---

<a id="disciplines"></a>

## 15 套 3D/2D 期刊多面板样板（可选预设库）

<p align="center">
  <img src="assets/gallery/disciplines/disciplines_gallery_preview.jpg"
       alt="15 套样板总览" width="96%" />
</p>

<p align="center">
  <sub><strong>15 套 3D/2D 期刊多面板实机总览</strong>：覆盖理、工、化、材、生、医、信息与环境能源，全部经本机 Cycles CPU 实渲与 PowerPoint 核验。</sub>
</p>

原有 8 张图全是用十几到二十几行的 `flow.yaml`，在本机 Blender 4.3.2 Cycles（纯 CPU）直接渲出来的。每组都逐张肉眼验过图，并拿本机桌面版 Windows PowerPoint 跑完「打开 → 挪图 → 改字 → 另存重开」测试，原有 8/8 全部通过且原文件一字节未改。点图片看大图。

> 说明：为了不把几百 MB 的渲染缓存塞进 Git，每组目录里的 `assets/`、`assets_standalone/`、PDF、PPTX 和高分辨率 PNG 均在 `.gitignore` 中排除。仓库只保留 `flow.yaml`、源矢量图 `plot_*.svg` 和紧凑预览图，跑上面的命令即可原样重出。

<table>
<tr>
<td width="50%" align="center">
<strong>01 · 固态电池界面（Nature Energy 风格）</strong><br/>
<a href="assets/gallery/disciplines/01_solid_state_battery.jpg">
  <img src="assets/gallery/disciplines/01_solid_state_battery.jpg" alt="01 固态电池" />
</a><br/>
<code>hero_detail_plot</code> · <code>nature</code><br/>
左侧多层阶梯剖切，右侧 LiF 固液界面迁移 + 原生迁移能垒台阶<br/>
<a href="examples/disciplines_v3/01_solid_state_battery/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>02 · 多相催化机理（Nature Catalysis 风格）</strong><br/>
<a href="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg">
  <img src="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg" alt="02 多相催化" />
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
  <img src="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg" alt="03 钙钛矿器件" />
</a><br/>
<code>hero_loupe_band</code> · <code>advanced_materials</code><br/>
五层太阳能电池 + 圆形放大镜拉出 COD 4127359 八面体 + 原生能带对齐<br/>
<a href="examples/disciplines_v3/03_perovskite_optoelectronics/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>04 · 生物医用 LNP 递送（Nature Biomed. Eng. / Cell 风格）</strong><br/>
<a href="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg">
  <img src="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg" alt="04 LNP 递送" />
</a><br/>
<code>top_flow_bottom_plot</code> · <code>editorial_card</code><br/>
上方靶向 LNP 与细胞膜内吞凹坑，下方整行排入外部矢量动力学曲线<br/>
<a href="examples/disciplines_v3/04_biomedical_lnp_delivery/flow.yaml">flow.yaml</a>
· <a href="examples/disciplines_v3/04_biomedical_lnp_delivery/plot_lnp_kinetics.svg">SVG</a>
</td>
</tr>
<tr>
<td width="50%" align="center">
<strong>05 · 环境膜分离（Science Advances 风格）</strong><br/>
<a href="assets/gallery/disciplines/05_environmental_membrane.jpg">
  <img src="assets/gallery/disciplines/05_environmental_membrane.jpg" alt="05 环境膜分离" />
</a><br/>
<code>science_banner_split</code> · <code>science</code><br/>
顶部通栏 3D SDF 蜂窝纳米孔分离膜，下方左筛分路径 + 右截留率柱图<br/>
<a href="examples/disciplines_v3/05_environmental_membrane/flow.yaml">flow.yaml</a>
· <a href="examples/disciplines_v3/05_environmental_membrane/plot_membrane_perf.svg">SVG</a>
</td>
<td width="50%" align="center">
<strong>06 · 凝聚态晶体缺陷（Nature Physics / PRL 风格）</strong><br/>
<a href="assets/gallery/disciplines/06_condensed_matter_crystal.jpg">
  <img src="assets/gallery/disciplines/06_condensed_matter_crystal.jpg" alt="06 晶体缺陷" />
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
  <img src="assets/gallery/disciplines/07_polymer_microcapsule.jpg" alt="07 高分子微囊" />
</a><br/>
<code>serpentine_2x2</code> · <code>editorial_card</code><br/>
四步蛇形折返排布：烧杯乳化 → 载药微囊 → 刺激破壳 → 药物扩散<br/>
<a href="examples/disciplines_v3/07_polymer_microcapsule/flow.yaml">flow.yaml</a>
</td>
<td width="50%" align="center">
<strong>08 · MEMS 薄膜气体传感器（Nature Electronics 风格）</strong><br/>
<a href="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg">
  <img src="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg" alt="08 薄膜传感器" />
</a><br/>
<code>dual_3d_wide_plot</code> · <code>nature</code><br/>
上方双 3D 视图（纳米棒传感阵列 + 薄膜器件），下方宽幅脉冲响应曲线<br/>
<a href="examples/disciplines_v3/08_mems_thinfilm_sensor/flow.yaml">flow.yaml</a>
· <a href="examples/disciplines_v3/08_mems_thinfilm_sensor/plot_sensor_response.svg">SVG</a>
</td>
</tr>
</table>

### 全部 15 张最新 3D/2D 混排图

<table>
<tr>
<td width="33%"><img src="assets/gallery/disciplines/01_solid_state_battery.jpg" alt="01 固态电池界面" /></td>
<td width="33%"><img src="assets/gallery/disciplines/02_heterogeneous_catalysis.jpg" alt="02 多相催化机理" /></td>
<td width="33%"><img src="assets/gallery/disciplines/03_perovskite_optoelectronics.jpg" alt="03 钙钛矿光电器件" /></td>
</tr>
<tr>
<td><img src="assets/gallery/disciplines/04_biomedical_lnp_delivery.jpg" alt="04 生物医用 LNP 递送" /></td>
<td><img src="assets/gallery/disciplines/05_environmental_membrane.jpg" alt="05 环境膜分离" /></td>
<td><img src="assets/gallery/disciplines/06_condensed_matter_crystal.jpg" alt="06 凝聚态晶体缺陷" /></td>
</tr>
<tr>
<td><img src="assets/gallery/disciplines/07_polymer_microcapsule.jpg" alt="07 高分子微胶囊响应释放" /></td>
<td><img src="assets/gallery/disciplines/08_mems_thinfilm_sensor.jpg" alt="08 MEMS 薄膜气体传感器" /></td>
<td><img src="assets/gallery/disciplines/09_electrocatalysis_co2rr_gde.jpg" alt="09 CO2RR 三相电极" /></td>
</tr>
<tr>
<td><img src="assets/gallery/disciplines/10_photocatalysis_heterojunction.jpg" alt="10 光催化核壳异质结" /></td>
<td><img src="assets/gallery/disciplines/11_nanofluidic_ion_sieving.jpg" alt="11 纳流控 2D 异质膜" /></td>
<td><img src="assets/gallery/disciplines/12_flexible_wearable_sensor.jpg" alt="12 柔性可穿戴传感" /></td>
</tr>
<tr>
<td><img src="assets/gallery/disciplines/13_targeted_nanomedicine_tme.jpg" alt="13 靶向纳米递送" /></td>
<td><img src="assets/gallery/disciplines/14_porous_mof_carbon_capture.jpg" alt="14 多孔 MOF 碳捕集" /></td>
<td><img src="assets/gallery/disciplines/15_cvd_thermal_synthesis.jpg" alt="15 高温 CVD 合成" /></td>
</tr>
</table>

<details>
<summary><strong>展开：新增 7 套 3D/混排学科实机成图（09–15）</strong></summary>

| 编号 | 学科与主题 | 实机预览 | 源配置 |
| :--- | :--- | :--- | :--- |
| 09 | CO₂RR 三相电极 | [JPG](assets/gallery/disciplines/09_electrocatalysis_co2rr_gde.jpg)。 | [YAML](examples/disciplines_v3/09_electrocatalysis_co2rr_gde/flow.yaml) |
| 10 | 光催化核壳异质结 | [JPG](assets/gallery/disciplines/10_photocatalysis_heterojunction.jpg)。 | [YAML](examples/disciplines_v3/10_photocatalysis_heterojunction/flow.yaml) |
| 11 | 纳流控 2D 异质膜 | [JPG](assets/gallery/disciplines/11_nanofluidic_ion_sieving.jpg)。 | [YAML](examples/disciplines_v3/11_nanofluidic_ion_sieving/flow.yaml) |
| 12 | 柔性可穿戴传感 | [JPG](assets/gallery/disciplines/12_flexible_wearable_sensor.jpg)。 | [YAML](examples/disciplines_v3/12_flexible_wearable_sensor/flow.yaml) |
| 13 | 靶向纳米递送 | [JPG](assets/gallery/disciplines/13_targeted_nanomedicine_tme.jpg)。 | [YAML](examples/disciplines_v3/13_targeted_nanomedicine_tme/flow.yaml) |
| 14 | 多孔 MOF 碳捕集 | [JPG](assets/gallery/disciplines/14_porous_mof_carbon_capture.jpg)。 | [YAML](examples/disciplines_v3/14_porous_mof_carbon_capture/flow.yaml) |
| 15 | 高温 CVD 合成 | [JPG](assets/gallery/disciplines/15_cvd_thermal_synthesis.jpg)。 | [YAML](examples/disciplines_v3/15_cvd_thermal_synthesis/flow.yaml) |

</details>

---

<a id="showcase"></a>

## 七大基础透明素材与五种风格

不想排整张大图、只想单出透明 PNG 拖进 PPT 拼版时，直接用 `asset build`。下面这组放了材料和化学最常用的 7 个基础模型，外加一套四步制备流程图。每张图的视觉检查和文件哈希记在 [实测报告](examples/showcase_v3/README.md) 里。

<p align="center">
  <img src="examples/showcase_v3/gallery_preview.jpg" alt="七大基础透明素材与四步制备流程图" width="96%" />
</p>
<p align="center">
  <sub><strong>7 个独立透明素材与四步流程图</strong>。</sub>
  <sub><a href="examples/showcase_v3/">源 YAML</a>。</sub>
  <sub><a href="examples/showcase_v3/flow.yaml">flow.yaml</a>。</sub>
  <sub><a href="examples/showcase_v3/build_gallery.py">重跑脚本</a>。</sub>
</p>

<p align="center">
  <img src="examples/showcase_v3/styles_preview.jpg" alt="五种风格对比" width="92%" />
</p>
<p align="center">
  <sub><strong>同一份核壳配置只换 <code>style</code> 的五种效果</strong>。</sub>
  <sub>依次为 flat、scientific_2.5d、soft_3d、realistic_3d、cover。</sub>
</p>

---

<a id="flagships"></a>

## 完整 Figure IR 旗舰样例（过 Nature 双栏严格审计）

短 YAML 省事，需要手控每个节点坐标或执行 `scidrawing audit --journal nature_double --strict` 零警告严格检查时，可以直接写完整 `Figure IR v1.1.0` JSON。下面两张是过完严格审计的完整样例：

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

```powershell
# 完整 Figure IR 走一遍校验 → 出版级渲染 → 导出 300 DPI → Nature 双栏严格审计
.venv/Scripts/scidrawing.exe validate examples/perovskite_solar_cell_v2.figure.json
.venv/Scripts/scidrawing.exe build examples/perovskite_solar_cell_v2.figure.json --out-dir build/perovskite.project --backend auto --quality publication --samples 48
.venv/Scripts/scidrawing.exe export build/perovskite.project --formats pdf,png --dpi 300
.venv/Scripts/scidrawing.exe audit build/perovskite.project --journal nature_double --base-dir examples --strict
```

<details>
<summary><strong>展开：全部 18 种模型、42 个 2D 原语、15 种版式与其他 Figure IR 样例</strong></summary>

### 18 种模型（`AssetSpec`）
- **实验装置与材料形貌（7 种）**：`beaker`、`tube_furnace`、`core_shell_particle`、`nanosheet`、`porous_sphere`、`crystal`、`interface`
- **跨学科器件与生物/膜结构（5 种）**：`layered_device`、`nanocarrier`、`cell_membrane`、`separation_membrane`、`nanorod_array`
- **原生 2D 机理图、分子与外部数据图（6 种）**：`band_diagram`、`energy_diagram`、`catalytic_cycle`、`molecule`、`schematic_scene`、`plot_svg`

### 42 个 `schematic_scene` 原生 2D 原语
- **12 个 Nature Editorial 粉彩原语**：`fade_band`、`soft_cluster`、`atomic_slab`、`circular_loupe`、`voronoi_mosaic`、`solvation_cluster`、`titled_frame`、`tensor_grid`、`pipeline_module`、`bullet_summary`、`divider_line`、`legend_bar`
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

---

<a id="performance"></a>

## CPU 实测耗时（无独显笔记本）

很多同学实验室电脑没有独显，因此按普通笔记本定死了速度线。512 预览控制在 3 秒内，1024 正式图控制在 30 秒内，峰值内存不超过 2 GB。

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
- 想在自己机器上复测，直接跑 `benchmarks/` 目录下的 `asset_performance.py`、`flow_performance.py` 和 `check_flow_pptx.ps1`。

---

<a id="compatibility"></a>

## 依赖与适用边界

把能做的和做不到的都摊开讲清楚，免得白折腾：

| 环节 | 需要什么 | 实机验证 | 边界和限制 |
| :--- | :--- | :---: | :--- |
| **纯 2D / 2.5D 原生矢量图** | 只要 Python 依赖，**不用装 Blender**。 | 实机全量跑通 | SVG 和 PPTX 共用确定性几何，纯 2D 零位图。需要三维微结构时再切 3D。 |
| **化学分子结构** | 离线内置 67 种常见分子 + 显式 `atoms/bonds`；任意 SMILES 可选 `pip install -e ".[chemistry]"`（RDKit）。 | 离线全量跑通 | 缺 RDKit 时，对未知 SMILES 会明确报错并给出安装命令和显式节点写法。 |
| **3D Cycles 渲染** | Blender `4.3+` 或 `scidrawing install-runtime bpy`。 | 实机全量跑通 | 纯 CPU 就能跑。没装 Blender 会明确报错，不偷偷降级成假 2D。 |
| **PDF / 300–600 DPI PNG 与外部 SVG** | 本机 Chrome 或 Edge（可设 `SCI_FIG_CHROME_BIN`）。 | 实机全量跑通 | 找不到浏览器直接报 `EXPORT_BACKEND_MISSING`，不拿低清图顶替。 |
| **PPTX 导出与编辑** | 导出只要 `python-pptx`。COM 自动验证需 Windows PowerPoint。 | 15 2D + 15 3D + 旗舰全过 | 2D 图元、分子、文字和箭头全为原生形状；3D 视口在 PPT 中为独立可拖透明图。 |
| **可选 Intel OSPRay 3.2** | 需自行准备动态库。 | 本机未装库自动跳过 | 默认走 Cycles。只有显式指定且本机有库才切过去。 |

---

<a id="structure"></a>

## 目录结构

```text
Sci Scientific Drawing Workflow/
├── README.md / README_EN.md
├── REVIEW.md                           # Phase 19–37 审查与验收清单
├── pyproject.toml / requirements-lock.txt
├── assets/
│   ├── hero_banner.jpg                 # 顶部门头图
│   ├── workflow_banner.svg             # 中文五阶段工作流图
│   ├── workflow_banner_en.svg          # 英文五阶段工作流图
│   └── gallery/
│       ├── editorial_2d/               # 15 套纯 2D 顶刊矢量样板
│       └── disciplines/                # 15 套 3D/2D 期刊示意图大图（01–15）
├── docs/
│   ├── quick_modeling_guide.md         # 中文三分钟快速入门、Agent 接入与参数速查
│   ├── journal_visual_corpus_report.md # 2,500 篇 Europe PMC 开放论文调研与视觉语法
│   ├── architecture_v2.md              # Figure IR v1.1.0 架构说明
│   └── poc_spec.md                     # 轻量化性能目标与产品边界
├── sci_fig/
│   ├── asset_specs.py / flow_specs.py  # 18 模型与 15 版式解析、路径沙箱与 IR 编译
│   ├── paper_style.py / explore.py     # 论文品味预设、四选一探索、接触表与跨图复用
│   ├── history.py / modeling.py / cli.py # 修订历史、回退对比、缓存复用与命令行
│   ├── lif.cif                         # 内置 LiF 晶体结构（COD 9008667）
│   ├── ir/                             # schema_v1.json、SSOT 与 validator.py
│   ├── backends/                       # Cycles worker、molecule_adapter、vector2d（42 原语）与外部 SVG
│   ├── compositor/                     # 多面板合成（含圆形 Loupe）、原子锁、局部编辑与缓存
│   ├── export/                         # 出版级 PDF/PNG/TIFF 导出（publication.py）
│   ├── layout/                         # 叙事版式与物理毫米坐标
│   ├── validation/                     # L1–L5 科学、色盲/对比度、render_audit 与 critique 门禁
│   ├── design/                         # 参考图视觉风格定量提取（reference_analyzer.py）
│   └── mcp/                            # 带路径沙箱的 stdio MCP 服务（24 工具 + 11 Skills 资源）
├── skills/                             # 11 个 Agent Skills（figure-grill-interview + sci-fig-workflow + 9 个领域技能）
├── examples/
│   ├── editorial_2d/                   # 15 套免 Blender 纯 2D 顶刊 YAML 与一键构建脚本
│   ├── disciplines_v3/                 # 15 个跨学科 flow.yaml、源矢量图和批量渲染脚本
│   ├── showcase_v3/                    # 7 个基础模型 YAML、四步流程和实测记录
│   ├── asset_specs/ & flows/           # 最小短配置样例
│   └── *.figure.json / extensions/     # 旗舰与各学科完整 Figure IR 样例
├── benchmarks/                         # CPU 性能与 PowerPoint COM 复测脚本
└── tests/
    ├── run_regression.py               # 统一回归入口（Phase 1–40 共 45 项自动套件 + 1 项真机 QA）
    └── test_phase1..37_*.py            # 几何闭合、路径沙箱、缓存、纯 2D 原生与发布守卫测试
```

---

<a id="mcp"></a>

## 局部修改、对象锁、MCP 接口与回归测试

如果图已经排得差不多，只想改某个局部、不想误碰调好的主结构，可以先把对象锁起来再打补丁（锁信息单独存在 `.locks.json` 里，不混进 IR）：

```powershell
.venv/Scripts/scidrawing.exe lock build/perovskite.project --object-id obj_device
.venv/Scripts/scidrawing.exe edit build/perovskite.project --patch patch.json
.venv/Scripts/scidrawing.exe audit build/perovskite.project --journal nature_double --strict
.venv/Scripts/scidrawing.exe unlock build/perovskite.project --object-id obj_device
```

- **MCP 服务（`scidrawing-mcp` / `scidrawing mcp`）**：通过 stdio 暴露 **24 个带路径沙箱的工具**，并保留 `sci-fig-mcp` 兼容别名。同时把 `Figure IR v1` Schema 和 **11 个 [Agent Skills](skills/)** 作为标准 MCP Resources 暴露出来。
- **回归测试**：在仓库根目录运行 `.venv/Scripts/python.exe tests/run_regression.py --skip-qa` 可执行全部 45 项自动回归（Phase 1–40）。去掉 `--skip-qa` 会再执行 1 项真机 Chrome + PowerPoint COM QA，共 46 个阶段。

<details>
<summary><strong>展开：全部 24 个 MCP 工具与 11 个 Agent Skills 清单</strong></summary>

- **24 个 MCP 工具**：
  - 高阶建模与探索（11 个）：`asset_build`、`asset_explore`、`asset_pick`、`asset_history`、`asset_revert`。以及 `flow_build`、`flow_explore`、`flow_pick`、`flow_history`、`flow_revert`、`paper_build`。
  - 发现、体检与审稿（4 个）：`review_external_figure`、`list_models`、`inspect_render`、`critique_figure`。
  - 底层 Figure IR、锁定与导出（9 个）：`probe`、`validate`、`build`、`edit`、`lock`、`unlock`、`audit`、`analyze-ref`、`export`。
- **11 个 Agent Skills**：
  - 入口与审阅：`figure-grill-interview`、`sci-fig-workflow`、`figure-critique-compliance`、`publication-compliance`。
  - 领域与视觉：`reference-analysis`、`scientific-semantics`、`semantic-color-lookdev`、`typography-chem-notation`。
  - 构图与专精：`visual-narrative-composition`、`biomedical-delivery-figures`、`optoelectronic-device-figures`。

</details>

---

## License

- 核心代码（`sci_fig`）：[MIT License](LICENSE)。
- 可选 Blender 子进程脚本：`sci_fig/backends/_blender_worker.py`。它在独立子进程中导入 `bpy`，随 Blender 分发时兼容 GPL-3.0-or-later，详见 [pyproject.toml](pyproject.toml)。

## 跨学科样板库与顶刊语料调研

仓内现含 **15 套纯 2D 顶刊矢量样板**与 **15 套 3D/混排学科样板**（含新增 `09`–`15` 实机 Blender 渲染图）。纯 2D 可用 `examples/editorial_2d/build_editorial_2d.py --out <目录>` 构建，支持 `--only "04,09"` 过滤。

宿主机已通过 Europe PMC REST API 跨 10 个学科桶收回 **2,500 篇**近五年开放获取论文元数据（0 错误）。其中 *Nature Communications* 241 篇、*Science Advances* 63 篇。统计脚本与报告见 [`docs/journal_visual_corpus_report.md`](docs/journal_visual_corpus_report.md)。
