"""Requirement parsing edge cases that can silently change optical targets."""

from __future__ import annotations

import json

from opticcopilot.core.requirements import (
    _merge_llm_requirement_result,
    parse_requirements,
    parse_requirements_ai_first,
)


def test_fov_value_before_keyword_is_preserved() -> None:
    req = parse_requirements("Design an 8mm F/2.0 120 degree FOV wide-angle lens")

    assert req.efl == 8.0
    assert req.f_number == 2.0
    assert req.fov == 120.0


def test_finite_conjugate_na_is_parsed() -> None:
    req = parse_requirements("40x microscope objective NA 0.95")

    assert req.lens_type == "microscope"
    assert req.conjugate == "finite"
    assert req.object_na == 0.95


def test_chinese_finite_conjugate_microscope_objective_is_structured() -> None:
    req = parse_requirements(
        "\u8bbe\u8ba1\u4f18\u5316\u4e00\u4e2a\u4f4e\u500d\u6d88\u8272\u5dee"
        "\u663e\u5fae\u7269\u955c\uff0c\u5176\u5782\u8f74\u653e\u5927\u7387"
        "\u4e3a3X\uff0c\u6570\u503c\u5b54\u5f84NA=0.1\uff0c\u6709\u9650"
        "\u5171\u8f6d\u7269\u955c\uff0c\u5176\u5171\u8f6d\u8ddd\u79bb\u4e3a"
        "195mm\uff0c\u53ef\u89c1\u5149\u6ce2\u6bb5\uff0c\u89c6\u573a"
        "\u8bbe\u7f6e\u4e3a\u7269\u9ad810mm"
    )

    assert req.lens_type == "microscope"
    assert req.conjugate == "finite"
    assert req.magnification == 3.0
    assert req.object_na == 0.1
    assert req.conjugate_distance == 195.0
    assert req.object_height == 10.0
    assert req.efl == 36.5625
    assert req.wavelength_range == "400-700nm"


def test_chinese_microscope_objective_with_working_f_number_and_object_fields() -> None:
    req = parse_requirements(
        "\u8bbe\u8ba1\u4f18\u5316\u4e00\u4e2a\u4f4e\u500d\u6d88\u8272\u5dee"
        "\u663e\u5fae\u7269\u955c\uff0c\u5176\u5782\u8f74\u653e\u5927\u7387"
        "\u4e3a3X\uff0c\u6570\u503c\u5b54\u5f84NA=0.1\uff0c\u6709\u9650"
        "\u5171\u8f6d\u7269\u955c\uff0c\u5176\u5171\u8f6d\u8ddd\u79bb\u4e3a"
        "195mm\uff0c\u53ef\u89c1\u5149\u6ce2\u6bb5\uff0c\u89c6\u573a"
        "\u8bbe\u7f6e\u4e3a\u7269\u9ad810mm\u5de5\u4f5c F \u6570"
        "\u8bbe\u4e3a 15\uff1b\u89c6\u573a\u91c7\u7528\u7269\u9ad8 "
        "10mm\uff0c\u8bbe\u7f6e 0\u30017\u300110 mm \u4e09\u4e2a"
        "\u7269\u65b9\u89c6\u573a\u70b9\uff0c\u7c7b\u578b\u4e3a Object Height\u3002"
    )

    assert req.lens_type == "microscope"
    assert req.conjugate == "finite"
    assert req.magnification == 3.0
    assert req.object_na == 0.1
    assert req.working_f_number == 15.0
    assert req.f_number == 15.0
    assert req.conjugate_distance == 195.0
    assert req.object_height == 10.0
    assert req.field_points == [0.0, 7.0, 10.0]
    assert req.efl == 36.5625
    assert req.wavelength_range == "400-700nm"


def test_zoom_range_requests_zoom_capability() -> None:
    req = parse_requirements("Design a 24-70mm F/2.8 zoom lens")

    assert req.lens_type == "zoom"
    assert req.requested_capabilities == ["zoom"]
    assert req.capability_subtype == "zoom"


def test_cassegrain_requests_reflective_capability() -> None:
    req = parse_requirements("Design a 1000mm F/10 Cassegrain reflective telescope")

    assert req.lens_type == "cassegrain"
    assert req.requested_capabilities == ["reflective"]
    assert req.capability_subtype == "cassegrain"


