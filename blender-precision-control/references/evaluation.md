# 投影比较与结构验收

安装比较器依赖：`python -m pip install Pillow numpy opencv-python`。无需安装bpy。测量原始尺寸并明确掩码语义：默认luminance将亮像素当主体；透明参考和渲染显式用alpha。照片先提供可靠人工或独立分割掩码，不直接把灰度照片当轮廓。

```powershell
python ./scripts/compare_projection.py --reference reference-mask.png --render render.png --render-mode alpha --contract annotations.json --out comparison.json
```

画布/方向/像素比例和验收相机先冻结，脚本不自动配准或缩放。空白、全前景、分辨率不一致为INVALID。原图和工件哈希用于溯源，不证明语义正确。

清晰模板默认：IoU≥.97，双向边界距离P95≤参考主体包围框对角线的.005，关键点最大误差≤同对角线的.01。边界包括内孔；P95可能忽略细小缺件，所以关键语义项必须单独验。阈值须事前用正反例校准冻结，照片按独立标注不确定性另定，不得失败后调宽门槛。

比较使用未舍入的浮点值，IoU恰等下限或误差恰等上限属于PASS；显示到几位小数不改变结论。已用恰等阈值与相邻可表示浮点值测试边界行为，勿手工按显示舍入值改判。

比较契约可含：

```json
{
  "threshold": 127,
  "thresholds": {"iou_min": 0.97, "boundary_p95_max": 0.005, "landmark_max": 0.01},
  "regions": [{"name":"antenna","box":[86,15,100,48],"required":true,"iou_min":0.97}],
  "landmarks": [{"name":"tip","reference":[92,20],"render":[92,20]}],
  "holes": {"expected":1,"minimum_area":4}
}
```

坐标以左上为原点，x向右y向下；像素索引整数中心。region是`[left,top,right,bottom]`半开边界，使用同一固定矩形分别截取两个掩码。语义身份由标注员保障，矩形IoU不自动识别物件；邻近其他前景也可能混入，必要时输出独立部件mask。required区域没有参考主体为INVALID；渲染缺失为FAIL。landmark为具名对应点，缺render为FAIL，不做最近点交换。未知点不进入强制列表，另记UNOBSERVABLE。

`holes`只验投影背景闭合分量，不证明三维贯通，不包含面积低于minimum_area的孔。强制孔必须显式标注或作结构检查，不能依赖IoU碰巧失败。

孔的位置用独立具名ROI约束：框须覆盖完整孔及周围实体边缘，分别比较固定区域，不能只数孔。薄凸起可在边缘保留窄ROI进行局部验收；一个仅几十像素的额外凸起可能同时通过总IoU和P95。ROI仍不能证明前景属于正确语义部件，邻物替代须检查独立部件掩码/连接点并保留裁定记录。

边界由3×3全邻域腐蚀差提取，画布外视为背景，距离采用像素中心欧氏距离。双向样本拼接、线性插值取P95，另报告各方向点数和P95；边界长度不同会改变拼接权重，因此额外孔、细凸起和局部缺件仍需独立检查或具名人工结论。

JSON含metrics/checks与输入哈希，旁存overlay和difference：灰为交集，红为参考缺失，蓝为多出。退出码PASS0、FAIL1、INVALID2、UNOBSERVABLE3。每个相机分别保存报告，任何关键项失败不得被其他视图平均掉。

完整三维另用固定侧/背/斜视灰模检查厚度、连接、穿插及已知剖面。新渲染增加的是模型观察面，不是新的参考真值。最佳版本必须来自同一参数/相机/几何候选；禁止非等比拉伸图像、逐视图换模型或用参考纹理遮掩错误轮廓。

## 外观比较单独立项

轮廓比较使用前景掩码，与颜色差异分离。外观比较先冻结世界、灯光、曝光、OCIO配置、view_transform/look/gamma和输出编码；在线性数据或统一显示编码下选一种比较域，不能混用。透明图的alpha=0像素颜色不参与色差，半透明边缘需声明预乘约定，避免除零及背景污染。

先用中性材质和颜色测试块排查色彩链，再逐项调材质与光。真实照片的白平衡/色调映射未知时，只在可信色块报告条件性误差，整体绝对色准为UNOBSERVABLE。自建换光测试能检查材质稳定性，但不能增加原参考的真实光照证据。


## 聚合一个候选

每张投影报告加`--run-id candidate-01`；结构报告也写相同run_id、status、测量方法与证据路径。预先建立清单，不能事后删掉失败视图：

```json
{"run_id":"candidate-01","checks":[{"name":"front","report":"front-score.json"},{"name":"side","report":"side-score.json"},{"name":"known-through-hole","report":"hole-review.json"},{"name":"unseen-back-material","report":"back-material.json","required":false}]}
```

运行`python scripts/compare_projection.py --bundle acceptance.json --out acceptance-result.json`。强制项优先级INVALID、FAIL、UNOBSERVABLE、PASS；选修未知单列，不能算已通过项。任何报告run_id不一致或未绑定时INVALID。清单哈希与各报告哈希保留，文件名相同不代替候选绑定。

