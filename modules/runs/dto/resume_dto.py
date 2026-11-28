"""A human's decision, waiting for the next segment to hand it to the graph."""

from dataclasses import dataclass

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class Resume:
    """The decision for one pause, named by the ID LangGraph gave that pause.

    The decision answers only that pause. A later gate whose pause was never recorded has
    another ID, so it is asked for again rather than resumed with this decision.
    """

    interrupt_id: str
    decision: JsonObject
