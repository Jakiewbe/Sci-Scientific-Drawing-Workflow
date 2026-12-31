# `sci-fig` Cross-Agent Calling Contract (CLI + MCP + Skills + Creation SDK)

`sci-fig` (`scidrawing`) separates **Agent responsibility** (scientific semantics, modality routing, domain 2D/3D script authoring, visual narrative, self-critique) from **Engine responsibility** (schema & evidence guards, deterministic compilation, named anchor binding, atomic delivery transactions, text truth & publication auditing).

Choose the operation per panel. Route 1 combines images/photos with native editable overlays. Route 2 imports meshes, CIFs, or SVGs (including `draw2d` outputs). Route 3 uses optional frozen primitives. Route 4 reviews finished artwork directly (`scidrawing review` / `review_external_figure`) with zero YAML.

## 1. CLI ↔ MCP Parity Matrix

The MCP server (`scidrawing-mcp --workspace <dir>`, `sci-fig-mcp --workspace <dir>`, or `python -m sci_fig.mcp --workspace <dir>`) runs over standard MCP stdio JSON-RPC 2.0 (`2025-06-18` / `2025-03-26` / `2024-11-05`) with zero external MCP SDK dependencies.

| Tool / Command | CLI (`scidrawing ...` / `sci-fig ...`) | MCP (`tools/call`) | Mutation, Lock & Return Contract |
|---|---|---|---|
| `figure_init` | `scidrawing init <dir>` / `import <pptx> --out <dir>` / `analyze-ref <img> --skeleton-out <yaml>` | `figure_init({out_path, source_dir\|pptx_file\|ref_image, journal?, paper_style?, cols?, build_preview?})` | Scaffolds `free_canvas` `flow.yaml` (+ extracted assets or `paper_style.yaml`) inside workspace |
| `figure_compose` | `scidrawing flow build <spec> --out <dir> --autofix [--write-back] [--journal <preset>] [--fast-preview] [--debug-grid]` | `figure_compose({spec_file, out_dir, autofix?, write_back?, quality?, journal?, paper_style?, changes?, debug_grid?})` | Builds SVG/PPTX/PDF/PNG with deterministic autofix; returns `revision`, `preview`, top-5 `issues` (`{code, severity, id, target, message, region_mm?}`), and `out_dir/inspect_crops/` crops |
| `figure_sync` | `scidrawing sync <pptx> --to <flow.yaml>` / `scidrawing mesh shoot <mesh> --out <dir>` | `figure_sync({mode: "pptx_sync"\|"mesh_shoot", rebuild_out_dir?, ...})` | Comment-preserving PPTX->YAML sync (preserves `{ref, anchor}` via `offset_mm`; returns `rebuild_required: true` unless rebuilt) or studio mesh shots |
| `figure_deliver` | `scidrawing deliver <flow.yaml> --out <dir> [--sync edited.pptx] [--journal nature_double] [--formats pdf,png,tiff] [--dpi 600] [--manifest text_manifest.json] [--export-dir <dir>] [--strict] [--no-svg-geometry] [--allow-draft]` | `figure_deliver({project_dir, flow_yaml?, sync_pptx?, manifest_file?, journal?, formats?, dpi?, export_dir?, out_dir?, strict?, check_svg_geometry?, verify_only?, allow_draft?})` | Atomic staged delivery: optional PPTX sync -> final rebuild -> strict audit + SVG geometry + `text_manifest` -> multi-format export -> actual-export `review_external_figure` + 5-format SHA-256 parity. Returns `{ok, delivery_ready, version_hash, ...}` (previous good `out_dir` preserved on failure) |
| `probe` | `scidrawing probe [--redact-paths]` | `probe({})` | Read-only capability probe (Blender/Chrome/RDKit/etc.); CLI already outputs JSON natively (no `--json` flag); MCP always redacts host binary paths |
| `validate` | `sci-fig validate <ir_file>` | `validate({ir_file\|ir, base_dir?})` | Read-only; returns `{ok, valid, errors}` |
| `build` | `sci-fig build <ir_file> --out-dir <dir> [--backend auto\|blender\|ospray\|jolteon\|vector2d] [--quality publication\|draft]` | `build({ir_file\|ir, out_dir, backend?, samples?, quality?, modality?, base_dir?})` | Pre-validates IR, then acquires `project_exclusive_lock(out_dir)` |
| `edit` | `sci-fig edit <project_dir> ... [--quality publication\|draft]` | `edit({project_dir, operations, backend?, samples?, quality?, base_dir?, recompile?, dry_run?})` | `dry_run=true` read-only; otherwise acquires `project_exclusive_lock` |
| `lock` | `sci-fig lock <project_dir> <oid>` | `lock({project_dir, object_id, base_dir?})` | Acquires `project_exclusive_lock`, updates `.locks.json` + IR atomically |
| `unlock` | `sci-fig unlock <project_dir> <oid>` | `unlock({project_dir, object_id})` | Acquires `project_exclusive_lock`, removes `.locks.json` + IR entry |
| `review_external_figure` | `scidrawing review <file>` | `review_external_figure({figure_file, journal?, target_width_mm?})` | Read-only direct finished-art review, no YAML or compilation |
| `audit` | `sci-fig audit <project_dir>` | `audit({project_dir, journal?, base_dir?, out?, strict?})` | Read-only on `project_dir`; `out` cannot overwrite deliverables/`assets/` |
| `analyze-ref` | `sci-fig analyze-ref <image_path> [--skeleton-out <yaml>] [--canvas-preset <preset>]` | `analyze-ref({image_path, max_colors?, out?, skeleton_out?, canvas_preset?})` | Read-only on `image_path`; outputs cannot overwrite input image or each other |
| `export` | `sci-fig export <project_dir> --formats pdf,png,tiff --dpi 300 [--allow-draft]` | `export({project_dir, formats?, dpi?, out_dir?, allow_draft?})` | Acquires `project_exclusive_lock`; blocks `draft` renders unless `allow_draft=true` |

