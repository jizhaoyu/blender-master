# Blender Master

**Blender 精准控制 · 基础包** 是一个供 Codex 使用的建模技能。它帮助 AI 从参考图提取比例和尺寸，用 Blender Python 创建可编辑的模型，再用固定相机渲染并比较轮廓、局部区域和孔洞。

## 青岚 · 角色建模效果

![青岚角色模型的正面、侧面和背面渲染图](docs/images/qinglan-preview.png)

## 在 Codex 中使用

将 [blender-precision-control](blender-precision-control/) 整个目录复制到 `~/.codex/skills/` 下。若已有同名技能，请先备份。开启新会话，附上参考图和已知尺寸，然后输入：

> 使用 $blender-precision-control 根据正面和侧面参考图建立可旋转模型。先列出已知尺寸和推断项，再建立灰模，检查轮廓、厚度和孔位。交付可编辑的 .blend、四视图和误差报告。

## 运行自带示例

在仓库根目录打开 PowerShell。确保可以运行 Blender 和 Python，投影比较需要 Pillow、NumPy 和 OpenCV。基础包在 Windows 和 Blender 5.3.1 上测试过。

```powershell
Set-Location blender-precision-control
blender --background --factory-startup --python-exit-code 1 --python ./scripts/blender_task.py -- --config ./assets/profile-task.json
python ./scripts/compare_projection.py --reference ./assets/reference-profile.png --render ./assets/profile-output-03/front.png --reference-mode alpha --render-mode alpha --contract ./assets/annotations.example.json --out ./comparison.json
```

在 `assets/profile-output-03/` 查看模型和四视图，在 `comparison.json` 查看正面评分。再次调整模型时，给每个候选版本设置新的 `run_id` 和 `out_dir`。只运行可信来源的建模脚本。

**正面轮廓重合不能证明厚度正确。** 示例的厚度从 0.4 加倍到 0.8 后，正面轮廓 IoU 仍为 1，侧面降至约 0.50。没有侧面或实测尺寸时，应将厚度标为推断。

## 文档

- [技能入口与建模流程](blender-precision-control/SKILL.md)
- [后台运行、实时 MCP 与超时恢复](blender-precision-control/references/controls.md)
- [投影验收](blender-precision-control/references/evaluation.md)
- [实测范围](blender-precision-control/references/validated-scope.md)（历史测试未验证评分文件的权限隔离）
