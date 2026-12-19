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
