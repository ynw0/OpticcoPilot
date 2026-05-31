# OpticCopilot 工作计划 — 本机闭环验证 + 高层功能补齐

> **本文件是给执行 AI 的工作指令。** 请严格按"铁律 → 波次 → 任务 → 验收"执行。
> 每个任务都给出了**目标、涉及文件、做法、验收命令**。未通过验收命令前,不得标记任务完成。

---

## 0. 背景与目标

**项目**：OpticCopilot —— AI 驱动的光学设计 copilot，全程通过 ZOS-API 操作 ANSYS Zemax OpticStudio 2024 R2 (v242)。

**部署形态（本计划唯一目标形态）**：
- **单机 Windows**：Zemax OpticStudio 与 OpticCopilot 跑在**同一台 Windows** 上。
- **不需要**远程访问、Docker、Windows Worker、MCP SSE 跨机路由。一律走**本机直连 ZOS-API**。
- 交互主界面：**本地 Web UI**（`localhost` 上的 FastAPI + Jinja2/htmx/Alpine/Chart.js）。
- **保留本机 MCP**：`api/mcp_server.py` 的 **stdio MCP** 能力保留，供 Cursor/VSCode 等 AI 编辑器在**本机**调用 OpticCopilot 工具；仅移除其 SSE/跨机远程部分。

**执行环境说明（重要）**：
- 执行此计划的 AI **直接在 Windows 本机操作**（非沙盒 Linux、非远程挂载）。
- 因此所有"编译/单测/集成测试/启动"命令均在本机 Windows 直接运行，结果即为真实结果。
- 凡涉及 Zemax 的步骤，本机已装 OpticStudio v242 + License，可直接连真机验证。

**总目标**：达成 `TODO.md` 定义的系统设计目标 —— 输入自然语言，系统自动完成
设计→优化→分析→存盘→报告的真实闭环，并补齐四大 AI 能力（NL 设计 / AI 优化 / AI 分析 / 知识问答）。

**当前已验证基线（不要推翻，只在其上推进）**：
- ZOS-API 真实接入，无伪造数据；Zemax 不可用时 fail-fast（`DESIGN HALTED`）。
- MTF/Spot 已适配 v242 真实解析；Local/Hammer 已统一 `ToolResult[OptimizationResult]`；
  Planner fallback 已带 `execution_mode`+`warnings`，pipeline 遇降级会 halt。
- 最近一次真机集成：**63 passed / ~319s**。
- 源码完整可编译（此前怀疑的 NUL 损坏是挂载假象，已排除）。

---

## 1. 绝对铁律（违反即判任务失败）

1. **只走 ZOS-API**：禁止 GUI 点击、OCR、键鼠自动化、伪造 API 调用、伪造分析/优化结果。
2. **不许假成功**：禁止 `success=True` 配空数据；Zemax 不可用必须 fail-fast 并给结构化错误。
3. **最小改动**：修 bug / 删远程代码时不顺手重构相邻逻辑；一次只做一件事。
4. **删除前先验证引用**：删任何模块前先 grep 全仓引用，连带清理 import，确保 `compileall` 仍过。
5. **每个任务自带验收命令**：所有验收在**本机 Windows** 执行；先跑源码编译/收集/schema 等非光学验证，再跑真机 ZOS-API 集成验收。
6. **改完即回归**：每个波次结束跑一次源码编译 + 真机集成相关测试。单元测试只允许验证纯解析、schema、错误处理等非光学数值逻辑；禁止用 mock/fake 光学数据替代 Zemax 设计、分析、优化结果。
7. **fallback 必须显式暂停或确认**：任何 AI 降级为规则/硬编码、任何 ZOS-API 功能不可用、任何关键参数缺失，都必须在 API/UI/报告中显式报出，并进入用户确认/修正流程。禁止把 fallback 当作正常成功继续运行。
8. **ZOS-API 全接口可达**：系统必须提供通用真实 ZOS-API bridge，使 v242 反射到的所有 public interface/enum/class/method/property 都可被系统发现、描述和调用；常用光学任务再逐步封装为高层语义工具。

---

## 2. 执行顺序总览

```
波次 A：清理地基 + ZOS-API 全接口 bridge（单机直连） —— 阻塞后续，必须先做
波次 B：打通 MVP 验收闭环（Cooke Triplet 全自动）   —— 系统设计目标的核心证明
波次 C：补齐分析能力（Seidel/场曲/主导像差）       —— 四大能力之 AI 分析
波次 D：补齐其余三大 AI 能力 + 本地 Web UI 打磨
波次 E：集成测试体系 + 本机 CI + 文档收口
```

