# 三分钟上手科研建模

SciDrawing 0.3.0 是开放式科研绘图工作流与合成、审计框架。可以直接使用外部图片、三维模型和科学数据，也可以选用原有 18 个模型与 42 个 2D 原语，或仅参考访谈和审稿规范。

## 开放式多路线工作流

复杂仪器与局部结构可先在 Blender、C4D 或其他合适工具中制作无字底图。用 `layout: free_canvas` 和 `model: image` 铺底，真实照片按需圆裁，在 `overlays` 中放置可编辑文字、曲线箭头、圆环和标尺。实物图层仍是图片。已有网格选 `mesh`，已有 CIF 或纯矢量图选 `crystal`、`plot_svg`。常规结构可直接用快速积木。自行绘制时也可只做科学访谈、证据分级和终稿检查。

[完整示例](../examples/journal_benchmark_open/06_bilingual_process_3d/flow.yaml) 中的微距视图均为模拟素材，不能作为实验数据。在仓库根目录运行以下命令。

```powershell
scidrawing flow build examples/journal_benchmark_open/06_bilingual_process_3d/flow.yaml --out build/tandem_3d --quality final
scidrawing audit build/tandem_3d --journal nature_double --strict
```

- 选 `layout: mechanism_canvas` 或 `layout: free_canvas` 和 `canvas: [180, 100]`。步骤与覆盖层按整数 `z_index` 从低到高绘制，同层保持声明顺序。无边距底图使用 `x: 0, y: 0, w: 1, h: 1, chrome: none, label_position: none`。字体支持西文出版字体和 `cjk_font_family: SimSun` 等中文字体配对。
- `image_file` 支持 PNG、JPEG、TIFF 和 WebP。相对路径以配置所在目录为根，禁止绝对路径和父目录跳转。原件及 SHA-256 自动保存在项目中。`contain` 等比完整展示，`cover` 居中裁切，`fill` 拉伸。圆窗推荐 `clip: circle, fit: cover`。非正方形视窗仍按真圆裁切，椭圆视窗使用 `clip: oval`。原图局部可用 `crop_uv: [u0, v0, u1, v1]`。圆角用 `clip: rounded, corner_radius_mm: 2`，边线用 `border_color` 和 `border_width_pt`。
- `photo` 默认绑定实拍证据，`image` 默认 `external_figure` 和 `schematic`。仅 `photo`、`microscope` 可声明 `data_derived`。AI 底图用 `ai_baseplate`，无字渲染用 `render_3d`。切勿用示意图替代原始数据。按实际显示尺寸检查每幅图，低于 300 PPI 时按审计建议补足像素。
- `mesh_file` 支持 GLB、glTF、OBJ、STL，使用 3D 风格。附属文件放在同目录或子目录。`auto_center`、`normalize_scale` 和 `preserve_materials` 默认开启，最长边归一为 2 个场景单位。可用 `material_override: '#789ABC'` 统一着色。三维锚点使用处理后的局部坐标。
- `overlays` 的 `type` 可用 `text`、`arrow`、`divider`、`box`、`ring` 、`scale_bar`、`elbow_callout`、`legend`、`colorbar` 和 `zoom_connector`。文本支持多行、对齐、半透明圆角底框和 `halo`。箭头支持虚线、双向和 `bend_mm` 曲线。每个坐标默认在 0–1 内按比例，其他值为毫米。用 `unit: mm` 可消除歧义。用 `CO_{2}`、`Fe^{3+}` 和 `$x$` 表达上下标和斜体。

已有 PNG、JPEG、WebP、TIFF、SVG、PDF 或 PPTX 成品无需 YAML，直接运行 `scidrawing review figure.pptx`、`scidrawing review figure.svg` 或 `scidrawing review figure.png`。

MCP 对应工具为 `review_external_figure`，传入工作区相对路径 `figure_file` 和可选的 `journal`、`target_width_mm`。位图默认按目标栏宽换算，文件自带 DPI 单独报告。PPTX 默认按幻灯片上的实际尺寸检查。可用 `scidrawing review figure.png --target-width-mm 150 --board check.jpg --out report.json` 同时保存双底色拼图和 JSON。

