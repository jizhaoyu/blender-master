"""Human Reconstruction System (HRS) package.

Provides offline, license-compliant multi-view human vision analysis,
parametric body & decoupled facial reconstruction, 6-term 7-stage joint
optimization with hold-out view validation, texture baking, and Blender export.
"""

from __future__ import annotations

__version__ = "0.1.0"

from .core import (
    BodyParameters,
    CameraParameters,
    ExpressionParams,
    FaceParameters,
    HeadPoseParams,
    HoldoutReport,
    HumanProfile,
    IdentityShapeParams,
    ImageQualityReport,
    Keypoint2D,
    KeypointSet2D,
    LicenseGateError,
    LossBreakdown,
    PipelineCheckpointError,
    ReconstructionConfig,
    ReferenceAssetType,
    SegmentationResult,
    StageResult,
    ViewInput,
)

__all__ = [
    "__version__",
    "BodyParameters",
    "CameraParameters",
    "ExpressionParams",
    "FaceParameters",
    "HeadPoseParams",
    "HoldoutReport",
    "HumanProfile",
    "IdentityShapeParams",
    "ImageQualityReport",
    "Keypoint2D",
    "KeypointSet2D",
    "LicenseGateError",
    "LossBreakdown",
    "PipelineCheckpointError",
    "ReconstructionConfig",
    "ReferenceAssetType",
    "SegmentationResult",
    "StageResult",
    "ViewInput",
]
