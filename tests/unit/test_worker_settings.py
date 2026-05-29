"""Tests for WorkerSettings."""

from __future__ import annotations

import pytest

from opticcopilot.config.settings import (
    Settings,
    WorkerSettings,
    get_settings,
)


class TestWorkerSettings:
    """Tests for WorkerSettings."""

    def test_defaults(self) -> None:
        """Test default values for WorkerSettings."""
        settings = WorkerSettings()
        assert settings.host == "localhost"
        assert settings.port == 8001
        assert settings.timeout == 120
        assert settings.retry_count == 3
        assert settings.enabled is True

    def test_env_override_host(self) -> None:
        """Test that host can be overridden via environment variable."""
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("OPTICCOPILOT_WORKER_HOST", "192.168.1.100")
            settings = WorkerSettings()
            assert settings.host == "192.168.1.100"

    def test_env_override_port(self) -> None:
        """Test that port can be overridden via environment variable."""
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("OPTICCOPILOT_WORKER_PORT", "8002")
            settings = WorkerSettings()
            assert settings.port == 8002

    def test_env_override_timeout(self) -> None:
        """Test that timeout can be overridden via environment variable."""
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("OPTICCOPILOT_WORKER_TIMEOUT", "60")
            settings = WorkerSettings()
            assert settings.timeout == 60

    def test_env_override_retry_count(self) -> None:
        """Test that retry_count can be overridden via environment variable."""
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("OPTICCOPILOT_WORKER_RETRY_COUNT", "5")
            settings = WorkerSettings()
            assert settings.retry_count == 5

    def test_env_override_enabled(self) -> None:
        """Test that enabled can be set to False via environment variable."""
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("OPTICCOPILOT_WORKER_ENABLED", "false")
            settings = WorkerSettings()
            assert settings.enabled is False


class TestWorkerSettingsThroughSettings:
    """Tests for WorkerSettings accessed through top-level Settings."""

    def test_worker_defaults_through_settings(self) -> None:
        """Test worker defaults are accessible through Settings."""
        settings = Settings()
        assert settings.worker.host == "localhost"
        assert settings.worker.port == 8001
        assert settings.worker.timeout == 120
        assert settings.worker.retry_count == 3
        assert settings.worker.enabled is True

    def test_worker_host_override_through_settings(self) -> None:
        """Test worker host override through Settings."""
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("OPTICCOPILOT_WORKER__HOST", "192.168.1.100")
            settings = Settings()
            assert settings.worker.host == "192.168.1.100"

    def test_worker_port_override_through_settings(self) -> None:
        """Test worker port override through Settings."""
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("OPTICCOPILOT_WORKER__PORT", "8001")
            settings = Settings()
            assert settings.worker.port == 8001

    def test_worker_enabled_false_through_settings(self) -> None:
        """Test OPTICCOPILOT_WORKER__ENABLED=false sets enabled to False."""
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("OPTICCOPILOT_WORKER__ENABLED", "false")
            settings = Settings()
            assert settings.worker.enabled is False

    def test_get_settings_worker(self) -> None:
        """Test worker is accessible via get_settings().worker."""
        settings = get_settings()
        assert settings.worker.host == "localhost"
        assert settings.worker.port == 8001

    def test_get_settings_cached(self) -> None:
        """Test that get_settings returns cached instance."""
        settings1 = get_settings()
        settings2 = get_settings()
        assert settings1 is settings2
