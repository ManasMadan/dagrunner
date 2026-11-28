"""The `runs` table."""

from collections.abc import Sequence
from datetime import datetime

from psycopg.errors import UniqueViolation
from sqlalchemy import ColumnElement, Select, exists, func, select, true, tuple_
from sqlalchemy import update as sql_update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import QueryableAttribute, Session

from core.database.json_codec import JSON_OBJECT, OPTIONAL_JSON_OBJECT, dump
from core.types import RunId, TenantId
from modules.runs.dto.new_run_dto import NewRun
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_filter_dto import RunFilter
from modules.runs.dto.run_update_dto import RunUpdate
from modules.runs.enums.run_state import (
    FINISHED_STATES,
    IN_PROGRESS_STATES,
    NODE_SLOT_STATES,
    RunState,
)
from modules.runs.enums.trigger import Trigger
from modules.runs.errors.base_error import RunsError
from modules.runs.errors.duplicate_idempotency_key_error import DuplicateIdempotencyKey
from modules.runs.errors.duplicate_schedule_tick_error import DuplicateScheduleTick
from modules.runs.models.run_model import IDEMPOTENCY_INDEX, SCHEDULE_TICK_INDEX, RunModel
from modules.runs.repositories.run_codecs import (
    APPROVAL_REQUEST,
    NODE_ATTEMPTS,
    PROGRESS,
    RESUME,
    dump_error,
    load_error,
)

DUPLICATES: dict[str, type[DuplicateIdempotencyKey | DuplicateScheduleTick]] = {
    IDEMPOTENCY_INDEX: DuplicateIdempotencyKey,
    SCHEDULE_TICK_INDEX: DuplicateScheduleTick,
}


