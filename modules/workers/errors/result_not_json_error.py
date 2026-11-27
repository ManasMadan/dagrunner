"""The error raised when a finished graph's state cannot be stored as the run's result."""

from modules.workers.errors.base_error import WorkersError


class ResultNotJson(WorkersError):
    """The graph's final state holds a value JSON cannot hold, so it cannot be the result.

    Running the graph again would end in the same state, so it is permanent.
    """

    type = "result_not_json"
    permanent = True

    def __init__(self, detail: str) -> None:
        """Say why the state was refused."""
        super().__init__(f"the graph's final state is not JSON: {detail}")
