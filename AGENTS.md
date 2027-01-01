# OpticcoPilot 开发规范

修改项目前请阅读并遵守本文件。在 `optical-design` 分支开发。先读 [README](README.md) 了解当前支持的光学系统、单位和算例。旧版 `master` 只供查阅。沿用旧算法、常数或测试数据前，先用独立来源核实。

## 产品交付形态

OpticcoPilot 的最终交付目标是 **Windows 桌面应用**。用户通过 `.exe` 安装程序完成安装，之后直接启动应用，无需手动启动服务或在浏览器中输入地址。当前通过浏览器访问 `IP:端口` 的方式仅用于开发调试。

## 改动范围

- 每次改动解决一个具体问题。先找现有函数和调用入口，能在原处解决就不另建框架。 对成熟开源项目已有的计算、采样、分析和绘图入口，优先复用其公开 API，并核对版本、许可和适用边界；自己仅实现必需的适配、交互与数据整理。跨引擎数值不一致时先统一处方、真实瞳采样、像面、参考点和单位，再查算法。没有第二个实际用例时，不为将来预留插件、抽象基类、配置层或兼容分支。
- 在数据进入系统时检查类型、单位和物理条件。内部函数直接使用已校验的对象。只有参数改变、跨引擎转换或计算产生新风险时，才补相应检查。
- AGF 导入保留原始字节，统一进入持久化玻璃目录；使用现有 Optiland AGF 实色散校验，在导入核对中区分可用与缺失项，拒绝同名不同内容覆盖。工作台、ZMX、HTTP/MCP 与优化共用同一来源。
- ZAR 使用外部独立 unzar 而非自写解码（也接收解包 ZIP）；对存档原始 AGF、DAT 使用内容/存档范围隔离的引用，避免覆盖本机厂家库，支持已有顺序 ZMX 处方与普通膜层，不假装能读加密 ZEC、ZOS 或非序列。
- ZMX 导入时按 GCAT 声明顺序及 GLAS 原始 nd/Vd 解析同名材料，原始 AGF 优先，无同目录 AGF 使用 Optiland 厂家数据；核对页标注来源及缺失目录。不能把未知材料建模或近似代换。以原生 Optiland 导出的 `examples/cooke_triplet_optiland.zmx` 核对 SK16/F2、GCAT 顺序、AGF 优先、拒绝未知材料及 2817 条实光线落点。
- 只捕获当前层能处理的异常。给出出错的面号、谱线、视场或参数。未知玻璃、追迹失败和缺失结果要明确报告，禁止静默替换材料、补零、重试到成功或放宽用户指标。
- 保持改动可审查。不要顺手重写无关模块、统一升级依赖，或引入与问题无关的服务。删除确认不用的分支，保留现有用户数据和未提交的改动。

## 代码放在哪里

| 需要修改的内容 | 入口 |
| --- | --- |
| 处方、几何条件、近轴矩阵 | [model.py](opticcopilot/model.py) |
| 光线追迹、点列图、FFT MTF | [imaging.py](opticcopilot/imaging.py) |
| 优化、公差和指标判定 | [design.py](opticcopilot/design.py)，两种计算共用 `assess` |
| OS Optics、照明、外部文件复算 | [engines.py](opticcopilot/engines.py)、[illumination.py](opticcopilot/illumination.py)、[exchange.py](opticcopilot/exchange.py) |
| 工具定义和调用 | [tools.py](opticcopilot/tools.py) 的 `TOOLS` 和 `execute` |
| 模型对话、HTTP、MCP、浏览器 | [agent.py](opticcopilot/agent.py)、[api.py](opticcopilot/api.py)、[mcp_server.py](opticcopilot/mcp_server.py)、[static](opticcopilot/static/) |

工具参数只定义一次。新增工具时明确它是否使用当前处方，检查 MCP 签名和模型说明。界面负责编辑和展示，计算与达标判定留在数值模块。不要在 JavaScript、提示词和接口里各写一套判定逻辑。

## 计算结果怎样才可信

1. **先固定比较条件。** 长度用 mm，波长用 nm，视场用度，光斑半径用 μm，空间频率用 lp/mm。处方面号从 1 开始。转换到外部引擎时在接口处处理单位、符号和索引。对照结果前核实光阑、口径、材料、焦面、波长、视场和采样。
2. **保留每项要求的判定依据。** 逐波长、逐视场检查，MTF 还要区分子午和弧矢方向。频率超出计算范围时返回空值。平均值不能掩盖某个视场超差。近轴结果吻合只能验证相应的近轴量。
3. **用同一套条件复算原处方和候选。** 求解器收敛、指标合格、方案改善分别报告。保留输入处方，候选通过复核后再供用户选择。随机过程记录种子和输入参数。公差计算区分不合格与无法判定。
4. **模型提出方案，工具提供数值。** 模型只能通过已注册的工具发起计算。后续调用使用哪份处方应当可以从记录中确认。模型的文字判断不能覆盖工具结果。不要在日志、算例或提交中写入密钥和用户的私有处方。

## 如何验证改动

**默认不运行测试**：除非用户主动要求，否则默认不运行测试（包括 pytest、Chromium/Playwright 实测等），并在清单与交付说明中如实标注未运行测试及具体待验证项。以下验证命令与标准仅在用户明确要求运行测试时执行。

在仓库根目录激活 Python 3.12 虚拟环境。首次开发时安装可编辑包。

```bash
python -m pip install -e ".[mcp,test]"
python -m pytest -q
ruff check opticcopilot tests
ruff format --check opticcopilot tests
```

按改动选择验证方式，文档改动核对链接、命令和算例即可。

- **算法或引擎**　给出解析值、独立引擎或可追溯的参考值，注明单位与允许误差。不要用待测函数生成自己的标准答案。修复缺陷时用能复现问题的处方写回归测试。
- **优化或公差**　验证已知可行和不可行的条件，确认输入不变、相同种子可复现。若调整采样或改善判据，记录前后数值及原因。
- **工具或模型**　检查受影响的 HTTP、MCP 或模型调用。模拟模型响应时尽量运行真实计算，并区分协议测试与实际模型联调。
- **界面**　用双高斯算例走一遍受影响的操作。确认修改处方后旧结果失效，采用候选和撤销后数值与当前处方对应。

对外说明写清已验证的范围和仍未验证的部分。界面和文档使用自然、准确的中文。命令、参数、默认行为或适用范围发生变化时，同步更新 README。

## 每次开发都要更新这份清单

**每开发完一项，立即在本文件把对应的 `- [ ]` 改成 `- [x]`，与实现一起提交。** 手工操作和澄光调用共用这份清单。禁止过度设计，禁止过度防御，禁止折中设计。

1. **开始前**　读本文件和 README，核对当前分支、已有代码及未提交改动。按用户指定的任务找到对应条目。没有对应项就先补一行，写清输入、操作和可检查的结果。范围过大时按可独立交付的功能拆分。
2. **开发中**　从现有计算入口向外接通。计算功能应能从当前镜头和实际参数得到结果，给出单位、条件和失败原因。涉及界面、工程存档、HTTP、MCP 或澄光的部分，同步接到对应入口。只涉及界面的改动按实际交互和状态保存情况判断。
3. **逐项勾选**　勾选只表示这一行写明的功能已实现。仅有标题、菜单、接口空壳、静态图、预填结果或模型口述数值，一律不勾。只做完一部分时拆成已完成和待开发两行。外部软件可以执行的功能与本地实现分开勾选。
4. **留下依据**　新勾选的行末写上实现入口和验证情况。例如 `（design.py · 函数名，未运行测试）`。已验证时写明检查范围，数值对照注明参考来源、条件、误差或结果记录位置。用户要求不测试时跳过运行验证，如实标记，保留具体待验证项。已知结果错误或功能失效时取消对应勾选，写明缺口。
5. **提交前**　核对本轮实际改动和勾选项，保留其他条目、原有规范及历史记录。同步更新适用范围发生变化的 README。按项目约定每轮提交并推送到 `optical-design`，交付时说明本轮勾选项、剩余限制和验证状态。

## 引擎与数据边界

| 计算路径 | 现有入口 | 继续开发时必须保留的依据 |
| --- | --- | --- |
| 顺序几何、近轴、材料 | [model.py](opticcopilot/model.py)、[catalogs.py](opticcopilot/catalogs.py) | 面序、坐标系、介质、色散、温压、口径与单位。近轴量标明近轴条件 |
| Optiland 实光线与衍射 | [imaging.py](opticcopilot/imaging.py)、[aberrations.py](opticcopilot/aberrations.py)、[engineering.py](opticcopilot/engineering.py) | 点列和几何 MTF 用真实落点，畸变明确主光线及参考投影，波前和衍射使用追迹得到的光程与有效光瞳。标出遮挡、采样和频率范围 |
| 优化、结构与公差 | [design.py](opticcopilot/design.py)、[jobs.py](opticcopilot/jobs.py) | 保存变量、边界、操作数、结构、误差分布、随机种子与采样。逐结构判定，区分无效几何、超差和未确定 |
| OS Optics 与 Mitsuba | [engines.py](opticcopilot/engines.py)、[illumination.py](opticcopilot/illumination.py) | 区分当前镜头、原生项目、独立照明场景。记录光源、路径、探测器和功率收支，禁止借用其他场景结果 |
| 文件转换与 ZOS-API | [zmx.py](opticcopilot/zmx.py)、[zemax_data.py](opticcopilot/zemax_data.py)、[exchange.py](opticcopilot/exchange.py) | 列出转换项、遗漏项、依赖目录和原生版本。原生复算注明运行平台与授权条件，不把分析目录枚举当成功能完成 |
| 工作台与澄光 | [static](opticcopilot/static/)、[tools.py](opticcopilot/tools.py)、[agent.py](opticcopilot/agent.py)、[api.py](opticcopilot/api.py)、[mcp_server.py](opticcopilot/mcp_server.py) | 手工和智能体对同一输入使用相同的数值工具。保留输入版本、调用参数、候选差异和采用记录，遵守用户锁定的设计条件 |

参考 OpticStudio 帮助、ZOS-API 和开源项目时，记录影响结果的公式、约定及来源。沿用外部代码和数据前核对许可。不要把本机安装包、授权文件、私有材料库或用户工程提交到源码分支。

## 功能与引擎开发清单

本轮八项工程功能集成验证：基准版本 `68b62c5` 全量 45 项通过；新增 29 项后 Python 3.12 全量 74 项通过、0 失败（两条依赖弃用告警）。实际 Chromium 依次验证各工作台入口、导出、恢复与报告；模型使用可配置接口及协议测试服务，不代替真实模型效果或 Windows/Zemax 对照。全仓 Ruff 保留基准 110 项既有规则告警，本轮未增加。

首次整理以 `4616c64` 的代码和 README 为依据。下列已有项按源码范围登记，未在本次整理中运行测试，也未据此认定与 OpticStudio 数值一致。

### 推进顺序（以 `484cbbf` 的功能核对为起点）

优先级用于安排现有条目。下文逐项记录实现和验证，不按未勾选行数估算完成率。外部 ZOS-API、已有界面及局部模型的覆盖范围单独说明。

| 优先级 | 对应任务 | 交付依据 |
| --- | --- | --- |
| P0 | 逐面像差、全口径制造约束、需求转评价表、澄光诊断与再优化 | 能定位最差结构、波长、视场及方向，用同工况实光线复算候选，检查硬约束、公差与剩余预算 |
| P0 | 偏心、倾斜、坐标断点与返回、反射及折叠光路 | 统一追迹、布局、求解、导入的坐标和介质约定，核对局部与全局光程 |
| P1 | 独立 XY 场点、组合孔径、自由曲面、复杂面型、非球面转换及结构生成 | 覆盖求交、截光、贡献、面序变化与约束重建。区分参数分层采样与新结构设计 |
| P1 | 多目标优化、公差装调、良率、ZMX 双向转换、工程库与工作台 | 补齐多补偿器、跨列拾取、评价行与公差映射，核对附件迁移和原生回读。完善批量编辑引用、窗口停靠、三维量测和恢复 |
| P1 | 澄光长期记忆、工具、终端、候选并行与求解器续算 | 能追溯设计依据，任务恢复后保持原有权限、结构、随机状态和预算 |
| P2 | 扩展成像、双目与渐进镜片、POP、光纤、偏振、膜系、非序列、照明和杂散光 | 区分近轴、几何、复场与多路径模型，核对功率、采样、单位和适用范围 |
| P2 | STAR、加工制造、CAD、宏与脚本 | 保留实测数据来源、坐标和拟合残差，复核热致变化、机械尺寸与脚本重放 |

### 镜头数据、系统参数与多重结构

- [x] 空白顺序设计启动，样例手动加载。镜头表支持逐格编辑、批量粘贴、面属性和变量设置。（static/app.js、desktop.js）
- [x] 设置视场、波长及权重、温压、光线瞄准和偏振。（model.py、imaging.py）
- [x] 设置入瞳直径、像方空间 F/#、物方 NA、浮动光阑、近轴工作 F/#、物方半锥角。半锥角以空气物方 NA 求参考入瞳。（imaging.py）
- [x] 物方锥角支持等角度和等立体角发射。按主光线构造实光束，给出实际发射角、方向余弦、立体角权重、像面落点与失效面。几何点列、矩阵、自动净口径、几何 MTF、通量及使用主追迹的优化和公差共用采样。工作台与澄光共用 engineering 的 object_cone。（cone.py · trace_bundle / cone_report、imaging.py · trace、spot_analysis.py · standard_spot、static/engineering.js · drawCone，未运行测试）
- [ ] 为有限物距的物方光锥提供跨引擎逐光线对照。按同一物点、发射方向与权重配对，核对首个失效面及像面坐标。当前 OS 同瞳复算不适用。
- [x] 扩展视场类型，支持独立 X/Y 场点、物高、近轴像高和实像高之间的转换与反求。（model.py · Lens.field_type/fields_x、fields.py · resolve_object_fields/convert_fields、imaging.py · normalized_field_xy、zmx.py / zmx_export.py、static/desktop.js，未运行测试）
- [x] 在单元格中切换固定、变量、求解和拾取状态，显示依赖来源，保存工程后可恢复。（static/solves.js · solveDialog、static/desktop.js · variableLabels、api.py · Project，未运行测试）
- [x] 实现同名数值参数 Pickup 比例、偏移和符号联动，检测循环依赖，增删或移动镜面时维护拾取引用。（model.py · resolve_surfaces、static/solves.js，未运行测试）
- [x] 增加跨参数同量纲拾取与材料牌号联动。（model.py · resolve_surfaces、static/solves.js，长度列可跨列拾取，未运行测试）
- [x] 实现厚度 Solve，按边厚、总长或指定面间距离反求间隔，报告不可行条件。（model.py · resolve_surfaces、static/solves.js，未运行测试）
- [x] 实现近轴焦点和实光线指定高度求解，分别报告参考光线、解和残差。（optical_solves.py · solve_image、solve_report，限末面至空气像面，未运行测试）
- [x] 实现曲率求解，按指定光焦度或出射光线角度反求半径，处理平面极限。（model.py · power_terms、optical_solves.py · solve_angle，单面或双面光焦度、每系统一条实光线出射角规则，未运行测试）
- [x] 手工编辑、扫描、优化、结构增量、制造误差和澄光提交模型后，按相同依赖顺序重算拾取与厚度求解。（model.py · validate_geometry、design.py，未运行测试）
- [x] 多重结构共用变量，支持增量、物距、孔径、温压、均匀热膨胀与独立焦距要求。（design.py、static/configurations.js）
- [x] 多重结构编辑器支持结构增量独立变量、跨结构同参数增量拾取、刚性组间移动量和逐结构焦距、RMS、通光、畸变及 MTF 限值。（design.py · resolved_configurations、Configuration.build、Optimization.at_point、static/configurations.js，未运行测试）
- [x] 结构独立变量优化候选随镜头保存、复核和采用，澄光可在新结构参数上继续工作。（design.py · _solve、agent.py · run_agent、static/collaboration.js、static/project.js，未运行测试）
- [x] 相邻变焦位置间线性插值采样，检查近轴焦面偏差、共同通光口径内的空气间隙与干涉、逐色逐场通光、RMS 和 FFT MTF。（zoom.py · zoom_sweep、static/zoom.js · zoomReport，固定物距与温度，未运行测试）
- [x] 支持非等距转角、保形三次与平滑启停凸轮曲线，按节点设置或用多色全视场实光线最小 RMS 求像面补偿，报告行程限位和复算值。（cam.py · CamPath、best_detector_shift，未运行测试）
- [x] 支持运动临界位置采样和按焦差、间隙、逐色逐场像质与通光误差自适应加密，报告剩余区间和加密依据。（zoom.py · _refine、static/zoom.js · zoomReport，未运行测试）
- [x] 支持登记镜片外径和固定同轴阶梯镜筒，检查等高边台、片间间隙、轴向禁入区与径向预留，随工程保存行程并导出运动坐标。（assembly.py · assembly_limits、assembly_check、static/zoom.js、static/project.js，未运行测试）
- [x] 变焦行程对全结构 BOREGAP 行增加筒段交叠和径向预留的临界位置，列出节点与插值位置的配合数据并导出 CSV。（cam.py · critical，zoom.py · _sample，static/zoom.js，未运行测试）
- [ ] 扩展镜缘倒角、运动压圈、非轴对称装配体及实体遮光，核对接触位置与遮挡光线。

### 顺序光线追迹与面型引擎

