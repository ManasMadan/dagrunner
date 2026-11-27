"""The six acceptance scenarios of spec section 22, against the platform's real processes."""

import pytest

from modules.runs.schemas.dead_letter_page import DeadLetterPage
from modules.runs.schemas.run_accepted import RunAccepted
from modules.runs.schemas.run_detail import RunDetail
from modules.runs.schemas.run_page import RunPage
from tests.e2e.harness import Stack

pytestmark = pytest.mark.e2e

LOW = {"subject": "Invoice question", "description": "I was charged twice this month."}
HIGH = {"subject": "Outage", "description": "The whole site has been down for an hour."}
SEND_FAULT = "ticket_triage.send:after_send@1"


def ticket(tenant: str, fields: dict[str, str]) -> dict[str, object]:
    """A ticket_triage submit body for the tenant."""
    return {"workflow": "ticket_triage", "tenant_id": tenant, "input": {"ticket": fields}}


def events(run: RunDetail) -> list[str]:
    """The names of the events fired on the run, in order."""
    return [entry.event for entry in run.history]


def outcomes(run: RunDetail, node: str) -> list[str]:
    """How each attempt at `node` ended, in order."""
    return [step.outcome for step in run.steps if step.node == node]


def test_1_a_low_severity_ticket_succeeds_in_the_background(stack: Stack, tenant: str) -> None:
    """A submit answers 202 at once; the run then succeeds without the approval node and
    leaves one delivery."""
    stack.start_worker("1c0.5m")
    response = stack.api.post("/runs", json=ticket(tenant, LOW))
    assert response.status_code == 202
    accepted = RunAccepted.model_validate_json(response.content)
    assert accepted.state == "queued"
    run_id = str(accepted.run_id)
    run = stack.wait_for(run_id, "succeeded")
    assert [step.node for step in run.steps] == ["classify", "draft", "send"]
    assert len(stack.deliveries(run_id)) == 1


def test_2_the_same_key_twice_is_one_run(stack: Stack, tenant: str) -> None:
    """A repeat with the same key gets the first run back with 200, and the tenant has one run."""
    body = ticket(tenant, LOW)
    first = stack.api.post("/runs", json=body, headers={"Idempotency-Key": "k-1"})
    second = stack.api.post("/runs", json=body, headers={"Idempotency-Key": "k-1"})
    assert (first.status_code, second.status_code) == (202, 200)
    assert second.headers["Idempotent-Replayed"] == "true"
    run_id = RunAccepted.model_validate_json(first.content).run_id
    assert RunAccepted.model_validate_json(second.content).run_id == run_id
    listed = RunPage.model_validate_json(
        stack.api.get("/runs", params={"tenant_id": tenant}).content
    )
    assert [item.run_id for item in listed.items] == [run_id]
    # No worker runs in this test; cancelling the run keeps it off the next test's worker.
    assert stack.api.post(f"/runs/{run_id}/cancel").status_code == 202
    stack.wait_for(str(run_id), "cancelled")


def test_3_a_killed_worker_is_recovered_without_redoing_classify(stack: Stack, tenant: str) -> None:
    """SIGKILL during draft: after the heartbeat timeout the run retries as worker_lost on a
    new worker and succeeds, and classify's LLM call is not made again."""
    stack.start_worker("1c0.5m", MOCK_LLM_DELAY_S="3")
    run_id = str(stack.submit(ticket(tenant, LOW)).run_id)
    stack.wait_until(run_id, lambda run: run.current_nodes == ["draft"], "draft running")
    stack.kill(stack.worker_holding(run_id))
    stack.start_worker("1c0.5m")
    run = stack.wait_for(run_id, "succeeded", timeout_s=60)
    succeeded = [step.node for step in run.steps if step.outcome == "succeeded"]
    assert succeeded == ["classify", "draft", "send"]
    assert "schedule_retry" in events(run)
    assert run.history[events(run).index("schedule_retry")].detail["error"] == "worker_lost"
    assert len(stack.log_lines("llm_usage", run_id=run_id, node="classify")) == 1


