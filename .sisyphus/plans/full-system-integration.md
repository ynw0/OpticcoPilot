# OpticCopilot 全系统集成计划

## TL;DR
> **问题**: 19 工具、12 Agent、知识库(273条)、Zemax API — 全部建好了但各自孤立。Chat 裸调 LLM，设计表单不走 Agent，分析页不用工具。
> **目标**: 把所有模块连接成一个完整的 AI 光学工程助手系统。
> **预计**: Large | **并行**: YES — 3 Waves | **关键路径**: Wave 1 基础设施 → Wave 2 页面连线 → Wave 3 离线包

---

## 当前模块盘点

### 12 个 Agent
| Agent | 文件 | 大小 | 状态 | 当前被谁调用 |
|-------|------|------|------|------------|
| PlannerAgent | planner.py | 299L | ✅ LLM+execute | `_chat_stream` (但没连 LLM) |
| LensArchitectAgent | lens_architect.py | 454L | ✅ LLM+execute | ❌ 无人调用 |
| ZemaxOperatorAgent | zemax_operator.py | 344L | ✅ LLM+execute | `_chat_stream` (规则版) |
| OptimizationAgent | optimization.py | 390L | ⚠️ 有 LLM 无 execute | ❌ 无人调用 |
| AnalysisAgent | analysis.py | 308L | ✅ LLM+execute | `_chat_stream` (规则版) |
| KnowledgeAgent | knowledge.py | 311L | ✅ LLM+execute | ❌ 无人调用 |
| ReportAgent | report.py | 336L | ✅ LLM+execute | ❌ 无人调用 |
| ReviewAgent | review.py | 313L | ✅ LLM+execute | ❌ 无人调用 |
| ChiefDesigner | chief_designer.py | 320L | ❌ 无 execute | ❌ 无人调用 |
| Explainer | explainer.py | 94L | ❌ 无 execute | ❌ 无人调用 |
| Orchestrator | orchestrator.py | 253L | ✅ | ❌ 无人调用 |
| BaseAgent | base.py | 116L | ✅ 基类 | — |

**连接率: 2/12 被使用。10 个 Agent 完全闲置。**

### 19 个工具
| 工具 | 当前被谁调用 |
|------|------------|
| create_lens_system | ❌ 未使用 |
| open_lens_file | ❌ 未使用 |
| save_lens_file | ❌ 未使用 |
| analyze_lens | POST /api/analyze (viewer页) |
| optimize_lens | ❌ 未使用 |
| build_merit_function | ❌ 未使用 |
| scan_parameter | ❌ 未使用 |
| compare_versions | ❌ 未使用 |
| generate_report | ❌ 未使用 |
| search_optical_knowledge | ❌ 未使用 (KnowledgeAgent 内部用但 Chat 不调它) |
| recommend_lens_form | ❌ 未使用 |
| scan_radius | ❌ 未使用 |
| scan_thickness | ❌ 未使用 |
| scan_glass | ❌ 未使用 |
| scan_stop | ❌ 未使用 |
| scan_asphere | ❌ 未使用 |
| save_snapshot | ❌ 未使用 |
| list_snapshots | ❌ 未使用 |
| restore_snapshot | ❌ 未使用 |

**使用率: 1/19。18 个工具完全闲置。**

---

## 系统连线图

```
用户输入 "设计 50mm F4 广角镜头，APS-C，CRA<15°"
         │
         ▼
   ┌─────────────────────────────────────────────────────┐
   │                   Chat SSE Pipeline                  │
   │                                                      │
   │  Stage 1: PlannerAgent.execute_with_llm()           │
   │           → 提取参数: {efl:50,f_number:4,...}       │
   │                                                      │
   │  Stage 2: KnowledgeAgent.execute_with_llm()         │
   │           → RAG 搜索 273 条知识库                   │
   │           → 找类似设计案例、最佳实践                 │
   │                                                      │
   │  Stage 3: LensArchitectAgent.execute_with_llm()     │
   │           → 根据需求推荐镜头形式                    │
   │           → 调用 recommend_lens_form 工具            │
   │                                                      │
   │  Stage 4: ZemaxOperatorAgent.execute()              │
   │           → 调用 create_lens_system 创建 Zemax 系统 │
   │           → 设置表面、玻璃、孔径、波长、视场         │
   │                                                      │
   │  Stage 5: OptimizationAgent.execute_with_llm()      │
   │           → 调用 build_merit_function              │
   │           → 调用 optimize_lens (local + hammer)     │
   │           → 保存版本快照 save_snapshot              │
   │                                                      │
   │  Stage 6: AnalysisAgent.execute_with_llm()          │
   │           → 调用 analyze_lens (MTF+spot+Seidel)    │
   │           → 解释分析结果，识别主导像差              │
   │                                                      │
   │  Stage 7: ReportAgent.execute_with_llm()            │
   │           → 调用 generate_report                    │
   │           → 综合知识库引用 + 分析结果               │
   │           → 生成 HTML/Markdown 报告                 │
   │                                                      │
   │  Stage 8: ReviewAgent.execute()                     │
   │           → 验证设计目标是否达成                    │
   │           → 提出改进建议                            │
   └─────────────────────────────────────────────────────┘

   ┌─────────────────────────────────────────────────────┐
   │                 Web Page Integrations               │
   │                                                      │
   │  / (Home)    → POST /api/zemax/connect              │
   │              → GET /api/zemax/status                │
   │                                                      │
   │  /design     → POST /api/design                     │
   │              → LensArchitectAgent + create_lens     │
   │                                                      │
   │  /viewer     → POST /api/upload + POST /api/analyze │
   │              → analyze_lens tool → AnalysisAgent    │
   │                                                      │
   │  /chat       → SSE /api/chat/stream                 │
   │              → 完整 8-agent 流水线                  │
   │                                                      │
   │  /report     → POST /api/report                     │
   │              → ReportAgent + generate_report        │
   └─────────────────────────────────────────────────────┘
```