`canvas_preset` 支持 `nature_single`、`nature_double`、`thesis_a4`、`slide_16x9`。显式 `canvas` 优先。多行文本用 YAML 的 `|-`，也可用双引号和 `\n`。指定 `w_mm` 可在词间或汉字间换行。`head_size` 是箭头端点倍率，PowerPoint 对应小、中、大三档。`label_offset_mm: [dx, dy]` 单独移动标签。比例尺的 `length_mm` 是排版长度，实际物理含义需要原图标定。

## 1. 准备环境

在仓库根目录打开 PowerShell。首次安装需要 Python 3.12、项目依赖和 Blender Cycles。可以使用已安装的 Blender，或按 [README](../README.md) 的运行时说明安装 bpy。矢量图转透明 PNG、带投影路径的素材、组合 PNG 和 PDF 还需要本机 Chrome 或 Edge。制作 PPTX 无需启动 PowerPoint。

```powershell
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
.venv/Scripts/python.exe -m pip install -e . --no-deps
.venv/Scripts/scidrawing.exe probe
```

SciDrawing 的主命令是 `scidrawing`，`sci-fig` 为兼容别名，已有脚本可继续使用。以下命令从仓库根目录执行。激活虚拟环境后可省略 `.venv/Scripts/` 和 `.exe`。

面对尚未整理的科研想法，先让 Agent 读取 `sci-fig://skills/figure-grill-interview`，按 Figure Brief 访谈协议确认核心论点、证据等级、期刊尺寸和读者视线路径。需要比较方案时，可用 `explore`、`inspect_render`、`pick` 和 `--set`，再用 `paper_style.yaml` 复用风格。

## 2. 做一颗可剖切的包覆颗粒

例如对助手说「画一颗多孔氧化物微球，碳壳剖开四分之一。内核橙色，外壳蓝灰色，白底幻灯片上要看清孔道。先给透明预览。」

将下面的内容保存为根目录中的 `particle.yaml`，也可以直接使用 [03_shell.yaml](../examples/showcase_v3/03_shell.yaml)。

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

```powershell
.venv/Scripts/scidrawing.exe asset build particle.yaml --out build/particle
.venv/Scripts/scidrawing.exe asset build particle.yaml --out build/particle --set shell.thickness=0.16 --set azimuth=33
.venv/Scripts/scidrawing.exe asset build particle.yaml --out build/particle --set shell.thickness=0.16 --set azimuth=33 --quality final
```

打开 `build/particle/asset.png`。默认预览为 512 × 512，正式图为 1024 × 1024。正式构建同时保存一张缩到 512 的 `asset_preview.png`。每次运行都从输入文件读取参数，`--set` 只对本次生效。满意后将修改写回自己的 YAML，或复制自动保存的 `asset_spec.json` 作为下一版输入。CIF 工程需要一起保留相邻的 `data/`。

## 3. 拼成制备和机理图

```powershell
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --quality preview
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --quality final
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --set 3.shell.thickness=0.16
.venv/Scripts/scidrawing.exe flow build examples/showcase_v3/flow.yaml --out build/process --set 3.shell.thickness=0.16 --set "2.condition=Ar / H₂"
```

步骤从 1 开始。最后一条命令延续第三步新壳厚，只改第二步文字。查看输出中的 `rendered_groups` 和 `cached_groups`。两次使用相同目录、风格、质量及采样设置，文字修改应产生零次三维渲染。排版和文件导出仍需时间。直接重新启动 CLI 会重启工作进程，同一 Python 进程反复调用 `build_asset` 或 `build_flow` 可复用 Cycles worker。

文件引用相对于流程 YAML。下例与 `particle.yaml` 放在同一目录。每步可内联参数，或通过 `set` 覆盖引用文件中的字段。整个流程采用同一风格，`arrow` 控制从本步出发的连线，可填 `solid`、`dashed` 或 `none`。

```yaml
title: Dispersion and coating
style: soft_3d
layout: row
steps:
  - asset: {model: beaker, particles: 40}
    name: Dispersion
    condition: Stirring
  - asset: particle.yaml
    set: {shell.thickness: 0.16}
    name: Oxide@C
    condition: Carbon coating
    arrow: dashed
  - asset: {model: interface, grains: 35}
    name: Interface
    condition: Li⁺ transfer
```

