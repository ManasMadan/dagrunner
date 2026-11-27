"""A segment that ended in a node's failure."""

from dataclasses import dataclass

from core.errors import BaseError, InvalidEntity


@dataclass(frozen=True, slots=True)
class NodeFailed:
    """A node failed, or the segment failed before any node could be named.

    `node` is authoritative: it is the node the failure is charged to. `error.node` may be
    missing, but when both are set they must name the same node.
    """

    node: str | None
    error: BaseError

    def __post_init__(self) -> None:
        """Refuse an error that names a different node from the one that failed."""
        if self.node is not None and self.error.node is not None and self.node != self.error.node:
            msg = f"NodeFailed names node '{self.node}' but its error names '{self.error.node}'"
            raise InvalidEntity(msg)
