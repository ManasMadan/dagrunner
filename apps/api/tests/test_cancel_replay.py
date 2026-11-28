"""Cancelling and replaying runs over HTTP."""

import pytest
from fastapi.testclient import TestClient

from core.errors import BaseError
from modules.runs import RunEvent
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration


def test_cancel_is_202_and_then_409_once_the_run_is_finished(
    api: TestClient, runs: RunStates
) -> None:
    """A queued run is cancelled at once; cancelling it again is a conflict."""
    run = runs.queued()
    first = api.post(f"/runs/{run.id}/cancel")
    assert (first.status_code, first.json()["state"]) == (202, "cancelled")
    again = api.post(f"/runs/{run.id}/cancel")
    assert (again.status_code, again.json()["state"], again.json()["allowed_actions"]) == (
        409,
        "cancelled",
        [],
    )
    # The detail speaks of actions, never of the machine's internal events.
    assert again.json()["detail"] == "the run is cancelled; no action is allowed there"


def test_cancel_of_a_running_run_asks_its_worker_to_stop(api: TestClient, runs: RunStates) -> None:
    """A running run goes to `cancelling` until its worker confirms."""
    response = api.post(f"/runs/{runs.running().id}/cancel")
    assert (response.status_code, response.json()["state"]) == (202, "cancelling")


def test_replay_is_202_for_a_failed_run_and_409_otherwise(api: TestClient, runs: RunStates) -> None:
    """Only a failed run can be replayed; the answer is the run as the replay left it."""
    failed = runs.fire(runs.running(), RunEvent.FAIL, {"error": BaseError("boom", node="a")})
    response = api.post(f"/runs/{failed.id}/replay")
    assert (response.status_code, response.json()["state"]) == (202, "queued")
    again = api.post(f"/runs/{failed.id}/replay")
    assert again.status_code == 409
    assert again.json()["allowed_actions"] == ["cancel"]


def test_cancel_and_replay_of_an_unknown_run_are_404(api: TestClient) -> None:
    """Neither action can find a run nobody has."""
    for action in ("cancel", "replay"):
        response = api.post(f"/runs/01900000-0000-7000-8000-000000000000/{action}")
        assert (response.status_code, response.json()["type"]) == (404, "run_not_found")
