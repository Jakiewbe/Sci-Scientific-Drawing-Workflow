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
from typing import Any, BinaryIO, Dict, List, Optional, Tuple

import jsonschema

from sci_fig import __version__
from sci_fig.backends.capabilities import probe_capabilities
from sci_fig.backends.extension_runner import default_approval_registry_path
from sci_fig.compositor.atomic import atomic_commit_files, atomic_write_text, file_sha256, project_exclusive_lock
from sci_fig.compositor.cache import unlock_out_of_band_object
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.editor import apply_incremental_edit
from sci_fig.design.reference_analyzer import analyze_reference_image
from sci_fig.export.publication import export_figure_project
from sci_fig.ir.validator import restrict_data_file_root, validate_ir_v1
from sci_fig.mcp.sandbox import SandboxError, WorkspaceSandbox
from sci_fig.skills_catalog import list_skills, read_schema_v1, read_skill
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.external_review import review_external_figure
from sci_fig.validation.publication_audit import JOURNAL_PRESETS
from sci_fig.validation.render_audit import inspect_render_image

SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-03-26"
MAX_LINE_BYTES = 16 * 1024 * 1024

_BACKEND_CHOICES = ["auto", "blender", "ospray", "jolteon", "vector2d"]
_MODALITY_CHOICES = ["vector_2d", "2.5d", "hybrid_3d", "full_3d"]
_JOURNAL_CHOICES = sorted(JOURNAL_PRESETS.keys())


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
    if isinstance(exc, FileNotFoundError):
        return "FILE_NOT_FOUND"
    msg = str(exc)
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
    )
    for pref in prefixes:
        if msg.startswith(pref) or pref in msg:
            return pref
    if "Figure IR v1 validation failed" in msg or "Source Figure IR v1 is invalid" in msg:
        return "IR_VALIDATION_FAILED"
    return "EXECUTION_ERROR"


def _build_tool_specs() -> List[Dict[str, Any]]:
    specs = [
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
                    "journal": {"type": "string", "enum": _JOURNAL_CHOICES},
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
            "description": "Extract quantitative design grammar from a reference figure image without pixel copying.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "image_path": {"type": "string", "minLength": 1},
                    "max_colors": {"type": "integer", "minimum": 1, "maximum": 12},
                    "out": {"type": "string", "minLength": 1},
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
    return specs + _build_high_level_tool_specs()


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
        out.append({"name": f"{kind}_build", "description": f"Build a short-form {kind} spec inside the MCP workspace.",
                    "inputSchema": {"type": "object", "properties": common_build,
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
                    "journal": {"type": "string", "enum": _JOURNAL_CHOICES}},
                    "required": ["out_dir"], "additionalProperties": False}})
    out.append({"name": "review_external_figure", "description": "Review a five-format project directory or finished PNG, TIFF, PDF, SVG or PPTX directly, without YAML or compilation.",
                "inputSchema": {"type": "object", "properties": {
                    "figure_file": _path_schema(), "journal": {"type": "string", "enum": [*_JOURNAL_CHOICES, "thesis_a4", "slide_16x9"]},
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
        enable_extensions: bool = False,
        approval_registry_path: Optional[Path] = None,
    ) -> None:
        if lock_timeout_sec <= 0:
            raise ValueError("lock_timeout_sec must be > 0")
        self.sandbox = WorkspaceSandbox(workspace_root)
        self.lock_timeout_sec = float(lock_timeout_sec)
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
        self._tool_specs = _build_tool_specs()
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

        brief = analyze_reference_image(image_path, max_colors=max_colors)
        clean_brief = self.sandbox.sanitize_value(brief)
        payload: Dict[str, Any] = {
            "ok": True,
            "image_path": self.sandbox.to_rel_posix(image_path),
            **clean_brief,
        }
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
                result = build_flow(spec_path, out_dir, quality=args.get("quality", "final"), style=args.get("style"),
                                    changes=changes, samples=args.get("samples"),
                                    paper_style=self._resolve_paper_style_arg(args.get("paper_style")))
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
                    rel_out = self.sandbox.to_rel_posix(out_dir)
                    image = self.sandbox.resolve_path(f"{rel_out}/{raw_img}", must_exist=True, expect_dir=False)
                else:
                    raise
            if not (image == out_dir or image.is_relative_to(out_dir)):
                raise SandboxError("PATH_OUTSIDE_WORKSPACE", "inspect_render image must be inside out_dir")
        else:
            candidates = ("figure_300dpi.png", "asset.png", "figure.png", "asset_preview.png", "figure_preview.png")
            image = None
            rel_out = self.sandbox.to_rel_posix(out_dir)
            for name in candidates:
                candidate = self.sandbox.resolve_path(f"{rel_out}/{name}", expect_dir=False)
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
            destination = self.sandbox.resolve_path(f"{rel_out}/{name}", expect_dir=False, allow_write=True)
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

    def _tool_critique_figure(self, args: Dict[str, Any]) -> Dict[str, Any]:
        for key in ("out_dir", "image"):
            if key in args and PureWindowsPath(args[key]).anchor:
                raise SandboxError("PATH_OUTSIDE_WORKSPACE", f"{key} must be workspace-relative")
        project = self.sandbox.resolve_path(args["out_dir"], must_exist=True, expect_dir=True,
                                            allow_write=True, forbid_root=True)
        rel = self.sandbox.to_rel_posix(project)
        ir = self.sandbox.resolve_path(f"{rel}/figure_ir.json", expect_dir=False)
        audit = None
        if ir.is_file():
            # Audit opens these project files by their conventional names.
            for filename in (".locks.json", "figure_editable.svg", "figure_editable.pptx", "exports/export_manifest.json", "export_manifest.json"):
                self.sandbox.resolve_path(f"{rel}/{filename}", expect_dir=False)
            with restrict_data_file_root(self.sandbox.root):
                audit = audit_figure_project(project, journal_preset=args.get("journal", "custom"))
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

        handlers = {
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
    in_stream: Optional[BinaryIO] = None,
    out_stream: Optional[BinaryIO] = None,
    enable_extensions: bool = False,
    approval_registry_path: Optional[Path] = None,
) -> int:
    """Run the stdio MCP JSON-RPC 2.0 loop until EOF."""
    server = McpServer(
        workspace_root=workspace_root,
        lock_timeout_sec=lock_timeout_sec,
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
        "--lock-timeout",
        type=float,
        default=15.0,
        help="Exclusive project lock timeout in seconds (default: 15.0)",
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
            enable_extensions=bool(args.enable_extensions),
            approval_registry_path=args.approval_registry,
        )
    except SandboxError as exc:
        print(f"ERROR [{exc.code}]: {exc.message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
