---
name: lens-design
description: Design optical lens systems using Zemax OpticStudio
domain: optical-engineering
requires: opticcopilot
version: 0.2.0
---

## Purpose
Guide the AI in designing and optimizing optical lens systems through systematic workflows.

## Workflow
1. **Define Requirements** — Specify focal length, F-number, field of view, wavelength range
2. **Select Form** — Choose starting configuration (Cooke triplet, Double Gauss, etc.)
3. **Create Starting Point** — Use lens case library or create from first principles
4. **Set Variables** — Curvature radii, thicknesses, glass types
5. **Build Merit Function** — Apply aberration targets with appropriate weights
6. **Optimize** — Run local optimization, then global if needed
7. **Analyze** — Evaluate MTF, spot diagrams, distortion
8. **Export** — Save optimized design to .zmx file

## Tool Usage
- `load_lens_case(name)` → load a reference design from the lens case library
- `create_lens_system(focal_length, f_number, fov)` → create new system
- `set_variables(system, surfaces, params)` → configure optimization variables
- `run_local_optimization(system, cycles)` → Damped Least Squares optimization
- `run_mtf_analysis(system)` → evaluate modulation transfer function
- `run_spot_diagram(system)` → evaluate spot size

## Examples
### Example: Design a Cooke Triplet
1. `case = load_lens_case("cooke_triplet")` — load reference design
2. `system = create_lens_system(focal_length=100, f_number=4.5, fov=25)` — create system
3. `apply_surfaces(system, case["surfaces"])` — apply surface data
4. `set_variables(system, surfaces=[1,2,3,5,6], params=["radius", "thickness"])`
5. `run_local_optimization(system, cycles=5)`
6. `mtf = run_mtf_analysis(system)` — verify performance

## Limitations
- Requires Zemax OpticStudio 2024 R2 with ZOS-API license
- Windows-only for ZOS-API operations (Linux supports lens case library only)
- Optimization quality depends on starting point selection
- Large systems (20+ surfaces) may require global optimization cycles

## Failure Handling
- If Zemax not available: Use lens case library for reference only, document design intent
- If optimization fails to converge: Relax constraints, reduce variables, try different starting point
- If MTF is below target: Check for vignetting, adjust weights, verify glass catalog availability
