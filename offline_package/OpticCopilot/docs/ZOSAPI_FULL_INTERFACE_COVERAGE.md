# ZOS-API Full Interface Coverage

Generated from the installed ANSYS Zemax OpticStudio v242 assemblies on this
machine. OpticCopilot must use real ZOS-API only; no fake optical data, mock
analysis, or silent fallback is acceptable.

## Installed API Surface

- Assemblies:
  - `C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio\ZOSAPI.dll`
  - `C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio\ZOSAPI_Interfaces.dll`
  - `C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio\ZOSAPI_NetHelper.dll`
- Reflected v242 type counts:
  - Interfaces: 615
  - Enums: 278
  - Classes: 20
  - Delegates: 1
  - Other public types: 3
  - Namespaces: 44

## System Access Strategy

OpticCopilot exposes ZOS-API in two layers:

1. High-level optical tools for normal AI/product workflows.
   These are opinionated functions such as creating systems, setting fields,
   adding surfaces, running MTF/Spot, optimizing, scanning, saving, reporting,
   and building merit functions.

2. Generic full-interface ZOS-API bridge.
   These tools expose the real object graph and reflected type metadata so any
   public ZOS-API interface can be inspected and called before a high-level
   ergonomic wrapper exists.

## Generic Bridge Tools

Registered in the normal OpticCopilot tool registry:

- `zosapi_inventory`: reflect installed ZOS-API types by namespace/kind.
- `zosapi_type`: describe one reflected type, including properties, methods,
  parameters, and enum values.
- `zosapi_get`: read a real property/object path from the active connection.
- `zosapi_set`: write a real property path on the active connection.
- `zosapi_call`: call a real ZOS-API method on the active connection.

The bridge roots are:

- `application`
- `system`
- `system_data`
- `lde`
- `mfe`
- `mce`
- `nce`
- `analyses`
- `tools`

Example JSON paths:

```json
["lde", "NumberOfSurfaces"]
```

```json
["lde", {"method": "GetSurfaceAt", "args": [0]}]
```

```json
["system_data", "TitleNotes", "Title"]
```

## HTTP API

The same bridge is available through the FastAPI app:

- `POST /api/zosapi/inventory`
- `POST /api/zosapi/type`
- `POST /api/zosapi/get`
- `POST /api/zosapi/set`
- `POST /api/zosapi/call`

These endpoints require a real Zemax connection for object graph operations.
Use `POST /api/zemax/connect` first.

## Namespace Coverage

The reflected v242 API contains these namespaces:

- `ZOSAPI`
- `ZOSAPI.Analysis`
- `ZOSAPI.Analysis.Data`
- `ZOSAPI.Analysis.PhysicalOptics`
- `ZOSAPI.Analysis.RayTracing`
- `ZOSAPI.Analysis.Settings`
- `ZOSAPI.Analysis.Settings.Aberrations`
- `ZOSAPI.Analysis.Settings.Coatings`
- `ZOSAPI.Analysis.Settings.DiffractionEfficiency`
- `ZOSAPI.Analysis.Settings.EncircledEnergy`
- `ZOSAPI.Analysis.Settings.ExtendedScene`
- `ZOSAPI.Analysis.Settings.Fans`
- `ZOSAPI.Analysis.Settings.Materials`
- `ZOSAPI.Analysis.Settings.Mtf`
- `ZOSAPI.Analysis.Settings.NSCSurface`
- `ZOSAPI.Analysis.Settings.Psf`
- `ZOSAPI.Analysis.Settings.RMS`
- `ZOSAPI.Analysis.Settings.RMS.RMSField`
- `ZOSAPI.Analysis.Settings.RMS.RMSFieldMap`
- `ZOSAPI.Analysis.Settings.RayTracing`
- `ZOSAPI.Analysis.Settings.Spot`
- `ZOSAPI.Analysis.Settings.Surface`
- `ZOSAPI.Analysis.Settings.Wavefront`
- `ZOSAPI.Analysis.Tolerancing`
- `ZOSAPI.Analysis.Tolerancing.QuickYield`
- `ZOSAPI.Common`
- `ZOSAPI.Editors`
- `ZOSAPI.Editors.LDE`
- `ZOSAPI.Editors.MCE`
- `ZOSAPI.Editors.MFE`
- `ZOSAPI.Editors.NCE`
- `ZOSAPI.Editors.TDE`
- `ZOSAPI.Preferences`
- `ZOSAPI.SystemData`
- `ZOSAPI.Tools`
- `ZOSAPI.Tools.FileManager`
- `ZOSAPI.Tools.General`
- `ZOSAPI.Tools.LMx`
- `ZOSAPI.Tools.Layouts`
- `ZOSAPI.Tools.Optimization`
- `ZOSAPI.Tools.OptimizationTools`
- `ZOSAPI.Tools.RayTrace`
- `ZOSAPI.Tools.Tolerancing`
- `ZOSAPI.Wizards`

## Current High-Level Wrapper Status

Already connected through high-level OpticCopilot modules:

- Connection: standalone and Interactive Extension
- System creation, load/save, title, units, material catalogs
- Aperture, F-number, stop handling
- Conjugate-aware aperture selection for entrance pupil diameter, image-space
  F/#, object-space NA, object cone angle, and paraxial working F/#
- Fields and wavelengths
- Sequential LDE surface insert/delete/update, variables, glass, conic,
  semidiameter
- Merit Function Editor basics and templates
- Native sequential optimization wizard default image-quality merit
- Operand-level invalid merit diagnostics for `nan`, `inf`, and Zemax saturated
  merit states
- Local optimization, Hammer/global wrappers
- MTF, Spot, Ray Fan, field curvature/distortion, grid distortion, wavefront
  map, Seidel coefficients, relative illumination, chief ray angle, paraxial
  and related parser utilities
- Real starting-point discovery and ZOS-API feasibility screening
- Parameter scans: radius, thickness, glass, stop, asphere
- Multi-configuration, thermal, tolerancing, stray-light modules exist but need
  stricter real-data verification and no silent fallback audit

High-level wrappers still to promote from bridge/general modules:

- Full NSC editor workflows
- POP/PSF/encircled energy analysis coverage
- Layout/export tools
- Complete tolerancing workflows and result parsing
- Full MCE/TDE operand coverage
- Coating/material analysis coverage
- Ray trace batch tools
- Wizards and file manager operations

Until each high-level wrapper is verified, the generic bridge is the truthful
way to access the corresponding real ZOS-API interface from OpticCopilot.
