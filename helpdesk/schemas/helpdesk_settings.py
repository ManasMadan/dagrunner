"""The helpdesk's own settings."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class HelpdeskSettings(BaseSettings):
    """Where the helpdesk keeps its tickets, where it listens and where dagrunner's API is."""

    # Every settings class reads the same `.env`, so each one skips the others' keys.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    helpdesk_db_path: Path
    helpdesk_host: str = "127.0.0.1"
    helpdesk_port: int = Field(default=8002, gt=0, lt=65536)
    dagrunner_api_url: str = "http://127.0.0.1:8000"
