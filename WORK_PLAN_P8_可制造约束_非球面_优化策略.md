# 计划 8 — 可制造性硬约束 + 非球面交互优化 + 优化策略完善

> **给执行 AI 的工作指令。** 严格按"铁律 → 任务 → 验收"执行。未通过验收命令前不得标记完成。
> 依赖：复用 P5 决策协议（DecisionPoint/三档模式/超时）、P2 真实像质验收墙（QuickFocus + 真实分析对比才 accepted）、P7 像差驱动。

---

## 0. 背景与现状（已核查真实代码）

四个真实发现，本计划逐一解决：

1. **优化顺序与预期相反**：实际是 `global → hammer → local`（optimization_loop.py:892-927），不是"先局部、后全局、再锤形"。而且真机数据显示 **global/hammer 常空跑（iters=0、被回滚拒绝），实际起作用的几乎只有最后的 local**。需确认/修正顺序，并解决空跑使三段名副其实。

2. **可制造性约束是黑箱软约束**：现在仅靠 Optimization Wizard 的 `UseAirBoundaryValues`/`UseGlassBoundaryValues`（merit.py:436-443，air_min/glass_min/edge_thickness=0.05）自动生成边界 operand。**没有显式、用户可自定义的 MXCG/MNEA/MNCG/MNCA 等硬约束**，`_CONSTRAINT_OPERAND_MAP` 里也没有。用户无法指定"最小边缘厚度 0.5mm、最大玻璃中心厚度 15mm"这类工艺指标。

3. **非球面是孤岛**：`asphere_optimizer.py` 写得不错（`find_best_asphere_surface` 找最该加非球面的面、`make_aspheric` 设偶次非球面系数为变量、`optimize_aspheres`，用真实 `GetAsphericData()`），但 **chief_designer/optimization_loop/decisions 零处引用**——自动设计流程根本不用非球面，更没有"是否允许非球面、允许几个"的交互。

4. **没有真正的硬约束机制**：现在只有软边界（加权 operand，可被其他目标压过），没有"超限即判失败/回滚"的真硬约束。

**目标**：① 优化策略可控且名副其实；② 可制造性硬约束用户可自定义、超限即拒绝；③ 非球面接入闭环 + 交互（是否允许、允许几个、真实分析位置与参数）。

---

## 1. 绝对铁律
1. 只走 ZOS-API；约束/非球面参数必须真实写入并经 ZOS-API 读回验证，不得估算/编造。
2. 可制造性硬约束超限的设计**不得标为成功**——要么优化到满足，要么如实 fail/halt 说明哪条约束违反。
3. 非球面位置/参数必须来自真实 Zemax 分析（`GetAsphericData()` 等），不得假报。
4. 用户对约束/非球面的选择经 P5 决策协议记录（user/auto/timeout），自动决策不伪装成用户确认。
5. 优化接受仍受 P2 验收墙约束（真实像质改善才 accepted）。

---

## 2. 任务

### T8.1 优化策略：确认顺序 + 解决 global/hammer 空跑 + 可配置
- **涉及**：`core/optimization_loop.py`（`_run_optimization`）、`zemax/optimizer.py`、`zemax/merit_intelligence.py`（`select_strategy`）、`config/settings.py`
- **做法**：
  1. **明确并文档化真实顺序**：当前 global→hammer→local。决定目标顺序——推荐保留"全局探索→锤形→局部精调（local polish）"这一专业顺序，但**在文档/报告里如实写明**，不要再让用户误以为是 local 先行。若用户/策略要求 local 先行，提供可配置开关。
  2. **解决 global/hammer 空跑**（接 T3.3 已做的候选写回）：确认 global 真能改善时被接受、不能时如实 rejected；给足 global/hammer 时间（可配置 timeout），避免因 8-10s 太短而 iters=0。
  3. `select_strategy` 按需求/像差选择策略（mtf_first/sequential/balanced），策略真正驱动 phase 顺序与权重，而非固定。
  4. 优化报告分阶段如实记录每个 phase 的 before/after merit、accepted/rejected、真实像质变化。
- **验收（Windows+Zemax）**：
  - 报告/trace 明确显示真实优化顺序与每阶段是否真实生效（不再出现"三段都跑了但只有 local 有效却不说明"）。
  - 至少构造一个用例让 global 真实改善并被接受（接 T3.3 happy-path）。
  - 策略可配置：切换策略 → phase 顺序/权重真实改变。
  - `tests/integration/test_optimization_strategy.py`。

### T8.2 可制造性硬约束（用户可自定义 + 超限拒绝）
- **涉及**：`zemax/merit.py`（`_CONSTRAINT_OPERAND_MAP` + 新增硬约束 operand）、`zemax/merit_intelligence.py`、`core/optimization_loop.py`、`core/requirements.py`、`config/settings.py`
- **做法**：
  1. **补齐边界 operand 映射**：MXCG（最大玻璃中心厚度）、MNCG（最小玻璃中心厚度）、MNEA（最小边缘空气厚度）、MXEA、MNCA（最小玻璃边缘厚度）、MNET/MXET 等，真机确认每个可 `AddOperand`+`ChangeType` 写入。
  2. **用户可自定义限值**：需求/决策里支持"最小边缘厚度 = X mm、最大玻璃中心厚度 = Y mm、最小空气间隔 = Z mm"，解析后写成真实约束 operand（取代纯 wizard 默认 0.05）。
  3. **硬约束校验（超限拒绝）**：优化后真实读取各面厚度/边缘厚度，逐条对照用户/默认可制造性限值；**任一硬约束超限 → 该优化结果判不合格**：要么继续优化到满足，要么如实标记"违反约束 X（实际值 vs 限值）"并 fail/halt，不报成功。
  4. 提供一套合理的**默认工艺约束**（如最小边缘厚度 0.3mm、最小空气 0.1mm、玻璃中心 1-25mm 等业界常规值），用户未指定时用默认，并在报告写明用了哪套约束。
