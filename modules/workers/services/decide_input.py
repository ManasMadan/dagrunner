"""Decide what a segment passes to the graph (spec section 12, child step 3)."""

from core.types import JsonObject
from modules.runs import Resume
from modules.workers.dto.segment_input_dto import SegmentInput


def decide_input(
    has_checkpoint: bool, pauses: tuple[str, ...], resume: Resume | None, run_input: JsonObject
) -> SegmentInput:
    """No checkpoint is a fresh run; a pause with its decision resumes; a pause without asks again.

    `pauses` are the IDs of the pauses the checkpoint is waiting at. A decision resumes only
    the pause it was given for. A pause with no decision for it is one the platform never
    recorded, because the worker died between LangGraph saving it and the report: the
    segment reports it again rather than failing the run. A decision left over from an
    earlier pause is ignored when the graph is not paused now.
    """
    if not has_checkpoint:
        return SegmentInput("fresh", run_input)
    if not pauses:
        return SegmentInput("continue", None)
    if resume is None or resume.interrupt_id not in pauses:
        return SegmentInput("paused", None)
    return SegmentInput("resume", resume.decision)