- [x] 有限物距和无穷远同轴透射系统，支持平面、球面、圆锥面、径向 A3 至 A10 非球面和逐面光线数据。（model.py、imaging.py、aberrations.py）
- [x] 实现局部坐标、偏心、倾斜、坐标断点及返回，输出局部和全局交点、法线与方向余弦。（model.py · Surface / surface_frames / require_coaxial、imaging.py · optic / trace、aberrations.py · trace_path / single_ray、tools.py、static/app.js / workspace.js / diagnostics.js / plots.js / space.js / analysis-view.js；Python 3.12 全量 pytest 267 通过 / 1 跳过，含 tests/test_coordinates.py 7 项：倾斜平板解析 Snell 偏移与光程、Order 0/1 互逆与三种坐标返回、偏心球面解析求交、三维复合偏倾非球面矢量 Snell（误差 < 1e-11）、倾斜像面局部点列及全部同轴专用入口显式拒绝；全部前端脚本通过 node --check，未运行 Chromium 交互实操或授权 OpticStudio 对照，反射折叠光路与 ZMX COORDBRK 互转另行开发）
- [x] 支持反射面、折反射及折叠光路，正确处理传播方向、介质顺序和光程。（model.py · Surface.is_mirror / Lens.has_mirrors / propagation_signs / require_transmissive / _matrix / first_order / minimum_gap / validate_geometry、optical_solves.py · _axial / solve_image、imaging.py · optic / chief_ray / trace / polychromatic、aberrations.py · trace_path / field_survey / yni_contributions、engines.py / zmx_export.py / zoom.py / diagnosis.py / engineering.py / pupil.py / wave_optics.py / reporting.py / design.py / tools.py、static/app.js / workspace.js / diagnostics.js / plots.js / space.js / solves.js / workbench.css；Python 3.12 全量 pytest 273 通过 / 1 跳过，含 tests/test_mirrors.py 6 项：单抛物面镜解析焦距/矢高净距/矢量反射/恒定光程与衍射极限 MTF、经典卡塞格林双镜四类孔径与零球差恒定光程、N-BK7 曼金折反射镜介质回传与拾取/近轴焦点求解/多色 MTF、45° 折叠镜与透镜双约定（Zemax 负厚度与翻转局部 +Z）全局交点/方向/光程等价（误差 < 1e-11）、90° 离轴抛物面镜解析聚焦与带符号恒定光程（误差 < 1e-10），以及全部纯透射限定模块与 HTTP 422 显式拒绝；全部前端脚本通过 node --check，修改文件 Ruff 零新增告警。未运行 Chromium 交互实操或授权 OpticStudio 对照；仅支持理想反射面 coating="ideal"，反射膜系、反射系统优化/公差/工程分析及 ZMX MIRROR 互转另行开发）
- [x] 支持双向柱面与环曲面，按 Toroidal 的 Y 基圆及 A2 至 A14 偶次系数和 X 旋转半径，复用 Optiland 0.7.0 求交、矢高和法线。接入面属性、逐面交点残差、XZ/YZ 截面曲率与 CSV、实光线点列和方向 RMS、三维线框、顺序 ZMX 固定面型参数转换。面间隙用第一象限网格和 SciPy 局部极小值搜索，不能证明不存在更窄的干涉。（model.py · Surface.geometry / _validate_toroid / _toroidal_gap、imaging.py · optic / trace、aberrations.py · trace_path、engineering.py · surface_data、static/workspace.js / space.js、zmx.py / zmx_export.py，未运行测试）
- [x] 同轴透射处方按面段和谱线输出 XZ/YZ 近轴焦距、焦面、主面、反主面、节点与反节点。将 Optiland 几何斜率矩阵换算为约化斜率，与本地逐面矩阵核对，分方向处理无焦。接入追迹摘要、分析窗口、镜头表选区、CSV、澄光与 HTTP/MCP。（model.py · cardinal_axis / _matrix、imaging.py · cardinal_points / trace、engineering.py · cardinal_points 分支、static/engineering.js · drawCardinalPoints。按用户要求未运行测试。待核对单个柱面折射界面，n=1 到 1.5、Ry=50 mm、Rx 无限、A₂=0，解析预期 XZ 无焦，YZ 像方焦距 150 mm、主面均在顶点、两节点均在 +50 mm，绝对误差 ≤1e-8 mm。另待核对胶合子组、非零 A₂、工作台历史与 OpticStudio。）
- [x] 同轴透射镜头按径向、X、Y 质心 RMS 快速聚焦，保留联合调焦。用双轴基点矩阵计算当前物距的近轴像距，实光线按视场和波长加权评价。支持 RMSX、RMSY、整组 EFLX、EFLY、BFLX、BFLY，区分实际光斑与近轴焦面。（imaging.py · trace / cardinal_points、optical_solves.py · axial_exit、design.py · Limits / _operand_values / _single_summary / _solve、static/manual.js / studies.js / desktop.js、agent.py，未运行测试）
- [x] 同轴透射柱面和环曲面支持 X 旋转半径及 Y 向偶次系数的共享优化、参数扫描、制造误差、灵敏度、补偿、蒙特卡洛和单件复算。ZMX 读写 TOROIDAL 的 VPAR 1 至 8 及主波长整组 EFLX/EFLY 等式软目标。（design.py · Parameter / optimize / scan / sensitivity / tolerance / replay_trial、static/plans.js / configurations.js、zmx_controls.py / zmx_export.py / zmx_merit.py，未运行测试）
- [x] 同轴透射柱面与环曲面按 XZ、YZ 分别计算近轴入瞳位置、直径和浮动光阑投影，近轴发射按物距投到统一参考面。迭代、稳健瞄准沿用 Optiland。（imaging.py · entrance_pupils、dual_pupil.py，未运行测试）
- [x] 在工作台和澄光按谱线查两向像方、近轴工作 F/# 及各视场实光线工作 F/#，可查看五条光线和导出 CSV。（imaging.py · aperture_axes、pupil.py · working_fno、static/engineering.js，未运行测试）
- [x] 同轴透射柱面与环曲面按 XZ 或 YZ 定义像方、近轴工作 F/#，逐结构在参考谱线求共同入瞳。工作台、澄光和报告保留方向。ZMX 逐结构导出固定直径，原生 FNUM 导入提示 YZ 约定。（imaging.py · _set_aperture / shared_aperture、static/app.js、zmx_configurations.py · export_aperture，未运行测试）
- [x] 同轴透射柱面与环曲面用 Optiland 主光线参考球追迹 OPD、拟合 Zernike，支持波前 RMS 扫描、全视场像差和逐场逐色 WFE、ZERN 评价。（aberrations.py · wavefront / zernike、full_field.py、advanced_analysis.py、design.py，未运行测试）
- [x] 同轴透射柱面与环曲面按两轴实际瞳点选取像面间距，计算惠更斯 PSF、MTF、离焦和视场扫描，导出采样依据和风险。（advanced_analysis.py · huygens_image / transfer_analysis、engineering.py、static/engineering.js，未运行测试）
- [x] 同轴透射柱面与环曲面按边缘方向余弦分别标定双轴 FFT PSF/MTF，支持离焦、多色、圈入能量、几何 MTF 及 STREHL、MTFT/S、POLYT/S 评价。FFT 要求两轴标定有效且相邻通光点 OPD 差不超过半波。（imaging.py · fft_psf、aberrations.py、engineering.py、design.py、static/diagnostics.js，未运行测试）
- [x] 同轴透射柱面与环曲面按物方锥角发射几何与波前实光线，复用 Optiland 有限共轭共同物点零光程。OPD、Zernike、波前扫描及评价按立体角加权，支持双轴发射角和全瞳权重 CSV。（dual_pupil.py · ObjectConeAimer、cone.py · cone_weights、aberrations.py · wavefront_pupil、static/diagnostics.js，未运行测试）
- [x] 同轴物方光锥 FFT 按发射角映射计入切趾，惠更斯按参考球面元和物方立体角加权，报告相邻相位差和积分区域。FFT 限近似线性瞳映射，惠更斯面元按邻点估计。（imaging.py · fft_pupil、advanced_analysis.py · _cone_huygens、static/engineering.js，未运行测试）
- [x] TOROIDAL 的 X 旋转半径和 Y 向偶次项支持同列拾取、面属性联动、求解报告及 ZMX PPAR。（model.py · resolve_surfaces、optical_solves.py · solve_report、static/solves.js、zmx_controls.py，未运行测试，待核对平直 X 的零值、倍率和偏移跨单位回读）
- [x] TOROIDAL 专有参数支持结构增量、跨结构拾取、联合优化及 ZMX PRAM 读写。（design.py · Configuration.build / Optimization.at_point、static/configurations.js、zmx_configurations.py，未运行测试，待核对非首列基准、结构拾取及方向焦距）
- [x] 柱面、环曲面多结构诊断按径向或指定方向 RMS、单色或复色 MTF 定位最差场，工作台和澄光共用逐色五条实光线、方向近轴量与有界试调。（diagnosis.py · diagnose / _surface_evidence、static/diagnosis.js、agent.py，未运行测试，待核对最差结构切换、两轴截光、MTF 读数与候选方案）
- [ ] 扩展 TOROIDAL 的 Zernike 叠加。
- [x] ZOS-API 逐光线对照和交互扩展核对柱面、环曲面、普通非球面的原生八列、单个面孔径及偏心。按 OpticStudio 19.4 和 ZOSPy 2.2.0 区分旋转半径、Y 偶次项及普通奇偶次项。（zos_compare.py · prescription_reference、zos_runner.py · _readback、zos_engine.py，未运行测试，待授权 Windows 核对柱面零半径、偏心孔径和逐光线交点）
- [x] 上述面型接入独立实例 DLS 与 LDE 候选复算。ZMX 逐面选列，零初值变量保留列，同列拾取保持一致，环曲面按 X/Y 报告焦距、RMS 和 CSV。（zmx_controls.py · export_controls、zos_runner.py · _mfe、zos_lde.py · _changes / _evaluation、static/zemax.js，未运行测试，待核对混合奇偶次变量、微小系数重载及双轴复算）
- [x] 复用 Optiland 0.7.0 支持 XY 多项式（Extended Polynomial）与 Zernike 自由曲面（Noll / Fringe / OSA），报告有效域（Zernike 单位圆盘与通光口径）及逐面交点残差/求交失败位置，接入面属性、XZ/YZ 表面截面、三维线框、实光线追迹、点列图及 ZMX XPOLYNOM/SZERNIKE/FZERNSAG 双向转换。（model.py · Surface.geometry / polynomial_matrix / local_geometry / validate_geometry / _toroidal_gap、imaging.py · _toroidal_mesh / trace、aberrations.py · trace_path / spot_matrix、spot_analysis.py、engineering.py · surface_data、zmx.py / zmx_export.py、static/app.js / workspace.js / desktop.js / diagnostics.js，未运行测试）
- [ ] 支持网格矢高自由曲面（Grid Sag）及自由曲面系数优化变量。
- [ ] 支持 GRIN 梯度折射率介质，按空间折射率分布积分路径及光程，提供步长控制。
- [ ] 支持菲涅尔分区表面、衍射面和全息面，追迹指定级次并核算各级能量。
- [x] 支持矩形、椭圆、多边形、中心遮拦、环形和支架，按面局部偏心与旋转组合通光和遮光。面属性预览、顺序追迹、有效入瞳、单光线与镜面足迹共用 Optiland 实体孔径。按视场和面号记录首次失效原因、导出 CSV，澄光读取逐面统计。ZMX 支持单个圆环、矩形、椭圆及对应遮光、支架与偏心，外圆仍限制通光。（apertures.py · physical_aperture / loss_reasons、imaging.py · optic、pupil.py · _trace、aberrations.py · footprint、static/apertures.js / diagnostics.js、zmx.py / zmx_export.py，未运行测试）
- [ ] 支持 ZMX 孔径拾取和 UDA 文件，保留多轮廓、缩放和旋转，核对越过 DIAM 的孔径与偏心浮动孔径在自动口径调整前后的裁切。
- [x] 自动计算通光半径、机械半径及安全余量，区分用户固定口径与自动口径。（model.py · Surface.mech / clear_mode / optical_elements / effective_mechanical_radii、imaging.py · AutoAperture / compute_apertures、zmx.py / zmx_export.py · MCSD 与 DIAM 0/1 标志（auto 省略 CLAP）、tools.py · auto_apertures、toolsets.py · aberration_spot、agent.py · PLAN_TOOLS、static/workspace.js · autoApertureDialog / surfaceProperties、static/app.js；tests/test_apertures_mtf.py 覆盖验证/保护光阑与求解/双光束记录（六角环+四方位边缘光线）/sag 极限/ZMX 往返/HTTP，变基后全量 pytest 304 通过 / 1 跳过 / 1 项为远端基准 4078631 既有失败（tests/test_agent_architecture.py::test_subagents_parallel_real_optiland_ranking_logs_adopt_and_key_isolation），Chrome 158 无头实操验证预览/应用/撤销）
- [x] 二维与三维光路按 Zemax 风格渲染净半口径与机械半直径（平边台、单片与胶合组柱面轮廓、光阑外侧刻度不遮挡光束），镜头表拆分为净半口径/机械半直径两列（20 列）。（model.py · optical_elements / effective_mechanical_radii、imaging.py · trace、static/plots.js · layoutElements / extendedSurfaceContour / render、static/space.js · drawSpace / layoutSvgSnapshot、static/index.html / workbench.css / agent-panel.js / desktop.js；node --check 全部通过，Chrome 158 无头验证双高斯 6 片玻璃多边形、1 组外侧 .stopTicks 及 20 列镜头表，0 控制台错误）
- [x] 按谱线和视场在归一化单位瞳内追迹圆形实体口径的有效入瞳边界。保留采样发现的多段通光、首截光面、边缘投影与瞄准残差，中心通光且单一外缘时报告四轴截距渐晕因子，支持快照、历史和 CSV。（pupil.py · pupil_boundary、engineering.py · engineering、static/engineering.js · drawPupilBoundary，未运行测试）
- [x] 对有效入瞳做自适应方位与径向加密，报告窄通光区间、截光面及面积收敛误差。按扇区累计两级差及边界括区面积，仍可能漏掉采样之间的窄带。（pupil.py · _radial_crossings / _integrate_spokes，engineering.py，未运行测试）
- [x] 工作台展示逐轮收敛、通光区间与最窄带，支持快照原数据重绘及 CSV。澄光摘要包括最窄带与最后一级估计。（static/engineering.js · drawPupilBoundary / drawPupilBands、static/desktop.js、agent.py · _brief，未运行测试）
- [ ] 扩展到非圆口径后再支持旋转和偏心瞳拟合。

### 像质、像差与波前

- [x] 复色 FFT MTF 诊断按同频 T/S 定位最弱结构与场号，逐谱线展示通量、像移、复 OTF 贡献及逐面证据。有界试步按相同指标复核，工作台与澄光共用。（imaging.py · polychromatic_field，diagnosis.py · diagnose，agent.py · tool_content，static/diagnosis.js。未运行测试。待核对 Cooke 三片镜的逐色复 OTF 合成、多结构异频约束、边界单侧步、缺测和 FFT 窗口联动。）

- [x] 统一标准点列图、点列矩阵、足迹与诊断的逐色瞄准，分列逐色和公共参考 RMS，按场点核对通光计数。（spot_analysis.py · standard_spot，aberrations.py · spot_matrix / footprint，未运行测试。待核对同环数逐色计数、质心 RMS 及原生共用入瞳复现。）
- [x] 把复色与单色 FFT MTF、带符号 OTF、诊断和离焦读数的真实条件传给澄光与工作台，标清报告中几何数据所属谱线，离焦扫描只计算目标场色。（imaging.py · analyze_lens，agent.py · tool_content，diagnosis.py · diagnose，aberrations.py · through_focus，未运行测试。待复核长记录回查、邻频复 OTF 和非首场离焦极值。）
- [x] 双引擎在共同频率逐场对照复色 T/S 和最弱场，列明采样与偏振条件差别。（zos_engine.py · _fft_mtf_comparison，desktop.js · independentRequest，未运行测试。待在 Windows 上用 ZOS-API 核对独立读数频率、逐场列匹配和缺测显示。）

- [x] 统一 FFT 随视场曲线、二维视场图与单场 PSF 的频率读数。支持 2–100 个场点扫描，不改镜头视场表，逐点保留失败原因。（engineering.py · _field_mtf / engineering，未运行测试。待核对 21、100 点、原场点、截光及双轴不同截止频率。）

- [x] 复查 b03c2a1、78eae26、07c4fb3。像高参考谱线由工作台设置并映射 ZMX PWAV。逐色和离焦复算保持物点，主追迹、点列矩阵、自动口径、工作 F/# 和惠更斯全场分析按 X/Y 取光线。两向像移均进入多色复 OTF。（fields.py、imaging.py · fixed_object_fields / analyze_lens、aberrations.py、advanced_analysis.py、pupil.py、zmx.py / zmx_export.py、static/app.js，未运行测试）
- [x] FFT、惠更斯 PSF、MTF 和离焦分析按场号选取同 Y 不同 X 的场点。窗口、图文、CSV、记录和澄光摘要保留场号与坐标。FFT 文本保留双轴各自频点。（model.py · Lens.field_index / field_info，aberrations.py、advanced_analysis.py、engineering.py、static/desktop.js、static/text-report.js，未运行测试）
- [x] 原生 PSF、MTF 和离焦分析传递 OpticStudio 场号，处方回读核对 X、Y、视场类型和导出的主波长。（zos_engine.py · _run_zemax_for_tool，zos_compare.py · prescription_reference，zos_runner.py · expected_readback / _readback，未运行测试）
- [ ] 复核二维选场。按同 Y、不同 X 的独立场号与全场结果逐点核对，覆盖场点坐标修改、旧会话恢复、单场及全场切换和像高参考谱线。在授权 Windows 上核对原生分析场号与处方回读，改变单个 X 后交互扩展应指出差异。
- [x] 标准点列图按场号选取二维单场或全部系统场点，图、表、文本、CSV 和历史记录保留场号与坐标。（spot_analysis.py · StandardSpot.field_indices / standard_spot、static/desktop.js / diagnostics.js / plots.js / text-report.js / workspace.js，未运行测试）
- [x] Zemax 点列按完整视场表的径向或矩形归一化发射，按场号、谱线配对，发射数或到达数不同时标明原因并留空差值。（zos_engine.py · _zemax_field_coords / _zemax_batch_spots / _attach_deltas、static/analysis-view.js · drawZemaxSpots，未运行测试，未在授权 Windows 联调）
- [ ] 核对标准点列的单场与全场。同 Y 不同 X、角度与高度场、非首参考色下，按相同六角或方格采样比较落点及 RMS，核对旧会话和 CSV。在授权 OpticStudio 对照径向及矩形归一化、零跨度轴、主光线和加权质心，确认不同到达数不输出 ΔRMS。
- [x] 实光线和偏振单光线按场号追迹同 Y 不同 X 的场点，窗口、文本、CSV 与记录保留实际视场、谱线、瞳点和入射态。（aberrations.py · SingleRay / trace_path，polarization.py · polarization_ray_trace，static/desktop.js / diagnostics.js / text-report.js / workspace.js，agent.py · _brief，未运行测试）
- [x] ZOS-API 单光线按整表换算 Hx、Hy。偏振追迹使用 SingleRayNormPolFull，同瞳几何追迹提供渐晕码，无偏振光按正交态等功率合成。（zos_engine.py · _zemax_single_ray，zos_runner.py · trace_polarized_ray，polarization.py · transverse_stokes，static/analysis-view.js，未运行测试，未在授权 Windows 联调）
- [x] 无偏振入射的光线、光瞳图与透过率保留空 Jones 参数，Zemax 原生偏振光瞳图明确提示需要指定入射态。（polarization.py · resolve_input_state / jones_parameters，zos_engine.py · _run_zemax_for_tool，未运行测试）
- [ ] 核对二维单光线。旋转对称透射镜头选 X 正负对称、Y 相同的场点与镜像瞳点，像面 X 应反号而 Y 和光程一致。检查修改坐标、旧会话、截光中止与 CSV。理想轴上光线 H/V 的 S1 应为 +1/−1，无偏振出射 Stokes 为 (1,0,0,0)，绝对误差目标 1e-10。在授权 OpticStudio 上按同一场号、谱线、瞳点、参考基和实际膜系核对像面交点、渐晕、强度及正交态合成。
- [x] 波前与固定瞳轴 OPD 截面、Zernike 按场号选点。Zernike 按系统场表或物方轴扫描，独立窗、文本、历史、快照、CSV 和澄光保留场点及失败原因。（aberrations.py · wavefront / _zernike_fields / zernike，static/desktop.js、diagnostics.js、zernike.js、text-report.js、workspace.js、agent.py · tool_content，未运行测试）
- [x] Zemax 波前图提取零坐标的原生双轴截面。单场及逐场调用 ZernikeStandardCoefficients，方向扫描调用 ZernikeCoefficientsVsField，按返回坐标绘制及导出。（zos_engine.py · _run_zemax_for_tool，static/analysis-view.js · zemaxTables / drawZemaxZernike，未运行测试）
- [ ] 复核二维波前。在 examples/singlet.json 设置 (0,0)、(3,4)、(−3,4)°，归一化 F2/F3 应为 (±0.6,0.8)，绝对误差 ≤ 1e−12。同谱线、同采样下 Px 截面镜像，OPD 差 ≤ 1e−7 λ。核对单场与逐场、负向扫描、有限物距和像高场单位、截光断线、预设和历史回读。在授权 Windows OpticStudio 逐项对照波前网格、标准系数和方向扫描的场密度、符号与单位。
- [x] 评价函数、逐场 RMS 限值和优化按系统场号选点，区分同 Y 不同 X 的场点。同步编辑器、方案、澄光、报告和导出。（design.py · Operand.field_indices / _operand_report / Limits.rms_limit、pupil.py · pupil_boundary、wave_optics.py · wave_operand_values、static/studies.js · operandEditor、zmx_merit.py · _encode / _decode，未运行测试）
- [ ] 扩展其余分析窗，按视场序号区分同 Y 不同 X 的场点。核对二维场的局部子午方向、交叉方向余弦、各色瞳映射和独立 ZOS-API 对照。
- [x] 修正 26cf702 的径向空变像面模拟。传感器像元按覆盖面积积分，分区在源像素端加权，RGB 通道共用参考色理想像高。照度、主光线和 PSF 失败时返回对应条件。（image_fiber.py · image_simulation、static/diagnostics.js / desktop.js，未运行测试）
- [x] 3D 仿真固定传感器与相机视场，按可见深度分层追迹，在同一像面叠加各层 PSF，分开目标运动和平台抖动。（image_fiber.py · image_simulation、imaging.py · fft_psf、stage-3d.js · captureFrame，未运行测试）
- [x] 3D 仿真按可见目标报告几何采样，区分热像与微光预览、实算条件和对焦状态，取消缺失参数的虚构判读。（stage-3d.js · showLive、image_fiber.py · _apply_spectral_mode，未运行测试）
- [x] 3D 仿真统一实时与扫描输入，按实际斜距扫描，镜头或场景变化时清除旧结果，关闭时释放资源。（stage-3d.js · simulate、desktop.js / project.js，未运行测试）
- [x] 3D 按矩形探测器列数、行数和像元间距逐像元计算，光敏面积参与光电子估算。固定焦面静态分层不依赖选中项，按像面内掩码对焦，分开全场和目标 SNR。（image_fiber.py · stage_projection / image_simulation，未运行测试）
- [x] 3D 复用计算任务取消与进度，距离和气象扫描保留有效格并逐格标出失败条件。同步原图和结果的局部放大、区域统计、灰度剖面与导出。（stage-3d.js · traceFrame / simulate / stageComparison，未运行测试）
- [x] 工程保存和恢复场景、模型源文件、机位、选择和仿真设置，分标签管理。关闭仿真窗口后保留场景。（api.py · Project、project.js / desktop.js / stage-3d.js，未运行测试）
- [ ] 对照 1920×1080、4 μm、填充率、部分出框和空场，核对切换选中目标时固定像面不变、信噪比、扫描失败格、取消旧任务、局部剖面和工程往返。（未运行）
- [ ] 核对窄视场、零视场、前后景分别对焦、空场和遮挡、实时与 1× 扫描一致性、扫描中改处方、失败后导出及关窗重开。用 Cooke 12 / 30 m 双物面比较 128 与 256 网格的像元标定，以均匀线段方差核对长曝光。（tests/test_image_fiber_batch3.py 和 WebGL 联调，未运行）

