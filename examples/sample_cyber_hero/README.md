# Sample Project: Neon Vanguard Cyber Hero (Mode B)

This example demonstrates a complete **Mode B (`MODE_B_CREATIVE_GENERATION`)** end-to-end character production run using `game_character.orchestrator.CharacterOrchestrator`.

## Files

- [`character_request.json`](character_request.json): Mode B cyberpunk hero specification (`cyberpunk`, `A-Pose`, `heroic` build, `AA` budget tier, all 14 game actions, `UE5` + `Unity` export targets).
- [`run_sample.py`](run_sample.py): Executable Python script creating an isolated `TaskWorkspace` and running:
  1. `design` — offline prompt pack, synthetic 5-view turnaround + action sheet (strictly tagged `CONCEPT_REFERENCE`), and OpenCV/NumPy `check_turnaround_consistency`.
  2. `modeling` — procedural quad-dominant Blender 5.3.1 humanoid, facial sub-structures, separated clothing/armor, hair strands + hair cards + hair proxy, and clay turnaround renders.
  3. `optimization` — `AA` hero dynamic budget, Smart UV `[0, 1]^2` unwrap, Cycles Normal/AO map baking, and monotonic `Character_LOD0..Character_LOD3`.
  4. `rigging_and_animation` — game humanoid skeleton + IK/FK + Bone Heat/fallback skinning (`0` unweighted, `<= 4` weights/vertex) + all 14 game actions + 14 facial Shape Keys.
  5. `physics` — Blender offline cloth/hair/joint-ROM/CoM verification (`BLENDER_OFFLINE`) + `PHYS_*` ragdoll capsules & `ragdoll_spec.json` (`ENGINE_RUNTIME_SPEC`).
  6. `export` — `UE5` (`.fbx`, manifest, physics asset spec) and `Unity` (`.glb`, Humanoid avatar map, manifest) plus mandatory fresh-Blender re-import verification (`PASS`).
  7. `qa_finalization` — persists all 5 canonical schema JSONs and final `QAReport` in `schemas/character_project.json`.

## How to Run

Run into an isolated output directory:

```powershell
D:\DevEnv\apps\Python\Python311\python.exe examples\sample_cyber_hero\run_sample.py --output-dir .\runs_sample
```

Quick smoke mode (4 core actions, 128px bake):

```powershell
D:\DevEnv\apps\Python\Python311\python.exe examples\sample_cyber_hero\run_sample.py --output-dir .\runs_sample --fast
```

Or invoke directly through the orchestrator CLI:

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m game_character.orchestrator --request examples\sample_cyber_hero\character_request.json --runs-dir .\runs_sample --json
```
