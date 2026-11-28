"""Run one segment of a run's graph, in the child process (spec section 12).

The child only runs the graph and records which nodes start and finish; the worker parent
records the segment's outcome from the report this returns. Every write is guarded on the
segment number, so a child whose run was taken over changes nothing.
"""

import uuid
from collections.abc import Callable, Generator, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from enum import Enum
from typing import Literal, NoReturn, NotRequired, Protocol, TypedDict, TypeIs

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import StateGraph
from langgraph.types import Command, StateSnapshot
from pydantic import ConfigDict, TypeAdapter

from core.clock import Clock
from core.logging import bind_context, setup_logger, unbind_context
from core.types import JsonObject, RunId
from modules.graph.dto.segment_binding_dto import SegmentBinding
from modules.graph.errors import ParallelApprovals
from modules.graph.services.segment_bound import segment_bound
from modules.retry import ErrorClassifier
from modules.runs import (
    Finished,
    NodeFailed,
    Paused,
    Progress,
    Run,
    RunState,
    RunStep,
    RunsUnitOfWorkFactory,
    RunUpdate,
    SegmentReport,
    StepOutcome,
    Stopped,
)
from modules.workers.dto.segment_input_dto import SegmentInput
from modules.workers.dto.stops_dto import Stops
from modules.workers.errors import ResultNotJson
from modules.workers.protocols.node_listener_protocol import NodeListener
from modules.workers.services.decide_input import decide_input
from modules.workers.services.plan_stops import plan_stops
from modules.workflows import (
    NotAGraph,
    WorkflowSnapshot,
    WorkflowVersionNotAvailable,
    get_builder,
)

logger = setup_logger(__name__)

# A write the runner makes for one stream event: the run columns, and a step row on a finish.
type _Write = tuple[RunUpdate, RunStep | None]


class _Graph(Protocol):
    """The part of a compiled graph the runner uses, with LangGraph's loose types pinned."""

    def stream(
        self,
        input: JsonObject | Command[str] | None,
        config: RunnableConfig,
        *,
        stream_mode: Literal["tasks"],
        interrupt_before: Sequence[str],
        interrupt_after: Sequence[str],
        durability: Literal["sync"],
    ) -> Generator[object]:
        """Run the graph, yielding a start and a finish event per task."""
        ...

    def get_state(self, config: RunnableConfig) -> StateSnapshot:
        """Read the latest checkpoint of a thread."""
        ...


class _Buildable(Protocol):
    """An uncompiled `StateGraph`, as the runner compiles it."""

    def compile(self, checkpointer: BaseCheckpointSaver[str]) -> _Graph:
        """Compile the graph against the checkpointer."""
        ...


@dataclass(frozen=True, slots=True)
class _Prepared:
    """A compiled graph, ready to stream: its thread, its first input, its stops."""

    graph: _Graph
    config: RunnableConfig
    start: SegmentInput
    stops: Stops
    snapshot: WorkflowSnapshot


class _Ended(Enum):
    """The stream ran out, as opposed to the run being lost or the graph failing."""

    ENDED = "ended"


class _TaskEvent(TypedDict):
    """One event of `stream_mode="tasks"`. A start has no `result`; a finish has all three.

    `id` is the task's own: a node fanned out with `Send` runs as several tasks of one name.
    """

    id: str
    name: str
    result: NotRequired[object]
    error: NotRequired[object]
    interrupts: NotRequired[object]


class _Pause(TypedDict):
    """The part of a LangGraph interrupt the runner reads: its payload and its ID."""

    value: JsonObject
    id: str


_EVENT = TypeAdapter(_TaskEvent)
_PAUSE = TypeAdapter(_Pause)
# The final state goes through JSON text with NaN and infinity written as they are, so the
# parse after it refuses them rather than storing them as null.
_PLAIN = TypeAdapter[object](object, config=ConfigDict(ser_json_inf_nan="constants"))
_RESULT = TypeAdapter[JsonObject](JsonObject, config=ConfigDict(allow_inf_nan=False))


