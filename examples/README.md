# Cooke Triplet Example

Complete end-to-end example demonstrating the OpticCopilot workflow:
**design → optimize → analyze → report** for a 50 mm F/4 Cooke Triplet lens.

## What This Example Does

1. **Connects** to Zemax OpticStudio via ZOS-API (standalone mode)
2. **Creates** a new optical system
3. **Configures** system parameters:
   - Aperture: 12.5 mm entrance pupil diameter (50 mm / F/4)
   - Wavelengths: d, F, and C lines for chromatic correction
   - Fields: 3 equal-area field points up to 20 degrees
4. **Builds** a Cooke Triplet lens with classic crown-flint-crown configuration
5. **Sets** glass materials: N-BK7, N-SF2, N-BK7
6. **Builds** a merit function targeting 50 mm EFL, F/4, and minimal aberrations
7. **Optimizes** using Damped Least Squares (10 cycles)
8. **Analyzes** performance with MTF and Spot Diagram
9. **Generates** a Markdown report (`cooke_triplet_report.md`)
10. **Saves** the final system (`cooke_triplet_50mm_f4.zmx`)

## Prerequisites

- **Windows** (ZOS-API requires Windows with Python.NET)
- **Zemax OpticStudio 2024 R2** (or compatible version)
- **Python 3.11+**
- **OpticCopilot** installed: `pip install -e .`

> **Note:** On Linux or macOS, the script will gracefully print a connection error and exit. This is expected — Zemax only runs on Windows.

## How to Run

### From the project root

```bash
# Ensure the virtual environment is active
source .venv/bin/activate

# Run with PYTHONPATH pointing to src/
PYTHONPATH=src python examples/cooke_triplet.py
```

### Import as a module

```python
import examples.cooke_triplet
examples.cooke_triplet.main()
```

Or from the REPL:

```bash
python -c "import examples.cooke_triplet; examples.cooke_triplet.main()"
```

## Expected Output

When run successfully (on Windows with Zemax):

```
✅ Cooke Triplet design complete!
   Report: cooke_triplet_report.md
   System: cooke_triplet_50mm_f4.zmx
```

### Generated Files

| File | Description |
|------|-------------|
| `cooke_triplet_report.md` | Markdown report with MTF, spot diagram, and optimization summary |
| `cooke_triplet_50mm_f4.zmx` | Saved Zemax optical system file |

## On Non-Windows Systems

If you run this on Linux or macOS, you will see:

```
❌ Cannot connect to Zemax: ZOS-API requires Windows with Python.NET
This example requires Zemax OpticStudio on Windows.
OpticCopilot v0.1.0 is installed correctly — this is expected on non-Windows systems.
```

This confirms that OpticCopilot is installed correctly and the error handling works as designed.

## Lens Design Details

### Cooke Triplet Configuration

The Cooke Triplet is a classic photographic objective design consisting of three elements in two groups:

```
  Front (positive)     Middle (negative)      Rear (positive)
  ┌─────────────┐      ┌─────────────┐       ┌─────────────┐
  │   N-BK7     │ air  │   N-SF2     │  air  │   N-BK7     │
  │  (crown)    │──────│  (flint)    │───────│  (crown)    │
  └─────────────┘      └─────────────┘       └─────────────┘
```

### Starting Prescription

| Surface | Radius (mm) | Thickness (mm) | Material | Semi-Diameter (mm) |
|---------|------------|----------------|----------|-------------------|
| Object  | Infinity   | Infinity       | —        | 6.25              |
| Lens 1 front | +35.0 | 5.0 | N-BK7 | 6.50 |
| Lens 1 back  | +120.0 | 2.0 | Air | 6.50 |
| Lens 2 front | -30.0 | 2.0 | N-SF2 | 5.50 |
| Lens 2 back  | +30.0 | 8.0 | Air | 5.50 |
| Lens 3 front | +120.0 | 4.0 | N-BK7 | 6.50 |
| Lens 3 back  | -35.0 | 40.0 | Air | 6.50 |
| Image   | Infinity   | 0.0            | —        | 10.0              |

### Optimization Variables

- All 6 lens radii
- 3 air spaces (between lenses and back focal length)

### Merit Function Targets

- **EFL** = 50.0 mm (effective focal length)
- **FNUM** = 4.0 (F-number)
- **TOTR** = 100.0 mm (total track length, soft constraint)
- **RSCE** = 0 (RMS spot radius at each field point)
- **DIST** = 0 (distortion control)
- **CTGT** = 1.0 mm minimum center thickness for each element

## Customizing the Example

You can modify the starting prescription by editing `_LENS_SURFACES` in `cooke_triplet.py`. Change the `curvature_radius`, `thickness`, or `material` values to experiment with different starting points.

To change optimization targets, adjust the `constraints` dict passed to `build_merit_function()`:

```python
build_merit_function(
    system,
    template_name="cooke_triplet",
    constraints={"efl": 75.0, "f_number": 2.8},
)
```

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `ZemaxConnectionError` | Ensure Zemax OpticStudio is installed on Windows and pythonnet is available |
| `ZemaxSystemError` | Check that the Zemax license is active and the ZOS-API DLLs are accessible |
| Import errors | Run with `PYTHONPATH=src` or install with `pip install -e .` |
| Merit template not found | Verify `data/merit_templates/cooke_triplet.json` exists |
