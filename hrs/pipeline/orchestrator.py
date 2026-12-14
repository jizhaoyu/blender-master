"""Checkpointed end-to-end Human Reconstruction System (HRS) pipeline."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

from hrs.blender.exporter import (
    export_blender_payload_json,
    export_obj_with_texture,
    generate_bpy_import_script,
)
from hrs.body.fitter import BodyObservation, fit_body_multiview
from hrs.body.parametric_model import NativeParametricBodyModel, normalize_to_canonical_pose
from hrs.body.smplx_adapter import SMPLXAdapter
from hrs.core.exceptions import PipelineCheckpointError, ReferenceTypeError
from hrs.core.schemas import (
    BodyParameters,
    CameraParameters,
    FaceParameters,
    HumanProfile,
    ImageQualityReport,
    KeypointSet2D,
    ReconstructionConfig,
    ReferenceAssetType,
    SegmentationResult,
    ViewInput,
)
from hrs.face.adapters import DECAAdapter, FLAMEAdapter
from hrs.face.fitter import FaceObservation, fit_face_multiview_decoupled
from hrs.face.parametric_face import NativeParametricFaceModel
from hrs.models.registry import ModelRegistry
from hrs.reconstruction.losses import ViewBundle, build_view_bundle
from hrs.reconstruction.optimizer import MultiViewJointOptimizer
from hrs.texture.uv_texture import bake_multiview_uv_atlas
from hrs.validation.evaluator import evaluate_holdout_and_multiview
from hrs.vision.camera import estimate_camera_parameters
from hrs.vision.consistency import compute_multiview_consistency
from hrs.vision.keypoints import extract_keypoints_2d
from hrs.vision.quality import assess_image_quality
from hrs.vision.segmentation import segment_human_foreground


logger = logging.getLogger("hrs.pipeline")


class HumanReconstructionPipeline:
    """End-to-end checkpointed pipeline turning multi-view images into a canonical 3D character."""

    def __init__(
        self,
        workspace_root: Path | str,
        config: ReconstructionConfig | None = None,
        registry: ModelRegistry | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.config = config or ReconstructionConfig()
        self.registry = registry or ModelRegistry()

        self.run_dir = self.workspace_root / self.config.run_id
        self.ckpt_dir = self.run_dir / "checkpoints"
        self.export_dir = self.run_dir / "exports"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.ckpt_dir.mkdir(parents=True, exist_ok=True)
        self.export_dir.mkdir(parents=True, exist_ok=True)

    def _state_path(self) -> Path:
        return self.ckpt_dir / "pipeline_state.json"

    def _save_checkpoint(self, stage_name: str, payload: dict[str, Any]) -> Path:
        ckpt_path = self.ckpt_dir / f"{stage_name}.json"
        ckpt_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        state = self._load_state()
        completed = state.get("completed_stages", [])
        if stage_name not in completed:
            completed.append(stage_name)
        state["run_id"] = self.config.run_id
        state["completed_stages"] = completed
        state["last_stage"] = stage_name
        self._state_path().write_text(json.dumps(state, indent=2), encoding="utf-8")
        return ckpt_path

    def _load_state(self) -> dict[str, Any]:
        sp = self._state_path()
        if not sp.is_file():
            return {"run_id": self.config.run_id, "completed_stages": []}
        try:
            return json.loads(sp.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise PipelineCheckpointError(f"Corrupted pipeline state at {sp}: {exc}") from exc

    def _load_checkpoint(self, stage_name: str) -> dict[str, Any] | None:
        ckpt_path = self.ckpt_dir / f"{stage_name}.json"
        if not ckpt_path.is_file():
            return None
        return json.loads(ckpt_path.read_text(encoding="utf-8"))

    @staticmethod
    def _load_image(view: ViewInput, in_memory_images: dict[str, np.ndarray] | None) -> np.ndarray:
        if in_memory_images and view.view_name in in_memory_images:
            return in_memory_images[view.view_name]
        if view.image_path:
            img = cv2.imread(view.image_path, cv2.IMREAD_UNCHANGED)
            if img is None:
                raise FileNotFoundError(f"Failed to read image for view '{view.view_name}': {view.image_path}")
            return img
        raise ValueError(f"View '{view.view_name}' has neither image_path nor in-memory array.")

    def _resolve_backends(self) -> tuple[str, str, list[str]]:
        warnings: list[str] = []
        body_backend = "native_parametric_body"
        if self.config.body_backend == "smplx":
            adapter = SMPLXAdapter(registry=self.registry)
            dec = adapter.initialize(
                accept_license=self.config.accept_noncommercial_models,
                commercial_use=self.config.commercial_use,
                allow_fallback=self.config.allow_fallback_to_native,
            )
            body_backend = adapter.active_backend
            if dec.get("used_fallback"):
                warnings.append(f"Body backend fell back to native: {dec.get('fallback_reason')}")

        face_backend = "native_parametric_face"
        if self.config.face_backend in {"flame", "deca"}:
            f_adapter = FLAMEAdapter(registry=self.registry) if self.config.face_backend == "flame" else DECAAdapter(registry=self.registry)
            dec = f_adapter.initialize(
                accept_license=self.config.accept_noncommercial_models,
                commercial_use=self.config.commercial_use,
                allow_fallback=self.config.allow_fallback_to_native,
            )
            face_backend = f_adapter.active_backend
            if dec.get("used_fallback"):
                warnings.append(f"Face backend fell back to native: {dec.get('fallback_reason')}")

        return body_backend, face_backend, warnings

    def run(
        self,
        views: Sequence[ViewInput],
        *,
        in_memory_images: dict[str, np.ndarray] | None = None,
        resume: bool = False,
        strict_photogrammetry: bool = False,
    ) -> HumanProfile:
        """Execute full reconstruction pipeline with checkpoints and hold-out view validation."""
        if not views:
            raise ValueError("At least one input view is required.")

        warnings: list[str] = []
        non_concept = [v for v in views if v.reference_type != ReferenceAssetType.CONCEPT_REFERENCE]
        if not non_concept:
            msg = (
                "All provided views are tagged CONCEPT_REFERENCE; concept art is artistic inspiration, "
                "not photogrammetric ground truth."
            )
            if strict_photogrammetry:
                raise ReferenceTypeError(msg)
            warnings.append(msg)

        body_backend_used, face_backend_used, backend_warnings = self._resolve_backends()
        warnings.extend(backend_warnings)

        # Assign hold-out views: explicit config/flag, or auto hold out last view when >= 3 views
        explicit_holdouts = set(self.config.holdout_view_names) | {v.view_name for v in views if v.is_holdout}
        if not explicit_holdouts and len(views) >= 3:
            explicit_holdouts = {views[-1].view_name}

        # ---------------- Stage A: Vision Analysis ----------------
        images_map: dict[str, np.ndarray] = {v.view_name: self._load_image(v, in_memory_images) for v in views}
        fg_masks: dict[str, np.ndarray] = {}
        quality_reports: dict[str, ImageQualityReport] = {}
        seg_reports: dict[str, SegmentationResult] = {}
        keypoints_map: dict[str, KeypointSet2D] = {}
        cameras_map: dict[str, CameraParameters] = {}

        vision_ckpt = self._load_checkpoint("01_vision") if resume else None
        if vision_ckpt is not None:
            for v in views:
                vn = v.view_name
                quality_reports[vn] = ImageQualityReport.model_validate(vision_ckpt["quality"][vn])
                seg_reports[vn] = SegmentationResult.model_validate(vision_ckpt["segmentation"][vn])
                keypoints_map[vn] = KeypointSet2D.model_validate(vision_ckpt["keypoints"][vn])
                cameras_map[vn] = CameraParameters.model_validate(vision_ckpt["cameras"][vn])
                mask_p = Path(seg_reports[vn].mask_path) if seg_reports[vn].mask_path else None
                if mask_p and mask_p.is_file():
                    fg_masks[vn] = cv2.imread(str(mask_p), cv2.IMREAD_GRAYSCALE)
                else:
                    fg_masks[vn], _ = segment_human_foreground(images_map[vn], view_name=vn)
            consistency_score = float(vision_ckpt["consistency_score"])
        else:
            masks_dir = self.run_dir / "masks"
            masks_dir.mkdir(parents=True, exist_ok=True)
            for v in views:
                vn = v.view_name
                img = images_map[vn]
                quality_reports[vn] = assess_image_quality(img, view_name=vn)
                fg_mask, seg_res = segment_human_foreground(img, view_name=vn)
                kps = extract_keypoints_2d(img, fg_mask, view_name=vn, view_hint=v.view_hint)
                # Recompute region stats using detected keypoints
                fg_mask, seg_res = segment_human_foreground(img, view_name=vn, keypoints=kps)
                mask_path = masks_dir / f"{vn}_mask.png"
                cv2.imwrite(str(mask_path), fg_mask)
                seg_res = seg_res.model_copy(update={"mask_path": str(mask_path)})

                cam = estimate_camera_parameters(
                    fg_mask,
                    keypoints=kps,
                    view_name=vn,
                    view_hint=v.view_hint,
                    projection_mode=self.config.projection_mode,
                    focal_length_mm=v.focal_length_mm,
                )
                fg_masks[vn] = fg_mask
                seg_reports[vn] = seg_res
                keypoints_map[vn] = kps
                cameras_map[vn] = cam

            cons = compute_multiview_consistency(
                [images_map[v.view_name] for v in views],
                [fg_masks[v.view_name] for v in views],
                [seg_reports[v.view_name] for v in views],
                [keypoints_map[v.view_name] for v in views],
            )
            consistency_score = float(cons["consistency_score"])
            warnings.extend(cons.get("warnings", []))

            self._save_checkpoint(
                "01_vision",
                {
                    "quality": {k: v.model_dump(mode="json") for k, v in quality_reports.items()},
                    "segmentation": {k: v.model_dump(mode="json") for k, v in seg_reports.items()},
                    "keypoints": {k: v.model_dump(mode="json") for k, v in keypoints_map.items()},
                    "cameras": {k: v.model_dump(mode="json") for k, v in cameras_map.items()},
                    "consistency_score": consistency_score,
                },
            )

        # Build view bundles (splitting train vs holdout)
        view_bundles: list[ViewBundle] = []
        for v in views:
            vn = v.view_name
            view_bundles.append(
                build_view_bundle(
                    view_name=vn,
                    image=images_map[vn],
                    fg_mask=fg_masks[vn],
                    keypoints=keypoints_map[vn],
                    camera=cameras_map[vn],
                    is_holdout=(vn in explicit_holdouts),
                )
            )
        train_bundles = [vb for vb in view_bundles if not vb.is_holdout] or view_bundles

        # ---------------- Stage B: Initial Body + Decoupled Face Fit ----------------
        body_model = NativeParametricBodyModel(radial_segments=16)
        face_model = NativeParametricFaceModel()

        init_ckpt = self._load_checkpoint("02_init_fit") if resume else None
        if init_ckpt is not None:
            init_body_params = BodyParameters.model_validate(init_ckpt["body"])
            init_face_params = FaceParameters.model_validate(init_ckpt["face"])
        else:
            body_obs = [
                BodyObservation(
                    view_name=vb.view_name,
                    camera=vb.camera,
                    fg_mask=vb.fg_mask,
                    keypoints=vb.keypoints,
                )
                for vb in train_bundles
            ]
            body_fit = fit_body_multiview(
                body_obs,
                initial_params=BodyParameters(pose_name=self.config.canonical_pose),
                model=body_model,
                max_iter=self.config.max_stage_iterations,
            )
            init_body_params = body_fit.parameters

            head_origin = body_fit.mesh.joints["head"]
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
                model=face_model,
                max_nfev=max(40, self.config.max_stage_iterations * 2),
            )
            init_face_params = face_fit.face_parameters
            self._save_checkpoint(
                "02_init_fit",
                {
                    "body": init_body_params.model_dump(mode="json"),
                    "face": init_face_params.model_dump(mode="json"),
                },
            )

        # ---------------- Stage C: 7-Stage 6-Term Joint Optimization ----------------
        optimizer = MultiViewJointOptimizer(
            body_model=body_model,
            face_model=face_model,
            weights=self.config.loss_weights,
            max_stage_iterations=self.config.max_stage_iterations,
            texture_resolution=self.config.texture_resolution,
        )
        joint_res = optimizer.optimize(
            view_bundles,
            initial_body=init_body_params,
            initial_face=init_face_params,
        )
        self._save_checkpoint(
            "03_joint_opt",
            {
                "body": joint_res.body_params.model_dump(mode="json"),
                "face": joint_res.face_params.model_dump(mode="json"),
                "stages": [s.model_dump(mode="json") for s in joint_res.stages],
            },
        )

        # ---------------- Stage D: Canonical Pose Normalization & Holdout Validation ----------------
        canonical_body = normalize_to_canonical_pose(joint_res.body_params, target_pose=self.config.canonical_pose)
        canonical_mesh = body_model.generate(canonical_body)
        # Re-bake texture onto canonical mesh if pose changed, else reuse joint_res.texture_bake
        if canonical_body == joint_res.body_params:
            final_mesh = joint_res.body_mesh
            tex_bake = joint_res.texture_bake
        else:
            final_mesh = canonical_mesh
            tex_bake = bake_multiview_uv_atlas(
                final_mesh.vertices,
                final_mesh.faces,
                final_mesh.uvs,
                final_mesh.normals,
                [v.image for v in train_bundles],
                [v.camera for v in train_bundles],
                [v.fg_mask for v in train_bundles],
                resolution=self.config.texture_resolution,
            )

        # Sync updated cameras into view_bundles for holdout validation
        for vb in view_bundles:
            vb.camera = joint_res.cameras[vb.view_name]
        holdout_report = evaluate_holdout_and_multiview(
            joint_res.body_mesh,
            view_bundles,
            vertex_colors_rgb=joint_res.texture_bake.vertex_colors_rgb,
        )
        warnings.extend(holdout_report.warnings)

        # ---------------- Stage E: Blender Payload, OBJ, & Profile Export ----------------
        obj_artifacts = export_obj_with_texture(
            final_mesh,
            self.export_dir / "character.obj",
            texture_bgr=tex_bake.uv_atlas_bgr,
        )
        payload_path = export_blender_payload_json(
            final_mesh,
            canonical_body,
            joint_res.face_params,
            self.export_dir / "blender_payload.json",
            texture_path=obj_artifacts.get("albedo_png"),
        )
        bpy_script = generate_bpy_import_script(
            payload_path,
            self.export_dir / "import_hrs_blender.py",
        )

        artifacts = {
            **obj_artifacts,
            "blender_payload_json": str(payload_path),
            "bpy_import_script": str(bpy_script),
        }

        profile = HumanProfile(
            run_id=self.config.run_id,
            canonical_pose=self.config.canonical_pose,
            body_backend_used=body_backend_used,
            face_backend_used=face_backend_used,
            body=canonical_body,
            face=joint_res.face_params,
            cameras=joint_res.cameras,
            quality_reports=quality_reports,
            segmentation_reports=seg_reports,
            multiview_consistency_score=consistency_score,
            stages=joint_res.stages,
            holdout_report=holdout_report,
            artifacts=artifacts,
            warnings=warnings,
        )
        profile_path = self.export_dir / "human_profile.json"
        profile_path.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
        artifacts["human_profile_json"] = str(profile_path)
        profile = profile.model_copy(update={"artifacts": artifacts})
        profile_path.write_text(profile.model_dump_json(indent=2), encoding="utf-8")

        self._save_checkpoint("04_export_complete", {"human_profile_json": str(profile_path)})
        return profile
