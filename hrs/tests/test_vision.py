"""Tests for hrs/vision: quality, segmentation, region masks, keypoints, camera, consistency."""

from __future__ import annotations

import cv2
import numpy as np

from hrs.core.schemas import BodyParameters
from hrs.tests.conftest import render_synthetic_human_view
from hrs.vision import (
    assess_image_quality,
    compute_multiview_consistency,
    estimate_camera_parameters,
    extract_keypoints_2d,
    extract_region_masks,
    segment_human_foreground,
)


def test_image_quality_sharp_vs_blurry_and_overexposed() -> None:
    img, _, _, _ = render_synthetic_human_view(BodyParameters(), "front", "front")
    sharp_rep = assess_image_quality(img, view_name="front")
    assert sharp_rep.passed is True
    assert sharp_rep.laplacian_variance > 25.0
    assert sharp_rep.quality_score > 0.5

    blurry = cv2.GaussianBlur(img, (31, 31), 9.0)
    blurry_small = cv2.resize(blurry, (48, 48))
    bad_rep = assess_image_quality(blurry_small, view_name="bad")
    assert bad_rep.passed is False
    assert bad_rep.quality_score < sharp_rep.quality_score
    assert len(bad_rep.warnings) >= 1


def test_segmentation_alpha_and_bgr_grabcut_with_part_masks() -> None:
    params = BodyParameters(pose_name="A-Pose")
    bgra, gt_mask, _, _ = render_synthetic_human_view(params, "front_rgba", "front", with_alpha=True)
    alpha_mask, alpha_res = segment_human_foreground(bgra, view_name="front_rgba", method="auto")
    assert alpha_res.method_used == "alpha"
    inter = np.sum((alpha_mask > 0) & (gt_mask > 0))
    union = np.sum((alpha_mask > 0) | (gt_mask > 0))
    assert inter / max(1, union) > 0.95

    bgr, _, _, _ = render_synthetic_human_view(params, "front_bgr", "front", with_alpha=False)
    bgr_mask, bgr_res = segment_human_foreground(bgr, view_name="front_bgr", method="auto")
    assert bgr_res.method_used in {"grabcut", "adaptive_bg"}
    iou_bgr = np.sum((bgr_mask > 0) & (gt_mask > 0)) / max(1, np.sum((bgr_mask > 0) | (gt_mask > 0)))
    assert iou_bgr > 0.78

    kps = extract_keypoints_2d(bgr, bgr_mask, view_name="front_bgr", view_hint="front")
    regions = extract_region_masks(bgr, bgr_mask, keypoints=kps)
    assert np.sum(regions["face_mask"] > 0) > 20
    assert np.sum(regions["clothing_mask"] > 0) > 200


def test_keypoints_camera_and_multiview_consistency() -> None:
    params = BodyParameters(height_m=1.78, pose_name="A-Pose")
    img_f, mask_f, _, _ = render_synthetic_human_view(params, "front", "front")
    img_s, mask_s, _, _ = render_synthetic_human_view(params, "right", "right")

    kps_f = extract_keypoints_2d(img_f, mask_f, view_name="front", view_hint="front")
    kps_s = extract_keypoints_2d(img_s, mask_s, view_name="right", view_hint="right")
    for req in ("head_top", "neck", "pelvis", "left_shoulder", "right_shoulder", "feet_center"):
        assert req in kps_f.body_keypoints
    assert "nose_tip" in kps_f.face_keypoints
    assert "left_palm" in kps_f.hand_keypoints

    cam_f = estimate_camera_parameters(mask_f, keypoints=kps_f, view_name="front", view_hint="front")
    cam_s = estimate_camera_parameters(mask_s, keypoints=kps_s, view_name="right", view_hint="right")
    assert cam_f.azimuth_deg == 0.0
    assert cam_s.azimuth_deg == -90.0
    assert 1.5 < cam_f.distance < 8.0

    _, seg_f = segment_human_foreground(img_f, view_name="front", keypoints=kps_f)
    _, seg_s = segment_human_foreground(img_s, view_name="right", keypoints=kps_s)
    cons = compute_multiview_consistency([img_f, img_s], [mask_f, mask_s], [seg_f, seg_s], [kps_f, kps_s])
    assert cons["consistency_score"] > 0.60
