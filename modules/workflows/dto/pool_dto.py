"""A kind of worker."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Pool:
    """A kind of worker, with the size of one worker in it."""

    name: str
    cpu_millis: int
    memory_bytes: int
