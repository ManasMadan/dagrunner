"""Fixtures for the helpdesk's tests: a store over a fresh file, a fake dagrunner and a clock."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from core.types import JsonObject, JsonValue
from helpdesk import PlatformUnavailable, RunSnapshot
from helpdesk.helpdesk_module import create_app, open_store
from helpdesk.repositories.ticket_repository import TicketRepository
from helpdesk.schemas.pause_answer import PauseAnswer

AT = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


class FixedClock:
    """A clock that always says the same time."""

    def now(self) -> datetime:
        """Return the fixed time."""
        return AT


@dataclass
class FakePlatform:
    """dagrunner as the helpdesk sees it, in memory: each submitted run sits in the state a test
    puts it in, and every decision and replay is recorded."""

    states: dict[str, str] = field(default_factory=dict[str, str])
    payloads: dict[str, JsonObject] = field(default_factory=dict[str, JsonObject])
    submitted: list[tuple[str, JsonObject]] = field(default_factory=list[tuple[str, JsonObject]])
    decisions: list[tuple[str, str, str, JsonObject | None]] = field(
        default_factory=list[tuple[str, str, str, JsonObject | None]]
    )
    comments: list[str | None] = field(default_factory=list[str | None])
    replays: list[str] = field(default_factory=list[str])
    down: bool = False
    refuse: bool = False

    def submit(self, ticket_id: str, ticket: JsonObject) -> str:
        """Record the submit and start a queued run named after the ticket."""
        self._check()
        self.submitted.append((ticket_id, ticket))
        run_id = f"run-{ticket_id}"
        self.states.setdefault(run_id, "queued")
        return run_id

    def run(self, run_id: str) -> RunSnapshot:
        """The run in the state the test set, with a small detail like the API's."""
        self._check()
        state = self.states[run_id]
        payload = self.payloads.get(run_id) if state == "awaiting_approval" else None
        detail: JsonObject = {
            "run_id": run_id,
            "workflow": "helpdesk",
            "version": 1,
            "state": state,
            "pool": "1c0.5m",
            "segment": 1,
            "worker_id": None,
            "current_nodes": ["classify"] if state == "running" else [],
            "steps": [
                {
                    "node": "classify",
                    "attempt": 1,
                    "outcome": "succeeded",
                    "error": None if state != "failed" else {"message": "boom"},
                }
            ],
            "approvals": [
                {
                    "node": "review",
                    "payload": self.payloads.get(run_id, {}),
                    "decision": d,
                    "decided_by": by,
                    "response": response,
                }
                for decided, d, by, response in self.decisions
                if decided == run_id
            ],
            "history": [
                {
                    "event": "admit",
                    "from_state": "queued",
                    "to_state": "ready",
                    "at": "2026-11-28T12:00:00.000000Z",
                    "detail": {},
                },
                {
                    "event": "claim",
                    "from_state": "ready",
                    "to_state": "running",
                    "at": "2026-11-28T12:00:01.000000Z",
                    "detail": {"worker_id": "w1"},
                },
            ],
            "result": None,
        }
        pause = None if payload is None else PauseAnswer.model_validate(payload).dto()
        return RunSnapshot(state, payload, detail, pause)

    def decide(
        self,
        run_id: str,
        decision: Literal["approve", "reject"],
        decided_by: str,
        response: JsonObject | None,
        comment: str | None = None,
    ) -> None:
        """Record the decision and move the run on, as the platform would; with `refuse` set
        the platform reads runs but refuses every decision."""
        self._check()
        if self.refuse:
            raise PlatformUnavailable("dagrunner refused the approval: 422")
        self.decisions.append((run_id, decision, decided_by, response))
        self.comments.append(comment)
        self.states[run_id] = "ready" if decision == "approve" else "rejected"

    def replay(self, run_id: str) -> None:
        """Record the replay and queue the run again."""
        self._check()
        self.replays.append(run_id)
        self.states[run_id] = "queued"

    def _check(self) -> None:
        """Fail every call while the platform is down."""
        if self.down:
            raise PlatformUnavailable("connection refused")


