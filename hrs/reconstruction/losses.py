"""6-term objective function for multi-view joint human & face reconstruction.

L = w1 * L_landmark
  + w2 * L_silhouette
  + w3 * L_geometry
  + w4 * L_identity
  + w5 * L_texture
  + w6 * L_regularization
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np

from hrs.body.parametric_model import BodyMeshResult
from hrs.core.schemas import (
    BodyParameters,
    CameraParameters,
    FaceParameters,
    KeypointSet2D,
    LossBreakdown,
    LossWeights,
)
from hrs.face.parametric_face import FACE_LANDMARK_NAMES, NativeParametricFaceModel
from hrs.texture.uv_texture import sample_multiview_vertex_colors
from hrs.vision.camera import project_with_camera, render_mesh_silhouette


@dataclass
class ViewBundle:
    """Prepared per-view tensors used inside the joint reconstruction objective."""

    view_name: str
    image: np.ndarray
    fg_mask: np.ndarray
    dist_out: np.ndarray
    keypoints: KeypointSet2D
    camera: CameraParameters
    is_holdout: bool = False


def build_view_bundle(
    view_name: str,
    image: np.ndarray,
    fg_mask: np.ndarray,
    keypoints: KeypointSet2D,
    camera: CameraParameters,
    is_holdout: bool = False,
) -> ViewBundle:
    """Precompute distance field for a view bundle."""
    inv = (1 - (fg_mask > 0).astype(np.uint8)).astype(np.uint8)
    dist_out = cv2.distanceTransform(inv, cv2.DIST_L2, 3)
    return ViewBundle(
        view_name=view_name,
        image=image,
        fg_mask=fg_mask,
        dist_out=dist_out,
        keypoints=keypoints,
        camera=camera,
        is_holdout=is_holdout,
    )


def compute_joint_loss(
    body_params: BodyParameters,
    body_mesh: BodyMeshResult,
    face_params: FaceParameters,
    face_model: NativeParametricFaceModel,
    views: Sequence[ViewBundle],
    weights: LossWeights,
    *,
    local_offsets: np.ndarray | None = None,
    include_texture: bool = False,
) -> LossBreakdown:
    """Evaluate all 6 objective terms and return a detailed `LossBreakdown`."""
    verts = body_mesh.vertices if local_offsets is None else (body_mesh.vertices + local_offsets)
    lm_names = list(body_mesh.landmarks.keys())
    lm_3d = np.array([body_mesh.landmarks[n] for n in lm_names], dtype=np.float64)
    head_origin = body_mesh.joints["head"]

    # 1. L_landmark (body + face 2D reprojection error normalized by image height)
    lm_err_terms: list[float] = []
    for vb in views:
        scale = float(max(64, vb.camera.image_height))
        uv_body, _ = project_with_camera(lm_3d, vb.camera)
        for idx, name in enumerate(lm_names):
            kp = vb.keypoints.body_keypoints.get(name)
            if kp is None or kp.confidence < 0.2:
                continue
            dx = (float(uv_body[idx, 0]) - kp.x) / scale
            dy = (float(uv_body[idx, 1]) - kp.y) / scale
            lm_err_terms.append(kp.confidence * (dx * dx + dy * dy))

        expr = face_params.per_view_expression.get(vb.view_name)
        pose = face_params.per_view_head_pose.get(vb.view_name)
        face_lm_3d = face_model.evaluate_landmarks(
            face_params.identity_shape,
            expression=expr,
            head_pose=pose,
            head_origin_world=head_origin,
        )
        uv_face, _ = project_with_camera(face_lm_3d, vb.camera)
        for idx, name in enumerate(FACE_LANDMARK_NAMES):
            kp = vb.keypoints.face_keypoints.get(name)
            if kp is None or kp.confidence < 0.2:
                continue
            dx = (float(uv_face[idx, 0]) - kp.x) / scale
            dy = (float(uv_face[idx, 1]) - kp.y) / scale
            lm_err_terms.append(0.6 * kp.confidence * (dx * dx + dy * dy))

    l_landmark = float(np.mean(lm_err_terms)) if lm_err_terms else 0.0

    # 2. L_silhouette (1 - IoU + normalized exterior Chamfer distance)
    iou_losses: list[float] = []
    chamfer_losses: list[float] = []
    sample_v = verts[::3]
    for vb in views:
        h_img, w_img = vb.fg_mask.shape[:2]
        rendered = render_mesh_silhouette(verts, body_mesh.faces, vb.camera)
        a = rendered > 0
        b = vb.fg_mask > 0
        union = int(np.sum(a | b))
        iou = float(np.sum(a & b) / union) if union > 0 else 1.0
        iou_losses.append(1.0 - iou)

        uv_v, _ = project_with_camera(sample_v, vb.camera)
        ui = np.clip(np.round(uv_v[:, 0]).astype(np.int32), 0, w_img - 1)
        vi = np.clip(np.round(uv_v[:, 1]).astype(np.int32), 0, h_img - 1)
        d_norm = vb.dist_out[vi, ui] / float(max(64, h_img))
        chamfer_losses.append(float(np.mean(d_norm * d_norm)))

    l_silhouette = (
        0.7 * float(np.mean(iou_losses)) + 0.3 * float(np.mean(chamfer_losses))
        if iou_losses
        else 0.0
    )

    # 3. L_geometry (proportion balance + bilateral symmetry + local offset smoothness)
    prop_vals = np.array(
        [
            body_params.head_ratio,
            body_params.shoulder_width_ratio,
            body_params.chest_depth_ratio,
            body_params.waist_width_ratio,
            body_params.hip_width_ratio,
            body_params.arm_length_ratio,
            body_params.leg_length_ratio,
        ],
        dtype=np.float64,
    )
    prop_dev = float(np.mean((prop_vals - 1.0) ** 2))
    sym_diff = abs(
        float(body_mesh.landmarks["left_shoulder"][2] - body_mesh.landmarks["right_shoulder"][2])
    ) + abs(float(body_mesh.landmarks["left_hip"][2] - body_mesh.landmarks["right_hip"][2]))
    offset_energy = float(np.mean(local_offsets ** 2)) * 20.0 if local_offsets is not None else 0.0
    l_geometry = prop_dev + 0.5 * sym_diff + offset_energy

    # 4. L_identity (cross-view facial identity stability & bounded deviation)
    id_vals = np.array(
        [float(getattr(face_params.identity_shape, f)) for f in type(face_params.identity_shape).model_fields],
        dtype=np.float64,
    )
    expr_norms: list[float] = []
    for expr in face_params.per_view_expression.values():
        ev = [float(getattr(expr, f)) for f in type(expr).model_fields]
        expr_norms.append(float(np.mean(np.square(ev))))
    l_identity = 0.05 * float(np.mean(id_vals ** 2)) + 0.08 * (float(np.mean(expr_norms)) if expr_norms else 0.0)

    # 5. L_texture (multi-view photometric consistency)
    if include_texture and len(views) >= 2:
        _, photo_l1, _ = sample_multiview_vertex_colors(
            verts,
            body_mesh.normals,
            [v.image for v in views],
            [v.camera for v in views],
            [v.fg_mask for v in views],
        )
        l_texture = float(photo_l1)
    else:
        l_texture = 0.0

    # 6. L_regularization (betas L2 prior + local offset magnitude)
    betas_arr = np.asarray(body_params.shape_betas, dtype=np.float64)
    l_regularization = 0.04 * float(np.mean(betas_arr ** 2)) + (
        0.5 * float(np.mean(local_offsets ** 2)) if local_offsets is not None else 0.0
    )

    total = (
        weights.w1_landmark * l_landmark
        + weights.w2_silhouette * l_silhouette
        + weights.w3_geometry * l_geometry
        + weights.w4_identity * l_identity
        + weights.w5_texture * l_texture
        + weights.w6_regularization * l_regularization
    )
    return LossBreakdown(
        l_landmark=round(l_landmark, 6),
        l_silhouette=round(l_silhouette, 6),
        l_geometry=round(l_geometry, 6),
        l_identity=round(l_identity, 6),
        l_texture=round(l_texture, 6),
        l_regularization=round(l_regularization, 6),
        total_loss=round(float(total), 6),
        details={"num_views": len(views)},
    )
