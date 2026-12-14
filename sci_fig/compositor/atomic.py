"""Project-level atomic multi-file commit with OS-level exclusive lock, rollback, unique temps, and optimistic concurrency."""
from __future__ import annotations

import contextlib
import hashlib
import os
import tempfile
import time
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple


def file_sha256(path: Path) -> Optional[str]:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextlib.contextmanager
def project_exclusive_lock(project_dir: Path, timeout_sec: float = 15.0) -> Iterator[Path]:
    """Cross-process exclusive lock using atomic O_CREAT|O_EXCL lockfile creation.

    Serializes the entire (check expected_ir_sha256 -> stage temps -> replace -> rollback)
    critical section across concurrent processes and threads.
    """
    project_dir.mkdir(parents=True, exist_ok=True)
    lock_path = project_dir / ".sci_fig.commit.lock"
    deadline = time.monotonic() + timeout_sec
    acquired = False
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            try:
                os.write(fd, f"{os.getpid()}\n".encode("ascii"))
            finally:
                os.close(fd)
            acquired = True
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"CONCURRENT_LOCK_TIMEOUT could not acquire exclusive project lock '{lock_path.name}' "
                    f"within {timeout_sec:.1f}s"
                )
            time.sleep(0.015)
    try:
        yield lock_path
    finally:
        if acquired and lock_path.exists():
            try:
                lock_path.unlink()
            except OSError:
                pass


def atomic_commit_files(
    staged_contents: Dict[Path, bytes],
    *,
    expected_ir_sha256: Optional[str] = None,
    ir_path: Optional[Path] = None,
    lock_dir: Optional[Path] = None,
    _already_locked: bool = False,
) -> None:
    """Atomically commit a set of files under an exclusive project lock with verified rollback.

    1. Acquires cross-process exclusive lock (`project_exclusive_lock`) unless caller already holds it.
    2. Verifies optimistic concurrency (`expected_ir_sha256`) INSIDE the exclusive lock before touching disk.
    3. Stages every payload to an exclusively created unique temp file and snapshots existing targets.
    4. Replaces targets in order; on ANY failure, restores every previously replaced target to its exact
       pre-commit bytes (or unlinks newly created targets). If rollback itself fails, raises a loud
       COMMIT_AND_ROLLBACK_FAILED RuntimeError instead of silently ignoring rollback errors.
    """
    if not staged_contents and expected_ir_sha256 is None:
        return

    resolved_lock_dir = lock_dir or (ir_path.parent if ir_path is not None else next(iter(staged_contents)).parent)

    def _run_critical() -> None:
        if expected_ir_sha256 is not None and ir_path is not None:
            current_sha = file_sha256(ir_path)
            if current_sha != expected_ir_sha256:
                raise RuntimeError(
                    f"CONCURRENT_MODIFICATION '{ir_path.name}' changed on disk during operation "
                    f"(expected {expected_ir_sha256[:12]}, found {(current_sha or 'missing')[:12]})"
                )

        if not staged_contents:
            return

        tmp_files: List[Tuple[Path, Path]] = []
        backups: Dict[Path, Optional[bytes]] = {}
        committed: List[Path] = []

        try:
            for dest, data in staged_contents.items():
                dest.parent.mkdir(parents=True, exist_ok=True)
                backups[dest] = dest.read_bytes() if dest.exists() else None
                fd, tmp_name = tempfile.mkstemp(
                    prefix=f".{dest.name}.",
                    suffix=".tmp",
                    dir=str(dest.parent),
                )
                tmp_path = Path(tmp_name)
                try:
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(data)
                except Exception:
                    if tmp_path.exists():
                        tmp_path.unlink()
                    raise
                tmp_files.append((tmp_path, dest))

            for tmp_path, dest in tmp_files:
                os.replace(str(tmp_path), str(dest))
                committed.append(dest)
        except Exception as primary_exc:
            rollback_errors: List[str] = []
            for dest in reversed(committed):
                orig = backups.get(dest)
                try:
                    if orig is None:
                        if dest.exists():
                            dest.unlink()
                    else:
                        fd_rb, rb_name = tempfile.mkstemp(
                            prefix=f".{dest.name}.rb.",
                            suffix=".tmp",
                            dir=str(dest.parent),
                        )
                        rb_path = Path(rb_name)
                        try:
                            with os.fdopen(fd_rb, "wb") as fh:
                                fh.write(orig)
                            os.replace(str(rb_path), str(dest))
                        finally:
                            if rb_path.exists():
                                rb_path.unlink()
                except Exception as rb_exc:
                    rollback_errors.append(f"{dest.name}: {rb_exc!r}")
            if rollback_errors:
                raise RuntimeError(
                    f"COMMIT_AND_ROLLBACK_FAILED primary={primary_exc!r}; rollback_errors={rollback_errors}"
                ) from primary_exc
            raise
        finally:
            for tmp_path, _ in tmp_files:
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass

    if _already_locked:
        _run_critical()
    else:
        with project_exclusive_lock(resolved_lock_dir):
            _run_critical()
