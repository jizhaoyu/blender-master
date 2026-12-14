# Architecture Rule (`architecture.md`)

## 1. 模块边界与统一通信契约

系统采用严格分层架构，各子系统之间**只能通过 `game_character/schemas/` 定义的 Pydantic v2 模型及 JSON 文件通信**，禁止跨模块直接耦合内部私有数据结构：

| 层级 | 包路径 | 职责边界 |
|---|---|---|
| **Core** | `game_character/core/` | Blender 自动发现（`discover_blender`）、安全预检（`inspect_builder_script`）、隔离运行（`BlenderRunner`）、候选账本（`CheckpointLedger`） |
| **Schemas** | `game_character/schemas/` | 五大核心契约（`human_profile.json`、`character_project.json`、`reconstruction_config.json`、`animation_config.json`、`export_config.json`）及 `WorkspaceManager` / `TaskWorkspace` |
| **Design** | `game_character/design_engine/` | 角色概念、7 类风格预设、参考资产三分法分类、三视图跨视角一致性量化校验 |
| **HRS** | `hrs/` | 独立三维人体与面部重建（`vision` / `body` / `face` / `reconstruction` / `texture` / `validation` / `pipeline` / `models`） |
| **Modeling** | `game_character/modeling_engine/` | 参数化人体、面部五官、分离式服装、Hair Curves/发片与泥塑三视图渲染 |
| **Optimization** | `game_character/optimization/` | `Mobile` / `Indie` / `AA` / `AAA` 动态预算、拓扑 QA、UV 展开、Cycles 烘焙与 `LOD0-LOD3` |
| **Animation** | `game_character/animation_engine/` | 游戏变形骨架、UE5/Unity 映射、IK/FK、权重归一化（<=4 影响）、14 类动作与 Blendshapes |
| **Physics** | `game_character/physics_engine/` | Blender 离线布料/发丝/关节限制与 `ENGINE_RUNTIME_SPEC` 物理胶囊/Ragdoll 规格分离 |
| **Export** | `game_character/export_engine/` | FBX / GLB / USD / `.blend` 导出及**新开 Blender 进程重导入验真** |
| **Orchestrator** | `game_character/orchestrator.py` | 调度 `MODE_A_REFERENCE_RECONSTRUCTION`、`MODE_B_CREATIVE_GENERATION`、`MODE_C_GAME_PRODUCTION` |

## 2. 双入口兼容与发现机制（Codex + Antigravity）

- **Codex v1.0 兼容入口（只读保护）**：`blender-precision-control/` 目录下 17 个文件受 `MANIFEST.json` SHA256 锁定保护，保持原样以维持原有 Codex Skill 用户、MCP `--emit-mcp` 与 `compare_projection.py` 100% 兼容。
- **Antigravity 原生发现入口**：`.agents/rules/`（8 份规范）与 `.agents/skills/<skill-name>/SKILL.md`（11 个单一职责模块化技能）作为 Antigravity 规则与技能发现根目录。
- **禁止巨型单文件技能**：每个技能仅覆盖单一生产环节，通过 `game_character/schemas/` 契约串联，禁止把设计、重建、建模、绑定、物理、导出混写进单一 `SKILL.md`。

## 3. 任务工作区隔离与断点恢复

- 每个任务必须通过 `WorkspaceManager.create_workspace(...)` 在独立目录（`<runs_dir>/<project_id>/<character_id>__<task_id>/`）执行，包含 `inputs/`、`schemas/`、`checkpoints/`、`renders/`、`exports/`、`logs/`。
- 所有状态变更必须通过 `TaskWorkspace.record_stage_start` / `record_stage_complete` / `record_stage_failure` 原子持久化到 `character_project.json`，支持从 `get_resume_stage()` 与 `get_last_completed_blend()` 恢复，禁止覆盖用户原始工程或已有运行输出。
