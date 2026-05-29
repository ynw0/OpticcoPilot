"""Tests for skills package initialization."""


def test_skills_package_imports():
    """Verify skills package can be imported."""
    from opticcopilot import skills

    assert hasattr(skills, "list_skills")
    assert hasattr(skills, "load_skill")


def test_skills_functions_exist():
    """Verify skills functions are callable."""
    from opticcopilot.skills import list_skills, load_skill
    assert callable(list_skills)
    assert callable(load_skill)


def test_list_skills_returns_list():
    """Verify list_skills returns expected count."""
    from opticcopilot.skills import list_skills
    skills = list_skills()
    assert len(skills) >= 4
