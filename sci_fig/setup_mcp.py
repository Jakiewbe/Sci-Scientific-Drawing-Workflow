"""One-command MCP client configuration generator and safe atomic JSON/TOML merger."""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path
from typing import Any, NoReturn, Sequence

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]

from sci_fig.compositor.atomic import atomic_write_text

SUPPORTED_MCP_CLIENTS: tuple[str, ...] = (
    "claude-code",
    "claude-desktop",
    "cursor",
    "antigravity",
    "codex",
    "opencode",
    "generic",
)
SUPPORTED_MCP_PROFILES: tuple[str, ...] = ("core", "full")
SERVER_KEY = "scidrawing"

_TOML_SIMPLE_ESCAPES: dict[str, str] = {
    "\\": "\\\\",
    '"': '\\"',
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}


def detect_mcp_command(*, prefer_python_module: bool = False) -> tuple[str, list[str]]:
    """Auto-detect `scidrawing-mcp` beside `sys.executable`, falling back to `python -m sci_fig.mcp`.

    When `prefer_python_module=True`, always emit `[sys.executable, "-m", "sci_fig.mcp"]`
    so Windows editable upgrades (`pip install -e .`) never hit `WinError 32` on a locked `.exe`.
    """
    py_exe = Path(sys.executable).resolve()
    if prefer_python_module:
        return str(py_exe), ["-m", "sci_fig.mcp"]
    scripts_dir = py_exe.parent
    candidates = ("scidrawing-mcp.exe", "scidrawing-mcp") if os.name == "nt" else ("scidrawing-mcp",)
    for name in candidates:
        cand = scripts_dir / name
        if cand.is_file():
            return str(cand), []
    return str(py_exe), ["-m", "sci_fig.mcp"]


def default_client_config_path(client: str) -> Path | None:
    """Return the conventional user config path (JSON or TOML) for a supported MCP client."""
    home = Path.home()
    if client == "claude-code":
        return home / ".claude.json"
    if client == "claude-desktop":
        if os.name == "nt":
            appdata = Path(os.environ.get("APPDATA", str(home / "AppData" / "Roaming")))
            return appdata / "Claude" / "claude_desktop_config.json"
        if sys.platform == "darwin":
            return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
        return home / ".config" / "Claude" / "claude_desktop_config.json"
    if client == "cursor":
        return home / ".cursor" / "mcp.json"
    if client == "antigravity":
        return home / ".gemini" / "antigravity" / "mcp_config.json"
    if client == "codex":
        return home / ".codex" / "config.toml"
    if client == "opencode":
        return home / ".config" / "opencode" / "opencode.json"
    if client == "generic":
        return None
    raise ValueError(f"Unsupported MCP client {client!r}; choose from {SUPPORTED_MCP_CLIENTS}")


def _read_existing_json_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Existing MCP config '{path}' contains invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"Existing MCP config '{path}' root must be a JSON object")
    return parsed


def _toml_quote(value: str) -> str:
    """Serialize a Python string as a valid TOML 1.0 basic string."""
    out: list[str] = ['"']
    for ch in value:
        esc = _TOML_SIMPLE_ESCAPES.get(ch)
        if esc is not None:
            out.append(esc)
        else:
            code = ord(ch)
            if code < 0x20 or code == 0x7F:
                out.append(f"\\u{code:04x}")
            else:
                out.append(ch)
    out.append('"')
    return "".join(out)


def _render_codex_toml_section(command: str, args: Sequence[str]) -> str:
    quoted_args = ", ".join(_toml_quote(a) for a in args)
    return (
        f"[mcp_servers.{SERVER_KEY}]\n"
        f"command = {_toml_quote(command)}\n"
        f"args = [{quoted_args}]\n"
    )


