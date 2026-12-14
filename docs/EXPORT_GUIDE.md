# 游戏引擎导出与重导入验真指南 (`EXPORT_GUIDE.md`)

`game_character/export_engine/` 负责将完成优化、绑定、动画与物理配置的角色 `.blend` 导出为 **Unreal Engine 5（UE5）** 与 **Unity** 可用的标准游戏资产格式，并强制通过**全新后台 Blender 进程重导入验真**。

---

## 1. 目标引擎配置文件 (`profiles.py`)

所有导出算子参数均在实时 Blender 5.3.1 RNA Schema 上探测并锁定：

| 目标引擎 | 核心配置函数 | 关键导出约定 | 配套清单产物 |
|---|---|---|---|
| **UE5** | `get_ue5_profile()` | `UE5_MANNEQUIN_BONES` 命名对齐、`root` 骨骼承载 Root Motion、`use_armature_deform_only=True`、`add_leaf_bones=False`、轴向 `-Z` Forward / `Y` Up（FBX）、嵌入贴图 | `ue5_export_manifest.json`、`ue5_physics_asset_spec.json` |
| **Unity** | `get_unity_profile()` | `UNITY_HUMANOID_BONE_MAP` 22 根标准 Humanoid Avatar 映射、`export_def_bones=True`、Shape Keys / BlendShapes 保留、4 骨骼影响上限 | `unity_humanoid_avatar.json`、`unity_export_manifest.json` |

---

## 2. 支持的导出格式 (`blender_export.py`)

`run_export_pipeline()` 默认导出以下 4 类格式（可按需裁剪 `formats`）：

1. **`.fbx`**（`bpy.ops.export_scene.fbx`）：包含变形骨架、蒙皮网格、LOD、Shape Keys、多动作轨道与嵌入贴图。
2. **`.glb`**（`bpy.ops.export_scene.gltf`）：glTF 2.0 二进制格式，开启 `export_animations=True`、`export_skins=True`、`export_influence_nb=4`、`export_morph=True`、`export_materials="EXPORT"`。
3. **`.usdc` / `.usd`**（`bpy.ops.wm.usd_export`）：开启骨骼、蒙皮、Shape Keys、UV、Preview Surface 材质与米制单位转换（`convert_scene_units="METERS"`）。
4. **`.blend`**：清理辅助对象后的归档工程文件。

> [!NOTE]
> 导出阶段会自动剔除物理胶囊代理（`PHYS_*`）、控制器形状（`WGT-*`）与控制骨骼/辅助物（`CTRL_*`），确保游戏网格干净无污染。

---

## 3. 强制重导入验真 (`verify_export.py`)

导出文件写入磁盘并不代表资产可用。`verify_exported_asset()` 会**另起一个全新的 `--background --factory-startup --disable-autoexec` Blender 5.3.1 子进程**，将导出的 `.fbx` / `.glb`（及可选 `.usd*`）重新导入空白场景，并依据 `ExportVerificationExpectations` 执行逐项检查，生成 `ExportVerificationReport`（`PASS` / `FAIL`）：

- **尺寸与高度包络**：检查人物总高度是否在预期容差内（`expected_height_m` ± `height_tolerance_ratio`）。
- **坐标与朝向**：检查 Z-up 正立朝向（头部骨骼 Z 坐标显著高于骨盆/足部）。
- **骨架与骨骼数**：检查存在 `ARMATURE` 对象且骨骼数量 $\ge$ `min_bone_count`。
- **蒙皮与顶点组**：检查网格包含有效顶点组及非零蒙皮权重。
- **动画与 Blender 5.x Slotted Actions**：通过 `_extract_action_stats()` 兼容遍历 `action.layers -> strips -> channelbags -> fcurves`，验证动作数量、关键帧数量与全部关键帧有限（无 `NaN`/`Inf`）。
- **面部 Shape Keys / Morph Targets**：核查所需表情通道在重导入后依然存在。
- **材质槽与 LOD 对象**：核查材质槽数量与 `*_LOD0..*_LOD3` 对象留存。

---

## 4. `VERIFIED` 与 `UNVERIFIED` 诚实边界声明

- **`VERIFIED`（本仓库自动化实测已验证）**：
  - Blender 5.3.1 导出 `.fbx`、`.glb`、`.usdc`、`.blend`；
  - 新开 `--background --factory-startup --disable-autoexec` Blender 5.3.1 进程对 `.fbx` 与 `.glb` 执行重导入结构/骨骼/权重/动作/形态键/材质/LOD 全项验真；
  - UE5 Manifest / Physics Asset Spec JSON 与 Unity Humanoid Avatar JSON 生成。
- **`UNVERIFIED`（超出本仓库离线自动化实测范围）**：
  - **在外部 Unreal Engine 5 编辑器或 Unity Editor GUI 中实际打开并导入生成的 `.fbx` / `.glb` / `.usdc`** 尚未在本机外部引擎中自动化运行（本机自动化套件仅运行 Blender 重导入校验与结构/命名规范检查）。用户将资产导入目标引擎后，应在引擎 Content Browser / Inspector 中目视复核材质实例与动画状态机连接。
