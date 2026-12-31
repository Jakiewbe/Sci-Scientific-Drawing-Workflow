<p align="center">
  <img src="assets/hero_banner.jpg" alt="SciDrawing — AI Coding Agent 端到端科研绘图与严格出版交付框架" width="100%" />
</p>

<p align="center">
  <strong>简体中文</strong> &nbsp;|&nbsp; <a href="README_EN.md">English</a> &nbsp;|&nbsp; <a href="docs/gallery.md">完整图库与 7 组论文对照</a>
</p>

<a id="why"></a>

**SciDrawing 面向 AI Coding Agent 的端到端科研绘图与出版交付。** 从自然语言需求出发，生成 2D / 2.5D / 真 3D 原创底图与物理坐标锚点，在 `free_canvas` 上合成原生可编辑 SVG / PPTX，再经 `scidrawing deliver --strict` 一次验齐五格式交付。已有成图无需 YAML，可直接运行 `scidrawing review` 或 MCP `review_external_figure` 体检。

<p align="center">
  <a href="#quickstart">60 秒上手</a> &nbsp;·&nbsp;
  <a href="#install">轻量安装与可选扩展</a> &nbsp;·&nbsp;
  <a href="#editability">三层可编辑契约</a> &nbsp;·&nbsp;
  <a href="#open-showcase">5 张全模态原创图</a> &nbsp;·&nbsp;
  <a href="#benchmarks">论文对照与完整图库</a> &nbsp;·&nbsp;
  <a href="#reference">技术参考</a>
</p>

<table>
<tr>
<th width="33%" align="center">纯 2D 零位图矢量</th>
<th width="33%" align="center">2.5D 等轴测器件</th>
<th width="33%" align="center">真 3D Cycles 棚拍</th>
</tr>
<tr>
<td align="center" valign="middle"><a href="examples/open_showcase/01_2d_cart_synapse/preview.jpg"><img src="examples/open_showcase/01_2d_cart_synapse/preview.jpg" alt="01 CAR-T 免疫突触纯 2D 矢量图" width="100%" /></a></td>
<td align="center" valign="middle"><a href="examples/open_showcase/02_25d_quantum_chip/preview.jpg"><img src="examples/open_showcase/02_25d_quantum_chip/preview.jpg" alt="02 超导量子芯片 2.5D 等轴测图" width="100%" /></a></td>
<td align="center" valign="middle"><a href="examples/open_showcase/04_3d_moire_graphene/preview.jpg"><img src="examples/open_showcase/04_3d_moire_graphene/preview.jpg" alt="04 魔角双层石墨烯真 3D Cycles 棚拍图" width="100%" /></a></td>
</tr>
<tr>
<td align="center">CAR-T 免疫突触<br/><a href="examples/open_showcase/01_2d_cart_synapse/flow.yaml">YAML</a> · <a href="examples/open_showcase/01_2d_cart_synapse/generate_svgs.py">矢量源码</a></td>
<td align="center">超导 Transmon 量子芯片<br/><a href="examples/open_showcase/02_25d_quantum_chip/flow.yaml">YAML</a> · <a href="examples/open_showcase/02_25d_quantum_chip/generate_assets.py">等轴测源码</a></td>
<td align="center">魔角扭转双层石墨烯<br/><a href="examples/open_showcase/04_3d_moire_graphene/flow.yaml">YAML</a> · <a href="examples/open_showcase/04_3d_moire_graphene/render_3d.py">Cycles 源码</a></td>
</tr>
</table>

<p align="center">
  <img src="assets/workflow_banner.svg" alt="SciDrawing 开放工作流五阶段示意图" width="100%" />
</p>

<a id="quickstart"></a>

## 60 秒上手

核心安装不依赖 `scipy`、`trimesh`、`ase`、`scikit-image` 或 Blender，即可运行 2D/2.5D `draw2d`、`free_canvas`、原生 SVG/PPTX 合成、严格交付、成品审稿、PPTX 双向同步与 MCP 服务。

