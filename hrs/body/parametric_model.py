"""Open-source native parametric humanoid mesh, skeleton, and LBS poser (right-handed Z-up)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np

from hrs.core.coordinates import rodrigues_matrix
from hrs.core.schemas import BodyParameters


SKELETON_PARENTS: dict[str, str | None] = {
    "root": None,
    "pelvis": "root",
    "spine_01": "pelvis",
    "spine_02": "spine_01",
    "spine_03": "spine_02",
    "neck_01": "spine_03",
    "head": "neck_01",
    "clavicle_l": "spine_03",
    "upperarm_l": "clavicle_l",
    "lowerarm_l": "upperarm_l",
    "hand_l": "lowerarm_l",
    "clavicle_r": "spine_03",
    "upperarm_r": "clavicle_r",
    "lowerarm_r": "upperarm_r",
    "hand_r": "lowerarm_r",
    "thigh_l": "pelvis",
    "calf_l": "thigh_l",
    "foot_l": "calf_l",
    "ball_l": "foot_l",
    "thigh_r": "pelvis",
    "calf_r": "thigh_r",
    "foot_r": "calf_r",
    "ball_r": "foot_r",
}

BONE_ORDER: list[str] = list(SKELETON_PARENTS.keys())
BONE_INDEX: dict[str, int] = {name: idx for idx, name in enumerate(BONE_ORDER)}


@dataclass
class BodyMeshResult:
    """Generated humanoid mesh, skeleton joints, anatomical landmarks, and skin weights."""

    vertices: np.ndarray  # (V, 3) float64
    faces: np.ndarray  # (F, 3) int32 triangles
    uvs: np.ndarray  # (V, 2) float64
    normals: np.ndarray  # (V, 3) float64
    joints: dict[str, np.ndarray]  # bone_name -> (3,)
    landmarks: dict[str, np.ndarray]  # 17 canonical landmark names -> (3,)
    skin_weights: np.ndarray  # (V, B) float64
    bone_names: list[str]
    bone_parents: dict[str, str | None]
    part_ids: np.ndarray  # (V,) int32: 0=torso, 1=head, 2=arm, 3=leg


def _compute_vertex_normals(vertices: np.ndarray, faces: np.ndarray) -> np.ndarray:
    normals = np.zeros_like(vertices, dtype=np.float64)
    v0 = vertices[faces[:, 0]]
    v1 = vertices[faces[:, 1]]
    v2 = vertices[faces[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    np.add.at(normals, faces[:, 0], fn)
    np.add.at(normals, faces[:, 1], fn)
    np.add.at(normals, faces[:, 2], fn)
    norms = np.linalg.norm(normals, axis=1, keepdims=True)
    norms = np.maximum(norms, 1e-8)
    return normals / norms


def _build_lofted_tube(
    centers: np.ndarray,
    radii_x: np.ndarray,
    radii_y: np.ndarray,
    n_radial: int,
    bone_weights_per_ring: np.ndarray,
    part_ids_per_ring: np.ndarray,
    u_offset: float,
    u_scale: float,
    v_range: tuple[float, float],
    cap_start: bool = True,
    cap_end: bool = True,
    y_offsets: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Create a triangulated elliptical tube along `centers` (M, 3)."""
    m = len(centers)
    angles = np.linspace(0.0, 2.0 * math.pi, n_radial, endpoint=False)
    cos_a = np.cos(angles)
    sin_a = np.sin(angles)

    verts: list[np.ndarray] = []
    uvs: list[tuple[float, float]] = []
    weights: list[np.ndarray] = []
    parts: list[int] = []

    for i in range(m):
        cx, cy, cz = centers[i]
        if y_offsets is not None:
            cy += float(y_offsets[i])
        rx = float(radii_x[i])
        ry = float(radii_y[i])
        v_coord = v_range[0] + (v_range[1] - v_range[0]) * (i / max(1, m - 1))
        for j in range(n_radial):
            vx = cx + rx * float(cos_a[j])
            vy = cy + ry * float(sin_a[j])
            verts.append(np.array([vx, vy, cz], dtype=np.float64))
            uvs.append((u_offset + u_scale * (j / n_radial), v_coord))
            weights.append(bone_weights_per_ring[i])
            parts.append(int(part_ids_per_ring[i]))

    faces: list[tuple[int, int, int]] = []
    for i in range(m - 1):
        r0 = i * n_radial
        r1 = (i + 1) * n_radial
        for j in range(n_radial):
            jn = (j + 1) % n_radial
            a = r0 + j
            b = r0 + jn
            c = r1 + jn
            d = r1 + j
            faces.append((a, b, c))
            faces.append((a, c, d))

    if cap_start:
        c_idx = len(verts)
        verts.append(centers[0].copy())
        uvs.append((u_offset + 0.5 * u_scale, v_range[0]))
        weights.append(bone_weights_per_ring[0])
        parts.append(int(part_ids_per_ring[0]))
        for j in range(n_radial):
            jn = (j + 1) % n_radial
            faces.append((c_idx, jn, j))

    if cap_end:
        c_idx = len(verts)
        end_center = centers[-1].copy()
        if y_offsets is not None:
            end_center[1] += float(y_offsets[-1])
        verts.append(end_center)
        uvs.append((u_offset + 0.5 * u_scale, v_range[1]))
        weights.append(bone_weights_per_ring[-1])
        parts.append(int(part_ids_per_ring[-1]))
        r_last = (m - 1) * n_radial
        for j in range(n_radial):
            jn = (j + 1) % n_radial
            faces.append((c_idx, r_last + j, r_last + jn))

    return (
        np.asarray(verts, dtype=np.float64),
        np.asarray(faces, dtype=np.int32),
        np.asarray(uvs, dtype=np.float64),
        np.asarray(weights, dtype=np.float64),
        np.asarray(parts, dtype=np.int32),
    )


