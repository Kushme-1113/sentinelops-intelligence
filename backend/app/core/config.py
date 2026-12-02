from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = Field(default="development")
    log_level: str = Field(default="INFO")
    secret_key: str = Field(default="dev-only-change-in-production-sentinelops-secret")
    database_url: str = Field(
        default="postgresql://sentinel:sentinel_dev_password@localhost:5432/sentinelops"
    )
    demo_service_url: str = Field(default="http://localhost:8010")
    llm_provider: str = Field(default="local")
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-4-hydrogen")


@lru_cache
def get_settings() -> Settings:
    return Settings()