各波次内部任务可并行；波次之间原则上串行（A→B→C→D→E）。

---

## 3. 波次 A — 清理地基：移除远程/Docker/Worker，单机直连

> 目标：代码库只保留"本机直连 ZOS-API"一条路径，删尽远程访问技术债。
> 决策依据：项目 `docs/ZOSAPI_USAGE_MATRIX.md` 已声明 "Docker/Windows-worker routing is removed"，本波次让代码与该声明一致。

### A0. 建立 ZOS-API 全接口 bridge 与覆盖矩阵
- **涉及文件**：
  - `src/opticcopilot/zemax/zosapi_bridge.py`
  - `src/opticcopilot/tools/zosapi.py`
  - `src/opticcopilot/tools/schemas.py`
  - `src/opticcopilot/tools/registry.py`
  - `src/opticcopilot/tools/tool_router.py`
  - `src/opticcopilot/api/server.py`
  - `docs/ZOSAPI_FULL_INTERFACE_COVERAGE.md`
- **做法**：
  1. 通过本机 v242 `ZOSAPI.dll` / `ZOSAPI_Interfaces.dll` 反射真实 public API surface，生成接口/枚举/类/命名空间统计。
  2. 在系统工具层注册通用真实 bridge：`zosapi_inventory`、`zosapi_type`、`zosapi_get`、`zosapi_set`、`zosapi_call`。
  3. 在 HTTP 层提供同名能力：`POST /api/zosapi/inventory`、`/type`、`/get`、`/set`、`/call`。
  4. 所有读写调用必须通过真实 ZOS-API 对象图；异常必须结构化报错，禁止空成功。
- **验收（Windows+Zemax）**：
  - `python -m compileall -f src`
  - `POST /api/zosapi/inventory` 能列出真实 v242 命名空间和类型计数。
  - 连接 Zemax 后，`/api/zosapi/get` 能读 `["lde","NumberOfSurfaces"]`。
  - `/api/zosapi/call` 能调用 `["lde"] + GetSurfaceAt(0)`。
  - `/api/zosapi/set` 能写 `["system_data","TitleNotes","Title"]` 并读回。
  - `docs/ZOSAPI_FULL_INTERFACE_COVERAGE.md` 写明反射统计、bridge roots、已封装高层功能、待封装高层功能。

### A1. 删除 Worker / 远程客户端模块（**保留本机 MCP**）
- **涉及文件（删除）**：
  - `src/opticcopilot/worker/`（整个目录，含 `zemax_worker.py`）
  - `src/opticcopilot/core/worker_client.py`
  - `src/opticcopilot/core/mcp_client.py`（远程 MCP **客户端**——本机直连用不到，删）
  - `src/opticcopilot/core/request_queue.py`（若仅服务于远程队列，确认后删）
- **涉及文件（保留并改造，不删）**：
  - `src/opticcopilot/api/mcp_server.py` —— **保留 stdio MCP 服务**，供本机 AI 编辑器调用。
    仅移除其中 SSE / 跨机远程相关代码路径，使其只通过 **stdio + 本地 ToolRegistry 直连 ZOS-API**。
- **做法**：先 `grep -rn "worker_client\|mcp_client\|request_queue\|zemax_worker" src tests` 列出所有引用点，逐一移除 import 与调用，再删上述文件。`mcp_server.py` 只做"去 SSE/远程"的减法，保留其工具暴露能力。
- **验收**：
  - `python -m compileall src` 通过
  - `python -c "import opticcopilot"` 无 ImportError
  - `grep -rn "worker_client\|zemax_worker\|mcp_client" src` 无结果
  - `python -c "from opticcopilot.api import mcp_server; print('MCP OK')"` 仍可导入（MCP 保留）
  - `mcp_server.py` 内无 SSE/远程路由残留：`grep -n "sse\|SSE\|host.docker\|worker" src/opticcopilot/api/mcp_server.py` 无结果

### A2. ToolRouter 去远程分支，改为纯本地注册表
- **涉及文件**：`src/opticcopilot/tools/tool_router.py`
- **做法**：移除 `is_remote` / remote 路由分支、MCP fallback；`execute()` 只走本地 `ToolRegistry`。
  保留 `ToolResult` 结构化返回与 `ToolNotFoundError`。
- **验收**：
  - `python -c "from opticcopilot.tools.tool_router import ToolRouter; print('OK')"`
  - `pytest tests/unit/test_tool_router.py -q` 通过（如测试断言了 remote 行为，同步更新测试为本地语义）

