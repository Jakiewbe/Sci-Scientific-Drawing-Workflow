"""CLI entrypoint for sci-fig: probe | validate | build | unlock."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sci_fig.backends.capabilities import probe_capabilities
from sci_fig.compositor.cache import unlock_out_of_band_object
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.ir.validator import validate_ir_v1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="sci-fig", description="Agent-native Scientific Illustration Infrastructure CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("probe", help="Inspect available local geometry/render backends and QA viewers")

    p_val = sub.add_parser("validate", help="Validate a Figure IR v1 JSON file")
    p_val.add_argument("ir_file", type=Path)

    p_bld = sub.add_parser("build", help="Compile a Figure IR v1 JSON file into SVG, PPTX, and figure.project/")
    p_bld.add_argument("ir_file", type=Path)
    p_bld.add_argument("--out-dir", type=Path, required=True)
    p_bld.add_argument("--backend", default="auto", choices=["auto", "blender", "jolteon", "vector2d"])
    p_bld.add_argument("--samples", type=int, default=20)
    p_bld.add_argument("--modality", default=None, choices=["vector_2d", "hybrid_3d", "full_3d"])

    p_unl = sub.add_parser("unlock", help="Explicitly unlock an object in out-of-band .locks.json")
    p_unl.add_argument("project_dir", type=Path)
    p_unl.add_argument("object_id", type=str)

    args = parser.parse_args(argv)

    if args.cmd == "probe":
        print(json.dumps(probe_capabilities(), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "validate":
        ir = json.loads(args.ir_file.read_text(encoding="utf-8"))
        errs = validate_ir_v1(ir, base_dir=args.ir_file.parent)
        if errs:
            for e in errs:
                print("ERROR:", e, file=sys.stderr)
            return 1
        print(f"PASS: {args.ir_file}")
        return 0

    if args.cmd == "unlock":
        removed = unlock_out_of_band_object(args.project_dir, args.object_id)
        if not removed:
            print(f"NOT_FOUND: '{args.object_id}' is not locked in {args.project_dir / '.locks.json'}", file=sys.stderr)
            return 1
        print(f"UNLOCKED: '{args.object_id}' in {args.project_dir / '.locks.json'}")
        return 0

    if args.cmd == "build":
        ir = json.loads(args.ir_file.read_text(encoding="utf-8"))
        # Align --backend and --modality cleanly (fail fast on explicit conflicts in either direction)
        if args.backend == "vector2d":
            if args.modality in ("hybrid_3d", "full_3d"):
                print(
                    f"ERROR: --backend vector2d conflicts with --modality {args.modality}",
                    file=sys.stderr,
                )
                return 2
            ir["visual_direction"]["modality"] = "vector_2d"
        elif args.modality == "vector_2d" and args.backend in ("blender", "jolteon"):
            print(
                f"ERROR: --backend {args.backend} conflicts with --modality vector_2d",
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

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
