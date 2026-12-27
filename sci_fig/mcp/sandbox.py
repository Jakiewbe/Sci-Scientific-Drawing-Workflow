"""Strict workspace path sandboxing and zero-host-path-leakage sanitization for sci-fig MCP."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, List, Optional, Sequence, Tuple

_WIN_DRIVE_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:(?:\\|/(?!\s))[^\s\"'<>|,;)\]}]*")
_UNC_PATH_RE = re.compile(r"\\\\[A-Za-z0-9_.-]+\\[^\s\"'<>|,;)\]}]*")
_UNIX_ROOT_RE = re.compile(
    r"(?<![A-Za-z0-9_.:/-])/(?:Users|home|root|tmp|var|etc|opt|usr|private|mnt|Volumes|Library|System|Applications)/[^\s\"'<>|,;)\]}]+"
)


class SandboxError(ValueError):
    """Structured workspace sandbox violation."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _is_windows_drive_relative(raw: str) -> bool:
    return len(raw) >= 2 and raw[1] == ":" and raw[0].isalpha() and (len(raw) == 2 or raw[2] not in ("\\", "/"))


def _has_unc_prefix(raw: str) -> bool:
    return raw.startswith("\\\\") or raw.startswith("//")


def _replace_literal_variants(text: str, root: Path, token: str) -> str:
    if not text:
        return text
    variants: List[str] = []
    for cand in {str(root), root.as_posix()}:
        if cand:
            variants.append(cand)
            variants.append(cand.rstrip("\\/"))
    # Deduplicate and replace longest first so prefixes match cleanly
    seen = set()
    ordered = []
    for v in sorted(variants, key=len, reverse=True):
        key = v.lower() if os.name == "nt" else v
        if v and key not in seen:
            seen.add(key)
            ordered.append(v)
    out = text
    flags = re.IGNORECASE if os.name == "nt" else 0
    for v in ordered:
        out = re.sub(re.escape(v), token, out, flags=flags)
    return out


