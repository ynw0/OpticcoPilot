import math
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
    assert design.field_type == "object_height"
    assert design.fields == pytest.approx([0, 400 * math.tan(math.radians(4))])
    assert design.field_weights == [1, 4] and design.wavelength_weights == [2, 3]
    assert design.surfaces[0].a4 == 1e-7 and design.surfaces[1].a3 == 1e-6
    assert [design.surfaces[0].index(i) for i in range(2)] == pytest.approx([1.5, 1.5])
    assert [layer.thickness_nm for layer in design.surfaces[1].layers] == pytest.approx([120, 80])


# 顺序面使用厘米。下面的 MNUM 以第二列为当前结构，第一列改变孔径、厚度、曲率和面形。
# 列排布参考 ZemaxData/Samples/Sequential 下的 Zoom lens.zmx 和 Beam splitter.zmx。
CENTIMETRE = """MODE SEQ
NAME 两个位置
UNIT CM X W X CM MR CPMM
ENVD 20 1 1
ENPD 0.8
FTYP 1 0 2 1 0 0 0
YFLN 0 2
WAVM 1 0.5875618 1
PWAV 1
GCAT SCHOTT
SURF 0
 TYPE STANDARD
 CURV 0
 DISZ 20
SURF 1
 TYPE EVENASPH
 STOP
 CURV 0.2
 DISZ 0.4
 GLAS N-BK7
 DIAM 0.6
 PARM 2 0.0001
SURF 2
 TYPE STANDARD
 CURV -0.2
 DISZ 6
 DIAM 0.6
SURF 3
 TYPE STANDARD
 CURV 0
 DISZ 0
MNUM 2 2
APER 0 1 0.6 0 0 0 1 1 1 0 0 "" 0
APER 0 2 0.8 0 0 0 2 1 1 0 0 "" 0
THIC 2 1 5.7 0 0 0 1 2 1 0 0 "" 0
THIC 2 2 6 0 0 0 2 2 1 0 0 "" 0
CRVT 1 1 0.25 0 0 0 1 3 1 0 0 "" 0
CRVT 1 2 0.2 0 0 0 2 3 1 0 0 "" 0
PRAM 1 1 0.0003 0 2 0 1 4 1 0 0 "" 0
PRAM 1 2 0.0001 0 2 0 2 4 1 0 0 "" 0
CONN 1 1 -1 0 0 0 1 5 1 0 0 "" 0
CONN 1 2 0 0 0 0 2 5 1 0 0 "" 0
"""


def test_native_configuration_columns_and_thermal_glass(local):
    from opticcopilot.design import Optimization

    with TestClient(app) as client:
        response = client.post("/api/zmx", content=CENTIMETRE.encode(),
                               headers={"Content-Type": "application/octet-stream"})
        assert response.status_code == 200, response.text
        report = response.json()
        project = report["project"]
        lens = Lens.model_validate(project["lens"])
        assert report["active_configuration"] == 2
        assert lens.epd == 8 and lens.object_distance_mm == 200
        assert lens.field_type == "object_height"
        assert lens.fields[1] == pytest.approx(20.0)
        assert lens.surfaces[0].radius == 50 and lens.surfaces[0].gap == 4
        assert lens.surfaces[0].a4 == pytest.approx(1e-7)
        # SCHOTT N-BK7，d 线 nd = 1.51680，20 °C 正好为玻璃参考温度。
        assert report["glass_sources"][0]["indices"][0] == pytest.approx(1.5168, abs=5e-6)
        cfg, = Optimization.model_validate(project["optimize"]).limits.configurations
        variant = cfg.build(lens)
        assert variant.epd == 6 and variant.surfaces[1].gap == 57
        assert variant.surfaces[0].radius == 40 and variant.surfaces[0].conic == -1
        assert variant.surfaces[0].a4 == pytest.approx(3e-7)
        exported = client.post("/api/zmx/export?unit=IN", json=project).json()
        native = decode(b64decode(exported["zmx"]))
        assert "MNUM 2 1" in native and "UNIT IN " in native and "ENVD 20 1 1" in native
        assert float(native.split("ENPD ")[1].split()[0]) == pytest.approx(8/25.4)
        assert float(native.split("PARM 2 ")[1].split()[0]) == pytest.approx(1e-7*25.4**3)
        restored = convert_archive(b64decode(exported["zip"]), "zip")
        plan = Optimization.model_validate(restored["candidate_plan"])
        changed = plan.limits.configurations[0].build(Lens.model_validate(restored["candidate"]))
        assert changed.surfaces[0].a4 == pytest.approx(3e-7)
        assert changed.surfaces[1].gap == pytest.approx(57)
        base = client.post("/api/zmx/export?base_only=true", json=project).json()
        assert base["configuration_count"] == 1 and "MNUM" not in decode(b64decode(base["zmx"]))


def test_full_spectral_slots_and_vacuum(local):
    from opticcopilot.zmx import convert

    text = CENTIMETRE.split("MNUM")[0].replace("FTYP 1 0 2 1 ", "FTYP 1 0 2 24 ")
    text = text.replace("ENVD 20 1 1", "ENVD 30 0 1").replace("PWAV 1", "PWAV 24")
    text = text.replace("GCAT", "\n".join(f"WAVM {i} {0.4+i/100} {i}" for i in range(2,25))+"\nGCAT")
    report = convert(text.encode())
    assert report["primary_line"] == 23
    assert len(report["glass_sources"][0]["indices"]) == 24
    assert report["candidate"]["environment"] == {"temperature_c": 30, "pressure_atm": 0}
    assert report["candidate"]["wavelength_weights"][-1] == 24
    assert len(report["lines"]) == 24
    with pytest.raises(ValueError, match="PRES"):
        convert((text + "MNUM 1 1\nPRES 0 1 0\n").encode())
    with pytest.raises(ValueError, match="THIC.*未给出全部"):
        convert(CENTIMETRE.replace('THIC 2 1 5.7 0 0 0 1 2 1 0 0 "" 0', "").encode())