def _scan_toml_headers(lines: list[str]) -> tuple[list[tuple[int, str, str]], list[bool]]:
    """Lexically scan TOML lines to locate real table (`[...]`) and AOT (`[[...]]`) headers.

    Tracks single-line and multi-line basic/literal strings plus bracket/brace nesting so
    strings like `\"\"\"\\n[mcp_servers.scidrawing]\\n\"\"\"` or nested arrays are never
    misidentified as section headers.
    """
    headers: list[tuple[int, str, str]] = []
    starts_normal: list[bool] = []
    state = "NORMAL"  # NORMAL | ML_BASIC | ML_LITERAL
    bracket_depth = 0
    brace_depth = 0

    for line_no, line in enumerate(lines):
        is_normal_start = state == "NORMAL" and bracket_depth == 0 and brace_depth == 0
        starts_normal.append(is_normal_start)

        if is_normal_start:
            stripped = line.lstrip(" \t")
            if stripped.startswith("[["):
                headers.append((line_no, "aot", line))
            elif stripped.startswith("["):
                headers.append((line_no, "table", line))

        i = 0
        n = len(line)
        while i < n:
            if state == "NORMAL":
                ch = line[i]
                if ch == "#":
                    break
                if line.startswith('"""', i):
                    state = "ML_BASIC"
                    i += 3
                    continue
                if line.startswith("'''", i):
                    state = "ML_LITERAL"
                    i += 3
                    continue
                if ch == '"':
                    i += 1
                    while i < n:
                        if line[i] == "\\":
                            i += 2
                            continue
                        if line[i] == '"':
                            i += 1
                            break
                        i += 1
                    continue
                if ch == "'":
                    i += 1
                    while i < n and line[i] != "'":
                        i += 1
                    if i < n:
                        i += 1
                    continue
                if ch == "[":
                    bracket_depth += 1
                elif ch == "]":
                    bracket_depth = max(0, bracket_depth - 1)
                elif ch == "{":
                    brace_depth += 1
                elif ch == "}":
                    brace_depth = max(0, brace_depth - 1)
                i += 1
            elif state == "ML_BASIC":
                if line[i] == "\\":
                    i += 2
                    continue
                if line.startswith('"""', i):
                    # In TOML, up to 2 trailing quotes can precede the closing delimiter.
                    end = i + 3
                    while end < n and line[end] == '"':
                        end += 1
                    state = "NORMAL"
                    i = end
                    continue
                i += 1
            else:  # ML_LITERAL
                if line.startswith("'''", i):
                    end = i + 3
                    while end < n and line[end] == "'":
                        end += 1
                    state = "NORMAL"
                    i = end
                    continue
                i += 1

    return headers, starts_normal


def _toml_header_is_target(header_line: str) -> bool:
    """Return True iff `header_line` is a standard table header for `[mcp_servers.scidrawing]`."""
    if tomllib is None:
        return False
    try:
        parsed = tomllib.loads(header_line + "\n")
    except Exception:
        return False
    return parsed == {"mcp_servers": {SERVER_KEY: {}}}


