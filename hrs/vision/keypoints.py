"""2D body, face, and hand keypoint extraction (heuristic anatomical baseline + plugin interface)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

import cv2
import numpy as np

from hrs.core.schemas import Keypoint2D, KeypointSet2D
from hrs.models.license_gate import LicenseGate


@runtime_checkable
class KeypointExtractorPlugin(Protocol):
    """Plugin interface for optional 2D keypoint extraction backends (e.g., MediaPipe/ONNX)."""

    name: str
    model_id: str

    def extract(
        self,
        image: np.ndarray,
        fg_mask: np.ndarray,
        view_name: str = "view",
        view_hint: str = "front",
    ) -> KeypointSet2D:
        """Extract 2D body, face, and hand keypoints."""


class HeuristicContourKeypointExtractor:
    """Offline anatomical & contour-scanline 2D keypoint baseline (no external weights)."""

    name: str = "heuristic_contour"
    model_id: str = "opencv_heuristic_vision"

    def _row_stats(self, mask: np.ndarray, y: int) -> tuple[float, float, float] | None:
        h = mask.shape[0]
        yy = max(0, min(h - 1, int(y)))
        cols = np.where(mask[yy] > 0)[0]
        if len(cols) == 0:
            return None
        return float(cols.min()), float(cols.max()), float(np.median(cols))

    def _band_stats(self, mask: np.ndarray, y_start: int, y_end: int) -> tuple[float, float, float]:
        h, w = mask.shape[:2]
        ys0 = max(0, min(h - 1, y_start))
        ys1 = max(ys0 + 1, min(h, y_end))
        sub = mask[ys0:ys1]
        _, xs = np.where(sub > 0)
        if len(xs) == 0:
            return 0.5 * w, 0.5 * w, 0.5 * w
        return float(np.percentile(xs, 3)), float(np.percentile(xs, 97)), float(np.median(xs))

    def extract(
        self,
        image: np.ndarray,
        fg_mask: np.ndarray,
        view_name: str = "view",
        view_hint: str = "front",
    ) -> KeypointSet2D:
        h, w = fg_mask.shape[:2]
        ys, xs = np.where(fg_mask > 0)
        if len(ys) == 0:
            return KeypointSet2D(view_name=view_name, backend=self.name)

        y_top = int(ys.min())
        y_bot = int(ys.max())
        fg_h = max(10, y_bot - y_top + 1)
        hint = view_hint.lower()

        def y_at(frac: float) -> float:
            return float(y_top + frac * fg_h)

        # Head top & feet center
        top_band = self._band_stats(fg_mask, y_top, y_top + max(2, int(0.03 * fg_h)))
        bot_band = self._band_stats(fg_mask, y_bot - max(2, int(0.03 * fg_h)), y_bot + 1)
        head_cx = top_band[2]
        feet_cx = bot_band[2]

        # Locate neck constriction in [0.10, 0.18]
        best_neck_y = y_at(0.145)
        min_w = float("inf")
        neck_cx = head_cx
        for frac in np.linspace(0.105, 0.18, 12):
            yy = int(round(y_at(float(frac))))
            st = self._row_stats(fg_mask, yy)
            if st is not None:
                row_w = st[1] - st[0]
                if row_w < min_w:
                    min_w = row_w
                    best_neck_y = float(yy)
                    neck_cx = st[2]

        # Torso centerline & shoulder span in [0.18, 0.25]
        sh_y = y_at(0.205)
        sh_band = self._band_stats(fg_mask, int(y_at(0.18)), int(y_at(0.24)))
        torso_band = self._band_stats(fg_mask, int(y_at(0.26)), int(y_at(0.42)))
        pelvis_y = y_at(0.50)
        pelvis_band = self._band_stats(fg_mask, int(y_at(0.46)), int(y_at(0.54)))

        is_profile = hint in {"left", "right"}
        body_kps: dict[str, Keypoint2D] = {
            "head_top": Keypoint2D(name="head_top", x=head_cx, y=float(y_top), confidence=0.95),
            "neck": Keypoint2D(name="neck", x=neck_cx, y=best_neck_y, confidence=0.9),
            "pelvis": Keypoint2D(name="pelvis", x=pelvis_band[2], y=pelvis_y, confidence=0.9),
            "feet_center": Keypoint2D(name="feet_center", x=feet_cx, y=float(y_bot), confidence=0.95),
        }

        if is_profile:
            cx_mid = pelvis_band[2]
            body_kps["left_shoulder"] = Keypoint2D(name="left_shoulder", x=sh_band[2], y=sh_y, confidence=0.65)
            body_kps["right_shoulder"] = Keypoint2D(name="right_shoulder", x=sh_band[2], y=sh_y, confidence=0.65)
            body_kps["left_hip"] = Keypoint2D(name="left_hip", x=cx_mid, y=pelvis_y, confidence=0.65)
            body_kps["right_hip"] = Keypoint2D(name="right_hip", x=cx_mid, y=pelvis_y, confidence=0.65)
            knee_band = self._band_stats(fg_mask, int(y_at(0.71)), int(y_at(0.75)))
            ankle_band = self._band_stats(fg_mask, int(y_at(0.91)), int(y_at(0.95)))
            body_kps["left_knee"] = Keypoint2D(name="left_knee", x=knee_band[2], y=y_at(0.73), confidence=0.65)
            body_kps["right_knee"] = Keypoint2D(name="right_knee", x=knee_band[2], y=y_at(0.73), confidence=0.65)
            body_kps["left_ankle"] = Keypoint2D(name="left_ankle", x=ankle_band[2], y=y_at(0.93), confidence=0.65)
            body_kps["right_ankle"] = Keypoint2D(name="right_ankle", x=ankle_band[2], y=y_at(0.93), confidence=0.65)
            body_kps["left_elbow"] = Keypoint2D(name="left_elbow", x=torso_band[2], y=y_at(0.35), confidence=0.55)
            body_kps["right_elbow"] = Keypoint2D(name="right_elbow", x=torso_band[2], y=y_at(0.35), confidence=0.55)
            body_kps["left_wrist"] = Keypoint2D(name="left_wrist", x=pelvis_band[2], y=y_at(0.49), confidence=0.55)
            body_kps["right_wrist"] = Keypoint2D(name="right_wrist", x=pelvis_band[2], y=y_at(0.49), confidence=0.55)
        else:
            # In front view: viewer's left (min x) is character's RIGHT (+X is character left)
            # In back view: viewer's left (min x) is character's LEFT
            flip_lr = hint == "back"
            sh_min_x, sh_max_x, sh_cx = sh_band
            half_sh = max(0.06 * fg_h, 0.35 * (sh_max_x - sh_min_x))
            viewer_right_sh_x = sh_cx + half_sh
            viewer_left_sh_x = sh_cx - half_sh

            l_sh_x = viewer_left_sh_x if flip_lr else viewer_right_sh_x
            r_sh_x = viewer_right_sh_x if flip_lr else viewer_left_sh_x
            body_kps["left_shoulder"] = Keypoint2D(name="left_shoulder", x=l_sh_x, y=sh_y, confidence=0.85)
            body_kps["right_shoulder"] = Keypoint2D(name="right_shoulder", x=r_sh_x, y=sh_y, confidence=0.85)

            # Arms: scan outer foreground columns at elbow (~0.34) and wrist (~0.47)
            elb_y = y_at(0.34)
            wri_y = y_at(0.47)
            elb_band = self._band_stats(fg_mask, int(y_at(0.31)), int(y_at(0.37)))
            wri_band = self._band_stats(fg_mask, int(y_at(0.44)), int(y_at(0.50)))

            # Check if A-pose / T-pose arms extend wider than pelvis
            viewer_right_elb = max(viewer_right_sh_x, elb_band[1] - 0.015 * fg_h)
            viewer_left_elb = min(viewer_left_sh_x, elb_band[0] + 0.015 * fg_h)
            viewer_right_wri = max(viewer_right_sh_x, wri_band[1] - 0.01 * fg_h)
            viewer_left_wri = min(viewer_left_sh_x, wri_band[0] + 0.01 * fg_h)

            # For T-pose, arms are raised near shoulder level (y ~ 0.21..0.25)
            if (sh_max_x - sh_min_x) > 0.45 * fg_h:
                elb_y = y_at(0.215)
                wri_y = y_at(0.22)
                viewer_right_elb = sh_cx + 0.62 * (sh_max_x - sh_cx)
                viewer_left_elb = sh_cx - 0.62 * (sh_cx - sh_min_x)
                viewer_right_wri = sh_max_x - 0.04 * fg_h
                viewer_left_wri = sh_min_x + 0.04 * fg_h

            body_kps["left_elbow"] = Keypoint2D(
                name="left_elbow",
                x=viewer_left_elb if flip_lr else viewer_right_elb,
                y=elb_y,
                confidence=0.8,
            )
            body_kps["right_elbow"] = Keypoint2D(
                name="right_elbow",
                x=viewer_right_elb if flip_lr else viewer_left_elb,
                y=elb_y,
                confidence=0.8,
            )
            body_kps["left_wrist"] = Keypoint2D(
                name="left_wrist",
                x=viewer_left_wri if flip_lr else viewer_right_wri,
                y=wri_y,
                confidence=0.78,
            )
            body_kps["right_wrist"] = Keypoint2D(
                name="right_wrist",
                x=viewer_right_wri if flip_lr else viewer_left_wri,
                y=wri_y,
                confidence=0.78,
            )

            # Hips, knees, ankles
            hip_half = max(0.045 * fg_h, 0.28 * (pelvis_band[1] - pelvis_band[0]))
            vr_hip = pelvis_band[2] + hip_half
            vl_hip = pelvis_band[2] - hip_half
            body_kps["left_hip"] = Keypoint2D(name="left_hip", x=vl_hip if flip_lr else vr_hip, y=pelvis_y, confidence=0.85)
            body_kps["right_hip"] = Keypoint2D(name="right_hip", x=vr_hip if flip_lr else vl_hip, y=pelvis_y, confidence=0.85)

            # Split left/right legs at pelvis centerline
            mid_x = int(round(pelvis_band[2]))
            for part_name, frac, conf in [("knee", 0.73, 0.82), ("ankle", 0.93, 0.82)]:
                yy0 = int(y_at(frac - 0.02))
                yy1 = int(y_at(frac + 0.02))
                sub = fg_mask[max(0, yy0) : min(h, yy1 + 1)]
                _, l_cols = np.where(sub[:, :mid_x] > 0)
                _, r_cols = np.where(sub[:, mid_x:] > 0)
                vl_x = float(np.median(l_cols)) if len(l_cols) else vl_hip
                vr_x = float(mid_x + np.median(r_cols)) if len(r_cols) else vr_hip
                body_kps[f"left_{part_name}"] = Keypoint2D(
                    name=f"left_{part_name}",
                    x=vl_x if flip_lr else vr_x,
                    y=y_at(frac),
                    confidence=conf,
                )
                body_kps[f"right_{part_name}"] = Keypoint2D(
                    name=f"right_{part_name}",
                    x=vr_x if flip_lr else vl_x,
                    y=y_at(frac),
                    confidence=conf,
                )

        # Face landmarks in head region [y_top .. best_neck_y]
        face_h = max(8.0, best_neck_y - float(y_top))
        face_w = max(6.0, 0.68 * face_h)
        face_cy = float(y_top) + 0.52 * face_h
        nose_x = head_cx if not is_profile else (head_cx + (0.28 * face_w if hint == "right" else -0.28 * face_w))
        face_kps: dict[str, Keypoint2D] = {
            "forehead": Keypoint2D(name="forehead", x=head_cx, y=float(y_top) + 0.22 * face_h, confidence=0.8),
            "left_brow": Keypoint2D(name="left_brow", x=head_cx + 0.19 * face_w, y=float(y_top) + 0.34 * face_h, confidence=0.75),
            "right_brow": Keypoint2D(name="right_brow", x=head_cx - 0.19 * face_w, y=float(y_top) + 0.34 * face_h, confidence=0.75),
            "left_eye": Keypoint2D(name="left_eye", x=head_cx + 0.18 * face_w, y=float(y_top) + 0.43 * face_h, confidence=0.82),
            "right_eye": Keypoint2D(name="right_eye", x=head_cx - 0.18 * face_w, y=float(y_top) + 0.43 * face_h, confidence=0.82),
            "nose_tip": Keypoint2D(name="nose_tip", x=nose_x, y=face_cy + 0.04 * face_h, confidence=0.85),
            "mouth_left": Keypoint2D(name="mouth_left", x=head_cx + 0.14 * face_w, y=float(y_top) + 0.70 * face_h, confidence=0.78),
            "mouth_right": Keypoint2D(name="mouth_right", x=head_cx - 0.14 * face_w, y=float(y_top) + 0.70 * face_h, confidence=0.78),
            "mouth_top": Keypoint2D(name="mouth_top", x=nose_x, y=float(y_top) + 0.67 * face_h, confidence=0.78),
            "mouth_bottom": Keypoint2D(name="mouth_bottom", x=nose_x, y=float(y_top) + 0.74 * face_h, confidence=0.78),
            "chin": Keypoint2D(name="chin", x=head_cx, y=float(y_top) + 0.88 * face_h, confidence=0.85),
            "left_jaw": Keypoint2D(name="left_jaw", x=head_cx + 0.38 * face_w, y=float(y_top) + 0.72 * face_h, confidence=0.72),
            "right_jaw": Keypoint2D(name="right_jaw", x=head_cx - 0.38 * face_w, y=float(y_top) + 0.72 * face_h, confidence=0.72),
        }
        body_kps["nose"] = face_kps["nose_tip"]

        # Hand heuristic landmarks anchored to detected wrists
        lw = body_kps["left_wrist"]
        rw = body_kps["right_wrist"]
        hand_len = 0.045 * fg_h
        hand_kps: dict[str, Keypoint2D] = {
            "left_palm": Keypoint2D(name="left_palm", x=lw.x, y=lw.y + 0.5 * hand_len, confidence=0.65),
            "left_index_tip": Keypoint2D(name="left_index_tip", x=lw.x, y=lw.y + hand_len, confidence=0.6),
            "right_palm": Keypoint2D(name="right_palm", x=rw.x, y=rw.y + 0.5 * hand_len, confidence=0.65),
            "right_index_tip": Keypoint2D(name="right_index_tip", x=rw.x, y=rw.y + hand_len, confidence=0.6),
        }

        return KeypointSet2D(
            view_name=view_name,
            backend=self.name,
            body_keypoints=body_kps,
            face_keypoints=face_kps,
            hand_keypoints=hand_kps,
        )


def extract_keypoints_2d(
    image: np.ndarray,
    fg_mask: np.ndarray,
    view_name: str = "view",
    view_hint: str = "front",
    plugin: KeypointExtractorPlugin | None = None,
    license_gate: LicenseGate | None = None,
) -> KeypointSet2D:
    """Extract 2D keypoints using an optional license-checked plugin or the built-in heuristic."""
    extractor: KeypointExtractorPlugin = plugin or HeuristicContourKeypointExtractor()
    gate = license_gate or LicenseGate()
    gate.authorize_load(extractor.model_id, accept_license=True, commercial_use=True)
    return extractor.extract(image, fg_mask, view_name=view_name, view_hint=view_hint)