class SegmentRunner:
    """Drives a run's graph for one segment and says how the segment ended."""

    def __init__(
        self,
        uow_factory: RunsUnitOfWorkFactory,
        saver: BaseCheckpointSaver[str],
        classifier: ErrorClassifier,
        clock: Clock,
        faults: frozenset[str],
        exit: Callable[[int], NoReturn],
        nodes: NodeListener,
    ) -> None:
        """Keep the pieces; `faults` and `exit` go to the node helpers' fault points.

        `nodes` hears each node start and finish; the child wires telemetry's node spans here.
        """
        self._uow_factory = uow_factory
        self._saver = saver
        self._classifier = classifier
        self._clock = clock
        self._faults = faults
        self._exit = exit
        self._nodes = nodes

    def run(self, run_id: RunId, segment: int, pool: str) -> SegmentReport | None:
        """Run the graph of `run_id` on `pool` until it ends, pauses, stops or fails.

        Returns None, having stopped, when the run is not `running` in `segment`, or stops
        being so while the graph runs: another worker owns it now. A failure of the graph is
        classified and reported as a failed node: building or compiling it, an exception the
        stream raises, or a final state that makes no report. A failure of this runner's own
        bookkeeping (reading an event, writing the run, a step or progress) is raised, so the
        child ends without a report and the parent records that it left none.
        """
        loaded = self._load(run_id, segment)
        if loaded is None:
            logger.warning("segment_not_owned", run_id=str(run_id), segment=segment)
            return None
        run, snapshot = loaded
        bind_context(tenant_id=run.tenant_id, workflow=run.workflow_name)
        tracker = _Tracker(run, pool, self._clock, self._nodes)
        try:
            prepared = self._prepare(run, snapshot, pool)
        except Exception as exc:
            logger.exception("segment_failed")
            return self._failed(exc, tracker)
        graph, config = prepared.graph, prepared.config
        # A pause the platform never recorded is reported again, straight from the checkpoint:
        # streaming would run the paused node up to its pause a second time.
        if prepared.start.kind != "paused":
            sink = _OwnedProgress(self._uow_factory, run)
            with segment_bound(self._binding(run, sink)):
                ended = self._stream(prepared, tracker, sink)
            if ended is not _Ended.ENDED:
                return ended
        try:
            return _report(graph.get_state(config))
        except Exception as exc:
            logger.exception("segment_failed")
            return self._failed(exc, tracker)

    def _load(self, run_id: RunId, segment: int) -> tuple[Run, WorkflowSnapshot | None] | None:
        """Read the run and its snapshot, or None when the run is not this segment's."""
        with self._uow_factory() as uow:
            run = uow.runs.get(run_id)
            if run is None or run.state is not RunState.RUNNING or run.segment != segment:
                return None
            return run, uow.workflows.get(run.workflow_name, run.workflow_version)

    def _prepare(self, run: Run, snapshot: WorkflowSnapshot | None, pool: str) -> _Prepared:
        """Build and compile the graph, and decide what it starts with and where it stops."""
        if snapshot is None:
            raise WorkflowVersionNotAvailable(run.workflow_name, run.workflow_version)
        built = get_builder(run.workflow_name, run.workflow_version)()
        if not _is_state_graph(built):
            message = f"a workflow builder must return an uncompiled StateGraph, not {built!r}"
            raise NotAGraph(message)
        graph = built.compile(checkpointer=self._saver)
        config: RunnableConfig = {"configurable": {"thread_id": str(run.id)}}
        start = decide_input(
            self._saver.get_tuple(config) is not None,
            tuple(pause.id for pause in graph.get_state(config).interrupts),
            run.resume,
            run.input,
        )
        stops = plan_stops(snapshot, pool, run.segment_nodes)
        return _Prepared(graph, config, start, stops, snapshot)

    def _stream(
        self, prepared: _Prepared, tracker: _Tracker, sink: _OwnedProgress
    ) -> NodeFailed | _Ended | None:
        """Stream the graph to its end, recording each node; only the stream's own errors fail.

        Returns `ENDED` when the stream ran out, None when the run was lost, and the failed
        node when the stream raised. A progress write that failed inside a node is raised
        here, whether or not the node let the error through.
        """
        events = prepared.graph.stream(
            _graph_input(prepared.start),
            prepared.config,
            stream_mode="tasks",
            interrupt_before=prepared.stops.before,
            interrupt_after=prepared.stops.after,
            durability="sync",
        )
        try:
            while True:
                try:
                    raw = next(events)
                except StopIteration:
                    break
                except Exception as exc:
                    sink.raise_failure()
                    logger.exception("segment_failed")
                    return self._failed(exc, tracker)
                write = tracker.on_event(_EVENT.validate_python(raw), prepared.snapshot)
                if write is not None and not self._record(tracker.run, *write):
                    logger.warning("run_lost_during_segment")
                    return None
        finally:
            events.close()
            self._nodes.close()
        sink.raise_failure()
        return _Ended.ENDED

    def _failed(self, exc: Exception, tracker: _Tracker) -> NodeFailed:
        """Classify a failure of the graph, charged to the one node running, if just one is."""
        node = tracker.failed_node()
        return NodeFailed(node, self._classifier.classify(exc, node))

    def _binding(self, run: Run, sink: _OwnedProgress) -> SegmentBinding:
        """The segment as the node helpers see it."""
        return SegmentBinding(
            run_id=run.id,
            tenant_id=run.tenant_id,
            workflow=run.workflow_name,
            node_attempts=run.node_attempts,
            faults=self._faults,
            progress=sink,
            clock=self._clock,
            exit=self._exit,
        )

    def _record(self, run: Run, update: RunUpdate, step: RunStep | None) -> bool:
        """Write the run columns and the step row together, only while the run is still ours."""
        with self._uow_factory() as uow:
            if not uow.runs.update_owned(run.id, run.segment, update):
                return False
            if step is not None:
                uow.steps.append(step)
            uow.commit()
        return True


