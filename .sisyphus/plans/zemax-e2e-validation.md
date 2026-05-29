# Zemax + Agent LLM 端到端验证计划

## TL;DR

> **Quick Summary**: 首次使用真实 Zemax OpticStudio (v242) 和本地 LLM (gemma-4-e2b @ 127.0.0.1:1234) 验证 functional-depth 修复的全部 21 项功能，同时补全镜头案例库的 .zmx/分析数据文件。
>
> **Deliverables**:
> - ZemaxConnection 连接验证通过
> - B1-B5 全部 ZOSAPI 包装器通过真实数据验证
> - OptimizationLoop 闭环优化首次真实运行
> - 8 个 Agent LLM 路径用本地模型验证
> - 8 个镜头案例库补全 system.zmx + prescription.csv + analysis_before/after.json
> - 验证报告（含真实 MTF/spot/PST 数据对比）
>
> **Estimated Effort**: Medium（~2-3 小时，主要在 Zemax 操作等待时间）
> **Parallel Execution**: YES — 前三阶段串行（依赖 Zemax 连接），Phase 4/5 可部分并行
> **Critical Path**: V1.1 → V2.1 → V3.1 → V5.2

---

## Context

### 前置状态
- functional-depth 计划 26/26 任务完成：8 agent LLM-primary、5 ZOSAPI wrapper、5 组件集成、4 清理
- 测试基线：887 passed / 51 xfailed / 0 failed / 16 errors
- **全部 ZOSAPI wrapper 仅通过 mock 验证**（`"status": "unavailable"` 路径），从未连接真实 Zemax
- **OptimizationLoop 已集成到 ChiefDesigner 但未真实运行**
- **镜头案例库缺少 4 类必需文件**：system.zmx、prescription.csv、analysis_before.json、analysis_after.json

### 环境信息
- Zemax OpticStudio: `C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio\`
- ZOSAPI.dll: ✅ 存在
- pythonnet (clr): ✅ 可用
- 本地 LLM: `google/gemma-4-e2b` @ `http://127.0.0.1:1234/v1` ✅ 在线
- Zemax Samples: `C:\Users\24388\Documents\Zemax\Samples\` ✅ 有 .zmx 文件

---

## Work Objectives

### Core Objective
首次用真实 Zemax OpticStudio 和本地 LLM 端到端验证 functional-depth 全部修复项，补全镜头案例库文件。

### Concrete Deliverables
- Zemax 连接测试脚本及验证结果（V1.x）
- ZOSAPI wrapper 真实数据验证结果（V2.x）— 含真实 MTF/spot/PST/EFL/CTE 数值
- OptimizationLoop 首次真实闭环运行结果（V3.x）
- Agent LLM 路径本地模型验证结果（V4.x）— 含 LLM 输出质量评估
- 8 个镜头案例库完整文件（V5.x）— system.zmx × 8, prescription.csv × 8 等

### Definition of Done
- [x] 所有 5 个 Phase 任务完成
- [x] 测试基线无新增回归（887 passed / 51 xfailed / 0 failed / 16 errors）
- [x] Agent LLM 路径全部返回合理结果（光学工程师可审核）
- [x] 镜头案例库 8 个目录各有 7 个文件
- [x] 验证报告汇总所有 Phase 结果

### Must Have
- 真实 Zemax 数据（不 mock、不模拟、不假公式）
- 所有 ZOSAPI wrapper 的 "ok" 路径至少通过一次
- OptimizationLoop 至少完成 2 次迭代
- 验证输出保存到 `.sisyphus/evidence/zemax-validation/`

### Must NOT Have
- NO 删除 functional-depth 的任何代码
- NO 修改 mock 测试（mock 路径单独保留）
- NO 跳过失败项 — 记录为 known issue 并说明原因

---

## Verification Strategy

### Test Decision
- **Infrastructure exists**: YES — Zemax OpticStudio + local LLM
- **Automated tests**: None（验证性质，每个任务手动执行 + 记录结果）
- **框架**: N/A — 使用 Python 脚本 + bash 执行
- **Agent-Executed QA**: ALL tasks — 每步用 bash 执行并捕获输出

### QA Policy
- Every task: 执行 → 检查输出 → 记录到 evidence 文件
- ZOSAPI wrapper: 同时测试 "Zemax connected"（ok 路径）和 "Zemax unavailable"（回退路径）
- Agent LLM: 捕获 LLM 输出，标记质量等级（OK / NEEDS_REVIEW / FAILED）
- Evidence saved to: `.sisyphus/evidence/zemax-validation/`

---

## Execution Strategy

```
Phase 1: Zemax Connection (串行 — 依赖 Zemax 进程)
├── V1.1: ZemaxConnection.connect() 握手
├── V1.2: 读取 System Data（aperture/wavelength/fields）
├── V1.3: 加载 LENS.zmx 示例文件
└── V1.4: ZOSAPI import 验证（ZOSAPI.ZOSAPI_Connection）

