"""第 2 批偏振光瞳图、偏振透过率曲线与 ZOSPy 双引擎路由的真实 Optiland 回归测试。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.model import Lens
from opticcopilot.polarization import (
    PolarizationPupilMap,
    PolarizationRay,
    PolarizationTransmission,
    polarization_pupil_map,
    polarization_ray_trace,
    polarization_transmission,
)
from opticcopilot.zos_engine import ZEMAX_CAPABLE_TOOLS


def _cooke_uncoated() -> Lens:
    data = json.loads(Path("examples/cooke_triplet_optiland.json").read_text(encoding="utf-8"))
    for s in data["surfaces"]:
        s["coating"] = "fresnel"
    data["polarization"] = "unpolarized"
    return Lens.model_validate(data)


def _cooke_ideal() -> Lens:
    data = json.loads(Path("examples/cooke_triplet_optiland.json").read_text(encoding="utf-8"))
    for s in data["surfaces"]:
        s["coating"] = "ideal"
    data["polarization"] = "ignore"
    return Lens.model_validate(data)


def test_pupil_map_matches_single_polarization_ray_to_machine_precision():
    lens = _cooke_uncoated()
    field_deg = lens.fields[-1]
    pm = polarization_pupil_map(
        lens,
        PolarizationPupilMap(line=0, field_deg=field_deg, grid=9, input_state="L45"),
    )
    assert pm["arrived"] > 40
    assert pm["summary"]["mean_unpolarized_transmittance"] < 0.85
    assert pm["summary"]["max_diattenuation"] > 0.005

    # 任选 3 个不同瞳点，与单光线逐面偏振追迹比对至 1e-11 精度
    picked = [pm["samples"][0], pm["samples"][len(pm["samples"]) // 2], pm["samples"][-1]]
    for pt in picked:
        single = polarization_ray_trace(
            lens,
            PolarizationRay(
                line=0,
                field_deg=field_deg,
                px=pt["px"],
                py=pt["py"],
                input_state="L45",
            ),
        )
        assert single["arrived"]
        s = single["summary"]
        assert pt["transmittance"] == pytest.approx(s["transmittance"], abs=1e-11)
        assert pt["unpolarized_transmittance"] == pytest.approx(s["unpolarized_transmittance"], abs=1e-11)
        assert pt["diattenuation"] == pytest.approx(s["total_diattenuation"], abs=1e-11)
        assert pt["retardance_deg"] == pytest.approx(s["total_retardance_deg"], abs=1e-9)
        np.testing.assert_allclose(pt["stokes"], s["final_stokes"], atol=1e-11)


def test_on_axis_rotational_symmetry_and_ideal_coating_unit_transmission():
    lens_uncoated = _cooke_uncoated()
    pm = polarization_pupil_map(
        lens_uncoated,
        PolarizationPupilMap(line=0, field_deg=0.0, grid=9, input_state="H"),
    )
    by_coord = {(round(s["px"], 6), round(s["py"], 6)): s for s in pm["samples"]}
    # 旋转对称镜头轴上视场：点 (0.5, 0) 的 Tx 应严格等于点 (0, 0.5) 的 Ty
    assert by_coord[(0.5, 0.0)]["tx"] == pytest.approx(by_coord[(0.0, 0.5)]["ty"], abs=1e-11)
    assert by_coord[(0.5, 0.0)]["ty"] == pytest.approx(by_coord[(0.0, 0.5)]["tx"], abs=1e-11)

    lens_ideal = _cooke_ideal()
    pm_ideal = polarization_pupil_map(
        lens_ideal,
        PolarizationPupilMap(line=0, field_deg=lens_ideal.fields[-1], grid=7, input_state="RCP"),
    )
    assert pm_ideal["summary"]["min_transmittance"] == pytest.approx(1.0, abs=1e-12)
    assert pm_ideal["summary"]["max_diattenuation"] == pytest.approx(0.0, abs=1e-12)
    assert pm_ideal["summary"]["max_retardance_deg"] == pytest.approx(0.0, abs=1e-9)


def test_polarization_transmission_field_and_pupil_identities():
    lens = _cooke_uncoated()
    tf = polarization_transmission(
        lens,
        PolarizationTransmission(axis="field", points=7, rings=3, input_state="unpolarized"),
    )
    assert len(tf["curves"]) == len(lens.wavelengths)
    for curve in tf["curves"]:
        assert len(curve["rows"]) == 7
        for row in curve["rows"]:
            if row["unpolarized"] is not None:
                # 物理恒等式：无偏振透射率严格等于 (Tx + Ty) / 2
                assert row["unpolarized"] == pytest.approx(0.5 * (row["tx"] + row["ty"]), abs=1e-12)
                assert 0.0 < row["unpolarized"] < 1.0

    tp = polarization_transmission(
        lens,
        PolarizationTransmission(line=0, axis="py", field_deg=lens.fields[-1], points=11, input_state="H"),
    )
    assert len(tp["curves"]) == 1
    assert len(tp["curves"][0]["rows"]) == 11
    for row in tp["curves"][0]["rows"]:
        if row["unpolarized"] is not None:
            assert row["unpolarized"] == pytest.approx(0.5 * (row["tx"] + row["ty"]), abs=1e-12)
            assert row["input"] == pytest.approx(row["tx"], abs=1e-12)


def test_http_endpoints_and_zos_engine_registration():
    assert "polarization_pupil_map" in ZEMAX_CAPABLE_TOOLS
    assert "polarization_transmission" in ZEMAX_CAPABLE_TOOLS

    lens = _cooke_uncoated()
    with TestClient(app) as client:
        r1 = client.post(
            "/api/tool/polarization_pupil_map",
            json={"lens": lens.model_dump(), "args": {"line": 0, "field_deg": 0.0, "grid": 7, "input_state": "H"}},
        )
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["arrived"] > 20
        assert d1["summary"]["mean_unpolarized_transmittance"] < 0.9

        r2 = client.post(
            "/api/tool/polarization_transmission",
            json={"lens": lens.model_dump(), "args": {"axis": "field", "points": 5, "rings": 2}},
        )
        assert r2.status_code == 200, r2.text
        d2 = r2.json()
        assert len(d2["curves"]) == len(lens.wavelengths)
        assert d2["curves"][0]["summary"]["max_polarization_split"] >= 0.0
