"""Native spot analysis and independent OS Optics paired geometric ray validation."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app, double_gauss
from opticcopilot.imaging import optic, trace
from opticcopilot.tools import execute


@pytest.mark.parametrize("reference", ["centroid", "chief_ray"])
def test_standard_spot_is_native_optiland(reference):
    lens = double_gauss()
    with TestClient(app) as client:
        response = client.post(
            "/api/tool/standard_spot",
            json={
                "lens": lens.model_dump(),
                "args": {"reference": reference, "sampling": 8},
            },
        )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["engine"].endswith("SpotDiagram")
    assert report["png"]
    assert report["launched_per_field"] == 217
    for row, old in zip(
        report["fields"], trace(lens, rings=8, detail=True)[0]["fields"], strict=True
    ):
        points = np.asarray(row["spots_mm"])
        centered_um = (points - row["center_mm"]) * 1000
        assert row["rms_um"] == pytest.approx(
            np.sqrt(np.mean(np.sum(centered_um**2, axis=1)))
        )
        assert row["geo_um"] == pytest.approx(
            np.max(np.linalg.norm(centered_um, axis=1))
        )
        assert row["arrived"] == old["arrived"]
        if reference == "centroid":
            np.testing.assert_allclose(centered_um, old["spots_um"], atol=1e-8)
            assert row["rms_um"] == pytest.approx(old["rms_um"], abs=1e-8)


def test_os_optics_trace_same_pupil_double_gauss():
    lens = double_gauss()
    report = execute(
        "standard_spot",
        {
            "sampling": 8,
            "reference": "centroid",
            "compare_os": True,
            "include_points": True,
        },
        lens,
    )
    assert "comparison_error" not in report, report.get("comparison_error")
    compare = report["comparison"]
    assert compare["epd_mm"] == pytest.approx(25)
    for spot, field in zip(report["fields"], compare["rows"], strict=True):
        assert field["paired"] == field["launched"] == 217
        assert field["clipping_mismatches"] == 0
        assert field["os_rms_um"] == pytest.approx(spot["rms_um"], abs=1e-7)
        assert field["os_geo_um"] == pytest.approx(spot["geo_um"], abs=1e-7)
        assert field["max_intersection_difference_um"] < 1e-7
        assert len(field["paired_points_mm"]) == 217


def test_uniform_spot_and_unsupported_os_conditions():
    lens = double_gauss()
    report = execute("standard_spot", {"distribution": "uniform", "sampling": 9}, lens)
    assert report["distribution"] == "uniform"
    assert report["launched_per_field"] != 217
    data = lens.model_dump()
    data["aiming"] = "iterative"
    other = execute(
        "standard_spot",
        {"compare_os": True, "sampling": 2},
        type(lens).model_validate(data),
    )
    assert "近轴瞄准" in other["comparison_error"]
    assert other["fields"]


def _three_color_lens():
    """Actual dispersive prescription, not precomputed spot coordinates."""
    lens = double_gauss().model_dump()
    lens["wavelengths"] = [480, 550, 650]
    lens["wavelength_weights"] = [1, 3, 2]
    for surface in lens["surfaces"]:
        if isinstance(surface["n"], (int, float)) and surface["n"] != 1:
            n = surface["n"]
            surface["n"] = [n + 0.004, n, n - 0.004]
    return type(double_gauss()).model_validate(lens)


def test_spot_counts_and_monochromatic_centroids_share_the_same_pupil():
    lens = _three_color_lens()
    matrix = execute("spot_matrix", {"rings": 12}, lens)
    standard = execute("standard_spot", {"sampling": 12, "reference_line": 1}, lens)
    assert standard["pupil_reference"] == matrix["pupil_reference"] == "per_wavelength"
    for j, line in enumerate(matrix["lines"]):
        footprint = execute("footprint", {"line": j, "surface": 1, "rings": 12}, lens)
        for field, cell, hit in zip(standard["fields"], line["fields"], footprint["fields"], strict=True):
            wave = field["wavelengths"][j]
            assert wave["pupil_reference_nm"] == line["wavelength_nm"]
            assert field["field_number"] == cell["field_number"] == hit["field_number"]
            assert wave["launched"] == cell["launched"] == hit["launched"]
            assert wave["arrived"] == cell["arrived"] == hit["arrived"]
            assert wave["centroid_rms_um"] == pytest.approx(cell["rms_um"], abs=1e-8)
            assert wave["rms_um"] == pytest.approx(
                np.hypot(cell["rms_um"], 1000 * np.linalg.norm(np.subtract(cell["centroid_mm"], field["center_mm"])))
            )


@pytest.mark.parametrize("reference", ["chief_ray", "centroid"])
def test_polychromatic_standard_spot_keeps_common_image_reference(reference):
    lens = _three_color_lens()
    with TestClient(app) as client:
        response = client.post(
            "/api/tool/standard_spot",
            json={
                "lens": lens.model_dump(),
                "args": {
                    "reference": reference,
                    "reference_line": 1,
                    "pupil_reference": "common",
                    "sampling": 8,
                    "symbols": True,
                    "airy_disk": True,
                },
            },
        )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["wavelengths_nm"] == lens.wavelengths
    assert result["reference_nm"] == 550
    assert result["launched_per_field"] == 3 * 217
    assert result["color_by"] == "wavelength"
    assert result["png"]
    for row in result["fields"]:
        series = row["wavelengths"]
        assert [s["wavelength_nm"] for s in series] == lens.wavelengths
        assert row["arrived"] == sum(s["arrived"] for s in series)
        assert all(s["arrived"] > 0 for s in series)
        points = np.concatenate([s["spots_mm"] for s in series])
        weights = np.concatenate(
            [np.full(s["arrived"], s["weight"] / s["launched"]) for s in series]
        )
        center = np.asarray(row["center_mm"])
        if reference == "centroid":
            np.testing.assert_allclose(
                center, np.average(points, axis=0, weights=weights), atol=1e-10
            )
        else:
            ref = execute(
                "standard_spot",
                {"line": 1, "field_deg": row["field_deg"], "sampling": 8},
                lens,
            )
            np.testing.assert_allclose(
                center, ref["fields"][0]["center_mm"], atol=1e-10
            )
        radii = np.linalg.norm(points - center, axis=1) * 1000
        assert row["rms_um"] == pytest.approx(
            np.sqrt(np.average(radii**2, weights=weights))
        )
        assert row["geo_um"] == pytest.approx(radii.max())
        if row["field_deg"] > 0:
            # Each color must retain its own absolute image height (lateral color),
            # not be shifted independently into the center of its spot panel.
            heights = [np.mean(s["spots_mm"], axis=0)[1] for s in series]
            assert np.ptp(heights) > 1e-4
        # Native polychromatic trace shares the primary entrance pupil; a
        # separate monochromatic optic would change the pupil reference.
        from optiland.analysis.spot_diagram import SpotDiagram

        native = SpotDiagram(
            optic(lens, 1, all_wavelengths=True),
            fields=lens.fields.index(row["field_deg"]),
            num_rings=8,
            distribution="hexapolar",
        )
        for series_row, native_row in zip(series, native.data[0], strict=True):
            np.testing.assert_allclose(
                series_row["spots_mm"],
                np.column_stack((native_row.x, native_row.y)),
                atol=1e-10,
            )


def test_standard_spot_user_settings_even_square_and_manual_scale():
    lens = _three_color_lens()
    with TestClient(app) as client:
        response = client.post(
            "/api/tool/standard_spot",
            json={
                "lens": lens.model_dump(),
                "args": {
                    "line": 2,
                    "field_deg": 10,
                    "distribution": "uniform",
                    "sampling": 6,
                    "color_by": "field",
                    "symbols": False,
                    "plot_scale_um": 100,
                },
            },
        )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["wavelengths_nm"] == [650]
    assert data["reference_nm"] == 650
    assert data["plot_scale_um"] == 100
    assert data["color_by"] == "field" and not data["symbols"]
    assert [f["field_deg"] for f in data["fields"]] == [10]
    assert data["launched_per_field"] == 16  # 6x6 grid, masked to circular pupil
    assert data["fields"][0]["arrived"] == len(data["fields"][0]["spots_mm"])
    random = execute(
        "standard_spot",
        {"line": 0, "field_deg": 10, "distribution": "random", "sampling": 4},
        lens,
    )
    assert random["launched_per_field"] == 61
    assert random["fields"][0]["arrived"] > 0


def test_polychromatic_os_comparison_keeps_wavelength_identity():
    lens = _three_color_lens()
    result = execute(
        "standard_spot",
        {"sampling": 2, "field_deg": 10, "compare_os": True, "include_points": True},
        lens,
    )
    assert "comparison_error" not in result, result.get("comparison_error")
    assert [c["wavelength_nm"] for c in result["comparisons"]] == lens.wavelengths
    for c in result["comparisons"]:
        row = c["rows"][0]
        assert row["field_deg"] == 10 and row["paired"] == 19
        assert row["max_intersection_difference_um"] < 1e-7


def test_optiland_cooke_triplet_native_sample_absolute_hits():
    from pathlib import Path

    from optiland.analysis.spot_diagram import SpotDiagram
    from optiland.samples.objectives import CookeTriplet

    lens = type(double_gauss()).model_validate_json(
        (
            Path(__file__).resolve().parents[1] / "examples/cooke_triplet_optiland.json"
        ).read_text()
    )
    native = SpotDiagram(CookeTriplet(), num_rings=21, distribution="uniform")
    actual = execute(
        "standard_spot",
        {
            "reference_line": 1,
            "pupil_reference": "common",
            "sampling": 21,
            "distribution": "uniform",
            "include_points": True,
        },
        lens,
    )
    assert actual["wavelengths_nm"] == [480, 550, 650]
    assert actual["launched_per_field"] == 939
    for row, native_field, chief in zip(
        actual["fields"],
        native.data,
        native.generate_chief_rays_centers(0.55),
        strict=True,
    ):
        np.testing.assert_allclose(row["center_mm"], chief, atol=1e-10)
        for series, source in zip(row["wavelengths"], native_field, strict=True):
            assert series["arrived"] == 313
            np.testing.assert_allclose(
                series["spots_mm"], np.column_stack((source.x, source.y)), atol=1e-10
            )


def test_polychromatic_native_coating_and_wavelength_order():
    data = _three_color_lens().model_dump()
    # Deliberately nonascending spectral table; exact n/k are still tied to each line.
    order = [2, 0, 1]
    data["wavelengths"] = [data["wavelengths"][j] for j in order]
    data["wavelength_weights"] = [data["wavelength_weights"][j] for j in order]
    for surface in data["surfaces"]:
        if isinstance(surface["n"], list):
            surface["n"] = [surface["n"][j] for j in order]
    data["polarization"] = "unpolarized"
    data["surfaces"][0].update(
        coating="film", layers=[{"n": 1.38, "thickness_nm": 95, "k": 0.0001}]
    )
    lens = type(double_gauss()).model_validate(data)
    report = execute(
        "standard_spot",
        {"reference_line": 2, "field_deg": 0, "sampling": 4, "include_points": True},
        lens,
    )
    assert report["wavelengths_nm"] == [650, 480, 550]
    for w in report["fields"][0]["wavelengths"]:
        separate = execute(
            "standard_spot",
            {"line": w["line"], "field_deg": 0, "sampling": 4, "include_points": True},
            lens,
        )["fields"][0]
        np.testing.assert_allclose(w["spots_mm"], separate["spots_mm"], atol=1e-10)
        np.testing.assert_allclose(
            w["intensity"], separate["intensity"], rtol=1e-8, atol=1e-10
        )


def test_fixed_plot_width_counts_visible_points_without_changing_trace():
    from opticcopilot.agent import _brief

    lens = double_gauss()
    args = {"sampling": 8, "include_points": True}
    auto = execute("standard_spot", args, lens)
    fixed = execute("standard_spot", {**args, "plot_scale_um": 20}, lens)
    assert auto["plot_scale_um"] == fixed["auto_plot_scale_um"] > 20
    brief = _brief(fixed)
    assert brief["plot_scale_um"] == 20
    assert brief["auto_plot_scale_um"] == auto["plot_scale_um"]
    counts = []
    for before, after in zip(auto["fields"], fixed["fields"], strict=True):
        cx, cy = before["center_mm"]
        outside = sum(
            abs(x - cx) > 0.010 or abs(y - cy) > 0.010
            for wave in before["wavelengths"]
            for x, y in wave["spots_mm"]
        )
        assert before["outside_plot"] == 0
        assert after["outside_plot"] == outside
        for key in ("arrived", "launched", "rms_um", "geo_um"):
            assert before[key] == pytest.approx(after[key])
        counts.append(outside)
    assert sum(counts) > 0
    assert [f["outside_plot"] for f in brief["fields"]] == counts
