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
