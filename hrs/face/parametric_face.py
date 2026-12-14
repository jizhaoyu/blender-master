"""Native parametric 3D face model with strict identity_shape / expression / head_pose decoupling."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from hrs.core.coordinates import rotation_matrix_from_euler_xyz
from hrs.core.schemas import ExpressionParams, HeadPoseParams, IdentityShapeParams


FACE_LANDMARK_NAMES: list[str] = [
    "forehead",
    "left_brow",
    "right_brow",
    "left_eye",
    "right_eye",
    "left_eyelid_top",
    "right_eyelid_top",
    "nose_bridge",
    "nose_tip",
    "nose_left",
    "nose_right",
    "left_cheek",
    "right_cheek",
    "mouth_left",
    "mouth_right",
    "mouth_top",
    "mouth_bottom",
    "chin",
    "left_jaw",
    "right_jaw",
]


@dataclass
class FaceMeshResult:
    """Generated 3D face mesh and landmarks in head-local or world space."""

    vertices: np.ndarray  # (V, 3)
    faces: np.ndarray  # (F, 3)
    landmarks: dict[str, np.ndarray]  # landmark_name -> (3,)
    landmark_array: np.ndarray  # (L, 3) aligned with FACE_LANDMARK_NAMES


class NativeParametricFaceModel:
    """Open-source decoupled parametric face model (identity + expression + rigid head_pose)."""

    def __init__(self, grid_res: int = 15) -> None:
        self.grid_res = max(9, grid_res)
        self._base_grid_u, self._base_grid_v = np.meshgrid(
            np.linspace(-1.0, 1.0, self.grid_res),
            np.linspace(-1.0, 1.0, self.grid_res),
        )
        # Base anatomical landmarks in head-local Z-up, -Y forward meters (head height ~0.22 m)
        self._base_landmarks: dict[str, np.ndarray] = {
            "forehead": np.array([0.0, -0.088, 0.068]),
            "left_brow": np.array([0.032, -0.092, 0.042]),
            "right_brow": np.array([-0.032, -0.092, 0.042]),
            "left_eye": np.array([0.031, -0.089, 0.025]),
            "right_eye": np.array([-0.031, -0.089, 0.025]),
            "left_eyelid_top": np.array([0.031, -0.092, 0.031]),
            "right_eyelid_top": np.array([-0.031, -0.092, 0.031]),
            "nose_bridge": np.array([0.0, -0.100, 0.022]),
            "nose_tip": np.array([0.0, -0.114, -0.004]),
            "nose_left": np.array([0.016, -0.096, -0.006]),
            "nose_right": np.array([-0.016, -0.096, -0.006]),
            "left_cheek": np.array([0.048, -0.080, -0.008]),
            "right_cheek": np.array([-0.048, -0.080, -0.008]),
            "mouth_left": np.array([0.025, -0.094, -0.034]),
            "mouth_right": np.array([-0.025, -0.094, -0.034]),
            "mouth_top": np.array([0.0, -0.101, -0.029]),
            "mouth_bottom": np.array([0.0, -0.100, -0.040]),
            "chin": np.array([0.0, -0.090, -0.078]),
            "left_jaw": np.array([0.056, -0.058, -0.046]),
            "right_jaw": np.array([-0.056, -0.058, -0.046]),
        }
        self._base_lm_mat = np.vstack([self._base_landmarks[n] for n in FACE_LANDMARK_NAMES])

    def _apply_identity_to_landmarks(self, identity: IdentityShapeParams) -> np.ndarray:
        """Apply permanent identity shape offsets to the 20 base landmarks."""
        lm = self._base_lm_mat.copy()
        idx = {n: i for i, n in enumerate(FACE_LANDMARK_NAMES)}

        # Global width/height scaling
        lm[:, 0] *= 1.0 + 0.12 * identity.face_width
        lm[:, 2] *= 1.0 + 0.12 * identity.face_height

        # Jaw & chin
        for name in ("left_jaw", "right_jaw"):
            lm[idx[name], 0] *= 1.0 + 0.16 * identity.jaw_width
        lm[idx["chin"], 2] -= 0.012 * identity.chin_length

        # Cheekbones
        for name in ("left_cheek", "right_cheek"):
            lm[idx[name], 0] *= 1.0 + 0.15 * identity.cheekbone_width

        # Eyes (spacing & size)
        for side_sign, eye_n, lid_n, brow_n in [
            (1.0, "left_eye", "left_eyelid_top", "left_brow"),
            (-1.0, "right_eye", "right_eyelid_top", "right_brow"),
        ]:
            dx_eye = side_sign * 0.005 * identity.eye_spacing
            lm[idx[eye_n], 0] += dx_eye
            lm[idx[lid_n], 0] += dx_eye
            lm[idx[brow_n], 0] += dx_eye * 0.8
            lm[idx[lid_n], 2] += 0.0025 * identity.eye_size

        # Nose
        lm[idx["nose_tip"], 2] -= 0.006 * identity.nose_length
        lm[idx["nose_tip"], 1] -= 0.006 * identity.nose_bridge_height
        lm[idx["nose_bridge"], 1] -= 0.005 * identity.nose_bridge_height
        lm[idx["nose_left"], 0] += 0.004 * identity.nose_width
        lm[idx["nose_right"], 0] -= 0.004 * identity.nose_width

        # Mouth width & lip thickness
        lm[idx["mouth_left"], 0] += 0.006 * identity.mouth_width
        lm[idx["mouth_right"], 0] -= 0.006 * identity.mouth_width
        lm[idx["mouth_top"], 2] += 0.0025 * identity.lip_thickness
        lm[idx["mouth_bottom"], 2] -= 0.0025 * identity.lip_thickness

        return lm

    def _apply_expression_to_landmarks(self, lm: np.ndarray, expr: ExpressionParams) -> np.ndarray:
        """Apply transient expression blendshape deltas without touching identity parameters."""
        out = lm.copy()
        idx = {n: i for i, n in enumerate(FACE_LANDMARK_NAMES)}

        # Smile: mouth corners pull outward (+-x) and upward (+z), slight cheek lift
        if abs(expr.smile) > 1e-8:
            out[idx["mouth_left"], 0] += 0.008 * expr.smile
            out[idx["mouth_right"], 0] -= 0.008 * expr.smile
            out[idx["mouth_left"], 2] += 0.009 * expr.smile
            out[idx["mouth_right"], 2] += 0.009 * expr.smile
            out[idx["mouth_left"], 1] += 0.003 * expr.smile
            out[idx["mouth_right"], 1] += 0.003 * expr.smile
            out[idx["left_cheek"], 2] += 0.004 * expr.smile
            out[idx["right_cheek"], 2] += 0.004 * expr.smile

        # Jaw open: lower lip and chin drop downward (-z)
        if expr.jaw_open > 1e-8:
            out[idx["mouth_bottom"], 2] -= 0.018 * expr.jaw_open
            out[idx["chin"], 2] -= 0.020 * expr.jaw_open
            out[idx["chin"], 1] += 0.006 * expr.jaw_open
            out[idx["left_jaw"], 2] -= 0.006 * expr.jaw_open
            out[idx["right_jaw"], 2] -= 0.006 * expr.jaw_open

        # Blink: upper eyelids drop down to eye center level (eye spacing unchanged!)
        if expr.blink_left > 1e-8:
            out[idx["left_eyelid_top"], 2] -= 0.0065 * expr.blink_left
        if expr.blink_right > 1e-8:
            out[idx["right_eyelid_top"], 2] -= 0.0065 * expr.blink_right

        # Brows
        if abs(expr.brow_raise) > 1e-8:
            out[idx["left_brow"], 2] += 0.007 * expr.brow_raise
            out[idx["right_brow"], 2] += 0.007 * expr.brow_raise
        if expr.brow_furrow > 1e-8:
            out[idx["left_brow"], 0] -= 0.005 * expr.brow_furrow
            out[idx["right_brow"], 0] += 0.005 * expr.brow_furrow
            out[idx["left_brow"], 2] -= 0.003 * expr.brow_furrow
            out[idx["right_brow"], 2] -= 0.003 * expr.brow_furrow

        # Mouth pucker
        if expr.mouth_pucker > 1e-8:
            out[idx["mouth_left"], 0] -= 0.007 * expr.mouth_pucker
            out[idx["mouth_right"], 0] += 0.007 * expr.mouth_pucker
            out[idx["mouth_top"], 1] -= 0.005 * expr.mouth_pucker
            out[idx["mouth_bottom"], 1] -= 0.005 * expr.mouth_pucker

        # Cheek squint
        if expr.cheek_squint > 1e-8:
            out[idx["left_cheek"], 2] += 0.005 * expr.cheek_squint
            out[idx["right_cheek"], 2] += 0.005 * expr.cheek_squint

        return out

    def evaluate_landmarks(
        self,
        identity: IdentityShapeParams,
        expression: ExpressionParams | None = None,
        head_pose: HeadPoseParams | None = None,
        head_origin_world: np.ndarray | None = None,
    ) -> np.ndarray:
        """Evaluate the (20, 3) facial landmarks for given identity, expression, and head pose."""
        expr = expression or ExpressionParams()
        pose = head_pose or HeadPoseParams()

        lm = self._apply_identity_to_landmarks(identity)
        lm = self._apply_expression_to_landmarks(lm, expr)

        rot = rotation_matrix_from_euler_xyz(pose.pitch, pose.roll, pose.yaw)
        trans = np.array([pose.tx, pose.ty, pose.tz], dtype=np.float64)
        lm_posed = (lm @ rot.T) + trans.reshape(1, 3)

        if head_origin_world is not None:
            lm_posed = lm_posed + np.asarray(head_origin_world, dtype=np.float64).reshape(1, 3)
        return lm_posed

    def generate(
        self,
        identity: IdentityShapeParams,
        expression: ExpressionParams | None = None,
        head_pose: HeadPoseParams | None = None,
        head_origin_world: np.ndarray | None = None,
    ) -> FaceMeshResult:
        """Generate a structured 3D face mesh and posed landmarks."""
        expr = expression or ExpressionParams()
        pose = head_pose or HeadPoseParams()

        u = self._base_grid_u.ravel()
        v = self._base_grid_v.ravel()
        n = self.grid_res

        rx = 0.072 * (1.0 + 0.12 * identity.face_width)
        rz = 0.095 * (1.0 + 0.12 * identity.face_height)
        x = u * rx
        z = v * rz
        # Facial hemisphere curvature (y < 0 is forward)
        r2 = np.clip(u * u * 0.72 + v * v * 0.68, 0.0, 0.96)
        y = -0.105 * np.sqrt(1.0 - r2)

        # Nose ridge bump
        nose_bump = np.exp(-((u / 0.18) ** 2 + ((v + 0.03) / 0.25) ** 2))
        y -= (0.018 + 0.006 * identity.nose_bridge_height) * nose_bump

        # Jaw taper in lower half
        jaw_mask = np.clip(-v, 0.0, 1.0)
        x *= 1.0 - 0.18 * jaw_mask + 0.08 * jaw_mask * identity.jaw_width
        z -= 0.012 * identity.chin_length * np.exp(-((u / 0.35) ** 2 + ((v + 0.85) / 0.25) ** 2))

        # Expression deformations on mesh (smile & jaw_open)
        mouth_w_mask = np.exp(-(((np.abs(u) - 0.32) / 0.22) ** 2 + ((v + 0.36) / 0.18) ** 2))
        z += 0.008 * expr.smile * mouth_w_mask
        lower_lip_mask = np.exp(-((u / 0.35) ** 2 + ((v + 0.55) / 0.28) ** 2))
        z -= 0.018 * expr.jaw_open * lower_lip_mask

        verts = np.column_stack([x, y, z])
        rot = rotation_matrix_from_euler_xyz(pose.pitch, pose.roll, pose.yaw)
        trans = np.array([pose.tx, pose.ty, pose.tz], dtype=np.float64)
        verts = (verts @ rot.T) + trans.reshape(1, 3)

        if head_origin_world is not None:
            verts = verts + np.asarray(head_origin_world, dtype=np.float64).reshape(1, 3)

        faces: list[tuple[int, int, int]] = []
        for r in range(n - 1):
            for c in range(n - 1):
                a = r * n + c
                b = a + 1
                c_idx = (r + 1) * n + c + 1
                d = (r + 1) * n + c
                faces.append((a, b, c_idx))
                faces.append((a, c_idx, d))

        lm_arr = self.evaluate_landmarks(
            identity,
            expression=expr,
            head_pose=pose,
            head_origin_world=head_origin_world,
        )
        lm_dict = {name: lm_arr[i] for i, name in enumerate(FACE_LANDMARK_NAMES)}

        return FaceMeshResult(
            vertices=verts,
            faces=np.asarray(faces, dtype=np.int32),
            landmarks=lm_dict,
            landmark_array=lm_arr,
        )
