"""Data models, anatomical ROM tables, and runtime specs for game character physics.

Every structured output explicitly distinguishes ``simulation_domain``:
- ``"BLENDER_OFFLINE"``: Blender offline cloth/hair/constraint/balance simulation & QA.
- ``"ENGINE_RUNTIME_SPEC"``: Declarative physics specs (UE5 Chaos Cloth, Physics Asset,
  AnimDynamics, Unity Cloth, Ragdoll) intended for target game engine runtime setup.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from typing import Any, Literal

SimulationDomain = Literal["BLENDER_OFFLINE", "ENGINE_RUNTIME_SPEC"]

BLENDER_OFFLINE_DOMAIN: SimulationDomain = "BLENDER_OFFLINE"
ENGINE_RUNTIME_SPEC_DOMAIN: SimulationDomain = "ENGINE_RUNTIME_SPEC"

OFFLINE_DISCLAIMER = (
    "Blender offline simulation/bake only; NOT equivalent to UE5 Chaos/PhysX or "
    "Unity real-time runtime physics."
)
RUNTIME_SPEC_DISCLAIMER = (
    "Declarative engine runtime specification for UE5/Unity import and configuration; "
    "real-time simulation must execute inside the target game engine."
)


@dataclass(frozen=True)
class ClothOfflineConfig:
    """Blender 5.3.1 offline CLOTH modifier and Wind field configuration."""

    pin_group_name: str = "cloth_pin"
    mass_kg: float = 0.35
    quality: int = 5
    tension_stiffness: float = 15.0
    compression_stiffness: float = 15.0
    shear_stiffness: float = 5.0
    bending_stiffness: float = 0.5
    air_damping: float = 1.0
    distance_min_m: float = 0.008
    use_self_collision: bool = True
    self_distance_min_m: float = 0.005
    collider_thickness_outer_m: float = 0.015
    wind_strength: float = 12.0
    wind_direction_euler_rad: tuple[float, float, float] = (1.2, 0.0, 0.0)
    frame_start: int = 1
    frame_end: int = 18
    min_free_displacement_m: float = 0.005
    max_pin_drift_m: float = 0.015
    simulation_domain: SimulationDomain = BLENDER_OFFLINE_DOMAIN

    def to_dict(self) -> dict[str, Any]:
        """Serialize configuration to a JSON-compatible dictionary."""
        data = asdict(self)
        data["simulation_domain"] = BLENDER_OFFLINE_DOMAIN
        data["domain_disclaimer"] = OFFLINE_DISCLAIMER
        return data


@dataclass(frozen=True)
class ClothRuntimeSpec:
    """Engine-side cloth simulation specification (UE5 Chaos Cloth / Unity Cloth)."""

    asset_name: str
    engine_target: str = "UE5_AND_UNITY"
    max_distance_cm: float = 18.0
    backstop_distance_cm: float = 1.5
    backstop_radius_cm: float = 2.5
    damping_coefficient: float = 0.35
    tether_stiffness: float = 0.85
    drag_coefficient: float = 0.15
    gravity_scale: float = 1.0
    collision_capsule_refs: tuple[str, ...] = ("PHYS_pelvis", "PHYS_thigh_l", "PHYS_thigh_r")
    pin_vertex_group: str = "cloth_pin"
    simulation_domain: SimulationDomain = ENGINE_RUNTIME_SPEC_DOMAIN
    domain_disclaimer: str = RUNTIME_SPEC_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        """Serialize specification to a JSON-compatible dictionary."""
        data = asdict(self)
        data["simulation_domain"] = ENGINE_RUNTIME_SPEC_DOMAIN
        return data


@dataclass(frozen=True)
class HairProxyOfflineConfig:
    """Blender 5.3.1 offline hair strand/card proxy physics configuration."""

    pin_group_name: str = "hair_pin"
    mass_kg: float = 0.15
    quality: int = 5
    tension_stiffness: float = 35.0
    bending_stiffness: float = 4.0
    air_damping: float = 2.0
    distance_min_m: float = 0.006
    frame_start: int = 1
    frame_end: int = 14
    min_tip_displacement_m: float = 0.002
    max_pin_drift_m: float = 0.01
    simulation_domain: SimulationDomain = BLENDER_OFFLINE_DOMAIN

    def to_dict(self) -> dict[str, Any]:
        """Serialize hair offline configuration to a JSON-compatible dictionary."""
        data = asdict(self)
        data["simulation_domain"] = BLENDER_OFFLINE_DOMAIN
        data["domain_disclaimer"] = OFFLINE_DISCLAIMER
        return data


@dataclass(frozen=True)
class HairRuntimeSpec:
    """Engine-side hair proxy specification (UE5 Groom/AnimDynamics, Unity SpringBone)."""

    proxy_mesh_name: str
    engine_target: str = "UE5_AND_UNITY"
    ue5_solver: str = "AnimDynamics / ChaosRigidBody"
    unity_solver: str = "VRM SpringBone / MagicaCloth2"
    chain_root_bones: tuple[str, ...] = ("hair_back_01", "hair_side_l_01", "hair_side_r_01")
    stiffness: float = 0.65
    damping: float = 0.45
    gravity_scale: float = 0.8
    head_collision_capsule: str = "PHYS_head"
    chest_collision_capsule: str = "PHYS_spine_03"
    simulation_domain: SimulationDomain = ENGINE_RUNTIME_SPEC_DOMAIN
    domain_disclaimer: str = RUNTIME_SPEC_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        """Serialize hair runtime specification to a JSON-compatible dictionary."""
        data = asdict(self)
        data["simulation_domain"] = ENGINE_RUNTIME_SPEC_DOMAIN
        return data


@dataclass(frozen=True)
class JointROMLimit:
    """Anatomical Range-of-Motion constraint for a humanoid pose bone (degrees)."""

    bone_name: str
    joint_group: str
    use_limit_x: bool = True
    min_x_deg: float = -45.0
    max_x_deg: float = 45.0
    use_limit_y: bool = True
    min_y_deg: float = -20.0
    max_y_deg: float = 20.0
    use_limit_z: bool = True
    min_z_deg: float = -30.0
    max_z_deg: float = 30.0
    owner_space: str = "LOCAL"
    aliases: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize joint ROM definition to a dictionary."""
        return asdict(self)


