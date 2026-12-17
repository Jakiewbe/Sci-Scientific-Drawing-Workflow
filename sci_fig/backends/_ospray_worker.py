"""Isolated Intel OSPRay 3.2 CPU subprocess worker (one-shot or `--serve` persistent loop).

Mirrors `_blender_worker.py` so OSPRay `ctypes` / OIDN native C/C++ execution stays strictly
isolated from the main `sci-fig` CLI / MCP server process (timeout-killable & crash-safe).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from sci_fig.backends.render_ospray import (
    _shutdown_local_ospray_runtimes,
    render_scene_ir_with_ospray,
)
from sci_fig.backends.render_scene_ir import load_render_scene_ir_bundle

READY_SENTINEL = "__SCIFIG_READY__"
REPLY_SENTINEL = "__SCIFIG_REPLY__"


def _run_one_job(job: Dict[str, Any]) -> Dict[str, Any]:
    manifest_json = Path(job["manifest_json"])
    out_png = Path(job["out_png"])
    lib_path = Path(job["lib_path"]) if job.get("lib_path") else None
    scene_ir = load_render_scene_ir_bundle(manifest_json)
    return render_scene_ir_with_ospray(
        scene_ir,
        out_png,
        lib_path=lib_path,
        in_process=True,
    )


def _serve_loop() -> int:
    print(READY_SENTINEL, flush=True)
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except Exception as exc:
                print(f"{REPLY_SENTINEL} unknown error {exc}", flush=True)
                continue
            cmd = req.get("cmd")
            req_id = str(req.get("id", "0"))
            if cmd == "shutdown":
                print(f"{REPLY_SENTINEL} {req_id} ok", flush=True)
                return 0
            if cmd != "render":
                print(f"{REPLY_SENTINEL} {req_id} error unknown_cmd", flush=True)
                continue
            reply_raw = req.get("reply_json")
            job = req.get("job")
            if not reply_raw or not isinstance(job, dict):
                print(f"{REPLY_SENTINEL} {req_id} error missing_reply_json_or_job", flush=True)
                continue
            reply_path = Path(reply_raw)
            try:
                meta = _run_one_job(job)
                reply_path.write_text(
                    json.dumps({"ok": True, "meta": meta}, ensure_ascii=False, default=float),
                    encoding="utf-8",
                )
                print(f"{REPLY_SENTINEL} {req_id} ok", flush=True)
            except Exception as exc:
                try:
                    reply_path.write_text(
                        json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False),
                        encoding="utf-8",
                    )
                except Exception:
                    pass
                print(f"{REPLY_SENTINEL} {req_id} error", flush=True)
        return 0
    finally:
        _shutdown_local_ospray_runtimes()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--serve" in args:
        return _serve_loop()
    if len(args) != 1:
        print("Usage: _ospray_worker.py [--serve | <job.json>]", file=sys.stderr)
        return 2
    job_path = Path(args[0])
    req = json.loads(job_path.read_text(encoding="utf-8"))
    reply_path = Path(req["reply_json"])
    try:
        meta = _run_one_job(req["job"])
        reply_path.write_text(json.dumps({"ok": True, "meta": meta}, ensure_ascii=False), encoding="utf-8")
        return 0
    except Exception as exc:
        reply_path.write_text(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), encoding="utf-8")
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        _shutdown_local_ospray_runtimes()


if __name__ == "__main__":
    raise SystemExit(main())
