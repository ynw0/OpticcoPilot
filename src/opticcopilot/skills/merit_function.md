---
name: merit-function
description: Build and optimize merit functions for optical systems
domain: optical-engineering
requires: opticcopilot
version: 0.2.0
---

## Purpose
Guide the AI in constructing effective merit functions for optical system optimization.

## Workflow
1. **Choose Template** — Select merit function template for lens type
2. **Set Primary Targets** — Define image quality targets (spot size, MTF)
3. **Add Boundary Constraints** — Set physical constraints (thickness, edge)
4. **Apply Aberration Corrections** — Target specific aberrations
5. **Assign Weights** — Prioritize critical performance metrics
6. **Build** — Construct complete merit function from operands
7. **Evaluate** — Run initial merit function evaluation
8. **Iterate** — Adjust weights and targets based on results

## Tool Usage
- `load_merit_template(case_name)` → load predefined template
- `add_operand(mf, type, target, weight)` → add operand to merit function
- `build_merit_function(system, operands)` → construct full merit function
- `evaluate_merit(system, mf)` → evaluate current merit value
- `apply_merit_to_system(system, mf)` → apply merit function to system

## Operand Types
- `EFFL` — Effective focal length
- `SPHA` — Spherical aberration
- `COMA` — Coma
- `ASTI` — Astigmatism
- `FCUR` — Field curvature
- `DIST` — Distortion
- `LACL` — Lateral color
- `AXCL` — Axial color
- `MNEA` — Minimum edge thickness
- `MXEA` — Maximum edge thickness
- `MNCG` — Minimum center glass thickness
- `MXCG` — Maximum center glass thickness

## Examples
### Example: Build Merit Function for Cooke Triplet
1. `template = load_merit_template("cooke_triplet")` — load reference
2. `mf = MeritFunction()` — create new merit function
3. `mf.add("EFFL", target=100.0, weight=1.0)` — target focal length
4. `mf.add("SPHA", target=0.0, weight=0.5)` — minimize spherical
5. `mf.add("COMA", target=0.0, weight=0.3)` — minimize coma
6. `mf.add("MNCG", target=1.0, weight=0.1)` — minimum center glass
7. `apply_merit_to_system(system, mf)` — apply to system
8. `value = evaluate_merit(system, mf)` — check initial merit

## Limitations
- Merit function size limited by Zemax license (typically 500 operands)
- Weight selection requires experience — start with balanced weights
- Over-constraining can prevent convergence
- Dependent on starting system quality

## Failure Handling
- If optimization diverges: Reduce variable count, check constraint feasibility
- If merit function has no effect: Verify operands are applicable to system
- If weights cause instability: Normalize weights, remove conflicting constraints
