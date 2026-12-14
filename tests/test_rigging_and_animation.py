"""Unit and real Blender 5.3.1 integration tests for `game_character.animation_engine`."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image
import pytest

from game_character.animation_engine import (
    REQUIRED_FACIAL_SHAPE_KEYS,
    REQUIRED_GAME_ACTIONS,
    RigAndAnimationConfig,
    build_humanoid_skeleton_spec,
    build_retarget_mapping_bundle,
    build_state_machine_spec,
    export_retarget_mapping_json,
    export_state_machine_json,
    get_action_spec,
    get_all_action_specs,
    get_required_deform_bone_names,
    get_symmetry_pairs,
    get_ue5_mannequin_mapping,
    get_unity_humanoid_mapping,
    run_rig_and_animation_pipeline,
)
from game_character.core import REPO_ROOT, BlenderRunner


def test_skeleton_spec_hierarchy_symmetry_and_retarget_maps(tmp_path: Path) -> None:
    """Verify UE5/Unity retarget maps, hierarchy validity, symmetry pairs, and JSON export."""
    specs = build_humanoid_skeleton_spec(height_m=1.80, include_fingers=True, include_ik_controls=True)
    by_name = {b.name: b for b in specs}

    for bone in specs:
        if bone.parent is not None:
            assert bone.parent in by_name, f"Missing parent {bone.parent} for {bone.name}"

    required_core = (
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
        "thigh_l",
        "calf_l",
        "foot_l",
        "ball_l",
        "ik_hand_l",
        "pole_hand_l",
        "ik_foot_l",
        "pole_foot_l",
    )
    for name in required_core:
        assert name in by_name

    # Head tail should reflect requested 1.80 m height scaling
    assert pytest.approx(by_name["head"].tail[2], abs=1e-4) == 1.80

    # Left/right bone symmetry across X=0
    pairs = get_symmetry_pairs(specs)
    assert len(pairs) >= 23
    for left_name, right_name in pairs:
        bl = by_name[left_name]
        br = by_name[right_name]
        assert pytest.approx(bl.head[0], abs=1e-6) == -br.head[0]
        assert pytest.approx(bl.head[1], abs=1e-6) == br.head[1]
        assert pytest.approx(bl.head[2], abs=1e-6) == br.head[2]

    ue5_map = get_ue5_mannequin_mapping(include_fingers=True)
    unity_map = get_unity_humanoid_mapping(include_fingers=True)
    deform_names = get_required_deform_bone_names(include_fingers=True)
    for bname in deform_names:
        assert bname in ue5_map
        assert bname in unity_map

    bundle = build_retarget_mapping_bundle(include_fingers=True)
    assert bundle["ue5_mannequin_map"]["pelvis"] == "pelvis"
    assert bundle["unity_humanoid_map"]["pelvis"] == "Hips"
    assert bundle["unity_humanoid_map"]["foot_l"] == "LeftFoot"

    out_json = export_retarget_mapping_json(tmp_path / "retarget.json")
    assert out_json.is_file()
    parsed = json.loads(out_json.read_text(encoding="utf-8"))
    assert parsed["bone_count_total"] == len(specs)


def test_action_specs_state_machine_and_facial_constants(tmp_path: Path) -> None:
    """Verify all 14 actions, cyclic endpoint continuity, state machine, and 14 shape keys."""
    assert len(REQUIRED_GAME_ACTIONS) == 14
    specs = get_all_action_specs()
    assert [s.name for s in specs] == list(REQUIRED_GAME_ACTIONS)

    for spec in specs:
        assert spec.frame_end > spec.frame_start
        assert len(spec.bone_tracks) >= 4
        if spec.cyclic:
            for bone_name, track in spec.bone_tracks.items():
                assert track[0].phase_t == 0.0
                assert track[-1].phase_t == 1.0
                assert track[0].rotation_deg == track[-1].rotation_deg, (
                    f"{spec.name}.{bone_name} rotation endpoint mismatch"
                )
                assert track[0].location_m == track[-1].location_m, (
                    f"{spec.name}.{bone_name} location endpoint mismatch"
                )

    sm = build_state_machine_spec(specs)
    assert sm["state_count"] == 14
    assert sm["entry_state"] == "Idle"
    assert "Death" in sm["terminal_states"]
    assert sm["transition_count"] > 20

    sm_path = export_state_machine_json(tmp_path / "sm.json")
    assert sm_path.is_file()
    sm_loaded = json.loads(sm_path.read_text(encoding="utf-8"))
    assert set(sm_loaded["states"].keys()) == set(REQUIRED_GAME_ACTIONS)
    assert len(REQUIRED_FACIAL_SHAPE_KEYS) == 14
    assert REQUIRED_FACIAL_SHAPE_KEYS[0] == "Basis"
    assert get_action_spec("Walk").supports_root_motion is True


def test_blender_full_rig_all_14_actions_and_facial_blendshapes(
    runner: BlenderRunner, tmp_path: Path
) -> None:
    """Execute full Blender 5.3.1 rigging, 14-action generation, Blendshapes, previews, and QA."""
    out_dir = tmp_path / "rig_anim_out"
    config = RigAndAnimationConfig(
        output_dir=out_dir,
        character_name="Aegis",
        height_m=1.72,
        include_fingers=True,
        root_motion=True,
        use_rigify_adapter=False,
        actions=REQUIRED_GAME_ACTIONS,
        render_previews=True,
        preview_actions=("Idle", "Walk", "Attack", "Death"),
        ik_influence=0.0,
        verify_inplace_toggle=True,
    )

    result = run_rig_and_animation_pipeline(config, runner=runner, timeout_seconds=240.0)
    assert result.runner_result is not None
    assert result.runner_result.returncode == 0, result.runner_result.stderr
    assert result.status == "PASS", result.raw_report
    assert result.passed is True
    assert result.blender_version.startswith("5.")

    # 1. RigAuditReport checks
    rig = result.rig_audit
    assert rig is not None
    assert rig.passed is True
    assert rig.missing_required_bones == []
    assert rig.hierarchy_valid is True
    assert rig.ik_setup_valid is True
    assert rig.total_vertices > 200
    assert rig.unweighted_vertices == 0
    assert rig.max_weights_per_vertex <= 4
    assert rig.non_normalized_vertices == 0
    assert rig.max_symmetry_error_m < 1e-4

    # 2. All 14 actions QA + cyclic loop + root motion toggle
    by_action = {rep.action_name: rep for rep in result.animation_reports}
    assert set(by_action.keys()) == set(REQUIRED_GAME_ACTIONS)
    for name in REQUIRED_GAME_ACTIONS:
        rep = by_action[name]
        assert rep.passed is True, f"{name} failed QA: {rep.errors}"
        assert rep.non_nan_transforms is True
        assert rep.valid_frame_range is True
        assert rep.fcurve_count > 0
        if rep.cyclic:
            assert rep.loop_continuity_passed is True
            assert rep.loop_continuity_error <= 1e-3

    # Root motion ON vs OFF comparison on Walk
    walk_rm = by_action["Walk"]
    assert walk_rm.root_motion_enabled is True
    assert walk_rm.root_displacement_norm_m >= 1.0
    assert result.in_place_walk_audit is not None
    assert result.in_place_walk_audit.passed is True
    assert result.in_place_walk_audit.root_motion_enabled is False
    assert result.in_place_walk_audit.root_displacement_norm_m == 0.0

    # Attack & Death have real pose motion
    assert by_action["Attack"].max_pose_motion_rad > 0.4
    assert by_action["Death"].max_pose_motion_rad > 0.8

    # 3. Facial Blendshapes audit
    bs = result.blendshape_audit
    assert bs is not None
    assert bs.passed is True, bs.errors
    assert bs.basis_is_first is True
    assert bs.missing_shape_keys == []
    assert bs.zero_delta_keys == []
    assert bs.non_finite_keys == []
    assert bs.facial_fcurve_count >= 13
    assert set(REQUIRED_FACIAL_SHAPE_KEYS[1:]).issubset(set(bs.animated_shape_keys))

    # 4. Retarget map, State Machine JSON, Preview PNGs, and .blend reopen verification
    assert result.retarget_map_path is not None and result.retarget_map_path.is_file()
    assert result.state_machine_path is not None and result.state_machine_path.is_file()
    for action_key in ("Idle", "Walk", "Attack", "Death"):
        png_path = result.preview_images[action_key]
        assert png_path.is_file()
        with Image.open(png_path) as img:
            assert img.size == (512, 512)
            assert img.mode == "RGBA"
            alpha_extrema = img.getchannel("A").getextrema()
            assert alpha_extrema[1] > 128

    assert result.blend_path is not None and result.blend_path.is_file()
    reopen = runner.reopen_verify_blend(result.blend_path)
    obj_names = set(reopen["objects"])
    assert {"Aegis_Armature", "Aegis_Body", "Aegis_Head"}.issubset(obj_names)


def test_blender_rigify_adapter_ik_solve_and_fallback_weights(
    runner: BlenderRunner, tmp_path: Path
) -> None:
    """Verify Rigify session adapter, IK target solve, and weight fallback on disconnected parts."""
    script_path = tmp_path / "probe_rigify_ik_fallback.py"
    out_json = tmp_path / "probe_result.json"
    script_path.write_text(
        f"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"{REPO_ROOT}")
import bpy
from mathutils import Vector
from game_character.animation_engine.skeleton_spec import build_humanoid_skeleton_spec
from game_character.animation_engine.blender_rig_anim import (
    create_game_armature,
    setup_ik_fk_constraints,
    bind_meshes_with_auto_weights,
    audit_rig,
    build_rigify_game_adapter,
)

# 1. Create disconnected multi-island mesh (bone heat often leaves parts unweighted -> fallback must cover 100%)
bpy.ops.mesh.primitive_cube_add(size=0.25, location=(0.0, 0.0, 1.15))
cube_a = bpy.context.active_object
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.12, location=(0.45, 0.0, 1.37))
sphere_b = bpy.context.active_object
bpy.ops.object.select_all(action='DESELECT')
cube_a.select_set(True)
sphere_b.select_set(True)
bpy.context.view_layer.objects.active = cube_a
bpy.ops.object.join()
disconnected_mesh = bpy.context.active_object
disconnected_mesh.name = "DisconnectedPropMesh"

specs = build_humanoid_skeleton_spec(height_m=1.70, include_fingers=False, include_ik_controls=True)
arm = create_game_armature(specs, name="IK_Test_Armature")
setup_ik_fk_constraints(arm, ik_influence=1.0)
skin_info = bind_meshes_with_auto_weights(arm, [disconnected_mesh])
rig_audit = audit_rig(arm, [disconnected_mesh], specs)

# 2. Verify IK solve actually moves lowerarm_l when ik_hand_l target moves
bpy.context.view_layer.update()
before_tail = (arm.matrix_world @ arm.pose.bones["lowerarm_l"].tail).copy()
arm.pose.bones["ik_hand_l"].location = Vector((0.0, -0.25, -0.20))
bpy.context.view_layer.update()
after_tail = (arm.matrix_world @ arm.pose.bones["lowerarm_l"].tail).copy()
ik_delta_m = float((after_tail - before_tail).length)

# 3. Verify Rigify session adapter builds & maps DEF bones cleanly
rigify_info = build_rigify_game_adapter(height_m=1.70)

payload = {{
    "rig_audit": rig_audit.to_dict(),
    "skin_info": skin_info,
    "ik_delta_m": round(ik_delta_m, 5),
    "rigify_info": rigify_info,
}}
Path(r"{out_json}").write_text(json.dumps(payload, indent=2), encoding="utf-8")
""".strip(),
        encoding="utf-8",
    )

    res = runner.run_blender_script(
        script_path,
        log_path=tmp_path / "probe.log.json",
        timeout_seconds=120.0,
    )
    assert res.returncode == 0, res.stderr
    assert out_json.is_file()
    data = json.loads(out_json.read_text(encoding="utf-8"))

    assert data["rig_audit"]["passed"] is True
    assert data["rig_audit"]["unweighted_vertices"] == 0
    assert data["rig_audit"]["max_weights_per_vertex"] <= 4
    assert data["rig_audit"]["non_normalized_vertices"] == 0
    assert data["ik_delta_m"] > 0.05

    rigify_info = data["rigify_info"]
    assert rigify_info["rigify_enabled_in_session"] is True
    assert rigify_info["rigify_def_bones"] >= 25
    assert rigify_info["mapped_count"] >= 14


