"""CLI entrypoint for sci-fig: probe | validate | build | unlock | audit | analyze-ref."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from sci_fig.backends.capabilities import probe_capabilities
from sci_fig.compositor.cache import unlock_out_of_band_object
from sci_fig.compositor.compiler import compile_figure_v1
from sci_fig.design.reference_analyzer import analyze_reference_image
from sci_fig.ir.validator import validate_ir_v1
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.publication_audit import JOURNAL_PRESETS


def _atomic_write_text(dest: Path, content: str) -> None:
    """Atomically write UTF-8 text via an exclusively created unique temp file in dest.parent."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(str(tmp_path), str(dest))
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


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
        eff_modality = args.modality or ir.get("visual_direction", {}).get("modality")
        if args.backend == "vector2d":
            if args.modality in ("hybrid_3d", "full_3d"):
                print(
                    f"ERROR: --backend vector2d conflicts with --modality {args.modality}",
                    file=sys.stderr,
                )
                return 2
            ir["visual_direction"]["modality"] = "vector_2d"
        elif eff_modality == "vector_2d" and args.backend in ("blender", "jolteon"):
            print(
                f"ERROR: --backend {args.backend} conflicts with modality vector_2d",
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
            _atomic_write_text(args.out, payload)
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
            _atomic_write_text(args.out, payload)
        print(payload)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
