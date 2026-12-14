# REVIEW.md — Phase 4 Agent Ecosystem Review Criteria

## Scope & Intent
- Phase 4 deliverables only: zero-dependency MCP stdio server (`sci_fig/mcp/`), `project_exclusive_lock` re-entrancy & `restrict_data_file_root`, path-redacted `probe_capabilities`, `skills_catalog.py`, `sci-fig mcp` / `sci-fig-mcp` CLI & packaging (`pyproject.toml`), `docs/agent_contract.md`, `skills/sci-fig-workflow/`, and `tests/test_phase4_suite.py`.
- Frozen `poc/` and `vendor/` MUST remain untouched.

## High-Priority Review Focus
1. **MCP Protocol Fidelity & Stdout Hygiene**: Valid JSON-RPC 2.0 stdio framing (`2025-06-18` / `2025-03-26` / `2024-11-05`), `NaN`/`Infinity` rejection, `tools/list` (8 tools, `additionalProperties: false`), `resources/list` + `resources/read`, and `redirect_stdout` protection so zero non-JSON lines leak to stdout.
2. **Workspace Sandbox & Data-File Containment**: Reject `..`, outside paths, UNC, drive-relative paths, NUL, symlink escapes/writes, `.git` writes, root overwrites, protected deliverables (`audit.out`, `analyze-ref.out`), AND `REPO_ROOT` fallback bypass for `data_derived` `data_file`s.
3. **Concurrency & Lock Safety**: Thread-local re-entrant `project_exclusive_lock`, cross-process serialization on `build`/`edit`/`lock`/`unlock`, `CONCURRENT_LOCK_TIMEOUT` handling, and no ghost `out_dir`/lockfile creation on invalid inputs.
4. **Zero Host Path Leakage**: `probe` (`redact_paths=True`), tool payloads, and error messages must never expose host `C:\`/`D:\`/`/Users/`/`/home/` paths.
5. **Cross-Device Packaging**: `pyproject.toml` exposes `sci-fig` + `sci-fig-mcp` and bundles `schema_v1.json` + `skills/*/SKILL.md` into wheels without duplicating markdown sources.

## Noise Reduction
- Skip pure code-style nitpicks. Merge findings sharing one root cause.
- Distinguish verified facts from inferences; cite exact file paths and line numbers.
