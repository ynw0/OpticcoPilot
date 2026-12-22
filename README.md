# OpticcoPilot 光学设计工作台

在浏览器里编辑光学处方，查看子午光路、点列图和单色 FFT MTF，比较不同设计的实际计算结果。可以独立使用数值工具，也可以让接入的语言模型调用同一套工具产生候选方案。采用前保留原处方。

## 运行

建议使用 64 位 Python 3.12。下面的命令适用于 Windows PowerShell，在仓库根目录运行。

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[mcp,test]"
.\.venv\Scripts\opticcopilot.exe
~~~

Linux 下使用下面的命令。

~~~bash
python3.12 -m venv .venv
.venv/bin/python -m pip install '.[mcp,test]'
.venv/bin/opticcopilot
~~~

打开 [工作台](http://127.0.0.1:8765/) 或 [接口文档](http://127.0.0.1:8765/docs)。工作台静态资源随包安装。第一次加载数值库会花一些时间。默认只监听本机，服务没有账户认证。照明模块使用 Mitsuba 的 LLVM CPU 后端，需要可用的 LLVM 运行库。

用于离线部署时，在操作系统、架构和 Python 版本都相同的联网电脑上执行 python -m pip wheel ".[mcp,test]" -w wheelhouse。把整个 wheelhouse 目录复制到离线电脑，在新虚拟环境中执行 python -m pip install --no-index --find-links wheelhouse "opticcopilot[mcp,test]"。不会打包模型权重或商业软件。

## 处方和计算约定

默认算例由[美国专利 US4123144A 实施例 9](https://patents.google.com/patent/US4123144A/en)的曲率半径、间距和 e 线折射率构建，长度缩放至一半。入瞳直径取 25 mm，采用 0°、10°、15° 三个视场。通光半径为本项目补设的算例参数。处方没有覆盖专利的全部视场，也没有指定实际玻璃牌号。另附[双凸透镜算例](examples/singlet.json)。

| 字段 | 约定 |
|---|---|
| epd、fields、wavelengths | 入瞳直径 mm、从 0 开始递增的物方半视场角 °、真空波长 nm |
| radius、conic | 有符号曲率半径 mm，平面填 null。圆锥系数默认为 0 |
| gap | 至下一面的顶点间距 mm，最后一个面填至像面的距离 |
| n | 面后折射率。单值表示所有谱线共用，数组按波长顺序逐项指定。外部介质为 1 |
| clear、stop | 通光半径 mm，布尔值指定唯一的光阑面 |

表中面号从 1 开始。模型适用于轴对称、物在无穷远、沿正 Z 方向传播的透射系统。以 32 个径向位置检查相邻面重叠，不能替代机械装配校核。角度、材料、采样或评价条件不同的结果不应直接比较。

- **追迹与分析**使用 Optiland 的近轴光瞳瞄准和六角形瞳面采样。默认每个视场每条谱线追迹 217 条几何光线。点列图按通过像面的光线等权计算质心和 RMS 半径。光线通过比例不等于能量透过率。
- **FFT MTF**按波长、视场、子午 T 和弧矢 S 方向独立保存。取各自频率轴线性插值，范围外显示空值。当前不合成多色 MTF。
- **核对近轴结果**在同一谱线上对照独立矩阵、OS Optics 与 Optiland 的有效焦距和后焦距。不会据此宣称高阶像差或 MTF 一致。
- **联合调焦**仅改变最后一面至像面的间距。优化使用六环采样，优化前后都用十二环复核，表格中的常规分析默认用八环。比较改善程度时请使用同一档采样。
- **鬼像**将处方逐谱线转换为 OS Optics 模型。采用裸表面、无体吸收、非偏振轴上高斯束，束腰位于首面前 25 mm，接收面没有额外探测器边界。界面按反射面顺序汇总偏振分量，原始数据可导出。可选二阶、四阶反射。尚未覆盖镜筒、挡光环和任意散射路径。
- **照明与遮挡**是单独的三维场景，用 Mitsuba 求交。朗伯点光源照射圆盘，可在中间放吸光圆片。每个网格按整个像素面积计算平均辐照度，单位 W/m²。提供解析值、抽样标准误差和功率收支。
- **离线检索与案例**使用 OS Optics Lens 和 Kit。下载的是 OS Optics 原生项目，可用记录编号和配置名运行 reference 工具。工作台的“打开处方”读取本项目的顺序处方，不能将任意原生三维场景无损转换成顺序表。部分外部原生项目还需另行提供材料目录或图样。

## 参数优化与公差

在“多变量优化”中输入以下参数，可同时优化双高斯的第 1 面和像面位置。所有设置均可编辑。

~~~json
{
  "variables": [
    {"surface": 1, "parameter": "radius", "lower": 28, "upper": 32},
    {"surface": 11, "parameter": "gap", "lower": 28, "upper": 31}
  ],
  "limits": {"efl_mm": 50, "efl_tolerance_mm": 0.1, "min_ray_fraction": 1},
  "max_evaluations": 40
}
~~~

用 SciPy 的有界信赖域最小二乘优化各视场和各波长的几何 RMS，附加焦距残差与约束超限惩罚。可按需加入 max_rms_um，或同时设置 min_mtf 与 frequency_lp_mm。求解器收敛和满足指定要求分开报告。末点不合格时复核搜索中的可行方案，必要时沿参数变化方向回退。没有合格的改善方案时保留原处方。max_evaluations 对应求解器的 max_nfev，实际评估数还包含数值求导。不会自动覆盖原处方。

公差工具按指定随机种子和各变量独立正态误差进行抽样。偏差单位与原变量一致。几何无效计为不合格，计算结果缺失则单列未确定。若有未确定样本，报告可能范围。样本完全判定后报告联合合格率和 Wilson 95% 置信区间。尚未实现装调补偿器和相关误差分布。

## 本地模型和外部工具

启动前给进程设置环境变量，模型名与地址应当对应实际部署的 OpenAI 兼容服务。

~~~powershell
$env:OPTIC_LLM_URL = "http://127.0.0.1:8000/v1"
$env:OPTIC_MODEL = "部署时指定的模型名"
.\.venv\Scripts\opticcopilot.exe
~~~

需要密钥时设置 OPTIC_API_KEY。模型须支持工具调用。任务内容、当前处方和工具反馈会发往该端点。每轮任务独立，模型在工作副本上计算，结果由工程师决定是否采用。推荐用“比较各视场的像质，尝试联合调焦并说明变化”核查本机模型的工具调用能力。无模型服务时仍可使用全部独立数值工具。

外部客户端使用 stdio 启动 opticcopilot-mcp 或 python -m opticcopilot.mcp_server。通过工具清单查看参数。analyze、compare、optimize、tolerance、ghosts 接收 lens 和 args。propose、illuminate、search、reference 只需 args。REST 接口可查询 /api/tools。AI 设计策略借鉴 [LensDesigner](https://insait-institute.github.io/LensDesigner/) 的起点检索和物理反馈思路，未引入其训练数据或模型。

## 专用软件复算

以下命令在另装对应软件或可选依赖的环境中运行。给每次计算指定新的输出路径。

~~~bash
python -m opticcopilot.exchange lens.zmx --engine os --out os.json
python -m opticcopilot.exchange lens.zmx --engine zemax --out zemax.json
python -m opticcopilot.exchange lens.zmx --engine deeplens --out deep.json
~~~

OS Optics 读取时拒绝自动替代未知玻璃。Zemax 需安装 .[zemax] 和带 ZOS-API 授权的 Windows OpticStudio，使用独立实例读取系统报告与 FFT MTF。DeepLens 需在 Python 3.12 环境安装 .[deeplens]，读取其支持的文件并返回焦距、光圈数和面数。两个可选接口尚未完成实机验证，当前没有覆盖全部 ZOS-API。核对同一文件时仍需逐项确认材料、波长、面型、口径、坐标和焦面。

## 复现与依赖

用 python -m pytest -q 运行数值及接口测试，安装 mcp 扩展后同时测试 MCP 子进程。模型协议测试模拟模型的 HTTP 响应，工具内部调用真实计算程序。

| 组件 | 使用范围 |
|---|---|
| [OS Optics](https://github.com/JunLin615/os-optics) 0.18.0 | 处方模型、近轴矩阵、原生分析、鬼像路径 |
| [OS Optics Kit](https://github.com/JunLin615/os-optics-kit) 0.9.0 和 [Lens](https://github.com/JunLin615/os-optics-lens) 0.3.0 | 可复算案例、离线处方库 |
| [Optiland](https://github.com/optiland/optiland) 0.7.0 | 顺序追迹、光瞳与像质计算 |
| [Mitsuba](https://github.com/mitsuba-renderer/mitsuba3) 3.9.1 | 探测器与遮挡物求交 |
| [ZOSPy](https://github.com/MREYE-LUMC/ZOSPy) 2.2.0、[DeepLens](https://github.com/vccimaging/DeepLens) 2.5.6 | 可选文件复算接口 |

依赖通过包管理器安装，案例和处方由对应的发行包提供。重新分发前须核对各项目的许可、数据来源和第三方声明。
