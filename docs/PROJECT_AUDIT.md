# Blender Master 原始项目完整审计报告 (`PROJECT_AUDIT.md`)

- **审计基准分支/提交**：`main` @ `dfe44ff`（已打基准标签 `baseline-v1.0`，升级分支 `feat/ultimate-game-character-studio`）
- **仓库根目录**：`D:\Desktop\素材\09_Blender精准操控技能包\blender-master`
- **审计范围**：全仓库文件、`blender-precision-control/` 全部脚本/参考文档/示例资产/MANIFEST、本机 Windows 11 + Python + Blender 5.3.1 + GPU/CUDA + `blender-mcp` 环境状态
- **状态标签定义**：
  - `VERIFIED`：已在本机实际执行并通过输出核验
  - `PARTIAL`：已有部分实现或仅文档约定，尚未构成完整自动化闭环
  - `UNVERIFIED`：代码或接口存在，但本次审计未执行实机联调测试
  - `MISSING`：当前仓库中尚未实现

---

## 1. 项目与工作区现状总览

### 1.1 仓库目录结构

`blender-master` 当前处于 **v1.0 基础包** 状态，共包含 23 个 Git 跟踪文件及 1 个用户未跟踪文件 `AGENTS.md`：

```text
blender-master/
├── .gitattributes                          # blender-precision-control/** -text
├── .gitignore                              # __pycache__/, *.py[cod], *.blend[0-9]*, assets/*output*/, comparison*
├── AGENTS.md                               # [未跟踪] 用户已有开发与安全总纲（必须保护）
├── README.md                               # 项目入口说明与青岚效果展示
├── docs/
│   └── images/
│       └── qinglan-preview.png             # 1,468,577 bytes 青岚角色三视图预览图
└── blender-precision-control/              # Codex Skill 目录（v1.0 基础包）
    ├── MANIFEST.json                       # 17 个文件 SHA256 与字节清单
    ├── SKILL.md                            # 3,267 bytes 核心技能入口
    ├── agents/
    │   └── openai.yaml                     # Codex UI 元数据（display_name / short_description / default_prompt）
    ├── assets/
    │   ├── annotations.example.json        # 投影对比示例契约（stem ROI + holes=0）
    │   ├── builder.py                      # 最小参数化长方体 build(scene, collection, params) 示例
    │   ├── profile-task.json               # 凹多边形截面挤出任务示例
    │   ├── profile_builder.py              # 沿 Y 轴挤出凹多边形 build()（含自交检测与 Blender 5.3 tessellate 兼容）
    │   ├── reference-contract.example.json # 测量与推断分离契约示例
    │   ├── reference-profile.png           # 512x512 RGBA 透明轮廓参考图
    │   └── task.json                       # example-01 执行任务配置
    ├── references/
    │   ├── contracts.md                    # 两层契约与参数校验规范
    │   ├── controls.md                     # 后台/实时 MCP/超时恢复/资源预算规范
    │   ├── evaluation.md                   # 2D 投影验收与 bundle 聚合规范
    │   ├── measurement.md                  # 像素坐标、正交比例与透视测量边界
    │   ├── validated-scope.md              # 实测范围与证据口径声明
    │   └── workflow.md                     # 参考还原、相机拟合、候选账本与停止准则
    └── scripts/
        ├── blender_task.py                 # 471 行：Blender CLI + --emit-mcp + --live/--query 核心执行器
        └── compare_projection.py           # 288 行：独立 2D 轮廓/ROI/孔洞/关键点/Bundle 比较器
```

### 1.2 MANIFEST 完整性与工作区保护边界

- **`MANIFEST.json` 校验**：`VERIFIED` — 17/17 登记文件字节大小与 SHA256 全部匹配（`mismatches = 0`）。`.gitattributes` 对 `blender-precision-control/**` 设置了 `-text` 以防止 Git 自动换行符转换破坏 SHA256。
- **同级目录观察（未纳入本 Git 仓库）**：父目录 `D:\Desktop\素材\09_Blender精准操控技能包\` 下存在 `blender-precision-control/`、`delivery/`、`research/`、`validation/`、`optimization-40/` 等本地扩展/归档目录（含本地 2.2/3.0 `bpc.py`、`character_kit.py` 等文件）。本仓库 `blender-master` 仅跟踪上述 v1.0 基础包。按保护原则：**严禁改动或覆盖外部同级目录，也严禁在无保护措施下破坏 `blender-master/blender-precision-control/` 的 17 个原始清单文件及未跟踪的 `AGENTS.md`**。
- **关于 `AGENTS.md`**：当前为未跟踪文件，完整保留原样；后续在专门的文档整理阶段可征询用户是否清理其中的多余 Markdown 转义符（`\#`、`\.`、`\-`）并纳入版本控制。