---

## 工作目标

### 核心目标
把所有 12 个 Agent、19 个工具、知识库、Zemax API 连接成一个完整的光学工程助手系统。

### 完成标准
- [ ] Chat 输入光学需求 → 8 Agent 流水线运行，输出完整设计报告
- [ ] 设计页提交表单 → LensArchitectAgent 推荐结构 → 创建 Zemax 系统
- [ ] 分析页上传 .zmx → 工具分析 → AnalysisAgent 解释结果
- [ ] 首页连接 Zemax → 显示实时状态
- [ ] 报告页 → ReportAgent 生成带知识库引用的工程报告

---

## TODOs

### Wave 1: 基础设施 (Agent 连线)

- [ ] 1. 补全 ChiefDesigner — 实现 `execute()` 方法，串联全部 8 个 Agent

  **文件**: `src/opticcopilot/agents/chief_designer.py`
  **状态**: 320L 代码已存在但 `execute()` 未实现
  **任务**: 
  - 实现 `execute(task)` → 调用 Orchestrator 协调所有 Agent
  - 实现 `execute_with_llm(task, llm_client)` → LLM 驱动版本
  - 流水线: PlannerAgent → KnowledgeAgent → LensArchitectAgent → ZemaxOperatorAgent → OptimizationAgent → AnalysisAgent → ReportAgent → ReviewAgent
  - 每阶段返回 AgentResult，累积到 context
  - 错误处理：单个 Agent 失败不阻断流水线

- [ ] 2. 补全 OptimizationAgent — 实现 `execute()` 方法

  **文件**: `src/opticcopilot/agents/optimization.py`
  **状态**: 390L 代码，有 LLM 推理但 `execute()` 不存在
  **任务**:
  - 实现 `execute(task)` → 调用 build_merit_function + optimize_lens 工具
  - 实现 `execute_with_llm(task, llm_client)` → LLM 分析当前状态后决定优化策略
  - 支持 local/hammer/global 三种优化算法
  - 自动保存优化前后快照 (save_snapshot)

- [ ] 3. 连接 KnowledgeAgent 到 Chat 流水线

  **文件**: `src/opticcopilot/api/server.py` — `_chat_stream` 函数
  **任务**: 在 Stage 2 调用 `KnowledgeAgent.execute_with_llm()`
  - 搜索知识库获取类似设计案例
  - 获取光学设计最佳实践
  - 流式输出带引用的知识片段

- [ ] 4. 连接 LensArchitectAgent 到 Chat + Design 流水线

  **任务**:
  - Chat Stage 3: 调用 `LensArchitectAgent.execute_with_llm()` 推荐镜头形式
  - 设计页 POST /api/design: 表单提交后调用 LensArchitectAgent
  - 利用 `recommend_lens_form` 工具

### Wave 2: 页面连线 (所有页面接入 Agent/Tool)

- [ ] 5. 重写 `_chat_stream` — 完整 8 Agent 流水线

  **文件**: `src/opticcopilot/api/server.py`
  **任务**: 用 ChiefDesigner 替换裸 LLM 调用
  ```python
  async def _chat_stream(message):
      from opticcopilot.agents.chief_designer import ChiefDesigner
      designer = ChiefDesigner()
      task = TaskContext(goal=message, use_llm=True, tool_registry=router)
      # Stream each stage as SSE events
      async for stage_event in designer.execute_stream(task, llm_client):
          yield _event(stage_event.stage, stage_event.status, stage_event.data)
  ```

