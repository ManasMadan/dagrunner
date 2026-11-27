"""The `defaults` block of a settings file."""

from modules.workflows.schemas.resources_file import ResourcesFile
from modules.workflows.schemas.retry_file import RetryFile
from modules.workflows.schemas.strict_schema import Seconds, Strict


class DefaultsFile(Strict):
    """Settings that apply to every node unless the node's own entry says otherwise."""

    runs_on: str | None = None
    resources: ResourcesFile | None = None
    timeout: Seconds | None = None
    retry: RetryFile | None = None
