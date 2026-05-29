# OpticCopilot Architecture

This document describes the system architecture, module responsibilities, data flow, and key design decisions behind OpticCopilot.

---

## System Architecture Diagram

```
+-------------------------------------------------------------------------+
|                              USER LAYER                                  |
|  +------------------+  +------------------+  +------------------------+ |
|  |   CLI Commands   |  |  Python Scripts  |  |      AI Agents       | |
|  +--------+---------+  +--------+---------+  +-----------+------------+ |
|           |                     |                        |              |
+-----------|---------------------|------------------------|--------------+
            |                     |                        |
            v                     v                        v
+-------------------------------------------------------------------------+
|                             TOOL LAYER                                   |
|  +------------------+  +------------------+  +------------------------+ |
|  |    CLI Router    |  |  Tool Schemas    |  |     MCP Server       | |
|  |   (cli.py)       |  |  (tools/)        |  |   (api/mcp_server.py)  | |
|  +--------+---------+  +--------+---------+  +-----------+------------+ |
|           |                     |                        |              |
+-----------|---------------------|------------------------|--------------+
            |                     |                        |
            +---------------------+------------------------+
                                  |
                                  v
+-------------------------------------------------------------------------+
|                          OPTICCOPILOT CORE                               |
|  +------------------+  +------------------+  +------------------------+ |
|  |   Connection     |  |  System Builder    |  |  Analysis Engine      | |
|  |   (connection.py) |  |  (system.py)       |  |  (analysis.py)        | |
|  +--------+---------+  +--------+---------+  +-----------+------------+ |
|  +------------------+  +------------------+  +------------------------+ |
|  |   Optimization   |  |  Merit Builder     |  |  Report Generator     | |
|  |   (optimizer.py)  |  |  (merit.py)        |  |  (generator.py)       | |
|  +--------+---------+  +--------+---------+  +-----------+------------+ |
|  +------------------+  +------------------+  +------------------------+ |
|  |   Parsers        |  |  Env Detection     |  |  Settings / Config    | |
|  |   (parsers.py)   |  |  (env_detection.py)|  |  (config/settings.py) | |
|  +------------------+  +------------------+  +------------------------+ |
|           |                     |                        |              |
+-----------|---------------------|------------------------|--------------+
            |                     |                        |
            +---------------------+------------------------+
                                  |
                                  v
+-------------------------------------------------------------------------+
|                            ZOS-API LAYER                                 |
|                    +------------------------+                             |
|                    |    pythonnet / CLR     |                             |
|                    |  (ZOSAPI.dll, ZOSAPI_Interfaces.dll)                 |
|                    +-----------+------------+                             |
|                                |                                        |
+--------------------------------|----------------------------------------+
                                 |
                                 v
+-------------------------------------------------------------------------+
|                          ZEMAX OPTICSTUDIO                               |
|                    ANSYS Zemax OpticStudio 2024 R2                       |
+-------------------------------------------------------------------------+
```

---

## Module Descriptions

### `core/`

The foundation of the project. `core` contains domain types and protocol definitions that are imported by all other modules. It has no dependencies on Zemax-specific code, which means it can be imported and used on any platform.

- **`types.py`**: Pydantic models for `LensSurface`, `MTFResult`, `SpotDiagramResult`, `AnalysisResult`, `OptimizationResult`, and `MeritFunctionConfig`. These types enforce structured data across the entire pipeline.
- **`protocols.py`**: Python `Protocol` interfaces for `ZemaxConnectionProtocol`, `ZemaxSystemProtocol`, `ZemaxAnalysisProtocol`, and `ZemaxOptimizationProtocol`. These protocols allow mock implementations in unit tests without requiring real Zemax connections.
- **`logging_config.py`**: Sets up `structlog` with consistent JSON-style logging across the application.

### `zemax/`

The Zemax integration layer. This is the only part of the codebase that touches ZOS-API and pythonnet. Every module in this package lazily imports `ZOSAPI` so that the rest of the application can be imported on Linux without import errors.

- **`connection.py`**: Singleton connection manager (`ZemaxConnection`). Handles process lifecycle, pythonnet codec registration, and COM reference cleanup. Supports standalone mode today; interactive extension mode is planned.
- **`system.py`**: System-level operations: setting aperture, units, title, and retrieving system data summaries.
- **`surfaces.py`**: Insert, delete, and modify lens surfaces (radius, thickness, conic, asphere, semi-diameter).
- **`fields.py`**: Configure field points (equal-area, equal-angle, or custom).
- **`wavelengths.py`**: Set design wavelengths and primary wavelength index.
- **`aperture.py`**: Aperture-type helpers and validation.
- **`materials.py`**: Glass catalog lookups and material assignment.
- **`analysis.py`**: High-level analysis runners for MTF, spot diagram, and ray fan. Each runner has a mock-friendly path (checks for `run_mtf` / `run_spot_diagram` / `run_ray_fan` on the system object) and a real ZOS-API path.
- **`optimizer.py`**: Local optimization (Damped Least Squares) and Hammer (global) optimization wrappers.
- **`merit.py` / `merit_templates.py`**: Build merit functions from JSON templates with user-supplied constraints (EFL, F-number, TTL, distortion, etc.).
- **`parsers.py`**: Extract scalar metrics from Zemax analysis results (EFL, F-number, RMS spot, MTF values, distortion).
- **`env_detection.py`**: Detects OpticStudio installation path, ZOS-API DLL availability, pythonnet version, .NET runtime, and license status. Returns a structured report.
- **`exceptions.py`**: Custom exception hierarchy (`ZemaxConnectionError`, `ZemaxSystemError`, `ZemaxAnalysisError`).
- **`enums.py` / `compat.py` / `codecs.py`**: Enum mappings, version compatibility shims, and pythonnet codec registration helpers.

