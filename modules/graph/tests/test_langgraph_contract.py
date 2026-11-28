"""Pin the LangGraph behaviour dagrunner relies on, against a real Postgres (spec section 22)."""

import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Generator, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from pathlib import Path

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from pydantic import TypeAdapter

from modules.graph.tests.contract_graphs import (
    Mode,
    abc,
    fan,
    gated,
    killable,
    looped_gate,
    named,
    stepped,
)

pytestmark = pytest.mark.integration

type Savers = Callable[[], PostgresSaver]

STRING_KEYED = TypeAdapter(dict[str, object])
# The channel LangGraph saves a task's return value under.
TASK_RESULT = "__return__"
CHILD_EXIT_TIMEOUT_S = 10.0


@pytest.fixture
def savers(postgres_url: str) -> Iterator[Savers]:
    """Hand out fresh savers, each on its own connection, as separate workers would have."""
    with ExitStack() as stack:

        def make() -> PostgresSaver:
            return stack.enter_context(PostgresSaver.from_conn_string(postgres_url))

        make().setup()
        yield make


@pytest.fixture
def thread() -> RunnableConfig:
    """Return the config for a new thread, keyed the way a run is."""
    return {"configurable": {"thread_id": str(uuid.uuid7())}}


def thread_id(config: RunnableConfig) -> str:
    """Read the thread ID back out of a thread config."""
    value: object = config.get("configurable", {}).get("thread_id")
    assert isinstance(value, str)
    return value


def as_dict(value: object) -> dict[str, object]:
    """Narrow a value LangGraph types loosely to a dict with string keys."""
    return STRING_KEYED.validate_python(value)


def drain(events: Iterator[object]) -> list[object]:
    """Run a stream to its end and keep what it emitted."""
    return list(events)


def lines(path: Path) -> int:
    """Count the lines in a file, or zero if it does not exist yet."""
    return len(path.read_text().splitlines()) if path.exists() else 0


def wait_for_saved_task_results(
    saver: PostgresSaver,
    config: RunnableConfig,
    child: subprocess.Popen[bytes],
    count: int,
    timeout_s: float = 10.0,
) -> None:
    """Wait until Postgres holds `count` task results for the step the thread is in.

    A task's result is saved in the background shortly after `.result()` returns, so this
    is the only safe moment to kill a process and expect the task not to run again. If the
    child dies first, this fails at once with its exit code instead of waiting out the clock.
    """
    deadline = time.monotonic() + timeout_s
    while saved_task_results(saver, config) < count:
        exit_code = child.poll()
        assert exit_code is None, f"the child exited with {exit_code} before saving its tasks"
        assert time.monotonic() < deadline, f"{count} task results were never saved"
        time.sleep(0.05)


def saved_task_results(saver: PostgresSaver, config: RunnableConfig) -> int:
    """Count the task results saved as pending writes on the thread's latest checkpoint."""
    saved = saver.get_tuple(config)
    if saved is None or saved.pending_writes is None:
        return 0
    return sum(1 for write in saved.pending_writes if write[1] == TASK_RESULT)


@contextmanager
def running_child(
    url: str, folder: Path, config: RunnableConfig, mode: Mode
) -> Generator[subprocess.Popen[bytes]]:
    """Run a contract graph in another process; `mode` picks the graph and where it stops.

    The child is killed and reaped on the way out, even when the test failed first.
    """
    module = "modules.graph.tests.contract_child"
    args = [url, str(folder), thread_id(config), mode]
    child = subprocess.Popen([sys.executable, "-m", module, *args])
    try:
        yield child
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=CHILD_EXIT_TIMEOUT_S)


def kill(child: subprocess.Popen[bytes]) -> None:
    """Kill a child process and wait for it to go."""
    child.kill()
    child.wait(timeout=CHILD_EXIT_TIMEOUT_S)


def watch(events: Iterator[object], seen: list[tuple[str, str]], errors: dict[str, object]) -> None:
    """Record each task's start, and its finish or failure, in `seen` as it streams.

    The error carried by a failure event goes into `errors`, keyed by the task's name.
    """
    for raw in events:
        event = as_dict(raw)
        name = event["name"]
        assert isinstance(name, str)
        if "result" not in event:
            seen.append(("start", name))
        elif event["error"] is None:
            seen.append(("finish", name))
        else:
            seen.append(("failed", name))
            errors[name] = event["error"]


def test_stops_before_a_node_named_at_run_time_and_another_process_resumes(
    savers: Savers, thread: RunnableConfig
) -> None:
    drain(abc(savers()).stream({"ran": []}, thread, interrupt_before=["b"], durability="sync"))
    stopped = abc(savers()).get_state(thread)
    values = as_dict(stopped.values)
    assert stopped.next == ("b",)
    assert values["ran"] == ["a"]
    assert not stopped.tasks[0].interrupts
    drain(abc(savers()).stream(None, thread, durability="sync"))
    assert as_dict(abc(savers()).get_state(thread).values)["ran"] == ["a", "b", "c"]


def test_stops_after_a_node_named_at_run_time(savers: Savers, thread: RunnableConfig) -> None:
    graph = abc(savers())
    drain(graph.stream({"ran": []}, thread, interrupt_after=["b"], durability="sync"))
    assert graph.get_state(thread).next == ("c",)
    drain(graph.stream(None, thread, interrupt_after=["c"], durability="sync"))
    assert graph.get_state(thread).next == ()


