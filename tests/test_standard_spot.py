"""Native spot analysis and independent OS Optics paired geometric ray validation."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app, double_gauss
from opticcopilot.imaging import trace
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