---

## 2. 本机开发环境与硬件体检表

以下数据均在本次审计通过命令实测取得：

| 检查项 | 实测结果 | 备注与兼容性影响 |
|---|---|---|
| 操作系统 | Windows 11（PowerShell 5.1） | Shell 不支持 `&&`/`||` 链式符，需使用 `;` 与 `$LASTEXITCODE`；存在设备保留名风险（`CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`） |
| 宿主 Python | `D:\DevEnv\apps\Python\Python311\python.exe` (`3.11.9`) | 已装：`torch 2.11.0+cu128` (`cuda=True`)、`numpy 2.4.6`、`scipy 1.17.1`、`scikit-learn 1.8.0`、`opencv-python 5.0.0.93`、`pillow 13.0.0`、`onnxruntime 1.31.1`、`pydantic 2.14.3`、`PyYAML 6.0.3`、`pytest 7.4.4`、`psutil 7.2.2`、`fastapi 0.141.1`、`httpx 0.28.1` |
| 缺失 Python 包 | `mcp`、`mediapipe`、`ultralytics`、`rembg`、`trimesh`、`smplx`、`chumpy`、`open3d`、`torchvision` | 宿主 Python 缺少 `mcp` SDK（但 `D:\DevEnv\apps\blender-mcp\venv\` 单独装有 `mcp`）；视觉与重建包未装，需分阶段评估许可证与可选安装方案 |
| GPU / CUDA | `NVIDIA GeForce RTX 5070 Laptop GPU` (8151 MiB VRAM) / Driver `591.86` / CUDA `13.1` | PyTorch CUDA 可用；8 GB 显存适合 720p/1080p 渲染与轻量模型推理，大型模型需做显存预算与防 OOM 守卫 |
| Blender 可执行文件 | `D:\soft\Steam\steamapps\common\Blender\blender.exe` (**Blender 5.3.1**, 2026-12-08, 内置 Python `3.13.13`) | **未加入系统 `%PATH%`**（`where.exe blender` 返回空），必须实现可配置的自动发现逻辑（CLI 参数 → `BLENDER_EXE` → PATH → Steam/常见安装路径） |
| Cycles GPU 后端 | `OPTIX` (`RTX 5070 Laptop GPU`)、`CUDA` (`RTX 5070 Laptop GPU`)、`HIP` (`AMD Radeon 610M`) | 实测可用；高精角色渲染与烘焙可默认优先探测 OPTIX/CUDA，回退 CPU |
| Blender 内置插件与能力 | `io_scene_fbx` (已启用, 导入/导出=True)、`io_scene_gltf2` (已启用, 导入/导出=True)、`wm.usd_export`/`usd_import` (True)、`CLOTH` 修改器 (True)、`rigify` (内置未启用, 可会话内启用) | 满足 FBX/glTF/USD、布料物理与 Rigify 扩展基础；`--factory-startup` 下需显式按会话启用 `rigify` |
| Blender MCP | 位于 `D:\DevEnv\apps\blender-mcp\`，环境变量 `BLENDER_MCP_SAFE_MODE=1` 已开启，含 `src/blender_mcp/safe_mode.py` AST 白名单校验器 | `safe_mode.py` 禁止 `os`/`sys`/`subprocess`/`open`/`eval`/`exec`/`__future__`/`ClassDef`/`Lambda`/`Global`/`bpy.app.handlers`/`bpy.ops.wm.append` 等 |

---

## 3. 15 项核心能力逐项审计矩阵

| # | 审计项 | 实现位置 | 状态 | 实测证据与真实缺口 |
|---|---|---|---|---|
| 1 | 完整目录结构 | 仓库根目录 & `blender-precision-control/` | `VERIFIED` | 23 个跟踪文件 + `AGENTS.md`；结构精简但仅覆盖单品参数化建模，无游戏角色模块、无 `tests/`、无 `.agents/` |
| 2 | 所有 `SKILL.md` 文件 | `blender-precision-control/SKILL.md` (3,267 B) | `VERIFIED` | 清晰简洁的参考建模闭环规范；无游戏角色设计、三维人体重建、拓扑/UV/PBR、绑定、动作、物理或引擎导出技能 |
| 3 | 所有 Python 脚本 | `blender_task.py`, `compare_projection.py`, `assets/builder.py`, `assets/profile_builder.py` | `VERIFIED` | 全部在本次审计中编译/运行核验；未发现独立封装包，无 CLI 统一调度器 |
| 4 | Blender MCP 接口 | `blender_task.py` (`emitted_source`, `query_source`, `live`) | `PARTIAL` | `--emit-mcp` 输出代码已通过 `blender_mcp/safe_mode.py::validate_code()` (`VERIFIED`)；但因宿主 Python 3.11 缺 `mcp` 包且未连接运行中 Blender GUI 插件，`--live` 与 `--query` 实机通信 `UNVERIFIED` |
| 5 | Blender 后台任务执行机制 | `blender_task.py::build_task` & `run()` | `VERIFIED` | 在 Blender 5.3.1 `--background --factory-startup --python-exit-code 1` 下成功跑通 `task.json` 与 `profile-task.json`，生成 `.blend`、4 张 RGBA PNG 与报告 JSON |
| 6 | 参数化建模能力 | `assets/builder.py`, `assets/profile_builder.py` | `VERIFIED` | 支持参数校验、非有限/布尔值拦截、2D 凹多边形自交检查、`tessellate_polygon` 兼容 Blender 5.3 索引返回与沿 Y 轴水密挤出；尚无人体/面部/服装/毛发程序化建模 |
| 7 | 参考图投影比较机制 | `scripts/compare_projection.py` | `VERIFIED` | 实测 `profile-example-03` 对比 `reference-profile.png` + `annotations.example.json` 得 `PASS` (`iou=1.0`, `boundary_p95_px=0.0`, `region:stem=1.0`, `holes=0`)，生成 `-overlay.png` 与 `-difference.png`；仅支持 2D 二值前景掩码对比，不含人体关键点推理或纹理/3D 表面对比 |
| 8 | 多视角验证机制 | `task.json` / `profile-task.json` 4 相机 + `compare_projection.py --bundle` | `PARTIAL` | 固定 4 相机（front/side/back/oblique）可同时渲染并写入有效矩阵与参数回读；`--bundle` 代码存在但仓库内缺示例 manifest 与自动化多视角联动测试 |
| 9 | 迭代纠错机制 | `SKILL.md`, `references/workflow.md` | `PARTIAL` | 文档明确规定“每次只改一类主要误差、最多 8 次校正、连续 2 次无改善停止并恢复最佳检查点”；但仓库**没有代码化的候选账本管理器或自动优化循环** |
| 10 | 超时恢复与检查点机制 | `blender_task.py` (`checkpoint_before`, `occupied_outputs`, `save_report`, `--query`) | `PARTIAL` | 实测重复运行 `example-01` 被 `occupied_outputs` 拦截并生成 `example-01-attempt-1.json` 而不覆盖原报告 (`VERIFIED`)；前置检查点 `*-before.blend` 已生成 (`VERIFIED`)；但缺少宿主侧子进程超时强杀封装与 CLI 断点头文件恢复器 (`MISSING`) |
| 11 | 配置文件和依赖管理 | `.gitignore`, `.gitattributes`, `MANIFEST.json` | `MISSING` | 无 `pyproject.toml`、`requirements.txt` 或锁文件，无法一键校验或复现环境 |
| 12 | 已有测试案例 | 无 | `MISSING` | 仓库中无 `tests/` 目录，无 `pytest` 用例、无 CI 回归套件；仅在 `README.md` 与 `validated-scope.md` 中描述手工示例与历史测试结论 |
| 13 | Windows 和 Blender 5.3.1 兼容性 | `blender_task.py`, `profile_builder.py` | `PARTIAL` | 核心脚本已在 Windows 11 + Blender 5.3.1 实测通过（含 Windows `RESERVED` 设备名校验、`utf-8-sig` 读取、`tessellate_polygon` 5.3 适配）；主要缺陷是 Blender 不在 `PATH` 时缺少自动探测，以及 `MANIFEST.json` 与外部执行路径未解耦 |
| 14 | 安全执行机制 | `blender_task.py`, `controls.md` | `PARTIAL` | 有配置字段白名单、RNA 范围/读回校验、非覆盖式输出/报告保护、MCP 源码不采用 `exec/eval`；**缺口**：`blender_task.py` 本地执行 `builder` 时直接 `importlib.util.exec_module` 无 AST 预检、无路径越界校验、无显式 `--disable-autoexec` 启动封装、无第三方模型许可证门禁 |
| 15 | 当前 Codex Skill 组织方式 | `blender-precision-control/` (`SKILL.md` + `agents/openai.yaml` + `references/` + `scripts/` + `assets/`) | `VERIFIED` | 符合 Codex 单技能包布局，依赖 `MANIFEST.json`；尚无 `.agents/rules/` 与模块化 `.agents/skills/` 体系及 Antigravity 规则/技能双兼容入口 |

---

## 4. 已验证功能 vs 尚未验证功能清单

### 4.1 已实际运行验证 (`VERIFIED` in this audit)
1. `MANIFEST.json` 17 个文件 SHA256 完整性校验通过（0 失配）。
2. Blender 5.3.1 headless 执行 `task.json` (`builder.py`) 成功输出 `example-01-before.blend`、`example-01.blend`、`example-01.json` 及 4 张 512x512 RGBA 渲染图。
3. Blender 5.3.1 headless 执行 `profile-task.json` (`profile_builder.py`) 成功输出 `profile-example-03.blend` 及 4 张渲染图。
4. `compare_projection.py` 对比 `profile-output-03/front.png` 与 `reference-profile.png`（配合 `annotations.example.json`）返回 `PASS`（IoU `1.0`、P95 `0.0 px`、`region:stem` IoU `1.0`、孔洞数 `0`），输出 overlay 与 difference 图。
5. `blender_task.py` 重复运行已占用 `run_id` 时正确返回 `INVALID` (exit 2)，保留原 `example-01.json` 并写入 `example-01-attempt-1.json`。
6. `blender_task.py --emit-mcp` 生成的源码通过 `D:\DevEnv\apps\blender-mcp\src\blender_mcp\safe_mode.py::validate_code()` AST 安全检查。
7. Blender 5.3.1 Cycles GPU（OPTIX/CUDA）、`io_scene_fbx`、`io_scene_gltf2`、`wm.usd_export`、`CLOTH` 修改器与内置 `rigify` 存在性探测成功。

### 4.2 尚未实机验证 (`UNVERIFIED` / `PARTIAL`)
1. `blender_task.py --live` 与 `--live --query` 对运行中 Blender MCP 服务器的真实 stdio 回环通信。
2. `compare_projection.py --bundle` 聚合清单执行路径（代码已审阅，尚需自动化用例验证）。
3. `validated-scope.md` 中提及的历史外置样本（带通孔/天线/侧耳模板、冲突参考 36px FAIL 用例）——因样本文件不在本仓库中，无法在当前仓库内复现。
4. 多视角侧视厚度翻倍敏感性（`README.md` 声称 `depth` 从 `0.4` 改 `0.8` 时侧面 IoU 降至约 `0.50`）——需在第一阶段回归测试中用真实运行数据验证。

---

## 5. 存在的问题与技术债务

1. **展示与代码存在代差**：`README.md` 展示了 `docs/images/qinglan-preview.png`（青岚三视图），但仓库内 `blender-precision-control/` 实际只包含立方体与平面轮廓挤出示例（v1.0），没有任何角色构建、三视图解析、骨骼或材质代码。
2. **Blender 二进制路径脆弱**：未配置 `%PATH%` 时，直接运行 `blender` 命令报错；缺少跨目录与注册表/Steam 安装位置的自动发现。
3. **零自动化测试覆盖**：没有 `pytest` 测试套件，任何修改都无法快速回归验证核心执行器、投影比较器或安全护栏。
4. **本地 Builder 无沙箱预检**：`blender_task.py::run()` 对用户指定的 `builder.py` 直接 `exec_module`，缺少对 `subprocess`、`shutil.rmtree`、`eval`/`exec` 等危险原语的 AST 静态阻断，也缺少默认 `--disable-autoexec` 启动封装。
5. **依赖环境分裂**：宿主 Python (`3.11.9`) 缺少 `mcp` 包，而 `blender-mcp` 在独立 `venv` 中；Blender 内部使用自带 Python `3.13.13`。项目缺少统一的 `pyproject.toml` 与依赖隔离规范。
6. **无状态持久化账本**：虽然文档要求最多 8 次迭代、连续 2 次无改善停止并恢复最佳 `.blend`，但没有对应的账本数据结构和恢复工具。
7. **`AGENTS.md` 格式瑕疵**：当前未跟踪的 `AGENTS.md` 含较多 Markdown 转义字符（如 `\#`、`\.`、`\-`），疑似富文本导出残留，建议保留内容并在合适时机规范化。

