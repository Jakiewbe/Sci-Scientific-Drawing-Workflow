"""Optional Intel OSPRay 3.2 CPU Path-Tracer + Bundled OIDN 2.x Scientific Render Backend.

Consumes backend-agnostic `RenderSceneIR` (triangle meshes + native analytic spheres)
directly via Python `ctypes` with zero C++ build toolchain requirement:
- Supports Principled PBR, metallic, glass refraction, transparency, and studio HDRI + quad lights
- Native `sphere` geometry bypasses triangle tessellation on large crystal/molecular structures
- Bundled Intel `OpenImageDenoise.dll` 2.x (with `albedo` + `normal` AOV guides & HDR mode)
- Exact bottom-left framebuffer Y-flip & pinhole projection Oracle (`probe_uvs`) parity
"""
from __future__ import annotations

import atexit
import ctypes
import json
import math
import os
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from sci_fig.backends.capabilities import REPO_ROOT, find_ospray_lib
from sci_fig.backends.render_engines import (
    _PersistentJsonLineWorker,
    _persistent_enabled,
    _run_safe,
    resolve_quality_settings,
)
from sci_fig.backends.render_scene_ir import (
    RenderSceneIR,
    area_light_basis,
    build_studio_envmap,
    load_glb_to_mesh_primitives,
    resolve_area_lights,
    save_render_scene_ir_bundle,
    tonemap_agx_approx,
)
from sci_fig.projection import project_point_3d_to_uv

OSPRAY_WORKER = Path(__file__).resolve().parent / "_ospray_worker.py"

# Exact constants from Intel OSPRay 3.2.0 `ospray/OSPEnums.h`
OSP_BOOL = 250
OSP_DATA = 0x8000000 + 100
OSP_GEOMETRIC_MODEL = OSP_DATA + 4
OSP_GEOMETRY = OSP_DATA + 5
OSP_GROUP = OSP_DATA + 6
OSP_INSTANCE = OSP_DATA + 8
OSP_LIGHT = OSP_DATA + 9
OSP_MATERIAL = OSP_DATA + 10
OSP_TEXTURE = OSP_DATA + 12
OSP_INT = 4000
OSP_UINT = 4500
OSP_VEC3UI = 4502
OSP_FLOAT = 6000
OSP_VEC3F = 6002
OSP_VEC4F = 6003
OSP_TEXTURE_RGB32F = 5
OSP_FB_RGBA32F = 3
OSP_FB_COLOR = 1 << 0
OSP_FB_ACCUM = 1 << 2
OSP_FB_NORMAL = 1 << 4
OSP_FB_ALBEDO = 1 << 5
OSP_TASK_FINISHED = 100000

_OIDN_DEVICE_TYPE_CPU = 1
_OIDN_FORMAT_FLOAT3 = 3


