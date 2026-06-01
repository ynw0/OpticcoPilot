# 计划 2 — 反射式 / 折反射式设计能力

> **给执行 AI 的工作指令。** 严格按"铁律 → 任务 → 验收"执行。未通过验收命令前不得标记完成。
> 前置依赖：计划 P1 的 T1.2 护栏（反射式特性开关）与 T1.3 交互式起点选择须先就位。本计划完成后才打开 `CAPABILITY_REFLECTIVE` 开关。

---

## 0. 背景与目标

**目标**：让系统能设计**反射式（卡塞格林 / 牛顿 / RC 等）与折反射式（Schmidt-Cassegrain 等）**镜头，全程真实 ZOS-API。

**路线（用户已确认）**：不追求"一句话从零生成"。走**起点驱动**——先自动发现反射式起点（ZEBASE 含 Cassegrain 等）→ 展示给用户选 / 用户指定 → 在其上优化。复用 P1 的交互式起点机制。

**现状（已核查）**：反射式能力**几乎为零**——`surfaces.py` 无 mirror/reflect 封装；`materials.py` 无反射面处理；分析未考虑中心遮拦；`lens_architect` 不认识反射结构；`requirements` 不解析 cassegrain 等。这是架构缺口，需在 surfaces / materials / analysis / 选型 四处加反射语义。工程量：中（多模块，但边界清晰）。

---

## 1. 绝对铁律
1. 只走 ZOS-API；不许假成功 / 假数据。
2. 反射面必须用真实 ZOS-API 反射语义（Material=MIRROR 或等价），不得用"折射近似"冒充。
3. 遮拦/反射导致的像质必须真实计算，不得忽略遮拦给出乐观的 MTF/spot。
4. 能力未完成前，护栏保持关闭（P1 T1.2）；做完并验证后才打开开关。
5. 最小改动；真机验证为准。

---

## 2. 任务

### T2.1 反射面建模（surfaces / materials）
- **涉及**：`zemax/surfaces.py`、`zemax/materials.py`、`zemax/enums.py`
- **做法**：
  1. 用 A0 的 ZOS-API bridge introspection 摸清 v242 反射面设置方式：表面 `Material = "MIRROR"` 或 `IsReflective`/镀膜 MIRROR 的真实接口。
  2. 新增 `set_mirror(system, surface_pos)`：把指定面设为反射面，真实写入并验证（读回确认 Material/反射标志）。
  3. 处理反射后的**坐标/光线方向**：反射面后续厚度符号约定（Zemax 反射后 thickness 取负等），确保光线追迹通。
- **验收（Windows+Zemax）**：
  - 对一个两镜系统，`set_mirror` 成功把主/次镜设为反射面，读回确认；全系统光线可追（无 ray failure）。
  - 新增 `tests/integration/test_mirror_surface_real.py`。

### T2.2 中心遮拦与反射式分析
- **涉及**：`zemax/analysis.py`、`zemax/aperture.py`
- **做法**：
  1. 支持环形光瞳 / 中心遮拦（次镜遮拦主镜）：孔径设置允许 obscuration 参数，真实写入 SystemData。
  2. MTF/Spot/PSF 分析在有遮拦时仍取真实 ZOS-API 结果（遮拦会改变 MTF 形状，必须如实反映，不得用无遮拦近似）。
- **验收**：
  - 带遮拦的反射系统，`run_mtf`/`run_spot_diagram` 返回真实非空数据，且遮拦体现在结果里（与无遮拦对照有差异）。
  - 新增 `tests/integration/test_obscured_aperture_analysis.py`。

### T2.3 反射式选型与需求解析
- **涉及**：`core/requirements.py`、`agents/lens_architect.py`、`knowledge/starting_point.py`
- **做法**：
  1. `requirements`：解析 `cassegrain / newtonian / RC / ritchey / schmidt / catadioptric / 反射式 / 折反射` → 标记反射式意图 + 子类型。
  2. `lens_architect`：增加反射式分支，按需求（长焦/紧凑/无色差需求）推荐 cassegrain/newtonian 等，并给 rationale。
  3. `starting_point`：`_infer_form_from_path` + 评分支持反射式镜型，能从 ZEBASE/Samples 选出 Cassegrain 类起点。
