"""Shared synthetic multi-view human render fixtures for HRS tests."""

from __future__ import annotations

import cv2
import numpy as np

from hrs.body.parametric_model import NativeParametricBodyModel
from hrs.core.coordinates import VIEW_AZIMUTH_DEGREES, build_camera_extrinsics
from hrs.core.schemas import BodyParameters, CameraParameters, Keypoint2D, KeypointSet2D
from hrs.vision.camera import project_with_camera


def render_synthetic_human_view(
    body_params: BodyParameters,
    view_name: str,
    view_hint: str,
    *,
    width: int = 320,
    height: int = 384,
    distance: float = 3.2,
    bg_color: tuple[int, int, int] = (235, 238, 242),
    with_alpha: bool = False,
) -> tuple[np.ndarray, np.ndarray, CameraParameters, KeypointSet2D]:
    """Render a shaded synthetic BGR/BGRA human image + ground-truth mask, camera, and keypoints."""
    model = NativeParametricBodyModel(radial_segments=16)
    mesh = model.generate(body_params)

    az = VIEW_AZIMUTH_DEGREES.get(view_hint, 0.0)
    target_z = 0.5 * body_params.height_m
    fx = 1.45 * max(width, height)
    r_w2c, t_w2c, _ = build_camera_extrinsics(az, 0.0, distance, target_z=target_z)
    cam = CameraParameters(
        view_name=view_name,
        image_width=width,
        image_height=height,
        projection_mode="pinhole",
        fx=fx,
        fy=fx,
        cx=0.5 * width,
        cy=0.5 * height,
        ortho_scale=float(height * 0.45),
        azimuth_deg=az,
        elevation_deg=0.0,
        distance=distance,
        target_z=target_z,
        r_w2c=r_w2c.tolist(),
        t_w2c=t_w2c.tolist(),
    )

    bgr = np.full((height, width, 3), bg_color, dtype=np.uint8)
    # Add mild background texture outside center so GrabCut/adaptive BG handles real contrast
    cv2.line(bgr, (0, height - 12), (width, height - 12), (210, 214, 220), 2)
    mask = np.zeros((height, width), dtype=np.uint8)

    uv, depth = project_with_camera(mesh.vertices, cam)
    faces = mesh.faces
    face_depths = np.mean(depth[faces], axis=1)
    order = np.argsort(-face_depths)  # Painter's algorithm back-to-front

    light_dir = np.array([0.3, -0.8, 0.5], dtype=np.float64)
    light_dir /= np.linalg.norm(light_dir)

    # Part base BGR colors: torso(clothing), head(skin), arm(clothing/skin), leg(pants)
    part_colors = {
        0: np.array([150, 85, 55], dtype=np.float64),   # blue-slate tunic (BGR)
        1: np.array([152, 178, 220], dtype=np.float64), # warm skin tone (BGR)
        2: np.array([145, 95, 65], dtype=np.float64),   # sleeves
        3: np.array([65, 60, 58], dtype=np.float64),    # dark trousers
    }

    pts_2d = np.round(uv).astype(np.int32)
    for fi in order:
        tri = faces[fi]
        if np.any(depth[tri] <= 0.1):
            continue
        p0, p1, p2 = mesh.vertices[tri[0]], mesh.vertices[tri[1]], mesh.vertices[tri[2]]
        fn = np.cross(p1 - p0, p2 - p0)
        fn_norm = float(np.linalg.norm(fn))
        if fn_norm < 1e-10:
            continue
        fn /= fn_norm
        shade = 0.45 + 0.55 * max(0.0, float(np.dot(fn, light_dir)))
        pid = int(mesh.part_ids[tri[0]])
        base_col = part_colors.get(pid, part_colors[0])
        # Darker hair cap on crown of head
        if pid == 1 and np.mean([p0[2], p1[2], p2[2]]) > body_params.height_m - 0.065:
            base_col = np.array([35, 32, 38], dtype=np.float64)
        col = tuple(int(np.clip(c * shade, 0, 255)) for c in base_col)
        poly = pts_2d[tri]
        cv2.fillConvexPoly(bgr, poly, col)
        cv2.fillConvexPoly(mask, poly, 255)

    # Project ground-truth 2D landmarks
    body_kps: dict[str, Keypoint2D] = {}
    for name, pt3 in mesh.landmarks.items():
        p2, _ = project_with_camera(pt3, cam)
        body_kps[name] = Keypoint2D(name=name, x=float(p2[0]), y=float(p2[1]), confidence=0.95)
    kp_set = KeypointSet2D(view_name=view_name, backend="synthetic_gt", body_keypoints=body_kps)

    if with_alpha:
        bgra = np.dstack([bgr, mask])
        return bgra, mask, cam, kp_set
    return bgr, mask, cam, kp_set