- [x] 实光线点列、光线扇形图、场曲畸变、纵向像差、光线足迹、OPD 和六阶 OSA/ANSI Zernike 拟合。（imaging.py、aberrations.py）
- [x] 标准点列图复用 Optiland 0.7.0 官方 SpotDiagram 实际采样和绘图 API，主光线或质心参考、六角环或奇数方格采样，保留绝对落点与 RMS/GEO。通过 OS Optics 0.18.0 公开 trace_system_pupil 直接追迹同处方、同波长、同实际入瞳/像面的光线（无穷远、近轴瞄准、受支持单色几何），逐光线配对落点和截光差异并导出。双高斯 25 mm EPD、546.074 nm、8 环、0/10/15° 每场 217 条，质心 RMS 16.405777/46.334995/83.907094 μm；两引擎最大实光线绝对落点差 5.33e-11 μm（同一输入瞳平面，不是独立瞳位置求解）；4 项回归及 Chromium 原生图/对照/CSV/报告/副窗验证。Zemax 实机对照仍待完成。（spot_analysis.py · standard_spot）
- [x] 按标准多色点列图重新布局：每个视场独立图格，默认全部真实谱线共享主光线参考或按谱线权重求综合质心，区分波长/视场颜色及符号，保留横向色差、综合色及单色同参考 RMS/GEO、绝对像面落点；Optiland 0.7.0 DataMaterial 保留实际谱线 n/k（含膜层），同一主谱线入瞳，单次原生多波长 SpotDiagram 数据，Matplotlib 组合绘图；支持全部/单选波长和视场、可调六角/偶数或奇数方格/随机密度、图格宽度 μm、Airy 椭圆、OS 同瞳逐谱线复算、CSV/JSON/报告/副窗和 HTTP/MCP/澄光。原生 CookeTriplet 样例（examples/cooke_triplet_optiland.json，480/550/650 nm、0/14/20°、550 nm 参考、方格每轴 21 点）2817 个绝对像面落点逐点一致，原生像高 0/12.41979467/18.13602593 mm；设置和 Chromium 工作台流程测试。随机采样不冒称 Zemax 扰动；用户未提供 Zemax 处方/渐晕，未验证 Zemax RMS/GEO 全等。
- [x] 单色 FFT PSF 与 MTF、几何 MTF、多色衍射 MTF、惠更斯 PSF 与截面、离焦分析及二维视场 RMS、通光和 MTF。（imaging.py、engineering.py、aberrations.py）
- [x] OPD、单场 Zernike、物方光锥及波前 RMS 随波长和离焦按场号选择二维物点，窗口和导出保留 X/Y 及单位。待核对同 Y 不同 X 的零离焦 RMS、旧快照和扫描切换。（aberrations.py · wavefront / zernike、advanced_analysis.py · wave_distribution、engineering.py、static/desktop.js、tests/test_advanced_analysis.py，未运行测试）
- [x] 多色三维 MTF 和一维截面在相同频率网格插值复 OTF 后施加逐色像移，按方向限制 Nyquist 范围，支持负频率及奇数点惠更斯网格。（advanced_analysis.py · _transfer_surface、imaging.py · _otf_from_psf，未运行测试）
- [x] 完整瞳面网格（num_rays=grid、FFT=2×grid）FFT PSF/MTF，工作台可切换单色与复色。主追迹与离焦共用有限窗口 PSF 的归一化复 OTF，移除仅部分入口叠加的理想瞳插值修正。恢复零离焦一致性断言 atol=1e-10。旧版 Cooke 550 nm 对照记录仅适用于当时的实现。（imaging.py · fft_psf / _otf_from_psf、advanced_analysis.py · _transfer_axes、tests/test_advanced_analysis.py，未运行测试）
- [x] 分析窗口底部 Zemax 风格「绘图 | 文本」标签切换，提供中文等宽对齐纯文本报告及复制/导出 TXT，覆盖主分析窗、副窗快照和独立实时分析窗（保留原有「原始数据」JSON 查看器）；已修复 ZMX 导入 `WAVM` 波长转换及文本/图表波长浮点尾数显示（如 `486.09999999999997` → `486.1 nm`）。（zmx.py · _prescription、static/text-report.js · textWave / formatAnalysisText / copyPlainTextReport / exportPlainTextReport、static/plots.js · drawQualityAnalysis、static/desktop.js · createAnalysisTextView / attachAnalysisTabs / keepAnalysis / createIndependentAnalysis / setupDesktop、static/index.html / workbench.css / diagnostics.js；先前版本已通过 HTTP/Chrome 158 校验；本次波长格式化改动按默认规范未运行测试，待验证旧工程存档及新导入 ZMX 显示）
- [x] 当前结构、标称像面的全视场 × 全波长点列图矩阵，统一 X/Y 标尺，质心参考及逐格 RMS、到达/发射数。（imaging.py 现有 trace、static/plots.js、diagnostics.js；Python 3.12 下新增 API 回归 2 项通过；Chromium 实际工作台验证 1×3、2×3、改参失效、报告与副窗；全量 25 通过，2 项在原分支同样失败）
- [x] 扩展点列矩阵到离焦、多重结构、独立或公共质心与主光线参考，显示横向色移并逐格报告缺失值。（aberrations.py · spot_matrix、static/plots.js，未运行测试）
- [x] 输出逐面赛德尔系数、同项正负贡献与合计，标明谱线、参考场及三级近似的适用范围。（aberrations.py · seidel_contributions、engineering.py · diagrams、static/diagnosis.js，未运行测试）
- [x] 输出逐面 YNI，保留近轴边缘光线的高度、入射侧折射率和带符号入射角。（aberrations.py · yni_contributions、static/engineering.js，未运行测试）
- [x] 计算多波长轴向色焦移，分开列出近轴焦点、实光线瞳带交轴和参考谱线。（aberrations.py · axial_color、static/diagnosis.js · drawAxialColor，未运行测试）
- [x] 同轴全视场像差报告。矩形及椭圆网格逐点追迹 OPD，标准 Zernike 拟合离焦、初级像散、初级彗差与指定项，保留方向、均值、失效原因和逐点 CSV，另列透射系统最大场的三级近似。工作台、澄光、HTTP、MCP 共用计算。（full_field.py · full_field，static/full-field.js · drawFullField，agent.py · tool_content，未运行测试）
- [x] 光瞳光程差子午与弧矢截面，采用主光线参考球，可去除倾斜和活塞；保留实际瞳轴样点与截光空值，统一坐标范围。（aberrations.py · wavefront、static/diagnostics.js；Python 3.12 新增两项截光与去项 API 回归通过，Chromium 核对双高斯离轴、截光、切换去项、报告与副窗；按用户要求删除两项过期测试，全量 27 项通过）
- [x] OPD 独立十字采样覆盖两轴瞳边，截面沿用全瞳去项平面。保留只提取六角环轴点的接口模式。（aberrations.py · wavefront、static/diagnostics.js，未运行测试）
- [x] 干涉图。以主光线参考球计算单结构对理想波或两结构同瞳 OPD 差，支持去项、条纹倍率、载频、相移和有效域。（wave_optics.py · _interferogram、static/wave-optics.js · drawWaveOptics、tools.py · wave_optics、agent.py · tool_content，未运行测试）
- [x] 傅科刀口阴影图。在像面按方向和 μm 位置遮挡复振幅，逆传播到近场，支持实测灰度图配准及 RMS 差值。（wave_optics.py · _foucault / _measured、static/wave-optics.js · drawWaveOptics、tools.py · wave_optics、agent.py · tool_content，未运行测试）
- [x] 对比度损失图。按给定频率、子午或弧矢方向分解复瞳自相关，分别输出同振幅零相位 MTF、实际 MTF 和局部相位损失。（wave_optics.py · _contrast、static/wave-optics.js · drawWaveOptics、tools.py · wave_optics、agent.py · tool_content，未运行测试）
- [x] 干涉图按子孔径发射实光线，支持任一臂为理想球面波、逐面主光线光程偏置、小偏移顶点参考与双轴工作 F 数出瞳投影。工作台读数、截面、CSV、独立窗口及澄光沿用同一计算结果，澄光可按方案结构名选臂。（aberrations.py · trace_path、wave_optics.py · _interferogram / _exit_projection、static/wave-optics.js · drawWaveOptics、agent.py，未运行测试）
- [x] FOUC 按指定刀口和实测图的配准条件计算通光交集内的阴影 RMS 差，接入评价、优化与公差。（wave_optics.py · _foucault / _measured、design.py · _operand_report，未运行测试）
- [x] MECS、MECT、MECA 复用对比度图的剪切复瞳自相关，分别评价弧矢、子午和两方向平均 MTF，同工况共用波前。（wave_optics.py · wave_operand_values / _contrast、design.py · Operand、merit_wizard.py，未运行测试）
- [x] 波前分析结果可直接追加到评价草稿，保留频率、网格、去项及实测图，支持表格往返和澄光调用。（static/wave-optics.js · addWaveCriterion / waveOperand、static/plans.js、agent.py · prepare_agent，未运行测试）
- [x] 分别实现 Fringe、Standard、Annular Zernike，保留 OSA/ANSI，输出编号、归一化、遮拦比、拟合残差和条件数。（zernike.py · fit_grid / fit_coefficients，aberrations.py · zernike，对照 OpticStudio 19.4 手册第 780–789 页，未运行测试）
- [x] 以实光线参考球计算 Zernike 系数随 ±X、±Y 视场变化，支持工作台选项、明细和 CSV、澄光与 HTTP/MCP，逐场说明缺失项。（aberrations.py · zernike、static/zernike.js · drawZernike、tools.py、agent.py · tool_content，未运行测试）
- [x] ZERN 评价行按所选制式、项数和遮拦比求解，复用同工况拟合，支持优化、公差及表格往返。（design.py · Operand / _operand_values，static/zernike.js · zernikeOperand、static/plans.js，未运行测试）
- [x] 惠更斯离焦与随视场 MTF，记录像面间距、积分采样和频率上限。支持单色与多色、监测频率下的离散极值、双向曲线、逐色 CSV 和澄光摘要。（advanced_analysis.py · huygens_image / transfer_analysis，engineering.py · engineering，static/engineering.js · drawTransferAnalysis，agent.py · _brief，未运行测试）
- [ ] 核对惠更斯扫描。对同场同色零离焦的原生频率点，与单独计算的二维 PSF 分别沿 X、Y 积分后得到的归一化傅里叶模值对照，检查 MTF(0) = 1（绝对误差 ≤ 1e-8）。指定 2 μm 间距时，检查 250 lp/mm 以上留空。固定物距、入瞳、谱线、偏振和采样，与 OpticStudio 对照离焦及随视场双向曲线和多色像移，记录差异。
- [x] 增加多色离焦 MTF、三维空间频率 MTF 和几何离焦 MTF，保留谱线权重、透过通量与共用像面参考下的像移。（advanced_analysis.py · transfer_analysis；真实两色追迹及复 OTF，验证中心截面、零频、Nyquist 边界、离焦与真实落点，Chromium 验证及数据导出）
- [x] 补齐波前 RMS 随波长、离焦和二维视场的分布，逐点报告有效光瞳采样。（advanced_analysis.py · wave_distribution、aberrations.py · wavefront_pupil；两色、截光、去项及零离焦和轴上交叉验证，Chromium 工作台）
- [x] 多色衍射与几何圈入能量、S/T 线扩散及局部均匀非相干线源能量。复用 Optiland 逐色真实光线和原生 FFT PSF，按谱线权重及透过通量加权，共同参考保留横向色差；支持指定参考谱线主光线/能量质心、圈半径和分箱、R50–R99、条带能量、入射归一圈内能量、FFT 有限窗口及像素守恒重分箱。扩展线源按像面等效宽度与局部点响应卷积，不冒称跨场扩展源。HTTP/MCP/澄光、工作台 CSV/JSON、报告和副窗。（energy_analysis.py · energy_analysis，真实 Cooke Triplet 480/550/650 nm、14°、FFT 64/六角 6 环、权重 1/3/2、100 μm 圈、25 μm 线源，直接原生 PSF/落点积分圈内比例至 1e-8、线扩散密度至 1e-9 /μm、参考切换和截光共 5 项回归；MCP stdio、Chromium 实际 Cooke/双高斯工作台设置、CSV、快照、HTML 报告、编辑失效验证；全量 100 项通过，含真实 ZAR 回归）
- [x] 修复主光线函数迁移后能量分析仍导入旧入口导致的启动失败，复用 imaging.chief_intercept。（energy_analysis.py · energy_analysis，Uvicorn 启动、tests/test_energy_analysis.py 与 tests/test_ray_operands.py 共 9 项通过，含 14° 多色衍射与几何能量的主光线、质心参考。）
- [ ] 扩展到二维扩展光源的跨视场、空间变化像质与探测器能量积分；局部均匀线源以外的分布待开发。
- [ ] 以用户图像和逐条几何光线落点计算扩展目标成像，支持非径向空间变化与探测器响应。现有径向空变 FFT 卷积单独计列。
- [ ] 实现部分相干扩展图像计算，记录光源分布、相干条件和采样间距。
- [ ] 实现双目视场重叠、水平及垂直视差分析。
- [ ] 实现渐进多焦镜片和自由曲面光瞳光焦度图、视场光焦度图及全场像差。

### 物理光学、光纤、偏振与膜系

- [x] 修正 26cf702 的偶数瞳网格相位原点、偏振分量和实光线工作 F/#。1 dB 半宽仅在覆盖主峰两侧交点时报告。（image_fiber.py · fiber_coupling / _fiber_overlap，未运行测试）

- [x] 已有近轴高斯束与同轴单模重叠计算、Jones 光瞳、膜系角度与波长扫描。（engineering.py）
- [ ] 实现 POP 复振幅传播，处理自由空间、面相位、孔径截断与重采样，逐面显示强度、相位和功率。
- [ ] 增加倾斜高斯束及光束文件读写，保留坐标、波长、束腰、复场和功率单位。
- [x] 由 Optiland 复瞳与高斯基模计算接收和系统效率。工作台设置 MFD 或 NA，扫描 X/Y 偏心、X/Y 倾斜和离焦，导出 CSV。（image_fiber.py、static/diagnostics.js / desktop.js，未运行测试）
- [ ] 按模式或接收锥计算多模光纤耦合，明确采用的模型及适用范围。
- [x] 实现逐面三维偏振光线追迹，复用 Optiland 膜层传输矩阵输出各面 s/p 振幅与相位、二向衰减、相位延迟、累计 Stokes 矢量、DOP、2×2 Jones 与 4×4 Mueller 矩阵，并接通工作台、CSV 导出与 ZOS-API 像面偏振结果。（polarization.py · polarization_ray_trace / jones_to_mueller、tools.py、api.py、zos_runner.py · trace_polarized_ray、zos_engine.py、static/index.html / diagnostics.js / analysis-view.js / workspace.js，未运行测试）
- [ ] 扩展全瞳偏振相位像差图与偏振透射光扇。
- [ ] 支持双折射介质中的普通光与非普通光传播，记录相位差和能量分配。
- [ ] 支持膜层厚度与材料联合优化、多角度光谱目标及膜厚公差。角度和波长扫描已有 s/p 反射与透射相位及相对延迟输出（engineering.py · coating_data）。

### 评价函数与优化引擎

- [x] 旋转对称面加工约束。按净半径求最大斜率、拐点数、斜率反向变化和浮动顶点最佳拟合球偏离量。（asphere_limits.py、design.py、static/studies.js，未运行测试。待核对球面、双拐点和解析抛物面）
- [x] 连续模型玻璃。共同优化多片 nd、Vd 和几何参数，吸附到可用实玻璃后按实际色散重算。二级光谱须按实材复核。（stages.py · GlassPlan / _snap、materials_catalog.py，待核对 F/d/C 及实材组合，未运行测试）
- [x] 分阶段优化。分批放开曲率、厚度、材料和多面偶次项，按净半径和允许边缘矢高给定边界，最后复核 MTF 与原始约束。（stages.py · staged_optimize、static/plans.js，待核对分阶段回退和边界，未运行测试）
- [x] 加速多变量差分并扩展 Hammer 跨盆地搜索，保持预算、起点和可重复性。（dls.py、design.py、compute_pool.py，待核对串并行一致性和多起点重放，未运行测试）
- [x] 首版接入球基底 Qbfs 与圆锥基底 Qcon 的 Q0–Q3，支持面属性、顶点曲率、加工约束、分阶段多面升阶、按单项峰值定界和偶次面等价转 Qcon。首版 Qcon 按 EVENASPH 导出，后续改为原生 QED_TYPE。（forbes.py、model.py · Surface、stages.py、static/workspace.js、static/plans.js，未运行测试。待对照 Optiland、prysm 和 OpticStudio 的归一化、矢高、斜率、实光线与换基前后结果）
- [x] Qbfs 支持圆锥基底，Qbfs 与 Qcon 升至 Q7，分阶段优化按单项峰值补齐无界 Q 变量。（forbes.py · departure / peak_departure、model.py · Surface、asphere_limits.py · slope_limits、stages.py · staged_optimize、static/plans.js，未运行测试。待对照非零圆锥下的矢高、导数、拐点和高阶变量边界）
- [x] 按 QED_TYPE / XDAT 导入导出 Q 型面、归一化半径和系数变量，接入 ZOS-API 逐项回读及原生 DLS。（zmx.py · _q_asphere、zmx_controls.py、zmx_export.py、zos_runner.py · _readback / _mfe、zos_lde.py、static/zemax.js，未运行测试。待在授权 Windows 核对长度单位、尾零项、零值变量及 DLS 保存重载）
- [ ] 对照原生 OpticStudio 样本验证 Q 型面逐光线结果与高阶递推精度，扩展 Q7 以上项。
- [x] 无限远同轴透射镜头按靶面和视角反求焦距，锁定近轴 BFL 或总长，复核全径片厚、净孔内全反射和各场到达率。（modeling.py · scale_lens、imaging.py · _check_tir、static/candidate-study.js，未运行测试，待核对前后平窗、两种锁定和临界角）

- [x] 按谱线和视场用 WFNO、SFNO、TFNO 评价实光线四边缘、弧矢和子午工作 F/#，同一工况共用追迹结果。支持需求表生成评价行。（design.py · _operand_values、pupil.py · working_field、merit_wizard.py、static/studies.js，未运行测试）
- [x] 单结构 ZMX 按原生无附加参数的 WFNO 行读写轴上主波长工作 F/#，保留目标和等效权重。多工况、硬约束不自动改写。（zmx_merit.py · _decode / _encode，未运行测试）
- [ ] 核对原始 SFNO、TFNO 记录的工况及参数顺序后接入 ZMX。
- [x] WFE 使用当前搜索或复核的环数，STREHL 使用本次评价的 FFT 网格，逐行列出采样条件。（design.py · _operand_values，未运行测试）

