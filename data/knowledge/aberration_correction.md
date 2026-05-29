# Aberration Correction Strategies

## 1. Spherical Aberration (SPHA)
**Symptom**: Low on-axis MTF, large axial spot
**Correction** (in order):
1. Bend lens (meniscus shape reduces spherical)
2. Split power across elements
3. Add aspheric on highest ray-height surface
4. Use higher index glass
5. Change stop position

## 2. Coma (COMA)
**Symptom**: Comet-shaped off-axis spots
**Correction**:
1. Enforce Abbe Sine Condition (adjust stop)
2. Symmetric design about stop
3. Bend elements symmetrically
4. Aspheric near stop

## 3. Astigmatism (ASTI)
**Symptom**: Different T/S foci, MTF T/S separation
**Correction**:
1. Increase air spaces between elements
2. Bend elements far from stop
3. Add field flattener near image
4. Use ASTI operand with field weights

## 4. Field Curvature (FCUR)
**Symptom**: Curved image plane, edge vs center focus mismatch
**Key Formula**: Petzval sum = Sum(phi_i / n_i), target near 0
**Correction**:
1. Petzval sum correction (high-index positive, low-index negative)
2. Thick meniscus lenses
3. Field flattener near image
4. Separate positive/negative power (Cooke Triplet principle)

## 5. Distortion (DIMX)
**Symptom**: Curved straight lines, barrel/pincushion
**Correction**:
1. Symmetric design about stop
2. Move stop position
3. Aspheric near stop or image
4. Barrel in wide-angle acceptable if software-correctable

## 6. Chromatic Aberration
### Axial (AXCL): Different wavelengths focus at different planes
Correction: Achromatic doublet - phi1 = phi * V1/(V1-V2), phi2 = -phi * V2/(V1-V2)
### Lateral (LACL): Different wavelengths have different magnification
Correction: Symmetric design, LACL operand, apochromatic for 3+ wavelengths

## Aberration Priorities by Application
| App | P1 | P2 | P3 |
|-----|----|----|-----|
| Smartphone | Distortion | Lateral color | Astigmatism |
| DSLR | Spherical+Coma | Field curvature | Astigmatism |
| Cinema | Spherical+Coma | Lateral color | Field curvature |
| Security | Spherical | Field curvature | Chromatic |
| Machine Vision | Spherical | Distortion | Chromatic |
| Microscopy | Spherical | Axial color | Coma |
| Projection | Spherical | Distortion | Field curvature |
| LiDAR | Spherical | Chromatic | -- |

## Optimization Sequence
1. On-axis first (spherical, axial color)
2. Add intermediate fields (coma, astigmatism)
3. Add edge field (field curvature, distortion, lateral color)
4. Fine-tune all together
5. Global/Hammer optimization
6. Final tolerance check
