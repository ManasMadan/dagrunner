"""Fixtures for the helpdesk's tests: a store over a fresh file, a fake dagrunner and a clock."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import pytest

from core.types import JsonObject
from helpdesk import PlatformUnavailable, RunSnapshot
from helpdesk.helpdesk_module import open_store
from helpdesk.repositories.ticket_repository import TicketRepository

AT = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


class FixedClock:
    """A clock that always says the same time."""

    def now(self) -> datetime:
        """Return the fixed time."""
        return AT


@dataclass
class FakePlatform:
    """dagrunner as the helpdesk sees it, in memory: each submitted run sits in the state a test
    puts it in, and every decision is recorded."""

    states: dict[str, str] = field(default_factory=dict[str, str])
    payloads: dict[str, JsonObject] = field(default_factory=dict[str, JsonObject])
    submitted: list[tuple[str, JsonObject]] = field(default_factory=list[tuple[str, JsonObject]])
    decisions: list[tuple[str, str, str, JsonObject | None]] = field(
        default_factory=list[tuple[str, str, str, JsonObject | None]]
    )
    down: bool = False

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
        return RunSnapshot(state, payload, detail)

    def decide(
        self,
        run_id: str,
        decision: Literal["approve", "reject"],
        decided_by: str,
        response: JsonObject | None,
    ) -> None:
        """Record the decision and move the run on, as the platform would."""
        self._check()
        self.decisions.append((run_id, decision, decided_by, response))
        self.states[run_id] = "ready" if decision == "approve" else "rejected"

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
