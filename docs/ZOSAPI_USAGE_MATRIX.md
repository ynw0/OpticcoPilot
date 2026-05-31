# ZOS-API Usage Matrix

OpticCopilot must use real Zemax ZOS-API calls for every lens operation. If
Zemax cannot be reached, the system must stop with a clear error instead of
returning fabricated analysis, optimization, or design data.

## Runtime Decision Rules

| Situation | Use | Reason |
| --- | --- | --- |
| Batch design from natural language | Standalone ZOS-API | Runs headless and owns the OpticStudio process. |
| Acceptance tests | Real standalone or interactive ZOS-API | Mock optical results are not accepted. |
| Integration tests with Zemax | Standalone ZOS-API | Verifies real file/system/analysis/optimization behavior. |
| Live GUI debugging | Interactive Extension ZOS-API | Attaches to a user-opened OpticStudio GUI. |
| Any service asks for Zemax work | Local registry direct ZOS-API | Keeps every optical operation on the local ZOS-API object graph. |
| Zemax unavailable | Fail fast | No fake success, no empty `{}` success, no random metrics. |
| LLM cannot parse or plan | Explicit clarification/error | No silent rule/hardcoded optical fallback. |
| Required design input is missing | Ask user/AI confirmation | Example: EFL, F/#, fields, wavelengths, or lens-form assumptions. |

## Interface Coverage Policy

OpticCopilot has two levels of ZOS-API access:

1. **Productized wrappers** for common autonomous-design tasks. These are the
   functions used by ChiefDesigner, tools, CLI, tests, and Web UI.
2. **Generic ZOS-API bridge** for every installed v242 interface/type/member
   that does not yet deserve a domain-specific wrapper.

When adding a new Zemax capability, use this rule:

| Need | Required path |
| --- | --- |
| User-facing design, analysis, optimization, report, tolerance, scan, or glass workflow | Add or reuse a productized wrapper and an integration test. |
| One-off expert/debug operation on a real OpticStudio object | Use `/api/zosapi/*` bridge or `zemax.zosapi_bridge`. |
| Repeated bridge call used by UI/agent/CLI | Promote it to a productized wrapper. |
| Unknown ZOS-API member | First inspect via `/api/zosapi/inventory` and `/api/zosapi/describe`; then call/get/set through bridge with real object paths. |
| Missing wrapper and no bridge coverage | Treat as a bug; do not emulate the Zemax result. |

The bridge endpoints are:

| Endpoint | Purpose | Backing module |
| --- | --- | --- |
| `POST /api/zosapi/inventory` | Reflect installed v242 ZOS-API namespaces/classes/enums | `zemax.zosapi_bridge.list_zosapi_inventory` |
| `POST /api/zosapi/describe` | Describe properties, methods, signatures, enum values | `zemax.zosapi_bridge.describe_zosapi_type` |
| `POST /api/zosapi/get` | Read a real ZOS-API property/object path | `zemax.zosapi_bridge.get_zosapi_value` |
| `POST /api/zosapi/set` | Write a real ZOS-API property path | `zemax.zosapi_bridge.set_zosapi_value` |
| `POST /api/zosapi/call` | Call a real ZOS-API method | `zemax.zosapi_bridge.call_zosapi_method` |

Valid bridge roots include the live application and optical system objects
exposed by the local ZOS-API connection. Bridge calls must still fail loudly
when OpticStudio or the requested member is unavailable.

## Connection APIs

| Need | ZOS-API call | Project entry point |
| --- | --- | --- |
| Headless connection | `ZOSAPI_Connection().CreateNewApplication()` | `ZemaxConnection.connect("standalone")` |
| GUI extension connection | `ZOSAPI_Connection().ConnectAsExtension(0)` | `ZemaxConnection.connect("interactive")` |
| Current system | `IZOSAPI_Application.PrimarySystem` | `ZemaxConnection.primary_system` |
| Close owned app | `IZOSAPI_Application.CloseApplication()` | `ZemaxConnection.disconnect()` |

## Lens Construction APIs

| Need | ZOS-API object or call | Project module |
| --- | --- | --- |
| New system | `IOpticalSystem.New(False)` | `zemax.connection`, `zemax.system` |
| Open file | `IOpticalSystem.LoadFile(path, False)` | `ZemaxConnection.open_system` |
| Save file | `IOpticalSystem.SaveAs(path)` | `ZemaxConnection.save_system` |
| Infinite-conjugate aperture | `SystemData.Aperture.Type=EntrancePupilDiameter`, `ApertureValue=EFL/F#` | `zemax.aperture.resolve_aperture_spec` |
| Image-space F/# aperture | `SystemData.Aperture.Type=ImageSpaceFNum` | `zemax.aperture.set_f_number` |
| Finite-conjugate NA | `SystemData.Aperture.Type=ObjectSpaceNA` | `zemax.aperture.set_object_space_na` |
| Finite-conjugate cone angle | `SystemData.Aperture.Type=ObjectConeAngle` | `zemax.aperture.set_object_cone_angle` |
| Finite-conjugate working F/# | `SystemData.Aperture.Type=ParaxialWorkingFNum` | `zemax.aperture.set_paraxial_working_f_number` |
| Wavelengths | `SystemData.Wavelengths` | `zemax.wavelengths` |
| Fields | `SystemData.Fields` | `zemax.fields` |
| Surfaces | `TheSystem.LDE` | `zemax.surfaces` |
| Glass catalogs | `SystemData.MaterialCatalogs` | `zemax.materials`, `zemax.glasscat` |

