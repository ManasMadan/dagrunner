"""The run routes: submit, list, show, cancel and replay (spec 17)."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Response, status

from core.errors.problem_schema import problem_responses
from core.types import RunId, TenantId
from modules.runs.dto.run_filter_dto import RunFilter
from modules.runs.dto.submit_request_dto import SubmitRequest
from modules.runs.enums.run_state import RunState
from modules.runs.protocols.run_reader_protocol import RunReader
from modules.runs.routers.run_views import (
    DEFAULT_LIMIT,
    Limit,
    page_of,
    run_detail,
    run_id_or_none,
    run_summary,
)
from modules.runs.schemas.run_accepted import RunAccepted
from modules.runs.schemas.run_detail import RunDetail
from modules.runs.schemas.run_page import RunPage
from modules.runs.schemas.run_summary import RunSummary
from modules.runs.schemas.storable_text import ShortName
from modules.runs.schemas.submit_body import SubmitBody
from modules.runs.services.cancel_run_service import CancelRun
from modules.runs.services.replay_run_service import ReplayRun
from modules.runs.services.submit_run_service import SubmitRun

STRING = {"schema": {"type": "string"}}
LOCATION = {"Location": {"description": "Where the run can be read", **STRING}}
REPLAYED = {"Idempotent-Replayed": {"description": "Present, as `true`, on a repeat", **STRING}}
# From the run a submit answers with to every operation on one run, by its ID. A client can
# follow them, and the fuzz test's stateful phase does.
LINKS = {
    operation: {"operationId": operation, "parameters": {"run_id": "$response.body#/run_id"}}
    for operation in ("get_run", "decide_approval", "cancel_run", "replay_run")
}


def runs_router(
    submit: Callable[[], SubmitRun],
    cancel: Callable[[], CancelRun],
    replay: Callable[[], ReplayRun],
    reader: Callable[[], RunReader],
    traceparent: Callable[[], str | None],
) -> APIRouter:
    """Build the run routes. Each argument hands over an operation when a request needs it.

    `traceparent` reads the trace context of the request being served, which the submit route
    stores on the run so the run's segments join the request's trace (spec section 16). The
    app wires telemetry's `current_traceparent` here; this module never imports telemetry.
    """
    router = APIRouter(tags=["runs"])

    @router.post(
        "/runs",
        operation_id="submit_run",
        status_code=status.HTTP_202_ACCEPTED,
        responses={
            200: {
                "model": RunAccepted,
                "description": "A repeat",
                "headers": LOCATION | REPLAYED,
            },
            202: {"headers": LOCATION, "links": LINKS},
            **problem_responses(400, 404, 422),
        },
    )
    def submit_run(
        body: SubmitBody,
        response: Response,
        idempotency_key: Annotated[ShortName | None, Header()] = None,
    ) -> RunAccepted:
        """Start a run. A repeat of an idempotent request answers 200 with the first run."""
        request = SubmitRequest(
            body.workflow,
            body.version,
            TenantId(body.tenant_id),
            body.input,
            idempotency_key,
            traceparent(),
        )
        result = submit().execute(request)
        response.headers["Location"] = f"/runs/{result.run.id}"
        if result.replayed:
            response.status_code = status.HTTP_200_OK
            response.headers["Idempotent-Replayed"] = "true"
        run = result.run
        return RunAccepted(
            run_id=run.id,
            state=run.state,
            workflow=run.workflow_name,
            version=run.workflow_version,
            tenant_id=run.tenant_id,
            created_at=run.created_at,
        )

    @router.get("/runs", operation_id="list_runs", responses=problem_responses(422))
    def list_runs(
        workflow: Annotated[ShortName | None, Query()] = None,
        state: Annotated[RunState | None, Query()] = None,
        tenant_id: Annotated[ShortName | None, Query()] = None,
        limit: Limit = DEFAULT_LIMIT,
        cursor: Annotated[UUID | None, Query()] = None,
    ) -> RunPage:
        """List runs newest first; `cursor` is the last run ID of the page before."""
        tenant = None if tenant_id is None else TenantId(tenant_id)
        found = reader().page(RunFilter(workflow, state, tenant), limit + 1, run_id_or_none(cursor))
        runs, next_cursor = page_of(found, limit)
        return RunPage(items=[run_summary(run) for run in runs], next_cursor=next_cursor)

    @router.get("/runs/{run_id}", operation_id="get_run", responses=problem_responses(404, 422))
    def get_run(run_id: UUID) -> RunDetail:
        """Show a run: its state, what it allows, its steps, approvals and history."""
        return run_detail(reader().detail(RunId(run_id)))

    @router.post(
        "/runs/{run_id}/cancel",
        operation_id="cancel_run",
        status_code=status.HTTP_202_ACCEPTED,
        responses=problem_responses(404, 409, 422),
    )
    def cancel_run(run_id: UUID) -> RunSummary:
        """Cancel a run: at once unless it is running, when its worker is asked to stop it."""
        return run_summary(cancel().execute(RunId(run_id)))

    @router.post(
        "/runs/{run_id}/replay",
        operation_id="replay_run",
        status_code=status.HTTP_202_ACCEPTED,
        responses=problem_responses(404, 409, 422),
    )
    def replay_run(run_id: UUID) -> RunSummary:
        """Resume a failed run at the node that failed."""
        return run_summary(replay().execute(RunId(run_id)))

    return router