- [ ] 6. 重写设计页 API 路由 — 接入 Agent

  **文件**: `src/opticcopilot/api/routes/design.py`
  **任务**: POST /api/design 接收表单数据后:
  1. 调用 LensArchitectAgent 基于 FOV/EFL/F# 推荐结构
  2. 调用 create_lens_system 在 Zemax 创建系统
  3. 设置传感器参数（像高、CRA 约束）
  4. 根据玻璃库选择限制可用材料
  5. 如有非球面需求，设置非球面变量
  6. 返回系统 ID 和初始结构信息

- [ ] 7. 重写分析页 API 路由 — 接入 AnalysisAgent

  **文件**: `src/opticcopilot/api/routes/analyze.py`
  **任务**: POST /api/analyze 分析完成后:
  1. 调用 AnalysisAgent 解释 MTF/点列图/Seidel 结果
  2. 识别主导像差
  3. 给出改进建议
  4. 返回结构化分析报告

- [ ] 8. 连接 ReportAgent + 报告页

  **任务**:
  - 报告页 POST /api/report → ReportAgent.generate_report()
  - 综合设计参数、分析结果、知识库引用
  - 生成 HTML/Markdown/PDF 报告
  - 支持导出下载

- [ ] 9. 首页 Zemax 连接状态实时更新

  **任务**:
  - GET /api/zemax/status → 返回实时连接状态 + Zemax 版本
  - 页面轮询或 SSE 更新状态指示器
  - 连接后显示可用工具列表

### Wave 3: 验证 + 离线包

- [ ] 10. 端到端测试 — Chat 完整流水线

  **测试用例**:
  ```
  输入: "设计一个 50mm F4 库克三片式物镜，用于 APS-C 传感器"
  期望: 7阶段进度 + 知识库引用 + 设计参数 + 分析结果 + 改进建议
  ```

- [ ] 11. 端到端测试 — 设计页 + Zemax

  **测试用例**:
  ```
  1. 首页点击"连接 Zemax"
  2. 设计页填写参数 → 提交
  3. Zemax 创建系统 → 返回系统 ID
  4. 分析页上传 .zmx → 查看分析
  ```

- [ ] 12. 构建离线包 + 部署 C:\test

  ```powershell
  python build_offline.py --platform win_amd64 --python-version 3.12 --clean-incompatible
  # 部署到 C:\test, 安装, 启动, 验证
  ```

---

## 执行策略

```
Wave 1 (Agent 补全 + 连线):
├── Task 1: ChiefDesigner.execute() [deep]
├── Task 2: OptimizationAgent.execute() [deep]  
├── Task 3: KnowledgeAgent → Chat 连线 [quick]
└── Task 4: LensArchitectAgent → Chat + Design 连线 [quick]

Wave 2 (页面接入 — 最大并行):
├── Task 5: Chat SSE 完整流水线 [deep]
├── Task 6: Design API 接入 Agent [quick]
├── Task 7: Analyze API 接入 AnalysisAgent [quick]
├── Task 8: ReportAgent + 报告页 [quick]
└── Task 9: 首页 Zemax 状态 [quick]

Wave 3 (验证 + 离线包):
├── Task 10: Chat 端到端测试 [quick]
├── Task 11: Zemax 设计测试 [quick]
└── Task 12: 离线包构建 + 部署 [quick]

FINAL: Oracle 审查 + QA 验证
```

---

## 成功标准

### 验证命令
```bash
# 1. Chat 流水线
curl "http://127.0.0.1:8000/api/chat/stream?message=设计一个50mmF4镜头" 
# 期望: 7+ SSE events, 包含 stage=reasoning/searching/designing/creating/optimizing/analyzing/synthesizing

# 2. 设计页
curl -X POST http://127.0.0.1:8000/api/design -H "Content-Type: application/json" \
  -d '{"name":"test","efl":50,"f_number":4,"fov":40}'
# 期望: 返回系统 ID

# 3. 知识库搜索
curl "http://127.0.0.1:8000/api/zemax/glasscat/search?q=BK7"
# 期望: 返回玻璃数据

# 4. Zemax 状态
curl http://127.0.0.1:8000/api/zemax/status
# 期望: {"ok":true,"connected":true/false}
```

### 最终检查清单
- [ ] Chat 输入光学需求 → 8 Agent 流水线运行
- [ ] 设计页提交 → LensArchitectAgent → Zemax 创建系统
- [ ] 分析页上传 → analyze_lens → AnalysisAgent 解释
- [ ] 报告页 → ReportAgent → 生成报告
- [ ] 首页 → Zemax 连接状态
- [ ] 24 个 API 端点全部 200
- [ ] 10/12 Agent 被实际调用（基类和 Explainer 除外）
- [ ] 19/19 工具可被 Agent 调用
- [ ] 离线包包含全部模块
