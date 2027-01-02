"""CLI entrypoint for sci-fig and the lightweight AssetSpec workflow."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

from sci_fig._optional_deps import MissingOptionalDependencyError
from sci_fig.backends.capabilities import probe_capabilities
from sci_fig.backends.extension_runner import (
    approve_extension_sha,
    check_extension_determinism,
    compute_script_sha256,
)
from sci_fig.backends.lookdev import LOOKDEV_PRESETS
from sci_fig.backends.runtime_installer import (
    DEFAULT_BPY_VERSION,
    DEFAULT_OSPRAY_VERSION,
    install_bpy_runtime,
    install_ospray_runtime,
)
from sci_fig.compositor.atomic import atomic_write_text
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
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.compositor.chrome import STYLE_PROFILES
from sci_fig.layout.presets import LAYOUT_PRESETS, generate_layout_preset
from sci_fig.layout.narrative import plan_narrative_layout
from sci_fig.mcp.sandbox import SandboxError
from sci_fig.mcp.server import run_mcp_server
from sci_fig.setup_mcp import SUPPORTED_MCP_CLIENTS, SUPPORTED_MCP_PROFILES, setup_mcp_client
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.external_review import review_external_figure
from sci_fig.validation.publication_audit import JOURNAL_PRESETS, canonicalize_journal_preset
from sci_fig.asset_specs import STYLE_PRESETS
from sci_fig.paper_style import (BUILTIN_PAPER_STYLES, FINISH_PRESETS, JOURNAL_STYLES, LIGHTING_MOODS,
                                 reference_brief_to_paper_style, save_paper_style)


_ALL_JOURNAL_CHOICES = sorted(set(JOURNAL_PRESETS.keys()) | set(CANVAS_PRESETS.keys()))


def _journal_arg(*, allow_canvas: bool = True):
    def _parse(val: str) -> str:
        try:
            return canonicalize_journal_preset(val, allow_canvas=allow_canvas)
        except ValueError:
            allowed = _ALL_JOURNAL_CHOICES if allow_canvas else sorted(JOURNAL_PRESETS.keys())
            raise argparse.ArgumentTypeError(
                f"Unsupported journal preset {val!r}; choose from {allowed} or any of 253 SciFigureAtlas journals "
                "(e.g. 'cell_single', 'jacs_double', 'am_single', 'science_2col')"
            )

    return _parse


def _parse_mesh_views(raw_views: List[str] | None) -> List[tuple[str, float, float]] | None:
    if not raw_views:
        return None
    from sci_fig.backends.mesh_shoot import normalize_studio_views

    parsed: List[tuple[str, float, float]] = []
    idx = 1
    for raw in raw_views:
        text = str(raw).strip()
        if not text:
            continue
        if text.startswith("[") or text.startswith("{"):
            loaded = json.loads(text)
            if isinstance(loaded, dict):
                loaded = [loaded]
            norm = normalize_studio_views(loaded)
            if norm:
                parsed.extend(norm)
                idx += len(norm)
            continue
        for token in text.split(","):
            tok = token.strip()
            if not tok:
                continue
            parts = [p.strip() for p in tok.split(":")]
            if len(parts) == 2:
                parsed.append((f"view_{idx}", float(parts[0]), float(parts[1])))
                idx += 1
            else:
                norm = normalize_studio_views([tok])
                if norm:
                    parsed.extend(norm)
                    idx += len(norm)
    return parsed or None


def _parse_json_scalar(raw: str) -> Any:
    try:
        return json.loads(raw)
    except Exception:
        return raw


def _parse_cli_edit_ops(args: argparse.Namespace) -> List[Dict[str, Any]]:
    ops: List[Dict[str, Any]] = []
    via_ov = bool(args.via_override)
    if args.patch is not None:
        raw_patch = json.loads(args.patch.read_text(encoding="utf-8"))
        if isinstance(raw_patch, dict) and isinstance(raw_patch.get("operations"), list):
            ops.extend(raw_patch["operations"])
        elif isinstance(raw_patch, list):
            ops.extend(raw_patch)
        else:
            raise ValueError("EDIT_ERROR --patch JSON must be a list of operations or {'operations': [...]}")

    for spec in args.set_param or []:
        if "=" not in spec or ":" not in spec.split("=", 1)[0]:
            raise ValueError(f"EDIT_ERROR --set-param expects OID:KEY=VAL, got {spec!r}")
        lhs, rhs = spec.split("=", 1)
        oid, key = lhs.split(":", 1)
        ops.append({"op": "set_param", "object_id": oid, "key": key, "value": _parse_json_scalar(rhs), "via_override": via_ov})

    for spec in args.scale_param or []:
        if "=" not in spec or ":" not in spec.split("=", 1)[0]:
            raise ValueError(f"EDIT_ERROR --scale-param expects OID:KEY=FACTOR, got {spec!r}")
        lhs, rhs = spec.split("=", 1)
        oid, key = lhs.split(":", 1)
        ops.append({"op": "set_param", "object_id": oid, "key": key, "scale": float(rhs), "via_override": via_ov})

    for spec in args.set_color or []:
        if "=" not in spec:
            raise ValueError(f"EDIT_ERROR --set-color expects KEY=#RRGGBB, got {spec!r}")
        ckey, hx = spec.split("=", 1)
        ops.append({"op": "set_color", "color_key": ckey, "hex": hx})

    for spec in args.set_camera_eye or []:
        if "=" not in spec:
            raise ValueError(f"EDIT_ERROR --set-camera-eye expects GID=x,y,z, got {spec!r}")
        gid, coords = spec.split("=", 1)
        eye = [float(x.strip()) for x in coords.split(",")]
        ops.append({"op": "set_camera", "group_id": gid, "eye": eye, "via_override": via_ov})

    for spec in args.move_node or []:
        if "=" not in spec:
            raise ValueError(f"EDIT_ERROR --move-node expects NID=dx,dy, got {spec!r}")
        nid, delta = spec.split("=", 1)
        parts = [float(x.strip()) for x in delta.split(",")]
        if len(parts) != 2:
            raise ValueError(f"EDIT_ERROR --move-node expects dx,dy, got {delta!r}")
        ops.append({"op": "move_node", "node_id": nid, "dx_mm": parts[0], "dy_mm": parts[1], "via_override": via_ov})

    for spec in args.set_text or []:
        if "=" not in spec:
            raise ValueError(f"EDIT_ERROR --set-text expects KIND:ID:FIELD=VALUE, got {spec!r}")
        lhs, val = spec.split("=", 1)
        if lhs == "title":
            ops.append({"op": "set_text", "target_kind": "title", "value": val})
        else:
            segs = lhs.split(":")
            if len(segs) != 3:
                raise ValueError(f"EDIT_ERROR --set-text expects KIND:ID:FIELD=VALUE or title=VALUE, got {spec!r}")
            ops.append({"op": "set_text", "target_kind": segs[0], "target_id": segs[1], "field": segs[2], "value": val, "via_override": via_ov})

    if args.set_modality is not None:
        ops.append({"op": "set_modality", "modality": args.set_modality})

    return ops


def main(argv=None) -> int:
    command = Path(sys.argv[0]).stem.lower()
    prog = command if command in ("scidrawing", "sci-fig") else "sci-fig"
    parser = argparse.ArgumentParser(prog=prog, description="Agent-native Scientific Illustration Infrastructure CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prb = sub.add_parser("probe", help="Inspect available local geometry/render backends and QA viewers")
    p_prb.add_argument("--redact-paths", action="store_true", help="Omit host absolute binary paths from output")

    p_inst = sub.add_parser("install-runtime", help="Explicitly install isolated `bpy` (Cycles) or `Intel OSPRay` runtime under ~/.sci-fig/")
    p_inst.add_argument("runtime", choices=["bpy", "ospray"])
    p_inst.add_argument("--target-dir", type=Path, default=None, help="Install directory (default: ~/.sci-fig/bpy-venv or ~/.sci-fig/ospray)")
    p_inst.add_argument("--version", type=str, default=None, help=f"Runtime version (default: bpy {DEFAULT_BPY_VERSION}, ospray {DEFAULT_OSPRAY_VERSION})")
    p_inst.add_argument("--python", type=Path, default=None, help="(bpy) Explicit Python 3.11 interpreter path")
    p_inst.add_argument("--mirror", type=str, default=None, help="(bpy) HTTPS PyPI mirror URL or alias (`pypi` | `tsinghua` | `aliyun`)")
    p_inst.add_argument("--archive", type=Path, default=None, help="(ospray) Local archive path (.zip / .tar.gz) for offline install")
    p_inst.add_argument("--url", type=str, default=None, help="(ospray) Override archive download URL")
    p_inst.add_argument("--sha256", type=str, default=None, help="(ospray) Expected archive SHA-256 hex digest")
    p_inst.add_argument("--force", action="store_true", help="Overwrite an existing runtime installation")
    p_inst.add_argument("--dry-run", action="store_true", help="Inspect resolved plan without downloading or writing files")
    p_inst.add_argument("--skip-smoke", action="store_true", help="Skip post-install tiny render self-check")

    p_val = sub.add_parser("validate", help="Validate a Figure IR v1 JSON file")
    p_val.add_argument("ir_file", type=Path)

    p_plan = sub.add_parser("plan", help="Lay out a comparison, magnified detail or coating/cutaway series in a new draft")
    p_plan.add_argument("ir_file", type=Path)
    p_plan.add_argument("--out", type=Path, required=True, help="New sibling JSON file, preserving relative asset paths")

    p_bld = sub.add_parser("build", help="Compile a Figure IR v1 JSON file into SVG, PPTX, and figure.project/")
    p_bld.add_argument("ir_file", type=Path)
    p_bld.add_argument("--out-dir", type=Path, required=True)
    p_bld.add_argument("--backend", default="auto", choices=["auto", "blender", "ospray", "jolteon", "vector2d"])
    p_bld.add_argument("--samples", type=int, default=None, help="Override Cycles samples (default: 20 for publication, 8 for draft)")
    p_bld.add_argument("--quality", default="publication", choices=["publication", "draft"], help="Render quality tier (draft is fast preview; blocked from publication export)")
    p_bld.add_argument("--modality", default=None, choices=["vector_2d", "2.5d", "hybrid_3d", "full_3d"])
    p_bld.add_argument("--allow-extensions", action="store_true", help="Explicitly permit running sandboxed Python Mesh extensions declared in IR")

    p_paper = sub.add_parser("paper", help="Build a declarative whole-paper manuscript")
    paper_sub = p_paper.add_subparsers(dest="paper_action", required=True)
    p_paper_build = paper_sub.add_parser("build")
    p_paper_build.add_argument("paper_yaml", type=Path)
    p_paper_build.add_argument("--out", type=Path, required=True)
    p_paper_build.add_argument("--paper-style")
    p_paper_build.add_argument("--quality", choices=["preview", "final"])
    p_paper_build.add_argument("--only")
    p_paper_build.add_argument("--samples", type=int)

    from sci_fig.explore import ASSET_AXES, FLOW_AXES
    sub.add_parser("styles", help="List reusable paper styles").add_argument("action", choices=["list"])
    for kind in ("asset", "flow"):
        cmd = sub.add_parser(kind, help=f"Build or revise a scientific {kind} from YAML or JSON")
        actions = cmd.add_subparsers(dest="action", required=True)
        build = actions.add_parser("build")
        if kind == "flow":
            build.add_argument("--debug-grid","--grid",action="store_true",help="Separate 10 mm preview with step boundaries")
            build.add_argument("--autofix", action="store_true", help="Deterministically resolve overlay overlaps, bounds, and minimum font floors")
            build.add_argument("--write-back", action="store_true", help="Patch solved coordinates/font sizes back into flow.yaml (with .bak)")
            build.add_argument("--journal", default="nature_double", type=_journal_arg(allow_canvas=True), help="Journal preset or SciFigureAtlas journal name/abbr for autofix rules (default: nature_double)")
            build.add_argument("--fast-preview", action="store_true", help="Use persistent headless Chrome CDP for fast preview PNG rasterization (preview mode only)")
        explore = actions.add_parser("explore", help="Compare up to six previews")
        pick = actions.add_parser("pick", help="Build a selected preview")
        history = actions.add_parser("history")
        revert = actions.add_parser("revert")
        for action in (build, explore, pick):
            action.add_argument("spec_file", type=Path, metavar="explore_dir" if action is pick else "spec")
            action.add_argument("--out", type=Path, required=True)
            action.add_argument("--paper-style", help="Built-in name or local YAML/JSON")
            action.add_argument("--set", action="append", dest="changes", default=[], help="Dotted field=value, repeatable")
        for action in (build, pick):
            action.add_argument("--style", choices=list(STYLE_PRESETS))
        for action in (build, explore, pick, revert):
            action.add_argument("--samples", type=int)
        for action in (build, pick, revert):
            action.add_argument("--quality", choices=["preview", "final"],
                                default=None if action is revert or action is build else "final")
        axes = ASSET_AXES if kind == "asset" else FLOW_AXES
        explore.add_argument("--vary", choices=axes, default=axes[0])
        explore.add_argument("--variants", help="Comma-separated choices, view uses azimuth:elevation offsets")
        pick.add_argument("choice")
        pick.add_argument("--save-style", type=Path)
        history.add_argument("out_dir", type=Path)
        revert.add_argument("out_dir", type=Path)
        revert.add_argument("rev")

    p_lck = sub.add_parser("lock", help="Explicitly lock an object in figure_ir.json and out-of-band .locks.json")
    p_lck.add_argument("project_dir", type=Path)
    p_lck.add_argument("object_id", type=str)
    p_lck.add_argument("--base-dir", type=Path, default=None)
    p_lck.add_argument("--allow-extensions", action="store_true", help="Permit validating extension-backed projects during lock")

    p_unl = sub.add_parser("unlock", help="Explicitly unlock an object in out-of-band .locks.json")
    p_unl.add_argument("project_dir", type=Path)
    p_unl.add_argument("object_id", type=str)

    p_edt = sub.add_parser("edit", help="Apply atomic, lock-preserving incremental edits to an existing figure.project/")
    p_edt.add_argument("project_dir", type=Path)
    p_edt.add_argument("--patch", type=Path, default=None, help="JSON file with list of edit operations")
    p_edt.add_argument("--set-param", action="append", help="OID:KEY=JSON_VAL (repeatable)")
    p_edt.add_argument("--scale-param", action="append", help="OID:KEY=FACTOR (repeatable)")
    p_edt.add_argument("--set-color", action="append", help="COLOR_KEY=#RRGGBB (repeatable)")
    p_edt.add_argument("--set-camera-eye", action="append", help="GROUP_ID=x,y,z (repeatable)")
    p_edt.add_argument("--move-node", action="append", help="NODE_ID=dx_mm,dy_mm (repeatable)")
    p_edt.add_argument("--set-text", action="append", help="KIND:ID:FIELD=VALUE or title=VALUE (repeatable)")
    p_edt.add_argument("--set-modality", default=None, choices=["vector_2d", "2.5d", "hybrid_3d", "full_3d"])
    p_edt.add_argument("--via-override", action="store_true", help="Write edits to edit_state.user_overrides to preserve locks")
    p_edt.add_argument("--backend", default="auto", choices=["auto", "blender", "ospray", "jolteon", "vector2d"])
    p_edt.add_argument("--samples", type=int, default=None, help="Override render samples (default: inherit existing project cache samples or quality default)")
    p_edt.add_argument("--quality", default=None, choices=["publication", "draft"], help="Switch render quality tier (default: inherit existing project quality)")
    p_edt.add_argument("--base-dir", type=Path, default=None, help="Base directory for resolving relative scientific data files")
    p_edt.add_argument("--no-recompile", action="store_true", help="Update figure_ir.json/.locks.json without recompiling SVG/PPTX")
    p_edt.add_argument("--dry-run", action="store_true", help="Validate edit operations without modifying any file on disk")
    p_edt.add_argument("--allow-extensions", action="store_true", help="Explicitly permit running sandboxed Python Mesh extensions")

    p_aud = sub.add_parser("audit", help="Run L1-L5 scientific, CVD color, render, layout & publication audit")
    p_aud.add_argument("project_dir", type=Path)
    p_aud.add_argument("--journal", default="custom", type=_journal_arg(allow_canvas=False))
    p_aud.add_argument("--base-dir", type=Path, default=None, help="Base directory for resolving relative scientific data files")
    p_aud.add_argument("--out", type=Path, default=None, help="Optional path to save JSON critique report")
    p_aud.add_argument("--strict", action="store_true", help="Exit non-zero on warnings as well as errors")
    p_aud.add_argument("--strict-aesthetic", action="store_true", help="Include Phase 37 aesthetic checks in the hard verdict")

    p_rev = sub.add_parser("review", help="Review a project or PNG, JPEG, WebP, TIFF, SVG, PDF or PPTX without YAML or compilation")
    p_rev.add_argument("figure_file", type=Path)
    p_rev.add_argument("--journal", default="nature_double", type=_journal_arg(allow_canvas=True))
    p_rev.add_argument("--target-width-mm", type=float, default=None)
    p_rev.add_argument("--out", type=Path, default=None)
    p_rev.add_argument("--board", type=Path, help="Optional white/gray raster comparison JPEG")

    p_init = sub.add_parser("init", help="Scaffold a free_canvas flow.yaml from a folder of images, SVGs, meshes, or CIFs")
    p_init.add_argument("source_dir", type=Path)
    p_init.add_argument("--out", type=Path, default=None, help="Output flow.yaml path (default: <source_dir>/flow.yaml)")
    p_init.add_argument("--journal", default="nature_double", type=_journal_arg(allow_canvas=True))
    p_init.add_argument("--paper-style", default=None, help="Built-in name or local YAML/JSON")
    p_init.add_argument("--cols", type=int, default=None, help="Override column count")
    p_init.add_argument("--font-pair", default=None, choices=["en_nature", "en_serif", "cn_nature", "cn_sans"], help="Preset Latin/CJK font pairing")
    p_init.add_argument("--preview", action="store_true", help="Immediately build a preview figure.project/")

    p_imp = sub.add_parser("import", help="Import a PowerPoint draft (.pptx) into an editable free_canvas project")
    p_imp.add_argument("pptx_file", type=Path)
    p_imp.add_argument("--out", type=Path, required=True, help="Output directory for flow.yaml and extracted assets/")
    p_imp.add_argument("--journal", default="nature_double", type=_journal_arg(allow_canvas=True))
    p_imp.add_argument("--paper-style", default=None, help="Built-in name or local YAML/JSON")
    p_imp.add_argument("--slide", type=int, default=0, help="0-based slide index (default: 0)")

    p_sync = sub.add_parser("sync", help="Sync moved shapes and edited text from an edited PPTX back into flow.yaml")
    p_sync.add_argument("pptx_file", type=Path)
    p_sync.add_argument("--to", dest="flow_yaml", type=Path, required=True, help="Target flow.yaml to patch")
    p_sync.add_argument("--slide", type=int, default=0, help="0-based slide index (default: 0)")
    p_sync.add_argument("--dry-run", action="store_true", help="Compute sync diff without writing flow.yaml")
    p_sync.add_argument("--no-backup", action="store_true", help="Skip creating a .bak backup before patching")

    p_prev = sub.add_parser("preview", help="Start local live-reload SVG inspector, anchor picker, and drag-to-edit server")
    p_prev.add_argument("flow_yaml", type=Path)
    p_prev.add_argument("--out", type=Path, default=None, help="Build directory (default: <flow_yaml_dir>/figure.project)")
    p_prev.add_argument("--port", type=int, default=8765, help="Localhost port (default: 8765; 0 for ephemeral)")
    p_prev.add_argument("--no-open", action="store_true", help="Do not launch the default web browser")

    p_mesh = sub.add_parser("mesh", help="Studio photography utilities for external 3D meshes and CIF crystals")
    mesh_sub = p_mesh.add_subparsers(dest="mesh_cmd", required=True)
    p_mesh_shoot = mesh_sub.add_parser("shoot", help="Render multi-view transparent Cycles studio PNGs and contact sheet")
    p_mesh_shoot.add_argument("mesh_file", type=Path)
    p_mesh_shoot.add_argument("--out", type=Path, required=True, help="Output directory for studio PNGs and manifest")
    p_mesh_shoot.add_argument("--preset", default="journal_studio", choices=list(LOOKDEV_PRESETS))
    p_mesh_shoot.add_argument("--views", action="append", default=None, help="Comma-separated or repeatable name:az:el or preset name (top, front_iso, hero)")
    p_mesh_shoot.add_argument("--resolution", type=int, default=1024, help="Longest-edge render resolution in [64, 4096]")
    p_mesh_shoot.add_argument("--aspect", default=None, help="Optional aspect ratio (e.g. 16:9 or 1.94) for non-square renders")
    p_mesh_shoot.add_argument("--tight-crop", action="store_true", help="Trim transparent margins and remap anchors_uv.json")
    p_mesh_shoot.add_argument("--samples", type=int, default=24, help="Cycles samples (default: 24)")
    p_mesh_shoot.add_argument("--material", default=None, help="Optional '#RRGGBB' material override")
    p_mesh_shoot.add_argument("--perspective", action="store_true", help="Use perspective camera instead of orthographic")

    p_smcp = sub.add_parser("setup-mcp", help="Generate or atomically merge MCP client configuration for scidrawing")
    p_smcp.add_argument("--client", default="generic", choices=list(SUPPORTED_MCP_CLIENTS))
    p_smcp.add_argument("--workspace", type=Path, default=Path("."), help="Workspace root directory (default: .)")
    p_smcp.add_argument("--allow-roots", action="append", default=[], type=Path, help="Additional allowed root directory (repeatable)")
    p_smcp.add_argument("--use-python-module", action="store_true", help="Launch via `python -m sci_fig.mcp` to avoid Windows .exe lock on upgrade")
    p_smcp.add_argument("--profile", default="core", choices=list(SUPPORTED_MCP_PROFILES), help="MCP tool profile: core (8 tools) or full (28 tools)")
    p_smcp.add_argument("--write", action="store_true", help="Atomically merge into the target client config JSON")
    p_smcp.add_argument("--config-path", type=Path, default=None, help="Explicit JSON config file path")

    p_ref = sub.add_parser("analyze-ref", help="Extract quantitative design grammar from a reference figure image")
    p_ref.add_argument("image_path", type=Path)
    p_ref.add_argument("--max-colors", type=int, default=5)
    p_ref.add_argument("--out", type=Path, default=None, help="Optional path to save reference_style_brief.json")
    p_ref.add_argument("--paper-style-out", type=Path)
    p_ref.add_argument("--skeleton-out", type=Path, default=None, help="Optional path to write a free_canvas layout skeleton YAML")
    p_ref.add_argument("--canvas-preset", default="nature_double", type=_journal_arg(allow_canvas=True))
    p_ref.add_argument("--style", choices=list(STYLE_PRESETS))
    p_ref.add_argument("--journal-style", choices=JOURNAL_STYLES)

    p_exp = sub.add_parser("export", help="Export compiled figure.project/ to vector PDF and 300/600 DPI PNG/TIFF")
    p_exp.add_argument("project_dir", type=Path)
    p_exp.add_argument("--formats", default="pdf,png,tiff", help="Comma-separated formats: pdf,png,tiff")
    p_exp.add_argument("--dpi", type=int, default=300, help="Raster DPI in [150, 1200] (default: 300)")
    p_exp.add_argument("--out-dir", type=Path, default=None, help="Output directory (default: <project_dir>/exports)")
    p_exp.add_argument("--allow-draft", action="store_true", help="Explicitly permit exporting a draft-quality preview project")

    p_del = sub.add_parser("deliver", help="Atomic strict publication delivery (optional PPTX sync + final rebuild + audit + text truth + 5-format export & review)")
    p_del.add_argument("flow_yaml", type=Path, help="Source flow.yaml specification")
    p_del.add_argument("--out", type=Path, required=True, help="Target figure.project output directory")
    p_del.add_argument("--sync", dest="sync_pptx", type=Path, default=None, help="Optional edited PPTX to sync before final rebuild")
    p_del.add_argument("--slide", type=int, default=0, help="0-based slide index for --sync PPTX (default: 0)")
    p_del.add_argument("--journal", default="nature_double", type=_journal_arg(allow_canvas=True), help="Journal compliance preset or SciFigureAtlas journal (default: nature_double)")
    p_del.add_argument("--formats", default="pdf,png,tiff", help="Comma-separated export formats: pdf,png,tiff (default: pdf,png,tiff)")
    p_del.add_argument("--dpi", type=int, default=600, help="Publication raster export DPI in [150, 1200] (default: 600)")
    p_del.add_argument("--manifest", dest="manifest_path", type=Path, default=None, help="Optional scientific text truth manifest JSON")
    p_del.add_argument("--export-dir", type=Path, default=None, help="Optional custom export directory (default: <out>/exports)")
    p_del.add_argument("--paper-style", default=None, help="Optional built-in paper style name or local YAML/JSON")
    p_del.add_argument("--strict", action="store_true", help="Fail delivery on warnings as well as errors")
    p_del.add_argument("--no-svg-geometry", action="store_true", help="Skip headless Chrome CDP SVG glyph geometry QA")
    p_del.add_argument("--allow-draft", action="store_true", help="Explicitly permit exporting a draft-quality project")

    p_lay = sub.add_parser("layout", help="Generate deterministic physical-mm layout coordinates for a narrative preset")
    p_lay.add_argument("--preset", required=True, choices=list(LAYOUT_PRESETS))
    p_lay.add_argument("--width-mm", type=float, default=183.0)
    p_lay.add_argument("--panels", type=int, default=4)
    p_lay.add_argument("--style-profile", default="nature", choices=list(STYLE_PROFILES))
    p_lay.add_argument("--modality", default="hybrid_3d", choices=["vector_2d", "2.5d", "hybrid_3d", "full_3d"])
    p_lay.add_argument("--font-family", default="Arial", choices=["Arial", "Times New Roman"])
    p_lay.add_argument("--no-legend", action="store_true")

    p_ext = sub.add_parser("ext", help="Inspect, determinism-check, or approve Extension Mode Python Mesh scripts")
    ext_sub = p_ext.add_subparsers(dest="ext_cmd", required=True)
    p_ext_chk = ext_sub.add_parser("check", help="Run AST guard + dual-run determinism verification on a script")
    p_ext_chk.add_argument("script_path", type=Path)
    p_ext_chk.add_argument("--seed", type=int, default=42)
    p_ext_app = ext_sub.add_parser("approve", help="Record a human-reviewed extension SHA-256 into the approval registry")
    p_ext_app.add_argument("sha_or_script", type=str, help="64-hex SHA-256 or path to .py script to hash & approve")
    p_ext_app.add_argument("--label", default="", help="Optional human note")
    p_ext_app.add_argument("--registry", type=Path, default=None, help="Optional override approval registry path")

    p_mcp = sub.add_parser("mcp", help="Run lightweight deterministic MCP stdio server")
    p_mcp.add_argument("--workspace", type=Path, default=Path("."), help="Workspace root directory (default: .)")
    p_mcp.add_argument("--allow-roots", action="append", default=[], type=Path, help="Additional allowed root directory (repeatable)")
    p_mcp.add_argument("--lock-timeout", type=float, default=15.0, help="Exclusive project lock timeout in seconds")
    p_mcp.add_argument("--profile", default="full", choices=list(SUPPORTED_MCP_PROFILES), help="Exposed tool profile: core (8 tools) or full (28 tools)")
    p_mcp.add_argument("--enable-extensions", action="store_true", help="Allow human-approved SHA-256 extensions in MCP mode")
    p_mcp.add_argument("--approval-registry", type=Path, default=None, help="Path to approved_extensions.json outside workspace")

    args = parser.parse_args(argv)
    try:
        return _dispatch(args, parser)
    except MissingOptionalDependencyError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        if "MISSING_OPTIONAL_DEPENDENCY" in str(exc):
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        raise


def _dispatch(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.cmd == "probe":
        print(json.dumps(probe_capabilities(redact_paths=args.redact_paths), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "styles":
        print(json.dumps(dict(paper_styles=BUILTIN_PAPER_STYLES, styles=STYLE_PRESETS,
                              finishes=FINISH_PRESETS, lighting=LIGHTING_MOODS), indent=2))
        return 0

    if args.cmd == "paper":
        try:
            from sci_fig.paper_set import build_paper
            result = build_paper(args.paper_yaml, args.out, quality=args.quality,
                                 paper_style=args.paper_style, only=args.only, samples=args.samples)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd in ("asset", "flow"):
        from sci_fig.explore import explore_asset, explore_flow, pick_variant
        from sci_fig.flow_specs import build_flow
        from sci_fig.modeling import build_asset, list_history, revert_project
        try:
            if args.action in ("build", "explore") and not args.spec_file.is_file():
                raise ValueError(f"Spec file not found: {args.spec_file}. Check the YAML/JSON path relative to the current directory.")
            if args.action == "history":
                result = list_history(args.out_dir)
            elif args.action == "revert":
                result = revert_project(args.out_dir, args.rev, kind=args.cmd, quality=args.quality, samples=args.samples)
            else:
                opts = dict(out=args.out, paper_style=args.paper_style, changes=args.changes, samples=args.samples)
                if args.action == "explore":
                    explore_spec = explore_asset if args.cmd == "asset" else explore_flow
                    result = explore_spec(args.spec_file, vary=args.vary, variants=args.variants, **opts)
                elif args.action == "pick":
                    result = pick_variant(args.spec_file, args.choice, kind=args.cmd, quality=args.quality,
                                          style=args.style, save_style=args.save_style, **opts)
                else:
                    build_spec = build_asset if args.cmd == "asset" else build_flow
                    eff_quality = args.quality
                    if args.cmd == "flow":
                        eff_quality = args.quality or ("preview" if args.fast_preview else "final")
                        opts["debug_grid"] = args.debug_grid
                        opts["autofix"] = bool(args.autofix)
                        opts["write_back"] = bool(args.write_back)
                        opts["journal"] = args.journal
                        if args.fast_preview:
                            opts["fast_preview"] = True
                    result = build_spec(args.spec_file, quality=eff_quality, style=args.style, **opts)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "init":
        try:
            from sci_fig.pptx_bridge import init_from_folder

            result = init_from_folder(
                args.source_dir,
                out_yaml=args.out,
                journal=args.journal,
                paper_style=args.paper_style,
                cols=args.cols,
                font_pair=args.font_pair,
                build_preview=bool(args.preview),
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "import":
        try:
            from sci_fig.pptx_bridge import import_from_pptx

            result = import_from_pptx(
                args.pptx_file,
                args.out,
                journal=args.journal,
                paper_style=args.paper_style,
                slide_index=args.slide,
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "sync":
        try:
            from sci_fig.pptx_bridge import sync_from_pptx

            result = sync_from_pptx(
                args.pptx_file,
                args.flow_yaml,
                slide_index=args.slide,
                dry_run=bool(args.dry_run),
                backup=not bool(args.no_backup),
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "preview":
        try:
            from sci_fig.export.chrome_session import shutdown_preview_chrome
            from sci_fig.preview_server import serve_preview

            try:
                session = serve_preview(
                    args.flow_yaml,
                    out_dir=args.out,
                    port=args.port,
                    open_browser=not bool(args.no_open),
                    block=True,
                )
            finally:
                shutdown_preview_chrome()
            if session is not None:
                print(
                    json.dumps(
                        {"ok": True, "url": session.url, "flow_yaml": str(args.flow_yaml)},
                        indent=2,
                        ensure_ascii=False,
                    )
                )
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "mesh":
        try:
            if args.mesh_cmd == "shoot":
                from sci_fig.backends.mesh_shoot import shoot_external_mesh

                views = _parse_mesh_views(args.views)
                shoot_kwargs: Dict[str, Any] = dict(
                    preset=args.preset,
                    views=views,
                    resolution=args.resolution,
                    samples=args.samples,
                    ortho=not bool(args.perspective),
                    material_override=args.material,
                )
                if args.aspect is not None:
                    shoot_kwargs["aspect"] = args.aspect
                if args.tight_crop:
                    shoot_kwargs["tight_crop"] = True
                result = shoot_external_mesh(args.mesh_file, args.out, **shoot_kwargs)
                print(json.dumps(result, indent=2, ensure_ascii=False))
                return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "setup-mcp":
        try:
            result = setup_mcp_client(
                args.client,
                args.workspace,
                profile=args.profile,
                allow_roots=args.allow_roots,
                prefer_python_module=bool(args.use_python_module),
                write=bool(args.write),
                config_path=args.config_path,
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "install-runtime":
        try:
            if args.runtime == "bpy":
                res = install_bpy_runtime(
                    target_dir=args.target_dir,
                    version=args.version or DEFAULT_BPY_VERSION,
                    python_exe=args.python,
                    mirror=args.mirror,
                    force=bool(args.force),
                    dry_run=bool(args.dry_run),
                    run_smoke=not bool(args.skip_smoke),
                )
            else:
                res = install_ospray_runtime(
                    target_dir=args.target_dir,
                    version=args.version or DEFAULT_OSPRAY_VERSION,
                    archive_path=args.archive,
                    url=args.url,
                    expected_sha256=args.sha256,
                    force=bool(args.force),
                    dry_run=bool(args.dry_run),
                    run_smoke=not bool(args.skip_smoke),
                )
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "mcp":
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

    if args.cmd == "export":
        try:
            fmts = [f.strip() for f in args.formats.split(",") if f.strip()]
            res = export_figure_project(
                args.project_dir,
                formats=fmts,
                dpi=args.dpi,
                out_dir=args.out_dir,
                allow_draft=bool(args.allow_draft),
            )
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "deliver":
        try:
            from sci_fig.deliver import deliver_figure

            fmts = [f.strip() for f in args.formats.split(",") if f.strip()]
            res = deliver_figure(
                args.flow_yaml,
                args.out,
                sync_pptx=args.sync_pptx,
                slide_index=args.slide,
                journal=args.journal,
                formats=fmts,
                dpi=args.dpi,
                strict=bool(args.strict),
                check_svg_geometry=not bool(args.no_svg_geometry),
                manifest_path=args.manifest_path,
                export_dir=args.export_dir,
                allow_draft=bool(args.allow_draft),
                paper_style=args.paper_style,
            )
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0 if res.get("delivery_ready") else 1
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "plan":
        try:
            if args.out.parent.resolve() != args.ir_file.parent.resolve() or args.out.suffix.lower() != ".json":
                raise ValueError("Choose a new JSON beside the source to preserve relative paths.")
            source = json.loads(args.ir_file.read_text(encoding="utf-8"))
            draft = plan_narrative_layout(source, base_dir=args.ir_file.parent)
            data = json.dumps(draft, indent=2, ensure_ascii=False)
            with args.out.open("x", encoding="utf-8") as output:
                output.write(data + "\n")
        except (ValueError, OSError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(f"Draft: {args.out}")
        return 0

    if args.cmd == "layout":
        res = generate_layout_preset(
            args.preset,
            width_mm=args.width_mm,
            n_panels=args.panels,
            include_legend=not args.no_legend,
            style_profile=args.style_profile,
            modality=args.modality,
            font_family=args.font_family,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "ext":
        try:
            if args.ext_cmd == "check":
                res = check_extension_determinism(args.script_path, seed=args.seed)
                print(json.dumps(res, indent=2, ensure_ascii=False))
                return 0
            if args.ext_cmd == "approve":
                cand = Path(args.sha_or_script)
                if cand.is_file():
                    sha = compute_script_sha256(cand)
                    lbl = args.label or cand.name
                else:
                    sha = args.sha_or_script.strip()
                    lbl = args.label
                reg = approve_extension_sha(sha, label=lbl, registry_path=args.registry)
                print(json.dumps({"ok": True, "sha256": sha.lower(), "registry": str(reg)}, indent=2, ensure_ascii=False))
                return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "validate":
        ir = json.loads(args.ir_file.read_text(encoding="utf-8"))
        errs = validate_ir_v1(ir, base_dir=args.ir_file.parent)
        if errs:
            for e in errs:
                print("ERROR:", e, file=sys.stderr)
            return 1
        print(f"PASS: {args.ir_file}")
        return 0

    if args.cmd == "lock":
        try:
            res = apply_incremental_edit(
                args.project_dir,
                [{"op": "lock", "object_id": args.object_id}],
                recompile=False,
                base_dir=args.base_dir,
                allow_extensions=bool(args.allow_extensions),
                trust_mode="cli",
            )
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "unlock":
        removed = unlock_out_of_band_object(args.project_dir, args.object_id)
        if not removed:
            print(f"NOT_FOUND: '{args.object_id}' is not locked in {args.project_dir / '.locks.json'}", file=sys.stderr)
            return 1
        print(f"UNLOCKED: '{args.object_id}' in {args.project_dir / '.locks.json'}")
        return 0

    if args.cmd == "edit":
        try:
            ops = _parse_cli_edit_ops(args)
            if not ops:
                print("ERROR: no edit operations specified; provide --patch or at least one --set-* flag", file=sys.stderr)
                return 2
            render_params: Dict[str, Any] = {}
            if args.samples is not None:
                render_params["samples"] = args.samples
            if args.quality is not None:
                render_params["quality"] = args.quality
            res = apply_incremental_edit(
                args.project_dir,
                ops,
                recompile=not args.no_recompile,
                backend_tag=args.backend,
                render_params=render_params or None,
                base_dir=args.base_dir,
                dry_run=args.dry_run,
                allow_extensions=bool(args.allow_extensions),
                trust_mode="cli",
            )
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "build":
        ir = json.loads(args.ir_file.read_text(encoding="utf-8"))
        eff_modality = args.modality or ir.get("visual_direction", {}).get("modality")
        if args.backend == "vector2d":
            if args.modality in ("hybrid_3d", "full_3d"):
                print(
                    f"ERROR: --backend vector2d conflicts with --modality {args.modality}",
                    file=sys.stderr,
                )
                return 2
            if args.modality in ("vector_2d", "2.5d"):
                ir["visual_direction"]["modality"] = args.modality
            elif eff_modality not in ("vector_2d", "2.5d"):
                ir["visual_direction"]["modality"] = "vector_2d"
        elif eff_modality in ("vector_2d", "2.5d") and args.backend in ("blender", "ospray", "jolteon"):
            print(
                f"ERROR: --backend {args.backend} conflicts with modality {eff_modality}",
                file=sys.stderr,
            )
            return 2
        elif args.modality:
            ir["visual_direction"]["modality"] = args.modality
        bld_rp: Dict[str, Any] = {"quality": args.quality}
        if args.samples is not None:
            bld_rp["samples"] = args.samples
        res = compile_figure_v1(
            ir,
            args.out_dir,
            backend_tag=args.backend,
            render_params=bld_rp,
            base_dir=args.ir_file.parent,
            allow_extensions=bool(args.allow_extensions),
            trust_mode="cli",
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "audit":
        if args.out is not None:
            out_res = args.out.resolve()
            proj_res = args.project_dir.resolve()
            protected = {
                (proj_res / "figure_ir.json").resolve(),
                (proj_res / "figure_editable.svg").resolve(),
                (proj_res / "figure_editable.pptx").resolve(),
                (proj_res / ".locks.json").resolve(),
            }
            assets_res = (proj_res / "assets").resolve()
            in_assets = False
            try:
                out_res.relative_to(assets_res)
                in_assets = True
            except ValueError:
                in_assets = False
            if out_res in protected or in_assets:
                print(
                    f"ERROR: --out '{args.out}' cannot overwrite protected project deliverable or assets/",
                    file=sys.stderr,
                )
                return 2
        report = audit_figure_project(args.project_dir, journal_preset=args.journal, base_dir=args.base_dir,
                                      strict_aesthetic=args.strict_aesthetic)
        payload = json.dumps(report, indent=2, ensure_ascii=False)
        if args.out is not None:
            atomic_write_text(args.out, payload)
        print(payload)
        if report["overall_status"] == "FAIL":
            return 1
        if args.strict and report["overall_status"] == "WARN":
            return 1
        return 0

    if args.cmd == "review":
        try:
            paths = [p.resolve() for p in (args.figure_file, args.board, args.out) if p is not None]
            if len(set(paths)) != len(paths):
                parser.error("Review input, report and board must use separate paths")
            if args.board:
                from sci_fig.validation.external_review import RASTERS
                if args.figure_file.suffix.lower() not in RASTERS or args.board.suffix.lower() not in (".jpg", ".jpeg"):
                    parser.error("--board requires a raster input and a JPEG destination")
            report = review_external_figure(args.figure_file, journal=args.journal, target_width_mm=args.target_width_mm)
            if args.board and report["status"] != "FAIL":
                from tempfile import TemporaryDirectory
                from sci_fig.validation.render_audit import inspect_render_image
                with TemporaryDirectory() as temp:
                    inspect_render_image(args.figure_file, Path(temp))
                    args.board.write_bytes((Path(temp)/"inspect_render.jpg").read_bytes())
            payload = json.dumps(report, indent=2, ensure_ascii=False)
            if args.out is not None:
                atomic_write_text(args.out, payload)
            print(payload)
            return 0 if report["status"] == "PASS" else 1
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.cmd == "analyze-ref":
        if args.paper_style_out and (args.paper_style_out.resolve() == args.image_path.resolve()
                                    or (args.out and args.paper_style_out.resolve() == args.out.resolve())):
            parser.error("Use separate paths for the image, brief and paper style")
        if args.out is not None and args.out.resolve() == args.image_path.resolve():
            print(
                f"ERROR: --out '{args.out}' cannot overwrite input reference image '{args.image_path}'",
                file=sys.stderr,
            )
            return 2
        if args.skeleton_out is not None:
            skel_res = args.skeleton_out.resolve()
            other_paths = [
                p.resolve()
                for p in (args.image_path, args.out, args.paper_style_out)
                if p is not None
            ]
            if skel_res in other_paths:
                print(
                    f"ERROR: --skeleton-out '{args.skeleton_out}' must not overwrite image, --out, or --paper-style-out",
                    file=sys.stderr,
                )
                return 2
        brief = analyze_reference_image(args.image_path, max_colors=args.max_colors)
        if args.paper_style_out:
            ps = reference_brief_to_paper_style(brief, style=args.style, journal_style=args.journal_style)
            save_paper_style(args.paper_style_out, ps)
        if args.skeleton_out is not None:
            skeleton = extract_layout_skeleton(
                args.image_path,
                canvas_preset=args.canvas_preset,
                max_colors=args.max_colors,
            )
            write_layout_skeleton_yaml(skeleton, args.skeleton_out)
            brief = {**brief, "skeleton_out": str(args.skeleton_out), "canvas_preset": args.canvas_preset}
        payload = json.dumps(brief, indent=2, ensure_ascii=False)
        if args.out is not None:
            atomic_write_text(args.out, payload)
        print(payload)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
