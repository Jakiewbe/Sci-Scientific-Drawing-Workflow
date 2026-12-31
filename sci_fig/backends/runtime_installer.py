"""Explicit isolated runtime installer for `bpy==4.5.18` (Cycles) and SHA-256-verified `Intel OSPRay`."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np

from sci_fig.backends.render_engines import _run_safe
from sci_fig.backends.render_ospray import render_scene_ir_with_ospray
from sci_fig.backends.render_scene_ir import AnalyticSphereBatch, CameraSpec, MaterialSpec, RenderSceneIR

DEFAULT_BPY_VERSION = "4.5.18"
DEFAULT_OSPRAY_VERSION = "3.2.0"

PIP_MIRRORS: Dict[str, str] = {
    "pypi": "https://pypi.org/simple",
    "tsinghua": "https://pypi.tuna.tsinghua.edu.cn/simple",
    "aliyun": "https://mirrors.aliyun.com/pypi/simple/",
}

OSPRAY_RELEASES: Dict[Tuple[str, str, str], Dict[str, Optional[str]]] = {
    ("3.2.0", "windows", "x86_64"): {
        "url": "https://github.com/RenderKit/ospray/releases/download/v3.2.0/ospray-3.2.0.x86_64.windows.zip",
        "sha256": "4347890fad2243c84056a4c1449e2c48f0d99d4cdae18f6649612f367018aeba",
    },
    ("3.2.0", "linux", "x86_64"): {
        "url": "https://github.com/RenderKit/ospray/releases/download/v3.2.0/ospray-3.2.0.x86_64.linux.tar.gz",
        "sha256": None,
    },
    ("3.2.0", "darwin", "arm64"): {
        "url": "https://github.com/RenderKit/ospray/releases/download/v3.2.0/ospray-3.2.0.arm64.macosx.tar.gz",
        "sha256": None,
    },
}


def _platform_arch_key() -> Tuple[str, str]:
    sys_p = "windows" if os.name == "nt" else ("darwin" if sys.platform == "darwin" else "linux")
    mach = platform.machine().lower()
    if mach in ("amd64", "x86_64", "x64"):
        arch = "x86_64"
    elif mach in ("arm64", "aarch64"):
        arch = "arm64"
    else:
        arch = mach
    return sys_p, arch


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _is_sci_fig_managed_dir(tdir: Path, expected_runtime: str) -> bool:
    """Return True only when `tdir` is empty or contains a valid sci-fig install_manifest.json for `expected_runtime`."""
    if not tdir.exists():
        return True
    if not tdir.is_dir():
        return False
    if not any(tdir.iterdir()):
        return True
    mp = tdir / "install_manifest.json"
    if not mp.is_file():
        return False
    try:
        data = json.loads(mp.read_text(encoding="utf-8"))
        return isinstance(data, dict) and data.get("runtime") == expected_runtime
    except Exception:
        return False


def _rollback_target_dir(
    tdir: Path,
    backup: Optional[Path],
    created_or_placed: bool,
    cause: BaseException,
) -> None:
    """Restore previous managed backup OR remove partial target created during a failed install."""
    if backup is not None and backup.exists():
        if tdir.exists():
            shutil.rmtree(tdir, ignore_errors=True)
        try:
            os.replace(str(backup), str(tdir))
        except OSError as restore_err:
            raise RuntimeError(
                f"RUNTIME_ROLLBACK_FAILED install failed ({cause}) and backup at '{backup}' "
                f"could not be restored to '{tdir}': {restore_err}"
            ) from cause
    elif created_or_placed and tdir.exists():
        shutil.rmtree(tdir, ignore_errors=True)


def _resolve_pip_index_url(mirror: Optional[str]) -> Optional[str]:
    if not mirror:
        return None
    raw = mirror.strip()
    low = raw.lower()
    if low in PIP_MIRRORS:
        return PIP_MIRRORS[low]
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError(
            f"RUNTIME_INVALID_MIRROR mirror must be one of {sorted(PIP_MIRRORS)} or an https:// index URL, got {mirror!r}"
        )
    return raw


def _probe_python_minor(exe: Path) -> Optional[str]:
    try:
        r = subprocess.run(
            [str(exe), "-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if r.returncode == 0:
            return r.stdout.strip()
    except Exception:
        pass
    return None


def find_python311_or_uv(explicit_python: Optional[Path] = None) -> Tuple[str, Path]:
    """Locate a Python 3.11 interpreter (preferred) or `uv` toolchain for isolated `bpy==4.5.18` creation."""
    if explicit_python is not None:
        ep = Path(explicit_python)
        if not ep.is_file():
            raise RuntimeError(f"PYTHON_NOT_FOUND explicit --python path does not exist: {ep}")
        ver = _probe_python_minor(ep)
        if ver != "3.11":
            raise RuntimeError(
                f"PYTHON_VERSION_MISMATCH --python '{ep}' has version {ver!r}; bpy==4.5.18 requires Python 3.11"
            )
        return "python", ep.resolve()

    if os.name == "nt":
        try:
            r = subprocess.run(
                ["py", "-3.11", "-c", "import sys; print(sys.executable)"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if r.returncode == 0:
                py_exe = Path(r.stdout.strip())
                if py_exe.is_file():
                    return "python", py_exe.resolve()
        except Exception:
            pass

    for name in ("python3.11", "python"):
        w = shutil.which(name)
        if w:
            wp = Path(w)
            if _probe_python_minor(wp) == "3.11":
                return "python", wp.resolve()

    uv = shutil.which("uv")
    if uv:
        return "uv", Path(uv).resolve()

    raise RuntimeError(
        "PYTHON_311_NOT_FOUND Isolated `bpy==4.5.18` installation requires Python 3.11 or `uv`. "
        "Install Python 3.11 or `uv`, or pass `--python <path-to-python3.11>`."
    )


_BPY_SMOKE_SCRIPT = """import sys
import bpy

