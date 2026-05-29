# OpticCopilot Architecture Overview

A one-page guide to the OpticCopilot system for new contributors.

---

## System Diagram

```
+------------------------------------------------------------------+
|                           USER LAYER                              |
|  +----------------+  +----------------+  +--------------------+ |
|  |   Web Browser  |  |  AI Editor     |  |   CLI / Scripts    | |
|  |  (Chat/Viewer) |  | (Cursor/VSCode)|  |  (opticcopilot)    | |
|  +--------+-------+  +--------+-------+  +----------+---------+ |
|           |                  |                   |              |
+-----------|------------------|-------------------|--------------+
            |                  |                   |
            | HTTP             | stdio (MCP)       | Python API
            v                  v                   v
+-----------+------------------+-------------------+--------------+
|                         API LAYER                                 |
|  +--------------------+  +----------------------------------+  |
|  |   FastAPI Server   |  |        MCP Server (stdio)        |  |
|  |  (Jinja2 + htmx)  |  |   (8 tools for AI editors)       |  |
|  +--------+-----------+  +----------------+------------------+  |
|           |                               |                     |
+-----------|-------------------------------|---------------------+
            |                               |
            v                               v
+-----------+-------------------------------+---------------------+
|                        AGENT LAYER                                |
|  +--------------------+  +----------------------------------+  |
|  | AgentOrchestrator  |  |  8 LLM Agents (litellm)        |  |
|  |  (plan dispatch)   |  |  Planner, Operator, Analysis   |  |
|  +--------+-----------+  |  LensArchitect, Optimization   |  |
|           |              |  Knowledge, Report, Review     |  |
+-----------|--------------+----------------------------------+
            |
            v
+-----------+-----------------------------------------------------+
|                         TOOL LAYER                                |
|  +--------------------+  +----------------------------------+  |
|  |   ToolRouter       |  |  19 Tools                        |  |
|  | (local vs remote)  |  |  12 Zemax ops + 7 local ops      |  |
|  +--------+-----------+  +----------------------------------+  |
|           |                                                      |
+-----------|------------------------------------------------------+
            |
            +----------------+----------------+
            |                                 |
            v                                 v
+-----------+------------+    +-------------+-------------+
|    LOCAL TOOLS         |    |      REMOTE TOOLS         |
|  (in-process)          |    |  (MCP SSE → Windows)      |
|  - Knowledge queries    |    |  - Lens create/modify     |
|  - Report generation    |    |  - Analysis (MTF/Spot)    |
|  - Snapshot/versioning  |    |  - Optimization           |
|                        |    |  - Material lookup        |
+-----------+------------+    +-------------+-------------+
            |                                 |
            v                                 v
+-----------+------------+    +-------------+-------------+
|   ChromaDB / WeasyPrint |    |   Windows Worker (SSE)    |
|   Matplotlib / Jinja2   |    |   +------------------+    |
|                         |    |   |  ZemaxConnection |    |
|                         |    |   |  (singleton)     |    |
|                         |    |   +--------+---------+    |
|                         |    |            |              |
|                         |    |            v              |
|                         |    |   +--------+---------+    |
|                         |    |   |   ZOS-API (COM)  |    |
|                         |    |   +--------+---------+    |
|                         |    |            |              |
+-----------+-------------+    +------------|--------------+
            |                                 |
            v                                 v
+-----------+-------------+    +-------------+-------------+
|   Knowledge Base /       |    |   ANSYS Zemax             |
|   Reports / Snapshots     |    |   OpticStudio 2024 R2     |
+--------------------------+    +---------------------------+
```

---

## Data Flow: Chat Message

```
User Message
     |
     v
+---------+---------+
|  WebUI  |  MCP    |
|  (htmx) |  (stdio)|
+---------+---------+
     |
     v
+---------+---------+
|  AgentOrchestrator |
|  (plan dispatch)   |
+---------+---------+
     |
     v
+---------+---------+
|  PlannerAgent      |
|  (LLM → tool plan) |
+---------+---------+
     |
     v
+---------+---------+
|  ZemaxOperatorAgent|
|  (execute plan)    |
+---------+---------+
     |
     v
+---------+---------+
|  ToolRouter        |
|  (local / remote)  |
+---------+---------+
     |
     +--------+----------------+
     |                         |
     v                         v
+---------+---------+  +---------+---------+
|  Local Tools       |  |  Remote Tools     |
|  (knowledge/report)|  |  (Zemax ops)      |
+---------+---------+  +---------+---------+
     |                         |
     v                         v
+---------+---------+  +---------+---------+
|  ChromaDB / PDF    |  |  Windows Worker   |
|                    |  |  → ZOS-API → Zemax|
+--------------------+  +-------------------+
```

