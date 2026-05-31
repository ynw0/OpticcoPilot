---
name: zemax-api
description: Interact with ANSYS Zemax OpticStudio 2024 R2 through real ZOS-API calls
domain: optical-engineering
requires: opticcopilot, pythonnet, ansys-zemax-opticstudio
version: 0.3.0
---

## Absolute Rules

1. All Zemax work must go through ZOS-API. Do not use GUI automation, screenshots, fake results, or random data.
2. If ZOS-API is unavailable, return a clear failure. Do not pretend that a design was analyzed or optimized.
3. Use Windows PowerShell/Python directly on the Zemax host. Do not route through Docker or a Windows worker.
4. Prefer standalone mode for automation and tests. Use interactive mode only when a human has opened OpticStudio and enabled Interactive Extension.

## Purpose

Provide the operating rules and ZOS-API selection map for every Zemax-facing
workflow in OpticCopilot.

## Connection Modes

- Standalone/headless: `ZemaxConnection().connect(mode="standalone")`.
  Use for batch design, CI on a licensed Windows machine, analysis, optimization, DOE scans, tolerancing, and report generation.
- Interactive Extension: `ZemaxConnection().connect(mode="interactive")`.
  Use for live GUI inspection or debugging. OpticStudio must already be running with Programming > Interactive Extension enabled.

## ZOS-API Usage Matrix

| Task | Primary ZOS-API object or method | OpticCopilot wrapper |
| --- | --- | --- |
| Connect | `ZOSAPI.ZOSAPI_Connection`, `CreateNewApplication`, `ConnectAsExtension` | `zemax.connection.ZemaxConnection` |
| New/open/save file | `IOpticalSystem.New`, `LoadFile`, `SaveAs`, `Close` | `ZemaxConnection.new_system/open_system/save_system/close_system` |
| System data | `TheSystem.SystemData` | `zemax.system` |
| Aperture | `SystemData.Aperture.Type`, `ApertureValue` | `zemax.aperture`, `zemax.system.set_aperture` |
| Wavelengths | `SystemData.Wavelengths` | `zemax.wavelengths.set_wavelengths` |
| Fields | `SystemData.Fields` | `zemax.fields.set_fields` |
| Sequential surfaces | `TheSystem.LDE`, `InsertNewSurfaceAt`, `GetSurfaceAt` | `zemax.surfaces` |
| Glass/material | `Surface.Material`, `SystemData.MaterialCatalogs` | `zemax.materials`, `zemax.glasscat` |
| Merit function | `TheSystem.MFE`, operands, `CalculateMeritFunction` | `zemax.merit`, `zemax.merit_templates` |
| Local optimization | `TheSystem.Tools.OpenLocalOptimization`, `RunAndWaitForCompletion` | `zemax.optimizer.run_local_optimization` |
| Hammer/global search | `OpenHammerOptimization`, `OpenGlobalSearch`, timeout methods | `zemax.optimizer` |
| MTF analysis | `Analyses.New_Analysis(AnalysisIDM.FftMtf)`, `ApplyAndWaitForCompletion`, `GetResults` | `zemax.analysis.run_mtf` |
| Spot diagram | `AnalysisIDM.StandardSpot`, `GetSettings`, `GetResults` | `zemax.analysis.run_spot_diagram` |
| Ray fan | `AnalysisIDM.RayFan` | `zemax.analysis.run_ray_fan` |
| Paraxial metrics | paraxial analyses or MFE operands such as `EFFL` | `zemax.analysis.get_system_metrics` |
| Tolerancing | `TheSystem.Tools.OpenTolerancing` | `zemax.tolerancing` |
| DOE/parameter scans | edit LDE/MFE values, then run real analysis each step | `zemax.scan`, `tools.scanning` |
| Non-sequential ray trace | `TheSystem.NCE`, `Tools.OpenNSCRayTrace` | future NSC modules only |

## Workflow

1. Connect in standalone mode unless interactive GUI inspection is required.
2. Create or load the optical system.
3. Configure aperture, wavelengths, fields, units, catalogs, and surfaces.
4. Build or load a real merit function.
5. Run ZOS-API optimization tools and wait for completion.
6. Run ZOS-API analyses and parse `GetResults`.
7. Save the lens file and report exact metrics.
8. Disconnect and close only the application instance owned by standalone mode.

## Examples

### Standalone Smoke Test

```python
from opticcopilot.zemax.connection import ZemaxConnection

conn = ZemaxConnection()
conn.connect(mode="standalone")
system = conn.new_system()
conn.disconnect()
```

### Interactive Extension Smoke Test

```python
from opticcopilot.zemax.connection import ZemaxConnection

conn = ZemaxConnection()
conn.connect(mode="interactive")
system = conn.primary_system
conn.disconnect()
```

## Limitations

- ZOS-API is Windows-only and requires pythonnet.
- Standalone mode requires a valid ZOS-API-capable OpticStudio license.
- Interactive mode requires the GUI to be open and listening before connection.
- Acceptance tests must use real ZOS-API data. Mock optical results do not
  validate analysis, optimization, or design.

## Local Install

Default tested install root:

`C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio`

Documentation:

`C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio\ZOS-API\Help\ZOS-API.chm`
