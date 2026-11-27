"""The error raised when the broker cannot be reached."""

from core.broker.errors.base_error import BrokerError


class BrokerUnavailable(BrokerError):
    """The broker could not be reached, or dropped the connection, and reconnecting did not help."""

    type = "broker_unavailable"
