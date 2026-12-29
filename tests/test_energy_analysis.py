import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from optiland.psf.fft import FFTPSF

from opticcopilot.agent import _brief
from opticcopilot.api import app
from opticcopilot.imaging import normalized_field, optic
from opticcopilot.model import Lens
from opticcopilot.tools import execute


@pytest.fixture
def lens():
    # Actual Cooke triplet with catalog glass and three physical spectral lines.
    data = json.loads(
        (
            Path(__file__).resolve().parents[1] / "examples/cooke_triplet_optiland.json"
        ).read_text()
    )
    data.update(wavelength_weights=[1, 3, 2])
    return Lens.model_validate(data)


def native_samples(lens, line, field, diffraction, rings, grid):
    system = optic(lens, line)
    fy = normalized_field(system, field)
    wave = system.primary_wavelength
    system.trace(0, fy, wave, rings, "hexapolar")
    group = system.surfaces
    xy = np.column_stack((group.x[-1], group.y[-1]))
    power = np.asarray(group.intensity[-1])
    ok = (power > 0) & np.isfinite(xy).all(axis=1)
    flux = power[ok].sum() / len(power)
    chief = system.trace_generic(0, fy, 0.0, 0.0, wave)
    center = np.array([chief.x[0], chief.y[0]]) * 1000
    if diffraction:
        psf = FFTPSF(system, (0, fy), "primary", num_rays=grid, grid_size=grid * 2)
        image = np.asarray(psf.psf)
        x, _ = psf.cross_section(axis="x", through="center")
        y, _ = psf.cross_section(axis="y", through="center")
        xx, yy = np.meshgrid(x, y)
        xy = np.column_stack((xx.ravel(), yy.ravel())) + center
        mass = image.ravel() / image.sum()
    else:
        xy = xy[ok] * 1000
        mass = power[ok] / power[ok].sum()
    return xy, mass, flux, center


