"""Vision analysis subpackage for HRS."""

from __future__ import annotations

from .camera import estimate_camera_parameters, project_with_camera, render_mesh_silhouette
from .consistency import compute_multiview_consistency
from .keypoints import (
    HeuristicContourKeypointExtractor,
    KeypointExtractorPlugin,
    extract_keypoints_2d,
)
from .quality import assess_image_quality
from .segmentation import extract_region_masks, segment_human_foreground

__all__ = [
    "HeuristicContourKeypointExtractor",
    "KeypointExtractorPlugin",
    "assess_image_quality",
    "compute_multiview_consistency",
    "estimate_camera_parameters",
    "extract_keypoints_2d",
    "extract_region_masks",
    "project_with_camera",
    "render_mesh_silhouette",
    "segment_human_foreground",
]
