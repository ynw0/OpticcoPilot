# OpticcoPilot · AI 光学设计工作台

在浏览器里编辑镜头处方、追迹光线、比较像质、优化参数并估算公差合格率。接入支持工具调用的 Qwen 或 DeepSeek 后，可以用中文提出设计要求，让模型安排计算、比较方案并解释取舍。没有模型服务也能直接使用数值工具。

[安装与启动](#安装与启动) · [Zemax 数据与处方](#zemax-数据与处方) · [双高斯算例](#双高斯算例) · [接入本地模型](#接入本地模型) · [处方格式](#处方格式) · [HTTP 与 MCP](#http-与-mcp) · [开发规范](agent.md)

[旧版工作台截图](docs/workbench.png)

**当前适用范围**　本地处方支持沿正 Z 方向传播的有限物距或无穷远轴对称顺序透射系统，包括平面、球面、圆锥曲面及径向非球面。可逐波长计算，也可按谱线权重计算多色衍射 MTF。独立照明场景、OS Optics 原生项目和 OpticStudio 工程各有自己的输入与计算条件。

本轮功能未运行测试，未在 Windows 上联调 ZOS-API。下文双高斯数值与良率来自此前版本，供复核条件参考。工作台尚未覆盖完整的 OpticStudio 产品功能。

## 安装与启动

使用 64 位 Python 3.12。在已取得仓库访问权限的电脑上，拉取新分支。已有该分支的本地副本时，直接进入项目根目录。

```bash
git clone --branch optical-design --single-branch https://github.com/ynw0/OpticcoPilot.git
cd OpticcoPilot
```

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[mcp]"
.\.venv\Scripts\opticcopilot.exe
```

**Linux**

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install '.[mcp]'
.venv/bin/opticcopilot
```

打开 [工作台](http://127.0.0.1:8765/) 或 [交互式接口文档](http://127.0.0.1:8765/docs)。首次打开需等待计算库加载。默认只监听本机，服务没有账户认证。使用照明工具还需要可用的 LLVM 运行库。

<details>
<summary>离线安装</summary>

在操作系统、处理器架构和 Python 版本都与目标机一致的联网电脑上，进入项目根目录，激活虚拟环境后运行以下命令。

```bash
python -m pip wheel ".[mcp]" -w wheelhouse
```

把整个 `wheelhouse` 目录复制到离线电脑。在离线电脑上新建并激活虚拟环境，然后从该目录的上一级执行安装。

```bash
python -m pip install --no-index --find-links wheelhouse "opticcopilot[mcp]"
opticcopilot
```

工作台静态资源和默认双高斯处方随包安装。另行准备系统运行库、模型服务及所需的商业软件。如果需要其他仓库算例，也请复制 `examples` 目录。

</details>

## 工作台

用 **新建** 建立空白顺序处方，填入表面参数后选择 **追迹与分析**。入瞳、视场、波长、面型和通光半径共同决定追迹结果。**打开处方** 和 **保存处方** 读写镜头 JSON。**工程** 菜单可将处方、候选、对话文本、分析采样、优化和公差参数一起保存为 `.optic.json`。重新打开工程时按当前引擎复算。工具调用的完整数据可通过 **导出结果** 单独保存。

拖动处方与光路之间的分隔条可调节工作区。点击光路中的表面会选中对应的处方行。剖面支持滚轮缩放、平移、双击复位，三维视图支持旋转。两种视图使用逐面交点，显示时抽取部分到达像面的光线。关闭某个视场的光路显示不会改变计算条件。

在 **面属性** 中输入顶点曲率、圆锥系数和非球面项，可按入射侧至基底的顺序编辑膜层。**选玻璃** 在 Optiland 和本机 AGF 目录中查询当前各波长折射率。选择 **优化 → 玻璃替换优化** 可在选定的面后介质逐一试用厂商牌号，保持几何不变，用相同的 12 环评价函数复算原处方和每个替换方案。

在 **像质与像差** 里切换分析，在光路剖面右上方选择谱线。结果表可导出 CSV。当前顺序分析采用 Optiland，按各条谱线的折射率分别建模。

| 分析 | 数据与单位 |
|---|---|
| 点列图、R80 | 以像面交点的质心为中心，R80 是累计到达光线强度达到 80% 的最小采样半径，单位 μm |
| 光线像差 | 归一化光瞳的子午与弧矢扇形采样，横向误差相对该视场主光线，单位 μm。无有效主光线时该扇形数据不可用 |
| 纵向像差、场曲 | 各瞳带轴上光线的交轴位置、子午及弧矢近主光线的交点位置，均以像面为零点，单位 mm |
| 畸变 | 实际主光线与参考像高之差除以参考像高。可选 f-tan 或 f-theta，比例尺取自近轴追迹。轴上不定义百分比 |
| 波前光程差 | 参考主光线的瞳面光程差采样、RMS 和峰谷值，单位为波长。可选去除倾斜和活塞 |
| FFT PSF、MTF | 对追迹得到的复瞳函数进行衍射计算。PSF 图以峰值归一，像素间距分 X、Y 报告。MTF 取光学传递函数的归一化模值 |
| 逐面光线数据 | 选择处方视场和单位圆内的瞳坐标，查看逐面交点（mm）、方向余弦和通光状态 |

**光线与场** 提供离焦点列、网格畸变、光瞳像差、入射角与瞳高、逐色及随视场分析。Y–Ybar 使用近轴光线，赛德尔图是三级像差诊断。**衍射与传递** 提供几何 MTF、FFT 和惠更斯 PSF 截面、二维 MTF、线与边缘扩散、衍射包围能量及多色 MTF。几何和多色曲线用处方区的空间频率作为横轴上限。高斯束按 ABCD 传递，像面模式重叠仅用于同轴 TEM₀₀，未包含截光、像差或界面损耗。

**表面与偏振** 提供径向矢高、斜率、子午曲率、Jones 光瞳及薄膜角度和光谱扫描。膜系使用相干传输矩阵，报告 s、p 两个方向的反射率、透射率、吸收率、相位、相位差和透射二向衰减。选中理想透射面时，膜系工具单独报告对应裸界面。前向散射在选定面折射后，按给定概率与随机种子在局部切平面抽取高斯斜率并继续逐面追迹。它限于近轴入瞳瞄准和忽略偏振的理想透射系统，丢弃后向光线，独立于相干波前和优化计算。

**加入报告** 固定当前分析的图表、处方和采样。**工程 → 多图报告与打印** 可按 2 × 2、2 × 3 或 3 × 3 排版导出自包含 HTML。报告内含镜头数据，按工程资料保管。报告与最近 12 次计算记录随页面关闭而清除。

**优化 → 滑块调整选中面** 在松开滑块时复算当前方案，列出改动前后评价函数及各色各场 RMS。**优化 → 变量与评价函数** 可添加曲率半径、间隔、通光半径、非球面项和圆锥系数，设置搜索范围、焦距、RMS、通光比例、MTF 及畸变约束。**公差分析** 使用同一组指标定义，按所填标准差独立抽样。选择 **保留参数** 后，可以切换工具继续编辑，或在设计对话中勾选 **锁定手工优化方案**。锁定后，模型可请求执行该方案，工具层使用已保存的参数，并关闭整份处方及玻璃替换工具。未锁定时，可以从 Agent 调用记录打开其优化方案，核对面号和边界后再保留。

在 **设计对话** 中可以围绕当前处方连续提问。生成候选后可逐面核对差异、按相同采样重新计算或继续讨论候选。**同条件复算与对比** 会检查孔径定义和设定值、物距、瞄准、温压、偏振、视场、波长和权重。即使系统孔径定义相同，改变几何仍可能改变实际入瞳，复算表逐色列出变化。采用候选后，可用 **撤销** 和 **重做** 切换。新任务可先清空对话，历史问答会随下一轮请求发送到已配置的模型服务。

## 双高斯算例

1. 启动后自动加载 [50 mm F/2 双高斯处方](opticcopilot/double_gauss.json)。入瞳直径为 25 mm，波长为 546.074 nm，物方半视场角为 0°、10° 和 15°。
2. 点击 **核对近轴结果**。独立矩阵、OS Optics 和 Optiland 三种计算应得到约 **50.014874 mm** 的有效焦距和 **29.456836 mm** 的后焦距。这里仅核对两个近轴量。
3. 只调像面时，点击 **联合调焦**。要同时优化第 1 面曲率半径和第 11 面至像面的距离，选择 **多变量优化**，将下方参数粘贴到输入框，点击 **执行任务**。

```json
{
  "variables": [
    {"surface": 1, "parameter": "radius", "lower": 28, "upper": 32},
    {"surface": 11, "parameter": "gap", "lower": 28, "upper": 31}
  ],
  "limits": {"efl_mm": 50, "efl_tolerance_mm": 0.1, "min_ray_fraction": 1},
  "starts": 3,
  "seed": 42,
  "max_evaluations": 40
}
```

### 怎样判断候选是否值得采用

本例要求有效焦距为 50 ± 0.1 mm，所有采样光线都要到达像面。下表来自一次 12 环复核，每个视场发射 469 条光线。不同数值库版本下的搜索结果可能略有差异。

| 指标 | 原处方 | 候选处方 |
| --- | ---: | ---: |
| 有效焦距（mm） | 50.0149 | 49.9007 |
| 0° RMS 半径（μm） | 16.62 | 28.09 |
| 10° RMS 半径（μm） | 41.50 | 38.57 |
| 15° RMS 半径（μm） | 75.28 | 65.25 |
| 综合 RMS 半径（μm） | 50.55 | 46.67 |

**离轴光斑变小，轴上光斑变大。** 如果应用更看重中心清晰度，应先核对轴上指标。综合 RMS 是各波长、各视场 RMS 半径的均方根，无法代表每个视场的表现。本次也没有约束 MTF。

先点 **导出结果** 保存输入、参数和计算记录。点 **采用此候选处方** 后工作台会重新追迹，也可以 **撤销**。**保存处方** 下载的是可再次打开的镜头 JSON。刷新页面前请保存需要保留的设计。

算例的半径、间距和 e 线折射率取自 [US4123144A 实施例 9](https://patents.google.com/patent/US4123144A/en)，长度缩放为一半。各面通光半径由本项目补设，未覆盖专利全部视场，也未指定实际玻璃牌号。

## 接入本地模型

模型服务需要提供兼容 OpenAI 的 `/chat/completions` 接口并支持工具调用。先停止工作台，在启动进程的终端里设置地址和实际部署的模型名。以下示例假设本机 vLLM 将模型命名为 `qwen-local`。

```powershell
$env:OPTIC_LLM_URL = "http://127.0.0.1:8000/v1"
$env:OPTIC_MODEL = "qwen-local"
.\.venv\Scripts\opticcopilot.exe
```

```bash
export OPTIC_LLM_URL=http://127.0.0.1:8000/v1
export OPTIC_MODEL=qwen-local
.venv/bin/opticcopilot
```

服务启用了鉴权时，另设 `OPTIC_API_KEY`。任务、处方和工具反馈会发送到所配置的模型地址。使用内部处方时，确认地址指向批准使用的服务。

**AI · 从需求新建设计** 从任务描述和本次对话开始，编辑器处方留在本地。可以先说明系统用途、目标、工作条件和限制。例如：

> 设计一个无穷远成像物镜，焦距 80 ± 0.5 mm，入瞳直径 10 mm，波长 532 nm，半视场 0°、3° 和 6°。先列出材料假设，提出初始处方，优化后检查每个视场的 RMS 半径。轴上要求不超过 15 μm。

新建时可检索并查阅初始结构，或独立计算照明场景。模型用 `propose` 提交的处方通过校验和追迹后，本轮才可对它分析、优化和估算公差。采用候选前可以在计算记录中查看参数和追迹结果。

**AI · 分析与优化当前处方** 会把编辑器中的处方随任务发送。例如：

> 先核对这支镜头的焦距，再把第 11 面到像面的距离限制在 28 至 31 mm 之间做联合调焦。比较三个视场调焦前后的 RMS 半径，指出哪个视场变差。最后计算候选在 50 lp/mm 下的子午和弧矢 MTF。

模型在工作副本上调用工具，工程师决定是否采用候选。展开 **查看计算数据** 可以检查工具参数和结果。如果模型没有调用工具，请先核对服务的工具调用配置。仓库的模型协议测试使用模拟响应并执行真实计算，具体模型的调用能力要在部署环境验证。

## 处方格式

用 **打开处方** 载入 [双凸透镜](examples/singlet.json) 即可查看简单的两面系统。JSON 顶层包括 `name`、系统孔径、`fields`、`wavelengths` 和按传播顺序排列的 `surfaces`。

| 字段 | 含义和输入方式 |
| --- | --- |
| `aperture_type` | 默认 `EPD`，此时在 `epd` 填入瞳直径 mm。选 `float_by_stop_size` 时由光阑直径与前组求入瞳，无需数值 |
| `aperture_value` | `imageFNO` 为绝对焦距除以入瞳直径。 `workingFNO` 由单位入瞳下的近轴像方边缘光线斜率换算。 `objectNA` 和 `objectCone` 仅用于有限物距，后者为空气中的物方半锥角，单位 °。本地引擎用半锥角的正弦设置 NA，沿用瞳面采样，未实现 OpticStudio 的等角度采样 |
| `object_distance_mm`、`aiming` | 物面到首面顶点的正距离，省略时物在无穷远。有限物距物高为距离乘半视场正切。瞄准方式为 `paraxial`、`iterative` 或 `robust` |
| `field_weights`、`wavelength_weights` | 正权重列表，长度与对应轴相同，默认等权。用于默认加权 RMS 目标。多色 MTF 也使用谱线权重 |
| `environment` | 可选 `temperature_c` 和 `pressure_atm`，只修正有热色散数据的目录材料。数值折射率保持不变，无结构热膨胀模型 |
| `polarization` | 默认 `ignore`。无偏振用 `unpolarized`，另支持 `H`、`V`、`L+45`、`L-45`、`RCP`、`LCP` |
| `fields` | 物方半视场角，单位为度，从 0 开始递增 |
| `wavelengths` | 真空波长数组，nm |
| `radius`、`conic` | 有符号的曲率半径，mm。曲率中心位于顶点右侧时取正。平面用 `null`，界面留空。圆锥系数默认为 0 |
| `a3` 到 `a10` | 叠加在圆锥基面上的 Aₖrᵏ，系数单位 mm⁽¹⁻ᵏ⁾。奇次项为零时按偶次面建模 |
| `coating`、`layers` | 可选 `ideal`、`fresnel` 或 `film`，后两者要启用偏振计算。各膜层填物理厚度 `thickness_nm`，并指定常数 `n`、`k` 或 COATING.DAT 膜材 `material` |
| `gap` | 到下一面顶点的轴向距离，mm。最后一面填到像面的距离 |
| `n` | 面后折射率。单值对所有波长生效，数组与波长逐项对应。Optiland 材料使用 `schott:N-BK7`，本机 AGF 使用 `agf:SCHOTT:N-BK7`，严格匹配并逐色求值。物方和像方折射率为 1 |
| `agf_absorption` | 系统开关，默认关闭。启用后根据 AGF 的 IT 记录计算玻璃体吸收，只作用于明确指定的 AGF 材料 |
| `clear`、`stop` | 通光半径，mm。全系统恰好一个面标记为 `"stop": true` |

面号从 1 开始。程序在 32 个径向位置检查相邻面是否相交，实际加工前还需校核边厚和装配空间。

## 计算方法与限制

### 追迹和像质

Optiland 使用六角形瞳面采样。常规分析默认 8 环，每个视场、每条谱线发射 217 条光线。点列图以到达像面的光线质心为原点，等权计算 RMS 半径。通过光线的数量占比不能代表能量透过率。

FFT MTF 分别在子午 T 和弧矢 S 的频率轴上插值，超出范围时返回 `null`，界面显示“—”。多色 MTF 在各单色 PSF 的物理坐标上计算复光学传递函数，保留相对首条谱线主光线的位移，按谱线权重乘平均透过通量叠加后取模。超过任一谱线的采样上限时留空。几何 MTF 由落点和光线强度直接求得。衍射包围能量以 PSF 峰值为中心，按有限窗口内总能量归一。比较设计前后结果时，请保持视场、谱线、采样和评价频率一致。

### 优化和公差

- **变量**　可选曲率半径 `radius`、间距 `gap`、圆锥系数 `conic`、通光半径 `clear` 和 `a3` 至 `a10`。批量添加半径或厚度时默认使用当前值的 ±10%，可在执行前修改。初值须落在给定区间内，曲率半径区间不能包含零。
- **搜索**　默认 `least_squares` 使用 SciPy 有界最小二乘法，`max_evaluations` 对应每个起点的 `max_nfev`，数值求导还会调用目标函数。全局搜索选用 `differential_evolution`，种群规模为变量数的 5 倍，按预算执行完整代数，至少需要 2 个种群的评估量。两者使用相同的 6 环采样、RMS、焦距残差和超限惩罚。`starts` 默认 1，最多 32。第一个起点使用当前处方，其他起点按 `seed` 在各变量范围内均匀抽取。
- **畸变**　`limits.max_distortion_pct` 约束处方内各离轴视场的 f-tan 畸变绝对值，单位为百分数。各谱线分别计算。只有轴上视场的处方无法指定畸变要求。
- **复核**　原处方与候选统一使用 12 环。对每个起点复核求解器末点和搜索中表现较好的可行点，必要时向原处方回退。优先满足约束，再比较评价函数。`converged` 表示选中起点的求解器状态（未选中候选时取第一个起点），`feasible` 表示符合要求，`improved` 表示找到可采用的改善方案。`runs` 记录每个起点，`selected_start` 从 1 计数。没有改善时保留原处方，`selected_start` 为空。
- **约束**　`limits` 可指定 `max_rms_um` 和 `min_ray_fraction`，后者默认为 1。焦距目标 `efl_mm` 与允许偏差 `efl_tolerance_mm` 配对使用。`min_mtf` 和 `frequency_lp_mm` 配对使用，所有谱线、视场和两个方向均须满足下限。

**评价函数** 在 `limits.operands` 中逐行定义。不设置操作数时使用各色各场 RMS 半径平方的加权均值。自定义操作数按每个匹配样本计算 `weight × (误差 / scale)²`，单侧限制只计超限部分。硬限制须设为不等式。每行可限定视场或波长，结构尺寸与多色量按适用条件填写。

| 指标 | 含义 |
| --- | --- |
| `RMS`、`GEO`、`R80` | 质心 RMS、最大半径、80% 能量半径，μm |
| `PASS`、`FLUX` | 到达光线比例、透过通量比例 |
| `MTFT`、`MTFS`、`POLYT`、`POLYS` | 单色与多色子午、弧矢 MTF，必填频率 lp/mm |
| `DIST`、`CHIEF`、`CRA` | 离轴畸变绝对百分比、主光线像高 mm、像方主光线角 ° |
| `WFE`、`STREHL` | 去除活塞和倾斜后的波前 RMS 波数、Strehl 比 |
| `EFL`、`BFL`、`FNO` | 有效焦距 mm、后焦距 mm、名义光圈数 |
| `TTL`、`GAP`、`EDGE` | 首面至像面总长、指定面后的轴向间距及公共通光半径处边厚，mm |

下列评价函数可直接作为 `merit` 工具的 `args`。它以全场 RMS 为目标，要求所有视场在 50 lp/mm 的两个多色方向达到 0.3。

```json
{"operands":[
  {"metric":"RMS","target":0,"scale":10},
  {"metric":"POLYT","frequency_lp_mm":50,"relation":">=","target":0.3,"hard":true},
  {"metric":"POLYS","frequency_lp_mm":50,"relation":">=","target":0.3,"hard":true}
]}
```

多变量优化和公差分析都可按处方中的视场角设置 RMS 半径上限。例如，下列 `limits` 要求所有视场均在 90 μm 以内，其中轴上收紧到 20 μm。每条谱线独立判定。全局与分视场上限同时存在时取较严值。每个角度只能设置一次，且必须存在于处方中。

```json
{
  "max_rms_um": 90,
  "field_rms": [{"field_deg": 0, "max_rms_um": 20}]
}
```

在 **蒙特卡洛公差** 中输入以下参数，可估计像面位置标准差为 0.02 mm 时，各视场 RMS 半径均不超过 90 μm 且所有采样光线到达像面的比例。

```json
{
  "deviations": [{"surface": 11, "parameter": "gap", "sigma": 0.02}],
  "limits": {"max_rms_um": 90},
  "trials": 50,
  "seed": 42
}
```

用原始双高斯处方运行上面的参数，50 次抽样全部合格。Wilson 95% 置信区间约为 92.9% 至 100%，仅凭这 50 次抽样无法断定量产合格率为 100%。

误差按独立正态分布抽样，`sigma` 与原变量同单位。每次按 8 环追迹。几何无效计为不合格，计算数据缺失单列为未确定。有未确定样本时给出合格率可能范围，全部可判定时报告合格率和 Wilson 95% 置信区间。评价函数直方图和 P5、P50、P95 只统计计算得到有效数值的试次。尚未考虑相关误差和装调补偿。

## HTTP 与 MCP

启动工作台后，在同一虚拟环境的另一个终端运行下面的 Python 代码，可直接取得三种近轴计算的结果。

```python
import httpx

with httpx.Client(base_url="http://127.0.0.1:8765/api/", timeout=120, trust_env=False) as api:
    lens = api.get("start").raise_for_status().json()["lens"]
    response = api.post("tool/compare", json={"lens": lens, "args": {}})
    for check in response.raise_for_status().json()["checks"]:
        print(check["metric"], check["values"], check["spread_mm"])
```

`GET /api/tools` 给出工具说明、参数结构和 `requires_lens`。`POST /api/tool/{name}` 接收 `args`，依赖当前处方的工具还需要 `lens`。`POST /api/agent` 接收 `task`，省略 `lens` 时从需求新建，传入 `lens` 时从该处方开始。两个 POST 接口都使用 JSON。

长任务可用同一请求体调用 `POST /api/jobs/{name}`，适用于 `optimize`、`tolerance`、`merit`、`scan`、`sensitivity`、`substitute`、`through_focus`、`engineering`、`agent`。用 `GET /api/jobs/{id}` 读取进度和结果，`DELETE /api/jobs/{id}` 请求在计算步骤之间取消。单进程队列最多容纳 8 个未完成任务，完成记录保留在内存中，容量限制 32 项，每次提交清理超过 30 分钟的结果。计算期间若编辑器或任务条件改变，返回结果只进入记录。

MCP 客户端通过标准输入输出直接启动虚拟环境中的 `opticcopilot-mcp`，也可以用该环境的 Python 执行 `-m opticcopilot.mcp_server`，无需启动网页服务。

| 工具 | MCP 参数 | 功能 |
| --- | --- | --- |
| `analyze`、`compare` | `lens`、`args` | 追迹、单色 MTF、核对近轴结果。`compare` 的 `args` 填 `{}` |
| `aberrations`、`single_ray` | `lens`、`args` | 光扇、纵向像差、场曲、畸变，或逐面实光线数据。谱线编号 `line` 从 0 开始 |
| `diffraction`、`wavefront` | `lens`、`args` | 指定 `line`、`field_deg` 获取 PSF 和 Strehl 比或波前统计量。HTTP 结果另含图像或瞳面样点 |
| `field_survey`、`footprint`、`through_focus`、`zernike` | `lens`、`args` | 相对照度与横向色差、逐面光线足迹、离焦 RMS 与 FFT MTF、OSA/ANSI 至六阶拟合 |
| `engineering` | `lens`、`args` | 按 `kind` 调用[工程计算](opticcopilot/engineering.py)，如 `poly_mtf`、`huygens`、`scatter`、`coating_angle`。图形输出在工作台与 HTTP 接口提供 |
| `zemax_library` | `args` | 按 `query` 搜索本机 ZMX 路径，使用 `offset`、`limit` 分页，返回登记键和可用 AGF 目录 |
| `zemax_sample` | `args` | 用搜索返回的完整 `key` 转换并追迹处方，返回候选、各色各场结果及未映射记录 |
| `glasses` | `args` | 按 `query` 和 `wavelengths` 查玻璃，可传入 `environment` |
| `merit`、`scan`、`sensitivity`、`substitute` | `lens`、`args` | 评价函数、单变量扫描、逐项 ±σ 灵敏度、定几何玻璃替换 |
| `optimize`、`tolerance` | `lens`、`args` | 优化候选和公差分析 |
| `ghosts` | `lens`、`args` | 按谱线计算当前镜头的二阶或四阶鬼像，`line` 从 0 开始 |
| `propose` | `args` | 以完整处方为输入，计算并返回候选 |
| `search`、`reference` | `args` | 按有效焦距查找离线处方，或计算指定的原生项目 |
| `inspect_lens` | `args` | 传入检索结果的 `record_id` 和 `configuration_id` 查看结构概要与来源。设置 `prescription: "full"` 读取记录的原生模型和材料，配置参数需单独核对 |
| `illuminate` | `args` | 计算独立照明场景的辐照度和功率收支 |

**鬼像与照明的边界**　当前镜头的鬼像计算采用裸表面、无体吸收和非偏振轴上高斯光束，束腰位于首面前 25 mm。没有额外的探测器边界，也未建模镜筒散射。照明工具用 Mitsuba 求朗伯点光源、可选圆形遮挡和同轴圆盘探测器之间的光线交点，返回解析值、抽样误差和功率收支。网页接口还返回辐照度网格，单位 W/m²。

**离线处方库**　检索结果可下载为 OS Optics 原生项目。将记录编号填入 `reference` 的 `key`，按需填写 `configuration_id`。先选 `power` 查看观测面名称，再指定 `monitor` 做 `ghosts` 或 `imaging`。部分项目需要额外材料目录或图样。工作台的 **打开处方** 仅接受上文的顺序处方格式。

## Zemax 数据与处方

在项目根目录启动服务时，默认读取同级目录中的 `../zemax-assets/Zemax OpticStudio.zip`。已有获授权的数据时，也可以在启动前设置 `OPTICCOPILOT_ZEMAX_DATA`，指向 ZIP、解压后的 `ZemaxData` 或它的父目录。数据分支采用 Git LFS，取得访问权限后可从主项目根目录单独拉取。

```bash
git lfs install
git clone --branch zemax-assets --single-branch --depth 1 https://github.com/ynw0/OpticcoPilot.git ../zemax-assets
git -C ../zemax-assets lfs pull --include="Zemax OpticStudio.zip"
```

本地服务只读取 `ZemaxData/Samples` 下的 ZMX、`Glasscat` 下的 AGF 和 `Coatings/COATING.DAT`。源码包不含这些数据。若只需玻璃目录，可单独设置 `OPTILAND_AGF_PATH`，多个目录在 Windows 用分号分隔，在 Linux 用冒号分隔。请避免不同来源含同名 AGF 文件。

1. 打开 **设计库 → Zemax 样例库**，按名称搜索，例如 `Cooke 40 degree field`。索引包含包内全部 ZMX，转换能力限于下述子集。也可在 **工程 → 导入可编辑 ZMX** 上传单个文件。对应接口为 `POST /api/zmx`，请求体是 `application/octet-stream` 文件内容。
2. 查看表面、玻璃、膜系、主波长及未映射的记录。核对表使用 Optiland 六角 8 环实光线，逐谱线、逐视场列出到达数、RMS 半径和透过强度。可下载转换记录或保留为候选，采用后进入处方编辑器。远程模型在调用样例工具后能看到样例路径、处方与结果，请确认数据允许发送到所选服务。
3. 打开 **表面与偏振 → AGF 玻璃色散** 或 **AGF 内部透射率**，选择面后为 AGF 材料的面，查看处方波长范围内的曲线和数值。单色处方只输出该波长。锁定手工优化方案时，Agent 无法通过样例工具更换工作处方。

**转换范围**　支持 mm 单配置、同轴顺序透射处方。物面、像面须为空气中的平面，场点为从零递增的 Y 向无穷远角度或有限物距物高。转换标准面、圆锥面及可表示为 A₃ 至 A₁₀ 的 EVENASPH、ODDASPHE 项，读取光阑、正间隔、系统孔径、谱线与权重。玻璃须在工程 GCAT 指定的目录中唯一匹配。导入限于 20 ℃、1 atm 且关闭环境修正的工程。转换保留当前几何值和固定半口径，按本地模型重建瞄准，使用无偏振入射和裸界面 Fresnel 损耗。求解、变量、评价函数、公差、宏和多重结构不迁移。`.zos` 及超出上述范围的工程请使用原生复算。

**材料与膜系**　AGF 折射率按 NM、CD、LD 使用 Optiland 0.7 的 1–13 号色散公式。温压修正需要 TD 系数，未计镜架和玻璃的热膨胀。内部透射率将 IT 试片数据折算到 1 mm，按波长线性插值，超出表格取最近端点。曲线按当前面后厚度的法向路径计算，排除界面损耗。勾选 **按 AGF 计算体吸收** 后，追迹将每毫米强度透射率换算为消光系数，沿光线的实际传播距离衰减。缺少有效 IT 时会报告错误。

膜层按入射侧至基底排列。读取常规 MATE 表和 COAT 层，按波长线性插值 n、k，表外保持端点值。绝对层厚由 μm 换成 nm，相对光学厚度按导入时主波长和膜材折射率换成固定物理厚度。特殊膜系、用户 DLL、渐变层与循环层暂不转换。工程中保留目录和膜材引用，换机复算时需提供相同版本的数据。

## 外部文件复算

工作台 **工程** 菜单可选择单个 `.zmx`、`.seq` 或 `.len` 文件导入 OS Optics，查看转换报告和下载原生项目。使用 **OpticStudio 文件复算** 时选择 `.zmx` 或 `.zos`，在 Windows 本机使用安装了 `.[zemax]` 的环境和有效的 ZOS-API 授权。复算使用临时副本，只传入所选文件。包含外部依赖的工程请在原目录使用下方命令。

以下命令示意如何对已有的受支持文件分别运行各引擎。输入文件需自行提供，输出路径必须尚未存在。

```bash
python -m opticcopilot.exchange lens.zmx --engine os --out os.json
python -m opticcopilot.exchange lens.zmx --engine zemax --out zemax.json
python -m opticcopilot.exchange lens.zmx --engine deeplens --out deep.json
```

OS Optics 输出项目和导入报告，遇到未知玻璃时拒绝自动替代。Zemax 需要 Windows、带 ZOS-API 授权的 OpticStudio 和 `.[zemax]` 扩展，可读取系统和表面报告，调用 FFT / 惠更斯 MTF 与 PSF、离焦 MTF、波前、Zernike、光扇、偏振光瞳、透射率和物理光学传播。DeepLens 需要 `.[deeplens]` 扩展，读取焦距、光圈数和面数。后两项尚未完成实机验证。对照结果前要核实文件转换后的材料、面型、光阑、波长、坐标和焦面。

| 原生入口 | 输入与结果 |
| --- | --- |
| 批量实光线点列图 | 顺序工程，指定归一化 Hx、Hy、从 1 开始的波长编号和瞳环数。用 `CreateNormUnpol` 追到像面，输出每条光线的归一化瞳坐标、错误码、渐晕面号和有效交点。质心与 RMS 只采用成功且无渐晕的光线，以工程长度为单位 |
| 非序列追迹 | 纯非序列工程，指定矩形探测器对象号，使用工程中的光源和分析光线数。清空副本中的探测器后追迹，可设置散射、偏振和分裂。按 `GetAllDetectorDataSafe(number, 0)` 读取非相干逐像素通量，保存原始网格、峰值和总通量。对数色阶只用于显示 |
| 局部优化、Hammer 限时优化 | 使用原生文件变量和评价函数，算法为阻尼最小二乘。Hammer 搜索时间为 1–3600 秒。结束后重新计算评价函数，只在数值降低时提供优化后的 `.zos` 副本。原生评价值的改善不能说明本地约束均已通过 |
| 全局优化 | 搜索 1–3600 秒，设置保留 10 个候选。逐一加载临时工程目录中实际生成的 GLOPT 文件，重新计算评价函数并排名。最佳方案优于输入时可下载其 `.zos` 副本。若本机版本未在该目录生成文件，界面会报告无法复算 |

接口参考 OpticStudio 19.4 中文手册的孔径、环境、材料和膜层定义，以及数据包内 PythonStandalone 06、08、15、22、24 的 ZOS-API 调用示例。未在该版本或其他 Windows 版本做实机验证。

**浏览本机 ZOS-API 分析目录** 读取本机版本的 `AnalysisIDM` 枚举。选择后通过 `New_Analysis_SettingsFirst` 创建原生分析，使用原生默认设置，提取数据序列、数据网格或文本。枚举名称不保证许可证、系统模式或数据导出能力。网页只发送所选工程文件，所依赖的玻璃库、膜系、用户文件等需在运行主机上可用。仅加载可信工程。此入口不会把本地 JSON 自动转成原生工程。

本地顺序工作台暂未覆盖通用非序列对象编辑、偏心倾斜与任意自由曲面、多重结构、全套制造图纸、双目分析、STAR 多物理场和 ZPL 宏。OS Optics 的本地处方转换限于无穷远、无高阶非球面项、忽略偏振的系统。无法表达的处方将拒绝转换。

## 开发和依赖

开发环境、模块分工和验证要求见 [agent.md](agent.md)。安装 `.[mcp,test]` 后运行 `python -m pytest -q`。测试覆盖近轴量、光线追迹、MTF、优化、公差、鬼像、照明、处方检索、HTTP、模型工具调用协议和 MCP 子进程。

| 开源项目 | 在本项目中的用途 |
| --- | --- |
| [OS Optics](https://github.com/JunLin615/os-optics) | 近轴核对、原生项目分析、鬼像 |
| [OS Optics Kit](https://github.com/JunLin615/os-optics-kit) 和 [Lens](https://github.com/JunLin615/os-optics-lens) | 可复算案例和离线处方库 |
| [Optiland](https://github.com/optiland/optiland) | 顺序追迹、光瞳和像质计算 |
| [SciPy](https://github.com/scipy/scipy) | 有界非线性最小二乘求解 |
| [Mitsuba 3](https://github.com/mitsuba-renderer/mitsuba3) | 照明场景求交 |
| [ZOSPy](https://github.com/MREYE-LUMC/ZOSPy) 和 [DeepLens](https://github.com/vccimaging/DeepLens) | 可选文件复算接口 |

依赖版本见 [pyproject.toml](pyproject.toml)。设计助手参考了 [LensDesigner](https://insait-institute.github.io/LensDesigner/) 的初始结构检索和物理计算反馈思路，未引入其模型或训练数据。第三方案例和处方由对应发行包提供，重新分发前请核对各自的许可和数据来源。
