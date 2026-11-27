"""One entry of a settings file's `nodes`."""

from modules.workflows.schemas.defaults_file import DefaultsFile
from modules.workflows.schemas.node_concurrency_file import NodeConcurrencyFile


class NodeFile(DefaultsFile):
    """One node's entry: the defaults' fields plus its own concurrency limit."""

    concurrency: NodeConcurrencyFile | None = None
