---
name: character-materials
description: Author Principled BSDF PBR materials, manage per-part material slots, bake high-to-low Normal and AO textures via Cycles (GPU OPTIX/CUDA with CPU safe fallback), and verify UV coverage and texture resolution budgets.
---

# 游戏角色 PBR 材质与贴图烘焙 (`character-materials`)

> 发现与兼容：本技能由 Antigravity 通过 `.agents/skills/character-materials/SKILL.md` 发现，与 `character-retopology` 协同完成 `game_character/optimization/` 材质与烘焙闭环。

## 调用条件 (Call Conditions)

- 触发场景：角色具备可用 UV 层（`UVMap`）与独立服装/身体网格后，需要构建标准化 `PrincipledBSDF` 材质、分配独立材质槽或从高模向游戏低模烘焙法线（Normal）与环境光遮蔽（AO）贴图。

## 输入与输出数据契约 (I/O Data Contracts)

- **输入契约**：
  - `game_character/schemas/models.py::HumanProfile.materials`（`schemas/human_profile.json` 中的 `list[MaterialSpec]`）：目标颜色、金属度、粗糙度、贴图分辨率（`texture_resolution`）与 `uv_layer`。
  - `game_character/schemas/models.py::CharacterProject.quality_tier`（`schemas/character_project.json` 决定贴图分辨率上限与最大材质槽预算）。
  - 高低模 `.blend` 检查点文件。
- **输出契约**：
  - 烘焙后的 PNG 贴图集（`*_normal.png`、`*_ao.png`、`*_albedo.png`）及更新的 `MaterialSpec.maps` 路径映射。
  - `checkpoints/character_textured.blend`（全部材质槽已关联有效 `PrincipledBSDF` 节点树与相对/打包纹理）。
  - `QAReport`（记录贴图分辨率、通道完整性与材质槽合规状态）。

## 分步执行流程 (Step-by-Step Workflow)

1. 读取 `HumanProfile.materials` 与 `QualityTier` 预算，校验材质槽数量及目标贴图分辨率（测试/预览模式可用 `256x256`，生产模式按分级 `512`~`4096`）。
2. 在无头 Blender 5.3.1 中为身体、面部/眼球、毛发发片与各分离服装网格创建独立 `PrincipledBSDF` 材质槽；避免按本地化中文名称查找节点端口。
3. 探测可用 Cycles 计算后端（优先 `OPTIX` / `CUDA`，不可用或轻量快速测试时安全回退至 `CPU`）。
4. 创建图像数据块并执行高模到低模（或同模自烘焙）的 `NORMAL`（切线空间）与 `AO` 烘焙，将贴图以 UTF-8 安全路径保存至隔离工作区 `exports/textures/` 或 `renders/textures/`。
5. 将烘焙贴图接入对应材质节点的 `Normal Map` / `Base Color` / `AO` 混合通路，检查图像像素非全零/无 NaN，保存检查点并记录 `QAReport`。

## 错误处理与断点恢复 (Error Handling & Recovery)

- **GPU 烘焙超时或显存不足（8 GB 限制）**：自动降级采样数或切换 `CPU` 回退模式重试，并在日志中记录实际执行设备。
- **缺失 UV 或全黑贴图**：烘焙前预检 `uv_layers`，烘焙后统计图像标准差，若为全黑/全常值立即标 `FAIL` 并定位射线投射距离（`cage_extrusion`）问题。
- **跨机路径断裂防护**：使用相对工作区路径或显式打包图像，禁止硬编码本机 C 盘绝对路径。

## 测试与验证命令 (Verification Command)

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v tests/test_modeling_and_optimization.py -k "bake or material"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## 依赖与许可证说明 (Dependencies & License Notes)

- 依赖：Blender 5.3.1 Cycles（OPTIX/CUDA/CPU）、`Pillow` / `numpy` 像素检查。
- 许可说明（`docs/MODEL_LICENSE_AUDIT.md`）：自研程序化贴图与烘焙输出完全归创作者所有；若引入第三方 PBR 纹理库须单独核验 CC0/CC-BY 协议。

## 不适用场景 (Non-Applicable Scenarios)

- **不用于**修复非流形网格或展开缺失的 UV（请先调用 `character-retopology`）。
- **不用于**制作面部表情形态键或骨骼权重（请调用 `character-rigging` 与 `character-animation`）。
- **不用于**纯工作台泥塑轮廓精度对比（`blender-precision-control/` 默认使用 `BLENDER_WORKBENCH`）。
