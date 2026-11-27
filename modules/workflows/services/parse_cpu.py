"""CPU in Kubernetes units, as the settings files write it."""

import re
from decimal import Decimal

_MILLICORES = re.compile(r"(\d+)m")
_CORES = re.compile(r"\d+(\.\d{1,3})?")


def parse_cpu(text: str) -> int:
    """Return millicores for `250m`, `2` or `0.5`, or raise `ValueError`.

    It raises a built-in error because it runs inside the settings files' pydantic validators.
    """
    if match := _MILLICORES.fullmatch(text):
        return int(match[1])
    if _CORES.fullmatch(text):
        return int(Decimal(text) * 1000)
    message = f"invalid cpu {text!r}: write millicores like '250m' or cores like '2' or '0.5'"
    raise ValueError(message)
