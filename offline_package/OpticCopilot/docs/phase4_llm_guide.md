# Phase 4 LLM Agent Guide

This guide covers LLM setup, model configuration, and the multi-agent orchestration layer introduced in Phase 4.

---

## 1. API Key Setup

OpticCopilot uses [litellm](https://docs.litellm.ai/) as its universal LLM client. It supports OpenAI, Anthropic, Azure, and any OpenAI-compatible endpoint (including vLLM).

### OpenAI

```bash
export OPENAI_API_KEY="sk-..."
```

### Anthropic

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
```

### Azure OpenAI

```bash
export AZURE_API_KEY="..."
export AZURE_API_BASE="https://your-resource.openai.azure.com"
```

### vLLM / Local Endpoint

No API key is required for local vLLM servers. Set the base URL instead:

```bash
export OPTICCOPILOT_LLM__API_BASE="http://localhost:8000/v1"
```

All keys can also be placed in a `.env` file at the project root. `pydantic-settings` loads them automatically on first use.

---

## 2. Model Selection

### Global Default Model

The default model is configured via environment variables and applies to all agents unless overridden.

```bash
OPTICCOPILOT_LLM__PROVIDER=openai
OPTICCOPILOT_LLM__MODEL=gpt-4o
OPTICCOPILOT_LLM__TEMPERATURE=0.1
OPTICCOPILOT_LLM__MAX_TOKENS=4096
OPTICCOPILOT_LLM__TIMEOUT=60
```

Valid `provider` values match litellm conventions: `openai`, `anthropic`, `azure`, `ollama`, `vllm`, etc.

### Per-Agent Override

You can assign different models to specific agents. This is useful when you want a powerful model for planning and a cheaper one for review.

```bash
OPTICCOPILOT_LLM__AGENT_OVERRIDES='{"planner": "gpt-4o", "review": "gpt-4o-mini"}'
```

The override is read at runtime by `LLMSettings` in `src/opticcopilot/config/settings.py`. Agents that implement `LLMAgentProtocol` can query the override before calling the LLM:

```python
from opticcopilot.config.settings import get_settings

settings = get_settings().llm
agent_name = "planner"
model = settings.agent_overrides.get(agent_name, settings.model)
```

### Test Model

A separate lightweight model is used for automated tests:

```bash
OPTICCOPILOT_LLM__TEST_MODEL=gpt-4o-mini
```

---

## 3. vLLM Configuration

[vLLM](https://docs.vllm.ai/) is a high-throughput inference engine for running local or self-hosted LLMs. OpticCopilot works with any vLLM server exposing an OpenAI-compatible API.

### Starting a vLLM Server

```bash
python -m vllm.entrypoints.openai.api_server \
  --model meta-llama/Llama-3.1-8B-Instruct \
  --port 8000 \
  --tensor-parallel-size 1
```

### Pointing OpticCopilot to vLLM

```bash
export OPTICCOPILOT_LLM__PROVIDER=openai
export OPTICCOPILOT_LLM__API_BASE=http://localhost:8000/v1
export OPTICCOPILOT_LLM__MODEL=meta-llama/Llama-3.1-8B-Instruct
```

### Function-Calling Compatibility

Not all vLLM models support native function calling. `LLMClient` detects this at runtime via `litellm.supports_function_calling()`. When function calling is unavailable, OpticCopilot falls back to a prompt-based JSON approach:

1. A system message is injected with tool descriptions.
2. The LLM is instructed to respond with a JSON object containing a `tool_calls` array.
3. `LLMClient` parses the JSON and extracts tool calls from the content.

This is a compatibility transport, not a design fallback. If the model cannot
return parseable tool calls, or if required optical inputs are missing, the
pipeline must return a clarification/error state. It must not silently switch to
hardcoded design rules and continue as though an AI-planned design succeeded.

### Example: Complete vLLM `.env`

```bash
OPTICCOPILOT_LLM__PROVIDER=openai
OPTICCOPILOT_LLM__MODEL=meta-llama/Llama-3.1-8B-Instruct
OPTICCOPILOT_LLM__API_BASE=http://localhost:8000/v1
OPTICCOPILOT_LLM__API_KEY=none
OPTICCOPILOT_LLM__TEMPERATURE=0.1
OPTICCOPILOT_LLM__MAX_TOKENS=4096
OPTICCOPILOT_LLM__TIMEOUT=120
```

---

## 4. Agent Pipeline Overview

Phase 4 introduces a multi-agent orchestration layer. Each agent is responsible for a specific optical engineering task. The `AgentOrchestrator` chains them together sequentially, passing results from one agent to the next.

### Architecture

```
+----------------+     +------------------+     +------------------+
|   User Input   | --> |  PlannerAgent    | --> | LensArchitectAgent|
+----------------+     |  (decompose goal)|     |  (design system)  |
                       +------------------+     +------------------+
                                                        |
                       +------------------+            v
                       |  ReviewAgent     | <-- +------------------+
                       |  (validate)      |     | OptimizationAgent |
                       +------------------+     |  (optimize)       |
                                |               +------------------+
                                v                      |
                       +------------------+            v
                       |  ReportAgent     | <-- +------------------+
                       |  (generate docs) |     |  AnalysisAgent    |
                       +------------------+     |  (run MTF/spot)   |
                                               +------------------+
                                                        |
                                                        v
                                               +------------------+
                                               | ZemaxOperatorAgent |
                                               |  (execute in      |
                                               |   OpticStudio)     |
                                               +------------------+
                                                        |
                                                        v
                                               +------------------+
                                               | KnowledgeAgent     |
                                               |  (RAG lookup)      |
                                               +------------------+
```

### Agent Responsibilities

| Agent | Role | Protocol |
|-------|------|----------|
| `PlannerAgent` | Decomposes user goals into ordered tool execution plans | `LLMAgentProtocol` |
| `LensArchitectAgent` | Designs initial lens systems from specifications | `LLMAgentProtocol` |
| `ZemaxOperatorAgent` | Executes Zemax operations (surfaces, materials, fields) | `AgentProtocol` |
| `OptimizationAgent` | Runs local and global optimization | `LLMAgentProtocol` |
| `AnalysisAgent` | Runs MTF, spot diagram, and ray fan analyses | `LLMAgentProtocol` |
| `KnowledgeAgent` | Retrieves optical engineering knowledge from the vector store | `LLMAgentProtocol` |
| `ReportAgent` | Generates Markdown reports from analysis results | `LLMAgentProtocol` |
| `ReviewAgent` | Validates designs against constraints and best practices | `LLMAgentProtocol` |

### Data Flow

1. The user provides a goal (e.g., "Design a 50mm f/2 lens").
2. `PlannerAgent` decomposes the goal into a sequence of tool calls.
3. Each subsequent agent receives the previous agent's result data in its `TaskContext` under the `previous_result` key.
4. Each agent's `execute()` method checks `task.use_llm` (default `True`) and routes to `execute_with_llm()` for LLM-powered reasoning. If the LLM is unavailable, returns no usable plan, or produces unparseable tool calls, the agent must surface an explicit degraded/error result for user confirmation. The orchestrator aggregates all outputs into a single `AgentResult` and must not treat silent rule-based substitution as success.

---

## 5. Orchestrator Usage

### Basic Sequential Workflow

```python
from opticcopilot.agents import (
    AgentOrchestrator,
    PlannerAgent,
    LensArchitectAgent,
    ZemaxOperatorAgent,
    AnalysisAgent,
    ReportAgent,
)
from opticcopilot.agents.base import TaskContext
from opticcopilot.core.llm import LLMClient

# Define the workflow
agents = [
    ("planner", PlannerAgent()),
    ("architect", LensArchitectAgent()),
    ("operator", ZemaxOperatorAgent()),
    ("analysis", AnalysisAgent()),
    ("report", ReportAgent()),
]

orchestrator = AgentOrchestrator(agents=agents)

# Create the initial task
task = TaskContext(
    goal="Design a 50mm f/2 Cooke triplet",
    constraints={"max_elements": 3, "wavelength": 0.587},
    context={},
)

# Execute with an LLM client
llm_client = LLMClient()
result = orchestrator.execute(task, llm_client=llm_client)

print("Success:", result.success)
print("Data keys:", list(result.data.keys()))
print("Messages:", result.messages)
```

### Failure Handling

The orchestrator supports two failure modes via the `on_failure` config:

```python
# Abort on first failure (default)
orchestrator = AgentOrchestrator(
    agents=agents,
    config={"on_failure": "abort"},
)

# Skip failed agents and continue
orchestrator = AgentOrchestrator(
    agents=agents,
    config={"on_failure": "skip"},
)
```

### Without LLM

When `llm_client=None`, optical design and optimization agents may only perform
non-optical bookkeeping or return an explicit error/clarification result. They
must not invent a lens prescription, merit function, or analysis result from
rules. To run a deliberately non-LLM administrative task, set `task.use_llm =
False` and keep it outside the Zemax design/optimization path:

```python
# Explicit non-LLM administrative execution, no optical design substitution
task = TaskContext(goal="...", use_llm=False)
result = orchestrator.execute(task)
```

### Inspecting Results

The `AgentResult` contains aggregated data from all agents:

```python
result = orchestrator.execute(task, llm_client=llm_client)

# Check overall success
if result.success:
    # Access per-agent data
    plan = result.data["planner"]["plan"]
    report = result.data["report"]["markdown"]

# Inspect errors and messages
for error in result.errors:
    print("Error:", error)
for message in result.messages:
    print("Message:", message)
```

### Logging

The orchestrator and all agents use `structlog` for structured logging. Each step emits `agent_start`, `agent_complete`, and `orchestrator_complete` events with timing and success information.

```python
import structlog

logger = structlog.get_logger()
logger.info("custom_event", workflow="design", goal=task.goal)
```

---

## Summary

Phase 4 adds a fully configurable LLM layer to OpticCopilot. You can use commercial APIs (OpenAI, Anthropic), self-hosted models via vLLM, or a mix of both. The multi-agent pipeline decomposes complex optical design tasks into manageable steps, and any missing LLM capability or missing optical input must be reported explicitly before real Zemax work continues.