### A3. 删除 Docker / 部署脚本 / 远程配置
- **涉及文件（删除）**：`Dockerfile`、`docker-compose.yml`、`.dockerignore`、
  `scripts/install_worker_service.ps1`、`scripts/start_worker.bat`
- **同步**：`README.md`、`docs/` 内 Docker/Worker 部署段落改写为"单机 Windows 安装运行"；
  删 `docs/phase5_deployment_guide.md` 中远程拓扑（或整篇标注 deprecated）。
- **验收**：仓库根无 `Dockerfile`/`docker-compose.yml`；`grep -rn "host.docker.internal" src docs` 无结果。

### A4. 配置项瘦身
- **涉及文件**：`src/opticcopilot/config/settings.py`、`.env`、`.env.example`
- **做法**：移除 Worker URL、远程端口、SSE 相关配置项；确认 LLM 与 Zemax 本地配置完整。
  顺手清理仓库根的 pip 垃圾文件（`=1.50.0`、`=3.0.0`、`dy`、`.env.tmp` 等空/错命名文件）。
- **验收**：`python -c "from opticcopilot.config.settings import Settings; Settings()"` 无报错。

> **A 注（MCP，已定）**：本机 stdio MCP **保留**——`api/mcp_server.py` 不删，仅去掉 SSE/跨机远程部分，
> 使其通过 stdio + 本地 ToolRegistry 直连 ZOS-API，供 Cursor/VSCode 等 AI 编辑器在本机调用。
> 即：删的是"远程 Worker / 远程 MCP 客户端 / Docker"，留的是"本机 MCP 服务 + 本地 Web UI"。

---

## 4. 波次 B — 打通 MVP 验收闭环（系统设计目标的核心证明）

> 目标：实现 `TODO.md` §26 验收测试 —— 输入"Design a 50mm F4 Cooke Triplet"，
> 系统自动 **创建→优化→分析→存 .zmx→生成报告**，全部真实 ZOS-API，端到端无人工干预。

### B1. 端到端贯通 ChiefDesigner / pipeline
- **涉及文件**：`agents/chief_designer.py`、`core/pipeline.py`、`core/design_loop.py`、`core/optimization_loop.py`
- **做法**：以 50mm F4 Cooke Triplet 为基准用例，逐 stage 跑通：
  NL 解析 → 选型 → 建系统 → 插面/玻璃/光阑 → 建 merit → 优化 → 分析 → 存盘 → 报告。
  修复 stage 间数据传递断点（重点核对 `_zemax_design_loop` 的 targets 闭环、merit 在二次优化后是否被清空导致 `Algorithm` NoneType）。
- **验收（Windows+Zemax）**：
  - 新增 `tests/integration/test_mvp_cooke_triplet.py`：跑完整闭环，断言
    ① 生成的 `.zmx` 文件存在且可重新加载；
    ② 优化后 merit < 优化前（真实下降）；
    ③ 报告文件生成且含非空 MTF/Spot 数值。
  - `pytest tests/integration/test_mvp_cooke_triplet.py -q -m integration` 通过。

### B2. 修复 OptimizationLoop 二次迭代 merit 清空问题
- **涉及文件**：`core/optimization_loop.py`、`zemax/merit.py`、`zemax/optimizer.py`
- **背景**：验证记录显示 Iteration 2 报 `NoneType has no attribute 'Algorithm'`，疑似首次优化后 merit function 被清。
- **做法**：定位 merit 生命周期，确保每轮优化前 merit 存在且变量正确设置；不存在则重建。
- **验收**：MVP 用例连续跑 ≥3 轮迭代不抛 `Algorithm` 异常；`history` 中每轮都有真实 merit 值。

### B3. 收尾 Planner 在本地小模型下的稳健性（不得静默 fallback）
- **涉及文件**：`agents/planner.py`、`core/pipeline.py`
- **背景**：本地 gemma 类小模型可能返回空 tool_calls。这个场景不能伪装成正常 AI 规划。
- **做法**：Planner 若发生空 tool_calls / LLM 异常 / 不可解析输出，必须返回 `execution_mode` + `warnings`，pipeline 必须 halt 并要求用户确认系统建议的计划或重新输入。用户确认后才可继续 MVP 闭环；确认记录必须进入 trace/report。
- **验收**：`use_llm=True` 但 LLM 返回空时，系统返回 `halted=True` 或 `clarification_required=True`，包含可读 warning 和建议计划；未经确认不得创建 Zemax 系统、不得优化、不得报告成功。另设一个“用户确认建议计划后继续”的集成测试，验证确认后才进入真实 ZOS-API 闭环。

