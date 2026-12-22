---
name: figure-grill-interview
description: 开放科研绘图访谈，从外部素材、科学数据、可选积木或人工绘制路线整理 Figure Brief
---

# Figure Grill Interview

SciDrawing 是开放式科研绘图工作流与合成、审计框架。内置 18 个模型和 42 个 2D 原语仅是可选快速积木库。先看作者已有素材、需要保留的科学细节和交付格式，再选路线。不同面板可以自由组合。

- **Route 1 · 写实底图与实物照片**。遇到定制仪器、光学或 SEM/TEM 实拍、非周期缺陷、局部反应或 C4D/VESTA/AI 质感要求，用合适的外部工具准备无字底图和独立照片。用 `model: image` 或 `model: photo`、`z_index`、`clip: circle` 和 `overlays` 排版。文字和箭头全部保留为 SVG/PPTX 原生元素，底图和照片仍是图片。按最终毫米尺寸核对有效 PPI，运行 `audit` 和 `critique_figure`。
- **Route 2 · 外部模型与科学数据**。已有 GLB、glTF、OBJ、STL 时选 `mesh` 统一布光，CIF 用 `crystal`，Origin 或 matplotlib 的纯矢量 SVG 用 `plot_svg`。保留原始文件和证据说明。SVG 图表在 PPTX 中整体移动。
- **Route 3 · 可选快速积木**。烧杯、管式炉、核壳、层叠器件、能带、能垒、催化循环或纯 2D 机理图与库中结构吻合时，用 `list_models` 查询参数并预览。
- **Route 4 · 仅参考工作流**。作者在 PPT、Illustrator、Blender 或 C4D 自行作图时，只提供科学访谈、证据分级、配色、字号、CVD 检查和终稿审阅。无需 YAML 或编译，跳过下文的构建步骤。

**反降级红线**。永远不得为了套用内置模型把复杂写实仪器、实验照片或局部重构晶体降级为方块或框线流程图。积木不匹配时主动切换到 Route 1、Route 2 或 Route 4。渲染和 AI 底图最高只标 `schematic`。只有确有来源的实拍或显微图才可声明 `data_derived`。模拟照片也要显式标为示意。


面向普通研究生先对齐科学论点，再按选定路线决定是否使用工具。没有确认核心机理和证据等级时，不直接渲染终稿。

## 访谈步骤

1. 用一句话复述核心论点，列出主体、配角、因果关系和读者应当先看的路径。
2. 给出证据边界。分别标记实测数据、结构或条件的示意内容、以及尚待验证的假说。假说只能使用不确定措辞和虚线表达。
3. 先确认 Route 1–4，并盘点已有实物照、SEM/TEM、VESTA/C4D/Blender 网格、Origin SVG 和已有 PPTX。
4. 用一到两轮选择题补齐高信息量决策。询问目标期刊及单栏/双栏尺寸、读者视线路径、是否包含实测曲线/CIF/SMILES、风格倾向或参考图。
5. 输出 `Figure Brief`，至少包含 `route`、`claim`、`evidence`、`subjects`、`reading_path`、`target_size`、`source_inputs`、`external_assets`、`free_canvas`、`overlays`、`font_family`、`cjk_font_family`、`review_external_figure`、`style` 和 `open_questions`。
6. Route 4 直接审阅已有文件。只有需要比较新构图时才提供两套叙事草案。每套说明面板顺序、主体层级、箭头/标注和证据等级，等待用户选择。

### Figure Brief 与操作映射

| Brief 字段 | 用途 |
| --- | --- |
| `route` | 每个面板可分别选择 Route 1–4，已有成品可直接审稿 |
| `external_assets` | 盘点实物照、SEM/TEM、模型、CIF、Origin 图和现有 PPTX，记录授权、证据与标定 |
| `free_canvas` | 映射到 `layout: free_canvas`，选择画布、毫米或相对坐标和 `z_index` |
| `overlays` | 确定原生文字、箭头、环、底框与标尺 |
| `font_family`、`cjk_font_family` | 指定西文字体与中文字体，例如 Times New Roman 和 SimSun |
| `review_external_figure` | 对明确指定的 `figure_file` 和栏宽执行独立审稿，CLI 用 `scidrawing review finished.pptx` |

## 需要编译时的预览与确认

```text
Figure Brief → explore（最多四至六个候选） → inspect_render（白底/浅灰底体检）
→ 用户 pick → --set 定向微调并查看 compare_latest.jpg
→ 保存 paper_style.yaml → 在后续图件中复用
```

优先使用 MCP 的 `asset_*`、`flow_*`、`paper_build`、`list_models` 和 `inspect_render` 工具。工具返回的路径是工作区相对路径。对路径、模型名、颜色和缺少 RDKit/Blender 的错误，向用户说明发生了什么并给出一行可复制的修正示例。

