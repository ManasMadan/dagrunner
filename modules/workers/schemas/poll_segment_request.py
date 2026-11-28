"""The worker asking its segment server whether a child it forked has ended."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class PollSegmentRequest(BaseModel):
    """Reap child `pid` if it has ended; the answer is its exit code, or null while it runs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["poll"] = "poll"
    pid: int
