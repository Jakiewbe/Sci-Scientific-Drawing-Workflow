# Phase 0 技术可行性验证（PoC）实测报告与后端选型建议（v2 同口径复核版）

> **测试日期**：2026-12-13（全量清目录重跑，严格对账原始 JSON）  
> **硬件与口径**：Windows 11 x64，AMD Ryzen 5 5600（6-Core），15.9 GB RAM，**全量强制纯 CPU 模式**  
> **代码指纹**：`poc_source_sha256 = 8bcfe91e13aa0473`  
> **采样与对比口径**：Blender CPU Cycles+OIDN `16 spp` 对照 Jolteon CPU `pt 16 spp + atrous`（`512²` 测 1 冷 + 2 热取中位数；`1024²` 测 1 冷 + 1 热；`.blend` 保存已移出计时）；T03 统一 `pore_count = 24`；Sculta 全程开启 `--scene` 且 `_cutter` 已隐藏。  
> **原始数据**：[`env_manifest.json`](../poc/results/env_manifest.json)、[`phase0_raw_benchmarks.json`](../poc/results/phase0_raw_benchmarks.json)、[`phase3_edit_tests.json`](../poc/results/phase3_edit_tests.json)  
> **视觉核验样图**：[`phase0_visual_comparison.jpg`](../poc/results/phase0_visual_comparison.jpg)、[`t07_ppt_and_chrome_svg_v6.jpg`](../poc/results/t07_ppt_and_chrome_svg_v6.jpg)

---

## 1. T01–T06 四路线同口径实测数据汇总（Windows 纯 CPU）

### 1.1 几何建模阶段实测

| 场景 | Route A：`Sculta --scene`（冷 / 2次热中位 / 峰值内存） | Route B：`Python Mesh` / `ASE`（子进程耗时 / 峰值内存 / 顶点数） | 实测观察 |
| :--- | :--- | :--- | :--- |
| **T01 烧杯+液面** | `108.0 ms` / **`65.8 ms`** / `1.97 MB`（完整 3 件） | `1,643.1 ms` / `104.9 MB` / `3,724 verts`（含刻度与悬浮晶核 5 件） | Sculta 极快，但难以精细表达凹液面弯月面与刻度细节 |
| **T02 核壳剖面** | `99.5 ms` / **`101.0 ms`** / `6.64 MB`（完整 3 层，`_cutter` 已省） | `2,273.3 ms` / `161.8 MB` / `65,112 verts`（`84³` Marching Cubes） | Sculta 布尔剖切锐利且极快；Python 通用性更强 |
| **T03 多孔颗粒（统一 24 孔）** | `409.3 ms` / **`396.7 ms`** / `15.52 MB`（24 球形布尔孔） | `3,422.0 ms` / `218.9 MB` / `54,086 verts`（24 表面孔 + 空心内腔 + 连通孔道） | 同孔数下 Sculta 快 ~8.6 倍；Python SDF 可控内部贯通孔网 |
| **T04 褶皱纳米片** | **FAIL (`exit=1`, `63.2 ms`)**（无自由曲面褶皱算子） | **`2,253.0 ms`** / `108.4 MB` / `11,552 verts`（4 层水密褶皱薄壳） | 非规则自由曲面 Sculta 不支持 |
| **T05 固液反应界面** | 未适用（耦合多相场景组） | **`1,699.5 ms`** / `111.1 MB` / `15,856 verts`（含波纹电解液） | 统一坐标系构建基底 + 核壳 + SEI + 电解液 + 离子 |
| **T06 LiF 晶体+空位** | 未适用（需解析 CIF） | **`1,733.7 ms`** / `107.5 MB` / `14,100 verts`（`ASE` 解析 `lif_rocksalt.cif`） | 晶格常数 `a = 4.027 Å`（`data_derived`），空位标记分层注明为 `schematic` 叠加 |

### 1.2 渲染阶段同口径实测（统一 `16 spp` 路径追踪对照）