```powershell
# 1. 从本地仓库或打包 wheel 轻量安装核心包（PyPI 发布已就绪待上线，上线后可直接 pip install sci-drawing-workflow）
pip install -e .
# 或本地 wheel：pip install dist/sci_drawing_workflow-0.5.1-py3-none-any.whl
# PyPI 上线后：pip install sci-drawing-workflow
# （PyPI 分发包名为 sci-drawing-workflow；Python 导入名保持 sci_fig，命令行保持 scidrawing 与兼容别名 sci-fig）

# 2. 一键接入 AI Coding Agent MCP（默认 --profile core 仅暴露 8 个核心工具；--profile full 暴露全部 28 个）
#    支持 claude-code | codex | cursor | opencode | antigravity | claude-desktop | generic
scidrawing setup-mcp --client claude-code --workspace "<your-workspace>" --profile core --write

# 3. 跑通 60 秒原创 2.5D 示例：生成矢量底图 + 锚点 -> 原子交付 5 格式并严格审计
python examples/quickstart_agent_2d/generate.py
scidrawing deliver examples/quickstart_agent_2d/flow.yaml --out build/quickstart --journal nature_double --strict

# 4. 已有成品零 YAML 直接检查（支持 PPTX / SVG / PDF / PNG / JPEG / TIFF）
scidrawing review finished.pptx --journal nature_double
```

查看 [60 秒示例源码与预览](examples/quickstart_agent_2d/README.md)（含 `draw2d.Canvas`、`IsoProjection`、`anchors_file`、`head_style: tbar` 抑制箭头与化学上下标）。若在 PowerPoint 中微调了文字或标注位置，可执行 `scidrawing deliver examples/quickstart_agent_2d/flow.yaml --sync edited.pptx --out build/quickstart --journal nature_double --strict` 回写锚点偏移并原子重建五格式。

<a id="install"></a>

### 轻量安装、可选 Extras 与外部运行时

| 安装项 / 运行时 | 作用范围 | 安装或配置方式 |
| --- | --- | --- |
| 核心包（默认） | `draw2d` 2D/2.5D、`free_canvas`、SVG/PPTX、`deliver`、`review`、`sync`、MCP（8 核心 / 28 全量） | `pip install -e .`（PyPI 上线后：`pip install sci-drawing-workflow`） |
| `[mesh]` | 3D 网格解析、程序化网格生成、GLB 导出与 `scidrawing mesh shoot`（`trimesh`、`scikit-image`、`scipy`） | `pip install -e ".[mesh]"` / `"sci-drawing-workflow[mesh]"` |
| `[crystal]` | 真实 CIF 晶体解析、校验与 2D 晶体投影（`ase`、`scipy`）；3D CIF 网格与配位多面体渲染需同时安装 `[mesh]`（或 `[full]`） | `pip install -e ".[crystal]"` / `"sci-drawing-workflow[crystal]"` |
| `[analysis]` | 参考图色板与版式分析、洪泛 `remove_bg`、栅格残余文字检测（`scipy`） | `pip install -e ".[analysis]"` / `"sci-drawing-workflow[analysis]"` |
| `[chemistry]` | 除 67 种离线分子外的任意 SMILES 解析（`rdkit`） | `pip install -e ".[chemistry]"` / `"sci-drawing-workflow[chemistry]"` |
| `[full]` / `[all]` | 完整 Python 几何与分析依赖（`[all]` 含 `[chemistry]`） | `pip install -e ".[full]"` / `".[all]"` / `"sci-drawing-workflow[full]"` / `"sci-drawing-workflow[all]"` |
| Chrome / Edge | 导出 PDF / PNG / 600 DPI TIFF、PPTX 嵌入外部 SVG、CDP 真机字形碰撞审计 | 本机安装，可用 `SCI_FIG_CHROME_BIN` 指定 |
| Blender 4.3+ | 真 3D Cycles 渲染（`studio3d`、`mesh shoot`、三维素材）；支持纯 CPU | 安装 Blender 或 `scidrawing install-runtime bpy` |
| PowerPoint（可选） | 仅 Windows COM 自动改字/重开核验需要；生成 `.pptx` 本身无需 Office | 可选 |

<a id="editability"></a>

## 诚实的三层 PPTX 可编辑契约与 3D 门禁

SciDrawing 不把整页平铺成死位图，也不夸大位图拆解能力，所有文档与交付报告严格按三层区分：

1. **Tier 1 · 原生 PPTX & SVG 对象**：文字标签、化学式与上下标（`Li_7La_3Zr_2O_{12}`、`Fe^{2+}`、斜体数学变量与中英双字体）、折线引线、箭头（含 `head_style: tbar` 抑制箭头 `⊣`）、图例、色条和基础几何形状，在 PowerPoint 与 SVG 中直接编辑。
2. **Tier 2 · 2D / 2.5D SVG 面板（`draw2d` / `plot_svg`）**：在 SVG 中保留矢量源码并可由脚本重生成；在 PowerPoint 中作为整块面板（`whole_panel_movable`）自由移动缩放，上方叠放 Tier 1 原生标注。
3. **Tier 3 · 真 3D 渲染、网格与照片（`studio3d` / `mesh` / `image`）**：通过 Blender 脚本或原始网格/照片资产重渲；在 PowerPoint 中作为整块面板移动缩放，上方叠放 Tier 1 原生标注。

