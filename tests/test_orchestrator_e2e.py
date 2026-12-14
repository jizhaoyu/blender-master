"""Real Blender 5.3.1 end-to-end integration tests for CharacterOrchestrator and sample_cyber_hero."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import cv2
import pytest

from examples.sample_cyber_hero.run_sample import run_sample
from game_character.core import BlenderRunner
from game_character.modeling_engine import get_modeling_preset, run_modeling_pipeline
from game_character.orchestrator import (
    CharacterOrchestrator,
    CharacterRequest,
    ConceptReferenceRejectedError,
    bridge_hrs_profile_to_schemas_and_modeling,
    infer_workflow_plan,
    normalize_rest_pose,
    to_design_pose,
    to_modeling_pose,
)
from game_character.schemas import (
    CharacterGenre,
    CharacterProject,
    QAStatus,
    ReferenceAsset,
    ReferenceAssetType,
    RestPoseType,
    StageStatus,
    ViewType,
    WorkflowMode,
)
from hrs.core.schemas import (
    BodyParameters as HRSBodyParameters,
    ExpressionParams as HRSExpressionParams,
    FaceParameters as HRSFaceParameters,
    HeadPoseParams as HRSHeadPoseParams,
    HumanProfile as HRSHumanProfile,
    IdentityShapeParams as HRSIdentityShapeParams,
)
from hrs.tests.conftest import render_synthetic_human_view


def test_infer_workflow_plan_and_bridges(tmp_path: Path) -> None:
    """Verify infer_workflow_plan across Mode A/B/C, pose normalization, and HRS profile bridge."""
    # Pose normalization across schemas/design_engine and modeling_engine
    assert normalize_rest_pose("T_POSE") == RestPoseType.T_POSE
    assert normalize_rest_pose("t-pose") == RestPoseType.T_POSE
    assert to_modeling_pose(RestPoseType.T_POSE) == "T_POSE"
    assert to_modeling_pose("A-Pose") == "A_POSE"
    assert to_design_pose("T_POSE").value == "T-Pose"

    # Mode B inferred when prompt/creative request with no photo refs or source_blend
    req_b = CharacterRequest(
        project_id="proj_plan",
        character_id="hero_b",
        prompt="Sci-fi scout",
        include_physics=False,
    )
    plan_b = infer_workflow_plan(req_b)
    assert plan_b.mode == WorkflowMode.MODE_B_CREATIVE_GENERATION
    assert plan_b.run_design is True
    assert plan_b.run_hrs_reconstruction is False
    assert plan_b.run_creative_modeling is True
    assert plan_b.run_optimization is True
    assert plan_b.run_rigging is True
    assert plan_b.run_animation is True
    assert plan_b.run_physics is False
    assert plan_b.run_export is True

    # Mode A inferred when PHOTO_REFERENCE is present
    dummy_photo = tmp_path / "front.png"
    dummy_photo.write_bytes(b"png")
    req_a = CharacterRequest(
        project_id="proj_plan",
        character_id="hero_a",
        reference_images=[
            ReferenceAsset(
                asset_id="ref_front",
                asset_type=ReferenceAssetType.PHOTO_REFERENCE,
                file_path=str(dummy_photo),
                view=ViewType.FRONT,
                use_as_photogrammetric_truth=True,
            )
        ],
    )
    plan_a = infer_workflow_plan(req_a)
    assert plan_a.mode == WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION
    assert plan_a.run_design is False
    assert plan_a.run_vision_analysis is True
    assert plan_a.run_hrs_reconstruction is True
    assert plan_a.run_creative_modeling is True
    assert plan_a.run_face_refinement is True

    # Mode C inferred when source_blend is supplied
    dummy_blend = tmp_path / "existing.blend"
    dummy_blend.write_bytes(b"BLENDER")
    req_c = CharacterRequest(
        project_id="proj_plan",
        character_id="hero_c",
        source_blend=str(dummy_blend),
    )
    plan_c = infer_workflow_plan(req_c)
    assert plan_c.mode == WorkflowMode.MODE_C_GAME_PRODUCTION
    assert plan_c.run_design is False
    assert plan_c.run_hrs_reconstruction is False
    assert plan_c.run_creative_modeling is False
    assert plan_c.run_optimization is True
    assert plan_c.run_rigging is True
    assert plan_c.run_physics is True
    assert plan_c.run_export is True

    # Explicit HRS multiplier (~1.0) -> height-normalized ratio bridge
    hrs_prof = HRSHumanProfile(
        run_id="hrs_bridge_test",
        canonical_pose="T-Pose",
        body=HRSBodyParameters(
            height_m=1.84,
            head_ratio=1.10,
            shoulder_width_ratio=1.15,
            hip_width_ratio=0.95,
            arm_length_ratio=1.05,
            leg_length_ratio=1.02,
            pose_name="T-Pose",
        ),
        face=HRSFaceParameters(
            identity_shape=HRSIdentityShapeParams(face_width=0.35, jaw_width=-0.2),
            per_view_expression={"front": HRSExpressionParams(smile=0.6, jaw_open=0.15)},
            per_view_head_pose={"front": HRSHeadPoseParams(yaw=0.1, pitch=-0.05, roll=0.02)},
        ),
    )
    schema_prof, model_spec, _cams = bridge_hrs_profile_to_schemas_and_modeling(
        hrs_prof,
        request=req_a,
        references=req_a.reference_images,
    )
    assert schema_prof.body.height_m == pytest.approx(1.84)
    assert schema_prof.body.rest_pose == RestPoseType.T_POSE
    assert model_spec.pose == "T_POSE"
    assert model_spec.shoulder_width_ratio == pytest.approx(0.250 * 1.15, rel=1e-3)
    assert schema_prof.face.identity_shape.identity_locked is True
    assert schema_prof.face.identity_shape.shape_coeffs[0] == pytest.approx(0.35)
    assert schema_prof.face.expression.blendshape_weights["mouthSmileLeft"] == pytest.approx(0.6)


def test_mode_a_rejects_concept_reference(tmp_path: Path) -> None:
    """Mode A MUST strictly reject CONCEPT_REFERENCE and AI concept provenance."""
    concept_img = tmp_path / "concept.png"
    concept_img.write_bytes(b"fake_png")

    orch = CharacterOrchestrator(tmp_path / "runs")
    bad_req = CharacterRequest(
        project_id="proj_reject",
        character_id="concept_bad",
        mode=WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION,
        reference_images=[
            ReferenceAsset(
                asset_id="concept_01",
                asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
                file_path=str(concept_img),
                view=ViewType.FRONT,
                provenance="gpt_image",
            )
        ],
    )
    with pytest.raises(ConceptReferenceRejectedError):
        orch.run(bad_req)

    # Also reject empty reference list in Mode A
    empty_req = CharacterRequest(
        project_id="proj_reject",
        character_id="empty_bad",
        mode=WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION,
        reference_images=[],
    )
    with pytest.raises(ConceptReferenceRejectedError):
        orch.run(empty_req)


def test_mode_a_end_to_end_real_blender(tmp_path: Path, runner: BlenderRunner) -> None:
    """Real Mode A end-to-end: PHOTO_REFERENCE -> HRS -> Modeling -> Opt -> Rig/Anim -> Physics -> Export + Reimport PASS."""
    ref_dir = tmp_path / "refs"
    ref_dir.mkdir(parents=True, exist_ok=True)
    gt_body = HRSBodyParameters(
        height_m=1.76,
        shoulder_width_ratio=1.08,
        hip_width_ratio=0.96,
        pose_name="A-Pose",
    )

    refs: list[ReferenceAsset] = []
    for view_enum, hint in [
        (ViewType.FRONT, "front"),
        (ViewType.SIDE, "right"),
        (ViewType.BACK, "back"),
        (ViewType.OBLIQUE, "three_quarter"),
    ]:
        img, _mask, _cam, _kps = render_synthetic_human_view(gt_body, view_enum.value, hint, with_alpha=True)
        img_path = ref_dir / f"{view_enum.value}.png"
        cv2.imwrite(str(img_path), img)
        refs.append(
            ReferenceAsset(
                asset_id=f"photo_{view_enum.value}",
                asset_type=ReferenceAssetType.PHOTO_REFERENCE,
                file_path=str(img_path),
                view=view_enum,
                use_as_photogrammetric_truth=True,
                provenance="studio_photogrammetry",
            )
        )

    req = CharacterRequest(
        project_id="mode_a_e2e",
        character_id="reconstructed_hero",
        display_name="Mode A Studio Character",
        mode=WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION,
        genre=CharacterGenre.REALISTIC,
        rest_pose=RestPoseType.A_POSE,
        quality_tier="AA",
        actions=["Idle", "Walk", "Attack", "Death"],
        reference_images=refs,
        bake_resolution=128,
        bake_samples=2,
        render_turnaround=False,
        render_previews=False,
        hrs_max_stage_iterations=6,
        hrs_texture_resolution=128,
    )

    orch = CharacterOrchestrator(tmp_path / "runs", runner=runner)
    result = orch.run(req, task_id="run_a_01")

    assert result.status in (QAStatus.PASS, QAStatus.WARN)
    assert result.mode == WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION
    assert result.final_blend and Path(result.final_blend).is_file()

    # Verify all 5 canonical schema JSONs persisted inside isolated workspace
    ws_dir = Path(result.workspace_dir)
    for fname in (
        "human_profile.json",
        "character_project.json",
        "reconstruction_config.json",
        "animation_config.json",
        "export_config.json",
    ):
        assert (ws_dir / "schemas" / fname).is_file(), f"Missing {fname}"

    # Verify LODs, rig, actions, physics report, and UE5/Unity re-import PASS
    opt_rep = json.loads(Path(result.artifacts["optimization"]["report"]).read_text(encoding="utf-8"))
    assert opt_rep["qa_metrics"]["lod_monotonic_decrease"] is True
    assert len(opt_rep["qa_metrics"]["lod_levels"]) == 4

    rig_rep = json.loads(Path(result.artifacts["rigging_and_animation"]["report"]).read_text(encoding="utf-8"))
    assert rig_rep["rig_audit"]["unweighted_vertices"] == 0
    assert rig_rep["rig_audit"]["max_weights_per_vertex"] <= 4
    assert len(rig_rep["animation_reports"]) == 4

    phys_rep = json.loads(Path(result.artifacts["physics"]["physics_report"]).read_text(encoding="utf-8"))
    assert set(phys_rep["simulation_domains_present"]) == {"BLENDER_OFFLINE", "ENGINE_RUNTIME_SPEC"}

    assert result.export_verifications["UE5_fbx"]["status"] == "PASS"
    assert result.export_verifications["Unity_glb"]["status"] == "PASS"
    assert Path(result.artifacts["export"]["UE5_fbx"]).is_file()
    assert Path(result.artifacts["export"]["Unity_glb"]).is_file()


def test_mode_b_sample_cyber_hero_and_resume(tmp_path: Path, runner: BlenderRunner) -> None:
    """Real Mode B sample_cyber_hero run + checkpointed resume=True skipping completed stages + workspace isolation."""
    runs_root = tmp_path / "runs"

    # 1. Run sample_cyber_hero in isolated workspace
    res1 = run_sample(output_dir=runs_root, task_id="cyber_01", fast=True)
    assert res1.status in (QAStatus.PASS, QAStatus.WARN)
    assert res1.mode == WorkflowMode.MODE_B_CREATIVE_GENERATION
    assert "design" in res1.executed_stages
    assert "modeling" in res1.executed_stages
    assert "optimization" in res1.executed_stages
    assert "rigging_and_animation" in res1.executed_stages
    assert "physics" in res1.executed_stages
    assert "export" in res1.executed_stages
    assert res1.skipped_stages == []
    assert res1.export_verifications["UE5_fbx"]["status"] == "PASS"
    assert res1.export_verifications["Unity_glb"]["status"] == "PASS"

    # Verify design assets were strictly tagged CONCEPT_REFERENCE
    ws1 = Path(res1.workspace_dir)
    profile1 = json.loads((ws1 / "schemas" / "human_profile.json").read_text(encoding="utf-8"))
    assert all(r["asset_type"] == "CONCEPT_REFERENCE" for r in profile1["references"])

    # 2. Simulate partial failure/interruption after `modeling` by resetting later checkpoints, then resume=True
    proj_path = ws1 / "schemas" / "character_project.json"
    proj = CharacterProject.model_validate_json(proj_path.read_text(encoding="utf-8"))
    for stage in ("optimization", "rigging_and_animation", "physics", "export", "qa_finalization"):
        proj.checkpoints[stage] = proj.checkpoints[stage].model_copy(
            update={"status": StageStatus.FAILED, "error_message": "Simulated interruption"}
        )
    proj.status = StageStatus.FAILED
    proj_path.write_text(proj.model_dump_json(indent=2), encoding="utf-8")

    res_resumed = run_sample(output_dir=runs_root, task_id="cyber_01", resume=True, fast=True)
    assert res_resumed.status in (QAStatus.PASS, QAStatus.WARN)
    # `design` and `modeling` MUST be skipped without re-running!
    assert "design" in res_resumed.skipped_stages
    assert "modeling" in res_resumed.skipped_stages
    assert "design" not in res_resumed.executed_stages
    assert "modeling" not in res_resumed.executed_stages
    # Remaining stages MUST execute and complete
    assert "optimization" in res_resumed.executed_stages
    assert "rigging_and_animation" in res_resumed.executed_stages
    assert "physics" in res_resumed.executed_stages
    assert "export" in res_res_umed.executed_stages if False else "export" in res_resumed.executed_stages

    # 3. A second run without task_id creates a separate isolated workspace without overwriting cyber_01
    res2 = run_sample(output_dir=runs_root, fast=True)
    assert Path(res2.workspace_dir) != ws1
    assert (ws1 / "schemas" / "character_project.json").is_file()


def test_mode_c_existing_blend_and_cli(tmp_path: Path, runner: BlenderRunner) -> None:
    """Real Mode C CLI execution on an existing character .blend -> Opt -> Rig/Anim -> Physics -> Export + Reimport PASS."""
    src_dir = tmp_path / "existing_model"
    spec = get_modeling_preset(
        "athletic",
        character_id="mode_c_hero",
        style="sci_fi",
        pose="A_POSE",
        hair_mode="cards",
        quality_tier="AA",
        overrides={"render_turnaround": False},
    )
    model_res = run_modeling_pipeline(spec, output_dir=src_dir, verify_reopen=False)
    src_blend = model_res.blend_path
    src_bytes_before = src_blend.read_bytes()

    runs_root = tmp_path / "cli_runs"
    cmd = [
        sys.executable,
        "-m",
        "game_character.orchestrator",
        "--mode",
        "MODE_C_GAME_PRODUCTION",
        "--project-id",
        "cli_proj",
        "--character-id",
        "mode_c_hero",
        "--source-blend",
        str(src_blend),
        "--actions",
        "Idle,Walk,Attack,Death",
        "--runs-dir",
        str(runs_root),
        "--task-id",
        "cli_01",
        "--no-previews",
        "--no-turnaround",
        "--json",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"CLI failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    payload = json.loads(proc.stdout)
    assert payload["mode"] == "MODE_C_GAME_PRODUCTION"
    assert payload["status"] in ("PASS", "WARN")
    assert payload["export_verifications"]["UE5_fbx"]["status"] == "PASS"
    assert payload["export_verifications"]["Unity_glb"]["status"] == "PASS"
    assert "design" not in payload["executed_stages"]
    assert "modeling" not in payload["executed_stages"]
    assert "optimization" in payload["executed_stages"]
    assert "rigging_and_animation" in payload["executed_stages"]
    assert "physics" in payload["executed_stages"]
    assert "export" in payload["executed_stages"]

    # Source .blend must never be modified in-place
    assert src_blend.read_bytes() == src_bytes_before
