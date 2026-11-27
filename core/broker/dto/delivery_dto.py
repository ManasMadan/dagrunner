"""One run message as a consumer received it."""

from dataclasses import dataclass

from core.broker.dto.run_message_dto import RunMessage


@dataclass(frozen=True, slots=True)
class Delivery:
    """One message as a consumer received it, with what the worker needs to answer for it."""

    tag: int
    message: RunMessage
    traceparent: str | None
    redelivered: bool
