# Phase 9 阶段报告 — UE5 / Unity 多格式导出与独立进程重导入验真

- **状态**：已完成 (`PASS` — `tests/test_physics_and_export.py` 5/5 实测通过)

## 1. 交付清单

- [`game_character/export_engine/__init__.py`](../../game_character/export_engine/__init__.py)
- [`game_character/export_engine/profiles.py`](../../game_character/export_engine/profiles.py)：针对 Blender 5.3.1 实时探测锁定的 `UE5` 与 `Unity` 导出参数配置（`get_ue5_profile`、`get_unity_profile`）、`UE5_MANNEQUIN_BONES`、`UNITY_HUMANOID_BONE_MAP`、`resolve_unity_humanoid_avatar_map`、`build_ue5_export_manifest` 与 `build_unity_export_manifest`
- [`game_character/export_engine/blender_export.py`](../../game_character/export_engine/blender_export.py)：导出 `.fbx`、`.glb`、`.usdc`/`.usd` 与 `.blend`，自动排除 `PHYS_*`、`WGT-*`、`CTRL_*` 辅助对象
- [`game_character/export_engine/verify_export.py`](../../game_character/export_engine/verify_export.py)：`verify_exported_asset` 启动全新 `--background --factory-startup --disable-autoexec` Blender 5.3.1 进程重导入导出文件，核查身高范围、Z-up 朝向、骨架与骨骼数、蒙皮顶点组权重、Blender 5.x Slotted Actions 关键帧、Shape Keys、材质槽与 LOD 对象，输出 `ExportVerificationReport`（`PASS`/`FAIL`）
- [`game_character/export_engine/pipeline.py`](../../game_character/export_engine/pipeline.py)：`run_export_pipeline` 串行执行双引擎多格式导出、Manifest/Avatar JSON 生成与重导入验真
- [`tests/test_physics_and_export.py`](../../tests/test_physics_and_export.py)

## 2. 实测验证结果与边界

- **已验证（`VERIFIED`）**：`pytest -v tests/test_physics_and_export.py` -> **5 passed in 9.16s**；`tests/test_manifest_and_env.py tests/test_security_and_ledger.py tests/test_bpc_core_compat.py tests/test_physics_and_export.py` -> **20 passed in 21.32s**。
- **未验证边界（`UNVERIFIED`）**：外部 Unreal Engine 5 Editor 与 Unity Editor GUI 中的实际工程导入流程未在本仓库自动化测试中执行。
