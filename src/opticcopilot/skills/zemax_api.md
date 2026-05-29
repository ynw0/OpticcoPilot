---
name: zemax-api
description: Interact with Zemax OpticStudio via ZOS-API
domain: optical-engineering
requires: opticcopilot, pythonnet
version: 0.2.0
---

## Purpose
Provide structured workflows for interacting with Zemax OpticStudio through the ZOS-API interface.

## Workflow
1. **Connect** — Establish ZOS-API connection to Zemax instance
2. **Create/Load System** — Create new or load existing optical system
3. **Set System Parameters** — Configure wavelengths, fields, apertures
4. **Define Surfaces** — Add and configure optical surfaces
5. **Set Analysis Parameters** — Configure analysis settings
6. **Run Analysis** — Execute optical analysis tools
7. **Retrieve Results** — Parse and structure analysis output
8. **Disconnect** — Clean up connection gracefully

## Tool Usage
- `ZemaxConnection().connect(mode="standalone")` → connect to Zemax
- `system = connection.primary_system` → access optical system
- `system.new_system()` / `system.open_system(path)` → create or load
- `system.set_wavelengths([0.486, 0.587, 0.656])` → set wavelengths in microns
- `system.set_fields([(0,0,1), (0,7,1), (0,10,1)])` → set field points
- `run_mtf(system, field=0, wavelength=0)` → run MTF analysis
- `run_spot_diagram(system, field=None)` → run spot diagram
- `connection.disconnect()` → close connection

## Examples
### Example: Basic System Analysis
1. `conn = ZemaxConnection()` — create connection
2. `conn.connect(mode="standalone")` — connect to Zemax
3. `system = conn.primary_system` — get system handle
4. `system.new_system()` — create empty system
5. `system.set_aperture(type="EPD", value=25.0)` — set 25mm entrance pupil
6. `system.set_wavelengths([0.587])` — set green wavelength
7. `result = run_spot_diagram(system)` — analyze
8. `conn.disconnect()` — cleanup

## Limitations
- Windows-only: ZOS-API requires Windows with .NET Framework 4.8+
- pythonnet must be installed and configured
- License required for full functionality
- Standalone mode recommended for automated workflows
- Connection timeout: 30 seconds default

## Failure Handling
- If connection fails: Check Zemax installation path, verify license status
- If analysis times out: Increase timeout setting, reduce analysis resolution
- If system update fails: Verify surface data is valid, check glass catalog
- If pythonnet not available: Use environment detection to provide graceful fallback