def test_blender_source_blend_multi_mesh_rigging_and_blendshapes(
    runner: BlenderRunner, tmp_path: Path
) -> None:
    """Verify `source_blend` rigging + facial Blendshapes on modeling-style Body_Base/Head_Base/Cloth."""
    source_blend = tmp_path / "source_modeling.blend"
    build_script = tmp_path / "build_source_blend.py"
    build_script.write_text(
        f"""
import sys
from pathlib import Path

sys.path.insert(0, r"{REPO_ROOT}")
import bpy
from game_character.animation_engine.blender_rig_anim import build_humanoid_character_meshes

meshes = build_humanoid_character_meshes(character_name="ModelSrc", height_m=1.76)
meshes["body"].name = "Body_Base"
meshes["head"].name = "Head_Base"

# Separate cloth shell around torso (like modeling_engine Cloth_Jacket_Tunic)
bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.165, depth=0.45, location=(0.0, 0.0, 1.18))
cloth = bpy.context.active_object
cloth.name = "Cloth_Jacket_Tunic"

# Ignored helper & high-poly meshes that must NOT be rigged
bpy.ops.mesh.primitive_cube_add(size=0.10, location=(0.0, 0.0, 0.90))
phys = bpy.context.active_object
phys.name = "PHYS_Pelvis"

bpy.ops.mesh.primitive_cube_add(size=0.12, location=(0.0, 0.0, 1.00))
hp = bpy.context.active_object
hp.name = "Character_HighPoly"
hp.hide_viewport = True
hp.hide_render = True

bpy.ops.wm.save_as_mainfile(filepath=r"{source_blend}")
""".strip(),
        encoding="utf-8",
    )
    prep = runner.run_blender_script(build_script, timeout_seconds=60.0)
    assert prep.returncode == 0, prep.stderr
    assert source_blend.is_file()

    out_dir = tmp_path / "rigged_from_source"
    custom_out_blend = out_dir / "custom_rigged_output.blend"
    config = RigAndAnimationConfig(
        output_dir=out_dir,
        character_name="CyberHero",
        source_blend=source_blend,
        output_blend=custom_out_blend,
        actions=("Idle", "Walk", "Attack", "Death"),
        render_previews=True,
        preview_actions=("Walk",),
        root_motion=True,
    )
    result = run_rig_and_animation_pipeline(config, runner=runner, timeout_seconds=180.0)
    assert result.runner_result is not None
    assert result.runner_result.returncode == 0, result.runner_result.stderr
    assert result.status == "PASS", result.raw_report
    assert result.passed is True
    assert result.blend_path == custom_out_blend.resolve()
    assert custom_out_blend.is_file()

    skinned_names = set(result.raw_report.get("skinned_mesh_names", []))
    assert {"Body_Base", "Head_Base", "Cloth_Jacket_Tunic"}.issubset(skinned_names)
    assert "PHYS_Pelvis" not in skinned_names
    assert "Character_HighPoly" not in skinned_names
    assert result.raw_report.get("head_mesh_name") == "Head_Base"

    rig = result.rig_audit
    assert rig is not None and rig.passed is True
    assert rig.unweighted_vertices == 0
    assert rig.max_weights_per_vertex <= 4
    assert rig.non_normalized_vertices == 0

    bs = result.blendshape_audit
    assert bs is not None and bs.passed is True
    assert bs.mesh_name == "Head_Base"
    assert bs.missing_shape_keys == []

    reopen = runner.reopen_verify_blend(custom_out_blend)
    assert {"CyberHero_Armature", "Body_Base", "Head_Base", "Cloth_Jacket_Tunic"}.issubset(
        set(reopen["objects"])
    )

