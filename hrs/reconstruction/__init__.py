"""Multi-view joint reconstruction optimization subpackage for HRS."""

from __future__ import annotations

from .losses import ViewBundle, build_view_bundle, compute_joint_loss
from .optimizer import STAGE_SCHEDULE, JointOptimizationResult, MultiViewJointOptimizer

__all__ = [
    "STAGE_SCHEDULE",
    "JointOptimizationResult",
    "MultiViewJointOptimizer",
    "ViewBundle",
    "build_view_bundle",
    "compute_joint_loss",
]
