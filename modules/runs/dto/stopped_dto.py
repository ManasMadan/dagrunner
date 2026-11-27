"""A segment that stopped before nodes it may not run."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Stopped:
    """The graph stopped before nodes that need another pool or their own slot."""

    next_nodes: tuple[str, ...]
