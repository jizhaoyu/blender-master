"""Tests for security guards, builder AST inspection, and checkpoint ledger recovery."""

from __future__ import annotations

from pathlib import Path

import pytest

from game_character.core import (
    CheckpointLedger,
    inspect_builder_script,
    validate_safe_path,
)


def test_validate_safe_path_blocks_traversal(tmp_path: Path) -> None:
    """Ensure paths escaping the allowed root are rejected."""
    inside = tmp_path / "sub" / "file.json"
    assert validate_safe_path(inside, tmp_path) == inside.resolve()

    escaped = tmp_path / ".." / "outside.json"
    with pytest.raises(ValueError):
        validate_safe_path(escaped, tmp_path)


def test_inspect_builder_accepts_legacy_builders(bpc_root: Path) -> None:
    """Both legacy demo builders must pass both standard and strict MCP AST inspection."""
    for rel in ("assets/builder.py", "assets/profile_builder.py"):
        report = inspect_builder_script(
            bpc_root / rel,
            trusted_roots=[bpc_root],
            strict_mcp_safe=True,
        )
        assert report["safe"] is True, report["violations"]
        assert report["violations"] == []
        assert len(report["sha256"]) == 64


def test_inspect_builder_rejects_unsafe_scripts(tmp_path: Path) -> None:
    """Dangerous imports, calls, dunder access, or missing build() must fail inspection."""
    bad_import = tmp_path / "bad_import.py"
    bad_import.write_text(
        "import subprocess\ndef build(scene, collection, params):\n    return {}\n",
        encoding="utf-8",
    )
    rep1 = inspect_builder_script(bad_import, trusted_roots=[tmp_path])
    assert rep1["safe"] is False
    assert any("subprocess" in msg for msg in rep1["violations"])

    bad_call = tmp_path / "bad_call.py"
    bad_call.write_text(
        "def build(scene, collection, params):\n    eval('1+1')\n    return {}\n",
        encoding="utf-8",
    )
    rep2 = inspect_builder_script(bad_call, trusted_roots=[tmp_path])
    assert rep2["safe"] is False
    assert any("eval()" in msg for msg in rep2["violations"])

    no_build = tmp_path / "no_build.py"
    no_build.write_text("def helper():\n    return 1\n", encoding="utf-8")
    rep3 = inspect_builder_script(no_build, trusted_roots=[tmp_path])
    assert rep3["safe"] is False
    assert any("build(scene, collection, params)" in msg for msg in rep3["violations"])

    untrusted = inspect_builder_script(bad_import, trusted_roots=[tmp_path / "other"])
    assert untrusted["safe"] is False
    assert any("outside trusted roots" in msg for msg in untrusted["violations"])


def test_checkpoint_ledger_progression_stop_and_restore(tmp_path: Path) -> None:
    """Verify stop rules, rejection of failing high-metric runs, and non-destructive restore."""
    ledger = CheckpointLedger(tmp_path / "work", max_corrections=8, max_no_improvement=2)

    def _artifact(name: str) -> tuple[Path, Path]:
        blend = tmp_path / "work" / f"{name}.blend"
        report = tmp_path / "work" / f"{name}.json"
        blend.write_text(f"blend:{name}", encoding="utf-8")
        report.write_text(f'{{"run_id":"{name}"}}', encoding="utf-8")
        return blend, report

    b1, r1 = _artifact("cand-01")
    e1 = ledger.record_candidate(
        run_id="cand-01",
        parent_run_id=None,
        params={"depth": 0.4},
        status="PASS",
        primary_metric=0.95,
        all_required_passed=True,
        blend_path=b1,
        report_path=r1,
    )
    assert e1["accepted_as_best"] is True
    assert ledger.state["best_run_id"] == "cand-01"
    assert ledger.state["should_stop"] is False

    b2, r2 = _artifact("cand-02")
    e2 = ledger.record_candidate(
        run_id="cand-02",
        parent_run_id="cand-01",
        params={"depth": 0.42},
        status="PASS",
        primary_metric=0.98,
        all_required_passed=True,
        blend_path=b2,
        report_path=r2,
    )
    assert e2["accepted_as_best"] is True
    assert ledger.state["best_run_id"] == "cand-02"
    assert ledger.state["consecutive_no_improvement"] == 0

    # Higher front score but failed required side gate -> must NOT become best
    b3, r3 = _artifact("cand-03")
    e3 = ledger.record_candidate(
        run_id="cand-03",
        parent_run_id="cand-02",
        params={"depth": 0.8},
        status="FAIL",
        primary_metric=0.999,
        all_required_passed=False,
        blend_path=b3,
        report_path=r3,
    )
    assert e3["accepted_as_best"] is False
    assert ledger.state["best_run_id"] == "cand-02"
    assert ledger.state["consecutive_no_improvement"] == 1
    assert ledger.state["should_stop"] is False

    # Second consecutive non-improvement triggers stop rule
    b4, r4 = _artifact("cand-04")
    e4 = ledger.record_candidate(
        run_id="cand-04",
        parent_run_id="cand-02",
        params={"depth": 0.41},
        status="PASS",
        primary_metric=0.97,
        all_required_passed=True,
        blend_path=b4,
        report_path=r4,
    )
    assert e4["accepted_as_best"] is False
    assert ledger.state["best_run_id"] == "cand-02"
    assert ledger.state["consecutive_no_improvement"] == 2
    assert ledger.state["should_stop"] is True

    restored_dir = tmp_path / "work" / "restored-best"
    restored = ledger.restore_best(restored_dir)
    assert restored["restored_run_id"] == "cand-02"
    assert Path(restored["blend"]).read_text(encoding="utf-8") == "blend:cand-02"
    assert Path(restored["report"]).is_file()

    # Refuses to overwrite existing restored files
    with pytest.raises(FileExistsError):
        ledger.restore_best(restored_dir)
