"""Multi-image decoupled face fitting (shared identity_shape, per-image expression & head_pose)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import numpy as np
from scipy.optimize import least_squares

from hrs.core.schemas import (
    CameraParameters,
    ExpressionParams,
    FaceParameters,
    HeadPoseParams,
    IdentityShapeParams,
    KeypointSet2D,
)
from hrs.vision.camera import project_with_camera

from .parametric_face import FACE_LANDMARK_NAMES, NativeParametricFaceModel


IDENTITY_FIELDS = list(IdentityShapeParams.model_fields.keys())
EXPRESSION_FIELDS = list(ExpressionParams.model_fields.keys())
HEAD_POSE_FIELDS = list(HeadPoseParams.model_fields.keys())


@dataclass
class FaceObservation:
    """Single-image 2D facial landmark observation."""

    view_name: str
    camera: CameraParameters
    keypoints: KeypointSet2D
    head_origin_world: np.ndarray


@dataclass
class FaceFitResult:
    """Result of decoupled multi-image face fitting."""

    face_parameters: FaceParameters
    per_view_rmse_px: dict[str, float]
    mean_rmse_px: float
    identity_vector: np.ndarray


def _pack_identity(id_p: IdentityShapeParams) -> np.ndarray:
    return np.array([float(getattr(id_p, k)) for k in IDENTITY_FIELDS], dtype=np.float64)


def _unpack_identity(vec: np.ndarray) -> IdentityShapeParams:
    return IdentityShapeParams(**{k: float(np.clip(vec[i], -2.4, 2.4)) for i, k in enumerate(IDENTITY_FIELDS)})


def _pack_expression(expr: ExpressionParams) -> np.ndarray:
    return np.array([float(getattr(expr, k)) for k in EXPRESSION_FIELDS], dtype=np.float64)


def _unpack_expression(vec: np.ndarray) -> ExpressionParams:
    kwargs: dict[str, float] = {}
    for i, k in enumerate(EXPRESSION_FIELDS):
        fi = ExpressionParams.model_fields[k]
        lo = -1.5 if k in {"smile", "brow_raise"} else 0.0
        hi = 2.0 if k in {"smile", "jaw_open"} else 1.5
        _ = fi
        kwargs[k] = float(np.clip(vec[i], lo, hi))
    return ExpressionParams(**kwargs)


def _pack_pose(pose: HeadPoseParams) -> np.ndarray:
    return np.array([float(getattr(pose, k)) for k in HEAD_POSE_FIELDS], dtype=np.float64)


def _unpack_pose(vec: np.ndarray) -> HeadPoseParams:
    return HeadPoseParams(
        yaw=float(np.clip(vec[0], -1.5, 1.5)),
        pitch=float(np.clip(vec[1], -1.1, 1.1)),
        roll=float(np.clip(vec[2], -0.9, 0.9)),
        tx=float(np.clip(vec[3], -0.15, 0.15)),
        ty=float(np.clip(vec[4], -0.15, 0.15)),
        tz=float(np.clip(vec[5], -0.15, 0.15)),
    )


def fit_face_multiview_decoupled(
    observations: Sequence[FaceObservation],
    initial_identity: IdentityShapeParams | None = None,
    model: NativeParametricFaceModel | None = None,
    max_nfev: int = 120,
) -> FaceFitResult:
    """Jointly fit ONE shared `identity_shape` + per-image `expression` and `head_pose`.

    Because `identity_shape` is shared across all photos while each photo has its own
    `expression` and `head_pose` vector, smile/blink/jaw_open variations in individual
    images are absorbed by `expression[i]` rather than corrupting `identity_shape`.
    """
    face_model = model or NativeParametricFaceModel()
    base_id = initial_identity or IdentityShapeParams()
    m = len(observations)
    if m == 0:
        return FaceFitResult(
            face_parameters=FaceParameters(identity_shape=base_id),
            per_view_rmse_px={},
            mean_rmse_px=0.0,
            identity_vector=_pack_identity(base_id),
        )

    n_id = len(IDENTITY_FIELDS)
    n_ex = len(EXPRESSION_FIELDS)
    n_po = len(HEAD_POSE_FIELDS)
    per_img_dim = n_ex + n_po

    x0_parts = [_pack_identity(base_id)]
    lb_parts = [np.full(n_id, -2.4)]
    ub_parts = [np.full(n_id, 2.4)]

    ex_lb = np.array([-1.5, 0.0, 0.0, 0.0, -1.5, 0.0, 0.0, 0.0], dtype=np.float64)
    ex_ub = np.array([2.0, 2.0, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5], dtype=np.float64)
    po_lb = np.array([-1.5, -1.1, -0.9, -0.15, -0.15, -0.15], dtype=np.float64)
    po_ub = np.array([1.5, 1.1, 0.9, 0.15, 0.15, 0.15], dtype=np.float64)

    for _ in range(m):
        x0_parts.append(np.zeros(n_ex, dtype=np.float64))
        x0_parts.append(np.zeros(n_po, dtype=np.float64))
        lb_parts.extend([ex_lb, po_lb])
        ub_parts.extend([ex_ub, po_ub])

    x0 = np.concatenate(x0_parts)
    lb = np.concatenate(lb_parts)
    ub = np.concatenate(ub_parts)

    # Pre-index available 2D landmarks per observation
    obs_targets: list[list[tuple[int, float, float, float]]] = []
    for obs in observations:
        items: list[tuple[int, float, float, float]] = []
        for idx, name in enumerate(FACE_LANDMARK_NAMES):
            kp = obs.keypoints.face_keypoints.get(name)
            if kp is not None and kp.confidence >= 0.2:
                items.append((idx, float(kp.x), float(kp.y), float(kp.confidence)))
        obs_targets.append(items)

    def residuals(x: np.ndarray) -> np.ndarray:
        id_vec = x[:n_id]
        id_params = _unpack_identity(id_vec)
        res_list: list[float] = []

        for i, obs in enumerate(observations):
            offset = n_id + i * per_img_dim
            ex_vec = x[offset : offset + n_ex]
            po_vec = x[offset + n_ex : offset + per_img_dim]
            expr = _unpack_expression(ex_vec)
            pose = _unpack_pose(po_vec)

            lm_3d = face_model.evaluate_landmarks(
                id_params,
                expression=expr,
                head_pose=pose,
                head_origin_world=obs.head_origin_world,
            )
            uv, _ = project_with_camera(lm_3d, obs.camera)
            norm_scale = float(max(80, obs.camera.image_height)) * 0.12
            for idx, tx, ty, conf in obs_targets[i]:
                w = math.sqrt(conf) / norm_scale
                res_list.append((float(uv[idx, 0]) - tx) * w)
                res_list.append((float(uv[idx, 1]) - ty) * w)

            # Gentle expression prior so neutral images remain near zero expression
            for val in ex_vec:
                res_list.append(0.035 * float(val))
            # Mild pose translation prior
            for val in po_vec[3:]:
                res_list.append(0.25 * float(val))

        # Mild identity regularization
        for val in id_vec:
            res_list.append(0.03 * float(val))

        return np.asarray(res_list, dtype=np.float64)

    opt = least_squares(
        residuals,
        x0,
        bounds=(lb, ub),
        method="trf",
        max_nfev=max(20, max_nfev),
        ftol=1e-5,
        xtol=1e-5,
    )

    fitted_id = _unpack_identity(opt.x[:n_id])
    per_view_expr: dict[str, ExpressionParams] = {}
    per_view_pose: dict[str, HeadPoseParams] = {}
    per_view_rmse: dict[str, float] = {}
    all_sq: list[float] = []

    for i, obs in enumerate(observations):
        offset = n_id + i * per_img_dim
        expr = _unpack_expression(opt.x[offset : offset + n_ex])
        pose = _unpack_pose(opt.x[offset + n_ex : offset + per_img_dim])
        per_view_expr[obs.view_name] = expr
        per_view_pose[obs.view_name] = pose

        lm_3d = face_model.evaluate_landmarks(
            fitted_id,
            expression=expr,
            head_pose=pose,
            head_origin_world=obs.head_origin_world,
        )
        uv, _ = project_with_camera(lm_3d, obs.camera)
        v_sq: list[float] = []
        for idx, tx, ty, _ in obs_targets[i]:
            err2 = (float(uv[idx, 0]) - tx) ** 2 + (float(uv[idx, 1]) - ty) ** 2
            v_sq.append(err2)
            all_sq.append(err2)
        per_view_rmse[obs.view_name] = round(float(np.sqrt(np.mean(v_sq))) if v_sq else 0.0, 4)

    face_params = FaceParameters(
        identity_shape=fitted_id,
        per_view_expression=per_view_expr,
        per_view_head_pose=per_view_pose,
    )
    return FaceFitResult(
        face_parameters=face_params,
        per_view_rmse_px=per_view_rmse,
        mean_rmse_px=round(float(np.sqrt(np.mean(all_sq))) if all_sq else 0.0, 4),
        identity_vector=_pack_identity(fitted_id),
    )
