"""Comment-preserving YAML round-trip utilities for SciDrawing flow specifications.

Uses ``ruamel.yaml`` (round-trip mode) when available so user comments, key order,
and quoting survive programmatic coordinate/text updates, with a safe fallback to
PyYAML if ``ruamel.yaml`` is not installed.
"""
from __future__ import annotations

from collections.abc import Mapping
import io
import math
import os
from pathlib import Path
import tempfile
from typing import Any

try:
    from ruamel.yaml import YAML as _RuamelYAML
    from ruamel.yaml.comments import CommentedMap as _CommentedMap
    from ruamel.yaml.comments import CommentedSeq as _CommentedSeq

    HAS_RUAMEL = True
except ImportError:  # pragma: no cover - fallback when ruamel.yaml is absent
    _RuamelYAML = None
    _CommentedMap = None
    _CommentedSeq = None
    HAS_RUAMEL = False

import yaml as _pyyaml


def _make_ruamel() -> Any:
    yml = _RuamelYAML(typ="rt")
    yml.preserve_quotes = True
    yml.allow_unicode = True
    yml.width = 4096
    return yml


def _backup_path_for(path: Path) -> Path:
    return path.with_name(f"{path.stem}.yaml.bak")


def _atomic_write_bytes(dest: Path, payload: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
        os.replace(str(tmp_path), str(dest))
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _normalize_scalar(value: Any) -> Any:
    """Convert numpy/custom numeric scalars into clean Python primitives."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"Non-finite float is not allowed in YAML: {value!r}")
        return 0.0 if value == 0.0 else float(value)
    if isinstance(value, (list, tuple)):
        return [_normalize_scalar(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): _normalize_scalar(v) for k, v in value.items()}
    return value


def _to_rt_value(value: Any, existing: Any = None) -> Any:
    """Wrap Python values into ruamel.yaml round-trip nodes preserving compact flow style."""
    clean = _normalize_scalar(value)
    if not HAS_RUAMEL:
        return clean
    if isinstance(clean, list):
        seq = _CommentedSeq([_to_rt_value(v) for v in clean])
        # Keep coordinate pairs and short primitive vectors compact inline ([x, y]).
        existing_is_block = (
            isinstance(existing, _CommentedSeq)
            and hasattr(existing, "fa")
            and existing.fa.flow_style() is False
        )
        all_primitive = all(not isinstance(v, (dict, list)) for v in clean)
        if all_primitive and len(clean) <= 6 and not existing_is_block:
            seq.fa.set_flow_style()
        return seq
    if isinstance(clean, dict):
        cmap = _CommentedMap()
        for k, v in clean.items():
            cmap[k] = _to_rt_value(v)
        existing_is_flow = (
            isinstance(existing, _CommentedMap)
            and hasattr(existing, "fa")
            and existing.fa.flow_style() is True
        )
        if existing_is_flow or (len(clean) <= 3 and all(not isinstance(v, dict) for v in clean.values())):
            cmap.fa.set_flow_style()
        return cmap
    return clean


def _values_equal(left: Any, right: Any) -> bool:
    """Strict structural equality distinguishing bool from int/float."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return math.isclose(float(left), float(right), rel_tol=0.0, abs_tol=1e-9)
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return len(left) == len(right) and all(_values_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        if set(left.keys()) != set(right.keys()):
            return False
        return all(_values_equal(left[k], right[k]) for k in left.keys())
    return left == right


def load_yaml_rt(path: Path) -> Any:
    """Load a YAML document preserving comments and formatting when ruamel.yaml is available."""
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    if HAS_RUAMEL:
        yml = _make_ruamel()
        return yml.load(text)
    return _pyyaml.safe_load(text)


def dump_yaml_rt(data: Any, path: Path, *, backup: bool = False) -> Path:
    """Atomically write a YAML document, optionally backing up the previous file to ``<stem>.yaml.bak``."""
    p = Path(path)
    if backup and p.is_file():
        _atomic_write_bytes(_backup_path_for(p), p.read_bytes())

    if HAS_RUAMEL:
        yml = _make_ruamel()
        buf = io.StringIO()
        yml.dump(data, buf)
        text = buf.getvalue()
    else:  # pragma: no cover - fallback when ruamel.yaml is absent
        text = _pyyaml.safe_dump(data, allow_unicode=True, sort_keys=False)

    _atomic_write_bytes(p, text.encode("utf-8"))
    return p


def _r2(val: float) -> float:
    v = round(float(val), 2)
    return 0.0 if v == 0.0 else v


def _has_relative_number(val: Any) -> bool:
    if isinstance(val, bool):
        return False
    if isinstance(val, (int, float)):
        return float(val) <= 1.0
    if isinstance(val, (list, tuple)):
        return any(isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) <= 1.0 for v in val)
    return False


def complete_overlay_mm_patch(
    raw_ov: Mapping[str, Any] | None,
    ir_ov: Mapping[str, Any] | None,
    patch: dict[str, Any],
) -> dict[str, Any]:
    """Populate non-binding sibling geometry keys in mm when switching an overlay to ``unit: "mm"``.

    Prevents sibling fields on ``unit: relative`` overlays (or ``unit: auto`` overlays whose
    sibling coordinates are ``<= 1``) from teleporting or shrinking when ``unit: "mm"`` is written.
    """
    if not isinstance(raw_ov, Mapping) or not isinstance(ir_ov, Mapping):
        return patch
    if patch.get("unit") != "mm":
        return patch

    kind = str(raw_ov.get("type", raw_ov.get("kind", ir_ov.get("type", ""))))
    raw_unit = raw_ov.get("unit", raw_ov.get("units", "auto"))
    if kind == "colorbar" and raw_unit not in ("auto", "relative", "mm"):
        raw_unit = raw_ov.get("units", "mm")
    if raw_unit == "mm":
        return patch
    is_rel = raw_unit == "relative"

    def _need_pair(keys: tuple[str, ...]) -> bool:
        if any(k in patch for k in keys):
            return False
        if any(isinstance(raw_ov.get(k), Mapping) for k in keys):
            return False
        if is_rel:
            return True
        return any(_has_relative_number(raw_ov.get(k)) for k in keys if k in raw_ov)

    def _need_scalar(key: str) -> bool:
        if key in patch or key not in raw_ov:
            return False
        return is_rel or _has_relative_number(raw_ov.get(key))

    if kind == "elbow_callout":
        if _need_pair(("target",)) and "x_mm" in ir_ov and "y_mm" in ir_ov:
            patch["target"] = [_r2(ir_ov["x_mm"]), _r2(ir_ov["y_mm"])]
        if _need_pair(("end",)) and "x2_mm" in ir_ov and "y2_mm" in ir_ov:
            patch["end"] = [_r2(ir_ov["x2_mm"]), _r2(ir_ov["y2_mm"])]
        if (
            "elbow" in raw_ov
            and _need_pair(("elbow",))
            and isinstance(ir_ov.get("elbow_mm"), (list, tuple))
            and len(ir_ov["elbow_mm"]) == 2
        ):
            patch["elbow"] = [_r2(ir_ov["elbow_mm"][0]), _r2(ir_ov["elbow_mm"][1])]
    elif kind in ("arrow", "divider"):
        if _need_pair(("from", "x1", "y1")) and "x_mm" in ir_ov and "y_mm" in ir_ov:
            patch["from"] = [_r2(ir_ov["x_mm"]), _r2(ir_ov["y_mm"])]
        if _need_pair(("to", "x2", "y2")) and "x2_mm" in ir_ov and "y2_mm" in ir_ov:
            patch["to"] = [_r2(ir_ov["x2_mm"]), _r2(ir_ov["y2_mm"])]
    elif kind == "box":
        if _need_pair(("pos", "x", "y")) and "x_mm" in ir_ov and "y_mm" in ir_ov:
            patch["pos"] = [_r2(ir_ov["x_mm"]), _r2(ir_ov["y_mm"])]
        if _need_scalar("w") and "w_mm" in ir_ov:
            patch["w"] = _r2(ir_ov["w_mm"])
        if _need_scalar("h") and "h_mm" in ir_ov:
            patch["h"] = _r2(ir_ov["h_mm"])
    elif kind == "ring":
        if _need_pair(("pos", "x", "y")) and "x_mm" in ir_ov and "y_mm" in ir_ov:
            patch["pos"] = [_r2(ir_ov["x_mm"]), _r2(ir_ov["y_mm"])]
        if "r" not in patch and "rx_mm" in ir_ov and "ry_mm" in ir_ov:
            raw_r = raw_ov.get("r")
            r_is_rel_list = isinstance(raw_r, (list, tuple)) and (is_rel or _has_relative_number(raw_r))
            r_is_rel_scalar = isinstance(raw_r, (int, float)) and not isinstance(raw_r, bool) and is_rel
            rx_needs = "rx" not in patch and (r_is_rel_list or r_is_rel_scalar or _need_scalar("rx"))
            ry_needs = "ry" not in patch and (r_is_rel_list or r_is_rel_scalar or _need_scalar("ry"))
            if rx_needs or ry_needs:
                if "rx" not in patch:
                    patch["rx"] = _r2(ir_ov["rx_mm"])
                if "ry" not in patch:
                    patch["ry"] = _r2(ir_ov["ry_mm"])
    elif kind in ("text", "legend", "colorbar", "scale_bar"):
        if _need_pair(("pos", "x", "y")) and "x_mm" in ir_ov and "y_mm" in ir_ov:
            patch["pos"] = [_r2(ir_ov["x_mm"]), _r2(ir_ov["y_mm"])]
    return patch


def _apply_mapping_updates(target: Any, updates: Mapping[str, Any], *, is_overlay: bool) -> bool:
    """Apply only provided keys onto ``target``, preserving existing YAML comments."""
    changed = False
    for raw_key, raw_val in updates.items():
        key = str(raw_key)
        norm_val = _normalize_scalar(raw_val)
        has_key = key in target
        old_val = target[key] if has_key else None
        if not has_key or not _values_equal(old_val, norm_val):
            target[key] = _to_rt_value(norm_val, existing=old_val)
            changed = True
        if is_overlay:
            # Remove superseded legacy alias keys only when the canonical pair is written.
            if key == "pos":
                for alias in ("x", "y"):
                    if alias in target:
                        del target[alias]
                        changed = True
            elif key == "from":
                for alias in ("x1", "y1"):
                    if alias in target:
                        del target[alias]
                        changed = True
            elif key == "to":
                for alias in ("x2", "y2"):
                    if alias in target:
                        del target[alias]
                        changed = True
            elif key in ("rx", "ry"):
                if "r" in target:
                    other = "ry" if key == "rx" else "rx"
                    if other not in target and other not in updates:
                        old_r = target["r"]
                        if isinstance(old_r, (list, tuple)) and len(old_r) == 2:
                            target[other] = _to_rt_value(old_r[1 if other == "ry" else 0])
                        elif isinstance(old_r, (int, float)) and not isinstance(old_r, bool):
                            target[other] = _to_rt_value(old_r)
                    del target["r"]
                    changed = True
            elif key == "r":
                for alias in ("rx", "ry"):
                    if alias in target:
                        del target[alias]
                        changed = True
            elif key == "unit" and target.get("type", target.get("kind")) != "colorbar":
                if "units" in target:
                    del target["units"]
                    changed = True
    return changed


def patch_flow_yaml(
    yaml_path: Path,
    step_updates: dict[str, dict] | None = None,
    overlay_updates: dict[str, dict] | None = None,
    *,
    backup: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Patch selected step and overlay keys in a ``flow.yaml`` while preserving comments.

    Steps are matched by ``step["id"]`` (or 1-based string index ``"1"``, ``"2"`` when ``id`` is
    omitted; 1-based index strings also act as a non-colliding fallback). Overlays are matched by
    ``overlay["id"]`` (or ``"canvas_<index>"`` if omitted).
    """
    p = Path(yaml_path)
    data = load_yaml_rt(p)
    if not isinstance(data, Mapping):
        raise ValueError(f"Expected a YAML mapping in {p}")

    step_req = {str(k): dict(v) for k, v in (step_updates or {}).items()}
    overlay_req = {str(k): dict(v) for k, v in (overlay_updates or {}).items()}

    updated_steps: list[str] = []
    updated_overlays: list[str] = []
    unchanged: list[str] = []
    skipped: list[str] = []

    steps = data.get("steps") or []
    step_canonical_keys: list[str] = []
    step_by_canonical: dict[str, Any] = {}
    step_by_index_fallback: dict[str, tuple[str, Any]] = {}
    for idx, step in enumerate(steps):
        if not isinstance(step, Mapping):
            continue
        raw_id = step.get("id")
        canon = str(raw_id) if raw_id is not None else str(idx + 1)
        step_canonical_keys.append(canon)
        step_by_canonical[canon] = step
        step_by_index_fallback[str(idx + 1)] = (canon, step)

    matched_step_canons: dict[str, dict[str, Any]] = {}
    for req_key, fields in step_req.items():
        if req_key in step_by_canonical:
            matched_step_canons[req_key] = fields
        elif req_key in step_by_index_fallback and step_by_index_fallback[req_key][0] not in matched_step_canons:
            canon, _ = step_by_index_fallback[req_key]
            matched_step_canons[canon] = fields
        else:
            skipped.append(req_key)

    for canon in step_canonical_keys:
        if canon in matched_step_canons:
            changed = _apply_mapping_updates(step_by_canonical[canon], matched_step_canons[canon], is_overlay=False)
            if changed:
                updated_steps.append(canon)
            else:
                unchanged.append(canon)
        else:
            unchanged.append(canon)

    overlays = data.get("overlays") or []
    overlay_canonical_keys: list[str] = []
    overlay_by_canonical: dict[str, Any] = {}
    for idx, ov in enumerate(overlays):
        if not isinstance(ov, Mapping):
            continue
        raw_id = ov.get("id")
        canon = str(raw_id) if raw_id is not None else f"canvas_{idx}"
        overlay_canonical_keys.append(canon)
        overlay_by_canonical[canon] = ov

    for req_key in overlay_req:
        if req_key not in overlay_by_canonical:
            skipped.append(req_key)

    for canon in overlay_canonical_keys:
        if canon in overlay_req:
            changed = _apply_mapping_updates(overlay_by_canonical[canon], overlay_req[canon], is_overlay=True)
            if changed:
                updated_overlays.append(canon)
            elif canon not in unchanged:
                unchanged.append(canon)
        elif canon not in unchanged:
            unchanged.append(canon)

    backup_path: str | None = None
    if (updated_steps or updated_overlays) and not dry_run:
        had_file = p.is_file()
        dump_yaml_rt(data, p, backup=backup)
        if backup and had_file:
            bak = _backup_path_for(p)
            if bak.is_file():
                backup_path = str(bak)

    return {
        "updated_steps": updated_steps,
        "updated_overlays": updated_overlays,
        "unchanged": unchanged,
        "skipped": skipped,
        "backup_path": backup_path,
    }
