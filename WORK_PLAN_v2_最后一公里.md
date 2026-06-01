# OpticCopilot 工作计划 v2 — 最后一公里（验证达标 + 收尾）

> **本文件是给执行 AI 的工作指令。** 严格按"铁律 → 阶段 → 任务 → 验收"执行。
> 未通过任务的"验收命令"前，不得标记完成。
> 本计划取代 `WORK_PLAN_本机闭环.md`（旧计划波次 B/C 大部分已完成，见 §1 进度快照）。

---

## 0. 背景

**项目**：OpticCopilot —— AI 光学设计 copilot，全程经 ZOS-API 操作 ANSYS Zemax OpticStudio v242。
**目标形态**：单机 Windows（Zemax 与本系统同机），本地 Web UI 为主交互，保留本机 stdio MCP，**无任何远程/Docker**。
**执行环境**：执行 AI **直接在 Windows 本机操作**，命令结果即真实结果，可直接连真机 Zemax。
**设计目标（TODO.md）**：NL 输入 → 自动 设计→优化→分析→存盘→报告 的真实闭环 + 四大 AI 能力（NL 设计 / AI 优化 / AI 分析 / 知识问答），全程真实 ZOS-API。

---

## 1. 当前进度快照（已核查，更新至 2026-06-01 提交 e4d0b9d）