def test_a_pause_is_readable_from_the_checkpoint_and_resumes_with_a_decision(
    savers: Savers, thread: RunnableConfig
) -> None:
    graph = gated(savers())
    events = [
        as_dict(event)
        for event in drain(
            graph.stream({"ran": []}, thread, stream_mode="tasks", durability="sync")
        )
    ]
    paused = graph.get_state(thread)
    assert paused.next == ("gate",)
    assert as_dict(asdict(paused.tasks[0].interrupts[0]))["value"] == {"draft": "hi"}
    assert any(e["name"] == "gate" and "result" in e and e["interrupts"] for e in events)
    drain(graph.stream(Command(resume={"decision": "approve"}), thread, durability="sync"))
    done = graph.get_state(thread)
    values = as_dict(done.values)
    assert done.next == ()
    assert values["decision"] == {"decision": "approve"}
    assert values["ran"] == ["a", "c"]


def test_a_pause_keeps_its_id_through_a_failed_resume_and_a_new_visit_gets_another(
    savers: Savers, thread: RunnableConfig
) -> None:
    """The platform ties a decision to the pause's ID, so the ID must name one visit of a gate.

    A gate that fails after it is approved is still paused under the same ID, so the retry
    resumes it with the same decision; the gate's next visit pauses under a new one.
    """
    graph = looped_gate(savers(), ["fails after approval"])

    def pauses() -> list[str]:
        return [pause.id for pause in graph.get_state(thread).interrupts]

    drain(graph.stream({"ran": []}, thread, durability="sync"))
    first = pauses()
    assert len(first) == 1
    with pytest.raises(RuntimeError, match="fails after approval"):
        drain(graph.stream(Command(resume={"decision": "approve"}), thread, durability="sync"))
    assert pauses() == first
    drain(graph.stream(Command(resume={"decision": "approve"}), thread, durability="sync"))
    second = pauses()
    assert len(second) == 1
    assert second != first
    drain(graph.stream(Command(resume={"decision": "approve"}), thread, durability="sync"))
    assert as_dict(graph.get_state(thread).values)["ran"] == ["gate", "gate"]


def test_there_is_no_checkpoint_before_the_first_run(
    savers: Savers, thread: RunnableConfig
) -> None:
    saver = savers()
    assert saver.get_tuple(thread) is None
    drain(abc(saver).stream({"ran": []}, thread, interrupt_before=["b"], durability="sync"))
    assert saver.get_tuple(thread) is not None


def test_a_killed_process_resumes_without_rerunning_finished_nodes_or_tasks(
    postgres_url: str, savers: Savers, tmp_path: Path, thread: RunnableConfig
) -> None:
    with running_child(postgres_url, tmp_path, thread, mode="block") as child:
        wait_for_saved_task_results(savers(), thread, child, count=1)
        kill(child)
    drain(killable(savers(), tmp_path).stream(None, thread, durability="sync"))
    ran = {name: lines(tmp_path / name) for name in ("a", "unit", "slow", "c")}
    assert ran == {"a": 1, "unit": 1, "slow": 2, "c": 1}


def test_a_saved_task_result_is_reused_after_a_kill(
    postgres_url: str, savers: Savers, tmp_path: Path, thread: RunnableConfig
) -> None:
    with running_child(postgres_url, tmp_path, thread, mode="block") as child:
        wait_for_saved_task_results(savers(), thread, child, count=1)
        kill(child)
    graph = killable(savers(), tmp_path)
    drain(graph.stream(None, thread, durability="sync"))
    assert lines(tmp_path / "unit") == 1
    assert as_dict(graph.get_state(thread).values)["unit_pid"] == child.pid


def test_everything_is_saved_by_the_end_of_a_step(
    postgres_url: str, savers: Savers, tmp_path: Path, thread: RunnableConfig
) -> None:
    with running_child(postgres_url, tmp_path, thread, mode="exit_in_last") as child:
        assert child.wait(timeout=CHILD_EXIT_TIMEOUT_S) == 1
    assert lines(tmp_path / "last") == 1
    drain(stepped(savers(), tmp_path).stream(None, thread, durability="sync"))
    ran = {name: lines(tmp_path / name) for name in ("work", "first", "second", "last")}
    assert ran == {"work": 1, "first": 1, "second": 1, "last": 2}


def test_the_stream_reports_a_node_start_before_its_body_and_its_finish_after(
    savers: Savers, thread: RunnableConfig
) -> None:
    seen: list[tuple[str, str]] = []
    errors: dict[str, object] = {}
    graph = fan(savers(), seen)
    events = graph.stream({"ran": []}, thread, stream_mode="tasks", durability="sync")
    with pytest.raises(RuntimeError, match="d always fails"):
        watch(events, seen, errors)
    assert seen.index(("start", "a")) < seen.index(("body", "a")) < seen.index(("finish", "a"))
    assert seen.index(("start", "b")) < seen.index(("body", "b"))
    assert seen.index(("start", "c")) < seen.index(("body", "c"))
    assert ("start", "unit") in seen
    assert ("failed", "d") in seen
    assert ("finish", "d") not in seen
    assert isinstance(errors["d"], RuntimeError)
    assert str(errors["d"]) == "d always fails"


def test_the_node_name_is_readable_inside_a_node_and_inside_its_tasks(
    savers: Savers, thread: RunnableConfig
) -> None:
    graph = named(savers())
    drain(graph.stream({}, thread, durability="sync"))
    values = as_dict(graph.get_state(thread).values)
    ns_in_node = values["ns_in_node"]
    ns_in_task = values["ns_in_task"]
    assert isinstance(ns_in_node, str)
    assert isinstance(ns_in_task, str)
    assert ns_in_node.split("|")[0].split(":")[0] == "send"
    assert ns_in_task.split("|")[0].split(":")[0] == "send"
