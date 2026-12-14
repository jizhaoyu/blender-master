"""Unified Pydantic v2 data schemas for Blender Master Ultimate."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")

REQUIRED_GAME_ACTIONS: tuple[str, ...] = (
    "Idle",
    "Walk",
    "Run",
    "Sprint",
    "Jump",
    "Fall",
    "Landing",
    "Attack",
    "HitReaction",
    "Dodge",
    "Roll",
    "Crouch",
    "Climb",
    "Death",
)

CYCLIC_GAME_ACTIONS: frozenset[str] = frozenset({"Idle", "Walk", "Run", "Sprint", "Crouch", "Climb"})

REQUIRED_FACIAL_BLENDSHAPES: tuple[str, ...] = (
    "Basis",
    "eyeBlinkLeft",
    "eyeBlinkRight",
    "jawOpen",
    "mouthSmileLeft",
    "mouthSmileRight",
    "mouthFrownLeft",
    "mouthFrownRight",
    "browInnerUp",
    "mouthFunnel",
    "mouthPucker",
    "viseme_AA",
    "viseme_OH",
    "viseme_EE",
)

STANDARD_HUMANOID_BONES: tuple[str, ...] = (
    "root",
    "pelvis",
    "spine_01",
    "spine_02",
    "spine_03",
    "neck_01",
    "head",
    "clavicle_l",
    "upperarm_l",
    "lowerarm_l",
    "hand_l",
    "clavicle_r",
    "upperarm_r",
    "lowerarm_r",
    "hand_r",
    "thigh_l",
    "calf_l",
    "foot_l",
    "ball_l",
    "thigh_r",
    "calf_r",
    "foot_r",
    "ball_r",
)

RECONSTRUCTION_STAGES: tuple[str, ...] = (
    "camera",
    "body_proportions",
    "body_shape",
    "head_shape",
    "facial_features",
    "local_geometry",
    "texture",
)


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def validate_safe_identifier(value: str, field_name: str = "identifier") -> str:
    """Validate an ASCII identifier and reject path separators or Windows reserved device names."""
    if not isinstance(value, str) or not _IDENTIFIER_RE.match(value):
        raise ValueError(
            f"{field_name} must match ^[A-Za-z0-9][A-Za-z0-9_.-]{{0,63}}$; got {value!r}"
        )
    if ".." in value or "/" in value or "\\" in value:
        raise ValueError(f"{field_name} must not contain path traversal tokens: {value!r}")
    stem = value.split(".", 1)[0].upper()
    if stem in WINDOWS_RESERVED_NAMES:
        raise ValueError(f"{field_name} uses Windows reserved device name: {value!r}")
    return value


def _assert_finite_tuple(values: tuple[float, ...], field_name: str) -> tuple[float, ...]:
    """Ensure every number in a float tuple is finite (not NaN or Inf)."""
    for item in values:
        if isinstance(item, bool) or not math.isfinite(item):
            raise ValueError(f"{field_name} must contain only finite floats; got {values!r}")
    return values


class StrictSchemaModel(BaseModel):
    """Base Pydantic v2 model with strict extra-field rejection and JSON validation."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, str_strip_whitespace=True)


class WorkflowMode(str, Enum):
    """Primary character studio production modes."""

    MODE_A_REFERENCE_RECONSTRUCTION = "MODE_A_REFERENCE_RECONSTRUCTION"
    MODE_B_CREATIVE_GENERATION = "MODE_B_CREATIVE_GENERATION"
    MODE_C_GAME_PRODUCTION = "MODE_C_GAME_PRODUCTION"


class ReferenceAssetType(str, Enum):
    """Strict classification preventing concept art from posing as photogrammetric truth."""

    CONCEPT_REFERENCE = "CONCEPT_REFERENCE"
    GEOMETRY_REFERENCE = "GEOMETRY_REFERENCE"
    PHOTO_REFERENCE = "PHOTO_REFERENCE"


