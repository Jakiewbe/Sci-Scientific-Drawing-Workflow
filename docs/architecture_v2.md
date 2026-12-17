# 面向 AI Agent 的科研插图基础设施 — 修订技术蓝图（v2）

> **定位**：`Agent-native Scientific Illustration Infrastructure`（面向 AI Agent 的、科学语义驱动的、可复现且可编辑的科研插图生成基础设施）。  
> **状态**：Phase 14 已落地收敛 — `Figure IR v1.1.0` + `Render Scene IR` 正式上线；支持官方 `bpy` 轻量运行时与 Blender CLI、隔离常驻 Cycles / Intel OSPRay 3.2 (+OIDN) 子进程渲染、原生解析球体（`crystal_cif` SSOT / `ion_cluster`）、`draft`/`publication` 分流与噪声/锐度质量门禁、`sci-fig install-runtime` 显式校验安装，以及 12 个跨学科/三大期刊旗舰项目真机 QA（本文档第 2–5 节保留初始架构设计脉络以供对照）。

---

## 1. 产品定位与核心原则

本项目**不是**某款 3D 渲染器的科研套壳，也**不是**静态科研元件素材库，而是建立从**科学语义 → 视觉表达 → 确定性工程交付 → 持续局部修订**的完整协议与执行基础设施。

### 1.1 核心职责边界（吸取确定性科研管线经验）
- **Agent（主责创造与科学判断）**：理解论文/实验记录与科学问题、界定科学结论边界、决定表达形式（2D / 2.5D / 3D / 混合）、构图叙事、配色语义与审美评审；发出局部修改指令。
- **Skills（知识与方法论指导，不包揽执行）**：拆分为科研推理、视觉设计、领域知识与质量审查四类可插拔模块；提供方法框架、出版规范、设计原则与审核清单，不硬编码单一画风。
- **Engine（确定性执行、隔离编译与质量验证）**：维护 `Figure IR`、探测并调度几何/渲染/专业数据后端、执行 3D–2D 投影与碰撞检测、产出分层可编辑交付物、维护稳定 `Object ID` 与局部增量重渲染、记录完整溯源信息。

### 1.2 两种执行模式
- **Standard Mode（默认）**：基于经过验证的 L0–L3 参数化生成器、确定性编译器与标准合成管线，确保高稳定性与完全可复现。
- **Extension Mode（受控逃生舱）**：当资产与生成器无法覆盖特定非标科研结构时，允许 Agent 编写受隔离、限资源的自定义几何脚本（Python Mesh / Blender Python / Sculta-Pipe），经几何与视觉校验通过后纳入当前工程，并可选择性沉淀为可复用资产。

### 1.3 产品目标重述（取代“零 AI 味”）
1. **可控视觉表达**：视觉风格、抽象层级与构图由科学表达目标驱动，而非固定模板或黑盒生图。
2. **确定性几何生成**：关键结构由参数化程序或真实科学数据驱动，杜绝不可控结构幻觉。
3. **科学来源可追溯**：强制区分真实数据、示意表达与假设表达，完整保存输入数据、版本、随机种子、脚本与人工修改记录，并提示核查目标期刊政策。
4. **完整人工编辑能力**：明确分级交付（二维原生编辑 / 三维参数编辑 / 完整源工程复现），局部修改不破坏已有人工美化成果。

---

## 2. 五层解耦系统架构（L1–L5）

```text
用户需求 / 论文 Methods / 手绘草图 / 科学数据 (CIF/PDB/CSV) / 参考图
        │
        ▼
[L1 · Scientific Semantics]  Agent + Scientific/Domain Skills
  抽提科学实体、过程/因果关系、证据等级 (data_derived | schematic | hypothetical)、硬约束
        │
        ▼
[L2 · Visual Direction]      Agent + 独立 Design Skills (9 模块)
  决定视觉叙事、阅读动线、表达模态 (2D / 2.5D / 3D / 混合)、构图留白、颜色语义与 lookdev
        │
        ▼
[L3 · Figure IR (核心协议层，完全独立于具体建模器/渲染器/导出格式)]
  Entities · Relations · Evidence · Geometry · SceneGraph · VisualGrammar
  Layout · Anchors (3D↔2D) · Constraints · Provenance · EditState (Object ID + Locks)
        │
        ├──► [几何后端适配器]    Sculta | Python Mesh (trimesh/numpy) | Blender | 原生 2D 矢量
        ├──► [专业数据适配器]    RDKit (分子式) | ASE/pymatgen (CIF 晶体) | MolecularNodes (PDB) | 外部 SVG
        └──► [渲染后端适配器]    Jolteon (CPU/GPU) | Blender (EEVEE/Cycles) | 原生 2D 矢量渲染
        │
        ▼
[L4 · Hybrid Compositor]
  支持 Asset-level / Scene-group-level / Full-scene 三种渲染粒度
  3D→2D 相机投影锚点映射 · 对象绑定连接线 · 化学式排版 · 增量局部更新 (保留 EditState)
        │
        ▼
[L5 · Quality Assurance]     失败时定向退回对应层局部修订，禁止整图盲目重来
  科学一致性审核 · 几何/拓扑校验 · 渲染/构图审核 · 视觉审美审核 · 导出与编辑完整性审核
        │
        ▼
分层交付物：figure.svg · figure.pdf · figure.pptx · figure.png/tif · figure.project/ · 源3D资产
```

