"""Small YAML / JSON descriptions lowered to Figure IR without example dependencies."""
from __future__ import annotations

import hashlib
import json
import math
import re
from difflib import get_close_matches
from pathlib import Path, PureWindowsPath

import yaml

from sci_fig import __version__

STYLE_PRESETS = {
    "flat": ("flat_clay", "vector_2d"),
    "scientific_2.5d": ("nano_matte", "2.5d"),
    "soft_3d": ("studio_soft", "hybrid_3d"),
    "realistic_3d": ("calibrated_materials", "hybrid_3d"),
    "cover": ("scientific_dramatic", "hybrid_3d"),
    "editorial_3d": ("journal_studio", "hybrid_3d"),
}
BUILTIN_MODELS = {
    "beaker": "beaker_liquid", "core_shell_particle": "core_shell_cutaway",
    "nanosheet": "nanosheet_wrinkled", "porous_sphere": "hierarchical_porous",
    "crystal": "crystal_cif", "tube_furnace":"tube_furnace", "interface":"blender_layered_stack",
    "layered_device": "blender_layered_stack", "nanocarrier": "core_shell_cutaway",
    "cell_membrane": "membrane_bilayer", "separation_membrane": "separation_membrane",
    "nanorod_array": "particle_array", "band_diagram": "band_alignment",
    "energy_diagram": "energy_profile", "catalytic_cycle": "catalytic_cycle",
    "plot_svg": "external_svg", "molecule": "molecule_2d", "schematic_scene": "schematic_scene",
}

MODELS = {**BUILTIN_MODELS, "image": "external_image", "photo": "external_image", "mesh": "external_mesh"}

COMPOSITE_ITEM_PARAMETERS = {
    "tube_furnace_2d": ("coils",),
    "electrochemical_cell_2d": ("liquid_fill", "liquid_color", "bubbles"),
    "layered_device_2d": ("layers",),
    "porous_membrane_2d": ("pore_rows", "pore_cols"),
    "core_shell_cutaway_2d": ("shell_fraction",),
    "microfluidic_chip_2d": ("mixing_turns",),
}
COMPOSITE_ITEM_COMMON = ("x", "y", "w", "h", "label", "color", "end_color", "accent_color", "shading")
EDITORIAL_ITEM_PARAMETERS = {
    "fade_band": ("direction", "title", "title_color", "title_align"),
    "soft_cluster": ("border_color", "label", "sublabel"),
    "atomic_slab": ("rows", "cols", "atom_color", "dopant_sites", "dopant_color"),
    "circular_loupe": ("target_x", "target_y", "border_color", "fill_color", "title", "title_position", "scale_label", "target_box", "merge_loupe_border"),
    "voronoi_mosaic": ("clip_circle", "grains", "path_style", "merge_loupe_border"),
    "solvation_cluster": ("ion_label", "ion_color", "ligands", "halo_color"),
    "titled_frame": ("title", "dashed"),
    "tensor_grid": ("rows", "cols", "dim_label", "color", "depth"),
    "pipeline_module": ("kind_style", "title", "subtitle", "color", "dashed", "title_position"),
    "bullet_summary": ("title", "bullets", "title_color", "bullet_color"),
    "divider_line": ("x1", "y1", "x2", "y2", "points", "color", "dashed", "stroke_width", "arrow", "label"),
    "legend_bar": ("entries",),
    "lipid_bilayer_2d": ("cols", "head_color", "tail_color", "curve_depth", "receptors"),
    "lnp_cutaway_2d": ("shell_color", "core_color", "ligand_color", "ligand_count", "mrna_strands", "stage"),
    "dna_helix_2d": ("turns", "strand_a_color", "strand_b_color", "r_loop_range", "cas_color", "cut_site"),
    "polymer_network_2d": ("chain_color", "crosslink_color", "secondary_link_color", "rows", "state"),
    "band_block_2d": ("layers", "transitions"),
    "ribbon_arrow": ("x1", "y1", "x2", "y2", "bend", "width_mm", "color", "end_color", "label"),
}
SCHEMATIC_ITEM_KINDS = (
    "photon_wave", "electron_arrow", "ion_badge", "thermal_waves",
    "electric_field", "curved_flow", "electrode_plate", "substrate_block",
    "membrane_strip", "vessel_2d", "bracket", "callout_pill", "molecule_inline",
    "nanoparticle_2d", "energy_level_mini", "text_callout", "reaction_profile_mini", "transfer_arc",
    *COMPOSITE_ITEM_PARAMETERS, *EDITORIAL_ITEM_PARAMETERS,
)


def choice_hint(key, value, choices):
    options = tuple(choices)
    matches = get_close_matches(str(value), options, n=1)
    suggestion = matches[0] if matches else options[0]
    return f" Hint: 试试 {suggestion}，YAML 写法：{key}: {suggestion}"


class SpecLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError("Duplicate YAML key")
        return result


def load_spec_document(path):
    data = yaml.load(path.read_text(encoding="utf-8-sig"), Loader=SpecLoader)
    if not isinstance(data, dict):
        raise ValueError("Expected a YAML or JSON mapping")
    json.dumps(data, allow_nan=False)
    return data


def load_asset_spec(path):
    spec = load_spec_document(path)
    if not isinstance(spec.get("model"), str):
        raise ValueError("AssetSpec requires model Hint: YAML 写法：model: molecule")
    return spec


def allowed(values, keys):
    if not isinstance(values, dict):
        raise ValueError("Expected parameter mapping")
    extra = values.keys() - set(keys.split())
    if extra:
        raise ValueError(f"Unknown option(s): {extra}")


def number(value, low, high, integer=False):
    if type(value) not in ((int,) if integer else (float, int)) or not low <= value <= high:
        raise ValueError(f"Expected {'integer' if integer else 'number'} in [{low}, {high}], got {value!r}")
    return value


def color(value):
    if not isinstance(value, str) or not re.fullmatch("#[0-9a-fA-F]{6}", value):
        raise ValueError("Use quoted '#RRGGBB' colors Hint: YAML 写法：color: '#334155'")
    return value


def _validate_composite_item(item, index):
    kind = item["kind"]
    try:
        allowed(item, " ".join(("kind", *COMPOSITE_ITEM_COMMON, *COMPOSITE_ITEM_PARAMETERS[kind])))
        for pos, size in (("x", "w"), ("y", "h")):
            start = number(item.get(pos, .05), 0, 1)
            extent = number(item.get(size, .9), 0, 1)
            if extent <= 0 or start + extent > 1 + 1e-9:
                raise ValueError(f"{pos} and {size} must fit within the scene")
        for key in ("end_color", "accent_color"):
            if key in item:
                color(item[key])
        if "label" in item and not isinstance(item["label"], str):
            raise ValueError("label must be text")
        if item.get("shading", "gradient") not in ("gradient", "flat"):
            raise ValueError("shading must be gradient or flat")
        if "bubbles" in item and type(item["bubbles"]) is not bool:
            raise ValueError("bubbles must be true or false")
        for key, low, high in (
            ("coils", 3, 16), ("liquid_fill", 0, 1), ("layers", 2, 6),
            ("pore_rows", 1, 4), ("pore_cols", 3, 12),
            ("shell_fraction", .10, .55), ("mixing_turns", 2, 6),
        ):
            if key in item:
                number(item[key], low, high, integer=key not in ("liquid_fill", "shell_fraction"))
    except ValueError as exc:
        raise ValueError(f"schematic_scene item[{index}] {kind}: {exc}") from exc


