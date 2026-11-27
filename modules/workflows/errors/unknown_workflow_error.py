"""The error raised when no workflow of a name has been registered."""

from modules.workflows.errors.base_error import WorkflowsError


class UnknownWorkflow(WorkflowsError):
    """No version of this workflow has been registered."""

    type = "unknown_workflow"
    name: str

    def __init__(self, name: str) -> None:
        """Keep the name and say it is unknown."""
        self.name = name
        super().__init__(f"no workflow named {name!r} is registered")
