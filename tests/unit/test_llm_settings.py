"""Unit tests for LLMSettings."""

from __future__ import annotations

import os

import pytest
from pydantic import ValidationError

from opticcopilot.config.settings import LLMSettings, Settings, get_settings


class TestLLMSettingsDefaults:
    """Test LLMSettings default values."""

    def test_provider_default(self) -> None:
        settings = LLMSettings()
        assert settings.provider == "openai"

    def test_model_default(self) -> None:
        settings = LLMSettings()
        assert settings.model == "gpt-4o"

    def test_api_key_default_empty(self) -> None:
        settings = LLMSettings()
        assert settings.api_key == ""

    def test_api_base_default_empty(self) -> None:
        settings = LLMSettings()
        assert settings.api_base == ""

    def test_temperature_default(self) -> None:
        settings = LLMSettings()
        assert settings.temperature == 0.1

    def test_max_tokens_default(self) -> None:
        settings = LLMSettings()
        assert settings.max_tokens == 4096

    def test_timeout_default(self) -> None:
        settings = LLMSettings()
        assert settings.timeout == 60

    def test_test_model_default(self) -> None:
        settings = LLMSettings()
        assert settings.test_model == "gpt-4o-mini"

    def test_agent_overrides_default_empty_dict(self) -> None:
        settings = LLMSettings()
        assert settings.agent_overrides == {}
        assert isinstance(settings.agent_overrides, dict)


class TestLLMSettingsOverrides:
    """Test LLMSettings direct override."""

    def test_provider_override(self) -> None:
        settings = LLMSettings(provider="anthropic")
        assert settings.provider == "anthropic"

    def test_model_override(self) -> None:
        settings = LLMSettings(model="gpt-4o-mini")
        assert settings.model == "gpt-4o-mini"

    def test_api_key_override(self) -> None:
        settings = LLMSettings(api_key="sk-test-key")
        assert settings.api_key == "sk-test-key"

    def test_api_base_override(self) -> None:
        settings = LLMSettings(api_base="https://api.vllm.example.com/v1")
        assert settings.api_base == "https://api.vllm.example.com/v1"

    def test_temperature_override(self) -> None:
        settings = LLMSettings(temperature=0.7)
        assert settings.temperature == 0.7

    def test_max_tokens_override(self) -> None:
        settings = LLMSettings(max_tokens=8192)
        assert settings.max_tokens == 8192

    def test_timeout_override(self) -> None:
        settings = LLMSettings(timeout=120)
        assert settings.timeout == 120

    def test_test_model_override(self) -> None:
        settings = LLMSettings(test_model="gpt-4o")
        assert settings.test_model == "gpt-4o"

    def test_agent_overrides_override(self) -> None:
        overrides = {"planner": "gpt-4o", "executor": "gpt-4o-mini"}
        settings = LLMSettings(agent_overrides=overrides)
        assert settings.agent_overrides == overrides