class CharacterGenre(str, Enum):
    """Supported stylized and realistic character design presets."""

    SCI_FI = "sci_fi"
    FANTASY = "fantasy"
    MODERN_MILITARY = "modern_military"
    CYBERPUNK = "cyberpunk"
    ANIME = "anime"
    REALISTIC = "realistic"
    MONSTER_NONHUMAN = "monster_nonhuman"


class RestPoseType(str, Enum):
    """Canonical bind/design rest poses."""

    T_POSE = "T-Pose"
    A_POSE = "A-Pose"


class ViewType(str, Enum):
    """Standardized multi-view turnaround and verification angles."""

    FRONT = "front"
    SIDE = "side"
    BACK = "back"
    THREE_QUARTER_45 = "three_quarter_45"
    OBLIQUE = "oblique"
    FACE_CLOSEUP = "face_closeup"


class QualityTier(str, Enum):
    """Dynamic game asset budget tiers."""

    MOBILE = "Mobile"
    INDIE = "Indie"
    AA = "AA"
    AAA = "AAA"


class TargetEngine(str, Enum):
    """Target downstream engines and native Blender output."""

    UE5 = "UE5"
    UNITY = "Unity"
    BLENDER = "Blender"


class ExportFormat(str, Enum):
    """Supported 3D character delivery file formats."""

    FBX = "fbx"
    GLB = "glb"
    USD = "usd"
    USDC = "usdc"
    BLEND = "blend"


class SimulationDomain(str, Enum):
    """Mandatory separation between Blender offline simulation and engine runtime specs."""

    BLENDER_OFFLINE = "BLENDER_OFFLINE"
    ENGINE_RUNTIME_SPEC = "ENGINE_RUNTIME_SPEC"


class QAStatus(str, Enum):
    """Explicit verification verdicts distinguishing observation gaps from failures."""

    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"
    INVALID = "INVALID"
    UNOBSERVABLE = "UNOBSERVABLE"


class StageStatus(str, Enum):
    """Lifecycle status for a pipeline stage checkpoint."""

    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class ReferenceAsset(StrictSchemaModel):
    """Typed reference asset metadata with photogrammetric provenance guard."""

    asset_id: str
    asset_type: ReferenceAssetType
    file_path: str
    sha256: str | None = None
    view: ViewType | None = None
    width_px: int | None = Field(default=None, ge=16, le=32768)
    height_px: int | None = Field(default=None, ge=16, le=32768)
    use_as_photogrammetric_truth: bool = False
    provenance: str = ""
    notes: str = ""

    @field_validator("asset_id")
    @classmethod
    def _check_asset_id(cls, value: str) -> str:
        return validate_safe_identifier(value, "asset_id")

    @model_validator(mode="after")
    def _enforce_reference_separation(self) -> "ReferenceAsset":
        if (
            self.asset_type == ReferenceAssetType.CONCEPT_REFERENCE
            and self.use_as_photogrammetric_truth
        ):
            raise ValueError(
                "CONCEPT_REFERENCE cannot be promoted to photogrammetric ground truth "
                "(use PHOTO_REFERENCE or GEOMETRY_REFERENCE with explicit calibration)."
            )
        return self


def assert_photogrammetric_reference(asset: ReferenceAsset) -> None:
    """Reject concept references from any photogrammetric reconstruction path."""
    if asset.asset_type == ReferenceAssetType.CONCEPT_REFERENCE:
        raise ValueError(
            f"Reference {asset.asset_id!r} is CONCEPT_REFERENCE and cannot be used as photogrammetric ground truth."
        )