DEFAULT_HUMANOID_ROM_LIMITS: tuple[JointROMLimit, ...] = (
    JointROMLimit(
        bone_name="calf_l",
        joint_group="knee",
        min_x_deg=-5.0,
        max_x_deg=140.0,
        min_y_deg=-5.0,
        max_y_deg=5.0,
        min_z_deg=-8.0,
        max_z_deg=8.0,
        aliases=("lower_leg_l", "shin_l", "DEF-shin.L"),
    ),
    JointROMLimit(
        bone_name="calf_r",
        joint_group="knee",
        min_x_deg=-5.0,
        max_x_deg=140.0,
        min_y_deg=-5.0,
        max_y_deg=5.0,
        min_z_deg=-8.0,
        max_z_deg=8.0,
        aliases=("lower_leg_r", "shin_r", "DEF-shin.R"),
    ),
    JointROMLimit(
        bone_name="lowerarm_l",
        joint_group="elbow",
        min_x_deg=-5.0,
        max_x_deg=145.0,
        min_y_deg=-15.0,
        max_y_deg=15.0,
        min_z_deg=-10.0,
        max_z_deg=10.0,
        aliases=("forearm_l", "DEF-forearm.L"),
    ),
    JointROMLimit(
        bone_name="lowerarm_r",
        joint_group="elbow",
        min_x_deg=-5.0,
        max_x_deg=145.0,
        min_y_deg=-15.0,
        max_y_deg=15.0,
        min_z_deg=-10.0,
        max_z_deg=10.0,
        aliases=("forearm_r", "DEF-forearm.R"),
    ),
    JointROMLimit(
        bone_name="spine_01",
        joint_group="spine",
        min_x_deg=-25.0,
        max_x_deg=35.0,
        min_y_deg=-20.0,
        max_y_deg=20.0,
        min_z_deg=-20.0,
        max_z_deg=20.0,
        aliases=("spine", "DEF-spine"),
    ),
    JointROMLimit(
        bone_name="spine_02",
        joint_group="spine",
        min_x_deg=-20.0,
        max_x_deg=30.0,
        min_y_deg=-20.0,
        max_y_deg=20.0,
        min_z_deg=-18.0,
        max_z_deg=18.0,
        aliases=("spine1", "chest", "DEF-spine.002"),
    ),
    JointROMLimit(
        bone_name="spine_03",
        joint_group="spine",
        min_x_deg=-18.0,
        max_x_deg=25.0,
        min_y_deg=-18.0,
        max_y_deg=18.0,
        min_z_deg=-15.0,
        max_z_deg=15.0,
        aliases=("spine2", "upper_chest", "DEF-spine.003"),
    ),
    JointROMLimit(
        bone_name="neck_01",
        joint_group="neck",
        min_x_deg=-35.0,
        max_x_deg=40.0,
        min_y_deg=-35.0,
        max_y_deg=35.0,
        min_z_deg=-30.0,
        max_z_deg=30.0,
        aliases=("neck", "DEF-spine.004"),
    ),
    JointROMLimit(
        bone_name="head",
        joint_group="neck",
        min_x_deg=-30.0,
        max_x_deg=35.0,
        min_y_deg=-40.0,
        max_y_deg=40.0,
        min_z_deg=-25.0,
        max_z_deg=25.0,
        aliases=("DEF-spine.006",),
    ),
)