[双行示例](../examples/flows/two_rows.yaml) 使用 `layout: two_rows`，第一行从左到右，第二行从右到左。标题建议用短词组。支持 Unicode 上下标和 `Fe_{3}O_{4}@C` 格式。中文图注的字形取决于本机字体。示例里的气氛和过程是示意，正式使用时请换成研究所依据的条件。

| 需要 | 取用文件 |
| --- | --- |
| 拖入 PPT 或 Illustrator | `assets_standalone/step_01.png` 等独立透明图 |
| 继续排版 | `figure_editable.svg`、`figure_editable.pptx`。三维场景各为一张图片，投影箭头与文字另存为原生对象。移动整个步骤时一起选中 |
| 成片 | `figure.pdf`、`figure_300dpi.png` 与同内容的 `figure.png`。预览工程的场景分辨率较低，交付前使用 final |
| 再建模 | `flow_spec.json`、`figure_ir.json`、`assets/` 和可能存在的 `data/`。已锁定或经编辑器修改的工程另存目录 |

<a id="paper-style"></a>

## 按偏好挑选风格与整篇论文复用品味

先核对材料、层序和反应条件，固定随机种子。下面用同一颗粒比较四个视角。激活虚拟环境后运行。

```powershell
scidrawing asset explore examples/showcase_v3/03_shell.yaml --vary view --out build/views
scidrawing asset pick build/views C --quality preview --out build/shell
scidrawing asset pick build/views C --quality preview --set shell.thickness=0.18 --out build/shell
scidrawing asset history build/shell
scidrawing asset revert build/shell r001
scidrawing asset pick build/views C --quality final --out build/final --save-style build/paper_style.yaml
```

- 看 `contact_sheet.jpg` 选字母或标签。单图可比较 `style`、`palette`、`finish`、`lighting`、`view`，流程可比较 `palette`、`style`、`layout`、`journal_style`。用 `--variants flat,soft_3d` 指定风格子集，最多 6 个。视角偏移可写成 `--variants=-22:-4,0:0,24:5`。
- 选中后用同一个输出目录改参数，打开 `compare_latest.jpg`。每次从原小样重新选取时，要把还想保留的 `--set` 一起写上。历史保存在 `.history/`，最多保留 10 版，预算 500 KB。回退会追加一版。搬运项目请一起复制 `data/` 和 `assets/`，保留后者才能复用已有的渲染缓存。
- 输入 `scidrawing styles list` 查看 6 套预设。可在配置内写 `paper_style: nature_cool` 或引用同目录的 `paper_style.yaml`。显式字段优先于预设，命令行 `--style`、`--set` 优先于配置。做配色对比时，在副本中去掉希望随色板变化的颜色字段。质感和打光用于三维风格。
- 从参考图取色可运行 `scidrawing analyze-ref ref.png --out build/brief.json --paper-style-out build/paper_style.yaml`。检查 `source_ref` 中的色觉辨识结果，必要时调色。下一张图用 `scidrawing asset build particle.yaml --paper-style build/paper_style.yaml --out build/next`。

## 参数速查

| 模型 | 常用参数 | 说明 |
| --- | --- | --- |
| [烧杯](../examples/showcase_v3/01_dispersion.yaml) | `liquid_fill`、`vortex`、`particles`、`stirrer`。 | 液位 0–1，漩涡 0–0.45，颗粒 0–300。 |
| [管式炉](../examples/showcase_v3/02_furnace.yaml) | `direction`、`coils`、`body_color`、`sample_color`。 | 方向 left 或 right，加热段 3–30。 |
| [核壳](../examples/showcase_v3/03_shell.yaml) | `core.radius`、`shell.thickness`、`opacity`、`cutaway`。 | 壳材可选 translucent_carbon、carbon、polymer。 |
| [纳米片](../examples/showcase_v3/04_sheets.yaml) | `layers`、`layer_gap`、`wrinkle_amplitude`、`loading`。 | 1–6 层，负载过密可减小粒径或数量。 |
| [多孔球](../examples/showcase_v3/05_pores.yaml) | `radius`、`porosity`、`pore_radius`、`hollow`、`cutaway`。 | 形貌可选 sphere 或 irregular_sphere。 |
| [晶格](../examples/showcase_v3/06_lattice.yaml) | `cif`、`supercell`、`defect`、`site`、`polyhedra`。 | 标记与配位多面体二选一。 |
| [反应界面](../examples/showcase_v3/07_interface.yaml) | `film_thickness`、`grains`、`liquid_color`、`ion_radius`。 | 膜厚 0.06–0.30，三维带遮挡检测。 |

