---
name: human-reconstruction
description: Perform offline 3D human body reconstruction from multi-view PHOTO_REFERENCE or calibrated GEOMETRY_REFERENCE images using HRS vision segmentation, 6-term joint optimization, 7-stage schedule, hold-out view validation, and license-gated SMPL-X fallback.
---

# 三维人体重建 (`human-reconstruction`)

> 发现与兼容：本技能由 Antigravity 通过 `.agents/skills/human-reconstruction/SKILL.md` 发现；刚体/单部件投影比对继续沿用 `blender-precision-control/scripts/compare_projection.py`。

## 调用条件 (Call Conditions)

- 触发场景：`MODE_A_REFERENCE_RECONSTRUCTION`，当输入包含真实多视角照片（`PHOTO_REFERENCE`）或标定正交几何图（`GEOMETRY_REFERENCE`）且需要重建三维人体体型与姿态时。
- 前置条件：输入参考图已通过 `game-character-design` 完成资产类型登记，且无 `CONCEPT_REFERENCE` 被伪标为摄影测量真值。

## 输入与输出数据契约 (I/O Data Contracts)

- **输入契约**：
  - `game_character/schemas/models.py::ReconstructionConfig`（`schemas/reconstruction_config.json`）：包含 `input_references`、`holdout_views`（默认 `["oblique"]`）、`cameras`、`loss_weights`（`LossWeights` 6 项权重）、`stages`（7 阶段列表）、`body_backend` 与许可开关（`allow_noncommercial_models`、`allow_model_download`）。
- **输出契约**：
  - `game_character/schemas/models.py::HumanProfile`（`schemas/human_profile.json`）：更新 `body`（`BodyParams`：右手 Z-up、`height_m`、肩/臀/腰/臂/腿/头身比、`shape_betas`、`rest_pose`）。
  - `QAReport`：含图像清晰度/曝光质量分、各阶段拟合收敛残差及**留出视角（`holdout_views`）误差报告**。
  - `checkpoints/` 下的中间 OBJ/JSON 网格与骨架载荷。

## 分步执行流程 (Step-by-Step Workflow)

1. 读取 `schemas/reconstruction_config.json`，调用 `get_photogrammetric_references()` 过滤并校验所有参考图均为 `PHOTO_REFERENCE` 或 `GEOMETRY_REFERENCE`。
2. 运行 `hrs/vision/` 执行前景分割（GrabCut/自适应背景）、服装与身体区域掩码、2D 关键点提取及图像质量评估（分辨率、拉普拉斯方差清晰度、曝光截断），低于 `min_image_quality_score` 的图像标记警告或拦截。
3. 估算正交/针孔相机参数（`CameraSpec`），保留 `holdout_views` 不参与拟合。
4. 检查模型许可门禁：默认使用商用安全的 `native_parametric`（NumPy/SciPy/PyTorch 开源参数化人体）；仅当 `allow_noncommercial_models=True` 且本地授权权重已存在时，才允许 `smplx_gated` 适配器加载 SMPL-X。
5. 按 `RECONSTRUCTION_STAGES` 顺序执行 7 阶段 6 项联合损失优化（`camera -> body_proportions -> body_shape -> head_shape -> facial_features -> local_geometry -> texture`），并将姿态归一化至标准 `T-Pose` 或 `A-Pose`。
6. 在 `holdout_views` 上计算轮廓 IoU 与关键点重投影误差，写入 `QAReport` 并持久化到 `human_profile.json` 与 `character_project.json`。

## 错误处理与断点恢复 (Error Handling & Recovery)

- **许可阻断**：若 `body_backend="smplx_gated"` 但 `allow_noncommercial_models=False` 或缺失本地权重，立即拒绝加载并记录审计日志，按配置回退 `native_parametric` 或中止并保存失败状态。
- **单视图深度缺失**：单图无法观测的背面/厚度维度必须写入 `QAReport.unobservable_items` 并标记 `UNOBSERVABLE`，禁止汇报伪造精确度。
- **阶段断点恢复**：每阶段结束后保存检查点；中断后通过 `TaskWorkspace.get_resume_stage(RECONSTRUCTION_STAGES)` 从未完成阶段续跑。

## 测试与验证命令 (Verification Command)

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v hrs/tests tests/test_schemas_and_skills.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## 依赖与许可证说明 (Dependencies & License Notes)

- 商用安全默认栈：`numpy`、`scipy`、`opencv-python`（Apache 2.0）、`torch`（BSD-3-Clause）、`Pillow`。
- 受限组件门禁（见 `docs/MODEL_LICENSE_AUDIT.md`）：**SMPL-X 权重为严格非商用研究许可**，仓库不含权重且禁止自动下载；MakeHuman/MPFB2 代码为 AGPL-3.0，仅可离线导出 CC0 网格。

## 不适用场景 (Non-Applicable Scenarios)

- **不用于**纯文字描述或概念原画的自由捏人（请调用 `game-character-design` + `character-modeling`）。
- **不用于**仅做面部微笑/眨眼与身份特征解耦分析（请直接调用 `face-identity-reconstruction`）。
- **不用于**非人形刚体零件测量（请调用 `blender-precision-control/`）。
