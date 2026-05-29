"""Skill loader for OpenCode-style Markdown skill files."""

from __future__ import annotations

from pathlib import Path

from opticcopilot.core.logging_config import get_logger

logger = get_logger(__name__)

_SKILLS_DIR = Path(__file__).parent


def list_skills() -> list[str]:
    """List all available skill names.

    Returns:
        Sorted list of skill names (without .md extension).
    """
    skills = sorted(
        f.stem for f in _SKILLS_DIR.glob("*.md")
        if f.suffix == ".md" and not f.name.startswith("_")
    )
    logger.debug("Listed skills", count=len(skills))
    return skills


def load_skill(name: str) -> dict[str, object]:
    """Load a skill by name.

    Args:
        name: Skill name without extension (e.g., 'lens_design').

    Returns:
        Dict with frontmatter fields and 'content' key.

    Raises:
        FileNotFoundError: If the skill file does not exist.
    """
    skill_path = _SKILLS_DIR / f"{name}.md"
    if not skill_path.exists():
        raise FileNotFoundError(f"Skill not found: {name}")

    text = skill_path.read_text(encoding="utf-8")

    # Parse YAML frontmatter
    frontmatter: dict = {}
    content = text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            for line in parts[1].strip().split("\n"):
                line = line.strip()
                if ":" in line:
                    key, _, value = line.partition(":")
                    frontmatter[key.strip()] = value.strip()
            content = parts[2].strip()

    frontmatter["content"] = content
    logger.info("Loaded skill", name=name)
    return frontmatter
