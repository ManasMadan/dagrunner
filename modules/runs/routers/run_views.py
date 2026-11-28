"""How the run routes turn DTOs into response schemas, and the paging they share."""

from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import Query

from core.errors import BaseError
from core.types import RunId
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_with_records_dto import RunWithRecords
from modules.runs.schemas.approval_request_view import ApprovalRequestView
from modules.runs.schemas.approval_view import ApprovalView
from modules.runs.schemas.error_view import ErrorView
from modules.runs.schemas.history_entry import HistoryEntry
from modules.runs.schemas.progress_view import ProgressView
from modules.runs.schemas.run_detail import RunDetail
from modules.runs.schemas.run_summary import RunSummary
from modules.runs.schemas.step_view import StepView
from modules.runs.services.available_actions import available_actions

DEFAULT_LIMIT = 50
MAX_LIMIT = 200

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]


def run_id_or_none(cursor: UUID | None) -> RunId | None:
    """A cursor is the last run ID of the page before."""
    return None if cursor is None else RunId(cursor)


def page_of(runs: Sequence[Run], limit: int) -> tuple[Sequence[Run], UUID | None]:
    """Cut a read of `limit + 1` runs to one page, with a cursor only if more come after it."""
    page = runs[:limit]
    return page, (page[-1].id if len(runs) > limit else None)


def error_view(error: BaseError | None) -> ErrorView | None:
    """Show a stored error by its five fields."""
    if error is None:
        return None
    return ErrorView(
        type=error.type,
        message=error.message,
        permanent=error.permanent,
        node=error.node,
        traceback=error.traceback,
    )


def run_summary(run: Run) -> RunSummary:
    """A run without its records."""
    return RunSummary(
        run_id=run.id,
        workflow=run.workflow_name,
        version=run.workflow_version,
        tenant_id=run.tenant_id,
        state=run.state,
        created_at=run.created_at,
        finished_at=run.finished_at,
    )


def run_detail(found: RunWithRecords) -> RunDetail:
    """A run with every record kept about it."""
    run = found.run
    progress = run.progress
    request = run.approval_request
    return RunDetail(
        run_id=run.id,
        workflow=run.workflow_name,
        version=run.workflow_version,
        tenant_id=run.tenant_id,
        trigger=run.trigger,
        state=run.state,
        available_actions=available_actions(run.state),
        input=run.input,
        result=run.result,
        error=error_view(run.error),
        pool=run.pool,
        segment=run.segment,
        worker_id=run.worker_id,
        current_nodes=list(run.current_nodes),
        step_started_at=run.step_started_at,
        progress=None
        if progress is None
        else ProgressView(
            node=progress.node,
            done=progress.done,
            total=progress.total,
            note=progress.note,
            at=progress.at,
        ),
        node_attempts=dict(run.node_attempts),
        retry_at=run.retry_at,
        approval_request=None
        if request is None
        else ApprovalRequestView(
            node=request.node, payload=request.payload, requested_at=request.requested_at
        ),
        steps=[
            StepView(
                node=step.node,
                attempt=step.attempt,
                outcome=step.outcome,
                error=error_view(step.error),
                pool=step.pool,
                worker_id=step.worker_id,
                started_at=step.started_at,
                finished_at=step.finished_at,
            )
            for step in found.steps
        ],
        approvals=[
            ApprovalView(
                node=record.node,
                payload=record.payload,
                decision=record.decision,
                decided_by=record.decided_by,
                comment=record.comment,
                response=record.response,
                requested_at=record.requested_at,
                decided_at=record.decided_at,
            )
            for record in found.approvals
        ],
        history=[
            HistoryEntry(
                event=change.event,
                from_state=change.from_state,
                to_state=change.to_state,
                at=change.at,
                detail=change.detail,
            )
            for change in found.history
        ],
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )
