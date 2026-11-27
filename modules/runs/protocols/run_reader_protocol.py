"""The interface of the read side the API lists and shows runs through."""

from collections.abc import Sequence
from typing import Protocol

from core.types import RunId
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_filter_dto import RunFilter
from modules.runs.dto.run_with_records_dto import RunWithRecords
from modules.workflows import WorkflowSnapshot


class RunReader(Protocol):
    """Reads runs, failed runs and workflows for display; it never changes anything."""

    def detail(self, run_id: RunId) -> RunWithRecords:
        """Read one run with its records; raises `RunNotFound`."""
        ...

    def page(self, filter: RunFilter, limit: int, cursor: RunId | None) -> Sequence[Run]:
        """List runs newest first, after `cursor` when one is given."""
        ...

    def dead_letters(self, filter: RunFilter, limit: int, cursor: RunId | None) -> Sequence[Run]:
        """List failed runs newest first; the filter's own state is ignored."""
        ...

    def workflows(self) -> Sequence[WorkflowSnapshot]:
        """Read every registered version of every workflow, by name and then version."""
        ...
