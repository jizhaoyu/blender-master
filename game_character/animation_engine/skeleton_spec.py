"""Game-engine humanoid skeleton specification, UE5/Unity retarget maps, and rig audit models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from typing import Any, Sequence

STANDARD_HEIGHT_M: float = 1.70


@dataclass(frozen=True)
class BoneSpec:
    """Definition of a single humanoid skeleton bone in Blender coordinates (Z-up, facing -Y)."""

    name: str
    parent: str | None
    head: tuple[float, float, float]
    tail: tuple[float, float, float]
    roll: float = 0.0
    use_deform: bool = True
    use_connect: bool = False
    category: str = "deform"
    ue5_name: str | None = None
    unity_humanoid_bone: str | None = None
    rigify_def_name: str | None = None

    def scaled(self, scale: float) -> BoneSpec:
        """Return a uniformly scaled copy of this bone specification."""
        return BoneSpec(
            name=self.name,
            parent=self.parent,
            head=(self.head[0] * scale, self.head[1] * scale, self.head[2] * scale),
            tail=(self.tail[0] * scale, self.tail[1] * scale, self.tail[2] * scale),
            roll=self.roll,
            use_deform=self.use_deform,
            use_connect=self.use_connect,
            category=self.category,
            ue5_name=self.ue5_name,
            unity_humanoid_bone=self.unity_humanoid_bone,
            rigify_def_name=self.rigify_def_name,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to JSON-compatible dictionary."""
        return asdict(self)


@dataclass
class RigAuditReport:
    """Quantitative rigging audit report verifying game-engine readiness."""

    armature_name: str
    total_bones: int
    deform_bones: int
    control_bones: int
    missing_required_bones: list[str]
    hierarchy_valid: bool
    hierarchy_errors: list[str]
    ik_setup_valid: bool
    ik_errors: list[str]
    mesh_audits: list[dict[str, Any]]
    total_vertices: int
    unweighted_vertices: int
    max_weights_per_vertex: int
    non_normalized_vertices: int
    symmetry_pairs_checked: int
    max_symmetry_error_m: float
    symmetry_errors: list[str]
    rigify_adapter_info: dict[str, Any] | None = None
    passed: bool = False
    status: str = "FAIL"
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize audit report to a JSON-ready dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RigAuditReport:
        """Reconstruct a RigAuditReport from a parsed JSON dictionary."""
        return cls(**data)


_CORE_BONES: tuple[BoneSpec, ...] = (
    BoneSpec(
        name="root",
        parent=None,
        head=(0.0, 0.0, 0.0),
        tail=(0.0, 0.0, 0.16),
        use_deform=False,
        use_connect=False,
        category="root",
        ue5_name="root",
        unity_humanoid_bone=None,
        rigify_def_name=None,
    ),
    BoneSpec(
        name="pelvis",
        parent="root",
        head=(0.0, 0.0, 0.90),
        tail=(0.0, 0.0, 1.02),
        use_deform=True,
        use_connect=False,
        category="torso",
        ue5_name="pelvis",
        unity_humanoid_bone="Hips",
        rigify_def_name="DEF-spine",
    ),
    BoneSpec(
        name="spine_01",
        parent="pelvis",
        head=(0.0, 0.0, 1.02),
        tail=(0.0, 0.0, 1.15),
        use_deform=True,
        use_connect=True,
        category="torso",
        ue5_name="spine_01",
        unity_humanoid_bone="Spine",
        rigify_def_name="DEF-spine.001",
    ),
    BoneSpec(
        name="spine_02",
        parent="spine_01",
        head=(0.0, 0.0, 1.15),
        tail=(0.0, 0.0, 1.29),
        use_deform=True,
        use_connect=True,
        category="torso",
        ue5_name="spine_02",
        unity_humanoid_bone="Chest",
        rigify_def_name="DEF-spine.002",
    ),
    BoneSpec(
        name="spine_03",
        parent="spine_02",
        head=(0.0, 0.0, 1.29),
        tail=(0.0, 0.0, 1.43),
        use_deform=True,
        use_connect=True,
        category="torso",
        ue5_name="spine_03",
        unity_humanoid_bone="UpperChest",
        rigify_def_name="DEF-spine.003",
    ),
    BoneSpec(
        name="neck_01",
        parent="spine_03",
        head=(0.0, 0.0, 1.43),
        tail=(0.0, 0.0, 1.52),
        use_deform=True,
        use_connect=True,
        category="head",
        ue5_name="neck_01",
        unity_humanoid_bone="Neck",
        rigify_def_name="DEF-spine.004",
    ),
    BoneSpec(
        name="head",
        parent="neck_01",
        head=(0.0, 0.0, 1.52),
        tail=(0.0, 0.0, 1.70),
        use_deform=True,
        use_connect=True,
        category="head",
        ue5_name="head",
        unity_humanoid_bone="Head",
        rigify_def_name="DEF-spine.006",
    ),
)

