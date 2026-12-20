"""Portable paper-level defaults. Keep source fields separate from inferred defaults."""
from __future__ import annotations

import colorsys
import copy
import math
from pathlib import Path

import yaml

from sci_fig.asset_specs import STYLE_PRESETS, allowed, choice_hint, color, load_spec_document, resolve_spec_path
from sci_fig.compositor.atomic import atomic_write_text
from sci_fig.validation.color_audit import relative_luminance

ROLES = ("primary", "secondary", "accent", "medium", "neutral")
JOURNAL_2D_PALETTES = {
    name: dict(zip(ROLES, colors.split(), strict=True))
    for name, colors in {
        # Editorial 2D colors are deliberately lighter than the 3D presets.
        # They keep a dark charcoal neutral for typography while using pastel
        # fills for the semantic roles used by schematic_scene primitives.
        "nature": "#6BAED6 #E6A94E #5DB39A #E4867D #334155",
        "jacs": "#78A6D1 #E9B765 #68B29A #E79A8D #334155",
        "joule": "#69B3B5 #E7B45C #6AA1D2 #E58E78 #334155",
        "advanced_materials": "#789CD0 #E3A35A #66B39D #E18B80 #334155",
    }.items()
}
JOURNAL_STYLES = ("advanced_materials", "nature", "science", "minimal", "editorial_card", "jacs", "joule")
FINISH_PRESETS = {
    "matte_editorial": dict(preset="nano_matte", roughness_bias=.12, coat_weight=.04, rim_sheen=.10, subsurface_weight=0),
    "satin_balanced": dict(preset="molecular_satin", roughness_bias=.02, coat_weight=.18, rim_sheen=.20, subsurface_weight=.03),
    "glossy_lab": dict(preset="molecular_satin", roughness_bias=-.18, coat_weight=.55, rim_sheen=.22, subsurface_weight=0),
    "translucent_bio": dict(preset="bio_translucent", roughness_bias=-.03, coat_weight=.28, rim_sheen=.32, subsurface_weight=.36),
    "dramatic_cover": dict(preset="scientific_dramatic", roughness_bias=-.05, coat_weight=.31, rim_sheen=.48, subsurface_weight=.06),
}
LIGHTING_MOODS = {
    "soft_studio": dict(rig="three_softbox", key_scale=1., fill_ratio=.55, rim_ratio=.70,
                        exposure=-.42, world_strength=.36, world_color="#F7FAFF"),
    "crisp_rim": dict(rig="rim_dominant", key_scale=1.14, fill_ratio=.32, rim_ratio=1.32,
                      exposure=-.34, world_strength=.28, world_color="#EFF6FF"),
    "flat_even": dict(rig="top_flat", key_scale=.95, fill_ratio=.88, rim_ratio=.22,
                      exposure=-.22, world_strength=.51, world_color="#FFFFFF"),
    "high_contrast": dict(rig="rim_dominant", key_scale=1.62, fill_ratio=.09, rim_ratio=1.65,
                          exposure=-.35, world_strength=.22, world_color="#25324D"),
}


def _preset(name, style, journal, finish, lighting, colors):
    return dict(schema_version="1.0", name=name, style=style, journal_style=journal,
                finish=finish, lighting=lighting, palette=dict(zip(ROLES, colors.split(), strict=True)))


BUILTIN_PAPER_STYLES = {ps["name"]: ps for ps in (
    _preset("nature_cool", "soft_3d", "nature", "matte_editorial", "soft_studio",
            "#224662 #DE8142 #2A9D8F #6EC5DD #64748B"),
    _preset("science_crisp", "soft_3d", "science", "satin_balanced", "crisp_rim",
            "#103965 #B86D14 #0F92D2 #71C5CD #62667A"),
    _preset("am_vibrant", "realistic_3d", "advanced_materials", "glossy_lab", "crisp_rim",
            "#2449AB #E4603F #189575 #70C9DE #515565"),
    _preset("bio_pastel", "soft_3d", "editorial_card", "translucent_bio", "soft_studio",
            "#426C92 #B64672 #D7A55D #86CEE6 #302E43"),
    _preset("cover_dramatic", "cover", "minimal", "dramatic_cover", "high_contrast",
            "#14274B #F78938 #05A898 #5EBAF5 #635775"),
    _preset("editorial_vector", "scientific_2.5d", "editorial_card", "matte_editorial", "flat_even",
            "#2E4A66 #C47230 #188D85 #7DC6D6 #40424B"),
)}


def validate_controls(spec):
    for key, choices in (("finish", FINISH_PRESETS), ("lighting", LIGHTING_MOODS)):
        if key in spec and (not isinstance(spec[key], str) or spec[key] not in choices):
            raise ValueError(f"Invalid {key}: {spec[key]!r}")


