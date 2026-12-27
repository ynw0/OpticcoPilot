"""用平板的近轴入瞳和 Snell 折射独立核对主光线操作数。"""

import math

import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app, double_gauss
from opticcopilot.design import Operand
from opticcopilot.model import Lens
from opticcopilot.tools import execute

ANGLE = math.degrees(math.atan(0.2))


def plate(clear=8):
    # 光阑在 12 mm 平板后表面，后接一枚有光焦度的透镜。
    return Lens(
        name="平板后置光阑",
        epd=4,
        fields=[0, ANGLE],
        wavelengths=[546, 650],
        surfaces=[
            {"radius": None, "gap": 12, "n": [1.5, 1.48], "clear": clear},
            {"radius": None, "gap": 5, "n": 1, "clear": 6, "stop": True},
            {"radius": 40, "gap": 4, "n": 1.5, "clear": 8},
            {"radius": -40, "gap": 40, "n": 1, "clear": 8},
        ],
    )


def test_chief_distance_and_aim_against_snell():
    lens = plate()
    args = {
        "operands": [
            {"metric": "CHRD", "field_deg": ANGLE, "target": 0, "weight": 0},
            {
                "metric": "AIMERR",
                "field_deg": ANGLE,
                "relation": "<=",
                "target": 17,
                "hard": True,
                "scale": 2,
                "weight": 4,
            },
            {
                "metric": "CHRD",
                "surface": 1,
                "wavelength_nm": 546,
                "target": 0,
                "weight": 0,
            },
        ]
    }
    report = execute("merit", args, lens)
    rows = report["operands"]
    assert len(rows) == 12
    for i, n in enumerate((1.5, 1.48)):
        # 近轴入瞳深度 t/n。首面交点 y 为负，板内按实际折射角传播。
        first_y = -12 * 0.2 / n
        beta = math.asin(math.sin(math.radians(ANGLE)) / n)
        stop_y = first_y + 12 * math.tan(beta)
        faces = rows[4 * i : 4 * i + 4]
        assert all(f"/ S{j} /" in r["scope"] for j, r in enumerate(faces, 1))
        assert [r["value"] for r in faces[:2]] == pytest.approx(
            [abs(first_y), abs(stop_y)], abs=1e-9
        )
        assert all(r["contribution"] == 0 for r in faces)
        aim = rows[8 + i]
        assert "光阑 S2" in aim["scope"] and "μm" in aim["scope"]
        assert aim["value"] == pytest.approx(abs(stop_y) * 1000, abs=1e-6)
        assert aim["residual"] == pytest.approx(
            max(0, abs(stop_y) * 1000 - 17), abs=1e-6
        )
        assert aim["violated"] == (abs(stop_y) * 1000 > 17)
    assert [r["value"] for r in rows[-2:]] == pytest.approx([0, 1.6], abs=1e-9)
    assert report["merit"] == pytest.approx(sum(r["residual"] ** 2 for r in rows))
    assert any("AIMERR" in v for v in report["violations"])


@pytest.mark.parametrize("aiming", ["paraxial", "iterative", "robust"])
def test_aim_matches_full_pupil_and_single_field_http(aiming):
    lens = double_gauss().model_copy(update={"aiming": aiming})
    center = execute("engineering", {"kind": "vignetting"}, lens)["fields"][-1][
        "center"
    ]
    operands = [
        {"metric": "CHRD", "surface": 6, "field_deg": 15, "target": 0},
        {"metric": "AIMERR", "field_deg": 15, "target": 0},
        {"metric": "VIGN", "field_deg": 15, "target": 0},
    ]
    with TestClient(app) as client:
        response = client.post(
            "/api/tool/merit",
            json={"lens": lens.model_dump(), "args": {"operands": operands}},
        )
    assert response.status_code == 200, response.text
    radius, aim, _ = response.json()["operands"]
    assert aim["value"] == pytest.approx(center["aim_error_um"], abs=1e-9)
    assert aim["value"] == pytest.approx(radius["value"] * 1000, abs=1e-8)
    assert aiming in aim["scope"]


def test_missing_chief_is_not_zero_or_a_shorter_operand_table():
    lens = plate(clear=0.8)
    for metric, error in (("CHRD", "CHRD.*S1"), ("AIMERR", "AIMERR.*未到达像面")):
        with pytest.raises(ValueError, match=error):
            execute(
                "merit",
                {"operands": [{"metric": metric, "target": 0, "weight": 0}]},
                lens,
            )
    for metric in ("CHRD", "AIMERR"):
        with pytest.raises(ValueError, match="瞳坐标"):
            Operand(metric=metric, target=0, py=0.1)
    with pytest.raises(ValueError, match="光阑"):
        Operand(metric="AIMERR", target=0, surface=2)
    with pytest.raises(ValueError, match="面号超出"):
        execute(
            "merit", {"operands": [{"metric": "CHRD", "target": 0, "surface": 5}]}, lens
        )


def test_optimize_plate_thickness_and_check_second_configuration():
    lens = plate()
    original = lens.model_dump()
    scope = {"wavelength_nm": 546, "field_deg": ANGLE}
    limits = {
        "operands": [
            {"metric": "CHRD", "surface": 1, "target": 1.2, **scope},
            {"metric": "AIMERR", "relation": "<=", "hard": True, "target": 15, **scope},
        ]
    }
    result = execute(
        "optimize",
        {
            "variables": [{"surface": 1, "parameter": "gap", "lower": 7, "upper": 14}],
            "limits": limits,
            "seed": 42,
        },
        lens,
    )
    assert result["before"]["operands"][1]["violated"]
    assert result["improved"] and result["feasible"]
    assert result["candidate"]["surfaces"][0]["gap"] == pytest.approx(9, abs=1e-5)
    other = {
        "name": "增厚",
        "offsets": [{"surface": 1, "parameter": "gap", "delta": 3}],
    }
    checked = execute(
        "merit",
        {**limits, "configurations": [other]},
        Lens.model_validate(result["candidate"]),
    )
    base, thicker = checked["configurations"]
    assert base["operands"] == result["after"]["operands"]
    assert not base["violations"] and thicker["operands"][1]["violated"]
    assert lens.model_dump() == original
