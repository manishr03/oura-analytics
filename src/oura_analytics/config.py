from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Oura OAuth app credentials
    client_id: str = Field(validation_alias="OURA_API_CLIENT_ID")
    client_secret: SecretStr = Field(validation_alias="OURA_API_CLIENT_SECRET")
    redirect_uri: str = Field(validation_alias="REDIRECT_URI")
    # Space-separated OAuth scopes requested at authorization time.

    database_url: str = Field(validation_alias="DATABASE_URL")
    # Log every SQL statement. Off by default.
    database_echo: bool = Field(default=False, validation_alias="DATABASE_ECHO")

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Load settings on first use, not at import time.

    Alembic, tests and tooling can import this package without a full .env.
    Tests can override values by calling ``get_settings.cache_clear()``.
    """
    return Settings()  # type: ignore