- [x] 评价函数支持实光线交点和方向余弦、RMS、MTF、波前、通光及几何约束。支持扫描、有界最小二乘、多起点、差分进化及联合复核。（design.py）
- [x] 评价函数 YNIP 按指定面及谱线计算近轴 YNI，支持逐色展开、优化和单结构 ZMX 独立行进出。（design.py · _operand_values、zmx_merit.py、static/studies.js，未运行测试）
- [x] 优化向导从已确认的指标生成可编辑的评价行、权重、尺度及共享变量，保留手写行、行间引用与原有结构，比较重复和冲突。支持间隔和公共口径边厚约束。（merit_wizard.py · _merge_rows / _merge_variable、static/merit-wizard.js · meritWizardPanel，tests/test_optimization_wizard.py 双结构逐行对照，Chromium 反远距工程复核）
- [x] 优化向导支持自定义瞳面采样、按谱线和视场加权或取最差 RMS、轴上上限、最小中心厚度、公共口径边厚和分段空气间隙约束。（optimization_targets.py、design.py、static/plans.js，tests/test_optimization_wizard.py。Chromium 验证预览、失效、追加及取消。间隙按半径采样 129 点。）
- [x] 优化向导生成全径最小片厚、边缘环带最小厚度及镜组轴向包络约束，逐结构预览尺寸，需求审阅与澄光共用操作数。（optimization_targets.py · optimization_targets、merit_wizard.py、static/plans.js · dimensionPreview、static/studies.js，tests/test_spacer.py、tests/workbench_smoke.py 已核对尺寸、结构、预览与编辑）
- [x] 优化向导按相邻两片之间的空气面号、隔圈内外半径和厚度计算平行端面隔圈的轴向空间、控制半径及逐结构余量，支持人工编辑和澄光复算。（assembly.py · spacer_capacity / spacer_section，design.py · SPACER，optimization_targets.py、static/plans.js。tests/test_spacer.py 用半径 1 至 3 mm 的两相同抛物面核对可用厚度 0.60 mm，含 HTTP、模拟澄光协议和真实计算，tests/test_mcp.py 经标准输入输出复算反远距。）
- [x] 复核已存评价表中的尺寸硬约束，保留原行号和适用结构，可切换隔圈余量剖面并导出 CSV。（optimization_targets.py · inspect，static/plans.js，tests/test_spacer.py、tests/workbench_smoke.py。Chromium 打开双高斯工程，采用候选后最薄处从 0.151 变为 0.540 mm，撤销恢复。）
- [x] 用库克三片、双高斯、反远距和远摄复核全径片厚、环带厚度与 S2–S3 平隔圈。（optimization_targets、optimize、merit、scan，README 平隔圈算例。四套工程重跑结果一致，20 环复核均满足演示硬约束。双高斯到达求解预算，库克三片保留原处方。）
- [x] 优化向导按用户登记的毛坯外径和阶梯筒段生成径向间隙约束，按结构查看镜片截面、控制位置和余量，复用变焦行程数据。（optimization_targets.py、static/plans.js · borePreview、static/zoom.js · assemblyInputs、static/studies.js，未运行测试）
- [ ] 优化向导扩展到成本约束。
- [x] 用反远距和远摄结构核对向导生成的制造约束与多变量优化，独立计算有效焦距和后焦距。（examples/retrofocus.json、telephoto.json，tests/test_optimization_wizard.py 核对双组近轴公式与三引擎，容差 1e-8 mm。两套镜头均在焦距 ±1% 和厚度、空气间隙限制内降低了最差 RMS。）
- [x] 评价复核表逐行显示实际值、归一残差、约束状态与平方贡献。（static/configurations.js · operandReport，未运行测试）
- [x] 扩展操作数的行引用、组合运算、条件和结构选择。（design.py · Limits、_combine_rows，static/studies.js，tests/test_merit_rows.py 覆盖前行实测值、单位、两种条件分支、结构筛选、变焦节点、优化和报告。HTTP、MCP stdio 和模拟模型调用实算通过，Chromium 验证极值来源与 CSV。组合行和限定结构行只保存在本地工程，不映射原生 ZMX。）
- [x] 用双凸单透镜、胶合双片、双曲面单透镜、有限共轭中继镜、Cooke 三片镜和双高斯复算逐面主光线、光阑残差和组合评价，核对各自的独立参考量。（tests/test_lens_family.py · 29 个工况，五套无穷远处方逐色核对矩阵、Optiland、OS Optics 的 EFL/BFL，差值小于 1e-8 mm。两引擎逐色逐场配对 2 环实光线，最大落点差小于 1e-7 μm。另检验中继镜近轴倍率 −1 和双曲面轴上等光程 47.5 mm。调焦前后 12 环结果见 README「六种镜头调焦对照」。）
- [x] 逐面显示分段与累计光程、局部入射角、入射轴夹角，支持 OPL、AOI 和物像方远心偏差 TCOB、TCIM 操作数。（aberrations.py · single_ray、model.py · sag_slope、design.py · _operand_values、static/diagnostics.js，未运行测试）
- [x] 按波长和视场用实光线波前拟合六阶 OSA/ANSI 系数，ZERN 操作数支持 j=0 至 27。（aberrations.py · zernike、design.py · _operand_values、static/studies.js · operandEditor，未运行测试）
- [x] 复用有效入瞳和 Optiland 光瞳像差图计算 VCX、VCY、VDX、VDY、VIGN、PUPX、PUPY，工作台评价函数与澄光共用数值和失效条件。（pupil.py · pupil_aberrations、design.py · _operand_values、static/studies.js · operandEditor，未运行测试）
- [x] 评价表 VIGN、VCX、VCY、VDX、VDY 可按行指定采样与面积收敛条件，优化、公差共用实光线复算，标出未收敛的工况。（design.py · _operand_values，static/studies.js · operandEditor、static/plans.js，未运行测试）
- [x] 增加主光线逐面偏离光轴的距离及光阑中心瞄准残差操作数，复用逐面光线与有效入瞳数据。（design.py · _operand_values、pupil.py · pupil_boundary、static/studies.js · operandEditor。CHRD 按指定面或全部处方面取距离 mm，AIMERR 取有效入瞳中心残差 μm。tests/test_chief_operands.py 的 6 项回归通过，12 mm 平板两色 Snell 对照容差 1e-9 mm、1e-6 μm，覆盖截光、硬约束、优化和多结构复核。双高斯 546.074 nm、15° 三种瞄准经 HTTP 与有效入瞳对照。Chromium 验证工程往返、改参失效、逐行 CSV 及平板优化候选采用与撤销。Python 3.12 全量 142 项通过，缺授权 ZAR 样本跳过 1 项。MCP stdio 和澄光模拟协议调用真实计算通过。）
- [x] 在评价函数中按面计算全口径最小轴向间隙采样值，报告最小值所在半径，核对与变焦行程的一致性。（model.py · minimum_gap，design.py · MINGAP，zoom.py · _clearance。tests/test_optimization_wizard.py 在公共通光半径内等距取 129 点，解析非球面在 r = 2 mm 处的间隙为 1.84 mm，行程三点复核误差小于 1e-12 mm。未判定样点之间的连续极小值。）
- [x] 复用矢高与 SciPy 求解采样点间的极小值，统一光学相交、间隙操作数和变焦装配的径向计算。（model.py · minimum_sag_difference / minimum_gap，assembly.py · assembly_limits，tests/test_spacer.py、tests/test_workbench.py 已核对样点间极值和禁入区）
- [x] 增加全径、边缘环带和轴向包络操作数，输出控制尺寸的面号、半径和轴向位置。（assembly.py · minimum_thickness / axial_envelope，design.py · _operand_report，tests/test_spacer.py 已核对环带与包络端点）
- [x] 计算镜片实际进入有限筒段的最大半径和单边间隙，将 BOREGAP 接入评价、优化、公差、需求审阅和澄光，区分轴向分离、接触和干涉。（assembly.py · bore_clearance，design.py · _operand_report，merit_wizard.py、agent.py，未运行测试）
- [ ] 增加材料、成本和公差灵敏度操作数。
- [x] 实现可控阻尼最小二乘 DLS，报告阻尼、步长、边界命中、评价次数和停止原因。（dls.py · damped_least_squares、design.py · _solve、static/plans.js、studies.js · solverReport，未运行测试）
- [x] 实现有界正交下降优化，按净位移旋转正交基，记录各方向区间、实测代价、接受步与原单位增量。（orthogonal.py · orthogonal_descent、design.py · _solve、static/studies.js · solverReport，未运行测试）
- [x] 实现本地 Hammer 搜索，结合自适应局部扰动、拉丁超立方分层起点与有界 DLS，保留各起点合格方案、搜索预算和逐点加密复核记录。（design.py · optimize、_solve、static/studies.js · hammerReport，本地算法，未运行测试）
- [x] 从固定几何玻璃替换扩展到替换后再优化，约束供应、色散、热特性及成本。（design.py · Substitution、GlassConstraints、substitute；原材料和各材料共用优化计划及硬约束，目录真实色散、温区平均热色散；供货和报价只采用用户填写的来源记录，未知不能满足硬约束；两项 API 回归及 Chromium）
- [x] 从当前面及真实目录按工作谱线、权重和温压查找相近玻璃，查看逐色折射率差，勾选多种牌号送入整镜替换复核，也可从选玻璃直接带入单个牌号。复核表对照原材料基准和各候选的加权 RMS、评价函数与逐色焦距。（materials_catalog.py · match_glasses，tools.py、agent.py、static/workspace.js · chooseGlass、manual.js · replaceGlass、studies.js · studyResult，同轴纯透射整镜复核复用 substitute。按用户要求未运行测试或浏览器验证。）
- [x] 玻璃替换按牌号逐结构、波长和视场对照原材料，定位最差 RMS 及最大增幅，支持导出逐工况 CSV。通过约束的备选可独立送审和收藏，保留实算镜头、重优化方案及对应基准。澄光、计算历史和候选档案可回看。（design.py · substitute、compare_fields，agent.py · _brief，static/studies.js · glassTrialPanel、candidate-study.js · studyCurves、collaboration.js · candidateArchiveSource。按用户要求未运行测试。待验证串行与并行重优化的逐场对照、候选送审及工程重开后的档案回看。）
- [x] 逐面比较非球面化收益。对同轴纯透射处方逐面拟合 A4 至指定偶次阶，报告转换误差、实际系数和径向矢高变化，按公共变量复核原结构与各方案，支持逐工况比较、候选送审与收藏、CSV、澄光和 HTTP/MCP。（asphere_study.py · asphere_study，candidate_study.py · evaluate_trials，static/candidate-study.js · asphereStudyDialog、candidateStudyPanel。按用户要求未运行测试，待核对球面零误差、奇次及降阶拟合、拾取与结构增量、同条件复核、串并行排名、锁定权限与候选回看。）
- [x] 镜头数据编辑器增删、移动和粘贴新增面时同步求解、坐标返回、需求和已有方案面号。支持从 JSON、顺序 ZMX 及工程收藏插入同轴纯透射镜头，同工况复算、逐场对照、CSV 和撤销重做。（static/solves.js · prepareSurfaceEdit、applySurfaceEdit，desktop.js · insertLensDialog、pasteSurfaces，zemax.js · readZmxFiles，candidate-study.js · studyCurves，app.js · historyEntry。复用现有方案校验、design.py · summary 和 Optiland。按用户要求未运行测试，待核对含坐标返回与拾取的增删、多重结构和公差引用、变焦镜组冲突、ZMX 附件、组合孔径与物方光锥逐场对照、撤销重做及工程重开。）
- [x] 按首末面翻转同轴透射镜片、胶合件或镜组，核对材料、面型和间隔，按当前方案复算并在工作台预览、采用与撤销，澄光与 HTTP/MCP 共用翻转入口。（reverse_elements.py · reverse_elements、engines.py · optiland_first_order、design.py · compare_fields、static/candidate-study.js · reverseDialog、reversePanel。使用 Optiland 0.7.0 SurfaceGroup.flip。按用户要求未运行测试，待实测胶合双片和非球面双次翻转、薄膜反序、焦面求解、多结构逐色近轴差值、变量边界、冲突提示、撤销重做与澄光只读回看。）
- [x] 在玻璃替换复核中按指定波长保持单片近轴光焦度，区分空气单片和单侧胶合，显示前后半径、Optiland 复核残差及重优化结果，支持 CSV、澄光与 HTTP/MCP。（model.py · element_power_terms、design.py · substitute、_match_element_power、_element_reading、static/manual.js · replaceGlass、studies.js · glassPowerTable。按用户要求未运行测试，待验证平凸、双凸、两侧胶合边界、解不可用、目录温压、多谱线、重优化和候选回看。）
- [ ] 按设计指标生成初始结构。
- [x] 手工编辑与澄光共用面序、间隔和镜组引用迁移，列出需指定的冲突。（surface_edit.py · SurfaceMap，未运行测试，待核对求解、分阶段面号、多重结构、刚体公差、补偿器、变焦毛坯与需求。）
- [x] 将空气双片或胶合双片合并为指定材料的单片，保持外顶点及参考色近轴光焦度。（modeling.py · merge_element，imaging.py · cardinal_points，未运行测试，待用 tests/test_structure.py 的单位高度近轴光线核对 10⁻⁸ D 残差及内部光阑拒绝。）
- [x] 拆片和插片检查外表面、全径厚度、各工况截光和全反射。（modeling.py · split_element、insert_element、structure_thickness，未运行测试，待核对膜层、用户气隙、自动半口径、边缘干涉和全反射面号。）
- [x] 按同工况复核结构变化前后的几何、像质及制造指标。（structure.py · _report，reporting.py · professional_report，未运行测试，待核对多结构逐色逐场、工作 F/#、畸变参考、FFT MTF 缺测和硬约束。）
- [x] 原结构与改后结构在各自映射的方案下同预算再优化。（structure.py · _optimize_pair，candidate_study.py · evaluate_trials，未运行测试，待核对种子、起点、采样、分阶段预算与失败结果。）
- [x] 工作台结构编辑与澄光接通冲突处理、审阅、采用、撤销及工程恢复。（static/structure.js · structurePanel、solves.js · prepareSurfaceEdit，agent.py · run_agent，api.py · validate_project，未运行测试，待核对锁定、冲突取消、历史回看、工程重开及 tests/workbench_smoke.py 的采用与撤销。）
- [ ] 多目标优化输出 Pareto 候选，展示像质、尺寸、成本和良率的取舍。
- [x] 可视化本地 optimize 过程。手动优化和澄光主任务按起点、试算与复核显示评价值、最差 RMS 工况和全部变量，保留失败原因，支持停止、逐步回放和 CSV。（design.py · _optimization_point、_solve、optimize，jobs.py · publish_raw_preview，static/optimization-trajectory.js、agent-panel.js、workspace.js，agent.py · tool_content、_read_record。按用户要求未运行测试。待验证串行与并行多起点、无效点、结构增量、取消与切换任务、入选点对应关系、历史回放和 CSV。）

### 公差、装调与加工制造

- [x] 公差、灵敏度和单件复算冻结名义光学解，显式指定制造误差与补偿器，保留机械联动。（design.py · manufacturing_lens、tolerance_inputs，未运行测试）
- [x] 单项灵敏度、带偏置和分组相关的三种分布抽样、单参数离散补偿、良率区间与逐件复算。（design.py、static/configurations.js）
- [x] 增加镜片及镜组偏心、倾斜、楔角、面形不规则度和 Zernike 扰动。（design.py · element_decenter_x/y_mm、element_tilt_x/y_deg、irregularity_fringes(TIRR)、zernike_mm(TEZI)，static/configurations.js、plans.js；已通过全模块导入、FastAPI 校验、2D 单位圆 TIRR PV 与 3D 刚体运动学验证，待 Windows 本机 Optiland 追迹复核）
- [ ] 增加折射率、阿贝数、熔次和膜层误差，保留同批材料关联。
- [x] 支持一般协方差矩阵与相关正态抽样，校验矩阵物理可行性并记录实际抽样统计，保留独立和原分组模式。（design.py · Tolerance、_covariance_factor、_ErrorStatistics；矩阵按误差项顺序，半正定、秩亏和异量纲校验；原种子重放、真实装调及样本统计 9 项回归，Chromium 导出）
- [x] 支持面偏心/倾斜/楔形跳动（`decenter_x/y_mm`、`tilt_x/y/z_deg`、`wedge_x/y_mm`）与玻璃折射率/阿贝数熔炼误差（`index_nd`、`abbe_vd_pct`），以及多补偿器有界联合装调（限制对称/非对称行程与分辨率，区分全结构共享与指定结构调节）。（design.py · Deviation / Compensator / modified / _apply_compensators / _adjust / tolerance / sensitivity / replay_trial、static/configurations.js / plans.js，未运行测试）
- [x] 公差向导按制造能力（Commercial / Precision / High Precision）一键生成可编辑公差表与默认补偿器。（design.py · ToleranceWizard / tolerance_wizard，tools.py / api.py，static/plans.js / configurations.js / ribbon.js；已通过 FastAPI 端到端校验；锁定设计、特定光线与批处理脚本待后续扩展）
- [x] 实现逆灵敏度（增量/上限双模式 SciPy brentq 有界寻根）与 RSS 误差预算，输出主导误差源方差占比排序并支持一键写入公差草稿。（design.py · InverseSensitivity / inverse_sensitivity / _rss_budget / sensitivity，static/plans.js / studies.js；已通过非对称寻根、边界钳制、无效点二分回退与 RSS 合成验证；成本约束良率优化待后续扩展）
- [ ] 生成 ISO 10110 零件图、镜片加工图、装配图与带单位的矢高表。
- [ ] 导出 STEP、IGES、DXF，核对坐标系、尺寸、面型误差和机械口径。

### 非序列、照明与杂散光引擎

- [x] 独立朗伯点源照明、选定面的前向散射和有限条件的二阶、四阶鬼像计算。（illumination.py、engineering.py、engines.py）
- [ ] 非序列对象编辑器支持位置、旋转、参考对象、材料、表面属性和探测器。
- [ ] 实现实体、布尔运算与 CAD 导入，处理最近交点、嵌套介质和边界法线。
- [ ] 实现非序列光线分裂、多次反射、折射、吸收及终止条件，逐路径核算功率。
- [ ] 支持 ABg、BSDF、BRDF 实测表与角度采样，报告归一化、散射方向和损耗。
- [ ] 支持 LED、激光、面光源、IES 与光线文件，核对角分布、光谱和总功率。
- [ ] 探测器查看器支持空间与角度分箱、辐照度、照度、光强、亮度和 CIE 1931、1976 色度。
- [ ] 光线数据库支持路径筛选、回放、鬼像排序、镜筒散射与杂散光来源追踪。

### 设计库、互操作与多物理场

- [x] 按场号和二维坐标复核 ZOS-API 逐光线对照、原生 DLS 及 LDE 候选，保留各场 RMS 上限和导出明细。（zos_compare.py · local_cases、zos_runner.py · native_field_coords / spot_check、zos_lde.py、static/zemax.js，未运行测试。待核对同 Y 异 X、矩形与径向归一化、工况错序及逐场上限）
- [x] ZOS-API 复核包支持有限物距、物高、近轴像高和实像高，按导出视场表写入 MFE 并回读物距、主波长和单位。（zmx_export.py · native_fields、zos_compare.py · prescription_reference / _optimization、zos_runner.py · _readback，未运行测试。待用 finite_relay 及非首参考色像高场在授权 Windows 上复核物点、MFE 和实光线交点）

