<p align="center">
  <img src="assets/hero_banner.jpg" alt="SciDrawing — End-to-End Scientific Figure Creation & Strict Delivery for AI Coding Agents" width="100%" />
</p>

<p align="center">
  <a href="README.md">简体中文</a> &nbsp;|&nbsp; <strong>English</strong> &nbsp;|&nbsp; <a href="docs/gallery_en.md">Full Gallery &amp; 7 Paper Comparisons</a>
</p>

<a id="why"></a>

**SciDrawing is an end-to-end scientific figure creation and delivery framework for AI coding agents.** Turn a research prompt into original 2D, 2.5D, or real-3D assets with SHA-256-bound anchors, compose anchor-bound native editable SVG/PPTX on `free_canvas`, and ship verified 5-format outputs via `scidrawing deliver --strict`. Already have a finished figure? Run zero-YAML `scidrawing review` or MCP `review_external_figure` directly.

<p align="center">
  <a href="#quickstart">60-Second Quickstart</a> &nbsp;·&nbsp;
  <a href="#install">Light Install &amp; Extras</a> &nbsp;·&nbsp;
  <a href="#editability">3-Tier Editability</a> &nbsp;·&nbsp;
  <a href="#open-showcase">5 Original Showcases</a> &nbsp;·&nbsp;
  <a href="#benchmarks">Paper Comparisons &amp; Gallery</a> &nbsp;·&nbsp;
  <a href="#reference">Technical Reference</a>
</p>

<table>
<tr>
<th width="33%" align="center">Pure 2D Vector</th>
<th width="33%" align="center">2.5D Isometric Hardware</th>
<th width="33%" align="center">Real 3D Cycles Studio</th>
</tr>
<tr>
<td align="center" valign="middle"><a href="examples/open_showcase/01_2d_cart_synapse/preview.jpg"><img src="examples/open_showcase/01_2d_cart_synapse/preview.jpg" alt="01 CAR-T immune synapse pure 2D vector" width="100%" /></a></td>
<td align="center" valign="middle"><a href="examples/open_showcase/02_25d_quantum_chip/preview.jpg"><img src="examples/open_showcase/02_25d_quantum_chip/preview.jpg" alt="02 Superconducting transmon 2.5D isometric" width="100%" /></a></td>
<td align="center" valign="middle"><a href="examples/open_showcase/04_3d_moire_graphene/preview.jpg"><img src="examples/open_showcase/04_3d_moire_graphene/preview.jpg" alt="04 Magic-angle twisted bilayer graphene 3D Cycles" width="100%" /></a></td>
</tr>
<tr>
<td align="center">CAR-T immune synapse<br/><a href="examples/open_showcase/01_2d_cart_synapse/flow.yaml">YAML</a> · <a href="examples/open_showcase/01_2d_cart_synapse/generate_svgs.py">Vector code</a></td>
<td align="center">Superconducting transmon chip<br/><a href="examples/open_showcase/02_25d_quantum_chip/flow.yaml">YAML</a> · <a href="examples/open_showcase/02_25d_quantum_chip/generate_assets.py">Isometric code</a></td>
<td align="center">Magic-angle bilayer graphene<br/><a href="examples/open_showcase/04_3d_moire_graphene/flow.yaml">YAML</a> · <a href="examples/open_showcase/04_3d_moire_graphene/render_3d.py">Cycles code</a></td>
</tr>
</table>

<p align="center">
  <img src="assets/workflow_banner_en.svg" alt="SciDrawing five-stage open workflow" width="100%" />
</p>

<a id="quickstart"></a>

## 60-Second Quickstart

The lightweight core installation requires **no `scipy`, `trimesh`, `ase`, `scikit-image`, or Blender**, and covers `draw2d` 2D/2.5D asset generation, `free_canvas` composition, native SVG/PPTX output, atomic `deliver`, standalone `review`, PPTX `sync`, and the MCP server.

