"""One-command MCP client configuration generator and safe atomic JSON merger."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Sequence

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
    """Return the conventional user config JSON path for a supported MCP client."""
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
        return home / ".codex" / "mcp.json"
    if client == "opencode":
        return home / ".config" / "opencode" / "opencode.json"
    if client == "generic":
        return None
    raise ValueError(f"Unsupported MCP client {client!r}; choose from {SUPPORTED_MCP_CLIENTS}")


def _read_existing_config(path: Path) -> dict[str, Any]:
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

    By default (`write=False`), performs a pure dry-run returning the JSON snippet and
    resolved target config path without modifying any file on disk. When `write=True`,
    merges cleanly into existing JSON preserving all other top-level keys and unrelated
    `mcpServers` entries via atomic replacement.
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
    entry: dict[str, Any] = {"command": command, "args": args}
    snippet: dict[str, Any] = {"mcpServers": {SERVER_KEY: entry}}

    target_path = Path(config_path).resolve() if config_path is not None else default_client_config_path(client)
    preserved_servers: list[str] = []

    if write:
        if target_path is None:
            raise ValueError(
                "client='generic' with write=True requires an explicit --config-path destination"
            )
        existing = _read_existing_config(target_path)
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
        try:
            existing = _read_existing_config(target_path)
            servers_raw = existing.get("mcpServers")
            if isinstance(servers_raw, dict):
                preserved_servers = sorted(k for k in servers_raw if k != SERVER_KEY)
        except (OSError, ValueError):
            preserved_servers = []

    return {
        "ok": True,
        "client": client,
        "profile": profile,
        "server_name": SERVER_KEY,
        "workspace": str(ws),
        "allow_roots": extra_roots,
        "command": command,
        "args": args,
        "entry": entry,
        "config": snippet,
        "config_path": str(target_path) if target_path is not None else None,
        "written": bool(write),
        "dry_run": not bool(write),
        "preserved_servers": preserved_servers,
    }
