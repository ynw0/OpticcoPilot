# B7. Conjugate-Aware Aperture Selection

Goal: fix the silent unit bug where `create_lens_system` could set
`EntrancePupilDiameter = f_number`, and bind starting-point selection to the
correct Zemax aperture type.

Requirements:
- Infinite-conjugate systems use `EntrancePupilDiameter = EFL / F#` by default.
- Finite-conjugate systems use `ObjectSpaceNA`, `ObjectConeAngle`, or
  `ParaxialWorkingFNum`.
- Explicit aperture input wins, but missing required values fail fast.
- Microscope, relay, endoscope, and projection forms must not silently use the
  wrong image-space F/# or EPD aperture.
- High-level wrappers must expose `ParaxialWorkingFNum`, `ObjectConeAngle`, and
  `ObjectSpaceNA`; the generic ZOS-API bridge remains a supplement, not the
  normal workflow.

Acceptance:
- `python -m pytest tests/unit/test_aperture_selection.py -q -o addopts=`
- `python -m pytest tests/integration/test_aperture_selection_real.py -q`
- MVP Cooke Triplet integration still passes.
