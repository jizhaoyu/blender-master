"""Tests for hrs/body parametric modeling/fitting and hrs/models license gate."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from hrs.body import (
    BodyObservation,
    NativeParametricBodyModel,
    SMPLXAdapter,
    fit_body_multiview,
    normalize_to_canonical_pose,
)
from hrs.core.exceptions import LicenseGateError
from hrs.core.schemas import BodyParameters
from hrs.models import LicenseGate, ModelRegistry
from hrs.tests.conftest import render_synthetic_human_view


def test_parametric_body_z_up_and_pose_normalization() -> None:
    model = NativeParametricBodyModel()
    posed = BodyParameters(
        height_m=1.80,
        pose_name="custom",
        joint_angles={"upperarm_l": [0.0, -0.4, 0.3], "lowerarm_r": [0.5, 0.0, 0.0]},
    )
    mesh_posed = model.generate(posed)
    assert mesh_posed.vertices[:, 2].min() == pytest.approx(0.0, abs=1e-4)
    assert mesh_posed.vertices[:, 2].max() == pytest.approx(1.80, abs=0.04)
    assert abs(mesh_posed.skin_weights.sum(axis=1) - 1.0).max() < 1e-6

    norm_a = normalize_to_canonical_pose(posed, target_pose="A-Pose")
    assert norm_a.pose_name == "A-Pose"
    assert norm_a.joint_angles == {}
    assert norm_a.height_m == pytest.approx(1.80)

    mesh_a = model.generate(norm_a)
    # In A-pose, wrist Z is significantly below shoulder Z
    assert mesh_a.landmarks["left_wrist"][2] < mesh_a.landmarks["left_shoulder"][2] - 0.15

    norm_t = normalize_to_canonical_pose(posed, target_pose="T-Pose")
    mesh_t = model.generate(norm_t)
    assert abs(mesh_t.landmarks["left_wrist"][2] - mesh_t.landmarks["left_shoulder"][2]) < 0.02


def test_body_multiview_fitting_recovers_proportions() -> None:
    gt = BodyParameters(
        height_m=1.84,
        shoulder_width_ratio=1.18,
        hip_width_ratio=0.90,
        waist_width_ratio=0.88,
        pose_name="A-Pose",
    )
    obs: list[BodyObservation] = []
    for vn, hint in [("front", "front"), ("right", "right"), ("back", "back")]:
        _, mask, cam, kps = render_synthetic_human_view(gt, vn, hint)
        obs.append(BodyObservation(view_name=vn, camera=cam, fg_mask=mask, keypoints=kps))

    fit = fit_body_multiview(obs, initial_params=BodyParameters(height_m=1.65, pose_name="A-Pose"), max_iter=25)
    assert abs(fit.parameters.height_m - gt.height_m) < 0.06
    assert fit.mean_silhouette_iou > 0.78
    assert fit.landmark_rmse_px < 12.0


def test_license_gate_blocks_downloads_and_unlicensed_models(tmp_path: Path) -> None:
    gate = LicenseGate()
    registry = ModelRegistry(gate=gate)

    # 1. Remote download MUST always be blocked
    with pytest.raises(LicenseGateError):
        registry.request_download("smplx", "https://example.com/SMPLX_NEUTRAL.npz")

    # 2. Missing license acceptance blocked
    with pytest.raises(LicenseGateError):
        gate.authorize_load("smplx", accept_license=False, commercial_use=False)

    # 3. Commercial use without commercial license ref blocked for SMPL-X / FLAME / DECA
    dummy_weights = tmp_path / "SMPLX_NEUTRAL.npz"
    dummy_weights.write_bytes(b"mock-smplx-weights-header")
    with pytest.raises(LicenseGateError):
        gate.authorize_load(
            "smplx",
            weights_path=dummy_weights,
            accept_license=True,
            commercial_use=True,
        )

    # 4. Non-commercial local load succeeds when license accepted & SHA matches
    import hashlib

    sha = hashlib.sha256(dummy_weights.read_bytes()).hexdigest()
    decision = gate.authorize_load(
        "smplx",
        weights_path=dummy_weights,
        accept_license=True,
        commercial_use=False,
        expected_sha256=sha,
    )
    assert decision["authorized"] is True

    # 5. SHA mismatch blocked
    with pytest.raises(LicenseGateError):
        gate.authorize_load(
            "smplx",
            weights_path=dummy_weights,
            accept_license=True,
            commercial_use=False,
            expected_sha256="0" * 64,
        )

    # 6. SMPLXAdapter cleanly falls back to native parametric model when unauthorized
    adapter = SMPLXAdapter(registry=registry)
    res = adapter.initialize(accept_license=False, commercial_use=True, allow_fallback=True)
    assert res["used_fallback"] is True
    assert adapter.active_backend == "native_parametric_body"
    mesh = adapter.generate(BodyParameters())
    assert len(mesh.vertices) > 500
