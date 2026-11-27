"""The error raised when no graph is registered under a name and version."""

from modules.workflows.errors.base_error import WorkflowsError


class WorkflowVersionNotAvailable(WorkflowsError):
    """No graph is registered under this name and version in this process.

    It is not permanent: a worker running an older image may lack a version that a newer one
    has, so another attempt can succeed.
    """

    type = "workflow_version_not_available"
    name: str
    version: int

    def __init__(self, name: str, version: int) -> None:
        """Keep the name and version, and say both."""
        self.name = name
        self.version = version
        super().__init__(f"no graph is registered for workflow {name!r} version {version}")
