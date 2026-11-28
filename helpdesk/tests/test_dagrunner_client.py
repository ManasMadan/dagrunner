"""The client against a fake dagrunner that speaks the run API's real shapes."""

import json
from collections.abc import Mapping

import httpx
import pytest
from pydantic import TypeAdapter

from helpdesk import PlatformUnavailable, Proposal, ProposedAction, ToolRequest
from helpdesk.services.dagrunner_client import DagrunnerClient

BODY = TypeAdapter(dict[str, object])
RUN_ID = "019a6b2e-7c1d-7f3a-9b2e-4c5d6e7f8a9b"
ACCEPTED = {
    "run_id": RUN_ID,
    "state": "queued",
    "workflow": "helpdesk",
    "version": 1,
    "tenant_id": "acme",
    "created_at": "2026-11-28T12:00:00Z",
}
PAYLOAD = {
    "kind": "reply",
    "turn": 1,
    "waiting_on": "admin",
    "customer_messages": 1,
    "classification": {"category": "billing"},
    "draft": "Thanks",
    "suggest_close": False,
    "close_reason": None,
    "actions_done": [{"tool": "issue_refund", "label": "refund", "reference": "d-1"}],
    "actions_declined": [],
}
TOOL_PAYLOAD = {
    "kind": "tool",
    "turn": 1,
    "customer_messages": 1,
    "classification": {"category": "billing"},
    "tool": "issue_refund",
    "label": "refund",
    "args": {"reason": "twice"},
}
DETAIL = {
    "run_id": RUN_ID,
    "workflow": "helpdesk",
    "version": 1,
    "tenant_id": "acme",
    "trigger": "api",
    "state": "awaiting_approval",
    "available_actions": ["approve", "cancel", "reject"],
    "input": {"ticket": {"id": "T-1001"}},
    "result": None,
    "error": None,
    "pool": "1c0.5m",
    "segment": 1,
    "worker_id": None,
    "current_nodes": [],
    "step_started_at": None,
    "progress": None,
    "node_attempts": {},
    "retry_at": None,
    "approval_request": {
        "node": "review",
        "payload": PAYLOAD,
        "requested_at": "2026-11-28T12:00:04Z",
    },
    "steps": [],
    "approvals": [],
    "history": [],
    "created_at": "2026-11-28T12:00:00Z",
    "started_at": "2026-11-28T12:00:01Z",
    "finished_at": None,
}
SUMMARY = {k: ACCEPTED[k] for k in ("run_id", "workflow", "version", "tenant_id", "created_at")}


class FakeDagrunner:
    """Answers the three calls the helpdesk makes, and records each request."""

    def __init__(self, status: int = 200, payload: Mapping[str, object] = PAYLOAD) -> None:
        """Answer approvals with `status`, and a run read with a pause asking with `payload`."""
        self.requests: list[httpx.Request] = []
        self.approval_status = status
        request = {"node": "review", "payload": payload, "requested_at": "2026-11-28T12:00:04Z"}
        self.detail = DETAIL | {"approval_request": request}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        """Route one request the way the API does."""
        self.requests.append(request)
        path = request.url.path
        if request.method == "POST" and path == "/runs":
            return httpx.Response(202, json=ACCEPTED)
        if request.method == "GET" and path == f"/runs/{RUN_ID}":
            return httpx.Response(200, json=self.detail)
        if request.method == "POST" and path == f"/runs/{RUN_ID}/approval":
            return httpx.Response(self.approval_status, json=SUMMARY | {"state": "ready"})
        if request.method == "POST" and path == f"/runs/{RUN_ID}/replay":
            return httpx.Response(self.approval_status, json=SUMMARY | {"state": "queued"})
        return httpx.Response(404, json={"type": "not_found"})


def client(fake: FakeDagrunner) -> DagrunnerClient:
    return DagrunnerClient(
        httpx.Client(base_url="http://dagrunner", transport=httpx.MockTransport(fake))
    )


def test_submit_starts_a_helpdesk_run_keyed_on_the_ticket() -> None:
    """The submit names the workflow, the tenant and the ticket, with the ticket ID as key."""
    fake = FakeDagrunner()
    assert client(fake).submit("T-1001", {"id": "T-1001", "subject": "Refund"}) == RUN_ID
    sent = fake.requests[0]
    assert sent.headers["Idempotency-Key"] == "T-1001"
    assert json.loads(sent.content) == {
        "workflow": "helpdesk",
        "tenant_id": "acme",
        "input": {"ticket": {"id": "T-1001", "subject": "Refund"}},
    }