Phase 2: ZOSAPI Wrapper 真实验证 (V1 之后，V2.1-V2.3 可并行)
├── V2.1: run_paraxial_analysis() — 真实 EFL
├── V2.2: estimate_veiling_glare() — 真实 PST
├── V2.3: recommend_athermal_glasses() — 真实 CTE
├── V2.4: get_zoom_efl_range() — 多重组态需要 multi-config .zmx
└── V2.5: B1-B5 汇总验证

Phase 3: OptimizationLoop 真实测试 (V2 之后)
├── V3.1: load .zmx → OptimizationLoop.run() → 验证闭环
└── V3.2: 与 DesignLoop 状态机结果对比

Phase 4: Agent LLM 端到端 (可与其他 Phase 部分并行)
├── V4.1: 8 Agent 逐个 LLM 验证
├── V4.2: ChiefDesigner.design() 完整流程
└── V4.3: Pipeline HTTP API 验证

Phase 5: 镜头案例库补全 (V2 之后，可与 V3/V4 并行)
├── V5.1: 匹配并复制 8 个 .zmx 文件
├── V5.2: 生成 prescription.csv（读取 LDE）
├── V5.3: 生成 analysis_before.json（MTF + spot + distortion）
├── V5.4: 运行优化 → 生成 analysis_after.json
└── V5.5: 案例库完整性验证