def _validate_editorial_item(item, index):
    """Validate the compact Nature-style 2D primitives at the AssetSpec boundary."""
    kind = item["kind"]
    common = ("kind", "x", "y", "w", "h", "color")
    try:
        allowed(item, " ".join((*common, *EDITORIAL_ITEM_PARAMETERS[kind])))
        for pos, size in (("x", "w"), ("y", "h")):
            start = number(item.get(pos, .05), 0, 1)
            extent = number(item.get(size, .9), 0, 1)
            if extent <= 0 or start + extent > 1 + 1e-9:
                raise ValueError(f"{pos} and {size} must fit within the scene")
        for key in ("border_color", "fill_color", "halo_color"):
            if key in item and item[key] != "none":
                color(item[key])
        for key in ("color", "title_color", "atom_color", "dopant_color", "ion_color", "bullet_color"):
            if key in item:
                color(item[key])
        for key in ("target_box", "merge_loupe_border"):
            if key in item and type(item[key]) is not bool:
                raise ValueError(f"{key} must be boolean")
        if kind == "fade_band":
            if item.get("direction", "top") not in ("top", "bottom", "left", "right"):
                raise ValueError("direction must be top, bottom, left or right Hint: direction: top")
            if item.get("title_align", "right") not in ("left", "right"):
                raise ValueError("title_align must be left or right Hint: title_align: right")
        elif kind == "atomic_slab":
            number(item.get("rows", 3), 2, 4, integer=True)
            number(item.get("cols", 14), 6, 24, integer=True)
            sites = item.get("dopant_sites", [])
            if not isinstance(sites, list) or not all(type(v) is int for v in sites):
                raise ValueError("dopant_sites must be a list of integer column indices Hint: dopant_sites: [2, 6, 10]")
            if any(v < 0 or v >= int(item.get("cols", 14)) for v in sites):
                raise ValueError("dopant_sites must be within cols Hint: dopant_sites: [2, 6, 10]")
        elif kind == "circular_loupe":
            for key in ("target_x", "target_y"):
                if key in item:
                    number(item[key], -2, 3)
            if item.get("title_position", "bottom") not in ("top", "bottom"):
                raise ValueError("title_position must be top or bottom Hint: title_position: bottom")
        elif kind == "voronoi_mosaic":
            if type(item.get("clip_circle", True)) is not bool:
                raise ValueError("clip_circle must be true or false Hint: clip_circle: true")
            grains = item.get("grains", [{"label": "LiF"}, {"label": "Li2CO3"}, {"label": "PEO"}])
            if not isinstance(grains, list) or not 3 <= len(grains) <= 12 or not all(isinstance(g, dict) and str(g.get("label", "")).strip() for g in grains):
                raise ValueError("grains must contain 3–12 labeled mappings Hint: grains: [{label: LiF}, {label: PEO}, {label: Li2CO3}]")
            for grain in grains:
                if "color" in grain:
                    color(grain["color"])
            if item.get("path_style", "none") not in ("slow", "fast", "none"):
                raise ValueError("path_style must be slow, fast or none Hint: path_style: slow")
        elif kind == "solvation_cluster":
            ligands = item.get("ligands", [{"label": "EC"}, {"label": "DMC"}, {"label": "FEC"}])
            if not isinstance(ligands, list) or not 3 <= len(ligands) <= 6 or not all(isinstance(g, dict) and str(g.get("label", "")).strip() for g in ligands):
                raise ValueError("ligands must contain 3–6 labeled mappings Hint: ligands: [{label: EC}, {label: DMC}, {label: FEC}]")
            for ligand in ligands:
                if ligand.get("shape", "petal") not in ("petal", "circle"):
                    raise ValueError("ligand shape must be petal or circle Hint: shape: petal")
                if "color" in ligand:
                    color(ligand["color"])
        elif kind == "titled_frame":
            if type(item.get("dashed", False)) is not bool:
                raise ValueError("dashed must be true or false Hint: dashed: false")
        elif kind == "tensor_grid":
            number(item.get("depth",1),1,5,integer=True)
            number(item.get("rows", 3), 2, 6, integer=True)
            number(item.get("cols", 6), 2, 8, integer=True)
        elif kind == "pipeline_module":
            if item.get("kind_style", "container") not in ("container", "node", "badge"):
                raise ValueError("kind_style must be container, node or badge Hint: kind_style: node")
            if item.get("title_position", "center") not in ("top", "center", "bottom"):
                raise ValueError("title_position must be top, center or bottom Hint: title_position: bottom")
            if type(item.get("dashed", False)) is not bool:
                raise ValueError("dashed must be true or false Hint: dashed: false")
        elif kind == "bullet_summary":
            bullets = item.get("bullets", [])
            if not isinstance(bullets, list) or not 2 <= len(bullets) <= 5:
                raise ValueError("bullets must contain 2–5 items Hint: bullets: ['Fast kinetics', 'Stable interface']")
        elif kind == "divider_line":
            if "points" in item:
                pts = item["points"]
                if not isinstance(pts, list) or not 2 <= len(pts) <= 10 or not all(
                    isinstance(pt, (list, tuple)) and len(pt) == 2 and all(type(v) in (int, float) for v in pt) for pt in pts
                ):
                    raise ValueError("points must contain 2–10 [x, y] pairs Hint: points: [[0.1, 0.2], [0.5, 0.2], [0.5, 0.8]]")
                for px, py in pts:
                    number(px, 0, 1)
                    number(py, 0, 1)
            else:
                for key in ("x1", "y1", "x2", "y2"):
                    number(item.get(key), 0, 1)
            number(item.get("stroke_width", .22), .1, .5)
            if type(item.get("dashed", False)) is not bool:
                raise ValueError("dashed must be true or false Hint: dashed: false")
            if type(item.get("arrow", False)) is not bool:
                raise ValueError("arrow must be true or false Hint: arrow: true")
        elif kind == "legend_bar":
            entries = item.get("entries", [])
            if not isinstance(entries, list) or not entries or not all(isinstance(e, dict) and str(e.get("label", "")).strip() for e in entries):
                raise ValueError("entries must be a non-empty list of labeled mappings Hint: entries: [{label: Cu, color: '#E6A94E', shape: circle}]")
            for entry in entries:
                color(entry.get("color", "#334155"))
                if entry.get("shape", "circle") not in ("circle", "pill", "line", "dashed_line"):
                    raise ValueError("legend entry shape must be circle, pill, line or dashed_line Hint: shape: circle")
        elif kind == "lipid_bilayer_2d":
            number(item.get("cols", 8), 3, 72, integer=True)
            number(item.get("curve_depth", 0.0), 0, 0.45)
            if "head_color" in item: color(item["head_color"])
            if "tail_color" in item: color(item["tail_color"])
            if not isinstance(item.get("receptors", []), list) or any(type(i) is not int or not 0 <= i < item.get("cols",8) for i in item.get("receptors", [])):
                raise ValueError("receptors must be a list of column indices")
        elif kind == "lnp_cutaway_2d":
            if item.get("stage","particle") not in ("particle","early","escape","translation"):
                raise ValueError("invalid LNP stage")
            number(item.get("ligand_count", 5), 0, 24, integer=True)
            number(item.get("mrna_strands", 2), 0, 8, integer=True)
            for key in ("shell_color", "core_color", "ligand_color"):
                if key in item: color(item[key])
        elif kind == "dna_helix_2d":
            number(item.get("turns", 2.0), .5, 8.0)
            if "r_loop_range" in item:
                rr = item["r_loop_range"]
                if not isinstance(rr, (list, tuple)) or len(rr) != 2 or any(type(v) not in (int, float) for v in rr):
                    raise ValueError("r_loop_range must be [start, end]")
                if not 0 <= rr[0] < rr[1] <= .86:
                    raise ValueError("r_loop_range must increase and leave space for the guide")
            if "cut_site" in item:
                number(item["cut_site"], .02, .98)
            if "cas_color" in item: color(item["cas_color"])
            if "strand_a_color" in item: color(item["strand_a_color"])
            if "strand_b_color" in item: color(item["strand_b_color"])
        elif kind == "polymer_network_2d":
            number(item.get("rows", 4), 2, 10, integer=True)
            if item.get("state", "intact") not in ("intact", "damaged", "healed"):
                raise ValueError("state must be intact, damaged or healed")
            for key in ("chain_color", "crosslink_color", "secondary_link_color"):
                if key in item: color(item[key])
        elif kind == "band_block_2d":
            layers = item.get("layers")
            if not isinstance(layers, list) or not 1 <= len(layers) <= 10:
                raise ValueError("expected 1–10 band layers")
            for layer in layers:
                allowed(layer, "name cb vb color highlight defect_level")
                if not isinstance(layer.get("name"), str) or not layer["name"].strip():
                    raise ValueError("each band layer requires a name")
                if number(layer.get("cb"),-100,100) <= number(layer.get("vb"),-100,100):
                    raise ValueError("cb must exceed vb")
                if "defect_level" in layer:
                    number(layer["defect_level"],layer["vb"],layer["cb"])
                if type(layer.get("highlight",False)) is not bool:
                    raise ValueError("highlight must be boolean")
                if "color" in layer:
                    color(layer["color"])
            if not isinstance(item.get("transitions",[]), list):
                raise ValueError("transitions must be a list")
            for tr in item.get("transitions", []):
                allowed(tr,"from to source target color")
                for key in ("from", "to"):
                    number(tr.get(key),0,len(layers)-1,integer=True)
                for key in ("source","target"):
                    if key in tr and tr[key] not in ("cb","vb"):
                        raise ValueError("expected cb or vb")
                if tr["from"] == tr["to"] and tr.get("source","vb") == tr.get("target","cb"):
                    raise ValueError("transition requires different endpoints")
                if "color" in tr:
                    color(tr["color"])
        elif kind == "ribbon_arrow":
            for key in ("x1", "y1", "x2", "y2"):
                number(item.get(key), 0, 1)
            if item["x1"] == item["x2"] and item["y1"] == item["y2"]:
                raise ValueError("ribbon endpoints must differ")
            number(item.get("bend", 0.0), -1, 1)
            number(item.get("width_mm", 2.2), .4, 20)
            for key in ("color", "end_color"):
                if key in item: color(item[key])
        for key in ("title", "label", "sublabel", "dim_label", "subtitle", "ion_label", "scale_label"):
            if key in item and item[key] is not None and not isinstance(item[key], str):
                raise ValueError(f"{key} must be text")
    except (ValueError, TypeError) as exc:
        raise ValueError(f"schematic_scene item[{index}] {kind}: {exc}") from exc


