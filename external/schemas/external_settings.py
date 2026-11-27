"""The simulated external service's own settings."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ExternalSettings(BaseSettings):
    """Where the service keeps its deliveries and where it listens."""

    # Every settings class reads the same `.env`, so each one skips the others' keys.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    external_db_path: Path
    external_host: str = "127.0.0.1"
    external_port: int = Field(default=8001, gt=0, lt=65536)
