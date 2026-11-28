"""The concrete unit of work is every module's unit of work."""

from sqlalchemy.orm import Session

from apps.postgres_unit_of_work import PostgresUnitOfWork, make_uow_factory
from core.database.engine import create_engine_for
from modules.dispatch.protocols import DispatchUnitOfWorkFactory
from modules.runs.protocols import RunsUnitOfWorkFactory
from modules.schedules.protocols import SchedulesUnitOfWorkFactory
from modules.workflows.protocols import WorkflowsUnitOfWorkFactory


def test_one_factory_serves_every_module() -> None:
    # The assignments are the check: basedpyright refuses any one that does not fit. An engine
    # does not connect until it is used, so no database is needed.
    engine = create_engine_for("postgresql://user@localhost/none")
    factory = make_uow_factory(engine)
    runs: RunsUnitOfWorkFactory = factory
    workflows: WorkflowsUnitOfWorkFactory = factory
    dispatch: DispatchUnitOfWorkFactory = factory
    schedules: SchedulesUnitOfWorkFactory = factory
    for make in (runs, workflows, dispatch, schedules):
        with make() as uow:
            assert isinstance(uow, PostgresUnitOfWork)
            assert isinstance(uow.session, Session)
            assert uow.session.bind is engine
    engine.dispose()
