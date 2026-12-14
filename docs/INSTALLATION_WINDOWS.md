# Windows 11 安装与环境诊断指南 (`INSTALLATION_WINDOWS.md`)

本指南覆盖 **Blender Master Ultimate** 在 Windows 11（PowerShell 5.1）环境下的安装、Blender 5.x 自动发现、环境体检及只读安全保护边界。

---

## 1. 前置环境要求

| 组件 | 要求 | 本机已验证参考环境 |
|---|---|---|
| 操作系统 | Windows 11（PowerShell 5.1） | Windows 11 (`10.0.26200`) |
| Python | **Python 3.11+** | `D:\DevEnv\apps\Python\Python311\python.exe` (`3.11.9`) |
| Blender | **Blender 5.x**（推荐 `5.3.1`） | `D:\soft\Steam\steamapps\common\Blender\blender.exe`（`5.3.1`） |
| GPU（可选加速） | NVIDIA CUDA / Cycles OPTIX 或 CPU 回退 | NVIDIA GeForce RTX 5070 Laptop GPU（CUDA / OPTIX） |

> [!IMPORTANT]
> Windows PowerShell 5.1 **不支持** `&&` 与 `||` 命令链式符。请始终使用分号 `;` 并检查 `$LASTEXITCODE`。

---

## 2. 一键安装与非破坏性自检 (`scripts/install_windows.ps1`)

仓库提供 [`scripts/install_windows.ps1`](../scripts/install_windows.ps1)，支持**只读自检模式（`-CheckOnly`）**与**受控安装模式**。

### 2.1 只读环境检查（推荐先运行）

`-CheckOnly` 模式不会修改文件系统、不会调用 `pip install`、也不会修改系统注册表或 `%PATH%`：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/install_windows.ps1 -CheckOnly
```

输出 JSON 诊断：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/install_windows.ps1 -CheckOnly -Json
```

### 2.2 安装依赖（用户可控作用域）

如需安装 [`requirements.txt`](../requirements.txt) 中的核心依赖，可通过 `-InstallScope` 明确指定安装作用域：

- `User`（默认）：仅当核心依赖缺失时执行 `pip install --user -r requirements.txt`
- `Venv`：在 `-VenvPath`（默认 `.venv`）创建隔离虚拟环境后安装
- `CurrentPython`：安装到当前解析到的 Python 3.11+ 环境

```powershell
# 推荐：使用项目内隔离虚拟环境安装
powershell -ExecutionPolicy Bypass -File scripts/install_windows.ps1 -InstallScope Venv -VenvPath .venv

# 如需同时以可编辑模式安装（--no-deps）
powershell -ExecutionPolicy Bypass -File scripts/install_windows.ps1 -InstallScope Venv -EditableInstall
```

常用参数说明：

- `-PythonExe <path>`：显式指定 Python 3.11+ 可执行文件路径
- `-BlenderExe <path>`：显式指定 `blender.exe` 路径（仅在当前进程内注入 `BLENDER_EXE`）
- `-ForceReinstall`：强制重新执行 `pip install -r requirements.txt`
- `-CheckOnly`：只读体检模式，不执行任何写入或包安装操作

---

## 3. 核心依赖与可选依赖许可证边界

[`requirements.txt`](../requirements.txt) 将依赖严格分为两层：

1. **核心必需依赖**（默认检查与安装）：
   - `Pillow>=10.0`、`numpy>=1.24`、`opencv-python>=4.8`、`pydantic>=2.0`、`PyYAML>=6.0`、`pytest>=7.4`
2. **可选视觉/三维重建依赖**（默认注释，安装前必须先审计 [`docs/MODEL_LICENSE_AUDIT.md`](MODEL_LICENSE_AUDIT.md)）：
   - `torch>=2.0`、`scipy>=1.11`、`scikit-learn>=1.3`、`onnxruntime>=1.16`（商用安全）
   - `mcp>=1.0`（可选实时 MCP 客户端）
   - `smplx`（**非商用/科研受限**：切勿在未获商业授权前混入商业游戏生产管线）

---

## 4. Blender 5.x 自动发现与环境变量

`game_character/core/environment.py::discover_blender()` 按以下优先级定位 `blender.exe`（无需将 Blender 强行写入系统 `%PATH%`）：

1. 函数显式参数 `explicit_path`（或 `doctor.py --blender <path>`）
2. 环境变量 `$env:BLENDER_EXE`
3. 系统 `%PATH%` 中的 `blender`
4. 常见 Windows / Steam / Blender Foundation 路径：
   - `D:\soft\Steam\steamapps\common\Blender\blender.exe`
   - `C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe`
   - `C:\Program Files\Steam\steamapps\common\Blender\blender.exe`
   - `C:\Program Files\Blender Foundation\Blender*\blender.exe`
   - `D:\soft\Blender*\blender.exe`

在 PowerShell 会话中临时指定 Blender 路径示例：

```powershell
$env:BLENDER_EXE = "D:\soft\Steam\steamapps\common\Blender\blender.exe"
```

---

## 5. 环境诊断 CLI (`scripts/doctor.py`)

[`scripts/doctor.py`](../scripts/doctor.py) 调用 `probe_environment()` 并全面核查 Python 3.11+、核心/可选包、PyTorch CUDA、Blender 5.x（Cycles OPTIX/CUDA/HIP 后端、FBX/glTF/USD、`CLOTH`、`rigify`）、`game_character.schemas`（5 大契约）、`game_character.orchestrator`、`hrs`、`.agents/`（8 规则 + 11 技能）以及 `blender-precision-control/MANIFEST.json`（17/17 文件 SHA256）。

```powershell
# 人类可读诊断摘要
D:\DevEnv\apps\Python\Python311\python.exe scripts/doctor.py

# 结构化 JSON 报告
D:\DevEnv\apps\Python\Python311\python.exe scripts/doctor.py --json
```

---

## 6. 关于 `blender-mcp` 实时模式的边界

- `blender-precision-control/scripts/blender_task.py --emit-mcp` 生成的代码已通过 `BLENDER_MCP_SAFE_MODE=1` AST 安全白名单校验（`VERIFIED`）。
- 宿主机 Python 3.11 默认未安装 `mcp` 包（`blender-mcp` 位于独立虚拟环境）；针对运行中 Blender GUI 插件的 `--live` / `--query` 实时 stdio 联调属于交互式外部状态，在无运行中 Blender GUI MCP 实例时标注为 `UNVERIFIED`。
