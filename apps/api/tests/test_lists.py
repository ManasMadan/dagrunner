"""Listing runs, failed runs and workflows over HTTP."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from core.errors import BaseError
from modules.runs import RunEvent
from modules.runs.schemas.failed_run_page import FailedRunPage
from modules.runs.schemas.run_page import RunPage
from modules.workflows.schemas.workflow_info import WorkflowInfo
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

WORKFLOWS = TypeAdapter(list[WorkflowInfo])

type Params = dict[str, str | int]


def page(api: TestClient, params: Params | None = None) -> RunPage:
    """One page of `GET /runs`."""
    return RunPage.model_validate_json(api.get("/runs", params=params).text)


def failed_page(api: TestClient, params: Params | None = None) -> FailedRunPage:
    """One page of `GET /failed-runs`."""
    return FailedRunPage.model_validate_json(api.get("/failed-runs", params=params).text)


def ids(found: RunPage | FailedRunPage) -> list[UUID]:
    """The run IDs on a page, in the order given."""
    return [item.run_id for item in found.items]


def cursor(found: RunPage | FailedRunPage) -> str:
    """The cursor of a page that has one."""
    assert found.next_cursor is not None
    return str(found.next_cursor)


def test_list_is_newest_first_with_filters_a_limit_and_a_cursor(
    api: TestClient, runs: RunStates
) -> None:
    """Pages walk back in time; filters narrow by workflow, state and tenant."""
    made = [runs.queued("linear").id for _ in range(3)]
    gated = runs.queued("gated").id
    newest_first = [gated, *reversed(made)]
    first = page(api, {"limit": 2})
    assert ids(first) == newest_first[:2]
    second = page(api, {"limit": 2, "cursor": cursor(first)})
    # A full page that is also the last one has no cursor: nothing would come after it.
    assert (ids(second), second.next_cursor) == (newest_first[2:], None)
    assert page(api, {"limit": 4}).next_cursor is None
    assert ids(page(api, {"workflow": "gated"})) == [gated]
    assert ids(page(api, {"state": "queued", "tenant_id": "a"})) == newest_first
    assert ids(page(api, {"tenant_id": "b"})) == []
    everything = page(api)
    assert (ids(everything), everything.next_cursor) == (newest_first, None)


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 201},
        {"limit": 0},
        {"cursor": "x"},
        {"workflow": "\u0000"},
        {"tenant_id": ""},
        {"workflow": "x" * 256},
        {"tenant_id": "x" * 256},
    ],
)
def test_a_list_query_that_does_not_validate_is_422(api: TestClient, params: Params) -> None:
    """The limit is 1 to 200, the cursor a run ID and a filter text that can be stored."""
    assert api.get("/runs", params=params).status_code == 422
    assert api.get("/failed-runs", params=params).status_code == 422


def test_a_state_that_is_not_a_run_state_is_422(api: TestClient) -> None:
    """The list filters by one of the run machine's states only."""
    assert api.get("/runs", params={"state": "sleeping"}).status_code == 422


def test_failed_runs_lists_them_with_node_attempt_and_error(
    api: TestClient, runs: RunStates
) -> None:
    """Only failed runs are listed, each with the node that failed and its last attempt."""
    error = BaseError("boom", node="a", permanent=True, traceback="Traceback (most recent ...)")
    failed = runs.fire(runs.running(), RunEvent.FAIL, {"error": error, "node_attempts": {"a": 3}})
    lost = runs.fire(runs.running(), RunEvent.FAIL, {"error": BaseError("worker_lost")})
    bare = runs.fire(runs.running(), RunEvent.FAIL)
    runs.running()
    listed = failed_page(api)
    assert ids(listed) == [bare.id, lost.id, failed.id]
    no_error, no_node, oldest = listed.items
    assert (oldest.workflow, oldest.node, oldest.attempt) == ("linear", "a", 3)
    assert oldest.error is not None
    assert (oldest.error.message, oldest.error.permanent) == ("boom", True)
    assert "Traceback" not in api.get("/failed-runs").text
    assert "Traceback" in api.get(f"/runs/{failed.id}").text
    assert (no_node.node, no_node.attempt) == (None, None)
    assert (no_error.error, no_error.node) == (None, None)
    one = failed_page(api, {"limit": 1, "workflow": "linear"})
    assert ids(one) == [bare.id]
    assert ids(failed_page(api, {"cursor": cursor(one)})) == [lost.id, failed.id]
    assert ids(failed_page(api, {"tenant_id": "b"})) == []


def test_workflows_lists_versions_nodes_pools_and_schedules(api: TestClient) -> None:
    """Every registered workflow, each version with its nodes' pools, and the latest."""
    listed = {w.name: w for w in WORKFLOWS.validate_json(api.get("/workflows").text)}
    versioned = listed["versioned"]
    assert versioned.latest == max(v.version for v in versioned.versions)
    two_pools = listed["two_pools"].versions[0]
    assert set(two_pools.nodes.values()) == {"1c0.5m", "2c2m"}
    assert two_pools.entry_nodes
    assert versioned.versions[0].input_schema is None
    typed = listed["typed"].versions[0].input_schema
    assert typed is not None
    assert (typed["required"], typed["title"]) == (["ran", "count"], "TypedInput")
    schedules = versioned.versions[0].schedules
    assert (schedules[0].name, schedules[0].cron, schedules[0].tenant_id) == (
        "nightly",
        "0 2 * * *",
        "a",
    )


def test_the_old_dead_letters_path_is_gone(api: TestClient) -> None:
    """The list moved to `/failed-runs`; the old name promised the queue and is not kept."""
    assert api.get("/dead-letters").status_code == 404
