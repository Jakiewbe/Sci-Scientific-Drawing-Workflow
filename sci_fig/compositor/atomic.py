"""Project-level atomic multi-file commit with rollback, unique temp files, and optimistic concurrency guard."""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def file_sha256(path: Path) -> Optional[str]:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_commit_files(
    staged_contents: Dict[Path, bytes],
    *,
    expected_ir_sha256: Optional[str] = None,
    ir_path: Optional[Path] = None,
) -> None:
    """Atomically commit a set of files with best-effort full rollback if any replace fails.

    1. Verifies optimistic concurrency (`expected_ir_sha256`) before touching disk.
    2. Writes every payload to an exclusively created unique temp file in its target directory.
    3. Snapshots existing target files in memory so any mid-commit failure (e.g., PPTX locked by Office)
       restores every previously replaced file and unlinks newly created targets before re-raising.
    """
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
        # Phase A: stage every file into an exclusive unique temp file first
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

        # Phase B: swap staged temp files into place
        for tmp_path, dest in tmp_files:
            os.replace(str(tmp_path), str(dest))
            committed.append(dest)
    except Exception:
        # Roll back every already-committed target back to its exact pre-commit bytes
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
            except Exception:
                # Best-effort rollback must not mask original exception
                pass
        raise
    finally:
        # Clean up any un-replaced temp files
        for tmp_path, _ in tmp_files:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