### B4. 根治 9e9 / nan 饱和 merit —— 保证喂给 wizard 的结构光线可追
- **涉及文件**：`zemax/merit.py`（`build_default_image_quality_merit`）、`agents/chief_designer.py`（`_zemax_design_loop`）、`zemax/analysis.py`、`core/optimization_loop.py`
- **背景（已核查根因）**：`9e9`（`_is_bad_numeric` 阈值 `abs(value) >= 9.0e8`，merit.py:596）不是 bug，而是 Zemax 对“当前 operand 算不出有意义值”的饱和占位。真正病因是 **wizard 之前的初始结构不能成像 / 存在光线追迹失败（ray failure）** —— spot 类 operand 对单条光线 miss 极敏感，立刻饱和成 9e9/nan。现在系统正确地报错，但目标是让它**不再触发**，即治根。
- **做法（按性价比）**：
  1. **建 merit 前加“光线可追性”门控**：在 `wizard.Apply()` 之前，跑一次全视场×全波长的真实光线追迹探针（REAY/TRAR 或临时 MFE 操作数）。若初始结构就有 ray failure，**此刻**就 fail 并报“初始结构无法成像，需要更合理的起点”，把错误提前到根因处，而不是等 wizard 之后看到 9e9。
  2. **用合理初始结构替代硬编码猜测**：`_zemax_design_loop` 里 Cooke/doublet 的 `curvature_radius=...` 是硬编码猜测（chief_designer.py:443+）。改为**优先从案例库加载真实 `.zmx` 起点**（`data/lens_cases/cooke_triplet/system.zmx` 等已验证可成像），`LoadFile` 后按目标 EFL 缩放；案例缺失时再退化为“先只用 EFFL + 边界约束做一轮轻量优化把结构拉到可成像，再叠加 wizard 像质 merit”。
  3. **QuickFocus 后校验像面有效性**：QuickFocus（centroid）后用 paraxial EFL 核对实际焦距；若与目标差一个数量级，判定结构未成像并提前 fail，不进入 wizard。
  4. **优化循环内 9e9 自恢复**：把现有 `_write_mfe_diagnostic` 诊断接进优化每一轮；某轮后 merit 跳到 9e9/nan 时，回退到上一轮 `best_snapshot_path` 最优快照，而非整体失败。
- **铁律对齐**：以上任何一步失败都必须 fail-fast 或显式 halt，**禁止**为了“拿到一个数”而放宽 `_is_bad_numeric` 阈值、删非 BLNK 行、或返回占位 merit 冒充成功。
- **验收（Windows+Zemax）**：
  - 用案例库 Cooke 起点跑 50mm F4 MVP：wizard 生成数百 operand 后，`CalculateMeritFunction()` 返回**有限且 < 9e8** 的真实值（非 9e9/nan）。
  - 故意喂一个不可成像的初始结构：系统在**建 merit 前**就 fail 并指明“初始结构无法成像”，而不是事后报 9e9。
  - 优化跑完：后验 MTF 非空、RMS spot 在物理量级（非毫米级爆表），merit 真实下降。
  - 新增 `tests/integration/test_merit_no_saturation.py` 覆盖以上三条。

### B5. 清理红线措辞与技术债（与“绝不假成功/假数据/静默回退”一致）
- **涉及文件**：`agents/chief_designer.py`、`zemax/thermal.py`
- **背景（已核查）**：核心闭环已守住红线，但有三处字面/技术债与红线冲突，需消除以免误导接手 AI。
- **做法**：
  1. **删除过时 docstring**：`chief_designer.py:355` “Falls back to simulation when Zemax is unavailable” —— 实际代码 Zemax 不可用时是 raise/halt，无模拟回退。删掉这句误导性描述。
  2. **热分析硬编码玻璃改为显式降级**：`thermal.py` 的 `_hardcoded_athermal_glasses()`（106/117 行）在 v242 取不到 `GlassCatalogs` 时返回硬编码玻璃表 —— 属“假数据”。改为：要么 fail-fast，要么在返回值上显式标 `degraded=True` + warning，禁止当作真实结果静默返回。
  3. **移除 legacy 状态机**：确认 `_run_design_loop_state_machine`（chief_designer.py:601）确实无任何调用方后删除，防止日后被重新接回冒充成功。
- **验收**：
  - `grep -rn "Falls back to simulation\|simulat" src/opticcopilot` 在核心设计/分析路径无残留（`zemax/__init__.py` 的“no simulation”声明可保留）。
  - 热分析降级路径返回值带显式 `degraded` 标记，单测覆盖“取不到 GlassCatalogs 时不冒充真实结果”。
  - `grep -rn "_run_design_loop_state_machine" src/opticcopilot` 仅剩定义被删后的 0 命中（或确有调用方则保留并去掉本项）。

