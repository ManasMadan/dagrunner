"""Narrows the result of firing an event on a run the caller holds locked."""

from core.types import RunId
from modules.runs.dto.run_dto import Run
from modules.runs.errors.run_moved_under_lock_error import RunMovedUnderLock


def fired_under_lock(moved: Run | None, run_id: RunId) -> Run:
    """Return the moved run, or raise `RunMovedUnderLock` when no row changed.

    The transitioner returns None when another writer moved the run first. An operation that
    read the run `FOR UPDATE` has shut every other writer out, so for it None is a bug.
    """
    if moved is None:
        raise RunMovedUnderLock(run_id)
    return moved