_FINGER_TEMPLATES: tuple[tuple[str, str, tuple[float, float, float], float], ...] = (
    ("thumb", "Thumb", (0.68, -0.04, 1.335), 0.024),
    ("index", "Index", (0.74, -0.032, 1.352), 0.026),
    ("middle", "Middle", (0.745, -0.012, 1.354), 0.028),
    ("ring", "Ring", (0.74, 0.008, 1.351), 0.026),
    ("pinky", "Pinky", (0.732, 0.026, 1.345), 0.022),
)

_UNITY_FINGER_PHALANGES: tuple[str, ...] = ("Proximal", "Intermediate", "Distal")


def _mirror_side_specs() -> list[BoneSpec]:
    """Generate symmetric left (+X) and right (-X) limb and finger bone specs."""
    specs: list[BoneSpec] = []
    for side, sign, unity_side, rig_side in (
        ("l", 1.0, "Left", "L"),
        ("r", -1.0, "Right", "R"),
    ):
        specs.extend(
            [
                BoneSpec(
                    name=f"clavicle_{side}",
                    parent="spine_03",
                    head=(0.035 * sign, 0.0, 1.40),
                    tail=(0.155 * sign, 0.0, 1.39),
                    use_deform=True,
                    use_connect=False,
                    category="arm",
                    ue5_name=f"clavicle_{side}",
                    unity_humanoid_bone=f"{unity_side}Shoulder",
                    rigify_def_name=f"DEF-shoulder.{rig_side}",
                ),
                BoneSpec(
                    name=f"upperarm_{side}",
                    parent=f"clavicle_{side}",
                    head=(0.155 * sign, 0.0, 1.39),
                    tail=(0.415 * sign, 0.02, 1.37),
                    use_deform=True,
                    use_connect=False,
                    category="arm",
                    ue5_name=f"upperarm_{side}",
                    unity_humanoid_bone=f"{unity_side}UpperArm",
                    rigify_def_name=f"DEF-upper_arm.{rig_side}",
                ),
                BoneSpec(
                    name=f"lowerarm_{side}",
                    parent=f"upperarm_{side}",
                    head=(0.415 * sign, 0.02, 1.37),
                    tail=(0.655 * sign, -0.015, 1.35),
                    use_deform=True,
                    use_connect=True,
                    category="arm",
                    ue5_name=f"lowerarm_{side}",
                    unity_humanoid_bone=f"{unity_side}LowerArm",
                    rigify_def_name=f"DEF-forearm.{rig_side}",
                ),
                BoneSpec(
                    name=f"hand_{side}",
                    parent=f"lowerarm_{side}",
                    head=(0.655 * sign, -0.015, 1.35),
                    tail=(0.745 * sign, -0.015, 1.35),
                    use_deform=True,
                    use_connect=True,
                    category="hand",
                    ue5_name=f"hand_{side}",
                    unity_humanoid_bone=f"{unity_side}Hand",
                    rigify_def_name=f"DEF-hand.{rig_side}",
                ),
                BoneSpec(
                    name=f"thigh_{side}",
                    parent="pelvis",
                    head=(0.095 * sign, 0.0, 0.90),
                    tail=(0.095 * sign, -0.02, 0.49),
                    use_deform=True,
                    use_connect=False,
                    category="leg",
                    ue5_name=f"thigh_{side}",
                    unity_humanoid_bone=f"{unity_side}UpperLeg",
                    rigify_def_name=f"DEF-thigh.{rig_side}",
                ),
                BoneSpec(
                    name=f"calf_{side}",
                    parent=f"thigh_{side}",
                    head=(0.095 * sign, -0.02, 0.49),
                    tail=(0.095 * sign, 0.01, 0.08),
                    use_deform=True,
                    use_connect=True,
                    category="leg",
                    ue5_name=f"calf_{side}",
                    unity_humanoid_bone=f"{unity_side}LowerLeg",
                    rigify_def_name=f"DEF-shin.{rig_side}",
                ),
                BoneSpec(
                    name=f"foot_{side}",
                    parent=f"calf_{side}",
                    head=(0.095 * sign, 0.01, 0.08),
                    tail=(0.095 * sign, -0.10, 0.02),
                    use_deform=True,
                    use_connect=True,
                    category="leg",
                    ue5_name=f"foot_{side}",
                    unity_humanoid_bone=f"{unity_side}Foot",
                    rigify_def_name=f"DEF-foot.{rig_side}",
                ),
                BoneSpec(
                    name=f"ball_{side}",
                    parent=f"foot_{side}",
                    head=(0.095 * sign, -0.10, 0.02),
                    tail=(0.095 * sign, -0.18, 0.01),
                    use_deform=True,
                    use_connect=True,
                    category="leg",
                    ue5_name=f"ball_{side}",
                    unity_humanoid_bone=f"{unity_side}Toes",
                    rigify_def_name=f"DEF-toe.{rig_side}",
                ),
            ]
        )
    return specs


