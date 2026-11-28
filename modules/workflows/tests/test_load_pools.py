from pathlib import Path

import pytest

from modules.workflows import Pool, RegistrationError, load_pools
from modules.workflows.tests.examples import write


def test_pools_file() -> None:
    pools = load_pools(Path("workflows/pools.yaml"))
    assert pools["2c2m"] == Pool("2c2m", 2000, 2147483648)
    assert pools["1c0.5m"] == Pool("1c0.5m", 1000, 536870912)


@pytest.mark.parametrize(
    "text",
    [
        "pools: {a: {cpu: '1', memory: 1Gi, disk: 1Gi}}",
        "pools: {a: {cpu: lots, memory: 1Gi}}",
        "pools: [",
        "- just a list",
        "pools: {dead: {cpu: '1', memory: 1Gi}}",
    ],
)
def test_a_bad_pools_file_is_refused(tmp_path: Path, text: str) -> None:
    with pytest.raises(RegistrationError) as err:
        load_pools(write(tmp_path, text, "pools.yaml"))
    assert err.value.code == "invalid_file"
    assert "pools.yaml" in str(err.value)
