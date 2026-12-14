"""Tests for `game_character.design_engine`."""

from __future__ import annotations

import io
import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError

from game_character.design_engine import (
    ALL_TURNAROUND_VIEWS,
    CharacterDesignSpec,
    CharacterGenre,
    ConceptGroundTruthPromotionError,
    ConsistencyStatus,
    PaidApiDisabledError,
    PaidApiKeyMissingError,
    ReferenceAssetRecord,
    ReferenceAssetType,
    ReferenceManager,
    ReferencePolicyError,
    ReferencePose,
    TurnaroundView,
    assert_geometry_reference,
    assert_not_concept_ground_truth,
    assert_photogrammetric_ground_truth,
    build_prompt_pack,
    check_turnaround_consistency,
    create_design_spec,
    generate_concept_via_paid_api,
    generate_synthetic_turnaround_sheet,
    promote_reference_asset,
)


def _save_solid_png(path: Path, rgb: tuple[int, int, int], size: tuple[int, int] = (256, 256)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, rgb).save(path, format="PNG")
    return path


@pytest.mark.parametrize("genre", list(CharacterGenre))
def test_all_seven_genres_prompt_pack_and_specs(genre: CharacterGenre, tmp_path: Path) -> None:
    """All 7 genres produce valid specs, layered gear, weapons, action sheets, and offline prompt packs."""
    spec = create_design_spec(
        character_id=f"char_{genre.value}",
        name=f"Hero {genre.value}",
        genre=genre,
        pose=ReferencePose.T_POSE if genre == CharacterGenre.SCI_FI else ReferencePose.A_POSE,
    )
    assert spec.genre == genre
    assert len(spec.views) == 5
    assert set(spec.views) == set(ALL_TURNAROUND_VIEWS)
    assert len(spec.clothing_layers) >= 1
    assert len(spec.weapons) >= 1
    assert len(spec.action_sheets) >= 1

    pack_dir = tmp_path / genre.value
    pack = build_prompt_pack(spec, output_dir=pack_dir)
    assert pack.paid_api_used is False
    assert set(pack.view_prompts.keys()) == {v.value for v in ALL_TURNAROUND_VIEWS}
    assert (pack_dir / "prompt_pack.json").is_file()
    assert (pack_dir / "prompt_pack.md").is_file()
    loaded = json.loads((pack_dir / "prompt_pack.json").read_text(encoding="utf-8"))
    assert loaded["paid_api_used"] is False


