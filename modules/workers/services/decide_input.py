"""Decide what a segment passes to the graph (spec section 12, child step 3)."""

from core.types import JsonObject
from modules.workers.dto.segment_input_dto import SegmentInput
from modules.workers.errors import PausedWithoutDecision


def decide_input(
    has_checkpoint: bool, paused: bool, resume: JsonObject | None, run_input: JsonObject
) -> SegmentInput:
    """No checkpoint is a fresh run; a pause with a decision resumes; anything else continues.

    A decision left over from an earlier pause is ignored when the graph is not paused now.
    Raises `PausedWithoutDecision` for a pause with no decision.
    """
    if not has_checkpoint:
        return SegmentInput("fresh", run_input)
    if not paused:
        return SegmentInput("continue", None)
    if resume is None:
        raise PausedWithoutDecision
    return SegmentInput("resume", resume)
