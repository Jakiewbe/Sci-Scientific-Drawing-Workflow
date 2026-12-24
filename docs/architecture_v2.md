# sci-fig 技术架构

SciDrawing 0.4.1 以开放画布和独立审稿为入口。项目采用 Figure IR v1.1.0，内置的学科模型按需使用。

| 层次 | 责任与运行边界 |
| --- | --- |
| L1 开放画布与资产内核 | `free_canvas` 接受图片、照片、外部 SVG、网格、晶体及其他合法场景组。FlowSpec 将毫米、画布比例和图层锚点写入 IR，编译器按 z 顺序合成。 |
| L2 独立审计与体检层 | `audit --strict` 使用项目和证据链。`review` 直接读取成品或五格式目录，无需源 YAML、Blender 或项目编译。 |
| L3 可选内置积木层 | 18 个快速模型、42 个二维原语及预设布局可独立或组合使用。外部资产和单文件审稿无需选择这些模型。 |

### 从图层到出版坐标

`pos`、`from`、`to`、`target`、`end`、`elbow` 可写成 `{ref: pore_inset, at: [0.52, 0.48], offset_mm: [0, 1]}`。左上角为原点，u 向右，v 向下。FlowSpec 将 step ID 解析成布局节点 ID，IR 同时保存绑定和初始毫米值。每次编译按实际图框重新定位，包括图片等比留白和圆窗收边。锚点描述可见图框的位置，不跟踪裁切前的像素或三维物体。移动图层后需重新编译，手动拖动 PPTX 图片不会触发重算。

[共用排版几何](../sci_fig/compositor/canvas_layout.py) 将折线引线、图例、色条、放大连线展开为带 ID 的子对象，供硬约束、SVG、PPTX 和出版审计共用。色条在两端分别用 `linearGradient` 与 `a:gradFill`。外部 SVG 的连续渐变色标单独计数。同色的独立填充与阶跃式色标仍按分类色检查；同类同级问题按面板汇总，报告最小色差与受影响的配对数。独立 `--debug-grid` 预览只在 PNG 副本上绘制 10 mm 标尺、图框和 ID。浏览器渲染为每次进程分配临时用户目录和崩溃转储目录，失败即报告错误。

### 独立成品检查

目录检查优先使用项目根目录的 TIFF。若使用 CLI 默认生成的 `exports/figure_600dpi.tif`，还会核对导出清单中的源 SVG 和 TIFF 哈希，避免误用上一版图片。项目目录按 SVG 的物理尺寸交叉核对 PPTX、PDF、300 DPI PNG 与 600 DPI TIFF。位图检查像素、RGB/RGBA 和 DPI 元数据，PDF 检查页面、绘图指令和可解析的嵌入图片。PPTX 检查同一坐标系内未旋转文本框相交面积超过较小框 25% 的情况。字号层级按面板、标题、标注的中位数推断，优先采用显式面板名称。跨组、旋转、主题继承、连续色阶和实际字体替代仍需目视核验。详见[实战基准](../examples/journal_benchmark_open/README.md)。

## 1. 输入与科学证据

| IR 字段 | 作用 |
| --- | --- |
| `scientific_entities`、`scientific_relations`、`evidence` | 记录实体、关系、来源和证据等级。实体通过 `evidence_ref` 绑定证据。 |
| `geometry_nodes`、`scene_groups` | 通过生成器和参数描述几何。场景组统一记录相机、光照和组内对象。 |
| `visual_direction`、`layout`、`anchors` | 记录表达模态、颜色、毫米坐标布局、局部三维锚点与叠加层。 |
| `constraints`、`provenance`、`edit_state` | 记录约束、披露提醒、锁定对象、用户覆盖和渲染缓存。 |

`data_derived` 依靠可读取的科学数据文件、已核验的 SHA-256 与来源说明。 `schematic` 用于说明性的尺寸、结构或流程。 `hypothetical` 用于待验证命题。场景组和面板按关联对象中较低的证据等级显示。输入由版本化 Schema 和语义校验共同把关。 [IR Schema](../sci_fig/ir/schema_v1.json) · [校验器](../sci_fig/ir/validator.py)

## 2. 几何与渲染

```text
Figure IR v1.1.0
  ├─ Python Mesh / 扩展 / ASE 晶体 → GLB ────────┐
  ├─ Blender 原生白名单生成器 → 声明式场景数据 ─┴─→ 同场景 Cycles 渲染
  └─ 原生 2D / 消毒后的外部 SVG ─────────────────→ 向量合成
                                                           ↓
                                      SVG / PPTX → 审计 → PDF / PNG / TIFF
```

同一场景组内，Cycles 可联合渲染 GLB 网格和原生对象，共用相机、光照、遮挡与接触阴影。纯原生组跳过 GLB 导出。对于要求 Blender 的生成器、材质和晶体多面体，`auto` 路由到 Cycles。运行时缺失或显式指定不兼容的后端会报错。经过能力探测后，兼容的普通场景还可使用 Jolteon，支持解析球体的场景可选用 Intel OSPRay。扩展模式按声明和权限运行。Blender worker 接收白名单生成器和材质参数。 [编译器](../sci_fig/compositor/compiler.py) · [Blender worker](../sci_fig/backends/_blender_worker.py) · [渲染调度](../sci_fig/backends/render_engines.py)

### 2.1 层状器件与表面散射

