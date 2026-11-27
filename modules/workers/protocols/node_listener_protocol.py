"""What the segment runner tells about each node it runs."""

from typing import Protocol

from modules.runs import Run


class NodeListener(Protocol):
    """Hears each node of a segment start and finish, and the segment end.

    The child wires telemetry's `NodeTracer` here, so the runner never imports telemetry.
    """

    def node_started(self, run: Run, node: str) -> None:
        """A node of `run` started."""
        ...

    def node_finished(self, run: Run, node: str, *, failed: bool) -> None:
        """A node of `run` finished; `failed` when it raised."""
        ...

    def close(self) -> None:
        """The segment's stream ended, however it ended."""
        ...
