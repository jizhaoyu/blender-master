# Animation & Physics Rule (`animation.md`)

## 1. 通用游戏人形骨架与权重约束

- 默认变形骨架层级遵循标准人形命名（`STANDARD_HUMANOID_BONES`）：`root -> pelvis -> spine_01..03 -> neck_01 -> head`，双臂 `clavicle -> upperarm -> lowerarm -> hand`（含可选手指骨），双腿 `thigh -> calf -> foot -> ball`。
- 必须同时输出 **UE5 Mannequin** 与 **Unity Humanoid** 重定向骨骼映射 JSON（`retarget_ue5_map`、`retarget_unity_map`）。
- 蒙皮权重绑定（自动骨热含包络/距离回退）完成后，必须执行权重归一化与**每顶点最多 4 骨骼影响（`max_influences_per_vertex <= 4`）裁剪**，并通过 `RigAuditReport` 验证**未蒙皮顶点数 == 0**。

## 2. 14 类标准游戏动作与面部 Blendshapes

- `AnimationConfig` (`animation_config.json`) 必须支持并可验证以下 14 类游戏动作：
  `Idle`、`Walk`、`Run`、`Sprint`、`Jump`、`Fall`、`Landing`、`Attack`、`HitReaction`、`Dodge`、`Roll`、`Crouch`、`Climb`、`Death`。
- **循环连续性与 Root Motion**：`CYCLIC_GAME_ACTIONS`（`Idle`、`Walk`、`Run`、`Sprint`、`Crouch`、`Climb`）必须验证首尾帧姿态连续性；移动/跳跃类动作需支持 `root` 骨骼上的 `Root Motion` 开关并导出状态机转换 JSON。
- **面部形态键**：头部分离网格必须构建标准 Blendshapes（含 `Basis`、`eyeBlinkLeft`、`eyeBlinkRight`、`jawOpen`、`mouthSmileLeft`、`mouthSmileRight`、`mouthFrownLeft`、`mouthFrownRight`、`browInnerUp`、`mouthFunnel`、`mouthPucker` 与视位 `viseme_AA`/`viseme_OH`/`viseme_EE`），并检查非 NaN 变换。

## 3. 物理模拟域严格隔离（`BLENDER_OFFLINE` vs `ENGINE_RUNTIME_SPEC`）

- 所有物理模块输出与 `PhysicsSpec` **必须显式标注 `simulation_domain`**：
  - `BLENDER_OFFLINE`：Blender 内 `CLOTH` 修改器、碰撞体、风场、发丝代理离线解算及有限非零形变验证。
  - `ENGINE_RUNTIME_SPEC`：UE5 Physics Asset（`PHYS_*` 胶囊体、`ragdoll_spec.json`、Chaos Cloth 参数）或 Unity Ragdoll/Cloth 配置规格。
- **严禁将 Blender 离线模拟结果宣称为 UE5 Chaos 或 Unity 实时物理引擎运行结果**。

## 4. 导出后强制重导入验真

每次导出 `.fbx` / `.glb` / `.usdc` 后，必须拉起全新 `--background --factory-startup --disable-autoexec` Blender 子进程重新导入导出文件，核验尺度身高边界、坐标轴朝向、骨架与骨骼数、蒙皮顶点组、动画轨道、Shape Keys/Morph Targets、材质槽及 LOD 对象，生成结构化 `ExportVerificationReport`（`PASS`/`FAIL`）。
