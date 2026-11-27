"""How Alembic connects. It runs online only, against the URL set on its config."""

from alembic import context

from core.database.base_model import Base, is_ours
from core.database.engine import create_engine_for
from core.database.errors import DatabaseError
from modules.runs.models.approval_model import ApprovalModel
from modules.runs.models.run_model import RunModel
from modules.runs.models.run_step_model import RunStepModel
from modules.runs.models.state_history_model import StateHistoryModel
from modules.workflows.models.schedule_model import ScheduleModel
from modules.workflows.models.workflow_version_model import WorkflowVersionModel

# Each model lives in the module that owns its table, and importing it is what puts the table
# on Base.metadata. Naming them here keeps the imports from looking unused.
MODELS = (
    ApprovalModel,
    RunModel,
    RunStepModel,
    ScheduleModel,
    StateHistoryModel,
    WorkflowVersionModel,
)


def run_migrations() -> None:
    """Migrate the database named by `sqlalchemy.url`, which the caller must set."""
    url = context.config.get_main_option("sqlalchemy.url")
    if url is None:
        raise DatabaseError("set sqlalchemy.url on the Alembic config before running migrations")
    engine = create_engine_for(url)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection, target_metadata=Base.metadata, include_name=is_ours
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
