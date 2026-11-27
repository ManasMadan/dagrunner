"""The error raised when a paused run is started again with no decision to resume it with."""

from modules.workers.errors.base_error import WorkersError


class PausedWithoutDecision(WorkersError):
    """The run's checkpoint is paused at an approval, but the run holds no decision.

    The platform dispatches a paused run only after an approve, so this means the run row and
    the checkpoint disagree. Trying again cannot fix that.
    """

    type = "paused_without_decision"
    permanent = True

    def __init__(self) -> None:
        """Say what is missing."""
        super().__init__("the graph is paused for approval, but the run holds no decision")
