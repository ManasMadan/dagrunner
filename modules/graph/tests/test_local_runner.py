import pytest

from core.types import JsonObject
from modules.graph.errors import ParallelApprovals
from modules.graph.services.local_runner import run_locally
from modules.graph.tests.node_graphs import asks_twice, gated, plain, reporting, two_gates
from modules.workflows import NotAGraph

INPUT: JsonObject = {"ran": ["start"]}


def test_local_runner_finishes_a_graph_with_no_gate() -> None:
    """A graph with no gate runs to the end and returns its final state."""
    result = run_locally(plain, INPUT, None)
    assert (result.state, result.values) == ("succeeded", {"ran": ["start", "a", "b"]})


def test_local_runner_stops_at_a_gate_and_resumes_only_on_approve() -> None:
    """No decision shows the payload, reject stops there, approve runs to the end."""
    waiting = run_locally(gated, INPUT, None)
    assert (waiting.state, waiting.values) == ("awaiting_approval", {"draft": "hi"})
    rejected = run_locally(gated, INPUT, "reject")
    assert (rejected.state, rejected.values) == ("rejected", {"ran": ["start", "a"]})
    approved = run_locally(gated, INPUT, "approve")
    assert approved.state == "succeeded"
    assert approved.values == {"ran": ["start", "a", "c"], "approved_by": "local"}


def test_local_runner_lets_a_node_report_progress() -> None:
    """A node that reports progress runs locally unchanged; the report goes to the log."""
    result = run_locally(reporting, INPUT, None)
    assert (result.state, result.values) == ("succeeded", {"ran": ["start", "work"]})


def test_local_runner_refuses_pauses_in_two_parallel_nodes() -> None:
    """Two pauses in one step cannot be decided as one, as the platform refuses them too."""
    with pytest.raises(ParallelApprovals):
        run_locally(two_gates, INPUT, "approve")


def test_local_runner_refuses_a_builder_that_does_not_return_a_graph() -> None:
    """Anything but an uncompiled StateGraph is refused, as at registration."""
    with pytest.raises(NotAGraph):
        run_locally(lambda: "not a graph", INPUT, None)


def test_local_runner_resumes_each_pause_with_the_next_response() -> None:
    """On approve the responses go out in order, one per pause, then None once they run out."""
    two = run_locally(asks_twice, INPUT, "approve", responses=[{"n": 1}, {"n": 2}])
    assert two.values["ran"] == ["start", "first={'n': 1}", "second={'n': 2}"]
    one = run_locally(asks_twice, INPUT, "approve", responses=[{"n": 1}])
    assert one.values["ran"] == ["start", "first={'n': 1}", "second=None"]