@pytest.fixture
def store(tmp_path: Path) -> Iterator[TicketRepository]:
    """A store over a fresh file, closed afterwards."""
    opened = open_store(tmp_path / "helpdesk.sqlite3")
    yield opened
    opened.close()


@pytest.fixture
def platform() -> FakePlatform:
    return FakePlatform()


@pytest.fixture
def http(store: TicketRepository, platform: FakePlatform) -> TestClient:
    """A browser on the app, not signed in yet; redirects are not followed."""
    return TestClient(create_app(store, platform, FixedClock()), follow_redirects=False)


JSON_OBJECT = TypeAdapter(dict[str, object])
DRAFT = "We issued a refund for the duplicate charge."


def proposal(**fields: JsonValue) -> JsonObject:
    """A reply pause's payload as the workflow asks with; `fields` replace the defaults."""
    defaults: JsonObject = {
        "kind": "reply",
        "turn": 1,
        "waiting_on": "admin",
        "customer_messages": 1,
        "classification": {"category": "billing", "severity": "high"},
        "draft": DRAFT,
        "suggest_close": False,
        "close_reason": None,
        "actions_done": [],
        "actions_declined": [],
    }
    return defaults | fields


def tool_request(**fields: JsonValue) -> JsonObject:
    """A tool pause's payload as the guarded tool asks with; `fields` replace the defaults."""
    defaults: JsonObject = {
        "kind": "tool",
        "turn": 1,
        "customer_messages": 1,
        "classification": {"category": "billing", "severity": "high"},
        "tool": "issue_refund",
        "label": "refund",
        "args": {"reason": "charged twice", "amount_usd": 49.0},
    }
    return defaults | fields


def sign_in(http: TestClient, name: str = "ana") -> None:
    """Sign in as `name`."""
    response = http.post("/", data={"name": name})
    assert (response.status_code, response.headers["location"]) == (303, "/tickets")


def submit(http: TestClient, subject: str = "Refund", description: str = "Charged twice") -> str:
    """Submit a ticket as the signed-in customer and return its ID."""
    response = http.post("/tickets", data={"subject": subject, "description": description})
    assert response.status_code == 303
    return response.headers["location"].removeprefix("/tickets/")


def deliver(http: TestClient, key: str, **fields: object) -> tuple[int, dict[str, object]]:
    """Post a delivery with this key; return status and JSON."""
    body = {
        "ticket_id": "T-1001",
        "kind": "reply",
        "body": "Hi",
        "resolution": "closed",
        "decided_by": "sam",
    } | fields
    response = http.post("/deliveries", json=body, headers={"Idempotency-Key": key})
    # An error the app's handlers answer is plain text, not JSON.
    if response.headers["content-type"] != "application/json":
        return response.status_code, {"error": response.text}
    return response.status_code, JSON_OBJECT.validate_json(response.content)


def waiting(http: TestClient, platform: FakePlatform, **fields: JsonValue) -> str:
    """A billing ticket whose run waits at the reply pause with a proposal."""
    sign_in(http)
    ticket_id = submit(http)
    pause(platform, ticket_id, **fields)
    return ticket_id


def asking(http: TestClient, platform: FakePlatform, **fields: JsonValue) -> str:
    """A billing ticket whose run waits inside the refund tool for the admin."""
    sign_in(http)
    ticket_id = submit(http)
    platform.states[f"run-{ticket_id}"] = "awaiting_approval"
    platform.payloads[f"run-{ticket_id}"] = tool_request(**fields)
    return ticket_id


def pause(platform: FakePlatform, ticket_id: str, **fields: JsonValue) -> None:
    """Pause the ticket's run at its reply pause with a proposal."""
    platform.states[f"run-{ticket_id}"] = "awaiting_approval"
    platform.payloads[f"run-{ticket_id}"] = proposal(**fields)


def decide(http: TestClient, do: str, reply: str = "", turn: int = 1, tool: str = "") -> int:
    """Press one of the cards' buttons; return the status code."""
    data = {"do": do, "reply": reply, "admin": "sam", "turn": str(turn), "tool": tool}
    return http.post("/admin/tickets/T-1001/decision", data=data).status_code
