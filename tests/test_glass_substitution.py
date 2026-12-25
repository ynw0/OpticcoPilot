"""Material substitution uses the real catalog and the same optimizer for each candidate."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.design import GlassConstraints, Substitution, summary
from opticcopilot.model import Lens, glass_indices
from opticcopilot.tools import execute


def singlet():
    return Lens.model_validate_json(
        (Path(__file__).resolve().parents[1] / "examples/singlet.json").read_text()
    )


def test_substitute_reoptimizes_with_real_material_limits():
    lens = singlet()
    original = lens.model_dump()
    args = {
        "surface": 1,
        "materials": ["schott:N-BK7", "schott:N-BAK4"],
        "optimization": {
            "variables": [{"surface": 2, "parameter": "gap", "lower": 35, "upper": 60}],
            "max_evaluations": 8,
        },
        "material_constraints": {
            "catalogs": ["SCHOTT"],
            "require_available": True,
            "max_unit_cost": 100,
            "cost_basis": "CNY/件",
            "offers": [{"glass": "schott:N-BK7", "available": True,
                        "unit_cost": 10, "source": "测试采购记录，非实时市场报价"}],
            "nd_min": 1.50,
            "vd_min": 60,
            "temperature_range_c": [10, 40],
            "max_abs_mean_dn_dt_per_k": 1e-4,
        },
    }
    with TestClient(app) as client:
        response = client.post("/api/tool/substitute", json={"lens": original, "args": args})
    assert response.status_code == 200, response.text
    result = response.json()
    good, rejected = result["samples"]
    assert result["reference_optimization"]["evaluations"] > 0
    assert result["reference"]["merit"] < result["before"]["merit"]
    assert good["optimization"]["evaluations"] > 0
    assert good["merit"] < good["fixed_merit"]
    assert not good["violations"]
    material = good["material"]
    n_f, n_d, n_c = glass_indices(good["glass"], (486.1327, 587.5618, 656.2725))
    assert material["nd"] == pytest.approx(n_d)
    assert material["vd"] == pytest.approx((n_d - 1)/(n_f - n_c))
    lo = glass_indices(good["glass"], tuple(lens.wavelengths), 10)[0]
    hi = glass_indices(good["glass"], tuple(lens.wavelengths), 40)[0]
    assert material["mean_dn_dt_per_k"][0] == pytest.approx((hi-lo)/30)
    assert rejected["state"] == "material_fail"
    assert any("报价" in v for v in rejected["violations"])
    assert any("供货" in v for v in rejected["violations"])
    assert result["selected_glass"] == good["glass"]
    assert result["improvement_reason"] == "material_constraints"
    candidate = Lens.model_validate(result["candidate"])
    assert candidate.surfaces[0].n == "schott:N-BK7"
    assert candidate.surfaces[1].gap != lens.surfaces[1].gap
    plan = Substitution.model_validate(args)
    assert summary(candidate, plan.limits)["merit"] == pytest.approx(result["after"]["merit"])
    assert result["candidate_plan"]["variables"] == plan.optimization.model_dump()["variables"]
    assert lens.model_dump() == original


def test_material_constraint_unknown_is_not_passed_and_fixed_mode_remains():
    lens = singlet()
    result = execute("substitute", {"surface": 1, "materials": ["schott:N-BK7"]}, lens)
    assert not result["reoptimized"]
    assert result["samples"][0]["state"] == "pass"
    assert result["samples"][0]["material"]["available"] is None
    assert result["samples"][0]["material"]["unit_cost"] is None
    limits = GlassConstraints.model_validate({
        "temperature_range_c": [10, 40], "max_abs_mean_dn_dt_per_k": 0,
    })
    report = limits.inspect("schott:N-BK7", lens)
    assert report["mean_dn_dt_per_k"]
    assert any("热折射率" in v for v in report["violations"])
    with pytest.raises(ValueError, match="计价单位"):
        GlassConstraints(max_unit_cost=5)
    with pytest.raises(ValueError, match="温区"):
        GlassConstraints(max_abs_mean_dn_dt_per_k=0)
