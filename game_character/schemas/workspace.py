"""Isolated task workspace and stage checkpoint persistence for Wave 2 orchestrator."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, Sequence
import uuid

from game_character.core.security import validate_safe_path

from .models import (
    AnimationConfig,
    CharacterProject,
    ExecutionLogEntry,
    ExportConfig,
    HumanProfile,
    QAStatus,
    ReconstructionConfig,
    StageCheckpoint,
    StageStatus,
    WorkflowMode,
    utc_now_iso,
    validate_safe_identifier,
)
from .serialization import load_schema, save_schema


class TaskWorkspace:
    """Isolated directory layout and checkpoint/resume controller for a single character task."""

    SUBDIRS: tuple[str, ...] = ("inputs", "schemas", "checkpoints", "renders", "exports", "logs")

    def __init__(self, root_dir: Path) -> None:
        self.root: Path = root_dir.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        for sub in self.SUBDIRS:
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    @property
    def inputs_dir(self) -> Path:
        return self.root / "inputs"

    @property
    def schemas_dir(self) -> Path:
        return self.root / "schemas"

    @property
    def checkpoints_dir(self) -> Path:
        return self.root / "checkpoints"

    @property
    def renders_dir(self) -> Path:
        return self.root / "renders"

    @property
    def exports_dir(self) -> Path:
        return self.root / "exports"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    def resolve_path(self, relative_path: str | Path) -> Path:
        """Resolve a path inside the workspace and block any parent-directory escape."""
        candidate = Path(relative_path)
        if candidate.is_absolute():
            return validate_safe_path(candidate, self.root)
        return validate_safe_path(self.root / candidate, self.root)

    def schema_path(self, filename: str) -> Path:
        """Return the confined path for one of the 5 canonical schema JSON files."""
        return validate_safe_path(self.schemas_dir / filename, self.schemas_dir)

    def save_profile(self, profile: HumanProfile) -> Path:
        return save_schema(profile, self.schema_path("human_profile.json"))

    def load_profile(self) -> HumanProfile:
        return load_schema(HumanProfile, self.schema_path("human_profile.json"))

    def save_project(self, project: CharacterProject) -> Path:
        return save_schema(project, self.schema_path("character_project.json"))

    def load_project(self) -> CharacterProject:
        return load_schema(CharacterProject, self.schema_path("character_project.json"))

    def save_reconstruction_config(self, config: ReconstructionConfig) -> Path:
        return save_schema(config, self.schema_path("reconstruction_config.json"))

    def load_reconstruction_config(self) -> ReconstructionConfig:
        return load_schema(ReconstructionConfig, self.schema_path("reconstruction_config.json"))

    def save_animation_config(self, config: AnimationConfig) -> Path:
        return save_schema(config, self.schema_path("animation_config.json"))

    def load_animation_config(self) -> AnimationConfig:
        return load_schema(AnimationConfig, self.schema_path("animation_config.json"))

    def save_export_config(self, config: ExportConfig) -> Path:
        return save_schema(config, self.schema_path("export_config.json"))

    def load_export_config(self) -> ExportConfig:
        return load_schema(ExportConfig, self.schema_path("export_config.json"))

    def has_project(self) -> bool:
        return self.schema_path("character_project.json").is_file()

    def record_stage_start(self, stage_name: str) -> StageCheckpoint:
        """Persist stage IN_PROGRESS state and increment attempt counter when retrying."""
        validate_safe_identifier(stage_name, "stage_name")
        project = self.load_project()
        prev = project.checkpoints.get(stage_name)
        attempt = (prev.attempt + 1) if prev is not None and prev.status != StageStatus.PENDING else 1
        ckpt = StageCheckpoint(
            stage_name=stage_name,
            status=StageStatus.IN_PROGRESS,
            started_at_utc=utc_now_iso(),
            attempt=attempt,
            blend_file=prev.blend_file if prev else None,
            artifacts=dict(prev.artifacts) if prev else {},
        )
        project.checkpoints[stage_name] = ckpt
        project.current_stage = stage_name
        project.status = StageStatus.IN_PROGRESS
        project.logs.append(
            ExecutionLogEntry(
                stage=stage_name,
                level="INFO",
                message=f"Stage {stage_name} started (attempt {attempt})",
            )
        )
        self.save_project(project)
        return ckpt

    def record_stage_complete(
        self,
        stage_name: str,
        *,
        blend_file: Path | str | None = None,
        artifacts: dict[str, str] | None = None,
        qa_status: QAStatus | None = None,
    ) -> StageCheckpoint:
        """Persist stage COMPLETED state, artifacts, and optional checkpoint `.blend` path."""
        validate_safe_identifier(stage_name, "stage_name")
        project = self.load_project()
        prev = project.checkpoints.get(stage_name)
        ckpt = StageCheckpoint(
            stage_name=stage_name,
            status=StageStatus.COMPLETED,
            started_at_utc=prev.started_at_utc if prev else utc_now_iso(),
            completed_at_utc=utc_now_iso(),
            attempt=prev.attempt if prev else 1,
            blend_file=str(blend_file) if blend_file is not None else (prev.blend_file if prev else None),
            artifacts=dict(artifacts) if artifacts is not None else (dict(prev.artifacts) if prev else {}),
            qa_status=qa_status,
        )
        project.checkpoints[stage_name] = ckpt
        project.current_stage = stage_name
        project.logs.append(
            ExecutionLogEntry(
                stage=stage_name,
                level="INFO",
                message=f"Stage {stage_name} completed",
                details={"qa_status": qa_status.value if qa_status else None},
            )
        )
        self.save_project(project)
        return ckpt

    def record_stage_failure(self, stage_name: str, error_message: str) -> StageCheckpoint:
        """Persist stage FAILED state and error log for diagnostics and safe resume."""
        validate_safe_identifier(stage_name, "stage_name")
        project = self.load_project()
        prev = project.checkpoints.get(stage_name)
        ckpt = StageCheckpoint(
            stage_name=stage_name,
            status=StageStatus.FAILED,
            started_at_utc=prev.started_at_utc if prev else utc_now_iso(),
            completed_at_utc=utc_now_iso(),
            attempt=prev.attempt if prev else 1,
            blend_file=prev.blend_file if prev else None,
            artifacts=dict(prev.artifacts) if prev else {},
            qa_status=QAStatus.FAIL,
            error_message=error_message,
        )
        project.checkpoints[stage_name] = ckpt
        project.current_stage = stage_name
        project.status = StageStatus.FAILED
        project.logs.append(
            ExecutionLogEntry(
                stage=stage_name,
                level="ERROR",
                message=f"Stage {stage_name} failed: {error_message}",
            )
        )
        self.save_project(project)
        return ckpt

    def get_resume_stage(self, ordered_stages: Sequence[str]) -> str | None:
        """Return the first stage in `ordered_stages` that is not COMPLETED, or None if all finished."""
        project = self.load_project()
        for stage in ordered_stages:
            ckpt = project.checkpoints.get(stage)
            if ckpt is None or ckpt.status not in (StageStatus.COMPLETED, StageStatus.SKIPPED):
                return stage
        return None

    def get_last_completed_blend(self, ordered_stages: Sequence[str]) -> Path | None:
        """Return the latest existing `.blend` checkpoint file across completed stages."""
        project = self.load_project()
        for stage in reversed(ordered_stages):
            ckpt = project.checkpoints.get(stage)
            if ckpt and ckpt.status == StageStatus.COMPLETED and ckpt.blend_file:
                candidate = self.resolve_path(ckpt.blend_file) if not Path(ckpt.blend_file).is_absolute() else validate_safe_path(Path(ckpt.blend_file), self.root)
                if candidate.is_file():
                    return candidate
        return None

    def append_log(
        self,
        stage: str,
        message: str,
        *,
        level: Literal["INFO", "WARNING", "ERROR"] = "INFO",
        details: dict[str, Any] | None = None,
    ) -> ExecutionLogEntry:
        """Append an execution log entry into `character_project.json`."""
        project = self.load_project()
        entry = ExecutionLogEntry(
            stage=stage,
            level=level,
            message=message,
            details=details or {},
        )
        project.logs.append(entry)
        self.save_project(project)
        return entry


class WorkspaceManager:
    """Factory creating and reopening isolated per-task workspaces under a root runs directory."""

    def __init__(self, base_runs_dir: Path) -> None:
        self.base_runs_dir: Path = base_runs_dir.resolve()
        self.base_runs_dir.mkdir(parents=True, exist_ok=True)

    def create_workspace(
        self,
        *,
        project_id: str,
        character_id: str,
        mode: WorkflowMode,
        task_id: str | None = None,
        allow_reuse_existing: bool = False,
    ) -> TaskWorkspace:
        """Create an isolated workspace directory and initialize default project/profile schemas."""
        validate_safe_identifier(project_id, "project_id")
        validate_safe_identifier(character_id, "character_id")
        resolved_task_id = task_id or uuid.uuid4().hex[:10]
        validate_safe_identifier(resolved_task_id, "task_id")

        workspace_path = validate_safe_path(
            self.base_runs_dir / project_id / f"{character_id}__{resolved_task_id}",
            self.base_runs_dir,
        )
        if workspace_path.exists() and not allow_reuse_existing:
            raise FileExistsError(
                f"Task workspace already exists (use open_workspace or a new task_id): {workspace_path}"
            )

        ws = TaskWorkspace(workspace_path)
        if not ws.has_project():
            profile = HumanProfile(
                project_id=project_id,
                character_id=character_id,
                mode=mode,
            )
            project = CharacterProject(
                project_id=project_id,
                character_id=character_id,
                mode=mode,
                workspace_dir=str(ws.root),
            )
            anim_cfg = AnimationConfig(project_id=project_id, character_id=character_id)
            export_cfg = ExportConfig(project_id=project_id, character_id=character_id)
            ws.save_profile(profile)
            ws.save_project(project)
            ws.save_animation_config(anim_cfg)
            ws.save_export_config(export_cfg)
            if mode == WorkflowMode.MODE_A_REFERENCE_RECONSTRUCTION:
                recon_cfg = ReconstructionConfig(project_id=project_id, character_id=character_id)
                ws.save_reconstruction_config(recon_cfg)
                project.reconstruction_config_path = "schemas/reconstruction_config.json"
                ws.save_project(project)
        return ws

    def open_workspace(self, workspace_dir: Path) -> TaskWorkspace:
        """Reopen an existing isolated workspace confined under `base_runs_dir`."""
        resolved = validate_safe_path(workspace_dir, self.base_runs_dir)
        if not resolved.is_dir():
            raise FileNotFoundError(f"Workspace directory does not exist: {resolved}")
        ws = TaskWorkspace(resolved)
        if not ws.has_project():
            raise FileNotFoundError(f"Workspace missing schemas/character_project.json: {resolved}")
        return ws