```powershell
# 1. Light core install from a local checkout or built wheel (PyPI publishing is staged; once live: pip install sci-drawing-workflow)
pip install -e .
# or from a built wheel: pip install dist/sci_drawing_workflow-0.5.1-py3-none-any.whl
# once published to PyPI: pip install sci-drawing-workflow
# (PyPI package name is sci-drawing-workflow; Python import stays sci_fig and CLI stays scidrawing / sci-fig)

# 2. One-command MCP setup (--profile core exposes 8 core tools; --profile full exposes all 28)
#    Supports claude-code | codex | cursor | opencode | antigravity | claude-desktop | generic
scidrawing setup-mcp --client claude-code --workspace "<your-workspace>" --profile core --write

# 3. Run the 60-second original 2.5D example: generate vector + anchors -> strict 5-format deliver
python examples/quickstart_agent_2d/generate.py
scidrawing deliver examples/quickstart_agent_2d/flow.yaml --out build/quickstart --journal nature_double --strict

# 4. Zero-YAML standalone review for any existing figure (PPTX / SVG / PDF / PNG / JPEG / TIFF)
scidrawing review finished.pptx --journal nature_double
```

See [examples/quickstart_agent_2d/README.md](examples/quickstart_agent_2d/README.md) for the annotated source (`draw2d.Canvas`, `IsoProjection`, `anchors_file`, `head_style: tbar` inhibition arrows, and chemical scripts). After dragging labels in PowerPoint, run `scidrawing deliver examples/quickstart_agent_2d/flow.yaml --sync edited.pptx --out build/quickstart --journal nature_double --strict` to sync anchor offsets and atomically rebuild all five formats.

<a id="install"></a>

### Light Core, Optional Extras & External Runtimes

| Extra / Runtime | Scope | Install / Configuration |
| --- | --- | --- |
| Core package (default) | `draw2d` 2D/2.5D, `free_canvas`, SVG/PPTX, `deliver`, `review`, `sync`, MCP (8 core / 28 full) | `pip install -e .` (`pip install sci-drawing-workflow` once on PyPI) |
| `[mesh]` | 3D mesh parsing, procedural mesh generation, GLB export, and `scidrawing mesh shoot` (`trimesh`, `scikit-image`, `scipy`) | `pip install -e ".[mesh]"` / `"sci-drawing-workflow[mesh]"` |
| `[crystal]` | Real CIF crystal parsing, validation, and 2D crystal projection (`ase`, `scipy`); 3D CIF mesh/polyhedra rendering also requires `[mesh]` (or `[full]`) | `pip install -e ".[crystal]"` / `"sci-drawing-workflow[crystal]"` |
| `[analysis]` | Reference-figure palette/layout analysis, flood-fill `remove_bg`, and raster text-residue detection (`scipy`) | `pip install -e ".[analysis]"` / `"sci-drawing-workflow[analysis]"` |
| `[chemistry]` | Arbitrary SMILES parsing beyond 67 offline molecules (`rdkit`) | `pip install -e ".[chemistry]"` / `"sci-drawing-workflow[chemistry]"` |
| `[full]` / `[all]` | Full Python geometry & analysis stack (`[all]` adds `[chemistry]`) | `pip install -e ".[full]"` / `".[all]"` / `"sci-drawing-workflow[full]"` / `"sci-drawing-workflow[all]"` |
| Chrome / Edge | PDF / PNG / 600 DPI TIFF export, external SVG embedding in PPTX, CDP live glyph audit | Local install (`SCI_FIG_CHROME_BIN` optional) |
| Blender 4.3+ | Real 3D Cycles rendering (`studio3d`, `mesh shoot`, 3D assets); CPU-only verified | Local install or `scidrawing install-runtime bpy` |
| PowerPoint (optional) | Windows COM automated edit/reopen verification only; generating `.pptx` requires no Office | Optional |

<a id="editability"></a>

## Honest Three-Tier PPTX Editability & No-Blender Gate

SciDrawing never flattens an entire slide into an uneditable bitmap, nor does it over-promise raster decomposition. Every delivery report and skill follows the same three tiers:

1. **Tier 1 · Native PPTX & SVG objects**: Text labels, chemical formulas/subscripts/superscripts (`Li_7La_3Zr_2O_{12}`, `Fe^{2+}`, italic math variables, bilingual Latin/CJK fonts), callouts, arrows (including `head_style: tbar` inhibition `⊣`), legends, colorbars, and simple shapes are directly editable native objects in PowerPoint and SVG.
2. **Tier 2 · 2D / 2.5D SVG panels (`draw2d` / `plot_svg`)**: Vector source-editable in SVG and regenerable from Python scripts; movable and resizable as whole panels (`whole_panel_movable`) in PowerPoint with native Tier-1 overlays anchored on top.
3. **Tier 3 · Real 3D renders, meshes & photos (`studio3d` / `mesh` / `image`)**: Re-renderable via their Blender script or mesh/source asset; movable and resizable as whole panels in PowerPoint with native Tier-1 overlays anchored on top.

