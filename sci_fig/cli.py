"""CLI entrypoint for sci-fig: probe | validate | build | lock | unlock | edit | audit | analyze-ref | mcp."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

from sci_fig.backends.capabilities import probe_capabilities
from sci_fig.compositor.atomic import atomic_write_text
from sci_fig.compositor.cache import unlock_out_of_band_object
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.compositor.editor import apply_incremental_edit
from sci_fig.design.reference_analyzer import analyze_reference_image
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.mcp.sandbox import SandboxError
from sci_fig.mcp.server import run_mcp_server
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.publication_audit import JOURNAL_PRESETS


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
    parser = argparse.ArgumentParser(prog="sci-fig", description="Agent-native Scientific Illustration Infrastructure CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prb = sub.add_parser("probe", help="Inspect available local geometry/render backends and QA viewers")
    p_prb.add_argument("--redact-paths", action="store_true", help="Omit host absolute binary paths from output")

    p_val = sub.add_parser("validate", help="Validate a Figure IR v1 JSON file")
    p_val.add_argument("ir_file", type=Path)

    p_bld = sub.add_parser("build", help="Compile a Figure IR v1 JSON file into SVG, PPTX, and figure.project/")
    p_bld.add_argument("ir_file", type=Path)
    p_bld.add_argument("--out-dir", type=Path, required=True)
    p_bld.add_argument("--backend", default="auto", choices=["auto", "blender", "jolteon", "vector2d"])
    p_bld.add_argument("--samples", type=int, default=20)
    p_bld.add_argument("--modality", default=None, choices=["vector_2d", "2.5d", "hybrid_3d", "full_3d"])

    p_lck = sub.add_parser("lock", help="Explicitly lock an object in figure_ir.json and out-of-band .locks.json")
    p_lck.add_argument("project_dir", type=Path)
    p_lck.add_argument("object_id", type=str)
    p_lck.add_argument("--base-dir", type=Path, default=None)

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
    p_edt.add_argument("--backend", default="auto", choices=["auto", "blender", "jolteon", "vector2d"])
    p_edt.add_argument("--samples", type=int, default=None, help="Override render samples (default: inherit existing project cache samples or 20)")
    p_edt.add_argument("--base-dir", type=Path, default=None, help="Base directory for resolving relative scientific data files")
    p_edt.add_argument("--no-recompile", action="store_true", help="Update figure_ir.json/.locks.json without recompiling SVG/PPTX")
    p_edt.add_argument("--dry-run", action="store_true", help="Validate edit operations without modifying any file on disk")

    p_aud = sub.add_parser("audit", help="Run L1-L5 scientific, CVD color, render, layout & publication audit")
    p_aud.add_argument("project_dir", type=Path)
    p_aud.add_argument("--journal", default="custom", choices=sorted(JOURNAL_PRESETS.keys()))
    p_aud.add_argument("--base-dir", type=Path, default=None, help="Base directory for resolving relative scientific data files")
    p_aud.add_argument("--out", type=Path, default=None, help="Optional path to save JSON critique report")
    p_aud.add_argument("--strict", action="store_true", help="Exit non-zero on warnings as well as errors")

    p_ref = sub.add_parser("analyze-ref", help="Extract quantitative design grammar from a reference figure image")
    p_ref.add_argument("image_path", type=Path)
    p_ref.add_argument("--max-colors", type=int, default=5)
    p_ref.add_argument("--out", type=Path, default=None, help="Optional path to save reference_style_brief.json")

    p_mcp = sub.add_parser("mcp", help="Run lightweight deterministic MCP stdio server")
    p_mcp.add_argument("--workspace", type=Path, default=Path("."), help="Workspace root directory (default: .)")
    p_mcp.add_argument("--lock-timeout", type=float, default=15.0, help="Exclusive project lock timeout in seconds")

    args = parser.parse_args(argv)

    if args.cmd == "probe":
        print(json.dumps(probe_capabilities(redact_paths=args.redact_paths), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "mcp":
        if args.lock_timeout <= 0:
            print("ERROR: --lock-timeout must be > 0", file=sys.stderr)
            return 2
        try:
            return run_mcp_server(args.workspace, lock_timeout_sec=args.lock_timeout)
        except SandboxError as exc:
            print(f"ERROR [{exc.code}]: {exc.message}", file=sys.stderr)
            return 2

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
            render_params = {"samples": args.samples} if args.samples is not None else None
            res = apply_incremental_edit(
                args.project_dir,
                ops,
                recompile=not args.no_recompile,
                backend_tag=args.backend,
                render_params=render_params,
                base_dir=args.base_dir,
                dry_run=args.dry_run,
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
        elif eff_modality in ("vector_2d", "2.5d") and args.backend in ("blender", "jolteon"):
            print(
                f"ERROR: --backend {args.backend} conflicts with modality {eff_modality}",
                file=sys.stderr,
            )
            return 2
        elif args.modality:
            ir["visual_direction"]["modality"] = args.modality
        res = compile_figure_v1(
            ir,
            args.out_dir,
            backend_tag=args.backend,
            render_params={"samples": args.samples},
            base_dir=args.ir_file.parent,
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
        report = audit_figure_project(args.project_dir, journal_preset=args.journal, base_dir=args.base_dir)
        payload = json.dumps(report, indent=2, ensure_ascii=False)
        if args.out is not None:
            atomic_write_text(args.out, payload)
        print(payload)
        if report["overall_status"] == "FAIL":
            return 1
        if args.strict and report["overall_status"] == "WARN":
            return 1
        return 0

    if args.cmd == "analyze-ref":
        if args.out is not None and args.out.resolve() == args.image_path.resolve():
            print(
                f"ERROR: --out '{args.out}' cannot overwrite input reference image '{args.image_path}'",
                file=sys.stderr,
            )
            return 2
        brief = analyze_reference_image(args.image_path, max_colors=args.max_colors)
        payload = json.dumps(brief, indent=2, ensure_ascii=False)
        if args.out is not None:
            atomic_write_text(args.out, payload)
        print(payload)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
