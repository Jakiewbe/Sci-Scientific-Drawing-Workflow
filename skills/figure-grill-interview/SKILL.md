---
name: figure-grill-interview
description: 开放科研绘图访谈（<= 5 问），产出确认后的 Figure Brief、text_manifest.json 与分面板模态方案
---

# Figure Grill Interview

SciDrawing 是开放式科研绘图工作流与合成、审计框架。内置模型与 2D 原语仅为**可选快速积木**。动手前先用不超过 5 个高信息量问题对齐科学论点、文字真值、已有素材与各面板渲染模态；未确认前不直接出终稿。

**反降级红线**：永远不得为套用内置积木把复杂写实仪器、实验照片或局部结构降级为方块流程图。按面板自由组合四条路线：
- **Route 1 · 外部底图与实物照片**：自定义 3D 渲染、SEM/TEM、无字底图（`image` / `photo` + 原生 `overlays`）。
- **Route 2 · 外部几何与科学数据**：已有 GLB/OBJ/STL（`mesh`）、CIF（`crystal`）、Origin/matplotlib 或 `draw2d` 矢量 SVG（`plot_svg`）。
- **Route 3 · 可选快速积木**：仅在结构与内置积木吻合时按需选用（如 2D 机理 `mechanism_canvas`、`reaction_profile_mini`、`transfer_arc`，通过 `list_models` 查参并在交付前运行 `critique_figure`）。
- **Route 4 · 直接成品审稿（无需 YAML）**：作者已在 PPT/AI/Blender 完成作图时，直接运行 `scidrawing review <file>` 或 MCP `review_external_figure`。

## <= 5-Question Interview Protocol

按需合并提问，总计不超过 **5 个问题**（已由用户提供的信息直接确认，不重复发问）：

1. **核心论点、阅读路径与投稿规格**：一句话确认核心科学结论、主体/配角因果顺序、目标期刊与栏宽（如 `nature_single` 89 mm / `nature_double` 183 mm）及中英文字体配对（`font_family` / `cjk_font_family`）；明确字号底线：`min_font_pt` 硬错下限为 `5–6 pt`，严格审稿 `rec_font_pt` 要求 `>= 7.0 pt`（`nature_*`/`acs_*`/`science_*`/`custom`）或 `>= 8.0 pt`（`ieee_*`/`thesis_a4`/`slide_16x9`）。
2. **证据分层与文字真值清单 (`text_manifest.json`)**：明确哪些内容属 `data_derived`（需可核验原始数据/实拍来源）、`schematic`（示意结构/条件，须带示意披露）、`hypothetical`（待验证假说，须用虚线与不确定措辞）；锁定必现标签、化学式、单位、必含披露词与禁用词。同时遵守**图面与报告元数据分离**：流程、3D 降级或合规备注只写入 Brief、交付报告或图注，严禁直接印在图面 PNG/SVG 上。
3. **已有素材盘点与 Route 1–4 分配**：盘点实物照、显微图、外部 3D 网格、CIF、Origin SVG 或现有 PPTX；若属 Route 4 成品审稿则直接转审，跳过建模。
4. **分面板模态与 Blender 环境核验**：为每个新绘面板选定 2D/2.5D 脚本（`sci_fig.draw2d`）、真实 3D 场景（`sci_fig.studio3d` + Blender）或外部资产导入。先调用 `probe` 检查本机环境：**若用户请求真实 3D 但本机缺少 Blender，必须明确回报 `BACKEND_UNAVAILABLE` 诊断与安装指引并暂停，征得用户书面同意后才可改用 2.5D 等轴测方案（严禁静默降级）**。
5. **视觉风格与 PPTX 三层可编辑边界确认**：确认配色/参考图（`analyze-ref`），并提前对齐 PPTX 交付边界——原生可编辑标注/公式/箭头/图例（Tier 1）vs SVG 源码可编辑且 PPTX 整图可移动面板（Tier 2）vs 3D 脚本可重渲染且 PPTX 整图可移动面板（Tier 3）。

## 访谈产出（全部确认后再进入构建）

1. **`Figure Brief`**：包含 `route`、`claim`、`evidence`、`subjects`、`reading_path`、`target_size`、`source_inputs`、`external_assets`、`modality_plan`（含缺 Blender 时的用户确认记录）、`free_canvas`、`overlays`、`font_family`、`cjk_font_family`、`review_external_figure`、`style` 与 `open_questions`。
2. **`text_manifest.json`（v1）**：固化核验真值，供最终 `scidrawing deliver --manifest text_manifest.json --strict` / MCP `figure_deliver` 校验：
```json
{
  "version": 1,
  "required_labels": ["CO_{2}", "H_{2}O"],
  "required_disclosures": ["Schematic"],
  "forbidden_terms": ["placeholder", "TBD"],
  "editability": {"native_overlays": ["CO_{2}"], "panel_assets": ["panel_a.svg"]}
}
```
3. **下一步交接**：Route 4 直接调用 `review_external_figure`；新建或混排图件转交主创建流程 `sci-fig://skills/sci-fig-workflow`（`probe` -> `draw2d`/`studio3d` + `*.anchors.json` -> `free_canvas` `figure_compose` <=3 轮视觉自检 -> `deliver --strict` 验证 `delivery_ready == True`）。
