"""The part of a compiled graph that `shape_of` uses."""

from typing import Protocol

from modules.graph.protocols.drawing_protocol import Drawing


class Compiled(Protocol):
    """The part of a compiled graph that draws it."""

    def get_graph(self) -> Drawing:
        """Draw the graph."""
        ...
