"""What a segment hands the graph when it starts."""

from dataclasses import dataclass
from typing import Literal

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class SegmentInput:
    """How a segment starts the graph, and the value that goes with it.

    `fresh` starts from the run's input, `resume` answers a pause with a decision,
    `continue` carries on from the checkpoint with no value, and `paused` does not start the
    graph at all: the segment reports the pause the checkpoint is waiting at.
    """

    kind: Literal["fresh", "resume", "continue", "paused"]
    value: JsonObject | None