def to_run(row: RunModel) -> Run:
    """Turn a row into the DTO, parsing every JSON column."""
    return Run(
        id=RunId(row.id),
        workflow_name=row.workflow_name,
        workflow_version=row.workflow_version,
        tenant_id=TenantId(row.tenant_id),
        state=RunState(row.state),
        input=JSON_OBJECT.validate_python(row.input),
        result=OPTIONAL_JSON_OBJECT.validate_python(row.result),
        error=load_error(row.error),
        idempotency_key=row.idempotency_key,
        request_hash=row.request_hash,
        trigger=Trigger(row.trigger),
        schedule_name=row.schedule_name,
        schedule_fire_at=row.schedule_fire_at,
        pool=row.pool,
        segment_nodes=tuple(row.segment_nodes),
        segment=row.segment,
        worker_id=row.worker_id,
        heartbeat_at=row.heartbeat_at,
        current_nodes=tuple(row.current_nodes),
        step_started_at=row.step_started_at,
        progress=PROGRESS.validate_python(row.progress),
        node_attempts=NODE_ATTEMPTS.validate_python(row.node_attempts),
        segment_attempts=row.segment_attempts,
        retry_at=row.retry_at,
        approval_request=APPROVAL_REQUEST.validate_python(row.approval_request),
        resume=RESUME.validate_python(row.resume),
        dispatched_at=row.dispatched_at,
        traceparent=row.traceparent,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


def to_values(update: RunUpdate) -> dict[str, object]:
    """Turn an update into column values, encoding the JSON columns and the node lists."""
    values: dict[str, object] = dict(update)
    if "segment_nodes" in update:
        values["segment_nodes"] = list(update["segment_nodes"])
    if "current_nodes" in update:
        values["current_nodes"] = list(update["current_nodes"])
    if "progress" in update:
        values["progress"] = dump(PROGRESS, update["progress"])
    if "node_attempts" in update:
        values["node_attempts"] = dump(NODE_ATTEMPTS, update["node_attempts"])
    if "approval_request" in update:
        values["approval_request"] = dump(APPROVAL_REQUEST, update["approval_request"])
    if "resume" in update:
        values["resume"] = dump(RESUME, update["resume"])
    if "result" in update:
        values["result"] = dump(OPTIONAL_JSON_OBJECT, update["result"])
    if "error" in update:
        values["error"] = dump_error(update["error"])
    return values


def in_states(states: frozenset[RunState]) -> ColumnElement[bool]:
    """Say a run is in one of `states`."""
    return RunModel.state.in_(sorted(states))


def duplicate_of(error: IntegrityError) -> RunsError | None:
    """Name the duplicate one of our unique indexes caught, if that is what `error` is."""
    cause = error.orig
    if isinstance(cause, UniqueViolation):
        duplicate = DUPLICATES.get(cause.diag.constraint_name or "")
        return None if duplicate is None else duplicate()
    return None


class PostgresRunRepository:
    """The `runs` table, read and written through one session."""

    def __init__(self, session: Session) -> None:
        """Use `session`, which the unit of work owns."""
        self._session = session

    def insert(self, new: NewRun, run_id: RunId, now: datetime) -> Run:
        """Create a `queued` run inside a savepoint, so a duplicate keeps the transaction."""
        row = RunModel(
            id=run_id,
            workflow_name=new.workflow_name,
            workflow_version=new.workflow_version,
            tenant_id=new.tenant_id,
            state=RunState.QUEUED,
            input=dump(JSON_OBJECT, new.input),
            idempotency_key=new.idempotency_key,
            request_hash=new.request_hash,
            trigger=new.trigger,
            schedule_name=new.schedule_name,
            schedule_fire_at=new.schedule_fire_at,
            segment_nodes=list(new.segment_nodes),
            segment=0,
            current_nodes=[],
            node_attempts={},
            segment_attempts=0,
            traceparent=new.traceparent,
            created_at=now,
        )
        try:
            with self._session.begin_nested():
                self._session.add(row)
                self._session.flush()
        except IntegrityError as error:
            duplicate = duplicate_of(error)
            if duplicate is None:
                raise
            raise duplicate from error
        return to_run(row)

    def get(self, run_id: RunId, *, for_update: bool = False) -> Run | None:
        """Read one run, locking its row when `for_update` is set."""
        query = select(RunModel).where(RunModel.id == run_id)
        if for_update:
            query = query.with_for_update()
        return self._one(query)

    def find_by_key(self, tenant_id: TenantId, key: str) -> Run | None:
        """Read the tenant's run with this idempotency key."""
        return self._one(
            select(RunModel).where(RunModel.tenant_id == tenant_id, RunModel.idempotency_key == key)
        )

    def list(self, filter: RunFilter, limit: int, cursor: RunId | None) -> Sequence[Run]:
        """List runs newest first. Run IDs are UUIDv7, so the ID orders by creation too."""
        query = select(RunModel).order_by(RunModel.id.desc()).limit(limit)
        if filter.workflow is not None:
            query = query.where(RunModel.workflow_name == filter.workflow)
        if filter.state is not None:
            query = query.where(RunModel.state == filter.state)
        if filter.tenant_id is not None:
            query = query.where(RunModel.tenant_id == filter.tenant_id)
        if cursor is not None:
            query = query.where(RunModel.id < cursor)
        return self._all(query)

    def transition(
        self,
        run_id: RunId,
        from_state: RunState,
        to_state: RunState,
        update: RunUpdate,
        segment: int | None,
    ) -> Run | None:
        """Move a run between states in one guarded update; None when the guard fails."""
        statement = (
            sql_update(RunModel)
            .where(RunModel.id == run_id, RunModel.state == from_state)
            .values(to_values(update) | {"state": to_state})
        )
        if segment is not None:
            statement = statement.where(RunModel.segment == segment)
        row = self._session.scalars(
            statement.returning(RunModel), execution_options={"populate_existing": True}
        ).one_or_none()
        return None if row is None else to_run(row)

    def update_owned(self, run_id: RunId, segment: int, update: RunUpdate) -> bool:
        """Change a run only while it is `running` in `segment`."""
        statement = (
            sql_update(RunModel)
            .where(
                RunModel.id == run_id,
                RunModel.state == RunState.RUNNING,
                RunModel.segment == segment,
            )
            .values(to_values(update))
            .returning(RunModel.id)
        )
        return self._session.scalars(statement).one_or_none() is not None

    def select_queued(
        self, workflow_name: str, limit: int, after: tuple[datetime, RunId] | None = None
    ) -> Sequence[Run]:
        """Lock the workflow's oldest `queued` runs, after `after` when one is given."""
        return self._locked(
            RunModel.created_at,
            limit,
            RunModel.workflow_name == workflow_name,
            RunModel.state == RunState.QUEUED,
            created_after(after),
        )

    def select_ready(
        self, limit: int, after: tuple[datetime, RunId] | None = None
    ) -> Sequence[Run]:
        """Lock the oldest `ready` runs, after `after` when one is given."""
        return self._locked(
            RunModel.created_at, limit, RunModel.state == RunState.READY, created_after(after)
        )

    def select_due_retries(self, now: datetime, limit: int) -> Sequence[Run]:
        """Lock the `retry_wait` runs whose retry time has come."""
        return self._locked(
            RunModel.retry_at,
            limit,
            RunModel.state == RunState.RETRY_WAIT,
            RunModel.retry_at <= now,
        )

    def select_stale(self, heartbeat_before: datetime, limit: int) -> Sequence[Run]:
        """Lock the `running` and `cancelling` runs whose heartbeat is older than the cutoff."""
        return self._locked(
            RunModel.heartbeat_at,
            limit,
            in_states(frozenset({RunState.RUNNING, RunState.CANCELLING})),
            RunModel.heartbeat_at < heartbeat_before,
        )

    def select_dispatched_before(self, pool: str, before: datetime, limit: int) -> Sequence[Run]:
        """Lock the pool's runs dispatched before `before`."""
        return self._locked(
            RunModel.dispatched_at,
            limit,
            RunModel.state == RunState.DISPATCHED,
            RunModel.pool == pool,
            RunModel.dispatched_at < before,
        )

    def count_in_progress(self, workflow_name: str, tenant_id: TenantId | None) -> int:
        """Count the workflow's runs that hold a run slot."""
        return self._count(
            tenant_id, RunModel.workflow_name == workflow_name, in_states(IN_PROGRESS_STATES)
        )

    def count_holding_node(self, workflow_name: str, node: str, tenant_id: TenantId | None) -> int:
        """Count the workflow's runs whose segment starts at `node` and holds its slot."""
        return self._count(
            tenant_id,
            RunModel.workflow_name == workflow_name,
            in_states(NODE_SLOT_STATES),
            RunModel.segment_nodes.contains([node]),
        )

    def workflows_with_queued(self) -> Sequence[str]:
        """Name every workflow that has a `queued` run, sorted."""
        query = (
            select(RunModel.workflow_name)
            .where(RunModel.state == RunState.QUEUED)
            .distinct()
            .order_by(RunModel.workflow_name)
        )
        return self._session.scalars(query).all()

    def has_unfinished_schedule_run(self, workflow_name: str, schedule_name: str) -> bool:
        """Say whether a run from this schedule entry has not finished yet."""
        unfinished = exists().where(
            RunModel.workflow_name == workflow_name,
            RunModel.schedule_name == schedule_name,
            RunModel.state.not_in(sorted(FINISHED_STATES)),
        )
        return self._session.scalars(select(unfinished)).one()

    def _one(self, query: Select[RunModel]) -> Run | None:
        row = self._session.scalars(
            query, execution_options={"populate_existing": True}
        ).one_or_none()
        return None if row is None else to_run(row)

    def _all(self, query: Select[RunModel]) -> Sequence[Run]:
        rows = self._session.scalars(query, execution_options={"populate_existing": True})
        return [to_run(row) for row in rows]

    def _locked(
        self,
        oldest_by: QueryableAttribute[datetime | None],
        limit: int,
        *where: ColumnElement[bool],
    ) -> Sequence[Run]:
        query = (
            select(RunModel)
            .where(*where)
            .order_by(oldest_by, RunModel.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return self._all(query)

    def _count(self, tenant_id: TenantId | None, *where: ColumnElement[bool]) -> int:
        query = select(func.count()).select_from(RunModel).where(*where)
        if tenant_id is not None:
            query = query.where(RunModel.tenant_id == tenant_id)
        return self._session.scalars(query).one()


def created_after(after: tuple[datetime, RunId] | None) -> ColumnElement[bool]:
    """Keep the rows past `after` in (created_at, id) order, the order the selects page in."""
    if after is None:
        return true()
    return tuple_(RunModel.created_at, RunModel.id) > tuple_(*after)