out_png = sys.argv[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 4
scene.cycles.use_adaptive_sampling = True
scene.cycles.adaptive_threshold = 0.08
scene.cycles.max_bounces = 2
scene.render.resolution_x = 64
scene.render.resolution_y = 64
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = out_png

bpy.ops.mesh.primitive_cube_add(size=0.8, location=(0.0, 0.0, 0.0))
bpy.ops.object.light_add(type="AREA", location=(2.0, -2.0, 2.5))
bpy.context.active_object.data.energy = 120.0
bpy.ops.object.camera_add(location=(2.2, -2.2, 1.6))
cam = bpy.context.active_object
scene.camera = cam
cam.rotation_euler = (-cam.location).to_track_quat("-Z", "Y").to_euler()
bpy.ops.render.render(write_still=True)
"""


def _smoke_test_bpy_python(venv_py: Path) -> Dict[str, Any]:
    """Render a minimal Cycles cube directly inside the bpy venv (zero host trimesh required)."""
    with tempfile.TemporaryDirectory(prefix="sci_fig_bpy_smoke_") as td:
        td_p = Path(td)
        out_png = td_p / "smoke.png"
        smoke_py = td_p / "_bpy_smoke.py"
        smoke_py.write_text(_BPY_SMOKE_SCRIPT, encoding="utf-8")
        res = _run_safe([str(venv_py), str(smoke_py), str(out_png)], timeout_sec=120)
        if res["exit_code"] != 0 or not out_png.is_file() or out_png.stat().st_size == 0:
            raise RuntimeError(f"BPY_SMOKE_FAILED exit={res['exit_code']} stderr={res.get('stderr_tail', '')}")
        return {"elapsed_ms": res["elapsed_ms"], "png_bytes": out_png.stat().st_size}


def install_bpy_runtime(
    *,
    target_dir: Optional[Path] = None,
    version: str = DEFAULT_BPY_VERSION,
    python_exe: Optional[Path] = None,
    mirror: Optional[str] = None,
    force: bool = False,
    dry_run: bool = False,
    run_smoke: bool = True,
) -> Dict[str, Any]:
    """Install exact version `bpy==<version>` into an isolated Python 3.11 venv (`~/.sci-fig/bpy-venv`)."""
    tdir = Path(target_dir).resolve() if target_dir is not None else (Path.home() / ".sci-fig" / "bpy-venv")
    index_url = _resolve_pip_index_url(mirror)
    venv_py = tdir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    if dry_run:
        try:
            kind, exe = find_python311_or_uv(explicit_python=python_exe)
            py_src: Optional[Dict[str, str]] = {"kind": kind, "path": str(exe)}
            py_err = None
        except Exception as exc:
            py_src = None
            py_err = str(exc)
        return {
            "ok": True,
            "dry_run": True,
            "runtime": "bpy",
            "version": version,
            "target_dir": str(tdir),
            "venv_python": str(venv_py),
            "index_url": index_url,
            "python_source": py_src,
            "python_probe_note": py_err,
            "run_smoke": bool(run_smoke),
        }

    already_ok = False
    if venv_py.is_file() and not force:
        chk = subprocess.run([str(venv_py), "-c", "import bpy; print(bpy.app.version_string)"], capture_output=True, text=True)
        if chk.returncode == 0:
            already_ok = True
        else:
            raise FileExistsError(f"RUNTIME_EXISTS '{tdir}' exists without working `bpy`; pass `--force` to recreate")
    elif tdir.exists() and not force:
        if not (tdir.is_dir() and not any(tdir.iterdir())):
            raise FileExistsError(
                f"RUNTIME_EXISTS '{tdir}' already exists and is non-empty; choose a fresh directory or remove it first"
            )

    if already_ok:
        smoke_info = _smoke_test_bpy_python(venv_py) if run_smoke else None
        return {
            "ok": True,
            "dry_run": False,
            "already_installed": True,
            "runtime": "bpy",
            "version": version,
            "target_dir": str(tdir),
            "executable": str(venv_py),
            "smoke_passed": bool(run_smoke),
            "smoke_info": smoke_info,
        }

    if tdir.exists() and not _is_sci_fig_managed_dir(tdir, "bpy"):
        raise PermissionError(
            f"RUNTIME_UNMANAGED_DIR Refusing to overwrite non-empty unmanaged directory '{tdir}' "
            "(missing sci-fig `install_manifest.json`)"
        )

    kind, exe = find_python311_or_uv(explicit_python=python_exe)
    tdir.parent.mkdir(parents=True, exist_ok=True)
    backup: Optional[Path] = None
    smoke_info = None
    if tdir.exists():
        # Empty dirs can simply be replaced; non-empty managed dirs move to backup for atomic rollback.
        if any(tdir.iterdir()):
            backup = tdir.parent / f".{tdir.name}.backup.{uuid.uuid4().hex[:8]}"
            os.replace(str(tdir), str(backup))
        else:
            tdir.rmdir()

    created_by_us = False
    try:
        created_by_us = True
        if kind == "python":
            subprocess.run([str(exe), "-m", "venv", str(tdir)], check=True)
            pip_cmd = [str(venv_py), "-m", "pip", "install", "--upgrade", f"bpy=={version}"]
            if index_url:
                pip_cmd.extend(["--index-url", index_url])
            subprocess.run(pip_cmd, check=True)
        else:
            subprocess.run([str(exe), "venv", "--python", "3.11", str(tdir)], check=True)
            uv_cmd = [str(exe), "pip", "install", "--python", str(venv_py), f"bpy=={version}"]
            if index_url:
                uv_cmd.extend(["--index-url", index_url])
            subprocess.run(uv_cmd, check=True)

        if run_smoke:
            smoke_info = _smoke_test_bpy_python(venv_py)

        manifest = {
            "runtime": "bpy",
            "version": version,
            "venv_python": str(venv_py),
            "index_url": index_url,
            "smoke_passed": bool(run_smoke),
            "installed_at": datetime.now(timezone.utc).isoformat(),
        }
        (tdir / "install_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        if backup is not None and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
    except BaseException as exc:
        _rollback_target_dir(tdir, backup, created_by_us, exc)
        raise

    return {
        "ok": True,
        "dry_run": False,
        "already_installed": False,
        "runtime": "bpy",
        "version": version,
        "target_dir": str(tdir),
        "executable": str(venv_py),
        "smoke_passed": bool(run_smoke),
        "smoke_info": smoke_info,
    }


def _safe_extract_archive(archive_path: Path, staging_dir: Path) -> None:
    root_res = staging_dir.resolve()
    name_low = archive_path.name.lower()
    if name_low.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                dst = (root_res / info.filename).resolve()
                if dst != root_res and not dst.is_relative_to(root_res):
                    raise ValueError(f"RUNTIME_ARCHIVE_UNSAFE_PATH unsafe zip entry: {info.filename!r}")
            zf.extractall(root_res)
        return
    if name_low.endswith(".tar.gz") or name_low.endswith(".tgz"):
        with tarfile.open(archive_path, "r:*") as tf:
            for member in tf.getmembers():
                if member.issym() or member.islnk() or member.isdev():
                    raise ValueError(f"RUNTIME_ARCHIVE_UNSAFE_LINK disallowed link/device entry: {member.name!r}")
                dst = (root_res / member.name).resolve()
                if dst != root_res and not dst.is_relative_to(root_res):
                    raise ValueError(f"RUNTIME_ARCHIVE_UNSAFE_PATH unsafe tar entry: {member.name!r}")
            if hasattr(tarfile, "data_filter"):
                tf.extractall(root_res, filter="data")
            else:
                tf.extractall(root_res)
        return
    raise ValueError(f"RUNTIME_ARCHIVE_UNSUPPORTED unsupported archive extension: {archive_path.name}")


def _find_lib_inside_dir(root_dir: Path) -> Optional[Path]:
    lib_names = ("ospray.dll",) if os.name == "nt" else (("libospray.dylib",) if sys.platform == "darwin" else ("libospray.so", "libospray.so.3"))
    for ln in lib_names:
        for cand in sorted(root_dir.rglob(ln)):
            if cand.is_file():
                return cand
    return None


def _smoke_test_ospray_lib(lib_path: Path) -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="sci_fig_osp_smoke_") as td:
        out_png = Path(td) / "smoke.png"
        ir = RenderSceneIR(
            group_id="smoke_sphere",
            meshes=[],
            sphere_batches=[
                AnalyticSphereBatch(
                    name="smoke_atom",
                    centers=np.array([[0.0, 0.0, 0.0]], dtype=np.float32),
                    radii=0.65,
                    material=MaterialSpec(name="smoke_mat", base_color_srgb=(0.20, 0.45, 0.88), metallic=0.2, roughness=0.3),
                )
            ],
            camera=CameraSpec(eye=(2.4, -2.4, 1.5), target=(0.0, 0.0, 0.0), up=(0.0, 0.0, 1.0), fov_deg=35.0, resolution=(64, 64)),
            lookdev={"exposure": 0.15, "world_strength": 0.82},
            quality="draft",
            samples=4,
        )
        meta = render_scene_ir_with_ospray(ir, out_png, lib_path=lib_path, persistent=False)
        if not out_png.is_file() or out_png.stat().st_size == 0:
            raise RuntimeError("OSPRAY_SMOKE_FAILED smoke render produced empty/missing PNG")
        return {
            "ospray_version": meta.get("ospray_version"),
            "oidn_denoised": bool(meta.get("oidn_denoised")),
            "elapsed_ms": meta.get("elapsed_ms"),
            "worker_isolated": bool(meta.get("worker_isolated")),
        }


def install_ospray_runtime(
    *,
    target_dir: Optional[Path] = None,
    version: str = DEFAULT_OSPRAY_VERSION,
    archive_path: Optional[Path] = None,
    url: Optional[str] = None,
    expected_sha256: Optional[str] = None,
    force: bool = False,
    dry_run: bool = False,
    run_smoke: bool = True,
) -> Dict[str, Any]:
    """Install SHA-256-verified Intel OSPRay 3.x + bundled OIDN CPU runtime under `~/.sci-fig/ospray`.

    Fails closed when neither a pinned release SHA-256 nor explicit `expected_sha256` is available.
    """
    tdir = Path(target_dir).resolve() if target_dir is not None else (Path.home() / ".sci-fig" / "ospray")
    sys_p, arch = _platform_arch_key()
    rel = OSPRAY_RELEASES.get((version, sys_p, arch), {})
    eff_url = url or rel.get("url")
    pinned_sha = None if url is not None else rel.get("sha256")
    eff_sha = (expected_sha256 or pinned_sha or "").strip().lower() or None

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "runtime": "ospray",
            "version": version,
            "platform": f"{sys_p}/{arch}",
            "target_dir": str(tdir),
            "archive_path": str(archive_path) if archive_path is not None else None,
            "download_url": None if archive_path is not None else eff_url,
            "expected_sha256": eff_sha,
            "sha256_ready": bool(eff_sha),
            "run_smoke": bool(run_smoke),
        }

    if tdir.exists() and not force:
        existing_lib = _find_lib_inside_dir(tdir)
        if existing_lib is not None and _is_sci_fig_managed_dir(tdir, "ospray"):
            smoke_info = _smoke_test_ospray_lib(existing_lib) if run_smoke else None
            return {
                "ok": True,
                "dry_run": False,
                "already_installed": True,
                "runtime": "ospray",
                "version": version,
                "target_dir": str(tdir),
                "library": str(existing_lib),
                "smoke_passed": bool(run_smoke),
                "smoke_info": smoke_info,
            }
        if not (tdir.is_dir() and not any(tdir.iterdir())):
            raise FileExistsError(
                f"RUNTIME_EXISTS '{tdir}' already exists; pass `--force` on a sci-fig managed runtime or choose a fresh directory"
            )

    if tdir.exists() and not _is_sci_fig_managed_dir(tdir, "ospray"):
        raise PermissionError(
            f"RUNTIME_UNMANAGED_DIR Refusing to overwrite non-empty unmanaged directory '{tdir}' "
            "(missing sci-fig `install_manifest.json`)"
        )

    if eff_sha is None:
        raise ValueError(
            "RUNTIME_SHA256_REQUIRED No pinned SHA-256 digest for this OSPRay platform/source; "
            "pass `--sha256 <64-hex-digest>` to verify archive integrity."
        )

    if archive_path is None and not eff_url:
        raise RuntimeError(
            f"OSPRAY_PLATFORM_UNSUPPORTED No default OSPRay v{version} URL for {sys_p}/{arch}; "
            "pass `--archive <local-archive>` or `--url <download-url>` with `--sha256`."
        )

    tdir.parent.mkdir(parents=True, exist_ok=True)
    tmp_dl: Optional[Path] = None
    staging = tdir.parent / f".{tdir.name}.staging.{uuid.uuid4().hex[:8]}"
    backup: Optional[Path] = None
    placed_target = False
    try:
        if archive_path is not None:
            arc = Path(archive_path).resolve()
            if not arc.is_file():
                raise FileNotFoundError(f"RUNTIME_ARCHIVE_NOT_FOUND {arc}")
        else:
            suffix = ".zip" if str(eff_url).lower().endswith(".zip") else ".tar.gz"
            fd_dl, tmp_name = tempfile.mkstemp(prefix="ospray_dl_", suffix=suffix, dir=str(tdir.parent))
            os.close(fd_dl)
            tmp_dl = Path(tmp_name)
            req = urllib.request.Request(str(eff_url), headers={"User-Agent": "sci-fig-installer/1.0"})
            with urllib.request.urlopen(req, timeout=300) as src, open(tmp_dl, "wb") as dst:
                while True:
                    chunk = src.read(1048576)
                    if not chunk:
                        break
                    dst.write(chunk)
            arc = tmp_dl

        actual_sha = _sha256_file(arc)
        if actual_sha != eff_sha:
            raise ValueError(f"RUNTIME_SHA256_MISMATCH expected={eff_sha} actual={actual_sha}")

        staging.mkdir(parents=True, exist_ok=True)
        _safe_extract_archive(arc, staging)
        lib_in_staging = _find_lib_inside_dir(staging)
        if lib_in_staging is None:
            raise RuntimeError("RUNTIME_INVALID_ARCHIVE extracted archive does not contain Intel OSPRay library")

        if tdir.exists():
            if any(tdir.iterdir()):
                backup = tdir.parent / f".{tdir.name}.backup.{uuid.uuid4().hex[:8]}"
                os.replace(str(tdir), str(backup))
            else:
                tdir.rmdir()
        os.replace(str(staging), str(tdir))
        placed_target = True

        final_lib = _find_lib_inside_dir(tdir)
        assert final_lib is not None
        smoke_info = _smoke_test_ospray_lib(final_lib) if run_smoke else None
        manifest = {
            "runtime": "ospray",
            "version": version,
            "archive_sha256": actual_sha,
            "lib_rel_path": final_lib.relative_to(tdir).as_posix(),
            "smoke_passed": bool(run_smoke),
            "installed_at": datetime.now(timezone.utc).isoformat(),
        }
        (tdir / "install_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        if backup is not None and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
    except BaseException as exc:
        _rollback_target_dir(tdir, backup, placed_target, exc)
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        if tmp_dl is not None and tmp_dl.exists():
            try:
                tmp_dl.unlink()
            except OSError:
                pass

    return {
        "ok": True,
        "dry_run": False,
        "already_installed": False,
        "runtime": "ospray",
        "version": version,
        "target_dir": str(tdir),
        "library": str(final_lib),
        "sha256": actual_sha,
        "smoke_passed": bool(run_smoke),
        "smoke_info": smoke_info,
    }