- [x] 本机 AGF 与膜系数据、离线镜头检索、受限单结构 ZMX 转换及外部原生工程复算入口。（catalogs.py、zmx.py、exchange.py，ZOS-API 未实机联调）
- [x] 系统内置玻璃库统一分组：保留 Optiland 0.7.0 15 目录 1,752 条记录，将用户提供的原始 Glasscat 46 份 AGF（3,988 条材料记录，3,985 条代表波长色散通过；3 条原始异常不改造）按原字节打包为 `builtin_glasscat.zip`。内置 AGF 使用稳定 `agf:builtin-厂商:牌号`，与 Optiland 和既有自定义 AGF 不混用。ZMX 按原始目录优先、内置 AGF 次之、最后 Optiland 的顺序解析，同工作台/HTTP/MCP/澄光真实追迹、目录比较。BGF/GRIN 等非 AGF 不冒称支持。（catalogs.py · builtin_catalogs、catalog_code、catalog_validation，materials_catalog.py · _inventory，zmx.py · _glass_catalogs，static/workspace.js · chooseGlass；原始 46 份 AGF 字节一致，CDGM H-K9L 独立 Sellmeier 计算至 1e-12、真实落点至 1e-10 mm、无外源 ZMX、同名用户 AGF 隔离及旧回退验证；10 项相关测试通过，未运行全量、未构建、未进行浏览器或新 MCP 端到端测试。）
- [x] 镜头数据编辑器从选中面或面后介质单元格选玻璃，按牌号或厂商搜索，显示面号、当前介质和来源，校验后应用。设计库保留完整玻璃目录。（static/workspace.js · chooseGlass、applyGlassToSurface、openGlassCatalog，materials_catalog.py · glass_catalog；Chromium 双高斯实测同名来源、取消、校验失败、应用、旧分析过期及撤销，工作台回归通过。全量 283 项通过，1 项缺授权 ZAR 样本跳过。）
- [x] 已配置的 AGF 与 Optiland 玻璃目录浏览、筛选、分页、刷新和选材管理，玻璃图、薄透镜热光焦度图、内部透射率与替代材料比较，保留厂商、目录原始说明及 SHA-256。（materials_catalog.py · glass_catalog、material_properties；真实目录、厚度吸收、缺失值、热色散 3 项回归，Chromium；不改写供应商目录文件，不把单材料热系数当作整镜无热化结果）
- [ ] 管理膜系、散射、光源和设计模板库，导入时报告缺失材料及不支持的记录。
- [ ] 库存镜头与样板匹配，按口径、面型、焦距和机械适配筛选并复算。
- [ ] 扩展公开案例及专利结构检索，保留来源、原始单位、转换差异和使用条件。
- [x] 单结构顺序 ZMX 与 .optic.json 双向转换。复用 Optiland ZemaxFileEncoder，按面导出光学记录和实际膜层附件，支持同厂内置旧牌号、默认 COATING.DAT、分次补件、预览失败保留工程、HTTP/MCP 导出和工作台回看未映射行。（zmx.py · convert、zmx_export.py · export_zmx、archive_import.py · convert_selection、static/zemax.js，未运行测试）
- [x] 在转换核对页直接保存可移植工程包或打开新工程标签。默认、本机和存档膜材分开校验，随包恢复原始 DAT，保留其他标签和已有任务。（project_package.py、static/project.js、static/zemax.js，未运行测试）
- [x] ZMX 四种长度单位双向换算，含物距、物高、口径、曲率和非球面，工作台与工具可选输出单位。（zmx.py · _surface、zmx_export.py · export_zmx、static/zemax.js，未运行测试）
- [x] 单配置全局 ENVD 温压导入导出，沿用材料热色散；识别无法映射的局部环境。（zmx.py · _prescription、model.py · glass_indices、zmx_export.py，未运行测试）
- [x] 支持 24 条有效谱线，在导入页核对逐面各波长折射率和实际追迹结果并导出 CSV。（model.py · MAX_WAVELENGTHS、zmx.py · convert、static/zemax.js，未运行测试）
- [ ] 核对跨机器工程依赖迁移，补充非恒定逐谱线折射率数据的原生等价表达。
- [x] 多结构顺序 ZMX 的 THIC、CRVT、CONN、PRAM、APER 与本地结构增量双向转换，保留当前结构为基准，核对页可按真实镜头逐结构复算。（zmx_configurations.py、api.py · _converted_project、static/zemax.js、agent.py · run_agent，未运行测试）
- [x] 双向映射 ZMX 同列拾取（曲率、厚度、圆锥系数、材料、非球面系数）、指定高度边厚与末面轴上焦点求解，复用现有依赖与光线引擎。（zmx_controls.py、zmx.py、zmx_export.py，未运行测试）
- [x] ZMX 曲率、厚度、圆锥及非球面共享变量进出工作台、工程包与澄光。无上下限先保留变量，执行优化前须补齐。（design.py · Optimization.check_variables、api.py、tools.py、agent.py、static/plans.js，未运行测试）
- [x] ZMX 转换核对显示原始记录、求解后数值和变量状态，可导出 CSV；标出未保留的关系。（static/zemax.js、zmx.py · convert，未运行测试）
- [x] 近轴边缘光线出射斜率与 F 数反求曲率，工作台编辑、Optiland 残差复核、ZMX CURV 2 / 11 进出。（model.py · _marginal_curvature、optical_solves.py · solve_report、static/solves.js，未运行测试）
- [x] 评价函数增加入瞳直径、曲率、圆锥系数、实光线径向坐标和零权重监视行，接入编辑器、计算与优化。（design.py · Operand、_operand_values、optimize，static/studies.js，未运行测试）
- [x] 顺序 ZMX 独立评价行双向转换，逐行换算视场、波长、参数单位与相对权重，复用现有追迹和评价引擎。（zmx_merit.py、zmx.py、zmx_export.py、tools.py、api.py，未运行测试）
- [x] 在转换核对页复算并导出评价明细，标出未映射项，澄光与工程保留已采用的评价行。（static/zemax.js · reviewZmxMerit、static/collaboration.js、agent.py，未运行测试）
- [x] 允许变量边界成对留空复算与保存评价表，优化和扫描时按所需行检查边界。（static/plans.js · openPlan，未运行测试）
- [ ] 核对 ZMX 评价行在有限物高、跨单位往返、实光线和零权重下的数值，并在 OpticStudio 原生回读核对。（tests/test_zmx_merit.py，未运行测试）
- [ ] 扩展分组质心参考、行间运算、负权重约束、结构专属评价行和公差转换，逐条报告未映射项。
- [ ] 扩展其他 ZMX 多重结构操作数、跨列拾取及其他求解，逐条报告未映射项。
- [x] 交互扩展按导出面型、非球面参数和膜层名称核对工程。独立实例保留已成功计算但缺失元数据的 ZOSPy 结果。Zemax 单引擎与两种引擎同时运行分开处理。（zos_compare.py · prescription_reference、zos_runner.py · _readback、exchange.py · _run_analysis、zos_engine.py · run_with_engine、static/analysis-view.js · renderEngineComparison。未运行测试，待授权 Windows 核对原报错工程、异工程拦截、非球面系数及膜层、IA_ 元数据缺失、原生图表和数值。膜层仅核对名称。）
- [x] 分析目录、菜单和预设每次打开固定类型窗口。统一按窗口设置、引擎选择、自动应用、图文页、保存恢复及归档，去除额外实时窗和重复数据入口。RMS 随视场支持光斑或波前、采样、方向和逐谱线显示。（static/desktop.js · createIndependentAnalysis / setupWindowSettings、static/text-report.js · formatAnalysisText、advanced_analysis.py · rms_vs_field。未运行测试，待核验并排同类窗口、过期任务、工程切换、会话恢复、各分析设置及 RMS 与同条件追迹的数值一致性。）
- [x] 分析设置增加每窗独立的「实时更新」，按镜头变化重算，与参数自动应用分开控制。关闭自动应用时按已提交参数更新，保留草稿。设置与工作会话可保存开关。（static/desktop.js · setupWindowSettings / refreshIndependentState / updateIndependentAnalysis / captureIndependentSession。仅做语法与差异检查，未运行测试。待核验多窗独立开关、连续改镜头、在途任务与带草稿会话恢复。）
- [x] 独立惠更斯 MTF 频率分析，按系统视场或单场、全谱或单色显示 T/S 曲线、读数、文本与 CSV。支持澄光和记录回看。（advanced_analysis.py · transfer_analysis 复用 Optiland HuygensPSF，static/engineering.js · drawTransferAnalysis，agent.py · _brief，未运行测试）
- [x] 惠更斯 MTF 窗口接通 ZOSPy 2.2.0 HuygensMTF，核对像空间与频率单位，保留原生频点、曲线标签和采样设置。（zos_engine.py · _run_zemax_for_tool，exchange.py · _native_analysis，static/analysis-view.js · drawZemaxAnalysis，未运行测试）
- [ ] 在授权 Windows 上核对独立实例与交互扩展的惠更斯 MTF。用同一处方检查单场、全场、单色和全谱，逐项对照 OpticStudio 原生曲线的频率、T/S 标签、文本与 CSV。核对改动镜头后各窗实时更新、关闭更新和历史回看。
- [ ] 按 OpticStudio 各分析的实际接口继续补齐尚缺的设置和原生分析映射，核验相同输入下的单位、采样与图文结果。
- [x] 修正分析窗口 ZOS-API 复算的 ZMX、AGF/DAT 读取，交互扩展前后回读处方，按同一采样和参考点规则逐谱线逐视场比较 RMS，独立显示本地与 Zemax 来源。（zos_engine.py · run_with_engine / _zemax_batch_spots、zos_compare.py · prescription_reference、zmx_export.py · export_attachments、static/analysis-view.js · renderEngineComparison。按用户要求未运行测试。待授权 Windows 实机核对材料解析、交互工程不匹配、多色主光线与质心、方格和六角采样、独立分析窗口及两种复算模式的失败提示。）
- [x] 从当前基准处方生成 ZOS-API 复核包，保留 ZMX、材料依赖、独立 Windows 复算程序及逐工况对应瞳点的本地参考光线。（zos_compare.py · compare_zos，static/zemax.js · openZosCompare，tools.py。tests/test_zos_compare.py 用五种处方对照 Optiland 常规追迹，4 环 RMS 差小于 1e-8 μm，双曲面单片 12 环轴上 469 个交点距轴小于 1e-10 mm。HTTP、MCP、模拟模型协议与 Chromium 双高斯下载验证通过。另以胶合双片、库克三片、双曲面单片、双高斯、反远距和远摄共 30 个工况生成 12 环复核包，14070 条参考光线全部到达，RMS 与本地常规追迹最大绝对差 1.14e-13 μm。）
- [x] 接入 ZOS-API 独立实例保存与重载 .zos、交互扩展只读对照，检查系统、LDE、材料及工况，报告共同光线落点偏差和渐晕差异。区分协议验证和授权实机验收。（zos_runner.py · connection / run / _readback / trace_rays，exchange.py · _native_spot。tests/test_zos_compare.py 按 ZOSPy 2.2.0 接口模拟反远距回读、重复加载、扩展只读、材料改变、乱序与缺失光线、渐晕、无效授权、已有连接保护及连接释放。仅完成接口与协议回归，未在授权 Windows 上验证。）
- [x] 从交互扩展或指定原生工程副本回读 LDE，按面筛选半径、间隔、圆锥系数及通光半径差异，复核未变化的系统条件、材料和光阑。保留来源、拒绝缺失或过期记录。（zos_runner.py · expected_readback / run，zos_lde.py · review_lde。tests/test_zos_compare.py 按 ZOSPy 2.2.0 协议模拟交互扩展和 --file，核对原文件不变、平面、材料、孔径、重复与漏项、过期摘要。未在授权 Windows 主机实测。）
- [x] 将选中几何量作为本地待审候选，复核变量范围和各结构评价，支持手工、澄光及 MCP 调用，验证保留候选、采用和撤销。（zos_lde.py · _evaluation，static/zemax.js · offerLdeReview，agent.py、tools.py。tests/test_zos_compare.py、test_mcp.py、workbench_smoke.py 已验证反远距双结构、上下限与约束、HTTP、MCP、模拟模型权限及 Chromium 双高斯选择 S11 像距 29.456836 → 29.5 mm、S2 保持 0.19 mm 和撤销。六套镜头模拟回读后仅选像距 +20 μm，12 环共 30 工况本地复核。）
- [x] 从当前单结构优化表生成独立实例 MFE 任务，核对操作数、参数、目标、权重和变量，运行原生 DLS 并回读保存重载的优化副本。离线与直连共用程序。（zos_compare.py · _optimization，zos_runner.py · _mfe / run_local_dls / _run_optimization。tests/test_zos_compare.py 以 ZOSPy 2.2.0 协议模拟反远距优化、权重与监视行、变量数量、越界、重载差异及异常释放，验证 --optimize 隔离。授权 Windows 尚未实测。）
- [x] 将原生优化回读与当前处方、评价表及变量范围绑定，复核本地评价与约束，通过后仅生成待审候选。（zos_lde.py · review_lde，static/zemax.js · zosMeritTable，tools.py、agent.py。HTTP、MCP、模拟模型权限、Chromium 双高斯报告导入、CSV、采用与撤销通过。tests/test_zos_compare.py · test_mfe_axis_focus_against_bounded_analytic_shift 以胶合双片、库克三片、双曲面单片、双高斯、反远距、远摄，轴上 Py=0.35/0.70/1 全谱线 REAY 目标为零，像距 ±8 mm，12 环 30 个工况。六套本地 DLS 像距相对同组光线的有界解析解最大绝对差 3.74e−11 mm，双高斯最差 RMS 半径 75.28 → 78.63 μm，已在界面提示最差工况变差。）
- [x] 原生 DLS 前及保存重载后，对全部视场和波长做同瞳点批量追迹，保留逐光线交点和失败码，按工况核对到达集合、通光率、RMS 绝对上限与可选的增量上限。（zos_runner.py · _native_spots / spot_check / _spot_csv，zos_compare.py · DlsSettings。tests/test_zos_compare.py 模拟 ZOSPy 2.2.0 核对两轮追迹、同数不同瞳点、渐晕、错误码、逐场上限、增量等于或超过阈值和原生副本拦截。7 个等距落点的解析 RMS 为间距的 2 倍，轴上 10 → 4 μm 时仍可检出 20° 的 2 → 4 μm。授权 Windows 尚未实测。）
- [x] 工作台按原处方和候选复算同瞳点光斑，核对两端逐工况变化和落点差异，阻止不完整或超限结果成为候选。（zos_lde.py · review_lde，static/zemax.js · zosSpotTable，agent.py · _spot_summary。HTTP、MCP、模拟模型协议和 Chromium 双高斯超限拦截、增量筛选、CSV、采用及撤销通过。六套工程在 Chromium 重新生成后摘要一致。12 环 30 工况与本地常规追迹的 RMS 差小于 1e−8 μm，优化前后各 14070 条光线到达。轴上调焦后，库克三片 20° 的 480/550 nm 和双高斯 10°/15° 的 546.074 nm 共 4 个工况 RMS 增大，设 0 μm 时均检出。）
- [ ] 在具备授权的 Windows 上将本地模型转换为受支持的原生工程，按相同条件回读复核，明确 ZOS-API 依赖。
- [ ] 增加可记录和重放的宏操作、扩展接口及脚本错误定位，单列 ZPL 支持范围。
- [ ] 导入热场和结构变形数据，完成坐标对齐、刚体运动分离、面形拟合与残差报告。
- [ ] 逐材料计算热膨胀、镜筒位移和空间折射率变化，对比变形前后的像质与焦移。

### 人机协作与工作台

