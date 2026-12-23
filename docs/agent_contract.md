# `sci-fig` Cross-Agent Calling Contract (CLI + MCP + Skills)

`sci-fig` separates **Agent responsibility** (scientific semantics, abstraction modality, visual narrative, color/material direction, critique) from **Engine responsibility** (schema & evidence guards, deterministic 3D/2D compilation, atomic locking, pixel/publication auditing).

Choose the operation per panel. Route 1 combines images with editable overlays. Route 2 imports geometry or scientific data. Route 3 uses optional primitives. Route 4 reviews finished artwork directly. There is no mandatory build or preview loop.

## 1. CLI ↔ MCP Parity Matrix

The MCP server (`sci-fig-mcp --workspace <dir>` or `sci-fig mcp --workspace <dir>` or `python -m sci_fig.mcp --workspace <dir>`) runs over standard MCP stdio JSON-RPC 2.0 (`2025-06-18` / `2025-03-26` / `2024-11-05`) with zero external MCP SDK dependencies.

| Tool / Command | CLI (`sci-fig ...`) | MCP (`tools/call`) | Mutation & Lock Behavior |
|---|---|---|---|
| `figure_init` | `scidrawing init <dir>` / `import <pptx> --out <dir>` / `analyze-ref <img> --skeleton-out <yaml>` | `figure_init({out_path, source_dir\|pptx_file\|ref_image, journal?, paper_style?, cols?, build_preview?})` | Creates/scaffolds `free_canvas` `flow.yaml` (+ extracted assets or `paper_style.yaml`) inside workspace |
| `figure_compose` | `scidrawing flow build <spec> --out <dir> --autofix [--write-back] [--journal <preset>] [--fast-preview]` | `figure_compose({spec_file, out_dir, autofix?, write_back?, quality?, journal?, paper_style?, changes?, debug_grid?})` | Builds SVG/PPTX/PDF/PNG with deterministic autofix + lightweight critique summary |
| `figure_sync` | `scidrawing sync <pptx> --to <flow.yaml>` / `scidrawing mesh shoot <mesh> --out <dir>` | `figure_sync({mode: "pptx_sync"\|"mesh_shoot", ...})` | Comment-preserving PPTX->YAML coordinate/text sync or multi-view transparent studio mesh shots |
| `figure_deliver` | `scidrawing audit` + `export --dpi 600` + `review` | `figure_deliver({project_dir, journal?, formats?, dpi?, out_dir?, allow_draft?, strict?})` | One-shot strict audit, isolated publication export, and 5-format `review_external_figure` verification |
| `probe` | `sci-fig probe [--redact-paths]` | `probe({})` | Read-only; MCP always redacts host binary paths |
| `validate` | `sci-fig validate <ir_file>` | `validate({ir_file\|ir, base_dir?})` | Read-only; returns `{ok, valid, errors}` |
| `build` | `sci-fig build <ir_file> --out-dir <dir> [--backend auto\|blender\|ospray\|jolteon\|vector2d] [--quality publication\|draft]` | `build({ir_file\|ir, out_dir, backend?, samples?, quality?, modality?, base_dir?})` | Pre-validates IR, then acquires `project_exclusive_lock(out_dir)` |
| `edit` | `sci-fig edit <project_dir> ... [--quality publication\|draft]` | `edit({project_dir, operations, backend?, samples?, quality?, base_dir?, recompile?, dry_run?})` | `dry_run=true` read-only; otherwise acquires `project_exclusive_lock` |
| `lock` | `sci-fig lock <project_dir> <oid>` | `lock({project_dir, object_id, base_dir?})` | Acquires `project_exclusive_lock`, updates `.locks.json` + IR atomically |
| `unlock` | `sci-fig unlock <project_dir> <oid>` | `unlock({project_dir, object_id})` | Acquires `project_exclusive_lock`, removes `.locks.json` + IR entry |
| `review_external_figure` | `scidrawing review <file>` | `review_external_figure({figure_file, journal?, target_width_mm?})` | Read-only direct finished-art review, no YAML or compilation |
| `audit` | `sci-fig audit <project_dir>` | `audit({project_dir, journal?, base_dir?, out?, strict?})` | Read-only on `project_dir`; `out` cannot overwrite deliverables/`assets/` |
| `analyze-ref` | `sci-fig analyze-ref <image_path> [--skeleton-out <yaml>] [--canvas-preset <preset>]` | `analyze-ref({image_path, max_colors?, out?, skeleton_out?, canvas_preset?})` | Read-only on `image_path`; outputs cannot overwrite input image or each other |
| `export` | `sci-fig export <project_dir> --formats pdf,png,tiff --dpi 300 [--allow-draft]` | `export({project_dir, formats?, dpi?, out_dir?, allow_draft?})` | Acquires `project_exclusive_lock`; blocks `draft` renders unless `allow_draft=true` |

