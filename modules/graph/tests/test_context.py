from typing import NoReturn

import pytest
from langchain_core.runnables import RunnableLambda

from modules.graph.errors import NotInSegment
from modules.graph.services.report_progress import report_progress
from modules.graph.services.request_approval import request_approval
from modules.graph.services.run_context import FAULT_EXIT_CODE, RunContext, run_context
from modules.graph.services.segment_bound import segment_bound
from modules.graph.tests.node_graphs import RUN, TENANT, binding, run_one_node


def test_run_context_names_the_node_and_counts_the_attempt() -> None:
    """The node comes from LangGraph, and the attempt is one more than the failures so far."""
    with segment_bound(binding(node_attempts={"send": 1})):
        ctx = run_one_node("send", run_context)
    assert (ctx.run_id, ctx.tenant_id, ctx.workflow) == (RUN, TENANT, "wf")
    assert (ctx.node, ctx.attempt, ctx.idempotency_key) == ("send", 2, f"{RUN}:send")


def test_run_context_inside_a_task_names_the_node_too() -> None:
    """A task's namespace carries its node's name first, so the key is the same there."""

    def seen() -> list[str | int]:
        ctx = run_context()
        return [ctx.node, ctx.attempt, ctx.idempotency_key]

    with segment_bound(binding()):
        # A task's result is saved, so it returns plain values rather than the context.
        assert run_one_node("send", seen, in_task=True) == ["send", 1, f"{RUN}:send"]


def test_the_helpers_outside_a_segment_raise() -> None:
    """With no segment bound, every helper refuses rather than guessing."""
    for call in (run_context, lambda: report_progress(1, 2), lambda: request_approval({})):
        with pytest.raises(NotInSegment):
            call()


def test_the_binding_ends_with_its_block() -> None:
    """Leaving the block unbinds the segment again."""
    with segment_bound(binding()):
        pass
    with pytest.raises(NotInSegment):
        run_context()


def test_run_context_outside_a_node_raises() -> None:
    """Bound but not inside LangGraph, there is no node to name, and the error says so."""
    with segment_bound(binding()), pytest.raises(NotInSegment, match="outside a node"):
        run_context()


def test_request_approval_outside_a_node_raises() -> None:
    """Bound but not inside LangGraph, there is nothing to pause."""
    with segment_bound(binding()), pytest.raises(NotInSegment, match="outside a node"):
        request_approval({})


def test_a_nested_binding_gives_way_to_the_outer_one_when_it_ends() -> None:
    """The inner binding holds inside its block, and the outer one is back after it."""
    with segment_bound(binding(workflow="outer")):
        with segment_bound(binding(workflow="inner")):
            assert run_one_node("send", run_context).workflow == "inner"
        assert run_one_node("send", run_context).workflow == "outer"


def test_run_context_in_a_runnable_that_is_not_a_node_raises() -> None:
    """A LangChain runnable has a config but no checkpoint namespace, so no node."""
    with segment_bound(binding()), pytest.raises(NotInSegment, match="outside a node"):
        RunnableLambda[None, RunContext](lambda _: run_context()).invoke(None)


def test_a_fault_point_exits_only_for_the_fault_that_is_listed() -> None:
    """`fault_point` ends the process with 70 at the listed point, and nowhere else."""
    exits: list[int] = []

    def exit(code: int) -> NoReturn:
        exits.append(code)
        raise SystemExit(code)

    faults = frozenset({"wf.send:after_send@1"})
    with segment_bound(binding(faults=faults, exit=exit)), pytest.raises(SystemExit):
        run_one_node(
            "send",
            lambda: (run_context().fault_point("other"), run_context().fault_point("after_send")),
        )
    assert exits == [FAULT_EXIT_CODE] == [70]


def test_a_fault_point_inside_a_task_exits_too() -> None:
    """A task names its node, so a fault point in it fires and the exit is not swallowed."""
    exits: list[int] = []

    def exit(code: int) -> NoReturn:
        exits.append(code)
        raise SystemExit(code)

    faults = frozenset({"wf.send:after_send@1"})
    with segment_bound(binding(faults=faults, exit=exit)), pytest.raises(SystemExit):
        run_one_node("send", lambda: run_context().fault_point("after_send"), in_task=True)
    assert exits == [FAULT_EXIT_CODE]


def test_a_fault_listed_for_another_attempt_does_nothing() -> None:
    """A fault for attempt 1 does not fire on attempt 2."""
    faults = frozenset({"wf.send:after_send@1"})
    with segment_bound(binding(faults=faults, node_attempts={"send": 1})):
        ctx = run_one_node("send", run_context)
        run_one_node("send", lambda: ctx.fault_point("after_send"))