- [x] 工作台 01 分析快照重命名：标题栏铅笔，Enter 确认、Esc/失焦取消，空白保留原名，标题栏与任务栏同步，不改原镜头或计算数据。（static/desktop.js · renameSnapshot、initWindow，static/workbench.css；未运行测试）
- [x] 工作台 02 快照计算条件：可收起栏从生成副窗时克隆的原计算记录展示镜头、分析、计算视场、谱线、采样和参考，不读取后续页面设置；缺失显示未记录。（static/desktop.js · snapshotConditions、keepAnalysis；未运行测试）
- [x] 工作台 03 关闭其他窗口：标题栏窗口菜单通过既有关闭逻辑关闭任务栏中其他窗口，保留本窗并置前、恢复焦点；未改变对话或后台计算。（static/desktop.js · windowMenu、closeOtherWindows、closeWindow，static/workbench.css；未运行测试）
- [x] 工作台 04 全部还原：窗口菜单只还原任务栏仍登记的窗口，保留原有位置、尺寸、最大化状态、层级，已关闭窗不出现；同步助手展开状态。（static/desktop.js · restoreWindows、setupDesktop，static/ribbon.js；未运行测试）
- [x] 工作台 05 左右对照：窗口功能区选择两个不同任务栏窗口并左右等分，支持交换；其他窗口不移动，按桌面比例随窗口宽度调整，拖动标题退出对照。（static/desktop.js · compareWindows、fitWindow、arrangeWindows，static/ribbon.js、workbench.css；未运行测试）
- [x] 工作台 06 按面号定位：面数据工具栏输入 1 起算面号、快捷光阑/末面，校验范围后滚动并高亮，保留最近参数列，等待操作锁解除后恢复该格焦点；无效定位不改变选中面。（static/desktop.js · locateSurface、setupDesktop，static/index.html、workbench.css；未运行测试）
- [x] 工作台 07 参数右键菜单：点击面参数即定位该面，按类型启用原值、面号/参数名复制、面属性、拾取/求解与优化变量入口；复制失败提供手动文本。（static/app.js · editor，desktop.js · parameterContextMenu，solves.js · solveDialog，workspace.js · copyWorkbenchText；未运行测试）
- [x] 工作台 08 面数据矩形选区：单击参数单元格设起点、Shift 单击另一参数格扩展可见矩形并显示行列数，Esc 清除；普通输入文本选择保留，切换表页、非球面可见性、面表重建时清除失效选区。（static/desktop.js · selectedSurfaceRange、surfaceSelectionClick、clearSurfaceRange，app.js、index.html、workbench.css；未运行测试）
- [x] 工作台 09 复制面数据选区：工具栏复制选区/带表头、表内 Ctrl+C（保留输入框文字选择），按可见行列序输出 TSV，原值完整精度、平面 ∞、逐谱线材料原字符串；剪贴板失败提供可复制文本。（static/desktop.js · surfaceRangeTsv、setupDesktop，static/index.html；未运行测试）
- [x] 工作台 10 同列向下填充：同一参数列以首行原值填充后续面，检查受控、光阑、不兼容列，调用既有整表校验，任一失败整批不修改；成功仅一次 remember、旧结果失效。（static/desktop.js · fillSurfaceRange、paintSurfaceRange，static/index.html；未运行测试）
- [x] 工作台 11 逐面光线 CSV：逐面光线：导出原始面号、XYZ、入射/出射方向余弦、入射角/轴夹角、介质、分段/累计光程、强度与状态，以及波长、场角、Px/Py、光程参考和中止面；不补造失败数据。（static/diagnostics.js · drawDiagnostic；未运行测试）
- [x] 工作台 12 Zernike 系数 CSV：按原始 OSA/ANSI j、n、m、有符号波数输出，包括波长、视场、采样、去项状态、拟合残差及条件数。（static/diagnostics.js · surveyPlots；未运行测试）
- [x] 工作台 13 光程差双轴截面 CSV：分别按子午与弧矢轴独立采样顺序导出实际瞳坐标、波数与遮挡空值、参考基准、采样与去项方式。（static/diagnostics.js · drawDiagnostic；已通过 Chromium 实际 OPD 计算、双轴 CSV 下载回归）
- [x] 工作台 14 光线足迹 CSV：分别导出逐视场汇总及实际返回落点，记录面号、波长、环数、口径、通过/发射数、径向余量；未返回明细不补画。（static/diagnostics.js · surveyPlots、finishAnalysis；未运行测试）
- [x] 工作台 15 离焦扫描 CSV：按原顺序逐点输出位移、RMS、T/S MTF、频率、到达/发射数与原错误，保留失败行及空值。（static/diagnostics.js · surveyPlots；未运行测试）
- [x] 工作台 16 计算记录筛选：按工具类型、镜头名称和关键词筛选最近计算记录，并显示匹配与总数；清除恢复原顺序，原操作仍指向对应记录。（static/workspace.js · showRecords；未运行测试）
- [x] 工作台 17 历史输入只读查看：只读显示原记录镜头、工具、波长、视场与采样，复制工具参数 JSON 并隐藏凭据字段；不替换当前设计或自动计算。（static/workspace.js · showHistoricalInput、historyToolArgs；未运行测试）
- [x] 工作台 18 多图报告附件排序：固定附件可上移、下移或移至首位；列表、HTML 和 JSON 均使用相同顺序，保留原图片及计算记录。（static/manual.js · reportLayout；未运行测试）
- [x] 工作台 19 报告附件标题与说明：编辑展示标题和纯文本说明，HTML/JSON 使用相同元数据；旧附件说明为空，计算记录不变。（static/manual.js · reportLayout、reportAttachment、reportData；未运行测试）
- [x] 工作台 20 评价函数逐行 CSV：评价与复核可导出单结构或全部结构的实际展开操作数，按原行号、指标与条件匹配参考，不合并重复样本，保留残差、贡献与硬约束判定。（static/configurations.js · operandReport、operandPairs、configurationReport；未运行测试）
- [x] 工作台 21 未映射记录检索：ZMX/存档导入核对的未映射记录支持搜索、命中数、复制命中或全部；保留返回顺序和重复项，不推断原文件行号。（static/zemax.js · reviewZmx、drawOmitted；未运行测试）
- [x] 工作台 22 导入逐面差异 CSV：导出面号、光阑、原始玻璃、解析介质、目录来源、转换后几何，以及原始膜系与实际界面/膜层两组字段；不将未导入内容标为已导入。（static/zemax.js · reviewZmx；未运行测试）
- [x] 工作台 23 玻璃牌号复制：材料结果行可复制完整材料标识或可见材料行 TSV，保留来源和厂商前缀，复制不会选材或修改面。（static/workspace.js · chooseGlass · render；未运行测试）
- [x] 工作台 24 版本树搜索：按分支、镜头名、修改原因和版本 ID 筛选快照，显示命中数并清除；过滤不改检出、分支、目标和恢复对象。（static/settings.js · versionDialog · drawList；未运行测试）
- [x] 工作台 25 版本差异导出：同工况复算逐面差异导出 CSV，保留两端版本标识和原 SHA、面序号对应、增删标记、参数、单位及原/目标值。（static/settings.js · versionComparisonPanel；未运行测试）
- [x] 工作台 26 工具权限搜索：按工具名及中文说明筛选，显示已启用/总数与匹配数；批量启用或关闭仅作用匹配项，保存前不改偏好。（static/settings.js · settingsDialog · tools；未运行测试）
- [x] 工作台 27 记忆用量与检索：按原 40 条/12000 字规则显示使用及剩余容量；支持关键词与仅启用项，筛选及编辑保留全部草稿，保存规则不变。（static/settings.js · settingsDialog · memory；未运行测试）
- [x] 工作台 28 插件导入预览：安装前预览名称、顺序、工具与参数，定位不支持步骤或同名冲突；仅有效确认后保存，取消不改列表且不发起计算。（static/settings.js · pluginPanel · pluginIssues；未运行测试）
- [x] 工作台 29 澄光单条消息复制：每条用户消息及澄光回答提供复制正文，保留原换行，仅复制该条可见正文，不包含工具记录、其他轮次或凭据。（static/collaboration.js · logTurn；未运行测试）
- [x] 工作台 30 候选差异筛选：按面号、参数名及系统/镜面/结构分类过滤显示和计数，保留新增删除面标记及候选结构工况、增量；采用完整候选不受筛选影响。（static/collaboration.js · setCandidate；未运行测试）
- [x] 工作台 31 分析图 PNG：从当前可见画布或原生图片读取真实像素，选择图形，附原计算条件、标题与图例后保存 PNG，不发起复算。（static/desktop.js · analysisGraphImages、graphPng、analysisPngDialog，static/index.html；人工复核补齐独立画布色阶、像素单位及足迹图例；未运行测试）
- [x] 工作台 32 快照批量导出：窗口功能区选择多个仍登记的快照，独立 JSON 包保留原计算记录、创建时条件、真实 PNG 图形及显示文字，重命名仅影响展示标题。（static/desktop.js · keepAnalysis、exportSnapshotBatch，static/ribbon.js；未运行测试）
- [x] 工作台 33 镜头表键盘导航：可见参数格方向键、Tab、Enter/Shift+Enter、Home/End 与 Ctrl+Home/End 导航；文字光标未到边缘时保留原编辑操作，跳过隐藏/禁用列，光阑导航不意外切换。（static/desktop.js · navigateSurfaceTable；未运行测试）
- [x] 工作台 34 镜头表列显示设置：面数据表可选择显示列与恢复全部显示，本机保存纯显示偏好；面号/面型固定，非球面开关照常，显示变化清除失效选区，不改变处方。（static/desktop.js · surfaceColumnDialog、applySurfaceColumns，static/index.html；未运行测试）
- [x] 工作台 35 撤销历史查看：主界面撤销历史按钮从现有最多 50 步的真实撤销栈按最近至最早展示镜头、方案、锁定状态的变更前后差异；按面序号对应并标注增删，不修改镜头或撤销栈。（static/app.js · undoChanges、showUndoHistory、static/index.html；未运行测试）
- [x] 工作台 36 计算记录批量导出：按当前工具、镜头和关键词筛选匹配记录，一次导出带筛选条件及原时间、输入和完整结果的 JSON，保持原顺序，不改变记录。（static/workspace.js · showRecords；未运行测试）
- [x] 工作台 37 历史计算重新执行：查询服务端注册工具，按历史原镜头及参数调用真实工具，长任务沿用可取消队列且仅归档新结果，记录复算来源，不替换当前镜头、候选、分析或对话；不重放模型对话或原始文件缺失的导入。（static/workspace.js · rerunHistoricalCalculation、showRecords、queueCalculation；未运行测试）
- [x] 工作台 38 报告附件独立预览：在多图报告附件行开启独立只读弹窗，展示原固定图文、展示标题与说明和原计算参数/镜头，可导出单附件记录；返回时保留报告布局、排序及草稿，不重新计算。（static/manual.js · previewReportAttachment、reportLayout；未运行测试）
- [x] 工作台 39 澄光对话导出：Markdown/JSON 仅导出当前显示的已完成轮次正文，保留原换行，不包含独立的计算记录、模型配置或凭据字段。（static/collaboration.js · exportConversation、refreshConversationExports，static/index.html；未运行测试）
- [x] 工作台 40 澄光历史消息检索：只查询已显示的对话正文，逐条计数、前后跳转和高亮，保留上下文；清除搜索或对话后恢复。（static/collaboration.js · setupChatSearch、logTurn、clearChat，static/index.html、workbench.css；未运行测试）
- [x] 工作台 41 常用玻璃收藏：材料行按完整目录材料代码及实际来源 SHA-256 收藏/取消；收藏列表显示来源和版本，查看材料读取当前真实目录，版本变化明确提示，不自动选材或修改镜头。（static/workspace.js · chooseGlass · drawFavorites、saveFavorites、render；未运行测试）
- [x] 工作台 42 常用分析收藏：按实际分析入口与绘图方式保存通用及该分析专用参数，常用分析和分析目录均可载入与移除；校验原控件，保留当前镜头、候选与场/色/面选择，旧计算失效，明确等待手动更新。（static/ribbon.js · captureAnalysisPreset、applyAnalysisPreset、showAnalysisDirectory，static/app.js · resetResults，static/index.html；未运行测试）
- [x] 工作台 43 快捷键设置与帮助：帮助 → 快捷键及系统设置同一入口，可配置保存、计算/对话、工程撤销重做、记录、澄光及帮助快捷键，禁止重复，支持关闭或恢复默认；文本编辑与固定键盘操作保留，浏览器本地存储。（static/settings.js · workbenchShortcuts、handleWorkbenchShortcut、settingsDialog，static/desktop.js、ribbon.js；未运行测试）
- [x] 工作台 44 后台任务详情：计算状态栏或工具功能区查看正在执行/最近任务提交时的只读镜头与参数、服务端状态、阶段计数、浏览器观察耗时及失败/取消错误；不读取当前编辑器，不伪造未知总量，凭据与模型私有配置不进入可复制输入，提交/轮询异常明确标注。（static/workspace.js · queueCalculation、showJobDetails、refreshJobDetails，static/index.html、ribbon.js；已通过实际任务失败说明和修正输入后重算的浏览器回归）
- [x] 工作台 45 工程未保存状态与离开提醒：按完整工程有效输入、候选方案、需求和对话同步显示未保存；无效输入仍提示，保存完整工程或版本后更新基准，打开工程/镜头、载入样例、新建及恢复历史前提醒；关闭或刷新触发浏览器标准提示，不因仅导出镜头清除标记。（static/project.js · projectInput、hasUnsavedProject、markProjectSaved、confirmProjectReplacement、observeProjectChanges；app.js、index.html、ribbon.js、settings.js、workspace.js、solves.js、style.css，未运行测试）
- [x] 工作台 46 自动保存与意外关闭恢复：完整工程经现有接口验证，停止编辑 1.2 秒后写独立浏览器草稿；防止过期请求覆盖当前工作副本，保留之前的有效草稿，提示无效输入及配额/写入错误，不保存模型设置中的密钥或改写导出文件。文件→恢复草稿支持选择、校验恢复、导出、删除和重试，启动仍为空白，恢复后保持未保存状态。（static/project.js · scheduleProjectRecovery、beginProjectRecovery、showProjectRecovery、restoreProject，app.js、ribbon.js、index.html，未运行测试）
- [x] 工作台 47 分析窗口独立采样：在现有实时分析浮窗按分析类型保留局部环数、FFT 网格及频率（仅实际使用的字段），支持跟随系统和显式更新；常用分析载入局部设置，不修改系统采样、普通追迹、优化或旧快照。（static/diagnostics.js · windowSamplingDialog、applyWindowSampling、showAnalysis，static/app.js、desktop.js、ribbon.js、index.html；已通过 Chromium 实际独立采样与更新回归（请求环数 6，系统环数不变））
- [x] 工作台启动回归修复：修复 13 的 OPD CSV 右括号缺失和 47 的独立采样数组语法，避免 diagnostics.js 无法解析导致 setupAnalysisPolicies 未定义、按钮和镜头表未初始化；19 个脚本语法检查、Python 3.12 安装构建、实际 Optiland 双高斯追迹/点列/OPD/CSV/独立采样/实时窗浏览器回归通过；pytest 123 通过、1 跳过；未在 Windows/ZOS-API 环境验证。（static/diagnostics.js，tests/workbench_smoke.py）
- [x] 工作台实操回归修复：玻璃目录首次加载及计算时显示状态并暂时禁用目录操作，结束后恢复；后台任务失败在状态栏显示已脱敏的真实原因并指出详情入口。实际双高斯点列矩阵重复离焦触发引擎错误、修正后重算成功；真实 N-BK7 查询通过。另经 Chromium 实操核对工程保存和标签、二维三维布局与导出、14 类分析入口、快照和布局、报告与离线记录、工作会话 ZIP 和独立窗口、后台任务接回、设置/版本、Cooke Triplet ZMX 三色点列图。未用用户的模型密钥或 Windows/ZOS-API。（static/workspace.js · chooseGlass、queueCalculation，tests/workbench_smoke.py）
- [x] 工作台 48 窗口停靠及布局保存恢复：标题栏菜单可停靠四侧、取消停靠或拖动退出，已有占用不覆盖，混合方向按可用区域配合停靠；窗口功能区保存本机布局并恢复几何、停靠、最大化、最小化、层序，已关闭结果不重建，快照按创建时间匹配。（static/desktop.js · setWindowDock、saveWindowLayout、restoreWindowLayout，static/ribbon.js、workbench.css；未运行测试）
- [x] 工作台 49 项目记忆与设计决定：独立编辑启用项、适用范围、决定依据及确切已保存版本关联，随工程与版本持久化，新建/打开其他镜头清空，旧工程缺省为空；全局记忆独立，合计启用额度沿用原规则，不写入密钥。（api.py · ProjectMemory、Project，static/settings.js · projectMemoryEditor、assistantOptions，static/project.js、collaboration.js、workspace.js；未运行测试）
- [x] 工作台 50 分析参数预设库：多套命名参数可从当前分析新建，实际控件字段直接编辑、搜索、更名、另存、替换、删除及应用；复用分析收藏采样参数白名单、校验与无复算装载，保存不改当前设计，应用保留工程相关谱线/视场/面号/结构选择。（static/ribbon.js · analysisPresetLibrary、captureAnalysisPreset、validateAnalysisPreset、applyAnalysisPreset，static/settings.js；未运行测试）
- [x] 工作台 51 分析快照包导入与离线查看：按快照包原条件、原 PNG 及原始计算记录恢复可重命名、对照、停靠的只读浮窗；可选条目、显示来源与原创建时间、再导出，不改当前镜头。（static/desktop.js · readSnapshotPackage、restoreArchivedSnapshot、importSnapshotDialog，static/ribbon.js；未运行测试）
- [x] 工作台 52 历史计算 JSON 导入及离线结果查看：分离式离线列表支持单条与批量记录、多文件导入、来源/时间、搜索、移除与再导出；复用纯结果绘图入口及可分页展开的原数据浏览，不复算、不采用候选、不改变实时记录。（static/workspace.js · readCalculationFile、showOfflineCalculations、drawArchivedCalculation、archivedResultBrowser，static/ribbon.js；未运行测试）
- [x] 工作台 53 多图报告附件导入与复用：固定分析及材料图新增 PNG、可见文字及原计算对象的结构化保存，兼容原有完整报告/附件包/单附件 JSON；按选择与文件顺序追加、显示来源并复用报告排版，旧文件无原图时标明缺失且保留原始数据，不执行导入 HTML 或复算。（static/manual.js · reportAttachmentPackage、readReportAttachmentFile、restoreImportedReportAttachment、reportImportControl，static/workspace.js · 材料报告固定入口；人工复核确保固定报告与可见图一致；未运行测试）
- [x] 工作台 54 光路图导出：二维光路按当前视口、已显示的真实光线与曲面输出独立 SVG 或 PNG（保留选面样式），三维光路直接保存当前 Canvas 像素；记录当前波长、可见视场，不重复追迹。（static/space.js · layoutSvgSnapshot、exportLayoutDrawing、setupSpace，static/index.html；未运行测试）
- [x] 工作台 55 参数表复制与批量粘贴：共享变量、制造误差及评价函数操作数表按真实行字段 TSV 往返，追加或整表替换在完整方案服务端校验后才修改草稿；保持其他方案字段，启用相关矩阵时仅接受原身份及顺序的误差行替换。（static/plans.js · planTableTransfer、buildDraft、updateTable，static/studies.js · operandEditor；未运行测试）
- [x] 工作台 56 分析原始数据检索：独立只读查看实际结果 JSON，展开其对象/数组，按原字段搜索与排序，分页逐行选择并按源序号复制完整 TSV 或 JSON，不改动图形与已有结果表。（static/diagnostics.js · showResultDataInspector，static/desktop.js、index.html；未运行测试）
- [x] 工作台 57 工作台设置备份与迁移：系统设置备份/迁移页仅导出主题、表格密度、动效、快捷键、工具权限与镜头表显示列白名单；导入逐组核对本机与导入值、当前工具目录及表头，默认保留已有设置，显式选择有效组方可写入；模型服务配置、密钥、记忆、插件、工程数据不进入文件。（static/settings.js · workbenchSettingsBackup、validateBackupGroup、settingsBackupPanel；未运行测试）
- [x] 工作台 58 分析预设库导入、导出与冲突核对：导出版本化命名预设 JSON；导入预览复用真实参数控件与 validateAnalysisPreset，逐条显示参数、无效原因、同名本机/文件冲突并显式选择新增/跳过/替换/另存；原有记录及未应用编辑保留，不自动应用分析。（static/ribbon.js · analysisPresetLibrary；未运行测试）
- [x] 工作台 59 本地恢复草稿批量管理与搜索：按名称、时间与可读取/损坏状态筛选并保留显式勾选；批量导出真实完整工程和原时间的 JSON 包，确认后批量删除，逐项核对原始存储防止陈旧选择删除新版本；损坏项不作为有效工程导出，单项恢复/导出与当前工作副本保护不变。（static/project.js · recoveryDrafts、removeRecoveryDraft、showProjectRecovery；未运行测试）
- [x] 工作台 60 多候选工程档案：收藏实际候选镜头及优化方案、匹配原始计算来源和条件，命名/说明编辑、选择审阅、独立及批量导出，随工程、版本、草稿保存并在新建/切换工程时隔离。（api.py · CandidateArchiveEntry / Project，static/collaboration.js · candidateArchiveDialog / candidateArchiveSource，project.js、settings.js、ribbon.js、index.html；未运行测试）
- [x] 工作台 61 面参数批量固定与变量：矩形选区独立数值参数可批量移除共享变量或设置逐项上下界，受控求解、材料、光阑及其他不适用格明确保留；复用完整优化方案校验，一次撤销，未更改镜头数值或其他方案字段。（static/desktop.js · surfaceBatchVariables、paintSurfaceRange，static/index.html；未运行测试）
- [x] 工作台 62 多候选同工况复算：从工程候选档案选择两项以上，以当前镜头及采样为共同基准，逐项调用真实 version_compare，显示逐结构/波长/视场指标、原始差异、失败情况，导出完整 JSON 和 CSV，可从会话计算记录重看；不采用候选。（static/collaboration.js · candidateCompareDialog / candidateComparisonPanel，workspace.js · showRecords；未运行测试）
- [x] 工作台 63 二维光路尺寸测量：仅吸附当前波长已返回的曲面截面样本或可见实际光线点，列明来源、Z/Y 坐标、轴向/径向差与 Z–Y 平面距离，SVG 标注随平移缩放并导出；处方或谱线结果变化时清除旧标注。（static/workspace.js · layoutPointAt、drawLayoutMeasurements、setupViewport，static/plots.js、space.js、index.html；未运行测试）
- [x] 工作台 64 三维光线选取：投影线段邻近命中实际已返回的 rays_xyz_mm，重叠候选可选择；高亮原记录光线与记录点，列明谱线、视场、记录序号、X/Y/Z 毫米坐标与 CSV，不推断缺失瞳编号或面号。（static/space.js · pickSpaceRay、drawSpace、showSpaceRay，static/index.html、workspace.js；未运行测试）
- [x] 工作台 65 三维视角及剖切：提供默认斜视、子午、弧矢、沿光轴和等轴斜视等正交投影视角；依据引擎已返回曲面剖面样点保留全周、半周或去除四分之一方位的线框与弧边，标出切边，保留实际光线路径，PNG 记录显示方式。（static/space.js · drawSpace、setupSpace，static/index.html；未运行测试）
- [x] 工作台 66 计算结果过期状态及更新策略：处方和分析条件改变时，可清除或保留原图表、原计算条件和原记录为明确标注的只读过期结果，手动更新或沿用原条件自动更新；用提交时序号与原显示谱线避免迟到结果覆盖，失败不冒充当前结果，历史查看区分原镜头，新建/打开工程不继承旧实时结果。（static/diagnostics.js · invalidateLiveAnalysis、markLiveAnalysisCurrent、analysisConditionChanged，static/app.js、desktop.js、engineering.js、studies.js、ribbon.js、collaboration.js、index.html、workbench.css；未运行测试）
- [x] 工作台 67 独立实时分析窗：从当前分析入口复制真实工具参数，每窗独立编辑计算谱线、视场、采样、参考和工程参数；显式更新使用同一 lens 验证及 /api/tool 或后台任务，真实结果独立呈现、检查及导出 JSON/PNG/报告。复用目标化像质、像差及工程图表，改变镜头或本窗参数标记旧结果；任务返回输入已变时仅归档、不替换旧图，关闭窗不改变原任务归属。窗口停靠、最小化、项目替换清理保持原语义；当前后台任务仍串行。评价、公差历史查看器不冒充实时分析。（static/desktop.js · openIndependentAnalysis、updateIndependentAnalysis、refreshIndependentAnalyses，static/diagnostics.js、engineering.js、plots.js、workspace.js、manual.js、project.js、collaboration.js、index.html、workbench.css；人工复核独立窗旧结果标识及报告图形一致性；未运行测试）
- [x] 工作台 68 多工程独立标签页：启动空白单标签，新建、打开工程/镜头、样例及恢复草稿进入独立新标签；切换时本地挂起编辑器、保留未完成输入和上次有效恢复草稿，恢复真实原有编辑节点、光路与分析数据/像素、窗口及记录、报告、候选、对话、撤销栈、独立采样和项目记忆，不隐式追迹。版本库共享但分支检出属于标签，明确关闭与未保存提示；本项先禁止后台任务期间切换/替换/关闭所属标签，后续 70 扩展并行任务。（static/project.js · projectTabs、suspendProjectTab、restoreProjectTabState、openProjectInTab、closeProjectTab，static/app.js、desktop/UI、ribbon.js、settings.js、workspace.js、manual.js、index.html、workbench.css；人工复核工程标签动态分析参数可见性；未运行测试）
- [x] 工作台 69 可移植工程包：完整验证工程及候选档案打包 ZIP，逐项登记实际 AGF/膜系原始字节和摘要，内置 AGF / Optiland 按原材料文件摘要与版本验证；导入先预览、校验成员/附件/工程 SHA-256 和身份，拒绝冲突 AGF，内容寻址恢复膜系并明确列出全局膜材同字节别名转换，确认后再次验证原工程。（project_package.py、api.py · project-package，catalogs.py、archive_import.py、zemax_data.py，static/project.js、ribbon.js；人工复核复用代表波长色散及膜常数校验；未运行测试）
- [x] 工作台 70 后台多任务队列管理与结果归属：提交多个真实后台任务，逐项显示服务端状态、进度、取消和异常后重试、停止跟踪；捕获稳定工程 ID、独立记录集合及分析窗口，工程切换后只归档至所属工程，关闭/替换原工程不污染当前设计，结果仍可在任务详情导出；只在当前所属工程和原上下文仍匹配时更新实时界面，切换标签保存各自主窗关闭序号及实时分析序列。现有服务端单线程串行。（static/workspace.js · queueCalculation、refreshProjectJobs、showJobDetails、projectHasJobs，static/project.js、desktop.js、index.html；未运行测试）
- [x] 主引擎后续（工作台 70 的数值依赖）：基于 spawn 常驻多进程池实现可并行光学计算进程隔离并行，子进程强制单线程 BLAS 并预热 Optiland 与内置目录；candidate_study、多起点 optimize（非 hammer）与带优化的 substitute 自动向多槽并发扇出；zos_* 与 illuminate 保留主进程独占串行锁；AGF 导入自动递增 catalog_revision 刷新全部子进程缓存；协作取消优先保活，卡死超时仅强杀重建单槽。（compute_pool.py · ComputePool / run_tool、jobs.py · set_ipc_bridge / publish_raw_preview、catalogs.py · import_agf、candidate_study.py、design.py、api.py · /api/compute-pool；Python 3.12 全量 pytest 280 通过 / 1 跳过，含 tests/test_agent_architecture.py 真实 3 进程并发、AGF 刷新 < 1e-12、协作取消保活与超时单槽自愈、扇出与进程内等价 < 1e-9，test_agent_live.py 跨进程 IPC 实时预览与取消，Chromium 验证计算池状态与 2 路并行子 Agent；Windows 授权 ZOS-API 仍未联调）
- [x] 工作台 71 完整工程工作会话归档：既有可移植 ZIP 可选当前标签的真实计算记录、离线记录、固定快照、当前/过期分析图及报告附件，清单单独校验 workspace.json SHA-256；导入预览验证原记录、PNG 与数量，新标签离线恢复，原工程及其他工程保持不变，不重放结果；不存后台任务访问标识。（project_package.py · build_package、inspect_package，api.py · WorkspacePackageRequest，static/project.js · captureWorkspaceArchive、prepareWorkspaceArchive、restoreWorkspaceArchive，desktop.js、manual.js、ribbon.js；未运行测试）
- [x] 工作台 72 独立实时分析窗会话恢复：可移植会话保存各独立实时窗实际工具、编辑参数、显示条件、原结果、可见图文和停靠/几何状态；导入按真实工具入口、参数字段及窗口状态核对，执行仍由原引擎校验，在新标签建立可再次计算的独立窗口，旧记录明示过期，未完成任务不再提交，不互相覆盖（static/diagnostics.js · analysisToolName，desktop.js · createIndependentAnalysis、captureIndependentSession、validateIndependentSessions、restoreIndependentSession，project.js、project_package.py；未运行测试）
- [x] 工作台 73 后台任务断线接回：浏览器本地可关闭的任务接回登记保留服务端真实任务 ID、提交时间、原工程及脱敏镜头/工具参数，不保存模型对话、设置或密钥；刷新后显式查询同一任务，复用逐任务轮询、取消、导出和原结果离线查看，未结束/已完成/服务端无记录明确区分，不重放或自动采用旧结果；不改变串行调度（static/workspace.js · recordJobReconnect、showReconnectJobs、attachRecoveredJob、startJobPolling；已通过实际标准点列任务完成、刷新页面、接回及结果一致的浏览器回归）