Additional local CLI helpers (not exposed over MCP by design): `scidrawing preview <flow.yaml>` (localhost live-reload SVG inspector & drag-to-edit server) and `scidrawing setup-mcp --client <client> --workspace <dir> [--profile core|full] [--write]` (atomic client config generator/merger).

The server exposes 28 tools (or 8 core tools via `--profile core`: `figure_init`, `figure_compose`, `figure_sync`, `figure_deliver`, `review_external_figure`, `critique_figure`, `list_models`, `probe`). The 4 Facade tools streamline low-token-overhead agent workflows while preserving 100% compatibility with the 24 granular tools (`asset_*`, `flow_*`, `paper_build`, `inspect_render`, and low-level Figure IR tools). Use `list_models` for open assets, open-workflow helpers, optional models, layouts and parameters.

### Finished-art review

`review_external_figure` accepts workspace-relative PNG, JPEG, TIFF, WebP, SVG, PDF or PPTX files and five-format project directories. Pass `journal` or a positive `target_width_mm`. The CLI also supports `--out report.json` and an optional raster `--board comparison.jpg`. A report contains `status` (PASS, WARN or FAIL), `metrics` and `findings` with suggested actions. Raster PPI uses the target column. PPTX uses physical placement after crop and group transforms. Color separation and margins are screening estimates. Inspect artwork at print size and check any inherited fonts, outlined text and source calibration manually.

### Result & Error Contract
- **CLI**: Exit `0` on pass (`strict` audit treats `WARN` as `1`), `1` on validation/runtime/audit fail, `2` on invalid CLI arguments.
- **MCP**: Valid JSON-RPC 2.0 responses include `content: [{type: "text", text: "<json>"}]` (plus `structuredContent` on `2025-06-18`).
  - `validate` returns `isError: false` with `valid: false` and `errors: [...]` when IR checks fail cleanly.
  - `audit` returns `isError: false` with `overall_status` (`PASS` / `WARN` / `FAIL`) and `passed` (`true`/`false` respecting `strict`).
  - Sandbox violations, malformed JSON/arguments, lock violations (`LOCK_VIOLATION`, `CONCURRENT_LOCK_TIMEOUT`, `CONCURRENT_MODIFICATION`), `HARD_CONSTRAINT_FAIL`, `BACKEND_GUARD`, and `UNLOCK_NOT_FOUND` return `isError: true` with `{ok: false, error_code, message}`.

## 2. MCP Resources
- `sci-fig://schema/v1` (`application/json`): Draft 2020-12 Figure IR v1 JSON Schema.
- `sci-fig://skills/<skill_id>` (`text/markdown`): All 11 bundled skills (`sci-fig-workflow`, `figure-grill-interview` and 9 Design Skills), served from repo `skills/` in editable checkouts or packaged `sci_fig._skills_data` in wheels.

