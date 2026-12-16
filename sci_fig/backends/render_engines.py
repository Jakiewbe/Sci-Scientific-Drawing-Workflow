"""Subprocess adapters for Blender CPU and Jolteon CPU (pipe-deadlock-safe, transparency-guarded)."""
from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

from sci_fig.backends.capabilities import find_blender_bin, find_jolteon_bin

BLENDER_WORKER = Path(__file__).resolve().parent / "_blender_worker.py"


def _run_safe(cmd: List[str], timeout_sec: int = 180) -> Dict[str, Any]:
    with tempfile.TemporaryFile(mode="w+b") as f_out, tempfile.TemporaryFile(mode="w+b") as f_err:
        t0 = time.perf_counter()
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=f_out, stderr=f_err)
        peak_rss = 0
        try:
            ps_p = psutil.Process(proc.pid)
        except psutil.Error:
            ps_p = None
        while proc.poll() is None:
            if ps_p is not None:
                try:
                    tot = ps_p.memory_info().rss + sum(c.memory_info().rss for c in ps_p.children(recursive=True))
                    peak_rss = max(peak_rss, tot)
                except psutil.Error:
                    pass
            if time.perf_counter() - t0 > timeout_sec:
                proc.kill()
                proc.wait(timeout=5)
                return {"exit_code": -1, "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2), "peak_rss_mb": round(peak_rss / (1024 * 1024), 2), "stderr_tail": "TIMEOUT"}
            time.sleep(0.02)
        proc.wait(timeout=5)
        f_err.seek(0)
        stderr = f_err.read().decode("utf-8", errors="replace")
        return {
            "exit_code": proc.returncode,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "peak_rss_mb": round(peak_rss / (1024 * 1024), 2),
            "stderr_tail": stderr[-600:],
        }


def render_with_blender_cpu(
    glb_path: Path,
    camera: Dict[str, Any],
    out_png: Path,
    samples: int = 20,
    shadow_catcher_z: Optional[float] = None,
    save_blend: Optional[Path] = None,
    probe_points_3d: Optional[Dict[str, List[float]]] = None,
    lookdev: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    blender = find_blender_bin()
    if blender is None:
        raise RuntimeError("Blender binary not found; set BLENDER_BIN or install Blender 4.3+")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    probe_json = out_png.with_suffix(".probes.json") if probe_points_3d else None
    job_json = out_png.with_suffix(".blender_job.json")
    job_json.write_text(
        json.dumps(
            {
                "glb_path": str(glb_path.resolve()),
                "camera": camera,
                "resolution": camera["resolution"],
                "samples": int(samples),
                "shadow_catcher_z": shadow_catcher_z,
                "out_png": str(out_png.resolve()),
                "save_blend": str(save_blend.resolve()) if save_blend else None,
                "probe_points_3d": probe_points_3d,
                "probe_out_json": str(probe_json.resolve()) if probe_json else None,
                "lookdev": lookdev,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    res = _run_safe([str(blender), "--background", "--factory-startup", "--python", str(BLENDER_WORKER), "--", str(job_json)])
    probe_uvs = json.loads(probe_json.read_text(encoding="utf-8")) if (probe_json and probe_json.exists()) else {}
    # Clean up temporary job/probe sidecars so assets/ stays spotless
    for tmp_f in (job_json, probe_json):
        if tmp_f is not None and tmp_f.exists():
            tmp_f.unlink()
    return {
        "engine": "blender_cycles_cpu_oidn",
        "samples": int(samples),
        "res": camera["resolution"],
        "exit_code": res["exit_code"],
        "elapsed_ms": res["elapsed_ms"],
        "peak_rss_mb": res["peak_rss_mb"],
        "stderr_tail": res["stderr_tail"],
        "probe_uvs": probe_uvs,
    }


def render_with_jolteon_cpu(
    glb_path: Path,
    camera: Dict[str, Any],
    out_png: Path,
    has_transparent_materials: bool,
    mode: str = "pt",
    spp: int = 16,
    allow_opaque_degradation: bool = False,
) -> Dict[str, Any]:
    if has_transparent_materials and not allow_opaque_degradation:
        raise ValueError(
            "JOLTEON_TRANSPARENCY_GUARD Refusing to render transparent glTF with Jolteon CPU "
            "(upstream Issue #29 renders alphaMode=BLEND opaque). Route to blender_cpu instead."
        )
    jolteon = find_jolteon_bin()
    if jolteon is None:
        raise RuntimeError("Jolteon binary not found; set JOLTEON_BIN or compile vendor/jolteon")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    eye, tgt, fov, res = camera["eye"], camera["target"], camera["fov_deg"], camera["resolution"]
    jolt_file = out_png.with_suffix(".jolt")
    jolt_file.write_text(
        f'hero = import("{glb_path.resolve().as_posix()}", as="hero")\n'
        f'rig = env("studio_soft", ev=-0.15, rot=35) + area_light("key", size=(2.2, 2.0), ev=4.4, temp=5400, pos=(4.6, -3.4, 5.0)) + area_light("rim", size=(1.8, 3.0), ev=3.6, temp=7200, pos=(-4.8, 3.6, 2.8))\n'
        f"cam = camera(fov={fov}, pos=({eye[0]}, {eye[1]}, {eye[2]}), target=({tgt[0]}, {tgt[1]}, {tgt[2]}))\n"
        f'render(engine="{mode}", res=({res[0]}, {res[1]}), spp={spp}, tone="agx", denoise="atrous", transparent=true, seed=42, strict=false)\n',
        encoding="utf-8",
    )
    res_p = _run_safe([str(jolteon), "eval", str(jolt_file), "--no-strict", "--backend", "cpu", "--out", str(out_png)])
    if jolt_file.exists():
        jolt_file.unlink()
    return {
        "engine": f"jolteon_cpu_{mode}",
        "spp": int(spp),
        "res": res,
        "exit_code": res_p["exit_code"],
        "elapsed_ms": res_p["elapsed_ms"],
        "peak_rss_mb": res_p["peak_rss_mb"],
        "stderr_tail": res_p["stderr_tail"],
    }
