"""The base of every settings-file model, and the field types the files share.

Durations, CPU and memory are turned into numbers as they are read, so nothing past the
boundary handles the text forms. The field types sit beside `Strict` because every file model
that uses one also derives from it.
"""

from collections.abc import Callable
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, PositiveFloat, PositiveInt

from modules.workflows.services.parse_cpu import parse_cpu
from modules.workflows.services.parse_duration import parse_duration
from modules.workflows.services.parse_memory import parse_memory


def _from_text[T](parse: Callable[[str], T]) -> BeforeValidator:
    """Parse a field from its text form, refusing a bare number so `30` never means 30 seconds."""

    def check(value: object) -> T:
        """Refuse anything but text, then parse it."""
        if not isinstance(value, str):
            message = f"expected text, got {value!r}"
            raise ValueError(message)
        return parse(value)

    return BeforeValidator(check)


def _tenant_id(value: object) -> object:
    """Refuse a tenant ID that YAML read as a number, since `012` and `12` would both be 12."""
    if isinstance(value, bool | int | float):
        message = f"tenant ID {value!r} was read as a number: quote tenant IDs, like '{value}'"
        raise ValueError(message)
    return value


TenantKey = Annotated[str, BeforeValidator(_tenant_id)]
Seconds = Annotated[PositiveFloat, _from_text(parse_duration)]
Millicores = Annotated[PositiveInt, _from_text(parse_cpu)]
Bytes = Annotated[PositiveInt, _from_text(parse_memory)]


class Strict(BaseModel):
    """A part of a settings file: unknown fields are refused and nothing changes once read."""

    model_config = ConfigDict(extra="forbid", frozen=True)
