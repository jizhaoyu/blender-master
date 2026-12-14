# Testing & Evidence Integrity Rule (`testing.md`)

## 1. 分层测试要求

项目测试（`tests/` 与 `hrs/tests/`）必须同时覆盖以下层次，不得以纯 Mock 假测试冒充实机能力：
1. **纯 Python 契约与逻辑测试**：Pydantic v2 五大 Schema 往返序列化、工作区隔离与断点恢复、AST 安全预检、多视角一致性格检查、视觉分割与多视角拟合数值收敛、`MODEL_LICENSE_AUDIT.md` 完整性。
2. **Blender 5.3.1 无头实机集成测试**：通过 `BlenderRunner` 拉起真实 `blender.exe --background --factory-startup --disable-autoexec --python-exit-code 1`，实际执行建模、UV/烘焙/LOD、骨骼蒙皮/14 类动作/Blendshapes、离线物理模拟与 FBX/GLB/USD 导出+重导入验真。
3. **回归护栏测试**：每次改动后必须验证 `blender-precision-control/MANIFEST.json` 17/17 完整通过且 `AGENTS.md` 完好。

## 2. 诚实证据与四态区分标准

依据 `AGENTS.md` 质量标准与 `blender-precision-control/SKILL.md` 证据口径，严格区分：
- **已实现（Implemented）**：代码已写入，尚未运行。
- **已运行（Executed）**：命令/脚本已运行，但未核对全量断言或留出指标。
- **已验证（Verified）**：已在最后一次修改后实跑 `pytest -v` 且全量通过（无跳过、无放松断言），并核对真实输出工件（`.blend`、PNG、JSON 报告）。
- **生产就绪（Production-Ready）**：多视角/留出视角、拓扑/权重/物理域及导出重导入验真全链路通过。

## 3. 禁止行为与 Windows 测试命令规范

- **严禁虚构执行结果**：未运行过的测试、未检查的字段或跳过用例禁止报告为“全量通过”。
- **Windows PowerShell 5.1 命令规范**：禁止使用 `&&` 或 `||`；使用 `;` 与 `$LASTEXITCODE` 检查命令状态：
  ```powershell
  D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v tests
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  ```
- **状态标签语义**：`PASS`（满足门槛）、`WARN`（非阻断告警）、`FAIL`（明确失配）、`INVALID`（输入/执行无效）、`UNOBSERVABLE`（证据不足，不得伪装为 `PASS`）。
