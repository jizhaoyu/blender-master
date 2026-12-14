# 人体物理模拟与引擎运行时规格指南 (`PHYSICS_GUIDE.md`)

`game_character/physics_engine/` 在设计上严格区分 **Blender 离线模拟/烘焙** 与 **目标游戏引擎实时物理规格**，防止将离线预览结果误当作 UE5/Unity 实时运行表现。

---

## 1. 强边界：`BLENDER_OFFLINE` vs `ENGINE_RUNTIME_SPEC`

每一个由 `physics_engine` 生成的配置、报告或 JSON 产物均强制带有 `simulation_domain` 字段，并由 `validate_simulation_domain_tags()` 校验：

| `simulation_domain` | 含义与运行位置 | 声明说明 (`domain_disclaimer`) |
|---|---|---|
| `BLENDER_OFFLINE` | 在 Blender 5.3.1 后台进程内执行的布料/发丝代理 `CLOTH` 缓存、关节 ROM 约束、BVH 穿插检测、重心与地面接触检查 | 仅用于离线物理预览、静态穿插审查与烘培参考，**不等价于** UE5 Chaos/PhysX 或 Unity 实时物理 |
| `ENGINE_RUNTIME_SPEC` | 声明式运行时参数文件（`cloth_runtime_spec`、`hair_runtime_spec`、`ragdoll_spec.json`、`anim_physics_blend.json`） | 仅作为导入 UE5/Unity 后的配置规格说明，实时解算必须在目标引擎内执行 |

---

## 2. Blender 离线模拟与几何 QA (`BLENDER_OFFLINE`)

1. **布料离线模拟（`setup_and_bake_cloth` / `ClothOfflineConfig`）**：
   - 对指定服装网格（如 `Cloth_Jacket_Tunic`）配置 `CLOTH` 修改器、固定顶点组（`cloth_pin`）、人物素体 `COLLISION` 修改器与可选 `WIND` 力场。
   - 步进模拟帧（默认 `1..18`），定量核验自由区域产生有限非零形变（`min_free_displacement_m`）且锚点区域保持稳定（`max_pin_drift_m`）。
2. **发丝/发片代理模拟（`setup_and_bake_hair_proxy` / `HairProxyOfflineConfig`）**：
   - 对 `Hair_Physics_Proxy` 或发片代理应用独立 `CLOTH` + `hair_pin` 固定组与头颈碰撞，验证发梢摆动幅度有限且不发生数值爆炸。
3. **解剖学关节活动度限制（`apply_humanoid_joint_constraints` / `DEFAULT_HUMANOID_ROM_LIMITS`）**：
   - 为膝、肘、脊柱（`spine_01..03`）、颈/头、肩/髋等骨骼添加 `LOCAL` 空间的 `LIMIT_ROTATION` 约束，限制过伸或反关节旋转。
4. **多帧穿插检测（`check_joint_interpenetration`）**：
   - 使用 `mathutils.bvhtree.BVHTree` 在多帧姿态（如第 `1, 5, 10` 帧）下检测衣物/肢体与躯干之间的网格穿插深度与穿透面数量。
5. **重心与地面接触检测（`check_com_and_ground_contact`）**：
   - 估算角色总质量（默认 `70.0 kg`）分布质心（CoM）水平投影是否落在双足支撑多边形（Support Polygon）范围内，并核查足底与 `ground_z_m = 0.0` 接触偏差。

---

## 3. 引擎运行时物理与 Ragdoll 规格 (`ENGINE_RUNTIME_SPEC`)

1. **Ragdoll 碰撞胶囊体生成（`generate_ragdoll_capsules` -> `ragdoll_spec.json`）**：
   - 在 Blender 中依据骨骼段自动生成 `PHYS_*` 胶囊代理（如 `PHYS_pelvis`、`PHYS_spine_03`、`PHYS_head`、`PHYS_thigh_l/r` 等）并写入精确半径、半长、局部偏移、质量分配与约束锥角；
   - `export_engine` 在导出游戏资产（FBX/GLB/USD）时自动过滤 `PHYS_*`、`WGT-*`、`CTRL_*` 辅助对象，并将 `ragdoll_spec.json` 作为 `ue5_physics_asset_spec.json` / Unity Ragdoll 规格随包输出。
2. **布料与毛发运行时规格（`build_cloth_runtime_spec`、`build_hair_runtime_spec`）**：
   - 导出 UE5 Chaos Cloth 参数（`max_distance_cm`、`backstop_distance_cm`、`tether_stiffness`、碰撞胶囊引用）与 Unity Cloth / VRM SpringBone / MagicaCloth2 对应参数。
3. **动画-物理混合权重（`build_default_anim_physics_blend_profile` -> `anim_physics_blend.json`）**：
   - 定义不同身体部位在常规动作、受击（`HitReaction`）与死亡（`Death`）状态下的 Kinematic / Ragdoll 混合权重曲线。
