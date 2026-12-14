# 模型与依赖许可证审计报告 (`MODEL_LICENSE_AUDIT.md`)

> 本文档依据 `AGENTS.md` 核心原则第 4 条（"所有模型和依赖必须检查许可证"）与安全规范（"不下载未审核授权的模型"），对游戏角色生产与三维人体重建系统涉及的 8 类核心模型/工具链进行四维授权审计：**代码许可证**、**模型权重/资产许可证**、**训练数据授权边界**、**商用与再分发条款**，并给出可零权重落地的开源商用替代方案表。

---

## 1. 强制门禁原则（License Gate Policy）

1. **默认商用安全配置**：`ReconstructionConfig` 默认锁定 `allow_noncommercial_models=False`、`allow_model_download=False`、`allow_paid_api=False`。
2. **代码与权重严格分离**：即使某项目的 Python 适配器代码为非商用或学术协议，仓库中**严禁**预置或自动下载受限权重（如 SMPL-X/FLAME/DECA `.pkl`/`.npz`/`.ckpt`）。
3. **显式人工确认门禁**：加载任何 `NON_COMMERCIAL` 权重前，适配器必须校验：
   - 本地权重文件已由用户自行从官方授权渠道获取并置于受控路径；
   - 运行配置显式声明接受对应非商用协议（`allow_noncommercial_models=True`）；
   - 产出资产元数据中永久标记 `non_commercial_restricted=True`，禁止混入商业游戏交付包。
4. **资产产出版权区分**：区分**软件运行环境许可证**（如 Blender GPL-3.0）与**生成的三维资产文件许可证**（由用户创作/程序化生成的 `.blend`/`.fbx`/`.glb`/纹理不自动传染 GPL，但若引入第三方 CC0/AGPL 基础网格则必须遵守对应资产条款）。

---

## 2. 八大核心组件四维许可证审计表

