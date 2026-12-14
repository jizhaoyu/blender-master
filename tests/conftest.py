"""Shared pytest fixtures for Blender Master Ultimate Phase 1 regression suite."""

from __future__ import annotations

from pathlib import Path

import pytest

from game_character.core import LEGACY_SKILL_ROOT, REPO_ROOT, BlenderRunner, discover_blender


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Return the repository root path."""
    return REPO_ROOT


@pytest.fixture(scope="session")
def bpc_root() -> Path:
    """Return the protected legacy `blender-precision-control` skill root."""
    return LEGACY_SKILL_ROOT


@pytest.fixture(scope="session")
def blender_exe() -> Path:
    """Locate the local Blender executable."""
    return discover_blender()


@pytest.fixture(scope="session")
def runner(blender_exe: Path) -> BlenderRunner:
    """Instantiate a shared BlenderRunner bound to the discovered Blender executable."""
    return BlenderRunner(blender_exe=blender_exe)
