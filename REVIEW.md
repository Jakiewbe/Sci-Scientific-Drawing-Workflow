# REVIEW.md — Phase 11 Official `bpy` Runtime, Persistent Cycles Worker, `draft/publication` Split & Decoupled Geometry Cache

## Scope & Baseline
- Baseline is `57bffe3` (Phase 10 PASS). Frozen `poc/` and `vendor/` remain untouched.
- Phase 11 deliverables:
  1. **Official `bpy` Runtime Discovery (`capabilities.py`)**: `find_bpy_python()` (`SCI_FIG_BPY_PYTHON` / current interpreter / `~/.sci-fig/bpy-venv/`) + `select_cycles_runtime()` + redacted `probe_capabilities()` `bpy_module` entry; `blender_cpu` routes cleanly on `bpy`-only hosts without full Blender GUI.
  2. **Persistent Cycles Worker (`_blender_worker.py`, `render_engines.py`)**: `--serve` NDJSON daemon with sentinel + atomic `reply_json` framing (immune to Cycles stdout noise), `max_jobs=32` recycling, per-job timeouts, `atexit` + MCP `finally` zero-orphan shutdown, works for both `bpy` and `blender.exe`.
  3. **Explicit `draft` vs `publication` Split & Anti-Silent-Downgrade Gates (`render_engines.py`, `compiler.py`, `editor.py`, `cli.py`, `mcp/server.py`, `render_audit.py`, `export/publication.py`)**: SSOT `RENDER_QUALITY_PRESETS`, `audit` rejects draft via `DRAFT_QUALITY_NOT_FOR_PUBLICATION`, `export` refuses draft via `EXPORT_DRAFT_FORBIDDEN` unless `allow_draft=True`; upgrading `draft -> publication` resets default samples to 20.
  4. **Decoupled Geometry Cache (`cache.py`, `compiler.py`)**: `compute_geometry_hash` caches `<gid>_geom_<hash>.glb` + `.geom.json` independently from camera/lookdev/quality/samples while preserving legacy `publication` render hashes 100%.

## High-Priority Review Focus
1. **Subprocess & IPC Safety (`_blender_worker.py`, `render_engines.py`)**: Pipe deadlock immunity (stdout+stderr drained), clean process termination on timeout/crash/shutdown, no stale temp files or orphan Blender/Python processes.
2. **Quality Gate & Hash Integrity (`cache.py`, `compiler.py`, `editor.py`, `render_audit.py`, `export/publication.py`)**: Draft assets cannot collide with publication hashes or silently pass audit/export; upgrading `draft -> publication` never retains draft 8 spp; `geometry_hash` invalidates whenever GLB bytes would change.
3. **Security & Backwards Compatibility (`capabilities.py`, `mcp/server.py`)**: Redacted `probe` leaks zero host paths; Phase 1–10 suites & legacy publication caches remain 100% compatible.

## Noise Reduction
- Skip pure style nitpicks. Merge findings sharing one root cause. Cite exact file paths and line numbers; distinguish verified facts from inferences.