def test_paid_api_strictly_opt_in_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Paid GPT image generation is blocked by default and requires explicit opt-in + env key."""
    spec = create_design_spec("char_optin", "Valkyrie", CharacterGenre.CYBERPUNK, pose=ReferencePose.A_POSE)
    out_png = tmp_path / "paid_concept.png"

    # Default offline behavior refuses immediately
    with pytest.raises(PaidApiDisabledError):
        generate_concept_via_paid_api(spec, out_png)

    # Explicit opt-in without key raises PaidApiKeyMissingError
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(PaidApiKeyMissingError):
        generate_concept_via_paid_api(spec, out_png, allow_paid_api=True)

    # Explicit opt-in with env key and injected transport client succeeds and tags CONCEPT_REFERENCE
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-dummy-token")
    buf = io.BytesIO()
    Image.new("RGB", (128, 128), (40, 80, 120)).save(buf, format="PNG")
    fake_png_bytes = buf.getvalue()

    record = generate_concept_via_paid_api(
        spec,
        out_png,
        allow_paid_api=True,
        api_client=lambda prompt, key, model: fake_png_bytes,
    )
    assert record.asset_type == ReferenceAssetType.CONCEPT_REFERENCE
    assert record.is_photogrammetric_ground_truth is False
    assert record.can_drive_geometry_metrics is False
    assert out_png.is_file()


def test_concept_reference_cannot_be_promoted_to_ground_truth(tmp_path: Path) -> None:
    """CONCEPT_REFERENCE assets are strictly blocked from photogrammetric ground-truth promotion."""
    manager = ReferenceManager(tmp_path / "workspace")
    ai_img = _save_solid_png(tmp_path / "external_gpt_concept.png", (70, 90, 130))

    # 1. Valid import as CONCEPT_REFERENCE
    concept_rec = manager.import_external_concept_image(
        ai_img,
        asset_id="gpt_concept_front",
        source_kind="gpt_image",
        view=TurnaroundView.FRONT,
        pose=ReferencePose.A_POSE,
    )
    assert concept_rec.asset_type == ReferenceAssetType.CONCEPT_REFERENCE
    assert concept_rec.is_photogrammetric_ground_truth is False
    assert concept_rec.can_drive_geometry_metrics is False

    # 2. Direct import attempting promotion or PHOTO_REFERENCE tag is rejected
    with pytest.raises(ConceptGroundTruthPromotionError):
        manager.import_external_concept_image(
            ai_img,
            asset_id="bad_concept_promo",
            promote_to_ground_truth=True,
        )

    with pytest.raises(ConceptGroundTruthPromotionError):
        manager.import_external_concept_image(
            ai_img,
            asset_id="bad_concept_type",
            asset_type=ReferenceAssetType.PHOTO_REFERENCE,
        )

    with pytest.raises(ConceptGroundTruthPromotionError):
        manager.register_reference_image(
            ai_img,
            asset_id="bad_ai_photo",
            asset_type=ReferenceAssetType.PHOTO_REFERENCE,
            source_kind="ai_generated",
            is_photogrammetric_ground_truth=True,
        )

    # 3. Pydantic model rejects CONCEPT_REFERENCE with ground-truth flags
    with pytest.raises(ValidationError):
        ReferenceAssetRecord(
            asset_id="invalid_model",
            asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
            source_kind="concept_art",
            file_path=ai_img,
            sha256="0" * 64,
            width=256,
            height=256,
            is_photogrammetric_ground_truth=True,
        )

    # 4. Promotion & validation helpers reject CONCEPT_REFERENCE
    with pytest.raises(ConceptGroundTruthPromotionError):
        promote_reference_asset(
            concept_rec,
            ReferenceAssetType.PHOTO_REFERENCE,
            as_photogrammetric_ground_truth=True,
        )
    with pytest.raises(ConceptGroundTruthPromotionError):
        promote_reference_asset(concept_rec, ReferenceAssetType.GEOMETRY_REFERENCE)
    with pytest.raises(ConceptGroundTruthPromotionError):
        assert_not_concept_ground_truth(concept_rec)
    with pytest.raises(ConceptGroundTruthPromotionError):
        assert_photogrammetric_ground_truth(concept_rec)
    with pytest.raises(ConceptGroundTruthPromotionError):
        assert_geometry_reference(concept_rec)

    # 5. Legitimate PHOTO_REFERENCE and GEOMETRY_REFERENCE work cleanly
    photo_path = _save_solid_png(tmp_path / "studio_capture_01.png", (120, 120, 120))
    photo_rec = manager.register_reference_image(
        photo_path,
        asset_id="studio_photo_01",
        asset_type=ReferenceAssetType.PHOTO_REFERENCE,
        source_kind="studio_dslr",
        view=TurnaroundView.FRONT,
        is_photogrammetric_ground_truth=True,
    )
    assert_photogrammetric_ground_truth(photo_rec)
    assert_geometry_reference(photo_rec)

    geom_path = _save_solid_png(tmp_path / "ortho_blueprint.png", (180, 180, 180))
    geom_rec = manager.register_reference_image(
        geom_path,
        asset_id="ortho_bp_01",
        asset_type=ReferenceAssetType.GEOMETRY_REFERENCE,
        source_kind="orthographic_cad",
    )
    assert_geometry_reference(geom_rec)
    with pytest.raises(ReferencePolicyError):
        assert_photogrammetric_ground_truth(geom_rec)


@pytest.mark.parametrize(
    ("genre", "pose"),
    [
        (CharacterGenre.SCI_FI, ReferencePose.T_POSE),
        (CharacterGenre.FANTASY, ReferencePose.A_POSE),
        (CharacterGenre.ANIME, ReferencePose.T_POSE),
        (CharacterGenre.MONSTER_NONHUMAN, ReferencePose.A_POSE),
    ],
)
def test_positive_aligned_turnaround_consistency_passes(
    genre: CharacterGenre, pose: ReferencePose, tmp_path: Path
) -> None:
    """Offline synthetic turnaround sheet generates all 5 views + action sheet and passes consistency QA."""
    workspace = tmp_path / f"ws_{genre.value}_{pose.value}"
    manager = ReferenceManager(workspace)
    spec = create_design_spec(
        character_id=f"aligned_{genre.value}",
        name="Aligned Sentinel",
        genre=genre,
        pose=pose,
    )

    result = generate_synthetic_turnaround_sheet(
        spec,
        output_dir=workspace / "turnaround",
        reference_manager=manager,
    )

    assert set(result.view_paths.keys()) == set(ALL_TURNAROUND_VIEWS)
    assert result.composite_sheet_path.is_file()
    assert result.action_sheet_path is not None and result.action_sheet_path.is_file()
    assert all(r.asset_type == ReferenceAssetType.CONCEPT_REFERENCE for r in result.asset_records)
    assert all(not r.is_photogrammetric_ground_truth for r in result.asset_records)

    report = check_turnaround_consistency(
        {
            TurnaroundView.FRONT: result.view_paths[TurnaroundView.FRONT],
            TurnaroundView.SIDE: result.view_paths[TurnaroundView.SIDE],
            TurnaroundView.BACK: result.view_paths[TurnaroundView.BACK],
        }
    )

    assert report.status == ConsistencyStatus.PASS
    assert report.passed is True
    assert not report.failures
    assert report.overall_score >= 0.80
    assert report.vertical_height_alignment_score >= 0.90
    assert report.color_palette_coherence_score >= 0.75
    assert report.max_height_delta <= 0.03


def test_mismatched_turnaround_height_and_scale_fails(tmp_path: Path) -> None:
    """Intentionally shrinking and shifting the side view fails vertical height & occupancy checks."""
    spec = create_design_spec("mismatch_h", "Broken Scale", CharacterGenre.MODERN_MILITARY, pose=ReferencePose.A_POSE)
    result = generate_synthetic_turnaround_sheet(spec, output_dir=tmp_path / "turnaround")

    # Corrupt side view: shrink figure to 55% height and shift down
    side_raw = np.fromfile(str(result.view_paths[TurnaroundView.SIDE]), dtype=np.uint8)
    side_img = cv2.imdecode(side_raw, cv2.IMREAD_COLOR)
    assert side_img is not None
    h, w = side_img.shape[:2]
    bg_color = tuple(int(c) for c in side_img[0, 0])
    corrupted = np.full_like(side_img, bg_color)
    small = cv2.resize(side_img, (int(w * 0.55), int(h * 0.55)), interpolation=cv2.INTER_AREA)
    y_off = h - small.shape[0] - 8
    x_off = (w - small.shape[1]) // 2
    corrupted[y_off : y_off + small.shape[0], x_off : x_off + small.shape[1]] = small

    bad_side_path = tmp_path / "turnaround" / "side_shrunk.png"
    ok, encoded = cv2.imencode(".png", corrupted)
    assert ok
    bad_side_path.write_bytes(encoded.tobytes())

    report = check_turnaround_consistency(
        {
            "front": result.view_paths[TurnaroundView.FRONT],
            "side": bad_side_path,
            "back": result.view_paths[TurnaroundView.BACK],
        }
    )

    assert report.status == ConsistencyStatus.FAIL
    assert report.passed is False
    assert report.max_height_delta > 0.15
    assert any("height" in msg.lower() or "crown" in msg.lower() for msg in report.failures)


def test_mismatched_turnaround_palette_and_proportion_fails(tmp_path: Path) -> None:
    """Intentionally recoloring the back view and distorting silhouette proportions fails QA."""
    spec = create_design_spec("mismatch_c", "Broken Palette", CharacterGenre.ANIME, pose=ReferencePose.T_POSE)
    result = generate_synthetic_turnaround_sheet(spec, output_dir=tmp_path / "turnaround")

    # Recolor Back view foreground pixels to bright neon green/magenta & erase upper half
    back_raw = np.fromfile(str(result.view_paths[TurnaroundView.BACK]), dtype=np.uint8)
    back_img = cv2.imdecode(back_raw, cv2.IMREAD_COLOR)
    assert back_img is not None
    bg = back_img[0, 0].astype(np.int16)
    diff = np.linalg.norm(back_img.astype(np.int16) - bg[None, None, :], axis=2)
    fg = diff > 20.0
    corrupted = back_img.copy()
    # Replace foreground with bright green (BGR: 40, 235, 30) and chop lower legs
    corrupted[fg] = (40, 235, 30)
    h, _ = corrupted.shape[:2]
    corrupted[int(h * 0.58) :, :] = back_img[0, 0]

    bad_back_path = tmp_path / "turnaround" / "back_recolored.png"
    ok, encoded = cv2.imencode(".png", corrupted)
    assert ok
    bad_back_path.write_bytes(encoded.tobytes())

    report = check_turnaround_consistency(
        {
            "front": result.view_paths[TurnaroundView.FRONT],
            "side": result.view_paths[TurnaroundView.SIDE],
            "back": bad_back_path,
        }
    )

    assert report.status == ConsistencyStatus.FAIL
    assert report.passed is False
    assert report.min_pair_color_similarity < 0.50
    assert any("color palette" in msg.lower() for msg in report.failures)
    assert any("sole" in msg.lower() or "height" in msg.lower() for msg in report.failures)


def test_mismatched_turnaround_pure_proportion_fails(tmp_path: Path) -> None:
    """Distorting head/torso/leg proportions while preserving total height & palette fails QA."""
    spec = create_design_spec("mismatch_p", "Broken Proportions", CharacterGenre.REALISTIC, pose=ReferencePose.A_POSE)
    result = generate_synthetic_turnaround_sheet(spec, output_dir=tmp_path / "turnaround")

    # Build a Back view with exact same top/bottom bounds and colors, but an oversized upper mass
    # and ultra-thin lower half (breaking Front/Back proportion & y_com consistency).
    back_raw = np.fromfile(str(result.view_paths[TurnaroundView.BACK]), dtype=np.uint8)
    back_img = cv2.imdecode(back_raw, cv2.IMREAD_COLOR)
    assert back_img is not None
    h, w = back_img.shape[:2]
    bg_color = back_img[0, 0]

    distorted = np.full_like(back_img, bg_color)
    # Stretch upper 35% of character into 65% of height and compress lower 65% into tiny thin legs
    y_top = int(0.08 * h)
    y_mid = int(0.36 * h)
    y_bot = int(0.92 * h)
    y_split = int(0.68 * h)

    upper_crop = back_img[y_top:y_mid, :]
    lower_crop = back_img[y_mid:y_bot, int(w * 0.35) : int(w * 0.65)]
    distorted[y_top:y_split, :] = cv2.resize(upper_crop, (w, y_split - y_top), interpolation=cv2.INTER_AREA)
    thin_w = max(12, w // 10)
    x_l = (w - thin_w) // 2
    distorted[y_split:y_bot, x_l : x_l + thin_w] = cv2.resize(
        lower_crop, (thin_w, y_bot - y_split), interpolation=cv2.INTER_AREA
    )

    bad_back_path = tmp_path / "turnaround" / "back_distorted_prop.png"
    ok, encoded = cv2.imencode(".png", distorted)
    assert ok
    bad_back_path.write_bytes(encoded.tobytes())

    report = check_turnaround_consistency(
        {
            "front": result.view_paths[TurnaroundView.FRONT],
            "side": result.view_paths[TurnaroundView.SIDE],
            "back": bad_back_path,
        }
    )

    assert report.status == ConsistencyStatus.FAIL
    assert report.passed is False
    assert report.front_back_band_delta > 0.18
    assert any("proportion" in msg.lower() or "mass" in msg.lower() for msg in report.failures)

