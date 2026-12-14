---
name: character-quality-assurance
description: Run end-to-end multi-stage QA across design consistency, HRS hold-out validation, Blender topology/UV/LOD budgets, rig weight limits, animation continuity, offline-vs-runtime physics separation, export re-import verification, license gates, and MANIFEST integrity.
---

# 游戏角色全链路质量验收 (`character-quality-assurance`)

> 发现与兼容：本技能由 Antigravity 通过 `.agents/skills/character-quality-assurance/SKILL.md` 发现；同时守护原有 Codex `blender-precision-control/MANIFEST.json` 的 17 文件完整性。

## 调用条件 (Call Conditions)

- 触发场景：任意单阶段交付前、多阶段联调结束时、`MODE_A`/`MODE_B`/`MODE_C` 端到端验收时，或需要依据 `AGENTS.md` 四态标准（已实现 / 已运行 / 已验证 / 生产就绪）出具最终审计结论时。

## 输入与输出数据契约 (I/O Data Contracts)

- **输入契约**：
  - 任务隔离工作区 `game_character/schemas/workspace.py::TaskWorkspace`（包含 `game_character/schemas/models.py` 定义的 `character_project.json`、`human_profile.json`、`animation_config.json`、`export_config.json` 及可选 `reconstruction_config.json`）。
  - 仓库合规基准：`blender-precision-control/MANIFEST.json`、`docs/MODEL_LICENSE_AUDIT.md`。
- **输出契约**：
  - 汇总 `QAReport`（写入 `CharacterProject.qa_reports`）：逐项标注 `PASS` / `WARN` / `FAIL` / `INVALID` / `UNOBSERVABLE`，严格列出已实测项与未验证项。

## 分步执行流程 (Step-by-Step Workflow)

1. **核心护栏校验**：运行 `game_character.core.verify_manifest()` 确认 `blender-precision-control/` 17/17 文件零修改；检查 `AGENTS.md` 完好及所有工作区路径未发生越界逃逸。
2. **契约与参考分类校验**：校验 `CONCEPT_REFERENCE` 未被误标为摄影测量真值；校验 `FaceParams` 保持 `identity_shape` / `expression` / `head_pose` 解耦；校验商用模式下 `allow_noncommercial_models=False` 且无受限权重（SMPL-X/FLAME/DECA）混入。
3. **几何与绑定动画复核**：核对 `QAReport` 中 `non_manifold_edges == 0`、`LOD0 > LOD1 > LOD2 > LOD3` 单调递减、`unweighted_vertices == 0`、`max_weights_per_vertex <= 4`、14 类动作非 NaN 且循环动作首尾连续、物理报告显式携带 `BLENDER_OFFLINE` 与 `ENGINE_RUNTIME_SPEC` 标签。
4. **多视角与导出验真复核**：检查泥塑多视角渲染图 / HRS 留出视角（`holdout_views`）误差 / 导出文件重导入 `ExportVerificationReport` 全部实跑通过。
5. **诚实汇报**：汇总当前真实状态为“已实现 / 已运行 / 已验证 / 生产就绪”，如实披露任何 `UNOBSERVABLE` 或未覆盖项，严禁虚构通过。

## 错误处理与断点恢复 (Error Handling & Recovery)

- **任意阻断项 `FAIL` / `INVALID`**：禁止输出总体 `PASS`，在 `QAReport.failures` 中精确定位所属阶段与责任模块，利用 `TaskWorkspace.get_last_completed_blend(...)` 回溯至最近健康检查点。
- **候选账本收敛**：配合 `CheckpointLedger` 遵守最多 8 次迭代与连续 2 次无改善停止准则，优先恢复已验证最佳版本而非未过门禁的高分版本。

## 测试与验证命令 (Verification Command)

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v tests
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## 依赖与许可证说明 (Dependencies & License Notes)

- 依赖：`pytest`、`pydantic`、`game_character.core`、`game_character.schemas`。
- 合规依据：`docs/MODEL_LICENSE_AUDIT.md` 与 `.agents/rules/security.md`、`testing.md`。

## 不适用场景 (Non-Applicable Scenarios)

- **不用于**替代具体制作阶段本身（QA 技能只做审计与裁决，不直接执行建模、减面或绑定修改）。
- **不用于**绕过或禁用 `safe_mode`、AST 检验或许可证门禁。