def test_manufacturing_constraints_are_parsed_from_english() -> None:
    req = parse_requirements(
        "Design a 50mm F/4 lens, minimum edge thickness 0.5mm, "
        "maximum center thickness 15mm, minimum air gap 0.2mm"
    )

    assert req.manufacturing_constraints == {
        "min_edge_thickness_mm": 0.5,
        "max_center_thickness_mm": 15.0,
        "min_air_gap_mm": 0.2,
    }


def test_manufacturing_constraints_are_parsed_from_chinese() -> None:
    req = parse_requirements(
        "\u8bbe\u8ba1\u4e00\u4e2a50mm F/4\u955c\u5934\uff0c"
        "\u6700\u5c0f\u8fb9\u7f18\u539a\u5ea60.5mm\uff0c"
        "\u6700\u5927\u4e2d\u5fc3\u539a\u5ea615mm\uff0c"
        "\u6700\u5c0f\u7a7a\u6c14\u95f4\u96990.2mm"
    )

    assert req.manufacturing_constraints == {
        "min_edge_thickness_mm": 0.5,
        "max_center_thickness_mm": 15.0,
        "min_air_gap_mm": 0.2,
    }


def test_ai_extraction_accepts_per_field_mtf_target_shape() -> None:
    class Client:
        def complete(self, messages):  # noqa: ANN001
            return {
                "content": json.dumps(
                    {
                        "efl": 50,
                        "f_number": 4,
                        "field_points": [0, 7, 10],
                        "mtf_target": {
                            "field_point_0mm": {"axial": ">= 0.5", "radial": ">= 0.5"},
                            "field_point_7mm": {"axial": ">= 0.4", "radial": ">= 0.4"},
                            "field_point_10mm": {"axial": ">= 0.3", "radial": ">= 0.3"},
                        },
                    }
                )
            }

    req = parse_requirements_ai_first(
        "Design a 50mm F/4 lens with MTF 0.5 center, 0.4 mid, 0.3 edge",
        llm_client=Client(),
    )

    assert req.mtf_target == 0.3
    assert req.fallback_warnings == []


def test_ai_extraction_repairs_schema_invalid_fields_before_fallback() -> None:
    class Client:
        def __init__(self) -> None:
            self.calls = 0

        def complete(self, messages):  # noqa: ANN001
            self.calls += 1
            if self.calls == 1:
                return {
                    "content": json.dumps(
                        {
                            "efl": 50,
                            "f_number": 4,
                            "wavelengths": {"primary": 0.55},
                        }
                    )
                }
            return {
                "content": json.dumps(
                    {
                        "efl": 50,
                        "f_number": 4,
                        "wavelengths": [0.486, 0.588, 0.656],
                    }
                )
            }

    client = Client()
    req = parse_requirements_ai_first(
        "Design a 50mm F/4 visible lens",
        llm_client=client,
    )

    assert client.calls == 2
    assert req.wavelengths == [0.486, 0.588, 0.656]
    assert req.fallback_warnings == []


def test_ai_first_merge_keeps_llm_fields_when_rules_do_not_parse_them() -> None:
    rule_result = parse_requirements("设计一个语义复杂的物镜需求")

    req = _merge_llm_requirement_result(
        rule_result,
        {
            "lens_type": "microscope",
            "magnification": 3.0,
            "object_na": 0.1,
            "working_f_number": 15.0,
            "field_points": [0, 7, 10],
            "assumptions": ["由 AI 结构化提取，规则解析未覆盖该表达。"],
        },
        rule_result.raw_text,
    )

    assert req.lens_type == "microscope"
    assert req.magnification == 3.0
    assert req.object_na == 0.1
    assert req.working_f_number == 15.0
    assert req.field_points == [0.0, 7.0, 10.0]


def test_bare_windows_zemax_path_with_fullwidth_colon_is_extracted() -> None:
    req = parse_requirements(
        "C\uff1a\\Users\\24388\\Documents\\Zemax\\Samples\\Physical Optics\\"
        "Aplanatic Lens.ZMX\u201d\u4f18\u5316\u8be5\u955c\u50cf\u5dee\u3002"
    )

    assert req.starting_point_path == (
        "C:\\Users\\24388\\Documents\\Zemax\\Samples\\Physical Optics\\"
        "Aplanatic Lens.ZMX"
    )