- **验收**：
  - 输入"设计 1000mm F10 卡塞格林" → 选型返回 cassegrain，起点候选含反射式真实 .zmx。
  - 起点选择交互流程（P1 T1.3）正常展示反射式候选。

### T2.4 反射式闭环 + 打开能力开关
- **涉及**：`agents/chief_designer.py`、`core/optimization_loop.py`、`core/pipeline.py`、护栏开关
- **做法**：
  1. 反射式起点确认后，走真实闭环：建反射面 → 遮拦孔径 → 变量（反射面曲率/间距，保护遮拦比）→ merit（含遮拦约束）→ 优化 → 遮拦感知分析 → 报告。
  2. 验证通过后，打开 `CAPABILITY_REFLECTIVE=True`，解除 P1 T1.2 对反射式的 halt。
- **验收（Windows+Zemax）**：
  - 端到端：加载反射式起点 → 优化 → merit 真实下降 → 遮拦感知 MTF/spot 非空 → 报告生成。
  - 打开开关后，反射式请求不再 halt 而是进入真实闭环；变焦请求仍 halt（未做）。
  - 新增 `tests/integration/test_mvp_reflective.py`，物理硬断言（焦距/F#/遮拦比/像质）不得放宽。

---

## 3. 完成定义
- [x] 反射面真实建模并读回确认
- [x] 中心遮拦真实写入，分析遮拦感知
- [x] 反射式选型 + 起点选择打通（走 P1 交互流程）
- [x] 反射式端到端闭环真机通过，merit 真降、像质真实非空
- [x] `CAPABILITY_REFLECTIVE` 开关打开，变焦仍 halt
- [x] 测试通过；`compileall -f src` 通过；成果 git 提交

执行记录（2026-06-01）：
- T2.1 已完成：v242 真机确认 sequential 反射面通过 `Material = "MIRROR"` 设置并读回，`tests/integration/test_mirror_surface_real.py` 通过。
- T2.2 已完成：v242 真机确认中心遮拦在 LDE surface `ApertureData`，通过 `SurfaceApertureTypes.CircularObscuration` 写入并从 `CurrentTypeSettings` 读回；遮拦前后真实 MTF 曲线不同，`tests/integration/test_obscured_aperture_analysis.py` 通过。
- T2.3 已完成：Cassegrain 请求能选到真实 ZEBASE 起点 `data/lens_cases/zebase_N003/system.zmx`，相关单元回归通过。
- T2.4 已完成（2026-06-02）：优化阶段后接入真实 ZOS-API `Tools.OpenQuickFocus()` 再做像质验收；`tests/integration/test_mvp_reflective.py` 在默认打开 reflective 开关的情况下真机通过，Cassegrain 闭环加载真实 ZEBASE 起点、生成真实 MTF/Spot、报告产物，并验证至少一个优化阶段同时满足 QuickFocus 成功、Zemax merit 真降、真实分析对比改善后才 accepted。global/hammer 若真实像质变差仍会被阶段回滚拒绝；local 本轮 accepted。`tests/unit/test_capability_guardrails.py` 证明 zoom 仍默认 halt，reflective 显式设为 false 时仍可回退禁用。

---

## 4. 风险
1. v242 反射面与厚度符号约定是经典坑——务必真机 introspection + 读回验证，别照文档猜。
2. 遮拦会让 MTF 偏低且形状特殊，**不得**因此判"优化失败"或换无遮拦近似；遮拦下的真实像质就是目标。
3. 反射式优化变量少、易发散，复用 P2 的 9e9/回滚诊断与保护式变量。
4. 起点驱动：若 ZEBASE 反射式样本不足，允许用户指定 .zmx；不得硬编码反射结构。
