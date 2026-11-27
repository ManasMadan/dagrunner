"""A manager that failed to import during discovery."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DiscoveryError:
    """A manager whose `graph` module failed to import, and why. A value, not an exception."""

    module: str
    message: str
