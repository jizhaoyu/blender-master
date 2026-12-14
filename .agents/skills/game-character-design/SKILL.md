---
name: game-character-design
description: Design stylized or realistic game character specs, layered clothing/armor/weapon breakdowns, T/A-Pose multi-view turnaround sheets, strict reference classification (CONCEPT/GEOMETRY/PHOTO), and OpenCV cross-view consistency checks.
---

# 游戏角色概念与三视图设计 (`game-character-design`)

> 发现与兼容：本技能由 Antigravity 原生通过 `.agents/skills/game-character-design/SKILL.md` 自动发现；原有 Codex 单体几何与投影还原入口 `blender-precision-control/` 保持只读兼容。

## 调用条件 (Call Conditions)

- 触发场景：`MODE_B_CREATIVE_GENERATION`（从文字/风格预设生成原创角色设定与三视图）或 `MODE_A_REFERENCE_RECONSTRUCTION` 前置参考资产导入与分类。
- 覆盖需求：7 类角色风格（`sci_fi`、`fantasy`、`modern_military`、`cyberpunk`、`anime`、`realistic`、`monster_nonhuman`）、`T-Pose` / `A-Pose`、分层服装/护甲/武器设定、离线三视图合成及跨视角一致性检查。

## 输入与输出数据契约 (I/O Data Contracts)

- **输入契约**：
  - `game_character/schemas/models.py::CharacterProject`（`character_project.json`）：读取 `project_id`、`character_id`、`mode`、`genre`（`CharacterGenre`）。
  - 可选外部概念图或参考图路径，经 `ReferenceAsset` 登记并严格标记 `ReferenceAssetType`（`CONCEPT_REFERENCE` / `GEOMETRY_REFERENCE` / `PHOTO_REFERENCE`）。
- **输出契约**：
  - `game_character/schemas/models.py::HumanProfile`（`schemas/human_profile.json`）：填充 `body`（`BodyParams`）、`clothing`（`ClothingSpec` 分层服装清单）、`materials`（`MaterialSpec`）与 `references`（`list[ReferenceAsset]`）。
  - `renders/` 下的多视角设定图（`front`、`side`、`back`、`three_quarter_45`、`face_closeup`）及跨视角一致性 `QAReport`（身高对齐、躯干/头身比例、前景占比与主色调一致性）。

## 分步执行流程 (Step-by-Step Workflow)

1. 调用 `WorkspaceManager.create_workspace(...)` 创建隔离任务工作区，初始化 `character_project.json` 与 `human_profile.json`。
2. 登记所有输入图像至 `ReferenceAsset`；所有概念草图与 AI 生图**强制标记为 `CONCEPT_REFERENCE`** 且锁定 `use_as_photogrammetric_truth=False`（`assert_photogrammetric_reference` 校验不得绕过）。
3. 若为原创模式，调用 `game_character/design_engine/` 生成离线提示词包及 Pillow/OpenCV 合成标准 `T-Pose` 或 `A-Pose` 多视角设定图与服装分层表；仅当用户显式开启 `allow_paid_api=True` 且配置本地 API Key 时才允许调用外部付费生图接口。
4. 运行 `check_turnaround_consistency` 对 `front`/`side`/`back` 三视图执行高度对齐、头身/躯干比例、前景占比及色板一致性量化检查。
5. 将校验通过的 `HumanProfile` 与 `QAReport` 持久化至 `schemas/human_profile.json` 与 `character_project.json`，调用 `record_stage_complete("design", ...)`。

## 错误处理与断点恢复 (Error Handling & Recovery)

- **概念图误用拦截**：若尝试将 `CONCEPT_REFERENCE` 送入摄影测量重建，Pydantic 模型校验立即抛出 `ValueError` 并写入 `logs`；降级为仅约束风格与比例。
- **跨视角不一致（`FAIL`）**：记录 `record_stage_failure("design", ...)`，输出具体失配视角与比例偏差值，修正设定参数后在同工作区递增 `attempt` 重试，不覆盖历史输出。
- **离线回退**：无网络或未授权付费 API 时自动切换离线提示词包 + 本地合成图，不中断管线。

## 测试与验证命令 (Verification Command)

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v tests/test_design_engine.py tests/test_schemas_and_skills.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## 依赖与许可证说明 (Dependencies & License Notes)

- 核心依赖：`Pillow`（HPND）、`opencv-python`（Apache 2.0）、`numpy`（BSD-3-Clause）、`pydantic`（MIT）。
- 合规边界（见 `docs/MODEL_LICENSE_AUDIT.md`）：严禁未经用户显式确认上传素材至云端或调用付费生图 API；离线合成模板无第三方版权限制。

## 不适用场景 (Non-Applicable Scenarios)

- **不用于**真实照片的 3D 几何/表情参数拟合（请调用 `human-reconstruction` 与 `face-identity-reconstruction`）。
- **不用于**单个硬表面机械/刚体零件的正交轮廓精确还原（请直接使用受保护的 Codex 技能 `blender-precision-control/`）。
- **不用于**游戏内拓扑降面、UV 展开或引擎导出（请调用 `character-retopology` 与 `game-asset-export`）。
