"""The error raised when two graph functions claim one workflow name and version."""

from modules.workflows.errors.base_error import WorkflowsError


class WorkflowAlreadyRegistered(WorkflowsError):
    """Two graph functions claimed the same workflow name and version."""

    type = "workflow_already_registered"
    name: str
    version: int

    def __init__(self, name: str, version: int) -> None:
        """Keep the name and version, and say which were claimed twice."""
        self.name = name
        self.version = version
        super().__init__(f"workflow {name!r} version {version} is already registered")
