"""This manager's composition point: its settings, and the chat model and HTTP clients it uses.

Each is built on first use and kept for the life of the process, so importing the graph (as
discovery and registration do) builds nothing and needs no settings.
"""

from functools import cache

import httpx
from langchain_core.language_models import BaseChatModel
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.config import LlmSettings, load_settings
from managers.helpdesk.mock_llm import helpdesk_responder
from modules.llm.services.build_chat_model import build_chat_model


class HelpdeskSettings(BaseSettings):
    """Where the helpdesk that takes the messages and the external service that carries out the
    actions listen, and how long to wait for each."""

    # Every settings class reads the same `.env`, so each one skips the others' keys.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    helpdesk_url: str = "http://127.0.0.1:8002"
    # Each step of a call gets this long, so a helpdesk that stops answering fails the delivery
    # with a timeout, which retries, well before the node's own timeout stops the segment.
    helpdesk_timeout_s: float = Field(default=10.0, gt=0)
    # The same names and defaults as ticket_triage's, so one setting points both at the service.
    external_url: str = "http://127.0.0.1:8001"
    external_timeout_s: float = Field(default=10.0, gt=0)


@cache
def chat_model() -> BaseChatModel:
    """Build the chat model from the platform's LLM settings, with the helpdesk mock rules."""
    settings = load_settings(LlmSettings)
    return build_chat_model(
        settings.llm_mode, settings.llm_model, helpdesk_responder, settings.mock_llm_delay_s
    )


@cache
def http_client() -> httpx.Client:
    """Build the client that posts to the helpdesk."""
    settings = load_settings(HelpdeskSettings)
    return httpx.Client(base_url=settings.helpdesk_url, timeout=settings.helpdesk_timeout_s)


@cache
def external_client() -> httpx.Client:
    """Build the client that carries out approved actions at the external service."""
    settings = load_settings(HelpdeskSettings)
    return httpx.Client(base_url=settings.external_url, timeout=settings.external_timeout_s)