def _finger_specs() -> list[BoneSpec]:
    """Generate 3-segment symmetric finger chains for left and right hands."""
    specs: list[BoneSpec] = []
    for side, sign, unity_side, rig_side in (
        ("l", 1.0, "Left", "L"),
        ("r", -1.0, "Right", "R"),
    ):
        for finger, unity_finger, base_pos, seg_len in _FINGER_TEMPLATES:
            bx, by, bz = base_pos
            parent_name = f"hand_{side}"
            for idx, phalanx in enumerate(_UNITY_FINGER_PHALANGES, start=1):
                if finger == "thumb":
                    dx = 0.72 * seg_len
                    dy = -0.68 * seg_len
                else:
                    dx = seg_len
                    dy = 0.0
                hx = (bx + dx * (idx - 1)) * sign
                hy = by + dy * (idx - 1)
                tx = (bx + dx * idx) * sign
                ty = by + dy * idx
                bone_name = f"{finger}_0{idx}_{side}"
                specs.append(
                    BoneSpec(
                        name=bone_name,
                        parent=parent_name,
                        head=(hx, hy, bz),
                        tail=(tx, ty, bz - 0.004 * idx),
                        use_deform=True,
                        use_connect=(idx > 1),
                        category="hand",
                        ue5_name=bone_name,
                        unity_humanoid_bone=f"{unity_side} {unity_finger} {phalanx}",
                        rigify_def_name=f"DEF-f_{finger}.0{idx}.{rig_side}" if finger != "thumb" else f"DEF-thumb.0{idx}.{rig_side}",
                    )
                )
                parent_name = bone_name
    return specs


def _ik_control_specs() -> list[BoneSpec]:
    """Generate non-deforming IK target and pole control bones."""
    specs: list[BoneSpec] = []
    for side, sign in (("l", 1.0), ("r", -1.0)):
        specs.extend(
            [
                BoneSpec(
                    name=f"ik_hand_{side}",
                    parent="root",
                    head=(0.655 * sign, -0.015, 1.35),
                    tail=(0.745 * sign, -0.015, 1.35),
                    use_deform=False,
                    use_connect=False,
                    category="ik",
                ),
                BoneSpec(
                    name=f"pole_hand_{side}",
                    parent="root",
                    head=(0.415 * sign, 0.35, 1.37),
                    tail=(0.415 * sign, 0.45, 1.37),
                    use_deform=False,
                    use_connect=False,
                    category="pole",
                ),
                BoneSpec(
                    name=f"ik_foot_{side}",
                    parent="root",
                    head=(0.095 * sign, 0.01, 0.08),
                    tail=(0.095 * sign, -0.10, 0.02),
                    use_deform=False,
                    use_connect=False,
                    category="ik",
                ),
                BoneSpec(
                    name=f"pole_foot_{side}",
                    parent="root",
                    head=(0.095 * sign, -0.35, 0.49),
                    tail=(0.095 * sign, -0.45, 0.49),
                    use_deform=False,
                    use_connect=False,
                    category="pole",
                ),
            ]
        )
    return specs


