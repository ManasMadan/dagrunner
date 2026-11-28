"""Read the pools file, `workflows/pools.yaml`."""

from collections.abc import Mapping
from pathlib import Path

from core.broker import BrokerError, queue_for_pool
from modules.workflows.dto.pool_dto import Pool
from modules.workflows.errors import RegistrationError
from modules.workflows.schemas.pools_file import PoolsFile
from modules.workflows.services.load_yaml_model import load_yaml_model


def load_pools(path: Path) -> Mapping[str, Pool]:
    """Read the pools file into `Pool` values keyed by name.

    A pool whose queue name the broker refuses (one named `dead`) is `invalid_file` here, so
    setup fails before it registers anything rather than when it declares the queues.
    """
    file = load_yaml_model(path, PoolsFile)
    for name in file.pools:
        try:
            queue_for_pool(name)
        except BrokerError as exc:
            raise RegistrationError("invalid_file", f"{path}: {exc.message}") from exc
    return {name: Pool(name, pool.cpu, pool.memory) for name, pool in file.pools.items()}
