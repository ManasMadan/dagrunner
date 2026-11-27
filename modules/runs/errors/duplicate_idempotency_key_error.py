"""The error an insert raises when the tenant already used the idempotency key."""

from modules.runs.errors.base_error import RunsError


class DuplicateIdempotencyKey(RunsError):
    """The tenant already has a run with this idempotency key.

    It means a racing submit got there first, so the caller reads that run instead.
    """

    type = "duplicate_idempotency_key"

    def __init__(self) -> None:
        """Say what was duplicated."""
        super().__init__("the tenant already has a run with this idempotency key")
