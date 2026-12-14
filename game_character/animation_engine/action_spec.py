"""Procedural game action specifications, state-machine graph, and facial Blendshape specs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
from typing import Any, Sequence

REQUIRED_GAME_ACTIONS: tuple[str, ...] = (
    "Idle",
    "Walk",
    "Run",
    "Sprint",
    "Jump",
    "Fall",
    "Landing",
    "Attack",
    "HitReaction",
    "Dodge",
    "Roll",
    "Crouch",
    "Climb",
    "Death",
)

REQUIRED_FACIAL_SHAPE_KEYS: tuple[str, ...] = (
    "Basis",
    "eyeBlinkLeft",
    "eyeBlinkRight",
    "jawOpen",
    "mouthSmileLeft",
    "mouthSmileRight",
    "mouthFrownLeft",
    "mouthFrownRight",
    "browInnerUp",
    "mouthFunnel",
    "mouthPucker",
    "viseme_AA",
    "viseme_OH",
    "viseme_EE",
)


@dataclass(frozen=True)
class BoneKeyframe:
    """Normalized keyframe for a single pose bone (`phase_t` in `[0.0, 1.0]`)."""

    phase_t: float
    rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0)
    location_m: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def to_dict(self) -> dict[str, Any]:
        """Serialize keyframe to dictionary."""
        return asdict(self)


@dataclass(frozen=True)
class ActionSpec:
    """Definition of a single procedural game character animation clip."""

    name: str
    frame_start: int
    frame_end: int
    fps: int
    cyclic: bool
    supports_root_motion: bool
    root_displacement_m: tuple[float, float, float]
    description: str
    bone_tracks: dict[str, tuple[BoneKeyframe, ...]]
    blend_duration_s: float = 0.15
    interruptible: bool = True
    priority: int = 1
    transitions_to: tuple[str, ...] = ()

    def frame_for_phase(self, phase_t: float) -> int:
        """Convert normalized phase `[0.0, 1.0]` to an integer frame within `[frame_start, frame_end]`."""
        clamped = max(0.0, min(1.0, phase_t))
        span = self.frame_end - self.frame_start
        return int(round(self.frame_start + clamped * span))

    def to_dict(self) -> dict[str, Any]:
        """Serialize action spec to dictionary."""
        return {
            "name": self.name,
            "frame_start": self.frame_start,
            "frame_end": self.frame_end,
            "fps": self.fps,
            "cyclic": self.cyclic,
            "supports_root_motion": self.supports_root_motion,
            "root_displacement_m": list(self.root_displacement_m),
            "description": self.description,
            "blend_duration_s": self.blend_duration_s,
            "interruptible": self.interruptible,
            "priority": self.priority,
            "transitions_to": list(self.transitions_to),
            "bone_tracks": {
                bone: [kf.to_dict() for kf in kfs] for bone, kfs in self.bone_tracks.items()
            },
        }


@dataclass
class AnimationQAReport:
    """Quantitative quality-assurance report for a generated Blender animation clip."""

    action_name: str
    frame_start: int
    frame_end: int
    fps: int
    cyclic: bool
    root_motion_enabled: bool
    fcurve_count: int
    non_nan_transforms: bool
    valid_frame_range: bool
    root_displacement_m: list[float]
    root_displacement_norm_m: float
    loop_continuity_error: float
    loop_continuity_passed: bool
    max_pose_motion_rad: float
    preview_image: str | None = None
    passed: bool = False
    status: str = "FAIL"
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to JSON-ready dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AnimationQAReport:
        """Reconstruct AnimationQAReport from dictionary."""
        return cls(**data)


@dataclass
class BlendshapeAuditReport:
    """Audit report for facial Shape Keys (Blendshapes) and facial animation clip."""

    mesh_name: str
    present_shape_keys: list[str]
    missing_shape_keys: list[str]
    basis_is_first: bool
    per_key_max_delta_m: dict[str, float]
    zero_delta_keys: list[str]
    non_finite_keys: list[str]
    facial_clip_name: str
    facial_fcurve_count: int
    animated_shape_keys: list[str]
    passed: bool = False
    status: str = "FAIL"
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to JSON-ready dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BlendshapeAuditReport:
        """Reconstruct BlendshapeAuditReport from dictionary."""
        return cls(**data)


def _kf(
    t: float,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    loc: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> BoneKeyframe:
    return BoneKeyframe(phase_t=t, rotation_deg=rot, location_m=loc)


def _cyclic_sine_track(
    samples: int,
    amp_x: float = 0.0,
    amp_y: float = 0.0,
    amp_z: float = 0.0,
    phase_offset_rad: float = 0.0,
    bias_x: float = 0.0,
    bias_y: float = 0.0,
    bias_z: float = 0.0,
    loc_amp_z: float = 0.0,
    loc_freq_mult: float = 1.0,
) -> tuple[BoneKeyframe, ...]:
    """Generate a smooth periodic curve with exact endpoint continuity at t=0 and t=1."""
    keys: list[BoneKeyframe] = []
    for i in range(samples + 1):
        t = i / samples
        angle = 2.0 * math.pi * t + phase_offset_rad
        val = math.sin(angle)
        loc_z = loc_amp_z * math.sin(2.0 * math.pi * loc_freq_mult * t + phase_offset_rad)
        keys.append(
            _kf(
                t,
                rot=(bias_x + amp_x * val, bias_y + amp_y * val, bias_z + amp_z * val),
                loc=(0.0, 0.0, loc_z),
            )
        )
    # Enforce exact floating-point equality on first and last keyframes for cyclic verification.
    last = keys[-1]
    first = keys[0]
    if last.rotation_deg != first.rotation_deg or last.location_m != first.location_m:
        keys[-1] = _kf(1.0, rot=first.rotation_deg, loc=first.location_m)
    return tuple(keys)


def _build_default_action_specs() -> dict[str, ActionSpec]:
    """Construct procedural specifications for all 14 required game actions."""
    specs: list[ActionSpec] = [
        ActionSpec(
            name="Idle",
            frame_start=1,
            frame_end=61,
            fps=30,
            cyclic=True,
            supports_root_motion=False,
            root_displacement_m=(0.0, 0.0, 0.0),
            description="Balanced breathing idle stance with subtle chest and arm sway.",
            blend_duration_s=0.20,
            interruptible=True,
            priority=1,
            transitions_to=("Walk", "Run", "Jump", "Attack", "Dodge", "Roll", "Crouch", "Climb", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": _cyclic_sine_track(8, amp_x=1.5, loc_amp_z=0.008, loc_freq_mult=1.0),
                "spine_01": _cyclic_sine_track(8, amp_x=2.2),
                "spine_02": _cyclic_sine_track(8, amp_x=2.8),
                "head": _cyclic_sine_track(8, amp_x=-2.0, amp_z=2.5),
                "upperarm_l": _cyclic_sine_track(8, amp_x=2.0, bias_z=-6.0, bias_y=-55.0),
                "upperarm_r": _cyclic_sine_track(8, amp_x=-2.0, bias_z=6.0, bias_y=55.0),
                "lowerarm_l": _cyclic_sine_track(8, amp_z=3.0, bias_z=12.0),
                "lowerarm_r": _cyclic_sine_track(8, amp_z=-3.0, bias_z=-12.0),
            },
        ),
        ActionSpec(
            name="Walk",
            frame_start=1,
            frame_end=33,
            fps=30,
            cyclic=True,
            supports_root_motion=True,
            root_displacement_m=(0.0, -1.40, 0.0),
            description="Natural bipedal walk cycle facing -Y with counter-swinging arms.",
            blend_duration_s=0.18,
            interruptible=True,
            priority=2,
            transitions_to=("Idle", "Run", "Jump", "Attack", "Dodge", "Crouch", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": _cyclic_sine_track(8, amp_y=4.0, amp_z=5.0, loc_amp_z=0.025, loc_freq_mult=2.0),
                "spine_02": _cyclic_sine_track(8, amp_z=-6.0, bias_x=3.0),
                "thigh_l": _cyclic_sine_track(8, amp_x=26.0, phase_offset_rad=0.0),
                "thigh_r": _cyclic_sine_track(8, amp_x=26.0, phase_offset_rad=math.pi),
                "calf_l": _cyclic_sine_track(8, amp_x=22.0, bias_x=22.0, phase_offset_rad=-0.8),
                "calf_r": _cyclic_sine_track(8, amp_x=22.0, bias_x=22.0, phase_offset_rad=math.pi - 0.8),
                "foot_l": _cyclic_sine_track(8, amp_x=14.0, phase_offset_rad=0.5),
                "foot_r": _cyclic_sine_track(8, amp_x=14.0, phase_offset_rad=math.pi + 0.5),
                "upperarm_l": _cyclic_sine_track(8, amp_z=18.0, bias_y=-58.0, phase_offset_rad=math.pi),
                "upperarm_r": _cyclic_sine_track(8, amp_z=-18.0, bias_y=58.0, phase_offset_rad=0.0),
                "lowerarm_l": _cyclic_sine_track(8, amp_z=10.0, bias_z=18.0, phase_offset_rad=math.pi),
                "lowerarm_r": _cyclic_sine_track(8, amp_z=-10.0, bias_z=-18.0, phase_offset_rad=0.0),
            },
        ),
        ActionSpec(
            name="Run",
            frame_start=1,
            frame_end=25,
            fps=30,
            cyclic=True,
            supports_root_motion=True,
            root_displacement_m=(0.0, -2.60, 0.0),
            description="Athletic forward run cycle with forward torso lean and knee drive.",
            blend_duration_s=0.14,
            interruptible=True,
            priority=3,
            transitions_to=("Idle", "Walk", "Sprint", "Jump", "Roll", "Dodge", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": _cyclic_sine_track(8, amp_y=6.0, amp_z=8.0, bias_x=8.0, loc_amp_z=0.045, loc_freq_mult=2.0),
                "spine_02": _cyclic_sine_track(8, amp_z=-10.0, bias_x=10.0),
                "thigh_l": _cyclic_sine_track(8, amp_x=44.0, bias_x=-5.0, phase_offset_rad=0.0),
                "thigh_r": _cyclic_sine_track(8, amp_x=44.0, bias_x=-5.0, phase_offset_rad=math.pi),
                "calf_l": _cyclic_sine_track(8, amp_x=38.0, bias_x=42.0, phase_offset_rad=-0.9),
                "calf_r": _cyclic_sine_track(8, amp_x=38.0, bias_x=42.0, phase_offset_rad=math.pi - 0.9),
                "upperarm_l": _cyclic_sine_track(8, amp_z=30.0, bias_y=-52.0, phase_offset_rad=math.pi),
                "upperarm_r": _cyclic_sine_track(8, amp_z=-30.0, bias_y=52.0, phase_offset_rad=0.0),
                "lowerarm_l": _cyclic_sine_track(8, amp_z=16.0, bias_z=55.0),
                "lowerarm_r": _cyclic_sine_track(8, amp_z=-16.0, bias_z=-55.0),
            },
        ),
        ActionSpec(
            name="Sprint",
            frame_start=1,
            frame_end=19,
            fps=30,
            cyclic=True,
            supports_root_motion=True,
            root_displacement_m=(0.0, -3.80, 0.0),
            description="High-speed sprint cycle with aggressive forward lean and full arm pump.",
            blend_duration_s=0.12,
            interruptible=True,
            priority=4,
            transitions_to=("Run", "Walk", "Jump", "Roll", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": _cyclic_sine_track(8, amp_y=8.0, amp_z=10.0, bias_x=14.0, loc_amp_z=0.055, loc_freq_mult=2.0),
                "spine_02": _cyclic_sine_track(8, amp_z=-14.0, bias_x=16.0),
                "thigh_l": _cyclic_sine_track(8, amp_x=56.0, bias_x=-8.0, phase_offset_rad=0.0),
                "thigh_r": _cyclic_sine_track(8, amp_x=56.0, bias_x=-8.0, phase_offset_rad=math.pi),
                "calf_l": _cyclic_sine_track(8, amp_x=45.0, bias_x=50.0, phase_offset_rad=-1.0),
                "calf_r": _cyclic_sine_track(8, amp_x=45.0, bias_x=50.0, phase_offset_rad=math.pi - 1.0),
                "upperarm_l": _cyclic_sine_track(8, amp_z=42.0, bias_y=-48.0, phase_offset_rad=math.pi),
                "upperarm_r": _cyclic_sine_track(8, amp_z=-42.0, bias_y=48.0, phase_offset_rad=0.0),
                "lowerarm_l": _cyclic_sine_track(8, amp_z=20.0, bias_z=75.0),
                "lowerarm_r": _cyclic_sine_track(8, amp_z=-20.0, bias_z=-75.0),
            },
        ),
        ActionSpec(
            name="Jump",
            frame_start=1,
            frame_end=21,
            fps=30,
            cyclic=False,
            supports_root_motion=True,
            root_displacement_m=(0.0, -1.20, 0.85),
            description="Explosive takeoff crouch-to-airborne jump arc.",
            blend_duration_s=0.08,
            interruptible=False,
            priority=5,
            transitions_to=("Fall", "Landing", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": (
                    _kf(0.0, (12.0, 0.0, 0.0), (0.0, 0.0, -0.14)),
                    _kf(0.25, (-8.0, 0.0, 0.0), (0.0, 0.0, 0.04)),
                    _kf(0.7, (-4.0, 0.0, 0.0), (0.0, 0.0, 0.10)),
                    _kf(1.0, (5.0, 0.0, 0.0), (0.0, 0.0, 0.02)),
                ),
                "thigh_l": (_kf(0.0, (-45.0, 0, 0)), _kf(0.3, (15.0, 0, 0)), _kf(1.0, (-35.0, 0, 0))),
                "thigh_r": (_kf(0.0, (-45.0, 0, 0)), _kf(0.3, (15.0, 0, 0)), _kf(1.0, (-20.0, 0, 0))),
                "calf_l": (_kf(0.0, (70.0, 0, 0)), _kf(0.3, (8.0, 0, 0)), _kf(1.0, (60.0, 0, 0))),
                "calf_r": (_kf(0.0, (70.0, 0, 0)), _kf(0.3, (8.0, 0, 0)), _kf(1.0, (40.0, 0, 0))),
                "upperarm_l": (_kf(0.0, (0, -35, 25)), _kf(0.5, (0, 35, -15)), _kf(1.0, (0, 20, 0))),
                "upperarm_r": (_kf(0.0, (0, 35, -25)), _kf(0.5, (0, -35, 15)), _kf(1.0, (0, -20, 0))),
            },
        ),
        ActionSpec(
            name="Fall",
            frame_start=1,
            frame_end=25,
            fps=30,
            cyclic=True,
            supports_root_motion=False,
            root_displacement_m=(0.0, 0.0, 0.0),
            description="Airborne falling loop with raised balance arms and bent knees.",
            blend_duration_s=0.12,
            interruptible=True,
            priority=5,
            transitions_to=("Landing", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": _cyclic_sine_track(8, amp_x=3.0, bias_x=6.0, loc_amp_z=0.015),
                "spine_02": _cyclic_sine_track(8, amp_x=4.0, bias_x=8.0),
                "thigh_l": _cyclic_sine_track(8, amp_x=6.0, bias_x=-28.0),
                "thigh_r": _cyclic_sine_track(8, amp_x=-6.0, bias_x=-22.0),
                "calf_l": _cyclic_sine_track(8, amp_x=8.0, bias_x=52.0),
                "calf_r": _cyclic_sine_track(8, amp_x=-8.0, bias_x=44.0),
                "upperarm_l": _cyclic_sine_track(8, amp_y=12.0, bias_y=28.0),
                "upperarm_r": _cyclic_sine_track(8, amp_y=-12.0, bias_y=-28.0),
            },
        ),
        ActionSpec(
            name="Landing",
            frame_start=1,
            frame_end=19,
            fps=30,
            cyclic=False,
            supports_root_motion=False,
            root_displacement_m=(0.0, 0.0, 0.0),
            description="Impact absorption knee compression recovering to standing stance.",
            blend_duration_s=0.08,
            interruptible=True,
            priority=5,
            transitions_to=("Idle", "Walk", "Run", "Roll", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": (
                    _kf(0.0, (8.0, 0.0, 0.0), (0.0, 0.0, -0.02)),
                    _kf(0.35, (18.0, 0.0, 0.0), (0.0, 0.0, -0.24)),
                    _kf(1.0, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
                ),
                "spine_02": (_kf(0.0, (10, 0, 0)), _kf(0.35, (24, 0, 0)), _kf(1.0, (0, 0, 0))),
                "thigh_l": (_kf(0.0, (-24, 0, 0)), _kf(0.35, (-58, 0, 0)), _kf(1.0, (0, 0, 0))),
                "thigh_r": (_kf(0.0, (-24, 0, 0)), _kf(0.35, (-58, 0, 0)), _kf(1.0, (0, 0, 0))),
                "calf_l": (_kf(0.0, (42, 0, 0)), _kf(0.35, (92, 0, 0)), _kf(1.0, (0, 0, 0))),
                "calf_r": (_kf(0.0, (42, 0, 0)), _kf(0.35, (92, 0, 0)), _kf(1.0, (0, 0, 0))),
                "upperarm_l": (_kf(0.0, (0, 15, 0)), _kf(0.35, (0, -30, -20)), _kf(1.0, (0, -55, -5))),
                "upperarm_r": (_kf(0.0, (0, -15, 0)), _kf(0.35, (0, 30, 20)), _kf(1.0, (0, 55, 5))),
            },
        ),
        ActionSpec(
            name="Attack",
            frame_start=1,
            frame_end=25,
            fps=30,
            cyclic=False,
            supports_root_motion=True,
            root_displacement_m=(0.0, -0.60, 0.0),
            description="Melee windup, right-arm forward slash, and follow-through recovery.",
            blend_duration_s=0.10,
            interruptible=False,
            priority=6,
            transitions_to=("Idle", "Walk", "Dodge", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": (
                    _kf(0.0, (0, 0, 0), (0, 0, 0)),
                    _kf(0.25, (-5, 0, -28), (0, 0, -0.04)),
                    _kf(0.55, (12, 0, 38), (0, 0, -0.06)),
                    _kf(1.0, (0, 0, 0), (0, 0, 0)),
                ),
                "spine_02": (
                    _kf(0.0, (0, 0, 0)),
                    _kf(0.25, (-8, 0, -24)),
                    _kf(0.55, (18, 0, 32)),
                    _kf(1.0, (0, 0, 0)),
                ),
                "upperarm_r": (
                    _kf(0.0, (0, 50, 0)),
                    _kf(0.25, (-35, -35, -40)),
                    _kf(0.55, (25, 10, 68)),
                    _kf(1.0, (0, 50, 0)),
                ),
                "lowerarm_r": (
                    _kf(0.0, (0, 0, -25)),
                    _kf(0.25, (0, 0, -70)),
                    _kf(0.55, (0, 0, -12)),
                    _kf(1.0, (0, 0, -25)),
                ),
                "upperarm_l": (
                    _kf(0.0, (0, -50, 0)),
                    _kf(0.25, (15, -30, 25)),
                    _kf(0.55, (-15, -40, -30)),
                    _kf(1.0, (0, -50, 0)),
                ),
            },
        ),
        ActionSpec(
            name="HitReaction",
            frame_start=1,
            frame_end=17,
            fps=30,
            cyclic=False,
            supports_root_motion=False,
            root_displacement_m=(0.0, 0.25, 0.0),
            description="Upper-body stagger backward from frontal impact.",
            blend_duration_s=0.06,
            interruptible=False,
            priority=8,
            transitions_to=("Idle", "Walk", "Dodge", "Death"),
            bone_tracks={
                "pelvis": (_kf(0.0, (0, 0, 0)), _kf(0.25, (-14, 0, 8), (0, 0.06, -0.05)), _kf(1.0, (0, 0, 0))),
                "spine_02": (_kf(0.0, (0, 0, 0)), _kf(0.25, (-28, 6, 12)), _kf(1.0, (0, 0, 0))),
                "head": (_kf(0.0, (0, 0, 0)), _kf(0.25, (-24, 0, -10)), _kf(1.0, (0, 0, 0))),
                "upperarm_l": (_kf(0.0, (0, -52, 0)), _kf(0.25, (0, 10, -20)), _kf(1.0, (0, -52, 0))),
                "upperarm_r": (_kf(0.0, (0, 52, 0)), _kf(0.25, (0, -10, 20)), _kf(1.0, (0, 52, 0))),
            },
        ),
        ActionSpec(
            name="Dodge",
            frame_start=1,
            frame_end=19,
            fps=30,
            cyclic=False,
            supports_root_motion=True,
            root_displacement_m=(1.35, -0.35, 0.0),
            description="Quick lateral sidestep dash with crouched guard.",
            blend_duration_s=0.07,
            interruptible=False,
            priority=7,
            transitions_to=("Idle", "Walk", "Run", "Attack", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": (
                    _kf(0.0, (0, 0, 0), (0, 0, 0)),
                    _kf(0.4, (14, -18, 0), (0, 0, -0.18)),
                    _kf(1.0, (0, 0, 0), (0, 0, 0)),
                ),
                "spine_02": (_kf(0.0, (0, 0, 0)), _kf(0.4, (18, -14, 15)), _kf(1.0, (0, 0, 0))),
                "thigh_l": (_kf(0.0, (0, 0, 0)), _kf(0.4, (-36, 0, 14)), _kf(1.0, (0, 0, 0))),
                "thigh_r": (_kf(0.0, (0, 0, 0)), _kf(0.4, (-22, 0, -18)), _kf(1.0, (0, 0, 0))),
                "calf_l": (_kf(0.0, (0, 0, 0)), _kf(0.4, (58, 0, 0)), _kf(1.0, (0, 0, 0))),
                "calf_r": (_kf(0.0, (0, 0, 0)), _kf(0.4, (45, 0, 0)), _kf(1.0, (0, 0, 0))),
            },
        ),
        ActionSpec(
            name="Roll",
            frame_start=1,
            frame_end=27,
            fps=30,
            cyclic=False,
            supports_root_motion=True,
            root_displacement_m=(0.0, -2.10, 0.0),
            description="360-degree forward combat tuck roll and stand-up.",
            blend_duration_s=0.08,
            interruptible=False,
            priority=7,
            transitions_to=("Idle", "Walk", "Run", "Crouch", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": (
                    _kf(0.0, (10, 0, 0), (0, 0, -0.10)),
                    _kf(0.25, (95, 0, 0), (0, 0, -0.45)),
                    _kf(0.50, (185, 0, 0), (0, 0, -0.50)),
                    _kf(0.75, (280, 0, 0), (0, 0, -0.35)),
                    _kf(1.0, (360, 0, 0), (0, 0, 0.0)),
                ),
                "spine_01": (_kf(0.0, (15, 0, 0)), _kf(0.5, (42, 0, 0)), _kf(1.0, (0, 0, 0))),
                "spine_02": (_kf(0.0, (20, 0, 0)), _kf(0.5, (45, 0, 0)), _kf(1.0, (0, 0, 0))),
                "thigh_l": (_kf(0.0, (-35, 0, 0)), _kf(0.5, (-85, 0, 0)), _kf(1.0, (0, 0, 0))),
                "thigh_r": (_kf(0.0, (-35, 0, 0)), _kf(0.5, (-85, 0, 0)), _kf(1.0, (0, 0, 0))),
                "calf_l": (_kf(0.0, (65, 0, 0)), _kf(0.5, (115, 0, 0)), _kf(1.0, (0, 0, 0))),
                "calf_r": (_kf(0.0, (65, 0, 0)), _kf(0.5, (115, 0, 0)), _kf(1.0, (0, 0, 0))),
            },
        ),
        ActionSpec(
            name="Crouch",
            frame_start=1,
            frame_end=41,
            fps=30,
            cyclic=True,
            supports_root_motion=False,
            root_displacement_m=(0.0, 0.0, 0.0),
            description="Stealth crouched idle loop with lowered center of gravity.",
            blend_duration_s=0.16,
            interruptible=True,
            priority=2,
            transitions_to=("Idle", "Walk", "Roll", "Attack", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": _cyclic_sine_track(8, amp_x=2.0, bias_x=18.0, loc_amp_z=0.012),
                "spine_02": _cyclic_sine_track(8, amp_x=2.5, bias_x=14.0),
                "head": _cyclic_sine_track(8, amp_x=-2.0, bias_x=-22.0),
                "thigh_l": _cyclic_sine_track(8, amp_x=2.0, bias_x=-62.0),
                "thigh_r": _cyclic_sine_track(8, amp_x=2.0, bias_x=-52.0),
                "calf_l": _cyclic_sine_track(8, amp_x=3.0, bias_x=96.0),
                "calf_r": _cyclic_sine_track(8, amp_x=3.0, bias_x=88.0),
                "upperarm_l": _cyclic_sine_track(8, amp_z=3.0, bias_y=-40.0, bias_z=22.0),
                "upperarm_r": _cyclic_sine_track(8, amp_z=-3.0, bias_y=40.0, bias_z=-22.0),
            },
        ),
        ActionSpec(
            name="Climb",
            frame_start=1,
            frame_end=37,
            fps=30,
            cyclic=True,
            supports_root_motion=True,
            root_displacement_m=(0.0, 0.0, 1.20),
            description="Alternating hand-over-hand vertical ladder/wall climb cycle.",
            blend_duration_s=0.18,
            interruptible=True,
            priority=4,
            transitions_to=("Idle", "Jump", "Fall", "HitReaction", "Death"),
            bone_tracks={
                "pelvis": _cyclic_sine_track(8, amp_y=6.0, amp_z=5.0, loc_amp_z=0.03, loc_freq_mult=2.0),
                "spine_02": _cyclic_sine_track(8, amp_z=-6.0, bias_x=8.0),
                "upperarm_l": _cyclic_sine_track(8, amp_z=32.0, bias_y=55.0, phase_offset_rad=0.0),
                "upperarm_r": _cyclic_sine_track(8, amp_z=-32.0, bias_y=-55.0, phase_offset_rad=math.pi),
                "lowerarm_l": _cyclic_sine_track(8, amp_z=22.0, bias_z=55.0, phase_offset_rad=0.0),
                "lowerarm_r": _cyclic_sine_track(8, amp_z=-22.0, bias_z=-55.0, phase_offset_rad=math.pi),
                "thigh_l": _cyclic_sine_track(8, amp_x=28.0, bias_x=-42.0, phase_offset_rad=math.pi),
                "thigh_r": _cyclic_sine_track(8, amp_x=28.0, bias_x=-42.0, phase_offset_rad=0.0),
                "calf_l": _cyclic_sine_track(8, amp_x=26.0, bias_x=64.0, phase_offset_rad=math.pi),
                "calf_r": _cyclic_sine_track(8, amp_x=26.0, bias_x=64.0, phase_offset_rad=0.0),
            },
        ),
        ActionSpec(
            name="Death",
            frame_start=1,
            frame_end=35,
            fps=30,
            cyclic=False,
            supports_root_motion=False,
            root_displacement_m=(0.0, 0.0, 0.0),
            description="Terminal collapse onto ground plane with limp limbs.",
            blend_duration_s=0.10,
            interruptible=False,
            priority=10,
            transitions_to=(),
            bone_tracks={
                "pelvis": (
                    _kf(0.0, (0, 0, 0), (0, 0, 0)),
                    _kf(0.35, (-22, 8, 0), (0, 0.12, -0.28)),
                    _kf(0.75, (-72, 12, 5), (0, 0.36, -0.74)),
                    _kf(1.0, (-86, 10, 6), (0, 0.45, -0.82)),
                ),
                "spine_01": (_kf(0.0, (0, 0, 0)), _kf(0.4, (-18, 0, 0)), _kf(1.0, (-8, 0, 0))),
                "spine_02": (_kf(0.0, (0, 0, 0)), _kf(0.4, (-20, 4, 8)), _kf(1.0, (-5, 0, 5))),
                "head": (_kf(0.0, (0, 0, 0)), _kf(0.5, (-25, 12, -15)), _kf(1.0, (-12, 18, -20))),
                "upperarm_l": (_kf(0.0, (0, -52, 0)), _kf(0.6, (0, -25, -35)), _kf(1.0, (0, -10, -55))),
                "upperarm_r": (_kf(0.0, (0, 52, 0)), _kf(0.6, (0, 20, 40)), _kf(1.0, (0, 10, 60))),
                "thigh_l": (_kf(0.0, (0, 0, 0)), _kf(0.4, (-25, 0, 0)), _kf(1.0, (-10, 0, 14))),
                "thigh_r": (_kf(0.0, (0, 0, 0)), _kf(0.4, (-18, 0, 0)), _kf(1.0, (-8, 0, -12))),
                "calf_l": (_kf(0.0, (0, 0, 0)), _kf(0.4, (45, 0, 0)), _kf(1.0, (14, 0, 0))),
                "calf_r": (_kf(0.0, (0, 0, 0)), _kf(0.4, (35, 0, 0)), _kf(1.0, (12, 0, 0))),
            },
        ),
    ]
    return {spec.name: spec for spec in specs}


DEFAULT_ACTION_SPECS: dict[str, ActionSpec] = _build_default_action_specs()


def get_action_spec(name: str) -> ActionSpec:
    """Return the ActionSpec for one of the 14 required game actions."""
    if name not in DEFAULT_ACTION_SPECS:
        raise KeyError(f"Unknown action {name!r}; expected one of {REQUIRED_GAME_ACTIONS}")
    return DEFAULT_ACTION_SPECS[name]


def get_all_action_specs(names: Sequence[str] | None = None) -> list[ActionSpec]:
    """Return ordered list of ActionSpecs for requested names or all 14 actions."""
    target_names = list(names) if names is not None else list(REQUIRED_GAME_ACTIONS)
    return [get_action_spec(name) for name in target_names]


def build_state_machine_spec(actions: Sequence[ActionSpec] | None = None) -> dict[str, Any]:
    """Build an engine-agnostic animation state-machine transition graph dictionary."""
    selected = list(actions) if actions is not None else get_all_action_specs()
    states: dict[str, Any] = {}
    transitions: list[dict[str, Any]] = []
    for spec in selected:
        states[spec.name] = {
            "clip_name": spec.name,
            "frame_start": spec.frame_start,
            "frame_end": spec.frame_end,
            "fps": spec.fps,
            "duration_seconds": round((spec.frame_end - spec.frame_start) / spec.fps, 4),
            "cyclic": spec.cyclic,
            "supports_root_motion": spec.supports_root_motion,
            "interruptible": spec.interruptible,
            "priority": spec.priority,
            "terminal": len(spec.transitions_to) == 0,
        }
        for target in spec.transitions_to:
            transitions.append(
                {
                    "from": spec.name,
                    "to": target,
                    "blend_duration_s": spec.blend_duration_s,
                    "can_interrupt": spec.interruptible,
                    "condition": f"trigger_{target.lower()}",
                }
            )
    return {
        "schema_version": "1.0.0",
        "entry_state": "Idle",
        "terminal_states": [s.name for s in selected if len(s.transitions_to) == 0],
        "state_count": len(states),
        "transition_count": len(transitions),
        "states": states,
        "transitions": transitions,
    }


def export_state_machine_json(
    out_path: Path,
    actions: Sequence[ActionSpec] | None = None,
) -> Path:
    """Write the animation state-machine JSON atomically with UTF-8 encoding."""
    resolved = out_path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    payload = build_state_machine_spec(actions)
    tmp = resolved.with_suffix(resolved.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(resolved)
    return resolved


DEFAULT_FACIAL_CLIP_CURVES: dict[str, tuple[tuple[int, float], ...]] = {
    "eyeBlinkLeft": ((1, 0.0), (5, 0.0), (8, 1.0), (11, 0.0), (48, 0.0)),
    "eyeBlinkRight": ((1, 0.0), (5, 0.0), (8, 1.0), (11, 0.0), (48, 0.0)),
    "browInnerUp": ((1, 0.0), (12, 0.8), (22, 0.2), (36, 0.0), (48, 0.0)),
    "mouthSmileLeft": ((1, 0.0), (10, 0.85), (20, 0.0), (48, 0.0)),
    "mouthSmileRight": ((1, 0.0), (10, 0.85), (20, 0.0), (48, 0.0)),
    "mouthFrownLeft": ((1, 0.0), (20, 0.0), (26, 0.65), (32, 0.0), (48, 0.0)),
    "mouthFrownRight": ((1, 0.0), (20, 0.0), (26, 0.65), (32, 0.0), (48, 0.0)),
    "jawOpen": ((1, 0.0), (14, 0.7), (20, 0.15), (30, 0.6), (40, 0.0), (48, 0.0)),
    "mouthFunnel": ((1, 0.0), (24, 0.0), (29, 0.8), (35, 0.0), (48, 0.0)),
    "mouthPucker": ((1, 0.0), (30, 0.0), (34, 0.75), (40, 0.0), (48, 0.0)),
    "viseme_AA": ((1, 0.0), (12, 0.0), (16, 1.0), (21, 0.0), (48, 0.0)),
    "viseme_OH": ((1, 0.0), (22, 0.0), (28, 1.0), (34, 0.0), (48, 0.0)),
    "viseme_EE": ((1, 0.0), (35, 0.0), (40, 1.0), (45, 0.0), (48, 0.0)),
}
