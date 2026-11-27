"""The error raised when a step is asked for its pool with no nodes in it."""

from modules.workflows.errors.base_error import WorkflowsError


class EmptyStep(WorkflowsError):
    """A step with no nodes was passed to the step rule.

    Every step has at least one node, so this is a caller's bug, and retrying cannot fix it.
    """

    type = "empty_step"
    permanent = True

    def __init__(self) -> None:
        """Say what was wrong."""
        super().__init__("a step with no nodes has no pool")