def resolve_spec_path(
    raw_path: str,
    spec_path: Path,
    *,
    allowed_suffixes: tuple[str, ...],
    kind: str,
    allow_bundled_cif: bool = False,
) -> Path:
    """Resolve a spec-referenced resource inside the spec's allowed containment root."""
    from sci_fig.ir.validator import REPO_ROOT, _RESTRICTED_DATA_ROOT

    if not isinstance(raw_path, str) or not raw_path.strip() or "\x00" in raw_path:
        raise ValueError(f"SPEC_PATH_INVALID: {kind} path must be a non-empty string")
    win = PureWindowsPath(raw_path)
    p = Path(raw_path)
    if (win.drive and not win.is_absolute()) or raw_path.replace("/", "\\").startswith("\\\\"):
        raise ValueError(f"SPEC_PATH_OUTSIDE_ROOT: invalid {kind} path {raw_path!r}")
    spec_dir = spec_path.parent.resolve()
    restricted = _RESTRICTED_DATA_ROOT.get()
    if restricted is not None:
        rr = restricted.resolve()
        cand = (p if p.is_absolute() else (spec_dir / p)).resolve()
        if not (cand == rr or cand.is_relative_to(rr)):
            raise ValueError(f"SPEC_PATH_OUTSIDE_ROOT: {kind} path escapes sandbox root: {raw_path!r}")
    else:
        allowed_roots = [spec_dir]
        examples_root = (REPO_ROOT / "examples").resolve()
        if spec_dir == examples_root or spec_dir.is_relative_to(examples_root):
            allowed_roots.append(examples_root)
        cand = (p if p.is_absolute() else (spec_dir / p)).resolve()
        bundled_cif = Path(__file__).with_name("lif.cif").resolve()
        in_allowed = any(cand == root or cand.is_relative_to(root) for root in allowed_roots)
        if not in_allowed and not (allow_bundled_cif and cand == bundled_cif):
            raise ValueError(f"SPEC_PATH_OUTSIDE_ROOT: {kind} path escapes allowed directory: {raw_path!r}")
    if cand.suffix.lower() not in allowed_suffixes:
        raise ValueError(f"SPEC_PATH_INVALID_SUFFIX: {kind} must have suffix in {allowed_suffixes}, got {cand.name!r}")
    if not cand.is_file():
        raise ValueError(f"SPEC_PATH_NOT_FOUND: {kind} file not found: {raw_path!r}. Check the path relative to {spec_path.name}.")
    return cand


def camera(width, target, azimuth, elevation, size):
    a, b = map(math.radians, [number(azimuth, -360, 360), number(elevation, -89, 89)])
    r = width * 3.6
    direction = (math.sin(a)*math.cos(b), -math.cos(a)*math.cos(b), math.sin(b))
    return dict(eye=[x+r*d for x, d in zip(target, direction)], target=target,
                fov_deg=math.degrees(2*math.atan(.5*width/r)), resolution=[size, size])


