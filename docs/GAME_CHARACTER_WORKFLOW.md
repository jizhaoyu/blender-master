# 游戏角色生产全流程指南 (`GAME_CHARACTER_WORKFLOW.md`)

`game_character/orchestrator.py` 提供统一的模式推断（`infer_workflow_plan`）、三大生产工作流（**MODE A / B / C**）、隔离任务工作区（`TaskWorkspace`）及断点恢复（`resume=True`）。

---

## 1. 三大工作流模式总览

| 模式 | 枚举值 | 适用输入 | 执行阶段链 |
|---|---|---|---|
| **MODE A** | `MODE_A_REFERENCE_RECONSTRUCTION` | 真实人物多视角参考图（`PHOTO_REFERENCE` / `GEOMETRY_REFERENCE`） | `validate_references` -> `hrs_reconstruction` -> `modeling` -> `optimization` -> `rigging_and_animation` -> `physics` -> `export` -> `qa_finalization` |
| **MODE B** | `MODE_B_CREATIVE_GENERATION` | 文字描述 / 风格预设 / 概念设定图（`CONCEPT_REFERENCE`） | `design` -> `modeling` -> `optimization` -> `rigging_and_animation` -> `physics` -> `export` -> `qa_finalization` |
| **MODE C** | `MODE_C_GAME_PRODUCTION` | 已有角色 `.blend`（`source_blend`） | `validate_source_blend` -> `optimization` -> `rigging_and_animation` -> `physics` -> `export` -> `qa_finalization` |

> [!CAUTION]
> **严格禁止将 `CONCEPT_REFERENCE` 送入 MODE A 摄影测量重建**。若在 `MODE_A_REFERENCE_RECONSTRUCTION` 中传入 `CONCEPT_REFERENCE` 或 AI 概念来源资产（如 `ai_generated`、`gpt_image`、`synthetic_turnaround`），`validate_mode_a_references()` 会立即抛出 `ConceptReferenceRejectedError`。

---

## 2. 自动模式推断 (`infer_workflow_plan`)

当 `CharacterRequest.mode` 为 `None` 时，`infer_workflow_plan(request)` 按以下优先级自动决定 `WorkflowPlan`：

1. 若提供 `source_blend` -> `MODE_C_GAME_PRODUCTION`
2. 若 `reference_images` 包含 `PHOTO_REFERENCE` 或 `GEOMETRY_REFERENCE` -> `MODE_A_REFERENCE_RECONSTRUCTION`
3. 否则 -> `MODE_B_CREATIVE_GENERATION`

同时根据 `include_optimization`、`include_rigging`、`include_animation`、`include_physics`、`include_export` 开关生成 `ordered_stages` 列表。可使用 `--plan-only` 在不运行 Blender 的情况下预览推断结果：

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m game_character.orchestrator --request examples/sample_cyber_hero/character_request.json --plan-only
```

---

## 3. 命令行使用 (`python -m game_character.orchestrator`)

### 3.1 运行 MODE B 示例（赛博朋克原创英雄）

仓库内置完整示例 [`examples/sample_cyber_hero/`](../examples/sample_cyber_hero/README.md)：

```powershell
# 运行完整 Mode B 示例至隔离输出目录
D:\DevEnv\apps\Python\Python311\python.exe examples/sample_cyber_hero/run_sample.py --output-dir .\runs_sample

# 快速冒烟模式（4 个核心动作 + 128px 烘焙）
D:\DevEnv\apps\Python\Python311\python.exe examples/sample_cyber_hero/run_sample.py --output-dir .\runs_sample --fast
```

或直接通过 Orchestrator CLI 运行：

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m game_character.orchestrator --request examples/sample_cyber_hero/character_request.json --runs-dir .\runs_sample --json
```

### 3.2 运行 MODE A（参考图人物三维重建）

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m game_character.orchestrator `
  --mode MODE_A_REFERENCE_RECONSTRUCTION `
  --project-id human_scan_01 `
  --character-id actor_a `
  --reference "PHOTO_REFERENCE:front:path/to/front.png" `
  --reference "PHOTO_REFERENCE:side:path/to/side.png" `
  --reference "PHOTO_REFERENCE:back:path/to/back.png" `
  --runs-dir .\runs_mode_a `
  --json
```

### 3.3 运行 MODE C（已有 `.blend` 游戏资产化）

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m game_character.orchestrator `
  --mode MODE_C_GAME_PRODUCTION `
  --project-id legacy_port `
  --character-id hero_v1 `
  --source-blend path/to/character.blend `
  --tier AA `
  --runs-dir .\runs_mode_c `
  --json
```

### 3.4 断点恢复 (`--resume`)

若任务中途中断，指定相同的 `--runs-dir` 与 `--task-id` 并附加 `--resume`，编排器会跳过已标记为 `COMPLETED` 的阶段（记录在 `skipped_stages` 中），从最后一个已完成的检查点 `.blend` 继续执行后续阶段：

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m game_character.orchestrator `
  --request examples/sample_cyber_hero/character_request.json `
  --runs-dir .\runs_sample `
  --task-id demo_run_01 `
  --resume `
  --json
```

---

## 4. 隔离工作区产物布局 (`TaskWorkspace`)

每次运行都在 `<runs_dir>/<project_id>/<character_id>__<task_id>/` 下生成完整可追溯产物：

```text
<workspace>/
├── inputs/                                 # 复制或登记的输入参考与源资产
├── schemas/
│   ├── human_profile.json                  # 体型/面部/服装/材质/参考资产契约
│   ├── character_project.json              # 项目主状态、阶段检查点、QA报告、执行日志
│   ├── reconstruction_config.json          # HRS 重建配置与许可证开关
│   ├── animation_config.json               # 动作列表、Root Motion 与 Rigify 开关
│   └── export_config.json                  # 目标引擎 (UE5/Unity) 与格式配置
├── checkpoints/                            # 各阶段中间 .blend 与 HRS 阶段快照
├── renders/                                # 三视图设定图、泥塑图、动作 Eevee 预览
├── exports/                                # ue5/ 与 unity/ 导出包及重导入验真报告
├── logs/                                   # Blender 子进程 Runner JSON 日志
└── orchestrator_result.json                # 最终 OrchestratorResult 汇总
```

---

## 5. 各阶段专项文档索引

- Windows 安装与自检：[`docs/INSTALLATION_WINDOWS.md`](INSTALLATION_WINDOWS.md)
- 三维人体与面部重建（MODE A）：[`docs/HUMAN_RECONSTRUCTION.md`](HUMAN_RECONSTRUCTION.md)
- 骨骼绑定、14 类动作与面部 Blendshapes：[`docs/ANIMATION_GUIDE.md`](ANIMATION_GUIDE.md)
- 离线物理与引擎运行时规格：[`docs/PHYSICS_GUIDE.md`](PHYSICS_GUIDE.md)
- UE5 / Unity 导出与重导入验真：[`docs/EXPORT_GUIDE.md`](EXPORT_GUIDE.md)
- 第三方模型与权重许可证审计：[`docs/MODEL_LICENSE_AUDIT.md`](MODEL_LICENSE_AUDIT.md)