@dataclass(frozen=True)
class BonePhysicsBlendEntry:
    """Per-bone animation-physics blending weight in engine runtime."""

    bone_name: str
    mode: Literal["KINEMATIC", "BLENDED", "SIMULATED"]
    physics_blend_weight: float
    hit_reaction_blend_weight: float = 0.65


@dataclass(frozen=True)
class AnimPhysicsBlendProfile:
    """Animation-Physics Blending profile specification for UE5/Unity runtime."""

    profile_name: str = "CombatHumanoidDefault"
    engine_target: str = "UE5_AND_UNITY"
    ragdoll_transition_seconds: float = 0.25
    hit_reaction_recovery_seconds: float = 0.35
    entries: tuple[BonePhysicsBlendEntry, ...] = ()
    simulation_domain: SimulationDomain = ENGINE_RUNTIME_SPEC_DOMAIN
    domain_disclaimer: str = RUNTIME_SPEC_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        """Serialize animation-physics blending profile to a dictionary."""
        data = asdict(self)
        data["simulation_domain"] = ENGINE_RUNTIME_SPEC_DOMAIN
        return data


@dataclass(frozen=True)
class RagdollCapsuleSpec:
    """Single ragdoll collision capsule specification (UE5 Physics Asset / Unity Ragdoll)."""

    capsule_name: str
    bone_name: str
    parent_bone: str | None
    shape: Literal["CAPSULE"] = "CAPSULE"
    radius_m: float = 0.08
    length_m: float = 0.25
    center_world_m: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation_euler_world_rad: tuple[float, float, float] = (0.0, 0.0, 0.0)
    mass_kg: float = 5.0
    angular_damping: float = 0.5
    linear_damping: float = 0.1
    swing1_limit_deg: float = 35.0
    swing2_limit_deg: float = 35.0
    twist_limit_deg: float = 20.0
    simulation_domain: SimulationDomain = ENGINE_RUNTIME_SPEC_DOMAIN

    def to_dict(self) -> dict[str, Any]:
        """Serialize capsule spec to a dictionary."""
        data = asdict(self)
        data["simulation_domain"] = ENGINE_RUNTIME_SPEC_DOMAIN
        return data


