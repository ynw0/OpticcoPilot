"""Real stock AGF data shipped with the application, separate from local overrides."""

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.catalogs import (
    BUILTIN_ARCHIVE,
    builtin_catalogs,
)
from opticcopilot.model import Lens, glass_indices
from opticcopilot.tools import execute

ROOT = Path(__file__).resolve().parents[1]
WAVES = (480.0, 550.0, 650.0)


@pytest.fixture
def no_external(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    managed = tmp_path / "user"
    monkeypatch.setenv("OPTICCOPILOT_ZEMAX_DATA", str(data))
    monkeypatch.setenv("OPTICCOPILOT_GLASSCAT_DIR", str(managed))
    monkeypatch.delenv("OPTILAND_AGF_PATH", raising=False)
    return data, managed


def test_packaged_inventory_and_invalid_original_records(no_external):
    items = execute("glass_catalog", {"operation": "catalogs"}, None)["catalogs"]
    assert len(items) == 61 and all(c["origin"] == "builtin" for c in items)
    native = [c for c in items if c["source"] == "Optiland"]
    agf = [c for c in items if c["source"] == "AGF"]
    assert len(native) == 15 and sum(c["count"] for c in native) == 1752
    assert len(agf) == 46 and sum(c["count"] for c in agf) == 3988
    assert sum(c["usable_count"] for c in agf) == 3985
    assert sum(c["unavailable_count"] for c in agf) == 3
    with ZipFile(BUILTIN_ARCHIVE) as z:
        assert len(z.namelist()) == 46 and all(
            n.lower().endswith(".agf") for n in z.namelist()
        )
        for c in agf:
            member = builtin_catalogs()[c["id"].split(":")[1].casefold()][3]
            assert hashlib.sha256(z.read(member)).hexdigest() == c["sha256"]
    invalid = [
        ("agf:builtin-HIKARI:E-F2", "牌号重复"),
        ("agf:builtin-SCHOTT:F2HTi", "记录缺失或无效"),
        ("agf:builtin-MISC:VACUUM", "不适用于当前系统"),
    ]
    for code, message in invalid:
        with pytest.raises(ValueError, match=message):
            glass_indices(code, (587.5618,))
        row = execute(
            "glass_catalog", {"operation": "compare", "materials": [code]}, None
        )["rows"][0]
        assert row["indices"] == [None, None, None]
        assert any(message in error for error in row["errors"])
    assert not no_external[1].exists()


def test_actual_cdgm_dispersion_search_optical_trace(no_external):
    # The user's original CDGM AGF contains H-K9L Sellmeier coefficients in
    # the order B1,C1,B2,C2,B3,C3. Independently evaluate at the lens wavelengths.
    code = "agf:builtin-CDGM:H-K9L"
    wave = np.asarray(WAVES) / 1000
    w2 = wave**2
    expected = np.sqrt(
        1
        + 0.614555251 * w2 / (w2 - 0.0145987884)
        + 0.656775017 * w2 / (w2 - 0.00287769588)
        + 1.02699346 * w2 / (w2 - 107.653051)
    )
    np.testing.assert_allclose(glass_indices(code, WAVES), expected, atol=1e-12)
    with TestClient(app) as client:
        r = client.post(
            "/api/tool/glass_catalog",
            json={
                "args": {
                    "operation": "browse",
                    "catalog": "agf:builtin-CDGM",
                    "query": "H-K9L",
                    "wavelengths": WAVES,
                }
            },
        )
        assert r.status_code == 200, r.text
        row = next(row for row in r.json()["rows"] if row["code"] == code)
        assert row["provenance"]["origin"] == "builtin"
        np.testing.assert_allclose(row["indices"], expected, atol=1e-12)
        assert row["nd"] == pytest.approx(1.5168, abs=1e-5)
        matches = client.post(
            "/api/tool/glasses",
            json={"args": {"query": "H-K9L", "wavelengths": WAVES, "limit": 50}},
        ).json()
        assert any(i["code"] == code for i in matches["items"])
    prescription = json.loads((ROOT / "examples/singlet.json").read_text())
    prescription["wavelengths"] = list(WAVES)
    prescription["surfaces"][0]["n"] = code
    actual = execute(
        "standard_spot",
        {"include_points": True, "sampling": 6},
        Lens.model_validate(prescription),
    )
    prescription["surfaces"][0]["n"] = expected.tolist()
    reference = execute(
        "standard_spot",
        {"include_points": True, "sampling": 6},
        Lens.model_validate(prescription),
    )
    for a, b in zip(actual["fields"], reference["fields"], strict=True):
        for x, y in zip(a["wavelengths"], b["wavelengths"], strict=True):
            np.testing.assert_allclose(x["spots_mm"], y["spots_mm"], atol=1e-10)
            assert x["arrived"] == y["arrived"] > 0


def test_zmx_default_agf_and_same_vendor_custom_coexist(no_external):
    data, managed = no_external
    code = "agf:builtin-HIKARI:SK16"
    src = (ROOT / "examples/cooke_triplet_optiland.zmx").read_bytes()
    with TestClient(app) as client:
        r = client.post(
            "/api/zmx",
            content=src,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert r.status_code == 200, r.text
        result = r.json()
        assert result["glass_sources"][0]["resolved"] == code
        assert result["glass_sources"][0]["origin"] == "builtin"
        assert result["glass_sources"][2]["resolved"] == "agf:builtin-SCHOTT:F2"
        assert all(f["arrived"] > 0 for line in result["lines"] for f in line["fields"])

        with ZipFile(BUILTIN_ARCHIVE) as z:
            original = z.read("Glasscat/HIKARI.AGF")
        response = client.post(
            "/api/glass-catalog/import",
            params={"filename": "HIKARI.AGF"},
            content=original,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "imported"
        assert (managed / "HIKARI.AGF").read_bytes() == original
        updated = client.post(
            "/api/zmx",
            content=src,
            headers={"Content-Type": "application/octet-stream"},
        ).json()
        assert updated["glass_sources"][0]["resolved"] == "agf:HIKARI:SK16"
        assert updated["glass_sources"][2]["resolved"] == "agf:builtin-SCHOTT:F2"
        np.testing.assert_allclose(
            glass_indices(code, WAVES),
            glass_indices("agf:HIKARI:SK16", WAVES),
            atol=1e-12,
        )
        inventory = client.post(
            "/api/tool/glass_catalog", json={"args": {"operation": "catalogs"}}
        ).json()["catalogs"]
        matching = {c["id"]: c["origin"] for c in inventory if c["catalog"] == "HIKARI"}
        assert matching == {"agf:builtin-HIKARI": "builtin", "agf:HIKARI": "imported"}
        assert not (data / "Glasscat").exists()
        denied = client.post(
            "/api/glass-catalog/import",
            params={"filename": "builtin-HIKARI.AGF"},
            content=original,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert denied.status_code == 422