class WorkspaceSandbox:
    """Confines all MCP filesystem reads/writes strictly within `workspace_root` (and optional `allowed_roots`)."""

    def __init__(self, workspace_root: Path, allowed_roots: Sequence[Path] = ()) -> None:
        resolved = workspace_root.resolve()
        if not resolved.exists() or not resolved.is_dir():
            raise SandboxError(
                "INVALID_WORKSPACE",
                f"Workspace root does not exist or is not a directory: {workspace_root.name or '.'}",
            )
        self.root: Path = resolved
        roots: List[Path] = [resolved]
        seen = {str(resolved).lower() if os.name == "nt" else str(resolved)}
        for extra in allowed_roots:
            er = Path(extra).resolve()
            if not er.exists() or not er.is_dir():
                raise SandboxError(
                    "INVALID_WORKSPACE",
                    f"Allowed root does not exist or is not a directory: {Path(extra).name or '.'}",
                )
            key = str(er).lower() if os.name == "nt" else str(er)
            if key not in seen:
                seen.add(key)
                roots.append(er)
        self.roots: Tuple[Path, ...] = tuple(roots)
        from sci_fig.ir.validator import REPO_ROOT

        self._host_roots: Tuple[Path, ...] = tuple(
            r.resolve()
            for r in (REPO_ROOT, Path.home(), Path(tempfile.gettempdir()))
            if r.resolve() not in self.roots
        )

    def _find_owner_root(self, resolved_path: Path) -> Optional[Path]:
        for rt in self.roots:
            if resolved_path == rt or resolved_path.is_relative_to(rt):
                return rt
        return None

    def owner_root(self, path: Path) -> Path:
        found = self._find_owner_root(path.resolve(strict=False))
        return found if found is not None else self.root

    def _walk_symlinks_under_root(
        self, rel_parts: Tuple[str, ...], *, allow_write: bool, base_root: Optional[Path] = None
    ) -> None:
        anchor = base_root if base_root is not None else self.root
        cur = anchor
        for part in rel_parts:
            cur = cur / part
            if cur.is_symlink():
                target = cur.resolve(strict=False)
                if not (target == anchor or target.is_relative_to(anchor)):
                    raise SandboxError(
                        "SYMLINK_ESCAPE",
                        f"Symlink component '{part}' escapes workspace boundary",
                    )
                if allow_write:
                    raise SandboxError(
                        "SYMLINK_WRITE_FORBIDDEN",
                        f"Refusing write through symlink component '{part}' inside workspace",
                    )

    def resolve_path(
        self,
        raw: str,
        *,
        must_exist: bool = False,
        expect_dir: Optional[bool] = None,
        allow_write: bool = False,
        forbid_root: bool = False,
    ) -> Path:
        if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
            raise SandboxError("INVALID_PATH", "Path must be a non-empty string without NUL bytes")
        if _has_unc_prefix(raw):
            raise SandboxError("PATH_OUTSIDE_WORKSPACE", "UNC or network paths are forbidden")
        if _is_windows_drive_relative(raw):
            raise SandboxError("PATH_OUTSIDE_WORKSPACE", "Drive-relative paths are forbidden")

        p = Path(raw)
        if ".." in p.parts:
            raise SandboxError("PATH_TRAVERSAL", "Parent directory traversal ('..') is forbidden")

        candidate = p if p.is_absolute() else (self.root / p)

        # Check symlinks along relative components when lexically anchored inside an allowed root
        if not p.is_absolute():
            rel_parts = tuple(part for part in p.parts if part not in ("", "."))
            self._walk_symlinks_under_root(rel_parts, allow_write=allow_write, base_root=self.root)
        else:
            for rt in self.roots:
                try:
                    rel_lex = candidate.relative_to(rt)
                    self._walk_symlinks_under_root(rel_lex.parts, allow_write=allow_write, base_root=rt)
                    break
                except ValueError:
                    if os.name == "nt":
                        root_s = str(rt).rstrip("\\") + "\\"
                        cand_s = str(candidate)
                        if cand_s.lower().startswith(root_s.lower()):
                            tail = cand_s[len(root_s) :]
                            rel_parts = tuple(part for part in Path(tail).parts if part not in ("", "."))
                            self._walk_symlinks_under_root(rel_parts, allow_write=allow_write, base_root=rt)
                            break

        cand_resolved = candidate.resolve(strict=False)
        owner = self._find_owner_root(cand_resolved)
        if owner is None:
            raise SandboxError(
                "PATH_OUTSIDE_WORKSPACE",
                f"Path '{self.sanitize_text(raw)}' resolves outside workspace boundary",
            )

        if forbid_root and cand_resolved in self.roots:
            raise SandboxError(
                "WORKSPACE_ROOT_FORBIDDEN",
                "Target path cannot be the workspace root directory itself",
            )

        rel_resolved = cand_resolved.relative_to(owner)
        if allow_write and ".git" in rel_resolved.parts:
            raise SandboxError("PROTECTED_PATH", "Writing inside '.git' is forbidden")

        if must_exist and not cand_resolved.exists():
            raise SandboxError("FILE_NOT_FOUND", f"Path not found in workspace: {self.to_rel_posix(cand_resolved)}")

        if expect_dir is True and cand_resolved.exists() and not cand_resolved.is_dir():
            raise SandboxError(
                "INVALID_PATH_TYPE",
                f"Expected directory, got file: {self.to_rel_posix(cand_resolved)}",
            )
        if expect_dir is False and cand_resolved.exists() and not cand_resolved.is_file():
            raise SandboxError(
                "INVALID_PATH_TYPE",
                f"Expected file, got directory: {self.to_rel_posix(cand_resolved)}",
            )

        return cand_resolved

    def check_audit_out_not_protected(self, out_path: Path, project_dir: Path) -> None:
        out_res = out_path.resolve(strict=False)
        proj_res = project_dir.resolve(strict=False)
        protected = {
            (proj_res / "figure_ir.json").resolve(strict=False),
            (proj_res / "figure_editable.svg").resolve(strict=False),
            (proj_res / "figure_editable.pptx").resolve(strict=False),
            (proj_res / ".locks.json").resolve(strict=False),
            (proj_res / ".sci_fig.commit.lock").resolve(strict=False),
        }
        assets_res = (proj_res / "assets").resolve(strict=False)
        if out_res in protected or out_res == assets_res or out_res.is_relative_to(assets_res):
            raise SandboxError(
                "PROTECTED_OUTPUT_PATH",
                f"Output path '{self.to_rel_posix(out_res)}' cannot overwrite protected project deliverables or assets/",
            )

    def to_rel_posix(self, path: Path) -> str:
        res = path.resolve(strict=False)
        if res == self.root:
            return "."
        try:
            rel = res.relative_to(self.root)
            return PurePosixPath(rel.as_posix()).as_posix()
        except ValueError:
            for idx, rt in enumerate(self.roots[1:], start=1):
                if res == rt:
                    return f"<root{idx}>"
                if res.is_relative_to(rt):
                    rel = res.relative_to(rt)
                    return f"<root{idx}>/" + PurePosixPath(rel.as_posix()).as_posix()
            return "<redacted-path>"

    def sanitize_text(self, text: str) -> str:
        if not isinstance(text, str) or not text:
            return text
        # Replace workspace_root and extra allowed roots first so host prefixes do not mask them
        out = _replace_literal_variants(text, self.root, "<workspace>")
        for idx, rt in enumerate(self.roots[1:], start=1):
            out = _replace_literal_variants(out, rt, f"<root{idx}>")
        for hr in sorted(self._host_roots, key=lambda p: len(str(p)), reverse=True):
            out = _replace_literal_variants(out, hr, "<host>")
        out = _UNC_PATH_RE.sub("<redacted-path>", out)
        out = _WIN_DRIVE_RE.sub("<redacted-path>", out)
        out = _UNIX_ROOT_RE.sub("<redacted-path>", out)
        out = re.sub(
            r"(<(?:workspace|host|root\d+)>)([^\s\"'<>|,;)\]}]*)",
            lambda m: m.group(1) + m.group(2).replace("\\", "/"),
            out,
        )
        return out

    def sanitize_value(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.sanitize_text(obj)
        if isinstance(obj, Path):
            return self.to_rel_posix(obj)
        if isinstance(obj, list):
            return [self.sanitize_value(item) for item in obj]
        if isinstance(obj, tuple):
            return [self.sanitize_value(item) for item in obj]
        if isinstance(obj, dict):
            return {self.sanitize_text(str(k)): self.sanitize_value(v) for k, v in obj.items()}
        return obj
