"""Run a whole graph on a developer's machine, with no broker or database (spec section 21)."""

import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict
from typing import Literal, TypedDict, TypeIs

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph
from langgraph.types import Command, StateSnapshot
from pydantic import TypeAdapter

from core.clock import SystemClock
from core.logging import setup_logger
from core.types import JsonObject, TenantId, new_run_id
from modules.graph.dto.approval_decision_dto import ApprovalDecision
from modules.graph.dto.local_result_dto import LocalResult
from modules.graph.dto.segment_binding_dto import SegmentBinding
from modules.graph.errors import ParallelApprovals
from modules.graph.protocols.checkpoint_compilable_protocol import CheckpointCompilable
from modules.graph.services.segment_bound import segment_bound
from modules.runs import Progress
from modules.workflows import NotAGraph

logger = setup_logger(__name__)


class _Pause(TypedDict):
    """The part of a LangGraph interrupt the runner reads: its payload."""

    value: JsonObject


_JSON_OBJECT = TypeAdapter[JsonObject](JsonObject)
_PAUSE = TypeAdapter(_Pause)
_LOCAL_APPROVAL: ApprovalDecision = {
    "decision": "approve",
    "decided_by": "local",
    "comment": None,
    "response": None,
}


class _LoggedProgress:
    """Writes each progress report to the log, where a developer running locally sees it."""

    def record(self, progress: Progress) -> None:
        """Log the report."""
        logger.info(
            "progress",
            node=progress.node,
            done=progress.done,
            total=progress.total,
            note=progress.note,
        )


def _is_state_graph(value: object) -> TypeIs[CheckpointCompilable]:
    """Tell whether `value` is an uncompiled `StateGraph`."""
    return isinstance(value, StateGraph)


def run_locally(
    build: Callable[[], object],
    graph_input: JsonObject,
    decision: Literal["approve", "reject"] | None,
    responses: Sequence[JsonObject] = (),
) -> LocalResult:
    """Run the graph `build` returns, with LangGraph's in-memory saver, until it ends or pauses.

    At a pause with no decision it returns `awaiting_approval` with the pause's payload. On
    reject it returns `rejected` without resuming, as the platform does; on approve it
    resumes as `local`, each pause with the next of `responses` as the approval's `response`,
    and with no response once they run out. The node helpers work as they do in a segment,
    with no faults and progress written to the log. Raises `NotAGraph` when `build` returns
    anything but an uncompiled `StateGraph`, and `ParallelApprovals` when two nodes of one
    step pause.
    """
    builder = build()
    if not _is_state_graph(builder):
        message = f"a workflow builder must return an uncompiled StateGraph, not {builder!r}"
        raise NotAGraph(message)
    graph = builder.compile(checkpointer=InMemorySaver())
    config: RunnableConfig = {"configurable": {"thread_id": str(uuid.uuid7())}}
    binding = SegmentBinding(
        run_id=new_run_id(),
        tenant_id=TenantId("local"),
        workflow="local",
        node_attempts={},
        faults=frozenset(),
        progress=_LoggedProgress(),
        clock=SystemClock(),
        exit=sys.exit,
    )
    queued = iter(responses)
    with segment_bound(binding):
        graph.invoke(graph_input, config)
        state = graph.get_state(config)
        while state.interrupts:
            first, *others = state.interrupts
            if others:
                raise ParallelApprovals(
                    tuple(sorted(task.name for task in state.tasks if task.interrupts))
                )
            if decision is None:
                pause = _PAUSE.validate_python(asdict(first))
                return LocalResult("awaiting_approval", pause["value"])
            if decision == "reject":
                return LocalResult("rejected", _values(state))
            approval: ApprovalDecision = {**_LOCAL_APPROVAL, "response": next(queued, None)}
            graph.invoke(Command(resume=approval), config)
            state = graph.get_state(config)
    return LocalResult("succeeded", _values(state))


def _values(state: StateSnapshot) -> JsonObject:
    """Parse a checkpoint's values as a JSON object, or raise pydantic's error."""
    values: object = state.values
    return _JSON_OBJECT.validate_python(values)
