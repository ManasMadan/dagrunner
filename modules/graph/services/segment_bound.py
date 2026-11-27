"""Bind a segment for the node helpers, and read it back from inside a node."""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

from modules.graph.dto.segment_binding_dto import SegmentBinding
from modules.graph.errors import NotInSegment

# LangGraph copies the caller's context into the threads it runs nodes and tasks on, so a
# binding set around the stream is seen inside every node and task of that segment.
_bound: ContextVar[SegmentBinding | None] = ContextVar("segment_binding", default=None)


@contextmanager
def segment_bound(binding: SegmentBinding) -> Generator[None]:
    """Make `binding` the segment the node helpers see until the block ends."""
    token = _bound.set(binding)
    try:
        yield
    finally:
        _bound.reset(token)


def current_binding() -> SegmentBinding:
    """Return the bound segment, or raise `NotInSegment` when none is bound."""
    binding = _bound.get()
    if binding is None:
        raise NotInSegment
    return binding