class _Tracker:
    """Follows which of the graph's nodes are running, and their attempts, through the stream."""

    def __init__(self, run: Run, pool: str, clock: Clock, nodes: NodeListener) -> None:
        """Start with no node running and the run's failed attempts so far."""
        self.run = run
        self._pool = pool
        self._clock = clock
        self._nodes = nodes
        # Keyed by task ID, each with its node's name and when it started.
        self._running: dict[str, tuple[str, datetime]] = {}
        self._attempts = dict(run.node_attempts)

    def on_event(self, event: _TaskEvent, snapshot: WorkflowSnapshot) -> _Write | None:
        """Turn one event into the write it needs, or None when it needs none.

        A task called inside a node has its own events; its name is not a node, so it is
        skipped. A failed node's finish needs no write: its exception follows from the stream.
        The node listener hears every start and finish, a failed one too.
        """
        name = event["name"]
        if name not in snapshot.nodes:
            return None
        if "result" not in event:
            write = self._started(event["id"], name)
            self._nodes.node_started(self.run, name)
            return write
        failed = event.get("error") is not None
        self._nodes.node_finished(self.run, name, failed=failed)
        if failed:
            return None
        return self._finished(event["id"], name, paused=bool(event.get("interrupts")))

    def failed_node(self) -> str | None:
        """The node a failure is charged to: the one running, or None when several are.

        A node fanned out with `Send` is one node, however many of its tasks are running.
        """
        names = self._names()
        return names[0] if len(names) == 1 else None

    def _names(self) -> tuple[str, ...]:
        """The nodes running now, each named once."""
        return tuple(sorted({name for name, _ in self._running.values()}))

    def _started(self, task_id: str, name: str) -> _Write:
        """Record task `task_id` of `name` as running from now, with no progress yet."""
        now = self._clock.now()
        self._running[task_id] = (name, now)
        bind_context(node=name, attempt=self._attempts.get(name, 0) + 1)
        update: RunUpdate = {
            "current_nodes": self._names(),
            "step_started_at": now,
            "progress": None,
        }
        return update, None

    def _finished(self, task_id: str, name: str, *, paused: bool) -> _Write:
        """Record that one task of `name` finished; clear its attempts if the node got through.

        A node that paused has not got past what failed before: it runs again on resume, and
        its count must still be there then. Nor has a fanned-out node while another of its
        tasks is still running or has failed: a failing task would otherwise retry from its
        first attempt for ever.
        """
        _, started_at = self._running.pop(task_id)
        attempt = self._attempts.get(name, 0) + 1
        if not paused and name not in self._names():
            self._attempts.pop(name, None)
        unbind_context("node", "attempt")
        step = RunStep(
            id=uuid.uuid7(),
            run_id=self.run.id,
            node=name,
            attempt=attempt,
            outcome=StepOutcome.PAUSED if paused else StepOutcome.SUCCEEDED,
            error=None,
            pool=self._pool,
            worker_id=self.run.worker_id,
            started_at=started_at,
            finished_at=self._clock.now(),
        )
        update: RunUpdate = {
            "current_nodes": self._names(),
            "node_attempts": dict(self._attempts),
        }
        return update, step


