"""One row of a state machine: an event, the states it may fire from and where it leads."""

from dataclasses import dataclass
from enum import StrEnum


@dataclass(frozen=True, slots=True)
class Transition[S: StrEnum, E: StrEnum]:
    """One row of a machine: `event` may fire from any of `sources` and leads to `target`."""

    event: E
    sources: frozenset[S]
    target: S
