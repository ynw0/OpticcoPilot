"""Settings and configuration using pydantic-settings."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_store_path() -> str:
    """Resolve default vector store path relative to project root."""
    return str(Path(__file__).parents[3] / "data" / "vector_store")


class ZemaxSettings(BaseSettings):
    """Zemax OpticStudio connection settings."""

    model_config = SettingsConfigDict(
        env_prefix="OPTICCOPILOT_ZEMAX_",
        env_nested_delimiter="__",
    )

    installation_path: str = Field(
        default="",
        description="Path to Zemax OpticStudio installation directory",
    )
    version: str = Field(
        default="2024 R2",
        description="Zemax OpticStudio version",
    )
    timeout_seconds: int = Field(
        default=30,
        ge=1,
        description="Connection timeout in seconds",
    )
    mode: Literal["standalone", "interactive"] = Field(
        default="standalone",
        description="ZOS-API connection mode",
    )
    extension_name: str = Field(
        default="OptiCopilot",
        description="Application name for Interactive Extension mode connection",
    )
    glasscat_dir: str = Field(
        default="",
        description="Path to Zemax glass catalog directory",
    )
    samples_dir: str = Field(
        default="",
        description="Path to Zemax samples directory",
    )


class KnowledgeSettings(BaseSettings):
    """Knowledge base and RAG settings."""

    model_config = SettingsConfigDict(
        env_prefix="OPTICCOPILOT_KNOWLEDGE_",
        env_nested_delimiter="__",
    )

    embedding_model: str = Field(
        default="ONNXMiniLM_L6_V2",
        description="Embedding model for vector search",
    )
    chunk_size: int = Field(
        default=800,
        ge=1,
        description="Chunk size for document splitting",
    )
    chunk_overlap: int = Field(
        default=160,
        ge=0,
        description="Overlap between chunks",
    )
    store_path: str = Field(
        default="",
        description="Path to vector store directory",
    )
    n_results: int = Field(
        default=5,
        ge=1,
        description="Number of results to return from search",
    )

    @field_validator("store_path", mode="before")
    @classmethod
    def _resolve_store_path(cls, v: str) -> str:
        if v:
            return v
        return _default_store_path()


class AgentSettings(BaseSettings):
    """Agent orchestration settings."""

    model_config = SettingsConfigDict(
        env_prefix="OPTICCOPILOT_AGENTS_",
        env_nested_delimiter="__",
    )

    planner_strategy: str = Field(
        default="sequential",
        description="Planner agent strategy",
    )
    max_retries: int = Field(
        default=3,
        ge=0,
        description="Maximum retry attempts",
    )
    timeout_seconds: int = Field(
        default=60,
        ge=1,
        description="Agent execution timeout",
    )


class LLMSettings(BaseSettings):
    """LLM provider settings with per-agent model override support."""

    model_config = SettingsConfigDict(
        env_prefix="OPTICCOPILOT_LLM_",
        env_nested_delimiter="__",
    )

    provider: str = Field(
        default="openai",
        description="LLM provider (openai, anthropic, etc.)",
    )
    model: str = Field(
        default="gpt-4o",
        description="Default model for LLM calls",
    )
    api_key: str = Field(
        default="",
        description="API key for LLM provider (from env if empty)",
    )
    api_base: str = Field(
        default="",
        description="Base URL for LLM API (e.g., vLLM endpoint)",
    )
    temperature: float = Field(
        default=0.1,
        ge=0.0,
        le=2.0,
        description="Default temperature for LLM calls",
    )
    max_tokens: int = Field(
        default=4096,
        ge=1,
        description="Maximum tokens per response",
    )
    timeout: int = Field(
        default=60,
        ge=1,
        description="Request timeout in seconds",
    )
    test_model: str = Field(
        default="gpt-4o-mini",
        description="Model used for lightweight tests",
    )
    agent_overrides: dict = Field(
        default_factory=dict,
        description="Per-agent model overrides, e.g. {'planner': 'gpt-4o'}",
    )


class MCPServerSettings(BaseSettings):
    """MCP server settings."""

    model_config = SettingsConfigDict(
        env_prefix="OPTICCOPILOT_MCP_",
        env_nested_delimiter="__",
    )

    name: str = Field(
        default="opticcopilot",
        description="MCP server name",
    )
    version: str = Field(
        default="0.1.0",
        description="MCP server version",
    )
    transport: Literal["stdio", "sse"] = Field(
        default="stdio",
        description="MCP transport type",
    )
    log_level: str = Field(
        default="info",
        description="Logging level",
    )


class WebServerSettings(BaseSettings):
    """Web server settings."""

    model_config = SettingsConfigDict(
        env_prefix="OPTICCOPILOT_WEB_",
        env_nested_delimiter="__",
    )

    host: str = Field(
        default="127.0.0.1",
        description="Server host",
    )
    port: int = Field(
        default=8000,
        ge=1,
        le=65535,
        description="Server port",
    )
    reload: bool = Field(
        default=False,
        description="Enable auto-reload",
    )
    static_dir: str = Field(
        default="",
        description="Static files directory",
    )
    outputs_dir: str = Field(
        default="",
        description="Directory for generated reports and uploads",
    )

    @field_validator("static_dir", mode="before")
    @classmethod
    def _resolve_static_dir(cls, v: str) -> str:
        if v:
            return v
        return str(Path(__file__).parents[3] / "src" / "opticcopilot" / "web" / "static")

    @field_validator("outputs_dir", mode="before")
    @classmethod
    def _resolve_outputs_dir(cls, v: str) -> str:
        if v:
            return v
        return str(Path(__file__).parents[3] / "data" / "outputs")


class WorkerSettings(BaseSettings):
    """Settings for remote Worker connection."""

    model_config = SettingsConfigDict(
        env_prefix="OPTICCOPILOT_WORKER_",
        env_nested_delimiter="__",
    )

    host: str = Field(
        default="localhost",
        description="Worker host address",
    )
    port: int = Field(
        default=8001,
        ge=1,
        le=65535,
        description="Worker SSE server port",
    )
    timeout: int = Field(
        default=120,
        ge=1,
        description="Request timeout in seconds",
    )
    retry_count: int = Field(
        default=3,
        ge=0,
        description="Connection retry attempts",
    )
    enabled: bool = Field(
        default=True,
        description="Whether to use remote Worker",
    )


class Settings(BaseSettings):
    """OpticCopilot application settings."""

    model_config = SettingsConfigDict(
        env_prefix="OPTICCOPILOT_",
        env_file=".env",
        env_nested_delimiter="__",
        extra="allow",
    )

    app_name: str = Field(
        default="OpticCopilot",
        description="Application name",
    )
    debug: bool = Field(
        default=False,
        description="Enable debug mode",
    )
    environment: Literal["development", "production", "test"] = Field(
        default="development",
        description="Runtime environment",
    )
    zemax: ZemaxSettings = Field(
        default_factory=ZemaxSettings,
        description="Zemax connection settings",
    )
    knowledge: KnowledgeSettings = Field(
        default_factory=KnowledgeSettings,
        description="Knowledge base settings",
    )
    agents: AgentSettings = Field(
        default_factory=AgentSettings,
        description="Agent settings",
    )
    llm: LLMSettings = Field(
        default_factory=LLMSettings,
        description="LLM provider settings",
    )
    mcp: MCPServerSettings = Field(
        default_factory=MCPServerSettings,
        description="MCP server settings",
    )
    web: WebServerSettings = Field(
        default_factory=WebServerSettings,
        description="Web server settings",
    )
    worker: WorkerSettings = Field(
        default_factory=WorkerSettings,
        description="Remote Worker connection settings",
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    return Settings()