class CameraSpec(StrictSchemaModel):
    """Explicit camera specification (orthographic or perspective) in Z-up meters."""

    name: str
    projection: Literal["ORTHO", "PERSP"] = "PERSP"
    eye: tuple[float, float, float]
    target: tuple[float, float, float] = (0.0, 0.0, 1.0)
    up: tuple[float, float, float] = (0.0, 0.0, 1.0)
    lens_mm: float = Field(default=50.0, ge=1.0, le=5000.0)
    ortho_scale: float = Field(default=2.2, gt=0.0, le=10000.0)
    sensor_width_mm: float = Field(default=36.0, ge=1.0, le=1000.0)
    sensor_height_mm: float = Field(default=24.0, ge=1.0, le=1000.0)
    resolution: tuple[int, int] = (1024, 1024)
    clip_start: float = Field(default=0.01, ge=1e-6)
    clip_end: float = Field(default=100.0, gt=0.0)
    rotation_euler_rad: tuple[float, float, float] | None = None
    calibrated: bool = False

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        return validate_safe_identifier(value, "camera.name")

    @field_validator("eye", "target", "up")
    @classmethod
    def _check_vec3(cls, value: tuple[float, float, float]) -> tuple[float, float, float]:
        _assert_finite_tuple(value, "camera vector")
        return value

    @field_validator("resolution")
    @classmethod
    def _check_resolution(cls, value: tuple[int, int]) -> tuple[int, int]:
        w, h = value
        if not (16 <= w <= 16384 and 16 <= h <= 16384):
            raise ValueError(f"Camera resolution out of range [16, 16384]: {value!r}")
        return value

    @model_validator(mode="after")
    def _check_clip_and_rotation(self) -> "CameraSpec":
        if self.clip_start >= self.clip_end:
            raise ValueError("clip_start must be strictly less than clip_end")
        if self.rotation_euler_rad is not None:
            _assert_finite_tuple(self.rotation_euler_rad, "rotation_euler_rad")
        return self


class BodyParams(StrictSchemaModel):
    """Canonical right-handed Z-up parametric humanoid body specification."""

    coordinate_system: Literal["RIGHT_HANDED_Z_UP"] = "RIGHT_HANDED_Z_UP"
    unit: Literal["meters"] = "meters"
    height_m: float = Field(default=1.75, ge=0.3, le=4.0)
    shoulder_width_ratio: float = Field(default=0.25, ge=0.1, le=0.6)
    hip_width_ratio: float = Field(default=0.19, ge=0.08, le=0.5)
    waist_ratio: float = Field(default=0.15, ge=0.06, le=0.45)
    arm_span_ratio: float = Field(default=1.0, ge=0.6, le=1.5)
    leg_length_ratio: float = Field(default=0.48, ge=0.3, le=0.65)
    head_to_body_ratio: float = Field(default=0.13, ge=0.07, le=0.35)
    muscle_mass: float = Field(default=0.5, ge=0.0, le=1.0)
    body_fat: float = Field(default=0.2, ge=0.0, le=1.0)
    shape_betas: list[float] = Field(default_factory=lambda: [0.0] * 10)
    rest_pose: RestPoseType = RestPoseType.A_POSE
    backend: Literal["native_parametric", "makehuman_mpfb2", "smplx_gated"] = "native_parametric"

    @field_validator("shape_betas")
    @classmethod
    def _check_betas(cls, value: list[float]) -> list[float]:
        for idx, b in enumerate(value):
            if isinstance(b, bool) or not math.isfinite(b):
                raise ValueError(f"shape_betas[{idx}] must be finite; got {b!r}")
        return value


class FaceIdentityParams(StrictSchemaModel):
    """Permanent facial identity parameters decoupled from transient expression/pose."""

    shape_coeffs: list[float] = Field(default_factory=lambda: [0.0] * 32)
    eye_spacing_ratio: float = Field(default=0.46, ge=0.25, le=0.75)
    nose_length_ratio: float = Field(default=0.33, ge=0.15, le=0.55)
    jaw_width_ratio: float = Field(default=0.75, ge=0.4, le=1.1)
    cheekbone_prominence: float = Field(default=0.5, ge=0.0, le=1.0)
    lip_fullness: float = Field(default=0.5, ge=0.0, le=1.0)
    ear_size_ratio: float = Field(default=0.32, ge=0.15, le=0.6)
    identity_locked: bool = True

    @field_validator("shape_coeffs")
    @classmethod
    def _check_shape_coeffs(cls, value: list[float]) -> list[float]:
        for idx, coeff in enumerate(value):
            if isinstance(coeff, bool) or not math.isfinite(coeff):
                raise ValueError(f"shape_coeffs[{idx}] must be finite; got {coeff!r}")
        return value