---

## 3. 核心资产：Figure IR 规范（v0 设计）

`Figure IR` 是整个项目的第一公民与长期壁垒，采用严格版本化 JSON Schema（`poc/figure_ir/schema_v0.json`），确保任何上游引擎的替换或停更不影响上层科学蓝图与工程资产。

| IR 模块 | 核心职责 | 关键字段示例 |
| :--- | :--- | :--- |
| `meta` | 工程元信息与出版目标 | `ir_version`, `figure_id`, `canvas_mm`, `target_venue`, `dpi` |
| `scientific_entities` | 科学实体与属性 | `id`, `name`, `formula`, `kind`, `evidence_type`, `properties` |
| `scientific_relations` | 转化、迁移、因果与空间关系 | `id`, `source_id`, `target_id`, `relation_type`, `conditions`, `evidence_type` |
| `evidence` | 科学证据与来源台账 | `id`, `tier` (`data_derived` \| `schematic` \| `hypothetical`), `source_ref`, `constraints`, `disclaimer` |
| `visual_direction` | 视觉决策（软约束，由 Agent 自主设定） | `narrative_flow`, `modality` (`2d` \| `2.5d` \| `3d` \| `hybrid`), `abstraction_level`, `color_semantics`, `lookdev` |
| `geometry_nodes` | 后端无关的参数化几何或数据引用 | `object_id`, `entity_id`, `generator` (`L0`–`L3` / `cif` / `custom`), `params`, `seed`, `preferred_backend` |
| `scene_groups` | 渲染粒度与三维场景层级 | `group_id`, `render_granularity` (`asset` \| `scene_group` \| `full_scene`), `member_object_ids`, `camera`, `lighting`, `passes` |
| `layout` | 二维画布组织、分组与元素排布 | `panels`, `nodes` (`x_mm`, `y_mm`, `w_mm`, `h_mm`, `z_index`), `connectors` (绑定 `from_id`/`to_id` + 端口), `annotations` |
| `anchors` | 三维局部点到二维标注的投影锚点 | `anchor_id`, `object_id`, `group_id`, `local_3d` `[x,y,z]`, `projected_2d` `[u,v]`, `label_ref` |
| `constraints` | 硬约束与软约束分离 | `hard` (化学式正确、零文字重叠、字号下限、不越界、证据等级不越权), `soft` (配色、构图、写实度) |
| `provenance` | 完整可复现与科研诚信记录 | `engine_versions`, `upstream_commits`, `seeds`, `generated_scripts`, `journal_ai_policy_notice` |
| `edit_state` | 增量修改与人工美化保护 | `locked_objects`, `user_overrides` (按 `object_id` 存位置/文案/样式覆盖), `content_hashes`, `revision_history` |

### 3.1 科学证据三级强制标注
每个 `scientific_entities` 与 `geometry_nodes` 必须显式标注其 `evidence_type`：
- **`data_derived`**：直接来源于 CIF / PDB / 实验表征 / 模拟轨迹，编译时锁定几何不变量（晶格常数、空间群、拓扑连接），禁止审美层擅自扭曲。
- **`schematic`**：示意性结构或过程，明确不宣称真实形貌或精确尺寸分布。
- **`hypothetical`**：待验证机理或理论假设，不得在文案或标注中自动升格为已证实结论。

---

## 4. 建模后端与渲染后端解耦路由

彻底放弃“打包绑定某一套引擎”的做法，改为按**对象几何特征 + 机器能力探测 + 质量要求**独立路由：

| 科研对象类别 | 候选几何/数据后端 | 候选渲染后端 | 备注 |
| :--- | :--- | :--- | :--- |
| 烧杯、反应釜、管式炉、规则器件 | `Sculta` / `Blender` / `Python Mesh` | `Jolteon` / `Blender` | 需在 Phase 0 实测透明玻璃折射表现 |
| 规则电极堆叠、核壳剖面 | `Sculta` / `Python Mesh` / `Blender` | `Jolteon` / `Blender` / `Vector2D` | 剖切后需保留局部 3D 锚点 |
| 随机多孔颗粒、微球阵列 | `Python Mesh` / `Blender` | `Jolteon` / `Blender` | 须通过 `seed` 保证复现 |
| 弯曲纳米片、纤维网络、自由曲面 | `Python Mesh` / `Blender` | `Jolteon` / `Blender` | 重点对比自由曲面平滑度与内存 |
| 晶体结构、晶面与缺陷 | `ASE` / `Python Mesh` | `Jolteon` / `Blender` | 强制 `data_derived` 晶格校验 |
| 化学分子结构式 | `RDKit` | 原生 `SVG` 矢量 | 禁止用 3D 渲染或生图画二维键线式 |
| 蛋白质与生物大分子 | `MolecularNodes` (后续阶段) | `Blender` | 保持接口预留，首期不展开 |
| 高度抽象机理图 / 剖面反应前沿 | 原生 2D 几何 | `Vector2D` (`SVG`) | 不强行 3D 化 |

