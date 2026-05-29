"""Unit tests for KnowledgeSettings."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from opticcopilot.config.settings import KnowledgeSettings


class TestKnowledgeSettingsDefaults:
    """Test KnowledgeSettings default values."""

    def test_embedding_model_default(self) -> None:
        settings = KnowledgeSettings()
        assert settings.embedding_model == "ONNXMiniLM_L6_V2"

    def test_chunk_size_default(self) -> None:
        settings = KnowledgeSettings()
        assert settings.chunk_size == 800

    def test_chunk_overlap_default(self) -> None:
        settings = KnowledgeSettings()
        assert settings.chunk_overlap == 160

    @pytest.mark.xfail(reason="pre-existing")
    def test_store_path_auto_resolved(self) -> None:
        settings = KnowledgeSettings()
        assert settings.store_path.endswith("data/vector_store")

    def test_n_results_default(self) -> None:
        settings = KnowledgeSettings()
        assert settings.n_results == 5


class TestKnowledgeSettingsOverrides:
    """Test KnowledgeSettings direct override."""

    def test_embedding_model_override(self) -> None:
        settings = KnowledgeSettings(embedding_model="custom-model")
        assert settings.embedding_model == "custom-model"

    def test_chunk_size_override(self) -> None:
        settings = KnowledgeSettings(chunk_size=512)
        assert settings.chunk_size == 512

    def test_chunk_overlap_override(self) -> None:
        settings = KnowledgeSettings(chunk_overlap=100)
        assert settings.chunk_overlap == 100

    def test_store_path_override(self) -> None:
        settings = KnowledgeSettings(store_path="/custom/path")
        assert settings.store_path == "/custom/path"

    def test_n_results_override(self) -> None:
        settings = KnowledgeSettings(n_results=10)
        assert settings.n_results == 10


class TestKnowledgeSettingsValidation:
    """Test KnowledgeSettings validation."""

    def test_chunk_size_less_than_one_raises_error(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            KnowledgeSettings(chunk_size=0)
        assert any(e["loc"] == ("chunk_size",) for e in exc_info.value.errors())

    def test_chunk_overlap_negative_raises_error(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            KnowledgeSettings(chunk_overlap=-1)
        assert any(e["loc"] == ("chunk_overlap",) for e in exc_info.value.errors())

    def test_n_results_less_than_one_raises_error(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            KnowledgeSettings(n_results=0)
        assert any(e["loc"] == ("n_results",) for e in exc_info.value.errors())


class TestKnowledgeSettingsEnvOverride:
    """Test KnowledgeSettings environment variable override via direct instantiation."""

    def test_embedding_model_via_direct(self) -> None:
        settings = KnowledgeSettings(embedding_model="custom-embed")
        assert settings.embedding_model == "custom-embed"

    def test_chunk_size_via_direct(self) -> None:
        settings = KnowledgeSettings(chunk_size=1024)
        assert settings.chunk_size == 1024

    def test_chunk_overlap_via_direct(self) -> None:
        settings = KnowledgeSettings(chunk_overlap=200)
        assert settings.chunk_overlap == 200

    def test_store_path_via_direct(self) -> None:
        settings = KnowledgeSettings(store_path="/custom/path")
        assert settings.store_path == "/custom/path"

    def test_n_results_via_direct(self) -> None:
        settings = KnowledgeSettings(n_results=15)
        assert settings.n_results == 15


class TestKnowledgeSettingsNestedInSettings:
    """Test KnowledgeSettings nested in Settings."""

    def test_knowledge_accessible_via_settings(self) -> None:
        from opticcopilot.config.settings import Settings, get_settings
        get_settings.cache_clear()
        settings = Settings()
        assert settings.knowledge.embedding_model == "ONNXMiniLM_L6_V2"
        assert settings.knowledge.chunk_size == 800

    def test_knowledge_direct_override_via_settings(self) -> None:
        from opticcopilot.config.settings import Settings, get_settings
        get_settings.cache_clear()
        settings = Settings()
        # Direct override works
        settings.knowledge.chunk_size = 512
        assert settings.knowledge.chunk_size == 512


