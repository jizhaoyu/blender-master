# 系统架构说明 (`ARCHITECTURE.md`)

**Blender Master Ultimate** 采用分层解耦、契约驱动、子进程隔离的架构设计，在**零改动保留 v1.0 Codex 精度技能包（17/17 MANIFEST）**的基础上，扩展出 Antigravity 规则/技能体系、三维人体重建（`hrs/`）与游戏角色全流程引擎（`game_character/`）。

---

## 1. 整体分层架构

```mermaid
flowchart TD
    User["用户 / CLI / Antigravity / Codex"] --> Entry{"入口层"}
    Entry -->|Codex v1.0 只读兼容| BPC["blender-precision-control/ (17文件 SHA256 锁定)"]
    Entry -->|Antigravity 原生发现| Agents[".agents/rules/ (8) & .agents/skills/ (11)"]
    Entry -->|统一 CLI / Python API| Orch["game_character/orchestrator.py::CharacterOrchestrator"]

    Orch --> Schemas["game_character/schemas/ (5大 Pydantic v2 契约 & TaskWorkspace)"]
    Orch --> Core["game_character/core/ (discover_blender, security, BlenderRunner, CheckpointLedger)"]

    Orch -->|Mode B 设计| Design["game_character/design_engine/"]
    Orch -->|Mode A 重建| HRS["hrs/ (vision / body / face / reconstruction / texture / validation)"]
    Orch -->|建模| Model["game_character/modeling_engine/ (Blender 5.3.1)"]
    Orch -->|优化| Opt["game_character/optimization/ (Mobile/Indie/AA/AAA, UV, Bake, LOD0-3)"]
    Orch -->|绑定与动作| Anim["game_character/animation_engine/ (Slotted Actions, 14动作, Blendshapes)"]
    Orch -->|物理| Phys["game_character/physics_engine/ (BLENDER_OFFLINE vs ENGINE_RUNTIME_SPEC)"]
    Orch -->|导出与验真| Exp["game_character/export_engine/ (UE5/Unity + 新进程重导入验真)"]

    Core --> Blender["Blender 5.3.1 (--background --factory-startup --disable-autoexec)"]
```

---

## 2. 模块职责与通信边界

所有子系统之间通过 `game_character/schemas/` 的 Pydantic v2 数据模型与原子写入 JSON 文件通信，避免私有结构隐式耦合：

| 层级 / 包路径 | 核心职责与关键导出符号 |
|---|---|
| `blender-precision-control/` | v1.0 基础包（只读保护，受 `MANIFEST.json` 17 文件 SHA256 校验）：`blender_task.py`、`compare_projection.py`、`SKILL.md` 及参考文档 |
| `.agents/rules/` & `.agents/skills/` | 8 份工程/安全/测试规则与 11 个单一职责游戏角色生产技能（每个含 `SKILL.md` 与契约说明） |
| `game_character/core/` | `discover_blender`、`probe_blender`、`probe_environment`、`verify_manifest`、`validate_safe_path`、`inspect_builder_script`、`assert_builder_safe`、`BlenderRunner`、`CheckpointLedger` |
| `game_character/schemas/` | 五大核心 JSON 契约（`human_profile.json`、`character_project.json`、`reconstruction_config.json`、`animation_config.json`、`export_config.json`）、`export_all_json_schemas`、`WorkspaceManager`、`TaskWorkspace` |
| `game_character/design_engine/` | 7 类风格（`CharacterGenre`）、`T-Pose`/`A-Pose`、离线提示词包（`build_prompt_pack`）、合成三视图（`generate_synthetic_turnaround_sheet`）、`CONCEPT_REFERENCE` 隔离守卫、`check_turnaround_consistency` |
| `hrs/` | 独立离线三维人体与面部重建：`HumanReconstructionPipeline`、`LicenseGate`/`ModelRegistry`、`NativeParametricBodyModel`、`NativeParametricFaceModel`（身份/表情/姿态解耦）、`MultiViewJointOptimizer`（6 项损失 7 阶段优化）、`evaluate_holdout_and_multiview` |
| `game_character/modeling_engine/` | `CharacterModelingSpec`、`get_modeling_preset`、`run_modeling_pipeline`：解剖人体素体、面部五官、分离式服装、Curves/发片毛发、泥塑三视图渲染 |
| `game_character/optimization/` | `resolve_budget_profile`（`Mobile`/`Indie`/`AA`/`AAA`）、`evaluate_budget`、`run_optimization_pipeline`：Smart UV `[0,1]^2`、Cycles 法线/AO 烘焙、`LOD0-LOD3`、拓扑 QA |
| `game_character/animation_engine/` | `RigAndAnimationConfig`、`run_rig_and_animation_pipeline`、`source_blend` 多部件自动拟合绑定、Blender 5.3.1 Slotted Actions、14 类游戏动作、14 通道面部 Blendshapes、`RigAuditReport` |
| `game_character/physics_engine/` | `run_physics_pipeline`、`validate_simulation_domain_tags`：严格区分 `BLENDER_OFFLINE`（`CLOTH`/ROM/BVH穿插/CoM）与 `ENGINE_RUNTIME_SPEC`（`ragdoll_spec.json`/`anim_physics_blend.json`） |
| `game_character/export_engine/` | `get_ue5_profile`、`get_unity_profile`、`run_export_pipeline`、`verify_exported_asset`（全新后台 Blender 进程重导入验真输出 `ExportVerificationReport`） |
| `game_character/orchestrator.py` | `CharacterRequest`、`WorkflowPlan`、`infer_workflow_plan`、`CharacterOrchestrator`、`OrchestratorResult`、CLI `python -m game_character.orchestrator` |
| `scripts/` | `doctor.py`（环境与完整性诊断 CLI）、`install_windows.ps1`（Windows 11 安装与 `-CheckOnly` 自检脚本） |

