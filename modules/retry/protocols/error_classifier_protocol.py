"""The interface of an error classifier."""

from typing import Protocol

from core.errors import BaseError


class ErrorClassifier(Protocol):
    """Turns an exception raised by a node into a BaseError."""

    def classify(self, exc: BaseException, node: str | None) -> BaseError:
        """Describe `exc`, raised in `node` (None when it rose outside any node)."""
        ...
