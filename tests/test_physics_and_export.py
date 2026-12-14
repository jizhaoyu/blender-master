"""Real Blender 5.3.1 integration tests for physics_engine and export_engine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from game_character.core import BlenderRunner
from game_character.export_engine import (
    ExportVerificationExpectations,
    resolve_unity_humanoid_avatar_map,
    run_export_pipeline,
    verify_exported_asset,
)
from game_character.physics_engine import (
    BLENDER_OFFLINE_DOMAIN,
    ENGINE_RUNTIME_SPEC_DOMAIN,
    ClothOfflineConfig,
    build_cloth_runtime_spec,
    build_default_anim_physics_blend_profile,
    build_hair_runtime_spec,
    run_physics_pipeline,
    validate_simulation_domain_tags,
)

_BUILD_TEST_CHARACTER_SCRIPT = '''
import math
import sys
from pathlib import Path
import bmesh
import bpy
from mathutils import Matrix, Vector

out_blend = Path(sys.argv[sys.argv.index("--") + 1])
bpy.ops.wm.read_factory_settings(use_empty=True)

# 1. Build full UE5/Unity-compatible humanoid armature (1.72m tall, feet on Z=0)
arm_data = bpy.data.armatures.new("Hero_Armature")
arm_obj = bpy.data.objects.new("Hero_Armature", arm_data)
bpy.context.scene.collection.objects.link(arm_obj)
bpy.context.view_layer.objects.active = arm_obj
bpy.ops.object.mode_set(mode="EDIT")

bone_defs = [
    ("root", None, (0.0, 0.0, 0.0), (0.0, 0.0, 0.12)),
    ("pelvis", "root", (0.0, 0.0, 0.90), (0.0, 0.0, 1.02)),
    ("spine_01", "pelvis", (0.0, 0.0, 1.02), (0.0, 0.0, 1.16)),
    ("spine_02", "spine_01", (0.0, 0.0, 1.16), (0.0, 0.0, 1.30)),
    ("spine_03", "spine_02", (0.0, 0.0, 1.30), (0.0, 0.0, 1.44)),
    ("neck_01", "spine_03", (0.0, 0.0, 1.44), (0.0, 0.0, 1.54)),
    ("head", "neck_01", (0.0, 0.0, 1.54), (0.0, 0.0, 1.72)),
    ("clavicle_l", "spine_03", (0.05, 0.0, 1.40), (0.16, 0.0, 1.40)),
    ("upperarm_l", "clavicle_l", (0.18, 0.0, 1.40), (0.36, 0.0, 1.24)),
    ("lowerarm_l", "upperarm_l", (0.36, 0.0, 1.24), (0.50, 0.0, 1.08)),
    ("hand_l", "lowerarm_l", (0.50, 0.0, 1.08), (0.58, 0.0, 1.00)),
    ("clavicle_r", "spine_03", (-0.05, 0.0, 1.40), (-0.16, 0.0, 1.40)),
    ("upperarm_r", "clavicle_r", (-0.18, 0.0, 1.40), (-0.36, 0.0, 1.24)),
    ("lowerarm_r", "upperarm_r", (-0.36, 0.0, 1.24), (-0.50, 0.0, 1.08)),
    ("hand_r", "lowerarm_r", (-0.50, 0.0, 1.08), (-0.58, 0.0, 1.00)),
    ("thigh_l", "pelvis", (0.10, 0.0, 0.90), (0.10, 0.0, 0.48)),
    ("calf_l", "thigh_l", (0.10, 0.0, 0.48), (0.10, 0.0, 0.08)),
    ("foot_l", "calf_l", (0.10, 0.0, 0.08), (0.10, -0.10, 0.01)),
    ("ball_l", "foot_l", (0.10, -0.10, 0.01), (0.10, -0.18, 0.01)),
    ("thigh_r", "pelvis", (-0.10, 0.0, 0.90), (-0.10, 0.0, 0.48)),
    ("calf_r", "thigh_r", (-0.10, 0.0, 0.48), (-0.10, 0.0, 0.08)),
    ("foot_r", "calf_r", (-0.10, 0.0, 0.08), (-0.10, -0.10, 0.01)),
    ("ball_r", "foot_r", (-0.10, -0.10, 0.01), (-0.10, -0.18, 0.01)),
]
for name, parent, head, tail in bone_defs:
    eb = arm_data.edit_bones.new(name)
    eb.head = head
    eb.tail = tail
    eb.use_deform = True
    if parent:
        eb.parent = arm_data.edit_bones[parent]
bpy.ops.object.mode_set(mode="OBJECT")

# 2. Build Hero_Body_LOD0 mesh (capsule/box body sections from Z=0.0 to Z=1.72)
bm = bmesh.new()
def add_part(center, sx, sy, sz):
    bmesh.ops.create_cube(
        bm,
        size=1.0,
        matrix=Matrix.Translation(center) @ Matrix.Diagonal((sx, sy, sz, 1.0)),
    )

add_part((0.0, 0.0, 1.18), 0.30, 0.18, 0.56)   # torso
add_part((0.0, 0.0, 1.60), 0.18, 0.18, 0.24)   # head
add_part((0.10, -0.02, 0.45), 0.12, 0.14, 0.90) # leg L (bottom at Z=0.0)
add_part((-0.10, -0.02, 0.45), 0.12, 0.14, 0.90) # leg R (bottom at Z=0.0)
add_part((0.36, 0.0, 1.22), 0.36, 0.09, 0.10)  # arm L
add_part((-0.36, 0.0, 1.22), 0.36, 0.09, 0.10) # arm R

body_mesh = bpy.data.meshes.new("Hero_Body_LOD0")
bm.to_mesh(body_mesh)
bm.free()

body_obj = bpy.data.objects.new("Hero_Body_LOD0", body_mesh)
bpy.context.scene.collection.objects.link(body_obj)

mat = bpy.data.materials.new("M_Hero_Body")
if mat.node_tree:
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (0.25, 0.45, 0.72, 1.0)
body_obj.data.materials.append(mat)

# Shape keys on Hero_Body_LOD0
body_obj.shape_key_add(name="Basis", from_mix=False)
for sk_name, dz in (("eyeBlinkLeft", -0.01), ("jawOpen", -0.03), ("mouthSmileLeft", 0.015)):
    sk = body_obj.shape_key_add(name=sk_name, from_mix=False)
    for idx in range(min(4, len(sk.data))):
        sk.data[idx].co.z += dz

# Skinning vertex groups (assign every vertex to nearest deform bone, normalized)
deform_bones = [b for b in arm_data.bones if b.use_deform]
for b in deform_bones:
    body_obj.vertex_groups.new(name=b.name)

for v in body_obj.data.vertices:
    best_bone = min(
        deform_bones,
        key=lambda b: (v.co - ((b.head_local + b.tail_local) * 0.5)).length,
    )
    body_obj.vertex_groups[best_bone.name].add([v.index], 1.0, "REPLACE")

arm_mod = body_obj.modifiers.new("Armature", "ARMATURE")
arm_mod.object = arm_obj
body_obj.parent = arm_obj

# 3. Build Hero_Body_LOD1
lod1_mesh = body_obj.data.copy()
lod1_mesh.name = "Hero_Body_LOD1"
lod1_obj = bpy.data.objects.new("Hero_Body_LOD1", lod1_mesh)
bpy.context.scene.collection.objects.link(lod1_obj)
lod1_mod = lod1_obj.modifiers.new("Armature", "ARMATURE")
lod1_mod.object = arm_obj
lod1_obj.parent = arm_obj

# 4. Build Hero_Cape_Cloth behind torso (Z=0.55..1.42, Y=+0.18..+0.22)
bpy.ops.mesh.primitive_grid_add(x_subdivisions=8, y_subdivisions=8, size=0.6, location=(0.0, 0.22, 0.98))
cape_obj = bpy.context.active_object
cape_obj.name = "Hero_Cape_Cloth"
cape_obj.data.name = "Hero_Cape_Cloth"
cape_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
cape_obj.scale = (0.85, 1.35, 1.0)
bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
cape_obj.data.materials.append(mat)
cape_vg = cape_obj.vertex_groups.new(name="spine_03")
cape_vg.add([v.index for v in cape_obj.data.vertices], 1.0, "REPLACE")
cape_pin = cape_obj.vertex_groups.new(name="cloth_pin")
max_z = max(v.co.z for v in cape_obj.data.vertices)
cape_pin.add([v.index for v in cape_obj.data.vertices if v.co.z >= max_z - 0.08], 1.0, "REPLACE")
cape_arm_mod = cape_obj.modifiers.new("Armature", "ARMATURE")
cape_arm_mod.object = arm_obj
cape_obj.parent = arm_obj

# 5. Build Hero_Hair_Proxy behind head (Z=1.32..1.70, Y=+0.15)
bpy.ops.mesh.primitive_grid_add(x_subdivisions=5, y_subdivisions=5, size=0.28, location=(0.0, 0.16, 1.50))
hair_obj = bpy.context.active_object
hair_obj.name = "Hero_Hair_Proxy"
hair_obj.data.name = "Hero_Hair_Proxy"
hair_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
hair_obj.scale = (0.9, 1.3, 1.0)
bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
hair_obj.data.materials.append(mat)
hair_vg = hair_obj.vertex_groups.new(name="head")
hair_vg.add([v.index for v in hair_obj.data.vertices], 1.0, "REPLACE")
hair_pin = hair_obj.vertex_groups.new(name="hair_pin")
h_max_z = max(v.co.z for v in hair_obj.data.vertices)
hair_pin.add([v.index for v in hair_obj.data.vertices if v.co.z >= h_max_z - 0.06], 1.0, "REPLACE")
hair_arm_mod = hair_obj.modifiers.new("Armature", "ARMATURE")
hair_arm_mod.object = arm_obj
hair_obj.parent = arm_obj

# 6. Keyframe Idle animation + facial Shape Key animation
bpy.context.view_layer.objects.active = arm_obj
bpy.ops.object.mode_set(mode="POSE")
for pb_name in ("root", "spine_02", "upperarm_l", "upperarm_r"):
    pb = arm_obj.pose.bones[pb_name]
    pb.rotation_mode = "XYZ"

pb_spine = arm_obj.pose.bones["spine_02"]
pb_root = arm_obj.pose.bones["root"]
pb_root.location = (0.0, 0.0, 0.0)
pb_root.keyframe_insert(data_path="location", frame=1)
pb_spine.rotation_euler = (0.0, 0.0, 0.0)
pb_spine.keyframe_insert(data_path="rotation_euler", frame=1)

pb_root.location = (0.0, -0.02, 0.0)
pb_root.keyframe_insert(data_path="location", frame=6)
pb_spine.rotation_euler = (0.06, 0.0, 0.0)
pb_spine.keyframe_insert(data_path="rotation_euler", frame=6)

pb_root.location = (0.0, 0.0, 0.0)
pb_root.keyframe_insert(data_path="location", frame=12)
pb_spine.rotation_euler = (0.0, 0.0, 0.0)
pb_spine.keyframe_insert(data_path="rotation_euler", frame=12)
bpy.ops.object.mode_set(mode="OBJECT")

if arm_obj.animation_data and arm_obj.animation_data.action:
    arm_obj.animation_data.action.name = "Idle"

jaw_kb = body_obj.data.shape_keys.key_blocks["jawOpen"]
jaw_kb.value = 0.0
jaw_kb.keyframe_insert(data_path="value", frame=1)
jaw_kb.value = 0.75
jaw_kb.keyframe_insert(data_path="value", frame=6)
jaw_kb.value = 0.0
jaw_kb.keyframe_insert(data_path="value", frame=12)

out_blend.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))
print("CREATED_TEST_CHARACTER=" + str(out_blend))
'''


@pytest.fixture(scope="module")
def character_blend(tmp_path_factory: pytest.TempPathFactory, runner: BlenderRunner) -> Path:
    """Create a real rigged, skinned, morph-targeted, cloth/hair character .blend in Blender 5.3.1."""
    work_dir = tmp_path_factory.mktemp("char_scene")
    script_path = work_dir / "build_character.py"
    script_path.write_text(_BUILD_TEST_CHARACTER_SCRIPT, encoding="utf-8")
    blend_path = work_dir / "hero_character.blend"

    res = runner.run_blender_script(
        script_path,
        script_args=[str(blend_path)],
        log_path=work_dir / "build_character.log.json",
        timeout_seconds=120.0,
    )
    assert res.returncode == 0, f"Character builder failed: {res.stderr}\n{res.stdout}"
    assert blend_path.is_file()
    return blend_path


def test_simulation_domain_tags_and_specs_unit() -> None:
    """Verify strict BLENDER_OFFLINE vs ENGINE_RUNTIME_SPEC domain separation."""
    cloth_offline = ClothOfflineConfig().to_dict()
    cloth_rt = build_cloth_runtime_spec("Hero_Cape_Cloth").to_dict()
    hair_rt = build_hair_runtime_spec("Hero_Hair_Proxy").to_dict()
    blend_prof = build_default_anim_physics_blend_profile().to_dict()

    assert cloth_offline["simulation_domain"] == BLENDER_OFFLINE_DOMAIN
    assert cloth_rt["simulation_domain"] == ENGINE_RUNTIME_SPEC_DOMAIN
    assert hair_rt["simulation_domain"] == ENGINE_RUNTIME_SPEC_DOMAIN
    assert blend_prof["simulation_domain"] == ENGINE_RUNTIME_SPEC_DOMAIN

    valid_payload = {
        "cloth_offline": cloth_offline,
        "cloth_runtime_spec": cloth_rt,
        "hair_runtime_spec": hair_rt,
        "anim_physics_blend": blend_prof,
    }
    assert validate_simulation_domain_tags(valid_payload) == []

    tampered = dict(valid_payload)
    tampered["cloth_offline"] = dict(cloth_offline, simulation_domain=ENGINE_RUNTIME_SPEC_DOMAIN)
    errs = validate_simulation_domain_tags(tampered)
    assert len(errs) == 1
    assert "cloth_offline" in errs[0]


def test_blender_physics_pipeline_real(
    character_blend: Path,
    tmp_path: Path,
    runner: BlenderRunner,
) -> None:
    """Execute real Blender 5.3.1 cloth, hair, ROM limits, interpenetration, CoM, and ragdoll."""
    phys_dir = tmp_path / "physics_out"
    src_mtime_before = character_blend.stat().st_mtime_ns

    report, run_res = run_physics_pipeline(
        character_blend,
        phys_dir,
        runner=runner,
        cloth_object="Hero_Cape_Cloth",
        hair_object="Hero_Hair_Proxy",
        cloth_config={"frame_start": 1, "frame_end": 12, "wind_strength": 15.0},
        hair_config={"frame_start": 1, "frame_end": 10},
        interpenetration_frames=(1, 6, 12),
        balance_frame=1,
        ground_z_m=0.0,
    )

    assert run_res.returncode == 0
    assert character_blend.stat().st_mtime_ns == src_mtime_before, "Source .blend must never be overwritten"
    assert report["status"] == "PASS", f"Physics failed: {report['errors']} / {report['warnings']}"
    assert validate_simulation_domain_tags(report) == []

    # Cloth offline check
    cloth_rep = report["cloth_offline"]
    assert cloth_rep["simulation_domain"] == BLENDER_OFFLINE_DOMAIN
    assert cloth_rep["status"] == "PASS"
    assert cloth_rep["all_vertices_finite"] is True
    assert cloth_rep["non_zero_deformation"] is True
    assert cloth_rep["max_displacement_m"] > 0.005
    assert cloth_rep["pinned_stable"] is True
    assert cloth_rep["wind_object"] == "Physics_Cloth_Wind"

    # Hair offline check
    hair_rep = report["hair_offline"]
    assert hair_rep["simulation_domain"] == BLENDER_OFFLINE_DOMAIN
    assert hair_rep["status"] == "PASS"
    assert hair_rep["all_vertices_finite"] is True
    assert hair_rep["non_zero_deformation"] is True

    # Joint LIMIT_ROTATION constraints
    j_rep = report["joint_constraints"]
    assert j_rep["simulation_domain"] == BLENDER_OFFLINE_DOMAIN
    assert j_rep["status"] == "PASS"
    for bone in ("calf_l", "calf_r", "lowerarm_l", "lowerarm_r", "spine_01", "neck_01", "head"):
        assert bone in j_rep["applied_bones"]

    # Interpenetration & CoM ground contact
    assert report["interpenetration"]["status"] == "PASS"
    assert report["interpenetration"]["all_vertices_finite"] is True
    assert report["balance_contact"]["status"] == "PASS"
    assert report["balance_contact"]["ground_contact_valid"] is True
    assert report["balance_contact"]["com_within_support"] is True

    # Ragdoll PHYS_* capsules + ragdoll_spec.json
    ragdoll_proxies = report["ragdoll_proxies_created"]
    assert len(ragdoll_proxies) >= 15
    assert "PHYS_pelvis" in ragdoll_proxies
    assert "PHYS_thigh_l" in ragdoll_proxies
    ragdoll_spec = json.loads(Path(report["ragdoll_spec_path"]).read_text(encoding="utf-8"))
    assert ragdoll_spec["simulation_domain"] == ENGINE_RUNTIME_SPEC_DOMAIN
    assert ragdoll_spec["capsule_count"] == len(ragdoll_proxies)

    blend_prof = json.loads(Path(report["anim_physics_blend_path"]).read_text(encoding="utf-8"))
    assert blend_prof["simulation_domain"] == ENGINE_RUNTIME_SPEC_DOMAIN

    # Reopen saved physics .blend in a fresh Blender instance
    out_blend = Path(report["output_blend"])
    assert out_blend.is_file()
    reopen_data = runner.reopen_verify_blend(out_blend)
    assert "PHYS_pelvis" in reopen_data["objects"]
    assert "Hero_Armature" in reopen_data["objects"]


def test_export_pipeline_ue5_unity_usd_and_reimport_verification(
    character_blend: Path,
    tmp_path: Path,
    runner: BlenderRunner,
) -> None:
    """Export UE5 FBX, Unity FBX/GLB, USD, and .blend, then verify via fresh Blender re-import."""
    phys_dir = tmp_path / "physics_stage"
    phys_report, _ = run_physics_pipeline(
        character_blend,
        phys_dir,
        runner=runner,
        cloth_object="Hero_Cape_Cloth",
        hair_object="Hero_Hair_Proxy",
        cloth_config={"frame_start": 1, "frame_end": 8},
        hair_config={"frame_start": 1, "frame_end": 8},
    )
    assert phys_report["status"] == "PASS"

    export_dir = tmp_path / "export_stage"
    exp_report = run_export_pipeline(
        Path(phys_report["output_blend"]),
        export_dir,
        engines=("UE5", "Unity"),
        formats=("fbx", "glb", "usdc", "blend"),
        asset_name="HeroCharacter",
        enable_root_motion=True,
        ragdoll_spec_path=Path(phys_report["ragdoll_spec_path"]),
        runner=runner,
        verify_reimport=True,
        verify_usd_reimport=False,
    )

    assert exp_report["status"] == "PASS", f"Export failed: {exp_report['errors']}"

    # Verify UE5 outputs & manifest
    ue5 = exp_report["engines"]["UE5"]
    for fmt in ("fbx", "glb", "usdc", "blend"):
        f_path = Path(ue5["exported_files"][fmt])
        assert f_path.is_file() and f_path.stat().st_size > 1000

    ue5_manifest = json.loads(Path(ue5["manifests"]["ue5_manifest"]).read_text(encoding="utf-8"))
    assert ue5_manifest["engine"] == "UE5"
    assert ue5_manifest["animations"]["root_motion"]["enabled"] is True
    assert "jawOpen" in ue5_manifest["skeletal_mesh"]["morph_targets"]
    assert "Hero_Body_LOD0" in ue5_manifest["skeletal_mesh"]["lod_objects"]
    assert "Hero_Body_LOD1" in ue5_manifest["skeletal_mesh"]["lod_objects"]
    assert ue5_manifest["physics_asset_spec"]["simulation_domain"] == ENGINE_RUNTIME_SPEC_DOMAIN

    # Verify Unity outputs & humanoid avatar map
    unity = exp_report["engines"]["Unity"]
    avatar = json.loads(Path(unity["manifests"]["unity_humanoid_avatar"]).read_text(encoding="utf-8"))
    assert avatar["is_valid_humanoid"] is True
    assert avatar["human_description"]["Hips"] == "pelvis"
    assert avatar["human_description"]["Head"] == "head"
    assert avatar["human_description"]["LeftLowerLeg"] == "calf_l"

    # Verify mandatory fresh-Blender re-import checks for UE5 FBX, UE5 GLB, Unity FBX, Unity GLB
    for v_key in ("UE5_fbx", "UE5_glb", "Unity_fbx", "Unity_glb"):
        v_rep = exp_report["verification_reports"][v_key]
        assert v_rep["status"] == "PASS", f"{v_key} verification failed: {v_rep}"
        for check_name, passed in v_rep["checks"].items():
            assert passed is True, f"{v_key} check {check_name} was False"
        assert 1.50 <= v_rep["metrics"]["height_m"] <= 1.95
        assert v_rep["metrics"]["bone_count"] >= 23
        assert v_rep["metrics"]["weighted_vertex_total"] > 0
        assert v_rep["metrics"]["total_keyframes"] > 0
        assert "jawOpen" in v_rep["metrics"]["shape_keys"]
        assert "M_Hero_Body" in v_rep["metrics"]["materials"]


def test_verify_export_fails_honestly_on_unmet_expectations(
    character_blend: Path,
    tmp_path: Path,
    runner: BlenderRunner,
) -> None:
    """Confirm verify_exported_asset reports FAIL when re-imported asset violates expectations."""
    export_dir = tmp_path / "neg_export"
    exp_report = run_export_pipeline(
        character_blend,
        export_dir,
        engines=("Unity",),
        formats=("fbx",),
        asset_name="HeroNeg",
        runner=runner,
        verify_reimport=True,
    )
    assert exp_report["status"] == "PASS"
    fbx_path = Path(exp_report["engines"]["Unity"]["exported_files"]["fbx"])

    bad_expectations = ExportVerificationExpectations(
        min_height_m=5.0,
        max_height_m=10.0,
        min_bone_count=999,
        expected_shape_keys=["NON_EXISTENT_BLEND_SHAPE_XYZ"],
        expected_lod_objects=["MISSING_LOD_99"],
    )
    neg_report = verify_exported_asset(
        fbx_path,
        expectations=bad_expectations,
        out_report_path=tmp_path / "neg_verify.json",
        runner=runner,
    )
    assert neg_report.status == "FAIL"
    assert neg_report.checks["scale_and_height_bounds"] is False
    assert neg_report.checks["armature_and_bones"] is False
    assert neg_report.checks["shape_keys_morph_targets"] is False
    assert neg_report.checks["lod_objects"] is False
    assert len(neg_report.errors) >= 4


def test_unity_avatar_mapper_handles_missing_required_bones() -> None:
    """Verify resolve_unity_humanoid_avatar_map flags missing required humanoid slots."""
    partial = resolve_unity_humanoid_avatar_map(["pelvis", "spine_01", "head"])
    assert partial["is_valid_humanoid"] is False
    assert "LeftUpperArm" in partial["missing_required_slots"]
