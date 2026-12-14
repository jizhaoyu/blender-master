---
name: game-asset-export
description: Export game-ready character packages to UE5 and Unity (.fbx, .glb, .usdc, .blend) with coordinate/scale adaptation and mandatory fresh-Blender re-import verification auditing scale, orientation, bones, skin weights, animations, morph targets, materials, and LODs.
---

# 游戏资产导出与重导入验真 (`game-asset-export`)

> 发现与兼容：本技能由 Antigravity 通过 `.agents/skills/game-asset-export/SKILL.md` 发现，严禁“只导出不重导入验证”的虚假交付。

## 调用条件 (Call Conditions)

- 触发场景：角色已完成建模、拓扑/LOD、UV/PBR 材质、骨骼绑定、动作/Blendshapes 与物理规格准备，需要向 **Unreal Engine 5**、**Unity** 或通用 **USD/glTF/.blend** 管线交付最终资产时。

## 输入与输出数据契约 (I/O Data Contracts)

- **输入契约**：
  - `game_character/schemas/models.py::ExportConfig`（`schemas/export_config.json`）：读取 `targets`（`UE5` / `Unity` / `Blender` 导出参数：`file_format`、`axis_forward`、`axis_up`、`unit_scale`）、`lod_levels`、`require_reimport_verification=True` 与 `reimport_checks`。
  - 源检查点 `.blend` 及关联贴图、`ragdoll_spec.json`、`animation_state_machine.json`。
- **输出契约**：
  - `exports/` 下的目标交付文件（`.fbx`、`.glb`、`.usdc`/`.usd`、`.blend`）。
  - `ExportVerificationReport`（`QAReport` 写入 `export_config.json.last_verification_report` 与 `character_project.json`）：由**全新无头 Blender 进程重导入导出文件**后产生的实测核验结论（`PASS`/`FAIL`）。

## 分步执行流程 (Step-by-Step Workflow)

1. 读取 `schemas/export_config.json`，探测 Blender 5.3.1 的 `bpy.ops.export_scene.fbx`、`gltf`、`bpy.ops.wm.usd_export` 实际参数签名，按 `UE5` / `Unity` 剖面设置朝向、尺度与动画/形态键/LOD 开关。
2. 打包或相对化纹理资源，清理临时辅助对象后导出目标 `.fbx`、`.glb`、`.usdc` 及归档 `.blend`（确保不覆盖已有时间戳/非覆盖保护输出）。
3. **强制执行重导入验真（`verify_export.py`）**：
   - 拉起全新 `--background --factory-startup --disable-autoexec --python-exit-code 1` Blender 5.3.1 进程；
   - 分别重新导入生成的 `.fbx` 与 `.glb`；
   - 逐项核验：尺度与身高边界、坐标轴朝向、Armature 与骨骼数量、蒙皮顶点组完整性、导入动画轨道数量与帧长、Shape Keys / Morph Targets 存在性、材质槽及 `LOD0-LOD3` 对象。
4. 生成结构化 `ExportVerificationReport`，全部必检项通过方允许标记 `PASS` 并完结交付阶段。

## 错误处理与断点恢复 (Error Handling & Recovery)

- **重导入丢骨骼/丢形态键/尺度错乱（`FAIL`）**：立即阻断交付标记，输出缺失项清单（如 FBX 导出 `apply_scale_options` 或 Shape Key 修改器未应用冲突），保留现场以便针对性修复参数后重导。
- **跨机外部路径断裂**：导出阶段检查图像纹理是否存在未打包的本地绝对路径引用，存在则阻断或自动相对化拷贝至 `exports/textures/`。
- **禁止跳步声明**：`require_reimport_verification=True` 时绝不允许跳过重导入子进程而宣称导出成功。

## 测试与验证命令 (Verification Command)

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v tests/test_physics_and_export.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## 依赖与许可证说明 (Dependencies & License Notes)

- 依赖：Blender 5.3.1 内置插件 `io_scene_fbx`、`io_scene_gltf2`、`wm.usd_export`、`game_character/export_engine/`。
- 许可说明（`docs/MODEL_LICENSE_AUDIT.md`）：导出的 `.fbx`/`.glb`/`.usd` 资产完全可商用交付至 UE5/Unity（前提是上游未使用非商用权重如 SMPL-X/FLAME/DECA）。

## 不适用场景 (Non-Applicable Scenarios)

- **不用于**修复网格非流形或骨骼未归一化权重（请回退 `character-retopology` 或 `character-rigging`）。
- **不用于**生成角色概念设计或三维人体重建（请调用 `game-character-design` 或 `human-reconstruction`）。
- **不用于**离线布料形变测试（请调用 `character-physics`）。