### B6. 智能初始结构选择与多来源加载（替代硬编码起点的根治方案）
- **目标**：让 AI 根据当前需求**自动判断该用什么初始结构并加载真实 `.zmx`**；支持三类来源（内置案例库 / Zemax 自带样本 / 用户指定文件）；支持**后期持续追加** `.zmx` 模板案例而无需改代码。这是 B4“用合理初始结构替代硬编码猜测”的完整实现。
- **涉及文件**：
  - `src/opticcopilot/knowledge/lens_cases.py`（已有 `list_lens_cases`/`load_lens_case`，扩展为带选型评分）
  - `src/opticcopilot/zemax/env_detection.py`（`samples_dir` 定位，需补用户文档目录）
  - `src/opticcopilot/agents/lens_architect.py`（已有 `_reason_lens_form`，输出对接初始结构选择）
  - `src/opticcopilot/agents/chief_designer.py`（`_zemax_design_loop` 改为加载选中的 `.zmx` 而非硬编码）
  - 新增 `src/opticcopilot/knowledge/starting_point.py`（初始结构选择器，统一入口）
- **现有地基（已核查，复用而非重造）**：
  - 案例库 8 个：`data/lens_cases/{cooke_triplet,double_gauss,fisheye,microscope,mobile_camera,relay,telephoto,wide_angle}/`，每个含真实 `system.zmx` + `case.json`（有 `type/focal_length/f_number/fov/elements/description`）。
  - `lens_architect._reason_lens_form()` 已能按 EFL/FOV 推断 cooke/telephoto/inverted_telephoto/double_gauss 等。
  - `zemax_learner.py` 已能 `rglob("*.zmx"/"*.zos")` 批量扫描 Zemax 样本目录。
  - `env_detection.py:60` 已定位 `ZemaxData\Samples`。
- **做法**：
  1. **补全样本目录定位**：`env_detection` 除 `ZemaxData\Samples` 外，**新增用户文档目录** `Documents\Zemax\Samples`（以及 `%USERPROFILE%\Documents\Zemax\Samples`）。两个来源都登记进可选起点池。
  2. **建初始结构选择器** `starting_point.py`：输入解析后的 `DesignRequirements`（efl/f#/fov/lens_type），输出**排序后的候选 `.zmx` 路径 + 选择理由**。评分依据：先按 `lens_architect` 选出的 lens_form 匹配 `case.json["type"]`，再按 efl/fno/fov 数值接近度打分。来源优先级：**用户指定 > 内置案例库 > Zemax 样本**。
  3. **三类来源统一入口**：
     - 用户指定：`DesignRequirements` 增加可选 `starting_point_path` 字段；给定即直接用（仍要过 B4 的“光线可追性门控”）。
     - 内置案例库：`load_lens_case()` 返回的 `system.zmx`。
     - Zemax 样本：从 `samples_dir` 扫描结果中按文件名/`case` 元数据匹配。
  4. **chief_designer 改造**：`_zemax_design_loop` 删除硬编码 prescription，改为调 `starting_point.select()` 拿到 `.zmx` → `conn.open_system()` 加载 → 按目标 EFL 缩放 → 再进 wizard merit。选不到合适起点时 **halt 并请用户指定**，不退回硬编码。
  5. **可扩展（后期追加案例）**：定义“放一个新案例”的约定——在 `data/lens_cases/<name>/` 放 `system.zmx` + `case.json`（写明 type/efl/fno/fov/description），系统**启动时自动发现**，无需改代码。在 `docs/` 写一页“如何新增初始结构模板”。可选：提供 `opticcopilot add-case <name> --zmx <path> --type ...` CLI 便捷登记。
- **铁律对齐**：加载的必须是**真实 `.zmx`**并经 ZOS-API 真正打开；选不到/打不开/光线追不通一律 fail 或 halt，禁止悄悄退回硬编码猜测结构冒充成功。
- **验收（Windows+Zemax）**：
  - 输入“50mm F4 Cooke Triplet”：选择器返回案例库 `cooke_triplet/system.zmx` 为首选并给出评分理由；加载成功且光线可追。
  - 输入“200mm F5.6 窄视场”：选择器优先选 telephoto 类起点（案例库或 Zemax 样本），而非 cooke。
  - 用户指定 `starting_point_path=<某.zmx>`：系统加载该文件作为起点（覆盖自动选择）。
  - 新增一个案例目录（含 `system.zmx`+`case.json`）后**重启即被发现**并可被选中，全程未改 Python 代码。
  - 选不到合适起点时返回 halt + “请指定初始结构”，无硬编码兜底。
  - 新增 `tests/integration/test_starting_point_selection.py` 覆盖以上分支。