def test_run_reads_the_state_the_reply_pause_and_the_detail() -> None:
    """The snapshot carries the state, the waiting reply pause's payload read as a proposal,
    and the whole detail."""
    run = client(FakeDagrunner()).run(RUN_ID)
    assert run.state == "awaiting_approval"
    assert run.approval_payload == PAYLOAD
    assert run.pause == Proposal(
        turn=1,
        waiting_on="admin",
        customer_messages=1,
        classification={"category": "billing"},
        draft="Thanks",
        suggest_close=False,
        close_reason=None,
    )
    assert run.detail == DETAIL


def test_run_reads_a_tool_pause_by_its_kind() -> None:
    """A payload of kind tool is read as the tool request it asks about."""
    run = client(FakeDagrunner(payload=TOOL_PAYLOAD)).run(RUN_ID)
    assert run.pause == ToolRequest(
        turn=1,
        customer_messages=1,
        classification={"category": "billing"},
        action=ProposedAction("issue_refund", "refund", {"reason": "twice"}),
    )


def test_a_run_not_waiting_has_no_review_payload() -> None:
    """A run with no approval request gives no payload."""
    fake = FakeDagrunner()

    def answer(request: httpx.Request) -> httpx.Response:
        fake.requests.append(request)
        return httpx.Response(200, json=DETAIL | {"state": "running", "approval_request": None})

    http = httpx.Client(base_url="http://dagrunner", transport=httpx.MockTransport(answer))
    assert DagrunnerClient(http).run(RUN_ID).approval_payload is None


def test_approve_sends_the_response() -> None:
    """An approval carries the admin's reply and resolution in `response`."""
    fake = FakeDagrunner()
    client(fake).decide(RUN_ID, "approve", "sam", {"reply": "Done", "resolution": "open"})
    assert BODY.validate_json(fake.requests[0].content) == {
        "decision": "approve",
        "decided_by": "sam",
        "response": {"reply": "Done", "resolution": "open"},
    }


def test_a_comment_is_sent_when_given() -> None:
    """The helpdesk's own resume says why in the approval's comment."""
    fake = FakeDagrunner()
    client(fake).decide(RUN_ID, "approve", "helpdesk", {"type": "x"}, comment="customer replied")
    assert BODY.validate_json(fake.requests[0].content) == {
        "decision": "approve",
        "decided_by": "helpdesk",
        "response": {"type": "x"},
        "comment": "customer replied",
    }


def test_replay_posts_to_the_run() -> None:
    """A retry replays the run; a refusal, even a 409, is PlatformUnavailable."""
    fake = FakeDagrunner()
    client(fake).replay(RUN_ID)
    assert (fake.requests[0].method, fake.requests[0].url.path) == (
        "POST",
        f"/runs/{RUN_ID}/replay",
    )
    with pytest.raises(PlatformUnavailable, match="409"):
        client(FakeDagrunner(status=409)).replay(RUN_ID)


def test_reject_sends_no_response() -> None:
    """A rejection has nothing to hand the node, so it sends no `response`."""
    fake = FakeDagrunner()
    client(fake).decide(RUN_ID, "reject", "sam", None)
    assert BODY.validate_json(fake.requests[0].content) == {
        "decision": "reject",
        "decided_by": "sam",
    }


def test_a_run_already_decided_is_not_an_error() -> None:
    """A 409 on a decision means someone decided first; the page shows how."""
    client(FakeDagrunner(status=409)).decide(RUN_ID, "approve", "sam", None)


def test_an_error_status_is_platform_unavailable() -> None:
    """Any other error status raises PlatformUnavailable, as does an unknown run."""
    with pytest.raises(PlatformUnavailable):
        client(FakeDagrunner(status=500)).decide(RUN_ID, "approve", "sam", None)
    with pytest.raises(PlatformUnavailable, match="404"):
        client(FakeDagrunner()).run("nope")


def test_a_connection_failure_is_platform_unavailable() -> None:
    """dagrunner not listening raises PlatformUnavailable."""

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    http = httpx.Client(base_url="http://dagrunner", transport=httpx.MockTransport(refuse))
    with pytest.raises(PlatformUnavailable, match="refused"):
        DagrunnerClient(http).submit("T-1001", {})
