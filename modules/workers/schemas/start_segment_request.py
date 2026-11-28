"""The worker asking its segment server to fork a segment."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class StartSegmentRequest(BaseModel):
    """Fork a child that runs the segment entry point with `argv`, in the trace `traceparent`.

    `argv` is the segment's command line without `--parent-pid`: the child's parent is the
    server, not the worker, so the server adds its own PID.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["start"] = "start"
    argv: list[str]
    traceparent: str | None