| # | 模型 / 工具 | 代码许可证 (Code) | 模型权重 / 模板许可证 (Weights / Assets) | 训练数据与隐私边界 (Training Data) | 商用与再分发条款 (Commercial & Redistribution) | 风险等级与门禁结论 |
|---|---|---|---|---|---|---|
| 1 | **SMPL-X** (MPI-IS) | 非商业科研软件许可（SMPL-X Model License / 部分包装脚本仅限科研，Python `smplx` 封装库本身虽标 MIT/BSD 风格或受限于模型条款） | **SMPL-X Non-Commercial Research License**（严格非商用） | 扫描人体数据集（CAESAR / 3D 人体扫描库，含受保护人体体型统计主成分）；严禁反向还原受试者 | **禁止商业使用**（商业游戏、付费 SaaS、商业影视需单独向 MPI-IS / Meshcapade 购买商业授权）；**禁止随仓库/安装包再分发权重文件** | **HIGH (RESTRICTED)**：仅允许通过许可门禁适配器挂载用户本地授权权重；默认启用开源原生参数化基线 |
| 2 | **FLAME** (MPI-IS) | FLAME 官方评估代码为 **Non-Commercial Research License**（部分社区 PyTorch 重写代码为 MIT，但仍依赖官方拓扑模板） | **FLAME Non-Commercial License**（`generic_model.pkl` 等受限于非商用研究协议） | 4D 面部扫描数据集（含身份主成分与表情基，受人体生物特征与隐私条款约束） | **禁止未经授权的商业游戏/产品集成与权重再分发**；商业使用需单独签署 MPI-IS 商业许可 | **HIGH (RESTRICTED)**：禁止预置/自动下载；默认回退 `native_parametric_face` |
| 3 | **DECA** (MPI-IS) | DECA 仓库代码许可为 **Max Planck 非商用研究许可**（依赖 FLAME 模型与 VGGFace2 等预训练编码器） | **Non-Commercial Research Only**（`deca_model.tar` 及关联 FLAME/Albedo 权重） | VGGFace2（学术人脸数据，含商业/隐私限制）、VoxCeleb2、FLAME 扫描基 | **严格禁止商用与再分发**；同时受 VGGFace2/FLAME 双重上游协议约束 | **HIGH (RESTRICTED)**：仅作可选离线研究接口，商用管线默认阻断 |
| 4 | **MediaPipe** (Google LLC) | **Apache License 2.0** | 随官方包/TF Lite 模型分发，模型卡通常遵循 **Apache 2.0** | Google 内部及公开标注姿态/手部/人脸关键点数据集（具体原始样本不公开） | **允许商用与修改再分发**，需保留 Apache 2.0 版权声明与 NOTICE；注意隐私合规：严禁擅自上传用户照片到云端 | **LOW (COMMERCIAL SAFE)**：可安全用于离线 2D 关键点提取（需本地推理且保留版权声明） |
| 5 | **OpenCV** (`opencv-python`) | **Apache License 2.0**（OpenCV >= 4.5，含少量 BSD-3-Clause/MIT 组件；注意 `opencv-contrib` 含非自由专利模块如 SIFT 旧版问题，新版 SIFT 专利已过期移入主库） | 本项目仅使用标准图像处理/轮廓/GrabCut/PnP（无受限深度学习权重） | 不适用（经典计算机视觉算法；若加载外部 DNN 权重需单独审计） | **允许商用与再分发**（需保留 Apache 2.0 声明；避免引入 `OPENCV_ENABLE_NONFREE` 编译的非自由算法） | **LOW (COMMERCIAL SAFE)**：本项目核心视觉基线，已核验安装 |
| 6 | **PyTorch** (`torch`) | **BSD-3-Clause License**（含部分第三方 CUDA/cuDNN 二进制依赖条款，NVIDIA CUDA Toolkit 遵循 NVIDIA EULA 再分发规则） | 运行时框架本身不含预训练模型权重；`torchvision` 等额外权重各自带有数据集/权重协议 | 不适用（框架本体）；若使用 ImageNet/LAION 权重需单独核验 | **框架允许商用**；仅分发二进制时需遵守 BSD-3-Clause 与 NVIDIA CUDA 运行时再分发条款 | **LOW (COMMERCIAL SAFE)**：可安全用于张量优化与 GPU 加速，不自动下载 `torch.hub` 权重 |
| 7 | **Blender / Rigify** | **GNU GPL-3.0-or-later**（Blender 主程序与内置 Python 插件包括 `rigify`） | 生成的模型数据文件（`.blend`、`.fbx`、`.glb`、`.usd`、骨骼权重、动作曲线）归创作者所有；Rigify 生成的骨架与驱动脚本随场景生成（注意不嵌入 GPL 插件源码到闭源商业二进制中） | 不适用（无训练数据） | Blender 以独立子进程（`--background` CLI）运行，**产出的游戏角色资产（FBX/GLB/USD/贴图）可自由商用与再分发**；若修改并分发 Blender 本身或绑定 GPL 插件源码，须遵循 GPL-3.0 开源义务 | **LOW (PROCESS-ISOLATED COMMERCIAL SAFE)**：通过 `BlenderRunner` 独立子进程调用，输出资产无 GPL 传染 |
| 8 | **MakeHuman / MPFB2** | **GNU AGPL-3.0**（MakeHuman 主程序与 MPFB2 Blender 插件源码） | MakeHuman/MPFB2 导出的基础人体网格与默认资产通常以 **CC0 1.0 (Public Domain)** 发布（部分社区插件/服装资产可能是 CC-BY 4.0 或其他协议，需按资产包逐项检查） | 由开源社区艺术家/人体测量学统计建模构造，非受限商业人脸扫描库 | **导出的 CC0 基础人体网格可免费商用**；但若将 MPFB2/MakeHuman 的 AGPL-3.0 代码集成到网络服务/SaaS 中提供在线生成能力，**触发 AGPL-3.0 源码公开义务**；CC-BY 资产需署名 | **MEDIUM (ASSET-SAFE / CODE-AGPL)**：禁止将 AGPL 代码打包进闭源后端服务；仅可作为独立本地工具导入已审计 CC0 网格 |

---

## 3. 各组件详细审计说明

### 3.1 SMPL-X / FLAME / DECA（Max Planck Institute 系列）
- **共同风险**：代码仓库常混合 MIT/BSD 包装与 MPI-IS 非商用许可；真正卡住商业化的是 **`.pkl`/`.npz`/`.tar` 参数模型权重与拓扑主成分**。
- **合规要求**：
  1. 本仓库永不内置、永不自动 `curl`/`requests`/`gdown` 下载上述权重。
  2. `hrs/models/` 仅提供抽象适配器与本地哈希+许可证确认校验器；当 `allow_noncommercial_models=False` 时，调用任何 `smplx_gated` / `flame_gated` / `deca_gated` 后端必须立即抛出授权拦截错误并记录审计日志。
  3. 训练数据隐私：不得将用户个人照片上传至任何第三方服务器或用于重新训练生物识别模型。

