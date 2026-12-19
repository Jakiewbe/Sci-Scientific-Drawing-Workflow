"""Declarative whole-paper builds with one shared render/cache session."""
from __future__ import annotations

import copy
import io
import json
import os
import re
import time
from pathlib import Path

from PIL import Image, ImageDraw

from sci_fig.asset_specs import load_asset_spec, load_spec_document, resolve_spec_path
from sci_fig.backends.render_engines import shutdown_persistent_workers
from sci_fig.compositor.atomic import atomic_commit_files, project_exclusive_lock
from sci_fig.flow_specs import build_flow, load_flow_spec
from sci_fig.history import label_font, white_preview
from sci_fig.modeling import build_asset, set_fields
from sci_fig.paper_style import BUILTIN_PAPER_STYLES, load_paper_style

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_RESERVED_IDS = {".", "..", "con", "prn", "aux", "nul",
                 *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_FLOW_TOP_KEYS = frozenset(("finish", "lighting", "journal_style", "style", "layout", "card_bg", "card_border", "title"))
_KNOWN_OUTPUT_SUBDIRS = ("data", "assets", "assets_standalone", ".history")


def _validate_id(value: object) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value) or value.casefold() in _RESERVED_IDS:
        raise ValueError(f"Invalid figure id: {value!r}")
    return value


def _split_set(value: object) -> tuple[list[str], dict]:
    if value is None:
        return [], {}
    if isinstance(value, dict):
        if not all(isinstance(key, str) and key.strip() for key in value):
            raise ValueError("figure set mapping keys must be non-empty strings")
        return [], copy.deepcopy(value)
    if not isinstance(value, list) or not all(isinstance(item, str) and "=" in item for item in value):
        raise ValueError("figure set must be a list of field=value strings or a mapping")
    return list(value), {}


def _assert_output_tree_contained(target: Path, out: Path) -> None:
    """Reject symlinks/junctions inside an existing figure output dir before writing."""
    expected_root = out / target.name
    if target.resolve() != expected_root:
        raise ValueError(f"Redirected figure output path: {target}")
    if not target.exists():
        return
    if not target.is_dir():
        raise ValueError(f"Figure output path is not a directory: {target}")
    for sub in _KNOWN_OUTPUT_SUBDIRS:
        sub_path = target / sub
        if sub_path.exists() or sub_path.is_symlink():
            if sub_path.resolve() != expected_root / sub:
                raise ValueError(f"Redirected figure output subdirectory: {sub_path}")
    stack = [target]
    while stack:
        current = stack.pop()
        with os.scandir(current) as entries:
            for entry in entries:
                entry_path = Path(entry.path)
                rel = entry_path.relative_to(target)
                if entry_path.resolve() != expected_root / rel:
                    raise ValueError(f"Redirected figure output entry: {entry_path}")
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry_path)


def _validate_asset_refs(spec: dict, spec_path: Path, *, check_style: bool = True) -> None:
    for key, suffixes in (("cif", (".cif",)), ("svg_file", (".svg",))):
        if key in spec and isinstance(spec[key], str):
            resolve_spec_path(spec[key], spec_path, allowed_suffixes=suffixes, kind=key)
    if check_style and isinstance(spec.get("paper_style"), str) and spec["paper_style"] not in BUILTIN_PAPER_STYLES:
        resolve_spec_path(spec["paper_style"], spec_path, allowed_suffixes=(".yaml", ".yml", ".json"), kind="paper_style")


def _apply_dict_overrides(kind: str, source: dict, overrides: dict) -> dict:
    if not overrides:
        return source
    updated = copy.deepcopy(source)
    if kind == "asset":
        set_fields(updated, overrides.items())
        return updated
    steps = updated["steps"]
    for key, value in overrides.items():
        if key in _FLOW_TOP_KEYS:
            updated[key] = copy.deepcopy(value)
            continue
        step_id, sep, field = key.partition(".")
        if not sep or not step_id.isdigit() or not 1 <= int(step_id) <= len(steps):
            raise ValueError(f"Invalid flow set key {key!r}; use 1.condition=... or a top-level flow key")
        step = steps[int(step_id) - 1]
        if field in ("name", "condition", "arrow"):
            if not isinstance(value, str) or not value:
                raise ValueError(f"Expected non-empty text for step {step_id}.{field}")
            if field == "arrow" and value not in ("solid", "dashed", "none"):
                raise ValueError("Use solid, dashed or none for outgoing arrows")
            step[field] = value
        else:
            step.setdefault("set", {})[field] = copy.deepcopy(value)
    return updated


