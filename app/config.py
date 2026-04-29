"""Application settings loaded from environment / .env."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    latitude: float
    longitude: float
    timezone: str
    location_name: str = "Home"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
