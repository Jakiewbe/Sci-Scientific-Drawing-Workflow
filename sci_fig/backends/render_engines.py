"""Subprocess & persistent-worker adapters for Cycles (bpy / Blender CPU) and Jolteon CPU."""
from __future__ import annotations

import atexit
import collections
import json
import os
import queue
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

import psutil

from sci_fig.backends.capabilities import find_jolteon_bin, select_cycles_runtime

BLENDER_WORKER = Path(__file__).resolve().parent / "_blender_worker.py"
_READY_SENTINEL = "__SCIFIG_READY__"
_REPLY_SENTINEL = "__SCIFIG_REPLY__"

RENDER_QUALITY_PRESETS: Dict[str, Dict[str, Any]] = {
    "publication": {
        "resolution_scale": 1.0,
        "min_resolution": 1,
        "default_samples": 20,
        "adaptive_threshold": 0.025,
        "max_bounces": 8,
        "save_blend": True,
    },
    "draft": {
        "resolution_scale": 0.5,
        "min_resolution": 320,
        "default_samples": 8,
        "adaptive_threshold": 0.06,
        "max_bounces": 4,
        "save_blend": False,
    },
}


def resolve_quality_settings(
    camera: Dict[str, Any],
    quality: str = "publication",
    samples: Optional[int] = None,
) -> Dict[str, Any]:
    """Single source of truth for `publication` vs `draft` Cycles render settings."""
    q = (quality or "publication").strip().lower()
    if q not in RENDER_QUALITY_PRESETS:
        raise ValueError(f"INVALID_RENDER_QUALITY quality must be one of {sorted(RENDER_QUALITY_PRESETS)}, got {quality!r}")
    preset = RENDER_QUALITY_PRESETS[q]
    raw_res = camera["resolution"]
    w0, h0 = int(raw_res[0]), int(raw_res[1])
    scale = float(preset["resolution_scale"])
    min_dim = int(preset["min_resolution"])
    if scale < 1.0:
        min_side = max(1, min(w0, h0))
        eff_scale = max(scale, min(1.0, float(min_dim) / float(min_side)))
        w = min(w0, max(1, int(round(w0 * eff_scale))))
        h = min(h0, max(1, int(round(h0 * eff_scale))))
    else:
        w, h = w0, h0
    eff_samples = int(samples) if samples is not None else int(preset["default_samples"])
    if eff_samples < 1:
        raise ValueError(f"INVALID_RENDER_SAMPLES samples must be >= 1, got {eff_samples!r}")
    return {
        "quality": q,
        "resolution": [w, h],
        "samples": eff_samples,
        "adaptive_threshold": float(preset["adaptive_threshold"]),
        "max_bounces": int(preset["max_bounces"]),
        "save_blend": bool(preset["save_blend"]),
    }


def _cycles_cmd(runtime_kind: str, exe_path: Path, tail_args: List[str]) -> List[str]:
    if runtime_kind == "bpy":
        return [str(exe_path), str(BLENDER_WORKER), "--", *tail_args]
    return [str(exe_path), "--background", "--factory-startup", "--python", str(BLENDER_WORKER), "--", *tail_args]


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