def _toml_values_equal(a: Any, b: Any) -> bool:
    """Deep equality for parsed TOML values that handles NaN floats and bool/int distinction."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) and math.isnan(b):
            return True
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a.keys()) != set(b.keys()):
            return False
        return all(_toml_values_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_toml_values_equal(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def _update_toml_section_body(
    body_lines: Sequence[str],
    command: str,
    args: Sequence[str],
) -> list[str]:
    """Update only `command` and `args` within an existing TOML table body, preserving other keys/comments."""
    if tomllib is None:
        raise RuntimeError("Python 3.11+ 'tomllib' (or 'tomli') is required to update TOML section body")
    cmd_line = f"command = {_toml_quote(command)}"
    quoted_args = ", ".join(_toml_quote(a) for a in args)
    args_line = f"args = [{quoted_args}]"

    # Partition body_lines into logical top-level statements (respecting multiline strings/arrays/inline tables)
    spans: list[tuple[int, int, str]] = []
    state = "NORMAL"
    bracket_depth = 0
    brace_depth = 0
    stmt_start: int | None = None

    for idx, line in enumerate(body_lines):
        at_top = state == "NORMAL" and bracket_depth == 0 and brace_depth == 0
        if at_top and stmt_start is None:
            stripped = line.lstrip(" \t")
            if not stripped or stripped.startswith("#"):
                spans.append((idx, idx, "trivia"))
                continue
            stmt_start = idx

        i = 0
        n = len(line)
        while i < n:
            if state == "NORMAL":
                ch = line[i]
                if ch == "#":
                    break
                if line.startswith('"""', i):
                    state = "ML_BASIC"
                    i += 3
                    continue
                if line.startswith("'''", i):
                    state = "ML_LITERAL"
                    i += 3
                    continue
                if ch == '"':
                    i += 1
                    while i < n:
                        if line[i] == "\\":
                            i += 2
                            continue
                        if line[i] == '"':
                            i += 1
                            break
                        i += 1
                    continue
                if ch == "'":
                    i += 1
                    while i < n and line[i] != "'":
                        i += 1
                    if i < n:
                        i += 1
                    continue
                if ch == "[":
                    bracket_depth += 1
                elif ch == "]":
                    bracket_depth = max(0, bracket_depth - 1)
                elif ch == "{":
                    brace_depth += 1
                elif ch == "}":
                    brace_depth = max(0, brace_depth - 1)
                i += 1
            elif state == "ML_BASIC":
                if line[i] == "\\":
                    i += 2
                    continue
                if line.startswith('"""', i):
                    end = i + 3
                    while end < n and line[end] == '"':
                        end += 1
                    state = "NORMAL"
                    i = end
                    continue
                i += 1
            else:  # ML_LITERAL
                if line.startswith("'''", i):
                    end = i + 3
                    while end < n and line[end] == "'":
                        end += 1
                    state = "NORMAL"
                    i = end
                    continue
                i += 1

        if stmt_start is not None and state == "NORMAL" and bracket_depth == 0 and brace_depth == 0:
            spans.append((stmt_start, idx, "stmt"))
            stmt_start = None

    if stmt_start is not None:
        spans.append((stmt_start, len(body_lines) - 1, "stmt"))

    out: list[str] = []
    replaced_cmd = False
    replaced_args = False
    for s0, s1, kind in spans:
        chunk = list(body_lines[s0 : s1 + 1])
        if kind == "trivia":
            out.extend(chunk)
            continue
        parsed_chunk: dict[str, Any] | None = None
        if tomllib is not None:
            try:
                parsed_chunk = tomllib.loads("\n".join(chunk) + "\n")
            except Exception:
                parsed_chunk = None
        if isinstance(parsed_chunk, dict) and len(parsed_chunk) == 1:
            k, v = next(iter(parsed_chunk.items()))
            if k == "command" and not isinstance(v, dict):
                out.append(cmd_line)
                replaced_cmd = True
                continue
            if k == "args" and not isinstance(v, dict):
                out.append(args_line)
                replaced_args = True
                continue
        out.extend(chunk)

    if not replaced_cmd or not replaced_args:
        missing_lines: list[str] = []
        if not replaced_cmd:
            missing_lines.append(cmd_line)
        if not replaced_args:
            missing_lines.append(args_line)
        out.extend(missing_lines)
    return out