**已完成（勿推翻，只在其上推进）**：
- ✅ 地基健康：108 个源文件、约 2 万行，全部可编译（以本机源码为准）。
- ✅ AI 分析能力补齐：`analysis.py` 已有 8 个真实 `run_` 函数（mtf / ray_fan / spot / seidel_coefficients / field_curvature_distortion / grid_distortion / wavefront_map / relative_illumination）。
- ✅ AI 优化核心：原生 `SEQOptimizationWizard2` 默认像质 merit + 保护式变量设置 + BLNK/9e9 诊断（区分 BLNK 清理与 nan/饱和真因）。
- ✅ 智能初始结构选择：`knowledge/starting_point.py` 已建。
- ✅ 孔径单位 bug 已修：`create_lens_system` 改用 `resolve_aperture_spec`，不再把 F# 当 EPD。
- ✅ 红线技术债清理：删除 "falls back to simulation" docstring、thermal 硬编码玻璃、legacy 状态机。
- ✅ 空成功防线：文件不存在/MTF·Spot 空数据/零 merit 优化 均 fail；Planner 空 tool_calls 带 warnings + halt。
- ✅ **代码已提交并推送 GitHub**（不再停在 Initial commit；最新 e4d0b9d）。
- ✅ **MVP 规格约束生效**：EFFL/ISFN operand 以用户值为 target，真机 wide-angle 出 EFL=8.0027mm / F#=2.0007（误差 <0.003），全视场 RMS spot <6.2μm，9e9 清零（mfe_blank_cleanup=0, invalid_merit=0）。`test_mvp_wide_angle.py` 真机通过（~164s）。
- ✅ **优化回滚机制可靠且诚实**（e4d0b9d 已审核）：`_run_optimization_phase` 在 merit 未改善时回滚并如实记录 rejected，不假装全局优化成功。
- ✅ **ZEBASE 已就位**：`C:\OpticCopilot\ZEBASE\`（518 个 .zmx + `ZEMAX Index.xls`）；待导入（见 T3.4）。

**待办（本计划聚焦）**：
- ⚠️ **global/hammer 接了但未生效**（v242 Global 产生候选列表、未自动写回系统）—— 见 T3.3。当前诚实记录其失败，是正确行为。
- ⚠️ **ZEBASE 518 案例待导入**（文件名编号推不出镜型，需靠 `ZEMAX Index.xls` 生成元数据）—— 见 T3.4。
- ⚠️ MTF 绝对值仍偏低（wide avg_MTF≈0.12）—— 属"精进"而非"修复"，规格与边缘像质已达标。
- ❗ 波次 A（删远程）**仍未做** —— `worker/`、`core/{worker_client,mcp_client,request_queue}.py`、Docker 仍在；对应单测已删但被测代码未删（不一致）。
- ⚠️ 有限共轭孔径路径需真机验证（显微/中继用 ObjectSpaceNA/ParaxialWorkingFNum）。
- ⚠️ 本机 CI（`run_ci.ps1` 已建）需验证可一键回归；新测试纳入回归。

---

## 2. 绝对铁律（违反即判任务失败）

1. **只走 ZOS-API**：禁止 GUI 自动化、OCR、伪造 API 调用、伪造分析/优化结果。
2. **不许假成功**：禁 `success=True` 配空数据；Zemax 不可用必须 fail-fast + 结构化错误。
3. **fallback 必须显式**：任何 AI 降级 / ZOS-API 不可用 / 关键参数缺失，都要在 API/UI/报告显式报出并进入用户确认流程，禁止当正常成功继续。
4. **最小改动**：一次只做一件事，删代码前先 grep 全仓引用并连带清理。
5. **真机为准**：光学结果（设计/分析/优化）必须真机集成验证；单测只允许覆盖纯解析/schema/错误处理，禁止用 mock/fake 光学数据冒充。
6. **每任务自带验收命令**；**每阶段结束 git commit 一次**。

---

## 3. 执行顺序

```
阶段 0：提交锁定现有成果（最高优先，先做）
阶段 1：MVP 真机验证 —— 证明"达到设计目标"
阶段 2：清理波次 A 死代码（远程/Docker/Worker）
阶段 3：有限共轭孔径收尾 + B6/B7 真机验证
阶段 4：本机 CI + 文档收口
```

阶段 0 必须最先做；其余原则上串行。

---

## 4. 阶段 0 — 提交锁定现有成果（最高优先）

> 目的：现有大量进展（starting_point、8 个分析函数、孔径修复、13+ 新测试）**全部未提交**，git 基线还停在最初 commit。一旦再遇文件损坏将无法恢复。先锁定。

### T0.1 提交当前工作树
- **做法**：
  1. `python -m compileall -f src`（删 `__pycache__` 后强制编译，确认本机源码干净）。
  2. 整理 `.gitignore`：排除 `data/*.db`、`__pycache__`、`.venv`、`data/diagnostics/`、根目录 pip 垃圾文件（`=1.50.0`、`dy`、`.env.tmp` 等）。
  3. `git add -A` 后分类提交：源码改动一组、新测试一组、新模块（starting_point 等）一组，提交信息写明对应能力。
- **验收**：
  - `git status` 无未跟踪的 `.py` 源/测试文件（除有意忽略项）。
  - `git log --oneline` 出现本次成果提交。
  - `python -m compileall -f src` 通过。

---

## 5. 阶段 1 — MVP 真机验证（证明达标）

> 这是判断"系统是否达到设计目标"的**唯一硬标准**。能力已齐，差一次真机跑绿。

### T1.1 跑通 MVP：50mm F4 Cooke Triplet 全自动闭环
- **涉及**：`tests/integration/test_mvp_cooke_triplet.py`（已存在）、`agents/chief_designer.py`、`core/pipeline.py`、`knowledge/starting_point.py`
- **做法**：在本机连真机 Zemax 跑该测试；若失败，按真实报错定位（起点加载 / 孔径 / wizard merit / 变量 / 收敛），逐个修到真实通过。**不得**为过测试放宽断言或注入假数据。
- **验收（Windows+Zemax）**：
  - `pytest tests/integration/test_mvp_cooke_triplet.py -q -m integration` 通过。
  - 断言全部成立：① 生成 `.zmx` 可重新加载；② 优化后 merit < 优化前（真实下降，非 9e9/nan）；③ 报告生成且含非空真实 MTF/Spot 数值；④ 全程无 fallback 冒充成功。
  - 保存一份运行日志/产物到 `data/outputs/` 作为达标证据。

### T1.2 跑通第二条 MVP：wide_angle（验证泛化）
- **涉及**：`tests/integration/test_mvp_wide_angle.py`（已存在）
- **做法**：同上，验证非 Cooke 形态也能闭环（覆盖 starting_point 选型 + 有限/无限共轭分支）。
- **验收**：`pytest tests/integration/test_mvp_wide_angle.py -q -m integration` 通过，产物像质真实非空。

### T1.3 四大能力各一条真机验证
- **涉及**：`test_real_analysis_suite.py`、`test_analysis_explain.py`、`test_knowledge_agent_real.py`、`test_optimization_integration.py`
- **做法**：确认四大能力（NL 设计 / 优化 / 分析 / 知识）各至少一条真机集成测试通过。
- **验收**：四条全绿；分析类断言含具体像差名+数值；知识类含真实知识库来源（无来源则提示缺口，不编造）。

---

## 6. 阶段 2 — 清理波次 A 死代码（远程 / Docker / Worker）

> 目标形态是纯本机。远程代码是死代码 + 混淆源，且当前"测试已删、被测代码未删"处于不一致状态，必须清理。**保留本机 stdio MCP。**

### T2.1 删除远程 / Worker 模块
- **删除**：`src/opticcopilot/worker/`、`core/worker_client.py`、`core/mcp_client.py`、`core/request_queue.py`（确认仅服务远程后删）。
- **保留改造**：`api/mcp_server.py` —— 保留 stdio MCP，仅去 SSE/远程路径。
- **做法**：先 `grep -rn "worker_client\|mcp_client\|request_queue\|zemax_worker" src tests` 列引用，逐一清 import/调用再删文件。
- **验收**：`python -c "import opticcopilot"` 无 ImportError；`grep` 上述符号无残留；`python -c "from opticcopilot.api import mcp_server"` 仍可导入。

### T2.2 ToolRouter 去远程分支
- **涉及**：`tools/tool_router.py`
- **做法**：移除 `is_remote`/remote 路由/MCP fallback，`execute()` 只走本地 `ToolRegistry`，保留 `ToolResult` + `ToolNotFoundError`。
- **验收**：`pytest tests/unit/test_tool_router.py -q` 通过（如断言 remote 行为则同步改为本地语义）。

### T2.3 删 Docker / 部署脚本 + 配置瘦身
- **删除**：`Dockerfile`、`docker-compose.yml`、`.dockerignore`、`scripts/install_worker_service.ps1`、`scripts/start_worker.bat`。
- **配置**：`config/settings.py`、`.env*` 移除 Worker URL / 远程端口 / SSE 项。
- **验收**：仓库根无上述文件；`grep -rn "host.docker.internal" src docs` 无结果；`Settings()` 可实例化。

---

## 7. 阶段 3 — 有限共轭孔径收尾 + 起点/孔径真机验证

> 无限共轭（相机/望远）主线已用对孔径；补全有限共轭（显微/中继）路径，并真机验证 B6/B7。

### T3.1 补全有限共轭孔径封装
- **涉及**：`zemax/aperture.py`、`zemax/system.py`、`zemax/enums.py`、`knowledge/starting_point.py`、案例 `case.json`
- **做法**：
  1. 确认 `aperture.py` 有有限共轭入口（`set_object_space_na` / `set_paraxial_working_fnumber`，或经 `resolve_aperture_spec` 统一处理）。
  2. `system.py` 映射表确保 6 类 ApertureType（含 `ObjectConeAngle`）全可达真实 ZOS-API 枚举。
  3. 案例 `case.json` 增可选 `"conjugate": "finite"|"infinite"`；起点选定后据此选孔径，无字段则按 lens_form 推断。
- **验收**：6 类孔径经 `set_aperture` 均映射成功不报错；单测 `test_aperture_selection.py` 覆盖量纲/枚举（可不连 Zemax）。

### T3.2 起点选择 + 孔径 真机验证
- **涉及**：`test_starting_point_selection.py`、`test_aperture_selection_real.py`（均已存在）
- **做法**：真机验证——相机镜头用 EPD、显微/中继用 ObjectSpaceNA/ParaxialWorkingFNum；新增案例目录重启即被发现。
- **验收**：
  - 加载 microscope 有限共轭案例：实际使用 ObjectSpaceNA/ParaxialWorkingFNum，而非像方 F#，光线可追。
  - 新增一个 `data/lens_cases/<name>/`（含 `system.zmx`+`case.json`）后重启即可被选中，未改 Python 代码。
  - 选不到合适起点 → halt 请用户指定，无硬编码兜底。
  - 两个测试真机通过。

### T3.3 驯服 v242 Global Optimization（唯一"接了但没生效"的能力点）
- **背景（已核查，提交 e4d0b9d）**：优化循环已正确接入 global/hammer，**回滚机制真实可靠**——`_run_optimization_phase` 在 `not data.improved` 时 `_restore_rollback_point` 恢复优化前状态，并如实记录 `rejected_count=1` + "did not improve merit"。系统**诚实地承认** global/hammer 当前未改善 merit，没有假装成功。这点是对的，**勿退回成"假装全局优化成功"**。
- **真实问题**：v242 的 `OpenGlobalSearch` 产生的是**候选 merit 列表**（多个解），不会自动把最优候选写回当前系统；Hammer 这次也未降 merit。所以 global/hammer 实际是空跑（iters=0，accepted=0）。当前 wide-angle 能成是因为起点已优质、local 5 轮够用；但对**从平庸起点设计高难度需求**，global 形同虚设会成为短板。
- **涉及**：`zemax/optimizer.py`（`run_global_search` / `run_hammer_optimization`）、`core/optimization_loop.py`（phase 接受逻辑）
- **做法**：
  1. 用 A0 的 ZOS-API bridge introspection 摸清 v242 `IOptimization` / `OpenGlobalSearch` 返回对象：候选解如何枚举、如何读回某个候选的 merit、如何将选中候选**写回当前系统**（如 `GetResults` / `SaveToSystem` 一类调用，以真机 introspection 为准）。
  2. 让 `run_global_search` 真正"读回最优候选并写入系统"，而非仅调用即返回；只有写回后 merit 真实下降才算 improved。
  3. Hammer 同理：确认其 `RunAndWaitWithTimeout` 后系统状态确实被更新；超时仅 10s 可能太短，作为可配置项验证不同时长。
  4. 失败仍走现有回滚 + 诚实记录路径，**不得**为"让 global 看起来有用"而放宽 improved 判定。
- **验收（Windows+Zemax）**：
  - 构造一个"平庸起点 + 高难度需求"用例（local 单独无法收敛到目标像质），验证 global/hammer 真实改善 merit（accepted=1，merit 实际下降），且改善后系统状态被写回（再分析 MTF/spot 确认）。
  - 若某需求 global 确实无法改善，系统仍如实记录 rejected + 回滚（保持现有诚实行为）。
  - 新增 `tests/integration/test_global_optimization_real.py` 覆盖"global 真实写回生效"与"global 失败诚实回滚"两条路径。

### T3.4 导入 ZEBASE 镜头库（518 个真实起点 + 知识）
- **背景**：`C:\OpticCopilot\ZEBASE\` 已放真实内容——518 个 `.zmx`（文件名为编号 `A_001.ZMX`，大小写混用）+ `ZEMAX Index.xls`（每行：编号 + 镜型描述 + 页码，如 `T_022 Triplet objective 311`）。每个 `.zmx` 内部有 `NAME`/`YFLD`/`WAVL`/`ENPD` 等真实字段。
- **关键限制（已核查）**：直接拷进 Samples 目录会被**全部跳过**——`_discover_zemax_samples` 靠 `_infer_form_from_path` 从文件名推镜型，编号名推不出 → `if not form: continue`。必须靠索引表生成元数据绕过。
- **做法**：写一次性导入脚本 `scripts/import_zebase.py`：
  1. 解析 `ZEMAX Index.xls`（本机装 `xlrd`/`openpyxl`）→ 得到每个编号的镜型描述。
  2. 解析每个 `.zmx` 头部 → 提取 `NAME`、视场（`YFLD`）、波长（`WAVL`）、入瞳（`ENPD`），并由描述关键词归类到系统 lens_form（triplet/telephoto/wide_angle/objective/double_gauss…）；由镜头数据算 EFL/F#。
  3. 为每个镜头在 `data/lens_cases/zebase_<id>/` 生成 `system.zmx`（复制）+ `case.json`（type/focal_length/f_number/fov/description，字段名对齐现有 `case.json`）。
  4. 调用现成 `knowledge/zemax_learner.py::learn_from_samples` 将其摄取进 ChromaDB 知识库（脚本加依赖检查：缺 ChromaDB 则只生成案例并提示）。
- **范围决策**：全量导入 518 个（含 IR/zoom/反射式）。用不上的镜型靠起点评分自然排后，无害；知识库多样性反而利于 RAG。
- **铁律对齐**：只复制真实 `.zmx`、写真实元数据；无法解析的镜头跳过并记录，**不得**编造焦距/视场。
- **验收**：
  - 运行脚本后 `data/lens_cases/` 新增数百个 `zebase_*` 案例，每个含 `system.zmx`+`case.json`。
  - `select_starting_point` 对某需求能选中 ZEBASE 案例（`starting_point_source: builtin_lens_case`，rationale 含数值接近度）。
  - 知识库检索能命中 ZEBASE 镜头（若 ChromaDB 已装）。
  - 抽查 3 个 `zebase_*` 的 `case.json` 元数据与 `ZEMAX Index.xls`/zmx 实际一致（无编造）。

---

## 8. 阶段 4 — 本机 CI + 文档收口

### T4.1 本机 Windows 自托管回归
- **涉及**：新增 `scripts/run_ci.ps1`（或自托管 GitHub Actions workflow）
- **做法**：在装 Zemax 的本机，按提交/定时触发跑：`compileall` → 非光学单测/schema → `pytest tests/integration -m integration`。**不上云**。
- **验收**：脚本一键跑完三段并出通过/失败汇总；可挂进 Windows 计划任务。

### T4.2 文档与最终验收
- **涉及**：`README.md`、新增 `docs/SINGLE_MACHINE_SETUP.md`、`docs/添加初始结构模板.md`
- **做法**：重写为单机 Windows 视角安装/启动/使用；删所有远程/Docker 描述；写明"如何新增 .zmx 初始结构模板"。
- **最终验收清单（Definition of Done）**：
  - [ ] `python -m compileall -f src` 通过
  - [ ] 非光学单测全绿（不用 fake 光学数据）
  - [ ] `pytest tests/integration -q -m integration`（Windows+Zemax）全绿
  - [ ] **MVP：`"Design a 50mm F4 Cooke Triplet"` 一句话真机跑完闭环并出报告**（达标核心）
  - [ ] 四大 AI 能力各 ≥1 条真机集成测试通过
  - [ ] `opticcopilot serve` → 浏览器本机走通全流程
  - [ ] 仓库无 Docker/Worker/远程残留，无 pip 垃圾文件
  - [ ] 本机 CI 可一键回归
  - [ ] 全部成果已提交 git

---

## 9. 风险与注意事项（给执行 AI）

1. **缓存陷阱**：本机源码读取可靠；改动后若怀疑没生效，删 `src` 下 `__pycache__` 再 `compileall -f`，以强制编译为准，别被旧 `.pyc` 误导。
2. **v242 API 差异**：枚举/结果对象常与文档不符（`ParaxialGaussianBeam` 而非 `Paraxial`、`DataGrids` 可能为 `None`）。新增 ZOS-API 调用一律参照 `analysis.py` 已验证范式，以真机结果为准。
3. **9e9 是症状不是病**：`abs(value) >= 9.0e8` 是 Zemax 对"光线追不出来"的饱和占位。治本是保证喂给 wizard 的初始结构光线可追（优先用案例库真实 `.zmx` 起点），**禁止**靠放宽阈值/删非 BLNK 行/返回占位 merit 来"消除"它。
4. **不可作弊**：任何"先让测试过、回头接真 API"的临时桩，必须同一任务内换成真实实现。
5. **删代码连带测试**：删远程模块时同步更新/删除对应测试，但不得为过测试保留死代码。

---

## 10. 参考坐标（现状速查）

- 分析（8 真实函数）：`zemax/analysis.py` → `run_mtf` / `run_ray_fan` / `run_spot_diagram` / `run_seidel_coefficients` / `run_field_curvature_distortion` / `run_grid_distortion` / `run_wavefront_map` / `run_relative_illumination`
- 优化 + merit：`zemax/optimizer.py`（`run_local_optimization` 返回 `ToolResult`）、`zemax/merit.py`（`build_default_image_quality_merit` → SEQOptimizationWizard2 @360）
- 闭环：`agents/chief_designer.py`（`_zemax_design_loop`）、`core/{pipeline,optimization_loop,design_loop}.py`
- 起点选择：`knowledge/starting_point.py`、`knowledge/lens_cases.py`、`data/lens_cases/*/`（8 案例，各含真实 `system.zmx`+`case.json`）
- 孔径：`zemax/aperture.py`（`resolve_aperture_spec`）、`zemax/system.py`（枚举映射 @215）、`zemax/enums.py`（ApertureType 6 类）
- 待删远程：`worker/`、`core/{worker_client,mcp_client,request_queue}.py`、`Dockerfile`、`docker-compose.yml`、`scripts/{install_worker_service.ps1,start_worker.bat}`
- 保留改造：`api/mcp_server.py`（去远程留本机 stdio MCP）
- 愿景与铁律原文：`TODO.md` §1 / §2 / §26

---

*计划结束。执行 AI 从阶段 0 开始：先 commit 锁定，再真机验证 MVP（这是达标核心），然后清死代码、收尾。每个任务以其"验收命令"通过为完成标准。*
