"""The `resources` block of a settings file."""

from modules.workflows.schemas.strict_schema import Bytes, Millicores, Strict


class ResourcesFile(Strict):
    """What a node asks of one worker."""

    cpu: Millicores
    memory: Bytes
