from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Claims Triage"
    llm_mode: Literal["gemini", "mock"] = "gemini"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-helium"
    gemini_embedding_model: str = "gemini-embedding-001"
    temperature: float = 0.0
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 3
    llm_retry_base_delay: float = 0.5
    input_cost_per_1m_tokens: float = 0.10
    output_cost_per_1m_tokens: float = 0.40

    policy_docs_dir: Path | None = None
    enable_hybrid_search: bool = True
    embedding_cache_path: Path = Path("data/policy_embeddings.npz")
    database_path: Path = Path("data/triage_audit.db")

    # Claims triage policy specification defaults
    policy_config_version: str = "2026.1"
    fast_track_cap: float = 1500.0
    reporting_limit_days: int = 30
    emergency_ack_minutes: int = 30
    repeat_claim_threshold: int | None = None
    reminder_interval_days: int = 7
    response_deadline_days: int = 14
    after_hours_fallback: str = "on_call_supervisor"

    # Observability
    log_level: str = "INFO"
    log_json: bool = True
    otel_service_name: str = "claims-triage"
    otel_exporter_otlp_endpoint: str | None = None

    # API hardening
    api_key: SecretStr | None = None
    reviewer_api_key: SecretStr | None = None
    rate_limit_requests: int = 60
    rate_limit_window_seconds: int = 60

    # Guardrails
    max_message_length: int = 4000
    max_conversation_id_length: int = 128
    enable_pii_masking: bool = True
    enable_prompt_injection_guard: bool = True

    host: str = "0.0.0.0"
    port: int = 8088


@lru_cache
def get_settings() -> Settings:
    return Settings()
