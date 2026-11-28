"""The approval route: a human's decision on a paused run (spec 17)."""

from collections.abc import Callable
from uuid import UUID

from fastapi import APIRouter

from core.errors.problem_schema import problem_responses
from core.types import RunId
from modules.runs.routers.run_views import run_summary
from modules.runs.schemas.approval_body import ApprovalBody
from modules.runs.schemas.run_summary import RunSummary
from modules.runs.services.decide_approval_service import DecideApproval


def approvals_router(decide: Callable[[], DecideApproval]) -> APIRouter:
    """Build `POST /runs/{run_id}/approval` over the decision operation."""
    router = APIRouter(tags=["runs"])

    @router.post(
        "/runs/{run_id}/approval",
        operation_id="decide_approval",
        responses=problem_responses(400, 404, 409, 422),
    )
    def decide_approval(run_id: UUID, body: ApprovalBody) -> RunSummary:
        """Approve or reject a run waiting for approval; a second decision is a 409."""
        run = decide().execute(
            RunId(run_id), body.decision, body.decided_by, body.comment, body.response
        )
        return run_summary(run)

    return router
