"""The error `report_progress` raises for numbers that describe no real progress."""

from modules.graph.errors.base_error import GraphError


class InvalidProgress(GraphError):
    """`report_progress` was given a total below 1, or a done count outside 0 to total."""

    type = "invalid_progress"
    permanent = True

    def __init__(self, done: int, total: int) -> None:
        """Say which numbers were refused."""
        super().__init__(f"progress {done}/{total} is not between 0 and a total of at least 1")
