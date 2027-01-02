"""Lightweight, deterministic MCP stdio JSON-RPC 2.0 server for sci-fig."""
from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import math
import re
import sys
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import Any, BinaryIO, Dict, List, Optional, Sequence, Tuple

import jsonschema

from sci_fig import __version__
from sci_fig._optional_deps import MissingOptionalDependencyError
from sci_fig.backends.capabilities import probe_capabilities
from sci_fig.backends.extension_runner import default_approval_registry_path
from sci_fig.backends.lookdev import LOOKDEV_PRESETS
from sci_fig.compositor.atomic import atomic_commit_files, atomic_write_text, file_sha256, project_exclusive_lock
from sci_fig.compositor.cache import unlock_out_of_band_object
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.editor import apply_incremental_edit
from sci_fig.design.reference_analyzer import (
    analyze_reference_image,
    extract_layout_skeleton,
    write_layout_skeleton_yaml,
)
from sci_fig.export.publication import export_figure_project
from sci_fig.flow_specs import CANVAS_PRESETS
from sci_fig.ir.validator import restrict_data_file_root, validate_ir_v1
from sci_fig.mcp.sandbox import SandboxError, WorkspaceSandbox
from sci_fig.skills_catalog import list_skills, read_schema_v1, read_skill
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.external_review import review_external_figure
from sci_fig.validation.publication_audit import JOURNAL_PRESETS, canonicalize_journal_preset, is_valid_journal_preset
from sci_fig.validation.render_audit import inspect_render_image

SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-03-26"
MAX_LINE_BYTES = 16 * 1024 * 1024

_BACKEND_CHOICES = ["auto", "blender", "ospray", "jolteon", "vector2d"]
_MODALITY_CHOICES = ["vector_2d", "2.5d", "hybrid_3d", "full_3d"]
_JOURNAL_CHOICES = sorted(JOURNAL_PRESETS.keys())
_ALL_JOURNAL_CHOICES = sorted(set(JOURNAL_PRESETS.keys()) | set(CANVAS_PRESETS.keys()))
_CANVAS_PRESET_CHOICES = sorted(CANVAS_PRESETS.keys())
_JOURNAL_SCHEMA: Dict[str, Any] = {
    "type": "string",
    "minLength": 1,
    "description": "Built-in preset (nature_single, nature_double, acs_single, ...) or any of 253 SciFigureAtlas journals (e.g. cell_single, jacs_double, am_single, science_2col).",
}

CORE_PROFILE_TOOLS: Tuple[str, ...] = (
    "figure_init",
    "figure_compose",
    "figure_sync",
    "figure_deliver",
    "review_external_figure",
    "critique_figure",
    "list_models",
    "probe",
)
SUPPORTED_PROFILES: Tuple[str, ...] = ("core", "full")


_CRITIQUE_LAYER_ZH = {
    "L1_SEMANTICS": "检查图中的实体、证据或关联设置",
    "L2_COLOR_CVD": "检查语义色板和对比度",
    "L3_RENDER": "检查渲染素材或重新构建",
    "L4_LAYOUT": "检查元件的位置和画布边距",
    "L5_PUBLICATION": "检查期刊版式和导出参数",
}


def _critique_workspace_relative(value):
    """Drop path placeholders after WorkspaceSandbox has redacted host paths."""
    if isinstance(value, str):
        value = value.replace("<workspace>/", "").replace("<workspace>", ".")
        return re.sub(r"(?<![\w:/<>.-])/(?!/|\s)[^\s\"'<>|,;)\]}]+", "<redacted-path>", value)
    if isinstance(value, dict):
        return {_critique_workspace_relative(key): _critique_workspace_relative(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_critique_workspace_relative(item) for item in value]
    return value


def _reject_non_standard_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant {token!r} is forbidden")


def _strict_parse_float(token: str) -> float:
    val = float(token)
    if not math.isfinite(val):
        raise ValueError(f"Non-finite JSON float {token!r} is forbidden")
    return val


def _strict_json_loads(raw_text: str) -> Any:
    return json.loads(
        raw_text,
        parse_constant=_reject_non_standard_json_constant,
        parse_float=_strict_parse_float,
    )


def _version_tuple(ver: str) -> Tuple[int, ...]:
    try:
        return tuple(int(p) for p in ver.split("-"))
    except ValueError:
        return (0, 0, 0)


def _classify_error_code(exc: Exception) -> str:
    if isinstance(exc, SandboxError):
        return exc.code
    if isinstance(exc, MissingOptionalDependencyError):
        return exc.code
    if isinstance(exc, FileNotFoundError):
        return "FILE_NOT_FOUND"
    msg = str(exc)
    if isinstance(exc, (ValueError, RuntimeError)) and "MISSING_OPTIONAL_DEPENDENCY" in msg:
        return "MISSING_OPTIONAL_DEPENDENCY"
    prefixes = (
        "CONCURRENT_LOCK_TIMEOUT",
        "CONCURRENT_MODIFICATION",
        "LOCK_VIOLATION",
        "LOCK_ERROR",
        "UNLOCK_NOT_FOUND",
        "HARD_CONSTRAINT_FAIL",
        "BACKEND_GUARD",
        "BACKEND_MODALITY_CONFLICT",
        "OVERRIDE_CONFLICT",
        "EDIT_ERROR",
        "EXT_PENDING_APPROVAL",
        "EXT_DISABLED",
        "EXT_SHA_MISMATCH",
        "EXT_FORBIDDEN_IMPORT",
        "EXT_FORBIDDEN_CALL",
        "EXT_FORBIDDEN_DUNDER",
        "EXT_AUDIT_BLOCKED",
        "EXT_TIMEOUT",
        "EXT_FACE_LIMIT",
        "EXT_BBOX_EXCEEDED",
        "EXT_NONDETERMINISTIC",
        "EXT_NO_2D_REPRESENTATION",
        "EXT_UNKNOWN",
        "EXPORT_INVALID_DPI",
        "EXPORT_UNSUPPORTED_FORMAT",
        "EXPORT_TOO_LARGE",
        "EXPORT_BACKEND_MISSING",
        "EXPORT_MISSING_SVG",
        "EXPORT_DRAFT_FORBIDDEN",
        "INVALID_RENDER_QUALITY",
        "INVALID_RENDER_SAMPLES",
        "SPEC_PATH_OUTSIDE_ROOT",
        "SPEC_PATH_INVALID_SUFFIX",
        "SPEC_PATH_NOT_FOUND",
        "SPEC_PATH_INVALID",
        "FLOW_SPEC_INVALID",
        "PAPER_MANIFEST_INVALID",
        "LAYOUT_INVALID",
        "LAYOUT_CYCLE",
        "LAYOUT_OUT_OF_CANVAS",
        "OVERLAY_INVALID",
        "MESH_PATH_OUTSIDE_WORKSPACE",
        "MESH_PATH_INVALID",
        "MESH_UNSUPPORTED_FORMAT",
        "MESH_NOT_FOUND",
        "MESH_SHOOT_INVALID_PRESET",
        "MESH_SHOOT_INVALID_RESOLUTION",
        "MESH_SHOOT_INVALID_SAMPLES",
        "MESH_SHOOT_INVALID_COLOR",
        "MESH_SHOOT_INVALID_VIEWS",
        "MESH_SHOOT_INVALID_VIEW_NAME",
        "MESH_SHOOT_DUPLICATE_VIEW",
        "MESH_SHOOT_INVALID_ANGLE",
        "MESH_SHOOT_RENDER_FAILED",
        "BACKEND_UNAVAILABLE",
        "IMAGE_PREP_",
        "TEXT_MANIFEST_INVALID",
        "TEXT_MANIFEST_NOT_FOUND",
        "SYNC_PROVENANCE_MISMATCH",
        "SYNC_PPTX_NOT_FOUND",
        "SYNC_INVALID_SLIDE",
        "FLOW_SPEC_NOT_FOUND",
        "EXPORT_PATH_INVALID",
        "DELIVER_STALE_CLEANUP_FAILED",
    )
    for pref in prefixes:
        if msg.startswith(pref) or pref in msg:
            return pref
    if "Figure IR v1 validation failed" in msg or "Source Figure IR v1 is invalid" in msg:
        return "IR_VALIDATION_FAILED"
    return "EXECUTION_ERROR"


def _build_facade_tool_specs() -> List[Dict[str, Any]]:
    """High-cohesion Facade tools placed first for low-token-overhead agent workflows."""
    return [
        {
            "name": "figure_init",
            "description": (
                "Unified figure starter: scaffold a free_canvas flow.yaml from a workspace folder "
                "(source_dir), import a PowerPoint draft (pptx_file), or extract a reference style + "
                "non-overlapping layout skeleton YAML (ref_image)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "out_path": _path_schema(),
                    "source_dir": _path_schema(),
                    "pptx_file": _path_schema(),
                    "ref_image": _path_schema(),
                    "journal": _JOURNAL_SCHEMA,
                    "paper_style": {"type": "string", "minLength": 1},
                    "cols": {"type": "integer", "minimum": 1, "maximum": 12},
                    "font_pair": {"type": "string", "enum": ["en_nature", "en_serif", "cn_nature", "cn_sans"]},
                    "build_preview": {"type": "boolean"},
                },
                "required": ["out_path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "figure_compose",
            "description": (
                "Build a flow.yaml into SVG/PPTX/PDF/PNG with deterministic autofix enabled by default, "
                "optional YAML write-back and debug grid, plus a lightweight critique summary."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "spec_file": _path_schema(),
                    "out_dir": _path_schema(),
                    "autofix": {"type": "boolean"},
                    "write_back": {"type": "boolean"},
                    "quality": {"type": "string", "enum": ["preview", "final"]},
                    "journal": _JOURNAL_SCHEMA,
                    "paper_style": {"type": "string", "minLength": 1},
                    "changes": {"type": "array", "items": {"type": "string"}, "maxItems": 64},
                    "debug_grid": {"type": "boolean"},
                    "samples": {"type": "integer", "minimum": 1, "maximum": 256},
                    "style": {"type": "string"},
                },
                "required": ["spec_file", "out_dir"],
                "additionalProperties": False,
            },
        },
        {
            "name": "figure_sync",
            "description": (
                "Synchronize edited PPTX geometry/text back into flow.yaml (mode='pptx_sync', with optional "
                "rebuild_out_dir or explicit rebuild_required flag) or shoot multi-view transparent studio "
                "PNGs from a 3D mesh/CIF (mode='mesh_shoot')."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["pptx_sync", "mesh_shoot"]},
                    "pptx_file": _path_schema(),
                    "flow_yaml": _path_schema(),
                    "slide_index": {"type": "integer", "minimum": 0},
                    "dry_run": {"type": "boolean"},
                    "backup": {"type": "boolean"},
                    "rebuild_out_dir": _path_schema(),
                    "quality": {"type": "string", "enum": ["preview", "final"]},
                    "journal": _JOURNAL_SCHEMA,
                    "mesh_file": _path_schema(),
                    "out_dir": _path_schema(),
                    "preset": {"type": "string", "enum": list(LOOKDEV_PRESETS)},
                    "views": {
                        "oneOf": [
                            {"type": "string", "minLength": 1},
                            {
                                "type": "array",
                                "minItems": 1,
                                "maxItems": 12,
                                "items": {
                                    "oneOf": [
                                        {"type": "array", "minItems": 3, "maxItems": 3},
                                        {"type": "string", "minLength": 1},
                                        {
                                            "type": "object",
                                            "properties": {
                                                "name": {"type": "string", "minLength": 1},
                                                "azimuth": {"type": "number"},
                                                "azimuth_deg": {"type": "number"},
                                                "az": {"type": "number"},
                                                "elevation": {"type": "number"},
                                                "elevation_deg": {"type": "number"},
                                                "el": {"type": "number"},
                                            },
                                            "required": ["name"],
                                            "additionalProperties": False,
                                        },
                                    ]
                                },
                            },
                        ]
                    },
                    "resolution": {"type": "integer", "minimum": 64, "maximum": 4096},
                    "aspect": {
                        "oneOf": [
                            {"type": "number", "minimum": 0.25, "maximum": 4.0},
                            {"type": "string", "minLength": 1},
                            {"type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "number", "exclusiveMinimum": 0}},
                        ]
                    },
                    "tight_crop": {"type": "boolean"},
                    "samples": {"type": "integer", "minimum": 1, "maximum": 256},
                    "ortho": {"type": "boolean"},
                    "transparent": {"type": "boolean"},
                    "material_override": {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"},
                },
                "required": ["mode"],
                "additionalProperties": False,
            },
        },
        {
            "name": "figure_deliver",
            "description": (
                "Atomic strict publication delivery: optionally sync edited PPTX & rebuild quality='final' "
                "from flow_yaml, run L1-L5 audit + Chrome CDP SVG geometry + optional text_manifest truth "
                "check, export publication formats (PDF/PNG/TIFF via isolated Chrome), and verify all "
                "five actual deliverables with unified hash parity."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_dir": _path_schema(),
                    "flow_yaml": _path_schema(),
                    "sync_pptx": _path_schema(),
                    "slide_index": {"type": "integer", "minimum": 0},
                    "manifest_file": _path_schema(),
                    "journal": _JOURNAL_SCHEMA,
                    "formats": {
                        "type": "array",
                        "items": {"type": "string", "enum": ["pdf", "png", "tiff", "tif"]},
                        "minItems": 1,
                    },
                    "dpi": {"type": "integer", "minimum": 150, "maximum": 1200},
                    "out_dir": _path_schema(),
                    "export_dir": _path_schema(),
                    "paper_style": {"type": "string", "minLength": 1},
                    "allow_draft": {"type": "boolean"},
                    "strict": {"type": "boolean"},
                    "check_svg_geometry": {"type": "boolean"},
                    "verify_only": {"type": "boolean"},
                },
                "required": ["project_dir"],
                "additionalProperties": False,
            },
        },
    ]


