# 计划 7 — 全像差驱动诊断优化 + 交互式像差优化

> **给执行 AI 的工作指令。** 严格按"铁律 → 任务 → 验收"执行。未通过验收命令前不得标记完成。
> 核心理念：让系统从"看综合体温（MTF/spot）开药"升级为"做全套化验、判断哪种像差主导、对症下药"，且全程与用户交互（展示像差分析 → 给优化建议 → 用户选/自定义优化项与目标）。
> 依赖：复用 P5 决策协议（DecisionPoint/三档模式/超时）与 P1 知识接入。

---

## 0. 背景与现状（已核查真实代码）

**问题诊断（你已认同的比喻）**：系统"能做全套化验，但开药只看综合体温"。
- **分析层**：有 8 个真实函数——`run_mtf / run_ray_fan / run_spot_diagram / run_seidel_coefficients / run_wavefront_map / run_field_curvature_distortion / run_grid_distortion / run_relative_illumination`。Seidel 返回 7 项：SPHA球差/COMA慧差/ASTI像散/FCUR场曲/DIST畸变/CLA轴向色差/CTR垂轴色差。
- **缺的分析**：Zernike 系数、全视场像差图、偏振像差（全无）。
- **merit 药箱（已有）**：`_CONSTRAINT_OPERAND_MAP` 含 spherical→SPHA、coma→COMA、astigmatism→ASTI、field_curvature→FCUR、FCGS/FCGT、distortion→DIMX。**缺**：轴向色差/垂轴色差/波像差专项 operand。
- **致命断层**：优化循环 `_identify_issues`（optimization_loop.py:324-392）**只读 average_mtf / average_rms_spot / worst_field_rms_spot 驱动优化**，完全没有读取 Seidel/波前数据判断"是哪种像差主导"。药箱里有 SPHA/COMA/ASTI，但优化逻辑从不根据像差诊断去自动选药、定权重。

**目标**：① 补全像差分析（Zernike/全视场/偏振）；② 优化循环真正读 Seidel/波前/Zernike 诊断主导像差并针对性调 merit；③ 像差分析与优化全程交互——展示像差、给建议、用户选/自定义优化项与目标。

---

## 1. 绝对铁律
1. 只走 ZOS-API；所有像差数据必须真实取自 Zemax，禁止估算/编造像差值。
2. 主导像差判断必须基于真实 Seidel/Zernike/波前数据，不得"猜"。
3. 优化只有真实像质（像差/MTF/spot 综合）改善才接受，否则回滚（复用 P2 已建的 QuickFocus + 真实分析对比验收墙）。
4. 用户自选/自定义的优化项与目标必须真实写入 merit 并经 ZOS-API 验证；非法项 fail 重问，不静默忽略。
5. 交互记录（诊断、建议、用户选择）进 decision_history 与报告，自动/超时决策标 source，不伪装成用户确认。

---

## 2. 任务

### T7.1 补全像差分析（Zernike / 全视场 / 偏振）
- **涉及**：`zemax/analysis.py`、`zemax/parsers.py`、`core/types.py`
- **做法**：
  1. **Zernike 系数**：新增 `run_zernike_coefficients`（ZOS-API `AnalysisIDM.ZernikeStandardCoefficients` 或 Fringe/Annular），返回标准 Zernike 项（Z1..Z37 或常用前若干项），真实非空。
  2. **全视场像差**：新增 `run_full_field_aberration`（全视场 spot/wavefront vs 视场，或 Field Curvature 全视场版），覆盖整个视场而非离散几个点。
  3. **偏振像差（可选/低优先）**：若 v242 有偏振光追迹分析，新增 `run_polarization_aberration`；若 introspection 确认不可用，**诚实标注"暂不支持偏振像差分析"**，不伪造。
  4. ray fan（光线像差图）：确认 `run_ray_fan` 提取完整（各视场 tangential/sagittal 光线像差曲线）。
- **验收（Windows+Zemax）**：
  - Cooke/双高斯样本：`run_zernike_coefficients` 返回真实非空 Zernike 项；`run_full_field_aberration` 覆盖全视场真实数据；`run_ray_fan` 各视场曲线非空。
  - 偏振：要么真实返回，要么明确标注不支持（不伪造）。
  - 新增 `tests/integration/test_aberration_analysis_full.py`。

### T7.2 补全像差 merit 药箱（色差 / 波像差）
- **涉及**：`zemax/merit.py`（`_CONSTRAINT_OPERAND_MAP`）、`zemax/merit_intelligence.py`
- **做法**：扩充 operand 映射，补齐你列出的全部像差的"药"——
  - 轴向色差/位置色差 → `AXCL`；垂轴色差/倍率色差 → `LACL`；
  - 波像差/波前 RMS → `RWRE`（或 OPDX/ZERN 类，按 v242 真机确认）；
  - 确认球差/慧差/像散/场曲/畸变已有（SPHA/COMA/ASTI/FCUR/DIMX）。
  - 每个 operand 真机验证可被 `AddOperand`+`ChangeType` 写入。
- **验收**：每类像差都有对应可写入的真实 operand；`tests/unit/test_aberration_operands.py` 覆盖映射；真机能为每类像差建一个 operand 不报错。