通用字段有 `seed`、`style`、`title`、`azimuth`、`elevation`、`zoom`。角度以度为单位，长度采用相对场景单位，十六进制色值加引号。保持 seed 一致有助于比较修改。矢量风格简化了视角、颗粒数和微结构，精确观察几何请用三维风格。

![核壳颗粒的五种风格](../examples/showcase_v3/styles_preview.jpg)

使用 `--style flat` 或 `--style scientific_2.5d` 可得到可编辑矢量示意，默认的 `soft_3d` 适合白底，`realistic_3d` 强调表面，`cover` 增强明暗反差。完整再生成命令为 `.venv/Scripts/python.exe examples/showcase_v3/build_gallery.py --out build/gallery`。

**科学边界** 参数模型和迁移箭头标为 `schematic`。LiF 晶格基于 COD 9008667。
来源为 R. W. G. Wyckoff, *Crystal Structures*, 2nd ed., vol. 1 (1963)。晶格标为 `data_derived`。
示意箭头指向候选位点，原始结构没有删改原子。更换 CIF 后请检查元素、占位、配位和视角。

## 4. 跨学科模型与期刊级多面板排版

原有 18 种模型可与开放入口组合，并包含 42 个原生 2D 原语，覆盖光电器件、生物递送、膜分离、传感阵列、原生二维机理面板与外部矢量数据图，可与三维素材在同一份 `flow.yaml` 中混排。

| 模型 | 适用场景 | 常用可调参数 |
| --- | --- | --- |
| `layered_device` | 固态电池、钙钛矿光伏、薄膜器件 | `layers`（`id`/`thickness`/`color`/`material`/`microstructure`）、`scatter`、`zoom` |
| `nanocarrier` | 脂质纳米粒 LNP、高分子微胶囊 | `core`、`shell`、`cutaway`、`cargo`（`rna_helix`/`drug_beads`）、`cargo_color`、`ligands`、`ligand_color`、`release` |
| `cell_membrane` | 细胞膜内吞、跨膜转运 | `organic_style`、`endocytosis_pit`、`n_lipids`、`n_rows`、`head_color`、`tail_color` |
| `separation_membrane` | 蜂窝纳米孔分离膜、离子/分子筛分 | `pore_rows`、`pore_cols`、`pore_radius`、`layers`、`contaminants`、`water_count` |
| `nanorod_array` | MEMS 传感阵列、光催化纳米棒 | `grid`、`shape`、`spacing`、`height` |
| `band_diagram` | 器件能带对齐（原生矢量） | `layers`（`name`/`kind`/`ef`/`cb`/`vb`/`color`/`highlight`/`eg_label`）、`y_label` |
| `energy_diagram` | 反应自由能台阶图（原生矢量） | `states`、`pathways`、`y_label` |
| `catalytic_cycle` | 催化循环图（原生矢量） | `steps` |
| `plot_svg` | 外部审计级矢量数据图 | `svg_file`、`plotting_tool`、`background` |
| `molecule` | 短 DSL 原生分子矢量图 | `smiles` 或 `atoms`/`bonds`、`display` |
| `schematic_scene` | 原生 SVG/PPTX 科学元件场景 | `items`、`title` |

前五种模型选择 `flat` 或 `scientific_2.5d` 时，SVG 和 PPTX 使用可编辑的矢量图元。分离膜上方的大粒子表示截留物，下方的小粒子表示透过液中的水分子。孔径和粒子大小仅作示意。纳米载体用 `ligands: 0` 隐藏表面配体，用 `cutaway: none` 隐藏内核。

`layered_device` 的 `layers` 从底层向上排列，允许单层。配置 `scatter` 时，`scatter.layer` 必须对应已有层的 `id`，省略该字段则使用最上层。