---

## Module List

| Module | Description |
|--------|-------------|
| `core/` | Domain types (`LensSurface`, `MTFResult`) and Protocol interfaces for mock-friendly testing |
| `zemax/` | ZOS-API integration layer — connection, system, surfaces, fields, analysis, optimization |
| `tools/` | 19 tool functions and `ToolRouter` for dispatching local vs remote execution |
| `agents/` | 8 LLM agents + `AgentOrchestrator` for planning, operation, analysis, and review |
| `api/` | FastAPI web server and MCP stdio server exposing the same tool layer |
| `web/` | Jinja2 templates, htmx/Alpine.js frontend, static assets |
| `reports/` | Markdown/HTML/PDF report generation via Jinja2 and WeasyPrint |
| `knowledge/` | ChromaDB vector store for optical engineering knowledge retrieval |
| `worker/` | Windows SSE server that bridges remote tool calls into ZOS-API |
| `config/` | Pydantic-settings configuration with `.env` support |
| `skills/` | OpenCode-style Markdown skill files for structured workflows |

---

## Technology Stack

| Layer | Technology | Version |
|-------|-----------|---------|
| Runtime | Python | 3.11 |
| Web Framework | FastAPI | latest |
| Templating | Jinja2 | latest |
| Frontend | htmx | 2.0.4 |
| Frontend | Alpine.js | 3.14.8 |
| Charts | Chart.js | 4.4.7 |
| LLM Client | litellm | latest |
| Vector DB | ChromaDB | latest |
| PDF Generation | WeasyPrint | latest |
| Plotting | Matplotlib | latest |

---

## Key Design Decisions

1. **Protocol-based interfaces** — `core/protocols.py` defines `ZemaxConnectionProtocol`, `ZemaxSystemProtocol`, etc. All agents and tools depend on protocols, not concrete ZOS-API classes, enabling full mock-based unit testing on Linux.

2. **Singleton ZOS-API connection** — `ZemaxConnection` is a per-process singleton (`__new__` pattern) that manages pythonnet initialization, codec registration, and COM reference cleanup. This prevents double-initialization crashes and ensures orderly shutdown.

3. **Mock-friendly dual paths** — Every Zemax tool checks for a mock implementation (`run_mtf`, `run_spot_diagram`, etc.) on the system object before falling back to real ZOS-API calls. This allows the entire agent pipeline to run without Zemax installed.

4. **Structured error responses** — All tools return `ToolResult[T]` (success/failure with typed payload). Failures carry `StructuredError` with `error_type`, `message`, and `suggestion`, enabling agents to retry or escalate gracefully.

5. **Remote tool execution** — The `ToolRouter` splits 12 Zemax-related tools to a Windows Worker over MCP SSE, while 7 knowledge/report tools stay in-process. This lets the Dockerized web API run on Linux while Zemax stays on Windows.

---

## Deployment Topology

```
+-----------------------------------------------------------+
|                      Docker Host (Linux)                   |
|  +-----------------------------------------------------+  |
|  |  opticcopilot container                              |  |
|  |  - FastAPI on :8000                                  |  |
|  |  - MCP stdio server                                  |  |
|  |  - ChromaDB volume: /app/data/chroma                 |  |
|  |  - Snapshot volume: /app/data/snapshots              |  |
|  +----------------+------------------------------------+  |
|                   |                                       |
|                   | HTTP SSE (port 8001)                  |
+-----------------------------------------------------------+
                    |
                    v
+-----------------------------------------------------------+
|                    Windows Host                            |
|  +-----------------------------------------------------+  |
|  |  Zemax Worker (Python SSE server)                    |  |
|  |  - Receives tool calls from Docker container         |  |
|  |  - Executes via ZOS-API → OpticStudio 2024 R2      |  |
|  +-----------------------------------------------------+  |
+-----------------------------------------------------------+
```

---

## Quick Links

- Detailed architecture: [`architecture.md`](architecture.md)
- Phase 3 (Agents, MCP, WebUI): [`phase3_architecture.md`](phase3_architecture.md)
- Phase 4 (LLM setup): [`phase4_llm_guide.md`](phase4_llm_guide.md)
- Phase 5 (Docker + Windows Worker): [`phase5_deployment_guide.md`](phase5_deployment_guide.md)
- API reference: [`API_REFERENCE.md`](API_REFERENCE.md)
