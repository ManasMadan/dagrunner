"""What a segment hands the graph when it starts."""

from dataclasses import dataclass
from typing import Literal

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class SegmentInput:
    """How a segment starts the graph, and the value that goes with it.

    `fresh` starts from the run's input, `resume` answers a pause with a decision, and
    `continue` carries on from the checkpoint with no value.
    """

    kind: Literal["fresh", "resume", "continue"]
    value: JsonObject | None
