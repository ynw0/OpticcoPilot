# Glass Selection Knowledge Base

## Achromatic Doublet Glass Pairs

| Crown | Vd | Flint | Vd | deltaVd | Application |
|-------|-----|-------|-----|---------|------------|
| N-BK7 | 64.2 | N-F2 | 36.4 | 27.8 | General purpose |
| N-BK7 | 64.2 | SF2 | 33.3 | 30.9 | Higher correction |
| N-BAK4 | 56.0 | N-SF5 | 32.2 | 23.8 | Wide spectral |
| N-SK2 | 56.7 | N-SF10 | 28.3 | 28.4 | High power |
| CaF2 | 95.0 | N-SF6 | 25.4 | 69.6 | Apochromatic |
| N-FK5 | 70.4 | N-KZFS4 | 44.3 | 26.1 | Low-stress |

Rule: deltaVd > 20 for achromatic, > 40 for apochromatic

## Glass by Lens Type
- Wide-angle front: N-SF11, N-SF6, N-LASF44 (high index)
- Wide-angle rear: N-BK7, N-SK2 (standard crown)
- Telephoto front: N-FK5, CaF2, N-PK51 (low dispersion)
- Telephoto rear: N-F2, N-SF5 (standard flint)
- Fast lens: N-LASF9, N-LASF44 (high index) + N-FK5 (low dispersion)
- Compact: N-LASF44 throughout (high index, moderate dispersion)
- Thermal stable: Fused Silica, N-FK5 (low CTE)

## Glass Properties
| Glass | nd | Vd | Density | Cost | Key Use |
|-------|-----|-----|---------|------|---------|
| N-BK7 | 1.5168 | 64.17 | 2.51 | $ | General crown |
| N-BAK4 | 1.5688 | 55.98 | 3.00 | $ | Better transmission |
| N-SK2 | 1.6074 | 56.65 | 3.51 | $$ | High-index crown |
| N-F2 | 1.6200 | 36.37 | 3.61 | $ | Standard flint |
| N-SF2 | 1.6477 | 33.85 | 3.86 | $ | Medium flint |
| N-SF5 | 1.6727 | 32.21 | 4.07 | $$ | Dense flint |
| N-SF10 | 1.7283 | 28.32 | 4.41 | $$ | Very dense flint |
| N-SF11 | 1.7847 | 25.76 | 4.74 | $$ | Extreme flint |
| N-LASF9 | 1.8503 | 32.16 | 4.41 | $$$ | Lanthanum flint |
| N-LASF44 | 1.8042 | 46.50 | 4.40 | $$$ | Hi-index lanthanum |
| N-FK5 | 1.4875 | 70.41 | 2.45 | $$$ | Fluor-crown |
| CaF2 | 1.4339 | 95.00 | 3.18 | $$$$ | Calcium fluoride |
| Fused Silica | 1.4584 | 67.82 | 2.20 | $$ | Thermal/UV |

## Decision Flow
APOCHROMATIC -> CaF2/N-FK5 + N-SF6/N-KZFS4
FAST (F/#<2.0) -> High-index: N-LASF44 + low-dispersion: N-FK5
WIDE (FOV>60) -> Front: N-SF11 + Rear: N-BK7
TELE (EFL>85) -> Front: N-FK5 + Rear: N-F2
COMPACT -> N-LASF44 throughout
THERMAL -> Fused Silica, N-FK5
DEFAULT -> BK7 + F2 achromatic pair

## Cost Strategy
1. Minimize glass types (each adds procurement cost)
2. Workhorse glasses: BK7, F2, SF2, SK2 always available
3. Avoid exotic unless necessary (CaF2, special dispersion)
4. Chinese equivalents reduce cost 30-50%: H-K9L~BK7, H-ZF2~SF2
