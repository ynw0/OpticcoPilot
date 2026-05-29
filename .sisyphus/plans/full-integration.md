# OpticCopilot 全部集成计划

> 审计发现：20+ 集成缺口，12/12 Agent、19/19 工具、7 技能、6 Zemax 模块 — 全部建成但孤立运行。

---

## 执行策略：5 Waves

```
Wave 1: Chat 流水线重写（关键路径）
  → _chat_stream 接入 ChiefDesigner → KnowledgeAgent → OptimizationAgent → ReviewAgent

Wave 2: API 路由补全（并行 5 任务）
  → POST /api/chat 修复 | /api/autonomous-design | /api/knowledge | /api/review | /api/batch-optimize

Wave 3: Agent 功能增强（并行 4 任务）
  → ReportAgent 接线 | Skills 接线 | parsers 整合 | ingest 触发

Wave 4: Zemax 模块暴露（并行 6 任务）
  → 6 个闲置模块各加 API 路由

Wave 5: 清理 + 构建 + 部署
  → 去重复代码 | compare_versions 实现 | 离线包 | C:\test 验证
```

---

## Wave 1: Chat 流水线 — 接入全部 Agent

### Task 1.1: 重写 `_chat_stream` — 8 Agent 完整流水线

**文件**: `src/opticcopilot/api/server.py`
**替换**: `_chat_stream` 函数 (~164-270行)

**流水线**:
```python
Stage 1: 🤔 PlannerAgent.execute_with_llm() → 提取光学参数
Stage 2: 📚 KnowledgeAgent.execute_with_llm() → RAG 搜索 273 条知识库
Stage 3: 🔬 LensArchitectAgent.execute_with_llm() → 推荐镜头形式
Stage 4: ⚡ ChiefDesigner.design() → 创建 Zemax 系统 + 设置表面/玻璃
Stage 5: 🔄 OptimizationAgent.execute_with_llm() → 评价函数 + 迭代优化
Stage 6: 📊 AnalysisAgent.execute_with_llm() → MTF + 点列图 + 像差解释
Stage 7: 📄 ReportAgent.execute_with_llm() → 带引用工程报告
Stage 8: ✅ ReviewAgent.execute_with_llm() → 验证设计目标 + 改进建议
```

**SSE 事件**: 每阶段 `_event("stage", "stage_name", "中文状态")` + `_event("content", "token", "文本")`
**错误处理**: 每阶段独立 try/except，失败不阻断，Zemax 不可用时优雅降级
**流式输出**: 每阶段产出的文本实时推送到前端

- [x] **COMPLETED** — `_chat_stream` rewritten with all 8 agents, SSE events, graceful degradation

### Task 1.2: 修复 POST /api/chat 路由

**文件**: `src/opticcopilot/api/server.py` (route handler)  
**问题**: `api_chat()` 调用 `chat.chat()` 返回空 `{}`  
**修复**: 改为调用 `api_chat_stream` 的非流式版本，或复用 `_chat_stream` 逻辑

- [x] **COMPLETED** — Added `_chat_sync()` with 8-agent pipeline; `api_chat()` now returns structured stage outputs

---

## Wave 2: API 路由补全

- [x] **COMPLETED** — All 4 routes added: /api/autonomous-design, /api/knowledge, /api/review, /api/batch-optimize

### Task 2.1: 新增 `POST /api/autonomous-design`

**文件**: `src/opticcopilot/api/server.py`
**功能**: 调用 ChiefDesigner 完整自主设计流水线
```python
@app.post("/api/autonomous-design")
def api_autonomous_design(request: dict):
    designer = ChiefDesigner()
    result = designer.design(request)
    return {"ok": True, "data": result}
```

### Task 2.2: 新增 `POST /api/knowledge`

**文件**: `src/opticcopilot/api/server.py`
**功能**: 暴露 KnowledgeAgent RAG 检索
```python
@app.post("/api/knowledge")
def api_knowledge(request: dict):
    agent = KnowledgeAgent()
    task = TaskContext(goal=request.get("query"), use_llm=True, tool_registry=router)
    result = agent.execute_with_llm(task, llm_client)
    return {"ok": True, "answer": result.final_response}
```