def build_humanoid_skeleton_spec(
    height_m: float = STANDARD_HEIGHT_M,
    *,
    include_fingers: bool = True,
    include_ik_controls: bool = True,
) -> list[BoneSpec]:
    """Build the ordered humanoid skeleton specification scaled to `height_m`."""
    if height_m <= 0.1 or height_m > 10.0:
        raise ValueError(f"height_m must be in (0.1, 10.0], got {height_m}")
    scale = height_m / STANDARD_HEIGHT_M
    raw: list[BoneSpec] = [*_CORE_BONES, *_mirror_side_specs()]
    if include_fingers:
        raw.extend(_finger_specs())
    if include_ik_controls:
        raw.extend(_ik_control_specs())
    return [bone.scaled(scale) for bone in raw]


def get_required_deform_bone_names(*, include_fingers: bool = True) -> list[str]:
    """Return all required deforming bone names in parent-before-child order."""
    specs = build_humanoid_skeleton_spec(include_fingers=include_fingers, include_ik_controls=False)
    return [b.name for b in specs if b.use_deform]


def get_ue5_mannequin_mapping(*, include_fingers: bool = True) -> dict[str, str]:
    """Return `{rig_bone_name: ue5_mannequin_bone_name}` retargeting map."""
    specs = build_humanoid_skeleton_spec(include_fingers=include_fingers, include_ik_controls=False)
    return {b.name: b.ue5_name for b in specs if b.ue5_name}


def get_unity_humanoid_mapping(*, include_fingers: bool = True) -> dict[str, str]:
    """Return `{rig_bone_name: unity_humanoid_bone_name}` Avatar retargeting map."""
    specs = build_humanoid_skeleton_spec(include_fingers=include_fingers, include_ik_controls=False)
    return {b.name: b.unity_humanoid_bone for b in specs if b.unity_humanoid_bone}


def get_rigify_def_to_game_mapping(*, include_fingers: bool = True) -> dict[str, str]:
    """Return `{rigify_def_bone: game_bone_name}` mapping for Rigify baking."""
    specs = build_humanoid_skeleton_spec(include_fingers=include_fingers, include_ik_controls=False)
    return {b.rigify_def_name: b.name for b in specs if b.rigify_def_name}


def get_symmetry_pairs(specs: Sequence[BoneSpec]) -> list[tuple[str, str]]:
    """Return ordered `(left_bone, right_bone)` pairs for `_l`/`_r` symmetric bones."""
    by_name = {b.name for b in specs}
    pairs: list[tuple[str, str]] = []
    for bone in specs:
        if bone.name.endswith("_l"):
            counterpart = f"{bone.name[:-2]}_r"
            if counterpart in by_name:
                pairs.append((bone.name, counterpart))
    return pairs


def build_retarget_mapping_bundle(*, include_fingers: bool = True) -> dict[str, Any]:
    """Build combined UE5 Mannequin + Unity Humanoid + Rigify retargeting metadata."""
    specs = build_humanoid_skeleton_spec(include_fingers=include_fingers, include_ik_controls=True)
    return {
        "schema_version": "1.0.0",
        "skeleton_convention": "UE5_MANNEQUIN_COMPATIBLE_Z_UP_NEG_Y_FORWARD",
        "bone_count_total": len(specs),
        "bone_count_deform": sum(1 for b in specs if b.use_deform),
        "root_bone": "root",
        "symmetry_pairs": [list(p) for p in get_symmetry_pairs(specs)],
        "ue5_mannequin_map": get_ue5_mannequin_mapping(include_fingers=include_fingers),
        "unity_humanoid_map": get_unity_humanoid_mapping(include_fingers=include_fingers),
        "rigify_def_to_game_map": get_rigify_def_to_game_mapping(include_fingers=include_fingers),
        "hierarchy": {b.name: b.parent for b in specs},
    }


def export_retarget_mapping_json(out_path: Path, *, include_fingers: bool = True) -> Path:
    """Write the UE5/Unity retarget bone mapping JSON atomically with UTF-8 encoding."""
    resolved = out_path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    payload = build_retarget_mapping_bundle(include_fingers=include_fingers)
    tmp = resolved.with_suffix(resolved.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(resolved)
    return resolved
