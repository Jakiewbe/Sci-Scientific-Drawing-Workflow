"""Lightweight optional-dependency discovery and actionable lazy import helpers."""
from __future__ import annotations

import importlib
import importlib.util
import sys
from typing import Any, Type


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
    exc_type: Type[Exception] = RuntimeError,
) -> Any:
    """Import ``module_name`` or raise an actionable ``MISSING_OPTIONAL_DEPENDENCY`` error."""
    try:
        return importlib.import_module(module_name)
    except ImportError as exc:
        root = module_name.split(".", 1)[0]
        raise exc_type(
            f"MISSING_OPTIONAL_DEPENDENCY: {feature} requires optional package '{root}'. "
            f'Install with: pip install "sci-fig[{extra}]"'
        ) from exc