def asset_to_ir(spec: dict, spec_path: Path, *, prefix="", data_dir=None):
    from sci_fig.paper_style import apply_paper_style_to_asset, load_paper_style, validate_controls

    if "paper_style" in spec:
        spec = apply_paper_style_to_asset(spec, load_paper_style(spec["paper_style"], spec_path))
    validate_controls(spec)
    model = spec["model"]
    gen = MODELS.get(model, model)
    if gen not in MODELS.values():
        raise ValueError(f"ASSET_MODEL_UNSUPPORTED {model}" + choice_hint("model", model, MODELS))
    style = spec.get("style", "soft_3d")
    if not isinstance(style, str) or style not in STYLE_PRESETS:
        raise ValueError(f"Unsupported style {style}" + choice_hint("style", style, STYLE_PRESETS))
    preset, modality = STYLE_PRESETS[style]
    if "lookdev_preset" in spec:
        from sci_fig.backends.lookdev import LOOKDEV_PRESETS
        if spec["lookdev_preset"] not in LOOKDEV_PRESETS:
            raise ValueError(f"Unsupported lookdev_preset {spec['lookdev_preset']}")
        preset = spec["lookdev_preset"]
    quality = spec.get("quality", "preview")
    if quality not in ("preview", "final") or spec.get("background", "transparent") != "transparent":
        raise ValueError("Use preview/final and transparent background")
    seed = number(spec.get("seed", 42), 0, 2**31-1, True)
    title = spec.get("title", model.replace("_", " ").title())
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Expected nonempty title")
    colors = {}
    def ink(key, value):
        colors[prefix+key] = color(value)
        return prefix+key

    gid, oid, eid, ref = [prefix+s for s in ("scene", "object", "subject", "source")]
    target, az, el = [0, 0, 0], 28, 23
    tier = "schematic"
    ev = dict(id=ref, tier=tier, source="Parameterized schematic. Dimensions and colors are illustrative.")
    if gen in ("external_image", "external_mesh"):
        from sci_fig.backends.open_assets import prepare_asset, IMAGE_FIELDS, MESH_FIELDS
        image = gen == "external_image"
        keys = IMAGE_FIELDS + " evidence_type" if image else MESH_FIELDS
        kind = "image" if image else "mesh"
        p = {key: spec[key] for key in keys.split() if key in spec and key != "evidence_type"}
        if kind+"_file" not in p:
            raise ValueError(f"{kind}_file is required")
        width = 3.6
        if image:
            from sci_fig.backends.image_prep import data_derived_mutation_error
            p.setdefault("source_kind", "photo" if model == "photo" else "external_figure")
            p.setdefault("fit", "contain")
            p.setdefault("clip", "none")
            tier = spec.get("evidence_type", "data_derived" if model == "photo" else "schematic")
            if tier == "data_derived" and p["source_kind"] not in ("photo", "microscope"):
                raise ValueError("EVIDENCE only photo/microscope images can be data_derived")
            mut_err = data_derived_mutation_error(p, tier)
            if mut_err:
                raise ValueError(mut_err)
        else:
            if modality != "hybrid_3d":
                raise ValueError("external_mesh requires a 3D style. Set style: soft_3d on the mesh asset.")
            for flag in ("auto_center", "normalize_scale", "preserve_materials"):
                p.setdefault(flag, True)
        decoded = prepare_asset(kind, p, spec_path.parent, data_dir)
        if not image:
            _, lo, hi = decoded
            scale = 2 / max(hi-lo) if p["normalize_scale"] else 1
            width = float(max(hi-lo) * scale * 1.8)
            if not p["auto_center"]:
                target = ((hi+lo) * scale / 2).tolist()
        ev = dict(id=ref, tier=tier, source=spec.get("source", Path(p[kind+"_file"]).name))
        if tier == "data_derived":
            ev.update(data_file=p["image_file"], sha256=p["image_sha256"])
    elif gen == "tube_furnace":
        keys = "coils body_color sample_color direction"
        p = dict(coils=number(spec.get("coils",14),3,30,True),
                 body_color_key=ink("housing",spec.get("body_color","#247E89")),
                 sample_color_key=ink("powder",spec.get("sample_color","#BC572D")))
        width, az, el = 4.54, 19, 17
    elif gen == "blender_layered_stack":
        keys = "electrode_color film_color film_thickness liquid_color ion_color grains grain_color ion_radius"
        p = dict(width=2.45,depth=1.65,layers=[
            dict(id="electrode",thickness=.31,color=color(spec.get("electrode_color","#344F63")),material_preset="brushed_metal"),
            dict(id="film",thickness=number(spec.get("film_thickness",.13),.06,.3),
                 color=color(spec.get("film_color","#23AAA2")),material_preset="matte_ceramic")])
        extra_layers = spec.get("layers")
        if extra_layers is not None:
            if not isinstance(extra_layers, list) or not extra_layers:
                raise ValueError("layers must be a non-empty list")
            p["layers"] = [dict(id=str(x.get("id", f"layer{i}")), thickness=number(x.get("thickness", .12), .02, 1.2),
                              color=color(x.get("color", "#6B8798")),
                              material_preset=x.get("material_preset", x.get("material", "matte_ceramic")),
                              **({"microstructure": "polycrystalline"} if x.get("microstructure") == "voronoi_grains" else ({"microstructure": x["microstructure"]} if x.get("microstructure") else {})))
                         for i, x in enumerate(extra_layers)]
        total_h = sum(float(layer["thickness"]) for layer in p["layers"])
        width, target, az, el = (3.45, [0, 0, total_h * 0.48], 32, 26) if model == "layered_device" else (3.5, [0, 0, .62], 28, 24)
    elif gen == "beaker_liquid":
        keys = "radius height liquid_fill wall_thickness liquid_color vortex graduations particles stirrer dropper"
        r, h = spec.get("radius", .72), spec.get("height", 1.65)
        p = dict(radius=number(r,.2,3), height=number(h,.4,5), wall_thickness=spec.get("wall_thickness",.038),
                 liquid_fill=spec.get("liquid_fill",.62), liquid_color_key=ink("liquid",spec.get("liquid_color","#129FC0")))
        p.update(vessel_version=2,particles=number(spec.get("particles",45),0,300,True),vortex=number(spec.get("vortex",.16),0,.45))
        for flag in ("graduations","stirrer","dropper"):
            p[flag] = spec.get(flag,flag!="dropper")
            if type(p[flag]) is not bool:
                raise ValueError(f"Use true or false for {flag}")
        full = h+(.74 if p["dropper"] else 0)
        width, target, az, el = max(2.55*r, 1.18*full+.65*r), [0,0,.51*full], 23, 15
    elif gen == "core_shell_cutaway":
        keys = "core shell cutaway"
        core, shell = spec.get("core",{}), spec.get("shell",{})
        allowed(core,"material color radius morphology porosity")
        allowed(shell,"material thickness opacity color")
        rc = number(core.get("radius",.64), .15, 2)
        ts = number(shell.get("thickness",.12), .02, 1)
        p = dict(core_radius=rc, shell_thickness=ts, outer_coating=0,
                 core_color_key=ink("oxide",core.get("color","#D77D4A")),
                 shell_color_key=ink("shell",shell.get("color","#274459")),
                 cut_octant=spec.get("cutaway","quarter")!="none")
        if core.get("material","porous_oxide") not in ("porous_oxide","oxide","silicon","carbon"):
            raise ValueError("Unknown core material")
        if shell.get("material","translucent_carbon") not in ("translucent_carbon","polymer","carbon"):
            raise ValueError("Unknown shell material")
        p.update(core_material=core.get("material","porous_oxide"),shell_material=shell.get("material","translucent_carbon"),
                 morphology=core.get("morphology","sphere" if model == "nanocarrier" else "irregular_sphere"),
                 porosity=number(core.get("porosity",0.0 if model == "nanocarrier" else .24),0,.62),
                 pore_radius=rc*.21, shell_opacity=number(shell.get("opacity",.86),.05,1))
        if model == "nanocarrier":
            p.update(cargo=spec.get("cargo", "rna_helix"), ligands=number(spec.get("ligands", 18), 0, 48, True),
                     inner_shell_thickness=number(spec.get("inner_shell_thickness", .07), .02, .3),
                     release=bool(spec.get("release", False)))
            if spec.get("cargo_color"):
                p["cargo_color_key"] = ink("cargo", spec["cargo_color"])
            if spec.get("ligand_color"):
                p["ligand_color_key"] = ink("ligand", spec["ligand_color"])
        width, az, el = (rc+ts)*(2.95 if model == "nanocarrier" else 2.54), 18, 24
    elif gen == "membrane_bilayer":
        keys = "width depth thickness n_lipids n_rows head_radius tail_radius organic_style undulation"
        p = dict(width=number(spec.get("width", 2.8), .5, 6), depth=number(spec.get("depth", 1.8), .4, 4),
                 thickness=number(spec.get("thickness", .64), .2, 2), n_lipids=number(spec.get("n_lipids", 16), 2, 40, True),
                 n_rows=number(spec.get("n_rows", 9), 1, 12, True), head_radius=number(spec.get("head_radius", .075), .03, .4),
                 tail_radius=number(spec.get("tail_radius", .036), .002, .15), organic_style=bool(spec.get("organic_style", True)),
                 undulation=number(spec.get("undulation", .12), 0, .35),
                 endocytosis_pit=bool(spec.get("endocytosis_pit", False)),
                 head_color_key=ink("head", spec.get("head_color", "#E6A8C8")), tail_color_key=ink("tail", spec.get("tail_color", "#B7798B")))
        width, target, az, el = 3.1, [0, 0, 0], 20, 25
    elif gen == "separation_membrane":
        keys = "layers pore_radius pore_rows pore_cols contaminants water_count"
        raw_layers = spec.get("layers")
        custom_layers = raw_layers is not None
        layers = raw_layers if custom_layers else [{"id":"support","thickness":.28,"color":"#617B87"},{"id":"active","thickness":.12,"color":"#55A7B5"}]
        if custom_layers:
            if not isinstance(layers, list) or not layers or not all(isinstance(x, dict) for x in layers):
                raise ValueError("Expected a non-empty list of membrane layer mappings")
            layers = [dict(x, color=color(x["color"])) if "color" in x else dict(x) for x in layers]
        p = dict(width=2.55, depth=1.75, pore_radius=number(spec.get("pore_radius", .10), .04, .22),
                 pore_rows=number(spec.get("pore_rows", 5), 2, 12, True), pore_cols=number(spec.get("pore_cols", 7), 2, 16, True),
                 contaminants=number(spec.get("contaminants", 8), 0, 30, True), water_count=number(spec.get("water_count", 10), 0, 30, True),
                 layers=layers)
        if custom_layers:
            p["use_layer_colors"] = True
        if "liquid_color" in spec:
            p["liquid_color_key"] = ink("permeate", spec["liquid_color"])
        width, target, az, el = 3.25, [0, 0, .2], 24, 24
    elif gen == "particle_array":
        keys = "grid shape radius spacing height jitter base_slab base_thickness color base_color"
        p = dict(grid=spec.get("grid", [4, 4]), shape=spec.get("shape", "nanorod"), radius=number(spec.get("radius", .11), .03, .5),
                 spacing=number(spec.get("spacing", .42), .08, 3), height=number(spec.get("height", .52), .02, 3),
                 jitter=number(spec.get("jitter", .02), 0, .2), base_slab=bool(spec.get("base_slab", True)),
                 base_thickness=number(spec.get("base_thickness", .14), .02, .5), color_key=ink("rods", spec.get("color", "#D97706")),
                 base_color_key=ink("substrate", spec.get("base_color", "#475569")))
        width, target, az, el = 2.8, [0, 0, .3], 22, 25
    elif gen == "molecule_2d":
        keys = "smiles atoms bonds highlight_atoms highlight_bonds display title explicit_hydrogens scale color_key element_color_keys"
        p = {k: spec[k] for k in keys.split() if k in spec}
        if not (isinstance(p.get("smiles"), str) and p["smiles"].strip()) and not (
            isinstance(p.get("atoms"), list) and isinstance(p.get("bonds"), list)
        ):
            raise ValueError("molecule requires smiles or explicit atoms and bonds Hint: YAML 写法：smiles: 'CCO'")
        if p.get("display", "skeletal") not in ("skeletal", "ball_stick"):
            raise ValueError("molecule display must be skeletal or ball_stick")
        if "highlight_atoms" in p and not isinstance(p["highlight_atoms"], list):
            raise ValueError("highlight_atoms must be a list")
        if "highlight_bonds" in p and not isinstance(p["highlight_bonds"], list):
            raise ValueError("highlight_bonds must be a list")
        p["display"] = p.get("display", "skeletal")
        p["title"] = str(spec.get("title", title))
        width, target, az, el = 2.8, [0, 0, 0], 0, 0
    elif gen == "schematic_scene":
        keys = "items title"
        items = spec.get("items", [])
        if not isinstance(items, list) or not items:
            raise ValueError("schematic_scene requires a non-empty items list Hint: YAML 写法：items: [{kind: photon_wave}]")
        clean = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict) or item.get("kind") not in SCHEMATIC_ITEM_KINDS:
                kind = item.get("kind") if isinstance(item, dict) else None
                raise ValueError(f"schematic_scene item[{idx}] has unsupported kind"
                                 + choice_hint("kind", kind, SCHEMATIC_ITEM_KINDS))
            q = dict(item)
            for key in ("x", "y", "w", "h"):
                if key in q and type(q[key]) not in (int, float):
                    raise ValueError(f"schematic_scene item[{idx}] {key} must be numeric")
            for key in ("color", "liquid_color"):
                if key in q:
                    q[key] = color(q[key])
            if q["kind"] in COMPOSITE_ITEM_PARAMETERS:
                _validate_composite_item(q, idx)
            elif q["kind"] in EDITORIAL_ITEM_PARAMETERS:
                _validate_editorial_item(q, idx)
            elif q["kind"] == "molecule_inline" and "rotate_deg" in q:
                number(q["rotate_deg"], -360,360)
            elif q["kind"] == "vessel_2d":
                if "liquid_fill" in q:
                    q["liquid_fill"] = number(q["liquid_fill"], 0, 1)
                if "stroke" in q and q["stroke"] != "none":
                    q["stroke"] = color(q["stroke"])
            elif q["kind"] == "text_callout":
                raw_text = q.get("text") if q.get("text") is not None else q.get("label")
                q["text"] = "" if raw_text is None else str(raw_text).strip()
                if not q["text"]:
                    raise ValueError(f"schematic_scene item[{idx}] text_callout requires text Hint: text: 'ΔG = -0.42 eV'")
                if "font_pt" in q and (type(q["font_pt"]) not in (int, float) or not 5.0 <= float(q["font_pt"]) <= 14.0):
                    raise ValueError(f"schematic_scene item[{idx}] text_callout font_pt must be 5–14 Hint: font_pt: 7")
                if q.get("align", "center") not in ("left", "center", "right"):
                    raise ValueError(f"schematic_scene item[{idx}] text_callout align must be left, center or right Hint: align: center")
                if "bg_color" in q and q["bg_color"] not in (None, "", "none"):
                    q["bg_color"] = color(q["bg_color"])
                if "border_color" in q and q["border_color"] not in (None, "", "none"):
                    q["border_color"] = color(q["border_color"])
            elif q["kind"] == "reaction_profile_mini":
                levels = q.get("levels")
                if not isinstance(levels, list) or not 2 <= len(levels) <= 6:
                    raise ValueError(f"schematic_scene item[{idx}] reaction_profile_mini levels must contain 2–6 entries Hint: levels: ['* + CO_2', '*COOH', 'CO(g)']")
                q["levels"] = [str(v) for v in levels]
                if "font_pt" in q and (type(q["font_pt"]) not in (int, float) or not 5.0 <= float(q["font_pt"]) <= 12.0):
                    raise ValueError(f"schematic_scene item[{idx}] reaction_profile_mini font_pt must be 5–12 Hint: font_pt: 6")
                for hkey in ("heights", "level_heights"):
                    if hkey in q:
                        hv = q[hkey]
                        if not isinstance(hv, list) or len(hv) != len(levels) or not all(type(v) in (int, float) for v in hv):
                            raise ValueError(f"schematic_scene item[{idx}] {hkey} must be {len(levels)} numbers Hint: {hkey}: [0.8, 0.5, 0.2]")
                if "barrier_heights" in q:
                    bh = q["barrier_heights"]
                    if not isinstance(bh, list) or len(bh) != len(levels) - 1 or not all(type(v) in (int, float) and float(v) >= 0 for v in bh):
                        raise ValueError(f"schematic_scene item[{idx}] barrier_heights must have len(levels)-1 non-negative numbers Hint: barrier_heights: [0.8, 1.2]")
            elif q["kind"] == "transfer_arc":
                for key in ("x1", "y1", "x2", "y2"):
                    if key not in q or type(q[key]) not in (int, float) or not 0 <= float(q[key]) <= 1:
                        raise ValueError(f"schematic_scene item[{idx}] transfer_arc requires normalized {key} in [0,1] Hint: x1: 0.2")
                if "font_pt" in q and (type(q["font_pt"]) not in (int, float) or not 5.0 <= float(q["font_pt"]) <= 12.0):
                    raise ValueError(f"schematic_scene item[{idx}] transfer_arc font_pt must be 5–12 Hint: font_pt: 6")
                for bkey in ("bend", "bend_mm"):
                    if bkey in q and (type(q[bkey]) not in (int, float) or not -40.0 <= float(q[bkey]) <= 40.0):
                        raise ValueError(f"schematic_scene item[{idx}] transfer_arc {bkey} must be a number in [-40, 40] Hint: {bkey}: -6")
            clean.append(q)
        p = dict(items=clean, title=str(spec.get("title", title)))
        width, target, az, el = 3.0, [0, 0, 0], 0, 0
    elif gen in ("band_alignment", "energy_profile", "catalytic_cycle"):
        keys = "layers y_range y_min y_max y_step states pathways steps"
        if gen == "catalytic_cycle":
            keys += " metal metal_color nitrogen_color carbon_color oxygen_color hydrogen_color arc_color accent_color center_motif center_label center center_smiles center_molecule"
        p = {k: spec[k] for k in keys.split() if k in spec}
        if gen == "catalytic_cycle":
            for key in ("metal_color", "nitrogen_color", "carbon_color", "oxygen_color", "hydrogen_color", "arc_color", "accent_color"):
                if key in p:
                    p[key] = color(p[key])
        if "y_label" in spec:
            p["y_label"] = spec["y_label"]
        if gen == "catalytic_cycle":
            if "steps" in spec:
                if not isinstance(spec["steps"], list) or not spec["steps"]:
                    raise ValueError("catalytic_cycle steps must be a non-empty list")
                p["steps"] = [dict(step) if isinstance(step, dict) else {"label": str(step)} for step in spec["steps"]]
        if gen == "band_alignment":
            p.setdefault("layers", [{"name": "ETL", "cb": 1.1, "vb": -1.7}, {"name": "Perovskite", "cb": .4, "vb": -1.2}, {"name": "HTL", "cb": -.1, "vb": -1.8}])
        elif gen == "energy_profile":
            p.setdefault("states", ["Reactant", "TS", "Product"]); p.setdefault("pathways", [{"label": "Pathway", "values": [0, 1.2, -.4]}])
        else:
            p.setdefault("steps", [{"label": "Adsorption", "adsorbate": "co"}, {"label": "Activation", "adsorbate": "cooh"}, {"label": "Desorption", "adsorbate": "bare"}])
        width, target, az, el = 2.8, [0, 0, 0], 0, 0
    elif gen == "hierarchical_porous":
        keys = "radius pore_radius color porosity hollow morphology cutaway"
        r = number(spec.get("radius", .85), .3, 2)
        p = dict(radius=r, macro_radius=spec.get("pore_radius",.19), macro_pores=22,
                 matrix_color_key=ink("matrix",spec.get("color","#307C84")))
        p.update(pore_radius=number(p["macro_radius"],.05*r,.49*r),porosity=number(spec.get("porosity",.38),0,.62),
                 morphology=spec.get("morphology","irregular_sphere"),hollow=spec.get("hollow",False))
        if type(p["hollow"]) is not bool:
            raise ValueError("Use true or false for hollow")
        width = 2.52*r
    elif gen == "nanosheet_wrinkled":
        keys = "layers layer_gap wrinkle_amplitude wrinkle_freq color alt_color width depth"
        p = dict(layers=3, layer_gap=.34, width=1.95, depth=1.65, thickness=.032,
                 color_key=ink("support",spec.get("color","#34556B")))
        if spec.get("alt_color"):
            p["alt_color_key"] = ink("support_alt", spec["alt_color"])
        p.update({k:spec[k] for k in keys.split() if k not in ("color", "alt_color") and k in spec})
        keys+=" loading particle_radius metal_color curl"
        p.update(grid_n=54,loading=number(spec.get("loading",55),0,250,True),
                 particle_radius=number(spec.get("particle_radius",.046),.012,.18),
                 metal_color_key=ink("metal",spec.get("metal_color","#F1AC45")),curl=number(spec.get("curl",.15),0,.4))
        width = 1.19*max(math.hypot(p["width"],p["depth"]),p["layers"]*p["layer_gap"]+1)
    elif gen == "external_svg":
        from sci_fig.backends.external_svg import resolve_external_svg_file

        if "fit" in spec:
            raise ValueError(
                "plot_svg does not accept 'fit'; use preserve_aspect: true (default) — "
                "'fit: contain' applies to image/photo steps."
            )
        keys = "svg_file plotting_tool background preserve_aspect allow_outlined_text"
        svg_src = spec.get("svg_file")
        if not isinstance(svg_src, str) or not svg_src.strip():
            raise ValueError("plot_svg requires svg_file. Set svg_file: plot.svg relative to the YAML file.")
        resolved_svg = resolve_external_svg_file(svg_src, base_dir=spec_path.parent)
        if resolved_svg is None:
            raise ValueError(f"EXTERNAL_SVG_INVALID_PATH: svg_file {svg_src!r} must resolve inside allowed root. Use an existing relative .svg path below the spec directory.")
        path = resolve_spec_path(svg_src, spec_path, allowed_suffixes=(".svg",), kind="plot_svg")
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        rel_svg = "data/" + digest + ".svg"
        if data_dir is not None:
            dest = data_dir / rel_svg
            dest.parent.mkdir(exist_ok=True, parents=True)
            if not dest.exists():
                dest.write_bytes(raw)
        else:
            rel_svg = svg_src
        p = dict(
            svg_file=rel_svg,
            svg_sha256=digest,
            plotting_tool=str(spec.get("plotting_tool", "matplotlib")),
            background=str(spec.get("background", "transparent")),
            preserve_aspect=bool(spec.get("preserve_aspect", True)),
            allow_outlined_text=bool(spec.get("allow_outlined_text", False)),
        )
        width, az, el = 3.0, 0, 0
    else:
        keys = "cif supercell cation_color anion_color source defect site polyhedra"
        if "cif" in spec:
            path = resolve_spec_path(
                spec["cif"], spec_path, allowed_suffixes=(".cif",), kind="cif", allow_bundled_cif=True
            )
        else:
            path = Path(__file__).with_name("lif.cif")
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        relative = "data/"+digest+".cif"
        if data_dir is not None:
            dest = data_dir/relative
            dest.parent.mkdir(exist_ok=True,parents=True)
            if not dest.exists():
                dest.write_bytes(raw)
        else:
            relative = str(path.resolve())
        tier = "data_derived"
        ev = dict(id=ref, tier=tier, source=spec.get("source",path.name if "cif" in spec else "COD 9008667"),
                  data_file=relative, sha256=digest)
        p = dict(supercell=spec.get("supercell",[2,2,2]),
                 cation_color_key=ink("cation",spec.get("cation_color","#3B67BB")),
                 anion_color_key=ink("anion",spec.get("anion_color","#19AC89")))
        if "element_colors" in spec and isinstance(spec["element_colors"], dict):
            p["element_color_keys"] = {str(k): color(v) for k, v in spec["element_colors"].items()}
        if "polyhedra" in spec:
            poly = spec["polyhedra"]
            allowed(poly,"center ligand coordination max_bond_A color ligand_radius_scale")
            if "defect" in spec or "site" in spec:
                raise ValueError("Choose either polyhedra or a ball-and-stick site marker")
            poly_cfg = dict(
                center=poly["center"],ligand=poly["ligand"],coordination=poly["coordination"],
                max_bond_A=poly["max_bond_A"],material_preset="translucent_crystal",
                color_key=ink("faces",poly.get("color","#428697")))
            if "ligand_radius_scale" in poly:
                poly_cfg["ligand_radius_scale"] = number(poly["ligand_radius_scale"], .2, 1.5)
            p.update(show_cell=False,show_bonds=False,polyhedra=poly_cfg)
        elif "site" in spec and not spec.get("defect"):
            raise ValueError("A site requires a defect marker")
        width, az, el = (2.45 if "polyhedra" in spec and p.get("supercell") == [1, 1, 1] else 3.05), 24, 18
    if gen in ("core_shell_cutaway","hierarchical_porous"):
        if p["morphology"] not in ("sphere","irregular_sphere"):
            raise ValueError("Choose sphere or irregular_sphere")
        cut = spec.get("cutaway","quarter" if gen=="core_shell_cutaway" else "none")
        degrees = {"quarter":90,"half":180,"wedge":60,"none":0}.get(cut,cut)
        p.update(mesh_grid=96,cut_degrees=number(degrees,0,180),cut_octant=bool(degrees))
    if gen not in ("external_image", "external_svg", "crystal_cif") and "evidence_type" in spec:
        req_tier = spec["evidence_type"]
        if req_tier not in ("schematic", "hypothetical"):
            raise ValueError(
                f"EVIDENCE_INVALID evidence_type={req_tier!r} on model={model!r}; "
                "generated/mesh models only support 'schematic' or 'hypothetical'"
            )
        tier = req_tier
        ev["tier"] = tier
    allowed(spec,"model title seed style lookdev_preset ground_shadow paper_style finish lighting quality background azimuth elevation zoom cif source defect site show_label remove_vacancy_atom polyhedra element_colors cargo cargo_color ligand_color release ligands inner_shell_thickness endocytosis_pit y_label y_min y_max y_step cutaway scatter svg_file plotting_tool preserve_aspect allow_outlined_text alt_color metal center_smiles center_molecule evidence_type "+keys+
            " layers electrode_color film_color film_thickness liquid_color ion_color grains grain_color ion_radius head_color tail_color base_color "+
            "dropper vortex organic_style undulation radius depth thickness n_lipids n_rows head_radius tail_radius grid shape spacing height jitter base_slab base_thickness states pathways y_range steps")
    cam = camera(width/number(spec.get("zoom",1),.4,1.5), target, spec.get("azimuth",az), spec.get("elevation",el),1024)
    group = dict(group_id=gid,member_object_ids=[oid],render_granularity="asset",camera=cam)
    layout_node = dict(kind="scene_group",node_id=prefix+"view",entity_id=eid,ref_id=gid,x_mm=0,y_mm=0,w_mm=84,h_mm=90,
                       label=title,style=dict(numbering="none",label_position="bottom",evidence_display="none"))
    ir = dict(ir_version="1.1.0", meta=dict(figure_id=prefix+model,title=title,canvas_mm=dict(width=84,height=90),
                dpi=300,style_profile="advanced_materials"),
                scientific_entities=[dict(id=eid,name=title,kind=gen,evidence_type=tier,evidence_ref=ref)],
                scientific_relations=[],evidence=[ev],
                visual_direction=dict(narrative_flow="single_asset",modality=modality,color_semantics=colors,
                                      lookdev=dict(preset=preset),abstraction_level="detail"),
                geometry_nodes=[dict(object_id=oid,entity_id=eid,generator=gen,params=p,seed=seed,evidence_type=tier)],
                scene_groups=[group],anchors=[],layout=dict(nodes=[layout_node],connectors=[],annotations=[]),
                constraints=dict(hard=dict(min_font_pt=7,forbid_text_overlap=True,require_evidence_tagging=True,
                                           forbid_hypothetical_overclaim=True),soft={}),
                provenance=dict(engine_version=__version__,seeds={"global":seed},journal_ai_policy_notice="Check disclosure policy."),
                edit_state=dict(locked_objects=[],user_overrides={},render_cache={},revision_log=[]))

    def path_overlay(name, points, tint, *, ray=False, **kwargs):
        overlay = dict(overlay_id=prefix+name, group_id=gid, object_id=oid,
                       evidence_type="schematic", points_3d=points, color=tint, halo=True,
                       stroke_width_mm=.77, **kwargs)
        if ray:
            overlay.update(kind="occluded_path",occluded_style="dashed",occluded_opacity=.78)
        else:
            overlay.update(kind="schematic_overlay",overlay_mode="schematic_always_on_top")
        ir["layout"].setdefault("projected_overlays",[]).append(overlay)

    if gen=="tube_furnace":
        direction = spec.get("direction","right")
        if direction not in ("right","left"):
            raise ValueError("Use left or right for gas direction")
        for i,x in enumerate((-1.62,1.58)):
            pts = [[x-.27,0,.09],[x+.27,0,.09]]
            path_overlay(f"gas{i}",pts if direction=="right" else pts[::-1],"#007F95",arrow_end=True)
    if gen=="blender_layered_stack":
        group["render_granularity"]="scene_group"
        if model == "layered_device" and len(p["layers"]) >= 3 and spec.get("cutaway", "stepped") != "none":
            cut_layers = p["layers"][1:]
            overrides = {}
            n_cut = len(cut_layers)
            for idx, lyr in enumerate(cut_layers[:-1]):
                frac_x = round(0.18 + 0.56 * ((idx + 1) / max(1, n_cut)), 3)
                frac_y = round(min(0.84, frac_x + 0.03), 3)
                overrides[lyr["id"]] = dict(x_frac=frac_x, y_frac=frac_y)
            ir["geometry_nodes"][0]["modifiers"] = [
                dict(
                    type="cutaway",
                    mode="l_cut",
                    x_frac=0.78,
                    y_frac=0.81,
                    z_from_layer=cut_layers[0]["id"],
                    z_to_layer=cut_layers[-1]["id"],
                    layer_overrides=overrides,
                ),
                dict(type="bevel", width=0.016, segments=3),
            ]
        def member(name, generator, params, **kwargs):
            member_id = prefix+name
            ir["geometry_nodes"].append(dict(object_id=member_id,entity_id=eid,generator=generator,
                  params=params,seed=seed,evidence_type="schematic",**kwargs))
            group["member_object_ids"].append(member_id)
        if model == "layered_device" and isinstance(spec.get("scatter"), dict):
            sc = spec["scatter"]
            layer_ids = [layer["id"] for layer in p["layers"]]
            layer_id = sc.get("layer", layer_ids[-1])
            if layer_id not in layer_ids:
                raise ValueError(f"scatter.layer {layer_id!r} must match a layer id in {layer_ids!r}")
            member(
                "surface_scatter",
                "blender_surface_scatter",
                dict(
                    surface=dict(stack_id=oid, layer_id=layer_id, side="top"),
                    shape=str(sc.get("shape", "faceted_qd")),
                    count=number(sc.get("count", 45), 1, 150, True),
                    radius_range=list(sc.get("radius_range", [0.032, 0.052])),
                    min_spacing=number(sc.get("min_spacing", 0.12), 0.04, 0.8),
                    color_key=ink("scatter", sc.get("color", "#4FA69A")),
                ),
                material_preset=str(sc.get("material", "active_particle")),
            )
        if model == "interface":
            top = total_h
            scatter_layer = p["layers"][1]["id"] if len(p.get("layers", [])) > 1 else p["layers"][0]["id"]
            member("grains","blender_surface_scatter",dict(surface=dict(stack_id=oid,layer_id=scatter_layer,side="top"),
                shape="faceted_qd",count=number(spec.get("grains",28),1,150,True),radius_range=[.037,.064],
                min_spacing=.137,color_key=ink("sites",spec.get("grain_color","#DC9B43"))),material_preset="active_particle")
            member("liquid","electrolyte_slab",dict(size=[2.44,1.64,.79],
                color_key=ink("liquid_phase",spec.get("liquid_color","#6EC5DD"))),transform=dict(translate=[0,0,top+.001]))
            coords = [[x,y,top+z] for x,y,z in [(-.79,.31,.61),(-.38,-.5,.4),(.13,.53,.35),
                      (.62,-.31,.58),(.86,.39,.29),(-.84,-.31,.23),(.16,-.65,.67),(.94,-.62,.18)]]
            member("ions","ion_cluster",dict(radius=number(spec.get("ion_radius",.083),.03,.13),
                   coords=coords,color_key=ink("migrating",spec.get("ion_color","#FF6933"))),material_preset="emissive_ion")
            for i,(x,y,z) in enumerate([coords[0],coords[3]]):
                path_overlay(f"flux{i}", _smooth_path([[x,y,z+.25],[x+.12,y-.14,z-.08],[x-.08,y-.34,top+.19],
                             [x+.03,y-.39,top-.09]]),"#BF401A",smooth=True,arrow_end=True,ray=True)
    if gen=="crystal_cif" and "polyhedra" in p:
        # Center the camera directly on the rendered polyhedra + atoms bounding box
        # so circular loupe views stay perfectly centered with zero edge clipping.
        from sci_fig.backends.crystal_layout import compute_crystal_cif_layout
        import numpy as _np
        c_layout = compute_crystal_cif_layout(ir["geometry_nodes"][0], colors, {ref: ev}, {eid: ir["scientific_entities"][0]}, base_dir=data_dir)
        pts_all = [poly.vertices for poly in c_layout.polyhedra] + [g.positions for g in c_layout.atom_groups if len(g.positions)]
        if pts_all:
            arr = _np.vstack(pts_all)
            lo_b, hi_b = arr.min(axis=0), arr.max(axis=0)
            center_b = ((lo_b + hi_b) * 0.5).tolist()
            span_b = float(_np.linalg.norm(hi_b - lo_b))
            group["camera"] = camera(max(1.8, span_b * 1.18) / number(spec.get("zoom", 1), .4, 1.5),
                                     center_b, spec.get("azimuth", az), spec.get("elevation", el), 1024)
    if gen=="crystal_cif" and spec.get("defect"):
        from sci_fig.backends.crystal_layout import compute_crystal_cif_layout
        layout = compute_crystal_cif_layout(ir["geometry_nodes"][0],colors,{ref:ev},{eid:ir["scientific_entities"][0]},base_dir=data_dir)
        mode=spec["defect"]
        if mode not in ("vacancy","dopant","interstitial"):
            raise ValueError("Unknown site marker")
        if mode=="interstitial":
            xyz=spec.get("site")
            if not isinstance(xyz,list) or len(xyz)!=3:
                raise ValueError("Specify a schematic [x,y,z] interstitial site")
            xyz=[number(v,-1,1) for v in xyz]
        else:
            sites = layout.atom_groups[0].positions
            xyz=sites[number(spec.get("site",0),0,len(sites)-1,True)].tolist()
        if mode == "vacancy":
            p["vacancy_xyz"] = xyz
            if spec.get("remove_vacancy_atom", False):
                p["remove_vacancy_atom"] = True
        if spec.get("show_label", True):
            marker = dict(arrow_end=True, label="Proposed "+mode, label_offset_mm=[0,-4.0])
            path_overlay("site",[[.78,.16,1.04],[.74,.14,1.0],xyz],"#BB421C",**marker)
            ir["layout"]["nodes"][0]["sublabel"]="* Schematic site marker on the intact lattice"
    if gen == "membrane_bilayer" and spec.get("endocytosis_pit"):
        # Curved uptake arrow stays cleanly ABOVE the vesicle (never impaling it).
        path_overlay("uptake", _smooth_path([[0.48, -0.05, 1.38], [0.22, -0.02, 1.16], [0.06, 0.0, 0.96]]), "#C84B7A", arrow_end=True, ray=False)
    if gen == "separation_membrane":
        for j, x in enumerate((-.55, .1, .62)):
            path_overlay(f"permeate{j}", _smooth_path([[x, 0.0, .48], [x+.08, .02, .18], [x-.04, -.02, -.3]]), "#2B9BC1", arrow_end=True, ray=False)
    if modality!="hybrid_3d":
        ir["layout"].pop("projected_overlays",None)
        if gen=="tube_furnace":
            p["direction"]=direction
        if gen=="blender_layered_stack":
            # Native ray casting is reserved for 3D. Use an explicitly schematic
            # cross-section with independent vector paths for 2D / 2.5D styles.
            group.update(member_object_ids=[oid],render_granularity="asset")
            if model == "interface" and len(ir["geometry_nodes"]) == 4:
                stack,grains,liquid,ions = ir["geometry_nodes"]
                stack.update(generator="interface_section",params=dict(
                    film_height=p["layers"][1]["thickness"]*.44,film=p["layers"][1]["color"],
                    substrate=p["layers"][0]["color"],grains=grains["params"]["count"],
                    grain_color_key=grains["params"]["color_key"],ion_radius=ions["params"]["radius"],
                    liquid_color_key=liquid["params"]["color_key"],ion_color_key=ions["params"]["color_key"]))
            else:
                stack = ir["geometry_nodes"][0]
                stack.pop("modifiers", None)
                sec_params = dict(
                    layers=[dict(id=l["id"], thickness=float(l["thickness"]), color=l["color"]) for l in p["layers"]]
                )
                if len(ir["geometry_nodes"]) > 1 and ir["geometry_nodes"][1].get("generator") == "blender_surface_scatter":
                    sc_node = ir["geometry_nodes"][1]["params"]
                    sec_params.update(
                        scatter_count=sc_node["count"],
                        scatter_color_key=sc_node["color_key"],
                        scatter_layer=sc_node["surface"]["layer_id"],
                    )
                stack.update(generator="interface_section", params=sec_params)
            ir["geometry_nodes"]=[stack]
        if gen=="crystal_cif" and spec.get("defect"):
            from sci_fig.backends.render_vector2d import project_anchor_vector2d
            anchor = dict(anchor_id=prefix+"site",group_id=gid,object_id=oid,local_3d=xyz)
            ir["anchors"]=[anchor]
            u,v=project_anchor_vector2d(anchor,group,{oid:ir["geometry_nodes"][0]},modality=modality,
                   evidence_map={ref:ev},entity_map={eid:ir["scientific_entities"][0]},base_dir=data_dir)
            ir["layout"]["annotations"]=[dict(annotation_id=prefix+"marker",anchor_id=prefix+"site",
                    text="Proposed "+mode,offset_mm=[(.48-u)*76,(.08-v)*78],text_color="#AE3F16")]
    if modality=="hybrid_3d":
        ir["visual_direction"]["lookdev"] = model_lookdev(
            ir, "editorial_3d" if preset == "journal_studio" else style, finish=spec.get("finish"), lighting=spec.get("lighting"))
        if preset == "journal_studio":
            from sci_fig.backends.blender_native import clamp_bevel_width
            from sci_fig.backends.material_library import JOURNAL_FINISHES
            if gen == "blender_layered_stack":
                for layer in p["layers"]:
                    if layer["material_preset"] == "active_particle":
                        layer["material_overrides"] = JOURNAL_FINISHES["active_particle"].copy()
                for mod in ir["geometry_nodes"][0].get("modifiers", []):
                    if mod["type"] == "bevel":
                        mod["width"] = clamp_bevel_width(.009, min(l["thickness"] for l in p["layers"]))
            if gen == "core_shell_cutaway" and p["cut_octant"]:
                group.setdefault("lighting", {})["section_bevel"] = clamp_bevel_width(.004, p["shell_thickness"])
        if "lookdev_preset" in spec:
            ir["visual_direction"]["lookdev"]["preset"] = preset
        if "ground_shadow" in spec:
            if type(spec["ground_shadow"]) is not bool:
                raise ValueError("ground_shadow must be boolean")
            ir["visual_direction"]["lookdev"]["ground_shadow"] = spec["ground_shadow"]
    return ir


