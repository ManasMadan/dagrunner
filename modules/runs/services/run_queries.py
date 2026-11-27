"""The read side of runs: what the API lists and shows, as DTOs."""

import dataclasses
from collections.abc import Sequence

from core.types import RunId
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_filter_dto import RunFilter
from modules.runs.dto.run_with_records_dto import RunWithRecords
from modules.runs.enums.run_state import RunState
from modules.runs.errors.run_not_found_error import RunNotFound
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWorkFactory
from modules.workflows import WorkflowSnapshot


class RunQueries:
    """Reads runs, their records, failed runs and workflows, each in one transaction."""

    def __init__(self, uow_factory: RunsUnitOfWorkFactory) -> None:
        """Keep the transaction source."""
        self._uow_factory = uow_factory

    def detail(self, run_id: RunId) -> RunWithRecords:
        """Read one run with its steps, approvals and history; raises `RunNotFound`."""
        with self._uow_factory() as uow:
            run = uow.runs.get(run_id)
            if run is None:
                raise RunNotFound(run_id)
            return RunWithRecords(
                run,
                uow.steps.for_run(run_id),
                uow.approvals.for_run(run_id),
                uow.history.for_run(run_id),
            )

    def page(self, filter: RunFilter, limit: int, cursor: RunId | None) -> Sequence[Run]:
        """List runs newest first, after `cursor` when one is given."""
        with self._uow_factory() as uow:
            return uow.runs.list(filter, limit, cursor)

    def dead_letters(self, filter: RunFilter, limit: int, cursor: RunId | None) -> Sequence[Run]:
        """List failed runs newest first: the dead-letter list is the `failed` state (spec 9)."""
        return self.page(dataclasses.replace(filter, state=RunState.FAILED), limit, cursor)

    def workflows(self) -> Sequence[WorkflowSnapshot]:
        """Read every registered version of every workflow, by name and then version."""
        with self._uow_factory() as uow:
            return uow.workflows.all()