### Task 2.3: 新增 `POST /api/review`

**文件**: `src/opticcopilot/api/server.py`
**功能**: 暴露 ReviewAgent 设计评审
```python
@app.post("/api/review")
def api_review(request: dict):
    agent = ReviewAgent()
    task = TaskContext(goal="review", context=request, use_llm=True, tool_registry=router)
    result = agent.execute_with_llm(task, llm_client)
    return {"ok": True, "review": result.data}
```

### Task 2.4: 新增 `POST /api/batch-optimize`

**文件**: `src/opticcopilot/api/server.py`
**功能**: 暴露 batch_optimizer 并行多策略优化
```python
@app.post("/api/batch-optimize")
def api_batch_optimize(request: dict):
    from opticcopilot.core.batch_optimizer import run_batch_strategies
    result = run_batch_strategies(request.get("strategies", []))
    return {"ok": True, "data": result}
```

### Task 2.5: 实现 `compare_versions` 工具

**文件**: `src/opticcopilot/tools/optic_tools.py`
**修复**: 替换 STUB 为真实实现，使用 versioning.py 的版本比较功能

- [x] **COMPLETED** — Real implementation compares snapshots, file metadata, and Zemax metrics

---

## Wave 3: Agent 功能增强

---

## Wave 3: Agent 功能增强

### Task 3.1: ReportAgent 接线

**文件**: `src/opticcopilot/api/routes/report.py`
**修复**: 当前直接调 `generate_report` 工具，改为调 `ReportAgent.execute_with_llm()` 获得知识库增强的报告

- [x] **COMPLETED** — ReportAgent.execute_with_llm() called after tool; response includes `enhanced_report`

### Task 3.2: Skills 系统接线

**文件**: `src/opticcopilot/agents/knowledge.py` + `src/opticcopilot/api/server.py`
**功能**: KnowledgeAgent 搜索时额外加载相关 skill 文件作为 context
**新增路由**: `GET /api/skills` — 列出可用技能，`GET /api/skills/{name}` — 获取技能内容

- [x] **COMPLETED** — `_load_skills_context()` added to KnowledgeAgent; `/api/skills` and `/api/skills/{name}` routes added

### Task 3.3: parsers.py 整合

**文件**: `src/opticcopilot/zemax/analysis.py`
**修复**: 让分析函数调用 parsers.py 的标准化解析器（parse_efl, parse_f_number, parse_rms_spot, parse_mtf_data 等），统一输出格式

- [x] **COMPLETED** — parsers imported; `_parse_mtf_result` and `_parse_spot_diagram_result` enhanced; `get_system_metrics()` added

### Task 3.4: PDF 摄入触发

**文件**: `src/opticcopilot/api/server.py`
**新增路由**: `POST /api/ingest` — 上传 PDF → 调用 ingest.py 的 PDF 摄入管道 → 存入向量库

- [x] **COMPLETED** — `/api/ingest` route added with PDF upload + ChromaKnowledgeStore ingestion
```python
@app.post("/api/ingest")
async def api_ingest(file: UploadFile):
    from opticcopilot.knowledge.ingest import ingest_pdf
    result = await ingest_pdf(file)
    return {"ok": True, "entries": result}
```

---

## Wave 4: Zemax 闲置模块暴露

### Task 4.1: 非球面优化 `POST /api/asphere-optimize`

**文件**: `src/opticcopilot/api/server.py`
**功能**: 暴露 asphere_optimizer.py

### Task 4.2: 玻璃优化 `POST /api/glass-optimize`

**功能**: 暴露 glass_optimizer.py — 自动扫描玻璃库，找最佳材料组合

### Task 4.3: 公差分析 `POST /api/tolerancing`

**功能**: 暴露 tolerancing.py — 公差灵敏度分析

### Task 4.4: 热分析 `POST /api/thermal`

**功能**: 暴露 thermal.py — 温度漂移分析

### Task 4.5: 杂散光 `POST /api/stray-light`

**功能**: 暴露 stray_light.py — 鬼像和杂散光分析

