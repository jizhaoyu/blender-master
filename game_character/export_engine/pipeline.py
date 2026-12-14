"""Host-side orchestration pipeline for UE5/Unity/USD exports and re-import verification."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from game_character.core import BlenderRunner

from .profiles import (
    EngineTarget,
    build_ue5_export_manifest,
    build_unity_export_manifest,
    resolve_unity_humanoid_avatar_map,
)
from .verify_export import (
    ExportVerificationExpectations,
    verify_exported_asset,
)


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def run_export_pipeline(
    source_blend: Path,
    out_dir: Path,
    *,
    engines: Sequence[EngineTarget] = ("UE5", "Unity"),
    formats: Sequence[str] = ("fbx", "glb", "usdc", "blend"),
    asset_name: str | None = None,
    enable_root_motion: bool = True,
    ragdoll_spec_path: Path | None = None,
    runner: BlenderRunner | None = None,
    verify_reimport: bool = True,
    verify_usd_reimport: bool = False,
    timeout_seconds: float = 180.0,
) -> dict[str, Any]:
    """Export character assets for UE5/Unity and run mandatory fresh-Blender re-import verification."""
    resolved_src = source_blend.resolve()
    if not resolved_src.is_file():
        raise FileNotFoundError(f"Source .blend file not found: {resolved_src}")

    resolved_out = out_dir.resolve()
    resolved_out.mkdir(parents=True, exist_ok=True)
    active_runner = runner or BlenderRunner()
    export_script = Path(__file__).resolve().parent / "blender_export.py"

    ragdoll_spec: dict[str, Any] | None = None
    if ragdoll_spec_path is not None and ragdoll_spec_path.is_file():
        ragdoll_spec = json.loads(ragdoll_spec_path.read_text(encoding="utf-8-sig"))

    engine_results: dict[str, Any] = {}
    verification_reports: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    for engine in engines:
        engine_dir = resolved_out / engine.lower()
        engine_dir.mkdir(parents=True, exist_ok=True)
        cfg_path = engine_dir / f"export_job_{engine}.json"
        _write_json(
            cfg_path,
            {
                "out_dir": str(engine_dir),
                "engine": engine,
                "formats": list(formats),
                "asset_name": asset_name or resolved_src.stem,
                "enable_root_motion": enable_root_motion,
            },
        )
        run_res = active_runner.run_blender_script(
            export_script,
            script_args=["--config", str(cfg_path)],
            source_blend=resolved_src,
            log_path=engine_dir / f"blender_export_{engine}.log.json",
            timeout_seconds=timeout_seconds,
        )
        summary_file = engine_dir / f"export_source_summary_{engine}.json"
        if run_res.returncode != 0 or not summary_file.is_file():
            raise RuntimeError(
                f"Blender export failed for {engine} (rc={run_res.returncode}): "
                f"{run_res.stderr.strip() or run_res.stdout.strip()}"
            )

        export_payload = json.loads(summary_file.read_text(encoding="utf-8-sig"))
        summary = export_payload["source_summary"]
        exported_files = export_payload["exported_files"]

        manifest_paths: dict[str, str] = {}
        if engine == "UE5":
            ue5_manifest = build_ue5_export_manifest(
                summary,
                exported_files,
                ragdoll_spec=ragdoll_spec,
                enable_root_motion=enable_root_motion,
            )
            ue5_manifest_path = _write_json(engine_dir / "ue5_export_manifest.json", ue5_manifest)
            manifest_paths["ue5_manifest"] = str(ue5_manifest_path)
            if ragdoll_spec is not None:
                pa_path = _write_json(engine_dir / "ue5_physics_asset_spec.json", ragdoll_spec)
                manifest_paths["ue5_physics_asset_spec"] = str(pa_path)
        elif engine == "Unity":
            avatar_map = resolve_unity_humanoid_avatar_map(summary.get("deform_bones", []))
            avatar_path = _write_json(engine_dir / "unity_humanoid_avatar.json", avatar_map)
            unity_manifest = build_unity_export_manifest(
                summary,
                exported_files,
                avatar_map=avatar_map,
                ragdoll_spec=ragdoll_spec,
            )
            unity_manifest_path = _write_json(engine_dir / "unity_export_manifest.json", unity_manifest)
            manifest_paths["unity_humanoid_avatar"] = str(avatar_path)
            manifest_paths["unity_manifest"] = str(unity_manifest_path)

        engine_verifications: dict[str, Any] = {}
        if verify_reimport:
            expectations = ExportVerificationExpectations(
                expected_height_m=summary["height_m"] if summary.get("height_m", 0.0) > 0.0 else None,
                require_armature=bool(summary.get("armature_name")),
                min_bone_count=max(1, min(len(summary.get("deform_bones", [])), 4)),
                require_skinned_weights=len(summary.get("vertex_groups", [])) > 0,
                require_animations=len(summary.get("actions", [])) > 0,
                min_action_count=1 if summary.get("actions") else 0,
                require_shape_keys=len(summary.get("shape_keys", [])) > 0,
                expected_shape_keys=list(summary.get("shape_keys", [])),
                require_materials=len(summary.get("materials", [])) > 0,
                min_material_count=1 if summary.get("materials") else 0,
                expected_lod_objects=list(summary.get("lod_objects", [])),
            )
            for fmt, file_str in exported_files.items():
                if fmt in ("fbx", "glb") or (verify_usd_reimport and fmt in ("usd", "usdc")):
                    v_report = verify_exported_asset(
                        Path(file_str),
                        expectations=expectations,
                        runner=active_runner,
                        timeout_seconds=timeout_seconds,
                    )
                    v_key = f"{engine}_{fmt}"
                    v_dict = v_report.to_dict()
                    engine_verifications[fmt] = v_dict
                    verification_reports[v_key] = v_dict
                    if v_report.status != "PASS":
                        errors.append(f"Verification failed for {v_key}: {v_report.errors}")

        engine_results[engine] = {
            "exported_files": exported_files,
            "manifests": manifest_paths,
            "source_summary": summary,
            "verifications": engine_verifications,
        }

    overall_status = "PASS" if not errors else "FAIL"
    final_report = {
        "status": overall_status,
        "source_blend": str(resolved_src),
        "engines": engine_results,
        "verification_reports": verification_reports,
        "errors": errors,
    }
    _write_json(resolved_out / "export_report.json", final_report)
    return final_report
