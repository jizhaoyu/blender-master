"""Parametric character proportion presets and modeling configuration schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

BuildPresetName = Literal["athletic", "slim", "heavy", "heroic", "stylized"]
StylePresetName = Literal["realistic", "stylized", "anime", "sci_fi", "fantasy"]
PoseName = Literal["A_POSE", "T_POSE"]
HairMode = Literal["both", "curves", "cards"]

COLLECTION_NAMES: tuple[str, ...] = (
    "01_Body",
    "02_Head_Face",
    "03_Clothing",
    "04_Hair",
    "05_Cameras_Studio",
)

TURNAROUND_VIEWS: tuple[str, ...] = (
    "front",
    "side",
    "back",
    "oblique",
    "face_closeup",
)

DEFAULT_CLOTHING_PARTS: tuple[str, ...] = (
    "bodysuit",
    "jacket",
    "armor_plates",
    "boots",
    "gloves",
    "belt",
)


class CharacterModelingSpec(BaseModel):
    """Complete parametric specification for headless Blender character generation."""

    character_id: str = Field(default="hero_01", min_length=1, max_length=64)
    height: float = Field(default=1.75, ge=1.10, le=2.60)
    build: BuildPresetName = "athletic"
    style: StylePresetName = "sci_fi"
    pose: PoseName = "A_POSE"

    # Anatomical ratios relative to total height (unless noted)
    head_ratio: float = Field(default=0.135, ge=0.10, le=0.22)
    shoulder_width_ratio: float = Field(default=0.255, ge=0.18, le=0.38)
    chest_depth_ratio: float = Field(default=0.135, ge=0.09, le=0.22)
    waist_width_ratio: float = Field(default=0.165, ge=0.11, le=0.28)
    hip_width_ratio: float = Field(default=0.195, ge=0.14, le=0.30)
    arm_length_ratio: float = Field(default=0.345, ge=0.26, le=0.44)
    leg_length_ratio: float = Field(default=0.495, ge=0.40, le=0.58)
    muscle_definition: float = Field(default=0.65, ge=0.0, le=1.0)

    # Hair & clothing controls
    hair_mode: HairMode = "both"
    hair_strand_count: int = Field(default=64, ge=8, le=2048)
    hair_card_count: int = Field(default=28, ge=4, le=512)
    include_clothing: bool = True
    clothing_parts: list[str] = Field(default_factory=lambda: list(DEFAULT_CLOTHING_PARTS))

    # Mesh & render controls
    subdivision_preview: int = Field(default=0, ge=0, le=2)
    render_turnaround: bool = True
    render_resolution: tuple[int, int] = (512, 512)
    render_views: list[str] = Field(default_factory=lambda: list(TURNAROUND_VIEWS))

    @field_validator("clothing_parts")
    @classmethod
    def _validate_clothing_parts(cls, value: list[str]) -> list[str]:
        allowed = set(DEFAULT_CLOTHING_PARTS)
        unknown = [item for item in value if item not in allowed]
        if unknown:
            raise ValueError(f"Unknown clothing parts: {unknown}. Allowed: {sorted(allowed)}")
        return value

    @field_validator("render_views")
    @classmethod
    def _validate_render_views(cls, value: list[str]) -> list[str]:
        allowed = set(TURNAROUND_VIEWS)
        unknown = [item for item in value if item not in allowed]
        if unknown:
            raise ValueError(f"Unknown render views: {unknown}. Allowed: {sorted(allowed)}")
        return value

    @field_validator("render_resolution")
    @classmethod
    def _validate_resolution(cls, value: tuple[int, int]) -> tuple[int, int]:
        w, h = value
        if w < 64 or h < 64 or w > 4096 or h > 4096:
            raise ValueError(f"render_resolution out of bounds [64, 4096]: {value}")
        return (int(w), int(h))


_BUILD_PRESETS: dict[BuildPresetName, dict[str, float]] = {
    "athletic": {
        "height": 1.78,
        "head_ratio": 0.135,
        "shoulder_width_ratio": 0.260,
        "chest_depth_ratio": 0.138,
        "waist_width_ratio": 0.165,
        "hip_width_ratio": 0.195,
        "arm_length_ratio": 0.345,
        "leg_length_ratio": 0.495,
        "muscle_definition": 0.70,
    },
    "slim": {
        "height": 1.72,
        "head_ratio": 0.138,
        "shoulder_width_ratio": 0.225,
        "chest_depth_ratio": 0.115,
        "waist_width_ratio": 0.140,
        "hip_width_ratio": 0.185,
        "arm_length_ratio": 0.348,
        "leg_length_ratio": 0.505,
        "muscle_definition": 0.35,
    },
    "heavy": {
        "height": 1.82,
        "head_ratio": 0.132,
        "shoulder_width_ratio": 0.295,
        "chest_depth_ratio": 0.175,
        "waist_width_ratio": 0.225,
        "hip_width_ratio": 0.235,
        "arm_length_ratio": 0.340,
        "leg_length_ratio": 0.480,
        "muscle_definition": 0.55,
    },
    "heroic": {
        "height": 1.88,
        "head_ratio": 0.125,
        "shoulder_width_ratio": 0.295,
        "chest_depth_ratio": 0.155,
        "waist_width_ratio": 0.170,
        "hip_width_ratio": 0.200,
        "arm_length_ratio": 0.352,
        "leg_length_ratio": 0.505,
        "muscle_definition": 0.90,
    },
    "stylized": {
        "height": 1.65,
        "head_ratio": 0.155,
        "shoulder_width_ratio": 0.240,
        "chest_depth_ratio": 0.128,
        "waist_width_ratio": 0.145,
        "hip_width_ratio": 0.195,
        "arm_length_ratio": 0.340,
        "leg_length_ratio": 0.495,
        "muscle_definition": 0.45,
    },
}


def get_modeling_preset(
    build: BuildPresetName = "athletic",
    *,
    character_id: str = "hero_01",
    style: StylePresetName = "sci_fi",
    pose: PoseName = "A_POSE",
    hair_mode: HairMode = "both",
    quality_tier: str = "AA",
    overrides: dict[str, object] | None = None,
) -> CharacterModelingSpec:
    """Build a calibrated CharacterModelingSpec from a build preset and budget tier."""
    if build not in _BUILD_PRESETS:
        raise ValueError(f"Unknown build preset: {build!r}. Expected one of {sorted(_BUILD_PRESETS)}")

    tier_hair_budget = {
        "Mobile": (24, 16),
        "Indie": (48, 24),
        "AA": (80, 32),
        "AAA": (128, 48),
    }
    strand_count, card_count = tier_hair_budget.get(quality_tier, (64, 28))

    payload: dict[str, object] = dict(_BUILD_PRESETS[build])
    payload.update(
        {
            "character_id": character_id,
            "build": build,
            "style": style,
            "pose": pose,
            "hair_mode": hair_mode,
            "hair_strand_count": strand_count,
            "hair_card_count": card_count,
        }
    )
    if overrides:
        payload.update(overrides)
    return CharacterModelingSpec(**payload)
