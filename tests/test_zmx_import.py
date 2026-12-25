"""Real Optiland-exported Cooke triplet and strict Zemax glass resolution."""

from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.model import Lens, glass_indices
from opticcopilot.tools import execute
from opticcopilot.zmx import _glass_catalogs, _material

SAMPLE = Path(__file__).resolve().parents[1] / "examples/cooke_triplet_optiland.zmx"


@pytest.fixture
def empty_catalogs(tmp_path, monkeypatch):
    monkeypatch.setenv("OPTICCOPILOT_ZEMAX_DATA", str(tmp_path))
    monkeypatch.delenv("OPTILAND_AGF_PATH", raising=False)
    # Isolate the legacy Optiland fallback path from packaged AGF availability.
    monkeypatch.setattr("opticcopilot.catalogs.builtin_catalogs", lambda: {})
    return tmp_path


def test_cooke_zmx_import_without_external_agf(empty_catalogs):
    from optiland.analysis.spot_diagram import SpotDiagram
    from optiland.samples.objectives import CookeTriplet

    with TestClient(app) as client:
        response = client.post(
            "/api/zmx",
            content=SAMPLE.read_bytes(),
            headers={"Content-Type": "application/octet-stream"},
        )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["primary_line"] == 1
    lens = Lens.model_validate(report["candidate"])
    assert [s.n for s in lens.surfaces] == [
        "hikari:SK16",
        1,
        "schott:F2",
        1,
        "hikari:SK16",
        1,
    ]
    assert report["glass_sources"][0]["source"] == "Optiland"
    assert report["glass_sources"][0]["requested"] == "SK16"
    assert report["glass_sources"][2]["resolved"] == "schott:F2"
    assert report["catalog_sources"] == [
        {"catalog": "hikari", "source": "Optiland"},
        {"catalog": "schott", "source": "Optiland"},
    ]
    assert len(report["lines"]) == 3 and all(
        f["arrived"] > 0 for line in report["lines"] for f in line["fields"]
    )
    native = SpotDiagram(CookeTriplet(), num_rings=21, distribution="uniform")
    actual = execute(
        "standard_spot",
        {
            "reference_line": 1,
            "sampling": 21,
            "distribution": "uniform",
            "include_points": True,
        },
        lens,
    )
    for row, field in zip(actual["fields"], native.data, strict=True):
        for series, rays in zip(row["wavelengths"], field, strict=True):
            assert series["arrived"] == 313
            np.testing.assert_allclose(
                series["spots_mm"], np.column_stack((rays.x, rays.y)), atol=1e-10
            )
    # Registered library samples use the same conversion path.
    samples = empty_catalogs / "Samples"
    samples.mkdir()
    (samples / SAMPLE.name).write_bytes(SAMPLE.read_bytes())
    shared = execute("zemax_sample", {"key": "Samples/" + SAMPLE.name}, None)
    assert shared["glass_sources"] == report["glass_sources"]


def test_exact_match_catalog_order_and_recorded_nd_vd(empty_catalogs):
    # F2 exists in both catalogs; no nd/Vd means the declared order wins.
    sources = _glass_catalogs(["HIKARI", "SCHOTT"])
    assert _material(["F2", "0", "0", "0", "0"], sources) == "hikari:F2"
    assert (
        _material(["F2", "0", "0", "0", "0"], _glass_catalogs(["SCHOTT", "HIKARI"]))
        == "schott:F2"
    )
    # The native export records actual optical constants to distinguish F2.
    assert (
        _material(["F2", "0", "0", "1.6200368335524609", "36.351379605603441"], sources)
        == "schott:F2"
    )
    assert _material(["sk16", "0"], sources) == "hikari:SK16"


def test_agf_priority_and_no_cross_catalog_or_model_fallback(empty_catalogs):
    glasscat = empty_catalogs / "Glasscat"
    glasscat.mkdir()
    # Actual SCHOTT N-BK7 Sellmeier coefficients, for the external catalog path.
    (glasscat / "SCHOTT.AGF").write_text(
        "NM N-BK7 2 0 1.5168 64.17 0 1 0\n"
        "CD 1.03961212 0.00600069867 0.231792344 0.0200179144 1.01046945 103.560653\n"
        "LD 0.3 2.5\n"
    )
    sources = _glass_catalogs(["SCHOTT", "HIKARI"])
    code = _material(["N-BK7", "0"], sources)
    assert code == "agf:SCHOTT:N-BK7"
    assert glass_indices(code, (587.5618,))[0] == pytest.approx(1.5168, abs=1e-5)
    assert _material(["SK16", "0"], sources) == "hikari:SK16"
    with pytest.raises(ValueError, match="没有同名牌号"):
        _material(["SK16", "0", "0", "1.6204", "60.25"], _glass_catalogs(["SCHOTT"]))
    with pytest.raises(ValueError, match="不会替换"):
        _material(["UNKNOWN", "0", "0", "1.62", "60"], sources)
    with pytest.raises(ValueError, match="不支持模型玻璃"):
        _material(["MODEL", "1", "0", "1.62", "60"], sources)
    # A supplied vendor catalog remains authoritative; do not silently fill a
    # missing entry with a differently versioned built-in material.
    (glasscat / "HIKARI.AGF").write_text(
        "NM OTHER 2 0 1.5168 64.17 0 1 0\n"
        "CD 1.03961212 0.00600069867 0.231792344 0.0200179144 1.01046945 103.560653\n"
        "LD 0.3 2.5\n"
    )
    with pytest.raises(ValueError, match="没有同名牌号"):
        _material(["SK16"], _glass_catalogs(["HIKARI", "SCHOTT"]))
