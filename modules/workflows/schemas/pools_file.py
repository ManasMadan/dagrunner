"""The whole pools file, `workflows/pools.yaml`."""

from modules.workflows.schemas.pool_file import PoolFile
from modules.workflows.schemas.strict_schema import Strict


class PoolsFile(Strict):
    """The whole pools file: the kinds of worker, by name."""

    pools: dict[str, PoolFile]
