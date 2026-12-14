"""Offline human foreground segmentation and face/skin/hair/clothing region masks."""

from __future__ import annotations

from typing import Tuple

import cv2
import numpy as np

from hrs.core.schemas import KeypointSet2D, SegmentationResult


def _largest_component(mask: np.ndarray, min_rel_area: float = 0.08) -> np.ndarray:
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if num_labels <= 1:
        return mask
    areas = stats[1:, cv2.CC_STAT_AREA]
    max_area = float(np.max(areas)) if len(areas) else 0.0
    if max_area <= 0.0:
        return mask
    out = np.zeros_like(mask)
    for idx in range(1, num_labels):
        if stats[idx, cv2.CC_STAT_AREA] >= min_rel_area * max_area:
            out[labels == idx] = 255
    return out


def _adaptive_background_mask(bgr: np.ndarray) -> np.ndarray:
    """Segment foreground via border-ring color estimation in CIE Lab space."""
    h, w = bgr.shape[:2]
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)

    border_bw = max(2, min(h, w) // 25)
    top = lab[:border_bw, :, :].reshape(-1, 3)
    bottom = lab[h - border_bw :, :, :].reshape(-1, 3)
    left = lab[:, :border_bw, :].reshape(-1, 3)
    right = lab[:, w - border_bw :, :].reshape(-1, 3)
    border_pixels = np.vstack([top, bottom, left, right])

    bg_median = np.median(border_pixels, axis=0)
    mad = np.median(np.abs(border_pixels - bg_median), axis=0)
    scale = np.maximum(mad * 1.4826, 6.0)

    diff = (lab - bg_median.reshape(1, 1, 3)) / scale.reshape(1, 1, 3)
    dist = np.sqrt(np.sum(diff * diff, axis=2))

    # Adaptive threshold combining fixed statistical bound and Otsu on clipped distance
    dist_u8 = np.clip(dist * 12.0, 0, 255).astype(np.uint8)
    otsu_val, _ = cv2.threshold(dist_u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    thresh = max(2.6, float(otsu_val) / 12.0 * 0.75)

    mask = (dist > thresh).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    return _largest_component(mask)


def _grabcut_refine(bgr: np.ndarray, init_mask: np.ndarray) -> np.ndarray:
    """Refine foreground mask using OpenCV GrabCut initialized from adaptive mask."""
    h, w = bgr.shape[:2]
    fg_ratio = float(np.mean(init_mask > 0))
    if fg_ratio < 0.02 or fg_ratio > 0.96 or min(h, w) < 32:
        return init_mask

    gc_mask = np.full((h, w), cv2.GC_PR_BGD, dtype=np.uint8)
    eroded_fg = cv2.erode(init_mask, np.ones((5, 5), np.uint8), iterations=1)
    dilated_fg = cv2.dilate(init_mask, np.ones((7, 7), np.uint8), iterations=1)

    gc_mask[dilated_fg == 0] = cv2.GC_BGD
    gc_mask[init_mask > 0] = cv2.GC_PR_FGD
    gc_mask[eroded_fg > 0] = cv2.GC_FGD

    # Ensure both FG and BG pixels exist before calling GrabCut
    if not np.any(gc_mask == cv2.GC_FGD) or not np.any(gc_mask == cv2.GC_BGD):
        return init_mask

    bgd_model = np.zeros((1, 65), np.float64)
    fgd_model = np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(bgr, gc_mask, None, bgd_model, fgd_model, 3, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return init_mask

    refined = np.where((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    refined = _largest_component(refined)
    if np.mean(refined > 0) < 0.01:
        return init_mask
    return refined


def extract_region_masks(
    image: np.ndarray,
    fg_mask: np.ndarray,
    keypoints: KeypointSet2D | None = None,
) -> dict[str, np.ndarray]:
    """Extract `face_mask`, `skin_mask`, `hair_mask`, and `clothing_mask` within `fg_mask`."""
    h, w = fg_mask.shape[:2]
    bgr = image[:, :, :3] if image.ndim == 3 and image.shape[2] >= 3 else cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    fg_bool = fg_mask > 0

    ys, xs = np.where(fg_bool)
    if len(ys) == 0:
        empty = np.zeros((h, w), dtype=np.uint8)
        return {"face_mask": empty, "skin_mask": empty, "hair_mask": empty, "clothing_mask": empty}

    y0, y1 = int(ys.min()), int(ys.max())
    x0, x1 = int(xs.min()), int(xs.max())
    fg_h = max(1, y1 - y0 + 1)

    # Determine head band using keypoints if available, else anatomical top ~16%
    head_top_y = y0
    neck_y = y0 + int(0.16 * fg_h)
    head_cx = 0.5 * (x0 + x1)
    if keypoints and "head_top" in keypoints.body_keypoints:
        head_top_y = int(round(keypoints.body_keypoints["head_top"].y))
        head_cx = float(keypoints.body_keypoints["head_top"].x)
    if keypoints and "neck" in keypoints.body_keypoints:
        neck_y = int(round(keypoints.body_keypoints["neck"].y))
    neck_y = max(head_top_y + 4, min(y1, neck_y))

    # YCrCb skin likelihood
    ycrcb = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
    cr = ycrcb[:, :, 1]
    cb = ycrcb[:, :, 2]
    skin_ycrcb = (cr >= 131) & (cr <= 178) & (cb >= 74) & (cb <= 132)
    skin_bool = fg_bool & skin_ycrcb

    head_band = np.zeros((h, w), dtype=bool)
    head_half_w = max(8, int(0.16 * fg_h))
    hx0 = max(0, int(round(head_cx - head_half_w)))
    hx1 = min(w, int(round(head_cx + head_half_w)))
    head_band[max(0, head_top_y) : min(h, neck_y + 2), hx0:hx1] = True

    face_bool = head_band & skin_bool
    # Geometric fallback for stylized/clay/grayscale inputs where skin chroma isn't YCrCb human skin
    if int(np.sum(face_bool)) < max(12, int(0.05 * np.sum(head_band & fg_bool))):
        face_y0 = head_top_y + int(0.22 * max(4, neck_y - head_top_y))
        face_y1 = neck_y
        face_zone = np.zeros((h, w), dtype=bool)
        face_zone[face_y0:face_y1, hx0:hx1] = True
        face_bool = fg_bool & face_zone
        skin_bool = skin_bool | face_bool

    hair_top_y = max(0, head_top_y)
    hair_cut_y = head_top_y + int(0.45 * max(4, neck_y - head_top_y))
    hair_zone = np.zeros((h, w), dtype=bool)
    hair_zone[hair_top_y:hair_cut_y, hx0:hx1] = True
    hair_bool = fg_bool & hair_zone & (~face_bool)

    clothing_bool = fg_bool & (~skin_bool) & (~face_bool) & (~hair_bool)

    return {
        "face_mask": (face_bool.astype(np.uint8) * 255),
        "skin_mask": (skin_bool.astype(np.uint8) * 255),
        "hair_mask": (hair_bool.astype(np.uint8) * 255),
        "clothing_mask": (clothing_bool.astype(np.uint8) * 255),
    }


def segment_human_foreground(
    image: np.ndarray,
    view_name: str = "view",
    method: str = "auto",
    keypoints: KeypointSet2D | None = None,
) -> Tuple[np.ndarray, SegmentationResult]:
    """Segment human foreground from RGBA alpha or BGR image (GrabCut + adaptive background)."""
    arr = np.asarray(image)
    h, w = arr.shape[:2]

    has_meaningful_alpha = False
    if arr.ndim == 3 and arr.shape[2] == 4:
        alpha = arr[:, :, 3]
        if int(alpha.min()) < 245 and int(alpha.max()) > 10:
            has_meaningful_alpha = True

    bgr = arr[:, :, :3] if arr.ndim == 3 and arr.shape[2] >= 3 else cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    used_method = method

    if method == "alpha" or (method == "auto" and has_meaningful_alpha):
        if arr.ndim == 3 and arr.shape[2] == 4:
            fg_mask = np.where(arr[:, :, 3] >= 128, 255, 0).astype(np.uint8)
            fg_mask = _largest_component(fg_mask)
            used_method = "alpha"
        else:
            fg_mask = _adaptive_background_mask(bgr)
            used_method = "adaptive_bg"
    elif method == "adaptive_bg":
        fg_mask = _adaptive_background_mask(bgr)
        used_method = "adaptive_bg"
    else:
        init_mask = _adaptive_background_mask(bgr)
        fg_mask = _grabcut_refine(bgr, init_mask)
        used_method = "grabcut"

    ys, xs = np.where(fg_mask > 0)
    if len(ys) > 0:
        x0, x1 = int(xs.min()), int(xs.max())
        y0, y1 = int(ys.min()), int(ys.max())
        bbox = (x0, y0, int(x1 - x0 + 1), int(y1 - y0 + 1))
    else:
        bbox = (0, 0, 0, 0)

    regions = extract_region_masks(bgr, fg_mask, keypoints=keypoints)
    total_px = float(max(1, h * w))

    result = SegmentationResult(
        view_name=view_name,
        method_used=used_method,
        image_width=w,
        image_height=h,
        foreground_area_ratio=round(float(np.sum(fg_mask > 0)) / total_px, 4),
        bbox_xywh=bbox,
        face_area_ratio=round(float(np.sum(regions["face_mask"] > 0)) / total_px, 4),
        clothing_area_ratio=round(float(np.sum(regions["clothing_mask"] > 0)) / total_px, 4),
        skin_area_ratio=round(float(np.sum(regions["skin_mask"] > 0)) / total_px, 4),
    )
    return fg_mask, result
