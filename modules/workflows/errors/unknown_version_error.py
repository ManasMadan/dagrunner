"""The error raised when a workflow is registered but not at the version asked for."""

from modules.workflows.errors.base_error import WorkflowsError


class UnknownVersion(WorkflowsError):
    """The workflow is registered, but not at this version."""

    type = "unknown_version"
    name: str
    version: int

    def __init__(self, name: str, version: int) -> None:
        """Keep the name and version, and say both."""
        self.name = name
        self.version = version
        super().__init__(f"workflow {name!r} has no version {version}")
