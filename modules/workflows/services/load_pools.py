"""Read the pools file, `workflows/pools.yaml`."""

from collections.abc import Mapping
from pathlib import Path

from modules.workflows.dto.pool_dto import Pool
from modules.workflows.schemas.pools_file import PoolsFile
from modules.workflows.services.load_yaml_model import load_yaml_model


def load_pools(path: Path) -> Mapping[str, Pool]:
    """Read the pools file into `Pool` values keyed by name."""
    file = load_yaml_model(path, PoolsFile)
    return {name: Pool(name, pool.cpu, pool.memory) for name, pool in file.pools.items()}
