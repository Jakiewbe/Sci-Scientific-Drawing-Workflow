# 材料与化学科研配图实测

[中文快速入门](../../docs/quick_modeling_guide.md) · [流程 YAML](flow.yaml) · [校验记录](checksums.json) · [CPU 实测](verification/cpu.json)

> 说明：高分辨率透明 PNG、可编辑 SVG/PPTX、300 DPI PNG、PDF 以及 `.glb`/`.blend` 均已加入 `.gitignore`，保留源码 YAML 与紧凑预览图；在本机运行 `python examples/showcase_v3/build_gallery.py --out build/gallery`（或 `--out examples/showcase_v3`）即可完整复现下表交付文件。

![七张独立素材与四步示意图](gallery_preview.jpg)

## 选一张直接用

每个模型目录中都有透明正式图、512 像素缩略图、可移植参数 JSON 和编译后的 Figure IR。下表列出源 YAML 和 PNG，均已打开实际渲染图，在白色、浅灰背景下检查。源码仓库会忽略可再生成的 GLB 与 BLEND，完整工程压缩包内含本机生成的场景文件。

| 编号 | 源配置 | 透明图 | 视觉检查和使用边界 |
| --- | --- | --- | --- |
| 01 | [搅拌分散](01_dispersion.yaml) | [1024](01_dispersion/asset.png) · [512](01_dispersion/asset_preview.png) | 杯口和玻璃底部没有贯穿的竖线，能分清弯月面、刻度、颗粒和白色磁子。两采样预览中液体偏浑，判断玻璃质感以正式图为准 |
| 02 | [管式炉](02_furnace.yaml) | [1024](02_furnace/asset.png) · [512](02_furnace/asset_preview.png) | 加热腔切口露出瓷舟和样品，两端气流方向一致。石英管透射会压低样品对比度 |
| 03 | [多孔核壳剖切](03_shell.yaml) | [1024](03_shell/asset.png) · [512](03_shell/asset_preview.png) | 橙色内核、蓝灰外壳和孔道可辨。剖面交界有轻微体素纹理，四分之一、半剖、楔形和不剖切均做了闭合网格测试 |
| 04 | [纳米片负载](04_sheets.yaml) | [1024](04_sheets/asset.png) · [512](04_sheets/asset_preview.png) | 三层褶皱可分辨，金色颗粒位于上层表面。没有在二维简图中按数量还原三维微结构 |
| 05 | [分级多孔微球](05_pores.yaml) | [1024](05_pores/asset.png) · [512](05_pores/asset_preview.png) | 前景孔口和背光孔壁可辨。几何生成保留与外界相连的孔道，图像不能给出实测孔隙率或渗透率 |
| 06 | [LiF 晶格及候选空位](06_lattice.yaml) | [1024](06_lattice/asset.png) · [512](06_lattice/asset_preview.png) | 两色球棍和晶胞边界清晰。Proposed vacancy 字样与箭头保留在透明图上。标记指向完整晶格中的候选位置，没有移除原子 |
| 07 | [固液界面迁移](07_interface.yaml) | [1024](07_interface/asset.png) · [512](07_interface/asset_preview.png) | 可见基底、修饰膜和液相。两条迁移路径均有射线可见性记录，遮挡段较短，缩小时建议查看原图 |
| 08 | [制备与界面机理](flow.yaml) | [成片](08_flow/figure.png) · [四张透明图](08_flow/assets_standalone/) | 四步横排，实线表示制备，虚线过渡到界面示意。文字及箭头没有遮挡主体。另验了[双行折返布局](verification/two_rows.jpg) |

[五风格原图](five_styles.png)使用同一份核壳模型，仅修改 style。flat 与 scientific_2.5d 使用可编辑矢量剖面，三维版本复用同一组参数、镜头和随机种子。soft_3d 的内核可读性较好，realistic_3d 的高光更集中，cover 的暗面会掩盖部分孔道。

![五风格对照](styles_preview.jpg)

## 如何复现和局部修改

安装完成后从仓库根目录运行。使用新的输出目录，以保留本组交付文件。

```powershell
sci-fig asset build examples/showcase_v3/03_shell.yaml --out build/shell --quality preview
sci-fig asset build examples/showcase_v3/03_shell.yaml --out build/shell --set shell.thickness=0.16 --quality final
sci-fig flow build examples/showcase_v3/flow.yaml --out build/process
sci-fig flow build examples/showcase_v3/flow.yaml --out build/process --set "2.condition=Ar / H₂"
python examples/showcase_v3/build_gallery.py --out build/gallery
```

`sci_fig/asset_specs.py` 和 `flow_specs.py` 将短配置转换成 Figure IR v1.1.0。`modeling.py` 调用已有编译、缓存和导出链路。`backends/material_meshes.py` 负责三维网格，`material_vectors.py` 为 SVG 与 PPTX 共用简图几何。材质仍由 `material_library.py` 和 Cycles worker 处理。原有 Figure IR 与 MCP 入口保留，短配置由 CLI 提供。

