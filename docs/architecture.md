# OpticCopilot Architecture

OpticCopilot now runs directly on the Windows machine that hosts Zemax
OpticStudio. Optical work is accepted only when it is executed through the real
ZOS-API.

## Runtime Flow

```
User / CLI / API / Agent
        |
        v
ToolRouter / local registry
        |
        v
opticcopilot.zemax.*
        |
        v
pythonnet + ZOSAPI_NetHelper + ZOSAPI.dll
        |
        v
Zemax OpticStudio
```

There is no Docker-to-Windows-worker path. Zemax tools run in the same
PowerShell/Python process as the application.

## ZOS-API Modes

- Standalone mode: default for automation, batch tests, optimization, analysis,
  and report generation.
- Interactive Extension mode: used only when a human has opened OpticStudio and
  enabled Interactive Extension in the GUI.

Both modes are covered by real integration tests.

## Module Responsibilities

- `zemax/connection.py`: loads pythonnet, bootstraps ZOS-API via NetHelper,
  connects in standalone or interactive mode, and exposes the primary system.
- `zemax/system.py`, `fields.py`, `wavelengths.py`, `surfaces.py`: mutate the
  live `TheSystem` object through ZOS-API editors.
- `zemax/merit.py`: builds real Merit Function Editor rows with
  `ZOSAPI.Editors.MFE.MeritOperandType`.
- `zemax/optimizer.py`: runs `TheSystem.Tools.OpenLocalOptimization()`.
- `zemax/analysis.py`: runs real ZOS-API analyses such as FFT MTF and Standard
  Spot Diagram and parses returned result objects.
- `tools/`: validates agent/API tool input and dispatches to the active local
  ZOS-API connection.
- `agents/`: plans and coordinates workflows. Optical claims must come from
  tool results backed by ZOS-API.

## Testing Rule

`python -m pytest` is configured as the real acceptance suite. It runs tests
marked `integration`; those tests fail if Windows, pythonnet, OpticStudio, or
the requested Interactive Extension connection is unavailable.

Mock optical tests are not part of acceptance and cannot be used as evidence
that a lens was analyzed, optimized, or designed.
