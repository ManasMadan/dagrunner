"""A segment the worker stopped for a cancel."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Cancelled:
    """The worker stopped the child because the run was cancelled."""
