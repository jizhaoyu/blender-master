"""Executable Mode B sample generating the Neon Vanguard Cyber Hero game asset bundle."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from game_character.orchestrator import CharacterOrchestrator, CharacterRequest, OrchestratorResult
from game_character.schemas import QAStatus


DEFAULT_REQUEST_PATH = Path(__file__).resolve().with_name("character_request.json")


def run_sample(
    *,
    output_dir: Path | None = None,
    request_path: Path = DEFAULT_REQUEST_PATH,
    task_id: str | None = None,
    resume: bool = False,
    fast: bool = False,
) -> OrchestratorResult:
    """Run the Mode B Cyberpunk Hero pipeline into an isolated workspace under `output_dir`."""
    payload = json.loads(request_path.read_text(encoding="utf-8-sig"))
    if fast:
        payload["actions"] = ["Idle", "Walk", "Attack", "Death"]
        payload["render_turnaround"] = False
        payload["render_previews"] = False
        payload["bake_resolution"] = 128
        payload["bake_samples"] = 2

    req = CharacterRequest.model_validate(payload)
    runs_root = (output_dir or (Path(__file__).resolve().parent / "runs")).resolve()
    orch = CharacterOrchestrator(runs_root)
    return orch.run(req, task_id=task_id, resume=resume)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Sample Cyber Hero (Mode B) end-to-end pipeline.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Isolated output/runs root directory (defaults to examples/sample_cyber_hero/runs).",
    )
    parser.add_argument("--task-id", default=None, help="Optional deterministic task_id inside output-dir.")
    parser.add_argument("--resume", action="store_true", help="Resume an existing task_id workspace.")
    parser.add_argument("--fast", action="store_true", help="Use reduced actions/bake settings for quick smoke runs.")
    parser.add_argument("--json", action="store_true", help="Print full OrchestratorResult JSON.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    result = run_sample(
        output_dir=args.output_dir,
        task_id=args.task_id,
        resume=args.resume,
        fast=args.fast,
    )
    if args.json:
        print(result.model_dump_json(indent=2))
    else:
        print(f"Status: {result.status.value}")
        print(f"Workspace: {result.workspace_dir}")
        print(f"Final Blend: {result.final_blend}")
        print(f"Executed Stages: {result.executed_stages}")
        print(f"Skipped Stages: {result.skipped_stages}")
        for key, rep in result.export_verifications.items():
            print(f"Re-import [{key}]: {rep.get('status')}")
    return 0 if result.status in (QAStatus.PASS, QAStatus.WARN) else 1


if __name__ == "__main__":
    raise SystemExit(main())
