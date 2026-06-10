# OpticCopilot 知识库 Agent 集成指南

> 状态：✅ 已集成并测试通过
> 时间：2026-05-26

---

## 集成概览

光学设计知识库已成功集成到 OpticCopilot 的 Agent 系统中，支持：

- **语义搜索**：基于 ChromaDB + ONNX 嵌入的向量检索
- **Agent 调用**：KnowledgeAgent 通过 ToolRegistry 自动搜索和综合
- **RAG 流程**：LLM 生成查询 → 搜索知识库 → LLM 综合回答
- **离线运行**：全部本地模型，无需网络

---

## 架构图

```
User Query
    ↓
KnowledgeAgent
    ↓ (1. LLM 生成搜索查询)
ToolRegistry.call("search_optical_knowledge")
    ↓
optic_tools.search_optical_knowledge()
    ↓
ChromaKnowledgeStore (ONNX MiniLM-L6-v2)
    ↓
273 条知识条目
    ↓
返回相关段落
    ↓ (2. LLM 综合回答)
KnowledgeAgent.execute_with_llm()
    ↓
带引用的结构化回答
```

---

## 组件清单

| 组件 | 文件 | 状态 |
|------|------|------|
| 向量存储 | `opticcopilot.knowledge.store.ChromaKnowledgeStore` | ✅ |
| 语义搜索 | `opticcopilot.knowledge.search.search_knowledge` | ✅ |
| 文档摄入 | `opticcopilot.knowledge.ingest.ingest_markdown` | ✅ |
| 搜索工具 | `opticcopilot.tools.optic_tools.search_optical_knowledge` | ✅ |
| 工具注册 | `opticcopilot.tools.registry.register_all` | ✅ |
| 知识 Agent | `opticcopilot.agents.knowledge.KnowledgeAgent` | ✅ |
| 工具路由 | `opticcopilot.tools.tool_router.ToolRouter` | ✅ |

---

## 知识库内容

| 来源 | 条目数 | 说明 |
|------|--------|------|
| STRUCTURED_KNOWLEDGE.md | 41 | 结构化知识（章节摘要、操作数、策略） |
| FULL_BOOK.md (388页) | 232 | 全书 OCR 文本分块 |
| **总计** | **273** | 覆盖光学设计全领域 |

**知识范围**：
- 适应法、阻尼最小二乘法原理
- ZEMAX 全部操作数使用说明
- 20+ 个镜头设计实例（激光聚焦、显微、摄影、双高斯、非球面）
- 评价函数构造策略
- 玻璃选择方法（模型玻璃、替代玻璃）
- 非球面设计要点

---

## 使用方式

### 方式1：直接调用工具

```python
from opticcopilot.tools.registry import ToolRegistry, register_all

registry = ToolRegistry()
register_all(registry)

result = registry.call(
    "search_optical_knowledge",
    query="双高斯物镜优化策略",
    n_results=5
)

for r in result.data["results"]:
    print(r["content"])
```

### 方式2：通过 ToolRouter

```python
from opticcopilot.tools.tool_router import ToolRouter

router = ToolRouter(registry=registry)
tool_result = router.call(
    "search_optical_knowledge",
    query="三片摄影物镜评价函数",
    n_results=3
)
```

### 方式3：通过 KnowledgeAgent（完整 RAG）

```python
from opticcopilot.agents.knowledge import KnowledgeAgent
from opticcopilot.agents.base import TaskContext
from opticcopilot.core.llm import LLMClient

agent = KnowledgeAgent()
llm_client = LLMClient()

task = TaskContext(
    goal="如何设计一个双高斯摄影物镜？",
    use_llm=True,
    tool_registry=router
)

result = agent.execute_with_llm(task, llm_client)
print(result.final_response)
```

**RAG 流程**：
1. LLM 生成 1-3 个搜索查询
2. 并行搜索知识库
3. LLM 综合搜索结果，生成带引用的回答

---

## 测试验证

运行集成测试：

```bash
python test_knowledge_integration.py
```

**预期输出**：
```
=== Test 1: Tool Registry ===
Total tools: 19
search_optical_knowledge registered: True

=== Test 2: Direct Tool Call ===
Success: True
Results count: 3

=== Test 3: ToolRouter Call ===
Success: True
Results count: 2

=== Test 4: KnowledgeAgent Rule-Based ===
Success: False
Message: I cannot answer this question without searching...

=== All Tests Passed ===
```

---

## 扩展知识库

### 添加新的 Markdown 文档

```python
from opticcopilot.knowledge.store import ChromaKnowledgeStore
from opticcopilot.knowledge.ingest import ingest_markdown

store = ChromaKnowledgeStore()
count = ingest_markdown(
    store,
    "path/to/new_book.md",
    category="optical_design"
)
print(f"Added {count} entries")
```

### 添加 PDF 文档

```python
from opticcopilot.knowledge.ingest import ingest_pdf

count = ingest_pdf(
    store,
    "path/to/paper.pdf",
    category="research"
)
```

---

## 故障排查

| 问题 | 原因 | 解决 |
|------|------|------|
| 搜索结果为空 | 向量库未加载 | 检查 `data/vector_store/` 是否存在 |
| ChromaDB 错误 | sqlite3 版本过低 | `pip install pysqlite3-binary` |
| 工具未找到 | 未注册 | 调用 `register_all(registry)` |
| Agent 返回 fallback | LLM 未启用 | 设置 `task.use_llm=True` |

---

## 文件位置

```
C:\OpticCopilot\
├── data\
│   ├── pdfs\markdown\           # OCR 文本
│   │   ├── FULL_BOOK.md        # 全书合并
│   │   └── STRUCTURED_KNOWLEDGE.md  # 结构化知识
│   └── vector_store\           # ChromaDB 向量库
├── src\opticcopilot\
│   ├── knowledge\              # 知识库模块
│   │   ├── store.py            # ChromaKnowledgeStore
│   │   ├── search.py           # search_knowledge
│   │   └── ingest.py           # 文档摄入
│   ├── agents\                 # Agent 模块
│   │   └── knowledge.py        # KnowledgeAgent
│   └── tools\                  # 工具模块
│       ├── optic_tools.py      # search_optical_knowledge
│       └── registry.py         # 工具注册
└── test_knowledge_integration.py  # 集成测试
```

---

*本文档由 OpticCopilot 系统自动生成。*
