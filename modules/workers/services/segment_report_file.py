"""The file a child process leaves its report in, for the worker parent to read.

The parent never imports workflow code, so the report crosses as JSON. An error travels as
its five fields, the way a run's error column stores it.
"""

import os
from pathlib import Path
from typing import Annotated, Literal, TypedDict

from pydantic import Field, TypeAdapter, ValidationError

from core.types import JsonObject, JsonValue
from modules.runs import (
    Finished,
    NodeFailed,
    Paused,
    SegmentReport,
    Stopped,
    dump_error,
    load_error,
)
from modules.workers.errors import MalformedReport


class _FinishedFile(TypedDict):
    """A `Finished` report."""

    kind: Literal["finished"]
    result: JsonObject


class _PausedFile(TypedDict):
    """A `Paused` report."""

    kind: Literal["paused"]
    node: str
    payload: JsonObject
    interrupt_id: str


class _StoppedFile(TypedDict):
    """A `Stopped` report."""

    kind: Literal["stopped"]
    next_nodes: list[str]


class _NodeFailedFile(TypedDict):
    """A `NodeFailed` report; `error` is the error's five fields."""

    kind: Literal["node_failed"]
    node: str | None
    error: JsonValue


type _ReportFile = Annotated[
    _FinishedFile | _PausedFile | _StoppedFile | _NodeFailedFile, Field(discriminator="kind")
]
_REPORT = TypeAdapter[_ReportFile](_ReportFile)


def write_report(path: Path, report: SegmentReport) -> None:
    """Write `report` to `path` through a temporary file and a rename.

    The rename is atomic, so the parent reads either no report or a whole one.
    """
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_bytes(_REPORT.dump_json(_to_file(report)))
    os.replace(temporary, path)


def read_report(path: Path) -> SegmentReport | None:
    """Read the report at `path`, or None when the child left none.

    Raises `MalformedReport` when the file does not parse.
    """
    try:
        text = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        return _from_file(path, _REPORT.validate_json(text))
    except ValidationError as exc:
        raise MalformedReport(str(path), str(exc)) from exc


def _to_file(report: SegmentReport) -> _ReportFile:
    """Turn a report into its file form."""
    if isinstance(report, Finished):
        return _FinishedFile(kind="finished", result=report.result)
    if isinstance(report, Paused):
        return _PausedFile(
            kind="paused",
            node=report.node,
            payload=report.payload,
            interrupt_id=report.interrupt_id,
        )
    if isinstance(report, Stopped):
        return _StoppedFile(kind="stopped", next_nodes=list(report.next_nodes))
    return _NodeFailedFile(kind="node_failed", node=report.node, error=dump_error(report.error))


def _from_file(path: Path, file: _ReportFile) -> SegmentReport:
    """Turn a parsed file back into its report; a failure with no error is malformed."""
    if file["kind"] == "finished":
        return Finished(file["result"])
    if file["kind"] == "paused":
        return Paused(file["node"], file["payload"], file["interrupt_id"])
    if file["kind"] == "stopped":
        return Stopped(tuple(file["next_nodes"]))
    error = load_error(file["error"])
    if error is None:
        raise MalformedReport(str(path), "a node_failed report holds no error")
    return NodeFailed(file["node"], error)
