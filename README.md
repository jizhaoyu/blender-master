# Blender Master Ultimate — AI 游戏角色生产、三维人体重建与精度验证系统

**Blender Master Ultimate** 在完整保留 v1.0 [`blender-precision-control/`](blender-precision-control/)（17 个文件受 `MANIFEST.json` SHA256 只读保护）的基础上，构建了一套面向 **Windows 11 + Blender 5.3.1** 的模块化游戏角色全流程生产系统，支持 **参考图三维人体重建（MODE A）**、**文字/风格原创角色生成（MODE B）** 与 **已有 `.blend` 游戏资产化（MODE C）**。

---

## 核心能力与四大边界原则

1. **Blender 精准控制基础包（v1.0 原样保留，17/17 MANIFEST PASS）**：
   - 原有 Codex 技能 [`blender-precision-control/SKILL.md`](blender-precision-control/SKILL.md)、`blender_task.py`（后台执行 + `--emit-mcp`）与 `compare_projection.py`（轮廓/ROI/孔洞/Bundle 验收）保持零修改兼容。
2. **Antigravity 原生规则与模块化技能体系**：
   - [`.agents/rules/`](.agents/rules/architecture.md)（8 份工程、Blender、安全、测试规范）与 [`.agents/skills/`](.agents/skills/game-character-design/SKILL.md)（11 个单一职责技能），通过 `game_character/schemas/` 五大 Pydantic v2 契约串联。
3. **三维人体与面部重建 (`hrs/`)**：
   - 支持纯开源原生参数化人体（`NativeParametricBodyModel`）与面部模型（`NativeParametricFaceModel`），严格将面部解耦为共享 `identity_shape` 与逐视角 `expression` / `head_pose`，支持 6 项联合损失 + 7 阶段优化 + **强制留出视角评估**。
   - **严格分离 `PHOTO_REFERENCE` 与 `CONCEPT_REFERENCE`**：严禁将 AI 生图/概念原画当作摄影测量几何真值；SMPL-X / FLAME / DECA 受 `LicenseGate` 阻断，默认不预置、不自动下载非商用权重（见 [`docs/MODEL_LICENSE_AUDIT.md`](docs/MODEL_LICENSE_AUDIT.md)）。
4. **全流程游戏角色生成、绑定、物理与双引擎导出 (`game_character/`)**：
   - **设计引擎**（`design_engine`）：7 类风格、T/A-Pose、离线提示词包、合成三视图及 OpenCV/NumPy 跨视角一致性检查（付费生图 API 默认关闭）。
   - **建模与优化**（`modeling_engine` / `optimization`）：Blender 5.3.1 四边面解剖素体、五官/口腔、分离式服装、Curves/发片毛发、泥塑三视图；`Mobile`/`Indie`/`AA`/`AAA` 动态预算、Smart UV `[0,1]^2`、Cycles 法线/AO 烘焙与 `LOD0-LOD3`。
   - **绑定与动作**（`animation_engine`）：兼容 Blender 5.3.1 Slotted Actions、UE5/Unity 骨骼映射、IK/FK、Bone Heat/距离回退（0 未绑定顶点、<=4 影响数）、14 类游戏动作、Root Motion 与 14 通道面部 Shape Keys。
   - **物理引擎**（`physics_engine`）：严格区分 `BLENDER_OFFLINE`（离线布料/毛发代理/`LIMIT_ROTATION`/BVH 穿插/CoM）与 `ENGINE_RUNTIME_SPEC`（UE5/Unity Ragdoll 胶囊与运行时规格）。
   - **导出与强制重导入验真**（`export_engine`）：导出 UE5 / Unity 所需的 `.fbx`、`.glb`、`.usdc`、`.blend`，并另起全新 `--background --factory-startup --disable-autoexec` Blender 5.3.1 进程重导入验真。

---

## 青岚 · v1.0 经典参考建模展示

![青岚角色模型的正面、侧面和背面渲染图](docs/images/qinglan-preview.png)

> **正面轮廓重合不能证明厚度正确**：基础示例将 `depth` 从 `0.4` 增至 `0.8` 后，正面轮廓 IoU 仍接近 `1.0`，侧面降至约 `0.50`。本仓库已将此多视角敏感性纳入自动化回归测试。

---

## 快速开始（Windows 11 PowerShell 5.1）

> 注意：PowerShell 5.1 不支持 `&&` / `||`，请使用 `;` 与 `$LASTEXITCODE`。

### 1. 只读环境自检与诊断

```powershell
# 非破坏性检查 Python 3.11+、核心包、Blender 5.x 与 MANIFEST 17/17
powershell -ExecutionPolicy Bypass -File scripts/install_windows.ps1 -CheckOnly

# 直接运行环境诊断 CLI
D:\DevEnv\apps\Python\Python311\python.exe scripts/doctor.py
```

### 2. 运行 Mode B 赛博英雄示例工程

```powershell
D:\DevEnv\apps\Python\Python311\python.exe examples/sample_cyber_hero/run_sample.py --output-dir .\runs_sample --fast
```

完整 CLI 参数（Mode A / B / C 及 `--resume`）请参阅 [`docs/GAME_CHARACTER_WORKFLOW.md`](docs/GAME_CHARACTER_WORKFLOW.md)。

### 3. 运行原有 v1.0 Codex 示例

```powershell
Set-Location blender-precision-control
D:\soft\Steam\steamapps\common\Blender\blender.exe --background --factory-startup --python-exit-code 1 --python ./scripts/blender_task.py -- --config ./assets/profile-task.json
D:\DevEnv\apps\Python\Python311\python.exe ./scripts/compare_projection.py --reference ./assets/reference-profile.png --render ./assets/profile-output-03/front.png --reference-mode alpha --render-mode alpha --contract ./assets/annotations.example.json --out ./comparison.json
```

---

## 文档导航

- **架构与工作流**：[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | [`docs/GAME_CHARACTER_WORKFLOW.md`](docs/GAME_CHARACTER_WORKFLOW.md)
- **安装与环境**：[`docs/INSTALLATION_WINDOWS.md`](docs/INSTALLATION_WINDOWS.md) | [`docs/MODEL_LICENSE_AUDIT.md`](docs/MODEL_LICENSE_AUDIT.md)
- **子系统指南**：[`docs/HUMAN_RECONSTRUCTION.md`](docs/HUMAN_RECONSTRUCTION.md) | [`docs/ANIMATION_GUIDE.md`](docs/ANIMATION_GUIDE.md) | [`docs/PHYSICS_GUIDE.md`](docs/PHYSICS_GUIDE.md) | [`docs/EXPORT_GUIDE.md`](docs/EXPORT_GUIDE.md)
- **审计、测试与阶段报告**：[`docs/PROJECT_AUDIT.md`](docs/PROJECT_AUDIT.md) | [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) | [`docs/CHANGELOG.md`](docs/CHANGELOG.md) | [`Phase 10 总验收报告`](docs/reports/PHASE_10_ACCEPTANCE_REPORT.md)
- **v1.0 Codex 基础包文档**：[`blender-precision-control/SKILL.md`](blender-precision-control/SKILL.md) | [`controls.md`](blender-precision-control/references/controls.md) | [`evaluation.md`](blender-precision-control/references/evaluation.md) | [`validated-scope.md`](blender-precision-control/references/validated-scope.md)
