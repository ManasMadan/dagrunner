"""The error raised when a child's report file cannot be read back."""

from modules.workers.errors.base_error import WorkersError


class MalformedReport(WorkersError):
    """A child process left a report file that does not parse as a segment report."""

    type = "malformed_report"

    def __init__(self, path: str, detail: str) -> None:
        """Say which file was refused and why."""
        super().__init__(f"the segment report {path} does not parse: {detail}")
