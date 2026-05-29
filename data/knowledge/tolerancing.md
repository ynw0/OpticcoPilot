# Tolerance Analysis Knowledge

## Parameter Sensitivity Ranking
1. Element decenter/tilt (most sensitive)
2. Radius of curvature
3. Thickness
4. Refractive index
5. Abbe number (least sensitive)

## Typical Manufacturing Tolerances
| Parameter | Precision | Standard | Commercial |
|-----------|-----------|----------|------------|
| Radius | +/-0.1% | +/-0.2% | +/-0.5% |
| Thickness | +/-0.01mm | +/-0.03mm | +/-0.05mm |
| Decenter | +/-0.005mm | +/-0.02mm | +/-0.05mm |
| Tilt | +/-0.5 arcmin | +/-2 arcmin | +/-5 arcmin |
| Irregularity | lambda/10 | lambda/4 | lambda/2 |
| Index (nd) | +/-0.0001 | +/-0.0005 | +/-0.001 |
| Abbe (Vd) | +/-0.3% | +/-0.5% | +/-0.8% |

## Compensator Strategies
1. Back focus adjustment (most effective, always use)
2. Element respacing (for field-dependent aberrations)
3. Lens barrel thermal compensation

## Monte Carlo Analysis Interpretation
- 90% probability MTF: performance you can guarantee
- 50% probability: typical expected performance
- 10% probability: worst-case (use for risk assessment)
- Run minimum 200 trials for statistical significance

## Tolerance vs Cost
| Tolerance Grade | Relative Cost | When to Use |
|----------------|---------------|-------------|
| Precision | $$$$ | Space, lithography, military |
| Standard | $$ | Professional, industrial |
| Commercial | $ | Consumer, automotive |

## Zemax Tolerance Operands
- TRAD: radius tolerance
- TTHI: thickness tolerance
- TEDR/TETR: element decenter
- TETX/TETY: element tilt
- TIRR: surface irregularity
- TIND: refractive index
- TABB: Abbe number
