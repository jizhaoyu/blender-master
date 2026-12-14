# 自动化测试与验收报告 (`TEST_REPORT.md`)

- **测试环境**：Windows 11 (`10.0.26200`)、PowerShell 5.1、`D:\DevEnv\apps\Python\Python311\python.exe` (`3.11.9`)、Blender `5.3.1`（`D:\soft\Steam\steamapps\common\Blender\blender.exe`）、NVIDIA GeForce RTX 5070 Laptop GPU（CUDA `True` / Cycles `OPTIX` + `CUDA`）。
- **分支与基线**：`feat/ultimate-game-character-studio`（基于 `baseline-v1.0` @ `dfe44ff`）。

---

## 1. 分模块实测统计矩阵

> 下表仅记录在本仓库中实际运行并观察到输出的测试结果（0 跳过、0 放宽断言）。

| 测试文件 | 覆盖范围 | 用例数 | 实测结果 | 参考实测耗时 |
|---|---|---:|---|---|
| [`tests/test_manifest_and_env.py`](../tests/test_manifest_and_env.py) | `MANIFEST.json` 17 文件 SHA256、`AGENTS.md` 存在性、Blender 5.3.1 & GPU/CUDA 探测 | 3 | `PASS` (3/3) | 含于 Wave 1 62/62 (`59.24s`) |
| [`tests/test_security_and_ledger.py`](../tests/test_security_and_ledger.py) | `validate_safe_path`、`inspect_builder_script`、`CheckpointLedger` 停止与恢复法则 | 4 | `PASS` (4/4) | 含于 Wave 1 (`2.36s` 联合) |
| [`tests/test_bpc_core_compat.py`](../tests/test_bpc_core_compat.py) | v1.0 `task.json`/`profile-task.json`、`compare_projection.py`、厚度翻倍敏感性、`--bundle`、防覆盖、`CON` 拒绝、`--emit-mcp`、超时中止 | 8 | `PASS` (8/8) | 含于 Wave 1 (`21.32s` 联合) |
| [`tests/test_schemas_and_skills.py`](../tests/test_schemas_and_skills.py) | 8 份 `.agents/rules/`、11 个 `.agents/skills/`、5 大 Pydantic v2 契约、工作区隔离与 `MODEL_LICENSE_AUDIT.md` | 7 | `PASS` (7/7) | `0.23s` |
| [`tests/test_design_engine.py`](../tests/test_design_engine.py) | 7 类风格、离线提示词包/三视图、付费 API 禁用守卫、`CONCEPT_REFERENCE` 阻断、OpenCV 跨视角一致性正/反例 | 16 | `PASS` (16/16) | `1.22s` |
| `hrs/tests/` (4 文件) | 视觉分割/质量/关键点/相机、体型拟合、面部身份/表情/姿态解耦、6 项损失 7 阶段优化与留出视角验证、LicenseGate、`HumanReconstructionPipeline` | 11 | `PASS` (11/11) | `30.19s` |
| [`tests/test_modeling_and_optimization.py`](../tests/test_modeling_and_optimization.py) | Blender 5.3.1 四边面人体/五官/分离服装/毛发/泥塑三视图、`Mobile/Indie/AA/AAA` 预算、Smart UV、Cycles Normal/AO 烘焙、`LOD0-LOD3` | 4 | `PASS` (4/4) | `5.12s` |
| [`tests/test_rigging_and_animation.py`](../tests/test_rigging_and_animation.py) | Slotted Actions、UE5/Unity/Rigify 映射、IK/FK、0 未绑定/<=4 影响、14 动作、14 面部 Shape Keys、`source_blend` 多部件绑定 | 5 | `PASS` (5/5) | `6.21s` |
| [`tests/test_physics_and_export.py`](../tests/test_physics_and_export.py) | `BLENDER_OFFLINE` vs `ENGINE_RUNTIME_SPEC`、`CLOTH`+风场、`LIMIT_ROTATION`、BVH 穿插、CoM、Ragdoll 胶囊、UE5/Unity FBX/GLB/USDC 导出与重导入验真 | 5 | `PASS` (5/5) | `9.16s` |
| [`tests/test_orchestrator_e2e.py`](../tests/test_orchestrator_e2e.py) | `infer_workflow_plan`、`CONCEPT_REFERENCE` MODE A 拒绝、真实 Blender 端到端 MODE A/B/C 与 `--resume` 断点恢复 | 5 | `PASS` (5/5) | `193.62s` (`0:03:13`) |
| [`tests/test_docs_and_installer.py`](../tests/test_docs_and_installer.py) | `scripts/doctor.py --json`、`install_windows.ps1 -CheckOnly`、全套文档与 Phase 2–10 报告存在性、相对 Markdown 链接校验、边界声明校验 | 5 | `PASS` (5/5) | `11.30s` |

