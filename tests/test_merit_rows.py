"""组合行只读取同结构的前行实测值，条件和权重独立判定。"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.design import Limits
from opticcopilot.model import Lens
from opticcopilot.tools import execute

LENS = Lens.model_validate_json(
    (Path(__file__).parents[1] / "examples/singlet.json").read_bytes()
)


def monitor(metric, **kwargs):
    return {"metric": metric, "target": 0, "weight": 0, **kwargs}


def test_raw_values_branches_units_and_configuration_scope():
    args = {
        "configurations": [
            {
                "name": "调焦",
                "weight": 2,
                "offsets": [{"surface": 2, "parameter": "gap", "delta": 2}],
            }
        ],
        "operands": [
            monitor("GAP", surface=1),
            monitor("GAP", surface=2, relation="<=", target=50),
            monitor("ADD", row_a=1, row_b=2),
            monitor("DIV", row_a=2, row_b=1),
            monitor("MUL", row_a=1, row_b=4),
            monitor("SUB", row_a=3, row_b=5),
            monitor("IF", condition_row=2, row_a=6, row_b=2),
            monitor("SUB", configuration="基准", row_a=3, row_b=7, weight=1, target=49),
            monitor(
                "SUB",
                configuration="调焦",
                row_a=7,
                row_b=1,
                weight=1,
                relation="<=",
                target=45,
                hard=True,
            ),
        ],
    }
    with TestClient(app) as client:
        response = client.post(
            "/api/tool/merit", json={"lens": LENS.model_dump(), "args": args}
        )
        assert response.status_code == 200, response.text
        result = response.json()
    base, focus = result["configurations"]
    assert [r["value"] for r in base["operands"]] == pytest.approx(
        [5, 49, 54, 9.8, 49, 5, 5, 49]
    )
    assert [r["value"] for r in focus["operands"]] == pytest.approx(
        [5, 51, 56, 10.2, 51, 5, 51, 46]
    )
    assert focus["operands"][-1]["number"] == 9
    assert [r["unit"] for r in base["operands"]] == ["mm"] * 3 + ["1"] + ["mm"] * 4
    assert base["operands"][6]["source_scope"] == "选用第 6 行"
    assert focus["operands"][6]["source_scope"] == "选用第 2 行"
    assert not base["violations"] and focus["operands"][-1]["violated"]
    assert result["merit"] == pytest.approx(2 / 3)
    report = execute(
        "professional_report",
        {"limits": args, "rings": 4, "grid": 64, "frequency_lp_mm": 10},
        LENS,
    )
    assert [s["constraints_status"] for s in report["states"]] == [
        "satisfied",
        "violated",
    ]
    assert report["states"][1]["evaluation"]["operands"] == focus["operands"]


def test_only_selected_structure_contributes_with_fixed_residual_size():
    limits = {
        "configurations": [
            {
                "name": "移焦",
                "offsets": [
                    {
                        "surface": 2,
                        "parameter": "gap",
                        "delta": 0,
                        "lower": -2,
                        "upper": 2,
                    }
                ],
            }
        ],
        "operands": [
            monitor("TTL", configuration="移焦"),
            monitor("GAP", surface=1, configuration="移焦"),
            monitor("SUB", configuration="移焦", row_a=1, row_b=2, target=50, weight=1),
        ],
    }
    original = LENS.model_dump()
    plan = {"limits": limits, "seed": 73, "method": "dls"}
    data = execute("optimize", plan, LENS)
    assert data["improved"] and data["feasible"]
    assert data["before"]["operands"] == []
    assert data["before"]["configurations"][0]["merit"] == 0
    assert data["before"]["merit"] == pytest.approx(0.5)
    assert data["after"]["merit"] < 1e-10
    assert data["candidate_plan"] == execute("optimize", plan, LENS)["candidate_plan"]
    assert LENS.model_dump() == original
    assert limits["configurations"][0]["offsets"][0]["delta"] == 0


def test_sweep_uses_node_specific_rows_only_at_their_nodes():
    limits = {
        "configurations": [
            {
                "name": "终点",
                "offsets": [{"surface": 2, "parameter": "gap", "delta": 1}],
            }
        ],
        "operands": [
            monitor("GAP", surface=2),
            monitor("GAP", surface=2, configuration="基准", target=48, weight=1),
            monitor("GAP", surface=2, configuration="终点", target=48, weight=1),
        ],
    }
    result = execute(
        "zoom_sweep", {"limits": limits, "intervals": 2, "frequency_lp_mm": 10}, LENS
    )
    assert [s["merit"] for s in result["samples"]] == pytest.approx([1, 0, 4])


@pytest.mark.parametrize(
    ("ops", "issue"),
    [
        ([monitor("MAX", row_a=1)], "只能引用前行"),
        ([monitor("TTL", configuration="不存在")], "不存在的结构"),
        ([monitor("TTL", configuration="基准"), monitor("MIN", row_a=1)], "结构范围"),
        (
            [monitor("TTL"), monitor("RMS"), monitor("SUB", row_a=1, row_b=2)],
            "单位不兼容",
        ),
        ([monitor("IF", row_a=1, row_b=2)], "条件行"),
        ([monitor("EFL", row_a=1)], "仅组合运算"),
        ([monitor("MAX", row_a=1, field_deg=0)], "来源行指定"),
    ],
)
def test_invalid_row_graph(ops, issue):
    with pytest.raises(ValueError, match=issue):
        Limits(operands=ops)


def test_no_implicit_pairing_division_by_zero_or_native_export():
    with pytest.raises(ValueError, match="2 个结果"):
        execute(
            "merit",
            {"operands": [monitor("RMS"), monitor("ADD", row_a=1, row_b=1)]},
            LENS,
        )
    with pytest.raises(ValueError, match="分母"):
        execute(
            "merit",
            {
                "operands": [
                    monitor("CHRD", field_deg=0, surface=1),
                    monitor("DIV", row_a=1, row_b=1),
                ]
            },
            LENS,
        )
    report = execute(
        "zmx_export",
        {
            "operands": [
                monitor("GAP", surface=2, configuration="基准"),
                monitor("MAX", row_a=1, configuration="基准"),
            ]
        },
        LENS,
    )
    assert report["merit_count"] == 0
    assert all("本地工程" in row["reason"] for row in report["merit_rows"])


def test_close_wavelengths_have_distinct_extreme_sources():
    data = LENS.model_dump()
    data["wavelengths"] = [587.5618, 587.5619]
    report = execute(
        "merit",
        {"operands": [monitor("EFL"), monitor("MAX", row_a=1)]},
        Lens.model_validate(data),
    )
    a, b, worst = report["operands"]
    assert a["scope"] == "587.5618 nm" and b["scope"] == "587.5619 nm"
    # 同一常数折射率，两条谱线并列时取第一条。
    assert worst["source_scope"] == a["scope"]
