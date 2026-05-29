"""Unit tests for skills system."""

from __future__ import annotations

import pytest

from opticcopilot.skills import list_skills, load_skill


class TestSkills:
    """Tests for skills loader."""

    def test_list_skills_returns_four(self) -> None:
        skills = list_skills()
        assert len(skills) >= 4, f"Expected at least 4 skills, got {len(skills)}"
        expected = {"lens_design", "zemax_api", "merit_function", "optical_analysis", "manufacturing", "quality_assessment", "system_integration"}
        assert set(skills).issuperset({"lens_design", "zemax_api", "merit_function", "optical_analysis"})

    def test_load_lens_design(self) -> None:
        skill = load_skill("lens_design")
        assert skill.get("name") == "lens-design"
        assert "## Purpose" in skill["content"]
        assert "## Workflow" in skill["content"]
        assert "## Examples" in skill["content"]
        assert "## Limitations" in skill["content"]

    def test_load_zemax_api(self) -> None:
        skill = load_skill("zemax_api")
        assert skill.get("name") == "zemax-api"
        assert skill.get("domain") == "optical-engineering"

    def test_load_merit_function(self) -> None:
        skill = load_skill("merit_function")
        assert "## Purpose" in skill["content"]
        assert "## Workflow" in skill["content"]

    def test_load_optical_analysis(self) -> None:
        skill = load_skill("optical_analysis")
        assert len(skill["content"]) > 500

    def test_missing_skill_raises(self) -> None:
        with pytest.raises(FileNotFoundError):
            load_skill("nonexistent")

    def test_all_skills_have_required_sections(self) -> None:
        required = ["## Purpose", "## Workflow", "## Examples", "## Limitations"]
        for name in list_skills():
            skill = load_skill(name)
            for section in required:
                assert section in skill["content"], f"{name} missing {section}"
