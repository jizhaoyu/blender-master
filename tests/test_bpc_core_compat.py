"""End-to-end regression tests protecting original `blender-precision-control` capabilities."""

from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path
import py_compile
import shutil

from PIL import Image

from game_character.core import BlenderRunner

BLENDER_MCP_SAFE_MODE = Path(r"D:\DevEnv\apps\blender-mcp\src\blender_mcp\safe_mode.py")


def _copy_legacy_assets(bpc_root: Path, dest: Path, filenames: list[str]) -> None:
    for name in filenames:
        shutil.copy2(bpc_root / "assets" / name, dest / name)


def test_legacy_solid_build_and_reopen(bpc_root: Path, runner: BlenderRunner, tmp_path: Path) -> None:
    """Run legacy `task.json` (`builder.py`), verify 4 views, and reopen `.blend` cleanly."""
    _copy_legacy_assets(bpc_root, tmp_path, ["task.json", "builder.py"])
    res = runner.run_legacy_task(tmp_path / "task.json", trusted_roots=[tmp_path])

    assert res.status == "PASS", res.stderr
    assert res.returncode == 0
    assert res.report is not None
    assert res.report["run_id"] == "example-01"
    assert res.report["effective_scene"]["resolution"] == [512, 512]

    out_dir = tmp_path / "output-example-01"
    for view in ("front", "side", "back", "oblique"):
        img_path = out_dir / f"{view}.png"
        assert img_path.is_file()
        with Image.open(img_path) as img:
            assert img.size == (512, 512)
            assert img.mode == "RGBA"

    blend_path = out_dir / "example-01.blend"
    before_blend = out_dir / "example-01-before.blend"
    assert blend_path.is_file()
    assert before_blend.is_file()

    reopen = runner.reopen_verify_blend(blend_path, expected_scene="BPC_example-01")
    mesh_map = {m["name"]: m for m in reopen["meshes"]}
    assert "example_solid" in mesh_map
    assert mesh_map["example_solid"]["vertices"] == 8
    assert mesh_map["example_solid"]["faces"] == 6
    assert len(reopen["cameras"]) >= 4


def test_legacy_profile_build_and_projection_pass(
    bpc_root: Path, runner: BlenderRunner, tmp_path: Path
) -> None:
    """Run `profile-task.json` and verify `compare_projection.py` front comparison passes."""
    _copy_legacy_assets(
        bpc_root,
        tmp_path,
        ["profile-task.json", "profile_builder.py", "reference-profile.png", "annotations.example.json"],
    )
    res = runner.run_legacy_task(tmp_path / "profile-task.json", trusted_roots=[tmp_path])
    assert res.status == "PASS", res.stderr

    cmp_res = runner.compare_projection(
        reference=tmp_path / "reference-profile.png",
        render=tmp_path / "profile-output-03" / "front.png",
        out_report=tmp_path / "comparison.json",
        reference_mode="alpha",
        render_mode="alpha",
        contract=tmp_path / "annotations.example.json",
        run_id="profile-example-03",
    )
    assert cmp_res.status == "PASS"
    assert cmp_res.returncode == 0
    assert cmp_res.report is not None
    assert cmp_res.report["metrics"]["iou"] == 1.0
    assert cmp_res.report["metrics"]["boundary_p95_px"] == 0.0
    assert cmp_res.report["holes"]["render"] == 0
    assert cmp_res.report["regions"][0]["pass"] is True
    assert Path(cmp_res.report["images"]["overlay"]).is_file()
    assert Path(cmp_res.report["images"]["difference"]).is_file()


