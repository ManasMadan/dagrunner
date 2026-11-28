"""The error raised when a run's input does not match its workflow version's input schema."""

from modules.workflows.errors.base_error import WorkflowsError


class InvalidInput(WorkflowsError):
    """The input breaks the JSON Schema the workflow version declared for its input."""

    type = "invalid_input"
    name: str
    version: int
    problems: str

    def __init__(self, name: str, version: int, problems: str) -> None:
        """Keep which version refused the input and why, and say both."""
        self.name = name
        self.version = version
        self.problems = problems
        super().__init__(f"the input does not fit workflow {name!r} version {version}: {problems}")