@dataclass(frozen=True)
class RagdollSpec:
    """Complete ragdoll spec bridging Blender PHYS_* proxies and UE5/Unity runtime physics."""

    armature_name: str
    total_mass_kg: float
    capsules: tuple[RagdollCapsuleSpec, ...]
    collision_ignore_pairs: tuple[tuple[str, str], ...]
    ue5_physics_asset_name: str
    unity_ragdoll_root_bone: str = "pelvis"
    simulation_domain: SimulationDomain = ENGINE_RUNTIME_SPEC_DOMAIN
    domain_disclaimer: str = RUNTIME_SPEC_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        """Serialize ragdoll specification to a JSON-compatible dictionary."""
        return {
            "simulation_domain": ENGINE_RUNTIME_SPEC_DOMAIN,
            "domain_disclaimer": self.domain_disclaimer,
            "armature_name": self.armature_name,
            "total_mass_kg": self.total_mass_kg,
            "ue5_physics_asset_name": self.ue5_physics_asset_name,
            "unity_ragdoll_root_bone": self.unity_ragdoll_root_bone,
            "capsule_count": len(self.capsules),
            "capsules": [cap.to_dict() for cap in self.capsules],
            "collision_ignore_pairs": [list(pair) for pair in self.collision_ignore_pairs],
        }


@dataclass
class ClothBakeReport:
    """Quantitative report for Blender offline cloth simulation."""

    status: str
    cloth_object: str
    collider_objects: list[str]
    wind_object: str | None
    pin_group_name: str
    pinned_vertex_count: int
    free_vertex_count: int
    frame_start: int
    frame_end: int
    max_displacement_m: float
    mean_displacement_m: float
    pinned_max_displacement_m: float
    all_vertices_finite: bool
    non_zero_deformation: bool
    pinned_stable: bool
    warnings: list[str] = field(default_factory=list)
    simulation_domain: SimulationDomain = BLENDER_OFFLINE_DOMAIN
    domain_disclaimer: str = OFFLINE_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to dictionary."""
        data = asdict(self)
        data["simulation_domain"] = BLENDER_OFFLINE_DOMAIN
        return data


@dataclass
class HairPhysicsReport:
    """Quantitative report for Blender offline hair proxy simulation."""

    status: str
    hair_object: str
    collider_objects: list[str]
    pin_group_name: str
    pinned_vertex_count: int
    free_vertex_count: int
    frame_start: int
    frame_end: int
    max_displacement_m: float
    pinned_max_displacement_m: float
    all_vertices_finite: bool
    non_zero_deformation: bool
    pinned_stable: bool
    warnings: list[str] = field(default_factory=list)
    simulation_domain: SimulationDomain = BLENDER_OFFLINE_DOMAIN
    domain_disclaimer: str = OFFLINE_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to dictionary."""
        data = asdict(self)
        data["simulation_domain"] = BLENDER_OFFLINE_DOMAIN
        return data


@dataclass
class JointConstraintReport:
    """Report on anatomical LIMIT_ROTATION constraints applied in Blender."""

    status: str
    armature_name: str
    applied_bones: list[str]
    missing_bones: list[str]
    constraint_details: list[dict[str, Any]]
    warnings: list[str] = field(default_factory=list)
    simulation_domain: SimulationDomain = BLENDER_OFFLINE_DOMAIN
    domain_disclaimer: str = OFFLINE_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to dictionary."""
        data = asdict(self)
        data["simulation_domain"] = BLENDER_OFFLINE_DOMAIN
        return data


@dataclass
class InterpenetrationReport:
    """Report on mesh/joint interpenetration checks across sampled frames."""

    status: str
    frames_checked: list[int]
    checked_mesh_pairs: list[list[str]]
    penetration_events: list[dict[str, Any]]
    max_penetration_m: float
    all_vertices_finite: bool
    warnings: list[str] = field(default_factory=list)
    simulation_domain: SimulationDomain = BLENDER_OFFLINE_DOMAIN
    domain_disclaimer: str = OFFLINE_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to dictionary."""
        data = asdict(self)
        data["simulation_domain"] = BLENDER_OFFLINE_DOMAIN
        return data


