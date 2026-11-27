"""The base of the errors the workflows module raises."""

from core.errors import BaseError


class WorkflowsError(BaseError):
    """The base of every error the workflows module raises, so a caller can catch them as one."""

    type = "workflows_error"
