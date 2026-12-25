"""Archive import of actual ZMX geometry and real material/film dependencies."""

import hashlib
import os
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.archive_import import convert_archive
from opticcopilot.model import Lens
from opticcopilot.tools import execute
from opticcopilot.zemax_data import decode

SAMPLE = Path(__file__).resolve().parents[1] / "examples/cooke_triplet_optiland.zmx"
# Actual Hikari SK16 polynomial coefficients from the native Optiland CC0 catalog.
AGF = b"""CC Hikari SK16 reference dispersion from refractiveindex.info
NM SK16 1 0 1.620409 60.280874 0 1 0
CD 2.592001 -0.01540969 0.0102268 0.001581559 -0.0001877149 1.012515e-05
LD 0.4 0.7
"""


@pytest.fixture
def paths(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    glass = tmp_path / "glass"
    deps = tmp_path / "archives"
    monkeypatch.setenv("OPTICCOPILOT_ZEMAX_DATA", str(data))
    monkeypatch.setenv("OPTICCOPILOT_GLASSCAT_DIR", str(glass))
    monkeypatch.setenv("OPTICCOPILOT_ARCHIVE_DIR", str(deps))
    monkeypatch.delenv("OPTILAND_AGF_PATH", raising=False)
    return data, glass, deps


def pack(files):
    b = BytesIO()
    with ZipFile(b, "w") as z:
        for name, raw in files.items():
            z.writestr(name, raw)
    return b.getvalue()


def test_zip_archive_real_catalog_and_coating_with_existing_catalog(paths):
    _, glass, deps = paths
    glass.mkdir()
    existing = AGF + b"CC Existing system catalog version\n"
    (glass / "HIKARI.AGF").write_bytes(existing)
    # Native sample prescription with a real, explicitly specified numeric
    # thin-film test layer; the coating is read from the archive, not the host.
    text = (
        decode(SAMPLE.read_bytes())
        .replace("GCAT HIKARI SCHOTT", "GCAT HIKARI SCHOTT\nCOFN CUSTOM.DAT")
        .replace("GLAS SK16", "COAT AR_TEST\n  GLAS SK16", 1)
    )
    film = b"MATE MG_FL\n0.48 1.39 0\n0.55 1.38 0\n0.65 1.37 0\nCOAT AR_TEST\nMG_FL 0.1 1\n"
    raw = pack(
        {
            "project/lens.zmx": text.encode(),
            "project/HIKARI.AGF": AGF,
            "project/CUSTOM.DAT": film,
            "project/notes.txt": b"not an executable dependency",
        }
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/zar",
            params={"extension": "zip"},
            content=raw,
            headers={"Content-Type": "application/octet-stream"},
        )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "converted"
    assert result["archive"]["selected"] == "project/lens.zmx"
    assert (
        result["archive"]["glass_attachments"][0]["sha256"]
        == hashlib.sha256(AGF).hexdigest()
    )
    assert (
        result["archive"]["coating_attachment"]["sha256"]
        == hashlib.sha256(film).hexdigest()
    )
    lens = Lens.model_validate(result["candidate"])
    assert lens.surfaces[0].n.startswith("agf:ZAR_")
    assert lens.surfaces[0].n.endswith(":SK16")
    assert lens.surfaces[4].n == lens.surfaces[0].n
    assert (glass / "HIKARI.AGF").read_bytes() == existing
    resolved = lens.surfaces[0].n.split(":")[1]
    assert (glass / (resolved + ".AGF")).read_bytes() == AGF
    layer = lens.surfaces[0].layers[0]
    assert layer.material.startswith("zar:")
    assert layer.index(550) == pytest.approx((1.38, 0))
    assert layer.thickness_nm == pytest.approx(100)
    assert (
        deps / hashlib.sha256(film).hexdigest() / "coating.dat"
    ).read_bytes() == film
    assert result["archive"]["sha256"] == hashlib.sha256(raw).hexdigest()
    traced = execute(
        "standard_spot",
        {
            "reference_line": 1,
            "sampling": 21,
            "distribution": "uniform",
            "include_points": True,
        },
        lens,
    )
    assert all(row["arrived"] == 939 for row in traced["fields"])
    from optiland.analysis.spot_diagram import SpotDiagram
    from optiland.samples.objectives import CookeTriplet

    native = SpotDiagram(CookeTriplet(), num_rings=21, distribution="uniform")
    for row, field in zip(traced["fields"], native.data, strict=True):
        for series, source in zip(row["wavelengths"], field, strict=True):
            np.testing.assert_allclose(
                series["spots_mm"], np.column_stack((source.x, source.y)), atol=1e-10
            )
    # Re-import is idempotent, and stored material can be read by a later computation.
    again = convert_archive(raw, "zip")
    assert again["archive"]["glass_attachments"][0]["status"] == "already_present"
    assert again["candidate"] == result["candidate"]


def test_archive_selection_binary_and_unsafe_paths(paths):
    _, glass, _ = paths
    raw = pack(
        {
            "a.zmx": SAMPLE.read_bytes(),
            "b.zmx": SAMPLE.read_bytes(),
            "HIKARI.AGF": AGF,
            "binary.zos": b"opaque binary",
        }
    )
    first = convert_archive(raw, "zip")
    assert first["status"] == "select"
    assert not glass.exists()  # selection has no material import side effects
    assert [d["supported"] for d in first["archive"]["designs"]] == [True, True, False]
    with pytest.raises(ValueError, match="文本 ZMX"):
        convert_archive(raw, "zip", "binary.zos")
    assert convert_archive(raw, "zip", "b.zmx")["archive"]["selected"] == "b.zmx"
    unsupported = convert_archive(pack({"design.zos": b"opaque binary"}), "zip")
    assert unsupported["status"] == "unsupported" and "ZOS" in unsupported["message"]
    with pytest.raises(ValueError, match="越界路径"):
        convert_archive(pack({"../escape.zmx": SAMPLE.read_bytes()}), "zip")
    with pytest.raises(ValueError, match="重复文件名"):
        convert_archive(
            pack({"A.zmx": SAMPLE.read_bytes(), "a.ZMX": SAMPLE.read_bytes()}), "zip"
        )


def test_missing_original_coating_refuses_approximation(paths):
    text = (
        decode(SAMPLE.read_bytes())
        .replace("GCAT HIKARI SCHOTT", "GCAT HIKARI SCHOTT\nCOFN CUSTOM.DAT")
        .replace("GLAS SK16", "COAT SPECIAL\n  GLAS SK16", 1)
    )
    with pytest.raises(ValueError, match="缺少原工程指定的膜系文件"):
        convert_archive(pack({"lens.zmx": text.encode()}), "zip")


def test_real_zar_cli_integration(paths):
    """Optional actual public ZAR fixture, supplied to test the external CLI."""
    name = os.getenv("OPTICCOPILOT_TEST_ZAR")
    if not name:
        pytest.skip("Provide a licensed real ZAR sample via OPTICCOPILOT_TEST_ZAR")
    raw = Path(name).read_bytes()
    result = convert_archive(raw, "zar")
    assert result["status"] == "converted"
    assert result["archive"]["glass_attachments"]
    assert result["glass_sources"][0]["source"] == "AGF"
    assert all(f["arrived"] > 0 for line in result["lines"] for f in line["fields"])