@dataclass
class BalanceContactReport:
    """Report on character Center-of-Mass (CoM) projection and ground contact."""

    status: str
    frame: int
    com_world_m: tuple[float, float, float]
    ground_z_m: float
    min_mesh_z_m: float
    ground_clearance_m: float
    foot_contact_points_xy: list[tuple[float, float]]
    support_polygon_bounds_xy: dict[str, float]
    com_within_support: bool
    ground_contact_valid: bool
    warnings: list[str] = field(default_factory=list)
    simulation_domain: SimulationDomain = BLENDER_OFFLINE_DOMAIN
    domain_disclaimer: str = OFFLINE_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to dictionary."""
        data = asdict(self)
        data["simulation_domain"] = BLENDER_OFFLINE_DOMAIN
        return data


@dataclass
class PhysicsPipelineReport:
    """Combined physics pipeline report strictly separating offline vs runtime specs."""

    status: str
    source_blend: str
    output_blend: str | None
    cloth_offline: dict[str, Any] | None
    cloth_runtime_spec: dict[str, Any]
    hair_offline: dict[str, Any] | None
    hair_runtime_spec: dict[str, Any]
    joint_constraints: dict[str, Any]
    interpenetration: dict[str, Any]
    balance_contact: dict[str, Any]
    ragdoll_proxies_created: list[str]
    ragdoll_spec_path: str
    ragdoll_spec: dict[str, Any]
    anim_physics_blend_path: str
    anim_physics_blend: dict[str, Any]
    simulation_domains_present: list[str]
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize full report to dictionary."""
        return asdict(self)


def build_default_anim_physics_blend_profile(
    profile_name: str = "CombatHumanoidDefault",
) -> AnimPhysicsBlendProfile:
    """Build a standard UE5/Unity animation-physics blending profile."""
    entries = (
        BonePhysicsBlendEntry("pelvis", "KINEMATIC", 0.0, 0.2),
        BonePhysicsBlendEntry("spine_01", "KINEMATIC", 0.0, 0.45),
        BonePhysicsBlendEntry("spine_02", "BLENDED", 0.1, 0.6),
        BonePhysicsBlendEntry("spine_03", "BLENDED", 0.15, 0.7),
        BonePhysicsBlendEntry("neck_01", "BLENDED", 0.2, 0.75),
        BonePhysicsBlendEntry("head", "BLENDED", 0.2, 0.8),
        BonePhysicsBlendEntry("upperarm_l", "BLENDED", 0.15, 0.75),
        BonePhysicsBlendEntry("lowerarm_l", "BLENDED", 0.25, 0.85),
        BonePhysicsBlendEntry("upperarm_r", "BLENDED", 0.15, 0.75),
        BonePhysicsBlendEntry("lowerarm_r", "BLENDED", 0.25, 0.85),
        BonePhysicsBlendEntry("thigh_l", "KINEMATIC", 0.0, 0.35),
        BonePhysicsBlendEntry("calf_l", "KINEMATIC", 0.0, 0.5),
        BonePhysicsBlendEntry("thigh_r", "KINEMATIC", 0.0, 0.35),
        BonePhysicsBlendEntry("calf_r", "KINEMATIC", 0.0, 0.5),
    )
    return AnimPhysicsBlendProfile(profile_name=profile_name, entries=entries)


def build_cloth_runtime_spec(
    asset_name: str,
    pin_group_name: str = "cloth_pin",
    engine_target: str = "UE5_AND_UNITY",
) -> ClothRuntimeSpec:
    """Create an explicit ENGINE_RUNTIME_SPEC for cloth simulation."""
    return ClothRuntimeSpec(
        asset_name=asset_name,
        engine_target=engine_target,
        pin_vertex_group=pin_group_name,
    )


def build_hair_runtime_spec(
    proxy_mesh_name: str,
    engine_target: str = "UE5_AND_UNITY",
) -> HairRuntimeSpec:
    """Create an explicit ENGINE_RUNTIME_SPEC for hair physics proxies."""
    return HairRuntimeSpec(
        proxy_mesh_name=proxy_mesh_name,
        engine_target=engine_target,
    )


def write_json_file(path: Path, payload: dict[str, Any]) -> Path:
    """Write UTF-8 JSON with deterministic formatting."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path
