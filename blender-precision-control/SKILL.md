---
name: blender-precision-control
description: Reconstruct complete, rotatable Blender models from reference images with measured silhouette, landmark and structural checks. Use for precise reference matching, fixed-camera comparisons, and shared bpy control through live MCP or background Blender.
---

# Blender 精准控制

把参考约束变成可编辑的参数化三维几何，再用固定相机和独立标注验证。先确定可观测内容；单图遮挡下的背面与未知尺寸记录为推断，不能因模型看起来合理而宣称精确还原。

## 开工与路线

1. 读取 [参考契约](references/contracts.md)，登记参考原文件、坐标与单位、相机证据、关键部件/孔、可信区域和隐藏结构假设。分辨率、EXIF方向或多视图冲突先解决；不默选先输入的参考。
2. 按 [测量与参数推导](references/measurement.md) 建立尺寸表，再按 [建模闭环](references/workflow.md) 匹配相机、制作灰模并细化结构及外观。已知尺寸优先；未知绝对尺度使用归一化单位。
3. 写任务专用 `build(scene, collection, params)`。只修改传入场景和集合；禁止清空全场景。同一实现用于两条路线，参见 [执行与恢复](references/controls.md)。
4. 相机和比较设置冻结后，按 [投影验收](references/evaluation.md) 保存原生分辨率渲染、叠图、差异图及JSON；另验侧、背、斜视、厚度、孔和连接。投影分数不证明材质或隐藏结构正确。

## 每次校正

指出当前主要误差属于相机、轮廓、部件、几何结构或外观；固定其他条件，只修改一个主要来源。比较同一候选的全部规定视图与关键项，不能在不同候选之间拼最优分数。

默认最多8次主要校正；连续2次无改善即停止，恢复最佳**已经测量**的参数、脚本、相机与`.blend`检查点，重开确认。提升主指标但破坏关键部件的版本不算改善。用户可调整预算；不要创建无止境优化器。

结果逐项标记：`PASS`满足已知门槛；`FAIL`已知目标失配；`INVALID`输入/执行/测量无效；`UNOBSERVABLE`证据不足。没有可观测项目时不能整体报PASS。

## 工具入口

- `scripts/blender_task.py`：后台运行、普通MCP源码输出及临时stdio实时客户端，统一执行核心；先检查运行ID状态再决定超时恢复。
- `scripts/compare_projection.py`：无需Blender，依赖Pillow、NumPy、OpenCV；严格同画布，显式选择灰度掩码或alpha，不自动配准、裁剪或缩放。
- `assets/task.json` 与 `assets/builder.py`：可直接运行的参数化例子。它们展示接口，不代替参考分析。
- `assets/profile-task.json` 与 `assets/profile_builder.py`：沿Y轴挤出的凹多边形截面示例，适合先锁定平面轮廓再给厚度；不含孔，轮廓必须简单且不自交。隐藏面恒定厚度须登记为假设。

最终交付保留脚本、参数、参考契约、最佳`.blend`、各规定视图、指标和未解决误差。把执行成功与还原验收分开报告。

选择路线或对外报告能力前，查看 [实测范围](references/validated-scope.md)，避免把模板测试成绩外推到所有参考类型。