### B7. 孔径类型按共轭关系正确选择 + 修 create_lens_system 单位 bug
- **目标**：根据系统是无限共轭还是有限共轭，自动选用正确的 Zemax 孔径类型；并修掉一个会静默设错孔径的真 bug。
- **涉及文件**：
  - `src/opticcopilot/tools/lens_ops.py`（`create_lens_system`，102-106 行的单位混淆 bug）
  - `src/opticcopilot/zemax/aperture.py`（补 `ParaxialWorkingFNum` / `ObjectSpaceNA` 便捷封装）
  - `src/opticcopilot/zemax/enums.py`（确认 `ApertureType` 6 类齐全 + 映射）
  - `src/opticcopilot/zemax/system.py`（`set_aperture` 枚举映射，215 行附近）
  - `src/opticcopilot/agents/chief_designer.py`（按共轭关系选孔径，与 B6 选型联动）
- **现状（已核查）**：
  - 无限共轭主线**用对了**：`set_f_number` 正确映射到真实枚举 `ImageSpaceFNum`（system.py:215）；chief_designer 设计相机镜头时用 `EPD = EFL / F#` + `set_entrance_pupil_diameter` 给 wizard 稳定入瞳（405-417 行），注释明确 ImageSpaceFNumber 会让 wizard 失败 —— 这是正确的专业做法，**保留勿动**。
  - **真 bug**：`lens_ops.create_lens_system` 默认 `ApertureType=EntrancePupilDiameter` 但默认值取 `inp.f_number`（102-106 行）→ 把 F/4 当成"入瞳 4mm"设进去，量纲错且不报错（静默错误，违反红线）。
  - **缺口**：有限共轭场景（案例库含 `microscope`、`relay`）应使用 `ObjectSpaceNA` 或 `ParaxialWorkingFNum`，但系统只会用 F#/EPD；给显微物镜设像方 F# 在物理上是错的。`ParaxialWorkingFNum` / `ObjectConeAngle` 两种类型无高层封装（A0 bridge 可手调，但 NL 设计路径用不到）。
- **做法**：
  1. **修单位 bug**：`create_lens_system` 不再用 `f_number` 兜底 EPD 值。要求调用方显式给 `{aperture: {type, value}}`；缺失时按设计意图选默认（无限共轭→由 EFL/F# 推 EPD，有限共轭→NA），并校验量纲合理性（如 EPD 必须 > 0 且远大于典型 F# 数值范围时给 warning）。
  2. **补便捷封装**：在 `aperture.py` 增加 `set_object_space_na(system, na)` 和 `set_paraxial_working_fnumber(system, fno)`，复用 `set_aperture` + 正确枚举映射；在 `system.py` 映射表补 `ObjectConeAngle`，确保 6 类全可达。
  3. **按共轭关系选孔径（与 B6 联动）**：初始结构选定后，依据案例/需求判断共轭关系——有限共轭（显微、中继、物距有限）→ ObjectSpaceNA / ParaxialWorkingFNum；无限共轭（相机、望远）→ EPD（优化阶段）。判断依据写入 `case.json`（新增可选字段如 `"conjugate": "finite"|"infinite"`），无字段时按 lens_form 推断。
  4. **铁律对齐**：孔径类型选错或量纲不合理必须 fail/warn，禁止静默设错值后继续。
- **验收（Windows+Zemax）**：
  - `create_lens_system` 不再把 F# 当 EPD：给 `f_number=4` 不会产生 4mm 入瞳；显式 `{aperture:{type:"EntrancePupilDiameter", value:12.5}}` 才设 12.5mm。
  - 设计 50mm F4 相机镜头：优化阶段孔径为 EPD（=12.5mm），光线可追、wizard merit 有限。
  - 加载 microscope 有限共轭案例：系统使用 ObjectSpaceNA / ParaxialWorkingFNum，而非像方 F#。
  - 6 种 `ApertureType` 经 `set_aperture` 均能映射到真实 ZOS-API 枚举不报错。
  - 新增 `tests/unit/test_aperture_types.py`（枚举映射/量纲校验，可不连 Zemax）+ `tests/integration/test_aperture_conjugate.py`（真机验证有限/无限共轭各用对孔径）。

---

## 5. 波次 C — 补齐 AI 分析能力（TODO §2.3）

