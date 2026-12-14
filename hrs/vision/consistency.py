"""Multi-view consistency scoring across captured human views."""

from __future__ import annotations

from typing import Any, Sequence

import cv2
import numpy as np

from hrs.core.schemas import KeypointSet2D, SegmentationResult


def compute_multiview_consistency(
    images: Sequence[np.ndarray],
    fg_masks: Sequence[np.ndarray],
    seg_results: Sequence[SegmentationResult],
    keypoints_list: Sequence[KeypointSet2D],
) -> dict[str, Any]:
    """Compute cross-view stature, proportion, and appearance consistency score in [0, 1]."""
    n = len(images)
    if n < 2:
        return {
            "consistency_score": 1.0,
            "height_cv": 0.0,
            "head_ratio_cv": 0.0,
            "color_similarity": 1.0,
            "warnings": [],
        }

    rel_heights: list[float] = []
    head_ratios: list[float] = []
    histograms: list[np.ndarray] = []

    for img, mask, seg, kps in zip(images, fg_masks, seg_results, keypoints_list):
        _, _, _, bh = seg.bbox_xywh
        rel_h = float(bh) / float(max(1, seg.image_height))
        rel_heights.append(rel_h)

        if "head_top" in kps.body_keypoints and "neck" in kps.body_keypoints and "feet_center" in kps.body_keypoints:
            ht = kps.body_keypoints["head_top"].y
            nk = kps.body_keypoints["neck"].y
            ft = kps.body_keypoints["feet_center"].y
            span = max(1.0, abs(ft - ht))
            head_ratios.append(abs(nk - ht) / span)

        bgr = img[:, :, :3] if img.ndim == 3 and img.shape[2] >= 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], mask, [16, 16], [0, 180, 0, 256])
        cv2.normalize(hist, hist, alpha=1.0, norm_type=cv2.NORM_L1)
        histograms.append(hist.flatten())

    mean_h = max(1e-4, float(np.mean(rel_heights)))
    height_cv = float(np.std(rel_heights) / mean_h)

    if len(head_ratios) >= 2:
        mean_hr = max(1e-4, float(np.mean(head_ratios)))
        head_ratio_cv = float(np.std(head_ratios) / mean_hr)
    else:
        head_ratio_cv = 0.0

    # Mean pairwise cosine similarity of foreground HSV histograms
    sims: list[float] = []
    for i in range(len(histograms)):
        for j in range(i + 1, len(histograms)):
            hi = histograms[i]
            hj = histograms[j]
            denom = float(np.linalg.norm(hi) * np.linalg.norm(hj))
            sims.append(float(np.dot(hi, hj) / denom) if denom > 1e-8 else 1.0)
    color_sim = float(np.mean(sims)) if sims else 1.0

    warnings: list[str] = []
    if height_cv > 0.25:
        warnings.append(f"Normalized body height varies significantly across views (CV={height_cv:.3f}).")
    if head_ratio_cv > 0.25:
        warnings.append(f"Head-to-body ratio varies significantly across views (CV={head_ratio_cv:.3f}).")
    if color_sim < 0.55:
        warnings.append(f"Low cross-view foreground color consistency (similarity={color_sim:.3f}).")

    score = float(
        np.clip(
            0.40 * max(0.0, 1.0 - height_cv * 1.5)
            + 0.30 * max(0.0, 1.0 - head_ratio_cv * 1.5)
            + 0.30 * color_sim,
            0.0,
            1.0,
        )
    )
    return {
        "consistency_score": round(score, 4),
        "height_cv": round(height_cv, 4),
        "head_ratio_cv": round(head_ratio_cv, 4),
        "color_similarity": round(color_sim, 4),
        "warnings": warnings,
    }