class _OwnedProgress:
    """Writes a node's progress to the run row while the segment still owns the run.

    The write runs inside the node, so its failure would reach the stream as the node's own.
    It is kept here too, so the runner raises it as the platform failure it is.
    """

    def __init__(self, uow_factory: RunsUnitOfWorkFactory, run: Run) -> None:
        """Write to `run` in its segment."""
        self._uow_factory = uow_factory
        self._run = run
        self._failure: Exception | None = None

    def record(self, progress: Progress) -> None:
        """Write the report; a run another worker took over is left as it is."""
        try:
            with self._uow_factory() as uow:
                uow.runs.update_owned(self._run.id, self._run.segment, {"progress": progress})
                uow.commit()
        except Exception as exc:
            self._failure = exc
            raise

    def raise_failure(self) -> None:
        """Raise the progress write that failed, if one did."""
        if self._failure is not None:
            raise self._failure


def _is_state_graph(value: object) -> TypeIs[_Buildable]:
    """Tell whether `value` is an uncompiled `StateGraph`."""
    return isinstance(value, StateGraph)


def _graph_input(start: SegmentInput) -> JsonObject | Command[str] | None:
    """What the stream starts with: the input, a resume command, or nothing to continue."""
    if start.kind == "resume":
        return Command(resume=start.value)
    return start.value


def _report(state: StateSnapshot) -> SegmentReport:
    """Read how the segment ended from the checkpoint the stream left."""
    paused = [task for task in state.tasks if task.interrupts]
    if len(state.interrupts) > 1:
        raise ParallelApprovals(tuple(sorted(task.name for task in paused)))
    if paused:
        (task,) = paused
        pause = _PAUSE.validate_python(asdict(task.interrupts[0]))
        return Paused(task.name, pause["value"], pause["id"])
    if state.next:
        # LangGraph lists a node once for each `Send` to it; the step is that node all the same.
        return Stopped(tuple(sorted(set(state.next))))
    return Finished(_result(state.values))


def _result(values: object) -> JsonObject:
    """Turn the final state into JSON, or raise `ResultNotJson`."""
    try:
        return _RESULT.validate_json(_PLAIN.dump_json(values))
    # pydantic's serialization error and its ValidationError are both ValueErrors.
    except ValueError as exc:
        raise ResultNotJson(str(exc)) from exc
