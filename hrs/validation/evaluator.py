"""Hold-out view and multi-view geometric/photometric validation for HRS."""

from __future__ import annotations

import math
from typing import Sequence

import cv2
import numpy as np

from hrs.body.parametric_model import BodyMeshResult
from hrs.core.schemas import HoldoutReport, HoldoutViewMetrics
from hrs.reconstruction.losses import ViewBundle
from hrs.vision.camera import project_with_camera, render_mesh_silhouette


def _boundary_p95_px(rendered_mask: np.ndarray, target_mask: np.ndarray) -> float:
    r_bin = (rendered_mask > 0).astype(np.uint8)
    t_bin = (target_mask > 0).astype(np.uint8)
    if np.sum(r_bin) == 0 or np.sum(t_bin) == 0:
        return float(max(rendered_mask.shape[:2]))

    r_edge = cv2.Canny(r_bin * 255, 50, 150) > 0
    t_edge = cv2.Canny(t_bin * 255, 50, 150) > 0
    if not np.any(r_edge) or not np.any(t_edge):
        return 0.0

    dt_to_t = cv2.distanceTransform((~t_edge).astype(np.uint8), cv2.DIST_L2, 3)
    dt_to_r = cv2.distanceTransform((~r_edge).astype(np.uint8), cv2.DIST_L2, 3)
    d1 = dt_to_t[r_edge]
    d2 = dt_to_r[t_edge]
    all_d = np.concatenate([d1, d2])
    return float(np.percentile(all_d, 95.0)) if len(all_d) else 0.0


def evaluate_single_view(
    body_mesh: BodyMeshResult,
    vb: ViewBundle,
    vertex_colors_rgb: np.ndarray | None = None,
) -> HoldoutViewMetrics:
    """Compute silhouette IoU, boundary P95, landmark RMSE, and photometric L1/PSNR on one view."""
    rendered = render_mesh_silhouette(body_mesh.vertices, body_mesh.faces, vb.camera)
    a = rendered > 0
    b = vb.fg_mask > 0
    union = int(np.sum(a | b))
    iou = float(np.sum(a & b) / union) if union > 0 else 1.0
    p95 = _boundary_p95_px(rendered, vb.fg_mask)

    lm_names = list(body_mesh.landmarks.keys())
    lm_3d = np.array([body_mesh.landmarks[n] for n in lm_names], dtype=np.float64)
    uv, _ = project_with_camera(lm_3d, vb.camera)

    sq_errs: list[float] = []
    for idx, name in enumerate(lm_names):
        kp = vb.keypoints.body_keypoints.get(name)
        if kp is None or kp.confidence < 0.2:
            continue
        dx = float(uv[idx, 0] - kp.x)
        dy = float(uv[idx, 1] - kp.y)
        sq_errs.append(dx * dx + dy * dy)
    rmse_px = float(np.sqrt(np.mean(sq_errs))) if sq_errs else 0.0

    ys = np.where(b)[0]
    fg_h = float(max(10, int(ys.max()) - int(ys.min()) + 1)) if len(ys) else float(vb.camera.image_height)
    rmse_pct = 100.0 * rmse_px / fg_h

    photo_l1 = 0.0
    photo_psnr = 40.0
    if vertex_colors_rgb is not None and len(vertex_colors_rgb) == len(body_mesh.vertices):
        bgr = vb.image[:, :, :3] if vb.image.ndim == 3 and vb.image.shape[2] >= 3 else cv2.cvtColor(vb.image, cv2.COLOR_GRAY2BGR)
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float64) / 255.0
        h, w = rgb.shape[:2]
        r_w2c = np.asarray(vb.camera.r_w2c, dtype=np.float64)
        facing = -(body_mesh.normals @ r_w2c[2])
        v_uv, v_depth = project_with_camera(body_mesh.vertices, vb.camera)
        ui = np.round(v_uv[:, 0]).astype(np.int32)
        vi = np.round(v_uv[:, 1]).astype(np.int32)
        valid = (ui >= 0) & (ui < w) & (vi >= 0) & (vi < h) & (v_depth > 0.05) & (facing > 0.15)
        if np.any(valid):
            ui_v = ui[valid]
            vi_v = vi[valid]
            in_fg = b[vi_v, ui_v]
            if np.any(in_fg):
                pred_c = vertex_colors_rgb[valid][in_fg]
                obs_c = rgb[vi_v[in_fg], ui_v[in_fg]]
                diff = np.abs(pred_c - obs_c)
                photo_l1 = float(np.mean(diff))
                mse = float(np.mean((pred_c - obs_c) ** 2))
                photo_psnr = float(10.0 * math.log10(1.0 / max(mse, 1e-8)))

    return HoldoutViewMetrics(
        view_name=vb.view_name,
        is_holdout=vb.is_holdout,
        silhouette_iou=round(iou, 4),
        boundary_p95_px=round(p95, 3),
        landmark_rmse_px=round(rmse_px, 3),
        landmark_rmse_pct_height=round(rmse_pct, 3),
        photometric_l1=round(photo_l1, 5),
        photometric_psnr=round(photo_psnr, 3),
    )


def evaluate_holdout_and_multiview(
    body_mesh: BodyMeshResult,
    views: Sequence[ViewBundle],
    vertex_colors_rgb: np.ndarray | None = None,
    min_holdout_iou: float = 0.50,
) -> HoldoutReport:
    """Produce a structured multi-view & hold-out validation report."""
    metrics = [evaluate_single_view(body_mesh, vb, vertex_colors_rgb=vertex_colors_rgb) for vb in views]
    train_names = [m.view_name for m in metrics if not m.is_holdout]
    holdout_metrics = [m for m in metrics if m.is_holdout]
    holdout_names = [m.view_name for m in holdout_metrics]

    eval_pool = holdout_metrics if holdout_metrics else metrics
    mean_iou = float(np.mean([m.silhouette_iou for m in eval_pool])) if eval_pool else 0.0
    mean_lm = float(np.mean([m.landmark_rmse_px for m in eval_pool])) if eval_pool else 0.0
    mean_l1 = float(np.mean([m.photometric_l1 for m in eval_pool])) if eval_pool else 0.0

    warnings: list[str] = []
    if not holdout_metrics:
        warnings.append("No dedicated hold-out view provided; metrics reflect training views only.")
    if mean_iou < min_holdout_iou:
        warnings.append(
            f"Mean hold-out silhouette IoU {mean_iou:.3f} is below threshold {min_holdout_iou:.3f}."
        )

    passed = mean_iou >= min_holdout_iou
    return HoldoutReport(
        train_views=train_names,
        holdout_views=holdout_names,
        per_view_metrics=metrics,
        mean_holdout_iou=round(mean_iou, 4),
        mean_holdout_landmark_rmse_px=round(mean_lm, 4),
        mean_holdout_photometric_l1=round(mean_l1, 5),
        passed=passed,
        warnings=warnings,
    )
