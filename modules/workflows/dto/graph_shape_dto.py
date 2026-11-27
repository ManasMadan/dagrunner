"""The shape of a graph: its nodes and edges, without any node's code."""

import hashlib
import json
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class GraphShape:
    """A graph's nodes, its edges as `(source, target, conditional)`, and its entry nodes.

    Edges keep LangGraph's `__start__` and `__end__` names, so moving where a graph starts or
    ends changes the shape too.
    """

    nodes: tuple[str, ...]
    edges: tuple[tuple[str, str, bool], ...]
    entry_nodes: tuple[str, ...]

    @property
    def graph_hash(self) -> str:
        """Return the SHA-256 of the sorted nodes and edges as canonical JSON."""
        shape = {"nodes": sorted(self.nodes), "edges": sorted(self.edges)}
        text = json.dumps(shape, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode()).hexdigest()