## 仅当你选择了 Route 3（内置 2D 积木）时参考以下 Phase 31–36 速查

### Phase 31–32 实战速查

- 机理图优先使用 `mechanism_canvas` 与 `zones`，不自动编号。连接方向需要回流时使用 `curved_arrow`、`bend_mm` 或 `reversible_arrow`。
- 核心反应物使用 `molecule` 的 `display: skeletal`。场景内可用 `molecule_inline`、`text_callout`、`reaction_profile_mini` 和 `transfer_arc`。
- `vessel_2d`、`nanoparticle_2d`、`energy_level_mini` 与上述原语都输出原生 SVG/PPTX。假说路径必须声明 `evidence_type: hypothetical` 并保持虚线。
- 控制同图主色不超过 3 个，加 1 个强调色。避免把每个节点做成流程图盒子，使用留白、无框标注和能级台表达层次。
- 交付前运行 `critique_figure`，修复 `CONNECTOR_CROSSES_NODE`、`LAYOUT_BALANCE_SKEWED`、`LABEL_TEXT_DENSE` 和 `COLOR_PALETTE_FRAGMENTED`，再检查 SVG 与 PPTX 的可编辑性。

### Figure Brief → YAML

| Brief 字段 | YAML 落点 |
| --- | --- |
| 论点与主体 | `title`、`steps[].name`、`steps[].asset` |
| 证据等级 | `evidence_type`、`data_derived`、`hypothetical` |
| 视线路径 | `layout: mechanism_canvas`、`zones`、`connections` |
| 反应物与中间体 | `model: molecule`、`smiles`、`display: skeletal` |
| 场景标注 | `model: schematic_scene`、`items[].kind` |
| 期刊色板 | `paper_style: nature_cool` 或 `editorial_vector` |

### Phase 33 工艺阶段和器件剖面

- 确认哪些步骤属于同一条物理流程。顺序明确时使用 `continuous_process`，每个阶段用一个 `schematic_scene`，用 `name` 和 `condition` 表达操作与工况。分叉、回流和假说交给 `mechanism_canvas`。
- 从 MCP `list_models` 读取 `schematic_item_parameters`。炉管、双电极电化学池、层叠器件、多孔膜、核壳剖面和微流控芯片可直接组成阶段。让用户确认对应的进出口、层序和界面后再落图。
- 用 `journal_style` 选择 `nature`、`jacs`、`joule` 或 `advanced_materials`，用 `color` 和 `end_color` 指定两端基色。预览时检查物理结构能否在投稿尺寸下读清，再核查 PPTX 中的曲线、渐变色标、文字和连续导向带能否单独编辑。

### Phase 34 Nature 2D 速查

- 顶刊 2D 使用纯白画布和 90–98% 明度的粉彩分区。
- 实体色保持 55–75% 明度，外轮廓为 0.24–0.36 mm，内部线为 0.18–0.25 mm。默认零阴影、零 3D 倒角、零金属高反差。
- 所有新增标签至少 6 pt。面板字母使用 8 pt 加粗，标题使用 7.5–8.5 pt，物种、条件和图例使用 6–7 pt。
- 依据叙事选择母版。对照对比用双区 Challenges/This work，多区粉彩环流用连续流程，仿生放大用 loupe + mosaic。
- 化学四层用 cluster + slab，AI4Science 用正交 pipeline，器件制备用清透工艺流。
- 可用原语包括 `fade_band`、`soft_cluster`、`atomic_slab`、`circular_loupe`、`voronoi_mosaic`、`solvation_cluster`、`titled_frame`、`tensor_grid`、`pipeline_module`、`bullet_summary`、`divider_line` 和 `legend_bar`。它们同时输出原生 SVG 与可编辑 PPTX。
- `voronoi_mosaic`、`solvation_cluster` 和 `atomic_slab` 只使用确定性几何。假说路径继续使用虚线并标明证据等级。
- 交付前核查 SVG 无 `<image>`、PPTX 无 `<a:blip>`，并检查 `audit_figure_project` 在 `custom`、`nature_double` 下为零错误。

### Phase 36 跨学科扩充

- 2D 机理图把实测曲线、结构示意和推测路径分开。推测连接必须使用虚线并在标签中写明 `hypothetical` 或等价证据边界。
- 3D/混排图先锁定白底、镜头和语义色，再安排剖切与放大镜。外部 `plot_*.svg` 使用工作区内相对于配置文件的路径，构建前检查安全净化、字号和路径越界。
- 调研统计必须引用落盘脚本和 JSON 的实际返回数。API 受限时写 `INCONCLUSIVE`，不得用目标篇数替代实际样本量。
