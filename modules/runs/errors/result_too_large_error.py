"""The error recorded when a graph's final state is too large to keep as the run's result."""

from modules.runs.errors.base_error import RunsError


class ResultTooLarge(RunsError):
    """The graph's final state, as JSON, is over the result cap (spec section 6, point 21).

    It is permanent: running the graph again gives the same state. A node that makes a lot of
    data writes it where it belongs and keeps a reference in the state instead.
    """

    type = "result_too_large"
    permanent = True
    size_bytes: int
    max_bytes: int

    def __init__(self, size_bytes: int, max_bytes: int) -> None:
        """Keep both sizes and say them."""
        self.size_bytes = size_bytes
        self.max_bytes = max_bytes
        super().__init__(f"the result is {size_bytes} bytes of JSON, over the cap of {max_bytes}")
