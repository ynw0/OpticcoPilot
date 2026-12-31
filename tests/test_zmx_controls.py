"""固定光学关系的参考数据。求解编号与含义见 OpticStudio 19.4 手册 307–313 页。"""

import json
from base64 import b64decode

import pytest
from fastapi.testclient import TestClient

from opticcopilot.agent import tool_content
from opticcopilot.api import app
from opticcopilot.archive_import import convert_archive
from opticcopilot.design import Configuration, Optimization, summary
from opticcopilot.diagnosis import Diagnosis, diagnose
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


# TOROIDAL 列号见 OpticStudio 19.4 第 259 页，PPAR 顺序参照 Optiland 0.7 reader。
# 单位 cm，第二列为基准。第一列两面的 X 都平直，Y 曲线仍有光焦度。
TOROID = """MODE SEQ
UNIT CM X W X CM MR CPMM
FTYP 0 0 1 1 0 0 0
ENPD 0.4
YFLN 0
WAVM 1 0.5875618 1
PWAV 1
GCAT SCHOTT
SURF 0
 TYPE STANDARD
 CURV 0
 DISZ INFINITY
SURF 1
 TYPE TOROIDAL
 STOP
 CURV 0.2
 PARM 1 6
 PARM 2 0.002
 PARM 8 0.0002
 DIAM 0.5
 DISZ 0.4
 GLAS N-BK7 0 0
SURF 2
 TYPE TOROIDAL
 CURV -0.2
 PARM 1 -6
 PPAR 1 1 -1 0 0
 PARM 2 -0.0015
 PPAR 2 1 -1 0.0005 0
 PARM 8 -0.0003
 PPAR 8 1 -2 0.0001 0
 DIAM 0.5
 DISZ 5.6
SURF 3
 TYPE STANDARD
 CURV 0
 DISZ 0
MNUM 2 2
PRAM 1 1 0 0 1 0 1 1 1 0 0 "" 0
PRAM 1 2 6 0 1 0 2 1 1 0 0 "" 0
PRAM 1 1 0.003 0 2 0 1 2 1 0 0 "" 0
PRAM 1 2 0.002 0 2 0 2 2 1 0 0 "" 0
PRAM 1 1 0.0004 0 8 0 1 3 1 0 0 "" 0
PRAM 1 2 0.0002 0 8 0 2 3 1 0 0 "" 0
"""


def test_toroid_pickups_and_configuration_units():
    report = convert(TOROID.encode())
    assert report["active_configuration"] == 2
    lens = Lens.model_validate(report["candidate"])
    configs = Optimization.model_validate(report["candidate_plan"]).limits.configurations
    assert lens.surfaces[1].radius_x == -60
    assert lens.surfaces[1].a14 == pytest.approx(-3e-17, abs=1e-30)
    saved = export_zmx(lens, 0, unit="IN", configurations=configs)
    text = decode(b64decode(saved["zmx"]))
    assert "PPAR 8 1 -2 " in text and "PRAM 2 " not in text
    offsets = float(text.split("PPAR 8 1 -2 ")[1].split()[0])
    assert offsets == pytest.approx(1e-17 * 25.4**13)
    restored = convert_archive(b64decode(saved["zip"]), "zip")
    cfg, = Optimization.model_validate(restored["candidate_plan"]).limits.configurations
    flat = cfg.build(Lens.model_validate(restored["candidate"]))
    assert [s.radius_x for s in flat.surfaces] == [None, None]
    assert flat.surfaces[1].a2 == pytest.approx(-2.5e-4)
    assert flat.surfaces[1].a14 == pytest.approx(-7e-17, abs=1e-30)
    assert all(row["residual"] == 0 for row in solve_report(flat)["rows"])
    raw = decode(b64decode(export_zmx(flat, 0)["zmx"]))
    assert "PPAR 1 1 -1 0 0" in raw


def test_toroid_local_trial_and_directional_diagnosis():
    lens = Lens.model_validate(convert(TOROID.encode())["candidate"])
    plan = Optimization(limits=dict(rms_axis="x", configurations=[
        dict(name="近", offsets=[dict(surface=1, parameter="radius_x", delta=10, lower=5, upper=15)]),
        dict(name="远", offsets=[dict(surface=1, parameter="radius_x", pickup="近", factor=2, delta=5)]),
    ]))
    varied, limits = plan.at_point(lens, [12.])
    states = summary(varied, limits, rings=3)["configurations"]
    for state, radius in zip(states, [60, 72, 89], strict=True):
        # 空气中对称厚透镜的 X 光焦度，SCHOTT N-BK7 d 线 nd = 1.51680，中心厚度 4 mm。
        assert state["lens"]["surfaces"][1]["radius_x"] == -radius
        power = .5168 / radius
        expected = 1 / (2 * power - 4 * power**2 / 1.5168)
        assert state["lines"][0]["paraxial_axes"]["x"]["efl_mm"] == pytest.approx(expected, rel=2e-5)
    report = diagnose(lens, Diagnosis(plan=plan, rings=3, probe_fraction=.2))
    assert report["metric"] == "rms_x_um" and report["worst"]["axis"] == "X"
    assert report["evidence"]["spot"]["rms_x_um"] == report["worst"]["value"]
    assert {(r["px"], r["py"]) for r in report["evidence"]["rays"] if r["arrived"]} == {
        (0, 0), (0, -1), (0, 1), (-1, 0), (1, 0)}
    assert [r["value"] for r in report["trials"]] == [8, 12]
    assert plan.local_variables[0][1].delta == 10 and lens.surfaces[0].radius_x == 60
    with pytest.raises(ValueError, match="跨越零"):
        Configuration(name="跨零", offsets=[
            dict(surface=1, parameter="radius_x", delta=0, lower=-61, upper=10)
        ]).build(lens)


def test_toroid_spectral_diagnosis_preserves_both_axes():
    text = TOROID.replace("FTYP 0 0 1 1", "FTYP 0 0 1 2").replace("ENPD 0.4", "ENPD 0.1")
    text = text.replace("PWAV 1", "WAVM 2 0.6562725 2\nPWAV 1")
    lens = Lens.model_validate(convert(text.encode())["candidate"])
    report = diagnose(lens, Diagnosis(polychromatic=True, frequency_lp_mm=5, rings=4))
    waves = report["evidence"]["by_wavelength"]
    brief = json.loads(tool_content("diagnose", report))
    assert len(waves) == 2
    for wave, source in zip(waves, brief["sources"], strict=True):
        assert source["wavelength_nm"] == wave["condition"]["wavelength_nm"]
        assert len(wave["rays"]) == 5 and "seidel" not in wave
        assert source["paraxial_axes"]["x"]["efl_mm"] > source["paraxial_axes"]["y"]["efl_mm"]
        spot = source["spot"]
        assert spot["rms_um"]**2 == pytest.approx(spot["rms_x_um"]**2 + spot["rms_y_um"]**2)
    for axis in ("T", "S"):
        otf = sum(complex(s[axis]["weighted_real"], s[axis]["weighted_imag"]) for s in brief["sources"])
        assert abs(otf) == pytest.approx(report["worst"][axis], abs=1e-12)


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