### `reports/`

- **`generator.py`**: Converts analysis results and optimization history into Markdown, HTML, or PDF reports. HTML generation uses Jinja2 templates; PDF generation uses WeasyPrint. Reports include system parameters, MTF tables, spot diagram summaries, field curvature data, optimization history, and a recommendations section.
- **`charts.py`**: Generates 3 matplotlib chart types: MTF curves, spot diagrams, and field curvature plots. Charts are embedded as base64 images in HTML and PDF reports.

### `config/`

- **`settings.py`**: Pydantic-settings configuration with environment variable support (`OPTICCOPILOT_*` prefix). Includes nested `ZemaxSettings` for connection timeout, installation path, and mode.

### `tools/`

JSON-schema tool definitions and implementations for AI agent consumption. 19 tools cover system creation, file I/O, analysis, optimization, merit-function building, parameter scanning, snapshot management, report generation, and knowledge retrieval. The `ToolRouter` dispatches tool calls by name and validates inputs against Pydantic schemas.

### `agents/`

Multi-agent orchestration layer with 8 specialized agents: Planner, Lens Architect, Zemax Operator, Optimization Agent, Analysis Agent, Knowledge Agent, Report Agent, and Review Agent. Each agent inherits from a base class and executes against a `TaskContext` with LLM-primary execution and automatic rule-based fallback. An `Orchestrator` coordinates the full pipeline from planning to review. When an LLM client is unavailable or fails, agents fall back to deterministic rule-based logic without interrupting the pipeline.

### `api/`

Web API and MCP server layer.
- **`mcp_server.py`**: MCP stdio server exposing OpticCopilot tools to MCP-compatible clients.
- **`server.py`**: FastAPI application serving 6 HTML pages (index, design, chat, viewer, projects, report) and 14 API endpoints for chat, design, analysis, optimization, reporting, project management, file upload, and SSE streaming.

### `web/`

Frontend templates and static assets. Jinja2 templates use htmx for dynamic updates, Alpine.js for reactive components, and Chart.js for data visualization. Supports dark and light themes. 5 content pages provide the main user interface.

---

## Data Flow

A typical end-to-end workflow looks like this:

```
User Input
    |
    v
+---------------------------------------------------+
| CLI parses command (opticcopilot analyze ...)     |
+---------------------------------------------------+
    |
    v
+---------------------------------------------------+
| Connection manager verifies or establishes        |
| Zemax connection (singleton, standalone mode)      |
+---------------------------------------------------+
    |
    v
+---------------------------------------------------+
| System operations load or create a .zmx file      |
| (aperture, wavelengths, fields, surfaces)          |
+---------------------------------------------------+
    |
    v
+---------------------------------------------------+
| Analysis engine runs MTF / spot / ray fan         |
| via ZOS-API and parses results into typed models   |
+---------------------------------------------------+
    |
    v
+---------------------------------------------------+
| Report generator produces Markdown summary        |
+---------------------------------------------------+
    |
    v
+---------------------------------------------------+
| Results returned to user (stdout or file)         |
+---------------------------------------------------+
```

For optimization workflows, the analysis step is preceded by a merit-function build and an optimization run, and the report includes before/after comparisons.

---

## Key Design Decisions

### 1. LLM-Primary Agent Execution with Rule-Based Fallback

Each agent in the multi-agent layer uses LLM-powered execution as its primary path. When `use_llm=True` (the default), agents call `execute_with_llm()` which routes to a configured LLM via `LLMClient`. If the LLM is unavailable, misconfigured, or the call fails, agents automatically fall back to deterministic rule-based logic via `execute()`. This means:

- Agents produce LLM-generated reasoning and recommendations when an LLM is available.
- The pipeline remains functional without network access or API keys.
- Each agent exposes the same `AgentResult` interface regardless of which path was taken.

### 2. Protocol-Based Interfaces

All major Zemax operations are defined as Python `Protocol` classes in `core/protocols.py`. This allows:

- **Mock testing**: Unit tests provide lightweight mock objects that satisfy the protocol without importing pythonnet or ZOS-API.
- **Future extensibility**: Alternative backends (e.g., a remote Zemax worker over HTTP) can implement the same protocols.
- **Type safety**: `mypy --strict` checks that implementations match the protocol signatures.