## Optimization APIs

| Need | ZOS-API object or call | Project module |
| --- | --- | --- |
| Merit value | `TheSystem.MFE.CalculateMeritFunction()` | `zemax.merit` |
| Merit operands | `MFE.AddOperand`, `ChangeType`, operand cells | `zemax.merit`, `zemax.merit_templates` |
| Default image-quality merit | `TheSystem.MFE.SEQOptimizationWizard2.Apply()` | `zemax.merit.build_default_image_quality_merit` |
| Invalid merit diagnostics | `MFE.GetOperandAt`, operand cells, contribution/value dump | `zemax.merit`, `zemax.optimizer` |
| Local optimization | `Tools.OpenLocalOptimization()` and `RunAndWaitForCompletion()` | `zemax.optimizer.run_local_optimization` |
| Hammer | `Tools.OpenHammerOptimization()` | `zemax.optimizer.run_hammer_optimization` |
| Global search | `Tools.OpenGlobalSearch()` | `zemax.optimizer.run_global_search` |
| Protected variables | `LDE.GetSurfaceAt(...).RadiusCell/ThicknessCell.MakeSolveVariable()` | `zemax.surfaces.configure_optimization_variables` |

## Analysis APIs

| Need | ZOS-API object or call | Project module |
| --- | --- | --- |
| MTF | `Analyses.New_Analysis(AnalysisIDM.FftMtf)` | `zemax.analysis.run_mtf` |
| Spot diagram | `AnalysisIDM.StandardSpot` | `zemax.analysis.run_spot_diagram` |
| Ray fan | `AnalysisIDM.RayFan` | `zemax.analysis.run_ray_fan` |
| Field curvature/distortion | `AnalysisIDM.FieldCurvatureAndDistortion` | `zemax.analysis.run_field_curvature_distortion` |
| Grid distortion | `AnalysisIDM.GridDistortion` | `zemax.analysis.run_grid_distortion` |
| Wavefront map | `AnalysisIDM.WavefrontMap` | `zemax.analysis.run_wavefront_map` |
| Seidel coefficients | `AnalysisIDM.SeidelCoefficients`, `IAR_.GetTextFile()` | `zemax.analysis.run_seidel_coefficients` |
| Relative illumination | `AnalysisIDM.RelativeIllumination` | `zemax.analysis.run_relative_illumination` |
| Chief ray angle | Real system/paraxial parser over current system data | `zemax.analysis.get_system_metrics`, `tools.lens_ops.analyze_lens` |
| Paraxial metrics | Paraxial analyses or temporary MFE operands | `zemax.analysis.run_paraxial_analysis` |
| Tolerancing | `Tools.OpenTolerancing()` | `zemax.tolerancing` |
| DOE scans | Real LDE/MFE edits plus real analyses per step | `zemax.scan`, `tools.scanning` |

## Coverage Status

| ZOS-API area | Productized wrapper status | Generic bridge status | Next wrapper trigger |
| --- | --- | --- | --- |
| Connection/Application | Covered | Covered | New license/mode handling |
| SystemData aperture/fields/wavelengths/catalogs | Covered | Covered | Additional finite conjugate modes or units |
| LDE sequential surfaces/solves/variables | Covered for sequential design | Covered | Non-standard solves, pickup operands, coordinate breaks |
| MFE operands/default merit/wizard | Covered for native default merit and scalar constraints | Covered | Any repeated custom operand workflow |
| Optimization tools | Covered for local/hammer/global | Covered | DLS settings surfaced in UI/agent |
| Analyses | Covered for MTF, spot, ray fan, field curvature/distortion, grid distortion, wavefront, Seidel, relative illumination, CRA metrics | Covered | Any new report/agent metric |
| Tolerancing | Partially covered | Covered | User-facing tolerance workflow |
| Multi-configuration/thermal | Partially covered | Covered | Multi-state design requests |
| Non-sequential/stray light | Experimental/partial | Covered where current system supports it | User-facing NSC/ghost/PST workflow |
| Glass catalogs/material data | Covered | Covered | Melt data or private catalog editing |
| UI/agent access to arbitrary v242 API | Use bridge first | Covered | Promote once repeated or safety-critical |

## Starting Point and Screening

| Need | ZOS-API object or call | Project module |
| --- | --- | --- |
| Discover real seed files | Existing `.zmx`/`.zos` files only | `knowledge.starting_point` |
| Load candidate | `IOpticalSystem.LoadFile(path, False)` | `ZemaxConnection.open_system` |
| Quick feasibility check | Quick focus, Spot, native default merit | `ChiefDesigner._screen_starting_points` |
| Reject invalid candidate | Real spot/merit is empty, nonfinite, or `>= 9e8` | `ChiefDesigner`, `zemax.optimizer` |

## Test Commands

```powershell
python -m opticcopilot check-env
python -m opticcopilot connect --mode standalone
python -m opticcopilot connect --mode interactive
python -m pytest
python -m pytest -m integration
python -m pytest tests\integration\test_real_analysis_suite.py -q
python -m pytest tests\integration\test_mvp_cooke_triplet.py -q
```

Interactive mode requires OpticStudio to be open with Interactive Extension
listening before the command starts.