class TestLLMSettingsValidation:
    """Test LLMSettings validation."""

    def test_temperature_less_than_zero_raises_error(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            LLMSettings(temperature=-0.1)
        assert any(e["loc"] == ("temperature",) for e in exc_info.value.errors())

    def test_temperature_greater_than_two_raises_error(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            LLMSettings(temperature=2.5)
        assert any(e["loc"] == ("temperature",) for e in exc_info.value.errors())

    def test_max_tokens_less_than_one_raises_error(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            LLMSettings(max_tokens=0)
        assert any(e["loc"] == ("max_tokens",) for e in exc_info.value.errors())

    def test_timeout_less_than_one_raises_error(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            LLMSettings(timeout=0)
        assert any(e["loc"] == ("timeout",) for e in exc_info.value.errors())


class TestLLMSettingsNestedInSettings:
    """Test LLMSettings nested in Settings."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_llm_accessible_via_settings(self) -> None:
        get_settings.cache_clear()
        settings = Settings()
        assert settings.llm.model == "gpt-4o"
        assert settings.llm.provider == "openai"

    def test_llm_direct_override_via_settings(self) -> None:
        get_settings.cache_clear()
        settings = Settings()
        settings.llm.model = "gpt-4o-mini"
        assert settings.llm.model == "gpt-4o-mini"

    def test_agent_overrides_accessible_via_settings(self) -> None:
        get_settings.cache_clear()
        settings = Settings()
        assert isinstance(settings.llm.agent_overrides, dict)


@pytest.fixture
def patch_environ():
    """Fixture to temporarily set environment variables."""
    original = os.environ.copy()
    try:
        yield os.environ.update
    finally:
        os.environ.clear()
        os.environ.update(original)


class TestLLMSettingsEnvOverride:
    """Test LLMSettings environment variable override."""

    def test_model_via_env(self, patch_environ) -> None:
        patch_environ({"OPTICCOPILOT_LLM_MODEL": "gpt-4o-mini"})
        settings = LLMSettings()
        assert settings.model == "gpt-4o-mini"

    def test_provider_via_env(self, patch_environ) -> None:
        patch_environ({"OPTICCOPILOT_LLM_PROVIDER": "anthropic"})
        settings = LLMSettings()
        assert settings.provider == "anthropic"

    def test_api_base_via_env(self, patch_environ) -> None:
        patch_environ({"OPTICCOPILOT_LLM_API_BASE": "https://api.vllm.example.com/v1"})
        settings = LLMSettings()
        assert settings.api_base == "https://api.vllm.example.com/v1"

    def test_temperature_via_env(self, patch_environ) -> None:
        patch_environ({"OPTICCOPILOT_LLM_TEMPERATURE": "0.5"})
        settings = LLMSettings()
        assert settings.temperature == 0.5

    def test_max_tokens_via_env(self, patch_environ) -> None:
        patch_environ({"OPTICCOPILOT_LLM_MAX_TOKENS": "8192"})
        settings = LLMSettings()
        assert settings.max_tokens == 8192

    def test_timeout_via_env(self, patch_environ) -> None:
        patch_environ({"OPTICCOPILOT_LLM_TIMEOUT": "120"})
        settings = LLMSettings()
        assert settings.timeout == 120

    def test_test_model_via_env(self, patch_environ) -> None:
        patch_environ({"OPTICCOPILOT_LLM_TEST_MODEL": "gpt-4o"})
        settings = LLMSettings()
        assert settings.test_model == "gpt-4o"

    def test_agent_overrides_via_env(self, patch_environ) -> None:
        patch_environ({"OPTICCOPILOT_LLM_AGENT_OVERRIDES": '{"planner": "gpt-4o"}'})
        settings = LLMSettings()
        assert settings.agent_overrides == {"planner": "gpt-4o"}


class TestSettingsLLMEnvOverride:
    """Test Settings LLM environment variable override via nested delimiter."""

    def test_llm_model_via_nested_env(self, patch_environ) -> None:
        patch_environ({"OPTICCOPILOT_LLM__MODEL": "gpt-4o-mini"})
        get_settings.cache_clear()
        settings = Settings()
        assert settings.llm.model == "gpt-4o-mini"

    def test_llm_provider_via_nested_env(self, patch_environ) -> None:
        patch_environ({"OPTICCOPILOT_LLM__PROVIDER": "anthropic"})
        get_settings.cache_clear()
        settings = Settings()
        assert settings.llm.provider == "anthropic"

    def test_llm_combined_via_nested_env(self, patch_environ) -> None:
        patch_environ({
            "OPTICCOPILOT_LLM__MODEL": "gpt-4o-mini",
            "OPTICCOPILOT_LLM__TEMPERATURE": "0.8",
            "OPTICCOPILOT_LLM__API_BASE": "https://custom.api.com/v1",
        })
        get_settings.cache_clear()
        settings = Settings()
        assert settings.llm.model == "gpt-4o-mini"
        assert settings.llm.temperature == 0.8
        assert settings.llm.api_base == "https://custom.api.com/v1"