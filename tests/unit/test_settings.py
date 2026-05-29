"""Unit tests for settings module."""

from __future__ import annotations

import os
from typing import Literal

import pytest
from pydantic import ValidationError

from opticcopilot.config.settings import Settings, ZemaxSettings, get_settings


class TestZemaxSettingsDefaults:
    """Test ZemaxSettings default values."""

    def test_installation_path_default_empty(self) -> None:
        settings = ZemaxSettings()
        assert settings.installation_path == ""

    def test_version_default(self) -> None:
        settings = ZemaxSettings()
        assert settings.version == "2024 R2"

    def test_timeout_seconds_default(self) -> None:
        settings = ZemaxSettings()
        assert settings.timeout_seconds == 30

    def test_mode_default_standalone(self) -> None:
        settings = ZemaxSettings()
        assert settings.mode == "standalone"


class TestZemaxSettingsEnvOverride:
    """Test ZemaxSettings environment variable override."""

    def test_installation_path_override(self) -> None:
        settings = ZemaxSettings(
            installation_path="C:\\Program Files\\Zemax"
        )
        assert settings.installation_path == "C:\\Program Files\\Zemax"

    def test_version_override(self) -> None:
        settings = ZemaxSettings(version="2023 R1")
        assert settings.version == "2023 R1"

    def test_timeout_override(self) -> None:
        settings = ZemaxSettings(timeout_seconds=60)
        assert settings.timeout_seconds == 60

    def test_mode_interactive(self) -> None:
        settings = ZemaxSettings(mode="interactive")
        assert settings.mode == "interactive"


class TestZemaxSettingsValidation:
    """Test ZemaxSettings validation."""

    def test_invalid_mode_raises_error(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            ZemaxSettings(mode="invalid")
        errors = exc_info.value.errors()
        assert any(
            e["loc"] == ("mode",) and "literal_error" in str(e["type"]).lower()
            for e in errors
        )

    def test_timeout_less_than_one_raises_error(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            ZemaxSettings(timeout_seconds=0)
        errors = exc_info.value.errors()
        assert any(e["loc"] == ("timeout_seconds",) for e in errors)


class TestSettingsDefaults:
    """Test Settings default values."""

    def test_app_name_default(self) -> None:
        settings = Settings()
        assert settings.app_name == "OpticCopilot"

    def test_debug_default_false(self) -> None:
        settings = Settings()
        assert settings.debug is False

    def test_environment_default_development(self) -> None:
        settings = Settings()
        assert settings.environment == "development"

    def test_zemax_nested_settings(self) -> None:
        settings = Settings()
        assert isinstance(settings.zemax, ZemaxSettings)
        assert settings.zemax.mode == "standalone"


class TestSettingsEnvOverride:
    """Test Settings environment variable override."""

    def test_app_name_override(self) -> None:
        settings = Settings(app_name="TestApp")
        assert settings.app_name == "TestApp"

    def test_debug_override(self) -> None:
        settings = Settings(debug=True)
        assert settings.debug is True

    def test_environment_override(self) -> None:
        settings = Settings(environment="production")
        assert settings.environment == "production"

    def test_environment_invalid_raises_error(self) -> None:
        with pytest.raises(ValidationError):
            Settings(environment="staging")


class TestGetSettingsSingleton:
    """Test get_settings singleton behavior."""

    def test_returns_same_instance(self) -> None:
        get_settings.cache_clear()
        s1 = get_settings()
        s2 = get_settings()
        assert s1 is s2

    def test_cached_after_first_call(self) -> None:
        get_settings.cache_clear()
        s1 = get_settings()
        # lru_cache should return cached value
        assert get_settings.cache_info().hits == 0
        s2 = get_settings()
        assert get_settings.cache_info().hits == 1


# ``patch_environ`` is provided by tests/conftest.py (shared across modules).
# The autouse ``_isolate_settings_env`` fixture there also snapshots/restores
# OPTICCOPILOT_* env vars and clears the settings cache around every test,
# which is what makes these env-driven tests deterministic.


class TestSettingsFromEnv:
    """Test Settings loading from environment variables."""

    def test_env_prefix_applied(self, patch_environ) -> None:
        env_vars = {
            "OPTICCOPILOT_APP_NAME": "MyApp",
            "OPTICCOPILOT_DEBUG": "true",
            "OPTICCOPILOT_ENVIRONMENT": "test",
        }
        patch_environ(env_vars)
        settings = Settings()
        assert settings.app_name == "MyApp"
        assert settings.debug is True
        assert settings.environment == "test"

    def test_nested_zemax_via_env(self, patch_environ) -> None:
        env_vars = {
            "OPTICCOPILOT_ZEMAX__VERSION": "2023 R1",
            "OPTICCOPILOT_ZEMAX__TIMEOUT_SECONDS": "45",
            "OPTICCOPILOT_ZEMAX__MODE": "interactive",
        }
        patch_environ(env_vars)
        settings = Settings()
        assert settings.zemax.version == "2023 R1"
        assert settings.zemax.timeout_seconds == 45
        assert settings.zemax.mode == "interactive"


class TestZemaxSettingsFromEnv:
    """Test ZemaxSettings loading from environment variables."""

    def test_env_prefix_applied(self, patch_environ) -> None:
        env_vars = {
            "OPTICCOPILOT_ZEMAX_INSTALLATION_PATH": "C:\\Zemax",
            "OPTICCOPILOT_ZEMAX_VERSION": "2022 R2",
        }
        patch_environ(env_vars)
        settings = ZemaxSettings()
        assert settings.installation_path == "C:\\Zemax"
        assert settings.version == "2022 R2"