---
name: character-animation
description: Generate procedural Blender 5.3.1 keyframe animations for all 14 required game actions (Idle through Death), verify cyclic loop continuity and Root Motion, author ARKit-compatible facial Blendshapes/visemes, and export state-machine JSON.
---

# 游戏角色动作与表情动画 (`character-animation`)

> 发现与兼容：本技能由 Antigravity 通过 `.agents/skills/character-animation/SKILL.md` 发现，专为 Blender 5.3.1 Slotted Actions API 设计。

## 调用条件 (Call Conditions)

- 触发场景：角色已完成骨骼绑定与权重审计（`character-rigged.blend`），需要批量生成游戏动作库、Root Motion、状态机转换表及面部 Blendshapes/口型表情动画时。

## 输入与输出数据契约 (I/O Data Contracts)

- **输入契约**：
  - `game_character/schemas/models.py::AnimationConfig`（`schemas/animation_config.json`）：读取 `fps`、`root_motion_enabled`、14 类动作列表（`REQUIRED_GAME_ACTIONS`：`Idle`、`Walk`、`Run`、`Sprint`、`Jump`、`Fall`、`Landing`、`Attack`、`HitReaction`、`Dodge`、`Roll`、`Crouch`、`Climb`、`Death`）、`facial_blendshapes`（`REQUIRED_FACIAL_BLENDSHAPES`）及 `state_machine_transitions`。
- **输出契约**：
  - `checkpoints/character_animated.blend`：包含全部 Action 数据块（兼容 Blender 5.3.1 `action.slots` / `action.layers`）及头部网格 Shape Keys。
  - `exports/animation_state_machine.json`、预览渲染帧（`renders/anim_*.png`）及动画质量 `QAReport`（循环首尾连续性、非 NaN 变换、Root 位移检查、Blendshape 审计）。

## 分步执行流程 (Step-by-Step Workflow)

1. 读取 `schemas/animation_config.json`，在 Blender 5.3.1 中探明 `bpy.types.Action` 槽位（`action.slots` / `action.layers` / `keyframe_insert`），严禁盲写旧版 `action.fcurves`。
2. 逐一生成全部 14 类程序化动作关键帧轨道；对移动/跃迁动作按 `root_motion` 开关在 `root` 骨骼写入真实根位移，并生成非循环动作的起止帧包络。
3. 对循环动作（`Idle`、`Walk`、`Run`、`Sprint`、`Crouch`、`Climb`）校验首尾帧骨骼四元数/位置连续性误差。
4. 在头部网格构建标准面部 Shape Keys（`Basis`、`eyeBlinkLeft`、`eyeBlinkRight`、`jawOpen`、`mouthSmileLeft`、`mouthSmileRight`、`mouthFrownLeft`、`mouthFrownRight`、`browInnerUp`、`mouthFunnel`、`mouthPucker` 与视位 `viseme_AA`/`viseme_OH`/`viseme_EE`），并生成表情/口型演示动作轨道。
5. 导出动画状态机转换 JSON，渲染动作预览帧，执行非 NaN 变换与帧范围检查后写入 `QAReport` 与检查点。

## 错误处理与断点恢复 (Error Handling & Recovery)

- **Blender 5.3 Action API 异常**：所有曲线操作经适配层封装 `action.slots` / `layers`，避免 `AttributeError: 'Action' object has no attribute 'fcurves'`。
- **循环跳变或 NaN 骨骼变换**：检测到循环首尾差超阈值或 `NaN` 矩阵时标记 `FAIL` 并保留前置 `character_rigged.blend` 供回滚重算。
- **缺少面部网格**：若输入模型无独立头部网格，记录具体报错并阻断 Blendshape 阶段，不伪造通过。

## 测试与验证命令 (Verification Command)

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v tests/test_rigging_and_animation.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## 依赖与许可证说明 (Dependencies & License Notes)

- 依赖：Blender 5.3.1（`bpy`）、`game_character/animation_engine/`。
- 许可说明（`docs/MODEL_LICENSE_AUDIT.md`）：全部程序化关键帧与 Shape Keys 为自研算法生成，零第三方动捕数据库版权风险。

## 不适用场景 (Non-Applicable Scenarios)

- **不用于**初始绑定骨架或调整蒙皮权重（请调用 `character-rigging`）。
- **不用于**多帧人脸照片的永久身份建模（请调用 `face-identity-reconstruction`）。
- **不用于**布料/毛发物理模拟或引擎导出重导入验真（请调用 `character-physics` 与 `game-asset-export`）。
