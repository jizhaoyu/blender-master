# 后台、实时与恢复

将示例assets复制到一个任务目录后再改参数。先定位实际Blender可执行文件并读回版本；不要猜系统路径。以下命令在任务目录运行，`blender`和`python`需解析到目标环境：

```powershell
blender --background --factory-startup --python ./scripts/blender_task.py -- --config ./assets/task.json
python ./scripts/blender_task.py --config ./assets/task.json --emit-mcp ./submitted.py
```

第一条适合独立后台任务；如用户要在已有工程继续，显式在命令中指定该`.blend`，仍使用隔离任务Scene/Collection。不要无意给现有任务添加factory-startup。

第二条输出包含**同一核心**和任务builder的普通源码，交给已有实时工具执行。核心调用静态`build`函数，避免把函数对象作为MCP不识别的动态调用目标。原验证器若拒绝，修正受支持实现或如实报告；不禁用safe mode。

若现有项目提供stdio服务，在任务JSON的mcp中填本机实际可执行文件、参数与项目cwd；timeout是会话读超时，tool_timeout可单独限制一次工具调用，默认均180秒。然后：

```powershell
python ./scripts/blender_task.py --config ./assets/task.json --live
python ./scripts/blender_task.py --config ./assets/task.json --live --query
```

此Python环境需安装已有MCP SDK；不写Codex全局配置。客户端同时检查工具错误与带运行ID的结果，`isError=false`不意味着代码成功。超时按未知执行状态处理，**先query**；若complete读取结果并核对工件，若building/rendering继续查询，若failed检查隔离场景与前置检查点。NOT_FOUND才支持进一步判断是否重新提交；网络不可达不等于未执行。不要多执行者同时写同一Blender实例。

核心在首次写场景前保存`run_id-before.blend`副本，失败即停止；创建独立Scene和Collection，不清理用户场景。它不阻止任意自定义builder恶意改外部数据，必须按契约限制builder并核对原场景摘要。每个候选独立目录及run_id。检查点和输出均不得盲覆盖。完成的同一ID在同一实例可返回原结果；配置变更必须换ID。

恢复最佳版本时先保留当前任务文件，独立后台重开最佳`.blend`确认几何、相机、图像尺寸和资源路径，再在需要的GUI实例打开；文件载入会使旧RNA句柄失效，必须重新查对象。本机MCP验证器连use_scripts=False关键词也拒绝，实时加载应先确认现有自动执行偏好为False，再省略该关键词；不能悄悄改变偏好。MCP能否在加载后继续连接取决于插件，加载后先只读往返；本包不擅自安装/启用插件或保存全局偏好。

跨机器交付前打包或相对化纹理，列出字体、链接库、缓存、OCIO等外部依赖；重开一次还不足以证明没有从原机绝对路径偷读。复制到不同路径后检查、渲染，删除依赖需专门目标授权。输出导出格式需另做实际导出/导入验证；仅保存blend不能声称FBX/glTF已通过。

## 超时后的状态决策

任务、相机和MCP配置使用明确字段白名单；拼错字段会返回INVALID。`params`由builder自定。`--query`必须与`--live`一起用，不能与`--emit-mcp`混用。run_id和相机名禁止Windows设备保留名。数值必须在当前Blender的RNA硬范围内；不能把界面soft range当硬界限。当前宿主预检包括unit_scale [1e-9,1e9]、exposure [-32,32]、frame [-1048574,1048574]、samples [1,16777216]和seed [0,2147483647]；相机焦距及传感器尺寸至少1，裁剪距离至少1e-6且近端小于远端。核心再次读本机RNA范围。不同版本升级后须重测范围。

builder不可添加绑定相机的时间标记；核心拒绝此类场景，渲染后再次核对实际相机身份、矩阵及投影参数。一般自定义render handler的行为仍属于builder审查范围，不能据此宣称任意不受控脚本都被隔离。源码生成能把合法的`__future__`导入提升到源码头部，已验证CLI执行；本机原MCP safe mode拒绝`__future__`模块，所以实时builder须使用其允许的普通Python语法和导入。不得把生成源码可编译误报为该导入在实时端可执行，也不为兼容关闭safe mode。

赋值后核心按相对容差1e-6、绝对容差0检查RNA数值读回，区别正常浮点表示误差与静默改值；相机裁剪区间读回后必须仍严格有序。若两个非常接近的裁剪距离量化为同一值，任务INVALID。builder改变冻结的曝光、gamma、画布、帧、色彩变换或渲染设置也会被拒绝。相机记录保存实际有效值；此容差是参数存储容差，不是参考图的验收容差。

查询`--live --query`只读状态，绝不重交build。complete：核对config_digest、blend和每张PNG，再取结果；building/rendering：保持单写者并继续有限次数查询；failed：保留错误与检查点，修复配置后换ID；NOT_FOUND：先确认连接的是同一实例、同一端口和同一run_id，再决定重交。连接失败为未知，不等价NOT_FOUND。

使用独立查询超时，避免把原先极短tool_timeout继续用于恢复查询。查询预算用任务规模配置，例如累计180秒后输出当前状态及工件；结束等待不意味着取消Blender中的操作。需要终止时只处理本次创建且核对身份的进程，不杀用户所有Blender。


## 资源与规模预算

先用低样本灰模验证构图和几何，再按需提升细分、纹理和最终渲染分辨率；采样优化不得降低验收画布尺寸或改变mask阈值。记录对象数、最终顶点/面数、纹理尺寸、渲染时间和输出体积。小任务默认完整求值网格报告；大模型需事前选择紧凑测量方案，不能因JSON过大默默截断几何后沿用旧PASS。

资源清单逐项列路径、用途、是否打包、文件哈希和许可交付范围。纹理可打包或相对化；链接库、字体、缓存和OCIO单独验证。迁移到不同父目录后重开渲染，并检查实际依赖路径，防止新包仍从原目录读文件。技能ZIP只带可复用资源，不夹带开发时的失败blend和私有评分真值。

