"""Compile a short spec and deliver the exact image selected by the IR cache."""
import hashlib
import io
import json
from pathlib import Path

from lxml import etree as ET
from PIL import Image
import yaml

from sci_fig.asset_specs import asset_to_ir, load_asset_spec
from sci_fig.compositor.atomic import atomic_commit_files
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.export.publication import _run_chrome_raster, find_chrome_bin
from sci_fig.history import commit_build, list_history, revert_project
from sci_fig.paper_style import embed_paper_style


def parse_change(item):
    key, sep, raw = item.partition("=")
    if not sep or not raw or not all(key.split(".")):
        raise ValueError("Use --set field=value")
    return key, raw if raw.startswith("#") else yaml.safe_load(raw)


def set_fields(spec, fields):
    for key, value in fields:
        dest = spec
        *parents, field = key.split(".")
        for parent in parents:
            dest = dest.setdefault(parent, {})
            if not isinstance(dest, dict):
                raise ValueError(f"Not a parameter block: {parent}")
        dest[field] = value


def override(spec, changes):
    set_fields(spec, map(parse_change, changes))


def transparent_panel(svg_path, rect, size, gid, overlay_ids):
    root = ET.parse(str(svg_path)).getroot()
    for layer in list(root):
        if layer.get("id") in ("layer_background","layer_panels","layer_labels","layer_legend",
                               "layer_connectors","layer_badges"):
            root.remove(layer)
        elif layer.get("id") == "layer_3d_or_2d_assets" and any(c.get("data-group") for c in layer):
            for child in list(layer):
                if child.get("data-group") != gid:
                    layer.remove(child)
                else:
                    for part in list(child):
                        if part.get("data-layer") != "layer_3d_or_2d_assets":
                            child.remove(part)
        elif overlay_ids and layer.get("id") in ("layer_annotations", "layer_3d_or_2d_assets"):
            for child in list(layer):
                name = child.get("id", "")
                if name != "asset_"+gid and not any(name.startswith("overlay_"+oid+"_") for oid in overlay_ids):
                    layer.remove(child)
    root.set("viewBox", " ".join(map(str,rect)))
    width, height = (dim*25.4/300 for dim in size)
    root.set("width", f"{width}mm")
    root.set("height", f"{height}mm")
    svg = ET.tostring(root, encoding="unicode")
    # Include the exact cropped SVG, dimensions and visibility paths. This
    # avoids launching Chrome for every unchanged overlay during a flow edit.
    cache = svg_path.parent/"assets"/("panel_"+hashlib.sha256(svg.encode()).hexdigest()+".png")
    if cache.is_file():
        with Image.open(cache) as stored:
            return stored.convert("RGBA")
    chrome = find_chrome_bin()
    if not chrome:
        raise RuntimeError("Chrome or Edge is required for transparent vector export")
    image = _run_chrome_raster(chrome, svg, width, height, 300, transparent=True)
    atomic_commit_files({cache:png(image)}, lock_dir=svg_path.parent)
    return image


def panel_image(ir, out, group, size):
    size = (size, size) if isinstance(size, int) else tuple(size)
    gid = group["group_id"]
    obj = next(n for n in ir["geometry_nodes"] if n["object_id"] == group["member_object_ids"][0])
    if obj["generator"] == "external_image":
        from sci_fig.backends.open_assets import read_asset
        return read_asset("image", obj["params"], out)[2]
    entry = ir["edit_state"]["render_cache"].get(gid)
    overlay = [o["overlay_id"] for o in ir["layout"].get("projected_overlays", []) if o["group_id"]==gid]
    if entry and not overlay:
        with Image.open(out/entry["png_rel_path"]) as img:
            result = img.convert("RGBA")
    else:
        from sci_fig.compositor.compiler import _build_node_chrome_map
        node = next(n for n in ir["layout"]["nodes"] if n["ref_id"]==gid)
        rect = _build_node_chrome_map(ir, {g["group_id"]:g for g in ir["scene_groups"]}, {n["object_id"]:n for n in ir["geometry_nodes"]}, {e["id"]:e for e in ir["scientific_entities"]})[node["node_id"]]["img_rect"]
        result = transparent_panel(out/"figure_editable.svg",rect,size,gid,overlay)
    if result.size != size or result.getchannel("A").getextrema()[0] != 0 or not result.getbbox():
        raise ValueError(f"Invalid transparent output for {gid}: {result.size}")
    return result


def png(image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def compile_spec(ir, out, quality, samples=None):
    if quality not in ("preview","final"):
        raise ValueError("Unknown quality")
    path = out/"figure_ir.json"
    expected = None
    if path.exists():
        raw = path.read_bytes()
        expected = hashlib.sha256(raw).hexdigest()
        old = json.loads(raw)
        if old["meta"]["figure_id"] != ir["meta"]["figure_id"]:
            raise ValueError("Choose a separate output directory for a different project")
        state = old["edit_state"]
        if state.get("user_overrides") or state.get("revision_log") or state.get("locked_objects"):
            raise ValueError("Edited project: choose a new output directory or use sci-fig edit")
    if quality == "preview":
        for obj in ir["geometry_nodes"]:
            params = obj["params"]
            if "mesh_grid" in params:
                params["mesh_grid"] = 64
            if obj["generator"] == "nanosheet_wrinkled":
                params["grid_n"] = 32
    rp = dict(quality="draft" if quality=="preview" else "publication",
              samples=samples if samples is not None else (2 if quality=="preview" else 16),persistent=True)
    return compile_figure_v1(ir,out,backend_tag="blender" if ir["visual_direction"]["modality"]=="hybrid_3d" else "vector2d",
                             render_params=rp,base_dir=out,expected_ir_sha256=expected)


def build_asset(path: Path, out: Path, quality=None, style=None, changes=(), samples=None,
                paper_style=None, *, _spec=None, _reverted_from=None):
    spec = load_asset_spec(path) if _spec is None else _spec
    changes = tuple(changes)
    override(spec,changes)
    embed_paper_style(spec, path, paper_style)
    quality = quality or spec.get("quality", "preview")
    if "quality" in spec:
        spec["quality"] = quality
    if style:
        spec["style"] = style
    ir = asset_to_ir(spec,path,data_dir=out)
    result = compile_spec(ir,out,quality,samples)
    size = 512 if quality=="preview" else 1024
    image = panel_image(ir,out,ir["scene_groups"][0],size)
    preview = image.copy()
    preview.thumbnail((512, 512), Image.Resampling.LANCZOS)
    for key in ("image_file", "mesh_file"):
        if key in spec:
            spec[key] = ir["geometry_nodes"][0]["params"][key]
    staged = {out/"asset.png":png(image),out/"asset_preview.png":png(preview)}
    if "cif" in spec or spec["model"] in ("crystal","crystal_cif"):
        spec["cif"] = ir["evidence"][0]["data_file"]
        spec["source"] = ir["evidence"][0]["source"]
    if ir["geometry_nodes"] and ir["geometry_nodes"][0].get("generator") == "external_svg":
        spec["svg_file"] = ir["geometry_nodes"][0]["params"]["svg_file"]
    if _reverted_from or path.resolve() != (out/"asset_spec.json").resolve() or (out/".history/index.json").is_file():
        staged[out/"asset_spec.json"] = json.dumps(spec,ensure_ascii=False,indent=2).encode()
    result["rev"] = commit_build(out, staged, spec, result, preview, kind="asset", quality=quality,
                                 changes=changes, samples=samples, reverted_from=_reverted_from)
    return {**result,"asset_png":str(out/"asset.png"),"pixels":size}

