"""ZMX 工作台转换，以厂家牌号和解析常数为基准。"""

from base64 import b64decode
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.archive_import import convert_archive
from opticcopilot.model import Lens
from opticcopilot.project_package import build_package, inspect_package
from opticcopilot.zemax_data import decode
from opticcopilot.zmx_export import export_zmx


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("OPTICCOPILOT_ZEMAX_DATA", str(tmp_path))
    monkeypatch.setenv("OPTICCOPILOT_GLASSCAT_DIR", str(tmp_path / "managed"))
    monkeypatch.setenv("OPTICCOPILOT_ARCHIVE_DIR", str(tmp_path / "attachments"))
    monkeypatch.delenv("OPTILAND_AGF_PATH", raising=False)
    return tmp_path


def test_schott_sk16_and_quarter_wave_ar(local):
    samples = Path(__file__).parents[1] / "examples"
    text = decode((samples / "cooke_triplet_optiland.zmx").read_bytes())
    text = text.replace("GCAT HIKARI SCHOTT", "GCAT SCHOTT")
    text = text.replace("GLAS SK16", "COAT AR\n  COMM 前组\n  GLAS SK16", 1)
    # 本机目录只含 N-BK7，不应遮蔽同厂老版 SK16 / F2。
    (local / "Glasscat").mkdir()
    (local / "Glasscat/SCHOTT.AGF").write_text(
        "NM N-BK7 2 0 1.5168 64.17 0 1 0\n"
        "CD 1.03961212 0.00600069867 0.231792344 0.0200179144 1.01046945 103.560653\nLD 0.3 2.5\n"
    )
    with TestClient(app) as client:
        result = client.post("/api/zmx", content=text.encode("utf-16"),
                             headers={"Content-Type": "application/octet-stream"})
        assert result.status_code == 200, result.text
        project = result.json()["project"]
        assert project["line"] == 1
        first = project["lens"]["surfaces"][0]
        assert first["n"] == "agf:builtin-SCHOTT:SK16"
        assert first["layers"][0]["material"] == "builtin:MGF2"
        # 原始 MATE 表的 500 / 700 nm 两点，线性插值到 550 nm。
        n = 1.37978 + (1.37608-1.37978)/4
        assert first["layers"][0]["thickness_nm"] == pytest.approx(550/(4*n))
        review = inspect_package(build_package(project))
        assert review["ready"]
        assert any(row["key"] == "coating:builtin" for row in review["dependencies"])
        project["lens"]["surfaces"][0]["gap"] = 3.3
        exported = client.post("/api/zmx/export", json=project).json()
        native = decode(b64decode(exported["zmx"]))
        assert "COAT AR" in native and "COMM 前组" in native and "PWAV 2" in native
        assert "DISZ 3.2999999999999998E+00" in native
        saved = convert_archive(b64decode(exported["zip"]), "zip")
        lens = Lens.model_validate(saved["candidate"])
        assert lens.surfaces[0].layers[0].index(550)[0] == pytest.approx(n)
        assert lens.surfaces[0].gap == 3.3
        again = export_zmx(lens, 1)
        assert again["catalogs"] == ["SCHOTT"]
        assert "SCHOTT.AGF" in again["attachments"]


def test_constant_agf_and_absolute_film_thickness(local):
    lens = Lens(name="非球面", fields=[0, 4], object_distance_mm=400, epd=10,
                wavelengths=[480, 550], wavelength_weights=[2, 3], field_weights=[1, 4],
                polarization="unpolarized", surfaces=[
                    dict(radius=50, gap=5, clear=10, stop=True, n=1.5, a4=1e-7),
                    dict(radius=-50, gap=55, clear=10, n=1, a3=1e-6, coating="film",
                         layers=[dict(n=1.42, thickness_nm=120), dict(n=1.7, thickness_nm=80)]),
                ])
    files = export_zmx(lens, 1)
    assert set(files["attachments"]) == {"OPCINDEX.AGF", "OPCFILM.DAT"}
    result = convert_archive(b64decode(files["zip"]), "zip")
    design = Lens.model_validate(result["candidate"])
    assert design.fields == pytest.approx([0, 4])
    assert design.field_weights == [1, 4] and design.wavelength_weights == [2, 3]
    assert design.surfaces[0].a4 == 1e-7 and design.surfaces[1].a3 == 1e-6
    assert [design.surfaces[0].index(i) for i in range(2)] == pytest.approx([1.5, 1.5])
    assert [layer.thickness_nm for layer in design.surfaces[1].layers] == pytest.approx([120, 80])