### 3.2 MediaPipe / OpenCV / PyTorch（视觉与数值计算基础）
- **MediaPipe**：Apache 2.0，完全离线运行；本机可选安装（当前环境未预装时由 `hrs/vision/` 自动降级为 OpenCV/SciPy 轮廓与解剖比例关键点基线，保证零外网依赖可测）。
- **OpenCV**：Apache 2.0，严格禁用 `NONFREE` 算法；提供背景分割（GrabCut/自适应阈值）、图像质量评估（模糊度拉普拉斯方差、曝光截断）、2D 轮廓与透视/正交相机估算。
- **PyTorch**：BSD-3-Clause；仅用于本地张量与可微几何优化，禁止在未审核状态下调用 `torch.hub.load` 从外网下载未知版权权重。

### 3.3 Blender / Rigify 与 MakeHuman / MPFB2（三维制作与骨架）
- **Blender 5.3.1 & Rigify**：
  - 本项目通过 `game_character/core/runner.py::BlenderRunner` 以 `--background --factory-startup --disable-autoexec` 启动独立子进程，与宿主 Python/游戏引擎完全进程隔离。
  - Rigify 在 `--factory-startup` 下默认未启用，仅在单次会话中通过 `addon_utils.enable('rigify')` 临时开启且**不保存用户全局偏好**；生成的骨骼通过 `skeleton_spec.py` 烘焙为纯游戏变形骨骼（`root -> pelvis -> spine_01..03 -> neck_01 -> head` 及四肢），导出 `.fbx`/`.glb`/`.usd` 后不含 GPL Python 代码。
- **MakeHuman / MPFB2**：
  - 仅作为可选外部基础网格来源，使用前必须确认具体资产包为 `CC0 1.0`；不得把 AGPL-3.0 的 MPFB2 源码复制进 `game_character/` 或 `hrs/`。

---

## 4. 开源商用替代方案对照表（Open-Source Commercial-Safe Fallbacks）

当处于商业游戏生产模式（`allow_noncommercial_models=False`）或离线零外部权重环境时，系统必须无缝切换到以下商用安全的开源基线：

| 受限能力域 | 原参考/学术方案（受限） | 商用安全开源替代方案 (Fallback) | 替代方案许可证 | 本仓库实现位置 / 状态 |
|---|---|---|---|---|
| **3D 参数化人体拓扑与体型拟合** | SMPL-X (非商用研究许可) | **Native Parametric Humanoid**（基于解剖学比例参数 + 10 维开源形态基底 + `scipy.optimize` 轮廓/关键点多视角拟合）或 MakeHuman CC0 基础网格 | **Apache 2.0 / MIT (自研代码) / CC0 (网格)** | `hrs/body/` + `game_character/modeling_engine/` |
| **3D 面部身份/表情/姿态解耦** | FLAME / DECA (非商用研究许可 + VGGFace2 限制) | **Native Parametric Face**（32 维自研正交身份形变基 + 16 维表情基 + ARKit 兼容 Blendshapes + `scipy.optimize` 多帧解耦） | **Apache 2.0 / MIT (自研代码)** | `hrs/face/` + `game_character/animation_engine/` |
| **2D 人体与面部关键点检测** | 闭源云端 API / 商业姿态 SDK | **OpenCV 轮廓与解剖先验关键点基线**（零外部权重）或 **MediaPipe 本地离线适配器** | **Apache 2.0** | `hrs/vision/` |
| **高精概念设定图生成** | 付费云端生图 API（GPT Image 等） | **离线提示词工程包 + Pillow/OpenCV 参数化三视图模板合成 + 本地概念图导入**（付费 API 必须 `allow_paid_api=True` 显式授权） | **Apache 2.0 / MIT** | `game_character/design_engine/` |
| **游戏级绑定与自动蒙皮** | 商业自动绑定 SaaS（Mixamo 等线上上传服务） | **Blender 5.3.1 原生游戏骨骼 + 会话级 Rigify 烘焙 + 骨热/距离权重回退 + 4 影响数裁剪** | **独立子进程 GPL-3.0 工具产出无传染资产** | `game_character/animation_engine/` |
| **离线布料/毛发与引擎物理导出** | 专有商业物理中间件二进制插件 | **Blender `CLOTH` 修改器离线缓存 + 标准化 `ragdoll_spec.json`（UE5 Physics Asset / Unity Ragdoll 参数规格）** | **MIT / Apache 2.0 规格 JSON** | `game_character/physics_engine/` |
