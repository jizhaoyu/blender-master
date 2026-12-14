---
name: character-physics
description: Configure Blender offline cloth/hair proxy simulations, anatomical joint rotation limits, interpenetration and center-of-mass checks, and generate ENGINE_RUNTIME_SPEC Ragdoll capsule specs (PHYS_*) with strict BLENDER_OFFLINE vs ENGINE_RUNTIME_SPEC domain tagging.
---

# 游戏角色离线物理与引擎物理规格 (`character-physics`)

> 发现与兼容：本技能由 Antigravity 通过 `.agents/skills/character-physics/SKILL.md` 发现，强制贯彻 `AGENTS.md` 第 8 条“区分 Blender 离线模拟与实时引擎模拟”。

## 调用条件 (Call Conditions)

- 触发场景：角色已完成服装分离建模与骨骼绑定，需要验证离线布料/毛发悬垂形变、解剖关节活动范围（ROM）、质心着地平衡，并生成 UE5 Physics Asset / Unity Ragdoll 胶囊规格时。

## 输入与输出数据契约 (I/O Data Contracts)

- **输入契约**：
  - `game_character/schemas/models.py::CharacterProject.physics_offline`（`PhysicsSpec`，`simulation_domain="BLENDER_OFFLINE"`）。
  - `game_character/schemas/models.py::CharacterProject.physics_runtime_spec`（`PhysicsSpec`，`simulation_domain="ENGINE_RUNTIME_SPEC"`）。
  - `checkpoints/character_rigged.blend` 或 `character_animated.blend`。
- **输出契约**：
  - `checkpoints/character_physics.blend`：含 `CLOTH` 修改器 + 固定钉组（Pin Group）+ 身体 `COLLISION` 修改器 + 可选风场 + 关节 `LIMIT_ROTATION` + `PHYS_*` 胶囊碰撞体。
  - `exports/ragdoll_spec.json`（显式标记 `simulation_domain="ENGINE_RUNTIME_SPEC"`）及离线物理形变审计 `QAReport`（显式标记 `simulation_domain="BLENDER_OFFLINE"`）。

## 分步执行流程 (Step-by-Step Workflow)

1. 加载 `CharacterProject`，强制校验 `physics_offline.simulation_domain == "BLENDER_OFFLINE"` 与 `physics_runtime_spec.simulation_domain == "ENGINE_RUNTIME_SPEC"`。
2. 在无头 Blender 5.3.1 中为独立服装/披风挂载 `CLOTH` 修改器与肩/腰钉固顶点组，为身体素体挂载 `COLLISION` 修改器（可选风力场），并为毛发生成离线物理代理；步进帧数并定量校验产生**有限且非零的真实顶点形变**。
3. 为膝、肘、脊柱、颈部配置解剖学合理角度的 `LIMIT_ROTATION` 关节约束，检查关键动作姿态下的关节穿插、质心投影与地面接触稳定性。
4. 沿变形骨骼生成标准化 `PHYS_*` Ragdoll 刚体胶囊碰撞体与引擎动画-物理混合规格，输出 `exports/ragdoll_spec.json`（供 UE5 Physics Asset / Unity Ragdoll 使用）。
5. 写入带清晰 `simulation_domain` 标签的 `QAReport` 与阶段检查点；禁止把 Blender 离线布料结果宣称为 UE5 Chaos 或 Unity Cloth 实时运行态结果。

## 错误处理与断点恢复 (Error Handling & Recovery)

- **物理域混淆阻断**：任何试图将离线缓存标为 `ENGINE_RUNTIME_SPEC` 或省略 `simulation_domain` 字段的行为均被 Pydantic Schema 拦截。
- **模拟发散或零形变**：检测到 `NaN` 顶点位置或布料全帧零位移时标记 `FAIL`，检查钉固组与碰撞间距并恢复前置 `.blend`。
- **服装未分离**：若衣物与人体错误合并为单网格，拒绝挂载局部布料模拟并回退提示先修复建模分离度。

## 测试与验证命令 (Verification Command)

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v tests/test_physics_and_export.py -k "physics or ragdoll or cloth"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## 依赖与许可证说明 (Dependencies & License Notes)

- 依赖：Blender 5.3.1 内置布料/碰撞/刚体约束模块、`game_character/physics_engine/`。
- 许可说明（`docs/MODEL_LICENSE_AUDIT.md`）：纯 Blender 内置物理 + 自研 JSON 规格，零专有商业物理中间件依赖。

## 不适用场景 (Non-Applicable Scenarios)

- **不用于**替代 UE5 Chaos 或 Unity Cloth 在目标游戏引擎中的最终实时性能调优（本技能仅交付离线验证与引擎参数规格）。
- **不用于**生成角色动作关键帧或表情 Blendshapes（请调用 `character-animation`）。
- **不用于**资产导出格式转换与重导入验真（请调用 `game-asset-export`）。