def _build_limb_tube(
    axis_pts: np.ndarray,
    radii_1: np.ndarray,
    radii_2: np.ndarray,
    n_radial: int,
    bone_weights_per_ring: np.ndarray,
    part_id: int,
    u_offset: float,
    u_scale: float,
    v_range: tuple[float, float],
    ref_normal: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Loft a tube along an arbitrary 3D polyline `axis_pts` (M, 3)."""
    m = len(axis_pts)
    angles = np.linspace(0.0, 2.0 * math.pi, n_radial, endpoint=False)
    cos_a = np.cos(angles)
    sin_a = np.sin(angles)

    verts: list[np.ndarray] = []
    uvs: list[tuple[float, float]] = []
    weights: list[np.ndarray] = []
    parts: list[int] = []

    for i in range(m):
        if i == 0:
            tangent = axis_pts[1] - axis_pts[0]
        elif i == m - 1:
            tangent = axis_pts[-1] - axis_pts[-2]
        else:
            tangent = axis_pts[i + 1] - axis_pts[i - 1]
        tangent = tangent / max(float(np.linalg.norm(tangent)), 1e-8)

        n1 = np.cross(tangent, ref_normal)
        if float(np.linalg.norm(n1)) < 1e-5:
            alt = np.array([0.0, 0.0, 1.0], dtype=np.float64)
            n1 = np.cross(tangent, alt)
        n1 = n1 / max(float(np.linalg.norm(n1)), 1e-8)
        n2 = np.cross(tangent, n1)
        n2 = n2 / max(float(np.linalg.norm(n2)), 1e-8)

        r1, r2 = float(radii_1[i]), float(radii_2[i])
        v_coord = v_range[0] + (v_range[1] - v_range[0]) * (i / max(1, m - 1))
        for j in range(n_radial):
            pt = axis_pts[i] + r1 * float(cos_a[j]) * n1 + r2 * float(sin_a[j]) * n2
            verts.append(pt)
            uvs.append((u_offset + u_scale * (j / n_radial), v_coord))
            weights.append(bone_weights_per_ring[i])
            parts.append(part_id)

    faces: list[tuple[int, int, int]] = []
    for i in range(m - 1):
        r0 = i * n_radial
        r1 = (i + 1) * n_radial
        for j in range(n_radial):
            jn = (j + 1) % n_radial
            a = r0 + j
            b = r0 + jn
            c = r1 + jn
            d = r1 + j
            faces.append((a, b, c))
            faces.append((a, c, d))

    # Cap ends
    c0 = len(verts)
    verts.append(axis_pts[0].copy())
    uvs.append((u_offset + 0.5 * u_scale, v_range[0]))
    weights.append(bone_weights_per_ring[0])
    parts.append(part_id)
    for j in range(n_radial):
        jn = (j + 1) % n_radial
        faces.append((c0, jn, j))

    c1 = len(verts)
    verts.append(axis_pts[-1].copy())
    uvs.append((u_offset + 0.5 * u_scale, v_range[1]))
    weights.append(bone_weights_per_ring[-1])
    parts.append(part_id)
    rl = (m - 1) * n_radial
    for j in range(n_radial):
        jn = (j + 1) % n_radial
        faces.append((c1, rl + j, rl + jn))

    return (
        np.asarray(verts, dtype=np.float64),
        np.asarray(faces, dtype=np.int32),
        np.asarray(uvs, dtype=np.float64),
        np.asarray(weights, dtype=np.float64),
        np.asarray(parts, dtype=np.int32),
    )


class NativeParametricBodyModel:
    """Open-source parametric humanoid generator with anatomical proportions & LBS posing."""

    def __init__(self, radial_segments: int = 18) -> None:
        self.radial_segments = max(10, radial_segments)

    @staticmethod
    def _bw(pairs: list[tuple[str, float]]) -> np.ndarray:
        w = np.zeros(len(BONE_ORDER), dtype=np.float64)
        for name, val in pairs:
            w[BONE_INDEX[name]] = val
        s = float(w.sum())
        return w / max(s, 1e-8)

    def _compute_rest_skeleton(self, params: BodyParameters) -> dict[str, np.ndarray]:
        """Compute T-pose rest joint positions in right-handed Z-up meters."""
        h = float(params.height_m)
        betas = list(params.shape_betas) + [0.0] * max(0, 10 - len(params.shape_betas))
        leg_scale = float(params.leg_length_ratio)
        arm_scale = float(params.arm_length_ratio)
        head_scale = float(params.head_ratio)
        neck_scale = float(params.neck_length_ratio)
        sh_scale = float(params.shoulder_width_ratio)
        hip_scale = float(params.hip_width_ratio)

        # Vertical landmark heights normalized to sum cleanly to height_m
        foot_h = 0.045 * h
        ankle_z = foot_h
        leg_len = 0.48 * h * leg_scale
        pelvis_z = min(0.62 * h, ankle_z + leg_len)
        knee_z = ankle_z + 0.52 * (pelvis_z - ankle_z)

        head_h = 0.132 * h * head_scale
        neck_h = 0.048 * h * neck_scale
        crown_z = h
        head_z = crown_z - 0.55 * head_h
        neck_z = crown_z - head_h - 0.5 * neck_h
        sh_z = crown_z - head_h - neck_h - 0.01 * h

        torso_span = max(0.20 * h, sh_z - pelvis_z)
        spine1_z = pelvis_z + 0.25 * torso_span
        spine2_z = pelvis_z + 0.52 * torso_span
        spine3_z = pelvis_z + 0.80 * torso_span

        sh_half = (0.118 * h * sh_scale) * (1.0 + 0.04 * betas[0])
        hip_half = (0.062 * h * hip_scale) * (1.0 + 0.04 * betas[1])
        upper_arm_len = 0.165 * h * arm_scale
        lower_arm_len = 0.145 * h * arm_scale
        hand_len = 0.095 * h * (0.5 + 0.5 * arm_scale)

        joints: dict[str, np.ndarray] = {
            "root": np.array([0.0, 0.0, 0.0]),
            "pelvis": np.array([0.0, 0.0, pelvis_z]),
            "spine_01": np.array([0.0, 0.0, spine1_z]),
            "spine_02": np.array([0.0, -0.008 * h, spine2_z]),
            "spine_03": np.array([0.0, 0.0, spine3_z]),
            "neck_01": np.array([0.0, 0.0, neck_z]),
            "head": np.array([0.0, -0.005 * h, head_z]),
            "clavicle_l": np.array([0.032 * h, 0.0, sh_z]),
            "upperarm_l": np.array([sh_half, 0.0, sh_z]),
            "lowerarm_l": np.array([sh_half + upper_arm_len, 0.0, sh_z]),
            "hand_l": np.array([sh_half + upper_arm_len + lower_arm_len, 0.0, sh_z]),
            "clavicle_r": np.array([-0.032 * h, 0.0, sh_z]),
            "upperarm_r": np.array([-sh_half, 0.0, sh_z]),
            "lowerarm_r": np.array([-(sh_half + upper_arm_len), 0.0, sh_z]),
            "hand_r": np.array([-(sh_half + upper_arm_len + lower_arm_len), 0.0, sh_z]),
            "thigh_l": np.array([hip_half, 0.0, pelvis_z - 0.02 * h]),
            "calf_l": np.array([hip_half * 0.96, 0.0, knee_z]),
            "foot_l": np.array([hip_half * 0.94, 0.0, ankle_z]),
            "ball_l": np.array([hip_half * 0.94, -0.07 * h, 0.015 * h]),
            "thigh_r": np.array([-hip_half, 0.0, pelvis_z - 0.02 * h]),
            "calf_r": np.array([-hip_half * 0.96, 0.0, knee_z]),
            "foot_r": np.array([-hip_half * 0.94, 0.0, ankle_z]),
            "ball_r": np.array([-hip_half * 0.94, -0.07 * h, 0.015 * h]),
        }
        return joints

    def _effective_joint_angles(self, params: BodyParameters) -> dict[str, np.ndarray]:
        angles: dict[str, np.ndarray] = {name: np.zeros(3, dtype=np.float64) for name in BONE_ORDER}
        if params.pose_name == "A-Pose":
            # Arms angled ~42 degrees downward from T-pose horizontal
            angles["upperarm_l"] = np.array([0.0, 0.73, 0.0], dtype=np.float64)
            angles["upperarm_r"] = np.array([0.0, -0.73, 0.0], dtype=np.float64)
            angles["thigh_l"] = np.array([0.0, -0.05, 0.0], dtype=np.float64)
            angles["thigh_r"] = np.array([0.0, 0.05, 0.0], dtype=np.float64)
        for bone, vec in params.joint_angles.items():
            if bone in angles and len(vec) == 3:
                angles[bone] = np.asarray(vec, dtype=np.float64)
        return angles

    def generate(self, params: BodyParameters) -> BodyMeshResult:
        """Generate parametric mesh, skeleton, landmarks, and LBS-posed geometry."""
        h = float(params.height_m)
        betas = list(params.shape_betas) + [0.0] * max(0, 10 - len(params.shape_betas))
        vol = 1.0 + 0.08 * betas[0] + 0.05 * betas[1]
        muscle = 1.0 + 0.06 * betas[2]
        limb_thick = 1.0 + 0.08 * betas[3] + 0.04 * betas[0]

        rest_joints = self._compute_rest_skeleton(params)
        pelvis_z = rest_joints["pelvis"][2]
        spine1_z = rest_joints["spine_01"][2]
        spine2_z = rest_joints["spine_02"][2]
        spine3_z = rest_joints["spine_03"][2]
        sh_z = rest_joints["upperarm_l"][2]
        neck_z = rest_joints["neck_01"][2]
        head_z = rest_joints["head"][2]
        crown_z = h

        # 1. Trunk + Neck + Head loft (along Z)
        sh_w = float(abs(rest_joints["upperarm_l"][0])) * 1.06
        chest_w = sh_w * 0.92 * vol
        waist_w = 0.078 * h * params.waist_width_ratio * vol
        hip_w = 0.098 * h * params.hip_width_ratio * vol
        chest_d = 0.068 * h * params.chest_depth_ratio * vol
        waist_d = 0.058 * h * params.waist_width_ratio * vol
        hip_d = 0.072 * h * params.hip_width_ratio * vol
        neck_r = 0.031 * h * (0.92 + 0.08 * muscle)
        head_rx = 0.046 * h * params.head_ratio
        head_ry = 0.056 * h * params.head_ratio

        trunk_z = np.array(
            [
                pelvis_z - 0.045 * h,
                pelvis_z,
                spine1_z,
                spine2_z,
                spine3_z,
                sh_z,
                neck_z - 0.015 * h,
                neck_z + 0.018 * h,
                head_z - 0.045 * h,
                head_z - 0.01 * h,
                head_z + 0.025 * h,
                crown_z - 0.015 * h,
                crown_z,
            ],
            dtype=np.float64,
        )
        trunk_centers = np.column_stack([np.zeros_like(trunk_z), np.zeros_like(trunk_z), trunk_z])
        trunk_y_off = np.array([0, 0, -0.005 * h, -0.010 * h, -0.004 * h, 0, 0, 0, -0.008 * h, -0.008 * h, -0.005 * h, 0, 0])
        trunk_rx = np.array(
            [
                hip_w * 0.72,
                hip_w,
                waist_w,
                chest_w * 0.96,
                chest_w,
                sh_w * 0.95,
                neck_r,
                neck_r * 0.96,
                head_rx * 0.76,
                head_rx,
                head_rx * 0.94,
                head_rx * 0.55,
                0.004 * h,
            ]
        )
        trunk_ry = np.array(
            [
                hip_d * 0.72,
                hip_d,
                waist_d,
                chest_d,
                chest_d * 0.98,
                chest_d * 0.80,
                neck_r,
                neck_r * 0.96,
                head_ry * 0.80,
                head_ry,
                head_ry * 0.95,
                head_ry * 0.58,
                0.004 * h,
            ]
        )
        trunk_bw = np.array(
            [
                self._bw([("pelvis", 1.0)]),
                self._bw([("pelvis", 0.85), ("spine_01", 0.15)]),
                self._bw([("spine_01", 0.75), ("pelvis", 0.25)]),
                self._bw([("spine_02", 0.8), ("spine_03", 0.2)]),
                self._bw([("spine_03", 0.85), ("spine_02", 0.15)]),
                self._bw([("spine_03", 0.7), ("neck_01", 0.3)]),
                self._bw([("neck_01", 0.85), ("spine_03", 0.15)]),
                self._bw([("neck_01", 0.6), ("head", 0.4)]),
                self._bw([("head", 0.95), ("neck_01", 0.05)]),
                self._bw([("head", 1.0)]),
                self._bw([("head", 1.0)]),
                self._bw([("head", 1.0)]),
                self._bw([("head", 1.0)]),
            ]
        )
        trunk_parts = np.array([0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1], dtype=np.int32)

        parts_list = [
            _build_lofted_tube(
                trunk_centers,
                trunk_rx,
                trunk_ry,
                self.radial_segments,
                trunk_bw,
                trunk_parts,
                u_offset=0.0,
                u_scale=0.45,
                v_range=(0.25, 0.98),
                y_offsets=trunk_y_off,
            )
        ]

        # 2. Left & Right Arms (from shoulder joint outward)
        hand_tip_offset = 0.088 * h * (0.5 + 0.5 * params.arm_length_ratio)
        for side, sign, u_off in [("l", 1.0, 0.48), ("r", -1.0, 0.61)]:
            sh_j = rest_joints[f"upperarm_{side}"]
            el_j = rest_joints[f"lowerarm_{side}"]
            wr_j = rest_joints[f"hand_{side}"]
            hand_end = wr_j + np.array([sign * hand_tip_offset, 0.0, 0.0])
            arm_pts = np.array(
                [
                    sh_j - np.array([sign * 0.025 * h, 0.0, 0.0]),
                    sh_j,
                    0.5 * (sh_j + el_j),
                    el_j,
                    0.5 * (el_j + wr_j),
                    wr_j,
                    0.5 * (wr_j + hand_end),
                    hand_end,
                ],
                dtype=np.float64,
            )
            r1 = np.array([0.036, 0.033, 0.029, 0.024, 0.024, 0.017, 0.022, 0.008]) * h * limb_thick
            r2 = np.array([0.036, 0.033, 0.029, 0.024, 0.023, 0.014, 0.012, 0.006]) * h * limb_thick
            arm_bw = np.array(
                [
                    self._bw([(f"clavicle_{side}", 0.5), (f"upperarm_{side}", 0.5)]),
                    self._bw([(f"upperarm_{side}", 0.9), (f"clavicle_{side}", 0.1)]),
                    self._bw([(f"upperarm_{side}", 1.0)]),
                    self._bw([(f"upperarm_{side}", 0.5), (f"lowerarm_{side}", 0.5)]),
                    self._bw([(f"lowerarm_{side}", 1.0)]),
                    self._bw([(f"lowerarm_{side}", 0.4), (f"hand_{side}", 0.6)]),
                    self._bw([(f"hand_{side}", 1.0)]),
                    self._bw([(f"hand_{side}", 1.0)]),
                ]
            )
            parts_list.append(
                _build_limb_tube(
                    arm_pts,
                    r1,
                    r2,
                    max(10, self.radial_segments - 4),
                    arm_bw,
                    part_id=2,
                    u_offset=u_off,
                    u_scale=0.12,
                    v_range=(0.35, 0.85),
                    ref_normal=np.array([0.0, 1.0, 0.0]),
                )
            )

        # 3. Left & Right Legs + Feet
        for side, u_off in [("l", 0.74), ("r", 0.87)]:
            th_j = rest_joints[f"thigh_{side}"]
            kn_j = rest_joints[f"calf_{side}"]
            an_j = rest_joints[f"foot_{side}"]
            ba_j = rest_joints[f"ball_{side}"]
            toe_j = ba_j + np.array([0.0, -0.045 * h, -0.004 * h])
            leg_pts = np.array(
                [
                    th_j + np.array([0.0, 0.0, 0.025 * h]),
                    th_j,
                    0.5 * (th_j + kn_j),
                    kn_j,
                    0.5 * (kn_j + an_j),
                    an_j,
                    ba_j,
                    toe_j,
                ],
                dtype=np.float64,
            )
            r1 = np.array([0.056, 0.054, 0.044, 0.034, 0.035, 0.024, 0.026, 0.015]) * h * limb_thick
            r2 = np.array([0.058, 0.056, 0.046, 0.035, 0.036, 0.028, 0.019, 0.010]) * h * limb_thick
            leg_bw = np.array(
                [
                    self._bw([("pelvis", 0.45), (f"thigh_{side}", 0.55)]),
                    self._bw([(f"thigh_{side}", 0.9), ("pelvis", 0.1)]),
                    self._bw([(f"thigh_{side}", 1.0)]),
                    self._bw([(f"thigh_{side}", 0.5), (f"calf_{side}", 0.5)]),
                    self._bw([(f"calf_{side}", 1.0)]),
                    self._bw([(f"calf_{side}", 0.4), (f"foot_{side}", 0.6)]),
                    self._bw([(f"foot_{side}", 0.5), (f"ball_{side}", 0.5)]),
                    self._bw([(f"ball_{side}", 1.0)]),
                ]
            )
            parts_list.append(
                _build_limb_tube(
                    leg_pts,
                    r1,
                    r2,
                    max(10, self.radial_segments - 4),
                    leg_bw,
                    part_id=3,
                    u_offset=u_off,
                    u_scale=0.12,
                    v_range=(0.02, 0.55),
                    ref_normal=np.array([1.0, 0.0, 0.0]),
                )
            )

        # Combine submeshes
        all_v: list[np.ndarray] = []
        all_f: list[np.ndarray] = []
        all_uv: list[np.ndarray] = []
        all_w: list[np.ndarray] = []
        all_p: list[np.ndarray] = []
        v_offset = 0
        for v, f, uv, w, p in parts_list:
            all_v.append(v)
            all_f.append(f + v_offset)
            all_uv.append(uv)
            all_w.append(w)
            all_p.append(p)
            v_offset += len(v)

        rest_verts = np.vstack(all_v)
        faces = np.vstack(all_f)
        uvs = np.vstack(all_uv)
        skin_weights = np.vstack(all_w)
        part_ids = np.concatenate(all_p)

        # Apply Forward Kinematics & Linear Blend Skinning (LBS)
        local_rots = self._effective_joint_angles(params)
        world_rot: dict[str, np.ndarray] = {}
        posed_joints: dict[str, np.ndarray] = {}
        skin_mats = np.zeros((len(BONE_ORDER), 4, 4), dtype=np.float64)

        for bone in BONE_ORDER:
            parent = SKELETON_PARENTS[bone]
            r_local = rodrigues_matrix(local_rots[bone])
            if parent is None:
                world_rot[bone] = r_local
                posed_joints[bone] = rest_joints[bone].copy()
            else:
                world_rot[bone] = world_rot[parent] @ r_local
                rel_offset = rest_joints[bone] - rest_joints[parent]
                posed_joints[bone] = posed_joints[parent] + (world_rot[parent] @ rel_offset)

            # Skinning transform mapping rest vertex -> posed vertex
            mat = np.eye(4, dtype=np.float64)
            mat[:3, :3] = world_rot[bone]
            mat[:3, 3] = posed_joints[bone] - world_rot[bone] @ rest_joints[bone]
            skin_mats[BONE_INDEX[bone]] = mat

        # LBS: V_posed[i] = sum_b w[i, b] * (R_b @ v_i + t_b)
        rot_part = np.einsum("vb,bij,vj->vi", skin_weights, skin_mats[:, :3, :3], rest_verts)
        trans_part = np.einsum("vb,bi->vi", skin_weights, skin_mats[:, :3, 3])
        posed_verts = rot_part + trans_part

        # Ground soles cleanly to z = 0.0
        min_z = float(posed_verts[:, 2].min())
        if abs(min_z) > 1e-6:
            posed_verts[:, 2] -= min_z
            for bone in posed_joints:
                posed_joints[bone][2] -= min_z

        normals = _compute_vertex_normals(posed_verts, faces)

        # Canonical 17 anatomical landmarks derived from posed skeleton + crown
        head_top = np.array([posed_joints["head"][0], posed_joints["head"][1], float(posed_verts[:, 2].max())])
        nose = posed_joints["head"] + (world_rot["head"] @ np.array([0.0, -head_ry * 1.05, -0.01 * h]))
        feet_center = 0.5 * (posed_joints["foot_l"] + posed_joints["foot_r"])
        feet_center[2] = 0.0

        landmarks: dict[str, np.ndarray] = {
            "head_top": head_top,
            "nose": nose,
            "neck": posed_joints["neck_01"],
            "left_shoulder": posed_joints["upperarm_l"],
            "right_shoulder": posed_joints["upperarm_r"],
            "left_elbow": posed_joints["lowerarm_l"],
            "right_elbow": posed_joints["lowerarm_r"],
            "left_wrist": posed_joints["hand_l"],
            "right_wrist": posed_joints["hand_r"],
            "pelvis": posed_joints["pelvis"],
            "left_hip": posed_joints["thigh_l"],
            "right_hip": posed_joints["thigh_r"],
            "left_knee": posed_joints["calf_l"],
            "right_knee": posed_joints["calf_r"],
            "left_ankle": posed_joints["foot_l"],
            "right_ankle": posed_joints["foot_r"],
            "feet_center": feet_center,
        }

        return BodyMeshResult(
            vertices=posed_verts,
            faces=faces,
            uvs=uvs,
            normals=normals,
            joints=posed_joints,
            landmarks=landmarks,
            skin_weights=skin_weights,
            bone_names=list(BONE_ORDER),
            bone_parents=dict(SKELETON_PARENTS),
            part_ids=part_ids,
        )


def normalize_to_canonical_pose(
    params: BodyParameters,
    target_pose: Literal["A-Pose", "T-Pose"] = "A-Pose",
) -> BodyParameters:
    """Normalize a fitted body parameter set to canonical A-Pose or T-Pose while preserving shape."""
    return params.model_copy(
        update={
            "pose_name": target_pose,
            "joint_angles": {},
        }
    )
