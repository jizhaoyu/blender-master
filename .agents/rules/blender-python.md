# Blender Python Rule (`blender-python.md`)

## 1. 可执行文件发现与启动参数

- 本机环境（Windows 11）中 Blender 5.3.1 位于 `D:\soft\Steam\steamapps\common\Blender\blender.exe`，**未加入系统 `%PATH%`**。
- **严禁**硬编码 `"blender"` 命令或假设其在 `PATH` 中；必须始终通过 `from game_character.core import discover_blender, BlenderRunner` 定位并执行。
- 无头任务标准启动参数：
  `--background --factory-startup --disable-autoexec --python-exit-code 1`
  （若需打开已有 `.blend` 继续阶段任务，去掉 `--factory-startup`，但必须保留 `--background --disable-autoexec --python-exit-code 1`）。

## 2. Blender 5.3.1 API 兼容底线

- **Action / Slotted Actions**：Blender 5.x 引入分层与槽位动画系统（`action.slots` / `action.layers`）。编写任何关键帧或曲线读写代码前，必须检查 Blender 5.3.1 实际 API（如使用 `keyframe_insert` 并兼容 `action.slots` / `channelbag`），严禁盲写旧版 `action.fcurves` 导致 `AttributeError`。
- **2D 多边形三角化**：`mathutils.geometry.tessellate_polygon` 在 Blender 5.3 返回面索引元组，禁止按旧版坐标结构解包。
- **会期插件启用**：`--factory-startup` 下 `rigify` 等内置插件默认未开启，必须按需在当前会话内调用 `addon_utils.enable('rigify')`，**严禁**调用 `bpy.ops.wm.save_userpref()` 修改用户全局偏好。
- **Principled BSDF**：避免按局部语言名称索引节点插槽，应优先使用标准英文标识或安全属性查找；导出器 `bpy.ops.export_scene.fbx` / `gltf` / `bpy.ops.wm.usd_export` 参数名须经实机探测确认。

## 3. 隔离、上下文与编码规范

- Builder 脚本应尽量直接操作 `bpy.data` / `bmesh` / `mathutils`，仅在必须使用 `bpy.ops` 时显式构造安全上下文（`bpy.context.temp_override(...)`）。
- 仅在传入的隔离 `Scene` 与 `Collection` 内操作，禁止破坏或清空用户原有场景；禁止注册全局 `bpy.app.handlers` 或 `timer` 污染其他工程。
- 所有脚本与 JSON 读写必须显式使用 `encoding="utf-8"`（读取兼容 `utf-8-sig`），禁止依赖 Windows 默认 GBK/CP936 代码页。
- 运行在 `BLENDER_MCP_SAFE_MODE=1` 的脚本不得引入 `os`、`sys`、`subprocess`、`eval`、`exec`、`ClassDef`、`Lambda` 或 `__future__`，须通过 `inspect_builder_script(..., strict_mcp_safe=True)` 检验。