def load_paper_manifest(path: Path) -> dict:
    path = Path(path).resolve()
    data = load_spec_document(path)
    if data.get("schema_version") != "1.0":
        raise ValueError("paper manifest requires schema_version '1.0'")
    if "title" in data and (not isinstance(data["title"], str) or not data["title"].strip()):
        raise ValueError("paper manifest title must be a non-empty string")
    figures = data.get("figures")
    if not isinstance(figures, list) or not figures:
        raise ValueError("paper manifest requires a non-empty figures list")
    seen = set()
    normalized = []
    for item in figures:
        if not isinstance(item, dict):
            raise ValueError("each figure must be a mapping")
        fid = _validate_id(item.get("id"))
        key = fid.casefold()
        if key in seen:
            raise ValueError(f"Duplicate figure id: {fid}")
        seen.add(key)
        kind = item.get("kind")
        if kind not in ("asset", "flow"):
            raise ValueError(f"Invalid figure kind for {fid}: {kind!r}")
        if not isinstance(item.get("spec"), str) or not item["spec"].strip():
            raise ValueError(f"Missing spec for figure {fid}")
        quality = item.get("quality")
        if quality is not None and quality not in ("preview", "final"):
            raise ValueError(f"Invalid quality for figure {fid}")
        if "title" in item and (not isinstance(item["title"], str) or not item["title"].strip()):
            raise ValueError(f"Invalid title for figure {fid}")
        changes, overrides = _split_set(item.get("set"))
        normalized.append({**item, "id": fid, "set": changes, "set_overrides": overrides})
    result = dict(data)
    result["figures"] = normalized
    return result


