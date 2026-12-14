"""Tests for environment doctor, Windows installer (-CheckOnly), docs, and markdown links."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_DOCS: tuple[str, ...] = (
    "README.md",
    "docs/PROJECT_AUDIT.md",
    "docs/MODEL_LICENSE_AUDIT.md",
    "docs/ARCHITECTURE.md",
    "docs/INSTALLATION_WINDOWS.md",
    "docs/GAME_CHARACTER_WORKFLOW.md",
    "docs/HUMAN_RECONSTRUCTION.md",
    "docs/ANIMATION_GUIDE.md",
    "docs/PHYSICS_GUIDE.md",
    "docs/EXPORT_GUIDE.md",
    "docs/CHANGELOG.md",
    "docs/TEST_REPORT.md",
    "docs/reports/PHASE_0_AUDIT_REPORT.md",
    "docs/reports/PHASE_1_COMPATIBILITY_REPORT.md",
    "docs/reports/PHASE_2_SKILLS_REPORT.md",
    "docs/reports/PHASE_3_DESIGN_REPORT.md",
    "docs/reports/PHASE_4_HRS_REPORT.md",
    "docs/reports/PHASE_5_MODELING_REPORT.md",
    "docs/reports/PHASE_6_OPTIMIZATION_REPORT.md",
    "docs/reports/PHASE_7_ANIMATION_REPORT.md",
    "docs/reports/PHASE_8_PHYSICS_REPORT.md",
    "docs/reports/PHASE_9_EXPORT_REPORT.md",
    "docs/reports/PHASE_10_ACCEPTANCE_REPORT.md",
)

_FENCE_RE = re.compile(r"```.*?```", flags=re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def _extract_relative_links(md_path: Path) -> list[str]:
    text = md_path.read_text(encoding="utf-8-sig")
    cleaned = _FENCE_RE.sub("", text)
    cleaned = _INLINE_CODE_RE.sub("", cleaned)
    links: list[str] = []
    for match in _MD_LINK_RE.finditer(cleaned):
        raw = match.group(1).strip().strip("<>")
        if not raw:
            continue
        target = raw.split()[0]
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        rel = target.split("#", 1)[0].split("?", 1)[0]
        if rel:
            links.append(rel)
    return links


def test_doctor_cli_json() -> None:
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "doctor.py"), "--json"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"doctor.py failed:\n{proc.stdout}\n{proc.stderr}"
    payload = json.loads(proc.stdout)
    assert payload["overall_status"] in {"PASS", "WARN"}
    assert payload["python"]["status"] == "PASS"
    assert payload["packages"]["status"] == "PASS"
    assert payload["legacy_manifest"]["status"] == "PASS"
    assert payload["legacy_manifest"]["checked_count"] == 17
    assert payload["blender"]["available"] is True
    assert payload["schemas"]["status"] == "PASS"
    assert payload["schemas"]["schema_count"] == 5
    assert payload["orchestrator"]["status"] == "PASS"
    assert payload["orchestrator"]["available"] is True
    assert payload["agents"]["rules_count"] == 8
    assert payload["agents"]["skills_count"] == 11


def test_install_windows_check_only() -> None:
    ps_script = REPO_ROOT / "scripts" / "install_windows.ps1"
    assert ps_script.is_file()

    proc_text = subprocess.run(
        [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ps_script),
            "-CheckOnly",
            "-PythonExe",
            sys.executable,
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert proc_text.returncode == 0, f"install_windows.ps1 -CheckOnly failed:\n{proc_text.stdout}\n{proc_text.stderr}"
    assert "CheckOnly" in proc_text.stdout
    assert "MANIFEST 17/17 : PASS" in proc_text.stdout

    proc_json = subprocess.run(
        [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ps_script),
            "-CheckOnly",
            "-Json",
            "-PythonExe",
            sys.executable,
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert proc_json.returncode == 0, f"install_windows.ps1 -CheckOnly -Json failed:\n{proc_json.stdout}\n{proc_json.stderr}"
    payload = json.loads(proc_json.stdout)
    assert payload["overall_status"] == "PASS"
    assert payload["legacy_manifest"]["checked_count"] == 17


def test_required_docs_and_phase_reports_exist() -> None:
    missing: list[str] = []
    empty: list[str] = []
    for rel_path in REQUIRED_DOCS:
        p = REPO_ROOT / rel_path
        if not p.is_file():
            missing.append(rel_path)
        elif not p.read_text(encoding="utf-8-sig").strip():
            empty.append(rel_path)
    assert not missing, f"Missing required documentation files: {missing}"
    assert not empty, f"Empty documentation files: {empty}"


def test_no_broken_relative_markdown_links() -> None:
    md_files = [REPO_ROOT / "README.md", *(REPO_ROOT / "docs").rglob("*.md")]
    broken: list[str] = []
    for md_file in md_files:
        for rel in _extract_relative_links(md_file):
            resolved = (md_file.parent / rel).resolve()
            if not resolved.exists():
                broken.append(f"{md_file.relative_to(REPO_ROOT)} -> {rel}")
    assert not broken, f"Broken relative markdown links found:\n" + "\n".join(broken)


def test_docs_preserve_key_boundaries() -> None:
    workflow_doc = (REPO_ROOT / "docs" / "GAME_CHARACTER_WORKFLOW.md").read_text(encoding="utf-8")
    hrs_doc = (REPO_ROOT / "docs" / "HUMAN_RECONSTRUCTION.md").read_text(encoding="utf-8")
    physics_doc = (REPO_ROOT / "docs" / "PHYSICS_GUIDE.md").read_text(encoding="utf-8")
    export_doc = (REPO_ROOT / "docs" / "EXPORT_GUIDE.md").read_text(encoding="utf-8")
    test_report = (REPO_ROOT / "docs" / "TEST_REPORT.md").read_text(encoding="utf-8")

    assert "CONCEPT_REFERENCE" in workflow_doc and "PHOTO_REFERENCE" in workflow_doc
    assert "CONCEPT_REFERENCE" in hrs_doc and "PHOTO_REFERENCE" in hrs_doc
    assert "BLENDER_OFFLINE" in physics_doc and "ENGINE_RUNTIME_SPEC" in physics_doc
    assert "UNVERIFIED" in export_doc
    assert "VERIFIED" in test_report and "UNVERIFIED" in test_report
