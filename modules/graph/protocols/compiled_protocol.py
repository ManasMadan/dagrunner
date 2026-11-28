"""The part of a compiled graph that `shape_of` uses."""

from collections.abc import Mapping
from typing import Protocol

from modules.graph.protocols.drawing_protocol import Drawing


class Compiled(Protocol):
    """The part of a compiled graph that draws it and describes its input."""

    def get_graph(self) -> Drawing:
        """Draw the graph."""
        ...

    def get_input_jsonschema(self) -> Mapping[str, object]:
        """Return the JSON Schema of the graph's input."""
        ...
