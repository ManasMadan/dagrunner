"""The structlog processor that hands every log line to OpenTelemetry's logs as well."""

import json

from opentelemetry._logs import LoggerProvider, LogRecord, SeverityNumber
from structlog.typing import EventDict

_SEVERITY = {
    "debug": SeverityNumber.DEBUG,
    "info": SeverityNumber.INFO,
    "warning": SeverityNumber.WARN,
    "error": SeverityNumber.ERROR,
    "critical": SeverityNumber.FATAL,
}

type _Attribute = str | bool | int | float


class LogRecordBridge:
    """Emits each line as an OpenTelemetry log record, so logs leave over OTLP with the rest.

    The line still goes to stdout as JSON. Its event is the record's body, its level the
    severity, and its other fields the attributes; a field that is not a plain value is written
    as JSON text. The trace and span come from the current context. With no provider installed
    (no endpoint), the provider's loggers drop every record.
    """

    def __init__(self, provider: LoggerProvider) -> None:
        """Emit through `provider`; a process passes OpenTelemetry's global one."""
        self._provider = provider

    def __call__(self, logger: object, method_name: str, event_dict: EventDict) -> EventDict:
        """Emit the line and pass it on unchanged; OpenTelemetry's own lines only go to stdout.

        An exporter that fails logs it. Handing that line back to the exporter would queue one
        more record for every failed export, for as long as the collector is down.
        """
        fields: dict[str, object] = dict(event_dict)
        if str(fields["logger"]).startswith("opentelemetry"):
            return event_dict
        level = str(fields.pop("level"))
        self._provider.get_logger(str(fields["logger"])).emit(
            LogRecord(
                body=str(fields.pop("event")),
                severity_text=level,
                severity_number=_SEVERITY[level],
                attributes={key: _attribute(value) for key, value in fields.items()},
            )
        )
        return event_dict


def _attribute(value: object) -> _Attribute:
    """A field as an attribute: a plain value as it is, anything else as JSON text."""
    if isinstance(value, str | bool | int | float):
        return value
    return json.dumps(value, default=str)