@pytest.mark.parametrize("kind", ["diffraction_energy", "geometric_energy"])
@pytest.mark.parametrize("reference", ["chief_ray", "centroid"])
def test_real_polychromatic_energy_and_line_integrals(lens, kind, reference):
    diffraction = kind == "diffraction_energy"
    spec = {
        "kind": kind,
        "field_deg": 14,
        "line": 1,
        "rings": 6,
        "grid": 64,
        "energy_reference": reference,
        "energy_radius_um": 100,
        "energy_bins": 101,
        "source_width_um": 25,
    }
    response = TestClient(app).post(
        "/api/tool/engineering", json={"lens": lens.model_dump(), "args": spec}
    )
    assert response.status_code == 200, response.text
    d = response.json()
    samples = [native_samples(lens, i, 14, diffraction, 6, 64) for i in range(3)]
    colors = np.array([s[2] * w for s, w in zip(samples, lens.wavelength_weights)])
    weights = colors / colors.sum()
    center = (
        samples[1][3]
        if reference == "chief_ray"
        else sum(w * (m @ xy) for w, (xy, m, _, _) in zip(weights, samples))
    )
    np.testing.assert_allclose(np.array(d["reference_xy_mm"]) * 1000, center, atol=1e-8)
    curves = d["energy_curves"]
    radii = np.asarray(curves["radius_um"])
    edges = np.asarray(curves["bin_edges_um"])
    total = np.zeros(len(radii))
    total_lsf = np.zeros(len(edges) - 1)
    total_extended = np.zeros_like(total_lsf)
    for w, (xy, mass, flux, _), item, source in zip(
        weights, samples, curves["series"], d["sources"]
    ):
        r = np.linalg.norm(xy - center, axis=1)
        ee = np.array([mass[r <= R + 1e-9].sum() for R in radii])
        # At exactly zero radius, roundoff may move the physically centered sample.
        np.testing.assert_allclose(item["encircled"][1:], ee[1:], atol=1e-8)
        total += w * np.asarray(item["encircled"])
        np.testing.assert_allclose(source["normalized_weight"], w)
        np.testing.assert_allclose(source["flux"], flux)
        x = xy[:, 0] - center[0]
        if diffraction:
            # Integrate the native pixel-cell width rather than concentrating
            # pixel energy at a zero-width position.
            pixel = source["pixel_x_um"]
            cdf = np.array(
                [
                    np.sum(mass * np.clip((e - x + pixel / 2) / pixel, 0, 1))
                    for e in edges
                ]
            )
            expected = np.diff(cdf)
        else:
            expected = np.histogram(x, bins=edges, weights=mass)[0]
        np.testing.assert_allclose(
            item["lsf_s"], expected / d["bin_width_um"], atol=1e-9
        )
        total_lsf += w * expected
        # Independent direct integration of uniform translated point images.
        if diffraction:
            a, b = max(25, pixel), min(25, pixel)

            def uniform_sum_cdf(e, x=x, a=a, b=b):
                z = e - x + (a + b) / 2
                return np.where(
                    z <= 0,
                    0,
                    np.where(
                        z < b,
                        z * z / (2 * a * b),
                        np.where(
                            z <= a,
                            (z - b / 2) / a,
                            np.where(z < a + b, 1 - (a + b - z) ** 2 / (2 * a * b), 1),
                        ),
                    ),
                )

            cdf = np.array([mass @ uniform_sum_cdf(e) for e in edges])
        else:
            cdf = np.array(
                [np.sum(mass * np.clip((e - x + 12.5) / 25, 0, 1)) for e in edges]
            )
        expanded = np.diff(cdf)
        np.testing.assert_allclose(
            item["extended_s"], expanded / d["bin_width_um"], atol=1e-9
        )
        total_extended += w * expanded
        assert source["extended_strip_s_fraction"] == pytest.approx(expanded.sum())
    np.testing.assert_allclose(curves["total"]["encircled"], total, atol=1e-10)
    np.testing.assert_allclose(
        curves["total"]["lsf_s"], total_lsf / d["bin_width_um"], atol=1e-9
    )
    np.testing.assert_allclose(
        curves["total"]["extended_s"], total_extended / d["bin_width_um"], atol=1e-9
    )
    q = d["summary"]
    assert q["strip_s_fraction"] == pytest.approx(total_lsf.sum())
    assert q["extended_strip_s_fraction"] == pytest.approx(total_extended.sum())
    assert q["transmitted_fraction"] == pytest.approx(
        colors.sum() / sum(lens.wavelength_weights)
    )
    assert q["incident_circle_fraction"] == pytest.approx(
        q["circle_fraction"] * q["transmitted_fraction"]
    )
    assert 0 <= q["r50_um"] <= q["r80_um"] <= q["r90_um"] <= q["r95_um"] <= q["r99_um"]
    assert np.all(np.diff(curves["total"]["encircled"]) >= -1e-12)
    assert "summary" in _brief(d)
    assert execute("engineering", spec, lens)["summary"] == q
    if diffraction:
        assert q["common_window_circle_radius_um"] > 0


def test_small_window_never_renormalizes_and_clipping_changes_flux(lens):
    spec = {
        "kind": "geometric_energy",
        "field_deg": 14,
        "line": 1,
        "rings": 8,
        "energy_radius_um": 1,
        "energy_bins": 101,
    }
    d = execute("engineering", spec, lens)
    assert 0 < d["summary"]["circle_fraction"] < 1
    assert d["summary"]["strip_t_fraction"] < 1
    auto = execute("engineering", dict(spec, energy_radius_um=0), lens)
    assert auto["summary"]["r80_um"] == d["summary"]["r80_um"]
    assert auto["summary"]["circle_fraction"] > d["summary"]["circle_fraction"]
    values = lens.model_dump()
    values["surfaces"][0]["clear"] = 3.0
    clipped = execute(
        "engineering", dict(spec, field_deg=0), Lens.model_validate(values)
    )
    nominal = execute("engineering", dict(spec, field_deg=0), lens)
    assert (
        clipped["summary"]["transmitted_fraction"]
        < nominal["summary"]["transmitted_fraction"]
    )
    assert any(s["arrived"] < s["launched"] for s in clipped["sources"])
