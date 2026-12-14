"""Blender 5.3.1 headless rigging, IK/FK skinning, procedural animation, and facial Blendshapes.

Designed to run inside Blender 5.3.1 (`--background --factory-startup --disable-autoexec --python-exit-code 1`)
via `BlenderRunner.run_blender_script` or directly from `--python`.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any, Sequence

# Ensure repository root is importable when Blender invokes this script directly.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from game_character.animation_engine.action_spec import (  # noqa: E402
    DEFAULT_FACIAL_CLIP_CURVES,
    REQUIRED_FACIAL_SHAPE_KEYS,
    ActionSpec,
    AnimationQAReport,
    BlendshapeAuditReport,
    export_state_machine_json,
    get_all_action_specs,
)
from game_character.animation_engine.skeleton_spec import (  # noqa: E402
    STANDARD_HEIGHT_M,
    BoneSpec,
    RigAuditReport,
    build_humanoid_skeleton_spec,
    export_retarget_mapping_json,
    get_required_deform_bone_names,
    get_rigify_def_to_game_mapping,
    get_symmetry_pairs,
)


def _require_bpy() -> tuple[Any, Any, Any, Any]:
    """Import Blender modules lazily so pure-Python callers can inspect metadata safely."""
    import addon_utils  # type: ignore[import-not-found]
    import bmesh  # type: ignore[import-not-found]
    import bpy  # type: ignore[import-not-found]
    from mathutils import Euler, Vector  # type: ignore[import-not-found]

    return bpy, bmesh, addon_utils, (Euler, Vector)


# ---------------------------------------------------------------------------
# Blender 5.3.1 Slotted Action & FCurve compatibility helpers
# ---------------------------------------------------------------------------


def ensure_slotted_action(
    target_datablock: Any,
    action_name: str,
    *,
    id_type: str = "OBJECT",
) -> tuple[Any, Any]:
    """Create and bind a Blender 5.3+ slotted Action to `target_datablock`."""
    bpy, _, _, _ = _require_bpy()
    anim = target_datablock.animation_data_create()
    existing = bpy.data.actions.get(action_name)
    if existing is not None:
        bpy.data.actions.remove(existing)
    action = bpy.data.actions.new(name=action_name)
    action.use_fake_user = True
    anim.action = action
    slot = None
    if hasattr(action, "slots"):
        slot = action.slots.new(id_type=id_type, name=target_datablock.name)
        anim.action_slot = slot
    return action, slot


def get_action_fcurves(action: Any, slot: Any | None = None) -> list[Any]:
    """Retrieve FCurves from either Blender 5.x layered/slotted actions or legacy actions."""
    if hasattr(action, "layers"):
        fcurves: list[Any] = []
        for layer in action.layers:
            for strip in layer.strips:
                if slot is not None and hasattr(strip, "channelbag"):
                    cb = strip.channelbag(slot)
                    if cb is not None:
                        fcurves.extend(list(cb.fcurves))
                elif hasattr(strip, "channelbags"):
                    for cb in strip.channelbags:
                        fcurves.extend(list(cb.fcurves))
        return fcurves
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    return []


def set_action_interpolation(
    action: Any,
    slot: Any | None = None,
    *,
    interpolation: str = "LINEAR",
) -> int:
    """Set keyframe interpolation on all FCurves in `action` and return curve count."""
    fcurves = get_action_fcurves(action, slot)
    for fc in fcurves:
        for kp in fc.keyframe_points:
            kp.interpolation = interpolation
    return len(fcurves)


# ---------------------------------------------------------------------------
# Procedural humanoid character mesh builder (manifold body + dense head)
# ---------------------------------------------------------------------------


def _add_tapered_limb(
    bm: Any,
    Vector: Any,
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    r0: float,
    r1: float,
    *,
    segments: int = 12,
    rings: int = 5,
) -> None:
    """Create a closed manifold tapered cylinder along segment `p0 -> p1` inside `bmesh`."""
    import bmesh  # type: ignore[import-not-found]
    from mathutils import Matrix  # type: ignore[import-not-found]

    v0 = Vector(p0)
    v1 = Vector(p1)
    axis = v1 - v0
    length = axis.length
    if length < 1e-6:
        return
    z_dir = axis.normalized()
    up = Vector((0.0, 1.0, 0.0)) if abs(z_dir.y) < 0.9 else Vector((1.0, 0.0, 0.0))
    x_dir = up.cross(z_dir).normalized()
    y_dir = z_dir.cross(x_dir).normalized()

    ring_verts: list[list[Any]] = []
    for ri in range(rings + 1):
        t = ri / rings
        center = v0.lerp(v1, t)
        radius = r0 * (1.0 - t) + r1 * t
        ring: list[Any] = []
        for si in range(segments):
            theta = 2.0 * math.pi * si / segments
            offset = (x_dir * math.cos(theta) + y_dir * math.sin(theta)) * radius
            ring.append(bm.verts.new(center + offset))
        ring_verts.append(ring)

    for ri in range(rings):
        r_a = ring_verts[ri]
        r_b = ring_verts[ri + 1]
        for si in range(segments):
            sn = (si + 1) % segments
            bm.faces.new((r_a[si], r_a[sn], r_b[sn], r_b[si]))

    bm.faces.new(tuple(reversed(ring_verts[0])))
    bm.faces.new(tuple(ring_verts[-1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    _ = Matrix  # keep lint quiet


def build_humanoid_character_meshes(
    *,
    character_name: str = "Hero",
    height_m: float = STANDARD_HEIGHT_M,
    collection: Any | None = None,
) -> dict[str, Any]:
    """Build a symmetric humanoid `body` mesh and dense `head` mesh aligned to the game rig."""
    bpy, bmesh, _, (_, Vector) = _require_bpy()
    scale = height_m / STANDARD_HEIGHT_M
    target_col = collection or bpy.context.scene.collection

    # 1. Body mesh (torso + limbs + hands + feet)
    bm_body = bmesh.new()
    # Torso & neck
    _add_tapered_limb(bm_body, Vector, (0, 0, 0.88 * scale), (0, 0, 1.46 * scale), 0.145 * scale, 0.155 * scale, segments=16, rings=8)
    _add_tapered_limb(bm_body, Vector, (0, 0, 1.43 * scale), (0, 0, 1.54 * scale), 0.060 * scale, 0.055 * scale, segments=12, rings=3)
    # Left & Right arms + hands + legs + feet
    for sign in (1.0, -1.0):
        # Upper arm
        _add_tapered_limb(
            bm_body,
            Vector,
            (0.15 * sign * scale, 0.0, 1.39 * scale),
            (0.415 * sign * scale, 0.02 * scale, 1.37 * scale),
            0.055 * scale,
            0.044 * scale,
            segments=12,
            rings=5,
        )
        # Forearm
        _add_tapered_limb(
            bm_body,
            Vector,
            (0.415 * sign * scale, 0.02 * scale, 1.37 * scale),
            (0.655 * sign * scale, -0.015 * scale, 1.35 * scale),
            0.044 * scale,
            0.032 * scale,
            segments=12,
            rings=5,
        )
        # Hand block
        _add_tapered_limb(
            bm_body,
            Vector,
            (0.655 * sign * scale, -0.015 * scale, 1.35 * scale),
            (0.80 * sign * scale, -0.015 * scale, 1.35 * scale),
            0.034 * scale,
            0.026 * scale,
            segments=10,
            rings=3,
        )
        # Thigh
        _add_tapered_limb(
            bm_body,
            Vector,
            (0.095 * sign * scale, 0.0, 0.90 * scale),
            (0.095 * sign * scale, -0.02 * scale, 0.49 * scale),
            0.082 * scale,
            0.058 * scale,
            segments=12,
            rings=6,
        )
        # Calf
        _add_tapered_limb(
            bm_body,
            Vector,
            (0.095 * sign * scale, -0.02 * scale, 0.49 * scale),
            (0.095 * sign * scale, 0.01 * scale, 0.08 * scale),
            0.056 * scale,
            0.038 * scale,
            segments=12,
            rings=6,
        )
        # Foot
        _add_tapered_limb(
            bm_body,
            Vector,
            (0.095 * sign * scale, 0.03 * scale, 0.04 * scale),
            (0.095 * sign * scale, -0.18 * scale, 0.03 * scale),
            0.045 * scale,
            0.038 * scale,
            segments=10,
            rings=4,
        )

    body_mesh = bpy.data.meshes.new(f"{character_name}_BodyMesh")
    bm_body.to_mesh(body_mesh)
    bm_body.free()
    body_obj = bpy.data.objects.new(f"{character_name}_Body", body_mesh)
    target_col.objects.link(body_obj)

    # 2. Dense sculpted Head mesh (for facial Blendshapes + skinning to head/neck)
    bm_head = bmesh.new()
    bmesh.ops.create_uvsphere(bm_head, u_segments=28, v_segments=20, radius=0.105 * scale)
    for v in bm_head.verts:
        # Elongate slightly vertically and shape chin/jaw toward -Y.
        v.co.x *= 0.88
        v.co.y *= 0.98
        v.co.z *= 1.12
        if v.co.z < 0.0:
            taper = max(0.62, 1.0 + v.co.z / (0.12 * scale) * 0.30)
            v.co.x *= taper
        v.co.z += 1.605 * scale
    bmesh.ops.recalc_face_normals(bm_head, faces=bm_head.faces)
    head_mesh = bpy.data.meshes.new(f"{character_name}_HeadMesh")
    bm_head.to_mesh(head_mesh)
    bm_head.free()
    head_obj = bpy.data.objects.new(f"{character_name}_Head", head_mesh)
    target_col.objects.link(head_obj)

    # Assign basic principled materials for clear viewport/Eevee preview contrast
    mat_body = bpy.data.materials.new(name=f"{character_name}_BodyMat")
    mat_body.use_nodes = True
    bsdf = mat_body.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (0.24, 0.42, 0.68, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.55
    body_obj.data.materials.append(mat_body)

    mat_head = bpy.data.materials.new(name=f"{character_name}_HeadMat")
    mat_head.use_nodes = True
    bsdf_h = mat_head.node_tree.nodes.get("Principled BSDF")
    if bsdf_h is not None:
        bsdf_h.inputs["Base Color"].default_value = (0.82, 0.68, 0.58, 1.0)
        bsdf_h.inputs["Roughness"].default_value = 0.48
    head_obj.data.materials.append(mat_head)

    return {"body": body_obj, "head": head_obj}


# ---------------------------------------------------------------------------
# Armature construction, IK/FK setup, and optional Rigify adapter
# ---------------------------------------------------------------------------


def create_game_armature(
    specs: Sequence[BoneSpec],
    *,
    name: str = "Hero_Armature",
    collection: Any | None = None,
) -> Any:
    """Create a Blender armature from `BoneSpec` sequence with deform flags & collections."""
    bpy, _, _, _ = _require_bpy()
    target_col = collection or bpy.context.scene.collection

    arm_data = bpy.data.armatures.new(f"{name}_Data")
    arm_obj = bpy.data.objects.new(name, arm_data)
    target_col.objects.link(arm_obj)

    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")

    created: dict[str, Any] = {}
    for spec in specs:
        eb = arm_data.edit_bones.new(spec.name)
        eb.head = spec.head
        eb.tail = spec.tail
        eb.roll = spec.roll
        eb.use_deform = spec.use_deform
        created[spec.name] = eb

    for spec in specs:
        if spec.parent and spec.parent in created:
            eb = created[spec.name]
            eb.parent = created[spec.parent]
            eb.use_connect = spec.use_connect

    bpy.ops.object.mode_set(mode="OBJECT")

    # Organize Blender 5.x bone collections cleanly
    deform_coll = arm_data.collections.new("DEF_Game")
    ctrl_coll = arm_data.collections.new("IK_Controls")
    for spec in specs:
        bone = arm_data.bones.get(spec.name)
        if bone is None:
            continue
        if spec.use_deform or spec.name == "root":
            deform_coll.assign(bone)
        else:
            ctrl_coll.assign(bone)

    for pb in arm_obj.pose.bones:
        pb.rotation_mode = "XYZ"

    return arm_obj


def setup_ik_fk_constraints(
    arm_obj: Any,
    *,
    ik_influence: float = 0.0,
) -> dict[str, Any]:
    """Attach IK constraints on `lowerarm_l/r` and `calf_l/r` targeting IK/pole bones."""
    if not (0.0 <= ik_influence <= 1.0):
        raise ValueError(f"ik_influence must be in [0.0, 1.0], got {ik_influence}")

    setup_specs = (
        ("lowerarm_l", "ik_hand_l", "pole_hand_l", -90.0),
        ("lowerarm_r", "ik_hand_r", "pole_hand_r", 90.0),
        ("calf_l", "ik_foot_l", "pole_foot_l", -90.0),
        ("calf_r", "ik_foot_r", "pole_foot_r", -90.0),
    )

    created_names: list[str] = []
    for bone_name, target_sub, pole_sub, pole_deg in setup_specs:
        pb = arm_obj.pose.bones.get(bone_name)
        if pb is None:
            raise KeyError(f"Missing pose bone for IK constraint: {bone_name}")
        # Clear any existing IK constraint of same name
        existing = pb.constraints.get("IK_Target")
        if existing is not None:
            pb.constraints.remove(existing)
        con = pb.constraints.new(type="IK")
        con.name = "IK_Target"
        con.target = arm_obj
        con.subtarget = target_sub
        con.pole_target = arm_obj
        con.pole_subtarget = pole_sub
        con.chain_count = 2
        con.pole_angle = math.radians(pole_deg)
        con.influence = ik_influence
        created_names.append(f"{bone_name}->({target_sub},{pole_sub})")

    return {"constraints": created_names, "ik_influence": ik_influence}


def enable_rigify_session() -> bool:
    """Enable built-in `rigify` addon for this session ONLY without saving user preferences."""
    bpy, _, addon_utils, _ = _require_bpy()
    loaded_default, loaded_state = addon_utils.check("rigify")
    if loaded_state:
        return True
    try:
        bpy.ops.preferences.addon_enable(module="rigify")
    except Exception:
        addon_utils.enable("rigify", default_set=True, persistent=False)
    _, now_loaded = addon_utils.check("rigify")
    return bool(now_loaded)


def build_rigify_game_adapter(
    *,
    height_m: float = STANDARD_HEIGHT_M,
    collection: Any | None = None,
) -> dict[str, Any]:
    """Generate a Rigify rig from `basic_human` metarig and map its `DEF-*` bones to a game rig."""
    bpy, _, _, _ = _require_bpy()
    if not enable_rigify_session():
        raise RuntimeError("Failed to enable Rigify addon for current Blender session")

    target_col = collection or bpy.context.scene.collection
    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.object.armature_basic_human_metarig_add()
    metarig = bpy.context.active_object
    if metarig is None:
        raise RuntimeError("armature_basic_human_metarig_add produced no active object")

    metarig_bone_count = len(metarig.data.bones)
    # Fit height to requested `height_m`
    max_z = max(b.tail_local.z for b in metarig.data.bones)
    if max_z > 1e-4:
        factor = height_m / max_z
        metarig.scale = (factor, factor, factor)
        bpy.context.view_layer.objects.active = metarig
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    bpy.context.view_layer.objects.active = metarig
    metarig.select_set(True)
    bpy.ops.pose.rigify_generate()
    rigify_rig = bpy.context.active_object
    if rigify_rig is None:
        raise RuntimeError("rigify_generate produced no active rig object")
    rigify_rig.name = "Rigify_ControlRig"
    def_bones = [b.name for b in rigify_rig.data.bones if b.name.startswith("DEF-")]

    # Build clean game deformation skeleton constrained to Rigify DEF bones and bake pose
    game_specs = build_humanoid_skeleton_spec(
        height_m=height_m, include_fingers=False, include_ik_controls=False
    )
    game_arm = create_game_armature(game_specs, name="Rigify_BakedGameSkeleton", collection=target_col)
    def_map = get_rigify_def_to_game_mapping(include_fingers=False)
    mapped: list[str] = []
    for rigify_def, game_bone in def_map.items():
        if rigify_def in rigify_rig.data.bones and game_bone in game_arm.pose.bones:
            pb = game_arm.pose.bones[game_bone]
            con = pb.constraints.new(type="COPY_TRANSFORMS")
            con.name = "BakeFromRigify"
            con.target = rigify_rig
            con.subtarget = rigify_def
            mapped.append(f"{rigify_def}->{game_bone}")

    # Test-bake 2 frames onto the game skeleton
    bpy.ops.object.select_all(action="DESELECT")
    game_arm.select_set(True)
    bpy.context.view_layer.objects.active = game_arm
    bpy.ops.object.mode_set(mode="POSE")
    bpy.ops.nla.bake(
        frame_start=1,
        frame_end=2,
        only_selected=False,
        visual_keying=True,
        clear_constraints=True,
        bake_types={"POSE"},
    )
    bpy.ops.object.mode_set(mode="OBJECT")

    # Clean up intermediate Rigify objects so they do not pollute scene audits if unwanted
    bpy.data.objects.remove(metarig, do_unlink=True)
    return {
        "rigify_enabled_in_session": True,
        "metarig_bones": metarig_bone_count,
        "rigify_total_bones": len(rigify_rig.data.bones),
        "rigify_def_bones": len(def_bones),
        "game_armature_name": game_arm.name,
        "mapped_def_bones": mapped,
        "mapped_count": len(mapped),
    }


# ---------------------------------------------------------------------------
# Automatic skin weights + distance fallback + 4-influence clamp & normalize
# ---------------------------------------------------------------------------


def _point_to_segment_distance(p: Any, a: Any, b: Any) -> float:
    """Return Euclidean distance from 3D point `p` to closed segment `[a, b]`."""
    ab = b - a
    ab_len_sq = ab.dot(ab)
    if ab_len_sq <= 1e-12:
        return float((p - a).length)
    t = max(0.0, min(1.0, (p - a).dot(ab) / ab_len_sq))
    proj = a + ab * t
    return float((p - proj).length)


def _assign_distance_fallback_weights(
    arm_obj: Any,
    mesh_obj: Any,
    *,
    only_unweighted: bool = True,
) -> int:
    """Assign smooth inverse-distance weights to deform bones for any unweighted vertices."""
    _, _, _, (_, Vector) = _require_bpy()
    deform_bones = [b for b in arm_obj.data.bones if b.use_deform]
    if not deform_bones:
        raise RuntimeError(f"Armature {arm_obj.name} has zero deforming bones")

    for bone in deform_bones:
        if bone.name not in mesh_obj.vertex_groups:
            mesh_obj.vertex_groups.new(name=bone.name)

    arm_mat = arm_obj.matrix_world
    mesh_mat = mesh_obj.matrix_world
    bone_segments = [
        (bone.name, arm_mat @ Vector(bone.head_local), arm_mat @ Vector(bone.tail_local))
        for bone in deform_bones
    ]

    deform_group_indices = {
        mesh_obj.vertex_groups[b.name].index for b in deform_bones if b.name in mesh_obj.vertex_groups
    }
    updated_count = 0
    for vert in mesh_obj.data.vertices:
        current_sum = sum(g.weight for g in vert.groups if g.group in deform_group_indices)
        if only_unweighted and current_sum > 1e-6:
            continue
        world_co = mesh_mat @ vert.co
        scored: list[tuple[float, str]] = []
        for bname, head_w, tail_w in bone_segments:
            dist = _point_to_segment_distance(world_co, head_w, tail_w)
            weight = 1.0 / (math.pow(dist, 4) + 1e-6)
            scored.append((weight, bname))
        scored.sort(key=lambda item: item[0], reverse=True)
        top_four = scored[:4]
        total = sum(w for w, _ in top_four)
        for raw_w, bname in top_four:
            mesh_obj.vertex_groups[bname].add([vert.index], raw_w / total, "REPLACE")
        updated_count += 1
    return updated_count


def _enforce_max_four_and_normalize(arm_obj: Any, mesh_obj: Any) -> dict[str, int]:
    """Strip non-deform groups, clamp max 4 influences per vertex, and normalize weights to 1.0."""
    bpy, _, _, _ = _require_bpy()
    deform_names = {b.name for b in arm_obj.data.bones if b.use_deform}

    # Remove vertex groups belonging to non-deforming bones (e.g., root, ik_*, pole_*)
    for vg in list(mesh_obj.vertex_groups):
        if vg.name not in deform_names:
            mesh_obj.vertex_groups.remove(vg)

    # First ensure every vertex has at least one deform weight via distance fallback
    fallback_filled = _assign_distance_fallback_weights(arm_obj, mesh_obj, only_unweighted=True)

    # Use Blender's built-in limit_total & normalize_all when possible, then verify deterministically
    prev_hide_vp = mesh_obj.hide_viewport
    mesh_obj.hide_viewport = False
    try:
        bpy.context.view_layer.objects.active = mesh_obj
        bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
        bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
        bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
        bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        mesh_obj.hide_viewport = prev_hide_vp

    group_by_index = {vg.index: vg for vg in mesh_obj.vertex_groups}
    clamped_verts = 0
    for vert in mesh_obj.data.vertices:
        entries = [
            (g.weight, g.group)
            for g in vert.groups
            if g.group in group_by_index and g.weight > 1e-5
        ]
        # Remove tiny or excess weights explicitly
        for g in list(vert.groups):
            if g.group in group_by_index and g.weight <= 1e-5:
                group_by_index[g.group].remove([vert.index])

        if not entries:
            # Should never happen after fallback, but guard defensively
            continue

        entries.sort(key=lambda item: item[0], reverse=True)
        if len(entries) > 4:
            for _, gid in entries[4:]:
                group_by_index[gid].remove([vert.index])
            entries = entries[:4]
            clamped_verts += 1

        total = sum(w for w, _ in entries)
        if abs(total - 1.0) > 1e-5 and total > 0.0:
            for w, gid in entries:
                group_by_index[gid].add([vert.index], w / total, "REPLACE")

    return {"fallback_filled_vertices": fallback_filled, "extra_clamped_vertices": clamped_verts}


def bind_meshes_with_auto_weights(
    arm_obj: Any,
    mesh_objs: Sequence[Any],
) -> dict[str, Any]:
    """Skin `mesh_objs` to `arm_obj` via Bone Heat with Envelope & Distance fallback."""
    bpy, _, _, _ = _require_bpy()
    results: list[dict[str, Any]] = []

    for mesh_obj in mesh_objs:
        prev_hide_vp = mesh_obj.hide_viewport
        mesh_obj.hide_viewport = False
        try:
            for mod in list(mesh_obj.modifiers):
                if mod.type == "ARMATURE":
                    mesh_obj.modifiers.remove(mod)

            bpy.ops.object.select_all(action="DESELECT")
            mesh_obj.select_set(True)
            arm_obj.select_set(True)
            bpy.context.view_layer.objects.active = arm_obj

            method = "ARMATURE_AUTO"
            try:
                bpy.ops.object.parent_set(type="ARMATURE_AUTO")
            except RuntimeError:
                method = "ARMATURE_ENVELOPE"
                try:
                    bpy.ops.object.parent_set(type="ARMATURE_ENVELOPE")
                except RuntimeError:
                    method = "DISTANCE_FALLBACK"
                    mesh_obj.parent = arm_obj
                    mod = mesh_obj.modifiers.new(name="Armature", type="ARMATURE")
                    mod.object = arm_obj

            # If Bone Heat left any unweighted vertices, record fallback coverage
            deform_names = {b.name for b in arm_obj.data.bones if b.use_deform}
            deform_indices = {vg.index for vg in mesh_obj.vertex_groups if vg.name in deform_names}
            unweighted = sum(
                1
                for v in mesh_obj.data.vertices
                if sum(g.weight for g in v.groups if g.group in deform_indices) <= 1e-6
            )
            if unweighted > 0 and method == "ARMATURE_AUTO":
                method = "ARMATURE_AUTO+DISTANCE_FALLBACK"

            cleanup_stats = _enforce_max_four_and_normalize(arm_obj, mesh_obj)
            results.append(
                {
                    "mesh": mesh_obj.name,
                    "method": method,
                    "initial_unweighted": unweighted,
                    **cleanup_stats,
                }
            )
        finally:
            mesh_obj.hide_viewport = prev_hide_vp

    return {"skinned_meshes": results}


# ---------------------------------------------------------------------------
# Quantitative Rig Audit
# ---------------------------------------------------------------------------


def audit_rig(
    arm_obj: Any,
    mesh_objs: Sequence[Any],
    expected_specs: Sequence[BoneSpec],
    *,
    rigify_adapter_info: dict[str, Any] | None = None,
) -> RigAuditReport:
    """Audit bone hierarchy, IK setup, L/R symmetry, and per-vertex skin weights."""
    bones = arm_obj.data.bones
    expected_names = [s.name for s in expected_specs]
    missing_required = [name for name in expected_names if name not in bones]

    hierarchy_errors: list[str] = []
    for spec in expected_specs:
        b = bones.get(spec.name)
        if b is None:
            continue
        actual_parent = b.parent.name if b.parent else None
        if actual_parent != spec.parent:
            hierarchy_errors.append(
                f"Bone {spec.name}: expected parent {spec.parent!r}, got {actual_parent!r}"
            )

    ik_errors: list[str] = []
    for bone_name, target_sub, pole_sub in (
        ("lowerarm_l", "ik_hand_l", "pole_hand_l"),
        ("lowerarm_r", "ik_hand_r", "pole_hand_r"),
        ("calf_l", "ik_foot_l", "pole_foot_l"),
        ("calf_r", "ik_foot_r", "pole_foot_r"),
    ):
        pb = arm_obj.pose.bones.get(bone_name)
        if pb is None:
            ik_errors.append(f"Missing IK bone {bone_name}")
            continue
        ik_cons = [c for c in pb.constraints if c.type == "IK"]
        if not ik_cons:
            ik_errors.append(f"Bone {bone_name} has no IK constraint")
            continue
        c = ik_cons[0]
        if c.target != arm_obj or c.subtarget != target_sub:
            ik_errors.append(f"Bone {bone_name} IK target mismatch: {c.subtarget!r}")
        if c.pole_target != arm_obj or c.pole_subtarget != pole_sub:
            ik_errors.append(f"Bone {bone_name} IK pole mismatch: {c.pole_subtarget!r}")
        if c.chain_count != 2:
            ik_errors.append(f"Bone {bone_name} IK chain_count={c.chain_count} != 2")

    # Mesh weight audit
    deform_names = {b.name for b in bones if b.use_deform}
    total_vertices = 0
    unweighted_vertices = 0
    max_weights_per_vertex = 0
    non_normalized_vertices = 0
    mesh_audits: list[dict[str, Any]] = []

    for mesh_obj in mesh_objs:
        group_map = {vg.index: vg.name for vg in mesh_obj.vertex_groups}
        m_verts = len(mesh_obj.data.vertices)
        m_unweighted = 0
        m_max_w = 0
        m_non_norm = 0
        for v in mesh_obj.data.vertices:
            active_weights = [
                g.weight
                for g in v.groups
                if g.group in group_map and group_map[g.group] in deform_names and g.weight > 1e-5
            ]
            count = len(active_weights)
            w_sum = sum(active_weights)
            if count == 0 or w_sum <= 1e-5:
                m_unweighted += 1
            if count > m_max_w:
                m_max_w = count
            if abs(w_sum - 1.0) > 1e-3:
                m_non_norm += 1

        total_vertices += m_verts
        unweighted_vertices += m_unweighted
        max_weights_per_vertex = max(max_weights_per_vertex, m_max_w)
        non_normalized_vertices += m_non_norm
        mesh_audits.append(
            {
                "mesh": mesh_obj.name,
                "vertices": m_verts,
                "unweighted_vertices": m_unweighted,
                "max_weights_per_vertex": m_max_w,
                "non_normalized_vertices": m_non_norm,
            }
        )

    # Symmetry check across X=0 plane
    sym_pairs = get_symmetry_pairs(expected_specs)
    max_sym_err = 0.0
    sym_errors: list[str] = []
    for left_name, right_name in sym_pairs:
        bl = bones.get(left_name)
        br = bones.get(right_name)
        if bl is None or br is None:
            sym_errors.append(f"Missing symmetry pair ({left_name}, {right_name})")
            continue
        head_err = math.sqrt(
            (bl.head_local.x + br.head_local.x) ** 2
            + (bl.head_local.y - br.head_local.y) ** 2
            + (bl.head_local.z - br.head_local.z) ** 2
        )
        tail_err = math.sqrt(
            (bl.tail_local.x + br.tail_local.x) ** 2
            + (bl.tail_local.y - br.tail_local.y) ** 2
            + (bl.tail_local.z - br.tail_local.z) ** 2
        )
        err = max(head_err, tail_err)
        max_sym_err = max(max_sym_err, err)
        if err > 1e-3:
            sym_errors.append(f"Pair ({left_name}, {right_name}) mirror error={err:.5f}m")

    passed = (
        not missing_required
        and not hierarchy_errors
        and not ik_errors
        and total_vertices > 0
        and unweighted_vertices == 0
        and max_weights_per_vertex <= 4
        and non_normalized_vertices == 0
        and not sym_errors
    )

    return RigAuditReport(
        armature_name=arm_obj.name,
        total_bones=len(bones),
        deform_bones=sum(1 for b in bones if b.use_deform),
        control_bones=sum(1 for b in bones if not b.use_deform),
        missing_required_bones=missing_required,
        hierarchy_valid=(len(hierarchy_errors) == 0),
        hierarchy_errors=hierarchy_errors,
        ik_setup_valid=(len(ik_errors) == 0),
        ik_errors=ik_errors,
        mesh_audits=mesh_audits,
        total_vertices=total_vertices,
        unweighted_vertices=unweighted_vertices,
        max_weights_per_vertex=max_weights_per_vertex,
        non_normalized_vertices=non_normalized_vertices,
        symmetry_pairs_checked=len(sym_pairs),
        max_symmetry_error_m=round(max_sym_err, 6),
        symmetry_errors=sym_errors,
        rigify_adapter_info=rigify_adapter_info,
        passed=passed,
        status="PASS" if passed else "FAIL",
    )


# ---------------------------------------------------------------------------
# Procedural Animation Generation, QA, and Preview Rendering
# ---------------------------------------------------------------------------


def _reset_pose_transforms(arm_obj: Any) -> None:
    """Reset all pose bone locations, rotations, and scales to rest pose."""
    for pb in arm_obj.pose.bones:
        pb.rotation_mode = "XYZ"
        pb.location = (0.0, 0.0, 0.0)
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)


def generate_action_clip(
    arm_obj: Any,
    action_spec: ActionSpec,
    *,
    root_motion: bool = True,
) -> tuple[Any, Any]:
    """Generate a Blender 5.3.1 slotted Action for `action_spec` on `arm_obj`."""
    bpy, _, _, _ = _require_bpy()
    _reset_pose_transforms(arm_obj)
    action, slot = ensure_slotted_action(arm_obj, action_spec.name, id_type="OBJECT")

    scene = bpy.context.scene
    scene.render.fps = action_spec.fps

    # Keyframe root motion track
    root_pb = arm_obj.pose.bones.get("root")
    if root_pb is not None:
        use_rm = bool(root_motion and action_spec.supports_root_motion)
        root_pb.location = (0.0, 0.0, 0.0)
        root_pb.keyframe_insert(data_path="location", frame=action_spec.frame_start)
        end_loc = action_spec.root_displacement_m if use_rm else (0.0, 0.0, 0.0)
        root_pb.location = end_loc
        root_pb.keyframe_insert(data_path="location", frame=action_spec.frame_end)
        root_pb.location = (0.0, 0.0, 0.0)

    # Keyframe body bone tracks
    for bone_name, keyframes in action_spec.bone_tracks.items():
        pb = arm_obj.pose.bones.get(bone_name)
        if pb is None:
            continue
        pb.rotation_mode = "XYZ"
        for kf in keyframes:
            frame = action_spec.frame_for_phase(kf.phase_t)
            pb.rotation_euler = tuple(math.radians(deg) for deg in kf.rotation_deg)
            pb.location = kf.location_m
            pb.keyframe_insert(data_path="rotation_euler", frame=frame)
            if any(abs(c) > 1e-8 for c in kf.location_m) or kf.phase_t in (0.0, 1.0):
                pb.keyframe_insert(data_path="location", frame=frame)

    action.use_frame_range = True
    action.frame_start = float(action_spec.frame_start)
    action.frame_end = float(action_spec.frame_end)
    action.use_cyclic = bool(action_spec.cyclic)
    set_action_interpolation(action, slot, interpolation="LINEAR")
    return action, slot


def audit_action_clip(
    arm_obj: Any,
    action: Any,
    slot: Any | None,
    action_spec: ActionSpec,
    *,
    root_motion: bool,
) -> AnimationQAReport:
    """Evaluate `action` across its frame range and verify transforms, loop, and root motion."""
    bpy, _, _, _ = _require_bpy()
    scene = bpy.context.scene
    anim = arm_obj.animation_data_create()
    anim.action = action
    if slot is not None and hasattr(anim, "action_slot"):
        anim.action_slot = slot

    fcurves = get_action_fcurves(action, slot)
    valid_range = action_spec.frame_end > action_spec.frame_start and len(fcurves) > 0

    non_nan = True
    start_pose: dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]] = {}
    end_pose: dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]] = {}
    root_start = (0.0, 0.0, 0.0)
    root_end = (0.0, 0.0, 0.0)
    min_rot: dict[str, list[float]] = {}
    max_rot: dict[str, list[float]] = {}

    for frame in range(action_spec.frame_start, action_spec.frame_end + 1):
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        for pb in arm_obj.pose.bones:
            for row in pb.matrix:
                for val in row:
                    if not math.isfinite(val):
                        non_nan = False
            rot = (float(pb.rotation_euler[0]), float(pb.rotation_euler[1]), float(pb.rotation_euler[2]))
            loc = (float(pb.location[0]), float(pb.location[1]), float(pb.location[2]))
            if pb.name not in min_rot:
                min_rot[pb.name] = list(rot)
                max_rot[pb.name] = list(rot)
            else:
                for idx in range(3):
                    min_rot[pb.name][idx] = min(min_rot[pb.name][idx], rot[idx])
                    max_rot[pb.name][idx] = max(max_rot[pb.name][idx], rot[idx])

            if frame == action_spec.frame_start:
                start_pose[pb.name] = (rot, loc)
                if pb.name == "root":
                    root_start = loc
            if frame == action_spec.frame_end:
                end_pose[pb.name] = (rot, loc)
                if pb.name == "root":
                    root_end = loc

    root_disp = [
        round(root_end[0] - root_start[0], 5),
        round(root_end[1] - root_start[1], 5),
        round(root_end[2] - root_start[2], 5),
    ]
    root_disp_norm = round(math.sqrt(sum(c * c for c in root_disp)), 5)

    # Check cyclic pose continuity across all body bones (excluding root translation when root_motion=True)
    loop_err = 0.0
    if action_spec.cyclic:
        for bname, (r0, l0) in start_pose.items():
            if bname == "root" and root_motion and action_spec.supports_root_motion:
                continue
            r1, l1 = end_pose[bname]
            for idx in range(3):
                loop_err = max(loop_err, abs(r1[idx] - r0[idx]), abs(l1[idx] - l0[idx]))
    loop_passed = (not action_spec.cyclic) or (loop_err <= 1e-3)

    max_pose_motion = 0.0
    for bname in min_rot:
        for idx in range(3):
            max_pose_motion = max(max_pose_motion, max_rot[bname][idx] - min_rot[bname][idx])

    errors: list[str] = []
    if not non_nan:
        errors.append("NaN or non-finite transform detected during evaluation")
    if not valid_range:
        errors.append("Invalid frame range or empty FCurves")
    if not loop_passed:
        errors.append(f"Cyclic loop discontinuity {loop_err:.6f} > 1e-3")
    if max_pose_motion <= 1e-3 and root_disp_norm <= 1e-3:
        errors.append("Clip exhibits zero skeletal motion")

    use_rm = bool(root_motion and action_spec.supports_root_motion)
    if use_rm and root_disp_norm <= 1e-3:
        errors.append("Root motion enabled but root displacement is zero")
    if not use_rm and root_disp_norm > 1e-4:
        errors.append(f"In-place mode expected zero root displacement, got {root_disp_norm}")

    passed = len(errors) == 0
    return AnimationQAReport(
        action_name=action_spec.name,
        frame_start=action_spec.frame_start,
        frame_end=action_spec.frame_end,
        fps=action_spec.fps,
        cyclic=action_spec.cyclic,
        root_motion_enabled=use_rm,
        fcurve_count=len(fcurves),
        non_nan_transforms=non_nan,
        valid_frame_range=valid_range,
        root_displacement_m=root_disp,
        root_displacement_norm_m=root_disp_norm,
        loop_continuity_error=round(loop_err, 6),
        loop_continuity_passed=loop_passed,
        max_pose_motion_rad=round(max_pose_motion, 5),
        passed=passed,
        status="PASS" if passed else "FAIL",
        errors=errors,
    )


def _ensure_preview_camera_and_lights(scene: Any, height_m: float = STANDARD_HEIGHT_M) -> Any:
    """Create or reuse a framing 3/4 camera and 3-point lighting for action preview renders."""
    bpy, _, _, (_, Vector) = _require_bpy()
    cam_obj = bpy.data.objects.get("AnimPreview_Camera")
    if cam_obj is None:
        cam_data = bpy.data.cameras.new("AnimPreview_Camera")
        cam_data.lens = 45.0
        cam_obj = bpy.data.objects.new("AnimPreview_Camera", cam_data)
        scene.collection.objects.link(cam_obj)

    scale = height_m / STANDARD_HEIGHT_M
    eye = Vector((1.8 * scale, -2.8 * scale, 1.15 * scale))
    target = Vector((0.0, 0.0, 0.90 * scale))
    cam_obj.location = eye
    cam_obj.rotation_euler = (target - eye).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam_obj

    if bpy.data.objects.get("AnimPreview_KeyLight") is None:
        light_data = bpy.data.lights.new(name="AnimPreview_KeyLight", type="SUN")
        light_data.energy = 2.5
        light_obj = bpy.data.objects.new("AnimPreview_KeyLight", light_data)
        scene.collection.objects.link(light_obj)
        light_obj.rotation_euler = (math.radians(48.0), math.radians(15.0), math.radians(-30.0))

    if bpy.data.objects.get("AnimPreview_FillLight") is None:
        fill_data = bpy.data.lights.new(name="AnimPreview_FillLight", type="AREA")
        fill_data.energy = 80.0
        fill_obj = bpy.data.objects.new("AnimPreview_FillLight", fill_data)
        scene.collection.objects.link(fill_obj)
        fill_obj.location = (-2.0 * scale, -2.0 * scale, 1.8 * scale)
        fill_obj.rotation_euler = (Vector((0, 0, 1.0 * scale)) - fill_obj.location).to_track_quat("-Z", "Y").to_euler()

    return cam_obj


def render_action_preview(
    scene: Any,
    arm_obj: Any,
    action: Any,
    slot: Any | None,
    frame: int,
    out_png: Path,
    *,
    height_m: float = STANDARD_HEIGHT_M,
    resolution: tuple[int, int] = (512, 512),
) -> Path:
    """Render a mid-action frame of `arm_obj` to `out_png` using `BLENDER_EEVEE`."""
    bpy, _, _, _ = _require_bpy()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    _ensure_preview_camera_and_lights(scene, height_m=height_m)

    anim = arm_obj.animation_data_create()
    anim.action = action
    if slot is not None and hasattr(anim, "action_slot"):
        anim.action_slot = slot
    scene.frame_set(frame)
    bpy.context.view_layer.update()

    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = resolution[0]
    scene.render.resolution_y = resolution[1]
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.filepath = str(out_png.resolve())
    bpy.ops.render.render(write_still=True, scene=scene.name)

    if not out_png.is_file() or out_png.stat().st_size <= 0:
        raise RuntimeError(f"Preview render failed to produce non-empty PNG: {out_png}")
    return out_png


# ---------------------------------------------------------------------------
# Facial Shape Keys (Blendshapes) & Procedural Lip-Sync / Expression Clip
# ---------------------------------------------------------------------------


def _gaussian_falloff(dx: float, dy: float, dz: float, radius: float) -> float:
    d2 = dx * dx + dy * dy + dz * dz
    r2 = radius * radius
    if d2 >= r2 * 4.0:
        return 0.0
    return math.exp(-d2 / max(r2, 1e-8))


def build_facial_shape_keys(head_mesh_obj: Any) -> dict[str, Any]:
    """Create `Basis` and all 13 required facial expression/viseme Shape Keys on `head_mesh_obj`."""
    if head_mesh_obj.type != "MESH":
        raise TypeError(f"Expected MESH object for facial shape keys, got {head_mesh_obj.type}")

    mesh = head_mesh_obj.data
    verts = mesh.vertices
    if not verts:
        raise ValueError(f"Head mesh {head_mesh_obj.name} has zero vertices")

    # Compute local bounding box so deformations adapt cleanly to isolated head or full-body meshes.
    xs = [v.co.x for v in verts]
    ys = [v.co.y for v in verts]
    zs = [v.co.z for v in verts]
    min_z, max_z = min(zs), max(zs)
    full_body_mode = (max_z - min_z) > 0.60
    if full_body_mode:
        head_z_cut = min_z + 0.84 * (max_z - min_z)
        head_verts = [v.co for v in verts if v.co.z >= head_z_cut]
        if len(head_verts) >= 12:
            xs = [c.x for c in head_verts]
            ys = [c.y for c in head_verts]
            zs = [c.z for c in head_verts]
            min_z, max_z = min(zs), max(zs)

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    cx = 0.5 * (min_x + max_x)
    cy = 0.5 * (min_y + max_y)
    cz = 0.5 * (min_z + max_z)
    rx = max(0.01, 0.5 * (max_x - min_x))
    ry = max(0.01, 0.5 * (max_y - min_y))
    rz = max(0.01, 0.5 * (max_z - min_z))

    # Clear existing shape keys for idempotent rebuild
    if mesh.shape_keys is not None:
        head_mesh_obj.shape_key_clear()

    head_mesh_obj.shape_key_add(name="Basis", from_mix=False)
    basis_coords = [v.co.copy() for v in verts]

    # Build normalized coordinates `(nx, ny, nz)` where front face is `ny < 0`, left is `nx > 0`.
    norm_coords = [((co.x - cx) / rx, (co.y - cy) / ry, (co.z - cz) / rz) for co in basis_coords]

    def _apply_offset(key_name: str, offset_fn: Any) -> float:
        kb = head_mesh_obj.shape_key_add(name=key_name, from_mix=False)
        max_delta = 0.0
        for idx, base in enumerate(basis_coords):
            nx, ny, nz = norm_coords[idx]
            if full_body_mode and nz < -1.15:
                kb.data[idx].co = (base.x, base.y, base.z)
                continue
            # Restrict facial expression deformation primarily to anterior hemisphere (`ny <= 0.15`)
            front_mask = max(0.0, min(1.0, (0.25 - ny) / 0.65))
            dx, dy, dz = offset_fn(nx, ny, nz)
            dx *= front_mask
            dy *= front_mask
            dz *= front_mask
            kb.data[idx].co = (base.x + dx, base.y + dy, base.z + dz)
            delta = math.sqrt(dx * dx + dy * dy + dz * dz)
            if delta > max_delta:
                max_delta = delta
        return max_delta

    def _eye_blink(side_sign: float) -> Any:
        def fn(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
            w = _gaussian_falloff(nx - 0.34 * side_sign, ny + 0.80, nz - 0.16, 0.28)
            return (0.0, 0.0, -0.016 * rz * 10.0 * w * 0.12)
        return fn

    def _jaw_open(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
        w = max(0.0, min(1.0, (-0.18 - nz) / 0.55)) * _gaussian_falloff(nx, ny + 0.72, nz + 0.42, 0.62)
        return (0.0, 0.012 * ry * w * 2.2, -0.032 * rz * w * 3.0)

    def _mouth_smile(side_sign: float) -> Any:
        def fn(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
            w = _gaussian_falloff(nx - 0.28 * side_sign, ny + 0.82, nz + 0.34, 0.30)
            return (0.014 * rx * side_sign * w * 2.2, 0.008 * ry * w * 1.5, 0.015 * rz * w * 2.2)
        return fn

    def _mouth_frown(side_sign: float) -> Any:
        def fn(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
            w = _gaussian_falloff(nx - 0.28 * side_sign, ny + 0.82, nz + 0.34, 0.30)
            return (-0.006 * rx * side_sign * w * 1.5, 0.005 * ry * w, -0.016 * rz * w * 2.2)
        return fn

    def _brow_inner_up(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
        w = _gaussian_falloff(nx, ny + 0.80, nz - 0.34, 0.34)
        return (0.0, -0.005 * ry * w, 0.016 * rz * w * 2.2)

    def _mouth_funnel(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
        w = _gaussian_falloff(nx, ny + 0.85, nz + 0.35, 0.32)
        return (-0.012 * nx * rx * w * 2.0, -0.018 * ry * w * 2.0, -0.010 * rz * w * 1.5)

    def _mouth_pucker(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
        w = _gaussian_falloff(nx, ny + 0.86, nz + 0.34, 0.30)
        return (-0.018 * nx * rx * w * 2.5, -0.022 * ry * w * 2.2, 0.0)

    def _viseme_aa(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
        w = _gaussian_falloff(nx, ny + 0.82, nz + 0.42, 0.46)
        return (0.0, 0.008 * ry * w * 1.5, -0.026 * rz * w * 2.8)

    def _viseme_oh(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
        w = _gaussian_falloff(nx, ny + 0.84, nz + 0.36, 0.36)
        return (-0.014 * nx * rx * w * 2.2, -0.016 * ry * w * 2.0, -0.016 * rz * w * 2.0)

    def _viseme_ee(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
        w = _gaussian_falloff(nx, ny + 0.84, nz + 0.34, 0.40)
        return (0.018 * (1.0 if nx >= 0 else -1.0) * rx * w * 1.8, 0.0, 0.008 * rz * w * 1.8)

    builders = {
        "eyeBlinkLeft": _eye_blink(1.0),
        "eyeBlinkRight": _eye_blink(-1.0),
        "jawOpen": _jaw_open,
        "mouthSmileLeft": _mouth_smile(1.0),
        "mouthSmileRight": _mouth_smile(-1.0),
        "mouthFrownLeft": _mouth_frown(1.0),
        "mouthFrownRight": _mouth_frown(-1.0),
        "browInnerUp": _brow_inner_up,
        "mouthFunnel": _mouth_funnel,
        "mouthPucker": _mouth_pucker,
        "viseme_AA": _viseme_aa,
        "viseme_OH": _viseme_oh,
        "viseme_EE": _viseme_ee,
    }

    per_key_deltas: dict[str, float] = {}
    for key_name in REQUIRED_FACIAL_SHAPE_KEYS:
        if key_name == "Basis":
            continue
        per_key_deltas[key_name] = round(_apply_offset(key_name, builders[key_name]), 6)

    return {
        "mesh": head_mesh_obj.name,
        "shape_keys": [kb.name for kb in mesh.shape_keys.key_blocks],
        "per_key_max_delta_m": per_key_deltas,
    }


def generate_facial_animation_clip(
    head_mesh_obj: Any,
    *,
    clip_name: str = "Facial_Expression_LipSync",
) -> tuple[Any, Any]:
    """Keyframe procedural blinking, expressions, and lip-sync visemes on `head_mesh_obj`."""
    shape_keys = head_mesh_obj.data.shape_keys
    if shape_keys is None:
        raise ValueError(f"Mesh {head_mesh_obj.name} has no shape_keys")

    action, slot = ensure_slotted_action(shape_keys, clip_name, id_type="KEY")
    for key_name, points in DEFAULT_FACIAL_CLIP_CURVES.items():
        kb = shape_keys.key_blocks.get(key_name)
        if kb is None:
            continue
        for frame, val in points:
            kb.value = float(val)
            kb.keyframe_insert(data_path="value", frame=frame)
        kb.value = 0.0

    action.use_frame_range = True
    action.frame_start = 1.0
    action.frame_end = 48.0
    set_action_interpolation(action, slot, interpolation="LINEAR")
    return action, slot


def audit_facial_blendshapes(
    head_mesh_obj: Any,
    *,
    clip_name: str = "Facial_Expression_LipSync",
) -> BlendshapeAuditReport:
    """Verify all 14 facial Shape Keys exist, have finite non-zero geometry deltas, and animate."""
    shape_keys = head_mesh_obj.data.shape_keys
    if shape_keys is None:
        return BlendshapeAuditReport(
            mesh_name=head_mesh_obj.name,
            present_shape_keys=[],
            missing_shape_keys=list(REQUIRED_FACIAL_SHAPE_KEYS),
            basis_is_first=False,
            per_key_max_delta_m={},
            zero_delta_keys=list(REQUIRED_FACIAL_SHAPE_KEYS[1:]),
            non_finite_keys=[],
            facial_clip_name=clip_name,
            facial_fcurve_count=0,
            animated_shape_keys=[],
            passed=False,
            status="FAIL",
            errors=["No shape_keys datablock found on head mesh"],
        )

    blocks = list(shape_keys.key_blocks)
    present_names = [kb.name for kb in blocks]
    missing = [name for name in REQUIRED_FACIAL_SHAPE_KEYS if name not in present_names]
    basis_is_first = bool(blocks and blocks[0].name == "Basis")

    basis_block = blocks[0] if blocks else None
    per_key_deltas: dict[str, float] = {}
    zero_delta_keys: list[str] = []
    non_finite_keys: list[str] = []

    if basis_block is not None:
        for kb in blocks[1:]:
            max_d = 0.0
            finite_ok = True
            for i, item in enumerate(kb.data):
                bco = basis_block.data[i].co
                dx = item.co.x - bco.x
                dy = item.co.y - bco.y
                dz = item.co.z - bco.z
                if not (math.isfinite(dx) and math.isfinite(dy) and math.isfinite(dz)):
                    finite_ok = False
                    break
                d = math.sqrt(dx * dx + dy * dy + dz * dz)
                if d > max_d:
                    max_d = d
            per_key_deltas[kb.name] = round(max_d, 6)
            if not finite_ok:
                non_finite_keys.append(kb.name)
            elif max_d <= 1e-5:
                zero_delta_keys.append(kb.name)

    anim = shape_keys.animation_data
    fcurve_count = 0
    animated_keys: list[str] = []
    if anim is not None and anim.action is not None:
        slot = getattr(anim, "action_slot", None)
        fcurves = get_action_fcurves(anim.action, slot)
        fcurve_count = len(fcurves)
        for fc in fcurves:
            # data_path looks like `key_blocks["eyeBlinkLeft"].value`
            if 'key_blocks["' in fc.data_path:
                kname = fc.data_path.split('key_blocks["', 1)[1].split('"]', 1)[0]
                if kname not in animated_keys:
                    animated_keys.append(kname)

    errors: list[str] = []
    if missing:
        errors.append(f"Missing shape keys: {missing}")
    if not basis_is_first:
        errors.append("Basis must be the first shape key (index 0)")
    if zero_delta_keys:
        errors.append(f"Zero-delta shape keys found: {zero_delta_keys}")
    if non_finite_keys:
        errors.append(f"Non-finite coordinates in shape keys: {non_finite_keys}")
    if fcurve_count == 0 or not animated_keys:
        errors.append("Facial animation clip produced no shape-key FCurves")

    passed = len(errors) == 0
    return BlendshapeAuditReport(
        mesh_name=head_mesh_obj.name,
        present_shape_keys=present_names,
        missing_shape_keys=missing,
        basis_is_first=basis_is_first,
        per_key_max_delta_m=per_key_deltas,
        zero_delta_keys=zero_delta_keys,
        non_finite_keys=non_finite_keys,
        facial_clip_name=clip_name,
        facial_fcurve_count=fcurve_count,
        animated_shape_keys=animated_keys,
        passed=passed,
        status="PASS" if passed else "FAIL",
        errors=errors,
    )


# ---------------------------------------------------------------------------
# End-to-End Blender Task Runner
# ---------------------------------------------------------------------------


_IGNORED_MESH_PREFIXES = ("PHYS_", "WGT-", "WGT_", "CTRL_", "ICS_", "HP_")
_IGNORED_MESH_EXACT = {"Character_HighPoly"}


def _discover_character_meshes() -> list[Any]:
    """Collect character MESH objects from the current scene, excluding physics/rig helpers."""
    bpy, _, _, _ = _require_bpy()
    meshes: list[Any] = []
    for obj in bpy.data.objects:
        if obj.type != "MESH" or len(obj.data.vertices) == 0:
            continue
        if obj.name in _IGNORED_MESH_EXACT:
            continue
        if any(obj.name.startswith(prefix) for prefix in _IGNORED_MESH_PREFIXES):
            continue
        meshes.append(obj)
    return meshes


def _select_head_mesh(meshes: Sequence[Any]) -> Any:
    """Pick the head mesh (`Head_Base` / `*Head*` / `Character_LOD0` / first mesh)."""
    for exact in ("Head_Base", "Hero_Head"):
        for obj in meshes:
            if obj.name == exact:
                return obj
    for obj in meshes:
        if "head" in obj.name.lower():
            return obj
    for obj in meshes:
        if obj.name == "Character_LOD0":
            return obj
    return meshes[0]


def _measure_meshes_z_span(meshes: Sequence[Any]) -> tuple[float, float]:
    """Compute world-space `(min_z, max_z)` across `meshes`."""
    _, _, _, (_, Vector) = _require_bpy()
    min_z = float("inf")
    max_z = float("-inf")
    for obj in meshes:
        mat = obj.matrix_world
        for corner in obj.bound_box:
            wz = (mat @ Vector(corner)).z
            min_z = min(min_z, wz)
            max_z = max(max_z, wz)
    if not (math.isfinite(min_z) and math.isfinite(max_z)) or max_z <= min_z:
        return 0.0, STANDARD_HEIGHT_M
    return min_z, max_z


def execute_rig_and_anim_config(config: dict[str, Any]) -> dict[str, Any]:
    """Run full rigging, optional Rigify adapter, animation, facial Blendshapes, and QA in Blender."""
    bpy, _, _, _ = _require_bpy()
    out_dir = Path(config["output_dir"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    character_name = str(config.get("character_name", "Hero"))
    height_m = float(config.get("height_m", STANDARD_HEIGHT_M))
    include_fingers = bool(config.get("include_fingers", True))
    root_motion = bool(config.get("root_motion", True))
    use_rigify_adapter = bool(config.get("use_rigify_adapter", False))
    action_names = config.get("actions")
    preview_actions = set(config.get("preview_actions", ["Idle", "Walk", "Attack", "Death"]))
    ik_influence = float(config.get("ik_influence", 0.0))
    source_blend_raw = config.get("source_blend")
    output_blend_raw = config.get("output_blend")

    if source_blend_raw:
        src_blend = Path(source_blend_raw).resolve()
        if not src_blend.is_file():
            raise FileNotFoundError(f"source_blend does not exist: {src_blend}")
        current_path = Path(bpy.data.filepath).resolve() if bpy.data.filepath else None
        if current_path != src_blend:
            bpy.ops.wm.open_mainfile(filepath=str(src_blend))

    scene = bpy.context.scene
    col = bpy.data.collections.get(f"{character_name}_RigAnim")
    if col is None:
        col = bpy.data.collections.new(f"{character_name}_RigAnim")
        scene.collection.children.link(col)

    # 1. Build or locate character meshes
    z_offset = 0.0
    if source_blend_raw:
        skin_meshes = _discover_character_meshes()
        if not skin_meshes:
            raise RuntimeError(f"No character MESH objects found in source_blend: {source_blend_raw}")
        head_obj = _select_head_mesh(skin_meshes)
        if config.get("auto_fit_height", True):
            min_z, max_z = _measure_meshes_z_span(skin_meshes)
            measured_h = max_z - min_z
            if 0.5 <= measured_h <= 4.0:
                height_m = measured_h
                z_offset = min_z if abs(min_z) > 0.02 else 0.0
    else:
        meshes = build_humanoid_character_meshes(
            character_name=character_name, height_m=height_m, collection=col
        )
        skin_meshes = [meshes["body"], meshes["head"]]
        head_obj = meshes["head"]

    # 2. Create skeleton + IK/FK constraints + automatic skinning
    specs = build_humanoid_skeleton_spec(
        height_m=height_m, include_fingers=include_fingers, include_ik_controls=True
    )
    if abs(z_offset) > 1e-5:
        specs = [
            BoneSpec(
                name=s.name,
                parent=s.parent,
                head=(s.head[0], s.head[1], s.head[2] + z_offset),
                tail=(s.tail[0], s.tail[1], s.tail[2] + z_offset),
                roll=s.roll,
                use_deform=s.use_deform,
                use_connect=s.use_connect,
                category=s.category,
                ue5_name=s.ue5_name,
                unity_humanoid_bone=s.unity_humanoid_bone,
                rigify_def_name=s.rigify_def_name,
            )
            for s in specs
        ]

    arm_obj = create_game_armature(specs, name=f"{character_name}_Armature", collection=col)
    ik_info = setup_ik_fk_constraints(arm_obj, ik_influence=ik_influence)
    skin_info = bind_meshes_with_auto_weights(arm_obj, skin_meshes)

    rigify_info = None
    if use_rigify_adapter:
        rigify_info = build_rigify_game_adapter(height_m=height_m, collection=col)

    rig_report = audit_rig(
        arm_obj, skin_meshes, specs, rigify_adapter_info=rigify_info
    )

    # 3. Export retarget mapping & state machine JSONs
    retarget_path = export_retarget_mapping_json(
        out_dir / "retarget_bone_mapping.json", include_fingers=include_fingers
    )
    action_specs = get_all_action_specs(action_names)
    state_machine_path = export_state_machine_json(
        out_dir / "animation_state_machine.json", actions=action_specs
    )

    # 4. Generate & audit all requested animation clips + preview renders
    anim_reports: list[dict[str, Any]] = []
    preview_images: dict[str, str] = {}
    generated_actions: dict[str, tuple[Any, Any]] = {}
    for spec in action_specs:
        act, slot = generate_action_clip(arm_obj, spec, root_motion=root_motion)
        generated_actions[spec.name] = (act, slot)
        qa = audit_action_clip(arm_obj, act, slot, spec, root_motion=root_motion)
        if config.get("render_previews", True) and spec.name in preview_actions:
            mid_frame = (spec.frame_start + spec.frame_end) // 2
            png_path = out_dir / f"anim_{spec.name.lower()}.png"
            render_action_preview(
                scene, arm_obj, act, slot, mid_frame, png_path, height_m=height_m
            )
            qa.preview_image = str(png_path)
            preview_images[spec.name] = str(png_path)
        anim_reports.append(qa.to_dict())

    # Optional in-place comparison clip when root_motion=True and Walk is present
    in_place_walk_report = None
    if root_motion and "Walk" in generated_actions and config.get("verify_inplace_toggle", True):
        walk_spec = get_all_action_specs(["Walk"])[0]
        inplace_spec = ActionSpec(
            name="Walk_InPlace",
            frame_start=walk_spec.frame_start,
            frame_end=walk_spec.frame_end,
            fps=walk_spec.fps,
            cyclic=walk_spec.cyclic,
            supports_root_motion=walk_spec.supports_root_motion,
            root_displacement_m=walk_spec.root_displacement_m,
            description="In-place walk verification clip.",
            bone_tracks=walk_spec.bone_tracks,
        )
        act_ip, slot_ip = generate_action_clip(arm_obj, inplace_spec, root_motion=False)
        in_place_walk_report = audit_action_clip(
            arm_obj, act_ip, slot_ip, inplace_spec, root_motion=False
        ).to_dict()

    # Re-bind primary Walk or Idle action so reopened .blend starts on a clean clip
    default_clip_name = "Walk" if "Walk" in generated_actions else action_specs[0].name
    default_act, default_slot = generated_actions[default_clip_name]
    arm_obj.animation_data.action = default_act
    if default_slot is not None and hasattr(arm_obj.animation_data, "action_slot"):
        arm_obj.animation_data.action_slot = default_slot

    # 5. Facial Blendshapes & lip-sync clip
    build_facial_shape_keys(head_obj)
    generate_facial_animation_clip(head_obj, clip_name="Facial_Expression_LipSync")
    blendshape_report = audit_facial_blendshapes(
        head_obj, clip_name="Facial_Expression_LipSync"
    )
    lod0_obj = next((m for m in skin_meshes if m.name == "Character_LOD0"), None)
    if lod0_obj is not None and lod0_obj is not head_obj:
        build_facial_shape_keys(lod0_obj)

    # 6. Save .blend & structured JSON report
    if output_blend_raw:
        blend_path = Path(output_blend_raw).resolve()
        blend_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        blend_path = out_dir / f"{character_name.lower()}_rigged_animated.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), copy=False)

    all_anims_passed = all(rep["passed"] for rep in anim_reports)
    if in_place_walk_report is not None:
        all_anims_passed = all_anims_passed and bool(in_place_walk_report["passed"])
    overall_passed = rig_report.passed and all_anims_passed and blendshape_report.passed

    summary = {
        "status": "PASS" if overall_passed else "FAIL",
        "blender_version": bpy.app.version_string,
        "source_blend": str(Path(source_blend_raw).resolve()) if source_blend_raw else None,
        "blend_path": str(blend_path),
        "skinned_mesh_names": [m.name for m in skin_meshes],
        "head_mesh_name": head_obj.name,
        "ik_info": ik_info,
        "skin_info": skin_info,
        "retarget_map_path": str(retarget_path),
        "state_machine_path": str(state_machine_path),
        "rig_audit": rig_report.to_dict(),
        "animation_reports": anim_reports,
        "in_place_walk_audit": in_place_walk_report,
        "blendshape_audit": blendshape_report.to_dict(),
        "preview_images": preview_images,
    }
    report_path = out_dir / "rig_animation_report.json"
    report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def _parse_cli_args() -> argparse.Namespace:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="Headless Blender Rigging & Animation runner")
    parser.add_argument("--config", required=True, help="Path to JSON task configuration")
    return parser.parse_args(argv)


def main() -> int:
    """CLI entrypoint when invoked directly by Blender `--python`."""
    args = _parse_cli_args()
    cfg_path = Path(args.config).resolve()
    config = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    summary = execute_rig_and_anim_config(config)
    print("BMC_RIG_ANIM_STATUS=" + summary["status"])
    return 0 if summary["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