### Task 4.6: 多重组态 `POST /api/multi-config`

**功能**: 暴露 multi_config.py — 变焦/多重组态系统

- [x] **COMPLETED** — All 6 Zemax module routes added

---

## Wave 5: 清理 + 构建 + 部署

### Task 5.1: 去重复代码

**文件**: `src/opticcopilot/zemax/materials.py` / `surfaces.py`
**修复**: 合并 `materials.py` 的 `set_glass` 到 `surfaces.py`，`materials.py` 只保留 `get_glass_catalogs` 等查询函数

- [x] **COMPLETED** — `surfaces.py` `set_glass` enhanced with `catalog` param; `materials.py` deduplicated, imports from surfaces

### Task 5.2: 统一 Chat 路由

**文件**: `src/opticcopilot/api/routes/chat.py`
**修复**: `chat()` 函数改为复用 `_chat_stream` 逻辑的同步版本

- [x] **COMPLETED** — `chat()` now runs full 8-agent pipeline; old wrappers removed

### Task 5.3: 使用 Skills 增强 KnowledgeAgent

**文件**: `src/opticcopilot/agents/knowledge.py`
**修复**: `_query_formulation` 阶段加载相关 skill 文件作为 system prompt 的一部分

- [x] **COMPLETED** — `_load_skills_context()` added; skills context prepended to system prompt

### Task 5.4: 构建离线包

```powershell
python build_offline.py --platform win_amd64 --python-version 3.12 --clean-incompatible
```

- [x] **COMPLETED** — Offline package built: `C:\opticcopilot_offline_py312_20260527.zip` (531.5 MB, 208 wheels)

### Task 5.5: 部署 C:\test + 全页面验证

- 解压离线包到 C:\test
- 安装 + 配置
- 启动服务器
- 验证所有新路由: /api/autonomous-design, /api/knowledge, /api/review, /api/batch-optimize, /api/skills, /api/ingest, /api/asphere-optimize, /api/glass-optimize, /api/tolerancing, /api/thermal, /api/stray-light, /api/multi-config

- [x] **COMPLETED** — Deployed to C:\test; all 14 routes verified 200 OK; server running on PID 31976

---

## 执行统计

| Wave | 任务数 | 并行 | 预计耗时 |
|------|--------|------|----------|
| 1 (Chat 流水线) | 2 | NO | ~30min |
| 2 (API 补全) | 5 | YES | ~15min |
| 3 (Agent 增强) | 4 | YES | ~20min |
| 4 (Zemax 暴露) | 6 | YES | ~20min |
| 5 (清理+部署) | 5 | 部分 | ~15min |
| **总计** | **22** | | **~100min** |

---

## 成功标准

### API 端点验证
```bash
# 全部 24 个端点 200 OK
curl http://127.0.0.1:8000/api/chat/stream?message=设计50mmF4镜头  # 8 阶段 SSE
curl -X POST http://127.0.0.1:8000/api/autonomous-design -d '{...}'  # ChiefDesigner
curl -X POST http://127.0.0.1:8000/api/knowledge -d '{"query":"库克三片式"}'  # RAG
curl -X POST http://127.0.0.1:8000/api/review -d '{...}'  # 设计评审
curl -X POST http://127.0.0.1:8000/api/batch-optimize -d '{...}'  # 批量优化
curl http://127.0.0.1:8000/api/skills  # 技能列表
curl -X POST http://127.0.0.1:8000/api/ingest  # PDF 摄入
```

### Agent 调用验证
- [x] 12/12 Agent 全部被实际调用（检查 Python 文件 grep "import.*Agent" "Agent()"）
- [x] 19/19 工具全部可被 Agent/路由调用
- [x] KnowledgeAgent 在每次 Chat 对话中被调用
- [x] ChiefDesigner 可通过 API 触发完整设计流水线
- [x] Skills 系统被 KnowledgeAgent 引用

### 代码清理
- [x] materials.py 去除与 surfaces.py 重复的函数
- [x] compare_versions 工具实现（非 STUB）
- [x] parsers.py 被 analysis.py 实际使用
