"""The protocol every module logger satisfies."""

from typing import Protocol, Self


class Logger(Protocol):
    """What a module's logger can do: structlog's filtering logger, as the code uses it.

    structlog's own `FilteringBoundLogger` protocol also lists an `err` method its loggers do not
    have. This one holds what is really there and what the code calls.
    """

    def debug(self, event: str, *args: object, **kw: object) -> object:
        """Log at debug level."""
        ...

    def info(self, event: str, *args: object, **kw: object) -> object:
        """Log at info level."""
        ...

    def warning(self, event: str, *args: object, **kw: object) -> object:
        """Log at warning level."""
        ...

    def error(self, event: str, *args: object, **kw: object) -> object:
        """Log at error level."""
        ...

    def exception(self, event: str, *args: object, **kw: object) -> object:
        """Log at error level with the exception being handled."""
        ...

    def critical(self, event: str, *args: object, **kw: object) -> object:
        """Log at critical level."""
        ...

    def bind(self, **new_values: object) -> Self:
        """Return a logger that adds these fields to every line."""
        ...