def _merge_codex_toml(
    raw: str,
    command: str,
    args: Sequence[str],
    *,
    path: Path,
) -> tuple[str, list[str]]:
    """Safely merge `[mcp_servers.scidrawing]` into a Codex TOML config, preserving comments/sections.

    Raises ValueError with the exact TOML snippet whenever the existing file cannot be parsed
    or safely merged without risking corruption to user-authored TOML structures.
    """
    snippet = _render_codex_toml_section(command, args)

    def _fail(reason: str) -> NoReturn:
        raise ValueError(
            f"Cannot safely update Codex TOML config '{path}': {reason}.\n"
            f"Existing file was left untouched. Add or update this TOML snippet manually:\n\n"
            f"{snippet}"
        )

    if not raw.strip():
        return snippet, []

    if tomllib is None:
        _fail("Python 3.11+ 'tomllib' (or 'tomli') is required to merge existing TOML safely")

    try:
        parsed_before = tomllib.loads(raw)
    except Exception as exc:
        _fail(f"existing file contains invalid TOML ({exc})")

    existing_servers_raw = parsed_before.get("mcp_servers")
    if existing_servers_raw is None:
        existing_servers: dict[str, Any] = {}
    elif isinstance(existing_servers_raw, dict):
        existing_servers = existing_servers_raw
    else:
        _fail("'mcp_servers' is not a TOML table")

    if SERVER_KEY in existing_servers and not isinstance(existing_servers[SERVER_KEY], dict):
        _fail(f"'mcp_servers.{SERVER_KEY}' is not a TOML table")

    preserved_servers = sorted(k for k in existing_servers if k != SERVER_KEY)

    lines = raw.splitlines()
    headers, starts_normal = _scan_toml_headers(lines)
    matching = [
        idx
        for idx, (_line_no, kind, raw_line) in enumerate(headers)
        if kind == "table" and _toml_header_is_target(raw_line)
    ]

    if SERVER_KEY in existing_servers:
        if len(matching) != 1:
            _fail(
                f"'mcp_servers.{SERVER_KEY}' is defined via inline table, dotted key, or implicit "
                f"sub-table rather than a standalone [mcp_servers.{SERVER_KEY}] section"
            )
        hdr_idx = matching[0]
        start_line = headers[hdr_idx][0]
        next_header_line = headers[hdr_idx + 1][0] if hdr_idx + 1 < len(headers) else len(lines)

        # Preserve any blank lines and leading comments belonging to the following section (or EOF).
        end_line = next_header_line
        while end_line > start_line + 1 and starts_normal[end_line - 1]:
            candidate = lines[end_line - 1]
            if candidate.strip() == "" or candidate.lstrip(" \t").startswith("#"):
                end_line -= 1
            else:
                break

        body_lines = lines[start_line + 1 : end_line]
        updated_body = _update_toml_section_body(body_lines, command, args)
        new_lines = lines[: start_line + 1] + updated_body + lines[end_line:]
        merged_text = "\n".join(new_lines) + "\n"
    else:
        prefix = raw.rstrip("\r\n")
        merged_text = f"{prefix}\n\n{snippet}"

    try:
        parsed_after = tomllib.loads(merged_text)
    except Exception as exc:
        _fail(
            f"merged TOML failed validation ({exc}); existing 'mcp_servers' may be an inline table"
        )

    after_servers = parsed_after.get("mcp_servers")
    if not isinstance(after_servers, dict) or SERVER_KEY not in after_servers:
        _fail(f"merged TOML missing [mcp_servers.{SERVER_KEY}] table")
    after_entry = after_servers[SERVER_KEY]
    if not isinstance(after_entry, dict) or after_entry.get("command") != command or after_entry.get("args") != list(args):
        _fail(f"merged [mcp_servers.{SERVER_KEY}] entry did not round-trip cleanly")

    if SERVER_KEY in existing_servers:
        for entry_key, before_entry_val in existing_servers[SERVER_KEY].items():
            if entry_key in ("command", "args"):
                continue
            if entry_key not in after_entry or not _toml_values_equal(after_entry[entry_key], before_entry_val):
                _fail(
                    f"post-merge check detected unexpected change to mcp_servers.{SERVER_KEY}.{entry_key!r}"
                )

    for key, before_val in parsed_before.items():
        if key == "mcp_servers":
            continue
        if key not in parsed_after or not _toml_values_equal(parsed_after[key], before_val):
            _fail(f"post-merge check detected unexpected change to top-level TOML key {key!r}")

    for srv_key, before_srv in existing_servers.items():
        if srv_key == SERVER_KEY:
            continue
        if srv_key not in after_servers or not _toml_values_equal(after_servers[srv_key], before_srv):
            _fail(f"post-merge check detected unexpected change to [mcp_servers.{srv_key}]")

    return merged_text, preserved_servers