class FaceExpressionParams(StrictSchemaModel):
    """Transient facial expression deltas (e.g., smile, blink, visemes)."""

    blendshape_weights: dict[str, float] = Field(default_factory=dict)
    expression_coeffs: list[float] = Field(default_factory=lambda: [0.0] * 16)
    neutral_normalized: bool = True

    @field_validator("blendshape_weights")
    @classmethod
    def _check_blendshape_weights(cls, value: dict[str, float]) -> dict[str, float]:
        for key, weight in value.items():
            if isinstance(weight, bool) or not math.isfinite(weight) or not (0.0 <= weight <= 1.0):
                raise ValueError(
                    f"Blendshape weight {key!r} must be in [0.0, 1.0]; got {weight!r}"
                )
        return value


class FaceHeadPoseParams(StrictSchemaModel):
    """Head orientation and neck translation decoupled from facial identity."""

    yaw_deg: float = Field(default=0.0, ge=-180.0, le=180.0)
    pitch_deg: float = Field(default=0.0, ge=-90.0, le=90.0)
    roll_deg: float = Field(default=0.0, ge=-180.0, le=180.0)
    translation_m: tuple[float, float, float] = (0.0, 0.0, 0.0)

    @field_validator("translation_m")
    @classmethod
    def _check_translation(cls, value: tuple[float, float, float]) -> tuple[float, float, float]:
        _assert_finite_tuple(value, "translation_m")
        return value


class FaceParams(StrictSchemaModel):
    """Strictly decoupled facial representation: identity_shape + expression + head_pose."""

    identity_shape: FaceIdentityParams = Field(default_factory=FaceIdentityParams)
    expression: FaceExpressionParams = Field(default_factory=FaceExpressionParams)
    head_pose: FaceHeadPoseParams = Field(default_factory=FaceHeadPoseParams)
    backend: Literal[
        "native_parametric_face",
        "mediapipe_landmarks",
        "flame_gated",
        "deca_gated",
    ] = "native_parametric_face"


class ClothingLayerSpec(StrictSchemaModel):
    """Individual separated garment/armor/accessory mesh specification."""

    layer_id: str
    name: str
    category: Literal[
        "bodysuit",
        "jacket",
        "tunic",
        "armor_plate",
        "pants",
        "boots",
        "gloves",
        "belt",
        "cloak",
        "accessory",
        "weapon",
    ]
    separate_mesh_object: Literal[True] = True
    material_slot: str
    thickness_m: float = Field(default=0.005, gt=0.0, le=0.2)
    physics_enabled: bool = False

    @field_validator("layer_id")
    @classmethod
    def _check_layer_id(cls, value: str) -> str:
        return validate_safe_identifier(value, "layer_id")


class ClothingSpec(StrictSchemaModel):
    """Layered clothing and hair representation settings."""

    layers: list[ClothingLayerSpec] = Field(default_factory=list)
    hair_mode: Literal["hair_cards", "blender_curves", "hybrid"] = "hair_cards"
    hair_proxy_mesh: bool = True


class MaterialSpec(StrictSchemaModel):
    """PBR Principled BSDF material definition and baked map manifest."""

    material_name: str
    shader_model: Literal["PrincipledBSDF"] = "PrincipledBSDF"
    base_color_rgba: tuple[float, float, float, float] = (0.7, 0.7, 0.7, 1.0)
    metallic: float = Field(default=0.0, ge=0.0, le=1.0)
    roughness: float = Field(default=0.5, ge=0.0, le=1.0)
    texture_resolution: int = Field(default=1024, ge=64, le=8192)
    maps: dict[str, str] = Field(default_factory=dict)
    uv_layer: str = "UVMap"

    @field_validator("base_color_rgba")
    @classmethod
    def _check_rgba(
        cls, value: tuple[float, float, float, float]
    ) -> tuple[float, float, float, float]:
        for c in value:
            if isinstance(c, bool) or not math.isfinite(c) or not (0.0 <= c <= 1.0):
                raise ValueError(f"RGBA channel must be in [0.0, 1.0]; got {value!r}")
        return value


