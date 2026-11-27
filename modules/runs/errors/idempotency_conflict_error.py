"""The error raised when an idempotency key comes back with a different request."""

from modules.runs.errors.base_error import RunsError


class IdempotencyConflict(RunsError):
    """The tenant used this idempotency key before, for a different request.

    A repeat must send the same workflow, version and input; anything else is a new request
    and needs a new key.
    """

    type = "idempotency_conflict"
    key: str

    def __init__(self, key: str) -> None:
        """Keep the key and say what was wrong."""
        self.key = key
        super().__init__(f"idempotency key {key!r} was already used for a different request")
