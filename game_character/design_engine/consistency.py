"""Real OpenCV/NumPy cross-view turnaround consistency checker."""

from __future__ import annotations

from pathlib import Path
from typing import Mapping

import cv2
import numpy as np

from .types import (
    ConsistencyReport,
    ConsistencyStatus,
    ConsistencyThresholds,
    TurnaroundView,
    ViewPairComparison,
    ViewSilhouetteStats,
)


def _load_image_bgra(source: Path | str | np.ndarray) -> np.ndarray:
    """Load an image via Unicode-safe buffer IO or validate an existing NumPy array."""
    if isinstance(source, np.ndarray):
        arr = source
    else:
        path = Path(source)
        if not path.is_file():
            raise FileNotFoundError(f"Turnaround view image not found: {path}")
        raw = np.fromfile(str(path), dtype=np.uint8)
        arr = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
        if arr is None:
            raise ValueError(f"Failed to decode image file: {path}")

    if arr.ndim == 2:
        return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGRA)
    if arr.shape[2] == 3:
        return cv2.cvtColor(arr, cv2.COLOR_BGR2BGRA)
    if arr.shape[2] == 4:
        return arr.copy()
    raise ValueError(f"Unsupported channel count {arr.shape[2]} in image")


def extract_foreground_mask(bgra: np.ndarray) -> np.ndarray:
    """Segment character foreground silhouette mask (uint8 0/255) from studio background."""
    h, w = bgra.shape[:2]
    alpha = bgra[:, :, 3]
    if int(alpha.min()) < 250 and int(alpha.max()) > 16:
        mask = np.where(alpha > 16, 255, 0).astype(np.uint8)
    else:
        bgr = bgra[:, :, :3]
        margin = max(2, min(8, min(h, w) // 20))
        border_pixels = np.concatenate(
            [
                bgr[:margin, :, :].reshape(-1, 3),
                bgr[-margin:, :, :].reshape(-1, 3),
                bgr[:, :margin, :].reshape(-1, 3),
                bgr[:, -margin:, :].reshape(-1, 3),
            ],
            axis=0,
        )
        bg_bgr = np.median(border_pixels, axis=0).astype(np.float32)
        border_diff = np.linalg.norm(border_pixels.astype(np.float32) - bg_bgr[None, :], axis=1)
        border_mad = float(np.median(border_diff))
        diff = np.linalg.norm(bgr.astype(np.float32) - bg_bgr[None, None, :], axis=2)
        thresh = min(35.0, max(12.0, border_mad * 3.0 + 10.0))
        mask = np.where(diff > thresh, 255, 0).astype(np.uint8)

    kernel_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    kernel_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel_open)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel_close)

    # Filter tiny isolated artifacts (< 0.05% of image area)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    min_area = max(16, int(0.0005 * h * w))
    cleaned = np.zeros_like(mask)
    for label_idx in range(1, num_labels):
        if int(stats[label_idx, cv2.CC_STAT_AREA]) >= min_area:
            cleaned[labels == label_idx] = 255
    return cleaned


