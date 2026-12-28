"""Image-plane energy from actual Optiland rays or its native FFT PSFs."""

import numpy as np

from .advanced_analysis import _spectral_sources
from .imaging import chief_intercept, normalized_field, optic

ENERGY_KINDS = {"diffraction_energy", "geometric_energy"}
LEVELS = (0.5, 0.8, 0.9, 0.95, 0.99)


def _distribution(position, mass):
    """Discrete cumulative distribution, retaining exact sample locations."""
    order = np.argsort(position)
    position, mass = position[order], mass[order]
    cumulative = np.r_[0.0, np.cumsum(mass)]
    cumulative /= cumulative[-1]
    return position, cumulative


def _cdf(distribution, points, side="right"):
    x, cumulative = distribution
    return cumulative[np.searchsorted(x, points, side=side)]


def _quantiles(distribution):
    x, cumulative = distribution
    return {
        f"r{round(100 * level)}_um": float(x[np.searchsorted(cumulative[1:], level)])
        for level in LEVELS
    }


def _line_bins(position, mass, edges, width, pixel_width=0):
    # Half-open bins, with the last edge included. For a uniform incoherent
    # line image, integrate the shifted point-response CDF exactly at bin edges.
    if pixel_width and width:
        # Pixel cells have a finite extent. Convolving their uniform cell
        # density with the uniform line source yields a trapezoidal CDF.
        a, b = max(width, pixel_width), min(width, pixel_width)
        z = edges[:, None] - position + (a + b) / 2
        left = np.clip(z, 0, b)
        right = np.clip(a + b - z, 0, b)
        middle = np.clip(z - b, 0, a - b)
        cdf = (
            left**2 / (2 * a * b) + middle / a + (b**2 - right**2) / (2 * a * b)
        ) @ mass
        return np.maximum(np.diff(cdf), 0.0)
    width = width or pixel_width
    if not width:
        return np.histogram(position, bins=edges, weights=mass)[0]
    half = width / 2
    order = np.argsort(position)
    x, w = position[order], mass[order]
    c = np.r_[0.0, np.cumsum(w)]
    m = np.r_[0.0, np.cumsum(w * x)]
    left = np.searchsorted(x, edges - half)
    right = np.searchsorted(x, edges + half)
    f = c[left] + ((edges + half) * (c[right] - c[left]) - (m[right] - m[left])) / width
    return np.maximum(np.diff(f), 0.0)


