"""Multi-view parametric body fitting using SciPy optimization."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np
from scipy.optimize import minimize

from hrs.core.schemas import BodyParameters, CameraParameters, KeypointSet2D
from hrs.vision.camera import project_with_camera, render_mesh_silhouette

from .parametric_model import BodyMeshResult, NativeParametricBodyModel


@dataclass
class BodyObservation:
    """Single-view observation for parametric body fitting."""

    view_name: str
    camera: CameraParameters
    fg_mask: np.ndarray
    keypoints: KeypointSet2D


@dataclass
class BodyFitResult:
    """Fitted body parameters, generated mesh, and quantitative error report."""

    parameters: BodyParameters
    mesh: BodyMeshResult
    landmark_rmse_px: float
    mean_silhouette_iou: float
    per_view_iou: dict[str, float]
    per_view_landmark_rmse_px: dict[str, float]
    iterations: int


def _compute_iou(mask_a: np.ndarray, mask_b: np.ndarray) -> float:
    a = mask_a > 0
    b = mask_b > 0
    inter = int(np.sum(a & b))
    union = int(np.sum(a | b))
    return float(inter / union) if union > 0 else 1.0


def _distance_fields(fg_mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute exterior and interior Euclidean distance fields for smooth silhouette loss."""
    fg = (fg_mask > 0).astype(np.uint8)
    inv = (1 - fg).astype(np.uint8)
    dist_out = cv2.distanceTransform(inv, cv2.DIST_L2, 3)
    dist_in = cv2.distanceTransform(fg, cv2.DIST_L2, 3)
    return dist_out, dist_in


def evaluate_body_fit(
    model: NativeParametricBodyModel,
    params: BodyParameters,
    observations: Sequence[BodyObservation],
) -> tuple[BodyMeshResult, float, float, dict[str, float], dict[str, float]]:
    """Evaluate 2D landmark RMSE and silhouette IoU across all observations."""
    mesh = model.generate(params)
    lm_names = list(mesh.landmarks.keys())
    lm_pts_3d = np.array([mesh.landmarks[n] for n in lm_names], dtype=np.float64)

    per_view_iou: dict[str, float] = {}
    per_view_lm: dict[str, float] = {}
    all_sq_errs: list[float] = []

    for obs in observations:
        uv, _ = project_with_camera(lm_pts_3d, obs.camera)
        view_sq: list[float] = []
        for idx, name in enumerate(lm_names):
            kp = obs.keypoints.body_keypoints.get(name)
            if kp is None or kp.confidence < 0.2:
                continue
            dx = float(uv[idx, 0] - kp.x)
            dy = float(uv[idx, 1] - kp.y)
            err_sq = dx * dx + dy * dy
            view_sq.append(err_sq * kp.confidence)
            all_sq_errs.append(err_sq)

        per_view_lm[obs.view_name] = float(np.sqrt(np.mean(view_sq))) if view_sq else 0.0
        rendered = render_mesh_silhouette(mesh.vertices, mesh.faces, obs.camera)
        per_view_iou[obs.view_name] = _compute_iou(rendered, obs.fg_mask)

    mean_iou = float(np.mean(list(per_view_iou.values()))) if per_view_iou else 1.0
    total_rmse = float(np.sqrt(np.mean(all_sq_errs))) if all_sq_errs else 0.0
    return mesh, total_rmse, mean_iou, per_view_iou, per_view_lm


