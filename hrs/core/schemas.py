"""Core Pydantic v2 data structures for the Human Reconstruction System."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class ReferenceAssetType(str, Enum):
    """Provenance tag distinguishing artistic concepts from geometric/photo ground truth."""

    CONCEPT_REFERENCE = "CONCEPT_REFERENCE"
    GEOMETRY_REFERENCE = "GEOMETRY_REFERENCE"
    PHOTO_REFERENCE = "PHOTO_REFERENCE"


class ViewInput(BaseModel):
    """Single input view descriptor."""

    view_name: str = Field(..., min_length=1)
    image_path: str | None = None
    view_hint: str = "front"
    reference_type: ReferenceAssetType = ReferenceAssetType.PHOTO_REFERENCE
    is_holdout: bool = False
    focal_length_mm: float | None = None


class CameraParameters(BaseModel):
    """Estimated or calibrated camera intrinsics and extrinsics in Z-up world."""

    view_name: str
    image_width: int = Field(..., gt=0)
    image_height: int = Field(..., gt=0)
    projection_mode: Literal["pinhole", "orthographic"] = "pinhole"
    fx: float = Field(..., gt=0.0)
    fy: float = Field(..., gt=0.0)
    cx: float
    cy: float
    ortho_scale: float = Field(default=200.0, gt=0.0)
    azimuth_deg: float = 0.0
    elevation_deg: float = 0.0
    distance: float = Field(default=3.0, gt=0.1)
    target_z: float = 0.85
    r_w2c: list[list[float]] = Field(default_factory=lambda: [[1, 0, 0], [0, 0, -1], [0, 1, 0]])
    t_w2c: list[float] = Field(default_factory=lambda: [0.0, 0.85, 3.0])
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class ImageQualityReport(BaseModel):
    """Objective quality assessment for an input image."""

    view_name: str
    width: int
    height: int
    laplacian_variance: float
    mean_luma: float
    luma_std: float
    dark_clip_ratio: float
    bright_clip_ratio: float
    dynamic_range: float
    quality_score: float = Field(..., ge=0.0, le=1.0)
    passed: bool
    warnings: list[str] = Field(default_factory=list)


class SegmentationResult(BaseModel):
    """Summary metadata and mask statistics for human foreground/part segmentation."""

    view_name: str
    method_used: str
    image_width: int
    image_height: int
    foreground_area_ratio: float = Field(..., ge=0.0, le=1.0)
    bbox_xywh: tuple[int, int, int, int]
    face_area_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    clothing_area_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    skin_area_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    mask_path: str | None = None


class Keypoint2D(BaseModel):
    """Single 2D anatomical landmark detection."""

    name: str
    x: float
    y: float
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class KeypointSet2D(BaseModel):
    """Detected 2D keypoints for body, face, and hands in one view."""

    view_name: str
    backend: str = "heuristic_contour"
    body_keypoints: dict[str, Keypoint2D] = Field(default_factory=dict)
    face_keypoints: dict[str, Keypoint2D] = Field(default_factory=dict)
    hand_keypoints: dict[str, Keypoint2D] = Field(default_factory=dict)


class BodyParameters(BaseModel):
    """Parametric human body dimensions, proportions, shape betas, and pose."""

    height_m: float = Field(default=1.72, ge=1.2, le=2.3)
    head_ratio: float = Field(default=1.0, ge=0.75, le=1.35)
    shoulder_width_ratio: float = Field(default=1.0, ge=0.70, le=1.40)
    chest_depth_ratio: float = Field(default=1.0, ge=0.70, le=1.40)
    waist_width_ratio: float = Field(default=1.0, ge=0.65, le=1.50)
    hip_width_ratio: float = Field(default=1.0, ge=0.70, le=1.45)
    arm_length_ratio: float = Field(default=1.0, ge=0.80, le=1.25)
    leg_length_ratio: float = Field(default=1.0, ge=0.80, le=1.25)
    neck_length_ratio: float = Field(default=1.0, ge=0.75, le=1.35)
    shape_betas: list[float] = Field(default_factory=lambda: [0.0] * 10)
    pose_name: Literal["A-Pose", "T-Pose", "custom"] = "A-Pose"
    joint_angles: dict[str, list[float]] = Field(default_factory=dict)


class IdentityShapeParams(BaseModel):
    """Permanent facial identity shape coefficients (invariant across expressions/views)."""

    face_width: float = Field(default=0.0, ge=-2.5, le=2.5)
    face_height: float = Field(default=0.0, ge=-2.5, le=2.5)
    jaw_width: float = Field(default=0.0, ge=-2.5, le=2.5)
    chin_length: float = Field(default=0.0, ge=-2.5, le=2.5)
    cheekbone_width: float = Field(default=0.0, ge=-2.5, le=2.5)
    eye_spacing: float = Field(default=0.0, ge=-2.5, le=2.5)
    eye_size: float = Field(default=0.0, ge=-2.5, le=2.5)
    nose_length: float = Field(default=0.0, ge=-2.5, le=2.5)
    nose_width: float = Field(default=0.0, ge=-2.5, le=2.5)
    nose_bridge_height: float = Field(default=0.0, ge=-2.5, le=2.5)
    mouth_width: float = Field(default=0.0, ge=-2.5, le=2.5)
    lip_thickness: float = Field(default=0.0, ge=-2.5, le=2.5)


class ExpressionParams(BaseModel):
    """Transient facial expression coefficients (per-image, decoupled from identity)."""

    smile: float = Field(default=0.0, ge=-1.5, le=2.0)
    jaw_open: float = Field(default=0.0, ge=0.0, le=2.0)
    blink_left: float = Field(default=0.0, ge=0.0, le=1.5)
    blink_right: float = Field(default=0.0, ge=0.0, le=1.5)
    brow_raise: float = Field(default=-0.0, ge=-1.5, le=1.5)
    brow_furrow: float = Field(default=0.0, ge=0.0, le=1.5)
    mouth_pucker: float = Field(default=0.0, ge=0.0, le=1.5)
    cheek_squint: float = Field(default=0.0, ge=0.0, le=1.5)


class HeadPoseParams(BaseModel):
    """Per-image rigid 6-DoF head pose in radians and meters."""

    yaw: float = Field(default=0.0, ge=-1.6, le=1.6)
    pitch: float = Field(default=0.0, ge=-1.2, le=1.2)
    roll: float = Field(default=0.0, ge=-1.0, le=1.0)
    tx: float = 0.0
    ty: float = 0.0
    tz: float = 0.0


class FaceParameters(BaseModel):
    """Complete decoupled facial state: shared identity + per-view expression & head pose."""

    identity_shape: IdentityShapeParams = Field(default_factory=IdentityShapeParams)
    per_view_expression: dict[str, ExpressionParams] = Field(default_factory=dict)
    per_view_head_pose: dict[str, HeadPoseParams] = Field(default_factory=dict)


class LossWeights(BaseModel):
    """Weights for the 6-term multi-view joint optimization objective."""

    w1_landmark: float = 1.0
    w2_silhouette: float = 1.5
    w3_geometry: float = 0.25
    w4_identity: float = 0.8
    w5_texture: float = 0.4
    w6_regularization: float = 0.05


class LossBreakdown(BaseModel):
    """Computed scalar components of the 6-term objective."""

    l_landmark: float = 0.0
    l_silhouette: float = 0.0
    l_geometry: float = 0.0
    l_identity: float = 0.0
    l_texture: float = 0.0
    l_regularization: float = 0.0
    total_loss: float = 0.0
    details: dict[str, Any] = Field(default_factory=dict)


class StageResult(BaseModel):
    """Diagnostic record for one of the 7 optimization stages."""

    stage_index: int
    stage_name: str
    iterations: int
    initial_loss: float
    final_loss: float
    loss_breakdown: LossBreakdown
    elapsed_sec: float


class HoldoutViewMetrics(BaseModel):
    """Evaluation metrics on a single view (training or unseen hold-out)."""

    view_name: str
    is_holdout: bool
    silhouette_iou: float = Field(..., ge=0.0, le=1.0)
    boundary_p95_px: float = Field(..., ge=0.0)
    landmark_rmse_px: float = Field(..., ge=0.0)
    landmark_rmse_pct_height: float = Field(..., ge=0.0)
    photometric_l1: float = Field(default=0.0, ge=0.0)
    photometric_psnr: float = Field(default=0.0)


class HoldoutReport(BaseModel):
    """Mandatory hold-out view validation summary."""

    train_views: list[str]
    holdout_views: list[str]
    per_view_metrics: list[HoldoutViewMetrics]
    mean_holdout_iou: float
    mean_holdout_landmark_rmse_px: float
    mean_holdout_photometric_l1: float
    passed: bool
    warnings: list[str] = Field(default_factory=list)


class ReconstructionConfig(BaseModel):
    """Configuration for the end-to-end HRS pipeline."""

    run_id: str = "hrs_run_001"
    canonical_pose: Literal["A-Pose", "T-Pose"] = "A-Pose"
    projection_mode: Literal["auto", "pinhole", "orthographic"] = "auto"
    body_backend: Literal["native", "smplx"] = "native"
    face_backend: Literal["native", "flame", "deca"] = "native"
    allow_fallback_to_native: bool = True
    accept_noncommercial_models: bool = False
    commercial_use: bool = True
    holdout_view_names: list[str] = Field(default_factory=list)
    texture_resolution: int = Field(default=256, ge=64, le=4096)
    loss_weights: LossWeights = Field(default_factory=LossWeights)
    max_stage_iterations: int = Field(default=25, ge=2, le=500)


class HumanProfile(BaseModel):
    """Unified output profile (`human_profile.json`) produced by HRS."""

    profile_version: str = "1.0.0"
    run_id: str
    coordinate_system: str = "RIGHT_HANDED_Z_UP"
    canonical_pose: Literal["A-Pose", "T-Pose"] = "A-Pose"
    body_backend_used: str = "native_parametric_body"
    face_backend_used: str = "native_parametric_face"
    body: BodyParameters
    face: FaceParameters
    cameras: dict[str, CameraParameters] = Field(default_factory=dict)
    quality_reports: dict[str, ImageQualityReport] = Field(default_factory=dict)
    segmentation_reports: dict[str, SegmentationResult] = Field(default_factory=dict)
    multiview_consistency_score: float = Field(default=1.0, ge=0.0, le=1.0)
    stages: list[StageResult] = Field(default_factory=list)
    holdout_report: HoldoutReport | None = None
    artifacts: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