> 缺口（已核查）：`zemax/analysis.py` 现仅有 `run_mtf / run_ray_fan / run_spot_diagram / run_paraxial_analysis`。
> **缺 Seidel 像差、场曲专项、主导像差识别**。代码内其余 `seidel/aberration` 命中均为字符串引用，非真实实现。

### C1. 实现 Seidel 像差分析（真实 ZOS-API）
- **涉及文件**：`zemax/analysis.py`（新增 `run_seidel_analysis`）、`zemax/parsers.py`、`core/types.py`（新增结果类型）
- **做法**：通过 ZOS-API Seidel/像差分析（`AnalysisIDM` 对应项）取 7 项 Seidel 系数（球差/彗差/像散/场曲/畸变 + 轴向/横向色差）。
  适配 v242 结果对象（参照 MTF 已用的 `GetDataSeries`/`DataGrids` 模式）。
- **验收（Windows）**：对 Cooke Triplet 返回 7 项非空真实数值；新增 schema/错误处理单测可以不连 Zemax，但不得伪造光学分析结果；真机集成测试必须通过。

### C2. 实现场曲 / 畸变专项分析
- **涉及文件**：`zemax/analysis.py`（`run_field_curvature`）、`reports/charts.py`（已有场曲图，接真实数据）
- **做法**：取 field curvature & distortion 曲线真实数据，喂给已有的 matplotlib 场曲图。
- **验收**：报告中场曲图由真实数据绘制（非占位）；集成测试断言数据非空。

### C3. 主导像差识别（"为什么边缘 MTF 低"）
- **涉及文件**：`agents/analysis.py`、`agents/explainer.py`
- **做法**：综合 MTF/Spot/Seidel/场曲，AI 识别主导像差并产出工程化解释（TODO §2.3 示例）。LLM 不可用或降级时必须显式 warning/暂停确认；可提供规则解释草案，但不得标为正常 AI 分析结果。
- **验收**：输入"Why is edge MTF low?"，系统跑齐真实分析并输出含具体像差名+数值的解释；
  新增 `tests/integration/test_analysis_explain.py` 通过。

---

## 6. 波次 D — 补齐其余三大能力 + 本地 Web UI 打磨

### D1. AI 优化能力闭环（TODO §2.2）
- **涉及文件**：`agents/optimization.py`、`core/optimization_loop.py`、`zemax/merit_intelligence.py`
- **做法**：支持"Improve edge MTF / Reduce distortion / Reduce CRA / Reduce field curvature"四类意图：
  分析现状→定位成因→改 merit→调策略→优化→对比 before/after。
- **验收**：四类意图各有集成测试，断言目标指标 after 优于 before。

### D2. AI 知识问答（TODO §2.4，RAG）
- **涉及文件**：`agents/knowledge.py`、`knowledge/`（ChromaDB 向量库）
- **做法**：确保本机 ChromaDB 向量库可检索光学设计规则 + 相似 Zemax 案例并总结。
- **验收**：输入"How to reduce CRA in wide-angle lenses?"返回含知识库命中来源的总结；若没有可检索来源必须明确提示知识库缺口，不能编造引用。测试只验证真实知识库检索/错误处理，不使用假来源。

### D3. NL 设计能力完善（TODO §2.1）
- **涉及文件**：`core/requirements.py`、`agents/lens_architect.py`
- **做法**：解析完整规格（焦距/F数/FOV/CRA/传感器尺寸），自动选型并建系统。覆盖 TODO §2.1 示例（8mm F2.0 120°FOV）。
- **验收**：该示例能跑完闭环并产出合理初始结构。

### D4. 本地 Web UI 打磨（主交互界面）
- **涉及文件**：`api/server.py`、`api/routes/*.py`、`web/templates/*.html`、`web/static/*`
- **现状（已核查）**：FastAPI 已有 30+ 路由 + 7 个页面（index/design/chat/viewer/projects/report）。属打磨非新建。
- **做法**：
  - `opticcopilot serve` 一键启动，浏览器开 `localhost:8000` 即用；
  - chat 页跑通 NL→闭环（SSE 流式展示各 stage 进度）；
  - viewer 页用 Chart.js 展示真实 MTF/Spot/场曲；
  - 移除/隐藏任何远程/Worker 相关 UI 残留；
  - halt（需用户确认）场景在 UI 上明确提示，而非静默。
- **验收**：本机启动后，在浏览器完成一次"输入规格→看到设计/优化/分析/报告"全流程；关键页面无 JS 报错。

---

## 7. 波次 E — 集成测试体系 + 本机 CI + 文档收口

