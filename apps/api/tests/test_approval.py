"""Deciding an approval over HTTP."""

import pytest
from fastapi.testclient import TestClient

from core.errors.problem_schema import Problem
from core.types import JsonObject
from modules.runs.schemas.run_detail import RunDetail
from modules.runs.schemas.run_summary import RunSummary
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

APPROVE: JsonObject = {"decision": "approve", "decided_by": "ana", "comment": "looks right"}
REJECT: JsonObject = {"decision": "reject", "decided_by": "bo"}


def test_an_approve_answers_with_the_run_ready_to_go_on(api: TestClient, runs: RunStates) -> None:
    """The decision is recorded and the run leaves the gate."""
    run = runs.paused()
    response = api.post(f"/runs/{run.id}/approval", json=APPROVE)
    summary = RunSummary.model_validate_json(response.text)
    assert (response.status_code, summary.run_id, summary.state) == (200, run.id, "ready")


def test_an_approve_keeps_its_response_in_the_run_detail(api: TestClient, runs: RunStates) -> None:
    """The response sent with an approve is stored and shown under `approvals`."""
    run = runs.paused()
    body: JsonObject = {**APPROVE, "response": {"reply": "edited", "resolution": "open"}}
    assert api.post(f"/runs/{run.id}/approval", json=body).status_code == 200
    detail = RunDetail.model_validate_json(api.get(f"/runs/{run.id}").text)
    assert [a.response for a in detail.approvals] == [{"reply": "edited", "resolution": "open"}]


def test_a_reject_ends_the_run(api: TestClient, runs: RunStates) -> None:
    """A reject is final."""
    run = runs.paused()
    summary = RunSummary.model_validate_json(api.post(f"/runs/{run.id}/approval", json=REJECT).text)
    assert summary.state == "rejected"
    assert summary.finished_at is not None


def test_a_second_decision_is_409_with_the_state_and_what_is_allowed(
    api: TestClient, runs: RunStates
) -> None:
    """The second caller learns where the run is now and what it may do there.

    The approve dispatches the run after its commit, so by the second call it is `dispatched`.
    """
    run_id = runs.paused().id
    api.post(f"/runs/{run_id}/approval", json=APPROVE)
    response = api.post(f"/runs/{run_id}/approval", json=REJECT)
    problem = Problem.model_validate_json(response.text)
    assert response.headers["content-type"] == "application/problem+json"
    assert (problem.status, problem.type, problem.state) == (
        409,
        "invalid_transition",
        "dispatched",
    )
    assert problem.allowed_actions == ["cancel"]
    assert problem.detail == "the run is dispatched; the actions allowed there are: cancel"


@pytest.mark.parametrize(
    "body",
    [
        {"decision": "maybe", "decided_by": "ana"},
        {"decision": "approve"},
        {"decision": "approve", "decided_by": ""},
        {"decision": "approve", "decided_by": "a\u0000"},
        {"decision": "approve", "decided_by": "ana", "comment": "\u0000"},
        {"decision": "approve", "decided_by": "ana", "response": {"reply": "\u0000"}},
        {"decision": "approve", "decided_by": "ana", "response": ["not", "an", "object"]},
    ],
)
def test_a_decision_that_does_not_validate_is_422(
    api: TestClient, runs: RunStates, body: JsonObject
) -> None:
    """Only approve or reject, by someone named, in text that can be stored, is a decision."""
    response = api.post(f"/runs/{runs.paused().id}/approval", json=body)
    assert response.status_code == 422


def test_a_decision_on_an_unknown_run_is_404(api: TestClient) -> None:
    """There is nothing to decide on a run nobody has."""
    response = api.post("/runs/01900000-0000-7000-8000-000000000000/approval", json=APPROVE)
    assert response.status_code == 404
