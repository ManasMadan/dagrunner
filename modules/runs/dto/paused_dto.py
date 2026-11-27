"""A segment that stopped for an approval."""

from dataclasses import dataclass

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class Paused:
    """A node asked for approval and the graph is waiting for a human."""

    node: str
    payload: JsonObject
