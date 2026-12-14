"""Blender 5.3.1 offline physics execution and ragdoll proxy generation.

This module can be imported safely on host Python (without ``bpy``) to inspect
types/configs, and executed directly inside Blender 5.3.1 via
``BlenderRunner.run_blender_script(Path(__file__), script_args=[...])``.

All Blender simulation/constraint/QA outputs are explicitly tagged with
``simulation_domain = "BLENDER_OFFLINE"``, while engine-facing ragdoll and
runtime specs carry ``simulation_domain = "ENGINE_RUNTIME_SPEC"``.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from game_character.physics_engine.specs import (  # noqa: E402
    BLENDER_OFFLINE_DOMAIN,
    DEFAULT_HUMANOID_ROM_LIMITS,
    BalanceContactReport,
    ClothBakeReport,
    ClothOfflineConfig,
    HairPhysicsReport,
    HairProxyOfflineConfig,
    InterpenetrationReport,
    JointConstraintReport,
    JointROMLimit,
    PhysicsPipelineReport,
    RagdollCapsuleSpec,
    RagdollSpec,
    build_cloth_runtime_spec,
    build_default_anim_physics_blend_profile,
    build_hair_runtime_spec,
    write_json_file,
)

try:  # pragma: no cover - imported inside Blender runtime
    import bmesh
    import bpy
    from mathutils import Euler, Matrix, Vector
    from mathutils.bvhtree import BVHTree

    HAS_BPY = True
except ImportError:  # pragma: no cover - host Python path
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
    Euler = Matrix = Vector = BVHTree = None  # type: ignore[assignment]
    HAS_BPY = False


_RAGDOLL_BONE_DEFAULTS: tuple[dict[str, Any], ...] = (
    {"bone": "pelvis", "parent": None, "radius_ratio": 0.45, "min_r": 0.08, "mass_frac": 0.16, "s1": 25.0, "s2": 25.0, "tw": 15.0},
    {"bone": "spine_01", "parent": "pelvis", "radius_ratio": 0.42, "min_r": 0.08, "mass_frac": 0.11, "s1": 25.0, "s2": 20.0, "tw": 20.0},
    {"bone": "spine_02", "parent": "spine_01", "radius_ratio": 0.42, "min_r": 0.08, "mass_frac": 0.11, "s1": 25.0, "s2": 20.0, "tw": 20.0},
    {"bone": "spine_03", "parent": "spine_02", "radius_ratio": 0.45, "min_r": 0.09, "mass_frac": 0.12, "s1": 25.0, "s2": 20.0, "tw": 15.0},
    {"bone": "head", "parent": "spine_03", "radius_ratio": 0.42, "min_r": 0.075, "mass_frac": 0.07, "s1": 35.0, "s2": 35.0, "tw": 30.0},
    {"bone": "upperarm_l", "parent": "spine_03", "radius_ratio": 0.22, "min_r": 0.045, "mass_frac": 0.03, "s1": 65.0, "s2": 55.0, "tw": 35.0},
    {"bone": "lowerarm_l", "parent": "upperarm_l", "radius_ratio": 0.18, "min_r": 0.038, "mass_frac": 0.022, "s1": 65.0, "s2": 10.0, "tw": 15.0},
    {"bone": "hand_l", "parent": "lowerarm_l", "radius_ratio": 0.28, "min_r": 0.028, "mass_frac": 0.008, "s1": 35.0, "s2": 35.0, "tw": 15.0},
    {"bone": "upperarm_r", "parent": "spine_03", "radius_ratio": 0.22, "min_r": 0.045, "mass_frac": 0.03, "s1": 65.0, "s2": 55.0, "tw": 35.0},
    {"bone": "lowerarm_r", "parent": "upperarm_r", "radius_ratio": 0.18, "min_r": 0.038, "mass_frac": 0.022, "s1": 65.0, "s2": 10.0, "tw": 15.0},
    {"bone": "hand_r", "parent": "lowerarm_r", "radius_ratio": 0.28, "min_r": 0.028, "mass_frac": 0.008, "s1": 35.0, "s2": 35.0, "tw": 15.0},
    {"bone": "thigh_l", "parent": "pelvis", "radius_ratio": 0.22, "min_r": 0.06, "mass_frac": 0.09, "s1": 55.0, "s2": 45.0, "tw": 25.0},
    {"bone": "calf_l", "parent": "thigh_l", "radius_ratio": 0.16, "min_r": 0.045, "mass_frac": 0.05, "s1": 65.0, "s2": 8.0, "tw": 10.0},
    {"bone": "foot_l", "parent": "calf_l", "radius_ratio": 0.25, "min_r": 0.035, "mass_frac": 0.015, "s1": 30.0, "s2": 20.0, "tw": 15.0},
    {"bone": "thigh_r", "parent": "pelvis", "radius_ratio": 0.22, "min_r": 0.06, "mass_frac": 0.09, "s1": 55.0, "s2": 45.0, "tw": 25.0},
    {"bone": "calf_r", "parent": "thigh_r", "radius_ratio": 0.16, "min_r": 0.045, "mass_frac": 0.05, "s1": 65.0, "s2": 8.0, "tw": 10.0},
    {"bone": "foot_r", "parent": "calf_r", "radius_ratio": 0.25, "min_r": 0.035, "mass_frac": 0.015, "s1": 30.0, "s2": 20.0, "tw": 15.0},
)


def _require_bpy() -> None:
    if not HAS_BPY:
        raise RuntimeError("blender_physics functions requiring bpy must execute inside Blender")


def _resolve_bone_name(armature_obj: Any, canonical: str, aliases: Sequence[str] = ()) -> str | None:
    bones = armature_obj.data.bones
    candidates = [canonical, *aliases]
    lower_map = {b.name.lower(): b.name for b in bones}
    for cand in candidates:
        if cand in bones:
            return cand
        match = lower_map.get(cand.lower())
        if match:
            return match
    return None


def _ensure_top_pin_group(mesh_obj: Any, group_name: str, top_fraction: float = 0.15) -> tuple[int, int]:
    """Ensure a pin vertex group exists and return (pinned_count, free_count)."""
    vg = mesh_obj.vertex_groups.get(group_name)
    if vg is not None and len(mesh_obj.data.vertices) > 0:
        pinned = 0
        for v in mesh_obj.data.vertices:
            for g in v.groups:
                if g.group == vg.index and g.weight > 0.5:
                    pinned += 1
                    break
        if pinned > 0:
            return pinned, max(0, len(mesh_obj.data.vertices) - pinned)
    else:
        vg = mesh_obj.vertex_groups.new(name=group_name)

    verts = mesh_obj.data.vertices
    if not verts:
        return 0, 0
    world_zs = [(mesh_obj.matrix_world @ v.co).z for v in verts]
    z_min, z_max = min(world_zs), max(world_zs)
    span = max(z_max - z_min, 1e-6)
    threshold = z_max - span * top_fraction

    pinned_indices = [v.index for v, wz in zip(verts, world_zs) if wz >= threshold - 1e-5]
    if not pinned_indices:
        max_idx = max(range(len(verts)), key=lambda i: world_zs[i])
        pinned_indices = [max_idx]

    vg.add(pinned_indices, 1.0, "REPLACE")
    return len(pinned_indices), len(verts) - len(pinned_indices)


def _ensure_collision_modifier(obj: Any, thickness_outer: float = 0.015) -> None:
    col_mod = next((m for m in obj.modifiers if m.type == "COLLISION"), None)
    if col_mod is None:
        col_mod = obj.modifiers.new(name="BodyCollision", type="COLLISION")
    if hasattr(obj, "collision") and obj.collision is not None:
        obj.collision.use = True
        obj.collision.thickness_outer = thickness_outer
        obj.collision.cloth_friction = 5.0


def _capture_evaluated_world_verts(mesh_obj: Any) -> list[tuple[float, float, float]]:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    eval_obj = mesh_obj.evaluated_get(depsgraph)
    eval_mesh = eval_obj.to_mesh()
    try:
        mat = eval_obj.matrix_world.copy()
        return [tuple((mat @ v.co)[:]) for v in eval_mesh.vertices]
    finally:
        eval_obj.to_mesh_clear()


def _pinned_vertex_indices(mesh_obj: Any, group_name: str) -> set[int]:
    vg = mesh_obj.vertex_groups.get(group_name)
    if vg is None:
        return set()
    pinned: set[int] = set()
    for v in mesh_obj.data.vertices:
        for g in v.groups:
            if g.group == vg.index and g.weight > 0.5:
                pinned.add(v.index)
                break
    return pinned


def setup_and_bake_cloth(
    cloth_obj: Any,
    collider_objs: Sequence[Any],
    config: ClothOfflineConfig | None = None,
    *,
    create_wind: bool = True,
) -> ClothBakeReport:
    """Configure Blender 5.3.1 CLOTH + COLLISION + optional WIND and step frames."""
    _require_bpy()
    cfg = config or ClothOfflineConfig()
    warnings: list[str] = []

    pinned_count, free_count = _ensure_top_pin_group(cloth_obj, cfg.pin_group_name)
    if free_count == 0:
        warnings.append("All cloth vertices were pinned; free deformation may be zero")

    for col in collider_objs:
        _ensure_collision_modifier(col, thickness_outer=cfg.collider_thickness_outer_m)

    scene = bpy.context.scene
    scene.frame_start = min(scene.frame_start, cfg.frame_start)
    scene.frame_end = max(scene.frame_end, cfg.frame_end)

    # Capture un-simulated reference geometry at frame_end before adding CLOTH
    # so character animation / armature motion does not masquerade as pin drift.
    existing = next((m for m in cloth_obj.modifiers if m.type == "CLOTH"), None)
    if existing is not None:
        cloth_obj.modifiers.remove(existing)

    scene.frame_set(cfg.frame_end)
    bpy.context.view_layer.update()
    ref_verts_end = _capture_evaluated_world_verts(cloth_obj)

    cloth_mod = cloth_obj.modifiers.new(name="ClothSim", type="CLOTH")
    settings = cloth_mod.settings
    settings.vertex_group_mass = cfg.pin_group_name
    settings.mass = cfg.mass_kg
    settings.quality = cfg.quality
    settings.tension_stiffness = cfg.tension_stiffness
    settings.compression_stiffness = cfg.compression_stiffness
    settings.shear_stiffness = cfg.shear_stiffness
    settings.bending_stiffness = cfg.bending_stiffness
    settings.air_damping = cfg.air_damping

    col_settings = cloth_mod.collision_settings
    col_settings.use_collision = True
    col_settings.distance_min = cfg.distance_min_m
    col_settings.use_self_collision = cfg.use_self_collision
    col_settings.self_distance_min = cfg.self_distance_min_m

    if hasattr(cloth_mod, "point_cache") and cloth_mod.point_cache is not None:
        cloth_mod.point_cache.frame_start = cfg.frame_start
        cloth_mod.point_cache.frame_end = cfg.frame_end

    wind_name: str | None = None
    if create_wind and abs(cfg.wind_strength) > 1e-6:
        existing_wind = bpy.data.objects.get("Physics_Cloth_Wind")
        if existing_wind is None:
            bpy.ops.object.effector_add(type="WIND", location=(0.0, -0.8, 1.1))
            wind_obj = bpy.context.active_object
            wind_obj.name = "Physics_Cloth_Wind"
        else:
            wind_obj = existing_wind
        wind_obj.rotation_euler = Euler(cfg.wind_direction_euler_rad, "XYZ")
        wind_obj.field.strength = cfg.wind_strength
        wind_obj.field.noise = 1.5
        wind_name = wind_obj.name

    for frame in range(cfg.frame_start, cfg.frame_end + 1):
        scene.frame_set(frame)
        bpy.context.view_layer.update()

    final_verts = _capture_evaluated_world_verts(cloth_obj)
    pinned_indices = _pinned_vertex_indices(cloth_obj, cfg.pin_group_name)

    displacements: list[float] = []
    pinned_disps: list[float] = []
    all_finite = True
    for idx, (p0, p1) in enumerate(zip(ref_verts_end, final_verts)):
        if not (all(math.isfinite(c) for c in p0) and all(math.isfinite(c) for c in p1)):
            all_finite = False
            continue
        dist = math.sqrt((p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2 + (p1[2] - p0[2]) ** 2)
        displacements.append(dist)
        if idx in pinned_indices:
            pinned_disps.append(dist)

    max_disp = max(displacements) if displacements else 0.0
    mean_disp = sum(displacements) / len(displacements) if displacements else 0.0
    pinned_max_disp = max(pinned_disps) if pinned_disps else 0.0

    non_zero = max_disp >= cfg.min_free_displacement_m
    pinned_stable = pinned_max_disp <= cfg.max_pin_drift_m
    if not all_finite:
        warnings.append("Non-finite vertex positions detected during cloth bake")
    if not non_zero:
        warnings.append(f"Cloth displacement {max_disp:.6f}m below minimum {cfg.min_free_displacement_m:.6f}m")
    if not pinned_stable:
        warnings.append(f"Pinned vertex drift {pinned_max_disp:.6f}m exceeded {cfg.max_pin_drift_m:.6f}m")

    status = "PASS" if (all_finite and non_zero and pinned_stable) else "FAIL"
    return ClothBakeReport(
        status=status,
        cloth_object=cloth_obj.name,
        collider_objects=[c.name for c in collider_objs],
        wind_object=wind_name,
        pin_group_name=cfg.pin_group_name,
        pinned_vertex_count=pinned_count,
        free_vertex_count=free_count,
        frame_start=cfg.frame_start,
        frame_end=cfg.frame_end,
        max_displacement_m=round(max_disp, 6),
        mean_displacement_m=round(mean_disp, 6),
        pinned_max_displacement_m=round(pinned_max_disp, 6),
        all_vertices_finite=all_finite,
        non_zero_deformation=non_zero,
        pinned_stable=pinned_stable,
        warnings=warnings,
        simulation_domain=BLENDER_OFFLINE_DOMAIN,
    )


def setup_and_bake_hair_proxy(
    hair_obj: Any,
    collider_objs: Sequence[Any],
    config: HairProxyOfflineConfig | None = None,
) -> HairPhysicsReport:
    """Configure Blender 5.3.1 offline hair card/strand proxy CLOTH simulation."""
    _require_bpy()
    cfg = config or HairProxyOfflineConfig()
    warnings: list[str] = []

    pinned_count, free_count = _ensure_top_pin_group(hair_obj, cfg.pin_group_name, top_fraction=0.22)
    for col in collider_objs:
        _ensure_collision_modifier(col, thickness_outer=0.012)

    existing = next((m for m in hair_obj.modifiers if m.type == "CLOTH"), None)
    if existing is not None:
        hair_obj.modifiers.remove(existing)

    scene = bpy.context.scene
    scene.frame_set(cfg.frame_end)
    bpy.context.view_layer.update()
    ref_verts_end = _capture_evaluated_world_verts(hair_obj)

    cloth_mod = hair_obj.modifiers.new(name="HairProxyCloth", type="CLOTH")
    settings = cloth_mod.settings
    settings.vertex_group_mass = cfg.pin_group_name
    settings.mass = cfg.mass_kg
    settings.quality = cfg.quality
    settings.tension_stiffness = cfg.tension_stiffness
    settings.bending_stiffness = cfg.bending_stiffness
    settings.air_damping = cfg.air_damping

    cloth_mod.collision_settings.use_collision = True
    cloth_mod.collision_settings.distance_min = cfg.distance_min_m

    if hasattr(cloth_mod, "point_cache") and cloth_mod.point_cache is not None:
        cloth_mod.point_cache.frame_start = cfg.frame_start
        cloth_mod.point_cache.frame_end = cfg.frame_end

    for frame in range(cfg.frame_start, cfg.frame_end + 1):
        scene.frame_set(frame)
        bpy.context.view_layer.update()

    final_verts = _capture_evaluated_world_verts(hair_obj)
    pinned_indices = _pinned_vertex_indices(hair_obj, cfg.pin_group_name)

    displacements: list[float] = []
    pinned_disps: list[float] = []
    all_finite = True
    for idx, (p0, p1) in enumerate(zip(ref_verts_end, final_verts)):
        if not (all(math.isfinite(c) for c in p0) and all(math.isfinite(c) for c in p1)):
            all_finite = False
            continue
        dist = math.sqrt((p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2 + (p1[2] - p0[2]) ** 2)
        displacements.append(dist)
        if idx in pinned_indices:
            pinned_disps.append(dist)

    max_disp = max(displacements) if displacements else 0.0
    pinned_max_disp = max(pinned_disps) if pinned_disps else 0.0
    non_zero = max_disp >= cfg.min_tip_displacement_m
    pinned_stable = pinned_max_disp <= cfg.max_pin_drift_m

    if not all_finite:
        warnings.append("Non-finite vertex positions detected during hair proxy bake")
    if not non_zero:
        warnings.append(f"Hair proxy displacement {max_disp:.6f}m below {cfg.min_tip_displacement_m:.6f}m")
    if not pinned_stable:
        warnings.append(f"Hair root drift {pinned_max_disp:.6f}m exceeded {cfg.max_pin_drift_m:.6f}m")

    status = "PASS" if (all_finite and non_zero and pinned_stable) else "FAIL"
    return HairPhysicsReport(
        status=status,
        hair_object=hair_obj.name,
        collider_objects=[c.name for c in collider_objs],
        pin_group_name=cfg.pin_group_name,
        pinned_vertex_count=pinned_count,
        free_vertex_count=free_count,
        frame_start=cfg.frame_start,
        frame_end=cfg.frame_end,
        max_displacement_m=round(max_disp, 6),
        pinned_max_displacement_m=round(pinned_max_disp, 6),
        all_vertices_finite=all_finite,
        non_zero_deformation=non_zero,
        pinned_stable=pinned_stable,
        warnings=warnings,
        simulation_domain=BLENDER_OFFLINE_DOMAIN,
    )


def apply_humanoid_joint_constraints(
    armature_obj: Any,
    rom_limits: Sequence[JointROMLimit] = DEFAULT_HUMANOID_ROM_LIMITS,
) -> JointConstraintReport:
    """Apply anatomical LIMIT_ROTATION constraints to knees, elbows, spine, and neck."""
    _require_bpy()
    bpy.context.view_layer.objects.active = armature_obj
    if armature_obj.mode != "POSE":
        bpy.ops.object.mode_set(mode="POSE")

    applied_bones: list[str] = []
    missing_bones: list[str] = []
    details: list[dict[str, Any]] = []
    warnings: list[str] = []

    try:
        for spec in rom_limits:
            resolved = _resolve_bone_name(armature_obj, spec.bone_name, spec.aliases)
            if resolved is None:
                missing_bones.append(spec.bone_name)
                continue
            pbone = armature_obj.pose.bones.get(resolved)
            if pbone is None:
                missing_bones.append(spec.bone_name)
                continue

            cname = f"ROM_{resolved}"
            for existing in list(pbone.constraints):
                if existing.name == cname and existing.type == "LIMIT_ROTATION":
                    pbone.constraints.remove(existing)

            con = pbone.constraints.new(type="LIMIT_ROTATION")
            con.name = cname
            con.owner_space = spec.owner_space
            con.use_transform_limit = True

            con.use_limit_x = spec.use_limit_x
            con.min_x = math.radians(spec.min_x_deg)
            con.max_x = math.radians(spec.max_x_deg)

            con.use_limit_y = spec.use_limit_y
            con.min_y = math.radians(spec.min_y_deg)
            con.max_y = math.radians(spec.max_y_deg)

            con.use_limit_z = spec.use_limit_z
            con.min_z = math.radians(spec.min_z_deg)
            con.max_z = math.radians(spec.max_z_deg)

            applied_bones.append(resolved)
            details.append(
                {
                    "bone_name": resolved,
                    "joint_group": spec.joint_group,
                    "constraint_name": cname,
                    "x_deg": [spec.min_x_deg, spec.max_x_deg],
                    "y_deg": [spec.min_y_deg, spec.max_y_deg],
                    "z_deg": [spec.min_z_deg, spec.max_z_deg],
                    "is_valid": bool(con.is_valid),
                }
            )
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")

    if missing_bones:
        warnings.append(f"ROM target bones absent from armature: {missing_bones}")

    status = "PASS" if applied_bones else "FAIL"
    return JointConstraintReport(
        status=status,
        armature_name=armature_obj.name,
        applied_bones=applied_bones,
        missing_bones=missing_bones,
        constraint_details=details,
        warnings=warnings,
        simulation_domain=BLENDER_OFFLINE_DOMAIN,
    )


def _segment_distance(a0: Vector, a1: Vector, b0: Vector, b1: Vector) -> float:
    """Compute minimum distance between two 3D line segments [a0,a1] and [b0,b1]."""
    u = a1 - a0
    v = b1 - b0
    w = a0 - b0
    a = u.dot(u)
    b = u.dot(v)
    c = v.dot(v)
    d = u.dot(w)
    e = v.dot(w)
    denom = a * c - b * b

    s_n, s_d = 0.0, denom
    t_n, t_d = 0.0, denom

    if denom < 1e-8:
        s_n = 0.0
        s_d = 1.0
        t_n = e
        t_d = c
    else:
        s_n = b * e - c * d
        t_n = a * e - b * d
        if s_n < 0.0:
            s_n = 0.0
            t_n = e
            t_d = c
        elif s_n > s_d:
            s_n = s_d
            t_n = e + b
            t_d = c

    if t_n < 0.0:
        t_n = 0.0
        if -d < 0.0:
            s_n = 0.0
        elif -d > a:
            s_n = s_d
        else:
            s_n = -d
            s_d = a
    elif t_n > t_d:
        t_n = t_d
        if (-d + b) < 0.0:
            s_n = 0.0
        elif (-d + b) > a:
            s_n = s_d
        else:
            s_n = -d + b
            s_d = a

    sc = 0.0 if abs(s_n) < 1e-8 else s_n / s_d
    tc = 0.0 if abs(t_n) < 1e-8 else t_n / t_d
    diff = w + (u * sc) - (v * tc)
    return float(diff.length)


def check_joint_interpenetration(
    armature_obj: Any,
    mesh_objs: Sequence[Any],
    frames: Sequence[int] = (1, 5, 10),
    *,
    min_limb_clearance_m: float = 0.025,
    max_mesh_penetration_m: float = 0.04,
) -> InterpenetrationReport:
    """Check finite pose evaluation, limb-to-limb clearance, and mesh overlap across frames."""
    _require_bpy()
    scene = bpy.context.scene
    events: list[dict[str, Any]] = []
    warnings: list[str] = []
    all_finite = True
    max_pen = 0.0
    checked_pairs: list[list[str]] = []

    render_meshes = [m for m in mesh_objs if m.type == "MESH" and not m.name.startswith("PHYS_")]
    limb_pairs = [
        ("thigh_l", "thigh_r"),
        ("calf_l", "calf_r"),
        ("lowerarm_l", "spine_02"),
        ("lowerarm_r", "spine_02"),
        ("hand_l", "pelvis"),
        ("hand_r", "pelvis"),
    ]

    for frame in frames:
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        depsgraph = bpy.context.evaluated_depsgraph_get()

        # 1. Verify all evaluated mesh vertices are finite
        mesh_aabbs: dict[str, tuple[Vector, Vector]] = {}
        for m in render_meshes:
            ev = m.evaluated_get(depsgraph)
            me = ev.to_mesh()
            try:
                pts = [m.matrix_world @ v.co for v in me.vertices]
                if not pts:
                    continue
                for p in pts:
                    if not all(math.isfinite(c) for c in p):
                        all_finite = False
                mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
                mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
                mesh_aabbs[m.name] = (mn, mx)
            finally:
                ev.to_mesh_clear()

        # 2. Check bilateral limb bone segment clearance in world space
        if armature_obj is not None:
            wmat = armature_obj.matrix_world
            for left_name, right_name in limb_pairs:
                l_res = _resolve_bone_name(armature_obj, left_name)
                r_res = _resolve_bone_name(armature_obj, right_name)
                if not l_res or not r_res:
                    continue
                pb_l = armature_obj.pose.bones[l_res]
                pb_r = armature_obj.pose.bones[r_res]
                dist = _segment_distance(
                    wmat @ pb_l.head,
                    wmat @ pb_l.tail,
                    wmat @ pb_r.head,
                    wmat @ pb_r.tail,
                )
                if dist < min_limb_clearance_m:
                    pen = min_limb_clearance_m - dist
                    max_pen = max(max_pen, pen)
                    events.append(
                        {
                            "frame": int(frame),
                            "kind": "limb_clearance",
                            "pair": [l_res, r_res],
                            "distance_m": round(dist, 5),
                            "penetration_m": round(pen, 5),
                        }
                    )

        # 3. Check if a non-body mesh deeply penetrates a body mesh surface via BVHTree
        body_obj = next((m for m in render_meshes if "body" in m.name.lower()), None)
        if body_obj is not None:
            body_ev = body_obj.evaluated_get(depsgraph)
            body_bvh = BVHTree.FromObject(body_ev, depsgraph)
            body_inv = body_ev.matrix_world.inverted()
            for other in render_meshes:
                if other is body_obj:
                    continue
                pair_names = [other.name, body_obj.name]
                if pair_names not in checked_pairs:
                    checked_pairs.append(pair_names)
                other_ev = other.evaluated_get(depsgraph)
                other_me = other_ev.to_mesh()
                try:
                    deep_inside = 0
                    worst_depth = 0.0
                    for v in other_me.vertices:
                        wco = other_ev.matrix_world @ v.co
                        local_co = body_inv @ wco
                        loc, normal, _idx, dist = body_bvh.find_nearest(local_co)
                        if loc is not None and normal is not None:
                            if (local_co - loc).dot(normal) < -max_mesh_penetration_m:
                                deep_inside += 1
                                worst_depth = max(worst_depth, float(dist))
                    if deep_inside > max(4, int(0.15 * max(1, len(other_me.vertices)))):
                        max_pen = max(max_pen, worst_depth)
                        events.append(
                            {
                                "frame": int(frame),
                                "kind": "mesh_surface_penetration",
                                "pair": pair_names,
                                "deep_vertices": deep_inside,
                                "penetration_m": round(worst_depth, 5),
                            }
                        )
                finally:
                    other_ev.to_mesh_clear()

    if not all_finite:
        warnings.append("Non-finite vertex detected during interpenetration check")
    if events:
        warnings.append(f"Detected {len(events)} pose interpenetration event(s)")

    status = "PASS" if (all_finite and not events) else "FAIL"
    return InterpenetrationReport(
        status=status,
        frames_checked=[int(f) for f in frames],
        checked_mesh_pairs=checked_pairs,
        penetration_events=events,
        max_penetration_m=round(max_pen, 6),
        all_vertices_finite=all_finite,
        warnings=warnings,
        simulation_domain=BLENDER_OFFLINE_DOMAIN,
    )


def check_com_and_ground_contact(
    armature_obj: Any,
    mesh_objs: Sequence[Any],
    *,
    frame: int = 1,
    ground_z_m: float = 0.0,
    ground_tolerance_m: float = 0.06,
    support_margin_m: float = 0.12,
) -> BalanceContactReport:
    """Compute world-space Center of Mass, support polygon, and ground contact check."""
    _require_bpy()
    scene = bpy.context.scene
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()

    render_meshes = [m for m in mesh_objs if m.type == "MESH" and not m.name.startswith("PHYS_")]
    world_verts: list[Vector] = []
    for m in render_meshes:
        ev = m.evaluated_get(depsgraph)
        me = ev.to_mesh()
        try:
            world_verts.extend(m.matrix_world @ v.co for v in me.vertices)
        finally:
            ev.to_mesh_clear()

    if not world_verts:
        raise ValueError("No renderable mesh vertices found for CoM/ground check")

    min_z = min(v.z for v in world_verts)
    ground_clearance = min_z - ground_z_m
    ground_valid = abs(ground_clearance) <= ground_tolerance_m

    # Compute CoM from mass-weighted bones when available, else vertex centroid
    com_accum = Vector((0.0, 0.0, 0.0))
    total_w = 0.0
    if armature_obj is not None:
        wmat = armature_obj.matrix_world
        for item in _RAGDOLL_BONE_DEFAULTS:
            bname = _resolve_bone_name(armature_obj, item["bone"])
            if bname:
                pb = armature_obj.pose.bones[bname]
                mid = wmat @ ((pb.head + pb.tail) * 0.5)
                w = float(item["mass_frac"])
                com_accum += mid * w
                total_w += w

    if total_w > 0.0:
        com = com_accum / total_w
    else:
        com = sum(world_verts, Vector((0.0, 0.0, 0.0))) / float(len(world_verts))

    foot_points: list[tuple[float, float]] = []
    if armature_obj is not None:
        wmat = armature_obj.matrix_world
        for fname in ("foot_l", "ball_l", "foot_r", "ball_r"):
            res = _resolve_bone_name(armature_obj, fname)
            if res:
                pb = armature_obj.pose.bones[res]
                pt = wmat @ pb.tail
                foot_points.append((round(float(pt.x), 5), round(float(pt.y), 5)))

    if not foot_points:
        low_verts = [v for v in world_verts if v.z <= min_z + 0.08]
        foot_points = [(round(float(v.x), 5), round(float(v.y), 5)) for v in low_verts]

    xs = [p[0] for p in foot_points]
    ys = [p[1] for p in foot_points]
    bounds = {
        "min_x": round(min(xs) - support_margin_m, 5),
        "max_x": round(max(xs) + support_margin_m, 5),
        "min_y": round(min(ys) - support_margin_m, 5),
        "max_y": round(max(ys) + support_margin_m, 5),
    }
    com_in_support = (
        bounds["min_x"] <= com.x <= bounds["max_x"]
        and bounds["min_y"] <= com.y <= bounds["max_y"]
    )

    warnings: list[str] = []
    if not ground_valid:
        warnings.append(
            f"Character min Z ({min_z:.4f}m) deviates from ground ({ground_z_m:.4f}m) by {ground_clearance:.4f}m"
        )
    if not com_in_support:
        warnings.append(f"Center of Mass XY ({com.x:.3f}, {com.y:.3f}) outside foot support bounds")

    status = "PASS" if (ground_valid and com_in_support) else "FAIL"
    return BalanceContactReport(
        status=status,
        frame=int(frame),
        com_world_m=(round(float(com.x), 5), round(float(com.y), 5), round(float(com.z), 5)),
        ground_z_m=ground_z_m,
        min_mesh_z_m=round(float(min_z), 5),
        ground_clearance_m=round(float(ground_clearance), 5),
        foot_contact_points_xy=foot_points,
        support_polygon_bounds_xy=bounds,
        com_within_support=com_in_support,
        ground_contact_valid=ground_valid,
        warnings=warnings,
        simulation_domain=BLENDER_OFFLINE_DOMAIN,
    )


def _create_capsule_mesh_data(name: str, radius: float, length: float) -> Any:
    """Build a capsule mesh aligned along local +Z centered at origin."""
    bm = bmesh.new()
    half_cyl = max(0.01, (length - 2.0 * radius) * 0.5)
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=radius, matrix=Matrix.Translation((0.0, 0.0, half_cyl)))
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=radius, matrix=Matrix.Translation((0.0, 0.0, -half_cyl)))
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=12,
        radius1=radius,
        radius2=radius,
        depth=half_cyl * 2.0,
    )
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return me


def generate_ragdoll_capsules(
    armature_obj: Any,
    mesh_objs: Sequence[Any],
    *,
    total_mass_kg: float = 70.0,
) -> tuple[list[str], RagdollSpec]:
    """Create Blender PHYS_* ragdoll proxy capsules and ENGINE_RUNTIME_SPEC RagdollSpec."""
    _require_bpy()
    collection = bpy.data.collections.get("Ragdoll_Proxies")
    if collection is None:
        collection = bpy.data.collections.new("Ragdoll_Proxies")
        bpy.context.scene.collection.children.link(collection)

    wmat = armature_obj.matrix_world
    created_names: list[str] = []
    capsules: list[RagdollCapsuleSpec] = []
    ignore_pairs: list[tuple[str, str]] = []
    total_frac = 0.0
    raw_specs: list[dict[str, Any]] = []

    for item in _RAGDOLL_BONE_DEFAULTS:
        resolved = _resolve_bone_name(armature_obj, item["bone"])
        if resolved is None:
            continue
        bone = armature_obj.data.bones[resolved]
        head_w = wmat @ bone.head_local
        tail_w = wmat @ bone.tail_local
        vec = tail_w - head_w
        length = max(float(vec.length), 0.06)
        radius = max(float(item["min_r"]), length * float(item["radius_ratio"]))
        mid = (head_w + tail_w) * 0.5
        direction = vec.normalized() if vec.length > 1e-6 else Vector((0.0, 0.0, 1.0))
        rot_quat = direction.to_track_quat("Z", "Y")
        rot_euler = rot_quat.to_euler("XYZ")

        cap_name = f"PHYS_{resolved}"
        old_obj = bpy.data.objects.get(cap_name)
        if old_obj is not None:
            bpy.data.objects.remove(old_obj, do_unlink=True)

        cap_mesh = _create_capsule_mesh_data(cap_name, radius=radius, length=max(length, radius * 2.1))
        cap_obj = bpy.data.objects.new(cap_name, cap_mesh)
        collection.objects.link(cap_obj)
        cap_obj.location = mid
        cap_obj.rotation_euler = rot_euler
        cap_obj.display_type = "WIRE"
        cap_obj.hide_render = True
        cap_obj["simulation_domain"] = BLENDER_OFFLINE_DOMAIN
        cap_obj["ragdoll_bone"] = resolved

        parent_resolved = _resolve_bone_name(armature_obj, item["parent"]) if item["parent"] else None
        if parent_resolved is not None:
            ignore_pairs.append((cap_name, f"PHYS_{parent_resolved}"))

        created_names.append(cap_name)
        total_frac += float(item["mass_frac"])
        raw_specs.append(
            {
                "cap_name": cap_name,
                "bone_name": resolved,
                "parent_bone": parent_resolved,
                "radius": radius,
                "length": length,
                "mid": mid,
                "rot_euler": rot_euler,
                "mass_frac": float(item["mass_frac"]),
                "s1": float(item["s1"]),
                "s2": float(item["s2"]),
                "tw": float(item["tw"]),
            }
        )

    norm = total_frac if total_frac > 0.0 else 1.0
    for row in raw_specs:
        capsules.append(
            RagdollCapsuleSpec(
                capsule_name=row["cap_name"],
                bone_name=row["bone_name"],
                parent_bone=row["parent_bone"],
                radius_m=round(row["radius"], 4),
                length_m=round(row["length"], 4),
                center_world_m=(
                    round(float(row["mid"].x), 4),
                    round(float(row["mid"].y), 4),
                    round(float(row["mid"].z), 4),
                ),
                rotation_euler_world_rad=(
                    round(float(row["rot_euler"].x), 4),
                    round(float(row["rot_euler"].y), 4),
                    round(float(row["rot_euler"].z), 4),
                ),
                mass_kg=round(total_mass_kg * (row["mass_frac"] / norm), 3),
                swing1_limit_deg=row["s1"],
                swing2_limit_deg=row["s2"],
                twist_limit_deg=row["tw"],
            )
        )

    ragdoll_spec = RagdollSpec(
        armature_name=armature_obj.name,
        total_mass_kg=total_mass_kg,
        capsules=tuple(capsules),
        collision_ignore_pairs=tuple(ignore_pairs),
        ue5_physics_asset_name=f"PA_{armature_obj.name}",
    )
    return created_names, ragdoll_spec


def execute_physics_job(config: dict[str, Any]) -> PhysicsPipelineReport:
    """Execute full Blender physics pipeline inside an active Blender session."""
    _require_bpy()
    out_dir = Path(config["out_dir"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    source_blend = str(config.get("source_blend") or "")
    out_blend_path = Path(config["output_blend"]).resolve() if config.get("output_blend") else None

    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not armatures:
        raise RuntimeError("No ARMATURE object found in Blender scene")
    armature_obj = armatures[0]

    meshes = [o for o in bpy.data.objects if o.type == "MESH" and not o.name.startswith("PHYS_")]
    if not meshes:
        raise RuntimeError("No MESH objects found in Blender scene")

    cloth_obj = None
    if config.get("cloth_object"):
        cloth_obj = bpy.data.objects.get(config["cloth_object"])
    if cloth_obj is None:
        cloth_obj = next((m for m in meshes if "cloth" in m.name.lower() or "cape" in m.name.lower()), None)

    hair_obj = None
    if config.get("hair_object"):
        hair_obj = bpy.data.objects.get(config["hair_object"])
    if hair_obj is None:
        hair_obj = next((m for m in meshes if "hair" in m.name.lower()), None)

    collider_objs = [m for m in meshes if m is not cloth_obj and m is not hair_obj]
    if not collider_objs:
        collider_objs = meshes[:1]

    cloth_cfg = ClothOfflineConfig(**config.get("cloth_config", {}))
    cloth_report = (
        setup_and_bake_cloth(
            cloth_obj,
            collider_objs,
            cloth_cfg,
            create_wind=bool(config.get("enable_wind", True)),
        )
        if cloth_obj is not None
        else None
    )

    hair_cfg = HairProxyOfflineConfig(**config.get("hair_config", {}))
    hair_report = setup_and_bake_hair_proxy(hair_obj, collider_objs, hair_cfg) if hair_obj is not None else None

    joint_report = apply_humanoid_joint_constraints(armature_obj)
    check_frames = tuple(int(f) for f in config.get("interpenetration_frames", [1, 5, 10]))
    interp_report = check_joint_interpenetration(armature_obj, meshes, frames=check_frames)
    balance_report = check_com_and_ground_contact(
        armature_obj,
        meshes,
        frame=int(config.get("balance_frame", 1)),
        ground_z_m=float(config.get("ground_z_m", 0.0)),
    )
    ragdoll_names, ragdoll_spec = generate_ragdoll_capsules(
        armature_obj,
        meshes,
        total_mass_kg=float(config.get("total_mass_kg", 70.0)),
    )

    ragdoll_spec_path = out_dir / "ragdoll_spec.json"
    write_json_file(ragdoll_spec_path, ragdoll_spec.to_dict())

    blend_profile = build_default_anim_physics_blend_profile()
    blend_profile_path = out_dir / "anim_physics_blend.json"
    write_json_file(blend_profile_path, blend_profile.to_dict())

    cloth_rt = build_cloth_runtime_spec(cloth_obj.name if cloth_obj else "Character_Cloth").to_dict()
    hair_rt = build_hair_runtime_spec(hair_obj.name if hair_obj else "Character_Hair_Proxy").to_dict()

    if out_blend_path is not None:
        out_blend_path.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(out_blend_path))

    errors: list[str] = []
    warnings: list[str] = []
    for sub in (cloth_report, hair_report, joint_report, interp_report, balance_report):
        if sub is not None:
            warnings.extend(sub.warnings)
            if sub.status == "FAIL":
                errors.append(f"{type(sub).__name__} reported FAIL: {sub.warnings}")

    if not ragdoll_names:
        errors.append("No PHYS_* ragdoll proxy capsules were generated")

    status = "PASS" if not errors else "FAIL"
    report = PhysicsPipelineReport(
        status=status,
        source_blend=source_blend,
        output_blend=str(out_blend_path) if out_blend_path else None,
        cloth_offline=cloth_report.to_dict() if cloth_report else None,
        cloth_runtime_spec=cloth_rt,
        hair_offline=hair_report.to_dict() if hair_report else None,
        hair_runtime_spec=hair_rt,
        joint_constraints=joint_report.to_dict(),
        interpenetration=interp_report.to_dict(),
        balance_contact=balance_report.to_dict(),
        ragdoll_proxies_created=ragdoll_names,
        ragdoll_spec_path=str(ragdoll_spec_path),
        ragdoll_spec=ragdoll_spec.to_dict(),
        anim_physics_blend_path=str(blend_profile_path),
        anim_physics_blend=blend_profile.to_dict(),
        simulation_domains_present=["BLENDER_OFFLINE", "ENGINE_RUNTIME_SPEC"],
        errors=errors,
        warnings=warnings,
    )
    write_json_file(out_dir / "physics_report.json", report.to_dict())
    return report


def _main() -> int:  # pragma: no cover - Blender CLI entry
    _require_bpy()
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="Blender 5.3.1 physics execution worker")
    parser.add_argument("--config", required=True, help="Path to JSON physics job config")
    args = parser.parse_args(argv)
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
    report = execute_physics_job(cfg)
    print(f"BMC_PHYSICS_STATUS={report.status}")
    return 0 if report.status == "PASS" else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_main())