def fit_body_multiview(
    observations: Sequence[BodyObservation],
    initial_params: BodyParameters | None = None,
    model: NativeParametricBodyModel | None = None,
    max_iter: int = 40,
) -> BodyFitResult:
    """Fit height, body proportions, and shape betas to multi-view landmarks and silhouettes."""
    body_model = model or NativeParametricBodyModel(radial_segments=14)
    base = (initial_params or BodyParameters()).model_copy(deep=True)
    if not observations:
        mesh = body_model.generate(base)
        return BodyFitResult(
            parameters=base,
            mesh=mesh,
            landmark_rmse_px=0.0,
            mean_silhouette_iou=1.0,
            per_view_iou={},
            per_view_landmark_rmse_px={},
            iterations=0,
        )

    # Precompute distance transforms and target keypoints for speed
    dist_maps = [_distance_fields(obs.fg_mask) for obs in observations]
    lm_names = list(body_model.generate(base).landmarks.keys())
    # Subsample surface vertices for ultra-fast Chamfer evaluation during inner loop
    sample_stride = 3

    x0 = np.array(
        [
            base.height_m,
            base.shoulder_width_ratio,
            base.waist_width_ratio,
            base.hip_width_ratio,
            base.arm_length_ratio,
            base.leg_length_ratio,
            base.shape_betas[0],
            base.shape_betas[1],
            base.shape_betas[3],
        ],
        dtype=np.float64,
    )
    bounds = [
        (1.35, 2.15),
        (0.72, 1.38),
        (0.68, 1.45),
        (0.72, 1.42),
        (0.82, 1.22),
        (0.82, 1.22),
        (-2.5, 2.5),
        (-2.5, 2.5),
        (-2.5, 2.5),
    ]

    def unpack(vec: np.ndarray) -> BodyParameters:
        betas = list(base.shape_betas) + [0.0] * max(0, 10 - len(base.shape_betas))
        betas[0] = float(np.clip(vec[6], -2.5, 2.5))
        betas[1] = float(np.clip(vec[7], -2.5, 2.5))
        betas[3] = float(np.clip(vec[8], -2.5, 2.5))
        return base.model_copy(
            update={
                "height_m": float(np.clip(vec[0], 1.35, 2.15)),
                "shoulder_width_ratio": float(np.clip(vec[1], 0.72, 1.38)),
                "waist_width_ratio": float(np.clip(vec[2], 0.68, 1.45)),
                "hip_width_ratio": float(np.clip(vec[3], 0.72, 1.42)),
                "arm_length_ratio": float(np.clip(vec[4], 0.82, 1.22)),
                "leg_length_ratio": float(np.clip(vec[5], 0.82, 1.22)),
                "shape_betas": betas[:10],
            }
        )

    def objective(vec: np.ndarray) -> float:
        p = unpack(vec)
        mesh = body_model.generate(p)
        lm_3d = np.array([mesh.landmarks[n] for n in lm_names], dtype=np.float64)
        sample_v = mesh.vertices[::sample_stride]

        lm_loss = 0.0
        sil_loss = 0.0
        for obs, (dist_out, _) in zip(observations, dist_maps):
            h_img, w_img = obs.fg_mask.shape[:2]
            scale = float(max(100, h_img))
            uv_lm, _ = project_with_camera(lm_3d, obs.camera)
            for idx, name in enumerate(lm_names):
                kp = obs.keypoints.body_keypoints.get(name)
                if kp is None or kp.confidence < 0.25:
                    continue
                dx = (uv_lm[idx, 0] - kp.x) / scale
                dy = (uv_lm[idx, 1] - kp.y) / scale
                lm_loss += kp.confidence * (dx * dx + dy * dy)

            uv_v, _ = project_with_camera(sample_v, obs.camera)
            ui = np.clip(np.round(uv_v[:, 0]).astype(np.int32), 0, w_img - 1)
            vi = np.clip(np.round(uv_v[:, 1]).astype(np.int32), 0, h_img - 1)
            out_err = dist_out[vi, ui] / scale
            sil_loss += float(np.mean(out_err * out_err))

        reg = 0.005 * float(np.sum((vec[1:6] - 1.0) ** 2) + 0.2 * np.sum(vec[6:] ** 2))
        return lm_loss + 2.5 * sil_loss + reg

    res = minimize(
        objective,
        x0,
        method="Powell",
        bounds=bounds,
        options={"maxiter": max(5, max_iter), "ftol": 1e-4, "xtol": 1e-4},
    )
    fitted_params = unpack(res.x)
    mesh, rmse, mean_iou, per_iou, per_lm = evaluate_body_fit(body_model, fitted_params, observations)
    return BodyFitResult(
        parameters=fitted_params,
        mesh=mesh,
        landmark_rmse_px=round(rmse, 4),
        mean_silhouette_iou=round(mean_iou, 4),
        per_view_iou=per_iou,
        per_view_landmark_rmse_px=per_lm,
        iterations=int(getattr(res, "nit", 0)),
    )
