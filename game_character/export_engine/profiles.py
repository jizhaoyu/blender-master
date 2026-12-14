"""Target game engine export profiles (UE5, Unity, USD) and metadata builders.

Operator keyword arguments are pinned against live Blender 5.3.1 RNA schemas.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Sequence

EngineTarget = Literal["UE5", "Unity"]
ExportFormat = Literal["fbx", "glb", "usdc", "usd", "blend"]

UNITY_HUMANOID_BONE_MAP: dict[str, tuple[str, ...]] = {
    "Hips": ("pelvis", "hips", "DEF-spine"),
    "Spine": ("spine_01", "spine", "DEF-spine.001"),
    "Chest": ("spine_02", "spine1", "chest", "DEF-spine.002"),
    "UpperChest": ("spine_03", "spine2", "upper_chest", "DEF-spine.003"),
    "Neck": ("neck_01", "neck", "DEF-spine.004"),
    "Head": ("head", "DEF-spine.006"),
    "LeftShoulder": ("clavicle_l", "shoulder_l", "DEF-shoulder.L"),
    "LeftUpperArm": ("upperarm_l", "upper_arm_l", "DEF-upper_arm.L"),
    "LeftLowerArm": ("lowerarm_l", "forearm_l", "DEF-forearm.L"),
    "LeftHand": ("hand_l", "DEF-hand.L"),
    "RightShoulder": ("clavicle_r", "shoulder_r", "DEF-shoulder.R"),
    "RightUpperArm": ("upperarm_r", "upper_arm_r", "DEF-upper_arm.R"),
    "RightLowerArm": ("lowerarm_r", "forearm_r", "DEF-forearm.R"),
    "RightHand": ("hand_r", "DEF-hand.R"),
    "LeftUpperLeg": ("thigh_l", "upper_leg_l", "DEF-thigh.L"),
    "LeftLowerLeg": ("calf_l", "lower_leg_l", "shin_l", "DEF-shin.L"),
    "LeftFoot": ("foot_l", "DEF-foot.L"),
    "LeftToes": ("ball_l", "toe_l", "DEF-toe.L"),
    "RightUpperLeg": ("thigh_r", "upper_leg_r", "DEF-thigh.R"),
    "RightLowerLeg": ("calf_r", "lower_leg_r", "shin_r", "DEF-shin.R"),
    "RightFoot": ("foot_r", "DEF-foot.R"),
    "RightToes": ("ball_r", "toe_r", "DEF-toe.R"),
}

UE5_MANNEQUIN_BONES: tuple[str, ...] = (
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


@dataclass(frozen=True)
class EngineProfile:
    """Export configuration profile for a target game engine."""

    engine: EngineTarget
    fbx_kwargs: dict[str, Any] = field(default_factory=dict)
    glb_kwargs: dict[str, Any] = field(default_factory=dict)
    usd_kwargs: dict[str, Any] = field(default_factory=dict)
    root_motion_bone: str = "root"
    enable_root_motion: bool = True
    max_bone_influences: int = 4
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize profile to a JSON-compatible dictionary."""
        data = asdict(self)
        if "object_types" in data["fbx_kwargs"]:
            data["fbx_kwargs"]["object_types"] = sorted(data["fbx_kwargs"]["object_types"])
        return data


