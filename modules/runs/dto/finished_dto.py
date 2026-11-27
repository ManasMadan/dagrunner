"""A segment that reached the graph's end."""

from dataclasses import dataclass

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class Finished:
    """The graph reached its end. `result` is its final state as JSON."""

    result: JsonObject
