"""Lightweight optional-dependency discovery and actionable lazy import helpers."""
from __future__ import annotations

import importlib
import importlib.util
import sys
from typing import Any, Optional, Type


class MissingOptionalDependencyError(RuntimeError):
    """Raised when an optional extra package is required for a requested feature."""

    code: str = "MISSING_OPTIONAL_DEPENDENCY"

    def __init__(self, *, module_name: str, extra: str, feature: str) -> None:
        self.module_name = module_name
        self.extra = extra
        self.feature = feature
        self.install_hint = f'pip install "sci-drawing-workflow[{extra}]"'
        root = module_name.split(".", 1)[0]
        message = (
            f"{self.code}: {feature} requires optional package '{root}'. "
            f"Install with: {self.install_hint}"
        )
        super().__init__(message)


def has_optional(module_name: str) -> bool:
    """Return True if ``module_name`` can be resolved without importing heavy packages."""
    root = module_name.split(".", 1)[0]
    if root in sys.modules:
        if sys.modules[root] is None:
            return False
        if module_name == root:
            return True
    try:
        if importlib.util.find_spec(root) is None:
            return False
        if module_name == root:
            return True
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def require_optional(
    module_name: str,
    *,
    extra: str,
    feature: str,
    exc_type: Optional[Type[Exception]] = None,
) -> Any:
    """Import ``module_name`` or raise an actionable ``MISSING_OPTIONAL_DEPENDENCY`` error."""
    try:
        return importlib.import_module(module_name)
    except ImportError as exc:
        err = MissingOptionalDependencyError(
            module_name=module_name,
            extra=extra,
            feature=feature,
        )
        if exc_type is None or issubclass(exc_type, MissingOptionalDependencyError):
            raise err from exc
        raise exc_type(str(err)) from exc
