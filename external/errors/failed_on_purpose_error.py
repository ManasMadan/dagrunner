"""The error a delivery gets when the fault switches say to fail it."""

from external.errors.base_error import ExternalError


class FailedOnPurpose(ExternalError):
    """A delivery failed because `POST /admin/faults` asked for it; nothing was stored."""

    type = "failed_on_purpose"

    def __init__(self, status: int) -> None:
        """Keep the HTTP status the failure is answered with."""
        super().__init__("failed on purpose by POST /admin/faults")
        self.status = status