| 场景 | Route B：`Jolteon` CPU `fast 512²` (热中位) | Route B：`Jolteon` CPU `pt 512²` (16spp 热中位) | Route B：`Jolteon` CPU `pt 1024²` (16spp 冷 / 内存) | Route C：`Blender 4.3.2` CPU `512²` (16spp+OIDN 冷 / 热中位 / 内存) | Route C：`Blender 4.3.2` CPU `1024²` (16spp+OIDN 冷 / 热 / 内存) | Route D：`Vector2D` SVG |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **T01 烧杯** | `168.4 ms` *(不透明失败)* | `2.27 s` *(不透明失败)* | `7.59 s` / `108.5 MB` *(失败)* | `9.22 s` / **`9.38 s`** / `471.6 MB` *(清澈玻璃+阴影)* | `31.50 s` / `31.81 s` / `1119.6 MB` | `163.1 ms` / `17.8 MB` |
| **T02 核壳** | `307.4 ms` *(外壳不透明)* | `2.70 s` *(外壳不透明)* | `8.86 s` / `123.2 MB` *(失败)* | `10.76 s` / **`10.68 s`** / `511.4 MB` *(半透明外层)* | `36.29 s` / `36.25 s` / `1159.2 MB` | `195.3 ms` / `18.1 MB` |
| **T03 多孔** | **`308.1 ms`** *(可用)* | **`3.31 s`** *(可用)* | **`11.59 s`** / `120.5 MB` *(可用)* | `7.58 s` / `7.44 s` / `504.1 MB` | **`27.12 s`** / `29.32 s` / `1152.6 MB` | `195.0 ms` / `18.4 MB` |
| **T04 纳米片** | **`218.7 ms`** *(偏哑光)* | **`2.75 s`** *(偏哑光)* | **`8.95 s`** / `109.6 MB` | `6.81 s` / **`6.69 s`** / `476.0 MB` *(高光质感优)* | **`22.88 s`** / `23.05 s` / `1123.1 MB` | — |
| **T05 界面** | `227.6 ms` *(电解液全遮挡)* | `1.45 s` *(全遮挡失败)* | `5.53 s` / `111.7 MB` *(失败)* | `6.68 s` / **`6.66 s`** / `479.4 MB` *(透明耦合极佳)* | **`21.90 s`** / `23.83 s` / `1127.8 MB` | `146.4 ms` / `17.3 MB` |
| **T06 晶体** | **`182.0 ms`** *(极清晰)* | **`1.65 s`** *(极清晰)* | **`6.55 s`** / `110.4 MB` *(极清晰)* | `6.15 s` / `6.04 s` / `477.7 MB` *(含半透明空位光晕)* | **`18.79 s`** / `18.57 s` / `1125.8 MB` | — |

### 1.3 量化验收指标对照结果

| 目标指标 | 目标值 | `Jolteon CPU` 实测 | `Blender 4.3.2 CPU (16 spp + OIDN)` 实测 | 结论 |
| :--- | :--- | :--- | :--- | :--- |
| 单图元低分辨率预览（`512²`） | `< 3 s` | **`0.17–0.31 s`**（仅 `fast` 模式达标；`pt` 模式 T03 为 `3.31 s` 略超 3 s） | `6.04–10.68 s` — **未达 3 s，可接受** | Jolteon `fast` 快览优势显著；Blender 适合正式出图 |
| 单图元正式渲染（`1024²`） | `< 30 s` | `5.53–11.59 s` — **仅 T03/T04/T06 画面有效；T01/T02/T05 透明失败** | **4/6 项 `< 30 s`（18.8–27.1 s）**；复杂双层玻璃 T01/T02 为 `31.5–36.3 s` | Blender CPU 16 spp+OIDN 多数常规场景已落入 30 s 内 |
| 常规图元峰值内存 | `< 2 GB` | **`30–123 MB`** — **远优于目标** | **`472–1159 MB`** — **全部达标** | 16 GB 内存无独显笔记本可稳定运行 Blender CPU |
| 透明介质/玻璃折射画质 | 出版级可用 | **FAIL**（glTF `BLEND` 不透明；即使 `.jolt` 显式覆盖 `trans=0.92` 仍仅 45.3% 收敛、`noise_p95=0.438`） | **PASS**（Cycles + OIDN 无噪点折射 + 圆形无边界接触阴影） | **决定性分水岭** |

---

## 2. T07 端到端交付、守卫测试与 8 项局部编辑验收结果

- **负例与回归守卫测试（[`test_phase0_guards.py`](../poc/tests/test_phase0_guards.py)）**：全部通过，覆盖 `Fe_3O_4@C` / `H_2O` / `Li^+` 分词（断言 `O` 绝不进入下标）、`A→B→A` 缓存回退防错图、渲染失败防污染、11 项 `validator.py` 科学证据分级与徽章负例（含 `effective_group_evidence_tier` 取 `min(实体, 节点)` 防强标、防自关硬约束与 `min_font_pt >= 6.0`、防 `..` 路径穿越、强制方形分辨率、画面文本夸大词拦截与 `unconfirmed` 防误伤）、PPTX `prstDash="dash"` 虚线校验、`render_cache` 路径脱敏、连线压边硬拦截、`locked_objects` 校验以及退化相机投影快速失败。
- **T07 干净冷启动编译（严格来自 [`phase3_edit_tests.json`](../poc/results/phase3_edit_tests.json)）**：
  - `baseline_blender_cold`（Blender CPU `24 spp + OIDN`，4 场景组）：`49,070.49 ms`（4 组全量渲染）。
  - `backend_swap_jolteon_cold`（Jolteon CPU `16 spp`，同一科学 IR）：`12,961.45 ms`（仅用于验证后端解耦可替换性；注意 T01/T02/T05 存在上述已知透明材质限制）。
