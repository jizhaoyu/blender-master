---
name: character-rigging
description: Build game-engine compatible humanoid rigs (UE5 Mannequin and Unity Humanoid retarget maps), optional session-scoped Rigify bake adapter, hand/foot IK-FK constraints, normalized <=4-influence skin weights with zero unweighted vertices, and quantitative RigAuditReport.
---

# 游戏角色骨骼绑定与权重审计 (`character-rigging`)

> 发现与兼容：本技能由 Antigravity 通过 `.agents/skills/character-rigging/SKILL.md` 发现，调用 `game_character/animation_engine/` 执行；保持 `blender-precision-control/` 只读不受影响。

## 调用条件 (Call Conditions)

- 触发场景：角色低模（及分离式服装/头发）已完成优化，需要建立兼容 **Unreal Engine 5** 与 **Unity Humanoid** 的变形骨架、IK/FK 控制器、蒙皮权重归一化及 `RigAuditReport` 审计时。

## 输入与输出数据契约 (I/O Data Contracts)

- **输入契约**：
  - `game_character/schemas/models.py::SkeletonSpec`（`CharacterProject.skeleton` / `AnimationConfig.skeleton`）：`rig_type`（`game_humanoid` / `rigify_baked`）、`STANDARD_HUMANOID_BONES`、`ik_chains`、`max_influences_per_vertex=4`。
  - `checkpoints/character_optimized.blend`（或已完成建模+拓扑的 `.blend`）。
- **输出契约**：
  - `checkpoints/character_rigged.blend`：含 `Armature` 对象、完整变形骨骼层级、IK 目标与极向量控制、归一化权重顶点组。
  - `exports/retarget_bone_map.json`（UE5 Mannequin 与 Unity Humanoid 映射表）及 `RigAuditReport`（`QAReport`：骨骼数量、`unweighted_vertices == 0`、`max_weights_per_vertex <= 4`、左右对称性检查）。

## 分步执行流程 (Step-by-Step Workflow)

1. 读取 `AnimationConfig.skeleton`，在无头 Blender 5.3.1 中生成标准人形变形骨骼树：`root -> pelvis -> spine_01..03 -> neck_01 -> head`，双侧 `clavicle -> upperarm -> lowerarm -> hand`（含手指骨）及 `thigh -> calf -> foot -> ball`。
2. 若配置 `rig_type="rigify_baked"`，仅在当前会话调用 `addon_utils.enable('rigify')`（禁止保存用户全局偏好），生成控制骨架后烘焙回纯净游戏变形骨骼。
3. 为 `hand_l` / `hand_r` / `foot_l` / `foot_r` 配置 IK/FK 约束与极向量目标（Pole Targets）。
4. 对素体与独立服装网格执行自动蒙皮绑定（优先骨热绑定，对失败网格自动启用包络/近邻距离权重回退，确保零未绑定顶点）。
5. 执行权重归一化与每顶点最多 4 骨骼影响裁剪（`max_influences_per_vertex <= 4`），输出 `RigAuditReport` 与 UE5/Unity 重定向 JSON，并保存 `character_rigged.blend`。

## 错误处理与断点恢复 (Error Handling & Recovery)

- **骨热绑定失败（非流形或分离衣物常见）**：自动回退距离加权最近骨骼分配，严禁留下 `unweighted_vertices > 0`。
- **超 4 影响或未归一化顶点**：在导出审计中强制裁剪最小权重并重新归一化；若仍失败则标记 `FAIL` 并阻断下游动作/导出。
- **Rigify 污染全局偏好风险**：全程 `--factory-startup` 下会话级启用，不修改宿主 Blender 用户配置。

## 测试与验证命令 (Verification Command)

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v tests/test_rigging_and_animation.py -k "rig or weight"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## 依赖与许可证说明 (Dependencies & License Notes)

- 依赖：Blender 5.3.1（`bpy`、会话级内置 `rigify`）、`game_character/animation_engine/`。
- 许可说明（`docs/MODEL_LICENSE_AUDIT.md`）：Rigify 为 GPL-3.0 插件，仅于子进程中生成骨架数据；输出骨骼层级与蒙皮权重属于用户游戏资产，无云端上传（不依赖 Mixamo 在线服务）。

## 不适用场景 (Non-Applicable Scenarios)

- **不用于**生成 14 类游戏关键帧动作或口型动画（请调用 `character-animation`）。
- **不用于**布料模拟或 Ragdoll 刚体胶囊体生成（请调用 `character-physics`）。
- **不用于**无骨骼的静态刚体道具建模（请使用 `blender-precision-control/`）。