def _build_tool_specs(profile: str = "full") -> List[Dict[str, Any]]:
    if profile not in SUPPORTED_PROFILES:
        raise ValueError(f"Unsupported MCP profile {profile!r}; choose from {SUPPORTED_PROFILES}")
    specs = _build_facade_tool_specs() + [
        {
            "name": "probe",
            "description": "Probe available local geometry/render backends and QA viewers with host absolute paths redacted.",
            "inputSchema": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
        {
            "name": "validate",
            "description": "Validate a Figure IR v1 specification (either workspace-relative ir_file or inline ir object).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "ir_file": {"type": "string", "minLength": 1},
                    "ir": {"type": "object"},
                    "base_dir": {"type": "string", "minLength": 1},
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "build",
            "description": "Compile a Figure IR v1 specification into layered SVG, native PPTX, and persistent figure.project/.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "ir_file": {"type": "string", "minLength": 1},
                    "ir": {"type": "object"},
                    "out_dir": {"type": "string", "minLength": 1},
                    "backend": {"type": "string", "enum": _BACKEND_CHOICES},
                    "samples": {"type": "integer", "minimum": 1, "maximum": 256},
                    "quality": {"type": "string", "enum": ["publication", "draft"]},
                    "modality": {"type": "string", "enum": _MODALITY_CHOICES},
                    "base_dir": {"type": "string", "minLength": 1},
                },
                "required": ["out_dir"],
                "additionalProperties": False,
            },
        },
        {
            "name": "edit",
            "description": "Apply atomic, lock-preserving incremental edits to an existing figure.project/.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "minLength": 1},
                    "operations": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "object"},
                    },
                    "backend": {"type": "string", "enum": _BACKEND_CHOICES},
                    "samples": {"type": "integer", "minimum": 1, "maximum": 256},
                    "quality": {"type": "string", "enum": ["publication", "draft"]},
                    "base_dir": {"type": "string", "minLength": 1},
                    "recompile": {"type": "boolean"},
                    "dry_run": {"type": "boolean"},
                },
                "required": ["project_dir", "operations"],
                "additionalProperties": False,
            },
        },
        {
            "name": "lock",
            "description": "Explicitly lock an object in figure_ir.json and out-of-band .locks.json.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "minLength": 1},
                    "object_id": {"type": "string", "minLength": 1},
                    "base_dir": {"type": "string", "minLength": 1},
                },
                "required": ["project_dir", "object_id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "unlock",
            "description": "Explicitly unlock an object in out-of-band .locks.json and figure_ir.json.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "minLength": 1},
                    "object_id": {"type": "string", "minLength": 1},
                },
                "required": ["project_dir", "object_id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "audit",
            "description": "Run L1-L5 scientific, CVD color, render pixel, layout & journal publication audit (read-only on project).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "minLength": 1},
                    "journal": _JOURNAL_SCHEMA,
                    "base_dir": {"type": "string", "minLength": 1},
                    "out": {"type": "string", "minLength": 1},
                    "strict": {"type": "boolean"},
                },
                "required": ["project_dir"],
                "additionalProperties": False,
            },
        },
        {
            "name": "analyze-ref",
            "description": "Extract quantitative design grammar and optional free_canvas layout skeleton from a reference figure image without pixel copying.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "image_path": {"type": "string", "minLength": 1},
                    "max_colors": {"type": "integer", "minimum": 1, "maximum": 12},
                    "out": {"type": "string", "minLength": 1},
                    "skeleton_out": {"type": "string", "minLength": 1},
                    "canvas_preset": _JOURNAL_SCHEMA,
                },
                "required": ["image_path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "export",
            "description": "Deterministically export a compiled figure.project/ to vector PDF and/or exact-DPI PNG/TIFF.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "minLength": 1},
                    "formats": {
                        "type": "array",
                        "items": {"enum": ["pdf", "png", "tiff", "tif"]},
                        "minItems": 1,
                    },
                    "dpi": {"type": "integer", "minimum": 150, "maximum": 1200},
                    "out_dir": {"type": "string", "minLength": 1},
                    "allow_draft": {"type": "boolean"},
                },
                "required": ["project_dir"],
                "additionalProperties": False,
            },
        },
    ]
    all_specs = specs + _build_high_level_tool_specs()
    if profile == "core":
        by_name = {t["name"]: t for t in all_specs}
        return [by_name[name] for name in CORE_PROFILE_TOOLS]
    return all_specs


def _path_schema() -> Dict[str, Any]:
    return {"type": "string", "minLength": 1}


def _build_high_level_tool_specs() -> List[Dict[str, Any]]:
    """Schemas for the safe, short-form agent workflow tools."""
    common_build = {
        "spec_file": _path_schema(), "out_dir": _path_schema(),
        "quality": {"type": "string", "enum": ["preview", "final"]},
        "style": {"type": "string"}, "paper_style": {"type": "string"},
        "changes": {"type": "array", "items": {"type": "string"}, "maxItems": 64},
        "samples": {"type": "integer", "minimum": 1, "maximum": 256},
    }
    out: List[Dict[str, Any]] = []
    for kind in ("asset", "flow"):
        build_props = dict(common_build)
        if kind == "flow":
            build_props.update(
                {
                    "autofix": {"type": "boolean"},
                    "write_back": {"type": "boolean"},
                    "journal": _JOURNAL_SCHEMA,
                    "debug_grid": {"type": "boolean"},
                }
            )
        out.append({"name": f"{kind}_build", "description": f"Build a short-form {kind} spec inside the MCP workspace.",
                    "inputSchema": {"type": "object", "properties": build_props,
                                    "required": ["spec_file", "out_dir"], "additionalProperties": False}})
        explore_props = {"spec_file": _path_schema(), "out_dir": _path_schema(),
                         "vary": {"type": "string"}, "variants": {"oneOf": [
                             {"type": "string"}, {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 6}]},
                         "paper_style": {"type": "string"}, "changes": common_build["changes"],
                         "samples": common_build["samples"]}
        out.append({"name": f"{kind}_explore", "description": f"Render up to six {kind} candidates and a contact sheet.",
                    "inputSchema": {"type": "object", "properties": explore_props,
                                    "required": ["spec_file", "out_dir"], "additionalProperties": False}})
        pick_props = {"explore_dir": _path_schema(), "choice": {"type": "string", "minLength": 1},
                      "out_dir": _path_schema(), "quality": {"type": "string", "enum": ["preview", "final"]},
                      "style": {"type": "string"}, "paper_style": {"type": "string"},
                      "changes": common_build["changes"], "samples": common_build["samples"],
                      "save_style": _path_schema()}
        out.append({"name": f"{kind}_pick", "description": f"Build one selected {kind} candidate.",
                    "inputSchema": {"type": "object", "properties": pick_props,
                                    "required": ["explore_dir", "choice", "out_dir"], "additionalProperties": False}})
        out.append({"name": f"{kind}_history", "description": f"List local revisions for a {kind} project.",
                    "inputSchema": {"type": "object", "properties": {"out_dir": _path_schema()},
                                    "required": ["out_dir"], "additionalProperties": False}})
        out.append({"name": f"{kind}_revert", "description": f"Rebuild a {kind} project from a local revision.",
                    "inputSchema": {"type": "object", "properties": {"out_dir": _path_schema(), "rev": _path_schema(),
                                                                            "quality": {"type": "string", "enum": ["preview", "final"]},
                                                                            "samples": common_build["samples"]},
                                    "required": ["out_dir", "rev"], "additionalProperties": False}})
    out.append({"name": "paper_build", "description": "Build a declarative paper manifest with one shared style and sandbox.",
                "inputSchema": {"type": "object", "properties": {
                    "paper_yaml": _path_schema(), "out_dir": _path_schema(), "paper_style": _path_schema(),
                    "quality": {"type": "string", "enum": ["preview", "final"]}, "only": {"type": "string"},
                    "samples": {"type": "integer", "minimum": 1, "maximum": 256}},
                    "required": ["paper_yaml", "out_dir"], "additionalProperties": False}})
    out.append({"name": "list_models", "description": "Freely combine external images, photos, meshes, data and optional primitives. Return models, styles and layouts.",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}})
    out.append({"name": "inspect_render", "description": "Create a white/gray render inspection board and pixel diagnostics.",
                "inputSchema": {"type": "object", "properties": {"out_dir": _path_schema(),
                                                                        "image": _path_schema()},
                                "required": ["out_dir"], "additionalProperties": False}})
    out.append({"name": "critique_figure", "description": "Inspect rendered pixels and audit available Figure IR with suggested fixes.",
                "inputSchema": {"type": "object", "properties": {
                    "out_dir": _path_schema(), "image": _path_schema(),
                    "journal": _JOURNAL_SCHEMA},
                    "required": ["out_dir"], "additionalProperties": False}})
    out.append({"name": "review_external_figure", "description": "Review a five-format project directory or finished PNG, TIFF, PDF, SVG or PPTX directly, without YAML or compilation.",
                "inputSchema": {"type": "object", "properties": {
                    "figure_file": _path_schema(), "journal": _JOURNAL_SCHEMA,
                    "target_width_mm": {"type": "number", "exclusiveMinimum": 0}},
                    "required": ["figure_file"], "additionalProperties": False}})
    return out


