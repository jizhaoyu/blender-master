# Game Optimization Rule (`game-optimization.md`)

## 1. 动态质量分级预算（禁止硬编码单一面数）

`game_character/optimization/` 必须根据 `QualityTier`（`Mobile` / `Indie` / `AA` / `AAA`）、角色层级（Hero 主角 vs NPC）、摄像机距离与目标平台动态计算预算，覆盖以下维度：
- 最大三角面数（`tri_count`）与顶点数（`vert_count`）
- 材质槽数量上限（`material_slots`）与单角色骨骼上限
- 贴图分辨率预算（`texture_res`：`512` / `1024` / `2048` / `4096`）
- 强制多级 LOD 链（`LOD0` -> `LOD1` -> `LOD2` -> `LOD3`）

## 2. 拓扑与 UV 质量硬门禁

任何游戏交付资产必须通过以下可量化几何审计，结果写入 `QAReport`：
- **全四边主导与流形性**：统计 `quad_ratio`，检测并报告 `non_manifold_edges`（游戏封闭网格目标为 0）与 `degenerate_faces`（目标为 0）。
- **UV 展开与利用率**：必须存在有效 UV 层（`UVMap`），所有 UV 坐标落在 `[0, 1]^2` 主象限安全边界内且覆盖率/拉伸在合理范围内，经棋盘格预览或边界扫描验证。
- **PBR 材质与烘焙**：使用标准 `PrincipledBSDF` 材质管线；法线贴图（Normal）与环境光遮蔽（AO）烘焙需支持 GPU/CPU 安全回退（小分辨率快速验证模式可用于自动化测试）。

## 3. LOD 单调递减与交付检查

- `LOD0` 到 `LOD3` 必须命名规范（`<asset>_LOD0`..`<asset>_LOD3`）且**三角面数严格单调递减**（`tris(LOD0) > tris(LOD1) > tris(LOD2) > tris(LOD3) > 0`）。
- 所有优化指标须对照所属 `QualityTier` 预算输出明确判定：`PASS`、`WARN` 或 `FAIL`，禁止忽略超预算材质槽或零 UV 问题强行通过。
