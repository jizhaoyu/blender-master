"""Host-side orchestration pipeline for Blender 5.3.1 physics and runtime specs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from game_character.core import BlenderRunner, TaskRunResult

from .specs import (
    BLENDER_OFFLINE_DOMAIN,
    ENGINE_RUNTIME_SPEC_DOMAIN,
    write_json_file,
)


def validate_simulation_domain_tags(report: dict[str, Any]) -> list[str]:
    """Verify every physics sub-report and spec carries an explicit valid simulation_domain."""
    errors: list[str] = []
    expected_domains = {
        "cloth_offline": BLENDER_OFFLINE_DOMAIN,
        "cloth_runtime_spec": ENGINE_RUNTIME_SPEC_DOMAIN,
        "hair_offline": BLENDER_OFFLINE_DOMAIN,
        "hair_runtime_spec": ENGINE_RUNTIME_SPEC_DOMAIN,
        "joint_constraints": BLENDER_OFFLINE_DOMAIN,
        "interpenetration": BLENDER_OFFLINE_DOMAIN,
        "balance_contact": BLENDER_OFFLINE_DOMAIN,
        "ragdoll_spec": ENGINE_RUNTIME_SPEC_DOMAIN,
        "anim_physics_blend": ENGINE_RUNTIME_SPEC_DOMAIN,
    }
    for key, expected in expected_domains.items():
        section = report.get(key)
        if section is None:
            continue
        if not isinstance(section, dict):
            errors.append(f"Section {key!r} is not a dict")
            continue
        actual = section.get("simulation_domain")
        if actual != expected:
            errors.append(
                f"Section {key!r} has simulation_domain={actual!r}; expected {expected!r}"
            )
    return errors


def run_physics_pipeline(
    source_blend: Path,
    out_dir: Path,
    *,
    output_blend: Path | None = None,
    runner: BlenderRunner | None = None,
    cloth_object: str | None = None,
    hair_object: str | None = None,
    cloth_config: dict[str, Any] | None = None,
    hair_config: dict[str, Any] | None = None,
    enable_wind: bool = True,
    interpenetration_frames: Sequence[int] = (1, 5, 10),
    balance_frame: int = 1,
    ground_z_m: float = 0.0,
    total_mass_kg: float = 70.0,
    timeout_seconds: float = 180.0,
) -> tuple[dict[str, Any], TaskRunResult]:
    """Run Blender 5.3.1 physics bake, constraints, QA checks, and ragdoll spec generation."""
    resolved_src = source_blend.resolve()
    if not resolved_src.is_file():
        raise FileNotFoundError(f"Source .blend file not found: {resolved_src}")

    resolved_out = out_dir.resolve()
    resolved_out.mkdir(parents=True, exist_ok=True)
    resolved_dst_blend = (
        output_blend.resolve()
        if output_blend is not None
        else resolved_out / f"{resolved_src.stem}_physics.blend"
    )
    if resolved_dst_blend == resolved_src:
        raise ValueError("Refusing to overwrite source .blend in-place; specify a distinct output_blend")

    job_config: dict[str, Any] = {
        "source_blend": str(resolved_src),
        "output_blend": str(resolved_dst_blend),
        "out_dir": str(resolved_out),
        "cloth_object": cloth_object,
        "hair_object": hair_object,
        "cloth_config": cloth_config or {},
        "hair_config": hair_config or {},
        "enable_wind": enable_wind,
        "interpenetration_frames": [int(f) for f in interpenetration_frames],
        "balance_frame": int(balance_frame),
        "ground_z_m": float(ground_z_m),
        "total_mass_kg": float(total_mass_kg),
    }
    cfg_path = resolved_out / "physics_job.json"
    write_json_file(cfg_path, job_config)

    active_runner = runner or BlenderRunner()
    worker_script = Path(__file__).resolve().parent / "blender_physics.py"
    run_res = active_runner.run_blender_script(
        worker_script,
        script_args=["--config", str(cfg_path)],
        source_blend=resolved_src,
        log_path=resolved_out / "blender_physics.log.json",
        timeout_seconds=timeout_seconds,
    )

    report_path = resolved_out / "physics_report.json"
    if not report_path.is_file():
        raise RuntimeError(
            f"Blender physics job failed (rc={run_res.returncode}) without producing {report_path}: "
            f"{run_res.stderr.strip() or run_res.stdout.strip()}"
        )

    report: dict[str, Any] = json.loads(report_path.read_text(encoding="utf-8-sig"))
    domain_errors = validate_simulation_domain_tags(report)
    if domain_errors:
        report.setdefault("errors", []).extend(domain_errors)
        report["status"] = "FAIL"
        write_json_file(report_path, report)

    return report, run_res
