# Relay Lens Engineering Notes

## Overview

Relay lenses transfer an image from one plane to another while maintaining optical integrity. They are fundamental in endoscope systems, medical imaging equipment, and optical instrumentation requiring image transmission over distances or through constrained access paths.

## Optical Design Considerations

### Magnification Control
Relay systems typically operate at unit magnification (1:1) or defined magnification ratios. The relay lens must maintain consistent magnification across the field to prevent image distortion and ensure measurement accuracy.

### Exit Pupil Position
The exit pupil location is critical for coupling with subsequent optics or sensors. Most relay designs target an exit pupil positioned for easy interface with camera sensors or eyepieces.

### Distortion
Barrel and pincushion distortion must be minimized, particularly in metrology applications where image geometry must be preserved. Sub-1% distortion is typical for precision relay systems.

## Common Configurations

### Classic Relay (Kepler)
Uses a positive lens group forming a real intermediate image. Offers good MTF but requires more space.

### Inverting Relay (Galilean)
Uses negative lenses for a virtual intermediate image. More compact but typically lower MTF.

### Compound Relay
Multiple 1:1 relays cascaded for long transmission distances with minimal luminosity loss.

## Aberration Balance

For a 50mm relay at f/2.8:
- Spherical aberration: Controlled via balanced doublet/triplet construction
- Coma: Symmetric layout minimizes off-axis aberrations
- Chromatic: Achromatic pairs correct secondary spectrum
- Field curvature: Properly weighted to match sensor requirements

## Application-Specific Notes

**Medical Endoscopy**: Requires high transmission, low distortion, and tight manufacturing tolerances. Typical 1:1 relay chains for laparoscopy and arthroscopy.

**Military Sighting**: Ruggedized designs with stable magnification under temperature extremes.

**Optical Metrology**: Maximum distortion control critical for measurement accuracy.