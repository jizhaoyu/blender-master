---
name: face-identity-reconstruction
description: Reconstruct 3D face geometry from multi-view or multi-expression photos while strictly decoupling permanent identity_shape from transient expression and head_pose, with license-gated FLAME/DECA adapters and open-source fallback.
---

# 面部身份与表情解耦重建 (`face-identity-reconstruction`)

> 发现与兼容：本技能由 Antigravity 通过 `.agents/skills/face-identity-reconstruction/SKILL.md` 发现，与 `human-reconstruction` 共享 `HumanProfile` 与 `ReconstructionConfig` 契约。

## 调用条件 (Call Conditions)

- 触发场景：需要从单张或多张不同表情/角度的人脸照片（`PHOTO_REFERENCE`）提取永久面容特征（`identity_shape`），并同时分离瞬时表情（`expression`）与头部姿态（`head_pose`）。
- 典型用途：多张含微笑、眨眼、张嘴的照片联合求解同一角色固定不变的头部三维结构。

## 输入与输出数据契约 (I/O Data Contracts)

- **输入契约**：
  - `game_character/schemas/models.py::ReconstructionConfig`（`schemas/reconstruction_config.json`）：指定 `face_backend`（`native_parametric_face` / `mediapipe_landmarks` / `flame_gated` / `deca_gated`）、`input_references` 与 `allow_noncommercial_models`。
- **输出契约**：
  - `game_character/schemas/models.py::HumanProfile.face`（`FaceParams`）：
    - `identity_shape`（`FaceIdentityParams`）：32 维永久形状系数 + 眼距/鼻长/下颌/颧骨/唇厚/耳比（`identity_locked=True`）；
    - `expression`（`FaceExpressionParams`）：每帧独立表情系数与 `[0,1]` 范围的 Blendshape 权重；
    - `head_pose`（`FaceHeadPoseParams`）：每帧独立的 `yaw_deg` / `pitch_deg` / `roll_deg` 与位移。

## 分步执行流程 (Step-by-Step Workflow)

1. 验证输入面部参考均为 `PHOTO_REFERENCE` 或已标定 `GEOMETRY_REFERENCE`；利用 `hrs/vision/` 裁剪人脸区域并检查关键点可见性与清晰度。
2. 检查 `face_backend` 授权状态：默认采用开源 `native_parametric_face`（或本地离线 `mediapipe_landmarks`，Apache 2.0）；若请求 `flame_gated` / `deca_gated`，校验本地权重哈希及 `allow_noncommercial_models=True`。
3. 调用 `hrs/face/` 执行多帧联合优化（`scipy.optimize`）：
   - 跨全部照片共享同一组 `identity_shape` 变量；
   - 为每张输入图像分配独立的 `expression` 与 `head_pose` 变量，使微笑/眨眼/转头增量被 `expression` 与 `head_pose` 吸收。
4. 导出中性标准化表情网格（`neutral_normalized=True`）及各输入帧对应的表情残差评估，写入 `schemas/human_profile.json`。
5. 执行验证断言：比较中性脸与带表情脸拟合后的 `identity_shape` 漂移量，确认身份向量稳定未受表情污染，记录 `QAReport`。

## 错误处理与断点恢复 (Error Handling & Recovery)

- **FLAME/DECA 未授权拦截**：未开启 `allow_noncommercial_models=True` 或缺少本地官方权重时，立即拦截并记录错误，不尝试任何网络下载，安全回退至 `native_parametric_face`。
- **大角度遮挡**：侧脸遮挡半边五官时，未观测侧参数依据对称先验标记为推断，不得宣称双侧实测精度。
- **持久化恢复**：身份求解结果保存至 `checkpoints/face_identity.json` 与 `schemas/human_profile.json`，失败时按 `TaskWorkspace.record_stage_failure` 记录并支持单步重跑。

## 测试与验证命令 (Verification Command)

```powershell
D:\DevEnv\apps\Python\Python311\python.exe -m pytest -v hrs/tests -k "face"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## 依赖与许可证说明 (Dependencies & License Notes)

- 商用安全栈：`numpy`、`scipy`、`opencv-python`（Apache 2.0）、`mediapipe`（可选，Apache 2.0）。
- 非商用限制（见 `docs/MODEL_LICENSE_AUDIT.md`）：**FLAME** 与 **DECA** 模型权重及 VGGFace2 衍生组件仅限非商用科研，禁止纳入商用游戏分发。

## 不适用场景 (Non-Applicable Scenarios)

- **不用于**游戏运行时嘴型动画或Blendshape K帧制作（请调用 `character-animation`）。
- **不用于**在 Blender 中构建口腔牙齿、眼球、眼睑等高精拓扑子结构（请调用 `character-modeling`）。
- **不用于**全身肢体比例拟合（请调用 `human-reconstruction`）。