**无 Blender 时的真 3D 门禁**：当需求明确要求真 3D 渲染但环境缺少可用 Blender 时，框架返回可执行的 `BACKEND_UNAVAILABLE` 诊断并阻断，**绝不将真 3D 静默降级为 2.5D**；仅在用户明确确认后才切换至 `draw2d.IsoProjection` 2.5D 方案，且默认不走任何付费云端渲染。

### 按手头素材选择路线与真机字形保障

| 起点 | 推荐路径 | 对应能力与示例 |
| --- | --- | --- |
| Route 1 · 原创 2D / 2.5D 示意图 | `sci_fig.draw2d`（`Canvas` / `IsoProjection`）生成无字矢量 + `*.anchors.json`，免 Blender | [60 秒示例](examples/quickstart_agent_2d/README.md) · [01 CAR-T](#open-showcase) · [02 量子芯片](#open-showcase) |
| Route 2 · 真 3D 场景与网格/晶体 | `sci_fig.studio3d` Cycles 渲染、`scidrawing mesh shoot` 棚拍 GLB/OBJ、CIF 真实配位多面体 | [03 LLZO](#open-showcase) · [04 石墨烯](#open-showcase) · [05 微机器人](#open-showcase) |
| Route 3 · 已有照片、SVG 或 PPTX 草稿 | `scidrawing init <dir>` / `import draft.pptx` 自动起手，`auto_trim` 清洗，`free_canvas` 叠放原生标注 | [7 组顶刊对照](docs/gallery.md#journal-benchmarks) |
| Route 4 · 已有成品直接审稿 | 零 YAML 运行 `scidrawing review <file>` 或 MCP `review_external_figure` 体检 PPI、字体、拉伸与整页位图风险 | [60 秒上手](#quickstart) |

- **化学式与中英双字体精确排版**：`H_2O`、`Fe^{2+}`、`^{13}C`、`Li_7La_3Zr_2O_{12}` 在 SVG 中编译为 Illustrator 兼容的 SVG 1.1 数值 `dy` 偏移，在 PPTX 中映射为原生 `baseline` 偏移，双向 `scidrawing sync` 保持斜体变量与换行一致。
- **沙箱 Chromium CDP 真机字形碰撞审计**：`scidrawing deliver --strict` 自动读取真实渲染包围盒，拦截上下标越界、容器溢出、多行碰撞与标签遮挡。

<details>
<summary>查看 Agent 常用提示词（新图创作 / 零 YAML 审阅成品）</summary>

- **新图创作**：请读取 `sci-fig://skills/sci-fig-workflow`，先用不超过 5 个问题确认需求并生成 `Figure Brief` 与 `text_manifest.json`，再调用 `scidrawing` MCP 创作原创 2.5D/3D 底图与 `*.anchors.json`，在 `free_canvas` 上合成原生化学上下标与标注，最终运行 `figure_deliver` 验证五格式 `delivery_ready=True`。
- **成品审阅**：请直接调用 `review_external_figure` 检查 `finished.pptx` 与 `figure.png`（按 `nature_double` 183 mm 双栏），报告有效 PPI、字体一致性、最小字号、拉伸变形与整页位图风险，不修改原文件。

</details>

<a id="open-showcase"></a>

## 5 张跨学科全模态原创实战图（01–05）

以下 5 张原创图均在本地确定性生成（`layout: free_canvas`、零内置学科模型、零旧版固定版式、零 AI 扩散生图），全部通过 `nature_double --strict` 与五格式联合检查（0 errors, 0 warnings）。

<table>
<tr>
<td width="50%" align="center" valign="top">
  <strong>01 · 纯 2D 零位图：CAR-T 免疫突触与微环境重塑</strong><br/>
  <a href="examples/open_showcase/01_2d_cart_synapse/preview.jpg"><img src="examples/open_showcase/01_2d_cart_synapse/preview.jpg" alt="01 CAR-T 免疫突触" width="100%" /></a><br/>
  27 个原生文本框 · 3 列声明式网格 · <a href="examples/open_showcase/01_2d_cart_synapse/flow.yaml">YAML</a> · <a href="examples/open_showcase/01_2d_cart_synapse/generate_svgs.py">源码</a>
</td>
<td width="50%" align="center" valign="top">
  <strong>02 · 2.5D 等轴测：超导量子比特倒装焊与低温读出</strong><br/>
  <a href="examples/open_showcase/02_25d_quantum_chip/preview.jpg"><img src="examples/open_showcase/02_25d_quantum_chip/preview.jpg" alt="02 超导量子芯片" width="100%" /></a><br/>
  30° 爆炸图 + 约瑟夫森结圆窗 + 原生色条 · <a href="examples/open_showcase/02_25d_quantum_chip/flow.yaml">YAML</a> · <a href="examples/open_showcase/02_25d_quantum_chip/generate_assets.py">源码</a>
</td>
</tr>
<tr>
<td width="50%" align="center" valign="top">
  <strong>03 · 2.5D + 真 3D 混排：石榴石 LLZO 固态电池晶界工程</strong><br/>
  <a href="examples/open_showcase/03_hybrid_llzo_battery/preview.jpg"><img src="examples/open_showcase/03_hybrid_llzo_battery/preview.jpg" alt="03 LLZO 固态电池" width="100%" /></a><br/>
  Cycles 剖面 + <code>Li₇La₃Zr₂O₁₂</code> 晶格圆窗 + Nyquist 曲线 · <a href="examples/open_showcase/03_hybrid_llzo_battery/flow.yaml">YAML</a> · <a href="examples/open_showcase/03_hybrid_llzo_battery/render_llzo_scenes.py">Cycles 源码</a>
</td>
<td width="50%" align="center" valign="top">
  <strong>04 · 全 3D 凝聚态：魔角扭转双层石墨烯 Moiré 器件</strong><br/>
  <a href="examples/open_showcase/04_3d_moire_graphene/preview.jpg"><img src="examples/open_showcase/04_3d_moire_graphene/preview.jpg" alt="04 魔角双层石墨烯" width="100%" /></a><br/>
  1,654 原子透射 hBN 双栅极 + Moiré 俯视圆窗 · <a href="examples/open_showcase/04_3d_moire_graphene/flow.yaml">YAML</a> · <a href="examples/open_showcase/04_3d_moire_graphene/render_3d.py">Cycles 源码</a>
</td>
</tr>
<tr>
<td colspan="2" align="center" valign="top">
  <strong>05 · 全 3D 软体机器人 + <code>mesh shoot</code>：磁响应螺旋水凝胶微机器人靶向释药</strong><br/>
  <a href="examples/open_showcase/05_3d_hydrogel_robot/preview.jpg"><img src="examples/open_showcase/05_3d_hydrogel_robot/preview.jpg" alt="05 水凝胶微机器人" width="66%" /></a><br/>
  三阶段半透明 SSS 3D 叙事 + <code>scidrawing mesh shoot</code> 零代码 OBJ 棚拍 · <a href="examples/open_showcase/05_3d_hydrogel_robot/flow.yaml">YAML</a> · <a href="examples/open_showcase/05_3d_hydrogel_robot/scripts/01_build_helical_mesh.py">网格源码</a> · <a href="examples/open_showcase/05_3d_hydrogel_robot/scripts/02_render_3d_stages.py">Cycles 源码</a>
</td>
</tr>
</table>

<a id="benchmarks"></a>

## 顶刊对照基准与完整图库归档

为保持主页精炼，完整的 **7 组 CC BY 4.0 顶刊 Fig. 1 并排对照**（覆盖 *Nature Communications* 与 *Science Advances*，含全部 DOI 与许可署名）、**15 张原生二维矢量图**、**15 张三维跨学科混排示例**及 **2 张 Figure IR 旗舰图**已整理至独立图库页：

- **[浏览完整中文图库（docs/gallery.md）](docs/gallery.md)** — [7 组论文对照](docs/gallery.md#journal-benchmarks) · [15 张二维矢量](docs/gallery.md#editorial-2d) · [15 张三维混排](docs/gallery.md#disciplines) · [2 张 Figure IR 旗舰](docs/gallery.md#flagships)
- **[论文基准来源与复现说明](examples/journal_benchmark_open/README.md)** · **[60 秒原创快手示例](examples/quickstart_agent_2d/README.md)**

<a id="reference"></a>

## 技术参考

<p align="center">
  <img src="https://img.shields.io/badge/version-0.5.1-1D4ED8?style=flat-square" alt="Version 0.5.1" />
  <img src="https://img.shields.io/badge/Open_Workflow-Free_Canvas_%C2%B7_Deliver_%C2%B7_Review-0F766E?style=flat-square" alt="Open workflow · Free canvas · Deliver · Review" />
  <img src="https://img.shields.io/badge/models-18%20Models%20%C2%B7%2042%202D%20Primitives-334155?style=flat-square" alt="18 Models · 42 2D Primitives" />
  <img src="https://img.shields.io/badge/layouts-15%20Layouts%20%C2%B7%207%20Journal%20Styles-0369A1?style=flat-square" alt="15 Layouts · 7 Journal Styles" />
  <img src="https://img.shields.io/badge/MCP-28%20Tools%20%C2%B7%2011%20Skills-4338CA?style=flat-square" alt="28 MCP Tools · 11 Skills" />
  <img src="https://img.shields.io/badge/regression-57%20Suites%20%2B%20QA-047857?style=flat-square" alt="57 automated suites plus live QA" />
  <img src="https://img.shields.io/badge/license-MIT%20%2F%20GPL--3.0%20(worker)-475569?style=flat-square" alt="MIT / GPL-3.0 worker" />
</p>

- **MCP 与技能体系**：`scidrawing-mcp`（兼容别名 `sci-fig-mcp`）提供 `--profile core`（8 核心工具：`probe`、`list_models`、`figure_init`、`figure_compose`、`figure_sync`、`figure_deliver`、`critique_figure`、`review_external_figure`）与 `--profile full`（28 工具），并暴露 11 个 [Agent Skills](skills/)。
- **可选 L3 内置积木（已冻结，仅修 bug）**：18 种内置模型、42 个二维原语、15 种布局（含 `free_canvas`）与 7 种期刊风格按需组合，不强套外部原创图。
- **回归测试**：在仓库根目录运行 `python tests/run_regression.py --skip-qa` 可执行全部 57 项自动回归套件；详见 [架构说明](docs/architecture_v2.md) 与 [Agent 协作契约](docs/agent_contract.md)。

<details>
<summary>局部编辑、对象锁（lock）与迭代微调命令</summary>

不想误碰已调好的主结构时，可先在 `.locks.json` 中锁定对象再打补丁，无需重渲已缓存的 3D 场景：

```powershell
scidrawing lock build/perovskite.project device_stack
scidrawing edit build/perovskite.project --patch patch.json --base-dir examples
scidrawing audit build/perovskite.project --journal nature_double --base-dir examples --strict
scidrawing unlock build/perovskite.project device_stack
```

更多风格复用与批量构建命令见 [建模指南](docs/quick_modeling_guide.md) 与 [变更日志](CHANGELOG.md)。

</details>

### 源码导航

- **原创创作与交付内核**：[draw2d.py](sci_fig/draw2d.py) · [studio3d.py](sci_fig/studio3d.py) · [anchors.py](sci_fig/anchors.py) · [deliver.py](sci_fig/deliver.py) · [setup_mcp.py](sci_fig/setup_mcp.py)
- **开放画布与排版审计**：[open_canvas.py](sci_fig/compositor/open_canvas.py) · [chem_text.py](sci_fig/compositor/chem_text.py) · [auto_layout.py](sci_fig/compositor/auto_layout.py) · [external_review.py](sci_fig/validation/external_review.py) · [svg_bbox_guard.py](sci_fig/validation/svg_bbox_guard.py)
- **同步桥、预览与 MCP**：[pptx_bridge.py](sci_fig/pptx_bridge.py) · [preview_server.py](sci_fig/preview_server.py) · [server.py](sci_fig/mcp/server.py) · [Agent Skills](skills/) · [发布检查清单](docs/release_checklist.md)

## 许可与署名

- 核心代码（`sci_fig`）：[MIT License](LICENSE)。
- 可选 Blender 子进程脚本（`sci_fig/backends/_blender_worker.py`）：通过独立子进程边界导入 `bpy`，随 Blender 分发时适用 GPL-3.0-or-later（见 [pyproject.toml](pyproject.toml)）。
- [图库页](docs/gallery.md#journal-benchmarks)中 7 组原刊论文 Fig. 1 均按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 使用，转载时请保留原作者、DOI 链接、许可协议与重绘说明。
