# Lens Form Decision Rules

## Decision Matrix

| Requirements | Recommended Form | Rationale |
|-------------|------------------|-----------|
| FOV > 80 | Fisheye | Extreme FOV requires specialized projection |
| FOV > 60, EFL < 20mm | Inverted Telephoto (Retrofocus) | Wide-angle needs BFL > EFL |
| FOV 40-60 | Wide-Angle Double Gauss | Good symmetry, low distortion |
| FOV 20-40, EFL 35-85mm | Double Gauss / Planar | Classic general-purpose |
| FOV < 20, EFL 85-300mm | Telephoto | Compact physical length |
| EFL > 300mm | Catadioptric | Reduces chromatic aberration |
| F/# < 1.4 | Double Gauss + aspherics / Petzval | Fast lens needs high correction |
| F/# 1.4-2.8 | Double Gauss / Sonnar | Balanced speed and correction |
| F/# 2.8-5.6 | Cooke Triplet / Tessar | Good performance, minimal elements |
| F/# > 5.6 | Simple doublet / triplet | Cost-effective |
| CRA < 15 | Telecentric design | Image-space telecentric |
| CRA < 25 | Wide-angle with rear optimization | Moderate CRA control |

## Lens Form Catalog

### Cooke Triplet (3 elements, 6 surfaces)
- EFL: 20-200mm, F/#: 3.5-8, FOV: up to 30 deg
- Pros: Simplest all-primary-aberration form. Low cost.
- Cons: Limited aperture/field. Tolerance-sensitive at wide apertures.

### Double Gauss (6 elements, 12 surfaces)
- EFL: 25-100mm, F/#: 1.4-4, FOV: 30-50 deg
- Pros: Excellent symmetry reduces coma/distortion. High speed.
- Cons: Many elements, large size.

### Telephoto (4-6 elements)
- EFL: 85-500mm, F/#: 2.8-8, FOV: 2-15 deg
- Target: TTL/EFL < 0.8

### Inverted Telephoto / Retrofocus (6-10 elements)
- EFL: 8-35mm, F/#: 2.8-5.6, FOV: 60-120 deg
- Target: BFL/EFL > 1.2

### Petzval (4 elements, 2 groups)
- EFL: 50-200mm, F/#: 1.0-2.8, FOV: 10-25 deg
- Very fast. Good for portrait/projection. Strong field curvature.

### Tessar (4 elements)
- EFL: 25-150mm, F/#: 2.8-5.6, FOV: 25-40 deg
- Better than Cooke Triplet. Classic design. Compact.

### Sonnar (5-7 elements)
- EFL: 50-135mm, F/#: 1.5-4, FOV: 15-30 deg
- Compact for speed. Good correction.

### Fisheye (7-11 elements)
- EFL: 6-16mm, F/#: 2.8-5.6, FOV: 100-180 deg
- Extreme FOV. Large front element.

## Decision Flow

```
FOV > 80?  -> Fisheye
FOV > 60?  -> Inverted Telephoto
FOV > 40?  -> Wide-Angle Double Gauss
EFL > 300? -> Catadioptric
EFL > 85?  -> Telephoto
F/# < 2.0? -> Double Gauss / Petzval
F/# < 3.5? -> Tessar
Default    -> Cooke Triplet
```

## Starting Point Rules
1. Prefer lens case library (EFL +/-20%, FOV +/-10 deg)
2. Scale by EFL ratio: all radii/thickness x EFL_target/EFL_ref
3. Adjust F/# via stop: D = EFL / F/#
4. N_elements >= (FOV/15) + (3.5/F/#) + (EFL/100)