def validate_paper_style(ps):
    allowed(ps, "schema_version name style journal_style finish lighting palette card_bg card_border source_ref")
    if not ps or ps.get("schema_version", "1.0") != "1.0":
        raise ValueError("Expected paper_style schema_version '1.0'")
    validate_controls(ps)
    for key, choices in (("style", STYLE_PRESETS), ("journal_style", JOURNAL_STYLES)):
        if key in ps and (not isinstance(ps[key], str) or ps[key] not in choices):
            raise ValueError(f"Invalid paper_style {key}" + choice_hint(key, ps[key], choices))
    palette = ps.get("palette", {})
    allowed(palette, " ".join(ROLES))
    for value in palette.values():
        color(value)
    for key in ("card_bg", "card_border"):
        if key in ps:
            color(ps[key])
    source = ps.get("source_ref", {})
    allowed(source, "image source_name cvd_safe min_deuteranopia_delta_e min_protanopia_delta_e cvd_warning")
    for obj, key in ((ps, "name"), (source, "image"), (source, "source_name"), (source, "cvd_warning")):
        if key in obj and (not isinstance(obj[key], str) or not obj[key].strip()):
            raise ValueError(f"Invalid {key}")
    if source.get("cvd_safe") is not None and type(source["cvd_safe"]) is not bool:
        raise ValueError("Invalid source_ref.cvd_safe")
    for key in ("min_deuteranopia_delta_e", "min_protanopia_delta_e"):
        value = source.get(key)
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
            raise ValueError(f"Invalid source_ref.{key}")
    return copy.deepcopy(ps)


def load_paper_style(ref, spec_path=None):
    if isinstance(ref, dict):
        return validate_paper_style(ref)
    if isinstance(ref, str) and ref in BUILTIN_PAPER_STYLES:
        return copy.deepcopy(BUILTIN_PAPER_STYLES[ref])
    if not isinstance(ref, (str, Path)):
        raise ValueError("Expected a paper_style name, file or mapping" + choice_hint("paper_style", ref, BUILTIN_PAPER_STYLES))
    suffixes = (".yaml", ".yml", ".json")
    if spec_path is None:
        from sci_fig.ir.validator import _RESTRICTED_DATA_ROOT
        if _RESTRICTED_DATA_ROOT.get() is not None:
            spec_path = Path.cwd()/"cli.yaml"
    if spec_path is not None:
        try:
            path = resolve_spec_path(str(ref), spec_path, allowed_suffixes=suffixes, kind="paper_style")
        except ValueError as exc:
            if str(exc).startswith(("SPEC_PATH_NOT_FOUND:", "SPEC_PATH_INVALID_SUFFIX:")):
                raise ValueError(str(exc) + choice_hint("paper_style", ref, BUILTIN_PAPER_STYLES)) from exc
            raise
    else:
        path = Path(ref)
        if path.suffix.lower() not in suffixes or not path.is_file():
            raise ValueError(f"Unknown paper_style or invalid YAML/JSON file: {ref}" + choice_hint("paper_style", ref, BUILTIN_PAPER_STYLES))
    try:
        return validate_paper_style(load_spec_document(path))
    except (yaml.YAMLError, TypeError) as exc:
        raise ValueError(f"Invalid paper_style: {path.name}") from exc


def embed_paper_style(spec, path, override=None):
    """Only an explicit CLI argument may refer to a file outside the source tree."""
    if override is not None:
        spec["paper_style"] = load_paper_style(override)
    elif "paper_style" in spec:
        spec["paper_style"] = load_paper_style(spec["paper_style"], path)


COLOR_FIELDS = {
    "beaker": {"liquid_color": "medium"},
    "tube_furnace": {"body_color": "primary", "sample_color": "secondary"},
    "core_shell_particle": {"core.color": "secondary", "shell.color": "primary"},
    "nanosheet": {"color": "primary", "metal_color": "accent"},
    "porous_sphere": {"color": "secondary"},
    "crystal": {"cation_color": "primary", "anion_color": "accent"},
    "interface": {"electrode_color": "primary", "film_color": "accent", "grain_color": "secondary",
                  "liquid_color": "medium", "ion_color": "secondary"},
    "nanocarrier": {"shell.color": "primary", "cargo_color": "secondary", "ligand_color": "accent"},
    "cell_membrane": {"head_color": "secondary", "tail_color": "neutral"},
    "separation_membrane": {"liquid_color": "medium"},
    "nanorod_array": {"color": "primary", "base_color": "neutral"},
    "catalytic_cycle": {"metal_color": "accent", "accent_color": "accent",
                        "nitrogen_color": "primary", "carbon_color": "neutral",
                        "arc_color": "neutral"},
    "molecule": {"color_key": "primary"},
}


