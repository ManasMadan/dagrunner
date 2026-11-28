"""What a segment passes to the graph: the run's input, a decision, nothing, or no start at all."""

from core.types import JsonObject
from modules.runs import Resume
from modules.workers import SegmentInput, decide_input

INPUT: JsonObject = {"ran": []}
DECISION: JsonObject = {
    "decision": "approve",
    "decided_by": "ann",
    "comment": None,
    "response": None,
}
FOR_G1 = Resume("g1", DECISION)


def test_no_checkpoint_starts_from_the_input() -> None:
    """A run that has never run starts from its input."""
    assert decide_input(False, (), None, INPUT) == SegmentInput("fresh", INPUT)


def test_a_pause_with_its_decision_resumes() -> None:
    """The graph gets the decision, without the pause's ID."""
    assert decide_input(True, ("g1",), FOR_G1, INPUT) == SegmentInput("resume", DECISION)


def test_a_decision_left_over_from_an_earlier_pause_is_ignored() -> None:
    """Not paused now: the graph carries on with nothing."""
    assert decide_input(True, (), FOR_G1, INPUT) == SegmentInput("continue", None)


def test_a_pause_with_no_decision_is_reported_again() -> None:
    """The platform never recorded this pause, so the segment asks for it again."""
    assert decide_input(True, ("g1",), None, INPUT) == SegmentInput("paused", None)


def test_a_decision_for_another_pause_does_not_answer_this_one() -> None:
    """g1's decision left on the run must not resume g2."""
    assert decide_input(True, ("g2",), FOR_G1, INPUT) == SegmentInput("paused", None)
