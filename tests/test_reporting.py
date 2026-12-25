from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.imaging import trace
from opticcopilot.model import Lens
from opticcopilot.tools import execute

lens = Lens.model_validate_json(
    (Path(__file__).resolve().parents[1] / "examples/singlet.json").read_bytes()
)


def test_professional_report_real_configuration_metrics_and_constraints():
    params = {
        "rings": 4,
        "grid": 64,
        "frequency_lp_mm": 40,
        "version": {
            "id": "rev1",
            "branch": "main",
            "reason": "初始复核",
            "state": "saved",
        },
        "limits": {
            "max_rms_um": 0.1,
            "min_ray_fraction": 0.1,
            "min_mtf": 0.005,
            "frequency_lp_mm": 20,
            "configurations": [
                {
                    "name": "调焦",
                    "offsets": [{"surface": 2, "parameter": "gap", "delta": 1}],
                }
            ],
        },
    }
    with TestClient(app) as client:
        response = client.post(
            "/api/tool/professional_report",
            json={"lens": lens.model_dump(), "args": params},
        )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["complete"] and report["constraints_status"] == "violated"
    assert report["sampling"]["fft_grid"] == 64
    assert report["input"]["args"]["version"]["id"] == "rev1"
    assert len(report["states"]) == 2
    rows = []
    for state in report["states"]:
        variant = Lens.model_validate(state["lens"])
        actual = trace(
            variant,
            rings=4,
            frequency=40,
            grid=64,
            with_distortion=True,
            with_chief=True,
        )
        for line in actual:
            for field in line["fields"]:
                matching = next(
                    row
                    for row in report["conditions"]
                    if row["configuration"] == state["name"]
                    and row["wavelength_nm"] == line["wavelength_nm"]
                    and row["field_deg"] == field["field_deg"]
                )
                assert matching["rms_um"] == pytest.approx(field["rms_um"])
                assert matching["mtf_t"] == pytest.approx(field["mtf"]["T"]["value"])
                assert matching["mtf_s"] == pytest.approx(field["mtf"]["S"]["value"])
                rows.append(matching)
    assert report["worst"]["rms_um"]["rms_um"] == max(r["rms_um"] for r in rows)
    assert any(state["evaluation"]["violations"] for state in report["states"])


def test_version_compare_common_conditions_and_geometry():
    raw = lens.model_dump()
    raw["surfaces"][-1]["gap"] += 1
    raw["fields"] = [0, 2, 5]
    raw["epd"] = 6
    report = execute(
        "version_compare",
        {"other": raw, "report": {"rings": 4, "grid": 64, "frequency_lp_mm": 40}},
        lens,
    )
    assert report["complete"]
    assert report["original_hashes"]["before"] != report["original_hashes"]["after"]
    assert report["common_conditions"]["fields"] == lens.fields
    assert report["after"]["input"]["lens"]["epd"] == lens.epd
    assert (
        report["after"]["input"]["lens"]["surfaces"][-1]["gap"]
        == raw["surfaces"][-1]["gap"]
    )
    assert report["differences"]["surfaces"][0]["surface"] == 2
    assert len(report["conditions"]) == len(lens.fields) * len(lens.wavelengths)
    assert any(
        abs(row["metrics"]["rms_um"]["delta"]) > 0.01 for row in report["conditions"]
    )
    assert (
        report["before"]["constraints_status"]
        == report["after"]["constraints_status"]
        == "not_declared"
    )
    assert report["before"]["states"][0]["evaluation"]["violations"] == []


def test_report_can_be_replayed_and_missing_configuration_is_explicit():
    spec = {
        "rings": 4,
        "grid": 64,
        "frequency_lp_mm": 40,
        "limits": {
            "configurations": [
                {
                    "name": "坏工况",
                    "offsets": [{"surface": 2, "parameter": "gap", "delta": -100}],
                }
            ]
        },
    }
    result = execute("professional_report", spec, lens)
    assert not result["complete"]
    assert result["constraints_status"] == "not_evaluated"
    assert result["states"][1]["error"]
    assert result["conditions"]
    replay = execute(
        "professional_report",
        result["input"]["args"],
        Lens.model_validate(result["input"]["lens"]),
    )
    assert replay["lens_sha256"] == result["lens_sha256"]
    assert replay["conditions"] == result["conditions"]


def test_version_compare_rejects_incompatible_spectral_indices():
    raw = lens.model_dump()
    raw["wavelengths"] = [650]
    raw["surfaces"][0]["n"] = [1.5]
    with pytest.raises(ValueError, match="折射率数组"):
        execute("version_compare", {"other": raw}, lens)
