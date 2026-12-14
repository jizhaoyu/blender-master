"""Environment and integrity diagnostic CLI for Blender Master Ultimate.

Usage:
    python scripts/doctor.py [--json] [--blender PATH]
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from game_character.core.environment import probe_environment  # noqa: E402


REQUIRED_CORE_PACKAGES: tuple[str, ...] = (
    "PIL",
    "numpy",
    "cv2",
    "pydantic",
    "yaml",
    "pytest",
)

OPTIONAL_HRS_PACKAGES: tuple[str, ...] = (
    "scipy",
    "sklearn",
    "torch",
    "onnxruntime",
    "mcp",
    "mediapipe",
    "smplx",
)

EXPECTED_RULE_COUNT = 8
EXPECTED_SKILL_COUNT = 11


def _check_python() -> dict[str, Any]:
    vi = sys.version_info
    ok = (vi.major, vi.minor) >= (3, 11)
    return {
        "status": "PASS" if ok else "FAIL",
        "executable": sys.executable,
        "version": f"{vi.major}.{vi.minor}.{vi.micro}",
        "requires": ">=3.11",
    }


def _check_schemas() -> dict[str, Any]:
    try:
        from game_character.schemas import (
            SCHEMA_MODELS_BY_FILENAME,
            TaskWorkspace,
            WorkspaceManager,
        )

        schema_names = sorted(SCHEMA_MODELS_BY_FILENAME.keys())
        for filename, model_cls in SCHEMA_MODELS_BY_FILENAME.items():
            json_schema = model_cls.model_json_schema()
            if "properties" not in json_schema:
                return {
                    "status": "FAIL",
                    "error": f"Schema {filename} missing properties",
                    "schemas": schema_names,
                }
        return {
            "status": "PASS",
            "schema_count": len(schema_names),
            "schemas": schema_names,
            "workspace_manager": WorkspaceManager.__name__,
            "task_workspace": TaskWorkspace.__name__,
        }
    except Exception as exc:
        return {"status": "FAIL", "error": f"{type(exc).__name__}: {exc}"}


def _check_orchestrator() -> dict[str, Any]:
    spec = importlib.util.find_spec("game_character.orchestrator")
    if spec is None:
        return {
            "status": "MISSING",
            "available": False,
            "error": "game_character.orchestrator not found",
        }
    try:
        mod = importlib.import_module("game_character.orchestrator")
        has_cls = hasattr(mod, "CharacterOrchestrator")
        has_plan = hasattr(mod, "infer_workflow_plan")
        ok = has_cls and has_plan
        return {
            "status": "PASS" if ok else "WARN",
            "available": True,
            "has_CharacterOrchestrator": has_cls,
            "has_infer_workflow_plan": has_plan,
        }
    except Exception as exc:
        return {
            "status": "FAIL",
            "available": False,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _check_hrs() -> dict[str, Any]:
    spec = importlib.util.find_spec("hrs.pipeline.orchestrator")
    if spec is None:
        return {"status": "MISSING", "available": False}
    try:
        mod = importlib.import_module("hrs.pipeline.orchestrator")
        has_cls = hasattr(mod, "HumanReconstructionPipeline")
        return {
            "status": "PASS" if has_cls else "WARN",
            "available": True,
            "has_HumanReconstructionPipeline": has_cls,
        }
    except Exception as exc:
        return {
            "status": "FAIL",
            "available": False,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _check_agents_and_protected_files() -> dict[str, Any]:
    rules_dir = REPO_ROOT / ".agents" / "rules"
    skills_dir = REPO_ROOT / ".agents" / "skills"
    rules = sorted(p.name for p in rules_dir.glob("*.md")) if rules_dir.is_dir() else []
    skills = (
        sorted(p.parent.name for p in skills_dir.glob("*/SKILL.md"))
        if skills_dir.is_dir()
        else []
    )
    agents_md = (REPO_ROOT / "AGENTS.md").is_file()
    ok = len(rules) == EXPECTED_RULE_COUNT and len(skills) == EXPECTED_SKILL_COUNT and agents_md
    return {
        "status": "PASS" if ok else "WARN",
        "rules_count": len(rules),
        "expected_rules_count": EXPECTED_RULE_COUNT,
        "skills_count": len(skills),
        "expected_skills_count": EXPECTED_SKILL_COUNT,
        "agents_md_exists": agents_md,
    }


def run_doctor(blender_path: str | None = None) -> dict[str, Any]:
    """Run all environment, schema, orchestrator, Blender, GPU/CUDA, and MANIFEST checks."""
    env = probe_environment(blender_path=blender_path)
    py_check = _check_python()
    schemas_check = _check_schemas()
    orch_check = _check_orchestrator()
    hrs_check = _check_hrs()
    agents_check = _check_agents_and_protected_files()

    packages = env.get("packages", {})
    missing_core = [pkg for pkg in REQUIRED_CORE_PACKAGES if not packages.get(pkg, False)]
    optional_status = {pkg: bool(packages.get(pkg, False)) for pkg in OPTIONAL_HRS_PACKAGES}

    blender_info = env.get("blender", {})
    blender_ok = bool(blender_info.get("available")) and list(blender_info.get("version", [0]))[0] >= 5

    manifest_info = env.get("legacy_manifest", {})
    manifest_ok = manifest_info.get("status") == "PASS" and manifest_info.get("checked_count") == 17

    torch_cuda = env.get("torch_cuda", {})
    cycles_gpu = blender_info.get("cycles_gpu", []) if blender_ok else []
    gpu_summary = {
        "torch_installed": bool(torch_cuda.get("installed", False)),
        "torch_version": torch_cuda.get("version"),
        "cuda_available": bool(torch_cuda.get("cuda_available", False)),
        "cuda_device": torch_cuda.get("device_name"),
        "blender_cycles_gpu_backends": cycles_gpu,
    }

    hard_failures: list[str] = []
    if py_check["status"] != "PASS":
        hard_failures.append("Python >= 3.11 check failed")
    if missing_core:
        hard_failures.append(f"Missing required core Python packages: {missing_core}")
    if not manifest_ok:
        hard_failures.append("blender-precision-control/MANIFEST.json 17/17 check failed")
    if not blender_ok:
        hard_failures.append("Blender 5.x executable not found or probe failed")
    if schemas_check["status"] != "PASS":
        hard_failures.append("game_character.schemas check failed")
    if orch_check["status"] == "FAIL":
        hard_failures.append("game_character.orchestrator import failed")

    warnings: list[str] = []
    if orch_check["status"] != "PASS":
        warnings.append(f"orchestrator status={orch_check['status']}")
    if hrs_check["status"] != "PASS":
        warnings.append(f"hrs status={hrs_check['status']}")
    if agents_check["status"] != "PASS":
        warnings.append("agents rules/skills count mismatch")
    if not gpu_summary["cuda_available"]:
        warnings.append("PyTorch CUDA not available (CPU fallback active)")

    overall_status = "FAIL" if hard_failures else ("WARN" if warnings else "PASS")

    return {
        "overall_status": overall_status,
        "repo_root": str(REPO_ROOT),
        "os": env.get("os"),
        "python": py_check,
        "packages": {
            "status": "PASS" if not missing_core else "FAIL",
            "missing_core": missing_core,
            "all": packages,
            "optional": optional_status,
        },
        "gpu_cuda": gpu_summary,
        "blender": blender_info,
        "blender_mcp_safe_mode": env.get("blender_mcp_safe_mode", ""),
        "legacy_manifest": manifest_info,
        "schemas": schemas_check,
        "orchestrator": orch_check,
        "hrs": hrs_check,
        "agents": agents_check,
        "hard_failures": hard_failures,
        "warnings": warnings,
    }


def _format_human_report(report: dict[str, Any]) -> str:
    py = report["python"]
    bl = report["blender"]
    mf = report["legacy_manifest"]
    gpu = report["gpu_cuda"]
    sc = report["schemas"]
    orch = report["orchestrator"]
    hrs = report["hrs"]
    ag = report["agents"]

    lines = [
        "=== Blender Master Ultimate Doctor ===",
        f"Overall Status : {report['overall_status']}",
        f"Repo Root      : {report['repo_root']}",
        f"OS             : {report['os']}",
        f"Python         : {py['status']} ({py['version']} @ {py['executable']})",
        f"Core Packages  : {report['packages']['status']} (missing={report['packages']['missing_core']})",
        f"GPU / CUDA     : torch_cuda={gpu['cuda_available']} ({gpu['cuda_device']}), "
        f"cycles_backends={[b.get('backend') for b in gpu['blender_cycles_gpu_backends']]}",
        f"Blender 5.x    : {'PASS' if bl.get('available') else 'FAIL'} "
        f"({bl.get('version_string', bl.get('error', 'N/A'))} @ {bl.get('executable', 'N/A')})",
        f"MANIFEST 17/17 : {mf.get('status')} ({mf.get('checked_count', 0)}/{mf.get('expected_count', 17)})",
        f"Schemas        : {sc.get('status')} ({sc.get('schema_count', 0)} schemas)",
        f"Orchestrator   : {orch.get('status')} (available={orch.get('available')})",
        f"HRS Pipeline   : {hrs.get('status')} (available={hrs.get('available')})",
        f".agents        : {ag.get('status')} (rules={ag.get('rules_count')}/{ag.get('expected_rules_count')}, "
        f"skills={ag.get('skills_count')}/{ag.get('expected_skills_count')}, AGENTS.md={ag.get('agents_md_exists')})",
    ]
    if report["warnings"]:
        lines.append(f"Warnings       : {report['warnings']}")
    if report["hard_failures"]:
        lines.append(f"Hard Failures  : {report['hard_failures']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Blender Master Ultimate environment diagnostic tool.")
    parser.add_argument("--json", action="store_true", help="Print diagnostic report as JSON.")
    parser.add_argument("--blender", default=None, help="Optional explicit path to blender.exe.")
    args = parser.parse_args(argv)

    report = run_doctor(blender_path=args.blender)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_format_human_report(report))
    return 0 if report["overall_status"] != "FAIL" else 1


if __name__ == "__main__":
    raise SystemExit(main())