class _PersistentJsonLineWorker:
    """Thread-safe persistent JSON-line subprocess worker avoiding per-job cold-start cost."""

    def __init__(
        self,
        cmd: List[str],
        label: str,
        *,
        max_jobs: int = 32,
        cwd: Optional[Path] = None,
        startup_timeout_sec: float = 45.0,
    ) -> None:
        self._cmd = list(cmd)
        self.label = label
        self.max_jobs = max_jobs
        self._cwd = str(cwd) if cwd is not None else None
        self._startup_timeout_sec = float(startup_timeout_sec)
        self.jobs_served = 0
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._events: "queue.Queue[Tuple[str, str]]" = queue.Queue()
        self._stderr_tail: Deque[str] = collections.deque(maxlen=40)
        self._ready = False

    def _start_locked(self, startup_timeout_sec: Optional[float] = None) -> None:
        self._kill_locked()
        evq: "queue.Queue[Tuple[str, str]]" = queue.Queue()
        err_buf: Deque[str] = collections.deque(maxlen=40)
        self._events = evq
        self._stderr_tail = err_buf
        self._ready = False
        self.jobs_served = 0
        proc = subprocess.Popen(
            self._cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self._cwd,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self._proc = proc

        def _drain_stdout(pipe, target_q: "queue.Queue[Tuple[str, str]]") -> None:
            try:
                for line in pipe:
                    s = line.strip()
                    if s.startswith(_READY_SENTINEL):
                        target_q.put(("ready", s))
                    elif s.startswith(_REPLY_SENTINEL):
                        target_q.put(("reply", s))
            finally:
                target_q.put(("eof", ""))

        def _drain_stderr(pipe, target_buf: Deque[str]) -> None:
            try:
                for line in pipe:
                    target_buf.append(line.rstrip("\r\n"))
            except Exception:
                pass

        threading.Thread(target=_drain_stdout, args=(proc.stdout, evq), daemon=True).start()
        threading.Thread(target=_drain_stderr, args=(proc.stderr, err_buf), daemon=True).start()

        timeout = self._startup_timeout_sec if startup_timeout_sec is None else float(startup_timeout_sec)
        deadline = time.perf_counter() + timeout
        while True:
            rem = deadline - time.perf_counter()
            if rem <= 0:
                self._kill_locked()
                raise RuntimeError(f"Persistent {self.label} worker startup timed out")
            try:
                kind, payload = evq.get(timeout=min(0.25, rem))
            except queue.Empty:
                if proc.poll() is not None:
                    tail = "\n".join(err_buf)[-400:]
                    self._kill_locked()
                    raise RuntimeError(f"Persistent {self.label} worker exited early ({proc.returncode}): {tail}")
                continue
            if kind == "ready":
                self._ready = True
                return
            if kind == "eof":
                tail = "\n".join(err_buf)[-400:]
                self._kill_locked()
                raise RuntimeError(f"Persistent {self.label} worker closed stdout before ready: {tail}")

    def _kill_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._ready = False
        if proc is None:
            return
        try:
            if proc.poll() is None:
                if proc.stdin is not None:
                    try:
                        proc.stdin.write(json.dumps({"cmd": "shutdown", "id": "bye"}) + "\n")
                        proc.stdin.flush()
                        proc.stdin.close()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass

    def shutdown(self) -> None:
        with self._lock:
            self._kill_locked()

    def is_alive(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None and self._ready

    def render_job(self, job: Dict[str, Any], out_png: Path, timeout_sec: float = 180.0) -> Dict[str, Any]:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None or not self._ready or self.jobs_served >= self.max_jobs:
                self._start_locked()
            proc = self._proc
            assert proc is not None and proc.stdin is not None
            req_id = uuid.uuid4().hex[:12]
            reply_json = Path(out_png).with_suffix(f".{req_id}.reply.json")
            t0 = time.perf_counter()
            peak_rss = 0
            try:
                ps_p = psutil.Process(proc.pid)
            except psutil.Error:
                ps_p = None
            try:
                evq = self._events
                err_buf = self._stderr_tail
                while True:
                    try:
                        evq.get_nowait()
                    except queue.Empty:
                        break
                msg = {"cmd": "render", "id": req_id, "job": job, "reply_json": str(reply_json.resolve())}
                try:
                    proc.stdin.write(json.dumps(msg) + "\n")
                    proc.stdin.flush()
                except (BrokenPipeError, OSError) as exc:
                    tail = "\n".join(err_buf)[-600:] or str(exc)
                    self._kill_locked()
                    return {
                        "exit_code": 1,
                        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                        "peak_rss_mb": round(peak_rss / (1024 * 1024), 2),
                        "stderr_tail": tail,
                        "reply_data": {},
                    }

                deadline = time.perf_counter() + timeout_sec
                status_tag = None
                while True:
                    if ps_p is not None:
                        try:
                            tot = ps_p.memory_info().rss + sum(c.memory_info().rss for c in ps_p.children(recursive=True))
                            peak_rss = max(peak_rss, tot)
                        except psutil.Error:
                            pass
                    rem = deadline - time.perf_counter()
                    if rem <= 0:
                        self._kill_locked()
                        return {
                            "exit_code": -1,
                            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                            "peak_rss_mb": round(peak_rss / (1024 * 1024), 2),
                            "stderr_tail": "TIMEOUT",
                            "reply_data": {},
                        }
                    try:
                        kind, payload = evq.get(timeout=min(0.05, rem))
                    except queue.Empty:
                        if proc.poll() is not None:
                            tail = "\n".join(err_buf)[-600:]
                            self._kill_locked()
                            return {
                                "exit_code": proc.returncode or 1,
                                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                                "peak_rss_mb": round(peak_rss / (1024 * 1024), 2),
                                "stderr_tail": tail,
                                "reply_data": {},
                            }
                        continue
                    if kind == "eof":
                        tail = "\n".join(err_buf)[-600:]
                        rc = proc.poll()
                        self._kill_locked()
                        return {
                            "exit_code": rc if (rc is not None and rc != 0) else 1,
                            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                            "peak_rss_mb": round(peak_rss / (1024 * 1024), 2),
                            "stderr_tail": tail,
                            "reply_data": {},
                        }
                    if kind == "reply":
                        parts = payload.split()
                        if len(parts) >= 3 and parts[1] == req_id:
                            status_tag = parts[2]
                            break

                self.jobs_served += 1
                reply_data: Dict[str, Any] = {}
                if reply_json.exists():
                    reply_data = json.loads(reply_json.read_text(encoding="utf-8"))
                ok = status_tag == "ok" and bool(reply_data.get("ok", False))
                return {
                    "exit_code": 0 if ok else 1,
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "peak_rss_mb": round(peak_rss / (1024 * 1024), 2),
                    "stderr_tail": str(reply_data.get("error", "")) if not ok else "",
                    "reply_data": reply_data,
                }
            finally:
                if reply_json.exists():
                    try:
                        reply_json.unlink()
                    except OSError:
                        pass


class _PersistentCyclesWorker(_PersistentJsonLineWorker):
    """Single-threaded persistent Blender/bpy worker avoiding per-job cold-start cost."""

    def __init__(self, runtime_kind: str, exe_path: Path, max_jobs: int = 32) -> None:
        self.runtime_kind = runtime_kind
        self.exe_path = exe_path
        super().__init__(
            _cycles_cmd(runtime_kind, exe_path, ["--serve"]),
            f"Cycles ({runtime_kind})",
            max_jobs=max_jobs,
        )

    def render(self, job: Dict[str, Any], timeout_sec: float = 180.0) -> Dict[str, Any]:
        res = self.render_job(job, Path(job["out_png"]), timeout_sec=timeout_sec)
        rdata = res.pop("reply_data", {})
        res["probe_uvs"] = rdata.get("probe_uvs", {}) if isinstance(rdata.get("probe_uvs"), dict) else {}
        if isinstance(rdata.get("overlay_visibility"), dict):
            res["overlay_visibility"] = rdata["overlay_visibility"]
        res.update({key: rdata[key] for key in _NATIVE_REPLY_KEYS if key in rdata})
        return res


_WORKER_POOL_LOCK = threading.Lock()
_WORKER_POOL: Dict[Tuple[str, str], _PersistentCyclesWorker] = {}


def _get_persistent_worker(runtime_kind: str, exe_path: Path) -> _PersistentCyclesWorker:
    key = (runtime_kind, str(exe_path.resolve()))
    with _WORKER_POOL_LOCK:
        w = _WORKER_POOL.get(key)
        if w is None:
            w = _PersistentCyclesWorker(runtime_kind, exe_path)
            _WORKER_POOL[key] = w
        return w


def shutdown_persistent_workers() -> None:
    """Terminate all active persistent Cycles workers cleanly (registered via atexit)."""
    with _WORKER_POOL_LOCK:
        workers = list(_WORKER_POOL.values())
        _WORKER_POOL.clear()
    for w in workers:
        w.shutdown()


atexit.register(shutdown_persistent_workers)


def _persistent_enabled(persistent: Optional[bool]) -> bool:
    if persistent is not None:
        return bool(persistent)
    env = (os.environ.get("SCI_FIG_PERSISTENT_WORKER") or "1").strip().lower()
    return env not in ("0", "false", "no", "off")


_NATIVE_REPLY_KEYS = (
    "native_layer_bounds",
    "native_watertight",
    "native_particle_bounds_ok",
    "native_particle_clearance",
    "native_scatter",
    "blender_version",
)


def render_with_blender_cpu(
    glb_path: Optional[Path],
    camera: Dict[str, Any],
    out_png: Path,
    samples: Optional[int] = None,
    shadow_catcher_z: Optional[float] = None,
    save_blend: Optional[Path] = None,
    probe_points_3d: Optional[Dict[str, List[float]]] = None,
    lookdev: Optional[Dict[str, Any]] = None,
    *,
    quality: str = "publication",
    runtime: str = "auto",
    persistent: Optional[bool] = None,
    native_scene: Optional[Dict[str, Any]] = None,
    overlay_ray_probes: Optional[Dict[str, List[List[float]]]] = None,
) -> Dict[str, Any]:
    if glb_path is None and not (native_scene and native_scene.get("objects")):
        raise ValueError("Blender requires glb_path or a non-empty native_scene")
    selected = select_cycles_runtime(runtime)
    if selected is None:
        raise RuntimeError(
            "BACKEND_UNAVAILABLE No Cycles runtime found; install official `bpy` (`SCI_FIG_BPY_PYTHON`) or Blender 4.3+ (`BLENDER_BIN`)."
        )
    runtime_kind, exe_path = selected
    qcfg = resolve_quality_settings(camera, quality=quality, samples=samples)
    eff_save_blend = save_blend if qcfg["save_blend"] else None
    out_png.parent.mkdir(parents=True, exist_ok=True)
    probe_json = out_png.with_suffix(".probes.json") if probe_points_3d else None
    job_payload: Dict[str, Any] = {
        "glb_path": str(glb_path.resolve()) if glb_path is not None else None,
        "native_scene": native_scene,
        "camera": camera,
        "resolution": qcfg["resolution"],
        "samples": qcfg["samples"],
        "adaptive_threshold": qcfg["adaptive_threshold"],
        "max_bounces": qcfg["max_bounces"],
        "shadow_catcher_z": shadow_catcher_z,
        "out_png": str(out_png.resolve()),
        "save_blend": str(eff_save_blend.resolve()) if eff_save_blend else None,
        "probe_points_3d": probe_points_3d,
        "probe_out_json": str(probe_json.resolve()) if probe_json else None,
        "overlay_ray_probes": overlay_ray_probes,
        "lookdev": lookdev,
    }
    use_persistent = _persistent_enabled(persistent)
    if use_persistent:
        worker = _get_persistent_worker(runtime_kind, exe_path)
        res = worker.render(job_payload)
        probe_uvs = res.get("probe_uvs", {})
        if probe_json is not None and probe_json.exists():
            try:
                probe_json.unlink()
            except OSError:
                pass
    else:
        job_json = out_png.with_suffix(".blender_job.json")
        reply = out_png.with_suffix(".blender_reply.json")
        need_reply = bool(native_scene or overlay_ray_probes)
        try:
            if need_reply:
                reply.unlink(missing_ok=True)
                job_payload["reply_json"] = str(reply.resolve())
            job_json.write_text(json.dumps(job_payload, indent=2), encoding="utf-8")
            res = _run_safe(_cycles_cmd(runtime_kind, exe_path, [str(job_json)]))
            if need_reply and reply.exists():
                data = json.loads(reply.read_text(encoding="utf-8"))
                res.update({key: data[key] for key in _NATIVE_REPLY_KEYS if key in data})
                if isinstance(data.get("overlay_visibility"), dict):
                    res["overlay_visibility"] = data["overlay_visibility"]
            probe_uvs = json.loads(probe_json.read_text(encoding="utf-8")) if (probe_json and probe_json.exists()) else {}
        finally:
            for tmp_f in (job_json, probe_json, reply if need_reply else None):
                if tmp_f is not None:
                    tmp_f.unlink(missing_ok=True)
    if native_scene and (res["exit_code"] or not all(key in res for key in _NATIVE_REPLY_KEYS)):
        raise RuntimeError(f"RENDER_FAIL missing native Blender result: {res['stderr_tail']}")
    if overlay_ray_probes and (res["exit_code"] or "overlay_visibility" not in res):
        raise RuntimeError(f"RENDER_FAIL missing overlay_visibility result: {res['stderr_tail']}")
    return {
        **({key: res[key] for key in _NATIVE_REPLY_KEYS} if native_scene else {}),
        **({"overlay_visibility": res["overlay_visibility"]} if "overlay_visibility" in res else {}),
        "engine": "blender_cycles_cpu_oidn",
        "runtime": runtime_kind,
        "persistent": use_persistent,
        "quality": qcfg["quality"],
        "samples": qcfg["samples"],
        "res": qcfg["resolution"],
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
        f'rig = env("studio_soft", ev=0.3, rot=25) + area_light("key", size=(2.8, 2.0), ev=3.8, temp=5600, pos=(4.2, -3.8, 5.2))\n'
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