---

## 6. 与游戏角色生产系统（三大模式）的能力差距分析

要支持 **(A) 参考图片三维重建**、**(B) 文字描述原创人物生成**、**(C) 已有模型游戏资产化**，当前能力差距如下：

| 目标能力域 | 当前仓库能力 | 目标要求差距 |
|---|---|---|
| **模块与技能体系** | 单一 `blender-precision-control/SKILL.md` | `MISSING`：`.agents/rules/`（8 个规范文件）与 `.agents/skills/`（11 个单一职责游戏角色技能）及统一协议 |
| **人物概念设计** | 无 | `MISSING`：`game_character/design_engine`（风格预设、服装分层、T/A-Pose、参考类型标签 `CONCEPT_REFERENCE` / `GEOMETRY_REFERENCE` / `PHOTO_REFERENCE`、三视图跨视角一致性检查） |
| **人体三维重建 (HRS)** | 无 | `MISSING`：`hrs/` 模块（图像分割与关键点、相机估计、SMPL-X 参数化适配器与开源参数人体替代方案、FLAME/DECA 身份/表情/姿态解耦、多视角联合优化与留出视角验证） |
| **游戏角色建模** | 仅基础方块与 2D 挤出 | `MISSING`：`game_character/modeling_engine`（解剖比例素体、面部五官与口腔结构、分离式服装建模、Hair Curves / 游戏发片） |
| **游戏拓扑与性能** | 无 | `MISSING`：`game_character/optimization`（高模/低模、全四边与非流形检查、UV 展开与棋盘格核验、法线/AO 烘焙、Mobile/Indie/AA/AAA 动态预算、LOD0-LOD3 与性能报告） |
| **骨骼与动画系统** | 无（仅探明内置 Rigify 可用） | `MISSING`：`game_character/animation_engine`（Rigify/游戏兼容骨架、IK/FK、权重归一化、14 类基础动作、Root Motion、ARKit 风格 Blendshapes 与口型/情绪动画） |
| **人体物理模拟** | 无（仅探明 Cloth 修改器存在） | `MISSING`：`game_character/physics_engine`（Blender 离线布料/毛发/关节约束/受击 Ragdoll 代理，严格区分离线模拟与 UE5 Chaos/Unity Cloth 实时物理） |
| **游戏引擎导出与验收** | 无（仅探明内置 FBX/glTF/USD 可用） | `MISSING`：FBX/glTF/USD 导出管线、UE5/Unity 坐标系与缩放适配、导出后**重新导入 Blender 自动验真**（骨骼层级、蒙皮、动画轨道、BlendShape、材质槽、LOD） |
| **统一调度与数据契约** | 无 | `MISSING`：`orchestrator.py`、统一 JSON 数据模型（`human_profile.json`、`character_project.json` 等）、断点恢复与任务目录隔离 |
| **安全与模型授权审计** | 仅运行级说明 | `MISSING`：`docs/MODEL_LICENSE_AUDIT.md`（SMPL-X/FLAME/DECA 代码 vs 权重商业限制标注与非商用警告、禁止未经授权下载大模型/调收费 API/上传用户照片） |