- **双端真实渲染验证**：
  - **真机 Microsoft PowerPoint COM**（`POWERPNT.EXE`）：打开 `t07_showcase.project/figure_editable.pptx`（57 形状：4 张透明 3D 图元、46 原生文本框、13 处上下标且 `bad_subscript_containing_O = []`、3 条 `stCxn/endCxn` 绑定连接器且 `dashed_connectors = 1`）与 `t07_vector2d.project/figure_editable.pptx`（81 原生矢量形状）并导出 PNG（`exit=0`）。
  - **真机 Google Chrome Headless**：渲染 `t07_showcase.project/figure_editable.svg`（`exit=0`），与 PowerPoint 导出图合并输出至 [`t07_ppt_and_chrome_svg_v6.jpg`](../poc/results/t07_ppt_and_chrome_svg_v6.jpg)，肉眼确认两端 `Fe₃O₄@C`、`FeCl₃·6H₂O`、`Li⁺` 上下标正常、`O` 未下沉、`Schematic`/`Proposed` 证据徽章清晰、`Lithiation` 虚线箭头双端一致、卡片间隙（19 mm）内连线文字零压边。
- **未验证项如实声明**：本机未安装 Adobe Illustrator（SVG 尚未在真实 AI GUI 中打开终验）；尚未组织外部科研用户盲评；未测试 Windows Vulkan GPU 路径。

| 编号 | 局部编辑测试项 | 实测结果 | 原始 JSON 核对数据（`phase3_edit_tests.json`） |
| :--- | :--- | :--- | :--- |
| **E1** | 核壳颗粒外壳增厚 30% | **PASS** | 仅重渲 `grp_step2`（`12,961.36 ms`），`grp_step1/3/4` 命中缓存 |
| **E2** | 修改 `core_material` 语义色并联动图例 | **PASS** | 仅重渲引用该色的 `grp_step2/4`，`grp_step1/3` 命中缓存，图例同步为 `#8E44AD` |
| **E3** | 旋转 `grp_step2` 相机方位角 `+25°` | **PASS** | `anc_shell_rim` 从 `(80.0, 37.77)` 自动投影跟随至 `(75.48, 38.96)` mm（Δ = `4.674 mm`），与 Blender 原生 `world_to_camera_view` 独立真值完全重合（`oracle_max_uv_err = 0.0`），落点像素 `[315, 272]` 实测 `alpha = 255` |
| **E4** | 下移 `node_step2` 2.5 mm 检查连接线 | **PASS** | **0 组重渲**，3 条 PPTX `stCxn/endCxn` 绑定连接器保持完整附着 |
| **E5** | 修改化学式与上下标（`Co_3O_4@NC`） | **PASS** | **0 组重渲**，SVG 含 `baseline-shift="sub">3</tspan><tspan>O</tspan>`，PPTX 13 处上下标且 `bad_subscript_containing_O = []` |
| **E6** | 锁定 `node_step1` 写入手工标题与 `y_mm=24.5` 后替换 `obj_porous` | **PASS** | 仅重渲 `grp_step3`，SVG 同时保留 `Custom Manual Title` 与 `y="24.50"` |
| **E7** | 同一 `Figure IR` 切换 `hybrid_3d → vector_2d` | **PASS** | `101.77 ms` 产出纯 2D 矢量 SVG 与 81 形状原生 PPTX |
| **E8** | 重启后从磁盘 `figure.project/` 加载续编 | **PASS** | 重新编译 SVG SHA-256 位级一致（`5215e9b840e4cf14`），续编 0 组重渲并保留手工覆盖 |

---

## 3. 基于同口径实测的最终后端选型建议与 Phase 1 前置债

1. **正式高保真渲染默认后端：`Blender 4.3.2+`（Headless CPU Cycles + OpenImageDenoise，默认 16–24 spp）**
   - 在 16 GB 内存 CPU 模式下，16 spp + OIDN 的 `1024²` 多数场景在 `18.8–27.1 s`（复杂玻璃 `31.5–36.3 s`），峰值内存 `1.12–1.16 GB`，是唯一通过玻璃折射、半透明耦合场景与柔和阴影验收的引擎。
   - **许可隔离要求**：`blender_runner.py` 因 `import bpy`，对外分发须采用 GPL 兼容许可，与上层 MIT/Apache 架构通过 CLI + JSON 契约保持清晰边界。
2. **快速交互预览 & 不透明结构加速后端：可选挂 `Jolteon CPU`**
   - 仅限不透明固相/晶格场景与构图快览（`fast 512²` `168–308 ms` / `~35 MB`）；在 Issue #29 与 CPU 折射降噪解决前，禁止用于透明玻璃/液相/电解液正式渲染。
3. **几何建模主力路线：`Python Mesh`（`numpy`/`trimesh`/`skimage`）+ 科学数据库（`ASE`/`RDKit`）为主，`Sculta`（`--scene` + `_` 工具体规范）与 `Blender` 按场景互补**。
4. **进入 Phase 1 须优先解决的设计债**：
   - 科学文字单一事实源（SSOT）：由 `scientific_entities` 与 `scientific_relations` 自动派生画面节点/连线默认文案，避免手抄两份；
   - 多成员 `scene_group` 联合建模与渲染契约（目前 Phase 0 显式限制单复合生成器对象）；
   - `T_object` 局部到世界变换矩阵接入 `projection.py`，并在真机 Illustrator 环境下完成 SVG 图层与字体终验。