## 3. Sandbox, Locking & Zero Host Path Leakage
- **Strict Workspace Boundary**: Every MCP path argument (`ir_file`, `out_dir`, `project_dir`, `base_dir`, `image_path`, `figure_file`, `out`) is resolved inside `--workspace`. `..` traversal, UNC/network paths, drive-relative paths, NUL bytes, symlink escapes, symlink writes, root-directory overwrites, and `.git` writes are rejected. `audit.out` forbids overwriting the target `project_dir` deliverables and `assets/` (and `.git`), while permitting report files elsewhere within `--workspace`. `analyze-ref.out` forbids overwriting the input image (and `.git`); it takes no `project_dir` and permits report files elsewhere within `--workspace`.
- **`data_file` Isolation**: Inside MCP calls, `restrict_data_file_root(workspace)` disables the repo fallback for `data_derived` files (`.cif`, `.pdb`, etc.), ensuring isolated workspaces cannot read files outside `--workspace`.
- **Concurrency Safety**: All MCP mutating tools serialize via cross-process `O_CREAT | O_EXCL` `.sci_fig.commit.lock` (thread-local re-entrant) and optimistic `figure_ir.json` SHA-256 verification with rollback.
- **Extension Mode Trust Boundary**: Disabled by default. CLI requires explicit `--allow-extensions`; MCP requires BOTH `--enable-extensions` AND an out-of-workspace `approved_extensions.json` containing the script's SHA-256 approved by a human via `sci-fig ext approve <sha>` (unapproved scripts fail with `EXT_PENDING_APPROVAL`).
- **Offline Runtime Safety**: Explicit `sci-fig install-runtime bpy|ospray` is **CLI-only** (not exposed over MCP) so sandboxed MCP agents never initiate network downloads or mutate user-home environments silently.
- **Zero Host Path Leakage**: MCP responses strip or replace host absolute paths (`<workspace>`, `<host>`, `<redacted-path>`), and compiled `figure.project/` PNGs strip `tEXt`/`iTXt`/`zTXt` metadata chunks.

## 4. Portable Cross-Agent Configuration

`FlowSpec` supports `layout: free_canvas`, `canvas_preset`, `crop_uv`, native multiline overlays, curved or dashed arrows, `ring`, `scale_bar`, and `font_family` plus `cjk_font_family`. Route 4 can review an existing PNG, SVG, or PPTX directly through `scidrawing review` or `review_external_figure` without writing YAML.

### MCP Clients (Claude Code / Claude Desktop / Cursor / Antigravity / OpenCode)
```json
{
  "mcpServers": {
    "sci-fig": {
      "command": "sci-fig-mcp",
      "args": ["--workspace", "/path/to/your/project"]
    }
  }
}
```
If `sci-fig-mcp` is inside a virtual environment without global `PATH` activation, point `"command"` to `<venv>/bin/sci-fig-mcp` (Linux/macOS) or `<venv>\\Scripts\\sci-fig-mcp.exe` (Windows), or run `<venv_python> -m sci_fig.mcp --workspace <dir>`.

### CLI Fallback (Agents Without MCP)
Use `sci-fig <subcommand>` directly and read `skills/sci-fig-workflow/SKILL.md` and choose among the 10 other skills under `skills/`.

## 5. Cross-Device Install & Verification
```bash
py -3.12 -m venv .venv             # independent formal env (Python >= 3.10); never reuse poc/.venv
.venv/Scripts/python.exe -m pip install -e .   # or `pip install dist/*.whl`
.venv/Scripts/python.exe -m sci_fig.cli probe --redact-paths   # verify local geometry/render/QA capabilities
.venv/Scripts/python.exe -m sci_fig.mcp --help                 # verify MCP entrypoint
.venv/Scripts/python.exe tests/run_regression.py               # Phases 1–41 + 12-project real-machine PowerPoint/Chrome QA
.venv/Scripts/python.exe tests/run_regression.py --skip-qa     # 50 automated stages only, insufficient for release sign-off
```
Pinned dependency versions of the verified environment live in `requirements-lock.txt`; `.gitattributes` disables EOL conversion for scientific data files (`*.cif` etc.) so `evidence.sha256` stays byte-exact on Windows checkouts.
