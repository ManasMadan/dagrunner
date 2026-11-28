"""Submitting a run and reading it back over HTTP."""

import secrets

import pytest
from fastapi.testclient import TestClient

from core.errors import BaseError
from core.errors.problem_schema import Problem
from core.types import JsonObject
from modules.runs import Progress, Resume, RunEvent
from modules.runs.schemas.run_accepted import RunAccepted
from modules.runs.schemas.run_detail import RunDetail
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

LINEAR: JsonObject = {"workflow": "linear", "input": {"ran": []}}
MISSING = "/runs/01900000-0000-7000-8000-000000000000"


def test_submit_answers_202_with_a_location_and_the_run(api: TestClient) -> None:
    """A first submit is accepted at once; the run is where the Location header says."""
    response = api.post("/runs", json=LINEAR)
    run = RunAccepted.model_validate_json(response.text)
    assert response.status_code == 202
    assert response.headers["Location"] == f"/runs/{run.run_id}"
    assert "Idempotent-Replayed" not in response.headers
    assert (run.state, run.workflow, run.version, run.tenant_id) == (
        "queued",
        "linear",
        1,
        "default",
    )
    assert api.get(response.headers["Location"]).status_code == 200


def test_a_named_version_and_tenant_are_kept(api: TestClient) -> None:
    """The version and tenant sent are the ones the run is pinned to."""
    body: JsonObject = {"workflow": "versioned", "version": 1, "tenant_id": "t1", "input": {}}
    run = RunAccepted.model_validate_json(api.post("/runs", json=body).text)
    assert (run.version, run.tenant_id) == (1, "t1")


def test_a_repeat_with_the_same_key_answers_200_and_says_so(api: TestClient) -> None:
    """The same key and body give the first run back, marked as a replay (spec 6, point 24)."""
    headers = {"Idempotency-Key": "k1"}
    first = api.post("/runs", json=LINEAR, headers=headers)
    again = api.post("/runs", json=LINEAR, headers=headers)
    assert (first.status_code, again.status_code) == (202, 200)
    assert again.headers["Idempotent-Replayed"] == "true"
    first_run = RunAccepted.model_validate_json(first.text)
    again_run = RunAccepted.model_validate_json(again.text)
    assert again_run.run_id == first_run.run_id
    assert again.headers["Location"] == first.headers["Location"]


def test_a_key_reused_with_another_body_is_422(api: TestClient) -> None:
    """A key sent again with a different input is a conflict, not a new run."""
    headers = {"Idempotency-Key": "k1"}
    api.post("/runs", json=LINEAR, headers=headers)
    other = api.post("/runs", json={"workflow": "linear", "input": {"x": 1}}, headers=headers)
    problem = Problem.model_validate_json(other.text)
    assert (other.status_code, problem.type) == (422, "idempotency_conflict")


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        ({"workflow": "nope", "input": {}}, "unknown_workflow"),
        ({"workflow": "linear", "version": 9, "input": {}}, "unknown_version"),
    ],
)
def test_an_unknown_workflow_or_version_is_404(
    api: TestClient, body: JsonObject, kind: str
) -> None:
    """Nothing is created for a workflow or version that is not registered."""
    response = api.post("/runs", json=body)
    assert (response.status_code, Problem.model_validate_json(response.text).type) == (404, kind)


def test_an_input_that_breaks_the_input_schema_is_422_and_makes_no_run(api: TestClient) -> None:
    """The `typed` sample declares its input; a run of it must fit, or none is created."""
    response = api.post("/runs", json={"workflow": "typed", "input": {"ran": []}})
    problem = Problem.model_validate_json(response.text)
    assert (response.status_code, problem.type) == (422, "invalid_input")
    assert problem.detail == (
        "the input does not fit workflow 'typed' version 1: input: \"count\" is a required property"
    )
    assert api.get("/runs", params={"workflow": "typed"}).json()["items"] == []
    fits = api.post("/runs", json={"workflow": "typed", "input": {"ran": [], "count": 2}})
    assert fits.status_code == 202


@pytest.mark.parametrize(
    "body",
    [
        {"workflow": "linear", "input": [1, 2]},
        {"workflow": "linear", "input": "text"},
        {"workflow": "linear"},
        {"workflow": "linear", "input": {}, "extra": 1},
        {"workflow": "linear", "input": {"text": "a\u0000b"}},
        {"workflow": "linear", "input": {"deep": [{"text": "\u0000"}]}},
        {"workflow": "linear", "input": {"key\u0000": 1}},
        {"workflow": "lin\u0000ear", "input": {}},
        {"workflow": "", "input": {}},
        {"workflow": "linear", "version": 0, "input": {}},
    ],
)
def test_input_that_is_not_an_object_is_422(api: TestClient, body: JsonObject) -> None:
    """A body that fails validation, or holds text Postgres cannot store, is refused."""
    response = api.post("/runs", json=body)
    problem = Problem.model_validate_json(response.text)
    assert (response.status_code, problem.type) == (422, "invalid_request")
    assert problem.detail.startswith("body")


