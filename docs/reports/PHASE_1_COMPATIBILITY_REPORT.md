# Phase 1 阶段报告 — 原有核心兼容性层与回归测试套件

- **状态**：已完成 (`PASS` — 15/15 自动化用例实测通过)
- **前置门禁**：`blender-precision-control/` 零文件改动、`MANIFEST.json` 17/17 校验通过、`AGENTS.md` 完好保留。

## 1. 新增与修改文件清单

- [`pyproject.toml`](../../pyproject.toml)：包定义与 `pytest` 配置（`blender-master-ultimate` 0.1.0）
- [`requirements.txt`](../../requirements.txt)：已核验核心依赖与可选依赖清单（标注许可证审计前置要求）
- [`.gitignore`](../../.gitignore)：增量追加 `.pytest_cache/`、`*.egg-info/`、`dist/`、`build/`、`runs/`、`.work/`
- [`game_character/__init__.py`](../../game_character/__init__.py)、[`game_character/core/__init__.py`](../../game_character/core/__init__.py)
- [`game_character/core/environment.py`](../../game_character/core/environment.py)：`discover_blender`（显式路径 / `BLENDER_EXE` / `PATH` / Steam & Blender Foundation 常见路径）、`probe_blender`（`--background --factory-startup --disable-autoexec`）、`probe_environment`
- [`game_character/core/security.py`](../../game_character/core/security.py)：`verify_manifest`、`validate_safe_path`、`inspect_builder_script` / `assert_builder_safe`（Builder AST 预检 + 可选严格 MCP 白名单模式）
- [`game_character/core/runner.py`](../../game_character/core/runner.py)：`BlenderRunner`（隔离后台执行、超时控制、日志留存、投影比对/Bundle 桥接、`--emit-mcp`、`.blend` 独立重开结构校验）与 `CheckpointLedger`（8 次/连续 2 次无改善停止法则、禁止以未过门禁的高分替代最佳版本、非覆盖式最佳检查点恢复）
- [`tests/conftest.py`](../../tests/conftest.py)、[`tests/test_manifest_and_env.py`](../../tests/test_manifest_and_env.py)、[`tests/test_security_and_ledger.py`](../../tests/test_security_and_ledger.py)、[`tests/test_bpc_core_compat.py`](../../tests/test_bpc_core_compat.py)

## 2. 实测验证结果

命令：`pytest -v`（于 `D:\Desktop\素材\09_Blender精准操控技能包\blender-master` 运行，Python 3.11.9 + Blender 5.3.1）

- **结果**：**15 passed in 12.68s**（0 failed, 0 skipped）
- 覆盖能力（`VERIFIED`）：
  - `MANIFEST.json` 17 文件 SHA256 校验与 `AGENTS.md` 存在性检查
  - Blender 5.3.1 自动发现、Cycles OPTIX/CUDA 探测、FBX/glTF/USD/Cloth 接口可用性探测
  - `validate_safe_path` 越界阻断、`inspect_builder_script` 合法放行与危险脚本拦截
  - `CheckpointLedger` 候选推进、高分但门禁失败版本拒绝、连续 2 次无改善触发停止、非覆盖式恢复
  - 传统 `task.json` (`builder.py`) 构建 + 4 视角 RGBA 渲染 + `.blend` 重开验证（8 顶点/6 面/4 相机）
  - 传统 `profile-task.json` (`profile_builder.py`) + `compare_projection.py`（IoU `1.0`、P95 `0.0 px`、`region:stem`、`holes=0`）
  - 多视角厚度翻倍敏感性（`depth` 从 `0.4` 增至 `0.8`：正面 IoU ≥ 0.999，侧面降至 `0.45~0.55` 区间判定 `FAIL`）
  - `--bundle` 多报告 `run_id` 绑定与门禁优先级
  - 重复 `run_id` 防覆盖守卫与 `-attempt-1.json` 非破坏性报告
  - Windows 保留设备名 `CON` 与未知字段拒绝（返回码 2 / `INVALID`）
  - `--emit-mcp` 输出代码通过 `D:\DevEnv\apps\blender-mcp\src\blender_mcp\safe_mode.py::validate_code()`
  - `BlenderRunner` 子进程超时强制中止与 `TIMEOUT` 状态记录

## 3. 诚实保留的未验证边界 (`UNVERIFIED`)

- `blender_task.py --live` 与 `--live --query` 针对运行中 Blender GUI + `blender-mcp` 插件的实时 stdio 回环通信尚未在本阶段联调（宿主 Python 3.11 未安装 `mcp` 包且未要求启动交互式 Blender GUI）。

## 4. 下一阶段就绪清单 (Phase 2)

- 建立 `.agents/rules/`（8 份架构/安全/角色/重建/拓扑/动画/测试规范）与 `.agents/skills/`（11 个单一职责模块化游戏角色技能），并保持原有 Codex 入口兼容及 Antigravity 技能入口发现。
