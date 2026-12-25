"""Real AGF file upload, persistence, and actual material/ray use."""

import hashlib
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.catalogs import catalogs
from opticcopilot.model import Lens, glass_indices
from opticcopilot.tools import execute

# The published Hikari SK16 dispersion is exactly the SK16 material in Optiland
# 0.7.0's CC0 refractiveindex.info database (glass/hikari/SK16.yml). Formula 3
# in that database is the same polynomial in wavelength as Zemax formula 1.
SK16 = """CC Hikari SK16 reference dispersion from Optiland 0.7.0 CC0 data
NM SK16 1 0 1.620409 60.280874 0 1 0
CD 2.592001 -0.01540969 0.0102268 0.001581559 -0.0001877149 1.012515e-05
LD 0.4 0.7
"""
BAD = """NM BAD 99 0 1.5 50 0 0 0
CD 1 2 3
LD 0.4 0.7
"""
SAMPLE = Path(__file__).resolve().parents[1] / "examples/cooke_triplet_optiland.zmx"


@pytest.fixture
def paths(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    uploads = tmp_path / "imported"
    monkeypatch.setenv("OPTICCOPILOT_ZEMAX_DATA", str(data))
    monkeypatch.setenv("OPTICCOPILOT_GLASSCAT_DIR", str(uploads))
    monkeypatch.delenv("OPTILAND_AGF_PATH", raising=False)
    return data, uploads


def upload(client, name, raw):
    return client.post(
        "/api/glass-catalog/import",
        params={"filename": name},
        content=raw,
        headers={"Content-Type": "application/octet-stream"},
    )


def test_upload_real_agf_material_and_zmx_persistence(paths):
    from optiland.analysis.spot_diagram import SpotDiagram
    from optiland.materials import MatchPolicy, Material
    from optiland.samples.objectives import CookeTriplet

    _, imports = paths
    raw = SK16.encode("utf-16")
    sha = hashlib.sha256(raw).hexdigest()
    with TestClient(app) as client:
        response = upload(client, "HIKARI.AGF", raw)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["status"] == "imported" and result["usable_count"] == 1
        assert result["id"] == "agf:HIKARI" and result["sha256"] == sha
        assert (imports / "HIKARI.AGF").read_bytes() == raw
        assert upload(client, "hikari.agf", raw).json()["status"] == "already_present"

    # No volatile, in-memory-only materials: query again from the persistent file.
    with TestClient(app) as client:
        inventory = client.post(
            "/api/tool/glass_catalog", json={"args": {"operation": "catalogs"}}
        ).json()
        item = next(c for c in inventory["catalogs"] if c["id"] == "agf:HIKARI")
        assert item["sha256"] == sha and item["origin"] == "imported"
        listing = client.post(
            "/api/tool/glass_catalog",
            json={
                "args": {
                    "operation": "browse",
                    "catalog": "agf:HIKARI",
                    "wavelengths": [480, 550, 650],
                }
            },
        ).json()
        row = listing["rows"][0]
        assert row["code"] == "agf:HIKARI:SK16"
        native = Material("SK16", catalog="hikari", match_policy=MatchPolicy.STRICT)
        expected = [
            float(np.asarray(native.n(w / 1000)).item()) for w in [480, 550, 650]
        ]
        np.testing.assert_allclose(row["indices"], expected, atol=1e-12)
        np.testing.assert_allclose(
            glass_indices(row["code"], (480, 550, 650)), expected, atol=1e-12
        )
        # Existing ZMX converter must prefer the newly imported original AGF.
        zmx = client.post(
            "/api/zmx",
            content=SAMPLE.read_bytes(),
            headers={"Content-Type": "application/octet-stream"},
        )
        assert zmx.status_code == 200, zmx.text
        lens = Lens.model_validate(zmx.json()["candidate"])
        assert lens.surfaces[0].n == lens.surfaces[4].n == "agf:HIKARI:SK16"
        assert zmx.json()["glass_sources"][0]["source"] == "AGF"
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
        source = SpotDiagram(CookeTriplet(), num_rings=21, distribution="uniform")
        for field, native_field in zip(actual["fields"], source.data, strict=True):
            for series, old in zip(field["wavelengths"], native_field, strict=True):
                np.testing.assert_allclose(
                    series["spots_mm"], np.column_stack((old.x, old.y)), atol=1e-10
                )


def test_upload_invalid_and_mixed_catalogs_never_overwrite(paths):
    _, imports = paths
    with TestClient(app) as client:
        malformed = upload(client, "BAD.AGF", b"not an AGF catalog")
        assert malformed.status_code == 422
        unsupported = upload(client, "BAD.AGF", BAD.encode())
        assert unsupported.status_code == 422
        assert not imports.exists()
        assert upload(client, "../HIKARI.AGF", SK16.encode()).status_code == 422
        mixed = (SK16 + BAD).encode()
        response = upload(client, "LAB.AGF", mixed)
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["count"] == 2 and report["usable_count"] == 1
        assert (
            report["unavailable_count"] == 1 and report["issues"][0]["glass"] == "BAD"
        )
        assert (imports / "LAB.AGF").read_bytes() == mixed
        error = upload(client, "lab.agf", SK16.encode())
        assert error.status_code == 422 and "拒绝覆盖" in error.json()["detail"]
        assert (imports / "LAB.AGF").read_bytes() == mixed
        assert {key for key in catalogs() if not key.startswith("builtin-")} == {"lab"}
        with pytest.raises(ValueError, match="Unknown AGF"):
            glass_indices("agf:LAB:BAD", (550,))


def test_import_respects_configured_external_catalog(paths):
    data, imports = paths
    original = data / "Glasscat"
    original.mkdir()
    raw = SK16.encode()
    (original / "HIKARI.AGF").write_bytes(raw)
    with TestClient(app) as client:
        assert upload(client, "HIKARI.AGF", raw).json()["status"] == "already_present"
        assert (
            upload(
                client, "HIKARI.AGF", (SK16 + "CC another revision\n").encode()
            ).status_code
            == 422
        )
    assert not imports.exists()
    assert (original / "HIKARI.AGF").read_bytes() == raw


def test_imported_agf_visible_in_fresh_mcp_process(paths):
    import asyncio
    import sys

    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    data, imports = paths
    with TestClient(app) as client:
        assert upload(client, "HIKARI.AGF", SK16.encode()).status_code == 200

    async def check():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "opticcopilot.mcp_server"],
            env={
                "OPTICCOPILOT_ZEMAX_DATA": str(data),
                "OPTICCOPILOT_GLASSCAT_DIR": str(imports),
                "OPTILAND_AGF_PATH": "",
            },
        )
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            result = await client.call_tool(
                "glass_catalog",
                {
                    "args": {
                        "operation": "browse",
                        "catalog": "agf:HIKARI",
                        "wavelengths": [480, 550, 650],
                    }
                },
            )
            assert not result.isError
            row = result.structuredContent["rows"][0]
            assert row["code"] == "agf:HIKARI:SK16"
            assert len(row["indices"]) == 3 and all(n > 1 for n in row["indices"])
            assert row["provenance"]["origin"] == "imported"

    asyncio.run(check())