def long_text() -> str:
    """8,000 random characters: too long for a Postgres index entry, and not compressible."""
    return secrets.token_hex(4000)


def test_a_long_idempotency_key_is_422(api: TestClient) -> None:
    """A key longer than 255 characters is refused before it reaches the unique index."""
    response = api.post("/runs", json=LINEAR, headers={"Idempotency-Key": long_text()})
    assert (response.status_code, Problem.model_validate_json(response.text).type) == (
        422,
        "invalid_request",
    )


@pytest.mark.parametrize("field", ["workflow", "tenant_id"])
def test_a_long_workflow_or_tenant_is_422(api: TestClient, field: str) -> None:
    """Names longer than 255 characters are refused; 255 is still a name."""
    response = api.post("/runs", json=LINEAR | {field: long_text()})
    assert response.status_code == 422
    fits = api.post("/runs", json=LINEAR | {field: "x" * 255})
    assert fits.status_code in {202, 404}


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e400"])
def test_a_number_json_cannot_hold_is_422(api: TestClient, number: str) -> None:
    """NaN and the infinities are not JSON, and Postgres would refuse them in JSONB."""
    text = f'{{"workflow": "linear", "input": {{"x": {number}}}}}'
    response = api.post("/runs", content=text, headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def test_text_that_is_not_utf_8_is_422(api: TestClient) -> None:
    """A lone surrogate, escaped in JSON, is not text Postgres can store."""
    text = '{"workflow": "linear", "input": {"text": "\\ud800"}}'
    response = api.post("/runs", content=text, headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def test_get_run_shows_everything_about_it(api: TestClient, runs: RunStates) -> None:
    """The detail holds the run's state, records, history and what may be done next."""
    run = runs.paused({"draft": "hi"})
    run = runs.fire(
        run,
        RunEvent.APPROVE,
        {"resume": Resume("i-1", {"decision": "approve"}), "approval_request": None},
    )
    run = runs.claimed(runs.fire(run, RunEvent.DISPATCH), "w2")
    run = runs.at_nodes(run, ("c",))
    progress = Progress("c", 1, 4, "chunk 1", run.created_at)
    run = runs.fire(
        run,
        RunEvent.SCHEDULE_RETRY,
        {"progress": progress, "error": BaseError("flaky", node="c"), "node_attempts": {"c": 1}},
    )
    detail = RunDetail.model_validate_json(api.get(f"/runs/{run.id}").text)
    assert (detail.run_id, detail.state, detail.workflow, detail.trigger) == (
        run.id,
        "retry_wait",
        "gated",
        "api",
    )
    assert detail.available_actions == ["cancel"]
    assert detail.error is not None
    assert (detail.error.message, detail.error.node) == ("flaky", "c")
    assert (detail.worker_id, detail.current_nodes) == ("w2", ["c"])
    assert detail.progress is not None
    assert (detail.progress.done, detail.progress.total) == (1, 4)
    assert detail.node_attempts == {"c": 1}
    assert (detail.approval_request, detail.result) == (None, None)
    assert [e.event for e in detail.history] == [
        "admit",
        "dispatch",
        "claim",
        "pause_for_approval",
        "approve",
        "dispatch",
        "claim",
        "schedule_retry",
    ]
    assert (detail.steps, detail.approvals) == ([], [])


def test_get_run_shows_a_pending_request_and_past_approvals(
    api: TestClient, runs: RunStates
) -> None:
    """A paused run shows what it asks; a decided one shows the decision."""
    paused = runs.paused({"draft": "hi"})
    detail = RunDetail.model_validate_json(api.get(f"/runs/{paused.id}").text)
    assert detail.approval_request is not None
    assert detail.approval_request.payload == {"draft": "hi"}
    assert detail.available_actions == ["approve", "cancel", "reject"]
    api.post(f"/runs/{paused.id}/approval", json={"decision": "reject", "decided_by": "ana"})
    detail = RunDetail.model_validate_json(api.get(f"/runs/{paused.id}").text)
    assert [(a.decision, a.decided_by) for a in detail.approvals] == [("reject", "ana")]
    assert detail.finished_at is not None


def test_get_run_lists_the_steps_a_run_has_taken(api: TestClient, runs: RunStates) -> None:
    """Each node that finished is a step with its outcome."""
    run = runs.running()
    runs.record_step(run, "a")
    steps = RunDetail.model_validate_json(api.get(f"/runs/{run.id}").text).steps
    assert [(s.node, s.outcome, s.attempt) for s in steps] == [("a", "succeeded", 1)]


def test_an_unknown_run_is_404(api: TestClient) -> None:
    """A run ID nobody has is a problem document saying so."""
    response = api.get(MISSING)
    assert (response.status_code, Problem.model_validate_json(response.text).type) == (
        404,
        "run_not_found",
    )
