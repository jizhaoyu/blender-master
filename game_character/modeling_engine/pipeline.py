"""Host-side orchestration pipeline for headless Blender character modeling."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from game_character.core import BlenderRunner, TaskRunResult

from .presets import CharacterModelingSpec, get_modeling_preset

BLENDER_CHARACTER_GEN_SCRIPT = Path(__file__).resolve().with_name("blender_character_gen.py")


@dataclass
class ModelingPipelineResult:
    """Result returned by `run_modeling_pipeline`."""

    status: str
    character_id: str
    blend_path: Path
    render_dir: Path
    report_path: Path
    report: dict[str, Any]
    reopen_summary: dict[str, Any]
    run_result: TaskRunResult


def run_modeling_pipeline(
    spec: CharacterModelingSpec | None = None,
    *,
    output_dir: str | Path,
    blender_exe: str | Path | None = None,
    timeout_seconds: float = 180.0,
    verify_reopen: bool = True,
) -> ModelingPipelineResult:
    """Execute headless Blender 5.3.1 character generation and optional reopen verification."""
    resolved_spec = spec or get_modeling_preset("athletic")
    out_root = Path(output_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    config_path = out_root / f"{resolved_spec.character_id}_modeling_config.json"
    out_blend = out_root / f"{resolved_spec.character_id}.blend"
    render_dir = out_root / "turnaround_clay"
    report_path = out_root / f"{resolved_spec.character_id}_modeling_report.json"
    log_path = out_root / f"{resolved_spec.character_id}_modeling_runner.log.json"

    payload = {
        "spec": resolved_spec.model_dump(mode="json"),
        "out_blend": str(out_blend),
        "render_dir": str(render_dir),
        "report_path": str(report_path),
    }
    config_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    runner = BlenderRunner(blender_exe=blender_exe)
    run_res = runner.run_blender_script(
        BLENDER_CHARACTER_GEN_SCRIPT,
        script_args=["--config", str(config_path)],
        log_path=log_path,
        timeout_seconds=timeout_seconds,
    )
    if run_res.returncode != 0 or not report_path.is_file():
        raise RuntimeError(
            f"Headless modeling failed (rc={run_res.returncode}, status={run_res.status}): "
            f"{run_res.stderr.strip() or run_res.stdout.strip()}"
        )

    report = json.loads(report_path.read_text(encoding="utf-8"))
    reopen_summary: dict[str, Any] = {}
    if verify_reopen:
        reopen_summary = runner.reopen_verify_blend(out_blend)

    return ModelingPipelineResult(
        status=str(report.get("status", "PASS")),
        character_id=resolved_spec.character_id,
        blend_path=out_blend,
        render_dir=render_dir,
        report_path=report_path,
        report=report,
        reopen_summary=reopen_summary,
        run_result=run_res,
    )
