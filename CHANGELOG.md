# Changelog

All notable changes to SciDrawing (`sci-drawing-workflow`, import package `sci_fig`) are documented in this file.

## [0.5.1] — PyPI Distribution Rename (`sci-drawing-workflow`) & OIDC Publishing (2026-12-31)

### Changed
- **PyPI distribution name**: Renamed the PyPI distribution from `sci-fig` to `sci-drawing-workflow` (`pip install sci-drawing-workflow`, optional extras `pip install "sci-drawing-workflow[<extra>]"`).
- **Backward-compatible runtime surfaces preserved**: Python import package remains `sci_fig`, CLI/MCP console scripts remain `scidrawing`, `scidrawing-mcp`, `sci-fig`, and `sci-fig-mcp`, and MCP resource URIs remain `sci-fig://...`.
- **OIDC publishing workflow & docs**: Updated `.github/workflows/publish-pypi.yml` wheel matching and PyPI environment URL (`https://pypi.org/p/sci-drawing-workflow`), runtime install hints, release checklist, and wheel smoke tests for `0.5.1`.

## [0.5.0] — Direction A Core, Thin Creation SDKs & Lightweight Core Packaging (2026-12-31)

### Added
- **Thin domain-agnostic creation SDKs**:
  - `sci_fig.draw2d` (`Canvas`, `IsoProjection`, `iso_box`, `iso_prism`, `iso_cylinder`, `shade_hex`, `mix_hex`, `audit_palette`, `color_role="shading"|"zone_tint"`, and automatic SVG sanitizer + `*.anchors.json` v1 emission).
  - `sci_fig.studio3d` (`setup_studio`, `fit_camera`, `project_anchors`, `run_blender_script`) for deterministic real-3D Cycles scenes with tight-cropped anchor projection and explicit `BACKEND_UNAVAILABLE` gating when Blender is absent.
  - `sci_fig.anchors` (`*.anchors.json` v1 schema with SHA-256 asset binding and `{ref, anchor, offset_mm}` resolution in `free_canvas`).
- **Atomic strict 5-format delivery (`sci_fig.deliver` / `scidrawing deliver` / MCP `figure_deliver`)**:
  - Stages builds in a temporary workspace, optionally syncs PPTX edits (`--sync`), runs strict `audit` + live Chromium CDP SVG glyph geometry checks + `text_manifest.json` verification + 5-format `review` (SVG, PPTX, PDF, 300/600 DPI PNG, 600 DPI TIFF) with hash parity, and commits atomically (rolling back cleanly on any failure).
- **One-command MCP configuration (`sci_fig.setup_mcp` / `scidrawing setup-mcp`)**:
  - Dry-run and atomic `--write` support for `claude-code`, `claude-desktop`, `cursor`, `antigravity`, `codex` (`config.toml` `[mcp_servers.scidrawing]`), `opencode` (`opencode.json`), and `generic`, with `--profile core` (8 core tools) and `--profile full` (28 tools).
- **M1.1 blind-test polish & biology/chemistry ergonomics**:
  - Inhibition T-bar arrowheads (`head_style: tbar`, `start_head_style: tbar`) in both SVG and native PPTX connectors.
  - Rational polygon / shading `data-color-role` (`shading`, `zone_tint`) filtering in `L2_COLOR_CVD` so decorative washes and 2.5D shaded walls do not produce false-positive categorical color collisions while semantic entities stay strictly audited.
  - Accurate `JOURNAL_PRESETS` font floors (`5–6 pt` hard floor; `>=7.0 pt` strict for Nature/ACS/Science/custom; `>=8.0 pt` strict for IEEE/thesis/slide) and artwork-vs-report metadata hygiene across skills and contracts.
- **60-second Direction A quickstart example (`examples/quickstart_agent_2d/`)**:
  - Runnable `generate.py` + `flow.yaml` + `preview.jpg` exercising `draw2d.Canvas`, `IsoProjection`, `data_color_role="shading"`, `anchors_file`, chemical sub/superscripts, and `head_style: tbar` with zero Blender.
- **Dedicated bilingual gallery archives & release docs**:
  - `docs/gallery.md` and `docs/gallery_en.md` archiving all 7 CC BY 4.0 published paper comparisons, 15 pure-2D editorial vectors, 15 mixed discipline examples, and 2 Figure IR flagships.
  - `docs/release_checklist.md` with GitHub repository metadata, wheel/sdist checks, and human-gated release steps.

### Changed
- **Lightweight core dependency split (Milestone 2)**:
  - Core `sci-fig` installation covers 2D/2.5D `draw2d`, `free_canvas`, native SVG/PPTX, `deliver`, `review`, `sync`, and MCP without requiring `scipy`, `trimesh`, `ase`, `scikit-image`, or Blender.
  - Heavy domain dependencies are exposed as clean optional extras: `[mesh]` (`trimesh`, `scikit-image`, `scipy`), `[crystal]` (`ase`, `scipy`), `[analysis]` (`scipy`), `[chemistry]` (`rdkit`), `[full]`, and `[all]`.
- **Direction A homepage & workflow banners**:
  - Streamlined `README.md` and `README_EN.md` to ~240–270 lines with first-screen Direction A positioning, 3-card multi-modal hero grid (`01`, `02`, `04`), honest 3-tier PPTX editability truth, no-Blender gate, and refreshed pure-vector `assets/workflow_banner.svg` & `assets/workflow_banner_en.svg`.
  - Tightened `skills/sci-fig-workflow/SKILL.md` (<=8,500 chars) and synchronized `docs/agent_contract.md`.

### Frozen Boundaries
- Built-in L3 catalog remains intentionally frozen at 18 models, 42 2D primitives, 15 flow layouts (14 legacy + `free_canvas`), and 12 journal layouts (bug fixes only).

## [0.4.2] — Agent Ergonomics, Sandbox Robustness & Layout Awareness

- MCP multi-root sandbox, Chrome/Edge crashpad fallback, flexible `mesh_shoot` with UV anchors, alpha-aware layout, font aliases & SVG 1.1 review checks (tag `v0.4.2` at `b33a310`).
