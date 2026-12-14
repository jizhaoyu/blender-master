# 两层契约

## 参考契约（由代理维护）

至少登记一个可辨识参考、原文件SHA256、测量图方向与尺寸、视图ID及来源；参考可以先缺相机，但必须明确未知。每项尺寸/关键点/部件/孔记录来源、单位、可信区域、可见性和不确定性。为隐藏几何单列`inferred`及可编辑参数，不能作为真实恢复尺寸输出。用户指定尺寸属于任务约束；图片测量属于观测，两者冲突不得静默混合。

适用字段示例：`views`（每视图image/hash/camera/mask/landmarks）、`known_dimensions`、`semantic_parts`、`holes`、`contact_constraints`、`authority`、`conflicts`、`hidden_assumptions`。此研究型信息由任务保留，两个辅助脚本不声称自动解出它们。

完整填写例见`assets/reference-contract.example.json`，对应随包`reference-profile.png`；比较器只接收`assets/annotations.example.json`这样的精简评分契约。参考契约可保存来源与推断；不要直接交给严格比较器，否则未知字段会INVALID。该例单前视不能测出depth，故示例厚度明确为UNOBSERVABLE。

## 执行任务JSON

见可运行的`../assets/task.json`。相对路径按任务JSON所在目录解析，绝不依赖当前目录或兄弟技能。

| 字段 | 含义 |
|---|---|
| run_id | 1–48个ASCII字母/数字/下划线/连字符，每次候选唯一 |
| builder | Python脚本路径，定义build(scene, collection, params) |
| out_dir | 输出目录；各候选用独立目录，已有工件禁止覆盖 |
| params | builder自定义参数；builder负责范围、关系、有限值校验 |
| resolution | [width,height]，默认[512,512]，16–16384 |
| cameras | 至少一项，具名name/eye/target，ORTHO或PERSP；冻结投影设置 |
| engine | 默认BLENDER_WORKBENCH；Cycles/Eevee任务需实际测试自己的材料与灯光 |
| frame/unit_scale/view_transform/exposure | 默认为1/1/Standard/0；已知尺度按任务设置 |
| mcp | 实时客户端command/args/cwd及timeout/tool；CLI无需此项 |

相机支持`ortho_scale`（4）、`lens`（50mm）、`sensor_fit`（HORIZONTAL）、`sensor_width`（36）、`sensor_height`（24）、`shift_x/y`（0）、`clip_start/end`（.01/1000）。这些默认值用于受控示例，并非照片真实相机估计。

已有标定相机可额外给`rotation_euler:[rx,ry,rz]`，采用Blender XYZ欧拉角、弧度、相机局部前向-Z/上向Y；该值优先于eye→target推导的朝向，eye仍决定位置。未给时使用跟踪四元数推导；直接向上/向下的视图尤其应核对画面右/上方向，不能仅因视线相同就认定滚转一致。

`build`只能创建/修改传入场景及集合的任务数据，返回可JSON序列化的元数据。直接使用Data API；若需operator，显式上下文。共享网格/材质先复制再改。不得读取私有参考真值、改全局偏好或注册timer/handler改变其他场景。实时builder须通过所用MCP原始safe mode；禁止关闭验证器或用动态执行绕行。

报告`status=PASS`仅表示建模/渲染/保存执行成功，另包含run_id、配置/脚本/核心摘要、最终求值世界坐标几何、相机读回、Blender版本、文件路径及builder元数据。模型精度另用参考指标和结构审查判断。

## builder的参数校验顺序

在创建对象前拒绝非有限、布尔冒充数值和非正尺寸；将输入单位统一到任务单位。再检查关系，例如孔直径小于板宽减两侧壁厚、倒角半径小于局部净间距、阵列数量为正整数。派生坐标由独立尺寸计算，不能同时把左右边和总宽当互相矛盾的独立参数。

输出元数据列独立参数、派生尺寸和推断项。参数域合法后仍须测最终修改器网格：几何节点、布尔、变形和缩放可能改变实际壁厚/接触。拒绝非法输入和后验FAIL应分别记录，不能把无对象产生的失败说成造型误差。