def _board(images: list[tuple[str, Image.Image]]) -> bytes:
    tile_w, tile_h, gap, header = 430, 340, 18, 62
    cols = min(3, max(1, len(images)))
    rows = (len(images) + cols - 1) // cols
    board = Image.new("RGB", (cols * tile_w + (cols + 1) * gap, header + rows * tile_h + (rows + 1) * gap), "#EDF2F6")
    draw = ImageDraw.Draw(board)
    draw.text((gap, 18), "SciDrawing  /  Whole-paper board", fill="#183B56", font=label_font(25, True))
    for index, (fid, source) in enumerate(images):
        x = gap + (index % cols) * tile_w
        y = header + gap + (index // cols) * tile_h
        draw.rounded_rectangle((x, y, x + tile_w - gap, y + tile_h - gap), radius=12, fill="white")
        draw.text((x + 14, y + 12), fid, fill="#183B56", font=label_font(18, True))
        tile = white_preview(source, (tile_w - gap - 20, tile_h - gap - 50))
        board.paste(tile, (x + (tile_w - gap - tile.width) // 2, y + 40 + (tile_h - gap - 50 - tile.height) // 2))
    buf = io.BytesIO()
    board.save(buf, format="JPEG", quality=94, subsampling=0, optimize=True)
    return buf.getvalue()


def build_paper(manifest_path: Path, out: Path, *, quality=None, paper_style=None, only=None, samples=None) -> dict:
    manifest_path = Path(manifest_path).resolve()
    manifest = load_paper_manifest(manifest_path)
    out = Path(out).resolve()
    if manifest_path in {(out / "manifest.json").resolve(), (out / "paper_board.jpg").resolve()}:
        raise ValueError("Output directory would overwrite the input paper manifest; choose a different --out or manifest name")
    requested = None if only is None else [x.strip() for x in str(only).split(",") if x.strip()]
    if requested is not None and not requested:
        raise ValueError("--only requires at least one figure id")
    by_id = {item["id"]: item for item in manifest["figures"]}
    if requested is not None:
        unknown = [item for item in requested if item not in by_id]
        if unknown:
            raise ValueError(f"Unknown --only figure id(s): {unknown}")
        figures = [by_id[item] for item in requested]
    else:
        figures = manifest["figures"]
    manifest_style = None
    if manifest.get("paper_style") is not None:
        ref = manifest["paper_style"]
        manifest_style = load_paper_style(ref, manifest_path) if isinstance(ref, str) else load_paper_style(ref)
    cli_style = load_paper_style(paper_style) if paper_style is not None else None
    planned = []
    for figure in figures:
        target = out / figure["id"]
        _assert_output_tree_contained(target, out)
        spec_path = resolve_spec_path(figure["spec"], manifest_path, allowed_suffixes=(".yaml", ".yml", ".json"), kind="figure spec")
        if figure["kind"] == "asset":
            source = load_asset_spec(spec_path)
            _validate_asset_refs(source, spec_path, check_style=cli_style is None)
        else:
            source = load_flow_spec(spec_path)
            if cli_style is None and isinstance(source.get("paper_style"), str) and source["paper_style"] not in BUILTIN_PAPER_STYLES:
                resolve_spec_path(source["paper_style"], spec_path, allowed_suffixes=(".yaml", ".yml", ".json"), kind="paper_style")
            for step in source["steps"]:
                asset = step["asset"]
                if isinstance(asset, str):
                    asset_path = resolve_spec_path(asset, spec_path, allowed_suffixes=(".yaml", ".yml", ".json"), kind="asset")
                    asset_spec = load_asset_spec(asset_path)
                    _validate_asset_refs(asset_spec, asset_path, check_style=True)
                else:
                    _validate_asset_refs(asset, spec_path, check_style=True)
        effective_source = _apply_dict_overrides(figure["kind"], source, figure["set_overrides"])
        if "title" in figure:
            effective_source = {**effective_source, "title": figure["title"]}
        fig_quality = quality or figure.get("quality") or effective_source.get("quality") or "preview"
        if fig_quality not in ("preview", "final"):
            raise ValueError(f"Invalid quality for figure {figure['id']}")
        planned.append((figure, target, spec_path, effective_source, fig_quality))
    out.mkdir(parents=True, exist_ok=True)
    built = []
    board_images = []
    with project_exclusive_lock(out):
        try:
            for figure, target, spec_path, effective_source, fig_quality in planned:
                _assert_output_tree_contained(target, out)
                selected_style = cli_style
                if selected_style is None and "paper_style" not in effective_source:
                    selected_style = manifest_style
                start = time.perf_counter()
                if figure["kind"] == "asset":
                    result = build_asset(spec_path, target, quality=fig_quality, paper_style=selected_style,
                                         changes=figure["set"], samples=samples, _spec=effective_source)
                    image_path = target / "asset.png"
                else:
                    result = build_flow(spec_path, target, quality=fig_quality, paper_style=selected_style,
                                        changes=figure["set"], samples=samples, _spec=effective_source)
                    image_path = target / "figure.png"
                with Image.open(image_path) as image:
                    board_images.append((figure["id"], image.copy()))
                built.append({
                    "id": figure["id"], "kind": figure["kind"], "rev": result.get("rev"),
                    "elapsed_ms": round((time.perf_counter() - start) * 1000, 2),
                    "rendered_groups": result.get("rendered_groups", []),
                    "geometry_cached_groups": result.get("geometry_cached_groups", []),
                    "cached_groups": result.get("cached_groups", []),
                    "output_dir": figure["id"],
                    "png": str(image_path.relative_to(out)).replace("\\", "/"),
                    "pdf": str((target / "figure.pdf").relative_to(out)).replace("\\", "/") if figure["kind"] == "flow" else None,
                })
        finally:
            shutdown_persistent_workers()
        payload = {
            "schema_version": "1.0", "title": manifest.get("title"),
            "paper_style": (cli_style or manifest_style or {}).get("name") if isinstance((cli_style or manifest_style), dict) else None,
            "figures": built,
        }
        atomic_commit_files({out / "paper_board.jpg": _board(board_images),
                             out / "manifest.json": json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")}, lock_dir=out)
    return payload
