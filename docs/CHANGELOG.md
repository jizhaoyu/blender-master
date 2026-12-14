# 更新日志 (`CHANGELOG.md`)

所有变更均位于分支 `feat/ultimate-game-character-studio`（基线标签 `baseline-v1.0` -> `main` @ `dfe44ff`）。

---

## `[0.1.0]` - 2026-12-14 (`feat/ultimate-game-character-studio`)

### Added

- **Phase 1 — 核心兼容性、安全守卫与隔离运行器**
  - 新增 [`pyproject.toml`](../pyproject.toml) 与 [`requirements.txt`](../requirements.txt)。
  - 新增 [`game_character/core/`](../game_character/core/__init__.py)：`discover_blender`、`probe_blender`、`probe_environment`、`verify_manifest`、`validate_safe_path`、`inspect_builder_script`、`assert_builder_safe`、`BlenderRunner`（超时强杀、日志留存、独立重开 `.blend` 验证）与 `CheckpointLedger`。
  - 新增回归测试：`tests/conftest.py`、`tests/test_manifest_and_env.py`、`tests/test_security_and_ledger.py`、`tests/test_bpc_core_compat.py`。
- **Phase 2 — Antigravity Rules / Skills 体系、统一契约与许可证审计**
  - 新增 [`.agents/rules/`](../.agents/rules/architecture.md)（8 份规范）与 [`.agents/skills/`](../.agents/skills/game-character-design/SKILL.md)（11 个单一职责模块化技能）。
  - 新增 [`game_character/schemas/`](../game_character/schemas/__init__.py)：5 大 Pydantic v2 契约（`human_profile.json`、`character_project.json`、`reconstruction_config.json`、`animation_config.json`、`export_config.json`）、`export_all_json_schemas`、`WorkspaceManager`、`TaskWorkspace`。
  - 新增 [`docs/MODEL_LICENSE_AUDIT.md`](MODEL_LICENSE_AUDIT.md) 与 `tests/test_schemas_and_skills.py`。
- **Phase 3 — 概念设计与跨视角一致性检查**
  - 新增 [`game_character/design_engine/`](../game_character/design_engine/__init__.py)：7 类 `CharacterGenre`、`T-Pose`/`A-Pose`、离线提示词包、Pillow 合成 5 视角三视图与动作参考表、严格 `CONCEPT_REFERENCE` 隔离守卫、默认禁用付费生图 API（`allow_paid_api=False`）及 OpenCV/NumPy `check_turnaround_consistency()`。
  - 新增 `tests/test_design_engine.py`。
- **Phase 4 — HRS 三维人体与面部重建系统**
  - 新增独立包 [`hrs/`](../hrs/__init__.py)（11 个子包）：图像质量/分割/关键点/相机估计、开源 `NativeParametricBodyModel`、`NativeParametricFaceModel`（严格解耦 `identity_shape` / `expression` / `head_pose`）、6 项损失 7 阶段 `MultiViewJointOptimizer`、强制留出视角评估、`LicenseGate`（拦截 SMPL-X / FLAME / DECA 非授权下载与商用混用）、`HumanReconstructionPipeline` 与 `hrs/tests/`。
- **Phase 5 — Blender 5.3.1 游戏人物建模引擎**
  - 新增 [`game_character/modeling_engine/`](../game_character/modeling_engine/__init__.py)：解剖四边面素体（含 5 指手部）、精细面部与口腔、`Cloth_*`/`Armor_*`/`Leather_*` 分离式服装、`Hair_Strands`（Curves）+ `Hair_Cards` + `Hair_Physics_Proxy`、Workbench 5 视角泥塑三视图渲染。
- **Phase 6 — 游戏拓扑、动态预算、UV/烘焙与 LOD**
  - 新增 [`game_character/optimization/`](../game_character/optimization/__init__.py)：`Mobile`/`Indie`/`AA`/`AAA` 动态预算（`resolve_budget_profile`）、Smart UV `[0,1]^2` 展开、Cycles CPU 法线/AO 烘焙、单调递减 `Character_LOD0..LOD3`、拓扑 QA 及 `tests/test_modeling_and_optimization.py`。
- **Phase 7 — 骨骼绑定、14 类动作库与面部 Blendshapes**
  - 新增 [`game_character/animation_engine/`](../game_character/animation_engine/__init__.py)：Blender 5.3.1 Slotted Actions 兼容层、UE5/Unity/Rigify 骨映射、会话级 Rigify 适配、IK/FK、Bone Heat/距离回退（0 未绑定、<=4 影响数）、`source_blend` 多部件绑定、14 类游戏动作、Root Motion、状态机 JSON 导出、14 通道面部 Shape Keys 与 `tests/test_rigging_and_animation.py`。
- **Phase 8 — 人体物理模拟与引擎运行时规格**
  - 新增 [`game_character/physics_engine/`](../game_character/physics_engine/__init__.py)：严格标记 `BLENDER_OFFLINE` 与 `ENGINE_RUNTIME_SPEC`，支持 `CLOTH` + `WIND` + `COLLISION` 烘焙、离线毛发代理、`LIMIT_ROTATION` ROM、BVHTree 穿插检测、CoM/地面接触检测以及 `PHYS_*` Ragdoll 胶囊与 `ragdoll_spec.json`。
- **Phase 9 — UE5 / Unity 多格式导出与重导入验真**
  - 新增 [`game_character/export_engine/`](../game_character/export_engine/__init__.py)：导出 `.fbx`、`.glb`、`.usdc`、`.blend` 及 UE5/Unity 清单与 Avatar 映射，并通过全新 `--background --factory-startup --disable-autoexec` Blender 5.3.1 进程重导入验真（`verify_exported_asset`）与 `tests/test_physics_and_export.py`。
- **Phase 10 — 统一编排器、示例工程、Windows 安装/体检与完整文档**
  - 新增 [`game_character/orchestrator.py`](../game_character/orchestrator.py)（`CharacterOrchestrator`、`infer_workflow_plan`、MODE A/B/C、`--resume` 断点恢复 CLI）、[`examples/sample_cyber_hero/`](../examples/sample_cyber_hero/README.md) 与 `tests/test_orchestrator_e2e.py`。
  - 新增 [`scripts/doctor.py`](../scripts/doctor.py)、[`scripts/install_windows.ps1`](../scripts/install_windows.ps1)（`-CheckOnly` 与受控安装）、全套技术文档与 Phase 2–10 阶段报告及 `tests/test_docs_and_installer.py`。

### Unchanged / Protected

- [`blender-precision-control/`](../blender-precision-control/SKILL.md) 全部 17 个文件保持零改动（`MANIFEST.json` SHA256 17/17 PASS）。
- `AGENTS.md` 保持原样未改动。

---

## `[1.0.0]` - Baseline (`baseline-v1.0` @ `dfe44ff`)

- 原始 `blender-precision-control` Codex 技能包（单品参数化建模、4 视角渲染、`compare_projection.py` 2D 轮廓/ROI/孔洞验收及 `docs/images/qinglan-preview.png`）。