### 3. Singleton Connection

`ZemaxConnection` is a singleton per Python process. ZOS-API standalone applications are expensive to create and should not be duplicated. The singleton pattern ensures:

- Only one OpticStudio process is launched per script.
- Connection state is globally consistent.
- Cleanup (closing the application and releasing COM references) happens via `weakref.finalize` to prevent zombie processes.

### 4. Lazy Python.NET Imports

Every module that needs `ZOSAPI` or `clr` imports it inside functions or `try/except` blocks rather than at the top level. This means:

- `import opticcopilot` works on Linux and macOS.
- Unit tests on CI runners do not fail because pythonnet is missing.
- The only code path that fails on non-Windows is the actual `connect()` call, which raises `ZemaxConnectionError` with a clear message.

### 5. Mock-Friendly Analysis Paths

Each analysis runner (`run_mtf`, `run_spot_diagram`, `run_ray_fan`) first checks whether the incoming system object already has a matching method (as mocks do). If so, it uses that method. Otherwise it falls back to the real ZOS-API path. This removes the need for complex patching in unit tests.

### 6. Structured Logging

All modules use `structlog` with contextual key-value logging. Logs are readable in development and can be serialized to JSON in production. Every significant operation (connect, open, save, analyze, optimize) emits an info-level log with relevant parameters.

### 7. Pydantic Types for Cross-Module Contracts

Analysis results, optimization results, and lens surfaces are all Pydantic models. This guarantees validation, clean serialization to JSON, and clear type signatures across the connection / analysis / report pipeline.

---

## File Structure Map

```
src/opticcopilot/
|-- __init__.py                  # Package version
|-- __main__.py                  # python -m opticcopilot
|-- cli.py                       # Argument parser and subcommand handlers
|
|-- core/
|   |-- __init__.py
|   |-- logging_config.py        # structlog setup
|   |-- protocols.py             # Protocol interfaces (connection, system, analysis, optimization)
|   |-- types.py                 # Pydantic domain models
|
|-- zemax/
|   |-- __init__.py
|   |-- analysis.py              # MTF, spot diagram, ray fan runners
|   |-- aperture.py              # Aperture helpers
|   |-- codecs.py                # Python.NET list/sequence codecs
|   |-- compat.py                # ZOS-API version compatibility
|   |-- connection.py            # Singleton connection manager
|   |-- enums.py                 # ApertureType, FieldType, etc.
|   |-- env_detection.py         # Installation and license detection
|   |-- exceptions.py            # Custom exception hierarchy
|   |-- fields.py                # Field point configuration
|   |-- materials.py             # Glass catalog helpers
|   |-- merit.py                 # Merit function builder
|   |-- merit_templates.py       # Template library
|   |-- optimizer.py             # Local and Hammer optimization
|   |-- parsers.py               # Metric extraction from Zemax results
|   |-- surfaces.py              # Surface CRUD and parameter setting
|   |-- system.py                # System-level configuration
|   |-- wavelengths.py           # Wavelength configuration
|
|-- reports/
|   |-- __init__.py
|   |-- generator.py             # Markdown / HTML / PDF report generation
|   |-- charts.py                # Matplotlib chart generation (MTF, spot, field curvature)
|
|-- config/
|   |-- __init__.py
|   |-- settings.py              # Pydantic-settings with env var support
|
|-- tools/
|   |-- __init__.py
|   |-- optic_tools.py           # Tool implementations
|   |-- schemas.py               # Pydantic input/output schemas
|   |-- tool_router.py           # Tool dispatch and validation
|   |-- registry.py              # Tool registration
|   |-- function_converter.py    # JSON-schema / function conversion
|
|-- agents/
|   |-- __init__.py
|   |-- base.py                  # Base agent class
|   |-- orchestrator.py          # Pipeline orchestration
|   |-- planner.py               # Planning agent
|   |-- lens_architect.py        # Lens design agent
|   |-- zemax_operator.py        # Zemax operation agent
|   |-- optimization.py          # Optimization agent
|   |-- analysis.py              # Analysis agent
|   |-- knowledge.py             # Knowledge retrieval agent
|   |-- report.py                # Report generation agent
|   |-- review.py                # Review agent
|
|-- api/
|   |-- __init__.py
|   |-- server.py                # FastAPI web server
|   |-- mcp_server.py            # MCP stdio server
|
|-- web/
|   |-- __init__.py
|   |-- templates/               # Jinja2 templates (htmx + Alpine.js + Chart.js)
```

---

## Extension Points

- **New analysis types**: Add a runner to `zemax/analysis.py`, a parser helper to `zemax/parsers.py`, and a section to `reports/generator.py`.
- **New merit templates**: Add JSON templates to `data/merit_templates/` and register them in `zemax/merit_templates.py`.
- **New CLI commands**: Add a parser builder in `cli.py` and wire the handler into the subcommand dispatch table.
- **New connection modes**: Extend `ZemaxConnection.connect()` in `zemax/connection.py` (interactive extension mode is the next candidate).
