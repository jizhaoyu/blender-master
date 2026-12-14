"""Host-side orchestration pipeline for game character optimization, baking, LODs, and QA."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from game_character.core import BlenderRunner, TaskRunResult

from .budgets import (
    BudgetProfile,
    CharacterRole,
    QualityTier,
    TargetPlatform,
    evaluate_budget,
    resolve_budget_profile,
)

BLENDER_OPTIMIZE_SCRIPT = Path(__file__).resolve().with_name("blender_optimize.py")


@dataclass
class OptimizationPipelineResult:
    """Result returned by `run_optimization_pipeline`."""

    status: str
    budget: BudgetProfile
    optimized_blend: Path
    textures_dir: Path
    report_path: Path
    report: dict[str, Any]
    reopen_summary: dict[str, Any]
    run_result: TaskRunResult


def run_optimization_pipeline(
    source_blend: str | Path,
    *,
    output_dir: str | Path,
    budget: BudgetProfile | None = None,
    quality_tier: QualityTier = "AA",
    character_role: CharacterRole = "hero",
    camera_distance: float = 3.0,
    platform: TargetPlatform = "pc",
    bake_resolution: int | None = None,
    bake_samples: int = 8,
    blender_exe: str | Path | None = None,
    timeout_seconds: float = 240.0,
    verify_reopen: bool = True,
) -> OptimizationPipelineResult:
    """Execute headless Blender optimization, PBR map baking, LOD0-LOD3 generation, and QA."""
    src_blend_path = Path(source_blend).resolve()
    if not src_blend_path.is_file():
        raise FileNotFoundError(f"Source .blend file not found: {src_blend_path}")

    resolved_budget = budget or resolve_budget_profile(
        quality_tier=quality_tier,
        character_role=character_role,
        camera_distance=camera_distance,
        platform=platform,
    )
    resolved_bake_res = int(bake_resolution or resolved_budget.recommended_bake_res)

    out_root = Path(output_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    textures_dir = out_root / "textures"
    out_blend = out_root / f"{src_blend_path.stem}_optimized.blend"
    raw_qa_path = out_root / f"{src_blend_path.stem}_raw_qa.json"
    report_path = out_root / f"{src_blend_path.stem}_optimization_report.json"
    config_path = out_root / f"{src_blend_path.stem}_optimize_config.json"
    log_path = out_root / f"{src_blend_path.stem}_optimize_runner.log.json"

    payload = {
        "source_blend": str(src_blend_path),
        "out_blend": str(out_blend),
        "textures_dir": str(textures_dir),
        "raw_qa_path": str(raw_qa_path),
        "bake_resolution": resolved_bake_res,
        "bake_samples": int(bake_samples),
        "budget": resolved_budget.model_dump(mode="json"),
    }
    config_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    runner = BlenderRunner(blender_exe=blender_exe)
    run_res = runner.run_blender_script(
        BLENDER_OPTIMIZE_SCRIPT,
        script_args=["--config", str(config_path)],
        log_path=log_path,
        timeout_seconds=timeout_seconds,
    )
    if run_res.returncode != 0 or not raw_qa_path.is_file():
        raise RuntimeError(
            f"Headless optimization failed (rc={run_res.returncode}, status={run_res.status}): "
            f"{run_res.stderr.strip() or run_res.stdout.strip()}"
        )

    qa_metrics = json.loads(raw_qa_path.read_text(encoding="utf-8"))
    evaluation = evaluate_budget(qa_metrics, resolved_budget)

    report = {
        "status": evaluation["status"],
        "budget": resolved_budget.model_dump(mode="json"),
        "qa_metrics": qa_metrics,
        "evaluation": evaluation,
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    reopen_summary: dict[str, Any] = {}
    if verify_reopen:
        reopen_summary = runner.reopen_verify_blend(out_blend)

    return OptimizationPipelineResult(
        status=evaluation["status"],
        budget=resolved_budget,
        optimized_blend=out_blend,
        textures_dir=textures_dir,
        report_path=report_path,
        report=report,
        reopen_summary=reopen_summary,
        run_result=run_res,
    )
