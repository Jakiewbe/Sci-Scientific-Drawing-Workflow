"""Unified 3D -> 2D perspective camera projection (Z-up world coordinates).

Fail-fast on invalid camera invariants (point behind camera, degenerate up vector, non-positive FOV/aspect).
"""
from __future__ import annotations

import math
from typing import Sequence, Tuple

import numpy as np


def project_point_3d_to_uv(
    point_3d: Sequence[float],
    eye: Sequence[float],
    target: Sequence[float],
    up: Sequence[float] = (0.0, 0.0, 1.0),
    fov_deg: float = 32.0,
    aspect: float = 1.0,
) -> Tuple[float, float, float]:
    """Project a Z-up 3D world point to normalized image (u, v) in [0, 1]^2 (origin top-left).

    `fov_deg` is vertical field of view in degrees (matches Blender sensor_fit=VERTICAL & Jolteon).
    Raises ValueError on degenerate camera setup or points behind the near plane.
    """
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


def rotate_camera_azimuth(
    eye: Sequence[float],
    target: Sequence[float],
    delta_deg: float,
) -> list[float]:
    """Rotate camera eye around Z axis centered at target by delta_deg."""
    e = np.asarray(eye, dtype=np.float64)
    t = np.asarray(target, dtype=np.float64)
    d = e - t
    rad = math.radians(delta_deg)
    c, s = math.cos(rad), math.sin(rad)
    dx = d[0] * c - d[1] * s
    dy = d[0] * s + d[1] * c
    dz = d[2]
    return [round(float(t[0] + dx), 4), round(float(t[1] + dy), 4), round(float(t[2] + dz), 4)]