### T7.3 像差诊断引擎（判断主导像差）
- **涉及**：`agents/analysis.py`、`agents/explainer.py`、新增 `core/aberration_diagnosis.py`
- **做法**：
  1. 新增诊断器：输入真实 Seidel 7 项 + Zernike + 波前 + 全视场 spot，**按贡献量排序，判断主导像差**（如"边缘视场以慧差 COMA 为主、其次像散"），输出结构化诊断 `{dominant: [...], by_field: {...}, evidence: {seidel, zernike, spot}}`。
  2. 诊断必须可解释：每个判断附真实数值依据（如"COMA Seidel 系数 = X，占总像差 Y%"）。
  3. 接 P1 知识：诊断后从知识库（毛文炜书 + md）检索"该像差的常见校正手段"，作为优化建议来源。
- **验收**：
  - 对一个慧差主导的真实系统，诊断器正确识别 COMA 为主导并给数值依据。
  - 诊断结果含真实 Seidel/Zernike 数值，非定性空话。
  - `tests/integration/test_aberration_diagnosis.py`。

### T7.4 像差驱动优化（对症下药）
- **涉及**：`core/optimization_loop.py`（`_identify_issues` / `_modify_merit_weights`）、`zemax/merit_intelligence.py`
- **做法**：
  1. 改造 `_identify_issues`：除 MTF/spot 外，**读取 T7.3 诊断的主导像差**，将其作为 issue（如 `dominant_aberration: coma`）。
  2. 改造 merit 权重调整：根据主导像差**自动选对应 operand 并加权**（慧差→提 COMA 权重，色差→加 AXCL/LACL，等），把药箱真正用起来。
  3. 优化后复测像差，确认主导像差真实下降（不只是 MTF 升）；未降则按 P2 验收墙回滚。
- **铁律对齐**：选药、定权重必须基于真实诊断；优化接受必须真实像质改善（复用 QuickFocus + 真实分析对比）。
- **验收（Windows+Zemax）**：
  - 慧差主导系统优化后，COMA 真实下降且整体像质改善；优化记录显示"识别 COMA 主导 → 提 COMA 权重 → COMA 由 X 降到 Y"。
  - 对比基线（仅 MTF/spot 驱动）：像差驱动应在主导像差上有更明确的改善记录。
  - `tests/integration/test_aberration_driven_optimization.py`。

### T7.5 交互式像差优化（展示 → 建议 → 用户选/自定义）
- **涉及**：`agents/chief_designer.py`、`core/decisions.py`（复用 DecisionPoint）、`core/optimization_loop.py`、`web/templates/{viewer,chat}.html`
- **做法**：
  1. 优化前/中，把像差诊断做成一个 **DecisionPoint**：展示像差分析（主导像差 + 各项数值 + 知识库建议），options 为"优化哪些像差项 + 各自目标"，推荐项=诊断引擎建议，allow_custom=用户可自定义优化项与目标值。
  2. 按 P5 三档模式：full=每轮像差决策都问；key=关键时问；auto=用推荐。超时用推荐并标记。
  3. WebUI：viewer/chat 展示像差分析卡片（Seidel 表、Zernike、ray fan 图、主导像差高亮、优化建议），用户勾选优化项 / 改目标值 / 自定义后提交。
  4. 用户的选择真实写入 merit 并优化；决策进 decision_history 与报告。
- **验收（Windows+Zemax）**：
  - full 模式：优化前展示真实像差分析卡片 + 推荐优化项；用户改选/自定义优化项与目标 → 系统按用户意图真实优化。
  - auto 模式：用推荐自动优化，但 decision_history 记录像差诊断与所选优化项。
  - WebUI 像差卡片显示真实数据（非占位），中文清晰。
  - `tests/integration/test_interactive_aberration_optimization.py`。

---

## 3. 完成定义
- [ ] Zernike / 全视场像差补齐；偏振真实或诚实标注不支持
- [ ] 全部像差（球差/慧差/像散/场曲/畸变/轴向色差/垂轴色差/波像差）都有可写入的 merit operand
- [ ] 诊断引擎能基于真实 Seidel/Zernike/波前判断主导像差 + 数值依据
- [ ] 优化循环按主导像差对症下药，主导像差真实下降
- [ ] 像差优化全程交互：展示分析 → 推荐 → 用户选/自定义，记录进决策历史与报告
- [ ] 各测试通过；`compileall -f src`；成果 git 提交

---

## 4. 风险与硬约束
1. **不得退化诚实性**：像差诊断、优化接受仍受 P2 真实像质验收墙约束；merit 数字降但真实像差/像质变差必须回滚。
2. Seidel 是三阶近似——对大视场/强像差系统，**以 Zernike/波前/真实光线像差为准**，Seidel 仅作快速诊断参考，诊断引擎要说明依据来源。
3. 偏振像差若 v242 不支持，**诚实标注**，不为"功能完整"伪造（呼应红线）。
4. 像差 operand 之间会相互制约（压一个可能抬另一个）——优化要看综合像质，不能只盯单一像差把系统带歪；交互时把这种权衡如实呈现给用户。
5. 交互不得拖垮可用性：默认 key 模式只在关键像差决策暂停；auto 全自动但全程可回看诊断与选择。
