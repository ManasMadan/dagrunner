from typing import Protocol, TypedDict, TypeIs

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph
from langgraph.types import StateSnapshot
from pydantic import TypeAdapter, ValidationError

from core.types import JsonObject
from managers.video_transcode.errors import ChunkMismatch, InvalidVideo
from managers.video_transcode.graph import build
from managers.video_transcode.nodes import VideoState, encode, split, verify
from modules.graph.services.local_runner import run_locally
from modules.graph.services.segment_bound import segment_bound
from modules.graph.tests.node_graphs import KeptProgress, binding, run_one_node, thread
from modules.retry import PermanentError
from modules.runs import Progress

VIDEO: JsonObject = {"video_id": "v1", "chunks": 4, "work_per_chunk": 10}


class LogLine(TypedDict, total=False):
    """The fields of a log line these tests read."""

    event: str
    chunk: int


LOG_LINE = TypeAdapter(LogLine)


class Resumable(Protocol):
    """A compiled graph that can be started, or continued with no input after a failure."""

    def invoke(self, input: JsonObject | None, config: RunnableConfig) -> object:
        """Run the graph until it ends, or raise what a node raised."""
        ...

    def get_state(self, config: RunnableConfig) -> StateSnapshot:
        """Read the latest checkpoint of a thread."""
        ...


class Compilable(Protocol):
    """An uncompiled `StateGraph`, as these tests compile it."""

    def compile(self, checkpointer: InMemorySaver) -> Resumable:
        """Compile the graph against an in-memory saver."""
        ...


class Died(Exception):
    """Stands in for the worker dying between two chunks."""


class DiesAfterChunk2(KeptProgress):
    """A progress sink that keeps reports and then dies once chunk 2 is reported."""

    def record(self, progress: Progress) -> None:
        """Keep the report, and die when it says chunk 2 is done."""
        super().record(progress)
        if progress.done == 2:
            raise Died


def is_state_graph(value: object) -> TypeIs[Compilable]:
    """Tell whether a builder gave an uncompiled `StateGraph`."""
    return isinstance(value, StateGraph)


def compiled() -> Resumable:
    """Compile version 1's graph with an in-memory saver."""
    graph = build()
    assert is_state_graph(graph)
    return graph.compile(checkpointer=InMemorySaver())


def video(**changes: object) -> VideoState:
    """Return a whole video state, with some keys changed, for calling a node directly."""
    state: VideoState = {
        "video_id": "v1",
        "chunks": 1,
        "work_per_chunk": 1,
        "chunk_ids": [1],
        "encoded": [],
        "summary": {},
    }
    return TypeAdapter(VideoState).validate_python(state | changes)


def encoded_chunks(out: str) -> list[int | None]:
    """Read the chunks whose `chunk_encoded` line is in the captured log output."""
    lines = (LOG_LINE.validate_json(line) for line in out.splitlines() if line.startswith("{"))
    return [line.get("chunk") for line in lines if line.get("event") == "chunk_encoded"]


def encoded(chunk: int, work: int) -> str:
    """Run the encode task once, inside a node, and return its digest."""
    return run_one_node("transcode", lambda: encode(chunk, work).result())


def test_transcode_reports_progress_after_every_chunk() -> None:
    """Each finished chunk is reported against the total, from the transcode node."""
    kept = KeptProgress()
    with segment_bound(binding(progress=kept)):
        compiled().invoke(VIDEO, thread())
    assert [(p.node, p.done, p.total) for p in kept.reports] == [
        ("transcode", 1, 4),
        ("transcode", 2, 4),
        ("transcode", 3, 4),
        ("transcode", 4, 4),
    ]


def test_a_transcode_that_dies_at_chunk_3_resumes_at_chunk_3(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Once chunk 2's result is saved, a re-run of transcode encodes chunks 3 and 4 only.

    The failure here is an exception in the same process, and LangGraph waits for its pending
    writes before the exception leaves `invoke`, so chunk 2 is always saved by then. A real
    kill can land before that write, and then chunk 2 is encoded again (tasks are at least
    once); the end-to-end test covers that case.
    """
    graph = compiled()
    config = thread()
    with segment_bound(binding(progress=DiesAfterChunk2())), pytest.raises(Died):
        graph.invoke(VIDEO, config)
    assert encoded_chunks(capsys.readouterr().out) == [1, 2]
    kept = KeptProgress()
    with segment_bound(binding(progress=kept)):
        graph.invoke(None, config)
    assert encoded_chunks(capsys.readouterr().out) == [3, 4]
    assert [p.done for p in kept.reports] == [1, 2, 3, 4]
    values: object = graph.get_state(config).values
    assert TypeAdapter(JsonObject).validate_python(values)["summary"] == {
        "video_id": "v1",
        "encoded": 4,
    }


def test_encode_gives_the_same_answer_for_the_same_input() -> None:
    """The same chunk and work give the same digest; a change to either gives another."""
    with segment_bound(binding()):
        first, again, other_chunk, more_work = (
            encoded(3, 10),
            encoded(3, 10),
            encoded(4, 10),
            encoded(3, 11),
        )
    assert first == again
    assert len({first, other_chunk, more_work}) == 3
    assert len(first) == 64


def test_split_lists_one_id_per_chunk() -> None:
    """Chunks are numbered from 1, so progress and logs read the way people count."""
    assert split(video(chunks=3)) == {"chunk_ids": [1, 2, 3]}


@pytest.mark.parametrize(("chunks", "work"), [(0, 1), (1, 0)])
def test_split_refuses_a_video_with_nothing_to_do(chunks: int, work: int) -> None:
    """No chunks or no work is bad input that no retry can fix."""
    with pytest.raises(InvalidVideo) as raised:
        run_locally(build, {"video_id": "v1", "chunks": chunks, "work_per_chunk": work}, None)
    assert isinstance(raised.value, PermanentError)


@pytest.mark.parametrize(
    "bad",
    [
        {"chunks": 4, "work_per_chunk": 10},
        {"video_id": "v1", "work_per_chunk": 10},
        {"video_id": "v1", "chunks": 4},
        {"video_id": 1, "chunks": 4, "work_per_chunk": 10},
        {"video_id": "v1", "chunks": "4", "work_per_chunk": 10},
        {"video_id": "v1", "chunks": 4, "work_per_chunk": 1.5},
    ],
)
def test_split_refuses_an_input_with_a_missing_key_or_a_wrong_type(bad: JsonObject) -> None:
    """The input is checked strictly; a bad one is a validation error, which is permanent."""
    with pytest.raises(ValidationError):
        run_locally(build, bad, None)


def test_verify_refuses_a_chunk_that_does_not_match() -> None:
    """A stored digest that differs from a fresh one stops the run before publish."""
    with pytest.raises(ChunkMismatch):
        verify(video(encoded=["0" * 64]))
