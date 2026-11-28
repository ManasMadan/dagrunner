"""A segment that stopped for an approval."""

from dataclasses import dataclass

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class Paused:
    """A node asked for approval and the graph is waiting for a human.

    `interrupt_id` is the ID LangGraph gave this pause, so a decision can name the pause it
    answers.
    """

    node: str
    payload: JsonObject
    interrupt_id: str
