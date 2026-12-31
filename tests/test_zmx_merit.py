"""独立评价行按 OpticStudio 19.4 的单位、归一化视场和操作数列顺序构造。"""

import math
from base64 import b64decode

import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.design import Operand, Optimization, optimize, summary
from opticcopilot.model import Lens
from opticcopilot.zemax_data import decode
from opticcopilot.zmx import convert
from opticcopilot.zmx_export import export_zmx


# 单位 cm，有限物距 200 mm。中间场物高为最大物高的一半。
DESIGN = """MODE SEQ
UNIT CM X W X CM MR CPMM
FTYP 1 0 3 2 0 0 0
ENPD 0.6
YFLN 0 1 2
WAVM 1 0.48 1
WAVM 2 0.55 1
PWAV 2
GCAT SCHOTT
SURF 0
 TYPE STANDARD
 CURV 0
 DISZ 20
SURF 1
 TYPE STANDARD
 STOP
 CURV 0.2 1 0 0 0 ""
 DISZ 0.4
 GLAS N-BK7
 DIAM 0.6
SURF 2
 TYPE STANDARD
 CURV -0.2
 DISZ 6
 DIAM 0.6
SURF 3
 TYPE STANDARD
 CURV 0
 DISZ 0
"""

MERIT = """EFFL 0 1 0 0 0 0 5 2 0 0
CTGT 1 0 0 0 0 0 0.5 4 0 0
CVVA 2 0 0 0 0 0 -0.25 3 0 0
COLT 1 0 0 0 0 0 0 1 0 0
TOTR 0 0 0 0 0 0 6.4 1 0 0
REAX 3 2 0 0.5 0.3 0.4 0 1 0 0
REAY 3 2 0 0.5 0.3 0.4 0 1 0 0
REAR 3 2 0 0.5 0.3 0.4 1 0 0 0
RAID 1 1 0 0 0 0 0 1 0 0
ISFN 0 0 0 0 0 0 8 1 0 0
EPDI 0 0 0 0 0 0 0.6 1 0 0
"""


@pytest.fixture(autouse=True)
def local_catalogs(tmp_path, monkeypatch):
    monkeypatch.setenv("OPTICCOPILOT_ZEMAX_DATA", str(tmp_path))
    monkeypatch.setenv("OPTICCOPILOT_GLASSCAT_DIR", str(tmp_path / "glass"))
    monkeypatch.delenv("OPTILAND_AGF_PATH", raising=False)


def test_project_merit_and_unit_round_trip():
    with TestClient(app) as client:
        report = client.post("/api/zmx", content=(DESIGN+MERIT).encode(),
                             headers={"Content-Type": "application/octet-stream"}).json()
        assert report["merit_conversion"]["active"]
        project = report["project"]
        plan = Optimization.model_validate(project["optimize"])
        assert len(plan.variables) == 1
        ops = plan.limits.operands
        assert ops[0].target == 50
        assert ops[1].relation == ">=" and ops[1].target == 5
        assert ops[2].target == pytest.approx(-0.025)
        assert ops[5].surface is None and ops[5].field_deg == pytest.approx(10.0)
        assert ops[9].wavelength_nm == ops[10].wavelength_nm == 550
        original = summary(Lens.model_validate(project["lens"]), plan.limits)
        rows = original["operands"]
        assert rows[1]["contribution"] == pytest.approx(4*0.1**2)
        assert rows[2]["contribution"] == pytest.approx(3*0.05**2)
        assert rows[4]["value"] == pytest.approx(64)
        assert rows[7]["value"] == pytest.approx(math.hypot(rows[5]["value"], rows[6]["value"]))
        assert rows[7]["contribution"] == 0
        assert rows[8]["value"] == pytest.approx(0)
        saved = client.post("/api/zmx/export?unit=MM", json=project).json()
        assert saved["merit_count"] == len(ops)
        restored = convert(b64decode(saved["zmx"]))
        limits = Optimization.model_validate(restored["candidate_plan"]).limits
        assert limits.operands[1].weight == pytest.approx(0.04)
        assert limits.operands[2].weight == pytest.approx(300)
        second = summary(Lens.model_validate(restored["candidate"]), limits)
        assert second["merit"] == pytest.approx(original["merit"], rel=1e-8)


def test_unknown_or_negative_rows_are_not_silently_stripped():
    mixed = MERIT + "  TRAC 0 1 0 1 0 0.5 0 1 0 0\nEFFL 0 1 0 0 0 0 5 -1 0 0\n"
    report = convert((DESIGN + mixed + "TOL TOFF 0 0 0 0 0 0 0 0 0\nMNUM 1 1\n").encode())
    result = report["merit_conversion"]
    assert not result["active"] and result["mapped"] == 11
    assert not report["candidate_plan"]["limits"]["operands"]
    assert {"TRAC", "EFFL"} <= set(report["omitted_records"])
    assert "拉格朗日" in result["rows"][-1]["reason"]
    lens = Lens.model_validate(report["candidate"])
    output = export_zmx(lens, 1, operands=[Operand(metric="TTL", target=60), Operand(metric="RMS", target=0)])
    assert output["merit_count"] == 0 and "TOTR " not in decode(b64decode(output["zmx"]))
    assert output["merit_rows"][1]["reason"]


def test_merit_radial_hx_hy_round_trip():
    source = DESIGN.replace("YFLN 0 1 2", "XFLN 0 0.3 -0.3\nYFLN 0 0.4 0.4")
    lens = Lens.model_validate(convert(source.encode())["candidate"])
    op = Operand(metric="REAX", field_number=3, wavelength_nm=550, target=0)
    output = export_zmx(lens, 1, operands=[op])
    assert output["merit_count"] == 1
    record = output["merit_rows"][0]["records"][0].split()
    # 最大物高半径 5 mm，F3 为 (-3, 4) mm。
    assert list(map(float, record[3:5])) == pytest.approx([-0.6, 0.8], abs=1e-12)
    restored = convert(b64decode(output["zmx"]))
    rows = Optimization.model_validate(restored["candidate_plan"]).limits.operands
    assert len(rows) == 1 and rows[0].field_number == 3


def test_ray_expansion_and_monitor_only():
    lens = Lens.model_validate(convert(DESIGN.encode())["candidate"])
    monitor = Operand(metric="REAB", target=0, weight=0)
    output = export_zmx(lens, 1, operands=[monitor])
    assert output["merit_count"] == 6
    with pytest.raises(ValueError, match="零权重"):
        optimize(lens, Optimization(limits={"operands": [monitor]}))
