"""What builds a chat model."""

from typing import Protocol

from langchain_core.language_models import BaseChatModel


class ChatModelFactory(Protocol):
    """Builds the chat model a manager calls; another provider or a fallback list plugs in here."""

    def create(self) -> BaseChatModel:
        """Return a ready chat model."""
        ...
