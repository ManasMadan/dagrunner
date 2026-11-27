import pytest

from modules.workflows import parse_cpu, parse_memory


def test_quantities() -> None:
    assert (parse_cpu("250m"), parse_cpu("2"), parse_cpu("0.5")) == (250, 2000, 500)
    assert (parse_memory("256Mi"), parse_memory("2Gi")) == (268435456, 2147483648)
    assert (parse_memory("1Ki"), parse_memory("1Ti"), parse_memory("1000")) == (1024, 1024**4, 1000)


@pytest.mark.parametrize("text", ["", "m", "1.5m", "0.0001", "-1", "2 cores"])
def test_bad_cpu(text: str) -> None:
    with pytest.raises(ValueError, match="cpu"):
        parse_cpu(text)


@pytest.mark.parametrize("text", ["", "1.5Gi", "2GB", "Mi", "-1Mi"])
def test_bad_memory(text: str) -> None:
    with pytest.raises(ValueError, match="memory"):
        parse_memory(text)
