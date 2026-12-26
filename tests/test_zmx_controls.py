"""固定光学关系的参考数据。求解编号与含义见 OpticStudio 19.4 手册 307–313 页。"""

from base64 import b64decode

import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.archive_import import convert_archive
from opticcopilot.design import Configuration, Optimization
from opticcopilot.model import Lens, first_order
from opticcopilot.optical_solves import solve_report
from opticcopilot.zemax_data import decode
from opticcopilot.zmx import convert
from opticcopilot.zmx_export import export_zmx


@pytest.fixture(autouse=True)
def local_catalogs(tmp_path, monkeypatch):
    monkeypatch.setenv("OPTICCOPILOT_ZEMAX_DATA", str(tmp_path))
    monkeypatch.setenv("OPTICCOPILOT_GLASSCAT_DIR", str(tmp_path / "managed"))
    monkeypatch.delenv("OPTILAND_AGF_PATH", raising=False)


# 单位 cm。S2 拾取 S1 的曲率、间隔、K、A4，S3 拾取 S1 的材料。
LINKS = """MODE SEQ
UNIT CM X W X CM MR CPMM
FTYP 0 0 1 1 0 0 0
ENPD 0.6
YFLN 0
WAVM 1 0.55 1
PWAV 1
GCAT SCHOTT
SURF 0
 TYPE STANDARD
 CURV 0
 DISZ INFINITY
SURF 1
 TYPE EVENASPH
 STOP
 CURV 0.2 1 0 0 0 ""
 CONI -0.25
 VCON
 DIAM 0.5
 DISZ 0.4
 VDSZ 0 0
 GLAS N-BK7 0 0
 PARM 2 0.0001
 VPAR 2
SURF 2
 TYPE EVENASPH
 CURV -0.1 4 1 -0.5 0 ""
 PKUP 1 2 0
 DISZ 0.7
 PZUP 1 1.5 0.1 0
 DIAM 0.5
 PPAR 2 1 -2 0.0005 0
SURF 3
 TYPE STANDARD
 CURV 0.1
 GLAS N-BK7 2 1
 DISZ 0.3
 DIAM 0.5
SURF 4
 TYPE STANDARD
 CURV -0.1
 DISZ 4
 DIAM 0.5
SURF 5
 TYPE STANDARD
 CURV 0
 DISZ 0
"""


def test_edit_and_export_shared_controls():
    with TestClient(app) as client:
        response = client.post("/api/zmx", content=LINKS.encode(),
                               headers={"Content-Type": "application/octet-stream"})
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        plan = Optimization.model_validate(project["optimize"])
        lens = Lens.model_validate(project["lens"])
        assert len(plan.variables) == 4
        with pytest.raises(ValueError, match="尚未设置上下限"):
            plan.bounds(lens)
        assert lens.surfaces[1].radius == pytest.approx(-100)
        assert lens.surfaces[1].gap == pytest.approx(7)
        assert lens.surfaces[1].a4 == pytest.approx(3e-7)
        project["lens"]["surfaces"][0].update(radius=60, gap=5, conic=-0.3, a4=2e-7, n="agf:builtin-SCHOTT:F2")
        saved = client.post("/api/zmx/export?unit=IN", json=project)
        assert saved.status_code == 200, saved.text
        raw = decode(b64decode(saved.json()["zmx"]))
        assert "4 1 -0.5 0" in raw and "GLAS F2 2 1" in raw
        restored = convert_archive(b64decode(saved.json()["zip"]), "zip")
        result = Lens.model_validate(restored["candidate"])
        second = result.surfaces[1]
        assert second.radius == pytest.approx(-120)
        assert second.gap == pytest.approx(8.5)
        assert second.conic == pytest.approx(-0.6)
        assert second.a4 == pytest.approx(1e-7)
        assert result.surfaces[2].n == result.surfaces[0].n
        assert len(result.solves) == 5
        assert "VPAR 2" in raw and "PPAR 2 1 -2 " in raw
        assert {(v["surface"], v["parameter"]) for v in restored["candidate_plan"]["variables"]} == {
            (1, "radius"), (1, "gap"), (1, "conic"), (1, "a4")
        }


@pytest.mark.parametrize(("mode", "target", "code"), [("slope", -0.05, 2), ("f_number", 10, 11)])
def test_marginal_solve_with_paraxial_focus(mode, target, code):
    # 平行光入射平面，第二面 y=5 mm。出射斜率为 5*(1.5-1)/R，后焦距 = -y/u。
    lens = Lens(name="平凸", fields=[0], epd=10, wavelengths=[550],
                surfaces=[dict(radius=None, gap=4, n=1.5, stop=True, clear=6),
                          dict(radius=-40, gap=90, n=1, clear=6)],
                solves=[dict(kind="marginal_slope", surface=2, mode=mode, target=target, wavelength_nm=550),
                        dict(kind="paraxial_focus", surface=2, wavelength_nm=550)])
    assert lens.surfaces[1].radius == pytest.approx(-50)
    assert first_order(lens, 0)["efl_mm"] == pytest.approx(100)
    assert lens.surfaces[1].gap == pytest.approx(100)
    assert solve_report(lens)["rows"][0]["actual"] == pytest.approx(-0.05, abs=1e-10)
    exported = export_zmx(lens, 0, configurations=[Configuration(name="收小", aperture=8)])
    text = decode(b64decode(exported["zmx"]))
    assert f" {code} {target:.17g} 0 0" in text and "MAZH 0 0" in text
    assert "CRVT " not in text and "THIC " not in text
    result = convert_archive(b64decode(exported["zip"]), "zip")
    plan = Optimization.model_validate(result["candidate_plan"])
    changed = plan.limits.configurations[0].build(Lens.model_validate(result["candidate"]))
    assert changed.surfaces[1].radius == pytest.approx(-40)
    assert changed.surfaces[1].gap == pytest.approx(80)


def test_edge_and_invalid_source_records():
    from math import sqrt

    text = LINKS.replace("DISZ 0.3", "DISZ 0.3\n EDGE 0.2 0.4")
    lens = Lens.model_validate(convert(text.encode())["candidate"])
    assert lens.surfaces[2].gap == pytest.approx(2+2*(100-sqrt(100**2-4**2)), abs=1e-10)
    with pytest.raises(ValueError, match="跨列拾取"):
        convert(LINKS.replace("PZUP 1 1.5 0.1 0", "PZUP 1 1.5 0.1 2").encode())
    with pytest.raises(ValueError, match="循环依赖"):
        convert(LINKS.replace("VDSZ 0 0", "PZUP 2 1 0 0").encode())
