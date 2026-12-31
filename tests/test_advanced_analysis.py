import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.imaging import normalized_field, optic, polychromatic
from opticcopilot.model import Lens
from opticcopilot.tools import execute

client = TestClient(app)


def two_color_lens(clipped=False):
    values = json.loads(
        (Path(__file__).resolve().parents[1] / "examples/singlet.json").read_text()
    )
    values.update(wavelengths=[486.1, 656.3], wavelength_weights=[2, 1])
    values["surfaces"][0]["n"] = [1.505, 1.495]
    if clipped:
        values["surfaces"][1]["clear"] = 3
    return Lens.model_validate(values)


def engineering(lens, kind, **kwargs):
    args = {
        "kind": kind,
        "rings": 4,
        "grid": 64,
        "frequency": 40,
        "steps": 1,
        "frequency_samples": 7,
        "map_size": 3,
    }
    args.update(kwargs)
    response = client.post(
        "/api/tool/engineering", json={"lens": lens.model_dump(), "args": args}
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("remove_tilt", [False, True])
def test_wave_distributions_keep_actual_pupil_samples(remove_tilt):
    lens = two_color_lens(clipped=True)
    spec = {"field_deg": 0, "remove_tilt": remove_tilt}
    spectrum = engineering(lens, "wave_rms_spectrum", **spec)
    focus = engineering(lens, "wave_rms_focus", **spec)
    field = engineering(lens, "wave_rms_map", **spec)
    assert len(spectrum["points"]) == 2
    assert len(focus["points"]) == 6
    assert len(field["points"]) == 10
    for i, point in enumerate(spectrum["points"]):
        single = execute("wavefront", dict(line=i, rings=4, **spec), lens)
        assert point["rms_waves"] == pytest.approx(single["rms_waves"])
        assert point["rms_nm"] == pytest.approx(
            point["rms_waves"] * point["wavelength_nm"]
        )
        assert point["launched"] == single["launched"]
        assert point["arrived"] == single["arrived"] < single["launched"]
        mid = next(
            p
            for p in focus["points"]
            if p["wavelength_nm"] == point["wavelength_nm"] and p["dz_mm"] == 0
        )
        axis = next(
            p
            for p in field["points"]
            if p["wavelength_nm"] == point["wavelength_nm"] and p["x"] == p["y"] == 0
        )
        assert mid["rms_waves"] == pytest.approx(point["rms_waves"])
        assert axis["rms_waves"] == pytest.approx(point["rms_waves"])
    assert focus["points"][0]["rms_waves"] != pytest.approx(
        spectrum["points"][0]["rms_waves"]
    )


def test_wavefront_uses_same_numbered_xy_field_for_fit_and_zero_defocus():
    values = two_color_lens().model_dump()
    values.update(fields=[0, 0], fields_x=[0, 5])
    lens = Lens.model_validate(values)
    with pytest.raises(ValueError, match="多个 X"):
        execute("wavefront", {"field_deg": 0}, lens)
    opd = execute("wavefront", dict(field_number=2, rings=4), lens)
    fit = execute("zernike", dict(field_number=2, rings=4, terms=10), lens)
    assert opd["hx"] == pytest.approx(1)
    assert opd["hy"] == pytest.approx(0)
    assert fit["rms_waves"] == pytest.approx(opd["rms_waves"])
    for kind in ("wave_rms_spectrum", "wave_rms_focus"):
        result = engineering(lens, kind, field_number=2)
        mid = next(p for p in result["points"] if p["dz_mm"] == 0 and p["wavelength_nm"] == lens.wavelengths[0])
        for record in (opd, fit, result, mid):
            assert (record["field_number"], record["field_x"], record["field_deg"], record["field_unit"]) == (2, 5, 0, "°")
        assert mid["rms_waves"] == pytest.approx(opd["rms_waves"])


def test_zernike_field_table_and_negative_axis_use_distinct_coordinates():
    values = two_color_lens().model_dump()
    values.update(fields=[0, 4, 4], fields_x=[0, 3, -3])
    lens = Lens.model_validate(values)
    params = dict(rings=4, terms=10, basis="standard")
    table = execute("zernike", dict(scan="fields", **params), lens)
    assert table["complete"]
    assert [r["field_number"] for r in table["fields"]] == [1, 2, 3]
    np.testing.assert_allclose([(r["hx"], r["hy"]) for r in table["fields"]],
                               [(0, 0), (0.6, 0.8), (-0.6, 0.8)], rtol=0, atol=1e-12)
    axis = execute("zernike", dict(scan="-X", **params), lens)
    assert axis["complete"]
    np.testing.assert_allclose([(r["hx"], r["hy"], r["field_deg"]) for r in axis["fields"]],
                               [(0, 0, 0), (-1, 0, 5)], rtol=0, atol=1e-12)


def test_polychromatic_focus_and_spatial_mtf_agree():
    lens = two_color_lens()
    nominal = lens.model_dump()
    focus = engineering(lens, "poly_focus_mtf", field_deg=5)
    z0 = focus["samples"][1]
    f = focus["frequencies_lp_mm"]
    ref = polychromatic(lens, 5, f, 4, 64)
    for key in ("S", "T"):
        np.testing.assert_allclose(z0["mtf"][key], ref["mtf"][key], atol=1e-10)
        assert z0["mtf"][key][0] == pytest.approx(1)
    assert sum(s["normalized_weight"] for s in z0["sources"]) == pytest.approx(1)
    assert z0["sources"][0]["normalized_weight"] == pytest.approx(2 / 3)
    assert z0["sources"][1]["dy_um"] != pytest.approx(0)
    assert z0["sources"][0]["pupil_arrived"] <= z0["sources"][0]["pupil_launched"]
    assert focus["samples"][0]["mtf"]["T"] != z0["mtf"]["T"]

    # Spatial MTF on the same frequency grid agrees with independent line OTFs.
    surface = engineering(lens, "mtf3d", field_deg=5, frequency_samples=13)
    matrix = np.asarray(surface["mtf2d"], dtype=float)
    np.testing.assert_allclose(matrix[6, 6:], z0["mtf"]["S"], atol=1e-10)
    np.testing.assert_allclose(matrix[6:, 6], z0["mtf"]["T"], atol=1e-10)
    signed = polychromatic(lens, 5, surface["frequencies_lp_mm"], 4, 64)["mtf"]
    np.testing.assert_allclose(matrix[6], signed["S"], atol=1e-10)
    np.testing.assert_allclose(matrix[:, 6], signed["T"], atol=1e-10)
    np.testing.assert_allclose(matrix, matrix[::-1, ::-1], atol=1e-10)
    assert surface["png"]
    out = engineering(lens, "mtf3d", field_deg=5, frequency=10000)
    assert out["mtf2d"][0][0] is None
    assert out["mtf2d"][3][3] == pytest.approx(1)
    assert lens.model_dump() == nominal


def test_geometric_focus_keeps_real_ray_image_shift():
    lens = two_color_lens()
    focus = engineering(lens, "geometric_focus_mtf", field_deg=5)
    mid = focus["samples"][1]
    freq = np.array(focus["frequencies_lp_mm"])
    points, power = [], []
    # Compute uncentered common-image ray OTF directly and compare independent aggregation.
    for i, spectral_weight in enumerate(lens.wavelength_weights):
        system = optic(lens, i)
        system.trace(
            0, normalized_field(system, 5), system.primary_wavelength, 4, "hexapolar"
        )
        group = system.surfaces
        x, y, w = [
            np.asarray(v[-1]).ravel() for v in (group.x, group.y, group.intensity)
        ]
        ok = (w > 0) & np.isfinite(x + y + w)
        points.append(np.column_stack([x[ok], y[ok]]))
        power.append(spectral_weight * w[ok] / len(w))
    xy = np.concatenate(points)
    weight = np.concatenate(power)
    weight /= weight.sum()
    for axis, k in enumerate(("S", "T")):
        expected = np.abs(np.exp(-2j * np.pi * np.outer(freq, xy[:, axis])) @ weight)
        np.testing.assert_allclose(mid["mtf"][k], expected, atol=1e-10)
        assert mid["mtf"][k][0] == pytest.approx(1)
    assert focus["samples"][0]["mtf"]["T"] != mid["mtf"]["T"]
    assert mid["sources"][1]["dy_um"] != pytest.approx(0)
