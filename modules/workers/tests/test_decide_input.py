"""What a segment passes to the graph: the run's input, a decision, or nothing."""

import pytest

from core.types import JsonObject
from modules.workers import PausedWithoutDecision, SegmentInput, decide_input

INPUT: JsonObject = {"ran": []}
DECISION: JsonObject = {"decision": "approve", "decided_by": "ann", "comment": None}


def test_decide_input() -> None:
    """Fresh without a checkpoint, resume only at a pause with a decision, else continue."""
    assert decide_input(False, False, None, INPUT) == SegmentInput("fresh", INPUT)
    assert decide_input(True, True, DECISION, INPUT) == SegmentInput("resume", DECISION)
    # an old decision is ignored
    assert decide_input(True, False, DECISION, INPUT) == SegmentInput("continue", None)
    with pytest.raises(PausedWithoutDecision):
        decide_input(True, True, None, INPUT)
