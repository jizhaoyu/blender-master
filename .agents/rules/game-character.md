# Game Character Production Rule (`game-character.md`)

## 1. 三大生产模式语义边界

1. **`MODE_A_REFERENCE_RECONSTRUCTION`（参考图片三维重建）**：输入多视角照片或标定几何参考，经 `hrs/` 拟合参数化人体与解耦面部参数，再送入 Blender 建模、拓扑优化、绑定、动画与导出。
2. **`MODE_B_CREATIVE_GENERATION`（文字/概念描述原创人物生成）**：从 `CharacterGenre`（7 类风格：`sci_fi`、`fantasy`、`modern_military`、`cyberpunk`、`anime`、`realistic`、`monster_nonhuman`）、服装分层描述与姿态参数（`T-Pose` / `A-Pose`）生成三视图参考与参数化角色，再走完整制作管线。
3. **`MODE_C_GAME_PRODUCTION`（已有模型游戏资产化）**：接收已有高精度角色或第三方合法资产，执行重拓扑、UV、PBR 烘焙、`LOD0-LOD3`、游戏骨架重定向、14 类动作生成、离线/引擎物理规格配置及引擎导出重导入验真。

## 2. 参考资产三分法（严禁混用）

所有参考图在进入管线前必须通过 `ReferenceAsset` 严格分类：
- **`CONCEPT_REFERENCE`**：概念艺术/AI 生图/设定草图，仅用于比例、剪影、服装分区与配色审美参考；**系统强制禁止将其标记为 `use_as_photogrammetric_truth=True` 或充当摄影测量几何真值**。
- **`GEOMETRY_REFERENCE`**：正交工程三视图或带已知尺度/标定的几何模板图，可用于轮廓/比例约束，未标定维度必须标注 `UNOBSERVABLE`。
- **`PHOTO_REFERENCE`**：真实拍摄多视角照片，可用于 `hrs/` 视觉分割、质量评估与三维重建拟合。

## 3. 解剖结构与分离式资产标准

- **统一坐标系**：右手 Z-up，单位米（`RIGHT_HANDED_Z_UP`, `meters`），人物正面默认朝向 `-Y`（或按目标引擎导出剖面转换），双脚底面贴合 `Z = 0` 基准面。
- **分层集合组织**：Blender 场景必须使用清晰集合分层（如 `01_Body`、`02_Head_Face`、`03_Clothing`、`04_Hair`、`05_Cameras_Studio`）。
- **服装与身体分离**：夹克、护甲、靴子、手套、腰带、披风、武器等必须为**独立 Mesh 对象**（`separate_mesh_object=True`），拥有独立材质槽，严禁与素体皮肤硬合并导致穿插不可修复或无法穿脱/模拟。
- **面部精细结构与毛发规范**：面部须包含眼眶、独立眼球、眼睑、鼻梁/鼻翼、唇部、口腔内腔与下颌轮廓；毛发需按质量预算支持 `blender_curves` 与游戏发片（`hair_cards` + `hair_proxy_mesh`）。
