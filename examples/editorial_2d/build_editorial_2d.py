"""Build the repository-owned pure-vector editorial 2D example library."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from sci_fig.flow_specs import compile_flow_spec, load_flow_spec
from sci_fig.validation.critique import audit_figure_project

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = Path(__file__).resolve().parent
NAMES = (
    "01_catalysis_challenges_vs_this_work",
    "02_battery_sei_solvation_loupe",
    "03_ai4sci_multimodal_pipeline",
    "04_photoredox_dual_catalysis",
    "05_sac_co2rr_tandem_pathway",
    "06_aqueous_zn_battery_solvation",
    "07_perovskite_interface_passivation",
    "08_biomimetic_cof_membrane_transport",
    "09_cell_signaling_lnp_endocytosis",
    "10_crispr_enzyme_mechanism",
    "11_supramolecular_dynamic_polymer",
    "12_exciton_tadf_olpl_dynamics",
    "13_self_driving_lab_closed_loop",
    "14_environmental_carbon_nitrogen_cycle",
    "15_review_design_strategy_matrix",
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build pure 2D editorial examples without Blender")
    parser.add_argument("--out", type=Path, default=ROOT / "build" / "editorial_2d")
    parser.add_argument("--only", help="comma-separated example numbers or names")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    names = list(NAMES)
    if args.only:
        requested = {part.strip() for part in args.only.split(",") if part.strip()}
        names = [name for name in names if name in requested or name[:2] in requested or name.split("_", 1)[0] in requested]
        if not names:
            raise SystemExit(f"No editorial examples matched --only={args.only}")
    reports = {}
    for name in names:
        spec = EXAMPLES / f"{name}.yaml"
        target = args.out / name
        target.mkdir(parents=True, exist_ok=True)
        command = [
            sys.executable,
            "-m",
            "sci_fig.cli",
            "flow",
            "build",
            str(spec),
            "--out",
            str(target),
            "--quality",
            "final",
        ]
        cli = subprocess.run(command, cwd=ROOT, check=False)
        if cli.returncode:
            # The CLI also requests Chrome PDF/PNG export. When Chrome is
            # unavailable, still compile the native SVG and PPTX cleanly.
            compile_flow_spec(load_flow_spec(spec), spec, target, "final", None, (), None, None)
        report = audit_figure_project(target, journal_preset="nature_double", base_dir=args.out)
        reports[name] = report
        summary = report.get("summary") or {}
        err_n = int(summary.get("errors", 0))
        warn_n = int(summary.get("warnings", 0))
        if report.get("overall_status") != "PASS" or err_n or warn_n:
            raise RuntimeError(
                f"{name} critique_figure failed: status={report.get('overall_status')}, "
                f"errors={err_n}, warnings={warn_n}"
            )
        svg_root = ET.parse(target / "figure_editable.svg").getroot()
        svg_imgs = len(svg_root.findall(".//{http://www.w3.org/2000/svg}image"))
        with ZipFile(target / "figure_editable.pptx") as deck:
            slide_xml = b"\n".join(deck.read(n) for n in deck.namelist() if n.startswith("ppt/slides/"))
        if svg_imgs != 0 or b"<a:blip" in slide_xml:
            raise RuntimeError(f"{name} violated zero-bitmap vector invariant (svg_images={svg_imgs})")
    print(json.dumps(reports, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
