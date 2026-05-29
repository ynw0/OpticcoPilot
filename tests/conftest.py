"""Shared pytest fixtures and configuration."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Ensure src/ is importable
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

# Mark integration tests
collect_ignore_glob = ["**/zemax_real/**"]


def _set_test_env() -> None:
    """Set environment defaults for tests."""
    os.environ.setdefault("OPTICCOPILOT_ENVIRONMENT", "test")


_set_test_env()


_OPTICCOPILOT_PREFIX = "OPTICCOPILOT_"


@pytest.fixture(autouse=True)
def _isolate_settings_env() -> "object":
    """Make every test hermetic with respect to OpticCopilot configuration.

    Settings are driven by ``OPTICCOPILOT_*`` environment variables and a cached
    :func:`get_settings` singleton. Without isolation, a test that mutates the
    environment (or a repo-level ``.env``) can change the result of a later test
    depending only on collection order. This fixture snapshots the relevant env
    vars and the settings cache before each test and restores them afterwards.
    """
    saved = {
        k: v for k, v in os.environ.items() if k.startswith(_OPTICCOPILOT_PREFIX)
    }

    try:
        from opticcopilot.config.settings import get_settings

        get_settings.cache_clear()
    except Exception:  # noqa: BLE001 - settings import is optional for some tests
        get_settings = None  # type: ignore[assignment]

    yield

    # Remove any OPTICCOPILOT_* keys added during the test.
    for key in [
        k for k in os.environ if k.startswith(_OPTICCOPILOT_PREFIX)
    ]:
        if key not in saved:
            del os.environ[key]
    # Restore the original values of pre-existing keys.
    for key, value in saved.items():
        os.environ[key] = value

    if get_settings is not None:
        get_settings.cache_clear()


@pytest.fixture
def patch_environ():
    """Temporarily set environment variables, restoring originals afterwards.

    Yields a callable that accepts a ``dict[str, str]`` of variables to set.
    Shared here (rather than in a single test module) so every settings test
    can request it. The autouse ``_isolate_settings_env`` fixture additionally
    clears the cached settings singleton, so tests observe the patched values.

    Example::

        def test_x(patch_environ):
            patch_environ({"OPTICCOPILOT_DEBUG": "true"})
            assert Settings().debug is True
    """
    original = os.environ.copy()
    try:
        yield os.environ.update
    finally:
        os.environ.clear()
        os.environ.update(original)