def get_ue5_profile(*, enable_root_motion: bool = True) -> EngineProfile:
    """Return Unreal Engine 5 export profile verified against Blender 5.3.1 operators."""
    return EngineProfile(
        engine="UE5",
        fbx_kwargs={
            "use_selection": True,
            "global_scale": 1.0,
            "apply_unit_scale": True,
            "apply_scale_options": "FBX_SCALE_NONE",
            "use_space_transform": True,
            "bake_space_transform": False,
            "object_types": {"ARMATURE", "MESH"},
            "use_mesh_modifiers": False,
            "mesh_smooth_type": "FACE",
            "use_tspace": True,
            "use_triangles": False,
            "add_leaf_bones": False,
            "primary_bone_axis": "Y",
            "secondary_bone_axis": "X",
            "use_armature_deform_only": True,
            "armature_nodetype": "NULL",
            "bake_anim": True,
            "bake_anim_use_all_bones": True,
            "bake_anim_use_nla_strips": True,
            "bake_anim_use_all_actions": True,
            "bake_anim_force_startend_keying": True,
            "bake_anim_step": 1.0,
            "bake_anim_simplify_factor": 0.0,
            "path_mode": "COPY",
            "embed_textures": True,
            "axis_forward": "-Z",
            "axis_up": "Y",
        },
        glb_kwargs={
            "export_format": "GLB",
            "use_selection": True,
            "export_yup": True,
            "export_apply": False,
            "export_animations": True,
            "export_animation_mode": "ACTIONS",
            "export_def_bones": True,
            "export_leaf_bone": False,
            "export_skins": True,
            "export_influence_nb": 4,
            "export_all_influences": False,
            "export_morph": True,
            "export_morph_normal": True,
            "export_morph_animation": True,
            "export_materials": "EXPORT",
            "export_tangents": True,
        },
        usd_kwargs={
            "selected_objects_only": True,
            "export_animation": True,
            "export_hair": False,
            "export_uvmaps": True,
            "export_normals": True,
            "export_materials": True,
            "export_armatures": True,
            "only_deform_bones": True,
            "export_shapekeys": True,
            "generate_preview_surface": True,
            "convert_scene_units": "METERS",
            "meters_per_unit": 1.0,
            "root_prim_path": "/Character",
        },
        root_motion_bone="root",
        enable_root_motion=enable_root_motion,
        notes="UE5 SkeletalMesh/Skeleton/MorphTargets/LODs/RootMotion/PhysicsAsset profile",
    )


def get_unity_profile(*, enable_root_motion: bool = True) -> EngineProfile:
    """Return Unity Humanoid export profile verified against Blender 5.3.1 operators."""
    return EngineProfile(
        engine="Unity",
        fbx_kwargs={
            "use_selection": True,
            "global_scale": 1.0,
            "apply_unit_scale": True,
            "apply_scale_options": "FBX_SCALE_NONE",
            "use_space_transform": True,
            "bake_space_transform": False,
            "object_types": {"ARMATURE", "MESH"},
            "use_mesh_modifiers": False,
            "mesh_smooth_type": "FACE",
            "use_tspace": True,
            "use_triangles": False,
            "add_leaf_bones": False,
            "primary_bone_axis": "Y",
            "secondary_bone_axis": "X",
            "use_armature_deform_only": True,
            "armature_nodetype": "NULL",
            "bake_anim": True,
            "bake_anim_use_all_bones": True,
            "bake_anim_use_nla_strips": True,
            "bake_anim_use_all_actions": True,
            "bake_anim_force_startend_keying": True,
            "bake_anim_step": 1.0,
            "bake_anim_simplify_factor": 0.0,
            "path_mode": "COPY",
            "embed_textures": True,
            "axis_forward": "-Z",
            "axis_up": "Y",
        },
        glb_kwargs={
            "export_format": "GLB",
            "use_selection": True,
            "export_yup": True,
            "export_apply": False,
            "export_animations": True,
            "export_animation_mode": "ACTIONS",
            "export_def_bones": True,
            "export_leaf_bone": False,
            "export_skins": True,
            "export_influence_nb": 4,
            "export_all_influences": False,
            "export_morph": True,
            "export_morph_normal": True,
            "export_morph_animation": True,
            "export_materials": "EXPORT",
            "export_tangents": True,
        },
        usd_kwargs={
            "selected_objects_only": True,
            "export_animation": True,
            "export_hair": False,
            "export_uvmaps": True,
            "export_normals": True,
            "export_materials": True,
            "export_armatures": True,
            "only_deform_bones": True,
            "export_shapekeys": True,
            "generate_preview_surface": True,
            "convert_scene_units": "METERS",
            "meters_per_unit": 1.0,
            "root_prim_path": "/Character",
        },
        root_motion_bone="root",
        enable_root_motion=enable_root_motion,
        notes="Unity Humanoid Avatar / AnimationClips / BlendShapes / PBR / LODs profile",
    )


def get_engine_profile(engine: EngineTarget, *, enable_root_motion: bool = True) -> EngineProfile:
    """Resolve an EngineProfile by engine identifier."""
    if engine == "UE5":
        return get_ue5_profile(enable_root_motion=enable_root_motion)
    if engine == "Unity":
        return get_unity_profile(enable_root_motion=enable_root_motion)
    raise ValueError(f"Unsupported engine profile: {engine!r}")


