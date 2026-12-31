"""实际落点、球面法线和均匀介质光程的解析对照。"""

import math
from pathlib import Path

import pytest

from opticcopilot.design import Operand
from opticcopilot.model import Lens
from opticcopilot.tools import execute

singlet = Lens.model_validate_json((Path(__file__).parents[1] / "examples/singlet.json").read_text())


def test_merit_separates_mirrored_fields_and_rms_limits():
    lens = Lens.model_validate(dict(singlet.model_dump(), fields=[0, 4, 4], fields_x=[0, 3, -3]))
    report = execute("merit", {
        "operands": [dict(metric="REAX", target=0), dict(metric="REAX", field_number=3, target=0)],
        "field_rms": [dict(field_number=2, max_rms_um=1e-9), dict(field_number=3, max_rms_um=1e4)],
    }, lens)
    rows = report["operands"]
    assert [(r["field_number"], r["field_x"], r["field_deg"]) for r in rows] == [
        (1, 0, 0), (2, 3, 4), (3, -3, 4), (3, -3, 4)
    ]
    # 旋转对称镜头，镜像场的中心瞳光线在像面上的 X 落点互为相反数。
    assert abs(rows[1]["value"]) > 1
    assert rows[2]["value"] == pytest.approx(-rows[1]["value"], abs=1e-8)
    assert rows[3]["value"] == rows[2]["value"]
    assert len(report["violations"]) == 1 and "F2 (3, 4)°" in report["violations"][0]
    with pytest.raises(ValueError, match="多个 X"):
        execute("merit", {"operands": [dict(metric="RMS", field_deg=4, target=0)]}, lens)
    with pytest.raises(ValueError, match="同一场点"):
        execute("merit", {"field_rms": [dict(field_number=1, max_rms_um=20),
                                        dict(field_deg=0, max_rms_um=10)]}, lens)


@pytest.mark.parametrize("distance,initial", [(None, 0), (100, 100)])
def test_axial_path_and_merit(distance, initial):
    lens = Lens.model_validate(dict(singlet.model_dump(), object_distance_mm=distance))
    result = execute("single_ray", {}, lens)
    assert result["arrived"]
    path = result["path"]
    # 5 mm 玻璃，n=1.5，后接 49 mm 空气。
    assert [r["segment_opl_mm"] for r in path] == pytest.approx([initial, 7.5, 49], abs=1e-9)
    assert [r["incidence_deg"] for r in path] == pytest.approx([0, 0, 0], abs=1e-9)
    report = execute("merit", {"operands": [
        dict(metric="OPL", field_deg=0, target=initial+56.5),
        dict(metric="AOI", field_deg=0, surface=2, target=0),
        dict(metric="TCIM", field_deg=0, target=0),
    ]}, lens)
    assert report["merit"] < 1e-16


def test_sphere_incidence_and_snell():
    first, second, _ = execute("single_ray", dict(px=0.6, py=0.4), singlet)["path"]
    # 轴向平行光入射球面，sin i = r/R。折射后相对轴线偏角为 i−r'。
    i = math.asin(5 * math.hypot(0.6, 0.4) / 50)
    assert first["incidence_deg"] == pytest.approx(math.degrees(i), abs=1e-8)
    assert second["axis_angle_deg"] == pytest.approx(math.degrees(i-math.asin(math.sin(i)/1.5)), abs=1e-8)
    assert first["opl_mm"] == pytest.approx(50*(1-math.cos(i)), abs=1e-8)


def test_telecentric_and_zernike_operand_scope():
    report = execute("merit", {"operands": [
        dict(metric="TCOB", field_deg=5, target=5),
        dict(metric="ZERN", field_deg=0, zernike_j=3, target=0),
        dict(metric="ZERN", field_deg=0, zernike_j=5, target=0),
    ]}, singlet)
    # 旋转对称透镜轴上两项二阶像散都为零。
    assert [r["value"] for r in report["operands"]] == pytest.approx([5, 0, 0], abs=1e-7)
    assert "OSA j=3" in report["operands"][1]["scope"]
    with pytest.raises(ValueError):
        Operand(metric="TCIM", px=0.1, target=0)
    with pytest.raises(ValueError):
        Operand(metric="ZERN", zernike_j=28, target=0)
    with pytest.raises(ValueError):
        Operand(metric="AOI", zernike_j=0, target=0)
