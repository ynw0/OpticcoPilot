# Phase 3 Architecture — Agents, MCP, WebUI

## Overview

Phase 3 adds three major systems to OpticCopilot:

1. **Tool System** — 11 tool functions wrapping existing Zemax/knowledge/reports modules
2. **Agent System** — 3 core agents (Planner, Operator, Analysis) with Protocol-driven orchestration
3. **MCP Server** — stdio-based MCP server exposing 8 tools for AI editors
4. **WebUI** — FastAPI + Jinja2/htmx/Alpine.js + chart.js CDN frontend

## Architecture Diagram

```
User / AI Editor
     |
     |  HTTP (WebUI)          stdio (MCP)
     |     |                      |
     v     v                      v
+---------+---------+    +------------------+
|   FastAPI App     |    |   MCP Server     |
|   (Jinja2/htmx)   |    |   (stdio transport)|
+---------+---------+    +--------+---------+
          |                       |
          v                       v
+---------+---------+    +--------+---------+
|   API Routes      |    |   Tool Registry    |
|   /chat, /design  |    |   (11 tools)       |
+---------+---------+    +--------+---------+
          |                       |
          v                       v
+---------+---------+    +--------+---------+
|   Agents          |    |   Tool Functions   |
|   Planner         |    |   create_lens      |
|   Operator        |    |   analyze_lens     |
|   Analysis        |    |   optimize_lens    |
+---------+---------+    +--------+---------+
          |                       |
          v                       v
+---------+---------+    +--------+---------+
|   Zemax / Reports |    |   Knowledge        |
|   / Knowledge     |    |   / Reports        |
+-------------------+    +--------------------+
```

## Layering Rules

1. **Agents → Tools → Zemax** — Agents never call Zemax directly
2. **MCP → Tools → Zemax** — MCP server uses the same tool registry as agents
3. **WebUI → Agents → Tools** — API routes dispatch to agents, which use tools
4. **No LLM in Phase 3** — Agents are rule-based; LLM deferred to Phase 4+

## Tool Registry

The `ToolRegistry` is the central dispatch mechanism:

- `register(name, func, schema_in, schema_out)` — Register a tool
- `call(name, **kwargs)` — Validate input, call function, validate output
- `register_all(registry)` — Pre-register all 11 tools

All tools return `ToolResult[T]` — a generic success/failure pattern.

## Agents

### PlannerAgent
- **Input**: User goal (string)
- **Logic**: Keyword matching → ordered tool sequence
- **Output**: Plan as list of `{step, tool, args}` dicts

### ZemaxOperatorAgent
- **Input**: Plan + ToolRegistry instance
- **Logic**: Execute each step via `registry.call()`, aggregate results
- **Output**: `{results, success_count, failure_count}`

### AnalysisAgent
- **Input**: Analysis results + optional specs
- **Logic**: Rule-based threshold checking (MTF < 0.3, spot > 2× Airy, etc.)
- **Output**: `{issues, recommendations, summary}`

## MCP Server

- Transport: stdio only (Claude Desktop, Cursor, VSCode, opencode)
- 8 exposed tools (3 internal-only: scan, compare, recommend)
- Uses official `mcp` Python SDK
- Each tool wraps to ToolRegistry internally

## WebUI

- Framework: FastAPI + Jinja2 (server-rendered)
- Frontend: htmx + Alpine.js + chart.js CDN
- No Node.js/npm/build step
- Pages: Chat, Viewer (MTF/Spot), Projects, Report
- Endpoints: `/api/chat`, `/api/design`, `/api/analyze`, `/api/optimize`, `/api/report`

## Settings

New settings classes added to `config/settings.py`:

- `AgentSettings`: planner_strategy, max_retries, timeout_seconds
- `MCPServerSettings`: name, version, transport, log_level
- `WebServerSettings`: host, port, reload, static_dir

All support env var overrides via `OPTICCOPILOT_*` prefix.
