"""六种不同处方，验证实光线、逐色焦距和跨视场的组合评价。"""

import math
from pathlib import Path

import pytest

from opticcopilot.model import Lens
from opticcopilot.tools import execute

ROOT = Path(__file__).resolve().parents[1]
LENSES = (
    "examples/singlet.json",
    "examples/achromatic_doublet.json",
    "examples/hyperbolic_singlet.json",
    "examples/finite_relay.json",
    "examples/cooke_triplet_optiland.json",
    "opticcopilot/double_gauss.json",
)


def focus_plan(lens):
    gap = lens.surfaces[-1].gap
    return {
        "seed": 42,
        "max_evaluations": 40,
        "variables": [
            {
                "surface": len(lens.surfaces),
                "parameter": "gap",
                "lower": gap - 2,
                "upper": gap + 2,
            }
        ],
        "limits": {
            "operands": [
                {"metric": "RMS", "target": 0, "weight": 0},
                {"metric": "MAX", "row_a": 1, "target": 0, "scale": 10},
                {"metric": "MIN", "row_a": 1, "target": 0, "weight": 0},
                {"metric": "SUB", "row_a": 2, "row_b": 3, "target": 0, "weight": 0},
            ]
        },
    }


@pytest.mark.parametrize("file", LENSES)
def test_lens_family(file):
    lens = Lens.model_validate_json((ROOT / file).read_bytes())
    original = lens.model_dump()
    if lens.object_distance_mm is None:
        checks = execute("compare", {}, lens)["checks"]
        assert len(checks) == 2 * len(lens.wavelengths)
        assert max(c["spread_mm"] for c in checks) < 1e-8
        # 固定同一入瞳和像面，逐色核对离轴实光线，近轴焦距一致不保证落点一致。
        for line in range(len(lens.wavelengths)):
            spots = execute(
                "standard_spot",
                {
                    "line": line,
                    "sampling": 2,
                    "reference": "centroid",
                    "compare_os": True,
                },
                lens,
            )
            assert "comparison_error" not in spots, spots.get("comparison_error")
            for row in spots["comparison"]["rows"]:
                assert row["paired"] == row["launched"] == 19
                assert row["clipping_mismatches"] == 0
                assert row["max_intersection_difference_um"] < 1e-7
    else:
        # 两片焦距均为 60 mm，外部 56 mm + 玻璃 6/1.5 mm 达到焦距。
        # 近轴横向放大率为 -1，物高由首面顶点处的半视场定义。
        angle = 0.001
        test = lens.model_copy(update={"fields": [0, angle]})
        image = execute("single_ray", {"field_deg": angle}, test)["path"][-1]
        assert image["xyz_mm"][1] / (
            56 * math.tan(math.radians(angle))
        ) == pytest.approx(-1, abs=1e-8)
    raw = [{"metric": k, "target": 0, "weight": 0} for k in ("CHRD", "AIMERR")]
    measured = execute("merit", {"operands": raw}, lens)
    assert not measured["violations"]
    count = len(lens.fields) * len(lens.wavelengths)
    faces = len(lens.surfaces)
    rows = measured["operands"]
    assert len(rows) == count * (faces + 1)
    stop = next(i for i, s in enumerate(lens.surfaces) if s.stop)
    for i, aim in enumerate(rows[count * faces :]):
        assert aim["value"] == pytest.approx(
            1000 * rows[i * faces + stop]["value"], abs=1e-7
        )

    result = execute("optimize", focus_plan(lens), lens)
    for state in ("before", "after"):
        report = result[state]
        rms = [field["rms_um"] for line in report["lines"] for field in line["fields"]]
        assert len(rms) == count and report["rings"] == 12
        worst, best, span = report["operands"][-3:]
        assert worst["value"] == max(rms)
        assert best["value"] == min(rms)
        assert span["value"] == pytest.approx(max(rms) - min(rms))
        assert report["merit"] == pytest.approx((max(rms) / 10) ** 2)
        assert worst["source_scope"] == report["operands"][rms.index(max(rms))]["scope"]
    assert result["feasible"] and result["after"]["merit"] <= result["before"]["merit"]
    if result["improved"]:
        assert result["after"]["merit"] < result["before"]["merit"]
    else:
        assert result["candidate"] == original
    assert lens.model_dump() == original


def test_on_axis_hyperbolic_lens_has_constant_optical_path():
    lens = Lens.model_validate_json(
        (ROOT / "examples/hyperbolic_singlet.json").read_bytes()
    )
    # R=−f(n−1)，k=−n²。以出射面顶点为零点，n*z + hypot(f-z, r) = f。
    for px, py in [(0, 0), (0.3, 0.4), (-0.6, 0.8), (0, -1)]:
        image = execute("single_ray", {"px": px, "py": py}, lens)["path"][-1]
        assert image["surface"] == "image" and image["passed"]
        assert image["xyz_mm"][:2] == pytest.approx([0, 0], abs=1e-9)
        assert image["opl_mm"] == pytest.approx(1.5 * 5 + 40, abs=1e-9)