class _OSPRayRuntime:
    """Thread-safe lazy singleton owning Intel OSPRay + bundled OIDN 2.x C runtime handles."""

    def __init__(self, lib_path: Path) -> None:
        self.lib_path = Path(lib_path).resolve()
        self.bin_dir = self.lib_path.parent
        self._lock = threading.Lock()
        self._initialized = False
        self._dll_dir_handle = None
        self.lib = None
        self.version = "unknown"
        self._oidn_lib = None
        self._oidn_dev = None
        self._oidn_mode = "none"  # "bundled_dll" | "py_oidn" | "none"

    def _init_locked(self) -> None:
        if self._initialized:
            return
        vp = ctypes.c_void_p
        cp = ctypes.c_char_p
        u32 = ctypes.c_uint32
        u64 = ctypes.c_uint64
        i64 = ctypes.c_int64
        i32 = ctypes.c_int32
        sz = ctypes.c_size_t

        bin_str = str(self.bin_dir)
        old_path = os.environ.get("PATH")
        os.environ["PATH"] = bin_str + os.pathsep + (old_path or "")
        if hasattr(os, "add_dll_directory"):
            self._dll_dir_handle = os.add_dll_directory(bin_str)
        if os.name == "nt":
            ctypes.windll.kernel32.SetDllDirectoryW(bin_str)

        try:
            lib = ctypes.CDLL(str(self.lib_path))
            lib.ospInit.argtypes = [ctypes.POINTER(i32), ctypes.POINTER(cp)]
            lib.ospInit.restype = u32
            lib.ospShutdown.argtypes = []
            lib.ospGetCurrentDevice.restype = vp
            lib.ospDeviceGetProperty.argtypes = [vp, u32]
            lib.ospDeviceGetProperty.restype = i64
            lib.ospDeviceGetLastErrorMsg.argtypes = [vp]
            lib.ospDeviceGetLastErrorMsg.restype = cp

            lib.ospNewData.argtypes = [u32, u64, u64, u64]
            lib.ospNewData.restype = vp
            lib.ospNewSharedData.argtypes = [vp, u32, u64, i64, u64, i64, u64, i64, vp, vp]
            lib.ospNewSharedData.restype = vp
            lib.ospCopyData.argtypes = [vp, vp, u64, u64, u64]

            for fn in (
                "ospNewLight",
                "ospNewCamera",
                "ospNewGeometry",
                "ospNewMaterial",
                "ospNewTexture",
                "ospNewRenderer",
            ):
                f = getattr(lib, fn)
                f.argtypes = [cp]
                f.restype = vp

            lib.ospNewGeometricModel.argtypes = [vp]
            lib.ospNewGeometricModel.restype = vp
            lib.ospNewGroup.argtypes = []
            lib.ospNewGroup.restype = vp
            lib.ospNewInstance.argtypes = [vp]
            lib.ospNewInstance.restype = vp
            lib.ospNewWorld.argtypes = []
            lib.ospNewWorld.restype = vp

            lib.ospSetParam.argtypes = [vp, cp, u32, vp]
            lib.ospCommit.argtypes = [vp]
            lib.ospRelease.argtypes = [vp]

            lib.ospNewFrameBuffer.argtypes = [i32, i32, u32, u32]
            lib.ospNewFrameBuffer.restype = vp
            lib.ospMapFrameBuffer.argtypes = [vp, u32]
            lib.ospMapFrameBuffer.restype = vp
            lib.ospUnmapFrameBuffer.argtypes = [vp, vp]
            lib.ospResetAccumulation.argtypes = [vp]

            lib.ospRenderFrame.argtypes = [vp, vp, vp, vp]
            lib.ospRenderFrame.restype = vp
            lib.ospWait.argtypes = [vp, u32]

            err = lib.ospInit(None, None)
            if err != 0:
                raise RuntimeError(f"OSPRAY_INIT_FAILED code={err}")
            dev = lib.ospGetCurrentDevice()
            self.version = f"{lib.ospDeviceGetProperty(dev, 1)}.{lib.ospDeviceGetProperty(dev, 2)}.{lib.ospDeviceGetProperty(dev, 3)}"
            self.lib = lib

            # Initialize bundled Intel OpenImageDenoise 2.x DLL cleanly inside SetDllDirectoryW guard
            oidn_names = ("OpenImageDenoise.dll",) if os.name == "nt" else (
                ("libOpenImageDenoise.dylib",) if sys.platform == "darwin" else ("libOpenImageDenoise.so", "libOpenImageDenoise.so.2")
            )
            oidn_path = next((self.bin_dir / n for n in oidn_names if (self.bin_dir / n).is_file()), None)
            if oidn_path is not None:
                try:
                    olib = ctypes.CDLL(str(oidn_path))
                    olib.oidnNewDevice.argtypes = [u32]
                    olib.oidnNewDevice.restype = vp
                    olib.oidnCommitDevice.argtypes = [vp]
                    olib.oidnGetDeviceError.argtypes = [vp, ctypes.POINTER(cp)]
                    olib.oidnGetDeviceError.restype = u32
                    olib.oidnNewFilter.argtypes = [vp, cp]
                    olib.oidnNewFilter.restype = vp
                    olib.oidnSetSharedFilterImage.argtypes = [vp, cp, vp, u32, sz, sz, sz, sz, sz]
                    olib.oidnSetFilterBool.argtypes = [vp, cp, ctypes.c_bool]
                    olib.oidnCommitFilter.argtypes = [vp]
                    olib.oidnExecuteFilter.argtypes = [vp]
                    olib.oidnReleaseFilter.argtypes = [vp]
                    olib.oidnReleaseDevice.argtypes = [vp]
                    odev = olib.oidnNewDevice(_OIDN_DEVICE_TYPE_CPU)
                    olib.oidnCommitDevice(odev)
                    msg = cp()
                    oerr = olib.oidnGetDeviceError(odev, ctypes.byref(msg))
                    if oerr == 0:
                        self._oidn_lib = olib
                        self._oidn_dev = odev
                        self._oidn_mode = "bundled_dll"
                    else:
                        olib.oidnReleaseDevice(odev)
                except Exception:
                    self._oidn_mode = "none"

            if self._oidn_mode == "none":
                try:
                    import oidn  # noqa: F401
                    self._oidn_mode = "py_oidn"
                except Exception:
                    self._oidn_mode = "none"

            self._initialized = True
        finally:
            if os.name == "nt":
                ctypes.windll.kernel32.SetDllDirectoryW(None)
            if old_path is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = old_path
            if not self._initialized and self._dll_dir_handle is not None:
                try:
                    self._dll_dir_handle.close()
                except Exception:
                    pass
                self._dll_dir_handle = None

    def ensure_ready(self) -> None:
        with self._lock:
            self._init_locked()

    def set_uint(self, obj, name: str, val: int) -> None:
        v = ctypes.c_uint32(val)
        self.lib.ospSetParam(obj, name.encode(), OSP_UINT, ctypes.byref(v))

    def set_int(self, obj, name: str, val: int) -> None:
        v = ctypes.c_int32(val)
        self.lib.ospSetParam(obj, name.encode(), OSP_INT, ctypes.byref(v))

    def set_bool(self, obj, name: str, val: bool) -> None:
        v = ctypes.c_int32(1 if val else 0)
        self.lib.ospSetParam(obj, name.encode(), OSP_BOOL, ctypes.byref(v))

    def set_float(self, obj, name: str, val: float) -> None:
        v = ctypes.c_float(val)
        self.lib.ospSetParam(obj, name.encode(), OSP_FLOAT, ctypes.byref(v))

    def set_vec3f(self, obj, name: str, vals) -> None:
        v = (ctypes.c_float * 3)(float(vals[0]), float(vals[1]), float(vals[2]))
        self.lib.ospSetParam(obj, name.encode(), OSP_VEC3F, ctypes.byref(v))

    def set_vec4f(self, obj, name: str, vals) -> None:
        v = (ctypes.c_float * 4)(float(vals[0]), float(vals[1]), float(vals[2]), float(vals[3]))
        self.lib.ospSetParam(obj, name.encode(), OSP_VEC4F, ctypes.byref(v))

    def set_obj(self, obj, name: str, dtype: int, child) -> None:
        v = ctypes.c_void_p(child)
        self.lib.ospSetParam(obj, name.encode(), dtype, ctypes.byref(v))

    def copy_data_1d(self, arr: np.ndarray, dtype: int):
        a = np.ascontiguousarray(arr)
        n = int(a.shape[0])
        shared = self.lib.ospNewSharedData(a.ctypes.data, dtype, n, 0, 1, 0, 1, 0, None, None)
        self.lib.ospCommit(shared)
        dst = self.lib.ospNewData(dtype, n, 1, 1)
        self.lib.ospCopyData(shared, dst, 0, 0, 0)
        self.lib.ospCommit(dst)
        self.lib.ospRelease(shared)
        return dst

    def copy_data_2d(self, arr: np.ndarray, dtype: int):
        a = np.ascontiguousarray(arr)
        h, w = int(a.shape[0]), int(a.shape[1])
        shared = self.lib.ospNewSharedData(a.ctypes.data, dtype, w, 0, h, 0, 1, 0, None, None)
        self.lib.ospCommit(shared)
        dst = self.lib.ospNewData(dtype, w, h, 1)
        self.lib.ospCopyData(shared, dst, 0, 0, 0)
        self.lib.ospCommit(dst)
        self.lib.ospRelease(shared)
        return dst

    def copy_handle_array(self, handles: List[int], dtype: int):
        arr = (ctypes.c_void_p * len(handles))(*handles)
        shared = self.lib.ospNewSharedData(ctypes.addressof(arr), dtype, len(handles), 0, 1, 0, 1, 0, None, None)
        self.lib.ospCommit(shared)
        dst = self.lib.ospNewData(dtype, len(handles), 1, 1)
        self.lib.ospCopyData(shared, dst, 0, 0, 0)
        self.lib.ospCommit(dst)
        self.lib.ospRelease(shared)
        return dst

    def denoise(self, color_hdr: np.ndarray, albedo: np.ndarray, normal: np.ndarray) -> Tuple[np.ndarray, bool]:
        col = np.ascontiguousarray(np.nan_to_num(color_hdr[:, :, :3], nan=0.0, posinf=10.0, neginf=0.0), dtype=np.float32)
        h, w = col.shape[:2]
        if self._oidn_mode == "bundled_dll":
            olib = self._oidn_lib
            odev = self._oidn_dev
            alb = np.ascontiguousarray(np.clip(np.nan_to_num(albedo[:, :, :3], nan=0.0), 0.0, 1.0), dtype=np.float32)
            nrm = np.ascontiguousarray(np.clip(np.nan_to_num(normal[:, :, :3], nan=0.0), -1.0, 1.0), dtype=np.float32)
            out = np.zeros_like(col)
            flt = olib.oidnNewFilter(odev, b"RT")
            try:
                olib.oidnSetSharedFilterImage(flt, b"color", col.ctypes.data, _OIDN_FORMAT_FLOAT3, w, h, 0, 0, 0)
                olib.oidnSetSharedFilterImage(flt, b"albedo", alb.ctypes.data, _OIDN_FORMAT_FLOAT3, w, h, 0, 0, 0)
                olib.oidnSetSharedFilterImage(flt, b"normal", nrm.ctypes.data, _OIDN_FORMAT_FLOAT3, w, h, 0, 0, 0)
                olib.oidnSetSharedFilterImage(flt, b"output", out.ctypes.data, _OIDN_FORMAT_FLOAT3, w, h, 0, 0, 0)
                olib.oidnSetFilterBool(flt, b"hdr", True)
                olib.oidnCommitFilter(flt)
                olib.oidnExecuteFilter(flt)
                msg = ctypes.c_char_p()
                if olib.oidnGetDeviceError(odev, ctypes.byref(msg)) != 0:
                    return col, False
                return out, True
            finally:
                olib.oidnReleaseFilter(flt)
        if self._oidn_mode == "py_oidn":
            import oidn
            alb = np.ascontiguousarray(np.clip(np.nan_to_num(albedo[:, :, :3], nan=0.0), 0.0, 1.0), dtype=np.float32)
            nrm = np.ascontiguousarray(np.clip(np.nan_to_num(normal[:, :, :3], nan=0.0), -1.0, 1.0), dtype=np.float32)
            out = np.zeros_like(col)
            dev = oidn.NewDevice(oidn.DEVICE_TYPE_CPU)
            oidn.CommitDevice(dev)
            flt = oidn.NewFilter(dev, "RT")
            try:
                oidn.SetSharedFilterImage(flt, "color", col, oidn.FORMAT_FLOAT3, w, h)
                oidn.SetSharedFilterImage(flt, "albedo", alb, oidn.FORMAT_FLOAT3, w, h)
                oidn.SetSharedFilterImage(flt, "normal", nrm, oidn.FORMAT_FLOAT3, w, h)
                oidn.SetSharedFilterImage(flt, "output", out, oidn.FORMAT_FLOAT3, w, h)
                fn = getattr(oidn.capi, "oidnSetFilterBool", None) or getattr(oidn.capi, "oidnSetFilter1b", None)
                if fn is not None:
                    fn(flt, b"hdr", ctypes.c_bool(True))
                oidn.CommitFilter(flt)
                oidn.ExecuteFilter(flt)
                return out, True
            finally:
                oidn.ReleaseFilter(flt)
                oidn.ReleaseDevice(dev)
        return col, False

    def shutdown(self) -> None:
        with self._lock:
            if not self._initialized:
                return
            try:
                if self._oidn_lib is not None and self._oidn_dev is not None:
                    try:
                        self._oidn_lib.oidnReleaseDevice(self._oidn_dev)
                    except Exception:
                        pass
                    self._oidn_dev = None
                if self.lib is not None:
                    try:
                        self.lib.ospShutdown()
                    except Exception:
                        pass
            finally:
                self._initialized = False
                if self._dll_dir_handle is not None:
                    try:
                        self._dll_dir_handle.close()
                    except Exception:
                        pass
                    self._dll_dir_handle = None