def energy_analysis(lens, spec):
    diffraction = spec.kind == "diffraction_energy"
    sources, payload, error = _spectral_sources(lens, spec, diffraction)
    if error:
        raise ValueError(error)
    # Coordinates of each monochromatic PSF are relative to its chief ray;
    # geometric payload uses a common absolute-image origin.
    origin = np.asarray([payload[0][0]["image_x_mm"], payload[0][0]["image_y_mm"]])
    samples = []
    for item in payload:
        source = item[0]
        if diffraction:
            _, image, pitch, offset = item
            ny, nx = image.shape
            x = (np.arange(nx) - nx // 2) * pitch[0] + offset[0]
            y = (np.arange(ny) - ny // 2) * pitch[1] + offset[1]
            xx, yy = np.meshgrid(x, y)
            xy, mass = np.column_stack((xx.ravel(), yy.ravel())), image.ravel()
            bounds = np.array(
                [
                    [x[0] - pitch[0] / 2, x[-1] + pitch[0] / 2],
                    [y[0] - pitch[1] / 2, y[-1] + pitch[1] / 2],
                ]
            )
            projections = [
                (x, image.sum(axis=0), pitch[0] * 1000),
                (y, image.sum(axis=1), pitch[1] * 1000),
            ]
        else:
            _, xy, mass = item
            bounds = None
            projections = [(xy[:, k], mass, 0.0) for k in range(2)]
        samples.append((source, xy, mass, projections, bounds))

    if spec.energy_reference == "centroid":
        center = sum(s["normalized_weight"] * (w @ xy) for s, xy, w, _, _ in samples)
    else:
        system = optic(lens, spec.line)
        chief = chief_intercept(system, (0.0, normalized_field(system, spec.field_deg)))
        if chief is None:
            raise ValueError("参考谱线主光线未到达像面；可选择综合质心参考。")
        center = chief - origin
    distributions = []
    radii, weights = [], []
    for source, xy, mass, projections, bounds in samples:
        r = np.linalg.norm(xy - center, axis=1) * 1000
        radii.append(r)
        weights.append(mass * source["normalized_weight"])
        d = _distribution(r, mass)
        distributions.append(d)
        source.update(_quantiles(d))
        source["center_dx_um"], source["center_dy_um"] = (
            (mass @ xy - center) * 1000
        ).tolist()
        if bounds is not None:
            # Largest centered circle completely contained in the sampled
            # pixel rectangle (not a guarantee that all diffracted energy fits).
            source["fft_window_um"] = ((bounds - center[:, None]) * 1000).tolist()
            source["window_circle_radius_um"] = float(
                max(
                    0.0,
                    np.min(
                        np.column_stack((center - bounds[:, 0], bounds[:, 1] - center))
                    )
                    * 1000,
                )
            )
    combined = _distribution(np.concatenate(radii), np.concatenate(weights))
    summary = _quantiles(combined)
    # Default window resolves the core while retaining per-color and combined R99.
    auto_radius = max([summary["r99_um"], *(s["r99_um"] for s, *_ in samples)])
    radius = spec.energy_radius_um or max(
        auto_radius * 1.1 + spec.source_width_um / 2, 0.001
    )
    # User radius is exactly the last sample, not an interpolated energy value.
    radial = np.linspace(0, radius, spec.energy_bins + 1)
    edges = np.linspace(-radius, radius, spec.energy_bins + 1)
    xs = (edges[:-1] + edges[1:]) / 2
    curves = {
        "radius_um": radial.tolist(),
        "position_um": xs.tolist(),
        "bin_edges_um": edges.tolist(),
        "series": [],
    }
    total_circle = _cdf(combined, radial)
    total_lines = np.zeros((2, spec.energy_bins))
    total_extended = np.zeros_like(total_lines)
    width = spec.source_width_um
    bin_width = float(edges[1] - edges[0])
    for (source, xy, mass, projections, _), d in zip(
        samples, distributions, strict=True
    ):
        circle = _cdf(d, radial)
        lines, extended = [], []
        for k, (pos, power, pixel_width) in enumerate(projections):
            p = (pos - center[k]) * 1000
            lines.append(_line_bins(p, power, edges, 0, pixel_width))
            if width:
                extended.append(_line_bins(p, power, edges, width, pixel_width))
        lines = np.asarray(lines)
        total_lines += source["normalized_weight"] * lines
        if width:
            extended = np.asarray(extended)
            total_extended += source["normalized_weight"] * extended
            source.update(
                extended_strip_s_fraction=float(extended[0].sum()),
                extended_strip_t_fraction=float(extended[1].sum()),
            )
        curves["series"].append(
            dict(
                wavelength_nm=source["wavelength_nm"],
                encircled=circle.tolist(),
                lsf_s=(lines[0] / bin_width).tolist(),
                lsf_t=(lines[1] / bin_width).tolist(),
                **(
                    {
                        "extended_s": (extended[0] / bin_width).tolist(),
                        "extended_t": (extended[1] / bin_width).tolist(),
                    }
                    if width
                    else {}
                ),
            )
        )
        source.update(
            circle_fraction=float(circle[-1]),
            strip_s_fraction=float(lines[0].sum()),
            strip_t_fraction=float(lines[1].sum()),
        )
    curves["total"] = {
        "encircled": total_circle.tolist(),
        "lsf_s": (total_lines[0] / bin_width).tolist(),
        "lsf_t": (total_lines[1] / bin_width).tolist(),
    }
    if width:
        curves["total"].update(
            extended_s=(total_extended[0] / bin_width).tolist(),
            extended_t=(total_extended[1] / bin_width).tolist(),
        )
        summary.update(
            extended_strip_s_fraction=float(total_extended[0].sum()),
            extended_strip_t_fraction=float(total_extended[1].sum()),
        )
    summary.update(
        circle_fraction=float(total_circle[-1]),
        strip_s_fraction=float(total_lines[0].sum()),
        strip_t_fraction=float(total_lines[1].sum()),
    )
    throughput = sum(s["weight"] for s in sources) / sum(
        s["spectral_weight"] for s in sources
    )
    summary.update(
        transmitted_fraction=throughput,
        incident_circle_fraction=throughput * summary["circle_fraction"],
    )
    if diffraction:
        summary["common_window_circle_radius_um"] = min(
            s["window_circle_radius_um"] for s, *_ in samples
        )
    return {
        "wavelengths_nm": lens.wavelengths,
        "wavelength_weights": lens.wavelength_weights or [1.0] * len(lens.wavelengths),
        "reference": spec.energy_reference,
        "reference_nm": lens.wavelengths[spec.line]
        if spec.energy_reference == "chief_ray"
        else None,
        "reference_xy_mm": (origin + center).tolist(),
        "rings": spec.rings,
        "grid": spec.grid,
        "radius_um": radius,
        "bin_width_um": bin_width,
        "source_width_um": width,
        "sources": sources,
        "summary": summary,
        "energy_curves": curves,
        "note": (
            "Optiland 原生逐色 FFT PSF，按像面像素中心积分；每色仅在有限 FFT 像面窗口内归一，"
            "线扩散按原像素宽度守恒重分箱，不外推窗外衍射尾部。"
            if diffraction
            else "Optiland 逐色实光线像面落点，六角瞳采样，按到达强度积分，不含衍射。"
        )
        + "各色使用各自入瞳追迹，按谱线权重×实测透过通量非相干合成，共用像面坐标保留横向色差。"
        "圈入能量以到达能量为分母；线扩散为正交积分后每 μm 的能量密度，显示窗外不重归一。"
        + (
            "扩展线源为像面等效均匀非相干线源，沿 S/T 分别与点响应卷积；"
            "假设局部空间不变，不是跨视场扩展照明追迹。"
            if width
            else ""
        ),
    }
