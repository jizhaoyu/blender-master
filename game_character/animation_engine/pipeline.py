"""Host-side orchestration pipeline for Blender 5.3.1 rigging, animation, and facial Blendshapes."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

from game_character.core import BlenderRunner, TaskRunResult, discover_blender

from .action_spec import (
    REQUIRED_GAME_ACTIONS,
    AnimationQAReport,
    BlendshapeAuditReport,
)
from .skeleton_spec import STANDARD_HEIGHT_M, RigAuditReport

_BLENDER_SCRIPT_PATH: Path = Path(__file__).resolve().parent / "blender_rig_anim.py"


@dataclass
class RigAndAnimationConfig:
    """Configuration for executing the headless rigging & animation pipeline."""

    output_dir: Path
    character_name: str = "Hero"
    height_m: float = STANDARD_HEIGHT_M
    include_fingers: bool = True
    root_motion: bool = True
    use_rigify_adapter: bool = False
    actions: tuple[str, ...] = REQUIRED_GAME_ACTIONS
    render_previews: bool = True
    preview_actions: tuple[str, ...] = ("Idle", "Walk", "Attack", "Death")
    ik_influence: float = 0.0
    verify_inplace_toggle: bool = True
    source_blend: Path | None = None
    output_blend: Path | None = None
    auto_fit_height: bool = True

    def to_json_dict(self) -> dict[str, Any]:
        """Serialize pipeline configuration to JSON-compatible dictionary."""
        return {
            "output_dir": str(Path(self.output_dir).resolve()),
            "character_name": self.character_name,
            "height_m": self.height_m,
            "include_fingers": self.include_fingers,
            "root_motion": self.root_motion,
            "use_rigify_adapter": self.use_rigify_adapter,
            "actions": list(self.actions),
            "render_previews": self.render_previews,
            "preview_actions": list(self.preview_actions),
            "ik_influence": self.ik_influence,
            "verify_inplace_toggle": self.verify_inplace_toggle,
            "source_blend": str(Path(self.source_blend).resolve()) if self.source_blend else None,
            "output_blend": str(Path(self.output_blend).resolve()) if self.output_blend else None,
            "auto_fit_height": self.auto_fit_height,
        }


@dataclass
class RigAndAnimationResult:
    """Structured pipeline execution result including quantitative audits and artifact paths."""

    status: str
    passed: bool
    blender_version: str
    blend_path: Path | None
    retarget_map_path: Path | None
    state_machine_path: Path | None
    report_path: Path | None
    rig_audit: RigAuditReport | None
    animation_reports: list[AnimationQAReport]
    in_place_walk_audit: AnimationQAReport | None
    blendshape_audit: BlendshapeAuditReport | None
    preview_images: dict[str, Path] = field(default_factory=dict)
    raw_report: dict[str, Any] = field(default_factory=dict)
    runner_result: TaskRunResult | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert result into a JSON-serializable summary dict."""
        return {
            "status": self.status,
            "passed": self.passed,
            "blender_version": self.blender_version,
            "blend_path": str(self.blend_path) if self.blend_path else None,
            "retarget_map_path": str(self.retarget_map_path) if self.retarget_map_path else None,
            "state_machine_path": str(self.state_machine_path) if self.state_machine_path else None,
            "report_path": str(self.report_path) if self.report_path else None,
            "rig_audit": self.rig_audit.to_dict() if self.rig_audit else None,
            "animation_reports": [a.to_dict() for a in self.animation_reports],
            "in_place_walk_audit": (
                self.in_place_walk_audit.to_dict() if self.in_place_walk_audit else None
            ),
            "blendshape_audit": self.blendshape_audit.to_dict() if self.blendshape_audit else None,
            "preview_images": {k: str(v) for k, v in self.preview_images.items()},
        }


def run_rig_and_animation_pipeline(
    config: RigAndAnimationConfig,
    *,
    runner: BlenderRunner | None = None,
    timeout_seconds: float = 180.0,
) -> RigAndAnimationResult:
    """Execute rigging, animation, facial Blendshapes, and audits inside Blender 5.3.1."""
    out_dir = Path(config.output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = out_dir / "rig_animation_config.json"
    cfg_path.write_text(
        json.dumps(config.to_json_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    active_runner = runner or BlenderRunner(blender_exe=discover_blender())
    run_res = active_runner.run_blender_script(
        _BLENDER_SCRIPT_PATH,
        script_args=["--config", str(cfg_path)],
        source_blend=Path(config.source_blend).resolve() if config.source_blend else None,
        log_path=out_dir / "blender_rig_anim.log.json",
        timeout_seconds=timeout_seconds,
    )

    report_path = out_dir / "rig_animation_report.json"
    if not report_path.is_file():
        return RigAndAnimationResult(
            status="FAIL" if run_res.returncode != 0 else run_res.status,
            passed=False,
            blender_version="",
            blend_path=None,
            retarget_map_path=None,
            state_machine_path=None,
            report_path=None,
            rig_audit=None,
            animation_reports=[],
            in_place_walk_audit=None,
            blendshape_audit=None,
            raw_report={"stderr": run_res.stderr, "stdout": run_res.stdout},
            runner_result=run_res,
        )

    raw = json.loads(report_path.read_text(encoding="utf-8-sig"))
    rig_audit = RigAuditReport.from_dict(raw["rig_audit"])
    anim_reports = [AnimationQAReport.from_dict(item) for item in raw.get("animation_reports", [])]
    in_place_raw = raw.get("in_place_walk_audit")
    in_place_audit = AnimationQAReport.from_dict(in_place_raw) if in_place_raw else None
    blendshape_audit = BlendshapeAuditReport.from_dict(raw["blendshape_audit"])
    previews = {k: Path(v) for k, v in raw.get("preview_images", {}).items()}
    passed = raw.get("status") == "PASS" and run_res.returncode == 0

    return RigAndAnimationResult(
        status="PASS" if passed else "FAIL",
        passed=passed,
        blender_version=str(raw.get("blender_version", "")),
        blend_path=Path(raw["blend_path"]) if raw.get("blend_path") else None,
        retarget_map_path=(
            Path(raw["retarget_map_path"]) if raw.get("retarget_map_path") else None
        ),
        state_machine_path=(
            Path(raw["state_machine_path"]) if raw.get("state_machine_path") else None
        ),
        report_path=report_path,
        rig_audit=rig_audit,
        animation_reports=anim_reports,
        in_place_walk_audit=in_place_audit,
        blendshape_audit=blendshape_audit,
        preview_images=previews,
        raw_report=raw,
        runner_result=run_res,
    )


def summarize_pipeline_result(result: RigAndAnimationResult) -> dict[str, Any]:
    """Return a compact JSON-friendly summary of a `RigAndAnimationResult`."""
    return result.to_dict()
