"""The `run_steps` table."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.types import RunId
from modules.runs.dto.run_step_dto import RunStep
from modules.runs.enums.step_outcome import StepOutcome
from modules.runs.models.run_step_model import RunStepModel
from modules.runs.repositories.run_codecs import dump_error, load_error


class PostgresRunStepRepository:
    """The record of every node that finished, read and written through one session."""

    def __init__(self, session: Session) -> None:
        """Use `session`, which the unit of work owns."""
        self._session = session

    def append(self, record: RunStep) -> None:
        """Add a record."""
        self._session.add(
            RunStepModel(
                id=record.id,
                run_id=record.run_id,
                node=record.node,
                attempt=record.attempt,
                outcome=record.outcome,
                error=dump_error(record.error),
                pool=record.pool,
                worker_id=record.worker_id,
                started_at=record.started_at,
                finished_at=record.finished_at,
            )
        )
        self._session.flush()

    def for_run(self, run_id: RunId) -> Sequence[RunStep]:
        """Read a run's records in the order they were written."""
        query = select(RunStepModel).where(RunStepModel.run_id == run_id).order_by(RunStepModel.id)
        return [
            RunStep(
                id=row.id,
                run_id=RunId(row.run_id),
                node=row.node,
                attempt=row.attempt,
                outcome=StepOutcome(row.outcome),
                error=load_error(row.error),
                pool=row.pool,
                worker_id=row.worker_id,
                started_at=row.started_at,
                finished_at=row.finished_at,
            )
            for row in self._session.scalars(query)
        ]
