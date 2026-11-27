"""One edge of a graph as LangGraph draws it."""

from typing import Protocol


class Edge(Protocol):
    """One edge of a drawn graph."""

    @property
    def source(self) -> str:
        """The node the edge leaves."""
        ...

    @property
    def target(self) -> str:
        """The node the edge reaches."""
        ...

    @property
    def conditional(self) -> bool:
        """Whether the edge is taken only when a routing function picks it."""
        ...
