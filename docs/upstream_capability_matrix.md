# 上游引擎与工具链能力矩阵（Phase 0 实机核实 · v2 复核版）

> **核查与实测日期**：2026-12-13  
> **实测平台**：Windows 11 x64，AMD Ryzen 5 5600（6-Core），15.9 GB RAM，**强制纯 CPU 模式**  
> **代码指纹**：`poc_source_sha256 = 8bcfe91e13aa0473`（详见 [`env_manifest.json`](../poc/results/env_manifest.json)）  
> **四态标记定义**：
> - **已验证**：本机实跑产出可检查文件并经脚本与视觉核验通过。
> - **部分支持**：可运行但存在明显边界限制、画质缺陷或需特定绕过方案。
> - **不支持**：实测报错、缺失核心能力或输出明显不符合科研要求。
> - **未验证**：本机缺少对应商业软件或未覆盖该路径，如实标注不臆断。

---

## 1. 上游仓库、版本锁定、许可与部署开销

| 上游项目 | 仓库 / 版本 | 锁定 Commit / Release | 许可证 | Windows 预编译包 | 实测本机体积 | 法律与工程边界（已核实官方文档） |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Sculta** | `wrong-nebula/sculta` | `e6abfe4393e367d77213e9663e30d0542ac92b38`（最新 Release `v0.4.6`） | **GPL-3.0** | **无**（Release 仅提供 Linux `musl`；Windows 须 `cargo build` 或 npm WASM） | `sculta.exe` **4.28 MB**（编译耗时 1m 54s） | 只能通过独立可选 CLI/MCP 子进程调用，严禁静态链接进宽松许可内核 |
| **Jolteon** | `wrong-nebula/jolteon` | `211fdc43be42782a6597f5432a77b14f6e5b5b29`（无 Release） | **MIT** | **无**（Releases 为空；Windows 须 `cargo build`） | `jolteon.exe` **1.59 MB**（编译耗时 49.5s，零外部 crate） | 许可友好，但项目刚创建不久且高频迭代，API 与渲染特性尚未稳定 |
| **Blender** | Blender Foundation | `4.3.2`（`32f5fdce0a0a`） | **GPL-3.0** | **有**（官方 Portable ZIP / 安装包） | 安装目录 **1000.93 MB** | **经 `blender.org` 官方 FAQ 核实**：任何公开发布且 `import bpy` 的脚本（如 `blender_runner.py`）属于 Blender 衍生作品，对外分发须采用 **GPL 兼容许可**；但通过 JSON/CLI 进程边界调用它的上层核心引擎以及生成的 3D 模型/渲染图/SVG/PPTX 资产**不受 GPL 传染** |
| **Python 科学栈** | `poc/.venv`（CPython 3.12） | `trimesh 5.2.5`, `ase 3.30.0`, `python-pptx 1.0.2`, `scikit-image 0.26.0` | MIT / BSD / LGPL | **有**（wheel） | `.venv` **269.58 MB** | 承载 Figure IR、程序化网格、CIF 解析与 SVG/PPTX 混合合成 |

---

## 2. 关键上游 Issue / PR 现场实测核对