### 期刊版式（`layout`）与风格（`journal_style`）

- **版式 `layout`（共 15 种）**：3 种通用网格（`row`、`two_rows`、`quad_grid`）、8 种期刊多面板版式（`hero_detail_plot`、`triptych_wide`、`hero_loupe_band`、`top_flow_bottom_plot`、`science_banner_split`、`asymmetric_right_hero`、`serpentine_2x2`、`dual_3d_wide_plot`）以及 4 种自由/连续画布（`free_canvas`、`free_grid`、`mechanism_canvas`、`continuous_process`）。
- **风格 `journal_style`（共 7 种）**：`nature`、`science`（自动大写面板字母 `A/B/C`）、`advanced_materials`、`jacs`、`joule`、`minimal`、`editorial_card`（配合顶层 `card_bg`/`card_border`）。
- **高级面板能力**：
  - `callouts`：在步骤中声明 `label`、`anchor: [x, y, z]` 与 `side: left|right`，自动投影 3D→2D 并执行引线避让与边界夹紧。
  - `chrome: loupe` + `zoom_box: [u0, v0, u1, v1]`：为局部放大子图渲染圆形放大镜与外弧视锥连接线。

![15 套期刊级多面板示例](../examples/disciplines_v3/disciplines_gallery_preview.jpg)

```yaml
title: Layered device and band alignment
style: soft_3d
layout: hero_loupe_band
journal_style: advanced_materials
steps:
  - name: Device stack
    callouts:
      - {label: Active layer, anchor: [-1.2, -0.8, 0.45], side: left}
    asset:
      model: layered_device
      layers:
        - id: substrate
          thickness: 0.30
          color: "#526D80"
        - id: active_layer
          thickness: 0.16
          color: "#D28B3D"
  - name: Local motif
    chrome: loupe
    zoom_box: [0.46, 0.45, 0.58, 0.56]
    asset: {model: porous_sphere, porosity: 0.25}
  - name: Band alignment
    asset:
      model: band_diagram
      layers:
        - {name: Electrode, kind: metal, ef: -4.7, color: "#2B7A9E"}
        - {name: Active, kind: semiconductor, cb: -3.8, vb: -5.5, color: "#B8381E", highlight: true}
```

运行以下命令即可一次性重建全部 15 个学科完整示例（每组含独立透明图、可编辑 SVG/PPTX、300 DPI PNG 与 PDF）：

```powershell
.venv/Scripts/python.exe examples/disciplines_v3/build_discipline_plots.py
.venv/Scripts/python.exe examples/disciplines_v3/render_all_disciplines.py
```

<a id="paper-build"></a>

## 整篇论文风格统一与批量构建

一套 `paper_style.yaml` 现在覆盖全部 15 个参数化 3D/2D 模型（含 `nanorod_array.base_color`、`separation_membrane.layers`、`band_diagram.layers`、`energy_diagram.pathways`、`crystal.polyhedra` 以及 `catalytic_cycle` 元素/弧线配色；`plot_svg` 外部矢量图保持原样，手写字段始终优先）。流程图同样支持 `--vary finish` 与 `--vary lighting` 对比材质和打光。

```powershell
scidrawing flow explore examples/showcase_v3/flow.yaml --out build/flow_finish --vary finish
scidrawing flow explore examples/showcase_v3/flow.yaml --out build/flow_lighting --vary lighting
```

用一份 `paper.yaml` 声明整篇论文的图件清单，单次 `paper build` 会复用同一个常驻 Cycles worker 依次构建，并生成 `paper_board.jpg` 拼板与 `manifest.json`：

```yaml
schema_version: "1.0"
title: Example paper
paper_style: nature_cool
figures:
  - {id: fig1_particle, kind: asset, spec: assets/particle.yaml}
  - {id: fig2_flow, kind: flow, spec: flows/process.yaml, quality: preview}
```

```powershell
scidrawing paper build paper.yaml --out build/paper --quality preview --samples 2
scidrawing paper build paper.yaml --out build/paper --only fig1_particle
```

### Phase 29 机理画布