def test_4a_two_503s_and_then_the_send_goes_through(stack: Stack, tenant: str) -> None:
    """The external service fails twice with 503: send retries with backoff and the third
    attempt delivers once."""
    stack.start_worker("1c0.5m")
    stack.set_faults(fail_next=2, status=503)
    run_id = str(stack.submit(ticket(tenant, LOW)).run_id)
    run = stack.wait_for(run_id, "succeeded", timeout_s=60)
    assert outcomes(run, "send") == ["failed", "failed", "succeeded"]
    # Each retry waits its backoff (1 s, then 2 s), scaled by a jitter of at least a half.
    retried = [entry.at for entry in run.history if entry.event == "schedule_retry"]
    due = [entry.at for entry in run.history if entry.event == "retry_due"]
    gaps_s = [(back - out).total_seconds() for out, back in zip(retried, due, strict=True)]
    assert len(gaps_s) == 2
    assert gaps_s[0] >= 0.5
    assert gaps_s[1] >= 1.0
    assert len(stack.deliveries(run_id)) == 1


def test_4b_a_send_that_always_fails_ends_failed_and_a_replay_succeeds(
    stack: Stack, tenant: str
) -> None:
    """A send that always gets 503 fails the run after its five attempts, with the error on
    the run and on the dead-letter list; once the service recovers, a replay delivers."""
    stack.start_worker("1c0.5m")
    stack.set_faults(fail_next=1000, status=503)
    run_id = str(stack.submit(ticket(tenant, LOW)).run_id)
    run = stack.wait_for(run_id, "failed", timeout_s=90)
    assert outcomes(run, "send") == ["failed"] * 5
    assert run.error is not None
    assert (run.error.type, run.error.node) == ("HTTPStatusError", "send")
    assert "503" in run.error.message
    dead = stack.api.get("/dead-letters", params={"tenant_id": tenant})
    items = DeadLetterPage.model_validate_json(dead.content).items
    assert [(str(item.run_id), item.node, item.attempt) for item in items] == [(run_id, "send", 5)]
    assert stack.deliveries(run_id) == []
    stack.reset_faults()
    assert stack.api.post(f"/runs/{run_id}/replay").status_code == 202
    stack.wait_for(run_id, "succeeded")
    assert len(stack.deliveries(run_id)) == 1


def test_5a_approve_after_a_full_restart(stack: Stack, tenant: str) -> None:
    """A high-severity ticket waits for approval across a restart of every process; the
    approval then sends it once."""
    stack.start_worker("1c0.5m")
    run_id = str(stack.submit(ticket(tenant, HIGH)).run_id)
    run = stack.wait_for(run_id, "awaiting_approval")
    assert run.approval_request is not None
    assert run.approval_request.node == "approval"
    stack.restart_all()
    decision = {"decision": "approve", "decided_by": "e2e"}
    assert stack.api.post(f"/runs/{run_id}/approval", json=decision).status_code == 200
    stack.wait_for(run_id, "succeeded")
    assert len(stack.deliveries(run_id)) == 1


def test_5b_reject_after_a_full_restart(stack: Stack, tenant: str) -> None:
    """A reject after a restart ends the run rejected with no delivery, and a second
    decision gets a conflict."""
    stack.start_worker("1c0.5m")
    run_id = str(stack.submit(ticket(tenant, HIGH)).run_id)
    stack.wait_for(run_id, "awaiting_approval")
    stack.restart_all()
    decision = {"decision": "reject", "decided_by": "e2e"}
    assert stack.api.post(f"/runs/{run_id}/approval", json=decision).status_code == 200
    stack.wait_for(run_id, "rejected")
    again = stack.api.post(f"/runs/{run_id}/approval", json=decision | {"decision": "approve"})
    assert again.status_code == 409
    assert stack.deliveries(run_id) == []


def test_6a_a_crash_after_the_send_is_one_delivery_with_dedupe_on(
    stack: Stack, tenant: str
) -> None:
    """The segment dies after the service took the send and before the task's result was
    saved; the retry sends again with the same key and the service dedupes it."""
    stack.start_worker("1c0.5m", FAULTS=SEND_FAULT)
    run_id = str(stack.submit(ticket(tenant, LOW)).run_id)
    run = stack.wait_for(run_id, "succeeded", timeout_s=60)
    assert outcomes(run, "send") == ["failed", "succeeded"]
    assert len(stack.deliveries(run_id)) == 1


def test_6b_the_same_crash_is_two_deliveries_with_dedupe_off(stack: Stack, tenant: str) -> None:
    """The same crash against a receiver that does not dedupe delivers twice: the window no
    bookkeeping on our side can close."""
    stack.start_worker("1c0.5m", FAULTS=SEND_FAULT)
    stack.set_faults(dedupe=False)
    run_id = str(stack.submit(ticket(tenant, LOW)).run_id)
    stack.wait_for(run_id, "succeeded", timeout_s=60)
    assert len(stack.deliveries(run_id)) == 2
