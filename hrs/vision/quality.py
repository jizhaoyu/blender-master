"""Objective image quality assessment for human reconstruction inputs."""

from __future__ import annotations

import cv2
import numpy as np

from hrs.core.schemas import ImageQualityReport


def _to_bgr_uint8(image: np.ndarray) -> np.ndarray:
    arr = np.asarray(image)
    if arr.dtype != np.uint8:
        if np.issubdtype(arr.dtype, np.floating) and arr.max() <= 1.0:
            arr = np.clip(arr * 255.0, 0.0, 255.0).astype(np.uint8)
        else:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
    if arr.ndim == 2:
        return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    if arr.shape[2] == 4:
        return arr[:, :, :3].copy()
    return arr[:, :, :3].copy()


def assess_image_quality(image: np.ndarray, view_name: str = "view") -> ImageQualityReport:
    """Evaluate resolution, sharpness (Laplacian variance), exposure, and clipping."""
    bgr = _to_bgr_uint8(image)
    height, width = int(bgr.shape[0]), int(bgr.shape[1])
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    mean_luma = float(np.mean(gray))
    luma_std = float(np.std(gray))
    dark_clip_ratio = float(np.mean(gray <= 5))
    bright_clip_ratio = float(np.mean(gray >= 250))
    p2, p98 = np.percentile(gray, [2.0, 98.0])
    dynamic_range = float(max(0.0, p98 - p2))

    warnings: list[str] = []
    min_dim = min(width, height)
    if min_dim < 128:
        warnings.append(f"Low resolution ({width}x{height}); minimum 128px recommended.")
    if lap_var < 20.0:
        warnings.append(f"Image appears blurry (Laplacian variance={lap_var:.2f} < 20.0).")
    if mean_luma < 30.0:
        warnings.append(f"Image appears underexposed (mean luma={mean_luma:.1f}).")
    elif mean_luma > 235.0:
        warnings.append(f"Image appears overexposed (mean luma={mean_luma:.1f}).")
    if dark_clip_ratio > 0.45:
        warnings.append(f"Excessive dark clipping ({dark_clip_ratio:.2%}).")
    if bright_clip_ratio > 0.45:
        warnings.append(f"Excessive bright clipping ({bright_clip_ratio:.2%}).")
    if dynamic_range < 25.0:
        warnings.append(f"Very low dynamic range ({dynamic_range:.1f}).")

    res_score = min(1.0, min_dim / 256.0)
    blur_score = min(1.0, lap_var / 100.0)
    exposure_penalty = abs(mean_luma - 127.5) / 127.5
    exposure_score = max(0.0, 1.0 - 0.6 * exposure_penalty - 0.4 * max(dark_clip_ratio, bright_clip_ratio))
    contrast_score = min(1.0, dynamic_range / 120.0)

    quality_score = float(
        np.clip(
            0.30 * res_score + 0.30 * blur_score + 0.25 * exposure_score + 0.15 * contrast_score,
            0.0,
            1.0,
        )
    )
    passed = min_dim >= 64 and lap_var >= 5.0 and dynamic_range >= 10.0

    return ImageQualityReport(
        view_name=view_name,
        width=width,
        height=height,
        laplacian_variance=round(lap_var, 4),
        mean_luma=round(mean_luma, 3),
        luma_std=round(luma_std, 3),
        dark_clip_ratio=round(dark_clip_ratio, 4),
        bright_clip_ratio=round(bright_clip_ratio, 4),
        dynamic_range=round(dynamic_range, 3),
        quality_score=round(quality_score, 4),
        passed=passed,
        warnings=warnings,
    )
