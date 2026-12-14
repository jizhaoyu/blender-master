"""7-stage multi-view joint optimizer with mandatory hold-out view evaluation."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Sequence

import numpy as np
from scipy.optimize import minimize

from hrs.body.parametric_model import BodyMeshResult, NativeParametricBodyModel
from hrs.core.coordinates import build_camera_extrinsics
from hrs.core.schemas import (
    BodyParameters,
    CameraParameters,
    FaceParameters,
    LossBreakdown,
    LossWeights,
    StageResult,
)
from hrs.face.fitter import FaceObservation, fit_face_multiview_decoupled
from hrs.face.parametric_face import NativeParametricFaceModel
from hrs.texture.uv_texture import TextureBakeResult, bake_multiview_uv_atlas
from hrs.vision.camera import project_with_camera

from .losses import ViewBundle, compute_joint_loss


STAGE_SCHEDULE: list[str] = [
    "stage_1_camera",
    "stage_2_body_proportions",
    "stage_3_body_shape",
    "stage_4_head_shape",
    "stage_5_facial_features",
    "stage_6_local_geometry",
    "stage_7_texture",
]


@dataclass
class JointOptimizationResult:
    """Full output of the 7-stage multi-view joint optimization."""

    body_params: BodyParameters
    body_mesh: BodyMeshResult
    face_params: FaceParameters
    cameras: dict[str, CameraParameters]
    local_offsets: np.ndarray
    texture_bake: TextureBakeResult
    stages: list[StageResult]
    final_train_loss: LossBreakdown
    holdout_loss: LossBreakdown | None
    train_views: list[str]
    holdout_views: list[str]


class MultiViewJointOptimizer:
    """Executes the 7-stage reconstruction schedule on train_views and evaluates holdout_views."""

    def __init__(
        self,
        body_model: NativeParametricBodyModel | None = None,
        face_model: NativeParametricFaceModel | None = None,
        weights: LossWeights | None = None,
        max_stage_iterations: int = 20,
        texture_resolution: int = 256,
    ) -> None:
        self.body_model = body_model or NativeParametricBodyModel(radial_segments=14)
        self.face_model = face_model or NativeParametricFaceModel()
        self.weights = weights or LossWeights()
        self.max_stage_iterations = max(3, max_stage_iterations)
        self.texture_resolution = texture_resolution

    def optimize(
        self,
        all_views: Sequence[ViewBundle],
        initial_body: BodyParameters | None = None,
        initial_face: FaceParameters | None = None,
    ) -> JointOptimizationResult:
        """Run stages 1..7 strictly on train views, then evaluate unseen holdout views."""
        train_bundles = [v for v in all_views if not v.is_holdout]
        holdout_bundles = [v for v in all_views if v.is_holdout]
        if not train_bundles and all_views:
            train_bundles = list(all_views)

        body_params = (initial_body or BodyParameters()).model_copy(deep=True)
        face_params = (initial_face or FaceParameters()).model_copy(deep=True)
        cameras: dict[str, CameraParameters] = {v.view_name: v.camera.model_copy(deep=True) for v in all_views}
        stages: list[StageResult] = []

        # Helper to sync updated camera params back into bundles
        def _sync_cameras() -> None:
            for vb in train_bundles:
                vb.camera = cameras[vb.view_name]
            for vb in holdout_bundles:
                vb.camera = cameras[vb.view_name]

        # ---------------- Stage 1: Camera refinement ----------------
        t0 = time.perf_counter()
        mesh0 = self.body_model.generate(body_params)
        init_loss_1 = compute_joint_loss(body_params, mesh0, face_params, self.face_model, train_bundles, self.weights)
        lm_names = list(mesh0.landmarks.keys())
        lm_3d = np.array([mesh0.landmarks[n] for n in lm_names], dtype=np.float64)

        for vb in train_bundles:
            cam = cameras[vb.view_name]
            x0_cam = np.array([cam.azimuth_deg, cam.elevation_deg, cam.cx, cam.cy], dtype=np.float64)

            def cam_obj(vec: np.ndarray, cur_vb: ViewBundle = vb, cur_cam: CameraParameters = cam) -> float:
                az = float(vec[0])
                el = float(np.clip(vec[1], -35.0, 35.0))
                r_m, t_v, _ = build_camera_extrinsics(az, el, cur_cam.distance, target_z=cur_cam.target_z)
                tmp_cam = cur_cam.model_copy(
                    update={
                        "azimuth_deg": az,
                        "elevation_deg": el,
                        "cx": float(vec[2]),
                        "cy": float(vec[3]),
                        "r_w2c": r_m.tolist(),
                        "t_w2c": t_v.tolist(),
                    }
                )
                uv, _ = project_with_camera(lm_3d, tmp_cam)
                err = 0.0
                scale = float(max(64, cur_cam.image_height))
                for idx, name in enumerate(lm_names):
                    kp = cur_vb.keypoints.body_keypoints.get(name)
                    if kp is not None and kp.confidence >= 0.25:
                        err += kp.confidence * (((uv[idx, 0] - kp.x) / scale) ** 2 + ((uv[idx, 1] - kp.y) / scale) ** 2)
                # Mild prior keeping camera angle & center close to initial calibrated estimate
                prior = 0.0005 * ((az - cur_cam.azimuth_deg) ** 2 + (el - cur_cam.elevation_deg) ** 2)
                return err + prior

            res_cam = minimize(
                cam_obj,
                x0_cam,
                method="Powell",
                bounds=[
                    (cam.azimuth_deg - 25.0, cam.azimuth_deg + 25.0),
                    (-35.0, 35.0),
                    (0.1 * cam.image_width, 0.9 * cam.image_width),
                    (0.1 * cam.image_height, 0.9 * cam.image_height),
                ],
                options={"maxiter": min(12, self.max_stage_iterations)},
            )
            az_f = float(res_cam.x[0])
            el_f = float(np.clip(res_cam.x[1], -35.0, 35.0))
            r_m, t_v, _ = build_camera_extrinsics(az_f, el_f, cam.distance, target_z=cam.target_z)
            cameras[vb.view_name] = cam.model_copy(
                update={
                    "azimuth_deg": round(az_f, 4),
                    "elevation_deg": round(el_f, 4),
                    "cx": round(float(res_cam.x[2]), 4),
                    "cy": round(float(res_cam.x[3]), 4),
                    "r_w2c": r_m.tolist(),
                    "t_w2c": t_v.tolist(),
                }
            )
        _sync_cameras()
        end_loss_1 = compute_joint_loss(body_params, mesh0, face_params, self.face_model, train_bundles, self.weights)
        stages.append(
            StageResult(
                stage_index=1,
                stage_name=STAGE_SCHEDULE[0],
                iterations=min(12, self.max_stage_iterations),
                initial_loss=init_loss_1.total_loss,
                final_loss=end_loss_1.total_loss,
                loss_breakdown=end_loss_1,
                elapsed_sec=round(time.perf_counter() - t0, 4),
            )
        )

        # ---------------- Stage 2: Body proportions ----------------
        t0 = time.perf_counter()
        mesh_cur = self.body_model.generate(body_params)
        init_loss_2 = compute_joint_loss(body_params, mesh_cur, face_params, self.face_model, train_bundles, self.weights)
        x0_prop = np.array(
            [
                body_params.height_m,
                body_params.shoulder_width_ratio,
                body_params.waist_width_ratio,
                body_params.hip_width_ratio,
                body_params.arm_length_ratio,
                body_params.leg_length_ratio,
            ],
            dtype=np.float64,
        )

        def prop_obj(vec: np.ndarray) -> float:
            cand = body_params.model_copy(
                update={
                    "height_m": float(np.clip(vec[0], 1.35, 2.15)),
                    "shoulder_width_ratio": float(np.clip(vec[1], 0.72, 1.38)),
                    "waist_width_ratio": float(np.clip(vec[2], 0.68, 1.45)),
                    "hip_width_ratio": float(np.clip(vec[3], 0.72, 1.42)),
                    "arm_length_ratio": float(np.clip(vec[4], 0.82, 1.22)),
                    "leg_length_ratio": float(np.clip(vec[5], 0.82, 1.22)),
                }
            )
            m = self.body_model.generate(cand)
            return compute_joint_loss(cand, m, face_params, self.face_model, train_bundles, self.weights).total_loss

        res_prop = minimize(
            prop_obj,
            x0_prop,
            method="Powell",
            bounds=[(1.35, 2.15), (0.72, 1.38), (0.68, 1.45), (0.72, 1.42), (0.82, 1.22), (0.82, 1.22)],
            options={"maxiter": self.max_stage_iterations, "ftol": 1e-4},
        )
        body_params = body_params.model_copy(
            update={
                "height_m": float(np.clip(res_prop.x[0], 1.35, 2.15)),
                "shoulder_width_ratio": float(np.clip(res_prop.x[1], 0.72, 1.38)),
                "waist_width_ratio": float(np.clip(res_prop.x[2], 0.68, 1.45)),
                "hip_width_ratio": float(np.clip(res_prop.x[3], 0.72, 1.42)),
                "arm_length_ratio": float(np.clip(res_prop.x[4], 0.82, 1.22)),
                "leg_length_ratio": float(np.clip(res_prop.x[5], 0.82, 1.22)),
            }
        )
        mesh_cur = self.body_model.generate(body_params)
        end_loss_2 = compute_joint_loss(body_params, mesh_cur, face_params, self.face_model, train_bundles, self.weights)
        stages.append(
            StageResult(
                stage_index=2,
                stage_name=STAGE_SCHEDULE[1],
                iterations=int(getattr(res_prop, "nit", 1)),
                initial_loss=init_loss_2.total_loss,
                final_loss=end_loss_2.total_loss,
                loss_breakdown=end_loss_2,
                elapsed_sec=round(time.perf_counter() - t0, 4),
            )
        )

        # ---------------- Stage 3: Body shape betas ----------------
        t0 = time.perf_counter()
        init_loss_3 = end_loss_2
        betas_init = list(body_params.shape_betas) + [0.0] * max(0, 10 - len(body_params.shape_betas))
        x0_beta = np.array([betas_init[0], betas_init[1], betas_init[2], betas_init[3], body_params.chest_depth_ratio], dtype=np.float64)

        def beta_obj(vec: np.ndarray) -> float:
            b = list(betas_init)
            b[0], b[1], b[2], b[3] = [float(np.clip(x, -2.2, 2.2)) for x in vec[:4]]
            cand = body_params.model_copy(
                update={
                    "shape_betas": b[:10],
                    "chest_depth_ratio": float(np.clip(vec[4], 0.72, 1.38)),
                }
            )
            m = self.body_model.generate(cand)
            return compute_joint_loss(cand, m, face_params, self.face_model, train_bundles, self.weights).total_loss

        res_beta = minimize(
            beta_obj,
            x0_beta,
            method="Powell",
            bounds=[(-2.2, 2.2), (-2.2, 2.2), (-2.2, 2.2), (-2.2, 2.2), (0.72, 1.38)],
            options={"maxiter": self.max_stage_iterations, "ftol": 1e-4},
        )
        b_final = list(betas_init)
        b_final[0], b_final[1], b_final[2], b_final[3] = [float(np.clip(x, -2.2, 2.2)) for x in res_beta.x[:4]]
        body_params = body_params.model_copy(
            update={
                "shape_betas": b_final[:10],
                "chest_depth_ratio": float(np.clip(res_beta.x[4], 0.72, 1.38)),
            }
        )
        mesh_cur = self.body_model.generate(body_params)
        end_loss_3 = compute_joint_loss(body_params, mesh_cur, face_params, self.face_model, train_bundles, self.weights)
        stages.append(
            StageResult(
                stage_index=3,
                stage_name=STAGE_SCHEDULE[2],
                iterations=int(getattr(res_beta, "nit", 1)),
                initial_loss=init_loss_3.total_loss,
                final_loss=end_loss_3.total_loss,
                loss_breakdown=end_loss_3,
                elapsed_sec=round(time.perf_counter() - t0, 4),
            )
        )

        # ---------------- Stage 4: Head shape & macro face structure ----------------
        t0 = time.perf_counter()
        init_loss_4 = end_loss_3
        x0_head = np.array(
            [
                float(np.clip(body_params.head_ratio, 0.78, 1.30)),
                float(np.clip(face_params.identity_shape.face_width, -2.2, 2.2)),
                float(np.clip(face_params.identity_shape.face_height, -2.2, 2.2)),
                float(np.clip(face_params.identity_shape.jaw_width, -2.2, 2.2)),
                float(np.clip(face_params.identity_shape.chin_length, -2.2, 2.2)),
            ],
            dtype=np.float64,
        )

        def head_obj(vec: np.ndarray) -> float:
            cand_body = body_params.model_copy(update={"head_ratio": float(np.clip(vec[0], 0.78, 1.30))})
            cand_id = face_params.identity_shape.model_copy(
                update={
                    "face_width": float(np.clip(vec[1], -2.2, 2.2)),
                    "face_height": float(np.clip(vec[2], -2.2, 2.2)),
                    "jaw_width": float(np.clip(vec[3], -2.2, 2.2)),
                    "chin_length": float(np.clip(vec[4], -2.2, 2.2)),
                }
            )
            cand_face = face_params.model_copy(update={"identity_shape": cand_id})
            m = self.body_model.generate(cand_body)
            return compute_joint_loss(cand_body, m, cand_face, self.face_model, train_bundles, self.weights).total_loss

        res_head = minimize(
            head_obj,
            x0_head,
            method="Powell",
            bounds=[(0.78, 1.30), (-2.2, 2.2), (-2.2, 2.2), (-2.2, 2.2), (-2.2, 2.2)],
            options={"maxiter": max(6, self.max_stage_iterations // 2), "ftol": 1e-4},
        )
        body_params = body_params.model_copy(update={"head_ratio": float(np.clip(res_head.x[0], 0.78, 1.30))})
        face_params = face_params.model_copy(
            update={
                "identity_shape": face_params.identity_shape.model_copy(
                    update={
                        "face_width": float(np.clip(res_head.x[1], -2.2, 2.2)),
                        "face_height": float(np.clip(res_head.x[2], -2.2, 2.2)),
                        "jaw_width": float(np.clip(res_head.x[3], -2.2, 2.2)),
                        "chin_length": float(np.clip(res_head.x[4], -2.2, 2.2)),
                    }
                )
            }
        )
        mesh_cur = self.body_model.generate(body_params)
        end_loss_4 = compute_joint_loss(body_params, mesh_cur, face_params, self.face_model, train_bundles, self.weights)
        stages.append(
            StageResult(
                stage_index=4,
                stage_name=STAGE_SCHEDULE[3],
                iterations=int(getattr(res_head, "nit", 1)),
                initial_loss=init_loss_4.total_loss,
                final_loss=end_loss_4.total_loss,
                loss_breakdown=end_loss_4,
                elapsed_sec=round(time.perf_counter() - t0, 4),
            )
        )

        # ---------------- Stage 5: Facial features (decoupled identity + expression + head pose) ----------------
        t0 = time.perf_counter()
        init_loss_5 = end_loss_4
        head_origin = mesh_cur.joints["head"]
        face_obs = [
            FaceObservation(
                view_name=vb.view_name,
                camera=vb.camera,
                keypoints=vb.keypoints,
                head_origin_world=head_origin,
            )
            for vb in train_bundles
        ]
        face_fit = fit_face_multiview_decoupled(
            face_obs,
            initial_identity=face_params.identity_shape,
            model=self.face_model,
            max_nfev=max(40, self.max_stage_iterations * 3),
        )
        face_params = face_fit.face_parameters
        end_loss_5 = compute_joint_loss(body_params, mesh_cur, face_params, self.face_model, train_bundles, self.weights)
        stages.append(
            StageResult(
                stage_index=5,
                stage_name=STAGE_SCHEDULE[4],
                iterations=max(1, self.max_stage_iterations),
                initial_loss=init_loss_5.total_loss,
                final_loss=end_loss_5.total_loss,
                loss_breakdown=end_loss_5,
                elapsed_sec=round(time.perf_counter() - t0, 4),
            )
        )

        # ---------------- Stage 6: Local geometry (low-frequency symmetric radial refinement) ----------------
        t0 = time.perf_counter()
        init_loss_6 = end_loss_5
        local_offsets = np.zeros_like(mesh_cur.vertices, dtype=np.float64)
        # Parameterize smooth global-to-part radial scale corrections (torso, arms, legs)
        x0_loc = np.zeros(3, dtype=np.float64)

        def _build_part_offsets(scales: np.ndarray) -> np.ndarray:
            off = np.zeros_like(mesh_cur.vertices, dtype=np.float64)
            # Part ids: 0=torso, 1=head, 2=arm, 3=leg
            xy_vec = mesh_cur.vertices[:, :2].copy()
            xy_vec -= np.mean(xy_vec, axis=0, keepdims=True)
            for pid, s in [(0, scales[0]), (2, scales[1]), (3, scales[2])]:
                mask_p = mesh_cur.part_ids == pid
                off[mask_p, 0] = float(np.clip(s, -0.08, 0.08)) * mesh_cur.normals[mask_p, 0]
                off[mask_p, 1] = float(np.clip(s, -0.08, 0.08)) * mesh_cur.normals[mask_p, 1]
            return off

        def loc_obj(vec: np.ndarray) -> float:
            off = _build_part_offsets(vec)
            return compute_joint_loss(
                body_params,
                mesh_cur,
                face_params,
                self.face_model,
                train_bundles,
                self.weights,
                local_offsets=off,
            ).total_loss

        res_loc = minimize(
            loc_obj,
            x0_loc,
            method="Powell",
            bounds=[(-0.04, 0.04), (-0.03, 0.03), (-0.03, 0.03)],
            options={"maxiter": max(5, self.max_stage_iterations // 2), "ftol": 1e-4},
        )
        local_offsets = _build_part_offsets(res_loc.x)
        mesh_refined = BodyMeshResult(
            vertices=mesh_cur.vertices + local_offsets,
            faces=mesh_cur.faces,
            uvs=mesh_cur.uvs,
            normals=mesh_cur.normals,
            joints=mesh_cur.joints,
            landmarks=mesh_cur.landmarks,
            skin_weights=mesh_cur.skin_weights,
            bone_names=mesh_cur.bone_names,
            bone_parents=mesh_cur.bone_parents,
            part_ids=mesh_cur.part_ids,
        )
        end_loss_6 = compute_joint_loss(
            body_params,
            mesh_cur,
            face_params,
            self.face_model,
            train_bundles,
            self.weights,
            local_offsets=local_offsets,
        )
        stages.append(
            StageResult(
                stage_index=6,
                stage_name=STAGE_SCHEDULE[5],
                iterations=int(getattr(res_loc, "nit", 1)),
                initial_loss=init_loss_6.total_loss,
                final_loss=end_loss_6.total_loss,
                loss_breakdown=end_loss_6,
                elapsed_sec=round(time.perf_counter() - t0, 4),
            )
        )

        # ---------------- Stage 7: Multi-view texture projection ----------------
        t0 = time.perf_counter()
        init_loss_7 = compute_joint_loss(
            body_params,
            mesh_refined,
            face_params,
            self.face_model,
            train_bundles,
            self.weights,
            include_texture=True,
        )
        tex_bake = bake_multiview_uv_atlas(
            mesh_refined.vertices,
            mesh_refined.faces,
            mesh_refined.uvs,
            mesh_refined.normals,
            [v.image for v in train_bundles],
            [v.camera for v in train_bundles],
            [v.fg_mask for v in train_bundles],
            resolution=self.texture_resolution,
        )
        end_loss_7 = init_loss_7
        stages.append(
            StageResult(
                stage_index=7,
                stage_name=STAGE_SCHEDULE[6],
                iterations=1,
                initial_loss=init_loss_7.total_loss,
                final_loss=end_loss_7.total_loss,
                loss_breakdown=end_loss_7,
                elapsed_sec=round(time.perf_counter() - t0, 4),
            )
        )

        # Mandatory hold-out view evaluation (without updating any parameters on holdout!)
        holdout_loss: LossBreakdown | None = None
        if holdout_bundles:
            holdout_loss = compute_joint_loss(
                body_params,
                mesh_refined,
                face_params,
                self.face_model,
                holdout_bundles,
                self.weights,
                include_texture=True,
            )

        return JointOptimizationResult(
            body_params=body_params,
            body_mesh=mesh_refined,
            face_params=face_params,
            cameras=cameras,
            local_offsets=local_offsets,
            texture_bake=tex_bake,
            stages=stages,
            final_train_loss=end_loss_7,
            holdout_loss=holdout_loss,
            train_views=[v.view_name for v in train_bundles],
            holdout_views=[v.view_name for v in holdout_bundles],
        )
