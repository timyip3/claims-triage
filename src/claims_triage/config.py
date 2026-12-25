from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Claims Triage"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-helium"
    temperature: float = 0.0
    policy_docs_dir: Path | None = None
    host: str = "0.0.0.0"
    port: int = 8088


@lru_cache
def get_settings() -> Settings:
    return Settings()

