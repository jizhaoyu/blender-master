# Human Reconstruction Rule (`human-reconstruction.md`)

## 1. 严格参数解耦

三维人体与面部重建（`hrs/`）必须遵守参数正交解耦原则，持久化至 `HumanProfile` (`human_profile.json`)：
- **身体参数（`BodyParams`）**：统一右手 Z-up 坐标系，记录身高（`height_m`）、肩宽/臀宽/腰围/臂展/腿长/头身比例、`shape_betas` 与 `rest_pose`（`T-Pose` / `A-Pose`）。
- **面部三大正交子空间（`FaceParams`）**：
  1. `identity_shape`（`FaceIdentityParams`）：骨骼比例与永久身份形状系数（32 维），多视角拟合时在跨帧间**保持共享锁定**；
  2. `expression`（`FaceExpressionParams`）：微笑、眨眼、张嘴、视位等瞬时表情与 16 维表情系数，**吸收单张照片的表情差异，严禁污染 `identity_shape`**；
  3. `head_pose`（`FaceHeadPoseParams`）：偏航/俯仰/翻滚与位移，与身份/表情解耦求解。

## 2. 六项联合损失与七阶段优化调度

`ReconstructionConfig` (`reconstruction_config.json`) 规定多视角联合优化遵循：
- **六项联合损失**：
  `L = w_landmark * L_landmark + w_silhouette * L_silhouette + w_geometry * L_geometry + w_identity * L_identity + w_texture * L_texture + w_regularization * L_regularization`
- **七阶段顺序调度（`RECONSTRUCTION_STAGES`）**：
  `camera` -> `body_proportions` -> `body_shape` -> `head_shape` -> `facial_features` -> `local_geometry` -> `texture`
- **图像质量门禁与留出视角验收**：输入图像必须先经分辨率、拉普拉斯清晰度与曝光截断评估；优化必须保留至少一个 `holdout_views` 留出视角（默认 `oblique`）用于交叉验证，禁止只汇报训练集拟合误差。

## 3. 真实证据口径与模型授权隔离

- 遮挡部位、单视角缺失深度及概念图推断参数必须标记 `UNOBSERVABLE` 或 `inferred`，不得伪装为高精度实测几何。
- 默认使用商用安全的 `native_parametric` / `native_parametric_face`（NumPy/SciPy/OpenCV/PyTorch 自研基线）；`smplx_gated` / `flame_gated` / `deca_gated` 仅在本地权重存在且 `allow_noncommercial_models=True` 时经授权门禁启用。