def _smooth_path(points, samples_per_segment=5):
    """Centripetal Catmull-Rom sampling for projected 3D overlays."""
    pts = [tuple(float(v) for v in p) for p in points]
    if len(pts) < 3:
        return [list(p) for p in pts]
    out = []
    for i in range(len(pts)-1):
        p0 = pts[max(0, i-1)]; p1 = pts[i]; p2 = pts[i+1]; p3 = pts[min(len(pts)-1, i+2)]
        for j in range(samples_per_segment):
            t = j / float(samples_per_segment)
            t2, t3 = t*t, t*t*t
            q = [0.5*((2*p1[k])+(-p0[k]+p2[k])*t+(2*p0[k]-5*p1[k]+4*p2[k]-p3[k])*t2+(-p0[k]+3*p1[k]-3*p2[k]+p3[k])*t3) for k in range(3)]
            out.append(q)
    out.append(list(pts[-1]))
    return out


def model_lookdev(ir, style, *, finish=None, lighting=None):
    from sci_fig.backends.material_library import resolve_slot_material
    from sci_fig.paper_style import FINISH_PRESETS, LIGHTING_MOODS
    gen = ir["geometry_nodes"][0]["generator"]
    p = ir["geometry_nodes"][0]["params"]
    realistic = style=="realistic_3d"
    slots = {}
    def slot(name,preset,**values):
        slots[name]=dict(preset=preset,**values)
    if gen=="beaker_liquid":
        slot("beaker_glass","lab_glass",alpha=.19 if realistic else .055)
        slot("precursor_liquid","dispersion",transmission=.43 if realistic else .23,alpha=.34)
        slot("precursor_clusters","emissive_ion",emission_strength=.15)
        slot("stir_bar","emissive_ion",emission_strength=.72)
    if gen=="tube_furnace":
        slot("quartz","quartz_tube",alpha=.073)
        slot("powder","oxide_matrix")
        slot("heater_glow","emissive_ion",emission_strength=.32,roughness=.34)
    if gen=="blender_layered_stack":
        slot("electrolyte_phase","liquid_film",alpha=.135)
    if gen=="membrane_bilayer":
        slot("membrane_head","satin_polymer",roughness=.38)
    if gen=="separation_membrane":
        slot("support_fabric","porous_carbon",roughness=.82)
        slot("active_layer","matte_ceramic",roughness=.58)
        slot("water","translucent_electrolyte")
    if gen=="core_shell_cutaway" and "cargo" in p:
        slot("lipid_shell","lipid_shell",alpha=p.get("shell_opacity", .58), roughness=.24)
        slot("rna_cargo","rna_cargo",emission_strength=.08)
        slot("ligand_tip","ligand_tip",roughness=.3)
    if gen=="nanosheet_wrinkled":
        for i in range(p["layers"]):
            slot(f"nanosheet_layer_{i}","graphitic_sheet")
    if gen in ("core_shell_cutaway","hierarchical_porous"):
        if p.get("core_material")=="carbon":
            slot("matrix","porous_carbon")
        else:
            slot("matrix","oxide_matrix",metallic=.39 if p.get("core_material")=="silicon" else .07,
                 bump_strength=.4 if realistic else .16)
        if gen=="core_shell_cutaway":
            polymer=p["shell_material"]=="polymer"
            slot("cladding","polymer_coat" if polymer else "carbon_coat",
                 alpha=p["shell_opacity"],roughness=.23 if realistic else .44)
    ld = dict(preset=STYLE_PRESETS[style][0],materials=slots)
    if style=="soft_3d":
        ld.update(exposure=-.48,world_strength=.34,rim_sheen=.12)
    elif style=="cover":
        ld.update(exposure=-.35,world_color="#25324D",world_strength=.22,rim_sheen=.42)
        ir["scene_groups"][0]["lighting"]=dict(key_scale=1.62,fill_ratio=.09,rim_ratio=1.65)
    elif style != "editorial_3d":
        ld.update(exposure=-.28,world_strength=.27)
    if style == "editorial_3d":
        from sci_fig.backends.material_library import JOURNAL_FINISHES
        if gen == "separation_membrane":
            slots["permeated_water"] = slots.pop("water")
            support = slots.pop("support_fabric")
            for i in range(len(p["layers"])-1):
                slots[f"membrane_layer_{i}"] = support.copy()
            slots[f"membrane_layer_{len(p['layers'])-1}"] = slots.pop("active_layer")
        if gen == "beaker_liquid":
            slots["precursor_liquid"].update(alpha=.52, transmission=.16)
        if "cargo" in p and "lipid_shell" in slots:
            for name, actual in (("lipid_shell","cladding"),("rna_cargo","cargo"),("ligand_tip","ligands")):
                slots[actual] = slots.pop(name)
        for slot_data in slots.values():
            slot_data.update(JOURNAL_FINISHES.get(slot_data["preset"], {}))
    if finish is not None:
        if finish not in FINISH_PRESETS:
            raise ValueError(f"Invalid finish: {finish}")
        settings = FINISH_PRESETS[finish]
        ld.update({k: settings[k] for k in ("preset", "rim_sheen", "subsurface_weight")})
        # The resolver reads bias and coat from preset defaults. Named BSDF
        # slots override them, so apply the same finish to those slots too.
        for material in slots.values():
            base = resolve_slot_material(material["preset"])["bsdf"]
            rough = material.get("roughness", base["roughness"])
            material["roughness"] = round(min(.98, max(.02, rough + settings["roughness_bias"])), 4)
            if "coat" in base:
                material["coat"] = settings["coat_weight"]
    if lighting is not None:
        if lighting not in LIGHTING_MOODS:
            raise ValueError(f"Invalid lighting: {lighting}")
        mood = LIGHTING_MOODS[lighting]
        ld.update({k: mood[k] for k in ("exposure", "world_strength", "world_color")})
        ir["scene_groups"][0]["lighting"] = dict(mood)
    return ld

