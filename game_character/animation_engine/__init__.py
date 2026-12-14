"""Animation & Rigging engine for game-ready humanoid characters in Blender 5.3.1."""

from __future__ import annotations

from .action_spec import (
    DEFAULT_ACTION_SPECS,
    DEFAULT_FACIAL_CLIP_CURVES,
    REQUIRED_FACIAL_SHAPE_KEYS,
    REQUIRED_GAME_ACTIONS,
    ActionSpec,
    AnimationQAReport,
    BlendshapeAuditReport,
    BoneKeyframe,
    build_state_machine_spec,
    export_state_machine_json,
    get_action_spec,
    get_all_action_specs,
)
from .pipeline import (
    RigAndAnimationConfig,
    RigAndAnimationResult,
    run_rig_and_animation_pipeline,
    summarize_pipeline_result,
)
from .skeleton_spec import (
    STANDARD_HEIGHT_M,
    BoneSpec,
    RigAuditReport,
    build_humanoid_skeleton_spec,
    build_retarget_mapping_bundle,
    export_retarget_mapping_json,
    get_required_deform_bone_names,
    get_rigify_def_to_game_mapping,
    get_symmetry_pairs,
    get_ue5_mannequin_mapping,
    get_unity_humanoid_mapping,
)

__all__ = [
    "DEFAULT_ACTION_SPECS",
    "DEFAULT_FACIAL_CLIP_CURVES",
    "REQUIRED_FACIAL_SHAPE_KEYS",
    "REQUIRED_GAME_ACTIONS",
    "STANDARD_HEIGHT_M",
    "ActionSpec",
    "AnimationQAReport",
    "BlendshapeAuditReport",
    "BoneKeyframe",
    "BoneSpec",
    "RigAndAnimationConfig",
    "RigAndAnimationResult",
    "RigAuditReport",
    "build_humanoid_skeleton_spec",
    "build_retarget_mapping_bundle",
    "build_state_machine_spec",
    "export_retarget_mapping_json",
    "export_state_machine_json",
    "get_action_spec",
    "get_all_action_specs",
    "get_required_deform_bone_names",
    "get_rigify_def_to_game_mapping",
    "get_symmetry_pairs",
    "get_ue5_mannequin_mapping",
    "get_unity_humanoid_mapping",
    "run_rig_and_animation_pipeline",
    "summarize_pipeline_result",
]