def _defaults(obj, ps, keys):
    for key in keys:
        if key in ps:
            obj.setdefault(key, ps[key])


def apply_paper_style_to_asset(spec, ps):
    spec = copy.deepcopy(spec)
    if spec.get("model") == "plot_svg":
        return spec
    _defaults(spec, ps, ("style", "finish", "lighting"))
    model = spec["model"]
    palette = ps.get("palette", {})
    journal_palette = JOURNAL_2D_PALETTES.get(ps.get("journal_style"), {}) if model == "schematic_scene" else {}
    if not (palette or journal_palette):
        return spec
    if (model == "crystal" and "element_colors" in spec) or (model == "nanosheet" and "alt_color" in spec):
        return spec
    for key, role in COLOR_FIELDS.get(model, {}).items():
        if role in palette:
            parent, sep, field = key.partition(".")
            target = spec.setdefault(parent, {}) if sep else spec
            if not isinstance(target, dict):
                raise ValueError(f"Expected a mapping for {parent}")
            target.setdefault(field if sep else key, palette[role])
    if model == "separation_membrane":
        if spec.get("layers") is None:
            spec["layers"] = [{"id": "support", "thickness": .28}, {"id": "active", "thickness": .12}]
        layers = spec["layers"]
        if not isinstance(layers, list) or not all(isinstance(layer, dict) for layer in layers):
            raise ValueError("Expected a list of layer mappings")
        roles = ("neutral", "primary") if len(layers) == 2 else ("neutral", "primary", "secondary", "accent")
        for index, layer in enumerate(layers):
            role = roles[index % len(roles)]
            if "color" not in layer and role in palette:
                layer["color"] = palette[role]
    if model == "band_diagram":
        if spec.get("layers") is None:
            spec["layers"] = [{"name": "ETL", "cb": 1.1, "vb": -1.7},
                              {"name": "Perovskite", "cb": .4, "vb": -1.2},
                              {"name": "HTL", "cb": -.1, "vb": -1.8}]
        layers = spec["layers"]
        if not isinstance(layers, list) or not all(isinstance(layer, dict) for layer in layers):
            raise ValueError("Expected a list of layer mappings")
        roles = ("primary", "secondary", "neutral")
        for index, layer in enumerate(layers):
            if "color" not in layer:
                role = "accent" if layer.get("highlight") else roles[index % len(roles)]
                if role in palette:
                    layer["color"] = palette[role]
    if model == "energy_diagram":
        if spec.get("pathways") is None:
            spec["pathways"] = [{"label": "Pathway", "values": [0, 1.2, -.4]}]
        pathways = spec["pathways"]
        if not isinstance(pathways, list) or not all(isinstance(pathway, dict) for pathway in pathways):
            raise ValueError("Expected a list of pathway mappings")
        roles = ("primary", "neutral", "accent", "secondary")
        for index, pathway in enumerate(pathways):
            if "color" not in pathway and roles[index % len(roles)] in palette:
                pathway["color"] = palette[roles[index % len(roles)]]
    if model == "crystal" and isinstance(spec.get("polyhedra"), dict) and "element_colors" not in spec and "medium" in palette:
        spec["polyhedra"].setdefault("color", palette["medium"])
    if model == "layered_device":
        if "layers" not in spec:
            for key, role in (("electrode_color", "primary"), ("film_color", "accent")):
                if role in palette:
                    spec.setdefault(key, palette[role])
        else:
            if not isinstance(spec["layers"], list) or not all(isinstance(x, dict) for x in spec["layers"]):
                raise ValueError("Expected a list of layer mappings")
            for i, layer in enumerate(spec["layers"]):
                role = ("primary", "secondary", "neutral")[i % 3]
                if role in palette:
                    layer.setdefault("color", palette[role])
        if isinstance(spec.get("scatter"), dict) and "accent" in palette:
            spec["scatter"].setdefault("color", palette["accent"])
    if model == "molecule":
        # Keep atom-specific hues deterministic while allowing a paper style
        # to supply the semantic defaults for omitted element colors.
        ekeys = spec.setdefault("element_color_keys", {})
        for element, role in (("C", "neutral"), ("N", "primary"), ("O", "accent"), ("S", "secondary"), ("P", "secondary"), ("H", "neutral")):
            if element not in ekeys and role in palette:
                ekeys[element] = palette[role]
    if model == "schematic_scene":
        item_roles = {
            "electrode_plate": "primary", "substrate_block": "neutral",
            "membrane_strip": "secondary", "photon_wave": "accent",
            "thermal_waves": "accent", "electron_arrow": "primary",
            "electric_field": "primary", "curved_flow": "secondary",
            "bracket": "neutral", "ion_badge": "accent", "callout_pill": "secondary",
            "molecule_inline": "neutral", "vessel_2d": "secondary",
            "nanoparticle_2d": "primary", "energy_level_mini": "accent",
            "text_callout": "neutral", "reaction_profile_mini": "accent", "transfer_arc": "secondary",
            "fade_band": "primary", "soft_cluster": "secondary", "atomic_slab": "secondary",
            "circular_loupe": "neutral", "voronoi_mosaic": "primary", "solvation_cluster": "primary",
            "titled_frame": "primary", "tensor_grid": "primary", "pipeline_module": "primary",
            "bullet_summary": "neutral", "divider_line": "neutral", "legend_bar": "neutral",
        }
        composite_roles = {
            "tube_furnace_2d": ("neutral", "primary"),
            "electrochemical_cell_2d": ("primary", "secondary"),
            "layered_device_2d": ("primary", "secondary"),
            "porous_membrane_2d": ("secondary", "primary"),
            "core_shell_cutaway_2d": ("primary", "secondary"),
            "microfluidic_chip_2d": ("primary", "secondary"),
        }
        editorial_kinds = {
            "fade_band", "soft_cluster", "atomic_slab", "circular_loupe", "voronoi_mosaic",
            "solvation_cluster", "titled_frame", "tensor_grid", "pipeline_module",
            "bullet_summary", "divider_line", "legend_bar",
        }
        items = spec.get("items", [])
        for item in items if isinstance(items, list) else ():
            if isinstance(item, dict):
                kind = item.get("kind")
                if isinstance(kind, str):
                    role, end_role = composite_roles.get(kind, (item_roles.get(kind, "neutral"), None))
                    inks = {**journal_palette, **palette} if (end_role or kind in editorial_kinds) else palette
                    if role in inks:
                        item.setdefault("color", inks[role])
                    if end_role:
                        if end_role in inks:
                            item.setdefault("end_color", inks[end_role])
                        if "accent" in inks:
                            item.setdefault("accent_color", inks["accent"])
                    if kind in ("vessel_2d", "electrochemical_cell_2d") and "medium" in inks:
                        item.setdefault("liquid_color", inks["medium"])
    return spec


