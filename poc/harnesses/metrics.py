"""Process-level benchmark harness: measures wall-clock time and child tree peak RSS on Windows."""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil


def run_measured(
    cmd: List[str],
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    timeout_sec: int = 180,
    stdin_text: Optional[str] = None,
) -> Dict[str, Any]:
    """Run a command and sample process-tree RSS every 15 ms (uses temp files to prevent pipe deadlocks)."""
    run_env = os.environ.copy()
    if env:
        run_env.update(env)

    with tempfile.TemporaryFile(mode="w+b") as f_out, tempfile.TemporaryFile(mode="w+b") as f_err:
        t0 = time.perf_counter()
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=run_env,
            stdin=subprocess.PIPE if stdin_text is not None else None,
            stdout=f_out,
            stderr=f_err,
        )

        if stdin_text is not None and proc.stdin is not None:
            try:
                proc.stdin.write(stdin_text.encode("utf-8"))
                proc.stdin.close()
            except BrokenPipeError:
                pass

        peak_rss_bytes = 0
        ps_proc: Optional[psutil.Process] = None
        try:
            ps_proc = psutil.Process(proc.pid)
        except psutil.Error:
            ps_proc = None

        timed_out = False
        while proc.poll() is None:
            if ps_proc is not None:
                try:
                    total = ps_proc.memory_info().rss
                    for child in ps_proc.children(recursive=True):
                        try:
                            total += child.memory_info().rss
                        except psutil.Error:
                            pass
                    if total > peak_rss_bytes:
                        peak_rss_bytes = total
                except psutil.Error:
                    pass
            if time.perf_counter() - t0 > timeout_sec:
                timed_out = True
                try:
                    if ps_proc is not None:
                        for child in ps_proc.children(recursive=True):
                            child.kill()
                    proc.kill()
                except Exception:
                    pass
                break
            time.sleep(0.015)

        proc.wait(timeout=10)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        f_out.seek(0)
        f_err.seek(0)
        stdout = f_out.read().decode("utf-8", errors="replace")
        stderr = f_err.read().decode("utf-8", errors="replace")
        return {
            "exit_code": -1 if timed_out else proc.returncode,
            "timed_out": timed_out,
            "elapsed_ms": round(elapsed_ms, 2),
            "peak_rss_mb": round(peak_rss_bytes / (1024 * 1024), 2),
            "stdout_tail": stdout[-800:] if stdout else "",
            "stderr_tail": stderr[-800:] if stderr else "",
        }


def dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    if path.is_file():
        return round(path.stat().st_size / (1024 * 1024), 3)
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return round(total / (1024 * 1024), 3)
