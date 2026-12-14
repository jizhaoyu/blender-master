# Phase 8 阶段报告 — 人体物理模拟与游戏引擎运行时代理规格

- **状态**：已完成 (`PASS` — `tests/test_physics_and_export.py` 联合实测通过)

## 1. 交付清单

- [`game_character/physics_engine/__init__.py`](../../game_character/physics_engine/__init__.py)
- [`game_character/physics_engine/specs.py`](../../game_character/physics_engine/specs.py)：
  - 严格域隔离标记 `simulation_domain`（`BLENDER_OFFLINE` vs `ENGINE_RUNTIME_SPEC`）与声明文本（`OFFLINE_DISCLAIMER` / `RUNTIME_SPEC_DISCLAIMER`）
  - `ClothOfflineConfig`、`HairProxyOfflineConfig`、`DEFAULT_HUMANOID_ROM_LIMITS`、`ClothRuntimeSpec`、`HairRuntimeSpec`、`RagdollSpec`、`AnimPhysicsBlendProfile`
- [`game_character/physics_engine/blender_physics.py`](../../game_character/physics_engine/blender_physics.py)：
  - `setup_and_bake_cloth`：Blender 5.3.1 `CLOTH` 修改器 + `cloth_pin` 锚点组 + `COLLISION` + `WIND` 力场烘焙，定量验证有限非零形变
  - `setup_and_bake_hair_proxy`：离线毛发代理布料模拟与头颈碰撞
  - `apply_humanoid_joint_constraints`：在膝/肘/脊柱/颈等关节写入 `LOCAL` 空间 `LIMIT_ROTATION` ROM 约束
  - `check_joint_interpenetration`：基于 `BVHTree` 的多帧网格穿插检测
  - `check_com_and_ground_contact`：质心投影与地面接触检测
  - `generate_ragdoll_capsules`：生成 `PHYS_*` 胶囊代理并输出 `ragdoll_spec.json` 与 `anim_physics_blend.json`
- [`game_character/physics_engine/pipeline.py`](../../game_character/physics_engine/pipeline.py)：`run_physics_pipeline` 与 `validate_simulation_domain_tags`（非破坏性输出新 `.blend`）
- [`tests/test_physics_and_export.py`](../../tests/test_physics_and_export.py)

## 2. 实测验证结果

- 与 Phase 9 联合运行 `pytest -v tests/test_physics_and_export.py`：**5 passed in 9.16s**（0 failed, 0 skipped）。
