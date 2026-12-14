---
name: character-modeling
description: Build anatomical quad-dominant humanoid bodies, detailed facial structures (eyeballs, eyelids, mouth cavity), separated clothing/armor/accessory meshes, and hair cards/curves inside headless Blender 5.3.1 with clay turnaround renders.
---

# Blender 游戏角色程序化建模 (`character-modeling`)

> 发现与兼容：本技能由 Antigravity 通过 `.agents/skills/character-modeling/SKILL.md` 发现；底层通过 `game_character/core/runner.py::BlenderRunner` 隔离执行，不改动 `blender-precision-control/` 传统单品入口。

## 调用条件 (Call Conditions)

- 触发场景：`MODE_A`（接续 `human-reconstruction` 输出的 `HumanProfile`）、`MODE_B`（接续 `game-character-design` 设定生成角色三维网格）或 `MODE_C`（补充分离式服装/发片部件）。
- 核心目标：在 Blender 5.3.1 中生成四边主导解剖素体、精细五官、分离服装集合与毛发/发片，并渲染泥塑多视角预览图。

## 输入与输出数据契约 (I/O Data Contracts)

- **输入契约**：
  - `game_character/schemas/models.py::HumanProfile`（`schemas/human_profile.json`）：读取 `body`（身高、三围比例、姿态 `T-Pose`/`A-Pose`）、`face.identity_shape`、`clothing.layers` 与 `clothing.hair_mode`。
  - `CharacterProject.cameras`（`CameraSpec` 列表：正/侧/背/斜视/面部特写）。
- **输出契约**：
  - `checkpoints/character_modeled.blend`：包含规范集合 `01_Body`、`02_Head_Face`、`03_Clothing`、`04_Hair`、`05_Cameras_Studio`。
  - `renders/` 下的泥塑三视图/特写 PNG（`front.png`、`side.png`、`back.png`、`oblique.png`、`face_closeup.png`）。
  - 更新 `character_project.json` 检查点与 `QAReport`（物体清单、水密/非合并服装核验）。

## 分步执行流程 (Step-by-Step Workflow)

1. 通过 `discover_blender()` 定位 Blender 5.3.1，确保无头参数为 `--background --factory-startup --disable-autoexec --python-exit-code 1`。
2. 调用 `game_character/modeling_engine/` 生成解剖比例人体素体（躯干、胸腔、肩背、腰臀、四肢、颈部与五指手掌），置于 `01_Body` 集合，脚底贴合 `Z = 0`（右手 Z-up，单位米）。
3. 在 `02_Head_Face` 构建精细面部子结构：眼眶、独立左右眼球、上下眼睑、鼻梁/鼻翼/鼻尖、唇部、口腔内腔与牙齿块、下颌骨与耳朵。
4. 按 `ClothingSpec.layers` 在 `03_Clothing` 生成**独立网格对象**（夹克、紧身衣、护甲板、靴子、手套、腰带等），严格保持 `separate_mesh_object=True` 且分配独立材质槽，严禁与素体硬合并。
5. 按预算在 `04_Hair` 生成 `blender_curves` 发丝或 UV 展开的游戏发片（`hair_cards`）及物理代理网格（`hair_proxy_mesh`）。
6. 在 `05_Cameras_Studio` 布置标准多视角相机，渲染泥塑三视图并调用 `BlenderRunner.reopen_verify_blend()` 重开验证 `.blend` 结构完整性。

## 错误处理与断点恢复 (Error Handling & Recovery)

- **脚本安全阻断**：所有外部或动态生成的 `bpy` 构建脚本必须先过 `inspect_builder_script`，违规立即中止并拒绝执行。
- **Blender 超时/崩溃恢复**：由 `BlenderRunner` 记录 `TIMEOUT` / `INVALID` 日志；保留 `checkpoints/` 内前置 `.blend`，使用 `TaskWorkspace.record_stage_failure` 记账后按新 `attempt` 重试。
- **禁止破坏原工程**：若基于已有 `.blend` 增量建模，先保存 `*-before.blend` 副本并在隔离 Scene/Collection 操作。

## 测试与验证命令 (Verification Command)

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v tests/test_modeling_and_optimization.py -k "modeling or clay"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## 依赖与许可证说明 (Dependencies & License Notes)

- 依赖：Blender 5.3.1（`bpy` / `bmesh` / `mathutils`，GPL-3.0 独立子进程调用，生成 `.blend` 模型数据无 GPL 传染）、`game_character.core`。
- 许可审计（见 `docs/MODEL_LICENSE_AUDIT.md`）：禁止未经授权导入闭源或非商用外部网格库（如未审查授权的商业扫描模型）。

## 不适用场景 (Non-Applicable Scenarios)

- **不用于**工业机械零件的布尔/截面公差建模（请使用 `blender-precision-control/`）。
- **不用于**降低面数、烘焙贴图或生成 `LOD0-LOD3`（请调用 `character-retopology` 与 `character-materials`）。
- **不用于**骨骼蒙皮或物理布料解算（请调用 `character-rigging` 与 `character-physics`）。