Additional local CLI helpers (not exposed over MCP by design): `scidrawing preview <flow.yaml>` (localhost live-reload SVG inspector & drag-to-edit server) and `scidrawing setup-mcp --client <client> --workspace <dir> [--profile core|full] [--write]` (dry-run by default; atomic client config generator/merger).

The server exposes 28 tools (or 8 core tools via `--profile core`: `figure_init`, `figure_compose`, `figure_sync`, `figure_deliver`, `review_external_figure`, `critique_figure`, `list_models`, `probe`). The 4 Facade tools streamline low-token-overhead agent workflows while preserving 100% compatibility with the 24 granular tools (`asset_*`, `flow_*`, `paper_build`, `inspect_render`, and low-level Figure IR tools).

## 2. Thin Creation SDK, Named Anchors & Text Truth Manifest

- **Domain-agnostic 2D / 2.5D SDK (`sci_fig.draw2d`)**: exposes `Canvas` (physical-mm SVG builder, gradients, affine transforms, `clip_rect()` returning `"url(#id)"`, `mark_anchor(name, x_mm, y_mm, visibility="visible")`, `save(svg_path, anchors_path=None)` emitting sanitizer-clean SVG + v1 `*.anchors.json` with exact SHA-256 and returning both `"anchors"` (dict of marked anchors, `{}` when empty) and `"anchors_path"` (`str | None`)), `IsoProjection` (`project(x, y, z)`, `iso_box`, `iso_prism`, `iso_cylinder`), and module-level `shade_hex(hex, factor)` (multiplicative `factor >= 0`). Drawing methods and `layer(..., color_role="shading"|"zone_tint")` emit `data-color-role="shading"|"zone_tint"` so decorative washes/shading layers are excluded from categorical CVD checks while untagged semantic entities remain strictly audited. Zero discipline-specific constructors; optional palette check delegates to `sci_fig.validation.color_audit`.
- **Thin 3D Studio SDK (`sci_fig.studio3d`)**: exposes Blender-side `setup_studio`, `fit_camera`, `project_anchors` (zero top-level `bpy` or `PIL` imports to preserve the MIT/GPL-3.0 boundary and Blender's Pillow-free Python), plus host-side `run_blender_script(script_path, *, work_dir, out_png=None, anchors_out=None, tight_crop=False, timeout_sec=300)` (tight-crop + UV remap + SHA-256 finalization). If Blender is unavailable, raises structured `BACKEND_UNAVAILABLE` with install guidance — **never silent downgrade**; Agents must ask explicit user consent before switching to 2.5D.
- **Named Anchor Sidecar v1 (`*.anchors.json`) & `flow.yaml` Binding**:
  - Schema: `{"version": 1, "asset": "<rel>", "asset_sha256": "<64-hex>", "space": "asset_uv_top_left", "size_px"|"viewbox": [...], "anchors": {"<name>": {"uv": [u, v], "visibility": "visible"|"occluded"|"unknown"}}}`.
  - Steps declare `anchors_file: panel.anchors.json`; overlay points (`pos`, `from`, `to`, `target`, `end`, `elbow`) bind `{ref: <step_id>, anchor: <name>, offset_mm?: [dx, dy]}` (`anchor` XOR `at`).
  - M1 transform guard: `image`/`photo` steps using `anchors_file` require `fit: contain` with no `crop_uv`, `auto_trim`, `remove_bg`, or `clip` (rejects `fit: cover`/`fill` or crop instead of silently mis-pointing). `plot_svg` steps reject `fit` and use `preserve_aspect: true` by default (rejecting `preserve_aspect: false`). `sync_from_pptx` preserves `{ref, anchor}` and updates `offset_mm`.
  - Native overlay typography & arrow heads: `min_font_pt` hard error floor is `5–6 pt`, while strict/review `rec_font_pt` requires `>= 7.0 pt` (`nature_*`/`acs_*`/`science_*`/`custom`) and `>= 8.0 pt` (`ieee_*`/`thesis_a4`/`slide_16x9`). `arrow` overlays support `head_style: arrow|tbar|none` (and optional `start_head_style: none|arrow|tbar`), rendering biological inhibition T-bars (`⊣`) as Illustrator-clean SVG vector bars (zero `<marker>`) and native editable PPTX cap lines (zero `<a:blip>`).
- **Scientific Text Truth Manifest (`text_manifest.json`)**:
  - Optional v1 JSON checked by `scidrawing deliver --manifest` / MCP `figure_deliver`: `{"version": 1, "required_labels": [...], "required_disclosures": [...], "forbidden_terms": [...], "editability": {"native_overlays": [...], "panel_assets": [...]}}`.
  - Verifies every required label and disclosure in **both** `figure_editable.svg` and `figure_editable.pptx` (chemical notation normalized via `sci_fig.compositor.chem_text`), rejects any `forbidden_terms`, and verifies `native_overlays` are genuine editable PPTX text shapes (not rasterized).

## 3. Three-Tier PPTX Editability Contract

| Tier | Scope | SVG (`figure_editable.svg`) | PPTX (`figure_editable.pptx`) | Re-authoring Path |
|---|---|---|---|---|
| **Tier 1** | Native overlays (`text`, chemical formulas, `arrow`, `elbow_callout`, `legend`, `colorbar`, `scale_bar`, `ring`, `zoom_connector`) & native 2D primitives | Native editable vectors & text | **Native editable** PPTX text/shapes/connectors | Edit in PowerPoint -> `deliver --sync edited.pptx` |
| **Tier 2** | `draw2d` / Origin / matplotlib `plot_svg` panels | Vector-editable inline SVG | **`whole_panel_movable`** panel (>=300 ppi); bound overlays stay Tier 1 native | Edit source script/SVG -> rebuild via `deliver` |
| **Tier 3** | `studio3d` Blender renders, external meshes, micrographs/photos | Embedded raster panel | **`whole_panel_movable`** panel; bound overlays stay Tier 1 native | Re-render via script/mesh -> `deliver` re-projects anchors |

### Finished-art review & Result/Error Contract

`review_external_figure` accepts workspace-relative PNG, JPEG, TIFF, WebP, SVG, PDF or PPTX files and five-format project directories with `journal` or positive `target_width_mm`. Reports return `status` (`PASS`/`WARN`/`FAIL`), `metrics`, and actionable `findings`.

- **CLI**: Exit `0` on pass (`strict` treats `WARN` as `1`), `1` on validation/runtime/audit/delivery fail, `2` on invalid CLI arguments.
- **MCP**: Valid JSON-RPC 2.0 responses include `content: [{type: "text", text: "<json>"}]` (plus `structuredContent` on `2025-06-18`). `figure_deliver` explicitly distinguishes transport `ok` from gate verdict `delivery_ready`.
  - `validate` returns `isError: false` with `valid: false` and `errors: [...]` on IR errors; `audit` returns `isError: false` with `overall_status` and `passed`.
  - Sandbox violations, malformed JSON/arguments, lock violations (`LOCK_VIOLATION`, `CONCURRENT_LOCK_TIMEOUT`, `CONCURRENT_MODIFICATION`), `HARD_CONSTRAINT_FAIL`, `BACKEND_GUARD`, `BACKEND_UNAVAILABLE`, and `UNLOCK_NOT_FOUND` return `isError: true` with `{ok: false, error_code, message}`.

## 4. MCP Resources
- `sci-fig://schema/v1` (`application/json`): Draft 2020-12 Figure IR v1 JSON Schema.
- `sci-fig://skills/<skill_id>` (`text/markdown`): All 11 bundled skills (`sci-fig-workflow`, `figure-grill-interview`, and 9 modular Design Skills), served from repo `skills/` in editable checkouts or packaged `sci_fig._skills_data` in wheels.

## 5. Sandbox, Locking & Zero Host Path Leakage
- **Strict Workspace Boundary**: Every MCP path argument is resolved inside `--workspace` (or explicit `--allow-roots` for read inputs). `..` traversal, UNC/network paths, drive-relative paths, NUL bytes, symlink escapes, root-directory overwrites, and `.git` writes are rejected.
- **`data_file` Isolation**: Inside MCP calls, `restrict_data_file_root(workspace)` disables repo fallback for `data_derived` files (`.cif`, `.pdb`, etc.).
- **Concurrency Safety**: Mutating tools serialize via cross-process `O_CREAT | O_EXCL` `.sci_fig.commit.lock` and optimistic `figure_ir.json` SHA-256 verification with rollback; `deliver` stages changes before atomic commit.
- **Extension Mode Trust Boundary**: Disabled by default. CLI requires `--allow-extensions`; MCP requires `--enable-extensions` plus an out-of-workspace human-approved `approved_extensions.json` SHA-256 (`EXT_PENDING_APPROVAL` otherwise).
- **Offline Runtime Safety**: `sci-fig install-runtime bpy|ospray` is CLI-only (never exposed over MCP).
- **Zero Host Path Leakage**: MCP responses redact host absolute paths (`<workspace>`, `<host>`, `<redacted-path>`), and compiled PNGs strip `tEXt`/`iTXt`/`zTXt` metadata chunks.

## 6. Portable Cross-Agent Configuration

Use `scidrawing setup-mcp --client <client> --workspace /path/to/project --profile core [--write]` (dry-run by default; atomic merge preserving unrelated entries):

| Client | Default Config Path | Config Key / Format |
|---|---|---|
| `codex` | `~/.codex/config.toml` | TOML table `[mcp_servers.scidrawing]` (`command`, `args`) |
| `opencode` (V2) | `~/.config/opencode/opencode.json` | JSON `mcp.servers.scidrawing` (`type: "local"`, `command: [exe, ...args]`) |
| `claude-code` | `~/.claude.json` | JSON `mcpServers.scidrawing` (`command`, `args`) |
| `claude-desktop` | `.../Claude/claude_desktop_config.json` | JSON `mcpServers.scidrawing` (`command`, `args`) |
| `cursor` | `~/.cursor/mcp.json` | JSON `mcpServers.scidrawing` (`command`, `args`) |
| `antigravity` | `~/.gemini/antigravity/mcp_config.json` | JSON `mcpServers.scidrawing` (`command`, `args`) |
| `generic` | Requires `--config-path` with `--write` | JSON `mcpServers.scidrawing` (`command`, `args`) |

```json
{
  "mcpServers": {
    "scidrawing": {
      "command": "scidrawing-mcp",
      "args": ["--workspace", "/path/to/your/project", "--profile", "core"]
    }
  }
}
```
Inside a venv without global `PATH`, point `"command"` to `<venv>/bin/scidrawing-mcp` (or `<venv>\\Scripts\\scidrawing-mcp.exe`), or invoke `<venv_python> -m sci_fig.mcp --workspace <dir> --profile core`. Agents without MCP can call `scidrawing <subcommand>` directly and read `skills/sci-fig-workflow/SKILL.md` plus the 10 specialist skills under `skills/`.

## 7. Cross-Device Install & Verification
```bash
py -3.12 -m venv .venv             # independent formal env (Python >= 3.10); never reuse poc/.venv
.venv/Scripts/python.exe -m pip install -e .   # or `pip install dist/*.whl`
.venv/Scripts/python.exe -m sci_fig.cli probe --redact-paths   # verify local geometry/render/QA capabilities
.venv/Scripts/python.exe -m sci_fig.mcp --help                 # verify MCP entrypoint
.venv/Scripts/python.exe tests/run_regression.py               # Phases 1–41 + 12-project real-machine PowerPoint/Chrome QA
.venv/Scripts/python.exe tests/run_regression.py --skip-qa     # 57 automated stages only, insufficient for release sign-off
```
Pinned dependency versions of the verified environment live in `requirements-lock.txt`; `.gitattributes` disables EOL conversion for scientific data files (`*.cif` etc.) so `evidence.sha256` stays byte-exact on Windows checkouts.
