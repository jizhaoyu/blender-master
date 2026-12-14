"""Canonical right-handed Z-up human coordinate system and camera projection math.

Coordinate Convention (Blender-compatible right-handed Z-up):
    +X : Character's anatomical LEFT (viewer's RIGHT when looking at Front view).
    -Y : Character's facing direction (Forward). Front camera sits at y < 0 looking +Y.
    +Z : Upward from floor (z = 0.0 at soles, z = height_m at crown).

Camera Image Convention:
    u (x_px) : increases rightward in [0, image_width).
    v (y_px) : increases downward in [0, image_height).
"""

from __future__ import annotations

import math
from typing import Literal, Tuple

import numpy as np


CANONICAL_AXIS_SYSTEM = "RIGHT_HANDED_Z_UP"
CANONICAL_UP_AXIS = "+Z"
CANONICAL_FORWARD_AXIS = "-Y"
CANONICAL_LEFT_AXIS = "+X"

VIEW_AZIMUTH_DEGREES: dict[str, float] = {
    "front": 0.0,
    "back": 180.0,
    "left": 90.0,
    "right": -90.0,
    "three_quarter": -35.0,
    "three_quarter_45": -45.0,
    "three_quarter_left": 35.0,
    "face_closeup": 0.0,
}


def rotation_matrix_from_euler_xyz(rx: float, ry: float, rz: float) -> np.ndarray:
    """Compute a 3x3 right-handed rotation matrix R = Rz(rz) @ Ry(ry) @ Rx(rx)."""
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    rx_m = np.array([[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]], dtype=np.float64)
    ry_m = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]], dtype=np.float64)
    rz_m = np.array([[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    return rz_m @ ry_m @ rx_m


def rodrigues_matrix(rotvec: np.ndarray) -> np.ndarray:
    """Convert a 3D axis-angle vector into a 3x3 rotation matrix using Rodrigues' formula."""
    v = np.asarray(rotvec, dtype=np.float64).reshape(3)
    theta = float(np.linalg.norm(v))
    if theta < 1e-12:
        return np.eye(3, dtype=np.float64)
    k = v / theta
    kx = np.array(
        [[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]],
        dtype=np.float64,
    )
    return np.eye(3, dtype=np.float64) + math.sin(theta) * kx + (1.0 - math.cos(theta)) * (kx @ kx)


def build_camera_extrinsics(
    azimuth_deg: float,
    elevation_deg: float,
    distance: float,
    target_z: float = 0.85,
    target_x: float = 0.0,
    target_y: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build world-to-camera (R_w2c, t_w2c) and camera center C_world.

    Camera local axes:
        +X_cam : right in image (+u)
        +Y_cam : down in image (+v)
        +Z_cam : optical viewing axis (forward from camera toward target)

    At azimuth_deg = 0, elevation_deg = 0:
        Camera is at (0, -distance, target_z), looking along +Y.
        X_cam = +X_world, Y_cam = -Z_world, Z_cam = +Y_world.
    """
    az = math.radians(azimuth_deg)
    el = math.radians(elevation_deg)

    # Direction from target to camera in world coordinates
    # At az=0, el=0 -> (0, -1, 0)
    # At az=+90, el=0 -> (+1, 0, 0) (character's left)
    # At az=-90, el=0 -> (-1, 0, 0) (character's right)
    dir_t2c = np.array(
        [
            math.cos(el) * math.sin(az),
            -math.cos(el) * math.cos(az),
            math.sin(el),
        ],
        dtype=np.float64,
    )
    target = np.array([target_x, target_y, target_z], dtype=np.float64)
    cam_pos = target + float(distance) * dir_t2c

    forward = target - cam_pos
    norm_f = float(np.linalg.norm(forward))
    forward = forward / max(norm_f, 1e-8)

    world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    right = np.cross(forward, world_up)
    norm_r = float(np.linalg.norm(right))
    if norm_r < 1e-6:
        right = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    else:
        right = right / norm_r

    # +Y_cam points downward in image so v increases downward
    down = np.cross(forward, right)
    down = down / max(float(np.linalg.norm(down)), 1e-8)

    r_w2c = np.vstack([right, down, forward])  # (3, 3)
    t_w2c = -r_w2c @ cam_pos
    return r_w2c, t_w2c, cam_pos


def project_points_3d(
    points_world: np.ndarray,
    r_w2c: np.ndarray,
    t_w2c: np.ndarray,
    fx: float,
    fy: float,
    cx: float,
    cy: float,
    projection_mode: Literal["pinhole", "orthographic"] = "pinhole",
    ortho_scale: float = 200.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Project (N, 3) world points into (N, 2) pixel coordinates and (N,) depths.

    Returns:
        uv: (N, 2) float64 pixel coordinates (u, v).
        depth: (N,) float64 Z_cam depth values.
    """
    pts = np.asarray(points_world, dtype=np.float64)
    single = pts.ndim == 1
    if single:
        pts = pts.reshape(1, 3)

    pts_cam = (pts @ r_w2c.T) + t_w2c.reshape(1, 3)
    depth = pts_cam[:, 2]

    if projection_mode == "orthographic":
        u = ortho_scale * pts_cam[:, 0] + cx
        v = ortho_scale * pts_cam[:, 1] + cy
    else:
        safe_z = np.where(np.abs(depth) < 1e-4, 1e-4, depth)
        u = fx * (pts_cam[:, 0] / safe_z) + cx
        v = fy * (pts_cam[:, 1] / safe_z) + cy

    uv = np.column_stack([u, v])
    if single:
        return uv[0], depth[0]
    return uv, depth