`mechanism_canvas` 保留步骤声明顺序，同时允许每步使用 `id`、`x`、`y`、`w`、`h` 或 `row`、`col`。顶层 `connections` 可声明 DAG 分支、回流、`reversible_arrow`、`condition_top`、`condition_bottom` 和 `evidence_type`。`zones` 绘制分组底框。`molecule` 的 `smiles` 会优先使用 RDKit，缺少 RDKit 时仅使用内置或显式 `atoms`/`bonds` 图。`catalytic_cycle.steps` 也可写 `molecule: {smiles: ...}` 或显式 `atoms`/`bonds`，与循环节点共享同一分子图解析器。

### 5 分钟顶刊机理图速成配方

把下方示例存为 `mechanism.yaml`。`mechanism_canvas` 默认不加分图字母，单个面板可用 `panel_letter: a` 或 `numbering: panel_letter` 加回。画布为毫米，元件的 `x/y/w/h` 可用相对比例。

```yaml
title: 碳酸酯与光催化条件示意
layout: mechanism_canvas
canvas: [180, 105]
style: flat
paper_style: nature_cool
steps:
  - id: molecule
    x: 0.06
    y: 0.23
    w: 0.26
    h: 0.34
    asset: {model: molecule, smiles: 'COC(=O)OC', display: skeletal, title: DMC}
  - id: illumination
    x: 0.59
    y: 0.23
    w: 0.35
    h: 0.34
    asset:
      model: schematic_scene
      title: 光照条件
      items:
        - {kind: vessel_2d, x: 0.06, y: 0.47, w: 0.45, h: 0.46, liquid_fill: 0.55}
        - {kind: photon_wave, x: 0.04, y: 0.09, w: 0.46, h: 0.27, label: 'hν'}
        - {kind: nanoparticle_2d, x: 0.51, y: 0.48, w: 0.25, h: 0.43}
        - {kind: energy_level_mini, x: 0.77, y: 0.44, w: 0.19, h: 0.43}
connections:
  - from: molecule
    to: illumination
    style: curved_arrow
    bend_mm: 12
    condition_top: 'hν'
    evidence_type: hypothetical
```

```powershell
scidrawing flow build mechanism.yaml --out build/mechanism --quality preview
```

`bend_mm` 取 −40 到 40，负值向上，正值向下回流，省略时为 −5.5。化学平衡用 `reversible_arrow` 画成 ⇌。需要标注实验条件时用 `condition_top`、`condition_bottom`，需要明确假设路径时用 `evidence_type: hypothetical`。

在 MCP 工作区中调用 `critique_figure`，参数可写为 `{"out_dir":"build/mechanism","journal":"nature_double"}`。可用 `image` 选取输出目录内的其他成图。查看 `inspect_render.jpg` 的白底和灰底效果，根据 `recommended_actions` 修改 YAML。重建到另一个输出目录，再体检一次并打开可编辑 PPTX 检查文字和弧线。

Phase 32 的 `schematic_scene` 还支持 `text_callout`、`reaction_profile_mini` 和 `transfer_arc`。这些元件与 `molecule_inline`、`vessel_2d`、`nanoparticle_2d`、`energy_level_mini` 一样同时生成原生 SVG 与可编辑 PPTX。

### Phase 33 连续工艺图

`continuous_process` 按输入顺序排列无边框的工艺阶段。各阶段保留独立的设备、名称和条件文字，下方的导向带以相同色标接续。用 `stage_color` 标记阶段颜色，用 `arrow: none` 在该阶段之后断开导向带。分叉、回流和假说路径仍用 `mechanism_canvas` 表达。

```yaml
title: 热处理与电化学测试
style: flat
layout: continuous_process
journal_style: joule
canvas: [150, 50]
steps:
  - name: 热处理
    condition: Ar
    asset:
      model: schematic_scene
      items:
        - kind: tube_furnace_2d
          coils: 8
  - name: 制备电极
    asset:
      model: schematic_scene
      items:
        - kind: layered_device_2d
          layers: 4
  - name: 电化学测试
    asset:
      model: schematic_scene
      items:
        - kind: electrochemical_cell_2d
          liquid_fill: 0.62
```

```powershell
scidrawing flow build process.yaml --out build/process_2d --quality preview
```