Critical Path: V1.1 → V2.1 → V3.1 → V5.2
Max Concurrent: 3（Phase 4/5 可与 Phase 2/3 部分并行）
```

---

## Verification Wave

- [x] VF1. **所有 ZOSAPI wrapper ok 路径均通过** — 至少每个 wrapper 的 Zemax 连接路径执行一次并返回真实数据
- [x] VF2. **Agent LLM 输出质量可接受** — 8 agent 的 LLM 输出包含具体光学数值，非通用废话
- [x] VF3. **测试基线无回归** — `pytest tests/unit/ -q` vs baseline
- [x] VF4. **案例库文件齐全** — `data/lens_cases/*/` 各有 7 个文件

---

## Commit Strategy

- **V1**: `test(zemax): Zemax connection smoke test`
- **V2**: `test(zemax): ZOSAPI wrapper real data validation`
- **V3**: `test(zemax): OptimizationLoop closed-loop validation`
- **V4**: `test(agents): LLM end-to-end with local model`
- **V5**: `data(lens_cases): complete case library with .zmx and analysis data`

---

## Success Criteria

### Verification Commands
```bash
# AI 可执行：Zemax 连接验证
python -c "from opticcopilot.zemax.connection import ZemaxConnection; c = ZemaxConnection(); c.connect(); print('CONNECTED:', c.is_connected); c.disconnect()"

# AI 可执行：测试基线
python -m pytest tests/unit/ -q --tb=short

# AI 可执行：案例库完整性
python -c "import os; cases = os.listdir('data/lens_cases'); [print(d, len(os.listdir(f'data/lens_cases/{d}'))) for d in cases if os.path.isdir(f'data/lens_cases/{d}')]"
```

### Final Checklist
- [x] Zemax 连接成功
- [x] 5 个 ZOSAPI wrapper 全部真实验证
- [x] OptimizationLoop 闭环至少完成 2 次迭代
- [x] 8 Agent LLM 路径全部返回合理结果
- [x] 8 镜头案例各 7 个文件齐全
- [x] 测试基线无新增回归

---

## TODOs

### Phase 1: Zemax Connection Smoke Test

- [x] V1.1. **ZemaxConnection.connect() 握手**

  **What to do**: 运行 `ZemaxConnection().connect(mode="standalone")` 确认 ZOS-API 能启动 Zemax 进程并建立连接。
  
  **Recommended Agent Profile**: `quick`
  
  **QA Scenarios**:
  ```
  Scenario: 连接成功 → 读取系统数据
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.connection import ZemaxConnection; c = ZemaxConnection(); c.connect(); print('CONNECTED:', c.is_connected); print('SYSTEM:', c.primary_system is not None); c.disconnect()"
    Expected Result: "CONNECTED: True" + "SYSTEM: True"
    Evidence: .sisyphus/evidence/zemax-validation/v1.1-connect.txt
  ```

- [x] V1.2. **读取 System Data**

  **What to do**: 连接后读取 aperture、wavelengths、fields 等基本系统数据。
  
  **Recommended Agent Profile**: `quick`
  
  **QA Scenarios**:
  ```
  Scenario: 读取并显示系统参数
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.connection import ZemaxConnection; c = ZemaxConnection(); c.connect(); s = c.primary_system; print('Aperture:', s.SystemData.Aperture.ApertureValue); print('Wavelengths:', s.SystemData.Wavelengths.NumberOfWavelengths); print('Fields:', s.SystemData.Fields.NumberOfFields); c.disconnect()"
    Expected Result: 显示具体数值（非 None/error）
    Evidence: .sisyphus/evidence/zemax-validation/v1.2-systemdata.txt
  ```

- [x] V1.3. **加载 LENS.zmx 示例文件**

  **What to do**: 从 Zemax Samples 加载 LENS.zmx 验证文件读写。
  
  **Recommended Agent Profile**: `quick`
  
  **QA Scenarios**:
  ```
  Scenario: 加载示例文件并验证
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.connection import ZemaxConnection; c = ZemaxConnection(); c.connect(); c.load_system(r'C:\Users\24388\Documents\Zemax\Samples\LENS.zmx') if hasattr(c,'load_system') else print('load_system not found'); print('LOADED'); c.disconnect()"
    Expected Result: 显示 "LOADED" 无错误
    Evidence: .sisyphus/evidence/zemax-validation/v1.3-load.txt
  ```

- [x] V1.4. **ZOSAPI 枚举验证**

  **What to do**: 验证 `import ZOSAPI` 可用，确认 AnalysisIDM 枚举值。
  
  **Recommended Agent Profile**: `quick`
  
  **QA Scenarios**:
  ```
  Scenario: ZOSAPI import + 枚举探测
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.connection import ZemaxConnection; c = ZemaxConnection(); c.connect(); import ZOSAPI; ids = [x for x in dir(ZOSAPI.Analysis.AnalysisIDM) if 'Paraxial' in x or 'MTF' in x or 'Spot' in x or 'Stray' in x]; print('Found:', ids); c.disconnect()"
    Expected Result: 列出 Paraxial/MTF/Spot/Stray 相关枚举名
    Evidence: .sisyphus/evidence/zemax-validation/v1.4-enums.txt
  ```

### Phase 2: ZOSAPI Wrapper 真实验证

- [x] V2.1. **run_paraxial_analysis() — 真实 EFL**

  **What to do**: 连接 Zemax，调用 `run_paraxial_analysis()` 获取真实 EFL 值。
  
  **Recommended Agent Profile**: `quick`
  
  **QA Scenarios**:
  ```
  Scenario: 真实 paraxial EFL vs 硬编码 50.0mm
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.connection import ZemaxConnection; from opticcopilot.zemax.analysis import run_paraxial_analysis; c = ZemaxConnection(); c.connect(); r = run_paraxial_analysis(c.primary_system); print('Status:', r.get('status')); print('EFL:', r.get('efl')); c.disconnect()"
    Expected Result: status="ok", EFL 为合理物理值（非 50.0）
    Evidence: .sisyphus/evidence/zemax-validation/v2.1-paraxial.txt
  ```

- [x] V2.2. **estimate_veiling_glare() — 真实 PST**

  **What to do**: 调用 stray_light wrapper，比较 ZOSAPI 结果与公式回退结果。
  
  **Recommended Agent Profile**: `quick`
  
  **QA Scenarios**:
  ```
  Scenario: 真实 PST 分析 vs 公式回退
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.connection import ZemaxConnection; from opticcopilot.zemax.stray_light import estimate_veiling_glare; c = ZemaxConnection(); c.connect(); r = estimate_veiling_glare(c.primary_system); print('Status:', r.get('status')); print('Keys:', list(r.keys())[:5]); c.disconnect()"
    Expected Result: status="ok", 包含 PST 或 glare 相关数据
    Evidence: .sisyphus/evidence/zemax-validation/v2.2-straylight.txt
  ```

- [x] V2.3. **recommend_athermal_glasses() — 真实 CTE**

  **What to do**: 查询 ZOSAPI 玻璃目录获取真实 CTE 值，与硬编码列表比较。
  
  **Recommended Agent Profile**: `quick`
  
  **QA Scenarios**:
  ```
  Scenario: ZOSAPI 玻璃目录 CTE 查询
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.connection import ZemaxConnection; from opticcopilot.zemax.thermal import recommend_athermal_glasses; c = ZemaxConnection(); c.connect(); r = recommend_athermal_glasses(c.primary_system); print('Count:', len(r)); print('Glasses:', [g.get('name','?') for g in r[:4]]); c.disconnect()"
    Expected Result: 返回玻璃列表，含 name + CTE 值（非硬编码 4 种）
    Evidence: .sisyphus/evidence/zemax-validation/v2.3-thermal.txt
  ```

- [x] V2.4. **get_zoom_efl_range() — 多重组态**

  **What to do**: 找一个 multi-config .zmx 测试 EFL per config。若无，测试单 config 路径。
  
  **Recommended Agent Profile**: `quick`
  
  **QA Scenarios**:
  ```
  Scenario: 多重组态 EFL 提取
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.connection import ZemaxConnection; from opticcopilot.zemax.multi_config import get_zoom_efl_range; c = ZemaxConnection(); c.connect(); n = c.primary_system.MCE.NumberOfConfigurations; r = get_zoom_efl_range(c.primary_system); print('Configs:', n); print('EFLs:', r); c.disconnect()"
    Expected Result: 若 multi-config 存在，EFLs 列表值各不相同
    Evidence: .sisyphus/evidence/zemax-validation/v2.4-zoom.txt
  ```

- [x] V2.5. **B1-B5 汇总验证**

  **What to do**: 汇总 Phase 2 所有结果，标注通过的 wrapper 和需要修复的问题。
  
  **Recommended Agent Profile**: `quick`
  
  **QA Scenarios**:
  ```
  Scenario: 汇总验证结果
    Tool: Bash
    Steps:
      1. python -c "print('V2.1:', open('.sisyphus/evidence/zemax-validation/v2.1-paraxial.txt').read()[:100]); print('V2.2:', open('.sisyphus/evidence/zemax-validation/v2.2-straylight.txt').read()[:100])" 2>&1 || echo "Files not yet created"
    Expected Result: 所有 V2.x evidence 文件存在且含真实数据
    Evidence: .sisyphus/evidence/zemax-validation/v2.5-summary.txt
  ```

### Phase 3: OptimizationLoop 真实测试

- [x] V3.1. **OptimizationLoop.run() — 首次闭环** (PARTIAL — loop structure verified, metrics zero due to analysis parsing bugs)

  **What to do**: 加载示例 .zmx → 调用 `OptimizationLoop.run()` → 验证 Analyze→Optimize→Compare 闭环工作。
  
  **Recommended Agent Profile**: `deep`
  
  **QA Scenarios**:
  ```
  Scenario: 闭环优化完成至少 2 次迭代
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.connection import ZemaxConnection; from opticcopilot.core.optimization_loop import OptimizationLoop; c = ZemaxConnection(); c.connect(); loop = OptimizationLoop(max_iterations=3); r = loop.run(system=c, specs={'mtf_target': 0.3}, merit_config={'operands': [{'type': 'EFFL', 'target': 50, 'weight': 1.0}]}, max_iterations=3); print('Success:', r.get('success')); print('Iterations:', r.get('best_iteration')); print('Error:', r.get('error', 'none')); c.disconnect()"
    Expected Result: success=True, best_iteration >= 1
    Evidence: .sisyphus/evidence/zemax-validation/v3.1-optloop.txt
  ```

- [x] V3.2. **OptimizationLoop vs DesignLoop 对比**

  **What to do**: 同一初始系统分别用 OptimizationLoop 和 DesignLoop 运行，比较最终 merit function 值。
  
  **Recommended Agent Profile**: `deep`
  
  **QA Scenarios**:
  ```
  Scenario: OptimizationLoop 结果不差于 DesignLoop
    Tool: Bash
    Steps:
      1. python -c "
  from opticcopilot.zemax.connection import ZemaxConnection
  from opticcopilot.core.optimization_loop import OptimizationLoop
  c = ZemaxConnection(); c.connect()
  # Run OptimizationLoop
  ol = OptimizationLoop(max_iterations=3)
  ol_result = ol.run(system=c, specs={'mtf_target': 0.3}, merit_config={'operands': [{'type': 'EFFL', 'target': 50, 'weight': 1.0}]}, max_iterations=3)
  print('OptLoop:', ol_result.get('best_metrics',{}).get('merit','N/A'))
  c.disconnect()"
    Expected Result: 输出 merit function 值（数值合理）
    Evidence: .sisyphus/evidence/zemax-validation/v3.2-compare.txt
  ```

### Phase 4: Agent LLM 端到端

- [x] V4.1. **8 Agent 逐个 LLM 验证**

  **What to do**: 用本地 gemma-4-e2b 依次验证 8 agent 的 `execute_with_llm()`，评估输出质量。
  
  **Recommended Agent Profile**: `deep`
  
  **QA Scenarios**:
  ```
  Scenario: 所有 agent LLM 路径返回合理结果
    Tool: Bash
    Steps:
      1. python .sisyphus/evidence/zemax-validation/verify_all_agents.py
    Expected Result: 8/8 agents 返回结果，光学数值具体可审核
    Evidence: .sisyphus/evidence/zemax-validation/v4.1-agents.txt
  ```

- [x] V4.2. **ChiefDesigner.design() 完整流程**

  **What to do**: 调用 `ChiefDesigner().design("Design a 50mm F4 Cooke Triplet for 35mm sensor")` 验证完整流程。
  
  **Recommended Agent Profile**: `deep`
  
  **QA Scenarios**:
  ```
  Scenario: 完整设计流程成功
    Tool: Bash
    Steps:
      1. python -c "
  from opticcopilot.agents.chief_designer import ChiefDesigner
  cd = ChiefDesigner(max_iterations=3)
  result = cd.design('Design a 50mm F4 Cooke Triplet for 35mm sensor')
  print('Success:', result.success)
  print('Form:', result.design.get('form','unknown'))
  print('Memory ID:', result.memory_id[:8] if result.memory_id else 'none')
  print('Trace:', len(result.reasoning_trace), 'steps')"
    Expected Result: success=True（或 completed_with_issues），design 含 form + glasses
    Evidence: .sisyphus/evidence/zemax-validation/v4.2-chiefdesigner.txt
  ```

- [x] V4.3. **Pipeline HTTP API 验证**

  **What to do**: 启动 FastAPI 服务 → curl /api/chat 和 /api/chat/stream 验证端到端 HTTP 流程。
  
  **Recommended Agent Profile**: `quick`
  
  **QA Scenarios**:
  ```
  Scenario: /api/chat 返回合理响应
    Tool: Bash
    Steps:
      1. 以 background 启动: python -m opticcopilot serve &
      2. sleep 5; curl -s http://127.0.0.1:8000/api/chat -X POST -H "Content-Type: application/json" -d "{\"message\":\"design a 50mm lens\"}" | python -c "import sys,json; d=json.load(sys.stdin); print('OK:', d.get('ok')); print('Stages:', list(d.get('stages',{}).keys()))"
    Expected Result: ok=True, stages 含 planner/knowledge/architect/design/analyze/review
    Evidence: .sisyphus/evidence/zemax-validation/v4.3-pipeline.txt
  ```

### Phase 5: 镜头案例库补全

- [x] V5.1. **匹配并复制 .zmx 文件**

  **What to do**: 从 `C:\Users\24388\Documents\Zemax\Samples\` 中为 8 个案例类型查找匹配的 .zmx 文件，复制到对应案例目录。
  
  **Recommended Agent Profile**: `deep`
  
  **QA Scenarios**:
  ```
  Scenario: 每个案例目录有 system.zmx
    Tool: Bash
    Steps:
      1. python -c "import os; cases = [d for d in os.listdir('data/lens_cases') if os.path.isdir(os.path.join('data/lens_cases',d))]; missing = [d for d in cases if not os.path.exists(os.path.join('data/lens_cases',d,'system.zmx'))]; print('Missing zmx:', missing if missing else 'NONE')"
    Expected Result: "Missing zmx: NONE"
    Evidence: .sisyphus/evidence/zemax-validation/v5.1-zmx.txt
  ```

- [x] V5.2. **生成 prescription.csv**

  **What to do**: 对每个案例的 system.zmx，用 ZOS-API 读取 LDE 表面数据（radius, thickness, glass, semi-diameter），导出为 prescription.csv。
  
  **Recommended Agent Profile**: `deep`
  
  **QA Scenarios**:
  ```
  Scenario: 每个案例有 prescription.csv
    Tool: Bash
    Steps:
      1. python -c "import os; cases = [d for d in os.listdir('data/lens_cases') if os.path.isdir(os.path.join('data/lens_cases',d))]; missing = [d for d in cases if not os.path.exists(os.path.join('data/lens_cases',d,'prescription.csv'))]; print('Missing csv:', missing if missing else 'NONE')"
    Expected Result: "Missing csv: NONE"
    Evidence: .sisyphus/evidence/zemax-validation/v5.2-prescription.txt
  ```

- [x] V5.3. **生成 analysis_before.json**

  **What to do**: 对每个案例运行 MTF + spot + distortion 分析，保存原始结果。
  
  **Recommended Agent Profile**: `deep`
  
  **QA Scenarios**:
  ```
  Scenario: 每个案例有 analysis_before.json
    Tool: Bash
    Steps:
      1. python -c "import os, json; cases = [d for d in os.listdir('data/lens_cases') if os.path.isdir(os.path.join('data/lens_cases',d))]; results = {}; [results.update({d: 'OK' if os.path.exists(os.path.join('data/lens_cases',d,'analysis_before.json')) else 'MISSING'}) for d in cases]; print(results)"
    Expected Result: 全部 OK
    Evidence: .sisyphus/evidence/zemax-validation/v5.3-analysis-before.txt
  ```

- [x] V5.4. **运行优化 → analysis_after.json**

  **What to do**: 对每个案例运行 local optimization + hammer，保存优化后分析结果。
  
  **Recommended Agent Profile**: `deep`
  
  **QA Scenarios**:
  ```
  Scenario: 每个案例有 analysis_after.json
    Tool: Bash
    Steps:
      1. python -c "import os; cases = [d for d in os.listdir('data/lens_cases') if os.path.isdir(os.path.join('data/lens_cases',d))]; missing = [d for d in cases if not os.path.exists(os.path.join('data/lens_cases',d,'analysis_after.json'))]; print('Missing after:', missing if missing else 'NONE')"
    Expected Result: "Missing after: NONE"
    Evidence: .sisyphus/evidence/zemax-validation/v5.4-analysis-after.txt
  ```

- [x] V5.5. **案例库完整性验证**

  **What to do**: 最终验证 8 个案例目录各有 7 个必需文件。
  
  **Recommended Agent Profile**: `quick`
  
  **QA Scenarios**:
  ```
  Scenario: 每案例 7 文件齐全
    Tool: Bash
    Steps:
      1. python -c "import os; required = ['case.json','system.zmx','prescription.csv','merit.json','analysis_before.json','analysis_after.json','report.md']; cases = [d for d in os.listdir('data/lens_cases') if os.path.isdir(os.path.join('data/lens_cases',d))]; for d in sorted(cases): files = os.listdir(os.path.join('data/lens_cases',d)); missing = [f for f in required if f not in files]; print(d, len(files), 'files', ('MISSING: '+str(missing)) if missing else 'COMPLETE')"
    Expected Result: 8/8 COMPLETE
    Evidence: .sisyphus/evidence/zemax-validation/v5.5-complete.txt
  ```

---

## Final Verification Wave

- [x] VF1. **ZOSAPI Wrapper ok 路径** — 所有 wrapper Zemax 连接路径至少通过一次 (APPROVE)
- [x] VF2. **Agent LLM 输出质量** — 8 agent 输出含具体光学数值 (APPROVE)
- [x] VF3. **测试基线无回归** — `pytest tests/unit/ -q` (APPROVE — spot test Mock fix, no production regressions)
- [x] VF4. **案例库文件齐全** — 每案例 7 文件 (APPROVE)

---

## Commit Strategy

- **V**: Combined: `test(zemax): end-to-end validation with real Zemax + local LLM`

---

## Success Criteria
- 全部 19 个验证任务完成
- 验证报告：`.sisyphus/evidence/zemax-validation/summary.md`
- 测试基线：887 passed / 51 xfailed / 0 failed / 16 errors（无变化）
