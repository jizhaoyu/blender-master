"""Tests for 6-term 7-stage joint optimization, hold-out validation, export, and pipeline."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from hrs.core.exceptions import ReferenceTypeError
from hrs.core.schemas import (
    BodyParameters,
    LossWeights,
    ReconstructionConfig,
    ReferenceAssetType,
    ViewInput,
)
from hrs.pipeline import HumanReconstructionPipeline
from hrs.reconstruction import STAGE_SCHEDULE, MultiViewJointOptimizer, build_view_bundle, compute_joint_loss
from hrs.body import NativeParametricBodyModel
from hrs.face import NativeParametricFaceModel
from hrs.core.schemas import FaceParameters
from hrs.tests.conftest import render_synthetic_human_view
from hrs.validation import evaluate_holdout_and_multiview


def test_6_term_7_stage_joint_optimizer_with_holdout() -> None:
    gt = BodyParameters(height_m=1.78, shoulder_width_ratio=1.12, hip_width_ratio=0.95, pose_name="A-Pose")
    bundles = []
    for vn, hint, is_hold in [
        ("front", "front", False),
        ("right", "right", False),
        ("back", "back", False),
        ("three_quarter", "three_quarter", True),
    ]:
        img, mask, cam, kps = render_synthetic_human_view(gt, vn, hint, with_alpha=True)
        bundles.append(build_view_bundle(vn, img, mask, kps, cam, is_holdout=is_hold))

    body_model = NativeParametricBodyModel(radial_segments=14)
    face_model = NativeParametricFaceModel()
    init_body = BodyParameters(height_m=1.65, pose_name="A-Pose")
    init_mesh = body_model.generate(init_body)
    init_loss = compute_joint_loss(
        init_body,
        init_mesh,
        FaceParameters(),
        face_model,
        [b for b in bundles if not b.is_holdout],
        LossWeights(),
        include_texture=True,
    )
    assert init_loss.total_loss > 0.0

    optimizer = MultiViewJointOptimizer(
        body_model=body_model,
        face_model=face_model,
        max_stage_iterations=10,
        texture_resolution=128,
    )
    res = optimizer.optimize(bundles, initial_body=init_body)
    assert [s.stage_name for s in res.stages] == STAGE_SCHEDULE
    assert res.train_views == ["front", "right", "back"]
    assert res.holdout_views == ["three_quarter"]
    assert res.holdout_loss is not None
    assert res.final_train_loss.total_loss <= init_loss.total_loss

    report = evaluate_holdout_and_multiview(
        res.body_mesh,
        bundles,
        vertex_colors_rgb=res.texture_bake.vertex_colors_rgb,
        min_holdout_iou=0.55,
    )
    assert report.passed is True
    assert report.mean_holdout_iou > 0.65
    assert res.texture_bake.uv_atlas_bgr.shape == (128, 128, 3)


def test_end_to_end_pipeline_checkpoints_resume_and_exports(tmp_path: Path) -> None:
    gt = BodyParameters(height_m=1.74, pose_name="A-Pose")
    img_dir = tmp_path / "inputs"
    img_dir.mkdir()

    import cv2

    view_inputs: list[ViewInput] = []
    for vn, hint, is_hold in [
        ("front", "front", False),
        ("left", "left", False),
        ("back", "back", False),
        ("holdout_q", "three_quarter", True),
    ]:
        img, _, _, _ = render_synthetic_human_view(gt, vn, hint, with_alpha=False)
        img_p = img_dir / f"{vn}.png"
        cv2.imwrite(str(img_p), img)
        view_inputs.append(
            ViewInput(
                view_name=vn,
                image_path=str(img_p),
                view_hint=hint,
                reference_type=ReferenceAssetType.PHOTO_REFERENCE,
                is_holdout=is_hold,
            )
        )

    cfg = ReconstructionConfig(
        run_id="test_e2e_01",
        canonical_pose="A-Pose",
        body_backend="smplx",  # triggers license gate -> safe fallback to native
        face_backend="flame",  # triggers license gate -> safe fallback to native
        allow_fallback_to_native=True,
        texture_resolution=128,
        max_stage_iterations=8,
    )
    pipeline = HumanReconstructionPipeline(workspace_root=tmp_path / "runs", config=cfg)
    profile = pipeline.run(view_inputs)

    assert profile.body_backend_used == "native_parametric_body"
    assert profile.face_backend_used == "native_parametric_face"
    assert len(profile.stages) == 7
    assert profile.holdout_report is not None
    assert profile.holdout_report.holdout_views == ["holdout_q"]
    assert profile.holdout_report.passed is True

    # Verify exported artifacts & valid Python syntax of generated bpy script
    for key in ("obj", "mtl", "albedo_png", "blender_payload_json", "bpy_import_script", "human_profile_json"):
        p = Path(profile.artifacts[key])
        assert p.is_file(), f"Missing artifact: {key}"

    bpy_src = Path(profile.artifacts["bpy_import_script"]).read_text(encoding="utf-8")
    ast.parse(bpy_src)

    payload = json.loads(Path(profile.artifacts["blender_payload_json"]).read_text(encoding="utf-8"))
    assert payload["coordinate_system"] == "RIGHT_HANDED_Z_UP"
    assert len(payload["skeleton"]["bone_names"]) >= 20

    # Verify checkpoints and resume execution
    state = json.loads((pipeline.ckpt_dir / "pipeline_state.json").read_text(encoding="utf-8"))
    assert "04_export_complete" in state["completed_stages"]
    resumed_profile = pipeline.run(view_inputs, resume=True)
    assert resumed_profile.run_id == profile.run_id


def test_pipeline_blocks_concept_only_when_strict_photogrammetry(tmp_path: Path) -> None:
    img, _, _, _ = render_synthetic_human_view(BodyParameters(), "concept", "front", with_alpha=True)
    pipeline = HumanReconstructionPipeline(
        workspace_root=tmp_path / "runs",
        config=ReconstructionConfig(run_id="concept_block"),
    )
    with pytest.raises(ReferenceTypeError):
        pipeline.run(
            [
                ViewInput(
                    view_name="concept",
                    view_hint="front",
                    reference_type=ReferenceAssetType.CONCEPT_REFERENCE,
                )
            ],
            in_memory_images={"concept": img},
            strict_photogrammetry=True,
        )