- [x] 参数表为主界面，光路、分析和澄光使用浮窗。已有模型设置、个性化、工具权限、插件、记忆和工程版本快照。（static/desktop.js、settings.js、agent.py）
- [ ] 在已有右键菜单、区域选取和填充基础上补齐参数锁定及多步撤销，批量编辑保持求解、拾取和结构引用一致。
- [ ] 窗口停靠、分拆、独立采样设置和更新策略，区分实时视图、过期结果和快照。
- [ ] 三维实体布局支持剖切、测量、爆炸图和逐光线选取，显示真实曲面与交点。
- [ ] 补齐多工程标签下的自动保存和崩溃恢复，保留各工程独立的参数、任务及对话，区分已保存断点与运行中的求解。
- [x] 从版本快照扩展到本机浏览器分支、父节点及修改原因、逐面差异、同条件复算和恢复，支持可移植版本树导入导出。（reporting.py · version_compare、static/settings.js；真实逐面差异及共同波长/视场/采样复算，Chromium 创建分支、恢复及比较；面序号对应）
- [x] 导出可复核的专业报告，包含镜头版本指纹、采样设置、最差工况、约束判定及数据附件。（reporting.py · professional_report、static/manual.js；逐结构真实复算、最差条件和未决判断，独立 HTML/完整 JSON/工况 CSV、浏览器打印；Chromium 实际生成及导出）
- [x] 澄光把需求整理成带单位的指标、硬约束和可调变量，保留原文证据并标出缺失或冲突条件，用户审阅后传给后续模型，随工程保存。（agent.py · extract_requirements、requirements.py · validate_requirements、static/collaboration.js；4 项协议/单位/冲突/工程回归及 Chromium；使用真实配置模型入口，测试模型响应为协议模拟，未验证远端模型提取质量）
- [x] 澄光区分只读规划与设计执行，可独立配置规划模型，按当前工程和对话任务追加要求，保留已完成计算，未派发的旧调用交由模型重新决定。（agent.py · run_agent、jobs.py · guide / take_guidance、static/collaboration.js · setupAgentGuidance，未运行测试）
- [x] 澄光与工作台用同一工具生成多套初始方案。按变量边界分层采样或提供完整镜头，当前设计一同参加。共用系统工况、求解设置、结构和评价函数，分别复核并保留逐项输入、求解记录、失败原因和候选。支持按结构、波长看曲线，导出、收藏及转入澄光继续设计。（candidate_study.py · candidate_study，reporting.py · on_reference_conditions，tools.py · execute，agent.py · prepare_agent / run_agent，static/candidate-study.js · candidateStudyDialog / candidateStudyPanel，未运行测试）
- [ ] 核对多方案生成的同种子复现、结构独立增量和跨结构拾取、逐色折射率冲突、无效初值、全超限和并列排名。逐项对照独立 optimize / merit 返回值，复查锁定方案、禁用工具、历史复算、候选档案恢复及曲线导出。
- [x] 将已确认的需求逐条关联评价行、变量边界和验证工况，保留原文、未能计算的指标和手写行。（requirements.py · Criterion / validate_requirements、merit_wizard.py · merit_wizard、static/collaboration.js，tests/test_optimization_wizard.py 对照已确认需求、复用和未映射项）
- [x] 澄光及工作台共用需求向导，按生成的方案复算逐结构实测值与超限项。草案须经人工审阅才进入工作方案。（agent.py · prepare_agent / run_agent、tools.py、design.py · summary、static/merit-wizard.js，已用模拟模型协议验证锁定方案下澄光只读复算。反远距 16 环逐行结果与直接调用一致，未请求外部模型）
- [x] 澄光与工作台按结构、谱线和视场定位最差像质，结合逐面像差贡献，在允许的变量范围内试调并用相同采样复算，列出收益、超差与失败原因。（diagnosis.py · diagnose、tools.py、agent.py、static/diagnosis.js，未运行测试）
- [x] 对通过约束、最差值改善且评价不升的诊断试步保留实际镜头与结构方案，允许用户送审或交澄光继续设计。（diagnosis.py · suggestion、static/diagnosis.js · diagnosisPanel、static/collaboration.js，未运行测试）
- [ ] 结合逐面光线和灵敏度提出换玻璃、改面型或调整结构的建议，独立复核候选，保留采纳或拒绝的依据。
- [ ] 澄光按预算执行优化、诊断、再优化和公差复核，遇到锁定条件或不可行目标时给出依据。
- [x] 澄光后台任务可在模型请求与工具调用之间手动暂停。断点保留原输入、候选版本、已用请求数、计划、问答、工具记录和待执行调用，服务重启后可审阅、导出结果、删除或在原会话及新标签续算。恢复重新核对模型和权限，终端重新申请授权。（agent.py · run_agent，jobs.py · request_pause / submit，checkpoints.py · save / read，api.py · preview_checkpoint / resume_agent，static/agent-panel.js · showAgentCheckpoints / resumeAgent，未运行测试）
- [ ] 验证同批多工具中途暂停、终端与提问等待、追加撤回、取消、重启后恢复、密钥缺失、禁用工具、记忆变更、队列已满、重复恢复及磁盘写入失败。核对候选版本、模型请求计数、原会话隔离和导出内容。
- [ ] 数值求解器支持迭代中暂停及断点续算，保留输入版本、随机状态和已用计算预算。实现候选并行比较。
- [x] 项目记忆关联设计决策、适用范围和记录版本，支持人工修订、删除和跨工程隔离。澄光按启用范围提出全局或项目条目的增删改，手工审阅、检查原条目冲突后保存。（agent.py · memory_proposal，static/settings.js · projectMemoryEditor / assistantOptions，static/agent-panel.js · memoryCard，未运行测试）
- [x] 澄光多会话、会话搜索和工程持久化，运行中可切换会话，迟到回复归原会话，保留工作版本、工具用时和参数，Markdown 表格及代码块本地渲染。（api.py · SavedChat，static/agent-panel.js · switchChat / deliverChatReply / toolCard，static/collaboration.js · logTurn，static/project.js，未运行测试）
- [x] 流式对话与工具参数合并、任务进度和取消、模型请求计数与历史窗口、系统提示词补充和本轮上下文预览、按条件查看及引用可用工具。（agent_stream.py · completion，agent.py · prepare_agent / run_agent，api.py · agent_context，static/agent-panel.js · previewAgent / refreshAgentLive，未运行测试）
- [x] 手动本机终端、后台设计对话逐条申请命令、确认或拒绝、追加要求撤回、超时与停止、输出查看和复用。仅显式配置后启用，工作目录不提供沙箱隔离。（terminal.py · run，jobs.py · ask_terminal / decide_terminal，api.py · start_terminal，static/agent-panel.js · terminalDialog / confirmCommand，未运行测试）
- [x] 澄光多步任务显示执行计划和实际工具活动，缺少关键条件时原地提问，回答后以相同工作副本继续。计划及答复随会话保存。（agent.py · UpdatePlan / Question / run_agent，jobs.py · ask_user / respond，api.py · answer_agent，static/agent-panel.js · planView / questionForm，未运行测试）
- [x] 对话工作区统一滚动与输入，支持从历史轮次分支、引用选中面、执行中追加或另发、回到最新消息和中断后取回问题。（static/agent-panel.js · forkChat / refreshAgentLive / interruptedChat，static/collaboration.js · logTurn / setupAgentGuidance，static/index.html、workspace.css，未运行测试）
- [ ] 验证澄光提问时切换会话、追加撤回、超时、停止和重复回答，核对回答前后候选版本及调用顺序。检查旧工程打开、问答导出、分支历史隔离及窄窗滚动。
- [ ] 澄光联调验证。核对真实流式模型的分段工具参数、断流后已完成结果、跨工程跨会话迟到回复、旧工程恢复、记忆冲突与禁用、锁定方案和权限全关。分平台核对终端批准与拒绝、超时、取消及子进程回收，确认口令不进入模型和存档。

### 澄光长任务、记忆与扩展工具

- [x] 普通换材及换材重优化沿用当前评价方案。（agent.py · _substitution_args，未运行测试，待核对焦距超限、结构增量和切换搜索方法）
- [x] 锁定方案的并行复核使用锁定采样，基准与候选报告实际环数。（subagents.py · run_subagents、static/agent-panel.js，未运行测试，待核对请求 4 环、锁定 9 环）
- [x] 保存并行分支镜头、方案和谱线，工作版本改变或跨轮选用时重新复核。（subagents.py · review_candidate / history_candidate、agent.py · run_agent，未运行测试，待核对跨轮收紧约束、锁定变量和历史范围）
- [x] 工作镜头翻转和试翻共用 Optiland 翻转、膜序和逐面核对，映射变量范围。（reverse_elements.py · flip_group / reversed_plan、modeling.py，未运行测试，待核对多层膜、Q 型面与像距求解）
- [x] 拆片、插片、插光阑和删面按新面号保留可对应求解，指出失去对应的引用。（modeling.py · _edit_surfaces，未运行测试，待核对拾取、边厚、总长、坐标返回及末面求解）
- [x] 采用候选后的撤销与重做恢复工作谱线、点列图参考谱线。（static/app.js · historyEntry / undoChanges，未运行测试，待核对不同波长表之间的采用、撤销和重做）

- [x] 区分建模、工作版本切换和同条件改善。调焦复用近轴共轭与实光线，拆片和插片按材料实际折射率起算。共享变量优化和玻璃分阶段优化返回方案。（modeling.py · quick_focus / _glass_index、design.py、stages.py、agent.py · _candidate_plan，未运行测试，待核对有限物距、无焦和重复调焦）
- [x] 并行候选按共同工况、结构及监测频率复核。区分通过、超限与未判定，仅通过者排名。（subagents.py · _verify_candidate、tools.py · MeritEvaluation、static/agent-panel.js，未运行测试，待核对分结构多频 FFT MTF、改变 F/# 和空基准）
- [x] 候选继续、采用、工程和档案存取保持工作谱线与方案状态。面号失去对应时提示重建，保留并行任务历史。（agent.py · run_agent / Exchange、api.py · Project、static/collaboration.js / app.js / project.js，未运行测试，待核对三色 d 线跨轮、归档与重新打开工程）
- [x] 预览与实际请求共用工具指南。按权限和面型提示，回执附工作版本，支持长评价表分页与分支试算摘要回查。（agent.py · compose_prompt / _read_record、toolsets.py、agent_context.py · action_index，未运行测试，待核对按需开关、锁定、压缩及末行超限）
- [x] 独立服务地址子模型隔离全局与项目记忆，统一新模型输出和自动摘要默认值。（subagents.py · _resolve_branch_connection、agent_context.py · ModelLimits、static/settings.js，未运行测试，待核对跨地址请求、已保存配置和服务商限制）

- [x] 取消澄光规划、设计与断点续算的固定轮数上限。按完整工具批次比较实际参数和结果，连续两遍提醒模型，三遍相同才因重复中断。保留记录与候选，用户追加或回答后重新判断。（agent.py · run_agent / _repeated_cycle、api.py · preview_checkpoint、static/settings.js、static/agent-panel.js，未运行测试）

- [x] 统一管理多次计算的总预算与停止条件，分开报告耗尽预算、锁定冲突、没有找到合格方案和有依据的不可行，并开放 Pi 风格主循环生命周期钩子。（llm_client.py · ExecutionBudget / BudgetTracker、agent.py · AgentHooks / _classify_outcome / run_agent、static/settings.js / collaboration.js / agent-panel.js；tests/test_agent_architecture.py 验证多维预算硬停机码、断点墙钟延续与 4 个钩子，Chromium 验证工作台预算配置与执行结果预算条）
- [x] 纯 Python 多协议大模型客户端层：基于已有 httpx + pydantic 零重型依赖原生支持 OpenAI Chat Completions、OpenAI Responses、Anthropic Messages 与 Google Gemini REST 四类协议，覆盖流式 SSE 与工具参数拼接、思考块过滤、多模态图片附件、Gemini JSON Schema 清洗、强制 tool_choice、可取消指数退避重试与 TokenUsage 归一化，统一接入主循环、需求提取、记忆整理与上下文压缩。（llm_client.py · complete / ModelProfile、agent_stream.py、agent_reasoning.py、agent_memory.py、agent.py、static/settings.js；tests/test_agent_architecture.py 覆盖四类协议模拟流式/多模态/Schema 清洗/重试取消与 Anthropic 需求/记忆整理，Chromium 验证模型协议切换，未请求真实外部云端模型）
- [x] 光学工具分层与按需加载：覆盖光学数值工具（4 个常驻核心 + 8 个按需领域工具包），按工程上下文自动预挂载，模型经 load_toolset 动态加载完整 Schema 与领域速查，初始 Schema 体积下降 ≥ 50%，严格服从只读规划、锁定方案与 disabled_tools，不屏蔽已授权的外部 mcp_* 工具，并随断点持久化。（toolsets.py · TOOLSETS / filter_active_tools / apply_load_toolset、agent.py、api.py · /api/toolsets / /api/agent/context、static/settings.js / agent-panel.js；`1121a75` 基线全仓 pytest 37 文件 296 通过 / 1 跳过（`test_archive_import.py:171` 缺 `OPTICCOPILOT_TEST_ZAR`），Chromium 验证 54/54 工具权限徽章、`materials` 4 项筛选与上下文预览 11/51；变基至 `e3f657e` 纳入 `full_field` 后已通过无冲突检查、ruff 检查与全量前端 `node --check`，按用户约定未重跑 pytest）
- [x] 原生并行光学子 Agent：支持 spawn_subagents（1–6 路）与 adopt_subagent_candidate，启动前全量校验 ID 与锁定方案边界，各分支持有深度隔离镜头/方案副本并在进程池上真并行计算，禁止交互提问、终端、写记忆、递归派生与 zos_* 写操作，独立地址密钥经 X-Subagent-Key 严格隔离不透传主密钥；全部结束后按同一 verify_rings、可选 verify_frequency_lp_mm、系统工况一致性检查与硬约束统一复算并输出真实最差 RMS/MTF/通光率排行榜，子日志隔离可经 read_record(source='subagent') 回查，进度实时展示且不污染主 LDE 预览。（subagents.py · run_subagents / _verify_candidate、agent.py、agent_context.py、static/agent-panel.js / collaboration.js / settings.js / app.js；tests/test_agent_architecture.py 3 路真实 Optiland 并行与工况防作弊/密钥隔离/跨线程取消回归通过，Chromium 在双高斯完成 2 路并行探索、排行榜查看、采用候选与撤销验证）
- [ ] 按任务、工程和镜头版本检索相关设计决策，显示出处和适用范围，标识过期或互相冲突的条件。保留人工审阅和禁用范围。
- [x] 后台设计对话的优化试算和复核实时映射到镜头数据编辑器，隔离工作副本并保留收敛记录。（design.py · _solve，jobs.py · preview_lens，static/agent-panel.js · refreshLensPreview。tests/test_agent_live.py、tests/agent_smoke.py 真实 DLS 优化与取消。双高斯 S11 间隔目标 29.5 mm、反远距 S4 目标 30.5 mm，采用后绝对误差均小于 0.0001 mm，撤销恢复原稿。ZOS-API 显示原生调用阶段与回读复核，未在授权 Windows 验证原生执行）
- [x] 统一设计对话入口，支持思考等级、自动折叠的公开过程摘要和 Markdown 回答。（agent.py · run_agent，agent_stream.py · completion，static/agent-panel.js · refreshAgentLive，static/collaboration.js · logTurn。Chromium 联调本地模拟模型流，验证等级传参、分块隐藏字段过滤、工具与回答折叠、表格渲染和跨工程切换）
- [x] 提高工作台文字对比度与对话可读性，浮窗和对话框支持四边四角缩放。（static/desktop.js · setupResize，static/style.css、workspace.css。tests/agent_smoke.py 在 Chromium 逐边逐角拖动助手窗和设置框，核对尺寸与对边位置，另验证 1280 × 720 矮屏对话）
- [x] 修复服务冷启动时澄光优化与 ZOS-API 导出并发加载 Optiland 导致的首次请求失败。（api.py · lifespan。复现首次并发请求导入 IdealMaterial 失败，冷启动后并发运行 tests/agent_smoke.py --double-gauss 和 tests/workbench_smoke.py 均通过）
- [x] 澄光整理需求读取当前与历史图片，按来源标注图片转录，审阅时能对照原图，图文资料与助手回答隔离，统一处理模型错误。整理请求与结果纳入已有运行日志。（agent.py · extract_requirements、collaboration.js · openRequirementsReview、workspace.js · queueCalculation。test_requirement_evidence.py 与 history_analysis_smoke.py 模拟图文请求、401、视觉输入失败，用 Chromium 实测图片上传、改正转录和导出前后记录。未联调真实视觉模型）
- [x] 需求校验区分带结构外径、入瞳和后焦，识别错行引用、无依据的良率和机械基准缺失，阻止问题行写入优化向导。补齐质量及跨单位物距。（requirements.py · validate_requirements、merit_wizard.py · merit_wizard。test_requirement_evidence.py 核对错误引用不进评价表、正常行保留、质量和物距单位换算）
- [x] 澄光执行优化前核对已确认需求，识别机械尺寸误作后焦及硬限值相互冲突，错误带来源并保留在调用记录。（merit_wizard.py · check_agent_plan、agent.py · run_agent。test_requirement_evidence.py 模拟单次、多方案与 ZOS-API 优化，核对求解前拦截错引行、保留记录，独立同值要求正常通过）
- [x] 标准点列图区分图格裁切和未到达光线，按视场列出图格外点数、实际与自动图宽，在手动分析和澄光摘要中保留。（spot_analysis.py · standard_spot、plots.js · drawStandardSpot、agent.py · _brief。test_standard_spot.py 在双高斯上按绝对坐标独立统计 20 μm 正方形框外点并核对 RMS、GEO 和到达数不变，workbench_smoke.py 在 Chromium 核对固定宽度提示）
- [x] 按指定起始面约束到像面的几何距离，独立评价逐谱线近轴焦面偏差，接入需求、工作台和共用评价入口，核对带保护窗时两种距离及调焦后的总长。（design.py · _operand_values、aberrations.py · through_focus，test_agent_optical_diagnostics.py 用无限远与 500 mm 物距的球面单片和双谱线平窗对照近轴矩阵，距离误差 ≤ 1e−10 mm，workbench_smoke.py 核对双高斯评价表）
- [x] 澄光保留长像差结果的真实峰值和缺测，标明软目标偏差、候选归属与未确认验收条件，区分鉴权、请求超时和等待用户超时，保留未答问题并隐藏服务地址，核对模型实际收到的工具内容。（agent.py · tool_content、run_agent，agent_stream.py · completion，configurations.js · operandReport。test_agent_optical_diagnostics.py 复查长结果、缺测、未答问题和请求中断，history_analysis_smoke.py 模拟 401，未联调外部模型）
- [x] 在工作台本地导出当前工程会话、可见过程、实际工具参数与结果、任务错误和处方快照，保留指定频率分析的 MTF 采样曲线，标明留存边界，隔离其他工程和授权信息。（run-log.js · exportRunLog、imaging.py · trace。history_analysis_smoke.py 在 Chromium 核对双高斯实际 T/S 曲线、异常与多工程隔离。仅本页保留明细，旧对话不能补回未存的工具结果）
- [x] 澄光主动识别可复用的偏好、纠正与工程决定，按库设置及用户原文保存，检查版本冲突并支持撤销。（agent_memory.py · memory_proposal，agent-panel.js · memoryCard，模拟模型及 Chromium 验证原话、权限、跨会话带入、撤销与工程隔离）
- [x] 在工程会话中按需整理历史对话记忆，限定用户原话、来源轮次与目标记忆库。（api.py · /api/agent/memory，agent_memory.py · review_history，模拟模型验证消息范围、工具隔离和旧会话修改须确认，双高斯浏览器回归通过）
- [x] 分析结果展示实际极值与工况、曲线读数和逐图查看，支持跨工作区拖动及整屏查看。（analysis-view.js · resultHighlights / setupGraphViewer，desktop.js · fitWindow，Chromium 实算双高斯 MTF 和离焦，核对放大 140% 前后的相同 MTF 采样、最小 RMS 与离焦位置、整屏还原、宽窄布局、点列矩阵和 OPD 双图）
- [x] 早期版本按字符预算折叠历史回答和整批工具记录（现已升级为下项的 token 预算），保留硬约束、用户原话与确认问答、失败原因及候选版本。工作台显示实际携带的历史和折叠数，澄光按原编号回查授权内容，断点续算沿用同一规则。（agent_context.py · history_messages / recent_batches / action_index，agent.py · request_messages / _read_record，api.py · agent_context，static/agent-panel.js · previewAgent，未运行测试）
- [x] 按模型设置上下文窗口、最大输出、自动压缩阈值、摘要长度与近期保留量。结合用量回报和本地预估，在发送前及连续工具调用期间自动摘要，显示压缩前后用量并保留原文回查。按历史原文与设置复用会话摘要，工具摘要限本次运行。（agent_context.py · ModelLimits / window_usage / summarize / cached_history，agent.py · request_messages，agent_stream.py · completion，api.py · agent_context，static/settings.js · modelLimitFields，static/agent-panel.js · contextMeter，未运行测试）
- [x] 澄光选择、粘贴和拖入文件，预览文字、图片、文档、PDF 和表格，接通多模态请求、历史压缩、工程和断点。（agent_files.py · parse_attachment / user_message，agent.py · run_agent / extract_requirements，static/agent-files.js · setupAgentFiles，static/collaboration.js · logTurn，未运行测试）
- [x] 新模型默认窗口 1000000、最大输出 384000，按 MangaFlow 和 Pi 的预留空间计算自动摘要上限，保留手动设置。（agent_context.py · ModelLimits / window_usage，static/settings.js · modelLimitFields，未运行测试）
- [x] 在模型设置按服务与模型主动探测思考档位，区分等级参数与显式开关，并用于真实对话请求。（agent_reasoning.py · probe_reasoning / reasoning_fields，api.py · probe_agent_model，static/settings.js · updateReasoningOptions，未运行测试）
- [x] 澄光连接外部 stdio 与 Streamable HTTP MCP 服务，分页发现工具、按服务和工具授权、逐次审阅参数，回传文字及结构化结果，支持下载二进制文件和手动附到对话。（agent_mcp.py · connections / ExternalTool.call，agent.py · run_agent，api.py · discover_mcp / decide_mcp，static/agent-mcp.js · mcpSettings / confirmMcp，未运行测试）
- [x] 交互终端按工程标签保留手动会话，澄光任务独立启动并逐次审批输入、读屏、中断和退出。支持目录及前台进程延续、调整终端尺寸和选区加入对话。共用系统权限，断开或任务结束后不恢复进程。（terminal_session.py · Shell / AgentTerminal.execute，api.py · terminal_socket，agent.py · run_agent，static/terminal-session.js · projectTerminal，未运行测试）
- [x] 修复非可编辑安装缺少品牌图片的问题（`pyproject.toml` 补齐 `assets/*`），并参照 Zemax OpticStudio 归类重构工作台功能区菜单（文件、设置、分析、优化、公差、数据库、工具与帮助），补齐分组分隔线与专用多彩图标，全部已有分析视图与既有按钮 ID 均完整接入且无空壳项。（pyproject.toml、static/ribbon.js、static/style.css；已通过 `node --check` 与静态脚本核对 56 个按钮 ID、64 个分析视图、16 个 `@` 转发与全部图标零缺失零重复，按规范未运行 pytest/Chromium，待在浏览器中实测打包安装后的图片加载与各下拉菜单交互）
- [x] 重构设置弹窗「工具权限」页面并修复侧栏按钮样式冲突：改为按工具包分组折叠卡片与双列紧凑网格，支持整组全选/半选，每项仅展示工具名与首句简述（悬停看完整说明），搜索框与分类筛选栏不再挤压截断，并隔离左侧导航按钮与全局按钮边框规则。（static/settings.js、static/workspace.css；已通过 `node --check`，未运行测试，待浏览器刷新核对显示与保存）
- [x] 补齐澄光只读规划模式与新工具返回整理：将 11 个只读分析工具（偏振三项、像面模拟、单模光纤耦合、ISO 工程图、矢高表、2D DXF、二维视场换算、逆灵敏度、变焦行程）纳入 `PLAN_TOOLS`，并在 `tool_content` 中剥离 `svg`/`pdf_b64`/`dxf_text`/`dxf_b64`/`source_png_b64`/`simulated_png_b64`/`csv`/`samples` 等大体积载荷以免撑爆模型上下文。（agent.py · PLAN_TOOLS / tool_content；已通过模块导入与 `tool_content` 剥离校验，按规范未运行 pytest）
- [x] 修复 ZOS-API `ILensDataEditor.GetIndex` 调用参数缺失导致的 `numberOfWavelengths does not match indexAtWavelength` 报错：在 `zos_runner.py` 中按 `.NET` 三参数签名预分配 `System.Array[System.Double](count)` 传入 `lde.GetIndex(surface, count, buf)`，并兼容原地写入与元组返回。（zos_runner.py · _read_surface_indices，tests/test_zos_compare.py；按规范未运行 pytest，待 Windows 本机 OpticStudio 实测复核）
- [x] 加深全站字体对比度：将主正文、次级文字（`--dim`）、表单标签、占位提示、镜头数据表、功能区菜单、设置与工具权限卡片及助手侧栏的浅灰文字统一加深至高对比深色系。（static/style.css、static/workspace.css、static/workbench.css；按规范未运行测试，待浏览器刷新核对观感）

