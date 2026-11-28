import pytest

from modules.retry import RetrySettings
from modules.workflows import (
    EmptyStep,
    NodeConcurrency,
    NodeSettings,
    StepRuleViolation,
    WorkflowSnapshot,
    pool_for_step,
)

RETRY = RetrySettings(3, 1.0, 2.0, 60.0)


def node(name: str, pool: str, *, limited: bool = False) -> NodeSettings:
    """Build a node's settings with only the parts the step rule reads."""
    concurrency = NodeConcurrency(1, None, {}) if limited else None
    return NodeSettings(name, pool, None, RETRY, 300.0, concurrency)


SNAPSHOT = WorkflowSnapshot(
    name="wf",
    version=1,
    description=None,
    entry_nodes=("a",),
    nodes={
        "a": node("a", "1c0.5m"),
        "b": node("b", "1c0.5m"),
        "heavy": node("heavy", "2c2m"),
        "slot": node("slot", "1c0.5m", limited=True),
        "gate": node("gate", "1c0.5m", limited=True),
    },
    concurrency=None,
    schedules=(),
    input_schema=None,
    graph_hash="g",
    content_hash="c",
)


def test_pool_for_step() -> None:
    assert pool_for_step(SNAPSHOT, ["a", "b"]) == "1c0.5m"
    assert pool_for_step(SNAPSHOT, ["heavy"]) == "2c2m"
    assert pool_for_step(SNAPSHOT, ["slot"]) == "1c0.5m"
    with pytest.raises(StepRuleViolation, match="step_spans_pools") as spans:
        pool_for_step(SNAPSHOT, ["a", "heavy"])
    assert spans.value.code == "step_spans_pools"
    with pytest.raises(StepRuleViolation, match="limited_node_not_alone") as alone:
        pool_for_step(SNAPSHOT, ["a", "slot"])
    assert alone.value.code == "limited_node_not_alone"


def test_several_limited_nodes_are_all_named() -> None:
    with pytest.raises(StepRuleViolation, match=r"slot, gate each have a limit") as err:
        pool_for_step(SNAPSHOT, ["slot", "gate"])
    assert err.value.code == "limited_node_not_alone"


def test_an_empty_step_is_refused() -> None:
    with pytest.raises(EmptyStep, match="no nodes") as err:
        pool_for_step(SNAPSHOT, [])
    assert (err.value.type, err.value.permanent) == ("empty_step", True)
