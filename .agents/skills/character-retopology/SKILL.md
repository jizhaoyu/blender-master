---
name: character-retopology
description: Optimize character meshes for game budgets (Mobile/Indie/AA/AAA), enforce quad-dominant manifold topology, generate UV maps within [0,1]^2, produce monotonically decreasing LOD0-LOD3 chains, and emit quantitative topology QA reports.
---

# 游戏角色重拓扑与 LOD 优化 (`character-retopology`)

> 发现与兼容：本技能由 Antigravity 通过 `.agents/skills/character-retopology/SKILL.md` 发现，服务于 `MODE_A` / `MODE_B` 下游与 `MODE_C_GAME_PRODUCTION` 核心资产化入口。

## 调用条件 (Call Conditions)

- 触发场景：需要将高精雕塑或程序化角色网格转换为符合目标平台（`Mobile` / `Indie` / `AA` / `AAA`）面数与流形规范的游戏低模及多级 `LOD` 链时。
- 前置条件：存在源角色 `.blend` 资产且已在 `CharacterProject.quality_tier` 指定目标质量等级。

## 输入与输出数据契约 (I/O Data Contracts)

- **输入契约**：
  - `game_character/schemas/models.py::CharacterProject`（`schemas/character_project.json`）：读取 `quality_tier`（`QualityTier`）、角色级别（Hero/NPC）及上阶段 `checkpoints/*.blend`。
  - `game_character/schemas/models.py::ExportConfig`（`schemas/export_config.json`）：读取 `lod_levels`（默认 4 级：`LOD0`..`LOD3`）。
- **输出契约**：
  - `checkpoints/character_optimized.blend`：含 `*_LOD0` 至 `*_LOD3` 网格与 `[0,1]^2` 合规 UV 层。
  - `QAReport`：定量包含 `tri_count`、`vert_count`、`quad_ratio`、`non_manifold_edges`、`degenerate_faces`、`material_slots`、`uv_layers` 及对应 `QualityTier` 预算的 `PASS`/`WARN`/`FAIL` 判定。

## 分步执行流程 (Step-by-Step Workflow)

1. 调用 `game_character/optimization/budgets.py` 根据 `QualityTier`（`Mobile` / `Indie` / `AA` / `AAA`）、角色级别与视距动态计算三角面、顶点数、材质槽与贴图预算（禁止单硬编码阈值）。
2. 在无头 Blender 5.3.1 中加载输入 `.blend`，对素体、头部与分离服装部件执行拓扑审计：统计四边面占比、检测并修复非流形边与退化面。
3. 为目标游戏低模执行 `smart_project` 或结构化 UV 展开至 `UVMap` 层，核验全部 UV 岛位于 `[0, 1]^2` 安全边界且覆盖率达标。
4. 按预算依次生成 `*_LOD0`、`*_LOD1`、`*_LOD2`、`*_LOD3` 多级细节模型，强制验证三角面数严格单调递减（`LOD0 > LOD1 > LOD2 > LOD3 > 0`）。
5. 生成结构化优化 `QAReport` JSON 并更新 `character_project.json` 检查点；若发现高模未减面即超出预算或存在非流形错误，标记 `FAIL` 并拦截下游导出。

## 错误处理与断点恢复 (Error Handling & Recovery)

- **预算超限（`FAIL`）**：当 `LOD0` 面数或 `material_slots` 超过所选 `QualityTier` 上限时，输出具体超标部件与建议减面比例，禁止静默放行。
- **非单调 LOD 错误**：若 `Decimate` 导致某级 LOD 退化为零面或与上级面数持平，立即报错回滚至 `checkpoints/character_modeled.blend`。
- **UV 越界/缺失**：缺少 `UVMap` 或 UV 越出 `[0,1]^2` 时触发自动重展开或报告 `FAIL`。

## 测试与验证命令 (Verification Command)

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v tests/test_modeling_and_optimization.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## 依赖与许可证说明 (Dependencies & License Notes)

- 依赖：Blender 5.3.1（`bpy` / `bmesh` 减面与 UV 工具）、`game_character/optimization/`。
- 许可说明（`docs/MODEL_LICENSE_AUDIT.md`）：全部几何优化脚本在独立 Blender 子进程执行，产出低模网格归用户所有，无 GPL 传染风险。

## 不适用场景 (Non-Applicable Scenarios)

- **不用于**生成 PBR 贴图像素与 Principled BSDF 材质着色（请调用 `character-materials`）。
- **不用于**构建角色初始解剖形态或服装造型（请调用 `character-modeling`）。
- **不用于**刚体零件精度对比（请调用 `blender-precision-control/`）。