_RUNTIME_LOCK = threading.Lock()
_RUNTIMES: Dict[Path, _OSPRayRuntime] = {}


def _get_runtime(lib_path: Optional[Path] = None) -> _OSPRayRuntime:
    resolved = Path(lib_path).resolve() if lib_path is not None else find_ospray_lib()
    if resolved is None or not resolved.is_file():
        raise RuntimeError(
            "OSPRAY_NOT_FOUND Intel OSPRay library not found "
            "(run `sci-fig install-runtime ospray`, set OSPRAY_BIN, or place under ~/.sci-fig/ospray/)"
        )
    resolved = resolved.resolve()
    with _RUNTIME_LOCK:
        rt = _RUNTIMES.get(resolved)
        if rt is None:
            rt = _OSPRayRuntime(resolved)
            _RUNTIMES[resolved] = rt
    rt.ensure_ready()
    return rt


def _shutdown_local_ospray_runtimes() -> None:
    with _RUNTIME_LOCK:
        rts = list(_RUNTIMES.values())
        _RUNTIMES.clear()
    for rt in rts:
        rt.shutdown()


class _PersistentOSPRayWorker(_PersistentJsonLineWorker):
    """Isolated persistent OSPRay 3.2 + OIDN subprocess worker preventing native crashes from taking down caller."""

    def __init__(self, lib_path: Path, max_jobs: int = 64) -> None:
        self.lib_path = Path(lib_path).resolve()
        super().__init__(
            [sys.executable, str(OSPRAY_WORKER), "--serve"],
            "OSPRay CPU",
            max_jobs=max_jobs,
            cwd=REPO_ROOT,
            startup_timeout_sec=30.0,
        )


