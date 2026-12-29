"""Phase 0 controlled benchmark harness (v2, B5 apples-to-apples hardened).

Key fairness & reproducibility fixes over v1:
- Cleans samples/ before run so raw JSON matches the exact current source tree.
- Records SHA-256 fingerprint of all poc/ source files in env_manifest.json.
- Route A passes `--scene` to Sculta (with `_cutter` omitted) so all multi-part scenes export completely.
- T03 uses identical `pore_count=24` across Route A (Sculta) and Route B (Python Mesh).
- Matches 16 spp across Blender CPU Cycles+OIDN (16 spp) and Jolteon CPU pt (16 spp + atrous) at both 512² and 1024².
- Runs 1 cold + 2 warm invocations (reports warm median) on 512² preview.
- Excludes .blend saving from timed Blender benchmark runs (saves .blend in separate non-timed step).
- Explicitly tests Jolteon `.jolt` material override (`from="beaker_glass", trans=0.92, ior=1.47`) on T01.glb.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from poc.harnesses.metrics import dir_size_mb, run_measured
from poc.routes.sculta_scripts import get_sculta_script
from poc.routes.vector2d_gen import export_standalone_vector_svg

VENV_PY = ROOT / "poc" / ".venv" / "Scripts" / "python.exe"
SCULTA_BIN = ROOT / "vendor" / "sculta" / "target" / "release" / "sculta.exe"
JOLTEON_BIN = ROOT / "vendor" / "jolteon" / "target" / "release" / "jolteon.exe"
BLENDER_BIN = Path(os.environ.get("BLENDER_BIN") or shutil.which("blender") or "blender")
BLENDER_RUNNER = ROOT / "poc" / "routes" / "blender_runner.py"
RESULTS_DIR = ROOT / "poc" / "results"
SAMPLES_DIR = RESULTS_DIR / "samples"

CASES: Dict[str, Dict[str, Any]] = {
    "T01": {
        "name": "Transparent Beaker & Liquid Meniscus",
        "evidence_type": "schematic",
        "params": {"radius": 0.72, "height": 1.65, "wall_thickness": 0.06, "liquid_fill": 0.62},
        "camera": {"eye": [2.6, -2.8, 1.9], "target": [0.0, 0.0, 0.8], "fov_deg": 32.0},
        "shadow_catcher_z": 0.0,
        "routes": ["A", "B", "C", "D"],
        "vector_gen": "beaker_liquid",
    },
    "T02": {
        "name": "Multi-Layer Core-Shell Cutaway",
        "evidence_type": "schematic",
        "params": {"core_radius": 0.52, "shell_thickness": 0.24, "outer_coating": 0.12, "cut_octant": True},
        "camera": {"eye": [2.2, -2.2, 1.6], "target": [0.0, 0.0, 0.0], "fov_deg": 32.0},
        "shadow_catcher_z": -0.92,
        "routes": ["A", "B", "C", "D"],
        "vector_gen": "core_shell_cutaway",
    },
    "T03": {
        "name": "Interconnected Porous Sphere (seed=42, pore_count=24)",
        "evidence_type": "schematic",
        "params": {"radius": 0.85, "pore_count": 24, "pore_radius": 0.19},
        "camera": {"eye": [2.3, -2.1, 1.5], "target": [0.0, 0.0, 0.0], "fov_deg": 32.0},
        "shadow_catcher_z": -0.88,
        "routes": ["A", "B", "C", "D"],
        "vector_gen": "porous_sphere",
    },
    "T04": {
        "name": "Wrinkled Stacked 2D Nanosheets",
        "evidence_type": "schematic",
        "params": {"layers": 4, "size": 1.75, "thickness": 0.032, "wrinkle_amp": 0.14},
        "camera": {"eye": [2.9, -2.6, 2.0], "target": [0.0, 0.0, 0.0], "fov_deg": 32.0},
        "shadow_catcher_z": -0.75,
        "routes": ["A", "B", "C"],
        "vector_gen": None,
    },
    "T05": {
        "name": "Solid-Liquid Reaction Interface (scene_group)",
        "evidence_type": "hypothetical",
        "params": {"substrate_size": [2.2, 1.5, 0.28], "particle_radius": 0.45, "electrolyte_height": 0.72, "ion_count": 7},
        "camera": {"eye": [2.8, -3.2, 2.0], "target": [0.0, 0.0, 0.45], "fov_deg": 34.0},
        "shadow_catcher_z": 0.0,
        "routes": ["B", "C", "D"],
        "vector_gen": "solid_liquid_interface",
    },
    "T06": {
        "name": "LiF CIF Crystal Supercell (data_derived lattice + schematic Li vacancy marker)",
        "evidence_type": "data_derived",
        "params": {"supercell": [2, 2, 2]},
        "camera": {"eye": [3.0, -2.9, 2.1], "target": [0.0, 0.0, 0.0], "fov_deg": 32.0},
        "shadow_catcher_z": -1.1,
        "routes": ["B", "C"],
        "vector_gen": None,
    },
}


def compute_poc_source_fingerprint() -> str:
    h = hashlib.sha256()
    for p in sorted((ROOT / "poc").rglob("*.py")):
        if ".venv" in p.parts or "__pycache__" in p.parts:
            continue
        h.update(p.relative_to(ROOT).as_posix().encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def inspect_png(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"exists": False}
    im = Image.open(path)
    arr = np.asarray(im)
    has_alpha = im.mode in ("RGBA", "LA")
    alpha_zero_pct = 0.0
    if has_alpha and arr.ndim == 3 and arr.shape[2] == 4:
        alpha_zero_pct = round(float(np.mean(arr[:, :, 3] < 10) * 100.0), 2)
        rgb = arr[:, :, :3]
    else:
        rgb = arr[:, :, :3] if arr.ndim == 3 else arr
    return {
        "exists": True,
        "size_kb": round(path.stat().st_size / 1024.0, 2),
        "width": im.width,
        "height": im.height,
        "mode": im.mode,
        "has_transparent_bg": bool(has_alpha and alpha_zero_pct > 5.0),
        "transparent_pixel_pct": alpha_zero_pct,
        "rgb_std": round(float(np.std(rgb)), 2),
        "non_blank": bool(np.std(rgb) > 2.0),
    }


def build_jolt_script(
    glb_path: Path,
    cam: Dict[str, Any],
    engine: str,
    res: int,
    spp: int,
    transparent: bool = True,
    strict: bool = False,
    extra_lines: str = "",
) -> str:
    glb_posix = glb_path.resolve().as_posix()
    eye = cam["eye"]
    tgt = cam["target"]
    fov = cam["fov_deg"]
    t_flag = "true" if transparent else "false"
    s_flag = "true" if strict else "false"
    lines = [
        f'hero = import("{glb_posix}", as="hero")',
    ]
    if extra_lines.strip():
        lines.append(extra_lines.strip())
    lines.extend(
        [
            'rig = env("studio_soft", ev=0.3, rot=25) + area_light("key", size=(2.8, 2.0), ev=3.8, temp=5600, pos=(4.2, -3.8, 5.2))',
            f"cam = camera(fov={fov}, pos=({eye[0]}, {eye[1]}, {eye[2]}), target=({tgt[0]}, {tgt[1]}, {tgt[2]}))",
            f'render(engine="{engine}", res=({res}, {res}), spp={spp}, tone="agx", denoise="atrous", transparent={t_flag}, seed=42, strict={s_flag})',
        ]
    )
    return "\n".join(lines)


def collect_env_manifest() -> Dict[str, Any]:
    def git_sha(p: Path) -> str:
        r = subprocess.run(["git", "-C", str(p), "rev-parse", "HEAD"], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else "unknown"

    manifest = {
        "os": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "forced_cpu_mode": True,
        "poc_source_sha256": compute_poc_source_fingerprint(),
        "sampling_parity": "Blender CPU Cycles+OIDN 16 spp vs Jolteon CPU pt 16 spp+atrous (512^2 & 1024^2)",
        "upstream": {
            "sculta": {
                "repo": "https://github.com/wrong-nebula/sculta",
                "commit": git_sha(ROOT / "vendor" / "sculta"),
                "license": "GPL-3.0",
                "binary_path": str(SCULTA_BIN),
                "binary_size_mb": dir_size_mb(SCULTA_BIN),
            },
            "jolteon": {
                "repo": "https://github.com/wrong-nebula/jolteon",
                "commit": git_sha(ROOT / "vendor" / "jolteon"),
                "license": "MIT",
                "binary_path": str(JOLTEON_BIN),
                "binary_size_mb": dir_size_mb(JOLTEON_BIN),
            },
            "blender": {
                "version": "4.3.2",
                "license": "GPL-3.0 (note: bpy scripts distributed externally are GPL-compatible per blender.org FAQ)",
                "binary_path": str(BLENDER_BIN),
                "install_dir_size_mb": dir_size_mb(BLENDER_BIN.parent),
            },
            "python_venv": {
                "path": str(ROOT / "poc" / ".venv"),
                "dir_size_mb": dir_size_mb(ROOT / "poc" / ".venv"),
            },
        },
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "env_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def run_jolteon_render(
    glb_path: Path,
    cam: Dict[str, Any],
    out_png: Path,
    engine: str,
    res: int,
    spp: int,
    transparent: bool = True,
    strict: bool = False,
    warm_runs: int = 2,
    extra_lines: str = "",
) -> Dict[str, Any]:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    script = build_jolt_script(
        glb_path, cam, engine=engine, res=res, spp=spp, transparent=transparent, strict=strict, extra_lines=extra_lines
    )
    jolt_file = out_png.with_suffix(".jolt")
    jolt_file.write_text(script, encoding="utf-8")
    cmd = [str(JOLTEON_BIN), "eval", str(jolt_file), "--backend", "cpu", "--out", str(out_png)]
    if not strict:
        cmd.append("--no-strict")
    res_cold = run_measured(cmd, cwd=str(ROOT), timeout_sec=120)
    warm_list: List[float] = []
    if res_cold["exit_code"] == 0 and warm_runs > 0:
        for _ in range(warm_runs):
            w = run_measured(cmd, cwd=str(ROOT), timeout_sec=120)
            if w["exit_code"] == 0:
                warm_list.append(w["elapsed_ms"])
    return {
        "engine": engine,
        "res": res,
        "spp": spp,
        "transparent_requested": transparent,
        "strict_requested": strict,
        "jolt_loc": len(script.splitlines()),
        "cold": res_cold,
        "warm_runs_ms": warm_list,
        "warm_median_ms": round(statistics.median(warm_list), 2) if warm_list else None,
        "image": inspect_png(out_png),
        "out_png": str(out_png),
    }


def run_blender_render(
    glb_path: Path,
    cam: Dict[str, Any],
    out_png: Path,
    res: int,
    samples: int,
    shadow_catcher_z: float | None = None,
    save_blend: Path | None = None,
    warm_runs: int = 2,
    probe_points_3d: Dict[str, List[float]] | None = None,
) -> Dict[str, Any]:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    probe_json = out_png.with_suffix(".blender_probes.json") if probe_points_3d else None
    job = {
        "glb_path": str(glb_path.resolve()),
        "camera": cam,
        "resolution": [res, res],
        "samples": samples,
        "transparent": True,
        "shadow_catcher_z": shadow_catcher_z,
        "out_png": str(out_png.resolve()),
        "save_blend": str(save_blend.resolve()) if save_blend else None,
        "probe_points_3d": probe_points_3d,
        "probe_out_json": str(probe_json.resolve()) if probe_json else None,
    }
    job_file = out_png.with_suffix(".blender_job.json")
    job_file.write_text(json.dumps(job, indent=2), encoding="utf-8")
    cmd = [
        str(BLENDER_BIN),
        "--background",
        "--factory-startup",
        "--python",
        str(BLENDER_RUNNER),
        "--",
        str(job_file),
    ]
    res_cold = run_measured(cmd, cwd=str(ROOT), timeout_sec=180)
    warm_list: List[float] = []
    if res_cold["exit_code"] == 0 and warm_runs > 0:
        for _ in range(warm_runs):
            w = run_measured(cmd, cwd=str(ROOT), timeout_sec=180)
            if w["exit_code"] == 0:
                warm_list.append(w["elapsed_ms"])
    probe_uvs = {}
    if probe_json and probe_json.exists():
        probe_uvs = json.loads(probe_json.read_text(encoding="utf-8"))
    return {
        "engine": "cycles_cpu_oidn",
        "res": res,
        "samples": samples,
        "cold": res_cold,
        "warm_runs_ms": warm_list,
        "warm_median_ms": round(statistics.median(warm_list), 2) if warm_list else None,
        "image": inspect_png(out_png),
        "out_png": str(out_png),
        "blend_saved": str(save_blend) if (save_blend and save_blend.exists()) else None,
        "probe_uvs": probe_uvs,
    }


def run_python_mesh_subprocess(case_id: str, params: Dict[str, Any], out_glb: Path) -> Dict[str, Any]:
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    code = (
        f"import json, sys; sys.path.insert(0, {str(ROOT)!r}); "
        f"from pathlib import Path; from poc.routes.python_mesh_gen import generate_case_glb; "
        f"print(json.dumps(generate_case_glb({case_id!r}, Path({str(out_glb)!r}), params={params!r})))"
    )
    m = run_measured([str(VENV_PY), "-c", code], cwd=str(ROOT), timeout_sec=120)
    meta = {}
    if m["exit_code"] == 0 and m["stdout_tail"]:
        try:
            meta = json.loads(m["stdout_tail"].strip().splitlines()[-1])
        except Exception:
            pass
    return {"process": m, "mesh_meta": meta}


def main() -> None:
    # Clean samples/ so raw data and sample images strictly correspond to the exact current code tree
    shutil.rmtree(SAMPLES_DIR, ignore_errors=True)
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

    print("=== Collecting Environment Manifest ===", flush=True)
    manifest = collect_env_manifest()
    print(f"poc_source_sha256={manifest['poc_source_sha256']}", flush=True)

    # Warm up Python import cache once so T01 isn't unfairly penalized by OS page-cache cold import
    subprocess.run([str(VENV_PY), "-c", "import numpy, scipy, trimesh, skimage, ase"], check=True)

    report: Dict[str, Any] = {"env": manifest, "cases": {}, "probes": {}}

    for case_id, spec in CASES.items():
        print(f"\n=== Running {case_id}: {spec['name']} ===", flush=True)
        case_out: Dict[str, Any] = {
            "name": spec["name"],
            "evidence_type": spec["evidence_type"],
            "params": spec["params"],
            "routes": {},
        }
        cam = spec["camera"]

        # Route A: Sculta (--scene enabled for complete multi-part export!) -> Jolteon CPU (16 spp)
        if "A" in spec["routes"]:
            rdir = SAMPLES_DIR / "route_A_sculta_jolteon"
            rdir.mkdir(parents=True, exist_ok=True)
            script = get_sculta_script(case_id, params=spec["params"])
            sculta_src = rdir / f"{case_id}.sculta"
            sculta_src.write_text(script, encoding="utf-8")
            glb_a = rdir / f"{case_id}.glb"
            preview_sculta = rdir / f"{case_id}_sculta_preview.png"
            cmd_a = [
                str(SCULTA_BIN),
                "eval",
                "--strict",
                "--scene",
                "--out",
                str(glb_a),
                "--render",
                str(preview_sculta),
                str(sculta_src),
            ]
            geo_cold = run_measured(cmd_a, cwd=str(ROOT), timeout_sec=90)
            warm_geo = []
            if geo_cold["exit_code"] == 0:
                for _ in range(2):
                    w = run_measured(cmd_a, cwd=str(ROOT), timeout_sec=90)
                    if w["exit_code"] == 0:
                        warm_geo.append(w["elapsed_ms"])
            route_a: Dict[str, Any] = {
                "geometry": {
                    "backend": "sculta_native_scene",
                    "script_loc": len(script.splitlines()),
                    "cold": geo_cold,
                    "warm_runs_ms": warm_geo,
                    "warm_median_ms": round(statistics.median(warm_geo), 2) if warm_geo else None,
                    "glb_exists": glb_a.exists(),
                    "glb_size_kb": round(glb_a.stat().st_size / 1024.0, 2) if glb_a.exists() else 0.0,
                    "sculta_preview": inspect_png(preview_sculta),
                }
            }
            if glb_a.exists():
                route_a["render_fast_512"] = run_jolteon_render(
                    glb_a, cam, rdir / f"{case_id}_jolt_fast_512.png", engine="fast", res=512, spp=1, transparent=True, warm_runs=2
                )
                route_a["render_pt_512"] = run_jolteon_render(
                    glb_a, cam, rdir / f"{case_id}_jolt_pt_512.png", engine="pt", res=512, spp=16, transparent=True, warm_runs=2
                )
            case_out["routes"]["A"] = route_a
            print(f"  Route A (--scene) exit={geo_cold['exit_code']} ({geo_cold['elapsed_ms']}ms, {geo_cold['peak_rss_mb']}MB)", flush=True)

        # Route B: Python Mesh -> GLB -> Jolteon CPU (16 spp)
        glb_b = SAMPLES_DIR / "route_B_pymesh_jolteon" / f"{case_id}.glb"
        if "B" in spec["routes"]:
            rdir = SAMPLES_DIR / "route_B_pymesh_jolteon"
            rdir.mkdir(parents=True, exist_ok=True)
            geo_b = run_python_mesh_subprocess(case_id, spec["params"], glb_b)
            route_b: Dict[str, Any] = {"geometry": geo_b}
            if glb_b.exists():
                route_b["render_fast_512"] = run_jolteon_render(
                    glb_b, cam, rdir / f"{case_id}_jolt_fast_512.png", engine="fast", res=512, spp=1, transparent=True, warm_runs=2
                )
                route_b["render_pt_512"] = run_jolteon_render(
                    glb_b, cam, rdir / f"{case_id}_jolt_pt_512.png", engine="pt", res=512, spp=16, transparent=True, warm_runs=2
                )
                route_b["render_pt_1024"] = run_jolteon_render(
                    glb_b, cam, rdir / f"{case_id}_jolt_pt_1024.png", engine="pt", res=1024, spp=16, transparent=True, warm_runs=1
                )
            case_out["routes"]["B"] = route_b
            print(
                f"  Route B geo={geo_b['process']['elapsed_ms']}ms | "
                f"Jolt fast512={route_b.get('render_fast_512', {}).get('warm_median_ms')}ms | "
                f"pt512={route_b.get('render_pt_512', {}).get('warm_median_ms')}ms | "
                f"pt1024={route_b.get('render_pt_1024', {}).get('cold', {}).get('elapsed_ms')}ms",
                flush=True,
            )

        # Route C: Blender 4.3.2 CPU Cycles + OIDN at matched 16 spp (512^2 & 1024^2), save_blend excluded from timing!
        if "C" in spec["routes"] and glb_b.exists():
            rdir = SAMPLES_DIR / "route_C_blender_cpu"
            rdir.mkdir(parents=True, exist_ok=True)
            route_c = {
                "render_preview_512": run_blender_render(
                    glb_b,
                    cam,
                    rdir / f"{case_id}_blender_512.png",
                    res=512,
                    samples=16,
                    shadow_catcher_z=spec["shadow_catcher_z"],
                    save_blend=None,
                    warm_runs=2,
                ),
                "render_formal_1024": run_blender_render(
                    glb_b,
                    cam,
                    rdir / f"{case_id}_blender_1024.png",
                    res=1024,
                    samples=16,
                    shadow_catcher_z=spec["shadow_catcher_z"],
                    save_blend=None,
                    warm_runs=1,
                ),
            }
            case_out["routes"]["C"] = route_c
            print(
                f"  Route C Blender 16spp: 512 warm_med={route_c['render_preview_512']['warm_median_ms']}ms "
                f"({route_c['render_preview_512']['cold']['peak_rss_mb']}MB) | "
                f"1024 cold={route_c['render_formal_1024']['cold']['elapsed_ms']}ms "
                f"({route_c['render_formal_1024']['cold']['peak_rss_mb']}MB)",
                flush=True,
            )

        # Route D: Vector2D SVG
        if "D" in spec["routes"] and spec.get("vector_gen"):
            rdir = SAMPLES_DIR / "route_D_vector2d"
            rdir.mkdir(parents=True, exist_ok=True)
            out_svg = rdir / f"{case_id}_vector2d.svg"
            code_d = (
                f"import sys; sys.path.insert(0, {str(ROOT)!r}); "
                f"from poc.routes.vector2d_gen import export_standalone_vector_svg; "
                f"export_standalone_vector_svg({str(out_svg)!r}, {case_id!r}, {spec['vector_gen']!r}, {{}}, {{}})"
            )
            m_d = run_measured([str(VENV_PY), "-c", code_d], cwd=str(ROOT), timeout_sec=30)
            case_out["routes"]["D"] = {
                "process": m_d,
                "svg_path": str(out_svg),
                "svg_size_kb": round(out_svg.stat().st_size / 1024.0, 2) if out_svg.exists() else 0.0,
            }

        report["cases"][case_id] = case_out

    # Separate untimed .blend export for T01 to test Jolteon Windows .blend bridge (Issue #30)
    t01_glb_b = SAMPLES_DIR / "route_B_pymesh_jolteon" / "T01.glb"
    t01_blend = SAMPLES_DIR / "probes" / "T01_untimed.blend"
    run_blender_render(
        t01_glb_b, CASES["T01"]["camera"], SAMPLES_DIR / "probes" / "T01_blend_dummy.png",
        res=128, samples=4, shadow_catcher_z=0.0, save_blend=t01_blend, warm_runs=0
    )
    if t01_blend.exists():
        probe_out = SAMPLES_DIR / "probes" / "jolteon_blend_bridge_test.png"
        report["probes"]["jolteon_windows_blend_bridge_issue30"] = run_measured(
            [str(JOLTEON_BIN), "render", str(t01_blend), "--mode", "fast", "--backend", "cpu", "--out", str(probe_out)],
            cwd=str(ROOT),
            env={"BLENDER_BIN": str(BLENDER_BIN)},
            timeout_sec=60,
        )

    # Probe: Jolteon Issue #29 strict reproduction on raw glTF alphaMode=BLEND
    if t01_glb_b.exists():
        report["probes"]["jolteon_gltf_blend_issue29_strict"] = run_jolteon_render(
            t01_glb_b, CASES["T01"]["camera"], SAMPLES_DIR / "probes" / "jolteon_t01_strict.png",
            engine="fast", res=512, spp=1, transparent=True, strict=True, warm_runs=0
        )
        # Fair comparison probe: attempt explicit `.jolt` material override on T01.glb
        mat_override_lines = (
            'hero = hero | mat("beaker_glass_pt", from="beaker_glass", base=(0.92,0.97,1.0), trans=0.92, ior=1.47, rough=0.04)'
        )
        report["probes"]["jolteon_t01_glb_mat_override_attempt"] = run_jolteon_render(
            t01_glb_b, CASES["T01"]["camera"], SAMPLES_DIR / "probes" / "jolteon_t01_mat_override.png",
            engine="pt", res=512, spp=16, transparent=True, strict=False, warm_runs=0, extra_lines=mat_override_lines
        )

    # Probe: Jolteon native .jolt glass cylinder trans=0.95 (pure CPU 16 spp noise check)
    probe_glass_jolt = SAMPLES_DIR / "probes" / "jolteon_native_glass.jolt"
    probe_glass_png = SAMPLES_DIR / "probes" / "jolteon_native_glass.png"
    probe_glass_jolt.parent.mkdir(parents=True, exist_ok=True)
    probe_glass_jolt.write_text(
        """
