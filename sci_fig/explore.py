"""Sequential, cache-sharing contact sheets and portable, selectable variants."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import time

from lxml import etree
from PIL import Image, ImageDraw, ImageOps

from sci_fig.asset_specs import STYLE_PRESETS, asset_to_ir, load_asset_spec, resolve_spec_path
from sci_fig.backends.render_engines import shutdown_persistent_workers
from sci_fig.compositor.atomic import atomic_commit_files, project_exclusive_lock
from sci_fig.export.publication import _run_chrome_raster, find_chrome_bin
from sci_fig.flow_specs import JOURNAL_LAYOUTS, build_flow, compile_flow_spec, load_flow_spec
from sci_fig.history import jpeg, label_font, white_preview
from sci_fig.modeling import build_asset, override, png
from sci_fig.paper_style import (COLOR_FIELDS, FINISH_PRESETS, JOURNAL_STYLES, LIGHTING_MOODS,
                                 embed_paper_style, load_paper_style, save_paper_style)

PALETTES = ("nature_cool", "science_crisp", "am_vibrant", "bio_pastel")
VIEWS = {"left": (-22, -4), "original": (0, 0), "right": (24, 5), "oblique": (50, 10)}
ASSET_AXES = ("style", "palette", "finish", "lighting", "view")
FLOW_AXES = ("palette", "style", "finish", "lighting", "layout", "journal_style")


def _view_offset(value):
    if isinstance(value, str):
        if value in VIEWS:
            return VIEWS[value]
        if value.upper() in ("A", "B", "C", "D"):
            return list(VIEWS.values())[ord(value.upper()) - 65]
        value = value.replace(",", ":").split(":")
    if isinstance(value, (int, float)):
        value = [value]
    if not isinstance(value, (list, tuple)) or len(value) not in (1, 2):
        raise ValueError("Use view offsets azimuth:elevation")
    pair = (float(value[0]), float(value[1]) if len(value) == 2 else 0.)
    if not all(math.isfinite(n) for n in pair):
        raise ValueError("Non-finite view offset")
    return pair


def _options(kind, vary, variants, spec, path, changes):
    if vary not in (ASSET_AXES if kind == "asset" else FLOW_AXES):
        raise ValueError(f"Unsupported {kind} exploration: {vary}")
    steps = len(spec.get("steps", []))
    layouts = {3: ("hero_detail_plot", "triptych_wide", "top_flow_bottom_plot", "asymmetric_right_hero"),
               4: ("row", "two_rows", "quad_grid", "serpentine_2x2")}
    defaults = {
        "style": ("scientific_2.5d", "soft_3d", "realistic_3d", "cover") if kind == "asset" else
                 ("flat", "scientific_2.5d", "soft_3d", "realistic_3d"),
        "palette": PALETTES, "finish": tuple(FINISH_PRESETS), "view": tuple(VIEWS), "lighting": tuple(LIGHTING_MOODS),
        "journal_style": ("nature", "science", "advanced_materials", "editorial_card"),
        "layout": layouts.get(steps, ("row", "two_rows")),
    }
    if isinstance(variants, str):
        variants = [v.strip() for v in variants.split(",")]
    values = list(defaults[vary] if variants is None else variants)
    if not 1 <= len(values) <= 6:
        raise ValueError("Choose 1 to 6 variants")
    if vary == "view":
        base = copy.deepcopy(spec)
        override(base, changes)
        camera = asset_to_ir(base, path)["scene_groups"][0]["camera"]
        x, y, z = (a-b for a, b in zip(camera["eye"], camera["target"]))
        az = base.get("azimuth", math.degrees(math.atan2(x, -y)))
        el = base.get("elevation", math.degrees(math.atan2(z, math.hypot(x, y))))
    options = []
    for value in values:
        if vary == "palette":
            ps = load_paper_style(value)
            label = ps.get("name", Path(str(value)).stem)
            if "paper_style" in spec:
                # With a base style, sweep its palette without changing the camera,
                # rendering modality, material finish or lighting at the same time.
                ps = {**spec["paper_style"], "name": label, "palette": ps.get("palette", {})}
                ps.pop("source_ref", None)
            update = {"paper_style": ps}
        elif vary == "view":
            da, de = _view_offset(value)
            a = round(min(360, max(-360, az+da)), 4)
            e = round(min(89, max(-89, el+de)), 4)
            label, update = f"Az {a:g}°  El {e:g}°", dict(azimuth=a, elevation=e)
        else:
            choices = {"layout": JOURNAL_LAYOUTS, "style": STYLE_PRESETS, "finish": FINISH_PRESETS,
                       "lighting": LIGHTING_MOODS, "journal_style": JOURNAL_STYLES}[vary]
            if not isinstance(value, str) or value not in choices:
                raise ValueError(f"Invalid {vary} variant: {value!r}")
            if vary == "layout" and value not in ("row", "two_rows"):
                count = 4 if value in ("quad_grid", "serpentine_2x2") else 3
                if steps != count:
                    raise ValueError(f"{value} requires {count} steps")
            label, update = value, {vary: value}
        if any(old.casefold() == label.casefold() for old, _ in options):
            raise ValueError(f"Duplicate variant label: {label}")
        options.append((label, update))
    return options


def _sheet(kind, vary, entries, panels):
    cols = min(2, len(entries))
    w, h = 522, 402 if kind == "asset" else 334
    sheet = Image.new("RGB", (cols*w+14, math.ceil(len(entries)/cols)*h+76), "#EDF2F6")
    draw = ImageDraw.Draw(sheet)
    draw.text((24, 15), f"SciDrawing   /   {kind.title()}   /   {vary.replace('_',' ').title()}",
              font=label_font(25, True), fill="#183B56")
    for i, (entry, panel) in enumerate(zip(entries, panels)):
        x, y = 14+i%cols*w, 62+i//cols*h
        draw.rounded_rectangle((x, y, x+w-14, y+h-14), radius=14, fill="white")
        draw.rounded_rectangle((x+14, y+12, x+52, y+48), radius=9, fill="#155E75")
        draw.text((x+33, y+29), entry["id"], anchor="mm", font=label_font(20, True), fill="white")
        title = entry["label"]
        font = label_font(18, True)
        if draw.textlength(title, font=font) > 320:
            while title and draw.textlength(title+"…", font=font) > 320:
                title = title[:-1]
            title += "…"
        draw.text((x+64, y+17), title, font=font, fill="#17374C")
        draw.text((x+w-29, y+21), f'{entry["elapsed_ms"]/1000:.2f} s', font=label_font(15),
                  anchor="ra", fill="#47647B")
        tile = ImageOps.contain(panel, (w-42, h-84), Image.Resampling.LANCZOS)
        sheet.paste(tile, (x+(w-14-tile.width)//2, y+56+(h-84-tile.height)//2))
    return jpeg(sheet)


def _flow_preview(svg_path):
    # Keep panel labels and connectors. Remove only the white page behind them.
    root = etree.parse(str(svg_path)).getroot()
    for child in list(root):
        if child.get("id") == "layer_background":
            root.remove(child)
    _, _, w, h = map(float, root.get("viewBox").split())
    scale = 512 * 25.4 / (300 * max(w, h))
    chrome = find_chrome_bin()
    if not chrome:
        raise RuntimeError("EXPORT_BACKEND_MISSING: Chrome or Edge required for flow previews")
    return _run_chrome_raster(chrome, etree.tostring(root, encoding="unicode"), w*scale, h*scale, 300,
                              transparent=True)


def _snapshot(work, folder, kind, spec, panel, original):
    staged = {folder/"spec.json": json.dumps(spec, ensure_ascii=False, indent=2).encode(),
              folder/"preview.png": png(panel),
              folder/"original.png": original}
    assets = [spec] if kind == "asset" else [step["asset"] for step in spec["steps"]]
    for asset in assets:
        for asset_kind in ("image", "mesh"):
            if asset_kind + "_file" in asset:
                from sci_fig.backends.open_assets import read_asset, resource_files
                path, raw, _, resources, _ = read_asset(asset_kind, asset, work)
                for rel, payload in resource_files(path, raw, resources).items():
                    staged[folder/path.parent/rel] = payload
        for key in ("cif", "svg_file"):
            if key in asset:
                path = resolve_spec_path(asset[key], work/"spec.json", allowed_suffixes=(".cif", ".svg"), kind=key)
                if path.parent != (work/"data").resolve():
                    raise ValueError("Expected a portable data reference")
                staged[folder/"data"/path.name] = path.read_bytes()
    return staged


def _explore(kind, path, out, vary, variants, paper_style, changes, samples):
    spec = (load_asset_spec if kind == "asset" else load_flow_spec)(path)
    embed_paper_style(spec, path, paper_style)
    changes = tuple(changes)
    options = _options(kind, vary, variants, spec, path, changes)
    if vary == "view":
        # The camera above already includes these overrides as the centre of the sweep.
        changes = tuple(c for c in changes if c.partition("=")[0] not in ("azimuth", "elevation"))
    work = out/"_work"
    if work.resolve() != out.resolve()/"_work":
        raise ValueError("Redirected exploration work directory")
    entries, panels = [], []
    staged = {}
    with project_exclusive_lock(out):
        try:
            for i, (label, update) in enumerate(options):
                start = time.perf_counter()
                key = chr(65+i)
                folder = out/"variants"/key
                variant = {**copy.deepcopy(spec), **update}
                if kind == "asset":
                    result = build_asset(path, work, quality="preview", changes=changes, samples=samples, _spec=variant)
                    saved = json.loads((work/"asset_spec.json").read_text(encoding="utf8"))
                    original = (work/"asset.png").read_bytes()
                    with Image.open(work/"asset.png") as image:
                        panel = white_preview(image)
                else:
                    _, result, saved = compile_flow_spec(variant, path, work, "preview", None, changes, samples, None)
                    image = _flow_preview(result["svg_path"])
                    original = png(image)
                    panel = white_preview(image, image.size)
                staged.update(_snapshot(work, folder, kind, saved, panel, original))
                panels.append(panel)
                entries.append(dict(id=key, label=label, spec_path=f"variants/{key}/spec.json",
                                    preview_path=f"variants/{key}/preview.png", original_path=f"variants/{key}/original.png",
                                    paper_style=saved.get("paper_style"), elapsed_ms=round((time.perf_counter()-start)*1000),
                                    **{k: result[k] for k in ("rendered_groups", "geometry_cached_groups", "cached_groups")}))
        finally:
            shutdown_persistent_workers()
        manifest = dict(kind=kind, vary=vary, variants=entries, contact_sheet="contact_sheet.jpg")
        staged[out/"contact_sheet.jpg"] = _sheet(kind, vary, entries, panels)
        staged[out/"manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
        for target in staged:
            if target.resolve() != out.resolve()/target.relative_to(out):
                raise ValueError("Redirected variant output path")
        atomic_commit_files(staged, lock_dir=out)
    return manifest


def explore_asset(spec_path: Path, out: Path, *, vary="style", variants=None, paper_style=None,
                  changes=(), samples=None) -> dict:
    return _explore("asset", spec_path, out, vary, variants, paper_style, changes, samples)


def explore_flow(spec_path: Path, out: Path, *, vary="palette", variants=None, paper_style=None,
                 changes=(), samples=None) -> dict:
    return _explore("flow", spec_path, out, vary, variants, paper_style, changes, samples)


def _effective_style(spec, label):
    ps = copy.deepcopy(spec.get("paper_style", {}))
    ps.setdefault("schema_version", "1.0")
    ps.setdefault("name", label)
    ps.setdefault("style", "soft_3d")
    for key in ("style", "finish", "lighting", "journal_style", "card_bg", "card_border"):
        if key in spec:
            ps[key] = spec[key]
    for field, role in COLOR_FIELDS.get(spec.get("model"), {}).items():
        value = spec
        for key in field.split("."):
            value = value.get(key, {})
        if isinstance(value, str):
            ps.setdefault("palette", {})[role] = value
    return ps


def pick_variant(explore_dir: Path, choice: str, out: Path, *, quality="final", style=None,
                 paper_style=None, changes=(), samples=None, save_style: Path | None = None, kind=None) -> dict:
    manifest_path = explore_dir/"manifest.json"
    if manifest_path.resolve() != explore_dir.resolve()/"manifest.json":
        raise ValueError("Redirected exploration manifest")
    if save_style is not None and save_style.suffix.lower() not in (".yaml", ".yml"):
        raise ValueError("Use a .yaml or .yml file for the paper style")
    manifest = json.loads(manifest_path.read_text(encoding="utf8"))
    if manifest["kind"] not in ("asset", "flow") or (kind and kind != manifest["kind"]):
        raise ValueError("Wrong exploration kind")
    kind = manifest["kind"]
    choice = choice.strip().casefold()
    entry = next((item for field in ("id", "label") for item in manifest["variants"]
                  if item[field].casefold() == choice), None)
    if not entry:
        raise ValueError(f"Unknown variant {choice!r}")
    key = entry["id"]
    if key not in tuple("ABCDEF") or entry["spec_path"] != f"variants/{key}/spec.json":
        raise ValueError("Invalid variant spec path")
    path = resolve_spec_path(entry["spec_path"], manifest_path, allowed_suffixes=(".json",), kind="variant")
    if path != explore_dir.resolve()/"variants"/key/"spec.json":
        raise ValueError("Redirected variant spec path")
    build = build_asset if kind == "asset" else build_flow
    result = build(path, out, quality=quality, style=style, paper_style=paper_style, changes=changes, samples=samples)
    if save_style is not None:
        spec = json.loads((out/f"{kind}_spec.json").read_text(encoding="utf8"))
        save_paper_style(save_style, _effective_style(spec, entry["label"]))
        result["saved_style"] = str(save_style)
    return {**result, "choice": key}
