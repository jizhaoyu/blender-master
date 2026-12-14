"""Orthographic/pinhole camera estimation and fast silhouette rasterization."""

from __future__ import annotations

from typing import Literal

import cv2
import numpy as np

from hrs.core.coordinates import (
    VIEW_AZIMUTH_DEGREES,
    build_camera_extrinsics,
    project_points_3d,
)
from hrs.core.schemas import CameraParameters, KeypointSet2D


def estimate_camera_parameters(
    fg_mask: np.ndarray,
    keypoints: KeypointSet2D | None = None,
    view_name: str = "view",
    view_hint: str = "front",
    projection_mode: Literal["auto", "pinhole", "orthographic"] = "auto",
    focal_length_mm: float | None = None,
    assumed_height_m: float = 1.72,
) -> CameraParameters:
    """Estimate pinhole or orthographic camera parameters from foreground bounds and view hint."""
    h, w = fg_mask.shape[:2]
    ys, xs = np.where(fg_mask > 0)
    if len(ys) > 0:
        y0, y1 = int(ys.min()), int(ys.max())
        x0, x1 = int(xs.min()), int(xs.max())
        px_height = float(max(10, y1 - y0 + 1))
        fg_cx = float(0.5 * (x0 + x1))
        fg_cy = float(0.5 * (y0 + y1))
    else:
        px_height = 0.7 * h
        fg_cx = 0.5 * w
        fg_cy = 0.5 * h

    cx = 0.5 * w
    cy = 0.5 * h
    if keypoints and "head_top" in keypoints.body_keypoints and "feet_center" in keypoints.body_keypoints:
        ht = keypoints.body_keypoints["head_top"]
        ft = keypoints.body_keypoints["feet_center"]
        px_height = max(px_height * 0.6, abs(ft.y - ht.y))
        # Use central body axis (pelvis/neck) only when subject is significantly off-center
        if "pelvis" in keypoints.body_keypoints:
            axis_x = keypoints.body_keypoints["pelvis"].x
            if abs(axis_x - 0.5 * w) > 0.12 * w:
                cx = axis_x
        mid_y = 0.5 * (ht.y + ft.y)
        if abs(mid_y - 0.5 * h) > 0.12 * h:
            cy = mid_y
    elif len(ys) > 0 and abs(fg_cx - 0.5 * w) > 0.15 * w:
        cx = fg_cx
        cy = fg_cy

    hint_key = view_hint.lower().strip()
    azimuth_deg = VIEW_AZIMUTH_DEGREES.get(hint_key, 0.0)
    elevation_deg = 0.0

    # Infer projection mode: turnaround orthographic views have focal_length_mm == None or huge focal
    mode: Literal["pinhole", "orthographic"]
    if projection_mode == "auto":
        mode = "pinhole"
    else:
        mode = projection_mode

    sensor_w_mm = 36.0
    if focal_length_mm is not None and focal_length_mm > 0:
        fx = float(focal_length_mm / sensor_w_mm * max(w, h))
    else:
        fx = float(1.4 * max(w, h))
    fy = fx

    ortho_scale = float(px_height / max(0.5, assumed_height_m))
    distance = float(fy * assumed_height_m / max(10.0, px_height))
    distance = float(np.clip(distance, 1.2, 12.0))
    target_z = 0.5 * assumed_height_m

    r_w2c, t_w2c, _ = build_camera_extrinsics(
        azimuth_deg=azimuth_deg,
        elevation_deg=elevation_deg,
        distance=distance,
        target_z=target_z,
    )

    return CameraParameters(
        view_name=view_name,
        image_width=w,
        image_height=h,
        projection_mode=mode,
        fx=round(fx, 4),
        fy=round(fy, 4),
        cx=round(cx, 4),
        cy=round(cy, 4),
        ortho_scale=round(ortho_scale, 4),
        azimuth_deg=azimuth_deg,
        elevation_deg=elevation_deg,
        distance=round(distance, 4),
        target_z=round(target_z, 4),
        r_w2c=r_w2c.tolist(),
        t_w2c=t_w2c.tolist(),
        confidence=0.85 if len(ys) > 0 else 0.4,
    )


def project_with_camera(points_world: np.ndarray, camera: CameraParameters) -> tuple[np.ndarray, np.ndarray]:
    """Project 3D world coordinates using a `CameraParameters` object."""
    r_w2c = np.asarray(camera.r_w2c, dtype=np.float64)
    t_w2c = np.asarray(camera.t_w2c, dtype=np.float64)
    return project_points_3d(
        points_world,
        r_w2c=r_w2c,
        t_w2c=t_w2c,
        fx=camera.fx,
        fy=camera.fy,
        cx=camera.cx,
        cy=camera.cy,
        projection_mode=camera.projection_mode,
        ortho_scale=camera.ortho_scale,
    )


def render_mesh_silhouette(
    vertices: np.ndarray,
    faces: np.ndarray,
    camera: CameraParameters,
) -> np.ndarray:
    """Rasterize a triangle/quad mesh into a binary uint8 silhouette mask (0/255)."""
    h, w = camera.image_height, camera.image_width
    mask = np.zeros((h, w), dtype=np.uint8)
    if len(vertices) == 0 or len(faces) == 0:
        return mask

    uv, depth = project_with_camera(vertices, camera)
    faces_arr = np.asarray(faces, dtype=np.int32)
    pts_2d = np.round(uv).astype(np.int32)

    # Filter faces with positive depth
    face_depths = depth[faces_arr]
    valid = np.all(face_depths > 0.05, axis=1)
    valid_faces = faces_arr[valid]
    if len(valid_faces) == 0:
        return mask

    polys = pts_2d[valid_faces]
    # Fast vectorized bounding filter to skip completely off-screen faces
    min_xy = polys.min(axis=1)
    max_xy = polys.max(axis=1)
    in_bounds = (max_xy[:, 0] >= 0) & (min_xy[:, 0] < w) & (max_xy[:, 1] >= 0) & (min_xy[:, 1] < h)
    polys = polys[in_bounds]
    if len(polys) == 0:
        return mask

    # Draw triangles individually with fillConvexPoly to avoid fillPoly XOR cancellation
    for poly in polys:
        cv2.fillConvexPoly(mask, poly, 255)
    return mask
