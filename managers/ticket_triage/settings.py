"""This manager's composition point: its settings, and the chat model and HTTP client it uses.

Each is built on first use and kept for the life of the process, so importing the graph (as
discovery and registration do) builds nothing and needs no settings.
"""

from functools import cache

import httpx
from langchain_core.language_models import BaseChatModel
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.config import LlmSettings, load_settings
from managers.ticket_triage.mock_llm import triage_responder
from modules.llm.services.build_chat_model import build_chat_model


class TriageSettings(BaseSettings):
    """Where the external service that takes the replies listens."""

    # Every settings class reads the same `.env`, so each one skips the others' keys.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    external_url: str = "http://127.0.0.1:8001"


@cache
def chat_model() -> BaseChatModel:
    """Build the chat model from the platform's LLM settings, with the triage mock rules."""
    settings = load_settings(LlmSettings)
    return build_chat_model(
        settings.llm_mode, settings.llm_model, triage_responder, settings.mock_llm_delay_s
    )


@cache
def http_client() -> httpx.Client:
    """Build the client that posts to the external service."""
    return httpx.Client(base_url=load_settings(TriageSettings).external_url)