_OSPRAY_WORKER_LOCK = threading.Lock()
_OSPRAY_WORKERS: Dict[str, _PersistentOSPRayWorker] = {}


def _get_ospray_worker(lib_path: Path) -> _PersistentOSPRayWorker:
    key = str(Path(lib_path).resolve())
    with _OSPRAY_WORKER_LOCK:
        w = _OSPRAY_WORKERS.get(key)
        if w is None:
            w = _PersistentOSPRayWorker(lib_path)
            _OSPRAY_WORKERS[key] = w
        return w


def shutdown_ospray_workers() -> None:
    with _OSPRAY_WORKER_LOCK:
        workers = list(_OSPRAY_WORKERS.values())
        _OSPRAY_WORKERS.clear()
    for w in workers:
        w.shutdown()


def shutdown_ospray_runtimes() -> None:
    try:
        shutdown_ospray_workers()
    finally:
        _shutdown_local_ospray_runtimes()


atexit.register(shutdown_ospray_runtimes)


def _create_principled_material(rt: _OSPRayRuntime, mat_spec, to_release: List[int]):
    lib = rt.lib
    mat = lib.ospNewMaterial(b"principled")
    to_release.append(mat)
    rt.set_vec3f(mat, "baseColor", mat_spec.base_color_linear)
    rt.set_float(mat, "metallic", float(mat_spec.metallic))
    rt.set_float(mat, "roughness", float(mat_spec.roughness))
    rt.set_float(mat, "ior", float(mat_spec.ior))
    rt.set_float(mat, "coat", float(mat_spec.coat_weight))
    rt.set_float(mat, "transmission", float(mat_spec.transmission))
    if float(mat_spec.transmission) > 0.05:
        rt.set_vec3f(mat, "transmissionColor", mat_spec.base_color_linear)
        rt.set_float(mat, "transmissionDepth", 1.2)
        rt.set_bool(mat, "thin", False)
    rt.set_float(mat, "opacity", float(mat_spec.alpha))
    lib.ospCommit(mat)
    return mat


