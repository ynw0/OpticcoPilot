# Optical Engineering Fundamentals

This document covers foundational concepts in optical engineering, from basic geometric principles to classic lens designs. All content is based on well-established public-domain scientific knowledge.

## Geometric Optics Fundamentals

Geometric optics, also known as ray optics, describes light propagation in terms of rays. This model assumes light travels in straight lines and changes direction when it reflects from or refracts through surfaces. The three fundamental laws are:

1. **Law of Reflection**: The angle of incidence equals the angle of reflection.
2. **Law of Refraction (Snell's Law)**: n1 sin(theta1) = n2 sin(theta2), where n is the refractive index.
3. **Rectilinear Propagation**: Light travels in straight lines in a homogeneous medium.

These principles form the basis for designing lenses, mirrors, prisms, and complete optical systems. While geometric optics ignores wave phenomena like diffraction and interference, it provides an excellent first-order approximation for most imaging systems.

## Lens Types and Classifications

Lenses are classified by their surface curvature and resulting optical power:

- **Convex (Converging) Lenses**: Thicker at the center than the edges. These bring parallel rays to a focus and have positive focal lengths. Subtypes include biconvex, plano-convex, and positive meniscus.
- **Concave (Diverging) Lenses**: Thinner at the center than the edges. These cause parallel rays to diverge and have negative focal lengths. Subtypes include biconcave, plano-concave, and negative meniscus.

Lenses can also be classified by their function: objective lenses collect light from objects, eyepiece lenses magnify images for the eye, and field lenses redirect light to improve image uniformity across the field of view.

## Aberrations in Optical Systems

Real lenses deviate from ideal behavior due to aberrations. These image defects arise from the physical nature of lenses and can be minimized through careful design but never fully eliminated.

### Spherical Aberration

Spherical aberration occurs because rays passing through the outer edges of a spherical lens focus at a different point than rays passing near the optical axis. This results in a blurred image even when the lens is perfectly focused for paraxial rays. The effect is more pronounced in lenses with large apertures and strongly curved surfaces. Aspheric surfaces or combining positive and negative elements can reduce spherical aberration.

### Chromatic Aberration

Chromatic aberration arises because the refractive index of glass varies with wavelength. Blue light bends more than red light, causing different colors to focus at different points along the optical axis. This produces colored fringes around objects. There are two types: longitudinal chromatic aberration (axial color) and lateral chromatic aberration (transverse color). Achromatic doublets, which combine crown and flint glass elements, correct for chromatic aberration over two wavelengths.

## The Lensmaker's Equation

The lensmaker's equation relates the focal length of a thin lens to its refractive index and surface curvatures:

1/f = (n - 1) * (1/R1 - 1/R2 + (n - 1)d / (n R1 R2))

For a thin lens where thickness d is negligible, this simplifies to:

1/f = (n - 1) * (1/R1 - 1/R2)

Where f is the focal length, n is the refractive index of the lens material, and R1 and R2 are the radii of curvature of the two surfaces. This equation is fundamental for designing lenses with specific optical power.

## Common Optical Glasses

The following table lists common optical glasses and their properties:

| Glass Type | Refractive Index | Abbe Number |
|------------|------------------|-------------|
| BK7 (Borosilicate Crown) | 1.5168 | 64.17 |
| F2 (Flint) | 1.6200 | 36.37 |
| SF10 (Dense Flint) | 1.7280 | 28.41 |
| N-BK7 | 1.5168 | 64.17 |
| N-SF6 | 1.8052 | 25.36 |
| Fused Silica | 1.4584 | 67.82 |

The Abbe number measures dispersion, with higher values indicating lower dispersion. Crown glasses typically have high Abbe numbers (low dispersion), while flint glasses have low Abbe numbers (high dispersion).

## The Cooke Triplet Design

The Cooke triplet, invented by Harold Dennis Taylor in 1893, is one of the most important lens designs in photographic optics. It consists of three elements: a positive crown glass element in the center, flanked by two negative flint glass elements. This arrangement provides excellent correction of spherical aberration, coma, astigmatism, field curvature, and chromatic aberration using a minimal number of elements.

The design works by distributing optical power and aberrations across the three elements. The two negative outer elements bend light outward, while the central positive element brings it back toward the axis. By carefully choosing glass types, surface curvatures, and element spacing, the designer can balance aberrations against each other. Many modern camera lenses, including zoom lenses, trace their ancestry back to the Cooke triplet configuration.
