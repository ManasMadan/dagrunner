"""One pool's entry in `workflows/pools.yaml`."""

from modules.workflows.schemas.strict_schema import Bytes, Millicores, Strict


class PoolFile(Strict):
    """One pool's entry: the size of one worker."""

    cpu: Millicores
    memory: Bytes
