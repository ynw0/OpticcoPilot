# Fisheye Analysis

## Design Summary
Equidistant projection fisheye covering 180 degrees.
Strong negative front element group provides extreme field coverage.
Image height is proportional to input angle (equidistant mapping).

## Performance
- **MTF @ 10 lp/mm**: >0.4 across 90% field
- **RMS Spot Radius**: <20 μm average (large due to inherent distortion)
- **Relative Illumination**: >40% at full field
- **Distortion**: ~100% barrel (intentional for equidistant projection)

## Optimization Notes
- First surface meniscus shape critical for field coverage
- Rear lens group corrects residual aberrations
- Fixed aperture recommended (f/3.5 or slower)