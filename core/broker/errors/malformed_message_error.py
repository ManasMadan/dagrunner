"""The error raised for a message body that is not a run message."""

from core.broker.errors.base_error import BrokerError


class MalformedMessage(BrokerError):
    """A message body is not exactly `{"run_id": "<uuid>"}`."""

    type = "malformed_message"