def _merge_opencode_json(
    existing: dict[str, Any],
    entry: dict[str, Any],
    *,
    path: Path,
    snippet_text: str,
) -> tuple[dict[str, Any], list[str]]:
    mcp_raw = existing.get("mcp")
    if mcp_raw is None:
        mcp_obj: dict[str, Any] = {}
    elif isinstance(mcp_raw, dict):
        mcp_obj = dict(mcp_raw)
    else:
        raise ValueError(
            f"Existing OpenCode MCP config '{path}' has non-object 'mcp'; refusing to overwrite.\n"
            f"Add this snippet manually:\n\n{snippet_text}"
        )

    servers_raw = mcp_obj.get("servers")
    if servers_raw is None:
        servers: dict[str, Any] = {}
    elif isinstance(servers_raw, dict):
        servers = dict(servers_raw)
    else:
        raise ValueError(
            f"Existing OpenCode MCP config '{path}' has non-object 'mcp.servers'; refusing to overwrite.\n"
            f"Add this snippet manually:\n\n{snippet_text}"
        )

    preserved_servers = sorted(k for k in servers if k != SERVER_KEY)
    servers[SERVER_KEY] = entry
    mcp_obj["servers"] = servers
    merged = dict(existing)
    merged["mcp"] = mcp_obj
    return merged, preserved_servers


def _inspect_preserved_servers(client: str, target_path: Path) -> list[str]:
    """Best-effort inspection of other configured MCP servers during dry-run."""
    try:
        if client == "codex":
            if tomllib is None:
                return []
            raw = target_path.read_text(encoding="utf-8-sig")
            if not raw.strip():
                return []
            parsed = tomllib.loads(raw)
            servers_raw = parsed.get("mcp_servers")
            if isinstance(servers_raw, dict):
                return sorted(k for k in servers_raw if k != SERVER_KEY)
            return []
        existing = _read_existing_json_config(target_path)
        if client == "opencode":
            mcp_raw = existing.get("mcp")
            if isinstance(mcp_raw, dict):
                servers_raw = mcp_raw.get("servers")
                if isinstance(servers_raw, dict):
                    return sorted(k for k in servers_raw if k != SERVER_KEY)
            return []
        servers_raw = existing.get("mcpServers")
        if isinstance(servers_raw, dict):
            return sorted(k for k in servers_raw if k != SERVER_KEY)
        return []
    except Exception:
        return []