def _compute_color_descriptors(
    bgr: np.ndarray, mask: np.ndarray
) -> tuple[np.ndarray, np.ndarray | None, tuple[float, float, float], list[tuple[int, int, int]]]:
    """Compute foreground LAB histogram, HS histogram (when saturated), mean LAB, and dominant RGB."""
    fg_mask = mask > 0
    if not np.any(fg_mask):
        empty_lab = np.zeros((8, 8, 8), dtype=np.float32)
        return empty_lab, None, (0.0, 0.0, 0.0), []

    fg_bgr = bgr[fg_mask]
    fg_lab_img = cv2.cvtColor(fg_bgr.reshape(-1, 1, 3), cv2.COLOR_BGR2LAB)
    fg_lab = fg_lab_img.reshape(-1, 3)
    mean_lab = (
        float(fg_lab[:, 0].mean()),
        float(fg_lab[:, 1].mean()),
        float(fg_lab[:, 2].mean()),
    )

    lab_hist = cv2.calcHist(
        [fg_lab_img], [0, 1, 2], None, [8, 8, 8], [0, 256, 0, 256, 0, 256]
    ).astype(np.float32)
    lab_hist /= max(float(lab_hist.sum()), 1e-6)

    fg_hsv_img = cv2.cvtColor(fg_bgr.reshape(-1, 1, 3), cv2.COLOR_BGR2HSV)
    fg_hsv = fg_hsv_img.reshape(-1, 3)
    sat_mask = fg_hsv[:, 1] >= 25
    hs_hist: np.ndarray | None = None
    if float(np.mean(sat_mask)) >= 0.05:
        sat_hsv = fg_hsv[sat_mask].reshape(-1, 1, 3)
        hs_hist = cv2.calcHist(
            [sat_hsv], [0, 1], None, [18, 8], [0, 180, 0, 256]
        ).astype(np.float32)
        hs_hist /= max(float(hs_hist.sum()), 1e-6)

    # Deterministic k-means dominant colors (up to 3 clusters)
    sample_count = min(len(fg_bgr), 3000)
    step = max(1, len(fg_bgr) // sample_count)
    samples_rgb = fg_bgr[::step, ::-1].astype(np.float32)
    k = min(3, len(samples_rgb))
    dominant_rgb: list[tuple[int, int, int]] = []
    if k >= 1:
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 15, 1.0)
        _, labels, centers = cv2.kmeans(
            samples_rgb, k, None, criteria, 3, cv2.KMEANS_PP_CENTERS
        )
        counts = np.bincount(labels.flatten(), minlength=k)
        order = np.argsort(-counts)
        for idx in order:
            c = centers[idx]
            dominant_rgb.append((int(round(c[0])), int(round(c[1])), int(round(c[2]))))

    return lab_hist, hs_hist, mean_lab, dominant_rgb