---

## 3. 安全与隔离设计

1. **进程隔离与自动执行禁用**：所有 Blender 后台操作通过 `BlenderRunner` 启动，强制附带 `--background --disable-autoexec`（无源工程时加 `--factory-startup`）与超时强杀保护。
2. **工作区隔离与断点续跑**：`WorkspaceManager` 为每次任务分配独立目录（含 `inputs/`、`schemas/`、`checkpoints/`、`renders/`、`exports/`、`logs/`），`validate_safe_path` 防止路径逃逸；`TaskWorkspace` 原子记录阶段状态，支持 `resume=True` 跳过已完成阶段。
3. **非商业模型与付费 API 门禁**：
   - `allow_noncommercial_models=False`、`allow_model_download=False`、`allow_paid_api=False` 为全系统默认安全值。
   - 严禁自动下载 SMPL-X / FLAME / DECA 等非商用权重（见 [`docs/MODEL_LICENSE_AUDIT.md`](MODEL_LICENSE_AUDIT.md)），严禁默认调用外部付费生图 API。
4. **核心语义边界**：
   - `CONCEPT_REFERENCE`（概念设定图 / AI 生图）与 `PHOTO_REFERENCE`（摄影测量照片）严格隔离；
   - `BLENDER_OFFLINE`（Blender 离线物理）与 `ENGINE_RUNTIME_SPEC`（UE5/Unity 运行时规格）严格隔离。

---

## 4. 跨模块集成桥接细节

- **姿态命名归一化**：`normalize_rest_pose()` / `to_modeling_pose()` / `to_design_pose()` 统一桥接 `schemas.RestPoseType` / `design_engine.ReferencePose`（`"T-Pose"` / `"A-Pose"`）与 `modeling_engine.presets.PoseName`（`"T_POSE"` / `"A_POSE"`）。
- **HRS -> Modeling 比例映射**：`bridge_hrs_profile_to_schemas_and_modeling()` 将 `hrs.core.schemas.HumanProfile`（以 `1.0` 为中心的比例乘数）显式换算为 `game_character.schemas.HumanProfile` 与 `CharacterModelingSpec` 的身高归一化比例。
- **多部件 `.blend` 交接**：`modeling_engine` / `optimization` 输出的 `.blend` 通过 `RigAndAnimationConfig(source_blend=..., output_blend=...)` 交由 `animation_engine` 统一绑定，再依次经过 `physics_engine` 与 `export_engine` 完成导出与重导入验真。
