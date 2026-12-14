# 三维人体与面部重建技术指南 (`HUMAN_RECONSTRUCTION.md`)

`hrs/`（**Human Reconstruction System**）是独立、可离线运行的商用安全多视角三维人体与面部重建系统，在 **MODE A（参考图人物重建）** 中作为几何与比例重建核心，并通过 `human_profile.json` 桥接至 Blender 生产管线。

---

## 1. 严格参考类型边界 (`PHOTO_REFERENCE` vs `CONCEPT_REFERENCE`)

系统在 Pydantic 契约与管线入口处强制执行参考资产三分法：

| 类型 | 含义 | 允许进入摄影测量几何拟合 |
|---|---|---|
| `PHOTO_REFERENCE` | 真实人物多视角摄影测量照片 | 允许（可用于身高/比例/关键点/纹理拟合） |
| `GEOMETRY_REFERENCE` | 实测正交工程参考或受控扫描几何投影 | 允许辅助几何约束 |
| `CONCEPT_REFERENCE` | AI 生图、手绘概念原画、合成三视图模板 | **严禁**作为摄影测量真值（`strict_photogrammetry=True` 时抛出 `ReferenceTypeError`） |

在 `HumanReconstructionPipeline.run(..., strict_photogrammetry=True)` 中，若全部输入视角均标记为 `CONCEPT_REFERENCE`，管线立即抛出 `hrs.core.exceptions.ReferenceTypeError` 阻断重建。

---

## 2. 坐标系统与模块分层 (`hrs/`)

- **规范坐标系**（`hrs/core/coordinates.py`）：右手系、**Z 轴向上（Z-up）**、人物正面朝向 `-Y`、脚底落地平面 `Z = 0`、单位为米（`m`）。
- **子包清单**：
  - `hrs/core/`：`coordinates.py`、`schemas.py`、`exceptions.py`
  - `hrs/models/`：`license_gate.py`、`registry.py`（`LicenseGate` / `ModelRegistry`）
  - `hrs/vision/`：`quality.py`、`segmentation.py`、`keypoints.py`、`camera.py`、`consistency.py`
  - `hrs/body/`：`parametric_model.py`、`fitter.py`、`smplx_adapter.py`
  - `hrs/face/`：`parametric_face.py`、`fitter.py`、`adapters.py`
  - `hrs/texture/`：`uv_texture.py`
  - `hrs/reconstruction/`：`losses.py`、`optimizer.py`
  - `hrs/validation/`：`evaluator.py`
  - `hrs/blender/`：`exporter.py`
  - `hrs/pipeline/`：`orchestrator.py`（`HumanReconstructionPipeline`）

---

## 3. 视觉预处理与相机估计 (`hrs/vision/`)

1. **图像质量评估（`assess_image_quality`）**：检测分辨率、拉普拉斯方差清晰度（模糊度）与曝光截断/过曝比例，输出 `ImageQualityReport`。
2. **人体前景与语义分割（`segment_human_foreground`）**：结合 RGBA Alpha 通道、CIE Lab 自适应背景差分与 OpenCV GrabCut 生成前景掩码，并切分皮肤/面部/毛发/服装区域掩码。
3. **2D 关键点提取（`extract_keypoints_2d` / `HeuristicContourKeypointExtractor`）**：零外网权重的 OpenCV 轮廓与解剖先验关键点基线，提取身体、面部与手部 2D 关键点；预留受许可证检查的 `KeypointExtractorPlugin` 插件接口。
4. **相机参数估计（`estimate_camera_parameters`）**：支持透视（Pinhole）与正交（Orthographic）相机内参、方位角/仰角及外参矩阵 `[R|t]` 估计。
5. **跨视角一致性评分（`compute_multiview_consistency`）**：跨多视角评估身高比例、躯干/头身结构与 HSV 外观一致性。

---

## 4. 开源参数化人体与面部参数解耦

### 4.1 参数化人体模型 (`hrs/body/`)

