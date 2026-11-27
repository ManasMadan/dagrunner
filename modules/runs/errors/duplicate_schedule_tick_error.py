"""The error an insert raises when the schedule tick already has its run."""

from modules.runs.errors.base_error import RunsError


class DuplicateScheduleTick(RunsError):
    """This schedule entry already has a run for this fire time. One tick makes one run."""

    type = "duplicate_schedule_tick"

    def __init__(self) -> None:
        """Say what was duplicated."""
        super().__init__("this schedule entry already has a run for this fire time")
