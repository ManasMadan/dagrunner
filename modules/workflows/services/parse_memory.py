"""Memory in Kubernetes units, as the settings files write it."""

import re

_MEMORY = re.compile(r"(\d+)(Ki|Mi|Gi|Ti)?")
_BYTES_PER_UNIT = {None: 1, "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4}


def parse_memory(text: str) -> int:
    """Return bytes for `256Mi`, `2Gi` or a plain byte count, or raise `ValueError`.

    It raises a built-in error because it runs inside the settings files' pydantic validators.
    """
    match = _MEMORY.fullmatch(text)
    if match is None:
        message = (
            f"invalid memory {text!r}: write a whole number and Ki, Mi, Gi or Ti, like '256Mi'"
        )
        raise ValueError(message)
    return int(match[1]) * _BYTES_PER_UNIT[match[2]]
