"""Starting-point selection edge cases."""

from __future__ import annotations

from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.agents.chief_designer import ChiefDesignResult, _enforce_requirement_lens_form
from opticcopilot.knowledge.starting_point import select_starting_point


def test_petzval_wide_fov_can_use_real_wide_angle_starting_point() -> None:
    req = DesignRequirements(efl=8.0, f_number=2.0, fov=120.0, lens_type="wide-angle")

    chosen, candidates = select_starting_point(req, "petzval")

    assert chosen is not None
    assert candidates
    assert chosen.path.exists()
    assert chosen.lens_form in {"wide_angle", "inverted_telephoto", "double_gauss"}


def test_explicit_wide_angle_requirement_overrides_incompatible_llm_form() -> None:
    req = DesignRequirements(efl=8.0, f_number=2.0, fov=120.0, lens_type="wide-angle")
    form_result = {"form": "cooke_triplet", "rationale": "LLM chose Cooke"}
    result = ChiefDesignResult()

    _enforce_requirement_lens_form(req, form_result, result)

    assert form_result["form"] == "wide_angle"
    assert result.reasoning_trace


def test_reflective_cassegrain_request_finds_real_zebase_starting_point() -> None:
    req = DesignRequirements(
        efl=1000.0,
        f_number=10.0,
        fov=2.0,
        lens_type="cassegrain",
        requested_capabilities=["reflective"],
        capability_subtype="cassegrain",
    )

    chosen, candidates = select_starting_point(req, "cassegrain")

    assert chosen is not None
    assert candidates
    assert chosen.path.exists()
    assert chosen.source == "zebase"
    assert chosen.lens_form == "cassegrain"
    assert "cassegrain" in chosen.name.lower()
