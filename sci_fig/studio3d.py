"""Thin domain-agnostic 3D Blender Studio SDK & host-side runner (`studio3d`).

Architectural & licensing guarantees:
- ZERO discipline-specific constructors.
- ZERO top-level `import bpy`, `import mathutils`, `import bpy_extras`, or `from PIL import Image`
  so BOTH MIT core imports AND Blender's bundled Python (which lacks Pillow) import this
  module cleanly without cross-contaminating GPL-3.0 `bpy`.
- Host-side `run_blender_script` NEVER silently downgrades to 2D/2.5D when Blender is absent:
  it raises a structured `BackendUnavailableError` (`BACKEND_UNAVAILABLE`) with actionable
  install guidance and requires explicit user consent before switching modality.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence, Tuple

from sci_fig.anchors import (
    ANCHOR_SCHEMA_VERSION,
    ANCHOR_SPACE,
    VALID_VISIBILITY,
    build_anchors_payload,
    parse_strict_json,
    sha256_file,
    write_anchors_sidecar,
)


class BackendUnavailableError(RuntimeError):
    """Structured error raised when the requested 3D render backend is unavailable."""

    def __init__(self, message: str, *, diagnostic: Mapping[str, Any]) -> None:
        super().__init__(message)
        self.code = str(diagnostic.get("code", "BACKEND_UNAVAILABLE"))
        self.diagnostic = dict(diagnostic)


def setup_studio(
    *,
    resolution: Tuple[int, int] = (1800, 1100),
    samples: int = 64,
    transparent: bool = True,
    key_energy: float = 420.0,
    fill_energy: float = 160.0,
    rim_energy: float = 220.0,
    reset_empty: bool = False,
) -> Any:
    """Configure a Blender Cycles + AgX studio scene (must be called inside Blender/bpy)."""
    if reset_empty:
        import bpy  # type: ignore[import-not-found]

        bpy.ops.wm.read_factory_settings(use_empty=True)

    from sci_fig.backends.studio_rig import setup_journal_studio_scene

    return setup_journal_studio_scene(
        resolution=resolution,
        samples=samples,
        transparent=transparent,
        key_energy=key_energy,
        fill_energy=fill_energy,
        rim_energy=rim_energy,
    )


def fit_camera(
    objects: Optional[Iterable[Any]] = None,
    *,
    azimuth_deg: float = 15.0,
    elevation_deg: float = 22.0,
    margin: float = 1.12,
) -> Any:
    """Frame target mesh objects tightly with an orthographic studio camera (inside Blender/bpy)."""
    from sci_fig.backends.studio_rig import fit_ortho_camera

    return fit_ortho_camera(
        objects=objects,
        azimuth_deg=azimuth_deg,
        elevation_deg=elevation_deg,
        margin=margin,
    )


def _raycast_anchor_visibility(
    scene: Any,
    cam_obj: Any,
    world_pt: Any,
    target_obj: Any,
    *,
    ray_epsilon: float = 1e-3,
) -> str:
    """Determine whether `world_pt` is unobstructed from `cam_obj` via Blender's BVH ray_cast."""
    if not hasattr(scene, "ray_cast"):
        return "unknown"

    import bpy  # type: ignore[import-not-found]
    from mathutils import Vector  # type: ignore[import-not-found]

    depsgraph = bpy.context.evaluated_depsgraph_get()
    cam_pos = cam_obj.matrix_world.translation
    cam_type = getattr(getattr(cam_obj, "data", None), "type", "ORTHO")
    clip_start = float(getattr(getattr(cam_obj, "data", None), "clip_start", 0.05))

    if cam_type == "ORTHO":
        cam_forward = (cam_obj.matrix_world.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
        depth_along = (world_pt - cam_pos).dot(cam_forward)
        if depth_along <= clip_start:
            return "occluded"
        travel = max(0.0, depth_along - clip_start)
        origin = world_pt - cam_forward * travel
        direction = cam_forward
        dist = travel
    else:
        to_pt = world_pt - cam_pos
        dist = float(to_pt.length)
        if dist <= clip_start:
            return "occluded"
        direction = to_pt.normalized()
        origin = cam_pos + direction * clip_start
        dist = max(0.0, dist - clip_start)

    max_dist = max(0.0, dist - float(ray_epsilon))
    if max_dist <= 0.0:
        return "visible"

    hit, hit_loc, _normal, _index, hit_obj, _matrix = scene.ray_cast(
        depsgraph, origin, direction, distance=max_dist
    )
    if not hit:
        return "visible"
    if target_obj is not None and hit_obj is not None:
        if hit_obj == target_obj or getattr(hit_obj, "name", None) == getattr(target_obj, "name", None):
            return "visible"
    if (hit_loc - world_pt).length <= max(1e-3, float(ray_epsilon) * 10.0):
        return "visible"
    return "occluded"


def project_anchors(
    cam_obj: Any,
    scene: Any,
    named_targets: Mapping[str, Any],
    *,
    asset_path: Optional[Path | str] = None,
    out_json: Optional[Path | str] = None,
    raycast: bool = True,
    ray_epsilon: float = 1e-3,
    crop_box: Optional[Tuple[int, int, int, int]] = None,
    orig_size: Optional[Tuple[int, int]] = None,
    size_px: Optional[Tuple[int, int]] = None,
    asset_name: Optional[str] = None,
    asset_sha256: Optional[str] = None,
    allow_pending_hash: bool = False,
) -> Dict[str, Any]:
    """Project named 3D points/objects to a schema-v1 `*.anchors.json` sidecar (inside Blender/bpy).

    Pure stdlib + Blender `bpy_extras`/`mathutils` (ZERO Pillow import) so it runs cleanly
    inside Blender's bundled Python.
    """
    from bpy_extras.object_utils import world_to_camera_view  # type: ignore[import-not-found]
    from mathutils import Vector  # type: ignore[import-not-found]
    from sci_fig.backends.studio_rig import remap_uv_after_crop

    if crop_box is not None:
        eff_size = (int(crop_box[2] - crop_box[0]), int(crop_box[3] - crop_box[1]))
    elif size_px is not None:
        eff_size = (int(size_px[0]), int(size_px[1]))
    else:
        pct = float(getattr(scene.render, "resolution_percentage", 100)) / 100.0
        eff_size = (
            max(1, int(round(int(scene.render.resolution_x) * pct))),
            max(1, int(round(int(scene.render.resolution_y) * pct))),
        )

    asset_p = Path(asset_path) if asset_path is not None else None
    out_p = Path(out_json) if out_json is not None else None

    if asset_sha256 is not None:
        eff_sha = str(asset_sha256).lower()
    elif asset_p is not None and asset_p.is_file():
        eff_sha = sha256_file(asset_p)
    elif allow_pending_hash:
        eff_sha = "0" * 64
    else:
        raise ValueError(
            "project_anchors requires an existing `asset_path` (render PNG before projecting) "
            "or explicit `asset_sha256` (or set allow_pending_hash=True when finalized by run_blender_script)."
        )

    if asset_name is not None:
        eff_asset = str(asset_name)
    elif asset_p is not None:
        if out_p is not None:
            try:
                eff_asset = asset_p.resolve().relative_to(out_p.resolve().parent).as_posix()
            except ValueError:
                eff_asset = asset_p.name
        else:
            eff_asset = asset_p.name
    else:
        eff_asset = "render.png"

    anchors_map: Dict[str, Dict[str, Any]] = {}
    for name, target in named_targets.items():
        target_obj = target if hasattr(target, "matrix_world") else None
        if target_obj is not None:
            world_pt = target_obj.matrix_world.translation
        else:
            world_pt = Vector(tuple(float(v) for v in target))

        co = world_to_camera_view(scene, cam_obj, world_pt)
        u = float(co.x)
        v = float(1.0 - co.y)
        if crop_box is not None and orig_size is not None:
            u, v = remap_uv_after_crop((u, v), orig_size, crop_box)
        else:
            u, v = round(u, 6), round(v, 6)

        if float(co.z) < 0.0 or not (0.0 <= u <= 1.0 and 0.0 <= v <= 1.0):
            raise ValueError(
                f"ANCHOR_OUT_OF_FRAME: 3D landmark {name!r} projects outside camera view "
                f"(uv={[u, v]}, depth={float(co.z):.4f}). Reframe camera via fit_camera(..., margin=...) "
                "so all named landmarks stay inside [0, 1]."
            )

        if raycast:
            vis = _raycast_anchor_visibility(scene, cam_obj, world_pt, target_obj, ray_epsilon=ray_epsilon)
        else:
            vis = "unknown"

        anchors_map[str(name)] = {"uv": [u, v], "visibility": vis}

    payload = build_anchors_payload(
        asset=eff_asset,
        asset_sha256=eff_sha,
        size_px=eff_size,
        anchors=anchors_map,
    )
    if out_p is not None:
        write_anchors_sidecar(out_p, payload)
    return payload


def finalize_anchors_sidecar(
    png_path: Path | str,
    anchors_path: Path | str,
    *,
    tight_crop: bool = False,
    pad_px: int = 16,
    alpha_threshold: int = 6,
) -> Dict[str, Any]:
    """Host-side post-processing: optional RGBA tight-crop + UV remap + exact SHA-256 v1 sidecar."""
    from PIL import Image
    from sci_fig.backends.studio_rig import remap_uv_after_crop, tight_crop_rgba

    png_p = Path(png_path)
    anc_p = Path(anchors_path)
    if not png_p.is_file():
        raise FileNotFoundError(f"BLENDER_OUTPUT_MISSING: rendered PNG not found at {png_p}")
    if not anc_p.is_file():
        raise FileNotFoundError(f"BLENDER_ANCHORS_MISSING: anchors file not found at {anc_p}")

    crop_meta: Optional[Dict[str, Any]] = None
    if tight_crop:
        crop_meta = tight_crop_rgba(png_p, pad_px=pad_px, alpha_threshold=alpha_threshold)
        final_size = (int(crop_meta["new_size"][0]), int(crop_meta["new_size"][1]))
    else:
        with Image.open(png_p) as im:
            final_size = (int(im.width), int(im.height))

    raw_data = parse_strict_json(anc_p.read_text(encoding="utf-8-sig"), source=anc_p.name)
    if not isinstance(raw_data, Mapping):
        raise ValueError(f"ANCHOR_SCHEMA_INVALID: {anc_p.name!r} must be a JSON object.")

    if "anchors" in raw_data and isinstance(raw_data["anchors"], Mapping):
        raw_anchors = raw_data["anchors"]
    else:
        # Gracefully upgrade legacy flat {name: [u, v]} dicts if a custom script wrote raw UVs
        raw_anchors = raw_data

    remapped_anchors: Dict[str, Dict[str, Any]] = {}
    for name, entry in raw_anchors.items():
        if isinstance(entry, Mapping):
            uv_pair = entry.get("uv")
            vis = str(entry.get("visibility", "unknown"))
        elif isinstance(entry, (list, tuple)) and len(entry) == 2:
            uv_pair = entry
            vis = "unknown"
        else:
            raise ValueError(f"ANCHOR_SCHEMA_INVALID: invalid anchor entry for {name!r} in {anc_p.name!r}.")
        if not isinstance(uv_pair, (list, tuple)) or len(uv_pair) != 2:
            raise ValueError(f"ANCHOR_INVALID_UV: invalid UV for {name!r} in {anc_p.name!r}.")
        u, v = float(uv_pair[0]), float(uv_pair[1])
        if vis not in VALID_VISIBILITY:
            raise ValueError(f"ANCHOR_INVALID_VISIBILITY: invalid visibility {vis!r} for {name!r}.")
        if crop_meta is not None:
            orig_sz = (int(crop_meta["orig_size"][0]), int(crop_meta["orig_size"][1]))
            cbox = (
                int(crop_meta["crop_box"][0]),
                int(crop_meta["crop_box"][1]),
                int(crop_meta["crop_box"][2]),
                int(crop_meta["crop_box"][3]),
            )
            u, v = remap_uv_after_crop((u, v), orig_sz, cbox)
        remapped_anchors[str(name)] = {"uv": [u, v], "visibility": vis}

    try:
        asset_rel = png_p.resolve().relative_to(anc_p.resolve().parent).as_posix()
    except ValueError:
        asset_rel = png_p.name

    final_sha = sha256_file(png_p)
    payload = build_anchors_payload(
        asset=asset_rel,
        asset_sha256=final_sha,
        size_px=final_size,
        anchors=remapped_anchors,
    )
    write_anchors_sidecar(anc_p, payload)
    return {
        "asset": asset_rel,
        "asset_sha256": final_sha,
        "size_px": list(final_size),
        "crop": crop_meta,
        "anchors_path": str(anc_p),
        "anchor_count": len(remapped_anchors),
        "version": ANCHOR_SCHEMA_VERSION,
        "space": ANCHOR_SPACE,
    }


def run_blender_script(
    script_path: Path | str,
    *,
    work_dir: Path | str,
    out_png: Optional[Path | str] = None,
    anchors_out: Optional[Path | str] = None,
    tight_crop: bool = False,
    timeout_sec: int = 300,
    extra_args: Sequence[str] = (),
    pad_px: int = 16,
    alpha_threshold: int = 6,
    env: Optional[Mapping[str, str]] = None,
    preferred_runtime: str = "auto",
) -> Dict[str, Any]:
    """Run a custom Blender 3D script via `sci_fig.backends.capabilities`, then finalize outputs host-side.

    - Injects the `sci_fig` package root into `PYTHONPATH` so the Blender script can
      `from sci_fig.studio3d import setup_studio, fit_camera, project_anchors` cleanly.
    - When Blender/`bpy` is unavailable, raises `BackendUnavailableError` (`BACKEND_UNAVAILABLE`)
      with actionable install guidance instead of silently downgrading to 2D/2.5D.
    - When `tight_crop=True` and/or `anchors_out` is provided, runs host-side tight-cropping,
      UV remapping, and exact SHA-256 v1 sidecar finalization.
    """
    from sci_fig.backends.capabilities import select_cycles_runtime

    script_p = Path(script_path).resolve()
    if not script_p.is_file():
        raise FileNotFoundError(f"BLENDER_SCRIPT_NOT_FOUND: script not found at {script_path}")

    work_p = Path(work_dir).resolve()
    work_p.mkdir(parents=True, exist_ok=True)

    runtime = select_cycles_runtime(preferred_runtime)
    if runtime is None:
        diagnostic = {
            "code": "BACKEND_UNAVAILABLE",
            "backend": "blender",
            "preferred_runtime": preferred_runtime,
            "install_commands": [
                "sci-fig install-runtime bpy",
                "Install Blender 4.x and set BLENDER_BIN to the blender executable path",
            ],
            "silent_downgrade": False,
            "fallback_requires_user_consent": True,
        }
        raise BackendUnavailableError(
            "BACKEND_UNAVAILABLE: No Blender executable or official `bpy` Python runtime was found. "
            "Install Cycles via `sci-fig install-runtime bpy` or install Blender 4.x and set BLENDER_BIN. "
            "Do NOT silently downgrade a 3D request; ask explicit user consent before falling back to 2.5D (`sci_fig.draw2d.IsoProjection`).",
            diagnostic=diagnostic,
        )

    runtime_kind, exe_path = runtime
    pkg_root = str(Path(__file__).resolve().parents[1])
    child_env = os.environ.copy()
    if env:
        child_env.update({str(k): str(v) for k, v in env.items()})
    existing_py = child_env.get("PYTHONPATH", "")
    child_env["PYTHONPATH"] = f"{pkg_root}{os.pathsep}{existing_py}" if existing_py else pkg_root
    child_env["SCI_FIG_PKG_ROOT"] = pkg_root

    tail = [str(a) for a in extra_args]
    if runtime_kind == "bpy":
        cmd = [str(exe_path), str(script_p)]
        if tail:
            cmd.extend(["--", *tail])
    else:
        bootstrap_expr = (
            "import os, sys; "
            "p = os.environ.get('SCI_FIG_PKG_ROOT'); "
            "p and p not in sys.path and sys.path.insert(0, p)"
        )
        cmd = [
            str(exe_path),
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python-expr",
            bootstrap_expr,
            "--python",
            str(script_p),
        ]
        if tail:
            cmd.extend(["--", *tail])

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(work_p),
            env=child_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=int(timeout_sec),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"BLENDER_SCRIPT_TIMEOUT: '{script_p.name}' exceeded {timeout_sec}s timeout."
        ) from exc

    if proc.returncode != 0:
        stderr_tail = (proc.stderr or "")[-1200:]
        stdout_tail = (proc.stdout or "")[-600:]
        raise RuntimeError(
            f"BLENDER_SCRIPT_FAILED: '{script_p.name}' exited with code {proc.returncode}.\n"
            f"stderr:\n{stderr_tail}\nstdout:\n{stdout_tail}"
        )

    out_png_p = (work_p / out_png if not Path(out_png).is_absolute() else Path(out_png)) if out_png is not None else None
    anchors_p = (work_p / anchors_out if not Path(anchors_out).is_absolute() else Path(anchors_out)) if anchors_out is not None else None

    crop_meta: Optional[Dict[str, Any]] = None
    final_sha: Optional[str] = None
    anchor_meta: Optional[Dict[str, Any]] = None

    if out_png_p is not None and not out_png_p.is_file():
        raise FileNotFoundError(f"BLENDER_OUTPUT_MISSING: expected PNG not created at {out_png_p}")

    if anchors_p is not None:
        if out_png_p is not None:
            anchor_meta = finalize_anchors_sidecar(
                out_png_p,
                anchors_p,
                tight_crop=tight_crop,
                pad_px=pad_px,
                alpha_threshold=alpha_threshold,
            )
            crop_meta = anchor_meta.get("crop")
            final_sha = anchor_meta.get("asset_sha256")
        else:
            if not anchors_p.is_file():
                raise FileNotFoundError(f"BLENDER_ANCHORS_MISSING: expected anchors file not created at {anchors_p}")
    elif out_png_p is not None:
        if tight_crop:
            from sci_fig.backends.studio_rig import tight_crop_rgba

            crop_meta = tight_crop_rgba(out_png_p, pad_px=pad_px, alpha_threshold=alpha_threshold)
        final_sha = sha256_file(out_png_p)

    return {
        "ok": True,
        "runtime": runtime_kind,
        "executable": str(exe_path),
        "script": str(script_p),
        "work_dir": str(work_p),
        "out_png": str(out_png_p) if out_png_p is not None else None,
        "out_png_sha256": final_sha,
        "anchors_out": str(anchors_p) if anchors_p is not None else None,
        "crop": crop_meta,
        "anchors_meta": anchor_meta,
        "stdout_tail": (proc.stdout or "")[-1000:],
        "stderr_tail": (proc.stderr or "")[-1000:],
    }


__all__ = [
    "BackendUnavailableError",
    "finalize_anchors_sidecar",
    "fit_camera",
    "project_anchors",
    "run_blender_script",
    "setup_studio",
]
