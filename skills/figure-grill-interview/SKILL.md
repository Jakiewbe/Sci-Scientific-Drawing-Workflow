---
name: figure-grill-interview
description: 科研版 /grill-me 访谈协议，用于把模糊图示需求整理成可审查的 Figure Brief
---

# Figure Grill Interview

面向普通研究生先对齐科学论点，再调用 SciDrawing 工具。没有确认核心机理和证据等级时，不直接渲染终稿。

## 访谈步骤

1. 用一句话复述核心论点，列出主体、配角、因果关系和读者应当先看的路径。
2. 给出证据边界。分别标记实测数据、结构或条件的示意内容、以及尚待验证的假说。假说只能使用不确定措辞和虚线表达。
3. 用一到两轮选择题补齐高信息量决策。询问目标期刊及单栏/双栏尺寸、读者视线路径、是否包含实测曲线/CIF/SMILES、风格倾向或参考图。
4. 输出 `Figure Brief`，至少包含 `claim`、`evidence`、`subjects`、`reading_path`、`target_size`、`source_inputs`、`style` 和 `open_questions`。
5. 提供两套构图叙事草案。每套说明面板顺序、主体层级、箭头/标注和证据等级，等待用户选择。

## 标准闭环

```text
Figure Brief → explore（最多四至六个候选） → inspect_render（白底/浅灰底体检）
→ 用户 pick → --set 定向微调并查看 compare_latest.jpg
→ 保存 paper_style.yaml → 在后续图件中复用
```

优先使用 MCP 的 `asset_*`、`flow_*`、`paper_build`、`list_models` 和 `inspect_render` 工具。工具返回的路径是工作区相对路径。对路径、模型名、颜色和缺少 RDKit/Blender 的错误，向用户说明发生了什么并给出一行可复制的修正示例。

## Phase 31–32 实战速查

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

## Phase 33 工艺阶段和器件剖面

- 确认哪些步骤属于同一条物理流程。顺序明确时使用 `continuous_process`，每个阶段用一个 `schematic_scene`，用 `name` 和 `condition` 表达操作与工况。分叉、回流和假说交给 `mechanism_canvas`。
- 从 MCP `list_models` 读取 `schematic_item_parameters`。炉管、双电极电化学池、层叠器件、多孔膜、核壳剖面和微流控芯片可直接组成阶段。让用户确认对应的进出口、层序和界面后再落图。
- 用 `journal_style` 选择 `nature`、`jacs`、`joule` 或 `advanced_materials`，用 `color` 和 `end_color` 指定两端基色。预览时检查物理结构能否在投稿尺寸下读清，再核查 PPTX 中的曲线、渐变色标、文字和连续导向带能否单独编辑。