def _estimate_head_ratio(mask: np.ndarray, y_min: int, y_max: int) -> float:
    """Estimate head-to-total-height ratio via horizontal neck constriction landmark."""
    span_h = max(1, y_max - y_min)
    row_widths = np.count_nonzero(mask[y_min:y_max, :], axis=1).astype(np.float32)
    win = max(3, (span_h // 90) | 1)
    kernel = np.ones(win, dtype=np.float32) / float(win)
    smoothed = np.convolve(row_widths, kernel, mode="same")

    lo = max(1, int(span_h * 0.06))
    hi = min(span_h - 1, int(span_h * 0.24))
    if hi <= lo + 2:
        return 0.13
    neck_rel = lo + int(np.argmin(smoothed[lo:hi]))
    return float(neck_rel / span_h)


def analyze_view_silhouette(
    view_name: str, source: Path | str | np.ndarray
) -> tuple[ViewSilhouetteStats, np.ndarray, np.ndarray | None]:
    """Compute silhouette, proportion, and color metrics for one turnaround view."""
    bgra = _load_image_bgra(source)
    h, w = bgra.shape[:2]
    mask = extract_foreground_mask(bgra)
    ys, xs = np.where(mask > 0)

    if len(ys) == 0:
        stats = ViewSilhouetteStats(
            view=view_name,
            image_width=w,
            image_height=h,
            foreground_occupancy=0.0,
            norm_y_top=0.0,
            norm_y_bottom=0.0,
            norm_height=0.0,
            norm_width=0.0,
            aspect_ratio=0.0,
            y_center_of_mass=0.5,
            head_height_ratio=0.0,
            head_pixel_fraction=0.0,
            torso_pixel_fraction=0.0,
            lower_pixel_fraction=0.0,
            mean_lab=(0.0, 0.0, 0.0),
            dominant_rgb=[],
        )
        return stats, np.zeros((8, 8, 8), dtype=np.float32), None

    y_min = int(ys.min())
    y_max = int(ys.max()) + 1
    x_min = int(xs.min())
    x_max = int(xs.max()) + 1
    span_h = max(1, y_max - y_min)
    span_w = max(1, x_max - x_min)

    t = (ys.astype(np.float32) - float(y_min)) / float(span_h)
    head_frac = float(np.mean(t < 0.15))
    torso_frac = float(np.mean((t >= 0.15) & (t < 0.50)))
    lower_frac = float(np.mean(t >= 0.50))

    lab_hist, hs_hist, mean_lab, dominant_rgb = _compute_color_descriptors(
        bgra[:, :, :3], mask
    )

    stats = ViewSilhouetteStats(
        view=view_name,
        image_width=w,
        image_height=h,
        foreground_occupancy=float(len(ys)) / float(h * w),
        norm_y_top=float(y_min) / float(h),
        norm_y_bottom=float(y_max) / float(h),
        norm_height=float(span_h) / float(h),
        norm_width=float(span_w) / float(w),
        aspect_ratio=float(span_w) / float(span_h),
        y_center_of_mass=float((ys.mean() - y_min) / float(span_h)),
        head_height_ratio=_estimate_head_ratio(mask, y_min, y_max),
        head_pixel_fraction=head_frac,
        torso_pixel_fraction=torso_frac,
        lower_pixel_fraction=lower_frac,
        mean_lab=mean_lab,
        dominant_rgb=dominant_rgb,
    )
    return stats, lab_hist, hs_hist


def _compute_palette_similarity(
    lab_a: np.ndarray,
    hs_a: np.ndarray | None,
    mean_lab_a: tuple[float, float, float],
    lab_b: np.ndarray,
    hs_b: np.ndarray | None,
    mean_lab_b: tuple[float, float, float],
) -> float:
    """Compute color palette coherence in [0, 1] combining LAB histogram, HS, and mean LAB."""
    bhat_lab = float(cv2.compareHist(lab_a, lab_b, cv2.HISTCMP_BHATTACHARYYA))
    sim_lab = max(0.0, min(1.0, 1.0 - bhat_lab))

    mean_dist = float(
        np.linalg.norm(np.array(mean_lab_a, dtype=np.float32) - np.array(mean_lab_b, dtype=np.float32))
    )
    sim_mean = max(0.0, min(1.0, 1.0 - mean_dist / 95.0))

    if hs_a is not None and hs_b is not None:
        bhat_hs = float(cv2.compareHist(hs_a, hs_b, cv2.HISTCMP_BHATTACHARYYA))
        sim_hs = max(0.0, min(1.0, 1.0 - bhat_hs))
        return float(0.45 * sim_lab + 0.35 * sim_hs + 0.20 * sim_mean)

    return float(0.65 * sim_lab + 0.35 * sim_mean)


def _clamp_score(value: float) -> float:
    return float(max(0.0, min(1.0, value)))


def check_turnaround_consistency(
    views: Mapping[TurnaroundView | str, Path | str | np.ndarray],
    thresholds: ConsistencyThresholds | None = None,
) -> ConsistencyReport:
    """Evaluate quantitative cross-view consistency across Front, Side, and Back turnaround views."""
    cfg = thresholds or ConsistencyThresholds()
    normalized: dict[str, Path | str | np.ndarray] = {
        (k.value if isinstance(k, TurnaroundView) else str(k).lower()): v
        for k, v in views.items()
    }

    required = ("front", "side", "back")
    missing = [name for name in required if name not in normalized]
    if missing:
        raise ValueError(
            f"check_turnaround_consistency requires Front/Side/Back views; missing: {missing}"
        )

    per_view_stats: dict[str, ViewSilhouetteStats] = {}
    lab_hists: dict[str, np.ndarray] = {}
    hs_hists: dict[str, np.ndarray | None] = {}

    for name in required:
        stats, lab_h, hs_h = analyze_view_silhouette(name, normalized[name])
        per_view_stats[name] = stats
        lab_hists[name] = lab_h
        hs_hists[name] = hs_h

    warnings: list[str] = []
    failures: list[str] = []

    # Check individual view foreground occupancy sanity
    for name in required:
        occ = per_view_stats[name].foreground_occupancy
        if occ < cfg.min_foreground_occupancy:
            failures.append(
                f"View {name!r} foreground occupancy {occ:.4f} < minimum {cfg.min_foreground_occupancy:.4f}"
            )
        elif occ > cfg.max_foreground_occupancy:
            failures.append(
                f"View {name!r} foreground occupancy {occ:.4f} > maximum {cfg.max_foreground_occupancy:.4f}"
            )

    pairs = [("front", "side"), ("front", "back"), ("side", "back")]
    comparisons: list[ViewPairComparison] = []
    for a_name, b_name in pairs:
        a = per_view_stats[a_name]
        b = per_view_stats[b_name]
        band_delta = (
            abs(a.head_pixel_fraction - b.head_pixel_fraction)
            + abs(a.torso_pixel_fraction - b.torso_pixel_fraction)
            + abs(a.lower_pixel_fraction - b.lower_pixel_fraction)
        )
        occ_ratio = min(a.foreground_occupancy, b.foreground_occupancy) / max(
            a.foreground_occupancy, b.foreground_occupancy, 1e-6
        )
        color_sim = _compute_palette_similarity(
            lab_hists[a_name],
            hs_hists[a_name],
            a.mean_lab,
            lab_hists[b_name],
            hs_hists[b_name],
            b.mean_lab,
        )
        comparisons.append(
            ViewPairComparison(
                view_a=a_name,
                view_b=b_name,
                top_delta=abs(a.norm_y_top - b.norm_y_top),
                bottom_delta=abs(a.norm_y_bottom - b.norm_y_bottom),
                height_delta=abs(a.norm_height - b.norm_height),
                y_com_delta=abs(a.y_center_of_mass - b.y_center_of_mass),
                head_ratio_delta=abs(a.head_height_ratio - b.head_height_ratio),
                band_l1_delta=band_delta,
                occupancy_ratio=occ_ratio,
                color_similarity=color_sim,
            )
        )

    max_top_delta = max(c.top_delta for c in comparisons)
    max_bottom_delta = max(c.bottom_delta for c in comparisons)
    max_height_delta = max(c.height_delta for c in comparisons)
    max_y_com_delta = max(c.y_com_delta for c in comparisons)
    max_head_ratio_delta = max(c.head_ratio_delta for c in comparisons)

    front_back_comp = next(c for c in comparisons if {c.view_a, c.view_b} == {"front", "back"})
    front_back_band_delta = front_back_comp.band_l1_delta
    front_back_occupancy_ratio = front_back_comp.occupancy_ratio

    front_occ = per_view_stats["front"].foreground_occupancy
    side_occ = per_view_stats["side"].foreground_occupancy
    side_to_front_occupancy_ratio = side_occ / max(front_occ, 1e-6)
    min_pair_color_similarity = min(c.color_similarity for c in comparisons)

    # Height alignment checks
    if max_top_delta > cfg.fail_top_delta:
        failures.append(f"Head crown alignment mismatch: max_top_delta={max_top_delta:.4f} > {cfg.fail_top_delta:.4f}")
    elif max_top_delta > cfg.warn_top_delta:
        warnings.append(f"Head crown alignment drift: max_top_delta={max_top_delta:.4f} > {cfg.warn_top_delta:.4f}")

    if max_bottom_delta > cfg.fail_bottom_delta:
        failures.append(f"Foot sole alignment mismatch: max_bottom_delta={max_bottom_delta:.4f} > {cfg.fail_bottom_delta:.4f}")
    elif max_bottom_delta > cfg.warn_bottom_delta:
        warnings.append(f"Foot sole alignment drift: max_bottom_delta={max_bottom_delta:.4f} > {cfg.warn_bottom_delta:.4f}")

    if max_height_delta > cfg.fail_height_delta:
        failures.append(f"Character total height mismatch: max_height_delta={max_height_delta:.4f} > {cfg.fail_height_delta:.4f}")
    elif max_height_delta > cfg.warn_height_delta:
        warnings.append(f"Character total height drift: max_height_delta={max_height_delta:.4f} > {cfg.warn_height_delta:.4f}")

    # Proportion checks
    if max_y_com_delta > cfg.fail_y_com_delta:
        failures.append(f"Torso/limb vertical mass mismatch: max_y_com_delta={max_y_com_delta:.4f} > {cfg.fail_y_com_delta:.4f}")
    elif max_y_com_delta > cfg.warn_y_com_delta:
        warnings.append(f"Torso/limb vertical mass drift: max_y_com_delta={max_y_com_delta:.4f} > {cfg.warn_y_com_delta:.4f}")

    if max_head_ratio_delta > cfg.fail_head_ratio_delta:
        failures.append(f"Head-to-body proportion mismatch: max_head_ratio_delta={max_head_ratio_delta:.4f} > {cfg.fail_head_ratio_delta:.4f}")
    elif max_head_ratio_delta > cfg.warn_head_ratio_delta:
        warnings.append(f"Head-to-body proportion drift: max_head_ratio_delta={max_head_ratio_delta:.4f} > {cfg.warn_head_ratio_delta:.4f}")

    if front_back_band_delta > cfg.fail_front_back_band_delta:
        failures.append(
            f"Front/Back band proportion mismatch: front_back_band_delta={front_back_band_delta:.4f} > {cfg.fail_front_back_band_delta:.4f}"
        )
    elif front_back_band_delta > cfg.warn_front_back_band_delta:
        warnings.append(
            f"Front/Back band proportion drift: front_back_band_delta={front_back_band_delta:.4f} > {cfg.warn_front_back_band_delta:.4f}"
        )

    # Occupancy checks
    if front_back_occupancy_ratio < cfg.min_front_back_occupancy_ratio:
        failures.append(
            f"Front/Back occupancy ratio too low: {front_back_occupancy_ratio:.4f} < {cfg.min_front_back_occupancy_ratio:.4f}"
        )
    if (
        side_to_front_occupancy_ratio < cfg.min_side_to_front_occupancy_ratio
        or side_to_front_occupancy_ratio > cfg.max_side_to_front_occupancy_ratio
    ):
        failures.append(
            f"Side/Front occupancy ratio out of humanoid range: {side_to_front_occupancy_ratio:.4f} "
            f"not in [{cfg.min_side_to_front_occupancy_ratio:.2f}, {cfg.max_side_to_front_occupancy_ratio:.2f}]"
        )

    # Color coherence checks
    if min_pair_color_similarity < cfg.fail_color_similarity:
        failures.append(
            f"Color palette coherence failure: min_pair_color_similarity={min_pair_color_similarity:.4f} < {cfg.fail_color_similarity:.4f}"
        )
    elif min_pair_color_similarity < cfg.warn_color_similarity:
        warnings.append(
            f"Color palette drift: min_pair_color_similarity={min_pair_color_similarity:.4f} < {cfg.warn_color_similarity:.4f}"
        )

    height_score = _clamp_score(
        1.0
        - (max_top_delta / (cfg.fail_top_delta * 2.0)) * 0.34
        - (max_bottom_delta / (cfg.fail_bottom_delta * 2.0)) * 0.33
        - (max_height_delta / (cfg.fail_height_delta * 2.0)) * 0.33
    )
    proportion_score = _clamp_score(
        1.0
        - (max_y_com_delta / (cfg.fail_y_com_delta * 2.0)) * 0.35
        - (max_head_ratio_delta / (cfg.fail_head_ratio_delta * 2.0)) * 0.30
        - (front_back_band_delta / (cfg.fail_front_back_band_delta * 2.0)) * 0.35
    )
    occ_penalty = 0.0
    if front_back_occupancy_ratio < 0.90:
        occ_penalty += (0.90 - front_back_occupancy_ratio) * 1.2
    if side_to_front_occupancy_ratio < cfg.min_side_to_front_occupancy_ratio:
        occ_penalty += (cfg.min_side_to_front_occupancy_ratio - side_to_front_occupancy_ratio) * 2.0
    elif side_to_front_occupancy_ratio > cfg.max_side_to_front_occupancy_ratio:
        occ_penalty += (side_to_front_occupancy_ratio - cfg.max_side_to_front_occupancy_ratio) * 1.2
    for name in required:
        occ = per_view_stats[name].foreground_occupancy
        if occ < cfg.min_foreground_occupancy or occ > cfg.max_foreground_occupancy:
            occ_penalty += 0.5
    occupancy_score = _clamp_score(1.0 - occ_penalty)

    color_score = _clamp_score(sum(c.color_similarity for c in comparisons) / len(comparisons))

    overall_score = _clamp_score(
        0.30 * height_score
        + 0.25 * proportion_score
        + 0.20 * occupancy_score
        + 0.25 * color_score
    )

    if failures:
        status = ConsistencyStatus.FAIL
    elif warnings:
        status = ConsistencyStatus.WARN
    else:
        status = ConsistencyStatus.PASS

    return ConsistencyReport(
        status=status,
        passed=status != ConsistencyStatus.FAIL,
        overall_score=overall_score,
        vertical_height_alignment_score=height_score,
        proportion_consistency_score=proportion_score,
        foreground_occupancy_score=occupancy_score,
        color_palette_coherence_score=color_score,
        max_top_delta=max_top_delta,
        max_bottom_delta=max_bottom_delta,
        max_height_delta=max_height_delta,
        max_head_ratio_delta=max_head_ratio_delta,
        max_y_com_delta=max_y_com_delta,
        front_back_band_delta=front_back_band_delta,
        front_back_occupancy_ratio=front_back_occupancy_ratio,
        side_to_front_occupancy_ratio=side_to_front_occupancy_ratio,
        min_pair_color_similarity=min_pair_color_similarity,
        per_view_stats=per_view_stats,
        pairwise_comparisons=comparisons,
        warnings=warnings,
        failures=failures,
    )
