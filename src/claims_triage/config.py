from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Claims Triage"
    agent_name: str = "claims-triage"
    project_endpoint: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AZURE_AI_PROJECT_ENDPOINT", "PROJECT_ENDPOINT"),
    )
    model_deployment_name: str = "gpt-4.1-mini"
    host: str = "0.0.0.0"
    port: int = 8088
    temperature: float = 0.0


@lru_cache
def get_settings() -> Settings:
    return Settings()

