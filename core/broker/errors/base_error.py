"""The base of the errors the broker raises."""

from core.errors import BaseError


class BrokerError(BaseError):
    """The base of every broker error, so a caller can catch them as one.

    No pika exception leaves `core/broker`: every failure there is one of these.
    """

    type = "broker_error"