**No-Blender real-3D gate**: When real 3D rendering is requested without a usable Blender runtime, SciDrawing emits an actionable `BACKEND_UNAVAILABLE` diagnostic and blocks. It **never silently downgrades real 3D to 2.5D** — switching to a 2.5D `draw2d.IsoProjection` fallback requires explicit user confirmation, with no default paid cloud rendering.

### Four Open Routes & Live Glyph Verification

| Starting Point | Recommended Route | Capabilities & Examples |
| --- | --- | --- |
| Route 1 · Original 2D / 2.5D art | `sci_fig.draw2d` (`Canvas` / `IsoProjection`) writes text-free SVG + `*.anchors.json`, zero Blender | [60s Quickstart](examples/quickstart_agent_2d/README.md) · [01 CAR-T](#open-showcase) · [02 Quantum Chip](#open-showcase) |
| Route 2 · Real 3D, meshes & CIFs | `sci_fig.studio3d` Cycles studio, `scidrawing mesh shoot` on GLB/OBJ, real CIF coordination polyhedra | [03 LLZO](#open-showcase) · [04 Graphene](#open-showcase) · [05 Microrobot](#open-showcase) |
| Route 3 · Photos, SVGs or PPTX drafts | `scidrawing init <dir>` / `import draft.pptx` scaffolding, `auto_trim` cleanup, `free_canvas` overlays | [7 Published Benchmarks](docs/gallery_en.md#journal-benchmarks) |
| Route 4 · Finished figure review | Zero-YAML `scidrawing review <file>` or MCP `review_external_figure` for PPI, fonts, stretch & flat-slide checks | [60-Second Quickstart](#quickstart) |

- **Chemical scripts & bilingual typography**: Formulas such as `H_2O`, `Fe^{2+}`, `^{13}C`, and `Li_7La_3Zr_2O_{12}` compile to Illustrator-compatible SVG 1.1 numeric `dy` shifts and native PPTX `baseline` offsets, preserving italic math variables and line wrapping across `scidrawing sync` round-trips.
- **Live Chromium CDP glyph geometry guard**: `scidrawing deliver --strict` inspects rendered glyph bounding boxes in an isolated browser sandbox to catch canvas clipping, container overflow, multiline collisions, and overlapping labels.

<details>
<summary>Sample agent prompts (new figure creation / zero-YAML review)</summary>

- **Create a new figure**: Read `sci-fig://skills/sci-fig-workflow`, align in at most 5 concise questions to lock `Figure Brief` and `text_manifest.json`, generate original 2.5D/3D assets with `*.anchors.json`, compose native chemical labels and overlays on `free_canvas`, and run `figure_deliver` until `delivery_ready=True` across all 5 formats.
- **Review an existing figure**: Call `review_external_figure` on `finished.pptx` and `figure.png` for `nature_double` (183 mm). Report effective PPI, font consistency, minimum type size, aspect stretch, and flattened-slide risk without modifying source files.

</details>

<a id="open-showcase"></a>

## Five Original Multi-Modal Showcases (01–05)

All five cross-discipline figures below were generated locally with deterministic code (`layout: free_canvas`, zero built-in discipline models, zero legacy fixed layouts, zero AI diffusion) and passed `nature_double --strict` plus five-format review with 0 errors and 0 warnings.

<table>
<tr>
<td width="50%" align="center" valign="top">
  <strong>01 · Pure 2D Vector: CAR-T Immune Synapse &amp; TME Remodeling</strong><br/>
  <a href="examples/open_showcase/01_2d_cart_synapse/preview.jpg"><img src="examples/open_showcase/01_2d_cart_synapse/preview.jpg" alt="01 CAR-T immune synapse" width="100%" /></a><br/>
  27 native text boxes · 3-column declarative grid · <a href="examples/open_showcase/01_2d_cart_synapse/flow.yaml">YAML</a> · <a href="examples/open_showcase/01_2d_cart_synapse/generate_svgs.py">Code</a>
</td>
<td width="50%" align="center" valign="top">
  <strong>02 · 2.5D Isometric: Superconducting Transmon &amp; Cryo Readout</strong><br/>
  <a href="examples/open_showcase/02_25d_quantum_chip/preview.jpg"><img src="examples/open_showcase/02_25d_quantum_chip/preview.jpg" alt="02 Superconducting transmon chip" width="100%" /></a><br/>
  30° exploded stack + circular JJ inset + native colorbar · <a href="examples/open_showcase/02_25d_quantum_chip/flow.yaml">YAML</a> · <a href="examples/open_showcase/02_25d_quantum_chip/generate_assets.py">Code</a>
</td>
</tr>
<tr>
<td width="50%" align="center" valign="top">
  <strong>03 · 2.5D + Real 3D Hybrid: Garnet LLZO Grain-Boundary Engineering</strong><br/>
  <a href="examples/open_showcase/03_hybrid_llzo_battery/preview.jpg"><img src="examples/open_showcase/03_hybrid_llzo_battery/preview.jpg" alt="03 LLZO solid-state battery" width="100%" /></a><br/>
  Cycles cutaways + <code>Li₇La₃Zr₂O₁₂</code> cage inset + Nyquist plots · <a href="examples/open_showcase/03_hybrid_llzo_battery/flow.yaml">YAML</a> · <a href="examples/open_showcase/03_hybrid_llzo_battery/render_llzo_scenes.py">Cycles code</a>
</td>
<td width="50%" align="center" valign="top">
  <strong>04 · Full 3D Condensed Matter: Magic-Angle Bilayer Graphene</strong><br/>
  <a href="examples/open_showcase/04_3d_moire_graphene/preview.jpg"><img src="examples/open_showcase/04_3d_moire_graphene/preview.jpg" alt="04 Magic-angle twisted bilayer graphene" width="100%" /></a><br/>
  1,654 atoms under cutaway hBN + top-down Moiré inset · <a href="examples/open_showcase/04_3d_moire_graphene/flow.yaml">YAML</a> · <a href="examples/open_showcase/04_3d_moire_graphene/render_3d.py">Cycles code</a>
</td>
</tr>
<tr>
<td colspan="2" align="center" valign="top">
  <strong>05 · Full 3D Soft Robotics + <code>mesh shoot</code>: Helical Hydrogel Microrobot</strong><br/>
  <a href="examples/open_showcase/05_3d_hydrogel_robot/preview.jpg"><img src="examples/open_showcase/05_3d_hydrogel_robot/preview.jpg" alt="05 Helical hydrogel microrobot" width="66%" /></a><br/>
  3-stage translucent SSS 3D narrative + zero-code <code>scidrawing mesh shoot</code> OBJ shots · <a href="examples/open_showcase/05_3d_hydrogel_robot/flow.yaml">YAML</a> · <a href="examples/open_showcase/05_3d_hydrogel_robot/scripts/01_build_helical_mesh.py">Mesh code</a> · <a href="examples/open_showcase/05_3d_hydrogel_robot/scripts/02_render_3d_stages.py">Cycles code</a>
</td>
</tr>
</table>

<a id="benchmarks"></a>

## Published Paper Benchmarks & Full Gallery Archive

To keep the homepage scannable, all **7 CC BY 4.0 published Fig. 1 comparisons** (*Nature Communications* & *Science Advances*, with exact DOIs and attributions), **15 pure-2D editorial vectors**, **15 mixed 3D+2D discipline examples**, and **2 Figure IR flagships** live in the dedicated gallery archive:

- **[Browse the Full English Gallery (docs/gallery_en.md)](docs/gallery_en.md)** — [7 Paper Comparisons](docs/gallery_en.md#journal-benchmarks) · [15 Native 2D Vectors](docs/gallery_en.md#editorial-2d) · [15 Mixed 3D+2D Examples](docs/gallery_en.md#disciplines) · [2 Figure IR Flagships](docs/gallery_en.md#flagships)
- **[Benchmark Sources & Rebuild Guide](examples/journal_benchmark_open/README.md)** · **[60-Second Agent Quickstart Example](examples/quickstart_agent_2d/README.md)**

<a id="reference"></a>

## Technical Reference

<p align="center">
  <img src="https://img.shields.io/badge/version-0.5.1-1D4ED8?style=flat-square" alt="Version 0.5.1" />
  <img src="https://img.shields.io/badge/Open_Workflow-Free_Canvas_%C2%B7_Deliver_%C2%B7_Review-0F766E?style=flat-square" alt="Open workflow · Free canvas · Deliver · Review" />
  <img src="https://img.shields.io/badge/models-18%20Models%20%C2%B7%2042%202D%20Primitives-334155?style=flat-square" alt="18 Models · 42 2D Primitives" />
  <img src="https://img.shields.io/badge/layouts-15%20Layouts%20%C2%B7%207%20Journal%20Styles-0369A1?style=flat-square" alt="15 Layouts · 7 Journal Styles" />
  <img src="https://img.shields.io/badge/MCP-28%20Tools%20%C2%B7%2011%20Skills-4338CA?style=flat-square" alt="28 MCP Tools · 11 Skills" />
  <img src="https://img.shields.io/badge/regression-57%20Suites%20%2B%20QA-047857?style=flat-square" alt="57 automated suites plus live QA" />
  <img src="https://img.shields.io/badge/license-MIT%20%2F%20GPL--3.0%20(worker)-475569?style=flat-square" alt="MIT / GPL-3.0 worker" />
</p>

- **MCP & Skills**: `scidrawing-mcp` (alias `sci-fig-mcp`) exposes `--profile core` (8 high-cohesion tools: `probe`, `list_models`, `figure_init`, `figure_compose`, `figure_sync`, `figure_deliver`, `critique_figure`, `review_external_figure`) or `--profile full` (28 tools), plus all 11 [Agent Skills](skills/) as MCP Resources.
- **Optional L3 Built-ins (frozen, bug-fix only)**: 18 built-in models, 42 2D primitives, 15 layouts (including `free_canvas`), and 7 journal styles are available on demand without forcing custom figures into templates.
- **Regression suite**: Run `python tests/run_regression.py --skip-qa` at the repository root to execute all 57 automated suites. See [Architecture](docs/architecture_v2.md) and [Agent Contract](docs/agent_contract.md).

<details>
<summary>Incremental local edits & object locks (<code>scidrawing lock</code>)</summary>

Lock finalized geometry in out-of-band `.locks.json` before applying incremental patches without re-rendering cached 3D scenes:

```powershell
scidrawing lock build/perovskite.project device_stack
scidrawing edit build/perovskite.project --patch patch.json --base-dir examples
scidrawing audit build/perovskite.project --journal nature_double --base-dir examples --strict
scidrawing unlock build/perovskite.project device_stack
```

See the [modeling guide (Chinese)](docs/quick_modeling_guide.md) and [CHANGELOG.md](CHANGELOG.md) for paper-style reuse and release history.

</details>

### Source Map

- **Creation & delivery core**: [draw2d.py](sci_fig/draw2d.py) · [studio3d.py](sci_fig/studio3d.py) · [anchors.py](sci_fig/anchors.py) · [deliver.py](sci_fig/deliver.py) · [setup_mcp.py](sci_fig/setup_mcp.py)
- **Open canvas & auditing**: [open_canvas.py](sci_fig/compositor/open_canvas.py) · [chem_text.py](sci_fig/compositor/chem_text.py) · [auto_layout.py](sci_fig/compositor/auto_layout.py) · [external_review.py](sci_fig/validation/external_review.py) · [svg_bbox_guard.py](sci_fig/validation/svg_bbox_guard.py)
- **Sync bridge, preview & MCP**: [pptx_bridge.py](sci_fig/pptx_bridge.py) · [preview_server.py](sci_fig/preview_server.py) · [server.py](sci_fig/mcp/server.py) · [Agent Skills](skills/) · [Release Checklist](docs/release_checklist.md)

## Licensing & Attribution

- Core package (`sci_fig`): [MIT License](LICENSE).
- Optional Blender subprocess script (`sci_fig/backends/_blender_worker.py`): imports `bpy` behind a subprocess CLI/JSON boundary and is GPL-3.0-or-later compatible when distributed with Blender (see [pyproject.toml](pyproject.toml)).
- Original published Fig. 1 panels shown on the left of the 7 comparison pairs in [docs/gallery_en.md](docs/gallery_en.md#journal-benchmarks) are used under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); preserve author, DOI, license, and modification notes when redistributing.