### 全量回归实测汇总

命令：`D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v tests hrs/tests`

- **实测结果**：**`73 passed in 264.45s (0:04:24)`**（0 failed, 0 skipped）
- **分项明细**（`@verifier` 独立全量实测核验）：
  - `tests/test_bpc_core_compat.py`：8 passed
  - `tests/test_design_engine.py`：16 passed
  - `tests/test_docs_and_installer.py`：5 passed
  - `tests/test_manifest_and_env.py`：3 passed
  - `tests/test_modeling_and_optimization.py`：4 passed
  - `tests/test_orchestrator_e2e.py`：5 passed
  - `tests/test_physics_and_export.py`：5 passed
  - `tests/test_rigging_and_animation.py`：5 passed
  - `tests/test_schemas_and_skills.py`：7 passed
  - `tests/test_security_and_ledger.py`：4 passed
  - `hrs/tests/`：11 passed（`test_body_and_models.py` 3、`test_face_decoupling.py` 2、`test_reconstruction_and_pipeline.py` 3、`test_vision.py` 3）

---

## 2. 保护基线与环境自检命令

- **Legacy MANIFEST 完整性**：`blender-precision-control/MANIFEST.json` **17/17 文件 SHA256 匹配（0 失配）**；`blender-precision-control/` 与 `AGENTS.md` 零修改。
- **环境体检 CLI**：`python scripts/doctor.py --json`
- **Windows 只读自检**：`powershell -ExecutionPolicy Bypass -File scripts/install_windows.ps1 -CheckOnly`

---

## 3. 已验证 (`VERIFIED`) vs 未验证 (`UNVERIFIED`) 诚实边界

### `VERIFIED`（已在本机自动化套件中实际执行验证）
1. Windows 11 + PowerShell 5.1 + Python 3.11.9 + Blender 5.3.1 全流程无头后台运行。
2. v1.0 Codex 基础包（`blender_task.py` + `compare_projection.py` + `--emit-mcp` AST 白名单校验 + `MANIFEST.json` 17/17）。
3. MODE A（`PHOTO_REFERENCE` 校验 -> `hrs` 3D 重建与面部身份/表情解耦 -> Blender 建模/优化/绑定/物理/导出与重导入验真），及 `CONCEPT_REFERENCE` 拒绝。
4. MODE B（离线设计三视图 + 一致性检查 -> 建模 -> 优化 -> 14 动作绑定 -> 物理 -> UE5/Unity 导出与重导入验真 + `--resume` 断点跳过）。
5. MODE C（已有 `.blend` 非破坏性资产化 -> 优化 -> 绑定 -> 物理 -> 导出与重导入验真）。

### `UNVERIFIED`（当前离线自动化套件未覆盖，需人工/外部工具单独验证）
1. **`blender_task.py --live` 与 `--live --query` 实时 MCP 回环**：宿主机 Python 3.11 未安装 `mcp` 包，且自动化套件未启动交互式 Blender GUI + `blender-mcp` 插件执行实时 stdio 通信（仅 `--emit-mcp` 源码通过了 `safe_mode.py::validate_code()` 静态 AST 校验）。
2. **外部游戏引擎编辑器 GUI 实机导入**：Unreal Engine 5 Editor 与 Unity Editor 的真实 GUI 工程导入与材质/动画蓝图目视连线未在外部引擎中自动化运行（当前由全新 `--background --factory-startup --disable-autoexec` Blender 5.3.1 进程重导入导出文件并逐项核查几何、骨骼、权重、动画、Shape Keys、材质与 LOD）。
3. **非商用第三方权重实机运行（SMPL-X / FLAME / DECA）**：仓库未预置且禁止自动下载受限权重，当前仅测试许可证门禁拦截与开源原生模型回退路径。
4. **付费云端生图 API（GPT Image 等）**：默认 `allow_paid_api=False` 离线运行，未在测试中发起真实外部付费 API 网络调用。