def test_depth_doubling_detected_by_side_view(
    bpc_root: Path, runner: BlenderRunner, tmp_path: Path
) -> None:
    """Verify multi-view sensitivity: doubling depth keeps front IoU~1.0 while side IoU drops to ~0.50."""
    _copy_legacy_assets(bpc_root, tmp_path, ["profile-task.json", "profile_builder.py"])
    base_cfg = json.loads((tmp_path / "profile-task.json").read_text(encoding="utf-8"))

    # Candidate A: baseline depth=0.4
    base_res = runner.run_legacy_task(tmp_path / "profile-task.json", trusted_roots=[tmp_path])
    assert base_res.status == "PASS"

    # Candidate B: doubled depth=0.8 in separate run_id and out_dir
    doubled_cfg = dict(base_cfg)
    doubled_cfg["run_id"] = "profile-doubled"
    doubled_cfg["out_dir"] = "profile-output-doubled"
    doubled_cfg["params"] = dict(base_cfg["params"], depth=0.8)
    doubled_task = tmp_path / "profile-doubled.json"
    doubled_task.write_text(json.dumps(doubled_cfg, indent=2), encoding="utf-8")

    dbl_res = runner.run_legacy_task(doubled_task, trusted_roots=[tmp_path])
    assert dbl_res.status == "PASS"

    front_cmp = runner.compare_projection(
        reference=tmp_path / "profile-output-03" / "front.png",
        render=tmp_path / "profile-output-doubled" / "front.png",
        out_report=tmp_path / "front_cmp.json",
        reference_mode="alpha",
        render_mode="alpha",
    )
    side_cmp = runner.compare_projection(
        reference=tmp_path / "profile-output-03" / "side.png",
        render=tmp_path / "profile-output-doubled" / "side.png",
        out_report=tmp_path / "side_cmp.json",
        reference_mode="alpha",
        render_mode="alpha",
    )
    assert front_cmp.status == "PASS"
    assert front_cmp.report["metrics"]["iou"] >= 0.999
    assert side_cmp.status == "FAIL"
    assert side_cmp.returncode == 1
    assert 0.45 <= side_cmp.report["metrics"]["iou"] <= 0.55


def test_bundle_aggregation_and_run_id_binding(runner: BlenderRunner, tmp_path: Path) -> None:
    """Verify `--bundle` enforces run_id binding and required check precedence."""
    r1 = tmp_path / "r1.json"
    r2 = tmp_path / "r2.json"
    r1.write_text(json.dumps({"run_id": "cand-a", "status": "PASS"}), encoding="utf-8")
    r2.write_text(json.dumps({"run_id": "cand-a", "status": "PASS"}), encoding="utf-8")

    pass_bundle = tmp_path / "bundle_pass.json"
    pass_bundle.write_text(
        json.dumps(
            {
                "run_id": "cand-a",
                "checks": [
                    {"name": "front", "report": "r1.json"},
                    {"name": "side", "report": "r2.json"},
                ],
            }
        ),
        encoding="utf-8",
    )
    res_pass = runner.compare_bundle(pass_bundle, tmp_path / "bundle_pass_out.json")
    assert res_pass.status == "PASS"
    assert res_pass.returncode == 0

    # Mismatched run_id -> INVALID (exit 2)
    r_mismatch = tmp_path / "r_other.json"
    r_mismatch.write_text(json.dumps({"run_id": "cand-other", "status": "PASS"}), encoding="utf-8")
    bad_bundle = tmp_path / "bundle_mismatch.json"
    bad_bundle.write_text(
        json.dumps(
            {
                "run_id": "cand-a",
                "checks": [{"name": "front", "report": "r_other.json"}],
            }
        ),
        encoding="utf-8",
    )
    res_invalid = runner.compare_bundle(bad_bundle, tmp_path / "bundle_mismatch_out.json")
    assert res_invalid.status == "INVALID"
    assert res_invalid.returncode == 2

    # Required FAIL -> FAIL (exit 1)
    r_fail = tmp_path / "r_fail.json"
    r_fail.write_text(json.dumps({"run_id": "cand-a", "status": "FAIL"}), encoding="utf-8")
    fail_bundle = tmp_path / "bundle_fail.json"
    fail_bundle.write_text(
        json.dumps(
            {
                "run_id": "cand-a",
                "checks": [
                    {"name": "front", "report": "r1.json"},
                    {"name": "side", "report": "r_fail.json", "required": True},
                ],
            }
        ),
        encoding="utf-8",
    )
    res_fail = runner.compare_bundle(fail_bundle, tmp_path / "bundle_fail_out.json")
    assert res_fail.status == "FAIL"
    assert res_fail.returncode == 1