class SkeletonSpec(StrictSchemaModel):
    """Game-engine compatible humanoid skeleton and retarget mapping."""

    rig_type: Literal["game_humanoid", "rigify_baked"] = "game_humanoid"
    root_bone: str = "root"
    bone_names: list[str] = Field(default_factory=lambda: list(STANDARD_HUMANOID_BONES))
    retarget_ue5_map: dict[str, str] = Field(default_factory=dict)
    retarget_unity_map: dict[str, str] = Field(default_factory=dict)
    ik_chains: list[str] = Field(default_factory=lambda: ["hand_l", "hand_r", "foot_l", "foot_r"])
    max_influences_per_vertex: int = Field(default=4, ge=1, le=8)


class PhysicsSpec(StrictSchemaModel):
    """Physics configuration with mandatory offline-vs-runtime domain separation."""

    simulation_domain: SimulationDomain
    cloth_enabled: bool = True
    hair_proxy_enabled: bool = True
    joint_limits_enabled: bool = True
    ragdoll_colliders: list[dict[str, Any]] = Field(default_factory=list)
    engine_runtime_notes: str = (
        "BLENDER_OFFLINE proxies do not substitute for UE5 Chaos or Unity Cloth runtime simulation."
    )


class QAMetricItem(StrictSchemaModel):
    """Single quantitative QA check observation."""

    name: str
    value: float | int | str | bool
    threshold: str = ""
    status: QAStatus


class QAReport(StrictSchemaModel):
    """Structured quality assurance report for a pipeline stage or deliverable."""

    report_id: str
    overall_status: QAStatus
    stage: str
    metrics: list[QAMetricItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)
    unobservable_items: list[str] = Field(default_factory=list)
    generated_at_utc: str = Field(default_factory=utc_now_iso)

    @field_validator("report_id")
    @classmethod
    def _check_report_id(cls, value: str) -> str:
        return validate_safe_identifier(value, "report_id")


class ExecutionLogEntry(StrictSchemaModel):
    """Structured execution log record persisted in character_project.json."""

    timestamp_utc: str = Field(default_factory=utc_now_iso)
    stage: str
    level: Literal["INFO", "WARNING", "ERROR"] = "INFO"
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class StageCheckpoint(StrictSchemaModel):
    """Checkpoint record enabling safe crash/timeout resume without overwriting."""

    stage_name: str
    status: StageStatus = StageStatus.PENDING
    started_at_utc: str | None = None
    completed_at_utc: str | None = None
    attempt: int = Field(default=1, ge=1)
    blend_file: str | None = None
    artifacts: dict[str, str] = Field(default_factory=dict)
    qa_status: QAStatus | None = None
    error_message: str | None = None


class LossWeights(StrictSchemaModel):
    """Six-term joint optimization loss weights for HRS multi-view fitting."""

    w_landmark: float = Field(default=1.0, ge=0.0)
    w_silhouette: float = Field(default=1.5, ge=0.0)
    w_geometry: float = Field(default=0.8, ge=0.0)
    w_identity: float = Field(default=1.2, ge=0.0)
    w_texture: float = Field(default=0.5, ge=0.0)
    w_regularization: float = Field(default=0.2, ge=0.0)


class AnimationClipSpec(StrictSchemaModel):
    """Specification for a single character animation action."""

    name: str
    cyclic: bool = False
    frame_start: int = Field(default=1, ge=0)
    frame_end: int = Field(default=30, ge=1)
    root_motion: bool = False
    blend_in_s: float = Field(default=0.15, ge=0.0)
    blend_out_s: float = Field(default=0.15, ge=0.0)

    @model_validator(mode="after")
    def _check_frames(self) -> "AnimationClipSpec":
        if self.frame_end <= self.frame_start:
            raise ValueError("frame_end must be greater than frame_start")
        return self


