"""Pydantic v2 data contracts and enums for `game_character.design_engine`."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator


class CharacterGenre(str, Enum):
    """Supported character production genres."""

    SCI_FI = "sci_fi"
    FANTASY = "fantasy"
    MODERN_MILITARY = "modern_military"
    CYBERPUNK = "cyberpunk"
    ANIME = "anime"
    REALISTIC = "realistic"
    MONSTER_NONHUMAN = "monster_nonhuman"


class ReferencePose(str, Enum):
    """Canonical neutral modeling reference poses."""

    T_POSE = "T-Pose"
    A_POSE = "A-Pose"


class TurnaroundView(str, Enum):
    """Supported multi-view turnaround & closeup angles."""

    FRONT = "front"
    SIDE = "side"
    BACK = "back"
    THREE_QUARTER_45 = "three_quarter_45"
    FACE_CLOSEUP = "face_closeup"


CORE_ORTHO_VIEWS: tuple[TurnaroundView, ...] = (
    TurnaroundView.FRONT,
    TurnaroundView.SIDE,
    TurnaroundView.BACK,
)

ALL_TURNAROUND_VIEWS: tuple[TurnaroundView, ...] = (
    TurnaroundView.FRONT,
    TurnaroundView.SIDE,
    TurnaroundView.BACK,
    TurnaroundView.THREE_QUARTER_45,
    TurnaroundView.FACE_CLOSEUP,
)


class ReferenceAssetType(str, Enum):
    """Strict provenance classification for character reference assets."""

    CONCEPT_REFERENCE = "CONCEPT_REFERENCE"
    GEOMETRY_REFERENCE = "GEOMETRY_REFERENCE"
    PHOTO_REFERENCE = "PHOTO_REFERENCE"


class ClothingLayerRole(str, Enum):
    """Hierarchical clothing / armor layering order."""

    BASE_BODY = "base_body"
    INNER_LAYER = "inner_layer"
    MID_LAYER = "mid_layer"
    OUTER_ARMOR = "outer_armor"
    ACCESSORY = "accessory"


class ClothingLayerSpec(BaseModel):
    """Specification for a single clothing or soft-goods layer."""

    layer_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    role: ClothingLayerRole
    layer_order: int = Field(..., ge=0, le=20)
    coverage_regions: list[str] = Field(default_factory=list)
    material_type: str = Field(default="fabric")
    primary_color_hex: str = Field(default="#3A4556", pattern=r"^#[0-9A-Fa-f]{6}$")
    secondary_color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    thickness_mm: float = Field(default=3.0, gt=0.0)
    detachable: bool = True
    physics_candidate: bool = False
    notes: str = ""


class ArmorPieceSpec(BaseModel):
    """Specification for rigid or semi-rigid armor components."""

    piece_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    mount_region: str = Field(..., min_length=1)
    material_type: str = Field(default="composite_alloy")
    color_hex: str = Field(default="#6C7A89", pattern=r"^#[0-9A-Fa-f]{6}$")
    accent_color_hex: str = Field(default="#D4A438", pattern=r"^#[0-9A-Fa-f]{6}$")
    symmetry: bool = True
    coverage_fraction: float = Field(default=0.5, ge=0.0, le=1.0)
    notes: str = ""


class WeaponSpec(BaseModel):
    """Specification for handheld or mounted character weaponry/props."""

    weapon_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    weapon_class: str = Field(..., min_length=1)
    length_m: float = Field(default=0.9, gt=0.0, le=5.0)
    handedness: str = Field(default="two_handed")
    holster_socket: str = Field(default="back_mount")
    primary_color_hex: str = Field(default="#2B303A", pattern=r"^#[0-9A-Fa-f]{6}$")
    accent_color_hex: str = Field(default="#4CE0D2", pattern=r"^#[0-9A-Fa-f]{6}$")
    notes: str = ""


class ActionPoseFrame(BaseModel):
    """Single key pose entry inside an action reference sheet."""

    pose_name: str = Field(..., min_length=1)
    phase: str = Field(default="apex")
    silhouette_focus: str = ""
    weapon_drawn: bool = False


class ActionReferenceSheetSpec(BaseModel):
    """Specification for an action/motion reference sheet."""

    sheet_id: str = Field(..., min_length=1)
    action_name: str = Field(..., min_length=1)
    poses: list[ActionPoseFrame] = Field(default_factory=list)
    camera_angles: list[str] = Field(default_factory=lambda: ["front_three_quarter", "side"])
    notes: str = ""


class ColorPaletteSpec(BaseModel):
    """Normalized character color palette used across design and QA."""

    primary_hex: str = Field(default="#2F3E52", pattern=r"^#[0-9A-Fa-f]{6}$")
    secondary_hex: str = Field(default="#6E7B8B", pattern=r"^#[0-9A-Fa-f]{6}$")
    accent_hex: str = Field(default="#E09F3E", pattern=r"^#[0-9A-Fa-f]{6}$")
    skin_hex: str = Field(default="#D8B49A", pattern=r"^#[0-9A-Fa-f]{6}$")
    hair_hex: str = Field(default="#2A2421", pattern=r"^#[0-9A-Fa-f]{6}$")


class CharacterDesignSpec(BaseModel):
    """Complete pre-production character design specification."""

    character_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    genre: CharacterGenre
    pose: ReferencePose = ReferencePose.A_POSE
    target_height_m: float = Field(default=1.75, ge=0.4, le=5.0)
    head_to_body_ratio: float = Field(default=7.5, ge=4.0, le=10.0)
    shoulder_width_ratio: float = Field(default=0.25, ge=0.14, le=0.45)
    body_archetype: str = Field(default="athletic_humanoid")
    style_notes: str = ""
    palette: ColorPaletteSpec = Field(default_factory=ColorPaletteSpec)
    views: list[TurnaroundView] = Field(default_factory=lambda: list(ALL_TURNAROUND_VIEWS))
    clothing_layers: list[ClothingLayerSpec] = Field(default_factory=list)
    armor_pieces: list[ArmorPieceSpec] = Field(default_factory=list)
    weapons: list[WeaponSpec] = Field(default_factory=list)
    action_sheets: list[ActionReferenceSheetSpec] = Field(default_factory=list)

    @field_validator("pose", mode="before")
    @classmethod
    def _normalize_pose(cls, value: Any) -> Any:
        if isinstance(value, str):
            normalized = value.strip().lower().replace("_", "-")
            if normalized in {"t-pose", "tpose"}:
                return ReferencePose.T_POSE
            if normalized in {"a-pose", "apose"}:
                return ReferencePose.A_POSE
        return value

    @field_validator("views")
    @classmethod
    def _dedup_views(cls, views: list[TurnaroundView]) -> list[TurnaroundView]:
        seen: list[TurnaroundView] = []
        for view in views:
            if view not in seen:
                seen.append(view)
        if not seen:
            raise ValueError("views must include at least one TurnaroundView")
        return seen


class ReferenceAssetRecord(BaseModel):
    """Tracked reference asset with explicit provenance and ground-truth guardrails."""

    asset_id: str = Field(..., min_length=1)
    asset_type: ReferenceAssetType
    source_kind: str = Field(..., min_length=1)
    file_path: Path
    sha256: str = Field(..., min_length=64, max_length=64)
    width: int = Field(..., gt=0)
    height: int = Field(..., gt=0)
    view: TurnaroundView | None = None
    pose: ReferencePose | None = None
    is_photogrammetric_ground_truth: bool = False
    can_drive_geometry_metrics: bool = False
    notes: str = ""
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _enforce_concept_constraints(self) -> "ReferenceAssetRecord":
        if self.asset_type == ReferenceAssetType.CONCEPT_REFERENCE:
            if self.is_photogrammetric_ground_truth:
                raise ValueError(
                    "CONCEPT_REFERENCE cannot have is_photogrammetric_ground_truth=True"
                )
            if self.can_drive_geometry_metrics:
                raise ValueError(
                    "CONCEPT_REFERENCE cannot have can_drive_geometry_metrics=True"
                )
        return self


class PromptViewEntry(BaseModel):
    """Offline prompt specification for a single view or sheet."""

    key: str
    positive_prompt: str
    negative_prompt: str
    aspect_ratio: str = "2:3"
    camera_notes: str = ""


class PromptPack(BaseModel):
    """Offline multi-view & asset breakdown prompt pack for external image tools."""

    character_id: str
    genre: CharacterGenre
    pose: ReferencePose
    master_turnaround_prompt: str
    master_negative_prompt: str
    view_prompts: dict[str, PromptViewEntry] = Field(default_factory=dict)
    layered_gear_prompt: str
    action_sheet_prompts: dict[str, PromptViewEntry] = Field(default_factory=dict)
    paid_api_used: bool = False
    generated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class SyntheticTurnaroundResult(BaseModel):
    """Output bundle from offline synthetic turnaround sheet generation."""

    character_id: str
    output_dir: Path
    view_paths: dict[TurnaroundView, Path]
    composite_sheet_path: Path
    action_sheet_path: Path | None = None
    prompt_pack_path: Path
    asset_records: list[ReferenceAssetRecord] = Field(default_factory=list)


class ConsistencyStatus(str, Enum):
    """Verdict status for cross-view turnaround consistency."""

    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class ViewSilhouetteStats(BaseModel):
    """Quantitative OpenCV/NumPy silhouette and color metrics for a single view."""

    view: str
    image_width: int
    image_height: int
    foreground_occupancy: float = Field(..., ge=0.0, le=1.0)
    norm_y_top: float = Field(..., ge=0.0, le=1.0)
    norm_y_bottom: float = Field(..., ge=0.0, le=1.0)
    norm_height: float = Field(..., ge=0.0, le=1.0)
    norm_width: float = Field(..., ge=0.0, le=1.0)
    aspect_ratio: float = Field(..., ge=0.0)
    y_center_of_mass: float = Field(..., ge=0.0, le=1.0)
    head_height_ratio: float = Field(..., ge=0.0, le=1.0)
    head_pixel_fraction: float = Field(..., ge=0.0, le=1.0)
    torso_pixel_fraction: float = Field(..., ge=0.0, le=1.0)
    lower_pixel_fraction: float = Field(..., ge=0.0, le=1.0)
    mean_lab: tuple[float, float, float]
    dominant_rgb: list[tuple[int, int, int]] = Field(default_factory=list)


class ViewPairComparison(BaseModel):
    """Pairwise comparison metrics between two turnaround views."""

    view_a: str
    view_b: str
    top_delta: float
    bottom_delta: float
    height_delta: float
    y_com_delta: float
    head_ratio_delta: float
    band_l1_delta: float
    occupancy_ratio: float
    color_similarity: float = Field(..., ge=0.0, le=1.0)


class ConsistencyThresholds(BaseModel):
    """Configurable thresholds for cross-view turnaround consistency checks."""

    min_foreground_occupancy: float = 0.03
    max_foreground_occupancy: float = 0.85
    warn_top_delta: float = 0.035
    fail_top_delta: float = 0.075
    warn_bottom_delta: float = 0.035
    fail_bottom_delta: float = 0.075
    warn_height_delta: float = 0.045
    fail_height_delta: float = 0.095
    warn_y_com_delta: float = 0.04
    fail_y_com_delta: float = 0.09
    warn_head_ratio_delta: float = 0.045
    fail_head_ratio_delta: float = 0.09
    warn_front_back_band_delta: float = 0.08
    fail_front_back_band_delta: float = 0.18
    min_front_back_occupancy_ratio: float = 0.72
    min_side_to_front_occupancy_ratio: float = 0.30
    max_side_to_front_occupancy_ratio: float = 1.15
    warn_color_similarity: float = 0.72
    fail_color_similarity: float = 0.50


class ConsistencyReport(BaseModel):
    """Quantitative cross-view turnaround consistency QA report."""

    status: ConsistencyStatus
    passed: bool
    overall_score: float = Field(..., ge=0.0, le=1.0)
    vertical_height_alignment_score: float = Field(..., ge=0.0, le=1.0)
    proportion_consistency_score: float = Field(..., ge=0.0, le=1.0)
    foreground_occupancy_score: float = Field(..., ge=0.0, le=1.0)
    color_palette_coherence_score: float = Field(..., ge=0.0, le=1.0)
    max_top_delta: float
    max_bottom_delta: float
    max_height_delta: float
    max_head_ratio_delta: float
    max_y_com_delta: float
    front_back_band_delta: float
    front_back_occupancy_ratio: float
    side_to_front_occupancy_ratio: float
    min_pair_color_similarity: float
    per_view_stats: dict[str, ViewSilhouetteStats]
    pairwise_comparisons: list[ViewPairComparison]
    warnings: list[str] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)
