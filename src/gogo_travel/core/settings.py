"""Application settings loaded from environment variables (prefix GOGO_)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GOGO_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- app ----
    app_name: str = "yichun-agent"
    environment: str = "dev"
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = 8605

    # ---- persistence / cache ----
    database_url: str = "sqlite+aiosqlite:///./data/gogo.db"
    redis_url: str = "redis://localhost:6379/0"
    cache_backend: str = "memory"  # memory | redis
    seed_on_startup: bool = True
    metrics_enabled: bool = True
    db_echo: bool = False

    # ---- LLM ----
    dashscope_api_key: str = ""
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_model: str = "qwen-plus"
    llm_fast_model: str = "qwen-turbo"
    embedding_model: str = "text-embedding-v4"
    embedding_dim: int = 768
    embedding_batch_size: int = 10
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2

    # ---- security ----
    jwt_secret: str = "dev-secret-change-me"
    jwt_expire_minutes: int = 60 * 24 * 30
    encryption_key: str = "dev-encryption-key-change-me"
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:8605"]

    # ---- rate limiting / login protection ----
    rate_limit_enabled: bool = True
    rate_limit_requests: int = 300
    rate_limit_window_seconds: int = 60
    rate_limit_strict_requests: int = 30
    rate_limit_strict_paths: list[str] = ["/api/chat", "/api/auth/login"]
    rate_limit_trust_proxy: bool = False
    login_max_failures: int = 5
    login_lockout_seconds: int = 300

    # ---- agent runtime ----
    agent_max_iterations: int = 6
    direct_dispatch_enabled: bool = False
    tool_cb_enabled: bool = False
    tool_cb_failure_threshold: int = 3
    tool_cb_cooldown_seconds: int = 60
    tool_cb_max_cooldown_seconds: int = 600
    tool_cb_monitored: list[str] = ["query_weather", "query_destination_news"]

    # ---- resources ----
    prompts_dir: str = "resources/prompts"
    skills_dir: str = "resources/skills"
    dataset_dir: str = "resources/dataset"
    data_dir: str = "data"

    # ---- optional integrations ----
    storage_backend: str = "local"  # local | minio
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_bucket: str = "yichun-agent"
    minio_secure: bool = False
    weather_mcp_endpoint: str = ""
    weather_mcp_enabled_tools: list[str] = [
        "city_weather_now",
        "city_weather_15d",
        "city_weather_alert",
        "city_air_quality",
        "city_weather_24h",
        "city_weather_40d",
    ]
    orizn_mcp_enabled: bool = False
    longterm_memory_enabled: bool = True
    longterm_memory_prompt_limit: int = 8
    longterm_memory_endpoint: str = ""

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"prod", "production"}

    def resolve_path(self, value: str) -> Path:
        """Resolve a resource path relative to the working directory."""
        return Path(value).expanduser()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
