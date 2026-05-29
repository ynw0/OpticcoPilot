"""Skills package for OpticCopilot.

Provides OpenCode-style Markdown skill files and a loader
for structured access to optical engineering workflows.
"""

from __future__ import annotations

from opticcopilot.skills.loader import list_skills, load_skill

__all__ = ["list_skills", "load_skill"]
