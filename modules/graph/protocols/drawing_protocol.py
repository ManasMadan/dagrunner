"""A compiled graph's drawing, as `shape_of` reads it."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from modules.graph.protocols.edge_protocol import Edge


class Drawing(Protocol):
    """The nodes and edges LangGraph draws for a compiled graph."""

    @property
    def nodes(self) -> Mapping[str, object]:
        """The nodes by name, including the start and end nodes."""
        ...

    @property
    def edges(self) -> Sequence[Edge]:
        """Every edge."""
        ...
