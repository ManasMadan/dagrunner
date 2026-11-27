"""The error `request_approval` raises when a pause is resumed with something but an approval."""

from modules.graph.errors.base_error import GraphError


class InvalidDecision(GraphError):
    """A paused node was resumed with a value that is not an approval decision.

    The platform resumes a pause only on approve and ends the run itself on reject, so this
    means something other than the platform resumed the graph.
    """

    type = "invalid_decision"
    permanent = True

    def __init__(self, detail: str) -> None:
        """Say why the decision was refused."""
        super().__init__(f"a paused node was resumed without an approval: {detail}")