| 上游项目 | 编号 / 现象 | 实测结论 | 对科研绘图的影响 |
| :--- | :--- | :--- | :--- |
| **Jolteon** | **Issue #29**：`Materials with alphaMode BLEND render fully opaque, with no warning` | **已复现（严重阻断）**：T01 玻璃烧杯、T02 外层壳与 T05 透明电解液均被渲染为 100% 不透明灰块，`--strict` 报 `VIS_OK` 失败（`exit=1`） | 标准 glTF 透明科研场景无法直接出图 |
| **Jolteon** | 公平绕过探针：`.jolt` 中显式 `mat(..., from="beaker_glass", trans=0.92, ior=1.47)` + 原生 `.jolt` 玻璃柱体 | **部分支持（CPU 噪点不达标）**：显式覆盖 `T01.glb` 耗时 `2.93 s`，但 16 spp CPU 收敛率仅 `45.3%`（`noise_p95=0.438`）；原生玻璃柱体同样存在明显黑白椒盐噪点 | 缺少 macOS `MetalRR` 神经重建时，CPU 折射噪点不可接受 |
| **Jolteon** | **Issue #30**：`Windows: Blender bridge fails with WinError 123` | **本机未触发（`exit=0`，1.68 s）**：传入 `BLENDER_BIN` 渲染 `T01_untimed.blend` 通过，但仍依赖本机安装完整 Blender | `.blend` 桥接并非零 Blender 依赖方案 |
| **Jolteon** | **Issue #34 / #36**：Windows Vulkan 后端 SPIR-V 过期 | **未实测 GPU**（Phase 0 强制纯 CPU 模式） | Windows 端即使有独显，当前 Commit 也不能指望 Vulkan GPU 稳定加速 |
| **Jolteon** | CLI 行为怪癖：`jolteon eval --help` 阻塞等待 stdin | **已复现**：`eval` 不识别 `--help` 并挂起读 stdin | 工程封装必须使用白名单参数并关闭 stdin |
| **Sculta** | 多物体导出行为（`--scene` + `_` 前缀） | **已验证绕过**：不加 `--scene` 只导出最后零件；加 `--scene` 并将布尔工具体命名为 `_cutter` 后，T01（烧杯+液面+搅拌子）与 T02（核+中壳+外壳）均可完整导出（66–101 ms） | 适配器必须强制传入 `--scene` 并规范工具体 `_` 前缀 |
| **Sculta** | 自由曲面/褶皱薄膜表达（T04） | **不支持**：无高度场/自由曲面褶皱算子，且 `bevel()` 强依赖字符串选择器（`exit=1`） | 不适合二维褶皱纳米片、柔顺生物膜等非规则形貌 |

---

## 3. 分能力四态矩阵（基于 Windows CPU 同口径实测）

| 能力维度 | Route A (`Sculta --scene`) | Route B (`Python Mesh/ASE` + `Jolteon CPU 16spp`) | Route C (`Blender 4.3.2 CPU 16spp+OIDN`) | Route D (`Vector2D SVG / PPTX`) |
| :--- | :--- | :--- | :--- | :--- |
| 规则硬表面 / 布尔剖切（T01, T02） | **已验证**（热中位 65.8–101.0 ms, 2–7 MB） | **已验证**（1.64–2.27 s 建模） | **已验证**（直读 GLB 或原生 `bpy`） | **已验证**（SVG + PPTX 原生剖面） |
| 连通多孔颗粒（T03，统一 24 孔） | **已验证**（热中位 396.7 ms, 15.5 MB，布尔孔锐利） | **已验证**（3.42 s SDF 含内腔连通孔道） | **已验证**（512² 7.44 s / 1024² 27.12 s） | **已验证**（2D 剖面示意） |
| 自由曲面褶皱纳米片（T04） | **不支持** | **已验证**（2.25 s 建模；Jolteon 偏哑光） | **已验证**（512² 6.69 s / 1024² 22.88 s，高光与层间阴影自然） | **部分支持**（仅 2D 简化示意） |
| 真实玻璃折射与半透明介质（T01, T02, T05） | **不支持**（仅灰模预览） | **不支持**（glTF `BLEND` 全不透明；显式 `trans` 覆盖 CPU 仅 45.3% 收敛噪点重） | **已验证**（512² 6.66–10.68 s，无噪点折射 + 圆形无边界接触阴影） | **已验证**（2D 半透明矢量填充） |
| 真实 CIF 晶体与缺陷（T06） | **不支持** | **已验证（优异）**（`ASE` 1.73 s + Jolteon `fast 512²` 182 ms / `pt 1024²` 6.55 s，~110 MB） | **已验证**（512² 6.04 s / 1024² 18.79 s，含半透明空位光晕） | **未验证** |
| 透明底 RGBA Alpha 输出 | **部分支持**（预览灰模） | **已验证**（真 RGBA，无影棚接触阴影） | **已验证**（`film_transparent` + 圆形 `is_shadow_catcher` 无方框边界） | **已验证** |
| 原生 PowerPoint 编辑验证 | — | — | — | **已验证**（真实 `POWERPNT.EXE` COM 打开并导出 3D 混合与 2D 矢量双模态样图：57/81 形状、13 处无误上下标、3 条 `stCxn/endCxn` 绑定连接器） |
| 真实浏览器 SVG 渲染验证 | — | — | — | **已验证**（真实 `chrome.exe --headless=new` 渲染 `figure_editable.svg`，视觉确认 `<tspan baseline-shift="sub|super">` 与 `Fe₃O₄`/`H₂O`/`Li⁺` 排版准确） |
| 真实 Adobe Illustrator 实机打开验证 | — | — | — | **未验证**（本机未安装 Adobe Illustrator，须在安装 AI 的环境补验） |
