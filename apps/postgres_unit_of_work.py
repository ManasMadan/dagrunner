"""The concrete unit of work: one session with every repository on it."""

from collections.abc import Callable

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from core.database.unit_of_work import SqlUnitOfWork
from modules.dispatch.repositories.lock_repository import PostgresLockRepository
from modules.runs.repositories.approval_repository import PostgresApprovalRepository
from modules.runs.repositories.history_repository import PostgresHistoryRepository
from modules.runs.repositories.run_repository import PostgresRunRepository
from modules.runs.repositories.run_step_repository import PostgresRunStepRepository
from modules.workflows.repositories.schedule_repository import PostgresScheduleRepository
from modules.workflows.repositories.workflow_repository import PostgresWorkflowRepository


class PostgresUnitOfWork(SqlUnitOfWork):
    """A session with all seven repositories on it, so it is every module's unit of work."""

    def __init__(self, session: Session) -> None:
        """Build the repositories on `session`; no connection is taken until one is used."""
        super().__init__(session)
        self.runs = PostgresRunRepository(session)
        self.steps = PostgresRunStepRepository(session)
        self.approvals = PostgresApprovalRepository(session)
        self.schedules = PostgresScheduleRepository(session)
        self.workflows = PostgresWorkflowRepository(session)
        self.history = PostgresHistoryRepository(session)
        self.locks = PostgresLockRepository(session)


def make_uow_factory(engine: Engine) -> Callable[[], PostgresUnitOfWork]:
    """Return a factory of units of work on `engine`."""
    sessions = sessionmaker(engine, expire_on_commit=False)
    return lambda: PostgresUnitOfWork(sessions())
