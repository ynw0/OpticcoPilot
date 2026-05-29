# OpticCopilot

AI-driven optical engineering copilot for ANSYS Zemax OpticStudio 2024 R2.

## Features

- **Chat UI with SSE** — Real-time streaming chat interface with Server-Sent Events
- **Chart.js viewer** — Interactive optical data visualization in the browser
- **Project management** — Organize and manage optical design projects
- **Report generation** — Export reports in Markdown, HTML, and PDF formats
- **Dark/light theme** — Toggle between dark and light UI themes
- **Lens design form** — Structured lens design input and editing
- **.zmx file upload** — Import Zemax OpticStudio files directly

## Architecture

```
AI → Tool/CLI → OpticCopilot → ZOS-API → Zemax OpticStudio
```

All operations go through ZOS-API. No GUI automation.

## Installation

**Requires Python >= 3.11**

```bash
# Core + dev tools
pip install -e ".[dev]"

# Knowledge base (Zemax integration)
pip install -e ".[knowledge]"

# Web API + MCP server
pip install -e ".[web]"
```

## Docker Quick Start

For production deployment with Docker and a Windows Zemax Worker:

```bash
# Build and start the web API container
docker compose up -d

# Verify the API is responding
curl http://localhost:8000/
# Expected: {"status":"ok"}
```

Then set up the Windows Worker (requires Windows with Zemax OpticStudio):

```powershell
# In PowerShell as Administrator
.\scripts\install_worker_service.ps1
```

See the full [Phase 5 Deployment Guide](docs/phase5_deployment_guide.md) for prerequisites, network configuration, and troubleshooting.

## Quick Start

```bash
# Install with web and report extras, then start the server
pip install -e ".[web,report]" && opticcopilot serve
```

```python
from opticcopilot.zemax.connection import ZemaxConnection

conn = ZemaxConnection()
conn.connect(mode="standalone")
```

## Development

```bash
# Run unit tests (no Zemax needed)
pytest tests/unit/ -v

# Run integration tests (requires Windows + Zemax)
pytest tests/integration/ -m integration -v

# Type checking
mypy src/opticcopilot/ --strict

# Linting
ruff check src/opticcopilot/
```

## Project Structure

```
src/opticcopilot/
  core/          # Domain types and protocols
  zemax/         # ZOS-API integration
  reports/       # Report generation
  config/        # Settings and configuration
```

## Roadmap

**Phase 1 — MVP**: ZOS-API wrapper, system manipulation, MTF/Spot analysis, merit functions, local optimization, Markdown reports, Cooke Triplet example

**Phase 2 — Knowledge Base**: Docling PDF ingestion + Markdown, Chroma ONNX vector store, semantic search, 5→8 lens case library, 4→7 skills

**Phase 3 — Agents/MCP/WebUI**: 19 tools + ToolRouter, 8 LLM agents with orchestrator, MCP stdio server, FastAPI server with Jinja2+htmx+Alpine.js+Chart.js WebUI

**Phase 4 — LLM + DOE**: litellm integration with function calling, all 8 agents LLM-powered with rule-based fallback, DOE parameter scanning (5 types), version control, SSE streaming chat

**Phase 5 — Docker + Worker**: Multi-stage Docker build, docker-compose, Windows Zemax Worker via MCP SSE request queue

**Phase 6 — Report System**: HTML/PDF via Jinja2+WeasyPrint, 3 embedded matplotlib charts (MTF/spot/field curvature), self-contained output, format routing
