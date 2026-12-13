"""Unified 3D -> 2D perspective projection with full T_object (scale -> rotate -> translate) transform.

Implements exact p_2D = Pi_camera(T_object * p_3D) in Z-up world coordinates,
matching both Python Mesh T_object export and Blender/Jolteon vertical-FOV cameras.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional, Sequence, Tuple

import numpy as np


def build_object_transform_matrix(transform: Optional[Dict[str, Any]] = None) -> np.ndarray:
    """Build a 4x4 homogeneous transform matrix M = T * Rz * Ry * Rx * S (Z-up)."""
    M = np.eye(4, dtype=np.float64)
    if not transform:
        return M

    scale = transform.get("scale", [1.0, 1.0, 1.0])
    if len(scale) != 3 or any(abs(float(s)) < 1e-9 for s in scale):
        raise ValueError(f"Invalid transform.scale={scale}")
    S = np.diag([float(scale[0]), float(scale[1]), float(scale[2]), 1.0])

    rot_deg = transform.get("rotate_deg", [0.0, 0.0, 0.0])
    rx, ry, rz = [math.radians(float(a)) for a in rot_deg]
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    Rx = np.array([[1, 0, 0, 0], [0, cx, -sx, 0], [0, sx, cx, 0], [0, 0, 0, 1]], dtype=np.float64)
    Ry = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]], dtype=np.float64)
    Rz = np.array([[cz, -sz, 0, 0], [sz, cz, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=np.float64)

    tx, ty, tz = [float(v) for v in transform.get("translate", [0.0, 0.0, 0.0])]
    T = np.eye(4, dtype=np.float64)
    T[:3, 3] = [tx, ty, tz]

    return T @ Rz @ Ry @ Rx @ S


def apply_object_transform(local_3d: Sequence[float], transform: Optional[Dict[str, Any]] = None) -> np.ndarray:
    """Apply T_object homogeneous transform to a 3D local coordinate -> Z-up world coordinate."""
    M = build_object_transform_matrix(transform)
    v = np.array([float(local_3d[0]), float(local_3d[1]), float(local_3d[2]), 1.0], dtype=np.float64)
    out = M @ v
    return out[:3]


def project_point_3d_to_uv(
    point_3d: Sequence[float],
    eye: Sequence[float],
    target: Sequence[float],
    up: Sequence[float] = (0.0, 0.0, 1.0),
    fov_deg: float = 32.0,
    aspect: float = 1.0,
) -> Tuple[float, float, float]:
    """Project Z-up 3D world point to normalized top-left UV in [0, 1]^2. Fails fast on invalid invariants."""
    if fov_deg <= 0.0 or fov_deg >= 180.0:
        raise ValueError(f"Invalid vertical fov_deg={fov_deg}; expected (0, 180)")
    if aspect <= 0.0:
        raise ValueError(f"Invalid aspect={aspect}; expected > 0")

    p = np.asarray(point_3d, dtype=np.float64)
    e = np.asarray(eye, dtype=np.float64)
    t = np.asarray(target, dtype=np.float64)
    u_vec = np.asarray(up, dtype=np.float64)

    fwd_raw = t - e
    fwd_norm = float(np.linalg.norm(fwd_raw))
    if fwd_norm < 1e-9:
        raise ValueError("Camera eye and target coincide")
    forward = fwd_raw / fwd_norm

    right_raw = np.cross(forward, u_vec)
    right_norm = float(np.linalg.norm(right_raw))
    if right_norm < 1e-6:
        raise ValueError(f"Camera up vector {tuple(u_vec)} is parallel to view direction {tuple(forward)}")
    right = right_raw / right_norm
    true_up = np.cross(right, forward)

    rel = p - e
    x_cam = float(np.dot(rel, right))
    y_cam = float(np.dot(rel, true_up))
    z_cam = float(np.dot(rel, forward))
    if z_cam <= 1e-5:
        raise ValueError(f"Anchor point {tuple(p)} is behind or on camera plane (z_cam={z_cam:.6f})")

    tan_half = math.tan(math.radians(fov_deg) * 0.5)
    ndc_x = x_cam / (z_cam * tan_half * aspect)
    ndc_y = y_cam / (z_cam * tan_half)

    u = 0.5 * (ndc_x + 1.0)
    v = 0.5 * (1.0 - ndc_y)
    return (round(u, 5), round(v, 5), round(z_cam, 5))


def project_anchor_to_uv(
    local_3d: Sequence[float],
    transform: Optional[Dict[str, Any]],
    camera: Dict[str, Any],
) -> Tuple[float, float, float, list[float]]:
    """Compute world_3d = T_object(local_3d) and projected (u, v, depth, world_3d)."""
    world_3d = apply_object_transform(local_3d, transform)
    res = camera["resolution"]
    u, v, depth = project_point_3d_to_uv(
        world_3d,
        eye=camera["eye"],
        target=camera["target"],
        up=camera.get("up", [0.0, 0.0, 1.0]),
        fov_deg=float(camera["fov_deg"]),
        aspect=res[0] / float(res[1]),
    )
    return (u, v, depth, [round(float(x), 5) for x in world_3d])


def rotate_camera_azimuth(eye: Sequence[float], target: Sequence[float], delta_deg: float) -> list[float]:
    e = np.asarray(eye, dtype=np.float64)
    t = np.asarray(target, dtype=np.float64)
    d = e - t
    rad = math.radians(delta_deg)
    c, s = math.cos(rad), math.sin(rad)
    return [
        round(float(t[0] + d[0] * c - d[1] * s), 4),
        round(float(t[1] + d[0] * s + d[1] * c), 4),
        round(float(t[2] + d[2]), 4),
    ]