在流程中选用 `journal_style: nature`、`jacs`、`joule` 或 `advanced_materials`。单资产可写 `paper_style: {journal_style: joule}`。六种元件共用归一化的 `x`、`y`、`w`、`h`（默认 `0.05, 0.05, 0.9, 0.9`）和可选 `label`。用 `color` 与 `end_color` 定义渐变两端的基色，用 `accent_color` 指定样品、触点等细节的强调色。显式颜色优先于期刊色板。`shading: flat` 使用纯色填充。

| `items[].kind` | 可辨读的结构 | 可调参数 |
| --- | --- | --- |
| `tube_furnace_2d` | 石英管、加热区、进出口与载样舟 | `coils` 3–16 |
| `electrochemical_cell_2d` | 两个电极、引线、玻璃壁和电解液弯月面 | `liquid_fill` 0–1、`liquid_color`，出现析气时可用 `bubbles: true` |
| `layered_device_2d` | 层叠截面、顶面走线和触点 | `layers` 2–6 |
| `porous_membrane_2d` | 选择层、支撑层、表面孔口和剖面通道 | `pore_rows` 1–4、`pore_cols` 3–12 |
| `core_shell_cutaway_2d` | 核、壳与楔形剖口 | `shell_fraction` 0.10–0.55 |
| `microfluidic_chip_2d` | 双入口、汇合区、蛇形混合通道和出口 | `mixing_turns` 2–6 |

打开 `figure_editable.svg` 可改路径和渐变。打开 PPTX 后可在选择窗格展开元件组，选中独立部件修改形状或渐变色标。设备截面、孔道和液面均为示意。报告实际尺寸、流量或结构时，按原始数据单独标注。

### Phase 34 Nature Editorial 2D 原语

Nature 风格默认使用纯白画布、90–98% 明度粉彩分区、55–75% 明度实体色、0.24–0.36 mm 外轮廓和 0.18–0.25 mm 内部线。标签最小 6 pt，禁用阴影和金属高反差。对照对比、多区粉彩环流、仿生放大、化学四层、AI4Science 正交管线和清透工艺流分别对应不同母版。

`schematic_scene` 可使用 `fade_band`、`soft_cluster`、`atomic_slab`、`circular_loupe`、`voronoi_mosaic`、`solvation_cluster`、`titled_frame`、`tensor_grid`、`pipeline_module`、`bullet_summary`、`divider_line`、`legend_bar`。这些原语共用确定性几何，同时生成原生 SVG 和可编辑 PPTX。流程步骤可设置 `label_position: bottom|top|none`，省略时保持原有底部标签。

## AI Agent 开箱流程

把科学主张、证据边界、目标期刊和 2D/3D 路由交给 Agent。先读取 `sci-fig://skills/figure-grill-interview`，最多追问 5 轮。
用 `list_models` 选模型，用 `flow_build` 或 `flow_explore` 出图，再用 `inspect_render` 检查。
单个素材用 `asset_pick` 选稿，流程图用 `flow_pick` 选稿，最后用 `critique_figure` 审图。

```json
{"mcpServers":{"scidrawing":{"command":"scidrawing-mcp","args":["--workspace","<path>"]}}}
```

纯 2D 路径不需要 Blender。15 套入仓样板可直接复现：

```powershell
.venv/Scripts/python.exe examples/editorial_2d/build_editorial_2d.py --out build/editorial_2d
```

源码位于 `examples/editorial_2d/`，涵盖电催化、电池 SEI、AI4Science、光催化、锌电池、钙钛矿、COF 膜、细胞递送、CRISPR、高分子、激子、自动化实验、环境循环与综述矩阵共 15 套样板。每套输出原生 SVG、PPTX，并执行 `nature_double` 审查。


## Phase 37 样板库

纯 2D 样板位于 `examples/editorial_2d/`，构建脚本支持 `--only "04,09"`。3D/混排样板位于 `examples/disciplines_v3/01_*` 至 `15_*`，外部 `plot_*.svg` 只使用目录内相对路径。语料脚本 `docs/research/collect_journal_figure_corpus.py` 通过 Europe PMC REST API 跨 10 个学科桶收回 2,500 篇开放论文元数据，实测计数写入 `docs/research/journal_visual_corpus.json`。
