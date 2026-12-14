"""Offline prompt-pack builder, synthetic turnaround sheet generator, and opt-in paid API guard."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw

from game_character.core.security import validate_safe_path

from .reference_manager import ReferenceManager
from .types import (
    ALL_TURNAROUND_VIEWS,
    ActionPoseFrame,
    ActionReferenceSheetSpec,
    ArmorPieceSpec,
    CharacterDesignSpec,
    CharacterGenre,
    ClothingLayerRole,
    ClothingLayerSpec,
    ColorPaletteSpec,
    PromptPack,
    PromptViewEntry,
    ReferenceAssetRecord,
    ReferenceAssetType,
    ReferencePose,
    SyntheticTurnaroundResult,
    TurnaroundView,
    WeaponSpec,
)


class PaidApiDisabledError(PermissionError):
    """Raised when a paid image generation API call is attempted without explicit opt-in."""


class PaidApiKeyMissingError(RuntimeError):
    """Raised when allow_paid_api=True is requested without the required API key env var."""


_GENRE_STYLE_MAP: dict[CharacterGenre, dict[str, object]] = {
    CharacterGenre.SCI_FI: {
        "archetype": "sleek_exo_operative",
        "style_notes": "hard-surface EVA suit paneling, matte ceramic armor, emissive telemetry seams",
        "palette": ColorPaletteSpec(
            primary_hex="#28384D",
            secondary_hex="#8D99AE",
            accent_hex="#38BDF8",
            skin_hex="#D9B398",
            hair_hex="#23272F",
        ),
        "clothing": [
            ClothingLayerSpec(
                layer_id="scifi_undersuit",
                name="Pressurized Thermal Undersuit",
                role=ClothingLayerRole.INNER_LAYER,
                layer_order=1,
                coverage_regions=["torso", "arms", "legs"],
                material_type="ribbed_neoprene",
                primary_color_hex="#28384D",
                thickness_mm=4.0,
            ),
            ClothingLayerSpec(
                layer_id="scifi_harness",
                name="Zero-G Utility Harness",
                role=ClothingLayerRole.MID_LAYER,
                layer_order=2,
                coverage_regions=["shoulders", "waist"],
                material_type="ballistic_nylon",
                primary_color_hex="#1F2937",
                secondary_color_hex="#38BDF8",
                thickness_mm=6.0,
                physics_candidate=True,
            ),
        ],
        "armor": [
            ArmorPieceSpec(
                piece_id="scifi_cuirass",
                name="Composite Chest Rig & Pauldrons",
                mount_region="upper_torso",
                material_type="ceramic_composite",
                color_hex="#8D99AE",
                accent_color_hex="#38BDF8",
            )
        ],
        "weapons": [
            WeaponSpec(
                weapon_id="scifi_carbine",
                name="Pulse Carbine",
                weapon_class="energy_rifle",
                length_m=0.82,
                primary_color_hex="#2B303A",
                accent_color_hex="#38BDF8",
            )
        ],
    },
    CharacterGenre.FANTASY: {
        "archetype": "heroic_knight_ranger",
        "style_notes": "layered linen tunic, oiled leather brigandine, forged steel pauldrons, weathered cloak",
        "palette": ColorPaletteSpec(
            primary_hex="#3B2F2F",
            secondary_hex="#7C8594",
            accent_hex="#D4A438",
            skin_hex="#DDB89E",
            hair_hex="#4A2E1B",
        ),
        "clothing": [
            ClothingLayerSpec(
                layer_id="fantasy_tunic",
                name="Quilted Gambeson Tunic",
                role=ClothingLayerRole.INNER_LAYER,
                layer_order=1,
                coverage_regions=["torso", "upper_legs"],
                material_type="quilted_linen",
                primary_color_hex="#3B2F2F",
                thickness_mm=6.0,
                physics_candidate=True,
            ),
            ClothingLayerSpec(
                layer_id="fantasy_cloak",
                name="Traveler Mantle Cloak",
                role=ClothingLayerRole.ACCESSORY,
                layer_order=4,
                coverage_regions=["shoulders", "back"],
                material_type="heavy_wool",
                primary_color_hex="#4F3824",
                secondary_color_hex="#D4A438",
                thickness_mm=4.5,
                physics_candidate=True,
            ),
        ],
        "armor": [
            ArmorPieceSpec(
                piece_id="fantasy_plate",
                name="Engraved Steel Breastplate & Pauldrons",
                mount_region="torso_shoulders",
                material_type="forged_steel",
                color_hex="#7C8594",
                accent_color_hex="#D4A438",
            )
        ],
        "weapons": [
            WeaponSpec(
                weapon_id="fantasy_longsword",
                name="Runed Bastard Sword",
                weapon_class="melee_blade",
                length_m=1.15,
                primary_color_hex="#7C8594",
                accent_color_hex="#D4A438",
            )
        ],
    },
    CharacterGenre.MODERN_MILITARY: {
        "archetype": "tactical_operator",
        "style_notes": "realistic combat BDU, MOLLE plate carrier, ballistic knee pads, grounded matte textiles",
        "palette": ColorPaletteSpec(
            primary_hex="#4B533E",
            secondary_hex="#6B6251",
            accent_hex="#B59E6E",
            skin_hex="#D2A98E",
            hair_hex="#2B2623",
        ),
        "clothing": [
            ClothingLayerSpec(
                layer_id="mil_bdu",
                name="Ripstop Combat Uniform",
                role=ClothingLayerRole.INNER_LAYER,
                layer_order=1,
                coverage_regions=["torso", "arms", "legs"],
                material_type="ripstop_cotton",
                primary_color_hex="#4B533E",
                thickness_mm=3.5,
            )
        ],
        "armor": [
            ArmorPieceSpec(
                piece_id="mil_carrier",
                name="MOLLE Plate Carrier & Knee Guards",
                mount_region="torso_knees",
                material_type="cordura_kevlar",
                color_hex="#6B6251",
                accent_color_hex="#B59E6E",
            )
        ],
        "weapons": [
            WeaponSpec(
                weapon_id="mil_carbine",
                name="Modular Tactical Carbine",
                weapon_class="assault_rifle",
                length_m=0.88,
                primary_color_hex="#26282A",
                accent_color_hex="#B59E6E",
            )
        ],
    },
    CharacterGenre.CYBERPUNK: {
        "archetype": "street_cyber_runner",
        "style_notes": "high-collar techwear jacket, exposed cybernetic limb seams, neon trim piping",
        "palette": ColorPaletteSpec(
            primary_hex="#1D202B",
            secondary_hex="#4C566A",
            accent_hex="#FF2E88",
            skin_hex="#DFB9A2",
            hair_hex="#18D4C8",
        ),
        "clothing": [
            ClothingLayerSpec(
                layer_id="cp_jacket",
                name="High-Collar Techwear Jacket",
                role=ClothingLayerRole.MID_LAYER,
                layer_order=2,
                coverage_regions=["torso", "arms"],
                material_type="coated_synthetic",
                primary_color_hex="#1D202B",
                secondary_color_hex="#FF2E88",
                thickness_mm=5.0,
                physics_candidate=True,
            )
        ],
        "armor": [
            ArmorPieceSpec(
                piece_id="cp_forearms",
                name="Carbon Cyber-Arm Plating",
                mount_region="forearms_shoulders",
                material_type="carbon_fiber_titanium",
                color_hex="#4C566A",
                accent_color_hex="#FF2E88",
            )
        ],
        "weapons": [
            WeaponSpec(
                weapon_id="cp_smart_smg",
                name="Smart Submachine Gun",
                weapon_class="smart_firearm",
                length_m=0.58,
                handedness="one_handed",
                primary_color_hex="#222630",
                accent_color_hex="#FF2E88",
            )
        ],
    },
    CharacterGenre.ANIME: {
        "archetype": "stylized_action_protagonist",
        "style_notes": "clean silhouette shapes, expressive hair clumps, layered coat tails, bold color blocking",
        "palette": ColorPaletteSpec(
            primary_hex="#253659",
            secondary_hex="#D9E2EC",
            accent_hex="#F25F5C",
            skin_hex="#F2D1BD",
            hair_hex="#334E68",
        ),
        "clothing": [
            ClothingLayerSpec(
                layer_id="anime_coat",
                name="Split-Tail Stylized Combat Coat",
                role=ClothingLayerRole.MID_LAYER,
                layer_order=2,
                coverage_regions=["torso", "arms", "thighs"],
                material_type="stylized_broadcloth",
                primary_color_hex="#253659",
                secondary_color_hex="#F25F5C",
                thickness_mm=4.0,
                physics_candidate=True,
            )
        ],
        "armor": [
            ArmorPieceSpec(
                piece_id="anime_shoulder_guard",
                name="Asymmetric Guard & Buckle Harness",
                mount_region="left_shoulder_chest",
                material_type="painted_alloy",
                color_hex="#D9E2EC",
                accent_color_hex="#F25F5C",
                symmetry=False,
            )
        ],
        "weapons": [
            WeaponSpec(
                weapon_id="anime_katana",
                name="Resonance Katana",
                weapon_class="melee_blade",
                length_m=1.08,
                primary_color_hex="#1B2230",
                accent_color_hex="#F25F5C",
            )
        ],
    },
    CharacterGenre.REALISTIC: {
        "archetype": "grounded_contemporary_human",
        "style_notes": "anatomically realistic human proportions, natural skin pores, tailored textile folds",
        "palette": ColorPaletteSpec(
            primary_hex="#39434D",
            secondary_hex="#6D5A4B",
            accent_hex="#A37B54",
            skin_hex="#D7B196",
            hair_hex="#3A2D24",
        ),
        "clothing": [
            ClothingLayerSpec(
                layer_id="real_shirt",
                name="Henley Knit Base Shirt",
                role=ClothingLayerRole.INNER_LAYER,
                layer_order=1,
                coverage_regions=["torso", "arms"],
                material_type="cotton_knit",
                primary_color_hex="#39434D",
                thickness_mm=2.5,
            ),
            ClothingLayerSpec(
                layer_id="real_jacket",
                name="Waxed Canvas Field Jacket",
                role=ClothingLayerRole.MID_LAYER,
                layer_order=2,
                coverage_regions=["torso", "arms"],
                material_type="waxed_canvas",
                primary_color_hex="#6D5A4B",
                thickness_mm=4.5,
                physics_candidate=True,
            ),
        ],
        "armor": [],
        "weapons": [
            WeaponSpec(
                weapon_id="real_utility_knife",
                name="Survival Field Knife",
                weapon_class="sidearm_blade",
                length_m=0.28,
                handedness="one_handed",
                holster_socket="hip_right",
                primary_color_hex="#3A3D40",
                accent_color_hex="#A37B54",
            )
        ],
    },
    CharacterGenre.MONSTER_NONHUMAN: {
        "archetype": "bipedal_chitin_behemoth",
        "style_notes": "biomechanical carapace plates, digitized tendons, elongated silhouette, organic asymmetry",
        "palette": ColorPaletteSpec(
            primary_hex="#3D4A3A",
            secondary_hex="#6B5E4C",
            accent_hex="#D96B27",
            skin_hex="#55614E",
            hair_hex="#262A22",
        ),
        "clothing": [
            ClothingLayerSpec(
                layer_id="monster_hide",
                name="Armored Dermal Hide",
                role=ClothingLayerRole.BASE_BODY,
                layer_order=0,
                coverage_regions=["full_body"],
                material_type="scaled_dermis",
                primary_color_hex="#55614E",
                thickness_mm=8.0,
                detachable=False,
            )
        ],
        "armor": [
            ArmorPieceSpec(
                piece_id="monster_carapace",
                name="Dorsal Chitin Carapace & Crest",
                mount_region="shoulders_spine_forearms",
                material_type="chitin_bone",
                color_hex="#6B5E4C",
                accent_color_hex="#D96B27",
            )
        ],
        "weapons": [
            WeaponSpec(
                weapon_id="monster_bioblade",
                name="Forearm Bone Scythe",
                weapon_class="natural_weapon",
                length_m=0.65,
                handedness="integrated",
                primary_color_hex="#6B5E4C",
                accent_color_hex="#D96B27",
            )
        ],
    },
}


def _default_action_sheets() -> list[ActionReferenceSheetSpec]:
    return [
        ActionReferenceSheetSpec(
            sheet_id="locomotion_and_combat_sheet",
            action_name="Core Locomotion & Combat Silhouette Sheet",
            poses=[
                ActionPoseFrame(
                    pose_name="Idle",
                    phase="neutral_ready",
                    silhouette_focus="balanced weight distribution, clear chest silhouette",
                    weapon_drawn=False,
                ),
                ActionPoseFrame(
                    pose_name="Walk",
                    phase="passing_stride",
                    silhouette_focus="counter-rotated hips and shoulders, natural arm swing",
                    weapon_drawn=False,
                ),
                ActionPoseFrame(
                    pose_name="Attack",
                    phase="strike_apex",
                    silhouette_focus="extended reach, dynamic torso twist, clear weapon arc",
                    weapon_drawn=True,
                ),
                ActionPoseFrame(
                    pose_name="Dodge",
                    phase="evasive_lean",
                    silhouette_focus="low center of mass, trailing cloth/cape clarity",
                    weapon_drawn=False,
                ),
            ],
        )
    ]


def create_design_spec(
    character_id: str,
    name: str,
    genre: CharacterGenre,
    *,
    pose: ReferencePose = ReferencePose.A_POSE,
    target_height_m: float = 1.75,
    views: list[TurnaroundView] | None = None,
) -> CharacterDesignSpec:
    """Create a genre-populated `CharacterDesignSpec` with sensible defaults."""
    preset = _GENRE_STYLE_MAP[genre]
    head_ratio = 6.5 if genre == CharacterGenre.ANIME else (7.0 if genre == CharacterGenre.MONSTER_NONHUMAN else 7.5)
    return CharacterDesignSpec(
        character_id=character_id,
        name=name,
        genre=genre,
        pose=pose,
        target_height_m=target_height_m,
        head_to_body_ratio=head_ratio,
        body_archetype=str(preset["archetype"]),
        style_notes=str(preset["style_notes"]),
        palette=preset["palette"],  # type: ignore[arg-type]
        views=views or list(ALL_TURNAROUND_VIEWS),
        clothing_layers=list(preset["clothing"]),  # type: ignore[arg-type]
        armor_pieces=list(preset["armor"]),  # type: ignore[arg-type]
        weapons=list(preset["weapons"]),  # type: ignore[arg-type]
        action_sheets=_default_action_sheets(),
    )


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    return (
        int(cleaned[0:2], 16),
        int(cleaned[2:4], 16),
        int(cleaned[4:6], 16),
    )


def build_prompt_pack(
    spec: CharacterDesignSpec,
    output_dir: Path | None = None,
) -> PromptPack:
    """Generate a deterministic offline multi-view prompt pack (zero network/API calls)."""
    pose_desc = (
        "strict symmetrical T-Pose, arms horizontal at 90 degrees, palms down"
        if spec.pose == ReferencePose.T_POSE
        else "strict symmetrical A-Pose, arms angled down 45 degrees from torso, neutral stance"
    )
    clothing_text = ", ".join(
        f"{layer.name} ({layer.role.value}, {layer.material_type})"
        for layer in sorted(spec.clothing_layers, key=lambda x: x.layer_order)
    ) or "minimal fitted base suit"
    armor_text = ", ".join(
        f"{piece.name} on {piece.mount_region} ({piece.material_type})"
        for piece in spec.armor_pieces
    ) or "no heavy plate armor"
    weapon_text = ", ".join(
        f"{w.name} ({w.weapon_class}, {w.length_m:.2f}m)" for w in spec.weapons
    ) or "unarmed"

    palette_text = (
        f"primary {spec.palette.primary_hex}, secondary {spec.palette.secondary_hex}, "
        f"accent {spec.palette.accent_hex}, skin {spec.palette.skin_hex}, hair {spec.palette.hair_hex}"
    )
    master_prompt = (
        f"Game character production turnaround sheet for {spec.name}, genre {spec.genre.value}, "
        f"archetype {spec.body_archetype}, {pose_desc}, target height {spec.target_height_m:.2f}m, "
        f"clean neutral studio gray background, even diffused studio lighting, orthographic alignment "
        f"lines across head crown, shoulders, waist, knees, and soles. "
        f"Style: {spec.style_notes}. Palette: {palette_text}. "
        f"Layered outfit: {clothing_text}. Armor: {armor_text}. Weapons: {weapon_text}."
    )
    master_negative = (
        "perspective distortion, dynamic action crop, dramatic shadows, busy background, "
        "cropped feet, mismatched head-to-body scale across views, watermark, text clutter"
    )

    view_descriptions: dict[TurnaroundView, tuple[str, str]] = {
        TurnaroundView.FRONT: (
            "orthographic front elevation, centered symmetrical silhouette, level eye line",
            "2:3",
        ),
        TurnaroundView.SIDE: (
            "orthographic right profile elevation, matching exact crown-to-sole height of front view",
            "2:3",
        ),
        TurnaroundView.BACK: (
            "orthographic rear elevation, matching front shoulder width, backplate and harness detail",
            "2:3",
        ),
        TurnaroundView.THREE_QUARTER_45: (
            "three-quarter 45 degree presentation view showing layered gear depth and silhouette overlap",
            "2:3",
        ),
        TurnaroundView.FACE_CLOSEUP: (
            "head and shoulders closeup, neutral expression, clear facial proportions, iris/brow/nose detail",
            "1:1",
        ),
    }

    view_prompts: dict[str, PromptViewEntry] = {}
    for view in spec.views:
        cam_note, aspect = view_descriptions[view]
        view_prompts[view.value] = PromptViewEntry(
            key=view.value,
            positive_prompt=(
                f"{cam_note}; {spec.name} ({spec.genre.value}), {pose_desc}, "
                f"{spec.style_notes}, palette {palette_text}, {clothing_text}, {armor_text}"
            ),
            negative_prompt=master_negative,
            aspect_ratio=aspect,
            camera_notes=cam_note,
        )

    layered_gear_prompt = (
        f"Exploded layered character gear callout sheet for {spec.name} ({spec.genre.value}): "
        f"Layer breakdown from base body to outer armor: {clothing_text}; Armor: {armor_text}; "
        f"Weapons: {weapon_text}. Neutral gray background, material finish swatches."
    )

    action_prompts: dict[str, PromptViewEntry] = {}
    for sheet in spec.action_sheets:
        pose_list = "; ".join(f"{p.pose_name} ({p.phase}: {p.silhouette_focus})" for p in sheet.poses)
        action_prompts[sheet.sheet_id] = PromptViewEntry(
            key=sheet.sheet_id,
            positive_prompt=(
                f"Action reference pose sheet for {spec.name} ({spec.genre.value}), "
                f"consistent character proportions and palette ({palette_text}), poses: {pose_list}"
            ),
            negative_prompt="inconsistent outfit colors, extra limbs, cropped extremities",
            aspect_ratio="16:9",
            camera_notes=", ".join(sheet.camera_angles),
        )

    pack = PromptPack(
        character_id=spec.character_id,
        genre=spec.genre,
        pose=spec.pose,
        master_turnaround_prompt=master_prompt,
        master_negative_prompt=master_negative,
        view_prompts=view_prompts,
        layered_gear_prompt=layered_gear_prompt,
        action_sheet_prompts=action_prompts,
        paid_api_used=False,
    )

    if output_dir is not None:
        out_root = output_dir.resolve()
        out_root.mkdir(parents=True, exist_ok=True)
        json_path = validate_safe_path(out_root / "prompt_pack.json", out_root)
        md_path = validate_safe_path(out_root / "prompt_pack.md", out_root)
        json_path.write_text(
            json.dumps(pack.model_dump(mode="json"), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        md_lines = [
            f"# Offline Prompt Pack — {spec.name} (`{spec.character_id}`)",
            "",
            f"- **Genre**: `{spec.genre.value}`",
            f"- **Pose**: `{spec.pose.value}`",
            f"- **Target Height**: `{spec.target_height_m:.2f} m`",
            f"- **Paid API Used**: `{pack.paid_api_used}`",
            "",
            "## Master Turnaround Prompt",
            f"```text\n{pack.master_turnaround_prompt}\n```",
            "",
            "## Per-View Prompts",
        ]
        for key, entry in pack.view_prompts.items():
            md_lines.extend(
                [
                    f"### {key}",
                    f"- Positive: {entry.positive_prompt}",
                    f"- Negative: {entry.negative_prompt}",
                    "",
                ]
            )
        md_path.write_text("\n".join(md_lines), encoding="utf-8")

    return pack


def generate_concept_via_paid_api(
    spec: CharacterDesignSpec,
    output_path: Path,
    *,
    allow_paid_api: bool = False,
    api_key_env: str = "OPENAI_API_KEY",
    model: str = "gpt-image-1",
    api_client: Callable[[str, str, str], bytes] | None = None,
) -> ReferenceAssetRecord:
    """Strictly opt-in paid GPT image concept generator.

    Default `allow_paid_api=False` ALWAYS refuses without touching network or env secrets.
    Any returned image is tagged strictly as `CONCEPT_REFERENCE`.
    """
    if not allow_paid_api:
        raise PaidApiDisabledError(
            "Paid GPT image generation is disabled by default. "
            "Pass allow_paid_api=True explicitly and provide a valid API key to opt in."
        )
    api_key = os.environ.get(api_key_env, "").strip()
    if not api_key:
        raise PaidApiKeyMissingError(
            f"Paid image generation requested, but environment variable {api_key_env!r} is missing or empty."
        )
    if api_client is None:
        raise RuntimeError(
            "No paid API transport client supplied; live external network calls are disabled "
            "unless an explicit client adapter is injected."
        )

    pack = build_prompt_pack(spec)
    image_bytes = api_client(pack.master_turnaround_prompt, api_key, model)
    resolved_out = output_path.resolve()
    resolved_out.parent.mkdir(parents=True, exist_ok=True)
    resolved_out.write_bytes(image_bytes)
    with Image.open(resolved_out) as img:
        width, height = img.size

    return ReferenceAssetRecord(
        asset_id=f"{spec.character_id}_paid_concept",
        asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
        source_kind="gpt_image",
        file_path=resolved_out,
        sha256=hashlib.sha256(image_bytes).hexdigest(),
        width=width,
        height=height,
        pose=spec.pose,
        is_photogrammetric_ground_truth=False,
        can_drive_geometry_metrics=False,
        notes=f"Opt-in paid concept render ({model}); strictly CONCEPT_REFERENCE.",
    )


def _draw_capsule(
    draw: ImageDraw.ImageDraw,
    p0: tuple[float, float],
    p1: tuple[float, float],
    radius: float,
    fill: tuple[int, int, int],
    outline: tuple[int, int, int] | None = None,
) -> None:
    """Draw a rounded limb segment between two points."""
    x0, y0 = p0
    x1, y1 = p1
    dx = x1 - x0
    dy = y1 - y0
    length = math.hypot(dx, dy)
    r = max(2.0, radius)
    if length < 1e-3:
        draw.ellipse((x0 - r, y0 - r, x0 + r, y0 + r), fill=fill, outline=outline)
        return
    nx = -dy / length * r
    ny = dx / length * r
    poly = [
        (x0 + nx, y0 + ny),
        (x1 + nx, y1 + ny),
        (x1 - nx, y1 - ny),
        (x0 - nx, y0 - ny),
    ]
    draw.polygon(poly, fill=fill)
    draw.ellipse((x0 - r, y0 - r, x0 + r, y0 + r), fill=fill)
    draw.ellipse((x1 - r, y1 - r, x1 + r, y1 + r), fill=fill)
    if outline is not None:
        draw.line([p0, p1], fill=outline, width=1)


def _render_ortho_figure(
    spec: CharacterDesignSpec,
    view: TurnaroundView,
    width: int,
    height: int,
) -> Image.Image:
    """Render an aligned synthetic orthographic turnaround panel for `front`, `side`, or `back`."""
    bg = (208, 213, 221)
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)

    primary = _hex_to_rgb(spec.palette.primary_hex)
    secondary = _hex_to_rgb(spec.palette.secondary_hex)
    accent = _hex_to_rgb(spec.palette.accent_hex)
    skin = _hex_to_rgb(spec.palette.skin_hex)
    hair = _hex_to_rgb(spec.palette.hair_hex)

    # Shared vertical landmarks across Front, Side, and Back so height & band proportions align.
    y_head_top = height * 0.08
    y_chin = height * 0.185
    y_shoulder = height * 0.215
    y_chest = height * 0.315
    y_waist = height * 0.445
    y_hip = height * 0.515
    y_knee = height * 0.71
    y_ankle = height * 0.875
    y_sole = height * 0.92

    cx = width * 0.5
    body_h = y_sole - y_head_top
    shoulder_half = body_h * spec.shoulder_width_ratio * 0.52
    waist_half = shoulder_half * 0.68
    hip_half = shoulder_half * 0.78
    head_rx = body_h * 0.056
    if spec.genre == CharacterGenre.ANIME:
        head_rx *= 1.12
    elif spec.genre == CharacterGenre.MONSTER_NONHUMAN:
        shoulder_half *= 1.15

    if view in {TurnaroundView.FRONT, TurnaroundView.BACK}:
        # Legs
        leg_offset = hip_half * 0.52
        for sign in (-1.0, 1.0):
            hip_pt = (cx + sign * leg_offset, y_hip)
            knee_pt = (cx + sign * leg_offset * 0.96, y_knee)
            ankle_pt = (cx + sign * leg_offset * 0.92, y_ankle)
            _draw_capsule(draw, hip_pt, knee_pt, shoulder_half * 0.31, primary)
            _draw_capsule(draw, knee_pt, ankle_pt, shoulder_half * 0.24, secondary)
            boot_rect = [
                ankle_pt[0] - shoulder_half * 0.28,
                y_ankle - 4,
                ankle_pt[0] + shoulder_half * 0.28,
                y_sole,
            ]
            draw.rounded_rectangle(boot_rect, radius=6, fill=secondary, outline=accent, width=2)

        # Arms (T-Pose vs A-Pose) — keep within safe horizontal canvas margins
        if spec.pose == ReferencePose.T_POSE:
            arm_len = min(body_h * 0.28, max(32.0, width * 0.42 - shoulder_half))
            for sign in (-1.0, 1.0):
                sh = (cx + sign * shoulder_half, y_shoulder + 6)
                elbow = (cx + sign * (shoulder_half + arm_len * 0.48), y_shoulder + 12)
                wrist = (cx + sign * (shoulder_half + arm_len), y_shoulder + 18)
                _draw_capsule(draw, sh, elbow, shoulder_half * 0.22, primary)
                _draw_capsule(draw, elbow, wrist, shoulder_half * 0.18, secondary)
                draw.ellipse(
                    (wrist[0] - 8, wrist[1] - 8, wrist[0] + 8, wrist[1] + 8),
                    fill=skin,
                )
        else:
            for sign in (-1.0, 1.0):
                sh = (cx + sign * shoulder_half, y_shoulder + 6)
                elbow = (cx + sign * (shoulder_half + body_h * 0.10), y_waist - 10)
                wrist = (cx + sign * (shoulder_half + body_h * 0.16), y_hip + 28)
                _draw_capsule(draw, sh, elbow, shoulder_half * 0.22, primary)
                _draw_capsule(draw, elbow, wrist, shoulder_half * 0.18, secondary)
                draw.ellipse(
                    (wrist[0] - 8, wrist[1] - 8, wrist[0] + 8, wrist[1] + 8),
                    fill=skin,
                )

        # Torso & Layered Gear
        torso_poly = [
            (cx - shoulder_half, y_shoulder),
            (cx + shoulder_half, y_shoulder),
            (cx + waist_half, y_waist),
            (cx + hip_half, y_hip + 10),
            (cx - hip_half, y_hip + 10),
            (cx - waist_half, y_waist),
        ]
        draw.polygon(torso_poly, fill=primary)

        if spec.armor_pieces:
            chest_poly = [
                (cx - shoulder_half * 0.92, y_shoulder + 4),
                (cx + shoulder_half * 0.92, y_shoulder + 4),
                (cx + waist_half * 0.85, y_chest + 24),
                (cx - waist_half * 0.85, y_chest + 24),
            ]
            draw.polygon(chest_poly, fill=secondary)
            # Pauldrons
            for sign in (-1.0, 1.0):
                px = cx + sign * shoulder_half * 0.95
                draw.ellipse(
                    (px - 16, y_shoulder - 6, px + 16, y_shoulder + 24),
                    fill=secondary,
                    outline=accent,
                    width=2,
                )

        # Belt / Accent trim
        draw.rectangle(
            (cx - waist_half * 1.02, y_waist - 8, cx + waist_half * 1.02, y_waist + 10),
            fill=accent,
        )

        # Neck & Head
        neck_w = head_rx * 0.45
        draw.rectangle((cx - neck_w, y_chin - 4, cx + neck_w, y_shoulder + 6), fill=skin)

        if view == TurnaroundView.FRONT:
            draw.ellipse((cx - head_rx, y_head_top + 6, cx + head_rx, y_chin), fill=skin)
            # Hair cap
            draw.chord(
                (cx - head_rx * 1.06, y_head_top, cx + head_rx * 1.06, y_chin - 12),
                start=175,
                end=365,
                fill=hair,
            )
            # Eyes
            eye_y = (y_head_top + y_chin) * 0.52
            for sign in (-1.0, 1.0):
                ex = cx + sign * head_rx * 0.38
                draw.ellipse((ex - 4, eye_y - 3, ex + 4, eye_y + 3), fill=(35, 38, 45))
        else:
            # Back view: hair covers cranium; rear pack/weapon silhouette accent on torso
            draw.ellipse((cx - head_rx * 1.04, y_head_top, cx + head_rx * 1.04, y_chin - 2), fill=hair)
            draw.rectangle(
                (cx - waist_half * 0.55, y_shoulder + 14, cx + waist_half * 0.55, y_waist - 14),
                fill=secondary,
                outline=accent,
                width=2,
            )

    else:
        # SIDE profile (facing right)
        depth_torso = shoulder_half * 0.58
        depth_waist = waist_half * 0.58
        depth_hip = hip_half * 0.62
        head_rz = head_rx * 1.05

        # Leg profile
        hip_pt = (cx, y_hip)
        knee_pt = (cx + 4, y_knee)
        ankle_pt = (cx - 2, y_ankle)
        _draw_capsule(draw, hip_pt, knee_pt, depth_hip * 0.62, primary)
        _draw_capsule(draw, knee_pt, ankle_pt, depth_hip * 0.48, secondary)
        draw.rounded_rectangle(
            (cx - depth_hip * 0.5, y_ankle - 4, cx + depth_hip * 0.95, y_sole),
            radius=6,
            fill=secondary,
            outline=accent,
            width=2,
        )

        # Torso profile
        torso_poly = [
            (cx - depth_torso * 0.85, y_shoulder),
            (cx + depth_torso * 0.95, y_shoulder + 6),
            (cx + depth_waist * 0.85, y_waist),
            (cx + depth_hip * 0.85, y_hip + 10),
            (cx - depth_hip * 0.80, y_hip + 10),
            (cx - depth_waist * 0.75, y_waist),
        ]
        draw.polygon(torso_poly, fill=primary)

        if spec.armor_pieces:
            draw.rectangle(
                (cx - depth_torso * 0.95, y_shoulder + 4, cx + depth_torso * 0.95, y_chest + 22),
                fill=secondary,
            )
        draw.rectangle(
            (cx - depth_waist * 0.85, y_waist - 8, cx + depth_waist * 0.90, y_waist + 10),
            fill=accent,
        )

        # Side arm
        sh_pt = (cx, y_shoulder + 10)
        el_pt = (cx - 4, y_waist - 6)
        wr_pt = (cx + 4, y_hip + 24)
        _draw_capsule(draw, sh_pt, el_pt, depth_torso * 0.36, primary)
        _draw_capsule(draw, el_pt, wr_pt, depth_torso * 0.30, secondary)
        draw.ellipse((wr_pt[0] - 7, wr_pt[1] - 7, wr_pt[0] + 7, wr_pt[1] + 7), fill=skin)

        # Neck & Head profile
        draw.rectangle((cx - head_rz * 0.38, y_chin - 4, cx + head_rz * 0.38, y_shoulder + 6), fill=skin)
        draw.ellipse((cx - head_rz * 0.92, y_head_top + 4, cx + head_rz * 0.96, y_chin), fill=skin)
        # Hair profile back & crown
        draw.chord(
            (cx - head_rz * 1.02, y_head_top, cx + head_rz * 0.92, y_chin - 8),
            start=110,
            end=350,
            fill=hair,
        )

    return img


def _render_three_quarter(spec: CharacterDesignSpec, width: int, height: int) -> Image.Image:
    """Render a synthetic 3/4 45-degree character view."""
    img = _render_ortho_figure(spec, TurnaroundView.FRONT, width, height)
    draw = ImageDraw.Draw(img)
    accent = _hex_to_rgb(spec.palette.accent_hex)
    if spec.weapons:
        draw.line(
            (int(width * 0.25), int(height * 0.16), int(width * 0.72), int(height * 0.64)),
            fill=accent,
            width=7,
        )
    return img


def _render_face_closeup(spec: CharacterDesignSpec, width: int, height: int) -> Image.Image:
    """Render a synthetic face & collar closeup sheet."""
    bg = (232, 235, 240)
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)

    primary = _hex_to_rgb(spec.palette.primary_hex)
    secondary = _hex_to_rgb(spec.palette.secondary_hex)
    accent = _hex_to_rgb(spec.palette.accent_hex)
    skin = _hex_to_rgb(spec.palette.skin_hex)
    hair = _hex_to_rgb(spec.palette.hair_hex)

    cx = width * 0.5
    # Shoulders & Collar
    draw.polygon(
        [
            (cx - width * 0.42, height),
            (cx - width * 0.30, height * 0.72),
            (cx + width * 0.30, height * 0.72),
            (cx + width * 0.42, height),
        ],
        fill=primary,
    )
    draw.rectangle((cx - width * 0.16, height * 0.68, cx + width * 0.16, height * 0.80), fill=secondary, outline=accent, width=3)
    # Neck
    draw.rectangle((cx - width * 0.10, height * 0.54, cx + width * 0.10, height * 0.74), fill=skin)
    # Head
    rx = width * 0.22
    top = height * 0.14
    bottom = height * 0.60
    draw.ellipse((cx - rx, top + 16, cx + rx, bottom), fill=skin)
    draw.chord((cx - rx * 1.1, top, cx + rx * 1.1, bottom - 50), start=170, end=370, fill=hair)

    # Eyes, brows, nose, mouth
    eye_y = height * 0.37
    for sign in (-1.0, 1.0):
        ex = cx + sign * rx * 0.42
        draw.ellipse((ex - 14, eye_y - 8, ex + 14, eye_y + 8), fill=(248, 249, 250))
        draw.ellipse((ex - 7, eye_y - 7, ex + 7, eye_y + 7), fill=(45, 65, 95))
        draw.line((ex - 16, eye_y - 16, ex + 16, eye_y - 14), fill=hair, width=4)
    draw.line((cx, height * 0.39, cx - 4, height * 0.48), fill=(155, 115, 95), width=3)
    draw.arc((cx - 22, height * 0.49, cx + 22, height * 0.54), start=10, end=170, fill=(140, 80, 75), width=3)
    return img


def generate_action_reference_sheet(
    spec: CharacterDesignSpec,
    output_path: Path,
    *,
    panel_width: int = 280,
    panel_height: int = 360,
) -> ReferenceAssetRecord:
    """Render an offline synthetic action reference sheet tagged strictly CONCEPT_REFERENCE."""
    sheets = spec.action_sheets or _default_action_sheets()
    poses = sheets[0].poses
    cols = max(1, len(poses))
    header_h = 56
    canvas_w = cols * panel_width
    canvas_h = header_h + panel_height

    img = Image.new("RGB", (canvas_w, canvas_h), (235, 238, 243))
    draw = ImageDraw.Draw(img)

    primary = _hex_to_rgb(spec.palette.primary_hex)
    secondary = _hex_to_rgb(spec.palette.secondary_hex)
    accent = _hex_to_rgb(spec.palette.accent_hex)
    skin = _hex_to_rgb(spec.palette.skin_hex)

    draw.rectangle((0, 0, canvas_w, header_h), fill=(32, 37, 46))
    draw.text(
        (16, 18),
        f"{spec.name} | {spec.genre.value} | ACTION SHEET (CONCEPT_REFERENCE)",
        fill=(240, 244, 248),
    )

    pose_offsets = {
        "Idle": (0.0, 0.0, 0.15, -0.15),
        "Walk": (-0.08, 0.10, 0.22, -0.22),
        "Attack": (0.14, -0.10, 0.38, -0.10),
        "Dodge": (-0.12, 0.08, -0.25, 0.20),
    }

    for idx, pose_frame in enumerate(poses):
        px0 = idx * panel_width
        cx = px0 + panel_width * 0.5
        cy_top = header_h + 44
        draw.rectangle(
            (px0 + 6, header_h + 6, px0 + panel_width - 6, canvas_h - 6),
            outline=(198, 205, 215),
            width=2,
        )
        lean, stride, arm_r, arm_l = pose_offsets.get(pose_frame.pose_name, (0.0, 0.05, 0.2, -0.2))

        hip = (cx + lean * 24, cy_top + 135)
        shoulder = (cx + lean * 48, cy_top + 60)
        head = (shoulder[0] + lean * 12, cy_top + 26)
        foot_l = (cx - 26 - stride * 70, cy_top + 255)
        foot_r = (cx + 26 + stride * 70, cy_top + 255)
        hand_l = (shoulder[0] - 42 + arm_l * 60, shoulder[1] + 55)
        hand_r = (shoulder[0] + 42 + arm_r * 80, shoulder[1] + 20)

        _draw_capsule(draw, hip, foot_l, 10, primary)
        _draw_capsule(draw, hip, foot_r, 10, secondary)
        _draw_capsule(draw, shoulder, hip, 16, primary)
        _draw_capsule(draw, shoulder, hand_l, 8, secondary)
        _draw_capsule(draw, shoulder, hand_r, 8, secondary)
        draw.ellipse((head[0] - 16, head[1] - 18, head[0] + 16, head[1] + 18), fill=skin)
        if pose_frame.weapon_drawn:
            draw.line((hand_r[0], hand_r[1], hand_r[0] + 45, hand_r[1] - 45), fill=accent, width=5)

        draw.text((px0 + 18, canvas_h - 34), f"{pose_frame.pose_name} [{pose_frame.phase}]", fill=(40, 45, 55))

    resolved = output_path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    img.save(resolved, format="PNG")
    data = resolved.read_bytes()
    return ReferenceAssetRecord(
        asset_id=f"{spec.character_id}_action_sheet",
        asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
        source_kind="synthetic_turnaround",
        file_path=resolved,
        sha256=hashlib.sha256(data).hexdigest(),
        width=canvas_w,
        height=canvas_h,
        pose=spec.pose,
        is_photogrammetric_ground_truth=False,
        can_drive_geometry_metrics=False,
        notes="Offline synthetic action reference sheet; CONCEPT_REFERENCE only.",
    )


def generate_synthetic_turnaround_sheet(
    spec: CharacterDesignSpec,
    output_dir: Path,
    *,
    view_width: int = 512,
    view_height: int = 768,
    reference_manager: ReferenceManager | None = None,
) -> SyntheticTurnaroundResult:
    """Generate offline aligned multi-view turnaround PNGs, composite sheet, action sheet, and prompt pack."""
    out_root = output_dir.resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    pack = build_prompt_pack(spec, output_dir=out_root)
    prompt_pack_path = validate_safe_path(out_root / "prompt_pack.json", out_root)

    view_paths: dict[TurnaroundView, Path] = {}
    rendered_views: dict[TurnaroundView, Image.Image] = {}
    records: list[ReferenceAssetRecord] = []

    for view in spec.views:
        if view in {TurnaroundView.FRONT, TurnaroundView.SIDE, TurnaroundView.BACK}:
            img = _render_ortho_figure(spec, view, view_width, view_height)
        elif view == TurnaroundView.THREE_QUARTER_45:
            img = _render_three_quarter(spec, view_width, view_height)
        else:
            img = _render_face_closeup(spec, view_width, view_width)

        view_file = validate_safe_path(out_root / f"{view.value}.png", out_root)
        img.save(view_file, format="PNG")
        view_paths[view] = view_file
        rendered_views[view] = img

        if reference_manager is not None:
            rec = reference_manager.register_reference_image(
                view_file,
                asset_id=f"{spec.character_id}_{view.value}",
                asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
                source_kind="synthetic_turnaround",
                view=view,
                pose=spec.pose,
                is_photogrammetric_ground_truth=False,
                can_drive_geometry_metrics=False,
                copy_into_workspace=False,
                notes="Synthetic offline turnaround panel (CONCEPT_REFERENCE).",
            )
        else:
            raw = view_file.read_bytes()
            rec = ReferenceAssetRecord(
                asset_id=f"{spec.character_id}_{view.value}",
                asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
                source_kind="synthetic_turnaround",
                file_path=view_file,
                sha256=hashlib.sha256(raw).hexdigest(),
                width=img.width,
                height=img.height,
                view=view,
                pose=spec.pose,
                is_photogrammetric_ground_truth=False,
                can_drive_geometry_metrics=False,
            )
        records.append(rec)

    # Composite Turnaround Sheet
    header_h = 64
    panel_count = len(spec.views)
    comp_w = panel_count * view_width
    comp_h = header_h + view_height
    comp = Image.new("RGB", (comp_w, comp_h), (236, 239, 244))
    comp_draw = ImageDraw.Draw(comp)
    comp_draw.rectangle((0, 0, comp_w, header_h), fill=(26, 32, 42))
    comp_draw.text(
        (20, 22),
        (
            f"{spec.name} ({spec.character_id}) | Genre: {spec.genre.value} | "
            f"Pose: {spec.pose.value} | Height: {spec.target_height_m:.2f}m | CONCEPT_REFERENCE"
        ),
        fill=(240, 245, 250),
    )

    for idx, view in enumerate(spec.views):
        panel_img = rendered_views[view]
        x_off = idx * view_width
        y_off = header_h + max(0, (view_height - panel_img.height) // 2)
        comp.paste(panel_img, (x_off, y_off))
        comp_draw.line((x_off, header_h, x_off, comp_h), fill=(200, 206, 216), width=2)
        comp_draw.text((x_off + 16, header_h + 12), view.value.upper(), fill=(55, 65, 81))

    composite_path = validate_safe_path(out_root / "turnaround_sheet.png", out_root)
    comp.save(composite_path, format="PNG")

    action_sheet_path = validate_safe_path(out_root / "action_reference_sheet.png", out_root)
    action_record = generate_action_reference_sheet(spec, action_sheet_path)
    records.append(action_record)

    return SyntheticTurnaroundResult(
        character_id=spec.character_id,
        output_dir=out_root,
        view_paths=view_paths,
        composite_sheet_path=composite_path,
        action_sheet_path=action_sheet_path,
        prompt_pack_path=prompt_pack_path,
        asset_records=records,
    )
