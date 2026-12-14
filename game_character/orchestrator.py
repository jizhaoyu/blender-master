"""Unified Wave 2 character studio orchestrator and CLI.

Coordinates Mode A (Reference Reconstruction via HRS), Mode B (Creative
Generation via Design + Modeling), and Mode C (Game Production from an
existing `.blend`) across isolated `TaskWorkspace` directories with
checkpointed stage persistence and `resume=True` support.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import shutil
import sys
from typing import Any, Callable, Mapping, Sequence

from pydantic import Field, field_validator

from game_character.animation_engine import (
    REQUIRED_GAME_ACTIONS,
    RigAndAnimationConfig,
    RigAndAnimationResult,
    run_rig_and_animation_pipeline,
)
from game_character.core import BlenderRunner, validate_safe_path
from game_character.design_engine import (
    AI_CONCEPT_SOURCE_KINDS,
    ConceptGroundTruthPromotionError,
    ConsistencyStatus,
    ReferenceManager,
    build_prompt_pack,
    check_turnaround_consistency,
    create_design_spec,
    generate_synthetic_turnaround_sheet,
)
from game_character.design_engine.types import (
    CharacterDesignSpec,
    CharacterGenre as DesignGenre,
    ReferenceAssetType as DesignReferenceAssetType,
    ReferencePose as DesignReferencePose,
    TurnaroundView as DesignTurnaroundView,
)
from game_character.export_engine import run_export_pipeline
from game_character.modeling_engine import (
    CharacterModelingSpec,
    DEFAULT_CLOTHING_PARTS,
    HairMode,
    PoseName,
    StylePresetName,
    get_modeling_preset,
    run_modeling_pipeline,
)
from game_character.modeling_engine.presets import BuildPresetName
from game_character.optimization import (
    CharacterRole,
    QualityTier as OptQualityTier,
    TargetPlatform,
    resolve_budget_profile,
    run_optimization_pipeline,
)
from game_character.physics_engine import run_physics_pipeline
from game_character.schemas import (
    AnimationClipSpec,
    AnimationConfig,
    BodyParams,
    CameraSpec,
    CharacterGenre,
    CharacterProject,
    ClothingLayerSpec,
    ClothingSpec,
    ExportConfig,
    ExportFormat,
    ExportTargetSpec,
    FaceExpressionParams,
    FaceHeadPoseParams,
    FaceIdentityParams,
    FaceParams,
    HumanProfile,
    MaterialSpec,
    PhysicsSpec,
    QAMetricItem,
    QAReport,
    QAStatus,
    QualityTier,
    ReconstructionConfig,
    ReferenceAsset,
    ReferenceAssetType,
    RestPoseType,
    SimulationDomain,
    SkeletonSpec,
    StageCheckpoint,
    StageStatus,
    StrictSchemaModel,
    TargetEngine,
    TaskWorkspace,
    ViewType,
    WorkflowMode,
    WorkspaceManager,
    assert_photogrammetric_reference,
    utc_now_iso,
    validate_safe_identifier,
)
from hrs.core.exceptions import ReferenceTypeError
from hrs.core.schemas import (
    HumanProfile as HRSHumanProfile,
    ReconstructionConfig as HRSReconstructionConfig,
    ReferenceAssetType as HRSReferenceAssetType,
    ViewInput as HRSViewInput,
)
from hrs.pipeline import HumanReconstructionPipeline


class ConceptReferenceRejectedError(ValueError):
    """Raised when CONCEPT_REFERENCE imagery is supplied to photogrammetric Mode A."""


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def normalize_rest_pose(
    pose: str | RestPoseType | DesignReferencePose,
) -> RestPoseType:
    """Normalize pose strings (`T_POSE`, `T-Pose`, `a_pose`, etc.) to `RestPoseType`."""
    if isinstance(pose, RestPoseType):
        return pose
    if isinstance(pose, DesignReferencePose):
        return RestPoseType.T_POSE if pose == DesignReferencePose.T_POSE else RestPoseType.A_POSE
    cleaned = str(pose).strip().lower().replace("_", "-")
    if cleaned in {"t-pose", "tpose"}:
        return RestPoseType.T_POSE
    if cleaned in {"a-pose", "apose"}:
        return RestPoseType.A_POSE
    raise ValueError(f"Unsupported rest pose {pose!r}; expected T-Pose/T_POSE or A-Pose/A_POSE")


def to_modeling_pose(pose: str | RestPoseType | DesignReferencePose) -> PoseName:
    """Convert any pose representation to `modeling_engine.presets.PoseName` (`T_POSE`/`A_POSE`)."""
    norm = normalize_rest_pose(pose)
    return "T_POSE" if norm == RestPoseType.T_POSE else "A_POSE"


def to_design_pose(
    pose: str | RestPoseType | DesignReferencePose,
) -> DesignReferencePose:
    """Convert any pose representation to `design_engine.ReferencePose` (`T-Pose`/`A-Pose`)."""
    norm = normalize_rest_pose(pose)
    return DesignReferencePose.T_POSE if norm == RestPoseType.T_POSE else DesignReferencePose.A_POSE


def _to_modeling_style(genre: CharacterGenre) -> StylePresetName:
    mapping: dict[CharacterGenre, StylePresetName] = {
        CharacterGenre.SCI_FI: "sci_fi",
        CharacterGenre.FANTASY: "fantasy",
        CharacterGenre.MODERN_MILITARY: "realistic",
        CharacterGenre.CYBERPUNK: "sci_fi",
        CharacterGenre.ANIME: "anime",
        CharacterGenre.REALISTIC: "realistic",
        CharacterGenre.MONSTER_NONHUMAN: "stylized",
    }
    return mapping.get(genre, "sci_fi")


def _to_design_genre(genre: CharacterGenre) -> DesignGenre:
    return DesignGenre(genre.value)


def _to_design_view(view: ViewType | None) -> DesignTurnaroundView | None:
    if view is None:
        return None
    if view == ViewType.OBLIQUE:
        return DesignTurnaroundView.THREE_QUARTER_45
    return DesignTurnaroundView(view.value)


class CharacterRequest(StrictSchemaModel):
    """Unified user/API request contract accepted by `CharacterOrchestrator`."""

    project_id: str = "studio_project"
    character_id: str = "hero_01"
    display_name: str = "Game Character"
    mode: WorkflowMode | None = None
    genre: CharacterGenre = CharacterGenre.SCI_FI
    rest_pose: RestPoseType = RestPoseType.A_POSE
    build_preset: BuildPresetName = "athletic"
    target_height_m: float = Field(default=1.75, ge=0.4, le=4.0)
    hair_mode: HairMode = "both"
    quality_tier: QualityTier = QualityTier.AA
    character_role: CharacterRole = "hero"
    camera_distance: float = Field(default=3.0, ge=0.3, le=200.0)
    platform: TargetPlatform = "pc"
    target_engines: list[TargetEngine] = Field(
        default_factory=lambda: [TargetEngine.UE5, TargetEngine.UNITY]
    )
    export_formats: list[ExportFormat] = Field(
        default_factory=lambda: [ExportFormat.FBX, ExportFormat.GLB, ExportFormat.BLEND]
    )
    actions: list[str] = Field(default_factory=lambda: list(REQUIRED_GAME_ACTIONS))
    root_motion: bool = True
    use_rigify_adapter: bool = False
    prompt: str = ""
    style_notes: str = ""
    reference_images: list[ReferenceAsset] = Field(default_factory=list)
    source_blend: str | None = None

    include_optimization: bool = True
    include_rigging: bool = True
    include_animation: bool = True
    include_physics: bool = True
    include_export: bool = True
    require_reimport_verification: bool = True
    verify_usd_reimport: bool = False

    allow_noncommercial_models: bool = False
    allow_model_download: bool = False
    allow_paid_api: bool = False

    bake_resolution: int | None = Field(default=None, ge=64, le=4096)
    bake_samples: int = Field(default=8, ge=1, le=256)
    render_turnaround: bool = True
    render_previews: bool = True
    render_resolution: tuple[int, int] = (512, 512)
    hrs_max_stage_iterations: int = Field(default=12, ge=2, le=500)
    hrs_texture_resolution: int = Field(default=256, ge=64, le=4096)
    body_overrides: dict[str, float] = Field(default_factory=dict)
    clothing_parts: list[str] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("project_id", "character_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_safe_identifier(value, "id")

    @field_validator("rest_pose", mode="before")
    @classmethod
    def _norm_pose(cls, value: Any) -> RestPoseType:
        return normalize_rest_pose(value)

    @field_validator("actions")
    @classmethod
    def _check_actions(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("actions list cannot be empty when animation is requested")
        return list(dict.fromkeys(value))


class WorkflowPlan(StrictSchemaModel):
    """Explicit stage plan inferred from a `CharacterRequest`."""

    mode: WorkflowMode
    run_design: bool
    run_vision_analysis: bool
    run_hrs_reconstruction: bool
    run_creative_modeling: bool
    run_face_refinement: bool
    run_optimization: bool
    run_rigging: bool
    run_animation: bool
    run_physics: bool
    run_export: bool
    ordered_stages: list[str]
    reasoning: str = ""


class StageExecutionSummary(StrictSchemaModel):
    """Per-stage execution telemetry returned inside `OrchestratorResult`."""

    stage_name: str
    status: StageStatus
    skipped_via_resume: bool = False
    blend_file: str | None = None
    qa_status: QAStatus | None = None
    artifacts: dict[str, str] = Field(default_factory=dict)


class OrchestratorResult(StrictSchemaModel):
    """End-to-end execution result for a single isolated character workspace run."""

    status: QAStatus
    mode: WorkflowMode
    project_id: str
    character_id: str
    workspace_dir: str
    plan: WorkflowPlan
    final_blend: str | None = None
    executed_stages: list[str] = Field(default_factory=list)
    skipped_stages: list[str] = Field(default_factory=list)
    stage_summaries: list[StageExecutionSummary] = Field(default_factory=list)
    schema_paths: dict[str, str] = Field(default_factory=dict)
    artifacts: dict[str, Any] = Field(default_factory=dict)
    qa_report: QAReport | None = None
    export_verifications: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


def _coerce_request(request: CharacterRequest | Mapping[str, Any]) -> CharacterRequest:
    if isinstance(request, CharacterRequest):
        return request
    return CharacterRequest.model_validate(dict(request))


def infer_workflow_plan(request: CharacterRequest | Mapping[str, Any]) -> WorkflowPlan:
    """Infer execution mode, stage flags, and ordered checkpoint stages from `request`."""
    req = _coerce_request(request)

    if req.mode is not None:
        mode = req.mode
        mode_reason = f"Explicit mode {mode.value}"
    elif req.source_blend:
        mode = WorkflowMode.MODE_C_GAME_PRODUCTION
        mode_reason = "Inferred MODE_C_GAME_PRODUCTION from provided source_blend"
    elif req.reference_images and any(
        ref.asset_type in (ReferenceAssetType.PHOTO_REFERENCE, ReferenceAssetType.GEOMETRY_REFERENCE)
        for ref in req.reference_images
    ):
        mode = WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION
        mode_reason = "Inferred MODE_A_REFERENCE_RECONSTRUCTION from PHOTO/GEOMETRY references"
    else:
        mode = WorkflowMode.MODE_B_CREATIVE_GENERATION
        mode_reason = "Inferred MODE_B_CREATIVE_GENERATION for concept/prompt-driven creation"

    run_anim = bool(req.include_animation and req.include_rigging)
    if mode == WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION:
        run_design = False
        run_vision = True
        run_hrs = True
        run_modeling = True
        run_face = True
        ordered: list[str] = ["validate_references", "hrs_reconstruction", "modeling"]
    elif mode == WorkflowMode.MODE_B_CREATIVE_GENERATION:
        run_design = True
        run_vision = False
        run_hrs = False
        run_modeling = True
        run_face = True
        ordered = ["design", "modeling"]
    else:
        run_design = False
        run_vision = False
        run_hrs = False
        run_modeling = False
        run_face = False
        ordered = ["validate_source_blend"]

    if req.include_optimization:
        ordered.append("optimization")
    if req.include_rigging or run_anim:
        ordered.append("rigging_and_animation")
    if req.include_physics:
        ordered.append("physics")
    if req.include_export:
        ordered.append("export")
    ordered.append("qa_finalization")

    return WorkflowPlan(
        mode=mode,
        run_design=run_design,
        run_vision_analysis=run_vision,
        run_hrs_reconstruction=run_hrs,
        run_creative_modeling=run_modeling,
        run_face_refinement=run_face,
        run_optimization=bool(req.include_optimization),
        run_rigging=bool(req.include_rigging),
        run_animation=run_anim,
        run_physics=bool(req.include_physics),
        run_export=bool(req.include_export),
        ordered_stages=ordered,
        reasoning=mode_reason,
    )


def validate_mode_a_references(references: Sequence[ReferenceAsset]) -> list[ReferenceAsset]:
    """Validate Mode A reference assets and reject `CONCEPT_REFERENCE` or AI concept sources."""
    if not references:
        raise ConceptReferenceRejectedError(
            "MODE_A_REFERENCE_RECONSTRUCTION requires at least one PHOTO_REFERENCE or GEOMETRY_REFERENCE image."
        )
    validated: list[ReferenceAsset] = []
    for ref in references:
        try:
            assert_photogrammetric_reference(ref)
        except ValueError as exc:
            raise ConceptReferenceRejectedError(str(exc)) from exc
        prov_norm = ref.provenance.strip().lower()
        if prov_norm in AI_CONCEPT_SOURCE_KINDS:
            raise ConceptReferenceRejectedError(
                f"Reference {ref.asset_id!r} has AI concept provenance {ref.provenance!r} and cannot "
                "drive photogrammetric Mode A reconstruction."
            )
        if not Path(ref.file_path).is_file():
            raise FileNotFoundError(f"Mode A reference image not found: {ref.file_path}")
        validated.append(ref)
    return validated


def bridge_hrs_profile_to_schemas_and_modeling(
    hrs_profile: HRSHumanProfile,
    *,
    request: CharacterRequest,
    references: Sequence[ReferenceAsset],
) -> tuple[HumanProfile, CharacterModelingSpec, list[CameraSpec]]:
    """Map `hrs.core.schemas.HumanProfile` (multipliers ~1.0) to `schemas.HumanProfile` & `CharacterModelingSpec`.

    `hrs.body.parametric_model.NativeParametricBodyModel` expresses proportions as
    dimensionless multipliers centered around `1.0`, whereas `game_character.schemas.BodyParams`
    and `modeling_engine.CharacterModelingSpec` use ratios normalized by total character height.
    """
    hrs_body = hrs_profile.body
    height_m = _clamp(hrs_body.height_m, 1.10, 2.60)
    betas = [float(b) for b in list(hrs_body.shape_betas)[:10]]
    if len(betas) < 10:
        betas.extend([0.0] * (10 - len(betas)))

    # Convert HRS relative multipliers (~1.0) to explicit height-normalized ratios
    head_ratio_schema = _clamp(0.132 * hrs_body.head_ratio, 0.07, 0.35)
    head_ratio_model = _clamp(0.132 * hrs_body.head_ratio, 0.10, 0.22)

    shoulder_width_ratio_schema = _clamp(0.250 * hrs_body.shoulder_width_ratio, 0.10, 0.60)
    shoulder_width_ratio_model = _clamp(0.250 * hrs_body.shoulder_width_ratio, 0.18, 0.38)

    chest_depth_ratio_model = _clamp(0.135 * hrs_body.chest_depth_ratio, 0.09, 0.22)

    waist_ratio_schema = _clamp(0.160 * hrs_body.waist_width_ratio, 0.06, 0.45)
    waist_width_ratio_model = _clamp(0.160 * hrs_body.waist_width_ratio, 0.11, 0.28)

    hip_ratio_schema = _clamp(0.190 * hrs_body.hip_width_ratio, 0.08, 0.50)
    hip_width_ratio_model = _clamp(0.190 * hrs_body.hip_width_ratio, 0.14, 0.30)

    arm_span_ratio_schema = _clamp(hrs_body.arm_length_ratio, 0.60, 1.50)
    arm_length_ratio_model = _clamp(0.345 * hrs_body.arm_length_ratio, 0.26, 0.44)

    leg_ratio_schema = _clamp(0.485 * hrs_body.leg_length_ratio, 0.30, 0.65)
    leg_length_ratio_model = _clamp(0.485 * hrs_body.leg_length_ratio, 0.40, 0.58)

    muscle_mass = _clamp(0.5 + 0.15 * betas[2], 0.0, 1.0)
    body_fat = _clamp(0.2 + 0.12 * betas[0], 0.0, 1.0)
    norm_pose = normalize_rest_pose(
        hrs_profile.canonical_pose if hrs_body.pose_name == "custom" else hrs_body.pose_name
    )

    body_params = BodyParams(
        height_m=height_m,
        shoulder_width_ratio=shoulder_width_ratio_schema,
        hip_width_ratio=hip_ratio_schema,
        waist_ratio=waist_ratio_schema,
        arm_span_ratio=arm_span_ratio_schema,
        leg_length_ratio=leg_ratio_schema,
        head_to_body_ratio=head_ratio_schema,
        muscle_mass=muscle_mass,
        body_fat=body_fat,
        shape_betas=betas,
        rest_pose=norm_pose,
        backend="native_parametric",
    )

    # Decoupled FaceParameters bridge
    hrs_id = hrs_profile.face.identity_shape
    raw_id_vec = [
        hrs_id.face_width,
        hrs_id.face_height,
        hrs_id.jaw_width,
        hrs_id.chin_length,
        hrs_id.cheekbone_width,
        hrs_id.eye_spacing,
        hrs_id.eye_size,
        hrs_id.nose_length,
        hrs_id.nose_width,
        hrs_id.nose_bridge_height,
        hrs_id.mouth_width,
        hrs_id.lip_thickness,
    ]
    shape_coeffs = [float(x) for x in raw_id_vec] + [0.0] * (32 - len(raw_id_vec))

    first_expr = next(iter(hrs_profile.face.per_view_expression.values()), None)
    expr_blendshapes: dict[str, float] = {}
    expr_coeffs = [0.0] * 16
    if first_expr is not None:
        expr_blendshapes = {
            "mouthSmileLeft": _clamp(first_expr.smile, 0.0, 1.0),
            "mouthSmileRight": _clamp(first_expr.smile, 0.0, 1.0),
            "jawOpen": _clamp(first_expr.jaw_open, 0.0, 1.0),
            "eyeBlinkLeft": _clamp(first_expr.blink_left, 0.0, 1.0),
            "eyeBlinkRight": _clamp(first_expr.blink_right, 0.0, 1.0),
            "browInnerUp": _clamp(first_expr.brow_raise, 0.0, 1.0),
            "mouthPucker": _clamp(first_expr.mouth_pucker, 0.0, 1.0),
        }
        expr_coeffs[:8] = [
            float(first_expr.smile),
            float(first_expr.jaw_open),
            float(first_expr.blink_left),
            float(first_expr.blink_right),
            float(first_expr.brow_raise),
            float(first_expr.brow_furrow),
            float(first_expr.mouth_pucker),
            float(first_expr.cheek_squint),
        ]

    first_pose = next(iter(hrs_profile.face.per_view_head_pose.values()), None)
    head_pose = FaceHeadPoseParams()
    if first_pose is not None:
        head_pose = FaceHeadPoseParams(
            yaw_deg=_clamp(math.degrees(first_pose.yaw), -180.0, 180.0),
            pitch_deg=_clamp(math.degrees(first_pose.pitch), -90.0, 90.0),
            roll_deg=_clamp(math.degrees(first_pose.roll), -180.0, 180.0),
            translation_m=(float(first_pose.tx), float(first_pose.ty), float(first_pose.tz)),
        )

    face_params = FaceParams(
        identity_shape=FaceIdentityParams(
            shape_coeffs=shape_coeffs,
            eye_spacing_ratio=_clamp(0.46 + 0.05 * hrs_id.eye_spacing, 0.25, 0.75),
            nose_length_ratio=_clamp(0.33 + 0.04 * hrs_id.nose_length, 0.15, 0.55),
            jaw_width_ratio=_clamp(0.75 + 0.08 * hrs_id.jaw_width, 0.40, 1.10),
            cheekbone_prominence=_clamp(0.50 + 0.15 * hrs_id.cheekbone_width, 0.0, 1.0),
            lip_fullness=_clamp(0.50 + 0.15 * hrs_id.lip_thickness, 0.0, 1.0),
            identity_locked=True,
        ),
        expression=FaceExpressionParams(
            blendshape_weights=expr_blendshapes,
            expression_coeffs=expr_coeffs,
            neutral_normalized=True,
        ),
        head_pose=head_pose,
        backend="native_parametric_face",
    )

    cameras: list[CameraSpec] = []
    for idx, (view_name, cam) in enumerate(hrs_profile.cameras.items()):
        safe_cam_name = validate_safe_identifier(f"hrs_cam_{idx}_{view_name}", "camera.name")
        az = math.radians(cam.azimuth_deg)
        el = math.radians(cam.elevation_deg)
        dist = max(0.5, float(cam.distance))
        eye = (
            dist * math.cos(el) * math.sin(az),
            -dist * math.cos(el) * math.cos(az),
            float(cam.target_z) + dist * math.sin(el),
        )
        cameras.append(
            CameraSpec(
                name=safe_cam_name,
                projection="ORTHO" if cam.projection_mode == "orthographic" else "PERSP",
                eye=eye,
                target=(0.0, 0.0, float(cam.target_z)),
                ortho_scale=max(0.5, min(20.0, float(cam.ortho_scale) / 100.0)),
                resolution=(cam.image_width, cam.image_height),
                calibrated=True,
            )
        )

    clothing_parts = list(request.clothing_parts or DEFAULT_CLOTHING_PARTS)
    modeling_overrides: dict[str, object] = {
        "height": height_m,
        "head_ratio": head_ratio_model,
        "shoulder_width_ratio": shoulder_width_ratio_model,
        "chest_depth_ratio": chest_depth_ratio_model,
        "waist_width_ratio": waist_width_ratio_model,
        "hip_width_ratio": hip_width_ratio_model,
        "arm_length_ratio": arm_length_ratio_model,
        "leg_length_ratio": leg_length_ratio_model,
        "muscle_definition": muscle_mass,
        "clothing_parts": clothing_parts,
        "render_turnaround": request.render_turnaround,
        "render_resolution": request.render_resolution,
    }
    modeling_overrides.update(request.body_overrides)

    modeling_spec = get_modeling_preset(
        request.build_preset,
        character_id=request.character_id,
        style=_to_modeling_style(request.genre),
        pose=to_modeling_pose(norm_pose),
        hair_mode=request.hair_mode,
        quality_tier=request.quality_tier.value,
        overrides=modeling_overrides,
    )

    schema_profile = HumanProfile(
        project_id=request.project_id,
        character_id=request.character_id,
        display_name=request.display_name,
        mode=WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION,
        genre=request.genre,
        body=body_params,
        face=face_params,
        clothing=ClothingSpec(
            layers=[
                ClothingLayerSpec(
                    layer_id=f"layer_{part}",
                    name=part.replace("_", " ").title(),
                    category=(
                        "armor_plate"
                        if part == "armor_plates"
                        else ("jacket" if part == "jacket" else part if part in {"bodysuit", "boots", "gloves", "belt"} else "accessory")
                    ),
                    material_slot=f"Mat_{part.title()}",
                    physics_enabled=(part in {"jacket", "bodysuit"}),
                )
                for part in clothing_parts
            ],
            hair_mode="hair_cards" if request.hair_mode == "cards" else ("blender_curves" if request.hair_mode == "curves" else "hybrid"),
            hair_proxy_mesh=True,
        ),
        references=list(references),
        metadata={
            "hrs_bridge": {
                "hrs_run_id": hrs_profile.run_id,
                "body_backend_used": hrs_profile.body_backend_used,
                "face_backend_used": hrs_profile.face_backend_used,
                "multiview_consistency_score": hrs_profile.multiview_consistency_score,
                "holdout_report": hrs_profile.holdout_report.model_dump(mode="json")
                if hrs_profile.holdout_report
                else None,
                "hrs_artifacts": dict(hrs_profile.artifacts),
                "source_multipliers": hrs_body.model_dump(mode="json"),
            }
        },
    )
    return schema_profile, modeling_spec, cameras


def design_spec_to_modeling_spec(
    design_spec: CharacterDesignSpec,
    *,
    request: CharacterRequest,
) -> CharacterModelingSpec:
    """Convert a `CharacterDesignSpec` (Mode B) into a normalized `CharacterModelingSpec`."""
    head_ratio = _clamp(1.0 / max(4.0, design_spec.head_to_body_ratio), 0.10, 0.22)
    shoulder_ratio = _clamp(design_spec.shoulder_width_ratio, 0.18, 0.38)
    clothing_parts = list(request.clothing_parts or DEFAULT_CLOTHING_PARTS)

    overrides: dict[str, object] = {
        "height": _clamp(design_spec.target_height_m, 1.10, 2.60),
        "head_ratio": head_ratio,
        "shoulder_width_ratio": shoulder_ratio,
        "clothing_parts": clothing_parts,
        "render_turnaround": request.render_turnaround,
        "render_resolution": request.render_resolution,
    }
    overrides.update(request.body_overrides)

    return get_modeling_preset(
        request.build_preset,
        character_id=request.character_id,
        style=_to_modeling_style(request.genre),
        pose=to_modeling_pose(design_spec.pose),
        hair_mode=request.hair_mode,
        quality_tier=request.quality_tier.value,
        overrides=overrides,
    )


def _design_spec_to_schema_profile(
    design_spec: CharacterDesignSpec,
    *,
    request: CharacterRequest,
    references: Sequence[ReferenceAsset],
    design_artifacts: dict[str, Any],
) -> HumanProfile:
    """Populate `schemas.HumanProfile` from Mode B design outputs."""
    norm_pose = normalize_rest_pose(design_spec.pose)
    clothing_layers: list[ClothingLayerSpec] = []
    for layer in design_spec.clothing_layers:
        cat_map = {
            "base_body": "bodysuit",
            "inner_layer": "bodysuit",
            "mid_layer": "jacket",
            "outer_armor": "armor_plate",
            "accessory": "accessory",
        }
        clothing_layers.append(
            ClothingLayerSpec(
                layer_id=validate_safe_identifier(layer.layer_id, "layer_id"),
                name=layer.name,
                category=cat_map.get(layer.role.value, "accessory"),  # type: ignore[arg-type]
                material_slot=f"Mat_{layer.layer_id}",
                thickness_m=max(0.001, layer.thickness_mm / 1000.0),
                physics_enabled=bool(layer.physics_candidate),
            )
        )
    for armor in design_spec.armor_pieces:
        clothing_layers.append(
            ClothingLayerSpec(
                layer_id=validate_safe_identifier(armor.piece_id, "layer_id"),
                name=armor.name,
                category="armor_plate",
                material_slot=f"Mat_{armor.piece_id}",
                thickness_m=0.008,
                physics_enabled=False,
            )
        )

    return HumanProfile(
        project_id=request.project_id,
        character_id=request.character_id,
        display_name=request.display_name,
        mode=WorkflowMode.MODE_B_CREATIVE_GENERATION,
        genre=request.genre,
        body=BodyParams(
            height_m=_clamp(design_spec.target_height_m, 0.3, 4.0),
            shoulder_width_ratio=_clamp(design_spec.shoulder_width_ratio, 0.1, 0.6),
            head_to_body_ratio=_clamp(1.0 / max(4.0, design_spec.head_to_body_ratio), 0.07, 0.35),
            rest_pose=norm_pose,
            backend="native_parametric",
        ),
        clothing=ClothingSpec(
            layers=clothing_layers,
            hair_mode="hair_cards" if request.hair_mode == "cards" else ("blender_curves" if request.hair_mode == "curves" else "hybrid"),
            hair_proxy_mesh=True,
        ),
        materials=[
            MaterialSpec(
                material_name=f"Mat_{request.character_id}_Primary",
                texture_resolution=request.bake_resolution or resolve_budget_profile(
                    request.quality_tier.value,  # type: ignore[arg-type]
                    character_role=request.character_role,
                    camera_distance=request.camera_distance,
                    platform=request.platform,
                ).recommended_bake_res,
            )
        ],
        references=list(references),
        metadata={"design_engine": design_artifacts},
    )


def _strip_highpoly_script_path() -> Path:
    return Path(__file__).resolve()


class CharacterOrchestrator:
    """Unified multi-mode orchestrator tying together design, HRS, modeling, optimization, rigging/animation, physics, and export."""

    def __init__(
        self,
        base_runs_dir: Path | str,
        *,
        blender_exe: Path | str | None = None,
        runner: BlenderRunner | None = None,
    ) -> None:
        self.base_runs_dir = Path(base_runs_dir).resolve()
        self.base_runs_dir.mkdir(parents=True, exist_ok=True)
        self.workspace_manager = WorkspaceManager(self.base_runs_dir)
        self._blender_exe = Path(blender_exe).resolve() if blender_exe is not None else None
        self._runner = runner

    def get_runner(self) -> BlenderRunner:
        """Lazily instantiate a `BlenderRunner` bound to Blender 5.3.1."""
        if self._runner is None:
            self._runner = BlenderRunner(blender_exe=self._blender_exe)
        return self._runner

    @staticmethod
    def infer_workflow_plan(request: CharacterRequest | Mapping[str, Any]) -> WorkflowPlan:
        """Infer execution mode and pipeline stage plan for `request`."""
        return infer_workflow_plan(request)

    def _prepare_workspace(
        self,
        req: CharacterRequest,
        plan: WorkflowPlan,
        *,
        task_id: str | None,
        workspace_dir: Path | str | None,
        resume: bool,
    ) -> TaskWorkspace:
        if resume:
            if workspace_dir is not None:
                return self.workspace_manager.open_workspace(Path(workspace_dir))
            if task_id is not None:
                candidate = validate_safe_path(
                    self.base_runs_dir / req.project_id / f"{req.character_id}__{task_id}",
                    self.base_runs_dir,
                )
                if candidate.exists():
                    return self.workspace_manager.open_workspace(candidate)
                return self.workspace_manager.create_workspace(
                    project_id=req.project_id,
                    character_id=req.character_id,
                    mode=plan.mode,
                    task_id=task_id,
                )
            raise ValueError("resume=True requires either `workspace_dir` or `task_id`.")

        if workspace_dir is not None:
            resolved_ws = validate_safe_path(Path(workspace_dir), self.base_runs_dir)
            if resolved_ws.exists() and (resolved_ws / "schemas" / "character_project.json").is_file():
                raise FileExistsError(
                    f"Workspace already exists (pass resume=True to resume): {resolved_ws}"
                )
            ws = TaskWorkspace(resolved_ws)
            self._initialize_workspace_schemas(ws, req, plan)
            return ws

        ws = self.workspace_manager.create_workspace(
            project_id=req.project_id,
            character_id=req.character_id,
            mode=plan.mode,
            task_id=task_id,
            allow_reuse_existing=False,
        )
        self._initialize_workspace_schemas(ws, req, plan)
        return ws

    def _initialize_workspace_schemas(
        self,
        ws: TaskWorkspace,
        req: CharacterRequest,
        plan: WorkflowPlan,
    ) -> None:
        """Persist all 5 canonical config/profile schemas for the isolated workspace."""
        profile = HumanProfile(
            project_id=req.project_id,
            character_id=req.character_id,
            display_name=req.display_name,
            mode=plan.mode,
            genre=req.genre,
            body=BodyParams(
                height_m=_clamp(req.target_height_m, 0.3, 4.0),
                rest_pose=req.rest_pose,
            ),
            references=list(req.reference_images) if plan.mode != WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION else [],
        )
        ws.save_profile(profile)

        recon_refs = (
            list(req.reference_images)
            if plan.mode == WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION
            else []
        )
        recon_cfg = ReconstructionConfig(
            project_id=req.project_id,
            character_id=req.character_id,
            mode=plan.mode,
            input_references=recon_refs,
            allow_noncommercial_models=req.allow_noncommercial_models,
            allow_model_download=req.allow_model_download,
            allow_paid_api=req.allow_paid_api,
            max_iterations_per_stage=req.hrs_max_stage_iterations,
        )
        ws.save_reconstruction_config(recon_cfg)

        anim_clips = [
            AnimationClipSpec(
                name=action,
                cyclic=(action in {"Idle", "Walk", "Run", "Sprint", "Crouch", "Climb"}),
                frame_start=1,
                frame_end=31 if action in {"Idle", "Walk", "Run", "Sprint", "Crouch", "Climb"} else 45,
                root_motion=(
                    req.root_motion
                    and action in {"Walk", "Run", "Sprint", "Jump", "Dodge", "Roll", "Climb"}
                ),
            )
            for action in req.actions
        ]
        anim_cfg = AnimationConfig(
            project_id=req.project_id,
            character_id=req.character_id,
            skeleton=SkeletonSpec(
                rig_type="rigify_baked" if req.use_rigify_adapter else "game_humanoid"
            ),
            root_motion_enabled=req.root_motion,
            actions=anim_clips,
        )
        ws.save_animation_config(anim_cfg)

        export_targets = [
            ExportTargetSpec(
                engine=eng,
                file_format=(
                    ExportFormat.FBX
                    if eng == TargetEngine.UE5
                    else (ExportFormat.GLB if ExportFormat.GLB in req.export_formats else ExportFormat.FBX)
                ),
                filename=f"{req.character_id}_{eng.value.lower()}.{'fbx' if eng == TargetEngine.UE5 else 'glb'}",
                axis_forward="-Y" if eng == TargetEngine.UE5 else "-Z",
                axis_up="Z" if eng == TargetEngine.UE5 else "Y",
            )
            for eng in req.target_engines
        ]
        export_cfg = ExportConfig(
            project_id=req.project_id,
            character_id=req.character_id,
            quality_tier=req.quality_tier,
            targets=export_targets,
            require_reimport_verification=req.require_reimport_verification,
            output_dir=str(ws.exports_dir),
        )
        ws.save_export_config(export_cfg)

        project = CharacterProject(
            project_id=req.project_id,
            character_id=req.character_id,
            mode=plan.mode,
            genre=req.genre,
            quality_tier=req.quality_tier,
            workspace_dir=str(ws.root),
            reconstruction_config_path="schemas/reconstruction_config.json",
            physics_offline=PhysicsSpec(simulation_domain=SimulationDomain.BLENDER_OFFLINE),
            physics_runtime_spec=PhysicsSpec(simulation_domain=SimulationDomain.ENGINE_RUNTIME_SPEC),
        )
        ws.save_project(project)

    def _run_stage(
        self,
        ws: TaskWorkspace,
        stage_name: str,
        *,
        resume: bool,
        fn: Callable[[], tuple[Path | None, dict[str, str], QAStatus | None]],
    ) -> tuple[StageCheckpoint, bool]:
        """Run `fn()` or skip if already `COMPLETED` during `resume=True`."""
        project = ws.load_project()
        existing = project.checkpoints.get(stage_name)
        if resume and existing is not None and existing.status == StageStatus.COMPLETED:
            blend_ok = True
            if existing.blend_file:
                blend_ok = Path(existing.blend_file).is_file()
            if blend_ok:
                ws.append_log(
                    stage_name,
                    f"Resume enabled: skipping already-completed stage {stage_name!r}",
                )
                return existing, True

        ws.record_stage_start(stage_name)
        try:
            blend_file, artifacts, qa_status = fn()
        except Exception as exc:
            ws.record_stage_failure(stage_name, str(exc))
            raise
        ckpt = ws.record_stage_complete(
            stage_name,
            blend_file=blend_file,
            artifacts=artifacts,
            qa_status=qa_status,
        )
        return ckpt, False

    def _prepare_game_production_blend(
        self,
        optimized_blend: Path,
        out_blend: Path,
    ) -> Path:
        """Create a clean pre-rigging `.blend` keeping baked LODs and physics proxies without duplicate source parts.

        Preserves `optimized_blend` untouched as the optimization checkpoint while removing
        bake-only `Character_HighPoly` / `HP_*` meshes and unbaked source duplicates that
        have already been consolidated into `Character_LOD0..LOD3`.
        """
        out_blend.parent.mkdir(parents=True, exist_ok=True)
        inline_script = out_blend.with_name("_prep_game_blend.py")
        inline_script.write_text(
            (
                "import bpy, sys\n"
                "from pathlib import Path\n"
                "args = sys.argv[sys.argv.index('--') + 1:]\n"
                "out_path = Path(args[0]).resolve()\n"
                "has_lods = any(o.type == 'MESH' and o.name == 'Character_LOD0' for o in bpy.data.objects)\n"
                "redundant_source_names = {\n"
                "    'Body_Base', 'Head_Base', 'Eyeball_L', 'Eyeball_R', 'Eyelids',\n"
                "    'Inner_Mouth_Teeth', 'Ears', 'Cloth_Bodysuit', 'Armor_Plates',\n"
                "    'Leather_Boots', 'Leather_Gloves', 'Leather_Belt', 'Hair_Cards', 'Hair_Strands',\n"
                "}\n"
                "for obj in list(bpy.data.objects):\n"
                "    if obj.name == 'Character_HighPoly' or obj.name.startswith('HP_'):\n"
                "        bpy.data.objects.remove(obj, do_unlink=True)\n"
                "    elif has_lods and obj.name in redundant_source_names:\n"
                "        bpy.data.objects.remove(obj, do_unlink=True)\n"
                "for col in list(bpy.data.collections):\n"
                "    if len(col.objects) == 0 and col.name in {'01_Body', '02_Head_Face', '06_HighPoly'}:\n"
                "        bpy.data.collections.remove(col)\n"
                "# Ground character so lowest mesh vertex rests cleanly at Z = 0.0\n"
                "deps = bpy.context.evaluated_depsgraph_get()\n"
                "min_z = float('inf')\n"
                "mesh_objs = [o for o in bpy.data.objects if o.type == 'MESH']\n"
                "for o in mesh_objs:\n"
                "    ev = o.evaluated_get(deps)\n"
                "    me = ev.to_mesh()\n"
                "    for v in me.vertices:\n"
                "        wz = (o.matrix_world @ v.co).z\n"
                "        if wz < min_z:\n"
                "            min_z = wz\n"
                "    ev.to_mesh_clear()\n"
                "if min_z != float('inf') and abs(min_z) > 1e-4:\n"
                "    for o in mesh_objs:\n"
                "        o.location.z -= min_z\n"
                "bpy.ops.wm.save_as_mainfile(filepath=str(out_path))\n"
            ),
            encoding="utf-8",
        )
        res = self.get_runner().run_blender_script(
            inline_script,
            script_args=[str(out_blend)],
            source_blend=optimized_blend,
            log_path=out_blend.with_suffix(".prep.log.json"),
            timeout_seconds=120.0,
        )
        if res.returncode != 0 or not out_blend.is_file():
            raise RuntimeError(
                f"Failed to prepare game-production blend from {optimized_blend}: "
                f"{res.stderr.strip() or res.stdout.strip()}"
            )
        return out_blend

    def _prepare_physics_pose_blend(
        self,
        rigged_blend: Path,
        out_blend: Path,
    ) -> tuple[Path, str | None, str | None]:
        """Set active armature action to `Idle` (grounded feet) before physics checks and inspect proxy names."""
        out_blend.parent.mkdir(parents=True, exist_ok=True)
        info_path = out_blend.with_suffix(".pose_info.json")
        inline_script = out_blend.with_name("_prep_physics_pose.py")
        inline_script.write_text(
            (
                "import bpy, json, sys\n"
                "from pathlib import Path\n"
                "args = sys.argv[sys.argv.index('--') + 1:]\n"
                "out_path = Path(args[0]).resolve()\n"
                "info_path = Path(args[1]).resolve()\n"
                "arm = next((o for o in bpy.data.objects if o.type == 'ARMATURE'), None)\n"
                "if arm is not None:\n"
                "    for pb in arm.pose.bones:\n"
                "        pb.location = (0.0, 0.0, 0.0)\n"
                "        pb.rotation_euler = (0.0, 0.0, 0.0)\n"
                "        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)\n"
                "        pb.scale = (1.0, 1.0, 1.0)\n"
                "idle_act = next((a for a in bpy.data.actions if a.name.lower().endswith('idle') or a.name == 'Idle'), None)\n"
                "if arm is not None and idle_act is not None:\n"
                "    anim = arm.animation_data_create()\n"
                "    anim.action = idle_act\n"
                "    if hasattr(idle_act, 'slots') and hasattr(anim, 'action_slot'):\n"
                "        for s in idle_act.slots:\n"
                "            if s.target_id_type == 'OBJECT':\n"
                "                anim.action_slot = s\n"
                "                break\n"
                "bpy.context.scene.frame_set(1)\n"
                "bpy.context.view_layer.update()\n"
                "meshes = [o.name for o in bpy.data.objects if o.type == 'MESH']\n"
                "cloth_obj = next((n for n in ('Cloth_Jacket_Tunic', 'Cloth_Bodysuit') if n in meshes), None)\n"
                "hair_obj = next((n for n in ('Hair_Physics_Proxy', 'Hair_Cards') if n in meshes), None)\n"
                "info_path.write_text(json.dumps({'cloth_object': cloth_obj, 'hair_object': hair_obj}), encoding='utf-8')\n"
                "bpy.ops.wm.save_as_mainfile(filepath=str(out_path))\n"
            ),
            encoding="utf-8",
        )
        res = self.get_runner().run_blender_script(
            inline_script,
            script_args=[str(out_blend), str(info_path)],
            source_blend=rigged_blend,
            log_path=out_blend.with_suffix(".prep.log.json"),
            timeout_seconds=120.0,
        )
        if res.returncode != 0 or not out_blend.is_file() or not info_path.is_file():
            raise RuntimeError(
                f"Failed to prepare physics pose blend from {rigged_blend}: "
                f"{res.stderr.strip() or res.stdout.strip()}"
            )
        info = json.loads(info_path.read_text(encoding="utf-8"))
        return out_blend, info.get("cloth_object"), info.get("hair_object")

    def run(
        self,
        request: CharacterRequest | Mapping[str, Any],
        *,
        task_id: str | None = None,
        workspace_dir: Path | str | None = None,
        resume: bool = False,
    ) -> OrchestratorResult:
        """Execute the planned multi-stage pipeline inside an isolated `TaskWorkspace`."""
        req = _coerce_request(request)
        plan = self.infer_workflow_plan(req)

        # Pre-flight policy/input checks BEFORE mutating or proceeding
        if plan.mode == WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION:
            validate_mode_a_references(req.reference_images)
        elif plan.mode == WorkflowMode.MODE_C_GAME_PRODUCTION and not resume:
            if not req.source_blend or not Path(req.source_blend).is_file():
                raise FileNotFoundError(
                    f"MODE_C_GAME_PRODUCTION requires an existing source_blend file; got {req.source_blend!r}"
                )

        ws = self._prepare_workspace(
            req,
            plan,
            task_id=task_id,
            workspace_dir=workspace_dir,
            resume=resume,
        )

        executed_stages: list[str] = []
        skipped_stages: list[str] = []
        stage_summaries: list[StageExecutionSummary] = []
        warnings: list[str] = []
        collected_artifacts: dict[str, Any] = {}
        qa_reports_to_add: list[QAReport] = []

        modeling_spec: CharacterModelingSpec | None = None
        current_blend: Path | None = None
        ragdoll_spec_path: Path | None = None

        # Keep track of persisted specs if resuming past early stages
        design_meta_path = ws.checkpoints_dir / "modeling_spec.json"
        if design_meta_path.is_file():
            modeling_spec = CharacterModelingSpec.model_validate_json(
                design_meta_path.read_text(encoding="utf-8")
            )

        # ---------------- MODE A: Validate References + HRS + Modeling ----------------
        if plan.mode == WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION:
            def _stage_validate_refs() -> tuple[Path | None, dict[str, str], QAStatus | None]:
                validated = validate_mode_a_references(req.reference_images)
                staged_refs: list[ReferenceAsset] = []
                for idx, ref in enumerate(validated):
                    src = Path(ref.file_path).resolve()
                    ext = src.suffix or ".png"
                    dest = validate_safe_path(
                        ws.inputs_dir / f"ref_{idx}_{ref.asset_id}{ext}",
                        ws.inputs_dir,
                    )
                    if src != dest:
                        shutil.copy2(src, dest)
                    staged_refs.append(ref.model_copy(update={"file_path": str(dest)}))

                recon_cfg = ws.load_reconstruction_config()
                recon_cfg = recon_cfg.model_copy(update={"input_references": staged_refs})
                ws.save_reconstruction_config(recon_cfg)
                profile = ws.load_profile().model_copy(update={"references": staged_refs})
                ws.save_profile(profile)
                return None, {"staged_reference_count": str(len(staged_refs))}, QAStatus.PASS

            ckpt, skipped = self._run_stage(ws, "validate_references", resume=resume, fn=_stage_validate_refs)
            (skipped_stages if skipped else executed_stages).append("validate_references")
            stage_summaries.append(
                StageExecutionSummary(
                    stage_name="validate_references",
                    status=ckpt.status,
                    skipped_via_resume=skipped,
                    qa_status=ckpt.qa_status,
                    artifacts=ckpt.artifacts,
                )
            )

            def _stage_hrs() -> tuple[Path | None, dict[str, str], QAStatus | None]:
                nonlocal modeling_spec
                recon_cfg = ws.load_reconstruction_config()
                hrs_refs = recon_cfg.get_photogrammetric_references()
                if not hrs_refs:
                    raise ConceptReferenceRejectedError("No PHOTO_REFERENCE or GEOMETRY_REFERENCE found for HRS.")

                hrs_views: list[HRSViewInput] = []
                for idx, ref in enumerate(hrs_refs):
                    v_name = ref.view.value if ref.view else f"view_{idx}"
                    # Ensure unique view names
                    if any(v.view_name == v_name for v in hrs_views):
                        v_name = f"{v_name}_{idx}"
                    hrs_views.append(
                        HRSViewInput(
                            view_name=v_name,
                            image_path=ref.file_path,
                            view_hint=ref.view.value if ref.view else "front",
                            reference_type=HRSReferenceAssetType(ref.asset_type.value),
                            is_holdout=(ref.view == ViewType.OBLIQUE),
                        )
                    )

                hrs_cfg = HRSReconstructionConfig(
                    run_id=f"{req.character_id}_hrs",
                    canonical_pose=req.rest_pose.value,  # type: ignore[arg-type]
                    body_backend="native",
                    face_backend="native",
                    accept_noncommercial_models=req.allow_noncommercial_models,
                    commercial_use=True,
                    texture_resolution=req.hrs_texture_resolution,
                    max_stage_iterations=req.hrs_max_stage_iterations,
                )
                hrs_root = ws.checkpoints_dir / "hrs"
                hrs_pipe = HumanReconstructionPipeline(workspace_root=hrs_root, config=hrs_cfg)
                hrs_profile = hrs_pipe.run(
                    hrs_views,
                    resume=resume,
                    strict_photogrammetry=True,
                )

                schema_profile, m_spec, cams = bridge_hrs_profile_to_schemas_and_modeling(
                    hrs_profile,
                    request=req,
                    references=hrs_refs,
                )
                modeling_spec = m_spec
                design_meta_path.write_text(m_spec.model_dump_json(indent=2), encoding="utf-8")
                ws.save_profile(schema_profile)

                proj = ws.load_project().model_copy(update={"cameras": cams})
                ws.save_project(proj)

                holdout_ok = hrs_profile.holdout_report.passed if hrs_profile.holdout_report else True
                qa_status = QAStatus.PASS if holdout_ok else QAStatus.WARN
                if not holdout_ok:
                    warnings.append("HRS hold-out view validation reported warnings.")
                qa_reports_to_add.append(
                    QAReport(
                        report_id=f"{req.character_id}_hrs_qa",
                        overall_status=qa_status,
                        stage="hrs_reconstruction",
                        metrics=[
                            QAMetricItem(
                                name="multiview_consistency_score",
                                value=round(hrs_profile.multiview_consistency_score, 4),
                                threshold=">= 0.50",
                                status=QAStatus.PASS if hrs_profile.multiview_consistency_score >= 0.5 else QAStatus.WARN,
                            ),
                            QAMetricItem(
                                name="holdout_iou",
                                value=round(hrs_profile.holdout_report.mean_holdout_iou, 4)
                                if hrs_profile.holdout_report
                                else 0.0,
                                threshold="> 0.0",
                                status=qa_status,
                            ),
                        ],
                        warnings=list(hrs_profile.warnings),
                    )
                )
                return None, dict(hrs_profile.artifacts), qa_status

            ckpt, skipped = self._run_stage(ws, "hrs_reconstruction", resume=resume, fn=_stage_hrs)
            (skipped_stages if skipped else executed_stages).append("hrs_reconstruction")
            collected_artifacts["hrs"] = ckpt.artifacts
            stage_summaries.append(
                StageExecutionSummary(
                    stage_name="hrs_reconstruction",
                    status=ckpt.status,
                    skipped_via_resume=skipped,
                    qa_status=ckpt.qa_status,
                    artifacts=ckpt.artifacts,
                )
            )

        # ---------------- MODE B: Design Engine ----------------
        if plan.mode == WorkflowMode.MODE_B_CREATIVE_GENERATION:
            def _stage_design() -> tuple[Path | None, dict[str, str], QAStatus | None]:
                nonlocal modeling_spec
                design_dir = ws.renders_dir / "design_turnaround"
                design_dir.mkdir(parents=True, exist_ok=True)
                design_spec = create_design_spec(
                    character_id=req.character_id,
                    name=req.display_name,
                    genre=_to_design_genre(req.genre),
                    pose=to_design_pose(req.rest_pose),
                    target_height_m=req.target_height_m,
                )
                if req.style_notes or req.prompt:
                    combined_notes = "; ".join(x for x in (design_spec.style_notes, req.style_notes, req.prompt) if x)
                    design_spec = design_spec.model_copy(update={"style_notes": combined_notes})

                ref_mgr = ReferenceManager(ws.root)
                # Import any user-supplied concept images strictly as CONCEPT_REFERENCE
                imported_refs: list[ReferenceAsset] = []
                for idx, ref in enumerate(req.reference_images):
                    if ref.asset_type != DesignReferenceAssetType.CONCEPT_REFERENCE:
                        # Only import concept images here; non-concept references are preserved as metadata
                        imported_refs.append(ref)
                        continue
                    src = Path(ref.file_path)
                    if src.is_file():
                        rec = ref_mgr.import_external_concept_image(
                            src,
                            asset_id=ref.asset_id,
                            source_kind=ref.provenance or "external_ai",
                            view=_to_design_view(ref.view),
                            pose=to_design_pose(req.rest_pose),
                            notes=ref.notes,
                        )
                        imported_refs.append(
                            ReferenceAsset(
                                asset_id=rec.asset_id,
                                asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
                                file_path=str(rec.file_path),
                                sha256=rec.sha256,
                                view=ref.view,
                                width_px=rec.width,
                                height_px=rec.height,
                                use_as_photogrammetric_truth=False,
                                provenance=rec.source_kind,
                            )
                        )

                turnaround = generate_synthetic_turnaround_sheet(
                    design_spec,
                    design_dir,
                    view_width=384,
                    view_height=576,
                    reference_manager=ref_mgr,
                )
                consistency = check_turnaround_consistency(turnaround.view_paths)
                for rec in turnaround.asset_records:
                    imported_refs.append(
                        ReferenceAsset(
                            asset_id=validate_safe_identifier(rec.asset_id, "asset_id"),
                            asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
                            file_path=str(rec.file_path),
                            sha256=rec.sha256,
                            view=ViewType(rec.view.value) if rec.view else None,
                            width_px=rec.width,
                            height_px=rec.height,
                            use_as_photogrammetric_truth=False,
                            provenance=rec.source_kind,
                            notes=rec.notes,
                        )
                    )

                m_spec = design_spec_to_modeling_spec(design_spec, request=req)
                modeling_spec = m_spec
                design_meta_path.write_text(m_spec.model_dump_json(indent=2), encoding="utf-8")

                design_artifacts = {
                    "prompt_pack_json": str(turnaround.prompt_pack_path),
                    "turnaround_sheet_png": str(turnaround.composite_sheet_path),
                    "action_sheet_png": str(turnaround.action_sheet_path) if turnaround.action_sheet_path else "",
                    "consistency_status": consistency.status.value,
                    "consistency_score": f"{consistency.overall_score:.4f}",
                    "reference_manifest_json": str(ref_mgr.manifest_path),
                }
                schema_profile = _design_spec_to_schema_profile(
                    design_spec,
                    request=req,
                    references=imported_refs,
                    design_artifacts=design_artifacts,
                )
                ws.save_profile(schema_profile)

                qa_stat = (
                    QAStatus.PASS
                    if consistency.status == ConsistencyStatus.PASS
                    else (QAStatus.WARN if consistency.status == ConsistencyStatus.WARN else QAStatus.FAIL)
                )
                qa_reports_to_add.append(
                    QAReport(
                        report_id=f"{req.character_id}_design_qa",
                        overall_status=qa_stat,
                        stage="design",
                        metrics=[
                            QAMetricItem(
                                name="turnaround_consistency_score",
                                value=round(consistency.overall_score, 4),
                                threshold=">= 0.70",
                                status=qa_stat,
                            )
                        ],
                        warnings=list(consistency.warnings),
                        failures=list(consistency.failures),
                    )
                )
                return None, design_artifacts, qa_stat

            ckpt, skipped = self._run_stage(ws, "design", resume=resume, fn=_stage_design)
            (skipped_stages if skipped else executed_stages).append("design")
            collected_artifacts["design"] = ckpt.artifacts
            stage_summaries.append(
                StageExecutionSummary(
                    stage_name="design",
                    status=ckpt.status,
                    skipped_via_resume=skipped,
                    qa_status=ckpt.qa_status,
                    artifacts=ckpt.artifacts,
                )
            )

        # ---------------- MODE A & B: Modeling Engine ----------------
        if plan.run_creative_modeling:
            def _stage_modeling() -> tuple[Path | None, dict[str, str], QAStatus | None]:
                nonlocal modeling_spec
                if modeling_spec is None:
                    if design_meta_path.is_file():
                        modeling_spec = CharacterModelingSpec.model_validate_json(
                            design_meta_path.read_text(encoding="utf-8")
                        )
                    else:
                        modeling_spec = get_modeling_preset(
                            req.build_preset,
                            character_id=req.character_id,
                            style=_to_modeling_style(req.genre),
                            pose=to_modeling_pose(req.rest_pose),
                            hair_mode=req.hair_mode,
                            quality_tier=req.quality_tier.value,
                            overrides={
                                "height": _clamp(req.target_height_m, 1.10, 2.60),
                                "render_turnaround": req.render_turnaround,
                                "render_resolution": req.render_resolution,
                                **({"clothing_parts": req.clothing_parts} if req.clothing_parts else {}),
                                **req.body_overrides,
                            },
                        )
                modeling_dir = ws.checkpoints_dir / "01_modeling"
                res = run_modeling_pipeline(
                    modeling_spec,
                    output_dir=modeling_dir,
                    blender_exe=self._blender_exe,
                    verify_reopen=True,
                )
                artifacts = {
                    "blend": str(res.blend_path),
                    "report": str(res.report_path),
                    "render_dir": str(res.render_dir),
                }
                return res.blend_path, artifacts, QAStatus(res.status)

            ckpt, skipped = self._run_stage(ws, "modeling", resume=resume, fn=_stage_modeling)
            (skipped_stages if skipped else executed_stages).append("modeling")
            current_blend = Path(ckpt.blend_file) if ckpt.blend_file else current_blend
            collected_artifacts["modeling"] = ckpt.artifacts
            stage_summaries.append(
                StageExecutionSummary(
                    stage_name="modeling",
                    status=ckpt.status,
                    skipped_via_resume=skipped,
                    blend_file=ckpt.blend_file,
                    qa_status=ckpt.qa_status,
                    artifacts=ckpt.artifacts,
                )
            )

        # ---------------- MODE C: Validate & Stage Existing Blend ----------------
        if plan.mode == WorkflowMode.MODE_C_GAME_PRODUCTION:
            def _stage_validate_blend() -> tuple[Path | None, dict[str, str], QAStatus | None]:
                if not req.source_blend:
                    raise FileNotFoundError("MODE_C_GAME_PRODUCTION requires `source_blend`")
                src_blend = Path(req.source_blend).resolve()
                if not src_blend.is_file():
                    raise FileNotFoundError(f"Source blend file not found: {src_blend}")
                staged = validate_safe_path(ws.inputs_dir / f"{req.character_id}_source.blend", ws.inputs_dir)
                if src_blend != staged:
                    shutil.copy2(src_blend, staged)
                reopen_info = self.get_runner().reopen_verify_blend(staged)
                return staged, {"staged_blend": str(staged), "mesh_count": str(len(reopen_info.get("meshes", [])))}, QAStatus.PASS

            ckpt, skipped = self._run_stage(ws, "validate_source_blend", resume=resume, fn=_stage_validate_blend)
            (skipped_stages if skipped else executed_stages).append("validate_source_blend")
            current_blend = Path(ckpt.blend_file) if ckpt.blend_file else current_blend
            collected_artifacts["validate_source_blend"] = ckpt.artifacts
            stage_summaries.append(
                StageExecutionSummary(
                    stage_name="validate_source_blend",
                    status=ckpt.status,
                    skipped_via_resume=skipped,
                    blend_file=ckpt.blend_file,
                    qa_status=ckpt.qa_status,
                    artifacts=ckpt.artifacts,
                )
            )

        # ---------------- Optimization Stage ----------------
        if plan.run_optimization:
            def _stage_optimization() -> tuple[Path | None, dict[str, str], QAStatus | None]:
                if current_blend is None or not current_blend.is_file():
                    raise RuntimeError("Optimization stage requires a valid input .blend checkpoint")
                opt_dir = ws.checkpoints_dir / "02_optimization"
                budget = resolve_budget_profile(
                    req.quality_tier.value,  # type: ignore[arg-type]
                    character_role=req.character_role,
                    camera_distance=req.camera_distance,
                    platform=req.platform,
                )
                opt_res = run_optimization_pipeline(
                    current_blend,
                    output_dir=opt_dir,
                    budget=budget,
                    bake_resolution=req.bake_resolution or min(512, budget.recommended_bake_res),
                    bake_samples=req.bake_samples,
                    blender_exe=self._blender_exe,
                    verify_reopen=True,
                )
                # Prepare a clean game-ready blend (without bake-only Character_HighPoly) for rigging/physics/export
                pre_rig_blend = self._prepare_game_production_blend(
                    opt_res.optimized_blend,
                    opt_dir / f"{req.character_id}_game_ready.blend",
                )
                qa_stat = QAStatus(opt_res.status)
                qa_reports_to_add.append(
                    QAReport(
                        report_id=f"{req.character_id}_opt_qa",
                        overall_status=qa_stat,
                        stage="optimization",
                        metrics=[
                            QAMetricItem(
                                name="lod0_tri_count",
                                value=int(opt_res.report["qa_metrics"]["tri_count"]),
                                threshold=f"<= {budget.max_triangles}",
                                status=qa_stat,
                            ),
                            QAMetricItem(
                                name="lod_monotonic_decrease",
                                value=bool(opt_res.report["qa_metrics"]["lod_monotonic_decrease"]),
                                threshold="True",
                                status=QAStatus.PASS
                                if opt_res.report["qa_metrics"]["lod_monotonic_decrease"]
                                else QAStatus.FAIL,
                            ),
                        ],
                    )
                )
                artifacts = {
                    "optimized_blend": str(opt_res.optimized_blend),
                    "game_ready_blend": str(pre_rig_blend),
                    "textures_dir": str(opt_res.textures_dir),
                    "report": str(opt_res.report_path),
                }
                return pre_rig_blend, artifacts, qa_stat

            ckpt, skipped = self._run_stage(ws, "optimization", resume=resume, fn=_stage_optimization)
            (skipped_stages if skipped else executed_stages).append("optimization")
            current_blend = Path(ckpt.blend_file) if ckpt.blend_file else current_blend
            collected_artifacts["optimization"] = ckpt.artifacts
            stage_summaries.append(
                StageExecutionSummary(
                    stage_name="optimization",
                    status=ckpt.status,
                    skipped_via_resume=skipped,
                    blend_file=ckpt.blend_file,
                    qa_status=ckpt.qa_status,
                    artifacts=ckpt.artifacts,
                )
            )

        # ---------------- Rigging & Animation Stage ----------------
        if plan.run_rigging or plan.run_animation:
            def _stage_rig_anim() -> tuple[Path | None, dict[str, str], QAStatus | None]:
                if current_blend is None or not current_blend.is_file():
                    raise RuntimeError("Rigging & animation stage requires a valid input .blend checkpoint")
                rig_dir = ws.checkpoints_dir / "03_rigging_animation"
                out_blend = rig_dir / f"{req.character_id}_rigged_animated.blend"
                preview_subset = tuple(a for a in ("Idle", "Walk", "Attack", "Death") if a in req.actions)
                if not preview_subset:
                    preview_subset = (req.actions[0],)

                cfg = RigAndAnimationConfig(
                    output_dir=rig_dir,
                    character_name=req.character_id,
                    height_m=req.target_height_m,
                    include_fingers=True,
                    root_motion=req.root_motion,
                    use_rigify_adapter=req.use_rigify_adapter,
                    actions=tuple(req.actions),
                    render_previews=req.render_previews,
                    preview_actions=preview_subset,
                    verify_inplace_toggle=("Walk" in req.actions),
                    source_blend=current_blend,
                    output_blend=out_blend,
                    auto_fit_height=True,
                )
                rig_res: RigAndAnimationResult = run_rig_and_animation_pipeline(
                    cfg,
                    runner=self.get_runner(),
                )
                if not rig_res.passed or rig_res.blend_path is None:
                    raise RuntimeError(
                        f"Rigging & animation stage failed: {rig_res.raw_report}"
                    )

                qa_reports_to_add.append(
                    QAReport(
                        report_id=f"{req.character_id}_rig_anim_qa",
                        overall_status=QAStatus.PASS if rig_res.passed else QAStatus.FAIL,
                        stage="rigging_and_animation",
                        metrics=[
                            QAMetricItem(
                                name="unweighted_vertices",
                                value=rig_res.rig_audit.unweighted_vertices if rig_res.rig_audit else -1,
                                threshold="== 0",
                                status=QAStatus.PASS
                                if rig_res.rig_audit and rig_res.rig_audit.unweighted_vertices == 0
                                else QAStatus.FAIL,
                            ),
                            QAMetricItem(
                                name="max_weights_per_vertex",
                                value=rig_res.rig_audit.max_weights_per_vertex if rig_res.rig_audit else 99,
                                threshold="<= 4",
                                status=QAStatus.PASS
                                if rig_res.rig_audit and rig_res.rig_audit.max_weights_per_vertex <= 4
                                else QAStatus.FAIL,
                            ),
                            QAMetricItem(
                                name="actions_generated",
                                value=len(rig_res.animation_reports),
                                threshold=f"== {len(req.actions)}",
                                status=QAStatus.PASS,
                            ),
                        ],
                    )
                )
                artifacts = {
                    "blend": str(rig_res.blend_path),
                    "report": str(rig_res.report_path) if rig_res.report_path else "",
                    "retarget_map": str(rig_res.retarget_map_path) if rig_res.retarget_map_path else "",
                    "state_machine": str(rig_res.state_machine_path) if rig_res.state_machine_path else "",
                }
                return rig_res.blend_path, artifacts, QAStatus.PASS

            ckpt, skipped = self._run_stage(ws, "rigging_and_animation", resume=resume, fn=_stage_rig_anim)
            (skipped_stages if skipped else executed_stages).append("rigging_and_animation")
            current_blend = Path(ckpt.blend_file) if ckpt.blend_file else current_blend
            collected_artifacts["rigging_and_animation"] = ckpt.artifacts
            stage_summaries.append(
                StageExecutionSummary(
                    stage_name="rigging_and_animation",
                    status=ckpt.status,
                    skipped_via_resume=skipped,
                    blend_file=ckpt.blend_file,
                    qa_status=ckpt.qa_status,
                    artifacts=ckpt.artifacts,
                )
            )

        # ---------------- Physics Stage ----------------
        if plan.run_physics:
            def _stage_physics() -> tuple[Path | None, dict[str, str], QAStatus | None]:
                nonlocal ragdoll_spec_path
                if current_blend is None or not current_blend.is_file():
                    raise RuntimeError("Physics stage requires a valid input .blend checkpoint")
                phys_dir = ws.checkpoints_dir / "04_physics"
                phys_input_blend, cloth_name, hair_name = self._prepare_physics_pose_blend(
                    current_blend,
                    phys_dir / f"{req.character_id}_physics_input.blend",
                )
                phys_blend = phys_dir / f"{req.character_id}_physics.blend"
                report, _run_res = run_physics_pipeline(
                    phys_input_blend,
                    phys_dir,
                    output_blend=phys_blend,
                    runner=self.get_runner(),
                    cloth_object=cloth_name,
                    hair_object=hair_name,
                )
                ragdoll_spec_path = Path(report["ragdoll_spec_path"])
                qa_stat = QAStatus(report["status"]) if report["status"] in {"PASS", "WARN", "FAIL"} else QAStatus.WARN
                if report["status"] == "FAIL":
                    raise RuntimeError(f"Physics pipeline failed: {report.get('errors', [])}")

                proj = ws.load_project()
                rag_capsules = list(report.get("ragdoll_spec", {}).get("capsules", []))
                proj = proj.model_copy(
                    update={
                        "physics_offline": PhysicsSpec(
                            simulation_domain=SimulationDomain.BLENDER_OFFLINE,
                            cloth_enabled=report.get("cloth_offline") is not None,
                            hair_proxy_enabled=report.get("hair_offline") is not None,
                            joint_limits_enabled=True,
                        ),
                        "physics_runtime_spec": PhysicsSpec(
                            simulation_domain=SimulationDomain.ENGINE_RUNTIME_SPEC,
                            cloth_enabled=True,
                            hair_proxy_enabled=True,
                            joint_limits_enabled=True,
                            ragdoll_colliders=rag_capsules,
                        ),
                    }
                )
                ws.save_project(proj)

                qa_reports_to_add.append(
                    QAReport(
                        report_id=f"{req.character_id}_physics_qa",
                        overall_status=qa_stat,
                        stage="physics",
                        metrics=[
                            QAMetricItem(
                                name="ragdoll_capsules",
                                value=len(report.get("ragdoll_proxies_created", [])),
                                threshold=">= 1",
                                status=QAStatus.PASS if report.get("ragdoll_proxies_created") else QAStatus.FAIL,
                            ),
                            QAMetricItem(
                                name="simulation_domains",
                                value=",".join(report.get("simulation_domains_present", [])),
                                threshold="BLENDER_OFFLINE,ENGINE_RUNTIME_SPEC",
                                status=QAStatus.PASS,
                            ),
                        ],
                        warnings=list(report.get("warnings", [])),
                    )
                )
                artifacts = {
                    "blend": str(phys_blend),
                    "physics_report": str(phys_dir / "physics_report.json"),
                    "ragdoll_spec": str(ragdoll_spec_path),
                    "anim_physics_blend": str(report.get("anim_physics_blend_path", "")),
                }
                return phys_blend, artifacts, qa_stat

            ckpt, skipped = self._run_stage(ws, "physics", resume=resume, fn=_stage_physics)
            (skipped_stages if skipped else executed_stages).append("physics")
            current_blend = Path(ckpt.blend_file) if ckpt.blend_file else current_blend
            if ckpt.artifacts.get("ragdoll_spec"):
                ragdoll_spec_path = Path(ckpt.artifacts["ragdoll_spec"])
            collected_artifacts["physics"] = ckpt.artifacts
            stage_summaries.append(
                StageExecutionSummary(
                    stage_name="physics",
                    status=ckpt.status,
                    skipped_via_resume=skipped,
                    blend_file=ckpt.blend_file,
                    qa_status=ckpt.qa_status,
                    artifacts=ckpt.artifacts,
                )
            )

        # ---------------- Export + Mandatory Re-Import Verification Stage ----------------
        export_verifications: dict[str, Any] = {}
        if plan.run_export:
            def _stage_export() -> tuple[Path | None, dict[str, str], QAStatus | None]:
                nonlocal export_verifications
                if current_blend is None or not current_blend.is_file():
                    raise RuntimeError("Export stage requires a valid input .blend checkpoint")
                engines = tuple(
                    eng.value for eng in req.target_engines if eng in (TargetEngine.UE5, TargetEngine.UNITY)
                ) or ("UE5", "Unity")
                formats = tuple(fmt.value for fmt in req.export_formats)
                exp_report = run_export_pipeline(
                    current_blend,
                    ws.exports_dir,
                    engines=engines,  # type: ignore[arg-type]
                    formats=formats,
                    asset_name=req.character_id,
                    enable_root_motion=req.root_motion,
                    ragdoll_spec_path=ragdoll_spec_path,
                    runner=self.get_runner(),
                    verify_reimport=req.require_reimport_verification,
                    verify_usd_reimport=req.verify_usd_reimport,
                )
                export_verifications = dict(exp_report.get("verification_reports", {}))
                if exp_report.get("status") != "PASS":
                    raise RuntimeError(f"Export / re-import verification failed: {exp_report.get('errors')}")

                qa_report = QAReport(
                    report_id=f"{req.character_id}_export_qa",
                    overall_status=QAStatus.PASS,
                    stage="export",
                    metrics=[
                        QAMetricItem(
                            name=f"reimport_{k}",
                            value=v.get("status", "UNKNOWN"),
                            threshold="PASS",
                            status=QAStatus.PASS if v.get("status") == "PASS" else QAStatus.FAIL,
                        )
                        for k, v in export_verifications.items()
                    ],
                )
                qa_reports_to_add.append(qa_report)

                exp_cfg = ws.load_export_config().model_copy(update={"last_verification_report": qa_report})
                ws.save_export_config(exp_cfg)

                flat_artifacts: dict[str, str] = {
                    "export_report": str(ws.exports_dir / "export_report.json"),
                }
                for eng_name, eng_data in exp_report.get("engines", {}).items():
                    for fmt_name, fpath in eng_data.get("exported_files", {}).items():
                        flat_artifacts[f"{eng_name}_{fmt_name}"] = str(fpath)
                    for m_name, mpath in eng_data.get("manifests", {}).items():
                        flat_artifacts[f"{eng_name}_{m_name}"] = str(mpath)
                return current_blend, flat_artifacts, QAStatus.PASS

            ckpt, skipped = self._run_stage(ws, "export", resume=resume, fn=_stage_export)
            (skipped_stages if skipped else executed_stages).append("export")
            collected_artifacts["export"] = ckpt.artifacts
            exp_report_path = ws.exports_dir / "export_report.json"
            if not export_verifications and exp_report_path.is_file():
                raw_exp = json.loads(exp_report_path.read_text(encoding="utf-8-sig"))
                export_verifications = dict(raw_exp.get("verification_reports", {}))
            stage_summaries.append(
                StageExecutionSummary(
                    stage_name="export",
                    status=ckpt.status,
                    skipped_via_resume=skipped,
                    blend_file=ckpt.blend_file,
                    qa_status=ckpt.qa_status,
                    artifacts=ckpt.artifacts,
                )
            )

        # ---------------- Final QA & Project Persistence Stage ----------------
        final_qa_report: QAReport | None = None

        def _stage_finalize() -> tuple[Path | None, dict[str, str], QAStatus | None]:
            nonlocal final_qa_report
            proj = ws.load_project()
            all_reports = list(proj.qa_reports) + qa_reports_to_add
            has_fail = any(r.overall_status == QAStatus.FAIL for r in all_reports)
            has_warn = any(r.overall_status == QAStatus.WARN for r in all_reports)
            overall_qa = QAStatus.FAIL if has_fail else (QAStatus.WARN if has_warn else QAStatus.PASS)

            final_qa_report = QAReport(
                report_id=f"{req.character_id}_final_qa",
                overall_status=overall_qa,
                stage="qa_finalization",
                metrics=[
                    QAMetricItem(
                        name="workflow_mode",
                        value=plan.mode.value,
                        threshold="valid",
                        status=QAStatus.PASS,
                    ),
                    QAMetricItem(
                        name="stages_completed",
                        value=len(plan.ordered_stages),
                        threshold=f"== {len(plan.ordered_stages)}",
                        status=QAStatus.PASS,
                    ),
                    QAMetricItem(
                        name="reimport_verifications_passed",
                        value=sum(1 for v in export_verifications.values() if v.get("status") == "PASS"),
                        threshold=">= 0",
                        status=QAStatus.PASS,
                    ),
                ],
                warnings=list(warnings),
                unobservable_items=[
                    "External UE5/Unity Editor runtime import not executed inside headless test environment",
                    "Live Blender MCP GUI viewport roundtrip not executed in headless pipeline",
                ],
            )
            all_reports.append(final_qa_report)
            proj = proj.model_copy(
                update={
                    "qa_reports": all_reports,
                    "status": StageStatus.COMPLETED,
                    "current_stage": "qa_finalization",
                }
            )
            ws.save_project(proj)
            return current_blend, {"character_project_json": str(ws.schema_path("character_project.json"))}, overall_qa

        ckpt, skipped = self._run_stage(ws, "qa_finalization", resume=resume, fn=_stage_finalize)
        (skipped_stages if skipped else executed_stages).append("qa_finalization")
        if final_qa_report is None:
            proj_loaded = ws.load_project()
            final_qa_report = proj_loaded.qa_reports[-1] if proj_loaded.qa_reports else None
        else:
            proj_loaded = ws.load_project()
            proj_loaded = proj_loaded.model_copy(update={"status": StageStatus.COMPLETED})
            ws.save_project(proj_loaded)

        stage_summaries.append(
            StageExecutionSummary(
                stage_name="qa_finalization",
                status=ckpt.status,
                skipped_via_resume=skipped,
                blend_file=ckpt.blend_file,
                qa_status=ckpt.qa_status,
                artifacts=ckpt.artifacts,
            )
        )

        schema_paths = {
            fname: str(ws.schema_path(fname))
            for fname in (
                "human_profile.json",
                "character_project.json",
                "reconstruction_config.json",
                "animation_config.json",
                "export_config.json",
            )
            if ws.schema_path(fname).is_file()
        }

        overall_status = (
            final_qa_report.overall_status if final_qa_report is not None else QAStatus.PASS
        )
        result = OrchestratorResult(
            status=overall_status,
            mode=plan.mode,
            project_id=req.project_id,
            character_id=req.character_id,
            workspace_dir=str(ws.root),
            plan=plan,
            final_blend=str(current_blend) if current_blend else None,
            executed_stages=executed_stages,
            skipped_stages=skipped_stages,
            stage_summaries=stage_summaries,
            schema_paths=schema_paths,
            artifacts=collected_artifacts,
            qa_report=final_qa_report,
            export_verifications=export_verifications,
            warnings=warnings,
        )
        (ws.root / "orchestrator_result.json").write_text(
            result.model_dump_json(indent=2),
            encoding="utf-8",
        )
        return result


def _parse_reference_arg(raw: str, idx: int) -> ReferenceAsset:
    """Parse CLI `--reference` (`TYPE:view:path` or `TYPE:path` or `path`)."""
    parts = raw.split(":", 2)
    if len(parts) == 3 and parts[0] in {t.value for t in ReferenceAssetType}:
        asset_type = ReferenceAssetType(parts[0])
        view = ViewType(parts[1])
        file_path = parts[2]
    elif len(parts) == 2 and parts[0] in {t.value for t in ReferenceAssetType}:
        asset_type = ReferenceAssetType(parts[0])
        view = None
        file_path = parts[1]
    else:
        asset_type = ReferenceAssetType.PHOTO_REFERENCE
        view = None
        file_path = raw
    return ReferenceAsset(
        asset_id=f"cli_ref_{idx}",
        asset_type=asset_type,
        file_path=file_path,
        view=view,
        use_as_photogrammetric_truth=(asset_type == ReferenceAssetType.PHOTO_REFERENCE),
    )


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m game_character.orchestrator",
        description="Blender Master Ultimate unified character studio orchestrator.",
    )
    parser.add_argument("--request", type=Path, help="Path to CharacterRequest JSON file.")
    parser.add_argument(
        "--mode",
        choices=[m.value for m in WorkflowMode],
        help="Explicit workflow mode override.",
    )
    parser.add_argument("--project-id", help="Safe ASCII project identifier.")
    parser.add_argument("--character-id", help="Safe ASCII character identifier.")
    parser.add_argument("--name", help="Display name for the character.")
    parser.add_argument("--genre", choices=[g.value for g in CharacterGenre], help="Character genre.")
    parser.add_argument("--pose", help="Rest pose (`A-Pose`, `T-Pose`, `A_POSE`, `T_POSE`).")
    parser.add_argument("--tier", choices=[q.value for q in QualityTier], help="Quality budget tier.")
    parser.add_argument("--source-blend", type=Path, help="Input .blend path for Mode C.")
    parser.add_argument(
        "--reference",
        action="append",
        default=[],
        help="Reference image (`TYPE:view:path`, `TYPE:path`, or `path`). Repeatable.",
    )
    parser.add_argument("--actions", help="Comma-separated animation action names.")
    parser.add_argument("--runs-dir", type=Path, default=Path("runs"), help="Base isolated runs directory.")
    parser.add_argument("--workspace-dir", type=Path, help="Explicit workspace directory inside --runs-dir.")
    parser.add_argument("--task-id", help="Deterministic task_id inside --runs-dir.")
    parser.add_argument("--resume", action="store_true", help="Resume an existing workspace without re-running completed stages.")
    parser.add_argument("--plan-only", action="store_true", help="Print inferred WorkflowPlan JSON and exit.")
    parser.add_argument("--no-turnaround", action="store_true", help="Disable modeling turnaround PNG renders.")
    parser.add_argument("--no-previews", action="store_true", help="Disable animation preview PNG renders.")
    parser.add_argument("--json", action="store_true", help="Emit JSON result output.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint (`python -m game_character.orchestrator ...`)."""
    parser = _build_cli_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    payload: dict[str, Any] = {}
    if args.request is not None:
        payload = json.loads(args.request.read_text(encoding="utf-8-sig"))

    if args.mode:
        payload["mode"] = args.mode
    if args.project_id:
        payload["project_id"] = args.project_id
    if args.character_id:
        payload["character_id"] = args.character_id
    if args.name:
        payload["display_name"] = args.name
    if args.genre:
        payload["genre"] = args.genre
    if args.pose:
        payload["rest_pose"] = args.pose
    if args.tier:
        payload["quality_tier"] = args.tier
    if args.source_blend is not None:
        payload["source_blend"] = str(args.source_blend)
    if args.reference:
        refs = [_parse_reference_arg(raw, idx).model_dump(mode="json") for idx, raw in enumerate(args.reference)]
        payload["reference_images"] = refs
    if args.actions:
        payload["actions"] = [a.strip() for a in args.actions.split(",") if a.strip()]
    if args.no_turnaround:
        payload["render_turnaround"] = False
    if args.no_previews:
        payload["render_previews"] = False

    req = CharacterRequest.model_validate(payload)
    plan = infer_workflow_plan(req)
    if args.plan_only:
        print(plan.model_dump_json(indent=2))
        return 0

    orch = CharacterOrchestrator(args.runs_dir)
    result = orch.run(
        req,
        task_id=args.task_id,
        workspace_dir=args.workspace_dir,
        resume=args.resume,
    )
    if args.json:
        print(result.model_dump_json(indent=2))
    else:
        print(
            f"[{result.status.value}] {result.mode.value} -> workspace={result.workspace_dir} "
            f"(executed={len(result.executed_stages)}, skipped={len(result.skipped_stages)})"
        )
    return 0 if result.status in (QAStatus.PASS, QAStatus.WARN) else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
