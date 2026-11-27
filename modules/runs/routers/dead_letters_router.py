"""The dead-letter route: failed runs, with where and how they failed (spec 17)."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from core.errors import BaseError
from core.errors.problem_schema import problem_responses
from core.types import TenantId
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_filter_dto import RunFilter
from modules.runs.protocols.run_reader_protocol import RunReader
from modules.runs.routers.run_views import DEFAULT_LIMIT, Limit, page_of, run_id_or_none
from modules.runs.schemas.dead_letter import DeadLetter
from modules.runs.schemas.dead_letter_page import DeadLetterPage
from modules.runs.schemas.error_summary import ErrorSummary
from modules.runs.schemas.storable_text import ShortName


def dead_letters_router(reader: Callable[[], RunReader]) -> APIRouter:
    """Build `GET /dead-letters` over the read side."""
    router = APIRouter(tags=["runs"])

    @router.get("/dead-letters", operation_id="list_dead_letters", responses=problem_responses(422))
    def list_dead_letters(
        workflow: Annotated[ShortName | None, Query()] = None,
        tenant_id: Annotated[ShortName | None, Query()] = None,
        limit: Limit = DEFAULT_LIMIT,
        cursor: Annotated[UUID | None, Query()] = None,
    ) -> DeadLetterPage:
        """List failed runs newest first; a replay takes one off the list."""
        tenant = None if tenant_id is None else TenantId(tenant_id)
        found = reader().dead_letters(
            RunFilter(workflow, None, tenant), limit + 1, run_id_or_none(cursor)
        )
        runs, next_cursor = page_of(found, limit)
        return DeadLetterPage(items=[dead_letter(run) for run in runs], next_cursor=next_cursor)

    return router


def dead_letter(run: Run) -> DeadLetter:
    """A failed run, with the node its error names and that node's attempt count."""
    node = None if run.error is None else run.error.node
    return DeadLetter(
        run_id=run.id,
        workflow=run.workflow_name,
        version=run.workflow_version,
        tenant_id=run.tenant_id,
        node=node,
        attempt=None if node is None else run.node_attempts.get(node),
        error=error_summary(run.error),
        finished_at=run.finished_at,
    )


def error_summary(error: BaseError | None) -> ErrorSummary | None:
    """An error without its traceback, which a list has no room for."""
    if error is None:
        return None
    return ErrorSummary(
        type=error.type, message=error.message, permanent=error.permanent, node=error.node
    )
