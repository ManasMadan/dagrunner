"""What a node asks of one worker."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Resources:
    """What a node asks of one worker. A request, not a hard cap."""

    cpu_millis: int
    memory_bytes: int
