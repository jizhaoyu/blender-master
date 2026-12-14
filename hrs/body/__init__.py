"""Parametric body subpackage for HRS."""

from __future__ import annotations

from .fitter import BodyFitResult, BodyObservation, evaluate_body_fit, fit_body_multiview
from .parametric_model import (
    BONE_INDEX,
    BONE_ORDER,
    SKELETON_PARENTS,
    BodyMeshResult,
    NativeParametricBodyModel,
    normalize_to_canonical_pose,
)
from .smplx_adapter import SMPLXAdapter

__all__ = [
    "BONE_INDEX",
    "BONE_ORDER",
    "SKELETON_PARENTS",
    "BodyFitResult",
    "BodyMeshResult",
    "BodyObservation",
    "NativeParametricBodyModel",
    "SMPLXAdapter",
    "evaluate_body_fit",
    "fit_body_multiview",
    "normalize_to_canonical_pose",
]