### E1. 整理集成测试套件
- **涉及文件**：`tests/integration/`、`tests/conftest.py`、`pyproject.toml`（pytest markers）
- **做法**：把波次 B/C/D 新增的真机测试归入 `-m integration`；确保无 Zemax 时整体 skip 而非 fail。
- **验收**：`pytest tests/integration -q -m integration`（Windows+Zemax）全绿；纯环境下全 skip。

### E2. 本机 Windows CI（自托管）
- **涉及文件**：新增 `.github/workflows/local-windows.yml` 或本地 `scripts/run_ci.ps1`
- **目的**：把"靠人记得手动验"变成"自动回归"。在装有 Zemax 的本机 Windows 上，按提交或定时触发跑：
  `compileall` → 非光学单元/schema 测试 → `pytest tests/integration -m integration`。
- **做法**：因 Zemax+License 只在本机，用**自托管 Windows runner** 或一个 `run_ci.ps1` 定时任务即可，**不上云**。
- **验收**：脚本一键跑完三段并产出通过/失败汇总；可挂进 Windows 计划任务。

### E3. 文档与最终验收
- **涉及文件**：`README.md`、`docs/`、新增 `docs/SINGLE_MACHINE_SETUP.md`
- **做法**：重写为单机 Windows 视角的安装/启动/使用；删除所有远程/Docker 残留描述。
- **最终验收清单（Definition of Done）**：
  - [ ] `python -m compileall src` 通过
  - [ ] 非光学单元/schema/错误处理测试全绿，且不使用 fake 光学数据替代 Zemax
  - [ ] `pytest tests/integration -q -m integration`（Windows+Zemax）全绿
  - [ ] MVP：`"Design a 50mm F4 Cooke Triplet"` 一句话跑完真实闭环并出报告
  - [ ] 四大 AI 能力（NL 设计/优化/分析/知识）各有 ≥1 个通过的集成测试
  - [ ] `opticcopilot serve` → 浏览器本机走通全流程
  - [ ] 仓库无 Docker/Worker/远程代码残留，无 pip 垃圾文件
  - [ ] 本机 CI 脚本可一键回归

---

## 8. 风险与注意事项（给执行 AI）

1. **缓存陷阱**：你直接在 Windows 本机操作，源码读取是可靠的，不会遇到挂载零填充问题。但仍需注意 `.pyc` 缓存——改动后若怀疑没生效，删 `src` 下所有 `__pycache__` 再 `python -m compileall -f src`，以强制源码编译结果为准，不要被旧字节码误导。
2. **v242 API 差异**：枚举名/结果对象与文档常有出入（如 `ParaxialGaussianBeam` 而非 `Paraxial`、`DataGrids` 可能为 `None`）。新增分析一律参照 `analysis.py` 已验证的 v242 提取范式，并以真机结果为准。
3. **删代码连带测试**：删远程模块时，相关单测会失败——同步更新或删除对应测试，但**不得**为了过测试而保留死代码。
4. **小模型沉默**：本地 LLM（gemma 类）常返回空 tool_calls。系统可以生成规则建议计划，但必须显式标记为 fallback 并暂停，等待用户确认后才允许继续真实 ZOS-API 闭环。
5. **不可作弊**：任何"先让测试过、回头再接真 API"的临时桩，必须在同一波次内换成真实实现，禁止留到下一波。

---

## 9. 参考坐标（现状速查）

- 真实分析函数：`zemax/analysis.py` → `run_mtf`(57) / `run_ray_fan`(303) / `run_spot_diagram`(411) / `run_paraxial_analysis`(702)
- 优化：`zemax/optimizer.py` → `run_local_optimization`(50, 返回 `ToolResult[OptimizationResult]`) / `run_hammer_optimization`(247, 返回 `ToolResult[OptimizationResult]`)
- 闭环：`core/optimization_loop.py`、`core/design_loop.py`、`agents/chief_designer.py`、`core/pipeline.py`
- Web：`api/server.py`(30+ 路由) + `api/routes/{analyze,chat,design,optimize,report,projects}.py` + `web/templates/{index,design,chat,viewer,projects,report}.html`
- 待删远程足迹：`worker/`、`core/{worker_client,mcp_client,request_queue}.py`、`Dockerfile`、`docker-compose.yml`、`scripts/{install_worker_service.ps1,start_worker.bat}`
- **保留并改造**（不删）：`api/mcp_server.py`（去 SSE/远程，留本机 stdio MCP）
- 愿景与铁律原文：`TODO.md` §1（铁律）、§2（四大能力）、§26（MVP 验收）

---

*计划结束。执行 AI 请从波次 A 开始，逐波次推进，每个任务以其"验收命令"通过为完成标准。*