def setup_mcp_client(
    client: str,
    workspace: Path,
    *,
    profile: str = "core",
    allow_roots: Sequence[Path] | None = None,
    prefer_python_module: bool = False,
    write: bool = False,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """Build (and optionally atomically merge) an MCP server entry for `scidrawing`.

    Client schemas:
    - `codex`: TOML `[mcp_servers.scidrawing]` in `~/.codex/config.toml` (comment-preserving merge;
      fails cleanly with snippet if existing TOML is unsafe or unparseable).
    - `opencode`: OpenCode V2 JSON `mcp.servers.scidrawing` with `type: "local"` and
      `command: [exe, ...args]` in `~/.config/opencode/opencode.json`.
    - `claude-code`, `claude-desktop`, `cursor`, `antigravity`, `generic`:
      standard JSON `mcpServers.scidrawing` with `command` and `args`.

    By default (`write=False`), performs a pure dry-run returning the formatted config snippet and
    resolved target config path without modifying any file on disk. When `write=True`,
    merges cleanly preserving unrelated keys/sections/servers via atomic replacement.
    """
    if client not in SUPPORTED_MCP_CLIENTS:
        raise ValueError(f"Unsupported MCP client {client!r}; choose from {SUPPORTED_MCP_CLIENTS}")
    if profile not in SUPPORTED_MCP_PROFILES:
        raise ValueError(f"Unsupported MCP profile {profile!r}; choose from {SUPPORTED_MCP_PROFILES}")

    ws = Path(workspace).resolve()
    if ws.exists() and not ws.is_dir():
        raise ValueError(f"Workspace path must be a directory, got file: {ws}")

    command, prefix_args = detect_mcp_command(prefer_python_module=prefer_python_module)
    args = [*prefix_args, "--workspace", str(ws)]
    extra_roots: list[str] = []
    for rt in (allow_roots or ()):
        rp = Path(rt).resolve()
        if rp.exists() and not rp.is_dir():
            raise ValueError(f"Allowed root path must be a directory, got file: {rp}")
        args.extend(["--allow-roots", str(rp)])
        extra_roots.append(str(rp))
    args.extend(["--profile", profile])

    if client == "codex":
        config_format = "toml"
        entry: dict[str, Any] = {"command": command, "args": args}
        snippet: dict[str, Any] = {"mcp_servers": {SERVER_KEY: entry}}
        snippet_text = _render_codex_toml_section(command, args)
    elif client == "opencode":
        config_format = "json"
        entry = {"type": "local", "command": [command, *args]}
        snippet = {"mcp": {"servers": {SERVER_KEY: entry}}}
        snippet_text = json.dumps(snippet, indent=2, ensure_ascii=False) + "\n"
    else:
        config_format = "json"
        entry = {"command": command, "args": args}
        snippet = {"mcpServers": {SERVER_KEY: entry}}
        snippet_text = json.dumps(snippet, indent=2, ensure_ascii=False) + "\n"

    target_path = Path(config_path).resolve() if config_path is not None else default_client_config_path(client)
    preserved_servers: list[str] = []

    if write:
        if target_path is None:
            raise ValueError(
                "client='generic' with write=True requires an explicit --config-path destination"
            )
        if client == "codex":
            existing_raw = target_path.read_text(encoding="utf-8-sig") if target_path.exists() else ""
            merged_text, preserved_servers = _merge_codex_toml(
                existing_raw, command, args, path=target_path
            )
            target_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(target_path, merged_text)
        elif client == "opencode":
            existing = _read_existing_json_config(target_path)
            merged, preserved_servers = _merge_opencode_json(
                existing, entry, path=target_path, snippet_text=snippet_text
            )
            target_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(target_path, json.dumps(merged, indent=2, ensure_ascii=False) + "\n")
        else:
            existing = _read_existing_json_config(target_path)
            servers_raw = existing.get("mcpServers")
            if servers_raw is None:
                servers: dict[str, Any] = {}
            elif isinstance(servers_raw, dict):
                servers = dict(servers_raw)
            else:
                raise ValueError(
                    f"Existing MCP config '{target_path}' has non-object 'mcpServers'; refusing to overwrite"
                )
            preserved_servers = sorted(k for k in servers if k != SERVER_KEY)
            servers[SERVER_KEY] = entry
            merged = dict(existing)
            merged["mcpServers"] = servers
            target_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(target_path, json.dumps(merged, indent=2, ensure_ascii=False) + "\n")
    elif target_path is not None and target_path.is_file():
        preserved_servers = _inspect_preserved_servers(client, target_path)

    return {
        "ok": True,
        "client": client,
        "format": config_format,
        "profile": profile,
        "server_name": SERVER_KEY,
        "workspace": str(ws),
        "allow_roots": extra_roots,
        "command": command,
        "args": args,
        "entry": entry,
        "config": snippet,
        "config_text": snippet_text,
        "config_path": str(target_path) if target_path is not None else None,
        "written": bool(write),
        "dry_run": not bool(write),
        "preserved_servers": preserved_servers,
    }
