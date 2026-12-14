"""Procedural anatomical character modeling engine (Blender 5.3.1)."""

from .pipeline import BLENDER_CHARACTER_GEN_SCRIPT, ModelingPipelineResult, run_modeling_pipeline
from .presets import (
    COLLECTION_NAMES,
    DEFAULT_CLOTHING_PARTS,
    TURNAROUND_VIEWS,
    BuildPresetName,
    CharacterModelingSpec,
    HairMode,
    PoseName,
    StylePresetName,
    get_modeling_preset,
)

__all__ = [
    "BLENDER_CHARACTER_GEN_SCRIPT",
    "COLLECTION_NAMES",
    "DEFAULT_CLOTHING_PARTS",
    "TURNAROUND_VIEWS",
    "BuildPresetName",
    "CharacterModelingSpec",
    "HairMode",
    "ModelingPipelineResult",
    "PoseName",
    "StylePresetName",
    "get_modeling_preset",
    "run_modeling_pipeline",
]
