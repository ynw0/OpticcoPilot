---
name: optical-analysis
description: Run optical analysis and generate engineering reports
domain: optical-engineering
requires: opticcopilot
version: 0.2.0
---

## Purpose
Guide the AI in performing comprehensive optical analysis and generating professional reports.

## Workflow
1. **Configure Analysis** — Set sampling, wavelengths, fields for each analysis type
2. **Run MTF Analysis** — Evaluate modulation transfer function across field
3. **Run Spot Diagram** — Assess spot sizes and shapes
4. **Run Ray Fan** — Analyze transverse ray aberrations
5. **Run Distortion** — Evaluate geometric distortion
6. **Generate Report** — Compile results into structured format
7. **Interpret Results** — Assess whether performance meets targets
8. **Recommend Actions** — Suggest optimization directions if needed

## Tool Usage
- `run_mtf(system, field=None, wavelength=None, sampling="medium")` → MTF data
- `run_spot_diagram(system, field=None, reference="centroid")` → spot data
- `run_ray_fan(system, field=None, fans="both")` → ray aberration data
- `run_distortion(system)` → distortion grid data
- `generate_report(analysis_results, format="markdown")` → formatted report
- `compare_to_spec(results, specifications)` → specification compliance check

## Performance Metrics
- **MTF @ frequency**: Should exceed 0.3-0.5 at detector Nyquist frequency
- **RMS Spot Radius**: Should be less than Airy disk radius
- **Strehl Ratio**: >0.8 indicates diffraction-limited performance
- **Distortion**: <2% for photography, <0.1% for metrology
- **Lateral Color**: < sensor pixel size
- **Relative Illumination**: >50% at full field

## Examples
### Example: Full Analysis of Cooke Triplet
1. `system = load_system("cooke_triplet.zmx")` — load system
2. `mtf = run_mtf(system, sampling="high")` — high-res MTF
3. `spot = run_spot_diagram(system, field=None)` — all fields
4. `ray_fan = run_ray_fan(system)` — transverse ray errors
5. `report = generate_report({"mtf": mtf, "spot": spot, "ray": ray_fan})`
6. `print(report)` — output formatted markdown

## Limitations
- Analysis resolution trades accuracy vs. speed
- MTF calculation assumes linear, shift-invariant system
- Spot diagrams show geometric only (no diffraction at small apertures)
- Report generation requires pre-configured templates
- Windows-only for live analysis

## Failure Handling
- If analysis returns empty: Check system aperture, ensure rays trace properly
- If MTF is noisy: Increase sampling, verify wavelength range
- If spot diagram shows unexpected results: Check for ray failures, verify glass data
- If report generation fails: Validate analysis result data structure
