"""Strict Figure IR v1 validator (non-bypassable scientific integrity & geometric invariants).

Closes every Phase 0 review finding:
- additionalProperties: false via schema_v1.json
- Non-bypassable hard guard flags + min_font_pt >= 6.0 floor
- data_derived requires existing scientific data file within allowed extensions, no '..' traversal,
  and verified SHA-256 checksum when declared (recommended/required for strict reproducibility)
- Monotonic evidence hierarchy (data_derived > schematic > hypothetical) across entities, nodes, relations
- Expanded whole-word overclaim detector across ALL hypothetical entities, relations, and rendered texts
- Validates scene_group ref_id, connector relation_id, square camera resolution, and Z-up camera.up parity
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import jsonschema

from sci_fig._optional_deps import MissingOptionalDependencyError
from sci_fig.backends.blender_native import (
    NATIVE_BLENDER_GENERATORS, is_native_blender_node, validate_native_blender_node,
)
from sci_fig.backends.external_svg import ExternalSvgError, load_external_svg

from sci_fig.backends.generator_constraints import (
    crystal_atom_count_errors,
    generator_param_errors,
)
from sci_fig.backends.lookdev import validate_lookdev_and_lighting
from sci_fig.backends.molecule_adapter import (
    VALID_CHEMICAL_SYMBOLS,
    resolve_molecule_anchor_atom,
    resolve_molecule_graph,
)
from sci_fig.backends.surface_scatter import SCATTER_GENERATOR, scatter_target_errors
from sci_fig.compositor.chrome import resolve_node_style
from sci_fig.ir.ssot import (
    EVIDENCE_RANK,
    effective_group_evidence_tier,
    effective_node_evidence_tier,
)

SCHEMA_PATH = Path(__file__).resolve().parent / "schema_v1.json"
REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DERIVED_GENERATORS = frozenset({"crystal_cif", "external_svg", "external_image"})
PURE_VECTOR_2D_GENERATORS = frozenset({"interface_section", "band_alignment", "energy_profile", "catalytic_cycle", "molecule_2d", "schematic_scene", "external_svg"})


def is_image_group(group, obj_map):
    ids = group.get("member_object_ids", [])
    return len(ids) == 1 and obj_map.get(ids[0], {}).get("generator") == "external_image"


def is_vector_group(
    group: Dict[str, Any],
    obj_map: Dict[str, Dict[str, Any]],
    global_modality: Optional[str] = None,
) -> bool:
    """Single SSOT predicate: True if a scene_group renders natively as 2D vector (including inside hybrid_3d)."""
    if global_modality in ("vector_2d", "2.5d"):
        return True
    members = group.get("member_object_ids", [])
    if not members or not all(oid in obj_map for oid in members):
        return False
    return all(
        (obj_map[oid].get("generator") in PURE_VECTOR_2D_GENERATORS
         and not (obj_map[oid].get("generator") == "molecule_2d"
                  and obj_map[oid].get("preferred_geometry_backend") == "python_mesh"))
        or (obj_map[oid].get("preferred_render_backend") == "vector2d")
        for oid in members
    )
SUPPORTED_GENERATORS = frozenset(
    {
        *NATIVE_BLENDER_GENERATORS,
        "interface_section",
        "tube_furnace",
        "beaker_liquid",
        "core_shell_cutaway",
        "porous_sphere",
        "hierarchical_porous",
        "nanosheet_wrinkled",
        "particle_array",
        "molecule_2d",
        "schematic_scene",
        "substrate_slab",
        "sei_ring",
        "electrolyte_slab",
        "ion_cluster",
        "crystal_cif",
        "membrane_bilayer",
        "separation_membrane",
        "band_alignment",
        "energy_profile",
        "catalytic_cycle",
        "external_svg", "external_image", "external_mesh",
    }
)
_FORMULA_STOPWORDS = frozenset({"A", "I", "In", "At", "As", "No", "He", "Be", "Am", "Or", "So", "By", "To", "Of", "On", "Up"})
_ELEM_TOKEN_RE = re.compile(r"([A-Z][a-z]?)(\d*)")


def _extract_formula_elements(text: str) -> set[str]:
    """Deterministically extract IUPAC element symbols from chemical formula tokens in a label/formula."""
    if not isinstance(text, str) or not text.strip():
        return set()
    # Strip parenthetical notes like "(Fm-3m, 4.027 Å)" or "(proposed)"
    cleaned = re.sub(r"\([^)]*\)", " ", text)
    # Remove rich-text subscript/superscript markers and charge signs
    cleaned = re.sub(r"[_^*+·•]", "", cleaned)
    elems: set[str] = set()
    for raw_tok in re.split(r"[\s/@,;:\-]+", cleaned):
        tok = raw_tok.strip()
        if not tok or tok in _FORMULA_STOPWORDS:
            continue
        pos = 0
        tok_elems: List[str] = []
        has_digit = False
        valid = True
        while pos < len(tok):
            m = _ELEM_TOKEN_RE.match(tok, pos)
            if not m:
                valid = False
                break
            sym, digits = m.group(1), m.group(2)
            if sym not in VALID_CHEMICAL_SYMBOLS:
                valid = False
                break
            tok_elems.append(sym)
            if digits:
                has_digit = True
            pos = m.end()
        if not valid or not tok_elems:
            continue
        upper_count = sum(1 for ch in tok if ch.isupper())
        if has_digit or upper_count >= 2 or (len(tok_elems) == 1 and len(tok) <= 2):
            elems.update(tok_elems)
    return elems


def _is_pos_num(v: Any, allow_zero: bool = False) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    fv = float(v)
    if not math.isfinite(fv):
        return False
    return fv >= 0.0 if allow_zero else fv > 0.0


def _is_int_in_range(v: Any, lo: int, hi: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _validate_generator_params(
    oid: str,
    gen: str,
    params: Dict[str, Any],
    errors: List[str],
    ext_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> None:
    if isinstance(gen, str) and gen.startswith("ext:"):
        ext_id = gen[4:]
        if not ext_map or ext_id not in ext_map:
            errors.append(f"EXT_UNKNOWN node '{oid}' references undeclared extension '{ext_id}'")
        return
    if gen not in SUPPORTED_GENERATORS:
        errors.append(f"UNSUPPORTED_GENERATOR node '{oid}' uses unknown generator '{gen}'")
        return
    if gen in NATIVE_BLENDER_GENERATORS:
        return  # Validated with the complete node, including seed and modifiers.
    if gen == "crystal_cif":
        if "supercell" in params:
            sc_param = params["supercell"]
            if (
                not isinstance(sc_param, list)
                or len(sc_param) != 3
                or any(not _is_int_in_range(v, 1, 12) for v in sc_param)
            ):
                errors.append(
                    f"CRYSTAL_PARAM_INVALID crystal_cif node '{oid}' params.supercell={sc_param!r} "
                    f"must be 3 positive integers in [1, 12]"
                )
        return
    # All remaining generators share one constraint SSOT with the 3D/2D backends so a
    # parameter set accepted here can never render into silent geometric overlap.
    for msg in generator_param_errors(gen, params):
        errors.append(f"GENERATOR_PARAM_INVALID {gen} node '{oid}' {msg}")

ALLOWED_SCIENTIFIC_DATA_EXTS = {
    ".cif", ".pdb", ".mmcif", ".xyz", ".poscar", ".vasp",
    ".csv", ".tsv", ".json", ".vtk", ".vtu", ".nc", ".h5", ".hdf5",
}

_OVERCLAIM_RE = re.compile(
    r"\b("
    r"confirmed|confirms|proven|proves|validated|validates|"
    r"directly[\s\-]+verified|experimentally[\s\-]+verified|definitively[\s\-]+proved"
    r")\b",
    re.IGNORECASE,
)


_RESTRICTED_DATA_ROOT: contextvars.ContextVar[Optional[Path]] = contextvars.ContextVar(
    "_RESTRICTED_DATA_ROOT",
    default=None,
)


@contextlib.contextmanager
def restrict_data_file_root(workspace_root: Path) -> Iterator[None]:
    """Restrict `resolve_scientific_data_file` strictly inside `workspace_root` (disables REPO_ROOT fallback)."""
    token = _RESTRICTED_DATA_ROOT.set(workspace_root.resolve())
    try:
        yield
    finally:
        _RESTRICTED_DATA_ROOT.reset(token)


def resolve_scientific_data_file(data_file: str, base_dir: Optional[Path] = None) -> Optional[Path]:
    """Safely resolve a scientific data file inside allowed roots with allowed scientific extension."""
    if not isinstance(data_file, str) or not data_file.strip() or "\x00" in data_file:
        return None
    try:
        p = Path(data_file)
        if ".." in p.parts:
            return None
        if p.suffix.lower() not in ALLOWED_SCIENTIFIC_DATA_EXTS:
            return None

        return resolve_file_in_data_roots(p, base_dir)
    except (OSError, ValueError):
        return None


def resolve_file_in_data_roots(p: Path, base_dir: Optional[Path] = None) -> Optional[Path]:
    """Resolve a validated path under the roots shared by evidence and display assets."""
    try:
        restricted_root = _RESTRICTED_DATA_ROOT.get()
        if restricted_root is not None:
            rr = restricted_root.resolve()
            roots: List[Path] = []
            if base_dir is not None:
                bd = base_dir.resolve()
                if bd == rr or bd.is_relative_to(rr):
                    roots.append(bd)
            roots.append(rr)
            if p.is_absolute():
                resolved = p.resolve()
                if not (resolved == rr or resolved.is_relative_to(rr)):
                    return None
                for r in roots:
                    try:
                        resolved.relative_to(r)
                        return resolved if resolved.is_file() else None
                    except ValueError:
                        continue
                return None
            for r in roots:
                cand = (r / p).resolve()
                try:
                    cand.relative_to(rr)
                    cand.relative_to(r)
                except ValueError:
                    continue
                if cand.is_file():
                    return cand
            return None

        roots = ([base_dir.resolve()] if base_dir is not None else []) + [REPO_ROOT.resolve()]
        if p.is_absolute():
            resolved = p.resolve()
            for r in roots:
                try:
                    resolved.relative_to(r)
                    return resolved if resolved.is_file() else None
                except ValueError:
                    continue
            return None
        for r in roots:
            cand = (r / p).resolve()
            try:
                cand.relative_to(r)
            except ValueError:
                continue
            if cand.is_file():
                return cand
    except (OSError, RuntimeError, ValueError):
        return None
    return None


MAX_IR_NESTING_DEPTH = 64


def _scan_non_finite_numbers(root: Any, errors: List[str]) -> None:
    """Iteratively reject gigantic integers (float OverflowError), NaN/Inf, and excessive JSON nesting
    depth (> 64) anywhere in Figure IR so neither validator nor copy.deepcopy can ever hit RecursionError."""
    stack: List[tuple[int, str, Any]] = [(0, "", root)]
    while stack:
        depth, path, obj = stack.pop()
        if depth > MAX_IR_NESTING_DEPTH:
            errors.append(f"SCHEMA {path}: JSON nesting depth exceeds maximum allowed ({MAX_IR_NESTING_DEPTH})")
            continue
        if isinstance(obj, bool) or obj is None:
            continue
        if isinstance(obj, (int, float)):
            try:
                f = float(obj)
                if not math.isfinite(f):
                    errors.append(f"SCHEMA {path}: non-finite number {obj!r}")
            except (OverflowError, ValueError):
                errors.append(f"SCHEMA {path}: numeric value overflows IEEE-754 float64")
            continue
        if isinstance(obj, dict):
            for k, v in obj.items():
                stack.append((depth + 1, f"{path}.{k}" if path else str(k), v))
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                stack.append((depth + 1, f"{path}[{idx}]", item))


def validate_ir_v1(
    ir: Dict[str, Any],
    base_dir: Optional[Path] = None,
    *,
    is_effective: bool = False,
) -> List[str]:
    """Validate Figure IR v1 payload. Returns list of error strings (empty == PASS)."""
    errors: List[str] = []
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    for err in sorted(validator.iter_errors(ir), key=lambda e: list(e.path)):
        code = "OVERLAY_INVALID" if "projected_overlays" in err.path else "SCHEMA"
        errors.append(f"{code} {list(err.path)}: {err.message}")
    _scan_non_finite_numbers(ir, errors)
    if errors:
        return errors

    # Non-bypassable hard scientific & legibility guards
    hard = ir.get("constraints", {}).get("hard", {})
    for mandatory_flag in ("require_evidence_tagging", "forbid_hypothetical_overclaim", "forbid_text_overlap"):
        if hard.get(mandatory_flag) is False:
            errors.append(f"GUARD_BYPASS constraints.hard.{mandatory_flag} cannot be disabled")
    min_font = hard.get("min_font_pt", 7.0)
    if not isinstance(min_font, (int, float)) or float(min_font) < 6.0:
        errors.append(f"GUARD_BYPASS constraints.hard.min_font_pt={min_font} cannot be lowered below 6.0 pt")

    entity_map = {e["id"]: e for e in ir.get("scientific_entities", [])}
    evidence_map = {e["id"]: e for e in ir.get("evidence", [])}

    verified_raw_evidence = set()
    image_entities = {o["entity_id"] for o in ir["geometry_nodes"] if o["generator"] == "external_image"}
    # 1. Entity <-> Evidence integrity + SHA-256 binding for data_derived
    for ent in ir.get("scientific_entities", []):
        eid = ent["id"]
        etier = ent["evidence_type"]
        ev_ref = ent.get("evidence_ref")
        if etier == "data_derived" and not ev_ref:
            errors.append(f"EVIDENCE data_derived entity '{eid}' MUST specify evidence_ref")
        if ev_ref:
            if ev_ref not in evidence_map:
                errors.append(f"EVIDENCE entity '{eid}' references unknown evidence '{ev_ref}'")
            else:
                ev = evidence_map[ev_ref]
                if ev["tier"] != etier:
                    errors.append(f"EVIDENCE mismatch for '{eid}': entity={etier} vs evidence={ev['tier']}")
                if etier == "data_derived":
                    df = ev.get("data_file")
                    if not df:
                        errors.append(f"EVIDENCE data_derived '{ev_ref}' MUST specify data_file")
                    else:
                        if eid in image_entities:
                            from sci_fig.backends.open_assets import IMAGE_TYPES, resolve_asset
                            try:
                                resolved = resolve_asset(base_dir, df, IMAGE_TYPES)
                            except (OSError, ValueError):
                                resolved = None
                        else:
                            resolved = resolve_scientific_data_file(df, base_dir=base_dir)
                        if resolved is None:
                            errors.append(
                                f"EVIDENCE data_file invalid, outside workspace, disallowed extension, or missing for '{ev_ref}': {df}"
                            )
                        else:
                            expected_sha = ev.get("sha256")
                            if not expected_sha:
                                errors.append(f"EVIDENCE data_derived '{ev_ref}' MUST specify sha256 checksum for data_file")
                            else:
                                try:
                                    actual_sha = hashlib.sha256(resolved.read_bytes()).hexdigest()
                                except OSError:
                                    errors.append(f"EVIDENCE could not read data_file for '{ev_ref}'")
                                    continue
                                if not actual_sha.lower().startswith(expected_sha.lower()):
                                    errors.append(
                                        f"EVIDENCE_HASH_MISMATCH '{ev_ref}': expected prefix {expected_sha}, got {actual_sha[:16]}"
                                    )
                                elif ev["tier"] == "data_derived" and ev["source"].strip():
                                    verified_raw_evidence.add(ev_ref)

    # 1b. v1.0.0 vs v1.1.0 version gate + extensions registry + lookdev validation
    ir_ver = ir.get("ir_version", "1.0.0")
    if ir_ver == "1.0.0":
        if "projected_overlays" in ir["layout"]:
            errors.append("VERSION_FEATURE_GATE layout.projected_overlays requires ir_version '1.1.0'")
        if "style_profile" in ir.get("meta", {}):
            errors.append("VERSION_FEATURE_GATE meta.style_profile requires ir_version '1.1.0'")
        if "font_family" in ir.get("meta", {}):
            errors.append("VERSION_FEATURE_GATE meta.font_family requires ir_version '1.1.0'")
        if "cjk_font_family" in ir.get("meta", {}):
            errors.append("VERSION_FEATURE_GATE meta.cjk_font_family requires ir_version '1.1.0'")
        if "modality_overrides" in ir.get("layout", {}):
            errors.append("VERSION_FEATURE_GATE layout.modality_overrides requires ir_version '1.1.0'")
        if "extensions" in ir:
            errors.append("VERSION_FEATURE_GATE extensions[] requires ir_version '1.1.0'")
        for n in ir.get("layout", {}).get("nodes", []):
            if "style" in n or "parent_id" in n:
                errors.append(f"VERSION_FEATURE_GATE layout node '{n.get('node_id')}' style/parent_id requires ir_version '1.1.0'")
        for c in ir.get("layout", {}).get("connectors", []):
            if "zoom_box_uv" in c or c.get("style") in ("elbow_arrow", "curved_arrow", "zoom_inset", "reversible_arrow"):
                errors.append(f"VERSION_FEATURE_GATE connector '{c.get('connector_id')}' v1.1 style/zoom_box_uv requires ir_version '1.1.0'")

    lookdev = ir["visual_direction"].get("lookdev")
    errors.extend(validate_lookdev_and_lighting(lookdev, None, "visual_direction.lookdev"))
    slots = lookdev.get("materials") if isinstance(lookdev, dict) else None
    if ir_ver == "1.0.0" and isinstance(slots, dict) and any(
        isinstance(slot, dict) and "preset" in slot for slot in slots.values()
    ):
        errors.append("VERSION_FEATURE_GATE lookdev material presets require ir_version '1.1.0'")

    if ir["layout"].get("overlays") and ir_ver != "1.1.0":
        errors.append("VERSION_FEATURE_GATE overlays require ir_version 1.1.0")
    overlay_ids = {n["node_id"] for n in ir["layout"]["nodes"]}
    for n in ir["layout"]["nodes"]:
        overlay_ids.update(prefix+n["node_id"] for prefix in ("image_", "label_", "panel_", "clip_image_"))
    canvas = ir["meta"]["canvas_mm"]
    scene_ids = {n["node_id"] for n in ir["layout"]["nodes"] if n["kind"]=="scene_group"}
    for item in ir["layout"].get("overlays", []):
        bindings = item.get("bindings",{})
        keys = {"elbow_callout":{"target","end","elbow"}, "arrow":{"from","to"},
                "divider":{"from","to"}, "zoom_connector":set()}.get(item["type"],{"pos"})
        if bindings.keys() - keys:
            errors.append(f"OVERLAY_INVALID {item['id']} unexpected anchor fields")
        refs = [b["ref"] for b in bindings.values()]
        if "source_uv" in item:
            a,b,c,d = item["source_uv"]["uv"]
            if item["type"]!="zoom_connector" or a>=c or b>=d:
                errors.append("OVERLAY_INVALID invalid selection bounds")
            refs.append(item["source_uv"]["ref"])
        if "to_ref" in item:
            refs.append(item["to_ref"])
        for ref in refs:
            if ref not in scene_ids:
                errors.append(f"OVERLAY_INVALID unknown layer ref {ref!r}")
        ids = {item["id"]}
        if item["type"] != "text" and (item.get("text") or item.get("label")):
            ids.add(item["id"]+"_text")
        if item.get("bg_color") or item.get("border_color"):
            ids.add(item["id"]+"_bg")
        if ids & overlay_ids:
            errors.append("DUPLICATE_ID repeated canvas overlay")
        overlay_ids.update(ids)
        for axis, dim, size in (("x", "width", "w"), ("y", "height", "h")):
            v = item[axis+"_mm"]
            if not (0 <= v <= canvas[dim] and 0 <= item.get(axis+"2_mm", v+(item.get(size+"_mm", 0) if item["type"] in ("box","colorbar","zoom_connector") else 0)) <= canvas[dim]):
                errors.append(f"OVERLAY_INVALID {item['id']} outside canvas")
        if item["type"] == "ring" and any(
                item.get("r"+axis+"_mm", 0) > min(item[axis+"_mm"], canvas[dim]-item[axis+"_mm"])
                for axis, dim in (("x", "width"), ("y", "height"))):
            errors.append(f"OVERLAY_INVALID {item['id']} ring outside canvas")
        if item["type"] == "arrow" and item.get("bend_mm") is not None and not math.isfinite(float(item["bend_mm"])):
            errors.append(f"OVERLAY_INVALID {item['id']} bend_mm must be finite")
        if item["type"] == "arrow":
            from sci_fig.compositor.open_canvas import box_outside_canvas_exact, tbar_cap_bounds
            if any(box_outside_canvas_exact(cap_bb, canvas["width"], canvas["height"]) for cap_bb in tbar_cap_bounds(item)):
                errors.append(f"OVERLAY_INVALID {item['id']} outside canvas")
        if item["type"] == "ring" and (item.get("rx_mm", 0) <= 0 or item.get("ry_mm", 0) <= 0):
            errors.append(f"OVERLAY_INVALID {item['id']} ring radii must be positive")
        if item["type"] == "scale_bar" and item.get("y2_mm") != item["y_mm"]:
            errors.append(f"OVERLAY_INVALID {item['id']} scale_bar must be horizontal")
        if item["type"] == "scale_bar" and (item.get("x2_mm", 0) <= item.get("x_mm", 0)):
            errors.append(f"OVERLAY_INVALID {item['id']} scale_bar length must be positive")
    ext_map: Dict[str, Dict[str, Any]] = {}
    for ext in ir.get("extensions", []):
        eid = ext["ext_id"]
        if eid in ext_map:
            errors.append(f"EXT_DUPLICATE_ID duplicate extension ext_id '{eid}'")
            continue
        ext_map[eid] = ext
        entry_p = Path(ext["entry"])
        if entry_p.is_absolute() or ".." in entry_p.parts or entry_p.suffix.lower() not in (".py", ".sculta"):
            errors.append(f"EXT_UNSAFE_PATH extension '{eid}' entry '{ext['entry']}' must be a safe relative .py or .sculta path")
        if ext["evidence_type"] == "data_derived":
            ev_ref = ext.get("evidence_ref")
            ev = evidence_map.get(ev_ref, {}) if ev_ref else {}
            if not ev_ref or ev.get("tier") != "data_derived" or not ev.get("data_file") or not ev.get("sha256"):
                errors.append(
                    f"EXT_EVIDENCE_INVALID data_derived extension '{eid}' requires a data_derived evidence_ref with data_file + sha256"
                )
        bbox = ext.get("declared_bbox")
        if bbox is not None and (bbox[0] >= bbox[3] or bbox[1] >= bbox[4] or bbox[2] >= bbox[5]):
            errors.append(f"EXT_BBOX_INVALID extension '{eid}' declared_bbox min must be < max on every axis")

    # 2. Geometry node <-> Entity monotonic evidence tier check + generator params + scientific structure/label parity
    obj_map: Dict[str, Dict[str, Any]] = {}
    node_expected_elements: Dict[str, set[str]] = {}
    raw_overrides = ir.get("edit_state", {}).get("user_overrides", {}) if not is_effective else {}
    if not isinstance(raw_overrides, dict):
        raw_overrides = {}
    seen_editable_ids: Dict[str, str] = {}

    def _claim_editable_id(eid_val: str, namespace: str) -> None:
        if eid_val in seen_editable_ids:
            errors.append(
                f"DUPLICATE_ID editable ID '{eid_val}' collides between {seen_editable_ids[eid_val]} and {namespace}"
            )
        else:
            seen_editable_ids[eid_val] = namespace

    for node in ir.get("geometry_nodes", []):
        oid = node["object_id"]
        _claim_editable_id(oid, "geometry_nodes")
        obj_map[oid] = node
        params = node.get("params", {})
        _validate_generator_params(oid, node["generator"], params, errors, ext_map=ext_map)
        scatter = node["generator"] == SCATTER_GENERATOR
        has_polyhedra = node["generator"] == "crystal_cif" and "polyhedra" in params
        if scatter or has_polyhedra:
            if ir.get("visual_direction", {}).get("modality") in ("vector_2d", "2.5d") or (
                node.get("preferred_render_backend", "auto") not in ("auto", "blender")
            ):
                errors.append(f"BACKEND_UNSUPPORTED_FEATURE node '{oid}' requires Blender Cycles")
        if scatter and isinstance(params.get("color_key"), str) and params["color_key"] not in ir["visual_direction"]["color_semantics"]:
            errors.append(f"NATIVE_INVALID node '{oid}' unknown scatter color_key {params['color_key']!r}")
        if has_polyhedra:
            from sci_fig.backends.crystal_layout import compute_coordination_polyhedra, polyhedra_param_errors

            poly_errors = polyhedra_param_errors(params)
            errors.extend(poly_errors)
            if ir_ver != "1.1.0":
                errors.append(f"VERSION_FEATURE_GATE crystal polyhedra on node '{oid}' require ir_version '1.1.0'")
            if not poly_errors and params["polyhedra"]["color_key"] not in ir["visual_direction"]["color_semantics"]:
                errors.append(f"CRYSTAL_POLYHEDRA_INVALID node '{oid}' references unknown color_key")
        if node["generator"] in ("external_image", "external_mesh"):
            from sci_fig.backends.open_assets import read_asset
            kind = node["generator"].split("_")[1]
            if ir_ver != "1.1.0":
                errors.append(f"VERSION_FEATURE_GATE external_{kind} requires ir_version '1.1.0'")
            try:
                _, raw, _, _, _ = read_asset(kind, params, base_dir)
                if kind == "image":
                    crop = params.get("crop_uv")
                    if crop is not None and (len(crop) != 4 or not (0 <= crop[0] < crop[2] <= 1 and 0 <= crop[1] < crop[3] <= 1)):
                        errors.append(f"CROP_INVALID external_image '{oid}' crop_uv must satisfy 0<=u0<u1<=1 and 0<=v0<v1<=1")
                    entity = entity_map.get(node["entity_id"], {})
                    evidence = evidence_map.get(entity.get("evidence_ref"), {})
                    if "data_derived" in (node["evidence_type"], entity.get("evidence_type"), evidence.get("tier")):
                        if params.get("source_kind") not in ("photo", "microscope"):
                            errors.append(f"EVIDENCE external_image '{oid}' cannot claim data_derived")
                        if (entity.get("evidence_ref") not in verified_raw_evidence
                                or not hashlib.sha256(raw).hexdigest().startswith(evidence.get("sha256", "").lower())):
                            errors.append(f"EVIDENCE external_image '{oid}' must match verified image data")
                        from sci_fig.backends.image_prep import data_derived_mutation_error
                        mut_err = data_derived_mutation_error(params, "data_derived", node_id=oid)
                        if mut_err is not None:
                            errors.append(mut_err)
                elif (ir["visual_direction"]["modality"] in ("vector_2d", "2.5d")
                      or node.get("preferred_render_backend") == "vector2d"):
                    errors.append("BACKEND_UNSUPPORTED_FEATURE external_mesh requires 3D")
            except (ValueError, OSError, MissingOptionalDependencyError) as exc:
                errors.append(f"EXTERNAL_ASSET_INVALID '{oid}': {exc}")
        if node["generator"] == "external_svg":
            if ir_ver != "1.1.0":
                errors.append(f"VERSION_FEATURE_GATE external_svg node '{oid}' requires ir_version '1.1.0'")
            if node.get("preferred_render_backend", "auto") not in ("auto", "vector2d"):
                errors.append(f"BACKEND_UNSUPPORTED_FEATURE external_svg node '{oid}' requires vector2d")
            try:
                load_external_svg(params, base_dir)
            except ExternalSvgError as exc:
                errors.append(str(exc))
        if is_native_blender_node(node) or node.keys() & {"material_preset", "material_overrides", "modifiers"}:
            if ir_ver == "1.0.0":
                errors.append(f"VERSION_FEATURE_GATE node '{oid}' Blender features require ir_version '1.1.0'")
            errors.extend(validate_native_blender_node(node, f"node '{oid}'"))
            if is_native_blender_node(node) and isinstance(params.get("layers"), list):
                for layer in params["layers"]:
                    for field in ("color_key", "matrix_color_key"):
                        key = layer.get(field) if isinstance(layer, dict) else None
                        if isinstance(key, str) and key not in ir["visual_direction"]["color_semantics"]:
                            errors.append(f"NATIVE_INVALID node '{oid}' unknown {field} {key!r}")
        ent = entity_map.get(node["entity_id"])
        if ent is None:
            errors.append(f"ENTITY geometry node '{oid}' references unknown entity '{node['entity_id']}'")
        else:
            if EVIDENCE_RANK[node["evidence_type"]] > EVIDENCE_RANK[ent["evidence_type"]]:
                errors.append(
                    f"EVIDENCE_UPGRADE node '{oid}' claims '{node['evidence_type']}' > entity '{ent['id']}' ('{ent['evidence_type']}')"
                )
            is_ext_gen = isinstance(node["generator"], str) and node["generator"].startswith("ext:")
            if is_ext_gen:
                ext_obj = ext_map.get(node["generator"][4:])
                if ext_obj is not None and EVIDENCE_RANK[node["evidence_type"]] > EVIDENCE_RANK[ext_obj["evidence_type"]]:
                    errors.append(
                        f"EVIDENCE_UPGRADE node '{oid}' claims '{node['evidence_type']}' > extension '{ext_obj['ext_id']}' ('{ext_obj['evidence_type']}')"
                    )
            if (node["evidence_type"] == "data_derived" or ent["evidence_type"] == "data_derived") and (
                node["generator"] not in DATA_DERIVED_GENERATORS
                and not (is_ext_gen and (ext_map.get(node["generator"][4:], {}).get("evidence_type") == "data_derived"))
            ):
                errors.append(
                    f"EVIDENCE_GENERATOR_MISMATCH node '{oid}' uses procedural generator '{node['generator']}' "
                    f"which does not consume evidence.data_file; cannot bind to data_derived evidence/entity '{ent['id']}'"
                )
            if node["generator"] == "external_svg" and "data_derived" in (
                node["evidence_type"], ent["evidence_type"],
            ) and ent.get("evidence_ref") not in verified_raw_evidence:
                errors.append(f"EVIDENCE_SVG_CANNOT_UPGRADE_DATA_DERIVED node '{oid}' requires verified raw scientific evidence")
            if node["generator"] == "crystal_cif":
                if "data_file" in params:
                    errors.append(
                        f"BYPASS_FORBIDDEN crystal_cif node '{oid}' must not set params.data_file; "
                        f"bind data_file + sha256 strictly via evidence_ref"
                    )
                if ent["evidence_type"] != "data_derived" or not ent.get("evidence_ref"):
                    errors.append(
                        f"EVIDENCE crystal_cif node '{oid}' requires a data_derived entity with verified evidence_ref"
                    )
                else:
                    ev = evidence_map.get(ent["evidence_ref"], {})
                    cif_path = resolve_scientific_data_file(ev.get("data_file", ""), base_dir=base_dir) if ev.get("data_file") else None
                    if cif_path is not None:
                        try:
                            from sci_fig._optional_deps import require_optional

                            ase_read = require_optional(
                                "ase.io",
                                extra="crystal",
                                feature="CIF crystal structure validation (crystal_cif)",
                            ).read

                            cif_atoms = ase_read(str(cif_path))
                            sc_errors = crystal_atom_count_errors(
                                len(cif_atoms), params.get("supercell", [2, 2, 2])
                            )
                            for sc_msg in sc_errors:
                                errors.append(f"CRYSTAL_TOO_LARGE crystal_cif node '{oid}' {sc_msg}")
                            if has_polyhedra and not poly_errors and not sc_errors:
                                try:
                                    sc_atoms = cif_atoms.repeat(params.get("supercell", [2, 2, 2]))
                                    compute_coordination_polyhedra(sc_atoms, params["polyhedra"], (0., 0., 0.), 1.0)
                                except ValueError as exc:
                                    errors.append(str(exc))
                            cif_elems = set(cif_atoms.get_chemical_symbols())
                            if cif_elems:
                                node_expected_elements[oid] = cif_elems
                                ent_elems = _extract_formula_elements(ent.get("formula", ""))
                                if ent_elems and ent_elems != cif_elems:
                                    errors.append(
                                        f"FORMULA_DATA_MISMATCH entity '{ent['id']}' formula '{ent.get('formula')}' "
                                        f"implies elements {sorted(ent_elems)} != CIF data elements {sorted(cif_elems)}"
                                    )
                        except Exception as cif_ex:
                            errors.append(f"CRYSTAL_DATA_UNREADABLE node '{oid}': {cif_ex}")
            if node["generator"] == "molecule_2d":
                try:
                    mol_graph = resolve_molecule_graph(params)
                    mol_elems = {a["symbol"] for a in mol_graph["atoms"]}
                    if mol_elems:
                        ov_entry = raw_overrides.get(oid)
                        defer_to_effective = (
                            not is_effective
                            and isinstance(ov_entry, dict)
                            and ("params" in ov_entry or "generator" in ov_entry)
                        )
                        if not defer_to_effective:
                            node_expected_elements[oid] = mol_elems
                            ent_elems = _extract_formula_elements(ent.get("formula", ""))
                            if ent_elems and ent_elems != mol_elems:
                                errors.append(
                                    f"FORMULA_STRUCTURE_MISMATCH entity '{ent['id']}' formula '{ent.get('formula')}' "
                                    f"implies elements {sorted(ent_elems)} != molecule_2d '{oid}' elements {sorted(mol_elems)}"
                                )
                except ValueError as mol_ex:
                    errors.append(f"MOLECULE node '{oid}': {mol_ex}")
        if not is_ext_gen and node.get("preferred_geometry_backend") == "sculta":
            from sci_fig.backends.geometry_sculta import SCULTA_SUPPORTED_GENERATORS

            if node["generator"] not in SCULTA_SUPPORTED_GENERATORS:
                errors.append(
                    f"SCULTA_UNSUPPORTED_GENERATOR node '{oid}' generator '{node['generator']}' "
                    f"is not supported by preferred_geometry_backend='sculta' "
                    f"(supported: {sorted(SCULTA_SUPPORTED_GENERATORS)})"
                )
        tr = node.get("transform")
        if tr and "scale" in tr:
            sc = tr["scale"]
            if len(sc) != 3 or any(float(v) <= 0.0 for v in sc):
                errors.append(f"TRANSFORM geometry node '{oid}' transform.scale={sc} must be strictly positive (> 0)")

    # 3. Scientific relations integrity & monotonic evidence tier
    rel_map: Dict[str, Dict[str, Any]] = {}
    for rel in ir.get("scientific_relations", []):
        rid = rel["id"]
        rel_map[rid] = rel
        src = entity_map.get(rel["source_id"])
        dst = entity_map.get(rel["target_id"])
        if src is None:
            errors.append(f"RELATION '{rid}' references unknown source_id '{rel['source_id']}'")
        if dst is None:
            errors.append(f"RELATION '{rid}' references unknown target_id '{rel['target_id']}'")
        if src is not None and dst is not None:
            max_allowed = min(EVIDENCE_RANK[src["evidence_type"]], EVIDENCE_RANK[dst["evidence_type"]])
            if EVIDENCE_RANK[rel["evidence_type"]] > max_allowed:
                errors.append(
                    f"RELATION_OVERCLAIM '{rid}' claims '{rel['evidence_type']}' > endpoints ({src['evidence_type']}, {dst['evidence_type']})"
                )

    # 4. Scene groups, camera invariants (square resolution + Z-up camera parity)
    group_map: Dict[str, Dict[str, Any]] = {}
    for g in ir.get("scene_groups", []):
        gid = g["group_id"]
        _claim_editable_id(gid, "scene_groups")
        group_map[gid] = g
        members = g.get("member_object_ids", [])
        if not members:
            errors.append(f"SCENE_GROUP '{gid}' has no member_object_ids")
        if len(members) != 1 and any(obj_map.get(o, {}).get("generator") == "external_image" for o in members):
            errors.append("EXTERNAL_IMAGE requires a separate scene group")
        if any(obj_map.get(oid, {}).get("generator") == "external_svg" for oid in members):
            if not all(obj_map.get(oid, {}).get("generator") in PURE_VECTOR_2D_GENERATORS for oid in members):
                errors.append(f"BACKEND_UNSUPPORTED_FEATURE external SVG requires vector members in scene_group '{gid}'")
        stacks = {
            oid: obj_map[oid] for oid in members
            if obj_map.get(oid, {}).get("generator") == "blender_layered_stack"
            and not validate_native_blender_node(obj_map[oid])
        }
        for oid in members:
            member = obj_map.get(oid, {})
            if member.get("generator") == SCATTER_GENERATOR and not validate_native_blender_node(member):
                errors.extend(scatter_target_errors(member, stacks))
        layer_ids = set()
        for oid in members:
            if oid not in obj_map:
                errors.append(f"SCENE_GROUP '{gid}' references unknown object_id '{oid}'")
            elif is_native_blender_node(obj_map[oid]):
                layers = obj_map[oid]["params"].get("layers")
                for layer in layers if isinstance(layers, list) else []:
                    if isinstance(layer, dict) and isinstance(layer.get("id"), str):
                        if layer["id"] in layer_ids:
                            errors.append(f"NATIVE_INVALID duplicate layer id {layer['id']!r} in '{gid}'")
                        layer_ids.add(layer["id"])
        cam = g.get("camera", {})
        res = cam.get("resolution", [0, 0])
        if len(res) != 2 or res[0] <= 0 or res[1] <= 0:
            errors.append(f"SCENE_GROUP '{gid}' invalid camera resolution {res}")
        elif ir_ver == "1.0.0" and res[0] != res[1]:
            errors.append(f"SCENE_GROUP '{gid}' non-square resolution {res} unsupported in ir_version '1.0.0' (require W == H or upgrade to '1.1.0')")
        elif res[0] > 4096 or res[1] > 4096:
            errors.append(f"SCENE_GROUP '{gid}' camera resolution {res} exceeds 4096 px limit")
        else:
            aspect_r = float(res[0]) / float(res[1])
            if aspect_r < 0.25 or aspect_r > 4.0:
                errors.append(f"SCENE_GROUP '{gid}' camera aspect ratio {aspect_r:.3f} outside supported [0.25, 4.0] range")
        up = cam.get("up", [0.0, 0.0, 1.0])
        if len(up) == 3 and (abs(up[0]) > 1e-6 or abs(up[1]) > 1e-6 or up[2] <= 0.0):
            errors.append(f"SCENE_GROUP '{gid}' camera.up={up} must be Z-up [0, 0, 1] for Blender/Jolteon parity")
        eye = cam.get("eye")
        target = cam.get("target")
        if isinstance(eye, list) and isinstance(target, list) and len(eye) == 3 and len(target) == 3:
            vx, vy, vz = float(target[0]) - float(eye[0]), float(target[1]) - float(eye[1]), float(target[2]) - float(eye[2])
            vnorm = (vx * vx + vy * vy + vz * vz) ** 0.5
            if vnorm < 1e-6:
                errors.append(f"CAMERA_DEGENERATE scene_group '{gid}' camera.eye equals camera.target")
            else:
                ux, uy, uz = float(up[0]), float(up[1]), float(up[2])
                cx, cy, cz = vy * uz - vz * uy, vz * ux - vx * uz, vx * uy - vy * ux
                if (cx * cx + cy * cy + cz * cz) ** 0.5 / vnorm < 1e-6:
                    errors.append(f"CAMERA_DEGENERATE scene_group '{gid}' camera view direction is parallel to camera.up")
        errors.extend(validate_lookdev_and_lighting(None, g.get("lighting"), f"scene_groups[{gid}].lighting"))
        lighting = g.get("lighting") or {}
        if "ground_shadow" in lighting or "lookdev_preset" in lighting:
            errors.extend(validate_lookdev_and_lighting(
                {"preset": lighting.get("lookdev_preset"), "ground_shadow": lighting.get("ground_shadow", False)},
                None, f"scene_groups[{gid}].lighting"))
        if "section_bevel" in lighting and (type(lighting["section_bevel"]) not in (int,float)
                                             or not 0 <= lighting["section_bevel"] <= .08):
            errors.append(f"LOOKDEV_INVALID {gid}.section_bevel")
        if "materials" in g.get("lighting", {}):
            if ir_ver != "1.1.0":
                errors.append("VERSION_FEATURE_GATE group materials require ir_version '1.1.0'")
            errors.extend(validate_lookdev_and_lighting(
                {"materials": g["lighting"]["materials"]}, None, f"scene_groups[{gid}].lighting"))

    # 5. Layout referential integrity (node ref_id, multi-member explicit entity_id, connector relation_id & nodes, anchor integrity)
    layout_nodes = ir.get("layout", {}).get("nodes", [])
    layout_node_map = {n["node_id"]: n for n in layout_nodes}
    has_legend_node = any(n.get("kind") == "legend" for n in layout_nodes)
    style_profile = ir.get("meta", {}).get("style_profile", "legacy_card")
    node_ids = set()
    for n in layout_nodes:
        nid = n["node_id"]
        _claim_editable_id(nid, "layout.nodes")
        node_ids.add(nid)
        pid = n.get("parent_id")
        if pid is not None:
            if pid == nid:
                errors.append(f"LAYOUT_NODE '{nid}' cannot set parent_id to itself")
            elif pid not in layout_node_map or layout_node_map[pid].get("kind") != "panel":
                errors.append(f"LAYOUT_NODE '{nid}' parent_id '{pid}' must reference an existing 'panel' node")
        if n["kind"] == "scene_group":
            ref_id = n.get("ref_id")
            if not ref_id or ref_id not in group_map:
                errors.append(f"LAYOUT_NODE '{nid}' references unknown scene_group ref_id '{ref_id}'")
            else:
                grp = group_map[ref_id]
                if len(grp.get("member_object_ids", [])) > 1 and not n.get("entity_id"):
                    errors.append(
                        f"LAYOUT_NODE '{nid}' binds multi-member scene_group '{ref_id}' and MUST explicitly specify entity_id"
                    )
                nst = resolve_node_style(n, style_profile)
                cam_res = grp.get("camera", {}).get("resolution", [0, 0])
                if (
                    isinstance(cam_res, list)
                    and len(cam_res) == 2
                    and cam_res[0] > 0
                    and cam_res[1] > 0
                    and cam_res[0] != cam_res[1]
                    and nst["asset_fit"] != "fill"
                ):
                    errors.append(
                        f"CAMERA_ASPECT_REQUIRES_FILL layout node '{nid}' binds non-square scene_group '{ref_id}' "
                        f"({cam_res}) but resolves asset_fit='{nst['asset_fit']}' (set style.asset_fit='fill' or a non-legacy style_profile)"
                    )
                ntier = effective_node_evidence_tier(n, group_map, obj_map, entity_map)
                if ntier == "hypothetical" and nst["evidence_display"] == "none":
                    errors.append(
                        f"EVIDENCE_VISIBILITY hypothetical node '{nid}' cannot use evidence_display='none'; "
                        f"set style.evidence_display to 'stamp', 'chip', or 'glyph' (with a legend node)"
                    )
                elif ntier == "hypothetical" and nst["evidence_display"] == "glyph" and not has_legend_node:
                    errors.append(
                        f"EVIDENCE_GLYPH_NO_LEGEND hypothetical node '{nid}' cannot use evidence_display='glyph' without a legend node"
                    )
        if n.get("entity_id") and n["entity_id"] not in entity_map:
            errors.append(f"LAYOUT_NODE '{nid}' references unknown entity_id '{n['entity_id']}'")
        elif n["kind"] == "scene_group" and n.get("ref_id") in group_map and n.get("entity_id") in entity_map:
            grp = group_map[n["ref_id"]]
            grp_tier = effective_group_evidence_tier(grp, obj_map, entity_map)
            node_ent = entity_map[n["entity_id"]]
            if EVIDENCE_RANK[node_ent["evidence_type"]] > EVIDENCE_RANK[grp_tier]:
                errors.append(
                    f"EVIDENCE_UPGRADE layout node '{nid}' binds entity '{n['entity_id']}' "
                    f"('{node_ent['evidence_type']}') > scene_group '{n['ref_id']}' effective tier ('{grp_tier}')"
                )

    conn_ids = set()
    crop_targets = set()
    crop_sources = set()
    for conn in ir.get("layout", {}).get("connectors", []):
        conn_ids.add(conn["connector_id"])
        _claim_editable_id(conn["connector_id"], "layout.connectors")
        if conn["from_node_id"] not in node_ids or conn["to_node_id"] not in node_ids:
            errors.append(f"CONNECTOR '{conn['connector_id']}' binds unknown node")
        rid = conn.get("relation_id")
        if rid and rid not in rel_map:
            errors.append(f"CONNECTOR '{conn['connector_id']}' binds unknown relation_id '{rid}'")
        zuv = conn.get("zoom_box_uv")
        if conn.get("crop_source"):
            src, dst = conn["from_node_id"], conn["to_node_id"]
            a, b = layout_node_map.get(src, {}), layout_node_map.get(dst, {})
            if (conn.get("style") != "zoom_inset" or not zuv
                    or ir["visual_direction"]["modality"] not in ("hybrid_3d", "full_3d")
                    or a.get("kind") != "scene_group" or b.get("kind") != "scene_group"
                    or a.get("ref_id") != b.get("ref_id") or dst in crop_targets
                    or a.get("entity_id") != b.get("entity_id")):
                errors.append(f"CROP_INVALID {src} -> {dst}: use one explicit zoom_inset between views of the same 3D scene and entity")
            crop_targets.add(dst)
            crop_sources.add(src)
        if zuv is not None:
            if not (0.0 <= zuv[0] < zuv[2] <= 1.0 and 0.0 <= zuv[1] < zuv[3] <= 1.0):
                errors.append(f"CONNECTOR '{conn['connector_id']}' zoom_box_uv={zuv} must satisfy 0<=u0<u1<=1 and 0<=v0<v1<=1")

    if crop_targets & crop_sources:
        errors.append("CROP_INVALID nested or cyclic crops are not supported")
    for anchor in ir.get("anchors", []):
        target = anchor.get("crop_node_id")
        if target and (target not in crop_targets or layout_node_map.get(target, {}).get("ref_id") != anchor["group_id"]):
            errors.append(f"CROP_INVALID anchor {anchor['anchor_id']} needs a crop of its own scene")

    for overlay in ir["layout"].get("projected_overlays", []):
        oid, kind, gid = overlay["overlay_id"], overlay["kind"], overlay["group_id"]
        _claim_editable_id(oid, "layout.projected_overlays")
        group = group_map.get(gid)
        if (not group or is_vector_group(group, obj_map, ir["visual_direction"]["modality"])
                or not any(n["kind"] == "scene_group" and n.get("ref_id") == gid for n in layout_nodes)):
            errors.append(f"OVERLAY_INVALID '{oid}' needs a displayed 3D group")
            continue
        if "object_id" in overlay and overlay["object_id"] not in group["member_object_ids"]:
            errors.append(f"OVERLAY_INVALID '{oid}' object is not a member of '{gid}'")
        target = overlay.get("crop_node_id")
        if target and (target not in crop_targets or layout_node_map.get(target, {}).get("ref_id") != gid):
            errors.append(f"CROP_INVALID overlay '{oid}' requires a crop of its own scene")
        key = overlay.get("semantic_color_key")
        if key and (key not in ir["visual_direction"]["color_semantics"] or "color" in overlay):
            errors.append(f"OVERLAY_INVALID '{oid}' use one known semantic color or explicit color")
        tier = overlay.get("evidence_type")
        entity = entity_map.get(overlay.get("entity_id"))
        if "entity_id" in overlay and not entity:
            errors.append(f"OVERLAY_INVALID '{oid}' unknown entity")
        bound_tier = entity["evidence_type"] if entity else None
        if tier and bound_tier and EVIDENCE_RANK[tier] > EVIDENCE_RANK[bound_tier]:
            errors.append(f"EVIDENCE_UPGRADE '{oid}' exceeds entity evidence")
        if kind == "schematic_overlay" and "data_derived" in (tier, bound_tier):
            errors.append(f"EVIDENCE_UPGRADE '{oid}' schematic overlay cannot claim data-derived evidence")
        if kind == "scale_bar":
            plane = overlay.get("calibrated_plane")
            if group["camera"].get("projection") != "orthographic" and plane is None:
                errors.append(f"SCALE_BAR_PERSPECTIVE_FORBIDDEN '{oid}' needs calibrated_plane")
            if plane and not math.hypot(*plane["axis"]):
                errors.append(f"OVERLAY_INVALID '{oid}' calibrated_plane.axis must be nonzero")
        elif kind == "dimension_line":
            if overlay["p0_3d"] == overlay["p1_3d"] or not re.search(
                r"(?<![A-Za-z])(?:[fpnuµμmcdk]?m|Å|Å|in|ft|angstroms?|microns?)(?![A-Za-z])"
                r"|\b(?:schematic|not to scale|illustrative)\b|示意|非等比|米|埃", overlay["label"], re.I
            ):
                errors.append(f"OVERLAY_INVALID '{oid}' needs distinct endpoints and physical units or schematic label")

    ann_ids = set()
    for ann in ir.get("layout", {}).get("annotations", []):
        ann_ids.add(ann["annotation_id"])
        _claim_editable_id(ann["annotation_id"], "layout.annotations")

    # Validate layout.modality_overrides references & zoom_box_uv invariants
    mod_ov = ir.get("layout", {}).get("modality_overrides") or {}
    if isinstance(mod_ov, dict):
        for mkey, mpatch in mod_ov.items():
            if not isinstance(mpatch, dict):
                continue
            for npatch in mpatch.get("nodes", []):
                nid_p = npatch.get("node_id")
                if nid_p not in node_ids:
                    errors.append(f"MODALITY_OVERRIDE '{mkey}' references unknown node_id '{nid_p}'")
                pid_p = npatch.get("parent_id")
                if pid_p is not None and (pid_p == nid_p or pid_p not in layout_node_map or layout_node_map[pid_p].get("kind") != "panel"):
                    errors.append(f"MODALITY_OVERRIDE '{mkey}' node '{nid_p}' invalid parent_id '{pid_p}'")
                # Validate effective style invariants when modality_overrides changes node style
                if nid_p in layout_node_map:
                    base_n = layout_node_map[nid_p]
                    if base_n.get("kind") == "scene_group" and base_n.get("ref_id") in group_map:
                        merged_n = dict(base_n)
                        merged_st = dict(base_n.get("style") or {})
                        if isinstance(npatch.get("style"), dict):
                            merged_st.update(npatch["style"])
                        merged_n["style"] = merged_st
                        eff_nst = resolve_node_style(merged_n, style_profile)
                        ntier_ov = effective_node_evidence_tier(merged_n, group_map, obj_map, entity_map)
                        if ntier_ov == "hypothetical" and eff_nst["evidence_display"] == "none":
                            errors.append(
                                f"EVIDENCE_VISIBILITY modality_override '{mkey}' hypothetical node '{nid_p}' "
                                f"cannot use evidence_display='none'"
                            )
                        elif ntier_ov == "hypothetical" and eff_nst["evidence_display"] == "glyph" and not has_legend_node:
                            errors.append(
                                f"EVIDENCE_GLYPH_NO_LEGEND modality_override '{mkey}' hypothetical node '{nid_p}' "
                                f"cannot use evidence_display='glyph' without a legend node"
                            )
                        if mkey in ("3d", "hybrid_3d", "full_3d"):
                            cam_res = group_map[base_n["ref_id"]].get("camera", {}).get("resolution", [0, 0])
                            if (
                                isinstance(cam_res, list)
                                and len(cam_res) == 2
                                and cam_res[0] > 0
                                and cam_res[1] > 0
                                and cam_res[0] != cam_res[1]
                                and eff_nst["asset_fit"] != "fill"
                            ):
                                errors.append(
                                    f"CAMERA_ASPECT_REQUIRES_FILL modality_override '{mkey}' node '{nid_p}' binds non-square "
                                    f"scene_group '{base_n['ref_id']}' ({cam_res}) with asset_fit='{eff_nst['asset_fit']}'"
                                )
            for cpatch in mpatch.get("connectors", []):
                cid_p = cpatch.get("connector_id")
                if cid_p not in conn_ids:
                    errors.append(f"MODALITY_OVERRIDE '{mkey}' references unknown connector_id '{cid_p}'")
                zuv_p = cpatch.get("zoom_box_uv")
                if zuv_p is not None and not (0.0 <= zuv_p[0] < zuv_p[2] <= 1.0 and 0.0 <= zuv_p[1] < zuv_p[3] <= 1.0):
                    errors.append(f"MODALITY_OVERRIDE '{mkey}' connector '{cid_p}' invalid zoom_box_uv={zuv_p}")
            for apatch in mpatch.get("annotations", []):
                aid_p = apatch.get("annotation_id")
                if aid_p not in ann_ids:
                    errors.append(f"MODALITY_OVERRIDE '{mkey}' references unknown annotation_id '{aid_p}'")

    anchor_map: Dict[str, Dict[str, Any]] = {}
    for anc in ir.get("anchors", []):
        anchor_map[anc["anchor_id"]] = anc
        if anc["group_id"] not in group_map:
            errors.append(f"ANCHOR '{anc['anchor_id']}' references unknown group '{anc['group_id']}'")
        if anc["object_id"] not in obj_map:
            errors.append(f"ANCHOR '{anc['anchor_id']}' references unknown object '{anc['object_id']}'")
        elif anc["group_id"] in group_map and anc["object_id"] not in group_map[anc["group_id"]]["member_object_ids"]:
            errors.append(
                f"ANCHOR '{anc['anchor_id']}' object '{anc['object_id']}' is not a member of group '{anc['group_id']}'"
            )
        elif anc["object_id"] in obj_map and obj_map[anc["object_id"]]["generator"] == "molecule_2d":
            if "molecule_atom_symbol" in anc or "molecule_atom_index" in anc:
                try:
                    resolve_molecule_anchor_atom(obj_map[anc["object_id"]].get("params", {}), anc)
                except ValueError as a_ex:
                    errors.append(f"ANCHOR '{anc['anchor_id']}': {a_ex}")

    # Check explicit layout sublabel & annotation formula consistency against crystal_cif / molecule_2d
    for n in ir.get("layout", {}).get("nodes", []):
        if n.get("kind") == "scene_group" and n.get("ref_id") in group_map and n.get("sublabel"):
            members = group_map[n["ref_id"]].get("member_object_ids", [])
            if len(members) == 1 and members[0] in node_expected_elements:
                exp_el = node_expected_elements[members[0]]
                sub_el = _extract_formula_elements(n["sublabel"])
                foreign_el = sub_el - exp_el
                is_mol = obj_map[members[0]]["generator"] == "molecule_2d"
                if sub_el and (foreign_el or (is_mol and sub_el != exp_el) or (len(sub_el) >= 2 and sub_el != exp_el)):
                    errors.append(
                        f"FORMULA_STRUCTURE_MISMATCH layout node '{n['node_id']}' sublabel '{n['sublabel']}' "
                        f"implies elements {sorted(sub_el)} != object '{members[0]}' elements {sorted(exp_el)}"
                    )
    for ann in ir.get("layout", {}).get("annotations", []):
        anc = anchor_map.get(ann.get("anchor_id", ""))
        if anc and anc["object_id"] in node_expected_elements:
            exp_el = node_expected_elements[anc["object_id"]]
            ann_el = _extract_formula_elements(ann.get("text", ""))
            # Only reject if annotation asserts a multi-element chemical formula that disagrees with the structure
            if len(ann_el) >= 2 and ann_el != exp_el:
                errors.append(
                    f"FORMULA_STRUCTURE_MISMATCH annotation '{ann['annotation_id']}' text '{ann['text']}' "
                    f"implies elements {sorted(ann_el)} != object '{anc['object_id']}' elements {sorted(exp_el)}"
                )

    # 6. Overclaim phrasing scan across hypothetical entities, relations, AND rendered texts
    hypo_entity_ids = {e["id"] for e in ir.get("scientific_entities", []) if e["evidence_type"] == "hypothetical"}
    hypo_obj_ids = {
        n["object_id"]
        for n in ir.get("geometry_nodes", [])
        if n["evidence_type"] == "hypothetical" or n["entity_id"] in hypo_entity_ids
    }
    hypo_group_ids = {
        g["group_id"]
        for g in ir.get("scene_groups", [])
        if any(oid in hypo_obj_ids for oid in g.get("member_object_ids", []))
    }
    hypo_node_ids = {
        n["node_id"]
        for n in ir.get("layout", {}).get("nodes", [])
        if (
            n.get("kind") == "scene_group"
            and effective_node_evidence_tier(n, group_map, obj_map, entity_map) == "hypothetical"
        )
        or (n.get("entity_id") in hypo_entity_ids)
    }
    hypo_panel_group_ids = set(hypo_group_ids) | {
        n["ref_id"]
        for n in ir.get("layout", {}).get("nodes", [])
        if n["node_id"] in hypo_node_ids and n.get("ref_id")
    }
    hypo_anchor_ids = {
        a["anchor_id"]
        for a in ir.get("anchors", [])
        if a["group_id"] in hypo_panel_group_ids or a["object_id"] in hypo_obj_ids
    }

    # Enforce dashed_arrow styling on any connector linked to a hypothetical relation or touching a hypothetical node
    for c in ir.get("layout", {}).get("connectors", []):
        rid = c.get("relation_id")
        is_hypo_rel = bool(rid and rid in rel_map and rel_map[rid]["evidence_type"] == "hypothetical")
        touches_hypo = (c["from_node_id"] in hypo_node_ids) or (c["to_node_id"] in hypo_node_ids)
        if (is_hypo_rel or touches_hypo) and c.get("style") == "solid_arrow":
            errors.append(
                f"EVIDENCE_STYLE connector '{c['connector_id']}' links a hypothetical relation/node "
                f"and cannot use 'solid_arrow' (use 'dashed_arrow' or 'auto')"
            )

    def _scan(ctx: str, txt: str) -> None:
        m = _OVERCLAIM_RE.search(txt or "")
        if m:
            errors.append(f"OVERCLAIM {ctx} uses forbidden certainty phrasing '{m.group(0)}'")

    # Scan meta.title if figure contains any hypothetical entity, geometry node, panel, or relation
    has_any_hypo = (
        bool(hypo_entity_ids)
        or bool(hypo_obj_ids)
        or bool(hypo_node_ids)
        or any(r["evidence_type"] == "hypothetical" for r in ir.get("scientific_relations", []))
    )
    if has_any_hypo:
        _scan("meta.title", ir.get("meta", {}).get("title", ""))

    for ent in ir.get("scientific_entities", []):
        if ent["id"] in hypo_entity_ids:
            _scan(f"hypothetical entity '{ent['id']}'", f"{ent.get('name', '')} {ent.get('formula', '')}")
    for rel in ir.get("scientific_relations", []):
        if rel["evidence_type"] == "hypothetical":
            _scan(f"hypothetical relation '{rel['id']}'", f"{rel.get('label', '')} {rel.get('conditions', '')}")
    for n in ir.get("layout", {}).get("nodes", []):
        if n["node_id"] in hypo_node_ids:
            _scan(f"rendered node '{n['node_id']}'", f"{n.get('label', '')} {n.get('sublabel', '')}")
    for c in ir.get("layout", {}).get("connectors", []):
        rid = c.get("relation_id")
        is_hypo_rel = bool(rid and rid in rel_map and rel_map[rid]["evidence_type"] == "hypothetical")
        if is_hypo_rel or c["from_node_id"] in hypo_node_ids or c["to_node_id"] in hypo_node_ids:
            _scan(f"rendered connector '{c['connector_id']}'", f"{c.get('label', '')} {c.get('sublabel', '')}")
    for overlay in ir["layout"].get("projected_overlays", []):
        if overlay.get("entity_id") in hypo_entity_ids or overlay.get("evidence_type") == "hypothetical":
            _scan(f"rendered overlay '{overlay['overlay_id']}'", overlay.get("label", ""))
    for a in ir.get("layout", {}).get("annotations", []):
        if a["anchor_id"] in hypo_anchor_ids:
            _scan(f"rendered annotation '{a['annotation_id']}'", a.get("text", ""))

    return errors
