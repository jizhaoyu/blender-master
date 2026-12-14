"""Tests for legacy MANIFEST integrity, protected user files, and local environment probing."""

from __future__ import annotations

from pathlib import Path

from game_character.core import discover_blender, probe_environment, verify_manifest


def test_legacy_manifest_integrity(bpc_root: Path) -> None:
    """Verify all 17 legacy files in `blender-precision-control` match MANIFEST.json hashes."""
    report = verify_manifest(bpc_root)
    assert report["status"] == "PASS"
    assert report["checked_count"] == 17
    assert report["expected_count"] == 17
    assert report["mismatches"] == []
    assert report["missing"] == []


def test_agents_md_preserved(repo_root: Path) -> None:
    """Ensure the user's pre-existing untracked AGENTS.md remains intact."""
    agents_md = repo_root / "AGENTS.md"
    assert agents_md.is_file()
    assert agents_md.stat().st_size > 100


def test_discover_blender_and_probe() -> None:
    """Ensure Blender 5.x is discovered and environment capabilities are probed accurately."""
    exe = discover_blender()
    assert exe.is_file()

    env = probe_environment(exe)
    assert env["legacy_manifest"]["status"] == "PASS"
    assert env["packages"]["PIL"] is True
    assert env["packages"]["numpy"] is True
    assert env["packages"]["cv2"] is True

    blender = env["blender"]
    assert blender["available"] is True
    assert blender["version"][0] >= 5
    assert blender["ops"]["fbx_export"] is True
    assert blender["ops"]["gltf_export"] is True
    assert blender["ops"]["usd_export"] is True
    assert blender["cloth_modifier"] is True
    assert len(blender["cycles_gpu"]) >= 1
