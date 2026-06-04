"""Tests for Merit Function Intelligence (Phase 11)."""

from __future__ import annotations

from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.zemax.merit_intelligence import (
    build_intelligent_merit,
    select_strategy,
    tune_weights,
)


class TestBuildIntelligentMerit:
    def test_basic_merit(self):
        req = DesignRequirements(efl=50, f_number=4.0)
        m = build_intelligent_merit(req, "cooke_triplet")
        assert "operands" in m
        assert len(m["operands"]) >= 2
        assert "EFFL" in m["operands"]
        assert "ISFN" in m["operands"]
        assert m["type"] == "native_default_image_quality"
        assert m["use_default_image_quality_merit"] is True

    def test_wide_angle_adds_fcur(self):
        req = DesignRequirements(efl=12, f_number=2.8, fov=90)
        m = build_intelligent_merit(req, "inverted_telephoto")
        assert "FCUR" in m["operands"]

    def test_mtf_target_adds_operands(self):
        req = DesignRequirements(efl=50, f_number=4, mtf_target=0.3)
        m = build_intelligent_merit(req)
        assert m["default_image_quality"]["criterion"] == "contrast"
        mtf_operands = [
            spec for spec in m["operands"].values()
            if isinstance(spec, dict) and spec.get("type") in {"MTFT", "MTFS"}
        ]
        assert len(mtf_operands) == 2
        assert {op["type"] for op in mtf_operands} == {"MTFT", "MTFS"}
        assert all(op["target"] == 0.3 for op in mtf_operands)

    def test_mtf_target_expands_over_user_fields_and_waves(self):
        req = DesignRequirements(
            efl=8,
            f_number=2,
            mtf_target=0.25,
            field_points=[0, 42, 60],
            wavelengths=[0.486, 0.588, 0.656],
        )
        m = build_intelligent_merit(req)
        mtf_operands = [
            spec for spec in m["operands"].values()
            if isinstance(spec, dict) and spec.get("type") in {"MTFT", "MTFS"}
        ]
        assert len(mtf_operands) == 18
        assert {op["params"]["Field"] for op in mtf_operands} == {1, 2, 3}
        assert {op["params"]["Wave"] for op in mtf_operands} == {1, 2, 3}

    def test_cra_constraint(self):
        req = DesignRequirements(efl=50, cra_max=25)
        m = build_intelligent_merit(req)
        assert "RAID" in m["operands"]

    def test_ttl_constraint(self):
        req = DesignRequirements(efl=50, ttl_max=65)
        m = build_intelligent_merit(req)
        assert "TOTR" in m["operands"]

    def test_manufacturing_constraints_drive_wizard_boundaries(self):
        req = DesignRequirements(
            efl=50,
            manufacturing_constraints={
                "min_edge_thickness_mm": 0.5,
                "min_center_thickness_mm": 1.2,
                "min_air_gap_mm": 0.3,
            },
        )
        m = build_intelligent_merit(req)

        assert m["default_image_quality"]["glass_edge_thickness"] == 0.5
        assert m["default_image_quality"]["air_edge_thickness"] == 0.5
        assert m["default_image_quality"]["glass_min"] == 1.2
        assert m["default_image_quality"]["air_min"] == 0.3
        assert "MNEG" in m["operands"]
        assert "MNEA" in m["operands"]


class TestTuneWeights:
    def test_increase_mtf_weight_when_below_target(self):
        merit = build_intelligent_merit(DesignRequirements(efl=50, mtf_target=0.3))
        tuned = tune_weights(merit, {"mtf": 0.15}, {"mtf": 0.3})
        assert (
            tuned["default_image_quality"]["overall_weight"]
            >= merit["default_image_quality"]["overall_weight"]
        )

    def test_increase_distortion_weight_when_above_target(self):
        merit = build_intelligent_merit(DesignRequirements(efl=50, distortion_limit=5))
        tuned = tune_weights(merit, {"distortion": 8.0}, {"distortion": 4.0})
        assert tuned["operands"]["DIMX"]["weight"] >= merit["operands"]["DIMX"]["weight"]

    def test_no_change_on_missing_data(self):
        merit = build_intelligent_merit(DesignRequirements(efl=50))
        tuned = tune_weights(merit, {}, {})
        assert tuned["operands"]["EFFL"]["weight"] == 1.0


class TestSelectStrategy:
    def test_fast_wide_selects_mtf_first(self):
        req = DesignRequirements(efl=12, f_number=1.8, fov=90)
        s = select_strategy(req)
        assert s["name"] == "MTF First"

    def test_standard_selects_balanced(self):
        req = DesignRequirements(efl=50, f_number=4.0, fov=10)
        s = select_strategy(req)
        assert s["name"] == "Balanced"

    def test_telephoto_selects_sequential(self):
        req = DesignRequirements(efl=150, f_number=4.0, fov=5)
        s = select_strategy(req)
        assert s["name"] == "Sequential"

    def test_strategy_has_phases(self):
        req = DesignRequirements(efl=50)
        s = select_strategy(req)
        assert len(s["phases"]) >= 1