- **铁律对齐**：超限设计不得伪装成功；约束值与实际厚度必须真实读取。
- **验收（Windows+Zemax）**：
  - 用户指定"最小边缘厚度 0.5mm" → 优化结果所有边缘厚度 ≥ 0.5mm，否则如实判违反并说明。
  - 故意构造会违反约束的场景 → 系统如实标记违反项（实际值 vs 限值），不报成功。
  - 报告含"可制造性约束检查"段：逐条列约束、限值、实际值、是否满足。
  - `tests/integration/test_manufacturability_constraints.py`。

### T8.3 非球面交互优化（是否允许 / 允许几个 / 真实分析位置与参数）
- **涉及**：`zemax/asphere_optimizer.py`（已存在，接入）、`agents/chief_designer.py`、`core/optimization_loop.py`、`core/decisions.py`、`web/templates/chat.html`
- **做法**：
  1. **接入闭环**：把 `asphere_optimizer` 接进设计/优化流程（当前零引用）。
  2. **交互决策（P5 DecisionPoint）**：
     - 决策一："是否允许使用非球面？"（推荐项基于：球面优化后像质是否仍不达标 → 建议用非球面）。
     - 决策二（允许时）："允许几个非球面？"（选项 0/1/2/3…，推荐基于 `find_best_asphere_surface` 的影响排序）。
     - 三档模式：full 都问；key 在关键时问；auto 用推荐并记录 source。
  3. **真实分析非球面位置与参数**：用 `find_best_asphere_surface` 真实计算"哪个面加非球面收益最大"展示给用户；用户确认后 `make_aspheric` 设偶次系数为变量，优化后用真实 `GetAsphericData()` 读回**实际非球面系数（conic + 4/6/8 阶）**展示在报告/UI。
  4. **可制造性联动**：非球面也受 T8.2 约束（非球面陡度/可加工性，至少做边缘厚度约束）。
- **铁律对齐**：非球面位置/系数必须真实来自 Zemax；用户未允许则不加非球面；允许 N 个就只加 N 个。
- **验收（Windows+Zemax）**：
  - full 模式：球面优化后若像质不足，系统询问是否允许非球面；用户允许 2 个 → 系统在 `find_best_asphere_surface` 推荐的 2 个面加非球面并优化。
  - 报告/UI 显示每个非球面的真实位置（面号）+ 真实系数（conic/4/6/8 阶）。
  - 用户不允许非球面 → 全程纯球面，不偷偷加。
  - auto 模式：按推荐决定非球面数量并记录 source=auto。
  - `tests/integration/test_aspheric_interactive.py`。

### T8.4 补缺分析子项（圈入能量 / Zernike 等，接 P7）
- **涉及**：`zemax/analysis.py`
- **说明**：与 P7 协调，避免重复。本任务补 P7 未覆盖且影响优化/验收的项：
  1. **圈入能量（Encircled Energy）**：`AnalysisIDM.DiffractionEncircledEnergy` 等，真实非空。
  2. 确认 MTF 子项（FFT/Huygens/几何）可按需选择，而非固定一种。
- **验收**：圈入能量返回真实曲线；MTF 子项可选；`tests/integration/test_extra_analysis.py`。

---

## 3. 完成定义
- [ ] 优化顺序如实文档化 + global/hammer 不再无意义空跑 + 策略可配置
- [ ] 可制造性硬约束（MXCG/MNEA/MNCG/MNCA 等）补齐，用户可自定义，超限拒绝不伪装成功
- [ ] 非球面接入闭环 + 交互（是否允许/允许几个）+ 真实位置与系数分析展示
- [ ] 圈入能量等缺失分析子项补齐
- [ ] 各测试通过；`compileall -f src`；成果 git 提交

---

## 4. 风险与硬约束
1. **硬约束不是越严越好**：默认工艺值要合理（过严会让优化无解）；超限时优先"继续优化到满足"，确实无解才 fail，并说明是约束冲突而非系统错误。
2. 非球面是双刃剑：能大幅提像质但增加成本/加工难度——交互必须把"用非球面的代价"如实告诉用户，让用户决定，不默认滥用。
3. global/hammer 空跑的根因可能是 v242 行为（接 T3.3），别为"让它看起来有效"而放宽接受判定——空跑就如实记录空跑。
4. 与 P7（像差驱动）协调：约束/非球面决策点与像差决策点同属 P5 协议，统一风格，避免决策点泛滥拖垮可用性（默认 key 模式只在关键处暂停）。
5. 所有厚度/系数/约束实际值必须真机读取核对，不得用优化器报告的中间值代替最终真实值。