def resolve_unity_humanoid_avatar_map(bone_names: Sequence[str]) -> dict[str, Any]:
    """Map exported armature bones to Unity Humanoid Avatar slots."""
    lower_lookup = {name.lower(): name for name in bone_names}
    mapping: dict[str, str] = {}
    missing_required: list[str] = []
    required_slots = {
        "Hips",
        "Spine",
        "Head",
        "LeftUpperArm",
        "LeftLowerArm",
        "LeftHand",
        "RightUpperArm",
        "RightLowerArm",
        "RightHand",
        "LeftUpperLeg",
        "LeftLowerLeg",
        "LeftFoot",
        "RightUpperLeg",
        "RightLowerLeg",
        "RightFoot",
    }

    for unity_slot, candidates in UNITY_HUMANOID_BONE_MAP.items():
        matched = None
        for cand in candidates:
            if cand in bone_names:
                matched = cand
                break
            hit = lower_lookup.get(cand.lower())
            if hit:
                matched = hit
                break
        if matched is not None:
            mapping[unity_slot] = matched
        elif unity_slot in required_slots:
            missing_required.append(unity_slot)

    return {
        "avatar_type": "Humanoid",
        "human_description": mapping,
        "mapped_count": len(mapping),
        "missing_required_slots": missing_required,
        "is_valid_humanoid": len(missing_required) == 0,
    }


def build_ue5_export_manifest(
    source_summary: dict[str, Any],
    exported_files: dict[str, str],
    *,
    ragdoll_spec: dict[str, Any] | None = None,
    enable_root_motion: bool = True,
) -> dict[str, Any]:
    """Construct Unreal Engine 5 import checklist and asset manifest."""
    bones = source_summary.get("deform_bones", [])
    matched_ue_bones = [b for b in UE5_MANNEQUIN_BONES if b in bones]
    return {
        "engine": "UE5",
        "exported_files": exported_files,
        "skeletal_mesh": {
            "primary_meshes": source_summary.get("mesh_names", []),
            "lod_objects": source_summary.get("lod_objects", []),
            "morph_targets": source_summary.get("shape_keys", []),
            "materials": source_summary.get("materials", []),
            "max_skin_influences": 4,
        },
        "skeleton": {
            "armature_name": source_summary.get("armature_name"),
            "deform_bone_count": len(bones),
            "deform_bones": bones,
            "ue5_mannequin_compatible_bones": matched_ue_bones,
        },
        "animations": {
            "clips": source_summary.get("actions", []),
            "root_motion": {
                "enabled": enable_root_motion,
                "root_bone": "root" if "root" in bones else (bones[0] if bones else None),
            },
        },
        "physics_asset_spec": ragdoll_spec,
        "ue5_fbx_import_settings": {
            "import_skeletal_mesh": True,
            "import_morph_targets": True,
            "import_mesh_lods": len(source_summary.get("lod_objects", [])) > 1,
            "import_animations": len(source_summary.get("actions", [])) > 0,
            "use_t0_as_ref_pose": True,
            "normal_import_method": "ImportNormalsAndTangents",
        },
    }


def build_unity_export_manifest(
    source_summary: dict[str, Any],
    exported_files: dict[str, str],
    *,
    avatar_map: dict[str, Any],
    ragdoll_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct Unity Humanoid import checklist and asset manifest."""
    return {
        "engine": "Unity",
        "exported_files": exported_files,
        "humanoid_avatar": avatar_map,
        "animation_clips": source_summary.get("actions", []),
        "blendshapes": source_summary.get("shape_keys", []),
        "pbr_materials": source_summary.get("materials", []),
        "lods": source_summary.get("lod_objects", []),
        "ragdoll_spec": ragdoll_spec,
        "unity_model_importer_settings": {
            "animation_type": "Humanoid" if avatar_map.get("is_valid_humanoid") else "Generic",
            "import_blend_shapes": True,
            "import_visibility": True,
            "import_cameras": False,
            "import_lights": False,
            "material_import_mode": "ImportViaMaterialDescription",
            "skin_weights": "Standard4Bones",
        },
    }