class StateTransitionSpec(StrictSchemaModel):
    """Animation state-machine transition rule."""

    from_state: str
    to_state: str
    condition: str
    blend_duration_s: float = Field(default=0.15, ge=0.0, le=5.0)


class ExportTargetSpec(StrictSchemaModel):
    """Target game engine export profile and format specification."""

    engine: TargetEngine
    file_format: ExportFormat
    filename: str
    axis_forward: str = "-Y"
    axis_up: str = "Z"
    unit_scale: float = Field(default=1.0, gt=0.0)
    include_animations: bool = True
    include_morph_targets: bool = True
    include_lods: bool = True


# ---------------------------------------------------------------------------
# Five Canonical Top-Level Schemas (persisted as the 5 workspace JSON files)
# ---------------------------------------------------------------------------


class HumanProfile(StrictSchemaModel):
    """Top-level schema for `human_profile.json`."""

    schema_version: str = "1.0.0"
    project_id: str
    character_id: str
    display_name: str = "Unnamed Character"
    mode: WorkflowMode
    genre: CharacterGenre = CharacterGenre.REALISTIC
    body: BodyParams = Field(default_factory=BodyParams)
    face: FaceParams = Field(default_factory=FaceParams)
    clothing: ClothingSpec = Field(default_factory=ClothingSpec)
    materials: list[MaterialSpec] = Field(default_factory=list)
    references: list[ReferenceAsset] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("project_id", "character_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_safe_identifier(value, "id")


class ReconstructionConfig(StrictSchemaModel):
    """Top-level schema for `reconstruction_config.json`."""

    schema_version: str = "1.0.0"
    project_id: str
    character_id: str
    mode: WorkflowMode = WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION
    input_references: list[ReferenceAsset] = Field(default_factory=list)
    holdout_views: list[ViewType] = Field(default_factory=lambda: [ViewType.OBLIQUE])
    cameras: list[CameraSpec] = Field(default_factory=list)
    body_backend: Literal["native_parametric", "makehuman_mpfb2", "smplx_gated"] = "native_parametric"
    face_backend: Literal[
        "native_parametric_face",
        "mediapipe_landmarks",
        "flame_gated",
        "deca_gated",
    ] = "native_parametric_face"
    allow_noncommercial_models: bool = False
    allow_model_download: bool = False
    allow_paid_api: bool = False
    loss_weights: LossWeights = Field(default_factory=LossWeights)
    stages: list[str] = Field(default_factory=lambda: list(RECONSTRUCTION_STAGES))
    max_iterations_per_stage: int = Field(default=60, ge=1, le=2000)
    min_image_quality_score: float = Field(default=0.4, ge=0.0, le=1.0)

    @field_validator("project_id", "character_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_safe_identifier(value, "id")

    def get_photogrammetric_references(self) -> list[ReferenceAsset]:
        """Return only references eligible for geometry/photo reconstruction (never CONCEPT_REFERENCE)."""
        return [
            ref
            for ref in self.input_references
            if ref.asset_type in (ReferenceAssetType.PHOTO_REFERENCE, ReferenceAssetType.GEOMETRY_REFERENCE)
        ]


def _default_animation_clips() -> list[AnimationClipSpec]:
    return [
        AnimationClipSpec(
            name=action,
            cyclic=(action in CYCLIC_GAME_ACTIONS),
            frame_start=1,
            frame_end=31 if action in CYCLIC_GAME_ACTIONS else 45,
            root_motion=(action in {"Walk", "Run", "Sprint", "Jump", "Dodge", "Roll", "Climb"}),
        )
        for action in REQUIRED_GAME_ACTIONS
    ]


class AnimationConfig(StrictSchemaModel):
    """Top-level schema for `animation_config.json`."""

    schema_version: str = "1.0.0"
    project_id: str
    character_id: str
    skeleton: SkeletonSpec = Field(default_factory=SkeletonSpec)
    fps: int = Field(default=30, ge=15, le=240)
    root_motion_enabled: bool = True
    actions: list[AnimationClipSpec] = Field(default_factory=_default_animation_clips)
    facial_blendshapes: list[str] = Field(default_factory=lambda: list(REQUIRED_FACIAL_BLENDSHAPES))
    state_machine_transitions: list[StateTransitionSpec] = Field(default_factory=list)

    @field_validator("project_id", "character_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_safe_identifier(value, "id")


def _default_export_targets() -> list[ExportTargetSpec]:
    return [
        ExportTargetSpec(
            engine=TargetEngine.UE5,
            file_format=ExportFormat.FBX,
            filename="character_ue5.fbx",
            axis_forward="-Y",
            axis_up="Z",
            unit_scale=1.0,
        ),
        ExportTargetSpec(
            engine=TargetEngine.UNITY,
            file_format=ExportFormat.GLB,
            filename="character_unity.glb",
            axis_forward="-Z",
            axis_up="Y",
            unit_scale=1.0,
        ),
    ]


class ExportConfig(StrictSchemaModel):
    """Top-level schema for `export_config.json`."""

    schema_version: str = "1.0.0"
    project_id: str
    character_id: str
    quality_tier: QualityTier = QualityTier.AA
    targets: list[ExportTargetSpec] = Field(default_factory=_default_export_targets)
    lod_levels: int = Field(default=4, ge=1, le=6)
    require_reimport_verification: bool = True
    reimport_checks: list[str] = Field(
        default_factory=lambda: [
            "scale_height",
            "orientation",
            "armature_bones",
            "skin_weights",
            "animations",
            "blendshapes",
            "materials",
            "lods",
        ]
    )
    output_dir: str = "exports"
    last_verification_report: QAReport | None = None

    @field_validator("project_id", "character_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_safe_identifier(value, "id")


class CharacterProject(StrictSchemaModel):
    """Top-level schema for `character_project.json` orchestrating all pipeline stages."""

    schema_version: str = "1.0.0"
    project_id: str
    character_id: str
    mode: WorkflowMode
    genre: CharacterGenre = CharacterGenre.SCI_FI
    quality_tier: QualityTier = QualityTier.AA
    workspace_dir: str
    profile_path: str = "schemas/human_profile.json"
    reconstruction_config_path: str | None = None
    animation_config_path: str = "schemas/animation_config.json"
    export_config_path: str = "schemas/export_config.json"
    cameras: list[CameraSpec] = Field(default_factory=list)
    skeleton: SkeletonSpec = Field(default_factory=SkeletonSpec)
    physics_offline: PhysicsSpec = Field(
        default_factory=lambda: PhysicsSpec(simulation_domain=SimulationDomain.BLENDER_OFFLINE)
    )
    physics_runtime_spec: PhysicsSpec = Field(
        default_factory=lambda: PhysicsSpec(simulation_domain=SimulationDomain.ENGINE_RUNTIME_SPEC)
    )
    qa_reports: list[QAReport] = Field(default_factory=list)
    checkpoints: dict[str, StageCheckpoint] = Field(default_factory=dict)
    logs: list[ExecutionLogEntry] = Field(default_factory=list)
    current_stage: str = "init"
    status: StageStatus = StageStatus.PENDING

    @field_validator("project_id", "character_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_safe_identifier(value, "id")

    @model_validator(mode="after")
    def _check_physics_domains(self) -> "CharacterProject":
        if self.physics_offline.simulation_domain != SimulationDomain.BLENDER_OFFLINE:
            raise ValueError("physics_offline.simulation_domain must be BLENDER_OFFLINE")
        if self.physics_runtime_spec.simulation_domain != SimulationDomain.ENGINE_RUNTIME_SPEC:
            raise ValueError("physics_runtime_spec.simulation_domain must be ENGINE_RUNTIME_SPEC")
        return self
