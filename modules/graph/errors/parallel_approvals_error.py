"""The error the local runner raises for pauses in two nodes of one step."""

from modules.graph.errors.base_error import GraphError


class ParallelApprovals(GraphError):
    """Two nodes that run in the same step both paused for approval.

    One decision cannot answer both, so the platform fails such a run, and the local runner
    refuses it the same way.
    """

    type = "multiple_approvals"
    permanent = True

    def __init__(self, nodes: tuple[str, ...]) -> None:
        """Say which nodes paused together."""
        super().__init__(f"nodes {', '.join(nodes)} paused for approval in the same step")
