"""Lightweight, deterministic MCP stdio JSON-RPC 2.0 server for sci-fig."""
from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import math
import sys
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Tuple

import jsonschema

from sci_fig import __version__
from sci_fig.backends.capabilities import probe_capabilities
from sci_fig.backends.extension_runner import default_approval_registry_path
from sci_fig.compositor.atomic import atomic_write_text, file_sha256, project_exclusive_lock
from sci_fig.compositor.cache import unlock_out_of_band_object
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.editor import apply_incremental_edit
from sci_fig.design.reference_analyzer import analyze_reference_image
from sci_fig.export.publication import export_figure_project
from sci_fig.ir.validator import restrict_data_file_root, validate_ir_v1
from sci_fig.mcp.sandbox import SandboxError, WorkspaceSandbox
from sci_fig.skills_catalog import list_skills, read_schema_v1, read_skill
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.publication_audit import JOURNAL_PRESETS

SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-03-26"
MAX_LINE_BYTES = 16 * 1024 * 1024

_BACKEND_CHOICES = ["auto", "blender", "ospray", "jolteon", "vector2d"]
_MODALITY_CHOICES = ["vector_2d", "2.5d", "hybrid_3d", "full_3d"]
_JOURNAL_CHOICES = sorted(JOURNAL_PRESETS.keys())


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
    )
    for pref in prefixes:
        if msg.startswith(pref) or pref in msg:
            return pref
    if "Figure IR v1 validation failed" in msg or "Source Figure IR v1 is invalid" in msg:
        return "IR_VALIDATION_FAILED"
    return "EXECUTION_ERROR"


def _build_tool_specs() -> List[Dict[str, Any]]:
    return [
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

    def _call_tool_payload(self, name: str, args: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        validator = self._tool_validators[name]
        errs = sorted(validator.iter_errors(args), key=lambda e: list(e.path))
        if errs:
            return (
                {
                    "ok": False,
                    "error_code": "INVALID_ARGUMENTS",
                    "message": "; ".join(self.sandbox.sanitize_text(e.message) for e in errs),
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
        }
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                raw_payload = handlers[name](args)
            sanitized = self.sandbox.sanitize_value(raw_payload)
            return sanitized, False
        except Exception as exc:
            return (
                {
                    "ok": False,
                    "error_code": _classify_error_code(exc),
                    "message": self.sandbox.sanitize_text(str(exc)),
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
