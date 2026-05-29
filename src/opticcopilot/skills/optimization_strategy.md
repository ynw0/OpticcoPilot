---
name: optimization-strategy
description: How to approach optical optimization in Zemax
domain: optical-engineering
requires: opticcopilot
version: 0.2.0
---

## Purpose
Guide the AI in selecting and applying the right optimization strategy for optical systems in Zemax OpticStudio.

## Workflow
1. **Assess System State** — Review current design, identify problem areas (aberrations, constraints)
2. **Choose Strategy** — Select local, global, or hammer optimization based on design maturity
3. **Prepare Variables** — Set curvature, thickness, glass, and aspheric coefficients as variables
4. **Configure Merit Function** — Ensure targets and constraints are balanced and feasible
5. **Run Initial Local Optimization** — Use Damped Least Squares to refine the current solution
6. **Evaluate Convergence** — Check merit value, operand contributions, and performance metrics
7. **Escalate if Needed** — Switch to global or hammer optimization if stuck in local minimum
8. **Validate Result** — Confirm all constraints are satisfied and performance meets requirements

## Tool Usage
- `assess_system_state(system)` → review current aberrations and constraint status
- `set_optimization_variables(system, surfaces, params)` → configure which parameters vary
- `run_local_optimization(system, cycles=10)` → Damped Least Squares refinement
- `run_global_optimization(system, minutes=5)` → search for new minima across variable space
- `run_hammer_optimization(system, minutes=10)` → repeated local optimization with perturbations
- `evaluate_convergence(system, merit_history)` → analyze optimization trajectory
- `compare_optimization_runs(runs)` → compare results from multiple strategies

## Optimization Strategies
- **Local Optimization** — Best for mature designs near a good minimum; fast, deterministic
- **Global Optimization** — Best for early design or when stuck; explores wide variable space
- **Hammer Optimization** — Best for squeezing out final performance; perturbs and re-optimizes
- **Pick Up** — Use to synchronize changes across symmetric surfaces after optimization

## Examples
### Example: Optimize a Double Gauss Lens
1. `state = assess_system_state(system)` — identify dominant aberrations
2. `set_optimization_variables(system, surfaces=[1,2,3,5,6,7], params=["radius", "thickness", "glass"])`
3. `run_local_optimization(system, cycles=5)` — initial refinement
4. `evaluate_convergence(system, state["merit_history"])` — check progress
5. `run_hammer_optimization(system, minutes=10)` — final performance push
6. `compare_optimization_runs([local_result, hammer_result])` — select best design

## Limitations
- Global optimization does not guarantee the global minimum; it improves the odds
- Large variable counts (50+) slow convergence and increase risk of local minima
- Glass substitution requires a valid glass catalog and may need manual review
- Aspheric coefficients can introduce manufacturing complexity; optimize with care
- Optimization cannot fix fundamentally flawed starting configurations

## Failure Handling
- If local optimization diverges: Reduce variable count, relax tight constraints, check for invalid surfaces
- If global optimization finds worse solutions: Increase run time, tighten boundary constraints, seed with better starting point
- If merit function plateaus: Switch to hammer optimization, add or remove variables, review operand weights
- If constraints are violated after optimization: Add or strengthen boundary operands, re-run with tighter limits
