"""Multi-view texture projection, photometric consistency, and UV atlas baking."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np

from hrs.core.schemas import CameraParameters
from hrs.vision.camera import project_with_camera


@dataclass
class TextureBakeResult:
    """Baked UV texture atlas and per-vertex colors with multi-view consistency metrics."""

    vertex_colors_rgb: np.ndarray  # (V, 3) float64 in [0, 1]
    uv_atlas_bgr: np.ndarray  # (H, W, 3) uint8
    photometric_consistency_l1: float
    visible_vertex_ratio: float


def sample_multiview_vertex_colors(
    vertices: np.ndarray,
    normals: np.ndarray,
    images: Sequence[np.ndarray],
    cameras: Sequence[CameraParameters],
    fg_masks: Sequence[np.ndarray],
) -> tuple[np.ndarray, float, float]:
    """Project vertices into multiple views and compute view-angle-weighted RGB + L1 disagreement."""
    n_verts = len(vertices)
    if n_verts == 0 or not images:
        return np.full((n_verts, 3), 0.7, dtype=np.float64), 0.0, 0.0

    accum_rgb = np.zeros((n_verts, 3), dtype=np.float64)
    accum_w = np.zeros(n_verts, dtype=np.float64)
    per_view_samples: list[np.ndarray] = []
    per_view_valid: list[np.ndarray] = []

    for img, cam, mask in zip(images, cameras, fg_masks):
        bgr = img[:, :, :3] if img.ndim == 3 and img.shape[2] >= 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float64) / 255.0
        h, w = rgb.shape[:2]

        r_w2c = np.asarray(cam.r_w2c, dtype=np.float64)
        # Camera viewing direction in world is -forward (row 2 of R_w2c points cam->target)
        cam_toward_world = r_w2c[2]
        facing = -(normals @ cam_toward_world)  # >0 when vertex normal faces camera

        uv, depth = project_with_camera(vertices, cam)
        ui = np.round(uv[:, 0]).astype(np.int32)
        vi = np.round(uv[:, 1]).astype(np.int32)

        in_bounds = (ui >= 0) & (ui < w) & (vi >= 0) & (vi < h) & (depth > 0.05) & (facing > 0.05)
        ui_c = np.clip(ui, 0, w - 1)
        vi_c = np.clip(vi, 0, h - 1)
        in_mask = mask[vi_c, ui_c] > 0

        valid = in_bounds & in_mask
        weight = np.where(valid, facing * facing, 0.0)
        sampled = rgb[vi_c, ui_c]

        accum_rgb += sampled * weight[:, None]
        accum_w += weight
        per_view_samples.append(sampled)
        per_view_valid.append(valid)

    default_rgb = np.array([0.72, 0.62, 0.56], dtype=np.float64)
    colors = np.where(
        accum_w[:, None] > 1e-6,
        accum_rgb / np.maximum(accum_w[:, None], 1e-6),
        default_rgb.reshape(1, 3),
    )

    # Photometric consistency across vertices seen by >= 2 views
    diffs: list[np.ndarray] = []
    for i in range(len(per_view_samples)):
        for j in range(i + 1, len(per_view_samples)):
            both = per_view_valid[i] & per_view_valid[j]
            if np.any(both):
                diffs.append(np.abs(per_view_samples[i][both] - per_view_samples[j][both]))
    mean_l1 = float(np.mean(np.concatenate(diffs, axis=0))) if diffs else 0.0
    visible_ratio = float(np.mean(accum_w > 1e-6))
    return colors, mean_l1, visible_ratio


def bake_multiview_uv_atlas(
    vertices: np.ndarray,
    faces: np.ndarray,
    uvs: np.ndarray,
    normals: np.ndarray,
    images: Sequence[np.ndarray],
    cameras: Sequence[CameraParameters],
    fg_masks: Sequence[np.ndarray],
    resolution: int = 256,
) -> TextureBakeResult:
    """Bake a seamless UV texture atlas from multi-view images."""
    v_colors, mean_l1, vis_ratio = sample_multiview_vertex_colors(
        vertices, normals, images, cameras, fg_masks
    )
    res = max(64, int(resolution))
    atlas_rgb = np.zeros((res, res, 3), dtype=np.uint8)
    coverage = np.zeros((res, res), dtype=np.uint8)

    uv_px = np.column_stack(
        [
            np.clip(uvs[:, 0], 0.0, 1.0) * (res - 1),
            (1.0 - np.clip(uvs[:, 1], 0.0, 1.0)) * (res - 1),
        ]
    )
    uv_px_i = np.round(uv_px).astype(np.int32)
    v_u8 = np.clip(v_colors * 255.0, 0.0, 255.0).astype(np.uint8)

    for f in faces:
        pts = uv_px_i[f]
        tri_col = np.mean(v_u8[f], axis=0).astype(np.uint8)
        cv2.fillConvexPoly(atlas_rgb, pts, color=(int(tri_col[0]), int(tri_col[1]), int(tri_col[2])))
        cv2.fillConvexPoly(coverage, pts, color=255)

    # Inpaint unmapped background texels cleanly so UV seams have no black bleeding
    holes = (coverage == 0).astype(np.uint8) * 255
    atlas_bgr = cv2.cvtColor(atlas_rgb, cv2.COLOR_RGB2BGR)
    if np.any(coverage > 0) and np.any(holes > 0):
        atlas_bgr = cv2.inpaint(atlas_bgr, holes, inpaintRadius=3, flags=cv2.INPAINT_TELEA)

    return TextureBakeResult(
        vertex_colors_rgb=v_colors,
        uv_atlas_bgr=atlas_bgr,
        photometric_consistency_l1=round(mean_l1, 5),
        visible_vertex_ratio=round(vis_ratio, 4),
    )
