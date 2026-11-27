"""Durations as the settings files write them: `30s`, `5m`, `2h`."""

import re

_DURATION = re.compile(r"(\d+)([smh])")
_SECONDS_PER_UNIT = {"s": 1.0, "m": 60.0, "h": 3600.0}


def parse_duration(text: str) -> float:
    """Return the duration in seconds, or raise `ValueError` for anything but `<digits><s|m|h>`.

    It raises a built-in error because it runs inside the settings files' pydantic validators,
    which turn a `ValueError` into a validation error naming the field.
    """
    match = _DURATION.fullmatch(text)
    if match is None:
        message = f"invalid duration {text!r}: write a whole number and s, m or h, like '30s'"
        raise ValueError(message)
    return int(match[1]) * _SECONDS_PER_UNIT[match[2]]
