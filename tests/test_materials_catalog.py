import hashlib
import math

import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.materials_catalog import D_LINE, GlassCatalog, glass_catalog
from opticcopilot.model import glass_indices
from opticcopilot.tools import INDEPENDENT_TOOLS, execute


@pytest.fixture
def catalog_dir(tmp_path, monkeypatch):
    glass = tmp_path / "Glasscat"
    glass.mkdir()
    monkeypatch.setenv("OPTICCOPILOT_ZEMAX_DATA", str(tmp_path))
    monkeypatch.delenv("OPTILAND_AGF_PATH", raising=False)
    # Deterministic fixture exercising the actual AGF Sellmeier formula and IT model.
    raw = b"""CC TEST catalog revision 2026-01
NM TEST-A 2 0 1.5168 64.17 0 1 0
GC test material
ED 7.1 8.3 2.51 -0.0009 0
CD 1.03961212 0.00600069867 0.231792344 0.0200179144 1.01046945 103.560653
TD 1.86e-06 1.31e-08 -1.37e-11 4.34e-07 6.27e-10 0.17 20
OD 1.2
LD 0.3 2.5
IT 0.4 0.81 10
IT 0.6 0.9 10
IT 0.7 0.92 10
NM TEST-B 2 0 1.5168 64.17 1 2 0
CD 1.03961212 0.00600069867 0.231792344 0.0200179144 1.01046945 103.560653
LD 0.3 2.5
"""
    path = glass / "LAB.AGF"
    path.write_bytes(raw)
    return path, hashlib.sha256(raw).hexdigest()


def test_exact_glass_names_precede_variants_before_pagination():
    page = glass_catalog(GlassCatalog(operation="browse", query="n-bk7", limit=3))
    assert page["matches"] > 3
    assert all(row["code"].split(":")[-1] == "N-BK7" for row in page["rows"])


def test_catalog_inventory_real_agf_provenance_and_pagination(catalog_dir):
    path, digest = catalog_dir
    data = glass_catalog(GlassCatalog(operation="catalogs"))
    item = next(c for c in data["catalogs"] if c["id"] == "agf:LAB")
    assert item["count"] == 2
    assert item["catalog_version"] == "TEST catalog revision 2026-01"
    assert item["sha256"] == digest
    assert item["file"] == path.name
    specs = {"operation": "browse", "catalog": "agf:lab", "limit": 1}
    first = execute("glass_catalog", specs, None)
    second = execute("glass_catalog", {**specs, "offset": 1}, None)
    assert first["matches"] == second["matches"] == 2
    assert first["rows"][0]["code"] == "agf:LAB:TEST-A"
    assert second["rows"][0]["code"] == "agf:LAB:TEST-B"
    assert first["rows"][0]["status"] == "preferred"
    assert second["rows"][0]["excluded_from_substitution"] is True


def test_real_agf_diagram_thermal_and_missing_data(catalog_dir):
    data = glass_catalog(GlassCatalog(operation="diagram", catalog="agf:LAB"))
    a, b = data["rows"]
    assert a["nd"] == pytest.approx(1.5168, abs=1e-5)
    assert a["vd"] == pytest.approx(64.17, abs=0.02)
    assert a["cte_ppm_k"] == 7.1
    p = 1.0
    plus, minus = (
        glass_indices(a["code"], (D_LINE,), 20 + t, p)[0] for t in (0.1, -0.1)
    )
    n0 = glass_indices(a["code"], (D_LINE,), 20, p)[0]
    expected = ((plus - minus) / 0.2) / (n0 - 1) * 1e6 - 7.1
    assert a["thermal_power_ppm_k"] == pytest.approx(expected)
    assert b["thermal_power_ppm_k"] is None
    assert b["cte_ppm_k"] is None


def test_material_compare_http_real_transmission_and_optical_deltas(catalog_dir):
    assert "glass_catalog" in INDEPENDENT_TOOLS
    args = {
        "operation": "compare",
        "materials": ["agf:LAB:TEST-A", "agf:LAB:TEST-B", "schott:N-F2"],
        "wavelengths": [400, 600, 700, 800],
        "thickness_mm": 20,
    }
    with TestClient(app) as client:
        r = client.post("/api/tool/glass_catalog", json={"args": args})
    assert r.status_code == 200, r.text
    a, b, c = r.json()["rows"]
    assert a["internal_transmission"][:3] == pytest.approx([0.81**2, 0.9**2, 0.92**2])
    assert a["internal_transmission"][3] is None  # no extrapolation
    assert b["internal_transmission"] == [None] * 4
    assert b["delta_n_rms"] == pytest.approx(0)
    assert c["nd"] == pytest.approx(1.62005, abs=1e-5)
    assert c["provenance"]["package_version"] == "0.7.0"
    assert len(c["provenance"]["sha256"]) == 64
    assert c["internal_transmission"][0] > 0
    assert c["delta_n_rms"] > 0
    assert math.isclose(
        c["delta_n_rms"], math.sqrt(sum(x * x for x in c["delta_n"]) / 4)
    )
