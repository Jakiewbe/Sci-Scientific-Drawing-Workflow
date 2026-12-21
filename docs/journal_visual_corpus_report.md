# Phase 36 顶刊视觉语法调研记录

## 统计口径与实测语料（2,500 篇开放论文）

【查过】本轮在宿主机运行 `docs/research/collect_journal_figure_corpus.py`。脚本通过 Europe PMC REST API 对 10 个主流学科桶各检索 250 篇近五年开放获取论文（`OPEN_ACCESS:y AND PUB_YEAR:[2021 TO 2025]`）。最终 **10/10 学科桶全部成功，收回 2,500 篇带 DOI/PMCID 的真实论文元数据（0 错误）**。原始检索 URL、计数与代表性 DOI 均记录在 [journal_visual_corpus.json](research/journal_visual_corpus.json)。

- **学科覆盖（每桶 250 篇）**：materials、chemistry、biology、medicine、physics。其余五桶为 nanoscience、engineering、ai4science、environment、energy。
- **年份分布**：2025 年 2,209 篇、2024 年 244 篇、2023 年 43 篇、2022 年 4 篇。
- **高频开放期刊**：*Nature Communications*（241）、*Scientific Reports*（183）、*Chemical Science*（79）。其次为 *Nanomaterials*（74）、*Materials*（73）、*RSC Advances*（69）。其余前十为 *Micromachines*（66）、*Int. J. Nanomedicine*（64）、*Science Advances*（63）、*ACS Omega*（62）。
- **标题语义信号（元数据统计，非全文图注）**：`bio_or_delivery`（379）、`device_or_architecture`（157）、`mechanism_or_pathway`（94）。另有 `structure_or_crystal`（79）、`interface_or_multiscale`（71）。

> 口径边界：上述 2,500 篇统计来自公开元数据与标题检索，用来校验主流学科分布。具体 2D/3D 几何与配色规则来自开放顶刊 Fig.1 目视拆解与官方指南，不从标题倒推图注细节。

## 一手视觉拆解与官方期刊指南

【查过】本项目视觉语法对齐 10 余篇开放获取 *Nature Communications* / *Science Advances* 原图实拍拆解。其中包括 DOI `10.1126/sciadv.adw9590`、`10.1038/s41467-021-27311-7`、`10.1038/s41467-025-63959-1` 及 7 大跨学科 Fig.1 样本，并核对了 Nature Portfolio、Science、Cell Press、ACS、Wiley 与 RSC 的官方图件指南。

## 落地至 15+15 样板库的可执行规则

- **纯 2D 顶刊矢量（15 套 `examples/editorial_2d/`）**：纯白画布 `#FFFFFF`，柔和粉彩分区无重阴影，单一主阅读流向。最小字号 `>= 6.0 pt`，主色不超 4 个，SVG `0` `<image>`、PPTX `0` `<a:blip>`。
- **3D / 3D+2D 混排（15 套 `examples/disciplines_v3/`）**：白底接触阴影与柔和三点光，克制半透明剖切，真实 CIF 绑定 SHA-256。圆形放大镜保持语义同色，外部矢量曲线保留原生文字。

## 复现命令

```powershell
.venv/Scripts/python.exe docs/research/collect_journal_figure_corpus.py --output docs/research/journal_visual_corpus.json --per-page 250
```