> **后端选型铁律**：Phase 0 实测完成前，**不将 `Sculta + Jolteon` 锁定为默认后端，也不将 `Blender` 降级为边缘可选后端**；最终默认路由由 Windows CPU 实测能力矩阵决定。

---

## 5. 独立的科研视觉设计体系（Design Skills）

将科研审美从底层渲染参数中彻底剥离，拆分为 9 个独立 Design Skills（仅作决策指导，不锁死单一配色或风格）：

1. `visual-narrative`：阅读动线（L→R / S 型 / 宏观→微观递进）、因果凸显与主次信息层级。
2. `composition-design`：画幅比例（单栏 85 mm / 双栏 180 mm）、视觉重心、群组对齐与留白节奏。
3. `visual-abstraction`：按科学问题决定写实 3D、2.5D 等轴测、2D 剖面或跨尺度混合表达（例如反应前沿与离子迁移优先评估 2D 清晰剖面而非复杂折射 3D）。
4. `semantic-color`：建立“物质/相态/电荷/能量状态 → 色彩”语义映射及色盲安全（CVD）检查，不把 NPG/Morandi 混同为期刊硬规范。
5. `scientific-lookdev`：材质、光照、景深、阴影与轮廓线决策。
6. `typography`：字号下限（如 6–8 pt）、衬线/无衬线规范、化学式上下标与数学符号规范。
7. `reference-analysis`：解构用户提供参考图的构图、信息密度与视觉语法（只提取设计规律，不像素抄袭）。
8. `visual-critique`：基于渲染预览图做结构化盲审与定向返修建议。
9. `publication-compliance`：核对目标期刊（如 Nature/ACS/Elsevier）对图幅、分辨率、可编辑字体与 AI 披露政策的要求。

---

## 6. 混合分层合成、3D–2D 锚点映射与可编辑交付分级

### 6.1 三种渲染粒度
- **`asset`（独立元件级）**：烧杯、离心机、管式炉等独立流程节点，逐件透明底渲染，支持单件增量重渲。
- **`scene_group`（场景组级）**：颗粒与基底、固液反应界面、多壳层剖面等存在共同接触阴影、反射、折射和遮挡的局部耦合体，在统一三维场景内联合渲染，并导出深度/对象遮罩（或分组图元）。
- **`full_scene`（完整场景级）**：大范围强耦合透明体系或复杂空间穿插场景。

### 6.2 3D–2D 标注锚点投影映射
对场景中任一需标注的三维局部特征点 $p_{\mathrm{3D}}$，引擎在渲染时同步计算精确的相机投影矩阵：
$$p_{\mathrm{2D}} = \Pi_{\mathrm{camera}}(T_{\mathrm{object}} \, p_{\mathrm{3D}})$$
并把归一化坐标写入 `Figure IR.anchors`，再映射到 2D 矢量图幅坐标系。当相机角度或物体位姿变更时，标注引线端点自动跟随更新；二维流程连接线统一绑定对象端口 ID，而非死坐标。

### 6.3 交付格式与可编辑能力分级（诚实口径）

| 交付文件 | 明确产品定位 | 二维文案/箭头/移动 | 三维参数/相机/光照 | 局部增量重渲 |
| :--- | :--- | :--- | :--- | :--- |
| `figure.svg` | 通用可编辑混合矢量文件（含语义 `<g id="...">` 分组，**不等同于原生 `.ai` 图层工程**） | 支持（需核验字体保留与上下标） | 不支持 | 需经项目引擎重编译 |
| `figure.pptx` | 原生二维排版编辑文件（原生形状、连接器、文本框 + 独立透明 3D 图元） | 完全原生支持 | 不支持 | 需经项目引擎重编译 |
| `figure.pdf` | 高保真出版与跨平台交换文件（**不等同于勾选 Preserve Illustrator Editing Capabilities 的 `.ai` 源工程**） | 有限支持 | 不支持 | 需经项目引擎重编译 |
| `figure.png / .tif` | 终稿位图交付（300–600 DPI） | 不支持 | 不支持 | 不支持 |
| `figure.project/` | 完整可复现源工程（`figure_ir.json` + 参数脚本 + 缓存哈希 + 覆盖记录） | 支持 | 支持 | **原生支持（增量缓存，不覆盖锁定/手工修改项）** |
| `.blend` / `.glb` / `.sculta` | 对应后端三维源资产 | — | 支持（在对应 3D 软件内） | — |

### 6.4 资产演进策略（L0 → L1 → L2 → L3）
不提前堆砌庞大静态元件库，按 **L0 基础原语 → L1 通用程序化生成器（多孔/壳层/剖切/褶皱薄膜/阵列） → L2 科研语义元件（核壳颗粒/反应界面/缺陷晶胞） → L3 具体设备模板（烧杯/反应釜/管式炉）** 顺序由真实案例驱动沉淀。