---

## 7. 文件保护、迁移与架构演进建议

1. **零破坏保留策略**：`blender-precision-control/` 目录下现有 17 个清单文件保持**只读不改**（确保现有 Codex 用户和 `MANIFEST.json` 100% 兼容）；任何增强能力通过外层 `game_character/`、`hrs/`、`.agents/` 与 `scripts/` 增量扩展。
2. **目标仓库布局建议**：

```text
blender-master/
├── AGENTS.md                        # 保留并后续规范化
├── pyproject.toml / requirements.txt# 依赖与 pytest 配置
├── blender-precision-control/       # 原样保留 v1.0 兼容包（17 文件 SHA256 不变）
├── .agents/
│   ├── rules/                       # 8 份架构/安全/角色/拓扑/动画/测试规范
│   └── skills/                      # 11 个模块化游戏角色生产技能
├── game_character/
│   ├── core/                        # Phase 1: 环境发现、安全守卫、隔离运行器、账本恢复
│   ├── schemas/                     # 统一任务与角色数据契约
│   ├── design_engine/               # 概念设计、参考分类与多视图一致性检查
│   ├── modeling_engine/             # 参数化人体、面部精修、分层服装、毛发/发片
│   ├── optimization/                # 重拓扑检查、UV、烘焙、LOD、性能预算报告
│   ├── animation_engine/            # 骨架绑定、权重审计、动作库、Blendshape
│   ├── physics_engine/              # 离线布料/毛发/关节物理与引擎代理生成
│   ├── export_engine/               # UE5 / Unity FBX/glTF/USD 导出与重导入验真
│   └── orchestrator.py              # MODE A / B / C 统一调度器
├── hrs/                             # 独立三维人体重建模块 (core/vision/body/face/...)
├── tests/                           # 分层自动化测试（纯 Python + Blender 后台实测）
├── scripts/                         # Windows 安装与环境自检脚本
└── docs/                            # 审计、架构、许可审计、工作流、测试与阶段报告
```

