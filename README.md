# OpticCopilot

AI-driven optical engineering copilot for ANSYS Zemax OpticStudio 2024 R2.

## Features

- **Real ZOS-API automation**: Local Windows PowerShell/Python direct connection to OpticStudio.
- **Natural-language lens workflow**: Parse requirements, plan a lens, build it, optimize it, analyze it, and report the result.
- **Analysis and reports**: MTF, spot, ray fan, DOE scans, Markdown/HTML/PDF reporting.
- **Knowledge base**: Optical design documents, Zemax samples, glass catalogs, and lens cases.
- **Web and CLI**: FastAPI/Jinja UI, MCP stdio server, and command-line smoke tests.

## Architecture

```text
AI -> Tool/CLI -> OpticCopilot -> ZOS-API -> Zemax OpticStudio
```

All Zemax operations go through ZOS-API from the local Windows process. If
Zemax is unavailable, the system must fail clearly instead of returning fake
optical results.

## Installation

Requires Python 3.11+ and a licensed Windows installation of ANSYS Zemax
OpticStudio. The default tested path is:

```text
C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio
```

```powershell
pip install -e ".[dev,zemax,knowledge,web,report,llm]"
python -m opticcopilot check-env
python -m opticcopilot connect --mode standalone
```

For live GUI debugging, open OpticStudio, enable Programming > Interactive
Extension, then run:

```powershell
python -m opticcopilot connect --mode interactive
```

See [ZOS-API Usage Matrix](docs/ZOSAPI_USAGE_MATRIX.md) for when to use each
ZOS-API surface.
See [Single Machine Setup](docs/SINGLE_MACHINE_SETUP.md) for the complete
Windows workflow.

## Quick Start

```python
from opticcopilot.zemax.connection import ZemaxConnection

conn = ZemaxConnection()
conn.connect(mode="standalone")
system = conn.new_system()
conn.disconnect()
```

## Development

```powershell
python -m compileall src
python -m pytest tests\unit\test_lens_ops_error_paths.py -q -o addopts=
python -m pytest tests\integration -q -m integration
.\scripts\run_ci.ps1
```

To add a reusable real Zemax starting point, follow
[Adding Starting-Point Templates](docs/添加初始结构模板.md).

Integration tests require Windows, pythonnet, OpticStudio, and a valid ZOS-API
license. Interactive Extension tests additionally require a running GUI instance
that is already listening for extension connections.

Legacy unit tests are not acceptance evidence for optical behavior. Any design,
analysis, optimization, or report metric must come from real ZOS-API integration
tests or from a real user-supplied lens file.

## Project Structure

```text
src/opticcopilot/
  agents/        # Planner, designer, operator, analysis, report agents
  core/          # Domain types, protocols, loops, orchestration
  zemax/         # ZOS-API connection, system, analysis, optimization wrappers
  tools/         # Local tool registry and schemas
  reports/       # Report generation
  knowledge/     # Ingestion and retrieval
  config/        # Settings
```

## Roadmap

**Phase 1 - MVP**: ZOS-API wrapper, system manipulation, MTF/spot analysis, merit functions, local optimization, Markdown reports.

**Phase 2 - Knowledge Base**: PDF ingestion, vector search, Zemax samples, glass catalogs, lens cases, skills.

**Phase 3 - Agents/MCP/WebUI**: ToolRouter, LLM agents, MCP stdio server, FastAPI/Jinja web UI.

**Phase 4 - LLM + DOE**: litellm function calling, explicit LLM failure surfacing, DOE scanning, version control, SSE chat.

**Phase 5 - Local ZOS-API Runtime**: Windows PowerShell/Python direct execution, standalone and Interactive Extension validation.

**Phase 6 - Report System**: HTML/PDF reports, charts, self-contained output.