class McpServer:
    """Stateless-per-call, concurrency-locked MCP server over stdio JSON-RPC 2.0."""

    def __init__(
        self,
        workspace_root: Path,
        lock_timeout_sec: float = 15.0,
        *,
        allowed_roots: Sequence[Path] = (),
        profile: str = "full",
        enable_extensions: bool = False,
        approval_registry_path: Optional[Path] = None,
    ) -> None:
        if lock_timeout_sec <= 0:
            raise ValueError("lock_timeout_sec must be > 0")
        if profile not in SUPPORTED_PROFILES:
            raise ValueError(f"Unsupported MCP profile {profile!r}; choose from {SUPPORTED_PROFILES}")
        self.sandbox = WorkspaceSandbox(workspace_root, allowed_roots=allowed_roots)
        self.lock_timeout_sec = float(lock_timeout_sec)
        self.profile = profile
        self.enable_extensions = bool(enable_extensions)
        eff_reg_path = (
            Path(approval_registry_path).resolve()
            if approval_registry_path is not None
            else (default_approval_registry_path().resolve() if self.enable_extensions else None)
        )
        if eff_reg_path is not None:
            if eff_reg_path == self.sandbox.root or eff_reg_path.is_relative_to(self.sandbox.root):
                raise SandboxError(
                    "SANDBOX_VIOLATION",
                    "approval_registry_path MUST live outside the MCP workspace so agents cannot self-approve extensions",
                )
            self.approval_registry_path: Optional[Path] = eff_reg_path
        else:
            self.approval_registry_path = None
        self.protocol_version = DEFAULT_PROTOCOL_VERSION
        self._tool_specs = _build_tool_specs(profile=self.profile)
        self._tool_map = {t["name"]: t for t in self._tool_specs}
        self._tool_validators = {
            t["name"]: jsonschema.Draft202012Validator(t["inputSchema"]) for t in self._tool_specs
        }

    def _load_ir_source(
        self,
        args: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], Optional[Path], Optional[Path]]:
        has_file = "ir_file" in args
        has_inline = "ir" in args
        if has_file == has_inline:
            raise SandboxError(
                "INVALID_ARGUMENTS",
                "Provide exactly one of 'ir_file' or inline 'ir'",
            )
        ir_path: Optional[Path] = None
        if has_file:
            ir_path = self.sandbox.resolve_path(args["ir_file"], must_exist=True, expect_dir=False)
            try:
                ir_obj = _strict_json_loads(ir_path.read_text(encoding="utf-8"))
            except Exception as exc:
                raise SandboxError("INVALID_JSON", f"Failed to parse IR JSON: {exc}") from exc
            if not isinstance(ir_obj, dict):
                raise SandboxError("INVALID_JSON", "IR JSON root must be an object")
        else:
            ir_obj = copy.deepcopy(args["ir"])
            if not isinstance(ir_obj, dict):
                raise SandboxError("INVALID_ARGUMENTS", "Inline 'ir' must be a JSON object")

        base_dir: Optional[Path] = None
        if "base_dir" in args:
            base_dir = self.sandbox.resolve_path(args["base_dir"], must_exist=True, expect_dir=True)
        elif ir_path is not None:
            base_dir = ir_path.parent
        else:
            base_dir = self.sandbox.root
        return ir_obj, ir_path, base_dir

    def _tool_probe(self, _args: Dict[str, Any]) -> Dict[str, Any]:
        caps = probe_capabilities(redact_paths=True)
        return {
            "ok": True,
            "sci_fig_version": __version__,
            "mcp_protocol_version": self.protocol_version,
            **caps,
        }

    def _tool_validate(self, args: Dict[str, Any]) -> Dict[str, Any]:
        ir_obj, ir_path, base_dir = self._load_ir_source(args)
        with restrict_data_file_root(self.sandbox.root):
            errs = validate_ir_v1(ir_obj, base_dir=base_dir)
        valid = len(errs) == 0
        return {
            "ok": valid,
            "valid": valid,
            "ir_file": self.sandbox.to_rel_posix(ir_path) if ir_path is not None else None,
            "base_dir": self.sandbox.to_rel_posix(base_dir) if base_dir is not None else ".",
            "errors": [self.sandbox.sanitize_text(e) for e in errs],
        }

    def _tool_build(self, args: Dict[str, Any]) -> Dict[str, Any]:
        ir_obj, _ir_path, base_dir = self._load_ir_source(args)
        out_dir = self.sandbox.resolve_path(
            args["out_dir"],
            must_exist=False,
            expect_dir=True,
            allow_write=True,
            forbid_root=True,
        )
        backend = args.get("backend", "auto")
        quality = args.get("quality", "publication")
        samples_arg = args.get("samples")
        modality_arg = args.get("modality")

        eff_modality = modality_arg or ir_obj.get("visual_direction", {}).get("modality")
        if backend == "vector2d":
            if modality_arg in ("hybrid_3d", "full_3d"):
                raise ValueError(
                    f"BACKEND_MODALITY_CONFLICT backend='vector2d' conflicts with modality='{modality_arg}'"
                )
            if modality_arg in ("vector_2d", "2.5d"):
                ir_obj.setdefault("visual_direction", {})["modality"] = modality_arg
            elif eff_modality not in ("vector_2d", "2.5d"):
                ir_obj.setdefault("visual_direction", {})["modality"] = "vector_2d"
        elif eff_modality in ("vector_2d", "2.5d") and backend in ("blender", "ospray", "jolteon"):
            raise ValueError(
                f"BACKEND_MODALITY_CONFLICT backend='{backend}' conflicts with modality='{eff_modality}'"
            )
        elif modality_arg:
            ir_obj.setdefault("visual_direction", {})["modality"] = modality_arg

        with restrict_data_file_root(self.sandbox.root):
            # Pre-validate before creating out_dir or acquiring project lock
            pre_errs = validate_ir_v1(ir_obj, base_dir=base_dir)
            if pre_errs:
                raise ValueError("Figure IR v1 validation failed:\n" + "\n".join(pre_errs))

            with project_exclusive_lock(out_dir, timeout_sec=self.lock_timeout_sec):
                ir_file = out_dir / "figure_ir.json"
                expected_sha = file_sha256(ir_file) if ir_file.exists() else None
                bld_rp: Dict[str, Any] = {"quality": quality}
                if samples_arg is not None:
                    bld_rp["samples"] = int(samples_arg)
                res = compile_figure_v1(
                    ir_obj,
                    out_dir,
                    backend_tag=backend,
                    render_params=bld_rp,
                    base_dir=base_dir,
                    expected_ir_sha256=expected_sha,
                    allow_extensions=self.enable_extensions,
                    trust_mode="mcp",
                    approval_registry_path=self.approval_registry_path,
                )

        return {
            "ok": True,
            "project_dir": self.sandbox.to_rel_posix(out_dir),
            "svg_path": self.sandbox.to_rel_posix(Path(res["svg_path"])),
            "pptx_path": self.sandbox.to_rel_posix(Path(res["pptx_path"])),
            "ir_path": self.sandbox.to_rel_posix(Path(res["ir_path"])),
            "svg_sha256": res["svg_sha256"],
            "pptx_sha256": res["pptx_sha256"],
            "modality": res["modality"],
            "quality": res.get("quality", quality),
            "rendered_groups": res["rendered_groups"],
            "cached_groups": res["cached_groups"],
            "geometry_cached_groups": res.get("geometry_cached_groups", []),
            "anchor_canvas_mm": res["anchor_canvas_mm"],
            "hard_constraints": res["hard_constraints"],
            "compile_ms": res["compile_ms"],
        }

    def _relativize_edit_result(self, res: Dict[str, Any], project_dir: Path) -> Dict[str, Any]:
        out = copy.deepcopy(res)
        out["ok"] = True
        out["project_dir"] = self.sandbox.to_rel_posix(project_dir)
        if isinstance(out.get("compile"), dict):
            comp = out["compile"]
            for key in ("svg_path", "pptx_path", "ir_path"):
                if isinstance(comp.get(key), str):
                    comp[key] = self.sandbox.to_rel_posix(Path(comp[key]))
        return out

    def _tool_edit(self, args: Dict[str, Any]) -> Dict[str, Any]:
        project_dir = self.sandbox.resolve_path(
            args["project_dir"],
            must_exist=True,
            expect_dir=True,
            allow_write=True,
            forbid_root=True,
        )
        if not (project_dir / "figure_ir.json").is_file():
            raise SandboxError(
                "FILE_NOT_FOUND",
                f"figure_ir.json not found in project directory: {self.sandbox.to_rel_posix(project_dir)}",
            )
        base_dir: Optional[Path] = None
        if "base_dir" in args:
            base_dir = self.sandbox.resolve_path(args["base_dir"], must_exist=True, expect_dir=True)
        backend = args.get("backend", "auto")
        samples = args.get("samples")
        quality = args.get("quality")
        render_params: Optional[Dict[str, Any]] = {}
        if samples is not None:
            render_params["samples"] = int(samples)
        if quality is not None:
            render_params["quality"] = str(quality)
        if not render_params:
            render_params = None
        recompile = bool(args.get("recompile", True))
        dry_run = bool(args.get("dry_run", False))
        operations = copy.deepcopy(args["operations"])

        with restrict_data_file_root(self.sandbox.root):
            if dry_run:
                res = apply_incremental_edit(
                    project_dir,
                    operations,
                    recompile=recompile,
                    backend_tag=backend,
                    render_params=render_params,
                    base_dir=base_dir,
                    dry_run=True,
                    allow_extensions=self.enable_extensions,
                    trust_mode="mcp",
                    approval_registry_path=self.approval_registry_path,
                )
            else:
                with project_exclusive_lock(project_dir, timeout_sec=self.lock_timeout_sec):
                    res = apply_incremental_edit(
                        project_dir,
                        operations,
                        recompile=recompile,
                        backend_tag=backend,
                        render_params=render_params,
                        base_dir=base_dir,
                        dry_run=False,
                        allow_extensions=self.enable_extensions,
                        trust_mode="mcp",
                        approval_registry_path=self.approval_registry_path,
                    )
        return self._relativize_edit_result(res, project_dir)

    def _tool_lock(self, args: Dict[str, Any]) -> Dict[str, Any]:
        project_dir = self.sandbox.resolve_path(
            args["project_dir"],
            must_exist=True,
            expect_dir=True,
            allow_write=True,
            forbid_root=True,
        )
        if not (project_dir / "figure_ir.json").is_file():
            raise SandboxError(
                "FILE_NOT_FOUND",
                f"figure_ir.json not found in project directory: {self.sandbox.to_rel_posix(project_dir)}",
            )
        oid = str(args["object_id"]).strip()
        if not oid:
            raise SandboxError("INVALID_ARGUMENTS", "object_id must be a non-empty string")
        base_dir: Optional[Path] = None
        if "base_dir" in args:
            base_dir = self.sandbox.resolve_path(args["base_dir"], must_exist=True, expect_dir=True)

        with restrict_data_file_root(self.sandbox.root):
            with project_exclusive_lock(project_dir, timeout_sec=self.lock_timeout_sec):
                res = apply_incremental_edit(
                    project_dir,
                    [{"op": "lock", "object_id": oid}],
                    recompile=False,
                    base_dir=base_dir,
                    allow_extensions=self.enable_extensions,
                    trust_mode="mcp",
                    approval_registry_path=self.approval_registry_path,
                )
        return self._relativize_edit_result(res, project_dir)

    def _tool_unlock(self, args: Dict[str, Any]) -> Dict[str, Any]:
        project_dir = self.sandbox.resolve_path(
            args["project_dir"],
            must_exist=True,
            expect_dir=True,
            allow_write=True,
            forbid_root=True,
        )
        if not (project_dir / "figure_ir.json").is_file() and not (project_dir / ".locks.json").is_file():
            raise SandboxError(
                "FILE_NOT_FOUND",
                f"Project files not found in directory: {self.sandbox.to_rel_posix(project_dir)}",
            )
        oid = str(args["object_id"]).strip()
        if not oid:
            raise SandboxError("INVALID_ARGUMENTS", "object_id must be a non-empty string")

        with project_exclusive_lock(project_dir, timeout_sec=self.lock_timeout_sec):
            removed = unlock_out_of_band_object(project_dir, oid)
        if not removed:
            raise ValueError(f"UNLOCK_NOT_FOUND '{oid}' is not locked in {self.sandbox.to_rel_posix(project_dir)}")
        return {
            "ok": True,
            "status": "UNLOCKED",
            "project_dir": self.sandbox.to_rel_posix(project_dir),
            "object_id": oid,
        }

    def _tool_audit(self, args: Dict[str, Any]) -> Dict[str, Any]:
        project_dir = self.sandbox.resolve_path(args["project_dir"], must_exist=True, expect_dir=True)
        journal = args.get("journal", "custom")
        strict = bool(args.get("strict", False))
        base_dir: Optional[Path] = None
        if "base_dir" in args:
            base_dir = self.sandbox.resolve_path(args["base_dir"], must_exist=True, expect_dir=True)
        out_path: Optional[Path] = None
        if "out" in args:
            out_path = self.sandbox.resolve_path(
                args["out"],
                must_exist=False,
                expect_dir=False,
                allow_write=True,
                forbid_root=True,
            )
            self.sandbox.check_audit_out_not_protected(out_path, project_dir)

        with restrict_data_file_root(self.sandbox.root):
            report = audit_figure_project(project_dir, journal_preset=journal, base_dir=base_dir)
        clean_report = self.sandbox.sanitize_value(report)
        overall = clean_report.get("overall_status", "FAIL")
        passed = overall == "PASS" if strict else overall != "FAIL"
        payload: Dict[str, Any] = {
            "ok": passed,
            "passed": passed,
            "strict": strict,
            "project_dir": self.sandbox.to_rel_posix(project_dir),
            **clean_report,
        }
        if out_path is not None:
            atomic_write_text(out_path, json.dumps(payload, indent=2, ensure_ascii=False))
            payload["out_path"] = self.sandbox.to_rel_posix(out_path)
        return payload

    def _tool_analyze_ref(self, args: Dict[str, Any]) -> Dict[str, Any]:
        image_path = self.sandbox.resolve_path(args["image_path"], must_exist=True, expect_dir=False)
        max_colors = int(args.get("max_colors", 5))
        out_path: Optional[Path] = None
        if "out" in args:
            out_path = self.sandbox.resolve_path(
                args["out"],
                must_exist=False,
                expect_dir=False,
                allow_write=True,
                forbid_root=True,
            )
            if out_path.resolve(strict=False) == image_path.resolve(strict=False):
                raise SandboxError(
                    "PROTECTED_OUTPUT_PATH",
                    f"Output path '{self.sandbox.to_rel_posix(out_path)}' cannot overwrite input image",
                )
        skeleton_out: Optional[Path] = None
        if "skeleton_out" in args:
            skeleton_out = self.sandbox.resolve_path(
                args["skeleton_out"],
                must_exist=False,
                expect_dir=False,
                allow_write=True,
                forbid_root=True,
            )
            if skeleton_out.resolve(strict=False) == image_path.resolve(strict=False):
                raise SandboxError(
                    "PROTECTED_OUTPUT_PATH",
                    f"Output path '{self.sandbox.to_rel_posix(skeleton_out)}' cannot overwrite input image",
                )
            if out_path is not None and skeleton_out.resolve(strict=False) == out_path.resolve(strict=False):
                raise SandboxError(
                    "PROTECTED_OUTPUT_PATH",
                    "skeleton_out and out must use separate paths",
                )

        brief = analyze_reference_image(image_path, max_colors=max_colors)
        clean_brief = self.sandbox.sanitize_value(brief)
        payload: Dict[str, Any] = {
            "ok": True,
            "image_path": self.sandbox.to_rel_posix(image_path),
            **clean_brief,
        }
        if skeleton_out is not None:
            canvas_preset = str(args.get("canvas_preset", "nature_double"))
            skeleton = extract_layout_skeleton(
                image_path,
                canvas_preset=canvas_preset,
                max_colors=max_colors,
            )
            write_layout_skeleton_yaml(skeleton, skeleton_out)
            payload["skeleton_out"] = self.sandbox.to_rel_posix(skeleton_out)
            payload["canvas_preset"] = canvas_preset
        if out_path is not None:
            atomic_write_text(out_path, json.dumps(payload, indent=2, ensure_ascii=False))
            payload["out_path"] = self.sandbox.to_rel_posix(out_path)
        return payload

    def _tool_export(self, args: Dict[str, Any]) -> Dict[str, Any]:
        project_dir = self.sandbox.resolve_path(
            args["project_dir"],
            must_exist=True,
            expect_dir=True,
            allow_write=True,
        )
        out_dir: Optional[Path] = None
        if "out_dir" in args:
            out_dir = self.sandbox.resolve_path(
                args["out_dir"],
                must_exist=False,
                expect_dir=True,
                allow_write=True,
                forbid_root=True,
            )
            assets_res = (project_dir / "assets").resolve()
            if out_dir == assets_res or out_dir.is_relative_to(assets_res):
                raise SandboxError("SANDBOX_VIOLATION", "export out_dir cannot target project assets/")
        formats = args.get("formats") or ["pdf", "png", "tiff"]
        dpi = int(args.get("dpi", 300))
        allow_draft = bool(args.get("allow_draft", False))
        res = export_figure_project(
            project_dir,
            formats=formats,
            dpi=dpi,
            out_dir=out_dir,
            lock_timeout_sec=self.lock_timeout_sec,
            allow_draft=allow_draft,
        )
        return {
            "ok": True,
            "project_dir": self.sandbox.to_rel_posix(project_dir),
            "out_dir": self.sandbox.to_rel_posix(Path(res["out_dir"])),
            "manifest_path": self.sandbox.to_rel_posix(Path(res["manifest_path"])),
            "source_svg_sha256": res["source_svg_sha256"],
            "canvas_mm": res["canvas_mm"],
            "dpi": res["dpi"],
            "formats": res["formats"],
            "outputs": res["outputs"],
        }

    def _resolve_spec_file(self, raw: str) -> Path:
        return self.sandbox.resolve_path(raw, must_exist=True, expect_dir=False)

    def _resolve_output_dir(self, raw: str) -> Path:
        return self.sandbox.resolve_path(raw, must_exist=False, expect_dir=True, allow_write=True, forbid_root=True)

    def _resolve_paper_style_arg(self, value: Any) -> Any:
        if value is None:
            return None
        from sci_fig.paper_style import BUILTIN_PAPER_STYLES
        if isinstance(value, str) and value in BUILTIN_PAPER_STYLES:
            return value
        if isinstance(value, str):
            return self.sandbox.resolve_path(value, must_exist=True, expect_dir=False)
        raise SandboxError("INVALID_ARGUMENTS", "paper_style must be a built-in name or workspace-relative YAML/JSON file")

    def _relativize_value(self, obj: Any) -> Any:
        if isinstance(obj, Path):
            return self.sandbox.to_rel_posix(obj)
        if isinstance(obj, str) and obj:
            cand = Path(obj)
            if cand.is_absolute():
                try:
                    res = cand.resolve(strict=False)
                except OSError:
                    res = None
                if res is not None and (res == self.sandbox.root or res.is_relative_to(self.sandbox.root)):
                    return self.sandbox.to_rel_posix(res)
            return self.sandbox.sanitize_text(obj)
        if isinstance(obj, list):
            return [self._relativize_value(item) for item in obj]
        if isinstance(obj, tuple):
            return [self._relativize_value(item) for item in obj]
        if isinstance(obj, dict):
            return {self.sandbox.sanitize_text(str(k)): self._relativize_value(v) for k, v in obj.items()}
        return obj

    def _high_level_result(self, result: Dict[str, Any], out_dir: Path) -> Dict[str, Any]:
        """Keep high-level responses workspace-relative and free of host paths."""
        payload = self._relativize_value(result)
        if not isinstance(payload, dict):
            payload = {"result": payload}
        payload["ok"] = True
        payload["out_dir"] = self.sandbox.to_rel_posix(out_dir)
        return payload

    def _tool_short_build(self, kind: str, args: Dict[str, Any]) -> Dict[str, Any]:
        spec_path = self._resolve_spec_file(args["spec_file"])
        out_dir = self._resolve_output_dir(args["out_dir"])
        changes = tuple(args.get("changes", ()))
        with restrict_data_file_root(self.sandbox.root):
            if kind == "asset":
                from sci_fig.modeling import build_asset
                result = build_asset(spec_path, out_dir, quality=args.get("quality"), style=args.get("style"),
                                     changes=changes, samples=args.get("samples"),
                                     paper_style=self._resolve_paper_style_arg(args.get("paper_style")))
            else:
                from sci_fig.flow_specs import build_flow
                write_back = bool(args.get("write_back", False))
                if write_back:
                    self.sandbox.resolve_path(
                        args["spec_file"],
                        must_exist=True,
                        expect_dir=False,
                        allow_write=True,
                        forbid_root=True,
                    )
                result = build_flow(spec_path, out_dir, quality=args.get("quality", "final"), style=args.get("style"),
                                    changes=changes, samples=args.get("samples"),
                                    paper_style=self._resolve_paper_style_arg(args.get("paper_style")),
                                    debug_grid=bool(args.get("debug_grid", False)),
                                    autofix=bool(args.get("autofix", False)),
                                    write_back=write_back,
                                    journal=args.get("journal", "nature_double"))
        return self._high_level_result(result, out_dir)

    def _tool_short_explore(self, kind: str, args: Dict[str, Any]) -> Dict[str, Any]:
        spec_path = self._resolve_spec_file(args["spec_file"])
        out_dir = self._resolve_output_dir(args["out_dir"])
        with restrict_data_file_root(self.sandbox.root):
            from sci_fig.explore import explore_asset, explore_flow
            fn = explore_asset if kind == "asset" else explore_flow
            result = fn(spec_path, out_dir, vary=args.get("vary", "style" if kind == "asset" else "palette"),
                        variants=args.get("variants"), paper_style=self._resolve_paper_style_arg(args.get("paper_style")),
                        changes=tuple(args.get("changes", ())), samples=args.get("samples"))
        return self._high_level_result(result, out_dir)

    def _tool_short_pick(self, kind: str, args: Dict[str, Any]) -> Dict[str, Any]:
        explore_dir = self.sandbox.resolve_path(args["explore_dir"], must_exist=True, expect_dir=True)
        out_dir = self._resolve_output_dir(args["out_dir"])
        save_style = None
        if "save_style" in args:
            save_style = self.sandbox.resolve_path(args["save_style"], must_exist=False, expect_dir=False,
                                                   allow_write=True, forbid_root=True)
        with restrict_data_file_root(self.sandbox.root):
            from sci_fig.explore import pick_variant
            result = pick_variant(explore_dir, args["choice"], out_dir, quality=args.get("quality", "final"),
                                  style=args.get("style"), paper_style=self._resolve_paper_style_arg(args.get("paper_style")),
                                  changes=tuple(args.get("changes", ())), samples=args.get("samples"),
                                  save_style=save_style, kind=kind)
        return self._high_level_result(result, out_dir)

    def _tool_short_history(self, kind: str, args: Dict[str, Any]) -> Dict[str, Any]:
        out_dir = self.sandbox.resolve_path(args["out_dir"], must_exist=True, expect_dir=True)
        from sci_fig.history import list_history
        records = [r for r in list_history(out_dir) if r.get("kind") == kind]
        return {"ok": True, "out_dir": self.sandbox.to_rel_posix(out_dir), "revisions": self.sandbox.sanitize_value(records)}

    def _tool_short_revert(self, kind: str, args: Dict[str, Any]) -> Dict[str, Any]:
        out_dir = self.sandbox.resolve_path(args["out_dir"], must_exist=True, expect_dir=True, allow_write=True,
                                            forbid_root=True)
        with restrict_data_file_root(self.sandbox.root):
            from sci_fig.history import revert_project
            result = revert_project(out_dir, args["rev"], kind=kind, quality=args.get("quality"), samples=args.get("samples"))
        return self._high_level_result(result, out_dir)

    def _tool_paper_build(self, args: Dict[str, Any]) -> Dict[str, Any]:
        manifest = self._resolve_spec_file(args["paper_yaml"])
        out_dir = self._resolve_output_dir(args["out_dir"])
        paper_style = self._resolve_paper_style_arg(args.get("paper_style"))
        with restrict_data_file_root(self.sandbox.root):
            from sci_fig.paper_set import build_paper
            result = build_paper(manifest, out_dir, quality=args.get("quality"), paper_style=paper_style,
                                 only=args.get("only"), samples=args.get("samples"))
        return self._high_level_result(result, out_dir)

    def _tool_list_models(self, _args: Dict[str, Any]) -> Dict[str, Any]:
        from sci_fig.asset_specs import (COMPOSITE_ITEM_COMMON, COMPOSITE_ITEM_PARAMETERS, EDITORIAL_ITEM_PARAMETERS, MODELS,
                                         SCHEMATIC_ITEM_KINDS, STYLE_PRESETS)
        from sci_fig.flow_specs import FLOW_LAYOUTS
        from sci_fig.paper_style import (BUILTIN_PAPER_STYLES, FINISH_PRESETS, JOURNAL_2D_PALETTES,
                                         JOURNAL_STYLES, LIGHTING_MOODS)
        from sci_fig.backends.open_assets import IMAGE_FIELDS, MESH_FIELDS
        open_models = ["image", "photo", "mesh", "plot_svg", "crystal"]
        parameters = {
            "image": IMAGE_FIELDS.split()+["evidence_type"],
            "photo": IMAGE_FIELDS.split()+["evidence_type"],
            "mesh": MESH_FIELDS.split(),
            "beaker": ["liquid_fill", "liquid_color", "particles", "vortex", "stirrer", "graduations", "dropper"],
            "tube_furnace": ["coils", "direction", "body_color", "sample_color"],
            "core_shell_particle": ["core", "shell", "cutaway"],
            "porous_sphere": ["radius", "porosity", "pore_radius", "hollow", "morphology", "color", "cutaway"],
            "nanosheet": ["layers", "layer_gap", "wrinkle_amplitude", "curl", "loading", "particle_radius", "color", "metal_color"],
            "crystal": ["cif", "source", "supercell", "defect", "site", "polyhedra", "element_colors"],
            "interface": ["film_thickness", "grains", "ion_radius", "ion_color", "electrode_color", "film_color", "liquid_color"],
            "layered_device": ["layers", "scatter", "cutaway", "zoom"],
            "nanocarrier": ["core", "shell", "cutaway", "cargo", "cargo_color", "ligands", "ligand_color", "release"],
            "cell_membrane": ["organic_style", "undulation", "endocytosis_pit", "n_lipids", "head_color", "tail_color"],
            "separation_membrane": ["layers", "pore_rows", "pore_cols", "pore_radius", "contaminants", "water_count", "liquid_color"],
            "nanorod_array": ["grid", "shape", "spacing", "height", "color", "base_color"],
            "band_diagram": ["layers", "y_label", "y_min", "y_max", "y_step"],
            "energy_diagram": ["states", "pathways", "y_label", "y_range"],
            "catalytic_cycle": ["steps", "metal_color", "nitrogen_color", "carbon_color", "oxygen_color", "hydrogen_color", "arc_color", "accent_color"],
            "plot_svg": ["svg_file", "plotting_tool", "background", "preserve_aspect"],
            "molecule": ["smiles", "atoms", "bonds", "display", "highlight_atoms", "highlight_bonds"],
            "schematic_scene": ["items", "title"],
        }
        return {"open_asset_models": open_models,
                "builtin_quick_primitives": sorted(set(MODELS) - set(open_models)),
                "description": "Freely combine external images, photos, meshes, data, and optional primitives. Manual design review needs no YAML.",
                "open_workflow_helpers": {
                    "init": "scidrawing init <folder> (MCP: figure_init with source_dir) scaffolds a free_canvas flow.yaml from images, SVGs, meshes, and CIFs.",
                    "import": "scidrawing import <draft.pptx> --out <dir> (MCP: figure_init with pptx_file) imports PowerPoint drafts into editable free_canvas YAML.",
                    "sync": "scidrawing sync <edited.pptx> --to flow.yaml (MCP: figure_sync mode='pptx_sync') syncs moved shapes and edited text back into YAML preserving comments.",
                    "preview": "scidrawing preview flow.yaml starts a localhost live-reload SVG inspector, anchor picker, and drag-to-edit editor.",
                    "mesh_shoot": "scidrawing mesh shoot <mesh> --out <dir> (MCP: figure_sync mode='mesh_shoot') renders multi-view transparent Cycles studio PNGs and contact sheets.",
                    "autofix": "scidrawing flow build --autofix [--write-back] (MCP: figure_compose) deterministically resolves overlay collisions, bounds, and minimum font floors.",
                    "deliver": "scidrawing deliver <flow.yaml> --out <dir> [--sync edited.pptx] [--manifest text_manifest.json] --strict (MCP: figure_deliver) executes atomic rebuild, audit, SVG geometry QA, text truth verification, and 5-format hash-verified export.",
                    "image_prep": "image/photo assets support auto_trim, remove_bg, background_color, and text-residue screening via sci_fig.backends.image_prep.",
                },
                "review_external_figure": {"figure_file": "workspace-relative project directory, PNG/JPEG/TIFF/WebP, PDF, SVG or PPTX",
                                           "options": ["journal", "target_width_mm"]},
                "canvas": {"font_family": ["Arial", "Helvetica", "Times New Roman", "Calibri", "DejaVu Sans", "DejaVu Serif"],
                           "cjk_font_family": ["SimSun", "Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Noto Serif CJK SC", "Songti SC", "PingFang SC"],
                           "layouts": ["free_canvas", "free_grid", "mechanism_canvas"],
                           "canvas_presets": {"nature_single": [89, 70], "nature_double": [183, 105], "thesis_a4": [150, 95], "slide_16x9": [338.67, 190.5]},
                           "step": ["unit", "x", "y", "w", "h", "z_index", "callouts"],
                           "anchor": {"ref": "step.id", "at": [0.5,0.5], "offset_mm": [0,0]},
                           "preview": "flow build --debug-grid writes debug_grid.jpg only",
                           "overlay_parameters": {
                               "elbow_callout": ["target","elbow","end","side","text","dot","arrow"],
                               "legend": ["pos","entries","direction","cols","bg_color","bg_opacity","border_color","corner_radius_mm"],
                               "colorbar": ["pos","w_mm","h_mm","orientation","stops","ticks","title","unit"],
                               "zoom_connector": ["from_box","to_ref","box_color","dashed"],
                               "common": ["id", "unit", "z_index", "color", "width_pt", "text", "font_size_pt", "bold", "halo", "label_offset_mm"],
                               "text": ["pos", "align", "line_spacing", "w_mm", "bg_color", "bg_opacity", "border_color", "border_width_pt", "corner_radius_mm", "pad_mm", "cjk_font_family"],
                               "arrow": ["from", "to", "dashed", "bidirectional", "bend_mm", "head_size", "label_offset_mm"],
                               "divider": ["from", "to", "dashed"],
                               "box": ["pos", "w", "h", "corner_radius_mm", "dashed", "fill", "fill_opacity"],
                               "ring": ["pos", "r", "rx", "ry", "fill", "fill_opacity", "dashed"],
                               "scale_bar": ["pos", "length_mm", "label", "bar_height_mm", "position", "bg_color", "bg_opacity"]},
                           "overlays": ["text", "arrow", "box", "divider", "ring", "scale_bar", "elbow_callout", "legend", "colorbar", "zoom_connector"]},
                "ok": True, "models": sorted(MODELS.keys()), "generators": dict(MODELS),
                "styles": dict(STYLE_PRESETS), "flow_layouts": list(FLOW_LAYOUTS),
                "flow_layout_parameters": {"continuous_process": {"asset_model": "schematic_scene",
                                                                   "step_parameters": ["stage_color", "arrow"]}},
                "connection_parameters": {"curved_arrow": {"bend_mm": {"default": -5.5, "minimum": -40, "maximum": 40}}},
                "schematic_item_kinds": list(SCHEMATIC_ITEM_KINDS),
                "schematic_item_parameters": {"vessel_2d": ["liquid_fill", "liquid_color"],
                                              "photon_wave": ["label"], "nanoparticle_2d": ["label"],
                                              "energy_level_mini": [], "text_callout": ["text", "align", "font_pt", "bold", "bg_color", "border_color"],
                                              "reaction_profile_mini": ["levels", "heights", "level_heights", "barrier_heights", "y_label", "font_pt"],
                                               "transfer_arc": ["x1", "y1", "x2", "y2", "bend", "bend_mm", "dashed", "label", "font_pt"],
                                               **{kind: [*COMPOSITE_ITEM_COMMON, *fields]
                                                  for kind, fields in COMPOSITE_ITEM_PARAMETERS.items()},
                                               **{kind: ["x", "y", "w", "h", *fields]
                                                  for kind, fields in EDITORIAL_ITEM_PARAMETERS.items()}},
                "journal_styles": list(JOURNAL_STYLES), "paper_styles": list(BUILTIN_PAPER_STYLES),
                "journal_2d_palettes": JOURNAL_2D_PALETTES,
                "finish_presets": list(FINISH_PRESETS), "lighting_moods": list(LIGHTING_MOODS),
                "parameters": parameters, "modalities": ["vector_2d", "2.5d", "hybrid_3d", "full_3d"],
                "limits": {"explore_variants_max": 6, "history_revisions_max": 10}}

    def _tool_inspect_render(self, args: Dict[str, Any]) -> Dict[str, Any]:
        out_dir = self.sandbox.resolve_path(args["out_dir"], must_exist=True, expect_dir=True, allow_write=True,
                                            forbid_root=True)
        if "image" in args:
            raw_img = args["image"]
            try:
                image = self.sandbox.resolve_path(raw_img, must_exist=True, expect_dir=False)
            except SandboxError as exc:
                if exc.code == "FILE_NOT_FOUND" and not Path(raw_img).is_absolute():
                    image = self.sandbox.resolve_path(str(out_dir / raw_img), must_exist=True, expect_dir=False)
                else:
                    raise
            if not (image == out_dir or image.is_relative_to(out_dir)):
                raise SandboxError("PATH_OUTSIDE_WORKSPACE", "inspect_render image must be inside out_dir")
        else:
            ir_dpi_cand: list[str] = []
            ir_path = self.sandbox.resolve_path(str(out_dir / "figure_ir.json"), expect_dir=False)
            if ir_path.is_file():
                try:
                    loaded_ir = json.loads(ir_path.read_text(encoding="utf-8"))
                    meta_obj = loaded_ir.get("meta") if isinstance(loaded_ir, dict) else None
                    raw_dpi = meta_obj.get("dpi") if isinstance(meta_obj, dict) else None
                    if isinstance(raw_dpi, int) and not isinstance(raw_dpi, bool) and raw_dpi > 0:
                        ir_dpi_cand.append(f"figure_{raw_dpi}dpi.png")
                except (OSError, ValueError, TypeError):
                    pass
            dyn_pngs = sorted(p.name for p in out_dir.glob("figure_*dpi.png") if p.is_file())
            candidates = (*ir_dpi_cand, "figure.png", "figure_300dpi.png", *dyn_pngs, "asset.png", "asset_preview.png", "figure_preview.png")
            image = None
            for name in dict.fromkeys(candidates):
                candidate = self.sandbox.resolve_path(str(out_dir / name), expect_dir=False)
                if candidate.is_file():
                    image = candidate
                    break
            if image is None:
                raise FileNotFoundError("No figure_300dpi.png, asset.png, or figure.png found in out_dir")
            if not image.is_relative_to(out_dir):
                raise SandboxError("PATH_OUTSIDE_WORKSPACE", "inspect_render image must be inside out_dir")
        rel_out = self.sandbox.to_rel_posix(out_dir)
        destinations = {}
        for key, name in (("inspection_image", "inspect_render.jpg"), ("report_path", "inspect_render.json")):
            destination = self.sandbox.resolve_path(str(out_dir / name), expect_dir=False, allow_write=True)
            self.sandbox.check_audit_out_not_protected(destination, out_dir)
            if destination.parent != out_dir or destination.name != name or destination == image:
                raise SandboxError("PROTECTED_OUTPUT_PATH", "Inspection output overlaps the input or leaves out_dir")
            destinations[key] = destination
        with project_exclusive_lock(out_dir, timeout_sec=self.lock_timeout_sec):
            with TemporaryDirectory(prefix=".inspect-", dir=out_dir) as temp:
                staging = Path(temp)
                report = inspect_render_image(image, staging)
                atomic_commit_files({p: (staging / p.name).read_bytes() for p in destinations.values()},
                                    lock_dir=out_dir, _already_locked=True)
        report["out_dir"] = rel_out
        report["source_path"] = self.sandbox.to_rel_posix(image)
        report.update({key: self.sandbox.to_rel_posix(path) for key, path in destinations.items()})
        return self.sandbox.sanitize_value({"ok": True, **report})

    def _tool_critique_figure(self, args: Dict[str, Any], *, _check_svg_geometry: bool = False) -> Dict[str, Any]:
        for key in ("out_dir", "image"):
            if key in args:
                self._require_workspace_relative(args[key], key)
        project = self.sandbox.resolve_path(args["out_dir"], must_exist=True, expect_dir=True,
                                            allow_write=True, forbid_root=True)
        owner = self.sandbox.owner_root(project)
        rel = self.sandbox.to_rel_posix(project)
        ir = self.sandbox.resolve_path(str(project / "figure_ir.json"), expect_dir=False)
        audit = None
        if ir.is_file():
            # Audit opens these project files by their conventional names.
            for filename in (".locks.json", "figure_editable.svg", "figure_editable.pptx", "exports/export_manifest.json", "export_manifest.json"):
                self.sandbox.resolve_path(str(project / filename), expect_dir=False)
            with restrict_data_file_root(owner):
                audit = audit_figure_project(
                    project,
                    journal_preset=args.get("journal", "custom"),
                    check_svg_geometry=_check_svg_geometry,
                )
        inspection = self._tool_inspect_render({key: args[key] for key in ("out_dir", "image") if key in args})
        actions = []
        for issue in inspection["issues"] + (audit["issues"] if audit else []):
            if issue["severity"] not in ("error", "warning"):
                continue
            message = issue.get("message_zh")
            if not message:
                advice = _CRITIQUE_LAYER_ZH.get(issue.get("layer"), "检查此项并重新构建")
                detail = issue.get("message", "")
                message = f"{advice}。{detail}"
            actions.append({"code": issue["code"], "message_zh": message,
                            "suggested_patch": issue.get("suggested_patch") or {"hint": message}})
        verdict = "PASS" if not actions and (audit is None or audit["overall_status"] == "PASS") else "NEEDS_REVISION"
        return {"ok": True, "verdict": verdict, "out_dir": rel, "inspection": inspection,
                "audit": audit, "recommended_actions": actions}

    def _require_workspace_relative(self, raw: str, field: str) -> None:
        if len(self.sandbox.roots) > 1:
            self.sandbox.resolve_path(raw)
            return
        if Path(raw).is_absolute() or PureWindowsPath(raw).anchor:
            raise SandboxError("PATH_OUTSIDE_WORKSPACE", f"{field} must be workspace-relative")

    def _tool_figure_init(self, args: Dict[str, Any]) -> Dict[str, Any]:
        sources = [k for k in ("source_dir", "pptx_file", "ref_image") if k in args]
        if len(sources) != 1:
            raise SandboxError(
                "INVALID_ARGUMENTS",
                "Provide exactly one of 'source_dir', 'pptx_file', or 'ref_image'",
            )
        mode_key = sources[0]
        self._require_workspace_relative(args["out_path"], "out_path")
        self._require_workspace_relative(args[mode_key], mode_key)

        raw_out = args["out_path"]
        out_is_yaml = raw_out.lower().endswith((".yaml", ".yml"))
        journal = str(args.get("journal", "nature_double"))
        build_preview = bool(args.get("build_preview", False))

        raw_ps = args.get("paper_style")
        resolved_ps: Any = None
        if raw_ps is not None:
            from sci_fig.paper_style import BUILTIN_PAPER_STYLES
            if raw_ps in BUILTIN_PAPER_STYLES:
                resolved_ps = raw_ps
            else:
                self._require_workspace_relative(raw_ps, "paper_style")
                resolved_ps = self.sandbox.resolve_path(raw_ps, must_exist=True, expect_dir=False)

        if mode_key == "source_dir":
            from sci_fig.pptx_bridge import init_from_folder

            src_dir = self.sandbox.resolve_path(args["source_dir"], must_exist=True, expect_dir=True)
            owner = self.sandbox.owner_root(src_dir)
            for entry in src_dir.iterdir():
                if entry.is_symlink():
                    target = entry.resolve(strict=False)
                    if not (target == owner or target.is_relative_to(owner)):
                        raise SandboxError(
                            "SYMLINK_ESCAPE",
                            f"Symlink '{entry.name}' in source_dir escapes workspace boundary",
                        )
            if out_is_yaml:
                out_yaml = self.sandbox.resolve_path(
                    raw_out, must_exist=False, expect_dir=False, allow_write=True, forbid_root=True
                )
            else:
                out_dir = self.sandbox.resolve_path(
                    raw_out, must_exist=False, expect_dir=True, allow_write=True, forbid_root=True
                )
                out_yaml = self.sandbox.resolve_path(
                    str(out_dir / "flow.yaml"),
                    must_exist=False,
                    expect_dir=False,
                    allow_write=True,
                    forbid_root=True,
                )
            ps_for_yaml: Optional[str] = None
            if isinstance(resolved_ps, Path):
                try:
                    ps_for_yaml = resolved_ps.relative_to(out_yaml.parent.resolve()).as_posix()
                except ValueError:
                    ps_for_yaml = self.sandbox.to_rel_posix(resolved_ps)
            elif isinstance(resolved_ps, str):
                ps_for_yaml = resolved_ps
            with restrict_data_file_root(owner):
                res = init_from_folder(
                    src_dir,
                    out_yaml=out_yaml,
                    journal=journal,
                    paper_style=ps_for_yaml,
                    cols=args.get("cols"),
                    font_pair=args.get("font_pair"),
                    build_preview=build_preview,
                )
            return {"ok": True, "mode": "folder", **self._relativize_value(res)}

        if mode_key == "pptx_file":
            from sci_fig.flow_specs import build_flow
            from sci_fig.pptx_bridge import import_from_pptx

            pptx_path = self.sandbox.resolve_path(args["pptx_file"], must_exist=True, expect_dir=False)
            if out_is_yaml:
                out_yaml_cand = self.sandbox.resolve_path(
                    raw_out, must_exist=False, expect_dir=False, allow_write=True, forbid_root=True
                )
                out_dir = out_yaml_cand.parent
                if out_dir == self.sandbox.root:
                    raise SandboxError(
                        "WORKSPACE_ROOT_FORBIDDEN",
                        "pptx_file import target directory cannot be the workspace root itself",
                    )
            else:
                out_dir = self.sandbox.resolve_path(
                    raw_out, must_exist=False, expect_dir=True, allow_write=True, forbid_root=True
                )
            ps_for_yaml = None
            if isinstance(resolved_ps, Path):
                try:
                    ps_for_yaml = resolved_ps.relative_to(out_dir.resolve()).as_posix()
                except ValueError:
                    ps_for_yaml = self.sandbox.to_rel_posix(resolved_ps)
            elif isinstance(resolved_ps, str):
                ps_for_yaml = resolved_ps
            with restrict_data_file_root(self.sandbox.root):
                res = import_from_pptx(
                    pptx_path,
                    out_dir,
                    journal=journal,
                    paper_style=ps_for_yaml,
                )
                if build_preview:
                    proj_dir = out_dir / "figure.project"
                    build_res = build_flow(Path(res["flow_yaml"]), proj_dir, quality="preview")
                    res["preview_project"] = str(proj_dir)
                    res["build_result"] = build_res
            return {
                "ok": True,
                "mode": "pptx",
                "out_dir": self.sandbox.to_rel_posix(out_dir),
                **self._relativize_value(res),
            }

        # mode_key == "ref_image"
        from sci_fig.paper_style import reference_brief_to_paper_style, save_paper_style

        ref_path = self.sandbox.resolve_path(args["ref_image"], must_exist=True, expect_dir=False)
        if out_is_yaml:
            skeleton_yaml = self.sandbox.resolve_path(
                raw_out, must_exist=False, expect_dir=False, allow_write=True, forbid_root=True
            )
            style_name = "reference_paper_style.yaml" if skeleton_yaml.name == "paper_style.yaml" else "paper_style.yaml"
            rel_parent = self.sandbox.to_rel_posix(skeleton_yaml.parent)
            style_rel = style_name if rel_parent == "." else f"{rel_parent}/{style_name}"
            paper_style_yaml = self.sandbox.resolve_path(
                style_rel, must_exist=False, expect_dir=False, allow_write=True, forbid_root=True
            )
        else:
            out_dir = self.sandbox.resolve_path(
                raw_out, must_exist=False, expect_dir=True, allow_write=True, forbid_root=True
            )
            rel_dir = self.sandbox.to_rel_posix(out_dir)
            skeleton_yaml = self.sandbox.resolve_path(
                f"{rel_dir}/flow.yaml", must_exist=False, expect_dir=False, allow_write=True, forbid_root=True
            )
            paper_style_yaml = self.sandbox.resolve_path(
                f"{rel_dir}/paper_style.yaml", must_exist=False, expect_dir=False, allow_write=True, forbid_root=True
            )

        if skeleton_yaml.resolve(strict=False) == ref_path.resolve(strict=False) or (
            paper_style_yaml.resolve(strict=False) == ref_path.resolve(strict=False)
        ):
            raise SandboxError("PROTECTED_OUTPUT_PATH", "Output path cannot overwrite input reference image")

        canvas_preset = journal
        brief = analyze_reference_image(ref_path)
        ps = reference_brief_to_paper_style(brief)
        save_paper_style(paper_style_yaml, ps)
        skeleton = extract_layout_skeleton(ref_path, canvas_preset=canvas_preset)
        write_layout_skeleton_yaml(skeleton, skeleton_yaml)
        return self._relativize_value(
            {
                "ok": True,
                "mode": "ref_image",
                "ref_image": self.sandbox.to_rel_posix(ref_path),
                "flow_yaml": self.sandbox.to_rel_posix(skeleton_yaml),
                "paper_style_yaml": self.sandbox.to_rel_posix(paper_style_yaml),
                "canvas_preset": canvas_preset,
                "canvas_mm": skeleton["canvas_mm"],
                "panels_mm": skeleton["panels_mm"],
                "palette": skeleton["palette"],
                "palette_cvd_check": skeleton["palette_cvd_check"],
                "reference_brief": brief,
            }
        )

    def _build_compact_visual_critique(
        self,
        out_dir: Path,
        preview_png: Path,
        audit_report: Optional[Dict[str, Any]],
        inspection_report: Optional[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Extract top-5 highest-severity compact issues with optional `region_mm` and up to 3 crop PNGs."""
        from PIL import Image
        from sci_fig.compositor.open_canvas import mark_bounds

        raw_issues: List[Dict[str, Any]] = []
        if isinstance(audit_report, dict):
            raw_issues.extend(
                i for i in audit_report.get("issues", [])
                if isinstance(i, dict) and i.get("severity") in ("error", "warning")
            )
        if isinstance(inspection_report, dict):
            raw_issues.extend(
                i for i in inspection_report.get("issues", [])
                if isinstance(i, dict) and i.get("severity") in ("error", "warning")
            )

        canvas_w, canvas_h = 0.0, 0.0
        target_regions: Dict[str, List[float]] = {}
        ir_path = out_dir / "figure_ir.json"
        if ir_path.is_file():
            try:
                ir = json.loads(ir_path.read_text(encoding="utf-8"))
                meta = ir.get("meta") if isinstance(ir, dict) else {}
                cm = meta.get("canvas_mm") if isinstance(meta, dict) else {}
                canvas_w = float(cm.get("width", 0.0) or 0.0)
                canvas_h = float(cm.get("height", 0.0) or 0.0)
                fig_font = meta.get("font_family", "Arial") if isinstance(meta, dict) else "Arial"
                fig_cjk = meta.get("cjk_font_family") if isinstance(meta, dict) else None
                for node in ir.get("layout", {}).get("nodes", []):
                    if not isinstance(node, dict) or not node.get("node_id"):
                        continue
                    try:
                        nx, ny, nw, nh = (
                            float(node["x_mm"]),
                            float(node["y_mm"]),
                            float(node["w_mm"]),
                            float(node["h_mm"]),
                        )
                        target_regions[str(node["node_id"])] = [nx, ny, nx + nw, ny + nh]
                    except (KeyError, TypeError, ValueError):
                        pass
                for ov in ir.get("layout", {}).get("overlays", []):
                    if not isinstance(ov, dict) or not ov.get("id"):
                        continue
                    oid = str(ov["id"])
                    try:
                        if ov.get("text") or ov.get("label"):
                            bb = mark_bounds(ov, fig_font, cjk_font=fig_cjk)
                            target_regions[oid] = [float(v) for v in bb]
                            target_regions[f"{oid}_text"] = [float(v) for v in bb]
                        elif all(k in ov for k in ("x_mm", "y_mm", "w_mm", "h_mm")):
                            x0, y0 = float(ov["x_mm"]), float(ov["y_mm"])
                            target_regions[oid] = [x0, y0, x0 + float(ov["w_mm"]), y0 + float(ov["h_mm"])]
                    except Exception:
                        pass
            except Exception:
                pass

        def _rect_dict_to_list(rd: Any) -> Optional[List[float]]:
            if not isinstance(rd, dict):
                return None
            if not all(k in rd for k in ("x0", "y0", "x1", "y1")):
                return None
            try:
                vals = [float(rd["x0"]), float(rd["y0"]), float(rd["x1"]), float(rd["y1"])]
            except (TypeError, ValueError):
                return None
            return vals if all(math.isfinite(v) for v in vals) else None

        def _union_boxes(boxes: List[List[float]]) -> Optional[List[float]]:
            if not boxes:
                return None
            return [
                round(min(b[0] for b in boxes), 2),
                round(min(b[1] for b in boxes), 2),
                round(max(b[2] for b in boxes), 2),
                round(max(b[3] for b in boxes), 2),
            ]

        def _extract_region(item: Dict[str, Any]) -> Optional[List[float]]:
            patch = item.get("suggested_patch") if isinstance(item.get("suggested_patch"), dict) else {}
            boxes: List[List[float]] = []
            for key in ("bbox_mm", "bbox_a_mm", "bbox_b_mm", "container_bbox_mm", "line_bbox_a_mm", "line_bbox_b_mm"):
                b = _rect_dict_to_list(patch.get(key))
                if b is not None:
                    boxes.append(b)
            for span_key in ("span_a", "span_b"):
                sp = patch.get(span_key)
                if isinstance(sp, dict):
                    b = _rect_dict_to_list(sp.get("bbox_mm"))
                    if b is not None:
                        boxes.append(b)
            if boxes:
                return _union_boxes(boxes)
            tid = str(item.get("target_id") or "")
            if tid in target_regions:
                return [round(v, 2) for v in target_regions[tid]]
            if "<->" in tid:
                parts = [p.strip() for p in tid.split("<->") if p.strip()]
                found = [target_regions[p] for p in parts if p in target_regions]
                if found:
                    return _union_boxes(found)
            return None

        spatial_codes = {
            "SVG_TEXT_CLIPPED_CANVAS",
            "SVG_TEXT_OVERLAP",
            "SVG_TEXT_OVERFLOWS_CONTAINER",
            "SVG_SCRIPT_LINE_COLLISION",
            "OVERLAY_TEXT_OUT_OF_CANVAS",
            "ANNOTATION_OUT_OF_CANVAS",
            "NODE_OUT_OF_CANVAS",
            "TEXT_BOX_OVERLAP",
            "CONNECTOR_CROSSES_NODE",
            "LABEL_TEXT_DENSE",
            "EDGE_CLIPPED",
        }

        ranked: List[Tuple[int, int, int, Dict[str, Any], Optional[List[float]]]] = []
        for idx, item in enumerate(raw_issues):
            sev = str(item.get("severity", "warning"))
            code = str(item.get("code", "ISSUE"))
            region = _extract_region(item)
            sev_rank = 0 if sev == "error" else (1 if sev == "warning" else 2)
            spatial_rank = 0 if (code in spatial_codes or region is not None) else 1
            ranked.append((sev_rank, spatial_rank, idx, item, region))
        ranked.sort(key=lambda t: (t[0], t[1], t[2]))

        top_items = ranked[:5]
        compact_issues: List[Dict[str, Any]] = []
        for rank_i, (_sr, _sp, _orig_i, item, region) in enumerate(top_items, start=1):
            entry: Dict[str, Any] = {
                "id": f"issue_{rank_i}",
                "code": str(item.get("code", "ISSUE")),
                "severity": str(item.get("severity", "warning")),
                "target": str(item.get("target_id") or item.get("target") or "figure"),
                "message": str(item.get("message", "")),
            }
            if region is not None:
                entry["region_mm"] = region
            compact_issues.append(entry)

        # Validate inspect_crops strictly inside its owner root and block symlinks/NTFS junctions
        raw_crops_dir = out_dir / "inspect_crops"
        expected_crops_dir = out_dir.resolve() / "inspect_crops"
        if raw_crops_dir.is_symlink() or raw_crops_dir.resolve(strict=False) != expected_crops_dir:
            raise SandboxError(
                "SYMLINK_WRITE_FORBIDDEN",
                "Refusing write through symlink or junction 'inspect_crops' inside figure output directory",
            )
        crops_dir = self.sandbox.resolve_path(
            str(raw_crops_dir),
            must_exist=False,
            expect_dir=True,
            allow_write=True,
            forbid_root=True,
        )
        if crops_dir.is_symlink() or crops_dir.resolve(strict=False) != expected_crops_dir:
            raise SandboxError(
                "SYMLINK_WRITE_FORBIDDEN",
                "Refusing write through symlink or junction 'inspect_crops' inside figure output directory",
            )

        # Clean previous crops and render up to 3 zoomed crops for colliding/clipping regions
        if crops_dir.is_dir():
            crops_root = crops_dir.resolve()
            for old_f in crops_dir.glob("*.png"):
                if old_f.is_symlink() or not old_f.resolve(strict=False).is_relative_to(crops_root):
                    raise SandboxError(
                        "SYMLINK_WRITE_FORBIDDEN",
                        f"Refusing to remove symlink or escaping file '{old_f.name}' inside inspect_crops",
                    )
                try:
                    old_f.unlink()
                except OSError:
                    pass

        crop_rel_paths: List[str] = []
        crop_candidates = [e for e in compact_issues if "region_mm" in e][:3]
        if crop_candidates and preview_png.is_file() and canvas_w > 0 and canvas_h > 0:
            crops_dir.mkdir(parents=True, exist_ok=True)
            if crops_dir.is_symlink() or crops_dir.resolve(strict=False) != expected_crops_dir:
                raise SandboxError(
                    "SYMLINK_WRITE_FORBIDDEN",
                    "Refusing write through symlink or junction 'inspect_crops' inside figure output directory",
                )
            crops_root = crops_dir.resolve()
            with Image.open(preview_png) as im_src:
                im_rgb = im_src.convert("RGB")
                iw, ih = im_rgb.size
                sx = iw / canvas_w
                sy = ih / canvas_h
                pad_mm = 4.0
                for c_idx, entry in enumerate(crop_candidates, start=1):
                    rx0, ry0, rx1, ry1 = entry["region_mm"]
                    cx0 = max(0.0, min(canvas_w, rx0 - pad_mm))
                    cy0 = max(0.0, min(canvas_h, ry0 - pad_mm))
                    cx1 = max(0.0, min(canvas_w, rx1 + pad_mm))
                    cy1 = max(0.0, min(canvas_h, ry1 + pad_mm))
                    px0 = max(0, int(math.floor(cx0 * sx)))
                    py0 = max(0, int(math.floor(cy0 * sy)))
                    px1 = min(iw, int(math.ceil(cx1 * sx)))
                    py1 = min(ih, int(math.ceil(cy1 * sy)))
                    # Guarantee a legible minimum crop window (>= 48 px)
                    min_px = min(48, iw, ih)
                    if px1 - px0 < min_px:
                        mid_x = (px0 + px1) // 2
                        px0 = max(0, min(iw - min_px, mid_x - min_px // 2))
                        px1 = min(iw, px0 + min_px)
                    if py1 - py0 < min_px:
                        mid_y = (py0 + py1) // 2
                        py0 = max(0, min(ih - min_px, mid_y - min_px // 2))
                        py1 = min(ih, py0 + min_px)
                    if px1 <= px0 or py1 <= py0:
                        continue
                    safe_code = re.sub(r"[^a-z0-9_]+", "_", entry["code"].lower()).strip("_") or "issue"
                    crop_path = crops_dir / f"crop_{c_idx:02d}_{safe_code}.png"
                    if crop_path.is_symlink() or not crop_path.resolve(strict=False).is_relative_to(crops_root):
                        raise SandboxError(
                            "SYMLINK_WRITE_FORBIDDEN",
                            f"Refusing to write crop through symlink or escaping path '{crop_path.name}'",
                        )
                    im_rgb.crop((px0, py0, px1, py1)).save(crop_path, format="PNG")
                    rel_crop = self.sandbox.to_rel_posix(crop_path)
                    entry["crop_png"] = rel_crop
                    crop_rel_paths.append(rel_crop)

        return compact_issues, crop_rel_paths

    def _tool_figure_compose(self, args: Dict[str, Any]) -> Dict[str, Any]:
        self._require_workspace_relative(args["spec_file"], "spec_file")
        self._require_workspace_relative(args["out_dir"], "out_dir")
        write_back = bool(args.get("write_back", False))
        spec_path = self.sandbox.resolve_path(
            args["spec_file"],
            must_exist=True,
            expect_dir=False,
            allow_write=write_back,
            forbid_root=write_back,
        )
        out_dir = self._resolve_output_dir(args["out_dir"])
        autofix = bool(args.get("autofix", True))
        quality = str(args.get("quality", "preview"))
        journal = str(args.get("journal", "nature_double"))
        debug_grid = bool(args.get("debug_grid", False))
        changes = tuple(args.get("changes", ()))
        paper_style = self._resolve_paper_style_arg(args.get("paper_style"))

        owner = self.sandbox.owner_root(spec_path)
        with restrict_data_file_root(owner):
            from sci_fig.flow_specs import build_flow

            build_res = build_flow(
                spec_path,
                out_dir,
                quality=quality,
                style=args.get("style"),
                changes=changes,
                samples=args.get("samples"),
                paper_style=paper_style,
                debug_grid=debug_grid,
                autofix=autofix,
                write_back=write_back,
                journal=journal,
            )

        audit_journal = journal if is_valid_journal_preset(journal, allow_canvas=False) else "custom"
        rel_out = self.sandbox.to_rel_posix(out_dir)
        critique = self._tool_critique_figure(
            {"out_dir": args["out_dir"], "journal": audit_journal},
            _check_svg_geometry=True,
        )
        actions = list(critique.get("recommended_actions", []))
        autofix_summary = self._relativize_value(
            build_res.get(
                "autofix",
                {"moved": [], "resized": [], "remaining_violations": [], "solved_count": 0},
            )
        )
        preview_path = Path(build_res["png"])
        compact_issues, inspect_crops = self._build_compact_visual_critique(
            out_dir,
            preview_path,
            critique.get("audit"),
            critique.get("inspection"),
        )
        rel_preview = self.sandbox.to_rel_posix(preview_path)

        payload: Dict[str, Any] = {
            "ok": True,
            "out_dir": rel_out,
            "revision": build_res.get("rev"),
            "preview": rel_preview,
            "verdict": critique.get("verdict", "PASS"),
            "quality": quality,
            "journal": journal,
            "png": rel_preview,
            "pdf": self.sandbox.to_rel_posix(Path(build_res["pdf"])),
            "svg_path": self.sandbox.to_rel_posix(Path(build_res["svg_path"])),
            "pptx_path": self.sandbox.to_rel_posix(Path(build_res["pptx_path"])),
            "autofix": autofix_summary,
            "issue_count": len(actions),
            "issues": compact_issues,
            "inspect_crops": inspect_crops,
            "top_actions": actions[:5],
        }
        if "debug_grid" in build_res:
            payload["debug_grid"] = self.sandbox.to_rel_posix(Path(build_res["debug_grid"]))
        if "write_back" in build_res:
            payload["write_back"] = self._relativize_value(build_res["write_back"])
        return _critique_workspace_relative(self.sandbox.sanitize_value(payload))

    def _tool_figure_sync(self, args: Dict[str, Any]) -> Dict[str, Any]:
        mode = str(args["mode"])
        if mode == "pptx_sync":
            if "pptx_file" not in args or "flow_yaml" not in args:
                raise SandboxError(
                    "INVALID_ARGUMENTS",
                    "mode='pptx_sync' requires both 'pptx_file' and 'flow_yaml'",
                )
            self._require_workspace_relative(args["pptx_file"], "pptx_file")
            self._require_workspace_relative(args["flow_yaml"], "flow_yaml")
            dry_run = bool(args.get("dry_run", False))
            backup = bool(args.get("backup", True))
            pptx_path = self.sandbox.resolve_path(args["pptx_file"], must_exist=True, expect_dir=False)
            flow_path = self.sandbox.resolve_path(
                args["flow_yaml"],
                must_exist=True,
                expect_dir=False,
                allow_write=not dry_run,
                forbid_root=not dry_run,
            )
            rebuild_dir: Optional[Path] = None
            if "rebuild_out_dir" in args:
                self._require_workspace_relative(args["rebuild_out_dir"], "rebuild_out_dir")
                rebuild_dir = self._resolve_output_dir(args["rebuild_out_dir"])

            with restrict_data_file_root(self.sandbox.root):
                from sci_fig.pptx_bridge import sync_from_pptx

                res = sync_from_pptx(
                    pptx_path,
                    flow_path,
                    slide_index=int(args.get("slide_index", 0)),
                    dry_run=dry_run,
                    backup=backup,
                )
                extra: Dict[str, Any] = {}
                if rebuild_dir is not None and not dry_run:
                    from sci_fig.flow_specs import build_flow

                    rebuild_quality = str(args.get("quality", "final"))
                    rebuild_journal = str(args.get("journal", "nature_double"))
                    build_res = build_flow(
                        flow_path,
                        rebuild_dir,
                        quality=rebuild_quality,
                        journal=rebuild_journal,
                        fast_preview=(rebuild_quality == "preview"),
                    )
                    extra["rebuild_required"] = False
                    extra["rebuilt"] = True
                    extra["rebuild_out_dir"] = self.sandbox.to_rel_posix(rebuild_dir)
                    extra["build_result"] = self._relativize_value(build_res)
                else:
                    extra["rebuild_required"] = True
                    extra["rebuilt"] = False
            return {"ok": True, "mode": "pptx_sync", **self._relativize_value(res), **extra}

        # mode == "mesh_shoot"
        if "mesh_file" not in args or "out_dir" not in args:
            raise SandboxError(
                "INVALID_ARGUMENTS",
                "mode='mesh_shoot' requires both 'mesh_file' and 'out_dir'",
            )
        self._require_workspace_relative(args["mesh_file"], "mesh_file")
        self._require_workspace_relative(args["out_dir"], "out_dir")
        mesh_path = self.sandbox.resolve_path(args["mesh_file"], must_exist=True, expect_dir=False)
        out_dir = self._resolve_output_dir(args["out_dir"])
        owner = self.sandbox.owner_root(mesh_path)
        raw_views = args.get("views")
        with restrict_data_file_root(owner):
            from sci_fig.backends.mesh_shoot import normalize_studio_views, shoot_external_mesh

            parsed_views = normalize_studio_views(raw_views) if raw_views is not None else None
            res = shoot_external_mesh(
                mesh_path,
                out_dir,
                preset=str(args.get("preset", "journal_studio")),
                views=parsed_views,
                resolution=int(args.get("resolution", 1024)),
                aspect=args.get("aspect"),
                tight_crop=bool(args.get("tight_crop", False)),
                samples=int(args.get("samples", 24)),
                ortho=bool(args.get("ortho", True)),
                transparent=bool(args.get("transparent", True)),
                material_override=args.get("material_override"),
                base_dir=owner,
            )
        return {"ok": True, "mode": "mesh_shoot", **self._relativize_value(res)}

    def _tool_figure_deliver(self, args: Dict[str, Any]) -> Dict[str, Any]:
        from sci_fig.deliver import deliver_figure, deliver_project

        self._require_workspace_relative(args["project_dir"], "project_dir")
        has_flow = "flow_yaml" in args
        has_sync = "sync_pptx" in args
        verify_only = bool(args.get("verify_only", False))
        if has_sync and not has_flow:
            raise SandboxError("INVALID_ARGUMENTS", "'sync_pptx' requires 'flow_yaml'")
        if verify_only and has_sync:
            raise SandboxError("INVALID_ARGUMENTS", "'verify_only' cannot be combined with 'sync_pptx'")

        project_dir = self.sandbox.resolve_path(
            args["project_dir"],
            must_exist=(not has_flow) or verify_only,
            expect_dir=True,
            allow_write=not verify_only,
            forbid_root=True,
        )

        raw_export = args.get("export_dir")
        raw_out = args.get("out_dir")
        if raw_export is not None and raw_out is not None and raw_export != raw_out:
            raise SandboxError("INVALID_ARGUMENTS", "Provide only one of 'out_dir' or 'export_dir' (or identical paths)")
        raw_target_export = raw_export if raw_export is not None else raw_out

        target_export_dir: Optional[Path] = None
        if raw_target_export is not None:
            self._require_workspace_relative(raw_target_export, "export_dir" if raw_export is not None else "out_dir")
            target_export_dir = self.sandbox.resolve_path(
                raw_target_export,
                must_exist=verify_only,
                expect_dir=True,
                allow_write=not verify_only,
                forbid_root=True,
            )
            assets_res = (project_dir / "assets").resolve(strict=False)
            if target_export_dir == assets_res or target_export_dir.is_relative_to(assets_res):
                raise SandboxError("SANDBOX_VIOLATION", "export out_dir cannot target project assets/")

        manifest_path: Optional[Path] = None
        if "manifest_file" in args:
            self._require_workspace_relative(args["manifest_file"], "manifest_file")
            manifest_path = self.sandbox.resolve_path(args["manifest_file"], must_exist=True, expect_dir=False)

        journal = str(args.get("journal", "nature_double"))
        formats = list(args.get("formats") or ["pdf", "png", "tiff"])
        dpi = int(args.get("dpi", 600))
        allow_draft = bool(args.get("allow_draft", False))
        strict = bool(args.get("strict", False))
        check_svg_geometry = (
            bool(args["check_svg_geometry"])
            if "check_svg_geometry" in args
            else bool(strict or has_flow)
        )

        owner = self.sandbox.owner_root(project_dir)
        with restrict_data_file_root(owner):
            if has_flow and not verify_only:
                self._require_workspace_relative(args["flow_yaml"], "flow_yaml")
                flow_path = self.sandbox.resolve_path(
                    args["flow_yaml"],
                    must_exist=True,
                    expect_dir=False,
                    allow_write=has_sync,
                    forbid_root=has_sync,
                )
                sync_path: Optional[Path] = None
                if has_sync:
                    self._require_workspace_relative(args["sync_pptx"], "sync_pptx")
                    sync_path = self.sandbox.resolve_path(args["sync_pptx"], must_exist=True, expect_dir=False)
                paper_style = self._resolve_paper_style_arg(args.get("paper_style"))
                res = deliver_figure(
                    flow_path,
                    project_dir,
                    sync_pptx=sync_path,
                    slide_index=int(args.get("slide_index", 0)),
                    journal=journal,
                    formats=formats,
                    dpi=dpi,
                    strict=strict,
                    check_svg_geometry=check_svg_geometry,
                    manifest_path=manifest_path,
                    export_dir=target_export_dir,
                    allow_draft=allow_draft,
                    paper_style=paper_style,
                    lock_timeout_sec=self.lock_timeout_sec,
                )
            else:
                verify_flow_path: Optional[Path] = None
                if has_flow:
                    self._require_workspace_relative(args["flow_yaml"], "flow_yaml")
                    verify_flow_path = self.sandbox.resolve_path(
                        args["flow_yaml"],
                        must_exist=True,
                        expect_dir=False,
                        allow_write=False,
                    )
                res = deliver_project(
                    project_dir,
                    journal=journal,
                    formats=formats,
                    dpi=dpi,
                    strict=strict,
                    check_svg_geometry=check_svg_geometry,
                    manifest_path=manifest_path,
                    export_dir=target_export_dir,
                    allow_draft=allow_draft,
                    verify_only=verify_only,
                    flow_yaml=verify_flow_path,
                    lock_timeout_sec=self.lock_timeout_sec,
                    base_dir=project_dir,
                )

        return _critique_workspace_relative(self.sandbox.sanitize_value(self._relativize_value(res)))

    def _tool_review_external_figure(self, args: Dict[str, Any]) -> Dict[str, Any]:
        if PureWindowsPath(args["figure_file"]).anchor:
            raise SandboxError("PATH_OUTSIDE_WORKSPACE", "figure_file must be workspace-relative")
        source = self.sandbox.resolve_path(args["figure_file"], must_exist=True)
        report = review_external_figure(source, journal=args.get("journal", "nature_double"), target_width_mm=args.get("target_width_mm"))
        return self.sandbox.sanitize_value({"ok": True, "figure_file": self.sandbox.to_rel_posix(source), **report})

    def _call_tool_payload(self, name: str, args: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        sanitize = self.sandbox.sanitize_value
        if name == "critique_figure":
            sanitize = lambda value: _critique_workspace_relative(self.sandbox.sanitize_value(value))
        validator = self._tool_validators[name]
        errs = sorted(validator.iter_errors(args), key=lambda e: list(e.path))
        if errs:
            return (
                {
                    "ok": False,
                    "error_code": "INVALID_ARGUMENTS",
                    "message": "; ".join(sanitize(e.message) for e in errs),
                },
                True,
            )

        # Centralized fail-closed journal / canvas_preset validation BEFORE any handler writes/builds/syncs
        if isinstance(args, dict):
            for field_name in ("journal", "canvas_preset"):
                if field_name in args and args[field_name] is not None:
                    allow_canvas = True if field_name == "canvas_preset" else (name not in ("audit", "critique_figure"))
                    try:
                        canon_j = canonicalize_journal_preset(str(args[field_name]), allow_canvas=allow_canvas)
                    except ValueError as exc:
                        return (
                            {
                                "ok": False,
                                "error_code": "INVALID_ARGUMENTS",
                                "message": sanitize(str(exc)),
                            },
                            True,
                        )
                    args = {**args, field_name: canon_j}

        handlers = {
            "figure_init": self._tool_figure_init,
            "figure_compose": self._tool_figure_compose,
            "figure_sync": self._tool_figure_sync,
            "figure_deliver": self._tool_figure_deliver,
            "probe": self._tool_probe,
            "validate": self._tool_validate,
            "build": self._tool_build,
            "edit": self._tool_edit,
            "lock": self._tool_lock,
            "unlock": self._tool_unlock,
            "audit": self._tool_audit,
            "analyze-ref": self._tool_analyze_ref,
            "export": self._tool_export,
            "asset_build": lambda a: self._tool_short_build("asset", a),
            "asset_explore": lambda a: self._tool_short_explore("asset", a),
            "asset_pick": lambda a: self._tool_short_pick("asset", a),
            "asset_history": lambda a: self._tool_short_history("asset", a),
            "asset_revert": lambda a: self._tool_short_revert("asset", a),
            "flow_build": lambda a: self._tool_short_build("flow", a),
            "flow_explore": lambda a: self._tool_short_explore("flow", a),
            "flow_pick": lambda a: self._tool_short_pick("flow", a),
            "flow_history": lambda a: self._tool_short_history("flow", a),
            "flow_revert": lambda a: self._tool_short_revert("flow", a),
            "paper_build": self._tool_paper_build,
            "list_models": self._tool_list_models,
            "inspect_render": self._tool_inspect_render,
            "critique_figure": self._tool_critique_figure,
            "review_external_figure": self._tool_review_external_figure,
        }
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                raw_payload = handlers[name](args)
            sanitized = sanitize(raw_payload)
            return sanitized, False
        except Exception as exc:
            return (
                {
                    "ok": False,
                    "error_code": _classify_error_code(exc),
                    "message": sanitize(str(exc)),
                },
                True,
            )

    def _make_tool_result(self, payload: Dict[str, Any], is_error: bool) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
            "isError": is_error,
        }
        if _version_tuple(self.protocol_version) >= (2025, 6, 18):
            result["structuredContent"] = payload
        return result

    def _handle_resources_list(self) -> Dict[str, Any]:
        resources: List[Dict[str, Any]] = [
            {
                "uri": "sci-fig://schema/v1",
                "name": "Figure IR v1 Schema",
                "description": "Strict Draft 2020-12 JSON Schema for Figure IR v1 specifications.",
                "mimeType": "application/json",
            }
        ]
        for sk in list_skills():
            resources.append(
                {
                    "uri": sk["uri"],
                    "name": sk["name"],
                    "description": sk["description"],
                    "mimeType": "text/markdown",
                }
            )
        return {"resources": resources}

    def _handle_resources_read(self, uri: str) -> Dict[str, Any]:
        if uri == "sci-fig://schema/v1":
            return {
                "contents": [
                    {
                        "uri": uri,
                        "mimeType": "application/json",
                        "text": read_schema_v1(),
                    }
                ]
            }
        prefix = "sci-fig://skills/"
        if uri.startswith(prefix):
            skill_id = uri[len(prefix) :]
            text = read_skill(skill_id)
            return {
                "contents": [
                    {
                        "uri": uri,
                        "mimeType": "text/markdown",
                        "text": text,
                    }
                ]
            }
        raise FileNotFoundError(f"Unknown resource URI: {uri}")

    def handle_message(self, req: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
            req_id = req.get("id") if isinstance(req, dict) else None
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32600, "message": "Invalid Request"},
            }

        method = req["method"]
        has_id = "id" in req
        req_id = req.get("id")
        params = req.get("params")

        if method.startswith("notifications/"):
            return None

        if not has_id:
            return None

        if params is None:
            params = {}
        elif not isinstance(params, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Invalid params: expected JSON object"},
            }

        if method == "initialize":
            client_ver = params.get("protocolVersion")
            if isinstance(client_ver, str) and client_ver in SUPPORTED_PROTOCOL_VERSIONS:
                self.protocol_version = client_ver
            else:
                self.protocol_version = DEFAULT_PROTOCOL_VERSION
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": self.protocol_version,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"listChanged": False},
                    },
                    "serverInfo": {
                        "name": "sci-fig-mcp",
                        "version": __version__,
                    },
                    "instructions": (
                        "sci-fig deterministic scientific illustration server. "
                        "Read sci-fig://schema/v1 and sci-fig://skills/sci-fig-workflow before authoring Figure IR v1. "
                        "All filesystem paths are strictly confined to the server workspace root."
                    ),
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": self._tool_specs}}

        if method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or name not in self._tool_map:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": f"Unknown tool: {name!r}"},
                }
            args = params.get("arguments", {})
            if args is None:
                args = {}
            if not isinstance(args, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "Tool arguments must be a JSON object"},
                }
            payload, is_err = self._call_tool_payload(name, args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": self._make_tool_result(payload, is_err),
            }

        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": self._handle_resources_list()}

        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str) or not uri:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "resources/read requires non-empty string 'uri'"},
                }
            try:
                res = self._handle_resources_read(uri)
                return {"jsonrpc": "2.0", "id": req_id, "result": res}
            except FileNotFoundError:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32002, "message": f"Resource not found: {self.sandbox.sanitize_text(uri)}"},
                }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


def run_mcp_server(
    workspace_root: Path,
    lock_timeout_sec: float = 15.0,
    *,
    allowed_roots: Sequence[Path] = (),
    profile: str = "full",
    in_stream: Optional[BinaryIO] = None,
    out_stream: Optional[BinaryIO] = None,
    enable_extensions: bool = False,
    approval_registry_path: Optional[Path] = None,
) -> int:
    """Run the stdio MCP JSON-RPC 2.0 loop until EOF."""
    server = McpServer(
        workspace_root=workspace_root,
        lock_timeout_sec=lock_timeout_sec,
        allowed_roots=allowed_roots,
        profile=profile,
        enable_extensions=enable_extensions,
        approval_registry_path=approval_registry_path,
    )
    stdin_bin: BinaryIO = in_stream if in_stream is not None else sys.stdin.buffer
    stdout_bin: BinaryIO = out_stream if out_stream is not None else sys.stdout.buffer

    def _emit(msg: Dict[str, Any]) -> None:
        line = (json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        stdout_bin.write(line)
        stdout_bin.flush()

    from sci_fig.backends.render_engines import shutdown_persistent_workers

    try:
        while True:
            raw_line = stdin_bin.readline(MAX_LINE_BYTES + 3)
            if not raw_line:
                break
            payload_bytes = raw_line.rstrip(b"\r\n")
            if len(payload_bytes) > MAX_LINE_BYTES:
                _emit(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": "Parse error: JSON-RPC frame exceeds 16 MiB limit"},
                    }
                )
                # Drain remainder of oversized line safely
                while not raw_line.endswith(b"\n"):
                    chunk = stdin_bin.readline(MAX_LINE_BYTES)
                    if not chunk:
                        break
                    raw_line = chunk
                continue
            text = payload_bytes.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                req = _strict_json_loads(text)
            except Exception as exc:
                _emit(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": f"Parse error: {server.sandbox.sanitize_text(str(exc))}"},
                    }
                )
                continue

            try:
                resp = server.handle_message(req)
            except Exception as exc:
                # A malformed or failed request must never take down the stdio session.
                # Notifications (requests without an id) get no JSON-RPC response.
                if isinstance(req, dict) and "id" not in req:
                    continue
                req_id = req.get("id") if isinstance(req, dict) else None
                _emit(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {
                            "code": -32603,
                            "message": f"Internal error: {server.sandbox.sanitize_text(str(exc))}",
                        },
                    }
                )
                continue
            if resp is not None:
                _emit(resp)
    finally:
        try:
            shutdown_persistent_workers()
        finally:
            try:
                from sci_fig.backends.render_ospray import shutdown_ospray_runtimes

                shutdown_ospray_runtimes()
            except Exception:
                pass
            try:
                from sci_fig.export.chrome_session import shutdown_preview_chrome

                shutdown_preview_chrome()
            except Exception:
                pass
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sci-fig-mcp",
        description="Lightweight deterministic MCP stdio server for sci-fig",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path("."),
        help="Workspace root directory confining all file reads and writes (default: .)",
    )
    parser.add_argument(
        "--allow-roots",
        action="append",
        default=[],
        type=Path,
        help="Additional allowed root directory (repeatable) for multi-project MCP sessions",
    )
    parser.add_argument(
        "--lock-timeout",
        type=float,
        default=15.0,
        help="Exclusive project lock timeout in seconds (default: 15.0)",
    )
    parser.add_argument(
        "--profile",
        choices=list(SUPPORTED_PROFILES),
        default="full",
        help="Exposed MCP tool profile: 'core' (8 high-cohesion tools) or 'full' (all 28 tools, default)",
    )
    parser.add_argument(
        "--enable-extensions",
        action="store_true",
        help="Allow executing human-approved SHA-256 extensions (still requires approval registry outside workspace)",
    )
    parser.add_argument(
        "--approval-registry",
        type=Path,
        default=None,
        help="Path to approved_extensions.json outside --workspace",
    )
    args = parser.parse_args(argv)
    if args.lock_timeout <= 0:
        print("ERROR: --lock-timeout must be > 0", file=sys.stderr)
        return 2
    try:
        return run_mcp_server(
            args.workspace,
            lock_timeout_sec=args.lock_timeout,
            allowed_roots=args.allow_roots,
            profile=args.profile,
            enable_extensions=bool(args.enable_extensions),
            approval_registry_path=args.approval_registry,
        )
    except SandboxError as exc:
        print(f"ERROR [{exc.code}]: {exc.message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
