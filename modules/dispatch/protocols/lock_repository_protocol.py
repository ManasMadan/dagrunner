"""The interface of the advisory locks."""

from collections.abc import Sequence
from typing import Protocol


class LockRepository(Protocol):
    """Advisory locks that last until the transaction ends."""

    def acquire(self, keys: Sequence[str]) -> None:
        """Take a lock per key, in sorted order so two writers can never deadlock."""
        ...
