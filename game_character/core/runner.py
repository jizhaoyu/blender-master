"""Isolated Blender subprocess runner, projection bridge, blend verification, and checkpoint ledger."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any, Sequence

from .environment import LEGACY_SKILL_ROOT, discover_blender
from .security import assert_builder_safe, validate_safe_path

_REOPEN_VERIFY_EXPR = """
import bpy, json
meshes = []
for obj in bpy.data.objects:
    if obj.type == 'MESH':
        meshes.append({
            'name': obj.name,
            'vertices': len(obj.data.vertices),
            'faces': len(obj.data.polygons),
        })
payload = {
    'scenes': [s.name for s in bpy.data.scenes],
    'objects': [o.name for o in bpy.data.objects],
    'cameras': [o.name for o in bpy.data.objects if o.type == 'CAMERA'],
    'meshes': meshes,
}
print('BMC_REOPEN_JSON=' + json.dumps(payload, ensure_ascii=True))
""".strip()


@dataclass
class TaskRunResult:
    """Structured result from executing a Blender or projection subprocess."""

    status: str
    run_id: str | None
    returncode: int
    report_path: Path | None
    report: dict[str, Any] | None
    stdout: str
    stderr: str
    duration_seconds: float
    timed_out: bool
    command: list[str]


def _next_non_destructive_path(path: Path) -> Path:
    """Return `path` if unused, otherwise `stem-attempt-N.suffix` without overwriting."""
    if not path.exists():
        return path
    index = 1
    while True:
        candidate = path.with_name(f"{path.stem}-attempt-{index}{path.suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Write UTF-8 JSON atomically via a temporary sibling file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _read_json_if_exists(path: Path) -> dict[str, Any] | None:
    """Read UTF-8 JSON if `path` exists, returning None on absence."""
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8-sig"))


class BlenderRunner:
    """Subprocess wrapper preserving legacy `blender-precision-control` execution semantics."""

    def __init__(
        self,
        blender_exe: str | Path | None = None,
        skill_root: Path | None = None,
        python_exe: str | Path | None = None,
    ) -> None:
        self.blender_exe: Path = discover_blender(blender_exe)
        self.skill_root: Path = (skill_root or LEGACY_SKILL_ROOT).resolve()
        self.python_exe: Path = Path(python_exe or sys.executable).resolve()
        self.blender_task_py: Path = self.skill_root / "scripts" / "blender_task.py"
        self.compare_projection_py: Path = self.skill_root / "scripts" / "compare_projection.py"
        if not self.blender_task_py.is_file():
            raise FileNotFoundError(f"Missing legacy blender_task.py at {self.blender_task_py}")
        if not self.compare_projection_py.is_file():
            raise FileNotFoundError(f"Missing legacy compare_projection.py at {self.compare_projection_py}")

    def run_legacy_task(
        self,
        config_path: Path,
        *,
        source_blend: Path | None = None,
        timeout_seconds: float = 180.0,
        validate_builder: bool = True,
        trusted_roots: Sequence[Path] | None = None,
    ) -> TaskRunResult:
        """Execute a legacy `blender_task.py` JSON config inside an isolated Blender subprocess."""
        cfg_path = config_path.resolve()
        config = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        run_id = config.get("run_id")
        out_dir = (cfg_path.parent / config.get("out_dir", "output")).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        expected_report = out_dir / f"{run_id}.json" if isinstance(run_id, str) and run_id else None

        if validate_builder and "builder" in config:
            builder_path = (cfg_path.parent / config["builder"]).resolve()
            assert_builder_safe(builder_path, trusted_roots=trusted_roots)

        cmd: list[str] = [str(self.blender_exe), "--background", "--disable-autoexec"]
        if source_blend is None:
            cmd.append("--factory-startup")
        else:
            cmd.append(str(source_blend.resolve()))
        cmd.extend(
            [
                "--python-exit-code",
                "1",
                "--python",
                str(self.blender_task_py),
                "--",
                "--config",
                str(cfg_path),
            ]
        )

        return self._run_subprocess_with_log(
            cmd=cmd,
            run_id=str(run_id) if run_id is not None else None,
            report_path=expected_report,
            log_path=out_dir / f"runner-{run_id or 'task'}.log.json",
            timeout_seconds=timeout_seconds,
        )

    def run_blender_script(
        self,
        script_path: Path,
        *,
        script_args: Sequence[str] = (),
        source_blend: Path | None = None,
        log_path: Path | None = None,
        timeout_seconds: float = 120.0,
    ) -> TaskRunResult:
        """Run an arbitrary trusted Python script inside headless Blender with `--disable-autoexec`."""
        cmd: list[str] = [str(self.blender_exe), "--background", "--disable-autoexec"]
        if source_blend is None:
            cmd.append("--factory-startup")
        else:
            cmd.append(str(source_blend.resolve()))
        cmd.extend(["--python-exit-code", "1", "--python", str(script_path.resolve())])
        if script_args:
            cmd.append("--")
            cmd.extend(script_args)
        return self._run_subprocess_with_log(
            cmd=cmd,
            run_id=None,
            report_path=None,
            log_path=log_path,
            timeout_seconds=timeout_seconds,
        )

    def _run_subprocess_with_log(
        self,
        *,
        cmd: list[str],
        run_id: str | None,
        report_path: Path | None,
        log_path: Path | None,
        timeout_seconds: float,
    ) -> TaskRunResult:
        start = time.monotonic()
        timed_out = False
        stdout = ""
        stderr = ""
        returncode = -1
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
                check=False,
            )
            returncode = proc.returncode
            stdout = proc.stdout
            stderr = proc.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")

        duration = round(time.monotonic() - start, 3)
        report = _read_json_if_exists(report_path) if report_path else None
        if timed_out:
            status = "TIMEOUT"
        elif report and isinstance(report.get("status"), str):
            status = report["status"]
        elif returncode == 0:
            status = "PASS"
        else:
            status = "INVALID"

        if log_path is not None:
            actual_log = _next_non_destructive_path(log_path)
            _write_json_atomic(
                actual_log,
                {
                    "run_id": run_id,
                    "status": status,
                    "returncode": returncode,
                    "timed_out": timed_out,
                    "duration_seconds": duration,
                    "command": cmd,
                    "stdout_tail": stdout[-4000:],
                    "stderr_tail": stderr[-4000:],
                },
            )

        return TaskRunResult(
            status=status,
            run_id=run_id,
            returncode=returncode,
            report_path=report_path,
            report=report,
            stdout=stdout,
            stderr=stderr,
            duration_seconds=duration,
            timed_out=timed_out,
            command=cmd,
        )

    def emit_mcp_script(
        self,
        config_path: Path,
        out_script: Path,
        *,
        timeout_seconds: float = 30.0,
    ) -> dict[str, Any]:
        """Generate an MCP-safe standalone script via legacy `blender_task.py --emit-mcp`."""
        out_script.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(self.python_exe),
            str(self.blender_task_py),
            "--config",
            str(config_path.resolve()),
            "--emit-mcp",
            str(out_script.resolve()),
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=True,
        )
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def compare_projection(
        self,
        reference: Path,
        render: Path,
        out_report: Path,
        *,
        reference_mode: str = "luminance",
        render_mode: str = "luminance",
        contract: Path | None = None,
        run_id: str | None = None,
        timeout_seconds: float = 60.0,
    ) -> TaskRunResult:
        """Invoke legacy `compare_projection.py` in native resolution comparison mode."""
        cmd = [
            str(self.python_exe),
            str(self.compare_projection_py),
            "--reference",
            str(reference.resolve()),
            "--render",
            str(render.resolve()),
            "--reference-mode",
            reference_mode,
            "--render-mode",
            render_mode,
            "--out",
            str(out_report.resolve()),
        ]
        if contract is not None:
            cmd.extend(["--contract", str(contract.resolve())])
        if run_id is not None:
            cmd.extend(["--run-id", run_id])

        return self._run_subprocess_with_log(
            cmd=cmd,
            run_id=run_id,
            report_path=out_report.resolve(),
            log_path=None,
            timeout_seconds=timeout_seconds,
        )

    def compare_bundle(
        self,
        bundle_manifest: Path,
        out_report: Path,
        *,
        timeout_seconds: float = 60.0,
    ) -> TaskRunResult:
        """Invoke legacy `compare_projection.py --bundle` to aggregate multi-view reports."""
        cmd = [
            str(self.python_exe),
            str(self.compare_projection_py),
            "--bundle",
            str(bundle_manifest.resolve()),
            "--out",
            str(out_report.resolve()),
        ]
        return self._run_subprocess_with_log(
            cmd=cmd,
            run_id=None,
            report_path=out_report.resolve(),
            log_path=None,
            timeout_seconds=timeout_seconds,
        )

    def reopen_verify_blend(
        self,
        blend_path: Path,
        *,
        expected_scene: str | None = None,
        timeout_seconds: float = 60.0,
    ) -> dict[str, Any]:
        """Reopen a saved .blend in a fresh headless Blender instance and verify structure."""
        resolved = blend_path.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f".blend file not found: {resolved}")
        cmd = [
            str(self.blender_exe),
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            str(resolved),
            "--python-exit-code",
            "1",
            "--python-expr",
            _REOPEN_VERIFY_EXPR,
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Failed to reopen {resolved}: {proc.stderr.strip() or proc.stdout.strip()}"
            )
        for line in proc.stdout.splitlines():
            if line.startswith("BMC_REOPEN_JSON="):
                data = json.loads(line.split("BMC_REOPEN_JSON=", 1)[1])
                if expected_scene and expected_scene not in data.get("scenes", []):
                    raise ValueError(
                        f"Expected scene {expected_scene!r} missing from reopened .blend; found {data.get('scenes')}"
                    )
                return data
        raise RuntimeError(f"Reopen check on {resolved} produced no BMC_REOPEN_JSON output")


class CheckpointLedger:
    """Candidate iteration ledger enforcing stop rules and non-destructive best-checkpoint restore."""

    def __init__(
        self,
        workspace_dir: Path,
        *,
        max_corrections: int = 8,
        max_no_improvement: int = 2,
        higher_is_better: bool = True,
    ) -> None:
        self.workspace_dir: Path = workspace_dir.resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path: Path = self.workspace_dir / "ledger.json"
        self.max_corrections = max_corrections
        self.max_no_improvement = max_no_improvement
        self.higher_is_better = higher_is_better
        if self.ledger_path.is_file():
            self.state: dict[str, Any] = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        else:
            self.state = {
                "max_corrections": max_corrections,
                "max_no_improvement": max_no_improvement,
                "higher_is_better": higher_is_better,
                "best_run_id": None,
                "best_metric": None,
                "consecutive_no_improvement": 0,
                "should_stop": False,
                "stop_reason": None,
                "candidates": [],
            }
            self._save()

    def _save(self) -> None:
        _write_json_atomic(self.ledger_path, self.state)

    def _is_better(self, candidate: float, current_best: float | None) -> bool:
        if current_best is None:
            return True
        return candidate > current_best if self.higher_is_better else candidate < current_best

    def record_candidate(
        self,
        *,
        run_id: str,
        parent_run_id: str | None,
        params: dict[str, Any],
        status: str,
        primary_metric: float | None,
        all_required_passed: bool,
        blend_path: Path,
        report_path: Path,
        notes: str = "",
    ) -> dict[str, Any]:
        """Record a candidate run, update best checkpoint only if all gates pass, and update stop state."""
        existing_ids = {row["run_id"] for row in self.state["candidates"]}
        if run_id in existing_ids:
            raise ValueError(f"Duplicate run_id in checkpoint ledger: {run_id}")

        accepted = False
        reason = "Failed required gates"
        if all_required_passed and status == "PASS" and primary_metric is not None:
            if self._is_better(primary_metric, self.state["best_metric"]):
                accepted = True
                reason = "All required gates passed and primary metric improved"
                self.state["best_run_id"] = run_id
                self.state["best_metric"] = primary_metric
                self.state["consecutive_no_improvement"] = 0
            else:
                reason = "All required gates passed but did not beat current best metric"
                self.state["consecutive_no_improvement"] += 1
        else:
            self.state["consecutive_no_improvement"] += 1

        entry = {
            "run_id": run_id,
            "parent_run_id": parent_run_id,
            "params": params,
            "status": status,
            "primary_metric": primary_metric,
            "all_required_passed": all_required_passed,
            "accepted_as_best": accepted,
            "reason": reason,
            "blend_path": str(blend_path.resolve()),
            "report_path": str(report_path.resolve()),
            "notes": notes,
        }
        self.state["candidates"].append(entry)

        if self.state["consecutive_no_improvement"] >= self.max_no_improvement:
            self.state["should_stop"] = True
            self.state["stop_reason"] = f"Reached {self.max_no_improvement} consecutive non-improving candidates"
        elif len(self.state["candidates"]) >= self.max_corrections:
            self.state["should_stop"] = True
            self.state["stop_reason"] = f"Reached max correction budget ({self.max_corrections})"

        self._save()
        return entry

    def get_best_candidate(self) -> dict[str, Any] | None:
        """Return the ledger entry for the best passing candidate, or None."""
        best_id = self.state.get("best_run_id")
        if not best_id:
            return None
        for entry in self.state["candidates"]:
            if entry["run_id"] == best_id:
                return entry
        return None

    def restore_best(self, destination_dir: Path) -> dict[str, Any]:
        """Copy the best candidate's .blend and report into a fresh directory without overwriting."""
        best = self.get_best_candidate()
        if best is None:
            raise RuntimeError("No accepted passing candidate exists in ledger")
        dest = validate_safe_path(destination_dir, self.workspace_dir) if destination_dir.resolve().is_relative_to(self.workspace_dir) else destination_dir.resolve()
        dest.mkdir(parents=True, exist_ok=True)

        src_blend = Path(best["blend_path"])
        src_report = Path(best["report_path"])
        dst_blend = dest / src_blend.name
        dst_report = dest / src_report.name
        for dst in (dst_blend, dst_report):
            if dst.exists():
                raise FileExistsError(f"Refusing to overwrite existing restored file: {dst}")

        shutil.copy2(src_blend, dst_blend)
        shutil.copy2(src_report, dst_report)
        return {
            "restored_run_id": best["run_id"],
            "blend": str(dst_blend),
            "report": str(dst_report),
            "primary_metric": best["primary_metric"],
        }