glass = cyl(0.72, 1.65, z0=0) | mat("glass", base=(0.92,0.97,1.0), trans=0.95, ior=1.47, rough=0.04)
core = cyl(0.45, 0.95, z0=0.1) | mat("liq", base=(0.25,0.58,0.92), rough=0.12)
rig = env("studio_soft", ev=0.3) + area_light("key", size=(2.8,2.0), ev=3.8, pos=(4.2,-3.8,5.2))
cam = camera(fov=32, pos=(2.6,-2.8,1.9), target=(0,0,0.8))
render(engine="pt", res=(512,512), spp=16, tone="agx", denoise="atrous", transparent=true, seed=42, strict=false)
""".strip(),
        encoding="utf-8",
    )
    p2_res = run_measured(
        [str(JOLTEON_BIN), "eval", str(probe_glass_jolt), "--no-strict", "--backend", "cpu", "--out", str(probe_glass_png)],
        cwd=str(ROOT),
        timeout_sec=60,
    )
    report["probes"]["jolteon_native_glass_trans"] = {"process": p2_res, "image": inspect_png(probe_glass_png)}

    # Probe: Jolteon --strict oracle on T02
    t02_glb = SAMPLES_DIR / "route_B_pymesh_jolteon" / "T02.glb"
    if t02_glb.exists():
        report["probes"]["jolteon_strict_oracle_t02"] = run_jolteon_render(
            t02_glb, CASES["T02"]["camera"], SAMPLES_DIR / "probes" / "jolteon_t02_strict.png",
            engine="fast", res=512, spp=1, transparent=True, strict=True, warm_runs=0
        )

    out_json = RESULTS_DIR / "phase0_raw_benchmarks.json"
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved apples-to-apples raw benchmarks to {out_json}", flush=True)


if __name__ == "__main__":
    main()
