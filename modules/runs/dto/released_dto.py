"""A segment the worker stopped to shut down."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Released:
    """The worker stopped the child to shut down and hands the run back."""