### 待验证事项

- [ ] 运行 tests/test_ray_operands.py、test_optimization_wizard.py、test_zmx_merit.py 新增用例。双凸透镜 F2/F3 为 (±3,4)°，546 nm 中心瞳 REAX 之和应在 ±1e−8 mm 内，限值只触发 F2。复核同 Y 的逐场选择与旧 TSV，在 Windows OpticStudio 对照物高 (−3,4) mm、最大场半径 5 mm 的 F3 归一化 (−0.6,0.8)，容差 1e−12。

- [ ] 复核 tests/test_advanced_analysis.py 的双谱线零离焦 T/S 与三维 MTF 正负频率中线，比较异向像素间距下的 X/Y 边界，另查奇数点惠更斯在 Nyquist 附近的共轭频点。

- [ ] 有限物点波前与衍射（未运行测试）。tests/test_pupil.py 用物距、光阑到像面距离均为 100 mm 的均匀空气、5° 半锥角和 500 nm。按直线与球面近交点核对两种分布 p=0.5 的 OPD（1e-7 λ），按 200/cos θ 核对累计光程（1e-8 mm），权重和通量误差 ≤1e-12，65 点网格的参考球面积与解析球冠相差 ≤2%。另核对离轴、偏振、部分挡光、双轴入瞳、FFT 近轴极限、惠更斯网格收敛、CSV 和 OpticStudio 实机。

- [ ] 双轴孔径（未运行测试）。首面为光阑，Rx=50 mm、Ry=100 mm，n=1.5，平面出射。无限远 XZ/YZ 的焦距为 100/200 mm，像方 F/10 选 XZ、YZ 得直径 10、20 mm。物距 200 mm，XZ 近轴工作 F/10 得 20 mm，YZ 像方平行。绝对误差目标 1e-8 mm。核对非首参考色、前置柱面、X/Y 切换、结构 APER 四种单位和 ZMX 回读。

以下条目只在实际完成相应验证后打勾，记录所用版本、条件、误差和结论。历史通过数只对应当时的代码与用例集合，不能沿用到后续提交。

- [ ] 同物点多色复算（未运行测试）。两条不同折射率谱线，按非首主波长给定像高，比较反求物点与各色实际发射，轴向离焦不应改变物点。包含 X、Y 各一非零场及两个同 Y 不同 X 场。相同网格、真实谱权重下主追迹、零离焦及二维频谱中心截面 MTF 差 ≤ 1e-10。用两等强点源相隔 10 μm 作解析参考，沿位移方向 50 lp/mm 的 MTF 为 0，正交方向为 1，误差 ≤ 1e-10。另核对低频与加密窗口的收敛差异。
- [ ] 像面与光纤（未运行测试）。完整窗口内像元积分前后能量相对差 ≤ 1e-10，双谱线彩色图关闭全部退化项时各通道逐像素一致。均匀无像差圆瞳与高斯基模理论最佳接收效率 0.8145，128 点网格绝对差目标 ≤ 0.015。核对 H/V 对称性、倾斜零点、离焦和未跨过 1 dB 的空读数。
- [ ] 双轴衍射退化到球面（未运行测试）。无限共轭，空气中 n = 1.5、厚 5 mm、前后面 Rx = Ry 分别为 +50、−50 mm，圆锥及多项式为零。首面光阑，EPD 2 mm，像距 49.15254237 mm（厚透镜近轴后焦距），550 nm 轴上。与同参数球面对照，OPD RMS、PV 差 ≤ 1e-5 λ，FFT 网格 128 及 256 下同一镜头 X/Y 的 50 lp/mm MTF 差 ≤ 1e-4，零频误差 ≤ 1e-10。再交换一组不等的 Rx/Ry，核对两向截面、频率标尺及能量图互换。
- [ ] 惠更斯采样（未运行测试）。空气中 500 nm、参考球半径 100 mm、瞳点投影跨度 X/Y = 10/5 mm，方向余弦跨度除以波长为 200/100 lp/mm，自动间距应为 1.25 μm，绝对误差 ≤ 1e-8 μm。指定 3 μm 时应提示混叠并排除该位置的扫描极值。另与 OpticStudio 对照同场、同色、同焦面、同采样的 PSF、MTF 和 OPD，检查加密收敛、遮挡、半波越限和工作台 CSV。
- [ ] WFNO 互转（未运行测试）。按 OpticStudio 样例 sc_asphere1.zmx 的 WFNO 行核对轴上主波长、目标 2.6、零权重，往返误差 ≤ 1e-12。另核对多波长非首主波、非零权重与量纲缩放、未指定工况的多场目标及硬约束保留。核对 WFE、STREHL 与相同环数、网格的独立窗口取值。
- [ ] 双轴入瞳与工作 F/#（未运行测试）。空气中无限共轭，S1 仅 Rx = 50 mm，n = 1.5，厚 5 mm，S2 为平面浮动光阑，净半径 5 mm。按折射和平移矩阵，X 向 A = 29/30、Y 向 A = 1，B 均为 10/3 mm。应得 EPLx = 100/29、EPLy = 10/3、EPDx = 300/29、EPDy = 10 mm，像方与近轴工作 F/# 在 X 向为 29/3，Y 向无有限值。绝对误差 ≤ 1e-8（长度用 mm）。
- [ ] 工作 F/# 实光线（未运行测试）。同轴空气平板模型，两面 n = 1，物距 100 mm，物方半锥角 30°，孔径足够大。四边缘 NA = 0.5，WFNO、SFNO、TFNO 均为 1，绝对误差 ≤ 1e-8。另核对有限物距环曲面、迭代瞄准、面遮挡与边缘失效的区别、OpticStudio 逐场对照、评价行复用、历史与 CSV。

- [ ] 方向聚焦与优化。空气中 X 向平凸柱面镜，首面 Rx = 50 mm、Ry 无穷大，n = 1.5、厚 5 mm、后面平面。按单折射面光焦度和玻璃内平移解析计算，EFLX = 100 mm，BFLX = 96⅔ mm，Y 无焦。物距 200 mm 时 X、Y 近轴像距分别为 196⅔ 和 −203⅓ mm，目标绝对误差 ≤ 1e−8 mm。交换轴向，核对无焦目标报错和参考平面。以独立像距扫描的加权质心 RMS 极小点对照快速聚焦，检查边界、通光比例、各色各场非等权、RMSX/Y 逐行值与同瞳实光线一致性。复核 X 半径和 Y 偶次项的扫描、优化、±σ、补偿、固定种子逐件重放及工程重开。对照 OpticStudio 19.4 的主波长 EFLX/Y、四种长度单位和零系数 VPAR 往返，包括局部面组和非主波长不映射。

- [ ] 核对柱面与环曲面。片高 5 mm、半径 ±50 mm 的两向柱面应有一轴曲率 0、另一轴 ±0.02 mm⁻¹。等半径无圆锥和高阶项时与标准球面交叉比对。检查顶点 Y 曲率 1/Ry+2A2、法线方向及归一化、交点残差和 RMS² = RMSx² + RMSy²。常规双精度样例的交点残差目标 ≤ 1e-8 mm，截面曲率绝对误差目标 ≤ 1e-10 mm⁻¹。涵盖负旋转半径、临界口径、斜向面间干涉、选面、工程重开、三维切面、澄光和四种单位 ZMX 往返。与 OpticStudio 在同场同色同瞳下核对 Cylinder.zmx 的线焦和通过数，分开记录净口径裁切差异。

- [ ] 核对面孔径与遮光。用准直光在平面光阑上对照环形通光面积比 1−(内半径/外半径)²、矩形和椭圆解析面积。与 OpticStudio 同瞳对照偏心、支架、旋转多边形及复合遮挡的交点和首截光面。逐场核对发射数等于到达数加首次失效总数，并检查自动口径、点列、优化、主光线受阻、ZMX 多单位往返、工作台预览、历史 CSV 和澄光读数。

- [ ] 核对物方光锥。检查有限物距轴上及离轴主光线、两种分布各环实测角、四向边缘净口径、权重之和为 1 及总立体角为 2π(1−cos α)。对照部分截光、全遮挡、镀膜与偏振下的首失效面和通量。核对同环数的标准点列、矩阵及评价表 RMS/R80/FLUX，工作台联查、CSV、历史回放、澄光回查及 ZMX 半角往返。对比 OpticStudio 19.4 同条件数据并记录差异。
- [ ] 核对全视场像差。用 README 中 Cooke 的 17 × 13 场角网格及有限物距等物高网格，对照同条件正负 X/Y 单轴 Standard Zernike、斜场分量与方向、先减分量均值再合成的幅值。检查形状遮罩、边界、主光线被截、拟合缺秩、全场失败、反射系统、三级分表、CSV、快照及澄光回查。用授权 OpticStudio 对照同场同瞳采样。
- [ ] 在 Linux Bash 和 Windows PowerShell 分别联调交互终端。核对中文输入、补全、目录保留、Python 交互、连续输出、窗口缩放、跨工程切换、Ctrl+C、退出码和断线清理。核对澄光操作审批、追加要求撤回、手动与任务会话隔离、停止与暂停回收、恢复后不重放输入、令牌和日志范围。
- [ ] 用本机 opticcopilot-mcp 和独立 Streamable HTTP 服务核对目录分页、同名工具、定义变更、拒绝及超时、暂停与撤权后恢复。核对文字与结构化结果、长结果分页回查、二进制下载和重新附加、日志及模型实际接收范围，确认锁定和只读规划不连接。
- [ ] 在真实 Chromium 中核对坐标断点/返回与逐面偏倾的界面编辑、二维/三维光路、局部与全局逐面光线表及 CSV 导出，并在授权 OpticStudio 中按相同 Order 0/1 与坐标返回条件对照 Global Vertex 及 Single Ray Trace。
- [ ] 在真实 Chromium 中核对单反射镜、卡塞格林、曼金折反射镜及 45°/90° 折叠光路的反射面切换、二维/三维光路显示、逐面光线表（面后折射率、传播方向与带符号光程）及 CSV 导出，并在授权 OpticStudio 中对照同条件近轴焦距、Single Ray Trace、点列图与 OPD。
- [ ] 使用真实远端 OpenAI Responses、Anthropic Messages 与 Google Gemini 模型服务联调流式工具调用、多模态附件、按需工具包挂载及多路并行子 Agent 的长任务表现，并在 Windows 授权环境下复核进程池与 ZOS-API 串行通道并存。
- [ ] 核对多附件粘贴、拖入、删除、文字预览、扫描与图文 PDF、Office 表格和工作簿起始行列。用真实视觉及纯文本模型核对多轮、仅文字、历史压缩回查、编辑分支、断点、工程重开和日志附件范围。
- [ ] 复核百万窗口下默认 80 万触发线、16 万自动摘要上限、38.4 万输出与剩余空间。核对模型目录声明、无效档位校验、开关对照、限流、端点及规划模型切换，检查对话、需求、记忆和压缩请求的真实出站参数。
- [ ] 用支持用量回报和无回报的模型分别核对 JSON 与 SSE、两种输出参数、设计与规划模型切换、输出预留、阈值边界、超长分段和压缩失败。检查连续追问、分支及工程重开后的摘要复用，修改原文或缩小历史范围后不带入旧摘要。
- [ ] 核对澄光默认、自定义小预算和 0 关闭自动压缩时的上下文预览、过程和日志。检查多工具协议配对、候选和方案变化、约束与失败原因、追加及回答、跨批暂停恢复，核对回查分页、历史范围、禁用权限和实测图字节隔离。
- [ ] 按 README 核对双臂主光线光程零点、半波长偏置及换臂符号。用独立 OPD 采样比对子孔径实际瞳点与截光，检查顶点倾斜、出瞳轴比、指针和 CSV。复核旧预设、独立窗口和澄光锁定结构，与授权 OpticStudio 同条件对照。
- [ ] 固定结构、光谱、视场、网格、去项和实测图配准，逐行对照 FOUC 与傅科分析的 RMS、重合点数，MECS、MECT 与各方向对比度图的 MTF，以及 MECA 与双向平均。核对工作台追加与取消、TSV、方案保存、澄光复算、优化候选和公差抽样，再与授权 OpticStudio 对照并记录误差。
- [ ] 按 README 的同臂、半波、互补刀口、零频和剪切自相关条件复核 wave_optics。核对实测图上下方向、配准、缺失区、偏振限制、采样收敛、历史与 CSV，再用相同条件对照 OpticStudio，记录尺度、残差和误差来源。
- [ ] 用 README 的解析离焦波前核对四种 Zernike 制式、环形 ε=0 的退化和 Fringe 第 37 项。固定参考球、瞳轴、采样、去项、谱线和项数，对照授权 OpticStudio 和 ZERN 逐行系数。检查截光、秩不足、视场缺项、旧工程、快照与 CSV。
- [x] 对照手写评价表与 merit_wizard 的逐行结果，核对 ±、范围、单位、精确等号、重叠场点与结构限值冲突、零权重监视、旧行公式引用、重复生成、无界变量、原文和未映射项。复核草案与原方案隔离、澄光权限、工程往返及过期结果。（tests/test_optimization_wizard.py、tests/workbench_smoke.py。反远距基准与小孔径结构各 8 环，实测值、残差及贡献逐行相同。澄光使用工具权限及模拟协议测试，Chromium 复算 16 环后改名阻止旧草案写入。）
- [x] 对照 README 解析非球面，检查 129 点间的 1.84 mm 极小值（绝对误差目标 1e-9 mm）、不等口径、环带边界、等高边台、胶合件、末面到像面及相交。核对实体轴向包络两端、变焦镜筒禁入区、逐结构制造预览与评价/优化/公差的同条件尺寸、TSV 往返和澄光记录。（tests/test_spacer.py、tests/test_workbench.py、tests/workbench_smoke.py。MINTH、MINEDGE 在 1e-9 mm 内符合解析值，已核对几何边界、评价、优化、公差、Chromium 及模拟模型协议下的实际计算记录。）
- [ ] 用逐面系数求和对照 Optiland 的 `seidels()`，核对最大场、轴上和有限物距指定场、相消项、奇次非球面说明。以无限远首面 y = EPD/2 的 YNI = y²/R 及平面零值核对符号，再对照授权 OpticStudio 逐面 YNIP、不同长度单位 ZMX 进出与权重。
- [ ] 以近轴矩阵和实光线像面交点 −yN/M 分别核对色焦移，检查无色散、参考谱线非首条、截光、平行光线和工作 F/#。
- [ ] 逐项独立复算 diagnose 输入、正负试步与送审方案，覆盖边界单侧步、未设界、拾取增量、最差场切换、MTF 频率缺测、硬约束拒绝和零建议。核对手工与澄光的输入版本、禁用工具、锁定方案、失败后恢复及 CSV。
- [ ] 核对拾取联动、非球面系数偏移和倍率、无界变量标记、近轴 F 数求解及求解与多重结构共同回读；与原生 Cooke 的逐面数据对照。（tests/test_zmx_controls.py，未运行）
- [ ] 核对厘米物高、英寸导出、非球面缩放、N-BK7 d 线参考值、真空环境与 24 条谱线、当前结构非第一列及结构表回读。用授权 OpticStudio 比较多结构各位置的几何和追迹输出。（tests/test_zmx_adapter.py，未运行）
- [ ] 核对 SCHOTT SK16 与 AR 在无外部目录时的来源、附件优先、工程往返、物高权重、奇偶非球面、常数 AGF 及膜层顺序。用授权 OpticStudio 回读并比较逐面光线。（tests/test_zmx_adapter.py，未运行）
- [ ] 核对澄光超过 16、64 轮仍能调用工具，旧设置和旧断点不再限次。覆盖单工具、多工具交替、重复报错后修正、连续改变参数或候选、追加、提问、暂停与恢复，检查循环停止时的记录和候选。
- [ ] 核对规划工具权限、锁定方案、模型请求和工具执行时的追加消息、取消与任务结束竞争。（tests/test_agent_integrated_tools.py，未运行）
- [ ] 用平面限光的圆盘面积、离轴截距和中心遮挡核对入瞳边界，检查三种瞄准、截光面、未收敛、257 点光瞳截面、操作数和 CSV。（tests/test_pupil.py，未运行）
- [ ] 对照 README 有效入瞳窄带算例。12 环、144 方位、5 级、半径容差 1e-8、面积比容差 1e-6，270° 区间端点绝对误差目标 2e-8，面积比绝对误差目标 2e-6。核对未发现通光与未收敛、非均匀方位权重、首截光面统计、旧预设、快照与 TSV、澄光摘要及优化与公差判据。
- [ ] 对照有限物距和无穷远轴上光程、球面 Snell 角、非球面离轴法线、截光和远心偏差，核对 ZERN 同环数分析与优化复核。
- [ ] 核对本地 Hammer 固定种子重放、分层起点、约束不可行、合格未改善和多结构独立增量，核对候选采用、历史导出及任务取消。
- [ ] 核对耦合二次目标的方向正交性、盒角可行步、失效试探、评价预算与实光线复核，核对工作台试步 CSV。
- [ ] 用单变量解析步、触界、无效差分和拒步核对 DLS，复核多结构候选、预算及工作台导出与工具返回一致性。
- [ ] 对照 README 单透镜三段筒孔解析值，径向间隙绝对误差目标 1e-9 mm。核对局部曲面、等高边台、接触、轴向分离空值与行引用、多交区、单边预留、变焦临界位置、剖面 CSV、工程与 TSV 往返、澄光和优化公差复算。
- [ ] 对照非等距节点、实光线像面平移、窄筒段穿越和加密预算耗尽场景，逐项核对曲线、限位、装配余量与未解决区间。
- [ ] 用独立展开的相邻镜组位置核对共用间隔、增量拾取和结构限值，检查只改结构变量的候选往返、变焦扫描轴向漂移、截光和干涉。
- [ ] 对照厚透镜公式与球面 Snell 折射，核对有限和无限物距焦点、像高、出射角、平面极限和公差时的名义几何。用工程往返核对变量边界、拾取依赖和求解报告。
- [ ] 核对奇偶瞳环下两轴 OPD 端点和通光掩码，检查截面与全瞳相同位置的去项结果。
- [ ] 对照点列矩阵与独立光线交点，检查离焦、公共参考、横向色移和全遮挡单元格。
- [ ] 核对空白启动、显式载入样例、无初始镜头时澄光提案到优化复核的工作版本，以及接口对非法参数的拒绝。

- [ ] 独立核对逐面光线、点列、畸变、OPD、PSF 和 MTF，分别覆盖有限物距、离轴、截光及超出采样范围。
- [ ] 逐结构对照独立展开的镜头，核对温漂、拾取、共享变量和硬约束判定。
- [ ] 对照已知可行与不可行设计，核对优化候选、相关误差、装调前后及同种子样本复算。
- [ ] 用同一输入对照手工操作、HTTP、MCP 与澄光工具结果，检查锁定条件和历史记录。
- [ ] 在具备授权的 Windows 主机上核对 ZOS-API 版本、原生文件依赖、分析数据和优化结果。

## dot 提交审查修正

- [x] 防止跨页版本覆盖，保留本地分支检出，支持局域网 HTTP 生成版本 ID。（settings.js · commitTree / versionId，未运行测试）
- [x] 工程报告和版本复算区分缺测、执行状态与硬约束，列出 MTF 缺失方向及频段。（reporting.py · professional_report / manual.js，未运行测试）
- [x] 工作 F/# 多波长追迹按参考谱线固定入瞳，矩阵与多色能量、MTF 共用，ZMX 往返保留 PWAV。（imaging.py · shared_aperture / engineering.py / aberrations.py，未运行测试）
- [x] AGF 同内容去重，不同内容的冲突按目录隔离并展示。（catalogs.py · catalogs / zmx.py / materials_catalog.py，未运行测试）
- [x] 后台任务按会话与窗口归属，接回记录回收，对外导出不带查询标识。（workspace.js · queueCalculation / pruneReconnectEntries / app.js，未运行测试）
- [x] 允许未完成的编辑本地切换标签，保留上一次可恢复草稿。（project.js · suspendProjectTab / restoreProjectTabState，未运行测试）
