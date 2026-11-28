"""The outcome of a tool the admin decided, as a delivery reports it."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class ActionOutcome:
    """The tool the assistant asked to run, its label, whether it ran (`done`, with the outside
    service's reference) or was `declined` by the admin (no reference)."""

    tool: str
    label: str
    outcome: Literal["done", "declined"]
    reference: str | None