def apply_paper_style_to_flow(flow, ps, *, inline=True):
    flow = copy.deepcopy(flow)
    flow.setdefault("paper_style", copy.deepcopy(ps))
    _defaults(flow, ps, ("style", "journal_style", "finish", "lighting", "card_bg", "card_border"))
    if not inline:
        return flow
    for step in flow["steps"]:
        if isinstance(step["asset"], dict) and "paper_style" not in step["asset"]:
            _defaults(step["asset"], flow, ("finish", "lighting"))
            step["asset"] = apply_paper_style_to_asset(step["asset"], ps)
    return flow


def reference_brief_to_paper_style(brief, *, name=None, style=None, journal_style=None):
    items = brief.get("dominant_palette", brief.get("palette", []))
    colors = [color(item["hex"] if isinstance(item, dict) else item) for item in items]
    sat = [colorsys.rgb_to_hsv(*bytes.fromhex(c[1:]))[1] for c in colors]
    saturation = sum(sat)/max(1, len(sat))
    background = brief.get("background", {})
    luminance = background.get("luminance", relative_luminance(background.get("hex", "#FFFFFF")))
    edges = brief.get("visual_rhythm", {}).get("edge_density", brief.get("edge_density", 0))
    if luminance < .30:
        base = "cover_dramatic"
    elif edges < .08:
        base = "editorial_vector"
    elif saturation > .58:
        base = "am_vibrant"
    else:
        base = "bio_pastel" if saturation < .28 else "nature_cool"
    ps = load_paper_style(base)
    image = brief.get("source_name", "reference")
    ps["name"] = name if name is not None else Path(image).stem
    if style is not None:
        ps["style"] = style
    if journal_style is not None:
        ps["journal_style"] = journal_style
    ps["palette"].update(zip(ROLES, colors))
    check = brief.get("palette_cvd_check", brief)
    source = dict(image=image, source_name=image, cvd_safe=check.get("cvd_safe_recommended", check.get("cvd_safe")))
    for key in ("min_deuteranopia_delta_e", "min_protanopia_delta_e"):
        source[key] = check.get(key)
    if source["cvd_safe"] is False:
        source["cvd_warning"] = "Some colors overlap under simulated color blindness. Adjust them or use a built-in palette."
    ps["source_ref"] = source
    return validate_paper_style(ps)


def save_paper_style(path, ps):
    if path.suffix.lower() not in (".yaml", ".yml"):
        raise ValueError("Use a .yaml or .yml file for the paper style")
    text = yaml.safe_dump(validate_paper_style(ps), sort_keys=False, allow_unicode=True)
    atomic_write_text(path, "# Edit the colors or lighting, then reuse this file with --paper-style.\n" + text)
