"""The base of the errors the graph module defines."""

from core.errors import BaseError


class GraphError(BaseError):
    """The base of every error the graph module defines, so a caller can catch them as one."""

    type = "graph_error"