def _write_clean_png_atomic(rgba_u8: np.ndarray, out_png: Path) -> None:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f"{out_png.stem}.", suffix=".tmp.png", dir=str(out_png.parent))
    os.close(fd)
    tmp_p = Path(tmp_name)
    try:
        Image.fromarray(rgba_u8, mode="RGBA").save(tmp_p, format="PNG")
        os.replace(str(tmp_p), str(out_png))
    finally:
        if tmp_p.exists():
            try:
                tmp_p.unlink()
            except OSError:
                pass


def render_scene_ir_with_ospray(
    scene_ir: RenderSceneIR,
    out_png: Path,
    *,
    lib_path: Optional[Path] = None,
    in_process: bool = False,
    persistent: Optional[bool] = None,
    timeout_sec: float = 180.0,
) -> Dict[str, Any]:
    """Render a backend-agnostic `RenderSceneIR` with Intel OSPRay CPU pathtracer + Intel OIDN.

    By default runs inside an isolated persistent subprocess (`_ospray_worker.py`); `_ospray_worker.py`
    itself invokes `in_process=True`.
    """
    if not in_process:
        resolved_lib = Path(lib_path).resolve() if lib_path is not None else find_ospray_lib()
        if resolved_lib is None or not resolved_lib.is_file():
            raise RuntimeError(
                "OSPRAY_NOT_FOUND Intel OSPRay library not found "
                "(run `sci-fig install-runtime ospray`, set OSPRAY_BIN, or place under ~/.sci-fig/ospray/)"
            )
        out_png = Path(out_png)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        use_persistent = _persistent_enabled(persistent)
        with tempfile.TemporaryDirectory(prefix=f".{out_png.stem}_osp_", dir=str(out_png.parent)) as td:
            td_p = Path(td)
            manifest_p, _ = save_render_scene_ir_bundle(scene_ir, td_p, "scene")
            job = {
                "manifest_json": str(manifest_p.resolve()),
                "out_png": str(out_png.resolve()),
                "lib_path": str(resolved_lib),
            }
            if use_persistent:
                worker = _get_ospray_worker(resolved_lib)
                res = worker.render_job(job, out_png, timeout_sec=timeout_sec)
                rdata = res.get("reply_data", {})
            else:
                req_id = uuid.uuid4().hex[:12]
                reply_json = td_p / f"reply_{req_id}.json"
                job_json = td_p / f"job_{req_id}.json"
                job_json.write_text(
                    json.dumps({"job": job, "reply_json": str(reply_json.resolve())}, ensure_ascii=False),
                    encoding="utf-8",
                )
                res = _run_safe([sys.executable, str(OSPRAY_WORKER), str(job_json)], timeout_sec=int(math.ceil(timeout_sec)))
                rdata = json.loads(reply_json.read_text(encoding="utf-8")) if reply_json.exists() else {}
            if res["exit_code"] != 0 or not bool(rdata.get("ok", False)):
                err_msg = str(rdata.get("error") or res.get("stderr_tail") or f"exit_code={res['exit_code']}")
                raise RuntimeError(f"OSPRAY_WORKER_FAILED {err_msg}")
            meta = dict(rdata.get("meta") or {})
            meta["persistent"] = use_persistent
            meta["worker_isolated"] = True
            meta["worker_elapsed_ms"] = res["elapsed_ms"]
            meta["peak_rss_mb"] = res.get("peak_rss_mb", 0.0)
            return meta

    t0 = time.perf_counter()
    rt = _get_runtime(lib_path=lib_path)
    q_cfg = resolve_quality_settings(
        {"resolution": list(scene_ir.camera.resolution)},
        quality=scene_ir.quality,
        samples=scene_ir.samples,
    )
    w, h = int(q_cfg["resolution"][0]), int(q_cfg["resolution"][1])
    spp = int(q_cfg["samples"])
    ld = scene_ir.lookdev if isinstance(scene_ir.lookdev, dict) else {}

    with rt._lock:
        lib = rt.lib
        to_release: List[int] = []
        models: List[int] = []
        total_spheres = 0

        try:
            for m in scene_ir.meshes:
                if len(m.faces) == 0:
                    continue
                geom = lib.ospNewGeometry(b"mesh")
                to_release.append(geom)
                dv = rt.copy_data_1d(np.asarray(m.vertices, dtype=np.float32), OSP_VEC3F)
                dn = rt.copy_data_1d(np.asarray(m.normals, dtype=np.float32), OSP_VEC3F)
                di = rt.copy_data_1d(np.asarray(m.faces, dtype=np.uint32), OSP_VEC3UI)
                to_release.extend([dv, dn, di])
                rt.set_obj(geom, "vertex.position", OSP_DATA, dv)
                rt.set_obj(geom, "vertex.normal", OSP_DATA, dn)
                rt.set_obj(geom, "index", OSP_DATA, di)
                lib.ospCommit(geom)

                mat = _create_principled_material(rt, m.material, to_release)
                gm = lib.ospNewGeometricModel(geom)
                to_release.append(gm)
                rt.set_obj(gm, "material", OSP_MATERIAL, mat)
                lib.ospCommit(gm)
                models.append(gm)

            for sb in scene_ir.sphere_batches:
                n_pts = len(sb.centers)
                if n_pts == 0:
                    continue
                total_spheres += n_pts
                geom = lib.ospNewGeometry(b"sphere")
                to_release.append(geom)
                dc = rt.copy_data_1d(np.asarray(sb.centers, dtype=np.float32), OSP_VEC3F)
                to_release.append(dc)
                rt.set_obj(geom, "sphere.position", OSP_DATA, dc)
                if isinstance(sb.radii, (int, float)):
                    rt.set_float(geom, "radius", float(sb.radii))
                else:
                    dr = rt.copy_data_1d(np.asarray(sb.radii, dtype=np.float32), OSP_FLOAT)
                    to_release.append(dr)
                    rt.set_obj(geom, "sphere.radius", OSP_DATA, dr)
                lib.ospCommit(geom)

                mat = _create_principled_material(rt, sb.material, to_release)
                gm = lib.ospNewGeometricModel(geom)
                to_release.append(gm)
                rt.set_obj(gm, "material", OSP_MATERIAL, mat)
                lib.ospCommit(gm)
                models.append(gm)

            world = lib.ospNewWorld()
            to_release.append(world)
            if models:
                grp = lib.ospNewGroup()
                to_release.append(grp)
                d_models = rt.copy_handle_array(models, OSP_GEOMETRIC_MODEL)
                to_release.append(d_models)
                rt.set_obj(grp, "geometry", OSP_DATA, d_models)
                lib.ospCommit(grp)
                inst = lib.ospNewInstance(grp)
                to_release.append(inst)
                lib.ospCommit(inst)
                d_insts = rt.copy_handle_array([inst], OSP_INSTANCE)
                to_release.append(d_insts)
                rt.set_obj(world, "instance", OSP_DATA, d_insts)

            # Studio HDRI dome + area quad lights
            lights: List[int] = []
            env_arr = build_studio_envmap(ld, width=256, height=128)
            tex = lib.ospNewTexture(b"texture2d")
            to_release.append(tex)
            rt.set_uint(tex, "format", OSP_TEXTURE_RGB32F)
            d_env = rt.copy_data_2d(np.ascontiguousarray(env_arr[::-1], dtype=np.float32), OSP_VEC3F)
            to_release.append(d_env)
            rt.set_obj(tex, "data", OSP_DATA, d_env)
            lib.ospCommit(tex)

            hdri = lib.ospNewLight(b"hdri")
            to_release.append(hdri)
            rt.set_obj(hdri, "map", OSP_TEXTURE, tex)
            rt.set_vec3f(hdri, "up", [0.0, 0.0, 1.0])
            rt.set_vec3f(hdri, "direction", [1.0, 0.0, 0.0])
            rt.set_float(hdri, "intensity", 1.0)
            rt.set_bool(hdri, "visible", False)
            lib.ospCommit(hdri)
            lights.append(hdri)

            for lt in resolve_area_lights(ld):
                right, up, _fwd = area_light_basis(lt["location"])
                sx, sy = lt["size_x"], lt["size_y"]
                pos = np.array(lt["location"], dtype=np.float64)
                edge1 = up * sy
                edge2 = right * sx
                corner = pos - 0.5 * edge1 - 0.5 * edge2
                ql = lib.ospNewLight(b"quad")
                to_release.append(ql)
                rt.set_vec3f(ql, "position", corner)
                rt.set_vec3f(ql, "edge1", edge1)
                rt.set_vec3f(ql, "edge2", edge2)
                rt.set_vec3f(ql, "color", lt["color"])
                rt.set_float(ql, "intensity", float(lt["energy"] / (math.pi * max(1e-4, sx * sy))))
                rt.set_bool(ql, "visible", False)
                lib.ospCommit(ql)
                lights.append(ql)

            d_lights = rt.copy_handle_array(lights, OSP_LIGHT)
            to_release.append(d_lights)
            rt.set_obj(world, "light", OSP_DATA, d_lights)
            lib.ospCommit(world)

            eye = np.array(scene_ir.camera.eye, dtype=np.float64)
            tgt = np.array(scene_ir.camera.target, dtype=np.float64)
            up_vec = np.array(scene_ir.camera.up, dtype=np.float64)
            cdir = tgt - eye
            cdir /= max(1e-9, float(np.linalg.norm(cdir)))

            cam = lib.ospNewCamera(b"perspective")
            to_release.append(cam)
            rt.set_float(cam, "aspect", float(w) / float(h))
            rt.set_float(cam, "fovy", float(scene_ir.camera.fov_deg))
            rt.set_vec3f(cam, "position", eye)
            rt.set_vec3f(cam, "direction", cdir)
            rt.set_vec3f(cam, "up", up_vec)
            lib.ospCommit(cam)

            rend = lib.ospNewRenderer(b"pathtracer")
            to_release.append(rend)
            rt.set_int(rend, "pixelSamples", spp)
            rt.set_int(rend, "maxPathLength", max(6, int(q_cfg["max_bounces"])))
            rt.set_vec4f(rend, "backgroundColor", [0.0, 0.0, 0.0, 0.0])
            rt.set_bool(rend, "backgroundRefraction", True)
            lib.ospCommit(rend)

            fb = lib.ospNewFrameBuffer(w, h, OSP_FB_RGBA32F, OSP_FB_COLOR | OSP_FB_ALBEDO | OSP_FB_NORMAL | OSP_FB_ACCUM)
            to_release.append(fb)
            lib.ospResetAccumulation(fb)

            fut = lib.ospRenderFrame(fb, rend, cam, world)
            to_release.append(fut)
            lib.ospWait(fut, OSP_TASK_FINISHED)

            # OSPRay framebuffer origin is bottom-left -> flip Y ([::-1])
            p_col = lib.ospMapFrameBuffer(fb, OSP_FB_COLOR)
            try:
                rgba = np.ctypeslib.as_array(ctypes.cast(p_col, ctypes.POINTER(ctypes.c_float)), shape=(h, w, 4)).copy()[::-1]
            finally:
                lib.ospUnmapFrameBuffer(p_col, fb)

            p_alb = lib.ospMapFrameBuffer(fb, OSP_FB_ALBEDO)
            try:
                alb = np.ctypeslib.as_array(ctypes.cast(p_alb, ctypes.POINTER(ctypes.c_float)), shape=(h, w, 3)).copy()[::-1]
            finally:
                lib.ospUnmapFrameBuffer(p_alb, fb)

            p_nrm = lib.ospMapFrameBuffer(fb, OSP_FB_NORMAL)
            try:
                nrm = np.ctypeslib.as_array(ctypes.cast(p_nrm, ctypes.POINTER(ctypes.c_float)), shape=(h, w, 3)).copy()[::-1]
            finally:
                lib.ospUnmapFrameBuffer(p_nrm, fb)

            alpha_ch = np.clip(rgba[:, :, 3], 0.0, 1.0)
            den_rgb, oidn_used = rt.denoise(rgba[:, :, :3], alb, nrm)
            exp_v = float(ld.get("exposure", 0.15))
            srgb = tonemap_agx_approx(den_rgb, exposure=exp_v)
            out_rgba = np.zeros((h, w, 4), dtype=np.uint8)
            out_rgba[:, :, :3] = np.clip(np.round(srgb * 255.0), 0, 255).astype(np.uint8)
            out_rgba[:, :, 3] = np.clip(np.round(alpha_ch * 255.0), 0, 255).astype(np.uint8)
            _write_clean_png_atomic(out_rgba, out_png)
        finally:
            for hnd in reversed(to_release):
                if hnd:
                    try:
                        lib.ospRelease(hnd)
                    except Exception:
                        pass

    probe_uvs: Dict[str, List[float]] = {}
    probe_world: Dict[str, List[float]] = {}
    if scene_ir.probe_points_3d:
        aspect = float(w) / float(h)
        for aid, pt in scene_ir.probe_points_3d.items():
            u, v, depth = project_point_3d_to_uv(
                pt,
                eye=scene_ir.camera.eye,
                target=scene_ir.camera.target,
                up=scene_ir.camera.up,
                fov_deg=scene_ir.camera.fov_deg,
                aspect=aspect,
            )
            probe_uvs[aid] = [u, v, depth]
            probe_world[aid] = [round(float(x), 5) for x in pt]

    t_end = time.perf_counter()
    return {
        "engine": "ospray_pathtracer_cpu",
        "runtime": "ospray_cpu",
        "ospray_version": rt.version,
        "quality": q_cfg["quality"],
        "res": [w, h],
        "samples": spp,
        "oidn_denoised": oidn_used,
        "analytic_spheres": total_spheres,
        "mesh_parts": len(scene_ir.meshes),
        "shadow_catcher_ignored": bool(scene_ir.shadow_catcher_z is not None),
        "elapsed_ms": round((t_end - t0) * 1000.0, 2),
        "probe_uvs": probe_uvs,
        "probe_world_coords": probe_world,
    }


