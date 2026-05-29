# Application Requirements by Industry

## Smartphone Camera
- EFL: 3-7mm (wide), 6-12mm (tele)
- F/#: 1.8-2.4
- FOV: 70-85 deg (wide)
- TTL: < 5mm (wide)
- MTF: > 0.50 on-axis, > 0.30 at 0.8 field (1/2 Nyquist)
- Distortion: < 2% (correctable)
- CRA: < 32 deg
- Elements: 4-6 (plastic + glass hybrid)

## DSLR / Mirrorless
- MTF @ 30 lp/mm: > 0.60 on-axis, > 0.40 at 0.7 field, > 0.25 edge
- Distortion: < 2% (wide), < 1% (tele)
- CRA: < 25 deg (FF), < 20 deg (MF)
- Chromatic: axial < 0.05mm, lateral < 5um
- Vignetting: < 1 stop wide open

## Security / Surveillance
- F/#: 1.0-1.8 (low light)
- MTF: > 0.40 on-axis, > 0.25 edge
- Distortion: < 5%
- Temp: -40C to 80C
- IR: Day/Night (visible + NIR 850/940nm)

## Automotive ADAS
- F/#: 1.4-2.0
- FOV: 30-190 deg
- MTF: > 0.40 full field (1/2 Nyquist)
- Distortion: < 5% (calibrated)
- Temp: -40C to 105C
- Stray light: < 1%
- AEC-Q100 qualified

## Machine Vision
- Distortion: < 0.1% (telecentric), < 1% (calibrated)
- MTF: > 0.50 full field (sensor Nyquist)
- Telecentricity: < 0.1 deg (measurement)

## Medical Endoscope
- EFL: 1-3mm
- Outer Diameter: < 3mm (rigid), < 5mm (flexible)
- FOV: 70-140 deg
- MTF: > 0.30 full field

## Projection
- F/#: 1.7-3.0
- Distortion: < 0.5%
- MTF: > 0.50 full field (DMD pixel Nyquist)
- Telecentric image side: < 1 deg
- Lateral color: < 1/2 pixel

## LiDAR / ToF
- F/#: 1.0-1.4
- FOV: 25-120 deg
- Wavelength: 850/905/940/1550nm
- MTF: > 0.50 full field
- Stray light: < 0.1%

## Default Targets (when user unspecified)
- FOV < 30: MTF > 0.5, distortion < 2%
- FOV 30-60: MTF > 0.4, distortion < 3%
- FOV > 60: MTF > 0.3, distortion < 5%
- F/# < 2.0: prioritize spherical + coma
- F/# 2.0-4.0: balanced
- F/# > 4.0: diffraction-limited achievable on-axis