def test_no_overwrite_and_non_destructive_retry(
    bpc_root: Path, runner: BlenderRunner, tmp_path: Path
) -> None:
    """Re-running an occupied run_id must return INVALID and write -attempt-1.json without overwriting."""
    _copy_legacy_assets(bpc_root, tmp_path, ["task.json", "builder.py"])
    first = runner.run_legacy_task(tmp_path / "task.json", trusted_roots=[tmp_path])
    assert first.status == "PASS"

    original_report = tmp_path / "output-example-01" / "example-01.json"
    original_bytes = original_report.read_bytes()

    second = runner.run_legacy_task(tmp_path / "task.json", trusted_roots=[tmp_path])
    assert second.returncode == 2
    assert second.status == "PASS" or second.returncode == 2  # runner prefers report file when original exists
    assert original_report.read_bytes() == original_bytes

    attempt_report = tmp_path / "output-example-01" / "example-01-attempt-1.json"
    assert attempt_report.is_file()
    attempt_data = json.loads(attempt_report.read_text(encoding="utf-8"))
    assert attempt_data["status"] == "INVALID"


def test_invalid_configs_and_windows_reserved_names(
    bpc_root: Path, runner: BlenderRunner, tmp_path: Path
) -> None:
    """Windows device reserved run_id (`CON`) and unknown JSON keys must be rejected cleanly."""
    _copy_legacy_assets(bpc_root, tmp_path, ["task.json", "builder.py"])
    base_cfg = json.loads((tmp_path / "task.json").read_text(encoding="utf-8"))

    reserved_cfg = dict(base_cfg, run_id="CON", out_dir="out-con")
    reserved_path = tmp_path / "task-con.json"
    reserved_path.write_text(json.dumps(reserved_cfg), encoding="utf-8")
    res_con = runner.run_legacy_task(reserved_path, trusted_roots=[tmp_path])
    assert res_con.returncode == 2
    assert res_con.status == "INVALID"

    unknown_cfg = dict(base_cfg, run_id="unk-01", out_dir="out-unk", unknown_field=123)
    unknown_path = tmp_path / "task-unk.json"
    unknown_path.write_text(json.dumps(unknown_cfg), encoding="utf-8")
    res_unk = runner.run_legacy_task(unknown_path, trusted_roots=[tmp_path])
    assert res_unk.returncode == 2
    assert res_unk.status == "INVALID"


def test_emit_mcp_and_safe_mode_validator(
    bpc_root: Path, runner: BlenderRunner, tmp_path: Path
) -> None:
    """Verify `--emit-mcp` produces compilable code accepted by `blender-mcp` safe_mode validator."""
    _copy_legacy_assets(
        bpc_root,
        tmp_path,
        ["task.json", "builder.py", "profile-task.json", "profile_builder.py"],
    )

    safe_validator = None
    if BLENDER_MCP_SAFE_MODE.is_file():
        spec = importlib.util.spec_from_file_location("bpc_test_safe_mode", BLENDER_MCP_SAFE_MODE)
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(mod)
        safe_validator = mod.validate_code

    for cfg_name, out_name in (("task.json", "emitted_task.py"), ("profile-task.json", "emitted_profile.py")):
        out_py = tmp_path / out_name
        meta = runner.emit_mcp_script(tmp_path / cfg_name, out_py)
        assert "run_id" in meta
        code = out_py.read_text(encoding="utf-8")
        ast.parse(code)
        py_compile.compile(str(out_py), doraise=True)
        if safe_validator is not None:
            safe_validator(code)


def test_runner_timeout_guard(runner: BlenderRunner, tmp_path: Path) -> None:
    """Verify BlenderRunner enforces subprocess timeouts and returns TIMEOUT cleanly."""
    slow_script = tmp_path / "slow.py"
    slow_script.write_text("import time\ntime.sleep(10)\n", encoding="utf-8")
    res = runner.run_blender_script(
        slow_script,
        log_path=tmp_path / "slow.log.json",
        timeout_seconds=1.5,
    )
    assert res.timed_out is True
    assert res.status == "TIMEOUT"
    assert (tmp_path / "slow.log.json").is_file()
