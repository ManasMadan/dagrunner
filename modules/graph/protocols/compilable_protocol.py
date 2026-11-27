"""The part of an uncompiled `StateGraph` that `shape_of` uses."""

from typing import Protocol

from modules.graph.protocols.compiled_protocol import Compiled


class Compilable(Protocol):
    """The part of an uncompiled `StateGraph` shape_of uses, with LangGraph's loose types pinned."""

    def compile(self) -> Compiled:
        """Compile without a checkpointer."""
        ...
