# Security & License Compliance Rule (`security.md`)

## 1. 脚本与路径安全边界

- **禁止执行不可信脚本**：所有动态构建脚本执行前必须经过 `game_character.core.security.inspect_builder_script` / `assert_builder_safe` 静态 AST 审查，阻断 `subprocess`、`shutil`、`socket`、`urllib`、`http`、`eval`、`exec`、`compile`、`__import__`、双下划线属性访问等高危原语。
- **路径逃逸与 Windows 设备名防护**：所有工作区文件读写必须经过 `validate_safe_path` 限制在任务隔离目录内，所有 ID 与文件名必须通过 `validate_safe_identifier` 拦截 `..`、斜杠及 Windows 保留设备名（`CON`、`PRN`、`AUX`、`NUL`、`COM1-9`、`LPT1-9`）。
- **禁止自动执行外部 `.blend` 脚本**：启动 Blender 子进程必须固定携带 `--disable-autoexec` 参数。

## 2. 隐私、收费服务与数据完整性保护

- **不擅自上传用户素材**：所有视觉分割、关键点提取与重建必须在本地离线执行，禁止将用户照片/参考图上传到任何外部服务。
- **不擅自调用收费 API**：概念图生成或第三方 AI 推理默认处于离线模式（`allow_paid_api=False`）；仅在用户显式开启 `allow_paid_api=True` 且提供本地环境变量密钥时才允许发起外部付费请求。
- **不破坏原始与受保护文件**：严禁删除用户原始参考素材；严禁覆盖未备份工程（`checkpoint_before` 保护）；严禁修改 `blender-precision-control/`（17 个清单文件）、`AGENTS.md` 或仓库外同级目录。

## 3. 模型与依赖许可证门禁（参考 `docs/MODEL_LICENSE_AUDIT.md`）

- **禁止静默下载大模型**：`allow_model_download` 默认 `False`，禁止自动化代码或测试私自下载外部权重。
- **非商用模型隔离**：SMPL-X、FLAME、DECA 权重均受 Max Planck 非商用研究许可约束。当 `allow_noncommercial_models=False` 时，系统必须自动阻断这些受限模型并回退至商用安全的开源原生基线（OpenCV / SciPy / PyTorch / 自研参数网格 / MediaPipe Apache-2.0 / MakeHuman CC0 网格）。
- **AGPL 隔离**：不得将 MakeHuman/MPFB2 的 AGPL-3.0 源码混入本仓库闭源/MIT-Apache 管线代码。
