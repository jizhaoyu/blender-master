"""Tests for .agents/rules, .agents/skills, game_character/schemas, workspace resume, and license audit."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError
import pytest
import yaml

from game_character.core import REPO_ROOT, verify_manifest
from game_character.schemas import (
    REQUIRED_FACIAL_BLENDSHAPES,
    REQUIRED_GAME_ACTIONS,
    RECONSTRUCTION_STAGES,
    SCHEMA_MODELS_BY_FILENAME,
    AnimationConfig,
    BodyParams,
    CameraSpec,
    CharacterGenre,
    CharacterProject,
    ClothingLayerSpec,
    ClothingSpec,
    ExportConfig,
    FaceExpressionParams,
    FaceHeadPoseParams,
    FaceIdentityParams,
    FaceParams,
    HumanProfile,
    MaterialSpec,
    PhysicsSpec,
    QAMetricItem,
    QAReport,
    QAStatus,
    QualityTier,
    ReconstructionConfig,
    ReferenceAsset,
    ReferenceAssetType,
    RestPoseType,
    SimulationDomain,
    StageStatus,
    ViewType,
    WorkflowMode,
    WorkspaceManager,
    assert_photogrammetric_reference,
    export_all_json_schemas,
    load_schema,
    save_schema,
    schema_sha256,
    validate_safe_identifier,
)

EXPECTED_RULES: tuple[str, ...] = (
    "architecture.md",
    "blender-python.md",
    "game-character.md",
    "human-reconstruction.md",
    "game-optimization.md",
    "animation.md",
    "security.md",
    "testing.md",
)

EXPECTED_SKILLS: tuple[str, ...] = (
    "game-character-design",
    "human-reconstruction",
    "face-identity-reconstruction",
    "character-modeling",
    "character-retopology",
    "character-materials",
    "character-rigging",
    "character-animation",
    "character-physics",
    "game-asset-export",
    "character-quality-assurance",
)

REQUIRED_SKILL_SECTIONS: tuple[str, ...] = (
    "## 调用条件",
    "## 输入与输出数据契约",
    "## 分步执行流程",
    "## 错误处理与断点恢复",
    "## 测试与验证命令",
    "## 依赖与许可证说明",
    "## 不适用场景",
)


def _parse_frontmatter(markdown_text: str) -> tuple[dict[str, str], str]:
    """Parse YAML frontmatter delimited by leading `---` blocks."""
    assert markdown_text.startswith("---\n") or markdown_text.startswith("---\r\n")
    lines = markdown_text.splitlines()
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    assert end_idx is not None, "Missing closing YAML frontmatter delimiter '---'"
    fm_text = "\n".join(lines[1:end_idx])
    body = "\n".join(lines[end_idx + 1 :])
    data = yaml.safe_load(fm_text)
    assert isinstance(data, dict)
    return data, body


def test_rules_exist_and_cover_core_policies() -> None:
    """Verify all 8 .agents/rules/ markdown files exist, are UTF-8 readable, and encode required policies."""
    rules_dir = REPO_ROOT / ".agents" / "rules"
    assert rules_dir.is_dir()

    actual_files = {p.name for p in rules_dir.glob("*.md")}
    assert set(EXPECTED_RULES).issubset(actual_files)

    rule_texts = {
        name: (rules_dir / name).read_text(encoding="utf-8")
        for name in EXPECTED_RULES
    }
    for name, text in rule_texts.items():
        assert len(text.strip()) >= 300, f"Rule {name} is unexpectedly short"

    assert "blender-precision-control/" in rule_texts["architecture.md"]
    assert ".agents/skills/" in rule_texts["architecture.md"]
    assert "discover_blender" in rule_texts["blender-python.md"]
    assert "action.slots" in rule_texts["blender-python.md"]
    assert "CONCEPT_REFERENCE" in rule_texts["game-character.md"]
    assert "identity_shape" in rule_texts["human-reconstruction.md"]
    assert "holdout_views" in rule_texts["human-reconstruction.md"]
    assert "QualityTier" in rule_texts["game-optimization.md"]
    assert "BLENDER_OFFLINE" in rule_texts["animation.md"]
    assert "ENGINE_RUNTIME_SPEC" in rule_texts["animation.md"]
    assert "allow_noncommercial_models" in rule_texts["security.md"]
    assert "UNOBSERVABLE" in rule_texts["testing.md"]


def test_all_eleven_skills_frontmatter_and_sections() -> None:
    """Validate all 11 modular skills under .agents/skills/ for YAML frontmatter and required sections."""
    skills_dir = REPO_ROOT / ".agents" / "skills"
    assert skills_dir.is_dir()

    for skill_name in EXPECTED_SKILLS:
        skill_md = skills_dir / skill_name / "SKILL.md"
        assert skill_md.is_file(), f"Missing skill file: {skill_md}"
        content = skill_md.read_text(encoding="utf-8")
        frontmatter, body = _parse_frontmatter(content)

        assert frontmatter.get("name") == skill_name
        description = frontmatter.get("description", "")
        assert isinstance(description, str) and len(description.strip()) >= 30
        assert ".agents/skills/" in body
        assert "game_character/schemas/" in body
        assert "MODEL_LICENSE_AUDIT.md" in body

        for section in REQUIRED_SKILL_SECTIONS:
            assert section in body, f"Skill {skill_name} missing required section {section!r}"


def test_five_schema_roundtrips_and_json_schema_export(tmp_path: Path) -> None:
    """Verify Pydantic v2 roundtrip persistence and JSON Schema export for all 5 config/profile files."""
    profile = HumanProfile(
        project_id="proj_alpha",
        character_id="hero_qinglan",
        display_name="Qinglan",
        mode=WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION,
        genre=CharacterGenre.FANTASY,
        body=BodyParams(height_m=1.72, rest_pose=RestPoseType.A_POSE),
        face=FaceParams(
            identity_shape=FaceIdentityParams(eye_spacing_ratio=0.45),
            expression=FaceExpressionParams(blendshape_weights={"mouthSmileLeft": 0.6}),
            head_pose=FaceHeadPoseParams(yaw_deg=10.0, pitch_deg=-5.0, roll_deg=1.5),
        ),
        clothing=ClothingSpec(
            layers=[
                ClothingLayerSpec(
                    layer_id="outer_jacket",
                    name="Tactical Coat",
                    category="jacket",
                    material_slot="MAT_Coat",
                )
            ]
        ),
        materials=[
            MaterialSpec(
                material_name="MAT_Coat",
                texture_resolution=2048,
                maps={"albedo": "textures/coat_albedo.png", "normal": "textures/coat_normal.png"},
            )
        ],
        references=[
            ReferenceAsset(
                asset_id="ref_front",
                asset_type=ReferenceAssetType.PHOTO_REFERENCE,
                file_path="inputs/front.png",
                view=ViewType.FRONT,
                use_as_photogrammetric_truth=True,
            ),
            ReferenceAsset(
                asset_id="ref_concept",
                asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
                file_path="inputs/concept.png",
                use_as_photogrammetric_truth=False,
            ),
        ],
    )

    project = CharacterProject(
        project_id="proj_alpha",
        character_id="hero_qinglan",
        mode=WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION,
        genre=CharacterGenre.FANTASY,
        quality_tier=QualityTier.AA,
        workspace_dir=str(tmp_path),
        cameras=[
            CameraSpec(name="front_cam", projection="ORTHO", eye=(0.0, -3.5, 0.9), target=(0.0, 0.0, 0.9)),
            CameraSpec(name="oblique_cam", projection="PERSP", eye=(2.4, -2.4, 1.4), target=(0.0, 0.0, 0.9)),
        ],
        qa_reports=[
            QAReport(
                report_id="qa_init",
                overall_status=QAStatus.PASS,
                stage="design",
                metrics=[QAMetricItem(name="view_alignment", value=0.98, threshold=">=0.85", status=QAStatus.PASS)],
            )
        ],
    )

    recon_cfg = ReconstructionConfig(
        project_id="proj_alpha",
        character_id="hero_qinglan",
        input_references=profile.references,
        cameras=project.cameras,
    )
    anim_cfg = AnimationConfig(project_id="proj_alpha", character_id="hero_qinglan")
    export_cfg = ExportConfig(project_id="proj_alpha", character_id="hero_qinglan")

    instances = {
        "human_profile.json": (HumanProfile, profile),
        "character_project.json": (CharacterProject, project),
        "reconstruction_config.json": (ReconstructionConfig, recon_cfg),
        "animation_config.json": (AnimationConfig, anim_cfg),
        "export_config.json": (ExportConfig, export_cfg),
    }
    assert set(instances.keys()) == set(SCHEMA_MODELS_BY_FILENAME.keys())

    for filename, (cls, instance) in instances.items():
        target = tmp_path / filename
        save_schema(instance, target)
        reloaded = load_schema(cls, target)
        assert reloaded == instance
        assert len(schema_sha256(reloaded)) == 64

    schema_out = export_all_json_schemas(tmp_path / "json_schemas")
    assert len(schema_out) == 5
    for schema_path in schema_out.values():
        assert schema_path.is_file()
        parsed = json.loads(schema_path.read_text(encoding="utf-8"))
        assert "properties" in parsed and "title" in parsed


def test_schema_guards_reference_decoupling_and_identifiers() -> None:
    """Verify CONCEPT_REFERENCE rejection, face decoupling, physics domain guard, and Windows name safety."""
    with pytest.raises(ValidationError, match="CONCEPT_REFERENCE"):
        ReferenceAsset(
            asset_id="bad_concept",
            asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
            file_path="inputs/concept.png",
            use_as_photogrammetric_truth=True,
        )

    concept = ReferenceAsset(
        asset_id="ok_concept",
        asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
        file_path="inputs/concept.png",
    )
    with pytest.raises(ValueError, match="CONCEPT_REFERENCE"):
        assert_photogrammetric_reference(concept)

    photo = ReferenceAsset(
        asset_id="ok_photo",
        asset_type=ReferenceAssetType.PHOTO_REFERENCE,
        file_path="inputs/photo.png",
        use_as_photogrammetric_truth=True,
    )
    recon = ReconstructionConfig(
        project_id="proj_1",
        character_id="char_1",
        input_references=[concept, photo],
    )
    assert [r.asset_id for r in recon.get_photogrammetric_references()] == ["ok_photo"]

    # Face decoupling: mutating expression or head_pose must not alter identity_shape
    face = FaceParams()
    identity_before = face.identity_shape.model_copy(deep=True)
    face.expression.blendshape_weights["jawOpen"] = 0.85
    face.head_pose.yaw_deg = 25.0
    assert face.identity_shape == identity_before

    # AnimationConfig defaults cover all 14 required actions & blendshapes
    anim = AnimationConfig(project_id="proj_1", character_id="char_1")
    assert [a.name for a in anim.actions] == list(REQUIRED_GAME_ACTIONS)
    assert anim.facial_blendshapes == list(REQUIRED_FACIAL_BLENDSHAPES)

    # Physics domain mismatch must be rejected on CharacterProject
    with pytest.raises(ValidationError, match="BLENDER_OFFLINE"):
        CharacterProject(
            project_id="proj_1",
            character_id="char_1",
            mode=WorkflowMode.MODE_C_GAME_PRODUCTION,
            workspace_dir="runs/p1",
            physics_offline=PhysicsSpec(simulation_domain=SimulationDomain.ENGINE_RUNTIME_SPEC),
        )

    # Windows reserved device names & path traversal blocked
    for bad_id in ("CON", "nul", "COM1", "LPT9", "../escape", "bad/name"):
        with pytest.raises(ValueError):
            validate_safe_identifier(bad_id)


def test_workspace_isolation_and_checkpoint_resume(tmp_path: Path) -> None:
    """Verify isolated workspace creation, stage failure/recovery, resume, and path confinement."""
    manager = WorkspaceManager(tmp_path / "runs")
    ws = manager.create_workspace(
        project_id="studio_demo",
        character_id="cyber_nomad",
        mode=WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION,
        task_id="run01",
    )

    assert ws.root.is_dir()
    assert ws.schema_path("character_project.json").is_file()
    assert ws.schema_path("human_profile.json").is_file()
    assert ws.schema_path("reconstruction_config.json").is_file()
    assert ws.schema_path("animation_config.json").is_file()
    assert ws.schema_path("export_config.json").is_file()

    # Duplicate creation without allow_reuse_existing must fail cleanly
    with pytest.raises(FileExistsError):
        manager.create_workspace(
            project_id="studio_demo",
            character_id="cyber_nomad",
            mode=WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION,
            task_id="run01",
        )

    # Path escape is rejected
    with pytest.raises(ValueError):
        ws.resolve_path("../../outside.txt")

    # Stage checkpoints & resume flow
    blend_1 = ws.checkpoints_dir / "camera_ok.blend"
    blend_1.write_bytes(b"BLENDER-TEST-STUB")

    ws.record_stage_start("camera")
    ws.record_stage_complete("camera", blend_file=blend_1, qa_status=QAStatus.PASS)
    ws.record_stage_start("body_proportions")
    ws.record_stage_failure("body_proportions", "Simulated timeout")

    reopened = manager.open_workspace(ws.root)
    assert reopened.get_resume_stage(RECONSTRUCTION_STAGES) == "body_proportions"
    assert reopened.get_last_completed_blend(RECONSTRUCTION_STAGES) == blend_1.resolve()

    # Retry increments attempt and advances resume stage once completed
    ckpt_retry = reopened.record_stage_start("body_proportions")
    assert ckpt_retry.attempt == 2
    reopened.record_stage_complete("body_proportions", qa_status=QAStatus.PASS)
    assert reopened.get_resume_stage(RECONSTRUCTION_STAGES) == "body_shape"

    project_after = reopened.load_project()
    assert project_after.checkpoints["body_proportions"].status == StageStatus.COMPLETED
    assert len(project_after.logs) >= 4


def test_model_license_audit_completeness() -> None:
    """Verify docs/MODEL_LICENSE_AUDIT.md audits all 8 tools/models and includes open-source fallbacks."""
    audit_path = REPO_ROOT / "docs" / "MODEL_LICENSE_AUDIT.md"
    assert audit_path.is_file()
    text = audit_path.read_text(encoding="utf-8")

    required_subjects = (
        "SMPL-X",
        "FLAME",
        "DECA",
        "MediaPipe",
        "OpenCV",
        "PyTorch",
        "Blender",
        "Rigify",
        "MakeHuman",
        "MPFB2",
    )
    for subject in required_subjects:
        assert subject in text, f"License audit missing subject: {subject}"

    for required_heading in ("代码许可证", "模型权重", "训练数据", "商用与再分发", "开源商用替代方案"):
        assert required_heading in text, f"License audit missing section/column: {required_heading}"

    assert "Non-Commercial" in text or "非商用" in text
    assert "Apache" in text
    assert "GPL-3.0" in text
    assert "AGPL-3.0" in text
    assert "CC0" in text


def test_protected_baseline_manifest_untouched() -> None:
    """Ensure legacy MANIFEST (17/17) and AGENTS.md remain untouched."""
    manifest = verify_manifest()
    assert manifest["status"] == "PASS"
    assert manifest["checked_count"] == 17
    assert manifest["mismatches"] == []
    assert (REPO_ROOT / "AGENTS.md").is_file()
