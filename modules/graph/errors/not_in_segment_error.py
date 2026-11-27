"""The error a node helper raises when it is called outside a node of a running segment."""

from modules.graph.errors.base_error import GraphError


class NotInSegment(GraphError):
    """A node helper was called with no segment bound, or outside a LangGraph node."""

    type = "not_in_segment"
    permanent = True

    def __init__(
        self, message: str = "node helpers work only inside a node of a running segment"
    ) -> None:
        """Keep the message, which by default says where the helpers work."""
        super().__init__(message)
