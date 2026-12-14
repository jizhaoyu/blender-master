# Phase 7 阶段报告 — 游戏骨骼绑定、14 类动作库与面部 Blendshapes

- **状态**：已完成 (`PASS` — `tests/test_rigging_and_animation.py` 5/5 实测通过)

## 1. 交付清单

- [`game_character/animation_engine/__init__.py`](../../game_character/animation_engine/__init__.py)
- [`game_character/animation_engine/skeleton_spec.py`](../../game_character/animation_engine/skeleton_spec.py)：标准游戏变形骨架（`root` -> `pelvis` -> `spine_01..03` -> `neck_01` -> `head`、`clavicle/upperarm/lowerarm/hand` + 三段式五指、`thigh/calf/foot/ball`）、UE5 Mannequin / Unity Humanoid / Rigify `DEF-*` 映射与 `export_retarget_mapping_json`、对称骨对检查与 `RigAuditReport`
- [`game_character/animation_engine/action_spec.py`](../../game_character/animation_engine/action_spec.py)：全部 14 类游戏动作程序化规格（`Idle`、`Walk`、`Run`、`Sprint`、`Jump`、`Fall`、`Landing`、`Attack`、`HitReaction`、`Dodge`、`Roll`、`Crouch`、`Climb`、`Death`）、循环连续性约束、Root 位移、状态机导出 `export_state_machine_json`、14 通道面部 `REQUIRED_FACIAL_SHAPE_KEYS`、`AnimationQAReport` 与 `BlendshapeAuditReport`
- [`game_character/animation_engine/blender_rig_anim.py`](../../game_character/animation_engine/blender_rig_anim.py)：
  - Blender 5.3.1 Slotted Actions 兼容层（`ensure_slotted_action`、`get_action_fcurves`）
  - 骨架构建与 IK/FK 约束（`create_game_armature`、`setup_ik_fk_constraints`）、会话级 Rigify 适配（`enable_rigify_session` / `build_rigify_game_adapter`）
  - `bind_meshes_with_auto_weights`（Bone Heat + Envelope/Distance 回退 + 4 影响裁剪与归一化）
  - 支持 `source_blend` 自动发现外部角色多部件网格（`_discover_character_meshes` 排除 `PHYS_*`/`WGT-*`/`CTRL_*`/`Character_HighPoly`）并自适应身高与 Z 偏移
  - 面部 Shape Keys 构建、表情/口型关键帧剪辑与 Eevee 预览渲染
- [`game_character/animation_engine/pipeline.py`](../../game_character/animation_engine/pipeline.py)：`RigAndAnimationConfig`、`RigAndAnimationResult`、`run_rig_and_animation_pipeline`
- [`tests/test_rigging_and_animation.py`](../../tests/test_rigging_and_animation.py)

## 2. 实测验证结果

- 初始 Wave 1：`pytest -v tests/test_rigging_and_animation.py` -> **4 passed in 3.46s**。
- Wave 2 前置升级（新增 `source_blend` 多部件绑定 + 移除未使用变量 `rigify_idx` + 新增 `test_blender_source_blend_multi_mesh_rigging_and_blendshapes`）：`pytest -v tests/test_rigging_and_animation.py` -> **5 passed in 6.21s**（0 failed, 0 skipped）。