---

## 8. 基于真实代码结构的分阶段实施计划

| 阶段 | 核心目标 | 主要交付与门禁 |
|---|---|---|
| **Phase 0（本报告）** | 仓库全面审计与基准保护 | Git 标签 `baseline-v1.0`、升级分支、`docs/PROJECT_AUDIT.md` |
| **Phase 1（紧随执行）** | 原有核心兼容性层与回归测试 | `pyproject.toml`、`requirements.txt`、`game_character/core/`（Blender 自动发现、安全预检、`BlenderRunner` 超时与重开验真、`CheckpointLedger`）、`tests/` 全量实跑通过 |
| **Phase 2** | Antigravity Rules & Skills 体系 | `.agents/rules/`（8 份）与 `.agents/skills/`（11 个模块化技能）+ 统一协议与入口兼容 |
| **Phase 3** | 游戏角色概念设计系统 | `game_character/schemas/` + `design_engine/`（风格/姿态/参考分层标识/三视图一致性校核） |
| **Phase 4** | HRS 三维人体与面部重建 | `hrs/`（基于已安装 OpenCV/SciPy/PyTorch 的可独立运行基线 + SMPL-X/FLAME 许可隔离适配器 + `docs/MODEL_LICENSE_AUDIT.md`） |
| **Phase 5** | Blender 游戏人物建模引擎 | `game_character/modeling_engine/`（人体素体、面部结构、分离式服装、发片/曲线） |
| **Phase 6** | 游戏拓扑、UV、烘焙与 LOD | `game_character/optimization/`（Mobile/Indie/AA/AAA 预算、UV、烘焙、LOD、性能报告） |
| **Phase 7** | 骨骼绑定、动作与表情系统 | `game_character/animation_engine/`（游戏骨架、权重审计、14 类动作生成、Blendshapes） |
| **Phase 8** | 人体物理模拟与引擎代理 | `game_character/physics_engine/`（离线布料/发丝/关节与受击代理，明确隔离实时引擎声明） |
| **Phase 9** | UE5 & Unity 导出与重导入验真 | `game_character/export_engine/`（FBX/glTF/USD 导出 + Blender 重导入全项校验） |
| **Phase 10** | 统一调度、整体验收与发布文档 | `orchestrator.py`、端到端示例角色工程、Windows 安装脚本、`TEST_REPORT.md` 与全套文档 |