**局部修改实测**　在正式工程副本上把第三步壳厚从 0.11 改为 0.16，仅 s3_scene 重渲，另外三张透明图哈希保持一致，含文件导出共 24.493 秒。保持新壳厚，再改第二步气氛文字，四个场景全部命中，所有透明图哈希均不变，含文件导出共 3.859 秒。两次修改都更新了 SVG 与 PPTX。[修改后成片](verification/thicker_shell.jpg) · [原始记录](verification/cpu.json)

**编辑验证**　Windows PowerPoint 打开正式文件，在副本里移动第三张图 5 磅、改文字、把第二条箭头改为 2.25 磅，保存重开后逐项读取确认。原文件哈希不变。[原图](verification/powerpoint.jpg) · [修改副本](verification/edited.jpg) · [COM 记录](verification/powerpoint.json)。PPTX 中有 4 个独立三维图片对象、4 个标题及条件文本框、3 条流程箭头，气流箭头与界面路径也可分别编辑。单个粒子和器材零件需回到模型参数或 Blender 工程中调整。

## CPU 性能

热态改视角时，预览有 7/7 低于 3 秒，正式图有 7/7 低于 30 秒。正式图冷启动有 7/7 低于 30 秒。最高采样内存为 1285.5 MiB。

| 模型 | 预览冷启动 s | 预览热态 s | 正式冷启动 s | 正式热态 s | 正式原样重建 s | 峰值 MiB | GLB 三角面数，预览 / 正式 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 烧杯 | 3.821 | 2.005 | 24.477 | 19.510 | 0.348 | 1212.2 | 24,276 / 24,276 |
| 管式炉 | 5.580 | 2.346 | 14.621 | 11.437 | 0.264 | 1216.0 | 20,864 / 20,864 |
| 核壳颗粒 | 4.653 | 1.663 | 16.323 | 12.641 | 0.389 | 1258.2 | 76,482 / 175,850 |
| 纳米片 | 3.613 | 1.373 | 10.240 | 8.733 | 0.268 | 1227.3 | 31,476 / 54,180 |
| 多孔微球 | 4.200 | 1.492 | 13.798 | 9.765 | 0.341 | 1285.5 | 73,790 / 170,368 |
| LiF 晶格 | 4.854 | 2.315 | 9.628 | 7.186 | 0.357 | 1211.3 | 26,624 / 26,624 |
| 固液界面 | 4.995 | 2.937 | 14.934 | 12.602 | 0.336 | 1216.3 | 12,316 / 12,316 |

Windows、15.9 GiB 内存、Blender 4.3.2 Cycles CPU，浏览器关闭 GPU。每个模型每档单次串行测量。新 Python 进程从导入绘图模块计时到出图，冷启动使用空目录，热态在同一进程中把方位角调高 3°，第三次不修改参数。预览为 512 方图、2 采样和简化网格，正式图为 1024 方图、16 采样。计时含编译与素材导出，叠加矢量路径的场景还包含浏览器栅格化。峰值为约 40 毫秒间隔采样的 Python 及子进程 RSS 之和，可能重复计入共享页。面数仅来自 GLB，不含界面中由 Blender 直接创建的堆叠和散射几何。时间受主机负载影响，单次数据不能保证每次都在阈值以内。

[分阶段原始采样](verification/cpu.json)保留第 19–24 阶段记录。早期样本含不同模型、采样设置及与回归并行时的负载，仅用最终串行数据判断目标。单模型复测使用 `python benchmarks/asset_performance.py examples/showcase_v3/03_shell.yaml --out build/measure-shell --quality final`，目标目录须为新目录。四步局部修改使用 `python benchmarks/flow_performance.py build/measure-edits`。PowerPoint 复核使用 `./benchmarks/check_flow_pptx.ps1`。

## 验证范围

- [回归记录](verification/regression.json)记录每轮 `tests/run_regression.py --skip-qa`。第 23 轮在精简 Skill 时丢失领域入口，首次为 27/28，补回后对应阶段单跑通过。最终一次为 29/29。部分开发与上一轮回归并行，未严格做到每一阶段等全部测试结束再开始下一阶段。
- 可选 Intel OSPRay 库和安装归档实测跳过，旧钙钛矿例仍有 ASE 空间群设置警告。此次只对新组合图单独做 PowerPoint 保存重开验证，没有执行全库的独立 QA 阶段。
- 七张独立图已检查 RGBA 尺寸和四边透明度，[校验记录](checksums.json)列出主体边界及 SHA-256。成片为 183 × 53 mm，PNG 2161 × 626 像素、300 DPI，PDF 单页。[导出清单](08_flow/export_manifest.json)
- 结构图和气氛、反应路径均为 schematic，不能据此推断合成配方、孔隙测量或传输机理。唯一 data_derived 主体来自仓库 LiF CIF，COD 9008667，R. W. G. Wyckoff, *Crystal Structures*, 2nd ed., vol. 1 (1963), pp. 85–237。CIF 哈希核验通过，候选缺陷是另加的示意标记。没有独立文献或实验验证。