def render_with_ospray_cpu(
    glb_path_or_scene_ir: Path | RenderSceneIR,
    camera: Dict[str, Any],
    out_png: Path,
    *,
    samples: Optional[int] = None,
    shadow_catcher_z: Optional[float] = None,
    probe_points_3d: Optional[Dict[str, List[float]]] = None,
    lookdev: Optional[Dict[str, Any]] = None,
    quality: str = "publication",
    lib_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Render either a `.glb` path or pre-built `RenderSceneIR` with Intel OSPRay CPU."""
    if isinstance(glb_path_or_scene_ir, RenderSceneIR):
        scene_ir = glb_path_or_scene_ir
    else:
        from sci_fig.backends.render_scene_ir import CameraSpec
        ld = dict(lookdev) if isinstance(lookdev, dict) else {}
        meshes, has_trans = load_glb_to_mesh_primitives(Path(glb_path_or_scene_ir), ld)
        up_raw = camera.get("up", [0.0, 0.0, 1.0])
        scene_ir = RenderSceneIR(
            group_id=out_png.stem,
            meshes=meshes,
            sphere_batches=[],
            camera=CameraSpec(
                eye=(float(camera["eye"][0]), float(camera["eye"][1]), float(camera["eye"][2])),
                target=(float(camera["target"][0]), float(camera["target"][1]), float(camera["target"][2])),
                up=(float(up_raw[0]), float(up_raw[1]), float(up_raw[2])),
                fov_deg=float(camera.get("fov_deg", 32.0)),
                resolution=(int(camera["resolution"][0]), int(camera["resolution"][1])),
            ),
            lookdev=ld,
            shadow_catcher_z=shadow_catcher_z,
            quality=quality,
            samples=samples,
            has_transparent_materials=has_trans,
            probe_points_3d=probe_points_3d,
        )
    return render_scene_ir_with_ospray(scene_ir, out_png, lib_path=lib_path)