`blender_layered_stack` 描述层厚、材质、微结构与剖切。倒角受层厚约束，worker 检查切后封口与层体 Z 向边界。 `blender_surface_scatter` 支持指定 Z 平面，以及同组层体的顶面或底面。显式种子、间距和固定半径或半径区间决定分布。采样使用保守包络检查剖面和粒子间距，按粒子的实际尺寸放置。球体、切面量子点、八面体和棒状实例复用网格。无法容纳指定数量时直接报错。 [层状器件](../sci_fig/backends/blender_native.py) · [表面散射](../sci_fig/backends/surface_scatter.py)

### 2.2 CIF 周期配位与透明材质

`crystal_cif` 使用 ASE 读取已绑定的 CIF。配位多面体由真实的周期坐标驱动，`cKDTree` 在以 Å 指定的截断距离内查找配体，凸包生成面片和独立棱线。配位数或三维凸包不成立时拒绝生成。启用多面体时，配体球与面片使用同一组周期坐标，共角顶点去重，旁观离子只保留在框架包络内的晶胞位点。 `translucent_crystal` 控制低眩光的半透明面，细棱线单独渲染。球半径、颜色和透明度属于图形编码。 [晶体布局](../sci_fig/backends/crystal_layout.py) · [材质库](../sci_fig/backends/material_library.py) · [COD 示例](../examples/perovskite_solar_cell_v2.figure.json)

### 2.3 缓存与质量等级

几何缓存与画面缓存分别计算哈希。几何缓存纳入参数、种子、有序修饰符、科学数据摘要、用到的颜色及相关实现版本。画面缓存还纳入相机、渲染后端、材质表现和质量参数。 `draft` 用于快速迭代，严格出版审计会拒绝草稿资产。改动几何或相机后通过 IR 重建可使标注重新投影，项目锁与覆盖记录参与更新。 [缓存与锁](../sci_fig/compositor/cache.py) · [渲染审计](../sci_fig/validation/render_audit.py)

## 3. 三维投影矢量层

三维锚点先应用对象变换，再经相机投影映射到面板毫米坐标。修改相机、对象位姿或裁切位置时，由同一坐标链更新引线与叠加层。

| 叠加类型 | 规则 |
| --- | --- |
| `surface_path` | 点序列绑定对象表面，随对象和相机变换。 |
| `occluded_path` | Blender 对采样点执行场景射线检测。可见段为实线，遮挡段按配置隐藏或使用淡化虚线。 |
| `schematic_overlay` | 显式声明置顶，证据上限为 `schematic`。 |
| `dimension_line` | 指向两个真实三维端点，并标注这段距离。 |
| `scale_bar` | 要求正交投影或符合校验规则的平面标定。透视全局比例尺会被拦截。 |

裁切放大继承源视图投影，叠加点和路径应用同一裁切变换。 `chem_text` 负责 SVG 与 PPTX 中的化学上下标和行内数学斜体。 [投影](../sci_fig/projection.py) · [合成](../sci_fig/compositor/compiler.py) · [化学排版](../sci_fig/compositor/chem_text.py)

## 4. 外部 SVG 的四元审计

| 要素 | 含义与约束 |
| --- | --- |
| 原始实验数据 | 通过 `evidence[].data_file`、`sha256` 与 `source` 记录。科学数据扩展名白名单排除 SVG。 |
| 展示资产 | `external_svg` 位于 IR v1.1.0 的矢量场景组，使用相对 `params.svg_file`、`svg_sha256`、`plotting_tool`。入口校验路径、工作区边界与摘要，拦截目录遍历与符号链接外逃。 |
| 科学证据等级 | 展示摘要用于验证 SVG 文件身份。 `data_derived` 还必须绑定独立的可验证原始科学数据。 |
| 安全与出版合规 | 拒绝活动元素、外部资源、事件、DOCTYPE 和实体声明。内部 ID 和引用按排版位置隔离。以实际缩放后的字号与字体检查原生文本，并从可见填充、线色提取配色做正常视觉及 CVD 审计。转曲文字在严格审计中默认报错，显式允许时仍告警且文字可编辑性未通过验证。 |

SVG 交付件内联消毒后的矢量与原生文本。PPTX 交付件使用无头 Chrome 或 Edge 生成有效分辨率至少 300 ppi 的整图 PNG，图片名称和审计指标标明 `whole_panel_movable`。 [外部 SVG 实现](../sci_fig/backends/external_svg.py) · [色觉审计](../sci_fig/validation/color_audit.py) · [出版审计](../sci_fig/validation/publication_audit.py)

## 5. 交付与复核

| 交付 | 可操作范围 |
| --- | --- |
| `figure_editable.svg` | 分组矢量、原生文字和内联的外部矢量。三维结果以图片对应场景组或裁切视图。 |
| `figure_editable.pptx` | 原生文字、连接线和二维图形可编辑。三维渲染与外部 SVG 面板可作为整张图片移动。 |
| PDF / PNG / TIFF | PDF 保留支持的矢量和字体，混合三维结果随图嵌入。PNG 与 TIFF 是按尺寸导出的位图。 |
| `figure.project/` | 保存 Figure IR、渲染资产引用与缓存。通过源 IR、数据及相关脚本重建，也可通过编辑接口局部更新。 |

使用目标期刊配置执行严格审计，并在实际交付应用中检查显示和保存重开后的行为。视觉门禁、客户端验证与命令行审计相互补充。 [快速上手与双旗舰](../README.md) · [复核约定](../REVIEW.md)
