---
name: tolerancing
description: Optical tolerancing workflows and best practices
domain: optical-engineering
requires: opticcopilot
version: 0.2.0
---

## Purpose
Guide the AI in performing optical tolerancing analysis to ensure designs remain manufacturable and perform within specification.

## Workflow
1. **Define Tolerances** — Set manufacturing tolerances for radii, thickness, decenter, tilt, and index
2. **Choose Method** — Select sensitivity, Monte Carlo, or inverse sensitivity tolerancing
3. **Configure Compensators** — Define adjustable parameters (e.g., back focal distance, air gaps)
4. **Run Sensitivity Analysis** — Evaluate how each individual tolerance affects performance
5. **Run Monte Carlo Analysis** — Simulate random assemblies to predict yield statistics
6. **Review Results** — Identify critical tolerances and predicted yield rates
7. **Adjust Design or Tolerances** — Loosen non-critical tolerances, tighten critical ones
8. **Document Tolerance Budget** — Compile final tolerance table and yield estimate

## Tool Usage
- `set_tolerance(system, surface, parameter, value)` → define a tolerance on a parameter
- `set_compensator(system, surface, parameter)` → define an adjustable compensator
- `run_sensitivity_analysis(system)` → compute individual tolerance sensitivities
- `run_monte_carlo(system, samples=500)` → simulate random assemblies
- `get_tolerance_summary(system)` → retrieve compiled tolerance results
- `adjust_tolerances(system, recommendations)` → apply loosening or tightening
- `generate_tolerance_budget(system)` → output formatted tolerance table

## Tolerance Types
- **Radius** — Deviation in curvature (fringe or percentage)
- **Thickness** — Variation in center thickness or air gap
- **Decenter** — Lateral displacement of an element
- **Tilt** — Angular misalignment of an element
- **Index / Abbe** — Refractive index and dispersion variation
- **Surface Irregularity** — Higher-order figure error (often modeled as RMS wavefront)

## Examples
### Example: Tolerance a Cooke Triplet
1. `set_tolerance(system, surface=1, parameter="radius", value=3)` — 3 fringes on first radius
2. `set_tolerance(system, surface=2, parameter="thickness", value=0.1)` — 0.1mm thickness variation
3. `set_tolerance(system, surface=3, parameter="decenter", value=0.05)` — 0.05mm decenter
4. `set_compensator(system, surface=6, parameter="thickness")` — back focal distance as compensator
5. `run_sensitivity_analysis(system)` — find critical tolerances
6. `run_monte_carlo(system, samples=1000)` — estimate yield
7. `budget = generate_tolerance_budget(system)` — compile results

## Limitations
- Tolerancing assumes Gaussian or uniform distributions; real manufacturing may differ
- Monte Carlo accuracy depends on sample count; 500+ recommended for reliable yield estimates
- Compensator range must be realistic; over-optimistic ranges inflate predicted yield
- Surface irregularity is often approximated; full modeling requires measured surface data
- Inverse sensitivity can produce unrealistically tight tolerances if not bounded

## Failure Handling
- If sensitivity analysis shows unexpected results: Verify tolerance values, check compensator settings, review surface numbering
- If Monte Carlo yield is too low: Identify top contributors, tighten critical tolerances, add compensators, or relax performance targets
- If tolerance table generation fails: Ensure all tolerances are properly defined and surfaces exist
- If results differ from expected: Check that the correct merit function or performance metric is used for evaluation
