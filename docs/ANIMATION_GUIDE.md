# 骨骼绑定、动作库与面部表情指南 (`ANIMATION_GUIDE.md`)

`game_character/animation_engine/` 负责在 Blender 5.3.1 中为游戏角色构建双引擎兼容变形骨架、IK/FK 约束、蒙皮权重审计、14 类游戏动作程序化生成以及面部 Shape Keys（Blendshapes）动画。

---

## 1. Blender 5.3.1 Slotted Action API 兼容性

Blender 5.x 将 `Action.fcurves` 迁移至**分层插槽（Slotted Actions）**架构，直接访问 `action.fcurves` 会触发 `AttributeError`。`game_character/animation_engine/blender_rig_anim.py` 通过以下封装统一兼容：

- `ensure_slotted_action(action, target_id)`：创建并绑定 `ActionSlot`、`ActionLayer` 与 `ActionKeyframeStrip`，获取 `strip.channelbag(slot, ensure=True)`。
- `get_action_fcurves(action, slot=None)`：从 `action.layers -> strip.channelbag(slot).fcurves` 安全读取 F-Curves。

---

## 2. 游戏变形骨架与双引擎映射 (`skeleton_spec.py`)

### 2.1 标准层级结构

标准变形骨架（`build_humanoid_skeleton_spec`）以米为单位、Z-up、面向 `-Y`：

- `root`（`use_deform=False`，可选承载 Root Motion）
  - `pelvis` -> `spine_01` -> `spine_02` -> `spine_03` -> `neck_01` -> `head`
  - 上肢（左/右 `_l` / `_r`）：`clavicle_*` -> `upperarm_*` -> `lowerarm_*` -> `hand_*` + 三段式五指骨骼（`thumb/index/middle/ring/pinky_01..03_*`）
  - 下肢（左/右 `_l` / `_r`）：`thigh_*` -> `calf_*` -> `foot_*` -> `ball_*`

### 2.2 UE5 / Unity / Rigify 映射与会话级 Rigify 适配

- `export_retarget_mapping_json` 导出三套映射表：
  - `get_ue5_mannequin_mapping()`：对齐 UE5 Mannequin 命名
  - `get_unity_humanoid_mapping()`：对齐 Unity `HumanDescription` 骨骼名
  - `get_rigify_def_to_game_mapping()`：Rigify `DEF-*` 变形骨到游戏骨骼映射
- `enable_rigify_session()` 仅在当前 Blender `--factory-startup` 会话内临时启用 `rigify`（**不调用 `save_userpref`**），并通过 `build_rigify_game_adapter()` 对齐骨骼规范。

---

## 3. IK/FK 约束、自动权重与定量绑定审计

1. **IK/FK 控制器（`setup_ik_fk_constraints`）**：生成手部与脚部 IK 目标及肘/膝极向量（Pole Target）控制骨，配置双链 `IK` 约束。
2. **自动蒙皮与回退（`bind_meshes_with_auto_weights`）**：
   - 优先尝试 Blender `ARMATURE_AUTO`（Bone Heat）；
   - 若因局部网格拓扑/分离部件导致 Bone Heat 产生未绑定顶点，自动触发 `ARMATURE_ENVELOPE` 与最近变形骨距离回退分配；
   - 执行 **单顶点最多 4 骨骼影响数裁剪（max 4 influences clamp）** 与权重归一化（权重和 = `1.0`）。
3. **绑定审计报告（`audit_rig` -> `RigAuditReport`）**：
   - 核查必须变形骨完整性、父子层级正确性、IK 设置、`unweighted_vertices == 0`、`max_weights_per_vertex <= 4`、非归一化顶点数为 `0` 以及左右对称误差（`get_symmetry_pairs`）。

---

## 4. 14 类游戏动作与状态机导出 (`action_spec.py`)

`REQUIRED_GAME_ACTIONS` 完整覆盖 14 个核心动作：

| 类别 | 动作名 | 循环 (`cyclic`) | Root Motion |
|---|---|---|---|
| 待机与移动 | `Idle`, `Walk`, `Run`, `Sprint` | 是 | `Walk`/`Run`/`Sprint` 支持 |
| 跳跃与落体 | `Jump`, `Fall`, `Landing` | `Fall` 是 / 其余否 | `Jump` 支持 |
| 战斗与受击 | `Attack`, `HitReaction` | 否 | 可选（`Attack` 支持） |
| 闪避与姿态 | `Dodge`, `Roll`, `Crouch`, `Climb`, `Death` | `Crouch` 是 / 其余否 | `Dodge`/`Roll`/`Climb` 支持 |

- **循环连续性检查（`audit_action_clip`）**：验证周期性动作首尾帧关键骨骼旋转/位移连续性、无 `NaN` 变换、有效帧范围及 `root` 骨骼位移，输出 `AnimationQAReport`。
- **Root Motion 开关**：通过 `RigAndAnimationConfig.root_motion_enabled` 控制是否将位移写入 `root` 骨骼或保留在原地。
- **状态机过渡图**：`build_state_machine_spec` / `export_state_machine_json` 导出动作混合时间（`blend_duration_s`）、打断优先级（`priority`/`interruptible`）与合法过渡边。
- **预览渲染**：`render_action_preview` 使用 `BLENDER_EEVEE` 输出动作预览 PNG（如 `anim_walk.png`）。

---

## 5. 面部 Shape Keys（Blendshapes）与口型动画

`REQUIRED_FACIAL_SHAPE_KEYS` 包含 14 个 ARKit/口型兼容基线通道：

- 基础：`Basis`
- 眼眉与嘴部表情：`eyeBlinkLeft`, `eyeBlinkRight`, `jawOpen`, `mouthSmileLeft`, `mouthSmileRight`, `mouthFrownLeft`, `mouthFrownRight`, `browInnerUp`, `mouthFunnel`, `mouthPucker`
- 口型 Viseme：`viseme_AA`, `viseme_OH`, `viseme_EE`

`build_facial_shape_keys` 会在 `Head_Base`（或主网格）上建立上述形态键；`generate_facial_animation_clip` 生成包含表情与口型的测试动画轨；`audit_facial_blendshapes` 核查通道完备性与非零形变幅度，输出 `BlendshapeAuditReport`。

---

## 6. 多部件 `.blend` 桥接 (`source_blend`)

在完整管线中，`RigAndAnimationConfig(source_blend=...)` 支持直接打开 `modeling_engine` / `optimization` 生成的多网格 `.blend`，自动识别 `Body_Base`、`Head_Base`、`Character_LOD0`、`Cloth_*`、`Armor_*`、`Leather_*`、`Hair_*`（排除 `PHYS_*`、`WGT-*`、`CTRL_*`），统一绑定至同一套游戏骨架并生成面部 Shape Keys。
