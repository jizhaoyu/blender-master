"""Tests for hrs/face strict decoupling: identity_shape vs expression vs head_pose."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from hrs.core.coordinates import build_camera_extrinsics
from hrs.core.exceptions import LicenseGateError
from hrs.core.schemas import (
    CameraParameters,
    ExpressionParams,
    HeadPoseParams,
    IdentityShapeParams,
    Keypoint2D,
    KeypointSet2D,
)
from hrs.face import (
    DECAAdapter,
    FACE_LANDMARK_NAMES,
    FLAMEAdapter,
    FaceObservation,
    NativeParametricFaceModel,
    fit_face_multiview_decoupled,
)
from hrs.vision.camera import project_with_camera


def _make_face_obs(
    model: NativeParametricFaceModel,
    view_name: str,
    identity: IdentityShapeParams,
    expr: ExpressionParams,
    pose: HeadPoseParams,
    azimuth_deg: float = 0.0,
) -> FaceObservation:
    w, h = 400, 400
    head_origin = np.array([0.0, 0.0, 1.55], dtype=np.float64)
    r_w2c, t_w2c, _ = build_camera_extrinsics(azimuth_deg, 0.0, 0.65, target_z=1.55)
    cam = CameraParameters(
        view_name=view_name,
        image_width=w,
        image_height=h,
        projection_mode="pinhole",
        fx=650.0,
        fy=650.0,
        cx=200.0,
        cy=200.0,
        azimuth_deg=azimuth_deg,
        distance=0.65,
        target_z=1.55,
        r_w2c=r_w2c.tolist(),
        t_w2c=t_w2c.tolist(),
    )
    lm3 = model.evaluate_landmarks(identity, expression=expr, head_pose=pose, head_origin_world=head_origin)
    uv, _ = project_with_camera(lm3, cam)
    face_kps = {
        name: Keypoint2D(name=name, x=float(uv[i, 0]), y=float(uv[i, 1]), confidence=0.95)
        for i, name in enumerate(FACE_LANDMARK_NAMES)
    }
    return FaceObservation(
        view_name=view_name,
        camera=cam,
        keypoints=KeypointSet2D(view_name=view_name, backend="synthetic_gt", face_keypoints=face_kps),
        head_origin_world=head_origin,
    )


def test_face_identity_vs_expression_decoupling_across_photos() -> None:
    model = NativeParametricFaceModel()
    gt_identity = IdentityShapeParams(
        face_width=0.7,
        jaw_width=0.85,
        eye_spacing=0.75,
        nose_length=0.65,
        mouth_width=-0.25,
    )

    obs_neutral = _make_face_obs(
        model, "neutral_view", gt_identity, ExpressionParams(), HeadPoseParams(), azimuth_deg=0.0
    )
    obs_smile = _make_face_obs(
        model,
        "smile_view",
        gt_identity,
        ExpressionParams(smile=1.25, cheek_squint=0.5),
        HeadPoseParams(yaw=0.18, roll=-0.06),
        azimuth_deg=-15.0,
    )
    obs_blink_jaw = _make_face_obs(
        model,
        "blink_jaw_view",
        gt_identity,
        ExpressionParams(blink_left=1.0, jaw_open=0.95),
        HeadPoseParams(pitch=0.12),
        azimuth_deg=15.0,
    )

    fit_neutral_only = fit_face_multiview_decoupled([obs_neutral], model=model, max_nfev=160)
    fit_multi = fit_face_multiview_decoupled([obs_neutral, obs_smile, obs_blink_jaw], model=model, max_nfev=220)

    assert fit_multi.mean_rmse_px < 2.5

    # Expressions are absorbed cleanly per view
    ex_neutral = fit_multi.face_parameters.per_view_expression["neutral_view"]
    ex_smile = fit_multi.face_parameters.per_view_expression["smile_view"]
    ex_blink = fit_multi.face_parameters.per_view_expression["blink_jaw_view"]
    assert abs(ex_neutral.smile) < 0.25
    assert ex_smile.smile > 0.70
    assert ex_blink.blink_left > 0.50
    assert ex_blink.jaw_open > 0.60

    # Head pose variations absorbed per view
    pose_smile = fit_multi.face_parameters.per_view_head_pose["smile_view"]
    assert abs(pose_smile.yaw - 0.18) < 0.12

    # Shared permanent identity_shape preserved without expression corruption
    id_multi = fit_multi.face_parameters.identity_shape
    assert id_multi.eye_spacing > 0.40
    assert id_multi.jaw_width > 0.45
    assert id_multi.face_width > 0.35

    # Drift between neutral-only identity and multi-expression identity stays bounded
    drift = float(np.linalg.norm(fit_multi.identity_vector - fit_neutral_only.identity_vector))
    assert drift < 1.2


def test_flame_and_deca_license_gates_and_fallback(tmp_path: Path) -> None:
    for cls in (FLAMEAdapter, DECAAdapter):
        adapter = cls()
        with pytest.raises(LicenseGateError):
            adapter.initialize(accept_license=False, allow_fallback=False)

        dec = adapter.initialize(accept_license=False, commercial_use=True, allow_fallback=True)
        assert dec["used_fallback"] is True
        assert adapter.active_backend == "native_parametric_face"
        mesh = adapter.generate(IdentityShapeParams(), ExpressionParams(smile=0.8))
        assert len(mesh.vertices) >= 81
