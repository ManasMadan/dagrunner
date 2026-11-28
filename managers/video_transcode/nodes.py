"""The nodes of video_transcode and the task that encodes one chunk."""

import hashlib
from typing import TypedDict

from langgraph.func import task
from pydantic import ConfigDict, TypeAdapter, with_config

from managers.video_transcode.errors import ChunkMismatch, InvalidVideo
from modules.graph.services.report_progress import report_progress
from modules.graph.services.run_context import run_context


class VideoUpdate(TypedDict, total=False):
    """What a node writes back: only the keys it sets."""

    chunk_ids: list[int]
    encoded: list[str]
    summary: dict[str, str | int]


@with_config(ConfigDict(strict=True))
class VideoInput(TypedDict):
    """The input a run starts with, checked strictly here: `"4"` is not a number of chunks.

    It is also the graph's `input_schema`, so the platform refuses an input of the wrong
    shape at submit, before a run exists.
    """

    video_id: str
    chunks: int
    work_per_chunk: int


_INPUT = TypeAdapter(VideoInput)


class VideoState(TypedDict):
    """A video as a node reads it.

    The input is `video_id`, `chunks` and `work_per_chunk`; each later key is set by the node
    before the one that reads it. Chunks are numbered from 1, and `encoded` holds each
    chunk's digest in the same order as `chunk_ids`.
    """

    video_id: str
    chunks: int
    work_per_chunk: int
    chunk_ids: list[int]
    encoded: list[str]
    summary: dict[str, str | int]


def digest(chunk: int, work: int) -> str:
    """Hash the chunk ID `work` times over with SHA-256: real CPU work with a checkable answer."""
    value = str(chunk).encode()
    for _ in range(work):
        value = hashlib.sha256(value).digest()
    return value.hex()


@task
def encode(chunk: int, work: int) -> str:
    """Encode one chunk. As a task its result is saved, so a re-run of the node skips it."""
    result = digest(chunk, work)
    run_context().logger.info("chunk_encoded", chunk=chunk)
    return result


def split(state: VideoState) -> VideoUpdate:
    """List the chunk IDs.

    The input comes from outside the platform, so it is checked first: a missing key or a
    wrong type raises pydantic's `ValidationError` and no chunks or no work raises
    `InvalidVideo`. Both are permanent, since a retry would see the same input.
    """
    video = _INPUT.validate_python(state)
    if video["chunks"] < 1 or video["work_per_chunk"] < 1:
        raise InvalidVideo(video["chunks"], video["work_per_chunk"])
    return {"chunk_ids": list(range(1, video["chunks"] + 1))}


def transcode(state: VideoState) -> VideoUpdate:
    """Encode every chunk in turn, reporting progress after each one."""
    chunk_ids = state["chunk_ids"]
    encoded: list[str] = []
    for i, chunk in enumerate(chunk_ids):
        encoded.append(encode(chunk, state["work_per_chunk"]).result())
        report_progress(i + 1, len(chunk_ids))
    return {"encoded": encoded}


def verify(state: VideoState) -> VideoUpdate:
    """Re-hash the first chunk; raise `ChunkMismatch` unless it matches what transcode stored."""
    chunk = state["chunk_ids"][0]
    if digest(chunk, state["work_per_chunk"]) != state["encoded"][0]:
        raise ChunkMismatch(chunk)
    return {}


def publish(state: VideoState) -> VideoUpdate:
    """Return the summary that ends the run."""
    return {"summary": {"video_id": state["video_id"], "encoded": len(state["encoded"])}}