- **`NativeParametricBodyModel`**：完全开源（MIT）的 NumPy/SciPy 参数化人体网格与 23 骨骼层级生成器，支持线性混合蒙皮（LBS）姿态变换。
- **`fit_body_multiview`**：基于 `scipy.optimize`（Powell）结合多视角轮廓距离场（Chamfer Distance）与 2D 关键点重投影误差拟合 `BodyParameters`（身高、肩/腰/臀/四肢比例与 10 维体型基底 `shape_betas`）。
- **`normalize_to_canonical_pose`**：将任意拍摄姿态归一化回规范 `A-Pose` 或 `T-Pose`。
- **`SMPLXAdapter`**：受 `LicenseGate` 严格保护的可选适配器；仅当本地存在已校验 SHA256 的权重文件且 `accept_noncommercial_models=True` 时加载，否则自动安全回退至 `native_parametric_body`。

### 4.2 面部身份、表情与姿态严格解耦 (`hrs/face/`)

`NativeParametricFaceModel` 与 `fit_face_multiview_decoupled`（基于 `scipy.optimize.least_squares` TRF）将面部参数严格拆分为三组正交变量：

1. **`identity_shape`（`IdentityShapeParams`）**：跨所有输入视角**共享**，表征永久骨骼与五官结构（脸宽、颧骨、下颌、鼻梁/眼距比例等）。
2. **`per_view_expression`（`ExpressionParams`）**：**逐视角独立**，吸收单张照片中的微笑（`smile`）、眨眼（`blink_left`/`blink_right`）、张嘴（`jaw_open`）、挑眉（`brow_raise`）等瞬时表情变化，防止表情污染永久身份特征。
3. **`per_view_head_pose`（`HeadPoseParams`）**：**逐视角独立**，吸收各照片的头部偏航/俯仰/滚转角（yaw/pitch/roll）及微小平移。

同样提供受 `LicenseGate` 门禁保护的 `FLAMEAdapter` 与 `DECAAdapter`，未授权或商用模式下自动回退 `native_parametric_face`。

---

## 5. 六项联合损失与七阶段优化调度 (`hrs/reconstruction/`)

`MultiViewJointOptimizer` 实现了以下六项联合目标函数：

$$
L = w_1 L_{\text{landmark}} + w_2 L_{\text{silhouette}} + w_3 L_{\text{geometry}} + w_4 L_{\text{identity}} + w_5 L_{\text{texture}} + w_6 L_{\text{regularization}}
$$

并严格按照 **7 阶段顺序调度**（`STAGE_SCHEDULE`）在训练集视角上优化，最后在**留出视角（Hold-out View）**上独立评测：

1. `stage_1_camera`：相机方位角、仰角与主点微调
2. `stage_2_body_proportions`：躯干/四肢宏观比例拟合
3. `stage_3_body_shape`：体型主成分 `shape_betas` 精细化
4. `stage_4_head_shape`：共享头部/颅面 `identity_shape` 拟合
5. `stage_5_facial_features`：逐视角表情与头部姿态解耦拟合
6. `stage_6_local_geometry`：局部顶点表面微调（带几何平滑与正则约束）
7. `stage_7_texture`：多视角加权采样与 Telea 补全 UV 反照率贴图烘焙（`bake_multiview_uv_atlas`）

### 强制留出视角评估 (`hrs/validation/evaluator.py`)

当输入视角数 $\ge 3$（或显式指定 `holdout_view_names` / `ViewInput.is_holdout=True`）时，优化器**严禁在优化过程中使用留出视角**，并在结束后由 `evaluate_holdout_and_multiview` 计算留出视角的 IoU、轮廓边界 P95 误差、关键点 RMSE 与光度 L1/PSNR，输出 `HoldoutReport`。

---

## 6. 许可证门禁与隐私边界 (`hrs/models/`)

- 默认安全配置：`allow_noncommercial_models=False`、`allow_model_download=False`、`commercial_use=True`。
- `LicenseGate` 永久阻断未经授权的远程模型权重下载（抛出 `LicenseGateError`）；SMPL-X / FLAME / DECA 等非商用科研权重仅支持用户自行提供的本地已校验文件与显式确认。详见 [`docs/MODEL_LICENSE_AUDIT.md`](MODEL_LICENSE_AUDIT.md)。
- **隐私要求**：所有视觉与重建计算均在本地离线执行，严禁擅自上传用户照片至外部服务器。
