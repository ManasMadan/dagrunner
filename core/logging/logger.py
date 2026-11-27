"""JSON logging to stdout, one event per line, with run IDs bound once per context."""

import sys
from collections.abc import Sequence
from typing import Literal, Self

import structlog
from structlog.typing import Processor

from core.logging.protocols.logger_protocol import Logger

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class _NamedPrintLogger(structlog.PrintLogger):
    """A print logger to the current stdout that knows the name it was asked for."""

    def __init__(self, name: str) -> None:
        """Write to whatever `sys.stdout` is now, and remember the logger's name."""
        # structlog's own default is the stdout it saw at import, which misses a replaced stream.
        super().__init__(sys.stdout)
        self.name = name


def configure_logging(level: LogLevel = "INFO", extra_processors: Sequence[Processor] = ()) -> None:
    """Set the JSON format and the lowest level written; a process calls it once at start.

    `extra_processors` run on every line just before it is rendered. A process passes the
    telemetry ones (trace IDs, log export) here, so this package never imports telemetry.

    The import of this module calls it with the default, so logging works before a process
    gets to it. Loggers are built at each call rather than cached, which means a logger made at
    import time follows a later call here and writes to the stdout that is current when it logs.
    """
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_logger_name,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.dict_tracebacks,
            *extra_processors,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=_NamedPrintLogger,
        cache_logger_on_first_use=False,
    )


configure_logging()


class _ModuleLogger:
    """A module's logger, which asks structlog for a fresh logger at every call.

    A module builds its logger at import, before its process calls `configure_logging`, so the
    logger must not fix the level or the stdout it found then. structlog's own lazy proxy does
    the same, but it is typed as Any.
    """

    def __init__(self, name: str, context: dict[str, object]) -> None:
        """Remember the name and the fields this logger adds to every line."""
        self._name = name
        self._context = context

    def _current(self) -> Logger:
        """Build the logger the current configuration gives, with this logger's fields."""
        # `structlog.stdlib.get_logger` is structlog's typed `get_logger`. What it returns at run
        # time is the filtering logger `configure_logging` sets, which has every `Logger` method.
        return structlog.stdlib.get_logger(self._name).bind(**self._context)

    def debug(self, event: str, *args: object, **kw: object) -> object:
        """Log at debug level."""
        return self._current().debug(event, *args, **kw)

    def info(self, event: str, *args: object, **kw: object) -> object:
        """Log at info level."""
        return self._current().info(event, *args, **kw)

    def warning(self, event: str, *args: object, **kw: object) -> object:
        """Log at warning level."""
        return self._current().warning(event, *args, **kw)

    def error(self, event: str, *args: object, **kw: object) -> object:
        """Log at error level."""
        return self._current().error(event, *args, **kw)

    def exception(self, event: str, *args: object, **kw: object) -> object:
        """Log at error level with the exception being handled."""
        return self._current().exception(event, *args, **kw)

    def critical(self, event: str, *args: object, **kw: object) -> object:
        """Log at critical level."""
        return self._current().critical(event, *args, **kw)

    def bind(self, **new_values: object) -> Self:
        """Return a logger that adds these fields to every line."""
        return type(self)(self._name, self._context | new_values)


def setup_logger(name: str) -> Logger:
    """Return the logger for a module; call it as `logger = setup_logger(__name__)`."""
    return _ModuleLogger(name, {})


def bind_context(**fields: str | int) -> None:
    """Add fields to every line logged from this context from now on, such as `run_id`."""
    structlog.contextvars.bind_contextvars(**fields)


def unbind_context(*keys: str) -> None:
    """Stop adding these fields to the lines logged from this context, such as `node`."""
    structlog.contextvars.unbind_contextvars(*keys)


def clear_context() -> None:
    """Drop every field bound with `bind_context` in this context."""
    structlog.contextvars.clear_contextvars()
